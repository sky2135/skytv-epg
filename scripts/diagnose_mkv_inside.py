#!/usr/bin/env python3
"""What do the .mkv movies and episodes of a server hold? Reads the first 256 KB of a few by chance, one at a time.

    python scripts/diagnose_mkv_inside.py server_2 30

The log is public: it holds codec names and counts, never an address, a login, a title or a number of a stream.
"""
from __future__ import annotations

import gzip
import json
import random
import re
import sys
import time
from collections import Counter

import diagnose_browser_playback as look

NAME, EACH = sys.argv[1], int(sys.argv[2])
CODEC = re.compile(rb"\x86([\x83-\xa8])(?=[AVS]_)")


def read(name):
    body = look.ask(look.CATALOGUE + name, limit=40_000_000, page=False)["body"]
    return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)


def codecs(data: bytes) -> list:
    """The names in the table of tracks: each one stands behind its length."""
    return [data[mark.end():mark.end() + mark[1][0] - 0x80].decode("latin-1") for mark in CODEC.finditer(data)]


def by_chance(kind: str) -> list:
    """Numbers of .mkv files from 30 parts of the public list."""
    chance, numbers = random.Random(NAME + kind + "inside"), []
    entry = next(row for row in read("index.json")["servers"] if row["serverId"] == NAME)
    shards = read(entry[kind]["file"])["shards"]
    for reference in chance.sample(shards, min(30, len(shards))):
        rows = []
        for row in read(reference["file"])["items"]:
            if row.get("adult") is not False:
                continue
            if kind == "movies" and row.get("containerExtension") == "mkv":
                rows.append(row["providerStreamId"])
            elif kind == "series":
                rows += [episode["id"] for episode in row.get("episodes") or () if episode.get("containerExtension") == "mkv"][:1]
        numbers += chance.sample(rows, min(2, len(rows)))
    chance.shuffle(numbers)
    return numbers[:EACH]


def main() -> int:
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    server = look.Server(NAME, listed[NAME])
    for _ in range(6):  # Somebody else may be watching with this account.
        account = server.sign_in("http", server.address)
        user = (account or {}).get("user_info") or {}
        if account and int(user.get("active_cons") or 0) < int(user.get("max_connections") or 1):
            break
        time.sleep(40)
    else:
        server.say("films", "somebody uses the account, or it didn't let us in, so nothing was opened")
        return 0
    for kind, folder in (("movies", "movie"), ("series", "series")):
        pictures, sounds, both, texts, failed = Counter(), Counter(), Counter(), 0, Counter()
        for number in by_chance(kind):
            try:
                found = look.follow(server.path(server.address, folder, number, "mkv"), server.home, part="0-262143", limit=262144, page=False)
            except look.Failed as failure:
                failed[str(failure)] += 1
                continue
            finally:
                time.sleep(1.5)
            answer = found["answer"]
            if not answer or answer["status"] not in (200, 206):
                failed[str(answer["status"]) if answer else "no answer"] += 1
                time.sleep(4)
                continue
            data = answer["body"]
            if data[:4] != b"\x1a\x45\xdf\xa3":
                failed["really .mp4" if data[4:8] == b"ftyp" else "something else"] += 1
                continue
            names = [name for name in codecs(data) if re.fullmatch(r"[AVS]_[A-Za-z0-9/_.]+", name)]
            picture = next((name for name in names if name[0] == "V"), "no picture named")
            heard = sorted({name for name in names if name[0] == "A"}) or ["no sound named"]
            pictures[picture] += 1
            for name in heard:
                sounds[name] += 1
            both[picture + " + " + " and ".join(heard)] += 1
            texts += any(name[0] == "S" for name in names)
        server.say(f"{kind}: together", dict(both.most_common(14)))
        server.say(f"{kind}: pictures", dict(pictures.most_common()))
        server.say(f"{kind}: sounds", dict(sounds.most_common()))
        server.say(f"{kind}: with subtitles inside", texts)
        server.say(f"{kind}: not read", dict(failed))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as failure:  # The log is public: no message, it could hold an address.
        print(f"Stopped: {type(failure).__name__} {failure if isinstance(failure, look.Failed) else ''}", file=sys.stderr)
        raise SystemExit(1) from None
