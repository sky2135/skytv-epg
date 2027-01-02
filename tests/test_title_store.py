"""The store of every known movie and show, and which work a title means."""
from __future__ import annotations

from collections import defaultdict
import contextlib
import io
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_skytvplayer_catalog as app
import title_store
from title_reading import read
from title_store import Named, Store, StoreError, Title, Usual, Work, article, choose, groups, key
import vod_tmdb

NOW = "2026-12-30T12:00:00Z"
PICTURE = "https://image.tmdb.org/t/p/w500/{}.jpg"


def about(number, name, year, language="en", votes=900, **more):
    """A work as TMDB tells it."""
    return {**vod_tmdb._empty(str(number), "matched_search"), "originalTitle": name, "originalLanguage": language,
            "releaseDate": f"{year}-05-01", "voteCount": votes, "overview": f"About {name}.", "adult": False,
            "posterUrl": PICTURE.format(f"official{number}"), **more}


class Tmdb:
    """A stand-in for TMDB that knows works by the IDs of our own titles."""

    def __init__(self, works=()):
        self.works = dict(works)
        self.stats = {"requests": 0}
        self.max_requests = 100
        self.asked = []

    def trending(self, _kind):
        return {}

    def enrich(self, item, kind):
        self.asked.append(item["title"])
        return dict(self.works.get((kind, item["id"])) or vod_tmdb._empty(None))


GODFATHER, TAMIL_BEAST, BEAST = about(238, "The Godfather", 1972), about(31, "Beast", 2022, "ta", 90), about(32, "Beast", 2022)
DARK = about(70, "Dark", 2017, "de", 5000, seasonCount=1, episodeCount=5)
UNUSUAL = about(33, "A Long and Unusual Name", 2011, votes=3)


def source(movies=(), shows=()):
    """What a server answers: (number, title, folder) of movies, and (number, title, folder, episodes) of shows."""
    folders = {name: str(number) for number, name in enumerate(dict.fromkeys(row[2] for row in (*movies, *shows)), 1)}
    categories = [{"category_id": number, "category_name": name} for name, number in folders.items()]
    return {
        "get_vod_categories": categories, "get_series_categories": categories,
        "get_vod_streams": [{"stream_id": number, "name": title, "category_id": folders[folder]} for number, title, folder in movies],
        "get_series": [{"series_id": number, "name": title, "category_id": folders[folder]} for number, title, folder, _count in shows],
        "series_details": {str(number): {"episodes": {"1": [
            {"id": str(1000 * number + turn), "episode_num": turn, "title": f"Episode {turn}", "container_extension": "mkv"}
            for turn in range(1, count + 1)]}} for number, _title, _folder, count in shows}}


# What our own servers have, and what TMDB said of it.
OWN = source(
    [(1, "EN - The Godfather (1972)", "EN"), (2, "DE - Der Pate (1972)", "DE"), (3, "Beast (2022)", "Tamil"), (4, "Beast (2022)", "EN"),
     (5, "A Long and Unusual Name (2012)", "EN"), (6, "Nobody knows this (1999)", "EN")],
    [(7, "DE - Dark (2017)", "DE", 5)])
SAID = {("movie", "1"): GODFATHER, ("movie", "2"): GODFATHER, ("movie", "3"): TAMIL_BEAST, ("movie", "4"): BEAST,
        ("movie", "5"): UNUSUAL, ("series", "7"): DARK}


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)

    def catalog(self, name="catalog", server="server_1", answers=None, said=None):
        """A published catalog, made by the builder."""
        with contextlib.redirect_stdout(io.StringIO()):
            app.build(self.folder / name, self.folder / "cache", [(server, answers or OWN, None)], Tmdb(SAID if said is None else said), NOW)
        return self.folder / name

    def store(self, *catalogs):
        title_store.build(catalogs or [self.catalog()], self.folder / "titles.sqlite3", now=1, processes=1)
        store = Store.open(self.folder / "titles.sqlite3")
        self.addCleanup(store.connection.close)
        return store


