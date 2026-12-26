import json
import unittest
from pathlib import Path

from scripts.vod_versions import copy_order, each_work_once, picture

CASES = json.loads((Path(__file__).resolve().parents[1] / "contracts" / "vod_versions_cases.json").read_text(encoding="utf-8"))


def copy(identifier, title, languages, category="ENGLISH | FHD 2026", tmdb="1", original="en"):
    return {"contentId": f"server_1:movie:{identifier}", "title": title, "languages": languages,
            "category": {"id": "1", "name": category}, "tmdbId": tmdb, "originalLanguage": original}


class VodVersionsTests(unittest.TestCase):
    def shown(self, copies, language=None):
        chosen = each_work_once(copies, lambda item: copy_order(item, language))
        return [item["contentId"].rsplit(":", 1)[1] for item in chosen]

    def test_reads_the_picture_like_every_app(self):
        for case in CASES["pictures"]:
            with self.subTest(case["title"]):
                self.assertEqual(picture(case["title"], case["category"]), case["quality"])

    def test_a_work_is_shown_in_its_own_language_and_best_picture(self):
        copies = [
            copy(1, "Spider-Man (2026) (Hindi)", ["en", "hi"], "ENGLISH | HINDI"),
            copy(2, "Spider-Man (2026)", ["en"]),
            copy(3, "Spider-Man (2026)", ["en"], "ENGLISH | 4K"),
            copy(4, "PT - Homem-Aranha (2026)", ["en", "pt"], "PORTUGAL 4K"),
        ]
        self.assertEqual(self.shown(copies), ["3"])
        self.assertEqual(self.shown(copies[:1] + copies[3:], "hi"), ["1"])
        self.assertEqual(self.shown(copies[:1]), ["1"])

    def test_a_plain_copy_stands_before_one_that_only_says_multi_audio(self):
        several = {**copy(1, "The Union - 2024 | 4K MultiAudio", ["en"]), "moreLanguages": True}
        self.assertEqual(self.shown([several, copy(2, "The Union - 2024", ["en"])]), ["2"])
        self.assertEqual(self.shown([several, copy(2, "The Union - 2024 | Hindi", ["hi"])]), ["1"])

    def test_a_cinema_recording_stands_for_a_work_only_when_nothing_else_does(self):
        recording = copy(1, "Dune: Part Three (2026) (CAM)", ["en"])
        self.assertEqual(self.shown([recording, copy(2, "Dune: Part Three (2026) (Hindi)", ["hi"], "HINDI")]), ["2"])
        self.assertEqual(self.shown([recording]), ["1"])

    def test_every_work_keeps_the_place_of_its_first_copy(self):
        copies = [copy(1, "Dune (2021) (CAM)", ["en"]), copy(2, "Elio (2025)", ["en"], tmdb="2"),
                  copy(3, "Dune (2021)", ["en"]), copy(4, "Clip", ["und"], tmdb=None, original=None),
                  copy(5, "Clip", ["und"], tmdb=None, original=None)]
        self.assertEqual(self.shown(copies), ["3", "2", "4", "5"])
        # In a row by date the newest copy stands for the work.
        self.assertEqual([item["contentId"][-1] for item in each_work_once(copies)], ["1", "2", "4", "5"])


if __name__ == "__main__":
    unittest.main()
