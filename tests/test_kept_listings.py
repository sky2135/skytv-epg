from __future__ import annotations

import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_epg_streaming as builder  # noqa: E402
import kept_listings  # noqa: E402
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row  # noqa: E402
from tests.test_source_clock import DAY, GAMES, HOUR, MIDNIGHT, OTHER_SOURCES, schedule  # noqa: E402

# The afternoon in North America, the evening in Mecca.
NOW = MIDNIGHT + 21 * HOUR


def kept(rows):
    return [(start, stop, title, "", "", "[]", 0, "{}") for start, stop, title in rows]


class KeptListingTests(unittest.TestCase):
    maxDiff = None
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.db = builder.create_database(self.folder / "test.sqlite")
        self.addCleanup(self.db.close)

    def insert(self, channel, rows, source="epgshare01"):
        self.db.executemany(
            "INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)",
            [(source, channel, *programme) for programme in kept(rows)],
        )

    def rows(self, channel):
        return self.db.execute(
            "SELECT start_epoch, stop_epoch, title FROM programmes WHERE channel_key = ? ORDER BY start_epoch",
            (channel,),
        ).fetchall()

    def bridge(self, listings, *channels, **source):
        return kept_listings.bridge(
            self.db, {channel: kept(rows) for channel, rows in listings.items()}, channels or set(listings), now=NOW,
            **source)

    def test_the_older_listing_fills_the_time_until_the_new_one_begins(self):
        older = schedule("One", "Arsenal vs Chelsea", "Miami vs Boston")
        renewed = [row for row in older if row[0] >= NOW + 4 * HOUR] + [(older[-1][1], older[-1][1] + HOUR, "Late show")]
        self.insert("One.bein", renewed)
        added = self.bridge({"One.bein": older})
        shown = self.rows("One.bein")
        self.assertEqual(shown, [row for row in older if row[1] > NOW - 6 * HOUR] + renewed[-1:])
        self.assertEqual(added, {"One.bein": len(shown) - len(renewed)})
        self.assertTrue(any(start <= NOW < stop for start, stop, _ in shown))

    def test_the_last_older_programme_ends_where_the_new_listing_begins(self):
        self.insert("One.bein", [(NOW + 2 * HOUR, NOW + 4 * HOUR, "News")])
        self.bridge({"One.bein": [(NOW - HOUR, NOW + 3 * HOUR, "Talk"), (NOW - HOUR, NOW + 5 * HOUR, "Talk")]})
        self.assertEqual(self.rows("One.bein"), [
            (NOW - HOUR, NOW + 2 * HOUR, "Talk"), (NOW + 2 * HOUR, NOW + 4 * HOUR, "News")])

    def test_listings_that_do_not_agree_are_not_joined(self):
        """One of the two stands on the wrong day."""
        older = schedule("One", "Arsenal vs Chelsea", "Miami vs Boston")
        renewed = [(start + DAY, stop + DAY, title) for start, stop, title in older if start + DAY >= NOW + 4 * HOUR]
        self.insert("One.bein", renewed)
        self.assertEqual(self.bridge({"One.bein": older}), {})
        self.assertEqual(self.rows("One.bein"), renewed)

    def test_a_channel_without_a_proven_listing_keeps_the_older_one_to_its_end(self):
        older = schedule("One", "Arsenal vs Chelsea")
        self.bridge({"One.bein": older, "Unwanted.bein": older}, "One.bein")
        self.assertEqual(self.rows("One.bein"), [row for row in older if row[1] > NOW - 6 * HOUR])
        self.assertEqual(self.rows("Unwanted.bein"), [])
        # Days later nothing of it is left.
        self.assertEqual(kept_listings.bridge(self.db, {"Two.bein": kept(older)}, {"Two.bein"}, now=NOW + 4 * DAY), {})

    # Discovery Channel of South Africa, 26 December 2026: the renewed listing lacked the hours from midnight there.
    DISCOVERY = [
        (NOW - HOUR, NOW + HOUR, "Gold Rush"), (NOW + HOUR, NOW + 2 * HOUR, "Lone Star Law"),
        (NOW + 2 * HOUR, NOW + 4 * HOUR, "Homestead Rescue"), (NOW + 4 * HOUR, NOW + 6 * HOUR, "Naked And Afraid XL"),
        (NOW + 6 * HOUR, NOW + 7 * HOUR, "Meet The Penguins"), (NOW + 7 * HOUR, NOW + 8 * HOUR, "Auction Kings")]

    def test_hours_in_the_middle_of_a_listing_are_filled(self):
        renewed = [self.DISCOVERY[0], *self.DISCOVERY[4:]]
        self.insert("Discovery.Channel.HD.za", renewed)
        self.assertEqual(self.bridge({"Discovery.Channel.HD.za": self.DISCOVERY}), {"Discovery.Channel.HD.za": 3})
        self.assertEqual(self.rows("Discovery.Channel.HD.za"), self.DISCOVERY)

    def test_a_few_minutes_between_two_programmes_are_no_hole(self):
        renewed = [(start, stop - HOUR // 4, title) for start, stop, title in self.DISCOVERY]
        self.insert("Discovery.Channel.HD.za", renewed)
        older = [*self.DISCOVERY, (NOW + HOUR - HOUR // 4, NOW + HOUR, "Advertising")]
        self.assertEqual(self.bridge({"Discovery.Channel.HD.za": older}), {})
        self.assertEqual(self.rows("Discovery.Channel.HD.za"), renewed)

    def test_a_provider_that_leaves_a_channel_out_or_breaks_off(self):
        """Its next guide has the channel again. The same name in another source is another listing."""
        self.insert("SeriesPlus.ca", self.DISCOVERY[:1], source="panel:server_3")
        self.insert("SeriesPlus.ca", self.DISCOVERY[3:4])
        older = {"SeriesPlus.ca": self.DISCOVERY, "Showcase.ca": self.DISCOVERY}
        self.assertEqual(self.bridge(older, source_key="panel:server_3"), {"SeriesPlus.ca": 5, "Showcase.ca": 6})
        self.assertEqual(self.rows("Showcase.ca"), self.DISCOVERY)
        self.assertEqual(self.db.execute(
            "SELECT source_key, COUNT(*) FROM programmes WHERE channel_key='SeriesPlus.ca' GROUP BY 1 ORDER BY 1"
        ).fetchall(), [("epgshare01", 1), ("panel:server_3", 6)])

    def test_the_file_holds_what_is_still_to_come(self):
        picture = '{"icon":"https://example.org/x.png","previouslyShown":{}}'
        self.db.executemany("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)", [
            ("epgshare01", "One.bein", NOW - 2 * HOUR, NOW, "Over", "", "", "[]", 0, "{}"),
            ("epgshare01", "One.bein", NOW + 60 * HOUR, NOW + 61 * HOUR, "سباق الخيل", "Final", "Live.", '["الرياضة"]', 60, picture),
            ("epgshare01", "Film.za", NOW, NOW + HOUR, "Speed", "", "A bus must not slow down.", '["Film"]', 60, picture),
            ("epgshare01", "Film.za", NOW + 60 * HOUR, NOW + 61 * HOUR, "Too far ahead", "", "", "[]", 0, "{}"),
            ("epgshare01", "Unused.za", NOW, NOW + HOUR, "News", "", "", "[]", 0, "{}"),
            ("panel:server_2", "One.bein", NOW, NOW + HOUR, "Premier League Football", "", "Everton v Leeds.", "[]", 7, "{}"),
        ])
        told = kept_listings.remember(
            self.db, now=NOW, whole={("epgshare01", "One.bein")}, needs_summary=builder.summary_tells_a_game)
        used = {("epgshare01", "One.bein"), ("epgshare01", "Film.za"), ("panel:server_2", "One.bein"), ("synthetic:1", "x")}
        path = self.folder / kept_listings.FILE_NAME
        path.write_bytes(kept_listings.file_bytes(told, used))
        self.assertEqual(path.read_bytes(), kept_listings.file_bytes(told, sorted(used)))
        self.assertEqual(kept_listings.read(path), {
            "epgshare01": {
                "One.bein": [(NOW + 60 * HOUR, NOW + 61 * HOUR, "سباق الخيل", "Final", "Live.", '["الرياضة"]', 60, picture)],
                "Film.za": [(NOW, NOW + HOUR, "Speed", "", "", '["Film"]', 0, '{"previouslyShown":{}}')]},
            # Only the summary says who plays.
            "panel:server_2": {"One.bein": [
                (NOW, NOW + HOUR, "Premier League Football", "", "Everton v Leeds.", "[]", 0, "{}")]}})

    def test_an_unreadable_file_counts_as_none(self):
        path = self.folder / kept_listings.FILE_NAME
        self.assertEqual(kept_listings.read(None), {})
        self.assertEqual(kept_listings.read(path), {})
        good = [NOW, NOW + HOUR, "News", "", "", [], 0, {}]
        for payload in ([], {}, {"schemaVersion": 3, "listings": {}}, {"schemaVersion": 1, "listings": []},
                        {"schemaVersion": 2, "listings": {"epgshare01": {"One.bein": [good, [NOW, NOW + HOUR]]}}},
                        {"schemaVersion": 2, "listings": {"epgshare01": {"One.bein": [good + [1]]}}},
                        {"schemaVersion": 1, "listings": {"One.bein": [good[:2]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [good, [NOW, NOW, "News", "", "", [], 0, {}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [[NOW, NOW + HOUR, None, "", "", [], 0, {}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [[NOW, NOW + HOUR, "News", "", "", {}, 0, {}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [[NOW, NOW + HOUR, "News", "", "", [5], 0, {}]]}},
                        # Details that this build doesn't know would stop it later.
                        {"schemaVersion": 1, "listings": {"One.bein": [good[:7] + [{"former": "x"}]]}},
                        {"schemaVersion": 1, "listings": {"One.bein": [good[:7] + [{"icon": "file:///x"}]]}}):
            with self.subTest(payload=payload):
                path.write_bytes(gzip.compress(json.dumps(payload).encode()))
                self.assertEqual(kept_listings.read(path), {})
        whole = gzip.compress(json.dumps({"schemaVersion": 1, "listings": {"One.bein": [good]}}).encode())
        path.write_bytes(whole)
        self.assertEqual(list(kept_listings.read(path)["epgshare01"]), ["One.bein"])
        for broken in (b"", b"<html>404</html>", whole[:-12]):
            with self.subTest(broken=broken[:10]):
                path.write_bytes(broken)
                self.assertEqual(kept_listings.read(path), {})


class RenewedSourceBuildTests(unittest.TestCase):
    CHANNELS = {
        "One.bein": ("Arsenal vs Chelsea", "Miami vs Boston", "Genoa vs Torino"),
        "Two.bein": ("Leeds vs Everton", "Hull City vs Liverpool"),
        "Three.bein": ("Fulham vs Burnley", "Lazio vs Napoli"),
        "Four.bein": ("Sunderland vs Derby",),
    }

    def source(self, path, listings):
        moment = lambda epoch: datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y%m%d%H%M%S +0000")
        with gzip.open(path, "wt", encoding="utf-8") as handle:
            handle.write("<tv>")
            for channel in listings:
                handle.write(f'<channel id="{channel}"><display-name>{channel}</display-name></channel>')
            for channel, rows in listings.items():
                for start, stop, title in rows:
                    handle.write(f'<programme start="{moment(start)}" stop="{moment(stop)}" channel="{channel}">'
                                 f"<title>{title}</title></programme>")
            handle.write("</tv>")

    def test_a_build_after_the_renewal_still_knows_what_is_on(self):
        real = {channel: schedule(channel, *games) for channel, games in self.CHANNELS.items()}
        others = {f"Sports.{source}": [
            (MIDNIGHT + start, MIDNIGHT + start + 2 * HOUR, game) for game, start in GAMES.items()
        ] for source in OTHER_SOURCES}
        # The faults of beIN's listing: Mecca times under another time zone.
        early = lambda rows: [(start + 2 * HOUR, stop + 2 * HOUR, title) for start, stop, title in rows]
        renewed = {channel: [row for row in rows if channel != "One.bein" or row[0] >= NOW + 5 * HOUR]
                   for channel, rows in real.items()}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mapping = root / "mapping.csv"
            mapping.write_bytes(_mapping_bytes([
                _mapping_row(server_id="server_1", stream_id=str(number), channel_name=name,
                             category_name="Sports", epg_id=name)
                for number, name in enumerate([*real, *others], start=1)
            ]))

            def build(name, listings, now, *more):
                self.source(root / f"{name}.xml.gz", {**{c: early(rows) for c, rows in listings.items()}, **others})
                with mock.patch.object(builder, "download_panel_xmltv", side_effect=AssertionError("unexpected download")):
                    self.assertEqual(builder.main([
                        "--mapping-file", str(mapping), "--all-source-file", str(root / f"{name}.xml.gz"),
                        "--public-dir", str(root / name), "--work-dir", str(root / f"work-{name}"),
                        "--icon-config", str(root / "no-icons.csv"), "--servers", "server_1",
                        "--now-epoch", str(now), *more,
                    ]), 0)
                with gzip.open(root / name / "EPG" / "server_1_epg_v2.json.gz", "rt", encoding="utf-8") as handle:
                    programmes = json.load(handle)["programmes"].get("ALL_SOURCES1::One.bein", [])
                return [row["title"] for row in programmes if row["start"] <= now < row["stop"]]

            on = [title for start, stop, title in real["One.bein"] if start <= NOW < stop]
            self.assertEqual(build("before", real, NOW - HOUR), [
                title for start, stop, title in real["One.bein"] if start <= NOW - HOUR < stop])
            self.assertEqual(build("alone", renewed, NOW), [])
            memory = root / "before" / "EPG" / kept_listings.FILE_NAME
            self.assertEqual(build("after", renewed, NOW, "--kept-listings", str(memory)), on)
            # What was filled in is remembered too, until the new listing begins.
            memory = root / "after" / "EPG" / kept_listings.FILE_NAME
            self.assertIn(on[0], [row[2] for row in kept_listings.read(memory)["epgshare01"]["One.bein"]])

    def test_a_guide_keeps_the_hours_that_its_sources_leave_out(self):
        day = [(NOW + hour * HOUR, NOW + (hour + 1) * HOUR, f"Film {hour}") for hour in range(-4, 12)]
        night = [row for row in day if not NOW - HOUR <= row[0] < NOW + 6 * HOUR]
        channels = {"1": ("server_1", "Discovery.za", "epgshare01"), "2": ("server_1", "Wrong.za", "epgshare01"),
                    "3": ("server_3", "SeriesPlus.ca", "panel"), "4": ("server_3", "Other.ca", "panel")}

        def take_out(rows, connection, **_):
            """What the last guide said of a listing that turns out to be wrong must not come back."""
            connection.execute("DELETE FROM programmes WHERE channel_key='Wrong.za' AND start_epoch >= ?", (NOW - HOUR,))
            return {}

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mapping = root / "mapping.csv"
            mapping.write_bytes(_mapping_bytes([
                _mapping_row(server_id=server_id, stream_id=stream, channel_name=name, category_name="Films",
                             epg_id=name, source=source, epg_feed="ALL_SOURCES1" if source == "epgshare01" else "PANEL")
                for stream, (server_id, name, source) in channels.items()
            ]))

            def build(name, now, discovery, series_plus, *more):
                """The film that each channel shows at that hour, in the app's guide and in TiviMate's."""
                self.source(root / f"{name}.xml.gz", {"Discovery.za": discovery, "Wrong.za": day})
                self.source(root / f"{name}.panel.gz", {"Other.ca": day, **series_plus})
                (root / f"{name}.panel").write_bytes(gzip.decompress((root / f"{name}.panel.gz").read_bytes()))
                self.assertEqual(builder.main([
                    "--mapping-file", str(mapping), "--all-source-file", str(root / f"{name}.xml.gz"),
                    "--panel-file", f"server_3={root / name}.panel", "--public-dir", str(root / name),
                    "--work-dir", str(root / f"work-{name}"), "--icon-config", str(root / "no-icons.csv"),
                    "--servers", "server_1", "server_3", "--now-epoch", str(now), *more,
                ]), 0)
                shown = {}
                for stream, (server_id, _name, _source) in channels.items():
                    with gzip.open(root / name / "EPG" / f"{server_id}_epg.json.gz", "rt", encoding="utf-8") as handle:
                        guide = json.load(handle)
                    shown[stream] = [title for start, stop, title in guide["programmes"].get(guide["streamToEpg"][stream], [])
                                     if start <= now < stop]
                return shown

            hours_before = NOW - 3 * HOUR
            self.assertEqual(build("before", hours_before, day, {"SeriesPlus.ca": day}), dict.fromkeys("1234", ["Film -3"]))
            memory = root / "before" / "EPG" / kept_listings.FILE_NAME
            with mock.patch.object(builder, "drop_borrowed_listings", side_effect=take_out):
                self.assertEqual(build("alone", NOW, night, {}), {"1": [], "2": [], "3": [], "4": ["Film 0"]})
                self.assertEqual(build("after", NOW, night, {}, "--kept-listings", str(memory)),
                                 {"1": ["Film 0"], "2": [], "3": ["Film 0"], "4": ["Film 0"]})

    def test_a_provider_s_listing_that_is_over_goes_on_as_in_the_last_guide(self):
        films = [(NOW + hour * HOUR, NOW + (hour + 1) * HOUR, f"Film {'ABCDEFGHIJ'[hour % 10] * 3} {hour}") for hour in range(-12, 44)]
        own = films[:10]  # until two hours before NOW
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "source.txt").touch()
            (root / "mapping.csv").write_bytes(_mapping_bytes([_mapping_row(
                server_id="server_3", stream_id="281263", channel_name="IN - SONY MAX EU", category_name="INDIA",
                epg_id="SonyMax.uk", source="panel", epg_feed="PANEL")]))
            self.source(root / "panel.gz", {"SonyMax.uk": own})
            (root / "panel").write_bytes(gzip.decompress((root / "panel.gz").read_bytes()))

            def build(name, now, listing, *more):
                self.source(root / f"{name}.xml.gz", {"Sony.Max.uk": listing})
                with mock.patch.object(builder, "read_guide_catalog_ids", return_value=("Sony.Max.uk",)):
                    self.assertEqual(builder.main([
                        "--mapping-file", str(root / "mapping.csv"), "--all-source-file", str(root / f"{name}.xml.gz"),
                        "--all-source-catalog-file", str(root / "source.txt"), "--panel-file", f"server_3={root / 'panel'}",
                        "--public-dir", str(root / name), "--work-dir", str(root / f"work-{name}"),
                        "--icon-config", str(root / "no-icons.csv"), "--servers", "server_3", "--now-epoch", str(now), *more,
                    ]), 0)
                guide = json.loads(gzip.decompress((root / name / "EPG" / "server_3_epg.json.gz").read_bytes()))
                epg_id = guide["streamToEpg"]["281263"]
                return epg_id, [title for start, stop, title in guide["programmes"].get(epg_id, []) if start <= now < stop]

            key = "PANEL::SonyMax.uk"
            self.assertEqual(build("before", NOW - HOUR, films), (key, [films[11][2]]))
            renewed = films[11:]  # EPGShare's next file begins later, so the two have no hour in common.
            self.assertEqual(build("alone", NOW, renewed), (key, []))
            memory = root / "before" / "EPG" / kept_listings.FILE_NAME
            self.assertEqual(build("after", NOW, renewed, "--kept-listings", str(memory)), (key, [films[12][2]]))
            # And so on, as long as the provider's guide stays as it is.
            memory = root / "after" / "EPG" / kept_listings.FILE_NAME
            self.assertEqual(build("later", NOW + 20 * HOUR, films[31:], "--kept-listings", str(memory)), (key, [films[32][2]]))
            self.assertEqual(kept_listings.read(root / "later" / "EPG" / kept_listings.FILE_NAME)["panel:server_3"]["SonyMax.uk"][-1][:3],
                             films[-1])


if __name__ == "__main__":
    unittest.main()
