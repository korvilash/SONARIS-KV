import os
from pathlib import Path
import sqlite3
import subprocess
import sys


SERVER_DIR = Path(__file__).resolve().parents[1]


def test_cli_migrations_and_user_provisioning_store_only_token_hashes(tmp_path):
    database_path = tmp_path / "persistent.sqlite3"
    environment = os.environ.copy()
    environment["SONARIS_LISTEN_DB"] = str(database_path)

    subprocess.run(
        [sys.executable, "-m", "app.cli", "migrate"],
        cwd=SERVER_DIR,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    output = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.cli",
            "create-user",
            "--navidrome-server",
            "https://music.example.test",
            "--username",
            "listener",
        ],
        cwd=SERVER_DIR,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    raw_token = output.split("Token (mostrar y guardar ahora; no se puede recuperar): ", 1)[1].strip()

    with sqlite3.connect(database_path) as database:
        token_hash = database.execute("SELECT token_hash FROM api_tokens").fetchone()[0]
        identity = database.execute(
            "SELECT navidrome_server, navidrome_username FROM users"
        ).fetchone()
    assert len(token_hash) == 64
    assert token_hash != raw_token
    assert identity == ("https://music.example.test", "listener")

    invite_output = subprocess.run(
        [sys.executable, "-m", "app.cli", "create-invite", "--expires-in-days", "2"],
        cwd=SERVER_DIR,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    invite_code = invite_output.split(
        "Código de invitación (mostrar y guardar ahora): ", 1
    )[1].splitlines()[0]
    with sqlite3.connect(database_path) as database:
        invite_hash = database.execute(
            "SELECT code_hash FROM registration_invites"
        ).fetchone()[0]
    assert len(invite_hash) == 64
    assert invite_hash != invite_code


def test_migrate_recovers_complete_legacy_schema_without_revision_row(tmp_path):
    database_path = tmp_path / "legacy.sqlite3"
    environment = os.environ.copy()
    environment["SONARIS_LISTEN_DB"] = str(database_path)

    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "0001_initial"],
        cwd=SERVER_DIR,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )
    with sqlite3.connect(database_path) as database:
        database.execute("DELETE FROM alembic_version")
        database.execute(
            "INSERT INTO users (id, navidrome_server, navidrome_username, created_at) "
            "VALUES (?, ?, ?, ?)",
            ("existing-user", "https://music.example.test", "existing", "2025-01-01 00:00:00"),
        )
        database.execute(
            "INSERT INTO listens "
            "(id, user_id, event_id, track_id, title, artist, album, artist_id, album_id, "
            "version, duration_seconds, listened_seconds, started_at, scrobbled_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "existing-listen", "existing-user", "event-1", "track-1", "Track",
                "Artist", "Album", None, None, None, 300, 150,
                "2025-01-01 00:00:00", "2025-01-01 00:02:30",
            ),
        )

    subprocess.run(
        [sys.executable, "-m", "app.cli", "migrate"],
        cwd=SERVER_DIR,
        env=environment,
        check=True,
        capture_output=True,
        text=True,
    )

    with sqlite3.connect(database_path) as database:
        username = database.execute(
            "SELECT navidrome_username FROM users WHERE id='existing-user'"
        ).fetchone()[0]
        listen_count = database.execute(
            "SELECT count(*) FROM listens WHERE id='existing-listen'"
        ).fetchone()[0]
        revision = database.execute("SELECT version_num FROM alembic_version").fetchone()[0]
        tables = {
            row[0] for row in database.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    assert username == "existing"
    assert listen_count == 1
    assert revision == "0002_registration_invites"
    assert "registration_invites" in tables
