#!/usr/bin/env python3
"""List the audio tracks of a few files of one provider (read-only).

Only the head of each file is read, one file after the other, and none is opened while the
account has no free connection. Prints what each track states: codec, channels, language,
name and flags. No address, ID, credential or provider text is printed.
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
import time

import requests

import build_vod_catalogs as vod
from vod_provider_evidence import DeadlineSession, _error_category

SERVER = "server_2"
# Published IDs: two uploads of one show, and two more shows with a multi-audio upload.
SHOWS = {"A multi": "54158", "B plain": "54159"}
HEAD, LARGEST_INDEX = 256 * 1024, 48 * 1024 * 1024


class NoRange(Exception):
    pass


class File:
    """Reads parts of one remote file."""

    def __init__(self, session, url):
        self.session, self.url, self.size, self.read_bytes = session, url, None, 0

    def part(self, start, length):
        end = start + length - 1
        with self.session.get(self.url, headers={**vod.PROVIDER_HEADERS, "Range": f"bytes={start}-{end}",
                                                 "Accept-Encoding": "identity"},
                              timeout=(10, 30), stream=True, allow_redirects=True) as answer:
            if answer.status_code not in (200, 206):
                raise requests.HTTPError(f"HTTP {answer.status_code}")
            if answer.status_code == 200 and start:
                raise NoRange()
            stated = answer.headers.get("Content-Range", "").rpartition("/")[2]
            self.size = int(stated) if stated.isdigit() else self.size
            data = bytearray()
            for chunk in answer.iter_content(64 * 1024):
                data += chunk
                if len(data) >= length:
                    break
        self.read_bytes += len(data)
        return bytes(data[:length])


def boxes(data, start=0, end=None):
    end = len(data) if end is None else end
    while start + 8 <= end:
        size, kind = struct.unpack_from(">I4s", data, start)
        head = 8
        if size == 1:
            size, head = struct.unpack_from(">Q", data, start + 8)[0], 16
        elif size == 0:
            size = end - start
        if size < head:
            return
        yield kind.decode("latin-1"), start + head, min(start + size, end), size
        start += size


def child(data, span, *path):
    for name in path:
        span = next(((a, b) for kind, a, b, _ in boxes(data, *span) if kind == name), None)
        if span is None:
            return None
    return span


def text(value):
    return " ".join(value.decode("utf-8", "replace").replace("\0", " ").split())[:80]


def mp4_tracks(remote):
    at, moov = 0, None
    for _ in range(12):
        data = remote.part(at, HEAD if at == 0 else 32)
        for kind, a, b, size in boxes(data):
            if kind == "moov":
                if size > LARGEST_INDEX:
                    raise ValueError("index too large")
                moov = remote.part(at, size)
            at += size
            if moov or at >= len(data) and len(data) == HEAD:
                break
            if len(data) == 32:
                break
        if moov or remote.size and at >= remote.size:
            break
        if at < HEAD:  # Inside the first part everything was looked at.
            continue
    if not moov:
        raise ValueError("no index found")
    tracks = []
    span = child(moov, (0, len(moov)), "moov")
    for kind, a, b, _ in boxes(moov, *span):
        if kind != "trak":
            continue
        track = {}
        tkhd = child(moov, (a, b), "tkhd")
        version = moov[tkhd[0]]
        track["flags"] = int.from_bytes(moov[tkhd[0] + 1:tkhd[0] + 4], "big")
        base = tkhd[0] + 4 + (16 if version else 8)
        track["id"] = struct.unpack_from(">I", moov, base)[0]
        after = base + 8 + (8 if version else 4) + 8
        track["layer"], track["group"], track["volume"] = struct.unpack_from(">hhh", moov, after)
        hdlr = child(moov, (a, b), "mdia", "hdlr")
        track["type"] = moov[hdlr[0] + 8:hdlr[0] + 12].decode("latin-1")
        track["name"] = text(moov[hdlr[0] + 24:hdlr[1]])
        mdhd = child(moov, (a, b), "mdia", "mdhd")
        late = moov[mdhd[0]] == 1
        scale, = struct.unpack_from(">I", moov, mdhd[0] + (20 if late else 12))
        length, = struct.unpack_from(">Q" if late else ">I", moov, mdhd[0] + (24 if late else 16))
        packed, = struct.unpack_from(">H", moov, mdhd[0] + (32 if late else 20))
        track["language"] = "".join(chr((packed >> shift & 31) + 96) for shift in (10, 5, 0))
        track["seconds"] = round(length / scale, 1) if scale else None
        elng = child(moov, (a, b), "mdia", "elng")
        if elng:
            track["elng"] = text(moov[elng[0] + 4:elng[1]])
        stsd = child(moov, (a, b), "mdia", "minf", "stbl", "stsd")
        entry = stsd[0] + 8
        track["codec"] = moov[entry + 4:entry + 8].decode("latin-1")
        if track["type"] == "soun":
            track["channels"], = struct.unpack_from(">H", moov, entry + 24)
            track["rate"] = struct.unpack_from(">I", moov, entry + 32)[0] >> 16
        stsz = child(moov, (a, b), "mdia", "minf", "stbl", "stsz")
        if stsz and track["seconds"]:
            same, count = struct.unpack_from(">II", moov, stsz[0] + 4)
            total = same * count if same else sum(struct.unpack_from(f">{count}I", moov, stsz[0] + 12))
            track["kbps"] = round(total * 8 / track["seconds"] / 1000)
        udta = child(moov, (a, b), "udta")
        if udta:
            track["udta"] = {kind: text(moov[c:d]) for kind, c, d, _ in boxes(moov, *udta)}
        tracks.append(track)
    return tracks


MKV = {0x83: "type", 0xB9: "enabled", 0x88: "default", 0x55AA: "forced", 0x55AB: "hearing", 0x55AC: "visual",
       0x55AD: "textdesc", 0x55AE: "original", 0x55AF: "commentary", 0x536E: "name", 0x22B59C: "language",
       0x22B59D: "bcp47", 0x86: "codec"}
MKV_TEXT = {"name", "language", "bcp47", "codec"}


def number(data, at, keep):
    first = data[at]
    length = next(i for i in range(1, 9) if first & (0x80 >> (i - 1)))
    value = first if keep else first & (0xFF >> length)
    for byte in data[at + 1:at + length]:
        value = value << 8 | byte
    unknown = not keep and value == (1 << 7 * length) - 1
    return (None if unknown else value), at + length


def elements(data, start, end):
    while start < end:
        try:
            kind, at = number(data, start, True)
            size, at = number(data, at, False)
        except (IndexError, StopIteration):
            return
        stop = end if size is None else min(at + size, end)
        yield kind, at, stop, None if size is None else at + size
        if size is None:
            return
        start = at + size


def mkv_tracks(remote):
    data = remote.part(0, 4 * 1024 * 1024)
    segment = next(((a, b) for kind, a, b, _ in elements(data, 0, len(data)) if kind == 0x18538067), None)
    found = next(((a, b, c) for kind, a, b, c in elements(data, *segment) if kind == 0x1654AE6B), None)
    if not found or found[2] and found[2] > len(data):
        raise ValueError("no index found")
    tracks = []
    for kind, a, b, _ in elements(data, found[0], found[1]):
        if kind != 0xAE:
            continue
        track = {}
        for part, c, d, _ in elements(data, a, b):
            if part in MKV:
                name = MKV[part]
                track[name] = text(data[c:d]) if name in MKV_TEXT else int.from_bytes(data[c:d], "big")
            elif part == 0xE1:
                for inner, e, f, _ in elements(data, c, d):
                    if inner == 0x9F:
                        track["channels"] = int.from_bytes(data[e:f], "big")
        track["type"] = {1: "vide", 2: "soun", 17: "text"}.get(track.get("type"), track.get("type"))
        tracks.append(track)
    return tracks


def account(session, config):
    vod.ACTION_FILE_NAMES.setdefault("", "account")
    info = vod._request_panel_json_once(session, config, "", maximum_bytes=1024 * 1024).get("user_info") or {}
    used, most = (vod._first_value([info], (key,)) for key in ("active_cons", "max_connections"))
    return int(used or 0), int(most or 1)


def probed(info):
    """What the provider's own look at the file kept: one video and one audio track."""
    kept = {}
    for kind in ("video", "audio"):
        value = info.get(kind)
        if isinstance(value, dict) and value:
            tags = value.get("tags") if isinstance(value.get("tags"), dict) else {}
            kept[kind] = {key: value.get(key) for key in ("index", "codec_name", "profile", "channels", "width", "height", "bit_rate")
                          if value.get(key) is not None}
            kept[kind]["tags"] = {key: str(tags[key])[:60] for key in ("language", "handler_name", "title") if tags.get(key)}
            state = value.get("disposition")
            if isinstance(state, dict):
                kept[kind]["on"] = sorted(key for key, on in state.items() if on)
    return kept


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-insecure-http", action="store_true")
    parser.add_argument("--per-kind", type=int, default=0, help="not used")
    args = parser.parse_args(argv)
    config = vod.load_server_config(SERVER, allow_insecure_http=args.allow_insecure_http)
    stats = {"requests": 0}
    session = DeadlineSession(time.monotonic() + 300, stats, 200)
    files = requests.Session()
    files.trust_env = False
    try:
        used, most = account(session, config)
        free = used < most
        print(json.dumps({"account": "free" if free else "in use", "in use": used > 0}))
        for label, show in SHOWS.items():
            detail = vod._request_panel_json_once(session, config, "get_series_info", item_id=show, maximum_bytes=8 * 1024 * 1024)
            seasons = detail.get("episodes") or {}
            rows = [row for part in (seasons.values() if isinstance(seasons, dict) else seasons) for row in (part if isinstance(part, list) else [part])]
            print(json.dumps({"show": label, "episodes": len(rows)}))
            for row in rows[:4]:
                info = row.get("info") if isinstance(row.get("info"), dict) else {}
                kind = str(row.get("container_extension") or "")
                line = {"show": label, "season": row.get("season"), "episode": row.get("episode_num"), "kind": kind,
                        "added": row.get("added"), "duration": info.get("duration"), "bitrate": info.get("bitrate"), "kept": probed(info)}
                print(json.dumps(line, ensure_ascii=False))
                if not free:
                    continue
                remote = File(files, f"{config.base_url}/series/{config.username}/{config.password}/{row.get('id')}.{kind}")
                try:
                    tracks = (mkv_tracks if kind == "mkv" else mp4_tracks)(remote)
                    for track in tracks:
                        print("   ", json.dumps(track, ensure_ascii=False))
                except Exception as error:  # Never the text: it can hold an address.
                    print("    not read:", type(error).__name__)
                print("    read", round(remote.read_bytes / 1e6, 1), "MB of", round((remote.size or 0) / 1e6), "MB")
                time.sleep(2)
    except Exception as error:
        print("failed:", _error_category(error, SERVER), type(error).__name__)
        return 1
    finally:
        session.close()
        files.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
