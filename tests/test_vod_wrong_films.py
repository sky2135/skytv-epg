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
    "1003596": ("Avengers: Doomsday", "Avengers: Doomsday", "2026-12-16", 152, 1367, "en", "US"),
    "13460": ("Doomsday", "Doomsday", "2008-03-14", 108, 1501, "en", "GB"),
    "284052": ("Doctor Strange", "Doctor Strange", "2016-10-25", 115, 24389, "en", "US"),
    "673692": ("Doctor", "டாக்டர்", "2021-10-09", 150, 69, "ta", "IN"),
    "800158": ("The Killer", "The Killer", "2023-10-25", 118, 3183, "en", "US"),
    "938008": ("The Killer: A Girl Who Deserves to Die", "더 킬러: 죽어도 되는 아이", "2022-07-13", 95, 449, "ko", "KR"),
    "205048": ("Oggy and the Cockroaches: The Movie", "Oggy et les Cafards", "2013-08-07", 81, 73, "fr", "FR"),
    "785545": ("Shaun the Sheep: The Flight Before Christmas", "Shaun the Sheep: The Flight Before Christmas", "2021-12-03",
               30, 197, "en", "GB"),
    "451048": ("Jungle Cruise", "Jungle Cruise", "2021-07-30", 127, 6450, "en", "US"),
    "831815": ("Saving Bikini Bottom: The Sandy Cheeks Movie", "Saving Bikini Bottom: The Sandy Cheeks Movie", "2024-08-01",
               87, 196, "en", "US"),
    "553699": ("Raja Bheema", "ராஜபீமா", "2025-01-31", 119, 0, "ta", "IN"),
    "81570": ("Robbie Williams: What We Did Last Summer - Live at Knebworth", "Live at Knebworth", "2003-09-29", 100, 16, "en", "GB"),
    "808960": ("Live", "Прямой эфир", "2023-04-06", 76, 3, "ru", "RU"),
    "626905": ("Ishq My Religion", "Ishq My Religion", "2019-08-30", None, 0, "pa", "IN"),
    "603340": ("Ishq", "ഇഷ്ക്", "2019-05-17", 134, 41, "ml", "IN"),
    "796185": ("My Son Malik", "Mon fils Malik", "2021-03-03", None, 0, "fr", "FR"),
    "553604": ("Malik", "മാലിക്", "2021-07-15", 161, 59, "ml", "IN"),
    "1538497": ("Hexed", "Hexed", "2026-11-25", 103, 135, "en", "US"),
    "75686": ("Hexed", "Hexed", "1993-01-22", 93, 38, "en", "US"),
    "889737": ("Joker: Folie à Deux", "Joker: Folie à Deux", "2024-10-01", 138, 3300, "en", "US"),
    "956502": ("Choose Love", "Choose Love", "2023-08-30", 130, 146, "en", "US"),
    "1184476": ("Choose Love", "Choose Love", "2023-02-03", 75, 0, "en", "US"),
    "310131": ("The Witch", "The Witch", "2016-02-19", 92, 8158, "en", "US"),
    "526667": ("The Witch", "Ведьма", "2015-06-23", 90, 10, "ru", "RU"),
    "306947": ("The Invitation", "The Invitation", "2016-04-08", 100, 3055, "en", "US"),
    "633548": ("The Invitation", "The Invitation", "2015-07-22", 101, 2, "en", "US"),
    "646207": ("Run", "Run", "2020-11-20", 87, 3065, "en", "US"),
    "710210": ("Run", "రన్", "2020-05-29", 87, 1, "te", "IN"),
    "532865": ("The Dig", "The Dig", "2021-01-14", 112, 1449, "en", "GB"),
    "519316": ("The Dig", "The Dig", "2019-04-26", 97, 49, "en", "IE"),
    "321160": ("With This Ring", "With This Ring", "2015-01-24", 105, 53, "en", "US"),
    "412695": ("With This Ring", "With This Ring", "2016-01-30", 87, 1, "en", "CA"),
    "69668": ("Dream House", "Dream House", "2011-09-29", 84, 1501, "en", "US"),
    "11415": ("House", "House", "1985-12-06", 92, 664, "en", "US"),
    "790963": ("Love on Trend", "Love on Trend", "2021-07-01", 85, 14, "en", "US"),
    "754612": ("Love", "ലവ്", "2020-10-15", 91, 14, "ml", "IN"),
    "803861": ("The Stay", "The Stay", "2021-03-16", 87, 19, "en", "US"),
    "805102": ("Stay", "Stay", "2021-04-05", 83, 13, "en", "US"),
    "284054": ("Black Panther", "Black Panther", "2018-02-13", 135, 24482, "en", "US"),
    "358876": ("Christmas in Palm Springs", "Christmas in Palm Springs", "2014-11-23", 84, 17, "en", "US"),
    "587792": ("Palm Springs", "Palm Springs", "2020-07-10", 90, 4095, "en", "US"),
    "163907": ("The Villain", "The Villain", "1979-07-26", 89, 173, "en", "US"),
    "660549": ("Villain", "Villain", "2020-02-28", 97, 47, "en", "GB"),
    "892120": ("Art of Love", "Simone", "2021-10-14", 116, 15, "es", "US"),
    "951446": ("The Art of Love", "The Art of Love", "2022-10-20", 106, 10, "en", "CH"),
    "496316": ("Baaghi 2", "बाघी 2", "2018-03-30", 145, 97, "hi", "IN"),
    "391629": ("Baaghi", "बाघी", "2016-04-29", 134, 157, "hi", "IN"),
    "26300": ("Fist of the North Star", "Fist of the North Star", "1995-04-22", 103, 91, "en", "US"),
    "387308": ("The North Star", "The North Star", "2016-03-01", 88, 2, "en", "US"),
    "420260": ("The Drowning", "The Drowning", "2016-10-08", 95, 135, "en", "US"),
    "641229": ("Drowning", "Drowning", "2019-10-29", 82, 3, "en", "US"),
    "446827": ("Prodigy", "Prodigy", "2017-03-04", 80, 175, "en", "US"),
    "525821": ("Prodigy", "Prodigy", "2018-12-19", 111, 7, "en", "US"),
    "638979": ("Bad Hombres", "Bad Hombres", "2019-10-15", 70, 1, "en", "US"),
    "749291": ("Bad Hombres", "Bad Hombres", "2020-10-16", 101, 1, "en", "US"),
    "1145490": ("Control", "Control", "2023-12-15", 84, 19, "en", "US"),
    "1505647": ("Control", "Control", "2024-12-19", 114, 0, "en", "US"),
    "973211": ("Come Back Home", "搜救", "2022-10-03", 102, 19, "zh", "CN"),
    "1030173": ("Come Back Home", "Come Back Home", "2022-11-11", None, 0, "en", "US"),
    "492414": ("Alive", "Alive", "2018-09-07", 91, 118, "en", "US"),
    "614696": ("#Alive", "#살아있다", "2020-06-24", 98, 2177, "ko", "KR"),
    "593910": ("Cinderella", "Cinderella", "2021-09-03", 112, 1508, "en", "US"),
    "877600": ("Cinderella", "சிண்ட்ரெல்லா", "2021-09-24", 122, 2, "ta", "IN"),
    "808746": ("Icon", "Icon", "2021-03-20", 107, 1, "en", "US"),
    "610349": ("Icon", "Мария. Спасти Москву", "2022-01-27", 120, 20, "ru", "RU"),
    "1676040": ("Thala", "തല", "", 107, 0, "ml", "IN"),
    "1446069": ("Thala", "తల", "2025-02-14", 122, 1, "te", "IN"),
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

    def work(self, _kind, identifier):
        title, original, *_more = FILMS[identifier]
        return None if title in self.silent else {"names": [title, original]}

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
         *folder("italian", "it"), *folder("russian", "ru"), *folder("tamil", "ta"), *folder("hindi", "hi"),
         *folder("malayalam", "ml"), *folder("south", "hi", "ta", "te", "ml")]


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
                # It runs for 87 minutes and not for 105. A film of the next year does so too, but nobody knows it.
                ("With This Ring", "2015", "321160", "english", 87.7),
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

    def test_what_was_recorded_in_a_cinema_is_a_new_film(self):
        hexed = movie("Hexed", "2026", "1538497", added="2026-11-27T00:00:00Z")
        old = movie("Hexed", "1993", "75686"), 92.6
        for title, wanted in (("Hexed (2026)", "75686"), ("Hexed (2026) [CAM]", None), ("Hexed (2026) (English) (HDCAM)", None)):
            self.assertEqual(self.found(hexed._replace(title=title), 92.6, old), wanted, title)
        self.assertIsNone(self.found(hexed._replace(title="Hexed (2026) [CAM]"), 92.6))  # nor by the length alone
        for title, wanted in (("Joker (2024)", []), ("Joker (2024) (CAM)", ["server_1:movie:1"])):
            joker = movie("Joker", "2024", "475557", added="2024-10-05T00:00:00Z")._replace(title=title)
            self.assertEqual([*wrong.refuse([joker], {joker.content_id: File(138.0, None)})], wanted, title)

    def test_an_interactive_film_is_longer_than_a_viewing_of_it(self):
        self.assertIsNone(self.found(movie("Choose Love", "2023", "956502"), 75.7))

    def test_the_known_film_that_the_server_names_goes_before_one_that_nobody_knows(self):
        def found(title, minutes, own):
            return settle((title, File(minutes, own))).get(title.content_id, {}).get("tmdbId")
        witch, invitation = movie("The Witch", "2015", "526667"), movie("The Invitation", "2015", "633548")
        for title, minutes, own, wanted in (
                (witch, 92.5, "310131", "310131"), (invitation, 100.1, "306947", "306947"),
                (witch, 92.5, None, None), (witch, 94.0, "310131", None),  # The length or the server alone is not enough.
                (witch._replace(name="Witch"), 92.5, "310131", None), (witch._replace(year="2013"), 92.5, "310131", None),
                (witch._replace(added="2015-08-01T00:00:00Z"), 92.5, "310131", None),
                # Known films can have one name too, and here the lookup went by the year.
                (movie("The Dark", "2018", "463322"), 87.5, "17", None),
                # A Telugu film is right in its folder, and in one that has more of them.
                (movie("Run", "2020", "710210", "south"), 86.6, "646207", None),
                (movie("Run", "2020", "710210"), 86.6, "646207", "646207")):
            self.assertEqual(found(title, minutes, own), wanted, (title.name, title.folder, minutes, own))
        self.assertEqual(found(witch._replace(folder="russian"), 92.5, "310131"), None)
        with self.assertRaises(KeyError):  # What TMDB did not answer changes nothing.
            settle((witch, File(92.5, "310131")), client=Tmdb("310131"))[witch.content_id]

    def test_the_film_that_the_server_names_is_right_when_only_that_one_goes_with_the_file(self):
        control, home = movie("Control", "2024", "1505647"), movie("Come Back Home", "2022", "1030173")
        control = control._replace(details=dict(control.details, adult=True))
        alive, cinderella = movie("Alive", "2020", "614696"), movie("Cinderella", "2021", "877600")
        icon, thala = movie("Icon", "2022", "610349"), movie("Thala", "2026", "1446069", "malayalam")
        for title, minutes, own, wanted in (
                (control, 84.4, "1145490", "1145490"), (control, 86.4, "1145490", None), (control, 84.4, None, None),
                (home, 102.3, "973211", "973211"),  # Its original name is another one.
                (home._replace(name="Come Home"), 102.3, "973211", None),
                # Two years apart, but the file is not the known one of the title's year.
                (alive, 91.4, "492414", "492414"), (alive, 95.4, "492414", None),
                (alive._replace(year="2021"), 91.4, "492414", None), (alive._replace(year=None), 91.4, "492414", "492414"),
                (cinderella, 112.5, "593910", "593910"),
                # A Tamil film in its folder can be another cut.
                (cinderella._replace(folder="tamil"), 112.5, "593910", None),
                # One that hardly anybody knows must be from the year of the title, or in the language of its folder.
                (icon, 107.6, "808746", None), (icon._replace(year="2021"), 107.6, "808746", "808746"),
                (thala, 107.3, "1676040", "1676040"), (thala._replace(folder="south"), 107.3, "1676040", "1676040"),
                (thala._replace(folder="english"), 107.3, "1676040", None)):
            found = settle((title, File(minutes, own))).get(title.content_id, {})
            self.assertEqual(found.get("tmdbId"), wanted, (title.name, title.year, title.folder, minutes, own))
        with self.assertRaises(KeyError):  # What TMDB did not answer changes nothing.
            settle((home, File(102.3, "973211")), client=Tmdb("Come Back Home"))[home.content_id]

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

    def test_the_title_with_the_same_file_can_have_a_name_that_stands_within_this_one(self):
        doomsday = movie("Avengers: Doomsday", "2024", "1003596", added="2024-08-31T00:00:00Z")._replace(
            title="EN - Avengers: Doomsday (2024)")
        strange = movie("Doctor Strange", "2016", "284052", added="2022-04-24T00:00:00Z")._replace(title="AL - Doctor Strange (2016)")
        killer = movie("The Killer", "2023", "800158", "tamil")._replace(title="The Killer (2023) (Tamil)")
        sheep = movie("Shaun the Sheep: The Flight Before Christmas", "2021", "785545")._replace(
            title="Shaun.the.Sheep.The.Flight.Before.Christmas.2021")
        for title, minutes, other, length, film, called in (
                # Doomsday came out years after the server got the file, so the length needn't be the very same.
                (doomsday, 108.9, movie("Doomsday", "2008", "13460"), 109.0, "13460", "EN - Doomsday (2008)"),
                (strange, 149.5, movie("DOCTOR", None, "673692", "tamil"), 149.5, "673692", "AL - Doctor (2021)"),
                (sheep, 138.6, movie("Flight", "2012", "87502"), 138.6, "87502", "Flight (2012)"),
                # The other name can also go on where this one ends.
                (killer, 95.4, movie("The Killer - Mission: Save the Girl", "2022", "938008"), 95.4, "938008",
                 "The Killer - Mission: Save the Girl (2022) (Tamil)")):
            found = settle((title, minutes), (other._replace(content_id="server_2:movie:0"), length))
            self.assertEqual([*found], [title.content_id], called)
            details = found[title.content_id]
            # What the server sends with the name of the other film, its picture for one, goes too.
            self.assertEqual((details["tmdbId"], details["title"], details["rejectedIdentity"]), (film, called, True))

    def test_while_its_lookup_waits_a_title_goes_by_the_film_that_the_server_names(self):
        waiting = movie("Avengers: Doomsday", "2024", None, added="2024-08-31T00:00:00Z")._replace(
            title="EN - Avengers: Doomsday (2024)")
        party = movie("The Invitation Party", "2016", None)
        doomsday, invitation = movie("Doomsday", "2008", "13460"), movie("The Invitation", "2015", "633548")
        for title, file, other, length, client, wanted in (
                (waiting, File(108.9, "1003596"), doomsday, 109.0, Tmdb(), ("13460", "EN - Doomsday (2008)")),
                # Without that film nothing says that the name is wrong, and it is right when the film is as long as the file.
                (waiting, File(108.9, None), doomsday, 109.0, Tmdb(), (None, None)),
                (waiting, File(108.9, "999"), doomsday, 109.0, Tmdb(), (None, None)),
                (waiting, File(108.9, "1003596"), doomsday, 109.0, Tmdb("1003596"), (None, None)),
                (party, File(100.1, "306947"), invitation, 100.1, Tmdb(), (None, None))):
            details = settle((title, file), (other._replace(content_id="server_2:movie:0"), length), client=client).get(
                title.content_id, {})
            self.assertEqual((details.get("tmdbId"), details.get("title")), wanted, (title.name, file, client.silent))

    def test_a_name_within_another_proves_nothing_without_the_very_same_file(self):
        strange, doctor = movie("Doctor Strange", "2016", "284052"), movie("Doctor", "2021", "673692", "tamil")
        self.assertEqual(self.found(strange, 149.5, (doctor, 149.5)), "673692")
        for title, minutes, *others in (
                (strange, 149.5, (doctor, 149.6)),
                (strange, 115.8, (doctor._replace(details=dict(doctor.details, runtimeMinutes=116)), 115.8)),
                # That film came out after the server got the file.
                (strange._replace(added="2020-12-10T00:00:00Z"), 149.5, (doctor, 149.5)),
                # Either of two names can be meant.
                (movie("Flight of the Doctor", "2016", "284052"), 144.0, (doctor, 144.0), (movie("Flight", "2012", "87502"), 144.0)),
                # Every other name goes on like this one, and a name can begin with the same word.
                (movie("Oggy and the Cockroaches: The Movie", "2013", "205048"), 95.4, (movie("The Movie", None, "938008"), 95.4)),
                (movie("The Killer", "2023", "800158"), 95.4, (movie("The Killer Girl", "2022", "938008"), 95.4)),
                # Nobody knows the other film, and it was no new one.
                (movie("Robbie Williams: What We Did Last Summer - Live at Knebworth", "2003", "81570", added="2023-11-24T00:00:00Z"),
                 76.0, (movie("Live", "2023", "808960"), 76.0)),
                # TMDB doesn't know how long the film runs that the title shows, so nothing speaks against it ...
                (movie("Ishq My Religion", "2019", "626905", "tamil"), 132.8, (movie("Ishq", "2017", "603340", "tamil"), 132.8))):
            self.assertIsNone(self.found(title, minutes, *others), title.name)
        # ... but for a French one in a Tamil folder.
        self.assertEqual(self.found(movie("Mon fils Malik", "2021", "796185", "tamil"), 161.2,
                                    (movie("Malik", "2021", "553604", "tamil"), 161.2)), "553604")

    def test_a_name_within_another_needs_more_when_the_file_is_nearly_as_long_as_the_film_that_is_shown(self):
        dream, trend = movie("Dream House", "2011", "69668"), movie("Love on Trend", "2021", "790963")
        house, love = movie("House", "1986", "11415"), movie("Love", "2021", "754612", "malayalam")
        villain = movie("The Villain", "1979", "163907")
        for title, minutes, other, wanted in (
                # It runs for 92 minutes, and TMDB says 84. The other film is from another time.
                (dream, 91.9, house, None),
                (dream, 91.9, house._replace(details=dict(house.details, releaseDate="2012-03-09")), "11415"),
                (movie("Christmas in Palm Springs", "2014", "358876"), 90.0, movie("Palm Springs", "2020", "587792"), None),
                # That film was not a year old when the server got the file.
                (villain, 97.2, movie("Villain", "2020", "660549"), None),
                (villain._replace(added="2020-12-10T00:00:00Z"), 97.2, movie("Villain", "2020", "660549"), "660549"),
                # Hardly anybody knows this film, and its language is at home in other folders. A longer name says more.
                (movie("The Art of Love", "2022", "951446"), 113.9, movie("Art of Love", "2021", "892120"), "892120"),
                (trend, 91.5, love, None), (trend._replace(folder="malayalam"), 91.5, love, "754612"),
                (trend, 91.5, love._replace(details=dict(love.details, voteCount=100)), "754612"),
                (movie("The Stay", "2021", "803861"), 82.3, movie("Stay", "2021", "805102"), "805102"),
                # An Indian film goes before one from elsewhere in an Indian folder.
                (movie("Black Panther", "2018", "284054", "hindi"), 124.5, movie("Black", "2005", "31977", "hindi"), "31977")):
            self.assertEqual(self.found(title, minutes, (other, minutes)), wanted, (title.name, title.folder))

    def test_a_shorter_file_can_hold_the_film_that_is_shown(self):
        ring = movie("With This Ring", "2015", "321160")
        for title, minutes, *others, wanted in (
                # Copies run for 137 to 140 minutes, and for 134 with 25 pictures a second. TMDB says 145.
                (movie("Baaghi 2", "2018", "496316", "hindi"), 134.6, movie("Baaghi", "2016", "391629", "hindi"), "391629"),
                # The American cut. The other film is hardly known and is there by chance.
                (movie("Fist of the North Star", "1995", "26300"), 88.3, movie("The North Star", "2016", "387308"), "387308"),
                (movie("The Drowning", "2016", "420260"), 81.3, movie("Drowning", "2019", "641229"), "641229"),
                (ring, 87.7, "412695")):
            beside = [(other, minutes) for other in others]
            self.assertIsNone(self.found(title, minutes, *beside), title.name)
            # Another file of the film is as long as TMDB says. So this one holds something else.
            whole = title, float(FILMS[title.details["tmdbId"]][3])
            self.assertEqual(self.found(title, minutes, whole, *beside), wanted, title.name)

    def test_a_longer_file_holds_another_film(self):
        """Even one that nobody knows and that is from another year."""
        for name, year, shown, minutes, wanted in (
                ("Prodigy", "2017", "446827", 110.7, "525821"), ("Bad Hombres", "2019", "638979", 102.0, "749291")):
            self.assertEqual(self.found(movie(name, year, shown), minutes), wanted, name)

    def test_a_film_from_after_the_day_of_the_file_goes_when_it_is_far_shorter_or_longer(self):
        for name, shown, minutes, added, is_wrong in (
                ("Jungle Cruise", "451048", 89.9, "2020-12-11", True), ("Jungle Cruise", "451048", 89.9, "2021-07-15", False),
                ("Jungle Cruise", "451048", 118.0, "2020-12-11", False), ("Jungle Cruise", "451048", None, "2020-12-11", False),
                # A copy of it was on the internet months before.
                ("Saving Bikini Bottom", "831815", 82.2, "2024-01-23", False),
                # Hardly anybody knows this one, and TMDB has the day of a cinema.
                ("RajaBheema", "553699", 103.2, "2022-07-13", False)):
            title = movie(name, None, shown, added=f"{added}T00:00:00Z")
            refused = wrong.refuse([title, movie("Seven", None, None, at="server_1:movie:2")], {title.content_id: File(minutes, None)})
            self.assertEqual([(content_id, details["tmdbId"], details["rejectedIdentity"]) for content_id, details in refused.items()],
                             [(title.content_id, None, True)] if is_wrong else [], (name, minutes, added))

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
        # But our lookup can take such a film for a known one with the same name.
        title = movie("The Invitation", "2015", "633548")
        title = title._replace(details=dict(title.details, adult=True))
        self.assertEqual([settle((title, File(100.1, own))).get(title.content_id, {}).get("tmdbId") for own in ("306947", None)],
                         ["306947", None])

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
    def test_the_files_that_can_tell_most_are_measured_first_and_of_these_the_newest(self):
        indian = [dict(published(f"server_3:movie:9{n}", f"TM - Known {n}", "807", "7"), originalLanguage="ta") for n in range(20)]
        self.assertEqual(wrong.worth_asking([
            published("server_1:movie:1", "Parasite (2004)", "291545"),
            published("server_1:movie:2", "The Hunt (2020)", "514847", added="2026-05-01T00:00:00Z"),
            published("server_2:movie:3", "Parasite - 2019", "496243"),
            published("server_2:movie:4", "The Hunt - 2012", "103663"),
            published("server_2:movie:5", "Se7en (1995)", "807"),  # Everybody shows the same film.
            published("server_3:movie:6", "EN - Se7en (1995)", "807"),
            published("server_3:movie:7", "EN - Parasite", None),  # Its file is measured anyway.
            published("server_3:movie:8", "TM - Black", "356626", "7"), *indian,
            # The film came out after the server got the file, so another one is in it, or a copy from the internet.
            published("server_3:movie:10", "EN - Avengers: Doomsday (2024)", "1003596", added="2024-08-31T00:00:00Z"),
            published("server_3:movie:11", "AR - Doomsday (2008)", "13460", added="2024-11-14T00:00:00Z"),
            dict(published("server_3:movie:12", "AR - Doomsday (2008)", "13460"), adult=True)]),
            {"server_1": ["2", "1"], "server_2": ["3", "4", "5"],
             "server_3": ["11", "10", "8", "6", *(f"9{n}" for n in range(20))]})


