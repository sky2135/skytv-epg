"""What TMDB is asked about a title, and which of its works the title means."""
from __future__ import annotations

import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import title_search
from title_search import Clients, language_to_ask
from title_reading import read
from title_store import Title, Usual, Work
from tests.test_title_store import DARK, StoreTestCase, about


def work(facts, *names, kind="movie", poster="", **in_language):
    """A work of TMDB with its names: the English one, others that only its own page tells, and those in some languages."""
    return kind, facts, {"en": names[0] if names else facts["originalTitle"], **in_language}, (*names, *in_language.values()), poster


class Tmdb:
    """A stand-in for TMDB and for ``Clients``. It knows some works and writes down what it is asked."""

    def __init__(self, *works, is_silent=False):
        self.works, self.is_silent = works, is_silent
        self.asked = []
        self.without_answer = 0

    def mine(self):
        return self

    def questions(self):
        return len(self.asked)

    def close(self):
        pass

    def trending(self, _kind):
        return {}

    def works_named(self, kind, name, year, language):
        self.asked.append((name, year, language))
        words = set(name.casefold().split())
        return None if self.is_silent else [
            [facts["tmdbId"], names.get(language, names["en"]), facts["originalTitle"], facts["releaseDate"], facts["voteCount"],
             facts["originalLanguage"], [], "", poster]
            for of_kind, facts, names, others, poster in self.works
            if of_kind == kind and year in (None, facts["releaseDate"][:4])
            and any(words <= set(known.casefold().split()) for known in (facts["originalTitle"], *names.values(), *others))]

    def work(self, kind, number):
        self.asked.append(number)
        return None if self.is_silent else next(
            ({"details": facts, "names": [*names.values(), *others], "countries": [], "seasons": {}}
             for of_kind, facts, names, others, _poster in self.works if of_kind == kind and facts["tmdbId"] == number), {})


def usual(**languages):
    """What a list told about its folders: ``Tamil="ta"`` has 200 Tamil works."""
    learned = Usual()
    for folder, language in languages.items():
        for _turn in range(200):
            learned.add((f"folder {folder}",), Work("1", "2020", 9, language))
    return learned


class LanguageTests(unittest.TestCase):
    def test_works_shall_be_named_as_the_title_is(self):
        for name, spoken, language in (
                ("Der Pate", "de", "de"), ("The Godfather", None, "en"), ("Hey Ram", "ta", "en"), ("ஹே ராம்", None, "ta"),
                ("مسلسل وادي الذئاب", "ar", "ar"), ("Седем часа", "bg", "bg"), ("Седем часа", None, "ru"), ("हे राम", "mr", "mr"),
                ("हे राम", None, "hi"), ("神", "zh", "en")):
            self.assertEqual(language_to_ask(name, spoken), language, name)


