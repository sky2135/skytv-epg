#!/usr/bin/env python3
"""What does real Safari sign in to and play? For a Mac, with the made-up films of diagnose_safari_media.sh.

    python scripts/diagnose_safari.py mac films/ helpers/ server_1 server_2 server_3
    python scripts/diagnose_safari.py iphone films/ helpers/ server_1

helpers/ holds mpegts.js (plays plain live streams) and mediabunny.js (repacks a film).

Opens two pages in Safari, one that came over http (a page of our own on this Mac) and one that came over https (a
neutral public one), and lets each of them ask a server and play from it, as a web app would. The log is public: it holds
"plays" or "doesn't", never an address, a login or a title. One stream is open at a time.
"""
from __future__ import annotations

import gzip
import json
import queue
import random
import re
import struct
import subprocess
import sys
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import diagnose_browser_playback as look

REPACK = Path(__file__).with_name("diagnose_safari_repack.js").read_text(encoding="utf-8")
HERE, SECURE = "http://webcheck.test/", "https://example.com/"
KINDS = {".mp4": "video/mp4", ".mkv": "video/x-matroska", ".ts": "video/mp2t", ".m3u8": "application/vnd.apple.mpegurl"}
FILMS = (("h264-aac.mp4", "MP4, H.264 + AAC"), ("h264-aac-index-at-end.mp4", "the same with its index at the end"), ("h264-ac3.mp4", "MP4, H.264 + Dolby Digital"),
         ("h264-eac3.mp4", "MP4, H.264 + Dolby Digital Plus"), ("hevc-hvc1.mp4", "MP4, HEVC marked hvc1"), ("hevc-hev1.mp4", "MP4, HEVC marked hev1"),
         ("hevc10-hvc1.mp4", "MP4, HEVC 10 bit marked hvc1"), ("hevc10-hev1.mp4", "MP4, HEVC 10 bit marked hev1"), ("h264-aac.mkv", "MKV, H.264 + AAC"),
         ("h264-aac.ts", "plain .ts, H.264 + AAC"), ("h264-aac.m3u8", "HLS, H.264 + AAC"), ("h264-ac3.m3u8", "HLS, H.264 + Dolby Digital"),
         ("h264-mp2.m3u8", "HLS, H.264 + MP2"), ("hevc-aac.m3u8", "HLS in .ts pieces, HEVC + AAC"))
TEST = r"""
var given = arguments[0], done = arguments[arguments.length - 1];
(async function () {
  if (given.kind === 'ask') {
    try {
      var answer = await fetch(given.url, {credentials: 'omit', cache: 'no-store'}), auth = null;
      try { auth = (await answer.json()).user_info.auth; } catch (e) {}
      return done({read: true, status: answer.status, auth: String(auth)});
    } catch (e) { return done({read: false, why: e.name}); }
  }
  var video = document.createElement('video'), out = {plays: false}, trouble = null, player = null, first = null, began = performance.now();
  video.muted = true; video.setAttribute('muted', ''); video.setAttribute('playsinline', ''); video.disableRemotePlayback = true;
  document.body.appendChild(video);
  video.addEventListener('waiting', function () { if (first !== null) out.halts = (out.halts || 0) + 1; });
  video.addEventListener('error', function () { trouble = trouble || 'error ' + (video.error ? video.error.code : '?'); });
  if (given.kind === 'video') { video.src = given.url; video.load(); video.play().catch(function (e) { out.start = e.name; }); }
  else {
    if (!window.mpegts || !mpegts.isSupported()) { video.remove(); return done({plays: false, why: 'the helper is not supported here'}); }
    player = mpegts.createPlayer({type: 'mpegts', isLive: true, url: given.url, cors: true}, {enableWorker: false, lazyLoad: false});
    player.on(mpegts.Events.ERROR, function (type, detail, info) { trouble = trouble || type + ' ' + detail + (info && info.code > 0 ? ' ' + Number(info.code) : ''); });
    player.on(mpegts.Events.MEDIA_INFO, function (info) { out.codecs = [info.videoCodec, info.audioCodec].join(' + '); });
    player.attachMediaElement(video); player.load(); Promise.resolve(player.play()).catch(function (e) { out.start = e.name; });
  }
  var timer = setInterval(function () {
    var now = video.currentTime;
    if (first === null && now > 0) { first = now; out.after = Math.round((performance.now() - began) / 100) / 10; }
    var moved = first === null ? 0 : now - first;
    if (moved > (given.length || 2) || trouble || performance.now() - began > given.wait * 1000) {
      clearInterval(timer);
      out.plays = moved > 0.5; out.seconds = Math.round(moved); out.picture = video.videoWidth + 'x' + video.videoHeight;
      out.sounds = video.audioTracks ? video.audioTracks.length : null; out.state = video.readyState; if (trouble) out.why = trouble;
      try { if (player) player.destroy(); video.pause(); video.removeAttribute('src'); video.load(); video.remove(); } catch (e) {}
      done(out);
    }
  }, 200);
})();
"""


