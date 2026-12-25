"""A guide the app would throw away never reaches viewers."""
from __future__ import annotations

import contextlib
import gzip
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import app_guide_check as check  # noqa: E402
import build_epg_streaming as builder  # noqa: E402
from tests.test_tivimate_guide_connections import NOW, mapping  # noqa: E402

TIMES = {"generatedAt": NOW, "windowStart": NOW - 3600, "windowEnd": NOW + 86400}


class PublishedGuideTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.public = Path(folder.name)
        self.epg = self.public / "EPG"
        self.epg.mkdir()
        for server in check.SERVERS:
            self.publish(server)

    def publish(self, server="server_3", programmes=None, guide=None, **manifest):
        """Three channels with two guides; the manifest counts every row, as a build does."""
        programmes = programmes or {"A": [[NOW, NOW + 60, "News"], [NOW + 60, NOW + 120, "Sport"]],
                                    "B": [[NOW, NOW + 60, "Film"]]}
        channels = {"1": "A", "2": "A", "3": "B"}
        content = {"schemaVersion": 1, "serverId": server, **TIMES, "streamToEpg": channels,
                   "programmes": programmes, "streamLogos": {}, **(guide or {})}
        data = gzip.compress(json.dumps(content).encode())
        (self.epg / f"{server}_epg.json.gz").write_bytes(data)
        (self.epg / f"{server}_epg_manifest.json").write_text(json.dumps({
            "schemaVersion": 1, "serverId": server, **TIMES, "dataFile": f"{server}_epg.json.gz",
            "dataSha256": hashlib.sha256(data).hexdigest(), "compressedBytes": len(data),
            "programmeRows": sum(map(len, programmes.values())), "mappedStreams": 3,
            "streamsWithProgrammes": sum(key in programmes for key in channels.values()), **manifest}))

    def faults(self):
        return check.guide_faults(self.epg, "server_3")

    def run_check(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = check.main(["--public-dir", str(self.public)])
        return code, out.getvalue()

    def test_a_good_guide_passes(self):
        self.assertEqual((self.faults(), self.run_check()[0]), ([], 0))

    def test_one_programme_the_app_skips_stops_the_publish(self):
        for row in ([NOW, NOW, "No length"], [NOW, NOW - 60, "Ends before it starts"], [NOW, NOW + 60, " \u00a0"],
                    [NOW, NOW + 60, None]):
            with self.subTest(row=row):
                self.publish(programmes={"A": [[NOW, NOW + 60, "News"], row], "B": [[NOW, NOW + 60, "Film"]]})
                self.assertEqual(self.faults(), [
                    "programmeRows is 3 in the manifest, but the app counts 2; it skips rows of A"])
                code, printed = self.run_check()
                self.assertEqual(code, 1)
                self.assertIn("::error::The app would refuse the guide of server_3", printed)

    def test_a_guide_and_manifest_of_two_builds_stop_the_publish(self):
        for change, fault in (
                ({"windowEnd": NOW}, "windowEnd differs from the manifest"),
                ({"generatedAt": NOW - 1}, "generatedAt differs from the manifest"),
                ({"mappedStreams": 4}, "mappedStreams is 4 in the manifest, but the app counts 3"),
                ({"streamsWithProgrammes": 2}, "streamsWithProgrammes is 2 in the manifest, but the app counts 3"),
                ({"compressedBytes": 1}, "size or checksum in the manifest are of another file")):
            with self.subTest(change=change):
                self.publish(**change)
                self.assertEqual(self.faults(), [fault])

    def test_a_guide_without_programmes_for_a_channel_still_opens(self):
        self.publish(programmes={"A": [[NOW, NOW + 60, "News"]]})
        self.assertEqual(self.faults(), [])

    def test_limits_of_the_app(self):
        with mock.patch.object(check, "MAX_PROGRAMMES", 2):
            self.assertEqual(self.faults(), ["3 programmes for 3 channels are too many"])
        with mock.patch.object(check, "MAX_EXPANDED_BYTES", 10):
            self.assertIn("the unpacked guide is", self.faults()[0])

    def test_another_or_missing_server_stops_the_publish(self):
        self.publish(guide={"serverId": "server_1"})
        self.assertEqual(self.faults(), ["it is schema 1 of server_1"])
        (self.epg / "server_2_epg_manifest.json").unlink()
        self.assertEqual(self.run_check()[0], 1)

    def test_the_live_build_and_every_publish_run_the_check(self):
        script = (ROOT / "scripts/check_publication.sh").read_text()
        live = script[script.index('if [[ "$component" != vod ]]'):script.index('if [[ "$component" != live ]]')]
        self.assertIn("python scripts/app_guide_check.py --public-dir public\n", live)
        for workflow, component in (("main.yml", "live"), ("publish-component.yml", "all")):
            text = (ROOT / ".github/workflows" / workflow).read_text()
            self.assertIn(f"run: bash scripts/check_publication.sh {component}\n", text)


class BuiltGuideTests(unittest.TestCase):
    def test_programmes_the_app_skips_stay_out_of_file_and_count(self):
        with tempfile.TemporaryDirectory() as folder:
            db = builder.create_database(Path(folder) / "guide.sqlite")
            self.addCleanup(db.close)
            row = mapping(action="AUTO_EPGSHARE", enabled="TRUE", epg_id="Sky.uk", epg_source="epgshare01")
            key = (row.source_key, row.schedule_channel_key)
            db.executemany("INSERT INTO programmes VALUES(?,?,?,?,?,'','','[]',0,'{}')", [
                (*key, NOW, NOW + 1800, "News"), (*key, NOW + 1800, NOW + 1800, "No length"),
                (*key, NOW + 3600, NOW + 1900, "Ends before it starts"), (*key, NOW + 1800, NOW + 3600, " "),
                (*key, NOW + 3600, NOW + 7200, "Sport")])
            for version in (builder.APP_SCHEMA_VERSION, builder.RICH_APP_SCHEMA_VERSION):
                path = Path(folder) / f"guide-{version}.json.gz"
                counts = builder.write_app_epg(
                    destination=path, rows=[row], connection=db, generated_at=NOW, window_start=NOW - 3600,
                    window_end=NOW + 86400, icon_overrides=builder.empty_icon_overrides(), schema_version=version)
                guide = json.loads(gzip.decompress(path.read_bytes()))
                (rows,) = guide["programmes"].values()
                titles = [item["title"] if version == builder.RICH_APP_SCHEMA_VERSION else item[2] for item in rows]
                self.assertEqual((titles, counts["programmeRows"]), (["News", "Sport"], 2))


if __name__ == "__main__":
    unittest.main()
