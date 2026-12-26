"""Titles whose server names the work itself, by the ID that it has at TMDB."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "scripts")]
import build_skytvplayer_catalog as app  # noqa: E402
import vod_own_ids as own  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession  # noqa: E402
from vod_file_lengths import File  # noqa: E402
from vod_first_days import Wanted  # noqa: E402
from vod_show_episodes import Episodes, Title  # noqa: E402

# ID: names by language, the original first, then first day, votes, language, country and minutes. All stand in TMDB like this.
FILMS = {
    "59481": ({"en": "A House in the Hills", "es": "La casa de la colina"}, "1993-01-20", 23, "en", "US", 87),
    "1393237": ({"bg": "Заведи ме вкъщи", "en": "Bring Me Home"}, "2024-11-22", 1, "bg", "BG", 83),
    "436270": ({"en": "Black Adam", "bg": "Черния Адам"}, "2022-10-19", 7498, "en", "US", 125),
    "734780": ({"hi": "सरदार का पोता", "en": "Sardar Ka Grandson"}, "2021-05-18", 29, "hi", "IN", 140),
    "790646": ({"en": "The Toll"}, "2021-08-05", 53, "en", "US", 83),
    "638045": ({"en": "The Toll"}, "2020-07-13", 143, "en", "CA", 80),
    "1282138": ({"pl": "Napad", "en": "Justice"}, "2024-10-15", 149, "pl", "PL", 114),
    "1358805": ({"fa": "داد", "en": "Justice"}, "2024-10-11", 0, "fa", "IR", 90),
    "1246595": ({"ar": "الست", "en": "El Sett"}, "2025-12-10", 11, "ar", "EG", 161),
    "800139": ({"ar": "الست", "en": "The Lady"}, "2020-11-19", 2, "ar", "EG", 20),
    "368993": ({"en": "Mascots", "pl": "Maskotki"}, "2016-09-10", 211, "en", "US", 94),
    "328111": ({"en": "The Secret Life of Pets", "es": "Mascotas"}, "2016-06-18", 8817, "en", "US", 86),
    "181987": ({"en": "Kiss [1977] New York"}, "1977-02-17", 0, "en", "US", 80),
    "12637": ({"en": "New York, New York"}, "1977-06-21", 537, "en", "US", 163),
    "838480": ({"en": "With/In Volume 1", "es": "Contigo Volumen 1"}, "2021-06-13", 4, "en", "US", 73),
    "295830": ({"ja": "進撃の巨人", "en": "Attack on Titan", "fr": "Attack on Titan: Part 1", "ko": "Attack on Titan Part1",
                "zh": "Attack on Titan II"}, "2015-08-01", 924, "ja", "JP", 98),
    "676733": ({"en": "D-Day in 14 Stories", "de": "D-Day in 14 Geschichten", "fr": "75 ans après, le jour le plus long"},
               "2019-06-01", 2, "en", "CA", None),
    "1386010": ({"en": "Jaime Munguia vs. Bruno Surace"}, "2024-12-14", 0, "en", "US", None),
    "194513": ({"en": "Baby Police"}, "2003-06-10", 1, "en", "NG", 56),
    "1398654": ({"en": "UFC 311: Makhachev vs. Moicano"}, "2025-01-18", 3, "en", "US", None),
    "999974": ({"en": "UFC Fight Night 208: Blaydes vs. Aspinall"}, "2022-07-23", 0, "en", "US", None),
}
# The same for shows, with the last day, the network and the episodes of each season instead of the minutes.
SHOWS = {
    "112945": ({"en": "The Hardy Boys", "es": "Los hermanos Hardy"}, "2021-03-05", 59, "en", "CA", "2023-09-18", "YTV", {1: 13, 2: 10, 3: 8}),
    "49361": ({"en": "The Inheritance"}, "2023-09-04", 13, "en", "GB", "2023-09-25", "5", {1: 4}),
    "105052": ({"tr": "Bay Yanlış", "en": "Mr. Wrong", "ar": "الرجل الخطأ"}, "2020-06-26", 44, "tr", "TR", "2020-10-02", "FOX", {1: 14}),
    "66262": ({"en": "Stand Up"}, "2013-09-22", 4, "ru", "RU", "2025-07-12", "TNT", dict.fromkeys(range(1, 14), 23)),
    "14544": ({"en": "Koffee with Karan"}, "2004-11-19", 26, "en", "IN", "2026-11-18", "STAR World India",
              dict.fromkeys(range(1, 10), 20)),
    "71446": ({"es": "La casa de papel", "en": "Money Heist"}, "2017-05-02", 19885, "es", "ES", "2021-12-03", "Netflix",
              {1: 15, 2: 16, 3: 10}),
}
UNKNOWN = tmdb._empty(None, "no_match")


def details(kind, identifier):
    names, day, votes, language, _country, *more = (FILMS if kind == "movie" else SHOWS)[identifier]
    known = dict(tmdb._empty(identifier, "matched_id"), originalTitle=next(iter(names.values())), releaseDate=day, voteCount=votes,
                 originalLanguage=language, overview=f"{names['en']}, in English.", genres=["Drama"], cast=[language])
    return dict(known, runtimeMinutes=more[0]) if kind == "movie" else dict(
        known, lastAirDate=more[0], originalPlatforms=[{"name": more[1]}])


class Tmdb:
    """TMDB as the client gives it; ``silent`` are the IDs and names for which it has no request left."""

    def __init__(self, *silent):
        self.silent, self.asked = silent, []

    def _answer(self, what, answer):
        self.asked.append(what)
        return None if what in self.silent else answer

    def work(self, kind, identifier):
        known = (FILMS if kind == "movie" else SHOWS).get(identifier)
        return self._answer(identifier, known and {
            "details": details(kind, identifier), "names": list(known[0].values()), "countries": [known[4]],
            "seasons": known[7] if kind == "series" else {}} or {})

    def _called(self, works, name, language):
        return self._answer(name, [
            [identifier, names.get(language) or names["en"], next(iter(names.values())), day, votes]
            for identifier, (names, day, votes, *_more) in works.items()
            if any(name.casefold() in other.casefold() for other in names.values())])

    def films_called(self, name, _year, language=None):
        return self._called(FILMS, name, language)

    def shows_called(self, name, _year, language=None):
        return self._called(SHOWS, name, language)


def wanted(title, given, seasons=(), *, kind="movie", known=None, folder="7", language=None, refused=False):
    """A title with the ID that its server sends with it. ``known`` is the ID that it has already."""
    name, year = tmdb._title_and_year({"title": title}, cleanup=True, kind=kind, movie_query=kind == "movie")
    shown = details(kind, known) if known else dict(UNKNOWN, rejectedIdentity=refused)
    return Wanted(Title(f"server_1:{kind}:{folder}:{title}", f"server_1:{folder}", title, name, year, shown, given,
                        Episodes(dict(seasons), None)), None, None, language)


def folder_of(language, count=12, *, kind="movie", network="", folder="7"):
    """So many identified titles of a folder, all in one language."""
    known = dict(tmdb._empty("1", "matched_id"), originalLanguage=language, originalPlatforms=[{"name": network}] if network else [])
    return [Wanted(Title(f"server_1:{kind}:{folder}:{language}{number}", f"server_1:{folder}", f"Title {number}", f"Title {number}", None,
                         dict(known, tmdbId=str(number)), None, Episodes({}, None)), None, None, None) for number in range(1, count + 1)]


class OwnIdTests(unittest.TestCase):
    def found(self, title, given, seasons=(), *others, kind="movie", silent=(), files=None, **more):
        """The ID that a title gets, or "part of" the work that only describes it."""
        title = wanted(title, given, seasons, kind=kind, **more)
        return self.shown(kind, own.settle(kind, [title, *others], Tmdb(*silent), files), title)

    def shown(self, kind, settled, title):
        settled = settled.get(title.show.content_id)
        return settled and (settled["tmdbId"] or "part of " + next(
            identifier for identifier in (FILMS if kind == "movie" else SHOWS)
            if settled["ofShow"]["overview"] == details(kind, identifier)["overview"]))

    def test_the_name_can_stand_in_any_language_or_in_other_letters(self):
        self.assertEqual(self.found("LAT - La casa de la colina (1993)", "59481", language="es"), "59481")
        self.assertEqual(self.found("BG - Zavedi me vkashti (2024)", "1393237", language="bg"), "1393237")
        self.assertIsNone(self.found("BG - Zashto az (2024)", "436270", language="bg"))
        self.assertIsNone(self.found("LAT - La casa de la colina (1993)", "9999999", language="es"))  # TMDB has no such film.

    def test_a_name_that_TMDB_does_not_have_must_be_a_translation(self):
        self.assertEqual(self.found("PL - DOM NA WZGÓRZACH (1993)", "59481", language="pl"), "59481")
        for title, language in (("PL - DOM NA WZGÓRZACH (1996)", "pl"), ("PL - DOM NA WZGÓRZACH", "pl"), ("EN - Evil Hills (1993)", "en"),
                                ("IN - Evil Hills (1993)", "hi")):  # Another year, none, and no translation.
            self.assertIsNone(self.found(title, "59481", language=language), title)
        # A search finds "Black Adam" under "Black", and little but short films under many names.
        self.assertIsNone(self.found("LAT - Black (2022)", "436270", language="es"))
        self.assertIsNone(self.found("PL - KOBIETA (2020)", "800139", language="pl"))

    def test_a_folder_of_one_language_has_no_translations_from_another(self):
        title = "AR - الفيلم التونسي شبابك الجنة (2021)", "734780"
        self.assertIsNone(self.found(*title, (), *folder_of("ar")))
        self.assertEqual(self.found(*title, (), *folder_of("hi")), "734780")

    def test_a_namesake_can_be_meant_as_well(self):
        self.assertIsNone(self.found("EX - The Toll (2020)", "790646", (), *folder_of("en")))  # The year of another film.
        self.assertEqual(self.found("EX - The Toll (2020)", "638045", (), *folder_of("en")), "638045")
        self.assertIsNone(self.found("KD - Justice - 2024", "1282138", (), *folder_of("kn")))  # A folder of Kannada films
        self.assertEqual(self.found("PL - Justice (2024)", "1282138", (), *folder_of("pl"), language="pl"), "1282138")
        self.assertEqual(self.found("AR - الست (2025)", "1246595", (), *folder_of("ar")), "1246595")
        # Their own names are not quite those of the titles, and those of another film of the year are.
        self.assertIsNone(self.found("LAT - Mascotas (2016)", "368993", (), *folder_of("en"), language="es"))
        self.assertIsNone(self.found("AR - New York, New York (1977)", "181987", (), *folder_of("en"), language="ar"))

    def test_the_number_of_a_film_is_not_that_of_another_part(self):
        self.assertEqual(self.found("PL - With/In Volume 1 (2021)", "838480", (), *folder_of("en")), "838480")
        self.assertIsNone(self.found("PL - With/In Volume 2 (2021)", "838480", (), *folder_of("en")))
        self.assertEqual(self.found("AR - Attack on Titan (2015)", "295830", (), *folder_of("ja")), "295830")
        self.assertIsNone(self.found("AR - Attack on Titan (Part 2) (2015)", "295830", (), *folder_of("ja")))
        self.assertIsNone(self.found("EN - Jaime Munguia vs. Bruno Surace II (2025)", "1386010", (), *folder_of("en")))
        self.assertEqual(self.found("FR - 75 ans après, le jour le plus long (2019)", "676733", language="fr"), "676733")

    def test_the_file_can_name_the_film_or_be_too_short_for_it(self):
        title = wanted("PL - DOM NA WZGÓRZACH (1993)", "436270", language="pl")
        for file, answer in ((File(None, "59481"), "59481"), (File(86.5, "59481"), "59481"), (File(52, "59481"), None)):
            files = {title.show.content_id: file}
            self.assertEqual(self.shown("movie", own.settle("movie", [title], Tmdb(), files), title), answer, file)

    def test_the_parts_of_a_film_and_of_a_fight_night_stay_titles_of_their_own(self):
        def shown(*titles, given, language=None):
            titles = [wanted(title, given, known=known, language=language) for title, known in titles]
            settled = own.settle("movie", [*titles, *folder_of("en")], Tmdb())
            return [self.shown("movie", settled, title) for title in titles]

        first, second = ("AF - Baby Police [Part 1] (2003)", None), ("AF - Baby Police [Part 2] (2003)", None)
        self.assertEqual(shown(first, second, given="194513"), ["part of 194513"] * 2)
        self.assertEqual(shown(first, given="194513"), ["194513"])
        evening = "UFC 311: Makhachev vs. Moicano"
        self.assertEqual(shown((f"{evening} Early Prelims (2025)", None), (f"{evening} (2025) (Perlims)", None),
                               (f"{evening} (2025) (Main Card)", None), given="1398654"), ["part of 1398654"] * 3)
        self.assertEqual(shown((f"EN - {evening} (Prelims) (2025)", None), (f"FR - {evening} (2025)", None),
                               (f"EN - {evening} (2025)", "1398654"), given="1398654"), ["part of 1398654", "1398654", None])
        fights = [(f"NL - UFC Fight Night 208: {names} (2022)", None) for names in ("Ketlen Vieira Pannie Kianzad", "Paul Craig Andre Muniz")]
        self.assertEqual(shown(*fights, given="999974", language="nl"), ["part of 999974"] * 2)

    def test_the_episodes_and_the_network_of_a_show_must_not_speak_against_it(self):
        def found(title, given, seasons=(), *others, **more):
            return self.found(title, given, seasons, *others, kind="series", **more)

        self.assertEqual(found("EN - The Hardy Boys (2020)", "112945", {1: 13, 2: 10, 3: 8}), "112945")
        self.assertEqual(found("The Inheritance", "49361", {1: 4}), "49361")
        self.assertIsNone(found("The Inheritance", "49361", {1: 12}))  # One of 2025 has them.
        self.assertEqual(found("AR - مسلسل الرجل الخطأ مدبلج", "105052", {1: 42}), "105052")  # Dubbed, in shorter pieces
        network = folder_of("en", kind="series", network="Netflix")
        self.assertIsNone(found("The Hardy Boys", "112945", (), *network))
        self.assertEqual(found("The Hardy Boys", "112945", {1: 13, 2: 10, 3: 8}, *network), "112945")
        self.assertEqual(found("The Hardy Boys (2021)", "112945", (), *network), "112945")

    def test_a_season_and_a_second_name_are_parts_of_a_show(self):
        self.assertEqual(self.found("IN - Koffee With Karan Season 8", "14544", {8: 13}, kind="series"), "part of 14544")
        self.assertEqual(self.found("Stand Up", "66262", dict.fromkeys(range(1, 14), 23), kind="series"), "66262")
        known = wanted("AR - مسلسل الرجل الخطأ مدبلج", "105052", kind="series", known="105052")
        for title, answer in (("AR - كنز الحياة مدبلج", "part of 105052"), ("AR - الرجل الخطأ مترجم", "105052")):
            self.assertEqual(self.found(title, "105052", {1: 14}, known, *folder_of("tr", kind="series"), kind="series"), answer, title)
        settled = own.settle("series", [known, wanted("AR - كنز الحياة مدبلج", "105052", {1: 14}, kind="series"),
                                        *folder_of("tr", kind="series")], Tmdb())
        self.assertNotIn(known.show.content_id, settled)

    def test_an_empty_card_comes_first_and_nothing_is_said_without_an_answer(self):
        client = Tmdb("436270")
        titles = [wanted("Black Adam (2022)", "436270"), wanted("LAT - La casa de la colina (1993)", "59481", refused=True),
                  wanted("The Toll (2020)", None)]
        settled = own.settle("movie", titles, client)
        self.assertEqual(client.asked, ["59481", "436270"])
        self.assertEqual({content_id: (found["tmdbId"], found["rejectedIdentity"], found["keepsText"]) for content_id, found in settled.items()},
                         {titles[1].show.content_id: ("59481", False, True)})
        self.assertIsNone(self.found("EX - The Toll (2020)", "638045", (), silent=["The Toll"]))


class ClientTests(unittest.TestCase):
    def client(self, *responses, **options):
        if not hasattr(self, "directory"):
            self.directory = tempfile.TemporaryDirectory()
            self.addCleanup(self.directory.cleanup)
        session = FakeSession(*responses)
        made = tmdb.TmdbClient(Path(self.directory.name), token="x" * 40, session=session, now=lambda: 1_798_000_000, **options)
        self.addCleanup(made.close)
        return made, session

    def test_a_work_has_all_its_names_and_the_length_of_its_seasons(self):
        payload = {"id": 105052, "name": "Mr. Wrong", "original_name": "Bay Yanlış", "original_language": "tr", "origin_country": ["TR"],
                   "first_air_date": "2020-06-26", "vote_count": 44, "genres": [], "seasons": [
                       {"season_number": 0, "episode_count": 2}, {"season_number": 1, "episode_count": 14}],
                   "alternative_titles": {"results": [{"iso_3166_1": "SA", "title": "السيد الخطأ"}, {"iso_3166_1": "US", "title": "Mr. Wrong"}]},
                   "translations": {"translations": [{"iso_639_1": "ar", "iso_3166_1": "SA", "data": {"name": "الرجل الخطأ"}},
                                                     {"iso_639_1": "de", "iso_3166_1": "DE", "data": {"name": ""}}]}}
        client, session = self.client(FakeResponse(payload))
        work = client.work("series", "105052")
        self.assertEqual((sorted(work["names"]), work["countries"], work["seasons"]),
                         (sorted(["Mr. Wrong", "Bay Yanlış", "السيد الخطأ", "الرجل الخطأ"]), ["TR"], {1: 14}))
        self.assertEqual([work["details"][key] for key in ("tmdbId", "matchStatus", "originalTitle", "voteCount")],
                         ["105052", "matched_id", "Bay Yanlış", 44])
        self.assertEqual([(url.rsplit("/3", 1)[1], call["params"]["append_to_response"]) for url, call in session.calls],
                         [("/tv/105052", "credits,videos,alternative_titles,translations,watch/providers")])
        self.assertEqual(self.client()[0].work("series", "105052"), work)  # Without another request.

    def test_a_work_that_is_gone_is_remembered_and_silence_is_no_answer(self):
        self.assertEqual(self.client(FakeResponse({}, status=404))[0].work("movie", "9999999"), {})
        self.assertEqual(self.client()[0].work("movie", "9999999"), {})
        self.assertIsNone(self.client(max_requests=0)[0].work("movie", "59481"))

    def test_a_name_is_looked_for_in_its_language(self):
        def answer(title):
            return FakeResponse({"results": [{"id": 328111, "title": title, "original_title": "The Secret Life of Pets",
                                              "release_date": "2016-06-18", "vote_count": 8817}]})

        client, session = self.client(answer("Mascotas"), answer("Mascotas"), answer("The Secret Life of Pets"), answer("The Secret Life of Pets"))
        self.assertEqual(client.films_called("Mascotas", "2016", "es")[0][:2], ["328111", "Mascotas"])
        self.assertEqual(client.films_called("Mascotas", "2016")[0][:2], ["328111", "The Secret Life of Pets"])
        self.assertEqual([call["params"].get("language") for _url, call in session.calls], ["es", "es", None, None])


class BuilderTests(unittest.TestCase):
    def test_the_builder_shows_the_work_that_a_server_names(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__()
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, item, _kind):
                return dict(UNKNOWN, rejectedIdentity=bool(item.get("tmdbId")))

            def close(self):
                pass

        films = [dict(stream_id=str(number), name=name, category_id="1", tmdb=given, plot=plot) for number, (name, given, plot) in enumerate((
            ("LAT - La casa de la colina (1993)", "59481", "Sus palabras."), ("LAT - Black (2022)", "436270", "Otra."),
            ("AF - Baby Police [Part 1] (2003)", "194513", ""), ("AF - Baby Police [Part 2] (2003)", "194513", "")), 1)]
        source = {"get_vod_streams": films, "get_vod_categories": [{"category_id": "1", "category_name": "VOD - LATINO [ES]"}]}

        def built(**options):
            ready = app._prefetch_metadata(
                [{"serverId": "server_1", "kind": "movie", "prepared": app._prepare_catalog("server_1", "movie", source, None)}],
                Client(), 1, None, None, client_factory=Client, session_factory=lambda *_args: Client(), **options)
            items = app.make_items("server_1", "movie", source, {"items": {}}, ready, "2026-12-26T00:00:00Z")
            return {item["title"]: (item["tmdbId"], item["overview"], item["genre"]) for item in items}

        self.assertEqual(built(own_id_requests=50), {
            "LAT - La casa de la colina (1993)": ("59481", "Sus palabras.", "drama"),
            "LAT - Black (2022)": (None, None, "unknown"),
            "AF - Baby Police [Part 1] (2003)": (None, "Baby Police, in English.", "drama"),
            "AF - Baby Police [Part 2] (2003)": (None, "Baby Police, in English.", "drama")})
        self.assertEqual({item[0] for item in built().values()}, {None})


if __name__ == "__main__":
    unittest.main()
