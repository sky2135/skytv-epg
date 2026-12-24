"""A movie is dated by the first day viewers of any country could watch it."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / "scripts", ROOT / "tests"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import build_skytvplayer_catalog as app  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_skytvplayer_catalog import FakeTmdbClient, app_source  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession  # noqa: E402


NOW = "2026-12-24T17:00:00Z"
CINEMA, DIGITAL, DISC, TV, PREMIERE = 3, 4, 5, 6, 1


def release_list(identifier, *releases):
    """A /movie/{id}/release_dates answer from (country, day, type, note) rows."""
    countries = {}
    for country, day, kind, note in releases:
        countries.setdefault(country, []).append(
            {"release_date": day + "T00:00:00.000Z", "type": kind, "note": note})
    return {"id": identifier, "results": [
        {"iso_3166_1": country, "release_dates": rows} for country, rows in countries.items()]}


# "Melt My Heart This Christmas (2025)" as TMDB listed it on 24 December 2026,
# when it led New releases. TMDB dates it 2026-12-24, its only cinema release.
MELT_MY_HEART = release_list(
    1547917, ("SE", "2025-11-11", TV, "TV8"), ("FR", "2025-11-18", PREMIERE, "TF1"),
    ("US", "2025-11-23", TV, "Hallmark"), ("CA", "2025-12-10", TV, "Noovo"),
    ("BE", "2026-12-14", TV, "RTL TVi"), ("UA", "2026-12-24", CINEMA, ""))
MELT_MY_HEART_DAYS = {"SE": "2025-11-11", "US": "2025-11-23", "CA": "2025-12-10",
                      "BE": "2026-12-14", "UA": "2026-12-24"}


class FirstPublicDayTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def client(self, *answers, now=1_800_000_000, **options):
        return tmdb.TmdbClient(self.root, token="read-token-secret", session=FakeSession(*answers), now=now, **options)

    def test_each_country_counts_from_its_first_public_release(self):
        client = self.client(FakeResponse(MELT_MY_HEART))
        self.assertEqual(client.first_public_days("1547917"), MELT_MY_HEART_DAYS)
        self.assertEqual(client.session.calls[0][0], "https://api.themoviedb.org/3/movie/1547917/release_dates")

    def test_a_festival_showing_is_not_a_public_release(self):
        client = self.client(FakeResponse(release_list(
            1596319, ("US", "2026-01-29", DIGITAL, "Sundance Film Festival"),
            ("CA", "2026-02-01", DIGITAL, "Cinefest Sudbury"), ("PL", "2026-09-11", CINEMA, ""))))
        self.assertEqual(client.first_public_days("1596319"), {"PL": "2026-09-11"})

    def test_the_answer_is_kept_and_an_old_one_is_better_than_none(self):
        self.client(FakeResponse(MELT_MY_HEART)).first_public_days("1547917")
        again = self.client()  # Any request fails this test.
        self.assertEqual(again.first_public_days("1547917"), MELT_MY_HEART_DAYS)
        later = 1_800_000_000 + tmdb.RELEASE_LIST_TTL + 1
        self.assertEqual(self.client(now=later, max_requests=0).first_public_days("1547917"), MELT_MY_HEART_DAYS)
        refreshed = self.client(FakeResponse(release_list(1547917, ("SE", "2025-11-12", TV, ""))), now=later)
        self.assertEqual(refreshed.first_public_days("1547917"), {"SE": "2025-11-12"})

    def test_a_missing_answer_is_unknown_and_a_missing_movie_has_no_releases(self):
        self.assertIsNone(self.client(max_requests=0).first_public_days("1547917"))
        self.assertIsNone(self.client(FakeResponse({"id": 9, "results": []})).first_public_days("1547917"))
        self.assertIsNone(self.client(FakeResponse({"id": 1547917, "results": [{}]})).first_public_days("1547917"))
        self.assertEqual(self.client(FakeResponse({}, status=404)).first_public_days("1547917"), {})


class EarlierReleaseTests(unittest.TestCase):
    def test_a_tv_film_keeps_the_day_it_first_aired(self):
        self.assertEqual(tmdb.earlier_release(MELT_MY_HEART_DAYS, "2026-12-24", "2025"), "2025-11-11")

    def test_a_first_cinema_release_keeps_its_date(self):
        self.assertIsNone(tmdb.earlier_release({"US": "2026-08-14", "IN": "2026-08-19"}, "2026-08-14", "2026"))

    def test_days_and_time_zones_apart_are_one_release(self):
        """Netflix lists its last time zones a day early; New Year's Day must not become last year."""
        self.assertIsNone(tmdb.earlier_release({"AS": "2025-12-31", "CK": "2025-12-31", "US": "2026-01-01"},
                                               "2026-01-01", "2026"))

    def test_a_year_before_the_name_needs_two_countries(self):
        # One British disc entry a year before a movie's 2026 premiere is a mistake.
        self.assertIsNone(tmdb.earlier_release({"GB": "2025-07-07", "US": "2026-07-10"}, "2026-07-10", "2026"))
        # Two countries aired this one long before the provider listed it as (2026).
        self.assertEqual(tmdb.earlier_release({"FR": "2024-12-03", "US": "2025-12-06", "DE": "2026-09-01"},
                                              "2026-12-10", "2026"), "2024-12-03")
        # The mistake does not hide the first believable day either.
        self.assertEqual(tmdb.earlier_release({"DE": "2021-09-05", "GB": "2022-09-17"}, "2022-09-30", "2022"),
                         "2022-09-17")


