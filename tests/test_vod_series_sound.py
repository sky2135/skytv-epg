from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_skytvplayer_catalog as app
import vod_series_sound as sound


def reply(*codes, **tags):
    """A provider's answer about a show, with the sound of each episode."""
    return {"episodes": {"1": [{"id": str(number), "info": {"audio": {"tags": {"language": code, **tags}}}}
                               for number, code in enumerate(codes)]}}


def shows(folder, originals, votes=40):
    return [({"id": f"{folder} {number}", "title": f"{folder} {number}", "category": {"name": folder},
              "originalLanguage": code, "voteCount": votes}, [], True, False) for number, code in enumerate(originals)]


class ReadingTests(unittest.TestCase):
    def test_episodes_are_counted_by_the_language_they_name(self):
        self.assertEqual(sound.read(reply(*["hin"] * 5, "eng", "und", "-", "jpn", "nob", "slv", "Hindi")),
                         {"episodes": 12, "languages": {"en": 1, "hi": 6, "ja": 1, "no": 1}})

    def test_several_tracks_count_once_each_and_odd_shapes_do_not_break(self):
        tracks = [{"tags": {"language": "kor"}}, {"tags": {"language": "eng"}}, {"tags": {"language": "eng"}}]
        rows = [{"info": {"audio": tracks}}, {"info": {"audio": {"tags": []}}}, {"info": {"audio": "aac"}},
                {"info": []}, {}, {"info": {"audio": [None, {"tags": {"language": 7}}]}}, "no episode"]
        self.assertEqual(sound.read({"episodes": rows}), {"episodes": 6, "languages": {"en": 1, "ko": 1}})
        for empty in (None, [], {}, {"episodes": []}, {"episodes": {"1": None}}, {"episodes": "none"}):
            with self.subTest(empty=empty):
                self.assertIsNone(sound.read(empty))

    def test_a_list_of_seasons_counts_all_their_episodes(self):
        rows = reply("hin", "eng", "und")["episodes"]
        episodes = [row for season in (rows.values() if isinstance(rows, dict) else [rows]) for row in season]
        self.assertEqual(sound.read({"episodes": [episodes[:1], episodes[1:], []]}), {"episodes": 3, "languages": {"en": 1, "hi": 1}})
        self.assertIsNone(sound.read({"episodes": [[], []]}))

    def test_only_what_a_reading_returns_is_valid(self):
        self.assertTrue(sound.is_valid(None) and sound.is_valid(sound.read(reply("eng", "und"))))
        for forged in ({}, {"episodes": 2}, {"episodes": 0, "languages": {}}, {"episodes": 2, "languages": {"en": 3}},
                       {"episodes": 2, "languages": {"xx": 1}}, {"episodes": True, "languages": {}}, [2, {}]):
            with self.subTest(forged=forged):
                self.assertFalse(sound.is_valid(forged))


