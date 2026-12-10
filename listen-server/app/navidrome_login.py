"""Entrada sin código: se comprueba la sesión contra el Navidrome del propietario.

La app envía una prueba Subsonic (`md5(contraseña + sal)` y la sal), nunca la
contraseña. No se guarda ni se registra, y solo se envía a direcciones que ha
fijado quien administra el servidor, nunca a una que proponga la app."""
import json
import os
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, build_opener

from . import accounts
from .identity import identity_key


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


def configured_url() -> str:
    return os.environ.get("SONARIS_LISTEN_NAVIDROME_URL", "").strip().rstrip("/")


def trusted_urls(connection) -> list:
    """SONARIS_LISTEN_NAVIDROME_URL y las direcciones de las cuentas administradoras."""
    trusted = [configured_url()] if configured_url() else []
    for row in connection.execute("SELECT * FROM users WHERE is_admin = 1 ORDER BY created_at").fetchall():
        trusted += [row["navidrome_server"]] + accounts.aliases(connection, row["id"])
    return trusted


def check_url(connection, server: str):
    """La dirección donde comprobar a `server`, o None si no es de confianza.

    De confianza: SONARIS_LISTEN_NAVIDROME_URL y las de las cuentas administradoras."""
    wanted = identity_key(server, "")
    for url in trusted_urls(connection):
        if identity_key(url, "") == wanted:
            # La variable permite que este equipo llegue a Navidrome por otra ruta.
            return configured_url() or url
    return None


def verify(url: str, username: str, salt: str, token: str) -> bool:
    """True si Navidrome acepta la prueba. OSError o ValueError si no responde bien."""
    query = urlencode({"u": username, "t": token, "s": salt, "v": "1.16.1",
                       "c": "SonarisListen", "f": "json"})
    with build_opener(_NoRedirect).open(f"{url}/rest/ping.view?{query}", timeout=10) as response:
        result = json.load(response)
    if not isinstance(result, dict) or not isinstance(result.get("subsonic-response"), dict):
        raise ValueError("Respuesta no válida de Navidrome")
    return result["subsonic-response"].get("status") == "ok"
