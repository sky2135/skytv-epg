"""Read the channel list that somebody brings along, however it is written.

An M3U playlist, the answers of an Xtream server (``get_live_streams`` or
``panel_api``, and ``get_live_categories`` for the names of the folders) or of a
Stalker portal, a table, with a heading or without, the bouquet of a satellite
receiver, or the playlist of a media player. A broken line costs that line and
never the list. Movies and shows that stand in the same list are left out.

The address of a stream holds its owner's login. Only the channel's number in
the provider's system is taken from it. The address itself is never kept, shown,
or part of an error message, and a made-up ID does not depend on it.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator, Mapping, Sequence
import csv
from dataclasses import dataclass, field
import hashlib
import html
import io
from itertools import islice, pairwise
import json
import re
from typing import Any, NamedTuple
from urllib.parse import parse_qs, unquote, urlsplit
from xml.etree import ElementTree

if __package__:
    from . import list_text
else:
    import list_text

MAX_CHANNELS = 200_000
LONGEST_LINE, LONGEST_NAME, MOST_LINES = 20_000, 250, 6


class PlaylistError(ValueError):
    """A list that can't be read at all. What stands in it is never part of the message."""


class Channel(NamedTuple):
    stream_id: str
    name: str
    category: str = ""
    guide_id: str = ""  # under which the provider's own guide has the channel
    number: str = ""
    category_id: str = ""  # Xtream servers number their folders
    country: str = ""  # as an attribute of its own


@dataclass(frozen=True)
class Playlist:
    channels: tuple[Channel, ...]
    left_out: Mapping[str, int] = field(default_factory=dict)  # why, and how many


def read(content: bytes, categories: bytes | None = None) -> Playlist:
    """The channels of a list. ``categories`` is an Xtream server's answer with the names of its folders."""
    left_out: Counter[str] = Counter()
    channels: dict[str, Channel] = {}
    alike: Counter[tuple[str, str]] = Counter()
    for channel in _with_every_folder(list(_found(_text(content), categories and _text(categories), left_out))):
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
    if not channels:
        raise PlaylistError("The list has no channels.")
    return Playlist(tuple(channels.values()), dict(left_out))


def _text(content: bytes) -> bytes:
    try:
        return list_text.utf8(content)
    except list_text.UnreadableText as exc:
        raise PlaylistError(str(exc)) from exc


def _found(content: bytes, categories: bytes | None, left_out: Counter[str]) -> Iterator[Channel]:
    """Everything in the list that could be a channel, with the texts as people read them."""
    start = content[:1 << 20].lstrip()
    if start[:1] in (b"{", b"[") and start[:10].lower() != b"[playlist]" or _WARNING.match(start):
        found = _answer(_json(content), _json(categories) if categories else [], left_out)
    elif is_m3u(content):
        found = _m3u(content, left_out)
    elif start[:1] == b"<":
        found = _media_player(content, left_out)
    elif re.search(rb"^(?:#SERVICE|File\d+=)", start, re.I | re.M):
        found = _pairs(content, left_out)
    else:
        found = _table(content, left_out)
    for count, channel in enumerate(found, start=1):
        if count > MAX_CHANNELS:
            raise PlaylistError(f"The list has more than {MAX_CHANNELS:,} channels.")
        yield channel._replace(
            stream_id=channel.stream_id if _ID.fullmatch(channel.stream_id) else "",
            name=_shown(channel.name), category=_shown(channel.category), guide_id=_shown(channel.guide_id))


_WARNING = re.compile(rb"(?:<br\b[^>]*>\s*)*<b>(?:warning|notice|deprecated|fatal error)\b", re.I)  # PHP's, in front of the answer
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}")
_NOTHING = frozenset("null none (null) undefined n/a nan nil".split())
_ENCODED = re.compile(r"%20|(?:%[C-F][0-9A-F](?:%[89AB][0-9A-F])+)", re.I)


