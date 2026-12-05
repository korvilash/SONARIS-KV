"""Artista principal de una canción con varios intérpretes.

Se usa el primero que indica Navidrome. Sin ese dato solo se corta por marcas
inequívocas: "," y "&" forman parte de nombres como "Tyler, The Creator"."""
import re

_REST = re.compile(r"(?:\s+[(\[]?(?:feat|ft|featuring)(?:\.|\s)|\s+[/•]\s+|;).*", re.IGNORECASE | re.DOTALL)


def main_artist(artist: str, listed: str = None) -> str:
    name = listed or artist
    return _REST.sub("", name).strip() or name


def remember(connection, user_id: str, artist: str, listed: str):
    """Las escuchas anteriores con el mismo crédito heredan el artista principal."""
    if listed:
        connection.execute(
            "UPDATE listens SET main_artist = ? WHERE user_id = ? AND artist = ? AND main_artist IS NULL",
            (listed, user_id, artist),
        )
