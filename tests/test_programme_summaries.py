import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import programme_summaries as summaries

NOW = 1_797_959_895


def programme(start, stop, description=None, *, title="Evening News", source="epgshare"):
    row = {"start": NOW + start, "stop": NOW + stop, "title": title, "categories": [], "sourceType": source}
    if description is not None:
        row["description"] = description
    return row


class ProgrammeSummariesTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.epg = Path(temporary.name)

    def write_guide(self, programmes, server="server_1"):
        guide = {"schemaVersion": 2, "serverId": server, "generatedAt": NOW, "programmes": programmes}
        (self.epg / f"{server}_epg_v2.json.gz").write_bytes(gzip.compress(json.dumps(guide).encode()))

    def shard(self, key):
        path = self.epg / "server_1_summaries" / summaries.shard_name(summaries.shard_of(key))
        return json.loads(gzip.decompress(path.read_bytes()))

    def test_the_app_finds_a_channel_in_the_file_its_key_names(self):
        self.write_guide({"CNN.us": [programme(-60, 600, "The day's top stories.")],
                          "ਪੰਜਾਬੀ.in": [programme(600, 1200, "Songs and news from Punjab.")]})
        self.assertEqual(0, summaries.main(["build", "--epg-dir", str(self.epg)]))
        self.assertEqual([[NOW - 60, "The day's top stories."]], self.shard("CNN.us")["summaries"]["CNN.us"])
        self.assertIn("ਪੰਜਾਬੀ.in", self.shard("ਪੰਜਾਬੀ.in")["summaries"])
        self.assertEqual(64, len(list((self.epg / "server_1_summaries").iterdir())))

    def test_the_file_number_never_changes(self):
        # The app has the same numbers in ProgrammeSummariesTest.kt.
        self.assertEqual([24, 53, 45], [summaries.shard_of(key) for key in ("CNN.us", "Zee.Punjabi.in", "ਪੰਜਾਬੀ.in")])

    def test_text_that_says_nothing_is_left_out(self):
        for text in (None, "", "News.", "No Desription Available.", "No information available",
                     "'S1/E357'.", "Evening News at Six."):
            row = programme(0, 60, text, title="Evening News at Six")
            self.assertIsNone(summaries.summary_text(row), text)
        self.assertIsNone(summaries.summary_text(
            programme(0, 60, "Check this channel again for the next event.", source="synthetic")))

    def test_noise_in_front_is_removed_and_real_text_is_kept(self):
        self.assertEqual("Go beyond the headlines.", summaries.summary_text(
            programme(0, 60, "'S1/E357'. Go beyond\n the headlines.")))
        self.assertEqual("The latest news from the BBC.", summaries.summary_text(
            programme(0, 60, ". The latest news from the BBC.")))
        kept = "No description could do this film justice, critics said at its premiere."
        self.assertEqual(kept, summaries.summary_text(programme(0, 60, kept)))

    def test_long_text_ends_on_a_whole_word(self):
        text = summaries.summary_text(programme(0, 60, "wonderful story " * 40))
        self.assertLessEqual(len(text), summaries.MAX_CHARACTERS + 1)
        self.assertTrue(text.endswith(("wonderful…", "story…")))

    def test_only_what_can_be_on_before_the_next_guide_is_included(self):
        self.write_guide({"A": [programme(-600, 0, "Finished before now."), programme(0, 60, "On at the moment."),
                                programme(37 * 3600, 38 * 3600, "The day after tomorrow.")]})
        summaries.main(["build", "--epg-dir", str(self.epg)])
        self.assertEqual([[NOW, "On at the moment."]], self.shard("A")["summaries"]["A"])

    def test_a_site_without_summaries_is_valid_and_a_damaged_set_is_not(self):
        self.assertEqual(0, summaries.main(["validate", "--epg-dir", str(self.epg)]))
        self.write_guide({"A": [programme(0, 60, "On at the moment.")]})
        summaries.main(["build", "--epg-dir", str(self.epg)])
        path = self.epg / "server_1_summaries" / "05.json.gz"
        original = path.read_bytes()
        path.write_bytes(original + b"x")
        self.assertEqual(1, summaries.main(["validate", "--epg-dir", str(self.epg)]))
        path.unlink()
        self.assertEqual(1, summaries.main(["validate", "--epg-dir", str(self.epg)]))
        path.write_bytes(original)
        self.assertEqual(0, summaries.main(["validate", "--epg-dir", str(self.epg)]))
        (self.epg / "server_1_summaries_manifest.json").unlink()
        self.assertEqual(1, summaries.main(["validate", "--epg-dir", str(self.epg)]))


if __name__ == "__main__":
    unittest.main()
