"""Greece's channels: the guide names many in Greek, lists write them in Latin letters."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import greek_names
import provider_list_profile as profile

GREECE = (
    "ΕΡΤ1.HD.gr", "ΕPΤ1.HD..gr", "ΕΡΤ2.HD.gr", "ΕPΤ3.HD.gr", "ΕΡΤ.NEWS.gr", "BOYΛΗ.gr", "Βουλή.TV.World.gr", "Βεργίνα.TV.gr",
    "ΔΕΛΤΑ.ΤΗΛΕΟΡΑΣΗ.gr", "ΜΑΚΕΔΟΝΙΑ.ΤV.gr", "ΔΙΚΤΥΟ.TV.gr", "E.ΤV.gr", "ΣΚΑΪ.gr", "SKAI.gr", "Star.gr", "Open.gr", "Alpha.gr",
    "ALERT.TV.gr", "RIK.Sat.gr",
)
LEARNED = profile.ListProfile(
    [(f"GR - {name}", "|EU| GREECE") for name in ("STAR", "SKAI", "OPEN", "ALPHA", "ALERT TV")],
    profile.GuideCatalog.from_ids((*GREECE, *(f"Swiss.{n}.Regional.ch" for n in range(50)))))


def guide(name: str) -> str:
    return next(iter(LEARNED.candidates(LEARNED.read(name, "|EU| GREECE"))), "")


class GreekNameTests(unittest.TestCase):
    def test_a_name_by_its_sound_and_by_its_look(self):
        for name, expected in (
            ("βουλη", {"vouli"}), ("boyλη", {"vouli"}), ("βεργινα tv", {"vergina tv"}), ("ερτ1", {"ert1", "ept1"}),
            ("επτ3", {"ept3"}), ("δελτα τηλεοραση", {"delta tv"}), ("αυλωνα", {"avlona"}), ("τv", {"tv"}), ("star", set()),
        ):
            with self.subTest(name=name):
                self.assertEqual({" ".join(found) for found in greek_names.in_latin(tuple(name.split()))}, expected)

    def test_channels_of_greece(self):
        for name, epg_id in {
            "GR: EPT 1": "ΕΡΤ1.HD.gr", "GR - ERT 1": "ΕΡΤ1.HD.gr", "GR - EPT 2 HD": "ΕΡΤ2.HD.gr", "GR - EPT 3 HD": "ΕPΤ3.HD.gr",
            "GR - ERT NEWS": "ΕΡΤ.NEWS.gr", "GR - VOULI": "BOYΛΗ.gr", "GR - VERGINA TV": "Βεργίνα.TV.gr",
            "GR - DELTA TV": "ΔΕΛΤΑ.ΤΗΛΕΟΡΑΣΗ.gr", "GR - MAKEDONIA TV": "ΜΑΚΕΔΟΝΙΑ.ΤV.gr", "(GR) Makedonia": "ΜΑΚΕΔΟΝΙΑ.ΤV.gr",
            "GR - DIKTYO": "ΔΙΚΤΥΟ.TV.gr", "GR - E TV": "E.ΤV.gr",
            "GR - SKAI": "SKAI.gr", "GR - STAR": "Star.gr",  # its own spelling goes first
            "GR - VOULI WORLD": "Βουλή.TV.World.gr", "GR - TV": "", "GR - NICKELODEON": "",
        }.items():
            with self.subTest(channel=name):
                self.assertEqual(guide(name), epg_id)


if __name__ == "__main__":
    unittest.main()
