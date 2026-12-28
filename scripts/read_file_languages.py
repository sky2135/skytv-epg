#!/usr/bin/env python3
"""Read which languages the sound tracks of movies have, from the head of their files (read-only).

A server says of a copy only "Multi Audio". The file itself names the language of each track:

    python scripts/read_file_languages.py --server server_2 --movies movies.json --output found.json
    python scripts/read_file_languages.py --server server_2 --movies movies.json --found found.json --read-on 2026-12-28

``movies.json`` is a list of ["stream number", "container", "title"]. ``found.json`` gets, for each number, the size of the
file and its sound tracks as [code the track states, code its name states, whether it is a commentary]. The second command
needs no server: it puts the languages into data/vod_file_languages.json, where the guide takes them from
(scripts/vod_file_languages.py).

Somebody may be watching with the same account, and it may allow one connection only. So one file is open at a time, none
while the account has no free connection, and every READING seconds comes a PAUSE in which somebody else gets in: a server
counts a file for about five minutes after it was closed. When files are refused, the same pause follows.

Prints counts only, because the log is public. No address, credential or text of the provider is printed or written.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
import time
from collections import Counter
from pathlib import Path

import requests

import build_vod_catalogs as vod
import vod_file_languages
from vod_provider_evidence import DeadlineSession, _error_category
from vod_series_language import _CODES, _ISO3

HEAD, LARGEST_INDEX = 256 * 1024, 48 * 1024 * 1024
READING, PAUSE = 15 * 60, 8 * 60
REFUSALS = 3  # So many in a row mean that the account is in use, and so many of one file that it isn't to be had.
_COMMENTARY = re.compile(r"comment|descri|narrat|\bAD\b", re.I)
_SAME = {"cmn": "zh", "yue": "zh", "zhx": "zh", "ch": "zh", "nob": "no", "nno": "no"}  # Mandarin, Cantonese and slips for them.


class Refused(Exception):
    """The server doesn't hand out files now."""


class NoTracks(ValueError):
    """Not a file whose tracks can be read. The text is one of ours, never the provider's."""


class RemoteFile:
    """Reads parts of one file."""

    def __init__(self, session, url):
        self.session, self.url, self.size, self.head, self.read_bytes = session, url, None, b"", 0

    def part(self, start: int, length: int) -> bytes:
        if start + length <= len(self.head) or self.head and self.size == len(self.head):
            return self.head[start:start + length]
        headers = {**vod.PROVIDER_HEADERS, "Range": f"bytes={start}-{start + length - 1}", "Accept-Encoding": "identity"}
        data = bytearray()
        try:
            with self.session.get(self.url, headers=headers, timeout=(10, 30), stream=True) as answer:
                if answer.status_code in (404, 410, 416):
                    raise NoTracks("missing")
                if answer.status_code not in (200, 206):
                    raise Refused()
                if answer.status_code == 200 and start:
                    raise NoTracks("no parts")
                stated = answer.headers.get("Content-Range", "").rpartition("/")[2]
                self.size = int(stated) if stated.isdigit() else self.size
                for chunk in answer.iter_content(64 * 1024):
                    data += chunk
                    if len(data) >= length:
                        break
        except requests.RequestException:  # Never its text: it can hold the address.
            raise Refused() from None
        if not data:
            raise Refused()
        self.read_bytes += len(data)
        data = bytes(data[:length])
        if not start:
            self.head = data
        return data


def _boxes(data: bytes, start: int, end: int):
    """The boxes of an MP4 as (kind, start of the content, end, whole size)."""
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        head = 8
        if size == 1 and start + 16 <= end:
            size, head = struct.unpack_from(">Q", data, start + 8)[0], 16
        elif size == 0:
            size = end - start
        if size < head:
            return
        yield kind.decode("latin-1"), start + head, min(start + size, end), size
        start += size


def _child(data: bytes, span, *path):
    for name in path:
        span = span and next(((a, b) for kind, a, b, _size in _boxes(data, *span) if kind == name), None)
    return span