class Builder(Tmdb):
    """The client of the builder, for titles of which the films are known by ID."""
    token = api_key = ""
    max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

    def __init__(self, shown):
        super().__init__()
        self.shown, self.stats = shown, {"requests": 0}

    def reset_elapsed_budget(self, _seconds):
        pass

    def enrich(self, item, _kind):
        return details(self.shown[item["id"]])

    def close(self):
        pass


def groups_of(titles, added="1788480000"):
    """The list of a server with these titles, by ID."""
    return [{"serverId": "server_1", "kind": "movie", "prepared": {
        "normalized": [{"id": identifier, "contentId": f"server_1:movie:{identifier}", "title": title, "tmdbId": None,
                        "releaseDate": None, "category": {"id": "1", "name": "ENGLISH | FHD 2026"},
                        "artwork": {"posterUrl": None}} for identifier, title in titles.items()],
        "raw_rows": {identifier: {"added": added} for identifier in titles}, "details": {}, "corrections": {}}}]


def prefetch(groups, shown, files):
    ready = app._prefetch_metadata(groups, Builder(shown), 1, None, None, file_film_requests=9, files=files,
                                   client_factory=lambda *_args, **_options: Builder(shown), session_factory=lambda *_args: Builder(shown))
    return {row["id"]: ready.enrich(row, "movie") for row in groups[0]["prepared"]["normalized"]}


