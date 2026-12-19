from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import socket
import sqlite3
import tempfile
from threading import BoundedSemaphore, Thread
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from app import accounts, db, stats
from app.main import Handler, Server

OPENER = build_opener(ProxyHandler({}))
SERVER = "https://music.example.test"


class QuietHandler(Handler):
    def log_message(self, *_args):
        pass


def event(event_id="9eec1ec1-59f9-4c64-853a-5e1f3a5c8c0d", **changes):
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
        "started_at": "2025-03-01T10:00:00.250Z",
        "scrobbled_at": "2025-03-01T10:02:30Z",
    }
    body.update(changes)
    return body


def at(*parts):
    """Fija la fecha que ven las ediciones del Wrapped."""
    return mock.patch("app.editions.now", return_value=datetime(*parts, tzinfo=timezone.utc))


class ApiTest(unittest.TestCase):
    def setUp(self):
        clock = at(2026, 6, 15)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "test.sqlite3"
        self.server = Server(("127.0.0.1", 0), self.path, origins=["null"])
        self.server.RequestHandlerClass = QuietHandler
        thread = Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.tokens = {}
        with db.connect(self.path) as connection:
            for name in ("alice", "bob"):
                user_id = accounts.create_user(connection, SERVER, name)
                self.tokens[name] = accounts.issue_token(connection, user_id, "test")[1]

    def call(self, path, body=None, user=None, token=None, headers=None, method=None):
        headers = dict(headers or {})
        token = token or self.tokens.get(user)
        if token:
            headers["Authorization"] = "Bearer " + token
        data = None
        if body is not None:
            headers.setdefault("Content-Type", "application/json")
            data = json.dumps(body).encode()
        request = Request(f"http://127.0.0.1:{self.server.server_port}{path}", data, headers, method=method)
        try:
            response = OPENER.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            raw = response.read()
            return response.getcode(), json.loads(raw) if raw else None, response.headers

    def test_waves_are_stable_across_profiles_but_scoped_to_library(self):
        from app.waves import library
        path = "/api/v1/waves"
        for index, kind in enumerate("sapr"):
            link = f"sonaris://v1/{library(SERVER)}/{kind}/a-b123"
            status, data, _ = self.call(path, {"link": link}, "alice")
            self.assertEqual(status, 200)
            self.assertRegex(data["code"], f"^1{index}[a-f0-9]{{14}}$")
            self.assertEqual(self.call(path, {"link": link}, "bob")[1], data)
            self.assertEqual(self.call(path, data, "bob")[1], {"link": link})
        with db.connect(self.path) as connection:
            other = accounts.create_user(connection, "https://other.invalid", "eve")
            self.tokens["eve"] = accounts.issue_token(connection, other, "test")[1]
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM waves").fetchone()[0], 4)
        self.assertEqual(self.call(path, data, "eve")[0], 404)
        self.assertEqual(self.call(path, {"link": link}, "eve")[0], 422)
        self.assertEqual(self.call(path, data)[0], 401)
        self.assertEqual(self.call(path, user="alice")[0], 405)
        for invalid in [{"code": ""}, {"link": link + "?u=oops"}, {"link": link, "user_id": 1},
                        {"link": "https://other.invalid"}, {"code": 1}, {"link": link, **data}]:
            self.assertEqual(self.call(path, invalid, "alice")[0], 422)

    def test_waves_retry_code_collision(self):
        from app.waves import library
        path = "/api/v1/waves"
        prefix = f"sonaris://v1/{library(SERVER)}/s/"
        with mock.patch("app.waves.secrets.token_hex", side_effect=["a"*14, "a"*14, "b"*14]):
            first = self.call(path, {"link": prefix + "1"}, "alice")[1]
            second = self.call(path, {"link": prefix + "2"}, "alice")[1]
        self.assertNotEqual(first, second)
        self.assertEqual(self.call(path, first, "bob")[1]["link"], prefix + "1")

    def code(self, kind="pair", lifetime=timedelta(minutes=5)):
        with db.connect(self.path) as connection:
            return accounts.create_code(connection, kind, lifetime)[1]

    def register(self, code, username="new-listener", server=SERVER, **kwargs):
        return self.call("/api/v1/register", {
            "invite_code": code, "navidrome_server": server,
            "navidrome_username": username, "label": "browser",
        }, **kwargs)

    def test_scrobble_is_idempotent_and_private_to_authenticated_user(self):
        self.assertEqual(self.call("/api/v1/scrobbles", event(), "alice")[0], 201)
        status, duplicate, _ = self.call("/api/v1/scrobbles", event(), "alice")
        self.assertEqual((status, duplicate["duplicate"]), (200, True))
        history = self.call("/api/v1/me/history", user="alice")[1]
        self.assertEqual(len(history), 1)
        self.assertEqual(history[0]["started_at"], "2025-03-01T10:00:00.250000Z")
        self.assertEqual(self.call("/api/v1/me/history?user_id=alice", user="bob")[1], [])
        self.assertEqual(self.call("/api/v1/me/history")[0], 401)
        self.assertEqual(self.call("/api/v1/me", token="unknown")[0], 401)

    def test_revoked_token_stops_working(self):
        with db.connect(self.path) as connection:
            connection.execute("UPDATE api_tokens SET revoked_at = ?", (db.to_db(db.now()),))
        self.assertEqual(self.call("/api/v1/me", user="alice")[0], 401)

    def test_scrobble_rejects_invalid_events(self):
        for changes in (
            {"listened_seconds": 149},
            {"started_at": "2025-03-01T10:00:00"},
            {"title": "   "},
            {"event_id": "not-a-uuid"},
            {"duration_seconds": "300"},
            {"scrobbled_at": "2024-01-01T00:00:00Z"},
        ):
            with self.subTest(changes=changes):
                self.assertEqual(self.call("/api/v1/scrobbles", event(**changes), "alice")[0], 422)
        self.assertEqual(self.call("/api/v1/scrobbles", ["list"], "alice")[0], 422)
        self.assertEqual(self.call("/api/v1/scrobbles", {"title": "x" * 70000}, "alice")[0], 413)

    def test_tracks_over_twenty_minutes_are_not_stored_or_counted(self):
        long = event("00000000-0000-4000-8000-000000000001", title="Mix",
                     duration_seconds=1201, listened_seconds=240)
        status, content = self.call("/api/v1/scrobbles", long, user="alice")[:2]
        self.assertEqual((status, content["ignored"]), (200, True))
        self.assertEqual(self.forward(additional_info={"duration_ms": 1201000})[0], 200)
        self.assertEqual(self.call("/api/v1/me/history", user="alice")[1], [])
        limit = event("00000000-0000-4000-8000-000000000002",
                      duration_seconds=1200, listened_seconds=240)
        self.assertEqual(self.call("/api/v1/scrobbles", limit, user="alice")[0], 201)
        # Una guardada por un servidor anterior sigue en la base, pero no cuenta.
        with db.connect(self.path) as connection:
            connection.execute("UPDATE listens SET duration_seconds = 3600")
        self.assertEqual(self.call("/api/v1/me/history", user="alice")[1], [])
        self.assertEqual(self.call("/api/v1/me/stats", user="alice")[1]["listen_count"], 0)

    def test_wrapped_playlist_pages_keep_the_visible_ranking_and_account(self):
        path = "/api/v1/me/wrapped/2025"
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.call("/api/v1/scrobbles", event(track_id="bob-only"), "bob")
        self.assertEqual(self.call(path + "?playlist_offset=100", user="alice")[0], 403)
        self.assertEqual(self.call("/api/v1/wrapped", {"year": 2025, "unlocked": True}, "alice")[0], 200)
        for size in (0, 1, 19, 20, 21, 69, 70, 71, 501):
            with db.connect(self.path) as connection:
                uid = connection.execute("SELECT id FROM users WHERE navidrome_username='alice'").fetchone()[0]
                connection.execute("DELETE FROM listens WHERE user_id=?", (uid,))
                rows = [(f"{i}-{j}", uid, f"s{i}", f"Song {i:04d}", 150 + i % 5)
                        for i in reversed(range(size)) for j in range(1 + i % 3)]
                connection.executemany(
                    "INSERT INTO listens(id,user_id,event_id,track_id,title,artist,album,duration_seconds,"
                    "listened_seconds,started_at,scrobbled_at) VALUES(?,?,'event-'||?, ?,?,'Artist','Album',"
                    "300,?,'2025-03-01 10:00:00.000000','2025-03-01 10:03:00.000000')",
                    [(key, user, key, track, title, seconds) for key, user, track, title, seconds in rows])
            expected = [f"s{i}" for i in sorted(range(size), key=lambda i: (-(i % 3), -(i % 5), i))]
            status, body, _ = self.call(path, user="alice")
            self.assertEqual(status, 200, body)
            self.assertEqual([x["track_id"] for x in body["top_tracks"]], expected[:20])
            result = []
            while True:
                self.assertLessEqual(len(body["playlist_tracks"]), 100)
                result.extend(x["track_id"] for x in body["playlist_tracks"])
                if not body["playlist_more"]:
                    break
                self.assertLess(len(result), size)
                body = self.call(path + "?playlist_offset=" + str(len(result)), user="alice")[1]
            self.assertEqual(result, expected)
        bob = self.call(path, user="bob")[1]
        self.assertEqual([x["track_id"] for x in bob["playlist_tracks"]], ["bob-only"])
        self.assertEqual(self.call(path + "?playlist_offset=-1", user="alice")[0], 422)

    def test_playlist_uses_the_edition_boundaries_even_on_later_pages(self):
        for i, day in enumerate(("2024-12-01", "2024-12-02", "2025-02-01", "2025-02-02")):
            self.call("/api/v1/scrobbles", event(
                f"00000000-0000-4000-8000-{i:012d}", track_id=str(i), title=f"Track {i}",
                started_at=day + "T00:00:00Z", scrobbled_at=day + "T00:02:30Z"), "alice")
        with db.connect(self.path) as connection:
            connection.execute(
                "INSERT INTO wrapped_editions(year, starts_at, ends_at, unlocked) "
                "VALUES(2025, '2024-12-02 00:00:00.000000', '2025-02-02 00:00:00.000000', 1)")
        path = "/api/v1/me/wrapped/2025"
        for suffix, expected in (("", ["1", "2"]), ("?playlist_offset=1", ["2"])):
            result = self.call(path + suffix, user="alice")[1]
            self.assertEqual([x["track_id"] for x in result["playlist_tracks"]], expected)

    def test_wrapped_ties_match_the_original_top_twenty(self):
        for i in range(30):
            self.call("/api/v1/scrobbles", event(
                f"00000000-0000-4000-8000-{i:012d}", track_id=str(i),
                artist=["Árbol", "Zorro", "música"][i % 3], album=f"Album {i:02d}"), "alice")
        with db.connect(self.path) as connection:
            uid = connection.execute("SELECT id FROM users WHERE navidrome_username='alice'").fetchone()[0]
            stats.identify(connection, uid)
            old = connection.execute(
                "SELECT track_id, count(*), sum(listened_seconds), max(started_at) FROM listens "
                "WHERE user_id=? GROUP BY " + ", ".join(stats.TRACK_KEY) +
                " ORDER BY count(*) DESC, sum(listened_seconds) DESC, fold_of(title) LIMIT 20", (uid,))
            expected = [row[0] for row in old]
            self.assertEqual(len(expected), 20)
            data = stats.wrapped(connection, uid, 2025)
            self.assertEqual([x["track_id"] for x in data["top_tracks"]], expected)
            self.assertEqual(data["top_tracks"], data["playlist_tracks"][:20])
            start = datetime(2025, 1, 1, tzinfo=timezone.utc)
            page = stats.playlist_page(connection, uid, start, None, 19)
            self.assertEqual(page["playlist_tracks"], data["playlist_tracks"][19:])

    def test_rankings_wrapped_and_pagination_use_real_listens(self):
        self.call("/api/v1/scrobbles", event(), "alice")
        self.call("/api/v1/scrobbles", event(
            "a01d1411-a41e-43c2-9260-5d4cb97caa44",
            started_at="2025-03-02T10:00:00Z", scrobbled_at="2025-03-02T10:02:30Z",
        ), "alice")

        def get(path):
            status, body, _ = self.call("/api/v1/me/" + path, user="alice")
            self.assertEqual(status, 200, body)
            return body

        summary = get("stats?period=all_time")
        self.assertEqual((summary["listen_count"], summary["listened_seconds"], summary["unique_tracks"]), (2, 300, 1))
        self.assertEqual(get("top/tracks")["items"][0]["listen_count"], 2)
        self.assertEqual(get("top/artists")["items"][0]["name"], "Artist")
        self.assertEqual(get("top/albums")["items"][0], {
            "album": "Album", "name": "Album", "artist": "Artist",
            "listen_count": 2, "listened_seconds": 300,
        })
        self.assertEqual(self.call("/api/v1/me/wrapped/2025", user="alice")[0], 403)
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.assertEqual(self.call("/api/v1/wrapped", {"year": 2025, "unlocked": True}, "alice")[0], 200)
        wrapped = get("wrapped/2025")
        self.assertEqual(wrapped["listen_count"], 2)
        self.assertEqual(wrapped["first_listen"]["title"], "Track")
        self.assertEqual(wrapped["unique"], {"tracks": 1, "artists": 1, "albums": 1})
        self.assertEqual((wrapped["days_with_music"], wrapped["longest_streak"]), (2, 2))
        self.assertEqual((wrapped["hours"][10], len(wrapped["hours"])), (2, 24))
        self.assertEqual(wrapped["monthly_artists"], [{"month": 3, "name": "Artist", "listen_count": 2}])
        self.assertIsNone(wrapped["new_artists"])
        self.assertTrue(wrapped["first_listen"]["started_at"].startswith("2025-03-01T10:00:00"))
        self.assertEqual(wrapped["monthly"][2], {"month": 3, "listen_count": 2, "listened_seconds": 300})
        self.assertEqual(len(wrapped["monthly"]), 12)
        first = get("history?limit=1")
        second = get("history?limit=1&cursor=" + first[0]["id"])
        self.assertLess(second[0]["started_at"], first[0]["started_at"])
        self.assertEqual(len(get("history?before=2025-03-02T00:00:00Z")), 1)
        self.assertEqual(len(get("activity?limit=5")), 2)
        for path, status in (
            ("history?limit=0", 422), ("stats?period=never", 422), ("wrapped/1999", 422),
            ("top/genres", 404), ("history?cursor=none", 400),
        ):
            with self.subTest(path=path):
                self.assertEqual(self.call("/api/v1/me/" + path, user="alice")[0], status)

    def test_an_administrator_decides_what_each_wrapped_counts(self):
        def change(**payload):
            return self.call("/api/v1/wrapped", payload, "alice")

        self.call("/api/v1/wrapped", user="alice")
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        year = change(unlocked=True)[1]["editions"][-1]["year"]
        self.assertEqual(self.call("/api/v1/wrapped", {"action": "create", "year": year + 1}, "bob")[0], 403)
        self.assertEqual(change(action="create", year=year + 2)[0], 409)
        self.assertIsNotNone(change(action="close", year=year)[1]["editions"][-1]["to"])
        self.assertFalse(change(action="reopen", year=year)[1]["editions"][-1]["closed"])
        previous, following = change(action="create", year=year + 1)[1]["editions"][-2:]
        self.assertEqual((following["year"], following["unlocked"], following["to"]), (year + 1, False, "2027-11-29T00:00:00Z"))
        self.assertEqual(previous["to"], following["from"])
        self.assertEqual(self.call(f"/api/v1/me/wrapped/{year + 1}", user="alice")[0], 403)
        self.assertEqual(self.call(f"/api/v1/me/wrapped/{year}", user="alice")[0], 200)
        change(year=year + 1, unlocked=True)
        status, data = self.call(f"/api/v1/me/wrapped/{year + 1}", user="alice")[:2]
        self.assertEqual((status, data["from"], data["to"]), (200, following["from"], following["to"]))
        remaining = change(action="delete", year=year + 1)[1]["editions"]
        self.assertEqual((remaining[-1]["year"], remaining[-1]["to"]), (year, "2026-11-29T00:00:00Z"))

    def test_counting_stops_on_november_29_and_the_next_year_starts_by_itself(self):
        def editions_now():
            return self.call("/api/v1/wrapped", user="alice")[1]["editions"]

        def change(**payload):
            return self.call("/api/v1/wrapped", payload, "alice")

        first = editions_now()[-1]
        self.assertEqual((first["year"], first["to"], first["closed"]), (2026, "2026-11-29T00:00:00Z", False))
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.clock.return_value = datetime(2026, 12, 5, tzinfo=timezone.utc)
        old, new = editions_now()
        self.assertEqual((old["closed"], new["year"], new["from"]), (True, 2027, old["to"]))
        self.assertEqual((new["unlocked"], new["announced"]), (False, False))
        self.assertTrue(change(action="teaser", year=2027, at="now")[1]["editions"][-1]["announced"])
        self.assertEqual(change(action="teaser", year=2027, at="mañana")[0], 422)
        # Deshacer el nuevo deja el anterior abierto sin que se vuelva a crear solo.
        remaining = change(action="delete", year=2027)[1]["editions"]
        self.assertEqual([(item["year"], item["to"]) for item in remaining], [(2026, None)])

    def test_the_previous_wrapped_can_be_the_default_again(self):
        def change(**payload):
            return self.call("/api/v1/wrapped", payload, "alice")

        self.call("/api/v1/wrapped", user="alice")
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.assertEqual(change(action="hide", year=2026)[0], 409)
        self.clock.return_value = datetime(2027, 6, 1, tzinfo=timezone.utc)
        # Ya en 2027 su espera sale sola; ocultarla deja de nuevo 2026.
        self.assertTrue(self.call("/api/v1/wrapped", user="alice")[1]["editions"][-1]["announced"])
        hidden = change(action="hide", year=2027)[1]["editions"][-1]
        self.assertEqual((hidden["announced"], hidden["teaser"][:4]), (False, "9999"))
        self.assertTrue(change(action="teaser", year=2027, at="now")[1]["editions"][-1]["announced"])

    def test_nothing_is_lost_between_closing_and_creating_the_next_year(self):
        def change(**payload):
            return self.call("/api/v1/wrapped", payload, "alice")

        self.call("/api/v1/wrapped", user="alice")
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.clock.return_value = datetime(2026, 6, 1, tzinfo=timezone.utc)
        change(action="close", year=2026)
        self.clock.return_value = datetime(2026, 6, 20, tzinfo=timezone.utc)
        closed, created = change(action="create", year=2027)[1]["editions"][-2:]
        self.assertEqual((closed["to"], created["from"]), ("2026-06-01T00:00:00Z",) * 2)

    def test_a_wrapped_for_every_year_up_to_9998(self):
        def change(**payload):
            return self.call("/api/v1/wrapped", payload, "alice")

        self.call("/api/v1/wrapped", user="alice")
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.clock.return_value = datetime(3000, 6, 1, tzinfo=timezone.utc)
        editions = self.call("/api/v1/wrapped", user="alice")[1]["editions"]
        self.assertEqual([item["year"] for item in editions], list(range(2026, 3001)))
        self.assertEqual(editions[-1]["from"], "2999-11-29T00:00:00Z")
        change(year=3000, unlocked=True)
        status, data = self.call("/api/v1/me/wrapped/3000", user="alice")[:2]
        self.assertEqual((status, data["year"]), (200, 3000))
        self.assertEqual(change(action="create", year=3001)[0], 200)
        self.clock.return_value = datetime(9997, 6, 1, tzinfo=timezone.utc)
        self.assertEqual(change(action="create", year=9998)[0], 200)
        self.clock.return_value = datetime(9998, 12, 1, tzinfo=timezone.utc)
        editions = change(year=9998, unlocked=True)[1]["editions"]
        self.assertEqual([item["year"] for item in editions], list(range(2026, 9999)))
        self.assertEqual(self.call("/api/v1/me/wrapped/9998", user="alice")[0], 200)
        self.assertEqual(change(action="create", year=9999)[0], 409)
        self.assertEqual(change(action="finish", year=9998)[0], 409)

    def test_only_an_administrator_unlocks_wrapped_for_everyone(self):
        def state(user):
            body = self.call("/api/v1/wrapped", user=user)[1]
            return {name: body[name] for name in ("unlocked", "admin")}

        self.assertEqual(state("bob"), {"unlocked": False, "admin": False})
        self.assertEqual(self.call("/api/v1/wrapped", {"unlocked": True}, "bob")[0], 403)
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.assertEqual(self.call("/api/v1/wrapped", {"unlocked": "yes"}, "alice")[0], 422)
        self.assertEqual(self.call("/api/v1/wrapped", {"unlocked": True}, "alice")[0], 200)
        self.assertEqual(state("bob"), {"unlocked": True, "admin": False})
        self.assertEqual(self.call("/api/v1/me/wrapped/2026", user="bob")[0], 200)
        self.call("/api/v1/wrapped", {"unlocked": False}, "alice")
        self.assertEqual(self.call("/api/v1/me/wrapped/2026", user="bob")[0], 403)

    def test_invite_creates_an_isolated_account_only_once(self):
        code = self.code("invite")
        status, body, headers = self.register(code)
        self.assertEqual((status, body["kind"]), (201, "invite"))
        self.assertEqual(headers["Cache-Control"], "no-store")
        account = self.call("/api/v1/me", token=body["token"])[1]
        self.assertEqual(account["id"], body["user_id"])
        self.assertEqual(self.call("/api/v1/me/history", token=body["token"])[1], [])
        self.assertEqual(self.register(code, "another")[0], 400)
        with db.connect(self.path) as connection:
            stored = [row[0] for row in connection.execute("SELECT token_hash FROM api_tokens")]
        self.assertNotIn(body["token"], stored)
        self.assertIn(accounts.digest(body["token"]), stored)

    def test_invite_cannot_take_over_an_existing_identity_and_is_not_consumed(self):
        code = self.code("invite")
        self.assertEqual(self.register(code, "alice")[0], 409)
        # Cambiar mayúsculas del host no debe saltarse la comprobación.
        self.assertEqual(self.register(code, "alice", "https://MUSIC.example.test:443/")[0], 409)
        self.assertEqual(self.register(code)[0], 201)

    def test_pairing_code_adds_a_device_to_the_existing_account(self):
        code = self.code()
        self.assertRegex(code, r"^[0-9]{8}$")
        status, body, _ = self.register(f" {code[:4]}-{code[4:]} ", "alice", "https://Music.example.test/")
        self.assertEqual((status, body["kind"]), (201, "pair"))
        self.assertEqual(body["navidrome_server"], SERVER)
        self.assertEqual(
            self.call("/api/v1/me", token=body["token"])[1]["id"],
            self.call("/api/v1/me", user="alice")[1]["id"],
        )
        self.assertEqual(self.register(code, "alice")[0], 400)

    def test_only_the_latest_pairing_code_works_and_expired_codes_fail(self):
        first, second = self.code(), self.code()
        self.assertEqual(self.register(first)[0], 400)
        self.assertEqual(self.register(second)[0], 201)
        expired = self.code("invite", timedelta(seconds=-1))
        self.assertEqual(self.register(expired, "late")[0], 400)

    def test_registration_limits_attempts_and_ignores_headers_without_a_local_proxy(self):
        # Desde 127.0.0.1 (cloudflared) cada IP declarada tiene su propio límite.
        for _ in range(10):
            self.assertEqual(self.register("wrong-code")[0], 400)
        status, _body, headers = self.register("wrong-code")
        self.assertEqual(status, 429)
        self.assertGreater(int(headers["Retry-After"]), 0)
        self.assertEqual(self.register("wrong-code", headers={"cf-connecting-ip": "203.0.113.1"})[0], 400)
        remote = self.server.api
        for _ in range(10):
            with self.assertRaisesRegex(Exception, "no es válido"):
                remote.register(*self.raw_attempt("203.0.113.9"))
        with self.assertRaisesRegex(Exception, "Demasiados"):
            remote.register(*self.raw_attempt("203.0.113.200"))

    @staticmethod
    def raw_attempt(spoofed):
        body = json.dumps({
            "invite_code": "wrong-code", "navidrome_server": SERVER, "navidrome_username": "x",
        }).encode()
        return {"content-type": "application/json", "cf-connecting-ip": spoofed}, body, "198.51.100.7"

    def test_total_failures_are_capped_across_clients(self):
        for index in range(100):
            headers = {"cf-connecting-ip": f"203.0.113.{index}"}
            self.assertEqual(self.register("wrong-code", headers=headers)[0], 400)
        self.assertEqual(self.register(self.code(), headers={"cf-connecting-ip": "198.51.100.1"})[0], 429)

    def test_cors_only_allows_configured_origins(self):
        status, _body, headers = self.call("/api/v1/me", method="OPTIONS", headers={"Origin": "null"})
        self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (204, "null"))
        self.assertIn("Authorization", headers["Access-Control-Allow-Headers"])
        status, _body, headers = self.call("/api/v1/me", method="OPTIONS", headers={"Origin": "https://evil.test"})
        self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (400, None))
        status, _body, headers = self.call("/api/v1/me", user="alice", headers={"Origin": "null"})
        self.assertEqual((status, headers["Access-Control-Allow-Origin"]), (200, "null"))

    def test_alternative_navidrome_url_shares_the_account_without_losing_listens(self):
        other = "http://192.168.1.5:4533"
        alice = self.call("/api/v1/me", user="alice")[1]["id"]
        empty = self.register(self.code(), "alice", other)[1]
        self.assertNotEqual(empty["user_id"], alice)
        with db.connect(self.path) as connection:
            accounts.add_alias(connection, alice, other)
            accounts.add_alias(connection, alice, other)
        # El dispositivo ya emparejado con la otra URL pasa a la cuenta original.
        account = self.call("/api/v1/me", token=empty["token"])[1]
        self.assertEqual((account["id"], account["navidrome_aliases"]), (alice, [other]))
        self.assertEqual(self.register(self.code(), "alice", other)[1]["user_id"], alice)
        self.assertEqual(self.register(self.code("invite"), "alice", other)[0], 409)

        second = self.register(self.code(), "alice", "https://third.example.test")[1]
        self.call("/api/v1/scrobbles", event(), token=second["token"])
        with self.assertRaisesRegex(accounts.AccountError, "con escuchas"):
            with db.connect(self.path) as connection:
                accounts.add_alias(connection, alice, "https://third.example.test")
        self.assertEqual(len(self.call("/api/v1/me/history", token=second["token"])[1]), 1)

    def forward(self, started=1740823200, user="alice", **changes):
        metadata = {"track_name": "Track", "artist_name": "Artist", "release_name": "Album",
                    "additional_info": {"duration_ms": 300000}}
        metadata.update(changes)
        return self.call(
            "/1/submit-listens",
            {"listen_type": "single", "payload": [{"listened_at": started, "track_metadata": metadata}]},
            headers={"Authorization": "Token " + self.tokens[user]},
        )

    def stored(self, user="alice"):
        return self.call("/api/v1/me/history", user=user)[1]

    def test_navidrome_forwards_listens_from_other_apps(self):
        valid = self.call("/1/validate-token", headers={"Authorization": "Token " + self.tokens["alice"]})
        self.assertEqual((valid[1]["valid"], valid[1]["user_name"]), (True, "alice"))
        self.assertEqual(self.call("/1/validate-token", user="alice")[1]["code"], 401)
        self.assertEqual(self.forward()[:2], (200, {"status": "ok"}))
        self.forward()
        listens = self.stored()
        self.assertEqual(len(listens), 1)
        self.assertEqual((listens[0]["listened_seconds"], listens[0]["duration_seconds"]), (150, 300))
        self.assertTrue(listens[0]["track_id"].startswith("externo:"))
        self.assertEqual(self.stored("bob"), [])
        self.assertEqual(self.forward(track_name="")[1]["code"], 400)

    def test_the_same_play_counts_once_in_either_order(self):
        # event() empieza el 2025-03-01 10:00:00.250 UTC.
        self.forward(1740823200)
        self.assertTrue(self.call("/api/v1/scrobbles", event(), "alice")[1]["duplicate"])
        self.assertTrue(self.call("/api/v1/scrobbles", event(), "alice")[1]["duplicate"])
        self.forward(1740823200)
        listens = self.stored()
        self.assertEqual([item["track_id"] for item in listens], ["navidrome-song-1"])
        self.assertEqual(listens[0]["version"], "Live")

    def test_forwarded_listens_share_the_real_track_id(self):
        self.forward(1740000000)
        self.call("/api/v1/scrobbles", event(), "alice")
        self.forward(1741000000)
        self.assertEqual({item["track_id"] for item in self.stored()}, {"navidrome-song-1"})
        self.assertEqual(len(self.stored()), 3)

    def login(self, username="alice", server=SERVER):
        return self.call("/api/v1/login", {
            "navidrome_server": server, "navidrome_username": username,
            "salt": "abcdef123456", "token": "0" * 32, "label": "browser",
        })

    def test_login_with_navidrome_only_trusts_the_owner_server(self):
        with mock.patch("app.navidrome_login.verify", return_value=True) as verify:
            # Sin administrador ni variable no hay en quién confiar.
            self.assertEqual(self.login()[0], 403)
            with db.connect(self.path) as connection:
                connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
            self.assertEqual(self.login(server="https://fake.example.test")[0], 403)
            verify.assert_not_called()
            status, body, _ = self.login()
            self.assertEqual((status, body["kind"]), (201, "navidrome"))
            self.assertEqual(verify.call_args[0][0], SERVER)
            me = self.call("/api/v1/me", token=body["token"])[1]
            self.assertEqual(me["navidrome_username"], "alice")
            created = self.login("carol")[1]
            self.assertEqual(self.call("/api/v1/me/history", token=created["token"])[1], [])
        with mock.patch("app.navidrome_login.verify", return_value=False):
            self.assertEqual(self.login()[0], 401)
        with mock.patch("app.navidrome_login.verify", side_effect=OSError):
            self.assertEqual(self.login()[0], 502)

    def test_collaborations_count_for_the_main_artist(self):
        credit = "Justice feat. Tame Impala, SZA & King Gizzard"
        self.forward(1740000000, artist_name=credit)
        self.call("/api/v1/scrobbles", event(artist="Justice", title="Solo"), "alice")
        # Sin marcas en el texto manda la lista de Navidrome, también para lo ya guardado.
        self.forward(1741000000, artist_name="Duo A, Duo B", album="Other")
        self.forward(1742000000, artist_name="Duo A, Duo B", album="Other", additional_info={
            "duration_ms": 300000, "artist_names": ["Duo A", "Duo B"]})
        self.forward(1743000000, artist_name="Tyler, The Creator")
        top = self.call("/api/v1/me/top/artists", user="alice")[1]["items"]
        self.assertEqual({item["name"]: item["listen_count"] for item in top},
                         {"Justice": 2, "Duo A": 2, "Tyler, The Creator": 1})
        self.assertIn(credit, [item["artist"] for item in self.stored()])

    def test_main_artist_handles_messy_tags(self):
        plays = (
            ("Travis Scott", None), ("Travis Scott, SoFaygo", None), ("Travis Scott & Quavo", None),
            ("Simon & Garfunkel", None), ("Earth, Wind & Fire", None),
            ("J Balvin", None), ("J Balvin", None), ("J.Balvin", None),
            ("Arcángel", None), ("Arcángel", None), ("Arcangel", None),
            ("D4vd", ["Stephanafro", "Echo"]), ("Calvin Harris w/ Alesso", None),
        )
        for number, (artist, names) in enumerate(plays):
            info = {"duration_ms": 300000}
            if names:
                info["artist_names"] = names
            self.forward(1740000000 + number * 1000, artist_name=artist, additional_info=info)
        top = self.call("/api/v1/me/top/artists?limit=20", user="alice")[1]["items"]
        self.assertEqual({item["name"]: item["listen_count"] for item in top}, {
            "Travis Scott": 3, "J Balvin": 3, "Arcángel": 3, "Simon & Garfunkel": 1,
            "Earth, Wind & Fire": 1, "D4vd": 1, "Calvin Harris": 1,
        })

    def test_a_replaced_file_keeps_counting_as_the_same_song(self):
        for number, track in enumerate(("opus-id", "flac-id")):
            self.call("/api/v1/scrobbles", event(
                f"a01d1411-a41e-43c2-9260-5d4cb97caa4{number}", track_id=track,
                started_at=f"2025-03-0{number + 1}T10:00:00Z", scrobbled_at=f"2025-03-0{number + 1}T10:03:00Z",
            ), "alice")
        top = self.call("/api/v1/me/top/tracks", user="alice")[1]["items"]
        self.assertEqual([(item["track_id"], item["listen_count"]) for item in top], [("flac-id", 2)])
        self.assertEqual(self.call("/api/v1/me/stats", user="alice")[1]["unique_tracks"], 1)

    def test_albums_follow_the_navidrome_album_artist(self):
        path = self.path.parent / "navidrome.db"
        credits = (
            ("1", "Uno", "Drake", "Her Loss", "a", "Drake & 21 Savage"),
            ("2", "Dos", "21 Savage", "Her Loss", "a", "Drake & 21 Savage"),
            ("3", "Tres", "Uno Más", "GTA", "b", "Various Artists"),
            ("4", "Cuatro", "Otra", "GTA", "b", "Various Artists"),
            ("5", "Cinco", "Tyler, The Creator", "IGOR", "c", "Tyler, The Creator"),
        )
        with closing(sqlite3.connect(path)) as library, library:
            library.execute("CREATE TABLE media_file (id, title, artist, album, album_id, "
                            "album_artist, participants, missing DEFAULT 0)")
            library.executemany("INSERT INTO media_file (id, title, artist, album, album_id, album_artist) "
                                "VALUES (?, ?, ?, ?, ?, ?)", credits)
        # Drake abre el álbum colaborativo (dos canciones suyas frente a una).
        with closing(sqlite3.connect(path)) as library, library:
            library.execute("INSERT INTO media_file (id, title, artist, album, album_id, album_artist) "
                            "VALUES ('6', 'Seis', 'Drake', 'Her Loss', 'a', 'Drake & 21 Savage')")
        for number, (_id, title, artist, album, _album_id, _credit) in enumerate(credits):
            self.forward(1740000000 + number * 1000, track_name=title, artist_name=artist, release_name=album)
        with mock.patch.dict("os.environ", {"SONARIS_LISTEN_NAVIDROME_DB": str(path)}):
            top = self.call("/api/v1/me/top/albums", user="alice")[1]["items"]
            tracks = self.call("/api/v1/me/top/tracks", user="alice")[1]["items"]
        self.assertEqual({(item["name"], item["artist"], item["listen_count"]) for item in top},
                         {("Her Loss", "Drake", 2), ("GTA", "", 2), ("IGOR", "Tyler, The Creator", 1)})
        self.assertEqual({item["track_id"] for item in tracks}, {"1", "2", "3", "4", "5"})

    def test_the_first_song_of_the_year_ignores_the_previous_december(self):
        for number, (title, day) in enumerate((("Diciembre", "2025-12-20"), ("Enero", "2026-01-01"))):
            self.call("/api/v1/scrobbles", event(
                f"b01d1411-a41e-43c2-9260-5d4cb97caa4{number}", title=title,
                started_at=f"{day}T10:00:00Z", scrobbled_at=f"{day}T10:03:00Z",
            ), "alice")
        with db.connect(self.path) as connection:
            user_id = connection.execute("SELECT id FROM users WHERE navidrome_username = 'alice'").fetchone()[0]
            start = datetime(2025, 11, 29, tzinfo=timezone.utc)
            result = stats.wrapped(connection, user_id, 2026, start)
            self.assertEqual((result["first_listen"]["title"], result["listen_count"]), ("Enero", 2))
            before = stats.wrapped(connection, user_id, 2026, start, datetime(2025, 12, 31, tzinfo=timezone.utc))
            self.assertIsNone(before["first_listen"])

    def test_finishing_a_wrapped_starts_and_announces_the_next_one(self):
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")

        def post(body, user="alice"):
            return self.call("/api/v1/wrapped", body, user)

        finish = {"action": "finish", "year": 2026}
        self.assertEqual(post(finish)[0], 409)
        post({"year": 2026, "unlocked": True})
        self.assertEqual(post(finish, "bob")[0], 403)
        status, state, _ = post(finish)
        self.assertEqual(status, 200)
        old, new = state["editions"]
        self.assertEqual((old["closed"], old["unlocked"]), (True, True))
        self.assertEqual((new["year"], new["unlocked"], new["announced"]), (2027, False, True))
        self.assertEqual(new["from"], old["to"])
        # Repetirlo no crea más años.
        self.assertEqual(len(post(finish)[1]["editions"]), 2)

    def test_a_server_failure_keeps_the_listen_in_navidrome_queue(self):
        with mock.patch("app.navidrome.submit", side_effect=sqlite3.OperationalError("disk full")), \
                mock.patch("traceback.print_exc"):
            status, body, _ = self.forward()
        self.assertEqual((status, body["code"]), (503, 503))

    def social(self, user, action=None, **data):
        body = None if action is None else {"action": action, **data}
        status, content, _ = self.call("/api/v1/social", body, user)
        return status, content

    def seen(self, user, other):
        return next(item for item in self.social(user)[1]["users"] if item["username"] == other)

    def test_social_nicknames_are_unique_ignoring_case_accents_and_spaces(self):
        self.assertEqual(self.social("alice", "create", nickname="Lúna Roja")[0], 200)
        for copy in ("luna roja", "LUNAROJA", "  Luna\u200b Roja "):
            self.assertIn(self.social("bob", "create", nickname=copy)[0], (409, 422), copy)
        self.assertEqual(self.social("bob", "create", nickname="Sol")[0], 200)
        self.assertEqual(self.social("bob", "nickname", nickname="luna roja")[0], 409)
        self.assertEqual(self.social("alice", "nickname", nickname="LUNA ROJA")[0], 200)

    def test_social_friendship_needs_both_sides_and_hides_songs_from_others(self):
        self.social("alice", "create", nickname="Luna")
        self.social("bob", "create", nickname="Sol")
        song = {"title": "Tema", "artist": "A", "playing": True}
        self.social("alice", "presence", listening=song)
        self.assertEqual((self.seen("bob", "alice")["online"], self.seen("bob", "alice")["listening"]), (True, None))
        self.social("bob", "request", target="alice")
        self.assertEqual(self.social("bob", "accept", target="alice")[0], 409)
        self.assertTrue(self.seen("alice", "bob")["incomingRequest"])
        self.social("alice", "reject", target="bob")
        self.assertTrue(self.seen("bob", "alice")["declined"])
        self.social("alice", "request", target="bob")
        self.assertTrue(self.seen("bob", "alice")["isFriend"])
        self.assertEqual(self.seen("bob", "alice")["listening"]["title"], "Tema")
        self.social("alice", "remove", target="bob")
        self.assertFalse(self.seen("bob", "alice")["isFriend"])
        self.social("bob", "request", target="alice")
        self.assertTrue(self.seen("alice", "bob")["incomingRequest"])
        self.social("alice", "offline")
        self.assertFalse(self.seen("bob", "alice")["online"])

    def test_social_imports_old_friendships_only_when_both_bring_them(self):
        self.social("alice", "create", nickname="Luna")
        self.social("alice", "import", targets=["bob"])
        self.social("bob", "create", nickname="Sol")
        self.assertTrue(self.seen("bob", "alice")["incomingRequest"])
        self.social("bob", "import", targets=["alice"])
        self.assertTrue(self.seen("alice", "bob")["isFriend"])

    def test_social_requires_a_token(self):
        self.assertEqual(self.call("/api/v1/social")[0], 401)

    def ritmo(self, user, action, **data):
        status, content, _ = self.call("/api/v1/ritmo", {"action": action, **data}, user)
        return status, content

    def test_ritmo_room_invite_request_and_close(self):
        room = self.ritmo("alice", "create", name="Sala")[1]["sessionId"]
        self.assertEqual(self.ritmo("bob", "join", room=room, invited=True)[0], 403)
        self.assertEqual(self.ritmo("bob", "sync", room=room)[0], 403)
        self.ritmo("alice", "invite", room=room, target="bob")
        self.assertEqual(self.call("/api/v1/ritmo", user="bob")[1]["invites"][0]["host"], "alice")
        self.assertEqual(self.ritmo("bob", "join", room=room, invited=True)[0], 200)
        self.assertEqual(self.ritmo("bob", "mode", room=room, mode="open")[0], 403)
        self.ritmo("bob", "suggest", room=room, trackId="t1", requestId="r1")
        host = self.ritmo("alice", "sync", room=room)[1]
        self.assertEqual([item["trackId"] for item in host["requests"]], ["t1"])
        self.assertEqual(host["participants"][0]["user"], "bob")
        self.ritmo("alice", "resolve", room=room, requestId="r1", accepted=True)
        self.ritmo("alice", "sync", room=room, playback={
            "trackId": "t1", "isPlaying": True, "positionMs": 5000, "playQueue": []})
        guest = self.ritmo("bob", "sync", room=room)[1]
        self.assertEqual((guest["currentTrack"]["addedBy"], guest["requests"]), ("bob", []))
        self.ritmo("alice", "kick", room=room, target="bob")
        self.assertEqual(self.ritmo("bob", "sync", room=room)[0], 403)
        self.ritmo("alice", "leave", room=room)
        self.assertEqual(self.ritmo("bob", "sync", room=room)[0], 410)

    def ritmo_pair(self):
        room = self.ritmo("alice", "create", name="Sala")[1]["sessionId"]
        self.ritmo("alice", "invite", room=room, target="bob")
        self.ritmo("bob", "join", room=room, invited=True)
        return room

    def test_ritmo_guest_waits_for_a_change_and_the_heartbeat_does_not_wake_it(self):
        import time
        room = self.ritmo_pair()
        playing = {"trackId": "t1", "isPlaying": True, "positionMs": 5000, "playQueue": []}
        self.ritmo("alice", "sync", room=room, playback=playing)
        rev = self.ritmo("bob", "sync", room=room)[1]["rev"]
        # Un latido normal (la posición avanza lo esperado) no cambia la revisión.
        time.sleep(0.2)
        self.ritmo("alice", "sync", room=room, playback={**playing, "positionMs": 5200})
        self.assertEqual(self.ritmo("bob", "sync", room=room)[1]["rev"], rev)
        # Si no cambia nada, la espera termina por tiempo.
        started = time.monotonic()
        self.assertEqual(self.ritmo("bob", "sync", room=room, since=rev, hold=0.4)[1]["rev"], rev)
        self.assertGreaterEqual(time.monotonic() - started, 0.35)
        # Una pausa del anfitrión despierta enseguida al invitado.
        result = {}
        waiting = Thread(target=lambda: result.update(
            view=self.ritmo("bob", "sync", room=room, since=rev, hold=5)[1]))
        started = time.monotonic()
        waiting.start()
        time.sleep(0.3)
        self.ritmo("alice", "sync", room=room, playback={**playing, "isPlaying": False, "positionMs": 5300})
        waiting.join(3)
        self.assertLess(time.monotonic() - started, 2)
        self.assertFalse(result["view"]["isPlaying"])
        self.assertGreater(result["view"]["rev"], rev)

    def test_ritmo_seek_and_host_delay_are_reflected_in_the_position(self):
        room = self.ritmo_pair()
        playing = {"trackId": "t1", "isPlaying": True, "positionMs": 5000, "playQueue": []}
        self.ritmo("alice", "sync", room=room, playback=playing)
        rev = self.ritmo("bob", "sync", room=room)[1]["rev"]
        self.ritmo("alice", "sync", room=room, playback={**playing, "positionMs": 60000, "delayMs": 400})
        view = self.ritmo("bob", "sync", room=room)[1]
        self.assertGreater(view["rev"], rev)
        self.assertGreaterEqual(view["positionAgeMs"], 400)

    def test_ritmo_held_guest_is_released_when_the_host_closes_the_room(self):
        import time
        room = self.ritmo_pair()
        rev = self.ritmo("bob", "sync", room=room)[1]["rev"]
        result = {}
        waiting = Thread(target=lambda: result.update(
            status=self.ritmo("bob", "sync", room=room, since=rev, hold=5)[0]))
        waiting.start()
        time.sleep(0.3)
        self.ritmo("alice", "leave", room=room)
        waiting.join(3)
        self.assertEqual(result["status"], 410)

    def test_dates_that_would_overflow_are_rejected_instead_of_failing(self):
        for moment in ("0001-01-01T00:00:00Z", "1899-12-31T23:59:59Z", "9999-12-31T23:59:59Z"):
            body = event(started_at=moment, scrobbled_at=moment)
            self.assertEqual(self.call("/api/v1/scrobbles", body, "alice")[0], 422, moment)

    def test_a_burst_above_the_connection_limit_waits_for_its_turn(self):
        self.server.slots = BoundedSemaphore(2)
        results = []

        def ask():
            try:
                results.append(self.call("/healthz")[0])
            except OSError as error:
                results.append(type(error).__name__)

        threads = [Thread(target=ask) for _ in range(30)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(results, [200] * 30)

    def test_health_and_unknown_routes(self):
        self.assertEqual(self.call("/healthz")[1]["status"], "ok")
        self.assertEqual(self.call("/nope")[0], 404)
        self.assertEqual(self.call("/api/v1/scrobbles", user="alice")[0], 405)

    def test_wrapped_works_when_the_top_track_is_a_collaboration(self):
        body = event(artist="Bad Bunny & Jhayco", main_artist="Bad Bunny",
                     started_at="2026-03-01T10:00:00Z", scrobbled_at="2026-03-01T10:02:30Z")
        self.assertEqual(self.call("/api/v1/scrobbles", body, "alice")[0], 201)
        self.call("/api/v1/wrapped", user="alice")
        with db.connect(self.path) as connection:
            connection.execute("UPDATE wrapped_editions SET unlocked = 1")
        status, wrapped, _ = self.call("/api/v1/me/wrapped/2026", user="alice")
        self.assertEqual(status, 200)
        self.assertEqual(wrapped["top_track_first"], "2026-03-01T10:00:00Z")

    def test_username_capitalisation_does_not_create_a_second_account(self):
        first = self.register(self.code(), username="Korvi")[1]["user_id"]
        self.assertEqual(self.register(self.code(), username="korvi")[1]["user_id"], first)

    def test_social_profiles_survive_marking_an_administrator(self):
        self.call("/api/v1/social", {"action": "create", "nickname": "Alicia"}, "alice")
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        snapshot = self.call("/api/v1/social", user="alice")[1]
        self.assertEqual(snapshot["profile"], {"nickname": "Alicia"})

    def test_nan_and_non_numeric_durations_are_rejected(self):
        request = Request(f"http://127.0.0.1:{self.server.server_port}/api/v1/ritmo",
                          b'{"action": "create", "hold": NaN}',
                          {"Content-Type": "application/json",
                           "Authorization": "Bearer " + self.tokens["alice"]})
        with self.assertRaises(HTTPError) as refused:
            OPENER.open(request, timeout=5)
        self.assertEqual(refused.exception.code, 422)
        refused.exception.close()
        for duration in ({"a": 1}, [0] * 100, "200", True):
            body = {"listen_type": "single", "payload": [{"listened_at": 1760000000, "track_metadata": {
                "track_name": "t", "artist_name": "a", "additional_info": {"duration": duration}}}]}
            status = self.call("/1/submit-listens", body,
                               headers={"Authorization": "Token " + self.tokens["alice"]})[0]
            self.assertEqual(status, 400, repr(duration)[:40])

    def test_listens_from_a_broken_clock_are_rejected(self):
        for moment in ("1970-01-02T00:00:00Z", "2090-01-01T00:00:00Z"):
            body = event(started_at=moment, scrobbled_at=moment)
            self.assertEqual(self.call("/api/v1/scrobbles", body, "alice")[0], 422, moment)

    def test_pending_ritmo_requests_are_refused_instead_of_dropped(self):
        room = self.ritmo_pair()
        with mock.patch("app.ritmo.MAX_QUEUE", 2):
            codes = [self.ritmo("bob", "suggest", room=room, trackId="t", requestId=str(number))[0]
                     for number in range(3)]
        self.assertEqual(codes, [200, 200, 429])
        self.assertEqual(len(self.ritmo("alice", "sync", room=room)[1]["requests"]), 2)

    def test_idle_connections_do_not_block_the_server(self):
        self.server.slots = BoundedSemaphore(2)
        idle = [socket.create_connection(("127.0.0.1", self.server.server_port)) for _ in range(2)]
        try:
            self.assertEqual(self.call("/healthz")[0], 200)
        finally:
            for connection in idle:
                connection.close()


if __name__ == "__main__":
    unittest.main()