class KeyTests(unittest.TestCase):
    def test_names_that_are_one(self):
        for one, other in (("The Godfather", "Godfather"), ("Amélie", "AMELIE"), ("Fast & Furious", "Fast and Furious"),
                           ("Rocky II", "Rocky 2"), ("Spider-Man", "Spider Man"), ("Schindler's List", "Schindler’s List"),
                           ("Smørrebrød", "Smorrebrod"), ("أفلام", "افلام")):
            self.assertEqual(key(one), key(other), one)

    def test_names_that_are_not(self):
        for one, other in (("Rocky", "Rocky 2"), ("I, Robot", "1 Robot"), ("The", ""), ("And", ""), ("हिन्दी", "हनद")):
            self.assertNotEqual(key(one), key(other), one)


def made_in(language, **more):
    return Work("9", "2020", 900, language, **more)


class ChooseTests(unittest.TestCase):
    """A name and a year prove a work. A name alone does only if it is long or widely known, and nobody else has it."""

    LONG = "A Long and Unusual Name"

    def choose(self, title, *works, kind="movie", usual=None, **more):
        """``works`` are (name, number, year, and what else tells it apart)."""
        named = defaultdict(list)
        for name, number, year, *told in works:
            told = dict(*told)
            written = frozenset((article(name), *told.pop("years", ())))
            named[key(name)].append(Named(Work(str(number), year, told.pop("votes", 900), told.pop("language", "en"), **told), written))
        found = choose(Title(read(title, kind=kind), **more), named, usual)
        return found and (found.work.tmdb_id, found.how)

    def test_a_name_and_its_year(self):
        self.assertEqual(self.choose(f"{self.LONG} (2011)", (self.LONG, 1, "2011")), ("1", "year"))
        self.assertIsNone(self.choose(f"{self.LONG} (1995)", (self.LONG, 1, "2011")))
        self.assertIsNone(self.choose(f"{self.LONG} (2011)", (self.LONG, 1, "2011"), (self.LONG, 2, "2011")))

    def test_a_list_can_be_a_year_off(self):
        for year, more, found in (("2012", {}, ("1", "next year")), ("2012", {"votes": 3}, None), ("2013", {}, None),
                                  ("2014", {"years": ["2014"], "votes": 3}, ("1", "listed year"))):
            self.assertEqual(self.choose(f"{self.LONG} ({year})", (self.LONG, 1, "2011", more)), found)
        self.assertIsNone(self.choose("Beast (2023)", ("Beast", 1, "2022")))  # Short names are too many for that.

    def test_a_short_name_needs_a_usual_language(self):
        """"Beast (2022)" in a folder of Tamil films is not the American one."""
        usual = Usual()
        for number in range(200):
            usual.add(("folder Tamil",), made_in("ta" if number else "en"))
            usual.add(("folder EN",), made_in("en"))
        other = "Beast", 2, "1999"
        for folder, language, found in (("Tamil", "ta", ("1", "year")), ("Tamil", "zu", None), ("EN", "en", ("1", "year"))):
            self.assertEqual(self.choose("Beast (2022)", ("Beast", 1, "2022", {"language": language}), other, usual=usual, folder=folder), found)
        self.assertIsNone(self.choose("Beast (2022)", ("Beast", 1, "2022")))  # as long as nothing tells what is usual
        for votes, language, found in ((900, "zu", ("1", "year")), (3, "zu", None), (3, "ta", ("1", "year"))):  # If no other work has the name
            beast = "Beast", 1, "2022", {"language": language, "votes": votes}
            self.assertEqual(self.choose("Beast (2022)", beast, usual=usual, folder="Tamil"), found)

    def test_a_film_among_documentaries(self):
        usual = Usual()
        for number in range(40):
            usual.add(("folder DOCU",), made_in("en", is_documentary=number % 10 != 0))
            usual.add(("folder EN",), made_in("en"))
        for folder, is_documentary, found in (("DOCU", False, None), ("DOCU", True, ("1", "year")), ("EN", False, ("1", "year")),
                                              ("EN", True, ("1", "year"))):
            visit = "The Visit", 1, "2015", {"is_documentary": is_documentary}
            self.assertEqual(self.choose("The Visit (2015)", visit, usual=usual, folder=folder), found, (folder, is_documentary))

    def test_an_article_tells_short_names_apart(self):
        usual = Usual()
        usual.add((), made_in("en"))
        ride, the_ride = ("Ride", 1, "2023"), ("The Ride", 2, "2023")
        self.assertIsNone(self.choose("Ride (2023)", the_ride, usual=usual))
        self.assertEqual(self.choose("Ride (2023)", ride, the_ride, usual=usual), ("1", "year"))
        self.assertEqual(self.choose("Ride, The (2023)", ride, the_ride, usual=usual), ("2", "year"))
        self.assertEqual(self.choose("Long and Unusual Name (2011)", (self.LONG, 1, "2011")), ("1", "year"))

    def test_a_name_without_a_year(self):
        self.assertEqual(self.choose(self.LONG, (self.LONG, 1, "2011", {"votes": 3})), ("1", "name"))
        self.assertIsNone(self.choose(self.LONG, (self.LONG, 1, "2011"), (self.LONG, 2, "1950")))
        self.assertIsNone(self.choose(self.LONG, (self.LONG, 1, "2011", {"is_adult": True})))
        usual = Usual()
        usual.add((), made_in("en"))
        self.assertEqual(self.choose("Beast", ("Beast", 1, "2022"), usual=usual), ("1", "name"))
        self.assertIsNone(self.choose("Beast", ("Beast", 1, "2022", {"votes": 3}), usual=usual))

    def test_a_number_that_was_taken_for_the_year(self):
        self.assertEqual(self.choose("Death Race from the Year 2000", ("Death Race from the Year 2000", 1, "1975")), ("1", "name"))
        self.assertEqual(self.choose("Long Wonder Woman 1984", ("Long Wonder Woman 1984", 1, "2020")), ("1", "name"))

    def test_another_way_to_read_a_title_needs_its_year(self):
        known = ("The Godfather of Them All", 1, "1972")
        self.assertEqual(self.choose("Le Parrain (The Godfather of Them All) (1972)", known), ("1", "year"))
        self.assertIsNone(self.choose("Le Parrain (The Godfather of Them All)", known))

    def test_a_second_name_has_to_be_known(self):
        trap = ("The Trap of a Lifetime", 1, "2017")
        self.assertIsNone(self.choose("The Trap of a Lifetime (Tuzak)", trap, kind="series"))
        self.assertEqual(self.choose("The Trap of a Lifetime (Tuzak)", trap, ("Tuzak", 1, "2017"), kind="series"), ("1", "name"))

    def test_shows_by_their_episodes(self):
        shows = ("Ghosts", 1, "2019", {"episodes": 34}), ("Ghosts", 2, "2021", {"episodes": 81})
        self.assertEqual(self.choose("Ghosts", *shows, kind="series", episodes=34), ("1", "episodes"))
        self.assertIsNone(self.choose("Ghosts", *shows, kind="series", episodes=50))
        self.assertIsNone(self.choose("Ghosts", *shows, kind="series"))
        long = (self.LONG, 1, "2019", {"episodes": 200, "votes": 3})
        self.assertEqual(self.choose(self.LONG, long, kind="series", episodes=150), ("1", "name"))
        for count in (3, 900):  # A list has neither so few episodes of it nor more than there are.
            self.assertIsNone(self.choose(self.LONG, long, kind="series", episodes=count))
        usual = Usual()
        usual.add((), made_in("en"))
        for count, found in ((5, None), (20, ("1", "name")), (31, ("1", "name")), (40, None)):
            self.assertEqual(self.choose("Divorced", ("Divorced", 1, "2016", {"episodes": 30}), kind="series", episodes=count, usual=usual), found)

    def test_a_show_that_tmdb_has_barely_begun(self):
        """Its page has one episode, and the list all 42. For a show that many know, the page is complete."""
        usual = Usual()
        for _turn in range(40):
            usual.add(("folder ",), Work("9", "2020", 9, "ur"))
        for votes, count, found in ((0, 1, ("1", "name")), (0, 0, ("1", "name")), (0, 8, None), (900, 1, None)):
            show = "Ghulam Bashah", 1, "2026", {"episodes": count, "votes": votes, "language": "ur"}
            self.assertEqual(self.choose("Ghulam Bashah", show, kind="series", episodes=42, usual=usual), found, (votes, count))

    def test_shows_of_one_name_by_the_station_of_their_folder(self):
        """"About Face" among the shows of ITV is the comedy of 1989, and not the one about surgeons."""
        usual = Usual()
        for station, folder in (("ITV1", "ITV Hub"), *((station, "US") for station in ("Bravo", "NBC", "ABC", "CBS", "FOX", "HBO", "AMC", "Syfy", "TNT"))):
            for _number in range(20):
                usual.add((f"folder {folder}",), made_in("en", stations=frozenset({station})))
        comedy = "About Face", 1, "1989", {"episodes": 12, "stations": frozenset({"ITV1"})}
        surgeons = "About Face", 2, "2025", {"episodes": 6, "stations": frozenset({"Bravo"})}
        for folder, episodes, found in (("ITV Hub", 10, ("1", "station")), ("ITV Hub", 1, None), ("ITV Hub", 90, None), ("US", 10, None), ("", 10, None)):
            self.assertEqual(self.choose("About Face", comedy, surgeons, kind="series", usual=usual, folder=folder, episodes=episodes),
                             found, (folder, episodes))

    def test_a_show_does_not_vouch_for_its_own_station(self):
        usual = Usual()
        for number in range(40):
            usual.add(("folder Syndication" if number < 9 else "folder US",), made_in("en", stations=frozenset({"CBS"})))
        canal = made_in("fr", stations=frozenset({"Canal+"}))
        usual.add(("folder Syndication",), canal)
        self.assertLessEqual(usual.at_home(("folder Syndication",), canal), 1)

    def test_what_a_title_stands_with(self):
        for title, told in (("EN - Dark", ("folder X", "said en")), ("QX - Dark (Hindi)", ("folder X", "said hi")), ("Dark", ("folder X",))):
            self.assertEqual(groups(Title(read(title), "X")), told)


