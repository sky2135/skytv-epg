"""Indian films behind another spelling of their name, or behind a foreign film of the same name."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "scripts")]
import build_skytvplayer_catalog as app  # noqa: E402
import vod_indian_films as indian  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession, movie_details  # noqa: E402
from vod_indian_films import Film, IndianFolders, Title  # noqa: E402

UNKNOWN = {"tmdbId": None, "matchStatus": "no_match", "originalLanguage": None, "voteCount": None, "releaseDate": None}

FILMS = [Film(*film) for film in (
    ("1654581", "Nayyi Navelli", "नय्यी नवेल्ली", "2026-10-16", 11, "hi"),
    ("352173", "Drishyam", "दृश्यम्", "2015-07-30", 547, "hi"),
    ("404604", "Mom", "माँ", "2017-07-07", 229, "hi"),
    ("887109", "HIT: The First Case", "हिट: द फर्स्ट केस", "2022-07-15", 43, "hi"),
    ("1514325", "Muthal Pakkam", "முதல் பக்கம்", "2025-08-01", 0, "ta"),
    ("800383", "Beast", "பீஸ்ட்", "2022-04-12", 98, "ta"),
    ("949229", "Leo", "லியோ", "2023-09-18", 161, "ta"),
    ("866198", "Michael", "மைக்கேல்", "2023-02-03", 8, "ta"),
    ("1646171", "Kaithi", "கைதி", "1951-12-23", 1, "ta"),
    ("587030", "Kaithi", "கைதி", "2019-10-24", 185, "ta"),
    ("855400", "Jai Bhim", "ஜெய் பீம்", "2021-11-02", 276, "ta"),
    ("1218889", "Jorugaa Husharugaa", "Jorugaa Husharugaa", "2023-12-15", 3, "te"),
    ("609457", "Luca", "ലൂക്ക", "2019-06-28", 15, "ml"),
    ("564147", "K.G.F: Chapter 1", "ಕೆಜಿಎಫ್ ಅಧ್ಯಾಯ ೧", "2018-12-20", 326, "kn"),
)]

# Films that a folder of dubs holds under another name, and two of which others have a part of the name.
DUBBED = [Film(str(number), title, title, released, 20, language) for number, (title, released, language) in enumerate((
    ("Vada Chennai", "2018-10-17", "ta"), ("Shamantakamani", "2017-07-14", "te"), ("Raatchasi", "2019-07-05", "ta"),
    ("Prati Roju Pandaage", "2019-12-20", "te"), ("Race Gurram", "2014-04-11", "te"), ("Kanithan", "2016-02-26", "ta"),
    ("Aandavan Kattalai", "2016-09-23", "ta"), ("Okka Kshanam", "2017-12-28", "te"), ("Magamuni", "2019-09-06", "ta"),
    ("Adanga Maru", "2018-12-21", "ta"), ("Khiladi", "2020-02-11", "te"), ("Sabse Bada Khiladi", "1995-06-09", "hi"),
    ("Khiladi 420 Ka Khiladi", "2000-12-29", "hi"), ("Villain", "2017-09-22", "ml"), ("Villain", "2002-11-04", "ta"),
    ("Jackson", "2014-01-15", "kn")), 1000)]
DUBS = (("Chennai Central (Vada Chennai)", "2020"), ("Aakhari Baazi (Shamantakamani)", "2019"),
        ("Madam Geeta Rani Raatchasi", "2020"), ("Har Din Diwali Prati Roju Pandage", "2020"),
        ("Main Hoon Lucky The Racer Race Gurram", None), ("Shoorveer 2 (Okka Kshanam)", "2019"),
        ("Pappu Passport Aandavan Kattalai", "2020"), ("Mahamuni Magamuni", "2021"),
        ("Vardi Ka Dum (Adanga Maru)", "2019"), ("Chennai Central Vada Chennai", "2020"))


def details(identifier, language, votes=100, released="2020-01-01", status="matched_id"):
    return {"tmdbId": str(identifier), "matchStatus": status, "originalLanguage": language,
            "voteCount": votes, "releaseDate": released}


def folder(name, *languages, first=2010, last=2026):
    """Twenty identified films of these languages, from the first to the last year."""
    return [Title(f"server_1:movie:{name}{n}", name, f"Known {name} {n}", None, details(
        f"9{n}{len(name)}", languages[n % len(languages)],
        released=f"{first if n < 5 else last if n > 14 else (first + last) // 2}-06-01")) for n in range(20)]


class NameTests(unittest.TestCase):
    def test_every_indian_script_reads_in_latin_letters(self):
        for name, wanted in {"ஜெய் பீம்": "jey pim", "ലൂക്ക": "lukka", "कमांडो": "kamando", "ప్రేమమ్": "premam",
                             "ಕಾಂತಾರ": "kantara", "ଓଡ଼ିଆ": "odia", "Fauji 2": "Fauji 2"}.items():
            self.assertEqual(indian.latin(name), wanted)

    def test_spellings_of_one_name_sound_the_same_and_other_names_do_not(self):
        for one, other in (("Nai Naveli", "Nayyi Navelli"), ("Joruga Husharuga", "Jorugaa Husharugaa"),
                           ("Kanyakumari", "Kanya Kumari"), ("K.G.F", "KGF"), ("Zabardast", "Jabardasth")):
            self.assertEqual(indian.sound(one), indian.sound(other))
        self.assertNotEqual(indian.sound("Mudhal Pakkam"), indian.sound("Muthal Pakkam"))
        self.assertEqual(*(indian.consonants(indian.sound(name)) for name in ("Mudhal Pakkam", "Muthal Pakkam")))
        for one, other in (("Kill", "Kali"), ("Mannat", "Minnal"), ("HIT: The First Case", "HIT: The Second Case")):
            self.assertNotEqual(indian.sound(one), indian.sound(other))


class FolderTests(unittest.TestCase):
    def setUp(self):
        self.lists = [*folder("hindi", "hi"), *folder("south", "ta", "te", "ml", "kn"), *folder("english", "en", "fr")]

    def chosen(self, *titles):
        return {choice.title.content_id: (choice.film.tmdb_id, choice.unless_indian)
                for choice in IndianFolders([*self.lists, *titles]).choose(FILMS)}

    def found(self, name, year, folder="south", tmdb_id=None, added=None, known=UNKNOWN):
        """The film that a title gets, if any."""
        return self.chosen(Title("title", folder, name, year, known, tmdb_id, added)).get("title", (None,))[0]

    def test_a_film_is_found_behind_another_spelling(self):
        self.assertEqual(self.found("Nai Naveli", "2026", "hindi"), "1654581")
        self.assertEqual(self.found("Mudhal Pakkam", "2025"), "1514325")
        self.assertEqual(self.found("Joruga Husharuga", None), "1218889")
        self.assertEqual(self.found("ஜெய் பீம்", "2021"), "855400")
        self.assertEqual(self.found("Joruga Husharuga Telugu Full Movie", "2023"), "1218889")
        # Neither in a folder of other languages, nor for another year, nor with a short name of no year.
        self.assertIsNone(self.found("Nai Naveli", "2026", "south"))
        self.assertIsNone(self.found("Nai Naveli", "2026", "english"))
        self.assertIsNone(self.found("Mudhal Pakkam", "2023"))
        self.assertIsNone(self.found("Leo", None))

    def test_a_year_apart_needs_a_longer_name(self):
        self.assertEqual(self.found("Joruga Husharuga", "2024"), "1218889")
        self.assertEqual(self.found("Drishyam", "2016", "hindi"), "352173")
        self.assertIsNone(self.found("Drisyam", "2016", "hindi"))

    def test_the_part_of_a_series_is_not_its_first_film(self):
        self.assertIsNone(self.found("HIT: The 2nd Case", "2022", "hindi"))
        self.assertIsNone(self.found("KGF", "2018"))

    def test_a_long_name_can_differ_by_a_letter(self):
        films = [Film("1244953", "Sankranthiki Vasthunam", "సంక్రాంతికి వస్తున్నాం", "2025-01-14", 22, "te"),
                 Film("1", "Kaathirundhavan 2", "Kaathirundhavan 2", "2025-03-01", 5, "ta"),
                 Film("2", "Machante Maalakha", "Machante Maalakha", "2025-02-27", 0, "ml"),
                 Film("3", "Machanthe Malakhar", "Machanthe Malakhar", "2025-05-27", 0, "ml")]
        for name, year, wanted in (
                ("Sankrathiki Vasthunam", "2025", ["1244953"]), ("Sankrathiki Vasthunam", "2024", ["1244953"]),
                ("Sankrathiki Vasthunam", "2023", []), ("Sankrathiki Vasthunam", None, []),
                ("Kathirundhavam 2", "2025", ["1"]), ("Kathirundhavam 3", "2025", []),
                ("Machanthe Malakhat", "2025", [])):
            titles = [*self.lists, Title("title", "south", name, year, UNKNOWN)]
            found = [choice.film.tmdb_id for choice in IndianFolders(titles).choose(films)]
            self.assertEqual(found, wanted, (name, year))

    def dubbed(self, *names, dubs=DUBS):
        """The names of the films that titles of a folder of dubs get, those of the folder itself first."""
        titles = [Title(f"title{number}", "south", *title, UNKNOWN) for number, title in enumerate((*dubs, *names))]
        choices = IndianFolders([*self.lists, *titles]).choose(DUBBED)
        found = {choice.title.content_id: choice.film.title for choice in choices}
        return [found.get(title.content_id) for title in titles]

    def test_a_film_is_found_behind_the_name_of_its_dub(self):
        self.assertEqual(self.dubbed(
            ("Kanithan", "2020"), ("Army Khiladi", "2020"), ("Kaun Hai Villain (Villain)", "2018"),
            ("Amy Jackson", "2022"), ("Vada Chennai (Hindi)", "2017")), [
            "Vada Chennai", "Shamantakamani", "Raatchasi", "Prati Roju Pandaage", "Race Gurram", "Okka Kshanam",
            "Aandavan Kattalai", "Magamuni", "Adanga Maru", "Vada Chennai",
            # The year is that of the dub. What ends other names as well, what two films are called, an old film behind
            # a single word and one that came out later are not found.
            "Kanithan", None, None, None, None])

    def test_a_folder_of_dubs_is_known_by_many_such_titles(self):
        self.assertEqual(self.dubbed(("Kanithan", "2020"), dubs=DUBS[:9]), [None] * 10)
        others = [(f"Another Film {number}", "2020") for number in range(95)]
        self.assertEqual(set(self.dubbed(*others)), {None})
        # Those that have their details from the last build count, and the others keep finding theirs.
        known = Title("known", "south", *DUBS[9], details("1000", "ta", released="2018-10-17"))
        self.lists.append(known)
        self.assertEqual(self.dubbed(("Kanithan", "2020"), dubs=DUBS[:9])[-1], "Kanithan")

    def test_two_films_that_fit_give_nothing_unless_one_is_the_known_one(self):
        self.assertEqual(self.found("Kaithi", "2019"), "587030")
        for votes, wanted in ((15, None), (400, "2")):
            films = [Film("1", "Kathal", "Kathal", "2020-05-01", 14, "ta"), Film("2", "Kaathal", "Kaathal", "2020-09-01", votes, "ta")]
            titles = [*self.lists, Title("title", "south", "Kathall", "2020", UNKNOWN)]
            self.assertEqual([choice.film.tmdb_id for choice in IndianFolders(titles).choose(films)], [wanted] if wanted else [])

    def test_spaces_do_not_tell_two_films_apart(self):
        films = [Film("505929", "90 ML", "90 ML", "2019-03-01", 11, "ta"), Film("653895", "90ML", "90ML", "2019-12-06", 2, "te")]
        self.lists += folder("tamil", "ta")
        title = Title("title", "tamil", "90ML", "2019", UNKNOWN)
        self.assertEqual([choice.film.tmdb_id for choice in IndianFolders([*self.lists, title]).choose(films)], ["505929"])
        self.assertEqual(IndianFolders([*self.lists, title._replace(folder="south")]).choose(films), [])

    def test_a_known_film_in_another_language_is_as_likely_without_its_year(self):
        films = [Film("1595823", "Game Over", "Game Over", "2024-01-25", 0, "hi"),
                 Film("604605", "Game Over", "கேம் ஓவர்", "2019-06-14", 88, "ta")]
        for year, wanted in ((None, []), ("2023", ["1595823"]), ("2024", ["1595823"])):
            title = Title("title", "hindi", "Game Over", year, UNKNOWN)
            self.assertEqual([choice.film.tmdb_id for choice in IndianFolders([*self.lists, title]).choose(films)], wanted)

    def test_titles_with_one_code_are_a_folder_of_their_own(self):
        beast = details(760741, "en", 1851, "2022-08-11")
        mixed = [title._replace(folder="VOD - INDIA", code=code, content_id=f"server_3:movie:{code}{n}")
                 for code, languages in (("tm", ("ta", "te")), ("eng", ("en", "zh"))) for n, title in enumerate(folder(code, *languages))]
        self.lists += mixed
        for code, wanted in (("tm", {"title": ("800383", None)}), ("eng", {}), ("ft", {})):
            self.assertEqual(self.chosen(Title("title", "VOD - INDIA", "Beast", "2022", beast, code=code)), wanted)
        # A few titles with a code are no folder: "KALI - 2016" stands with the rest.
        self.assertEqual(self.found("Kaithi", "2019"), "587030")
        self.assertEqual(self.chosen(Title("title", "south", "Kaithi", "2019", UNKNOWN, code="ft")), {"title": ("587030", None)})

    def test_the_providers_own_id_settles_a_name_that_agrees(self):
        for name, year in (("Mudhal Pakkam", "2023"), ("Muthal Pakkam Tamil", None)):
            self.assertEqual(self.found(name, year, "english", tmdb_id="1514325"), "1514325")
        self.assertIsNone(self.found("Pakkam", "2025", "english", tmdb_id="1514325"))
        self.assertIsNone(self.found("Mudhal Pakkam", "2019", "english", tmdb_id="1514325"))

    def test_nothing_was_on_a_server_long_before_its_release(self):
        self.assertIsNone(self.found("Nai Naveli", "2026", "hindi", added="2026-08-01T10:00:00Z"))
        self.assertEqual(self.found("Nai Naveli", "2026", "hindi", added="2026-10-01T10:00:00Z"), "1654581")

    def test_without_a_year_a_film_must_be_of_the_years_of_every_folder_that_holds_it(self):
        self.assertEqual(self.found("Muthal Pakkam", None), "1514325")
        self.lists += folder("classics", "ta", first=1950, last=1990)
        self.assertIsNone(self.found("Muthal Pakkam", None, "classics"))
        copies = [Title(f"server_1:movie:{name}", name, "Muthal Pakkam", None, UNKNOWN) for name in ("south", "classics")]
        self.assertEqual(self.chosen(*copies), {})

    def test_an_indian_film_replaces_the_foreign_one_of_its_name_and_year(self):
        beast = details(560016, "en", 2100, "2022-08-11")
        self.assertEqual(self.found("Beast", "2022", known=beast), "800383")
        self.assertIsNone(self.found("Beast", "2022", "english", known=beast))
        # What is at home in the folder stays, whatever else has its name.
        self.assertIsNone(self.found("Beast", "2022", known=details(1, "te", 5, "2022-01-01")))

    def test_a_known_foreign_film_of_another_year_stays_where_dubs_are_common(self):
        michael = details(936075, "en", 1200, "2026-04-22")
        dubs = [Title(f"server_1:movie:dub{n}", "south", f"Foreign Film {n}", "2020", details(f"8{n}", "en", 900))
                for n in range(6)]
        title = Title("title", "south", "Michael", "2026", michael, "936075")
        self.assertEqual(self.chosen(*dubs, title), {})

    def test_a_folder_whose_foreign_films_all_have_indian_namesakes_holds_these(self):
        # The provider looked its films up by name, so the year in "Luca (2021)" is from the wrong film as well.
        titles = [Title("luca", "south", "Luca", "2021", details(508943, "en", 8700, "2021-06-17"), "508943"),
                  Title("leo", "south", "Leo", "2024", details(1, "en", 900, "2024-03-01"), "1")]
        self.assertEqual(self.chosen(*titles), {"luca": ("609457", "508943"), "leo": ("949229", "1")})
        # Without the provider's ID the year is the provider's own, and counts.
        found = [title._replace(details=dict(title.details, matchStatus="matched_search")) for title in titles]
        self.assertEqual(self.chosen(*found), {"leo": ("949229", "1")})


class Library:
    """TMDB's lists and films, as the client gives them."""

    def __init__(self, countries, missing=(), more=None):
        self.countries, self.missing, self.more, self.asked = countries, missing, more or {}, []

    def this_year(self):
        return 2026

    def films_in(self, language, year):
        return None if (language, year) in self.missing else [
            list(film[:5]) for film in FILMS if film.language == language and film.year == year]

    def film(self, identifier):
        self.asked.append(identifier)
        if identifier not in self.countries:
            return None
        return {"details": {"tmdbId": identifier, "matchStatus": "matched_search", "rejectedIdentity": False,
                            **self.more.get(identifier, {})}, "countries": self.countries[identifier]}


