import os
from pathlib import Path


def database_url() -> str:
    configured = os.environ.get("SONARIS_LISTEN_DB")
    if configured:
        path = Path(configured).expanduser().resolve()
    else:
        path = Path.home() / "sonaris-listen-data" / "listen.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return "sqlite:///" + path.as_posix()


def cors_origins() -> list[str]:
    values = os.environ.get("SONARIS_LISTEN_CORS_ORIGINS", "")
    return [origin.strip() for origin in values.split(",") if origin.strip()]
