"""Israel's channels: the guide names them in Hebrew, lists write them in Latin letters."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import hebrew_names
import provider_list_profile as profile

ISRAEL = (
    "5GOLD.il", "5LIVE.HD.il", "5PLUS.HD.il", "5SPORT.HD.il", "5STARS.il", "animal.planet.il", "Discovery.HD.il",
    "E!.il", "Eurosport.il", "FOOD.NETWORK.HD.il", "GOOD.LIFE+.il", "ONE2.HD.il", "ONE.HD.il", "ZOOM.Toon.il", "בייבי.HD.il", "בית.+.HD.il", "ג’וניור.il", "דוק.il",
    "דיסני.il", "דיסני.ג’וניור.il", "ויוה.וינטג.il", "ויוה.פרימיום.il", "יויו.il", "יורוספורט.1.HD.il",
    "יורוספורט.2.HD.il", "ילדותי.il", "ים.תיכוני.2.il", "ים.תיכוני.+.il", "ים.תיכוני.il", "כאן.11.il",
    "כאן.חינוכית.il", "לוגי.il", "מוזיקה.il.il", "מוסיקה.24.il", "מכאן.il", "נ..ג’יאוגרפיק.WILD.HD.il",
    "ניקלודיאון.שידור.חי.il", "נשיונל.ג’יאוגרפיק.il", "ספורט.5.פלוס.il", "ספורט.5.שידור.חי.il",
    "ערוץ.11.כאן.שידור.חי.il", "ערוץ.12.שידור.חי.il", "ערוץ.14.HD.il", "ערוץ.14.שידור.חי.il", "ערוץ.24.בשידור.חי.il",
    "ערוץ.3.שידור.חי.il", "ערוץ.9.il", "ערוץ.9.שידור.חי.il", "ערוץ.one.שידור.חי.il", "ערוץ.אגו.שידור.חי.il",
    "ערוץ.הדרמות.הטורקיות.2.il", "ערוץ.הדרמות.הטורקיות+.il", "ערוץ.ההיסטוריה.il", "ערוץ.הטיולים.il", "ערוץ.הידברות.il",
    "ערוץ.הילדים.il", "ערוץ.הכנסת.il", "ערוץ.הקולנוע.הישראלי.il", "ערוץ.הריאליטי.il", "ערוץ.ויוה.שידור.חי.il", "קשת.il",
    "רשת.il",
)
CATALOG = profile.GuideCatalog.from_ids((
    *ISRAEL, "Sky.News.HD.uk", "Viva.pl", "Baby.TV.HD.uk", "Channel.12.au", *(f"Swiss.{n}.Regional.ch" for n in range(50))))
# All names of this folder begin with the company that sells the channels.
FOLDER = [(f"IS - YES {name}", "|EU| ISRAEL") for name in (
    "ANIMAL PLANET", "COMEDY", "DISCOVERY", "DOCU", "E!", "EUROSPORT", "FOOD NETWORK", "HISTORY", "LOGI", "ONE",
    "SKY NEWS")]
LEARNED = profile.ListProfile([*FOLDER, ("PL - VIVA", "|EU| POLAND")], CATALOG)


def guide(name: str, category: str = "|EU| ISRAEL") -> str:
    return next(iter(LEARNED.candidates(LEARNED.read(name, category))), "")


class IsraelTests(unittest.TestCase):
    def assertGuides(self, expected: dict[str, str]) -> None:
        for name, epg_id in expected.items():
            with self.subTest(channel=name):
                self.assertEqual(guide(name), epg_id)

    def test_names_that_sound_the_same(self):
        self.assertGuides({
            "IS - KESHET UHD": "קשת.il", "IS - KNESSET": "ערוץ.הכנסת.il", "IS - YES KNESET HD": "ערוץ.הכנסת.il",
            "IS - YAM TICHONI": "ים.תיכוני.il", "Is: YES Yam Tihoni": "ים.תיכוני.il", "IS - HIDABROOT": "ערוץ.הידברות.il",
            "IS - YES MAKAN FHD": "מכאן.il", "IS - YES LOGI": "לוגי.il", "IS - NICKELODEON": "ניקלודיאון.שידור.חי.il",
            "IS - DISNEY JR": "דיסני.ג’וניור.il", "IS - HOT JUNIOR": "ג’וניור.il", "IS - BABY TV": "בייבי.HD.il",
            "IS - NAT GEO UHD": "נשיונל.ג’יאוגרפיק.il", "IS - YES NG WILD FHD": "נ..ג’יאוגרפיק.WILD.HD.il",
            "IS - REALITY CHANNEL": "ערוץ.הריאליטי.il", "IS - EGO": "ערוץ.אגו.שידור.חי.il", "IS - VIVA UHD": "ערוץ.ויוה.שידור.חי.il",
            "IS: Yes Viva Vintage": "ויוה.וינטג.il", "IS - EUROSPORT 2 HD": "יורוספורט.2.HD.il",
        })

    def test_names_that_lists_translate(self):
        self.assertGuides({
            "IS - HOME PLUS": "בית.+.HD.il", "IS - TRAVEL CHANNEL UHD": "ערוץ.הטיולים.il",
            "IS - TURKISH DRAMA 2 FHD": "ערוץ.הדרמות.הטורקיות.2.il", "IS - TURKISH DRAMA PLUS": "ערוץ.הדרמות.הטורקיות+.il",
            "IS - KAN EDU": "כאן.חינוכית.il", "IS - YES ISRAELI CINEMA UHD": "ערוץ.הקולנוע.הישראלי.il",
        })

    def test_public_channels_go_by_their_number_too(self):
        self.assertGuides({
            "IS - CHANNEL 12 UHD": "קשת.il", "IS - KESHET 12 FHD": "קשת.il", "IS - ARUTZ 13 UHD": "רשת.il",
            "IS - YES CHANNEL 13 RESHET FHD": "רשת.il", "IS: Yes Kan11": "כאן.11.il", "IS - CHANNEL 11 UHD": "כאן.11.il",
            "Is: Yes Channel 33 [ Makan TV ]": "מכאן.il", "IS - YES CH 14 HD": "ערוץ.14.HD.il", "IS - CHANNEL 9": "ערוץ.9.il",
            "IS - CHANNEL 24": "מוסיקה.24.il",  # not "ערוץ.24.בשידור.חי", which lists a Spanish channel's programmes
            "IS - YES 3": "",                   # a number alone is no channel: this isn't "ערוץ 3"
        })

    def test_latin_names_go_first_and_words_may_change_places(self):
        self.assertGuides({
            "IS - SPORT 5 PLUS UHD": "5PLUS.HD.il", "IS - YES SPORT 5 UHD": "5SPORT.HD.il", "IS - SPORT LIVE 5": "5LIVE.HD.il",
            "IS - ONE 2 UHD": "ONE2.HD.il", "IS - YES ONE": "ONE.HD.il", "IS - GOOD LIFE": "GOOD.LIFE+.il",
        })

    def test_the_company_in_front_of_a_channel_of_the_whole_world(self):
        self.assertEqual(guide("IS - YES SKY NEWS"), "Sky.News.HD.uk")

    def test_another_channel_with_a_like_name_is_none(self):
        self.assertGuides({
            "IS - EGO TOTAL": "",  # a channel for martial arts beside Ego, closed in 2021
            "IS - YALDUT": "", "IS - CHILDHOOD": "", "IS - VIVA PLUS": "", "IS - YES KIDS": "", "IS - HOP": "",
            "IS - YAM TICHONI 3": "", "IS - SPORT 1": "",
        })

    def test_other_countries_keep_their_own_reading(self):
        self.assertEqual(guide("PL - VIVA", "|EU| POLAND"), "Viva.pl")
        self.assertEqual(guide("PL - KESHET", "|EU| POLAND"), "")


class LetterTests(unittest.TestCase):
    def test_a_word_as_lists_may_write_it(self):
        for word, right, wrong in (
            ("כנסת", ("knesset", "kneset"), ("kansas", "kenset 2")), ("בייבי", ("baby",), ("viva", "bay")),
            ("ילדותי", ("yalduti",), ("yaldut",)), ("הידברות", ("hidabroot", "hidabrut"), ("hidab",)),
            ("ויוה", ("viva",), ("vega",)), ("דיסני", ("disney",), ("dance",)),
        ):
            for name in right:
                self.assertTrue(hebrew_names.fits((name,), (word,)), (word, name))
            for name in wrong:
                self.assertFalse(hebrew_names.fits(tuple(name.split()), (word,)), (word, name))

    def test_a_listing_without_the_note_live_broadcast_is_better(self):
        """Its times are to the minute."""
        self.assertLess(hebrew_names.rank("קשת.il"), hebrew_names.rank("ערוץ.12.שידור.חי.il"))
        self.assertLess(hebrew_names.rank("5PLUS.HD.il"), hebrew_names.rank("ספורט.5.פלוס.il"))


if __name__ == "__main__":
    unittest.main()
