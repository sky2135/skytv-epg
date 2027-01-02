from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import network_names
import provider_list_profile as profile

CATALOG = (
    "Modern.Marvels.by.History.us", "plex.tv.Torque.Presented.by.History.plex", "plex.tv.Deal.or.No.Deal.plex",
    "plex.tv.Lifetime.Movie.Favorites.plex", "plex.tv.Real.Wild.plex", "plex.tv.Duck.Dynasty.by.A&E.plex",
    "plex.tv.Horror.by.ALTER.plex", "plex.tv.Westerns.by.Grit.plex", "Ninja.by.Alpha.us", "Ninja.by.Beta.us",
    "Touched.by.an.Angel.us", "Euronews.uk",
)


def words(name):
    return tuple(name.lower().split())


class NetworkNameTests(unittest.TestCase):
    def test_the_channel_and_its_network(self):
        for name, channel, network in (
            ("Modern Marvels by History", "modern marvels", "history"),
            ("Torque Presented by History", "torque", "history"),
            ("Deal or No Deal Powered by Banijay", "deal or no deal", "banijay"),
            ("Duck Dynasty by a and e", "duck dynasty", "a and e"),
            ("Touched by an Angel", "", ""),                      # a whole name
            ("Stand by Me", "stand", "me"),
            ("By History", "", ""),
            ("Passed by", "", ""),
            ("Presented by History", "", ""),
            ("Live by the numbers on television tonight", "", ""),
        ):
            with self.subTest(name=name):
                self.assertEqual(network_names.parted(words(name)), (words(channel), words(network)))

    def test_what_else_it_may_be_listed_as(self):
        general = profile.GENERIC_WORDS
        self.assertEqual(
            network_names.other_names(words("Movie Favorites by Lifetime"), general),
            (words("lifetime movie favorites"), words("movie favorites")))
        self.assertEqual(network_names.other_names(words("Scares by Shudder"), general), (words("shudder scares"),))
        self.assertEqual(network_names.other_names(words("Modern Marvels"), general), ())


class GuideTests(unittest.TestCase):
    """A row and a listing of which one names the network."""

    def guides(self, name, category="US | Entertainment"):
        listed = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids(CATALOG))
        return listed.candidates(listed.read(name, category))

    def test_either_side_may_leave_the_network_out(self):
        for name, guide in (
            ("US Modern Marvels", "Modern.Marvels.by.History.us"),
            ("US Torque", "plex.tv.Torque.Presented.by.History.plex"),
            ("US Deal or No Deal: Powered by Banijay", "plex.tv.Deal.or.No.Deal.plex"),
            ("US Movie Favorites by Lifetime", "plex.tv.Lifetime.Movie.Favorites.plex"),
            ("US (TB) Real Wild", "plex.tv.Real.Wild.plex"),
            ("US (RK) Duck Dynasty", "plex.tv.Duck.Dynasty.by.A&E.plex"),
            ("US Touched by an Angel", "Touched.by.an.Angel.us"),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.guides(name), (guide,))

    def test_a_name_that_says_too_little_or_belongs_to_two_networks(self):
        for name in ("US Horror", "US Ninja", "US Westerns", "US Angel"):
            with self.subTest(name=name):
                self.assertEqual(self.guides(name), ())

    def test_what_rakuten_streams(self):
        """Its Real Wild in Europe showed none of the 85 programmes of Plex's."""
        self.assertEqual(self.guides("US Real Wild (Rakuten)"), ())
        self.assertEqual(self.guides("US Euronews English (Rakuten)"), ("Euronews.uk",))  # the same everywhere


if __name__ == "__main__":
    unittest.main()
