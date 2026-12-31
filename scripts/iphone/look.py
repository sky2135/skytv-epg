#!/usr/bin/env python3
"""Could a web page in Safari sign in to each server and play from it? Read-only, few requests.

Asks the way Safari on an iPhone does, for a page at a neutral address. The log is public: it holds
status numbers, header facts, codec names and counts, never an address, a login, a title or a number
of a stream. One stream is open at a time, and none while the account has no free connection.
"""
from __future__ import annotations

import gzip
import hashlib
import http.client
import ipaddress
import json
import os
import random
import re
import ssl
import struct
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, urljoin, urlsplit

ADDRESSES = "https://sky2135.github.io/skytv-config/server-config.json"
CATALOGUE = "https://sky2135.github.io/skytv-epg/skytvplayer/"
PAGE = "https://example.com"
SAFARI = ("Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
          "Version/26.0 Mobile/15E148 Safari/604.1")
MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/26.0 Safari/605.1.15"
PLAYERS = {"Safari": SAFARI, "Safari on a Mac": MAC, "Apple's player": "AppleCoreMedia/1.0.0.22H20 (iPhone; U; CPU OS 18_7 like Mac OS X; en_us)",
           "our Android app": "Dalvik/2.1.0 (Linux; U; Android 14; Android TV Build/UTT1)", "VLC": "VLC/3.0.21 LibVLC/3.0.21"}
KNOWN = re.compile(r"\b(?:cnn|espn|bbc|fox|nbc|abc|cbs|tsn|sportsnet|ctv|cbc|zee|star|sony|colors|sky|hbo|discovery|sun|aaj|ary|geo|hum|ptc|cnbc)\b", re.I)
SERVERS = ("server_1", "server_2", "server_3")
MOVED = (301, 302, 303, 307, 308)
# Ports that no browser opens (the "bad ports" of the Fetch standard, the ones above 1000).
BAD_PORTS = {1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566, 6665, 6666, 6667, 6668, 6669, 6679, 6697, 10080}
REASONS = {9: "not valid yet", 10: "expired", 18: "self-signed", 19: "self-signed", 20: "unknown issuer", 21: "unknown issuer",
           62: "for another name", 64: "for another address"}
EVENTS = re.compile(r"ppv|event|24.?/?7|vip|no game|vs\.?\b|\d:\d\d|##|==|--|\*\*|xxx|adult", re.I)
LARGE = re.compile(r"\b(?:4k|uhd|8k|hevc|h\.?265|2160p?|3840p?)\b", re.I)


class Hidden:
    """Lets only lines out that hold none of the values that must stay private."""

    def __init__(self):
        self.values = set()

    def add(self, *values):
        for value in values:
            if value and len(str(value)) > 2:
                self.values |= {str(value).casefold(), quote(str(value), safe="").casefold()}

    def say(self, server: str, what: str, value) -> None:
        text = value if isinstance(value, str) else json.dumps(value, sort_keys=False)
        line = f"{server} | {what}: {text}"
        low = line.casefold()
        if any(value in low for value in self.values) or "://" in low or re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", low):
            line = f"{server} | {what}: [held back]"
        print(line, flush=True)


HIDDEN = Hidden()
LIVE = "live" in sys.argv[1:]


class Failed(Exception):
    """Its text is one of ours."""


def certificate(sock) -> dict:
    found = sock.getpeercert() or {}
    issuer = {key: value for part in found.get("issuer", ()) for key, value in part}
    days = round((ssl.cert_time_to_seconds(found["notAfter"]) - time.time()) / 86400) if found.get("notAfter") else None
    return {"by": issuer.get("organizationName", "?"), "days left": days, "tls": sock.version()}


def ask(url: str, *, limit: int = 65536, part: str | None = None, page: bool = True, wait: float = 20, player: str = "Safari",
        origin: str | None = PAGE) -> dict:
    """One request without following a redirect."""
    at = urlsplit(url)
    secure = at.scheme == "https"
    if secure:
        connection = http.client.HTTPSConnection(at.hostname, at.port, timeout=wait, context=ssl.create_default_context())
    else:
        connection = http.client.HTTPConnection(at.hostname, at.port, timeout=wait)
    headers = {"User-Agent": PLAYERS[player], "Accept": "*/*"}
    if player.startswith("Safari"):
        headers["Accept-Language"] = "en-US,en;q=0.9"
        if origin and origin != "null":
            headers["Referer"] = origin + "/"
        if origin and page:
            headers["Origin"] = origin
    if part:
        headers["Range"] = "bytes=" + part
    try:
        connection.request("GET", (at.path or "/") + ("?" + at.query if at.query else ""), headers=headers)
        tls = certificate(connection.sock) if secure and connection.sock else None
        answer = connection.getresponse()
        body, started = bytearray(), time.monotonic()
        while len(body) < limit and time.monotonic() - started < 40:
            piece = answer.read(min(65536, limit - len(body)))
            if not piece:
                break
            body += piece
        return {"status": answer.status, "headers": {name.lower(): value for name, value in answer.getheaders()},
                "body": bytes(body), "tls": tls}
    except ssl.SSLCertVerificationError as failure:
        raise Failed("certificate " + REASONS.get(failure.verify_code, "refused")) from None
    except ssl.SSLError:
        raise Failed("no TLS") from None
    except TimeoutError:
        raise Failed("no answer in time") from None
    except ConnectionRefusedError:
        raise Failed("connection refused") from None
    except (OSError, http.client.HTTPException) as failure:
        raise Failed(type(failure).__name__) from None
    finally:
        connection.close()


