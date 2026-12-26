"""Movies whose file holds another film than the one that they show."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "scripts")]
import build_skytvplayer_catalog as app  # noqa: E402
import build_vod_catalogs as vod  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
import vod_wrong_films as wrong  # noqa: E402
from vod_file_lengths import File  # noqa: E402
from vod_indian_films import Title  # noqa: E402

# ID: title, original title, first release, minutes, votes, language, country. All of them stand in TMDB like this.
FILMS = {
    "291545": ("Parasite", "Parasite", "2004-01-01", 93, 19, "en", "GB"),
    "496243": ("Parasite", "기생충", "2019-05-30", 133, 22041, "ko", "KR"),
    "48311": ("Parasite", "Parasite", "1982-03-12", 85, 93, "en", "US"),
    "1368337": ("The Odyssey", "The Odyssey", "2026-07-15", 173, 6334, "en", "US"),
    "1698863": ("The Odyssey", "The Odyssey", "2026-07-03", 86, 788, "en", "US"),
    "475557": ("Joker", "Joker", "2019-10-01", 122, 28985, "en", "US"),
    "129507": ("Joker", "Joker", "2012-08-31", 104, 59, "hi", "IN"),
    "1024721": ("Monolith", "Monolith", "2023-10-26", 94, 253, "en", "AU"),
    "1113843": ("Monolith", "Monolith", "2023-04-15", 72, 2, "de", "DE"),
    "382269": ("Lost and Found", "星ガ丘ワンダーランド", "2016-02-23", 111, 3, "ja", "JP"),
    "389272": ("Lost & Found", "Lost & Found", "2016-02-22", 90, 89, "en", "CA"),
    "543720": ("Lost and Found", "Lost and Found", "2018-04-22", 92, 26, "en", "IE"),
    "916800": ("Lost and Found", "Lost and Found", "2022-02-01", 90, 1, "en", "US"),
    "946706": ("Lost and Found", "Objetos", "2022-09-30", 100, 142, "es", "ES"),
    "118202": ("Lost and Found", "天涯海角", "1996-10-18", 109, 37, "zh", "HK"),
    "14249": ("Revenge", "Revenge", "1990-02-16", 123, 517, "en", "US"),
    "216046": ("Revenge", "Месть", "1990-04-23", 100, 34, "ru", "SU"),
    "17": ("The Dark", "The Dark", "2005-09-28", 87, 308, "en", "GB"),
    "463322": ("The Dark", "The Dark", "2018-10-12", 95, 225, "en", "CA"),
    "1079725": ("5G: The Reckoning", "5G: The Reckoning", "2023-01-03", 81, 5, "en", "US"),
    "587130": ("The Reckoning", "The Reckoning", "2021-02-05", 111, 240, "en", "GB"),
    "153641": ("The Reckoning", "The Reckoning", "1970-01-31", 111, 17, "en", "GB"),
    "514847": ("The Hunt", "The Hunt", "2020-03-11", 90, 3970, "en", "US"),
    "103663": ("The Hunt", "Jagten", "2012-10-25", 116, 5199, "da", "DK"),
    "654905": ("The Beast", "La Belva", "2020-11-27", 90, 312, "it", "IT"),
    "1185344": ("The Beast", "The Beast", "2026-10-08", 99, 106, "en", "US"),
    "449664": ("Escape Room", "Escape Room", "2017-06-09", 81, 807, "en", "US"),
    "431259": ("Escape Room", "Escape Room", "2017-08-31", 86, 278, "en", "US"),
    "807": ("Se7en", "Se7en", "1995-09-22", 127, 24489, "en", "US"),
    "540620": ("Laila Majnu", "लैला मजनू", "2018-09-07", 139, 40, "hi", "IN"),
    "1184551": ("Berlin", "Berlin", "2023-10-14", 125, 9, "hi", "IN"),
    "864101": ("Mira", "Мира", "2022-12-22", 110, 505, "ru", "RU"),
    "1158915": ("Dìdi (弟弟)", "Dìdi (弟弟)", "2024-07-26", 94, 265, "en", "US"),
    "1196856": ("Rebel", "ரெபல்", "2024-03-22", 150, 5, "ta", "IN"),
    "853332": ("Rebel", "Rebel", "2022-08-31", 135, 68, "fr", "BE"),
    "356626": ("Black", "Black", "2015-11-11", 95, 153, "fr", "BE"),
    "31977": ("Black", "Black", "2005-02-04", 124, 252, "hi", "IN"),
    "1340332": ("Black", "பிளாக்", "2024-10-11", 115, 23, "ta", "IN"),
    "10999": ("Commando", "Commando", "1985-10-03", 90, 3433, "en", "US"),
    "185640": ("Commando - A One Man Army", "Commando - A One Man Army", "2013-04-11", 119, 68, "hi", "IN"),
    "20375": ("Raid", "Raid", "2003-01-31", 128, 36, "fi", "FI"),
    "503838": ("Raid", "Raid", "2018-03-16", 120, 149, "hi", "IN"),
    "933699": ("Raid", "ரெய்டு", "2023-11-10", 125, 1, "ta", "IN"),
    "1139819": ("Happy Ending", "Happy Ending", "2023-09-01", 93, 93, "nl", "NL"),
    "303281": ("Happy Ending", "Happy Ending", "2014-11-21", 135, 37, "hi", "IN"),
    "1283764": ("Happy Ending", "Happy Ending", "2024-02-02", 146, 1, "te", "IN"),
    "1880649": ("BREAK FAST", "BREAK FAST", "2026-10-16", None, 0, "fr", "FR"),
    "1677611": ("Breakfast: Accept the Reality", "பிரேக்ஃபாஸ்ட்: அக்செப்ட் த ரியாலிட்டி", "2026-04-24", 142, 0, "ta", "IN"),
    "105775": ("No Problem", "No Problem", "2008-10-10", 98, 58, "it", "IT"),
    "53804": ("No Problem", "No Problem", "2010-12-10", 143, 27, "hi", "IN"),
    "706872": ("Drishyam 2", "ദൃശ്യം 2", "2021-02-19", 153, 163, "ml", "IN"),
    "1029827": ("Drishyam 2", "दृश्यम 2", "2022-11-11", 140, 144, "hi", "IN"),
    "813360": ("Flight", "Flight", "2021-04-02", 110, 1, "hi", "IN"),
    "87502": ("Flight", "Flight", "2012-02-22", 138, 6786, "en", "US"),
}


def details(identifier, language=None):
    if identifier is None:
        return tmdb._empty(None, "no_match")
    _title, original, released, minutes, votes, spoken, _country = FILMS[identifier]
    return dict(tmdb._empty(identifier, "matched_search"), originalTitle=original, releaseDate=released,
                runtimeMinutes=minutes, voteCount=votes, originalLanguage=language or spoken)


class Tmdb:
    """TMDB as the client gives it; [silent] are the names, IDs and languages for which it has no request left."""

    def __init__(self, *silent):
        self.silent = silent

    def film(self, identifier):
        if identifier in self.silent:
            return None
        return {"details": details(identifier), "countries": [FILMS[identifier][-1]]} if identifier in FILMS else {}

    def _rows(self, wanted):
        return [[identifier, title, original, released, votes] for identifier, (
            title, original, released, _minutes, votes, language, _country) in FILMS.items() if wanted(title, language, released)]

    def films_called(self, name, _year):
        words = name.casefold().replace("&", "and")
        return None if name in self.silent else self._rows(
            lambda title, *_rest: words in title.casefold().replace("&", "and"))

    def films_in(self, language, year):
        return None if language in self.silent else self._rows(
            lambda _title, spoken, released: spoken == language and released.startswith(str(year)))

    def this_year(self):
        return 2026


def movie(name, year, shown, folder="english", added="2026-08-01T00:00:00Z", at="server_1:movie:1", own=None):
    return Title(at, folder, name, year, details(shown), own, added)


def folder(name, *languages):
    """Twenty identified films of these languages."""
    return [Title(f"server_1:movie:{name}{n}", name, f"Known {name} {n}", "2020", details("807", languages[n % len(languages)]))
            for n in range(20)]


LISTS = [*folder("english", "en"), *folder("dutch", "en", "en", "en", "nl"), *folder("german", "en", "de"),
         *folder("italian", "it"), *folder("tamil", "ta"), *folder("hindi", "hi"), *folder("south", "hi", "ta", "te", "ml")]


def settle(*titles, client=None):
    """The details that titles get instead. Each comes with the minutes of its file."""
    return wrong.settle([*LISTS, *(title for title, _minutes in titles)], {
        title.content_id: minutes if isinstance(minutes, File) else File(minutes, None) for title, minutes in titles},
        client or Tmdb())


class SettleTests(unittest.TestCase):
    def found(self, title, minutes, *others, client=None):
        """The film that a title gets instead, if any. Others stand beside it in the lists of another server."""
        beside = [(other._replace(content_id=f"server_2:movie:{number}"), length)
                  for number, (other, length) in enumerate(others)]
        return settle((title, minutes), *beside, client=client).get(title.content_id, {}).get("tmdbId")

    def test_a_film_of_that_very_name_is_as_long_as_the_file(self):
        for name, year, shown, place, minutes, wanted in (
                ("Parasite", "2004", "291545", "dutch", 132.0, "496243"),
                ("The Odyssey", "2026", "1368337", "english", 86.0, "1698863"),
                # Two others are as long. This one is from the year.
                ("Lost and Found", "2016", "382269", "english", 91.8, "389272"),
                # Two votes are enough in a folder of its language when the year goes with it.
                ("Monolith", "2024", "1024721", "german", 71.7, "1113843"),
                ("Monolith", "2024", "1024721", "english", 71.7, None)):
            self.assertEqual(self.found(movie(name, year, shown, place), minutes), wanted, (name, place))

    def test_another_cut_of_the_film_is_no_other_film(self):
        for name, year, shown, place, minutes in (
                ("Parasite", "2004", "291545", "dutch", 95.0),
                # The director's cut. A Russian film of that year is as long, but hardly anybody knows it.
                ("Revenge", "1990", "14249", "english", 100.3),
                # The Hindi film is as long, but among films of this name that can be chance.
                ("Joker", "2019", "475557", "english", 103.4),
                # The other one is less known, and eight minutes are not much.
                ("The Dark", "2005", "17", "english", 94.7),
                # A better known film of 2022 is nearly as long as the file, so it needn't be the one of 1996.
                ("Lost and Found", "2022", "916800", "south", 108.4),
                ("Happy Ending", "2014", "303281", "hindi", 128.0), ("Raid", "2018", "503838", "hindi", 75.3)):
            self.assertIsNone(self.found(movie(name, year, shown, place), minutes), name)

    def test_a_film_that_came_out_later_is_not_in_the_file(self):
        title = movie("Parasite", "2004", "291545", added="2019-03-01T00:00:00Z")
        self.assertIsNone(self.found(title, 132.0))
        beast, later = movie("The Beast", "2020", "654905", "italian", "2022-01-23T00:00:00Z"), movie("The Beast", "2026", "1185344")
        self.assertIsNone(self.found(beast, 99.8, (later, 99.8)))
        self.assertIsNone(self.found(movie("Berlin", "2019", None, added="2022-02-01T00:00:00Z"), 120.0,
                                     (movie("Berlin", "2023", "1184551", "hindi"), 120.0)))

    def test_two_servers_have_the_same_file(self):
        title, other = movie("The Hunt", "2020", "514847", "dutch"), movie("The Hunt", "2012", "103663")
        self.assertIsNone(self.found(title, 110.8))
        for minutes, wanted in ((110.8, "103663"), (110.9, "103663"), (111.1, None)):
            self.assertEqual(self.found(title, 110.8, (other, minutes)), wanted, minutes)
        self.assertIsNone(self.found(title, 110.8, (other._replace(name="The Hunted"), 110.8)))
        self.assertEqual(self.found(movie("Joker", "2019", "475557"), 103.4, (movie("Joker", "2012", "129507", "hindi"), 103.4)),
                         "129507")
        # A title without details has nothing to lose.
        self.assertEqual(self.found(movie("Seven", "1996", None), 126.8, (movie("Seven", "1995", "807"), 126.8)), "807")
        self.assertIsNone(self.found(movie("Seven", "1996", None), 126.8))
        # A film from after the title's year must go better with the file.
        for shown, minutes, wanted in (("540620", 132.1, None), ("540620", 137.0, "540620")):
            self.assertEqual(self.found(movie("Laila-Majnu", "1979", None, "hindi"), minutes,
                                        (movie("Laila Majnu", "2018", shown, "hindi"), minutes)), wanted, minutes)

    def test_the_other_title_with_the_file_can_be_wrong_too(self):
        # A Tamil film in its folder is right, whatever the same file is called elsewhere.
        self.assertIsNone(self.found(movie("Rebel", "2024", "1196856", "tamil"), 135.9, (movie("Rebel", "2022", "853332"), 135.9)))
        # The Russian film in an Indian folder is five minutes too short for the file.
        self.assertIsNone(self.found(movie("Mira", None, None, "south"), 114.8, (movie("Mira", None, "864101", "south"), 114.8)))
        self.assertEqual(self.found(movie("Didi", None, None, "south"), 93.8, (movie("Didi", None, "1158915", "south"), 93.8)),
                         "1158915")
        # Neither film of 2017 fits well.
        self.assertIsNone(self.found(
            movie("Escape Room", "2017", "449664"), 89.8, (movie("Escape Room", "2017", "431259"), 89.8)))
        # The other server took the film of 1970, but one that more people know is as long and nearer to the year.
        self.assertEqual(self.found(
            movie("The Reckoning", "2023", "1079725"), 110.2, (movie("The Reckoning", "1970", "153641"), 110.2)), "587130")

    def test_a_film_from_elsewhere_in_an_indian_folder_gives_way_to_the_indian_one(self):
        for name, year, shown, place, added, minutes, wanted in (
                ("Black", None, "356626", "south", "2024-11-10", 115.0, "1340332"),
                ("Commando", "1985", "10999", "hindi", "2021-06-11", 118.3, "185640"),
                ("No problem", "2008", "105775", "hindi", "2021-06-11", 134.2, "53804"),
                # The Hindi film of 2018 is as long, but this one was new when the server got the title.
                ("Raid", None, "20375", "south", "2023-12-11", 120.9, "933699"),
                ("Happy Ending", None, "1139819", "south", "2024-02-12", 141.6, "1283764"),
                # Another cut of the only Indian film of that name.
                ("Break Fast", "2026", "1880649", "south", "2026-06-24", 127.2, "1677611"),
                # One Indian film can be taken for another, and a film in its own folder for a known one.
                ("Drishyam 2", "2021", "706872", "hindi", "2026-06-23", 140.0, "1029827"),
                ("Flight", "2021", "813360", "hindi", "2026-06-23", 138.6, "87502")):
            title = movie(name, year, shown, place, f"{added}T00:00:00Z")
            self.assertEqual(self.found(title, minutes), wanted, name)
        # In other folders the French film stays.
        self.assertIsNone(self.found(movie("Black", None, "356626", "dutch"), 115.0))

    def test_what_tmdb_did_not_answer_changes_nothing(self):
        title = movie("Parasite", "2004", "291545")
        for silent in ("Parasite", "496243"):
            self.assertIsNone(self.found(title, 132.0, client=Tmdb(silent)))
        black = movie("Black", None, "356626", "south", "2024-11-10T00:00:00Z")
        self.assertIsNone(self.found(black, 115.0, client=Tmdb("te")))
        # Other folders don't need the lists of Indian films.
        self.assertEqual(self.found(title, 132.0, client=Tmdb("te")), "496243")

    def test_a_movie_for_adults_neither_takes_nor_gives_details(self):
        adult = movie("Seven", "1995", "807", at="server_2:movie:9")
        adult = adult._replace(details=dict(adult.details, adult=True))
        self.assertEqual(settle((movie("Seven", "1996", None), 126.8), (adult, 126.8)), {})
        title = movie("Parasite", "2004", "291545")
        self.assertEqual(settle((title._replace(details=dict(title.details, adult=True)), 132.0)), {})

    def test_the_provider_s_picture_goes_with_its_wrong_film_only(self):
        for own, told, wanted in (("291545", None, True), (None, "291545", True), ("496243", "496243", False), (None, None, False)):
            title = movie("Parasite", "2004", "291545", own=own)
            found = settle((title, File(132.0, told)))[title.content_id]
            self.assertEqual((found["tmdbId"], found["matchStatus"], found["rejectedIdentity"]),
                             ("496243", "matched_search", wanted), (own, told))


def published(content_id, title, shown, folder="1", added="2026-01-01T00:00:00Z"):
    film = details(shown)
    return {"contentId": content_id, "title": title, "category": {"id": folder}, "addedAt": added, "metadataMatch": film["matchStatus"],
            **{field: film.get(field) for field in ("tmdbId", "originalLanguage", "releaseDate", "runtimeMinutes")}}


class WorthAskingTests(unittest.TestCase):
    def test_files_of_movies_with_a_namesake_and_of_strangers_are_measured_the_newest_first(self):
        indian = [dict(published(f"server_3:movie:9{n}", f"TM - Known {n}", "807", "7"), originalLanguage="ta") for n in range(20)]
        self.assertEqual(wrong.worth_asking([
            published("server_1:movie:1", "Parasite (2004)", "291545"),
            published("server_1:movie:2", "The Hunt (2020)", "514847", added="2026-05-01T00:00:00Z"),
            published("server_2:movie:3", "Parasite - 2019", "496243"),
            published("server_2:movie:4", "The Hunt - 2012", "103663"),
            published("server_2:movie:5", "Se7en (1995)", "807"),  # Everybody shows the same film.
            published("server_3:movie:6", "EN - Se7en (1995)", "807"),
            published("server_3:movie:7", "EN - Parasite", None),  # Its file is measured anyway.
            published("server_3:movie:8", "TM - Black", "356626", "7"), *indian]),
            {"server_1": ["2", "1"], "server_2": ["3", "4"], "server_3": ["8"]})


class BuilderTests(unittest.TestCase):
    def test_the_builder_measures_the_file_and_shows_its_film(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__()
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, item, _kind):
                return details("1368337" if item["id"] == "7" else "587130")

            def close(self):
                pass

        titles = {"7": "The Odyssey (2026) (English)", "8": "The Reckoning (2021)"}
        rows = [{"id": identifier, "contentId": f"server_1:movie:{identifier}", "title": title, "tmdbId": None, "releaseDate": None,
                 "category": {"id": "1", "name": "ENGLISH | FHD 2026"}, "artwork": {"posterUrl": None}}
                for identifier, title in titles.items()]
        groups = [{"serverId": "server_1", "kind": "movie", "prepared": {
            "normalized": rows, "raw_rows": {identifier: {"added": "1788480000"} for identifier in titles},
            "details": {}, "corrections": {}}}]
        last = [published("server_1:movie:7", titles["7"], "1368337"), published("server_1:movie:8", titles["8"], "587130"),
                published("server_1:movie:9", "The Odyssey (2026)", "1698863")]
        config = vod.ServerConfig("server_1", "http://panel.example", "customer", "s3cret")
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(app, "published_titles", side_effect=lambda *_args: iter(last)), \
                patch.object(vod, "_request_panel_json_once", return_value={"info": {"duration_secs": 5160, "bitrate": 1500}}) as asked:
            (Path(directory) / "index.json").write_text("{}", encoding="utf-8")
            files = app._read_files(groups, {"server_1": config}, Path(directory), Path(directory), 2, "2026-12-26T00:00:00Z")
            ready = app._prefetch_metadata(groups, Client(), 1, None, None, file_film_requests=9, files=files,
                                           client_factory=Client, session_factory=lambda *_args: Client())
        # Nobody asks for a film that is the only one of its name.
        self.assertEqual([call.kwargs["item_id"] for call in asked.call_args_list], ["7"])
        self.assertEqual([ready.enrich(row, "movie")["tmdbId"] for row in rows], ["1698863", "587130"])


if __name__ == "__main__":
    unittest.main()
