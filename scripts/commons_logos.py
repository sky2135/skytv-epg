"""This site's own copies of the channel logos that lie at Wikimedia Commons.

Wikimedia answers 403 to every request that only names a library, such as the "okhttp/5.4.0" of the TV
app and of most players (https://phabricator.wikimedia.org/T400119). On 26 December 2026 the logos of
4,381 channels lay there, those of ESPN+, NBC, CBS and FOX among them. Where the provider names no picture
of its own, viewers saw letters. The pictures of Wikimedia Commons are free to copy, so the site holds
copies that are 330 pixels wide. Those of a single Wikipedia (``/wikipedia/en/``) are mostly not free and
stay where they are.

``refresh`` keeps the copies in the build's cache. It asks for one picture after the other, as Wikimedia
wants it: twelve at once are answered with 429. ``publish`` puts the copies on the site, with a list of
the pages that name the author and the licence of each.
"""
from __future__ import annotations

import hashlib
import http.client
import json
import re
import shutil
import time
import unicodedata
import urllib.error
import urllib.request
from collections import Counter, deque
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import unquote

SCHEMA_VERSION = 1
SITE_FOLDER = "logos/commons"
# A width that Wikimedia keeps ready. The app draws a logo less than 200 pixels wide.
WIDTH = 330
MAX_BYTES = 300_000
# A picture is asked for again after a month, also one that Commons didn't have.
FRESH_SECONDS = 30 * 86_400
# Commons hands out about ten pictures a minute to an agent that gives no address, and answers 429 to more.
PAUSE_SECONDS = 5.0
# For one build. That is about 40 pictures, but those come first that most channels show: 40 of 382 were the
# logos of 3,407 of 4,381 channels.
SECONDS = 240.0
# After so many failures in a row the rest waits for the next build.
MAX_FAILURES = 5
MAX_WAIT_SECONDS = 60
AGENT = "TvChannelLogos/1.0 (copies of channel logos for a TV guide)"

_COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
_ADDRESS = re.compile(re.escape(_COMMONS) + r"(?:thumb/)?([0-9a-f]/[0-9a-f]{2}/[^/]+)(?:/[^/]+)?")
_NOT_THERE = frozenset({400, 404, 410})  # 400: no picture in this size
_SUFFIXES = {b"\x89PNG": ".png", b"\xff\xd8\xff": ".jpg", b"GIF8": ".gif", b"RIFF": ".webp"}


def place(url: str) -> str:
    """Where Commons keeps the picture of an address, in whatever size: "2/2f/ESPN_wordmark.svg".

    "" for an address elsewhere.
    """
    found = _ADDRESS.fullmatch(url)
    return found[1] if found else ""


def _sizes(where: str) -> tuple[str, ...]:
    """The addresses of a picture, the small one first.

    The original is asked for when it is narrower than the small one. A drawing (SVG) is only good as a
    picture made of it: the app can't draw one.
    """
    name = where.rsplit("/", 1)[1]
    small = f"{_COMMONS}thumb/{where}/{WIDTH}px-{name}"
    return (f"{small}.png",) if name.casefold().endswith(".svg") else (small, _COMMONS + where)


def _ask(url: str) -> tuple[int, bytes, float]:
    """The status, 0 without an answer, the picture, and how many seconds Commons wants us to wait."""
    request = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(request, timeout=10) as answer:
            return answer.status, answer.read(), 0
    except urllib.error.HTTPError as error:
        wait = error.headers.get("Retry-After") or ""
        return error.code, b"", min(int(wait), MAX_WAIT_SECONDS) if wait.isdigit() else 0
    except (OSError, ValueError, http.client.HTTPException):  # also an answer that breaks off
        return 0, b"", 0


def _file_name(where: str, data: bytes) -> str:
    """"espn-wordmark-1f0c9a52.png": another picture gets another name, as players keep what they have.

    "" for what is no picture, or a very large one.
    """
    suffix = next((suffix for start, suffix in _SUFFIXES.items() if data.startswith(start)), "")
    if not suffix or len(data) > MAX_BYTES:
        return ""
    stem = unicodedata.normalize("NFKD", unquote(where.rsplit("/", 1)[1]).rpartition(".")[0])
    words = re.findall(r"[a-z0-9]+", stem.encode("ascii", "ignore").decode().casefold())
    return "-".join([*words, hashlib.sha256(data).hexdigest()[:8]])[-80:].lstrip("-") + suffix


