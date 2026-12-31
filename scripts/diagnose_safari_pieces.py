#!/usr/bin/env python3
"""Does real Safari play film pieces that a page made itself? For a Mac: python scripts/diagnose_safari_pieces.py iphone|mac folder

The folder holds recorded pieces of made-up films (test pictures and a tone) and the page that hands them to the browser.
Nothing here asks a server of ours or anybody else's."""
from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import Request, urlopen

DEVICE, FOLDER = sys.argv[1], Path(sys.argv[2])
PORT = int(sys.argv[3]) if len(sys.argv) > 3 else 80
FILMS = {"mac": "hevc,hole,sounds,eac3,ac3,aac51,flac,opus,mp3-raw,open-in-place"}.get(DEVICE, "flac,opus,mp3-raw")
PAGE = ("http://webcheck.test/" if PORT == 80 else f"http://127.0.0.1:{PORT}/") + "?only=" + FILMS
hello, over = threading.Event(), threading.Event()


class Page(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def do_GET(self):
        name = self.path.split("?")[0].lstrip("/") or "run.html"
        file = FOLDER / name
        if "/" in name or not file.is_file():
            return self.give(404, b"", "text/plain")
        self.give(200, file.read_bytes(), {".html": "text/html", ".json": "application/json"}.get(file.suffix, "application/octet-stream"))

    def do_POST(self):
        said = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)))
        if "hello" in said:
            if hello.is_set():  # A second page would play at the same time.
                return self.give(200, b"", "text/plain")
            hello.set()
        if "done" in said:
            over.set()
        elif "picture" in said:
            print("picture", DEVICE, said["picture"], said["what"], said["at"], said["data"], flush=True)
        else:
            lines = said.pop("said", [])
            print(DEVICE, "|", json.dumps(said), flush=True)
            for line in lines:
                print("    ", line, flush=True)
        self.give(200, b"", "text/plain")

    def give(self, status, body, kind):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


def simulator() -> str:
    listed = json.loads(subprocess.run(["xcrun", "simctl", "list", "devices", "available", "-j"], capture_output=True, check=True).stdout)["devices"]
    runtime, phone = next((runtime.rsplit(".", 1)[-1], row) for runtime, rows in sorted(listed.items(), reverse=True) if "iOS" in runtime for row in rows if row["name"].startswith("iPhone 1"))
    subprocess.run(["xcrun", "simctl", "boot", phone["udid"]], capture_output=True)
    subprocess.run(["xcrun", "simctl", "bootstatus", phone["udid"], "-b"], capture_output=True, timeout=300)
    print(f"iphone | simulated: {phone['name']}, {runtime}", flush=True)
    return phone["udid"]


def driver(method, path, body):
    with urlopen(Request("http://127.0.0.1:4444" + path, json.dumps(body).encode(), {"Content-Type": "application/json"}, method=method), timeout=200) as answer:
        return json.loads(answer.read())["value"]


def main() -> int:
    server = ThreadingHTTPServer(("0.0.0.0", PORT), Page)
    server.handle_error = lambda *_: None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    if DEVICE == "iphone":
        phone = simulator()
        for _ in range(4):  # The first link may only wake Safari up.
            subprocess.run(["xcrun", "simctl", "openurl", phone, PAGE], capture_output=True, timeout=120)
            if hello.wait(60):
                break
    elif DEVICE == "mac":
        subprocess.Popen(["safaridriver", "-p", "4444"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)
        session = driver("POST", "/session", {"capabilities": {"alwaysMatch": {"browserName": "Safari"}}})["sessionId"]
        driver("POST", f"/session/{session}/url", {"url": PAGE})
    over.wait(300)
    print(DEVICE, "| finished" if over.is_set() else "| not finished in time", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
