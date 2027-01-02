"""API HTTP de Sonaris Listen. Solo biblioteca estándar: en Termux no compila nada."""
from collections import OrderedDict
from datetime import datetime
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import select
import socket
import sys
from threading import BoundedSemaphore, Lock
from time import monotonic
import traceback
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from . import accounts, artists, db, debuts, editions, library, navidrome, navidrome_login, ritmo, schemas, stats, social, waves
from .connect import Connect
from .config import cors_origins
from .identity import identity_key, normalize_navidrome_identity

MAX_BODY_BYTES = 64 * 1024
# La app pide varias estadísticas a la vez; calculadas en paralelo, los hilos de
# Python se estorban y en un móvil tardan decenas de veces más.
STATS_LOCK = Lock()
LISTEN_FIELDS = (
    "id", "event_id", "track_id", "title", "artist", "album", "artist_id", "album_id",
    "version", "duration_seconds", "listened_seconds", "started_at", "scrobbled_at",
)


class HttpError(Exception):
    def __init__(self, status: int, detail: str, headers: dict = None):
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.headers = headers or {}


class RateLimit:
    """10 altas por IP y 100 códigos erróneos en total cada 10 minutos.

    El tope total protege los códigos numéricos frente a muchas IP distintas."""
    WINDOW = 600
    PER_CLIENT = 10
    FAILURES = 100

    def __init__(self):
        self.attempts = OrderedDict()
        self.failures = []
        self.lock = Lock()

    def check(self, client: str):
        now = monotonic()
        with self.lock:
            recent = [at for at in self.attempts.get(client, []) if now - at < self.WINDOW]
            self.failures = [at for at in self.failures if now - at < self.WINDOW]
            blocked_since = None
            if len(recent) >= self.PER_CLIENT:
                blocked_since = recent[0]
            elif len(self.failures) >= self.FAILURES:
                blocked_since = self.failures[0]
            else:
                recent.append(now)
            self.attempts[client] = recent
            self.attempts.move_to_end(client)
            if len(self.attempts) > 4096:
                self.attempts.popitem(last=False)
        if blocked_since is not None:
            raise HttpError(
                429, "Demasiados intentos de registro. Inténtalo más tarde.",
                {"Retry-After": str(max(1, int(self.WINDOW - (now - blocked_since))))},
            )

    def failed(self):
        with self.lock:
            self.failures.append(monotonic())


def listen_json(row) -> dict:
    item = {name: row[name] for name in LISTEN_FIELDS}
    for name in ("started_at", "scrobbled_at"):
        item[name] = schemas.format_datetime(db.from_db(item[name]))
    return item


def bounded_integer(value, minimum, maximum, name) -> int:
    try:
        number = int(value)
    except ValueError:
        raise HttpError(422, f"Invalid {name}") from None
    if not minimum <= number <= maximum:
        raise HttpError(422, f"Invalid {name}")
    return number


def _reject_constant(name):
    raise ValueError(name)


def parse_body(headers, body) -> dict:
    if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HttpError(415, "Content-Type must be application/json")
    try:
        # NaN e Infinity no son JSON y descuadran las cuentas con tiempos.
        parsed = json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise HttpError(422, "Invalid JSON body") from None
    if not isinstance(parsed, dict):
        raise HttpError(422, "The body must be a JSON object")
    return parsed


def current_user(connection, headers, expected="bearer"):
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != expected or not token.strip():
        raise HttpError(401, "Bearer token required", {"WWW-Authenticate": "Bearer"})
    user = connection.execute(
        "SELECT users.* FROM api_tokens JOIN users ON users.id = api_tokens.user_id "
        "WHERE token_hash = ? AND revoked_at IS NULL",
        (accounts.digest(token.strip()),),
    ).fetchone()
    if user is None:
        raise HttpError(401, "Invalid or revoked token", {"WWW-Authenticate": "Bearer"})
    return user