def _text(value: bytes) -> str:
    return " ".join(value.decode("utf-8", "replace").replace("\0", " ").split())


def mp4_tracks(remote) -> list[list]:
    at, index = 0, None
    for _ in range(12):
        data = remote.part(at, HEAD)
        base = at
        for kind, _a, _b, size in _boxes(data, 0, len(data)):
            if kind == "moov":
                if size > LARGEST_INDEX:
                    raise NoTracks("index too large")
                index = remote.part(at, size) if at - base + size > len(data) else data[at - base:at - base + size]
                break
            at += size
        if index or at == base or remote.size and at >= remote.size:
            break
    if not index:
        raise NoTracks("no index")
    tracks = []
    for kind, a, b, _size in _boxes(index, *_child(index, (0, len(index)), "moov")):
        handler = _child(index, (a, b), "mdia", "hdlr") if kind == "trak" else None
        if not handler or index[handler[0] + 8:handler[0] + 12] != b"soun":
            continue
        header = _child(index, (a, b), "mdia", "mdhd")
        packed, = struct.unpack_from(">H", index, header[0] + (32 if index[header[0]] == 1 else 20))
        code = "".join(chr((packed >> shift & 31) + 96) for shift in (10, 5, 0)) if packed >= 0x400 else ""
        longer = _child(index, (a, b), "mdia", "elng")
        name = _child(index, (a, b), "udta", "name")
        tracks.append(_track(_text(index[longer[0] + 4:longer[1]]) if longer else code,
                             _text(index[handler[0] + 24:handler[1]]) + " " + (_text(index[slice(*name)]) if name else "")))
    return tracks


def _number(data: bytes, at: int, keep: bool):
    first = data[at]
    length = next(i for i in range(1, 9) if first & (0x80 >> (i - 1)))
    value = first if keep else first & (0xFF >> length)
    for byte in data[at + 1:at + length]:
        value = value << 8 | byte
    return (None if not keep and value == (1 << 7 * length) - 1 else value), at + length


def _elements(data: bytes, start: int, end: int):
    """The elements of a Matroska file as (kind, start of the content, end in this part, end in the file)."""
    while start < end:
        try:
            kind, at = _number(data, start, True)
            size, at = _number(data, at, False)
        except (IndexError, StopIteration):
            return
        yield kind, at, end if size is None else min(at + size, end), None if size is None else at + size
        if size is None:
            return
        start = at + size


SEGMENT, INDEX, TRACKS, TRACK = 0x18538067, 0x114D9B74, 0x1654AE6B, 0xAE


def mkv_tracks(remote) -> list[list]:
    data = remote.part(0, HEAD)
    for length in (4 * 1024 * 1024, None):
        segment = next(((a, b) for kind, a, b, _end in _elements(data, 0, len(data)) if kind == SEGMENT), None)
        if not segment:
            raise NoTracks("no index")
        parts = {kind: (a, b, end) for kind, a, b, end in reversed(list(_elements(data, *segment)))}
        a, b, end = parts.get(TRACKS, (0, 0, None))
        if end and end <= len(data):
            return _mkv_tracks(data, a, b)
        if TRACKS not in parts and INDEX in parts:  # A tool that changed the file put the tracks behind the film.
            place = _place_of_tracks(data, *parts[INDEX][:2])
            if place is not None and segment[0] + place >= len(data):
                data = remote.part(segment[0] + place, HEAD)
                kind, a, b, end = next(_elements(data, 0, len(data)), (None, 0, 0, None))
                if kind == TRACKS and end and end <= len(data):
                    return _mkv_tracks(data, a, b)
                raise NoTracks("no index")
        if length:
            data = remote.part(0, length)
    raise NoTracks("no index")


def _place_of_tracks(data: bytes, start: int, end: int) -> int | None:
    for _kind, a, b, _end in _elements(data, start, end):
        entry = {kind: int.from_bytes(data[c:d], "big") for kind, c, d, _end in _elements(data, a, b)}
        if entry.get(0x53AB) == TRACKS:
            return entry.get(0x53AC)
    return None