class SearchTests(StoreTestCase):
    """The store knows The Godfather, two films called Beast, and Dark with five episodes."""

    def setUp(self):
        super().setUp()
        self.known = self.store()

    def find(self, tmdb, title, kind="movie", spoken=None, learned=None, **more):
        answer, = title_search.search([(Title(read(title, kind=kind), **more), spoken)], kind, self.known, learned or usual(EN="en"), tmdb)
        return answer and (answer.found.work.tmdb_id, answer.found.how)

    def test_a_name_in_another_language(self):
        tmdb = Tmdb(work(about(5, "The Sea", 2001), "The Sea", de="Das Meer"), work(about(6, "The Sea", 1990), "The Sea", de="Das Meer"))
        self.assertEqual(self.find(tmdb, "Das Meer (2001)", spoken="de"), ("5", "search"))
        self.assertEqual(tmdb.asked, [("Das Meer", "2001", "de"), "5"])

    def test_what_is_told_about_a_work(self):
        answer, = title_search.search([(Title(read("The Sea (2001)", kind="movie")), None)], "movie", self.known, usual(EN="en"),
                                      Tmdb(work(about(5, "The Sea", 2001))))
        self.assertEqual(answer.facts["overview"], "About The Sea.")

    def test_a_work_of_the_store_is_not_asked_about(self):
        """The store has all about it, only not this name."""
        tmdb = Tmdb(work(about(238, "The Godfather", 1972), it="Il padrino"))
        answer, = title_search.search([(Title(read("Il padrino (1972)", kind="movie")), "it")], "movie", self.known, usual(EN="en"), tmdb)
        self.assertEqual((answer.found.work.tmdb_id, answer.facts, tmdb.asked), ("238", None, [("Il padrino", "1972", "it")]))

    def test_a_name_that_only_the_page_of_a_work_tells(self):
        tmdb = Tmdb(work(about(5, "Sijjin", 2023, "id"), "Sijjin", "Księga potępionych"))
        self.assertEqual(self.find(tmdb, "Księga potępionych (2023)", spoken="pl"), ("5", "search"))
        self.assertEqual(self.find(tmdb, "Księga potępionych (2009)", spoken="pl"), None)

    def test_the_year_of_a_list_can_be_wrong_by_one(self):
        tmdb = Tmdb(work(about(5, "Body of Water", 2015)), work(about(6, "Body of Water", 1981)))
        self.assertEqual(self.find(tmdb, "Body of Water (2016)"), ("5", "search"))
        self.assertEqual(self.find(tmdb, "Body of Water (1999)"), None)

    def test_two_works_of_one_name_and_year(self):
        """Nearly everybody means the one that is far better known, unless its language is strange in the folder."""
        learned = usual(Tamil="ta", French="fr")
        for votes, rival, found in ((2000, 3, ("5", "search")), (2000, 100, None), (40, 0, None)):
            tmdb = Tmdb(work(about(5, "Nobody", 2021, "en", votes)), work(about(6, "Nobody", 2021, "en", rival)))
            self.assertEqual(self.find(tmdb, "Nobody (2021)"), found, (votes, rival))
        tmdb = Tmdb(work(about(5, "Nobody", 2021, "ta", 2000)), work(about(6, "Nobody", 2021, "fr", 3)))
        self.assertEqual([self.find(tmdb, "Nobody (2021)", learned=learned, folder=folder) for folder in ("Tamil", "French")],
                         [("5", "search"), None])

    def test_short_films_are_hardly_in_a_list(self):
        long = work(about(6, "Nobody", 2021, votes=0, runtimeMinutes=90))
        for votes, found in ((0, None), (9, ("5", "search")), (10, ("5", "search"))):
            short = work(about(5, "Nobody", 2021, votes=votes, runtimeMinutes=9))
            self.assertEqual(self.find(Tmdb(short), "Nobody (2021)"), found, votes)
            self.assertEqual(self.find(Tmdb(short, long), "Nobody (2021)"), ("6", "search") if votes < 10 else None, votes)

    def test_all_is_asked_before_something_doubtful_is_taken(self):
        """The year of a list can be wrong by one, so a short film of that year is no reason to stop."""
        short, other = work(about(5, "Nobody", 2021, votes=9, runtimeMinutes=9)), work(about(6, "Nobody", 2022, votes=900, runtimeMinutes=90))
        self.assertEqual(self.find(Tmdb(short, other), "Nobody (2021)"), ("6", "search"))

    def test_the_episodes_tell_shows_apart(self):
        tmdb = Tmdb(work(about(5, "Missing", 2003, episodeCount=55), kind="series"), work(about(6, "Missing", 2012, episodeCount=10), kind="series"))
        self.assertEqual(self.find(tmdb, "Missing", "series", episodes=10), ("6", "search"))
        self.assertEqual(self.find(tmdb, "Missing", "series", episodes=55), ("5", "search"))
        self.assertEqual(self.find(tmdb, "Missing", "series", episodes=3), None)

    def test_a_show_of_the_store_can_be_a_rival(self):
        other = work(about(5, "Dark", 2001, "de", episodeCount=40), kind="series")
        self.assertEqual(self.find(Tmdb(other, work(DARK, kind="series")), "Dark", "series", episodes=5, learned=usual(EN="de")), ("70", "search"))

    def test_a_piece_of_a_name_proves_little(self):
        dexter = about(5, "Dexter", 2006, votes=6000, episodeCount=96)
        self.assertEqual(self.find(Tmdb(work(dexter, kind="series")), "Dexter - Grzech pierworodny", "series", episodes=10), None)
        self.assertEqual(self.find(Tmdb(work(dexter, "Dexter", "Dexter Grzech pierworodny", kind="series")),
                                   "Dexter - Grzech pierworodny", "series", episodes=10), ("5", "search"))

    def test_the_second_name_of_a_title(self):
        tmdb = Tmdb(work(about(5, "Yevade Subramanyam", 2015, "te")))
        self.assertEqual(self.find(tmdb, "Yeh Hai Zindagi (Yevade Subramanyam) (2015)"), ("5", "search"))

    def test_a_second_name_can_be_a_station(self):
        tmdb = Tmdb(work(about(5, "Green TV", 2024, episodeCount=30), kind="series"))
        self.assertEqual(self.find(tmdb, "Green TV", "series", episodes=20), ("5", "search"))
        self.assertEqual(self.find(tmdb, "Raaz (Green TV)", "series", episodes=20), None)

    def test_the_number_that_a_list_gives(self):
        tmdb = Tmdb(work(about(5, "Nobody", 2021)), work(about(6, "Somebody else", 1999)))
        self.assertEqual(self.find(tmdb, "Nobody", tmdb_id="5"), ("5", "number"))
        self.assertEqual(tmdb.asked, ["5"])
        self.assertEqual(self.find(tmdb, "Nobody (2021)", tmdb_id="6"), ("5", "search"))  # The number is another film's.

    def test_the_poster_that_a_list_shows(self):
        tmdb = Tmdb(*(work(about(number, "Nobody", 2021), poster=f"/{number}.jpg") for number in (5, 6, 7)))
        self.assertEqual(self.find(tmdb, "Nobody (2021)"), None)
        self.assertEqual(self.find(tmdb, "Nobody (2021)", picture="/6.jpg"), ("6", "search"))

    def test_few_questions_for_many_works(self):
        tmdb = Tmdb(*(work(about(number, "Nobody", 2021)) for number in range(10, 16)))
        self.assertEqual(self.find(tmdb, "Nobody (2021)"), None)
        self.assertEqual(tmdb.asked, [("Nobody", "2021", "en"), "10", "11", "12", ("Nobody", None, "en")])

    def test_when_nobody_answers(self):
        """After some titles nothing more is asked. They stay unknown until the next time."""
        tmdb = Tmdb(is_silent=True)
        with mock.patch.object(title_search, "SILENT", 3), mock.patch.object(title_search, "TOGETHER", 1):
            answers = title_search.search([(Title(read(f"Film {letter} (2001)", kind="movie")), None) for letter in "ABCDEFGH"], "movie",
                                          self.known, usual(EN="en"), tmdb)
        self.assertEqual((answers, tmdb.without_answer, tmdb.questions()), ([None] * 8, 8, 3))

    def test_a_name_without_letters_is_no_name(self):
        tmdb = Tmdb(work(about(5, "Nobody", 2021), "Nobody", "…"))
        with mock.patch.object(tmdb, "works_named", lambda *_question: [["5", "…", "…", "2021-05-01", 9, "en", [], "", ""]]):
            self.assertEqual(self.find(tmdb, "♥ (2021)"), None)


class ClientsTests(StoreTestCase):
    def test_each_thread_has_a_client(self):
        """They share the pace and the answers of earlier runs."""
        clients = Clients(self.folder, "token", "", per_second=1000, minutes=1)
        seen = [clients.mine(), clients.mine()]
        thread = threading.Thread(target=lambda: seen.append(clients.mine()))
        thread.start()
        thread.join()
        self.assertIs(seen[0], seen[1])
        self.assertIsNot(seen[0], seen[2])
        self.assertEqual((seen[0].cache_dir, seen[0].session.pacer), (seen[2].cache_dir, seen[2].session.pacer))
        for client in (seen[0], seen[2]):
            client.stats["requests"] = 3
        self.assertEqual(clients.questions(), 6)
        clients.close()

    def test_the_time_ends(self):
        clients = Clients(self.folder, "token", "", minutes=0)
        self.assertIsNone(clients.mine().works_named("movie", "Nobody", "2021", "en"))
        self.assertEqual(clients.questions(), 0)


if __name__ == "__main__":
    unittest.main()
