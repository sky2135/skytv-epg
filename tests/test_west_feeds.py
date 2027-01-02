from __future__ import annotations

import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import auto_match_inventory as automatch
import build_epg_streaming as builder
import provider_list_profile
import west_feeds
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row
from west_feeds import Programme

NOW = 1_800_000_000
HOUR = 3600
CATALOG = (
    "VH1.HD.us2", "TNT.HD.us2", "TNT.HD.(Pacific).us2", "Turner.Classic.Movies.HD.us2", "ION.Television.HD.us2",
    "HSN.Home.Shopping.Network.HD.us2", "BEK.Sports.HD.us2", "Univision.Network.HD.us2",
    "Univision.Network.(Pacific).us2", "CBC.Toronto.HD.ca2", "Wild.TV.us2", "Virginia.Public.us2",
    "plex.tv.Bounce.XL.plex", "U.and.Eden.uk", "TF1.fr", "Quest.uk", "Quest.+1.uk", "Discovery+.1.HD.uk", "CANAL+.1.pl",
)
FILMS = tuple(f"Film {number}" for number in range(12))


def guide(titles, start=NOW - 4 * HOUR, hours=2, categories=("Movie",)):
    return tuple(Programme(start + index * hours * HOUR, start + (index + 1) * hours * HOUR, title, categories)
                 for index, title in enumerate(titles))


