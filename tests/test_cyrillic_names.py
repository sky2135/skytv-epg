from __future__ import annotations

import gzip
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import cyrillic_names
import provider_list_profile as profile
import second_guide_source
from tests import test_kept_listings
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

RUSSIA = (
    "Первый.канал.(Россия).[RU].ua", "Россия.1.[RU].ua", "НТВ.(Россия).[RU].ua", "РЕН.ТВ.HD.[RU].ua",
    "REN.TV.International.[RU].ua", "ТВ-3.Россия.[RU].ua", "ТНТ4.[RU].ua", "Рыжий.[RU].ua", "Мульт.HD.[RU].ua",
    "Карусель.[RU].ua", "Кухня.ТВ.[RU].ua", "Живи!.[RU].ua", "Русский.роман.[RU].ua", "Русский.иллюзион.[RU].ua",
    "Культура.(Россия-К).[RU].ua", "ТВ.Центр.(ТВЦ).[RU].ua", "Матч!.Премьер.[RU].ua", "Матч!.Футбол.1.[RU].ua",
    "Матч!.Футбол.2.[RU].ua", "В.гостях.у.сказки.[RU].ua", "Пятый.канал.[RU].ua", "360°.[RU].ua", "Кино.ТВ.[RU].ua",
    "Дом.кино.[RU].ua", "Дом.кино.Премиум.[RU].ua", "СТС.Kids.[RU].ua",
)
OTHERS = (
    "Беларусь.1.[CIS].ua", "ОНТ.[CIS].ua", "1+1.Україна.ua", "Новий.канал.ua", "Суспільне.Культура.ua",
    "Перший.канал.(Соціальна.країна).ua", "5.канал.ua", "Ротана.[UA-RU].ua", "Ротана.ua",
    "TiJi.Россия.[EU].ua", "viju.History.[EU].ua", "viju+.Megahit.[EU].ua", "Animal.Planet.[EU].ua",
    "Animal.Planet.HD.uk", "Mezzo.[EU].ua", "Kids.ru", "Record.br",
)
CATALOG = (*RUSSIA, *OTHERS, *(f"Swiss.{n}.Regional.ch" for n in range(50)))


def guide(name, category="EUROPE | RUSSIA", rows=()):
    learned = profile.ListProfile([*rows, (name, category)], profile.GuideCatalog.from_ids(CATALOG))
    found = learned.candidates(learned.read(name, category))
    return found[0] if found else ""


def words(text):
    return re.findall(r"[^\W_]+", text.casefold())


class SoundTests(unittest.TestCase):
    def sounds_alike(self, one, other):
        return bool(cyrillic_names.sounds(words(one)) & cyrillic_names.sounds(words(other)))

    def test_one_name_in_the_spellings_that_lists_use(self):
        for name, spellings in {
            "первый канал": "PERVIY KANAL,PERVYJ KANAL,PERVYI KANAL",
            "киносерия": "KINOSERIJA,KINOSERIYA,KINOSERIA",
            "кухня тв": "KUCHNIA TV,KUHNYA TV,KUKHNYA TV",
            "рыжии": "RIJIY,RYZHIY",
            "наше любимое кино": "NASHE LIUBIMOJE KINO,NASHE LYUBIMOE KINO",
            "пятница": "PYATNICA,PYATNITSA",
            "матч боец": "MATCHBOEC,MATCH BOETS",
            "матч футбол 1": "MATCH FOOTBALL 1,MATCH FUTBOL 1",
            "русскии иллюзион": "RUSSKIJILLUZION,RUSSKIY ILLUZION",
            "еврокино": "EVROKINO,EUROKINO",
            # written with letters that only look alike
            "нтв": "HTB,NTV",
            "рен тв": "PEH TB,REN TV",
            "тнт4": "THT4,TNT4",
        }.items():
            for spelling in spellings.split(","):
                with self.subTest(name=name, spelling=spelling):
                    self.assertTrue(self.sounds_alike(spelling, name))

    def test_other_names_sound_different(self):
        for one, other in (("ROSSIYA 1", "россия 24"), ("KINOSVIDANIE", "киносерия"), ("MATCH FOOTBALL 1", "матч футбол 2"),
                           ("STS", "стс love"), ("TNT", "тнт4"), ("MULT", "мультимузыка")):
            with self.subTest(name=one, other=other):
                self.assertFalse(self.sounds_alike(one, other))

    def test_only_long_names_may_differ_by_a_letter(self):
        off = cyrillic_names.one_letter_off
        self.assertTrue(off("piatitkanal", "piatikanal"))
        self.assertTrue(off("gostiahuskazki", "vgostiahuskazki"))
        self.assertFalse(off("kanal1", "kanal2"))
        self.assertFalse(off("matchfutbol1", "matchfutbol2"))
        self.assertFalse(off("matchfutbol", "matchfutbol2"))
        self.assertFalse(off("rusiaone", "rusiaonex"))
        self.assertFalse(off("piatikanal", "piatikanal"))

    def test_channels_under_their_former_names(self):
        for said, name in (("viasat history", "viju history"), ("tv1000 action", "viju tv1000 action"),
                           ("vip megahit", "viju plus megahit"), ("viasat sport", "viju plus sport"),
                           ("rossija k", "культура"), ("tvc", "тв центр"), ("rt", "russia today")):
            with self.subTest(said=said):
                self.assertEqual(" ".join(cyrillic_names.present_name(said.split())), name)
        self.assertEqual(cyrillic_names.present_name(["history"]), ())


