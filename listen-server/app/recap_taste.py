"""Géneros, edad musical y estado musical del Wrapped.

Todo sale de las escuchas guardadas y de las etiquetas de la biblioteca; lo que
no se sabe con seguridad se queda sin dato en vez de estimarse."""
from collections import Counter
from math import exp, log

from .artists import fold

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


def music_age(listens: list, library, debuts: dict, main_of) -> dict:
    """Años de trayectoria que llevaba cada artista cuando publicó lo que escuchaste.

    `debuts`: artista plegado -> año de su primer lanzamiento, o None si no se sabe."""
    total, covered, weight, release_sum = len(listens), 0, 0, 0
    per_artist, waiting = {}, set()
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
        weight += released - debut
        release_sum += released
        entry = per_artist.setdefault(key, {"name": name, "debut": debut, "listen_count": 0, "years": 0, "release": 0})
        entry["debut"] = min(entry["debut"], debut)
        entry["listen_count"] += 1
        entry["years"] += released - debut
        entry["release"] += released
    reliable = covered >= MIN_COVERED and covered >= total * MIN_COVERAGE
    top = sorted(per_artist.values(), key=lambda entry: (-entry["listen_count"], entry["name"]))[:5]
    return {
        "age": int(weight / covered + 0.5) if reliable else None,
        "release_year": int(release_sum / covered + 0.5) if reliable else None,
        "coverage": covered / total if total else 0,
        "pending_artists": len(waiting),
        "artists": [{"name": entry["name"], "debut": entry["debut"], "listen_count": entry["listen_count"],
                     "release_year": int(entry["release"] / entry["listen_count"] + 0.5),
                     "years": int(entry["years"] / entry["listen_count"] + 0.5)} for entry in top],
    }


def _level(value, low, high) -> float:
    return min(1.0, max(0.0, (value - low) / (high - low)))


def status(plays: int, artist_counts: list, unique_tracks: int, new_artists, genre_data,
           days_with_music: int, days_span: int, listened_seconds: int) -> dict:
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
    }
    scores = {
        "fiel": _level(metrics["top_artists_share"], 0.35, 0.85),
        "bucle": _level(metrics["repeat_share"], 0.35, 0.8),
        "explorador": 0 if metrics["new_artists_share"] is None
        else _level(metrics["new_artists_share"], 0.3, 0.85),
        "eclectico": _level(effective, 8, 24),
        "coleccionista": _level(unique_tracks / plays if plays else 0, 0.45, 0.9) * _level(unique_tracks, 40, 400),
        "incansable": (_level(metrics["days_share"], 0.5, 0.97) + _level(metrics["minutes_per_day"], 40, 180)) / 2,
    }
    if plays < MIN_LISTENS_FOR_STATUS:
        key = "estreno"
    else:
        key, best = max(scores.items(), key=lambda item: item[1])
        if best < 0.2:
            key = "equilibrio"
    return {"key": key, "metrics": metrics}
