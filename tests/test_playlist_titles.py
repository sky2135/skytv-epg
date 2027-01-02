"""The movies and shows of any playlist, from its lines to the files of the app."""
from __future__ import annotations

from collections import Counter
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_skytvplayer_catalog as app
import playlist
import playlist_titles
from playlist_titles import Item, Spoken, read_playlist, read_server, shown
import title_reading
import title_store
from tests.test_title_search import Tmdb, work
from tests.test_title_store import BEAST, DARK, NOW, StoreTestCase, about, source

SECRET = "http://someone.invalid:8080/{}/my-login/my-password/{}"


def m3u(*lines):
    """(title, folder, kind, number and extension, more attributes) as a playlist."""
    text = "#EXTM3U\n"
    for title, folder, kind, number, *more in lines:
        attributes = "".join(f' {name}="{value}"' for name, value in dict(*more).items())
        text += f'#EXTINF:-1 group-title="{folder}"{attributes},{title}\n{SECRET.format(kind, number)}\n'
    return text.encode()


class ReadingTests(unittest.TestCase):
    """What a list holds: movies, and shows put together from single episodes."""

    def shows(self, *lines):
        return [(show.reading.name, show.folder, [(row["seasonNumber"], row["episodeNumber"], row["title"]) for row in show.episodes])
                for show in read_playlist(m3u(*lines)).shows]

    def test_what_a_line_says_besides_its_name(self):
        listed = read_playlist(m3u(
            ("Dune (2021)", "Some", "live", "1.ts", {"media": "true", "tvg-language": "French;English"}),
            ("Dark S01E01", "Some", "live", "2.ts", {"media": "true", "tvg-language": "German"}), ("A channel", "Some", "live", "3.ts")))
        self.assertEqual([(movie.reading.name, movie.spoken) for movie in listed.movies], [("Dune", "French;English")])
        self.assertEqual([(show.reading.name, show.spoken) for show in listed.shows], [("Dark", "German")])
        self.assertEqual(listed.left_out, {"a channel": 1})

    def test_movies_episodes_and_channels(self):
        listed = read_playlist(m3u(
            ("EN - Dune (2021)", "EN", "movie", "1.mkv"), ("Dark S01E01", "DE", "series", "2.mkv"), ("Dark S01E02", "DE", "series", "3.mkv"),
            ("BBC One", "UK", "live", "4.ts"), ("Alien (1979)", "VOD | English", "x", "5"), ("Alien Channel", "VOD | English", "x", "6"),
            ("Heat (1995)", "X", "x", "7", {"tvg-type": "movie"}), ("Friends S01 E01", "X", "x", "8.mp4")))
        self.assertEqual([(movie.item_id, movie.reading.name, movie.reading.year) for movie in listed.movies],
                         [("1", "Dune", "2021"), ("5", "Alien", "1979"), ("7", "Heat", "1995")])
        self.assertEqual([(show.reading.name, len(show.episodes)) for show in listed.shows], [("Dark", 2), ("Friends", 1)])
        self.assertEqual(listed.left_out, {"a channel": 2})

    def test_all_seasons_are_one_show(self):
        self.assertEqual(self.shows(
            ("DE - Dark S02 E01", "DE", "series", 3), ("DE - Dark S01 E02 - Lies", "DE", "series", 2), ("DE - Dark S01 E01", "DE", "series", 1)),
            [("Dark", "DE", [(2, 1, "Episode 1"), (1, 2, "Lies"), (1, 1, "Episode 1")])])

    def test_copies_are_shows_of_their_own(self):
        self.assertEqual([(name, folder) for name, folder, _episodes in self.shows(
            ("Dark S01E01", "DE", "series", 1), ("Dark S01E01 [4K]", "DE", "series", 2), ("Dark S01E01", "EN", "series", 3),
            ("Dark (1999) S01E01", "EN", "series", 4))], [("Dark", "DE"), ("Dark", "DE"), ("Dark", "EN"), ("Dark", "EN")])

    def test_the_folder_can_be_the_show(self):
        for lines, name in (
                ([("S01 E01", "Dark (2017)", "series", 1), ("S01 E02", "Dark (2017)", "series", 2)], "Dark"),
                ([("EP 01", "[HD] Dark S02", "series", 1), ("EP 02", "[HD] Dark S02", "series", 2)], "Dark"),
                ([("S01E01 - Secrets", "Dark", "series", 1), ("S01E02 - Lies", "Dark", "series", 2), ("S01E03 - Past", "Dark", "series", 3)], "Dark"),
                ([("S01E01 - Dark", "German", "series", 1), ("S01E02 - Dark", "German", "series", 2)], "Dark")):
            with self.subTest(lines[0][0]):
                (found, folder, episodes), = self.shows(*lines)
                self.assertEqual((found, folder, len(episodes)), (name, lines[0][1] if name == "Dark" and lines[0][1] == "German" else "Series", len(lines)))
        self.assertEqual(self.shows(("EP 03", "[HD] Dark S02", "series", 1))[0][2], [(2, 3, "Episode 3")])

    def test_a_list_teaches_its_own_labels(self):
        lines = [(f"QXA - Film number {number} (2001)", "X", "movie", number) for number in range(20)]
        self.assertEqual({movie.reading.name for movie in read_playlist(m3u(*lines)).movies}, {f"Film number {n}" for n in range(20)})

    def test_every_title_has_its_own_id(self):
        listed = read_playlist(m3u(
            ("One (2001)", "X", "movie", "1.mkv"), ("One (2001)", "X", "movie", "1.mkv"), ("Two (2002)", "X", "movie", "1.mkv"),
            ("Three (2003)", "X", "movie", ""), ("Three (2003)", "X", "movie", ""), ("", "X", "movie", "9.mkv")))
        self.assertEqual([movie.reading.name for movie in listed.movies], ["One", "Two", "Three", "Three"])
        self.assertEqual(len({movie.item_id for movie in listed.movies}), 4)
        self.assertEqual(listed.left_out, {"the same stream again": 1, "without a name": 1})

    def test_made_up_ids_do_not_depend_on_the_address(self):
        ids = [[item.item_id for item in (*listed.movies, *listed.shows)] for listed in (read_playlist(m3u(
            ("One (2001)", "X", "movie", ""), ("Dark S01E01", "X", "series", "")).replace(b"my-password", word)) for word in (b"a", b"b"))]
        self.assertEqual(*ids)

    def test_a_long_list_is_read_in_pieces(self):
        lines = [(f"Film number {number} (2001)" if number % 3 else f"Show {number % 7} S01E{number:03}", "X", "movie" if number % 3 else "series", number)
                 for number in range(1, 600)]
        content = m3u(*lines).replace(b"#EXTINF:-1 group-title=\"X\",Film number 200 (2001)\n", b"#EXTINF:-1,Film number 200 (2001)\n#EXTGRP:Y\n\n")
        whole = read_playlist(content)
        for size in (500, 3000, 17_001):
            with mock.patch.object(playlist_titles, "PIECE", size):
                self.assertGreater(len(playlist_titles._cut(content.decode())), 2)
                self.assertEqual(read_playlist(content), whole)
        self.assertEqual(next(movie.folder for movie in whole.movies if movie.item_id == "200"), "Y")

    def test_a_table(self):
        listed = read_playlist("id;title;group\n1;Dune (2021);EN\n2;Dark S01E01;DE\n".encode())
        self.assertEqual([(item.reading.name, item.folder) for item in (*listed.movies, *listed.shows)], [("Dune", "EN"), ("Dark", "DE")])

    def test_answers_of_a_server(self):
        movies = [{"stream_id": 1, "name": "EN - Dune (2021)", "category_id": "5", "stream_icon": "x", "added": "1700000000"},
                  {"stream_id": 1, "name": "Again", "category_id": "5"}, {"name": "No number"}]
        shows = [{"series_id": 9, "name": "Dark S02", "category_id": "6", "cover": "y"}]
        listed = read_server(*(json.dumps(rows).encode() for rows in (
            movies, [{"category_id": "5", "category_name": "EN | Movies"}], shows, [{"category_id": "6", "category_name": "Serien"}])),
            {"9": {"episodes": {"2": [{"id": "77", "episode_num": 1, "season": 2}]}}})
        movie, show = listed.movies[0], listed.shows[0]
        self.assertEqual((movie.item_id, movie.reading.name, movie.folder, movie.facts), ("1", "Dune", "EN | Movies", {"stream_icon": "x", "added": "1700000000"}))
        self.assertEqual((show.reading.name, show.reading.place.season, show.folder, len(show.episodes)), ("Dark", 2, "Serien", 1))
        self.assertEqual(listed.left_out, {"the same number again": 1, "without a name or number": 1})

    def test_lists_without_movies_and_shows(self):
        for content in (m3u(("BBC One", "UK", "live", 1)), b"#EXTM3U\n", b"", b"hello", b"[]", b"\x00\xff" * 50):
            with self.subTest(content[:20]), self.assertRaises(playlist.PlaylistError) as raised:
                read_playlist(content)
            self.assertNotIn("my-", str(raised.exception))

    def test_too_many_titles(self):
        with mock.patch.object(playlist_titles, "MAX_LINES", 2), self.assertRaisesRegex(playlist.PlaylistError, "more than 2"):
            read_playlist(m3u(*((f"Film {number}", "X", "movie", number) for number in range(3))))


