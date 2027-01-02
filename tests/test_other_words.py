from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import other_words
import provider_list_profile as profile


class OtherWordsTests(unittest.TestCase):
    def variants(self, market, name):
        return [" ".join(words) for words in other_words.variants(market, name.split())]

    def test_a_word_in_the_countrys_language(self):
        self.assertIn("tring history", self.variants("al", "tring histori"))
        self.assertIn("planete histoire", self.variants("fr", "planete history"))
        self.assertEqual(self.variants("us", "discovery familia"), [])  # a channel of its own, beside Discovery Family
        self.assertNotIn("tarih channel", self.variants("tr", "history channel"))

    def test_the_edition_that_the_country_gets(self):
        self.assertIn("axn", self.variants("rs", "axn adria"))
        self.assertEqual(self.variants("us", "axn adria"), [])
        self.assertEqual(self.variants("tr", "kanal d eu"), [])  # Euro D
        self.assertEqual(self.variants("de", "mtv europe"), [])
        self.assertIn("axn", self.variants("hk", "axn asia"))
        self.assertIn("trace", self.variants("ng", "trace africa"))
        self.assertIn("tv3", self.variants("ee", "tv3 baltics"))

    def test_the_word_for_channel_in_front(self):
        self.assertIn("decasa", self.variants("es", "canal decasa"))
        self.assertEqual(self.variants("es", "canal sur")[:1], [])

    def test_several_spellings_in_india(self):
        self.assertIn("dd odia", self.variants("in", "dd odiya"))
        self.assertIn("cnbc bajar", self.variants("in", "cnbc bazar"))
        self.assertEqual(self.variants("us", "dd odiya"), [])

    def test_only_where_no_other_rule_finds_the_channel(self):
        catalog = profile.GuideCatalog.from_ids(("Tring.History.al", "AXN.rs", "Decasa.es", "DD.ODIA.in", "Histori.al"))
        for name, guide in (("AL: TRING HISTORI", "Tring.History.al"), ("RS: AXN ADRIA HD", "AXN.rs"),
                            ("ES: CANAL DECASA", "Decasa.es"), ("IN: DD ODIYA", "DD.ODIA.in"), ("AL: HISTORI", "Histori.al")):
            listed = profile.ListProfile([(name, "Everything")], catalog)
            self.assertEqual(listed.candidates(listed.read(name, "Everything")), (guide,), name)


if __name__ == "__main__":
    unittest.main()
