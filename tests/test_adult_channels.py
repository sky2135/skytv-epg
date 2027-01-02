"""Channels and folders for adults, in any language and in any folder."""
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import adult_channels  # noqa: E402
import build_epg_streaming as builder  # noqa: E402


def _row(name: str, folder: str, server: str = "server_1", **decided: str) -> builder.MappingRow:
    raw = {"server_id": server, "channel_name": name, "canonical_name": name, "category_name": folder, "source": "dummy", **decided}
    return builder.MappingRow(
        row_number=2, server_id=server, server_label=server, stream_id=name, enabled=True, channel_name=name, canonical_name=name,
        category_id="1", category_name=folder, channel_number="", action="AUTO_DUMMY", requested_source="dummy",
        effective_source="dummy", epg_feed="DUMMY_CHANNELS", epg_id="Synthetic.Channel.local", logo_url="", sort_priority=0,
        reason="", notes="", metadata=builder.build_metadata(raw, 2),
    )


class NamesTests(unittest.TestCase):
    def test_an_adult_channel_in_an_ordinary_folder_says_so_itself(self):
        for name in (
            "Carib HustlerTV", "Carib PlayboyTV", "Carib Fab Anal", "RU: Для Взрослых, Babes TV HD,Babes TV HD",
            "RU: Для Взрослых, Red Lips,Red Lips HD", "RU: Barely Legal TV", "RU: Русская Ночь HD", "PL - DORCEL HD", "EroXXX HD",
            "ES | Penthouse Gold", "Reality Kings", "BR: SEXY HOT",
        ):
            with self.subTest(name=name):
                metadata = _row(name, "EUROPE | RUSSIA").metadata
                self.assertEqual((metadata.genre, metadata.content_rating, metadata.audiences), ("adult", "adult", ["adults"]))

    def test_a_folder_says_so_in_its_own_language(self):
        for folder in (
            "FOR ADULTS", "ADULT TV", "XXX", "18+", "+18", "|+18| VIP", "CANALES (+18)", "ADULTOS", "Conteúdo Adulto", "TV | ADULTES",
            "FÜR ERWACHSENE", "Volwassenen", "Dla dorosłych", "Pro dospělé", "Felnőtt", "Pentru adulți", "Për të rritur", "För vuxna",
            "Yetişkin", "Для взрослых", "ЗА ВЪЗРАСТНИ", "Ενηλίκων", "للكبار فقط", "Erotik", "ЭРОТИКА",
        ):
            with self.subTest(folder=folder):
                self.assertTrue(adult_channels.says_adult(folder))
                self.assertEqual(_row("Channel 7", folder).metadata.content_rating, "adult")

    def test_names_that_only_sound_like_it(self):
        for name in (
            "US AdultSwim East", "CA - ADULT SWIM HD", "US Cartoon Network & Adult Swim", "US Adult Animation", "US Stingray Pop Adult", "(MX) (IZ) Pop Adulto",
            "US MC Radio | Adult Alternative", "Young Adult", "Sky Sport+ 18", "BTN+ 18 HD (D)", "FR| DISNEY+ 18", "Victory+ 18 :",
            "US (ESPN+ 186) | Football: Good Morning Football", "24/7 The Penthouse", "24/7 Sex and the City", "PK : VENUS-HD",
            "PE - LATINA", "IS - HOT ENTERTAINMENT UHD", "IN: &PRIVE (4K).", "C ANAL PLUS", "Pornic", "RTL Passion", "ZA: SPICE TV",
            "(US) ESPN PLAY 13 (D): ESPN3 | Turf Wars Adult Kickball Tournament presented by Richmond Region Tourism | 10-18-2025",
            "USA Hockey: 2026 Adult Nationals", "Adult Co-Ed Softball",
        ):
            with self.subTest(name=name):
                self.assertFalse(adult_channels.says_adult(name))

    def test_folder_and_name_are_read_one_by_one(self):
        self.assertFalse(adult_channels.says_adult("SPORTS | RED\nLIGHT TV"))
        self.assertTrue(adult_channels.says_adult("ADULT\nFootball Wives"))


