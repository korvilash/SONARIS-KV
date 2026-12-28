"""Presencia y relevos efímeros. El audio sigue viniendo de Navidrome."""
from threading import Lock
from time import monotonic
from uuid import uuid4


def label(value, limit=160):
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError
    return value


def seconds(value):
    if type(value) not in (int, float) or not 0 <= value <= 864000:
        raise ValueError
    return value


def index(value):
    if type(value) is not int or not 0 <= value <= 2**53 - 1:
        raise ValueError
    return value


class Connect:
    def __init__(self):
        self.lock = Lock()
        self.sessions = {}

    def exchange(self, user, body):
        now = monotonic()
        key = label(body.get("id"), 64)
        platform = body.get("platform")
        if not key or platform not in ("PC", "Android", "iPhone", "iPad", "Tizen"):
            raise ValueError
        state = dict(id=key, platform=platform, title=label(body.get("title", "")),
                     event=label(body.get("event", "")), position=seconds(body.get("position", 0)),
                     duration=seconds(body.get("duration", 0)), playing=body.get("playing") is True,
                     locked=body.get("locked") is True, active=seconds(body.get("active", 0)),
                     listened=seconds(body.get("listened", 0)), scrobbled=body.get("scrobbled") is True)
        # Las versiones anteriores no anuncian controles de volumen ni de cola.
        if body.get("controls") == 2:
            level = body.get("volume")
            if level is not None and (type(level) is not int or not 0 <= level <= 100):
                raise ValueError
            state.update(controls=2, ack=label(body.get("ack", ""), 80), volume=level, muted=body.get("muted") is True,
                         artist=label(body.get("artist", "")), cover=label(body.get("cover", ""), 512),
                         shuffle=body.get("shuffle") is True,
                         repeat=body.get("repeat") if body.get("repeat") in ("one", "all") else "off")
        # Cada lector pide solo una página de pendientes. Los clientes anteriores
        # no anuncian revisión, así que nunca reciben órdenes de edición.
        if body.get("revision") is not None and state.get("controls") == 2:
            state.update(revision=index(body["revision"]), count=index(body.get("count")))
            receipts = body.get("receipts", [])
            if not isinstance(receipts, list) or len(receipts) > 16:
                raise ValueError
            state["receipts"] = [label(item, 96) for item in receipts]
        page = body.get("page")
        if page is not None:
            page = index(page)
        upload = body.get("preview")
        if upload is not None:
            if not isinstance(upload, dict) or "revision" not in state:
                raise ValueError
            offset = index(upload.get("offset"))
            preview = label(upload.get("rows"), 40000)
        watching = label(body.get("watching", ""), 64)
        with self.lock:
            for uid, group in list(self.sessions.items()):
                if now - group["seen"] > 45:
                    del self.sessions[uid]
            group = self.sessions.setdefault(user, {"devices": {}, "move": None})
            group["seen"] = now
            devices = group["devices"]
            for device, entry in list(devices.items()):
                if now - entry["at"] > 35:
                    del devices[device]
            if key not in devices and len(devices) >= 24:
                raise ValueError
            me = devices.setdefault(key, {"commands": []})
            if me.get("state", {}).get("revision") != state.get("revision") or state["locked"]:
                me["pages"] = {}
            pages = me.setdefault("pages", {})
            if upload is not None and not state["locked"]:
                pages[offset] = preview
                if len(pages) > 24:
                    del pages[next(iter(pages))]
            me.update(at=now, state=state, watching=watching, page=page)

            def available(device):
                return device in devices and now - devices[device]["at"] < 12 and not devices[device]["state"]["locked"]

            move = group["move"]
            if move and (now >= move["until"] or not available(move["source"]) or
                         not available(move["target"]) or devices[move["source"]]["state"]["event"] != move["event"]):
                move = group["move"] = None
            action = body.get("action")
            result = {"controlled": any(d["watching"] == key and now - d["at"] < 5
                                        for d in devices.values())}
            if available(key) and "revision" in state:
                result["queueSupport"] = True
                if page is not None and available(watching):
                    result["rows"] = devices[watching]["pages"].get(page)
                for watcher, device in devices.items():
                    requested = device.get("page")
                    if (device["watching"] == key and available(watcher) and requested is not None
                            and requested < state["count"] and requested not in pages):
                        result["previewOffset"] = requested
                        break
            if action:
                target = label(body.get("target", ""))
                basic = ("play", "pause", "previous", "next", "seek")
                if action in basic + ("queue", "volume", "mute", "shuffle", "repeat", "edit"):
                    if not available(target) or not available(key) or target == key or move:
                        raise ValueError
                    destination = devices[target]["state"]
                    if action not in basic and destination.get("controls") != 2:
                        raise ValueError
                    cmd = dict(action=action, event=label(body.get("expected")), position=seconds(body.get("to", 0)))
                    if action == "volume" and (destination["volume"] is None or cmd["position"] > 100):
                        raise ValueError
                    if action == "edit":
                        if "revision" not in destination or "revision" not in state:
                            raise ValueError
                        cmd["data"] = label(body.get("data"), 32000)
                    if action == "queue":
                        cmd["data"] = label(body.get("data"), 512000)
                    commands = devices[target]["commands"]
                    commands[:] = [(at, c) for at, c in commands if now - at < 7 and
                                   not (action in ("volume", "seek", "queue") and action == c["action"])]
                    if len(commands) >= 8:
                        raise ValueError
                    commands.append((now, cmd))
                elif action == "move":
                    source = label(body.get("source"))
                    if (move or key not in (source, target) or source == target or
                            not available(source) or not available(target) or not devices[source]["state"]["event"]):
                        raise ValueError
                    move = group["move"] = dict(id=uuid4().hex, source=source, target=target,
                                                event=devices[source]["state"]["event"], until=now + 30)
                elif not move or body.get("move") != move["id"]:
                    raise ValueError
                elif action == "offer" and key == move["source"]:
                    # Cadena opaca de un solo uso, acotada y sin persistencia.
                    move["data"] = label(body.get("data"), 512000)
                elif action == "accept" and key == move["target"] and move.get("data"):
                    if state["event"] != move["event"] or not state["playing"]:
                        raise ValueError
                    move["accepted"] = True
                    move["until"] = now + 10
                elif action == "cancel" and (key == move["source"] or (key == move["target"] and not move.get("accepted"))):
                    move = group["move"] = None
                else:
                    raise ValueError
            if move and key in (move["source"], move["target"]):
                result["move"] = {k: v for k, v in move.items() if k not in ("until", "data")}
                result["move"]["ready"] = bool(move.get("data"))
                if move.get("data") and key == move["target"] and body.get("received") != move["id"]:
                    result["data"] = move["data"]
            result["devices"] = [dict(d["state"], age=max(0, now - d["at"]), online=now - d["at"] < 12) for d in devices.values()]
            result["commands"] = [c for at, c in me["commands"] if now - at < 7]
            me["commands"].clear()
            return result
