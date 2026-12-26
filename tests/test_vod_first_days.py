"""Shows that are told by the first day which a server sends with them."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "scripts")]
import build_skytvplayer_catalog as app  # noqa: E402
import vod_first_days as first  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession  # noqa: E402
from vod_show_episodes import Episodes, Title  # noqa: E402

# ID: English and Arabic title, original title, first and last day, votes, language, country, genre, episodes of each season.
# All of them stand in TMDB like this.
SHOWS = {
    "97539": ("Self Made: Inspired by the Life of Madam C.J. Walker", None, "Self Made: Inspired by the Life of Madam C.J. Walker",
              "2020-03-20", "2020-03-20", 359, "en", "US", "Drama", {1: 4}),
    "63826": ("Kaisi Yeh Yaariaan", None, "Kaisi Yeh Yaariaan", "2014-07-21", "2023-09-24", 3, "hi", "IN", "Drama",
              {1: 265, 2: 73, 3: 13, 4: 8, 5: 8}),
    "131906": ("Deeply", "الأول والأخير أنت", "İlk ve Son", "2021-08-25", "2026-03-06", 13, "tr", "TR", "Drama", {1: 8, 2: 6, 3: 6}),
    "100897": ("Love 101", "عشق 101", "Aşk 101", "2020-04-24", "2021-09-30", 200, "tr", "TR", "Comedy", {1: 8, 2: 8}),
    "246244": ("Shoghl Shaqqa", "أشغال شقة", "أشغال شقة", "2024-03-11", "2025-03-13", 23, "ar", "EG", "Comedy", {1: 15, 2: 15}),
    "99169": ("Children of the Streets", "أولاد الشوارع", "Sokağın Çocukları", "2019-11-20", "2021-12-15", 5, "tr", "TR", "Drama",
              {1: 10, 2: 8}),
    "298792": ("Queen of Tears", "ميرا وسليم", "Aşk ve Gözyaşı", "2025-09-19", "2025-11-07", 2, "tr", "TR", "Drama", {1: 7}),
    "130523": ("Ganglands", "شرف اللصوص: عالم العصابات", "Braqueurs : La série", "2021-09-24", "2023-02-17", 205, "fr", "FR", "Crime",
               {1: 6, 2: 6}),
    "2316": ("The Office", None, "The Office", "2005-03-24", "2013-05-16", 5856, "en", "US", "Comedy", {1: 6, 2: 22, 3: 25}),
    "90762": ("The Office", None, "The Office", "2019-06-28", "2019-09-15", 10, "hi", "IN", "Comedy", {1: 13, 2: 15}),
    "134156": ("Love Island", None, "Love Island", "2021-09-18", "2026-10-24", 11, "cs", "CZ", "Reality", dict.fromkeys(range(1, 7), 48)),
    "13700": ("Indian Idol", None, "Indian Idol", "2004-10-28", "2026-07-26", 19, "hi", "IN", "Reality", {12: 75, 13: 60, 14: 43}),
    "99451": ("You Are My Destiny", None, "運命から始まる恋", "2020-02-12", "2020-04-15", 4, "ja", "JP", "Drama", {1: 10}),
    "104431": ("You Are My Destiny", None, "你是我的命中注定", "2020-06-05", "2020-07-09", 30, "zh", "CN", "Drama", {1: 36}),
    "4571": ("Hunter", None, "Hunter", "1984-09-18", "1991-04-26", 110, "en", "US", "Drama", {1: 19, 2: 23, 3: 22}),
}
UNKNOWN = tmdb._empty(None, "no_match")


def words(identifier):
    """The description of a show, eight words that no other one has."""
    return " ".join(f"{letter * 3}{identifier}" for letter in "abcdefgh")


def details(identifier):
    english, _arabic, original, began, ended, votes, language, _country, genre, _seasons = SHOWS[identifier]
    return dict(tmdb._empty(identifier, "matched_search"), originalTitle=original, releaseDate=began, lastAirDate=ended, voteCount=votes,
                originalLanguage=language, genres=[genre], cast=[language], overview=f"{english}, in English.",
                posterUrl=f"https://image.tmdb.org/t/p/w500/{identifier}.jpg")


class Tmdb:
    """TMDB as the client gives it; ``silent`` are the days, names and IDs for which it has no request left."""

    def __init__(self, *silent):
        self.silent, self.asked = silent, []

    def _answer(self, what, answer):
        self.asked.append(what)
        return None if what in self.silent else answer

    def shows_begun(self, day, language):
        return self._answer(day, [
            [identifier, arabic if language == "ar" and arabic else english, original, began, votes, spoken, [country], words(identifier)]
            for identifier, (english, arabic, original, began, _ended, votes, spoken, country, *_more) in SHOWS.items() if began == day])

    def shows_called(self, name, _year):
        return self._answer(name, [[identifier, show[0], show[2], show[3], show[5]] for identifier, show in SHOWS.items()
                                   if name.casefold() in show[0].casefold()])

    def show(self, identifier):
        return self._answer(identifier, {"details": details(identifier), "seasons": SHOWS[identifier][-1]})


def wanted(title, day, seasons=(), *, told=None, known=None, place="server_1:7", language=None):
    """A title as a list has it; ``told`` is the show whose description it has, and ``known`` its ID if it was found before."""
    name, year = tmdb._title_and_year({"title": title}, cleanup=True, kind="series")
    return first.Wanted(Title(f"{place}:{title}", place, title, name, year, details(known) if known else UNKNOWN, None,
                              Episodes(dict(seasons), None)), day, words(told) if told else "A text of its own", language)


class ShowTests(unittest.TestCase):
    def found(self, title, day, seasons=(), *others, silent=(), **more):
        """The ID that a title gets, or "part of" the show that only describes it."""
        title = wanted(title, day, seasons, **more)
        settled = first.settle([title, *others], Tmdb(*silent)).get(title.show.content_id)
        return settled and (settled["tmdbId"] or "part of " + next(
            identifier for identifier in SHOWS if settled["ofShow"]["overview"] == details(identifier)["overview"]))

    def test_a_name_in_the_way_of_the_server_is_found_among_the_shows_of_the_day(self):
        for title, day, identifier in (("Self Made", "2020-03-20", "97539"), ("Kaisi Yeh Yaariyan", "2014-07-21", "63826"),
                                       ("EN - Ilk Ve Son - Deeply (2021)", "2021-08-25", "131906"),
                                       ("AR - مسلسل الاول والاخير انت", "2021-08-25", "131906"),
                                       ("AR - 101 مسلسل عشق", "2020-04-24", "100897")):
            self.assertEqual(self.found(title, day), identifier, title)
        self.assertIsNone(self.found("Self Made", "2020-04-24"))
        self.assertIsNone(self.found("Self Help", "2020-03-20"))

    def test_a_title_with_only_the_description_of_a_show_does_not_get_its_id(self):
        self.assertEqual(self.found("AR - مسلسل أولاد الحي مدبلج", "2019-11-20", told="99169"), "part of 99169")
        self.assertIsNone(self.found("AR - مسلسل أولاد الحي مدبلج", "2019-11-20"))

    def test_a_season_is_described_like_its_show_without_being_the_show(self):
        self.assertEqual(self.found("AR - 2 مسلسل أشغال شقة", "2024-03-11"), "part of 246244")
        self.assertEqual(self.found("AR - مسلسل أشغال شقة ج2", "2024-03-11"), "part of 246244")
        self.assertEqual(self.found("AR - مسلسل أشغال شقة", "2024-03-11"), "246244")
        self.assertEqual(self.found("Ganglands", "2021-09-24", {2: 6}), "part of 130523")
        self.assertEqual(self.found("Ganglands Season 2", "2021-09-24", {1: 6, 2: 6}), "130523")
        self.assertEqual(self.found("Ganglands (2023)", "2021-09-24"), "part of 130523")

    def test_the_picture_quality_is_no_season(self):
        self.assertEqual(self.found("DE-[4K] - Ganglands (2021)", "2021-09-24"), "130523")

    def test_the_vowel_signs_of_indian_names_tell_them_apart(self):
        self.assertNotEqual(first._words("राधा"), first._words("राधे"))
        self.assertEqual(first._words("Kasautii  Zindagii-Kay"), first._words("kasautii zindagii kay"))
        self.assertEqual(first._words("Grey’s Anatomy"), first._words("Greys Anatomy"))

    def test_the_server_can_have_looked_up_a_namesake(self):
        # Each of them had the day and the description of the show that is refused here.
        self.assertIsNone(self.found("The Office (U.S.)", "2019-06-28", told="90762"))
        self.assertIsNone(self.found("You Are My Destiny (Hindi)", "2020-02-12", {1: 20}, told="99451"))
        self.assertIsNone(self.found("Love Island", "2021-09-18", dict.fromkeys(range(1, 14), 57), told="134156"))
        self.assertIsNone(self.found("Indian Idol Telugu", "2004-10-28", told="13700"))
        self.assertIsNone(self.found("Hunter 2023", "1984-09-18", {1: 8}, told="4571"))
        self.assertEqual(self.found("The Office", "2019-06-28", {1: 13, 2: 15}, told="90762"), "90762")
        self.assertEqual(self.found("Hunter", "1984-09-18", {1: 19}, told="4571"), "4571")

    def test_a_part_of_a_name_needs_the_episodes_and_no_namesake(self):
        self.assertEqual(self.found("Self Made", "2020-03-20", {1: 4}), "97539")
        self.assertIsNone(self.found("Self Made", "2020-03-20", {1: 1}))
        self.assertIsNone(self.found("Self Made", "2020-03-20", {1: 4, 2: 4}))
        self.assertIsNone(self.found("Self Made (2016)", "2020-03-20"))
        self.assertIsNone(self.found("Self Made (UK)", "2020-03-20"))

    def test_a_dubbed_show_can_be_cut_into_more_pieces(self):
        self.assertEqual(self.found("AR - مسلسل ميرا وسليم مدبلج", "2025-09-19", {1: 35}), "298792")
        self.assertIsNone(self.found("AR - مسلسل أشغال شقة", "2024-03-11", {1: 75, 2: 75}))

    def test_a_show_that_a_server_has_under_two_names_keeps_both(self):
        other = "AR - مسلسل حب ودموع", None
        for more, answer in (({}, "part of 298792"), ({"place": "server_2:7"}, "298792")):
            self.assertEqual(self.found("AR - مسلسل ميرا وسليم مدبلج", "2025-09-19", {}, wanted(*other, known="298792", **more)), answer)
        for title in ("Queen of Tears", "AR - مسلسل ميرا وسليم مترجم"):  # Another language, and another copy.
            self.assertEqual(self.found("AR - مسلسل ميرا وسليم مدبلج", "2025-09-19", {}, wanted(title, None, known="298792")), "298792")

    def test_the_folder_names_the_language_of_a_title_in_latin_letters(self):
        title = wanted("Marinero de guerra", "2022-10-07", language="es")
        self.assertEqual((title.languages, title.spoken), (["en", "es"], {"es"}))
        self.assertEqual(wanted("AR - Braqueurs", "2021-09-24", language="ar").languages, ["en"])  # Arabic has its own letters.
        self.assertEqual(wanted("EG مسلسل الوصية Al Wasiyya", "2018-05-17").languages, ["ar", "en"])

    def test_only_a_show_without_details_and_with_a_day_is_looked_for(self):
        client, refused = Tmdb(), wanted("Self Made", "2020-03-20")
        refused.show = refused.show._replace(details=dict(UNKNOWN, rejectedIdentity=True))
        self.assertEqual(first.settle([wanted("Self Made", None), wanted("Ganglands", "2021-01-01"),
                                       wanted("Deeply", "2021-08-25", known="131906"), refused], client), {})
        self.assertEqual(client.asked, [])

    def test_the_days_that_most_titles_share_come_first_and_the_others_wait(self):
        titles = [wanted("Self Made", "2020-03-20"), wanted("Ganglands", "2021-09-24"),
                  wanted("Ganglands", "2021-09-24", place="server_2:7")]
        client = Tmdb("2020-03-20")
        self.assertEqual({settled["tmdbId"] for settled in first.settle(titles, client).values()}, {"130523"})
        self.assertLess(client.asked.index("2021-09-24"), client.asked.index("2020-03-20"))
        for silent in ("97539", "Self Made"):
            self.assertIsNone(self.found("Self Made", "2020-03-20", silent=[silent]), silent)


class ClientTests(unittest.TestCase):
    def test_the_list_of_a_day_has_the_names_and_texts_of_a_language(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        def client(*responses, **options):
            session = FakeSession(*responses)
            made = tmdb.TmdbClient(Path(directory.name), token="x" * 40, session=session, now=lambda: 1_798_000_000, **options)
            self.addCleanup(made.close)
            return made, session

        asked, session = client(FakeResponse({"total_pages": 1, "results": [dict(zip((
            "id", "name", "original_name", "first_air_date", "vote_count", "original_language", "origin_country", "overview"), row)) for row in (
                (130523, "شرف اللصوص", "Braqueurs : La série", "2021-09-24", 205, "fr", ["FR"], "ن" * 300),
                (1, "Nowhere", "Nowhere", "2021-09-24", 0, "en", [], None), (2, None, None, "2021-09-24", 0, "en", [], "No name"))]}))
        listed = [["130523", "شرف اللصوص", "Braqueurs : La série", "2021-09-24", 205, "fr", ["FR"], "ن" * 160],
                  ["1", "Nowhere", "Nowhere", "2021-09-24", 0, "en", [], ""]]
        self.assertEqual(asked.shows_begun("2021-09-24", "ar"), listed)
        self.assertEqual([[call["params"][name] for name in ("first_air_date.gte", "first_air_date.lte", "language", "page")]
                          for _url, call in session.calls], [["2021-09-24", "2021-09-24", "ar", 1]])
        self.assertEqual(client()[0].shows_begun("2021-09-24", "ar"), listed)  # Without another request.
        self.assertIsNone(client(max_requests=0)[0].shows_begun("2021-09-24", "en"))


class BuilderTests(unittest.TestCase):
    def test_the_builder_keeps_the_words_of_the_server(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__()
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, _item, _kind):
                return dict(UNKNOWN)

            def close(self):
                pass

        source = {"get_series": [dict(series_id=str(n), name=name, category_id="1", releaseDate=day, plot=plot) for n, (name, day, plot) in
                                 enumerate((("Self Made", "2020-03-20", "Its own words."), ("Deeply", "2021-08-25", ""),
                                            ("AR - 2 مسلسل أشغال شقة", "2024-03-11", ""), ("Nobody Knows It", "2024-03-11", "")), 1)],
                  "get_series_categories": [{"category_id": "1", "category_name": "SERIES"}], "series_details": {}}

        def built(**options):
            ready = app._prefetch_metadata(
                [{"serverId": "server_1", "kind": "series", "prepared": app._prepare_catalog("server_1", "series", source, None)}],
                Client(), 1, None, None, client_factory=Client, session_factory=lambda *_args: Client(), **options)
            items = app.make_items("server_1", "series", source, {"items": {}}, ready, "2026-12-26T00:00:00Z")
            return {item["title"]: (item["tmdbId"], item["overview"], item["cast"], item["genre"], item["originalLanguage"]) for item in items}

        self.assertEqual(built(first_day_requests=50), {
            "Self Made": ("97539", "Its own words.", ["en"], "drama", "en"),
            "Deeply": ("131906", "Deeply, in English.", ["tr"], "drama", "tr"),
            "AR - 2 مسلسل أشغال شقة": (None, "Shoghl Shaqqa, in English.", ["ar"], "comedy", None),
            "Nobody Knows It": (None, None, [], "unknown", None)})
        self.assertEqual({item[0] for item in built().values()}, {None})


if __name__ == "__main__":
    unittest.main()
