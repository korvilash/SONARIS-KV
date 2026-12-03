from contextlib import asynccontextmanager
from datetime import datetime, timezone
from hashlib import sha256
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import cors_origins, database_url
from .db import get_session, make_engine, make_session_factory
from .models import ApiToken, Listen, User
from .schemas import ListenRead, Period, ScrobbleCreate
from . import stats


def create_app(db_url: str | None = None) -> FastAPI:
    engine = make_engine(db_url or database_url())

    @asynccontextmanager
    async def lifespan(_app):
        yield
        engine.dispose()

    app = FastAPI(
        title="Sonaris Listen API",
        version="1.0.0",
        description="API privada de historial musical propio de Sonaris.",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.session_factory = make_session_factory(engine)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins(),
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    bearer = HTTPBearer(auto_error=False)

    def current_user(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
        session: Annotated[Session, Depends(get_session)],
    ) -> User:
        if credentials is None or credentials.scheme.lower() != "bearer":
            raise HTTPException(status_code=401, detail="Bearer token required")
        digest = sha256(credentials.credentials.encode("utf-8")).hexdigest()
        token = session.scalar(
            select(ApiToken).where(ApiToken.token_hash == digest, ApiToken.revoked_at.is_(None))
        )
        if token is None:
            raise HTTPException(status_code=401, detail="Invalid or revoked token")
        return token.user

    @app.get("/healthz")
    def health():
        return {"status": "ok", "service": "sonaris-listen", "api_version": "v1"}

    @app.get("/api/v1/me")
    def me(user: Annotated[User, Depends(current_user)]):
        return {
            "id": user.id,
            "navidrome_server": user.navidrome_server,
            "navidrome_username": user.navidrome_username,
        }

    @app.post("/api/v1/scrobbles")
    def create_scrobble(
        payload: ScrobbleCreate,
        response: Response,
        user: Annotated[User, Depends(current_user)],
        session: Annotated[Session, Depends(get_session)],
    ):
        existing = session.scalar(
            select(Listen.id).where(Listen.user_id == user.id, Listen.event_id == str(payload.event_id))
        )
        if existing:
            response.status_code = 200
            return {"accepted": True, "duplicate": True, "listen_id": existing}
        listen = Listen(
            id=str(uuid4()),
            user_id=user.id,
            event_id=str(payload.event_id),
            track_id=payload.track_id,
            title=payload.title,
            artist=payload.artist,
            album=payload.album,
            artist_id=payload.artist_id,
            album_id=payload.album_id,
            version=payload.version,
            duration_seconds=payload.duration_seconds,
            listened_seconds=payload.listened_seconds,
            started_at=payload.started_at,
            scrobbled_at=payload.scrobbled_at,
        )
        session.add(listen)
        try:
            session.commit()
        except IntegrityError:
            session.rollback()
            existing = session.scalar(
                select(Listen.id).where(Listen.user_id == user.id, Listen.event_id == str(payload.event_id))
            )
            if existing is None:
                raise
            response.status_code = 200
            return {"accepted": True, "duplicate": True, "listen_id": existing}
        response.status_code = 201
        return {"accepted": True, "duplicate": False, "listen_id": listen.id}

    @app.get("/api/v1/me/history", response_model=list[ListenRead])
    def history(
        user: Annotated[User, Depends(current_user)],
        session: Annotated[Session, Depends(get_session)],
        period: Period = "all_time",
        before: datetime | None = None,
        limit: int = Query(default=50, ge=1, le=200),
        cursor: str | None = None,
    ):
        if before is not None and (before.tzinfo is None or before.utcoffset() is None):
            raise HTTPException(status_code=422, detail="before must include a UTC offset")
        if before is not None:
            before = before.astimezone(timezone.utc)
        query = select(Listen).where(Listen.user_id == user.id)
        start, end = stats.period_bounds(period)
        if start is not None:
            query = query.where(Listen.started_at >= start, Listen.started_at < end)
        if before is not None:
            query = query.where(Listen.started_at < before)
        if cursor:
            cursor_row = session.scalar(
                select(Listen).where(Listen.user_id == user.id, Listen.id == cursor)
            )
            if cursor_row is None:
                raise HTTPException(status_code=400, detail="Invalid history cursor")
            query = query.where(
                (Listen.started_at < cursor_row.started_at)
                | ((Listen.started_at == cursor_row.started_at) & (Listen.id < cursor_row.id))
            )
        query = query.order_by(Listen.started_at.desc(), Listen.id.desc()).limit(limit)
        return session.scalars(query).all()

    @app.get("/api/v1/me/stats")
    def summary(
        user: Annotated[User, Depends(current_user)],
        session: Annotated[Session, Depends(get_session)],
        period: Period = "all_time",
    ):
        return stats.summary(session, user.id, period)

    @app.get("/api/v1/me/top/{kind}")
    def top(
        kind: str,
        user: Annotated[User, Depends(current_user)],
        session: Annotated[Session, Depends(get_session)],
        period: Period = "all_time",
        limit: int = Query(default=10, ge=1, le=100),
    ):
        if kind not in {"tracks", "artists", "albums"}:
            raise HTTPException(status_code=404, detail="Unknown ranking")
        return {
            "period": period,
            "kind": kind,
            "items": stats.top_items(session, user.id, kind, period, limit),
        }

    @app.get("/api/v1/me/activity", response_model=list[ListenRead])
    def activity(
        user: Annotated[User, Depends(current_user)],
        session: Annotated[Session, Depends(get_session)],
        limit: int = Query(default=20, ge=1, le=100),
    ):
        return session.scalars(
            select(Listen)
            .where(Listen.user_id == user.id)
            .order_by(Listen.started_at.desc(), Listen.id.desc())
            .limit(limit)
        ).all()

    @app.get("/api/v1/me/wrapped/{year}")
    def wrapped(
        year: int,
        user: Annotated[User, Depends(current_user)],
        session: Annotated[Session, Depends(get_session)],
    ):
        if year < 2000 or year > datetime.now(timezone.utc).year:
            raise HTTPException(status_code=422, detail="Invalid Wrapped year")
        return stats.wrapped(session, user.id, year)

    return app


app = create_app()
