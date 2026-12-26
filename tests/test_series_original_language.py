from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_skytvplayer_catalog as app  # noqa: E402
from series_original_language import EnglishOriginals  # noqa: E402


def folder(name, english, other=0, unknown=0):
    """Unlabelled shows of one folder: made in English, made elsewhere, and unidentified."""
    return [("Show", name, original) for original, count in (("en", english), ("ko", other), (None, unknown))
            for _ in range(count)]


# Real folders of the three providers (Dec 2026), with their real numbers.
FOLDERS = [show for numbers in (
    ("ENGLISH | BBC", 60, 1, 6), ("ENGLISH | NETFLIX", 927, 670, 62), ("Netflix Series", 990, 461, 25),
    ("SRS - NETFLIX [MULTISUB]", 674, 669, 83), ("SRS - STRANE SERIJE [EXYU]", 742, 210, 27),
    ("SRS - AFRICA [AF]", 29, 3, 65), ("SouthAfrica Series", 19, 10, 38), ("EXPRESS TV", 0, 0, 9),
    ("Hindi SonyLiV", 2, 60, 20), ("Magnolia Network", 3, 0, 1),
) for show in folder(*numbers)]
IDENTIFIED = [
    ("EN - Stranger Things", "en", "2016-07-15"), ("Paradise", "en", "2025-01-26"),
    ("Dynasty (2017)", "en", "2017-10-11"), ("The Office", "en", "2005-03-24"), ("The Office", "hi", "2019-06-28"),
    ("The Pitt", "en", "2025-01-09"), ("Mo", "en", "2022-08-24"), ("Bordertown", "en", "1989-01-07"),
    ("Gentleman", "en", "1998-05-01"), ("Big Mouth", "en", "2017-09-29"),
]


class EnglishOriginalTests(unittest.TestCase):
    def setUp(self):
        self.originals = EnglishOriginals(FOLDERS, IDENTIFIED)

    def check(self, cases):
        for title, category, released, expected in cases:
            with self.subTest(title=title, category=category):
                self.assertEqual(self.originals.proof(title, category, released), expected)

    def test_a_country_label_names_an_english_speaking_country(self):
        self.check((
            ("The Office (U.S.)", "ENGLISH | NETFLIX", None, "country"),
            ("D+ - She-Hulk (US)", "SRS - DISNEY+ [MULTISUB]", None, "country"),
            ("The Secret Life Of 4 Year Olds (AU)", "Network 10", None, "country"),
            ("The Traitors US", "Peacock", None, "country"),
            ("Physical: 100 (KR)", "ENGLISH | BBC", None, None),
            ("Heated Rivalry (CA)", "Crave", None, None),  # Canada also makes shows in French.
            ("THIS IS US", "Family", None, None),          # The title itself, not a label.
        ))

    def test_a_folder_of_shows_made_in_english_speaks_for_the_rest(self):
        self.check((
            ("Celebrity Antiques Road Trip", "ENGLISH | BBC", None, "folder"),
            ("Bordertown", "ENGLISH | NETFLIX", "2016-10-16", None),  # Finnish; providers mix languages here.
            ("Muna Loko", "SRS - AFRICA [AF]", None, None),           # Hardly known to TMDB: local shows.
            ("Amanzi Endlini", "SouthAfrica Series", None, None),
            ("Home, Reimagined", "Magnolia Network", None, None),     # Three shows prove nothing.
        ))

    def test_a_name_known_only_as_english_speaks_for_the_same_show(self):
        self.check((
            ("NF - Stranger Things", "SRS - NETFLIX [MULTISUB]", None, "name"),
            ("EX - The Pitt (2025)", "SRS - STRANE SERIJE [EXYU]", None, "name"),
            ("Dynasty", "ENGLISH | NETFLIX", "2018-01-01", "name"),   # Release dates may differ by a year.
            ("Mo", "Netflix Series", "2022-08-24", "name"),
            ("Mo", "Netflix Series", None, None),                     # Too short without a year.
            ("Big Mouth", "Netflix Series", "2022-07-29", None),      # Another year, another show: Korean.
            ("The Office", "Netflix Series", None, None),             # Also made in Hindi.
            ("Paradise", "EXPRESS TV", None, None),                   # A Pakistani channel's own show.
            ("Gentleman", "Hindi SonyLiV", None, None),
        ))

    def test_nothing_overrides_another_language(self):
        self.check((
            ("The Traitors (US)", "Hindi TV Series", None, None),
            ("BG - South Park (US)", "SRS - BULGARIA [BG]", None, None),
            ("Stranger Things", "NETFLIX | TAMIL", None, None),
            ("Очень странные дела (US)", "ENGLISH | NETFLIX", None, None),
        ))