class OperatorTests(unittest.TestCase):
    LIST = (
        ("XXX : VENUS TV", "XXX | FOR ADULTS", "server_1"), ("XX: JUICY", "FOR ADULTS", "server_3"), ("XXX: SHOT TV", "XXX", "server_1"),
        ("XXX: MAX PORN 1", "XXX", "server_1"), ("Carib PlayboyTV", "AFRICA | CARIBBEAN", "server_1"),
        ("Carib HustlerTV", "AFRICA | CARIBBEAN", "server_1"), ("(AR) Claro PLAYBOY", "Argentina", "server_2"),
        ("(AR) Claro SEXTREME", "Argentina", "server_2"), ("RU: Playboy TV", "RUSSIAN", "server_1"), ("RU: Hustler HD", "RUSSIAN", "server_1"),
    )

    def _adults(self, *channels: tuple) -> list[str]:
        rows, marked = adult_channels.carried_by_operator(
            [_row(*entry) for entry in self.LIST] + [row if isinstance(row, builder.MappingRow) else _row(*row) for row in channels])
        found = [row.channel_name for row in rows[len(self.LIST):] if row.metadata.content_rating == "adult"]
        self.assertEqual(marked, len(found))
        return found

    def test_a_station_beside_the_operators_other_adult_channels(self):
        self.assertEqual(
            self._adults(
                ("Carib Venus", "AFRICA | CARIBBEAN", "server_1"), ("Carib (FLOW) Juicy (D)", "AFRICA | CARIBBEAN", "server_1"),
                ("(AR) Claro VENUS", "Argentina", "server_2"),
                # An ordinary name, another server's operator, no operator, and a country instead of one.
                ("Carib MAX", "AFRICA | CARIBBEAN", "server_1"), ("(PY) Claro VENUS MEDIA", "Latin", "server_2"),
                ("Carib Venus", "INT | Caribbean", "server_2"), ("PK : VENUS-HD", "PAKISTAN | NEWS", "server_1"),
                ("RU: SHOT TV", "EUROPE | RUSSIA", "server_1"),
            ),
            ["Carib Venus", "Carib (FLOW) Juicy (D)", "(AR) Claro VENUS"],
        )

    def test_what_is_published_and_a_reviewers_decision(self):
        venus = _row("Carib Venus", "SPORTS | CARIBBEAN")
        rows, _ = adult_channels.carried_by_operator([_row(*entry) for entry in self.LIST] + [venus])
        metadata = rows[-1].metadata
        self.assertEqual((metadata.genre, metadata.subgenres, metadata.sports, metadata.audiences), ("adult", [], [], ["adults"]))
        self.assertEqual(rows[-1].metadata_evidence["facets"], {"genre": "adult_station_of_operator"})
        self.assertEqual(self._adults(replace(venus, metadata=replace(venus.metadata, status="approved"))), [])
        self.assertEqual(self._adults(replace(venus, metadata=replace(venus.metadata, locked=True))), [])

    def test_the_app_hides_what_is_this_sure(self):
        """Its line is at 0.9. A row says only how sure the least certain thing about it is, such as its country."""
        rows = [_row(*entry) for entry in self.LIST] + [
            _row("Carib Penthouse", "CARIBBEAN", genre="adult"), _row("BR: Canal Brasil", "BRASIL", genre="adult"),
            _row("Carib MAX", "AFRICA | CARIBBEAN"), _row("Some Channel", "OTHER", genre="adult", metadata_status="approved"),
        ]
        rows = [replace(row, metadata=replace(row.metadata, confidence=0.78)) for row in rows]
        rows, raised = adult_channels.with_certainty(adult_channels.carried_by_operator(rows)[0])
        self.assertEqual(
            [row.channel_name for row in rows if row.metadata.confidence < 0.9], ["BR: Canal Brasil", "Carib MAX"])
        self.assertEqual(raised, len(rows) - 2)
        self.assertEqual(adult_channels.with_certainty(rows), (rows, 0))

    def test_a_guess_that_an_event_left_behind(self):
        """Discovery wrote "adult" into the sheet when this channel showed an "Adult Kickball Tournament"."""
        stored = {"genre": "adult", "content_rating": "adult", "audience_codes": "adults", "metadata_status": "review"}
        metadata = _row("(US) ESPN PLAY 13", "SPORTS | ESPN+", "server_2", **stored).metadata
        self.assertEqual((metadata.genre, metadata.content_rating, metadata.audiences), ("sports", "general", ["general"]))
        for name, folder, decided in (
            ("Carib Penthouse", "SPORTS | CARIBBEAN", {}), ("Carib Playboy Sports", "CARIBBEAN", {}),
            ("(US) ESPN PLAY 13", "SPORTS | ESPN+", {"metadata_status": "approved"}), ("(US) ESPN PLAY 13", "FOR ADULTS", {}),
        ):
            with self.subTest(name=name, folder=folder):
                self.assertEqual(_row(name, folder, **{**stored, **decided}).metadata.content_rating, "adult")


if __name__ == "__main__":
    unittest.main()
