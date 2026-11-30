"""Offline service-directory contract checks with synthetic, sanitized editions."""
from __future__ import annotations

import copy
import gzip
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / "scripts", ROOT / "tests"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import build_skytvplayer_catalog as catalog
import series_service_directory as directory

NOW = "2026-11-29T18:31:05Z"
NETWORKS = {
    "213": "Netflix", "1024": "Prime Video", "2552": "Apple TV",
}
V2_KEYS = {
    "isMultilingual", "languageListComplete", "languageSource", "originalPlatforms",
    "airedEpisodeCount", "serverEpisodeCount", "episodeInventoryComplete", "episodeInventoryCheckedAt",
}


def synthetic_series(number, *, network="213", languages=("en",), tmdb_id="default",
                     metadata_match="matched_id", adult=False, episode_status="pending"):
    """Final-record shape only; never real account/provider content or URLs."""
    identifier = str(number)
    tmdb_id = str(100_000 + number) if tmdb_id == "default" else tmdb_id
    inventory = episode_status in {"available", "stale"}
    episode = {"id": str(900_000 + number), "seasonNumber": 1, "episodeNumber": 1,
               "title": "Synthetic episode", "containerExtension": "mp4", "addedAt": NOW,
               "airDate": NOW[:10], "overview": None, "durationSeconds": 1200, "stillUrl": None}
    platforms = [] if network is None else [{"name": NETWORKS.get(network, "Synthetic service " + network),
                                             "tmdbNetworkId": network, "type": "streaming_service"}]
    return {
        "id": identifier, "contentId": "server_1:series:" + identifier,
        "providerSeriesId": identifier, "title": "Synthetic series " + identifier,
        "originalTitle": "Synthetic series " + identifier, "tmdbId": tmdb_id,
        "metadataMatch": metadata_match, "category": {"id": "1", "name": "Synthetic category"},
        "language": "mul" if len(languages) > 1 else languages[0], "languages": list(languages),
        "originalLanguage": "en", "isMultilingual": len(languages) > 1,
        "languageListComplete": languages != ("und",), "languageSource": "title_suffix" if languages != ("und",) else "unknown",
        "originalPlatforms": platforms, "genre": "drama", "genres": ["drama"], "adult": adult,
        "artwork": {"posterUrl": None, "backdropUrl": None}, "overview": "Synthetic contract fixture.",
        "rating": 7.5, "voteCount": 10, "popularity": 1.0, "runtimeMinutes": 20,
        "releaseDate": "2026-11-01", "addedAt": None, "firstSeenAt": NOW,
        "providerLastModified": NOW, "lastAirDate": NOW[:10], "latestEpisodeAddedAt": NOW if inventory else None,
        "seasonCount": 1 if tmdb_id else None, "episodeCount": 1 if tmdb_id else None,
        "airedEpisodeCount": None, "serverEpisodeCount": 1 if inventory else None,
        "availableEpisodeCount": int(inventory), "episodesStatus": episode_status,
        "episodeInventoryComplete": episode_status == "available", "episodeInventoryCheckedAt": NOW if inventory else None,
        "episodes": [episode] if inventory else [], "episodeFiles": [],
        "status": "Returning Series", "nextEpisode": None, "cast": [], "directors": [], "trailerUrl": None,
    }


def write_fixture(output, items, *, shard_size=500):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    refs, located = [], []
    for start in range(0, len(items), shard_size):
        batch = items[start:start + shard_size]
        ref = catalog.write_artifact(output, f"server_1_series_{start:06d}",
            {"schemaVersion": 1, "dataset": "vod-series", "serverId": "server_1",
             "generatedAt": NOW, "recordCount": len(batch), "items": batch}, count=len(batch))
        ref["languages"] = sorted({code for row in batch for code in row["languages"]})
        ref["providerCategoryIds"] = ["1"]
        refs.append(ref)
        located.extend((row, len(refs) - 1) for row in batch)
    manifest = {"schemaVersion": 1, "seriesMetadataVersion": 2, "dataset": "vod-series",
                "serverId": "server_1", "generatedAt": NOW, "totalRecords": len(items),
                "categories": [{"id": "1", "name": "Synthetic category"}], "shards": refs}
    return manifest, located


