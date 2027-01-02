"""The store of every guide, and the guide of any playlist that is made from it."""
from __future__ import annotations

import contextlib
import gzip
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import guide_store
import playlist_guide
import second_guide_source as second
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row
from tests.test_guide_times import HOUR, NOW, SHOWS, guide
from tests.test_second_guide_source import other, xmltv


def own(name, **options):
    """The programmes that are only this channel's."""
    turn = sum(map(ord, name)) % len(SHOWS)
    return guide(**{"count": 90, "titles": [*SHOWS[turn:], *SHOWS[:turn]], **options})


class StoreTestCase(unittest.TestCase):
    # Four channels that most countries have. Lithuania's listings stand two hours early.
    COUNTRIES = ("lt", "lv", "pl", "se")
    NAMES = ("Alfa", "Bravo", "Charlie", "Delta")

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.source = {f"{name}.{code}": own(name, late=-2 if code == "lt" else 0) for code in self.COUNTRIES for name in self.NAMES}
        self.source |= {"Dave.HD.uk": own("Dave"), "Yesterday.uk": own("Yesterday"), "Sky.News.uk": own("Sky News"), "Over.uk": guide(-200, 20)}
        # EPGShare's list of channels has to have many thousands.
        catalog = mock.patch.object(builder, "read_guide_catalog_ids", side_effect=lambda path: tuple(path.read_text("utf-8").split()))
        catalog.start()
        self.addCleanup(catalog.stop)

    def store(self, **options):
        """Build the store from ``self.source`` and a second source with one listing."""
        (self.folder / "all.xml.gz").write_bytes(gzip.compress(xmltv(self.source), mtime=0))  # the same file each time
        os.utime(self.folder / "all.xml.gz", (NOW, NOW))  # the store notes when it was changed
        (self.folder / "all.txt").write_text("".join(f"{epg_id}\n" for epg_id in self.source), encoding="utf-8")
        (self.folder / second.CHANNELS).write_text(json.dumps({
            "schemaVersion": second.SCHEMA_VERSION, "fetchedAt": NOW, "wrongHours": {},
            "listings": {"Dom.Kino.ru": True, "Wrong.Hour.ru": False}}), encoding="utf-8")
        (self.folder / second.LISTINGS).write_bytes(gzip.compress(xmltv({"Dom.Kino.ru.openepg": other(count=90)}), mtime=0))
        with contextlib.redirect_stdout(io.StringIO()):
            return guide_store.build(self.folder / "all.xml.gz", self.folder / "all.txt", self.folder / "store.sqlite3", **{
                "now": NOW, "second_guide": self.folder, "processes": 1, "least_channels": 1, **options})

    def main(self, *arguments):
        """The builder's own command, without anything from the network."""
        with contextlib.redirect_stdout(io.StringIO()), \
                mock.patch.object(builder, "download_panel_xmltv", side_effect=AssertionError("unexpected download")):
            return builder.main([
                "--icon-config", str(self.folder / "no-icons.csv"), "--now-epoch", str(NOW), "--work-dir", str(self.folder / "work"),
                *arguments])


