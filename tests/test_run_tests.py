"""scripts/run_tests.py says what each test file says, and stops the build when one fails."""
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "run_tests.py"
GOOD = "import unittest\nclass Good(unittest.TestCase):\n    def test_one(self): pass\n    def test_two(self): pass\n"
BAD = "import unittest\nclass Bad(unittest.TestCase):\n    def test_one(self): self.assertEqual(1, 2)\n    def test_two(self): pass\n"


class RunTestsTests(unittest.TestCase):
    def run_with(self, **files):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "scripts").mkdir()
            (Path(folder) / "tests").mkdir()
            shutil.copy(RUNNER, Path(folder) / "scripts")
            for name, text in files.items():
                (Path(folder) / "tests" / f"{name}.py").write_text(text)
            run = subprocess.run([sys.executable, str(Path(folder) / "scripts" / "run_tests.py")],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        return run.returncode, run.stdout

    def test_all_files_that_pass(self):
        code, said = self.run_with(test_a=GOOD, test_b=GOOD.replace("unittest\n", "unittest, tests.test_a\n", 1), helper=BAD)
        self.assertEqual(0, code, said)
        self.assertIn("4 tests in 2 files", said)
        self.assertIn("test_two (test_a.Good.test_two) ... ok", said)

    def test_one_failure_is_enough_and_is_named(self):
        code, said = self.run_with(test_a=GOOD, test_b=BAD, test_c=GOOD)
        self.assertEqual(1, code)
        self.assertIn("6 tests in 3 files", said)
        self.assertIn("AssertionError: 1 != 2", said)
        self.assertTrue(said.endswith("Failed: test_b.py\n"), said)

    def test_a_file_that_cannot_be_read_or_ends_its_process_is_a_failure(self):
        self.assertEqual(1, self.run_with(test_a=GOOD, test_b="import no_such_module\n")[0])
        self.assertEqual(1, self.run_with(test_a="import os\nos._exit(0)\n")[0])

    def test_no_tests_at_all_is_a_failure(self):
        self.assertEqual(1, self.run_with(test_a="")[0])


if __name__ == "__main__":
    unittest.main()
