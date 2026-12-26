"""Titles that hold several names, or that no lookup searches for, take the work that one of these stands for."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_skytvplayer_catalog as app  # noqa: E402
from vod_show_episodes import Episodes  # noqa: E402
from vod_title_names import Title, read, settle  # noqa: E402
from vod_tmdb import TmdbClient  # noqa: E402

MISSING = {"tmdbId": None, "matchStatus": "no_match", "originalLanguage": None, "voteCount": None}
POSTER = "https://image.tmdb.org/t/p/w500"


class Tmdb:
    """A TMDB with a few works. It finds one under each word of its names, as the real one does."""

    def __init__(self, *works):
        self.works = {work.id: work for work in works}
        self.asked = []
        self.is_silent = False

    def works_named(self, kind, name, year, language):
        self.asked.append((name, year, language))
        if self.is_silent:
            return None
        words = set(name.casefold().split())
        return [[work.id, work.names.get(language, work.title), work.original, work.day, work.votes, work.language,
                 list(work.countries), work.text, work.pictures[0] if work.pictures else ""]
                for work in self.works.values() if year in (None, work.day[:4]) and any(
                    words & set(title.casefold().split()) for title in (work.title, work.original, *work.names.values()))]

    def has_poster(self, kind, identifier, picture):
        self.asked.append((identifier, picture))
        return picture in self.works[identifier].pictures

    def film(self, identifier):
        work = self.works[identifier]
        return {"details": {
            "tmdbId": work.id, "matchStatus": "matched_search", "originalTitle": work.original, "releaseDate": work.day,
            "originalLanguage": work.language, "voteCount": work.votes, "adult": work.adult, "runtimeMinutes": work.minutes,
            "overview": work.text or f"About {work.title}", "genres": ["Drama"], "cast": [],
            "posterUrl": f"{POSTER}{work.pictures[0]}" if work.pictures else None, "backdropUrl": None}}

    def show(self, identifier):
        return {**self.film(identifier), "seasons": self.works[identifier].seasons}


def work(identifier, title, day, language="en", *, original=None, votes=100, pictures=(), countries=(), text="", minutes=100,
         seasons=None, adult=False, **names):
    """``names`` are the titles in other languages."""
    return SimpleNamespace(
        id=str(identifier), title=title, original=original or title, day=f"{day}-06-01" if len(day) == 4 else day,
        language=language, votes=votes, pictures=pictures, countries=countries, text=text, minutes=minutes,
        seasons=seasons or {1: 10}, adult=adult, names=names)


class ReadTests(unittest.TestCase):
    def test_what_a_name_holds(self):
        for name, *names in (
                ("Golden Boy (Yalı Çapkını)", "Golden Boy", "Yalı Çapkını"),
                ("بیگانه : زمین / Alien: Earth", "بیگانه : زمین", "Alien: Earth"),
                ("Abutaleb ابوطالب", "Abutaleb", "ابوطالب"),
                ("Martyrs(Mártires)", "Martyrs", "Mártires"),
                ("فيلم باب الحديد", "باب الحديد"),
                ("DHCAM فيلم العرافة واللعنة", "العرافة واللعنة"),
                ("الفيلم المغربي ولد الحمرية", "ولد الحمرية"),
                ("Robin Hood (V.Extendida)", "Robin Hood"),
                ("BANDYCI CZASU (AI)", "BANDYCI CZASU"),
                ("Movie (4K) (Hindi)", "Movie"),
                # These are whole names.
                ("D(e)ad Man", "D(e)ad Man"), ("It", "It"), ("1917", "1917"), ("Cam", "Cam"), ("Kino", "Kino"),
                ("The Final Countdown", "The Final Countdown"), ("Dune: Part Two", "Dune: Part Two"),
                ("The Wayans Bros (1995-1999)", "The Wayans Bros"), ("WWE Main Event", "WWE Main Event")):
            with self.subTest(name):
                self.assertEqual(read(name).names, tuple(names))
                self.assertEqual(read(name)[-2:], (False, False))

    def test_countries_are_no_names(self):
        self.assertEqual(read("The X-Files (US)")[:3:2], (("The X-Files",), {"US"}))
        self.assertEqual(read("Nahir (ARG)")[:3:2], (("Nahir",), {"AR"}))

    def test_an_age_is_no_part(self):
        self.assertEqual([read(name)[::3] for name in ("Sausage Party (+18)", "South Park: Post Covid [+12] 2021)", "Kino (18+)")],
                         [(("Sausage Party",), False), (("South Park: Post Covid",), False), (("Kino",), False)])

    def test_parts_of_an_event_or_a_show(self):
        for name in ("UFC 308: Topuria vs. Holloway Perlims", "UFC 300 (Main Card)", "UFC 308 Countdown",
                     "UFC 303: Prelims Pereira vs. Prochazka 2", "UFC 322: Della Maddalena vs. Makhachev (Premlis)",
                     "UFC on ESPN 69 (Early prelims-Fight)", "UFC Fight Night 234: Ankalaev vs. Walker 2 Main",
                     "Night of Champions 2025 (WWE Countdown to the Night)", "WWE SummerSlam 2023 (2023) P1",
                     "Usyk vs Fury 2 (22.12.2024)", "City singler (Part 2)", "3 برنامج سين", "عشق الموسم الثاني"):
            with self.subTest(name):
                self.assertTrue(read(name).is_part or read(name).is_piece)


class NameTests(unittest.TestCase):
    kind = "movie"

    def setUp(self):
        self.count = 0
        # Folders in one language each.
        self.lists = [self.known(f"Title {language} {number}", language, number=f"{index}{number}", folder=language,
                                 year=f"{2000 + number}")
                      for index, language in enumerate(("en", "tr", "ar", "de"), 1) for number in range(20)]

    def title(self, name, year=None, folder="en", details=MISSING, **more):
        self.count += 1
        return Title(f"server_1:{self.kind}:{self.count}", folder, name, name, year, details,
                     **{"language": folder, "is_searched": False, **more})

    def known(self, name, language="en", *, number, folder="en", year="2020", **more):
        return self.title(name, year, folder, {
            "tmdbId": str(number), "matchStatus": "matched_id", "originalLanguage": language, "voteCount": 100,
            "releaseDate": f"{year}-05-01", "originalTitle": name, "adult": False, "overview": f"About {number}", **more})

    def settled(self, tmdb, *titles):
        found = settle(self.kind, [*self.lists, *titles], tmdb)
        return [found.get(title.content_id) for title in titles]

    def found(self, tmdb, *titles):
        return [details and details.get("tmdbId") for details in self.settled(tmdb, *titles)]


class MovieTests(NameTests):
    def test_each_name_is_looked_up_in_its_language(self):
        tmdb = Tmdb(work(501, "Cairo Station", "1958", "ar", original="باب الحديد"),
                    work(502, "Martyrs", "2008", "fr", es="Mártires"), work(503, "Martyrs", "2015", "en"))
        self.assertEqual(self.found(
            tmdb, self.title("فيلم باب الحديد", "1958", "ar"), self.title("Martyrs (Mártires)", None, "es")), ["501", "502"])
        self.assertEqual(tmdb.asked[0], ("باب الحديد", "1958", "ar"))

    def test_the_picture_tells_a_name_that_tmdb_does_not_have(self):
        tmdb = Tmdb(work(501, "The Teachers' Lounge", "2023", "de", pictures=("/a.jpg", "/b.jpg")),
                    work(502, "The Lounge", "2023", votes=900))
        self.assertEqual(self.found(
            tmdb, self.title("Teachers' Room Lounge", "2023", picture="/b.jpg"),
            self.title("Teachers' Room Lounge", "2023", picture="/c.jpg"),
            self.title("Teachers' Room Lounge", "2019", picture="/b.jpg")), ["501", None, None])

    def test_a_better_known_namesake_goes_before_the_picture(self):
        tmdb = Tmdb(work(501, "The Legend of Sleepy Hollow", "1999", votes=20, pictures=("/legend.jpg",)),
                    work(502, "Sleepy Hollow", "1999", votes=6000, pictures=("/sleepy.jpg",)))
        details, = self.settled(tmdb, self.title("Sleepy Hollow", "1999", picture="/legend.jpg", tmdb_id="501"))
        self.assertEqual((details["tmdbId"], details["rejectedIdentity"]), ("502", True))

    def test_a_number_that_the_work_lacks_is_another_part(self):
        tmdb = Tmdb(work(501, "The Mission", "2019", pictures=("/a.jpg",)))
        self.assertEqual(self.found(
            tmdb, self.title("Mission Istanbul 3", "2020", picture="/a.jpg"), self.title("Mission Istanbul 3", picture="/a.jpg"),
        ), [None, None])
        # A third part does not come out in the year of the first, so this is how a list counts.
        self.assertEqual(self.found(tmdb, self.title("3 - Mission Istanbul", "2019", picture="/a.jpg")), ["501"])

    def test_two_parts_with_one_picture(self):
        tmdb = Tmdb(work(501, "Camille Vol One", "2021", pictures=("/a.jpg",)))
        for details in self.settled(tmdb, *(self.title(f"Camille Vol {number}", "2021", picture="/a.jpg") for number in (1, 2))):
            self.assertEqual((details["tmdbId"], details["ofShow"]["overview"]), (None, "About Camille Vol One"))

    def test_the_picture_of_a_namesake_from_elsewhere(self):
        def found(folder, name="Fatwa", year="2022", language="ar", **more):
            tmdb = Tmdb(work(501, name, "2018", language, pictures=("/a.jpg",), **{"votes": 3, **more}))
            return self.found(tmdb, self.title(name, year, folder, picture="/a.jpg"))[0]

        self.assertEqual([found("tr"), found("tr", year="2019"), found("ar"), found("tr", votes=300),
                          found("tr", "Krieger Vater König")], [None, "501", "501", "501", "501"])
        # India's films are dubbed into each other's languages.
        self.assertEqual([found("ta", language="ml"), found("ta")], ["501", None])

    def test_a_copy_with_the_same_picture_needs_no_question(self):
        tmdb = Tmdb()
        copy = self.known("Ice Age", number=77, posterUrl=f"{POSTER}/ice.jpg")
        self.assertEqual(self.found(tmdb, copy, self.title("Ice Age (La Era de Hielo)", "2020", picture="/ice.jpg")), [None, "77"])
        self.assertEqual(tmdb.asked, [])

    def test_a_single_name_has_to_say_enough(self):
        tmdb = Tmdb(work(501, "El inocente", "2021", "es", ar="البريء"), work(502, "Masters", "2023", "ko"),
                    work(503, "Al Asliyeen", "2017", "ar", original="الأصليين", votes=3),
                    work(504, "One", "2017", votes=30), work(505, "One", "2017", votes=29))
        self.assertEqual(self.found(
            tmdb, self.title("فيلم البريء", None, "tr"), self.title("Masters", "2023", "ar"),
            self.title("فيلم الأصليين", "2017", "ar"), self.title("One (US)", "2017")), [None, None, "503", None])

    def test_a_known_work_of_the_same_year(self):
        tmdb = Tmdb(work(501, "Overhaul", "2023", "pt"), work(502, "Mouse", "2023", "pt", votes=9),
                    work(503, "Kabus", "2023", "tr", votes=0), work(504, "Heavy", "2023", votes=0))
        # Titles in four languages stand in one folder.
        self.lists = [title._replace(folder="all") for title in self.lists] + self.lists
        everywhere = [self.title(name, "2023", folder, language=language) for name, folder, language in (
            ("Overhaul", "all", None), ("Mouse", "all", None), ("Kabus", "all", "tr"), ("Kabus", "all", None),
            ("Heavy", "all", "en"), ("Overhaul", "tr", "tr"))]
        self.assertEqual(self.found(tmdb, *everywhere), ["501", None, "503", None, None, None])

    def test_year_that_stands_for_none(self):
        tmdb = Tmdb(work(501, "Theeb Desert Story", "2014", "ar", original="ذيب"))
        self.assertEqual(self.found(tmdb, self.title("Theeb Desert Story", "1970", "ar"),
                                    self.title("Theeb Desert Story", "1994", "ar")), ["501", None])

    def test_a_folder_of_one_year(self):
        self.lists += [self.known(f"New {number}", "ar", number=f"9{number}", folder="2026", year="2026") for number in range(8)]
        tmdb = Tmdb(work(501, "Once Upon a Time", "1992", "ar", original="كان يا مكان في الزمان"))
        self.assertEqual(self.found(tmdb, self.title("مسلسل كان يا مكان في الزمان", None, "2026", language="ar"),
                                    self.title("مسلسل كان يا مكان في الزمان", None, "ar")), [None, "501"])

    def test_what_speaks_against_a_name(self):
        def film(**more):
            return Tmdb(work(501, "The Long Forgotten Valley", "2026", **more))

        name = "The Long Forgotten Valley (Kids)"
        self.assertEqual(self.found(film(), self.title(name, "2026")), ["501"])
        self.assertEqual(self.found(film(adult=True), self.title(name, "2026")), [None])
        self.assertEqual(self.found(film(minutes=12, votes=2), self.title(name, "2026")), [None])
        self.assertEqual(self.found(film(), self.title(name, "2026", added="2026-01-03T10:00:00Z")), [None])
        self.assertEqual(self.found(film(), self.title(name, "2026", minutes=31.0), self.title(name, "2026", minutes=99.0)),
                         [None, "501"])

    def test_pieces_of_a_fight_night_take_only_what_describes_it(self):
        tmdb = Tmdb(work(501, "UFC Fight Night 208: Blaydes vs. Aspinall", "2022", votes=1, pictures=("/ufc.jpg",)),
                    work(502, "BKFC: KnuckleMania V", "2025", votes=0, pictures=("/bkfc.jpg",)),
                    work(503, "Kramer vs. Kramer", "1979", votes=2000, pictures=("/kramer.jpg",)),
                    work(504, "City singler", "2010", pictures=("/city.jpg",)))
        found = self.settled(
            tmdb, self.title("UFC Fight Night 208: Aspinall vs. Curtis Blaydes", "2022", picture="/ufc.jpg"),
            self.title("Kramer contra Mister Kramer", "1979", picture="/kramer.jpg"),
            self.title("UFC Fight Night 208: Blaydes vs. Aspinall (Prelims)", "2022"),
            self.title("UFC Fight Night 208: Paul Craig Andre Muniz", "2022", picture="/ufc.jpg"),
            self.title("Eddie Alvarez VS. Jeremy Stephens - BKFC: KnuckleMania V", "2025", picture="/bkfc.jpg"),
            self.title("City singler (Part 1)", "2010", picture="/city.jpg"), self.title("City singler (Part 2)", "2010"))
        self.assertEqual([details and details["tmdbId"] for details in found], ["501", "503"] + 5 * [None])
        self.assertEqual([details and details["ofShow"]["overview"] for details in found[2:]],
                         2 * ["About UFC Fight Night 208: Blaydes vs. Aspinall"] + ["About BKFC: KnuckleMania V", "About City singler", None])

    def test_no_question_that_was_asked_before_or_that_nobody_may_see(self):
        tmdb = Tmdb()
        self.found(tmdb, self.title("Airplane!", "1980", is_searched=True), self.title("Flight (Vuelo)", "2012", is_adult=True))
        self.assertEqual(tmdb.asked, [])

    def test_a_title_waits_for_an_answer(self):
        tmdb = Tmdb(work(501, "Cairo Station", "1958", "ar", original="باب الحديد"))
        tmdb.is_silent = True
        self.assertEqual(self.found(tmdb, self.title("فيلم باب الحديد", "1958", "ar")), [None])

    def test_details_of_a_refused_work_stay_away(self):
        tmdb = Tmdb(work(501, "Cairo Station", "1958", "ar", original="باب الحديد"), work(502, "Station", "1958", pictures=("/x.jpg",)))
        details, = self.settled(tmdb, self.title("فيلم باب الحديد", "1958", "ar", {**MISSING, "rejectedIdentity": True},
                                                 picture="/x.jpg"))
        self.assertEqual((details["tmdbId"], details["rejectedIdentity"]), ("501", True))


class ShowTests(NameTests):
    kind = "series"
    text = "A shy accountant finds a suitcase full of money and has to leave the city with his neighbour before midnight."

    def test_the_description_tells_the_show(self):
        tmdb = Tmdb(work(501, "The Suitcase", "2019", "tr", text=self.text), work(502, "The Suitcase", "2019", "en", votes=9000))
        details, = self.settled(tmdb, self.title("The Suitcase (Bavul)", None, "tr", text=self.text))
        self.assertEqual((details["tmdbId"], details["keepsText"], details["rejectedIdentity"]), ("501", True, False))

    def test_two_names_tell_the_show(self):
        tmdb = Tmdb(work(501, "Golden Boy", "2022", "tr", original="Yalı Çapkını", votes=40), work(502, "Golden Boy", "2013", votes=900),
                    work(503, "Snowdrops", "2025", "tr", original="Kardelenler"),
                    work(504, "Undercover", "2019", "nl", bg="Под прикритие"), work(505, "Undercover", "2016", bg="Под прикритие"))
        self.assertEqual(self.found(
            tmdb, self.title("Golden Boy (Yalı Çapkını)", None, "en"), self.title("Kardelenler, Snowdrops", None, "en"),
            self.title("Golden Boy (Yalı Çapkını)", "2012", "en"), self.title("Под прикритие (Undercover)", None, "bg")),
            ["501", "503", None, None])

    def test_of_several_works_the_one_that_the_folder_is_about(self):
        tmdb = Tmdb(work(501, "The Family Man", "2019", "tr", votes=60), work(502, "The Family Man", "2006", votes=70))
        self.assertEqual(self.found(tmdb, self.title("The Family Man (Kids)", None, "tr"),
                                    self.title("The Family Man (Kids)", None, "de")), ["501", None])

    def test_the_last_number_counts_the_seasons(self):
        tmdb = Tmdb(work(501, "Great Big House", "2006", "tr", votes=60), work(502, "Jodi No", "2006", "tr"))
        season, first, other = self.settled(tmdb, *(self.title(name, None, "tr") for name in (
            "Great Big House 18", "Great Big House", "Jodi No 1")))
        self.assertEqual((season.get("tmdbId"), season["ofShow"]["overview"]), (None, "About Great Big House"))
        self.assertEqual((first["tmdbId"], other), ("501", None))

    def test_the_country_of_a_namesake(self):
        tmdb = Tmdb(work(501, "The Traitors Academy", "2022", countries=("GB",)))
        self.assertEqual(self.found(tmdb, self.title("The Traitors Academy (US)"), self.title("The Traitors Academy (UK)")),
                         [None, "501"])

    def test_the_episodes_agree(self):
        tmdb = Tmdb(work(501, "Masters", "2023", "ko", seasons={1: 16}, votes=5))
        self.assertEqual(self.found(tmdb, *(self.title("Masters", "2023", "ar", episodes=Episodes(seasons, None))
                                            for seasons in ({1: 16}, {1: 40}, {1: 2}))), ["501", None, None])
        tmdb = Tmdb(work(502, "The Long Forgotten Valley", "2023", seasons={1: 6}))
        self.assertEqual(self.found(tmdb, *(self.title("The Long Forgotten Valley (Kids)", "2023", episodes=Episodes(seasons, None))
                                            for seasons in ({1: 6}, {1: 60}))), ["502", None])

    def test_a_season_takes_only_what_the_show_tells(self):
        tmdb = Tmdb(work(501, "Love and Fate", "2020", "ar", original="حب وقدر", pictures=("/love.jpg",)))
        season, other = self.settled(tmdb, self.title("مسلسل حب وقدر الموسم الثاني", None, "ar", picture="/love.jpg"),
                                     self.title("Another Name", "2020", "ar", picture="/love.jpg"))
        self.assertIsNone(season.get("tmdbId"))
        self.assertEqual(season["ofShow"]["overview"], "About Love and Fate")
        self.assertIsNone(other)


class ClientTests(unittest.TestCase):
    def client(self, folder, answers):
        client = TmdbClient(Path(folder), token="x")
        self.asked = []

        def request(route, params=None):
            self.asked.append((route, params))
            return answers.pop(0) if answers else ("unavailable", None)

        client._request = request
        return client

    def test_works_named(self):
        row = {"id": 5, "title": "باب الحديد", "original_title": "باب الحديد", "release_date": "1958-01-20", "vote_count": 80,
               "original_language": "ar", "overview": "x" * 900, "poster_path": "/a.jpg"}
        with tempfile.TemporaryDirectory() as folder:
            client = self.client(folder, [("ok", {"results": [row, {"id": 6}]})])
            works = [["5", "باب الحديد", "باب الحديد", "1958-01-20", 80, "ar", [], "", "/a.jpg"]]
            for _twice in range(2):  # The second answer comes from the cache.
                self.assertEqual(client.works_named("movie", "باب الحديد", "1958", "ar"), works)
            self.assertEqual(self.asked, [("/search/movie", {
                "query": "باب الحديد", "language": "ar", "primary_release_year": "1958", "include_adult": "false"})])
            self.assertIsNone(client.works_named("series", "باب الحديد", None, "ar"))

    def test_has_poster(self):
        with tempfile.TemporaryDirectory() as folder:
            client = self.client(folder, [("ok", {"id": 5, "posters": [{"file_path": "/a.jpg"}]}), ("not_found", None)])
            for _twice in range(2):
                self.assertIs(client.has_poster("series", "5", "/a.jpg"), True)
            self.assertIs(client.has_poster("series", "6", "/a.jpg"), False)
            self.assertIsNone(client.has_poster("series", "7", "/a.jpg"))
            self.assertEqual([route for route, _params in self.asked], ["/tv/5/images", "/tv/6/images", "/tv/7/images"])


class BuilderTests(unittest.TestCase):
    def test_the_builder_asks_for_the_names(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__(
                    work(501, "The Legend of Sleepy Hollow Manor", "1980", votes=20, pictures=("/legend.jpg",)),
                    work(502, "Sleepy Hollow Manor", "1999", votes=6000, pictures=("/sleepy.jpg",)),
                    work(503, "The Suitcase", "2019", "ar", original="الشنطة", votes=40, text="A suitcase, in English."))
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, _item, _kind):
                return dict(MISSING)

            def close(self):
                pass

        def built(kind, source, **options):
            groups = [{"serverId": "server_1", "kind": kind, "prepared": app._prepare_catalog("server_1", kind, source, None)}]
            ready = app._prefetch_metadata(groups, Client(), 1, None, None, client_factory=Client,
                                           session_factory=lambda *_args: Client(), **options)
            items = app.make_items("server_1", kind, source, {"items": {}}, ready, "2026-12-26T00:00:00Z")
            return {item["title"]: (item["tmdbId"], item["overview"], (item["artwork"]["posterUrl"] or "")[-11:]) for item in items}

        movies = {
            "get_vod_streams": [dict(stream_id=n, name=name, category_id="1", stream_icon=picture) for n, (name, picture) in enumerate((
                ("LAT - Sleepy Hollow Manor (1999)", f"{POSTER}/legend.jpg"), ("LAT - Sleepy Hollow Manor 4K (1999)", ""),
                ("LAT - Nobody Knows It (1999)", "")), 1)],
            "get_vod_categories": [{"category_id": "1", "category_name": "ENGLISH MOVIES"}]}
        self.assertEqual(built("movie", movies, title_name_requests=50), {
            "LAT - Sleepy Hollow Manor (1999)": ("502", "About Sleepy Hollow Manor", "/sleepy.jpg"),
            "LAT - Sleepy Hollow Manor 4K (1999)": ("502", "About Sleepy Hollow Manor", "/sleepy.jpg"),
            "LAT - Nobody Knows It (1999)": (None, None, "")})
        self.assertEqual({item[0] for item in built("movie", movies).values()}, {None})
        shows = {"get_series": [dict(series_id="1", name="AR - The Suitcase (الشنطة)", category_id="1", plot="Its own words.")],
                 "get_series_categories": [{"category_id": "1", "category_name": "SERIES"}], "series_details": {}}
        self.assertEqual(built("series", shows, title_name_requests=50), {
            "AR - The Suitcase (الشنطة)": ("503", "Its own words.", "")})


if __name__ == "__main__":
    unittest.main()
