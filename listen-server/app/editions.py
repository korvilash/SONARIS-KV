"""Calendario UTC del Wrapped. La publicación es independiente del recuento."""
from datetime import datetime, timezone
import json

from .db import from_db, now, to_db
from .schemas import CLOCK_SLACK, EARLIEST_LISTEN, format_datetime


class EditionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


LAST_YEAR = 9998
QUERY = "SELECT year, starts_at, ends_at, unlocked, manual_open, teaser_at FROM wrapped_editions ORDER BY year"
# También se excluye el descanso al comparar con artistas de años anteriores.
IN_SEASON = "substr(started_at, 6, 5) NOT BETWEEN '11-29' AND '12-19'"


def opening(year: int) -> datetime:
    return datetime(year - 1, 12, 20, tzinfo=timezone.utc)


def cutoff(year: int) -> datetime:
    return datetime(year, 11, 29, tzinfo=timezone.utc)


def current_year(moment):
    return min(moment.year + int((moment.month, moment.day) >= (12, 20)), LAST_YEAR)


def bounds(edition):
    # Las fechas personalizadas antiguas no pueden incluir el descanso ni solapar años.
    return opening(edition["year"]), cutoff(edition["year"])


def _pending(connection):
    return {int(row[0][-4:]) for row in connection.execute(
        "SELECT name FROM settings WHERE name GLOB 'wrapped_pending_[0-9][0-9][0-9][0-9]'")}


def ensure(connection, moment):
    """Recupera años pendientes sin cambiar fechas ni desbloqueos de la base anterior."""
    year = current_year(moment)
    rows = connection.execute(QUERY).fetchall()
    pending = _pending(connection)
    active = {row["year"] for row in rows if row["year"] <= year}
    # Un desbloqueo de prueba no puede publicar historias al llegar al cierre real.
    early = [row["year"] for row in rows if row["unlocked"] and row["year"] not in pending
             and moment < cutoff(row["year"])]
    if not active or len(active) != year - min(active) + 1 or early:
        if not connection.in_transaction:
            connection.execute("BEGIN IMMEDIATE")
            return ensure(connection, now())
        if not active:
            first = connection.execute(
                f"SELECT min(started_at) FROM listens WHERE started_at BETWEEN ? AND ? AND {IN_SEASON}",
                (to_db(EARLIEST_LISTEN), to_db(moment + CLOCK_SLACK)),
            ).fetchone()[0]
            first_year = min(moment.year, year, current_year(from_db(first)) if first else year)
        else:
            first_year = min(active)
        old = connection.execute("SELECT value FROM settings WHERE name = 'wrapped_unlocked'").fetchone()
        for number in range(first_year, year + 1):
            if number in active:
                continue
            visible = not rows and number == first_year and old and old[0] == "1" and moment >= cutoff(number)
            connection.execute(
                "INSERT INTO wrapped_editions(year, starts_at, ends_at, unlocked, teaser_at) VALUES (?, ?, ?, ?, ?)",
                (number, to_db(opening(number)), to_db(cutoff(number)), int(bool(visible)), to_db(opening(number))),
            )
        for number in early:
            connection.execute("INSERT OR IGNORE INTO settings(name, value) VALUES (?, '1')",
                               (f"wrapped_pending_{number}",))
        pending.update(early)
        rows = connection.execute(QUERY).fetchall()
    return [dict(row, unlocked=bool(row["unlocked"]) and row["year"] not in pending
                 and moment >= cutoff(row["year"])) for row in rows if row["year"] <= year]


def find(connection, year: int):
    return next((row for row in ensure(connection, now()) if row["year"] == year), None)


def _trial(connection, moment):
    return connection.execute(
        "SELECT * FROM wrapped_editions WHERE year > ? ORDER BY year DESC LIMIT 1",
        (current_year(moment),),
    ).fetchone()


def describe(connection, admin=False) -> list:
    moment = now()
    result = []
    for row in ensure(connection, moment):
        start, end = bounds(row)
        result.append({
            "year": row["year"], "from": format_datetime(start), "to": format_datetime(end),
            "closed": moment >= end, "unlocked": row["unlocked"],
            "teaser": format_datetime(start), "announced": True, "fixed_calendar": True,
        })
    latest = result[-1]
    if latest["year"] < LAST_YEAR:
        latest["next_from"] = format_datetime(opening(latest["year"] + 1))
    if admin:
        trial = _trial(connection, moment)
        if trial:
            latest["trial"] = {"year": trial["year"], "from": trial["starts_at"]}
        removed = connection.execute(
            "SELECT name FROM settings WHERE name GLOB 'wrapped_removed_[0-9][0-9][0-9][0-9]' "
            "AND name > ? ORDER BY name LIMIT 1", (f"wrapped_removed_{latest['year']}",)
        ).fetchone()
        if removed:
            latest["restore_trial"] = int(removed[0][-4:])
    return result


def _remove(connection, payload, moment):
    row = _trial(connection, moment)
    year = payload.get("year")
    if not row or year != row["year"] or payload.get("confirm") != str(year) or payload.get("from") != row["starts_at"]:
        raise EditionError(409, "Confirma la última prueba adelantada. No se puede eliminar una edición oficial.")
    connection.execute("INSERT INTO settings(name, value) VALUES (?, ?)",
                       (f"wrapped_removed_{year}", json.dumps(dict(row))))
    connection.execute("DELETE FROM wrapped_editions WHERE year = ?", (year,))


def _restore(connection, year, moment):
    saved = connection.execute("SELECT value FROM settings WHERE name = ?", (f"wrapped_removed_{year}",)).fetchone()
    if not saved or year <= current_year(moment):
        raise EditionError(409, "No se puede sustituir una edición oficial.")
    # Solo recupera la prueba archivada. Sigue fuera del calendario y de las consultas.
    connection.execute(
        "INSERT INTO wrapped_editions(year, starts_at, ends_at, unlocked, manual_open, teaser_at) "
        "VALUES (:year, :starts_at, :ends_at, :unlocked, :manual_open, :teaser_at)", json.loads(saved[0]))
    connection.execute("DELETE FROM settings WHERE name = ?", (f"wrapped_removed_{year}",))


def change(connection, payload: dict):
    if not connection.in_transaction:
        connection.execute("BEGIN IMMEDIATE")
    moment = now()
    rows = ensure(connection, moment)
    action = payload.get("action")
    year = payload.get("year", rows[-1]["year"])
    if type(year) is not int:
        raise EditionError(422, "year must be an integer")
    if action == "remove":
        _remove(connection, payload, moment)
        return
    if action == "restore":
        _restore(connection, year, moment)
        return
    if action is not None:
        raise EditionError(409, "El calendario de Wrapped es fijo. Actualiza Sonaris para ver los nuevos controles.")
    if not isinstance(payload.get("unlocked"), bool):
        raise EditionError(422, "unlocked must be a boolean")
    if not any(row["year"] == year for row in rows):
        raise EditionError(404, "No existe el Wrapped de ese año.")
    if moment < cutoff(year):
        raise EditionError(409, "Solo se puede publicar a partir del 29 de noviembre a las 00:00 UTC.")
    connection.execute("UPDATE wrapped_editions SET unlocked = ? WHERE year = ?", (int(payload["unlocked"]), year))
    connection.execute("DELETE FROM settings WHERE name = ?", (f"wrapped_pending_{year}",))
