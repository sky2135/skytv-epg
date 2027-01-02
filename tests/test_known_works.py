"""The movies and shows that people know, collected bit by bit, and what the store makes of them."""
from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import known_works
import title_store
from title_reading import read
from title_store import Title
from tests.test_title_store import StoreTestCase

NOW, DAY = 1_800_000_000, 86400  # 15 January 2027


def work(number, year, votes, *names, language="en", **more):
    """A work as TMDB has it. The first name is the original one, and the others are translations."""
    return {"id": number, "day": f"{year}-05-01", "vote_count": votes, "original_language": language, "names": names, **more}


class Tmdb:
    """A stand-in for TMDB and for ``Clients``, which tells two works on a page and answers only so many questions."""

    def __init__(self, movies=(), shows=(), answers=10_000):
        self.works, self.answers = {"movie": movies, "tv": shows}, answers
        self.pages = []  # of these works

    def mine(self):
        return self

    def questions(self):
        return 10_000 - self.answers

    def close(self):
        pass

    def _request(self, route, query):
        if not self.answers:
            return "unavailable", None
        self.answers -= 1
        _empty, first, api = route.split("/")
        if first == "discover":
            day = "primary_release_date" if api == "movie" else "first_air_date"
            works = [work for work in self.works[api] if query[f"{day}.gte"] <= work["day"] <= query[f"{day}.lte"] and work["vote_count"] >= query["vote_count.gte"]]
            return "ok", {"total_pages": -(-len(works) // 2), "results": works[2 * query["page"] - 2:2 * query["page"]]}
        found = next((work for work in self.works[first] if str(work["id"]) == api and not work.get("is_gone")), None)
        if found is None:
            return "not_found", None
        self.pages.append(api)
        title, day = ("title", "release_date") if first == "movie" else ("name", "first_air_date")
        return "ok", {"overview": f"About {found['names'][0]}.", "poster_path": f"/official{api}.jpg", title: found["names"][0], f"original_{title}": found["names"][0],
                      day: found["day"], "translations": {"translations": [{"data": {title: name}} for name in found["names"][1:]]}, **found}


PARASITE = work(496243, 2019, 19_000, "기생충", "Parasite", "Parasit", "Paraziták", language="ko", runtime=133)
GODFATHER = work(238, 1972, 21_000, "The Godfather", "Der Pate", "Ojciec chrzestny")
SMALL, UNSEEN = work(900, 2019, 7, "Hardly Seen"), work(901, 2019, 2, "Never Seen")
WIRE = work(1438, 2002, 2_300, "The Wire", "Prawo ulicy", number_of_episodes=60)


class KnownWorksTests(StoreTestCase):
    def setUp(self):
        super().setUp()
        self.place = self.folder / "known.sqlite3"
        self.known = sqlite3.connect(self.place)
        self.addCleanup(self.known.close)
        self.known.executescript(known_works._SCHEMA)

    def collect(self, tmdb, days=0):
        return dict(known_works.collect(self.known, tmdb, NOW + days * DAY))

    def test_every_year_is_asked_for_once(self):
        years = [year for first, last in known_works.years(2027) for year in range(first, last + 1)]
        self.assertEqual(years, list(range(1870, 2029)))

    def test_the_best_known_come_first(self):
        tmdb = Tmdb([SMALL, UNSEEN, PARASITE, GODFATHER], [WIRE])
        with mock.patch.object(known_works.title_search, "TOGETHER", 1):
            self.assertEqual(self.collect(tmdb), {"read": 4, "known": 4, "waiting": 0})
        self.assertEqual(tmdb.pages, ["238", "496243", "1438", "900"])

    def test_it_goes_on_where_the_time_was_over(self):
        lists = 2 * len(known_works.years(2027))
        films = [work(number, 2019, number, f"Film {number}") for number in range(1001, 1008)]
        with mock.patch.object(known_works, "AT_ONCE", 2), mock.patch.object(known_works.title_search, "TOGETHER", 1):
            # Seven films stand on four pages of a list, and every other list is one question.
            self.assertEqual(self.collect(Tmdb(films, answers=lists + 3 + 3)), {"read": 3, "known": 3, "waiting": 4})
            later = Tmdb(films)
            self.assertEqual(self.collect(later), {"read": 4, "known": 7, "waiting": 0})
        self.assertEqual((later.pages, later.questions()), (["1004", "1003", "1002", "1001"], 4))

    def test_old_pages_are_read_again(self):
        self.collect(Tmdb([PARASITE, GODFATHER]))
        again = Tmdb([{**PARASITE, "names": ("기생충", "Parasite", "Pasożyt")}, {**GODFATHER, "is_gone": True}])
        self.assertEqual(self.collect(again, 119), {"known": 2, "waiting": 0})
        self.assertEqual(self.collect(again, 121), {"read": 1, "known": 1, "waiting": 0})
        self.assertEqual(self.known.execute("SELECT tmdb_id, names FROM works").fetchall(), [("496243", "기생충\nParasite\nPasożyt")])

    def store_with(self, *about):
        self.collect(Tmdb(*about))
        title_store.build([self.catalog()], self.folder / "titles.sqlite3", known=self.place, now=1, processes=1)
        store = title_store.Store.open(self.folder / "titles.sqlite3")
        self.addCleanup(store.connection.close)
        return store

    def test_what_the_store_makes_of_them(self):
        store = self.store_with([PARASITE, GODFATHER, SMALL], [WIRE])
        for name, kind, number in (("Parasit (2019)", "movie", "496243"), ("Paraziták (2019)", "movie", "496243"), ("PL - Ojciec Chrzestny (1972)", "movie", "238"),
                                   ("Beast (2022)", "movie", None), ("Prawo ulicy", "series", "1438")):
            found = title_store.identify([Title(read(name), episodes=60 if kind == "series" else 0)], kind, store)[0]
            self.assertEqual(found and found.work.tmdb_id, number, name)
        facts = store.facts("movie", ["496243", "238"])
        self.assertEqual((facts["496243"]["overview"], facts["496243"]["runtimeMinutes"]), ("About 기생충.", 133))
        self.assertEqual(facts["238"]["voteCount"], 900)  # What our own list told stays.
        self.assertEqual(store.pictured("movie", ["/official496243.jpg"])["/official496243.jpg"].tmdb_id, "496243")

    def test_the_commands(self):
        """The first collects, and the second makes the store."""
        said = io.StringIO()
        with mock.patch.dict("os.environ", {"TMDB_API_KEY": "k", "TMDB_READ_ACCESS_TOKEN": ""}), contextlib.redirect_stdout(said), \
                mock.patch.object(known_works.title_search, "Clients", lambda *_about, **_more: Tmdb([PARASITE])):
            known_works.main(["--out", str(self.folder / "new.sqlite3")])
        told = json.loads(said.getvalue())
        self.assertEqual((told["known"], told["waiting"]), (1, 0))
        with contextlib.redirect_stdout(io.StringIO()) as said:
            title_store.main(["--catalog", str(self.catalog()), "--known", str(self.folder / "new.sqlite3"), "--out", str(self.folder / "titles.sqlite3")])
        self.assertEqual(json.loads(said.getvalue())["worksOfMovies"], 5)

    def test_without_a_key_there_is_nothing_to_do(self):
        with mock.patch.dict("os.environ", {"TMDB_API_KEY": "", "TMDB_READ_ACCESS_TOKEN": ""}), contextlib.redirect_stderr(io.StringIO()) as said, \
                self.assertRaises(SystemExit):
            known_works.main(["--out", str(self.place)])
        self.assertIn("TMDB_API_KEY", said.getvalue())


if __name__ == "__main__":
    unittest.main()
