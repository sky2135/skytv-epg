"""Read the programmes of XMLTV files, and big files quickly.

``read_programme`` is the one place that turns a <programme> element into what a
guide shows of it. Both readers of guide files use it.

EPGShare's file holds three million programmes, 1.9 GB of text. Python needs
minutes to take every element of it from a parser one after the other. So
``BigFile`` cuts the text behind a programme every few megabytes, and several
processes at once parse each piece as a document of its own. This is as strict as
parsing the file in one go: a cut inside a comment or a CDATA section leaves two
halves that are no XML, and that ends the reading, like any other fault in the
file.
"""
from __future__ import annotations

from collections import Counter, deque
from collections.abc import Iterator, Mapping, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import hashlib
import json
import multiprocessing
import os
import re
from typing import Any, BinaryIO, NamedTuple

from lxml import etree

if __package__:
    from . import programme_text
    from .epg_programme_details import programme_details
else:
    import programme_text
    from epg_programme_details import programme_details

MAX_CATEGORY_VALUES = 64
MAX_RECORD_CHILD_ELEMENTS = 10_000
# A programme whose end the source doesn't give, or gives before its start.
ASSUMED_SECONDS = 3600
PIECE_BYTES = 1 << 23
# Neither a programme nor everything before the first one is longer than this.
MAX_RECORD_BYTES = 1 << 28
# So many pieces wait for a free process.
WAITING_PIECES = 2

