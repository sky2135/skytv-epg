"""Religious channels: which ones they are, and of which faith."""
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder  # noqa: E402
import channel_metadata_enrichment as enrichment  # noqa: E402
import faith_channels  # noqa: E402


def _channel(channel_id, name, category, *aliases):
    return {"id": channel_id, "name": name, "country": channel_id.rsplit(".", 1)[1].upper(), "categories": [category],
            "alt_names": list(aliases)}


def _feed(channel_id, language):
    return {"channel": channel_id, "id": "SD", "languages": [language], "broadcast_area": [], "is_main": True}


REGISTRY = enrichment.ChannelRegistry(
    [
        _channel("KTO.fr", "KTO", "religious"),
        _channel("SVBC.in", "SVBC", "religious"),
        _channel("GoodNewsTV.in", "GoodNews TV", "religious"),
        _channel("OgyabaTV.gh", "Ogyaba TV", "religious"),
        _channel("NourAlKoddass.lb", "Nour Al Koddass", "religious"),
        _channel("DiyarTV.tr", "Diyar TV", "religious"),
        _channel("Horizon.ng", "Horizon", "religious"),
        _channel("Horizon.uk", "Horizon", "general"),
        _channel("IslamChannel.uk", "Islam Channel", "religious"),
        _channel("GoodShepherdTV.gh", "Good Shepherd TV", "religious", "GSTV"),
        _channel("Trece.es", "Trece", "religious", "13tv"),
        _channel("NamdhariTV.in", "Namdhari TV", "religious"),
    ],
    [_feed("KTO.fr", "fra"), _feed("NourAlKoddass.lb", "ara"), _feed("DiyarTV.tr", "kur"), _feed("Trece.es", "spa")],
    [{"code": code, "name": name, "languages": languages} for code, name, languages in (
        ("FR", "France", ["fra"]), ("IN", "India", ["hin"]), ("GH", "Ghana", ["eng"]), ("LB", "Lebanon", ["ara"]),
        ("TR", "Turkey", ["tur"]), ("NG", "Nigeria", ["eng"]), ("UK", "United Kingdom", ["eng"]), ("ES", "Spain", ["spa"]),
        ("US", "United States", ["eng"]), ("IR", "Iran", ["fas"]))],
)


def _row(name, folder, *, display_name="", countries=(), evidence=None, **decided):
    raw = {"channel_name": name, "canonical_name": name, "category_name": folder, "source": "dummy",
           "country_codes": "|".join(countries), "metadata_source": "provider_category", **decided}
    return builder.MappingRow(
        row_number=2, server_id="server_1", server_label="", stream_id=name, enabled=True, channel_name=name, canonical_name=name,
        category_id="1", category_name=folder, channel_number="", action="AUTO_DUMMY", requested_source="dummy",
        effective_source="dummy", epg_feed="DUMMY_CHANNELS", epg_id="Synthetic.Channel.local", logo_url="", sort_priority=0,
        reason="", notes="", metadata=builder.build_metadata(raw, 2), metadata_evidence=evidence or {}, display_name=display_name)


def _complete(*rows, registry=REGISTRY):
    return faith_channels.complete(rows, registry, kind_of=lambda name: builder.infer_genre(name)[0])


class WordsTests(unittest.TestCase):
    def test_a_channel_says_its_faith_in_its_own_name(self):
        for faith, names in {
            "sikhism": ("PB: Dukh Niwaran Sahib Surrey", "SHREE HAZUR SAHIB FASTWAY", "PB: SGPC Sri Amritsar", "PB: GURMAT TV",
                        "IN-PUNJ | YT Singh Sabha Edmonton", "PB: REAXDALE GURUGHAR TORONTO LIVE", "UK-PUNJ | AKAAL TV SD*"),
            "islam": ("Iq| Karbala TV", "Sa| Saudia Sunnah HD", "AR - MECCA", "DZ - TV CORAN *", "PAK - AHLULBAYT TV EU",
                      "AR - IMAM ALI TV LQ"),
            "christianity": ("US Daystar", "CA EWTN FHD", "PL | cdaPL | GOD TV", "GOD-TV/SWARGA-TV", "Carib BET_Gospel",
                             "FR - Radio Maria", "CY - SAT 7 TURK", "BG - HOPE CHANNEL", "IN-GUJ | PRARTHANA BHAWAN", "TL : CALVARY TV"),
            "hinduism": ("ORI: Prarthana SD", "ORI : PRARTHANA LIFE", "IN-NEWS | Shubh TV", "IN - ISHWAR TV", "Tata Play Darshan"),
            "buddhism": ("BUDDHIST-TV", "NEPAL:  Buddha Awaaz"),
        }.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertTrue(faith_channels.says_religious(name))
                    self.assertEqual(faith_channels.faiths(name), [faith])

    def test_games_news_and_shows_are_not_religious(self):
        for name in (
            "(FLSP 437) | fc:  Dallas Christian College vs Schreiner _ Men`s (DCC vs Schreiner)",
            "(FLSP 531) | volleyball:  Marymount (VA) vs Catholic _ Women`s", "US (ESPN+ 101) | Houston Christian vs. Lindenwood",
            "BD | TBN 24-M", "US Judge Faith TV", "USA - GREAT AMERICAN FAITH & LIVING", "GURU-TV", "ZEE CHITRA MANDIR",
        ):
            with self.subTest(name=name):
                self.assertFalse(faith_channels.says_religious(name))
        self.assertFalse(faith_channels.says_religious("SPORTS | FLSP\nBasketball: Lancaster Bible at Elizabethtown"))
        self.assertFalse(faith_channels.says_religious("US | Entertainment\nJudge Faith\nplex.tv.Judge.Faith.plex"))

    def test_the_id_of_a_placeholder_is_no_second_witness(self):
        self.assertFalse(faith_channels.says_religious("|AM| ARGENTINA\nLAT - AMERICA TV\nSynthetic.Religion.local"))

    def test_some_words_tell_the_faith_of_religious_channels_only(self):
        self.assertFalse(faith_channels.says_religious("YT Bangla sahib"))
        for text, faith in (
            ("INR | Punjabi Religious\nYT Bangla sahib", "sikhism"), ("INR | Punjabi Religious\nSreeGuruSikhSabha", "sikhism"),
            ("IN | Religious\nShirdi Sai Baba", "hinduism"), ("UK | Religious\nPK | ARY QTV", "islam"),
        ):
            with self.subTest(text=text):
                self.assertTrue(faith_channels.says_religious(text))
                self.assertEqual(faith_channels.faiths(text), [faith])


