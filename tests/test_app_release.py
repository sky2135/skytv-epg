import contextlib
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import app_release as release

NOW = datetime(2026, 12, 25, 17, 0, tzinfo=timezone.utc)
ADDRESS = "https://github.com/owner/guide/releases/download/app-files"
WEBSITE = "https://owner.github.io/guide"


def packed(value) -> bytes:
    return gzip.compress(json.dumps(value).encode(), mtime=0)


def named(name: str, data: bytes, ending="json.gz") -> tuple[str, bytes]:
    return f"{name}.{hashlib.sha256(data).hexdigest()[:16]}.{ending}", data


def website(day=1, titles=1) -> dict[str, bytes]:
    """A small website. The guide changes with the day, the titles with their own number."""
    files = dict([
        ("skytvplayer/index.json", json.dumps({"generatedAt": day, "titles": titles}).encode()),
        ("skytvplayer/show-extras/shows_007.json.gz", packed({"shows": {}})),
        ("skytvplayer/subtitles/en/index.json", b'{"files": {}}'),
        ("EPG/index.json", b'{"servers": 2}'),
        named("skytvplayer/library/server_1_movies_ab_all", packed([titles, "small title file"])),
        ("EPG/server_1_epg_v2.json.gz", packed("a file no app reads")),
        named("skytvplayer/title-lists/server_1_movies_0", packed([titles, "for the web apps"])),
    ])
    for server in ("server_1", "server_10"):
        files |= dict([
            (f"EPG/{server}_epg_manifest.json", json.dumps({"day": day, "server": server}).encode()),
            (f"EPG/{server}_epg.json.gz", packed([day, server] * 400)),
            (f"EPG/{server}_summaries/05.json.gz", packed([day, server, "what it is about"])),
            named(f"skytvplayer/{server}_movies_manifest", json.dumps([titles, server]).encode(), "json"),
            named(f"skytvplayer/{server}_movies_0001", packed([titles, server, "films"] * 300)),
        ])
    return files


class FakeGitHub:
    """The release and its public address, without a network."""
    address = ADDRESS

    def __init__(self, site=None, artifact=1):
        self.site, self.artifact = site or website(), artifact
        self.held, self.number, self.log = {}, 0, []
        self.broken = set()  # Files that come back with other bytes.

    # What app_release.GitHub offers
    def newest_site(self):
        if self.artifact is None:
            return None
        return {"id": self.artifact, "created_at": "2026-12-25T16:24:43Z", "workflow_run": {"id": 9000 + self.artifact}}

    def open_release(self):
        pass

    def assets(self):
        return {name: {"name": name, "state": "uploaded", "size": len(data)} for name, data in self.held.items()}

    def read(self, asset):
        return self.held[asset["name"]]

    def upload(self, file, name):
        self.log.append("upload " + re.sub(r"\.[0-9a-f]{16}\.", ".", name))
        self.held[name] = file.read_bytes()
        return {"name": name}

    def rename(self, asset, name):
        self.log.append(f"rename to {name}")
        self.held[name] = self.held.pop(asset["name"])

    def delete(self, asset):
        self.log.append("delete " + re.sub(r"\.[0-9a-f]{16}\.", ".", asset["name"]))
        del self.held[asset["name"]]

    def fetch_site(self, _artifact, destination):
        for path, data in self.site.items():
            (destination / path).parent.mkdir(parents=True, exist_ok=True)
            (destination / path).write_bytes(data)

    # The public addresses
    def open_address(self, url, headers):
        if url.startswith(WEBSITE + "/"):
            data = self.site[url.removeprefix(WEBSITE + "/")]
            return 200, {"Last-Modified": format_datetime(self.changed, usegmt=True)}, data
        data = self.held.get(url.removeprefix(ADDRESS + "/"))
        if data is None:
            raise release.ReleaseError("404")
        if url.rsplit("/", 1)[1] in self.broken:
            data = data[:50] + bytes(255 - byte for byte in data[50:])
        if "Range" not in headers:
            return 200, {}, data
        start, end = map(int, re.fullmatch(r"bytes=(\d+)-(\d+)", headers["Range"]).groups())
        return 206, {"Content-Range": f"bytes {start}-{end}/{len(data)}"}, data[start:end + 1]


class AppReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root, self.runs = Path(temporary.name), 0

    def publish(self, github, now=NOW):
        self.runs += 1
        work = self.root / str(self.runs)
        work.mkdir()
        github.log.clear()
        reader = release.Reader(github.open_address)
        return release.publish(github, work, now=now, reader=reader, wait=lambda _seconds: None)

    def pointer(self, github):
        return release.read_pointer(github.held[release.POINTER])

    def as_an_app(self, github, path):
        """The pack whose beginning fits best, its list, the part, and what the website would have sent."""
        reader = release.Reader(github.open_address)
        fitting = [(len(start), number) for number, pack in enumerate(self.pointer(github)["packs"])
                   for start in pack["holds"] if path.startswith(start)]
        pack = self.pointer(github)["packs"][max(fitting)[1]]
        place = reader.places(pack).get(path)
        return None if place is None else reader.file(pack, path, place)

    def test_an_app_gets_every_file_as_the_website_has_it(self):
        github = FakeGitHub()
        message = self.publish(github)
        left_out = [path for path in github.site if "_epg_v2" in path or "/title-lists/" in path]
        self.assertEqual(2, len(left_out))
        for path, data in github.site.items():
            self.assertEqual(self.as_an_app(github, path), None if path in left_out else data, path)
        self.assertIn(f"{len(github.site) - 2} files", message)
        names = sorted(re.sub(r"\.[0-9a-f]{16}\.", ".", name) for name in github.held)
        self.assertEqual(names, ["app-files.json.gz", "common.pack", "server_10_live.pack", "server_10_titles.pack",
                                 "server_1_live.pack", "server_1_titles.pack"])

    def test_plain_files_are_stored_compressed_and_others_as_they_are(self):
        github = FakeGitHub(website() | {"EPG/server_1_live_sports.json": b'{"games": []}' * 1000})
        self.publish(github)
        rows = {row[0]: row for pack in self.pointer(github)["packs"] for row in pack.get("files", [])}
        self.assertLess(rows["EPG/server_1_live_sports.json"][1], 200)
        self.assertEqual(rows["EPG/server_1_epg.json.gz"][1], len(github.site["EPG/server_1_epg.json.gz"]))
        self.assertEqual(self.as_an_app(github, "EPG/server_1_live_sports.json"), b'{"games": []}' * 1000)

    def test_only_what_changed_is_uploaded_and_the_pointer_comes_last(self):
        github = FakeGitHub()
        self.publish(github)
        github.site, github.artifact = website(day=2), 2
        self.publish(github)
        self.assertEqual(github.log, ["upload common.pack", "upload server_10_live.pack", "upload server_1_live.pack",
                                      "upload next-app-files.json.gz", "delete app-files.json.gz",
                                      "rename to app-files.json.gz"])
        self.assertEqual(self.pointer(github)["source"], {"artifactId": 2, "runId": 9002})

    def test_the_same_website_is_not_released_twice(self):
        github = FakeGitHub()
        self.publish(github)
        self.assertIn("already holds", self.publish(github))
        self.assertEqual(github.log, [])

    def test_without_a_finished_website_nothing_happens(self):
        github = FakeGitHub(artifact=None)
        self.assertIn("stays as it is", self.publish(github))
        self.assertEqual(github.held, {})

    def test_a_replaced_pack_stays_for_a_day(self):
        github = FakeGitHub()
        self.publish(github)
        first = set(github.held)
        github.site, github.artifact = website(day=2), 2
        self.publish(github, NOW + timedelta(hours=2))
        self.assertLess(first, set(github.held))
        github.site, github.artifact = website(day=3), 3
        self.publish(github, NOW + timedelta(hours=25))
        self.assertLess(first, set(github.held), "The packs of the first publish were replaced only 23 hours ago.")
        github.site, github.artifact = website(day=4), 4
        self.publish(github, NOW + timedelta(hours=27))
        gone = first - set(github.held)
        self.assertEqual({name.split(".")[0] for name in gone}, {"common", "server_1_live", "server_10_live"})
        self.assertEqual({row["name"] for row in self.pointer(github)["kept"]} | {release.POINTER} |
                         {release.name_of(pack) for pack in self.pointer(github)["packs"]}, set(github.held))

    def titles(self, github):
        """The movie and show files of the website, whose names change with their content."""
        return {path: data for path, data in github.site.items() if release.pack_of(path).endswith("_titles")}

    def test_the_titles_of_the_publish_before_stay_until_the_next_one(self):
        # The website may have no room for them, and for half an hour an app asks for files by the names in its old index.
        github = FakeGitHub()
        first = self.titles(github)
        self.publish(github)
        github.site, github.artifact = website(day=2, titles=2), 2
        second = self.titles(github)
        self.assertIn("and 5 of the publish before", self.publish(github))
        for path, data in {**first, **second}.items():
            self.assertEqual(self.as_an_app(github, path), data, path)
        # The live guide is refreshed in between. The movies and shows stay as they are, and so do the older ones.
        github.site, github.artifact = website(day=3, titles=2), 3
        self.publish(github)
        self.assertEqual([line for line in github.log if "titles" in line], [])
        for path, data in {**first, **second}.items():
            self.assertEqual(self.as_an_app(github, path), data, path)
        github.site, github.artifact = website(day=4, titles=3), 4
        self.publish(github)
        for path, data in {**second, **self.titles(github)}.items():
            self.assertEqual(self.as_an_app(github, path), data, path)
        self.assertEqual({self.as_an_app(github, path) for path in first}, {None})

    def test_only_the_titles_take_older_files_along(self):
        github = FakeGitHub(website() | dict([named("EPG/server_1_old", packed("live"))]))
        self.publish(github)
        gone = set(github.site) - set(website(day=2))
        github.site, github.artifact = website(day=2), 2
        self.publish(github)
        self.assertEqual({self.as_an_app(github, path) for path in gone}, {None})

    def test_older_files_that_cannot_be_read_do_not_stop_the_release(self):
        for problem in ("the pack is damaged", "the pack cannot be fetched"):
            with self.subTest(problem):
                github = FakeGitHub()
                self.publish(github)
                old = self.titles(github)
                online = {release.name_of(pack) for pack in self.pointer(github)["packs"]}
                read = github.read

                def reading(asset):
                    if asset["name"] in online and "titles" in asset["name"]:
                        if problem == "the pack cannot be fetched":
                            raise ConnectionError("broken off")
                        return read(asset)[:-1] + b"?"
                    return read(asset)
                github.site, github.artifact = website(day=2, titles=2), 2
                with mock.patch.object(github, "read", reading), contextlib.redirect_stdout(io.StringIO()) as said:
                    self.publish(github)
                self.assertIn("::warning::server_1_titles goes without the files of the publish before", said.getvalue())
                self.assertEqual({self.as_an_app(github, path) for path in old}, {None})
                for path, data in self.titles(github).items():
                    self.assertEqual(self.as_an_app(github, path), data, path)

    def test_a_pack_that_reads_back_wrong_leaves_the_old_pointer(self):
        github = FakeGitHub()
        self.publish(github)
        before = github.held[release.POINTER]
        github.site, github.artifact = website(day=2, titles=2), 2
        upload = github.upload

        def damaged(file, name):
            github.broken |= {name} if name.startswith("server_1_titles") else set()
            return upload(file, name)
        with mock.patch.object(github, "upload", damaged), self.assertRaises(release.ReleaseError):
            self.publish(github)
        self.assertEqual(github.held[release.POINTER], before)

    def test_leftovers_of_a_run_that_stopped_are_removed(self):
        github = FakeGitHub()
        github.held |= {release.NEXT_POINTER: b"half", "server_1_live.0123456789abcdef.pack": b"old"}
        self.publish(github)
        self.assertNotIn(release.NEXT_POINTER, github.held)
        self.assertNotIn("server_1_live.0123456789abcdef.pack", github.held)

    def test_an_unreadable_pointer_is_replaced(self):
        github = FakeGitHub()
        github.held[release.POINTER] = b"not a pointer"
        with contextlib.redirect_stdout(io.StringIO()):
            self.publish(github)
        self.assertEqual(self.as_an_app(github, "EPG/index.json"), b'{"servers": 2}')

    def test_a_file_that_is_not_what_its_name_says_stops_the_release(self):
        site = website() | {"skytvplayer/server_1_home.0123456789abcdef.json.gz": packed("another home")}
        github = FakeGitHub(site)
        with self.assertRaisesRegex(release.ReleaseError, "server_1_home"):
            self.publish(github)
        self.assertEqual(github.held, {})

    def test_a_website_without_an_index_stops_the_release(self):
        site = website()
        del site["skytvplayer/index.json"]
        with self.assertRaisesRegex(release.ReleaseError, "no index"):
            self.publish(FakeGitHub(site))

    def test_the_same_files_make_the_same_packs(self):
        pointers = []
        for folder in (self.root / "a", self.root / "b"):
            FakeGitHub().fetch_site(None, folder / "site")
            pointers.append(release.build(folder / "site", folder / "packs", address=ADDRESS,
                                          built_at="2026-12-25T16:24:43Z", source={"artifactId": 1, "runId": 2}))
        self.assertEqual(*pointers)

    def test_the_health_check_reports_a_release_that_stayed_behind(self):
        github = FakeGitHub()
        self.publish(github)
        address, reader = f"{ADDRESS}/{release.POINTER}", release.Reader(github.open_address)
        github.changed = NOW - timedelta(days=2)
        self.assertIn("5 packs", release.check_online(address, WEBSITE, now=NOW, reader=reader))
        github.site = website(day=2)
        github.changed = NOW - timedelta(hours=1)
        release.check_online(address, WEBSITE, now=NOW, reader=reader)
        github.changed = NOW - timedelta(hours=4)
        with self.assertRaisesRegex(release.ReleaseError, "app-release.yml"):
            release.check_online(address, WEBSITE, now=NOW, reader=reader)
        github.site = website()
        github.broken = {release.name_of(pack) for pack in self.pointer(github)["packs"]}
        with self.assertRaises(ValueError):
            release.check_online(address, WEBSITE, now=NOW, reader=reader)


