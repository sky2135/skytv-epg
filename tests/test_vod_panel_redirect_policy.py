"""Credentialed panel redirects: which classes are followed and which refused."""
from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock


SCRIPTS_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_vod_catalogs as vod  # noqa: E402
from vod_provider_evidence import MovieEvidenceCollector  # noqa: E402


ENDPOINT = "https://panel.example.test/player_api.php"
PARAMS = {"username": "private-user", "password": "private-pass", "action": "get_vod_info", "vod_id": "817224"}
CREDS = "username=private-user&password=private-pass"


class Response:
    def __init__(self, status=200, *, body=b'{"info":{"imdb_id":"tt1234567"}}', location=None):
        self.status_code = status
        self.headers = {"Location": location} if location is not None else {}
        self.is_redirect = status in {301, 302, 303, 307, 308}
        self.is_permanent_redirect = status in {301, 308}
        self.body = body
        self.closed = 0

    def iter_content(self, chunk_size):
        del chunk_size
        yield self.body

    def close(self):
        self.closed += 1


class ClassificationTests(unittest.TestCase):
    def classify(self, location, endpoint=ENDPOINT, allowed_hosts=()):
        return vod.classify_panel_redirect(endpoint, location, PARAMS, allowed_hosts=allowed_hosts)

    def test_accepted_classes(self):
        cases = (
            ("/player_api.php", ENDPOINT, "same_url", "same"),
            ("/player_api.php?" + CREDS + "&action=get_vod_info&vod_id=817224", ENDPOINT, "same_url", "same"),
            ("https://panel.example.test/player_api.php", "http://panel.example.test/player_api.php",
             "scheme_upgrade", "same"),
            ("https://PANEL.example.test:443/player_api.php", "http://panel.example.test:80/player_api.php",
             "scheme_upgrade", "same"),
            ("/api/v2/player_api.php", ENDPOINT, "same_origin_path", "api_elsewhere"),
            ("/vod.php?" + CREDS + "&token=abc", ENDPOINT, "same_origin_path", "php_script"),
            ("/", ENDPOINT, "same_origin_path", "root"),
            ("https://panel.example.test/xc/player_api.php", "http://panel.example.test/player_api.php",
             "same_origin_path", "api_elsewhere"),
            ("http://panel.example.test:8080/other", "http://panel.example.test:8080/player_api.php",
             "same_origin_path", "other"),
        )
        for location, endpoint, kind, path in cases:
            with self.subTest(location=location, endpoint=endpoint):
                decision = self.classify(location, endpoint)
                self.assertTrue(decision.allowed)
                self.assertEqual((decision.kind, decision.path_class), (kind, path))
                # The followed URL never carries a query, user-info or fragment.
                self.assertNotIn("?", decision.url)
                self.assertNotIn("@", decision.url)
                params = dict(decision.params)
                for key, value in PARAMS.items():
                    self.assertEqual(params[key], value)

    def test_same_origin_path_keeps_original_request_and_extra_keys(self):
        decision = self.classify("/vod.php?" + CREDS + "&token=abc&output=json")
        self.assertEqual(decision.url, "https://panel.example.test/vod.php")
        self.assertEqual(dict(decision.params), {**PARAMS, "token": "abc", "output": "json"})

    def test_configured_host_requires_https_and_exact_match(self):
        accepted = self.classify("https://lb1.other-cdn.test/player_api.php", allowed_hosts=("lb1.other-cdn.test",))
        self.assertEqual(accepted.kind, "configured_host")
        self.assertEqual(accepted.url, "https://lb1.other-cdn.test/player_api.php")
        self.assertEqual(dict(accepted.params), PARAMS)
        refused = self.classify("http://lb1.other-cdn.test/player_api.php",
                                endpoint="http://panel.example.test/player_api.php",
                                allowed_hosts=("lb1.other-cdn.test",))
        self.assertEqual(refused.kind, "insecure_configured_host")
        self.assertEqual(self.classify("https://lb1.other-cdn.test.evil.test/player_api.php",
                                       allowed_hosts=("lb1.other-cdn.test",)).kind, "other_host")

    def test_refused_classes(self):
        cases = (
            ("https://other.invalid/player_api.php?" + CREDS, ENDPOINT, "other_host"),
            ("https://lb2.example.test/player_api.php", ENDPOINT, "other_host_same_parent"),
            ("http://panel.example.test/player_api.php", ENDPOINT, "scheme_downgrade"),
            ("https://panel.example.test:8443/player_api.php", ENDPOINT, "port_change"),
            ("http://panel.example.test:8080/player_api.php", "http://panel.example.test/player_api.php", "port_change"),
            ("https://panel.example.test:8443/player_api.php", "http://panel.example.test/player_api.php", "port_change"),
            ("https://u:p@panel.example.test/player_api.php", ENDPOINT, "user_info"),
            ("/player_api.php#x", ENDPOINT, "fragment"),
            ("/x.php?username=other&password=private-pass", ENDPOINT, "credential_rewrite"),
            ("/x.php?password=", ENDPOINT, "credential_rewrite"),
            ("/player_api.php?action=get_series", ENDPOINT, "request_rewrite"),
            ("/player_api.php?vod_id=1", ENDPOINT, "request_rewrite"),
            ("/player_api.php?series_id=1", ENDPOINT, "request_rewrite"),
            ("/x.php?token=a&token=b", ENDPOINT, "ambiguous_query"),
            ("/x.php?" + "&".join(f"k{n}=v" for n in range(20)), ENDPOINT, "ambiguous_query"),
            ("javascript:alert(1)", ENDPOINT, "unsupported_scheme"),
            ("ftp://panel.example.test/player_api.php", ENDPOINT, "unsupported_scheme"),
            ("/player api.php", ENDPOINT, "invalid_location"),
            ("/player_api.php\x7f", ENDPOINT, "invalid_location"),
            ("", ENDPOINT, "invalid_location"),
            (None, ENDPOINT, "invalid_location"),
            ("/" + "a" * 9000, ENDPOINT, "invalid_location"),
            ("https://[::1/x", ENDPOINT, "invalid_location"),
        )
        for location, endpoint, kind in cases:
            with self.subTest(location=str(location)[:60]):
                decision = self.classify(location, endpoint)
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.kind, kind)
                self.assertEqual((decision.url, decision.params), ("", ()))
                self.assertIn(decision.kind, vod.PANEL_REDIRECT_CLASSES)
                self.assertIn(decision.path_class, vod.PANEL_REDIRECT_PATH_CLASSES)

    def test_refusal_error_never_echoes_location(self):
        seen = []
        with self.assertRaises(vod.CatalogBuildError) as caught:
            vod._safe_panel_redirect(ENDPOINT, "https://other.invalid/x?password=private-pass", PARAMS,
                                     observer=lambda *labels: seen.append(labels))
        self.assertEqual(str(caught.exception), "Unsafe provider redirect.")
        self.assertEqual(seen, [("other_host", "other")])

    def test_query_shape_reports_only_booleans_counts_and_fixed_keys(self):
        shape = vod.panel_redirect_query_shape("/x.php?" + CREDS + "&token=secret-token&private-key=1", PARAMS)
        self.assertEqual(shape, {"keepsCredentials": True, "keepsRequest": False,
                                 "extraKeyCount": 2, "knownExtraKeys": ["token"]})
        self.assertNotIn("secret-token", repr(shape))
        self.assertNotIn("private-key", repr(shape))