class RecordingClient(FakeTmdbClient):
    """Answers from a fixed set of releases and remembers what was asked."""

    def __init__(self, days, budget=100):
        super().__init__()
        self.days, self.budget, self.asked = days, budget, []

    def reset_elapsed_budget(self, seconds):
        self.seconds = seconds

    def first_public_days(self, identifier):
        if self.stats["requests"] >= min(self.max_requests, self.budget):
            return None
        self.stats["requests"] += 1
        self.asked.append(identifier)
        return self.days.get(identifier, {})


def movie(identifier, title, release_date, added=None, **extra):
    return {"tmdbId": identifier, "title": title, "releaseDate": release_date,
            "addedAt": added and added + "T02:18:42Z", **extra}


class SettleReleaseDateTests(unittest.TestCase):
    def settle(self, movies, client, *, max_requests=100):
        return app.settle_release_dates(movies, client, NOW, max_requests=max_requests, max_seconds=20)

    def test_every_copy_of_the_film_gets_its_first_day(self):
        movies = [movie("1547917", "Melt My Heart This Christmas (2025)", "2026-12-24", "2025-11-26"),
                  movie("1547917", "FR - Un Noël à couper le souffle (2026)", "2026-12-24", "2026-12-02")]
        client = RecordingClient({"1547917": MELT_MY_HEART_DAYS})
        self.assertEqual(self.settle(movies, client), {"checked": 1, "corrected": 1, "waiting": 0})
        self.assertEqual([item["releaseDate"] for item in movies], ["2025-11-11", "2025-11-11"])
        self.assertEqual(client.asked, ["1547917"])

    def test_the_year_is_read_past_language_and_quality_labels(self):
        item = movie("1", "Adim (2022) (Bangla)", "2023-03-26", "2024-01-01")
        self.settle([item], RecordingClient({"1": {"IN": "2022-05-01"}}))
        self.assertEqual(item["releaseDate"], "2022-05-01")

    def test_asks_first_about_new_releases_the_provider_contradicts(self):
        movies = [movie("1", "Old Film (2008)", "2009-07-24", "2023-08-21"),
                  movie("2", "New Film (2026)", "2026-12-18", "2026-12-20"),
                  movie("3", "Agreed Old Film (2019)", "2019-02-01", "2020-01-01"),
                  movie("4", "Named Last Year (2025)", "2026-06-01", "2026-06-05"),
                  movie("5", "Already Here (2026)", "2026-08-13", "2026-01-11"),
                  movie("6", "Coming Soon (2027)", "2027-02-01", None),
                  movie(None, "Unmatched (2025)", "2026-06-01", "2025-06-05"),
                  movie("8", "Only A Year (2025)", "2026", "2025-06-05"),
                  movie("9", "Undated (2025)", None, "2025-06-05")]
        client = RecordingClient({})
        self.assertEqual(self.settle(movies, client), {"checked": 5, "corrected": 0, "waiting": 0})
        self.assertEqual(client.asked, ["5", "4", "6", "2", "1"])

    def test_the_rest_waits_with_its_date_when_the_budget_is_spent(self):
        movies = [movie("1", "First (2025)", "2026-12-24", "2025-11-26"),
                  movie("2", "Second (2025)", "2026-12-10", "2025-11-26")]
        client = RecordingClient({"1": {"US": "2025-11-23"}, "2": {"US": "2025-11-24"}})
        self.assertEqual(self.settle(movies, client, max_requests=1), {"checked": 1, "corrected": 1, "waiting": 1})
        self.assertEqual([item["releaseDate"] for item in movies], ["2025-11-23", "2026-12-10"])
        self.assertEqual(client.max_requests, 1500)

    def test_a_reviewed_correction_keeps_its_own_date(self):
        item = movie("1", "Reviewed (2025)", "2026-12-24", "2025-11-26", metadataEvidence={"method": "reviewed_correction"})
        self.assertEqual(self.settle([item], RecordingClient({"1": {"US": "2025-11-23"}}))["checked"], 0)
        self.assertEqual(item["releaseDate"], "2026-12-24")


class PublishedReleaseDateTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def publish(self, client, servers=("server_1",), **options):
        source = app_source()
        for row in source["get_vod_streams"]:
            if row["stream_id"] == 104:
                row.update(name="Melt My Heart This Christmas (2025)", added="1764123522")
        output = self.root / "skytvplayer"
        index = app.build(output, self.root / "cache", [(server, source, None) for server in servers],
                          client, NOW, **options)
        published = {}
        for entry in index["servers"]:
            manifest = app.read_artifact(output, entry["movies"])
            rows = [row for shard in manifest["shards"] for row in app.read_artifact(output, shard)["items"]]
            home = app.read_artifact(output, entry["home"])["items"]
            identifier = entry["serverId"] + ":movie:104"
            published[entry["serverId"]] = (next(row["releaseDate"] for row in rows if row["id"] == "104"),
                                            home[identifier]["releaseDate"])
        return published

    def client(self, **options):
        class Client(RecordingClient):
            def enrich(self, item, kind):
                metadata = super().enrich(item, kind)
                return {**metadata, "releaseDate": "2026-12-24"} if item.get("tmdbId") == "104" else metadata
        return Client({"104": MELT_MY_HEART_DAYS}, **options)

    def test_the_published_film_and_home_carry_the_first_day(self):
        self.assertEqual(self.publish(self.client(), release_date_limit=5),
                         {"server_1": ("2025-11-11", "2025-11-11")})

    def test_without_an_allowance_the_tmdb_date_stays(self):
        client = self.client()
        self.assertEqual(self.publish(client), {"server_1": ("2026-12-24", "2026-12-24")})
        self.assertEqual(client.asked, [])

    def test_the_allowance_is_shared_between_the_servers(self):
        client = self.client()
        self.assertEqual(self.publish(client, ("server_1", "server_2"), release_date_limit=2),
                         {"server_1": ("2025-11-11", "2025-11-11"), "server_2": ("2025-11-11", "2025-11-11")})
        self.assertEqual(client.asked, ["104", "104"])

    def test_refuses_an_unbounded_allowance(self):
        for limit in (-1, 5001, True, 1.5):
            with self.assertRaises(app.vod.CatalogBuildError):
                self.publish(self.client(), release_date_limit=limit)


if __name__ == "__main__":
    unittest.main()
