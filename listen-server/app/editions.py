"""Ediciones del Wrapped: desde y hasta cuándo cuenta cada año y si está abierto.

Por defecto cada recuento termina el 29 de noviembre (ese día ya no cuenta, hora UTC) y
se anuncia el siguiente, bloqueado, con descanso opcional. Un administrador puede cerrarlo
antes, mantenerlo abierto o decidir desde cuándo se anuncia la espera del siguiente.
"""
from datetime import datetime, timedelta, timezone

from .db import from_db, now, to_db
from .schemas import CLOCK_SLACK, EARLIEST_LISTEN, ValidationError, format_datetime, parse_datetime


class EditionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


CUTOFF_MONTH, CUTOFF_DAY = 11, 29
# El último año admitido para las escuchas. El 9999 se reserva para NEVER.
LAST_YEAR = 9998
# «No enseñes la espera hasta que lo diga un administrador».
NEVER = datetime(9999, 1, 1, tzinfo=timezone.utc)
QUERY = "SELECT year, starts_at, ends_at, unlocked, manual_open, teaser_at FROM wrapped_editions ORDER BY year"


def cutoff(year: int) -> datetime:
    return datetime(year, CUTOFF_MONTH, CUTOFF_DAY, tzinfo=timezone.utc)


def end_of(row):
    """Fin del recuento; None si un administrador lo mantiene abierto."""
    if row["ends_at"] is not None:
        return from_db(row["ends_at"])
    return None if row["manual_open"] else cutoff(row["year"])


def teaser_of(row):
    """Desde cuándo se enseña por defecto su pantalla de espera."""
    if row["teaser_at"] is not None:
        return from_db(row["teaser_at"])
    return datetime(row["year"], 1, 1, tzinfo=timezone.utc)


def _plan(connection, year):
    """Descanso antes de este año: días desde el cierre real o fecha UTC fija."""
    row = connection.execute("SELECT value FROM settings WHERE name = ?", (f"wrapped_start_{year}",)).fetchone()
    if not row or row[0].isdigit():
        return {"days": int(row[0]) if row else 0}
    return {"at": row[0]}


def _start(year, end, plan):
    if "at" in plan:
        start = parse_datetime(plan["at"], "at")
    else:
        if plan["days"] > (cutoff(year) - end).days:
            raise EditionError(422, "El descanso supera el cierre de la siguiente edición.")
        start = end + timedelta(days=plan["days"])
    if start < end or start >= cutoff(year):
        raise EditionError(422, "El inicio debe estar entre el cierre anterior y el 29 de noviembre UTC, excluido.")
    return start


def _schedule(connection, latest, payload):
    year = latest["year"] + 1
    if year > LAST_YEAR:
        raise EditionError(409, "No hay una edición posterior.")
    if ("days" in payload) == ("at" in payload):
        raise EditionError(422, "Elige una fecha o un número de días.")
    if "days" in payload:
        days = payload["days"]
        if type(days) is not int or days < 0:
            raise EditionError(422, "Duración de descanso no válida.")
        value = str(days)
        plan = {"days": days}
    else:
        try:
            value = format_datetime(parse_datetime(payload["at"], "at"))
        except ValidationError as error:
            raise EditionError(422, str(error))
        plan = {"at": value}
    _start(year, end_of(latest) or now(), plan)
    connection.execute("INSERT OR REPLACE INTO settings(name, value) VALUES (?, ?)",
                       (f"wrapped_start_{year}", value))


def _next(connection, year, end, moment):
    start = _start(year, end, _plan(connection, year))
    connection.execute(
        "INSERT INTO wrapped_editions (year, starts_at, unlocked, teaser_at) VALUES (?, ?, 0, ?)",
        (year, to_db(start), to_db(moment)),
    )


def _published(connection):
    return {int(row[0].split("_")[-1]) for row in connection.execute(
        "SELECT name FROM settings WHERE name GLOB 'wrapped_published_[0-9][0-9][0-9][0-9]'")}


def _can_undo(rows, published):
    return len(rows) > 1 and not any(row["unlocked"] or row["year"] in published for row in rows[-2:])