class SettleTests(unittest.TestCase):
    def setUp(self):
        self.titles = [
            *folder("hindi", "hi"), *folder("south", "ta", "te", "ml", "kn"),
            Title("spelled", "hindi", "Nai Naveli", "2026", UNKNOWN),
            Title("luca", "south", "Luca", "2021", details(508943, "en", 8700, "2021-06-17"), "508943"),
            Title("luca again", "south", "Luca", "2021", details(508943, "en", 8700, "2021-06-17"), "508943")]

    def test_the_details_of_the_film_take_the_place_of_the_strangers(self):
        library = Library({"1654581": ["IN"], "609457": ["IN"], "508943": ["US"]})
        settled = indian.settle(self.titles, library)
        self.assertEqual({key: value["tmdbId"] for key, value in settled.items()},
                         {"spelled": "1654581", "luca": "609457", "luca again": "609457"})
        # The provider's own picture and text belong to the stranger too.
        self.assertEqual({key: value["rejectedIdentity"] for key, value in settled.items()},
                         {"spelled": False, "luca": True, "luca again": True})
        self.assertEqual(len(library.asked), 3)

    def test_an_indian_film_in_english_stays(self):
        settled = indian.settle(self.titles, Library({"1654581": ["IN"], "609457": ["IN"], "508943": ["GB", "IN"]}))
        self.assertEqual(set(settled), {"spelled"})

    def test_a_short_film_that_hardly_anybody_knows_is_not_the_one_on_a_server(self):
        for minutes, votes, taken in ((9, 0, False), (39, 9, False), (39, 10, True), (40, 0, True), (None, None, True)):
            library = Library({"1654581": ["IN"]}, more={"1654581": {"runtimeMinutes": minutes, "voteCount": votes}})
            self.assertEqual("spelled" in indian.settle(self.titles, library), taken, (minutes, votes))

    def test_what_tmdb_did_not_answer_changes_nothing(self):
        self.assertEqual(set(indian.settle(self.titles, Library({"1654581": ["IN"], "609457": ["IN"]}))), {"spelled"})
        self.assertEqual(set(indian.settle(self.titles, Library({"609457": ["IN"], "508943": ["US"]}))), {"luca", "luca again"})
        # Two films of one name can stand in different lists, so an unfinished set of lists decides nothing.
        library = Library({"1654581": ["IN"]}, missing={("hi", 1950)})
        self.assertEqual(indian.settle(self.titles, library), {})
        self.assertEqual(library.asked, [])


class ClientTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.now = 1_798_000_000  # 23 December 2026

        def client(*responses, **options):
            session = FakeSession(*responses)
            made = tmdb.TmdbClient(Path(directory.name), token="x" * 40, session=session, now=lambda: self.now, **options)
            self.addCleanup(made.close)
            return made, session
        self.client = client

    @staticmethod
    def page(*rows, pages=1):
        return FakeResponse({"total_pages": pages, "results": [dict(zip(
            ("id", "title", "original_title", "release_date", "vote_count"), row)) for row in rows]})

    def test_a_list_has_every_page_and_only_whole_rows(self):
        client, session = self.client(
            self.page((800383, "Beast", "பீஸ்ட்", "2022-04-12", 98), (1, "Undated", "Undated", "", 0), pages=2),
            self.page((743563, "Vikram", "விக்ரம்", "2022-06-02", 209)))
        wanted = [["800383", "Beast", "பீஸ்ட்", "2022-04-12", 98], ["743563", "Vikram", "விக்ரம்", "2022-06-02", 209]]
        self.assertEqual(client.films_in("ta", 2022), wanted)
        self.assertEqual([call[1]["params"]["page"] for call in session.calls], [1, 2])
        self.assertEqual(session.calls[0][1]["params"]["with_original_language"], "ta")
        self.assertEqual(self.client()[0].films_in("ta", 2022), wanted)  # Without another request.

    def test_an_older_list_is_better_than_none_and_half_a_list_is_none(self):
        self.client(self.page((800383, "Beast", "பீஸ்ட்", "2022-04-12", 98)))[0].films_in("ta", 2022)
        self.now += 90 * 86400
        self.assertEqual(len(self.client(FakeResponse({}, status=404))[0].films_in("ta", 2022)), 1)
        half = self.page((743563, "Vikram", "விக்ரம்", "2022-06-02", 209), pages=2)
        self.assertEqual(self.client(half, FakeResponse({}, status=404))[0].films_in("ta", 2022)[0][0], "800383")
        self.assertIsNone(self.client(max_requests=0)[0].films_in("ta", 2021))

    def test_a_film_has_its_details_and_where_it_was_made(self):
        answer = dict(movie_details(), origin_country=["IN"], production_countries=[{"iso_3166_1": "GB", "name": "United Kingdom"}])
        film = self.client(FakeResponse(answer))[0].film("101")
        self.assertEqual((film["details"]["tmdbId"], film["details"]["matchStatus"]), ("101", "matched_search"))
        self.assertEqual(film["countries"], ["IN", "GB"])
        self.assertEqual(self.client()[0].film("101"), film)  # Without another request.
        self.assertIsNone(self.client(max_requests=0)[0].film("102"))


