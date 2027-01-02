"""Social musical. Las lecturas se autorizan de nuevo en cada petición."""
from datetime import timedelta
import json

from . import db, editions, library, recap_taste, social, stats
from .artists import fold, album_key

AVATARS = ("explorador", "noctambulo", "albumero", "bucle", "fiel", "estreno",
           "incansable", "coleccionista", "eclectico", "equilibrio", "superfan", "madrugador", "finde", "nostalgico", "estrenos")


def require(ok, message="Solicitud social no válida.", code=422):
    if not ok:
        raise social.SocialError(code, message)


def text(value, limit=200):
    require(isinstance(value, str) and len(value) <= limit)
    return value.strip()


def item(value):
    require(isinstance(value, dict))
    kind = value.get("kind")
    require(kind in ("song", "artist", "album", "playlist"))
    key = text(value.get("id"), 512)
    require(key)
    # Las playlists se resuelven en el catálogo público del destinatario.
    return dict(kind=kind, id=key, title="" if kind == "playlist" else text(value.get("title"), 512))


def friends(c, group, a, b):
    link = social._link(c, group, a, b)
    return link and link["state"] == "friends" and not social.blocked(c, group, a, b)


def disconnect(c, group, a, b):
    c.execute("DELETE FROM social_mail WHERE community=? AND "
              "((sender=? AND recipient=?) OR (sender=? AND recipient=?))", (group, a, b, b, a))
    for row in c.execute("SELECT * FROM social_blends WHERE community=?", (group,)).fetchall():
        members = json.loads(row["members"])
        if a in members and b in members:
            leave(c, row, b if row["owner"] == a else a)


def leave(c, row, name):
    members = json.loads(row["members"])
    members.remove(name)
    if len(members) < 2:
        c.execute("DELETE FROM social_blends WHERE id=?", (row["id"],))
    else:
        c.execute("UPDATE social_blends SET owner=?, members=?, week=NULL, tracks=NULL WHERE id=?",
                  (members[0], json.dumps(members), row["id"]))


def streak(days):
    previous, best, run = None, 0, 0
    for day in sorted(days):
        run = run + 1 if previous and day - previous == timedelta(days=1) else 1
        previous, best = day, max(best, run)
    return best