class Known:
    """A store in memory: its works by the key of their name."""

    def __init__(self, works):
        self.by_key = {key(name): [Named(work)] for name, work in works.items()}

    def named(self, _kind, keys):
        return {spelled: self.by_key[spelled] for spelled in keys if spelled in self.by_key}

    def pictured(self, _kind, _paths):
        return {}

    works = pictured


class WholeListTests(unittest.TestCase):
    def test_a_show_of_a_station_that_is_strange_in_its_folder(self):
        """"Before We Die" among the shows of Channel 4 is not the Swedish one, if the store knows no other."""
        of = {"Channel4": "Channel 4", "Nordic": "SVT1"}
        shows = {f"{station} show number {number}": Work(f"{number}{station[-1]}", "2020", 900, "en", episodes=6, stations=frozenset({station}))
                 for station in of.values() for number in range(60)}
        swedish = Work("1", "2017", 900, "sv", episodes=18, stations=frozenset({"SVT1"}))
        asked = [Title(read(name, kind="series"), folder, episodes=6) for folder, station in of.items() for name in shows if name.startswith(station)]
        before = [Title(read("Before We Die", kind="series"), folder, episodes=12) for folder in of]
        *_, among_others, at_home = title_store.identify([*asked, *before], "series", Known({**shows, "Before We Die": swedish}))
        self.assertIsNone(among_others)
        self.assertEqual(at_home.work, swedish)


