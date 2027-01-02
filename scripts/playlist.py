"""Read the channel list that somebody brings along, however it is written.

An M3U playlist, the answers of an Xtream server (``get_live_streams``, and
``get_live_categories`` for the names of the folders), or a table with names and
categories. A broken line costs that line and never the list. Movies and shows
that stand in the same playlist are left out.

The address of a stream holds its owner's login. Only the channel's number in
the provider's system is taken from it. The address itself is never kept, shown,
or part of an error message, and a made-up ID does not depend on it.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
import csv
from dataclasses import dataclass, field
import gzip
import hashlib
import html
import io
import json
import re
from typing import Any, NamedTuple
from urllib.parse import parse_qs, unquote, urlsplit
import zlib

MAX_BYTES = 512 << 20
MAX_CHANNELS = 200_000


class PlaylistError(ValueError):
    """A list that can't be read at all. What stands in it is never part of the message."""


class Channel(NamedTuple):
    stream_id: str
    name: str
    category: str = ""
    guide_id: str = ""  # under which the provider's own guide has the channel
    number: str = ""
    category_id: str = ""  # Xtream servers number their folders


@dataclass(frozen=True)
class Playlist:
    channels: tuple[Channel, ...]
    left_out: Mapping[str, int] = field(default_factory=dict)  # why, and how many


def read(content: bytes, categories: bytes | None = None) -> Playlist:
    """The channels of a list. ``categories`` is an Xtream server's answer with the names of its folders."""
    text = _decoded(content)
    left_out: Counter[str] = Counter()
    start = text.lstrip()[:1]
    if start and start in "[{":
        found = _xtream(_json(text), _folders(_json(_decoded(categories))) if categories else {}, left_out)
    elif re.search(r"^\s*#EXT(?:INF|M3U)", text[:1 << 20], re.I | re.M):
        found = _m3u(text, left_out)
    else:
        found = _table(text)
    channels: dict[str, Channel] = {}
    alike: Counter[tuple[str, str]] = Counter()
    for channel in found:
        channel = channel._replace(name=_shown(channel.name), category=_shown(channel.category))
        if not channel.name:
            left_out["without a name"] += 1
            continue
        alike[channel.name, channel.category] += 1
        known = channels.get(channel.stream_id)
        if known and known.name == channel.name:
            left_out["the same stream again"] += 1
            continue
        if not channel.stream_id or known:  # two providers in one list can use the same number
            told = f"{channel.name}\0{channel.category}\0{alike[channel.name, channel.category]}"
            channel = channel._replace(stream_id="p" + hashlib.sha256(told.encode()).hexdigest()[:20])
        channels[channel.stream_id] = channel
        if len(channels) > MAX_CHANNELS:
            raise PlaylistError(f"The list has more than {MAX_CHANNELS:,} channels.")
    if not channels:
        raise PlaylistError("The list has no channels.")
    return Playlist(tuple(channels.values()), dict(left_out))


def _shown(text: str) -> str:
    return " ".join(html.unescape(text).split())


