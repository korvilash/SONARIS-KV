from datetime import datetime, timezone
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator, model_validator


class ScrobbleCreate(BaseModel):
    event_id: UUID
    track_id: str = Field(min_length=1, max_length=512)
    title: str = Field(min_length=1, max_length=512)
    artist: str = Field(min_length=1, max_length=512)
    album: str = Field(default="", max_length=512)
    artist_id: str | None = Field(default=None, max_length=512)
    album_id: str | None = Field(default=None, max_length=512)
    version: str | None = Field(default=None, max_length=512)
    duration_seconds: int = Field(gt=0, le=86400)
    listened_seconds: int = Field(ge=0, le=86400)
    started_at: datetime
    scrobbled_at: datetime

    @field_validator("started_at", "scrobbled_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must include a UTC offset")
        return value.astimezone(timezone.utc)

    @field_validator("track_id", "title", "artist", "album", "artist_id", "album_id", "version")
    @classmethod
    def trim_text(cls, value, info: ValidationInfo):
        if value is None:
            return value
        value = value.strip()
        if not value and info.field_name != "album":
            return None
        return value

    @model_validator(mode="after")
    def require_track_identity(self):
        if not self.track_id or not self.title or not self.artist:
            raise ValueError("track_id, title, and artist must not be blank")
        return self

    @model_validator(mode="after")
    def require_scrobble_threshold(self):
        threshold = min(self.duration_seconds / 2, 240)
        if self.listened_seconds < threshold:
            raise ValueError("listened_seconds does not meet the scrobble threshold")
        if self.scrobbled_at < self.started_at:
            raise ValueError("scrobbled_at must not precede started_at")
        return self


class RegistrationCreate(BaseModel):
    invite_code: str = Field(min_length=32, max_length=128)
    navidrome_server: str = Field(min_length=1, max_length=2048)
    navidrome_username: str = Field(min_length=1, max_length=255)
    label: str = Field(default="Sonaris KV", min_length=1, max_length=120)


class ListenRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    event_id: str
    track_id: str
    title: str
    artist: str
    album: str
    artist_id: str | None
    album_id: str | None
    version: str | None
    duration_seconds: int
    listened_seconds: int
    started_at: datetime
    scrobbled_at: datetime


Period = Literal[
    "this_week", "last_week", "this_month", "last_month",
    "this_year", "last_year", "all_time",
]
