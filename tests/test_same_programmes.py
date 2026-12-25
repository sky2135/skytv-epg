"""Finding a guide's channel in the source by its programmes alone."""
from __future__ import annotations

import io
import sys
import unittest
from pathlib import Path
from unittest import mock
from xml.sax.saxutils import escape, quoteattr

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder
import same_programmes
from tests.test_guide_times import HOUR, guide


def stamp(epoch, hours=0):
    """As the source writes times, by a clock ``hours`` ahead of UTC."""
    moment = builder.datetime.fromtimestamp(epoch + hours * HOUR, builder.timezone.utc)
    return f"{moment:%Y%m%d%H%M%S} {hours:+03d}00"


def xmltv(*listings, hours=0):
    """A source: all channels first, then their programmes, one element in several lines."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<tv generator-info-name="Test">']
    for epg_id, _ in listings:
        lines += [f"  <channel id={quoteattr(epg_id)}>", f"    <display-name>{escape(epg_id)}</display-name>",
                  '    <icon src="https://pictures.example/1.png" />', "  </channel>"]
    for epg_id, programmes in listings:
        for start, stop, title in programmes:
            lines += [f'  <programme start="{stamp(start, hours)}" stop="{stamp(stop, hours)}" channel={quoteattr(epg_id)}>',
                      f'    <title lang="de">{escape(title)}</title>', f"    <desc>About {escape(title)}.</desc>", "  </programme>"]
    return "\n".join([*lines, "</tv>"]).encode()


class FindTests(unittest.TestCase):
    OWN = guide(count=8)

    def find(self, source, own=OWN):
        found, text = same_programmes.find({"own": own}, io.BytesIO(source), builder.parse_xmltv_time)
        tree = etree.fromstring(text)
        return found, {item.get("id") for item in tree.findall("channel")}, tree.findall("programme")

    def test_a_listing_is_found_by_its_programmes(self):
        found, channels, programmes = self.find(xmltv(
            ("Other.be", guide(count=60, late=1)), ("VRT.CANVAS.nl", guide(count=60)), ("Rai.1.it", guide(first=30))))
        self.assertEqual(found, {"own": ("VRT.CANVAS.nl",)})
        self.assertEqual((channels, len(programmes)), ({"VRT.CANVAS.nl"}, 60))
        self.assertEqual(programmes[0].findtext("desc"), "About Robots.")

    def test_names_titles_and_times_are_read_as_the_parser_reads_them(self):
        own = [(start, stop, f"L'Été & {title}") for start, stop, title in self.OWN]
        found, channels, _ = self.find(
            xmltv(("A&E.us", [(start, stop, title.upper()) for start, stop, title in own]), hours=-5), own)
        self.assertEqual((found, channels), ({"own": ("A&E.us",)}, {"A&E.us"}))

    def test_a_few_programmes_in_common_are_not_enough(self):
        self.assertEqual(self.find(xmltv(("News.be", guide(count=4))))[0], {})
        self.assertEqual(self.find(b"<tv></tv>")[0], {})

    def test_an_id_that_two_websites_use_is_left_out(self):
        source = xmltv(("Canvas.be", guide(count=30)), ("Een.be", guide(first=40)), ("Canvas.be", guide(first=30)))
        self.assertEqual(self.find(source)[0], {})

    def test_an_element_may_lie_across_two_blocks(self):
        source = xmltv(("Rai.1.it", guide(first=40, count=9)), ("VRT.CANVAS.nl", guide(count=20)))
        with mock.patch.object(same_programmes, "BLOCK_BYTES", 97):
            found, channels, programmes = self.find(source)
        self.assertEqual((found, channels, len(programmes)), ({"own": ("VRT.CANVAS.nl",)}, {"VRT.CANVAS.nl"}, 20))

    def test_the_listings_with_the_most_in_common_are_kept(self):
        channels = [(f"Canvas.{n}.be", guide(first=-2 - n, count=40)) for n in range(4)]
        with mock.patch.object(same_programmes, "LISTINGS_PER_GUIDE", 2):
            found, *_ = self.find(xmltv(("Half.be", guide(count=5)), *channels))
        self.assertEqual(len(found["own"]), 2)
        self.assertNotIn("Half.be", found["own"])


if __name__ == "__main__":
    unittest.main()
