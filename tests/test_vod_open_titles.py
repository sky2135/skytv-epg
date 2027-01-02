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

    def find(self, tmdb, *titles, kind="movie", client=None):
        with mock.patch.object(title_search, "Clients", return_value=tmdb) as clients:
            found = vod_open_titles.find(kind, [*self.movies, *titles], {title.content_id: title for title in titles}, client or Client())
        self.clients = clients
        return {title.content_id: (details["tmdbId"], is_part) for title, details, is_part in found}

    def test_a_title_behind_a_code_that_only_its_list_has(self):
        tmdb = Tmdb(work(about(5, "Somewhere", 2010)))
        mine, other = self.title("QXA - Somewhere (2010)"), self.title("QXA - Somewhere (2010)", server="server_2")
        self.assertEqual(self.find(tmdb, mine, other), {mine.content_id: ("5", False)})
        self.assertIn(("Somewhere", "2010", "en"), tmdb.asked)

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

    def test_parts_are_not_asked_for(self):
        tmdb = Tmdb(work(about(5, "Somewhere", 2010)))
        self.assertEqual(self.find(tmdb, self.title("Somewhere (2010) (Part 2)")), {})
        self.assertEqual(tmdb.asked, [])

    def settled(self, tmdb, title, kind="movie"):
        with mock.patch.object(title_search, "Clients", return_value=tmdb), redirect_stdout(io.StringIO()):
            return settle(kind, [*(self.movies if kind == "movie" else ()), title], Client()).get(title.content_id)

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
