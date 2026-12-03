import argparse
from datetime import datetime, timezone
from hashlib import sha256
import secrets
from urllib.parse import urlsplit
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from .config import database_url
from .db import make_engine, make_session_factory
from .models import ApiToken, User


def migration_config() -> Config:
    config = Config("alembic.ini")
    config.set_main_option("sqlalchemy.url", database_url().replace("%", "%%"))
    return config


def issue_token(session, user_id: str, label: str):
    user = session.get(User, user_id)
    if user is None:
        raise SystemExit(f"No existe el usuario {user_id}.")
    raw_token = secrets.token_urlsafe(48)
    token = ApiToken(
        id=str(uuid4()),
        user_id=user.id,
        label=label,
        token_hash=sha256(raw_token.encode("utf-8")).hexdigest(),
        created_at=datetime.now(timezone.utc),
    )
    session.add(token)
    session.commit()
    print(f"Token ID: {token.id}")
    print(f"Token (mostrar y guardar ahora; no se puede recuperar): {raw_token}")


def main():
    parser = argparse.ArgumentParser(prog="sonaris-listen")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Apply database migrations")
    create = commands.add_parser("create-user", help="Create a Listen identity")
    create.add_argument("--navidrome-server", required=True)
    create.add_argument("--username", required=True)
    create.add_argument("--label", default="initial-device")
    token = commands.add_parser("create-token", help="Issue a token for an existing user")
    token.add_argument("--user-id", required=True)
    token.add_argument("--label", required=True)
    revoke = commands.add_parser("revoke-token", help="Revoke an API token")
    revoke.add_argument("--token-id", required=True)
    args = parser.parse_args()

    if args.command == "migrate":
        command.upgrade(migration_config(), "head")
        print("Database migrations applied.")
        return

    engine = make_engine(database_url())
    factory = make_session_factory(engine)
    with factory() as session:
        if args.command == "create-user":
            server = args.navidrome_server.strip().rstrip("/")
            username = args.username.strip()
            parsed_server = urlsplit(server)
            if (
                parsed_server.scheme not in {"http", "https"}
                or not parsed_server.hostname
                or parsed_server.username
                or parsed_server.password
                or parsed_server.query
                or parsed_server.fragment
                or not username
            ):
                raise SystemExit(
                    "La URL del servidor debe usar http(s), no incluir credenciales ni parámetros, "
                    "y el nombre de usuario es obligatorio."
                )
            if session.scalar(select(User.id).where(
                User.navidrome_server == server, User.navidrome_username == username
            )):
                raise SystemExit("Esta identidad de Navidrome ya está registrada.")
            user = User(
                id=str(uuid4()),
                navidrome_server=server,
                navidrome_username=username,
                created_at=datetime.now(timezone.utc),
            )
            session.add(user)
            session.commit()
            print(f"Usuario Sonaris Listen: {user.id}")
            issue_token(session, user.id, args.label)
        elif args.command == "create-token":
            issue_token(session, args.user_id, args.label)
        elif args.command == "revoke-token":
            token = session.get(ApiToken, args.token_id)
            if token is None:
                raise SystemExit(f"No existe el token {args.token_id}.")
            if token.revoked_at is None:
                token.revoked_at = datetime.now(timezone.utc)
                session.commit()
            print("Token revocado.")
    engine.dispose()


if __name__ == "__main__":
    main()