def _shown(text: str) -> str:
    if "&" in text:  # some are escaped twice
        text = html.unescape(html.unescape(text))
    if "%" in text and _ENCODED.search(text):
        text = unquote(text)
    text = " ".join(text.split())[:LONGEST_NAME]
    return "" if text.casefold() in _NOTHING else text


def _with_every_folder(channels: Sequence[Channel]) -> Iterator[Channel]:
    """Some lists name a folder only once, at its first channel.

    There the first channel has one, most have none, and no two in a row have the same.
    """
    named = sum(bool(channel.category) for channel in channels)
    carries_on = (named > 1 and channels[0].category and named * 3 <= len(channels)
                  and not any(before.category == channel.category != "" for before, channel in pairwise(channels)))
    folder = ""
    for channel in channels:
        folder = channel.category or folder
        yield channel._replace(category=folder) if carries_on else channel


def _lines(content: bytes) -> Iterator[str]:
    for line in io.BytesIO(content):
        if line := line.strip():
            yield line[:LONGEST_LINE].decode("utf-8", "ignore")


# --- M3U ---------------------------------------------------------------------
# A value ends at the quote that another attribute, the comma or the end follows: tvg-name="UK: "Dave" HD".
_ENDS = r"(?=\s*(?:,|$|[;\s]\s*[A-Za-z][\w.:-]*\s*=))"
_ATTRIBUTE = re.compile(rf"""
    [\s;]*([A-Za-z][\w.:-]*)\s*=\s*(?:
        ""([^"\s,][^"]*)""                                      # as a table program writes it
        | "(.*?)"{_ENDS} | '(.*?)'{_ENDS} | [“”„«](.*?)[“”»]{_ENDS}
        | "([^"]*)" | '([^']*)'                                 # the comma behind it is missing
        | ["'“”„«]([^,]*)                                       # the quote behind it is missing
        | ([^\s,"']*))""", re.X)
_ATTRIBUTE_BEHIND_A_COMMA = re.compile(r"\s*,\s*(?=[A-Za-z][\w.:-]*=[\"'])")
_ATTRIBUTE_INSIDE = re.compile(r"\s[A-Za-z][\w.:]*-[\w.:-]+\s*=\s*(?=[\"'])")
_ENTRY = re.compile(r"#EXTINF\s*:?\s*[-+]?[\d.]*", re.I)
_DIRECTIVE = re.compile(r"(?=#(?:EXT(?:INF|GRP|M3U|VLCOPT)|KODIPROP)\b)", re.I)
_TAGS = re.compile(r"</?(?:br|p|pre|div|span|html|body)\b[^<>]*>", re.I)
_PICTURE = re.compile(r"data:image/[^\"',\s]*,?[^\"',\s]*", re.I)
_ADDRESS = re.compile(r"(?:https?|rtmp\w{0,2}|rts?pu?|udp|mmsh?|srt|hls|plugin|acestream|sop)://|magnet:\?", re.I)
_KINDS = frozenset("movie movies vod film films series serie tvshow tvshows episode episodes".split())
_FILM = re.compile(r"/(?:movies?|series|vod)/|\.(?:mp4|mkv|avi|mov|wmv|m4v|webm|divx|vob)\Z", re.I)


class Entry(NamedTuple):
    """What a playlist has for one stream."""

    lines: Sequence[str]  # the #EXTINF line, and the text behind it up to the address: a name can have a line break
    group: str  # of an #EXTGRP line
    address: str  # nothing, if the list was cleaned of them

    @property
    def path(self) -> str:
        """In a cleaned list it is that of the text that stands for the address."""
        return _path(self.address or (self.lines[-1] if len(self.lines) > 1 else ""))

    def told(self) -> tuple[dict[str, str], str, str]:
        """The attributes, the name and the address, which can be glued to the name."""
        attributes, name = _extinf(" ".join(self.lines) if self.address else self.lines[0])
        if not (self.address or name or attributes.get("tvg-name")):
            attributes, name = _extinf(" ".join(self.lines))
        if glued := _ADDRESS.search(name):
            return attributes, name[:glued.start()].strip(), name[glued.start():]
        return attributes, name, self.address


