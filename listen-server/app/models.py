from datetime import datetime
from uuid import uuid4

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, UTCDateTime


def new_id() -> str:
    return str(uuid4())


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        UniqueConstraint("navidrome_server", "navidrome_username", name="uq_user_navidrome_identity"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    navidrome_server: Mapped[str] = mapped_column(String(2048), nullable=False)
    navidrome_username: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    tokens: Mapped[list["ApiToken"]] = relationship(back_populates="user")
    listens: Mapped[list["Listen"]] = relationship(back_populates="user")


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    user: Mapped[User] = relationship(back_populates="tokens")


class RegistrationInvite(Base):
    __tablename__ = "registration_invites"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime())


class Listen(Base):
    __tablename__ = "listens"
    __table_args__ = (
        UniqueConstraint("user_id", "event_id", name="uq_listen_user_event"),
        Index("ix_listens_user_started", "user_id", "started_at"),
        Index("ix_listens_user_track", "user_id", "track_id"),
        Index("ix_listens_user_artist", "user_id", "artist"),
        Index("ix_listens_user_album", "user_id", "album", "artist"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    event_id: Mapped[str] = mapped_column(String(36), nullable=False)
    track_id: Mapped[str] = mapped_column(String(512), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    artist: Mapped[str] = mapped_column(String(512), nullable=False)
    album: Mapped[str] = mapped_column(String(512), nullable=False)
    artist_id: Mapped[str | None] = mapped_column(String(512))
    album_id: Mapped[str | None] = mapped_column(String(512))
    version: Mapped[str | None] = mapped_column(String(512))
    duration_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    listened_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    started_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    scrobbled_at: Mapped[datetime] = mapped_column(UTCDateTime(), nullable=False)
    user: Mapped[User] = relationship(back_populates="listens")