# The page on the simulated iPhone: it asks this Mac for a test, does it, and tells the result.
RUN = """<!doctype html><html><head><meta charset="utf-8"><title>Check</title><meta name="viewport" content="width=device-width"></head><body>
<script src="/mpegts.js"></script><script>var module = {exports: {}}, exports = module.exports;</script><script src="/mediabunny.js"></script>
<script>window.Mediabunny = module.exports; module = undefined;
var TESTS = TESTS_HERE;
(async function () {
  function kind(it) { return typeof it === 'undefined' ? 'no' : 'yes'; }
  await fetch('/hello', {method: 'POST', body: location.protocol + ' secure ' + isSecureContext + ', MSE ' + kind(window.MediaSource) + ', managed ' + kind(window.ManagedMediaSource) + ', ' + ((navigator.userAgent.match(/iPhone OS [0-9_]+|Version.[0-9.]+/g) || []).join(' '))});
  for (;;) {
    var task = {};
    try { task = await (await fetch('/next', {cache: 'no-store'})).json(); } catch (e) {}
    if (!task.kind) { await new Promise(function (go) { setTimeout(go, 300); }); continue; }
    var result = await new Promise(function (go) { new Function(TESTS[task.kind === 'repack' ? 1 : 0])(task, go); });
    await fetch('/result', {method: 'POST', body: JSON.stringify(result)});
  }
})();
</script></body></html>"""


