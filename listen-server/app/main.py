"""API HTTP de Sonaris Listen. Solo biblioteca estándar: en Termux no compila nada."""
from collections import OrderedDict
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import sys
from threading import BoundedSemaphore, Lock
from time import monotonic
import traceback
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from . import accounts, db, schemas, stats
from .config import cors_origins
from .identity import normalize_navidrome_identity

MAX_BODY_BYTES = 64 * 1024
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


def parse_body(headers, body) -> dict:
    if headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HttpError(415, "Content-Type must be application/json")
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (ValueError, RecursionError):
        raise HttpError(422, "Invalid JSON body") from None
    if not isinstance(parsed, dict):
        raise HttpError(422, "The body must be a JSON object")
    return parsed


def current_user(connection, headers):
    scheme, _, token = headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HttpError(401, "Bearer token required", {"WWW-Authenticate": "Bearer"})
    user = connection.execute(
        "SELECT users.* FROM api_tokens JOIN users ON users.id = api_tokens.user_id "
        "WHERE token_hash = ? AND revoked_at IS NULL",
        (accounts.digest(token.strip()),),
    ).fetchone()
    if user is None:
        raise HttpError(401, "Invalid or revoked token", {"WWW-Authenticate": "Bearer"})
    return user


def create_scrobble(connection, user_id, listen):
    listen_id = str(uuid4())
    values = dict(listen, id=listen_id, user_id=user_id,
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
    return [listen_json(row) for row in rows]


def wrapped_unlocked(connection) -> bool:
    """Bloqueado mientras un administrador no lo abra."""
    row = connection.execute("SELECT value FROM settings WHERE name = 'wrapped_unlocked'").fetchone()
    return row is not None and row[0] == "1"


def wrapped_state(connection, user) -> dict:
    return {"unlocked": wrapped_unlocked(connection), "admin": bool(user["is_admin"])}


def set_wrapped_lock(connection, user, payload) -> dict:
    if not user["is_admin"]:
        raise HttpError(403, "Solo un administrador puede cambiar el Wrapped.")
    if not isinstance(payload.get("unlocked"), bool):
        raise HttpError(422, "unlocked must be a boolean")
    connection.execute(
        "INSERT OR REPLACE INTO settings (name, value) VALUES ('wrapped_unlocked', ?)",
        ("1" if payload["unlocked"] else "0",),
    )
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
        if not wrapped_unlocked(connection):
            raise HttpError(403, "El Wrapped todavía está bloqueado.")
        year = bounded_integer(route.rsplit("/", 1)[1], 2000, datetime.now(timezone.utc).year, "Wrapped year")
        return stats.wrapped(connection, user_id, year)
    if route == "/api/v1/me/activity":
        limit = bounded_integer(query.get("limit", "20"), 1, 100, "limit")
        return history(connection, user_id, "all_time", None, limit, None)
    period = query.get("period", "all_time")
    if period not in schemas.PERIODS:
        raise HttpError(422, "Invalid period")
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


class Api:
    def __init__(self, path):
        self.path = path
        self.rate_limit = RateLimit()

    def handle(self, method, target, headers, body, peer):
        """Devuelve (estado, contenido, cabeceras extra)."""
        url = urlsplit(target)
        query = {name: values[-1] for name, values in parse_qs(url.query).items()}
        route = url.path
        if method == "GET" and route == "/healthz":
            return 200, {"status": "ok", "service": "sonaris-listen", "api_version": "v1"}, {}
        if method == "POST" and route == "/api/v1/register":
            return self.register(headers, body, peer)
        known = ("/api/v1/scrobbles", "/api/v1/me", "/api/v1/wrapped")
        if not (route in known or route.startswith("/api/v1/me/")):
            raise HttpError(404, "Not Found")
        allowed = {"/api/v1/scrobbles": ("POST",), "/api/v1/wrapped": ("GET", "POST")}.get(route, ("GET",))
        if method not in allowed:
            raise HttpError(405, "Method Not Allowed")
        with db.connect(self.path) as connection:
            user = current_user(connection, headers)
            if route == "/api/v1/scrobbles":
                return create_scrobble(connection, user["id"], schemas.scrobble(parse_body(headers, body)))
            if method == "POST":
                return 200, set_wrapped_lock(connection, user, parse_body(headers, body)), {}
            return 200, read(connection, user, route, query), {}

    def register(self, headers, body, peer):
        client = peer
        # La cabecera solo es fiable si la añade cloudflared desde este mismo equipo.
        if peer in ("127.0.0.1", "::1") and headers.get("cf-connecting-ip"):
            try:
                client = str(ipaddress.ip_address(headers["cf-connecting-ip"].strip()))
            except ValueError:
                raise HttpError(400, "Invalid client IP") from None
        self.rate_limit.check(client)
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


class Handler(BaseHTTPRequestHandler):
    server_version = "SonarisListen"
    sys_version = ""
    # Libera las conexiones que se quedan a medias (Wi-Fi del móvil dormido).
    timeout = 30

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
                if not 0 <= length <= MAX_BODY_BYTES:
                    raise HttpError(413, "Body too large")
                body = self.rfile.read(length)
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

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()

    def __init__(self, address, path, origins=None):
        self.slots = BoundedSemaphore(self.max_connections)
        db.migrate(path)
        self.api = Api(path)
        self.origins = set(cors_origins() if origins is None else origins)
        super().__init__(address, Handler)