def _decoded(content: bytes) -> str:
    if content[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(content)) as packed:
                content = packed.read(MAX_BYTES + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise PlaylistError("The packed list is damaged.") from exc
    if len(content) > MAX_BYTES:
        raise PlaylistError("The list is too long.")
    if content[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return content.decode("utf-16", "replace")
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Lists are joined from others, so each line has its own encoding.
        text = "\n".join(_line(line) for line in content.removeprefix(b"\xef\xbb\xbf").split(b"\n"))
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\0", "")


def _line(line: bytes) -> str:
    try:
        return line.decode("utf-8")
    except UnicodeDecodeError:
        return line.decode("cp1252", "replace")


# --- M3U ---------------------------------------------------------------------
# A value ends at the quote that another attribute, the comma or the end follows: tvg-name="UK: "Dave" HD".
_ENDS = r"(?=\s*(?:,|$|[;\s]\s*[A-Za-z][\w.:-]*\s*=))"
_ATTRIBUTE = re.compile(
    rf"""[\s;]*([A-Za-z][\w.:-]*)\s*=\s*(?:"(.*?)"{_ENDS}|'(.*?)'{_ENDS}|([^\s,"']*))""")
_DURATION = re.compile(r"\s*[-+]?[\d.]*")
_ATTRIBUTE_BEHIND_A_COMMA = re.compile(r"\s*,\s*(?=[A-Za-z][\w.:-]*=[\"'])")
_KINDS = frozenset("movie movies vod film films series serie tvshow tvshows episode episodes".split())
_FILM_FILE = re.compile(r"\.(?:mp4|mkv|avi|mov|wmv|m4v|webm|divx|vob)\Z", re.I)
_FILM_FOLDER = re.compile(r"/(?:movies?|series|vod)/", re.I)


def _m3u(text: str, left_out: Counter[str]) -> Iterator[Channel]:
    told: tuple[dict[str, str], str] | None = None
    group = ""
    for line in text.split("\n"):
        line = line.strip()
        if not line:
            continue
        opening = line[:8].upper()
        if opening.startswith("#EXTINF"):
            if told:  # the one before has no address, as in a list that was cleaned of them
                yield _entry(*told, group, "")
                group = ""
            told = _extinf(line)
        elif opening.startswith("#EXTGRP"):
            group = line.partition(":")[2].strip()
        elif line[0] != "#":
            if not told:
                left_out["an address without a name"] += 1
            elif _is_film(told[0], line):
                left_out["a movie or show"] += 1
            else:
                yield _entry(*told, group, line)
            told, group = None, ""
    if told:
        yield _entry(*told, group, "")


def _extinf(line: str) -> tuple[dict[str, str], str]:
    """The attributes of ``#EXTINF:-1 tvg-id="a" group-title="b",Name``, and the name."""
    rest = line.partition(":")[2]
    attributes: dict[str, str] = {}
    position = _DURATION.match(rest).end()  # type: ignore[union-attr]  # it matches nothing too
    while True:
        if comma := _ATTRIBUTE_BEHIND_A_COMMA.match(rest, position):
            position = comma.end()
        if not (found := _ATTRIBUTE.match(rest, position)):
            break
        value = next((value for value in found.groups()[1:] if value is not None), "")
        attributes.setdefault(found[1].casefold().replace("_", "-"), value.strip())
        position = found.end()
    before, comma_sign, name = rest[position:].partition(",")
    if before.strip():  # a quote that nothing explains
        name = rest.rpartition('",')[2] if '",' in rest else rest.rpartition(",")[2] if comma_sign else rest[position:]
    return attributes, name.strip()


def _entry(attributes: Mapping[str, str], name: str, group: str, address: str) -> Channel:
    def first(*keys: str) -> str:
        return next((value for key in keys if (value := attributes.get(key))), "")
    return Channel(
        _stream_number(address), name or first("tvg-name"), first("group-title", "group") or group,
        first("tvg-id", "epg-id", "channel-id"), first("tvg-chno", "channel-number", "ch-number"))


def _is_film(attributes: Mapping[str, str], address: str) -> bool:
    if {attributes.get("tvg-type", "").casefold(), attributes.get("type", "").casefold()} & _KINDS:
        return True
    path = _parts(address)[0]
    return bool(_FILM_FILE.search(path) or _FILM_FOLDER.search(path))


def _parts(address: str) -> tuple[str, str]:
    """The path and the query of an address."""
    try:
        parts = urlsplit(address.partition("|")[0])  # "http://…/1.ts|User-Agent=…"
    except ValueError:
        return "", ""
    return parts.path, parts.query


def _stream_number(address: str) -> str:
    """The provider's number of a channel: the end of ``/live/<name>/<password>/<number>.ts``.

    With fewer parts the last one could be a part of the login.
    """
    path, query = _parts(address)
    parts = path.split("/")
    last = re.sub(r"\.[A-Za-z0-9]{1,5}\Z", "", unquote(parts[-1]))
    if len(parts) > 3 and re.fullmatch(r"[0-9]{1,12}", last):
        return last
    return next((number for number in parse_qs(query).get("stream", ()) if re.fullmatch(r"[0-9]{1,12}", number)), "")


# --- Xtream ------------------------------------------------------------------

def _json(text: str) -> list[Mapping[str, Any]]:
    """The records of an answer: a list of them, or some servers' {"0": {…}, "1": {…}}."""
    try:
        answer = json.loads(text)
    except ValueError as exc:
        raise PlaylistError("The server's answer is damaged.") from exc
    records: Iterable[Any] = answer.values() if isinstance(answer, dict) else answer if isinstance(answer, list) else ()
    return [record for record in records if isinstance(record, dict)]


def _said(record: Mapping[str, Any], *keys: str) -> str:
    return next((str(value) for key in keys if (value := record.get(key)) not in (None, "", [])), "")


def _folders(records: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    return {_said(record, "category_id"): _said(record, "category_name") for record in records}


def _xtream(
    records: Iterable[Mapping[str, Any]], folders: Mapping[str, str], left_out: Counter[str],
) -> Iterator[Channel]:
    for record in records:
        if _said(record, "stream_type").casefold() in _KINDS:
            left_out["a movie or show"] += 1
            continue
        yield Channel(
            _said(record, "stream_id", "id"), _said(record, "name", "stream_display_name", "title"),
            _said(record, "category_name") or folders.get(_said(record, "category_id"), ""),
            _said(record, "epg_channel_id", "epg_id"), _said(record, "num"), _said(record, "category_id"))


# --- Tables ------------------------------------------------------------------
_COLUMNS: Mapping[str, tuple[str, ...]] = {
    "stream_id": ("stream_id", "stream", "id"),
    "name": ("channel_name", "name", "channel", "title", "stream_display_name"),
    "category": ("category_name", "category", "group_title", "group", "folder", "bouquet"),
    "guide_id": ("tvg_id", "epg_channel_id"),
    "number": ("channel_number", "number", "num", "tvg_chno"),
    "category_id": ("category_id",),
}


def _table(text: str) -> Iterator[Channel]:
    heading = text.partition("\n")[0]
    rows = csv.reader(io.StringIO(text), delimiter=max(",;\t|", key=heading.count))
    try:
        titles = [re.sub(r"[\s-]+", "_", title.strip().casefold()) for title in next(rows, [])]
        columns = {part: next((titles.index(title) for title in known if title in titles), None)
                   for part, known in _COLUMNS.items()}
        if columns["name"] is None:
            raise PlaylistError("The list is no playlist, no answer of a server, and no table with channel names.")
        for row in rows:
            yield Channel(**{part: row[place].strip() if place is not None and place < len(row) else ""
                             for part, place in columns.items()})
    except csv.Error as exc:
        raise PlaylistError("The table is damaged.") from exc
