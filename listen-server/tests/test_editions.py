"""Simulaciones con la API real, reloj controlado y SQLite temporal."""
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from app import db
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

    def play(self, title, stamp, user="alice"):
        self.number += 1
        data = event(f"00000000-0000-4000-8000-{self.number:012d}", title=title, track_id=title,
                              started_at=stamp, scrobbled_at=(datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                                                             + timedelta(seconds=150)).isoformat())
        self.assertEqual(self.call("/api/v1/scrobbles", data, user)[0], 201)

    def test_publication_cooldown_and_late_arrivals(self):
        self.state()
        self.play("Antes", "2026-06-14T20:00:00Z")
        edition = self.state(year=2026, unlocked=True)[0]
        self.assertTrue(edition["closed"] and edition["published"])
        self.assertEqual(edition["to"], "2026-06-15T00:00:00Z")
        self.state(action="schedule", year=2026, days=7)
        old, new = self.state(action="finish", year=2026)
        self.assertEqual(old["to"], edition["to"])
        self.assertEqual((new["from"], new["to"]), ("2026-06-22T00:00:00Z", "2027-11-29T00:00:00Z"))
        self.assertTrue(new["scheduled"] and new["announced"] and not new["unlocked"])
        self.state(409, year=2027, unlocked=True)
        self.state(409, year=2028, action="create")
        self.state(409, year=2027, action="delete")
        self.clock.return_value += timedelta(days=8)
        self.assertFalse(self.state()[-1]["scheduled"])
        self.play("Límite", "2026-06-15T02:00:00+02:00")
        self.play("Descanso", "2026-06-21T23:59:59.999Z")
        self.play("Inicio", new["from"])
        self.state(year=2027, unlocked=True)
        self.play("Offline", "2026-06-15T01:59:59.999+02:00")
        self.play("Otra cuenta", "2026-06-14T23:00:00Z", "bob")
        self.assertEqual({t["track_id"] for t in self.get("wrapped/2026")["top_tracks"]}, {"Antes", "Offline"})
        self.assertEqual([t["track_id"] for t in self.get("wrapped/2027")["top_tracks"]], ["Inicio"])
        self.assertEqual(self.get("wrapped/2026", "bob")["listen_count"], 1)
        self.assertEqual(self.get("wrapped/2027", "bob")["listen_count"], 0)
        self.assertEqual(self.get("stats")["listen_count"], 5)
        self.assertEqual(len(self.get("activity")), 5)

    def test_existing_closed_edition_keeps_rankings_and_dates(self):
        with db.connect(self.path) as connection:
            connection.execute("INSERT INTO wrapped_editions(year, starts_at, ends_at, unlocked) "
                               "VALUES(2026, '2026-01-01 00:00:00.000000', '2026-06-01 00:00:00.000000', 1)")
        for i in range(75):
            self.play(str(i), "2026-05-01T10:00:00Z")
        before = self.get("wrapped/2026")
        self.state(year=2026, unlocked=False)
        self.state(409, action="reopen", year=2026)
        self.state(year=2026, unlocked=True)
        self.state(action="schedule", year=2026, days=0)
        old, new = self.state(action="create", year=2027)
        self.assertEqual(old["to"], new["from"])
        self.assertTrue(new["announced"])
        self.play("Después", "2026-06-03T10:00:00Z")
        after = self.get("wrapped/2026")
        for key in ("from", "to", "listen_count", "top_albums", "top_artists", "top_tracks", "playlist_tracks"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(len(after["top_tracks"]), 20)
        self.assertEqual(len(after["playlist_tracks"][:70]), 70)

    def test_scheduled_start_across_midnight_and_leap_year(self):
        self.state(action="schedule", year=2026, at="2027-01-01T01:00:00+01:00")
        self.clock.return_value = datetime(2026, 11, 29, tzinfo=timezone.utc)
        old, new = self.state()
        self.assertTrue(old["closed"] and new["scheduled"] and new["announced"])
        self.assertEqual(new["from"], "2027-01-01T00:00:00Z")
        self.assertEqual(new["to"], "2027-11-29T00:00:00Z")
        self.clock.return_value = datetime(2028, 11, 29, tzinfo=timezone.utc)
        self.assertEqual([r["year"] for r in self.state()], [2026, 2027, 2028, 2029])
        self.state(year=2028, unlocked=True)
        self.state(year=2029, unlocked=True, code=409)
        self.play("Bisiesto", "2028-02-29T10:00:00Z")
        self.play("Última", "2028-11-28T23:59:59.999999Z")
        self.play("Siguiente", "2028-11-29T00:00:00Z")
        self.assertEqual(self.get("wrapped/2028")["listen_count"], 2)
        self.clock.return_value += timedelta(days=1)
        self.state(year=2029, unlocked=True)
        self.assertEqual(self.get("wrapped/2029")["listen_count"], 1)

    def test_invalid_or_stale_schedule_preserves_plan(self):
        self.state(action="schedule", year=2026, days=3)
        for plan in ({"days": True}, {"days": -1}, {"days": 1.5}, {"days": 10**12}, {"at": "mañana"},
                     {"at": "2026-11-28T23:59:59Z"}, {"at": "2027-11-29T00:00:00Z"},
                     {"at": "2027-01-01T00:00:00"}, {"days": 3, "at": "2026-12-01T00:00:00Z"}, {}):
            self.state(422, action="schedule", year=2026, **plan)
        self.assertEqual(self.state()[0]["next_start"], {"days": 3})
        self.assertEqual(self.call("/api/v1/wrapped", {"action": "schedule", "days": 0}, "bob")[0], 403)
        self.state(action="create", year=2027)
        self.state(409, action="schedule", year=2026, days=0)
        self.assertEqual(self.state()[-1]["from"], "2026-06-18T00:00:00Z")

    def test_concurrent_finish_is_idempotent(self):
        self.state(unlocked=True, year=2026)
        with ThreadPoolExecutor(max_workers=2) as pool:
            states = list(pool.map(lambda _: self.state(action="finish", year=2026), range(2)))
        self.assertEqual(states[0], states[1])
        self.assertEqual(len(self.state()), 2)

    def test_auto_rollover_uses_real_early_close_even_after_restart(self):
        self.state(action="schedule", year=2026, days=30)
        self.state(year=2026, unlocked=True)
        self.clock.return_value = datetime(2026, 12, 20, tzinfo=timezone.utc)
        old, new = self.state()
        self.assertEqual(old["to"], "2026-06-15T00:00:00Z")
        self.assertEqual(new["from"], "2026-07-15T00:00:00Z")
        self.assertTrue(new["announced"] and not new["scheduled"])
        self.assertEqual(new["to"], "2027-11-29T00:00:00Z")
        self.state(409, year=2027, action="reopen")

    def test_reopening_cannot_overlap_a_fixed_start(self):
        self.state(action="close", year=2026)
        self.state(action="schedule", year=2026, at="2026-07-01T00:00:00Z")
        self.state(422, year=2026, action="reopen")
        self.clock.return_value += timedelta(days=2)
        closed = self.state(year=2026, unlocked=True)[0]
        self.assertEqual(closed["to"], "2026-06-15T00:00:00Z")
        self.state(year=2026, unlocked=False)
        self.state(409, action="reopen", year=2026)
        self.assertEqual(self.state(year=2026, unlocked=True)[0]["to"], closed["to"])

    def test_scheduled_announcement_and_manual_hide_are_preserved(self):
        self.state(year=2026, unlocked=True)
        self.state(action="finish", year=2026)
        self.state(action="hide", year=2027)
        self.assertFalse(self.state()[-1]["announced"])
        self.state(action="teaser", year=2027, at="2026-06-16T02:00:00+02:00")
        self.assertFalse(self.state()[-1]["announced"])
        self.clock.return_value += timedelta(days=1)
        self.assertTrue(self.state()[-1]["announced"])
