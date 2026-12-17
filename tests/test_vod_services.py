"""Streaming-service facets: evidence, cache round trip and publication."""
from __future__ import annotations

import copy
import sys
import tempfile
import time
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
TESTS = Path(__file__).resolve().parent
for path in (SCRIPTS, TESTS):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

import build_skytvplayer_catalog as app  # noqa: E402
import vod_enrichment_artifacts as artifacts  # noqa: E402
import vod_services as services  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession, movie_details  # noqa: E402

NOW = "2026-12-17T12:00:00Z"


def providers(**regions):
    return {"results": {region: {"link": "https://www.themoviedb.org/x", "flatrate": [
        {"provider_id": identifier, "provider_name": name, "display_priority": priority, "logo_path": "/x.jpg"}
        for priority, (identifier, name) in enumerate(rows)], "rent": [
        {"provider_id": 2, "provider_name": "Apple TV", "display_priority": 0}]}
        for region, rows in regions.items()}}


class EvidenceTests(unittest.TestCase):
    def test_tables_only_name_known_services_and_every_provider_has_a_name_check(self):
        for table in (services.NETWORK_SERVICES, services.PROVIDER_SERVICES, services.COMPANY_SERVICES):
            self.assertTrue(set(table.values()) <= set(services.SERVICES))
        for service in set(services.PROVIDER_SERVICES.values()) | set(services.COMPANY_SERVICES.values()):
            self.assertTrue(services.NAME_TOKENS[service], service)
        self.assertEqual(services.NETWORK_SERVICES[213], "netflix")
        self.assertEqual(services.NETWORK_SERVICES[159], "star_plus")
        self.assertEqual(services.NETWORK_SERVICES[8036], "jiohotstar")

    def test_watch_providers_join_only_full_detail_requests(self):
        self.assertEqual(services.detail_params("/movie/7", {"append_to_response": "credits,videos"}),
                         {"append_to_response": "credits,videos,watch/providers"})
        for route, params in (("/tv/7", {"append_to_response": "alternative_titles,translations"}),
                              ("/search/movie", {"append_to_response": "credits"}),
                              ("/movie/7/release_dates", {"append_to_response": "credits"}),
                              ("/movie/7", None)):
            self.assertEqual(services.detail_params(route, params), dict(params or {}))
        once = services.detail_params("/tv/7", {"append_to_response": "credits,watch/providers"})
        self.assertEqual(once["append_to_response"], "credits,watch/providers")

    def test_evidence_keeps_named_subscription_providers_in_default_regions(self):
        details = {"watch/providers": providers(
            US=[(337, "Disney Plus"), (8, "Netflix"), (9999, "Unknown")],
            IN=[(122, "JioHotstar"), (8, "Not the right name")],
            FR=[(8, "Netflix")]),
            "production_companies": [{"id": 178464, "name": "Netflix"}, {"id": 20580, "name": "Somebody Else"}]}
        self.assertEqual(services.service_evidence(details, "movie"),
                         {"providers": {"US": [337, 8], "IN": [122]}, "companies": [178464]})
        self.assertEqual(services.service_evidence(details, "series")["companies"], [])
        self.assertIsNone(services.service_evidence({"id": 1}, "movie"))
        self.assertEqual(services.service_evidence({"watch/providers": {"results": {}}}, "movie"),
                         {"providers": {}, "companies": []})

    def test_cached_evidence_round_trips_and_rejects_malformed_values(self):
        value = {"providers": {"US": [8, 337], "GB": [8]}, "companies": [178464]}
        self.assertEqual(services.cached_service_evidence(copy.deepcopy(value)), value)
        for bad in (None, [], {"providers": {}}, {"providers": {"FR": [8]}, "companies": []},
                    {"providers": {"US": []}, "companies": []}, {"providers": {"US": ["8"]}, "companies": []},
                    {"providers": {"US": [8, 8]}, "companies": []}, {"providers": {}, "companies": [True]},
                    {"providers": {}, "companies": [], "raw": "https://x"}):
            with self.subTest(bad=bad):
                self.assertIsNone(services.cached_service_evidence(bad))


