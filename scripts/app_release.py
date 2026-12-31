#!/usr/bin/env python3
"""Put the files of the apps on a GitHub release page as well.

GitHub allows a website about 100 GB of downloads a month and names no limit for
the files of a release. A release holds at most 1,000 files, and the apps ask for
about 8,000 small ones. So they stand back to back in a few packs, and an app
asks for the part of a pack that it needs (HTTP ``Range``).

One release with the tag ``app-files`` holds
* the packs. Their name holds their checksum, so a pack never changes and one
  that is there already is not uploaded again;
* ``app-files.json.gz``, which names the packs and says where each file lies. It
  is replaced last, after the new packs were read back as an app reads them.

The website stays complete: released apps and TiviMate read it, and a newer app
falls back to it. docs/APP_RELEASE_FILES.md describes the form for app authors.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import gzip
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zlib

RELEASE = "app-files"
POINTER = "app-files.json.gz"
NEXT_POINTER = "next-app-files.json.gz"
SCHEMA_VERSION = 1
DIRECTORIES = ("EPG", "skytvplayer")
# 69 MB that no app reads, which a website from before 27 December 2026 may still hold, and the short lists of titles:
# only the web apps read those, and a browser may not fetch anything from a release.
LEFT_OUT = re.compile(r"EPG/server_[0-9]+_epg_v2\.json\.gz|skytvplayer/title-lists/.+")
OF_A_SERVER = re.compile(r"(EPG/|skytvplayer/(?:library/)?)(server_[0-9]+)_")
NAMED_BY_CONTENT = re.compile(r"\.([0-9a-f]{16})\.json(?:\.gz)?$")
PACK_NAME = re.compile(r"[a-z0-9_]+\.[0-9a-f]{16}\.pack")
MAX_PACK_BYTES = 2_000_000_000  # GitHub takes files under 2 GiB.
MAX_POINTER_BYTES = 256 * 1024  # An app reads it at each start.
MAX_LIST_BYTES = 1024 * 1024
KEPT = timedelta(hours=24)  # How long an app may still read a pack that was replaced.
BEHIND = timedelta(hours=3)  # The release follows a publish of the website within minutes.
PUBLISHERS = {".github/workflows/main.yml", ".github/workflows/vod.yml"}
SITE_ARTIFACT = re.compile(r"github-pages-[0-9]+")
NOTES = """The SKYtv app gets its TV guide, movies and shows from here. There is nothing to install or to open.

