import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import episode_names
from episode_names import (ListedSeason, ListedShow, listed_seasons, name_parts, named_alike, real_name, real_story,
                           states_another_number, story_parts)
from season_numbering import read_seasons
from vod_tmdb import TmdbClient

TODAY = "2026-12-25"
WEEKLY = ["2009-03-08", "2009-03-15", "2009-03-22", "2009-03-29"]
NAMES = ["Seven Thirty-Seven", "Grilled", "Bit by a Dead Bee", "Down"]


def listed(names=NAMES, dates=WEEKLY):
    """TMDB's answer for a season."""
    return {"episodes": [{"episode_number": number, "name": name, "air_date": day}
                         for number, (name, day) in enumerate(zip(names, dates), 1)]}


def show(running=False, **seasons):
    return ListedShow(TODAY, running, {int(number[1:]): episode_names.read_season(answer) for number, answer in seasons.items()})


def upload(numbers, dates=None, names=None, season=2):
    return read_seasons([{"seasonNumber": season, "episodeNumber": number, "airDate": (dates or {}).get(number),
                          "title": f"Breaking Bad - S{season:02}E{number:02}" + (f" - {names[number]}" if names else "")}
                         for number in numbers])


class FakeTmdb(TmdbClient):
    """Knows some shows, and counts the questions."""

    shows, asked, too_long = {}, [], 99

    def _request(self, route, params=None):
        self.session.limiter.acquire()
        parts = params["append_to_response"].split(",")
        self.asked.append((route, len(parts)))
        answer = self.shows.get(route.rsplit("/", 1)[1])
        if answer is None:
            return "not_found", None
        if len(parts) > self.too_long:
            return "unavailable", None
        return "ok", {key: value for key, value in answer.items() if not key.startswith("season/") or key in parts}


def tmdb(seasons, status="Ended"):
    return {"status": status, "seasons": [{"season_number": number} for number in (0, *seasons)],
            **{f"season/{number}": listed() for number in seasons}}


