from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import diagnose_vod_detail_fields as fields  # noqa: E402


class DetailFieldTests(unittest.TestCase):
    def test_counts_filled_identity_facts_only(self):
        payload = {"info": {"imdb_id": "tt0133093", "tmdb_id": "603", "plot": "A hacker learns the truth about his reality and joins a rebellion.",
                            "director": "Lana Wachowski", "cast": "Keanu Reeves", "releasedate": "1999-03-31",
                            "duration_secs": 8160, "genre": "Action", "country": "", "youtube_trailer": ""},
                   "movie_data": {"stream_id": 1, "name": "The Matrix"}}
        self.assertEqual(fields.detail_fields(payload),
                         {"imdbId", "tmdbId", "plot", "director", "cast", "year", "runtime", "genre"})

    def test_rejects_placeholders(self):
        payload = {"info": {"imdb_id": "N/A", "tmdb_id": "0", "plot": "n/a", "director": "", "duration": "0"}}
        self.assertEqual(fields.detail_fields(payload), set())
        self.assertEqual(fields.detail_fields(None), set())

    def test_sample_is_stable_and_split_by_list_tmdb_id(self):
        rows = [{"stream_id": str(index), **({"tmdb": "603"} if index % 2 else {})} for index in range(20)]
        first = fields._sample(rows, ("stream_id",), 3, "server_1:movie")
        self.assertEqual(first, fields._sample(list(reversed(rows)), ("stream_id",), 3, "server_1:movie"))
        self.assertEqual(len(first[0]), 3)
        self.assertTrue(all(not has for _id, has in first[0]))
        self.assertTrue(all(has for _id, has in first[1]))

    def test_workflow_offers_the_mode(self):
        text = (ROOT / ".github/workflows/provider-transport-diagnostics.yml").read_text(encoding="utf-8")
        self.assertIn("- vod_detail_fields", text)
        self.assertIn("scripts/diagnose_vod_detail_fields.py", text)


if __name__ == "__main__":
    unittest.main()
