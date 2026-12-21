"""Simulaciones con la API real, reloj controlado y SQLite temporal."""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from app import accounts, db
from tests.test_api import ApiFixture, event


class EditionTest(ApiFixture):
    def setUp(self):
        super().setUp()
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 1 WHERE navidrome_username = 'alice'")
        self.number = 0
        debuts = mock.patch("app.main.debuts.resolve_in_background")
        debuts.start()
        self.addCleanup(debuts.stop)
        clock = mock.patch("app.schemas.datetime", wraps=datetime)
        clock.start().now.side_effect = lambda zone: self.clock.return_value.astimezone(zone)
        self.addCleanup(clock.stop)

    def state(self, code=200, **change):
        status, body, _ = self.call("/api/v1/wrapped", change or None, "alice")
        self.assertEqual(status, code, body)
        return body.get("editions")

    def get(self, path, user="alice"):
        status, body, _ = self.call("/api/v1/me/" + path, user=user)
        self.assertEqual(status, 200, body)
        return body

    def play(self, title, stamp, user="alice", artist="Artist"):
        self.number += 1
        data = event(f"00000000-0000-4000-8000-{self.number:012d}", title=title, track_id=title, artist=artist,
                              started_at=stamp, scrobbled_at=(datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                                                             + timedelta(seconds=150)).isoformat())
        self.assertEqual(self.call("/api/v1/scrobbles", data, user)[0], 201)

    def at(self, *parts):
        self.clock.return_value = datetime(*parts, tzinfo=timezone.utc)

    def test_preview_is_private_and_never_unlocks_the_edition(self):
        path = "/api/v1/me/wrapped/2026"
        preview = path + "?preview=1"
        before = self.state()
        for user in ("alice", "bob"):
            state = self.call("/api/v1/wrapped", user=user)[1]
            self.assertEqual(state["preview_available"], user == "alice")
        self.assertEqual(self.call(preview)[0], 401)
        self.assertEqual(self.call(preview, user="bob")[0], 403)
        self.assertEqual(self.call(preview + "&playlist_offset=100", user="alice")[0], 403)
        self.assertEqual(self.call("/api/v1/me/wrapped/2027?preview=1", user="alice")[0], 404)
        status, data, headers = self.call(preview, user="alice")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertTrue(data["preview"])
        self.assertIsNone(data["last_listen"])
        self.assertNotIn("playlist_tracks", data)
        self.assertEqual(self.state(), before)
        for user in ("alice", "bob"):
            self.assertEqual(self.call(path, user=user)[0], 403)
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 0 WHERE navidrome_username = 'alice'")
        self.assertEqual(self.call(preview, user="alice")[0], 403)

    def test_preview_tracks_refresh_and_calendar_boundaries(self):
        self.at(2026, 12, 20, 12)
        self.play("Cierre", "2026-11-28T23:59:59Z")
        self.play("Pausa", "2026-11-29T00:00:00Z")
        self.play("Descanso", "2026-12-19T23:59:59Z")
        self.play("Nueva", "2026-12-20T00:00:00Z")
        self.play("Otra cuenta", "2026-12-20T01:00:00Z", "bob")
        old = self.get("wrapped/2026?preview=1")
        self.assertEqual((old["listen_count"], old["last_listen"]["title"]), (1, "Cierre"))
        current = self.get("wrapped/2027?preview=1")
        self.assertEqual((current["listen_count"], current["last_listen"]["title"]), (1, "Nueva"))
        self.play("Reciente", "2026-12-20T03:00:00Z")
        self.play("Tardía", "2026-12-20T02:00:00Z")
        refreshed = self.get("wrapped/2027?preview=1")
        self.assertEqual((refreshed["listen_count"], refreshed["last_listen"]["title"]), (3, "Reciente"))
        self.assertFalse(any(item["unlocked"] for item in self.state()))
        self.state(year=2026, unlocked=True)
        public = self.get("wrapped/2026")
        self.assertEqual(old["top_tracks"], public["top_tracks"])
        self.assertNotIn("preview", public)
        self.assertIn("playlist_tracks", public)

    def test_admin_summary_and_selected_preview_are_scoped_to_the_edition(self):
        self.at(2026, 12, 21)
        with db.connect(self.path) as connection:
            accounts.create_user(connection, "https://music.example.test", "Sin escuchas")
            foreign = accounts.create_user(connection, "https://other.example.test", "Otro")
        self.play("Pausa", "2026-12-19T23:59:59Z", "bob")
        self.play("Primera", "2026-12-20T00:00:00Z", "bob")
        self.play("Segunda", "2026-12-20T02:00:00Z", "bob")
        self.play("Tardía", "2026-12-20T01:00:00Z", "bob")
        self.play("Propia", "2026-12-20T03:00:00Z")
        path = "/api/v1/me/wrapped/2027"
        summary = path + "?preview=users"
        status, body, headers = self.call(summary, user="alice")
        self.assertEqual(status, 200, body)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual([row["name"] for row in body["users"]], ["alice", "bob", "Sin escuchas"])
        own, bob, empty = body["users"]
        self.assertEqual([own["listen_count"], bob["listen_count"], empty["listen_count"]], [1, 3, 0])
        self.assertEqual(bob["last_started_at"], "2026-12-20T02:00:00Z")
        self.assertIsNone(empty["last_started_at"])
        self.assertNotIn("title", bob)
        prefix = path + "?preview=1&profile="
        selected = prefix + bob["id"]
        data = self.call(selected, user="alice")[1]
        self.assertEqual(data["profile"], {"id": bob["id"], "name": "bob"})
        self.assertEqual(data["last_listen"]["title"], "Segunda")
        self.assertEqual(data["listened_seconds"], bob["listened_seconds"])
        self.assertEqual({track["title"] for track in data["top_tracks"]}, {"Primera", "Segunda", "Tardía"})
        self.assertNotIn("playlist_tracks", data)
        self.assertEqual(self.call(prefix + empty["id"], user="alice")[1]["listen_count"], 0)
        self.assertEqual(self.call(prefix + foreign, user="alice")[0], 404)
        self.assertEqual(self.call(selected + "&playlist_offset=1", user="alice")[0], 403)
        self.assertEqual(self.call(path, user="alice")[0], 403)
        for url in (summary, selected):
            self.assertEqual(self.call(url)[0], 401)
            self.assertEqual(self.call(url, user="bob")[0], 403)
        self.at(2027, 11, 29)
        self.state(year=2027, unlocked=True)
        for user in ("alice", "bob"):
            self.assertEqual(self.call(path + "?profile=" + bob["id"], user=user)[0], 403)
        self.assertEqual(data["top_tracks"], self.get("wrapped/2027", "bob")["top_tracks"])
        with db.connect(self.path) as connection:
            connection.execute("UPDATE users SET is_admin = 0 WHERE navidrome_username = 'alice'")
        for url in (summary, selected):
            self.assertEqual(self.call(url, user="alice")[0], 403)

    def test_publication_is_manual_even_after_closing(self):
        self.at(2026, 11, 28, 23, 59, 59, 999999)
        self.assertFalse(self.state()[0]["closed"])
        self.state(409, year=2026, unlocked=True)
        self.at(2026, 11, 29)
        closed, = self.state()
        self.assertTrue(closed["closed"])
        self.assertFalse(closed["unlocked"])
        self.assertEqual(self.call("/api/v1/me/wrapped/2026", user="bob")[0], 403)
        self.at(2026, 12, 19, 23, 59, 59, 999999)
        self.assertFalse(self.state()[0]["unlocked"])
        self.assertEqual(len(self.state()), 1)
        self.at(2026, 12, 20)
        old, new = self.state()
        self.assertFalse(old["unlocked"] or new["unlocked"])
        self.assertTrue(new["announced"])
        self.assertEqual((new["from"], new["to"]), ("2026-12-20T00:00:00Z", "2027-11-29T00:00:00Z"))
        self.state(year=2026, unlocked=True)
        self.assertEqual(self.get("wrapped/2026", "bob")["listen_count"], 0)
        self.state(409, year=2027, unlocked=True)
        self.assertEqual(self.call("/api/v1/me/wrapped/2027?playlist_offset=1", user="alice")[0], 403)

    def test_old_controls_cannot_advance_or_reopen(self):
        self.state()
        for action in ("create", "close", "reopen", "finish", "delete", "schedule", "teaser", "hide"):
            self.state(409, action=action, year=2027 if action == "create" else 2026, days=0, at="now")
        self.assertEqual(len(self.state()), 1)
        self.assertEqual(self.state()[0]["to"], "2026-11-29T00:00:00Z")

    def test_every_day_of_the_break_is_excluded_every_year(self):
        self.state()
        self.at(2029, 12, 1)
        for year in (2026, 2027, 2028, 2029):
            self.state(year=year, unlocked=True)
        for year in (2026, 2027, 2028):
            self.play("Última", f"{year}-11-28T23:59:59.999999Z")
            for day in range(21):
                stamp = datetime(year, 11, 29, tzinfo=timezone.utc) + timedelta(days=day)
                self.play("Solo Listen", stamp.isoformat(), artist="Del descanso")
            self.play("Todavía fuera", f"{year}-12-20T00:59:59.999+01:00")
            self.play("Primera", f"{year}-12-20T01:00:00+01:00")
        self.play("Bisiesto", "2028-02-29T10:00:00Z")
        self.play("Otra cuenta", "2026-12-20T10:00:00Z", "bob")
        for year, count in [(2026, 1), (2027, 2), (2028, 3), (2029, 1)]:
            data = self.get(f"wrapped/{year}")
            self.assertEqual(data["listen_count"], count)
            self.assertEqual(sum(m["listen_count"] for m in data["monthly"]), count)
            self.assertEqual(data["listened_seconds"], count * 150)
            self.assertNotIn("Del descanso", str(data))
            self.assertNotIn("Solo Listen", str(data))
            self.assertNotIn("Todavía fuera", str(data))
        self.assertEqual(self.get("stats")["listen_count"], 73)
        self.assertEqual(len(self.get("activity?limit=100")), 73)
        self.assertEqual(self.get("top/tracks")["items"][0]["track_id"], "Solo Listen")
        self.assertEqual(self.get("wrapped/2027", "bob")["listen_count"], 1)

    def test_late_listens_use_real_start_and_skip_break_in_discoveries(self):
        self.state()
        self.at(2027, 12, 1)
        self.state(year=2026, unlocked=True)
        self.state(year=2027, unlocked=True)
        self.play("Primera", "2026-11-28T23:59:59Z", artist="Antes")
        self.play("Ignorada", "2026-11-29T00:00:00Z", artist="Prueba")
        self.play("Válida", "2026-12-20T00:00:00Z", artist="Prueba")
        self.assertEqual(self.get("wrapped/2026")["listen_count"], 1)
        data = self.get("wrapped/2027")
        self.assertEqual((data["new_artists"], data["listen_count"]), (1, 1))
        self.assertEqual(data["playlist_tracks"][0]["track_id"], "Válida")

    def test_legacy_trials_never_open_by_themselves(self):
        self.at(2026, 12, 20)
        with db.connect(self.path) as c:
            c.executemany("INSERT INTO wrapped_editions(year, starts_at, unlocked) VALUES (?, ?, 1)",
                          [(y, "2026-01-01 00:00:00.000000") for y in (2026, 2027, 2028)])
            c.execute("INSERT INTO settings VALUES ('wrapped_start_2028','2026-12-20T00:00:00Z')")
        self.play("Reciente", "2026-12-20T00:00:00Z")
        old, latest = self.state()
        self.assertTrue(old["unlocked"])
        self.assertFalse(latest["unlocked"])
        self.assertEqual(self.call("/api/v1/me/wrapped/2028", user="alice")[0], 404)
        self.assertNotIn("trial", self.call("/api/v1/wrapped", user="bob")[1]["editions"][-1])
        self.assertEqual(self.get("wrapped/2026")["listen_count"], 0)
        self.at(2027, 11, 29)
        self.assertFalse(self.state()[-1]["unlocked"])
        self.state(year=2027, unlocked=True)
        self.assertEqual(self.get("wrapped/2027")["listen_count"], 1)
        self.at(2028, 11, 29)
        self.assertFalse(self.state()[-1]["unlocked"])
        self.state(year=2028, unlocked=True)
        self.assertEqual(self.get("wrapped/2028")["listen_count"], 0)

    def test_trial_cleanup_never_changes_the_official_calendar(self):
        self.at(2026, 12, 20)
        self.state(year=2026, unlocked=True)
        self.play("Histórica", "2026-03-01T10:00:00Z")
        with db.connect(self.path) as c:
            c.execute("INSERT INTO wrapped_editions(year, starts_at, unlocked) VALUES (2028, ?, 1)",
                      (db.to_db(self.clock.return_value),))
        before = self.get("wrapped/2026")
        trial = self.state()[-1]["trial"]
        remove = dict(trial, action="remove", confirm="2028")
        self.assertEqual(self.call("/api/v1/wrapped", remove, "bob")[0], 403)
        self.state(409, **dict(remove, confirm="2027"))
        self.state(409, **dict(remove, year=2027, confirm="2027"))
        self.assertEqual(self.state(**remove)[-1]["restore_trial"], 2028)
        self.state(409, **remove)
        self.state(action="restore", year=2028)
        self.assertEqual(self.call("/api/v1/me/wrapped/2028", user="alice")[0], 404)
        self.state(**remove)
        self.at(2027, 12, 20)
        self.assertEqual(self.state()[-1]["year"], 2028)
        self.state(409, action="restore", year=2028)
        self.assertEqual(self.get("wrapped/2026"), before)
        self.assertEqual(self.get("stats")["listen_count"], 1)

    def test_concurrent_rollover(self):
        self.state()
        self.at(2026, 12, 20)
        with ThreadPoolExecutor(max_workers=2) as pool:
            states = list(pool.map(lambda _: self.state(), range(2)))
        self.assertEqual(states[0], states[1])
        self.assertEqual(len(states[0]), 2)

    def test_published_rankings_and_paginated_candidates_exclude_break(self):
        self.state()
        self.at(2026, 12, 19)
        for i in range(110):
            self.play(f"Tema {i:03d}", "2026-03-04T10:00:00Z")
        self.state(year=2026, unlocked=True)
        before = self.get("wrapped/2026")
        page = self.get("wrapped/2026?playlist_offset=100")
        self.assertEqual(len(before["top_tracks"]), 20)
        self.assertEqual(len(page["playlist_tracks"]), 10)
        for i in range(5):
            self.play("Fuera", "2026-11-29T00:00:00Z", artist="Fuera")
            self.play("También fuera", "2025-12-19T23:59:59Z", artist="Fuera")
        self.assertEqual(self.get("wrapped/2026"), before)
        self.assertEqual(self.get("wrapped/2026?playlist_offset=100"), page)
        self.assertEqual(self.get("stats")["listen_count"], 120)

    def test_manual_relocking_does_not_change_boundaries(self):
        self.at(2026, 11, 29)
        row = self.state()[0]
        self.assertEqual(row["from"], "2025-12-20T00:00:00Z")
        self.assertEqual(row["to"], "2026-11-29T00:00:00Z")
        self.state(unlocked=True, year=2026)
        self.assertEqual(self.state(unlocked=False, year=2026)[0], row)
        self.assertEqual(self.call("/api/v1/me/wrapped/2026", user="alice")[0], 403)

    def test_legacy_periods_are_read_only(self):
        self.at(2026, 12, 20)
        with db.connect(self.path) as c:
            c.execute("INSERT INTO wrapped_editions(year, starts_at, unlocked, manual_open) "
                      "VALUES (2026, '2025-11-29 00:00:00.000000', 1, 1)")
            old = tuple(c.execute("SELECT * FROM wrapped_editions WHERE year=2026").fetchone())
        self.play("Antigua", "2025-12-19T23:59:59Z")
        self.play("Última", "2026-11-28T23:59:59Z")
        self.play("Descanso", "2026-12-19T23:59:59Z")
        self.assertEqual(self.get("wrapped/2026")["listen_count"], 1)
        self.assertEqual(self.get("stats")["listen_count"], 3)
        with db.connect(self.path) as c:
            self.assertEqual(tuple(c.execute("SELECT * FROM wrapped_editions WHERE year=2026").fetchone()), old)
