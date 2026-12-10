from contextlib import closing, redirect_stdout
import io
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

import app.backup
from app.backup import backup_database, check_integrity, restore_database


class BackupTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.live = self.folder / "live.sqlite3"
        self.backup = self.folder / "backup.sqlite3"
        patcher = mock.patch.dict(os.environ, {"SONARIS_LISTEN_DB": str(self.live)})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        self.execute("INSERT INTO sample (value) VALUES ('before')")

    def execute(self, statement):
        with closing(sqlite3.connect(self.live)) as database, database:
            return database.execute(statement).fetchall()

    def test_backup_verification_and_restore_preserve_contents(self):
        with redirect_stdout(io.StringIO()):
            backup_database(self.backup)
            check_integrity(self.backup)
            self.execute("UPDATE sample SET value = 'after'")
            restore_database(self.backup)
        self.assertEqual(self.execute("SELECT value FROM sample"), [("before",)])
        self.assertTrue(list(self.folder.glob("listen-before-restore-*.sqlite3")))
        self.assertFalse(list(self.folder.glob(".*.tmp")))

    def test_restore_refuses_a_file_that_is_not_a_listen_backup(self):
        for table in ("users", "api_tokens", "listens"):
            self.execute(f"CREATE TABLE {table} (value TEXT)")
        self.backup.write_bytes(b"")
        with self.assertRaisesRegex(SystemExit, "no es una copia"):
            restore_database(self.backup)
        self.assertEqual(self.execute("SELECT value FROM sample"), [("before",)])

    def test_failed_backup_is_not_published(self):
        with mock.patch.object(app.backup, "check_integrity", side_effect=SystemExit("integrity failure")):
            with self.assertRaisesRegex(SystemExit, "integrity failure"):
                backup_database(self.backup)
        self.assertFalse(self.backup.exists())
        self.assertFalse(list(self.folder.glob(".backup.sqlite3.*.tmp")))
