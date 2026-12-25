"""A refresh that a provider turns away moves to another machine at once."""
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import requests

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "scripts"), str(ROOT / "tests")]
import provider_access  # noqa: E402
from test_live_workflow_inventory_mode import find_bash  # noqa: E402

WORKFLOW = (ROOT / ".github" / "workflows" / "main.yml").read_text(encoding="utf-8")
CHECK, MOVE = "See whether every provider lets this machine in", "Move the refresh to another machine"
CATEGORIES = [{"category_id": "1", "category_name": "Sports"}]


class Answer:
    headers: dict[str, str] = {}

    def __init__(self, status_code, payload):
        self.status_code, self.content = status_code, json.dumps(payload).encode()

    def close(self):
        pass


class Providers(requests.Session):
    """Answers for each provider's address; an exception stands for no answer."""

    def __init__(self, answers):
        super().__init__()
        self.answers, self.asked = answers, []

    def get(self, url, *, params, **_):
        self.asked.append(params["action"])
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return Answer(*answer)


class ProviderAccessTests(unittest.TestCase):
    def ask(self, *answers):
        """Run the script against one answer per provider."""
        addresses = [f"https://panel{number}.example/player_api.php" for number in (1, 2, 3)]
        session = Providers(dict(zip(addresses, answers)))
        env = {"ALLOW_INSECURE_PANEL_HTTP": "false"}
        for number in (1, 2, 3):
            env |= {f"SERVER_{number}_BASE_URL": f"https://panel{number}.example",
                    f"SERVER_{number}_USERNAME": "private-user", f"SERVER_{number}_PASSWORD": "private-word"}
        log = io.StringIO()
        with tempfile.TemporaryDirectory() as directory, contextlib.redirect_stdout(log), \
                mock.patch.object(provider_access.requests, "Session", return_value=session), \
                mock.patch.object(provider_access.inventory.time, "sleep"):
            output = Path(directory) / "output"
            with mock.patch.dict(os.environ, env | {"GITHUB_OUTPUT": str(output)}):
                self.assertEqual(provider_access.main(), 0)
            written = output.read_text(encoding="utf-8")
        for private in ("panel", "private-user", "private-word"):
            self.assertNotIn(private, log.getvalue())
        return written, log.getvalue(), session

    def test_every_provider_lets_the_machine_in(self):
        # A list in a wrapper and one with a number twice are lists too.
        written, log, session = self.ask((200, CATEGORIES), (200, {"categories": CATEGORIES}), (200, CATEGORIES * 2))
        self.assertEqual(written, "refused=\n")
        self.assertEqual(log.count("lets this machine in"), 3)
        self.assertEqual(session.asked, [provider_access.QUESTION] * 3)

    def test_a_refusal_an_unaccepted_login_and_silence_all_count(self):
        written, log, _ = self.ask(
            (403, {}), (200, {"user_info": {"auth": 0}}), requests.ConnectionError("https://panel3.example"))
        self.assertEqual(written, "refused=server_1,server_2,server_3\n")
        self.assertIn("server_1: turns this machine away (HTTP 403).", log)
        self.assertIn("server_2: turns this machine away (HTTP 200 without the list).", log)
        self.assertIn("server_3: turns this machine away (no answer).", log)

    def test_a_provider_that_is_not_set_up_is_no_reason_to_move(self):
        with mock.patch.object(provider_access.inventory, "load_server_configs",
                               side_effect=provider_access.inventory.SyncError("missing")):
            self.assertEqual(self.ask()[0], "refused=\n")


def step(name):
    found = [part for part in re.split(r"(?m)^      - name: ", WORKFLOW) if part.startswith(name + "\n")]
    if len(found) != 1:
        raise AssertionError(f"Expected one step named {name!r}.")
    return found[0]


class MoveStepTests(unittest.TestCase):
    def run_step(self, moves, *, failing=""):
        bash = find_bash()
        if bash is None:
            self.skipTest("A native Bash shell is required; Linux CI executes these tests.")
        script = textwrap.dedent(step(MOVE).split("        run: |\n", 1)[1])
        fake = 'gh() { printf "%s\\n" "$*" >> calls; [[ -z "$FAILING" || "$*" != *"$FAILING"* ]]; }\nsleep() { :; }\n'
        with tempfile.TemporaryDirectory() as directory:
            env = {**os.environ, "GITHUB_REPOSITORY": "owner/guide", "GITHUB_RUN_ID": "42", "MOVES": moves,
                   "SAME_MODE": "existing-mappings", "REFUSED": "server_2", "FAILING": failing}
            result = subprocess.run([bash, "--noprofile", "--norc", "-c", fake + script], cwd=directory, env=env,
                                    capture_output=True, text=True, encoding="utf-8", timeout=20)
            return result.returncode, (Path(directory) / "calls").read_text(encoding="utf-8").splitlines()

    def test_the_new_refresh_is_asked_for_before_this_one_stops(self):
        code, calls = self.run_step("1")
        self.assertEqual(code, 0)
        self.assertEqual(calls, [
            "api -X POST repos/owner/guide/actions/workflows/main.yml/dispatches -f ref=main "
            "-f inputs[inventory_mode]=existing-mappings -f inputs[moves]=2",
            "api -X POST repos/owner/guide/actions/runs/42/cancel"])

    def test_a_refresh_that_nothing_replaces_goes_on(self):
        code, calls = self.run_step("0", failing="dispatches")
        self.assertNotEqual(code, 0)
        self.assertEqual(len(calls), 1, "The refresh must not cancel itself when no other one was started.")
        for name in (CHECK, MOVE):
            self.assertIn("\n        continue-on-error: true\n", step(name))

    def test_a_refresh_moves_twice_at_most_and_before_any_work(self):
        self.assertIn("\n        if: ${{ steps.providers.outputs.refused != '' && (inputs.moves || '0') < 2 }}\n", step(MOVE))
        self.assertIn("\n        id: providers\n", step(CHECK))
        places = [WORKFLOW.index(f"- name: {name}\n") for name in (CHECK, MOVE, "Run regression tests")]
        self.assertEqual(places, sorted(places))


if __name__ == "__main__":
    unittest.main()
