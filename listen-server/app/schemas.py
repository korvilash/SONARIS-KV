from datetime import datetime, timedelta, timezone
import re
from uuid import UUID

PERIODS = (
    "this_week", "last_week", "this_month", "last_month",
    "this_year", "last_year", "all_time",
)

# Por encima de 20 minutos (sesiones, mezclas, audiolibros) no es una canción:
# no se guarda ni cuenta en las estadísticas. Las apps usan el mismo límite.
MAX_SONG_SECONDS = 1200

# Una fecha anterior o posterior es un reloj estropeado: crearía ediciones de Wrapped falsas.
EARLIEST_LISTEN = datetime(2000, 1, 1, tzinfo=timezone.utc)
CLOCK_SLACK = timedelta(days=1)


def plausible_listen(moment: datetime) -> bool:
    return EARLIEST_LISTEN <= moment <= datetime.now(timezone.utc) + CLOCK_SLACK


class ValidationError(ValueError):
    pass


def parse_datetime(value, name: str) -> datetime:
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be an ISO 8601 date")
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    # Python < 3.11 solo admite 3 o 6 decimales.
    text = re.sub(r"\.([0-9]+)", lambda match: "." + match.group(1)[:6].ljust(6, "0"), text)
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValidationError(f"{name} must include a UTC offset")
        parsed = parsed.astimezone(timezone.utc)
        # Fuera de este margen las cuentas con fechas se desbordan (reloj estropeado).
        if not 1900 <= parsed.year <= 9998:
            raise ValidationError(f"{name} is out of range")
        return parsed
    except ValidationError:
        raise
    except (ValueError, OverflowError):
        raise ValidationError(f"{name} must be an ISO 8601 date") from None


def format_datetime(value):
    return None if value is None else value.isoformat().replace("+00:00", "Z")


def _text(body, name, minimum=0, maximum=512, default=None) -> str:
    value = body.get(name, default)
    if not isinstance(value, str) or not minimum <= len(value) <= maximum:
        raise ValidationError(f"{name} must be a string of {minimum} to {maximum} characters")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValidationError(f"{name} is not valid Unicode") from None
    return value


def _integer(body, name, minimum, maximum) -> int:
    value = body.get(name)
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValidationError(f"{name} must be an integer between {minimum} and {maximum}")
    return value


def scrobble(body: dict, *, progress=False) -> dict:
    try:
        event_id = str(UUID(_text(body, "event_id", 1, 64)))
    except ValueError:
        raise ValidationError("event_id must be a UUID") from None
    result = {"event_id": event_id}
    for name in ("track_id", "title", "artist"):
        result[name] = _text(body, name, 1).strip()
        if not result[name]:
            raise ValidationError("track_id, title, and artist must not be blank")
    result["album"] = _text(body, "album", default="").strip()
    for name in ("artist_id", "album_id", "version", "main_artist"):
        result[name] = None if body.get(name) is None else (_text(body, name).strip() or None)
    result["duration_seconds"] = _integer(body, "duration_seconds", 1, 86400)
    result["listened_seconds"] = _integer(body, "listened_seconds", 0, 86400)
    result["started_at"] = parse_datetime(body.get("started_at"), "started_at")
    result["scrobbled_at"] = parse_datetime(body.get("scrobbled_at"), "scrobbled_at")
    threshold = 30 if progress else min(result["duration_seconds"] / 2, 240)
    if result["listened_seconds"] < threshold:
        raise ValidationError("listened_seconds does not meet the scrobble threshold")
    if not plausible_listen(result["started_at"]):
        raise ValidationError("started_at is out of range: check the device clock")
    if result["scrobbled_at"] < result["started_at"]:
        raise ValidationError("scrobbled_at must not precede started_at")
    return result


def login(body: dict) -> dict:
    result = {
        "server": _text(body, "navidrome_server", 1, 2048),
        "username": _text(body, "navidrome_username", 1, 255),
        "salt": _text(body, "salt", 6, 64),
        "token": _text(body, "token", 32, 32),
        "label": _text(body, "label", 1, 120, default="Sonaris KV").strip() or "Sonaris KV",
    }
    for name in ("salt", "token"):
        if not re.fullmatch(r"[0-9a-zA-Z]+", result[name]):
            raise ValidationError(f"{name} is not valid")
    return result


def registration(body: dict) -> dict:
    # "invite_code" admite tanto invitaciones como códigos de emparejamiento.
    return {
        "code": _text(body, "invite_code", 8, 128),
        "server": _text(body, "navidrome_server", 1, 2048),
        "username": _text(body, "navidrome_username", 1, 255),
        "label": _text(body, "label", 1, 120, default="Sonaris KV").strip() or "Sonaris KV",
    }