class FileTests(StoreTestCase):
    def found(self, store, *titles, kind="movie", **more):
        asked = [Title(read(title, kind=kind), **more) for title in titles]
        return [found and (found.work.tmdb_id, found.how) for found in title_store.identify(asked, kind, store)]

    def test_every_name_of_a_work(self):
        store = self.store()
        self.assertEqual(self.found(store, "Der Pate (1972)", "The Godfather (1972)", "Godfather, The - 1972", "Nobody knows this (1999)"),
                         [("238", "year")] * 3 + [None])
        self.assertEqual(self.found(store, "Dark (2017)", kind="series", episodes=5), [("70", "episodes")])
        self.assertEqual(self.found(store, "A Long and Unusual Name (2012)"), [("33", "listed year")])

    def test_a_poster_or_a_number_proves_a_work_of_that_name_or_year(self):
        store = self.store()
        self.assertEqual(self.found(store, "Beast (2022)"), [None])  # two films
        self.assertEqual(self.found(store, "Beast (2022)", picture="/official31.jpg"), [("31", "picture")])
        self.assertEqual(self.found(store, "Beast", tmdb_id="32"), [("32", "number")])
        self.assertEqual(self.found(store, "Beast {tmdb-32}"), [("32", "number")])
        self.assertEqual(self.found(store, "Something else (1972)", tmdb_id="32"), [None])

    def test_the_stations_of_a_show(self):
        with_stations = {**DARK, "originalPlatforms": [{"name": "Netflix", "type": "streaming_service"}, {"name": "ZDF, neo", "type": "network"}]}
        store = self.store(self.catalog("other", said={**SAID, ("series", "7"): with_stations}))
        self.assertEqual(store.works("series", ["70"])["70"].stations, {"Netflix", "ZDF, neo"})
        self.assertEqual(self.store().works("series", ["70"])["70"].stations, frozenset())

    def test_the_facts_are_those_of_the_lookup(self):
        facts = self.store().facts("movie", ["238", "404"])
        self.assertEqual(list(facts), ["238"])
        self.assertEqual({name: facts["238"][name] for name in ("tmdbId", "overview", "originalTitle", "posterUrl")},
                         {name: GODFATHER[name] for name in ("tmdbId", "overview", "originalTitle", "posterUrl")})

    def test_names_that_it_has(self):
        store = self.store()
        self.assertEqual([store.has("movie", title) for title in ("Der Pate (1972)", "Dark", "Nobody knows this")], [True, False, False])
        self.assertTrue(store.has("series", "Dark"))

    def test_several_catalogs(self):
        other = self.catalog("other", "server_2", source([(1, "Ojciec chrzestny (1972)", "PL")]), {("movie", "1"): GODFATHER})
        store = self.store(self.catalog(), other)
        self.assertEqual(self.found(store, "Ojciec chrzestny (1972)", "Der Pate (1972)"), [("238", "year")] * 2)

    def test_a_store_that_cannot_be_used(self):
        with self.assertRaisesRegex(StoreError, "no title store"):
            Store.open(self.folder / "missing.sqlite3")
        (self.folder / "broken.sqlite3").write_bytes(b"nothing" * 400)
        with self.assertRaisesRegex(StoreError, "damaged"):
            Store.open(self.folder / "broken.sqlite3")
        self.store()
        with contextlib.closing(sqlite3.connect(self.folder / "titles.sqlite3")) as connection:
            connection.execute("UPDATE title_store SET schema_version = 99")
            connection.commit()
        with self.assertRaisesRegex(StoreError, "another version"):
            Store.open(self.folder / "titles.sqlite3")

    def test_a_catalog_without_titles_leaves_the_old_store(self):
        before = self.store().connection.execute("SELECT count(*) FROM works").fetchone()
        empty = self.catalog("empty", answers=source([(1, "", "X")]))
        with self.assertRaisesRegex(StoreError, "no titles"):
            title_store.build([empty], self.folder / "titles.sqlite3", processes=1)
        with contextlib.closing(Store.open(self.folder / "titles.sqlite3").connection) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM works").fetchone(), before)
        self.assertEqual(sorted(path.name for path in self.folder.glob("*titles*")), ["titles.sqlite3"])


if __name__ == "__main__":
    unittest.main()
