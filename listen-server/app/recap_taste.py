"""Géneros, edad musical y estado musical del Wrapped.

Todo sale de las escuchas guardadas y de las etiquetas de la biblioteca; lo que
no se sabe con seguridad se queda sin dato en vez de estimarse."""
from collections import Counter
from math import exp, log

from .artists import album_key, fold

# Grafías distintas de un mismo género.
ALIASES = {
    "hiphop": "hiphop", "hiphoprap": "hiphop", "raphiphop": "hiphop",
    "rnb": "r&b", "rb": "r&b", "rhythm&blues": "r&b",
    "electronica": "electronic", "electronicmusic": "electronic",
    "latinmusic": "latin", "musicalatina": "latin",
    "alternativeetindie": "alternative", "alternatifetinde": "alternative",
    "alternativemusic": "alternative", "alternativo": "alternative",
    "popmusic": "pop", "rockmusic": "rock", "regueton": "reggaeton", "reguetton": "reggaeton",
    "synthpop": "synthpop", "bandasonora": "soundtrack", "soundtracks": "soundtrack",
}
NOT_GENRES = {"", "other", "unknown", "otros", "desconocido", "music", "musica", "none"}
# Con menos escuchas, o menos parte de ellas con datos, no hay cifra fiable.
MIN_COVERED, MIN_COVERAGE = 10, 0.5
MIN_LISTENS_FOR_STATUS = 30
# Edad a la que se fija el gusto: lo que sonaba entonces es lo que se sigue escuchando.
LISTENING_AGE = 18
# Cuánto pesa en la edad cada año: el de la canción, el del debut y el del último álbum del artista.
RELEASE_WEIGHT, DEBUT_WEIGHT, LATEST_WEIGHT = 0.5, 0.1, 0.4


def genre_key(name: str) -> str:
    key = fold(name)
    return ALIASES.get(key, key)


def genres(listens: list, library) -> dict:
    """`listens`: filas con track_id, title y album. None si no hay biblioteca."""
    totals, spellings, covered = Counter(), {}, 0
    for listen in listens:
        song = library.details(listen["track_id"], listen["title"], listen["album"])
        found = {}
        for name in song["genres"] if song else ():
            key = genre_key(name)
            if key not in NOT_GENRES:
                found.setdefault(key, name.strip())
        if not found:
            continue
        covered += 1
        for key, name in found.items():
            totals[key] += 1
            spellings.setdefault(key, Counter())[name] += 1
    if not totals:
        return None
    ordered = sorted(totals.items(), key=lambda item: (-item[1], item[0]))
    return {
        "count": len(ordered),
        "coverage": covered / len(listens),
        "items": [{"name": sorted(spellings[key].items(), key=lambda item: (-item[1], item[0]))[0][0],
                   "listen_count": value, "share": value / covered} for key, value in ordered],
    }


def music_age(listens: list, library, debuts: dict, main_of, year: int, albums: dict = None) -> dict:
    """La edad que aparenta quien escucha esto en `year`.

    Cuenta de cuándo es cada canción, cuándo empezó su artista y cuándo sacó su
    último álbum: la música de una generación apunta a quien tenía 18 años entonces.
    `debuts`: artista plegado -> año de su primer lanzamiento, o None si no se sabe.
    `albums`: artista plegado -> año de su último álbum, si se sabe."""
    albums = albums or {}
    total, covered, release_sum, debut_sum = len(listens), 0, 0, 0
    per_artist, waiting, counted = {}, set(), []
    # Lo que se tiene en la biblioteca también dice hasta cuándo ha publicado cada artista.
    newest = {}
    for listen in listens:
        key = fold(main_of(listen["artist"], listen["main_artist"]))
        song = library.details(listen["track_id"], listen["title"], listen["album"])
        if song and song["year"]:
            newest[key] = max(newest.get(key, 0), song["year"])
    for listen in listens:
        name = main_of(listen["artist"], listen["main_artist"])
        key = fold(name)
        if key not in debuts:
            waiting.add(key)
            continue
        song = library.details(listen["track_id"], listen["title"], listen["album"])
        released, debut = song["year"] if song else None, debuts[key]
        if not released or not debut:
            continue
        # Un disco de la biblioteca anterior al debut anotado corrige el debut.
        debut = min(debut, released)
        covered += 1
        release_sum += released
        counted.append((key, released))
        entry = per_artist.setdefault(key, {"name": name, "debut": debut, "listen_count": 0, "years": 0, "release": 0})
        entry["debut"] = min(entry["debut"], debut)
        entry["listen_count"] += 1
        entry["years"] += released - debut
        entry["release"] += released
    reliable = covered >= MIN_COVERED and covered >= total * MIN_COVERAGE
    top = sorted(per_artist.values(), key=lambda entry: (-entry["listen_count"], entry["name"]))[:5]
    latest_of = {key: max(albums.get(key, 0), newest[key], entry["debut"]) for key, entry in per_artist.items()}
    anchor_sum = latest_sum = 0
    for key, released in counted:
        debut, latest = per_artist[key]["debut"], latest_of[key]
        debut_sum += debut
        latest_sum += latest
        anchor_sum += RELEASE_WEIGHT * released + DEBUT_WEIGHT * debut + LATEST_WEIGHT * latest
    age = None
    if reliable:
        age = min(90, max(12, int(LISTENING_AGE + year - anchor_sum / covered + 0.5)))
    return {
        "age": age,
        "release_year": int(release_sum / covered + 0.5) if reliable else None,
        "debut_year": int(debut_sum / covered + 0.5) if reliable else None,
        "latest_year": int(latest_sum / covered + 0.5) if reliable else None,
        "coverage": covered / total if total else 0,
        "pending_artists": len(waiting),
        "artists": [{"name": entry["name"], "debut": entry["debut"], "listen_count": entry["listen_count"],
                     "latest": max(albums.get(fold(entry["name"]), 0), newest[fold(entry["name"])], entry["debut"]),
                     "release_year": int(entry["release"] / entry["listen_count"] + 0.5),
                     "years": int(entry["years"] / entry["listen_count"] + 0.5)} for entry in top],
    }


