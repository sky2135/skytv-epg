"""Keep optional service children in the existing verified publication closure."""
from __future__ import annotations

import copy
import hashlib
import json
import random
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT / "scripts", ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import app_catalog_closure as closure
import build_skytvplayer_catalog as catalog
import series_service_directory as services
from test_skytvplayer_catalog import FakeTmdbClient, NOW, LATER, app_source


class ServiceClient(FakeTmdbClient):
    def enrich(self, item, kind):
        metadata = super().enrich(item, kind)
        if kind == "series" and metadata["matchStatus"] == "matched_id":
            metadata.update(originalPlatforms=[{"name": "Netflix", "type": "streaming_service",
                                               "tmdbNetworkId": "213"}],
                            seasonCount=1, episodeCount=1, airedEpisodeCount=None)
        return metadata


class ServiceDirectoryPublicationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def build(self, folder, now=NOW):
        output = self.root / folder / "skytvplayer"
        index = catalog.build(output, output.parent / "cache", [("server_1", app_source(), None)],
                              ServiceClient(), now)
        manifest = catalog.read_artifact(output, index["servers"][0]["series"])
        located = [(item, ordinal) for ordinal, reference in enumerate(manifest["shards"])
                   for item in catalog.read_artifact(output, reference)["items"]]
        return output, index, manifest, located

    def test_all_children_are_validated_and_in_publication_closure(self):
        output, _, manifest, located = self.build("current")
        references = services.validate_directory(output, manifest, located)
        self.assertTrue(references)
        graph = closure.collect_app_closure(output, expected_servers=("server_1",))
        for reference in references:
            self.assertEqual(graph["files"][reference["file"]], {
                "bytes": reference["compressedBytes"], "sha256": reference["sha256"]})

    def test_missing_child_rejects_existing_closure(self):
        output, _, manifest, located = self.build("missing")
        references = services.validate_directory(output, manifest, located)
        (output / references[-1]["file"]).unlink()
        with self.assertRaises(closure.ClosureError):
            closure.collect_app_closure(output, expected_servers=("server_1",))

    def test_retention_preserves_previous_manifest_child_graph(self):
        old, old_index, old_manifest, old_located = self.build("old")
        current, _, _, _ = self.build("current", LATER)
        old_children = services.validate_directory(old, old_manifest, old_located)
        closure.retain_app_closures(current, old, expected_servers=("server_1",))
        for reference in old_children:
            self.assertEqual(hashlib.sha256((current / reference["file"]).read_bytes()).hexdigest(),
                             reference["sha256"])
        old_graph = closure.collect_app_closure(current, expected_servers=("server_1",), index=old_index)
        self.assertTrue(all(ref["file"] in old_graph["files"] for ref in old_children))

    def test_optional_generation_leaves_source_shards_and_home_exactly_unchanged(self):
        enabled, index, manifest, _ = self.build("enabled")
        with mock.patch.object(services, "build_directory", side_effect=services.DirectoryError("bounds")):
            legacy, legacy_index, legacy_manifest, _ = self.build("omitted")
        self.assertNotIn("originalPlatformIndex", legacy_manifest)
        without_optional = copy.deepcopy(manifest)
        del without_optional["originalPlatformIndex"]
        self.assertEqual(without_optional, legacy_manifest)
        self.assertEqual(index["servers"][0]["home"], legacy_index["servers"][0]["home"])
        for reference in manifest["shards"]:
            self.assertEqual((enabled / reference["file"]).read_bytes(),
                             (legacy / reference["file"]).read_bytes())
        self.assertEqual(catalog.validate(legacy, expected_servers=("server_1",)), {"serverCount": 1})

    def test_io_failure_is_not_hidden_as_optional_omission(self):
        with mock.patch.object(services, "build_directory", side_effect=OSError("synthetic disk failure")):
            with self.assertRaises(OSError):
                self.build("disk-failure")

    def test_recursive_size_split_uses_final_shard_ordinals(self):
        from test_series_service_directory import synthetic_series
        randomizer = random.Random(412)
        items = [synthetic_series(number) for number in range(1, 13)]
        for item in items:
            item["overview"] = "".join(randomizer.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=400))
        output = self.root / "split"
        output.mkdir()
        with mock.patch.object(catalog, "MAX_SHARD_BYTES", 1200):
            reference = catalog.write_dataset(output, "server_1", "series", items, NOW)
        manifest = catalog.read_artifact(output, reference)
        self.assertGreater(len(manifest["shards"]), 1)
        located = [(item, ordinal) for ordinal, ref in enumerate(manifest["shards"])
                   for item in catalog.read_artifact(output, ref)["items"]]
        services.validate_directory(output, manifest, located)
        bucket = manifest["originalPlatformIndex"]["entries"][0]["byLanguage"]["en"]
        self.assertEqual(bucket["shardOrdinals"], list(range(len(manifest["shards"]))))

    def test_integrity_pins_directory_and_builder(self):
        manifest = json.loads((ROOT / "MATCHER_INTEGRITY.json").read_text(encoding="utf-8"))
        for name, key in (("series_service_directory.py", "seriesServiceDirectorySha256"),
                          ("build_skytvplayer_catalog.py", "appCatalogBuilderSha256")):
            self.assertEqual(manifest[key], hashlib.sha256((ROOT / "scripts" / name).read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