def _mkv_tracks(data: bytes, start: int, end: int) -> list[list]:
    tracks = []
    for kind, a, b, _end in _elements(data, start, end):
        if kind != TRACK:
            continue
        fields = {part: data[c:d] for part, c, d, _end in _elements(data, a, b)}
        if int.from_bytes(fields.get(0x83, b""), "big") != 2:
            continue
        # A language that isn't stated is English, by the format's own rule. "und" says that the tool didn't know it.
        code = _text(fields.get(0x22B59D) or fields.get(0x22B59C) or b"eng")
        described = any(int.from_bytes(fields.get(flag, b""), "big") for flag in (0x55AC, 0x55AF))
        tracks.append(_track(code, _text(fields.get(0x536E, b"")), described))
    return tracks


def _track(code: str, name: str, described: bool = False) -> list:
    """A track without the provider's words: the code it states, the one its name states, and whether it is a commentary."""
    code = code.casefold().split("-", 1)[0]
    code = _ISO3.get(code, code if re.fullmatch(r"[a-z]{2,3}", code) and code not in ("und", "mul", "mis", "zxx") else "")
    named = {vod.LANGUAGE_NAMES[word] for word in re.findall(r"[a-z]+", name.casefold()) if word in vod.LANGUAGE_NAMES}
    named |= {_ISO3[word.casefold()] for word in re.findall(r"\b[A-Z]{3}\b", name) if word.casefold() in _ISO3}
    return [code, named.pop() if len(named) == 1 else "several" if named else "", described or bool(_COMMENTARY.search(name))]


def languages_of(tracks) -> list[str]:
    """The languages a film can be heard in, or none when its tracks don't tell all of them.

    A commentary isn't one. The name of a track was written for this film, so it goes before the code. Many programs write
    English on every track, so several tracks that all say English say nothing.
    """
    film = [track for track in tracks if not track[2]] or tracks
    codes = [name if name and name != "several" else code for code, name, _ in film]
    if "" in codes or len(codes) > 1 and set(codes) == {"en"}:
        return []
    return sorted({_SAME.get(code, code) for code in codes} & _CODES)


def rows(server: str, movies, found, read_on: str) -> list[dict]:
    """What was found, as rows for the guide's list."""
    return [{"serverId": server, "kind": "movie", "recordId": number, "title": title, "languages": languages, "readOn": read_on}
            for number, _kind, title in movies
            if number in found and (languages := languages_of(found[number]["tracks"]))]


def with_rows(document: dict, new: list[dict]) -> str:
    """The guide's list as text, one line for each file. A file that was read again gets its new row."""
    def key(row):
        return row["serverId"], row["kind"], int(row["recordId"])
    files = {key(row): row for row in [*document["files"], *new]}
    document = {**document, "files": [files[place] for place in sorted(files)]}
    vod_file_languages._validate(document)
    lines = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in document["files"])
    return (f'{{\n  "version": {document["version"]},\n  "about": {json.dumps(document["about"], ensure_ascii=False)},\n'
            f'  "files": [\n{lines}\n  ]\n}}\n')


