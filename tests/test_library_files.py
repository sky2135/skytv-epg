import copy
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_skytvplayer_catalog as catalog
import library_files as library

FIRST, SECOND, THIRD = "2026-12-24T10:00:00Z", "2026-12-25T10:00:00Z", "2026-12-26T10:00:00Z"


def movie(number, category="7", **facts):
    return {"id": str(number), "contentId": f"server_1:movie:{number}", "providerStreamId": str(number),
            "title": f"Film {number}", "category": {"id": category, "name": f"Movies {category}"},
            "adult": False, "language": "en", "languages": ["en"], "overview": "A film.", "popularity": 3.5,
            "cast": [], "castComplete": None, "firstSeenAt": FIRST, "status": "Released", **facts}


def show(number, episodes=1, **facts):
    return {"id": str(number), "contentId": f"server_1:series:{number}", "providerSeriesId": str(number),
            "title": f"Show {number}", "category": {"id": "9", "name": "Shows"}, "adult": False,
            "language": "hi", "languages": ["hi"], "availableEpisodeCount": episodes,
            "episodes": [{"id": str(n)} for n in range(episodes)], "episodeFiles": [], **facts}


class LibraryFilesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.movies = [movie(n) for n in range(450)] + [movie(n, "8") for n in range(1000, 1030)]
        self.shows = [show(n) for n in range(5)]

    def app(self, name, now, movies=None, shows=None):
        directory = self.root / name / "skytvplayer"
        directory.mkdir(parents=True)
        movies, shows = movies or self.movies, shows or self.shows
        entry = {"serverId": "server_1", "movieCount": len(movies), "seriesCount": len(shows),
                 "movies": catalog.write_dataset(directory, "server_1", "movie", movies, now),
                 "series": catalog.write_dataset(directory, "server_1", "series", shows, now)}
        catalog.atomic_json(directory / "index.json", {"generatedAt": now, "servers": [entry]})
        return directory

    def names(self, directory):
        return {path.name for path in (directory / "library").iterdir() if "manifest" not in path.name} - {"index.json"}

    def library(self, directory, kind="movies"):
        index = json.loads((directory / "library/index.json").read_text())
        manifest = catalog.read_artifact(directory / "library", index["generations"][0]["servers"][0][kind]["manifest"])
        return manifest, [catalog.read_artifact(directory / "library", ref) for ref in manifest["shards"]]

    def test_every_title_once_with_only_what_the_app_saves(self):
        directory = self.app("a", FIRST)
        library.publish(directory)
        library.validate(directory)
        manifest, files = self.library(directory)
        titles = [item for file in files for item in file["items"]]
        self.assertEqual({item["contentId"] for item in self.movies}, {item["contentId"] for item in titles})
        self.assertEqual(480, len(titles))
        self.assertTrue(all(len(file["items"]) <= library.MAX_TITLES and "generatedAt" not in file for file in files))
        self.assertTrue(all(len({item["category"]["id"] for item in file["items"]}) == 1 for file in files))
        self.assertNotIn("status", titles[0])
        self.assertIn("castComplete", titles[0])
        self.assertEqual(json.loads((directory / "index.json").read_text())["servers"][0]["movies"]["sha256"],
                         manifest["catalogueSha256"])
        self.assertNotIn("episodes", self.library(directory, "series")[1][0]["items"][0])

    def test_a_later_publish_with_the_same_titles_changes_no_file(self):
        first, second = self.app("a", FIRST), self.app("b", SECOND)
        library.publish(first)
        result = library.publish(second, first)
        self.assertEqual(self.names(first), self.names(second))
        self.assertEqual(2, result["newFiles"])  # The two manifests.
        library.validate(second)

    def test_one_changed_or_new_title_changes_one_file(self):
        first = self.app("a", FIRST)
        library.publish(first)
        for name, change in (("mark", lambda rows: rows[3].update(adult=True)),
                             ("new", lambda rows: rows.insert(0, movie(5000))),
                             ("gone", lambda rows: rows.pop(7))):
            with self.subTest(name):
                movies = copy.deepcopy(self.movies)
                change(movies)
                second = self.app(name, SECOND, movies)
                library.publish(second)
                self.assertEqual(1, len(self.names(second) - self.names(first)))

    def test_the_publish_before_stays_for_devices_still_reading_it_and_the_one_before_that_goes(self):
        first = self.app("a", FIRST)
        library.publish(first)
        changed = copy.deepcopy(self.movies)
        changed[0]["title"] = "Film nought"
        second = self.app("b", SECOND, changed)
        library.publish(second, first)
        library.validate(second)
        self.assertLessEqual(self.names(first), self.names(second))
        changed = copy.deepcopy(changed)
        changed[0]["title"] = "Film zero"
        third = self.app("c", THIRD, changed)
        library.publish(third, second)
        library.validate(third)
        self.assertEqual(1, len(self.names(first) - self.names(third)))
        self.assertEqual([THIRD, SECOND], [g["generatedAt"] for g in
                                           json.loads((third / "library/index.json").read_text())["generations"]])

    def test_a_snapshot_without_the_files_is_valid_and_a_first_publish_needs_none_before(self):
        first, second = self.app("a", FIRST), self.app("b", SECOND)
        library.validate(first)
        self.assertEqual(1, library.publish(second, first)["generations"])

    def test_wrong_files_are_refused(self):
        def damaged(name, spoil):
            directory = self.app(name, FIRST)
            library.publish(directory)
            spoil(directory)
            with self.subTest(name), redirect_stderr(io.StringIO()):
                self.assertEqual(1, library.main(["validate", "--app-dir", str(directory)]))

        def drop(directory):
            (directory / "library" / sorted(self.names(directory))[0]).unlink()

        def alter(directory):
            path = directory / "library" / sorted(self.names(directory))[0]
            path.write_bytes(path.read_bytes() + b" ")

        damaged("missing", drop)
        damaged("altered", alter)
        damaged("stray", lambda directory: (directory / "library/old.json").write_text("{}"))
        damaged("no-index", lambda directory: (directory / "library/index.json").unlink())
        # An adult mark in the lists that the library does not have.
        directory = self.app("mark", FIRST)
        library.publish(directory)
        movies = copy.deepcopy(self.movies)
        movies[1]["adult"] = True
        other = self.app("marked", FIRST, movies)
        library.publish(other)
        for path in (directory / "library").iterdir():
            path.unlink()
        for path in (other / "library").iterdir():
            (directory / "library" / path.name).write_bytes(path.read_bytes())
        with self.assertRaises(library.LibraryError):
            library.validate(directory)

    def test_publishing_stops_when_the_site_has_no_room(self):
        directory, limit = self.app("a", FIRST), library.MAX_COMPONENT_BYTES
        self.addCleanup(setattr, library, "MAX_COMPONENT_BYTES", limit)
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(0, library.main(["publish", "--app-dir", str(directory)]))
            library.MAX_COMPONENT_BYTES = 10
            self.assertEqual(1, library.main(["publish", "--app-dir", str(directory)]))


if __name__ == "__main__":
    unittest.main()