class ListingTests(unittest.TestCase):
    def test_a_moved_listing_is_named_the_way_the_source_names_its_own(self):
        self.assertEqual(west_feeds.moved_id("VH1.HD.us2"), "VH1.HD.(Pacific).us2")
        self.assertEqual(west_feeds.moved_id("A.and.E.HD.East.us2"), "A.and.E.HD.(Pacific).us2")
        self.assertEqual(west_feeds.moved_name("A and E HD East"), "A and E HD (Pacific)")
        self.assertEqual(west_feeds.moved_name("Eastern Films"), "Eastern Films (Pacific)")

    def test_what_is_live_is_on_at_the_same_moment_on_both_coasts(self):
        self.assertTrue(west_feeds.runs_later(guide(FILMS)))
        self.assertTrue(west_feeds.runs_later(guide(("Live PD: Police Patrol", *FILMS))))
        self.assertFalse(west_feeds.runs_later(guide(("Live: PWHL Hockey", *FILMS))))
        self.assertFalse(west_feeds.runs_later((guide(FILMS)[0]._replace(live=True), *guide(FILMS)[1:])))
        self.assertFalse(west_feeds.runs_later(()))

    def test_a_listing_with_much_news_sport_or_shopping_is_not_moved(self):
        for category in ("News", "Sports talk", "Shopping", "Weather"):
            some, many = guide(FILMS), guide(FILMS)
            some = (some[0]._replace(categories=(category,)), *some[1:])
            many = (*many[:9], *(item._replace(categories=("Series", category)) for item in many[9:]))
            self.assertTrue(west_feeds.runs_later(some), category)
            self.assertFalse(west_feeds.runs_later(many), category)

    def test_a_guide_proves_the_hours_it_shows(self):
        east = guide(FILMS)
        self.assertTrue(west_feeds.has_east_hours(east, east))
        self.assertTrue(west_feeds.has_east_hours(guide([f"{title} ᴺᵉʷ" for title in FILMS]), east))
        self.assertFalse(west_feeds.has_east_hours(guide(FILMS, start=NOW - HOUR), east))
        # Too little to compare, another channel, and a day of one show prove nothing.
        self.assertFalse(west_feeds.has_east_hours(east[:5], east))
        self.assertFalse(west_feeds.has_east_hours(guide([f"Show {number}" for number in range(12)]), east))
        marathon = guide(("Wives",) * 24, hours=1)
        self.assertFalse(west_feeds.has_east_hours(marathon, marathon))


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = builder.create_database(Path(self.temp.name) / "test.sqlite")
        self.addCleanup(self.db.close)
        self.streams = itertools.count(1)

    def schedule(self, channel, programmes, source="epgshare01"):
        self.db.execute("INSERT INTO channels VALUES(?,?,?,?,'')",
                        (source, channel, channel, channel.rsplit(".", 1)[0].replace(".", " ")))
        self.db.executemany(
            "INSERT INTO programmes VALUES(?,?,?,?,?,'','A story.',?,0,'{}')",
            [(source, channel, item.start, item.stop, item.title, json.dumps(item.categories))
             for item in programmes])

    def row(self, name, epg_id="", source="epgshare01", category="US | Entertainment", action=""):
        raw = _mapping_row(
            server_id="server_2", stream_id=str(next(self.streams)), channel_name=name, category_name=category,
            epg_id=epg_id or "Generic.Dummy.us", source=source if epg_id else "dummy",
            epg_feed="DUMMY_CHANNELS" if not epg_id else "PANEL" if source == "panel" else "US2")
        raw["action"] = action or (
            "AUTO_DUMMY" if not epg_id else "KEEP_PANEL" if source == "panel" else "AUTO_EPGSHARE")
        return raw

    def connect(self, *raws, names=provider_list_profile.NO_NAMES):
        rows = builder.parse_mapping_csv(_mapping_bytes(list(raws)), {"server_2"}, require_enabled_servers=False)
        finders = builder.guide_finders(rows, CATALOG, names)
        output, counts = builder.connect_west_feeds(rows, self.db, finders=finders, now_epoch=NOW)
        return [("" if row.uses_local_synthetic else row.schedule_channel_key) for row in output], counts, output

    def shown(self, channel):
        return self.db.execute(
            "SELECT start_epoch, stop_epoch, title, description FROM programmes "
            "WHERE source_key='epgshare01' AND channel_key=? ORDER BY 1", (channel,)).fetchall()

    def test_a_west_feed_without_a_listing_gets_the_east_guide_three_hours_later(self):
        self.schedule("VH1.HD.us2", guide(FILMS))
        guides, counts, output = self.connect(self.row("US: VH1", "VH1.HD.us2"), self.row("US: VH1 (West)"))
        self.assertEqual(guides, ["VH1.HD.us2", "VH1.HD.(Pacific).us2"])
        self.assertEqual(counts, {"server_2": {"east-listing-three-hours-later": 1}})
        self.assertEqual(self.shown("VH1.HD.(Pacific).us2"), [
            (start + 3 * HOUR, stop + 3 * HOUR, title, story)
            for start, stop, title, story in self.shown("VH1.HD.us2")])
        self.assertEqual(builder.source_channel_info(self.db, "epgshare01", "VH1.HD.(Pacific).us2")[0],
                         "VH1 HD (Pacific)")
        self.assertEqual(output[1].metadata_evidence["guideConnection"]["movedGuide"], "VH1.HD.us2")

    def test_the_guide_of_the_lists_own_east_feed_tells_the_name(self):
        self.schedule("Turner.Classic.Movies.HD.us2", guide(FILMS))
        rows = [self.row("US: TCM", "Turner.Classic.Movies.HD.us2"), self.row("US: TCM (WEST)")]
        self.assertEqual(self.connect(*rows)[0][1], "Turner.Classic.Movies.HD.(Pacific).us2")

    def test_the_west_feeds_own_listing_comes_first(self):
        self.schedule("TNT.HD.us2", guide(FILMS))
        self.schedule("TNT.HD.(Pacific).us2", guide(FILMS, start=NOW - HOUR))
        self.schedule("Univision.Network.HD.us2", guide(("Live: Futbol", *FILMS)))
        self.schedule("Univision.Network.(Pacific).us2", guide(FILMS))
        guides, counts, _ = self.connect(
            self.row("US: TNT (West)"), self.row("US: Univision", "Univision.Network.HD.us2"),
            self.row("US: Univision (West)"))
        self.assertEqual(guides, ["TNT.HD.(Pacific).us2", "Univision.Network.HD.us2",
                                  "Univision.Network.(Pacific).us2"])
        self.assertEqual(counts, {"server_2": {"own-west-listing": 2}})

    def test_a_guide_with_the_east_feeds_hours_is_put_right(self):
        self.schedule("VH1.HD.us2", guide(FILMS))
        self.schedule("VH1.us", guide(FILMS), source="panel:server_2")
        self.schedule("VH1West.us", guide(FILMS, start=NOW - HOUR), source="panel:server_2")
        self.schedule("Other.us", guide([f"Show {number}" for number in range(12)]), source="panel:server_2")
        rows = [self.row("US: VH1 WEST", "VH1.us", "panel"), self.row("US: VH1 WEST HD", "VH1.HD.us2"),
                self.row("US: VH1 WEST", "VH1West.us", "panel"), self.row("US: VH1 WEST", "Other.us", "panel"),
                self.row("US: VH1 WEST", "VH1.HD.us2", action="APPROVED")]
        guides, counts, _ = self.connect(*rows)
        self.assertEqual(guides, [*["VH1.HD.(Pacific).us2"] * 2, "VH1West.us", "Other.us", "VH1.HD.us2"])
        self.assertEqual(counts, {"server_2": {"east-listing-three-hours-later": 2}})

    def test_live_and_regional_channels_and_other_countries_stay_as_they_are(self):
        self.schedule("ION.Television.HD.us2", guide(("Live: PWHL Hockey", *FILMS)))
        self.schedule("HSN.Home.Shopping.Network.HD.us2", guide(FILMS, categories=("Shopping",)))
        for channel in ("BEK.Sports.HD.us2", "CBC.Toronto.HD.ca2", "Wild.TV.us2", "Virginia.Public.us2",
                        "plex.tv.Bounce.XL.plex"):  # free streaming: one feed for the whole country
            self.schedule(channel, guide(FILMS))
        names = ("US: ION Television (West)", "US: HSN Home Shopping Network (WEST)", "US: Wild West TV",
                 "US: Virginia Public West Virginia", "US: Bounce XL (West)")
        rows = [*map(self.row, names), self.row("US: Bek Sports West", category="US | Sports"),
                self.row("CA: CBC Toronto West", category="CA | Canada")]
        self.assertEqual(self.connect(*rows)[:2], ([""] * 7, {}))

    def test_a_west_listing_that_ran_out_is_filled(self):
        self.schedule("TNT.HD.us2", guide(FILMS))
        self.schedule("TNT.HD.(Pacific).us2", guide(("Old film",), start=NOW - 9 * HOUR))
        guides, _, _ = self.connect(self.row("US: TNT (West)", "TNT.HD.(Pacific).us2"))
        self.assertEqual(guides, ["TNT.HD.(Pacific).us2"])
        self.assertEqual([title for _, _, title, _ in self.shown("TNT.HD.(Pacific).us2")], list(FILMS))


    def test_a_channel_one_hour_later_gets_the_first_ones_guide(self):
        """In any country, and also what is live: the whole channel is sent again."""
        self.schedule("U.and.Eden.uk", guide(("Live: The Eclipse", *FILMS)))
        self.schedule("TF1.fr", guide(FILMS, categories=("News",)))
        self.schedule("Quest.uk", guide(FILMS))
        self.schedule("Legend.uk", guide(FILMS))
        self.schedule("Quest.+1.uk", guide(FILMS, start=NOW - 3 * HOUR))
        names = provider_list_profile.TodaysNames({
            ("uk", ("eden",)): provider_list_profile.TodaysName(("u", "and", "eden"), False),
            ("uk", ("horror", "channel")): provider_list_profile.TodaysName(("legend",), False),
        }, plus_one={("uk", ("u", "and", "eden"))})  # Legend has none: Horror Channel's went to Legend Xtra
        guides, counts, _ = self.connect(
            self.row("UK: Eden +1", category="UK | Documentary"), self.row("FR: TF1+1 HD", category="FRANCE"),
            self.row("UK: Quest +1", category="UK | Documentary"), self.row("UK: Horror Channel +1", category="UK | MOVIES"),
            names=names)
        self.assertEqual(guides, ["U.and.Eden.+1.uk", "TF1.+1.fr", "Quest.+1.uk", ""])
        self.assertEqual(counts, {"server_2": {"first-listing-one-hour-later": 2, "own-west-listing": 1}})
        self.assertEqual([start for start, *_ in self.shown("TF1.+1.fr")],
                         [start + HOUR for start, *_ in self.shown("TF1.fr")])
        self.assertEqual(builder.source_channel_info(self.db, "epgshare01", "TF1.+1.fr")[0], "TF1 +1")

    def test_a_plus_and_a_one_that_are_part_of_the_name(self):
        for channel in ("Discovery+.1.HD.uk", "CANAL+.1.pl", "TF1.fr"):
            self.schedule(channel, guide(FILMS))
        rows = [self.row("UK: DISCOVERY+ 1 HD", category="UK | Sports"), self.row("PL: CANAL+ 1", category="POLAND"),
                self.row("FR: TF1", category="FRANCE"), self.row("UA: 1+1", category="UKRAINE")]
        self.assertEqual(self.connect(*rows)[:2], ([""] * 4, {}))


class ReserveTests(unittest.TestCase):
    def test_the_east_guide_and_the_west_feeds_own_are_reserved(self):
        base = {"server_id": "server_2", "enabled": "TRUE", "category_name": "US | Entertainment"}
        reserved = automatch.learned_list_connection_ids([
            {**base, "channel_name": "US: VH1 (West)", "action": "AUTO_DUMMY", "epg_id": "Generic.Dummy.us"},
            {**base, "channel_name": "US: Univision", "action": "APPROVED", "epg_id": "Univision.Network.HD.us2"},
            {**base, "channel_name": "US: Univision (West)", "action": "AUTO_DUMMY", "epg_id": "Generic.Dummy.us"},
        ], CATALOG)
        self.assertEqual(reserved, {"VH1.HD.us2", "Univision.Network.HD.us2", "Univision.Network.(Pacific).us2"})


if __name__ == "__main__":
    unittest.main()
