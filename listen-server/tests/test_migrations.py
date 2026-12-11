from contextlib import closing
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from app import db

SERVER_DIR = Path(__file__).resolve().parents[1]


class MigrationTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "persistent.sqlite3"

    def cli(self, *arguments):
        return subprocess.run(
            [sys.executable, "-m", "app.cli", *arguments], cwd=SERVER_DIR,
            env=dict(os.environ, SONARIS_LISTEN_DB=str(self.path), SONARIS_LISTEN_PORT="1",
                     PYTHONIOENCODING="utf-8"),
            check=True, capture_output=True, encoding="utf-8",
        ).stdout

    def query(self, statement):
        with closing(sqlite3.connect(self.path)) as database, database:
            return database.execute(statement).fetchall()

    def old_schema(self, revisions):
        with closing(sqlite3.connect(self.path)) as database, database:
            for _revision, statements in db.MIGRATIONS[:revisions]:
                for statement in statements:
                    database.execute(statement)
            database.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL PRIMARY KEY)")

    def test_cli_stores_only_hashes_and_prints_a_pairing_code(self):
        output = self.cli("create-user", "--navidrome-server", "https://music.example.test",
                          "--username", "listener")
        token = output.split("no se puede recuperar): ", 1)[1].strip()
        self.assertNotEqual(self.query("SELECT token_hash FROM api_tokens")[0][0], token)
        code = self.cli("create-invite").split("guardar ahora): ", 1)[1].splitlines()[0]
        self.assertNotEqual(self.query("SELECT code_hash FROM registration_invites")[0][0], code)
        paired = self.cli("pair")
        self.assertRegex(paired, r"Código:  [0-9]{4}-[0-9]{4}")
        self.assertEqual(sorted(self.query("SELECT kind FROM registration_invites")), [("invite",), ("pair",)])

    def test_existing_invites_stay_invites_after_upgrading(self):
        self.old_schema(2)
        self.query("INSERT INTO alembic_version VALUES ('0002_registration_invites')")
        self.query("INSERT INTO registration_invites (id, code_hash, created_at, expires_at) "
                   "VALUES ('old', 'hash', '2025-01-01', '2025-01-02')")
        db.migrate(self.path)
        db.migrate(self.path)
        self.assertEqual(self.query("SELECT kind FROM registration_invites"), [("invite",)])
        self.assertEqual(self.query("SELECT version_num FROM alembic_version"), [("0012_debut_latest_album",)])

    def test_complete_legacy_schema_without_revision_row_keeps_its_data(self):
        self.old_schema(1)
        self.query("INSERT INTO users VALUES ('u', 'https://music.example.test', 'existing', "
                   "'2025-01-01 00:00:00')")
        self.cli("migrate")
        self.assertEqual(self.query("SELECT navidrome_username FROM users"), [("existing",)])
        self.assertEqual(self.query("SELECT version_num FROM alembic_version"), [("0012_debut_latest_album",)])

    def test_unsafe_or_newer_schemas_are_left_untouched(self):
        self.query("CREATE TABLE users (id TEXT)")
        with self.assertRaisesRegex(SystemExit, "sin tabla de versiones"):
            db.migrate(self.path)
        self.query("CREATE TABLE alembic_version (version_num VARCHAR(32))")
        with self.assertRaisesRegex(SystemExit, "incompleto"):
            db.migrate(self.path)
        self.query("INSERT INTO alembic_version VALUES ('9999_future')")
        with self.assertRaisesRegex(SystemExit, "más nueva"):
            db.migrate(self.path)
        self.assertEqual(self.query("SELECT version_num FROM alembic_version"), [("9999_future",)])
