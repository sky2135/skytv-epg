import json
import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_skytvplayer_catalog as app
import library_files
import vod_file_languages as files

SIX = ["en", "hi", "kn", "ml", "ta", "te"]
POTTER = {"id": "54158", "title": "Harry Potter (2026) [MULTI]"}


class FileLanguagesTests(unittest.TestCase):
    def test_the_file_of_exactly_this_title(self):
        title, other = "Harry Potter (2026) [MULTI]", "Another Show (2027) [MULTI]"
        for wanted in (("server_2", "series", "54158", title), ("server_2", "series", "54158", other, title)):
            with self.subTest(wanted):
                self.assertEqual(files.file_languages(*wanted), SIX)
        for wanted in (("server_1", "series", "54158", title), ("server_2", "movie", "54158", title),
                       ("server_2", "series", "54159", title), ("server_2", "series", "54158", other)):
            with self.subTest(wanted):
                self.assertEqual(files.file_languages(*wanted), [])

    def test_a_wrong_list_is_refused(self):
        document = json.loads(files.DATA.read_text(encoding="utf-8"))
        files._validate(document)
        row = document["files"][-1]
        for wrong in ({**row, "languages": []}, {**row, "languages": ["en", "en"]}, {**row, "languages": ["en", "mul"]},
                      {**row, "readOn": "today"}, {**row, "title": " "}, {**row, "kind": "live"}, {**row, "url": "x"}):
            with self.subTest(wrong), self.assertRaises(ValueError):
                files._validate({**document, "files": [wrong]})
        with self.assertRaises(ValueError):
            files._validate({**document, "files": [row, row]})

    def test_a_movie_has_the_languages_of_its_file(self):
        title = "Night of the Killer Bears - 2022 | Multi Audio"

        class Client:
            def enrich(self, item, kind):
                return {"matchStatus": "matched_search", "tmdbId": "945729", "originalLanguage": "th", "title": title}

        def movie(number, category, name=title):
            source = {"get_vod_streams": [{"stream_id": number, "name": name,
                                           "category_id": "1", "container_extension": "mkv"}],
                      "get_vod_categories": [{"category_id": "1", "category_name": category}]}
            return app.make_items("server_2", "movie", source, {"items": {}}, Client(), "2026-12-28T12:00:00Z")[0]

        for category in ("VOD | MultiAudio", "HINDI | MOVIES"):
            with self.subTest(category):
                read = movie(2618873, category)
                self.assertEqual((read["language"], read["languages"]), ("mul", ["en", "hi", "ta", "te"]))
        self.assertEqual(movie(2618874, "VOD | MultiAudio")["languages"], ["th"])
        # The provider's name for it is another film, and the guide corrected that.
        self.assertEqual(movie(2618873, "VOD | MultiAudio", "Killer - 2019 | Multi Audio")["languages"], ["en", "hi", "ta", "te"])

    def test_both_copies_of_harry_potter_can_be_chosen(self):
        """From the service's list to what the apps get: two sets of languages are two choices."""
        class Client:
            def enrich(self, item, kind):
                return {"matchStatus": "matched_search", "tmdbId": "224377", "originalLanguage": "en"}

        def shows(server):
            rows = [{"series_id": 54158, "name": POTTER["title"], "category_id": "1"},
                    {"series_id": 54159, "name": "Harry Potter (2026) [ENG]", "category_id": "1"}]
            source = {"get_series": rows, "get_series_categories": [{"category_id": "1", "category_name": "HBO Max"}],
                      "series_details": {}}
            return {item["id"]: item for item in
                    app.make_items(server, "series", source, {"items": {}}, Client(), "2026-12-26T06:00:00Z")}

        read = shows("server_2")
        self.assertEqual((read["54158"]["language"], read["54158"]["languages"], read["54158"]["languageSource"],
                          read["54158"]["languageListComplete"]), ("mul", SIX, "provider_audio", True))
        self.assertEqual(library_files.saved_facts(read["54158"], "series")["languages"], SIX)
        self.assertEqual(app.home_preview(read["54158"])["languages"], SIX)
        self.assertEqual(read["54159"]["languages"], ["en"])
        self.assertEqual([item["languages"] for item in shows("server_1").values()], [["en"], ["en"]])


if __name__ == "__main__":
    unittest.main()
