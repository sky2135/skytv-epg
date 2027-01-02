"""The text of a list that somebody brings along: unpacked, and with the letters it was written with.

Lists are joined from others, so one file can hold several encodings. A part that
isn't UTF-8 was written with the code page of its language, and the file doesn't
say which. The letters do: a wrong page puts signs, capitals or another alphabet
inside the words, or letters that no language uses often.
"""
from __future__ import annotations

import bz2
import codecs
from collections.abc import Callable, Iterator, Sequence
import gzip
import io
import lzma
import re
from typing import IO, NamedTuple
import zipfile
import zlib

MAX_BYTES = 512 << 20
SAMPLE, LONGEST_PART = 400, 200  # so many parts settle the code page of a file, and so much of each
_NEVER_IN_TEXT = bytes(byte for byte in range(32) if byte not in b"\t\n\v\f\r\x1b")


class UnreadableText(ValueError):
    """What stands in the file is never part of the message."""


def utf8(content: bytes) -> bytes:
    """The file as UTF-8 without marks, with one way to end a line."""
    content = _unpacked(content)
    if wide := _wide_encoding(content):
        content = content.decode(wide, "replace").encode()
    if codecs.BOM_UTF8 in content:  # joined files have them in the middle too
        content = content.replace(codecs.BOM_UTF8, b"")
    if not _is_utf8(content):
        content = _in_one_encoding(content)
    for odd, usual in ((b"\0", b""), (b"\r\n", b"\n"), (b"\r", b"\n")):
        if odd in content:
            content = content.replace(odd, usual)
    start = content[:1 << 16]
    if (len(start) - len(start.translate(None, _NEVER_IN_TEXT))) * 50 > len(start):
        raise UnreadableText("This is no text.")
    return content


# --- Packed files -------------------------------------------------------------

def _largest_file(content: bytes) -> IO[bytes]:
    archive = zipfile.ZipFile(io.BytesIO(content))
    return archive.open(max(archive.infolist(), key=lambda file: file.file_size))


_PACKED: tuple[tuple[bytes, Callable[[bytes], IO[bytes]]], ...] = (
    (b"\x1f\x8b", lambda content: gzip.GzipFile(fileobj=io.BytesIO(content))),
    (b"PK\x03\x04", _largest_file),
    (b"BZh", lambda content: bz2.BZ2File(io.BytesIO(content))),
    (b"\xfd7zXZ\0", lambda content: lzma.LZMAFile(io.BytesIO(content))),
    *((mark, lambda content: io.BytesIO(zlib.decompressobj().decompress(content, MAX_BYTES + 1)))
      for mark in (b"x\x01", b"x\x9c", b"x\xda")),
)


def _unpacked(content: bytes) -> bytes:
    for _ in range(3):  # some are packed by hand and once more by their server
        opened = next((opened for mark, opened in _PACKED if content.startswith(mark)), None)
        if len(content) > MAX_BYTES:
            raise UnreadableText("The list is too long.")
        if not opened:
            return content
        try:
            with opened(content) as packed:
                content = packed.read(MAX_BYTES + 1)
        except (OSError, EOFError, zlib.error, lzma.LZMAError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
            raise UnreadableText("The packed list is damaged.") from exc
    return content


# --- UTF-16 and UTF-32 --------------------------------------------------------
_WIDE = ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))
# Without a mark, by the places that are empty in every four bytes of Latin text.
_EMPTY_PLACES = {(False, True, False, True): "utf-16-le", (True, False, True, False): "utf-16-be",
                 (False, True, True, True): "utf-32-le", (True, True, True, False): "utf-32-be"}


def _wide_encoding(content: bytes) -> str:
    if marked := next((name for mark, name in _WIDE if content.startswith(mark)), ""):
        return marked
    start = content[:4096]
    return _EMPTY_PLACES.get(tuple(start[place::4].count(0) * 10 > len(start) for place in range(4)), "")  # type: ignore[arg-type]


# --- Code pages ---------------------------------------------------------------

def _is_utf8(content: bytes) -> bool:
    decoder = codecs.getincrementaldecoder("utf-8")()
    try:
        for start in range(0, len(content), 1 << 20):  # as a whole it would take four times its size
            decoder.decode(content[start:start + (1 << 20)])
        decoder.decode(b"", True)
    except UnicodeDecodeError:
        return False
    return True


class _Letters(NamedTuple):
    page: str
    often: frozenset[str]
    seldom: frozenset[str] = frozenset()
    alphabet: bool = False  # words have only its letters, and none of ours


