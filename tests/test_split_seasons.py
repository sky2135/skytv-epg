from datetime import date, timedelta
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from split_seasons import seasons_elsewhere


def season(number, names, first=None, apart=7):
    """Episodes a week apart from [first] on. None as a name is an episode without one."""
    start = first and date.fromisoformat(first)
    return [{"seasonNumber": number, "episodeNumber": at,
             "airDate": start and (start + timedelta(days=apart * (at - 1))).isoformat(),
             "title": f"Show - S{number:02}E{at:02}" + (f" - {name}" if name else "")} for at, name in enumerate(names, 1)]


ONE = season(1, ["Pilot", "Two", "Three"], "2021-06-09")
TWO = season(2, ["Four", "Five", "Six"], "2023-10-05")
THREE = season(3, ["Seven", "Eight", "Nine"], "2025-10-05")


class SplitSeasonsTests(unittest.TestCase):
    def test_a_show_that_stands_in_two_uploads(self):
        # Cobra Kai on server 1: seasons 1 to 5 in one entry, season 6 in another.
        self.assertEqual({"a": {3: "b"}, "b": {1: "a", 2: "a"}}, seasons_elsewhere({"a": ONE + TWO, "b": THREE}))

    def test_a_show_that_stands_in_three_uploads(self):
        rest = [season(number, [f"Name {number} {at}" for at in range(3)], f"{2022 + number}-10-05") for number in range(3, 7)]
        entries = {"a": ONE + TWO + rest[0], "b": rest[1] + rest[2], "c": rest[3]}
        self.assertEqual({4: "b", 5: "b", 6: "c"}, seasons_elsewhere(entries)["a"])

    def test_nothing_to_add(self):
        self.assertEqual({}, seasons_elsewhere({"a": ONE + TWO, "b": ONE + TWO}))
        self.assertEqual({}, seasons_elsewhere({"a": ONE + TWO, "b": []}))

    def test_the_upload_with_most_episodes_of_the_season_is_named(self):
        entries = {"a": ONE, "b": ONE + TWO[:2], "c": TWO, "d": ONE + TWO}
        self.assertEqual("d", seasons_elsewhere(entries)["a"][2])

    def test_one_episode_name_can_come_back(self):
        # Loki starts and ends with "Glorious Purpose".
        again = season(2, ["Pilot", "Five", "Six"], "2023-10-05")
        self.assertEqual({2: "b"}, seasons_elsewhere({"a": ONE, "b": ONE + again})["a"])

    def test_one_season_split_into_two_is_not_a_second_season(self):
        # The same six episodes, once as one season and once as two.
        whole = season(1, ["Pilot", "Two", "Three", "Four", "Five", "Six"], "2021-06-09")
        halves = season(1, ["Pilot", "Two", "Three"], "2021-06-09") + season(2, ["Four", "Five", "Six"], "2021-06-30")
        self.assertEqual({}, seasons_elsewhere({"a": whole, "b": halves}))
        nameless = {name: [{**episode, "title": f"Show - S0{episode['seasonNumber']}E0{episode['episodeNumber']}"}
                           for episode in episodes] for name, episodes in (("a", whole), ("b", halves))}
        self.assertEqual({}, seasons_elsewhere(nameless))

    def test_languages_numbered_as_seasons_are_left_alone(self):
        # Server 2 has "Goli Soda Rising" as seasons 1 to 4: the same episodes in four languages, without names or dates.
        languages = [episode for number in range(1, 5) for episode in season(number, [None] * 3)]
        self.assertEqual({}, seasons_elsewhere({"a": season(1, [None] * 3), "b": languages}))

    def test_another_show_under_the_same_id_is_left_alone(self):
        remake = season(1, ["Dawn", "Dusk", "Night"], "2010-03-01") + season(2, ["Sea", "Sand", "Sun"], "2011-03-01")
        self.assertEqual({}, seasons_elsewhere({"a": ONE, "b": remake}))
        # Without a season in common, only the order of the dates can tell.
        self.assertEqual({}, seasons_elsewhere({"a": ONE, "b": season(2, ["Sea", "Sand", "Sun"], "2011-03-01")}))

    def test_a_year_does_not_continue_numbered_seasons(self):
        year = season(2023, ["Four", "Five", "Six"], "2023-10-05")
        self.assertEqual({}, seasons_elsewhere({"a": ONE, "b": year}))
        before = season(2022, ["One", "Two", "Three"], "2022-10-05")
        self.assertEqual({"a": {2023: "b"}, "b": {2022: "a"}}, seasons_elsewhere({"a": before, "b": year}))

    def test_specials_are_not_a_season(self):
        self.assertEqual({}, seasons_elsewhere({"a": ONE, "b": ONE + season(0, ["Making of"], "2021-12-01")}))

    def test_a_season_that_lacks_episodes_is_still_the_same_season(self):
        full = season(1, [f"Name {at} of ten" for at in range(10)], "2021-06-09") + TWO
        self.assertEqual({2: "b"}, seasons_elsewhere({"a": full[:6], "b": full})["a"])
        # An upload that says nothing about its episodes can be any of the show's versions.
        self.assertNotIn("a", seasons_elsewhere({"a": season(1, [None] * 10), "b": full}))

    def test_two_seasons_of_the_same_length_are_enough_without_dates_and_names(self):
        bare = [{**episode, "airDate": None, "title": ""} for episode in ONE + TWO]
        self.assertEqual({3: "b"}, seasons_elsewhere({"a": bare, "b": ONE + TWO + THREE})["a"])
        self.assertNotIn("a", seasons_elsewhere({"a": bare[:3], "b": ONE + TWO + THREE}))

    def test_the_list_of_tmdb_proves_a_season_without_dates_and_names(self):
        # Bridgerton on server 1: seasons 1 to 3 in one entry, 3 and the first episode of 4 in another.
        bare = {number: season(number, [None] * 8) for number in range(1, 4)}
        entries = {"a": bare[1] + bare[2] + bare[3], "b": bare[3] + season(4, [None])}
        self.assertEqual({}, seasons_elsewhere(entries))
        self.assertEqual({"a": {4: "b"}, "b": {1: "a", 2: "a"}}, seasons_elsewhere(entries, {"a": {1, 2, 3}, "b": {3, 4}}))
        # The Chestnut Man: one season in each.
        alone = {"a": season(1, [None] * 6), "b": season(2, [None] * 6)}
        self.assertEqual({}, seasons_elsewhere(alone))
        self.assertEqual({"a": {2: "b"}, "b": {1: "a"}}, seasons_elsewhere(alone, {"a": {1}, "b": {2}}))

    def test_the_list_of_tmdb_proves_nothing_about_another_entry_or_season(self):
        entries = {"a": season(1, [None] * 6), "b": season(2, [None] * 6) + season(3, [None] * 6)}
        for listed in ({}, {"a": {1}}, {"b": {2}}, {"a": {1}, "b": set()}):
            self.assertEqual({}, seasons_elsewhere(entries, listed))
        # Disenchantment: TMDB has three seasons, and this entry counts the last half of season 2 as a third.
        self.assertEqual({2: "b"}, seasons_elsewhere(entries, {"a": {1}, "b": {2}})["a"])

    def test_two_countries_under_one_id_are_two_shows(self):
        # Big Brother: season 20 of the British one and season 25 of the American one run in the same autumn.
        british = season(20, ["Launch", "Day 2", "Day 3"], "2023-10-08")
        american = season(2, ["Move in", "First vote", "Finale"], "2001-07-05") + season(25, ["A", "B", "C"], "2023-08-02")
        self.assertEqual({}, seasons_elsewhere({"a": british, "b": american}))
        # Celebrity Masterchef: season 1 of the Indian one is not seventeen seasons before the British one's.
        self.assertEqual({}, seasons_elsewhere({"a": ONE, "b": season(18, ["Heat", "Semi", "Final"], "2023-09-06")}))

    def test_a_season_that_starts_at_another_time_is_another_season(self):
        # The Upshaws: Netflix counts in parts, so season 3 is not the same one in both.
        parts = season(3, [None] * 3, "2023-02-16", apart=0)
        seasons = season(3, ["Seven", "Eight", "Nine"], "2023-08-17") + season(4, ["Ten", "Eleven", "Twelve"], "2025-01-09")
        self.assertEqual({}, seasons_elsewhere({"a": parts, "b": seasons}))

    def test_a_season_with_every_name_twice_is_left_alone(self):
        twice = season(2, ["Four", "Four", "Five", "Five", "Six", "Six"], "2023-10-05")
        self.assertEqual({}, seasons_elsewhere({"a": ONE, "b": ONE + twice}))


if __name__ == "__main__":
    unittest.main()