INVALID_XML_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_TIME = re.compile(r"(\d{12}|\d{14})(?:\s+(Z|UTC|GMT|[+-]\d{4}))?", re.I)
_ENGLISH = frozenset({"en", "eng", "en-us", "en-gb"})
_OPENING, _CLOSING = b"<programme", b"</programme>"
_as_json = json.JSONEncoder(ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode
_too_many_elements = etree.XPath(f"boolean(/*/*[count(descendant::*) > {MAX_RECORD_CHILD_ELEMENTS}])")


class XmltvError(ValueError):
    """A file that can't be read. Its text is never part of the message."""


def clean_text(value: object, maximum: int = 500) -> str:
    text = " ".join(str(value or "").split())
    return INVALID_XML_RE.sub("", text)[:maximum]


def clean_identifier(value: object, maximum: int = 300) -> str:
    """Clean an opaque XMLTV identifier without changing internal spacing.

    Some real provider IDs contain consecutive spaces. Those spaces are part
    of the identifier, so the display-text normalizer must not be used here.
    XML attribute whitespace is normalized one character at a time, matching
    XML parsing rules, while consecutive normal spaces remain consecutive.
    """
    text = str(value or "").replace("\t", " ").replace("\r", " ").replace("\n", " ")
    return INVALID_XML_RE.sub("", text).strip()[:maximum]


def local_name(tag: object) -> str:
    return str(tag).rsplit("}", 1)[-1]


def _inner_text(element: etree._Element) -> str:
    return "".join(element.itertext()) if len(element) else element.text or ""


def preferred_child_text(element: etree._Element, name: str) -> str:
    """The English text of the children with this name, or else the first one."""
    return _preferred(child for child in element if local_name(child.tag) == name)


def _preferred(children: Iterator[etree._Element] | Sequence[etree._Element]) -> str:
    first = ""
    for child in children:
        value = clean_text(programme_text.plain(_inner_text(child)), 2_000)
        if value and (child.get("lang") or "").casefold() in _ENGLISH:
            return value
        first = first or value
    return first


def child_texts(element: etree._Element, name: str) -> list[str]:
    return _distinct(child for child in element if local_name(child.tag) == name)


def _distinct(children: Iterator[etree._Element] | Sequence[etree._Element]) -> list[str]:
    result: list[str] = []
    for child in children:
        value = clean_text(_inner_text(child), 300)
        if value and value not in result:
            result.append(value)
            if len(result) >= MAX_CATEGORY_VALUES:
                break
    return result


@lru_cache(maxsize=200_000)
def parse_xmltv_time(value: str | None) -> int | None:
    match = _TIME.fullmatch(str(value or "").strip())
    if match is None:
        return None
    stamp, zone = match.groups()
    try:
        parsed = datetime.strptime(stamp, "%Y%m%d%H%M%S" if len(stamp) == 14 else "%Y%m%d%H%M")
    except ValueError:
        return None
    offset = timedelta()
    if zone and zone[0] in "+-":
        hours, minutes = int(zone[1:3]), int(zone[3:5])
        if hours > 23 or minutes > 59:
            return None
        offset = timedelta(hours=hours, minutes=minutes) * (1 if zone[0] == "+" else -1)
    return int(parsed.replace(tzinfo=timezone(offset)).timestamp())


def programme_quality(title: str, subtitle: str, description: str, categories: Sequence[str]) -> int:
    """How much a programme says. Of two at the same time with one title the better one stays."""
    return (min(len(title), 160) + (40 if subtitle else 0) + min(len(description), 400) // 10
            + min(len(categories), 8) * 10)


class Programme(NamedTuple):
    """A row of the build's table ``programmes``, without its source and channel."""

    start_epoch: int
    stop_epoch: int
    title: str
    subtitle: str
    description: str
    categories_json: str
    quality: int
    details_json: str


def read_programme(
    element: etree._Element, *, window_start: int, counts: Counter[str] | Any,
    allow_icons: bool = True, source_base_url: str = "",
) -> Programme | None:
    """What the guide shows of a programme, or None if it can't be used or is over.

    ``counts`` notes why, and how many ends the source didn't give.
    """
    start = parse_xmltv_time(element.get("start"))
    stop = parse_xmltv_time(element.get("stop"))
    parts: dict[str, list[etree._Element]] = {"title": [], "sub-title": [], "desc": [], "category": []}
    facts = []
    for child in element:
        name = local_name(child.tag)
        (parts[name] if name in parts else facts).append(child)
    title = _preferred(parts["title"])
    if start is None:
        counts["invalid_start"] += 1
        return None
    if not title:
        counts["blank_title"] += 1
        return None
    stop_inferred = stop is None or stop <= start
    if stop_inferred:
        stop = start + ASSUMED_SECONDS
        counts["synthesized_stop"] += 1
    if stop <= window_start:
        counts["outside_window"] += 1
        return None
    title, subtitle, description, episode = programme_text.words(
        title, _preferred(parts["sub-title"]), _preferred(parts["desc"]))
    categories = _distinct(parts["category"])
    details = programme_details(
        facts, allow_icons=allow_icons, source_base_url=source_base_url, stop_inferred=stop_inferred)
    if episode:
        details.setdefault("episode", [{"system": "onscreen", "value": episode}])
    counts["selected_programmes"] += 1
    return Programme(
        start, stop, title, subtitle, description, _as_json(categories),
        programme_quality(title, subtitle, description, categories), _as_json(details))


# --- Big files -------------------------------------------------------------
@dataclass(frozen=True)
class Reading:
    """What to take from a file."""

    window_start: int
    targets: Mapping[str, str]  # the channel IDs to read, and under which one to keep each
    allow_icons: bool = True
    source_base_url: str = ""
    marks: bool = False  # note how the listings stand in the file, and which are equal


@dataclass
class Piece:
    """What one piece of the file held."""

    counts: Counter[str] = field(default_factory=Counter)
    programmes: list[tuple[str, Programme]] = field(default_factory=list)
    # {channel ID: (its programmes, a number that is equal only for equal ones)}
    marks: dict[str, tuple[int, int]] = field(default_factory=dict)
    runs: list[str] = field(default_factory=list)  # the channel IDs, each as often as its programmes begin


def parse(text: bytes) -> etree._Element:
    """Parse a document strictly: no repairs, no entities, no network."""
    try:
        return etree.fromstring(text, etree.XMLParser(
            recover=False, huge_tree=False, load_dtd=False, no_network=True,
            resolve_entities=False, remove_comments=True, remove_pis=True))
    except etree.XMLSyntaxError as exc:
        raise XmltvError("The XMLTV input is malformed or truncated.") from exc


def split(stream: BinaryIO) -> Iterator[bytes]:
    """The text before the first programme, then whole programmes in pieces, then the end.

    A file without programmes comes in one part.
    """
    text, closing, started = b"", 0, False
    while block := stream.read(PIECE_BYTES):
        searched = max(0, len(text) - len(_CLOSING))
        text += block
        if not started:
            begin = text.find(_OPENING, searched)
            if begin >= 0:
                yield text[:begin]
                text, searched, started = text[begin:], 0, True
        if started and (closing := text.rfind(_CLOSING, searched)) >= 0:
            closing += len(_CLOSING)
            yield text[:closing]
            text = text[closing:]
        if len(text) > MAX_RECORD_BYTES:
            raise XmltvError("The XMLTV input has a record that is too long.")
    yield text


def _check_records(root: etree._Element, allowed: str) -> None:
    for name in {local_name(child.tag) for child in root}:
        if name != allowed:
            raise XmltvError(
                "The XMLTV input has a channel after programmes began." if name == "channel"
                else "The XMLTV input has an unknown element.")
    if _too_many_elements(root):
        raise XmltvError("An XMLTV record has too many elements.")


def read_piece(text: bytes, reading: Reading) -> Piece:
    """Read whole <programme> elements that stand in one <tv> element."""
    root = parse(text)
    _check_records(root, "programme")
    piece = Piece(Counter(programme_elements=len(root)))
    targets, marks = reading.targets, piece.marks
    for element in root:
        channel = element.get("channel") or ""
        if reading.marks:
            if not piece.runs or piece.runs[-1] != channel:
                piece.runs.append(channel)
            count, mark = marks.get(channel, (0, 0))
            told = f"{element.get('start')}\0{element.findtext('title')}".encode()
            # A sum doesn't depend on where the file is cut, nor on the order.
            marks[channel] = count + 1, mark + int.from_bytes(hashlib.blake2b(told, digest_size=8).digest())
        if target := targets.get(channel):
            if programme := read_programme(
                element, window_start=reading.window_start, counts=piece.counts,
                allow_icons=reading.allow_icons, source_base_url=reading.source_base_url,
            ):
                piece.programmes.append((target, programme))
    return piece


_reading = Reading(0, {})  # of this process


def _start(reading: Reading) -> None:
    global _reading
    _reading = reading


def _read(text: bytes) -> Piece:
    return read_piece(text, _reading)


class BigFile:
    """An XMLTV file whose channels all stand before its programmes."""

    def __init__(self, stream: BinaryIO) -> None:
        self._parts = split(stream)
        head, self._next = next(self._parts), next(self._parts, None)
        # ``split`` gives a file without programmes in one part, which has the file's own end.
        self.root = parse(head if self._next is None else head + b"</tv>")
        if local_name(self.root.tag) != "tv":
            raise XmltvError("The input is not an XMLTV <tv> document.")
        _check_records(self.root, "channel")
        empty = etree.tostring(etree.Element(self.root.tag, nsmap=self.root.nsmap)).removesuffix(b"/>")
        encoding = self.root.getroottree().docinfo.encoding or "UTF-8"
        self._opening = f'<?xml version="1.0" encoding="{encoding}"?>'.encode() + empty + b">"

    def _pieces(self) -> Iterator[bytes]:
        while (text := self._next) is not None:
            self._next = next(self._parts, None)
            yield self._opening + text + (b"</tv>" if self._next is not None else b"")  # the last one has the file's own end

    def read(self, reading: Reading, *, processes: int | None = None) -> Iterator[Piece]:
        """The pieces in the file's order."""
        processes = processes or max(1, (os.cpu_count() or 1) - 1)
        if processes == 1:
            for text in self._pieces():
                yield read_piece(text, reading)
            return
        waiting: deque[Future[Piece]] = deque()
        with ProcessPoolExecutor(
            processes, mp_context=multiprocessing.get_context("fork"), initializer=_start, initargs=(reading,),
        ) as pool:
            for text in self._pieces():
                waiting.append(pool.submit(_read, text))
                if len(waiting) >= processes + WAITING_PIECES:
                    yield waiting.popleft().result()
            while waiting:
                yield waiting.popleft().result()
