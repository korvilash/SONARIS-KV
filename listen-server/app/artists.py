"""Artista principal de una canción con varios intérpretes.

Los rankings se calculan al consultar: mejorar estas reglas corrige también el
historial, que guarda siempre el crédito original."""
from collections import Counter
from functools import lru_cache
import re
import unicodedata

# Marcas que siempre separan al invitado.
_REST = re.compile(r"(?:\s+[(\[]?(?:feat|ft|featuring)(?:\.|\s)|\s+w/\s*|\s+[/•]\s+|;).*", re.IGNORECASE | re.DOTALL)
# Pueden ser parte de un nombre ("Tyler, The Creator"): solo separan si lo de
# delante es un artista que ya aparece solo en el historial.
_MAYBE = re.compile(r"\s*[,&+×]\s*|\s+(?:x|y|and|con|with|vs\.?)\s+", re.IGNORECASE)


# Se llama millones de veces con los mismos nombres al calcular un historial grande.
@lru_cache(maxsize=65536)
def fold(name: str) -> str:
    """Compara sin mayúsculas, acentos ni puntuación: "J.Balvin" es "J Balvin"."""
    text = unicodedata.normalize("NFKD", name).casefold()
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"\s+(?:y|and)\s+", "&", text)
    # "$" y "!" distinguen nombres reales; un nombre solo de símbolos se deja igual.
    return re.sub(r"[^\w$!&]|_", "", text) or text

# Solo una marca de edición al final. No quitar números, años, live o remix.
_DELUXE = re.compile(
    r"(?:[\s:–—-]+[\[(]?|[\[(])\s*(?:(?:edici[oó]n|edition|versi[oó]n)\s+)?"
    r"deluxe(?:\s+(?:edici[oó]n|edition|versi[oó]n))?\s*[\])]?$", re.I)


@lru_cache(maxsize=16384)
def album_key(name: str) -> str:
    name = unicodedata.normalize("NFC", name or "").strip()
    return fold(_DELUXE.sub("", name).strip() or name)



def main_artist(artist: str, listed: str = None) -> str:
    # Una lista que no coincide con el crédito viene de etiquetas contradictorias.
    if listed and fold(listed) not in fold(artist):
        listed = None
    name = listed or artist
    return _REST.sub("", name).strip() or name


def lead(name: str, known: set) -> str:
    for separator in _MAYBE.finditer(name):
        first = name[:separator.start()].strip()
        if first and fold(first) in known:
            return first
    return name


def prepare(connection, user_id: str, *, wrapped=False):
    """Define main_artist_of() en SQL con lo que se sabe del historial de la cuenta."""
    condition = ""
    if wrapped:
        from .editions import IN_SEASON
        condition = " AND " + IN_SEASON
    rows = connection.execute(
        f"SELECT artist, main_artist, count(*) FROM listens WHERE user_id = ?{condition} GROUP BY 1, 2", (user_id,)
    ).fetchall()
    names = {(row[0], row[1]): main_artist(row[0], row[1]) for row in rows}
    known = {fold(name) for name in names.values() if not _MAYBE.search(name)}
    names = {pair: lead(name, known) for pair, name in names.items()}
    # Quien pregunta solo con el crédito (sin lista de artistas) debe obtener el mismo
    # artista principal que la escucha que sí la traía.
    for (credit, listed), name in list(names.items()):
        if listed:
            names.setdefault((credit, None), name)
    spellings = Counter()
    for row in rows:
        spellings[names[(row[0], row[1])]] += row[2]
    # De cada artista se muestra la grafía más escuchada.
    best = {}
    for name, _count in sorted(spellings.items(), key=lambda item: (-item[1], item[0])):
        best.setdefault(fold(name), name)
    def main_of(artist, listed):
        return best.get(fold(names.get((artist, listed), artist)), artist)

    connection.create_function("main_artist_of", 2, main_of)
    connection.create_function("fold_of", 1, fold)
    connection.create_function("album_key", 1, album_key)
    return main_of, known


def remember(connection, user_id: str, artist: str, listed: str):
    """Las escuchas anteriores con el mismo crédito heredan el artista principal."""
    if listed:
        connection.execute(
            "UPDATE listens SET main_artist = ? WHERE user_id = ? AND artist = ? AND main_artist IS NULL",
            (listed, user_id, artist),
        )
