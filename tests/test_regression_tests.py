"""The live and the title build run the tests only for files that haven't passed them yet."""
from __future__ import annotations

import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RegressionTestsTests(unittest.TestCase):
    def run_with(self, github: str) -> tuple[int, str, list[str]]:
        """The exit code, the output and the calls, where GitHub's command does this and the tests end with 3."""
        with tempfile.TemporaryDirectory() as folder:
            for name, does in (("gh", github), ("python", "exit 3")):
                command = Path(folder) / name
                command.write_text(f'#!/usr/bin/env bash\necho "{name} $*" >> "{folder}/calls"\n{does}\n', encoding="utf-8")
                command.chmod(0o755)
            run = subprocess.run(
                ["bash", str(ROOT / "scripts" / "regression_tests.sh")], capture_output=True, text=True,
                env={"PATH": f"{folder}{os.pathsep}{os.environ['PATH']}", "GITHUB_REPOSITORY": "owner/guide", "GITHUB_SHA": "abc123"})
            return run.returncode, run.stdout, (Path(folder) / "calls").read_text(encoding="utf-8").splitlines()

    def test_files_that_passed_on_main_are_not_tested_again(self):
        code, told, calls = self.run_with("echo 1")
        self.assertEqual(0, code)
        self.assertIn("passed the tests already", told)
        self.assertEqual(
            ["gh api repos/owner/guide/actions/workflows/ci.yml/runs?head_sha=abc123&event=push&status=success --jq .total_count"],
            calls)

    def test_all_others_are(self):
        for github in ("echo 0", "echo; exit 1", "echo Not Found; exit 1", "true"):
            with self.subTest(github=github):
                code, _, calls = self.run_with(github)
                self.assertEqual((3, "python scripts/run_tests.py"), (code, calls[-1]))

    def test_both_builds_ask(self):
        for name in ("main.yml", "vod.yml"):
            with self.subTest(workflow=name):
                workflow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
                step = workflow.split("      - name: Run regression tests\n", 1)[1].split("\n      - ", 1)[0]
                self.assertIn("GH_TOKEN: ${{ github.token }}", step)
                self.assertIn("run: bash scripts/regression_tests.sh", step)
                self.assertIn("  actions: ", workflow.split("steps:", 1)[0])


if __name__ == "__main__":
    unittest.main()
