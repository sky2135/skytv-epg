#!/usr/bin/env python3
"""All tests that ``python -m unittest discover -s tests -v`` finds, on all processors at the same time.

One after the other they take two and a half to three minutes of each pull request, guide update and title build. A test
file stays whole in one process, because its tests may share something. A process that is done takes the next file.
"""
from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests"


def prepare(folder: str) -> None:
    """Everything a process prints goes into a file of its own, so the lines of two tests don't mix."""
    log = os.open(Path(folder) / f"{os.getpid()}.log", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
    for stream in (sys.stdout, sys.stderr):
        stream.flush()
        os.dup2(log, stream.fileno())
    sys.path[0] = str(ROOT)  # As with "python -m unittest": this file's folder is no place for modules.
    os.chdir(ROOT)


def run_file(name: str) -> tuple[str, int, bool, float]:
    began = time.monotonic()
    result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.discover(str(TESTS), pattern=name))
    sys.stdout.flush()
    return name, result.testsRun, result.wasSuccessful(), time.monotonic() - began


def main() -> int:
    began = time.monotonic()
    names = [path.name for path in sorted(TESTS.glob("test*.py"), key=lambda path: (-path.stat().st_size, path.name))]
    with tempfile.TemporaryDirectory() as folder:
        with ProcessPoolExecutor(initializer=prepare, initargs=(folder,)) as pool:
            answers = [pool.submit(run_file, name) for name in names]
            done = [answer.result() if answer.exception() is None else (name, 0, False, 0.0)
                    for name, answer in zip(names, answers)]
        for log in sorted(Path(folder).glob("*.log")):
            sys.stdout.write(log.read_text(encoding="utf-8", errors="replace"))
    failed = [name for name, _, passed, _ in done if not passed]
    longest = max(done, key=lambda row: row[3])
    print(f"{sum(count for _, count, _, _ in done)} tests in {len(done)} files, {time.monotonic() - began:.0f} seconds. "
          f"{longest[0]} took {longest[3]:.0f} of them.")
    print("Failed: " + ", ".join(failed) if failed else "All passed.")
    return 1 if failed or not any(count for _, count, _, _ in done) else 0


if __name__ == "__main__":
    sys.exit(main())
