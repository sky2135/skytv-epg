"""The names of movies, shows and episodes in the layouts of many providers."""
from __future__ import annotations

import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import title_reading
from title_reading import Habits, Place, read

MOVIES = {
    # as it is written: name, year, labels
    "Dune": ("Dune", None, ()),
    "Dune (2021)": ("Dune", "2021", ()),
    "Dune 2021": ("Dune", "2021", ()),
    "Dune - 2021": ("Dune", "2021", ()),
    "Dune [2021] [EN]": ("Dune", "2021", ("EN",)),
    "(2021) Dune": ("Dune", "2021", ()),
    "2021 - Dune": ("Dune", "2021", ()),
    "EN - Dune (2021)": ("Dune", "2021", ("EN",)),
    "EN ★ Dune - 2021": ("Dune", "2021", ("EN",)),
    "|EN| Dune (2021)": ("Dune", "2021", ("EN",)),
    "┃EN┃ Dune 2021": ("Dune", "2021", ("EN",)),
    "▎EN▎Dune (2021)": ("Dune", "2021", ("EN",)),
    "EN • Dune (2021)": ("Dune", "2021", ("EN",)),
    "[EN] Dune 2021": ("Dune", "2021", ("EN",)),
    "EN: Dune (2021)": ("Dune", "2021", ("EN",)),
    "🇬🇧 Dune (2021)": ("Dune", "2021", ("GB",)),
    "Dune | 2021 | English | 1080p": ("Dune", "2021", ("English", "1080p")),
    "4K-EN - Dune (2021)": ("Dune", "2021", ("EN", "4K")),
    "DE-[4K] - Dune (2021)": ("Dune", "2021", ("DE", "4K")),
    "D+ - Dune (2021) [4K]": ("Dune", "2021", ("D+", "4K")),
    "4K-AMZ - Dune (2021)": ("Dune", "2021", ("4K-AMZ",)),
    "VOD: Dune (2021) (EN AUDIO)": ("Dune", "2021", ("VOD", "EN AUDIO")),
    "014. Dune (2021)": ("Dune", "2021", ()),
    "Dune (2021) ᵁᴴᴰ": ("Dune", "2021", ("UHD",)),
    "Dune (2021) ⭐ 7.4": ("Dune", "2021", ("7.4",)),
    "Dune (Hindi) (2021)": ("Dune", "2021", ("Hindi",)),
    "Dune (GR-SUB 2021)": ("Dune", "2021", ("GR-SUB",)),
    "Dune (2021 4K": ("Dune", "2021", ("4K",)),
    "Dune Hindi Dubbed (2021)": ("Dune", "2021", ("Hindi Dubbed",)),
    "AR - Detective Conan: The Scarlet Bullet Dubbed (2021)": ("Detective Conan: The Scarlet Bullet", "2021", ("AR", "Dubbed")),
    "Duna Dublado": ("Duna", None, ("Dublado",)),
    "AR - HDCAM فيلم كثيب (2021)": ("كثيب", "2021", ("AR", "HDCAM")),
    "AR - (2021) مسرحية كثيب": ("كثيب", "2021", ("AR",)),
    "Dune 2021 Kannada Film 2021 (2021)": ("Dune", "2021", ("Kannada Film",)),
    "Dune - With English Subtitles (2021)": ("Dune", "2021", ("With English Subtitles",)),
    "Dune (2021) BGAUDiO": ("Dune", "2021", ("BG AUDiO",)),
    "Dune ENG 1080p": ("Dune", None, ("1080p", "ENG")),
    "فيلم كثيب (2021) مترجم": ("كثيب", "2021", ("مترجم",)),
    "Der.Pate.1972.1080p.BluRay.x264-GRP.mkv": ("Der Pate", "1972", ("1080p BluRay x264",)),
    "Der.Pate.1972.German.DL.1080p.BluRay": ("Der Pate", "1972", ("German", "DL", "1080p BluRay")),
    "Blade.Runner.2049.2017.PL.1080p.WEB-DL": ("Blade Runner 2049", "2017", ("PL", "1080p WEB-DL")),
    "the_godfather_1972": ("the godfather", "1972", ()),
    "Godfather, The (1972)": ("The Godfather", "1972", ()),
    "Pel\u00c3\u00adculas (2021)": ("Películas", "2021", ()),
    "Tom &amp; Jerry (2021)": ("Tom & Jerry", "2021", ()),
    # A name that looks like a label, a year or a number.
    "IT (2017)": ("IT", "2017", ()),
    "PK - 2014": ("PK", "2014", ()),
    "1917 (2019)": ("1917", "2019", ()),
    "1917": ("1917", None, ()),
    "2012 (2009)": ("2012", "2009", ()),
    "1984 1984": ("1984", "1984", ()),
    "180 2026": ("180", "2026", ()),
    "300 (2006)": ("300", "2006", ()),
    "Blade Runner 2049 (2017)": ("Blade Runner 2049", "2017", ()),
    "Alien³ (1992)": ("Alien3", "1992", ()),
    "Se7en (1995)": ("Se7en", "1995", ()),
    "S(e)oul (2020)": ("S(e)oul", "2020", ()),
    "Rebel Moon - Part One (2023)": ("Rebel Moon - Part One", "2023", ()),
    "Mission: Impossible (1996)": ("Mission: Impossible", "1996", ()),
    "IT: Chapter Two (2019)": ("IT: Chapter Two", "2019", ()),
    "Episode 4 (1999)": ("Episode 4", "1999", ()),
    "S.W.A.T. (2003)": ("S.W.A.T.", "2003", ()),
    "CLAUDIO (2019)": ("CLAUDIO", "2019", ()),
    "TS Élan (2019)": ("TS Élan", "2019", ()),
    "Mylène Farmer: 2019 - Le Film (2019)": ("Mylène Farmer: 2019 - Le Film", "2019", ()),
    "Lektor": ("Lektor", None, ()),
    "Bring Me a Skin for Dancing in 2024": ("Bring Me a Skin for Dancing in 2024", None, ()),
    "Le Parrain (The Godfather) (1972)": ("Le Parrain", "1972", ()),
    "Spy x Family Code: White (2023)": ("Spy x Family Code: White", "2023", ()),
}
EPISODES = {
    "Dark S01E02": ("Dark", None, Place(1, 2), ()),
    "Dark S1 Ep2": ("Dark", None, Place(1, 2), ()),
    "Dark S01 - E02": ("Dark", None, Place(1, 2), ()),
    "Dark Dub S01E02": ("Dark", None, Place(1, 2), ("Dub",)),
    "Dark T01E02": ("Dark", None, Place(1, 2), ()),
    "Dark 1x02": ("Dark", None, Place(1, 2), ()),
    "Dark (S01E02)": ("Dark", None, Place(1, 2), ()),
    "DE - Dark (2017) S01 E02": ("Dark", "2017", Place(1, 2), ("DE",)),
    "DE ★ Dark S01E02 FHD": ("Dark", None, Place(1, 2), ("DE", "FHD")),
    "Dark (2017) - S01.E02 (DE)": ("Dark", "2017", Place(1, 2), ("DE",)),
    "Dark S01E02-E03": ("Dark", None, Place(1, 2, 3), ()),
    "Dark S01E02-03": ("Dark", None, Place(1, 2, 3), ()),
    "Dark Season 1 Episode 2": ("Dark", None, Place(1, 2), ()),
    "Dark Staffel 1 Folge 2": ("Dark", None, Place(1, 2), ()),
    "Dark Saison 1 Épisode 2": ("Dark", None, Place(1, 2), ()),
    "Dark Temporada 1 Capitulo 2": ("Dark", None, Place(1, 2), ()),
    "Kurtlar Vadisi 1. Sezon 2. Bölüm": ("Kurtlar Vadisi", None, Place(1, 2), ()),
    "Тьма 1 сезон 2 серия": ("Тьма", None, Place(1, 2), ()),
    "مسلسل الظلام الموسم 1 الحلقة 2": ("الظلام", None, Place(1, 2), ()),
    "黑暗 第1季第2集": ("黑暗", None, Place(1, 2), ()),
    "Dark.S01E02.German.1080p.WEB.x264": ("Dark", None, Place(1, 2), ("German", "1080p WEB x264")),
    "Dark Folge 5": ("Dark", None, Place(None, 5), ()),
    "Dark EP 05": ("Dark", None, Place(None, 5), ()),
}
SHOWS = {
    "Dark": ("Dark", None, Place(), ()),
    "Dark (TV Series 2017-2020)": ("Dark", "2017", Place(), ()),
    "Dark (2017-)": ("Dark", "2017", Place(), ()),
    "Dark S02": ("Dark", None, Place(2), ()),
    "Dark - Staffel 2": ("Dark", None, Place(2), ()),
    "Dark 2. Sezon": ("Dark", None, Place(2), ()),
    "Dark Complete Season 2": ("Dark", None, Place(2), ()),
    "Dark S01-S03": ("Dark", None, Place(1, None, 3), ()),
    "Dark S02 German 1080p": ("Dark", None, Place(2), ("German", "1080p")),
    "DE - Dark (2017) (US)": ("Dark", "2017", Place(), ("DE", "US")),
    "Dark (Hindi)": ("Dark", None, Place(), ("Hindi",)),
}