def entries(content: bytes) -> Iterator[Entry]:
    """Every stream of a playlist, movies and shows too. An address without a name has no lines."""
    lines: list[str] = []
    group = ""
    if content.count(b"#EXTINF") > content.count(b"\n"):  # all in one line
        content = content.replace(b"#EXTINF", b"\n#EXTINF")
    for line in _parts(content):
        opening = line[:7].upper()
        if opening == "#EXTINF":
            if lines:  # the one before has no address
                yield Entry(lines, group, "")
                group = ""
            lines = [line]
        elif opening == "#EXTGRP":
            group = line.partition(":")[2].strip()
        elif line[0] == "#":
            continue
        elif not _ADDRESS.match(line):
            if 0 < len(lines) < MOST_LINES:
                lines.append(line)
        else:
            yield Entry(lines, group, line)
            lines, group = [], ""
    if lines:
        yield Entry(lines, group, "")


def is_m3u(content: bytes) -> bool:
    return bool(re.search(rb"#EXTINF\b|#EXTM3U\b", content[:1 << 20], re.I))


def _m3u(content: bytes, left_out: Counter[str]) -> Iterator[Channel]:
    for entry in entries(content):
        if not entry.lines:
            left_out["an address without a name"] += 1
        elif channel := _channel(entry):
            yield channel
        else:
            left_out["a movie or show"] += 1


def _parts(content: bytes) -> Iterator[str]:
    """Each line, and every directive and address on a line of its own."""
    for line in _lines(content):
        if "<" in line:  # saved from a browser
            line = _TAGS.sub(" ", line).strip()
        if line[:5].upper() == '"#EXT':  # saved by a table program
            line = line.strip('"').replace('""', '"')
        if line.upper().find("#EXT", 1) < 0:
            if line:
                yield line
            continue
        yield from filter(None, map(str.strip, _DIRECTIVE.split(line)))


def _channel(entry: Entry) -> Channel | None:
    """The channel of ``#EXTINF:-1 tvg-id="a" group-title="b",Name``, or None for a movie."""
    if _FILM.search(entry.path):  # A list can have a million of them, so nothing else of them is read.
        return None
    attributes, name, address = entry.told()

    def first(*keys: str) -> str:
        return next((value for key in keys if (value := attributes.get(key))), "")
    if _FILM.search(_path(address)) or {first("tvg-type").casefold(), first("type").casefold()} & _KINDS:
        return None
    return Channel(
        _stream_number(address), name or first("tvg-name"), first("group-title", "group") or entry.group,
        first("tvg-id", "epg-id", "channel-id"), first("tvg-chno", "channel-number", "ch-number"),
        country=first("tvg-country", "country"))


def _extinf(text: str) -> tuple[dict[str, str], str]:
    """The attributes of an entry, and its name."""
    if '\\"' in text or "&quot;" in text:
        text = text.replace('\\"', '"').replace("&quot;", '"')
    if "data:image" in text:  # its commas and "=" would be taken for the list's
        text = _PICTURE.sub("", text)
    attributes: dict[str, str] = {}
    rest = text[_attributes(text, _ENTRY.match(text).end(), attributes):]  # type: ignore[union-attr]  # it begins with one
    before, comma_sign, name = rest.partition(",")
    if before.strip(" \t;"):  # no comma, or a quote that nothing explains
        name = rest.rpartition('",')[2] if '",' in rest else rest.rpartition(",")[2] if comma_sign else rest
    if behind := _ATTRIBUTE_INSIDE.search(name):
        _attributes(name, behind.start(), attributes)
        name = name[:behind.start()]
    return attributes, name.strip(" \t;,")


def _attributes(text: str, position: int, attributes: dict[str, str]) -> int:
    """Add the attributes that begin here, and return where they end."""
    while True:
        if comma := _ATTRIBUTE_BEHIND_A_COMMA.match(text, position):
            position = comma.end()
        if not (found := _ATTRIBUTE.match(text, position)):
            return position
        place = next(place for place in range(2, _ATTRIBUTE.groups + 1) if found[place] is not None)
        value, position = found[place], found.end()
        if torn := _ATTRIBUTE_INSIDE.search(value):  # the quote behind it is missing, and it ran into the next
            value, position = value[:torn.start()].rstrip('"'), found.start(place) + torn.start()
        attributes.setdefault(found[1].casefold().replace("_", "-"), value.strip())


