"""Which film a movie is, by the length of its file."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1] / "scripts")]
import build_skytvplayer_catalog as app  # noqa: E402
import build_vod_catalogs as vod  # noqa: E402
import vod_file_lengths as lengths  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession  # noqa: E402
from vod_file_lengths import File, KnownFiles, Title  # noqa: E402

# ID: title, original title, first release, minutes, votes, language. All of them stand in TMDB like this.
FILMS = {
    "157547": ("Oculus", "Oculus", "2014-04-11", 104, 3392, "en"),
    "250001": ("Oculus", "Oculus", "2013-01-01", 14, 10, "nl"),
    "250002": ("The Final Mission", "The Final Mission", "2018-05-01", 18, 0, "en"),
    "250003": ("Cat Burglar", "Cat Burglar", "2022-02-22", 12, 38, "en"),
    "250004": ("Star", "Star", "2001-06-15", 9, 330, "en"),
    "36557": ("Casino Royale", "Casino Royale", "2006-11-14", 144, 12412, "en"),
    "12208": ("Casino Royale", "Casino Royale", "1967-04-13", 131, 895, "en"),
    "250005": ("Casino Royale", "Casino Royale", "2015-01-01", 2, 0, "en"),
    "383560": ("Tunnel", "터널", "2016-08-10", 126, 683, "ko"),
    "250006": ("TUNNEL", "TUNNEL", "2025-01-01", 32, 0, "en"),
    "197537": ("Commando - A One Man Army", "Commando - A One Man Army", "2013-04-11", 119, 68, "hi"),
    "250007": ("Commando", "Commando", "2013-01-01", 1, 1, "en"),
    "300001": ("Krishna", "Krishna", "1996-05-17", None, 9, "hi"),
    "300002": ("Krishna", "கிருஷ்ணா", "1996-11-10", 134, 1, "ta"),
    "300003": ("Lover", "லவ்வர்", "2024-02-09", 145, 21, "ta"),
    "300004": ("Bhoy", "ভয়", "2023-06-01", 104, 3, "bn"),
    "300005": ("99", "99", "2019-05-01", None, 3, "kn"),
    "300006": ("99", "99", "2009-05-15", 141, 27, "hi"),
    "300007": ("Samara Simham", "Samara Simham", None, 116, 0, "en"),
    "300008": ("Escort Girl", "Эскортница", "2023-11-30", 90, 16, "ru"),
    "300009": ("The Escort", "The Escort", "2015-07-23", 88, 477, "en"),
    "300010": ("Rebirth", "Rebirth", "2020-07-01", 100, 4, "en"),
    "300011": ("Rebirth", "Rebirth", "2020-02-01", 99, 5, "en"),
    "139026": ("Pulp", "Pulp", "2013-03-04", 94, 2, "en"),
    "253332": ("Pulp: a Film About Life, Death & Supermarkets", "Pulp: a Film About Life, Death & Supermarkets",
               "2014-06-07", 90, 42, "en"),
    "118913": ("First Time", "第一次", "2012-06-08", 102, 24, "zh"),
    "300012": ("First Time", "First Time", "1983-01-01", 95, 2, "en"),
    "1109939": ("UFC 288: Sterling vs. Cejudo", "UFC 288: Sterling vs. Cejudo", "2023-05-06", 3, 1, "en"),
    "654170": ("The Painter and the Thief", "Kunstneren og tyven", "2020-09-05", 102, 73, "no"),
    "191436": ("The Painter and the Thief", "The Painter and the Thief", "2013-11-07", 21, 5, "en"),
    "512364": ("Sidelined", "Sidelined", "2018-04-20", 40, 1, "en"),
    "497896": ("Sidelined", "Sidelined", "2017-09-25", 85, 13, "en"),
}
POSTER = "https://image.tmdb.org/t/p/w500"
PICTURES = {"250002": ("/mission.jpg", "/mission-fr.jpg")}  # The first one comes with the details.
# What one server wrote itself about "PL - KONOPACKA - WALKA O ZLOTO (2023) POLSKI".
KONOPACKA = "Opowieść o pierwszej polskiej złotej medalistce olimpijskiej Halinie Konopackiej."


def details(identifier):
    if identifier is None:
        return tmdb._empty(None, "no_match")
    _title, original, released, minutes, votes, language = FILMS[identifier]
    return dict(tmdb._empty(identifier, "matched_search"), originalTitle=original, releaseDate=released,
                runtimeMinutes=minutes, voteCount=votes, originalLanguage=language,
                posterUrl=f"{POSTER}{PICTURES[identifier][0]}" if identifier in PICTURES else None)


class Tmdb:
    """TMDB as the client gives it; [silent] are the names and IDs for which it has no request left."""

    def __init__(self, *silent):
        self.silent, self.asked = silent, []

    def film(self, identifier):
        self.asked.append(identifier)
        return None if identifier in self.silent else {"details": details(identifier)} if identifier in FILMS else {}

    def has_poster(self, _kind, identifier, picture):
        self.asked.append((identifier, picture))
        return None if picture in self.silent else picture in PICTURES.get(identifier, ())

    def films_called(self, name, year):
        self.asked.append((name, year))
        return None if name in self.silent else [
            [identifier, title, original, released or "", votes]
            for identifier, (title, original, released, _minutes, votes, _language) in FILMS.items()
            if name.casefold() in title.casefold()]


def movie(name, year, minutes, shown=None, given=None, folder="ENGLISH", added="2026-01-01T00:00:00Z", at="server_1:movie:1"):
    return Title(at, folder, name, year, details(shown), None, added, File(minutes, given) if minutes or given else None)


def folder(name, *languages):
    """Twenty identified films of these languages."""
    return [Title(f"server_1:movie:{name}{n}", name, f"Known {n}", "2020", dict(
        details("157547"), originalLanguage=languages[n % len(languages)])) for n in range(20)]


class ReadTests(unittest.TestCase):
    def test_a_length_counts_when_the_provider_opened_the_file(self):
        for info, wanted in (
                ({"duration_secs": 6240, "bitrate": 1500, "tmdb_id": 157547}, File(104.0, "157547")),
                ({"duration": "01:44:30", "video": {"width": 1920}, "tmdb_id": "0"}, File(104.5, None)),
                ({"duration_secs": 6240, "bitrate": 0, "video": []}, File(None, None)),  # TMDB's own running time
                ({"duration_secs": 98, "bitrate": 1500}, File(None, None)),  # Minutes where seconds belong
                ({"duration_secs": 98, "duration": "01:38:06", "bitrate": 1500}, File(98.1, None)),
                ({"duration_secs": 6240, "duration": "00:00:00", "bitrate": 1500}, File(104.0, None)),
                ({"duration_secs": "nan", "duration": "soon", "bitrate": "1500", "tmdb_id": "tt12"}, File(None, None)),
                ([], File(None, None))):
            self.assertEqual(lengths.read({"info": info}), wanted)
        self.assertEqual(lengths.read(None), File(None, None))

    def test_a_description_counts_when_the_provider_wrote_it(self):
        for info, wanted in (
                ({"plot": KONOPACKA}, KONOPACKA), ({"tmdb_id": 0, "plot": "", "description": f" {KONOPACKA}\n"}, KONOPACKA),
                # Beside an ID stands TMDB's, and "TG - Blink" had one of a dying superhero.
                ({"tmdb_id": 1284412, "plot": KONOPACKA}, None), ({"tmdb": "tt0081505", "plot": KONOPACKA}, None),
                ({"plot": f"{KONOPACKA} www.example.org"}, None), ({"plot": f"{KONOPACKA} Subscribe: @films"}, None), ({}, None),
                # "AF - Liberian Woman Season 2" has a piece of an article about money.
                ({"plot": "ewer and younger investors, are likely to be more concerned"}, None)):
            self.assertEqual(lengths.read({"info": info}).text, wanted, info)

    def test_wrong_details_are_asked_for_before_missing_ones_and_new_movies_before_old_ones(self):
        def item(identifier, match, minutes=None, added="2026-01-01", adult=False):
            return {"id": identifier, "metadataMatch": match, "runtimeMinutes": minutes, "addedAt": added, "adult": adult}
        self.assertEqual(lengths.worth_asking([
            item("old", "no_match", added="2021-01-01"), item("new", "unavailable", adult=None), item("undated", "no_match", added=None),
            item("film", "matched_id", 104), item("no length", "matched_id"), item("adult", "no_match", adult=True),
            item("reviewed", "reviewed_correction"), item("short", "matched_search", 14, "2020-01-01"),
            item("new short", "matched_id", 39)]), ["new short", "short", "new", "old", "undated"])


class AskTests(unittest.TestCase):
    def ask(self, answers, wanted, seconds=60, workers=2):
        def answer(_session, _config, action, *, item_id, **_limits):
            self.assertEqual(action, "get_vod_info")
            if answers.get(item_id) is None:
                raise vod.CatalogBuildError("refused")
            return {"info": {"duration_secs": 60 * answers[item_id], "bitrate": 1}}
        with patch.object(vod, "_request_panel_json_once", side_effect=answer) as asked:
            files = lengths.ask(None, wanted, seconds=seconds, workers=workers)
        return {identifier: file.minutes for identifier, file in files.items()}, asked.call_count

    def test_a_movie_the_provider_does_not_know_has_said_nothing(self):
        self.assertEqual(self.ask({"1": 90, "2": None, "3": 100}, ["1", "2", "3"]), ({"1": 90, "2": None, "3": 100}, 3))

    def test_a_provider_that_answers_nobody_is_left_alone_and_every_movie_waits(self):
        files, requests = self.ask({}, [str(n) for n in range(100)])
        self.assertEqual(files, {})
        self.assertLess(requests, lengths.REFUSALS + 2)

    def test_a_description_never_names_the_provider(self):
        config = vod.ServerConfig("server_1", "http://panel.example:8080", "customer-1", "s3cret-word", ("edge.example",))
        for word, wanted in (("Halina", True), ("Panel.Example", False), ("edge.example", False), ("customer-1", False),
                             ("s3cret-word", False)):
            with patch.object(vod, "_request_panel_json_once", return_value={"info": {"plot": f"{KONOPACKA} {word}", "bitrate": 1,
                                                                                    "duration_secs": 5400}}):
                file = lengths.ask(config, ["1"], seconds=60, workers=1)["1"]
            self.assertEqual(file, File(90.0, None, f"{KONOPACKA} {word}" if wanted else None))

    def test_no_request_starts_when_the_time_is_over(self):
        self.assertEqual(self.ask({"1": 90}, ["1"], seconds=lengths.LAST_REQUEST_SECONDS - 1), ({}, 0))
        self.assertEqual(self.ask({"1": 90}, []), ({}, 0))


class KnownFileTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "file-lengths" / "server_1.json"

    def test_what_a_file_said_is_kept_as_long_as_the_title_is_the_same(self):
        known = KnownFiles(self.path, {"1": "Oculus (2013)", "2": "Rail (2024)", "3": "Sting (2024)"}, "2026-12-01")
        self.assertEqual(known.waiting(["3", "1", "2", "gone"]), ["3", "1", "2"])
        known.add({"1": File(104.0, None), "2": File(None, None)})
        known = KnownFiles(self.path, {"1": "Oculus (2013)", "2": "Rail (2024)", "3": "Sting (2024)"}, "2026-12-07")
        self.assertEqual(known.files(), {"1": File(104.0, None), "2": File(None, None)})
        self.assertEqual(known.waiting(["3", "1", "2"]), ["3"])
        # A file that said nothing is asked again after a week, behind those that were never asked for,
        # and a number can go to another movie.
        known = KnownFiles(self.path, {"1": "Another (2026)", "2": "Rail (2024)"}, "2026-12-08")
        self.assertEqual(known.waiting(["2", "1"]), ["1", "2"])
        self.assertEqual(known.files(), {"2": File(None, None)})

    def test_a_movie_that_was_only_read_in_part_is_asked_again_and_keeps_what_it_said(self):
        titles = {"1": "Rail (2024)", "2": "Sting (2024)", "3": "Oculus (2013)", "4": "NL - Black Water (2017)"}
        KnownFiles(self.path, titles, "2026-12-25").add({
            "1": File(104.0, None), "2": File(95.0, "157547"), "4": File(None, "979953")})
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        for entry in saved["movies"].values():
            entry.pop()  # No description was kept until then, and a length only when the seconds were right.
        self.path.write_text(json.dumps(saved), encoding="utf-8")
        known = KnownFiles(self.path, titles, "2026-12-26")
        self.assertEqual(known.files(), {"1": File(104.0, None), "2": File(95.0, "157547"), "4": File(None, "979953")})
        self.assertEqual(known.waiting(["1", "2", "3", "4"]), ["3", "1", "4"])
        known.add({"1": File(None, None, KONOPACKA), "2": File(96.0, None, KONOPACKA), "4": File(104.6, "979953")})
        known = KnownFiles(self.path, titles, "2026-12-27")
        self.assertEqual(known.files(), {"1": File(104.0, None, KONOPACKA), "2": File(96.0, "157547"), "4": File(104.6, "979953")})
        self.assertEqual(known.waiting(["1", "2", "4"]), [])

    def test_a_description_has_to_say_more_than_the_title(self):
        told = {"PL - KONOPACKA - WALKA O ZLOTO (2023) POLSKI": KONOPACKA,
                "AF - Karma Is A Gangster (2020)": "A bitter Alex seeks revenge after spending ten years in jail."}
        silent = {"PL - PRZYGODY ROSZPUNKI (2019)": "Kolejne przygody Roszpunki",
                  "PL - ZABÓJSTWO JFK - NOWE FAKTY (2021) DOKUMENT": "Nowe fakty dotyczące zabójstwa JFK.",
                  "AF - Le Prix De Mon Reve (2021)": "LE PRIX DE MON RÊVE : FILM CAMEROUNAIS DU REALISATEUR GHISLAIN",
                  "AR - المحݣور": "فيلم مغربي - المحݣور | La Délaissée (2025) وتشويق بجودة"}
        race = "Drivers, managers and team owners live life in the fast lane during one cutthroat season of racing."
        silent.update((f"EN - Formula 1 2024 Round {n:02} Race (2024)", race) for n in range(1, 5))
        known = KnownFiles(self.path, {title: title for title in {**told, **silent}}, "2026-12-26")
        known.add({title: File(None, None, text) for title, text in {**told, **silent}.items()})
        self.assertEqual({title: file.text for title, file in known.files().items() if file.text}, told)
        copies = {f"PL - KONOPACKA (2023) {quality}": KONOPACKA for quality in ("HD", "FHD", "4K")}
        known = KnownFiles(self.path, {title: title for title in copies}, "2026-12-26")
        known.add({title: File(None, None, text) for title, text in copies.items()})
        self.assertEqual({title: file.text for title, file in known.files().items()}, copies)

    def test_a_broken_file_is_read_again(self):
        self.path.parent.mkdir()
        mark = KnownFiles(self.path, {"1": "Rail"}, "2026-12-01")._mark("1")
        for saved in ("", "[]", '{"movies":[]}', json.dumps({"movies": {"1": [mark, "soon", 90, None]}}),
                      json.dumps({"movies": {"1": [mark, "2026-12-01", 9, None]}}),
                      json.dumps({"movies": {"1": [mark, "2026-12-01", 90, "../1"]}}),
                      json.dumps({"movies": {"1": [mark, "2026-12-01", 90, None, 7]}})):
            self.path.write_text(saved, encoding="utf-8")
            self.assertEqual(KnownFiles(self.path, {"1": "Rail"}, "2026-12-01").files(), {}, saved)


class SettleTests(unittest.TestCase):
    def found(self, title, *others, client=None):
        """The film that a title takes: "" when it only loses its details, None when nothing changes."""
        settled = lengths.settle([title, *others], client or Tmdb()).get(title.content_id)
        return settled and (settled["tmdbId"] or "")

    def test_a_long_file_is_not_the_short_film_of_that_name(self):
        self.assertEqual(self.found(movie("Oculus", "2013", 104.0, "250001")), "157547")
        self.assertEqual(self.found(movie("Commando", "2013", 124.6, "250007")), "197537")  # With its subtitle
        self.assertEqual(self.found(movie("The Final Mission", "2018", 85.2, "250002")), "")
        self.assertEqual(self.found(movie("Sidelined", "2018", 86.1, "512364")), "497896")  # Up to 40 minutes are short.
        for minutes in (59, None):  # Too little to tell
            self.assertIsNone(self.found(movie("Oculus", "2013", minutes, "250001")))

    def test_a_known_short_with_a_name_of_its_own_stays_when_no_film_fits(self):
        self.assertIsNone(self.found(movie("Cat Burglar", "2022", 76.6, "250003")))  # Its file holds every ending.
        self.assertEqual(self.found(movie("Star", "2001", 167.1, "250004")), "")

    def test_a_long_name_says_enough(self):
        self.assertIsNone(self.found(movie("UFC 288: Sterling vs. Cejudo", "2023", 204.1, "1109939")))  # No other has it.
        self.assertEqual(self.found(movie("The Painter and the Thief", "2013", 106.8, "191436")), "654170")
        self.assertEqual(self.found(movie("The Painter and the Thief", "2013", 140, "191436")), "")

    def test_the_provider_s_picture_goes_with_its_wrong_film_only(self):
        client = Tmdb("/unanswered.jpg")

        def refused(given=None, picture=None):
            title = movie("The Final Mission", "2018", 85.2, "250002", given)._replace(picture=picture)
            return lengths.settle([title], client)[title.content_id]["rejectedIdentity"]
        self.assertEqual([refused("250002"), refused()], [True, False])
        # Many servers send no ID, and their picture would bring the short film back.
        self.assertEqual([refused(picture=picture) for picture in (
            "/mission.jpg", "/mission-fr.jpg", "/another.jpg", "/unanswered.jpg")], [True, True, False, False])
        # The first picture of a film is known without a question.
        self.assertNotIn(("250002", "/mission.jpg"), client.asked)

    def test_a_movie_without_details_takes_the_film_of_its_length(self):
        self.assertEqual(self.found(movie("Lover", "2024", 144.5)), "300003")
        self.assertIsNone(self.found(movie("Lover", "2024", 120)))
        self.assertIsNone(self.found(movie("Rebirth", "2020", 99.3)))  # Two fit,
        self.assertEqual(self.found(movie("Rebirth", "2020", 99.3, given="300010")), "300010")  # and the provider knows which.
        # The other film of that year may be as long: TMDB does not say.
        self.assertIsNone(self.found(movie("Krishna", "1996", 135)))
        self.assertEqual(self.found(movie("Samara Simham", "1999", 115.9)), "300007")  # TMDB has no date.
        self.assertEqual(self.found(movie("Pulp", "2014", 93.8)), "139026")
        self.assertIsNone(self.found(movie("Pulp", "2014", 95.8)))  # Two votes, another year, not to the minute
        self.assertEqual(self.found(movie("Pulp", "2014", 95.8), *folder("ENGLISH", "en")), "139026")
        self.assertEqual(self.found(movie("Pulp", "2014", 89.8)), "253332")  # To the minute, with its subtitle.

    def test_a_name_without_a_year_is_enough_for_the_only_film_that_has_it(self):
        self.assertEqual(self.found(movie("Escort Girl", None, 90), *folder("ENGLISH", "te")), "300008")
        self.assertIsNone(self.found(movie("First Time", None, 100.8), *folder("ENGLISH", "te")))
        self.assertEqual(self.found(movie("First Time", None, 100.8), *folder("ENGLISH", "zh")), "118913")

    def test_the_provider_s_own_film_counts_under_another_name_when_its_length_fits(self):
        self.assertEqual(self.found(movie("The Escort", "2023", 90, given="300008")), "300008")
        self.assertIsNone(self.found(movie("The Escort", "2023", 110, given="300008")))
        # Without a running time the name and the year must be right.
        self.assertEqual(self.found(movie("99", "2019", 141.6, given="300005")), "300005")
        self.assertIsNone(self.found(movie("99 Songs", "2019", 130, given="300005")))
        self.assertIsNone(self.found(movie("The Escort", "2023", 110, given="999999")))  # TMDB deleted it.

    def test_a_film_of_another_year_must_be_exactly_as_long(self):
        self.assertEqual(self.found(movie("Casino Royale", "2015", 144.6, "250005"), *folder("ENGLISH", "en")), "36557")
        self.assertEqual(self.found(movie("Casino Royale", "2015", 146, "250005"), *folder("ENGLISH", "en")), "")
        # and in a language of its category, and out when the server got the movie.
        self.assertEqual(self.found(movie("Tunnel", "2025", 126, "250006"), *folder("ENGLISH", "te")), "")
        bangla = folder("BANGLA", "bn")
        self.assertEqual(self.found(movie("Bhoy", "2011", 103.4, folder="BANGLA"), *bangla), "300004")
        self.assertIsNone(self.found(movie("Bhoy", "2011", 103.4, folder="BANGLA", added="2021-05-01T00:00:00Z"), *bangla))

    def test_one_of_many_films_with_a_name_is_as_long_by_chance(self):
        for others, wanted in ((6, "36557"), (7, "")):
            more = {str(n): ("Casino Royale", "Casino Royale", f"19{n}-01-01", 20, 0, "en") for n in range(50, 49 + others)}
            with patch.dict(FILMS, more):
                self.assertEqual(self.found(movie("Casino Royale", "2015", 144.6, "250005"), *folder("ENGLISH", "en")), wanted)

    def test_copies_whose_file_nobody_could_read_follow(self):
        def copy(n, shown, **options):
            return movie("Oculus", "2013", None, shown, folder="VOD", at=f"server_2:movie:{n}", **options)
        others = [copy(1, "250001"), copy(2, "157547"), copy(3, "250001")._replace(year="2015")]
        settled = lengths.settle([movie("Oculus", "2013", 104.0, "250001"), *others], Tmdb())
        self.assertEqual({key: value["tmdbId"] for key, value in settled.items()},
                         {"server_1:movie:1": "157547", "server_2:movie:1": "157547"})
        # A film that few know belongs to the languages of a category.
        first = movie("Bhoy", "2023", 104.0, "250002", folder="BANGLA")
        second = first._replace(content_id="server_3:movie:1", folder="GERMANY", file=None)
        settled = lengths.settle([first, second, *folder("GERMANY", "de"), *folder("BANGLA", "bn")], Tmdb())
        self.assertEqual([settled[title.content_id]["tmdbId"] for title in (first, second)], ["300004", None])

    def test_what_tmdb_did_not_answer_changes_nothing(self):
        for silent in ("Oculus", "157547"):
            self.assertIsNone(self.found(movie("Oculus", "2013", 104.0, "250001"), client=Tmdb(silent)))

    def test_the_provider_s_right_film_needs_no_search(self):
        client = Tmdb()
        self.found(movie("Rebirth", "2020", 99.3, given="300010"), client=client)
        self.assertEqual(client.asked, ["300010"])


class ClientTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        def client(*responses, **options):
            session = FakeSession(*responses)
            made = tmdb.TmdbClient(Path(directory.name), token="x" * 40, session=session, now=lambda: 1_798_000_000, **options)
            self.addCleanup(made.close)
            return made, session
        self.client = client

    @staticmethod
    def page(*rows):
        return FakeResponse({"total_pages": 1, "results": [dict(zip(
            ("id", "title", "original_title", "release_date", "vote_count"), row)) for row in rows]})

    def test_a_name_is_searched_in_its_year_and_in_all_years(self):
        client, session = self.client(self.page((250001, "Oculus", "Oculus", "2013-01-01", 10)),
                                      self.page((157547, "Oculus", "Oculus", "2014-04-11", 3392), (250001, "Oculus", "Oculus", "2013-01-01", 10),
                                                (7, "Oculus", "Oculus", "", 0)))
        found = client.films_called("Oculus", "2013")
        self.assertEqual([(film[0], film[3]) for film in found], [("250001", "2013-01-01"), ("157547", "2014-04-11"), ("7", "")])
        self.assertEqual([call[1]["params"].get("primary_release_year") for call in session.calls], ["2013", None])
        self.assertEqual(self.client()[0].films_called("Oculus", "2013"), found)  # Without another request.
        self.assertIsNone(self.client(max_requests=0)[0].films_called("Sting", "2024"))
        client, session = self.client(self.page())
        self.assertEqual((client.films_called("Uru", None), len(session.calls)), ([], 1))

    def test_half_a_search_is_none(self):
        self.assertIsNone(self.client(self.page(), max_requests=1)[0].films_called("Oculus", "2013"))

    def test_a_film_that_tmdb_deleted_is_not_asked_for_again(self):
        self.assertEqual(self.client(FakeResponse({}, status=404))[0].film("102"), {})
        self.assertEqual(self.client(max_requests=0)[0].film("102"), {})
        self.assertIsNone(self.client(max_requests=0)[0].film("103"))


class BuilderTests(unittest.TestCase):
    def test_the_builder_reads_the_files_and_shows_the_film(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__()
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, _item, _kind):
                return details("250001")

            def close(self):
                pass

        rows = [{"id": "7", "contentId": "server_1:movie:7", "title": "Oculus (2013)", "tmdbId": None, "releaseDate": None,
                 "category": {"id": "1", "name": "HORROR MOVIES"}, "artwork": {"posterUrl": None}}]
        groups = [{"serverId": "server_1", "kind": "movie", "prepared": {
            "normalized": rows, "raw_rows": {"7": {"added": "1590000000"}}, "details": {}, "corrections": {}}}]
        published = [{"id": "7", "contentId": "server_1:movie:7", "title": "Oculus (2013)", "tmdbId": "250001",
                      "metadataMatch": "matched_search", "runtimeMinutes": 14, "addedAt": None}]

        def films(last_publish):
            client = Client()
            files = app._read_files(groups, {"server_1": vod.ServerConfig("server_1", "http://panel.example", "customer", "s3cret")},
                                    Path(directory), last_publish, 2, "2026-12-26T00:00:00Z")
            ready = app._prefetch_metadata(groups, client, 1, None, None, file_film_requests=9, files=files,
                                           client_factory=Client, session_factory=lambda *_args: Client())
            self.assertEqual(ready.server_texts, {"server_1:movie:7": KONOPACKA} if files else {})
            return ready.enrich(rows[0], "movie")["tmdbId"]

        answer = {"info": {"duration_secs": 6240, "bitrate": 1500, "plot": KONOPACKA}}
        with tempfile.TemporaryDirectory() as directory, patch.object(app, "published_titles", side_effect=lambda *_args: iter(published)), \
                patch.object(vod, "_request_panel_json_once", return_value=answer) as asked:
            self.assertEqual(films(None), "250001")
            (Path(directory) / "index.json").write_text("{}", encoding="utf-8")
            self.assertEqual(films(Path(directory)), "157547")
            # The lookup finds the short film every day, and what its file said is still known.
            self.assertEqual((films(None), asked.call_count), ("157547", 1))

    def test_no_copy_brings_a_short_film_back(self):
        class Client(Tmdb):
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_options):
                super().__init__()
                self.stats = {"requests": 0}

            def reset_elapsed_budget(self, _seconds):
                pass

            def enrich(self, item, _kind):
                # The lookup of the first title has no answer today, so nobody knows what it showed before.
                return tmdb._empty(None, "unavailable") if item["id"] == "1" else details("250002")

            def close(self):
                pass

        rows = [{"id": str(n), "contentId": f"server_1:movie:{n}", "title": title, "tmdbId": None, "releaseDate": None,
                 "category": {"id": "1", "name": "WAR MOVIES"}, "artwork": {"posterUrl": f"{POSTER}/mission.jpg"}}
                for n, title in ((1, "The Final Mission (2018)"), (2, "TG - The Final Mission (2018)"), (3, "The Final Mission (2017)"))]
        groups = [{"serverId": "server_1", "kind": "movie", "prepared": {
            "normalized": rows, "raw_rows": {row["id"]: {} for row in rows}, "details": {}, "corrections": {}}}]
        # Nobody could read the file of the second one. The third one has another year and is another title.
        for minutes, wanted in ((85.2, [None, None, "250002"]), (18.4, ["250002"] * 3)):
            ready = app._prefetch_metadata(
                groups, Client(), 1, None, None, file_film_requests=9, files={"server_1:movie:1": File(minutes, None)},
                client_factory=Client, session_factory=lambda *_args: Client())
            self.assertEqual([ready.enrich(row, "movie")["tmdbId"] for row in rows], wanted, minutes)

    def test_a_movie_that_nobody_knows_shows_what_its_server_wrote(self):
        found = {"1": {"matchStatus": "no_match"}, "2": {"matchStatus": "matched_search", "tmdbId": "157547"},
                 "3": {"matchStatus": "no_match", "rejectedIdentity": True}, "4": {"matchStatus": "no_match"}, "5": {"matchStatus": "no_match"}}

        class Client:
            def enrich(self, item, _kind):
                return found[item["id"]]

        client = app._PrefetchedMetadata({}, None, server_texts={f"server_3:movie:{n}": KONOPACKA for n in (1, 2, 3, 4)})
        client.enrich = Client().enrich
        rows = [{"stream_id": n, "name": f"PL - KONOPACKA {n} (2023)", "category_id": "1", "plot": "In the list." if n == 4 else ""}
                for n in (1, 2, 3, 4, 5)]
        source = {"get_vod_categories": [{"category_id": "1", "category_name": "VOD - POLSKIE FILMY [PL]"}], "get_vod_streams": rows}
        items = app.make_items("server_3", "movie", source, {"items": {}}, client, "2026-12-26T00:00:00Z")
        self.assertEqual({item["id"]: item["overview"] for item in items},
                         {"1": KONOPACKA, "2": None, "3": None, "4": "In the list.", "5": None})


if __name__ == "__main__":
    unittest.main()
