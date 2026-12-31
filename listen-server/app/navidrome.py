"""Escuchas que reenvía Navidrome con el protocolo de ListenBrainz.

Así se guardan las de cualquier cliente (Symphonium, la web de Navidrome…).
Navidrome no manda su ID de canción ni el tiempo escuchado: el ID se toma de
una escucha anterior de la misma canción y el tiempo es el mínimo que cuenta."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from math import ceil
from uuid import NAMESPACE_URL, uuid4, uuid5

from . import artists, db, schemas

SOURCE = "navidrome"
# ID provisional; la app busca la canción en Navidrome por título y artista.
UNKNOWN_PREFIX = "externo:"
# Sonaris KV envía la misma hora a Listen y a Navidrome, que la trunca a segundos.
SAME_PLAY = timedelta(seconds=10)


def twin(connection, user_id, title, artist, started_at, source=None, *, album=None):
    """La misma reproducción ya guardada por otra vía."""
    sql = ("SELECT id FROM listens WHERE user_id = ? AND title = ? AND artist = ? "
           "AND started_at BETWEEN ? AND ?")
    values = [user_id, title, artist, db.to_db(started_at - SAME_PLAY), db.to_db(started_at + SAME_PLAY)]
    if source:
        sql += " AND source = ?"
        values.append(source)
    match = connection.execute(sql + " LIMIT 1", values).fetchone()
    if match is not None or not album:
        return match
    # El fundido puede durar 12 s y ListenBrainz trunca la hora al segundo.
    # Solo entre vías distintas, con título, artista y álbum coincidentes.
    delta = timedelta(seconds=13)
    for row in connection.execute(
        "SELECT id, album FROM listens WHERE user_id=? AND title=? AND artist=? "
        "AND source=? AND started_at BETWEEN ? AND ? ORDER BY started_at DESC",
        (user_id, title, artist, source or "progress",
         db.to_db(started_at - delta), db.to_db(started_at + delta)),
    ):
        if artists.album_key(row["album"]) == artists.album_key(album):
            return row
    return None


def unknown_id(title, artist, album) -> str:
    return UNKNOWN_PREFIX + sha256("\n".join((title, artist, album)).encode("utf-8")).hexdigest()[:32]


def adopt_track(connection, user_id, listen):
    """Una escucha directa da el ID real a las reenviadas de la misma canción."""
    connection.execute(
        "UPDATE listens SET track_id = ?, artist_id = ?, album_id = ? "
        "WHERE user_id = ? AND track_id = ?",
        (listen["track_id"], listen["artist_id"], listen["album_id"], user_id,
         unknown_id(listen["title"], listen["artist"], listen["album"])),
    )


def _listen(item) -> dict:
    if not isinstance(item, dict) or not isinstance(item.get("track_metadata"), dict):
        raise schemas.ValidationError("Escucha sin track_metadata")
    metadata = item["track_metadata"]
    result = {}
    for name, key in (("title", "track_name"), ("artist", "artist_name"), ("album", "release_name")):
        value = metadata.get(key) or ""
        result[name] = schemas._text({key: value}, key).strip()
    if not result["title"] or not result["artist"]:
        raise schemas.ValidationError("track_name y artist_name son obligatorios")
    info = metadata.get("additional_info")
    info = info if isinstance(info, dict) else {}
    names = info.get("artist_names")
    first = names[0] if isinstance(names, list) and names else None
    result["main_artist"] = schemas._text({"artist_names": first}, "artist_names").strip() or None \
        if first else None
    duration, scale = info.get("duration_ms"), 1
    if duration is None:
        duration, scale = info.get("duration"), 1000
    # Se comprueba el tipo antes de multiplicar: una lista o un texto repetirían su contenido.
    if type(duration) not in (int, float) or not 0 < duration * scale <= 86400000:
        raise schemas.ValidationError("Falta la duración de la canción")
    result["duration_seconds"] = max(1, round(duration * scale / 1000))
    result["listened_seconds"] = ceil(min(result["duration_seconds"] / 2, 240))
    listened_at = item.get("listened_at")
    if type(listened_at) is not int or not 0 < listened_at < 2 ** 33:
        raise schemas.ValidationError("listened_at no es válido")
    result["started_at"] = datetime.fromtimestamp(listened_at, timezone.utc)
    return result


def store(connection, user_id, listen):
    # Sin error: Navidrome reintentaría o descartaría el lote entero.
    if (listen["listened_seconds"] < 30 or listen["duration_seconds"] > schemas.MAX_SONG_SECONDS
            or not schemas.plausible_listen(listen["started_at"])):
        return
    title, artist, album = listen["title"], listen["artist"], listen["album"]
    artists.remember(connection, user_id, artist, listen["main_artist"])
    if twin(connection, user_id, title, artist, listen["started_at"], album=album):
        return
    known = connection.execute(
        "SELECT track_id, artist_id, album_id FROM listens "
        "WHERE user_id = ? AND title = ? AND artist = ? AND album = ? AND source IN ('direct', 'progress') "
        "ORDER BY started_at DESC LIMIT 1", (user_id, title, artist, album),
    ).fetchone()
    started = listen["started_at"]
    values = dict(
        listen, id=str(uuid4()), user_id=user_id, source=SOURCE, version=None,
        event_id=str(uuid5(NAMESPACE_URL, "\n".join((user_id, title, artist, str(started))))),
        track_id=known["track_id"] if known else unknown_id(title, artist, album),
        artist_id=known["artist_id"] if known else None,
        album_id=known["album_id"] if known else None,
        started_at=db.to_db(started),
        scrobbled_at=db.to_db(started + timedelta(seconds=listen["listened_seconds"])),
    )
    connection.execute(
        f"INSERT INTO listens ({', '.join(values)}) VALUES ({', '.join(':' + name for name in values)}) "
        "ON CONFLICT (user_id, event_id) DO NOTHING", values
    )


def submit(connection, user_id, body):
    kind = body.get("listen_type")
    if kind == "playing_now":
        return
    items = body.get("payload")
    if kind not in ("single", "import") or not isinstance(items, list):
        raise schemas.ValidationError("listen_type o payload no válidos")
    for listen in [_listen(item) for item in items]:
        store(connection, user_id, listen)