def _path(address: str) -> str:
    return address.partition("|")[0].partition("?")[0]  # "http://…/1.ts|User-Agent=…"


def _stream_number(address: str) -> str:
    """The provider's number of a channel: the end of ``/live/<name>/<password>/<number>.ts``.

    With fewer parts the last one could be a part of the login.
    """
    try:
        parts = urlsplit(address.partition("|")[0])
    except ValueError:
        return ""
    path = parts.path.split("/")
    last = re.sub(r"\.[A-Za-z0-9]{1,5}\Z", "", unquote(path[-1]))
    if len(path) > 3 and re.fullmatch(r"[0-9]{1,12}", last):
        return last
    return next((number for number in parse_qs(parts.query).get("stream", ()) if re.fullmatch(r"[0-9]{1,12}", number)), "")


# --- Answers of a server -------------------------------------------------------
_NAME = ("name", "stream_display_name", "title", "channel_name", "channel")
_FOLDER = ("category_name", "group_title", "group-title", "group", "category", "genre")
# Lists in an answer that hold its channels, and are no folders: {"js": {"data": [...]}}
_HOLDERS = frozenset("js data channels streams live items result results list tv playlist available itv all".split())
_DEEPEST = 6
# Numbers stay as they are written. So none is too long, and none turns into "1e+99".
_DECODER = json.JSONDecoder(strict=False, parse_int=str, parse_float=str, parse_constant=lambda _: "")
_BAD_ESCAPE = re.compile(r'\\(?!["\\/bfnrt]|u[0-9A-Fa-f]{4})')


class _Record(NamedTuple):
    """A channel or a folder in an answer, and the name of the list that it stands in."""

    values: Mapping[str, Any]
    within: str


def _json(content: bytes) -> list[_Record]:
    """All channels and folders of an answer, also of one that breaks off or has a warning in front."""
    text = content.decode()
    try:
        try:
            return list(_records(_DECODER.decode(text)))
        except json.JSONDecodeError:
            return list(_records(list(_whole_objects(_BAD_ESCAPE.sub(r"\\\\", text)))))
    except RecursionError as exc:
        raise PlaylistError("The server's answer is damaged.") from exc


def _whole_objects(text: str) -> Iterator[Any]:
    """The objects that can be read. Of one that can't be, those inside of it."""
    position, effort = text.find("{"), 20 * len(text)  # a hostile answer would take for ever
    while position >= 0:
        try:
            value, behind = _DECODER.raw_decode(text, position)
            yield value
        except json.JSONDecodeError as exc:
            effort -= exc.pos - position + len(text) // 50
            if effort < 0:
                raise PlaylistError("The server's answer is damaged.") from exc
            behind = position + 1
        position = text.find("{", behind)


def _said(record: Mapping[str, Any], *keys: str) -> str:
    return next((value for key in keys if isinstance(value := record.get(key), str) and value), "")


def _records(answer: Any, within: str = "", depth: int = 0) -> Iterator[_Record]:
    if depth > _DEEPEST:
        return
    if isinstance(answer, list):
        only_names = all(isinstance(value, str) for value in answer)
        for value in answer:
            if only_names:
                yield _Record({"name": value}, within)
            else:
                yield from _records(value, within, depth + 1)
    elif isinstance(answer, dict):
        name = _said(answer, *_FOLDER, *_NAME)
        inner = {key: value for key, value in answer.items() if (
            isinstance(value, dict) or isinstance(value, list) and any(isinstance(one, (dict, list)) for one in value))
            and (not name or _words(key) <= _HOLDERS)}
        if not inner:
            yield _Record(answer, within)
        for key, value in inner.items():
            folder = key if isinstance(value, list) and not _words(key) <= _HOLDERS else ""
            yield from _records(value, name or folder or within, depth + 1)


