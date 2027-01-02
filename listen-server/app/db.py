from contextlib import contextmanager
from datetime import datetime, timezone
import sqlite3

from .artists import main_artist

# El formato de fecha y la tabla alembic_version son los de las versiones
# anteriores (SQLAlchemy + Alembic): las bases existentes se usan tal cual.
TIME_FORMAT = "%Y-%m-%d %H:%M:%S.%f"

LEGACY_COLUMNS = {
    "users": {"id", "navidrome_server", "navidrome_username", "created_at"},
    "api_tokens": {"id", "user_id", "label", "token_hash", "created_at", "revoked_at"},
    "listens": {
        "id", "user_id", "event_id", "track_id", "title", "artist", "album",
        "artist_id", "album_id", "version", "duration_seconds", "listened_seconds",
        "started_at", "scrobbled_at",
    },
}

# Cada cambio de esquema es una entrada nueva al final; no editar las publicadas.
MIGRATIONS = (
    ("0001_initial", (
        """CREATE TABLE users (
            id VARCHAR(36) NOT NULL PRIMARY KEY,
            navidrome_server VARCHAR(2048) NOT NULL,
            navidrome_username VARCHAR(255) NOT NULL,
            created_at DATETIME NOT NULL,
            CONSTRAINT uq_user_navidrome_identity UNIQUE (navidrome_server, navidrome_username)
        )""",
        """CREATE TABLE api_tokens (
            id VARCHAR(36) NOT NULL PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            label VARCHAR(120) NOT NULL,
            token_hash VARCHAR(64) NOT NULL UNIQUE,
            created_at DATETIME NOT NULL,
            revoked_at DATETIME
        )""",
        """CREATE TABLE listens (
            id VARCHAR(36) NOT NULL PRIMARY KEY,
            user_id VARCHAR(36) NOT NULL REFERENCES users (id) ON DELETE RESTRICT,
            event_id VARCHAR(36) NOT NULL,
            track_id VARCHAR(512) NOT NULL,
            title VARCHAR(512) NOT NULL,
            artist VARCHAR(512) NOT NULL,
            album VARCHAR(512) NOT NULL,
            artist_id VARCHAR(512),
            album_id VARCHAR(512),
            version VARCHAR(512),
            duration_seconds INTEGER NOT NULL,
            listened_seconds INTEGER NOT NULL,
            started_at DATETIME NOT NULL,
            scrobbled_at DATETIME NOT NULL,
            CONSTRAINT uq_listen_user_event UNIQUE (user_id, event_id)
        )""",
        "CREATE INDEX ix_listens_user_started ON listens (user_id, started_at)",
        "CREATE INDEX ix_listens_user_track ON listens (user_id, track_id)",
        "CREATE INDEX ix_listens_user_artist ON listens (user_id, artist)",
        "CREATE INDEX ix_listens_user_album ON listens (user_id, album, artist)",
    )),
    ("0002_registration_invites", (
        """CREATE TABLE registration_invites (
            id VARCHAR(36) NOT NULL PRIMARY KEY,
            code_hash VARCHAR(64) NOT NULL UNIQUE,
            created_at DATETIME NOT NULL,
            expires_at DATETIME NOT NULL,
            consumed_at DATETIME,
            revoked_at DATETIME
        )""",
    )),
    ("0003_pairing_codes", (
        "ALTER TABLE registration_invites ADD COLUMN kind VARCHAR(8) NOT NULL DEFAULT 'invite'",
    )),
    ("0004_identity_aliases", (
        """CREATE TABLE identity_aliases (
            user_id VARCHAR(36) NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            navidrome_server VARCHAR(2048) NOT NULL,
            created_at DATETIME NOT NULL,
            PRIMARY KEY (user_id, navidrome_server)
        )""",
    )),
    ("0005_wrapped_lock", (
        "ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0",
        """CREATE TABLE settings (
            name VARCHAR(40) NOT NULL PRIMARY KEY,
            value VARCHAR(255) NOT NULL
        )""",
    )),
    ("0006_wrapped_editions", (
        """CREATE TABLE wrapped_editions (
            year INTEGER NOT NULL PRIMARY KEY,
            starts_at VARCHAR(32) NOT NULL,
            ends_at VARCHAR(32),
            unlocked INTEGER NOT NULL DEFAULT 0
        )""",
    )),
    ("0007_wrapped_cutoff", (
        "ALTER TABLE wrapped_editions ADD COLUMN manual_open INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE wrapped_editions ADD COLUMN teaser_at VARCHAR(32)",
    )),
    ("0008_listen_source", (
        "ALTER TABLE listens ADD COLUMN source VARCHAR(16) NOT NULL DEFAULT 'direct'",
        "CREATE INDEX ix_listens_user_title ON listens (user_id, title, artist)",
    )),
    ("0009_main_artist", (
        "ALTER TABLE listens ADD COLUMN main_artist VARCHAR(512)",
    )),
    ("0010_social", (
        """CREATE TABLE social_profiles (
            community TEXT NOT NULL, username TEXT NOT NULL, display_name TEXT NOT NULL,
            nickname TEXT NOT NULL, nick_key TEXT NOT NULL UNIQUE,
            listening TEXT, last_seen REAL NOT NULL DEFAULT 0,
            PRIMARY KEY (community, username))""",
        """CREATE TABLE social_links (
            community TEXT NOT NULL, low TEXT NOT NULL, high TEXT NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'friends', 'rejected')),
            requester TEXT NOT NULL,
            PRIMARY KEY (community, low, high))""",
    )),
    ("0011_artist_debuts", (
        """CREATE TABLE artist_debuts (
            artist_key TEXT NOT NULL PRIMARY KEY, name TEXT NOT NULL,
            year INTEGER, status TEXT NOT NULL, checked_at VARCHAR(32) NOT NULL)""",
    )),
    # Año del último álbum de estudio: NULL = sin consultar, 0 = consultado y sin dato.
    ("0012_debut_latest_album", (
        "ALTER TABLE artist_debuts ADD COLUMN latest_year INTEGER",
    )),
    ("0013_waves", (
        """CREATE TABLE waves (
            code TEXT NOT NULL PRIMARY KEY, library TEXT NOT NULL,
            link TEXT NOT NULL UNIQUE)""",
    )),
    ("0014_social_music", (
        "ALTER TABLE social_profiles ADD COLUMN music TEXT NOT NULL DEFAULT '{}'",
        "ALTER TABLE social_profiles ADD COLUMN account TEXT",
        """CREATE TABLE social_blocks (
            community TEXT, username TEXT, target TEXT, PRIMARY KEY(community, username, target))""",
        """CREATE TABLE social_mail (
            id INTEGER PRIMARY KEY, community TEXT, sender TEXT, recipient TEXT,
            content TEXT, created REAL, seen INTEGER DEFAULT 0)""",
        "CREATE INDEX social_inbox ON social_mail(community,recipient,id)",
        """CREATE TABLE social_blends (
            id INTEGER PRIMARY KEY AUTOINCREMENT, community TEXT, owner TEXT,
            members TEXT, week TEXT, tracks TEXT)""",
    )),
    ("0015_music_requests", (
        """CREATE TABLE music_requests (
            id INTEGER PRIMARY KEY, community TEXT NOT NULL, title TEXT NOT NULL,
            artist TEXT NOT NULL, match_key TEXT NOT NULL, url TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending', handler TEXT, reason TEXT DEFAULT '',
            song TEXT DEFAULT '', revision INTEGER DEFAULT 1)""",
        """CREATE UNIQUE INDEX open_request ON music_requests(community,match_key)
            WHERE status IN ('pending','working')""",
        """CREATE TABLE request_members (
            request_id INTEGER REFERENCES music_requests(id), account TEXT NOT NULL,
            created REAL NOT NULL, unread INTEGER DEFAULT 0, PRIMARY KEY(request_id,account))""",
        "CREATE INDEX requests_by_user ON request_members(account,unread)",
    )),
    ("0016_community", (
        """CREATE TABLE daily_answers (community TEXT, day TEXT, username TEXT, song TEXT NOT NULL,
            PRIMARY KEY(community,day,username))""",
        """CREATE TABLE capsules (account TEXT NOT NULL, title TEXT NOT NULL, created TEXT NOT NULL,
            opens TEXT NOT NULL, contents TEXT NOT NULL, UNIQUE(account,title,opens,contents))""",
        "ALTER TABLE artist_debuts ADD COLUMN country TEXT",
    )),
)


