"""Preguntas entre amigos y cápsulas privadas. El reloj es el de Listen (UTC)."""
import base64
import json
from datetime import date

from . import db, stats
from .artists import fold, prepare
from .social_music import friends, item, require, text

QUESTIONS = (
    "¿Qué canción te recuerda al verano?", "¿Qué escucharías de camino a casa?",
    "¿Qué canción te sabes de memoria?", "¿Qué tema te gustaría descubrir otra vez?",
    "¿Qué canción te anima en un mal día?", "¿Qué pondrías para cerrar un concierto?",
    "¿Qué canción te recuerda a un amigo?", "¿Qué tema merece más atención?",
    "¿Qué canción pondrías en una película sobre tu vida?", "¿Con qué canción empezarías un viaje?",
    "¿Qué escucharías al amanecer?", "¿Qué canción te recuerda a tu infancia?",
    "¿Qué tema te hizo descubrir a tu artista favorito?", "¿Qué canción te representa hoy?",
    "¿Qué canción pondrías en bucle?", "¿Qué tema tiene tu introducción favorita?",
    "¿Qué canción recomendarías a alguien que acaba de conocerte?"
)


def picture(value, limit):
    if not value:
        return None
    require(isinstance(value, dict))
    if "cover" in value:
        key = text(value["cover"], 255)
        require(key and not any(x in key for x in "/?:#&"))
        return {"cover": key}
    data = text(value.get("jpeg"), limit)
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        require(False)
    require(raw.startswith(b"\xff\xd8\xff") and raw.endswith(b"\xff\xd9"))
    return {"jpeg": data}


def song(value):
    entry = item(value)
    require(entry["kind"] == "song" and entry["title"])
    return entry


def handle(c, group, me, uid, p):
    today = db.now().date()
    day = today.isoformat()
    op = p["op"]
    if op == "capsules":
        if "songs" in p:
            try:
                opens = date.fromisoformat(text(p.get("opens"), 10))
            except ValueError:
                require(False, "Elige una fecha válida.")
            require(opens > today, "Elige un día posterior a hoy (UTC).")
            entries = p["songs"]
            require(isinstance(entries, list) and 1 <= len(entries) <= 10)
            tracks = [song(v) for v in entries]
            require(len({t["id"] for t in tracks}) == len(tracks))
            title = text(p.get("title"), 60)
            require(title, "Dale un nombre a la cápsula.")
            contents = json.dumps(dict(songs=tracks, note=text(p.get("note", ""), 500)))
            c.execute("INSERT OR IGNORE INTO capsules VALUES(?,?,?,?,?)",
                      (uid, title, day, opens.isoformat(), contents))
        rows = c.execute("SELECT title,opens,created,CASE WHEN opens<=? THEN contents END FROM capsules "
                         "WHERE account=? ORDER BY opens DESC,title", (day, uid))
        return dict(today=day, capsules=[dict(title=r[0], opens=r[1], created=r[2],
                    **(json.loads(r[3]) if r[3] else {})) for r in rows])

    if op == "daily" and "song" in p:
        require(p.get("day") == day, "La pregunta ha cambiado. Vuelve a abrir Hoy.", 409)
        c.execute("INSERT OR REPLACE INTO daily_answers VALUES(?,?,?,?)",
                  (group, day, me, json.dumps(song(p["song"]))))
    circle = [r for r in c.execute("SELECT username,nickname,account FROM social_profiles "
              "WHERE community=? ORDER BY nick_key", (group,)).fetchall()
              if r[0] == me or friends(c, group, me, r[0])]
    if op == "daily":
        answers = dict(c.execute("SELECT username,song FROM daily_answers WHERE community=? AND day=?",
                                 (group, day)))
        return dict(day=day, question=QUESTIONS[today.toordinal() % len(QUESTIONS)],
                    answers=[dict(nickname=r[1], mine=r[0] == me, song=json.loads(answers[r[0]]))
                             for r in circle if r[0] in answers])
    leaders = {}
    for username, nick, account in circle:
        if not account:
            continue
        prepare(c, account)
        where, args = stats.scope(account, None, None)
        for artist, count in c.execute(f"SELECT {stats.MAIN_ARTIST}, count(*) FROM listens "
                                       f"WHERE {where} GROUP BY 1", args):
            key = fold(artist)
            if key not in leaders or count > leaders[key]["count"]:
                leaders[key] = dict(artist=artist, count=count, names=[])
            if count == leaders[key]["count"]:
                leaders[key]["names"].append(nick)
    return dict(leaders=sorted(leaders.values(), key=lambda a: (-a["count"], a["artist"])))