class CatalogTests(unittest.TestCase):
    """The published fields, through the step every server's list goes through."""

    def settle(self, rows, identified=(), movie=False):
        pending = [({"id": str(number), "title": title, "category": {"name": category}, "originalLanguage": original,
                     "releaseDate": None, "language": "und", "languages": ["und"]}, [], original is not None, False)
                   for number, (title, category, original) in enumerate(rows)]
        app.apply_provider_languages(pending, sorted({row[1] for row in rows}), movie, identified)
        return [item for item, *_rest in pending]

    def test_a_proven_show_is_published_as_an_english_original(self):
        unknown, *_rest = self.settle([("Celebrity Antiques Road Trip", "BBC iPlayer", None)]
                                      + [(f"Show {index}", "BBC iPlayer", "en") for index in range(20)])
        self.assertEqual({key: unknown[key] for key in ("language", "languages", "isMultilingual",
                                                        "languageListComplete", "languageSource", "originalLanguage")},
                         {"language": "en", "languages": ["en"], "isMultilingual": False,
                          "languageListComplete": True, "languageSource": "verified_original", "originalLanguage": None})
        app.validate_series_metadata(dict(unknown, originalPlatforms=[], airedEpisodeCount=None,
                                          serverEpisodeCount=None, episodeInventoryComplete=False,
                                          episodeInventoryCheckedAt=None))

    def test_only_unidentified_shows_without_a_label_change(self):
        rows = [("Peppa Pig (Hindi) (Kids)", "BBC iPlayer", None), ("Beck", "BBC iPlayer", "sv"),
                ("Orkestra", "BBC iPlayer", "af"), ("Mystery (Multi Audio)", "BBC iPlayer", None)]
        items = self.settle(rows + [(f"Show {index}", "BBC iPlayer", "en") for index in range(40)])
        self.assertEqual([item["language"] for item in items[:4]], ["hi", "sv", "und", "und"])

    def test_another_list_can_know_the_show_or_a_namesake(self):
        rows = [("Luther", "Dramas", None), ("Paradise", "Dramas", None)] + [
            (f"Show {index}", "Dramas", original) for index, original in enumerate(["en", "tr"] * 20)]
        known = [("Luther", "en", "2010-05-04"), ("Paradise", "en", "2025-01-26"), ("Paradise", "tr", "2022-01-01")]
        self.assertEqual([item["language"] for item in self.settle(rows)[:2]], ["und", "und"])
        self.assertEqual([item["language"] for item in self.settle(rows, known)[:2]], ["en", "und"])

    def test_english_stands_before_the_languages_of_the_subtitles(self):
        folder = "STRANE SERIJE [EXYU]"
        rows = [("The Rookie", folder, None), ("Crna svadba", folder, None), ("The Rookie (Hindi)", folder, None)] + [
            (f"Show {index}", folder, original) for index, original in enumerate(["en", "en", "es"] * 10)]
        items = self.settle(rows, [("The Rookie", "en", "2018-10-16")])
        self.assertEqual([item["languages"] for item in items[:4]],
                         [["en", "sr", "hr", "bs"], ["sr", "hr", "bs"], ["hi"], ["en", "sr", "hr", "bs"]])
        self.assertEqual((items[0]["language"], items[0]["languageSource"]), ("mul", "provider_multilingual"))

    def test_movies_are_not_guessed(self):
        movie, *_rest = self.settle([("Some Film (US)", "BBC iPlayer", None)]
                                    + [(f"Film {index}", "BBC iPlayer", "en") for index in range(20)], movie=True)
        self.assertEqual(movie["language"], "und")


if __name__ == "__main__":
    unittest.main()
