"""Titles of our own lists that no other step finds are looked for like those of anybody's list."""
from __future__ import annotations

from contextlib import redirect_stdout
import io
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import title_search
import vod_open_titles
from vod_show_episodes import Episodes
from vod_title_names import Title, settle
import vod_tmdb
from tests.test_title_search import Tmdb, work
from tests.test_title_store import about


class Client:
    """The builder's own. It finds nothing."""
    cache_dir, token, api_key = Path("/nowhere/v1"), "token", ""

    def __init__(self):
        self.stats, self.max_requests, self.max_elapsed_seconds = {"requests": 2}, 8, 60

    def works_named(self, *_question):
        return []

    def show(self, _identifier):
        return {"seasons": {1: 10}}


class OpenTitlesTests(unittest.TestCase):
    def setUp(self):
        self.count = 0
        # What is known tells the habits of the list, and that its films are English.
        self.movies = [self.title(f"QXA - {name} (2001)", details=about(900 + number, name, 2001))
                       for number, name in enumerate(("Alfa", "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf", "Hotel"))]

    def title(self, title, *, kind="movie", server="server_1", year=None, details=vod_tmdb._empty(None), **more):
        self.count += 1
        return Title(f"{server}:{kind}:{self.count}", f"{server}:1", title, title, year, details, **more)

    def find(self, tmdb, *titles, kind="movie", client=None, others=()):
        known = [*(self.movies if kind == "movie" else ()), *others]
        with mock.patch.object(title_search, "Clients", return_value=tmdb) as clients:
            found = vod_open_titles.find(kind, [*known, *titles], {title.content_id: title for title in titles}, client or Client())
        self.clients = clients
        return {title.content_id: (details["tmdbId"], is_part) for title, details, is_part in found}

    def test_a_title_behind_a_code_that_only_its_list_has(self):
        tmdb = Tmdb(work(about(5, "Somewhere", 2010)))
        mine, other = self.title("QXA - Somewhere (2010)"), self.title("QXA - Somewhere (2010)", server="server_2")
        self.assertEqual(self.find(tmdb, mine, other), {mine.content_id: ("5", False)})
        self.assertIn(("Somewhere", "2010", "en"), tmdb.asked)

    def test_the_year_that_the_server_tells(self):
        """Beside the name. To the builder a name like "2012" looks like a year."""
        tmdb = Tmdb(work(about(5, "Somewhere", 2010)), work(about(6, "Somewhere", 1995)), work(about(7, "2012", 2009)))
        told, other, number = (self.title(f"QXA - {name}", year=year) for name, year in (("Somewhere", "2010"), ("Somewhere", None), ("2012", "2012")))
        self.assertEqual(self.find(tmdb, told, other, number), {told.content_id: ("5", False), number.content_id: ("7", False)})

    def test_the_questions_have_an_allowance_of_their_own(self):
        client = Client()
        tmdb = Tmdb(work(about(5, "Somewhere", 2010)))
        self.find(tmdb, self.title("QXA - Somewhere (2010)"), client=client)
        self.assertEqual((client.stats["requests"], client.max_requests), (4, 10))
        self.assertGreater(client.max_elapsed_seconds, 60)
        self.assertEqual(self.clients.call_args.args, (Path("/nowhere"), "token", ""))

    def test_nobody_is_asked_without_a_key(self):
        client = SimpleNamespace(token="", api_key="")
        self.assertEqual(self.find(Tmdb(), self.title("Somewhere (2010)"), client=client), {})
        self.clients.assert_not_called()

    def test_the_number_of_a_refused_work(self):
        """A lookup found that the server's number belongs to another work."""
        works = work(about(5, "Somewhere", 2010)), work(about(6, "Somewhere", 2010))
        for is_refused, found in ((False, ("6", False)), (True, None)):
            title = self.title("Somewhere (2010)", tmdb_id="6", details={**vod_tmdb._empty(None), "rejectedIdentity": is_refused})
            self.assertEqual(self.find(Tmdb(*works), title).get(title.content_id), found)

    def test_a_work_in_a_language_that_is_strange_in_the_folder(self):
        """It is a namesake, if the name is no long one."""
        for name, language, found in (("Por", "en", ("5", False)), ("Por", "ta", None), ("The Man in the Yellow Hat", "ta", ("5", False))):
            title = self.title(f"QXA - {name} (2010)")
            self.assertEqual(self.find(Tmdb(work(about(5, name, 2010, language))), title).get(title.content_id), found, (name, language))

    def test_a_film_in_a_language_that_is_rare_in_the_folder(self):
        """A namesake is likely there. So the year has to agree, and TMDB has to know most films of the folder."""
        for language, year, unknown, found in (("en", 2011, 0, True), ("en", 2012, 0, True), ("ta", 2011, 0, True), ("ta", 2012, 0, False),
                                               ("ta", 2010, 9, False), ("en", 2010, 9, True)):
            tamil = [self.title(f"QXA - {name} (2001)", details=about(950, name, 2001, "ta")) for name in ("India", "Juliett")]
            open_ones = [self.title(f"QXA - Nobody Knows {number} (2001)") for number in range(unknown)]
            title = self.title("QXA - Somewhere (2010)")
            answers = self.find(Tmdb(work(about(5, "Somewhere", year, language))), title, others=[*tamil, *open_ones])
            self.assertEqual(title.content_id in answers, found, (language, year, unknown))

    def show(self, name, held, details=vod_tmdb._empty(None), **more):
        return self.title(name, kind="series", episodes=Episodes({1: held}, None) if held else None, details=details, **more)

    def shows(self, language="hi"):
        """Those that tell what is usual in the folder: ten are Hindi, and one is in another language."""
        return [self.show(f"Show {number}", 20, about(700 + number, f"Show {number}", 1980 + 4 * number, "ta" if number == 10 else language,
                                                      episodeCount=20)) for number in range(11)]

    def test_a_show_in_a_language_that_is_rare_in_the_folder(self):
        """It has to have about as many episodes, unless TMDB has barely begun it."""
        for language, held, there_are, unknown, found in (
                ("hi", 20, 900, 0, True), ("ta", 20, 900, 0, False), ("ta", 20, 22, 0, True), ("ta", 20, 1, 0, True), ("ta", 20, 1, 15, False),
                ("ta", 20, 22, 15, True)):
            open_ones = [self.show(f"Nobody Knows {number}", 20) for number in range(unknown)]
            title = self.show("Somewhere beyond the Ganges", held)
            tmdb = Tmdb(work(about(5, "Somewhere beyond the Ganges", 2010, language, episodeCount=there_are), kind="series"))
            answers = self.find(tmdb, title, kind="series", others=[*self.shows(), *open_ones])
            self.assertEqual(title.content_id in answers, found, (language, held, there_are, unknown))

    def test_a_show_that_has_the_episodes_of_a_namesake(self):
        """"Chernobyl" was a Russian series of twelve episodes, and the server has the five of the famous one."""
        russian, famous = (about(number, "Chernobyl", year, language, votes, episodeCount=count)
                           for number, year, language, votes, count in ((6, 2022, "ru", 7, 12), (7, 2019, "en", 8713, 5)))
        works = [work(details, kind="series") for details in (russian, famous)]
        for what, name, held, details, found in (
                ("the other has as many", "Chernobyl (Hindi)", 5, russian, "7"), ("neither has", "Chernobyl", 8, russian, None),
                ("it has as many", "Chernobyl", 12, russian, None), ("a year", "Chernobyl (2022)", 5, russian, None),
                ("many know it", "Chernobyl", 5, {**russian, "voteCount": 300}, None),
                ("the number is the server's", "Chernobyl", 5, {**russian, "matchStatus": "matched_id"}, None)):
            title = self.show(name, held, details)
            tmdb = Tmdb(*works)
            answers = self.find(tmdb, kind="series", others=[*self.shows("en"), title])
            self.assertEqual(answers.get(title.content_id), found and (found, False), what)
            self.assertEqual(bool(tmdb.asked), what in ("the other has as many", "neither has"), what)

    def test_a_show_that_is_far_less_known_is_not_taken_for_another(self):
        known, unknown = (work(about(number, "Head over Heels", year, "en", votes, episodeCount=count), kind="series")
                          for number, year, votes, count in ((6, 2025, 121, 12), (7, 1997, 1, 10)))
        title = self.show("Head over Heels", 10, known[1])
        self.assertEqual(self.find(Tmdb(known, unknown), kind="series", others=[*self.shows("en"), title]), {})

    def test_the_picture_of_a_namesake_goes_with_it(self):
        """What the server sent with the wrong show is about that one."""
        russian, famous = (about(number, "Chernobyl", year, language, votes, episodeCount=count)
                           for number, year, language, votes, count in ((6, 2022, "ru", 7, 12), (7, 2019, "en", 8713, 5)))
        tmdb = Tmdb(*(work(details, kind="series") for details in (russian, famous)))
        details = self.settled(tmdb, self.show("Chernobyl", 5, russian), "series", self.shows("en"))
        self.assertEqual((details["tmdbId"], details["rejectedIdentity"], details["keepsText"]), ("7", True, False))

    def test_parts_are_not_asked_for(self):
        tmdb = Tmdb(work(about(5, "Somewhere", 2010)))
        self.assertEqual(self.find(tmdb, self.title("Somewhere (2010) (Part 2)")), {})
        self.assertEqual(tmdb.asked, [])

    def settled(self, tmdb, title, kind="movie", others=()):
        with mock.patch.object(title_search, "Clients", return_value=tmdb), redirect_stdout(io.StringIO()):
            return settle(kind, [*(self.movies if kind == "movie" else ()), *others, title], Client()).get(title.content_id)

    def test_the_length_of_the_file_speaks_against_a_film(self):
        tmdb = Tmdb(work(about(5, "Somewhere", 2010, runtimeMinutes=100)))
        for minutes, number in ((None, "5"), (99, "5"), (31, None)):
            details = self.settled(tmdb, self.title("QXA - Somewhere (2010)", year="2010", minutes=minutes))
            self.assertEqual(details and (details["tmdbId"], details["matchStatus"]), number and (number, "matched_search"), minutes)

    def test_a_season_takes_only_what_describes_the_show(self):
        """Apps join all titles that have the ID of a work, and a season would hide the show or be hidden by it."""
        tmdb = Tmdb(work(about(5, "Somewhere else", 2010, episodeCount=10), kind="series"))
        whole, season = (self.settled(tmdb, self.title(name, kind="series", episodes=Episodes({1: 10}, None)), "series")
                         for name in ("Somewhere else (2010)", "Somewhere else S02 (2010)"))
        self.assertEqual((whole["tmdbId"], season["tmdbId"], season["ofShow"]["overview"]), ("5", None, "About Somewhere else."))


if __name__ == "__main__":
    unittest.main()
