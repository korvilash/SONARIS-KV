from unittest.mock import patch

from .test_api import ApiFixture, SERVER
from app import db


class Requests(ApiFixture):
    def setUp(self):
        super().setUp()
        for user in self.tokens:
            self.call("/api/v1/social", dict(action="create", nickname=user), user)

    def request(self, who="alice", operation="list", code=200, **args):
        status, data, _ = self.call("/api/v1/social", dict(action="music", op="requests",
                                                          operation=operation, **args), who)
        self.assertEqual(status, code, data)
        return data

    def test_group(self):
        song = dict(title="Cielo", artist="Ana")
        self.request(operation="submit", **song)
        self.request(operation="submit", code=409, **song)
        self.assertFalse(self.request("bob")["items"])
        self.request("bob", "submit", title=" cielo ", artist="ANA", url="https://music.youtube.com/watch?v=x")
        key = dict(id=1, revision=1)
        self.request(operation="working", code=403, **key)
        with db.connect(self.path) as conn:
            conn.execute("UPDATE users SET is_admin=1")
            conn.commit()
        for who in self.tokens:
            self.assertEqual(self.request(who)["pending"], 1)
            self.assertEqual(len(self.request(who)["items"][0]["members"]), 2)
        self.request(operation="working", **key)
        self.request("bob", "rejected", code=409, **key)
        self.assertEqual(self.request("bob", "summary")["unread"], 1)
        self.request("bob", "available", id=1, revision=2, song="track")
        self.assertEqual(self.request()["items"][0]["song"], "track")

    def test_validation(self):
        for url in ("javascript:alert(1)", "https://music.youtube.com.fake/song", "https://["):
            self.request(operation="submit", code=422, title="X", artist="A", url=url)
        self.request(operation="submit", code=422, artist="A")
        for who in self.tokens:
            self.request(who, "submit", title="X", artist="A")
        self.assertFalse(self.request(operation="cancel", id=1, revision=1)["items"])
        self.assertTrue(self.request("bob")["items"])

    @patch("app.navidrome_login.configured_url", return_value=SERVER)
    def test_single_admin_reject_and_revoke(self, _server):
        with db.connect(self.path) as conn:
            conn.execute("UPDATE users SET is_admin=1 WHERE navidrome_username='bob'")
        self.request(operation="submit", title="Tema", artist="A & B")
        self.assertEqual(self.request("bob", "summary")["pending"], 1)
        task = self.request("bob")["items"][0]
        self.request("bob", "rejected", id=task["id"], revision=task["revision"], reason="Otra versión")
        self.assertEqual(self.request(operation="summary")["unread"], 1)
        self.assertEqual(self.request()["items"][0]["reason"], "Otra versión")
        self.assertEqual(self.request(operation="summary")["unread"], 0)
        with db.connect(self.path) as conn:
            conn.execute("UPDATE users SET is_admin=0")
        self.assertFalse(self.request("bob")["items"])
        self.request("bob", "available", code=403, id=1, revision=2, song="song")

    def test_distinct_artist_and_nonmember(self):
        self.request(operation="submit", title="Luz", artist="A")
        self.request(operation="submit", title="Luz", artist="B")
        self.request("bob", "cancel", code=403, id=1, revision=1)
        self.assertEqual(len(self.request()["items"]), 2)
        self.request(operation="submit", code=422, title="Luz", artist="  ")
