"""Salas de Ritmo (escucha compartida).

Son temporales y viven en memoria: si Listen se reinicia, se cierran. El anfitrión
publica lo que suena; los invitados lo copian y piden canciones. La antigüedad de la
posición se mide aquí, así no importa la hora de cada equipo."""
import secrets
from threading import Condition, Lock
import time

from . import social

PARTICIPANT_SECONDS = 30
HOST_SECONDS = 5 * 60
MAX_USERS = 10
MAX_ROOMS = 200
MAX_INVITES = 100
MAX_QUEUE = 64
MAX_UPCOMING = 30
# Un invitado puede dejar la petición abierta hasta que cambie algo: así se entera al instante
# sin sondear cada pocos segundos. Se limita para no agotar los hilos del servidor.
MAX_HOLD_SECONDS = 8
MAX_HOLDS = 12
# Más de esto entre lo esperado y lo publicado es un salto del anfitrión, no el paso del tiempo.
SEEK_MS = 800
MAX_DELAY_MS = 3000


class RitmoError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


def now() -> float:
    return time.monotonic()


def member(connection, user) -> tuple:
    """(comunidad, clave, nombre visible), igual que en Social."""
    community, me = social.member(connection, user)
    return community, me, user["navidrome_username"]


def _text(value, name: str, maximum=200) -> str:
    if not isinstance(value, str) or not 0 < len(value) <= maximum:
        raise RitmoError(422, f"Falta {name} o no es válido.")
    return value