class EpisodeNameTests(unittest.TestCase):
    def collect(self, work, known, shows, seconds=20.0, too_long=99):
        FakeTmdb.shows, FakeTmdb.asked, FakeTmdb.too_long = shows, [], too_long
        with mock.patch.object(episode_names, "TmdbClient", FakeTmdb):
            return episode_names.collect(work, known, TODAY, token="t", api_key="", seconds=seconds, rate=10_000, workers=2)

    def test_a_number_is_not_a_name(self):
        for name in ("Episode 5", "episode 05", "Folge 5", "5. Bölüm", "5", "TBA", "", "  ", None, "---",
                     "Episode 9", "Folge 13", "9. Bölüm", "Серия 12", "Part 2", "Episode #2.5", "Episode 5 -", "Episode",
                     "S11E05", "Season 13, Episode 112", "Series 5, Show 28", "Last Episode"):
            self.assertIsNone(real_name(name, 5), name)
        for name in ("Grilled", "Chapter One: The Vanishing of Will Byers", "1963", "Part 5: The Fly", "The Last Episode",
                     "Pilot", "Pilot (5)", "47 Seconds", "9-1-1", "Chapter Five"):
            self.assertEqual(name, real_name(name, 5))
        self.assertEqual("Two lines", real_name(" Two\n lines ", 5))
        self.assertEqual("Parna Wishes to Get Married", real_name("Episode 5 : Parna Wishes to Get Married", 5))

    def test_a_name_that_most_of_a_season_shares_is_none(self):
        """The show's own name for every episode, or a name of its own and a number."""
        dates = [f"2022-11-{day}" for day in range(10, 16)]
        for names in (["Warm Meet You"] * 6, [f"Big Brother: Day {day}" for day in range(1, 7)]):
            self.assertEqual({}, episode_names.read_season(listed(names, dates)).names)
        several = ["Chaos (1)", "Chaos (2)", "Chaos (3)", "Grilled", "Down", "1988"]
        self.assertEqual(several, list(episode_names.read_season(listed(several, dates)).names.values()))

    def test_a_title_that_is_about_another_episode(self):
        """Such a file was put in at the wrong number, so it gets no name."""
        for title, number in (("Neem_Phooler_Madhu_E274_16.08.23", 1), ("Dance_Bangla_Dance_S12_E50_05.08.23", 1), ("Dastak - S01E137 -", 37)):
            self.assertTrue(states_another_number(title, number), title)
        for title, number in (("Breaking Bad - S02E05", 5), ("Breaking Bad - S02E05 - Episode 5", 5), ("Lost - S01E01-E02", 1),
                              ("Kanaa_E257_03.08.23", 257), ("Avenue 5", 1), ("Love 13", 1), ("", 1), (None, 1)):
            self.assertFalse(states_another_number(title, number), title)

    def test_an_upload_with_the_same_dates_gets_the_names_although_it_is_not_complete(self):
        parts = name_parts(show(_2=listed()), {"a": upload([1, 2], dict(enumerate(WEEKLY, 1)))}, False)
        self.assertEqual({"2": dict(zip("1234", NAMES))}, parts["names"])
        self.assertEqual(({"2": 4}, {"a": {"2": True}}), (parts["last"], parts["numbered"]))
        self.assertTrue(named_alike(parts, "a", 2, 2))
        self.assertFalse(named_alike(parts, "another upload", 2, 2))
        self.assertTrue(named_alike(parts, "another upload", 2, 4))
        self.assertFalse(named_alike(parts, "a", 3, 4))

    def test_an_upload_that_counts_another_way_keeps_its_numbers(self):
        shifted = dict(zip((1, 2, 3, 4), ["2009-03-01", *WEEKLY]))
        parts = name_parts(show(_2=listed()), {"a": upload([1, 2, 3, 4], shifted), "b": upload([1, 2, 3, 4])}, False)
        self.assertEqual({"a": {"2": False}}, parts["numbered"])
        self.assertEqual([False, True], [named_alike(parts, one, 2, 4) for one in "ab"])
        # A double episode is one: the season ends with 3.
        self.assertEqual({}, name_parts(show(_2=listed()), {"a": upload([1, 2, 3])}, False))

    def test_the_last_season_of_a_running_show_can_be_shorter(self):
        parts = name_parts(show(True, _1=listed(), _2=listed()), {"a": {**upload([1, 2]), **upload([1, 2], season=1)}}, False)
        self.assertEqual((2, {"2"}), (parts["running"], set(parts["names"])))
        self.assertTrue(named_alike(parts, "a", 2, 2))
        self.assertFalse(named_alike(parts, "a", 2, 5))

    def test_the_seasons_of_the_list_that_an_upload_has(self):
        known, four = show(_1=listed(), _2=listed()), [1, 2, 3, 4]
        first = upload(four, season=1)
        # Bridgerton: a second upload has season 3 and so far one episode of season 4.
        self.assertEqual({1, 2}, listed_seasons(known, first | upload([1])))
        self.assertEqual({1}, listed_seasons(known, first | upload([1, 2], season=3)))
        # One season has to be TMDB's, by its dates, its names or its last number.
        self.assertEqual(set(), listed_seasons(known, upload([1])))
        self.assertEqual({2}, listed_seasons(known, upload([1, 2], dict(zip(four, WEEKLY)))))

    def test_another_show_has_no_season_of_the_list(self):
        known, four = show(_1=listed(), _2=listed()), [1, 2, 3, 4]
        first = upload(four, dict(zip(four, WEEKLY)), season=1)
        other = upload(four, dict(zip(four, ["2009-03-01", *WEEKLY])))
        self.assertEqual(set(), listed_seasons(known, first | other))
        # The American "Shark Tank" under the ID of the Australian one: its seasons are twice as long.
        self.assertEqual(set(), listed_seasons(known, first | upload(range(1, 9))))

    def test_names_that_nobody_needs_are_left_out(self):
        own = upload([1, 2, 3, 4], names=dict(enumerate(NAMES, 1)))
        self.assertEqual({}, name_parts(show(_2=listed()), {"a": own}, False))
        self.assertEqual({}, name_parts(show(_2=listed([f"Episode {at}" for at in (1, 2, 3, 4)])), {"a": upload([1, 2, 3, 4])}, False))
        # An app finds out by itself about uploads whose episodes the guide does not know.
        self.assertEqual({"names", "last"}, name_parts(show(_2=listed()), {}, True).keys())

    def test_a_text_that_tells_nothing_is_no_story(self):
        for text in ("Plot unknown.", "The plot is unknown", "No overview found.", "TBA", "N/A", "To be announced", "Coming soon...", " ", "...", "Finale", None, 5):
            self.assertIsNone(real_story(text), text)
        self.assertEqual("Walt and Jesse are stranded in the desert.", real_story("  Walt and Jesse\nare stranded in the desert. https://example.com/x "))
        self.assertEqual("No one is safe.", real_story("No one is safe."))
        sentence = "Walt drives out into the desert and waits there for a call. "
        self.assertEqual((sentence * 10)[:-1], real_story(sentence * 12))
        long = real_story("and then " * 100)
        self.assertRegex(long, r" (?:and|then)…\Z")
        self.assertLessEqual(len(long), episode_names.MAX_STORY_LENGTH + 1)

    def test_what_several_episodes_say_alike_is_about_the_show(self):
        season = listed()
        for episode, text in zip(season["episodes"], ("A chemist cooks.", "A chemist cooks.", "A chemist cooks.", "Jesse finds a tooth.")):
            episode["overview"] = text
        self.assertEqual({4: "Jesse finds a tooth."}, episode_names.read_season(season).stories)

    def test_the_stories_go_to_uploads_that_count_as_tmdb_does_and_have_none(self):
        season = listed()
        for number, episode in enumerate(season["episodes"], 1):
            episode["overview"] = f"This happens in {number}."
        known, days = show(_2=season), dict(enumerate(WEEKLY, 1))
        entries = {"silent": upload([1, 2], days), "other": upload([1, 2, 3, 4], {1: WEEKLY[0], 2: WEEKLY[3]})}
        parts = story_parts(known, entries, False, {"silent": {2}, "other": {2}})
        self.assertEqual({"stories": {"2": {str(number): f"This happens in {number}." for number in (1, 2, 3, 4)}}, "last": {"2": 4},
                          "numbered": {"silent": {"2": True}, "other": {"2": False}}}, parts)
        self.assertEqual([True, False], [named_alike(parts, "silent", 2, 2, "stories"), named_alike(parts, "other", 2, 4, "stories")])
        self.assertEqual(4, episode_names.check_parts(parts, "stories"))
        # A wrong upload alone, or one that tells everything itself, needs no file.
        self.assertEqual({}, story_parts(known, entries, False, {"other": {2}}))
        self.assertEqual({}, story_parts(known, entries, False, {"silent": {1}}))

    def test_a_show_asked_before_the_stories_were_kept_is_asked_again(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "names.json.gz"
            path.write_bytes(gzip.compress(json.dumps({"version": 1, "shows": {
                "1396": [TODAY, False, {"2": [4, {"1": "Grilled"}, {"1": 733474}]}]}}).encode()))
            known = episode_names.load(path)
            self.assertEqual({2: ListedSeason(4, {1: "Grilled"}, {1: 733474})}, known["1396"].seasons)
            self.assertTrue(known["1396"].due(TODAY))
            # It stays so until TMDB answered, also in a file of today.
            episode_names.save(path, {**known, "9": ListedShow(TODAY, False, {})})
            self.assertEqual([True, False], [episode_names.load(path)[tmdb_id].due(TODAY) for tmdb_id in ("1396", "9")])

    def test_everything_about_a_show_with_few_questions(self):
        known = {}
        counts = self.collect([("1", 2), ("2", 1), ("3", 1)], known,
                              {"1": tmdb(range(1, 12)), "2": tmdb([2019, 2020], "Returning Series")})
        self.assertEqual({"waiting": 3, "asked": 3, "failed": 0}, {key: counts[key] for key in ("waiting", "asked", "failed")})
        self.assertEqual(list(range(1, 12)), list(known["1"].seasons))
        self.assertEqual(([2019, 2020], 2020), (list(known["2"].seasons), known["2"].open_season))
        self.assertEqual(ListedShow(TODAY, False, {}), known["3"])
        self.assertEqual([("/tv/1", 2), ("/tv/1", 8), ("/tv/1", 1)], [call for call in FakeTmdb.asked if call[0] == "/tv/1"])

    def test_an_answer_that_is_too_long_is_asked_for_by_season(self):
        known = {}
        self.collect([("1", 3)], known, {"1": tmdb([1, 2, 3])}, too_long=1)
        self.assertEqual([1, 2, 3], list(known["1"].seasons))
        counts = self.collect([("1", 3)], {}, {"1": tmdb([1, 2, 3])}, too_long=0)
        self.assertEqual((0, 1), (counts["asked"], counts["failed"]))

    def test_the_time_ends_and_what_is_known_stays(self):
        known = {"7": show(_1=listed())}
        self.assertEqual(0, self.collect([("1", 1)], known, {"1": tmdb([1])}, seconds=0)["asked"])
        self.assertEqual(["7"], list(known))

    def test_new_shows_first_and_the_best_known_of_them(self):
        def item(tmdb_id, popularity, seasons=1):
            return "server_1", {"tmdbId": tmdb_id, "popularity": popularity, "seasonCount": seasons}, []
        known = {"5": ListedShow("2026-12-17", True, {}), "6": ListedShow("2026-12-17", False, {}), "7": ListedShow("2026-06-01", False, {})}
        self.assertEqual([("2", 3), ("1", 1), ("5", 1), ("7", 1)], episode_names.waiting(
            [item("1", 4), item("2", None, 3), item("2", 9), item("5", 80), item("6", 90), item("7", 70)], known, TODAY))

    def test_the_answers_are_the_same_after_saving(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new" / "names.json.gz"
            self.assertEqual({}, episode_names.load(path))
            known = {"1396": show(True, _1=listed(), _2=listed(dates=[None] * 4)), "9": ListedShow(TODAY, False, {}),
                     "8": ListedShow(TODAY, False, {1: ListedSeason(2, stories={2: "A ferry runs aground."})})}
            episode_names.save(path, known)
            self.assertEqual(known, episode_names.load(path))
            path.write_bytes(path.read_bytes()[:-9])
            self.assertEqual({}, episode_names.load(path))

    def test_parts_that_do_not_fit_together_are_refused(self):
        good = name_parts(show(True, _2=listed()), {"a": upload([1, 2], dict(enumerate(WEEKLY, 1)))}, False)
        self.assertEqual(4, episode_names.check_parts(good))
        self.assertEqual(0, episode_names.check_parts({"pictures": {}}))
        for change in ({"last": {}}, {"last": {"2": 3}}, {"running": 5}, {"names": {"2": {"1": " "}}}, {"names": {"2": {}}},
                       {"numbered": {"a": {"3": True}}}, {"numbered": {"a": {"2": 1}}}):
            with self.assertRaises(ValueError):
                episode_names.check_parts({**good, **change})


if __name__ == "__main__":
    unittest.main()
