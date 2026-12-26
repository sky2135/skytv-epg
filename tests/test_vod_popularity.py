"""The order "Popular" goes by TMDB's numbers of today, not by those of the day a title was looked up."""
from __future__ import annotations

from contextlib import redirect_stdout
import gzip
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / "scripts", ROOT / "tests"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import build_skytvplayer_catalog as app  # noqa: E402
import library_files  # noqa: E402
from test_skytvplayer_catalog import NOW, FakeTmdbClient, app_source  # noqa: E402
import vod_popularity  # noqa: E402


def packed(**numbers: float) -> bytes:
    """A file as TMDB writes it. The names of others stand in it, too."""
    lines = [{"adult": False, "id": int(name[1:]), "original_title": 'A "id":5, trap', "popularity": value, "video": False}
             for name, value in numbers.items()]
    return gzip.compress(b"".join(json.dumps(line, separators=(",", ":")).encode() + b"\n" for line in lines))


class Site:
    """Stands for ``requests``: the files that are there, and what was asked for."""

    def __init__(self, **files: bytes | Exception):
        self.files, self.asked = {name + ".json.gz": content for name, content in files.items()}, []

    def get(self, url: str, **options):
        assert url.startswith(vod_popularity.EXPORTS) and not options["allow_redirects"]
        assert options["headers"] == {"User-Agent": "guide-builder/1.0"}
        name = url.rpartition("/")[2]
        self.asked.append(name)
        content = self.files.get(name)
        if isinstance(content, Exception):
            raise content
        answer = mock.MagicMock(status_code=200 if content is not None else 403)
        answer.__enter__.return_value = answer
        answer.iter_content.return_value = [content[:20], content[20:]] if content else []
        return answer


def titles(*rows: tuple[str | None, float | None]) -> list[dict]:
    return [{"tmdbId": tmdb_id, "popularity": popularity} for tmdb_id, popularity in rows]


class TodayTests(unittest.TestCase):
    def marked(self, site: Site, items: list[dict], kind: str = "series") -> list[float | None]:
        with redirect_stdout(io.StringIO()) as said:
            self.count = vod_popularity.Today("2026-12-26", site).mark(kind, items)
        self.said = said.getvalue()
        return [item.get("popularNow") for item in items]

    def test_every_copy_of_a_title_gets_the_number_of_today(self):
        site = Site(tv_series_ids_12_26_2026=packed(t224377=519.3417, t5=1.04, t7=88))
        items = titles(("224377", 71.9), ("224377", 519.3), ("5", 3.0), (None, None), ("7", None))
        self.assertEqual([519.3, 519.3, 1.0, None, None], self.marked(site, items))
        self.assertEqual(3, self.count)
        self.assertEqual([71.9, 519.3, 3.0, None, None], [item["popularity"] for item in items])  # the old ones stay
        self.assertEqual([519.3, 519.3, 1.0, 0, 0], [vod_popularity.of(item) for item in items])
        self.assertEqual(3.5, vod_popularity.of({"popularity": 3.5}))
        self.assertEqual(0, vod_popularity.of({"popularity": 3.5, "popularNow": 0.0}))

    def test_the_file_of_an_earlier_day_does_when_todays_is_missing(self):
        site = Site(movie_ids_12_26_2026=requests.ConnectionError("private"), movie_ids_12_24_2026=packed(t5=2.5))
        self.assertEqual([2.5], self.marked(site, titles(("5", 9.0)), "movie"))
        self.assertEqual(["movie_ids_12_26_2026.json.gz", "movie_ids_12_25_2026.json.gz", "movie_ids_12_24_2026.json.gz"], site.asked)
        self.assertNotIn("private", self.said)

    def test_the_file_is_fetched_once_for_all_servers_and_only_when_a_title_needs_it(self):
        site = Site(tv_series_ids_12_26_2026=packed(t5=2.5, t6=1.5))
        today = vod_popularity.Today("2026-12-26", site)
        with redirect_stdout(io.StringIO()):
            self.assertEqual(0, today.mark("series", titles((None, None))))
            self.assertEqual([], site.asked)
            self.assertEqual([1, 1, 0], [today.mark("series", titles((number, 1.0))) for number in ("5", "6", "7")])
        self.assertEqual(1, len(site.asked))

    def test_without_a_whole_file_the_old_numbers_stay(self):
        whole = packed(t5=2.5, t6=1.5)
        odd = gzip.compress(b'{"id":5,"popularity":"2.5"}\n{"id":6}\n')
        for content in (None, b"no file", whole[:-12], gzip.compress(b'{"id":5,'), odd, packed(t6=1.5), packed(t5=-1.0)):
            site = Site(**({} if content is None else {"tv_series_ids_12_26_2026": content}))
            self.assertEqual([None], self.marked(site, titles(("5", 9.0))), content)
            self.assertEqual(0, self.count)
            self.assertIn("the lists go by the old popularity", self.said)

    def test_a_file_that_is_too_long_is_not_read(self):
        site = Site(tv_series_ids_12_26_2026=packed(t5=2.5))
        for limit in ("MAX_PACKED_BYTES", "MAX_BYTES"):
            with mock.patch.object(vod_popularity, limit, 30):
                self.assertEqual([None], self.marked(site, titles(("5", 9.0))))


