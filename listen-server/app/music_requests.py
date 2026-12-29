"""Peticiones de canciones. La transacción de Social serializa los cambios."""
import json
import time
import unicodedata
from urllib.parse import urlsplit

from .social import SocialError


def field(data, key, limit=200, optional=False):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or (not optional and not value.strip()):
        raise SocialError(422, "Revisa los campos obligatorios y su longitud.")
    return value.strip()


def normalize(value):
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def submit(db, community, account, data):
    title, artist = field(data, "title"), field(data, "artist")
    url = field(data, "url", 2048, True)
    if url:
        try:
            link = urlsplit(url)
            if (link.scheme != "https" or link.netloc.lower() != "music.youtube.com"
                    or not link.path.strip("/") or any(c.isspace() or ord(c) < 32 for c in url)):
                raise ValueError
        except ValueError:
            raise SocialError(422, "Usa un enlace HTTPS de music.youtube.com.")
    key = json.dumps([normalize(title), normalize(artist)])
    row = db.execute("""SELECT id,url FROM music_requests WHERE community=? AND match_key=?
                        AND status IN ('pending','working')""", (community, key)).fetchone()
    if row:
        rid = row["id"]
        if url and not row["url"]:
            db.execute("UPDATE music_requests SET url=? WHERE id=?", (url, rid))
    else:
        rid = db.execute("""INSERT INTO music_requests(community,title,artist,match_key,url)
                            VALUES(?,?,?,?,?)""", (community, title, artist, key, url)).lastrowid
    if not db.execute("INSERT OR IGNORE INTO request_members(request_id,account,created) VALUES(?,?,?)",
                      (rid, account, time.time())).rowcount:
        raise SocialError(409, "Ya has solicitado esta canción.")


def change(db, community, user, data, action):
    rid = data.get("id")
    if type(rid) is not int or not 0 < rid < 2**63:
        raise SocialError(422, "Petición no válida.")
    row = db.execute("SELECT * FROM music_requests WHERE community=? AND id=?", (community, rid)).fetchone()
    if action != "cancel" and not user["is_admin"]:
        raise SocialError(403, "Solo para administradores.")
    if not row or row["revision"] != data.get("revision") or row["status"] not in ("pending", "working"):
        raise SocialError(409, "La petición ha cambiado. Actualiza la lista.")
    if action == "cancel":
        if row["status"] != "pending" or not db.execute(
                "DELETE FROM request_members WHERE request_id=? AND account=?", (rid, user["id"])).rowcount:
            raise SocialError(403, "Solo puedes cancelar tus peticiones pendientes.")
        db.execute("""UPDATE music_requests SET status='cancelled',revision=revision+1
                      WHERE id=? AND NOT EXISTS(SELECT 1 FROM request_members WHERE request_id=?)""", (rid, rid))
        return
    if action not in ("working", "available", "rejected") or action == row["status"]:
        raise SocialError(422, "Estado no válido.")
    song = field(data, "song", 255) if action == "available" else ""
    reason = field(data, "reason", 300, True) if action == "rejected" else ""
    db.execute("""UPDATE music_requests SET status=?, handler=?, song=?, reason=?, revision=revision+1
                  WHERE id=?""", (action, user["navidrome_username"], song, reason, rid))
    db.execute("UPDATE request_members SET unread=1 WHERE request_id=?", (rid,))


def handle(db, community, user, data):
    action = data.get("operation", "list")
    account, admin = user["id"], bool(user["is_admin"])
    if action == "submit":
        submit(db, community, account, data)
    elif action in ("cancel", "working", "available", "rejected"):
        change(db, community, user, data, action)
    elif action not in ("list", "summary"):
        raise SocialError(422, "Acción no válida.")
    pending = db.execute("SELECT count(*) FROM music_requests WHERE community=? AND status='pending'",
                         (community,)).fetchone()[0] if admin else 0
    if action == "summary":
        unread = db.execute("""SELECT count(*) FROM request_members m JOIN music_requests r ON r.id=m.request_id
                               WHERE account=? AND community=? AND unread=1""", (account, community)).fetchone()[0]
        return dict(pending=pending, unread=unread)
    rows = db.execute("""SELECT r.*,m.account,m.created,m.unread,u.navidrome_username AS requester
                         FROM music_requests r JOIN request_members m ON m.request_id=r.id
                         JOIN users u ON u.id=m.account WHERE community=? AND (? OR m.account=?)
                         ORDER BY r.id DESC,m.created""", (community, admin, account))
    groups = {}
    for row in rows:
        item = groups.setdefault(row["id"], {k: row[k] for k in (
            "id", "title", "artist", "status", "handler", "reason", "song", "revision", "created")})
        if admin:
            item.setdefault("members", []).append(row["requester"])
            item["url"] = row["url"]
        if row["account"] == account:
            item.update(mine=True, unread=bool(row["unread"]), created=row["created"])
    db.execute("""UPDATE request_members SET unread=0 WHERE account=? AND unread=1
                  AND request_id IN (SELECT id FROM music_requests WHERE community=?)""", (account, community))
    return dict(admin=admin, pending=pending, items=list(groups.values()))