def read_tracks(remote) -> list[list]:
    """By what the file is, not by what its name says."""
    start = remote.part(0, HEAD)[:16]
    if start[:4] == b"\x1a\x45\xdf\xa3":
        return mkv_tracks(remote)
    if start[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide"):
        return mp4_tracks(remote)
    raise NoTracks("another kind of file")


class Account:
    def __init__(self, config):
        self.config = config

    def is_free(self) -> bool:
        return self.in_use() is False

    def in_use(self) -> bool | None:
        """Whether every connection of the account is taken; nothing when the server doesn't say."""
        vod.ACTION_FILE_NAMES.setdefault("", "account")
        session = DeadlineSession(time.monotonic() + 60, {"requests": 0}, 10)
        try:
            answer = vod._request_panel_json_once(session, self.config, "", maximum_bytes=1024 * 1024)
            info = answer.get("user_info") or {}
            used, most = int(info.get("active_cons") or 0), int(info.get("max_connections") or 1)
            if used:
                print(json.dumps({"connections in use": used, "of": most}), flush=True)
            return used >= most
        except Exception as error:
            print("the account could not be asked:", _error_category(error, self.config.server_id), flush=True)
            return None
        finally:
            session.close()

    def wait(self, until: float) -> bool:
        """True as soon as nobody uses the account, False when the time is over."""
        while time.monotonic() < until:
            if self.is_free():
                return True
            time.sleep(60)
        return False


def read_all(movies, tracks_of, account, save, until: float, wait: float = 1) -> dict[str, dict]:
    """The tracks of each movie, until the time is over. A refused file is tried again at the end."""
    found, trouble, refused, in_a_row = {}, Counter(), Counter(), 0
    queue = list(movies)
    if not account.wait(until):
        print("somebody uses the account, so nothing was opened", flush=True)
        return found
    next_pause = time.monotonic() + READING
    while queue and time.monotonic() < until:
        if in_a_row >= REFUSALS or time.monotonic() > next_pause:
            print(json.dumps({"read": len(found), "left": len(queue), "pause after refusals": in_a_row >= REFUSALS}), flush=True)
            time.sleep(PAUSE)
            if not account.wait(until):
                break
            in_a_row, next_pause = 0, time.monotonic() + READING
        number, kind = queue.pop(0)
        try:
            found[number] = tracks_of(number, kind)
            in_a_row = 0
        except Refused:
            in_a_row += 1
            refused[number] += 1
            if refused[number] < REFUSALS:
                queue.append((number, kind))
            else:
                trouble["refused"] += 1
        except NoTracks as error:
            trouble[str(error)] += 1
            in_a_row = 0
        except Exception as error:  # Never the text: it can hold an address.
            trouble[type(error).__name__] += 1
        if len(found) % 50 == 0:
            save(found)
        time.sleep(wait)
    save(found)
    print(json.dumps({"read": len(found), "not read": dict(trouble), "left": len(queue)}), flush=True)
    return found


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--server", required=True)
    parser.add_argument("--movies", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("found.json"))
    parser.add_argument("--found", type=Path, help="what an earlier run wrote: goes into the guide's list, nothing is opened")
    parser.add_argument("--read-on", help="the day of that run")
    parser.add_argument("--minutes", type=float, default=300)
    parser.add_argument("--allow-insecure-http", action="store_true")
    args = parser.parse_args(argv)
    listed = json.loads(args.movies.read_text(encoding="utf-8"))
    if args.found:
        found = json.loads(args.found.read_text(encoding="utf-8"))
        new, place = rows(args.server, listed, found, args.read_on), vod_file_languages.DATA
        place.write_text(with_rows(json.loads(place.read_text(encoding="utf-8")), new), encoding="utf-8")
        print(json.dumps({"files read": len(found), "with their languages": len(new)}))
        return 0
    config = vod.load_server_config(args.server, allow_insecure_http=args.allow_insecure_http)
    movies = [(number, kind) for number, kind, *_title in listed]
    if not all(re.fullmatch(r"[0-9]{1,10}", number) and re.fullmatch(r"[a-z0-9]{1,5}", kind) for number, kind in movies):
        raise SystemExit("Wrong list of movies.")
    read = [0]

    def save(found):
        args.output.write_text(json.dumps(found, separators=(",", ":")), encoding="utf-8")

    with requests.Session() as session:
        session.trust_env = False

        def tracks_of(number, kind):
            remote = RemoteFile(session, f"{config.base_url}/movie/{config.username}/{config.password}/{number}.{kind}")
            try:
                return {"tracks": read_tracks(remote), "size": remote.size}
            finally:
                read[0] += remote.read_bytes

        found = read_all(movies, tracks_of, Account(config), save, time.monotonic() + args.minutes * 60)
    tracks = [file["tracks"] for file in found.values()]
    print(json.dumps({"MB": round(read[0] / 1e6), "sound tracks in a file": Counter(map(len, tracks)).most_common(12),
                      "without a language": sum(not code and not name for file in tracks for code, name, _ in file)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