class OrderTests(unittest.TestCase):
    def test_the_list_of_the_app(self):
        items = [{"tmdbId": number, "popularNow": value} for number, value in
                 (("12", 100.0), ("9", 100.2), ("9", 100.2), ("278", 519.3), ("5", 1.0), ("6", 0.9), ("7", 9e5))]
        items += [{"tmdbId": None}, {"tmdbId": "8", "popularity": 77.0}]
        self.assertEqual("1023:7;722:278;533:9,3;80:5", library_files.popular(items))
        self.assertEqual("", library_files.popular([{"tmdbId": "8", "popularity": 77.0}]))

    def test_a_build_puts_todays_titles_first(self):
        """On the old numbers the film 104 leads with 100 before 98765 with 25."""
        def built(site: Site | None) -> tuple[dict, dict, dict]:
            with tempfile.TemporaryDirectory() as folder, redirect_stdout(io.StringIO()), \
                    mock.patch.object(vod_popularity.Today.__init__, "__defaults__", (site,)):
                output = Path(folder) / "skytvplayer"
                index = app.build(output, Path(folder) / "cache", [("server_1", app_source(), None)], FakeTmdbClient(), NOW,
                                  popular_today=site is not None)
                library_files.publish(output)
                index = json.loads((output / "index.json").read_text())
                server = index["servers"][0]
                items = {item["id"]: item for reference in app.read_artifact(output, server["movies"])["shards"]
                         for item in app.read_artifact(output, reference)["items"]}
                return (app.read_artifact(output, server["home"]), items,
                        app.read_artifact(output / "library", server["library"]["movies"]))

        site = Site(movie_ids_10_16_2026=packed(t98765=640.0, t104=3.0), tv_series_ids_10_16_2026=packed(t45678=1.0, t202=2.0, t204=3.0))
        for given, first, text in ((site, "98765", "746:98765;160:104"), (None, "104", "")):
            home, items, manifest = built(given)
            featured = next(row for row in home["movieRows"] if row["id"] == "featured")["itemIds"]
            self.assertEqual(first, items[featured[0].rpartition(":")[2]]["tmdbId"])
            self.assertEqual(text, manifest["popular"])
            self.assertEqual({"98765": 25, "104": 100}, {item["tmdbId"]: item["popularity"] for item in items.values()
                                                         if item["tmdbId"] in {"98765", "104"}})
        self.assertEqual(["movie_ids_10_16_2026.json.gz", "tv_series_ids_10_16_2026.json.gz"], site.asked)

    def test_the_title_build_asks_for_it(self):
        self.assertIn(" --popular-today\n", (ROOT / ".github/workflows/vod.yml").read_text())


if __name__ == "__main__":
    unittest.main()
