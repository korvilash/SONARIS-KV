from .test_api import ApiFixture, event


class MusicTest(ApiFixture):
    def setUp(self):
        super().setUp()
        for user in self.tokens:
            self.send(user, "create", nickname=user)

    def send(self, user, action, status=200, **details):
        code, result, _ = self.call("/api/v1/social", dict(details, action=action), user)
        self.assertEqual(code, status, result)
        return result

    def music(self, op, user="alice", **data):
        return self.send(user, "music", op=op, **data)

    def link(self):
        self.send("alice", "request", target="bob")
        self.send("bob", "accept", target="alice")

    def test_access(self):
        self.music("edit", avatar="fiel", banner=1, bio="Hola")
        self.assertEqual(self.music("card", "bob", target="alice")["bio"], "Hola")
        self.music("profile", "bob", target="alice", status=403)
        self.link()
        self.call("/api/v1/scrobbles", event(), "alice")
        profile = self.music("profile", "bob", target="alice")
        self.assertEqual(profile["minutes"], 2)
        self.assertIsNone(profile["match"]["score"])
        self.assertNotIn("animal", profile)
        self.assertEqual(len(self.music("charts")["people"]), 2)
        self.assertEqual(len(self.music("home", "bob")["activity"]), 1)
        self.send("alice", "remove", target="bob")
        self.music("profile", "bob", target="alice", status=403)
        self.assertEqual(self.music("home", "bob")["activity"], [])

    def test_inbox_and_block(self):
        song = dict(kind="song", id="a", title="ABC")
        self.music("send", target="bob", item=song, status=403)
        self.link()
        self.music("send", target="bob", item=song, note="¡Hola!")
        self.assertEqual(self.music("home", "bob")["unread"], 1)
        self.assertEqual(self.music("inbox", "bob")["messages"][0]["note"], "¡Hola!")
        self.assertEqual(self.music("home", "bob")["unread"], 0)
        self.music("block", target="bob")
        self.send("bob", "request", target="alice", status=403)
        self.music("card", "bob", target="alice", status=403)
        self.assertFalse(self.music("inbox", "bob")["messages"])
        self.music("unblock", target="bob")
        self.music("profile", target="bob", status=403)

    def test_blend(self):
        self.music("mix", members=["bob"], status=403)
        self.link()
        first = self.music("mix", members=["bob"])["mixes"]
        self.assertEqual(self.music("mix", "bob", members=["alice"])["mixes"], first)
        self.music("leave", "bob", id=first[0]["id"])
        self.assertFalse(self.music("mixes")["mixes"])