The files are replaced after each update of the guide. See docs/APP_RELEASE_FILES.md."""


class ReleaseError(ValueError):
    pass


def _json(value) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _unpacked(data: bytes, what: str) -> bytes:
    try:
        return gzip.decompress(data)
    except (OSError, EOFError, zlib.error) as error:
        raise ReleaseError(f"{what} came damaged.") from error


def _checksum(file: Path) -> str:
    with file.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _time(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _moment(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


# Packs

def pack_of(path: str) -> str:
    match = OF_A_SERVER.match(path)
    if match is None:
        return "common"
    return f"{match[2]}_{'live' if match[1] == 'EPG/' else 'titles'}"


def holds(pack: str) -> list[str]:
    """How the paths in a pack begin. Of two that fit, an app takes the longer one."""
    if pack == "common":
        return ["EPG/", "skytvplayer/"]
    server, kind = pack.rsplit("_", 1)
    return [f"EPG/{server}_"] if kind == "live" else [f"skytvplayer/{server}_", f"skytvplayer/library/{server}_"]


def files_of(site: Path) -> dict[str, list[str]]:
    """Every file of the website that an app may ask for, by pack."""
    packs: dict[str, list[str]] = {}
    for directory in DIRECTORIES:
        for file in sorted((site / directory).rglob("*")):
            if file.is_symlink() or not (file.is_file() or file.is_dir()):
                raise ReleaseError("The website holds something that is not a file.")
            path = file.relative_to(site).as_posix()
            if file.is_file() and not LEFT_OUT.fullmatch(path):
                packs.setdefault(pack_of(path), []).append(path)
    if "common" not in packs or "skytvplayer/index.json" not in packs["common"]:
        raise ReleaseError("The website has no index for the apps.")
    return packs


def write_pack(site: Path, paths: list[str], target: Path, *, list_inside: bool, older: dict[str, bytes]) -> dict:
    """Write the files back to back, the older ones last, and return where they lie.

    A file whose name ends in .gz is stored as it is, any other one gzip-compressed. Its row is its path, its stored
    length and, unless its name holds its checksum, the start of the SHA-256 of the file as it is on the website.
    """
    rows = []
    with target.open("wb") as output:
        for path in [*paths, *older]:
            data = older[path] if path in older else (site / path).read_bytes()
            checksum = hashlib.sha256(data).hexdigest()[:16]
            named = NAMED_BY_CONTENT.search(path)
            if named and named[1] != checksum:
                raise ReleaseError(f"{path} does not hold what its name says.")
            stored = data if path.endswith(".gz") else gzip.compress(data, mtime=0)
            output.write(stored)
            rows.append([path, len(stored)] if named else [path, len(stored), checksum])
        where = {"files": rows}
        if list_inside:
            packed = gzip.compress(_json(where), mtime=0)
            if len(packed) > MAX_LIST_BYTES:
                raise ReleaseError("The list of a pack is longer than the apps accept.")
            where = {"list": {"offset": output.tell(), "bytes": len(packed)}}
            output.write(packed)
        size = output.tell()
    if size > MAX_PACK_BYTES:
        raise ReleaseError("A pack is larger than GitHub accepts.")
    return {"bytes": size, "sha256": _checksum(target), **where, **({"older": len(older)} if older else {})}


def build(site: Path, output: Path, *, address: str, built_at: str, source: dict, online: Online | None = None) -> dict:
    """Write all packs of the website and return the pointer that names them."""
    output.mkdir(parents=True)
    packs = []
    for pack, paths in sorted(files_of(site).items()):
        titles = pack.endswith("_titles")
        same, older = online.titles(pack, paths) if titles and online else (None, {})
        if same is not None:
            packs.append(same)
            continue
        # The lists of the small packs stand in the pointer, so an app has them with its first request.
        part = write_pack(site, paths, output / pack, list_inside=titles, older=older)
        name = f"{pack}.{part['sha256'][:16]}.pack"
        (output / pack).rename(output / name)
        packs.append({"holds": holds(pack), "url": f"{address}/{name}", **part})
    return {"schemaVersion": SCHEMA_VERSION, "siteBuiltAt": built_at, "source": source, "packs": packs, "kept": []}


def name_of(pack: dict) -> str:
    return pack["url"].rsplit("/", 1)[1]


def keep(pointer: dict, before: dict | None, now: datetime) -> None:
    """Note the packs of the pointer before, which apps may be reading, and until when they stay."""
    names = {name_of(pack) for pack in pointer["packs"]}
    kept = {}
    if before is not None:
        kept = {row["name"]: row["until"] for row in before["kept"] if _moment(row["until"]) > now}
        kept |= {name_of(pack): _time(now + KEPT) for pack in before["packs"]}
    pointer["kept"] = [{"name": name, "until": until} for name, until in sorted(kept.items()) if name not in names]


def read_pointer(data: bytes) -> dict:
    try:
        pointer = json.loads(_unpacked(data, "It"))
        if pointer["schemaVersion"] != SCHEMA_VERSION or not isinstance(pointer["source"]["artifactId"], int):
            raise ValueError
        _moment(pointer["siteBuiltAt"])
        for pack in pointer["packs"]:
            if not PACK_NAME.fullmatch(name_of(pack)) or ("files" in pack) == ("list" in pack):
                raise ValueError
            if not isinstance(pack.get("older", 0), int):
                raise ValueError
        for row in pointer["kept"]:
            _moment(row["until"])
        return pointer
    except (ValueError, KeyError, TypeError) as error:
        raise ReleaseError("The list of the packs is not in the form the apps know.") from error


# Reading as an app does

class Reader:
    """Read files through the public address, by the same rules as an app and without any sign-in."""

    def __init__(self, open_address=None):
        self.open_address = open_address or self._open

    @staticmethod
    def _open(url: str, headers: dict) -> tuple[int, dict, bytes]:
        for attempt in range(4):
            try:
                with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as response:
                    return response.status, dict(response.headers.items()), response.read()
            except urllib.error.HTTPError as error:
                problem = f"{url} answered {error.code}."
            except OSError as error:
                problem = f"{url} could not be read ({type(error).__name__})."
            if attempt < 3:  # A new file can take a moment to appear at its address.
                time.sleep(5 * (attempt + 1))
        raise ReleaseError(problem)

    def whole(self, url: str) -> bytes:
        status, _headers, data = self.open_address(url, {})
        if status != 200:
            raise ReleaseError(f"{url} answered {status}.")
        return data

    def part(self, pack: dict, offset: int, length: int) -> bytes:
        end = offset + length - 1
        status, headers, data = self.open_address(pack["url"], {"Range": f"bytes={offset}-{end}"})
        said = {name.lower(): value for name, value in headers.items()}.get("content-range")
        if status != 206 or said != f"bytes {offset}-{end}/{pack['bytes']}" or len(data) != length:
            raise ReleaseError(f"{name_of(pack)} does not give the part that was asked for.")
        return data

    def places(self, pack: dict) -> dict[str, tuple]:
        """Path to offset, stored length and checksum."""
        rows, end = pack.get("files"), pack["bytes"]
        if rows is None:
            end = pack["list"]["offset"]
            data = self.part(pack, end, pack["list"]["bytes"])
            rows = json.loads(_unpacked(data, f"The list of {name_of(pack)}"))["files"]
        places, offset = {}, 0
        for path, length, *checksum in rows:
            named = NAMED_BY_CONTENT.search(path)
            fits = path.startswith(tuple(pack["holds"])) and path not in places and length > 0
            if not fits or bool(named) == bool(checksum):
                raise ReleaseError(f"The list of {name_of(pack)} is damaged.")
            places[path] = (offset, length, named[1] if named else checksum[0])
            offset += length
        if offset != end:
            raise ReleaseError(f"The list of {name_of(pack)} does not fit its pack.")
        return places

    def file(self, pack: dict, path: str, place: tuple) -> bytes:
        offset, length, checksum = place
        data = self.part(pack, offset, length)
        if not path.endswith(".gz"):
            data = _unpacked(data, path)
        if hashlib.sha256(data).hexdigest()[:16] != checksum:
            raise ReleaseError(f"{path} came with other content than it should have.")
        return data


class Online:
    """The packs of movies and shows that are online, for the files of the publish before.

    Each publish of these lists gives most of their files new names. An app asks for an index only every half hour, so
    until then it looks for files by their old names, and the website doesn't always have room for them. A new pack
    therefore takes along what the pack before had from its own website, and drops what that one had taken along itself.
    """

    def __init__(self, github, reader: Reader, pointer: dict | None, assets: dict[str, dict]):
        self.github, self.reader, self.packs = github, reader, {}
        for pack in pointer["packs"] if pointer else ():
            asset = assets.get(name_of(pack))
            if asset is not None and asset["state"] == "uploaded" and asset["size"] == pack["bytes"]:
                self.packs[name_of(pack).split(".")[0]] = pack, asset

    def titles(self, name: str, paths: list[str]) -> tuple[dict | None, dict[str, bytes]]:
        """The pack itself if it was made from the same files, and otherwise the files that the website no longer has."""
        if name not in self.packs:
            return None, {}
        pack, asset = self.packs[name]
        try:
            places = self.reader.places(pack)
            own = list(places)[:len(places) - pack.get("older", 0)]
            # A name that holds the checksum of its file stands for its content.
            if set(own) == set(paths) and all(map(NAMED_BY_CONTENT.search, paths)):
                return pack, {}
            data = self.github.read(asset)
            if hashlib.sha256(data).hexdigest() != pack["sha256"]:
                raise ReleaseError(f"{name_of(pack)} came damaged.")
            older = {}
            for path in sorted(set(own) - set(paths)):
                if NAMED_BY_CONTENT.search(path):
                    offset, length, _ = places[path]
                    stored = data[offset:offset + length]
                    older[path] = stored if path.endswith(".gz") else _unpacked(stored, path)
            return None, older
        except (ValueError, KeyError, TypeError, OSError) as error:
            print(f"::warning::{name} goes without the files of the publish before: {error}")
            return None, {}


def check(pointer: dict, reader: Reader, *, samples: int = 6, site: Path | None = None) -> int:
    """Read every list and some files of every pack: the first, the last, the largest and others by chance."""
    count = 0
    for pack in pointer["packs"]:
        places = reader.places(pack)
        paths = list(places)
        older = set(paths[len(paths) - pack.get("older", 0):])
        chosen = {paths[0], paths[-1], max(paths, key=lambda path: places[path][1])}
        chosen |= set(random.sample(paths, min(samples, len(paths))))
        for path in sorted(chosen):
            data = reader.file(pack, path, places[path])
            if site is not None and path not in older and data != (site / path).read_bytes():
                raise ReleaseError(f"{path} is not the file of the website.")
        count += len(places)
    return count


def check_online(pointer_address: str, website: str, *, now: datetime, reader: Reader) -> str:
    """What the health check asks: is the release whole, and is it as new as the website?"""
    pointer = read_pointer(reader.whole(pointer_address))
    count = check(pointer, reader)
    index = "skytvplayer/index.json"
    pack = next((pack for pack in pointer["packs"] if any(row[0] == index for row in pack.get("files", []))), None)
    status, headers, data = reader.open_address(f"{website.rstrip('/')}/{index}", {})
    if status != 200 or pack is None:
        raise ReleaseError("There is no index for the apps.")
    if data != reader.file(pack, index, reader.places(pack)[index]):
        changed = parsedate_to_datetime({name.lower(): value for name, value in headers.items()}["last-modified"])
        if now - changed > BEHIND:
            raise ReleaseError(f"The website changed at {_time(changed)}, the release still holds the files of "
                               f"{pointer['siteBuiltAt']}. See the runs of app-release.yml.")
    return f"{count} files in {len(pointer['packs'])} packs, made from the website of {pointer['siteBuiltAt']}."


# GitHub

class GitHub:
    """The release and the finished websites of this repository, through GitHub's API."""

    def __init__(self):
        from component_artifacts import GitHubArtifacts
        self.artifacts = GitHubArtifacts()
        self.session, self.base = self.artifacts.session, self.artifacts.base
        self.repository = os.environ["GITHUB_REPOSITORY"]
        self.address = f"https://github.com/{self.repository}/releases/download/{RELEASE}"
        self.release = None

    def _call(self, method: str, url: str, expected: int, *, tries: int = 4, **options):
        for attempt in range(tries):
            response = self.session.request(method, url, timeout=(20, 900), **options)
            if response.status_code == expected:
                return response
            if attempt < tries - 1:
                time.sleep(10 * (attempt + 1))
        raise ReleaseError(f"GitHub answered {response.status_code} to {method} {url.split('?')[0]}.")

    def open_release(self) -> None:
        response = self.session.get(f"{self.base}/releases/tags/{RELEASE}", timeout=(20, 90))
        if response.status_code == 404:
            response = self._call("POST", f"{self.base}/releases", 201, json={
                "tag_name": RELEASE, "target_commitish": os.environ["GITHUB_SHA"], "name": "Files for the SKYtv app",
                "body": NOTES, "make_latest": "false"})
        elif response.status_code != 200:
            raise ReleaseError(f"GitHub answered {response.status_code} to the question for the release.")
        self.release = response.json()

    def assets(self) -> dict[str, dict]:
        found, address = {}, f"{self.base}/releases/{self.release['id']}/assets?per_page=100"
        for page in range(1, 12):
            rows = self._call("GET", f"{address}&page={page}", 200).json()
            found |= {row["name"]: row for row in rows}
            if len(rows) < 100:
                return found
        raise ReleaseError("The release holds more files than GitHub allows.")

    def read(self, asset: dict) -> bytes:
        return self._call("GET", asset["url"], 200, headers={"Accept": "application/octet-stream"}).content

    def upload(self, file: Path, name: str) -> dict:
        address = self.release["upload_url"].split("{")[0]
        expected = "sha256:" + _checksum(file)
        for attempt in range(3):
            left = self.assets().get(name)  # GitHub keeps what an upload that broke off has left.
            if left is not None:
                self.delete(left)
            try:
                with file.open("rb") as handle:
                    asset = self._call("POST", f"{address}?name={name}", 201, tries=1, data=handle,
                                       headers={"Content-Type": "application/octet-stream"}).json()
                for _ in range(10):
                    if asset.get("digest"):
                        break
                    time.sleep(3)
                    asset = self._call("GET", asset["url"], 200).json()
                if asset["state"] == "uploaded" and asset.get("digest") == expected:
                    return asset
                problem = f"GitHub reports {asset['state']} and {asset.get('digest')} instead of {expected}."
            except (ReleaseError, OSError) as error:  # requests reports a broken connection as an OSError.
                problem = str(error)
            print(f"Upload of {name}, try {attempt + 1}: {problem}")
            time.sleep(20 * (attempt + 1))
        raise ReleaseError(f"{name} could not be uploaded.")

    def rename(self, asset: dict, name: str) -> None:
        self._call("PATCH", asset["url"], 200, tries=6, json={"name": name})

    def delete(self, asset: dict) -> None:
        self._call("DELETE", asset["url"], 204)

    def newest_site(self) -> dict | None:
        """The website that was published last, as the publishing run left it behind for a day."""
        rows, address = [], f"{self.base}/actions/artifacts?per_page=100"
        for page in range(1, 4):
            found = self._call("GET", f"{address}&page={page}", 200).json()["artifacts"]
            rows += [row for row in found if SITE_ARTIFACT.fullmatch(row["name"]) and not row["expired"]]
            if len(found) < 100:
                break
        for row in sorted(rows, key=lambda row: (row["created_at"], row["id"]), reverse=True):
            run = self._call("GET", f"{self.base}/actions/runs/{row['workflow_run']['id']}", 200).json()
            if run["conclusion"] == "success" and run["head_branch"] == "main" and run["path"] in PUBLISHERS:
                return row
        return None

    def wait_for(self, run: int) -> None:
        """A refresh that asks for this ends a few seconds later. Before that newest_site() passes its website over."""
        for _ in range(30):
            if self._call("GET", f"{self.base}/actions/runs/{run}", 200).json()["status"] == "completed":
                return
            time.sleep(10)
        print(f"::warning::Run {run} was still going after five minutes.")

    def fetch_site(self, artifact: dict, destination: Path) -> None:
        import component_artifacts
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            root = Path(temporary)
            self.artifacts.download(artifact, root / "site.zip")
            component_artifacts.extract_zip(root / "site.zip", root / "archive")
            (root / "site.zip").unlink()
            component_artifacts.extract_pages(root / "archive/artifact.tar", destination)