class Rooms:
    def __init__(self):
        self.lock = Lock()
        self.changed = Condition(self.lock)
        self.holds = 0
        self.rooms = {}

    def _bump(self, room):
        room["rev"] += 1
        self.changed.notify_all()

    def invites(self, community, me):
        with self.lock:
            self._sweep()
            return sorted((
                {"sessionId": room["id"], "name": room["name"], "host": room["host"],
                 "at": room["invited"][me]["at"]}
                for (place, _), room in self.rooms.items()
                if place == community and me in room["invited"] and not room["invited"][me]["rejected"]
                and me not in room["participants"]
            ), key=lambda item: item["name"].lower())

    def change(self, community, me, name, payload: dict) -> dict:
        with self.lock:
            self._sweep()
            action = payload.get("action")
            if action == "create":
                return self._create(community, me, name, payload)
            room_id = _text(payload.get("room"), "la sala", 16).lower()
            room = self.rooms.get((community, room_id))
            if action == "leave":
                if room is not None:
                    if room["hostKey"] == me:
                        del self.rooms[(community, room_id)]
                        # Despierta a los invitados que esperan: la sala ya no existe.
                        self.changed.notify_all()
                    else:
                        room["participants"].pop(me, None)
                        room["joined"].discard(me)
                        self._bump(room)
                return {}
            if room is None:
                raise RitmoError(410, "El anfitrión ha cerrado la sala.")
            if action == "join":
                return self._join(room, me, name, payload.get("invited") is True)
            if action == "reject":
                if me not in room["invited"]:
                    raise RitmoError(403, "Esta invitación de Ritmo no está dirigida a tu perfil.")
                room["invited"][me]["rejected"] = True
                return {}
            if me != room["hostKey"]:
                self._guest(room, me, name, action, payload)
                if action == "sync":
                    started = now()
                    room = self._hold(community, room_id, room, me, name, payload)
                    view = self._view(room, me)
                    # Tiempo que la petición estuvo esperando: el invitado lo resta para medir la red.
                    view["heldMs"] = int((now() - started) * 1000)
                    return view
            else:
                self._host(room, me, action, payload)
            return self._view(room, me)

    def _hold(self, community, room_id, room, me, name, payload):
        """Si el invitado ya tiene la última versión, espera a que cambie algo (o a que pase el tiempo)."""
        since, hold = payload.get("since"), payload.get("hold")
        if (not isinstance(since, int) or isinstance(since, bool) or since != room["rev"]
                or not isinstance(hold, (int, float)) or isinstance(hold, bool) or hold <= 0
                or self.holds >= MAX_HOLDS):
            return room
        deadline = now() + min(float(hold), MAX_HOLD_SECONDS)
        self.holds += 1
        try:
            while True:
                remaining = deadline - now()
                if remaining <= 0 or room["rev"] != since:
                    break
                self.changed.wait(remaining)
                room = self.rooms.get((community, room_id))
                if room is None:
                    raise RitmoError(410, "El anfitrión ha cerrado la sala.")
                if me in room["kicked"]:
                    raise RitmoError(403, "El anfitrión te ha expulsado de la sala.")
        finally:
            self.holds -= 1
        self._seat(room, me, name)
        return room

    def _sweep(self):
        moment = now()
        for key, room in list(self.rooms.items()):
            if moment - room["hostSeen"] > HOST_SECONDS:
                del self.rooms[key]
                continue
            for name, person in list(room["participants"].items()):
                if moment - person["seen"] > PARTICIPANT_SECONDS:
                    del room["participants"][name]

    def _view(self, room, me):
        host = me == room["hostKey"]
        return {
            "sessionId": room["id"], "name": room["name"], "host": room["host"],
            "role": "host" if host else "guest", "queueMode": room["queueMode"],
            "participants": [{"user": person["name"], "joinedAt": person["joinedAt"]}
                             for person in sorted(room["participants"].values(), key=lambda p: p["joinedAt"])],
            "hadParticipants": room["hadParticipants"],
            "invited": [item["name"] for item in room["invited"].values()],
            "rejected": [item["name"] for item in room["invited"].values() if item["rejected"]],
            "rev": room["rev"],
            "currentTrack": room["currentTrack"], "isPlaying": room["isPlaying"],
            "positionMs": room["positionMs"], "positionAgeMs": round((now() - room["positionAt"]) * 1000),
            "playQueue": room["playQueue"],
            # El anfitrión ve todas las peticiones pendientes; cada invitado, las suyas.
            "requests": [
                {name: item[name] for name in ("requestId", "trackId", "addedBy", "addedAt")}
                for item in room["queue"]
                if item["status"] is None and (host or item["fromKey"] == me)
            ],
        }

    def _create(self, community, me, name, payload):
        for key, room in list(self.rooms.items()):
            if key[0] == community and room["hostKey"] == me:
                del self.rooms[key]
        if len(self.rooms) >= MAX_ROOMS:
            raise RitmoError(429, "Hay demasiadas salas abiertas.")
        title = str(payload.get("name") or "").strip()[:80] or "Sala de escucha"
        room_id = secrets.token_hex(4)
        room = {
            "id": room_id, "rev": 0, "name": title, "host": name, "hostKey": me, "hostSeen": now(),
            "queueMode": "requests", "participants": {}, "hadParticipants": False,
            "invited": {}, "kicked": set(), "joined": set(), "queue": [],
            "currentTrack": None, "isPlaying": False, "positionMs": 0, "positionAt": now(), "playQueue": [],
        }
        self.rooms[(community, room_id)] = room
        return self._view(room, me)

    def _join(self, room, me, name, invited_only):
        if me == room["hostKey"]:
            raise RitmoError(409, "Necesitas una cuenta Navidrome distinta a la del anfitrión.")
        if me in room["kicked"]:
            raise RitmoError(403, "El anfitrión te ha bloqueado en esta sala.")
        invitation = room["invited"].get(me)
        if invited_only and (invitation is None or invitation["rejected"]):
            raise RitmoError(403, "Esta invitación de Ritmo no está dirigida a tu perfil.")
        known = me in room["participants"]
        self._seat(room, me, name)
        room["joined"].add(me)
        if not known:
            self._bump(room)
        return self._view(room, me)

    def _seat(self, room, me, name):
        previous = room["participants"].get(me)
        if previous is None and len(room["participants"]) >= MAX_USERS:
            raise RitmoError(409, "La sala ha alcanzado el límite de participantes.")
        room["participants"][me] = {
            "name": name, "seen": now(),
            "joinedAt": previous["joinedAt"] if previous else int(time.time() * 1000),
        }
        room["hadParticipants"] = True

    def _guest(self, room, me, name, action, payload):
        if me in room["kicked"]:
            raise RitmoError(403, "El anfitrión te ha expulsado de la sala.")
        if action not in ("sync", "suggest"):
            raise RitmoError(403, "Solo el anfitrión puede hacer eso en Ritmo.")
        # Solo se refresca a quien entró; quien vuelve tras un corte recupera su sitio.
        if me not in room["joined"]:
            raise RitmoError(403, "No has entrado en esta sala.")
        self._seat(room, me, name)
        if action == "suggest":
            self._suggest(room, me, name, payload)

    def _host(self, room, me, action, payload):
        room["hostSeen"] = now()
        if action == "sync":
            self._playback(room, payload.get("playback"))
        elif action == "invite":
            self._invite(room, me, _text(payload.get("target"), "el perfil"))
        elif action == "kick":
            target = _text(payload.get("target"), "el perfil").lower()
            if target == me:
                raise RitmoError(422, "El perfil seleccionado no es válido.")
            room["kicked"].add(target)
            room["participants"].pop(target, None)
            room["invited"].pop(target, None)
            self._bump(room)
            # Expulsar al último invitado no debe cerrar la sala.
            if not room["participants"]:
                room["hadParticipants"] = False
        elif action == "mode":
            if payload.get("mode") not in ("open", "requests"):
                raise RitmoError(422, "El modo de cola seleccionado no es válido.")
            room["queueMode"] = payload["mode"]
            self._bump(room)
        elif action == "resolve":
            request_id = _text(payload.get("requestId"), "la solicitud", 80)
            item = next((entry for entry in room["queue"]
                         if entry["requestId"] == request_id and entry["status"] is None), None)
            if item is None:
                raise RitmoError(409, "La solicitud ya no está pendiente.")
            item["status"] = "accepted" if payload.get("accepted") is True else "rejected"
            self._bump(room)
        else:
            raise RitmoError(422, "Acción no válida.")

    def _invite(self, room, me, target):
        key = target.strip().lower()
        if key == me:
            raise RitmoError(422, "El perfil seleccionado no es válido.")
        current = room["invited"].get(key)
        if current and not current["rejected"]:
            raise RitmoError(409, "Ese amigo ya tiene una invitación pendiente.")
        if not current and len(room["invited"]) >= MAX_INVITES:
            raise RitmoError(409, "La sala alcanzó el límite de invitaciones.")
        room["kicked"].discard(key)
        self._bump(room)
        moment = int(time.time() * 1000)
        room["invited"][key] = {
            "name": target.strip(), "rejected": False,
            "at": max(moment, current["at"] + 1) if current else moment,
        }

    def _suggest(self, room, me, name, payload):
        request_id = _text(payload.get("requestId"), "la solicitud", 80)
        track_id = _text(payload.get("trackId"), "la canción")
        if any(item["requestId"] == request_id for item in room["queue"]):
            return
        pending = [item for item in room["queue"] if item["status"] is None]
        if sum(1 for item in pending if item["fromKey"] == me) >= 20:
            raise RitmoError(429, "Tienes demasiadas peticiones pendientes.")
        # Se avisa en vez de descartar en silencio las peticiones más antiguas.
        if len(pending) >= MAX_QUEUE:
            raise RitmoError(429, "La sala tiene demasiadas peticiones pendientes.")
        room["queue"].append({
            "requestId": request_id, "trackId": track_id, "addedBy": name, "fromKey": me,
            "addedAt": int(time.time() * 1000), "status": None,
        })
        # Solo se olvidan las ya resueltas más antiguas.
        resolved = [item for item in room["queue"] if item["status"] is not None]
        for item in resolved[:max(0, len(resolved) - MAX_QUEUE)]:
            room["queue"].remove(item)
        self._bump(room)

    def _playback(self, room, value):
        if value is None:
            return
        if not isinstance(value, dict) or not isinstance(value.get("playQueue"), list):
            raise RitmoError(422, "El estado de reproducción no es válido.")
        added_by = {item["trackId"]: item["addedBy"] for item in room["queue"] if item["status"] == "accepted"}

        def track(track_id):
            return {"trackId": track_id, "addedBy": added_by.get(track_id, room["host"])}

        current = value.get("trackId")
        position = value.get("positionMs")
        valid = isinstance(position, (int, float)) and 0 <= position < 10 ** 10
        # El anfitrión indica cuánto tardó su mensaje en llegar: esa posición ya es más antigua.
        delay = value.get("delayMs")
        delay = min(max(float(delay), 0.0), MAX_DELAY_MS) if isinstance(delay, (int, float)) \
            and not isinstance(delay, bool) else 0.0
        before = (room["currentTrack"], room["isPlaying"], room["playQueue"])
        expected = room["positionMs"] + (
            (now() - room["positionAt"]) * 1000 if room["isPlaying"] else 0)
        room["currentTrack"] = track(_text(current, "la canción")) if current else None
        room["isPlaying"] = value.get("isPlaying") is True
        room["positionMs"] = position if valid else 0
        room["positionAt"] = now() - delay / 1000
        room["playQueue"] = [track(_text(item, "la canción")) for item in value["playQueue"][:MAX_UPCOMING]]
        # Los invitados solo se despiertan por cambios reales, no por el latido periódico.
        if (before != (room["currentTrack"], room["isPlaying"], room["playQueue"])
                or abs(room["positionMs"] + delay - expected) > SEEK_MS):
            self._bump(room)
