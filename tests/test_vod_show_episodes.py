"""Which show a title is, by the episodes that the server holds of it."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "scripts")]
import build_skytvplayer_catalog as app  # noqa: E402
import vod_show_episodes as shows  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession  # noqa: E402
from vod_show_episodes import Episodes, Title  # noqa: E402

SUITS = {1: 12, **dict.fromkeys(range(2, 9), 16), 9: 10}
INDIAN_SCIENCE = {1: 14, 2: 6, 3: 34, 4: 34, 5: 10, 6: 14, 7: 30, 8: 20, 9: 30}
# ID: title, original title, first day, votes, language, network, episodes of each season. All of them stand in TMDB like this.
SHOWS = {
    "37680": ("Suits", "Suits", "2011-06-23", 6105, "en", "USA Network", SUITS),
    "83334": ("Suits", "SUITS/スーツ", "2018-10-08", 11, "ja", "Fuji TV", {1: 11, 2: 15}),
    "77548": ("Suits", "슈츠", "2018-04-25", 24, "ko", "KBS2", {1: 16}),
    "1435": ("The Good Wife", "The Good Wife", "2009-09-22", 738, "en", "CBS", {1: 23, 2: 23, 3: 22, 4: 22, 5: 22, 6: 22, 7: 22}),
    "86013": ("The Good Wife", "グッドワイフ", "2019-01-13", 2, "ja", "TBS", {1: 10}),
    "64073": ("Class", "Class", "2016-10-22", 127, "en", "BBC Three", {1: 8}),
    "211116": ("Class", "क्लास", "2023-02-03", 32, "hi", "Netflix", {1: 8}),
    "136699": ("Glitch", "글리치", "2022-10-07", 106, "ko", "Netflix", {1: 10}),
    "63201": ("Glitch", "Glitch", "2015-07-09", 432, "en", "ABC TV", {1: 6, 2: 6, 3: 6}),
    "96608": ("The Stranger", "The Stranger", "2020-01-30", 623, "en", "Netflix", {1: 8}),
    "99282": ("The Stranger", "The Stranger", "2020-04-13", 58, "en", "Quibi", {1: 13}),
    "231348": ("The Famous Five", "The Famous Five", "2023-12-09", 14, "en", "CBBC", {1: 3, 2: 2}),
    "31441": ("The Famous Five", "The Famous Five", "1978-07-03", 20, "en", "ITV1", {1: 13, 2: 13}),
    "34474": ("The Famous Five", "The Famous Five", "1995-09-10", 10, "en", "ITV1", {1: 13, 2: 13}),
    "31750": ("The War", "The War", "2007-09-23", 71, "en", "PBS", {1: 7}),
    "4386": ("Baywatch", "Baywatch", "1989-04-23", 591, "en", "NBC", dict.fromkeys(range(1, 12), 22)),
    "248172": ("Baywatch", "Baywatch", "2027-01-06", 0, "en", "FOX", {1: 12}),
    "93812": ("The Great", "The Great", "2020-05-15", 1230, "en", "Hulu", {1: 10, 2: 10, 3: 10}),
    "103505": ("The Unremarkable Juanquini", "Chichipatos", "2020-05-15", 223, "es", "Netflix", {1: 7, 2: 8}),
    "71446": ("Money Heist", "La casa de papel", "2017-05-02", 19885, "es", "Netflix", {1: 15, 2: 16, 3: 10}),
    "46298": ("Hunter x Hunter", "HUNTER×HUNTER", "2011-10-02", 2303, "ja", "Nippon TV", {1: 62, 2: 74, 3: 12}),
    "45952": ("Hunter x Hunter", "HUNTER×HUNTER", "1999-10-16", 238, "ja", "Fuji TV", {1: 62}),
    "156032": ("Aura", "Aura", "2021-12-01", 0, "en", None, {1: 5}),
    "59857": ("The Silence", "The Silence", "", 0, "en", None, {1: 6}),
    "290714": ("Humraaz", "Humraaz", "2025-05-01", 0, "ur", None, {1: 37}),
    "288240": ("Kathputli", "Kathputli", "2025-04-05", 0, "ur", "Har Pal Geo", {1: 5}),
    "91419": ("Kathputli", "کٹھ پتلی", "2016-06-11", 1, "ur", "Hum TV", {1: 19}),
    "72908": ("Bigg Boss", "Bigg Boss Tamil", "2017-06-25", 13, "ta", "STAR Vijay", {8: 106, 9: 106, 10: 106}),
    "64905": ("Science of Stupid", "Science of Stupid", "2014-04-09", 23, "en", "National Geographic",
              {1: 14, 2: 34, 3: 34, 4: 14, 5: 20, 6: 20, 7: 20, 8: 16}),
    "115640": ("Science of Stupid", "Science of Stupid", "2015-03-03", 1, "hi", "National Geographic India", INDIAN_SCIENCE),
    "202163": ("Black Gold", "Black Gold", "2022-05-17", 3, "en", "Paramount+", {1: 3}),
    "7409": ("Black Gold", "Black Gold", "2008-06-18", 4, "en", "truTV", {1: 8, 2: 8, 3: 10, 4: 8, 5: 10}),
    "287230": ("The Cage", "The Cage", "2026-04-26", 15, "en", "BBC One", {1: 5}),
    "230003": ("The Cage", "La Cage", "2024-11-08", 117, "fr", "Netflix", {1: 5, 2: 5}),
    "272103": ("Entitled", "Entitled", "2023-11-30", 0, "ms", "Prime Video", {1: 8}),
    "241676": ("Entitled", "Entitled", "2023-12-19", 4, "en", "Showcase", {1: 8}),
    "72549": ("Reunited Worlds", "다시 만난 세계", "2017-07-19", 54, "ko", "SBS", {1: 40}),
}
# How long the episodes of the first season run, where a test asks for it.
MINUTES = {
    "287230": (57, 56, 58, 55, 58),
    "230003": (42, 54, 45, 48, 65),
    "272103": (43, 42, 42, 43, 40, 41, 40, 40),
    "72549": (28, 32, 29, 34, 35, 29, 32, 28) * 5,
    "63201": (55, 54, 53, 52, 54, 55),
    "71446": (90, 64, 68, 69, 72, 78, 70, 71, 75, 69, 67, 70, 74, 50, 42),
}


def details(identifier):
    if identifier is None:
        return tmdb._empty(None, "no_match")
    _name, original, first_day, votes, language, network, seasons = SHOWS[identifier]
    return dict(tmdb._empty(identifier, "matched_search"), originalTitle=original, releaseDate=first_day or None, voteCount=votes,
                originalLanguage=language, originalPlatforms=[{"name": network}] if network else [],
                episodeCount=sum(seasons.values()))


class Tmdb:
    """TMDB as the client gives it; ``silent`` are the names and IDs for which it has no request left."""

    def __init__(self, *silent):
        self.silent, self.asked = silent, []

    def shows_called(self, name, year):
        self.asked.append((name, year))
        return None if name in self.silent else [
            [identifier, title, original, first_day, votes]
            for identifier, (title, original, first_day, votes, *_rest) in SHOWS.items()
            if name.casefold() in title.casefold() or name == "La grande" and title in ("The Great", "The Unremarkable Juanquini")]

    def show(self, identifier):
        return None if identifier in self.silent else {
            "details": details(identifier), "seasons": SHOWS[identifier][-1]} if identifier in SHOWS else {}

    def episode_minutes(self, identifier, season):
        self.asked.append((identifier, season))
        return None if f"{identifier}/{season}" in self.silent else (
            dict(enumerate(MINUTES.get(identifier, ()), 1)) if season == 1 else {})


def show(name, seasons, shown=None, day=None, year=None, folder="MIXED", minutes=(), title=None, given=None, at="server_1:series:1"):
    """A show with so many episodes of each season; ``minutes`` are the lengths of the files of the first one."""
    return Title(at, folder, title or name, name, year, details(shown), given, Episodes(
        seasons, day, {(1, number): length for number, length in enumerate(minutes, 1)}))


def folder(name, network, language="en"):
    """Twenty identified shows of one network."""
    return [show(f"Known {n}", {1: 6}, folder=name, at=f"server_1:series:{name}{n}")._replace(details=dict(
        details("1435"), originalLanguage=language, originalPlatforms=[{"name": network}], releaseDate=None)) for n in range(20)]


class ReadTests(unittest.TestCase):
    def test_the_list_of_episodes_says_how_many_there_are_when_they_began_and_how_long_they_run(self):
        def row(season, number, day=None, seconds=None):
            return {"seasonNumber": season, "episodeNumber": number, "airDate": day, "durationSeconds": seconds}
        self.assertEqual(shows.read([
            row(2, 1), row(1, 2, "2020-02-08", 2700), row(1, 1), row(1, 1, "2020-02-01", 3000), row(1, 1, "2024-01-01", 60),
            row(0, 1, "2019-12-01", 600), row(2019, 1), row(1, 3, None, 30)]),
            Episodes({1: 3, 2: 1}, "2020-02-01", {(1, 2): 45, (1, 1): 50, (0, 1): 10}))
        self.assertEqual(shows.read([]), Episodes({}, None))


class SettleTests(unittest.TestCase):
    lists = folder("NETFLIX", "Netflix") + folder("BBC", "BBC One") + folder("GEO TV", "Har Pal Geo", "ur")

    def settled(self, *titles, client=None):
        """The ID of each title's new show, and whether the old identity was wrong."""
        titles = [title._replace(content_id=f"server_1:series:{n}") for n, title in enumerate(titles)]
        found = shows.settle([*self.lists, *titles], client or Tmdb())
        self.assertLessEqual(set(found), {title.content_id for title in titles})
        return [(found[title.content_id]["tmdbId"], found[title.content_id]["rejectedIdentity"])
                if title.content_id in found else None for title in titles]

    def test_the_seasons_on_the_server_tell_a_show_from_its_namesake(self):
        self.assertEqual(self.settled(
            show("Suits", SUITS, "83334", "2018-10-08", "2018"),  # The first day comes with the wrong show.
            show("Suits", SUITS | {9: 9, 10: 1}, "83334", "2011-06-23", "2018"),
            show("The Good Wife", SHOWS["1435"][-1], "86013", "2019-01-13", "2019", "NETFLIX"),
            show("Kathputli", {1: 19}, "288240", None, "2025"),  # Nobody knows either, but both are in Urdu.
            show("Kathputli", {1: 112}, "288240", None, "2025", "GEO TV"),
            show("Black Gold", {1: 8, 2: 8, 3: 10, 4: 8, 5: 10}, "202163", "2022-05-17", "2022")),
            [("37680", True), ("37680", True), ("1435", True), ("91419", True), None, ("7409", True)])

    def test_seasons_of_all_lengths_tell_a_show_that_nobody_knows_in_any_language(self):
        self.assertEqual(self.settled(show("Science of Stupid", INDIAN_SCIENCE, "64905", "2014-04-09", "2014", title="Science of Stupid (Tamil)"),
                                      show("Science of Stupid", {1: 14, 2: 30, 3: 34, 4: 14}, "64905", "2014-04-09", "2014")),
                         [("115640", True), None])

    def test_the_network_of_the_folder_and_the_first_day_decide_between_shows_with_as_many_episodes(self):
        self.assertEqual(self.settled(
            show("Class", {1: 8}, "64073", "2016-10-22", "2016", "NETFLIX"),
            show("Class", {1: 8}, "64073", "2016-10-22", "2016"),
            show("Glitch", {1: 10}, "63201", "2022-10-07", "2015"),
            show("Glitch", {1: 6, 2: 6, 3: 6}, "63201", "2015-07-09", "2015", "NETFLIX")),
            [("211116", True), None, ("136699", True), None])

    def test_a_show_from_the_network_of_its_folder_stays_when_only_the_number_of_episodes_differs(self):
        self.assertEqual(self.settled(show("The Stranger", {1: 13}, "96608", None, "2020", "NETFLIX")), [None])

    def test_two_shows_that_fit_are_a_guess(self):
        self.assertEqual(self.settled(show("The Famous Five", {1: 13, 2: 13}, "231348", "2023-12-09", "2023", "BBC")), [None])

    def test_a_show_that_a_server_cut_into_halves_stays(self):
        self.assertEqual(self.settled(show("The War", {1: 14}, "31750", "2007-09-23", "2007")), [None])

    def test_a_show_without_details_takes_the_one_that_has_its_episodes(self):
        self.assertEqual(self.settled(
            show("Baywatch", SHOWS["4386"][-1], None, "1989-04-23", "1989"),
            show("Baywatch", {4: 22}),  # One season says enough, when people know the show.
            show("Baywatch", {4: 22}, given="4386"),
            show("Baywatch", {4: 22}, given="248172")),  # The provider's picture belongs to its wrong show.
            [("4386", False), ("4386", False), ("4386", False), ("4386", True)])

    def test_the_first_day_finds_a_show_under_another_name_or_with_other_seasons(self):
        self.assertEqual(self.settled(
            show("La grande", {1: 10, 2: 10, 3: 4}, None, "2020-05-15"),
            show("La grande", {1: 10, 2: 10, 3: 4}, None, "2020-01-01"),  # Only a year
            show("Money Heist", {1: 13, 2: 9, 3: 8, 4: 8}, None, "2017-05-02", "2023"),
            show("Reunited Worlds", {1: 20}, None, "2017-07-19", "2017"),
            show("Reunited Worlds", {1: 20}, None, "2017-07-19", "2023"),
            show("Hunter x Hunter", {1: 10}, None, "1999-10-16", "2011")),
            [("93812", False), None, ("71446", False), ("72549", False), None, None])

    def test_a_short_name_and_a_few_episodes_prove_nothing_about_a_show_that_nobody_knows(self):
        self.assertEqual(self.settled(
            show("Aura", {1: 5}, None, None, "2021"), show("Aura", {1: 5}, folder="GEO TV"),
            show("Aura", {1: 1}, None, None, "2021", "BBC"), show("Aura", {1: 5}, None, None, "2021", "BBC"),
            show("Humraaz", {1: 37}), show("Humraaz", {1: 37}, folder="GEO TV"),
            show("The Silence", {1: 6}, folder="BBC")),  # TMDB doesn't know when it began.
            [None, None, None, ("156032", False), None, ("290714", False), None])

    def test_the_language_in_a_title_must_be_that_of_the_show(self):
        seasons = {8: 106, 9: 106, 10: 106}
        self.assertEqual(self.settled(show("Bigg Boss", seasons, title="Bigg Boss (Telugu)"),
                                      show("Bigg Boss", seasons, title="Bigg Boss (Tamil)"),
                                      show("Bigg Boss (UK)", seasons)), [None, ("72908", False), ("72908", False)])

    def test_files_as_long_as_the_episodes_of_the_present_show_speak_for_it(self):
        # A provider can mix two shows: here a French second season stands behind the first one of the BBC.
        mixed = show("The Cage", {1: 5, 2: 5}, "287230", "2026-04-26", "2026", "BBC", (57.8, 56.2, 58.9, 55.8, 58.7))
        french = show("The Cage", {1: 5, 2: 5}, "287230", "2026-04-26", "2026", "BBC", (42.6, 54.8, 45.4, 48.8, 65.7))
        self.assertEqual(self.settled(mixed, french, french._replace(episodes=Episodes({1: 5, 2: 5}, "2026-04-26"))),
                         [None, ("230003", True), ("230003", True)])

    def test_files_that_are_all_far_too_short_belong_to_another_show(self):
        def entitled(minutes, seasons=8):
            return show("Entitled", {1: seasons}, None, "2023-12-01", "2023", "BBC", (minutes,) * seasons)
        self.assertEqual(self.settled(entitled(28), entitled(38), entitled(28, 7)),
                         [("241676", False), ("272103", False), ("272103", False)])

    def test_a_show_cut_into_longer_or_shorter_episodes_is_the_same_show(self):
        self.assertEqual(self.settled(
            show("Reunited Worlds", {1: 20}, None, "2017-07-19", "2017", minutes=(63,) * 20),
            show("Money Heist", {1: 13, 2: 9, 3: 8, 4: 8}, None, "2017-05-02", "2017", minutes=(48,) * 13)),
            [("72549", False), ("71446", False)])

    def test_what_tmdb_did_not_answer_changes_nothing(self):
        title = show("The Cage", {1: 5, 2: 5}, "287230", "2026-04-26", "2026", "BBC", (42.6, 54.8, 45.4, 48.8, 65.7))
        for silent in ("The Cage", "287230", "230003", "287230/1", "230003/1"):
            self.assertEqual(self.settled(title, client=Tmdb(silent)), [None], silent)

    def test_shows_that_hold_too_many_episodes_are_asked_for_first(self):
        client = Tmdb()
        self.settled(show("Class", {1: 8}, "64073", "2016-10-22", "2016", "NETFLIX"), show("Aura", {1: 5}), show("Nothing", {}),
                     show("Suits", SUITS, "83334", "2018-10-08", "2018"), show("Baywatch", {1: 22}, "4386", "1989-04-23"), client=client)
        self.assertEqual(client.asked, [("Suits", "2018"), ("Aura", None), ("Class", "2016")])


class ClientTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        def client(*responses, **options):
            session = FakeSession(*responses)
            made = tmdb.TmdbClient(Path(directory.name), token="x" * 40, session=session, now=lambda: 1_798_000_000, **options)
            self.addCleanup(made.close)
            return made, session
        self.client = client

    def test_a_name_is_searched_among_shows_in_its_year_and_in_all_years(self):
        def page(*rows):
            return FakeResponse({"total_pages": 1, "results": [dict(zip(
                ("id", "name", "original_name", "first_air_date", "vote_count"), row)) for row in rows]})
        client, session = self.client(page((83334, "Suits", "スーツ", "2018-10-08", 11)), page((37680, "Suits", "Suits", "2011-06-23", 6105)))
        found = client.shows_called("Suits", "2018")
        self.assertEqual(found, [["83334", "Suits", "スーツ", "2018-10-08", 11], ["37680", "Suits", "Suits", "2011-06-23", 6105]])
        self.assertEqual([(url.rsplit("/", 2)[1:], call["params"].get("first_air_date_year")) for url, call in session.calls],
                         [(["search", "tv"], "2018"), (["search", "tv"], None)])
        self.assertEqual(self.client()[0].shows_called("Suits", "2018"), found)  # Without another request.
        self.assertIsNone(self.client(max_requests=0)[0].films_called("Suits", "2018"))  # Films of that name are others.

    def test_a_show_comes_with_the_length_of_its_seasons(self):
        answer = {"id": 230003, "name": "The Cage", "original_name": "La Cage", "first_air_date": "2024-11-08", "seasons": [
            {"season_number": 0, "episode_count": 3}, {"season_number": 1, "episode_count": 5},
            {"season_number": 2, "episode_count": 5}, {"season_number": 3, "episode_count": 0}, None]}
        found = self.client(FakeResponse(answer))[0].show("230003")
        self.assertEqual((found["details"]["tmdbId"], found["details"]["originalTitle"], found["seasons"]),
                         ("230003", "La Cage", {1: 5, 2: 5}))
        self.assertEqual(self.client(max_requests=0)[0].show("230003"), found)
        self.assertEqual(self.client(FakeResponse({}, status=404))[0].show("102"), {})
        self.assertEqual(self.client(max_requests=0)[0].show("102"), {})
        self.assertIsNone(self.client(max_requests=0)[0].show("103"))

    def test_the_length_of_every_episode_is_kept(self):
        answer = {"season_number": 1, "episodes": [{"episode_number": 1, "runtime": 42}, {"episode_number": 2, "runtime": None},
                                                   {"episode_number": 3, "runtime": 45}, None]}
        self.assertEqual(self.client(FakeResponse(answer))[0].episode_minutes("230003", 1), {1: 42, 3: 45})
        self.assertEqual(self.client(max_requests=0)[0].episode_minutes("230003", 1), {1: 42, 3: 45})
        self.assertIsNone(self.client(max_requests=0)[0].episode_minutes("230003", 2))
        self.assertEqual(self.client(FakeResponse({}, status=404))[0].episode_minutes("230003", 9), {})
        self.assertEqual(self.client(max_requests=0)[0].episode_minutes("230003", 9), {})


class BuilderTests(unittest.TestCase):
    def test_the_builder_shows_the_show_of_the_episodes(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__()
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, _item, _kind):
                return details("83334")

            def close(self):
                pass

        rows = [{"id": "7", "contentId": "server_1:series:7", "title": "Suits", "tmdbId": "83334", "releaseDate": "2018-10-08",
                 "category": {"id": "1", "name": "ENGLISH"}, "artwork": {"posterUrl": None}}]
        groups = [{"serverId": "server_1", "kind": "series", "prepared": {
            "normalized": rows, "raw_rows": {"7": {}}, "details": {}, "corrections": {}}}]
        held = {"server_1:series:7": [{"seasonNumber": season, "episodeNumber": number, "airDate": None, "durationSeconds": None}
                                      for season, count in SUITS.items() for number in range(1, count + 1)]}
        for episodes, wanted in ((None, "83334"), (held, "37680")):
            ready = app._prefetch_metadata(groups, Client(), 1, None, None, show_episode_requests=9, episodes=episodes,
                                           client_factory=Client, session_factory=lambda *_args: Client())
            self.assertEqual(ready.enrich(rows[0], "series")["tmdbId"], wanted)


if __name__ == "__main__":
    unittest.main()
