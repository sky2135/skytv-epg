"""One entry per guide in TiviMate's file: every channel still finds its guide."""
from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

for folder in ("scripts", "tests"):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / folder))
import build_epg_streaming as builder
import tivimate_entries
from test_provider_alias_priority import NOW, add_schedule, mapping_rows

Channel = tivimate_entries.PlaylistChannel
ESPN, ESPN2 = ("epgshare01", "ESPN.us"), ("epgshare01", "ESPN2.us")


def entry(channel_id, guide, *names, kind="channel_name"):
    return builder.XmlEntry(channel_id, set(names) or {channel_id}, *guide, "", (), kind, 0)


def by_id(*entries):
    return {item.channel_id: item for item in entries}


def found(entries, playlist_id, name):
    """What TiviMate shows for a channel of the playlist: the ID goes before the name."""
    places = tivimate_entries.found_in(entries)
    item = entries.get(playlist_id) or places.get(name)
    return (item.source_key, item.channel_key) if item else None


class OneEntryPerGuideTests(unittest.TestCase):
    copies = by_id(
        entry("ESPN.us", ESPN, "ESPN", "US: ESPN HD", kind="canonical_epg_id"),
        entry("US: ESPN HD", ESPN, "US: ESPN HD", "ESPN"), entry("US: ESPN FHD", ESPN, "US: ESPN FHD", "ESPN"),
        entry("US: ESPN HD (H)", ESPN, "US: ESPN HD", kind="provider_epg_id_alias"),
        entry("US: ESPN FHD (H)", ESPN, "US: ESPN FHD", kind="provider_epg_id_alias"),
    )

    def test_all_copies_of_a_channel_find_the_one_entry_by_their_name(self):
        channels = [Channel("US: ESPN HD (H)", "US: ESPN HD", ESPN), Channel("US: ESPN FHD (H)", "US: ESPN FHD", ESPN),
                    Channel("", "US: ESPN FHD", ESPN)]
        kept = tivimate_entries.one_entry_per_guide(self.copies, channels)
        self.assertEqual(list(kept), ["ESPN.us"])
        self.assertEqual(kept["ESPN.us"].display_names, {"ESPN", "US: ESPN HD", "US: ESPN FHD"})
        for channel in channels:
            self.assertEqual(found(kept, channel.playlist_id, channel.name), ESPN)
        self.assertEqual(self.copies["ESPN.us"].display_names, {"ESPN", "US: ESPN HD"})  # the caller's own stay as they are

    def test_the_playlists_own_ids_stay(self):
        """A renamed channel is found by its ID, and one that only the viewer's account gets."""
        entries = {**self.copies, **by_id(entry("espn.hd", ESPN, "US: ESPN HD", kind="provider_epg_id_alias"),
                                          entry("espn.uk", ESPN, "UK: ESPN", kind="provider_epg_id_alias"))}
        kept = tivimate_entries.one_entry_per_guide(entries, [
            Channel("espn.hd", "US: ESPN HD", ESPN), Channel("espn.uk", "UK: ESPN", ESPN), Channel("", "US: ESPN FHD", ESPN)])
        self.assertEqual(set(kept), {"espn.hd", "espn.uk"})
        for playlist_id, name in (("espn.hd", "Renamed since"), ("espn.uk", "SPORTS | ESPN 4K"), ("", "US: ESPN FHD"), ("", "ESPN")):
            self.assertEqual(found(kept, playlist_id, name), ESPN)

    def test_an_id_that_repeats_the_name_stays_when_the_name_leads_elsewhere_or_nowhere(self):
        entries = {**self.copies, **by_id(entry("ESPN2.us", ESPN2, kind="canonical_epg_id"),
                                          entry("US: ESPN HD (A)", ESPN2, kind="provider_epg_id_alias"),
                                          entry("US: ESPN 4K (A)", ESPN2, kind="provider_epg_id_alias"))}
        kept = tivimate_entries.one_entry_per_guide(entries, [
            Channel("US: ESPN HD (A)", "US: ESPN HD", ESPN2), Channel("US: ESPN 4K (A)", "US: ESPN 4K", ESPN2)])
        self.assertEqual(set(kept), {"ESPN.us", "ESPN2.us", "US: ESPN HD (A)", "US: ESPN 4K (A)"})
        self.assertEqual(found(kept, "US: ESPN HD (A)", "US: ESPN HD"), ESPN2)
        self.assertEqual(found(kept, "US: ESPN 4K (A)", "US: ESPN 4K"), ESPN2)
        self.assertEqual(found(kept, "", "US: ESPN HD"), ESPN)

    def test_an_id_with_two_channels_guides_gives_way_to_the_names(self):
        entries = by_id(entry("ESPN.us", ESPN, "US: ESPN", kind="canonical_epg_id"), entry("espn", ESPN, "US: ESPN", kind="provider_epg_id_alias"),
                        entry("ESPN2.us", ESPN2, "US: ESPN 2", kind="canonical_epg_id"))
        channels = [Channel("espn", "US: ESPN", ESPN), Channel("espn", "US: ESPN 2", ESPN2)]
        kept = tivimate_entries.one_entry_per_guide(entries, channels)
        self.assertEqual(set(kept), {"ESPN.us", "ESPN2.us"})
        for channel in channels:
            self.assertEqual(found(kept, channel.playlist_id, channel.name), channel.guide)

    def test_a_shared_id_goes_also_when_the_guide_source_uses_it_itself(self):
        """The provider gave KCAL the ID of KCBS, and the guide source calls KCBS so too."""
        kcbs, kcal = ("epgshare01", "CBSKCBS.us"), ("epgshare01", "KCAL-DT.us_locals1")
        entries = by_id(entry("CBSKCBS.us", kcbs, "US CBS 2 (KCBS) Los Angeles", kind="canonical_epg_id"),
                        entry("US CBS 2 (KCBS) Los Angeles", kcbs),
                        entry("KCAL-DT.us_locals1", kcal, "US CBS 9 (KCAL) Los Angeles", kind="canonical_epg_id"),
                        entry("US CBS 9 (KCAL) Los Angeles", kcal))
        channels = [Channel("CBSKCBS.us", "US CBS 2 (KCBS) Los Angeles", kcbs), Channel("CBSKCBS.us", "US CBS 9 (KCAL) Los Angeles", kcal)]
        kept = tivimate_entries.one_entry_per_guide(entries, channels)
        self.assertEqual(set(kept), {"US CBS 2 (KCBS) Los Angeles", "KCAL-DT.us_locals1"})
        for channel in channels:
            self.assertEqual(found(kept, channel.playlist_id, channel.name), channel.guide)

    def test_an_id_leads_to_the_guide_of_its_channels_not_to_the_one_that_the_source_calls_so(self):
        """The playlist's Newsmax.us is Newsmax. The guide source has another channel's listing by that ID."""
        newsmax, other = ("epgshare01", "Newsmax.TV.HD.us2"), ("epgshare01", "Newsmax.us")
        entries = by_id(entry("Newsmax.us", other, "Newsmax", "(TO) Newsmax", kind="canonical_epg_id"), entry("(TO) Newsmax", other),
                        entry("Newsmax.TV.HD.us2", newsmax, "US Newsmax", kind="canonical_epg_id"), entry("US Newsmax", newsmax))
        kept = tivimate_entries.one_entry_per_guide(entries, [Channel("Newsmax.us", "US Newsmax", newsmax), Channel("", "(TO) Newsmax", other)])
        self.assertEqual(set(kept), {"Newsmax.us", "(TO) Newsmax"})
        for playlist_id, name, guide in (("Newsmax.us", "US Newsmax", newsmax), ("Newsmax.us", "Renamed since", newsmax),
                                         ("", "US Newsmax", newsmax), ("", "(TO) Newsmax", other), ("", "Newsmax", other)):
            self.assertEqual(found(kept, playlist_id, name), guide)

    def test_a_channel_without_programmes_takes_no_id_from_the_others(self):
        entries = by_id(entry("espn", ESPN, "US: ESPN", kind="provider_epg_id_alias"), entry("US: ESPN", ESPN))
        kept = tivimate_entries.one_entry_per_guide(entries, [Channel("espn", "US: ESPN", ESPN), Channel("espn", "US: ESPN 8", ("epgshare01", "ESPN8.us"))])
        self.assertEqual(set(kept), {"espn"})
        self.assertEqual(found(kept, "espn", "Renamed since"), ESPN)

    def test_a_channels_own_name_leads_to_its_own_guide_only(self):
        entries = by_id(entry("A.us", ESPN, "Sports", kind="canonical_epg_id"), entry("Sports", ESPN2, "Sports"))
        kept = tivimate_entries.one_entry_per_guide(entries, [Channel("", "Sports", ESPN2)])
        self.assertEqual(found(kept, "", "Sports"), ESPN2)
        self.assertEqual(kept["A.us"].display_names, {"A.us"})

    def test_a_guide_with_very_many_names_gets_a_further_entry(self):
        names = [f"MX | Canal 5 ({number})" for number in range(30)]
        entries = by_id(*(entry(name, ESPN, name) for name in names))
        kept = tivimate_entries.one_entry_per_guide(entries, [Channel("", name, ESPN) for name in names])
        self.assertEqual(len(kept), 3)
        self.assertLessEqual(max(len(item.display_names) for item in kept.values()), tivimate_entries.MAX_NAMES)
        self.assertEqual({name for item in kept.values() for name in item.display_names}, set(names))

    def test_the_build_writes_a_name_with_two_spaces_as_it_is(self):
        real = mapping_rows(include_primary=False)[0]
        first = replace(real, channel_name="UK: BBC  3 HD", canonical_name="BBC Three")
        second = replace(real, stream_id="77", channel_name="UK: BBC 3 FHD", canonical_name="BBC Three",
                         provider_epg_id_aliases=("bbc3.fhd",))
        with tempfile.TemporaryDirectory() as temporary:
            connection = builder.create_database(Path(temporary) / "schedules.sqlite3")
            self.addCleanup(connection.close)
            add_schedule(connection, first, hours=2)
            connection.commit()
            entries, _streams, _conflicts = builder.build_xml_entries(
                rows=[first, second], connection=connection,
                schedule_stats=builder.load_schedule_stats(connection, NOW), icon_overrides=builder.empty_icon_overrides())
            channels = list(builder.playlist_channels([first, second], {}))
            self.assertEqual([(item.playlist_id, item.name) for item in channels], [("", "UK: BBC  3 HD"), ("bbc3.fhd", "UK: BBC 3 FHD")])
            kept = tivimate_entries.one_entry_per_guide(entries, channels)
            path = Path(temporary) / "guide.xml.gz"
            result = builder.write_tivimate_xmltv(destination=path, entries=kept, connection=connection, window_start=NOW - 1)
            text = builder.gzip.decompress(path.read_bytes()).decode()
        self.assertEqual((len(entries), list(kept), result["channels"], result["programmeRows"]), (4, ["bbc3.fhd"], 1, 1))
        for name in ("UK: BBC  3 HD", "UK: BBC 3 HD", "UK: BBC 3 FHD", "BBC Three"):
            self.assertIn(f"<display-name>{name}</display-name>", text)


if __name__ == "__main__":
    unittest.main()
