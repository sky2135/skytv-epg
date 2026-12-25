import copy
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for source in (ROOT / "scripts", ROOT / "tests"):
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))

import app_catalog_closure as closure
import build_skytvplayer_catalog as catalog
import library_files as library
from test_skytvplayer_catalog import FakeTmdbClient, LATER, NOW, app_source

FIRST, SECOND, THIRD = "2026-12-24T10:00:00Z", "2026-12-25T10:00:00Z", "2026-12-26T10:00:00Z"


def movie(number, category="7", **facts):
    return {"id": str(number), "contentId": f"server_1:movie:{number}", "providerStreamId": str(number),
            "title": f"Film {number}", "category": {"id": category, "name": f"Movies {category}"},
            "adult": False, "language": "en", "languages": ["en"], "overview": "A film.", "popularity": 3.5,
            "cast": [], "castComplete": None, "runtimeMinutes": 90, "firstSeenAt": FIRST, "status": "Released", **facts}


def show(number, episodes=1, **facts):
    return {"id": str(number), "contentId": f"server_1:series:{number}", "providerSeriesId": str(number),
            "title": f"Show {number}", "category": {"id": "9", "name": "Shows"}, "adult": False,
            "language": "hi", "languages": ["hi"], "availableEpisodeCount": episodes, "seasonCount": 1,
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

    def entry(self, directory):
        return json.loads((directory / "index.json").read_text())["servers"][0]

    def names(self, directory):
        return {path.name for path in (directory / "library").iterdir() if "manifest" not in path.name}

    def manifest(self, directory, kind="movies"):
        return catalog.read_artifact(directory / "library", self.entry(directory)["library"][kind])

    def files(self, directory, kind="movies"):
        return [catalog.read_artifact(directory / "library", ref) for ref in self.manifest(directory, kind)["shards"]]

    def test_every_title_once_with_only_what_the_apps_save(self):
        directory = self.app("a", FIRST)
        library.publish(directory)
        library.validate(directory)
        files = self.files(directory)
        titles = [item for file in files for item in file["items"]]
        self.assertEqual({item["contentId"] for item in self.movies}, {item["contentId"] for item in titles})
        self.assertEqual(480, len(titles))
        self.assertTrue(all(len(file["items"]) <= library.MAX_TITLES and "generatedAt" not in file for file in files))
        self.assertTrue(all(len({item["category"]["id"] for item in file["items"]}) == 1 for file in files))
        self.assertNotIn("status", titles[0])
        self.assertIn("castComplete", titles[0])
        self.assertEqual(self.entry(directory)["movies"]["sha256"], self.manifest(directory)["catalogueSha256"])
        self.assertEqual(FIRST, self.manifest(directory)["generatedAt"])
        self.assertNotIn("episodes", self.files(directory, "series")[0]["items"][0])

    def test_the_ordinary_files_and_their_entries_stay_as_they_are(self):
        directory = self.app("a", FIRST)
        before = {path.name: path.read_bytes() for path in directory.iterdir()}
        library.publish(directory)
        after = {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file()}
        index = json.loads(after["index.json"])
        del index["servers"][0]["library"]
        self.assertEqual({**before, "index.json": None}, {**after, "index.json": None})
        self.assertEqual(json.loads(before["index.json"]), index)

    def test_a_later_publish_with_the_same_titles_changes_no_file(self):
        first, second = self.app("a", FIRST), self.app("b", SECOND)
        library.publish(first)
        result = library.publish(second, first)
        self.assertEqual(self.names(first), self.names(second))
        self.assertEqual(2, result["newFiles"])  # The two manifests.
        library.validate(second)

    def test_one_changed_new_or_removed_title_changes_one_file(self):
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

    def test_the_publish_before_stays_for_a_device_still_reading_it_and_the_one_before_that_goes(self):
        first = self.app("a", FIRST)
        library.publish(first)
        changed = copy.deepcopy(self.movies)
        changed[0]["title"] = "Film nought"
        second = self.app("b", SECOND, changed)
        library.publish(second, first)
        library.validate(second)
        self.assertLessEqual(self.names(first), self.names(second))
        self.assertEqual(self.entry(first)["library"], self.entry(second)["library"]["previous"])
        changed = copy.deepcopy(changed)
        changed[0]["title"] = "Film zero"
        third = self.app("c", THIRD, changed)
        library.publish(third, second)
        library.validate(third)
        self.assertEqual(1, len(self.names(first) - self.names(third)))
        self.assertNotIn("previous", self.entry(third)["library"]["previous"])

    def test_publishing_the_same_catalogue_again_keeps_the_one_before_it(self):
        first, second = self.app("a", FIRST), self.app("b", SECOND)
        library.publish(first)
        library.publish(second, first)
        again = self.app("again", SECOND)
        library.publish(again, second)
        self.assertEqual(self.entry(second)["library"], self.entry(again)["library"])

    def test_a_snapshot_without_the_files_is_valid_and_a_first_publish_needs_none_before(self):
        first, second = self.app("a", FIRST), self.app("b", SECOND)
        library.validate(first)
        library.publish(second, first)
        self.assertNotIn("previous", self.entry(second)["library"])

    def test_a_damaged_publish_before_does_not_cost_this_one(self):
        first, second = self.app("a", FIRST), self.app("b", SECOND, self.movies[1:])
        library.publish(first)
        (first / "library" / self.entry(first)["library"]["movies"]["file"]).unlink()
        with redirect_stdout(io.StringIO()):
            library.publish(second, first)
        library.validate(second)
        self.assertNotIn("previous", self.entry(second)["library"])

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

        def unnamed(directory):
            index = json.loads((directory / "index.json").read_text())
            del index["servers"][0]["library"]
            catalog.atomic_json(directory / "index.json", index)

        damaged("missing", drop)
        damaged("altered", alter)
        damaged("stray", lambda directory: (directory / "library/old.json").write_text("{}"))
        damaged("unnamed", unnamed)

    def test_an_adult_mark_that_the_library_lacks_is_refused(self):
        movies = copy.deepcopy(self.movies)
        movies[1]["adult"] = True
        directory, marked = self.app("a", FIRST), self.app("marked", FIRST, movies)
        library.publish(directory)
        # The lists of the marked publish beside the library of the other.
        for path in (directory / "library").iterdir():
            (marked / "library").mkdir(exist_ok=True)
            (marked / "library" / path.name).write_bytes(path.read_bytes())
        index = json.loads((marked / "index.json").read_text())
        index["servers"][0]["library"] = self.entry(directory)["library"]
        for kind in library.KINDS:
            manifest = catalog.read_artifact(marked / "library", index["servers"][0]["library"][kind])
            manifest["catalogueSha256"] = index["servers"][0][kind]["sha256"]
            (marked / "library" / index["servers"][0]["library"][kind]["file"]).unlink()
            index["servers"][0]["library"][kind] = catalog.write_artifact(
                marked / "library", f"server_1_{kind}_manifest", manifest, count=len(manifest["shards"]))
        with self.assertRaisesRegex(library.LibraryError, "differs from the catalogue"):
            library.validate(marked, index)

    def test_the_publish_after_one_with_a_library_still_keeps_and_checks_both_catalogues(self):
        old, new = self.root / "old/skytvplayer", self.root / "new/skytvplayer"
        for output, now in ((old, NOW), (new, LATER)):
            catalog.build(output, output.parent / "private", [("server_1", app_source(), None)], FakeTmdbClient(), now)
        library.publish(old)
        kept = closure.retain_app_closures(new, old, expected_servers=("server_1",))
        self.assertGreater(kept["copiedFiles"], 0)
        library.publish(new, old)
        library.validate(new)
        self.assertIn("previous", self.entry(new)["library"])
        closure.collect_app_closure(new, expected_servers=("server_1",))
        catalog.validate(new, expected_servers=("server_1",))

    def test_a_publish_that_fails_leaves_the_index_and_no_files(self):
        directory, limit = self.app("a", FIRST), library.MAX_COMPONENT_BYTES
        before = (directory / "index.json").read_bytes()
        self.addCleanup(setattr, library, "MAX_COMPONENT_BYTES", limit)
        library.MAX_COMPONENT_BYTES = 10
        with redirect_stderr(io.StringIO()):
            self.assertEqual(1, library.main(["publish", "--app-dir", str(directory)]))
        self.assertEqual(before, (directory / "index.json").read_bytes())
        self.assertFalse((directory / "library").exists())
        library.validate(directory)


if __name__ == "__main__":
    unittest.main()
