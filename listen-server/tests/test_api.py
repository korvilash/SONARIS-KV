from datetime import datetime, timezone
from hashlib import sha256

import pytest
from fastapi.testclient import TestClient

from app.db import Base
from app.main import create_app
from app.models import ApiToken, User


@pytest.fixture
def fixture(tmp_path):
    app = create_app(f"sqlite:///{tmp_path / 'test.sqlite3'}")
    engine = app.state.engine
    Base.metadata.create_all(engine)
    factory = app.state.session_factory
    tokens = {"alice": "alice-token", "bob": "bob-token"}
    with factory() as session:
        for username, raw_token in (("alice", tokens["alice"]), ("bob", tokens["bob"])):
            user = User(
                id=username,
                navidrome_server="https://music.example.test",
                navidrome_username=username,
                created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
            )
            session.add(user)
            session.add(ApiToken(
                id=f"{username}-token-id",
                user_id=username,
                label="test",
                token_hash=sha256(raw_token.encode()).hexdigest(),
                created_at=datetime(2025, 1, 1, tzinfo=timezone.utc),
            ))
        session.commit()
    with TestClient(app) as client:
        yield client, tokens


def event(event_id, **changes):
    body = {
        "event_id": event_id,
        "track_id": "navidrome-song-1",
        "title": "Track",
        "artist": "Artist",
        "album": "Album",
        "artist_id": "artist-1",
        "album_id": "album-1",
        "version": "Live",
        "duration_seconds": 300,
        "listened_seconds": 150,
        "started_at": "2025-03-01T10:00:00Z",
        "scrobbled_at": "2025-03-01T10:02:30Z",
    }
    body.update(changes)
    return body


def auth(token):
    return {"Authorization": f"Bearer {token}"}


def test_scrobble_is_idempotent_and_private_to_authenticated_user(fixture):
    client, tokens = fixture
    body = event("9eec1ec1-59f9-4c64-853a-5e1f3a5c8c0d")

    created = client.post("/api/v1/scrobbles", json=body, headers=auth(tokens["alice"]))
    duplicate = client.post("/api/v1/scrobbles", json=body, headers=auth(tokens["alice"]))
    assert created.status_code == 201
    assert duplicate.status_code == 200
    assert duplicate.json()["duplicate"] is True

    alice = client.get("/api/v1/me/history", headers=auth(tokens["alice"]))
    bob = client.get(
        "/api/v1/me/history?user_id=alice",
        headers=auth(tokens["bob"]),
    )
    assert len(alice.json()) == 1
    assert alice.json()[0]["started_at"].endswith("Z")
    assert bob.json() == []
    assert client.get("/api/v1/me/history").status_code == 401


def test_repeated_track_sessions_count_separately_and_rankings_use_real_listens(fixture):
    client, tokens = fixture
    client.post(
        "/api/v1/scrobbles",
        json=event("9eec1ec1-59f9-4c64-853a-5e1f3a5c8c0d"),
        headers=auth(tokens["alice"]),
    )
    second = event(
        "a01d1411-a41e-43c2-9260-5d4cb97caa44",
        started_at="2025-03-02T10:00:00Z",
        scrobbled_at="2025-03-02T10:02:30Z",
    )
    client.post("/api/v1/scrobbles", json=second, headers=auth(tokens["alice"]))

    summary = client.get("/api/v1/me/stats?period=all_time", headers=auth(tokens["alice"])).json()
    top = client.get("/api/v1/me/top/tracks?period=all_time", headers=auth(tokens["alice"])).json()
    artists = client.get("/api/v1/me/top/artists?period=all_time", headers=auth(tokens["alice"])).json()
    albums = client.get("/api/v1/me/top/albums?period=all_time", headers=auth(tokens["alice"])).json()
    wrapped = client.get("/api/v1/me/wrapped/2025", headers=auth(tokens["alice"])).json()
    first_page = client.get(
        "/api/v1/me/history?limit=1",
        headers=auth(tokens["alice"]),
    ).json()
    second_page = client.get(
        "/api/v1/me/history?limit=1&cursor=" + first_page[0]["id"],
        headers=auth(tokens["alice"]),
    ).json()

    assert summary["listen_count"] == 2
    assert summary["listened_seconds"] == 300
    assert top["items"][0]["listen_count"] == 2
    assert artists["items"][0]["listen_count"] == 2
    assert albums["items"][0]["listen_count"] == 2
    assert wrapped["listen_count"] == 2
    assert wrapped["top_artists"][0]["listen_count"] == 2
    assert len(wrapped["monthly"]) == 12
    assert wrapped["monthly"][2] == {"month": 3, "listen_count": 2, "listened_seconds": 300}
    assert len(second_page) == 1
    assert second_page[0]["started_at"] < first_page[0]["started_at"]


def test_scrobble_rejects_short_play_and_invalid_timestamps(fixture):
    client, tokens = fixture
    too_short = event(
        "9eec1ec1-59f9-4c64-853a-5e1f3a5c8c0d",
        listened_seconds=149,
    )
    result = client.post("/api/v1/scrobbles", json=too_short, headers=auth(tokens["alice"]))
    assert result.status_code == 422

    naive_timestamp = event(
        "a01d1411-a41e-43c2-9260-5d4cb97caa44",
        started_at="2025-03-01T10:00:00",
    )
    result = client.post("/api/v1/scrobbles", json=naive_timestamp, headers=auth(tokens["alice"]))
    assert result.status_code == 422