def to_db(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime(TIME_FORMAT)


def from_db(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def now() -> datetime:
    return datetime.now(timezone.utc)


@contextmanager
def connect(path):
    """Conexión de un solo uso: confirma al salir y revierte si hay un error."""
    connection = sqlite3.connect(str(path), timeout=30)
    try:
        connection.row_factory = sqlite3.Row
        connection.create_function("main_artist_of", 2, main_artist)
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=30000")
        connection.execute("PRAGMA synchronous=FULL")
        with connection:
            yield connection
    finally:
        connection.close()


def _current_revision(connection):
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    existing = tables & set(LEGACY_COLUMNS)
    if "alembic_version" not in tables:
        if existing:
            raise SystemExit(
                "La base contiene tablas Listen sin tabla de versiones; "
                "no se modificó para evitar una migración insegura."
            )
        return None
    rows = connection.execute("SELECT version_num FROM alembic_version").fetchall()
    if rows:
        return rows[0][0]
    if not existing:
        return None
    if not set(LEGACY_COLUMNS).issubset(tables):
        raise SystemExit(
            "La base contiene un esquema Listen incompleto sin versión; "
            "no se modificó para evitar una pérdida de datos."
        )
    for table, columns in LEGACY_COLUMNS.items():
        actual = {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}
        if not columns.issubset(actual):
            raise SystemExit(f"La tabla {table} no coincide con el esquema inicial; no se modificó la base.")
    return "0001_initial"


def migrate(path):
    connection = sqlite3.connect(str(path), timeout=30, isolation_level=None)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=FULL")
        # La transacción exclusiva evita que el servicio y la CLI migren a la vez.
        connection.execute("BEGIN IMMEDIATE")
        try:
            current = _current_revision(connection)
            revisions = [revision for revision, _statements in MIGRATIONS]
            if current is not None and current not in revisions:
                raise SystemExit(
                    f"La base usa la versión {current}, más nueva que este servidor. Actualiza Sonaris Listen."
                )
            connection.execute(
                "CREATE TABLE IF NOT EXISTS alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
            )
            for revision, statements in MIGRATIONS[revisions.index(current) + 1 if current else 0:]:
                for statement in statements:
                    connection.execute(statement)
            connection.execute("DELETE FROM alembic_version")
            connection.execute("INSERT INTO alembic_version (version_num) VALUES (?)", (revisions[-1],))
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    finally:
        connection.close()