def create_scrobble(connection, user_id, listen, *, progress=False):
    if listen["duration_seconds"] > schemas.MAX_SONG_SECONDS:
        # Se acepta para que las apps anteriores la quiten de su cola.
        return 200, {"accepted": True, "duplicate": False, "ignored": True, "listen_id": None}, {}
    listen_id = str(uuid4())
    # Toma el bloqueo antes de mirar: Navidrome puede estar reenviando la misma.
    connection.execute("BEGIN IMMEDIATE")
    source = "progress" if progress else "direct"
    if progress:
        # El total es acumulado. Un reintento tardío no suma ni retrocede el reloj.
        previous = connection.execute(
            "SELECT id, source, track_id, started_at, listened_seconds FROM listens "
            "WHERE user_id = ? AND event_id = ?", (user_id, listen["event_id"])
        ).fetchone()
        if previous:
            if (previous["source"] == source and previous["track_id"] == listen["track_id"]
                    and previous["started_at"] == db.to_db(listen["started_at"])
                    and previous["listened_seconds"] < listen["listened_seconds"]):
                connection.execute("UPDATE listens SET listened_seconds = ? WHERE id = ?",
                                   (listen["listened_seconds"], previous["id"]))
            return 200, {"accepted": True, "duplicate": True, "listen_id": previous["id"]}, {}
    else:
        navidrome.adopt_track(connection, user_id, listen)
    artists.remember(connection, user_id, listen["artist"], listen["main_artist"])
    forwarded = navidrome.twin(
        connection, user_id, listen["title"], listen["artist"], listen["started_at"], navidrome.SOURCE,
        album=listen["album"] if progress else None,
    )
    if forwarded:
        # Los datos de Sonaris KV son más completos: sustituyen a los reenviados.
        values = dict(listen, source=source,
                      started_at=db.to_db(listen["started_at"]),
                      scrobbled_at=db.to_db(listen["scrobbled_at"]))
        connection.execute(
            f"UPDATE listens SET {', '.join(name + ' = :' + name for name in values)} WHERE id = :id",
            dict(values, id=forwarded["id"]),
        )
        return 200, {"accepted": True, "duplicate": True, "listen_id": forwarded["id"]}, {}
    values = dict(listen, id=listen_id, user_id=user_id, source=source,
                  started_at=db.to_db(listen["started_at"]),
                  scrobbled_at=db.to_db(listen["scrobbled_at"]))
    inserted = connection.execute(
        f"INSERT INTO listens ({', '.join(values)}) VALUES ({', '.join(':' + name for name in values)}) "
        "ON CONFLICT (user_id, event_id) DO NOTHING", values
    )
    if inserted.rowcount == 1:
        return 201, {"accepted": True, "duplicate": False, "listen_id": listen_id}, {}
    existing = connection.execute(
        "SELECT id FROM listens WHERE user_id = ? AND event_id = ?", (user_id, listen["event_id"])
    ).fetchone()[0]
    return 200, {"accepted": True, "duplicate": True, "listen_id": existing}, {}


def history(connection, user_id, period, before, limit, cursor) -> list:
    where, parameters = stats.scope(user_id, *stats.period_bounds(period))
    if before is not None:
        where += " AND started_at < ?"
        parameters.append(db.to_db(before))
    if cursor:
        row = connection.execute(
            "SELECT started_at, id FROM listens WHERE user_id = ? AND id = ?", (user_id, cursor)
        ).fetchone()
        if row is None:
            raise HttpError(400, "Invalid history cursor")
        where += " AND (started_at < ? OR (started_at = ? AND id < ?))"
        parameters += [row["started_at"], row["started_at"], row["id"]]
    rows = connection.execute(
        f"SELECT * FROM listens WHERE {where} ORDER BY started_at DESC, id DESC LIMIT ?",
        parameters + [limit],
    )
    items = [listen_json(row) for row in rows]
    if items and library.load().album_names:
        current = stats.identify(connection, user_id)
        for item in items:
            current(item)
    return items


def wrapped_state(connection, user) -> dict:
    items = editions.describe(connection, bool(user["is_admin"]))
    # `unlocked` es el de la última edición: lo leen las apps anteriores.
    return {"unlocked": items[-1]["unlocked"], "admin": bool(user["is_admin"]),
            "preview_available": bool(user["is_admin"]), "editions": items,
            "preview_users": bool(user["is_admin"])}


