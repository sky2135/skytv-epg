import copy
import io
from contextlib import redirect_stdout
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for source in (ROOT / "scripts", ROOT / "tests"):
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))

import build_skytvplayer_catalog as catalog
import check_vod_losses as check
from test_library_files import FIRST, SECOND, movie, show


class VodLossesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.movies = [movie(n, artwork={"posterUrl": f"https://image.tmdb.org/t/p/w500/{n}.jpg"}) for n in range(1000)]
        self.shows = [show(n, artwork={"posterUrl": f"https://image.tmdb.org/t/p/w500/s{n}.jpg"}) for n in range(5)]

    def app(self, name, now, movies, shows=None):
        directory = self.root / name
        directory.mkdir()
        shows = shows or self.shows
        catalog.atomic_json(directory / "index.json", {"generatedAt": now, "servers": [{
            "serverId": "server_1", "movies": catalog.write_dataset(directory, "server_1", "movie", movies, now),
            "series": catalog.write_dataset(directory, "server_1", "series", shows, now)}]})
        return directory

    def check(self, movies, before=None):
        said = io.StringIO()
        with redirect_stdout(said):
            code = check.main(["--app-dir", str(self.app("new", SECOND, movies)),
                               "--previous-app-dir", str(before or self.app("old", FIRST, self.movies))])
        return code, said.getvalue()

    def without_pictures(self, count):
        movies = copy.deepcopy(self.movies)
        for item in movies[:count]:
            item["artwork"]["posterUrl"] = None
        return movies

    def test_a_night_without_pictures_is_not_published(self):
        code, said = self.check(self.without_pictures(500))
        self.assertEqual(1, code)
        self.assertIn("::error::server_1 would lose the pictures of 500 movies.", said)

    def test_a_few_lost_pictures_are_published(self):
        code, said = self.check(self.without_pictures(40))
        self.assertEqual(0, code)
        self.assertIn("server_1 movies: 40 of 1,000 titles lost their picture.", said)

    def test_another_list_under_the_same_numbers_is_no_loss(self):
        movies = [dict(item, title="Other " + item["title"]) for item in self.without_pictures(1000)]
        code, said = self.check(movies)
        self.assertEqual(0, code)
        self.assertIn("server_1 movies: 0 of 0 titles", said)

    def test_new_titles_without_a_picture_are_no_loss(self):
        self.assertEqual(0, self.check(self.movies + [movie(n) for n in range(5000, 7000)])[0])

    def test_the_first_publish_has_nothing_to_compare_with(self):
        self.assertEqual(0, self.check(self.without_pictures(1000), self.root / "nothing")[0])


if __name__ == "__main__":
    unittest.main()
