from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from hashlib import sha256
import ipaddress
import secrets
from threading import Lock
from time import monotonic
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import cors_origins, database_url
from .db import get_session, make_engine, make_session_factory
from .identity import normalize_navidrome_identity
from .models import ApiToken, Listen, RegistrationInvite, User
from .schemas import ListenRead, Period, RegistrationCreate, ScrobbleCreate
from . import stats


def create_app(db_url: str | None = None) -> FastAPI:
    engine = make_engine(db_url or database_url())
    registration_attempts: OrderedDict[str, list[float]] = OrderedDict()
    registration_lock = Lock()

    @asynccontextmanager
    async def lifespan(_app):
        yield
        engine.dispose()

    app = FastAPI(
        title="Sonaris Listen API",
        version="1.0.0",
        description="API de historial musical de Sonaris con datos aislados por usuario.",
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

    def enforce_registration_rate_limit(request):
        peer = request.client.host if request.client is not None else None
        # La cabecera solo es fiable si la añade cloudflared desde este mismo equipo.
        client_ip = request.headers.get("cf-connecting-ip") if peer in {"127.0.0.1", "::1"} else None
        if client_ip:
            try:
                client_ip = str(ipaddress.ip_address(client_ip.strip()))
            except ValueError as error:
                raise HTTPException(status_code=400, detail="Invalid client IP") from error
        else:
            client_ip = peer or "unknown"

        now = monotonic()
        window_seconds = 600
        max_attempts = 10
        with registration_lock:
            recent = [
                attempt for attempt in registration_attempts.get(client_ip, [])
                if now - attempt < window_seconds
            ]
            if len(recent) >= max_attempts:
                registration_attempts[client_ip] = recent
                registration_attempts.move_to_end(client_ip)
                retry_after = max(1, int(window_seconds - (now - recent[0])))
                raise HTTPException(
                    status_code=429,
                    detail="Demasiados intentos de registro. Inténtalo más tarde.",
                    headers={"Retry-After": str(retry_after)},
                )
            recent.append(now)
            registration_attempts[client_ip] = recent
            registration_attempts.move_to_end(client_ip)
            if len(registration_attempts) > 4096:
                registration_attempts.popitem(last=False)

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

    @app.post("/api/v1/register", status_code=201)
    def register(
        payload: RegistrationCreate,
        request: Request,
        response: Response,
        session: Annotated[Session, Depends(get_session)],
    ):
        enforce_registration_rate_limit(request)
        response.headers["Cache-Control"] = "no-store"
        try:
            server, username = normalize_navidrome_identity(
                payload.navidrome_server, payload.navidrome_username
            )
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        now = datetime.now(timezone.utc)
        code_hash = sha256(payload.invite_code.encode("utf-8")).hexdigest()
        valid_invite = session.scalar(
            select(RegistrationInvite.id).where(
                RegistrationInvite.code_hash == code_hash,
                RegistrationInvite.consumed_at.is_(None),
                RegistrationInvite.revoked_at.is_(None),
                RegistrationInvite.expires_at > now,
            )
        )
        if valid_invite is None:
            raise HTTPException(status_code=400, detail="La invitación no es válida o ha caducado.")
        if session.scalar(select(User.id).where(
            User.navidrome_server == server,
            User.navidrome_username == username,
        )):
            raise HTTPException(status_code=409, detail="Esta identidad ya tiene una cuenta Listen.")

        consumed = session.execute(
            update(RegistrationInvite)
            .where(
                RegistrationInvite.code_hash == code_hash,
                RegistrationInvite.consumed_at.is_(None),
                RegistrationInvite.revoked_at.is_(None),
                RegistrationInvite.expires_at > now,
            )
            .values(consumed_at=now)
            .execution_options(synchronize_session=False)
        )
        if consumed.rowcount != 1:
            raise HTTPException(status_code=400, detail="La invitación no es válida o ha caducado.")

        user = User(
            id=str(uuid4()),
            navidrome_server=server,
            navidrome_username=username,
            created_at=now,
        )
        raw_token = secrets.token_urlsafe(48)
        token = ApiToken(
            id=str(uuid4()),
            user_id=user.id,
            label=payload.label.strip() or "Sonaris KV",
            token_hash=sha256(raw_token.encode("utf-8")).hexdigest(),
            created_at=now,
        )
        session.add_all((user, token))
        try:
            session.commit()
        except IntegrityError as error:
            session.rollback()
            raise HTTPException(
                status_code=409,
                detail="No se pudo completar el registro. Comprueba si la identidad ya está registrada.",
            ) from error
        return {
            "user_id": user.id,
            "token": raw_token,
            "navidrome_server": user.navidrome_server,
            "navidrome_username": user.navidrome_username,
        }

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