def kind_of_host(host: str | None, home: str) -> str:
    if host == home:
        return "same host"
    try:
        ipaddress.ip_address(host or "")
        return "a bare IP address"
    except ValueError:
        return "another name" if (host or "").rsplit(".", 2)[-2:] != home.rsplit(".", 2)[-2:] else "a sister name"


def cors(headers: dict) -> str:
    value = headers.get("access-control-allow-origin")
    return "none" if value is None else "any page" if value.strip() == "*" else "our page" if value.strip() == PAGE else "another page"


def follow(url: str, home: str, **options) -> dict:
    """The whole way of a request: each step as an object, then the last answer."""
    steps, answer = [], None
    for _ in range(6):
        at = urlsplit(url)
        HIDDEN.add(at.hostname)
        port = at.port or (443 if at.scheme == "https" else 80)
        step = {"over": at.scheme, "to": kind_of_host(at.hostname, home), "port": "usual" if port in (80, 443) else "blocked in browsers" if port in BAD_PORTS else "own"}
        steps.append(step)
        try:
            answer = ask(url, **options)
        except Failed as failure:
            step["failed"] = str(failure)
            return {"steps": steps, "answer": None, "url": url}
        step.update(status=answer["status"], cors=cors(answer["headers"]))
        if answer["tls"]:
            step["certificate"] = answer["tls"]
        target = answer["headers"].get("location")
        if answer["status"] in MOVED and target:
            url = urljoin(url, target)
            continue
        break
    return {"steps": steps, "answer": answer, "url": url}


def short(steps: list[dict]) -> str:
    said = []
    for step in steps:
        text = f"{step['over']} to {step['to']}" + ("" if step["port"] == "usual" else f", port {step['port']}")
        text += f" = {step['failed']}" if "failed" in step else f" = {step['status']}, cors {step['cors']}"
        said.append(text)
    return " > ".join(said)


def probe(data: bytes) -> dict:
    """What ffprobe says of the beginning of a file."""
    with tempfile.NamedTemporaryFile(suffix=".bin") as file:
        file.write(data)
        file.flush()
        done = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json", "-show_streams", "-show_format", file.name],
                              capture_output=True, timeout=40)
    try:
        found = json.loads(done.stdout or b"{}")
    except ValueError:
        return {}
    result = {"container": (found.get("format") or {}).get("format_name", "?").split(",")[0], "sound": []}
    for stream in found.get("streams") or ():
        if stream.get("codec_type") == "video" and "video" not in result and not (stream.get("disposition") or {}).get("attached_pic"):
            result["video"] = {"codec": stream.get("codec_name"), "tag": stream.get("codec_tag_string") if str(stream.get("codec_tag_string", "")).isalnum() else None,
                               "profile": stream.get("profile"), "bits": 10 if "10" in str(stream.get("pix_fmt")) else 8,
                               "size": f"{stream.get('width')}x{stream.get('height')}", "field": stream.get("field_order")}
        elif stream.get("codec_type") == "audio":
            result["sound"].append(f"{stream.get('codec_name')} {stream.get('channels')}ch" + (f" {stream['profile']}" if stream.get("profile") not in (None, "unknown") else ""))
    for mark, place, ten in ((b"avcC", 1, {110, 122, 244}), (b"hvcC", 1, {2})):  # An index without pictures doesn't tell ffprobe.
        at = data.find(mark)
        if at > 0 and result.get("video") and len(data) > at + 6:
            if (data[at + 4 + place] & (0xFF if mark == b"avcC" else 0x1F)) in ten:
                result["video"]["bits"] = 10
    return result