def wrapped_profiles(connection):
    """Solo perfiles de la biblioteca de confianza, incluidas sus direcciones alternativas."""
    trusted = {identity_key(url, "") for url in navidrome_login.trusted_urls(connection)}
    rows = connection.execute(
        "SELECT id, navidrome_username, navidrome_server FROM users UNION ALL "
        "SELECT u.id, u.navidrome_username, a.navidrome_server FROM users u "
        "JOIN identity_aliases a ON a.user_id = u.id ORDER BY navidrome_username COLLATE NOCASE, id"
    )
    return {uid: name for uid, name, url in rows if identity_key(url, "") in trusted}


def set_wrapped_lock(connection, user, payload) -> dict:
    if not user["is_admin"]:
        raise HttpError(403, "Solo un administrador puede cambiar el Wrapped.")
    try:
        editions.change(connection, payload)
    except editions.EditionError as error:
        raise HttpError(error.status, error.detail)
    return wrapped_state(connection, user)


def read(connection, user, route, query):
    """Consultas GET; todas se limitan al usuario del token."""
    user_id = user["id"]
    if route == "/api/v1/me":
        account = {name: user[name] for name in ("id", "navidrome_server", "navidrome_username")}
        account["navidrome_aliases"] = accounts.aliases(connection, user_id)
        return account
    if route == "/api/v1/wrapped":
        return wrapped_state(connection, user)
    if route.startswith("/api/v1/me/wrapped/"):
        year = bounded_integer(route.rsplit("/", 1)[1], 2000, 9999, "Wrapped year")
        edition = editions.find(connection, year)
        if edition is None:
            raise HttpError(404, "No existe el Wrapped de ese año.")
        preview = query.get("preview") in ("1", "users")
        profile = query.get("profile")
        if profile and query.get("preview") != "1":
            raise HttpError(403, "Solo puedes elegir un perfil en la vista previa privada.")
        if preview and not user["is_admin"]:
            raise HttpError(403, "Solo un administrador puede ver la vista previa.")
        if not preview and not edition["unlocked"]:
            raise HttpError(403, "El Wrapped todavía está bloqueado.")
        start, end = editions.bounds(edition)
        if preview:
            if "playlist_offset" in query:
                raise HttpError(403, "La vista previa no permite crear playlists.")
            end = min(end, editions.now())
            if query["preview"] == "users":
                return {"year": year, "users": stats.wrapped_users(connection, wrapped_profiles(connection), start, end)}
            if profile:
                name = wrapped_profiles(connection).get(profile)
                if name is None:
                    raise HttpError(404, "Este perfil ya no está disponible.")
                user_id = profile
        if "playlist_offset" in query:
            offset = bounded_integer(query["playlist_offset"], 0, 2147483647, "playlist_offset")
            return stats.playlist_page(connection, user_id, start, end, offset)
        result = stats.wrapped(connection, user_id, year, start, end)
        if preview:
            result["preview"] = True
            if profile:
                result["profile"] = {"id": user_id, "name": name}
            result["last_listen"] = stats.last_wrapped_listen(connection, user_id, start, end)
            del result["playlist_tracks"], result["playlist_more"]
        # La ruta de la base la lee la propia conexión: la consulta externa va en otro hilo.
        database = connection.execute("PRAGMA database_list").fetchone()[2]
        debuts.resolve_in_background(database, result.pop("pending_debuts"))
        return result
    if route == "/api/v1/me/activity":
        limit = bounded_integer(query.get("limit", "20"), 1, 100, "limit")
        return history(connection, user_id, "all_time", None, limit, None)
    period = query.get("period", "all_time")
    if period not in schemas.PERIODS:
        raise HttpError(422, "Invalid period")
    if route == "/api/v1/me/passport":
        return stats.passport(connection, user_id, period)
    if route == "/api/v1/me/stats":
        return stats.summary(connection, user_id, period)
    if route.startswith("/api/v1/me/top/"):
        kind = unquote(route[len("/api/v1/me/top/"):])
        if kind not in stats.RANKINGS:
            raise HttpError(404, "Unknown ranking")
        limit = bounded_integer(query.get("limit", "10"), 1, 100, "limit")
        return {"period": period, "kind": kind,
                "items": stats.top_items(connection, user_id, kind, period, limit)}
    if route == "/api/v1/me/history":
        limit = bounded_integer(query.get("limit", "50"), 1, 200, "limit")
        before = query.get("before")
        if before is not None:
            before = schemas.parse_datetime(before, "before")
        return history(connection, user_id, period, before, limit, query.get("cursor"))
    raise HttpError(404, "Not Found")


