import json
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_skytvplayer_catalog as app
import library_files
import vod_multi_audio as multi

NOW = "2026-12-26T06:00:00Z"
POTTER = {"id": "54158", "title": "Harry Potter (2026) [MULTI]"}


class NamesTooFewTests(unittest.TestCase):
    def test_the_label_of_a_copy_says_it(self):
        for title in ("Harry Potter (2026) [MULTI]", "Michael - 2026 | Dual Audio", "14 Blades - 2010 | Multi Audio",
                      "The Union - 2024 | MultiAudio", "House of the Dragon (2022) | 4K Multi Audio", "Label (Multi Language)",
                      "Thandel (2025)(Multi languages)", "Kireedam Multi Audio (2026)", "Furiosa (2024) (Hindi Multi Audio)",
                      "BG - Source Code (2011) DUAL.AUDIO", "FR - Le Message (1976) MULTI", "Shin.Ultraman.2022.1080p.x264.DUAL.2.0"):
            with self.subTest(title):
                self.assertTrue(multi.names_too_few(title, "HBO Max", ["en"]))
                self.assertTrue(multi.names_too_few(title, None, ["und"]))

    def test_a_name_or_a_word_about_subtitles_does_not(self):
        for title in ("Dual (2022)", "DE - Armitage III: Dual Matrix (2002)", "Not All Movies Are the Same: Dual - 2025 | Tamil",
                      "Doctor Strange in the Multiverse of Madness (2022)", "Multiplicity - 1996", "Dual Survival",
                      "EN - GUILTY GEAR STRIVE: DUAL RULERS (2025) (JP)", "ES - Shōgun [MULTI-SUB]", "EN - Suga (MULTI-SUBS) (2025) (NL)",
                      "EN - Secrets We Keep (MultiSubs) (2025)", "GR - Young Sheldon 2017–2023 (Multi-Sub)",
                      "Resurrection: Ertugrul HD - Turkish / Multi Subtitles", "Multi", "Dupahiya (Hindi)", "", None):
            with self.subTest(title):
                self.assertFalse(multi.names_too_few(title, "VOD - NETFLIX [MULTISUB]", ["en"]))

    def test_a_folder_counts_only_for_a_title_that_names_no_language(self):
        for folder in ("(MULTI LANGUAGE)", "NETFLIX (MULTI LANGUAGE)", "VOD | MultiAudio", "MULTI LANGUAGE | DUBBED", "Dual Audio"):
            with self.subTest(folder):
                self.assertTrue(multi.names_too_few("Top Boy", folder, ["en"]))
                self.assertTrue(multi.names_too_few("It Chapter Two (2019)", folder, ["en"]))
                self.assertFalse(multi.names_too_few("The Trap (Tamil)", folder, ["ta"]))
                self.assertFalse(multi.names_too_few("Dacoit (2026) [HIN]", folder, ["hi"]))
                self.assertFalse(multi.names_too_few("Visfot - 2024 | Hindi", folder, ["hi"]))
        for folder in ("NETFLIX [MULTISUB]", "NETFLIX [MULTI-SUB]", "ENGLISH | NETFLIX", "Multiverse", "", None):
            with self.subTest(folder):
                self.assertFalse(multi.names_too_few("Top Boy", folder, ["en"]))

    def test_two_named_languages_are_enough(self):
        self.assertFalse(multi.names_too_few("Jailer (2023) [MULTI]", "VOD | MultiAudio", ["ta", "hi"]))