def _due(latest, moment):
    return not latest["manual_open"] and latest["year"] < LAST_YEAR and moment >= cutoff(latest["year"])


def ensure(connection) -> list:
    """Las ediciones por año, creando las que ya tocan."""
    rows = connection.execute(QUERY).fetchall()
    moment = now()
    # La creación automática también puede competir con un cambio del administrador.
    if not connection.in_transaction and (not rows or _due(rows[-1], moment)):
        connection.execute("BEGIN IMMEDIATE")
        rows = connection.execute(QUERY).fetchall()
    if not rows:
        # Las fechas imposibles que guardaron versiones anteriores no deciden el primer año.
        first = connection.execute(
            "SELECT min(started_at) FROM listens WHERE started_at BETWEEN ? AND ?",
            (to_db(EARLIEST_LISTEN), to_db(moment + CLOCK_SLACK)),
        ).fetchone()[0]
        year = min(moment.year, LAST_YEAR)
        if first is not None:
            year = min(from_db(first).year, year)
        old = connection.execute("SELECT value FROM settings WHERE name = 'wrapped_unlocked'").fetchone()
        connection.execute(
            "INSERT OR IGNORE INTO wrapped_editions (year, starts_at, unlocked) VALUES (?, ?, ?)",
            (year, to_db(datetime(year, 1, 1, tzinfo=timezone.utc)),
             1 if old is not None and old[0] == "1" else 0),
        )
        rows = connection.execute(QUERY).fetchall()
    while _due(rows[-1], moment):
        latest = rows[-1]
        _next(connection, latest["year"] + 1, end_of(latest), moment)
        # Al recuperar muchos años solo hace falta leer la nueva edición.
        rows.append(connection.execute(QUERY + " DESC LIMIT 1").fetchone())
    return rows


def find(connection, year: int):
    return next((row for row in ensure(connection) if row["year"] == year), None)


def bounds(edition):
    return from_db(edition["starts_at"]), end_of(edition)


def describe(connection) -> list:
    rows = ensure(connection)
    moment = now()
    published = _published(connection)
    result = []
    for row in rows:
        start, end = bounds(row)
        result.append({
            "year": row["year"], "from": format_datetime(start), "to": format_datetime(end),
            "closed": end is not None and end <= moment, "unlocked": bool(row["unlocked"]),
            "published": bool(row["unlocked"]) or row["year"] in published,
            "scheduled": start > moment,
            "teaser": format_datetime(teaser_of(row)), "announced": teaser_of(row) <= moment,
        })
    latest = result[-1]
    latest["can_undo"] = _can_undo(rows, published)
    if latest["year"] < LAST_YEAR:
        latest["next_start"] = _plan(connection, latest["year"] + 1)
    return result


def _set_end(connection, year: int, ends_at, manual_open: bool):
    connection.execute("UPDATE wrapped_editions SET ends_at = ?, manual_open = ? WHERE year = ?",
                       (ends_at, int(manual_open), year))


def _close(connection, row, moment):
    start, end = bounds(row)
    if end is not None and end <= moment:
        return end
    if moment <= start:
        raise EditionError(409, "El recuento todavía no ha empezado.")
    if row["year"] < LAST_YEAR and end is None:
        _start(row["year"] + 1, moment, _plan(connection, row["year"] + 1))
    _set_end(connection, row["year"], to_db(moment), False)
    return moment


def finish(connection, rows: list, year: int):
    """Anuncia el siguiente Wrapped aunque esté en descanso.

    El terminado sigue desbloqueado para quien quiera volver a verlo."""
    edition = next((row for row in rows if row["year"] == year), None)
    latest = rows[-1]
    if edition is None or year < latest["year"] - 1 or (year != latest["year"] and latest["unlocked"]):
        raise EditionError(409, "El Wrapped ha cambiado. Vuelve a abrir la sección.")
    if not edition["unlocked"]:
        raise EditionError(409, "Desbloquea el Wrapped antes de finalizarlo.")
    moment = now()
    if year >= LAST_YEAR:
        raise EditionError(409, f"No se pueden crear Wrapped después de {LAST_YEAR}.")
    if year == latest["year"]:
        _next(connection, year + 1, _close(connection, latest, moment), moment)
        return
    if teaser_of(latest) > moment:
        connection.execute("UPDATE wrapped_editions SET teaser_at = ? WHERE year = ?", (to_db(moment), year + 1))


