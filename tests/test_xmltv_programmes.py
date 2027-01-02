"""Reading a guide file in pieces, by several processes, gives what reading it in one go gives."""
from __future__ import annotations

import io
import json
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from lxml import etree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import xmltv_programmes as xmltv
from tests.test_guide_times import HOUR, NOW
from tests.test_second_guide_source import stamp

CHANNELS = '<channel id="One.uk"><display-name>One</display-name></channel><channel id="Two.uk"/>'


def programme(channel, hour, inside="<title>News</title>", *, stop=True):
    end = f' stop="{stamp(NOW + (hour + 1) * HOUR)}"' if stop else ""
    return f'<programme start="{stamp(NOW + hour * HOUR)}"{end} channel="{channel}">{inside}</programme>'


def document(*parts, head='<?xml version="1.0" encoding="UTF-8"?>\n<!-- made today -->\n<tv source="x">', channels=CHANNELS):
    return head + channels + "\n".join(parts) + "\n</tv>\n"


def read(text, *, processes=1, piece_bytes=1 << 23, **options):
    """The channels' elements and one ``Piece`` with what all pieces held."""
    options = {"window_start": NOW, "targets": {"One.uk": "one", "Two.uk": "two"}, **options}
    whole = xmltv.Piece()
    with mock.patch.object(xmltv, "PIECE_BYTES", piece_bytes):
        file = xmltv.BigFile(io.BytesIO(text if isinstance(text, bytes) else text.encode()))
        for piece in file.read(xmltv.Reading(**options), processes=processes):
            whole.counts.update(piece.counts)
            whole.programmes += piece.programmes
            whole.runs += piece.runs[piece.runs[:1] == whole.runs[-1:]:]
            for channel, (count, mark) in piece.marks.items():
                before = whole.marks.get(channel, (0, 0))
                whole.marks[channel] = before[0] + count, before[1] + mark
    return file.root, whole