class LanguageTests(unittest.TestCase):
    """The languages of a copy, from whatever a list says about them."""

    def languages(self, titles, kind="movie"):
        """``titles``: (title, folder, original language of the work if somebody knows it)."""
        habits = title_reading.Habits([title for title, _folder, _original in titles])
        items = [Item(str(number), title_reading.read(title, habits, kind=kind), folder, found=original and title_store.Found(
            title_store.Work(str(number), "2020", 500, original), "year")) for number, (title, folder, original) in enumerate(titles)]
        spoken = Spoken(items)
        return [spoken.languages(item) for item in items]

    def of(self, title, folder="X", original=None):
        return self.languages([(title, folder, original)])[0]

    def test_words_and_marks_behind_the_name(self):
        for title, languages in (
                ("Jawan (2023) (Hindi)", ["hi"]), ("Jawan (2023) [Hindi] [Tamil]", ["hi", "ta"]), ("Jawan (2023) Hindi + Tamil", ["hi", "ta"]),
                ("Jawan (2023) [HIN+ENG]", ["hi", "en"]), ("Dune (Türkçe Dublaj) (2021)", ["tr"]), ("Dune (2021) (VF)", ["fr"]), ("Dune (2021) (Inglés)", ["en"]),
                ("Dune (2021) [Castellano]", ["es"]), ("Dune (2021) (German)", ["de"]), ("Dune.2021.German.DL.1080p.WEB", ["de"])):
            self.assertEqual(self.of(title), languages, title)

    def test_subtitles_are_not_the_sound(self):
        self.assertEqual(self.of("Parasite (2019) (Korean ENG-SUB)"), ["ko"])
        self.assertEqual(self.of("Inception (2010) Türkçe Altyazılı", original="en"), ["en", "tr"])
        self.assertEqual(self.of("EN - Maharaja - Hindi English Subtitles (2024)", original="ta"), ["hi"])
        self.assertEqual(self.of("EN - A Legend [Chinese] English Subtitles (2024)", original="en"), ["zh"])
        self.assertEqual(self.of("EN - Blackwater English Subs (2023)", original="sv"), ["sv", "en"])

    def test_three_letters_that_no_standard_knows(self):
        self.assertEqual([self.of(f"Dune (2021) [{mark}]") for mark in ("TAG", "ROM", "CAN", "MAL")], [["tl"], ["ro"], [], ["ml"]])

    def test_a_dubbed_copy_has_lost_the_original_sound(self):
        for title, languages in (("GR - Dune (2021)GR-AUDIO", ["el"]), ("GR - Dune (2021) (GR dubbed)", ["el"]), ("BG - Dune (2021) Bg.Audio", ["bg"]),
                                 ("AR - Dune Dubbed (2021)", ["ar"]), ("BG - Dune (2021) BGAUDiO", ["bg"]), ("BG - Dune (2021) Dual-Audio", ["en", "bg"]),
                                 ("PL - Dune (2021) DUBBING + NAPISY", ["en", "pl"]), ("BG - Dune (2021)", ["en", "bg"])):
            self.assertEqual(self.of(title, "LEKTOR / NAPISY" if title.startswith("PL") else "X", "en"), languages, title)

    def test_what_the_list_says_in_an_attribute(self):
        """It goes before the folder, and behind what the title itself says."""
        items = [Item("1", title_reading.read(title), "FILME [DE]", spoken="French;English")
                 for title in ("Dune (2021)", "Dune (2021) [Hindi]", "NL - Dune (2021)")]
        spoken = Spoken(items)
        self.assertEqual([spoken.languages(item) for item in items], [["fr", "en"], ["hi"], ["nl"]])

    def test_a_code_in_front(self):
        for title, original, languages in (("DE - Dune (2021)", "en", ["de"]), ("NL - Dune (2021)", "en", ["en", "nl"]),
                                           ("FR - Amélie (2001)", "fr", ["fr"]), ("4K | DE - Dune (2021)", "en", ["de"]), ("QXA - Dune (2021)", "en", [])):
            self.assertEqual(self.of(title, original=original), languages, title)

    def test_a_list_shows_what_its_codes_mean(self):
        """"TM" is no language's code. Its films are Tamil, and the word begins like the language's name."""
        films = [(f"TM - Film number {number} (2020)", "X", "ta" if number < 40 else None) for number in range(50)]
        self.assertEqual(Counter(map(tuple, self.languages(films))), {("ta",): 50})

    def test_codes_behind_the_names(self):
        films = [(f"Film number {number} (2020) [{code}]", "X", "en") for number in range(40) for code in ("NL", "DE")]
        self.assertEqual(self.languages(films)[:2], [["en", "nl"], ["de"]])

    def test_a_country_behind_a_code_tells_where_a_work_was_made(self):
        films = [(f"FR - Film number {number} (2020) ({country})", "X", language)
                 for number in range(30) for country, language in (("US", "en"), ("DE", "de"))]
        self.assertEqual(self.languages([*films, ("NL - Dark (2017) (DE)", "X", None)])[-1], ["de", "nl"])
        self.assertEqual(Counter(map(tuple, self.languages(films))), {("fr",): 60})

    def test_the_folder(self):
        for folder, original, languages in (("Türkçe Dublaj Filmler", "en", ["tr"]), ("Filme Acțiune", "en", ["en", "ro"]), ("DE ★ FILME", "en", ["de"]),
                                            ("Inglés", "es", ["es", "en"]), ("VOSTFR", "ko", ["ko", "fr"]),
                                            ("Animes", "ja", []), ("Netflix", "en", [])):
            self.assertEqual(self.of("Dune (2021)", folder, original), languages, folder)
        self.assertEqual(self.of("Dune (2021)", "DE | MOVIES", "en"), [])  # The builder reads that one itself.

    def test_what_a_folders_code_is_short_for(self):
        """"MA" is Morocco, but not where the films are Malayalam."""
        films = [(f"Film number {number} (2020)", "MA ★ MOVIES", "ml" if number % 5 else "en") for number in range(60)]
        self.assertEqual(Counter(map(tuple, self.languages(films))), {("ml",): 60})
        self.assertEqual(self.languages([(title, folder, "hi" if original == "ml" else original) for title, folder, original in films])[1], ["hi", "ar"])

    def test_a_folder_of_one_language_tells_it_of_unknown_films(self):
        films = [(f"Film number {number} (2020)", "Kollywood", "ta" if number < 20 else None) for number in range(22)]
        self.assertEqual(self.languages(films)[-1], ["ta"])
        self.assertEqual(self.languages([(title, folder, original and "en") for title, folder, original in films])[-1], [])

    def test_a_list_for_one_country(self):
        folders = "ACCIÓN", "ESTRENOS", "CIENCIA FICCIÓN", "Netflix"
        films = [(f"Film number {number} (2020)", folders[number % 4], "en") for number in range(40)]
        self.assertEqual(Counter(map(tuple, self.languages(films))), {("es",): 40})
        more = self.languages([*films, *(("Some film (2020)", folder, "ja") for folder in ("VOSE", "Anime", "Bollywood", "Inglés"))])[40:]
        self.assertEqual(more, [["ja", "es"], ["ja", "es"], ["es"], ["ja", "en"]])

    def test_a_list_for_three_countries_with_one_taste(self):
        folders = "Akcija", "Domaći filmovi", "Crtani", "Sinhronizovani crtani"
        films = [(f"Film number {number} (2020)", folders[number % 4], "en" if number % 2 else "sr") for number in range(40)]
        self.assertEqual(self.languages(films)[:4], [["sr"], ["en", "sr", "hr", "bs"], ["sr"], ["sr", "hr", "bs"]])

    def test_several_sound_tracks_keep_the_original(self):
        self.assertEqual(self.of("DE - Dune (2021) [Multi Audio]", original="en"), ["en", "de"])


