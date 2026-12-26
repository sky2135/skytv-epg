"""A copy of an identified movie or show takes its details."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_skytvplayer_catalog as app  # noqa: E402
import vod_title_names  # noqa: E402
from vod_copies import Title, settle  # noqa: E402


def details(identifier, votes=100, language="en", status="matched_id"):
    return {"tmdbId": str(identifier), "matchStatus": status, "originalLanguage": language,
            "voteCount": votes, "adult": False, "overview": f"About {identifier}"}


MISSING = {"tmdbId": None, "matchStatus": "no_match", "originalLanguage": None, "voteCount": None}


class CopyTests(unittest.TestCase):
    def setUp(self):
        # Twenty identified films in an English and in a Tamil category.
        self.lists = [Title(f"server_1:movie:{language}{n}", language, f"film {language} {n}", "2020", None,
                            details(f"{index}{n}", language=language))
                      for index, language in enumerate(("en", "ta"), 1) for n in range(20)]

    def settled(self, *titles):
        return {key: value["tmdbId"] for key, value in settle(self.lists + list(titles)).items()}

    def test_the_same_name_and_year_give_the_details(self):
        panda = Title("server_1:movie:1", "en", "kung fu panda 4", "2024", None, details(1011985, 3794))
        copy = Title("server_3:movie:9", "en", "kung fu panda 4", "2024", None, MISSING)
        found = settle([*self.lists, panda, copy])
        self.assertEqual(found, {copy.content_id: dict(
            panda.details, matchStatus="matched_search", rejectedIdentity=False)})
        # Neither another year nor a missing one is the same.
        self.assertEqual(self.settled(panda, copy._replace(year="2022"), copy._replace(year=None)), {})

    def test_two_works_of_one_name_and_year_prove_nothing(self):
        works = [Title(f"server_1:movie:{n}", "en", "the scorpion king", "2024", None, details(n)) for n in (1, 2)]
        self.assertEqual(self.settled(*works, Title("copy", "en", "the scorpion king", "2024", None, MISSING)), {})

    def test_a_work_in_a_language_the_category_does_not_hold_is_another_one(self):
        gold = Title("server_3:movie:1", "en", "gold", "2022", None, details(760747, 688))
        self.assertEqual(self.settled(gold, Title("tamil", "ta", "gold", "2022", None, MISSING),
                                      Title("english", "en", "gold", "2022", None, MISSING)), {"english": "760747"})

    def test_a_short_name_needs_a_known_work_and_a_long_one_no_category(self):
        blue = Title("server_3:movie:1", "en", "blue", "2024", None, details(5, 3))
        slayer = Title("server_3:movie:2", "en", "demon slayer infinity castle", "2025", None, details(6, 9, "ja"))
        self.assertEqual(self.settled(blue, slayer, Title("a", "en", "blue", "2024", None, MISSING),
                                      Title("b", "en", "demon slayer infinity castle", "2025", None, MISSING)),
                         {"b": "6"})

    def test_the_picture_decides_before_everything_else(self):
        blue = Title("server_3:movie:1", "en", "blue", "2024", "/blue.jpg", details(5, 3))
        other = Title("server_3:movie:2", "en", "harbour police", "2021", "/harbour.jpg", details(7))
        self.assertEqual(self.settled(
            blue, other, Title("own", "ta", "blue", "2024", "/blue.jpg", MISSING),
            Title("another", "en", "harbour police", "2021", "/blue.jpg", MISSING),
            Title("unknown", "en", "harbour police", "2021", "/new.jpg", MISSING)), {"own": "5", "unknown": "7"})

    def test_a_picture_that_came_with_a_refused_identity_shows_another_work(self):
        blue = Title("server_3:movie:1", "en", "blue", "2024", "/other.jpg", dict(details(5, 3), rejectedIdentity=True))
        self.assertEqual(self.settled(blue, Title("copy", "en", "blue", "2024", "/other.jpg", MISSING)), {})

    def test_a_refused_identity_does_not_come_back(self):
        panda = Title("server_1:movie:1", "en", "kung fu panda 4", "2024", None, details(1))
        self.assertEqual(self.settled(panda, Title(
            "copy", "en", "kung fu panda 4", "2024", None, dict(MISSING, rejectedIdentity=True))), {})


class SpellingTests(unittest.TestCase):
    """Names that a provider writes in its own way, as they stood in the lists of three servers on 26 December 2026."""

    def setUp(self):
        self.count = 0
        self.lists = [
            *(self.known(f"Film {language} {n}", "2020", f"{index}{n}", language, folder=language)
              for index, language in enumerate(("en", "tr", "ar"), 1) for n in range(20)),
            # A folder of Turkish shows has its share of others.
            *(self.known(f"Another Film {n}", "2020", f"9{n}", "en", folder="tr") for n in range(5))]

    def title(self, name, year, folder, details, *names, picture=None):
        self.count += 1
        return Title(f"server_1:movie:{self.count}", folder, app.exact_display_key(name), year, picture, details,
                     frozenset(words for each in (name, *names) for words in vod_title_names.spelled(each)))

    def known(self, name, year, identifier, language="en", votes=100, original=None, folder="en", **more):
        return self.title(name, year, folder, dict(
            details(identifier, votes, language), releaseDate=f"{year}-05-01", originalTitle=original or name, **more),
            original or name)

    def found(self, works, *copies):
        """The works that titles of (name, year, folder) take, in their order."""
        waiting = [self.title(*copy, MISSING) for copy in copies]
        settled = settle([*self.lists, *works, *waiting])
        return [settled[title.content_id]["tmdbId"] if title.content_id in settled else None for title in waiting]

    def test_signs_accents_and_spaces_do_not_make_another_name(self):
        self.assertEqual(self.found(
            [self.known("Don't Breathe 2", "2021", 1), self.known("Iron Man", "2008", 2), self.known("Çok Aşk", "2023", 3, "tr"),
             self.known("V/H/S/94", "2021", 4), self.known("Ehd-E-Wafa", "2019", 5)],
            ("Dont Breathe 2", "2021", "en"), ("Ironman", "2008", "en"), ("Cok Ask", "2023", "tr"), ("VHS94", "2021", "en"),
            ("Ehdewafa", "2019", "tr")), ["1", "2", "3", "4", "5"])
        self.assertEqual(self.found([self.known("Dangal", "2016", 1, original="दंगल"), self.known("Dangle", "2016", 2, original="दंगले")],
                                    ("दंगल", "2016", "en"), ("दंगले", "2016", "en")), ["1", "2"])

    def test_a_year_that_is_one_off_needs_the_only_and_a_known_work(self):
        works = [self.known("First Man", "2018", 1, votes=5940), self.known("The Surrogate", "2021", 2, votes=14),
                 self.known("Daisy Quokka: World's Scariest Animal", "2021", 3, votes=9),
                 self.known("Paradise", "2023", 4), self.known("Paradise", "2025", 5)]
        self.assertEqual(self.found(
            works, ("First Man", "2017", "en"), ("First Man", "2019", "en"), ("First Man", "2016", "en"),
            ("The Surrogate", "2020", "en"), ("Daisy Quokka Worlds Scariest Animal", "2020", "en"), ("Paradise", "2024", "en"),
            ("Paradise", "2025", "en")), ["1", "1", None, None, "3", None, "5"])

    def test_a_name_without_a_year_needs_the_only_work_of_a_language_that_is_at_home(self):
        works = [self.known("Mission: Impossible - The Final Reckoning", "2025", 1, votes=3452),
                 self.known("Kung Fu Panda 4", "2024", 2, votes=3794), self.known("Nadaan", "2025", 3, "tr", votes=1),
                 self.known("The Farmer Wants a Wife", "2012", 4, "hu", votes=2, original="Házasodna a gazda"),
                 self.known("Life of the Party", "2018", 5), self.known("Life of the Party", "2005", 6),
                 self.known("Yıldızlar Bana Uzak", "2023", 7, "tr", votes=2)]
        self.assertEqual(self.found(
            works, ("Mission Impossible The Final Reckoning", None, "en"), ("Kung Fu Panda 4", None, "en"), ("Nadaan", None, "tr"),
            ("The Farmer Wants a Wife", None, "en"), ("Life of the Party", None, "en"), ("Yildizlar Bana Uzak", None, "tr")),
            ["1", "2", None, None, None, "7"])

    def test_arabic_names_agree_without_the_words_for_film_series_and_dubbed(self):
        works = [self.known("الذئب الوحيد", "2022", 1, "tr", votes=5, original="Yalnız Kurt", folder="tr"),
                 self.known("العقدة", "2024", 2, "tr", votes=6, original="Düğüm", folder="tr"),
                 self.known("فيلا 69", "2013", 3, "ar", votes=11, folder="ar"), self.known("أحمد و أحمد", "2025", 4, "ar", votes=9, folder="ar"),
                 self.known("ولد الحمرية", "2002", 5, "ar", votes=0, folder="ar")]
        self.assertEqual(self.found(
            works, ("مسلسل الذئب الوحيد مدبلج", None, "tr"), ("الذئب الوحيد مترجم", None, "en"), ("مسلسل العقدة مدبلج", None, "tr"),
            ("مسلسل العقدة مدبلج", "2024", "tr"), ("فيلم فيلا ٦٩", None, "ar"), ("HDCAM فيلم أحمد وأحمد", "2025", "ar"),
            ("الفيلم المغربي ولد الحمرية", None, "ar")), ["1", None, None, "2", "3", "4", "5"])

    def test_the_picture_settles_any_spelling_and_an_adult_work_none(self):
        own = self.known("KAOS", "2024", 1)._replace(picture="/kaos.jpg")
        adult = self.known("Badshah Begum", "2022", 2, "tr", folder="tr", adult=True)
        waiting = [self.title("Kaos", None, "ar", MISSING, picture="/kaos.jpg"), self.title("Bad Shah Begum", "2022", "tr", MISSING)]
        self.assertEqual(settle([*self.lists[:-5], own, adult, *waiting]).keys(), {waiting[0].content_id})


class BuilderTests(unittest.TestCase):
    def test_every_server_gives_and_takes_and_corrections_stay(self):
        found = {f"Film Number {n} (2020)": details(n) for n in range(10, 30)}
        found["Kung Fu Panda 4 (2024)"] = details(1011985)

        class Client:
            stats = {"requests": 0}
            max_requests, cache_dir, token, api_key, _now = 0, Path("/tmp/none"), "", "", None

            def __init__(self, *_args, **_kwargs):
                self.stats = {"requests": 0}

            def enrich(self, item, _kind):
                return dict(found.get(item["title"], MISSING))

            def close(self):
                pass

        def group(server_id, titles, corrections=()):
            normalized = [{"id": str(n), "contentId": f"{server_id}:movie:{n}", "title": title, "tmdbId": None,
                           "releaseDate": None, "category": {"id": "1", "name": "Films"},
                           "artwork": {"posterUrl": None}} for n, title in enumerate(titles)]
            return {"serverId": server_id, "kind": "movie", "prepared": {
                "normalized": normalized, "raw_rows": {}, "details": {},
                "corrections": dict.fromkeys(corrections, {"metadata": {}})}}

        known = [title for title in found if title.startswith("Film")]
        groups = [group("server_1", list(found)),
                  group("server_3", ["PL - KUNG FU PANDA 4 (2024) AI", "Kung Fu Panda 4 (2024) [HEVC]",
                                     "Unknown (2024)", "EX - Kung-Fu Panda 4 (2024)", *known], corrections=("1",))]
        ready = app._prefetch_metadata(groups, Client(), 1, None, None, client_factory=Client,
                                       session_factory=lambda *_args: Client())
        got = [ready.enrich(item, "movie") for item in groups[1]["prepared"]["normalized"][:4]]
        self.assertEqual([item["tmdbId"] for item in got], ["1011985", None, None, "1011985"])
        self.assertEqual(got[0]["matchStatus"], "matched_search")


if __name__ == "__main__":
    unittest.main()