def verdict(kind: str, found: dict) -> str:
    """By what Apple writes about its own player."""
    video, sound = found.get("video") or {}, [name.split(" ")[0] for name in found.get("sound") or ()]
    codec = video.get("codec")
    if not codec:
        return "unknown"
    if codec == "h264":
        picture = "yes" if video["bits"] == 8 else "no (H.264 with 10 bits)"
    elif codec == "hevc":
        picture = "no (HEVC in .ts pieces)" if kind == "ts" else "yes" if video.get("tag") in ("hvc1", "dvh1") else "no (HEVC marked hev1)" if kind == "mp4" else "yes"
    else:
        picture = f"no ({codec})"
    if kind == "mkv":
        return "no (.mkv); picture inside " + picture
    if not picture.startswith("yes"):
        return picture
    if not sound:
        return "yes, silent"
    good = [name for name in sound if name in ("aac", "mp3", "ac3", "eac3", "alac", "flac")]
    return "yes" if sound[0] in good else "doubtful sound (mp2)" if sound[0] == "mp2" else f"no sound ({sound[0]})" if not good else "yes, not the first sound"


def mp4_index(url: str, home: str) -> tuple[bytes, str, dict]:
    """The file's index, wherever it stands, with a mark for where."""
    first = follow(url, home, part="0-524287", limit=524288, page=False)
    answer = first["answer"]
    if not answer or answer["status"] not in (200, 206):
        raise Failed(short(first["steps"]))
    data = answer["body"]
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return data, "really .mkv", answer
    size = int(answer["headers"].get("content-range", "").rpartition("/")[2] or 0) if answer["headers"].get("content-range", "").rpartition("/")[2].isdigit() else 0
    at, start, head = 0, 0, data[:struct.unpack(">I", data[:4])[0]] if data[4:8] == b"ftyp" else b""
    for _ in range(8):
        while at + 16 <= start + len(data):
            length, name = struct.unpack_from(">I4s", data, at - start)
            if length == 1:
                length = struct.unpack_from(">Q", data, at - start + 8)[0]
            elif length == 0:
                length = max(size - at, 8)
            if name == b"moov":
                place = "at the start" if at < 1_000_000 else "at the end"
                if length > 24 * 1024 * 1024:
                    raise Failed("index too large")
                whole = data[at - start:at - start + length]
                if len(whole) < length:
                    rest = ask(first["url"], part=f"{at}-{at + length - 1}", limit=length, page=False)
                    whole = rest["body"]
                return head + whole, place, answer
            if length < 8:
                raise Failed("no index")
            at += length
        if not size or at >= size:
            break
        start = at
        answer_2 = ask(first["url"], part=f"{at}-{min(at + 262143, size - 1)}", limit=262144, page=False)
        if answer_2["status"] != 206:
            raise Failed("no parts of the file")
        data = answer_2["body"]
    raise Failed("no index")


def looks_like(data: bytes) -> str:
    """What a file is by its first bytes, not by its name."""
    if data[:4] == b"\x1a\x45\xdf\xa3":
        return "mkv"
    if data[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"skip", b"wide"):
        return "mp4"
    if data[:1] == b"G" and data[188:189] == b"G":
        return "ts"
    return "avi" if data[:4] == b"RIFF" else "empty" if not data else "a web page or text" if data[:1] in b"<{" else "something else"


REFUSALS = ("not allowed", "disallow", "proxy", "authentication", "format", "banned", "blocked", "limit", "vpn", "user agent", "token", "expired",
            "country", "forbidden", "method", "offline", "not found", "unavailable", "invalid")


def refusal(answer: dict | None) -> dict:
    """Which of the usual words a refusal holds. Its text stays here, because it can name the service."""
    if not answer:
        return {}
    text = answer["body"][:4000].decode("utf-8", "replace").casefold()
    return {"bytes": len(answer["body"]), "speaks of": [word for word in REFUSALS if word in text],
            "headers": sorted(name for name in answer["headers"] if name not in ("date", "connection", "server", "content-length", "content-type"))[:14]}