class StoredKindTests(unittest.TestCase):
    """Discovery wrote its guess into the Sheet. The words of today decide about it."""

    def test_a_channel_that_was_filed_as_something_else_becomes_religious(self):
        metadata = _row("DSTV: Daystar", "DSTV | NEWS FHD", genre="news").metadata
        self.assertEqual((metadata.genre, metadata.religions, metadata.subgenres), ("religion", ["christianity"], ["worship"]))

    def test_a_game_that_was_filed_as_religious_becomes_a_game(self):
        metadata = _row("(FLSP 473) | fc:  UT Tyler vs Okla. Christian _ Women`s", "SPORTS | FLSP", genre="religion",
                        subgenres="worship", religion_codes="christianity").metadata
        self.assertEqual((metadata.genre, metadata.religions, metadata.subgenres), ("sports", [], ["linear_sports"]))

    def test_what_a_person_decided_stays(self):
        for decided in ({"metadata_locked": "TRUE"}, {"metadata_status": "approved"}, {"metadata_source": "manual"}):
            with self.subTest(decided=decided):
                self.assertEqual(_row("Quiet Hour", "UK | General", genre="religion", religion_codes="hinduism", **decided).metadata.religions,
                                 ["hinduism"])
                self.assertEqual(_row("US Daystar", "US | General", genre="entertainment", **decided).metadata.genre, "entertainment")


