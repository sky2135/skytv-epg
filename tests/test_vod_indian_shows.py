"""Indian and Pakistani shows that a lookup by name misses."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "scripts")]
import build_skytvplayer_catalog as app  # noqa: E402
import vod_indian_shows as indian  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession  # noqa: E402
from vod_show_episodes import Episodes, Title  # noqa: E402

# ID: title, original title, first day, votes, language, country, network, genre, episodes of each season. All of them stand in TMDB like this.
SHOWS = {
    "93352": ("The Family Man", "द फ़ैमिली मैन", "2019-09-20", 222, "hi", "IN", "Prime Video", "Drama", {1: 10, 2: 9, 3: 7}),
    "11436": ("Bigg Boss", "बिग बॉस", "2006-11-03", 50, "hi", "IN", "Colors", "Reality", dict.fromkeys(range(1, 21), 106)),
    "72908": ("Bigg Boss", "Bigg Boss Tamil", "2017-06-25", 13, "ta", "IN", "STAR Vijay", "Reality", dict.fromkeys(range(1, 11), 106)),
    "14544": ("Koffee with Karan", "Koffee with Karan", "2004-11-19", 26, "en", "IN", "STAR World India", "Talk", dict.fromkeys(range(1, 10), 20)),
    "83126": ("Sa Re Ga Ma Pa", "Sa Re Ga Ma Pa", "", 5, "hi", "IN", "Zee TV", "Reality", {15: 1, 16: 28, 17: 10}),
    "215315": ("Rabb Se Hai Dua", "रब्ब से है दुआ", "2022-11-28", 92, "hi", "IN", "ZEE5", "Soap", {1: 278}),
    "99811": ("Qurbaan Hua", "Qurbaan Hua", "2020-02-25", 1, "hi", "IN", "Zee TV", "Soap", {1: 363}),
    "100732": ("Bhaukaal", "भौकाल", "2020-03-06", 15, "hi", "IN", "MX Player", "Crime", {1: 10, 2: 10}),
    "89471": ("Bekaaboo", "Bekaaboo", "2019-05-15", 5, "hi", "IN", "ALTBalaji", "Drama", {1: 10, 2: 10}),
    "222281": ("Bekaaboo", "Bekaaboo", "2023-03-18", 0, "hi", "IN", "Colors", "Drama", {1: 1}),
    "97257": ("Pandiyan Stores", "பாண்டியன் ஸ்டோர்ஸ்", "2018-10-01", 1, "ta", "IN", "STAR Vijay", "Soap", {1: 1, 2: 1}),
    "212259": ("Jhansi", "ఝాన్సీ", "2022-10-27", 3, "te", "IN", None, "Drama", {1: 10}),
    "286319": ("Hum Dono", "Hum Dono", "", 0, "ur", "PK", "Hum TV", "Drama", {1: 3}),
    "237083": ("Fairy Tale", "Fairy Tale", "2023-03-23", 0, "ur", "PK", None, "Drama", {1: 1}),
    "238396": ("Fairy Tale", "Fairy Tale", "2023-03-23", 2, "ur", "PK", "Hum TV", "Drama", {1: 57}),
    "337185": ("Bano", "بانو", "2026-10-13", 0, "ur", "PK", "Har Pal Geo", "Drama", {1: 1}),
    "281135": ("Kaatrukkenna Veli", "Kaatrukkenna Veli", "2021-01-18", 0, "ta", "IN", None, "Soap", {1: 1}),
    "205130": ("Aai Kuthe Kay Karte!", "Aai Kuthe Kay Karte!", "2019-12-23", 0, "mr", "IN", None, "Soap", {1: 1}),
    "76791": ("Naagin", "नागिन", "2015-10-25", 7, "hi", "IN", "Colors", "Drama", {1: 62, 2: 75, 3: 103, 4: 37, 5: 52, 6: 146, 7: 38}),
    "94690": ("Fittrat", "Fittrat", "2019-10-18", 1, "hi", "IN", "ALTBalaji", "Drama", {1: 15}),
    "272745": ("Mohishashur Mordini", "Mohishashur Mordini", "2024-10-02", 0, "bn", "IN", None, "Drama", {1: 1}),
    "14800": ("Pakistan Idol", "Pakistan Idol", "", 0, "en", "PK", None, "Reality", {}),
    "277299": ("Dilon Ki Ram Leela", "Dilon Ki Ram Leela", "2026-08-03", 0, "hi", "IN", None, "Soap", {1: 1}),
    "47046": ("Shubh Vivah", "शुभ विवाह", "2012-02-27", 0, "hi", "IN", "Sony TV", "Soap", {1: 1}),
    "214415": ("Crime Files 24", "Crime Files 24", "2020-01-05", 0, "hi", "IN", None, "Crime", {1: 1}),
}
UNKNOWN = tmdb._empty(None, "no_match")


def details(identifier):
    _title, original, first_day, votes, language, _country, network, genre, seasons = SHOWS[identifier]
    return dict(tmdb._empty(identifier, "matched_search"), originalTitle=original, releaseDate=first_day or None, voteCount=votes,
                originalLanguage=language, originalPlatforms=[{"name": network}] if network else [], genres=[genre], cast=[language],
                overview=f"About {identifier}." if seasons else None,
                posterUrl=f"https://image.tmdb.org/t/p/w500/{identifier}.jpg" if seasons else None)


class Tmdb:
    """TMDB as the client gives it; ``silent`` are the lists and IDs for which it has no request left."""

    def __init__(self, *silent):
        self.silent, self.asked = silent, []

    def _listed(self, name, column):
        return None if name in self.silent else [
            [identifier, *show[:5], [show[5]]] for identifier, show in SHOWS.items() if show[column] == name]

    def shows_in(self, language):
        return self._listed(language, 4)

    def shows_from(self, country):
        return self._listed(country, 5)

    def show(self, identifier):
        self.asked.append(identifier)
        return None if identifier in self.silent else {"details": details(identifier), "seasons": SHOWS[identifier][-1]}


def folder(name, *shows, **known):
    """Twenty identified titles of a folder, in turn like these shows but for what is ``known`` of all."""
    return [Title(f"server_1:series:{name}{n}", name, f"Known {n}", f"Known {n}", None,
                  dict(details(shows[n % len(shows)]), tmdbId=f"9{n}", **known), None, Episodes({}, None)) for n in range(20)]


class ShowTests(unittest.TestCase):
    lists = [*folder("HINDI", "93352", "11436", originalPlatforms=[]), *folder("COLORS", "11436"), *folder("ZEE5", "215315"),
             *folder("STAR VIJAY", "72908"), *folder("PAKISTAN", "286319", "237083", originalPlatforms=[]),
             *folder("TELUGU", "212259"), *folder("ENGLISH", "14544", originalPlatforms=[]),
             *folder("ALTBALAJI", "89471"), *folder("DAILY SOAP", "93352", "72908", "212259", "205130", originalPlatforms=[])]

    def found(self, name, place="HINDI", seasons=(), *, year=None, came=None, given=None, silent=()):
        """The ID that a title gets, or "part of" the show that only describes it."""
        title = Title("title", place, name, name, year, UNKNOWN, given, Episodes(dict(seasons), None, came=came))
        settled = indian.settle([*self.lists, title], Tmdb(*silent), {"SUN TAMIL": "ta", "SUN BANGLA": "bn"}).get("title")
        return settled and (settled["tmdbId"] or settled["ofShow"]["overview"].replace("About", "part of")[:-1])

    def test_a_name_in_another_spelling_is_the_same_show(self):
        for name, place, wanted in (("Rab Se Hai Dua", "HINDI", "215315"), ("Pandian Stores", "STAR VIJAY", "97257"),
                                    ("Baukaal", "HINDI", "100732"), ("Hum dono", "PAKISTAN", "286319")):
            self.assertEqual(self.found(name, place), wanted)

    def test_a_long_name_can_differ_by_a_letter(self):
        self.assertEqual(self.found("Dilo Ki Ram Leela"), "277299")
        self.assertEqual(self.found("Dilon Ki Ram Lela (Hindi)"), "277299")
        self.assertEqual(self.found("Dilon Ki Rum Leela"), "277299")
        self.assertIsNone(self.found("Dilo Ki Rum Leela"))  # two letters
        self.assertIsNone(self.found("Dilo Ki Ram Leela", "STAR VIJAY"))
        self.assertIsNone(self.found("Ashubh Vivaah"))  # A short name needs more than the language.
        self.assertIsNone(self.found("Crime Files 25"))

    def test_what_a_server_writes_behind_the_name_is_no_part_of_it(self):
        self.assertEqual(self.found("Qurbaan Hua ZEE5"), "99811")
        self.assertEqual(self.found("Qurbaan Hua (Hindi)"), "99811")
        self.assertIsNone(self.found("Qurbaan Hua Behen"))

    def test_a_season_is_described_like_its_show_without_being_the_show(self):
        for name, wanted in (("The Family Man Season 3", "93352"), ("The Family Man S02", "93352"), ("Bigg Boss 17", "11436"),
                             ("Big Boss 17", "11436"), ("Koffee With Karan Season 7", "14544")):
            self.assertEqual(self.found(name), f"part of {wanted}", name)
        self.assertEqual(self.found("The Family Man", seasons={3: 7}), "part of 93352")
        self.assertEqual(self.found("The Family Man", seasons={1: 10, 2: 9, 3: 7}), "93352")
        self.assertEqual(self.found("SaReGaMaPa", seasons={1: 36}), "part of 83126")  # TMDB has seasons 15 to 17 of it.

    def test_a_number_that_is_no_season_belongs_to_the_name(self):
        self.assertIsNone(self.found("Bigg Boss 21"))
        self.assertIsNone(self.found("Qurbaan Hua 2"))

    def test_a_show_made_for_another_language_is_another_one(self):
        self.assertIsNone(self.found("Bigg Boss Marathi", "COLORS"))
        self.assertEqual(self.found("Bigg Boss Tamil", "STAR VIJAY"), "72908")
        self.assertEqual(self.found("Qurbaan Hua Marathi", year="2020"), "99811")  # Soaps are translated.

    def test_the_language_has_to_be_at_home_in_the_folder(self):
        for place in ("STAR VIJAY", "PAKISTAN", "ENGLISH"):
            self.assertIsNone(self.found("Rab Se Hai Dua", place), place)

    def test_the_name_of_a_folder_tells_its_language_too(self):
        name = "Kaatrukkenna Veli Season 1 Tamil HOTSTAR"
        self.assertEqual(self.found(name, "SUN TAMIL"), "part of 281135")  # Nothing is identified in it.
        self.assertIsNone(self.found(name, "SERIES"))
        self.assertIsNone(self.found("Rab Se Hai Dua", "SUN TAMIL"))

    def test_five_identified_shows_are_enough_to_know_a_folder(self):
        few = folder("AUR LIFE", "286319", originalPlatforms=[])
        title = Title("title", "AUR LIFE", "Hum Dono", "Hum Dono", None, UNKNOWN, None, Episodes({}, None))
        for known, wanted in ((5, "286319"), (4, None)):
            self.assertEqual(indian.settle([*few[:known], title], Tmdb(), {}).get("title", {}).get("tmdbId"), wanted, known)

    def test_a_title_can_name_a_language_that_is_not_at_home_in_the_folder(self):
        self.assertIsNone(self.found("Pandian Stores"))
        self.assertEqual(self.found("Pandian Stores (Tamil)"), "97257")
        self.assertIsNone(self.found("Pandian Stores (Telugu)"))

    def test_a_long_name_that_one_show_has_is_enough_in_a_folder_of_many_languages(self):
        self.assertEqual(self.found("Aai Kuthe Kaay Karte", "DAILY SOAP"), "205130")
        self.assertIsNone(self.found("Jhansi", "DAILY SOAP"))

    def test_the_day_on_which_the_files_came_can_be_the_first_day_of_the_show(self):
        for came, wanted in (("2022-10-28", "212259"), ("2022-10-26", None), ("2022-11-01", None), (None, None)):
            self.assertEqual(self.found("Jhansi", "DAILY SOAP", {1: 4}, came=came), wanted, came)
        # On a feast day many channels show the same story.
        self.assertIsNone(self.found("Mahishasuramardini", "SUN BANGLA", {1: 1}, came="2024-10-02"))

    def test_the_network_of_the_folder_decides_between_two(self):
        self.assertEqual(self.found("Bekaaboo", "COLORS"), "222281")
        self.assertIsNone(self.found("Bekaaboo"))
        self.assertIsNone(self.found("Qurbaan Hua", "COLORS"))  # It ran on Zee TV.
        self.assertEqual(self.found("Qurbaan Hua (Zee TV)", "COLORS"), "99811")
        # A few shows of a large folder can be from a network without making it one of the folder's own.
        title = Title("title", "COLORS", "Qurbaan Hua", "Qurbaan Hua", None, UNKNOWN, None, Episodes({}, None))
        for others, wanted in ((3, "99811"), (2, None)):
            lists = [*folder("COLORS", "11436"), *folder("COLORS", "11436"), *folder("COLORS", "99811")[:others], title]
            self.assertEqual(indian.settle(lists, Tmdb(), {}).get("title", {}).get("tmdbId"), wanted, others)

    def test_the_year_decides_too(self):
        self.assertEqual(self.found("Bekaaboo", year="2019"), "89471")
        self.assertEqual(self.found("Baukaal", year="2021"), "100732")
        self.assertIsNone(self.found("Baukaal", year="2015"))

    def test_a_later_season_is_younger_than_its_show(self):
        self.assertIsNone(self.found("Naagin", year="2021"))
        self.assertEqual(self.found("Naagin", seasons={6: 122, 7: 50}, year="2021"), "part of 76791")
        self.assertIsNone(self.found("Naagin", seasons={8: 50}, year="2021"))

    def test_a_show_that_began_after_its_files_came_is_another_one(self):
        self.assertEqual(self.found("Qurbaan Hua", came="2020-03-01"), "99811")
        self.assertIsNone(self.found("Qurbaan Hua", came="2019-03-01"))
        self.assertEqual(self.found("Pandiyan Stores", "STAR VIJAY", came="2018-03-01"), "97257")  # TMDB hardly knows it.

    def test_too_many_episodes_are_of_another_show(self):
        self.assertEqual(self.found("Jhansi", "TELUGU", {1: 10}), "212259")
        self.assertIsNone(self.found("Jhansi", "TELUGU", {1: 599}))
        # Where the network agrees, TMDB may know a small part of a soap. "Fitrat" is one of Pakistan.
        for name, episodes, wanted in (("Fitrat", 15, "94690"), ("Fitrat", 93, None), ("Fittrat", 93, "94690")):
            self.assertEqual(self.found(name, "ALTBALAJI", {1: episodes}), wanted, (name, episodes))

    def test_a_show_that_tmdb_has_twice_is_the_known_one(self):
        self.assertEqual(self.found("Fairy Tale", "PAKISTAN"), "238396")

    def test_an_empty_entry_is_no_show(self):
        self.assertIsNone(self.found("Pakistan Idol", "PAKISTAN"))

    def test_a_short_name_needs_more_than_the_language(self):
        self.assertIsNone(self.found("Banno", "PAKISTAN"))
        self.assertEqual(self.found("Banno", "PAKISTAN", given="337185"), "337185")
        self.assertEqual(self.found("Banno", "PAKISTAN", year="2026"), "337185")

    def test_what_a_server_has_with_the_id_of_another_show_is_about_that_one(self):
        for given, refused in ((None, False), ("99811", False), ("1435", True)):
            title = Title("title", "HINDI", "Qurbaan Hua ZEE5", "Qurbaan Hua ZEE5", None, UNKNOWN, given, Episodes({}, None))
            self.assertEqual(indian.settle([*self.lists, title], Tmdb(), {})["title"]["rejectedIdentity"], refused)

    def test_what_tmdb_did_not_answer_changes_nothing(self):
        self.assertIsNone(self.found("Qurbaan Hua", silent=["99811"]))
        # Two shows of one name can stand in different lists, so an unfinished set of lists decides nothing.
        client, title = Tmdb("bn"), Title("title", "HINDI", "Qurbaan Hua", "Qurbaan Hua", None, UNKNOWN, None, Episodes({}, None))
        self.assertEqual(indian.settle([*self.lists, title], client, {}), {})
        self.assertEqual(client.asked, [])
        self.assertEqual(indian.settle(self.lists, None, {}), {})  # Without an unknown show nobody is asked.


class ClientTests(unittest.TestCase):
    def test_the_lists_of_a_language_and_a_country_tell_both(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        def client(*responses, **options):
            session = FakeSession(*responses)
            made = tmdb.TmdbClient(Path(directory.name), token="x" * 40, session=session, now=lambda: 1_798_000_000, **options)
            self.addCleanup(made.close)
            return made, session

        def page(*rows):
            return FakeResponse({"total_pages": 2, "results": [dict(zip((
                "id", "name", "original_name", "first_air_date", "vote_count", "original_language", "origin_country"), row)) for row in rows]})
        asked, session = client(page((286319, "Hum Dono", "Hum Dono", None, 0, "ur", ["PK"])),
                                page((14544, "Koffee with Karan", "Koffee with Karan", "2004-11-19", 26, "en", ["IN"]),
                                     (1, "Nowhere", "Nowhere", "2020-01-01", 0, None, [])))
        wanted = [["286319", "Hum Dono", "Hum Dono", "", 0, "ur", ["PK"]],
                  ["14544", "Koffee with Karan", "Koffee with Karan", "2004-11-19", 26, "en", ["IN"]]]
        self.assertEqual(asked.shows_from("IN"), wanted)
        self.assertEqual([(url.rsplit("/", 2)[1:], call["params"]["with_origin_country"], call["params"]["page"])
                          for url, call in session.calls], [(["discover", "tv"], "IN", 1), (["discover", "tv"], "IN", 2)])
        self.assertEqual(client()[0].shows_from("IN"), wanted)  # Without another request.
        self.assertIsNone(client(max_requests=0)[0].shows_in("ur"))


class BuilderTests(unittest.TestCase):
    def test_the_builder_joins_a_show_and_only_describes_a_season(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__()
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, item, _kind):
                return dict(details("99811"), tmdbId=item["id"], originalPlatforms=[]) if (
                    item["title"].startswith("Known")) else dict(UNKNOWN)

            def close(self):
                pass

        names = [f"Known {n}" for n in range(10, 30)] + ["Rab Se Hai Dua", "The Family Man Season 3", "Bigg Boss 17"]
        source = {"get_series": [dict(series_id=str(n), name=name, category_id="1", **({} if name != "Bigg Boss 17" else dict(
            plot="Its own words.", genre="Comedy", cover="https://image.tmdb.org/t/p/w500/own.jpg"))) for n, name in enumerate(names, 1)],
                  "get_series_categories": [{"category_id": "1", "category_name": "HINDI"}], "series_details": {}}

        def built(**options):
            ready = app._prefetch_metadata(
                [{"serverId": "server_1", "kind": "series", "prepared": app._prepare_catalog("server_1", "series", source, None)}],
                Client(), 1, None, None, client_factory=Client, session_factory=lambda *_args: Client(), **options)
            items = app.make_items("server_1", "series", source, {"items": {}}, ready, "2026-12-25T00:00:00Z")
            return {item["title"]: (item["tmdbId"], item["overview"], item["cast"], item["genre"], item["artwork"]["posterUrl"],
                                    item["releaseDate"]) for item in items if not item["title"].startswith("Known")}

        picture = "https://image.tmdb.org/t/p/w500/{}.jpg".format
        self.assertEqual(built(indian_show_requests=50), {
            "Rab Se Hai Dua": ("215315", "About 215315.", ["hi"], "soap", picture("215315"), "2022-11-28"),
            "The Family Man Season 3": (None, "About 93352.", ["hi"], "drama", picture("93352"), None),
            "Bigg Boss 17": (None, "Its own words.", ["hi"], "comedy", picture("own"), None)})
        self.assertEqual({title: item[:3] for title, item in built().items()}, {
            "Rab Se Hai Dua": (None, None, []), "The Family Man Season 3": (None, None, []), "Bigg Boss 17": (None, "Its own words.", [])})


if __name__ == "__main__":
    unittest.main()