class Server:
    def __init__(self, server_id: str, address: str):
        number = server_id.rsplit("_", 1)[-1]
        self.id, self.address = server_id, address
        self.name = os.environ.get(f"SERVER_{number}_USERNAME", "").strip()
        self.word = os.environ.get(f"SERVER_{number}_PASSWORD", "")
        self.home = urlsplit(address).hostname or ""
        self.random = random.Random(hashlib.sha256(f"web check {server_id}".encode()).digest())
        HIDDEN.add(self.name, self.word, self.home)
        self.bases = {}

    def say(self, what: str, value) -> None:
        HIDDEN.say(self.id, what, value)

    def api(self, base: str, action: str = "", **fields) -> str:
        query = f"username={quote(self.name, safe='')}&password={quote(self.word, safe='')}"
        query += f"&action={action}" if action else ""
        return f"{base}/player_api.php?{query}" + "".join(f"&{key}={quote(str(value), safe='')}" for key, value in fields.items())

    def path(self, base: str, kind: str, number, extension: str) -> str:
        return f"{base}/{kind}/{quote(self.name, safe='')}/{quote(self.word, safe='')}/{number}.{extension}"

    def sign_in(self, label: str, base: str) -> dict | None:
        way = follow(self.api(base), self.home, limit=1_000_000)
        self.say(f"sign-in over {label}", short(way["steps"]))
        tls = [step["certificate"] for step in way["steps"] if "certificate" in step]
        if tls:
            self.say(f"certificate over {label}", tls)
        answer = way["answer"]
        if not answer:
            return None
        software = answer["headers"].get("server", "none").split("/")[0].casefold()
        self.say(f"who answers over {label}", {"software": software if software in ("nginx", "apache", "cloudflare", "openresty", "none") else "another",
                                                 "cloudflare": "cf-ray" in answer["headers"], "always https": "strict-transport-security" in answer["headers"]})
        try:
            found = json.loads(answer["body"])
        except ValueError:
            return None
        return found if isinstance(found, dict) and isinstance(found.get("user_info"), dict) and str(found["user_info"].get("auth")) == "1" else None

    def look(self) -> None:
        if not self.name or not self.word:
            return self.say("setup", "no login here")
        at = urlsplit(self.address)
        self.say("address in the app", {"over": at.scheme, "port": at.port or "usual", "is": "a bare IP address" if kind_of_host(self.home, "x") == "a bare IP address" else "a name"})
        plain = f"http://{self.home}" + (f":{at.port}" if at.port and at.scheme == "http" else "")
        account = self.sign_in("http", plain)
        if account:
            self.bases["http"] = plain
        info = (account or {}).get("server_info") or {}
        user = (account or {}).get("user_info") or {}
        if account:
            HIDDEN.add(info.get("url"))
            self.say("the server says of itself", {"protocol": info.get("server_protocol"), "port": info.get("port"), "https port": info.get("https_port"),
                                                    "names itself as": kind_of_host(str(info.get("url") or "").split("//")[-1].split(":")[0].split("/")[0], self.home)})
            self.say("the account", {"formats": user.get("allowed_output_formats"), "connections": user.get("max_connections"), "in use": user.get("active_cons")})
        ports = [443] + [int(port) for port in [str(info.get("https_port") or "")] if port.isdigit() and int(port) not in (0, 443)]
        for port in ports:
            base = f"https://{self.home}" + ("" if port == 443 else f":{port}")
            if self.sign_in("https" if port == 443 else "https on its own port", base):
                self.bases.setdefault("https", base)
        own = str(info.get("url") or "").split("//")[-1].split(":")[0].split("/")[0]
        if "https" not in self.bases and own and own != self.home:
            base = f"https://{own}" + ("" if ports[-1] == 443 else f":{ports[-1]}")
            if self.sign_in("https on the name it gives itself", base):
                self.bases["https"] = base
        if not self.bases:
            return self.say("result", "nobody let us in")
        self.say("ways in", sorted(self.bases))
        if LIVE:
            return self.live(user)
        if "ends" in sys.argv[1:]:
            return self.ends(user)
        if "sounds" in sys.argv[1:]:
            return self.sounds(user)
        self.kinds()
        used, most = int(user.get("active_cons") or 0), int(user.get("max_connections") or 1)
        if used >= most:
            self.say("streams", "somebody uses the account, so nothing was opened")
            return
        self.channels()
        self.files()

    def first_base(self) -> str:
        return self.bases.get("https") or self.bases["http"]

    def json(self, action: str, limit: int, **fields):
        way = follow(self.api(self.first_base(), action, **fields), self.home, limit=limit, wait=40)
        answer = way["answer"]
        if not answer or answer["status"] != 200:
            raise Failed(short(way["steps"]))
        return json.loads(answer["body"]), way

    def kinds(self) -> None:
        """Codecs as the server lists them for a movie or a show. No stream is opened for it."""
        chosen = published(self.id, self.random)
        self.chosen = chosen
        for extension in ("mp4", "mkv"):
            told, seen = Counter(), 0
            for number in chosen["movies"][extension][:30 if extension == "mp4" else 12]:
                try:
                    found, _way = self.json("get_vod_info", 1_000_000, vod_id=number)
                except (Failed, ValueError):
                    told["no answer"] += 1
                    continue
                seen += 1
                told[codecs((found.get("info") or {}) if isinstance(found, dict) else {})] += 1
            self.say(f"movies as .{extension}, by the server's own list ({seen} asked)", dict(told.most_common(12)))
        told, shows = {}, 0
        for number in chosen["shows"][:14]:
            try:
                found, _way = self.json("get_series_info", 12_000_000, series_id=number)
            except (Failed, ValueError):
                continue
            shows += 1
            seasons = found.get("episodes") if isinstance(found, dict) else None
            rows = [row for part in (seasons.values() if isinstance(seasons, dict) else seasons or ()) for row in (part if isinstance(part, list) else [part])]
            mine = Counter(str(row.get("container_extension")) + ": " + codecs(row.get("info") or {}) for row in rows if isinstance(row, dict))
            for name, count in mine.items():
                told.setdefault(name, []).append(count)
        self.say(f"episodes by the server's own list ({shows} shows asked)", {name: f"{sum(counts)} in {len(counts)} shows" for name, counts in sorted(told.items(), key=lambda row: -sum(row[1]))[:12]})

    def channels(self) -> None:
        try:
            rows, way = self.json("get_live_streams", 60_000_000)
        except (Failed, ValueError) as failure:
            return self.say("channels", f"no list ({failure if isinstance(failure, Failed) else 'not readable'})")
        self.say("list of channels", {"way": short(way["steps"]), "MB": round(len(way["answer"]["body"]) / 1e6, 1), "channels": len(rows),
                                       "named 4K, UHD or HEVC": sum(bool(LARGE.search(str(row.get("name")))) for row in rows),
                                       "with an address of their own": sum(bool(row.get("direct_source")) for row in rows)})
        plain = [row for row in rows if row.get("stream_id") and row.get("epg_channel_id") and not EVENTS.search(str(row.get("name"))) and not LARGE.search(str(row.get("name")))
                 and str(row.get("is_adult", "0")) != "1"]
        large = [row for row in rows if row.get("stream_id") and row.get("epg_channel_id") and LARGE.search(str(row.get("name"))) and not EVENTS.search(str(row.get("name")))]
        self.random.shuffle(plain)
        self.random.shuffle(large)
        for count, row in enumerate(plain[:5] + large[:1]):
            for scheme, base in sorted(self.bases.items(), reverse=True) if count == 0 else [("", self.first_base())]:
                self.channel(f"channel {count + 1}" + (" (named 4K, UHD or HEVC)" if count >= 5 else "") + (f" over {scheme}" if scheme else ""), base, row["stream_id"])
                time.sleep(3)

    def live(self, user: dict) -> None:
        """Live channels as the plain stream (.ts), who may open the Apple form, and what files really are."""
        used, most = int(user.get("active_cons") or 0), int(user.get("max_connections") or 1)
        if used >= most:
            return self.say("streams", "somebody uses the account, so nothing was opened")
        rows, _way = self.json("get_live_streams", 60_000_000)
        good = [row for row in rows if row.get("stream_id") and KNOWN.search(str(row.get("name"))) and not EVENTS.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
        plain, large = [row for row in good if not LARGE.search(str(row.get("name")))], [row for row in good if LARGE.search(str(row.get("name")))]
        self.random.shuffle(plain)
        self.random.shuffle(large)
        chosen = plain[:7] + large[:2]
        for player in PLAYERS:
            way = follow(self.path(self.bases["http"], "live", chosen[0]["stream_id"], "m3u8"), self.home, limit=4000, page=False, player=player)
            self.say(f"Apple form asked by {player}", {"way": short(way["steps"]), **(refusal(way["answer"]) if player == "Safari" else {})})
            time.sleep(1)
        tally = Counter()
        for count, row in enumerate(chosen):
            label = f"plain stream {count + 1}" + (" (named 4K, UHD or HEVC)" if count >= len(plain[:7]) else "")
            found = self.plain(label, self.bases["http"], row["stream_id"], "Safari")
            if count == 0 and self.bases.get("https"):
                time.sleep(4)
                self.plain(label + " asked over https", self.bases["https"], row["stream_id"], "Safari")
            if found is None and count < 2:
                time.sleep(4)
                self.plain(label + " asked like our Android app", self.bases["http"], row["stream_id"], "our Android app")
            tally[found or "refused"] += 1
            time.sleep(4)
        self.say("live channels in short", dict(tally))
        self.real_kinds()

    def sounds(self, user: dict) -> None:
        """What picture and sound 30 channels have, picked by chance from the whole list, without events and adult ones."""
        for _ in range(4):
            if int(user.get("active_cons") or 0) < int(user.get("max_connections") or 1):
                break
            time.sleep(45)
            user = json.loads(follow(self.api(self.first_base()), self.home, limit=1_000_000)["answer"]["body"])["user_info"]
        else:
            return self.say("streams", "somebody uses the account, so nothing was opened")
        rows, _way = self.json("get_live_streams", 60_000_000)
        good = [row["stream_id"] for row in rows if row.get("stream_id") and not EVENTS.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
        chance, held, fields, began = random.Random(f"{self.id} sounds"), Counter(), Counter(), time.monotonic()
        for number in chance.sample(good, min(30, len(good))):
            if time.monotonic() - began > 270:
                break
            for turn in range(2):
                answer = follow(self.path(self.bases["http"], "live", number, "ts"), self.home, limit=400_000)["answer"]
                if answer and answer["status"] == 200 and answer["body"]:
                    break
                time.sleep(6)  # The one before may still be counted.
            if not answer or answer["status"] != 200 or not answer["body"]:
                held["refused or silent"] += 1
                continue
            found = probe(answer["body"])
            video = found.get("video") or {}
            held[f"{video.get('codec')} + {', '.join(sorted({name.split(' ')[0] for name in found.get('sound') or ()})) or 'no sound told'}"] += 1
            fields["interlaced" if video.get("field") in ("tt", "bb", "tb", "bt") else "whole pictures"] += 1
            time.sleep(2)
        self.say(f"{sum(held.values())} channels by chance out of {len(good)}", dict(held.most_common(14)))
        self.say("their pictures", dict(fields))

    def ends(self, user: dict) -> None:
        """Both forms of the same channels, where files end when they are asked for over https, and how much data a movie takes."""
        for _ in range(4):
            if int(user.get("active_cons") or 0) < int(user.get("max_connections") or 1):
                break
            time.sleep(45)
            user = json.loads(follow(self.api(self.first_base()), self.home, limit=1_000_000)["answer"]["body"])["user_info"]
        else:
            return self.say("streams", "somebody uses the account, so nothing was opened")
        chosen, rates = published(self.id, self.random), []
        for number in chosen["movies"]["mp4"][:25]:
            try:
                info = self.json("get_vod_info", 1_000_000, vod_id=number)[0].get("info") or {}
                rates.append(int(info.get("bitrate") or 0))
            except (Failed, ValueError, AttributeError, TypeError):
                continue
        rates = sorted(rate for rate in rates if 100 < rate < 60_000)
        self.say("kbit a second of a movie", {"known": len(rates), "middle": rates[len(rates) // 2] if rates else None, "lowest": rates[:1], "highest": rates[-1:]})
        if self.id != "server_3":
            for kind, path, numbers in (("movies", "movie", chosen["movies"]["mp4"][:16]), ("episodes", "series", chosen["episodes"][:10])):
                ways = Counter()
                for number in numbers:
                    way = follow(self.path(self.bases["https"], path, number, "mp4"), self.home, part="0-1", limit=2, page=False)
                    ways[" > ".join(f"{step['over']} {step.get('status', step.get('failed'))}" for step in way["steps"]) + f", cors {way['steps'][-1].get('cors')}"] += 1
                    time.sleep(1.5)
                self.say(f"{kind} asked over https go by", dict(ways.most_common(6)))
            return
        rows, _way = self.json("get_live_streams", 60_000_000)
        good = [row for row in rows if row.get("stream_id") and KNOWN.search(str(row.get("name"))) and not EVENTS.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
        plain, large = [row for row in good if not LARGE.search(str(row.get("name")))], [row for row in good if LARGE.search(str(row.get("name")))]
        self.random.shuffle(plain)
        self.random.shuffle(large)
        tally = Counter()
        for count, row in enumerate(plain[:7] + large[:2]):
            label = f"channel {count + 1}" + (" (named 4K, UHD or HEVC)" if count >= len(plain[:7]) else "")
            if count < 3:
                self.channel(label + " in the Apple form", self.bases["http"], row["stream_id"])
                time.sleep(4)
            tally[self.plain(label + " in the plain form", self.bases["http"], row["stream_id"], "Safari") or "refused"] += 1
            time.sleep(5)
            if count == 0:  # Again, now that the server has just sent this channel.
                self.channel(label + " in the Apple form, after the plain one", self.bases["http"], row["stream_id"])
                time.sleep(4)
        self.say("live channels in short", dict(tally))
        self.real_kinds()

    def plain(self, label: str, base: str, number, player: str) -> str | None:
        started = time.monotonic()
        way = follow(self.path(base, "live", number, "ts"), self.home, limit=1_200_000, player=player)
        answer, report = way["answer"], {"way": short(way["steps"])}
        if not answer or answer["status"] != 200:
            self.say(label, {**report, **refusal(answer)})
            return None
        found = probe(answer["body"])
        report.update({"type": answer["headers"].get("content-type", "none")[:40], "MB": round(len(answer["body"]) / 1e6, 1), "seconds": round(time.monotonic() - started, 1),
                       "is": looks_like(answer["body"]), "holds": {key: found.get(key) for key in ("video", "sound")}})
        report["over https too"] = self.also_secure(way)
        self.say(label, report)
        return f"{(found.get('video') or {}).get('codec')} + {', '.join(name.split(' ')[0] for name in found.get('sound') or ())}"

    def also_secure(self, way: dict) -> str:
        """Whether the last host would take the same request over https, as Safari tries by itself."""
        at = urlsplit(way["url"])
        if at.scheme == "https":
            return "is https"
        if at.port not in (None, 80):
            return "own port, so Safari can't try"
        time.sleep(2)
        try:
            return str(ask(way["url"].replace("http://", "https://", 1), limit=2, part="0-1", page=False, wait=8)["status"])
        except Failed as failure:
            return str(failure)

    def real_kinds(self) -> None:
        """What files called .mp4 really are, how they arrive, and what is in them."""
        chosen = published(self.id, self.random)
        for kind, path, numbers in (("movies", "movie", chosen["movies"]["mp4"][:20]), ("episodes", "series", chosen["episodes"][:12])):
            tally, ways, secure = Counter(), Counter(), Counter()
            for count, number in enumerate(numbers):
                try:
                    way = follow(self.path(self.bases["http"], path, number, "mp4"), self.home, part="0-262143", limit=262144, page=False)
                    answer = way["answer"]
                    ways[" > ".join(f"{step['over']} {step.get('status', step.get('failed'))}" for step in way["steps"][1:]) + f", cors {way['steps'][-1].get('cors')}"] += 1
                    if not answer or answer["status"] not in (200, 206):
                        tally[f"refused {way['steps'][-1].get('status', '')}"] += 1
                        continue
                    if count < 3:
                        secure[self.also_secure(way)] += 1
                    real = looks_like(answer["body"])
                    try:
                        data = mp4_index(way["url"], self.home)[0] if real == "mp4" else answer["body"]
                    except Failed as failure:
                        tally[f"{real}, {failure}"] += 1
                        continue
                    found = probe(data)
                    tally[f"{real}: {(found.get('video') or {}).get('codec')} {(found.get('video') or {}).get('tag') or ''} {(found.get('video') or {}).get('bits')} bit + {', '.join(name.split(' ')[0] for name in found.get('sound') or ())} = {verdict('mkv' if real == 'mkv' else 'mp4', found)}"] += 1
                finally:
                    time.sleep(1.5)
            self.say(f"{kind} called .mp4", dict(tally.most_common(14)))
            self.say(f"{kind} called .mp4 come by", dict(ways.most_common(8)))
            self.say(f"{kind}: the last host over https", dict(secure))

    def channel(self, label: str, base: str, number) -> None:
        started = time.monotonic()
        way = follow(self.path(base, "live", number, "m3u8"), self.home, limit=400_000, page=True)
        answer = way["answer"]
        report = {"way": short(way["steps"])}
        for step in way["steps"][1:]:
            if "certificate" in step:
                report["certificate of the next host"] = step["certificate"]
        if not answer or answer["status"] != 200:
            return self.say(label, report)
        report["type"] = answer["headers"].get("content-type", "none")[:40]
        text, url = answer["body"].decode("utf-8", "replace"), way["url"]
        if not text.lstrip().startswith("#EXTM3U"):
            return self.say(label, {**report, "list": "not a playlist", "bytes": len(answer["body"])})
        if "#EXT-X-STREAM-INF" in text:
            report["qualities"] = text.count("#EXT-X-STREAM-INF")
            url = urljoin(url, next(line for line in text.splitlines() if line.strip() and not line.startswith("#")).strip())
            way = follow(url, self.home, limit=400_000)
            report["way of the quality"] = short(way["steps"])
            if not way["answer"]:
                return self.say(label, report)
            text, url = way["answer"]["body"].decode("utf-8", "replace"), way["url"]
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        pieces = [line for line in lines if not line.startswith("#")]
        length = re.search(r"#EXT-X-TARGETDURATION:(\d+)", text)
        report["pieces"] = {"count": len(pieces), "seconds": int(length[1]) if length else None, "locked": "#EXT-X-KEY" in text and "METHOD=NONE" not in text,
                            "written as": Counter("relative" if "://" not in piece else "full " + urlsplit(piece).scheme for piece in pieces).most_common(1)[0][0] if pieces else None}
        if not pieces:
            return self.say(label, report)
        piece = follow(urljoin(url, pieces[0]), self.home, limit=1_500_000)
        report["way of a piece"] = short(piece["steps"])
        report["ready after"] = round(time.monotonic() - started, 1)
        if piece["answer"] and piece["answer"]["status"] in (200, 206):
            data = piece["answer"]["body"]
            found = probe(data)
            report["holds"] = {key: found.get(key) for key in ("video", "sound")}
            report["Safari"] = verdict("ts" if found.get("container") == "mpegts" else "mp4", found)
        self.say(label, report)

    def files(self) -> None:
        for kind, path, rows in (("movie", "movie", self.chosen["movies"]["mp4"][:3]), ("episode", "series", self.chosen["episodes"][:3]),
                                 (".mkv movie", "movie", self.chosen["movies"]["mkv"][:1])):
            extension = "mkv" if "mkv" in kind else "mp4"
            for count, number in enumerate(rows):
                self.file(f"{kind} {count + 1}", path, number, extension, count == 0 and kind != ".mkv movie")
                time.sleep(3)

    def file(self, label: str, path: str, number, extension: str, all_ways: bool) -> None:
        report = {}
        if all_ways:  # What Safari asks first: two bytes. It gives up on a server that can't send a part.
            for scheme, base in sorted(self.bases.items(), reverse=True):
                way = follow(self.path(base, path, number, extension), self.home, part="0-1", limit=2, page=False)
                report[f"first two bytes over {scheme}"] = short(way["steps"])
                for step in way["steps"][1:]:
                    if "certificate" in step:
                        report["certificate of the next host"] = step["certificate"]
                time.sleep(2)
        try:
            data, place, answer = mp4_index(self.path(self.first_base(), path, number, extension), self.home)
        except Failed as failure:
            return self.say(label, {**report, "file": str(failure)})
        found = probe(data)
        report.update({"parts": answer["status"] == 206, "type": answer["headers"].get("content-type", "none")[:40], "index": place,
                       "holds": {key: found.get(key) for key in ("container", "video", "sound")}})
        report["Safari"] = verdict("mkv" if extension == "mkv" or place == "really .mkv" else "mp4", found)
        self.say(label, report)


def codecs(info: dict) -> str:
    video, audio = info.get("video"), info.get("audio")
    video, audio = video if isinstance(video, dict) else {}, audio if isinstance(audio, dict) else {}
    name = str(video.get("codec_name") or "not told")
    tag = str(video.get("codec_tag_string") or "")
    if name == "hevc" and tag in ("hvc1", "hev1"):
        name += " " + tag
    if "10" in str(video.get("pix_fmt") or ""):
        name += " 10 bit"
    return re.sub(r"[^a-z0-9 +]", "", f"{name} + {audio.get('codec_name') or 'not told'}".lower())[:60]


def published(server_id: str, chance: random.Random) -> dict:
    """Numbers of titles to look at, picked by chance from the public lists."""
    def read(name):
        answer = ask(CATALOGUE + name, limit=40_000_000, page=False)
        body = answer["body"]
        return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)
    entry = next(row for row in read("index.json")["servers"] if row["serverId"] == server_id)
    movies, shows, episodes = {"mp4": [], "mkv": []}, [], []
    for reference in chance.sample(read(entry["movies"]["file"])["shards"], 8):
        for row in read(reference["file"])["items"]:
            if row.get("adult") is False:
                movies.setdefault(row.get("containerExtension"), []).append(row["providerStreamId"])
    for reference in chance.sample(read(entry["series"]["file"])["shards"], 6):
        for row in read(reference["file"])["items"]:
            if row.get("adult") is False and row.get("episodes"):
                shows.append(row["providerSeriesId"])
                files = [episode["id"] for episode in row["episodes"] if episode.get("containerExtension") == "mp4"]
                if files:
                    episodes.append(chance.choice(files))
    for rows in (*movies.values(), shows, episodes):
        chance.shuffle(rows)
    return {"movies": movies, "shows": shows, "episodes": episodes}


def main() -> int:
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(ask(ADDRESSES, page=False)["body"])["servers"]}
    wanted = [server for server in ([name for name in sys.argv[1:] if name in SERVERS] or SERVERS) if server in listed]

    def run(server_id):
        try:
            Server(server_id, listed[server_id]).look()
        except Exception as failure:  # Never its text: it could hold an address.
            HIDDEN.say(server_id, "stopped", f"{type(failure).__name__} in line {failure.__traceback__.tb_next.tb_lineno if failure.__traceback__.tb_next else 0}")
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(run, wanted))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as failure:  # The log is public: no message, it could hold an address.
        print(f"Stopped: {type(failure).__name__}", file=sys.stderr)
        raise SystemExit(1) from None
