"""A show in the folder of one network is that network's show."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_skytvplayer_catalog as app  # noqa: E402
from folder_networks import Show, settle  # noqa: E402


def details(identifier, network, votes=100, language="en", date="2015-01-01"):
    return {"tmdbId": str(identifier), "matchStatus": "matched_search", "originalLanguage": language,
            "originalPlatforms": [{"name": name} for name in network.split("/")] if network else [],
            "voteCount": votes, "releaseDate": date}


MISSING = {"tmdbId": None, "matchStatus": "no_match", "originalLanguage": None, "originalPlatforms": [],
           "voteCount": None, "releaseDate": None}
CHERNOBYL = details(87108, "HBO", 8657, date="2019-05-06")
RUSSIAN_CHERNOBYL = details(196108, "Wink", 6, "ru", "2022-03-30")


def folder(name, network, count=20, language="en"):
    """A folder in which ``count`` shows of one network are identified."""
    return [Show(f"server_1:series:{name}{number}", name, f"{name} {number}", f"{name} {number}".casefold(), None,
                 details(f"{sum(map(ord, name))}{number}", network, language=language)) for number in range(count)]


def show(content_id, where, title, found, year=None, name=None):
    return Show(content_id, where, title, name or title.casefold(), year, found)


class FolderNetworkTests(unittest.TestCase):
    def setUp(self):
        self.lists = folder("HBO MAX", "HBO") + folder("CBS", "CBS") + folder("Everything", "")
        # The right shows, identified in another list.
        self.lists += [show("server_2:series:1", "Everything", "Chernobyl", CHERNOBYL),
                       show("server_2:series:2", "Everything", "Luther", details(1426, "BBC One", 1303, date="2010-05-04")),
                       show("server_2:series:3", "Everything", "Holding", details(201, "CBS", 13, date="2022-03-14"))]

    def settled(self, *shows):
        return settle(self.lists + list(shows))

    def test_a_well_known_show_replaces_its_obscure_namesake(self):
        result = self.settled(show("a", "HBO MAX", "Chernobyl", RUSSIAN_CHERNOBYL, "2022"),
                              show("b", "HBO MAX", "Chernobyl (Hindi)", RUSSIAN_CHERNOBYL, "2022", "chernobyl"))
        self.assertEqual({key: value["tmdbId"] for key, value in result.items()}, {"a": "87108", "b": "87108"})
        self.assertEqual(result["a"]["matchStatus"], "matched_search")

    def test_a_foreign_namesake_gives_way_in_a_folder_of_one_language(self):
        turkish = details(202, "atv", 9, "tr", "2024-12-05")
        self.assertEqual(self.settled(show("a", "CBS", "Holding", turkish, "2024"))["a"]["tmdbId"], "201")

    def test_a_namesake_of_the_same_language_and_fame_stays(self):
        self.assertEqual(self.settled(show("a", "CBS", "Holding", details(203, "NBC", 9), "2024")), {})

    def test_the_folder_says_nothing_where_the_show_is_from_its_network_or_the_folder_is_mixed(self):
        self.assertEqual(self.settled(show("a", "HBO MAX", "Chernobyl", details(9, "HBO", 3), "2022"),
                                      show("b", "Everything", "Chernobyl", RUSSIAN_CHERNOBYL, "2022"),
                                      show("c", "CBS", "Chernobyl", RUSSIAN_CHERNOBYL, "2022")), {})

    def test_a_title_that_names_its_year_or_language_decides_itself(self):
        self.assertEqual(self.settled(show("a", "HBO MAX", "Chernobyl (2022)", RUSSIAN_CHERNOBYL, "2022", "chernobyl"),
                                      show("b", "HBO MAX", "Chernobyl [RUS]", RUSSIAN_CHERNOBYL, "2022", "chernobyl")), {})

    def test_an_unidentified_show_gets_the_network_show_of_its_year(self):
        found = self.settled(show("undated", "HBO MAX", "Chernobyl", MISSING),
                             show("near", "HBO MAX", "Chernobyl", MISSING, "2020"),
                             show("far", "HBO MAX", "Chernobyl", MISSING, "2022"),
                             show("other", "CBS", "Chernobyl", MISSING),
                             show("country", "HBO MAX", "Chernobyl (IT)", MISSING, None, "chernobyl"))
        self.assertEqual(sorted(found), ["near", "undated"])

    def test_two_shows_of_the_network_with_one_name_are_a_guess(self):
        self.lists.append(show("server_2:series:9", "Everything", "Chernobyl", details(5, "HBO", 50)))
        self.assertEqual(self.settled(show("a", "HBO MAX", "Chernobyl", RUSSIAN_CHERNOBYL, "2022")), {})

    def test_the_builder_uses_the_settled_show_for_this_row_only(self):
        rows = {"1": ("1", "Chernobyl"), "2": ("2", "Chernobyl"), "3": ("2", "Chernobyl (2019)")}
        rows.update({str(number): ("1", f"Series {number}") for number in range(10, 30)})
        found = {f"Series {number}": details(number, "HBO") for number in range(10, 30)}
        found.update({"Chernobyl": RUSSIAN_CHERNOBYL, "Chernobyl (2019)": CHERNOBYL})
        normalized = [{"id": key, "contentId": f"server_1:series:{key}", "title": title, "tmdbId": None, "releaseDate": None,
                       "category": {"id": where, "name": "HBO MAX" if where == "1" else "Mixed"},
                       "artwork": {"posterUrl": None}} for key, (where, title) in rows.items()]

        class Client:
            stats = {"requests": 0}
            max_requests, cache_dir, token, api_key, _now = 0, Path("/tmp/none"), "", "", None

            def __init__(self, *_args, **_kwargs):
                self.stats = {"requests": 0}

            def enrich(self, item, _kind):
                return dict(found[item["title"]])

            def close(self):
                pass

        group = {"serverId": "server_1", "kind": "series",
                 "prepared": {"normalized": normalized, "raw_rows": {}, "details": {}, "corrections": {}}}
        client = Client()
        ready = app._prefetch_metadata([group], client, 1, None, None, client_factory=Client,
                                       session_factory=lambda *_args: Client())
        got = {item["id"]: ready.enrich(item, "series")["tmdbId"] for item in normalized if item["id"] in {"1", "2", "3"}}
        self.assertEqual(got, {"1": "87108", "2": "196108", "3": "87108"})
        self.assertEqual((ready.show_ids["server_1:series:1"], ready.show_ids["server_1:series:2"]), ("87108", "196108"))


if __name__ == "__main__":
    unittest.main()