class StoreTests(StoreTestCase):
    def test_the_store_has_every_listing_at_its_right_hour(self):
        about = self.store()
        self.assertEqual((20, 20, NOW), (about["read"]["unique_channel_ids"], len(about["catalogIds"]), about["createdAt"]))
        store = guide_store.open_copy(self.folder / "store.sqlite3", self.folder / "work" / "copy.sqlite3")
        self.addCleanup(store.connection.close)
        self.assertEqual(json.loads(json.dumps(about)), store.about)
        programmes = {(source, channel): count for source, channel, count in store.connection.execute(
            "SELECT source_key, channel_key, COUNT(*) FROM programmes GROUP BY source_key, channel_key")}
        self.assertEqual({(guide_store.SOURCE, epg_id) for epg_id in self.source if epg_id != "Over.uk"} | {
            (second.SOURCE, "Dom.Kino.ru.openepg")}, set(programmes))
        self.assertEqual({"Dom.Kino.ru": True, "Wrong.Hour.ru": False}, about["secondListings"])
        # Lithuania's are moved, and a build is told so: what an older guide kept of them stands at the wrong hour.
        for name in self.NAMES:
            (first,), = store.connection.execute("SELECT MIN(start_epoch) FROM programmes WHERE channel_key=?", (f"{name}.lt",))
            self.assertEqual(own(name)[0][0], first)
        self.assertEqual([f"{name}.lt" for name in self.NAMES], about["changedListings"])
        self.assertEqual([], about["emptiedListings"])

    def test_several_processes_make_the_same_store(self):
        def content():
            with contextlib.closing(sqlite3.connect(self.folder / "store.sqlite3")) as connection:
                return [sorted(connection.execute(f"SELECT * FROM {table}")) for table in (
                    "programmes", "channels", "source_channel_ids")]
        about, one = self.store(), content()
        with mock.patch.object(guide_store.xmltv_programmes, "PIECE_BYTES", 5_000):
            self.assertEqual((about, one), (self.store(processes=2), content()))

    def test_ids_that_stand_in_two_places_are_noted(self):
        self.source = {"Alfa.pl": own("Alfa")[:40], "Bravo.pl": own("Bravo"), "Charlie.pl": own("Charlie")}
        late = xmltv(self.source).removesuffix(b"</tv>") + xmltv({"Alfa.pl": own("Alfa")[40:]}).partition(b"</channel>")[2]
        with mock.patch.object(sys.modules[__name__], "xmltv", side_effect=[late, xmltv({})]):
            about = self.store()
        self.assertEqual(["Alfa.pl"], about["repeatedIds"])

    def test_a_source_that_is_broken_leaves_the_old_store(self):
        self.store()
        before = (self.folder / "store.sqlite3").read_bytes()
        with self.assertRaisesRegex(builder.BuildError, "only 20 channels"):
            self.store(least_channels=1_000)
        whole, _ = (self.folder / "all.xml.gz").read_bytes(), self.assertEqual(before, (self.folder / "store.sqlite3").read_bytes())
        with mock.patch.object(gzip, "compress", return_value=whole[:-200]), self.assertRaises((builder.BuildError, ValueError, EOFError)):
            self.store()
        self.assertEqual(before, (self.folder / "store.sqlite3").read_bytes())
        self.assertEqual([], list(self.folder.glob("*.partial")))

    def test_the_builder_says_when_it_cannot_use_a_store(self):
        self.store()
        store, mapping = self.folder / "store.sqlite3", self.folder / "mapping.csv"
        mapping.write_bytes(_mapping_bytes([_mapping_row(
            server_id="server_4", stream_id="1", channel_name="UK: Dave", category_name="UK", epg_id="Dave.HD.uk")]))

        def build(path, *more):
            return self.main("--servers", "server_4", "--mapping-file", str(mapping), "--guide-store", str(path),
                             "--public-dir", str(self.folder / "public"), *more)
        broken = self.folder / "broken.sqlite3"
        broken.write_bytes(b"no database" * 1_000)
        empty = self.folder / "empty.sqlite3"
        builder.create_database(empty).close()
        for path in (broken, empty, self.folder / "missing.sqlite3"):
            with self.subTest(path=path.name), self.assertRaisesRegex(builder.BuildError, "store could not be read"):
                build(path)
        with self.assertRaisesRegex(builder.BuildError, "reach back"):
            build(store, "--past-days", "9")
        with contextlib.closing(sqlite3.connect(store)) as connection, connection:
            connection.execute("UPDATE guide_store SET value='99' WHERE key='schemaVersion'")
        with self.assertRaisesRegex(builder.BuildError, "store could not be read"):
            build(store)

    def test_a_guide_is_the_same_from_the_store_and_from_the_source(self):
        self.store()
        rows = (("1", "UK: Dave", "UK | ENTERTAINMENT", "Dave.HD.uk"), ("2", "LT: Alfa", "EU | LITHUANIA", "Alfa.lt"),
                ("3", "RUS - DOM KINO", "|EU| RUSSIA", ""), ("4", "Nobody knows", "X", ""))
        mapping = self.folder / "mapping.csv"
        raws = [_mapping_row(server_id="server_4", stream_id=stream, channel_name=name, category_name=category,
                             **({"epg_id": epg_id} if epg_id else {"epg_id": "Blank.Dummy.us", "source": "dummy", "epg_feed": "DUMMY_CHANNELS"}))
                for stream, name, category, epg_id in rows]
        mapping.write_bytes(_mapping_bytes([{**raw, "action": "AUTO_EPGSHARE" if raw["source"] == "epgshare01" else "AUTO_DUMMY"} for raw in raws]))
        wrong_hours = json.loads((self.folder / second.CHANNELS).read_text()) | {"wrongHours": {
            ".lt": {"seconds": 2 * HOUR, "confirming": 4, "compared": 4, "right": []}}}
        (self.folder / second.CHANNELS).write_text(json.dumps(wrong_hours))
        found = {}
        for way, arguments in {
            "store": ("--guide-store", str(self.folder / "store.sqlite3")),
            "source": ("--all-source-file", str(self.folder / "all.xml.gz"), "--all-source-catalog-file", str(self.folder / "all.txt"),
                       "--second-guide-dir", str(self.folder)),
        }.items():
            public = self.folder / way
            self.assertEqual(0, self.main("--servers", "server_4", "--mapping-file", str(mapping), "--public-dir", str(public), *arguments))
            for_the_app = json.loads(gzip.decompress((public / "EPG/server_4_epg.json.gz").read_bytes()))
            for_tivimate, = public.glob("epg/*.xml.gz")
            found[way] = for_the_app["streamToEpg"], for_the_app["programmes"], gzip.decompress(for_tivimate.read_bytes())
        self.assertEqual(found["source"], found["store"])
        guides = found["store"][0]
        self.assertEqual(("ALL_SOURCES1::Dave.HD.uk", "ALL_SOURCES1::Alfa.lt", "OPEN_EPG::Dom.Kino.ru.openepg"),
                         tuple(guides[stream] for stream in "123"))


