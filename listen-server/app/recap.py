"""Cifras adicionales del Wrapped. Todas las horas y fechas son UTC."""
from datetime import date

from .db import from_db, to_db
from .editions import IN_SEASON
from .schemas import MAX_SONG_SECONDS, format_datetime

ARTIST = "main_artist_of(artist, main_artist)"
TRACK = f"fold_of(title) || char(10) || {ARTIST} || char(10) || album_key(album)"


def longest_streak(days: list) -> int:
    """Días seguidos con música; `days` son fechas ISO ordenadas y sin repetir."""
    best = current = 0
    previous = None
    for value in days:
        ordinal = date.fromisoformat(value).toordinal()
        current = current + 1 if previous is not None and ordinal == previous + 1 else 1
        best = max(best, current)
        previous = ordinal
    return best


def extras(connection, user_id: str, where: str, parameters: list, start, top_tracks: list) -> dict:
    """Requiere las funciones SQL que define stats.identify()."""
    def rows(sql, values=parameters):
        return connection.execute(sql, values).fetchall()

    unique = rows(
        f"SELECT count(DISTINCT {TRACK}), count(DISTINCT {ARTIST}), "
        "count(DISTINCT album_key(album) || char(10) || album_artist_of(title, album, artist, main_artist)) "
        f"FROM listens WHERE {where}"
    )[0]
    days = rows(
        "SELECT date(started_at), count(*), sum(listened_seconds) "
        f"FROM listens WHERE {where} GROUP BY 1 ORDER BY 1"
    )
    best = max(days, key=lambda row: (row[1], row[2]), default=None)
    hours = [0] * 24
    for row in rows(f"SELECT strftime('%H', started_at), count(*) FROM listens WHERE {where} GROUP BY 1"):
        hours[int(row[0])] = row[1]

    monthly_artists = {}
    for row in rows(
        f"SELECT strftime('%Y-%m', started_at), {ARTIST}, count(*) "
        f"FROM listens WHERE {where} GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2"
    ):
        monthly_artists.setdefault(row[0], {"month": int(row[0][5:]), "name": row[1], "listen_count": row[2]})

    top_track_first = None
    if top_tracks:
        first = rows(
            f"SELECT min(started_at) FROM listens WHERE {where} AND fold_of(title) = fold_of(?) "
            f"AND {ARTIST} = main_artist_of(?, NULL) AND album_key(album) = album_key(?)",
            parameters + [top_tracks[0][name] for name in ("title", "artist", "album")],
        )[0][0]
        top_track_first = None if first is None else format_datetime(from_db(first))

    # Sin historial anterior no se puede saber qué artistas son nuevos.
    new_artists = None
    earlier = [user_id, MAX_SONG_SECONDS, to_db(start)]
    if rows(f"SELECT 1 FROM listens WHERE user_id = ? AND duration_seconds <= ? AND started_at < ? AND {IN_SEASON} LIMIT 1", earlier):
        new_artists = rows(
            f"SELECT count(*) FROM (SELECT {ARTIST} FROM listens WHERE {where} "
            f"EXCEPT SELECT {ARTIST} FROM listens WHERE user_id = ? AND duration_seconds <= ? AND started_at < ? AND {IN_SEASON})",
            parameters + earlier,
        )[0][0]

    return {
        "unique": {"tracks": unique[0], "artists": unique[1], "albums": unique[2]},
        "days_with_music": len(days),
        "longest_streak": longest_streak([row[0] for row in days]),
        "best_day": None if best is None else
            {"date": best[0], "listen_count": best[1], "listened_seconds": best[2]},
        "hours": hours,
        "monthly_artists": [monthly_artists[month] for month in sorted(monthly_artists)],
        "top_track_first": top_track_first,
        "new_artists": new_artists,
    }
