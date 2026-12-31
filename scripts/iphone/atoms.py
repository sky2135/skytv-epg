"""How are the newest films laid out? Safari's own player never began one of them. Kinds, sizes and seconds only."""
import gzip
import http.client
import json
import re
import sys
import time
from datetime import date, timedelta
from urllib.parse import urljoin, urlsplit

import look
from linger import account

SAFARI = {"User-Agent": look.SAFARI, "Origin": look.PAGE, "Referer": look.PAGE + "/", "Accept": "*/*"}


def part(url, start, most):
    began = time.monotonic()
    for _ in range(6):
        at = urlsplit(url)
        look.HIDDEN.add(at.hostname)
        line = http.client.HTTPConnection(at.hostname, at.port, timeout=20)
        try:
            line.request("GET", (at.path or "/") + ("?" + at.query if at.query else ""), headers={**SAFARI, "Range": f"bytes={start}-"})
            answer = line.getresponse()
            if answer.status in look.MOVED and answer.getheader("location"):
                url = urljoin(url, answer.getheader("location"))
                continue
            if answer.status not in (200, 206):
                return answer.status, b"", 0, "", 0
            first, data = time.monotonic() - began, b""
            while len(data) < most:
                more = answer.read1(65536)
                if not more:
                    break
                data += more
            size = int((answer.getheader("content-range") or "/0").rpartition("/")[2] or 0)
            return answer.status, data, size, answer.getheader("content-type") or "", round(first, 1)
        except (OSError, http.client.HTTPException) as failure:
            return type(failure).__name__, b"", 0, "", round(time.monotonic() - began, 1)
        finally:
            line.close()
    return "round and round", b"", 0, "", 0


def atoms(data, base=0):
    """The boxes at the top of a file: name, size, and where the next one begins."""
    found, at = [], 0
    while at + 16 <= len(data):
        size, name = int.from_bytes(data[at:at + 4], "big"), data[at + 4:at + 8].decode("latin-1")
        if size == 1:
            size = int.from_bytes(data[at + 8:at + 16], "big")
        if size < 8 or not name.isprintable():
            break
        found.append((name, size, base + at))
        at += size
    return found


def kinds(data):
    return sorted({mark.decode() for mark in (b"avc1", b"avc3", b"hvc1", b"hev1", b"dvh1", b"dvhe", b"av01", b"mp4a", b"ac-3", b"ec-3", b"mvex", b"elst", b"tx3g") if mark in data})


def picture(data):
    """What the picture inside says about itself: profile, level, colours and depth."""
    said = {}
    at = data.find(b"avcC")
    if at < 0:
        mark = data.find(b"V_MPEG4/ISO/AVC")
        at = data.find(b"\x63\xa2", max(0, mark - 400)) if mark >= 0 else -1
        if at >= 0:
            size = data[at + 2]
            at = at + 2 + (1 if size & 0x80 else 2 if size & 0x40 else 4) - 4
    if at >= 0:
        box = data[at + 4:at + 604]
        said["avc"] = box[:5].hex()
        length = int.from_bytes(box[6:8], "big")
        said["sps"] = box[8:8 + min(length, 60)].hex()
        said["sps sets"] = box[5] & 31
    at = data.find(b"hvcC")
    if at >= 0:
        said["hevc"] = data[at + 4:at + 17].hex()
    names = sorted({found.decode() for found in re.findall(rb"[VAS]_[A-Z0-9]{2,6}(?:/[A-Z0-9_]+)*", data)})
    if names:
        said["tracks"] = names
    return said


