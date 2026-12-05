"""Ediciones del Wrapped: desde y hasta cuándo cuenta cada año y si está abierto.

Una edición abierta (sin `ends_at`) sigue contando hasta que un administrador cierre su
recuento o cree la siguiente, aunque cambie el año natural.
"""
from datetime import datetime, timezone

from .db import from_db, now, to_db
from .schemas import format_datetime


class EditionError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def _new_year(year: int) -> str:
    return to_db(datetime(year, 1, 1, tzinfo=timezone.utc))


def ensure(connection) -> list:
    """Las ediciones por año. La primera vez salen del historial ya guardado."""
    query = "SELECT year, starts_at, ends_at, unlocked FROM wrapped_editions ORDER BY year"
    rows = connection.execute(query).fetchall()
    if rows:
        return rows
    years = {int(row[0]) for row in connection.execute("SELECT DISTINCT strftime('%Y', started_at) FROM listens")}
    years.add(now().year)
    old = connection.execute("SELECT value FROM settings WHERE name = 'wrapped_unlocked'").fetchone()
    unlocked = 1 if old is not None and old[0] == "1" else 0
    ordered = sorted(years)
    for position, year in enumerate(ordered):
        ends = None if position == len(ordered) - 1 else _new_year(year + 1)
        connection.execute(
            "INSERT OR IGNORE INTO wrapped_editions (year, starts_at, ends_at, unlocked) VALUES (?, ?, ?, ?)",
            (year, _new_year(year), ends, unlocked),
        )
    return connection.execute(query).fetchall()


def find(connection, year: int):
    return next((row for row in ensure(connection) if row["year"] == year), None)


def bounds(edition):
    end = edition["ends_at"]
    return from_db(edition["starts_at"]), None if end is None else from_db(end)


def describe(connection) -> list:
    result = []
    for row in ensure(connection):
        start, end = bounds(row)
        result.append({"year": row["year"], "from": format_datetime(start), "to": format_datetime(end),
                       "unlocked": bool(row["unlocked"])})
    return result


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
    if action not in ("close", "reopen", "create", "delete"):
        raise EditionError(422, "Invalid action")
    expected = latest["year"] + 1 if action == "create" else latest["year"]
    if year != expected:
        raise EditionError(409, "El Wrapped ha cambiado. Vuelve a abrir la sección.")
    moment = to_db(now())
    if action == "close":
        if latest["ends_at"] is not None:
            raise EditionError(409, "El recuento ya está cerrado.")
        connection.execute("UPDATE wrapped_editions SET ends_at = ? WHERE year = ?", (moment, year))
    elif action == "reopen":
        connection.execute("UPDATE wrapped_editions SET ends_at = NULL WHERE year = ?", (year,))
    elif action == "create":
        # Si el anterior seguía abierto, se cierra justo donde empieza el nuevo.
        connection.execute("UPDATE wrapped_editions SET ends_at = ? WHERE year = ? AND ends_at IS NULL",
                           (moment, latest["year"]))
        connection.execute("INSERT INTO wrapped_editions (year, starts_at, unlocked) VALUES (?, ?, 0)",
                           (year, moment))
    else:
        if len(rows) < 2:
            raise EditionError(409, "No se puede eliminar el único Wrapped.")
        connection.execute("DELETE FROM wrapped_editions WHERE year = ?", (year,))
        connection.execute("UPDATE wrapped_editions SET ends_at = NULL WHERE year = ?", (rows[-2]["year"],))