class ShownTests(unittest.TestCase):
    """A title as the builder and the app know it best."""

    def test_titles(self):
        for title, kind, name in (
                ("EN ★ MaXXXine - 2024 [4K]", "movie", "MaXXXine (2024) [4K]"), ("Dune (2021) (Hindi)", "movie", "Dune (2021)"),
                ("Dune (2021) [Multi Audio]", "movie", "Dune (2021) [Multi Audio]"), ("Der.Pate.1972.1080p.BluRay.x264-GRP.mkv", "movie", "Der Pate (1972) [1080p]"),
                ("Leo (2023) HDCAM", "movie", "Leo (2023) [HDCAM]"), ("Trap (Tuzak) (2017)", "series", "Trap (Tuzak) (2017)"),
                ("Dark - Staffel 2", "series", "Dark (Season 2)"), ("Dark S01-S03", "series", "Dark (Season 1-3)"),
                ("Dune (2021) ⭐ 7.4", "movie", "Dune (2021)"), ("UFC 300 (2024) (Main Card)", "movie", "UFC 300 (2024) (Main Card)")):
            self.assertEqual(shown(title_reading.read(title, kind=kind)), name, title)

    def test_a_language_that_is_not_settled_stays(self):
        self.assertEqual(shown(title_reading.read("Dune (2021) (XX)", kind="movie"), False), "Dune (2021) (XX)")
        self.assertEqual(shown(title_reading.read("Dune (2021) [AF]", kind="movie"), False), "Dune (2021) [AF]")