def many(layout, count=40, **more):
    """A list of different titles in one layout."""
    return [layout.format(name=f"Film number {number} of many", year=1980 + number % 40, number=number, **more)
            for number in range(1, count + 1)]


class LayoutTests(unittest.TestCase):
    def test_movies(self):
        for title, told in MOVIES.items():
            with self.subTest(title):
                found = read(title, kind="movie")
                self.assertEqual((found.name, found.year, found.labels), told)

    def test_episodes(self):
        for title, told in EPISODES.items():
            with self.subTest(title):
                found = read(title, kind="episode")
                self.assertEqual((found.name, found.year, found.place, found.labels), told)

    def test_whole_shows(self):
        for title, told in SHOWS.items():
            with self.subTest(title):
                found = read(title, kind="series")
                self.assertEqual((found.name, found.year, found.place, found.labels), told)

    def test_the_name_of_an_episode(self):
        for title, show, episode in (("Dark - S01E02 - Lies", "Dark", "Lies"), ("Dark S01E02 Lies [4K]", "Dark", "Lies"),
                                     ("Dark 1x02 Lies and Secrets", "Dark", "Lies and Secrets")):
            with self.subTest(title):
                found = read(title, kind="episode")
                self.assertEqual((found.name, found.behind, found.stands_behind), (show, episode, False))
        for title in ("S01E02 - Lies", "DE - S01E02 - Lies"):
            found = read(title, kind="episode")
            self.assertEqual((found.name, found.place, found.stands_behind), ("Lies", Place(1, 2), True))

    def test_a_movie_has_no_episode(self):
        self.assertEqual(read("Star Wars: Episode 4 (1977)", kind="movie").place, Place())
        self.assertEqual(read("Dark S01E02", kind="movie").place, Place(1, 2))  # whatever the list calls it

    def test_numbers_of_other_databases(self):
        found = read("Dune (2021) {tmdb-438631} [tt1160419]", kind="movie")
        self.assertEqual((found.name, found.year, found.tmdb_id, found.imdb_id), ("Dune", "2021", "438631", "tt1160419"))
        self.assertEqual(read("Dune {tvdb-77}", kind="movie").name, "Dune")

    def test_a_year_to_come_is_part_of_the_name(self):
        self.assertEqual(read("Space (2099)", kind="movie").year, None)

    def test_a_part_of_an_event(self):
        for title in ("UFC 300 (2024) (Main Card)", "WrestleMania 40 (2024) Part 2"):
            self.assertTrue(read(title, kind="movie").is_part, title)
        self.assertFalse(read("Dune: Part Two (2024)", kind="movie").is_part)


