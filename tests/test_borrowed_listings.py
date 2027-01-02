"""Listings of the guide source that show another channel's programmes."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import quoteattr

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import borrowed_listings
import build_epg_streaming as builder
from epg_selection_spool import copy_and_open_verified_spool
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row
from tests.test_epg_spool_reuse import NOW, create_spool, stamp

HOUR = 3600


def day(title, *, count=40):
    """Hourly programmes of one channel."""
    return [(NOW + hour * HOUR, NOW + (hour + 1) * HOUR, f"{title} {hour}") for hour in range(count)]


# In the source's order. A channel without programmes there has the next one's.
ARABIC = {
    **dict.fromkeys(("Karameesh.ae", "Sat-7.Kids.ae", "Zad.TV.ae"), day("Lesson")),
    "Jordan.TV.ae": day("Kitchen"),
    **dict.fromkeys(("Rotana.Clip.ae", "Mazzika.ae", "BBC.World.News.HD.ae"), day("Review")),
    **dict.fromkeys(("CNN.International.ae", "France.24.English.ae"), day("Reporters")),
    **dict.fromkeys(("Zamalek.TV.ae", "Libya.Sport.ae", "Libya.Sport.2.HD.ae", "Alkass.One.HD.ae"), day("Referee")),
    **dict.fromkeys(("Nile.Comedy.ae", "Nile.Drama.ae"), day("Episode")),
    **dict.fromkeys(("One.TV.ae", "Al.Mamlaka.TV.HD.ae"), day("Kingdom")),
    "One.Tv.ae": day("Dubai Today"), "Rotana.Cinema.ae": day("Film"),
}
OTHERS = {
    "BBC.News.ie": day("Review", count=20), "FRANCE.24.HD.uk": day("Reporters", count=20),
    "Rotana.Clip.fr": day("Song"),
    # Two stations of one owner, in a feed where hardly any others share programmes.
    "KBTV-DT.us_locals1": day("Rerun"), "WPMI-DT.us_locals1": day("Rerun"),
    **{f"WAB{letter}-DT.us_locals1": day(f"Local {letter}") for letter in "CDEFGHIJKLM"},
}
OWNERS = {
    **dict.fromkeys(("Karameesh.ae", "Sat-7.Kids.ae"), "Zad.TV.ae"),
    **dict.fromkeys(("Rotana.Clip.ae", "Mazzika.ae"), "BBC.World.News.HD.ae"),
    "CNN.International.ae": "France.24.English.ae",
    **dict.fromkeys(("Zamalek.TV.ae", "Libya.Sport.ae", "Libya.Sport.2.HD.ae"), "Alkass.One.HD.ae"),
    "Nile.Comedy.ae": "Nile.Drama.ae", "One.TV.ae": "Al.Mamlaka.TV.HD.ae",
    # Lebanon's One TV borrows, Dubai's doesn't, and "One TV" may be either.
    "One.Tv.ae": "",
}


def runs(listings):
    return borrowed_listings.repeating_feeds({epg_id: (len(x), tuple(x)) for epg_id, x in listings.items()})


class BorrowedListingTests(unittest.TestCase):
    def test_programmes_belong_to_the_last_of_the_neighbours_that_show_them(self):
        listings = {**ARABIC, **OTHERS}
        repeated = runs(listings)
        self.assertEqual({feed: len(found) for feed, found in repeated.items()}, {"ae": 6})
        self.assertEqual(borrowed_listings.borrowed(repeated["ae"], listings), OWNERS)

    def test_a_channel_that_was_not_read_can_own_them(self):
        listings = {**ARABIC, **OTHERS}
        read = {epg_id: x for epg_id, x in listings.items() if epg_id not in {"Zad.TV.ae", "Alkass.One.HD.ae"}}
        self.assertEqual(borrowed_listings.borrowed(runs(listings)["ae"], read), OWNERS)

    def test_the_place_proves_nothing_when_other_feeds_do_not_confirm_it(self):
        listings = {**ARABIC, **OTHERS, "FRANCE.24.HD.uk": day("Other")}
        found = borrowed_listings.borrowed(runs(listings)["ae"], listings)
        self.assertEqual((found["Rotana.Clip.ae"], found["Zad.TV.ae"], found["Karameesh.ae"]),
                         ("BBC.World.News.HD.ae", "", ""))
        # The first of each run instead of the last: the source works differently now.
        turned = {**dict(reversed(ARABIC.items())), **OTHERS}
        found = borrowed_listings.borrowed(runs(turned)["ae"], turned)
        self.assertNotIn("BBC.World.News.HD.ae", found)
        self.assertEqual((found["Rotana.Clip.ae"], found["Karameesh.ae"]), ("BBC.World.News.HD.ae", ""))

    def test_a_few_repeats_do_not_make_a_feed_borrow(self):
        own = {f"Channel{number}.Own.ae": day(f"Show {number}") for number in range(60)}
        few = {epg_id: ARABIC[epg_id] for epg_id in ("Karameesh.ae", "Zad.TV.ae", "Mazzika.ae", "BBC.World.News.HD.ae")}
        short = {epg_id: programmes[:5] for epg_id, programmes in ARABIC.items()}
        for listings in ({**ARABIC, **own}, few, short):
            self.assertEqual(runs(listings), {})

    def test_the_plus_one_channel_tells_which_listing_of_a_name_is_right(self):
        """On 25 December 2026 "U.and.Gold.uk" listed the radio station Gold."""
        comedy, radio = day("Bottom"), day("Gold Radio Through the Night")
        later = [(start + HOUR, stop + HOUR, title) for start, stop, title in comedy]
        listings = {"U.and.Gold.uk": radio, "U.and.GOLD.HD.uk": comedy, "U.and.GOLD+1.uk": later}
        self.assertEqual(borrowed_listings.disowned(listings), {"U.and.Gold.uk"})
        for name, changed in {
            "the +1 repeats neither": {"U.and.GOLD+1.uk": day("Repairs")},
            "both show the same": {"U.and.Gold.uk": comedy},
            "too few programmes": {"U.and.Gold.uk": radio[:5]},
            "another country's": {"U.and.GOLD+1.uk": [], "U.and.GOLD+1.ie": later},
        }.items():
            with self.subTest(name):
                self.assertEqual(borrowed_listings.disowned({**listings, **changed}), set())
        self.assertEqual(borrowed_listings.disowned({"Dave.uk": radio, "Dave+1.uk": later}), set())

    def test_a_listing_that_was_seen_with_another_channels_programmes(self):
        listings = {"Al.Hayah.Mosalsalat.ae": day("Episode"), "Nile.Drama.ae": day("Episode")}
        self.assertEqual(borrowed_listings.disowned(listings), {"Al.Hayah.Mosalsalat.ae"})

    def test_from_the_source_through_the_sealed_selection_to_the_builder(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        source = {**ARABIC, **OTHERS, "Rotana.Clip.HD.ae": day("Song")}
        wanted = tuple(epg_id for epg_id in source if epg_id not in {"Zad.TV.ae", "Mazzika.ae"})
        source_path, spool_path = create_spool(Path(temp.name), wanted, document="<tv>" + "".join(
            f"<channel id={quoteattr(epg_id)}><display-name>x</display-name></channel>" for epg_id in source
        ) + "".join(
            f"<programme channel={quoteattr(epg_id)} start=\"{stamp(start - NOW)}\" stop=\"{stamp(stop - NOW)}\">"
            f"<title>{title}</title></programme>"
            for epg_id, programmes in source.items() for start, stop, title in programmes) + "</tv>")
        spool = copy_and_open_verified_spool(
            source=spool_path, destination=Path(temp.name) / "builder.sqlite3",
            expected_source_sha256=builder.sha256_file(source_path),
            expected_source_bytes=source_path.stat().st_size,
            required_ids=wanted, required_window_start=NOW, consumer_epoch=NOW)
        db = spool.connection
        self.addCleanup(db.close)
        self.assertEqual(spool.repeated_listings["ae"][0], ["Karameesh.ae", "Sat-7.Kids.ae", "Zad.TV.ae"])
        raws = [{**_mapping_row(
            server_id="server_2", stream_id=str(index), channel_name=name, category_name="ARABIC",
            epg_id=epg_id, source="epgshare01", epg_feed="ALL_SOURCES1"), "action": action}
            for index, (name, epg_id, action) in enumerate((
                ("AR: SAT-7 KIDS", "Sat-7.Kids.ae", "MANUAL"), ("AR: AL KASS ONE", "Alkass.One.HD.ae", "AUTO_EPGSHARE"),
                ("AR: ROTANA CLIP", "Rotana.Clip.ae", "AUTO_EPGSHARE"),
            ), 1)]
        rows = builder.parse_mapping_csv(_mapping_bytes(raws), {"server_2"}, require_enabled_servers=False)
        self.assertEqual(
            builder.drop_borrowed_listings(rows, db, repeated=spool.repeated_listings, now_epoch=NOW), {
                "feeds": {"ae": 11}, "placeholderRows": 2, "programmesOf": {
                    "Al.Mamlaka.TV.HD.ae": 1, "Alkass.One.HD.ae": 3, "BBC.World.News.HD.ae": 2,
                    "France.24.English.ae": 1, "Nile.Drama.ae": 1, "Zad.TV.ae": 2, "unknown": 1}})
        reason = builder.BORROWED_LISTING_RUNTIME_REASON
        self.assertEqual([row.runtime_synthetic_reason for row in rows], [reason, "", reason])
        self.assertEqual([row.uses_local_synthetic for row in rows], [True, False, True])
        self.assertIn(reason, builder.WITHHELD_GUIDE_REASONS)
        left = {channel for (channel,) in db.execute("SELECT DISTINCT channel_key FROM programmes")}
        self.assertEqual(left, {*wanted} - {*OWNERS})
        rows, _ = builder.apply_guide_repairs(
            rows, db, finders=builder.guide_finders(rows, source), now_epoch=NOW)
        self.assertEqual([row.schedule_channel_key for row in rows if not row.uses_local_synthetic],
                         ["Alkass.One.HD.ae", "Rotana.Clip.HD.ae"])


if __name__ == "__main__":
    unittest.main()
