"""Perfiles y amistades de Social, guardados en Listen y no en playlists de Navidrome.

Cada cuenta solo se modifica a sí misma: la identidad sale del token. Una amistad
necesita que las dos partes la pidan, y la canción actual solo la ven los amigos."""
from datetime import datetime, timezone
import json
import unicodedata

from . import accounts, navidrome_login
from .identity import identity_key

ONLINE_SECONDS = 35
MAX_LINKS = 100


class SocialError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def now() -> float:
    return datetime.now(timezone.utc).timestamp()


def nick_key(nickname: str) -> str:
    """Iguala mayúsculas, tildes y espacios para que no haya nicks que parezcan el mismo."""
    plain = unicodedata.normalize("NFKD", nickname)
    return "".join(
        char for char in plain
        if not unicodedata.combining(char) and not char.isspace()
        and unicodedata.category(char) != "Cf"
    ).casefold()


def check_nickname(value) -> str:
    nickname = " ".join(value.split()) if isinstance(value, str) else ""
    if (not 2 <= len(nickname) <= 24 or len(nick_key(nickname)) < 2
            or any(unicodedata.category(char).startswith("C") for char in nickname)):
        raise SocialError(422, "El nick debe tener entre 2 y 24 caracteres.")
    return nickname


def member(connection, user) -> tuple:
    """(comunidad, usuario). Todas las direcciones del Navidrome propio son la misma comunidad."""
    urls = [user["navidrome_server"]] + accounts.aliases(connection, user["id"])
    community = ""
    if not any(navidrome_login.check_url(connection, url) for url in urls):
        community = "|".join(identity_key(user["navidrome_server"], ""))
    else:
        _adopt(connection, urls + navidrome_login.trusted_urls(connection))
    return community, user["navidrome_username"].strip().lower()


def _adopt(connection, urls):
    """Perfiles y amistades creados antes de marcar el Navidrome como propio."""
    for url in urls:
        old = "|".join(identity_key(url, ""))
        if connection.execute("SELECT 1 FROM social_profiles WHERE community = ?", (old,)).fetchone():
            for table in ("social_profiles", "social_links", "social_blocks", "social_mail", "social_blends", "music_requests", "daily_answers"):
                connection.execute(f"UPDATE OR IGNORE {table} SET community = '' WHERE community = ?", (old,))


def _profile(connection, community, name):
    return connection.execute(
        "SELECT * FROM social_profiles WHERE community = ? AND username = ?", (community, name)
    ).fetchone()


def _link(connection, community, me, other):
    return connection.execute(
        "SELECT * FROM social_links WHERE community = ? AND low = ? AND high = ?",
        (community, *sorted((me, other))),
    ).fetchone()


def _store_link(connection, community, me, other, state, requester):
    connection.execute(
        "INSERT OR REPLACE INTO social_links (community, low, high, state, requester) VALUES (?, ?, ?, ?, ?)",
        (community, *sorted((me, other)), state, requester),
    )


def _delete_link(connection, community, me, other):
    connection.execute(
        "DELETE FROM social_links WHERE community = ? AND low = ? AND high = ?",
        (community, *sorted((me, other))),
    )


def snapshot(connection, user) -> dict:
    community, me = member(connection, user)
    own = _profile(connection, community, me)
    links = {}
    for row in connection.execute(
        "SELECT * FROM social_links WHERE community = ? AND (low = ? OR high = ?)", (community, me, me)
    ):
        links[row["high"] if row["low"] == me else row["low"]] = row
    hidden = {r[0] for r in connection.execute(
        "SELECT username FROM social_blocks WHERE community=? AND target=?", (community, me))}
    users = []
    moment = now()
    if own is not None:
        for row in connection.execute(
            "SELECT * FROM social_profiles WHERE community = ? AND username <> ? ORDER BY nick_key",
            (community, me),
        ):
            if row["username"] in hidden:
                continue
            link = links.get(row["username"])
            state = link["state"] if link else None
            mine = bool(link) and link["requester"] == me
            friend = state == "friends"
            online = moment - row["last_seen"] < ONLINE_SECONDS
            users.append({
                "username": row["display_name"],
                "nickname": row["nickname"],
                "online": friend and online,
                "isFriend": friend,
                "requested": mine and state in ("pending", "rejected"),
                "declined": mine and state == "rejected",
                "incomingRequest": state == "pending" and not mine,
                "listening": json.loads(row["listening"]) if friend and online and row["listening"] else None,
            })
    return {
        "username": user["navidrome_username"],
        "profile": None if own is None else {"nickname": own["nickname"]},
        "users": users,
    }


