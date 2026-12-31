from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

from app import cli, db, debuts, library, recap_taste, stats


def library_file(path, songs):
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE media_file (id, title, artist, album, album_id, album_artist, participants, "
                       "original_year, release_year, year, tags, genre, missing)")
    for number, song in enumerate(songs):
        tags = json.dumps({"genre": [{"value": name} for name in song.get("genres", [])]})
        connection.execute("INSERT INTO media_file VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0)", (
            f"s{number}", song["title"], song["artist"], song["album"], song["album"], song["artist"], "{}",
            song.get("original_year"), None, song.get("year"), tags, ""))
    connection.commit()
    connection.close()


class WrappedTasteTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name, "listen.sqlite3")
        self.music = str(Path(self.folder.name, "navidrome.db"))
        db.migrate(self.path)
        with db.connect(self.path) as connection:
            connection.execute("INSERT INTO users (id, navidrome_server, navidrome_username, created_at) "
                               "VALUES ('u', 'http://n', 'u', '2026-01-01 00:00:00')")
        environment = mock.patch.dict(os.environ, {"SONARIS_LISTEN_NAVIDROME_DB": self.music})
        environment.start()
        self.addCleanup(environment.stop)
        self.number = 0

    def listen(self, title, artist, album, times=1, track_id="", day=1):
        with db.connect(self.path) as connection:
            for _ in range(times):
                self.number += 1
                when = db.to_db(datetime(2026, 3, day, 10, self.number % 60, self.number // 60, tzinfo=timezone.utc))
                connection.execute(
                    "INSERT INTO listens (id, user_id, event_id, track_id, title, artist, album, duration_seconds, "
                    "listened_seconds, started_at, scrobbled_at) VALUES (?,'u',?,?,?,?,?,200,200,?,?)",
                    (str(self.number), str(self.number), track_id or title, title, artist, album, when, when))

    def wrapped(self):
        with db.connect(self.path) as connection:
            return stats.wrapped(connection, "u", 2026)

    def debut(self, artist, year, latest=None):
        debuts.save(self.path, recap_taste.fold(artist), artist, year, "ok" if year else "unknown", latest)

    def test_the_age_follows_the_song_the_debut_and_the_last_album(self):
        library_file(self.music, [
            {"title": "Nueva", "artist": "Veterano", "album": "Tarde", "year": 2024},
            {"title": "Estreno", "artist": "Novel", "album": "Primero", "year": 2025},
        ])
        self.listen("Nueva", "Veterano", "Tarde", times=30)
        self.listen("Estreno", "Novel", "Primero", times=10)
        self.debut("Veterano", 1996)
        self.debut("Novel", 2025)
        age = self.wrapped()["music_age"]
        # Veterano: 2024·0,5 + 1996·0,3 + 2024·0,2 = 2015,6. Novel: 2025. Media por escuchas: 2017,95.
        self.assertEqual(age["age"], 22)  # 18 + 2026 − 2022,15
        self.assertEqual((age["debut_year"], age["latest_year"]), (2003, 2024))
        self.assertEqual((age["artists"][0]["debut"], age["artists"][0]["latest"]), (1996, 2024))

    def test_an_artist_still_releasing_albums_makes_the_listener_younger(self):
        library_file(self.music, [{"title": "A", "artist": "Grupo", "album": "Clásico", "year": 1985}])
        self.listen("A", "Grupo", "Clásico", times=20)
        self.debut("Grupo", 1980)
        retired = self.wrapped()["music_age"]["age"]
        self.debut("Grupo", 1980, 2025)
        self.assertEqual((retired, self.wrapped()["music_age"]["age"]), (60, 44))

    def test_habits_unlock_the_new_states(self):
        library_file(self.music, [{"title": "Vieja", "artist": "X", "album": "Y", "year": 1980}]
                     + [{"title": f"V{n}", "artist": f"A{n % 12}", "album": f"D{n}", "year": 1990}
                        for n in range(60)])
        for n in range(60):
            self.listen(f"V{n}", f"A{n % 12}", f"D{n}", day=2 + n % 3)
        self.assertGreater(self.wrapped()["status"]["metrics"]["old_share"], 0.99)
        night = recap_taste.status(100, [10] * 10, 50, None, None, 10, 100, 6000,
                                   {"night_share": 0.9})
        self.assertEqual(night["key"], "noctambulo")

    def test_a_song_after_another_of_the_same_album_counts_as_listening_in_order(self):
        rows = [{"track_id": t, "title": t, "album": a, "started_at": "2026-03-07 03:00:00.000000"}
                for t, a in (("1", "A"), ("2", "A"), ("3", "A"), ("4", "B"))]
        found = recap_taste.habits(rows, library.Library(), 2026, db.from_db)
        self.assertEqual((found["album_share"], found["night_share"], found["weekend_share"]), (0.5, 1, 1))

    def test_a_failed_second_look_keeps_what_was_known(self):
        self.debut("Grupo", 1980, 2001)
        debuts.save(self.path, "grupo", "Grupo", None, "error")
        with db.connect(self.path) as connection:
            self.assertEqual(debuts.known(connection), {"grupo": 1980})
            self.assertEqual(debuts.latest_albums(connection), {"grupo": 2001})

    def test_the_original_year_wins_over_a_reissue_and_corrects_a_late_debut(self):
        library_file(self.music, [{"title": "A", "artist": "Grupo", "album": "Clásico",
                                   "year": 2019, "original_year": 1975}])
        self.listen("A", "Grupo", "Clásico", times=20)
        self.debut("Grupo", 1980)
        age = self.wrapped()["music_age"]
        self.assertEqual((age["age"], age["release_year"], age["artists"][0]["debut"]), (69, 1975, 1975))

    def test_nothing_is_invented_without_metadata(self):
        library_file(self.music, [{"title": "A", "artist": "X", "album": "Y"}])
        self.listen("A", "X", "Y", times=40)
        result = self.wrapped()
        self.assertIsNone(result["genres"])
        self.assertIsNone(result["music_age"]["age"])
        self.assertEqual(result["pending_debuts"].keys(), {"x"})

    def test_age_waits_until_most_listens_have_dates(self):
        library_file(self.music, [{"title": "A", "artist": "X", "album": "Y", "year": 2000}])
        self.listen("A", "X", "Y", times=15)
        self.listen("B", "Z", "W", times=40)
        self.debut("X", 1990)
        self.debut("Z", 1990)
        self.assertIsNone(self.wrapped()["music_age"]["age"])

    def test_spellings_of_a_genre_count_once(self):
        library_file(self.music, [
            {"title": "A", "artist": "X", "album": "Y", "genres": ["Hip-Hop", "R&B"]},
            {"title": "B", "artist": "X", "album": "Y", "genres": ["Hip Hop", "RnB", "hip hop", "Other"]},
        ])
        self.listen("A", "X", "Y", times=3)
        self.listen("B", "X", "Y")
        self.listen("Sin etiquetas", "X", "Z")
        found = self.wrapped()["genres"]
        self.assertEqual(found["count"], 2)
        self.assertEqual({item["name"]: item["listen_count"] for item in found["items"]},
                         {"Hip-Hop": 4, "R&B": 4})
        self.assertAlmostEqual(found["coverage"], 0.8)

    def test_status_follows_the_habits(self):
        library_file(self.music, [])
        self.listen("A", "X", "Y", times=5, day=4)
        self.assertEqual(self.wrapped()["status"]["key"], "estreno")
        self.listen("A", "X", "Y", times=60, day=4)
        self.assertIn(self.wrapped()["status"]["key"], ("fiel", "bucle"))
        for number in range(500):
            self.listen(f"T{number}", f"Artista {number}", f"D{number}", day=4)
        self.assertEqual(self.wrapped()["status"]["key"], "coleccionista")

    def test_lookup_needs_a_release_in_common(self):
        def get(path, **parameters):
            if path == "artist":
                return {"artists": [{"id": "otro", "name": "Nube"}, {"id": "bueno", "name": "Nube"},
                                    {"id": "lejos", "name": "Nubes"}]}
            groups = {"otro": [("Mar", "1970-01-01", "Album")],
                      "bueno": [("Cielo (Deluxe)", "2014-05-02", "Album"), ("Maqueta", "2001", "Broadcast"),
                                ("Primer paso", "2009", "Single")]}[parameters["artist"]]
            return {"release-groups": [{"title": title, "first-release-date": date, "primary-type": kind}
                                       for title, date, kind in groups], "release-group-count": len(groups)}

        self.assertEqual(debuts.lookup("Nube", {debuts.release_key("Cielo")}, get)[0], 2009)
        self.assertIsNone(debuts.lookup("Nube", {debuts.release_key("Tierra")}, get))

    def test_the_debuts_command_gathers_titles_from_every_account(self):
        library_file(self.music, [{"title": "A", "artist": "X", "album": "Uno"}])
        self.listen("A", "X", "Uno")
        with db.connect(self.path) as connection:
            connection.execute("INSERT INTO users (id, navidrome_server, navidrome_username, created_at) "
                               "VALUES ('v', 'http://n', 'v', '2026-01-01 00:00:00')")
            connection.execute("INSERT INTO listens (id, user_id, event_id, track_id, title, artist, album, "
                               "duration_seconds, listened_seconds, started_at, scrobbled_at) VALUES "
                               "('z', 'v', 'z', 'B', 'B', 'X', 'Dos', 200, 200, '2026-03-02 10:00:00.000000', "
                               "'2026-03-02 10:00:00.000000')")
        with mock.patch("app.cli.database_path", return_value=self.path), \
                mock.patch("app.editions.current_year", return_value=2027), \
                mock.patch("app.debuts.resolve", return_value=0) as resolve, mock.patch("builtins.print"), \
                mock.patch.dict(os.environ, {"SONARIS_LISTEN_MUSICBRAINZ": "1"}):
            cli.lookup_debuts()
        self.assertTrue({"uno", "dos"} <= resolve.call_args[0][1]["x"][1])

    def test_failed_lookups_are_retried_later_and_answers_kept(self):
        def broken(path, **parameters):
            raise OSError("sin red")

        self.assertEqual(debuts.resolve(self.path, {"x": ("X", set())}, broken), 0)
        with db.connect(self.path) as connection:
            self.assertEqual(debuts.known(connection), {"x": None})
            connection.execute("UPDATE artist_debuts SET checked_at = '2000-01-01 00:00:00.000000'")
            self.assertEqual(debuts.known(connection), {})

    def test_album_keys(self):
        from app.artists import album_key
        for suffix in (" Deluxe", " (Deluxe Version)", " - Deluxe versión", " [Deluxe Edition]",
                       " Edición Deluxe", " (Versión Deluxe)", " — DELUXE"):
            self.assertEqual(album_key("Nitrous" + suffix), album_key("Nitrous"), suffix)
        for name in ("Nitrous Live", "Nitrous Remix", "Nitrous II", "Nitrous Deluxe Live", "NitrousDeluxe", "Deluxe"):
            self.assertNotEqual(album_key(name), album_key("Nitrous"))
        self.assertTrue(album_key("Deluxe"))

    def test_replaced_album_uses_current_catalog_even_for_older_period(self):
        from app.main import history
        library_file(self.music, [
            {"title": "Intro", "artist": "Ana", "album": "Nitrous Deluxe", "year": 2024},
        ])
        self.listen("Intro", "Ana", "Nitrous Deluxe", day=1)
        self.listen("Intro", "Ana", "Nitrous", times=3, track_id="old", day=2)
        self.listen("Intro", "Luis", "Nitrous", day=2)
        result = self.wrapped()
        self.assertEqual(result["top_albums"][0]["name"], "Nitrous Deluxe")
        self.assertEqual(result["top_albums"][0]["listen_count"], 4)
        self.assertEqual(result["top_tracks"][0]["album"], "Nitrous Deluxe")
        self.assertEqual(result["top_albums"][1]["name"], "Nitrous")
        with db.connect(self.path) as conn:
            rows = history(conn, "u", "all_time", None, 10, None)
            self.assertEqual({r["album"] for r in rows if r["artist"] == "Ana"}, {"Nitrous Deluxe"})
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM listens WHERE track_id='old'").fetchone()[0], 3)
            album = stats.ranking(conn, "u", "albums", datetime(2026, 3, 2, tzinfo=timezone.utc), datetime(2026, 3, 3, tzinfo=timezone.utc), 1)[0]
            self.assertEqual((album["name"], album["listen_count"]), ("Nitrous Deluxe", 3))

    def test_history_and_rankings(self):
        library_file(self.music, [
            {"title": "Intro", "artist": "Ana", "album": "Nitrous Deluxe", "year": 2024},
            {"title": "Bonus", "artist": "Ana", "album": "Nitrous Deluxe", "year": 2024},
        ])
        self.listen("Intro", "Ana", "Nitrous", times=3, track_id="old")
        self.listen("Intro", "Ana", "Nitrous (Deluxe Version)", times=2, track_id="new")
        self.listen("Bonus", "Ana", "Nitrous Deluxe")
        self.listen("Intro", "Ana", "Nitrous Live")
        self.listen("Intro", "Luis", "Nitrous Deluxe")
        result = self.wrapped()
        self.assertEqual(result["listen_count"], 8)
        self.assertEqual(result["top_tracks"][0]["listen_count"], 5)
        self.assertEqual(result["top_tracks"][0]["track_id"], "s0")
        self.assertEqual(result["top_albums"][0]["listen_count"], 6)
        self.assertEqual(len(result["top_albums"]), 3)
        self.assertEqual(len(result["top_tracks"]), 4)
        with db.connect(self.path) as conn:
            self.assertEqual(stats.summary(conn, "u", "all_time")["unique_tracks"], 4)
            self.assertEqual(stats.ranking(conn, "u", "albums", None, None, 20)[0]["listen_count"], 6)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM listens WHERE album='Nitrous'").fetchone()[0], 3)


if __name__ == "__main__":
    unittest.main()
