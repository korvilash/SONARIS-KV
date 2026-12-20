import argparse
from datetime import timedelta
import json
import socket
import sys
from urllib.request import ProxyHandler, build_opener

from . import accounts, db
from .config import database_path, listen_host, listen_port, public_url
from .identity import normalize_navidrome_identity


def local_addresses() -> list:
    """IP de la red local sin depender de herramientas que Android restringe."""
    found = []
    # Conectar un socket UDP no envía nada: solo elige la interfaz de salida.
    for target in ("192.168.0.1", "10.255.255.255", "8.8.8.8"):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            try:
                probe.connect((target, 80))
                address = probe.getsockname()[0]
            except OSError:
                continue
        if not address.startswith(("127.", "0.")) and address not in found:
            found.append(address)
    return found


def app_addresses() -> list:
    """Lo que hay que escribir en la app; añade http:// y el puerto 8765 sola."""
    if public_url():
        return [public_url()]
    host, port = listen_host(), listen_port()
    if host in ("127.0.0.1", "localhost"):
        hosts = ["127.0.0.1"]
    elif host in ("0.0.0.0", ""):
        hosts = local_addresses()
    else:
        hosts = [host]
    return [value if port == 8765 else f"{value}:{port}" for value in hosts]


def server_running() -> bool:
    host = listen_host()
    if host in ("0.0.0.0", ""):
        host = "127.0.0.1"
    try:
        with build_opener(ProxyHandler({})).open(f"http://{host}:{listen_port()}/healthz", timeout=3) as response:
            return json.load(response).get("service") == "sonaris-listen"
    except (OSError, ValueError):
        return False


def print_addresses():
    addresses = app_addresses()
    if not addresses:
        print("  (no se detectó la IP: mírala en los ajustes Wi-Fi del teléfono)")
    for address in addresses:
        print(f"  {address}")


def pair():
    with db.connect(database_path()) as connection:
        _code_id, code, _expires = accounts.create_code(
            connection, "pair", timedelta(minutes=accounts.PAIR_MINUTES)
        )
    print("\nEn Sonaris KV inicia sesión, abre Listen y escribe:\n")
    print("Dirección del servidor:")
    print_addresses()
    print(f"\nCódigo:  {code[:4]}-{code[4:]}\n")
    print(f"Vale para un solo dispositivo y caduca en {accounts.PAIR_MINUTES} minutos.")
    print("Es solo para tus dispositivos; para otras personas usa 'invite'.")
    if not server_running():
        print("\nAviso: el servidor no responde todavía. Arráncalo antes de conectar.", file=sys.stderr)


def status():
    print(f"Servidor: {'en marcha' if server_running() else 'parado'}")
    print("Direcciones para la app:")
    print_addresses()
    print(f"Base de datos: {database_path()}")
    with db.connect(database_path()) as connection:
        users = connection.execute("SELECT count(*) FROM users").fetchone()[0]
        listens = connection.execute("SELECT count(*) FROM listens").fetchone()[0]
    print(f"Usuarios: {users}\nEscuchas: {listens}")


def devices():
    with db.connect(database_path()) as connection:
        rows = connection.execute(
            "SELECT api_tokens.id, label, navidrome_username, user_id, api_tokens.created_at, revoked_at "
            "FROM api_tokens JOIN users ON users.id = user_id ORDER BY api_tokens.created_at"
        ).fetchall()
    for row in rows:
        state = "revocado" if row["revoked_at"] else "activo"
        print(f"Token {row['id']} ({state})\n  {row['navidrome_username']} · {row['label']} · "
              f"{row['created_at'][:16]} UTC · usuario {row['user_id']}")
    if not rows:
        print("Todavía no hay dispositivos conectados.")


def link_navidrome(connection, username: str, user_id: str):
    sql = "SELECT id FROM users WHERE " + ("id = ?" if user_id else "navidrome_username = ?")
    rows = connection.execute(sql, (user_id or username,)).fetchall()
    if len(rows) != 1:
        raise SystemExit(
            "No hay exactamente una cuenta así; conecta primero la app o usa --user-id (míralo en 'devices')."
        )
    _token_id, token = accounts.issue_token(connection, rows[0][0], "Navidrome")
    print("\n1. En la configuración de Navidrome añade esta variable y reinícialo:\n")
    for address in app_addresses() or ["IP-DE-ESTE-EQUIPO"]:
        if "://" not in address:
            address = "http://" + (address if ":" in address else f"{address}:8765")
        print(f"   ND_LISTENBRAINZ_BASEURL={address.rstrip('/')}/1/")
    print(f"   (si Navidrome corre en este mismo equipo, usa http://127.0.0.1:{listen_port()}/1/)")
    print("\n2. En Navidrome abre tus ajustes personales, activa 'Scrobble to ListenBrainz'")
    print("   y pega este token (no se puede recuperar):\n")
    print(f"   {token}\n")


