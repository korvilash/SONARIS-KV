from datetime import datetime, timedelta, timezone

from . import debuts, editions, library, recap_taste
from .artists import album_key, fold, prepare
from .db import from_db, to_db
from .recap import extras
from .schemas import MAX_SONG_SECONDS, format_datetime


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
    # El filtro de duración oculta las que se guardaron antes de existir el límite.
    where, parameters = "user_id = ? AND duration_seconds <= ?", [user_id, MAX_SONG_SECONDS]
    if start is not None:
        where += " AND started_at >= ? AND started_at < ?"
        parameters += [to_db(start), to_db(end)]
    return where, parameters


def summary(connection, user_id: str, period: str) -> dict:
    start, end = period_bounds(period)
    where, parameters = scope(user_id, start, end)
    identify(connection, user_id)
    totals = connection.execute(
        "SELECT count(*), coalesce(sum(listened_seconds), 0), "
        f"count(DISTINCT {' || char(10) || '.join(TRACK_KEY)}) "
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


# Las canciones se identifican por título, artista principal y álbum, no por el ID:
# al sustituir un archivo (otro formato o calidad) siguen sumando a la misma.
MAIN_ARTIST = "main_artist_of(artist, main_artist)"
TRACK_KEY = (f"fold_of(title)", MAIN_ARTIST, "album_key(album)")
ALBUM_ARTIST = "album_artist_of(title, album, artist, main_artist)"

# tipo: (columnas que agrupan, columnas leídas, nombres en la respuesta)
RANKINGS = {
    "tracks": (TRACK_KEY, ("track_id", "title", "artist", "album"), ("track_id", "title", "artist", "album")),
    "artists": ((MAIN_ARTIST,), (MAIN_ARTIST,), ("name",)),
    "albums": (("album_key(album)", ALBUM_ARTIST), ("album", "album", ALBUM_ARTIST), ("album", "name", "artist")),
}


def identify(connection, user_id: str, *, wrapped=False):
    """Define las funciones SQL de la cuenta y devuelve cómo hallar el ID actual."""
    main_of, known = prepare(connection, user_id, wrapped=wrapped)
    catalog = library.load()
    by_album = {}
    for album_id, (name, _credit, _firsts) in catalog.albums.items():
        by_album.setdefault(name, []).append(album_id)

    def album_artist_of(title, album, artist, listed):
        main = main_of(artist, listed)
        found = catalog.song(title, album, main, known)
        if found:
            return catalog.album_artist(found[1], known)
        # Canción que ya no está: vale otro álbum igual de ese artista o de varios.
        names = [catalog.album_artist(item, known) for item in by_album.get(album_key(album), ())]
        for name in names:
            if fold(name) == fold(main):
                return name
        return "" if names == [""] else main

    connection.create_function("album_artist_of", 4, album_artist_of)

    def current(item):
        if "title" not in item:
            # Una edición retirada puede seguir siendo la última del período.
            # Solo cambiar la presentación si el catálogo identifica un único álbum.
            ids = [aid for aid in by_album.get(album_key(item["album"]), ())
                   if aid in catalog.album_names and
                   fold(catalog.album_artist(aid, known)) == fold(item["artist"])]
            if len(ids) == 1:
                item["album_id"] = ids[0]
                item["name"] = item["album"] = catalog.album_names[ids[0]]
            return item
        found = catalog.song(item["title"], item["album"], main_of(item["artist"], None), known)
        if found:
            item["track_id"] = found[0]
            if found[1] in catalog.album_names:
                item["album"] = catalog.album_names[found[1]]
                if "album_id" in item:
                    item["album_id"] = found[1]
        return item

    return current


def ranking(connection, user_id: str, kind: str, start, end, limit: int, offset: int = 0, *, wrapped=False) -> list:
    current = identify(connection, user_id, wrapped=wrapped)
    group, selected, names = RANKINGS[kind]
    where, parameters = scope(user_id, start, end)
    # Con un único max(), SQLite toma las demás columnas de la escucha más reciente.
    rows = connection.execute(
        f"SELECT {', '.join(selected)}, count(*), sum(listened_seconds), max(started_at) FROM listens "
        f"WHERE {where} GROUP BY {', '.join(group)} "
        f"ORDER BY count(*) DESC, sum(listened_seconds) DESC, {group[0]} LIMIT ? OFFSET ?",
        parameters + [limit, offset],
    )
    result = []
    for row in rows:
        item = {name: row[index] for index, name in enumerate(names)}
        item["listen_count"], item["listened_seconds"] = row[len(selected)], row[len(selected) + 1]
        result.append(current(item) if kind in ("tracks", "albums") else item)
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


def _local(value):
    """La hora del equipo que sirve: la de quien escucha."""
    return from_db(value).astimezone()


def _taste(connection, user_id, where, parameters, numbers, total, seconds, until, year):
    """Géneros, edad y estado musical, y los artistas cuyo debut falta por consultar."""
    listens = connection.execute(
        f"SELECT track_id, title, artist, main_artist, album, started_at FROM listens WHERE {where} "
        "ORDER BY started_at", parameters
    ).fetchall()
    main_of, _known = prepare(connection, user_id, wrapped=True)
    catalog = library.load()
    found = recap_taste.genres(listens, catalog)
    known_debuts = debuts.known(connection)
    counts, wanted = {}, {}
    stale = debuts.outdated(connection)
    for listen in listens:
        name = main_of(listen["artist"], listen["main_artist"])
        key = fold(name)
        counts[key] = counts.get(key, 0) + 1
        if (key not in known_debuts or key in stale) and catalog.by_id:
            entry = wanted.setdefault(key, (name, set()))
            entry[1].update((debuts.release_key(listen["album"]), debuts.release_key(listen["title"])))
    span = 0
    if listens:
        last = min(until, datetime.now(timezone.utc))
        span = max(1, (last.date() - from_db(listens[0]["started_at"]).date()).days + 1)
    # Primero los más escuchados: son los que más pesan en la edad.
    wanted = dict(sorted(wanted.items(), key=lambda item: -counts[item[0]]))
    age = recap_taste.music_age(listens, catalog, known_debuts, main_of, year,
                                debuts.latest_albums(connection)) if catalog.by_id else None
    habit_data = recap_taste.habits(listens, catalog, year, _local)
    return {
        "genres": found,
        "music_age": age,
        "status": recap_taste.status(
            total, list(counts.values()), numbers["unique"]["tracks"], numbers["new_artists"], found,
            numbers["days_with_music"], span, seconds, habit_data) if total else None,
    }, wanted


def playlist_page(connection, user_id, start, end, offset=0):
    # La fila adicional indica si quedan suplentes sin descargar todo el historial.
    until = end or datetime.max.replace(tzinfo=timezone.utc)
    tracks = ranking(connection, user_id, "tracks", start, until, 101, offset, wrapped=True)
    return {"playlist_tracks": tracks[:100], "playlist_more": len(tracks) > 100}


def wrapped_users(connection, profiles, start, end):
    """Mismo filtro que las historias. El índice por perfil y fecha evita recorrer otros años."""
    users = []
    for uid, name in profiles.items():
        where, parameters = scope(uid, start, end)
        count, seconds, last = connection.execute(
            f"SELECT count(*), coalesce(sum(listened_seconds), 0), max(started_at) FROM listens WHERE {where}",
            parameters
        ).fetchone()
        users.append({"id": uid, "name": name, "listen_count": count, "listened_seconds": seconds,
                      "last_started_at": format_datetime(from_db(last)) if last else None})
    return users


def last_wrapped_listen(connection, user_id, start, end):
    where, parameters = scope(user_id, start, end)
    row = connection.execute(
        f"SELECT title, artist, started_at FROM listens WHERE {where} ORDER BY started_at DESC, id DESC LIMIT 1",
        parameters
    ).fetchone()
    if row is None:
        return None
    return {"title": row[0], "artist": row[1], "started_at": format_datetime(from_db(row[2]))}


def wrapped(connection, user_id: str, year: int, start: datetime = None, end: datetime = None) -> dict:
    start = max(start, editions.opening(year)) if start else editions.opening(year)
    until = min(end, editions.cutoff(year)) if end else editions.cutoff(year)
    where, parameters = scope(user_id, start, until)
    months = {
        (int(row[0][:4]), int(row[0][5:])): (row[1], row[2])
        for row in connection.execute(
            "SELECT strftime('%Y-%m', started_at), count(*), sum(listened_seconds) "
            f"FROM listens WHERE {where} GROUP BY 1", parameters
        )
    }
    # El recuento empieza el año anterior, pero la primera canción es la del año natural (UTC).
    since_new_year = max(start, datetime(year, 1, 1, tzinfo=timezone.utc))
    first_where, first_parameters = scope(user_id, since_new_year, until)
    first = connection.execute(
        "SELECT track_id, title, artist, album, started_at "
        f"FROM listens WHERE {first_where} ORDER BY started_at, id LIMIT 1", first_parameters
    ).fetchone()
    playlist = playlist_page(connection, user_id, start, until)
    top_tracks = playlist["playlist_tracks"][:20]
    current = identify(connection, user_id, wrapped=True)
    numbers = extras(connection, user_id, where, parameters, start, top_tracks)
    total = sum(value[0] for value in months.values())
    seconds = sum(value[1] for value in months.values())
    taste, pending = _taste(connection, user_id, where, parameters, numbers, total, seconds, until, year)
    artists = ranking(connection, user_id, "artists", start, until, 10, wrapped=True)
    ticket = None
    if artists:
        winner = artists[0]
        row = connection.execute(
            f"SELECT title,artist_id,count(*),sum(listened_seconds),max(started_at) FROM listens "
            f"WHERE {where} AND {MAIN_ARTIST}=? GROUP BY fold_of(title),album_key(album) "
            "ORDER BY 3 DESC,4 DESC,fold_of(title),album_key(album) LIMIT 1",
            parameters + [winner["name"]]).fetchone()
        if row:
            ticket = dict(winner, song=row[0], artist_id=row[1])
    return {
        "artist_ticket": ticket,
        **numbers,
        **taste,
        "pending_debuts": pending,
        "first_listen": None if first is None else current({
            "track_id": first[0], "title": first[1], "artist": first[2], "album": first[3],
            "started_at": format_datetime(from_db(first[4])),
        }),
        "year": year,
        "from": format_datetime(start),
        "to": format_datetime(until),
        "listen_count": total,
        "listened_seconds": seconds,
        "top_tracks": top_tracks,
        **playlist,
        "top_artists": artists,
        "top_albums": ranking(connection, user_id, "albums", start, until, 20, wrapped=True),
        "monthly": [
            {
                "month": key[1],
                "listen_count": months.get(key, (0, 0))[0],
                "listened_seconds": months.get(key, (0, 0))[1],
            }
            for key in month_range(year, sorted(months))
        ],
    }


def passport(c, uid, period):
    where, args = scope(uid, *period_bounds(period))
    prepare(c, uid)
    cached = dict(c.execute("SELECT artist_key,country FROM artist_debuts"))
    known = debuts.known(c)
    wanted, stamps, missing = {}, {}, 0
    for name, count in c.execute(f"SELECT {MAIN_ARTIST},count(*) FROM listens WHERE {where} "
                                 "GROUP BY 1 ORDER BY 2 DESC,1", args):
        key = fold(name)
        code = cached.get(key)
        if code and code not in ("XW", "XE", "ZZ"):
            stamps.setdefault(code, []).append(dict(name=name, plays=count))
        else:
            missing += 1
            if len(wanted) < 30 and (key not in known or code is None):
                wanted[key] = (name, set())
    if wanted and debuts.enabled():
        for name, album, title in c.execute(f"SELECT {MAIN_ARTIST},album,title FROM listens WHERE {where}", args):
            entry = wanted.get(fold(name))
            if entry:
                entry[1].update((debuts.release_key(album), debuts.release_key(title)))
        path = c.execute("PRAGMA database_list").fetchone()[2]
        if path:
            debuts.resolve_in_background(path, wanted)
    return dict(stamps=stamps, missing=missing)
