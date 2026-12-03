import sqlite3

from app.backup import backup_database, check_integrity, restore_database


def test_backup_verification_and_restore_preserve_database_contents(tmp_path, monkeypatch):
    live = tmp_path / "live.sqlite3"
    backup = tmp_path / "backup.sqlite3"
    monkeypatch.setenv("SONARIS_LISTEN_DB", str(live))
    with sqlite3.connect(live) as database:
        database.execute("CREATE TABLE sample (value TEXT NOT NULL)")
        database.execute("INSERT INTO sample (value) VALUES ('before')")

    backup_database(backup)
    check_integrity(backup)
    with sqlite3.connect(live) as database:
        database.execute("UPDATE sample SET value = 'after'")

    restore_database(backup)
    with sqlite3.connect(live) as database:
        value = database.execute("SELECT value FROM sample").fetchone()[0]
    assert value == "before"
    assert list(tmp_path.glob("listen-before-restore-*.sqlite3"))