class GuideTests(unittest.TestCase):
    """Russian, Belarusian and Ukrainian channels stand in Ukraine's feed, most of them in Cyrillic letters."""

    def test_the_country_behind_the_name(self):
        for epg_id, market in (("Дом.кино.[RU].ua", "ru"), ("Беларусь.1.[CIS].ua", "cis"), ("Новий.канал.ua", "ua"),
                               ("Ротана.[UA-RU].ua", "ua"), ("TiJi.Россия.[EU].ua", "ru"), ("Animal.Planet.[EU].ua", "eu")):
            with self.subTest(epg_id=epg_id):
                self.assertEqual(profile.guide_market(epg_id), market)

    def test_russian_channels_in_latin_letters(self):
        for name, epg_id in (
            ("RUS - PERVIY KANAL HD", "Первый.канал.(Россия).[RU].ua"), ("RUS - ROSSIJA 1 HD", "Россия.1.[RU].ua"),
            ("RUS - HTB", "НТВ.(Россия).[RU].ua"), ("RUS - PEH TB", "РЕН.ТВ.HD.[RU].ua"), ("RUS - REN TV", "РЕН.ТВ.HD.[RU].ua"),
            ("RUS - THT4", "ТНТ4.[RU].ua"), ("RUS - TV-3", "ТВ-3.Россия.[RU].ua"), ("RUS - KUCHNIA TV", "Кухня.ТВ.[RU].ua"),
            ("RUS - JIVI TV", "Живи!.[RU].ua"), ("RUS - RUSSKIJROMAN", "Русский.роман.[RU].ua"),
            ("RUS - MATCH FOOTBALL 2", "Матч!.Футбол.2.[RU].ua"), ("RUS - PYATIT KANAL", "Пятый.канал.[RU].ua"),
            ("RUS - GOSTIAH U SKAZKI", "В.гостях.у.сказки.[RU].ua"), ("RUS - ROSSIJA K", "Культура.(Россия-К).[RU].ua"),
            ("RUS - 360 HD", "360°.[RU].ua"), ("RUS - TIJI", "TiJi.Россия.[EU].ua"),
            ("RUS - VIASAT HISTORY", "viju.History.[EU].ua"), ("RUS - VIP MEGAHIT", "viju+.Megahit.[EU].ua"),
        ):
            with self.subTest(name=name):
                self.assertEqual(guide(name), epg_id)

    def test_names_that_stay_in_cyrillic_letters(self):
        self.assertEqual(guide("RU: Россия 1"), "Россия.1.[RU].ua")
        self.assertEqual(guide("RU- Дом кино HD"), "Дом.кино.[RU].ua")

    def test_a_genre_in_front_of_the_name(self):
        rows = [("RU: Kids,Мульт HD", "EUROPE | RUSSIA"), ("RU: Kids,Рыжий", "EUROPE | RUSSIA"),
                ("RU: Kids,Карусель", "EUROPE | RUSSIA")]
        self.assertEqual(guide("RU: Kids,Рыжий", rows=rows), "Рыжий.[RU].ua")
        self.assertEqual(guide("RU: Kids,СТС Kids", rows=rows), "СТС.Kids.[RU].ua")
        self.assertEqual(guide("RU: Kids,Дом кино HD,Дом ки", rows=rows), "Дом.кино.[RU].ua")
        # A genre is learned from known channels, so one row says nothing, and a state is none.
        self.assertEqual(guide("RU: Kids,Рыжий"), "")
        self.assertEqual(profile.ListProfile(
            [(f"US: Miami, FL {name}", "USA") for name in ("ТНТ4", "Рыжий", "Карусель")],
            profile.GuideCatalog.from_ids(CATALOG))._genres, frozenset())

    def test_belarus_and_ukraine_have_channels_of_their_own(self):
        rows = [(f"BY - {name}", "|EU| BELARUS") for name in ("BELARUS 2", "BELARUS 3", "BELARUS 5", "MIR", "STV", "RTR")]
        self.assertEqual(guide("BY - BELARUS 1", "|EU| BELARUS", rows), "Беларусь.1.[CIS].ua")
        self.assertEqual(guide("BY - ONT", "|EU| BELARUS", rows), "ОНТ.[CIS].ua")
        self.assertEqual(guide("UA - NOVY KANAL", "|EU| UKRAINE"), "Новий.канал.ua")
        self.assertEqual(guide("UA - 5 KANAL", "|EU| UKRAINE"), "5.канал.ua")
        self.assertEqual(guide("UA - ROTANA", "|EU| UKRAINE"), "Ротана.ua")

    def test_no_guide_when_the_name_could_be_another_channel(self):
        for name, category in (
            ("RUS - KINO TV2", "|EU| RUSSIA"),               # no channel sounds like it
            ("RUS - MATCH FOOTBALL 3", "|EU| RUSSIA"),       # another number is another channel
            ("RUS - 1 UHD", "|EU| RUSSIA"),                  # no name at all
            ("RUS - ANIMAL PLANET", "|EU| RUSSIA"),          # exists in other countries, perhaps with other hours
            ("UA - PERVIY KANAL", "|EU| UKRAINE"),           # Russia's, which Ukraine doesn't have
            ("BR - RECORD", "BRASIL"),
        ):
            with self.subTest(name=name):
                self.assertFalse(guide(name, category).endswith(".ua"), guide(name, category))

    def test_ukraines_own_guides_are_not_taken_for_russias(self):
        self.assertEqual(guide("RUS - NOVIY KANAL"), "")
        self.assertEqual(guide("RUS - KULTURA"), "Культура.(Россия-К).[RU].ua")
        self.assertEqual(guide("UA - SUSPILNE KULTURA", "|EU| UKRAINE"), "Суспільне.Культура.ua")


