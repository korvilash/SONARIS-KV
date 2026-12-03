import argparse
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import secrets
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text

from .config import database_url
from .db import make_engine, make_session_factory
from .identity import normalize_navidrome_identity
from .models import ApiToken, RegistrationInvite, User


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


def stamp_unversioned_initial_schema(config: Config):
    expected_columns = {
        "users": {"id", "navidrome_server", "navidrome_username", "created_at"},
        "api_tokens": {"id", "user_id", "label", "token_hash", "created_at", "revoked_at"},
        "listens": {
            "id", "user_id", "event_id", "track_id", "title", "artist", "album",
            "artist_id", "album_id", "version", "duration_seconds", "listened_seconds",
            "started_at", "scrobbled_at",
        },
    }
    engine = make_engine(database_url())
    should_stamp = False
    try:
        inspector = inspect(engine)
        tables = set(inspector.get_table_names())
        legacy_tables = set(expected_columns)
        existing_legacy_tables = tables & legacy_tables
        if "alembic_version" not in tables:
            if existing_legacy_tables:
                raise SystemExit(
                    "La base contiene tablas Listen sin tabla de versiones; "
                    "no se modificó para evitar una migración insegura."
                )
            return
        with engine.connect() as connection:
            revisions = connection.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalars().all()
        if revisions or not existing_legacy_tables:
            return
        if not legacy_tables.issubset(tables):
            raise SystemExit(
                "La base contiene un esquema Listen incompleto sin versión; "
                "no se modificó para evitar una pérdida de datos."
            )
        for table, columns in expected_columns.items():
            actual_columns = {column["name"] for column in inspector.get_columns(table)}
            if not columns.issubset(actual_columns):
                raise SystemExit(
                    f"La tabla {table} no coincide con el esquema inicial; "
                    "no se modificó la base."
                )
        should_stamp = True
    finally:
        engine.dispose()

    if should_stamp:
        command.stamp(config, "0001_initial")
        print("Esquema inicial existente reconocido; versión 0001 marcada sin alterar los datos.")


def main():
    parser = argparse.ArgumentParser(prog="sonaris-listen")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="Apply database migrations")
    create = commands.add_parser("create-user", help="Create a Listen identity")
    create.add_argument("--navidrome-server", required=True)
    create.add_argument("--username", required=True)
    create.add_argument("--label", default="initial-device")
    invite = commands.add_parser("create-invite", help="Create a one-use registration invite")
    invite.add_argument("--expires-in-days", type=int, default=7)
    revoke_invite = commands.add_parser("revoke-invite", help="Revoke an unused registration invite")
    revoke_invite.add_argument("--invite-id", required=True)
    token = commands.add_parser("create-token", help="Issue a token for an existing user")
    token.add_argument("--user-id", required=True)
    token.add_argument("--label", required=True)
    revoke = commands.add_parser("revoke-token", help="Revoke an API token")
    revoke.add_argument("--token-id", required=True)
    args = parser.parse_args()

    if args.command == "migrate":
        config = migration_config()
        stamp_unversioned_initial_schema(config)
        command.upgrade(config, "head")
        print("Database migrations applied.")
        return

    if args.command == "create-invite" and not 1 <= args.expires_in_days <= 30:
        parser.error("--expires-in-days debe estar entre 1 y 30.")

    engine = make_engine(database_url())
    factory = make_session_factory(engine)
    with factory() as session:
        if args.command == "create-user":
            try:
                server, username = normalize_navidrome_identity(
                    args.navidrome_server, args.username
                )
            except ValueError as error:
                raise SystemExit(str(error)) from error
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
        elif args.command == "create-invite":
            raw_code = secrets.token_urlsafe(32)
            now = datetime.now(timezone.utc)
            invite = RegistrationInvite(
                id=str(uuid4()),
                code_hash=sha256(raw_code.encode("utf-8")).hexdigest(),
                created_at=now,
                expires_at=now + timedelta(days=args.expires_in_days),
            )
            session.add(invite)
            session.commit()
            print(f"Invitación ID: {invite.id}")
            print(f"Código de invitación (mostrar y guardar ahora): {raw_code}")
            print(f"Caduca: {invite.expires_at.isoformat()}")
        elif args.command == "revoke-invite":
            invite = session.get(RegistrationInvite, args.invite_id)
            if invite is None:
                raise SystemExit(f"No existe la invitación {args.invite_id}.")
            if invite.consumed_at is not None:
                raise SystemExit("La invitación ya fue utilizada.")
            if invite.revoked_at is None:
                invite.revoked_at = datetime.now(timezone.utc)
                session.commit()
            print("Invitación revocada.")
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
