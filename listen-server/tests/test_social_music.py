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

    def test_existing_blend_includes_current_week_and_offline_friend(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        from app import db
        self.link()
        self.music("mix", members=["bob"])
        for name in ("alice", "bob"):
            code, _, _ = self.call("/api/v1/scrobbles", event(title=name, track_id=name), name)
            self.assertEqual(code, 201)
        with db.connect(self.path) as c:
            c.execute("UPDATE social_profiles SET account=NULL WHERE username='bob'")
        with patch("app.db.now", return_value=datetime(2025, 3, 2, tzinfo=timezone.utc)):
            blend = self.music("mixes")["mixes"][0]
            self.assertEqual([s["source"] for s in blend["tracks"]], ["alice", "bob"])
            self.assertEqual(self.music("refresh", "bob", id=blend["id"])["mixes"][0], blend)
            self.assertEqual(self.music("home")["activity"][0]["id"], "bob")
            self.music("refresh", id=999, status=422)

    def test_equal_turns_shared_tracks_and_short_lists(self):
        from app.social_music import balanced
        def pool(prefix, size):
            return [dict(track_id=prefix+str(i), title=prefix+str(i), artist="A", album="B") for i in range(size)]
        a, b = pool("a", 70), pool("b", 70)
        for size in (0, 1, 5, 35, 70):
            songs = balanced({"alice": a, "bob": b[:size]})
            self.assertEqual(len(set(t["id"] for t in songs)), 70)
            self.assertEqual(sum(t["source"] == "bob" for t in songs), min(size, 35))
        songs = balanced({"alice": a, "bob": a})
        self.assertTrue(all(t["sources"] == ["alice", "bob"] for t in songs))
        self.assertEqual(len(balanced({"alice": a[:1], "bob": a[:1]})), 1)

    def test_legacy_account_never_uses_another_server(self):
        from app import accounts, db
        self.link()
        with db.connect(self.path) as c:
            accounts.create_user(c, "https://another.example.test", "bob")
            c.execute("UPDATE social_profiles SET account=NULL WHERE username='bob'")
        self.assertEqual(self.call("/api/v1/scrobbles", event(), "bob")[0], 201)
        self.assertEqual(self.music("profile", target="bob")["minutes"], 2)
        with db.connect(self.path) as c:
            account = c.execute("SELECT account FROM social_profiles WHERE username='bob'").fetchone()[0]
            self.assertEqual(c.execute("SELECT navidrome_server FROM users WHERE id=?", (account,)).fetchone()[0],
                             "https://music.example.test")

    def test_old_cache_is_repaired_and_late_activity_joins(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        from app import db
        self.link()
        with patch("app.db.now", return_value=datetime(2025, 3, 2, tzinfo=timezone.utc)):
            self.assertEqual(self.call("/api/v1/scrobbles", event(), "alice")[0], 201)
            mix = self.music("mix", members=["bob"])["mixes"][0]
            with db.connect(self.path) as c:
                c.execute("UPDATE social_blends SET tracks=? WHERE id=?",
                          ('[{"id":"stale","source":"alice"}]', mix["id"]))
            repaired = self.music("mixes")["mixes"][0]
            self.assertEqual(repaired, mix)
            self.assertEqual(self.call("/api/v1/scrobbles", event(), "bob")[0], 201)
            updated = self.music("mixes")["mixes"][0]
            self.assertEqual(updated["id"], mix["id"])
            self.assertEqual(len(updated["tracks"]), 1)
            self.assertEqual(updated["tracks"][0]["sources"], ["alice", "bob"])

    def test_manual_profile_picks(self):
        self.link()
        self.call("/api/v1/scrobbles", event(), "alice")
        self.assertEqual(self.music("profile")["picks"], {})
        picks = {}
        for kind in ("artist", "song", "album"):
            values = [dict(kind=kind, id=str(i), cover="ar-" + str(i), artist="Álex",
                           title="Mi canción <&> " + str(i)) for i in (4, 1, 3, 0, 2)]
            self.music("picks", kind=kind, items=values)
            picks[kind] = values
            self.music("picks", kind=kind, items=values + [values[0]], status=422)
            self.music("picks", kind=kind, items=values[:1] * 2, status=422)
        self.music("favorites", songs=[])
        self.music("edit", avatar="fiel", banner=1, bio="Mi perfil")
        self.music("picks", "bob", target="alice", kind="artist", items=[], status=403)
        self.music("picks", kind="artist", items=picks["song"], status=422)
        self.assertEqual(self.music("profile", "bob", target="alice")["picks"], picks)
        self.assertFalse(self.music("profile", "bob")["picks"])
        self.assertNotIn("picks", self.music("card", "bob", target="alice"))
        for size in (3, 1, 0):
            self.music("picks", kind="song", items=picks["song"][:size])
            self.assertEqual(self.music("profile")["picks"]["song"], picks["song"][:size])
        self.send("bob", "remove", target="alice")
        self.music("profile", "bob", target="alice", status=403)

    def test_circle_daily_and_fans(self):
        for name in self.tokens:
            self.call("/api/v1/scrobbles", event(), name)
        day = self.music("daily")["day"]
        song = dict(kind="song", id="a", title="ABC")
        self.music("daily", day="2000-01-01", song=song, status=409)
        self.music("daily", day=day, song=song)
        self.music("daily", day=day, song=dict(song, title="XYZ"))
        self.assertFalse(self.music("daily", "bob")["answers"])
        self.link()
        self.assertEqual(self.music("daily", "bob")["answers"],
                         [dict(mine=False, nickname="alice", song=dict(song, title="XYZ"))])
        self.assertEqual(self.music("fans")["leaders"][0]["names"], ["alice", "bob"])
        self.music("block", target="bob")
        self.assertFalse(self.music("daily", "bob")["answers"])
        self.assertEqual(self.music("fans")["leaders"][0]["names"], ["alice"])

    def test_sealed(self):
        from unittest.mock import patch
        from datetime import datetime, timezone
        song = dict(kind="song", id="s", title="Secret")
        payload = dict(title="Hola", opens="2035-02-01", songs=[song], note="Para mí")
        with patch("app.db.now", return_value=datetime(2035, 1, 31, tzinfo=timezone.utc)):
            self.music("capsules", **dict(payload, songs=[song, song]), status=422)
            self.music("capsules", **payload)
            sealed = self.music("capsules", **payload)["capsules"]
            self.assertEqual(len(sealed), 1)
            self.assertNotIn("songs", sealed[0])
            self.assertNotIn("note", sealed[0])
        with patch("app.db.now", return_value=datetime(2035, 2, 1, tzinfo=timezone.utc)):
            self.assertFalse(self.music("capsules", "bob")["capsules"])
            self.assertEqual(self.music("capsules")["capsules"][0]["songs"], [song])
            self.music("capsules", **payload, status=422)

    def test_images(self):
        edit = dict(bio="", banner=0, avatar="fiel")
        self.music("edit", **edit, photo={"jpeg": "bad"}, status=422)
        self.music("edit", **edit, header={"cover": "https://foo"}, status=422)
        self.music("edit", **edit, header={"cover": "al-1"}, photo={"cover": "al-2"})
        self.assertEqual(self.music("card", "bob", target="alice")["header"]["cover"], "al-1")
        self.assertEqual(self.music("profile", target="alice")["photo"]["cover"], "al-2")
        self.music("edit", **edit, photo=None)
        self.assertIsNone(self.music("card", "bob", target="alice")["photo"])

    def test_passport_and_admission(self):
        from app import debuts, db, stats
        self.call("/api/v1/scrobbles", event(), "alice")
        debuts.save(self.path, "artist", "Artist", 2009, "ok", 2024, "ES")
        path = "/api/v1/me/passport"
        self.assertEqual(self.call(path, user="alice")[1]["stamps"]["ES"][0]["plays"], 1)
        self.assertFalse(self.call(path, user="bob")[1]["stamps"])
        with db.connect(self.path) as c:
            uid = c.execute("SELECT account FROM social_profiles WHERE username='alice'").fetchone()[0]
            ticket = stats.wrapped(c, uid, 2025)["artist_ticket"]
            self.assertEqual((ticket["name"], ticket["song"], ticket["listen_count"]), ("Artist", "Track", 1))
