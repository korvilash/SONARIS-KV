"""Usuarios, tokens y códigos. Solo se guardan hashes de tokens y códigos."""
from datetime import timedelta
from hashlib import sha256
import re
import secrets
import sqlite3
from uuid import uuid4

from .db import now, to_db
from .identity import identity_key

PAIR_MINUTES = 15


class AccountError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def digest(secret: str) -> str:
    return sha256(secret.encode("utf-8")).hexdigest()


def normalize_code(code: str) -> str:
    """Los códigos numéricos se pueden escribir con espacios o guiones."""
    code = code.strip()
    compact = re.sub(r"[\s-]", "", code)
    return compact if re.fullmatch(r"[0-9]{8}", compact) else code


def find_user(connection, server: str, username: str):
    wanted = identity_key(server, username)
    # Primero las URL principales y después las alternativas de cada cuenta.
    candidates = connection.execute(
        "SELECT *, navidrome_server AS url, 0 AS alias FROM users UNION ALL "
        "SELECT users.*, identity_aliases.navidrome_server, 1 FROM identity_aliases "
        "JOIN users ON users.id = user_id ORDER BY alias, created_at, id"
    ).fetchall()
    matches = []
    for row in candidates:
        try:
            if identity_key(row["url"], row["navidrome_username"]) == wanted:
                matches.append(row)
        except ValueError:
            continue
    # Bases anteriores pueden tener dos cuentas que solo difieren en mayúsculas: manda la exacta.
    exact = [row for row in matches if row["navidrome_username"] == username.strip()]
    return (exact or matches or [None])[0]


def aliases(connection, user_id: str) -> list:
    return [row[0] for row in connection.execute(
        "SELECT navidrome_server FROM identity_aliases WHERE user_id = ? ORDER BY navidrome_server",
        (user_id,),
    )]


def add_alias(connection, user_id: str, server: str):
    """Otra URL del mismo Navidrome para una cuenta. Nunca descarta escuchas."""
    user = connection.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        raise AccountError(404, f"No existe el usuario {user_id}.")
    other = find_user(connection, server, user["navidrome_username"])
    if other is not None:
        if other["id"] == user_id:
            return
        listens = connection.execute("SELECT count(*) FROM listens WHERE user_id = ?", (other["id"],))
        if listens.fetchone()[0]:
            raise AccountError(409, "Esa URL ya tiene otra cuenta con escuchas; no se unen automáticamente.")
        # Cuenta vacía creada al emparejar con la otra URL: sus dispositivos pasan a esta.
        connection.execute("UPDATE api_tokens SET user_id = ? WHERE user_id = ?", (user_id, other["id"]))
        connection.execute("DELETE FROM users WHERE id = ?", (other["id"],))
    connection.execute(
        "INSERT INTO identity_aliases (user_id, navidrome_server, created_at) VALUES (?, ?, ?)",
        (user_id, server, to_db(now())),
    )


def create_user(connection, server: str, username: str) -> str:
    user_id = str(uuid4())
    connection.execute(
        "INSERT INTO users (id, navidrome_server, navidrome_username, created_at) VALUES (?, ?, ?, ?)",
        (user_id, server, username, to_db(now())),
    )
    return user_id


def issue_token(connection, user_id: str, label: str):
    raw_token = secrets.token_urlsafe(48)
    token_id = str(uuid4())
    connection.execute(
        "INSERT INTO api_tokens (id, user_id, label, token_hash, created_at) VALUES (?, ?, ?, ?, ?)",
        (token_id, user_id, label, digest(raw_token), to_db(now())),
    )
    return token_id, raw_token


def create_code(connection, kind: str, lifetime: timedelta):
    """kind="pair": dispositivo propio, puede unirse a una cuenta existente.
    kind="invite": otra persona, solo puede crear una cuenta nueva."""
    current = now()
    if kind == "pair":
        # Solo queda activo el último código de emparejamiento.
        connection.execute("DELETE FROM registration_invites WHERE kind = 'pair'")
    while True:
        code = f"{secrets.randbelow(10 ** 8):08d}" if kind == "pair" else secrets.token_urlsafe(32)
        code_id = str(uuid4())
        expires_at = current + lifetime
        try:
            connection.execute(
                "INSERT INTO registration_invites (id, code_hash, created_at, expires_at, kind) "
                "VALUES (?, ?, ?, ?, ?)",
                (code_id, digest(code), to_db(current), to_db(expires_at), kind),
            )
        except sqlite3.IntegrityError:
            continue
        return code_id, code, expires_at


def redeem_code(connection, code: str, server: str, username: str, label: str) -> dict:
    current = to_db(now())
    code_hash = digest(normalize_code(code))
    # El UPDATE es lo primero: toma el bloqueo de escritura y consume el código
    # de forma atómica. Cualquier error posterior lo revierte.
    consumed = connection.execute(
        "UPDATE registration_invites SET consumed_at = ? WHERE code_hash = ? "
        "AND consumed_at IS NULL AND revoked_at IS NULL AND expires_at > ?",
        (current, code_hash, current),
    )
    if consumed.rowcount != 1:
        raise AccountError(400, "El código no es válido o ha caducado.")
    kind = connection.execute(
        "SELECT kind FROM registration_invites WHERE code_hash = ?", (code_hash,)
    ).fetchone()[0]
    user = find_user(connection, server, username)
    if user is not None and kind != "pair":
        raise AccountError(409, "Esta identidad ya tiene una cuenta Listen.")
    if user is None:
        user_id = create_user(connection, server, username)
    else:
        user_id = user["id"]
        server, username = user["navidrome_server"], user["navidrome_username"]
    _token_id, raw_token = issue_token(connection, user_id, label)
    return {
        "user_id": user_id,
        "token": raw_token,
        "navidrome_server": server,
        "navidrome_username": username,
        "kind": kind,
    }
