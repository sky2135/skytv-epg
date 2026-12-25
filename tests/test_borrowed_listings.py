"""Listings of the guide source that show another channel's programmes."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import borrowed_listings
import build_epg_streaming as builder
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

NOW = 1_800_000_000
HOUR = 3600


def day(title, *, count=40, described=()):
    """Hourly programmes of one channel; ``described`` are the first descriptions."""
    return [(NOW + hour * HOUR, NOW + (hour + 1) * HOUR, f"{title} {hour}", (*described, *[""] * count)[hour])
            for hour in range(count)]


RELIGION = day("Lesson", described=("Zad Academy teaches",) * 4)
ABU_DHABI = day("North Star", described=("News from Syria",) * 3)
ARABIC = {
    **dict.fromkeys(("Zad.TV.ae", "Sat-7.Kids.ae", "Karameesh.ae", "Al.Nas.ae"), RELIGION),
    **dict.fromkeys(("BBC.World.News.HD.ae", "Rotana.Clip.ae", "Mazzika.ae"), day("Review")),
    **dict.fromkeys(("Adala.TV.HD.ae", "Syria.TV.HD.ae", "Suboro.TV.ae", "Aghapy.TV.ae", "Logos.TV.ae"), ABU_DHABI),
    **dict.fromkeys(("Libya.Sport.ae", "Libya.Sport.2.HD.ae"), day("Referee")),
    "Rotana.Cinema.ae": day("Film"), "Jordan.TV.ae": day("Kitchen"),
}
OTHERS = {
    "BBC.News.ie": day("Review", count=20), "Rotana.Clip.fr": day("Song"),
    # Two stations of one owner, in a feed where hardly any others share programmes.
    "KBTV-DT.us_locals1": day("Rerun"), "WPMI-DT.us_locals1": day("Rerun"),
    **{f"WAB{letter}-DT.us_locals1": day(f"Local {letter}") for letter in "CDEFG"},
}


class BorrowedListingTests(unittest.TestCase):
    def test_programmes_that_strangers_share_belong_to_the_channel_that_can_show_it(self):
        found = borrowed_listings.borrowed({**ARABIC, **OTHERS})
        self.assertEqual(found, {
            **dict.fromkeys(("Sat-7.Kids.ae", "Karameesh.ae", "Al.Nas.ae"), "Zad.TV.ae"),  # they name it
            **dict.fromkeys(("Rotana.Clip.ae", "Mazzika.ae"), "BBC.World.News.HD.ae"),  # as another feed lists it
            # Nobody's: a report about Syria doesn't make them Syria TV's.
            **dict.fromkeys(("Adala.TV.HD.ae", "Syria.TV.HD.ae", "Suboro.TV.ae", "Aghapy.TV.ae", "Logos.TV.ae"), ""),
        })

    def test_a_feed_with_programmes_of_its_own_is_believed(self):
        own = {f"Channel{number}.Own.ae": day(f"Show {number}") for number in range(14)}
        self.assertEqual(borrowed_listings.borrowed({**ARABIC, **own}), {})

    def test_a_few_listings_prove_nothing(self):
        few = {epg_id: programmes for epg_id, programmes in ARABIC.items() if programmes is ABU_DHABI}
        self.assertEqual(borrowed_listings.borrowed(few), {})
        short = {epg_id: programmes[:5] for epg_id, programmes in ARABIC.items()}
        self.assertEqual(borrowed_listings.borrowed(short), {})


class BuilderTests(unittest.TestCase):
    def test_channels_on_such_a_listing_get_a_placeholder_until_a_better_guide_is_found(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = builder.create_database(Path(temp.name) / "test.sqlite")
        self.addCleanup(db.close)
        for epg_id, programmes in {**ARABIC, **OTHERS}.items():
            db.execute("INSERT INTO channels VALUES(?,?,?,?,?)", ("epgshare01", epg_id, epg_id, epg_id, ""))
            db.executemany("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)", [
                ("epgshare01", epg_id, start, stop, title, "", text, "[]", 0, "{}")
                for start, stop, title, text in programmes])
        raws = []
        for index, (name, epg_id, action) in enumerate((
            ("AR: SAT-7 KIDS", "Sat-7.Kids.ae", "MANUAL"), ("AR: ZAD TV", "Zad.TV.ae", "AUTO_EPGSHARE"),
            ("AR: ROTANA CLIP", "Rotana.Clip.ae", "AUTO_EPGSHARE"),
        )):
            raws.append({**_mapping_row(
                server_id="server_2", stream_id=str(index + 1), channel_name=name, category_name="ARABIC",
                epg_id=epg_id, source="epgshare01", epg_feed="ALL_SOURCES1"), "action": action})
        rows = builder.parse_mapping_csv(_mapping_bytes(raws), {"server_2"}, require_enabled_servers=False)
        self.assertEqual(builder.drop_borrowed_listings(rows, db, now_epoch=NOW), {
            "feeds": {"ae": 10}, "placeholderRows": 2,
            "programmesOf": {"BBC.World.News.HD.ae": 2, "Zad.TV.ae": 3, "unknown": 5}})
        reason = builder.BORROWED_LISTING_RUNTIME_REASON
        self.assertEqual([row.runtime_synthetic_reason for row in rows], [reason, "", reason])
        self.assertEqual([row.uses_local_synthetic for row in rows], [True, False, True])
        self.assertIn(reason, builder.WITHHELD_GUIDE_REASONS)
        left = {channel for (channel,) in db.execute("SELECT DISTINCT channel_key FROM programmes")}
        self.assertEqual(left, ({*ARABIC} | {*OTHERS}) - {
            "Sat-7.Kids.ae", "Karameesh.ae", "Al.Nas.ae", "Rotana.Clip.ae", "Mazzika.ae", "Adala.TV.HD.ae",
            "Syria.TV.HD.ae", "Suboro.TV.ae", "Aghapy.TV.ae", "Logos.TV.ae"})
        catalog = [*ARABIC, *OTHERS, "Rotana.Clip.HD.ae"]
        db.executemany("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)", [
            ("epgshare01", "Rotana.Clip.HD.ae", start, stop, title, "", "", "[]", 0, "{}")
            for start, stop, title, _ in day("Song")])
        rows, _ = builder.apply_guide_repairs(
            rows, db, finders=builder.guide_finders(rows, catalog), now_epoch=NOW)
        self.assertEqual([row.schedule_channel_key for row in rows if not row.uses_local_synthetic],
                         ["Zad.TV.ae", "Rotana.Clip.HD.ae"])


if __name__ == "__main__":
    unittest.main()
