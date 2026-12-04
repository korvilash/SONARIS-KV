import os
from pathlib import Path

# Orígenes de los clientes oficiales: escritorio (Electron), desarrollo local y
# TV Tizen (que se presenta como "null" o "file://").
DEFAULT_CORS_ORIGINS = (
    "http://127.0.0.1:38765",
    "http://localhost:8000",
    "null",
    "file://",
)


def database_path() -> Path:
    configured = os.environ.get("SONARIS_LISTEN_DB")
    if configured:
        path = Path(configured).expanduser().resolve()
    else:
        path = Path.home() / "sonaris-listen-data" / "listen.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def cors_origins() -> list:
    values = os.environ.get("SONARIS_LISTEN_CORS_ORIGINS")
    if values is None:
        return list(DEFAULT_CORS_ORIGINS)
    return [origin.strip() for origin in values.split(",") if origin.strip()]


def listen_host() -> str:
    return os.environ.get("SONARIS_LISTEN_HOST", "0.0.0.0")


def listen_port() -> int:
    return int(os.environ.get("SONARIS_LISTEN_PORT", "8765"))


def public_url() -> str:
    return os.environ.get("SONARIS_LISTEN_PUBLIC_URL", "").strip().rstrip("/")