def _read_index(directory: Path) -> dict[str, dict[str, Any]]:
    """What the cache holds; a picture without its file counts as never asked for."""
    try:
        index = json.loads((directory / "index.json").read_text(encoding="utf-8"))
        pictures = index["pictures"] if index["schemaVersion"] == SCHEMA_VERSION else {}
        return {where: entry for where, entry in pictures.items()
                if not entry["file"] or (directory / entry["file"]).is_file()}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def refresh(
    urls: Iterable[str], directory: Path, *, seconds: float = SECONDS, now: int | None = None,
    ask: Callable[[str], tuple[int, bytes, float]] = _ask, pause: float = PAUSE_SECONDS,
) -> dict[str, dict[str, Any]]:
    """Copies what is missing or old, for so many seconds, those pictures first that most channels show.

    The answer has what is known of each place: its ``file``, or "" when Commons has no such picture any
    more. A copy that no channel needs is deleted when it is old.
    """
    now, begun, failures = int(time.time() if now is None else now), time.monotonic(), 0
    directory.mkdir(parents=True, exist_ok=True)
    wanted = Counter(where for url in urls if (where := place(url)))
    pictures = {where: entry for where, entry in _read_index(directory).items()
                if where in wanted or now - entry["checkedAt"] < FRESH_SECONDS}
    old = [where for where, _channels in wanted.most_common()
           if where not in pictures or now - pictures[where]["checkedAt"] >= FRESH_SECONDS]
    waiting = deque(sorted(old, key=pictures.__contains__))  # those without any answer first
    while waiting and failures < MAX_FAILURES and time.monotonic() - begun < seconds:
        where = waiting.popleft()
        for url in _sizes(where):
            status, data, wait = ask(url)
            time.sleep(max(wait, pause))
            if status not in _NOT_THERE:
                break
        if status != 200 and status not in _NOT_THERE:
            failures += 1
            waiting.append(where)
            continue
        failures, name = 0, _file_name(where, data)
        if name:
            (directory / name).write_bytes(data)
        pictures[where] = {"file": name, "checkedAt": now, "status": (
            "valid_image" if name else "invalid_image" if status == 200 else "http_error")}
    kept = {entry["file"] for entry in pictures.values()} | {"index.json"}
    for path in directory.iterdir():
        if path.name not in kept:
            path.unlink()
    (directory / "index.json").write_text(json.dumps(
        {"schemaVersion": SCHEMA_VERSION, "pictures": pictures}, sort_keys=True, separators=(",", ":")), encoding="utf-8")
    return pictures


def checks(pictures: Mapping[str, Mapping[str, Any]], urls: Iterable[str]) -> dict[str, dict[str, Any]]:
    """What the copies tell about the addresses, in the form of the picture checks (``logo_enrichment``)."""
    return {url: {"status": pictures[where]["status"], "checkedAt": pictures[where]["checkedAt"]}
            for url in urls if (where := place(url)) in pictures}


def publish(directory: Path, public: Path, base_url: str) -> dict[str, str]:
    """Puts the copies on the site and tells under which address each place is there."""
    copies = {where: entry["file"] for where, entry in sorted(_read_index(directory).items()) if entry["file"]}
    if not copies or not base_url:
        return {}
    folder = public / SITE_FOLDER
    folder.mkdir(parents=True, exist_ok=True)
    for name in copies.values():
        shutil.copy2(directory / name, folder / name)
    (folder / "SOURCES.txt").write_text(
        "Channel logos from Wikimedia Commons, 330 pixels wide. The page of each names its author and licence.\n"
        "The logos are trademarks of their owners and only tell the channels apart.\n\n"
        + "".join(f"{name}\thttps://commons.wikimedia.org/wiki/File:{where.rsplit('/', 1)[1]}\n"
                  for where, name in copies.items()), encoding="utf-8")
    return {where: f"{base_url.rstrip('/')}/{SITE_FOLDER}/{name}" for where, name in copies.items()}
