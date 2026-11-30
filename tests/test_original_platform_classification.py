from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import vod_enrichment_artifacts as artifacts
import vod_tmdb as tmdb
from tests.test_vod_tmdb import FakeResponse, FakeSession
from tests.test_vod_tmdb_series_facts import ITEM, NOW, details


class OriginalPlatformClassificationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def client(self, *responses, **options):
        return tmdb.TmdbClient(self.root, token="offline-test-token",
                               session=FakeSession(*responses), now=options.pop("now", NOW), **options)

    def seed(self, platforms):
        client = self.client(FakeResponse(details()))
        self.assertEqual(client.enrich(ITEM, "series")["matchStatus"], "matched_id")
        path = client.identity_cache_path(ITEM, "series")
        entry = json.loads(path.read_bytes())
        entry["data"]["metadata"]["originalPlatforms"] = copy.deepcopy(platforms)
        path.write_text(json.dumps(entry), encoding="utf-8")
        return path, entry

    def seed_facts(self, entry, platforms, *, valid_identity=True):
        metadata = copy.deepcopy(entry["data"]["metadata"])
        metadata["originalPlatforms"] = copy.deepcopy(platforms)
        metadata["airedEpisodeCount"] = 3
        proof = copy.deepcopy(entry["data"]["identity"])
        if not valid_identity:
            proof["tmdbId"] = "999"
        facts = {"policyVersion": 1, "asOfDate": "2026-11-08", "identity": proof,
                 "metadata": metadata, "completionStatus": "available"}
        writer = self.client()
        writer._write_cache("series:facts-v1:301", facts, tmdb.SERIES_FACTS_TTL)
        return writer._cache_path("series:facts-v1:301")

    def test_reviewed_network_ids_control_names_and_types(self):
        expected = [
            (213, "Netflix", "streaming_service"),
            (1024, "Prime Video", "streaming_service"),
            (2552, "Apple TV", "streaming_service"),
            (2739, "Disney+", "streaming_service"),
            (453, "Hulu", "streaming_service"),
            (1772, "Hulu", "streaming_service"),
            (3353, "Peacock", "streaming_service"),
            (2646, "SonyLIV", "streaming_service"),
            (2590, "ZEE5", "streaming_service"),
            (9530, "ZEE5", "streaming_service"),
            (9290, "ZEE5", "streaming_service"),
            (9293, "ZEE5", "streaming_service"),
            (9409, "ZEE5", "streaming_service"),
            (4330, "Paramount+", "streaming_service"),
            (6100, "Paramount+", "streaming_service"),
            (8757, "Paramount+", "streaming_service"),
            (5506, "Paramount+", "streaming_service"),
            (5511, "Paramount+", "streaming_service"),
            (5567, "Paramount+", "streaming_service"),
            (6183, "Paramount+", "streaming_service"),
            (6318, "Paramount+", "streaming_service"),
            (6783, "Max", "streaming_service"),
            (3186, "HBO Max", "streaming_service"),
            (8304, "HBO Max", "streaming_service"),
            (4697, "Star+", "streaming_service"),
            (159, "Star Plus", "tv_channel"),
        ]
        networks = [{"id": identifier, "name": "Changed upstream display label"}
                    for identifier, _name, _kind in expected]
        result = tmdb._metadata(details(networks=networks), "series", "matched_id")
        self.assertEqual(result["originalPlatforms"], [
            {"name": name, "type": kind, "tmdbNetworkId": str(identifier)}
            for identifier, name, kind in expected])

    def test_unknown_ids_are_networks_even_with_recognizable_brand_names(self):
        networks = [{"id": 900001, "name": "Netflix"}, {"id": 900002, "name": "Apple TV+"},
                    {"id": 88, "name": "Star+"}, {"id": 391, "name": "Star Plus"},
                    {"id": 900003, "name": "STARPlus"}]
        result = tmdb._metadata(details(networks=networks), "series", "matched_id")
        self.assertEqual(result["originalPlatforms"], [
            {"name": value["name"], "type": "network", "tmdbNetworkId": str(value["id"])}
            for value in networks])

    def test_titles_categories_and_production_companies_do_not_create_platforms(self):
        payload = details(networks=[])
        payload.update(name="Netflix Apple TV+ Original", category_name="Amazon Prime",
                       production_companies=[{"id": 213, "name": "Netflix"}],
                       watch_providers=[{"id": 2552, "name": "Apple TV"}])
        self.assertEqual(tmdb._metadata(payload, "series", "matched_id")["originalPlatforms"], [])

    def test_raw_names_are_still_sanitized_and_known_duplicates_collapse(self):
        values = [{"id": 213, "name": "NETFLIX"}, {"id": "213", "name": "Netflix old label"},
                  {"id": 2552, "name": "https://unsafe.invalid/secret"},
                  {"id": 1024, "name": "username=secret"}]
        self.assertEqual(tmdb._platforms(values), [
            {"name": "Netflix", "type": "streaming_service", "tmdbNetworkId": "213"}])

    def test_structural_legacy_replay_and_enrichment_artifact_acceptance_are_unchanged(self):
        legacy = [{"name": "Apple TV+", "type": "network", "tmdbNetworkId": "2552"},
                  {"name": "Netflix", "type": "streaming_service", "tmdbNetworkId": "999999"}]
        path, entry = self.seed(legacy)
        self.assertEqual(tmdb._cached_metadata(entry["data"]["metadata"]), entry["data"]["metadata"])
        self.assertTrue(artifacts._positive(entry))
        before = path.read_bytes()
        client = self.client()
        result = client.enrich(ITEM, "series")
        self.assertEqual(result["originalPlatforms"], [
            {"name": "Apple TV", "type": "streaming_service", "tmdbNetworkId": "2552"},
            {"name": "Netflix", "type": "network", "tmdbNetworkId": "999999"}])
        self.assertFalse(client.session.calls)
        self.assertEqual(client.stats["requests"], 0)
        self.assertEqual(path.read_bytes(), before)
        self.assertTrue(artifacts._positive(json.loads(path.read_bytes())))

    def test_fresh_identity_cache_is_migrated_in_memory_without_refreshing_ttl(self):
        legacy = [{"name": "Amazon", "type": "network", "tmdbNetworkId": "1024"},
                  {"name": "Old Netflix label", "type": "network", "tmdbNetworkId": "213"},
                  {"name": "Apple TV", "type": "network", "tmdbNetworkId": "2552"}]
        path, entry = self.seed(legacy)
        original = copy.deepcopy(entry)
        before = path.read_bytes()
        client = self.client(now=NOW + 1)
        result = client.enrich(ITEM, "series")
        self.assertEqual([value["name"] for value in result["originalPlatforms"]],
                         ["Prime Video", "Netflix", "Apple TV"])
        self.assertTrue(all(value["type"] == "streaming_service" for value in result["originalPlatforms"]))
        self.assertEqual(result["tmdbId"], "301")
        self.assertEqual(result["originalTitle"], original["data"]["metadata"]["originalTitle"])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(json.loads(path.read_bytes())["expiresAt"], original["expiresAt"])
        self.assertEqual(entry, original)
        self.assertFalse(client.session.calls)

    def test_missing_and_unknown_cached_ids_are_conservatively_retained(self):
        legacy = [{"name": "Netflix", "type": "streaming_service"},
                  {"name": "Other Channel", "type": "tv_channel", "tmdbNetworkId": "77"}]
        self.seed(legacy)
        client = self.client()
        self.assertEqual(client.enrich(ITEM, "series")["originalPlatforms"], [
            {"name": "Netflix", "type": "network"},
            {"name": "Other Channel", "type": "network", "tmdbNetworkId": "77"}])
        self.assertFalse(client.session.calls)

    def test_current_verified_facts_are_reclassified_after_the_final_overlay(self):
        _path, entry = self.seed([{"name": "Netflix", "type": "streaming_service", "tmdbNetworkId": "213"}])
        facts_path = self.seed_facts(entry, [{"name": "Apple TV+", "type": "network", "tmdbNetworkId": "2552"}])
        before = facts_path.read_bytes()
        client = self.client()
        result = client.enrich(ITEM, "series")
        self.assertEqual(result["originalPlatforms"], [
            {"name": "Apple TV", "type": "streaming_service", "tmdbNetworkId": "2552"}])
        self.assertEqual(result["airedEpisodeCount"], 3)
        self.assertEqual(facts_path.read_bytes(), before)
        self.assertFalse(client.session.calls)

    def test_explicit_facts_refresh_reuses_legacy_facts_without_requests(self):
        _path, entry = self.seed([{"name": "Netflix", "type": "streaming_service", "tmdbNetworkId": "213"}])
        facts_path = self.seed_facts(entry, [{"name": "Apple TV+", "type": "network", "tmdbNetworkId": "2552"}])
        before = facts_path.read_bytes()
        client = self.client()
        result = client.refresh_series_facts(ITEM)
        self.assertEqual(result["originalPlatforms"], [
            {"name": "Apple TV", "type": "streaming_service", "tmdbNetworkId": "2552"}])
        self.assertEqual(client.last_series_facts_status, "cache_hit")
        self.assertEqual(facts_path.read_bytes(), before)
        self.assertFalse(client.session.calls)

    def test_unverified_facts_cannot_replace_the_validated_work_platforms(self):
        _path, entry = self.seed([{"name": "Netflix", "type": "network", "tmdbNetworkId": "213"}])
        self.seed_facts(entry, [{"name": "Apple TV", "type": "network", "tmdbNetworkId": "2552"}],
                        valid_identity=False)
        client = self.client()
        result = client.enrich(ITEM, "series")
        self.assertEqual(result["originalPlatforms"], [
            {"name": "Netflix", "type": "streaming_service", "tmdbNetworkId": "213"}])
        self.assertIsNone(result["airedEpisodeCount"])
        self.assertFalse(client.session.calls)

    def test_identity_mismatch_is_not_rescued_by_a_curated_network_id(self):
        path, entry = self.seed([{"name": "Apple TV", "type": "network", "tmdbNetworkId": "2552"}])
        entry["data"]["identity"]["originalTitle"] = "different work"
        path.write_text(json.dumps(entry), encoding="utf-8")
        client = self.client(max_requests=0)
        result = client.enrich(ITEM, "series")
        self.assertFalse(result["matchStatus"].startswith("matched_"))
        self.assertEqual(result["originalPlatforms"], [])
        self.assertFalse(client.session.calls)

    def test_stale_verified_identity_retains_correct_platforms_without_new_wire_work(self):
        self.seed([{"name": "Apple TV+", "type": "network", "tmdbNetworkId": "2552"}])
        client = self.client(now=NOW + tmdb.DETAIL_TTL + 1, max_requests=0)
        result = client.enrich(ITEM, "series")
        self.assertEqual(result["matchStatus"], "matched_id")
        self.assertEqual(result["originalPlatforms"], [
            {"name": "Apple TV", "type": "streaming_service", "tmdbNetworkId": "2552"}])
        self.assertFalse(client.session.calls)
        self.assertEqual(client.stats["requests"], 0)


if __name__ == "__main__":
    unittest.main()
