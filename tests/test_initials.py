from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import initials


class InitialsTests(unittest.TestCase):
    def test_letters_that_stand_for_a_whole_name(self):
        for short, name in (("fs1", "fox sports 1"), ("jltv", "jewish life"), ("chsn", "chicago sports network"),
                            ("oan", "one america news network"), ("aptn", "aboriginal peoples television network")):
            self.assertTrue(initials.stand_for(short, name.split()), short)
        for short, name in (("fs2", "fox sports 1"), ("msg", "moviesphere by lionsgate"), ("own", "oprah network"),
                            ("mastv", "mid atlantic sports network"), ("a", "a b")):
            self.assertFalse(initials.stand_for(short, name.split()), short)

    def test_a_name_that_holds_both(self):
        for name, short, whole in (
            ("own oprah winfrey network", "own", "oprah winfrey network"),
            ("sportsnet new york sny", "sny", "sportsnet new york"),
            ("nesn plus new england sports network plus", "nesn plus", "new england sports network plus"),
        ):
            self.assertEqual(set(initials.both_names(name.split())), {tuple(short.split()), tuple(whole.split())}, name)
        self.assertEqual(initials.both_names(("food", "network", "food", "network")), (("food", "network"),))
        self.assertEqual(initials.both_names("discovery family channel".split()), ())

    def test_letters_that_stand_for_a_part_of_it(self):
        self.assertEqual(initials.spelled_out("necn", "nbc new england cable news".split()), (1, 5))
        self.assertIsNone(initials.spelled_out("necn", "nbc news".split()))

    def test_a_note_that_only_repeats_the_name(self):
        for note, name in (("atl", "nba atlanta hawks"), ("gsw", "golden state warriors"), ("ne", "new england")):
            self.assertTrue(initials.repeat(note, name.split()), note)
        for note, name in (("usa", "nbc sports"), ("hd", "history"), ("west", "tnt"), ("at", "atlanta hawks")):
            self.assertFalse(initials.repeat(note, name.split()), note)


if __name__ == "__main__":
    unittest.main()
