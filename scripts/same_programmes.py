"""Find the listing in the guide source that shows what a guide that ends soon shows.

Many providers send their own guide only until the end of their day. The same
channel often stands in the source for days, under a name that a search by name
can't know: "VRT.CANVAS" for Canvas, "CTV.Wild" for what is still sold as Animal
Planet. The programmes tell it. One reading of the source compares every listing
with all these guides at once; whether two are really the same channel is for
``guide_lengthening.twin`` to say.

The source is read as text, because parsing all of it again would take minutes.
A source that is written in another way only means that nothing is found.
"""
from __future__ import annotations

import html
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Callable, Container, Iterable, Iterator, Mapping, Sequence
from functools import lru_cache
from itertools import groupby
from operator import itemgetter
from typing import Any, BinaryIO, TypeVar

# A listing is worth a closer look when it starts so many programmes at the same minute.
SAME_PROGRAMMES = 5
# The listings with the most of them are kept; one may be the guide itself.
LISTINGS_PER_GUIDE = 6
BLOCK_BYTES = 1 << 24

_OPENING, _CLOSING = b"<programme ", b"</programme>"
_CHANNEL = re.compile(rb'<channel\b[^>]*\bid="([^"]*)".*?</channel>', re.DOTALL)
_TITLE = re.compile(rb"<title\b[^>]*>([^<]*)</title>")
_PICTURE = re.compile(rb'<icon\b[^>]*\bsrc="([^"]*)"')

Guide = TypeVar("Guide")


def _text(value: bytes) -> str:
    return html.unescape(value.decode("utf-8", "replace")).strip()


@lru_cache(maxsize=500_000)
def _plain(title: str) -> str:
    """Letters and digits only: "Nouvelles, l'édition" and "NOUVELLES L'EDITION"."""
    return "".join(c for c in unicodedata.normalize("NFKD", title).casefold() if c.isalnum())


def _attribute(element: bytes, name: bytes) -> bytes:
    start = element.find(name)
    return element[start + len(name):element.find(b'"', start + len(name))] if start >= 0 else b""


class Source:
    """The source's listings, one after the other, and what it says about their channels."""

    def __init__(self, stream: BinaryIO) -> None:
        self._stream = stream
        self._head = b""  # everything before the first programme: the <channel> elements

    def programmes(self) -> Iterator[tuple[bytes, bytes, bytes]]:
        """(channel, start, whole element) of every programme."""
        text, started = b"", False
        while block := self._stream.read(BLOCK_BYTES):
            text += block
            done = 0
            while (start := text.find(_OPENING, done)) >= 0 and (end := text.find(_CLOSING, start)) >= 0:
                if not started:
                    self._head, started = text[:start], True
                done = end + len(_CLOSING)
                element = text[start:done]
                tag = element[:element.find(b">")]
                yield _attribute(tag, b' channel="'), _attribute(tag, b' start="'), element
            text = text[done:]

    def channels(self, wanted: Iterable[bytes]) -> bytes:
        """The <channel> elements of these channels."""
        wanted = set(wanted)
        return b"\n".join(found[0] for found in _CHANNEL.finditer(self._head) if found[1] in wanted)

    def pictures(self) -> dict[str, str]:
        """{channel: address of its picture}, for those that have one."""
        return {_text(found[1]): _text(picture[1]) for found in _CHANNEL.finditer(self._head)
                if (picture := _PICTURE.search(found[0]))}


def _by_programme(guides: Mapping[Guide, Iterable[Sequence[Any]]]) -> dict[tuple[int, str], set[Guide]]:
    wanted: dict[tuple[int, str], set[Guide]] = defaultdict(set)
    for guide, programmes in guides.items():
        for start, _, title, *_ in programmes:
            if plain := _plain(title):
                wanted[start, plain].add(guide)
    return wanted


def find_stored(
    guides: Mapping[Guide, Iterable[Sequence[Any]]], listings: Iterable[tuple[str, int, str]],
    repeated: Container[str] = (), *, most: int | None = None,
) -> dict[Guide, tuple[str, ...]]:
    """Like ``find``, in (channel, start, title) of all the source's programmes, channel by channel.

    ``repeated`` are the IDs that two websites use.
    """
    wanted = _by_programme(guides)
    minutes = {start for start, _ in wanted}
    best: dict[Guide, list[tuple[int, str]]] = defaultdict(list)
    for channel, listing in groupby(listings, key=itemgetter(0)):
        shared = Counter(guide for _, start, title in listing if start in minutes
                         for guide in wanted.get((start, _plain(title)), ()))
        for guide, count in shared.items():
            if count >= SAME_PROGRAMMES and channel not in repeated:
                best[guide].append((count, channel))
    return {guide: tuple(channel for _, channel in sorted(found, reverse=True)[:most or LISTINGS_PER_GUIDE])
            for guide, found in best.items()}


def find(
    guides: Mapping[Guide, Iterable[Sequence[Any]]], stream: BinaryIO, moment: Callable[[str], int | None],
    *, most: int | None = None,
) -> tuple[dict[Guide, tuple[str, ...]], bytes]:
    """The listings that may be a guide's channel, and an XMLTV file with these listings.

    A guide's programmes are sequences that start with (start, stop, title);
    ``moment`` reads the source's times. At most ``most`` listings are kept for a guide.
    """
    most = most or LISTINGS_PER_GUIDE
    wanted = _by_programme(guides)
    minutes = {start for start, _ in wanted}
    read = lru_cache(maxsize=None)(lambda value: moment(value.decode("ascii", "replace")))

    source = Source(stream)
    best: dict[Guide, list[tuple[int, bytes, bytes]]] = defaultdict(list)
    seen: set[bytes] = set()
    repeated: set[bytes] = set()
    for channel, listing in groupby(source.programmes(), key=itemgetter(0)):
        if channel in seen:  # two websites use this ID, so it is not clear whose programmes it has
            repeated.add(channel)
        seen.add(channel)
        elements, shared = [], Counter()
        for _, start, element in listing:
            elements.append(element)
            if (at := read(start)) in minutes:
                shared.update({guide for title in _TITLE.findall(element)
                               for guide in wanted.get((at, _plain(_text(title))), ())})
        text = b""
        for guide, count in shared.items():
            if count >= SAME_PROGRAMMES:
                text = text or b"\n".join(elements)
                best[guide] = sorted((*best[guide], (count, channel, text)), reverse=True)[:most]

    found = {guide: [(channel, text) for _, channel, text in listings if channel not in repeated]
             for guide, listings in best.items()}
    texts = {channel: text for listings in found.values() for channel, text in listings}
    return (
        {guide: tuple(_text(channel) for channel, _ in listings) for guide, listings in found.items() if listings},
        b"\n".join((b'<?xml version="1.0" encoding="UTF-8"?>\n<tv>', source.channels(texts), *texts.values(), b"</tv>\n")),
    )
