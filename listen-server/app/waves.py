"""Referencias permanentes de Sonaris Waves. Navidrome sigue autorizando cada lectura."""
from hashlib import sha256
import re
import secrets

from . import accounts
from .identity import identity_key


def library(server):
    scheme, host, path, _ = identity_key(server, "")
    return sha256(f"{scheme}://{host}{path}".encode()).hexdigest()[:32]


def exchange(connection, user, payload):
    """Solo acepta referencias opacas de una biblioteca de la cuenta autenticada."""
    if not isinstance(payload, dict) or set(payload) not in ({"link"}, {"code"}):
        raise ValueError
    libraries = {library(url) for url in [user["navidrome_server"]] + accounts.aliases(connection, user["id"])}
    if "code" in payload:
        code = payload["code"]
        if not isinstance(code, str) or not re.fullmatch(r"1[0-3][a-f0-9]{14}", code):
            raise ValueError
        row = connection.execute("SELECT library, link FROM waves WHERE code = ?", (code,)).fetchone()
        if not row or row["library"] not in libraries:
            return None
        return {"link": row["link"]}

    link = payload["link"]
    match = isinstance(link, str) and re.fullmatch(r"sonaris://v1/([0-9a-f]{32})/([sapr])/[A-Za-z0-9_-]{1,128}", link)
    if not match or match[1] not in libraries:
        raise ValueError
    # Dos clientes pueden abrir el mismo elemento por primera vez a la vez.
    connection.execute("BEGIN IMMEDIATE")
    existing = connection.execute("SELECT code FROM waves WHERE link = ?", (link,)).fetchone()
    if existing:
        return {"code": existing["code"]}
    for _ in range(5):
        code = "1" + str("sapr".index(match[2])) + secrets.token_hex(7)
        if connection.execute("INSERT OR IGNORE INTO waves (code, library, link) VALUES (?, ?, ?)",
                              (code, match[1], link)).rowcount:
            return {"code": code}
    raise RuntimeError("No se pudo asignar un identificador de onda")
