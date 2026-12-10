"""Año del primer lanzamiento oficial de cada artista, consultado en MusicBrainz.

Se envían a musicbrainz.org nombres de artistas, nada del usuario. Solo se da
por bueno un artista si alguno de sus discos coincide con uno de la biblioteca.
`SONARIS_LISTEN_MUSICBRAINZ=0` desactiva las consultas."""
from datetime import timedelta
import json
import os
import re
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from . import db
from .artists import fold

URL = "https://musicbrainz.org/ws/2/"
AGENT = "SonarisListen/1.0 (self-hosted music statistics)"
# MusicBrainz pide una petición por segundo como máximo.
PAUSE = 1.1
RETRY = {"ok": None, "unknown": timedelta(days=30), "error": timedelta(hours=6)}
_EDITION = re.compile(r"\s*[(\[].*?[)\]]|\s+-\s+(single|ep|deluxe.*|remaster.*)$", re.IGNORECASE)

_lock = threading.Lock()
_running = False


def enabled() -> bool:
    return os.environ.get("SONARIS_LISTEN_MUSICBRAINZ", "1").strip() != "0"


def release_key(title: str) -> str:
    return fold(_EDITION.sub("", title) or title)


def _get(path: str, **parameters) -> dict:
    parameters["fmt"] = "json"
    request = Request(URL + path + "?" + urlencode(parameters), headers={"User-Agent": AGENT})
    for attempt in range(4):
        time.sleep(PAUSE * (1 + 2 * attempt))
        try:
            with urlopen(request, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            # MusicBrainz responde 503 cuando está ocupado: se insiste con más calma.
            if error.code != 503 or attempt == 3:
                raise


def lookup(name: str, titles: set, get=_get):
    """Año de debut, o None si no se puede asegurar que es el mismo artista.

    `titles`: discos y canciones suyos que conocemos, ya pasados por release_key()."""
    quoted = name.replace("\\", " ").replace('"', " ")
    found = get("artist", query=f'artist:"{quoted}"', limit=8).get("artists") or []
    wanted = fold(name)
    candidates = [artist for artist in found
                  if wanted == fold(artist.get("name", ""))
                  or any(wanted == fold(alias.get("name", "")) for alias in artist.get("aliases") or ())]
    for artist in candidates[:3]:
        first, matches, offset = None, False, 0
        while offset < 600:
            page = get("release-group", artist=artist["id"], limit=100, offset=offset,
                       **{"release-group-status": "website-default"})
            groups = page.get("release-groups") or []
            for group in groups:
                if group.get("primary-type") not in ("Album", "EP", "Single"):
                    continue
                if "Demo" in (group.get("secondary-types") or ()):
                    continue
                matches = matches or release_key(group.get("title", "")) in titles
                year = str(group.get("first-release-date") or "")[:4]
                if year.isdigit() and 1900 <= int(year) <= db.now().year:
                    first = int(year) if first is None else min(first, int(year))
            offset += len(groups)
            if not groups or offset >= page.get("release-group-count", 0):
                break
        if matches and first:
            return first
    return None


def known(connection) -> dict:
    """Artistas ya resueltos. Los que toca reintentar se consideran pendientes."""
    moment = db.now()
    result = {}
    for row in connection.execute("SELECT artist_key, year, status, checked_at FROM artist_debuts"):
        wait = RETRY.get(row["status"])
        if wait is None or moment - db.from_db(row["checked_at"]) < wait:
            result[row["artist_key"]] = row["year"]
    return result


def save(path, key: str, name: str, year, state: str):
    with db.connect(path) as connection:
        connection.execute(
            "INSERT OR REPLACE INTO artist_debuts (artist_key, name, year, status, checked_at) "
            "VALUES (?, ?, ?, ?, ?)", (key, name, year, state, db.to_db(db.now())))


def resolve(path, wanted: dict, get=_get, report=None) -> int:
    """`wanted`: artista plegado -> (nombre, títulos). Devuelve cuántos años encontró."""
    found, failures = 0, 0
    for key, (name, titles) in wanted.items():
        try:
            year = lookup(name, titles, get)
        except (OSError, ValueError) as error:
            save(path, key, name, None, "error")
            failures += 1
            print(f"MusicBrainz no respondió para un artista: {error}", file=sys.stderr)
            if failures >= 5:
                break
            continue
        failures = 0
        found += year is not None
        save(path, key, name, year, "ok" if year else "unknown")
        if report:
            report(name, year)
    return found


def resolve_in_background(path, wanted: dict):
    """Un solo hilo a la vez; el Wrapped no espera a que termine."""
    global _running
    if not wanted or not enabled():
        return
    with _lock:
        if _running:
            return
        _running = True

    def work():
        global _running
        try:
            resolve(path, wanted)
        finally:
            _running = False

    threading.Thread(target=work, daemon=True).start()
