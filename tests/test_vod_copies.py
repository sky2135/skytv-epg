"""A copy of an identified movie or show takes its details."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_skytvplayer_catalog as app  # noqa: E402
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
        self.assertEqual(self.settled(panda, copy._replace(year="2023"), copy._replace(year=None)), {})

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
                                     "Unknown (2024)", *known], corrections=("1",))]
        ready = app._prefetch_metadata(groups, Client(), 1, None, None, client_factory=Client,
                                       session_factory=lambda *_args: Client())
        got = [ready.enrich(item, "movie") for item in groups[1]["prepared"]["normalized"][:3]]
        self.assertEqual([item["tmdbId"] for item in got], ["1011985", None, None])
        self.assertEqual(got[0]["matchStatus"], "matched_search")


if __name__ == "__main__":
    unittest.main()
