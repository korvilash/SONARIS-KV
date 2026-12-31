"""Lectura opcional y de solo lectura de la biblioteca de Navidrome.

Aporta el artista del álbum, que no llega con las escuchas, y el ID actual de
una canción sustituida. Sin SONARIS_LISTEN_NAVIDROME_DB (o si no se puede
leer) los rankings funcionan solo con el historial."""
from collections import Counter
import json
import os
from pathlib import Path
import re
import sqlite3
import sys

from .artists import album_key, fold, lead, main_artist

VARIOUS = {"variousartists", "variosartistas", "va"}


class Library:
    def __init__(self, rows=()):
        self.album_names = {}
        self.songs = {}  # (título, álbum) -> [(artista principal, ID, álbum de Navidrome, nombre exacto)]
        self.albums = {}  # álbum de Navidrome -> (nombre, artista del álbum, primeros artistas)
        self.by_id = {}  # ID -> año de publicación y géneros
        self.by_name = {}  # (título, álbum) -> lo mismo, para escuchas sin ID
        for row in rows:
            song_id, title, artist, album, album_id, album_artist, participants = row[:7]
            if len(row) > 7:
                detail = {"year": _year(row[7:10]), "genres": _genres(row[10], row[11])}
                self.by_id[song_id] = detail
                self.by_name.setdefault((fold(title or ""), album_key(album)), detail)
            try:
                names = json.loads(participants or "{}").get("artist") or []
                first = names[0]["name"] if names else None
            except (ValueError, KeyError, TypeError, AttributeError):
                first = None
            first = main_artist(artist or "", first)
            if album_id and album:
                self.album_names[album_id] = album
            self.songs.setdefault((fold(title or ""), album_key(album)), []).append((first, song_id, album_id, fold(album or "")))
            self.albums.setdefault(album_id, (album_key(album), album_artist or "", Counter()))[2][first] += 1

    def details(self, song_id: str, title: str, album: str):
        return self.by_id.get(song_id) or self.by_name.get((fold(title or ""), album_key(album)))

    def song(self, title: str, album: str, artist: str, known: set):
        wanted = fold(artist)
        fallback = None
        for first, song_id, album_id, exact in self.songs.get((fold(title), album_key(album)), ()):
            if fold(lead(first, known)) == wanted:
                if exact == fold(album):
                    return song_id, album_id
                if fallback is None or song_id < fallback[0]:
                    fallback = song_id, album_id
        return fallback

    def album_artist(self, album_id, known: set) -> str:
        """El principal de un álbum colaborativo; vacío si es de varios artistas."""
        _name, credit, firsts = self.albums[album_id]
        if fold(credit) in VARIOUS:
            return ""
        # El primer intérprete de sus canciones respeta nombres como "Tyler, The Creator".
        for first, _count in firsts.most_common():
            if fold(credit).startswith(fold(first)):
                return lead(first, known)
        return lead(main_artist(credit), known)


_cache = (None, None)  # (ruta y fechas de la base, biblioteca leída)


def _year(values):
    """El año original manda sobre el de una reedición."""
    for value in values:
        if isinstance(value, int) and 1900 <= value <= 2100:
            return value
    return None


def _genres(tags, genre):
    try:
        names = [item.get("value") for item in json.loads(tags or "{}").get("genre") or []]
    except (ValueError, AttributeError, TypeError):
        names = []
    names = names or [genre]
    return [part.strip() for name in names if isinstance(name, str)
            for part in re.split(r"[;/|]|,\s", name) if part.strip()]


def _query(connection) -> str:
    present = {row[1] for row in connection.execute("PRAGMA table_info(media_file)")}
    extra = ", ".join(name if name in present else f"NULL AS {name}"
                      for name in ("original_year", "release_year", "year", "tags", "genre"))
    return ("SELECT id, title, artist, album, album_id, album_artist, participants, " + extra +
            " FROM media_file WHERE missing = 0")


def _stamp(path: str):
    files = [Path(path), Path(path + "-wal")]
    return (path,) + tuple((f.stat().st_mtime_ns, f.stat().st_size) for f in files if f.exists())


def load() -> Library:
    global _cache
    path = os.environ.get("SONARIS_LISTEN_NAVIDROME_DB", "").strip()
    if not path:
        return Library()
    try:
        stamp = _stamp(path)
        if _cache[0] == stamp:
            return _cache[1]
        connection = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
        try:
            catalog = Library(connection.execute(_query(connection)))
            _cache = (stamp, catalog)
            return catalog
        finally:
            connection.close()
    except (sqlite3.Error, OSError, ValueError) as error:
        print(f"No se pudo leer la biblioteca de Navidrome: {error}", file=sys.stderr)
        return Library()