def change(connection, payload: dict):
    """Acciones del administrador. `year` evita actuar sobre una pantalla desfasada."""
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    rows = ensure(connection)
    latest = rows[-1]
    action = payload.get("action")
    year = payload.get("year", latest["year"])
    if isinstance(year, bool) or not isinstance(year, int):
        raise EditionError(422, "year must be an integer")
    if action is None:
        if not isinstance(payload.get("unlocked"), bool):
            raise EditionError(422, "unlocked must be a boolean")
        edition = next((row for row in rows if row["year"] == year), None)
        if edition is None:
            raise EditionError(404, "No existe el Wrapped de ese año.")
        if payload["unlocked"] and not edition["unlocked"]:
            _close(connection, edition, now())
        # Volver a bloquear una edición no autoriza a reabrir su recuento.
        if payload["unlocked"] or edition["unlocked"]:
            connection.execute("INSERT OR IGNORE INTO settings(name, value) VALUES (?, '1')",
                               (f"wrapped_published_{year}",))
        connection.execute("UPDATE wrapped_editions SET unlocked = ? WHERE year = ?",
                           (int(payload["unlocked"]), year))
        return
    if action == "finish":
        finish(connection, rows, year)
        return
    if action not in ("close", "reopen", "create", "delete", "teaser", "hide", "schedule"):
        raise EditionError(422, "Invalid action")
    expected = latest["year"] + 1 if action == "create" else latest["year"]
    if year != expected:
        raise EditionError(409, "El Wrapped ha cambiado. Vuelve a abrir la sección.")
    moment = now()
    end = end_of(latest)
    if action == "schedule":
        if "year" not in payload:
            raise EditionError(422, "Indica la edición cuyo cierre inicia el descanso.")
        _schedule(connection, latest, payload)
    elif action == "close":
        if end is not None and end <= moment:
            raise EditionError(409, "El recuento ya está cerrado.")
        _close(connection, latest, moment)
    elif action == "reopen":
        if latest["unlocked"] or year in _published(connection):
            raise EditionError(409, "No se puede reabrir una edición publicada.")
        if end is None or end > moment:
            raise EditionError(409, "El recuento no está cerrado.")
        if year < LAST_YEAR:
            _start(year + 1, max(moment, cutoff(year)), _plan(connection, year + 1))
        # Pasado el 29 de noviembre queda abierto hasta que se cierre a mano.
        _set_end(connection, year, None, moment >= cutoff(year))
    elif action == "create":
        if year > LAST_YEAR:
            raise EditionError(409, f"No se pueden crear Wrapped después de {LAST_YEAR}.")
        _next(connection, year, _close(connection, latest, moment), moment)
    elif action == "delete":
        if not _can_undo(rows, _published(connection)):
            raise EditionError(409, "No se puede eliminar la única edición ni alterar una publicada.")
        connection.execute("DELETE FROM settings WHERE name IN (?, ?)",
                           (f"wrapped_start_{year}", f"wrapped_start_{year + 1}"))
        connection.execute("DELETE FROM wrapped_editions WHERE year = ?", (year,))
        previous = rows[-2]["year"]
        _set_end(connection, previous, None, moment >= cutoff(previous))
    elif action == "hide":
        # Vuelve a enseñarse por defecto el anterior.
        if len(rows) < 2 or latest["unlocked"]:
            raise EditionError(409, "No hay un Wrapped anterior al que volver.")
        connection.execute("UPDATE wrapped_editions SET teaser_at = ? WHERE year = ?", (to_db(NEVER), year))
    else:
        try:
            at = moment if payload.get("at") == "now" else parse_datetime(payload.get("at"), "at")
        except ValidationError as error:
            raise EditionError(422, str(error))
        connection.execute("UPDATE wrapped_editions SET teaser_at = ? WHERE year = ?", (to_db(at), year))