def _alphabets() -> Iterator[_Letters]:
    for page, *languages in (
            ("cp1252", "éèêàçëïôûùâî", "éíóáñúü", "äöüß", "åäöæøé", "ãçáéíóêõâúà", "àèéìòù", "áíóöéúæ"),
            ("cp1254", "ıışğçöüâİ"), ("cp1250", "ąęłśćżóńź", "áíéěýčšřžůúťďňôľä", "áéőöüóűíú", "ăîâşţ", "čšžćđ"),
            ("cp1257", "āēīšūžčņļģķ", "ėšųžįąūęč", "äõöüšž")):
        for often in languages:
            yield _Letters(page, frozenset(often))
    russian, greek = ("оеаинтсрвлкм", "дпуяыьгзбчйхжшюцщэфъёіїєґўјљњћђџ"), ("αοιετσνηυρπκλςμάέήίόύώ", "γδωθχφβζξψϊϋΐΰ")
    for page, often, seldom in (
            ("cp1251", *russian), ("koi8-r", *russian), ("cp866", *russian), ("cp1253", *greek),
            ("cp1255", "יוהלאמרתבשנםדפקעחןכ", "טגסזצךףץ"), ("cp1256", "اليرةمنوتبدسعكفقحجشصخط", "زذضظثغءئآأإىهؤپچژگ"),
            ("cp874", "กขคงจชซญณดตถทนบปผพฟมยรลวศสหอะัาำิีึืุูเแโใไ็่้์", "ฃฅฆฌฎฏฐฑฒธฝภษฬฮๆ๊๋")):
        yield _Letters(page, frozenset(often), frozenset(seldom), True)
    # Chinese comes last, because Korean and much else looks like it.
    for page in ("euc-kr", "shift-jis", "big5", "gb18030"):
        yield _Letters(page, frozenset(), alphabet=True)


_ALPHABETS = tuple(_alphabets())
_PAGES = tuple(dict.fromkeys(letters.page for letters in _ALPHABETS))
# Few lists are written with these, so a word or two must not decide for them.
_SELDOM = {"cp1253": 1, "cp1255": 1, "gb18030": 2, "koi8-r": 2, "cp866": 3, "cp874": 3, "euc-kr": 2, "shift-jis": 3, "big5": 3}
# The usual characters stand first in their tables.
_USUAL = {"euc-kr": ("euc-kr", 0xB0, 0xC8), "shift-jis": ("shift-jis", 0x81, 0x97), "big5": ("big5", 0xA4, 0xC6), "gb18030": ("gb2312", 0xB0, 0xD7)}
_PART = re.compile(rb'[^\n"]+')


def _in_one_encoding(content: bytes) -> bytes:
    broken = [part for part in {match.group() for match in _PART.finditer(content)} if not _is_utf8(part) and not _cut_letter(part)]
    broken.sort()  # the same answer for the same list
    sample = broken[::len(broken) // SAMPLE + 1]
    usual = _best_page(sample)
    read = {part: part.decode(_page_of(part, usual), "replace").encode() for part in broken}

    def repaired(match: re.Match[bytes]) -> bytes:
        part = match.group()
        return read.get(part) or (part if part.isascii() or _is_utf8(part) else _cut_letter(part))
    return _PART.sub(repaired, content)


def _cut_letter(part: bytes) -> bytes:
    """UTF-8 in which a letter lost a part, because somebody cut the name at so many bytes."""
    kept = part.decode("utf-8", "ignore")
    whole = kept.encode()
    return whole if sum(not letter.isascii() for letter in kept) > len(part) - len(whole) else b""


def _best_page(parts: Sequence[bytes]) -> str:
    def points(page: str) -> float:
        read = [_points(part, page) for part in parts]
        # Every language that it takes costs a point. Otherwise Lithuanian is a bit of Czech, Hungarian, and Romanian.
        return sum(points for points, _ in read) - len({language for _, language in read}) - _SELDOM.get(page, 0)
    return max(_PAGES, key=points)


def _page_of(part: bytes, usual: str) -> str:
    """The page of the whole file, unless this part was clearly written with another."""
    points = _points(part, usual)[0]
    if points >= sum(byte > 127 for byte in part[:LONGEST_PART]) / 2:
        return usual
    other = _best_page([part])
    return other if _points(part, other)[0] >= points + (2 if points > 0 else 1) + _SELDOM.get(other, 0) else usual


def _points(part: bytes, page: str) -> tuple[float, int]:
    """How well a part reads with a code page, and as which of its languages.

    A point for each byte of a letter that the language uses often.
    """
    part = part[:LONGEST_PART]
    text = part.decode(page, "replace")
    letters = [(before, letter, behind) for before, letter, behind in zip(" " + text, text, text[1:] + " ") if not letter.isascii()]
    points, language = max((sum(_point(*letter, alphabet) for letter in letters), -place)
                           for place, alphabet in enumerate(_ALPHABETS) if alphabet.page == page)
    return points / max(1, len(letters)) * sum(byte > 127 for byte in part), language


def _point(before: str, letter: str, behind: str, alphabet: _Letters) -> float:
    if not letter.isalpha() and letter not in alphabet.often:
        return -2.0 if before.isalpha() or behind.isalpha() else -0.5
    small = letter.lower()
    if alphabet.page in _USUAL:
        return 1.0 if _is_usual(letter, *_USUAL[alphabet.page]) else -0.2
    points = 1.0 if small in alphabet.often or letter in alphabet.often else 0.4 if small in alphabet.seldom else 0.0
    if before.islower() and letter.isupper():  # "пЕРВЫЙ"
        points -= 2
    if alphabet.alphabet:
        points -= (before.isascii() and before.isalpha()) + (behind.isascii() and behind.isalpha())
        points -= letter in "ςךםןףץ" and behind.isalpha()  # these only end a word
    elif not before.isascii() and before.isalpha() and not behind.isascii() and behind.isalpha():
        points -= 1.5  # with our alphabet, three such letters in a row are rare
    return points


def _is_usual(letter: str, table: str, first: int, last: int) -> bool:
    try:
        code = letter.encode(table)
    except UnicodeEncodeError:
        return False
    return len(code) == 2 and first <= code[0] <= last