class UkraineTests(unittest.TestCase):
    """What Ukraine gets from elsewhere stands in its file with the part of the world that it is made for."""

    def found(self, ids, name, category):
        with second_guide_source.with_its_countries():
            learned = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids(ids))
            return learned.candidates(learned.read(name, category))

    def test_an_edition_for_several_countries(self):
        ids = ("Discovery.Восточная.Европа.[EU].ua", "TLC.Pan.Regional.(-2).[EU].ua", "HGTV.Pan.Regional.[EU].ua", "FX.Украина,.Литва,.СНГ.[EU].ua")
        for name, guide_id in (("UA: DISCOVERY", ids[0]), ("UA: HGTV HD", ids[2]), ("UA: FX", ids[3])):
            with self.subTest(name=name):
                self.assertEqual(self.found(ids, name, "UKRAINE"), (guide_id,))
        self.assertEqual(self.found(ids, "UA: TLC", "UKRAINE"), ())  # that listing is for two hours later
        self.assertEqual(self.found(("Discovery.ua", *ids), "UA: DISCOVERY", "UKRAINE"), ("Discovery.ua",))

    def test_belarus_kazakhstan_and_kyrgyzstan_have_channels_of_their_own(self):
        ids = ("8.канал.(Беларусь).[CIS].ua", "ОНТ.[CIS].ua", "ОНТ.by", "Хабар.kz")
        self.assertEqual(self.found(ids, "BY: ONT", "BELARUS"), ("ОНТ.by",))
        self.assertEqual(self.found(ids, "KZ: KHABAR", "KAZAKHSTAN"), ("Хабар.kz",))
        self.assertEqual(self.found(ids, "BY: 8 KANAL", "BELARUS"), ("8.канал.(Беларусь).[CIS].ua",))


