"""A title that waits for a new lookup keeps what the last publish knew of it."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for source in (ROOT / "scripts", ROOT / "tests"):
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))

import build_skytvplayer_catalog as app  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from vod_last_publish import Waiting, keep  # noqa: E402
from test_skytvplayer_parallel_metadata import Sessions  # noqa: E402

DAYS = ["2026-12-24T09:47:00Z", "2026-12-25T09:47:00Z", "2026-12-26T09:47:00Z"]
PICTURE = "https://image.tmdb.org/t/p/w500/{}.jpg"


def film(number, *, status="matched_search", title=None, **changes):
    return {"contentId": f"server_1:movie:{number}", "title": title or f"Film{number} (2026)", "metadataMatch": status,
            "tmdbId": str(number), "artwork": {"posterUrl": PICTURE.format(number), "backdropUrl": None},
            "overview": f"About {number}", "originalTitle": f"Film{number}", "originalLanguage": "en",
            "releaseDate": "2026-01-02", "genres": ["drama"], "cast": [], "directors": [], "adult": False, **changes}


class KeepTests(unittest.TestCase):
    def kept(self, published, title="Film7 (2026)", pictures=(), **waiting):
        return keep({"server_1:movie:7": Waiting(title, **waiting)}, [published], dict(pictures)).get("server_1:movie:7")

    def test_the_same_number_and_name_keep_the_details(self):
        known = self.kept(film(7, service={"primary": "netflix", "source": "tmdb_watch_provider", "ids": ["netflix"]}))
        self.assertEqual(("7", "matched_search", PICTURE.format(7), "About 7", ["drama"], "2026-01-02"), tuple(
            known[field] for field in ("tmdbId", "matchStatus", "posterUrl", "overview", "genres", "releaseDate")))

    def test_another_name_under_the_number_is_another_title(self):
        self.assertIsNone(self.kept(film(7), title="Other Film (2026)"))

    def test_an_id_or_a_picture_of_another_work_ends_it(self):
        self.assertIsNone(self.kept(film(7), tmdb_id="8"))
        self.assertEqual("7", self.kept(film(7), tmdb_id="7")["tmdbId"])
        self.assertIsNone(self.kept(film(7), picture="/new.jpg", pictures={"/new.jpg": {"8"}}))
        self.assertEqual("7", self.kept(film(7), picture="/new.jpg", pictures={"/new.jpg": {"7", "8"}})["tmdbId"])
        self.assertEqual("7", self.kept(film(7), picture="/unknown.jpg", pictures={"/new.jpg": {"8"}})["tmdbId"])

    def test_a_title_nobody_had_identified_gives_nothing(self):
        self.assertIsNone(self.kept(film(7, status="unavailable", tmdbId=None)))
        self.assertIsNone(self.kept(film(7, status="reviewed_correction")))

    def test_a_lookup_decides_unless_only_the_picture_had_identified_the_title(self):
        self.assertIsNone(self.kept(film(7), looked_up=True))
        self.assertEqual("7", self.kept(film(7, status="matched_poster"), looked_up=True)["tmdbId"])

    def test_a_service_that_is_not_known_any_more_is_left_out(self):
        self.assertIsNone(self.kept(film(7, service={"primary": "gone", "source": "x", "ids": ["gone"]}))["service"])


class BuildTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def source(self, pictures=True):
        return {"get_vod_categories": [{"category_id": "10", "category_name": "English Movies"}],
                "get_vod_streams": [{"stream_id": n, "name": f"Film{n} (2026)", "tmdb_id": n, "category_id": "10",
                                     "stream_icon": f"https://image.tmdb.org/t/p/w600_and_h900_bestv2/own{n}.jpg"
                                     if pictures else ""} for n in (101, 102, 103)],
                "get_series_categories": [], "get_series": [], "vod_details": {}, "series_details": {}}

    def build(self, day, source, *, requests, last=None):
        """One day's build: (every published movie by number, what the build looked up)."""
        sessions = Sessions(posters={n: f"/tmdb{n}.jpg" for n in (101, 102, 103)})
        client = tmdb.TmdbClient(self.root / "cache" / "tmdb", token="test-token", max_requests=0,
                                 session=sessions.factory(), now=1_800_000_000 + day)
        client.trending = lambda _kind: {}
        client.max_requests = requests
        self.addCleanup(client.close)
        output = self.root / f"day{day}"
        pacing, app._PacedTmdbSession = app._PacedTmdbSession, sessions.factory
        try:
            app.build(output, self.root / "cache", [("server_1", source, None)], client, DAYS[day],
                      tmdb_workers=3, last_publish=self.root / f"day{last}" if last is not None else None)
        finally:
            app._PacedTmdbSession = pacing
        return {item["id"]: item for item in app.published_titles(output, {"server_1"})}, len(sessions.calls)

    def forget_notes(self):
        """The first builds after a new kind of note have none yet."""
        path = self.root / "cache" / "server_1_inventory.json"
        state = app.load_state(path)
        for record in state["items"].values():
            record.pop("knownId", None)
        app.atomic_json(path, state)

    def test_a_night_in_which_the_pictures_move(self):
        first, calls = self.build(0, self.source(), requests=12)
        self.assertEqual(3, calls)
        self.assertEqual({"matched_id"}, {item["metadataMatch"] for item in first.values()})
        self.forget_notes()
        moved = self.source(pictures=False)

        alone, _calls = self.build(1, copy.deepcopy(moved), requests=0)
        self.assertEqual({None}, {item["artwork"]["posterUrl"] for item in alone.values()})

        self.forget_notes()
        kept, calls = self.build(1, copy.deepcopy(moved), requests=0, last=0)
        self.assertEqual(0, calls)
        same = ("title", "tmdbId", "artwork", "overview", "genres", "releaseDate", "language", "metadataMatch", "adult")
        for number, item in first.items():
            self.assertEqual({key: item[key] for key in same}, {key: kept[number][key] for key in same})

        # The title's own lookup comes later and takes its place.
        later, calls = self.build(2, copy.deepcopy(moved), requests=12, last=1)
        self.assertEqual(3, calls)
        self.assertEqual({"matched_id"}, {item["metadataMatch"] for item in later.values()})

    def test_only_what_is_stored_for_this_very_title_can_refuse_the_last_publish(self):
        self.build(0, self.source(), requests=12)
        self.forget_notes()
        # An old note for the bare ID describes another film. It refuses the title once its picture has moved.
        other = dict(tmdb._empty("101", "matched_id"), originalTitle="Another Film", releaseDate="1999-01-01")
        client = tmdb.TmdbClient(self.root / "cache" / "tmdb", now=1_800_000_000)
        client._write_cache("movie:id:101", other, 60)
        client.close()
        kept, _calls = self.build(1, self.source(pictures=False), requests=0, last=0)
        self.assertEqual("https://image.tmdb.org/t/p/w500/tmdb101.jpg", kept["101"]["artwork"]["posterUrl"])

        # The title comes as it was looked up, and what is stored for it does not hold any more.
        for path in client.cache_dir.glob("*.json"):
            entry = app.vod._read_bounded_json(path, 1_000_000, "note")
            if "identity" in entry["data"]:
                entry["data"]["identity"]["originalTitle"] = "another film"
                app.atomic_json(path, entry)
        refused, _calls = self.build(2, self.source(), requests=0, last=0)
        self.assertEqual({None}, {item["artwork"]["posterUrl"] for item in refused.values()})

    def test_a_last_publish_that_is_not_there_changes_nothing(self):
        got, calls = self.build(0, self.source(), requests=12, last=2)
        self.assertEqual((3, 3), (len(got), calls))


if __name__ == "__main__":
    unittest.main()
