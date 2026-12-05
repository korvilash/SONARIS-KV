from datetime import datetime, timedelta, timezone

from .artists import prepare
from .db import from_db, to_db
from .recap import extras
from .schemas import format_datetime


def period_bounds(period: str, now: datetime = None):
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    day = current.date()
    monday = day - timedelta(days=day.weekday())
    if period == "this_week":
        start, end = monday, monday + timedelta(days=7)
    elif period == "last_week":
        start, end = monday - timedelta(days=7), monday
    elif period == "this_month":
        start = day.replace(day=1)
        end = start.replace(year=start.year + (start.month == 12), month=1 if start.month == 12 else start.month + 1)
    elif period == "last_month":
        end = day.replace(day=1)
        start = end.replace(year=end.year - (end.month == 1), month=12 if end.month == 1 else end.month - 1)
    elif period == "this_year":
        start, end = day.replace(month=1, day=1), day.replace(year=day.year + 1, month=1, day=1)
    elif period == "last_year":
        start, end = day.replace(year=day.year - 1, month=1, day=1), day.replace(month=1, day=1)
    elif period == "all_time":
        return None, None
    else:
        raise ValueError("unsupported period")
    return datetime.combine(start, datetime.min.time(), timezone.utc), datetime.combine(end, datetime.min.time(), timezone.utc)


def scope(user_id: str, start, end):
    where, parameters = "user_id = ?", [user_id]
    if start is not None:
        where += " AND started_at >= ? AND started_at < ?"
        parameters += [to_db(start), to_db(end)]
    return where, parameters


def summary(connection, user_id: str, period: str) -> dict:
    start, end = period_bounds(period)
    where, parameters = scope(user_id, start, end)
    totals = connection.execute(
        "SELECT count(*), coalesce(sum(listened_seconds), 0), count(DISTINCT track_id) "
        f"FROM listens WHERE {where}", parameters
    ).fetchone()
    daily = connection.execute(
        "SELECT date(started_at), count(*), sum(listened_seconds) "
        f"FROM listens WHERE {where} GROUP BY 1 ORDER BY 1", parameters
    )
    return {
        "period": period,
        "from": format_datetime(start),
        "to": format_datetime(end),
        "listen_count": totals[0],
        "listened_seconds": totals[1],
        "unique_tracks": totals[2],
        "daily": [{"date": row[0], "listen_count": row[1], "listened_seconds": row[2]} for row in daily],
    }


# Artistas y álbumes cuentan para el artista principal; las canciones conservan el crédito completo.
MAIN_ARTIST = "main_artist_of(artist, main_artist)"

# tipo: (columnas que agrupan, columnas leídas, nombres en la respuesta)
RANKINGS = {
    "tracks": (("track_id", "title", "artist", "album"), ("track_id", "title", "artist"),
               ("track_id", "title", "artist")),
    "artists": ((MAIN_ARTIST,), (MAIN_ARTIST,), ("name",)),
    "albums": (("album", MAIN_ARTIST), ("album", "album", MAIN_ARTIST), ("album", "name", "artist")),
}


def ranking(connection, user_id: str, kind: str, start, end, limit: int) -> list:
    prepare(connection, user_id)
    group, selected, names = RANKINGS[kind]
    where, parameters = scope(user_id, start, end)
    rows = connection.execute(
        f"SELECT {', '.join(selected)}, count(*), sum(listened_seconds) FROM listens "
        f"WHERE {where} GROUP BY {', '.join(group)} "
        f"ORDER BY count(*) DESC, sum(listened_seconds) DESC, {group[0]} LIMIT ?",
        parameters + [limit],
    )
    result = []
    for row in rows:
        item = {name: row[index] for index, name in enumerate(names)}
        item["listen_count"], item["listened_seconds"] = row[len(selected)], row[len(selected) + 1]
        result.append(item)
    return result


def top_items(connection, user_id: str, kind: str, period: str, limit: int) -> list:
    start, end = period_bounds(period)
    return ranking(connection, user_id, kind, start, end, limit)


def month_range(year: int, found: list) -> list:
    """Los doce meses del año, ampliados si el recuento empezó antes o acabó después."""
    first = min([(year, 1)] + found)
    last = max([(year, 12)] + found)
    result = []
    while first <= last:
        result.append(first)
        first = (first[0] + first[1] // 12, first[1] % 12 + 1)
    return result


def wrapped(connection, user_id: str, year: int, start: datetime = None, end: datetime = None) -> dict:
    start = start or datetime(year, 1, 1, tzinfo=timezone.utc)
    # Un recuento abierto no tiene fecha final.
    until = end or datetime.max.replace(tzinfo=timezone.utc)
    where, parameters = scope(user_id, start, until)
    months = {
        (int(row[0][:4]), int(row[0][5:])): (row[1], row[2])
        for row in connection.execute(
            "SELECT strftime('%Y-%m', started_at), count(*), sum(listened_seconds) "
            f"FROM listens WHERE {where} GROUP BY 1", parameters
        )
    }
    first = connection.execute(
        "SELECT track_id, title, artist, album, started_at "
        f"FROM listens WHERE {where} ORDER BY started_at, id LIMIT 1", parameters
    ).fetchone()
    top_tracks = ranking(connection, user_id, "tracks", start, until, 20)
    return {
        **extras(connection, user_id, where, parameters, start, top_tracks),
        "first_listen": None if first is None else {
            "track_id": first[0], "title": first[1], "artist": first[2], "album": first[3],
            "started_at": format_datetime(from_db(first[4])),
        },
        "year": year,
        "from": format_datetime(start),
        "to": format_datetime(end),
        "listen_count": sum(value[0] for value in months.values()),
        "listened_seconds": sum(value[1] for value in months.values()),
        "top_tracks": top_tracks,
        "top_artists": ranking(connection, user_id, "artists", start, until, 10),
        "top_albums": ranking(connection, user_id, "albums", start, until, 10),
        "monthly": [
            {
                "month": key[1],
                "listen_count": months.get(key, (0, 0))[0],
                "listened_seconds": months.get(key, (0, 0))[1],
            }
            for key in month_range(year, sorted(months))
        ],
    }
