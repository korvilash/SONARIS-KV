"""Ediciones del Wrapped: desde y hasta cuándo cuenta cada año y si está abierto.

Por defecto cada recuento termina el 29 de noviembre (ese día ya no cuenta, hora UTC) y
en ese momento empieza solo el siguiente, bloqueado. Un administrador puede cerrarlo
antes, mantenerlo abierto o decidir desde cuándo se anuncia la espera del siguiente.
"""
from datetime import datetime, timezone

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


def ensure(connection) -> list:
    """Las ediciones por año, creando las que ya tocan."""
    rows = connection.execute(QUERY).fetchall()
    if not rows:
        # Las fechas imposibles que guardaron versiones anteriores no deciden el primer año.
        first = connection.execute(
            "SELECT min(started_at) FROM listens WHERE started_at BETWEEN ? AND ?",
            (to_db(EARLIEST_LISTEN), to_db(now() + CLOCK_SLACK)),
        ).fetchone()[0]
        year = min(now().year, LAST_YEAR)
        if first is not None:
            year = min(from_db(first).year, year)
        old = connection.execute("SELECT value FROM settings WHERE name = 'wrapped_unlocked'").fetchone()
        connection.execute(
            "INSERT OR IGNORE INTO wrapped_editions (year, starts_at, unlocked) VALUES (?, ?, ?)",
            (year, to_db(datetime(year, 1, 1, tzinfo=timezone.utc)),
             1 if old is not None and old[0] == "1" else 0),
        )
        rows = connection.execute(QUERY).fetchall()
    moment = now()
    while rows[-1]["year"] < LAST_YEAR and not rows[-1]["manual_open"] and moment >= cutoff(rows[-1]["year"]):
        latest = rows[-1]
        # Empieza donde acabó el anterior: ninguna escucha se queda fuera.
        connection.execute(
            "INSERT OR IGNORE INTO wrapped_editions (year, starts_at, unlocked) VALUES (?, ?, 0)",
            (latest["year"] + 1, to_db(end_of(latest))),
        )
        # Al recuperar muchos años solo hace falta leer la nueva edición.
        rows.append(connection.execute(QUERY + " DESC LIMIT 1").fetchone())
    return rows


def find(connection, year: int):
    return next((row for row in ensure(connection) if row["year"] == year), None)


def bounds(edition):
    return from_db(edition["starts_at"]), end_of(edition)


def describe(connection) -> list:
    moment = now()
    result = []
    for row in ensure(connection):
        start, end = bounds(row)
        result.append({
            "year": row["year"], "from": format_datetime(start), "to": format_datetime(end),
            "closed": end is not None and end <= moment, "unlocked": bool(row["unlocked"]),
            "teaser": format_datetime(teaser_of(row)), "announced": teaser_of(row) <= moment,
        })
    return result


def _set_end(connection, year: int, ends_at, manual_open: bool):
    connection.execute("UPDATE wrapped_editions SET ends_at = ?, manual_open = ? WHERE year = ?",
                       (ends_at, int(manual_open), year))


def finish(connection, rows: list, year: int):
    """Da por visto un Wrapped abierto: empieza el siguiente y se anuncia su espera ya.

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
        end = end_of(latest)
        closed_at = to_db(moment if end is None or end > moment else end)
        _set_end(connection, year, closed_at, False)
        # El siguiente empieza donde acaba este: ninguna escucha se queda fuera.
        connection.execute("INSERT INTO wrapped_editions (year, starts_at, unlocked) VALUES (?, ?, 0)",
                           (year + 1, closed_at))
    connection.execute("UPDATE wrapped_editions SET teaser_at = ? WHERE year = ?", (to_db(moment), year + 1))


def change(connection, payload: dict):
    """Acciones del administrador. `year` evita actuar sobre una pantalla desfasada."""
    rows = ensure(connection)
    latest = rows[-1]
    action = payload.get("action")
    year = payload.get("year", latest["year"])
    if isinstance(year, bool) or not isinstance(year, int):
        raise EditionError(422, "year must be an integer")
    if action is None:
        if not isinstance(payload.get("unlocked"), bool):
            raise EditionError(422, "unlocked must be a boolean")
        if not any(row["year"] == year for row in rows):
            raise EditionError(404, "No existe el Wrapped de ese año.")
        connection.execute("UPDATE wrapped_editions SET unlocked = ? WHERE year = ?",
                           (int(payload["unlocked"]), year))
        return
    if action == "finish":
        finish(connection, rows, year)
        return
    if action not in ("close", "reopen", "create", "delete", "teaser", "hide"):
        raise EditionError(422, "Invalid action")
    expected = latest["year"] + 1 if action == "create" else latest["year"]
    if year != expected:
        raise EditionError(409, "El Wrapped ha cambiado. Vuelve a abrir la sección.")
    moment = now()
    end = end_of(latest)
    if action == "close":
        if end is not None and end <= moment:
            raise EditionError(409, "El recuento ya está cerrado.")
        _set_end(connection, year, to_db(moment), False)
    elif action == "reopen":
        # Pasado el 29 de noviembre queda abierto hasta que se cierre a mano.
        _set_end(connection, year, None, moment >= cutoff(year))
    elif action == "create":
        if year > LAST_YEAR:
            raise EditionError(409, f"No se pueden crear Wrapped después de {LAST_YEAR}.")
        # Empieza donde acaba el anterior, aunque se cerrara hace días.
        closed_at = to_db(moment if end is None or end > moment else end)
        _set_end(connection, latest["year"], closed_at, False)
        connection.execute("INSERT INTO wrapped_editions (year, starts_at, unlocked) VALUES (?, ?, 0)",
                           (year, closed_at))
    elif action == "delete":
        if len(rows) < 2:
            raise EditionError(409, "No se puede eliminar el único Wrapped.")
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
