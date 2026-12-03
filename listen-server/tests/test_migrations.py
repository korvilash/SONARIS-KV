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