def _save_nickname(connection, community, me, display_name, value, create):
    nickname = check_nickname(value)
    key = nick_key(nickname)
    own = _profile(connection, community, me)
    if create and own is not None:
        raise SocialError(409, "Esta cuenta ya tiene un perfil social.")
    if not create and own is None:
        raise SocialError(409, "Primero crea tu perfil social.")
    taken = connection.execute(
        "SELECT community, username FROM social_profiles WHERE nick_key = ?", (key,)
    ).fetchone()
    if taken is not None and tuple(taken) != (community, me):
        raise SocialError(409, "Ese nick ya está en uso.")
    if create:
        connection.execute(
            "INSERT INTO social_profiles (community, username, display_name, nickname, nick_key, last_seen) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (community, me, display_name, nickname, key, now()),
        )
    else:
        connection.execute(
            "UPDATE social_profiles SET nickname = ?, nick_key = ? WHERE community = ? AND username = ?",
            (nickname, key, community, me),
        )


def _ask(connection, community, me, other):
    if blocked(connection, community, me, other):
        return
    link = _link(connection, community, me, other)
    if link is not None and link["state"] == "friends":
        return
    if link is not None and link["requester"] != me:
        # La otra parte ya lo había pedido: ahora lo quieren las dos.
        _store_link(connection, community, me, other, "friends", link["requester"])
        return
    if link is None:
        count = connection.execute(
            "SELECT count(*) FROM social_links WHERE community = ? AND (low = ? OR high = ?)",
            (community, me, me),
        ).fetchone()[0]
        if count >= MAX_LINKS:
            raise SocialError(409, "Se alcanzó el límite de perfiles relacionados.")
        _store_link(connection, community, me, other, "pending", me)


def _listening(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise SocialError(422, "La canción actual no es válida.")
    result = {name: str(value.get(name) or "")[:200] for name in ("id", "title", "artist", "album", "coverArt")}
    result["playing"] = value.get("playing") is True
    for name in ("positionSeconds", "durationSeconds"):
        number = value.get(name)
        valid = isinstance(number, (int, float)) and 0 <= number < 10 ** 7
        result[name] = number if valid else 0
    return json.dumps(result)


def blocked(connection, community, me, other):
    return connection.execute(
        "SELECT 1 FROM social_blocks WHERE community=? AND "
        "((username=? AND target=?) OR (username=? AND target=?))",
        (community, me, other, other, me)).fetchone()


def change(connection, user, payload: dict) -> dict:
    community, me = member(connection, user)
    action = payload.get("action")
    if action in ("create", "nickname"):
        _save_nickname(connection, community, me, user["navidrome_username"],
                       payload.get("nickname"), action == "create")
    if _profile(connection, community, me) is None:
        raise SocialError(409, "Primero crea tu perfil social.")
    connection.execute("UPDATE social_profiles SET account=? WHERE community=? AND username=? AND account IS NULL",
                       (user["id"], community, me))
    if action in ("create", "nickname"):
        return snapshot(connection, user)
    if action == "music":
        if payload.get("op") == "requests":
            from . import music_requests
            return music_requests.handle(connection, community, user, payload)
        if payload.get("op") in ("fans", "daily", "capsules"):
            from . import community as features
            return features.handle(connection, community, me, user["id"], payload)
        from . import social_music
        return social_music.handle(connection, community, me, payload)
    if action in ("presence", "offline"):
        online = action == "presence"
        connection.execute(
            "UPDATE social_profiles SET last_seen = ?, listening = ? WHERE community = ? AND username = ?",
            (now() if online else 0, _listening(payload.get("listening")) if online else None, community, me),
        )
    elif action == "import":
        # Amistades que estaban en la playlist antigua: valen como solicitud, así que
        # solo se completan cuando la otra persona también las trae.
        targets = payload.get("targets")
        if not isinstance(targets, list) or len(targets) > MAX_LINKS:
            raise SocialError(422, "La lista de amistades no es válida.")
        for target in targets:
            if isinstance(target, str) and 0 < len(target) <= 255 and target.strip().lower() != me:
                _ask(connection, community, me, target.strip().lower())
    else:
        target = payload.get("target")
        other = target.strip().lower() if isinstance(target, str) else ""
        if not other or other == me or _profile(connection, community, other) is None:
            raise SocialError(404, "No se encontró ese perfil.")
        link = _link(connection, community, me, other)
        if blocked(connection, community, me, other):
            raise SocialError(403, "Perfil bloqueado.")
        theirs = bool(link) and link["requester"] != me
        if action == "request":
            _ask(connection, community, me, other)
        elif action in ("accept", "reject"):
            if not (theirs and link["state"] == "pending"):
                raise SocialError(409, "No hay una solicitud pendiente de ese perfil.")
            _store_link(connection, community, me, other,
                        "friends" if action == "accept" else "rejected", other)
        elif action == "cancel":
            if link and not theirs and link["state"] != "friends":
                _delete_link(connection, community, me, other)
        elif action == "remove":
            if not (link and link["state"] == "friends"):
                raise SocialError(409, "Ese perfil no está en tu lista de amigos.")
            _delete_link(connection, community, me, other)
            from . import social_music
            social_music.disconnect(connection, community, me, other)
        else:
            raise SocialError(422, "Acción no válida.")
    return snapshot(connection, user)