def listenbrainz(connection, method, route, headers, body):
    """Lo mínimo que usa Navidrome. Los errores llevan `code`, como ListenBrainz."""
    expected = {"/1/validate-token": "GET", "/1/submit-listens": "POST"}.get(route)
    try:
        if expected is None:
            raise HttpError(404, "Not Found")
        if method != expected:
            raise HttpError(405, "Method Not Allowed")
        user = current_user(connection, headers, "token")
        if route == "/1/validate-token":
            return 200, {"code": 200, "message": "Token valid.", "valid": True,
                         "user_name": user["navidrome_username"]}, {}
        connection.execute("BEGIN IMMEDIATE")
        navidrome.submit(connection, user["id"], parse_body(headers, body))
        return 200, {"status": "ok"}, {}
    except HttpError as error:
        return error.status, {"code": error.status, "error": error.detail}, error.headers
    except schemas.ValidationError as error:
        return 400, {"code": 400, "error": str(error)}, {}


class Api:
    def __init__(self, path):
        self.path = path
        self.rate_limit = RateLimit()
        self.rooms = ritmo.Rooms()
        self.connect = Connect()

    def handle(self, method, target, headers, body, peer):
        """Devuelve (estado, contenido, cabeceras extra)."""
        url = urlsplit(target)
        query = {name: values[-1] for name, values in parse_qs(url.query).items()}
        route = url.path
        if method == "GET" and route == "/healthz":
            return 200, {"status": "ok", "service": "sonaris-listen", "api_version": "v1"}, {}
        if method == "POST" and route == "/api/v1/register":
            return self.register(headers, body, peer)
        if route.startswith("/1/"):
            with db.connect(self.path) as connection:
                return listenbrainz(connection, method, route, headers, body)
        if method == "POST" and route == "/api/v1/login":
            return self.login(headers, body, peer)
        known = ("/api/v1/connect", "/api/v1/scrobbles/progress", "/api/v1/scrobbles", "/api/v1/me", "/api/v1/wrapped", "/api/v1/social", "/api/v1/ritmo",
                 "/api/v1/waves")
        if not (route in known or route.startswith("/api/v1/me/")):
            raise HttpError(404, "Not Found")
        allowed = {"/api/v1/connect": ("POST",), "/api/v1/scrobbles/progress": ("POST",),
                   "/api/v1/waves": ("POST",), "/api/v1/scrobbles": ("POST",), "/api/v1/wrapped": ("GET", "POST"),
                   "/api/v1/social": ("GET", "POST"), "/api/v1/ritmo": ("GET", "POST")}.get(route, ("GET",))
        if method not in allowed:
            raise HttpError(405, "Method Not Allowed")
        with db.connect(self.path) as connection:
            user = current_user(connection, headers)
            if route in ("/api/v1/scrobbles", "/api/v1/scrobbles/progress"):
                progress = route.endswith("/progress")
                listen = schemas.scrobble(parse_body(headers, body), progress=progress)
                return create_scrobble(connection, user["id"], listen, progress=progress)
            if route == "/api/v1/connect":
                payload = parse_body(headers, body)
                try:
                    return 200, self.connect.exchange(user["id"], payload), {"Cache-Control": "no-store"}
                except ValueError:
                    raise HttpError(409, "Dispositivo o transferencia no disponible.") from None
            if route == "/api/v1/waves":
                payload = parse_body(headers, body)
                try:
                    result = waves.exchange(connection, user, payload)
                except ValueError:
                    raise HttpError(422, "Referencia de Sonaris Waves no válida.") from None
                if result is None:
                    raise HttpError(404, "Código desconocido o de otra biblioteca.")
                return 200, result, {"Cache-Control": "no-store"}
            if route == "/api/v1/ritmo":
                community, me, name = ritmo.member(connection, user)
                try:
                    if method == "GET":
                        return 200, {"invites": self.rooms.invites(community, me)}, {}
                    return 200, self.rooms.change(community, me, name, parse_body(headers, body)), {}
                except ritmo.RitmoError as error:
                    raise HttpError(error.status, error.detail) from None
            if route == "/api/v1/social":
                try:
                    if method == "GET":
                        return 200, social.snapshot(connection, user), {}
                    payload = parse_body(headers, body)
                    connection.execute("BEGIN IMMEDIATE")
                    return 200, social.change(connection, user, payload), {}
                except social.SocialError as error:
                    raise HttpError(error.status, error.detail) from None
            if method == "POST":
                return 200, set_wrapped_lock(connection, user, parse_body(headers, body)), {}
            with STATS_LOCK:
                content = read(connection, user, route, query)
            if route == "/api/v1/wrapped" or route.startswith("/api/v1/me/wrapped/"):
                return 200, content, {"Cache-Control": "no-store"}
            return 200, content, {}

    def limit(self, headers, peer):
        client = peer
        # La cabecera solo es fiable si la añade cloudflared desde este mismo equipo.
        if peer in ("127.0.0.1", "::1") and headers.get("cf-connecting-ip"):
            try:
                client = str(ipaddress.ip_address(headers["cf-connecting-ip"].strip()))
            except ValueError:
                raise HttpError(400, "Invalid client IP") from None
        self.rate_limit.check(client)

    def login(self, headers, body, peer):
        self.limit(headers, peer)
        payload = schemas.login(parse_body(headers, body))
        server, username = normalize_navidrome_identity(payload["server"], payload["username"])
        with db.connect(self.path) as connection:
            url = navidrome_login.check_url(connection, server)
        if url is None:
            raise HttpError(403, "Listen no reconoce esa dirección de Navidrome. Usa un código o "
                                 "autorízala en el servidor (ver README).")
        # Fuera de la transacción: Navidrome puede tardar.
        try:
            valid = navidrome_login.verify(url, username, payload["salt"], payload["token"])
        except (OSError, ValueError):
            raise HttpError(502, "Listen no pudo comprobar la sesión con Navidrome.") from None
        if not valid:
            self.rate_limit.failed()
            raise HttpError(401, "Navidrome no aceptó la sesión.")
        with db.connect(self.path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            user = accounts.find_user(connection, server, username)
            user_id = user["id"] if user else accounts.create_user(connection, server, username)
            _token_id, token = accounts.issue_token(connection, user_id, payload["label"])
        return 201, {"user_id": user_id, "token": token, "kind": "navidrome"}, {"Cache-Control": "no-store"}

    def register(self, headers, body, peer):
        self.limit(headers, peer)
        payload = schemas.registration(parse_body(headers, body))
        server, username = normalize_navidrome_identity(payload["server"], payload["username"])
        try:
            with db.connect(self.path) as connection:
                result = accounts.redeem_code(connection, payload["code"], server, username, payload["label"])
        except accounts.AccountError as error:
            if error.status == 400:
                self.rate_limit.failed()
            raise HttpError(error.status, error.detail) from None
        return 201, result, {"Cache-Control": "no-store"}


class _Reader(io.RawIOBase):
    """Lee del socket a tramos para poder soltar una conexión inactiva.

    En Windows, shutdown() desde otro hilo no despierta a quien está esperando datos."""

    def __init__(self, connection, server, timeout):
        self.connection = connection
        self.server = server
        self.timeout = timeout

    def readable(self):
        return True

    def readinto(self, buffer):
        deadline = monotonic() + self.timeout
        while self.connection not in self.server.evicted:
            if select.select([self.connection], [], [], 0.1)[0]:
                return self.connection.recv_into(buffer)
            if monotonic() >= deadline:
                raise socket.timeout("timed out")
        return 0


class Handler(BaseHTTPRequestHandler):
    server_version = "SonarisListen"
    sys_version = ""
    # Libera las conexiones que se quedan a medias (Wi-Fi del móvil dormido).
    timeout = 30

    def setup(self):
        super().setup()
        self.rfile.close()
        self.reader = _Reader(self.connection, self.server, self.timeout)
        self.rfile = io.BufferedReader(self.reader)

    def discard(self, length):
        """Descarta un cuerpo demasiado grande: cerrar sin leerlo corta la conexión
        antes de que el cliente reciba el 413."""
        self.reader.timeout = 0.5
        deadline = monotonic() + 2
        try:
            while length > 0 and monotonic() < deadline:
                chunk = self.rfile.read1(min(length, MAX_BODY_BYTES))
                if not chunk:
                    break
                length -= len(chunk)
        except socket.timeout:
            pass

    def parse_request(self):
        parsed = super().parse_request()
        # Ya ha dicho qué quiere: deja de ser candidata a cortarse por inactiva.
        self.server.busy(self.connection)
        return parsed

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_OPTIONS(self):
        if self.headers.get("Origin") not in self.server.origins:
            self.reply(400, None, {})
            return
        self.reply(204, None, {
            "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
            "Access-Control-Allow-Headers": "Authorization, Content-Type",
            "Access-Control-Allow-Private-Network": "true",
            "Access-Control-Max-Age": "600",
        })

    def dispatch(self, method):
        try:
            body = b""
            if method == "POST":
                try:
                    length = int(self.headers.get("Content-Length", ""))
                except ValueError:
                    raise HttpError(411, "Content-Length required") from None
                limit = 1024 * 1024 if self.path == "/api/v1/connect" else MAX_BODY_BYTES
                if not 0 <= length <= limit:
                    self.discard(min(length, 16 * MAX_BODY_BYTES))
                    raise HttpError(413, "Body too large")
                try:
                    body = self.rfile.read(length)
                except socket.timeout:
                    raise HttpError(408, "Request body timed out") from None
            headers = {name.lower(): value for name, value in self.headers.items()}
            status, content, extra = self.server.api.handle(
                method, self.path, headers, body, self.client_address[0]
            )
        except HttpError as error:
            status, content, extra = error.status, {"detail": error.detail}, error.headers
        except ValueError as error:
            status, content, extra = 422, {"detail": str(error)}, {}
        except Exception:
            traceback.print_exc(file=sys.stderr)
            status, content, extra = 500, {"detail": "Error interno de Sonaris Listen."}, {}
            if self.path.startswith("/1/"):
                # Sin `code`, Navidrome daría la escucha por enviada y la borraría de su cola.
                status, content = 503, {"code": 503, "error": content["detail"]}
        self.reply(status, content, extra)

    def reply(self, status, content, headers):
        payload = b"" if content is None else json.dumps(content).encode("utf-8")
        self.send_response(status)
        if content is not None:
            self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("X-Content-Type-Options", "nosniff")
        origin = self.headers.get("Origin")
        if origin in self.server.origins:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Un hilo por conexión sin tope agotaría la memoria del teléfono.
    max_connections = 32
    # En un pico las demás esperan turno; solo se cortan si no se libera ninguna.
    slot_wait_seconds = 5
    # Con todos los huecos ocupados, quien lleve más de esto sin enviar su petición lo pierde.
    idle_seconds = 1
    request_queue_size = 128

    def busy(self, request):
        with self.idle_lock:
            self.idle.pop(request, None)

    def drop_idle(self):
        """Corta la conexión más antigua que aún no ha pedido nada."""
        with self.idle_lock:
            oldest = next(iter(self.idle), None)
            if oldest is None or monotonic() - self.idle[oldest] < self.idle_seconds:
                return
            del self.idle[oldest]
            self.evicted.add(oldest)

    def process_request(self, request, client_address):
        deadline = monotonic() + self.slot_wait_seconds
        while not self.slots.acquire(timeout=0.1):
            self.drop_idle()
            if monotonic() >= deadline:
                self.shutdown_request(request)
                return
        with self.idle_lock:
            self.idle[request] = monotonic()
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.busy(request)
            self.evicted.discard(request)
            self.slots.release()

    def __init__(self, address, path, origins=None):
        self.slots = BoundedSemaphore(self.max_connections)
        self.idle = OrderedDict()
        self.evicted = set()
        self.idle_lock = Lock()
        db.migrate(path)
        self.api = Api(path)
        self.origins = set(cors_origins() if origins is None else origins)
        super().__init__(address, Handler)
