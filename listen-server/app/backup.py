import argparse
from contextlib import closing
from datetime import datetime, timezone
import errno
import os
from pathlib import Path
import sqlite3
import sys
from urllib.parse import quote
from uuid import uuid4

from .config import database_path


def default_destination() -> Path:
    # Sin termux-setup-storage no existe el almacenamiento compartido.
    shared = Path.home() / "storage" / "shared"
    if shared.is_dir():
        folder = shared / "SonarisListen" / "backups"
    else:
        folder = database_path().parent / "backups"
        print(
            "Aviso: sin almacenamiento compartido; la copia queda en la zona privada de Termux "
            "y se pierde al desinstalarlo. Ejecuta termux-setup-storage.",
            file=sys.stderr,
        )
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    return folder / f"listen-{timestamp}.sqlite3"


LISTEN_TABLES = {"users", "api_tokens", "listens"}


def _read(path: Path, query: str) -> list:
    uri = "file:" + quote(str(path.resolve())) + "?mode=ro"
    try:
        with closing(sqlite3.connect(uri, uri=True)) as database:
            return database.execute(query).fetchall()
    except sqlite3.DatabaseError as error:
        raise SystemExit(f"No es una base SQLite válida ({path}): {error}") from None


def is_listen_database(path: Path) -> bool:
    return LISTEN_TABLES <= {row[0] for row in _read(path, "SELECT name FROM sqlite_master WHERE type='table'")}


def check_integrity(path: Path):
    rows = _read(path, "PRAGMA integrity_check")
    if rows != [("ok",)]:
        raise SystemExit(f"Integridad SQLite incorrecta: {rows}")


def backup_database(destination: Path):
    source_path = database_path()
    if not source_path.is_file():
        raise SystemExit(f"No existe la base de datos: {source_path}")
    destination = destination.expanduser().resolve()
    if destination == source_path:
        raise SystemExit("El destino no puede ser la base de datos activa.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists():
        raise SystemExit(f"El archivo ya existe y no se sobrescribirá: {destination}")
    temporary = destination.with_name(f".{destination.name}.{uuid4().hex}.tmp")
    source_uri = "file:" + quote(str(source_path)) + "?mode=ro"
    try:
        with closing(sqlite3.connect(source_uri, uri=True)) as source, \
                closing(sqlite3.connect(temporary)) as target:
            target.execute("PRAGMA synchronous=FULL")
            source.backup(target)
        check_integrity(temporary)
        try:
            os.chmod(temporary, 0o600)
        except OSError as error:
            if error.errno not in {errno.EACCES, errno.EPERM, errno.ENOTSUP}:
                raise
            print(
                "Aviso: el almacenamiento de destino no permite aplicar permisos 0600; "
                "protege manualmente esta copia.",
                file=sys.stderr,
            )
        if destination.exists():
            raise SystemExit(f"El archivo ya existe y no se sobrescribirá: {destination}")
        os.replace(temporary, destination)
    finally:
        if temporary.exists():
            temporary.unlink()
    print(f"Backup verificado: {destination}")


def restore_database(source_path: Path):
    live_path = database_path()
    source_path = source_path.expanduser().resolve()
    if source_path == live_path or not source_path.is_file():
        raise SystemExit("Indica un archivo de backup existente y distinto de la DB activa.")
    check_integrity(source_path)
    # Un archivo vacío o de otra aplicación borraría las cuentas y las escuchas.
    if (not live_path.exists() or is_listen_database(live_path)) and not is_listen_database(source_path):
        raise SystemExit(f"El archivo no es una copia de Sonaris Listen; no se ha tocado nada: {source_path}")
    if live_path.exists():
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        previous = live_path.parent / f"listen-before-restore-{stamp}.sqlite3"
        backup_database(previous)
    live_path.parent.mkdir(parents=True, exist_ok=True)
    source_uri = "file:" + quote(str(source_path)) + "?mode=ro"
    with closing(sqlite3.connect(source_uri, uri=True)) as source, \
            closing(sqlite3.connect(live_path)) as target:
        source.backup(target)
    check_integrity(live_path)
    print(f"Backup restaurado y verificado: {live_path}")


def unchanged(folder: Path) -> bool:
    """True si la base no se ha escrito desde la última copia de esa carpeta."""
    live = database_path()
    copies = sorted(folder.glob("listen-*.sqlite3"))
    if not copies:
        return False
    written = [path.stat().st_mtime for path in (live, Path(str(live) + "-wal")) if path.exists()]
    return bool(written) and max(written) < copies[-1].stat().st_mtime


def main():
    parser = argparse.ArgumentParser(prog="python -m app.backup")
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("create", help="Create a consistent SQLite backup")
    create.add_argument("--output", type=Path)
    create.add_argument("--if-changed", action="store_true", help="Omitir si no hay datos nuevos")
    verify = commands.add_parser("verify", help="Check a SQLite backup")
    verify.add_argument("path", type=Path)
    restore = commands.add_parser("restore", help="Restore a backup while the API is stopped")
    restore.add_argument("path", type=Path)
    restore.add_argument("--confirm", action="store_true", required=True)
    args = parser.parse_args()

    if args.command == "create":
        destination = args.output or default_destination()
        if args.if_changed and unchanged(destination.parent):
            return
        backup_database(destination)
    elif args.command == "verify":
        check_integrity(args.path.expanduser().resolve())
        print("integrity_check: ok")
    else:
        restore_database(args.path)


if __name__ == "__main__":
    main()
