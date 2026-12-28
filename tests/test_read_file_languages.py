import json
import struct
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import read_file_languages as reader

FILM = bytes(400_000)


def element(kind, content):
    return kind.to_bytes((kind.bit_length() + 7) // 8, "big") + (len(content) | 1 << 56).to_bytes(8, "big") + content


def mkv(tracks, behind=False):
    """A Matroska file; ``behind`` puts the tracks behind the film, where a tool leaves them after a change."""
    entries = element(reader.TRACKS, b"".join(
        element(reader.TRACK, element(0x83, bytes([kind])) + b"".join(element(part, value) for part, value in fields.items()))
        for kind, fields in tracks))
    film = element(0x1F43B675, FILM)

    def index(place):
        return element(reader.INDEX, element(0x4DBB, element(0x53AB, reader.TRACKS.to_bytes(4, "big"))
                                             + element(0x53AC, place.to_bytes(8, "big"))))
    parts = index(len(index(0)) + len(film)) + film + entries if behind else index(len(index(0))) + entries + film
    return element(0x1A45DFA3, b"") + element(reader.SEGMENT, parts)


def box(kind, content):
    return struct.pack(">I4s", len(content) + 8, kind.encode()) + content


def mp4(tracks, behind=False):
    def track(kind, code, name):
        packed = sum(ord(letter) - 96 << shift for letter, shift in zip(code, (10, 5, 0)))
        return box("trak", box("mdia", box("mdhd", bytes(20) + struct.pack(">HH", packed, 0))
                               + box("hdlr", bytes(8) + kind + bytes(12) + name + b"\0")))
    index = box("moov", b"".join(track(*values) for values in tracks))
    film = box("mdat", FILM)
    return box("ftyp", b"isom") + (film + index if behind else index + film)


class Remote:
    def __init__(self, data):
        self.data, self.size = data, len(data)

    def part(self, start, length):
        return self.data[start:start + length]


class ReadTracksTests(unittest.TestCase):
    def test_matroska(self):
        tracks = [(1, {0x22B59C: b"und"}),
                  (2, {0x22B59C: b"hin"}),
                  (2, {0x22B59C: b"eng", 0x22B59D: b"en-US"}),
                  (2, {0x22B59C: b"und", 0x536E: "Tamil DDP5.1".encode()}),
                  (2, {0x22B59C: b"cat"}),
                  (2, {0x22B59C: b"und", 0x536E: b"Hindi - Telugu"}),
                  (2, {}),
                  (2, {0x22B59C: b"eng", 0x536E: b"Director's Commentary"}),
                  (2, {0x22B59C: b"eng", 0x55AC: b"\1"}),
                  (17, {0x22B59C: b"ara"})]
        for behind in (False, True):
            with self.subTest(behind=behind):
                self.assertEqual(reader.read_tracks(Remote(mkv(tracks, behind))), [
                    ["hi", "", False], ["en", "", False], ["", "ta", False], ["cat", "", False], ["", "several", False],
                    ["en", "", False], ["en", "", True], ["en", "", True]])

    def test_mp4(self):
        tracks = [(b"vide", "und", b"VideoHandler"), (b"soun", "hin", b"SoundHandler"), (b"soun", "und", b"ENG 2.0"),
                  (b"soun", "und", b"SoundHandler")]
        for behind in (False, True):
            with self.subTest(behind=behind):
                self.assertEqual(reader.read_tracks(Remote(mp4(tracks, behind))),
                                 [["hi", "", False], ["", "en", False], ["", "", False]])

    def test_what_is_no_film(self):
        for data in (b"<html>Too many connections</html>", mkv([])[:60], box("ftyp", b"isom") + box("mdat", b"x")):
            with self.subTest(data=data[:8]), self.assertRaises(reader.NoTracks):
                reader.read_tracks(Remote(data))


class ListTests(unittest.TestCase):
    def test_the_languages_of_a_file(self):
        def track(code, name="", commentary=False):
            return [code, name, commentary]
        for tracks, languages in (
                ([track("te"), track("ta"), track("hi"), track("hi")], ["hi", "ta", "te"]),
                ([track("en"), track("en", commentary=True)], ["en"]),
                ([track("en", commentary=True), track("th")], ["th"]),
                ([track("en", commentary=True)], ["en"]),
                ([track("en", "hi"), track("en", "en")], ["en", "hi"]),
                ([track("hi", "several"), track("", "ta")], ["hi", "ta"]),
                ([track("hi"), track("cmn"), track("ice")], ["hi", "zh"]),  # The apps have no name for Icelandic.
                ([track("hi"), track("")], []),  # Not all of them are known.
                ([track("en"), track("en")], []),  # What many programs write on every track.
                ([track("ori")], [])):
            with self.subTest(tracks=tracks):
                self.assertEqual(reader.languages_of(tracks), languages)

    def test_the_guides_list(self):
        text = reader.vod_file_languages.DATA.read_text(encoding="utf-8")
        document = json.loads(text)
        self.assertEqual(reader.with_rows(document, []), text)
        found = {"7": {"tracks": [["hi", "", False], ["ta", "", False]]}, "8": {"tracks": [["", "", False]]}}
        movies = [["7", "mkv", "One - 2020 | Multi Audio"], ["8", "mkv", "Two - 2020 | Multi Audio"], ["9", "mkv", "Three - 2020"]]
        new = reader.rows("server_2", movies, found, "2026-12-28")
        self.assertEqual(new, [{"serverId": "server_2", "kind": "movie", "recordId": "7", "title": "One - 2020 | Multi Audio",
                                "languages": ["hi", "ta"], "readOn": "2026-12-28"}])
        once = json.loads(reader.with_rows(document, new))
        self.assertEqual(once["files"][0], new[0])
        again = json.loads(reader.with_rows(once, [{**new[0], "languages": ["hi"]}]))
        self.assertEqual((len(again["files"]), again["files"][0]["languages"]), (len(document["files"]) + 1, ["hi"]))


class ReadAllTests(unittest.TestCase):
    """The clock runs only while the reader sleeps."""

    def run_with(self, answers, free=(True,), minutes=60, movies=("1", "2", "3", "4")):
        now, asked, opened = [0.0], list(free), []

        class Account:
            wait = reader.Account.wait

            def is_free(self):
                return asked.pop(0) if len(asked) > 1 else asked[0]

        def tracks_of(number, _kind):
            opened.append((number, now[0]))
            answer = answers(number, now[0])
            if isinstance(answer, Exception):
                raise answer
            return answer

        def sleep(seconds):
            now[0] += seconds

        with mock.patch.object(reader.time, "monotonic", lambda: now[0]), mock.patch.object(reader.time, "sleep", sleep), \
                mock.patch("builtins.print"):
            found = reader.read_all([(number, "mkv") for number in movies], tracks_of, Account(), lambda _found: None, minutes * 60)
        return found, opened

    def test_nothing_is_opened_while_somebody_watches(self):
        self.assertEqual(self.run_with(lambda *_: {}, free=(False,)), ({}, []))
        found, opened = self.run_with(lambda *_: {}, free=(False, False, True))
        self.assertEqual((len(found), opened[0]), (4, ("1", 120)))

    def test_refused_files_wait_until_somebody_else_is_done(self):
        found, opened = self.run_with(lambda _number, now: {} if now >= 600 else reader.Refused())
        self.assertEqual(len(found), 4)
        self.assertEqual(len([at for _number, at in opened if at < reader.PAUSE]), reader.REFUSALS)
        self.assertGreaterEqual(opened[reader.REFUSALS][1], reader.PAUSE)

    def test_a_file_that_is_never_given_does_not_stop_the_others(self):
        found, opened = self.run_with(lambda number, _now: reader.Refused() if number == "2" else {})
        self.assertEqual((set(found), [number for number, _at in opened].count("2")), ({"1", "3", "4"}, reader.REFUSALS))

    def test_somebody_else_gets_a_turn(self):
        movies = [str(number) for number in range(1000)]
        found, opened = self.run_with(lambda *_: {}, movies=movies)
        gaps = [b - a for (_, a), (_, b) in zip(opened, opened[1:])]
        self.assertEqual((len(found), max(gaps), gaps.count(max(gaps))), (1000, reader.PAUSE + 1, 1))
        self.assertLess(len(self.run_with(lambda *_: {}, minutes=10, movies=movies)[0]), 700)


if __name__ == "__main__":
    unittest.main()