def _words(key: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", key.casefold()))


def folder_names(folders: Sequence[_Record]) -> dict[str, str]:
    """By the number that the channels give."""
    return {number: _said(values, "category_name", "title", "name") for values, _ in folders
            if (number := _said(values, "category_id", "id"))}


def _answer(records: Sequence[_Record], folders: Sequence[_Record], left_out: Counter[str]) -> Iterator[Channel]:
    names = folder_names(folders)
    for values, within in records:  # some servers answer both questions at once
        if not _said(values, *_NAME) and (number := _said(values, "category_id")):
            names.setdefault(number, _said(values, "category_name"))
    for values, within in records:
        name, number = _said(values, *_NAME), _said(values, "category_id", "tv_genre_id")
        if not name:
            if _said(values, "stream_id"):
                left_out["without a name"] += 1
        elif {_said(values, "stream_type").casefold(), *_words(within)} & _KINDS:
            left_out["a movie or show"] += 1
        else:
            yield Channel(
                _said(values, "stream_id", "id") or _stream_number(_said(values, "url", "stream_url")), name,
                _said(values, *_FOLDER) or names.get(number, "") or within,
                _said(values, "epg_channel_id", "xmltv_id", "epg_id", "tvg_id", "tvg-id"), _said(values, "num", "number"),
                number, _said(values, "country", "tvg_country"))


# --- Tables and lines ----------------------------------------------------------
# In the languages whose people write most lists. What isn't here is found by what stands in the column.
_COLUMNS: Mapping[str, tuple[str, ...]] = {
    "stream_id": ("stream_id", "stream", "id"),
    "name": ("channel_name", "name", "channel", "title", "stream_display_name", "kanal", "kanalname", "sender", "canal", "chaine",
             "chaîne", "nom", "nombre", "nome", "canale", "zender", "kanaal", "nazwa", "kanał", "kanal_adı", "канал", "название",
             "القناة", "قناة"),
    "category": ("category_name", "category", "group_title", "group", "folder", "bouquet", "genre", "kategorie", "gruppe",
                 "categoria", "categoría", "catégorie", "categorie", "groupe", "grupo", "gruppo", "groep", "kategori", "grup",
                 "kategoria", "grupa", "категория", "группа", "الفئة"),
    "guide_id": ("tvg_id", "epg_channel_id", "epg_id", "xmltv_id"),
    "number": ("channel_number", "number", "num", "nr", "no", "tvg_chno"),
    "category_id": ("category_id",),
    "country": ("country", "tvg_country"),
    "address": ("url", "stream_url", "address", "link", "adresse"),
}
_SIGNS = (",", ";", "\t", "|")
ROWS_LOOKED_AT = 300


def _table(content: bytes, left_out: Counter[str]) -> Iterator[Channel]:
    lines = _lines(content)
    first = next(lines, "")
    sign = first[4:5] if first[:4].casefold() == "sep=" and first[4:5] in _SIGNS else ""  # Excel's own first line
    look = list(islice(lines, ROWS_LOOKED_AT)) if sign else [first, *islice(lines, ROWS_LOOKED_AT - 1)]
    sign = sign or max(_SIGNS, key=lambda sign: _evenness(look, sign))
    rows = [_row(line, sign) for line in look]
    titles = [re.sub(r"[\s-]+", "_", title.casefold()) for title in rows[0]] if rows else []
    columns = {part: place for part, known in _COLUMNS.items() if (place := next(
        (titles.index(title) for title in known if title in titles), None)) is not None}
    if "name" in columns:
        rows = rows[1:]
    elif not (columns := _columns_by_content(rows)):
        raise PlaylistError("The list is no playlist, no answer of a server, and no table with channel names.")
    folder = ""
    for row in (*rows, *(_row(line, sign) for line in lines)):
        if row[1:2] == ["#genre#"]:  # a line for the folder, in the lists of Chinese players
            folder = row[0]
            continue
        told = {part: row[place] for part, place in columns.items() if place < len(row)}
        address = told.pop("address", "")
        if _FILM.search(_path(address)):
            left_out["a movie or show"] += 1
            continue
        yield Channel(**{"stream_id": _stream_number(address), "category": folder, "name": ""} | {
            part: value for part, value in told.items() if value})


def _evenness(lines: Sequence[str], sign: str) -> tuple[int, int]:
    """In how many lines the sign stands equally often."""
    counts = Counter(count for line in lines if (count := line.count(sign)))
    often, lines_with_it = counts.most_common(1)[0] if counts else (0, 0)
    return lines_with_it, often


def _row(line: str, sign: str) -> list[str]:
    try:
        return [value.strip() for value in next(csv.reader([line], delimiter=sign), [])]
    except csv.Error:
        return []


def _columns_by_content(rows: Sequence[Sequence[str]]) -> dict[str, int]:
    """Which column is what, by what stands in most of its lines. Nothing where the lines are no list of channels."""
    def most(place: int, known: re.Pattern[str]) -> bool:
        values = [row[place] for row in rows if len(row) > place and row[place]]
        return sum(bool(known.fullmatch(value)) for value in values) * 5 > len(values) * 4

    def different(place: int) -> int:
        return len({row[place] for row in rows if len(row) > place})
    places = list(range(max(map(len, rows), default=0)))
    addresses = [place for place in places if most(place, re.compile(rf"(?:{_ADDRESS.pattern}).*", re.I))]
    words = [place for place in places if place not in addresses and not most(place, re.compile(r"[\d.#-]*|[\w.&+@-]+\.[a-z]{2,3}"))]
    if not words or not addresses and (len(rows) < 3 or not most(words[0], re.compile(r"[^<>{}=;]{1,80}"))):
        return {}
    name = max(words, key=different)
    others = [place for place in words if place != name and different(place) * 2 <= different(name) + 1]
    return {"name": name} | ({"address": addresses[0]} if addresses else {}) | (
        {"category": min(others, key=different)} if others else {})


def _pairs(content: bytes, left_out: Counter[str]) -> Iterator[Channel]:
    """``File1=…``, ``Title1=…``, or a receiver's ``#SERVICE …:http%3a//…:Name`` with ``#DESCRIPTION Name``."""
    address = name = folder = ""
    for line in (*_lines(content), "#SERVICE"):
        key, _, value = line.partition("=") if line[0] != "#" else line.partition(" ")
        key = key.rstrip("0123456789").casefold()
        if key in ("file", "#service"):
            if name and _FILM.search(_path(address)):
                left_out["a movie or show"] += 1
            elif name:
                yield Channel(_stream_number(address), name, folder)
            parts = value.split(":") if key == "#service" else []
            address, name = (unquote(parts[10]), parts[-1]) if len(parts) > 11 else (value, "")
            if parts[1:2] == ["64"]:  # a heading
                folder, name = parts[-1].strip(" -=*#"), ""
                address = ""
        elif key == "title" or key == "#description" and address:
            name = value.removeprefix(": ") or name


def _media_player(content: bytes, left_out: Counter[str]) -> Iterator[Channel]:
    """The tracks of an XSPF playlist."""
    start = content[:4096]
    for sign, kind in ((rb"<tv\b", "guide"), (rb"<(?:!doctype\s+)?html\b", "web page")):
        if re.search(sign, start, re.I):
            raise PlaylistError(f"This is a {kind} and no list of channels.")
    content = re.sub(rb"\s*<\?xml[^>]*>", b"", content, count=1)  # the encoding that it names is no longer true
    try:
        for _, track in ElementTree.iterparse(io.BytesIO(content)):
            if track.tag.rpartition("}")[2] != "track":
                continue
            told = {part.tag.rpartition("}")[2]: part.text or "" for part in track}
            address = told.get("location", "").strip()
            if _FILM.search(_path(address)):
                left_out["a movie or show"] += 1
            else:
                yield Channel(_stream_number(address), told.get("title", ""))
            track.clear()
    except ElementTree.ParseError:
        return  # what stands in front of the damage counts