class PlaylistGuideTests(StoreTestCase):
    """What a customer gives us: a list that nobody has seen before."""

    LIST = "#EXTM3U\n" + "".join(f'#EXTINF:-1 tvg-id="{guide_id}" group-title="{folder}",{name}\nhttp://panel.invalid:8080/someone/secret/{number}\n'
                                 for number, (name, folder, guide_id) in enumerate((
        ("UK: Dave HD", "UK | ENTERTAINMENT", ""), ("UK: Yesterday FHD", "UK | ENTERTAINMENT", "yesterday.provider"),
        ("UK: Sky News", "UK | NEWS", "news.provider"), ("PL: Alfa", "POLAND", ""), ("RU: Dom Kino", "RUSSIA", ""),
        ("UK: Nobody Knows", "UK | ENTERTAINMENT", "")), 1))

    def make(self, content=None, **options):
        with contextlib.redirect_stdout(io.StringIO()):
            return playlist_guide.make(
                (content or self.LIST).encode(), self.folder / "store.sqlite3", self.folder / "out" / "guide", now=NOW, **options)

    def guides(self):
        return json.loads(gzip.decompress((self.folder / "out/guide/EPG/server_4_epg.json.gz").read_bytes()))["streamToEpg"]

    def test_a_list_gets_its_whole_guide(self):
        self.store()
        report = self.make()
        self.assertEqual({"streams": 6, "channels": 6, "withGuide": 5, "withKnownCountry": 6, "leftOut": {},
                          "largestFoldersWithoutGuide": {"UK | ENTERTAINMENT": 1}}, report)
        guides = self.guides()
        self.assertEqual({"1": "ALL_SOURCES1::Dave.HD.uk", "2": "ALL_SOURCES1::Yesterday.uk", "3": "ALL_SOURCES1::Sky.News.uk",
                          "4": "ALL_SOURCES1::Alfa.pl", "5": "OPEN_EPG::Dom.Kino.ru.openepg"},
                         {stream: guide_id for stream, guide_id in guides.items() if stream != "6"})
        self.assertTrue(guides["6"].startswith("DUMMY_CHANNELS::"))
        self.assertEqual(["guide"], [path.name for path in (self.folder / "out").iterdir()])

    def test_a_list_that_names_no_country(self):
        """Its hidden IDs tell. People still see the list's own folders."""
        self.store()
        report = self.make("#EXTM3U\n" + "".join(
            f'#EXTINF:-1 tvg-id="{guide_id}" group-title="{folder}",{name}\nhttp://panel.invalid/a/b/{number}\n'
            for number, (name, folder, guide_id) in enumerate((
                ("Dave HD", "General", "Dave.uk@HD"), ("Alfa", "General", "Alfa.pl@SD"), ("Dom Kino", "Movies", "DomKino.ru@SD"),
                ("Nobody Knows", "General", "")), 1)))
        self.assertEqual({"streams": 4, "channels": 4, "withGuide": 3, "withKnownCountry": 3, "leftOut": {},
                          "largestFoldersWithoutGuide": {"General": 1}}, report)
        self.assertEqual(["ALL_SOURCES1::Dave.HD.uk", "ALL_SOURCES1::Alfa.pl", "OPEN_EPG::Dom.Kino.ru.openepg"],
                         [self.guides()[stream] for stream in "123"])
        about = json.loads(gzip.decompress((self.folder / "out/guide/EPG/server_4_metadata.json.gz").read_bytes()))["streamMetadata"]
        self.assertEqual([("General", ["GB"]), ("General", ["PL"]), ("Movies", ["RU"]), ("General", [])],
                         [(about[stream]["providerCategory"], about[stream]["countries"]) for stream in "1234"])

    def test_a_list_written_another_way(self):
        """Its names are read as "United Kingdom: Dave HD". A player finds each channel by the name in its list."""
        self.store()
        names = ("101. Dave FHD [UK] (Backup)", "102. Alfa | PL", "103. Dom Kino \U0001f1f7\U0001f1fa", "104. Nobody Knows [UK]", "105. Yesterday UK HD")
        report = self.make("#EXTM3U\n" + "".join(
            f'#EXTINF:-1 group-title="Live",{name}\nhttp://panel.invalid/a/b/{number}\n' for number, name in enumerate(names, 1)))
        self.assertEqual((5, 4, 5), (report["channels"], report["withGuide"], report["withKnownCountry"]))
        self.assertEqual(["ALL_SOURCES1::Dave.HD.uk", "ALL_SOURCES1::Alfa.pl", "OPEN_EPG::Dom.Kino.ru.openepg", "ALL_SOURCES1::Yesterday.uk"],
                         [self.guides()[stream] for stream in "1235"])
        published = b"".join(gzip.decompress(content) if path.suffix == ".gz" else content for path in sorted(
            (self.folder / "out/guide").rglob("*")) if path.is_file() for content in (path.read_bytes(),)).decode()
        for name in names:
            self.assertIn(name, published)
        self.assertNotIn("United Kingdom:", published)

    def test_nothing_of_the_address_gets_out(self):
        self.store()
        printed = io.StringIO()
        (self.folder / "list.m3u").write_text(self.LIST, encoding="utf-8")
        with contextlib.redirect_stdout(printed):
            self.assertEqual(0, playlist_guide.main([
                "--list", str(self.folder / "list.m3u"), "--store", str(self.folder / "store.sqlite3"),
                "--out", str(self.folder / "out/guide"), "--now-epoch", str(NOW)]))
        files = [path for path in (self.folder / "out/guide").rglob("*") if path.is_file()]
        texts = [printed.getvalue().encode(), *(gzip.decompress(content) if path.suffix == ".gz" else content
                                                for path in files for content in (path.read_bytes(),))]
        self.assertGreater(len(texts), 5)
        for text in texts:
            for secret in (b"panel.invalid", b"someone", b"secret"):
                self.assertNotIn(secret, text)
        self.assertEqual(6, json.loads(printed.getvalue()[printed.getvalue().rindex("\n{\n"):])["streams"])

    def test_a_channel_keeps_the_guide_of_its_provider(self):
        """As long as that tells something, and shows this channel."""
        self.store()
        provider = self.folder / "provider.xml"
        provider.write_bytes(b'<?xml version="1.0"?><!DOCTYPE tv SYSTEM "xmltv.dtd">' + xmltv({
            "yesterday.provider": own("Yesterday Plus"), "news.provider": guide(-90, 20), "other.provider": own("x")}))
        self.make(provider_guide=provider)
        guides = self.guides()
        self.assertEqual(("PANEL::yesterday.provider", "ALL_SOURCES1::Sky.News.uk"), (guides["2"], guides["3"]))

    def test_a_list_without_channels(self):
        self.store()
        with self.assertRaisesRegex(builder.BuildError, "store could not be read"):
            playlist_guide.make(b"#EXTM3U\n#EXTINF:-1,Dave\nhttp://a/1\n", self.folder / "all.txt", self.folder / "out", now=NOW)
        for content in ("", "#EXTM3U\n", "<html>"):
            with self.subTest(content=content), self.assertRaises(playlist_guide.playlist.PlaylistError):
                self.make(content or " ")


if __name__ == "__main__":
    unittest.main()
