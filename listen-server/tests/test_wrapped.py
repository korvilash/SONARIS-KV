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

    def debut(self, artist, year):
        debuts.save(self.path, recap_taste.fold(artist), artist, year, "ok" if year else "unknown")

    def test_career_years_are_weighted_by_plays(self):
        library_file(self.music, [
            {"title": "Nueva", "artist": "Veterano", "album": "Tarde", "year": 2024},
            {"title": "Estreno", "artist": "Novel", "album": "Primero", "year": 2025},
        ])
        self.listen("Nueva", "Veterano", "Tarde", times=30)
        self.listen("Estreno", "Novel", "Primero", times=10)
        self.debut("Veterano", 1996)
        self.debut("Novel", 2025)
        age = self.wrapped()["music_age"]
        self.assertEqual(age["age"], 21)  # (30·28 + 10·0) / 40
        self.assertEqual(age["artists"][0]["debut"], 1996)

    def test_the_original_year_wins_over_a_reissue_and_corrects_a_late_debut(self):
        library_file(self.music, [{"title": "A", "artist": "Grupo", "album": "Clásico",
                                   "year": 2019, "original_year": 1975}])
        self.listen("A", "Grupo", "Clásico", times=20)
        self.debut("Grupo", 1980)
        age = self.wrapped()["music_age"]
        self.assertEqual((age["age"], age["release_year"], age["artists"][0]["debut"]), (0, 1975, 1975))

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
        self.listen("A", "X", "Y", times=5)
        self.assertEqual(self.wrapped()["status"]["key"], "estreno")
        self.listen("A", "X", "Y", times=60)
        self.assertIn(self.wrapped()["status"]["key"], ("fiel", "bucle"))
        for number in range(500):
            self.listen(f"T{number}", f"Artista {number}", f"D{number}")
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

        self.assertEqual(debuts.lookup("Nube", {debuts.release_key("Cielo")}, get), 2009)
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


if __name__ == "__main__":
    unittest.main()