def metrics(c, uid, period):
    where, args = stats.scope(uid, *stats.period_bounds(period))
    stats.identify(c, uid)
    total, artists, tracks, albums = c.execute(
        f"SELECT coalesce(sum(listened_seconds),0), count(distinct {stats.MAIN_ARTIST}), "
        f"count(distinct {' || char(10) || '.join(stats.TRACK_KEY)}), "
        f"count(distinct album_key(album)||char(10)||{stats.ALBUM_ARTIST}) FROM listens WHERE {where}", args
    ).fetchone()
    days = [db.from_db(r[0]).date() for r in c.execute(
        f"SELECT DISTINCT date(started_at) FROM listens WHERE {where}", args)]
    return dict(minutes=total // 60, artists=artists, songs=tracks, albums=albums, streak=streak(days))


def taste(c, uid):
    end = db.now()
    start = end - timedelta(days=90)
    tracks = stats.ranking(c, uid, "tracks", start, end, 1000)
    genres = recap_taste.genres(tracks, library.load()) or {}
    return [set(fold(t["artist"]) for t in tracks),
            set(t["track_id"] for t in tracks),
            set(i["name"] for i in genres.get("items", []))]


def compare(c, a, b):
    left, right = taste(c, a), taste(c, b)
    pairs = list(zip(left, right))
    ratios = [2 * len(x & y) / (len(x) + len(y)) for x, y in pairs if x and y]
    return dict(score=round(100 * sum(ratios) / len(ratios)) if min(len(left[1]), len(right[1])) >= 5 else None,
                artists=sorted(left[0] & right[0]), songs=len(left[1] & right[1]),
                genres=sorted(left[2] & right[2]))


def details(c, uid):
    if not uid:
        return {}
    data = metrics(c, uid, "all_time")
    data["artistsTop"] = []  # Los clientes antiguos usan este campo para mostrar estadísticas.
    created = c.execute("SELECT created_at FROM users WHERE id=?", (uid,)).fetchone()[0]
    data["since"] = created[:10]
    where, args = stats.scope(uid, None, None)
    night = c.execute(f"SELECT sum(listened_seconds) FROM listens WHERE {where} "
                      "AND strftime('%H',started_at) < '06'", args).fetchone()[0] or 0
    earned = [name for name, ok in (
        ("Melómano", data["minutes"] >= 10000), ("Explorador", data["artists"] >= 100),
        ("Imparable", data["streak"] >= 30), ("Noctámbulo", night >= 360000),
        ("Veterano", db.now() - db.from_db(created) >= timedelta(days=365))) if ok]
    # Solo álbumes cuyo catálogo completo está disponible.
    catalog = library.load()
    played = {r[0] for r in c.execute(f"SELECT DISTINCT track_id FROM listens WHERE {where}", args)}
    albums = {}
    for versions in catalog.songs.values():
        for _, song, album, _ in versions:
            if album:
                albums.setdefault(album, set()).add(song)
    if sum(ids <= played for ids in albums.values()) >= 50:
        earned.append("Coleccionista")
    unlocked = [e for e in editions.ensure(c, editions.now()) if e["unlocked"]]
    if unlocked:
        year = unlocked[-1]["year"]
        recap = stats.wrapped(c, uid, year)
        if recap["listen_count"] and recap.get("status"):
            data.update(animal=recap["status"]["key"], year=year)
            earned.append("Espíritu musical")
    return dict(data, badges=earned)


def link_legacy_profiles(c, group):
    """Solo vincular perfiles anteriores a Social musical con una identidad inequívoca."""
    missing = {r[0] for r in c.execute(
        "SELECT username FROM social_profiles WHERE community=? AND account IS NULL", (group,))}
    if not missing:
        return
    candidates = {}
    trusted = {social.identity_key(url, "") for url in social.navidrome_login.trusted_urls(c)}
    for user in c.execute("SELECT id, navidrome_username, navidrome_server FROM users").fetchall():
        name = user["navidrome_username"].strip().lower()
        if name not in missing:
            continue
        urls = [user["navidrome_server"]] + social.accounts.aliases(c, user["id"])
        keys = [social.identity_key(url, "") for url in urls]
        community = "" if trusted.intersection(keys) else "|".join(keys[0])
        if community == group:
            candidates.setdefault(name, []).append(user["id"])
    for name, ids in candidates.items():
        if len(ids) == 1:
            c.execute("UPDATE social_profiles SET account=? WHERE community=? AND username=? AND account IS NULL",
                      (ids[0], group, name))


def balanced(pools):
    # Cada turno avanza hasta la primera canción libre. Una pista común ocupa
    # un solo puesto, aunque se reconoce la aportación de todos sus oyentes.
    owners, queues = {}, {}
    for name, pool in pools.items():
        entries = {}
        for song in pool:
            key = (fold(song["title"]), fold(song["artist"]), album_key(song["album"]))
            if key not in entries:
                owners.setdefault(key, []).append(name)
                entries[key] = song
        queues[name] = iter(entries.items())
    selected, tracks = set(), []
    while len(tracks) < 70:
        previous = len(tracks)
        for name, queue in queues.items():
            for key, song in queue:
                if key not in selected:
                    selected.add(key)
                    tracks.append(dict(id=song["track_id"], title=song["title"], artist=song["artist"],
                                       source=name, sources=owners[key]))
                    break
            if len(tracks) == 70:
                break
        if previous == len(tracks):
            break
    return tracks


def mixes(c, group, me, refresh=None):
    result = []
    end = db.now()
    monday = stats.period_bounds("this_week", end)[0]
    week = db.to_db(monday)
    for row in c.execute("SELECT * FROM social_blends WHERE community=?", (group,)).fetchall():
        names = json.loads(row["members"])
        if me not in names or not all(friends(c, group, me, n) for n in names if n != me):
            continue
        accounts = {n: social._profile(c, group, n)["account"] for n in names}
        tracks = json.loads(row["tracks"] or "[]")
        represented = {n for song in tracks for n in song.get("sources", [])}
        if row["week"] != week or refresh == row["id"] or represented != set(names):
            pools = {n: stats.ranking(c, uid, "tracks", end - timedelta(days=90), end, 70)
                     if uid else [] for n, uid in accounts.items()}
            tracks = balanced(pools)
            c.execute("UPDATE social_blends SET week=?,tracks=? WHERE id=?", (week, json.dumps(tracks), row["id"]))
        result.append(dict(id=row["id"], members=names, tracks=tracks, week=week[:10],
                           unlinked=[n for n in names if not accounts[n]]))
    return result


def handle(c, group, me, p):
    op = p.get("op")
    name = text(p.get("target", me), 255).lower()
    link_legacy_profiles(c, group)
    mine = social._profile(c, group, me)
    profile = json.loads(mine["music"])
    if op == "unblock":
        c.execute("DELETE FROM social_blocks WHERE community=? AND username=? AND target=?", (group, me, name))
        return {}
    target = social._profile(c, group, name)
    require(target and not social.blocked(c, group, me, name), "Perfil no disponible.", 403)
    private = me == name or friends(c, group, me, name)
    if op == "block":
        require(me != name)
        social._delete_link(c, group, me, name)
        disconnect(c, group, me, name)
        c.execute("INSERT INTO social_blocks VALUES (?,?,?)", (group, me, name))
        return {}
    if op == "card":
        info = json.loads(target["music"])
        return dict(nickname=target["nickname"], avatar=info.get("avatar"), bio=info.get("bio", ""),
                    banner=info.get("banner", 0), photo=info.get("photo"), header=info.get("header"))
    require(private, "Necesitas una amistad confirmada.", 403)
    if op == "profile":
        info = json.loads(target["music"])
        result = details(c, target["account"])
        result.update(info)
        result.setdefault("picks", {})
        if result.get("badges") and info.get("awards") != result["badges"]:
            info["awards"] = result["badges"]
            c.execute("UPDATE social_profiles SET music=? WHERE community=? AND username=?",
                      (json.dumps(info), group, name))
        if me == name and target["account"]:
            for r in c.execute("SELECT username, account FROM social_profiles WHERE community=?", (group,)).fetchall():
                if r["account"] and friends(c, group, me, r["username"]):
                    if (compare(c, mine["account"], r["account"])["score"] or 0) >= 90:
                        result["badges"].append("Alma gemela")
                        break
        if me != name and target["account"]:
            result["match"] = compare(c, mine["account"], target["account"])
            if (result["match"]["score"] or 0) >= 90:
                result["badges"].append("Alma gemela")
        return result
    if op == "picks":
        require(name == me, "Solo puedes editar tus propios favoritos.", 403)
        kind, values = p.get("kind"), p.get("items")
        require(kind in ("song", "album", "artist"))
        require(isinstance(values, list) and len(values) <= 5, "Puedes elegir hasta cinco.")
        selected, seen = [], set()
        for value in values:
            entry = item(value)
            require(entry["kind"] == kind and entry["title"])
            require(entry["id"] not in seen, "Ya está en tu selección.")
            seen.add(entry["id"])
            cover = text(value.get("cover", ""), 512)
            require(not any(ch in cover for ch in "?&#:/"), "Portada no válida.")
            entry.update(cover=cover, artist=text(value.get("artist", ""), 512))
            selected.append(entry)
        profile.setdefault("picks", {})[kind] = selected
    elif op == "edit":
        require(p.get("avatar") in AVATARS and p.get("banner") in (0, 1, 2, 3))
        pins = p.get("pins", [])
        require(isinstance(pins, list) and len(pins) <= 3)
        from .community import picture
        for key, limit in (("photo", 12000), ("header", 32000)):
            if key in p:
                profile[key] = picture(p[key], limit)
        profile.update(avatar=p["avatar"], banner=p["banner"], bio=text(p.get("bio")),
                       pins=[text(pin, 30) for pin in pins])
        if "song" in p:
            profile["song"] = item(p["song"]) if p["song"] else None
            require(not profile["song"] or profile["song"]["kind"] == "song")
    elif op == "favorites":
        values = p.get("songs")
        require(isinstance(values, list) and len(values) <= 30)
        profile["favorites"] = [item(v) for v in values]
    elif op == "send":
        require(name != me)
        content = dict(item=item(p.get("item")), note=text(p.get("note", "")))
        count = c.execute("SELECT count(*) FROM social_mail WHERE community=? AND sender=? AND created>?",
                          (group, me, social.now() - 60)).fetchone()[0]
        require(count < 30, "Espera un minuto antes de enviar más mensajes.", 429)
        c.execute("INSERT INTO social_mail(community,sender,recipient,content,created) VALUES(?,?,?,?,?)",
                  (group, me, name, json.dumps(content), social.now()))
        return {}
    elif op == "inbox":
        messages = [dict(json.loads(r["content"]), sender=r["sender"], seen=r["seen"], created=r["created"])
                    for r in c.execute("SELECT * FROM social_mail WHERE community=? AND recipient=? "
                                       "ORDER BY id DESC LIMIT 100", (group, me)) if friends(c, group, me, r["sender"])]
        c.execute("UPDATE social_mail SET seen=1 WHERE community=? AND recipient=?", (group, me))
        return dict(messages=messages)
    elif op in ("mix", "leave", "mixes", "refresh"):
        if op == "mix":
            values = p.get("members")
            require(isinstance(values, list) and 1 <= len(values) <= 5)
            names = [me] + sorted(set(text(n, 255).lower() for n in values))
            require(all(friends(c, group, a, b) for i, a in enumerate(names) for b in names[:i]),
                    "Todos los participantes deben ser amigos.", 403)
            existing = [json.loads(r[0]) for r in c.execute("SELECT members FROM social_blends WHERE community=?", (group,))]
            if not any(set(m) == set(names) for m in existing):
                for n in names:
                    require(sum(n in m for m in existing) < 10, "Límite de diez mezclas por persona.")
                c.execute("INSERT INTO social_blends(community,owner,members) VALUES(?,?,?)",
                          (group, me, json.dumps(names)))
        if op in ("leave", "refresh"):
            require(type(p.get("id")) is int and 0 < p["id"] < 2**63)
            row = c.execute("SELECT * FROM social_blends WHERE community=? AND id=?", (group, p["id"])).fetchone()
            require(row and me in json.loads(row["members"]))
            if op == "refresh":
                return dict(mixes=mixes(c, group, me, row["id"]))
            leave(c, row, me)
        return dict(mixes=mixes(c, group, me))
    elif op in ("home", "charts"):
        period = p.get("period", "this_week")
        require(period in ("this_week", "this_month", "this_year"))
        people, activity, blocks = [], [], []
        for r in c.execute("SELECT * FROM social_profiles WHERE community=? ORDER BY nick_key", (group,)).fetchall():
            n = r["username"]
            if c.execute("SELECT 1 FROM social_blocks WHERE community=? AND username=? AND target=?", (group, me, n)).fetchone():
                blocks.append(n)
            if n != me and not friends(c, group, me, n):
                continue
            uid = r["account"]
            card = dict(name=n, nickname=r["nickname"], avatar=json.loads(r["music"]).get("photo") or json.loads(r["music"]).get("avatar"))
            if uid and op == "charts":
                card.update(metrics(c, uid, period))
            if uid and op == "home" and n != me:
                where, args = stats.scope(uid, None, None)
                card["awards"] = json.loads(r["music"]).get("awards", [])
                for song in c.execute(f"SELECT track_id,title,artist,started_at, "
                                      "NOT EXISTS (SELECT 1 FROM listens prior WHERE prior.user_id=listens.user_id "
                                      "AND prior.artist=listens.artist AND prior.started_at<listens.started_at) "
                                      f"FROM listens WHERE {where} "
                                      "ORDER BY started_at DESC LIMIT 5", args):
                    activity.append(dict(card, id=song[0], title=song[1], artist=song[2], date=song[3], discovery=bool(song[4])))
            people.append(card)
        unread = c.execute("SELECT count(*) FROM social_mail WHERE community=? AND recipient=? AND seen=0",
                           (group, me)).fetchone()[0]
        return dict(people=people, activity=sorted(activity, key=lambda a: a["date"], reverse=True)[:50],
                    blocks=blocks, unread=unread)
    else:
        raise social.SocialError(422, "Acción musical no válida.")
    c.execute("UPDATE social_profiles SET music=? WHERE community=? AND username=?", (json.dumps(profile), group, me))
    return {}
