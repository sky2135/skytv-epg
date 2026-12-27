"""The checks before a publish run side by side, and find exactly what they found one after the other."""
from __future__ import annotations

import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import traceback
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for directory in (ROOT / "scripts", ROOT / "tests"):
    if str(directory) not in sys.path:
        sys.path.insert(0, str(directory))

import app_catalog_closure as closure  # noqa: E402
import build_skytvplayer_catalog as catalog  # noqa: E402
import build_vod_catalogs as vod  # noqa: E402
import library_files as library  # noqa: E402
from side_by_side import side_by_side  # noqa: E402
import test_app_catalog_closure  # noqa: E402
import test_library_files  # noqa: E402
from test_skytvplayer_catalog import NOW, FakeTmdbClient, app_source  # noqa: E402

SERVERS = ("server_1", "server_2", "server_3")


def worker(part: int) -> tuple[int, int]:
    if part < 0:
        raise ValueError(f"part {part}")
    return part * part, os.getpid()


def error_of(work, *arguments, **options) -> Exception:
    """The error itself: ``assertRaises`` takes away where it happened."""
    try:
        work(*arguments, **options)
    except Exception as error:
        return error
    raise AssertionError("no error")


class SideBySideTests(unittest.TestCase):
    def test_the_answers_keep_the_order_of_the_parts(self):
        answers = side_by_side(worker, list(range(20)))
        self.assertEqual([n * n for n in range(20)], [answer for answer, _process in answers])
        self.assertNotIn(os.getpid(), {process for _answer, process in answers})

    def test_little_work_starts_no_process(self):
        self.assertEqual([(4, os.getpid())] * 2, side_by_side(worker, [2, 2], worth_it=False))
        self.assertEqual([(4, os.getpid())], side_by_side(worker, [2]))
        self.assertEqual([], side_by_side(worker, []))

    def test_an_error_is_the_one_of_plain_work_and_names_its_place(self):
        error = error_of(side_by_side, worker, [1, 2, -3, 4])
        self.assertEqual((ValueError, "part -3"), (type(error), str(error)))
        self.assertEqual("worker", traceback.extract_tb(error.__traceback__)[-1].name)


class CatalogueChecksTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.app = Path(temporary.name) / "skytvplayer"
        catalog.build(self.app, Path(temporary.name) / "private", [(server, app_source(), None) for server in SERVERS],
                      FakeTmdbClient(), NOW)

    def test_a_fault_in_one_server_stops_the_publish(self):
        with mock.patch.object(catalog, "MANY_TITLES", 0):
            self.assertEqual({"serverCount": 3}, catalog.validate(self.app))
            index = json.loads((self.app / "index.json").read_text())
            index["servers"][1]["movieCount"] += 1
            error = error_of(catalog.validate, self.app, index=index)
        self.assertIsInstance(error, vod.CatalogBuildError)
        self.assertRegex(catalog.failure_place(error), r"build_skytvplayer_catalog\.py:\d+ _validate_server for server_2:")

    def test_a_show_is_packed_only_where_that_decides(self):
        small, large = {"title": "a" * 1000}, {"title": "a" * catalog.MAX_INLINE_EPISODE_BYTES}
        with mock.patch.object(catalog.gzip, "compress", side_effect=gzip.compress) as packing:
            self.assertTrue(catalog.fits_inline(small))
            self.assertEqual(0, packing.call_count)
            self.assertTrue(catalog.fits_inline(large))
            self.assertEqual(1, packing.call_count)
        noise = os.urandom(catalog.MAX_INLINE_EPISODE_BYTES).hex()
        self.assertTrue(catalog.fits_inline({"title": noise[:catalog.MAX_INLINE_EPISODE_BYTES]}))
        self.assertFalse(catalog.fits_inline({"title": noise}))


class LibraryChecksTests(test_library_files.LibraryFilesTests):
    """All tests of the small title files once more, with their titles compared in other processes."""

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(library, "MANY_FILES", 0)
        patch.start()
        self.addCleanup(patch.stop)


class RememberedChecksTests(test_app_catalog_closure.AppCatalogClosureTests):
    """All tests of the kept lists once more, by a command that remembers what it checked."""

    def setUp(self):
        super().setUp()
        self.checked = {}

    def collect(self, directory, *, index=None):
        return closure.collect_app_closure(directory, expected_servers=("server_1",), index=index, checked=self.checked)

    def retain(self):
        return closure.retain_app_closures(self.candidate, self.old, expected_servers=("server_1",), checked=self.checked)

    def test_equal_files_are_read_once_wherever_they_lie(self):
        first = self.collect(self.candidate)
        with mock.patch.object(catalog, "validate", side_effect=AssertionError("read again")):
            self.assertEqual(first, self.collect(self.candidate))
        copy = self.root / "copy"
        copy.mkdir()
        for path in self.candidate.iterdir():
            if path.is_file():
                (copy / path.name).write_bytes(path.read_bytes())
        with mock.patch.object(catalog, "validate", side_effect=AssertionError("read again")):
            self.assertEqual(first, self.collect(copy))
        series = self.current_index["servers"][0]["series"]["file"]
        (copy / series).write_bytes((copy / series).read_bytes() + b" ")
        with self.assertRaises(closure.ClosureError):
            self.collect(copy)
        (copy / series).unlink()
        with self.assertRaises(closure.ClosureError):
            self.collect(copy)


class SecretSearchTests(unittest.TestCase):
    def test_a_secret_is_found_in_any_of_many_files(self):
        environment = {**os.environ, "GOOGLE_SERVICE_ACCOUNT_JSON": json.dumps({"private_key": "example-key-for-this-test"}),
                       "SERVER_1_PASSWORD": "secret-password-987654321"}
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "public"
            public.mkdir()
            for number in range(60):
                (public / f"{number:02}.json.gz").write_bytes(gzip.compress(b'{"title":"nothing here"}'))

            def search():
                return subprocess.run([sys.executable, str(ROOT / "scripts/scan_public_secrets.py")], cwd=tmp,
                                      env=environment, capture_output=True, text=True)
            self.assertEqual(0, search().returncode)
            for number in (0, 31, 59):
                with self.subTest(number=number):
                    file = public / f"{number:02}.json.gz"
                    clean = file.read_bytes()
                    file.write_bytes(gzip.compress(b'{"title":"secret-password-987654321"}'))
                    found = search()
                    self.assertEqual(1, found.returncode)
                    self.assertIn(f"::error file=public/{number:02}.json.gz::", found.stdout)
                    self.assertNotIn("987654321", found.stdout + found.stderr)
                    file.write_bytes(clean)
            (public / "61.json.gz").write_bytes(b"not packed")
            self.assertEqual(1, search().returncode)


if __name__ == "__main__":
    unittest.main()