class BuildTests(unittest.TestCase):
    def test_the_app_and_tivimate_get_the_guide(self):
        now, hour = 1_800_000_000, 3600
        first, category = "Первый.канал.(Россия).[RU].ua", "|EU| RUSSIA"
        channels = {"7": "RUS - PERVIY KANAL", "8": "RUS - PERVIY KANAL FHD"}
        rows = [_mapping_row(server_id="server_1", stream_id=stream, channel_name=name, category_name=category,
                             **({"epg_id": first} if stream == "8" else
                                {"epg_id": "Synthetic.Channel.local", "source": "dummy", "epg_feed": "DUMMY_CHANNELS"}))
                for stream, name in channels.items()]
        rows[0]["action"] = "AUTO_DUMMY"
        listing = [(now + n * hour, now + (n + 1) * hour, f"Время {n}") for n in range(-1, 9)]
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "mapping.csv").write_bytes(_mapping_bytes(rows))
            (root / "source.txt").touch()
            test_kept_listings.RenewedSourceBuildTests().source(root / "source.xml.gz", {first: listing})
            with mock.patch.object(builder, "download_panel_xmltv", side_effect=AssertionError("unexpected download")), \
                    mock.patch.object(builder, "read_guide_catalog_ids", return_value=CATALOG):
                self.assertEqual(builder.main([
                    "--mapping-file", str(root / "mapping.csv"), "--all-source-file", str(root / "source.xml.gz"),
                    "--all-source-catalog-file", str(root / "source.txt"),
                    "--public-dir", str(root / "public"), "--work-dir", str(root / "work"),
                    "--icon-config", str(root / "no-icons.csv"), "--servers", "server_1", "--now-epoch", str(now),
                ]), 0)
            for_the_app = json.loads(gzip.decompress((root / "public/EPG/server_1_epg_v2.json.gz").read_bytes()))
            self.assertEqual(for_the_app["streamToEpg"], dict.fromkeys(channels, f"ALL_SOURCES1::{first}"))
            self.assertIn("Время 1", [row["title"] for row in for_the_app["programmes"][f"ALL_SOURCES1::{first}"]])
            (for_tivimate,) = root.glob("public/**/*.xml.gz")
            text = gzip.decompress(for_tivimate.read_bytes()).decode("utf-8")
            for name in channels.values():
                self.assertIn(f"<display-name>{name}</display-name>", text)
            self.assertIn(f'channel="{first}">\n    <title>Время 1</title>', text)


class InLatin(unittest.TestCase):
    def test_as_the_balkans_write_it_and_as_english_does(self):
        self.assertEqual(cyrillic_names.in_latin(("наша", "тв")), (("nasa", "tv"), ("nasha", "tv")))
        self.assertEqual(cyrillic_names.in_latin(("нова", "телевизија")), (("nova", "tv"),))
        self.assertEqual(cyrillic_names.in_latin(("канал", "5")), (("kanal", "5"),))
        self.assertEqual(cyrillic_names.in_latin(("nova", "sport")), ())


if __name__ == "__main__":
    unittest.main()