class TitleServiceTests(unittest.TestCase):
    def test_series_original_network_is_primary_and_availability_follows(self):
        platforms = [{"name": "Star Plus", "type": "tv_channel", "tmdbNetworkId": "159"}]
        evidence = {"providers": {"IN": [122], "US": [122]}, "companies": []}
        self.assertEqual(services.title_service("series", platforms, evidence),
                         {"primary": "star_plus", "source": "original_network", "ids": ["star_plus", "jiohotstar"]})

    def test_unmapped_network_is_kept_raw_without_inventing_a_service(self):
        platforms = [{"name": "tvN", "type": "network", "tmdbNetworkId": "866"}]
        self.assertEqual(services.title_service("series", platforms, None),
                         {"primary": None, "source": None, "ids": [], "unmappedNetwork": "tvN"})
        result = services.title_service("series", platforms, {"providers": {"US": [8]}, "companies": []})
        self.assertEqual(result, {"primary": "netflix", "source": "watch_provider", "ids": ["netflix"],
                                  "unmappedNetwork": "tvN"})
        self.assertTrue(services.validate_title_service(result))

    def test_movie_company_needs_matching_availability_and_regions_rank_the_rest(self):
        evidence = {"providers": {"US": [9, 8], "GB": [8], "IN": [122]}, "companies": [20580]}
        self.assertEqual(services.title_service("movie", [], evidence),
                         {"primary": "prime_video", "source": "production_company",
                          "ids": ["prime_video", "netflix", "jiohotstar"]})
        uncorroborated = {"providers": {"US": [8]}, "companies": [151347]}
        self.assertEqual(services.title_service("movie", [], uncorroborated)["source"], "watch_provider")
        self.assertIsNone(services.title_service("movie", [], {"providers": {}, "companies": [178464]}))
        self.assertIsNone(services.title_service("movie", [], None))

    def test_validation_rejects_inconsistent_facets(self):
        good = {"primary": "netflix", "source": "original_network", "ids": ["netflix", "hulu"]}
        self.assertTrue(services.validate_title_service(good))
        for bad in ({**good, "primary": "hulu"}, {**good, "ids": ["netflix", "unknown"]},
                    {**good, "source": "guess"}, {**good, "extra": 1},
                    {**good, "unmappedNetwork": "tvN"},
                    {"primary": None, "source": None, "ids": []}):
            with self.subTest(bad=bad):
                self.assertFalse(services.validate_title_service(bad))


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def client(self, session):
        return tmdb.TmdbClient(self.root, token="read-token", session=session, now=1_800_000_000)

    def test_match_details_carry_evidence_through_the_identity_cache(self):
        details = {**movie_details(), "watch/providers": providers(US=[(8, "Netflix")]),
                   "production_companies": [{"id": 178464, "name": "Netflix"}]}
        session = FakeSession(FakeResponse(details))
        item = {"tmdbId": "101", "title": "Example Film (2025)", "languages": ["en"]}
        result = self.client(session).enrich(item, "movie")
        self.assertIn("watch/providers", session.calls[0][1]["params"]["append_to_response"].split(","))
        expected = {"providers": {"US": [8]}, "companies": [178464]}
        self.assertEqual(result["serviceEvidence"], expected)
        cached = self.client(FakeSession()).enrich(item, "movie")
        self.assertEqual(cached["serviceEvidence"], expected)
        self.assertEqual(tmdb._cached_metadata(result), result)

    def test_legacy_cache_without_evidence_remains_valid(self):
        metadata = tmdb._metadata(movie_details(), "movie", "matched_id")
        self.assertIsNone(metadata["serviceEvidence"])
        legacy = {key: value for key, value in metadata.items() if key != "serviceEvidence"}
        self.assertEqual(tmdb._cached_metadata(legacy), metadata)