class Films(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    folder = Path(".")
    phone = None

    def log_message(self, *_args):
        pass

    def do_GET(self):
        name = self.path.split("?")[0].lstrip("/")
        file = self.folder / name
        if not name:
            return self.give(200, b"<!doctype html><title>Check</title><body>Check</body>", "text/html")
        if self.phone and name == "run.html":
            return self.give(200, RUN.replace("TESTS_HERE", json.dumps([TEST, REPACK]).replace("</", "<\\/")).encode(), "text/html")
        if self.phone and name in ("mpegts.js", "mediabunny.js"):
            return self.give(200, (self.phone.helpers / name).read_bytes(), "text/javascript")
        if self.phone and name == "next":
            try:
                return self.give(200, json.dumps(self.phone.tasks.get_nowait()).encode(), "application/json")
            except queue.Empty:
                return self.give(200, b"{}", "application/json")
        if "/" in name or not file.is_file():
            return self.give(404, b"", "text/plain")
        data, part = file.read_bytes(), self.headers.get("Range", "").removeprefix("bytes=").split("-")
        kind = KINDS.get(file.suffix, "application/octet-stream")
        if len(part) == 2 and part[0].isdigit():
            start, end = int(part[0]), min(int(part[1] or len(data) - 1), len(data) - 1)
            return self.give(206, data[start:end + 1], kind, f"bytes {start}-{end}/{len(data)}")
        return self.give(200, data, kind)

    def do_POST(self):
        said = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
        if self.phone:
            (self.phone.hellos if self.path == "/hello" else self.phone.results).put(said)
        self.give(200, b"", "text/plain")

    def give(self, status, body, kind, part=""):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Access-Control-Allow-Origin", "*")
        if part:
            self.send_header("Content-Range", part)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass


def simulator() -> str:
    """Starts the newest simulated iPhone and waits until it is up."""
    listed = json.loads(subprocess.run(["xcrun", "simctl", "list", "devices", "available", "-j"], capture_output=True, check=True).stdout)["devices"]
    phones = [(runtime.rsplit(".", 1)[-1], row) for runtime, rows in sorted(listed.items(), reverse=True) if "iOS" in runtime for row in rows if row["name"].startswith("iPhone 1")]
    runtime, phone = phones[0]
    subprocess.run(["xcrun", "simctl", "boot", phone["udid"]], capture_output=True)
    subprocess.run(["xcrun", "simctl", "bootstatus", phone["udid"], "-b"], capture_output=True, timeout=300)
    print(f"iphone | simulated: {phone['name']}, {runtime}", flush=True)
    return phone["udid"]


class Safari:
    def __init__(self, device: str, helpers: Path):
        self.helpers = [(helpers / "mpegts.js").read_text(encoding="utf-8"),
                        "(function(){var module={exports:{}},exports=module.exports;" + (helpers / "mediabunny.js").read_text(encoding="utf-8") + ";window.Mediabunny=module.exports;})();"]
        wanted = {"browserName": "Safari"}
        self.process = subprocess.Popen(["safaridriver", "-p", "4444"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)
        for chance in range(3):
            try:
                found = self.call("POST", "/session", {"capabilities": {"alwaysMatch": wanted}}, wait=420, open_words=True)
                break
            except look.Failed as failure:  # Nothing was asked of a server yet, so the driver's words hold no address.
                print(f"{device} | the driver, try {chance + 1}: {failure}", flush=True)
                time.sleep(20)
        else:
            raise look.Failed("no session")
        self.path = f"/session/{found['sessionId']}"
        self.about = {key: found["capabilities"].get(key) for key in ("browserVersion", "platformName", "safari:platformVersion", "safari:deviceName") if found["capabilities"].get(key)}
        self.call("POST", self.path + "/timeouts", {"script": 70_000, "pageLoad": 60_000})

    def call(self, method, path, body=None, wait=100, open_words=False):
        data = None if body is None else json.dumps(body).encode()
        try:
            with urlopen(Request("http://127.0.0.1:4444" + path, data, {"Content-Type": "application/json"}, method=method), timeout=wait) as answer:
                return json.loads(answer.read())["value"]
        except HTTPError as failure:  # Its message could hold an address, so only its name goes on.
            try:
                value = json.loads(failure.read())["value"]
                name = value["error"] + (": " + " ".join(str(value.get("message")).split())[:900] if open_words else "")
            except (ValueError, KeyError, TypeError):
                name = f"HTTP {failure.code}"
            raise look.Failed(name) from None

    def open(self, page: str) -> str:
        self.call("POST", self.path + "/url", {"url": page})
        for helper in self.helpers if page == HERE else self.helpers[:1]:
            self.call("POST", self.path + "/execute/sync", {"script": "(0, eval)(arguments[0]);", "args": [helper]})
        return self.call("POST", self.path + "/execute/sync", {"script": "return location.protocol + ' secure ' + isSecureContext + ', MSE ' + (typeof MediaSource) + ', managed ' + (typeof ManagedMediaSource) + ', subtle ' + (typeof (crypto.subtle));", "args": []}).replace("undefined", "no").replace("function", "yes").replace("object", "yes")

    def test(self, kind: str, url: str, wait: int = 25) -> dict:
        try:
            return self.call("POST", self.path + "/execute/async", {"script": REPACK if kind == "repack" else TEST, "args": [{"kind": kind, "url": url, "wait": wait, "seconds": 20}]})
        except look.Failed as failure:
            return {"driver": str(failure)}

    def close(self):
        try:
            self.call("DELETE", self.path)
        except (look.Failed, OSError):
            pass
        self.process.terminate()


class Phone:
    """The simulated iPhone, without a driver: its Safari opens a page of this Mac, and the page does the tests."""

    def __init__(self, helpers: Path):
        self.helpers, self.tasks, self.results, self.hellos = helpers, queue.Queue(), queue.Queue(), queue.Queue()
        Films.phone = self
        self.id = simulator()
        self.about, self.greeting = "opened by the simulator itself", ""

    def open(self, page: str) -> str:
        if page != HERE:
            raise look.Failed("only the Mac can put the test into a page of another site")
        for _ in range(0 if self.greeting else 3):  # A page that is open goes on; a second one would take its tests.
            self.show()
            try:
                self.greeting = self.hellos.get(timeout=100)
                break
            except queue.Empty:
                continue
        if not self.greeting:
            raise look.Failed("the page never said hello")
        return self.greeting

    def show(self):
        subprocess.run(["xcrun", "simctl", "openurl", self.id, HERE + "run.html"], capture_output=True, timeout=120)

    def test(self, kind: str, url: str, wait: int = 25, length: int = 2) -> dict:
        self.tasks.put({"kind": kind, "url": url, "wait": wait, "seconds": 20, "length": length})
        try:
            return json.loads(self.results.get(timeout=wait + 45))
        except queue.Empty:
            return {"plays": False, "why": "the page said nothing more"}

    def close(self):
        pass


def movies(server: look.Server) -> dict:
    """One movie that Safari should play, and one with HEVC marked hev1, told by the index of the file."""
    found = {}
    for number in look.published(server.id, server.random)["movies"]["mp4"][:8]:
        try:
            data, _place, _answer = look.mp4_index(server.path(server.bases["http"], "movie", number, "mp4"), server.home)
        except look.Failed:
            continue
        finally:
            time.sleep(2)
        if b"avc1" in data and b"mp4a" in data:
            found.setdefault("H.264", number)
        elif b"hev1" in data:
            found.setdefault("HEVC marked hev1", number)
        if len(found) == 2:
            break
    return found


def channels(server: look.Server) -> list:
    rows, _way = server.json("get_live_streams", 60_000_000)
    good = [row for row in rows if row.get("stream_id") and look.KNOWN.search(str(row.get("name"))) and not look.EVENTS.search(str(row.get("name")))
            and not look.LARGE.search(str(row.get("name"))) and str(row.get("is_adult", "0")) != "1"]
    server.random.shuffle(good)
    return [row["stream_id"] for row in good]


def main() -> int:
    device, folder, helpers, *names = sys.argv[1:]
    # minute: only one channel of each server, but for a whole minute. chance: what share of the .mp4 movies plays.
    # inside: what the files themselves hold, and whether each one with H.264 plays.
    other = {"minute": whole_minute, "chance": films_by_chance, "inside": films_inside}.get(names[0]) if names else None
    names = names[1:] if other else names
    Films.folder = Path(folder)
    server = ThreadingHTTPServer(("0.0.0.0", 80), Films)
    server.handle_error = lambda *_: None  # A browser that hangs up early is no news.
    threading.Thread(target=server.serve_forever, daemon=True).start()
    listed = {row["id"]: row["baseUrl"].strip().rstrip("/") for row in json.loads(look.ask(look.ADDRESSES, page=False)["body"])["servers"]}
    safari = Phone(Path(helpers)) if device == "iphone" else Safari(device, Path(helpers))
    say = lambda what, value, who=device: look.HIDDEN.say(who, what, value)  # noqa: E731
    try:
        say("Safari", safari.about)
        if device == "mac":
            say("the https page", safari.open(SECURE))
        say("the http page", safari.open(HERE))
        if other:
            for name in names:
                try:
                    other(safari, look.Server(name, listed[name]), say)
                except Exception as failure:  # Never its text: it could hold an address.
                    say(f"{name} stopped", type(failure).__name__)
            return 0
        for name, label in FILMS:
            say(f"made-up film: {label}", safari.test("video", HERE + name, 12))
        for name in ("h264-aac.ts", "h264-ac3.ts", "h264-mp2.ts", "hevc-aac.ts"):
            say(f"made-up plain stream with the helper: {name}", safari.test("stream", HERE + name, 12))
        for name, label in (("h264-aac.mkv", "MKV, H.264 + AAC"), ("h264-eac3.mkv", "MKV, H.264 + Dolby Digital Plus"), ("hevc10-aac.mkv", "MKV, HEVC 10 bit + AAC"),
                            ("hevc10-hev1.mp4", "MP4, HEVC 10 bit marked hev1")):
            say(f"made-up film that the page repacks: {label}", safari.test("repack", HERE + name, 15))
        if device == "mac":
            safari.open(SECURE)
            say("made-up film over http on the https page", safari.test("video", HERE + "h264-aac.mp4", 10))
        for name in names:
            try:
                provider(safari, look.Server(name, listed[name]), say)
            except Exception as failure:  # Never its text: it could hold an address.
                say(f"{name} stopped", type(failure).__name__)
    finally:
        safari.close()
    return 0


def whole_minute(safari: Phone, server: look.Server, say) -> None:
    account = free_account(server, say)
    if not account:
        return
    for number in channels(server)[:3]:
        found = safari.test("stream", server.path(server.address, "live", number, "ts"), 100, 60)
        say(f"{server.id}: a channel for a minute", found)
        time.sleep(6)
        if found.get("plays"):
            break
    for number in look.published(server.id, server.random)["movies"]["mp4"][:2]:
        found = safari.test("video", server.path(server.address, "movie", number, "mp4"), 60, 30)
        say(f"{server.id}: a movie for half a minute", found)
        time.sleep(6)
        if found.get("plays"):
            break


def by_chance(server: look.Server, word: str, each: int) -> list:
    """Numbers of .mp4 movies from 40 parts of the public list, the same ones for the same word."""
    def read(name):
        body = look.ask(look.CATALOGUE + name, limit=40_000_000, page=False)["body"]
        return json.loads(gzip.decompress(body) if body[:2] == b"\x1f\x8b" else body)

    chance, numbers = random.Random(server.id + word), []
    entry = next(row for row in read("index.json")["servers"] if row["serverId"] == server.id)
    shards = read(entry["movies"]["file"])["shards"]
    for reference in chance.sample(shards, min(40, len(shards))):
        rows = [row["providerStreamId"] for row in read(reference["file"])["items"] if row.get("adult") is False and row.get("containerExtension") == "mp4"]
        numbers += chance.sample(rows, min(each, len(rows)))
    chance.shuffle(numbers)
    return numbers


def tracks(data: bytes) -> str:
    """What the tracks of an .mp4 file hold, by its index: the picture first."""
    found = []

    def walk(at, end):
        while at + 8 <= end:
            length, name = struct.unpack_from(">I4s", data, at)
            body = at + 8
            if length == 1:
                length, body = struct.unpack_from(">Q", data, at + 8)[0], at + 16
            if length < 8:
                return
            if name == b"trak":
                found.append(["", ""])
            if name in (b"moov", b"trak", b"mdia", b"minf", b"stbl"):
                walk(body, min(at + length, end))
            elif name == b"hdlr" and found and not found[-1][0]:
                found[-1][0] = data[body + 8:body + 12].decode("latin-1")
            elif name == b"stsd" and found:
                found[-1][1] = re.sub(r"[^a-z0-9-]", "", data[body + 12:body + 16].decode("latin-1").lower()) or "nameless"
            at += length

    walk(0, len(data))
    return " + ".join([name for kind, name in found if kind == "vide"] + [name for kind, name in found if kind == "soun"]) or "no tracks"


def films_inside(safari: Phone, server: look.Server, say) -> None:
    """What 40 .mp4 movies hold by their own index, then whether the phone plays those with H.264."""
    if not free_account(server, say):
        return
    held, plain, began = Counter(), [], time.monotonic()
    before = by_chance(server, " films", 3)[1:2]  # The one of the other look that had no known picture format.
    for place, number in enumerate(before + by_chance(server, " inside", 1)):
        if time.monotonic() - began > 240:
            break
        try:
            data, where, _answer = look.mp4_index(server.path(server.address, "movie", number, "mp4"), server.home)
            holds = where if where == "really .mkv" else tracks(data)
        except look.Failed as failure:
            holds = f"not read: {failure}"[:90]
        if place < len(before):
            say(f"{server.id}: the movie without a known picture format holds", holds)
            continue
        held[holds] += 1
        if holds.startswith("avc1"):
            plain.append((number, holds))
        time.sleep(1)
    say(f"{server.id}: inside of {sum(held.values())} .mp4 movies", dict(held.most_common(16)))
    began = time.monotonic()
    for number, holds in plain[:12]:
        if time.monotonic() - began > 270:
            break
        found = safari.test("video", server.path(server.address, "movie", number, "mp4"), 30)
        if not found.get("plays"):
            time.sleep(6)
            found["asked again"] = look.short(look.follow(server.path(server.address, "movie", number, "mp4"), server.home, part="0-1", limit=2)["steps"])
        say(f"{server.id}: movie with {holds}", found)
        time.sleep(8)


def films_by_chance(safari: Phone, server: look.Server, say) -> None:
    """Codecs of many .mp4 movies by the server's own list, where nothing is played, then a few that the phone does play."""
    if not free_account(server, say):
        return
    numbers, told, began = by_chance(server, " films", 3), Counter(), time.monotonic()
    for number in numbers:
        if time.monotonic() - began > 130:
            break
        try:
            found = server.json("get_vod_info", 1_000_000, vod_id=number)[0]
            told[look.codecs((found.get("info") or {}) if isinstance(found, dict) else {})] += 1
        except (look.Failed, ValueError, AttributeError):
            told["no answer"] += 1
    say(f"{server.id}: {sum(told.values())} .mp4 movies by the server's own list", dict(told.most_common(14)))
    for number in numbers[:7]:
        found = safari.test("video", server.path(server.address, "movie", number, "mp4"), 30)
        if not found.get("plays"):
            time.sleep(8)
            try:
                data, place, _answer = look.mp4_index(server.path(server.address, "movie", number, "mp4"), server.home)
                found["inside"] = " ".join(name for name in ("avc1", "avc3", "hev1", "hvc1", "dvh1", "dvhe", "mp4v", "mp4a", "ac-3", "ec-3") if name.encode() in data) + f", index {place}"
            except look.Failed as failure:
                found["inside"] = str(failure)
        say(f"{server.id}: .mp4 movie by chance", found)
        time.sleep(12)


def free_account(server: look.Server, say) -> dict | None:
    """Signs in and waits until nobody uses the account's one stream."""
    account = server.sign_in("http", server.address)
    if not account:
        return say(f"{server.id}", "didn't let us in")
    server.bases["http"] = server.address
    for _ in range(6):  # Somebody else may be watching. A server counts a stream for some minutes after its end, too.
        user = account["user_info"]
        used, most = int(user.get("active_cons") or 0), int(user.get("max_connections") or 1)
        if used < most:
            return account
        time.sleep(40)
        account = json.loads(look.follow(server.api(server.address), server.home, limit=1_000_000)["answer"]["body"])
    say(f"{server.id}", "somebody uses the account, so nothing was opened")
    return None


def provider(safari: Safari, server: look.Server, say) -> None:
    account = free_account(server, say)
    if not account:
        return
    if server.sign_in("https", "https://" + server.home):
        server.bases["https"] = "https://" + server.home
    films, live = movies(server), channels(server)
    playing = None
    for scheme, page in (("http", HERE), ("https", SECURE)) if isinstance(safari, Safari) else (("http", HERE),):
        base = server.bases.get(scheme)
        if not base:
            say(f"{server.id} from the {scheme} page", "this server doesn't answer over https")
            continue
        safari.open(page)
        say(f"{server.id} from the {scheme} page: sign-in", safari.test("ask", server.api(base)))
        for number in ([playing] if playing else live[:3]):
            found = safari.test("stream", server.path(base, "live", number, "ts"))
            say(f"{server.id} from the {scheme} page: channel", found)
            time.sleep(6)
            if found.get("plays"):
                playing = number
                break
        else:
            if scheme == "http":
                compare(server, base, live[0], say)
        if live and "m3u8" in (account["user_info"].get("allowed_output_formats") or ()):
            say(f"{server.id} from the {scheme} page: the same channel in the Apple form, no helper", safari.test("video", server.path(base, "live", playing or live[0], "m3u8")))
            time.sleep(6)
        for label, number in films.items():
            say(f"{server.id} from the {scheme} page: movie, {label}", safari.test("video", server.path(base, "movie", number, "mp4")))
            time.sleep(6)
        for number in look.published(server.id, server.random)["movies"]["mkv"][:3] if scheme == "http" else ():
            say(f"{server.id} from the {scheme} page: MKV movie that the page repacks", safari.test("repack", server.path(base, "movie", number, "mkv"), 40))
            time.sleep(6)
        if films:
            again = look.follow(server.path(base, "movie", list(films.values())[-1], "mp4"), server.home, part="0-1", limit=2)
            say(f"{server.id}: the last movie asked again without Safari", look.short(again["steps"]))
            time.sleep(6)


def compare(server: look.Server, base: str, number, say) -> None:
    """What in Safari's request does a server refuse? The same channel, asked from this Mac in other ways."""
    ways = (("as an iPhone, from our page", {"player": "Safari"}), ("as a Mac, from our page", {"player": "Safari on a Mac"}),
            ("as a Mac, from the http page", {"player": "Safari on a Mac", "origin": HERE.rstrip("/")}),
            ("as a Mac, from no page", {"player": "Safari on a Mac", "origin": None}), ("as our Android app", {"player": "our Android app", "page": False}))
    for label, options in ways:
        way = look.follow(server.path(base, "live", number, "ts"), server.home, limit=60_000, **options)
        user = json.loads(look.follow(server.api(server.address), server.home, limit=1_000_000)["answer"]["body"]).get("user_info") or {}
        say(f"{server.id}: the same channel {label}", {"way": look.short(way["steps"]), "bytes": len((way["answer"] or {}).get("body") or b""), "in use after it": user.get("active_cons")})
        time.sleep(6)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as failure:  # The log is public: no message, it could hold an address.
        print(f"Stopped: {type(failure).__name__} {failure if isinstance(failure, look.Failed) else ''}", file=sys.stderr)
        raise SystemExit(1) from None