class SpokenLanguageTests(unittest.TestCase):
    """What the sound of a show changes, by the folder it stands in."""

    ENGLISH = shows("ENGLISH | NETFLIX", ["en"] * 12 + ["ko"] * 4 + ["es"] * 4)

    def languages(self, others, show, heard):
        title, folder, original = show
        item = {"id": "show", "title": title, "category": {"name": folder}, "originalLanguage": original, "voteCount": 40}
        app.apply_provider_languages([*others, (item, [], original is not None, False)], [], False, (), {"show": heard})
        self.assertEqual(item["isMultilingual"], len(item["languages"]) > 1)
        return item["languages"]

    def test_a_dub_in_an_english_folder_is_found_in_both_languages(self):
        for title, original, codes, expected in (
                ("Squid Game", "ko", ["eng"] * 6, ["ko", "en"]),
                ("Goblin", "ko", ["hin"] * 16, ["ko", "hi"]),
                ("Boys Over Flowers", "ko", ["hin"] * 15 + ["-"] * 10, ["ko", "hi"]),
                ("Money Heist", "es", ["hin"] * 5 + ["eng"] * 5, ["es", "en", "hi"]),
                ("Demon Slayer", "ja", ["jpn"] * 18 + ["eng"] * 14 + ["spa"] * 2, ["ja", "en"]),
                ("One Piece", "ja", ["jpn"] * 62, ["ja"]),
                ("SPY x FAMILY", "ja", ["jpn"] * 32 + ["eng"] * 5, ["ja"]),
                ("Ragnarok", "no", ["nob"] * 6 + ["nor"] * 6 + ["eng"] * 6, ["no", "en"]),
                ("Chernobyl", "en", ["eng"] * 5, ["en"]), ("SAS Australia", "en", ["und"] * 10, ["en"]),
                ("The Protector 4", None, ["eng"] * 7, ["en"]), ("Hidden", None, ["fre"] * 12 + ["eng"] * 6 + ["und"] * 2, ["fr", "en"]),
                ("Is It Cake", None, ["und"], ["und"])):
            with self.subTest(title=title):
                self.assertEqual(self.languages(self.ENGLISH, (title, "ENGLISH | NETFLIX", original), sound.read(reply(*codes))),
                                 expected)

    def test_a_name_and_a_folder_of_one_language_come_first(self):
        for title, folder, codes, expected in (
                ("Mr. Queen (English)", "ENGLISH | NETFLIX", ["hin"], ["en"]),
                ("Kitchen Stories", "SURYA MALAYALAM", ["tam"] * 7 + ["eng"] * 6, ["ml"]),
                ("Mongolmoyee Maa Sheetala", "SUN BANGLA", ["tam"], ["bn"])):
            with self.subTest(title=title):
                self.assertEqual(self.languages(self.ENGLISH, (title, folder, None), sound.read(reply(*codes))), expected)

    def test_english_that_programs_write_by_themselves_is_not_believed(self):
        for folder, originals, original, expected in (
                ("PTV HOME", ["ur"] * 12, "tr", ["tr"]), ("MX PLAYER", ["hi"] * 12 + ["en"] * 6, "ko", ["ko"]),
                ("Small", ["en"] * 8, "ko", ["ko"]), ("SERIES [MK]", ["en"] * 20, "tr", ["tr"]),
                ("SERIES [IS]", ["en"] * 20, None, ["und"]), ("SERIES [MULTISUB]", ["en"] * 20, "tr", ["tr", "en"])):
            with self.subTest(folder=folder):
                self.assertEqual(self.languages(shows(folder, originals), ("Show", folder, original),
                                                sound.read(reply(*["eng"] * 9))), expected)

    def test_another_language_needs_two_shows_of_it_in_the_folder(self):
        # Gemini is a Telugu channel, but its files say Tamil like all files of that network.
        gemini = shows("GEMINI", ["te"] * 3 + ["mr"])
        self.assertEqual(self.languages(gemini, ("Bhamalu", "GEMINI", None), sound.read(reply(*["tam"] * 9))), ["und"])
        soaps = shows("Daily Soap", ["hi"] * 6 + ["en"] * 3 + ["kn"] * 2 + ["bn"])
        for code, expected in (("kan", ["kn"]), ("hin", ["hi"]), ("ben", ["und"])):
            with self.subTest(code=code):
                self.assertEqual(self.languages(soaps, ("Soap", "Daily Soap", None), sound.read(reply(*[code] * 9))), expected)
        # One episode of many says nothing.
        self.assertEqual(self.languages(soaps, ("Soap", "Daily Soap", None), sound.read(reply("hin", *["und"] * 60))), ["und"])
        # The languages which names give the shows of a folder count too.
        dubs = shows("DRAMA", ["ko"] * 5 + ["zh"] * 5)
        for row in dubs[:2]:
            row[0]["title"] += " (Hindi)"
        self.assertEqual(self.languages(dubs, ("Vincenzo", "DRAMA", "ko"), sound.read(reply(*["hin"] * 9))), ["ko", "hi"])

    def test_shows_worth_asking_have_no_language_or_may_be_dubbed(self):
        rows = [*self.ENGLISH, *shows("HUM TV", ["ur"] * 12), *shows("SERIES [IS]", [None] * 2)]
        app.apply_provider_languages(rows, [], False)
        published = [dict(row[0], metadataMatch="matched_title" if row[0]["originalLanguage"] else "no_match") for row in rows]
        published += [{"id": "unknown", "title": "Unknown", "category": None, "languages": ["und"], "languageSource": "unknown"},
                      dict(published[12], id="named", languages=["ko", "en"], languageSource="provider_multilingual")]
        self.assertEqual(sound.worth_asking(published),
                         {"unknown", *(f"ENGLISH | NETFLIX {number}" for number in range(12, 20))})


if __name__ == "__main__":
    unittest.main()