def serve():
    from .main import Server

    host, port = listen_host(), listen_port()
    try:
        server = Server((host, port), database_path())
    except OSError as error:
        raise SystemExit(f"No se pudo escuchar en {host}:{port}: {error}") from None
    print(f"Sonaris Listen escuchando en {host}:{port}", file=sys.stderr, flush=True)
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def print_token(connection, user_id: str, label: str):
    token_id, raw_token = accounts.issue_token(connection, user_id, label)
    print(f"Token ID: {token_id}")
    print(f"Token (mostrar y guardar ahora; no se puede recuperar): {raw_token}")


def lookup_debuts():
    """Consulta ahora los años de debut que faltan, sin esperar a que alguien abra el Wrapped."""
    from datetime import datetime, timezone
    from . import debuts, editions, stats

    if not debuts.enabled():
        raise SystemExit("Las consultas a MusicBrainz están desactivadas (SONARIS_LISTEN_MUSICBRAINZ=0).")
    path = database_path()
    wanted = {}
    with db.connect(path) as connection:
        year = editions.current_year(datetime.now(timezone.utc))
        for row in connection.execute("SELECT id FROM users").fetchall():
            # El 20 de diciembre aún se consulta la edición que acaba de cerrarse.
            for edition in (year - 1, year):
                result = stats.wrapped(connection, row[0], edition)
                # Un artista compartido junta lo que ha escuchado cada cuenta.
                for key, (name, titles) in result["pending_debuts"].items():
                    wanted.setdefault(key, (name, set()))[1].update(titles)
    if not wanted:
        print("No falta ningún artista (o no se puede leer la biblioteca de Navidrome).")
        return
    print(f"Consultando {len(wanted)} artistas en MusicBrainz (unos segundos cada uno)…")
    found = debuts.resolve(path, wanted, report=lambda name, year: print(f"  {name}: {year or 'sin dato fiable'}"))
    print(f"Listo: {found} de {len(wanted)} con año de debut.")