class BuilderTests(unittest.TestCase):
    def test_the_builder_measures_the_file_and_shows_its_film(self):
        titles = {"7": "The Odyssey (2026) (English)", "8": "The Reckoning (2021)"}
        groups = groups_of(titles)
        last = [published("server_1:movie:7", titles["7"], "1368337"), published("server_1:movie:8", titles["8"], "587130"),
                published("server_1:movie:9", "The Odyssey (2026)", "1698863")]
        config = vod.ServerConfig("server_1", "http://panel.example", "customer", "s3cret")
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(app, "published_titles", side_effect=lambda *_args: iter(last)), \
                patch.object(vod, "_request_panel_json_once", return_value={"info": {"duration_secs": 5160, "bitrate": 1500}}) as asked:
            (Path(directory) / "index.json").write_text("{}", encoding="utf-8")
            files = app._read_files(groups, {"server_1": config}, Path(directory), Path(directory), 1, "2026-12-26T00:00:00Z")
        # The film that is the only one of its name comes last.
        self.assertEqual([call.kwargs["item_id"] for call in asked.call_args_list], ["7", "8"])
        found = prefetch(groups, {"7": "1368337", "8": "587130"}, files)
        self.assertEqual([details["tmdbId"] for details in found.values()], ["1698863", "587130"])

    def test_the_title_that_a_file_gave_a_movie_is_its_name_for_the_other_steps_too(self):
        titles = {"1": "EN - Avengers: Doomsday (2024)", "2": "AR - Doomsday (2008)", "3": "FR - Avengers: Doomsday (2024)",
                  "4": "NL - Doomsday (2008)", "5": "EN - Jungle Cruise (2021)", "6": "The Dig (2021)"}
        shown = {"1": "1003596", "2": "13460", "3": None, "4": None, "5": "451048", "6": "532865"}
        lengths = {"1": 108.9, "2": 109.0, "5": 89.9, "6": 97.3}
        found = prefetch(groups_of(titles, added="1604880000"), shown, {
            f"server_1:movie:{identifier}": File(minutes, None) for identifier, minutes in lengths.items()})
        self.assertEqual({identifier: (details["tmdbId"], details.get("title")) for identifier, details in found.items()}, {
            "1": ("13460", "EN - Doomsday (2008)"), "2": ("13460", None),
            # A copy without details takes those of the title that is called like it now.
            "3": (None, None), "4": ("13460", None),
            # The film came out half a year later, and no step gives it back. Nor does one here, but an older film has
            # the name and the length.
            "5": (None, None), "6": ("519316", None)})

    def test_a_movie_that_takes_its_film_from_a_copy_is_compared_too(self):
        titles = {"1": "EN - Avengers: Doomsday (2024)", "2": "AR - Doomsday (2008)", "3": "FR - Avengers: Doomsday (2024)"}
        # The lookup of the first one waits, and nobody could read the file of the last one.
        found = prefetch(groups_of(titles, added="1725062400"), {"1": None, "2": "13460", "3": "1003596"}, {
            "server_1:movie:1": File(108.9, None), "server_1:movie:2": File(109.0, None)})
        self.assertEqual({identifier: (details["tmdbId"], details.get("title")) for identifier, details in found.items()}, {
            "1": ("13460", "EN - Doomsday (2008)"), "2": ("13460", None), "3": ("1003596", None)})


if __name__ == "__main__":
    unittest.main()
