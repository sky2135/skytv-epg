"""Copies of the logos at Wikimedia Commons, which refuses the TV app."""
import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder  # noqa: E402
import commons_logos as copies  # noqa: E402

if __package__:
    from .test_build_epg_streaming import _mapping_bytes, _mapping_row
else:
    from test_build_epg_streaming import _mapping_bytes, _mapping_row


COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
ESPN = COMMONS + "thumb/2/2f/ESPN_wordmark.svg/500px-ESPN_wordmark.svg.png"
OLD_FOX = COMMONS + "c/c0/Fox_Old_%26_Gone.png"
SMALL = COMMONS + "a/ab/T%C3%A9l%C3%A9_Petite.png"
PNG = b"\x89PNG\r\n\x1a\n"
DAY = 86_400


class Commons:
    """Stands in for the server and remembers what it was asked."""

    def __init__(self, **pictures):
        self.pictures = {
            COMMONS + "thumb/2/2f/ESPN_wordmark.svg/330px-ESPN_wordmark.svg.png": (200, PNG + b"espn"),
            COMMONS + "thumb/a/ab/T%C3%A9l%C3%A9_Petite.png/330px-T%C3%A9l%C3%A9_Petite.png": (400, b""),
            SMALL: (200, PNG + b"small"), **pictures}
        self.asked = []

    def __call__(self, url):
        self.asked.append(url)
        return *self.pictures.get(url, (404, b"")), 0


class CopyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder, self.site = Path(temporary.name) / "copies", Path(temporary.name) / "site"

    def refresh(self, urls, commons, now=100 * DAY, seconds=60):
        return copies.refresh(urls, self.folder, seconds=seconds, now=now, ask=commons, pause=0)

    def files(self):
        return sorted(path.name for path in self.folder.iterdir() if path.name != "index.json")

    def test_one_picture_has_many_addresses(self):
        for url in (ESPN, ESPN.replace("500px", "960px"), COMMONS + "2/2f/ESPN_wordmark.svg"):
            self.assertEqual(copies.place(url), "2/2f/ESPN_wordmark.svg")
        # Pictures of a single Wikipedia are mostly not free to copy.
        for url in ("", "https://upload.wikimedia.org/wikipedia/en/thumb/6/6e/Kairali_TV.svg/500px-Kairali_TV.svg.png",
                    "https://logos.test/wikipedia/commons/2/2f/ESPN_wordmark.svg"):
            self.assertEqual(copies.place(url), "")

    def test_a_drawing_is_copied_as_a_picture_and_a_small_picture_as_it_is(self):
        commons = Commons()
        found = self.refresh([ESPN, SMALL, "https://logos.test/a.png"], commons)
        self.assertEqual({place: entry["status"] for place, entry in found.items()}, {
            "2/2f/ESPN_wordmark.svg": "valid_image", "a/ab/T%C3%A9l%C3%A9_Petite.png": "valid_image"})
        self.assertEqual([name.rpartition("-")[0] for name in self.files()], ["espn-wordmark", "tele-petite"])
        self.assertTrue(all("logos.test" not in url for url in commons.asked))

    def test_a_picture_is_asked_for_again_after_a_month(self):
        self.refresh([ESPN], Commons())
        before, commons = self.files(), Commons()
        self.refresh([ESPN], commons, now=129 * DAY)
        self.assertEqual(commons.asked, [])
        new = Commons(**{COMMONS + "thumb/2/2f/ESPN_wordmark.svg/330px-ESPN_wordmark.svg.png": (200, PNG + b"new")})
        self.refresh([ESPN], new, now=130 * DAY)
        self.assertEqual(len(self.files()), 1)
        self.assertNotEqual(self.files(), before)  # players keep a picture under its address
        # A server that is down takes nothing away.
        kept = self.files()
        found = self.refresh([ESPN], lambda url: (503, b"", 0), now=170 * DAY)
        self.assertEqual((found["2/2f/ESPN_wordmark.svg"]["status"], self.files()), ("valid_image", kept))

    def test_the_pictures_of_most_channels_come_first_and_refusals_end_the_run(self):
        urls = [f"{COMMONS}1/12/{name}.svg" for name in "ABBBCCDEFG"]
        asked = []
        found = self.refresh(urls, lambda url: asked.append(url[-9]) or (429, b"", 0))
        self.assertEqual("".join(asked), "BCADE")
        self.assertEqual((found, copies.checks(found, urls), self.files()), ({}, {}, []))
        self.assertEqual(self.refresh(urls, Commons(), seconds=0), {})

    def test_it_waits_as_long_as_commons_asks(self):
        answers = [(429, b"", 7), (200, PNG, 0)]
        with mock.patch.object(copies.time, "sleep") as sleep:
            found = self.refresh([ESPN], lambda url: answers.pop(0))
        self.assertEqual([call.args[0] for call in sleep.call_args_list], [7, 0])
        self.assertEqual(found["2/2f/ESPN_wordmark.svg"]["status"], "valid_image")

    def test_a_picture_that_commons_has_no_more_makes_room_for_the_next_logo(self):
        found = self.refresh([OLD_FOX], Commons())
        self.assertEqual(copies.checks(found, [OLD_FOX, "https://logos.test/a.png"]),
                         {OLD_FOX: {"status": "http_error", "checkedAt": 100 * DAY}})
        page = Commons(**{COMMONS + "c/c0/Fox_Old_%26_Gone.png": (200, b"<html>")})
        self.assertEqual(self.refresh([OLD_FOX], page, now=130 * DAY)["c/c0/Fox_Old_%26_Gone.png"]["status"], "invalid_image")
        self.assertEqual(self.files(), [])

    def test_a_copy_that_nobody_needs_goes_when_it_is_old(self):
        self.refresh([ESPN, SMALL], Commons())
        self.refresh([ESPN], Commons(), now=101 * DAY)  # one build may miss a whole server
        self.assertEqual(len(self.files()), 2)
        self.refresh([ESPN], Commons(), now=131 * DAY)
        self.assertEqual(len(self.files()), 1)

    def test_a_damaged_cache_starts_anew(self):
        self.refresh([ESPN], Commons())
        for text in ("", "[]", '{"schemaVersion":0,"pictures":{}}', '{"schemaVersion":1,"pictures":{"2/2f/ESPN_wordmark.svg":[]}}'):
            (self.folder / "index.json").write_text(text)
            commons = Commons()
            self.refresh([ESPN], commons)
            self.assertEqual((len(commons.asked), len(self.files())), (1, 1), text)
        (self.folder / self.files()[0]).unlink()
        self.assertEqual(self.refresh([ESPN], Commons())["2/2f/ESPN_wordmark.svg"]["status"], "valid_image")
        self.assertEqual(len(self.files()), 1)

    def test_the_site_names_the_source_of_each_copy(self):
        self.refresh([ESPN, OLD_FOX], Commons())
        found = copies.publish(self.folder, self.site, "https://guide.test/tv/")
        name = self.files()[0]
        self.assertEqual(found, {"2/2f/ESPN_wordmark.svg": f"https://guide.test/tv/logos/commons/{name}"})
        self.assertEqual((self.site / "logos/commons" / name).read_bytes(), PNG + b"espn")
        self.assertIn(f"{name}\thttps://commons.wikimedia.org/wiki/File:ESPN_wordmark.svg\n",
                      (self.site / "logos/commons/SOURCES.txt").read_text())
        self.assertEqual(copies.publish(self.folder, self.site, ""), {})
        self.assertEqual(copies.publish(self.site / "nothing", self.site, "https://guide.test/tv/"), {})

    def test_the_guides_name_the_copy_and_tell_where_the_logo_is_from(self):
        rows = builder.parse_mapping_csv(_mapping_bytes([_mapping_row(
            server_id="server_1", stream_id=stream, channel_name=name, category_name="Sports", epg_id=f"{name}.us")
            for stream, name in (("1", "ESPN"), ("2", "Fox"), ("3", "CNN"))]), {"server_1"})
        rows[0].logo_url, rows[1].logo_url, rows[2].logo_url = ESPN, OLD_FOX, "https://logos.test/cnn.png"
        overrides = builder.empty_icon_overrides()
        overrides.provider_logos = {("server_1", "2"): "https://logos.test/fox.png"}
        self.refresh([ESPN, OLD_FOX], Commons())
        connection = builder.create_database(self.folder.parent / "guide.sqlite3")
        self.addCleanup(connection.close)
        def shown():
            return [builder.resolve_row_icon(row, connection, overrides) for row in rows]
        self.assertEqual(shown(), [ESPN, OLD_FOX, "https://logos.test/cnn.png"])
        with mock.patch.object(copies, "_ask", side_effect=AssertionError("nothing is old")), \
                mock.patch.object(copies.time, "time", return_value=100 * DAY):
            summary = builder.copy_commons_logos(
                rows, connection, overrides, self.folder, staging_public=self.site, public_base_url="https://guide.test/tv")
        copy = f"https://guide.test/tv/logos/commons/{self.files()[0]}"
        self.assertEqual(shown(), [copy, "https://logos.test/fox.png", "https://logos.test/cnn.png"])
        self.assertEqual(summary, {"rows": 2, "rowsWithCopy": 1, "pictures": 2, "copies": 1})
        destination = self.folder.parent / "metadata.json.gz"
        builder.write_metadata_json(
            destination=destination, rows=rows, connection=connection, generated_at=100 * DAY,
            mapping_sha256="fixture", icon_overrides=overrides)
        told = {stream: (row["logoUrl"], row["logoProvenance"]["source"], row["logoProvenance"]["imageStatus"])
                for stream, row in json.loads(gzip.decompress(destination.read_bytes()))["streamMetadata"].items()}
        self.assertEqual(told, {"1": (copy, "mapping", "valid_image"),
                                "2": ("https://logos.test/fox.png", "provider_stream_icon", "unchecked"),
                                "3": ("https://logos.test/cnn.png", "mapping", "unchecked")})


if __name__ == "__main__":
    unittest.main()
