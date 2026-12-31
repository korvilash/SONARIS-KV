from unittest.mock import patch

from tests.test_api import ApiFixture


class ConnectTest(ApiFixture):
    def send(self, key, user="alice", status=200, **extra):
        payload = dict(id=key, platform=key, **extra)
        code, result, _ = self.call("/api/v1/connect", payload, user=user)
        self.assertEqual(code, status, result)
        return result

    def test_isolation_and_controls(self):
        self.send("PC", user=None, status=401)
        self.send("PC", event="one")
        self.send("iPad", user="bob", action="pause", target="PC", expected="one", status=409)
        self.assertEqual(len(self.send("iPad", user="bob")["devices"]), 1)
        self.send("iPhone", action="seek", target="PC", expected="one", to=32)
        self.assertEqual(self.send("PC")["commands"][0]["position"], 32)
        self.assertFalse(self.send("PC")["commands"])
        self.send("PC", locked=True)
        self.send("Android", action="play", target="PC", expected="one", status=409)

    def test_transfer(self):
        song = dict(event="song", playing=True)
        self.send("PC", **song)
        move = self.send("Android", action="move", source="PC", target="Android")["move"]["id"]
        self.send("PC", action="offer", move=move, data="x" * 80000, **song)
        self.assertNotIn("data", self.send("iPad"))
        self.assertEqual(len(self.send("Android")["data"]), 80000)
        self.send("Android", action="accept", move=move, status=409)
        self.send("Android", action="accept", move=move, **song)
        self.assertTrue(self.send("PC", **song)["move"]["accepted"])
        self.send("PC", action="cancel", move=move, **song)
        self.assertNotIn("move", self.send("Android"))

    def test_expiry(self):
        with patch("app.connect.monotonic", return_value=100):
            self.send("PC", event="one")
        with patch("app.connect.monotonic", return_value=113):
            self.assertFalse(self.send("Android")["devices"][0]["online"])
            self.send("Android", action="move", source="PC", target="Android", status=409)

    def test_control_only_within_the_account(self):
        self.send("Android", user="bob", watching="PC")
        self.assertFalse(self.send("PC")["controlled"])
        self.send("iPad", watching="PC")
        self.assertTrue(self.send("PC")["controlled"])
        self.send("iPad")
        self.assertFalse(self.send("PC")["controlled"])

    def test_concurrent_handoff_and_track_change(self):
        self.send("PC", event="one")
        self.send("iPad", action="move", source="PC", target="iPad")
        self.send("Android", action="move", source="PC", target="Android", status=409)
        self.assertNotIn("move", self.send("PC", event="two"))
        self.assertNotIn("move", self.send("iPad"))
        self.send("PC", event="two", action="move", source="PC", target="Android")
        with patch("app.connect.monotonic", return_value=10**12):
            self.assertNotIn("move", self.send("Android"))

    def test_progress_across_devices_and_wrapped_boundaries(self):
        from uuid import uuid4
        from app import db, stats, accounts
        from tests.test_api import event
        with db.connect(self.path) as conn:
            uid = conn.execute("SELECT id FROM users WHERE navidrome_username='alice'").fetchone()[0]
            other = accounts.issue_token(conn, uid, "tablet")[1]
        for stamp in ("2025-11-28T23:59:59Z", "2025-11-29T00:00:00Z",
                      "2025-12-19T23:59:59Z", "2025-12-20T00:00:00Z"):
            key = str(uuid4())
            for total, token in [(149, self.tokens["alice"]), (150, self.tokens["alice"]),
                                 (150, other), (45, self.tokens["alice"]), (150, other), (180, other)]:
                body = event(event_id=key, started_at=stamp, scrobbled_at="2026-01-03T00:00:00Z",
                             listened_seconds=total)
                code, _, _ = self.call("/api/v1/scrobbles/progress", body, token=token)
                self.assertEqual(code, 422 if total < 150 else 201 if total == 150 and token == self.tokens["alice"] else 200)
        with db.connect(self.path) as conn:
            self.assertEqual(tuple(conn.execute("SELECT count(*),sum(listened_seconds) FROM listens").fetchone()), (4, 720))
            for year in (2025, 2026):
                result = stats.wrapped(conn, uid, year)
                self.assertEqual((result["listen_count"], result["listened_seconds"]), (1, 180))
                self.assertEqual(result["top_tracks"][0]["listen_count"], 1)

    def test_idle_control_and_volume(self):
        self.send("PC", controls=2, volume=40)
        command = dict(action="queue", expected="", target="PC", data="first")
        self.send("Android", user="bob", status=409, **command)
        self.send("Android", **command)
        self.send("Android", **dict(command, data="last"))
        for level in (12, 37, 75):
            self.send("Android", action="volume", expected="", target="PC", to=level)
        self.send("Android", action="volume", expected="", target="PC", to=101, status=409)
        queue, volume = self.send("PC", controls=2, volume=40)["commands"]
        self.assertEqual((queue["data"], volume["position"]), ("last", 75))
        self.assertEqual(self.send("PC")["commands"], [])
        self.send("Android", status=409, **command)

    def test_remote_queue_pages_and_edits(self):
        target = dict(controls=2, revision=1, count=26)
        viewer = dict(controls=2, revision=0, count=0, watching="PC", page=25)
        self.send("PC", **target)
        self.send("Android", **viewer)
        self.assertEqual(self.send("PC", **target)["previewOffset"], 25)
        rows = '[{"title":"Tema"}]'
        self.send("PC", preview=dict(offset=25, rows=rows), **target)
        self.assertEqual(self.send("Android", **viewer)["rows"], rows)
        self.assertIsNone(self.send("Android", user="bob", **viewer).get("rows"))
        edit = dict(action="edit", expected="", target="PC", data='{"kind":"remove"}')
        self.send("iPad", status=409, **edit)
        self.send("Android", **viewer, **edit)
        self.assertEqual(self.send("PC", **target)["commands"][0]["data"], edit["data"])
        target.update(revision=2, count=25)
        response = self.send("PC", **target)
        self.assertEqual(response["commands"], [])
        self.assertNotIn("previewOffset", response)
        self.assertIsNone(self.send("Android", **viewer)["rows"])
        self.send("PC", controls=2)
        self.send("Android", status=409, **viewer, **edit)

    def test_tizen_is_scoped_to_account(self):
        self.send("Tizen", event="tv", controls=2, revision=4, count=2)
        self.send("iPad", user="bob", action="next", target="Tizen", expected="tv", status=409)
        for controller in ("Android", "PC", "iPhone", "iPad"):
            self.send(controller, action="next", target="Tizen", expected="tv")
            self.assertEqual([cmd["action"] for cmd in self.send("Tizen", event="tv")["commands"]], ["next"])