def build_fixture(output, items, *, shard_size=500):
    manifest, located = write_fixture(output, items, shard_size=shard_size)
    manifest["originalPlatformIndex"] = directory.build_directory(manifest, located,
        lambda prefix, payload, *, count: catalog.write_artifact(output, prefix, payload, count=count))
    return manifest, located


def golden_items():
    items = [synthetic_series(number) for number in range(1, 106)]
    items[0]["releaseDate"] = "1940-02-10"
    items[1]["releaseDate"] = "1976"
    items.extend([
        synthetic_series(106, network="1024", languages=("hi",), episode_status="available"),
        synthetic_series(107, network="2552", episode_status="stale"),
        synthetic_series(108, languages=("en", "hi"), tmdb_id="100001", episode_status="available"),
        synthetic_series(109, languages=("hi",), tmdb_id="100001"),
        synthetic_series(110, adult=True, episode_status="available"),
        synthetic_series(111, adult=None, episode_status="available"),
        synthetic_series(112, languages=("und",), tmdb_id=None, metadata_match="no_match"),
    ])
    return items


class SeriesServiceDirectoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="series-service-test-", dir=ROOT.parent)
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)

    def build(self, items=None, *, shard_size=500):
        return build_fixture(self.output, golden_items() if items is None else items, shard_size=shard_size)

    def entry(self, manifest, network="213"):
        return next(value for value in manifest["originalPlatformIndex"]["entries"]
                    if value["tmdbNetworkId"] == network)

    def witness_rows(self, manifest, network="213", language="en"):
        bucket = self.entry(manifest, network)["byLanguage"][language]
        index = directory.read_witness_artifact(self.output, bucket["witnessIndex"], index=True)
        rows = []
        for ref in index["pages"]:
            rows.extend(directory.read_witness_artifact(self.output, ref, index=False)["items"])
        return rows

    def assert_invalid(self, manifest, located):
        with self.assertRaises(directory.DirectoryError):
            directory.validate_directory(self.output, manifest, located)

    def mutate_first_page(self, manifest, mutate, *, network="213", language="en"):
        changed = copy.deepcopy(manifest)
        bucket = self.entry(changed, network)["byLanguage"][language]
        index = directory.read_witness_artifact(self.output, bucket["witnessIndex"], index=True)
        page = directory.read_witness_artifact(self.output, index["pages"][0], index=False)
        mutate(page)
        index["pages"][0] = catalog.write_artifact(self.output, "mutated_service_page", page, count=len(page["items"]))
        bucket["witnessIndex"] = catalog.write_artifact(self.output, "mutated_service_index", index, count=len(index["pages"]))
        return changed

    def raw_reference(self, raw, *, uncompressed_bytes=None, prefix="raw_service_page"):
        blob = gzip.compress(raw, mtime=0)
        digest = hashlib.sha256(blob).hexdigest()
        path = self.output / f"{prefix}.{digest[:16]}.json.gz"
        path.write_bytes(blob)
        return {"file": path.name, "sha256": digest, "compressedBytes": len(blob),
                "uncompressedBytes": len(raw) if uncompressed_bytes is None else uncompressed_bytes,
                "recordCount": 1}

    def test_legacy_absent_or_null_optional_directory_is_not_a_complete_empty_library(self):
        manifest, located = write_fixture(self.output, [synthetic_series(1)])
        self.assertEqual(directory.validate_directory(self.output, manifest, located), [])
        manifest["originalPlatformIndex"] = None
        self.assertEqual(directory.validate_directory(self.output, manifest, located), [])

    def test_services_after_first_hundred_are_complete_without_home_hints(self):
        manifest, located = self.build()
        extension = manifest["originalPlatformIndex"]
        self.assertEqual({key: extension[key] for key in ("schemaVersion", "basis", "classificationPolicy", "complete")},
                         {"schemaVersion": 1, "basis": "original_networks", "classificationPolicy": 1, "complete": True})
        self.assertEqual({row["tmdbNetworkId"] for row in extension["entries"]}, {"213", "1024", "2552"})
        self.assertEqual(self.witness_rows(manifest, "1024", "hi")[0]["contentId"], "server_1:series:106")
        refs = directory.validate_directory(self.output, manifest, located)
        self.assertTrue(refs)
        self.assertEqual(len({ref["file"] for ref in refs}), len(refs))

    def test_multilingual_memberships_count_editions_and_works_separately(self):
        items = [synthetic_series(1, languages=("en", "hi"), tmdb_id="200001"),
                 synthetic_series(2, languages=("hi",), tmdb_id="200001"),
                 synthetic_series(3, languages=("und",), tmdb_id="200002")]
        manifest, located = self.build(items)
        entry = self.entry(manifest)
        self.assertEqual(entry["catalogEditionCount"], 3)
        self.assertEqual(entry["verifiedWorkCount"], 2)
        self.assertEqual(entry["byLanguage"]["hi"]["catalogEditionCount"], 2)
        self.assertEqual(entry["byLanguage"]["hi"]["verifiedWorkCount"], 1)
        self.assertEqual(sum(bucket["catalogEditionCount"] for bucket in entry["byLanguage"].values()), 4)
        self.assertEqual(set(entry["byLanguage"]), {"en", "hi", "und"})
        self.assertEqual(len({row["contentId"] for lang in ("en", "hi") for row in self.witness_rows(manifest, language=lang)}), 2)
        directory.validate_directory(self.output, manifest, located)

    def test_browse_keeps_adult_unknown_pending_while_discovery_counts_require_positive_inventory(self):
        items = [synthetic_series(1, episode_status="available"), synthetic_series(2, adult=True, episode_status="available"),
                 synthetic_series(3, adult=None, episode_status="available"), synthetic_series(4),
                 synthetic_series(5, episode_status="unavailable"), synthetic_series(6, episode_status="stale")]
        manifest, located = self.build(items)
        rows = self.witness_rows(manifest)
        self.assertEqual(len(rows), 6)
        self.assertEqual(self.entry(manifest)["byLanguage"]["en"]["discoveryEligibleEditionCount"], 2)
        by_id = {row["id"]: row for row in rows}
        for identifier in ("4", "5"):
            self.assertNotIn("discoveryAvailability", by_id[identifier])
        for identifier in ("1", "6"):
            self.assertEqual(by_id[identifier]["discoveryAvailability"], {"evidence": "provider_episode_inventory", "episodeCount": 1})
        for row in rows:
            self.assertFalse({"episodes", "episodeFiles", "availableEpisodeCount"} & row.keys())
        directory.validate_directory(self.output, manifest, located)

    def test_all_eight_v2_facts_are_explicit_including_unknown_aired_count(self):
        manifest, located = self.build([synthetic_series(1)])
        row = self.witness_rows(manifest)[0]
        self.assertTrue(V2_KEYS <= row.keys())
        self.assertIsNone(row["airedEpisodeCount"])
        self.assertEqual(row["seriesSource"], {"shardOrdinal": 0, "shardSha256": manifest["shards"][0]["sha256"]})
        for key in V2_KEYS:
            with self.subTest(key=key):
                item = synthetic_series(2)
                del item[key]
                m, loc = write_fixture(self.output, [item])
                with self.assertRaises(directory.DirectoryError):
                    directory.build_directory(m, loc, lambda prefix, payload, *, count: catalog.write_artifact(self.output, prefix, payload, count=count))

    def test_more_than_five_hundred_source_ordinals_remain_reachable(self):
        manifest, located = self.build([synthetic_series(number) for number in range(1, 503)], shard_size=1)
        bucket = self.entry(manifest)["byLanguage"]["en"]
        self.assertEqual(bucket["shardOrdinals"], list(range(502)))
        index = directory.read_witness_artifact(self.output, bucket["witnessIndex"], index=True)
        self.assertEqual(index["totalRecords"], 502)
        self.assertEqual(len(index["pages"]), 6)
        rows = self.witness_rows(manifest)
        self.assertEqual(len(rows), 502)
        self.assertEqual({row["seriesSource"]["shardOrdinal"] for row in rows}, set(range(502)))
        directory.validate_directory(self.output, manifest, located)

    def test_directory_literal_count_route_and_duplicate_tampering_is_rejected(self):
        manifest, located = self.build(shard_size=40)
        target = lambda extension: next(row for row in extension["entries"] if row["tmdbNetworkId"] == "213")
        changes = [lambda x: x.update(basis="regional_offers"), lambda x: x.update(classificationPolicy=2),
                   lambda x: x.update(complete=False), lambda x: x["entries"].append(copy.deepcopy(x["entries"][0])),
                   lambda x: target(x).update(catalogEditionCount=0),
                   lambda x: target(x).update(verifiedWorkCount=True),
                   lambda x: target(x)["byLanguage"]["en"].update(shardOrdinals=[0, 0]),
                   lambda x: target(x)["byLanguage"]["en"].update(shardOrdinals=[True]),
                   lambda x: target(x)["byLanguage"]["en"].update(shardOrdinals=[99999])]
        for number, change in enumerate(changes):
            with self.subTest(number=number):
                amended = copy.deepcopy(manifest)
                change(amended["originalPlatformIndex"])
                self.assert_invalid(amended, located)

    def test_sealed_page_identity_membership_locator_and_required_fact_tampering_is_rejected(self):
        manifest, located = self.build([synthetic_series(1)])
        changes = [lambda p: p.update(serverId="server_2"), lambda p: p.update(generatedAt="2026-11-28T00:00:00Z"),
                   lambda p: p.update(tmdbNetworkId="1024"), lambda p: p.update(language="hi"),
                   lambda p: p["items"][0].update(contentId="server_2:series:1"),
                   lambda p: p["items"][0].update(providerSeriesId="2"),
                   lambda p: p["items"][0].update(languages=["hi"]),
                   lambda p: p["items"][0]["originalPlatforms"][0].update(tmdbNetworkId="1024"),
                   lambda p: p["items"][0]["seriesSource"].update(shardOrdinal=1),
                   lambda p: p["items"][0]["seriesSource"].update(shardSha256="0" * 64),
                   lambda p: p["items"][0].pop("airedEpisodeCount"),
                   lambda p: p["items"][0].update(metadataMatch="matched_alias"),
                   lambda p: p["items"][0].update(tmdbId=100001),
                   lambda p: p["items"][0].update(tmdbId="0100001"),
                   lambda p: p["items"][0].update(metadataMatch="no_match")]
        for number, change in enumerate(changes):
            with self.subTest(number=number):
                self.assert_invalid(self.mutate_first_page(manifest, change), located)

    def test_duplicate_decoded_child_keys_are_rejected_even_when_values_are_equal(self):
        manifest, _ = self.build([synthetic_series(1)])
        bucket = self.entry(manifest)["byLanguage"]["en"]
        index = directory.read_witness_artifact(self.output, bucket["witnessIndex"], index=True)
        page = directory.read_witness_artifact(self.output, index["pages"][0], index=False)
        raw = catalog.json_bytes(page)
        duplicate = b'{"schemaVersion":1,' + raw[1:]
        with self.assertRaises(directory.DirectoryError):
            directory.read_witness_artifact(self.output, self.raw_reference(duplicate), index=False)

    def test_child_paths_hash_and_unicode_scalars_are_checked(self):
        manifest, _ = self.build([synthetic_series(1)])
        bucket = self.entry(manifest)["byLanguage"]["en"]
        index = directory.read_witness_artifact(self.output, bucket["witnessIndex"], index=True)
        ref = index["pages"][0]
        for path in ("../" + ref["file"], "https://example.invalid/" + ref["file"], "C:\\unsafe\\" + ref["file"]):
            with self.subTest(path=path), self.assertRaises(directory.DirectoryError):
                directory.read_witness_artifact(self.output, dict(ref, file=path), index=False)
        with self.assertRaises(directory.DirectoryError):
            directory.read_witness_artifact(self.output, dict(ref, sha256="0" * 64), index=False)
        page = directory.read_witness_artifact(self.output, ref, index=False)
        raw = catalog.json_bytes(page).replace(b'Synthetic series 1', b'\\ud800')
        with self.assertRaises(directory.DirectoryError):
            directory.read_witness_artifact(self.output, self.raw_reference(raw), index=False)

    def test_advertised_and_streamed_child_expansion_limits_precede_json_parsing(self):
        for is_index, maximum in ((False, 2 * 1024 * 1024), (True, 4 * 1024 * 1024)):
            for mode in ("advertised", "streamed"):
                raw = b'{}' if mode == "advertised" else b' ' * (maximum + 1)
                ref = self.raw_reference(raw, uncompressed_bytes=maximum + 1 if mode == "advertised" else maximum)
                with self.subTest(index=is_index, mode=mode):
                    with mock.patch.object(directory.json, "loads", side_effect=AssertionError("DOM parsing crossed the child expansion bound")):
                        with self.assertRaises(directory.DirectoryError):
                            directory.read_witness_artifact(self.output, ref, index=is_index)

    def test_only_exact_automatic_positive_status_id_pairs_count_as_verified_works(self):
        statuses = ("matched_id", "matched_search", "matched_poster", "no_match", "unavailable", "reviewed_correction")
        items = [synthetic_series(number, metadata_match=status,
                                 tmdb_id=None if status in {"no_match", "unavailable"} else str(200_000 + number))
                 for number, status in enumerate(statuses, 1)]
        manifest, located = self.build(items)
        self.assertEqual(self.entry(manifest)["catalogEditionCount"], 6)
        self.assertEqual(self.entry(manifest)["verifiedWorkCount"], 3)
        self.assertEqual(self.entry(manifest)["byLanguage"]["en"]["verifiedWorkCount"], 3)
        rows = self.witness_rows(manifest)
        self.assertEqual({row["metadataMatch"] for row in rows}, set(statuses))
        reviewed = next(row for row in rows if row["metadataMatch"] == "reviewed_correction")
        self.assertEqual(reviewed["tmdbId"], "200006")
        directory.validate_directory(self.output, manifest, located)

    def test_name_only_and_non_service_networks_remain_outside_service_membership(self):
        items = [synthetic_series(number) for number in range(1, 5)]
        items[0]["originalPlatforms"] = [{"name": "Netflix", "type": "streaming_service"}]
        items[1]["originalPlatforms"][0]["type"] = "network"
        items[2]["originalPlatforms"][0]["type"] = "tv_channel"
        manifest, located = self.build(items)
        self.assertEqual(self.entry(manifest)["catalogEditionCount"], 1)
        self.assertEqual([row["id"] for row in self.witness_rows(manifest)], ["4"])
        directory.validate_directory(self.output, manifest, located)

    def test_cumulative_caps_reject_complete_extensions_instead_of_truncating(self):
        cases = (
            ("MAX_SERVICES", 1, [synthetic_series(1), synthetic_series(2, network="1024")], 500),
            ("MAX_LANGUAGES_PER_SERVICE", 1, [synthetic_series(1, languages=("en", "hi"))], 500),
            ("MAX_LANGUAGE_BUCKETS", 1, [synthetic_series(1), synthetic_series(2, network="1024")], 500),
            ("MAX_ORDINAL_REFERENCES", 1, [synthetic_series(1), synthetic_series(2)], 1),
            ("MAX_OPTIONAL_INDEX_BYTES", 100, [synthetic_series(1)], 500),
            ("MAX_PAGES_PER_BUCKET", 1, [synthetic_series(number) for number in range(1, 102)], 500),
        )
        for name, maximum, items, shard_size in cases:
            with self.subTest(name=name):
                manifest, located = write_fixture(self.output, items, shard_size=shard_size)
                writes = []
                def write_child(prefix, payload, *, count):
                    writes.append(prefix)
                    return catalog.write_artifact(self.output, prefix, payload, count=count)
                with mock.patch.object(directory, name, maximum):
                    with self.assertRaises(directory.DirectoryError):
                        directory.build_directory(manifest, located, write_child)
                self.assertEqual(writes, [], "Complete optional preflight must precede all child writes")

    def test_optional_overflow_leaves_ordinary_series_dataset_browsable(self):
        items = [synthetic_series(1)]
        with mock.patch.object(directory, "MAX_OPTIONAL_INDEX_BYTES", 100):
            ref = catalog.write_dataset(self.output, "server_1", "series", items, NOW)
        manifest = catalog.read_artifact(self.output, ref)
        self.assertIsNone(manifest.get("originalPlatformIndex"))
        self.assertEqual(manifest["totalRecords"], 1)
        shard = catalog.read_artifact(self.output, manifest["shards"][0])
        self.assertEqual(shard["items"], items)

    def test_canonical_semantic_size_vectors_match_revision_three(self):
        vectors = [
            ({"schemaVersion": 1, "basis": "original_networks", "classificationPolicy": 1,
              "complete": True, "entries": []}, 101,
             "487b66fdf9f51cfa3d9aa7b137004420bd55c136c917a43324d87c3d68c810b7"),
            ({"z": [True, False, None, 0, 42], "a": 'A"\\\b\t\n\f\r\u0000\u001f/<>&éਪ\u2028\u2029😀'}, 81,
             "277ae082b23edd2fb5c8d7dc7d6c4eca5dfb4d823b773af1f2cdeac136827e4f"),
        ]
        for value, length, digest in vectors:
            with self.subTest(length=length):
                raw = directory.canonical_bytes(value)
                self.assertEqual(raw, catalog.json_bytes(value))
                self.assertEqual(len(raw), length)
                self.assertEqual(hashlib.sha256(raw).hexdigest(), digest)

    def test_invalid_utf8_and_noncanonical_numeric_tokens_are_rejected(self):
        with self.assertRaises(directory.DirectoryError):
            directory.read_witness_artifact(self.output, self.raw_reference(b'{"invalid":"\xff"}'), index=False)
        manifest, _ = self.build([synthetic_series(1, episode_status="available")])
        bucket = self.entry(manifest)["byLanguage"]["en"]
        index = directory.read_witness_artifact(self.output, bucket["witnessIndex"], index=True)
        page = directory.read_witness_artifact(self.output, index["pages"][0], index=False)
        original = catalog.json_bytes(page)
        for token in (b'1.0', b'1e0', b'-0', b'NaN', b'Infinity'):
            with self.subTest(token=token), self.assertRaises(directory.DirectoryError):
                raw = original.replace(b'"serverEpisodeCount":1', b'"serverEpisodeCount":' + token)
                self.assertNotEqual(raw, original)
                directory.read_witness_artifact(self.output, self.raw_reference(raw), index=False)

    def test_identical_final_sources_produce_identical_artifact_bytes(self):
        first, first_located = self.build(shard_size=50)
        second_output = self.output / "independent_output"
        second, second_located = build_fixture(second_output, golden_items(), shard_size=50)
        self.assertEqual(first, second)
        refs = directory.validate_directory(self.output, first, first_located)
        self.assertEqual(refs, directory.validate_directory(second_output, second, second_located))
        for ref in first["shards"] + refs:
            self.assertEqual((self.output / ref["file"]).read_bytes(), (second_output / ref["file"]).read_bytes())

    def test_foreign_source_identity_and_unsupported_match_literals_are_rejected(self):
        changes = [lambda row: row.update(contentId="server_2:series:1"),
                   lambda row: row.update(providerSeriesId="2"),
                   lambda row: row.update(metadataMatch="matched_alias"),
                   lambda row: row.update(metadataMatch="MATCHED_ID"),
                   lambda row: row.update(tmdbId=True),
                   lambda row: row.update(metadataMatch="unavailable"),
                   lambda row: row["originalPlatforms"][0].update(name="https://example.invalid/not-a-label")]
        for number, change in enumerate(changes):
            with self.subTest(number=number):
                row = synthetic_series(1)
                change(row)
                manifest, located = write_fixture(self.output, [row])
                with self.assertRaises(directory.DirectoryError):
                    directory.build_directory(manifest, located,
                        lambda prefix, payload, *, count: catalog.write_artifact(self.output, prefix, payload, count=count))

    def test_callback_io_failure_propagates_instead_of_pretending_optional_success(self):
        manifest, located = write_fixture(self.output, [synthetic_series(1)])
        def failed_writer(prefix, payload, *, count):
            raise OSError("Synthetic disk failure")
        with self.assertRaises(OSError):
            directory.build_directory(manifest, located, failed_writer)

    def test_valid_old_and_partial_source_dates_do_not_disable_complete_directory(self):
        old = synthetic_series(1)
        old["releaseDate"] = "1940-02-10"
        partial = synthetic_series(2)
        partial["releaseDate"] = "1976"
        manifest, located = self.build([old, partial])
        self.assertEqual(self.entry(manifest)["catalogEditionCount"], 2)
        rows = {row["id"]: row for row in self.witness_rows(manifest)}
        self.assertIn(rows["1"].get("releaseDate"), (None, "1940-02-10"))
        self.assertNotIn("releaseDate", rows["2"], "Do not invent a date for a year-only optional fact")
        self.assertEqual(partial["releaseDate"], "1976")
        directory.validate_directory(self.output, manifest, located)

    def test_finite_optional_rating_float_survives_witness_without_coercing_integer_facts(self):
        item = synthetic_series(1, episode_status="available")
        item["rating"] = 7.5
        manifest, located = self.build([item])
        row = self.witness_rows(manifest)[0]
        self.assertEqual(row["rating"], 7.5)
        self.assertEqual(type(row["serverEpisodeCount"]), int)
        directory.validate_directory(self.output, manifest, located)
        for field in ("airedEpisodeCount", "serverEpisodeCount", "availableEpisodeCount"):
            with self.subTest(field=field):
                invalid = synthetic_series(2, episode_status="available")
                invalid[field] = 1.0
                m, loc = write_fixture(self.output, [invalid])
                with self.assertRaises(directory.DirectoryError):
                    directory.build_directory(m, loc,
                        lambda prefix, payload, *, count: catalog.write_artifact(self.output, prefix, payload, count=count))

    def test_invalid_supplied_child_ratings_are_rejected_without_repair(self):
        manifest, _ = self.build([synthetic_series(1)])
        bucket = self.entry(manifest)["byLanguage"]["en"]
        index = directory.read_witness_artifact(self.output, bucket["witnessIndex"], index=True)
        page = directory.read_witness_artifact(self.output, index["pages"][0], index=False)
        raw = catalog.json_bytes(page)
        for token in (b'11', b'true', b'NaN', b'Infinity', b'-Infinity'):
            with self.subTest(token=token), self.assertRaises(directory.DirectoryError):
                invalid = raw.replace(b'"rating":7.5', b'"rating":' + token)
                self.assertNotEqual(invalid, raw)
                directory.read_witness_artifact(self.output, self.raw_reference(invalid), index=False)

    def test_route_only_directory_remains_complete_without_inventing_witness_admission(self):
        manifest, located = self.build([synthetic_series(1)])
        extension = manifest["originalPlatformIndex"]
        for entry in extension["entries"]:
            for bucket in entry["byLanguage"].values():
                del bucket["witnessIndex"]
        self.assertEqual(directory.validate_directory(self.output, manifest, located), [])
        self.assertIs(extension["complete"], True)
        self.assertEqual(self.entry(manifest)["byLanguage"]["en"]["shardOrdinals"], [0])

    def test_raw_inline_numeric_tokens_cannot_be_laundered_by_ordinary_manifest_parser(self):
        manifest, _ = self.build([synthetic_series(1)])
        raw = catalog.json_bytes(manifest)
        variants = [raw.replace(b'"shardOrdinals":[0]', b'"shardOrdinals":[-0]'),
                    raw.replace(b'"catalogEditionCount":1', b'"catalogEditionCount":1.0', 1),
                    raw.replace(b'"catalogEditionCount":1', b'"catalogEditionCount":1e0', 1)]
        for number, changed in enumerate(variants):
            with self.subTest(number=number):
                self.assertNotEqual(changed, raw)
                with self.assertRaises(directory.DirectoryError):
                    directory.validate_manifest_tokens(changed)
                ref = self.raw_reference(changed, prefix="sealed_series_manifest")
                with self.assertRaises(catalog.vod.CatalogBuildError):
                    catalog.read_artifact(self.output, ref)

    def test_raw_inline_duplicate_escaped_keys_and_invalid_unicode_are_rejected(self):
        manifest, _ = self.build([synthetic_series(1)])
        raw = catalog.json_bytes(manifest)
        duplicate = raw.replace(b'"originalPlatformIndex":{',
                                b'"originalPlatformIndex":{"b\\u0061sis":"original_networks",', 1)
        surrogate = raw.replace(b'"name":"Netflix"', b'"name":"\\ud800"', 1)
        for label, changed in (("decoded_duplicate", duplicate), ("unpaired_surrogate", surrogate)):
            with self.subTest(label=label):
                self.assertNotEqual(changed, raw)
                with self.assertRaises(directory.DirectoryError):
                    directory.validate_manifest_tokens(changed)
                with self.assertRaises(catalog.vod.CatalogBuildError):
                    catalog.read_artifact(self.output, self.raw_reference(changed, prefix="sealed_series_manifest"))

    def test_inline_token_domain_does_not_change_ordinary_sibling_floats_or_missing_extension(self):
        manifest, _ = self.build([synthetic_series(1)])
        raw = catalog.json_bytes(manifest)
        outside = b'{"outsideProbe":{"rating":7.5,"offset":-1,"negativeZero":-0,"exponent":1e0},' + raw[1:]
        self.assertIsNone(directory.validate_manifest_tokens(outside))
        decoded = catalog.read_artifact(self.output, self.raw_reference(outside, prefix="sealed_series_manifest"))
        self.assertEqual(decoded["outsideProbe"], {"rating": 7.5, "offset": -1, "negativeZero": 0, "exponent": 1.0})
        self.assertEqual(type(decoded["outsideProbe"]["rating"]), float)
        del manifest["originalPlatformIndex"]
        self.assertIsNone(directory.validate_manifest_tokens(catalog.json_bytes(manifest)))
        manifest["originalPlatformIndex"] = None
        self.assertIsNone(directory.validate_manifest_tokens(catalog.json_bytes(manifest)))

    def test_semantic_inline_byte_cap_does_not_measure_whitespace_or_escape_spelling(self):
        manifest, _ = self.build([synthetic_series(1)])
        canonical_length = len(directory.canonical_bytes(manifest["originalPlatformIndex"]))
        pretty = json.dumps(manifest, ensure_ascii=True, indent=8).encode("utf-8")
        self.assertGreater(len(pretty), canonical_length)
        with mock.patch.object(directory, "MAX_OPTIONAL_INDEX_BYTES", canonical_length):
            self.assertIsNone(directory.validate_manifest_tokens(pretty))
        with mock.patch.object(directory, "MAX_OPTIONAL_INDEX_BYTES", canonical_length - 1):
            with self.assertRaises(directory.DirectoryError):
                directory.validate_manifest_tokens(pretty)


if __name__ == "__main__":
    unittest.main()