class RedirectHostConfigTests(unittest.TestCase):
    def test_parse_redirect_hosts(self):
        self.assertEqual(vod.parse_redirect_hosts(""), ())
        self.assertEqual(vod.parse_redirect_hosts(" LB1.Example.test., lb1.example.test;10.0.0.2 "),
                         ("lb1.example.test", "10.0.0.2"))
        for invalid in ("https://lb.example.test", "lb.example.test/path", "lb.example.test:8080",
                        "user@lb.example.test", "-bad.example.test", "999.1", ",".join(f"h{n}.test" for n in range(9))):
            with self.subTest(invalid=invalid):
                with self.assertRaises(vod.CatalogBuildError) as caught:
                    vod.parse_redirect_hosts(invalid)
                self.assertNotIn(invalid, str(caught.exception))

    def test_load_server_config_reads_optional_redirect_hosts(self):
        environment = {"SERVER_1_BASE_URL": "https://panel.example.test", "SERVER_1_USERNAME": "u",
                       "SERVER_1_PASSWORD": "p", "SERVER_1_REDIRECT_HOSTS": "lb1.example.test"}
        with mock.patch.dict(os.environ, environment, clear=False):
            self.assertEqual(vod.load_server_config("server_1", allow_insecure_http=False).redirect_hosts,
                             ("lb1.example.test",))
        environment.pop("SERVER_1_REDIRECT_HOSTS")
        with mock.patch.dict(os.environ, environment, clear=False):
            os.environ.pop("SERVER_1_REDIRECT_HOSTS", None)
            self.assertEqual(vod.load_server_config("server_1", allow_insecure_http=False).redirect_hosts, ())


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.config = vod.ServerConfig("server_1", "https://panel.example.test", "private-user", "private-pass")

    def fetch(self, session, config=None, observer=None):
        return vod._request_panel_json_once(session, config or self.config, "get_vod_info", item_id="817224",
                                            redirect_observer=observer)

    def test_same_origin_path_redirect_is_followed_with_structured_credentials(self):
        redirect = Response(302, location="/vod/player_api.php?" + CREDS + "&token=t1")
        final = Response()
        session = mock.Mock()
        session.get.side_effect = [redirect, final]
        seen = []
        payload = self.fetch(session, observer=lambda *labels: seen.append(labels))
        self.assertEqual(payload, {"info": {"imdb_id": "tt1234567"}})
        self.assertEqual(seen, [("same_origin_path", "api_elsewhere")])
        first, second = session.get.call_args_list
        self.assertEqual(first.args[0], "https://panel.example.test/player_api.php")
        self.assertEqual(second.args[0], "https://panel.example.test/vod/player_api.php")
        self.assertEqual(second.kwargs["params"], {**PARAMS, "token": "t1"})
        self.assertIs(second.kwargs["allow_redirects"], False)
        self.assertEqual((redirect.closed, final.closed), (1, 1))

    def test_redirect_chain_cannot_leave_the_origin_after_a_same_origin_hop(self):
        session = mock.Mock()
        first = Response(302, location="/hop.php")
        second = Response(302, location="https://elsewhere.invalid/player_api.php")
        session.get.side_effect = [first, second]
        seen = []
        with self.assertRaises(vod.CatalogBuildError) as caught:
            self.fetch(session, observer=lambda *labels: seen.append(labels))
        self.assertEqual(str(caught.exception), "server_1: unsafe provider redirect refused.")
        self.assertEqual(session.get.call_count, 2)
        self.assertEqual([kind for kind, _path in seen], ["same_origin_path", "other_host"])
        self.assertTrue(all("elsewhere" not in call.args[0] for call in session.get.call_args_list))

    def test_configured_host_redirect_is_followed_only_when_vetted(self):
        location = "https://lb1.cdn.test/player_api.php"
        for hosts, expected_calls in (((), 1), (("lb1.cdn.test",), 2)):
            with self.subTest(hosts=hosts):
                config = vod.ServerConfig("server_1", "https://panel.example.test", "private-user",
                                          "private-pass", redirect_hosts=hosts)
                session = mock.Mock()
                session.get.side_effect = [Response(302, location=location), Response()]
                if expected_calls == 1:
                    with self.assertRaises(vod.CatalogBuildError) as caught:
                        self.fetch(session, config)
                    self.assertNotIn("lb1.cdn.test", str(caught.exception))
                else:
                    self.fetch(session, config)
                    self.assertEqual(session.get.call_args_list[1].args[0], location)
                self.assertEqual(session.get.call_count, expected_calls)

    def test_collector_counts_fixed_redirect_labels(self):
        with tempfile.TemporaryDirectory() as cache:
            collector = MovieEvidenceCollector(cache, configs={"server_1": self.config}, max_requests=4)
            responses = [Response(302, location="https://other.invalid/x.php?" + CREDS)]
            with mock.patch("requests.Session.get", side_effect=responses):
                collector.collect("server_1", {"contentId": "server_1:movie:817224", "id": "817224", "title": "T"})
            collector.close()
        self.assertEqual(collector.stats["errorCounts"], {"redirect_refused": 1})
        self.assertEqual(collector.stats["redirectClasses"], {"other_host": 1})
        self.assertEqual(collector.stats["redirectPaths"], {"php_script": 1})


if __name__ == "__main__":
    unittest.main()