class FileLanguagesTests(unittest.TestCase):
    def test_the_file_of_exactly_this_title(self):
        self.assertEqual(multi.file_languages("server_2", "series", POTTER), ["en", "hi", "kn", "ml", "ta", "te"])
        for server, kind, item in (("server_1", "series", POTTER), ("server_2", "movie", POTTER),
                                   ("server_2", "series", {**POTTER, "id": "54159"}),
                                   ("server_2", "series", {**POTTER, "title": "Another Show (2027) [MULTI]"})):
            with self.subTest(server=server, kind=kind, item=item):
                self.assertEqual(multi.file_languages(server, kind, item), [])

    def test_a_wrong_list_is_refused(self):
        document = json.loads(multi.DATA.read_text(encoding="utf-8"))
        multi._validate(document)
        row = document["files"][0]
        for wrong in ({**row, "languages": []}, {**row, "languages": ["en", "en"]}, {**row, "languages": ["en", "mul"]},
                      {**row, "readOn": "today"}, {**row, "title": " "}, {**row, "kind": "live"}, {**row, "url": "x"}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                multi._validate({**document, "files": [wrong]})
        with self.assertRaises(ValueError):
            multi._validate({**document, "files": [row, row]})


class CatalogueTests(unittest.TestCase):
    """What the build publishes, from the service's list to the small files of the apps."""

    class Client:
        def enrich(self, item, kind):
            return {"matchStatus": "matched_search", "tmdbId": "224377", "originalLanguage": "en"}

    def shows(self, server, *titles):
        rows = [{"series_id": number, "name": title, "category_id": "1"} for number, title in titles]
        source = {"get_series": rows, "get_series_categories": [{"category_id": "1", "category_name": "HBO Max"}], "series_details": {}}
        return {item["id"]: item for item in app.make_items(server, "series", source, {"items": {}}, self.Client(), NOW)}

    def movies(self, *titles):
        rows = [{"stream_id": number, "name": title, "category_id": "1"} for number, title in titles]
        source = {"get_vod_streams": rows, "get_vod_categories": [{"category_id": "1", "category_name": "VOD | MultiAudio"}]}
        return {item["id"]: item for item in app.make_items("server_2", "movie", source, {"items": {}}, self.Client(), NOW)}

    def test_harry_potter_is_two_choices(self):
        shows = self.shows("server_2", (54158, POTTER["title"]), (54159, "Harry Potter (2026) [ENG]"))
        both = shows["54158"]
        self.assertEqual((both["language"], both["languages"], both["languageSource"], both["languageListComplete"]),
                         ("mul", ["en", "hi", "kn", "ml", "ta", "te"], "provider_audio", True))
        self.assertEqual(shows["54159"]["languages"], ["en"])
        self.assertTrue(all(multi.FIELD not in item for item in shows.values()))

    def test_a_copy_that_nobody_read_is_marked_and_nothing_is_guessed(self):
        shows = self.shows("server_1", (1, "Harry Potter (2026) [MULTI]"), (2, "Harry Potter (2026) [ENG]"))
        self.assertEqual((shows["1"]["language"], shows["1"]["languages"], shows["1"][multi.FIELD]), ("en", ["en"], True))
        self.assertNotIn(multi.FIELD, shows["2"])
        movies = self.movies((3, "Before I Wake - 2016 | Multi Audio"), (4, "Dacoit (2026) [HIN]"))
        self.assertEqual((movies["3"]["languages"], movies["3"][multi.FIELD]), (["en"], True))
        self.assertNotIn(multi.FIELD, movies["4"])
        for item in (shows["1"], movies["3"]):
            self.assertIs(app.home_preview(item)[multi.FIELD], True)
            self.assertIs(library_files.saved_facts(item, "series" if "providerSeriesId" in item else "movies")[multi.FIELD], True)
        self.assertNotIn(multi.FIELD, library_files.saved_facts(movies["4"], "movies"))

    def test_only_a_right_mark_is_published(self):
        for item, right in (({"languages": ["en", "hi"]}, True), ({"languages": ["en"], multi.FIELD: True}, True),
                            ({"languages": ["und"], multi.FIELD: True}, True), ({"languages": ["en"], multi.FIELD: False}, False),
                            ({"languages": ["en", "hi"], multi.FIELD: True}, False)):
            with self.subTest(item):
                self.assertIs(multi.is_valid(item), right)


if __name__ == "__main__":
    unittest.main()