class PublicationTests(unittest.TestCase):
    def movie_items(self, metadata):
        class Client:
            def enrich(self, item, kind):
                return copy.deepcopy(metadata.get(item["id"], {"matchStatus": "unavailable"}))
        source = {"get_vod_streams": [{"stream_id": identity, "name": f"Film {identity} (2025)", "category_id": "1",
                                       "container_extension": "mkv"} for identity in ("1", "2", "3")],
                  "get_vod_categories": [{"category_id": "1", "category_name": "ENGLISH"}], "vod_info": {}}
        items = app.make_items("server_1", "movie", source, {"initialized": False, "items": {}}, Client(), NOW)
        return {item["id"]: item for item in items}

    def test_verified_movies_publish_a_service_and_others_do_not(self):
        evidence = {"providers": {"US": [8], "GB": [8]}, "companies": [178464]}
        items = self.movie_items({
            "1": {"matchStatus": "matched_id", "tmdbId": "101", "serviceEvidence": evidence, "popularity": 5,
                  "adult": False},
            "2": {"matchStatus": "no_match", "tmdbId": None, "serviceEvidence": evidence},
            "3": {"matchStatus": "matched_search", "tmdbId": "103", "serviceEvidence": None}})
        self.assertEqual(items["1"]["service"], {"primary": "netflix", "source": "production_company", "ids": ["netflix"]})
        self.assertNotIn("service", items["2"])
        self.assertNotIn("service", items["3"])
        home = app.make_home("server_1", list(items.values()), [], {}, NOW)
        catalog = home["serviceCatalog"]["movies"]
        self.assertEqual(catalog["services"], [{"id": "netflix", "name": "Netflix", "kind": "streaming",
                                                "titleCount": 1, "primaryCount": 1}])
        row = next(row for row in home["movieRows"] if row["id"] == "services")
        self.assertEqual(home["movieRows"][-1]["id"], "browseAll")
        self.assertIs(items["1"]["adult"], False)
        self.assertEqual(row["rows"][0]["itemIds"], ["server_1:movie:1"])
        self.assertEqual((row["rows"][0]["service"], row["rows"][0]["title"]), ("netflix", "Netflix"))
        self.assertEqual(home["items"]["server_1:movie:1"]["service"]["primary"], "netflix")

    def test_series_service_comes_from_verified_original_platforms(self):
        from test_series_metadata_contract import SeriesMetadataContractTests, STAR_PLUS, verified
        case = SeriesMetadataContractTests()
        items = case.items(metadata={"91001": verified("hi", STAR_PLUS)})
        self.assertEqual(items["91001"]["service"],
                         {"primary": "star_plus", "source": "original_network", "ids": ["star_plus"]})
        items = case.items(metadata={"91001": {**verified("hi", STAR_PLUS), "matchStatus": "unavailable"}})
        self.assertNotIn("service", items["91001"])


class BuildTests(unittest.TestCase):
    def test_full_build_publishes_validates_and_catalogs_services(self):
        from test_skytvplayer_catalog import FakeTmdbClient, app_source

        class Client(FakeTmdbClient):
            def enrich(self, item, kind):
                result = super().enrich(item, kind)
                if result["matchStatus"].startswith("matched_"):
                    result["serviceEvidence"] = {"providers": {"US": [8], "IN": [122]}, "companies": []}
                return result

        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "skytvplayer"
            index = app.build(output, Path(directory) / "cache", [("server_1", app_source(), None)], Client(), NOW)
            server = index["servers"][0]
            home = app.read_artifact(output, server["home"])
            published = [item for plural in ("movies", "series")
                         for ref in app.read_artifact(output, server[plural])["shards"]
                         for item in app.read_artifact(output, ref)["items"]]
        with_service = [item for item in published if "service" in item]
        self.assertTrue(with_service)
        self.assertTrue(all(item["tmdbId"] and item["service"]["ids"][:2] == ["netflix", "jiohotstar"]
                            for item in with_service))
        self.assertTrue(all("service" not in item for item in published if not item["tmdbId"]))
        movies = home["serviceCatalog"]["movies"]["services"]
        self.assertEqual([entry["id"] for entry in movies], ["jiohotstar", "netflix"])
        self.assertEqual(home["movieRows"][-2]["id"], "services")


class ImportTests(unittest.TestCase):
    def envelope(self, expires, evidence):
        details = movie_details(101)
        metadata = tmdb._metadata(details, "movie", "matched_id")
        metadata["serviceEvidence"] = evidence
        return {"version": 1, "expiresAt": expires, "data": {
            "identityPolicy": tmdb.IDENTITY_POLICY, "matchStrategy": tmdb.MATCH_STRATEGY,
            "identity": tmdb._detail_identity(details, "movie"), "metadata": metadata}}

    def test_newer_service_evidence_replaces_a_longer_lived_copy_without_it(self):
        evidence = {"providers": {"US": [8]}, "companies": []}
        candidate = self.envelope(time.time() + 86400, evidence)
        self.assertTrue(artifacts._positive(candidate))
        self.assertTrue(artifacts._gains_service_evidence(self.envelope(time.time() + 9 * 86400, None), candidate))
        self.assertFalse(artifacts._gains_service_evidence(self.envelope(time.time() + 9 * 86400, evidence), candidate))
        expired = self.envelope(time.time() - 1, evidence)
        self.assertFalse(artifacts._gains_service_evidence(self.envelope(time.time() + 9 * 86400, None), expired))


if __name__ == "__main__":
    unittest.main()