class OtherNamesTests(unittest.TestCase):
    """What a title can mean as well, for somebody who knows the works."""

    def others(self, title, habits=title_reading.NO_HABITS):
        return read(title, habits, kind="movie").others

    def test_second_readings(self):
        for title, other in (
                ("IT: Chapter Two (2019)", None), ("Wonder Woman 1984", ("Wonder Woman 1984", None)),
                ("Wonder Woman 1984 1080p", ("Wonder Woman 1984", None)),
                ("Le Parrain (The Godfather) (1972)", ("The Godfather", "1972")),
                ("Name / Autre Nom (1972)", ("Autre Nom", "1972")), ("فيلم هندي (2003)", ("فيلم هندي", "2003")),
                ("FR - Honduras - Vestiges (2024)", ("Honduras Vestiges", "2024")), ("PEEPLI [Live] (2010)", ("PEEPLI Live", "2010")),
                ("PL - LEKTOR (2008)", ("LEKTOR", "2008")), ("3. Gün (2024)", None)):
            with self.subTest(title):
                self.assertEqual(other in self.others(title), other is not None)

    def test_a_second_name_in_brackets(self):
        self.assertEqual(read("Trap (Tuzak) (2017)", kind="series").second, "Tuzak")


class HabitTests(unittest.TestCase):
    """What a list puts in front of or behind many names is a label, known or not."""

    def read(self, title, titles, **options):
        return read(title, Habits(titles, **options), kind="movie")

    def test_a_private_code(self):
        titles = many("QXA - {name} ({year})")
        self.assertEqual(self.read("QXA - Dune (2021)", titles)[:2], ("Dune", "2021"))
        self.assertEqual(read("QXA - Dune (2021)", kind="movie").name, "QXA - Dune")  # Nobody knows it in another list.

    def test_a_word_that_stands_in_front_once_is_a_name(self):
        self.assertEqual(self.read("Alien - Dune (2021)", many("{name} ({year})")).name, "Alien - Dune")

    def test_parts_of_one_event_are_no_label(self):
        events = [f"UFC 300 | {part}" for part in ("Main Card", "Prelims", "Early Prelims", "Weigh-in", *map(str, range(9)))]
        self.assertEqual(self.read("UFC 300 | Main Card", events).name, "UFC 300 Main Card")

    def test_words_with_a_bar(self):
        self.assertEqual(self.read("Kino Polska | Dune (2021)", many("Kino Polska | {name} ({year})")).name, "Dune")

    def test_words_that_look_like_a_name_need_known_works_behind_them(self):
        titles = many("Estrenos - {name} ({year})")
        self.assertEqual(self.read("Estrenos - Dune (2021)", titles).name, "Estrenos - Dune")
        self.assertEqual(self.read("Estrenos - Dune (2021)", titles, is_known=lambda title: "number" in title).name, "Dune")

    def test_codes_with_a_colon(self):
        titles = many("DE: {name} ({year})")
        self.assertEqual(self.read("DE: Dune (2021)", titles).name, "Dune")
        self.assertEqual(self.read("IT: Chapter Two (2019)", many("{name} ({year})")).name, "IT: Chapter Two")

    def test_codes_in_small_letters(self):
        titles = many("PL - {name} ({year})")
        self.assertEqual(self.read("Pl- Dune (2021)", titles).name, "Dune")

    def test_a_label_at_the_end(self):
        titles = many("{name} ({year}) (Studio Nord)")
        self.assertEqual(self.read("Dune (Studio Nord)", titles)[:2], ("Dune", None))
        self.assertEqual(read("Dune (Studio Nord)", kind="movie").second, "Studio Nord")

    def test_words_in_brackets_behind_two_names(self):
        """"(Hum TV)" is no other name of a show. What stands behind one only can be: "Trap (Tuzak)"."""
        titles = ["Bandhan (Hum TV)", "Jaal (Hum TV) (2023)", "EN - Trap (Tuzak)", "DE - Trap (Tuzak) (2017)",
                  "You Are (Not) Alone", "You Can (Not) Redo"]
        readings = [read(title, Habits(titles), kind="series") for title in titles]
        self.assertEqual([reading.second for reading in readings], ["", "", "Tuzak", "Tuzak", "Not", "Not"])
        self.assertEqual((readings[1].name, readings[1].year, readings[1].labels, readings[1].others), ("Jaal", "2023", ("Hum TV",), ()))

    def test_ranks_belong_to_the_label_that_has_them(self):
        titles = [*many("TOP - {number:02}. {name} ({year})"), *many("TR - {name} ({year})")]
        self.assertEqual(self.read("TOP - 05. Dune (2021)", titles).name, "Dune")
        self.assertEqual(self.read("TOP - 12 Angry Men (1957)", titles).name, "12 Angry Men")
        self.assertEqual(self.read("TR - 3. Gün (2024)", titles).name, "3. Gün")

    def test_a_name_that_is_a_label_behind_a_known_code(self):
        titles = [*many("PL - {name} ({year})"), *many("KD - {name}")]
        for title, name, year in (("PL - LEKTOR (2008)", "LEKTOR", "2008"), ("PL - Dual (2022)", "Dual", "2022"),
                                  ("PL - 2.0 (2018)", "2.0", "2018"), ("KD - Japan", "Japan", None),
                                  ("PL (1968) (2018)", "1968", "2018"), ("PL - (1922) (2017)", "1922", "2017")):
            with self.subTest(title):
                self.assertEqual(self.read(title, titles)[:2], (name, year))

    def test_a_name_that_is_a_year_behind_a_known_code(self):
        """But "KA - 2024" can be the film "Ka", so that stays as another reading."""
        titles = [*many("PL - {name} ({year})"), *many("ES - {name} ({year})")]  # "ES: Welcome to Derry" begins with that code, too.
        for title, name, year, other in (
                ("PL - 1923", "1923", None, ("PL", "1923")), ("ES - 1923", "1923", None, ("ES", "1923")),
                ("PL | 1983 [4K]", "1983", None, ("PL", "1983")), ("ES - 1923 (2022)", "1923", "2022", ("ES 1923", "2022")),
                ("ES - Dual (2022)", "Dual", "2022", ("ES Dual", "2022")), ("PL (2014) | 4K", "PL", "2014", None),
                ("PK - 2014", "PK", "2014", None)):
            with self.subTest(title):
                found = self.read(title, titles)
                self.assertEqual((found.name, found.year, next(iter(found.others), None)), (name, year, other))


class OddLineTests(unittest.TestCase):
    def test_every_line_has_a_reading(self):
        for title in ("", " ", "|", "-", "()", "[", "((((", "★★★", "EN -", "- -", "2021", "S01E02", "4K", "&", "\u200b", "\ud800", "1" * 5000):
            for kind in ("movie", "series", "episode", None):
                with self.subTest(title=title[:20], kind=kind):
                    self.assertIsInstance(read(title, kind=kind).name, str)

    def test_no_line_takes_long(self):
        for part in ("Name _.", "(", ") (", "S01 ", "2024 ", "x264 ", "- ", ". ", "第1季", "1. ", "🇬🇧", "a|", "Season ", "&amp;"):
            started = time.process_time()
            read(part * 5000, kind="episode")
            Habits([part * 5000] * 10)
            self.assertLess(time.process_time() - started, 1, part)


if __name__ == "__main__":
    unittest.main()