def one(server, label, kind, number, ending):
    """The head of one file, and its index when that stands at the end."""
    url = server.path(server.address, kind, number, ending)
    status, data, size, type_, first = part(url, 0, 200_000)
    said = {"ending": ending, "answer": status, "after": first, "type": type_, "MB": round(size / 1e6)}
    if data[:4] == b"\x1aE\xdf\xa3":
        said["is"] = "mkv"
    elif data[:1] == b"G" and data[188:189] == b"G":
        said["is"] = "ts"
    elif data:
        top = atoms(data)
        said["top"] = [f"{name} {length}" for name, length, _at in top][:9]
        if top and "moov" not in [name for name, *_ in top]:
            name, length, at = top[-1]
            status, data, _size, _kind, first = part(url, at + length, 400_000)
            said["then"] = {"answer": status, "after": first, "top": [f"{name} {length}" for name, length, _at in atoms(data)][:6]}
        said["holds"] = kinds(data)
    said.update(picture(data))
    server.say(label, said)
    time.sleep(1)


def told(server, action, **fields):
    try:
        return json.loads(look.follow(server.api(server.address, action, **fields), server.home, limit=4_000_000)["answer"]["body"])
    except (TypeError, KeyError, ValueError):
        return {}


def marks(info):
    video, audio = info.get("video") if isinstance(info, dict) else None, info.get("audio") if isinstance(info, dict) else None
    video, audio = video if isinstance(video, dict) else {}, audio if isinstance(audio, dict) else {}
    return [str(video.get("codec_name"))[:12], str(video.get("codec_tag_string"))[:20], str(video.get("profile"))[:12], str(audio.get("codec_name"))[:12], str(audio.get("codec_tag_string"))[:20]]


def shows(server, items, words):
    for word in words:
        for row in [row for row in items if ":series:" in str(row.get("contentId")) and word.lower() in str(row.get("title")).lower() and row.get("adult") is False][:2]:
            seasons = told(server, "get_series_info", series_id=row["id"]).get("episodes")
            rows = [episode for season in (seasons.values() if isinstance(seasons, dict) else seasons or []) for episode in (season if isinstance(season, list) else [])]
            if not rows:
                server.say(f"show {word}", "no episodes")
                continue
            episode = rows[0]
            server.say(f"show {word} says", marks(episode.get("info")))
            one(server, f"show {word}", "series", episode.get("id"), str(episode.get("container_extension") or "mp4"))


def check(server_id, address):
    server = look.Server(server_id, address)
    base = look.CATALOGUE
    body = look.ask(base + next(row for row in json.loads(look.ask(base + "index.json", limit=4_000_000, page=False)["body"])["servers"] if row["serverId"] == server_id)["home"]["file"], limit=40_000_000, page=False)["body"]
    items = json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)["items"]
    since = (date.today() - timedelta(days=365)).isoformat()
    rows = [row for row in (items.values() if isinstance(items, dict) else items) if ":movie:" in str(row.get("contentId")) and row.get("adult") is False and since <= str(row.get("releaseDate") or "")[:10] <= date.today().isoformat()]
    rows.sort(key=lambda row: row["releaseDate"], reverse=True)
    films = [row for row in rows if row.get("containerExtension") == "mp4"][:int(sys.argv[2]) if len(sys.argv) > 2 else 12]
    for _ in range(12):
        now = account(server)
        if now and now[0] < now[1]:
            break
        time.sleep(15)
    server.say("new films, of them mp4, in use", [len(rows), sum(row.get("containerExtension") == "mp4" for row in rows), now and now[0]])
    if words := sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else []:
        return shows(server, list(items.values()) if isinstance(items, dict) else items, words)
    for number, row in enumerate(films, 1):
        server.say(f"film {number} says", marks(told(server, "get_vod_info", vod_id=row["id"]).get("info")))
        one(server, f"film {number}", "movie", row["id"], "mp4")


if __name__ == "__main__":
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    try:
        check(sys.argv[1], listed[sys.argv[1]])
    except look.Failed as failure:
        look.HIDDEN.say(sys.argv[1], "failed", str(failure))
    except Exception as failure:  # Its text could show an address.
        look.HIDDEN.say(sys.argv[1], "failed", f"{type(failure).__name__} in line {failure.__traceback__.tb_next.tb_lineno if failure.__traceback__.tb_next else 0}")