def _appeared(reader: Reader, address: str, data: bytes) -> bool:
    try:
        return reader.whole(address) == data
    except ReleaseError:
        return False


def publish(github, work: Path, *, now: datetime, reader: Reader, wait=time.sleep) -> str:
    """Bring the release up to the newest website. The pointer that the apps read is replaced last."""
    artifact = github.newest_site()
    if artifact is None:
        return "No finished website of the last day was found. The release stays as it is."
    github.open_release()
    assets = github.assets()
    before = None
    if POINTER in assets:
        try:
            before = read_pointer(github.read(assets[POINTER]))
        except ReleaseError as error:
            print(f"The pointer that is online is not used: {error}")
    if before is not None and before["source"]["artifactId"] == artifact["id"]:
        return f"The release already holds the website of {before['siteBuiltAt']}."

    github.fetch_site(artifact, work / "site")
    pointer = build(work / "site", work / "packs", address=github.address, built_at=artifact["created_at"],
                    source={"artifactId": artifact["id"], "runId": artifact["workflow_run"]["id"]},
                    online=Online(github, reader, before, assets))
    keep(pointer, before, now)
    sent = 0
    for pack in pointer["packs"]:
        name, there = name_of(pack), assets.get(name_of(pack))
        if there is None or there["state"] != "uploaded" or there["size"] != pack["bytes"]:
            github.upload(work / "packs" / name, name)
            sent += pack["bytes"]
    data = gzip.compress(_json(pointer), mtime=0)
    if len(data) > MAX_POINTER_BYTES:
        raise ReleaseError("The list of the packs is longer than the apps accept.")
    (work / NEXT_POINTER).write_bytes(data)
    following = github.upload(work / NEXT_POINTER, NEXT_POINTER)
    count = check(read_pointer(data), reader, site=work / "site")

    # An app that asks between these two calls finds no pointer and reads the website this once.
    if POINTER in assets:
        github.delete(assets[POINTER])
    github.rename(following, POINTER)
    if not any(_appeared(reader, f"{github.address}/{POINTER}", data) or wait(10) for _ in range(30)):
        raise ReleaseError("The new pointer did not appear at its public address.")

    stay = {POINTER, *(name_of(pack) for pack in pointer["packs"]), *(row["name"] for row in pointer["kept"])}
    gone = [asset for name, asset in github.assets().items() if name not in stay]
    for asset in gone:
        github.delete(asset)
    older = sum(pack.get("older", 0) for pack in pointer["packs"])
    return (f"The release holds {count - older} files of the website of {pointer['siteBuiltAt']} and {older} of the "
            f"publish before in {len(pointer['packs'])} packs. {sent / 1e6:.0f} MB were new, {len(gone)} old files were "
            "removed.")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    release = commands.add_parser("publish", help="bring the release up to the newest website")
    release.add_argument("--work", type=Path, required=True, help="an empty or new directory with 4 GB of room")
    release.add_argument("--after", type=int, help="the run that asked for this and is about to end")
    health = commands.add_parser("check", help="read the release as an app does and compare it with the website")
    health.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    health.add_argument("--website", required=True)
    arguments = parser.parse_args(argv)
    now = datetime.now(timezone.utc)
    try:
        if arguments.command == "publish":
            arguments.work.mkdir(parents=True, exist_ok=True)
            github = GitHub()
            if arguments.after:
                github.wait_for(arguments.after)
            print(publish(github, arguments.work, now=now, reader=Reader()))
        else:
            address = f"https://github.com/{arguments.repository}/releases/download/{RELEASE}/{POINTER}"
            print(check_online(address, arguments.website, now=now, reader=Reader()))
    except (ReleaseError, ValueError, OSError) as error:
        print(f"::error::{error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
