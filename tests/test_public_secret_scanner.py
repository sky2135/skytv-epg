import base64
import gzip
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import quote


class PublicSecretScannerTests(unittest.TestCase):
    def test_clean_component_and_plain_or_compressed_secret_reflection(self):
        script = Path(__file__).resolve().parents[1] / "scripts/scan_public_secrets.py"
        environment = {**os.environ, "GOOGLE_SERVICE_ACCOUNT_JSON": json.dumps({
            "private_key": "example-private-key-for-scanner-test"}),
            "SERVER_1_PASSWORD": "secret-password-987654321",
            "TMDB_API_KEY": "tmdb-test-token-123456789"}
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "public"
            public.mkdir()
            file = public / "index.json"
            file.write_text('{"schemaVersion":1}')
            def run():
                return subprocess.run([sys.executable, str(script)], cwd=tmp,
                                      env=environment, capture_output=True, text=True)
            self.assertEqual(run().returncode, 0)
            file.write_text('{"title":"secret-password-987654321"}')
            rejected = run()
            self.assertNotEqual(rejected.returncode, 0)
            self.assertNotIn("secret-password-987654321", rejected.stdout + rejected.stderr)
            file.write_text('{"schemaVersion":1}')
            (public / "home.json.gz").write_bytes(gzip.compress(b'{"note":"tmdb-test-token-123456789"}'))
            self.assertNotEqual(run().returncode, 0)

    def test_every_way_a_secret_can_be_written(self):
        script = Path(__file__).resolve().parents[1] / "scripts/scan_public_secrets.py"
        key_line = "ExampleLineOfAKeyWithLettersAndDigits0123456789only"
        user, password, short = "example.viewer-7431", 'pa&ss"wo rd/9Xq', "tv1"
        environment = {
            **os.environ,
            "GOOGLE_SERVICE_ACCOUNT_JSON": json.dumps({
                "client_email": "robot@example-project.example",
                "private_key": f"first line\n{key_line}\nsecond+line/of+it\n"}),
            "SERVER_1_BASE_URL": "http://panel.example-provider.test:8080",
            "SERVER_1_USERNAME": user, "SERVER_1_PASSWORD": password,
            "SERVER_2_USERNAME": short, "SERVER_2_PASSWORD": "QwErTy-55-example",
        }
        planted = {
            "as it is": password,
            "in JSON": json.dumps({"note": password}),
            "in a link": f"http://elsewhere.test/live/{quote(user, safe='')}/{quote(password, safe='')}/7.ts",
            "in a header": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode(),
            "encoded alone": base64.b64encode(f"{user}:{password}".encode()).decode(),
            "the provider's address": "HTTP://PANEL.Example-Provider.TEST/movie",
            "a telling username": f"seen by {user}.",
            "a short username in its field": '{"username": "tv1"}',
            "a short username in XML": "<login>tv1</login>",
            "a short username given": "user_name = tv1",
            "a whole line of the key": key_line,
            "the key in JSON": json.dumps(f"{key_line}\nsecond+line/of+it\n"),
            "the robot's address": "ROBOT robot@example-project.example",
        }
        harmless = ('{"title": "TV1"}', "tv1 and its viewers", '{"username": "tv10"}', "a password of nobody",
                    key_line[:31])
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "public"
            public.mkdir()

            def found(text: str) -> bool:
                (public / "page.json").write_text(text, encoding="utf-8")
                done = subprocess.run([sys.executable, str(script)], cwd=tmp, env=environment, capture_output=True, text=True)
                self.assertIn(done.returncode, (0, 1), done.stderr)
                return done.returncode == 1

            for text in harmless:
                with self.subTest(text):
                    self.assertFalse(found(text))
            for name, text in planted.items():
                with self.subTest(name):
                    self.assertTrue(found(text))
            # The files are read in pieces of a megabyte. A secret on the border is found as well.
            border = 1024 * 1024
            for name in ("in a link", "a short username in its field", "a whole line of the key"):
                text = planted[name]
                for before in (1, len(text) // 2, len(text) - 1):
                    with self.subTest(name, before=before):
                        self.assertTrue(found(" " * (border - before) + text))
