import json
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for source in (ROOT / "scripts", ROOT / "tests"):
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))

import build_skytvplayer_catalog as catalog
import library_files as library
import title_lists as lists
from test_library_files import FIRST, SECOND, movie, show

POSTER = "https://image.tmdb.org/t/p/w500/abc.jpg"


class TitleListTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.movies = [
            movie(1, title="Dune: Part Two (2024) 4K", releaseDate="2024-02-27", artwork={"posterUrl": POSTER, "backdropUrl": None},
                  containerExtension="mkv", rating=8.1, popularity=123.456, languages=["en", "fr"], tmdbId="693134",
                  addedAt="2024-05-01T00:00:10Z", originalLanguage="en"),
            movie(2, "8", adult=True, popularity=0.82051),
            {**movie(3, adult=None, languages=[], popularity=None), "category": {"id": None, "name": None}},
        ] + [movie(n) for n in range(10, 600)]
        self.shows = [show(n) for n in range(5)]

    def app(self, name, now=FIRST, movies=None, servers=("server_1",)):
        directory = self.root / name / "skytvplayer"
        directory.mkdir(parents=True)
        entries = [{"serverId": server, "movies": catalog.write_dataset(directory, server, "movie", movies or self.movies, now),
                    "series": catalog.write_dataset(directory, server, "series", self.shows, now)} for server in servers]
        catalog.atomic_json(directory / "index.json", {"generatedAt": now, "servers": entries})
        return directory

    def index(self, directory):
        return json.loads((directory / lists.DIRECTORY / "index.json").read_text())

    def files(self, directory, kind="movies"):
        folder = directory / lists.DIRECTORY
        return [catalog.read_artifact(folder, file) for file in self.index(directory)["servers"][0][kind]["files"]]

    def titles(self, directory, kind="movies"):
        found = {}
        for file in self.files(directory, kind):
            for row in file["items"]:
                title = dict(zip(file["fields"], row, strict=True))
                title["category"] = file["categories"][title["category"]]
                self.assertNotIn(title["id"], found)
                found[title["id"]] = title
        return found

    def test_every_title_once_with_what_finding_it_takes(self):
        directory = self.app("a")
        before = {path.name: path.read_bytes() for path in directory.iterdir()}
        counts = lists.publish(directory)
        self.assertEqual({"titles": 598, "files": 2}, {key: counts[key] for key in ("titles", "files")})
        titles = self.titles(directory)
        self.assertEqual({item["id"] for item in self.movies}, set(titles))
        self.assertEqual({
            "id": "1", "title": "Dune: Part Two (2024) 4K", "year": "2024", "category": ["7", "Movies 7"], "adult": 0,
            "poster": POSTER, "extension": "mkv", "rating": 8.1, "popularity": 123, "shard": titles["1"]["shard"],
            "languages": "en,fr", "tmdbId": 693134, "addedAt": 1714521610, "originalLanguage": "en"}, titles["1"])
        self.assertEqual((1, ["8", "Movies 8"], 0.821), tuple(titles["2"][key] for key in ("adult", "category", "popularity")))
        # What nobody knows is empty and never looks like an answer.
        self.assertEqual((2, ["", ""], 0, "", "", "", 0, 0), tuple(titles["3"][key] for key in (
            "adult", "category", "popularity", "languages", "year", "poster", "tmdbId", "addedAt")))
        self.assertEqual({"0", "1", "2", "3", "4"}, set(self.titles(directory, "series")))
        # The place of each title's ordinary file, where its story and its episodes stand.
        shards = catalog.read_artifact(directory, json.loads(before["index.json"])["servers"][0]["movies"])["shards"]
        self.assertGreater(len(shards), 1)
        for number, shard in enumerate(shards):
            for item in catalog.read_artifact(directory, shard)["items"]:
                self.assertEqual(number, titles[item["id"]]["shard"])
        # The ordinary files and their index stay as they are.
        self.assertEqual(before, {path.name: path.read_bytes() for path in directory.iterdir() if path.is_file()})

    def test_long_lists_are_cut_and_a_list_without_a_change_keeps_its_name(self):
        first, second = self.app("a"), self.app("b", SECOND)
        with mock.patch.object(lists, "MAX_TITLES", 250):
            lists.publish(first)
            lists.publish(second)
        files = self.index(first)["servers"][0]["movies"]["files"]
        self.assertEqual([250, 250, 93], [file["recordCount"] for file in files])
        self.assertEqual(files, self.index(second)["servers"][0]["movies"]["files"])
        self.assertEqual((FIRST, SECOND), (self.index(first)["generatedAt"], self.index(second)["generatedAt"]))

    def test_each_server_has_its_own_lists(self):
        directory = self.app("a", servers=("server_1", "server_2"))
        lists.publish(directory)
        self.assertEqual(["server_1", "server_2"], [server["serverId"] for server in self.index(directory)["servers"]])
        lists.validate(directory)

    def test_the_build_that_makes_the_lists_compares_every_title(self):
        directory = self.app("a")
        lists.publish(directory)
        folder = directory / lists.DIRECTORY

        def another_title(file):
            file["items"][0][1] = "Another film"

        def an_adult_title_without_its_mark(file):
            next(row for row in file["items"] if row[4] == 1)[4] = 0

        def another_folder(file):
            file["categories"][0][1] = "Another folder"

        for change in (another_title, an_adult_title_without_its_mark, another_folder):
            index = self.index(directory)
            entry = index["servers"][0]["movies"]
            file = catalog.read_artifact(folder, entry["files"][0])
            change(file)
            old = folder / entry["files"][0]["file"]
            entry["files"][0] = catalog.write_artifact(folder, "server_1_movies_0", file, count=len(file["items"]))
            old.unlink()
            catalog.atomic_json(folder / "index.json", index)
            with self.assertRaisesRegex(lists.TitleListError, "differs from the ordinary"):
                lists.validate(directory)
            # Beside the live guide it only has to be whole: today's rules may be others than those that made it.
            lists.validate(directory, published=True)
            lists.publish(directory)

    def test_damaged_lists_are_refused_also_beside_the_live_guide(self):
        directory = self.app("a")
        folder = directory / lists.DIRECTORY

        def lose_a_title():
            index = self.index(directory)
            entry = index["servers"][0]["movies"]
            file = catalog.read_artifact(folder, entry["files"][0])
            file["items"].pop()
            (folder / entry["files"][0]["file"]).unlink()
            entry["files"][0] = catalog.write_artifact(folder, "server_1_movies_0", file, count=len(file["items"]))
            entry["recordCount"] -= 1
            catalog.atomic_json(folder / "index.json", index)

        def of_another_publish():
            index = self.index(directory)
            index["servers"][0]["movies"]["catalogueSha256"] = "0" * 64
            catalog.atomic_json(folder / "index.json", index)

        for damage in (lose_a_title, of_another_publish,
                       lambda: (folder / "one_more.json").write_text("{}"),
                       lambda: next(folder.glob("*_series_*")).unlink(),
                       lambda: next(folder.glob("*_series_*")).write_bytes(b"damaged")):
            lists.publish(directory)
            lists.validate(directory, published=True)
            damage()
            for published in (False, True):
                with self.assertRaises((lists.TitleListError, catalog.vod.CatalogBuildError)):
                    lists.validate(directory, published=published)

    def test_the_feed_is_optional_and_never_stays_half_written(self):
        directory = self.app("a")
        lists.validate(directory)
        with mock.patch.object(library, "MAX_COMPONENT_BYTES", 1000):
            with self.assertRaisesRegex(lists.TitleListError, "no room"):
                lists.publish(directory)
        self.assertFalse((directory / lists.DIRECTORY).exists())
        lists.validate(directory)

    def test_the_command_says_whether_it_worked(self):
        directory = self.app("a")
        with redirect_stdout(io.StringIO()) as said, redirect_stderr(io.StringIO()) as wrong:
            self.assertEqual(0, lists.main(["publish", "--app-dir", str(directory)]))
            self.assertEqual(0, lists.main(["validate", "--app-dir", str(directory), "--published"]))
            (directory / lists.DIRECTORY / "index.json").write_text("{}")
            self.assertEqual(1, lists.main(["validate", "--app-dir", str(directory)]))
        self.assertIn('"titles": 598', said.getvalue())
        self.assertIn("not valid", wrong.getvalue())


if __name__ == "__main__":
    unittest.main()