class RegisterTests(unittest.TestCase):
    def _kind(self, display_name, countries=(), folder="|EU| FRANCE GÉNÉRAL", **more):
        (row,), counts = _complete(_row(display_name, folder, display_name=display_name, countries=countries, **more))
        return row.metadata.genre, row.metadata.religions

    def test_the_register_knows_what_the_name_does_not_say(self):
        (row,), counts = _complete(
            _row("FR - KTO UHD", "|EU| FRANCE GÉNÉRAL", display_name="KTO", countries=["FR"], genre="entertainment"))
        self.assertEqual((row.metadata.genre, row.metadata.religions, row.metadata.subgenres), ("religion", ["christianity"], ["worship"]))
        self.assertEqual(row.metadata_evidence["religiousChannels"], ["KTO.fr"])
        self.assertEqual(counts, {"markedRows": 1, "faithRows": 1})

    def test_nobody_knows_the_faith_of_some(self):
        self.assertEqual(self._kind("Ogyaba", ["GH"], "|AF| GHANA"), ("religion", []))

    def test_an_ordinary_name_counts_in_its_own_country_only(self):
        self.assertEqual(self._kind("Horizon", ["NG"], "|AF| NIGERIA"), ("religion", []))
        for countries in (["UK"], ["US"], []):
            with self.subTest(countries=countries):
                self.assertEqual(self._kind("Horizon", countries, "HD")[0], "unknown")

    def test_a_name_that_only_religious_channels_have_counts_abroad(self):
        self.assertEqual(self._kind("Nour Al Koddass", ["US"], "US | Arabic"), ("religion", ["christianity"]))
        # Turkey's Kurdish Diyar TV is not the one in Iran's list.
        self.assertEqual(self._kind("Diyar TV", ["IR"], "|AS| IRAN")[0], "unknown")

    def test_a_short_other_name_is_somebody_elses(self):
        self.assertEqual(self._kind("GSTV", ["GH"], "|AF| GHANA")[0], "unknown")
        self.assertEqual(self._kind("Good Shepherd TV", ["GH"], "|AF| GHANA")[0], "religion")

    def test_a_name_that_says_another_kind_keeps_it(self):
        self.assertEqual(self._kind("Good News TV", ["IN"], "INDIA | HD", genre="news")[0], "news")

    def test_what_the_programmes_say_stays(self):
        shown = {"facets": {"genre": "epgshare_programme_categories"}}
        self.assertEqual(self._kind("SVBC", ["IN"], "TELUGU", genre="movies", evidence=shown)[0], "movies")

    def test_events_adult_channels_and_decided_rows_are_left_alone(self):
        event = _row("KTO", "FRANCE", display_name="KTO", countries=["FR"])
        event = replace(event, metadata=replace(event.metadata, channel_role="event"))
        locked = _row("KTO", "FRANCE", display_name="KTO", countries=["FR"], metadata_locked="TRUE")
        adult = _row("KTO", "FOR ADULTS", display_name="KTO", countries=["FR"])
        self.assertEqual(_complete(event, locked, adult), ([event, locked, adult], {}))

    def test_the_faith_of_religious_channels_is_completed(self):
        known = _row("PB: NAMDHARI TV", "PUNJABI | TV", display_name="Namdhari TV", countries=["IN"], genre="religion",
                     metadata_source="manual")
        known = replace(known, metadata=replace(known.metadata, source="registry", religions=[]))
        by_word = _row("YT Bangla sahib", "INR | Punjabi Religious", religion_codes="general_spirituality")
        (first, second), counts = _complete(known, by_word)
        self.assertEqual((first.metadata.religions, second.metadata.religions), (["sikhism"], ["sikhism"]))
        self.assertEqual(counts, {"faithRows": 2})

    def test_an_event_loses_the_faith_of_a_teams_name(self):
        game = _row("Goucher vs Catholic", "SPORTS | FLSP")
        game = replace(game, metadata=replace(game.metadata, genre="events", religions=["christianity"], subgenres=["worship"]))
        (row,), counts = _complete(game)
        self.assertEqual((row.metadata.genre, row.metadata.religions, row.metadata.subgenres), ("events", [], []))
        self.assertEqual(counts, {"clearedRows": 1})

    def test_the_guide_of_another_channel_proves_nothing(self):
        wrong = "Danbi.Christian.TV.us2"
        for evidence in ({"guideConnection": {"replacedOtherCountryGuide": wrong}}, {"guideWithheld": {"otherChannelGuide": wrong}}):
            with self.subTest(evidence=evidence):
                stored = _row("LAT - AMERICA TV", "|AM| ARGENTINA", display_name="America TV", countries=["AR"], epg_id=wrong)
                self.assertEqual(stored.metadata.religions, ["christianity"])
                self.assertEqual(_complete(stored), ([stored], {}))
                (row,), counts = _complete(replace(stored, metadata_evidence=evidence))
                self.assertEqual((row.metadata.genre, row.metadata.religions, row.metadata.subgenres), ("unknown", [], []))
                self.assertEqual(counts, {"clearedRows": 1, "unmarkedRows": 1})
        own_name = _row("US Daystar", "US | General", epg_id=wrong, evidence={"guideConnection": {"replacedNeighbourGuide": wrong}})
        self.assertEqual(_complete(own_name)[0][0].metadata.genre, "religion")

    def test_without_the_register_the_words_still_count(self):
        (row, other), counts = _complete(
            _row("YT Hazoor Sahib live", "INR | Punjabi Religious", religion_codes="general_spirituality"),
            _row("KTO", "FRANCE", display_name="KTO", countries=["FR"]), registry=None)
        self.assertEqual((row.metadata.religions, other.metadata.genre, counts), (["sikhism"], "unknown", {"faithRows": 1}))


class ReviewedTests(unittest.TestCase):
    def test_a_channel_that_the_register_gets_wrong(self):
        raw = {"channel_name": "ES - TRECE", "canonical_name": "ES - TRECE", "category_name": "|ES| LOCALS", "epg_id": "TRECE.es"}
        metadata, _ = enrichment.enrich_metadata(raw, builder.build_metadata(raw, 2), REGISTRY)
        self.assertEqual((metadata.genre, metadata.religions), ("general", []))
        (row,), counts = _complete(_row("ES - TRECE TV FHD", "|ES| TIVIFY", display_name="Trece TV", countries=["ES"]))
        self.assertEqual((row.metadata.genre, counts), ("unknown", {}))

    def test_the_list_of_faiths_is_sound(self):
        data = json.loads(faith_channels.REVIEWED_PATH.read_text(encoding="utf-8"))
        channels = [channel for listed in data["faiths"].values() for channel in listed]
        self.assertEqual(len(channels), len(set(channels)))
        self.assertLessEqual(set(data["faiths"]), builder.RELIGIONS)
        self.assertEqual(faith_channels.reviewed_faiths()["KTO.fr"], "christianity")


if __name__ == "__main__":
    unittest.main()