class Answer:
    def __init__(self, status, value=None):
        self.status_code, self.value = status, value

    def json(self):
        return self.value


class GitHubTests(unittest.TestCase):
    def github(self, answer):
        """GitHub's API, answered by a function of the method, the address and the options."""
        github = release.GitHub.__new__(release.GitHub)
        github.base, github.release = "https://api", {"id": 5, "upload_url": "https://uploads/5/assets{?name,label}"}
        github.session = mock.Mock()
        github.session.request.side_effect = lambda method, url, timeout, **options: answer(method, url, options)
        self.addCleanup(mock.patch.stopall)
        mock.patch.object(release.time, "sleep").start()
        return github

    def test_the_newest_website_that_really_went_online_is_taken(self):
        def row(number, minute, name="github-pages-1", expired=False):
            return {"id": number, "name": name, "expired": expired, "created_at": f"2026-12-25T16:{minute}:00Z",
                    "workflow_run": {"id": number}}
        rows = [row(1, 10), row(2, 20), row(3, 30), row(4, 40), row(5, 50), row(6, 55, expired=True),
                row(7, 56, name="live-snapshot-7-1")]
        good = {"conclusion": "success", "head_branch": "main", "path": ".github/workflows/vod.yml"}
        runs = {1: good, 2: good, 3: good | {"path": ".github/workflows/ci.yml"}, 4: good | {"head_branch": "try"},
                5: good | {"conclusion": "failure"}}

        def answer(_method, url, _options):
            return Answer(200, {"artifacts": rows} if "artifacts" in url else runs[int(url.rsplit("/", 1)[1])])
        self.assertEqual(self.github(answer).newest_site()["id"], 2)
        rows.clear()
        self.assertIsNone(self.github(answer).newest_site())

    def test_the_release_waits_for_the_refresh_that_asked_for_it(self):
        asked, states = [], ["in_progress", "in_progress", "completed"]

        def answer(method, url, _options):
            asked.append(f"{method} {url}")
            return Answer(200, {"status": states.pop(0) if len(states) > 1 else states[0]})
        self.github(answer).wait_for(42)
        self.assertEqual(asked, ["GET https://api/actions/runs/42"] * 3)
        states[:] = ["in_progress"]
        with contextlib.redirect_stdout(io.StringIO()) as said:
            self.github(answer).wait_for(42)
        self.assertEqual(len(asked), 33)
        self.assertIn("::warning::", said.getvalue())

    def test_an_upload_that_broke_off_is_removed_and_sent_again(self):
        with tempfile.TemporaryDirectory() as temporary:
            file = Path(temporary) / "a.pack"
            file.write_bytes(b"content")
            digest = "sha256:" + hashlib.sha256(b"content").hexdigest()
            sent, held = [], []

            def answer(method, url, options):
                if method == "POST":
                    sent.append(options["data"].read())
                    if len(sent) == 1:
                        held.append({"name": "a.pack", "url": "https://api/assets/1", "state": "starter"})
                        raise ConnectionError("broken off")
                    held.append({"name": "a.pack", "url": "https://api/assets/2", "state": "uploaded", "digest": None})
                    return Answer(201, held[-1])
                if method == "DELETE":
                    held.clear()
                    return Answer(204)
                if url.endswith("/assets/2"):
                    return Answer(200, held[-1] | {"digest": digest})
                return Answer(200, list(held))
            with contextlib.redirect_stdout(io.StringIO()):
                asset = self.github(answer).upload(file, "a.pack")
        self.assertEqual((asset["url"], sent), ("https://api/assets/2", [b"content"] * 2))

    def test_the_rename_waits_until_the_old_name_is_free(self):
        answers = [Answer(422), Answer(422), Answer(200)]
        github = self.github(lambda *_: answers.pop(0))
        github.rename({"url": "https://api/assets/2"}, release.POINTER)
        self.assertEqual(answers, [])