def administer(connection, args):
    if args.command == "create-user":
        try:
            server, username = normalize_navidrome_identity(args.navidrome_server, args.username)
        except ValueError as error:
            raise SystemExit(str(error)) from error
        if accounts.find_user(connection, server, username):
            raise SystemExit("Esta identidad de Navidrome ya está registrada.")
        user_id = accounts.create_user(connection, server, username)
        print(f"Usuario Sonaris Listen: {user_id}")
        print_token(connection, user_id, args.label)
    elif args.command in ("create-invite", "invite"):
        invite_id, code, expires_at = accounts.create_code(
            connection, "invite", timedelta(days=args.expires_in_days)
        )
        print(f"Invitación ID: {invite_id}")
        print(f"Código de invitación (mostrar y guardar ahora): {code}")
        print(f"Caduca: {expires_at.isoformat()}")
        print("Dirección del servidor:")
        print_addresses()
    elif args.command == "revoke-invite":
        row = connection.execute(
            "SELECT consumed_at FROM registration_invites WHERE id = ?", (args.invite_id,)
        ).fetchone()
        if row is None:
            raise SystemExit(f"No existe la invitación {args.invite_id}.")
        if row["consumed_at"] is not None:
            raise SystemExit("La invitación ya fue utilizada.")
        connection.execute(
            "UPDATE registration_invites SET revoked_at = coalesce(revoked_at, ?) WHERE id = ?",
            (db.to_db(db.now()), args.invite_id),
        )
        print("Invitación revocada.")
    elif args.command == "add-url":
        try:
            server, _username = normalize_navidrome_identity(args.navidrome_server, "x")
            user_id = args.user_id
            if not user_id:
                rows = connection.execute(
                    "SELECT id FROM users WHERE navidrome_username = ?", (args.username,)
                ).fetchall()
                if len(rows) != 1:
                    raise SystemExit("Indica la cuenta con --user-id (míralo en 'devices').")
                user_id = rows[0][0]
            accounts.add_alias(connection, user_id, server)
        except (ValueError, accounts.AccountError) as error:
            raise SystemExit(str(error)) from error
        print(f"URL añadida a la cuenta: {server}")
    elif args.command == "admin":
        if args.user_id:
            rows = connection.execute("SELECT id FROM users WHERE id = ?", (args.user_id,)).fetchall()
        else:
            rows = connection.execute(
                "SELECT id FROM users WHERE navidrome_username = ?", (args.username,)
            ).fetchall()
        if len(rows) != 1:
            raise SystemExit(
                "No hay exactamente una cuenta así; conecta primero la app o usa --user-id (míralo en 'devices')."
            )
        connection.execute("UPDATE users SET is_admin = ? WHERE id = ?", (0 if args.remove else 1, rows[0][0]))
        print("Permiso de administrador retirado." if args.remove
              else "Cuenta marcada como administradora: ya puede desbloquear el Wrapped desde la app.")
    elif args.command == "navidrome":
        link_navidrome(connection, args.username, args.user_id)
    elif args.command == "create-token":
        if connection.execute("SELECT 1 FROM users WHERE id = ?", (args.user_id,)).fetchone() is None:
            raise SystemExit(f"No existe el usuario {args.user_id}.")
        print_token(connection, args.user_id, args.label)
    elif args.command == "revoke-token":
        updated = connection.execute(
            "UPDATE api_tokens SET revoked_at = coalesce(revoked_at, ?) WHERE id = ?",
            (db.to_db(db.now()), args.token_id),
        )
        if updated.rowcount != 1:
            raise SystemExit(f"No existe el token {args.token_id}.")
        print("Token revocado.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="sonaris-listen")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("serve", help="Arrancar la API")
    commands.add_parser("pair", help="Código para conectar un dispositivo propio")
    commands.add_parser("status", help="Estado y direcciones")
    commands.add_parser("devices", help="Dispositivos y tokens emitidos")
    commands.add_parser("migrate", help="Aplicar migraciones de la base")
    commands.add_parser("debuts", help="Buscar en MusicBrainz los años de debut que faltan")
    create = commands.add_parser("create-user", help="Crear una identidad y su token a mano")
    create.add_argument("--navidrome-server", required=True)
    create.add_argument("--username", required=True)
    create.add_argument("--label", default="initial-device")
    invite = commands.add_parser("create-invite", aliases=["invite"], help="Invitar a otra persona")
    invite.add_argument("--expires-in-days", type=int, default=7)
    revoke_invite = commands.add_parser("revoke-invite", help="Revocar una invitación sin usar")
    revoke_invite.add_argument("--invite-id", required=True)
    add_url = commands.add_parser("add-url", help="Aceptar otra URL de Navidrome en una cuenta")
    add_url.add_argument("--navidrome-server", required=True)
    owner = add_url.add_mutually_exclusive_group(required=True)
    owner.add_argument("--username")
    owner.add_argument("--user-id")
    admin = commands.add_parser("admin", help="Permitir que una cuenta desbloquee el Wrapped")
    who = admin.add_mutually_exclusive_group(required=True)
    who.add_argument("--username")
    who.add_argument("--user-id")
    admin.add_argument("--remove", action="store_true")
    link = commands.add_parser("navidrome", help="Guardar las escuchas de otras apps vía Navidrome")
    account = link.add_mutually_exclusive_group(required=True)
    account.add_argument("--username")
    account.add_argument("--user-id")
    token = commands.add_parser("create-token", help="Emitir un token para un usuario")
    token.add_argument("--user-id", required=True)
    token.add_argument("--label", required=True)
    revoke = commands.add_parser("revoke-token", help="Revocar un token")
    revoke.add_argument("--token-id", required=True)
    args = parser.parse_args(argv)

    if args.command in ("create-invite", "invite") and not 1 <= args.expires_in_days <= 30:
        parser.error("--expires-in-days debe estar entre 1 y 30.")
    if args.command == "serve":
        serve()
        return
    db.migrate(database_path())
    if args.command == "migrate":
        print("Database migrations applied.")
    elif args.command == "pair":
        pair()
    elif args.command == "status":
        status()
    elif args.command == "devices":
        devices()
    elif args.command == "debuts":
        lookup_debuts()
    else:
        with db.connect(database_path()) as connection:
            administer(connection, args)


if __name__ == "__main__":
    main()