class PiecesTests(unittest.TestCase):
    TEXT = document(
        programme("One.uk", -3), programme("One.uk", -1), "<!-- a remark -->",
        programme("One.uk", 0, "<title lang='de'>Nachrichten</title>\n<title lang='en'>The <b>News</b></title><desc><![CDATA[A & B]]></desc>"),
        programme("One.uk", 1, "<title/>"), programme("Three.uk", 0), programme("Two.uk", 1, stop=False),
        '<programme start="soon" channel="Two.uk"><title>Film</title></programme>',
        programme("Two.uk", 2, "<title>Jos&#233; &amp; Zoë 世界</title><category>Film</category><category>Drama</category><category>Film</category>"),
        programme("One.uk", 5))

    def test_any_cut_gives_the_same(self):
        root, whole = read(self.TEXT, marks=True)
        self.assertEqual(["One.uk", "Two.uk"], [channel.get("id") for channel in root])
        self.assertEqual([("one", "The News"), ("two", "News"), ("two", "José & Zoë 世界"), ("one", "News")],
                         [(channel, found.title) for channel, found in whole.programmes])
        self.assertEqual({"programme_elements": 9, "selected_programmes": 4, "outside_window": 2, "blank_title": 1,
                          "invalid_start": 1, "synthesized_stop": 1}, dict(whole.counts))
        self.assertEqual(["One.uk", "Three.uk", "Two.uk", "One.uk"], whole.runs)
        for piece_bytes in (1, 5, 37, 100, 211, 500, 900):
            with self.subTest(piece_bytes=piece_bytes):
                other_root, pieces = read(self.TEXT, piece_bytes=piece_bytes, marks=True)
                self.assertEqual(etree.tostring(root), etree.tostring(other_root))
                self.assertEqual(whole, pieces)
        self.assertEqual(whole, read(self.TEXT, piece_bytes=100, processes=2, marks=True)[1])

    def test_equal_listings_have_equal_marks(self):
        def marks(*listings):
            return read(document(*(programme(channel, hour, f"<title>{title}</title>") for channel, rows in listings
                                   for hour, title in rows)), marks=True)[1].marks
        rows = [(hour, f"Show {hour}") for hour in range(6)]
        found = marks(("One.uk", rows), ("Two.uk", rows[::-1]), ("Three.uk", [*rows[:5], (5, "Another")]))
        self.assertEqual(found["One.uk"], found["Two.uk"])
        self.assertNotEqual(found["One.uk"], found["Three.uk"])

    def test_a_cut_never_changes_what_is_read(self):
        """A remark or CDATA section that holds an end tag: the two halves are no XML, and that is an error."""
        whole = document(programme("One.uk", 0, "<title>News</title><desc><![CDATA[</programme>]]></desc>"),
                         f"<!-- {programme('One.uk', 1)} -->", programme("Two.uk", 2))
        expected = read(whole)[1]
        self.assertEqual(2, len(expected.programmes))
        outcomes = Counter()
        for piece_bytes in range(1, len(whole) + 1, 3):
            try:
                self.assertEqual(expected, read(whole, piece_bytes=piece_bytes)[1])
                outcomes["same"] += 1
            except xmltv.XmltvError:
                outcomes["error"] += 1
        self.assertEqual({"same", "error"}, set(outcomes))

    def test_faults_end_the_reading(self):
        good = document(programme("One.uk", 0), programme("One.uk", 1), programme("Two.uk", 2))
        faults = {
            "malformed or truncated": (
                good[:-30], good[:good.index("</tv>")], good.replace("</title>", "</titel>", 1), good + "<tv/>",
                good.replace("News", "Tom & Jerry"), good.replace("News", "&secret;"), good.replace("tv", "guide"), "", "no XML"),
            "not an XMLTV": ("<html><body/></html>",),
            "unknown element": (document("<secret/>", channels=""), document(programme("One.uk", 0), "<secret/>", programme("One.uk", 1))),
            "channel after programmes began": (document(programme("One.uk", 0), '<channel id="secret"/>', programme("One.uk", 1)),),
            "too many elements": (document(programme("One.uk", 0, "<title>News</title>" + "<credits/>" * 10_001)),),
        }
        for message, texts in faults.items():
            for text in texts:
                for piece_bytes in (64, 1 << 20):
                    with self.subTest(message=message, text=text[:60], piece_bytes=piece_bytes), \
                            self.assertRaisesRegex(xmltv.XmltvError, message) as caught:
                        read(text, piece_bytes=piece_bytes)
                    self.assertNotIn("secret", str(caught.exception))

    def test_a_programme_without_an_end_is_not_waited_for_for_ever(self):
        with mock.patch.object(xmltv, "MAX_RECORD_BYTES", 5_000), self.assertRaisesRegex(xmltv.XmltvError, "too long"):
            read(document('<programme start="x">' + "<desc>much text</desc>" * 1_000), piece_bytes=500)

    def test_a_fault_in_another_process_ends_the_reading_too(self):
        text = document(*(programme("One.uk", hour) for hour in range(40)), "<secret/>", programme("One.uk", 41))
        with self.assertRaisesRegex(xmltv.XmltvError, "unknown element"):
            read(text, piece_bytes=300, processes=2)

    def test_a_file_without_programmes(self):
        root, whole = read(document())
        self.assertEqual((2, xmltv.Piece()), (len(root), whole))

    def test_letters_and_names_are_those_of_the_whole_file(self):
        head = '<?xml version="1.0" encoding="ISO-8859-1"?><tv xmlns="urn:guide" xmlns:x="urn:x">'
        text = document(programme("One.uk", 0, '<title>Café</title><x:note x:kind="a"/>'), programme("Two.uk", 1, "<title>Été</title>"), head=head)
        for piece_bytes in (50, 1 << 20):
            _, whole = read(text.encode("latin-1"), piece_bytes=piece_bytes)
            self.assertEqual(["Café", "Été"], [found.title for _, found in whole.programmes])


class ProgrammeTests(unittest.TestCase):
    def read(self, text, **options):
        counts = Counter()
        found = xmltv.read_programme(etree.fromstring(text), **{"window_start": NOW, "counts": counts, **options})
        return found, dict(counts)

    def test_what_a_programme_says(self):
        found, _ = self.read(programme("One.uk", 0, (
            '<title>Dom</title><title lang="EN">House</title><sub-title>Pilot</sub-title><desc>A doctor.</desc>'
            '<category>Drama</category><category> Drama </category><icon src="house.png"/>')), source_base_url="https://guide.example/a/")
        self.assertEqual((NOW, NOW + HOUR, "House", "Pilot", "A doctor.", '["Drama"]'), found[:6])
        self.assertEqual("https://guide.example/a/house.png", json.loads(found.details_json)["icon"])
        self.assertGreater(found.quality, self.read(programme("One.uk", 0, "<title>House</title>"))[0].quality)

    def test_an_end_that_is_missing_or_wrong_is_an_hour_later(self):
        for stop in ("", 'stop=""', f'stop="{stamp(NOW)}"', 'stop="20270132000000"'):
            found, counts = self.read(f'<programme start="{stamp(NOW)}" {stop} channel="One.uk"><title>News</title></programme>')
            self.assertEqual((NOW + HOUR, 1), (found.stop_epoch, counts["synthesized_stop"]))

    def test_times_are_read_with_their_zone(self):
        for written, epoch in (("20270115080000 +0000", NOW), ("20270115080000", NOW), ("202701150800 UTC", NOW), ("20270115030000 -0500", NOW),
                               ("20270115133000 +0530", NOW), ("20270115080000 +2400", None), ("20270230080000", None), ("soon", None), (None, None)):
            self.assertEqual(epoch, xmltv.parse_xmltv_time(written), written)


if __name__ == "__main__":
    unittest.main()