class BuilderTests(unittest.TestCase):
    def test_the_builder_asks_with_its_own_allowance_and_keeps_corrections(self):
        class Client(Library):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_kwargs):
                super().__init__({"1654581": ["IN"]})
                self.stats, self.allowance = {"requests": 0}, []

            def reset_elapsed_budget(self, _seconds):
                self.allowance.append(self.max_requests - self.stats["requests"])

            def film(self, identifier):
                self.stats["requests"] += 1
                return super().film(identifier)

            def enrich(self, item, _kind):
                number = item["title"].removeprefix("Known ")
                return details(number, "hi") if number.isdigit() else dict(UNKNOWN)

            def close(self):
                pass

        names = [f"Known {n}" for n in range(10, 30)] + ["Nai Naveli (2026)", "Nai Naveli (2026) 4K"]
        normalized = [{"id": str(n), "contentId": f"server_1:movie:{n}", "title": name, "tmdbId": None, "releaseDate": None,
                       "category": {"id": "1", "name": "Films"}, "artwork": {"posterUrl": None}} for n, name in enumerate(names)]

        def prefetch(**options):
            client = Client()
            rows = {row["id"]: {"added": "1798000000"} for row in normalized}
            groups = [{"serverId": "server_1", "kind": "movie", "prepared": {
                "normalized": normalized, "raw_rows": rows, "details": {}, "corrections": {"21": {"metadata": {}}}}}]
            ready = app._prefetch_metadata(groups, client, 1, None, None, client_factory=Client,
                                           session_factory=lambda *_args: Client(), **options)
            return client, [ready.enrich(item, "movie")["tmdbId"] for item in normalized[20:]]

        client, found = prefetch(indian_film_requests=50)
        self.assertEqual(found, ["1654581", None])
        self.assertEqual((client.allowance, client.max_requests), ([50], 1))  # What it used is not taken from the rest.
        self.assertEqual(prefetch()[1], [None, None])


if __name__ == "__main__":
    unittest.main()