def _level(value, low, high) -> float:
    return min(1.0, max(0.0, (value - low) / (high - low)))


def habits(listens: list, library, year: int, local) -> dict:
    """Cuándo y cómo suena la música. `local`: started_at guardado -> hora local."""
    night = morning = weekend = old = fresh = dated = runs = 0
    previous = None
    for listen in listens:
        moment = local(listen["started_at"])
        night += moment.hour < 6
        morning += 6 <= moment.hour < 10
        weekend += moment.weekday() >= 5
        song = library.details(listen["track_id"], listen["title"], listen["album"])
        released = song["year"] if song else None
        if released:
            dated += 1
            old += released <= year - 15
            fresh += released >= year - 1
        album = album_key(listen["album"])
        runs += bool(album) and previous is not None and album == previous[0] and listen["title"] != previous[1]
        previous = (album, listen["title"])
    total = len(listens) or 1
    known = dated >= MIN_COVERED and dated >= total * MIN_COVERAGE
    return {
        "night_share": night / total,
        "morning_share": morning / total,
        "weekend_share": weekend / total,
        "old_share": old / dated if known else 0,
        "fresh_share": fresh / dated if known else 0,
        "album_share": runs / total,
    }


def status(plays: int, artist_counts: list, unique_tracks: int, new_artists, genre_data,
           days_with_music: int, days_span: int, listened_seconds: int, habit_data: dict = None) -> dict:
    """Una categoría según los hábitos; gana el rasgo que más destaca."""
    artists = len(artist_counts)
    effective = 0.0
    if genre_data:
        total = sum(item["listen_count"] for item in genre_data["items"])
        effective = exp(-sum((item["listen_count"] / total) * log(item["listen_count"] / total)
                             for item in genre_data["items"]))
    metrics = {
        "top_artists_share": sum(sorted(artist_counts, reverse=True)[:5]) / plays if plays else 0,
        "repeat_share": 1 - unique_tracks / plays if plays else 0,
        "new_artists_share": None if new_artists is None or not artists else new_artists / artists,
        "effective_genres": effective,
        "genres": genre_data["count"] if genre_data else 0,
        "artists": artists,
        "tracks": unique_tracks,
        "days_share": min(1.0, days_with_music / days_span) if days_span else 0,
        "minutes_per_day": listened_seconds / 60 / days_with_music if days_with_music else 0,
        "top_artist_share": max(artist_counts, default=0) / plays if plays else 0,
        **(habit_data or {}),
    }
    scores = {
        "fiel": _level(metrics["top_artists_share"], 0.35, 0.85),
        "bucle": _level(metrics["repeat_share"], 0.35, 0.8),
        "explorador": 0 if metrics["new_artists_share"] is None
        else _level(metrics["new_artists_share"], 0.3, 0.85),
        "eclectico": _level(effective, 8, 24),
        "coleccionista": _level(unique_tracks / plays if plays else 0, 0.45, 0.9) * _level(unique_tracks, 40, 400),
        "incansable": (_level(metrics["days_share"], 0.5, 0.97) + _level(metrics["minutes_per_day"], 40, 180)) / 2,
        "superfan": _level(metrics["top_artist_share"], 0.18, 0.55),
        "noctambulo": _level(metrics.get("night_share", 0), 0.18, 0.55),
        "madrugador": _level(metrics.get("morning_share", 0), 0.25, 0.65),
        # Dos días de siete ya son el 29 %.
        "finde": _level(metrics.get("weekend_share", 0), 0.38, 0.65),
        "nostalgico": _level(metrics.get("old_share", 0), 0.25, 0.8),
        "estrenos": _level(metrics.get("fresh_share", 0), 0.35, 0.85),
        "albumero": _level(metrics.get("album_share", 0), 0.3, 0.75),
    }
    strength = 0.5
    if plays < MIN_LISTENS_FOR_STATUS:
        key = "estreno"
    else:
        key, strength = max(scores.items(), key=lambda item: item[1])
        if strength < 0.2:
            key, strength = "equilibrio", 0.5
    return {"key": key, "metrics": metrics, "strength": strength}