class CommandTests(StoreTestCase):
    """The whole way: a store from our own catalog, a list that nobody has seen, and the files for the app."""

    LIST = m3u(
        ("|DE| Der Pate - 1972 ᵁᴴᴰ", "DE ★ FILME", "movie", "11.mkv", {"tvg-logo": "https://image.tmdb.org/t/p/w600/own.jpg"}),
        ("Godfather, The [1972] English", "Top 500", "movie", "12.mp4", {"tvg-logo": "http://someone.invalid:8080/pictures/12.jpg"}),
        ("Nobody knows this (2001)", "Top 500", "movie", "13.mp4"),
        *((f"|DE| Dark (2017) S01 E0{number}", "DE ★ SERIEN", "series", f"2{number}.mkv") for number in range(1, 6)),
        ("BBC One", "UK", "live", "31.ts"))

    def run_command(self, content, *arguments, environment=None):
        (self.folder / "list.m3u").write_bytes(content)
        printed = io.StringIO()
        with contextlib.redirect_stdout(printed), mock.patch.dict("os.environ", environment or {}, clear=False):
            result = playlist_titles.main(["--list", str(self.folder / "list.m3u"), "--store", str(self.folder / "titles.sqlite3"),
                                           "--out", str(self.folder / "out"), *arguments])
        self.assertEqual(result, 0)
        return printed.getvalue()

    def published(self, folder="out"):
        return {item["title"]: item for item in app.published_titles(self.folder / folder, {playlist_titles.SERVER})}

    def test_from_a_playlist_to_the_files_of_the_app(self):
        self.store()
        printed = self.run_command(self.LIST)
        found = self.published()
        self.assertEqual({title: (item["tmdbId"], item["languages"], item["overview"]) for title, item in found.items()}, {
            "Der Pate (1972) [UHD]": ("238", ["de"], "About The Godfather."),
            "The Godfather (1972)": ("238", ["en"], "About The Godfather."),
            "Nobody knows this (2001)": (None, ["und"], None), "Dark (2017)": ("70", ["de"], "About Dark.")})
        self.assertEqual(len(found["Dark (2017)"]["seasons"][0]["episodes"]) if "seasons" in found["Dark (2017)"] else 5, 5)
        told = json.loads(printed[printed.index("{\n"):])
        self.assertEqual({name: told[name] for name in ("movies", "moviesIdentified", "moviesWithLanguage", "shows", "showsIdentified",
                                                        "episodes", "leftOut", "largestFoldersWithUnknownTitles")},
                         {"movies": 3, "moviesIdentified": 2, "moviesWithLanguage": 2, "shows": 1, "showsIdentified": 1, "episodes": 5,
                          "leftOut": {"a channel": 1}, "largestFoldersWithUnknownTitles": {"Top 500": 1}})

    def test_a_year_that_stands_beside_the_name(self):
        """Two films of one name are known, and two shows."""
        said = {("movie", "1"): BEAST, ("movie", "2"): about(34, "Beast", 1988),
                ("series", "3"): DARK, ("series", "4"): about(71, "Dark", 2001, "de", seasonCount=1, episodeCount=5)}
        own = source([(1, "Beast (2022)", "EN"), (2, "Beast (1988)", "EN")], [(3, "Dark (2017)", "EN", 5), (4, "Dark (2001)", "EN", 5)])
        store = self.store(self.catalog(answers=own, said=said))
        rows = [[{"stream_id": 1, "name": "Beast", "year": "2022"}, {"stream_id": 2, "name": "Beast", "year": 1988}, {"stream_id": 3, "name": "Beast"},
                 {"stream_id": 4, "name": "Beast (1988)", "year": "2022"}, {"stream_id": 5, "name": "Beast", "year": "0"}], [],
                [{"series_id": 1, "name": "Dark", "releaseDate": "2017-12-01"}, {"series_id": 2, "name": "Dark", "release_date": "2001-05-01"},
                 {"series_id": 3, "name": "Dark", "releaseDate": ""}], []]
        listed = read_server(*(json.dumps(row).encode() for row in rows), store=store)
        for kind, items in (("movie", listed.movies), ("series", listed.shows)):
            playlist_titles.identify(items, kind, store)
        self.assertEqual([item.found and item.found.work.tmdb_id for item in (*listed.movies, *listed.shows)],
                         ["32", "34", None, "34", None, "70", "71", None])
        table = read_playlist(b"title;year\nBeast;1988\nBeast;2022\n", store)
        playlist_titles.identify(table.movies, "movie", store)
        self.assertEqual([item.found and item.found.work.tmdb_id for item in table.movies], ["34", "32"])

    def test_nothing_of_the_address_gets_out(self):
        self.store()
        printed = self.run_command(self.LIST)
        files = [path for path in (self.folder / "out").rglob("*") if path.is_file()]
        self.assertGreater(len(files), 3)
        for path in files:
            content = app.vod.gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
            for secret in (b"my-login", b"my-password", b"someone.invalid"):
                self.assertNotIn(secret, content, path.name)
        self.assertNotIn("my-", printed)
        self.assertNotIn("someone", printed)

    def test_the_rest_is_asked_at_tmdb_if_there_is_a_key(self):
        """Nobody is asked about a title for adults: TMDB's search leaves them out."""
        store = self.store()
        tmdb = Tmdb(work(about(99, "Nobody knows this", 2001, "fr")))
        content = self.LIST + m3u(("Somebody knows this (2001)", "XXX ADULTS", "movie", "14.mp4"))
        with contextlib.redirect_stdout(io.StringIO()):
            told = playlist_titles.make(read_playlist(content, store), store, self.folder / "out", tmdb=tmdb, now=NOW)
        self.assertEqual(tmdb.asked, [("Nobody knows this", "2001", "en"), "99"])
        self.assertEqual({name: told[name] for name in ("movies", "moviesIdentified", "moviesFromTmdb", "questionsToTmdb", "withoutAnswer")},
                         {"movies": 4, "moviesIdentified": 3, "moviesFromTmdb": 1, "questionsToTmdb": 2, "withoutAnswer": 0})
        found = self.published()["Nobody knows this (2001)"]
        self.assertEqual((found["language"], found["overview"], found["metadataMatch"]), ("fr", "About Nobody knows this.", "matched_search"))

    def test_the_command_asks_with_the_key_of_the_environment(self):
        self.store()
        with mock.patch.object(playlist_titles.title_search, "Clients", return_value=Tmdb(work(about(99, "Nobody knows this", 2001)))) as clients:
            self.run_command(self.LIST, "--tmdb-cache", str(self.folder), "--tmdb-rate", "30", "--tmdb-minutes", "5",
                             environment={"TMDB_READ_ACCESS_TOKEN": "a token", "TMDB_API_KEY": ""})
        clients.assert_called_once_with(self.folder, "a token", "", per_second=30.0, minutes=5.0)
        self.assertEqual(self.published()["Nobody knows this (2001)"]["tmdbId"], "99")

    def test_adult_titles_are_marked(self):
        """By their folder, and by what the store knows of the work, whatever the folder says."""
        own = self.catalog(said={("movie", "5"): about(33, "A Long and Unusual Name", 2011, adult=True)})
        self.store(own)
        self.run_command(m3u(("A Long and Unusual Name (2011)", "Kids", "movie", 1), ("Something (2012)", "XXX ADULTS", "movie", 2),
                             ("Something else (2013)", "Kids", "movie", 3)))
        self.assertEqual({title: item.get("adult") is True for title, item in self.published().items()},
                         {"A Long and Unusual Name (2011)": True, "Something (2012)": True, "Something else (2013)": False})

    def test_a_list_says_in_many_ways_that_a_title_is_for_adults(self):
        """A label counts where nobody knows the work. "18+" stands on ordinary films as well, and "xXx" is the name of one."""
        known = {("movie", str(number)): about(number, name, year) for number, name, year in (
            (5, "A Long and Unusual Name", 2011), (6, "xXx: State of the Union", 2005))}
        self.store(self.catalog(said=known))
        marked = [("18+ | Unknown one (2014)", "Movies"), ("Unknown two (2014) \U0001f51e", "Movies"), ("Unknown three (2014)", "Взрослые"),
                  ("Erotik | A Long and Unusual Name (2011)", "Movies"), ("Unknown four (2014)", "Movies", {"adult": "1"}),
                  ("Unknown five (2014) Dla Dorosłych", "Movies"), ("Unknown six (2014)", "Movies", {"parent-code": "1234"}),
                  ("Взрослые: Unknown eight (2014)", "Movies"), ("Unknown nine (Adult content)", "Movies")]
        plain = [("A Long and Unusual Name (2011) [18+]", "Movies"), ("xXx - State of the Union (2005)", "Movies"),
                 ("PL - xXx - Następny Poziom (2005)", "Movies"),
                 ("Unknown seven (2014)", "Movies", {"adult": "0", "parent-code": ""})]
        lines = [(title, folder, "movie", number, *more) for number, (title, folder, *more) in enumerate([*marked, *plain], 1)]
        lines += [(f"Night Tales [18+] S01E0{number}", "Night Tales [18+]", "series", 20 + number) for number in (1, 2)]
        self.run_command(m3u(*lines))
        found = {item["title"] for item in self.published().values() if item.get("adult") is True}
        self.assertEqual(found, {"Unknown one (2014)", "Unknown two (2014) (18+)", "Unknown three (2014)", "A Long and Unusual Name (2011)",
                                 "Unknown four (2014)", "Unknown five (2014) (Dla Dorosłych)", "Unknown six (2014)", "Взрослые: Unknown eight (2014)",
                                 "Unknown nine (Adult content)", "Night Tales (18+)"})

    def test_a_result_teaches_the_store(self):
        """What a list adds is known to the next one."""
        store = self.store()
        tmdb = Tmdb(work(about(99, "Nobody knows this", 2001)))
        with contextlib.redirect_stdout(io.StringIO()):
            playlist_titles.make(read_playlist(self.LIST, store), store, self.folder / "out", tmdb=tmdb, now=NOW)
        more = self.store(self.folder / "catalog", self.folder / "out")
        self.assertTrue(more.has("movie", "Nobody knows this"))

    def test_the_command_wants_one_list(self):
        self.store()
        for arguments in ([], ["--list", "a", "--movies", "b"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                playlist_titles.main([*arguments, "--store", str(self.folder / "titles.sqlite3"), "--out", str(self.folder / "out")])


if __name__ == "__main__":
    unittest.main()