class WorkflowTests(unittest.TestCase):
    def test_the_release_follows_both_publishers(self):
        """GitHub names them by their title: a new title would stop the release without a word."""
        folder = ROOT / ".github/workflows"
        follows = re.search(r"workflows: \[(.+)\]", (folder / "app-release.yml").read_text(encoding="utf-8"))[1]
        titles = [re.search(r"^name: (.+)$", (folder / name).read_text(encoding="utf-8"), re.M)[1]
                  for name in ("main.yml", "vod.yml")]
        self.assertEqual(json.loads(f"[{follows}]"), titles)
        self.assertEqual(release.PUBLISHERS, {".github/workflows/main.yml", ".github/workflows/vod.yml"})

    def test_a_refresh_that_github_itself_started_asks_for_the_release(self):
        """No workflow follows such a run. On 25 Dec 2026 the apps kept an older guide for 38 minutes that way."""
        folder = ROOT / ".github/workflows"
        job = (folder / "main.yml").read_text(encoding="utf-8").split("\n  release:\n")[1]
        for line in ("needs: publish", "if: github.actor == 'github-actions[bot]'", "continue-on-error: true"):
            self.assertIn(f"\n    {line}\n", job)
        self.assertIn("/workflows/app-release.yml/dispatches", job)
        self.assertIn('-f "inputs[after]=$GITHUB_RUN_ID"', job)
        copy = (folder / "app-release.yml").read_text(encoding="utf-8")
        self.assertIn("\n    inputs:\n      after:\n", copy)
        self.assertIn("AFTER: ${{ inputs.after }}", copy)
        self.assertIn('${AFTER:+--after "$AFTER"}', copy)


if __name__ == "__main__":
    unittest.main()
