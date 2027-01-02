"""Titles without the marks that a guide source's own software leaves in them."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_epg_streaming as builder
from epg_catalog_stream import stream_catalog_and_programmes_once
from epg_programme_details import parse_details_json
from programme_text import Words, plain, words

if __package__:
    from .test_build_epg_streaming import _xmltv_time
else:
    from test_build_epg_streaming import _xmltv_time

NOW = 1_800_000_000
STORY = "Дивата Аляска S1 E1 Със завръщането на светлината на Аляска ѝ предстои голяма промяна."


class PlainTextTests(unittest.TestCase):
    def test_escapes_become_the_signs_they_stand_for(self):
        for source, text in (
            (r"Nitnem \u0026 Asa Di Vaar - LIVE", "Nitnem & Asa Di Vaar - LIVE"),
            (r"Canal substituído por TV WA \u2013 135", "Canal substituído por TV WA – 135"),
            (r"Good \ud83d\ude00", "Good \U0001f600"),
            (r"PL Тойм №16 (2026\/27)", "PL Тойм №16 (2026/27)"),
            (r"Chương trình tiếng K\'Ho", "Chương trình tiếng K'Ho"),
            (r'Operacija \"Joj!\" - Probajte', 'Operacija "Joj!" - Probajte'),
        ):
            with self.subTest(source=source):
                self.assertEqual(plain(source), text)
        self.assertEqual(plain(r"Pizzeria\n\nInclusion").split(), ["Pizzeria", "Inclusion"])
        self.assertEqual(plain(r"\tKerst in Magix").strip(), "Kerst in Magix")

    def test_a_quotation_that_the_source_cut_off_is_closed(self):
        self.assertEqual(plain('Barbie w \\"Dziadku do Orzechów\\'), 'Barbie w "Dziadku do Orzechów"')
        self.assertEqual(plain(r'\"Gwiazdka na plebanii'), '"Gwiazdka na plebanii"')

    def test_ordinary_text_stays_as_it_is(self):
        for text in ("Law & Order", 'The 6" Pizza', "Pupcakes\\Stink or Swim", r"Elu\nor", "", "20/20"):
            with self.subTest(text=text):
                self.assertEqual(plain(text), text)


class TitleTests(unittest.TestCase):
    def test_an_episode_number_in_front_leaves_the_title(self):
        self.assertEqual(words("S2E3 - Udhëtim me shije"), Words("Udhëtim me shije", "", "", "S2 E3"))
        self.assertEqual(words("S0E187 - Për Tim Bir").episode, "E187")           # the source knows no season
        self.assertEqual(words("S6E0 - Big Brother VIP", "", "x").episode, "S6")
        self.assertEqual(words("S02 E04", "Duell der Gartenprofis, Staffel 2"),
                         Words("Duell der Gartenprofis, Staffel 2", "", "", "S2 E4"))
        self.assertEqual(words("S02 E04").title, "S02 E04")                        # nothing else is known

    def test_a_story_in_the_title_becomes_the_description(self):
        found = words(STORY)
        self.assertEqual((found.title, found.episode), ("Дивата Аляска", "S1 E1"))
        self.assertTrue(found.description.startswith("Със завръщането"))
        self.assertEqual(words(STORY, "", "Own story.").title, STORY)

    def test_an_age_that_the_source_does_not_know_is_no_part_of_the_title(self):
        """Australia's listings write the age limit behind a title, and "(?)" where they have none."""
        self.assertEqual(words("News Live (?)", "", "x"), Words("News Live", "", "x", ""))
        for title in ("(?)", "Who Am I?", "What Is It (?) Really"):
            self.assertEqual(words(title).title, title)

    def test_other_titles_stay_as_they_are(self):
        for title in ("Feral - S2 Ep08 - Deer", "Sunīte Blūija S01E06", "S Club 7", "S4C Newyddion", "24",
                      "...And Justice for All", "The Jeffersons S8 E13 - Blazing Jeffersons"):
            with self.subTest(title=title):
                self.assertEqual(words(title), Words(title, "", "", ""))
        self.assertEqual(words("..programmes start at 7.00pm").title, "Programmes start at 7.00pm")


class ReaderTests(unittest.TestCase):
    def test_both_readers_give_the_plain_words(self):
        source = f'''<tv><channel id="Alpha.al"><display-name>Alpha</display-name></channel>
          <programme channel="Alpha.al" start="{_xmltv_time(NOW)}" stop="{_xmltv_time(NOW + 3600)}">
            <title>S1E3 - Love \\u0026 Translation</title><desc>Two \\"friends\\".</desc></programme></tv>'''
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "source.xml"
            path.write_text(source, encoding="utf-8")
            connection = builder.create_database(Path(temporary) / "direct.sqlite3")
            try:
                builder.ingest_xmltv_source(connection=connection, path=path, source_key="epgshare01",
                                            wanted_ids={"Alpha.al"}, window_start=NOW)
                direct = connection.execute("SELECT title, description, details_json FROM programmes").fetchone()
            finally:
                connection.close()
            found = []
            stream_catalog_and_programmes_once(
                path=path, fixed_wanted_ids=("Alpha.al",), select_provisional_ids=lambda _catalog: (),
                window_start=NOW, now_epoch=NOW, programme_sink=found.append, minimum_unique_channels=1)
        for title, description, details in (direct, (found[0].title, found[0].description, found[0].details_json)):
            self.assertEqual((title, description), ("Love & Translation", 'Two "friends".'))
            self.assertEqual(parse_details_json(details)["episode"], [{"system": "onscreen", "value": "S1 E3"}])


if __name__ == "__main__":
    unittest.main()
