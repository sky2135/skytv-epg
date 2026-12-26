from __future__ import annotations

import csv
import gzip
import hashlib
import io
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock


REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_epg_streaming as runner  # noqa: E402


FIXED_NOW = 1_800_000_000
MAPPING_COLUMNS = (
    "server_id",
    "server_label",
    "stream_id",
    "enabled",
    "channel_name",
    "category_id",
    "category_name",
    "action",
    "source",
    "epg_feed",
    "epg_id",
)


def _mapping_bytes(rows: list[dict[str, str]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=MAPPING_COLUMNS,
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _snapshot_mapping_bytes(rows: list[dict[str, str]]) -> bytes:
    """Serialize the exact private-Sheet schema used by snapshot attestation."""
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=runner.SHEET_COLUMNS,
        extrasaction="ignore",
        lineterminator="\n",
    )
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _quarantined_snapshot_row(row: dict[str, str]) -> dict[str, str]:
    quarantined = dict(row)
    quarantined.update(
        {
            "enabled": "FALSE",
            "action": "REVIEW",
            "metadata_status": "review",
            "reason": runner.EFFECTIVE_QUARANTINE_REASON,
        }
    )
    return quarantined


def _mapping_row(
    *,
    server_id: str,
    stream_id: str,
    channel_name: str,
    category_name: str,
    epg_id: str,
    source: str = "epgshare01",
    epg_feed: str = "ALL_SOURCES1",
) -> dict[str, str]:
    return {
        "server_id": server_id,
        "server_label": server_id.replace("_", " ").title(),
        "stream_id": stream_id,
        "enabled": "TRUE",
        "channel_name": channel_name,
        "category_id": "fixture-category",
        "category_name": category_name,
        "action": "APPROVED",
        "source": source,
        "epg_feed": epg_feed,
        "epg_id": epg_id,
    }


def _xmltv_time(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).strftime(
        "%Y%m%d%H%M%S +0000"
    )


def _write_deterministic_gzip(path: Path, content: str) -> None:
    with path.open("wb") as raw:
        with gzip.GzipFile(
            filename="", fileobj=raw, mode="wb", compresslevel=6, mtime=0
        ) as compressed:
            compressed.write(content.encode("utf-8"))


def _read_gzip_json(path: Path) -> dict[str, object]:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


class PrivateMappingSnapshotGuardTests(unittest.TestCase):
    def test_valid_open_alert_quarantine_counts_authoritative_rows_for_floor(self) -> None:
        safe = _mapping_row(
            server_id="server_3",
            stream_id="1",
            channel_name="Safe Channel",
            category_name="General",
            epg_id="Safe.test",
        )
        suspect = _mapping_row(
            server_id="server_3",
            stream_id="2",
            channel_name="Suspect Channel",
            category_name="General",
            epg_id="Suspect.test",
        )
        authoritative = _snapshot_mapping_bytes([safe, suspect])
        effective = _snapshot_mapping_bytes(
            [safe, _quarantined_snapshot_row(suspect)]
        )
        validation = runner.validate_private_mapping_snapshots(
            authoritative, effective, {"server_3"}
        )
        stats = validation["servers"]["server_3"]
        self.assertEqual(stats["authoritative_runnable_rows"], 2)
        self.assertEqual(stats["effective_runnable_rows"], 1)
        self.assertEqual(stats["quarantined_authoritative_runnable_rows"], 1)

        # Exercise the production floor path. Reaching database creation proves
        # the two-row floor used the attested authoritative count, while the
        # effective snapshot still exposes only one row to publication.
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            authoritative_path = root / "authoritative.csv"
            effective_path = root / "effective.csv"
            manifest_path = root / "manifest.json"
            authoritative_path.write_bytes(authoritative)
            effective_path.write_bytes(effective)
            manifest_path.write_text(
                json.dumps(
                    runner.expected_mapping_snapshot_manifest(validation),
                    sort_keys=True,
                ),
                encoding="utf-8",
            )
            with mock.patch.object(
                runner,
                "create_database",
                side_effect=RuntimeError("row floor passed"),
            ):
                with self.assertRaisesRegex(RuntimeError, "row floor passed"):
                    runner.main(
                        [
                            "--mapping-file",
                            str(effective_path),
                            "--mapping-authoritative-file",
                            str(authoritative_path),
                            "--mapping-snapshot-manifest",
                            str(manifest_path),
                            "--public-dir",
                            str(root / "public"),
                            "--work-dir",
                            str(root / "work"),
                            "--servers",
                            "server_3",
                            "--minimum-server-rows",
                            "server_3=2",
                        ]
                    )

    def test_snapshot_pair_rejects_a_dropped_row(self) -> None:
        first = _mapping_row(
            server_id="server_3",
            stream_id="1",
            channel_name="One",
            category_name="General",
            epg_id="One.test",
        )
        second = _mapping_row(
            server_id="server_3",
            stream_id="2",
            channel_name="Two",
            category_name="General",
            epg_id="Two.test",
        )
        with self.assertRaisesRegex(
            runner.BuildError, "row identity or order mismatch"
        ):
            runner.validate_private_mapping_snapshots(
                _snapshot_mapping_bytes([first, second]),
                _snapshot_mapping_bytes([first]),
                {"server_3"},
            )

    def test_snapshot_pair_rejects_identity_or_epg_edits_hidden_as_quarantine(self) -> None:
        authoritative_row = _mapping_row(
            server_id="server_3",
            stream_id="7",
            channel_name="Original Channel",
            category_name="General",
            epg_id="Original.test",
        )
        for field, value in (
            ("channel_name", "Replacement Channel"),
            ("epg_id", "Replacement.test"),
        ):
            with self.subTest(field=field):
                effective_row = _quarantined_snapshot_row(authoritative_row)
                effective_row[field] = value
                with self.assertRaisesRegex(
                    runner.BuildError, "exact safety quarantine transform"
                ):
                    runner.validate_private_mapping_snapshots(
                        _snapshot_mapping_bytes([authoritative_row]),
                        _snapshot_mapping_bytes([effective_row]),
                        {"server_3"},
                    )

    def test_quarantining_an_already_disabled_row_adds_no_floor_credit(self) -> None:
        disabled = _mapping_row(
            server_id="server_3",
            stream_id="8",
            channel_name="Already Disabled",
            category_name="General",
            epg_id="Disabled.test",
        )
        disabled["enabled"] = "FALSE"
        validation = runner.validate_private_mapping_snapshots(
            _snapshot_mapping_bytes([disabled]),
            _snapshot_mapping_bytes([_quarantined_snapshot_row(disabled)]),
            {"server_3"},
        )
        stats = validation["servers"]["server_3"]
        self.assertEqual(stats["authoritative_runnable_rows"], 0)
        self.assertEqual(stats["effective_runnable_rows"], 0)
        self.assertEqual(stats["quarantined_authoritative_runnable_rows"], 0)
        self.assertEqual(stats["quarantined_already_ineligible_rows"], 1)

    def test_production_shaped_quarantine_keeps_integrity_floor_above_9400(self) -> None:
        authoritative_rows = [
            _mapping_row(
                server_id="server_3",
                stream_id=str(index),
                channel_name=f"Channel {index}",
                category_name="General",
                epg_id="Shared.fixture",
            )
            for index in range(9_943)
        ]
        effective_rows = [
            (
                _quarantined_snapshot_row(row)
                if index < 1_180
                else row
            )
            for index, row in enumerate(authoritative_rows)
        ]
        validation = runner.validate_private_mapping_snapshots(
            _snapshot_mapping_bytes(authoritative_rows),
            _snapshot_mapping_bytes(effective_rows),
            {"server_3"},
        )
        stats = validation["servers"]["server_3"]
        self.assertEqual(stats["authoritative_runnable_rows"], 9_943)
        self.assertEqual(stats["effective_runnable_rows"], 8_763)
        self.assertEqual(stats["quarantined_authoritative_runnable_rows"], 1_180)
        self.assertGreaterEqual(stats["authoritative_runnable_rows"], 9_400)
        self.assertLess(stats["effective_runnable_rows"], 9_400)

    def test_true_authoritative_truncation_remains_below_9400(self) -> None:
        authoritative_rows = [
            _mapping_row(
                server_id="server_3",
                stream_id=str(index),
                channel_name=f"Channel {index}",
                category_name="General",
                epg_id="Shared.fixture",
            )
            for index in range(9_399)
        ]
        content = _snapshot_mapping_bytes(authoritative_rows)
        validation = runner.validate_private_mapping_snapshots(
            content, content, {"server_3"}
        )
        stats = validation["servers"]["server_3"]
        self.assertEqual(stats["authoritative_runnable_rows"], 9_399)
        self.assertLess(stats["authoritative_runnable_rows"], 9_400)


class MappingContractTests(unittest.TestCase):
    def test_published_http_urls_reject_private_components(self) -> None:
        clean = "https://logos.example/channel.png"
        self.assertEqual(runner.valid_http_url(clean), clean)
        self.assertEqual(
            runner.valid_http_url(
                "logos/channel.png",
                base_url="https://source.example/feeds/catalog.xml.gz",
            ),
            "https://source.example/feeds/logos/channel.png",
        )
        for unsafe in (
            "https://user:password@logos.example/channel.png",
            "https://logos.example/channel.png?token=private",
            "https://logos.example/channel.png#private",
        ):
            with self.subTest(unsafe=unsafe):
                self.assertEqual(runner.valid_http_url(unsafe), "")
        self.assertEqual(
            runner.valid_http_url(
                "logos/channel.png?token=private",
                base_url="https://source.example/feeds/catalog.xml.gz",
            ),
            "",
        )

    def test_icon_override_requires_every_supplied_channel_identity(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "assets" / "logos" / "people" / "Lata Icon.png"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"fixture")
            (root / "assets" / "logos" / "ATTRIBUTION.md").write_text(
                "Lata photo credit fixture\n", encoding="utf-8"
            )
            config = root / "icons.csv"
            with config.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=(
                        "enabled",
                        "server_id",
                        "stream_id",
                        "epg_id",
                        "channel_name",
                        "icon_url",
                        "local_file",
                        "priority",
                        "notes",
                    ),
                )
                writer.writeheader()
                writer.writerow(
                    {
                        "enabled": "true",
                        "server_id": "server_1",
                        "stream_id": "5001",
                        "epg_id": "Movie.Dummy.us",
                        "channel_name": "HINDI-LATA MANGESHKAR SONGS HD",
                        "local_file": "people/Lata Icon.png",
                        "priority": "500",
                    }
                )
            overrides = runner.load_icon_overrides(
                config,
                repository_root=root,
                staging_public=root / "public",
                public_base_url="https://example.test/epg",
            )
            self.assertEqual(
                (root / "public" / "logos" / "ATTRIBUTION.txt").read_text(
                    encoding="utf-8"
                ),
                "Lata photo credit fixture\n",
            )

        exact = mock.Mock(
            server_id="server_1",
            stream_id="5001",
            epg_id="Movie.Dummy.us",
            channel_name="HINDI-LATA MANGESHKAR SONGS HD",
        )
        wrong_stream = mock.Mock(
            server_id="server_1",
            stream_id="999999",
            epg_id="Movie.Dummy.us",
            channel_name="HINDI-LATA MANGESHKAR SONGS HD",
        )
        unrelated_dummy = mock.Mock(
            server_id="server_1",
            stream_id="5002",
            epg_id="Movie.Dummy.us",
            channel_name="HINDI-OTHER ACTOR MOVIES HD",
        )
        self.assertEqual(
            runner.configured_icon(overrides, exact),
            "https://example.test/epg/logos/people/Lata%20Icon.png",
        )
        self.assertEqual(runner.configured_icon(overrides, wrong_stream), "")
        self.assertEqual(runner.configured_icon(overrides, unrelated_dummy), "")

    def test_icon_url_wins_and_unsupported_local_extensions_fail(self) -> None:
        fields = (
            "enabled",
            "server_id",
            "stream_id",
            "epg_id",
            "channel_name",
            "icon_url",
            "local_file",
            "priority",
            "notes",
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config = root / "icons.csv"
            with config.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerow(
                    {
                        "server_id": "server_1",
                        "stream_id": "1",
                        "icon_url": "https://example.test/channel.png",
                        "local_file": "missing.exe",
                    }
                )
            loaded = runner.load_icon_overrides(
                config,
                repository_root=root,
                staging_public=root / "public",
                public_base_url="https://example.test/epg",
            )
            row = mock.Mock(
                server_id="server_1",
                stream_id="1",
                epg_id="",
                channel_name="Channel",
            )
            self.assertEqual(
                runner.configured_icon(loaded, row),
                "https://example.test/channel.png",
            )

            (root / "assets" / "logos").mkdir(parents=True)
            (root / "assets" / "logos" / "unsafe.exe").write_bytes(b"fixture")
            with config.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerow(
                    {
                        "server_id": "server_1",
                        "stream_id": "1",
                        "local_file": "unsafe.exe",
                    }
                )
            with self.assertRaisesRegex(runner.BuildError, "unsafe local_file"):
                runner.load_icon_overrides(
                    config,
                    repository_root=root,
                    staging_public=root / "public",
                    public_base_url="https://example.test/epg",
                )

    def test_panel_http_requires_an_explicit_opt_in(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "http://panel.example:8080/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        with mock.patch.dict(runner.os.environ, credentials, clear=True):
            with self.assertRaises(runner.BuildError):
                runner.panel_credentials("server_2")

        credentials["ALLOW_INSECURE_PANEL_HTTP"] = "TRUE"
        with mock.patch.dict(runner.os.environ, credentials, clear=True):
            with mock.patch("builtins.print"):
                self.assertEqual(
                    runner.panel_credentials("server_2"),
                    (
                        "http://panel.example:8080/provider",
                        "fixture-user",
                        "fixture-password",
                    ),
                )

        credentials["SERVER_2_BASE_URL"] = (
            "https://panel.example/provider?username=should-not-be-here"
        )
        with mock.patch.dict(runner.os.environ, credentials, clear=True):
            with self.assertRaises(runner.BuildError):
                runner.panel_credentials("server_2")

    def test_short_panel_password_fails_before_any_network_fetch(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "abc",
        }
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(runner.os.environ, credentials, clear=True):
                with mock.patch.object(runner.requests, "Session") as session:
                    with self.assertRaisesRegex(
                        runner.BuildError, "password is too short"
                    ):
                        runner.download_panel_xmltv("server_2", destination)
                    session.assert_not_called()
            self.assertFalse(destination.exists())

    def test_panel_download_follows_only_safe_same_host_redirects(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "http://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
            "ALLOW_INSECURE_PANEL_HTTP": "TRUE",
        }
        # A short but valid XMLTV document must not be mistaken for an empty
        # response merely because it is smaller than an arbitrary byte floor.
        payload = b'<?xml version="1.0"?><tv/>'
        redirected = mock.MagicMock()
        redirected.status_code = 302
        redirected.headers = {
            "Location": (
                "https://panel.example:8443/provider/xmltv.php"
                "?username=untrusted&password=untrusted#discarded"
            )
        }
        downloaded = mock.MagicMock()
        downloaded.status_code = 200
        downloaded.headers = {}
        downloaded.iter_content.return_value = [payload]
        session = mock.MagicMock()
        session.headers = {}
        session.get.side_effect = [redirected, downloaded]

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(runner.os.environ, credentials, clear=True):
                with mock.patch.object(
                    runner.requests, "Session", return_value=session
                ), mock.patch("builtins.print"):
                    _path, details = runner.download_panel_xmltv(
                        "server_2", destination
                    )

            self.assertEqual(destination.read_bytes(), payload)
            self.assertEqual(details["bytes"], len(payload))
            self.assertEqual(
                session.headers,
                {
                    "User-Agent": "SKYTV-EPG-Builder/2.0",
                    "Accept": runner.PANEL_ACCEPT_HEADER,
                },
            )
            self.assertEqual(session.get.call_count, 2)
            first, second = session.get.call_args_list
            self.assertEqual(
                first.args[0], "http://panel.example/provider/xmltv.php"
            )
            self.assertEqual(
                second.args[0],
                "https://panel.example:8443/provider/xmltv.php",
            )
            for request in (first, second):
                self.assertEqual(
                    request.kwargs["params"],
                    {
                        "username": "fixture-user",
                        "password": "fixture-password",
                    },
                )
                self.assertEqual(
                    request.kwargs["timeout"], runner.PANEL_REQUEST_TIMEOUT
                )
                self.assertTrue(request.kwargs["stream"])
                self.assertFalse(request.kwargs["allow_redirects"])
            redirected.close.assert_called_once()
            downloaded.close.assert_called_once()
            session.close.assert_called_once()

    def test_panel_download_close_errors_cannot_mask_completed_success(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        payload = b'<?xml version="1.0"?><tv/>'
        response = mock.MagicMock()
        response.status_code = 200
        response.headers = {}
        response.iter_content.return_value = [payload]
        response.close.side_effect = OSError(
            "https://panel.example/xmltv.php?"
            "username=fixture-user&password=fixture-password"
        )
        session = mock.MagicMock()
        session.headers = {}
        session.get.return_value = response
        session.close.side_effect = OSError("credential-bearing cleanup failure")

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ):
                returned, details = runner.download_panel_xmltv(
                    "server_2", destination
                )
            self.assertEqual(returned, destination)
            self.assertEqual(destination.read_bytes(), payload)
            self.assertEqual(details["bytes"], len(payload))
        response.close.assert_called_once()
        session.close.assert_called_once()

    def test_panel_download_follows_approved_cross_host_without_credentials(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "http://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
            "ALLOW_INSECURE_PANEL_HTTP": "TRUE",
        }
        payload = b'<?xml version="1.0"?><tv/>'
        redirected = mock.MagicMock()
        redirected.status_code = 302
        redirected.headers = {
            "Location": (
                "https://epg.irathomas08.com/xmltv.php"
                "?username=reflected&password=reflected#discarded"
            )
        }
        downloaded = mock.MagicMock()
        downloaded.status_code = 200
        downloaded.headers = {}
        downloaded.iter_content.return_value = [payload]
        panel_session = mock.MagicMock()
        panel_session.headers = {}
        panel_session.get.return_value = redirected
        clean_session = mock.MagicMock()
        clean_session.headers = {}
        clean_session.get.return_value = downloaded

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests,
                "Session",
                side_effect=[panel_session, clean_session],
            ), mock.patch("builtins.print"):
                returned, details = runner.download_panel_xmltv(
                    "server_2", destination
                )
            self.assertEqual(returned, destination)
            self.assertEqual(destination.read_bytes(), payload)
            self.assertEqual(details["bytes"], len(payload))

        panel_request = panel_session.get.call_args
        self.assertEqual(
            panel_request.kwargs["params"],
            {"username": "fixture-user", "password": "fixture-password"},
        )
        clean_request = clean_session.get.call_args
        self.assertEqual(
            clean_request.args[0],
            "https://epg.irathomas08.com/xmltv.php",
        )
        self.assertIsNone(clean_request.kwargs["params"])
        self.assertFalse(clean_request.kwargs["allow_redirects"])
        self.assertIsInstance(
            clean_session.auth, runner.PanelCredentiallessAuth
        )
        self.assertNotIn("Cookie", clean_session.headers)
        self.assertNotIn("Authorization", clean_session.headers)
        redirected.close.assert_called_once()
        downloaded.close.assert_called_once()
        panel_session.close.assert_called_once()
        clean_session.close.assert_called_once()

    def test_panel_download_follows_current_server_2_public_xmltv_without_credentials(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "http://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
            "ALLOW_INSECURE_PANEL_HTTP": "TRUE",
        }
        payload = b'<?xml version="1.0"?><tv/>'
        redirected = mock.MagicMock()
        redirected.status_code = 302
        redirected.headers = {
            "Location": (
                "https://epg-xml.treertt.xyz/xmltv.php"
                "?username=reflected&password=reflected#discarded"
            )
        }
        downloaded = mock.MagicMock()
        downloaded.status_code = 200
        downloaded.headers = {}
        downloaded.iter_content.return_value = [payload]
        panel_session = mock.MagicMock()
        panel_session.headers = {}
        panel_session.get.return_value = redirected
        clean_session = mock.MagicMock()
        clean_session.headers = {}
        clean_session.get.return_value = downloaded

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests,
                "Session",
                side_effect=[panel_session, clean_session],
            ), mock.patch("builtins.print"):
                returned, details = runner.download_panel_xmltv(
                    "server_2", destination
                )
            self.assertEqual(returned, destination)
            self.assertEqual(destination.read_bytes(), payload)
            self.assertEqual(details["bytes"], len(payload))

        panel_session.get.assert_called_once()
        self.assertEqual(
            panel_session.get.call_args.args[0],
            "http://panel.example/provider/xmltv.php",
        )
        self.assertEqual(
            panel_session.get.call_args.kwargs["params"],
            {"username": "fixture-user", "password": "fixture-password"},
        )
        clean_session.get.assert_called_once()
        self.assertEqual(
            clean_session.get.call_args.args[0],
            "https://epg-xml.treertt.xyz/xmltv.php",
        )
        self.assertIsNone(clean_session.get.call_args.kwargs["params"])
        self.assertFalse(clean_session.get.call_args.kwargs["allow_redirects"])
        self.assertIsInstance(clean_session.auth, runner.PanelCredentiallessAuth)
        self.assertNotIn("Cookie", clean_session.headers)
        self.assertNotIn("Authorization", clean_session.headers)
        redirected.close.assert_called_once()
        downloaded.close.assert_called_once()
        panel_session.close.assert_called_once()
        clean_session.close.assert_called_once()

    def test_panel_download_follows_verified_dunze_xmltv_without_credentials(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        payload = b'<?xml version="1.0"?><tv/>'
        redirected = mock.MagicMock()
        redirected.status_code = 302
        redirected.headers = {
            "Location": (
                "https://epg-xml.dunze.org/xmltv.php"
                "?username=reflected&password=reflected#discarded"
            )
        }
        downloaded = mock.MagicMock()
        downloaded.status_code = 200
        downloaded.headers = {}
        downloaded.iter_content.return_value = [payload]
        panel_session = mock.MagicMock()
        panel_session.headers = {}
        panel_session.get.return_value = redirected
        clean_session = mock.MagicMock()
        clean_session.headers = {}
        clean_session.get.return_value = downloaded

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests,
                "Session",
                side_effect=[panel_session, clean_session],
            ):
                returned, details = runner.download_panel_xmltv(
                    "server_2", destination
                )
            self.assertEqual(returned, destination)
            self.assertEqual(destination.read_bytes(), payload)
            self.assertEqual(details["bytes"], len(payload))

        panel_session.get.assert_called_once()
        self.assertEqual(
            panel_session.get.call_args.kwargs["params"],
            {"username": "fixture-user", "password": "fixture-password"},
        )
        clean_session.get.assert_called_once()
        self.assertEqual(
            clean_session.get.call_args.args[0],
            "https://epg-xml.dunze.org/xmltv.php",
        )
        self.assertIsNone(clean_session.get.call_args.kwargs["params"])
        self.assertFalse(clean_session.get.call_args.kwargs["allow_redirects"])
        self.assertIsInstance(clean_session.auth, runner.PanelCredentiallessAuth)
        self.assertNotIn("Cookie", clean_session.headers)
        self.assertNotIn("Authorization", clean_session.headers)
        redirected.close.assert_called_once()
        downloaded.close.assert_called_once()
        panel_session.close.assert_called_once()
        clean_session.close.assert_called_once()

    def test_panel_download_rejects_unapproved_host_and_https_downgrade_redirects(self) -> None:
        cases = (
            (
                "https://panel.example/provider",
                "https://elsewhere.example/xmltv.php",
            ),
            (
                "https://panel.example/provider",
                "http://panel.example/xmltv.php",
            ),
            (
                "https://panel.example/provider",
                "http://epg.irathomas08.com/xmltv.php",
            ),
            (
                "https://panel.example/provider",
                "http://epg-xml.dunze.org/xmltv.php",
            ),
            (
                "https://panel.example/provider",
                "https://epg-xml.dunze.org.unapproved.example/xmltv.php",
            ),
            # Unicode casefolding must not make two distinct IDNA DNS names
            # look equal before Requests prepares the redirect target.
            (
                "https://strasse.de/provider",
                "https://straße.de/xmltv.php",
            ),
        )
        for base_url, location in cases:
            with self.subTest(location=location):
                credentials = {
                    "SERVER_2_BASE_URL": base_url,
                    "SERVER_2_USERNAME": "fixture-user",
                    "SERVER_2_PASSWORD": "fixture-password",
                }
                response = mock.MagicMock()
                response.status_code = 302
                response.headers = {"Location": location}
                session = mock.MagicMock()
                session.headers = {}
                session.get.return_value = response
                with tempfile.TemporaryDirectory() as temporary:
                    destination = Path(temporary) / "panel.xmltv"
                    with mock.patch.dict(
                        runner.os.environ, credentials, clear=True
                    ), mock.patch.object(
                        runner.requests, "Session", return_value=session
                    ):
                        with self.assertRaisesRegex(
                            runner.BuildError, "unsafe redirect"
                        ):
                            runner.download_panel_xmltv("server_2", destination)
                    self.assertFalse(destination.exists())
                    self.assertFalse(
                        destination.with_suffix(
                            destination.suffix + ".part"
                        ).exists()
                    )
                self.assertEqual(session.get.call_count, 1)
            response.close.assert_called_once()
            session.close.assert_called_once()

    def test_panel_redirect_diagnostics_classify_rejections_without_url_text(self) -> None:
        private_suffix = (
            "/fixture-path?username=fixture-user&password=fixture-password"
            "&fixture-query=value#fixture-fragment"
        )
        cases = (
            ("", "missing Location header"),
            (" \t", "missing Location header"),
            (
                "https://[fixture-password" + private_suffix,
                "malformed URL or authority",
            ),
            (
                "https://fixture-host:fixture-password" + private_suffix,
                "invalid port",
            ),
            ("https://fixture-host:65536" + private_suffix, "invalid port"),
            ("https://:8443" + private_suffix, "missing hostname"),
            ("https://straße.de" + private_suffix, "non-ASCII hostname"),
            ("ftp://panel.example" + private_suffix, "unsupported scheme"),
            (
                "https://fixture-user:fixture-password@panel.example"
                + private_suffix,
                "embedded credentials",
            ),
            ("http://panel.example" + private_suffix, "HTTPS downgrade"),
            (
                "http://epg.irathomas08.com" + private_suffix,
                "external HTTP redirect is forbidden",
            ),
            (
                "http://epg-xml.treertt.xyz" + private_suffix,
                "external HTTP redirect is forbidden",
            ),
            (
                "http://epg-xml.dunze.org" + private_suffix,
                "external HTTP redirect is forbidden",
            ),
            (
                "https://fixture-user.fixture-password.example" + private_suffix,
                "unapproved external hostname",
            ),
            (
                "https://epg.irathomas08.com.fixture-host.example" + private_suffix,
                "unapproved external hostname",
            ),
            (
                "https://epg-xml.treertt.xyz.fixture-host.example" + private_suffix,
                "unapproved external hostname",
            ),
            (
                "https://epg-xml.dunze.org.fixture-host.example" + private_suffix,
                "unapproved external hostname",
            ),
        )
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        for location, reason in cases:
            with self.subTest(reason=reason, location=location):
                response = mock.MagicMock()
                response.status_code = 302
                response.headers = {"Location": location}
                session = mock.MagicMock()
                session.headers = {}
                session.get.return_value = response
                with tempfile.TemporaryDirectory() as temporary:
                    destination = Path(temporary) / "panel.xmltv"
                    with mock.patch.dict(
                        runner.os.environ, credentials, clear=True
                    ), mock.patch.object(
                        runner.requests, "Session", return_value=session
                    ), mock.patch.object(runner.time, "sleep") as sleep:
                        with self.assertRaises(runner.BuildError) as caught:
                            runner.download_panel_xmltv("server_2", destination)
                    self.assertEqual(
                        str(caught.exception),
                        "server_2 panel redirect hop 1 (HTTP 302): "
                        f"Panel returned an unsafe redirect ({reason}).",
                    )
                    self.assertNotIsInstance(
                        caught.exception, runner.PanelSourceUnavailable
                    )
                    self.assertFalse(destination.exists())
                    self.assertFalse(
                        destination.with_suffix(destination.suffix + ".part").exists()
                    )
                    sleep.assert_not_called()
                # Reject the first response before another request or retry can
                # transmit credentials, and close the original transport.
                session.get.assert_called_once()
                response.close.assert_called_once()
                session.close.assert_called_once()

    def test_panel_redirect_diagnostics_report_the_rejected_hop(self) -> None:
        credentials = {
            "SERVER_3_BASE_URL": "https://panel.example/provider",
            "SERVER_3_USERNAME": "fixture-user",
            "SERVER_3_PASSWORD": "fixture-password",
        }
        first = mock.MagicMock()
        first.status_code = 301
        first.headers = {"Location": "/fixture-path"}
        rejected = mock.MagicMock()
        rejected.status_code = 307
        rejected.headers = {
            "Location": (
                "https://fixture-user.fixture-password.example/fixture-path"
                "?username=fixture-user&password=fixture-password#fixture-fragment"
            )
        }
        session = mock.MagicMock()
        session.headers = {}
        session.get.side_effect = [first, rejected]
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ):
                with self.assertRaises(runner.BuildError) as caught:
                    runner.download_panel_xmltv("server_3", destination)
            self.assertEqual(
                str(caught.exception),
                "server_3 panel redirect hop 2 (HTTP 307): "
                "Panel returned an unsafe redirect (unapproved external hostname).",
            )
            self.assertFalse(destination.exists())
        self.assertEqual(session.get.call_count, 2)
        first.close.assert_called_once()
        rejected.close.assert_called_once()
        session.close.assert_called_once()

    def test_panel_http_opt_in_cannot_authorize_external_http_redirect(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "http://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
            "ALLOW_INSECURE_PANEL_HTTP": "TRUE",
        }
        response = mock.MagicMock()
        response.status_code = 302
        response.headers = {
            "Location": "http://epg-xml.treertt.xyz/fixture-path"
        }
        session = mock.MagicMock()
        session.headers = {}
        session.get.return_value = response
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ), mock.patch("builtins.print"):
                with self.assertRaisesRegex(
                    runner.BuildError, "external HTTP redirect is forbidden"
                ):
                    runner.download_panel_xmltv("server_2", destination)
            self.assertFalse(destination.exists())
        session.get.assert_called_once()
        response.close.assert_called_once()
        session.close.assert_called_once()

    def test_panel_download_stops_after_bounded_same_host_redirects(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        responses = []
        for redirect_number in range(runner.PANEL_MAX_REDIRECTS + 1):
            response = mock.MagicMock()
            response.status_code = 302
            response.headers = {
                "Location": f"/provider/redirect-{redirect_number}"
            }
            responses.append(response)
        session = mock.MagicMock()
        session.headers = {}
        session.get.side_effect = responses
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ):
                with self.assertRaisesRegex(
                    runner.BuildError, "exceeded the redirect limit"
                ):
                    runner.download_panel_xmltv("server_2", destination)
            self.assertFalse(destination.exists())
            self.assertFalse(
                destination.with_suffix(destination.suffix + ".part").exists()
            )
        self.assertEqual(
            session.get.call_count, runner.PANEL_MAX_REDIRECTS + 1
        )
        for response in responses:
            response.close.assert_called_once()
        session.close.assert_called_once()

    def test_panel_download_reports_only_safe_http_status(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        responses = []
        for _attempt in range(3):
            response = mock.MagicMock()
            response.status_code = 503
            response.headers = {}
            responses.append(response)
        session = mock.MagicMock()
        session.headers = {}
        session.get.side_effect = responses
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ), mock.patch.object(runner.time, "sleep"):
                with self.assertRaises(runner.BuildError) as caught:
                    runner.download_panel_xmltv("server_2", destination)
            message = str(caught.exception)
            self.assertIsInstance(caught.exception, runner.PanelSourceUnavailable)
            self.assertIn("last result: HTTP 503", message)
            self.assertNotIn("panel.example", message)
            self.assertNotIn("fixture-user", message)
            self.assertNotIn("fixture-password", message)
            self.assertFalse(destination.exists())
        self.assertEqual(session.get.call_count, 3)
        for response in responses:
            response.close.assert_called_once()
        session.close.assert_called_once()

    def test_panel_auth_failure_is_unavailable_without_retry(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        responses = []
        for _attempt in range(3):
            response = mock.MagicMock()
            response.status_code = 401
            response.headers = {}
            responses.append(response)
        session = mock.MagicMock()
        session.headers = {}
        session.get.side_effect = responses
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ), mock.patch.object(runner.time, "sleep"):
                with self.assertRaises(runner.PanelSourceUnavailable) as caught:
                    runner.download_panel_xmltv("server_2", destination)
            self.assertEqual(caught.exception.last_result, "HTTP 401")
            self.assertIn("last result: HTTP 401", str(caught.exception))
            self.assertFalse(destination.exists())
        self.assertEqual(session.get.call_count, 1)
        responses[0].close.assert_called_once()
        for response in responses[1:]:
            response.close.assert_not_called()
        session.close.assert_called_once()

    def test_empty_panel_payload_cannot_enable_runtime_fallback(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        responses = []
        for _attempt in range(3):
            response = mock.MagicMock()
            response.status_code = 200
            response.headers = {}
            response.iter_content.return_value = []
            responses.append(response)
        session = mock.MagicMock()
        session.headers = {}
        session.get.side_effect = responses
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ), mock.patch.object(runner.time, "sleep"):
                with self.assertRaises(runner.BuildError) as caught:
                    runner.download_panel_xmltv("server_2", destination)
            self.assertNotIsInstance(
                caught.exception, runner.PanelSourceUnavailable
            )
            self.assertIn("last result: empty response", str(caught.exception))
            self.assertFalse(destination.exists())
        self.assertEqual(session.get.call_count, 1)
        responses[0].close.assert_called_once()
        for response in responses[1:]:
            response.close.assert_not_called()
        session.close.assert_called_once()

    def test_panel_download_never_reports_credential_bearing_exception_text(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        leaked = (
            "https://panel.example/provider/xmltv.php?"
            "username=fixture-user&password=fixture-password"
        )
        session = mock.MagicMock()
        session.headers = {}
        session.get.side_effect = runner.requests.ConnectionError(leaked)
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "panel.xmltv"
            with mock.patch.dict(
                runner.os.environ, credentials, clear=True
            ), mock.patch.object(
                runner.requests, "Session", return_value=session
            ), mock.patch.object(runner.time, "sleep"):
                with self.assertRaises(runner.BuildError) as caught:
                    runner.download_panel_xmltv("server_2", destination)
            message = str(caught.exception)
            self.assertIn("last result: connection error", message)
            self.assertNotIn(leaked, message)
            self.assertNotIn("fixture-user", message)
            self.assertNotIn("fixture-password", message)
            self.assertFalse(destination.exists())
        self.assertEqual(session.get.call_count, 3)
        session.close.assert_called_once()

    def test_download_keeps_the_date_of_its_source_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "source.xml.gz"
            path.write_bytes(b"x")
            with mock.patch.object(runner.time, "time", return_value=1_798_200_000):
                runner._keep_source_date(path, "Fri, 25 Dec 2026 05:38:24 GMT")
                self.assertEqual(int(path.stat().st_mtime), 1_798_177_104)
                for unknown in (None, "", "yesterday", "Fri, 25 Dec 2099 05:38:24 GMT"):
                    runner._keep_source_date(path, unknown)
                    self.assertEqual(int(path.stat().st_mtime), 1_798_177_104)

    def test_transient_panel_outage_builds_truthful_runtime_synthetic_guide(
        self,
    ) -> None:
        mapping_row = _mapping_row(
            server_id="server_2",
            stream_id="202",
            channel_name="Native Fixture Channel",
            category_name="General",
            epg_id="Native.Fixture.test",
            source="panel",
            epg_feed="server xmltv.php",
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mapping_path = root / "mapping.csv"
            mapping_path.write_bytes(_mapping_bytes([mapping_row]))
            source_path = root / "all.xml.gz"
            _write_deterministic_gzip(source_path, "<tv/>")
            public = root / "public"
            expected_rows = runner.parse_mapping_csv(
                mapping_path.read_bytes(), {"server_2"}
            )
            expected_mapping_sha = runner.canonical_mapping_sha256(
                expected_rows
            )

            with mock.patch.object(
                runner,
                "download_panel_xmltv",
                side_effect=runner.PanelSourceUnavailable(
                    "server_2", "HTTP 522"
                ),
            ):
                result = runner.main(
                    [
                        "--mapping-file",
                        str(mapping_path),
                        "--all-source-file",
                        str(source_path),
                        "--public-dir",
                        str(public),
                        "--work-dir",
                        str(root / "work"),
                        "--servers",
                        "server_2",
                        "--minimum-coverage",
                        "100",
                        "--now-epoch",
                        str(FIXED_NOW),
                    ]
                )
            self.assertEqual(result, 0)

            manifest = json.loads(
                (
                    public
                    / "reports/server_2/server_2_tivimate_manifest.json"
                ).read_text(encoding="utf-8")
            )
            self.assertEqual(manifest["mappingSha256"], expected_mapping_sha)
            self.assertFalse(manifest["nativePanelXmltvUsed"])
            self.assertEqual(
                manifest["nativePanelUnavailableSyntheticStreams"], 1
            )
            self.assertEqual(manifest["combinedSourceDummyGuideStreams"], 0)
            self.assertEqual(
                manifest["sourcePolicy"],
                "MAPPING_SELECTED_PLUS_CHANNEL_DERIVED",
            )
            self.assertEqual(
                manifest["guideCoverage"]["counts"]["nativePanelReal"], 0
            )
            self.assertEqual(
                manifest["guideCoverage"]["counts"]["localSynthetic"], 1
            )
            self.assertEqual(
                manifest["futureProgrammeCoverage"]["realStreamsWithFutureProgrammes"], 0
            )
            self.assertEqual(
                manifest["futureProgrammeCoverage"]["sources"]["localSynthetic"]["streamsWithFutureProgrammes"], 1
            )
            health = json.loads((public / "health.json").read_text(encoding="utf-8"))
            self.assertEqual(health["status"], "degraded")
            self.assertEqual(health["unavailableNativePanelServers"], ["server_2"])
            self.assertEqual(health["freshnessValidUntilUtc"], runner.utc_iso(FIXED_NOW + 36 * 3600))
            self.assertEqual(
                manifest["sourceProvenance"]["panel:server_2"],
                {
                    "fallback": "CHANNEL_DERIVED_LOCAL_SYNTHETIC",
                    "fallbackStreams": 1,
                    "inputMode": "builder-download",
                    "lastResult": "HTTP 522",
                    "status": "unavailable",
                },
            )

            metadata = _read_gzip_json(
                public / "EPG/server_2_metadata.json.gz"
            )
            fixture = metadata["streamMetadata"]["202"]
            self.assertEqual(fixture["guideMode"], "synthetic")
            self.assertEqual(
                fixture["guideFallbackReason"], "nativePanelUnavailable"
            )
            with gzip.open(
                public / "epg/server_2_tivimate.xml.gz",
                "rt",
                encoding="utf-8",
            ) as handle:
                xml = handle.read()
            self.assertIn("Native Fixture Channel", xml)
            self.assertNotIn("Schedule unavailable", xml)

    def test_xmltv_timezone_rejects_invalid_hour_or_minute_fields(self) -> None:
        self.assertIsNotNone(runner.parse_xmltv_time("20270115093000 +0530"))
        self.assertIsNone(runner.parse_xmltv_time("20270115093000 +0060"))
        self.assertIsNone(runner.parse_xmltv_time("20270115093000 -1260"))
        self.assertIsNone(runner.parse_xmltv_time("20270115093000 +2400"))

    def test_repository_source_paths_cannot_be_used_as_destructive_outputs(self) -> None:
        with self.assertRaisesRegex(runner.BuildError, "work directory"):
            runner.validate_build_paths(
                work_dir=REPO_ROOT / "scripts",
                public_dir=REPO_ROOT / "public",
                repository_root=REPO_ROOT,
            )
        with self.assertRaisesRegex(runner.BuildError, "public directory"):
            runner.validate_build_paths(
                work_dir=REPO_ROOT / ".build" / "work",
                public_dir=REPO_ROOT / "src",
                repository_root=REPO_ROOT,
            )
        with self.assertRaisesRegex(runner.BuildError, "repository"):
            runner.validate_build_paths(
                work_dir=REPO_ROOT / ".build" / "work",
                public_dir=REPO_ROOT,
                repository_root=REPO_ROOT,
            )

    def test_staging_symlink_cannot_redirect_cleanup_outside_repository(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            repository = root / "repo"
            external = root / "external-sentinel"
            (repository / ".build").mkdir(parents=True)
            external.mkdir()
            sentinel = external / "must-survive.txt"
            sentinel.write_text("keep", encoding="utf-8")
            (repository / "public.staging").symlink_to(
                external, target_is_directory=True
            )

            with self.assertRaisesRegex(runner.BuildError, "symbolic link"):
                runner.validate_build_paths(
                    work_dir=repository / ".build" / "work",
                    public_dir=repository / "public",
                    repository_root=repository,
                )
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")

    def test_spreadsheet_literal_escape_is_removed_before_mapping_use(self) -> None:
        row = _mapping_row(
            server_id="server_1",
            stream_id="1",
            channel_name="'=Formula-looking channel label",
            category_name="Entertainment",
            epg_id="Safe.test",
        )
        parsed = runner.parse_mapping_csv(_mapping_bytes([row]), {"server_1"})
        self.assertEqual(parsed[0].channel_name, "=Formula-looking channel label")

    def test_csv_reports_escape_formula_like_text(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "report.csv"
            runner.write_csv(
                path,
                ("label", "count"),
                (("=DANGEROUS()", 3), ("  -provider label", 4)),
            )
            with path.open(encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual(rows[1], ["'=DANGEROUS()", "3"])
            self.assertEqual(rows[2], ["'  -provider label", "4"])

    def test_server_1_quarantines_panel_rows_but_server_2_keeps_panel(self) -> None:
        content = _mapping_bytes(
            [
                _mapping_row(
                    server_id="Server 1",
                    stream_id="101",
                    channel_name="PTC Punjabi Gurbani",
                    category_name="Punjabi Religious",
                    epg_id="Gurbani.Punjabi.test",
                    source="panel",
                    epg_feed="server xmltv.php",
                ),
                _mapping_row(
                    server_id="server_2",
                    stream_id="202",
                    channel_name="Willow Punjabi Cricket",
                    category_name="Punjabi Sports",
                    epg_id="Willow.Punjabi.test",
                    source="",
                    epg_feed="server xmltv.php",
                ),
            ]
        )

        rows = runner.parse_mapping_csv(content, {"server_1", "server_2"})
        by_server = {row.server_id: row for row in rows}

        server_1 = by_server["server_1"]
        self.assertEqual(server_1.requested_source, "panel")
        self.assertEqual(server_1.effective_source, "epgshare01")
        self.assertEqual(server_1.source_key, "epgshare01")
        self.assertTrue(server_1.source_policy_blocked)
        self.assertFalse(server_1.runtime_eligible)
        self.assertEqual(
            server_1.schedule_key, "PANEL::Gurbani.Punjabi.test"
        )

        server_2 = by_server["server_2"]
        self.assertEqual(server_2.requested_source, "panel")
        self.assertEqual(server_2.effective_source, "panel")
        self.assertEqual(server_2.source_key, "panel:server_2")
        self.assertFalse(server_2.source_policy_blocked)
        self.assertTrue(server_2.runtime_eligible)
        self.assertEqual(server_2.schedule_key, "PANEL::Willow.Punjabi.test")

    def test_punjabi_language_religion_and_cricket_are_independent_dimensions(self) -> None:
        rows = runner.parse_mapping_csv(
            _mapping_bytes(
                [
                    _mapping_row(
                        server_id="server_1",
                        stream_id="1",
                        channel_name="PTC Punjabi Gurbani",
                        category_name="Punjabi Religious",
                        epg_id="Gurbani.Punjabi.test",
                    ),
                    _mapping_row(
                        server_id="server_1",
                        stream_id="2",
                        channel_name="Willow Punjabi Cricket",
                        category_name="Punjabi Sports",
                        epg_id="Willow.Punjabi.test",
                    ),
                    _mapping_row(
                        server_id="server_1",
                        stream_id="3",
                        channel_name="Punjabi General Entertainment",
                        category_name="Punjabi Entertainment",
                        epg_id="General.Punjabi.test",
                    ),
                ]
            ),
            {"server_1"},
        )
        by_stream = {row.stream_id: row.metadata for row in rows}

        religious = by_stream["1"]
        self.assertEqual(religious.primary_language, "pa")
        self.assertEqual(religious.languages, ["pa"])
        self.assertEqual(religious.genre, "religion")
        self.assertEqual(religious.religions, ["sikhism"])
        self.assertEqual(religious.sports, [])

        cricket = by_stream["2"]
        self.assertEqual(cricket.primary_language, "pa")
        self.assertEqual(cricket.genre, "sports")
        self.assertEqual(cricket.sports, ["cricket"])
        self.assertEqual(cricket.religions, [])

        general = by_stream["3"]
        self.assertEqual(general.primary_language, "pa")
        self.assertEqual(general.genre, "entertainment")
        self.assertEqual(general.religions, [])
        self.assertEqual(general.sports, [])

        taxonomy = runner.taxonomy_payload()
        self.assertEqual(taxonomy["filterSemantics"]["dimensions"], "AND")
        self.assertTrue(
            taxonomy["filterSemantics"]["parentalExclusionRunsFirst"]
        )
        self.assertEqual(
            taxonomy["exampleRecipes"]["punjabi_sikh"],
            {
                "languages": ["pa"],
                "genre": ["religion"],
                "religions": ["sikhism"],
            },
        )
        self.assertEqual(
            taxonomy["exampleRecipes"]["cricket_channels"],
            {"genre": ["sports"], "sports": ["cricket"]},
        )

    def test_channels_of_horse_races_show_no_motorsport(self) -> None:
        def sports(name: str, **stored: str) -> list[str]:
            return runner.build_metadata({"channel_name": name, "category_name": "UK | SPORTS", "genre": "sports", **stored}, 2).sports

        for name in ("UK: RACING TV HD", "AU: SKY RACING 1", "UK: SKY SPORTS RACING", "AR: DUBAI RACING 2", "US: FANDUEL RACING"):
            with self.subTest(name=name):
                self.assertEqual(sports(name), ["other_sport"])
                # Discovery wrote down the guess of an older rule.
                self.assertEqual(sports(name, sport_codes="motorsport"), ["other_sport"])
                self.assertEqual(sports(name, sport_codes="motorsport", metadata_locked="true"), ["motorsport"])
        self.assertEqual(sports("US: FOX SPORTS RACING"), ["motorsport"])
        self.assertEqual(sports("UK: SKY SPORTS F1", sport_codes="motorsport"), ["motorsport"])

    def test_known_language_does_not_require_a_known_genre(self) -> None:
        metadata = runner.build_metadata(
            {
                "channel_name": "PTC Punjabi",
                "canonical_name": "PTC Punjabi",
                "category_name": "Punjabi",
                "epg_id": "PTCPunjabi.test",
            },
            2,
        )
        self.assertEqual(metadata.languages, ["pa"])
        self.assertEqual(metadata.genre, "unknown")
        self.assertGreaterEqual(metadata.confidence, 0.70)
        dimensions = runner.personalization_dimensions(metadata)
        self.assertIn("languages", dimensions)
        self.assertNotIn("genre", dimensions)

    def test_language_prefixes_work_at_each_evidence_field_boundary(self) -> None:
        cases = (("PB: Example", "pa"), ("HIN: Example", "hi"),
                 ("ENG: Example", "en"), ("GJR: Example", "gu"))
        for channel_name, expected in cases:
            with self.subTest(channel_name=channel_name):
                metadata = runner.build_metadata(
                    {
                        "category_name": "General",
                        "channel_name": channel_name,
                        "canonical_name": channel_name,
                        "epg_id": "Fixture.test",
                    },
                    2,
                )
                self.assertEqual(metadata.primary_language, expected)
                self.assertEqual(metadata.languages, [expected])

    def test_provider_language_category_does_not_define_channel_language(self) -> None:
        for category in ("Tamil", "Marathi", "Tamil | Marathi Movies"):
            with self.subTest(category=category):
                metadata = runner.build_metadata(
                    {
                        "channel_name": "Sony PIX",
                        "canonical_name": "Sony PIX",
                        "category_name": category,
                        "epg_id": "SonyPIX.in",
                    },
                    2,
                )
                self.assertEqual(metadata.primary_language, "und")
                self.assertEqual(metadata.languages, ["und"])

    def test_identity_language_is_not_combined_with_provider_category_language(self) -> None:
        metadata = runner.build_metadata(
            {
                "channel_name": "Al Jazeera English",
                "canonical_name": "Al Jazeera English",
                "category_name": "Tamil News",
                "epg_id": "AlJazeeraEnglish.qa",
            },
            2,
        )
        self.assertEqual(metadata.primary_language, "en")
        self.assertEqual(metadata.languages, ["en"])

    def test_explicit_manual_languages_survive_provider_category_language(self) -> None:
        for locked in ("false", "true"):
            with self.subTest(locked=locked):
                metadata = runner.build_metadata(
                    {
                        "channel_name": "Sony PIX",
                        "canonical_name": "Sony PIX",
                        "category_name": "Tamil | Marathi Movies",
                        "epg_id": "SonyPIX.in",
                        "primary_language": "en",
                        "language_codes": "en",
                        "metadata_source": "manual",
                        "metadata_status": "approved",
                        "metadata_locked": locked,
                    },
                    2,
                )
                self.assertEqual(metadata.primary_language, "en")
                self.assertEqual(metadata.languages, ["en"])
                self.assertEqual(metadata.source, "manual")
                self.assertEqual(metadata.status, "approved")
                self.assertEqual(metadata.locked, locked == "true")

    def test_identity_specific_sport_wins_over_conflicting_provider_category(self) -> None:
        cricket = runner.build_metadata(
            {
                "channel_name": "SuperSports PSL",
                "canonical_name": "SuperSports PSL",
                "category_name": "Football",
                "epg_id": "SuperSports.PSL.test",
            },
            2,
        )
        hockey = runner.build_metadata(
            {
                "channel_name": "NHL Network",
                "canonical_name": "NHL Network",
                "category_name": "NFL",
                "epg_id": "NHL.Network.test",
            },
            3,
        )
        self.assertEqual(cricket.genre, "sports")
        self.assertEqual(cricket.sports, ["cricket"])
        self.assertEqual(hockey.genre, "sports")
        self.assertEqual(hockey.sports, ["ice_hockey"])

    def test_structured_india_prefix_groups_dummy_star_sports_logically(self) -> None:
        metadata = runner.build_metadata(
            {
                "channel_name": "IN | Star Sports 1",
                "canonical_name": "Star Sports 1",
                "category_name": "Sports",
                "source": "dummy",
                "epg_feed": "DUMMY_CHANNELS",
                "epg_id": "Star.Sports.Dummy.us",
            },
            2,
        )
        self.assertEqual(metadata.region, "south_asia")
        self.assertEqual(metadata.countries, ["IN"])
        self.assertEqual(metadata.genre, "sports")
        self.assertEqual(metadata.sports, ["multi_sport"])

        us_station = runner.build_metadata(
            {
                "channel_name": "US | Locals US PBS (WNIN) IN | Evansville",
                "canonical_name": "WNIN Evansville",
                "category_name": "US Locals",
                "epg_id": "WNIN-DT.us_locals1",
                "epg_feed": "US_LOCALS1",
            },
            3,
        )
        self.assertEqual(us_station.region, "north_america")
        self.assertEqual(us_station.countries, ["US"])

        for channel_name in ("In-Depth News", "IN-Touch TV"):
            with self.subTest(channel_name=channel_name):
                us_brand = runner.build_metadata(
                    {
                        "channel_name": channel_name,
                        "canonical_name": channel_name,
                        "category_name": "US News",
                        "epg_id": "Brand.us",
                        "epg_feed": "US2",
                    },
                    4,
                )
                self.assertEqual(us_brand.region, "north_america")
                self.assertEqual(us_brand.countries, ["US"])

    def test_faith_brand_evidence_is_specific_without_language_assumptions(self) -> None:
        cases = (
            ("Jinvani TV", "jainism"),
            ("Iqra TV", "islam"),
            ("TBN Inspire", "christianity"),
            ("Amritwani", "hinduism"),
            ("Gurkirpa", "sikhism"),
        )
        for channel_name, expected_faith in cases:
            with self.subTest(channel_name=channel_name):
                metadata = runner.build_metadata(
                    {
                        "channel_name": channel_name,
                        "canonical_name": channel_name,
                        "category_name": "Faith",
                        "epg_id": channel_name.replace(" ", ".") + ".test",
                    },
                    2,
                )
                self.assertEqual(metadata.genre, "religion")
                self.assertEqual(metadata.religions, [expected_faith])
                self.assertEqual(metadata.primary_language, "und")

    def test_explicit_family_audience_is_an_eligible_dimension(self) -> None:
        metadata = runner.build_metadata(
            {
                "channel_name": "Punjabi Family",
                "canonical_name": "Punjabi Family",
                "language_codes": "pa",
                "primary_language": "pa",
                "genre": "entertainment",
                "audience_codes": "family",
                "metadata_status": "approved",
                "metadata_confidence": "0.95",
            },
            2,
        )
        dimensions = runner.personalization_dimensions(metadata)
        self.assertIn("languages", dimensions)
        self.assertIn("genre", dimensions)
        self.assertIn("audiences", dimensions)

    def test_adult_content_preempts_movie_terms_but_not_adult_swim(self) -> None:
        adult = runner.build_metadata(
            {
                "channel_name": "XX: PORNO MOVIES TV",
                "canonical_name": "Porno Movies TV",
                "category_name": "FOR ADULTS",
                "epg_id": "AdultMovies.test",
            },
            2,
        )
        self.assertEqual(adult.genre, "adult")
        self.assertEqual(adult.content_rating, "adult")
        self.assertGreaterEqual(adult.confidence, 0.95)

        for disguised_adult in (
            "IN | ＡＤＵＬＴ",
            "ＰＯＲＮ Movies",
            "P\u200born Movies",
            "Pörn Movies",
            "Pоrn Movies",
            "PОrn Movies",
            "Pοrn Movies",
            "PΟrn Movies",
            "Аdult Movies",
            "аdult Movies",
            "Aԁult Movies",
            "AԀult Movies",
            "ΧΧΧ Movies",
            "χχχ Movies",
            "рorn Movies",
            "РORN Movies",
            "aduӏt Movies",
            "ADUӀT Movies",
            "ххх Movies",
            "ХХХ Movies",
            "××× Movies",
            "еrotic Movies",
            "ЕROTIC Movies",
            "erotіc Movies",
            "EROTІC Movies",
            "erotiс Movies",
            "EROTIС Movies",
            "аdult swim рorn",
            "αdυӏτ Movies",
            "ΑDΥӀΤ Movies",
            "ρorn Movies",
            "ΡORN Movies",
            "εroτιϲ Movies",
            "ΕROΤΙϹ Movies",
            "ѕeχτreme Movies",
            "ЅEΧΤREME Movies",
            "plaуboy Movies",
            "PLAУBOY Movies",
            "Ροrn Movies",
            "αdult Movies",
            "adυlt Movies",
            "adulτ Movies",
            "εrotic Movies",
            "erotιc Movies",
            "erotiϲ Movies",
            "ѕextreme Movies",
        ):
            with self.subTest(disguised_adult=disguised_adult):
                genre, _subgenres, confidence = runner.infer_genre(disguised_adult)
                self.assertEqual(genre, "adult")
                self.assertGreaterEqual(confidence, 0.95)

        adult_swim = runner.build_metadata(
            {
                "channel_name": "CA - ADULT SWIM HD",
                "canonical_name": "Adult Swim",
                "category_name": "US Kids",
                "epg_id": "Adult.Swim.ca2",
            },
            3,
        )
        self.assertEqual(adult_swim.genre, "kids")
        self.assertEqual(adult_swim.content_rating, "general")
        self.assertNotEqual(runner.infer_genre("Аdult Swim")[0], "adult")
        self.assertNotEqual(runner.infer_genre("αdυӏτ Swim")[0], "adult")
        self.assertNotEqual(runner.infer_genre("Spоrts Channel")[0], "sports")

        for channel_name in (
            "Sex and the City 24/7",
            "Sex Education 24/7",
            "Stingray Pop Adult",
            "Music Choice Adult Alternative",
        ):
            safe = runner.build_metadata(
                {
                    "channel_name": channel_name,
                    "canonical_name": channel_name,
                    "category_name": "Music and Entertainment",
                    "epg_id": channel_name.replace(" ", ".") + ".test",
                },
                4,
            )
            self.assertNotEqual(safe.genre, "adult", channel_name)
            self.assertEqual(safe.content_rating, "general", channel_name)

        dummy_adult = runner.build_metadata(
            {
                "channel_name": "Carib Penthouse",
                "canonical_name": "Carib Penthouse",
                "category_name": "Caribbean",
                "source": "dummy",
                "epg_feed": "DUMMY_CHANNELS",
                "epg_id": "Adult.Programming.Dummy.us",
            },
            5,
        )
        self.assertEqual(dummy_adult.genre, "adult")
        self.assertEqual(dummy_adult.content_rating, "adult")
        self.assertEqual(dummy_adult.region, "caribbean")

        contradictory_explicit = runner.build_metadata(
            {
                "channel_name": "Explicit Adult Fixture",
                "genre": "adult",
                "audience_codes": "general",
                "content_rating": "general",
                "metadata_status": "approved",
                "metadata_confidence": "1.0",
            },
            6,
        )
        self.assertEqual(contradictory_explicit.content_rating, "adult")
        self.assertEqual(contradictory_explicit.audiences, ["adults"])

        concealed_by_explicit_movie_genre = runner.build_metadata(
            {
                "channel_name": "FOR ADULTS PORNO MOVIES",
                "genre": "movies",
                "audience_codes": "general",
                "content_rating": "general",
                "metadata_status": "approved",
                "metadata_confidence": "1.0",
            },
            7,
        )
        self.assertEqual(concealed_by_explicit_movie_genre.genre, "adult")
        self.assertEqual(concealed_by_explicit_movie_genre.content_rating, "adult")
        self.assertEqual(concealed_by_explicit_movie_genre.audiences, ["adults"])

    def test_duplicate_server_and_stream_mapping_is_rejected(self) -> None:
        content = _mapping_bytes(
            [
                _mapping_row(
                    server_id="server_1",
                    stream_id="7",
                    channel_name="First Name",
                    category_name="General",
                    epg_id="First.test",
                ),
                _mapping_row(
                    server_id="Server 1",
                    stream_id="7",
                    channel_name="Second Name",
                    category_name="General",
                    epg_id="Second.test",
                ),
            ]
        )

        with self.assertRaisesRegex(
            runner.BuildError,
            r"Rows 2 and 3 duplicate \(server_1, 7\)",
        ):
            runner.parse_mapping_csv(content, {"server_1"})

    def test_unknown_source_action_and_contradictory_feed_fail_closed(self) -> None:
        cases = (
            ({"source": "panle"}, "invalid source"),
            ({"action": "AUTO_MATCH"}, "invalid action"),
            (
                {"source": "epgshare01", "epg_feed": "server xmltv.php"},
                "different source types",
            ),
            (
                {"action": "KEEP_PANEL", "source": "epgshare01"},
                "KEEP_PANEL requires source=panel",
            ),
        )
        for changes, message in cases:
            with self.subTest(changes=changes):
                row = _mapping_row(
                    server_id="server_2",
                    stream_id="9",
                    channel_name="Safety Fixture",
                    category_name="General",
                    epg_id="Safety.test",
                )
                row.update(changes)
                with self.assertRaisesRegex(runner.BuildError, message):
                    runner.parse_mapping_csv(_mapping_bytes([row]), {"server_2"})

    def test_canonical_xmltv_id_cannot_be_stolen_by_a_better_alias(self) -> None:
        rows = runner.parse_mapping_csv(
            _mapping_bytes(
                [
                    _mapping_row(
                        server_id="server_1",
                        stream_id="1",
                        channel_name="Canonical.test",
                        category_name="General",
                        epg_id="Canonical.test",
                    ),
                    _mapping_row(
                        server_id="server_1",
                        stream_id="2",
                        channel_name="Canonical.test",
                        category_name="General",
                        epg_id="Other.test",
                    ),
                ]
            ),
            {"server_1"},
        )
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "spool.sqlite3")
            try:
                for epg_id, title, quality in (
                    ("Canonical.test", "Canonical schedule", 1),
                    ("Other.test", "Richer alias schedule", 999),
                ):
                    connection.execute(
                        "INSERT INTO channels VALUES (?, ?, ?, ?, '')",
                        ("epgshare01", epg_id, epg_id, title),
                    )
                    connection.execute(
                        "INSERT INTO programmes VALUES (?, ?, ?, ?, ?, '', '', '[]', ?, '{}')",
                        (
                            "epgshare01",
                            epg_id,
                            FIXED_NOW,
                            FIXED_NOW + 3600,
                            title,
                            quality,
                        ),
                    )
                connection.commit()
                stats = runner.load_schedule_stats(connection, FIXED_NOW)
                entries, _streams, _conflicts = runner.build_xml_entries(
                    rows=rows,
                    connection=connection,
                    schedule_stats=stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
                chosen = entries["Canonical.test"]
                self.assertEqual(chosen.entry_type, "canonical_epg_id")
                self.assertEqual(chosen.channel_key, "Canonical.test")
                self.assertEqual(chosen.entry_priority, 2)
            finally:
                connection.close()

    def test_equal_quality_alias_resolution_ignores_sheet_row_order(self) -> None:
        rows = runner.parse_mapping_csv(
            _mapping_bytes(
                [
                    _mapping_row(
                        server_id="server_1",
                        stream_id="20",
                        channel_name="Shared Alias",
                        category_name="Entertainment",
                        epg_id="B.test",
                    ),
                    _mapping_row(
                        server_id="server_1",
                        stream_id="10",
                        channel_name="Shared Alias",
                        category_name="Entertainment",
                        epg_id="A.test",
                    ),
                ]
            ),
            {"server_1"},
        )
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "spool.sqlite3")
            try:
                stats: dict[tuple[str, str], runner.ScheduleStats] = {}
                for row in rows:
                    connection.execute(
                        "INSERT INTO channels VALUES (?, ?, ?, ?, '')",
                        (row.source_key, row.epg_id, row.epg_id, row.epg_id),
                    )
                    connection.execute(
                        "INSERT INTO programmes VALUES (?, ?, ?, ?, ?, '', '', '[]', ?, '{}')",
                        (
                            row.source_key,
                            row.epg_id,
                            FIXED_NOW,
                            FIXED_NOW + 3600,
                            "Same quality",
                            10,
                        ),
                    )
                connection.commit()
                stats = runner.load_schedule_stats(connection, FIXED_NOW)
                forward, _, _ = runner.build_xml_entries(
                    rows=rows,
                    connection=connection,
                    schedule_stats=stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
                reverse, _, _ = runner.build_xml_entries(
                    rows=list(reversed(rows)),
                    connection=connection,
                    schedule_stats=stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
                self.assertEqual(
                    forward["Shared Alias"].channel_key,
                    reverse["Shared Alias"].channel_key,
                )
                self.assertEqual(forward["Shared Alias"].channel_key, "A.test")
            finally:
                connection.close()

    def test_mapping_hash_has_total_stream_id_order(self) -> None:
        input_rows = [
            _mapping_row(
                server_id="server_1",
                stream_id=stream_id,
                channel_name=f"Channel {stream_id}",
                category_name="Entertainment",
                epg_id=f"{index}.test",
            )
            for index, stream_id in enumerate(("1", "01", "a", "A"), start=1)
        ]
        forward = runner.parse_mapping_csv(_mapping_bytes(input_rows), {"server_1"})
        reverse = runner.parse_mapping_csv(
            _mapping_bytes(list(reversed(input_rows))), {"server_1"}
        )
        self.assertEqual(
            runner.canonical_mapping_sha256(forward),
            runner.canonical_mapping_sha256(reverse),
        )

    def test_replacement_schedule_cannot_keep_discarded_schedule_logo(self) -> None:
        rows = runner.parse_mapping_csv(
            _mapping_bytes(
                [
                    _mapping_row(
                        server_id="server_1",
                        stream_id="1",
                        channel_name="B.test",
                        category_name="Entertainment",
                        epg_id="A.test",
                    ),
                    _mapping_row(
                        server_id="server_1",
                        stream_id="2",
                        channel_name="B.test",
                        category_name="Entertainment",
                        epg_id="B.test",
                    ),
                ]
            ),
            {"server_1"},
        )
        rows[0].canonical_name = "Discarded Schedule A"
        rows[1].canonical_name = "Kept Schedule B"
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "spool.sqlite3")
            try:
                for epg_id, icon in (
                    ("A.test", "https://logos.example/wrong.png"),
                    ("B.test", ""),
                ):
                    connection.execute(
                        "INSERT INTO channels VALUES (?, ?, ?, ?, ?)",
                        ("epgshare01", epg_id, epg_id, epg_id, icon),
                    )
                    connection.execute(
                        "INSERT INTO programmes VALUES (?, ?, ?, ?, ?, '', '', '[]', ?, '{}')",
                        (
                            "epgshare01",
                            epg_id,
                            FIXED_NOW,
                            FIXED_NOW + 3600,
                            "Same quality",
                            10,
                        ),
                    )
                connection.commit()
                stats = runner.load_schedule_stats(connection, FIXED_NOW)
                entries, _, _ = runner.build_xml_entries(
                    rows=rows,
                    connection=connection,
                    schedule_stats=stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
                self.assertEqual(entries["B.test"].channel_key, "B.test")
                self.assertEqual(entries["B.test"].icon_url, "")
                self.assertIn("Kept Schedule B", entries["B.test"].display_names)
                self.assertNotIn(
                    "Discarded Schedule A", entries["B.test"].display_names
                )
            finally:
                connection.close()

    def test_disputed_guide_identity_cannot_supply_its_source_logo(self) -> None:
        row = runner.parse_mapping_csv(
            _mapping_bytes([_mapping_row(
                server_id="server_1", stream_id="1",
                channel_name="PT - Star Movies", category_name="Movies",
                epg_id="CanalHollywood.pt",
            )]),
            {"server_1"},
        )[0]
        wrong_logo = "https://logos.example/canal-hollywood.png"
        right_logo = "https://logos.example/star-movies.png"
        connection = runner.sqlite3.connect(":memory:")
        try:
            connection.execute(
                "CREATE TABLE channels (source_key TEXT, channel_key TEXT, "
                "display_name TEXT, icon_url TEXT)"
            )
            connection.execute(
                "INSERT INTO channels VALUES (?, ?, ?, ?)",
                ("epgshare01", row.epg_id, "Canal Hollywood", wrong_logo),
            )
            overrides = runner.empty_icon_overrides()
            overrides.verification[wrong_logo] = {"status": "valid_image"}
            self.assertEqual(runner.resolve_row_icon(row, connection, overrides), wrong_logo)
            row.metadata_evidence = {"languageReview": "provider_bank_conflict"}
            self.assertEqual(runner.resolve_row_icon(row, connection, overrides), wrong_logo)
            row.metadata_evidence = {
                "identityReview": "selected_id_name_or_market_disagreement"
            }
            self.assertEqual(runner.resolve_row_icon(row, connection, overrides), "")
            row.logo_url = right_logo
            self.assertEqual(runner.resolve_row_icon(row, connection, overrides), right_logo)
            row.logo_url = ""
            for notes in ("Reviewed manual logo", "SOURCE_NAME_LOGO: exact provider name"):
                with self.subTest(notes=notes):
                    icon = runner.IconOverride(
                        server_id=row.server_id, stream_id=row.stream_id,
                        epg_id="", channel_name=row.channel_name,
                        icon_url=right_logo, priority=100, notes=notes,
                    )
                    configured = runner.empty_icon_overrides()
                    configured.rows.append(icon)
                    configured.by_stream[(row.server_id, row.stream_id)] = [icon]
                    self.assertEqual(
                        runner.resolve_row_icon(row, connection, configured), right_logo
                    )
        finally:
            connection.close()

    def test_albanian_star_plus_quality_id_cannot_supply_indian_metadata_or_logo(self) -> None:
        registry = runner.ChannelRegistry(
            [{"id": "StarPlus.in", "name": "Star Plus", "country": "IN"}], [],
            [{"code": "AL", "name": "Albania"}, {"code": "IN", "name": "India"}],
        )
        raw = _mapping_row(
            server_id="server_2", stream_id="698105", channel_name="AL: STAR PLUS HD",
            category_name="Albania", epg_id="STAR.PLUS.HD.in",
        )
        row = runner.parse_mapping_csv(
            _mapping_bytes([raw]), {"server_2"}, channel_registry=registry,
        )[0]
        self.assertEqual(row.epg_id, "STAR.PLUS.HD.in")
        self.assertEqual(row.metadata.countries, ["AL"])
        self.assertEqual(row.metadata.primary_language, "und")
        self.assertEqual(row.metadata_evidence.get("identityReview"),
                         "selected_id_name_or_market_disagreement")
        connection = runner.sqlite3.connect(":memory:")
        try:
            connection.execute(
                "CREATE TABLE channels (source_key TEXT, channel_key TEXT, "
                "display_name TEXT, icon_url TEXT)"
            )
            connection.execute(
                "INSERT INTO channels VALUES (?, ?, ?, ?)",
                ("epgshare01", row.epg_id, "STAR PLUS HD", "https://logos.test/star-plus-india.png"),
            )
            self.assertEqual(runner.resolve_row_icon(
                row, connection, runner.empty_icon_overrides()), "")
        finally:
            connection.close()

    def test_exact_xmltv_ids_and_channel_aliases_preserve_double_spaces(self) -> None:
        exact_id = "US-MoreMax  Eastern"
        exact_alias = "USA: HBO  COMEDY"
        rows = runner.parse_mapping_csv(
            _mapping_bytes(
                [
                    _mapping_row(
                        server_id="server_1",
                        stream_id="1",
                        channel_name=exact_alias,
                        category_name="Movies",
                        epg_id=exact_id,
                    )
                ]
            ),
            {"server_1"},
        )
        self.assertEqual(rows[0].epg_id, exact_id)
        self.assertEqual(rows[0].channel_name, exact_alias)

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_path = root / "source.xml.gz"
            destination = root / "guide.xml.gz"
            start = _xmltv_time(FIXED_NOW)
            stop = _xmltv_time(FIXED_NOW + 3600)
            _write_deterministic_gzip(
                source_path,
                (
                    f'<tv><channel id="{exact_id}"><display-name>MoreMax</display-name>'
                    f'</channel><programme channel="{exact_id}" start="{start}" '
                    f'stop="{stop}"><title>Exact ID Fixture</title></programme></tv>'
                ),
            )
            connection = runner.create_database(root / "spool.sqlite3")
            try:
                runner.ingest_xmltv_source(
                    connection=connection,
                    path=source_path,
                    source_key="epgshare01",
                    wanted_ids={exact_id},
                    window_start=FIXED_NOW - 1,
                    allow_source_icons=False,
                )
                stats = runner.load_schedule_stats(connection, FIXED_NOW - 1)
                entries, _, _ = runner.build_xml_entries(
                    rows=rows,
                    connection=connection,
                    schedule_stats=stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
                runner.write_tivimate_xmltv(
                    destination=destination,
                    entries=entries,
                    connection=connection,
                    window_start=FIXED_NOW - 1,
                )
            finally:
                connection.close()

            with gzip.open(destination, "rt", encoding="utf-8") as handle:
                output = handle.read()
            self.assertIn(f'<channel id="{exact_id}">', output)
            self.assertIn(f'<channel id="{exact_alias}">', output)
            self.assertIn(f'channel="{exact_id}"', output)
            runner.validate_xmltv(destination)

    def test_unsupported_top_level_xml_is_rejected_before_its_subtree(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_path = root / "unsupported.xml"
            source_path.write_text(
                "<tv><extension><channel id='Wanted.test'/></extension></tv>",
                encoding="utf-8",
            )
            connection = runner.create_database(root / "spool.sqlite3")
            try:
                with self.assertRaisesRegex(
                    runner.BuildError, "unsupported top-level XMLTV element"
                ):
                    runner.ingest_xmltv_source(
                        connection=connection,
                        path=source_path,
                        source_key="epgshare01",
                        wanted_ids={"Wanted.test"},
                        window_start=FIXED_NOW,
                    )
            finally:
                connection.close()

    def test_long_prolog_dtd_and_corrupt_gzip_fail_as_build_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            dtd_source = root / "long-prolog.xml"
            dtd_source.write_text(
                "<!--" + ("x" * 70_000) + "-->"
                "<!DOCTYPE tv [<!ENTITY marker 'EXPANDED'>]>"
                "<tv><channel id='&marker;'/></tv>",
                encoding="utf-8",
            )
            corrupt_gzip = root / "corrupt.xml.gz"
            corrupt_gzip.write_bytes(b"\x1f\x8bnot-a-valid-gzip-stream")
            connection = runner.create_database(root / "spool.sqlite3")
            try:
                with self.assertRaisesRegex(runner.BuildError, "forbidden DTD"):
                    runner.ingest_xmltv_source(
                        connection=connection,
                        path=dtd_source,
                        source_key="epgshare01",
                        wanted_ids={"EXPANDED"},
                        window_start=FIXED_NOW,
                    )
                with self.assertRaisesRegex(runner.BuildError, "malformed or truncated"):
                    runner.ingest_xmltv_source(
                        connection=connection,
                        path=corrupt_gzip,
                        source_key="epgshare01",
                        wanted_ids={"Fixture.test"},
                        window_start=FIXED_NOW,
                    )
            finally:
                connection.close()

    def test_native_panel_accepts_only_an_inert_standard_xmltv_doctype(self) -> None:
        start = _xmltv_time(FIXED_NOW)
        stop = _xmltv_time(FIXED_NOW + 3600)
        xmltv = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            + "<!--"
            + ("safe-prolog-padding" * 5_000)
            + "-->"
            + '<!DOCTYPE tv SYSTEM "xmltv.dtd">'
            + '<tv><channel id="Fixture.test"><display-name>Fixture</display-name>'
            + '</channel><programme channel="Fixture.test" '
            + f'start="{start}" stop="{stop}"><title>Fixture Programme</title>'
            + "</programme></tv>"
        )

        for compressed in (False, True):
            with self.subTest(compressed=compressed):
                with tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    source = root / ("panel.xml.gz" if compressed else "panel.xml")
                    if compressed:
                        _write_deterministic_gzip(source, xmltv)
                    else:
                        source.write_text(xmltv, encoding="utf-8")
                    connection = runner.create_database(root / "spool.sqlite3")
                    try:
                        stats = runner.ingest_xmltv_source(
                            connection=connection,
                            path=source,
                            source_key="panel:server_2",
                            wanted_ids={"Fixture.test"},
                            window_start=FIXED_NOW - 1,
                            allow_inert_xmltv_doctype=True,
                        )
                        self.assertEqual(stats.selected_channels, 1)
                        self.assertEqual(stats.selected_programmes, 1)
                    finally:
                        connection.close()

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "epgshare.xml"
            source.write_text(xmltv, encoding="utf-8")
            connection = runner.create_database(root / "spool.sqlite3")
            try:
                with self.assertRaisesRegex(
                    runner.BuildError, "epgshare01 contains a forbidden DTD"
                ):
                    runner.ingest_xmltv_source(
                        connection=connection,
                        path=source,
                        source_key="epgshare01",
                        wanted_ids={"Fixture.test"},
                        window_start=FIXED_NOW - 1,
                    )
            finally:
                connection.close()

    def test_native_panel_rejects_every_active_or_external_dtd_feature(self) -> None:
        unsafe_documents = {
            "internal-general-entity": (
                '<!DOCTYPE tv [<!ENTITY marker "EXPANDED">]>'
                '<tv><channel id="&marker;"/></tv>'
            ),
            "external-general-entity": (
                '<!DOCTYPE tv [<!ENTITY marker SYSTEM "file:///etc/passwd">]>'
                '<tv><channel id="&marker;"/></tv>'
            ),
            "external-parameter-entity": (
                '<!DOCTYPE tv [<!ENTITY % marker SYSTEM "file:///etc/passwd">'
                '%marker;]><tv/>'
            ),
            "internal-element-declaration": (
                '<!DOCTYPE tv [<!ELEMENT tv ANY>]><tv/>'
            ),
            "public-dtd": (
                '<!DOCTYPE tv PUBLIC "-//XMLTV//DTD XMLTV 1.0//EN" "xmltv.dtd">'
                '<tv/>'
            ),
            "network-dtd": (
                '<!DOCTYPE tv SYSTEM "https://example.invalid/xmltv.dtd"><tv/>'
            ),
            "empty-system-identifier": '<!DOCTYPE tv SYSTEM ""><tv/>',
            "empty-public-identifier": (
                '<!DOCTYPE tv PUBLIC "" "xmltv.dtd"><tv/>'
            ),
            "wrong-doctype-root": "<!DOCTYPE html><html/>",
            "utf16-internal-entity": (
                '<?xml version="1.0" encoding="UTF-16"?>'
                '<!DOCTYPE tv [<!ENTITY marker "EXPANDED">]>'
                '<tv><channel id="&marker;"/></tv>'
            ).encode("utf-16"),
        }
        for label, xmltv in unsafe_documents.items():
            with self.subTest(label=label):
                with tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    source = root / "unsafe.xml"
                    source.write_bytes(
                        xmltv if isinstance(xmltv, bytes) else xmltv.encode("utf-8")
                    )
                    connection = runner.create_database(root / "spool.sqlite3")
                    try:
                        with self.assertRaisesRegex(
                            runner.BuildError, "panel:server_2.*forbidden"
                        ):
                            runner.ingest_xmltv_source(
                                connection=connection,
                                path=source,
                                source_key="panel:server_2",
                                wanted_ids={"Fixture.test"},
                                window_start=FIXED_NOW,
                                allow_inert_xmltv_doctype=True,
                            )
                        self.assertEqual(
                            connection.execute("SELECT COUNT(*) FROM channels").fetchone()[0],
                            0,
                        )
                        self.assertEqual(
                            connection.execute("SELECT COUNT(*) FROM programmes").fetchone()[0],
                            0,
                        )
                    finally:
                        connection.close()

    def test_inert_doctype_allowance_is_native_panel_only(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.xml"
            source.write_text(
                '<!DOCTYPE tv SYSTEM "xmltv.dtd"><tv/>', encoding="utf-8"
            )
            for source_key in ("epgshare01", "panel:server_1", "panel:server_4"):
                with self.subTest(source_key=source_key):
                    connection = runner.create_database(
                        root / f"{source_key.replace(':', '-')}.sqlite3"
                    )
                    try:
                        with self.assertRaisesRegex(
                            runner.BuildError,
                            "restricted to Server 2/3 native panel inputs",
                        ):
                            runner.ingest_xmltv_source(
                                connection=connection,
                                path=source,
                                source_key=source_key,
                                wanted_ids=set(),
                                window_start=FIXED_NOW,
                                allow_inert_xmltv_doctype=True,
                            )
                    finally:
                        connection.close()

    def test_allowed_xmltv_system_identifier_is_never_loaded(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "xmltv.dtd").write_text(
                '<!ENTITY marker "EXPANDED_FROM_LOCAL_FILE">', encoding="utf-8"
            )
            source = root / "panel.xml"
            source.write_text(
                '<!DOCTYPE tv SYSTEM "xmltv.dtd">'
                '<tv><channel id="&marker;"/></tv>',
                encoding="utf-8",
            )
            connection = runner.create_database(root / "spool.sqlite3")
            try:
                stats = runner.ingest_xmltv_source(
                    connection=connection,
                    path=source,
                    source_key="panel:server_2",
                    wanted_ids={"EXPANDED_FROM_LOCAL_FILE"},
                    window_start=FIXED_NOW,
                    allow_inert_xmltv_doctype=True,
                )
                self.assertEqual(stats.selected_channels, 0)
                self.assertEqual(
                    connection.execute("SELECT COUNT(*) FROM channels").fetchone()[0],
                    0,
                )
            finally:
                connection.close()

    def test_doctype_like_comment_and_cdata_text_are_not_declarations(self) -> None:
        start = _xmltv_time(FIXED_NOW)
        stop = _xmltv_time(FIXED_NOW + 3600)
        xmltv = (
            '<!-- documentation mentions <!DOCTYPE tv SYSTEM "xmltv.dtd"> -->'
            '<tv><channel id="Fixture.test"><display-name><![CDATA['
            'literal <!ENTITY example> text]]></display-name></channel>'
            f'<programme channel="Fixture.test" start="{start}" stop="{stop}">'
            '<title>Fixture Programme</title></programme></tv>'
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source = root / "source.xml"
            source.write_text(xmltv, encoding="utf-8")
            connection = runner.create_database(root / "spool.sqlite3")
            try:
                stats = runner.ingest_xmltv_source(
                    connection=connection,
                    path=source,
                    source_key="epgshare01",
                    wanted_ids={"Fixture.test"},
                    window_start=FIXED_NOW - 1,
                )
                self.assertEqual(stats.selected_programmes, 1)
            finally:
                connection.close()

    def test_panel_download_rejects_doctype_html_as_non_xml_response(self) -> None:
        credentials = {
            "SERVER_2_BASE_URL": "https://panel.example/provider",
            "SERVER_2_USERNAME": "fixture-user",
            "SERVER_2_PASSWORD": "fixture-password",
        }
        payloads = (
            b"<!DOCTYPE html><html><body>Login failed</body></html>",
            (
                b'<?xml version="1.0"?>\n<!DOCTYPE html>'
                b"<html><body>Access denied</body></html>"
            ),
        )
        for payload in payloads:
            with self.subTest(payload=payload[:30]):
                with tempfile.TemporaryDirectory() as temporary:
                    destination = Path(temporary) / "panel.xmltv"
                    response = mock.MagicMock()
                    response.status_code = 200
                    response.iter_content.return_value = [payload]
                    session = mock.MagicMock()
                    session.get.return_value = response
                    with mock.patch.dict(runner.os.environ, credentials, clear=True):
                        with mock.patch.object(
                            runner.requests, "Session", return_value=session
                        ):
                            with self.assertRaisesRegex(
                                runner.BuildError,
                                "server_2 panel returned a non-XML response",
                            ):
                                runner.download_panel_xmltv("server_2", destination)
                    self.assertFalse(destination.exists())
                    self.assertFalse(
                        destination.with_suffix(destination.suffix + ".part").exists()
                    )

    def test_duplicate_programme_keeps_richer_details_independent_of_order(self) -> None:
        start = _xmltv_time(FIXED_NOW)
        stop = _xmltv_time(FIXED_NOW + 3600)
        shallow = (
            f'<programme channel="Fixture.test" start="{start}" stop="{stop}">'
            "<title>Shared Title</title></programme>"
        )
        rich = (
            f'<programme channel="Fixture.test" start="{start}" stop="{stop}">'
            "<title>Shared Title</title><sub-title>Episode</sub-title>"
            "<desc>Richer description</desc><category>Cricket</category></programme>"
        )

        for order in ((shallow, rich), (rich, shallow)):
            with self.subTest(order="rich-last" if order[1] == rich else "rich-first"):
                with tempfile.TemporaryDirectory() as temporary:
                    root = Path(temporary)
                    source = root / "source.xml"
                    source.write_text(
                        "<tv><channel id='Fixture.test'/>"
                        + "".join(order)
                        + "</tv>",
                        encoding="utf-8",
                    )
                    connection = runner.create_database(root / "spool.sqlite3")
                    try:
                        stats = runner.ingest_xmltv_source(
                            connection=connection,
                            path=source,
                            source_key="epgshare01",
                            wanted_ids={"Fixture.test"},
                            window_start=FIXED_NOW - 1,
                        )
                        retained = list(
                            runner.iter_schedule_rows(
                                connection,
                                "epgshare01",
                                "Fixture.test",
                                window_start=FIXED_NOW - 1,
                                window_end=None,
                            )
                        )
                    finally:
                        connection.close()
                    self.assertEqual(stats.duplicate_programmes, 1)
                    self.assertEqual(len(retained), 1)
                    self.assertEqual(retained[0][3], "Episode")
                    self.assertEqual(retained[0][4], "Richer description")
                    self.assertEqual(json.loads(retained[0][5]), ["Cricket"])

    def test_runnable_row_floor_fails_before_source_and_preserves_public(self) -> None:
        approved = _mapping_row(
            server_id="server_1",
            stream_id="1",
            channel_name="Approved Channel",
            category_name="Entertainment",
            epg_id="Approved.test",
        )
        review = _mapping_row(
            server_id="server_1",
            stream_id="2",
            channel_name="Review Channel",
            category_name="Entertainment",
            epg_id="Review.test",
        )
        review["action"] = "REVIEW"

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mapping = root / "mapping.csv"
            authoritative = root / "authoritative.csv"
            manifest = root / "manifest.json"
            public = root / "public"
            public.mkdir()
            sentinel = public / "last-good.txt"
            sentinel.write_text("keep", encoding="utf-8")
            mapping_content = _mapping_bytes([approved, review])
            mapping.write_bytes(mapping_content)
            authoritative.write_bytes(mapping_content)
            validation = runner.validate_private_mapping_snapshots(
                mapping_content, mapping_content, {"server_1"}
            )
            manifest.write_text(
                json.dumps(runner.expected_mapping_snapshot_manifest(validation)),
                encoding="utf-8",
            )

            with self.assertRaisesRegex(
                runner.BuildError, "runnable-row truncation guard"
            ):
                runner.main(
                    [
                        "--mapping-file",
                        str(mapping),
                        "--mapping-authoritative-file",
                        str(authoritative),
                        "--mapping-snapshot-manifest",
                        str(manifest),
                        "--all-source-file",
                        str(root / "must-not-be-read.xml.gz"),
                        "--public-dir",
                        str(public),
                        "--work-dir",
                        str(root / "work"),
                        "--servers",
                        "server_1",
                        "--minimum-server-rows",
                        "server_1=2",
                    ]
                )
            self.assertEqual(sentinel.read_text(encoding="utf-8"), "keep")

    def test_review_action_never_enters_public_metadata_when_enabled(self) -> None:
        approved = _mapping_row(
            server_id="server_1",
            stream_id="1",
            channel_name="Approved Channel",
            category_name="Entertainment",
            epg_id="Approved.test",
        )
        review = _mapping_row(
            server_id="server_1",
            stream_id="2",
            channel_name="Private Review Channel",
            category_name="Punjabi Religious",
            epg_id="Review.test",
        )
        review["enabled"] = "TRUE"
        review["action"] = "REVIEW"
        disabled_review = _mapping_row(
            server_id="server_1",
            stream_id="3",
            channel_name="Disabled Private Review Channel",
            category_name="Punjabi Religious",
            epg_id="Disabled.Review.test",
        )
        disabled_review["enabled"] = "FALSE"
        disabled_review["action"] = "REVIEW"
        rows = runner.parse_mapping_csv(
            _mapping_bytes([approved, review, disabled_review]), {"server_1"}
        )

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            connection = runner.create_database(root / "stage.db")
            try:
                result = runner.write_metadata_json(
                    destination=root / "metadata.json.gz",
                    rows=rows,
                    connection=connection,
                    generated_at=FIXED_NOW,
                    mapping_sha256="fixture",
                    icon_overrides=runner.empty_icon_overrides(),
                    names_read_at=FIXED_NOW - 60,
                )
            finally:
                connection.close()
            payload = _read_gzip_json(root / "metadata.json.gz")

        self.assertEqual(payload["namesReadAt"], FIXED_NOW - 60)
        self.assertEqual(result["metadataStreams"], 1)
        self.assertIn("1", payload["streamMetadata"])
        self.assertNotIn("2", payload["streamMetadata"])
        self.assertNotIn("3", payload["streamMetadata"])


class ProviderEventTitleOverlayTests(unittest.TestCase):
    def test_only_same_slot_same_category_receives_current_provider_title(self) -> None:
        mapping_rows = [
            _mapping_row(
                server_id="server_3",
                stream_id="1",
                channel_name="(FLSP 001) | old event",
                category_name="|NA| USA FLO PPV",
                epg_id="Flo.Events.Dummy.us",
            ),
            _mapping_row(
                server_id="server_3",
                stream_id="2",
                channel_name="NFL | 03 - old game",
                category_name="|NA| USA NFL",
                epg_id="PPV.EVENTS.Dummy.us",
            ),
            _mapping_row(
                server_id="server_3",
                stream_id="3",
                channel_name="Ordinary Sports Channel",
                category_name="|NA| USA SPORTS",
                epg_id="Ordinary.Sports.test",
            ),
            _mapping_row(
                server_id="server_3",
                stream_id="4",
                channel_name="US (ESPN+ 004) | old match",
                category_name="|NA| USA ESPN+",
                epg_id="ESPN+.Dummy.us",
            ),
        ]
        parsed = runner.parse_mapping_csv(
            _mapping_bytes(mapping_rows), {"server_3"}
        )
        output = io.StringIO(newline="")
        writer = csv.DictWriter(
            output,
            fieldnames=(
                "server_id",
                "stream_id",
                "channel_name",
                "category_name",
            ),
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(
            [
                {
                    "server_id": "server_3",
                    "stream_id": "1",
                    "channel_name": "(FLSP 001) | bikes: Tour of Langkawi",
                    "category_name": "|NA| USA FLO PPV",
                },
                {
                    "server_id": "server_3",
                    "stream_id": "2",
                    "channel_name": "NFL | 03 - 1pm Patriots at Bills",
                    "category_name": "|NA| USA NFL",
                },
                {
                    "server_id": "server_3",
                    "stream_id": "3",
                    "channel_name": "Different Ordinary Sports Channel",
                    "category_name": "|NA| USA SPORTS",
                },
                {
                    "server_id": "server_3",
                    "stream_id": "4",
                    "channel_name": "US (ESPN+ 004) | category moved",
                    "category_name": "|NA| USA SPORTS",
                },
            ]
        )

        overlaid, summary = runner.apply_provider_event_title_overrides(
            parsed, output.getvalue().encode("utf-8"), {"server_3"}
        )

        by_stream = {row.stream_id: row for row in overlaid}
        self.assertEqual(
            by_stream["1"].channel_name,
            "(FLSP 001) | bikes: Tour of Langkawi",
        )
        self.assertEqual(
            by_stream["2"].channel_name,
            "NFL | 03 - 1pm Patriots at Bills",
        )
        self.assertEqual(by_stream["3"].channel_name, "Ordinary Sports Channel")
        self.assertEqual(
            by_stream["4"].channel_name, "US (ESPN+ 004) | old match"
        )
        self.assertEqual(summary["appliedRows"], 2)
        self.assertEqual(summary["families"], {"flosports": 1, "league_event": 1})

    def test_review_event_slots_receive_build_only_per_stream_guides(self) -> None:
        fixture_rows = []
        for stream_id, channel_name, category_name in (
            ("espn", "US (ESPN+ 001) | old event", "|NA| USA ESPN+"),
            ("nhl", "NHL | 01 - old game", "|NA| USA NHL"),
            ("mlb", "MLB 01: old game", "|NA| USA MLB"),
            ("flo", "(FLSP 001) | old event", "|NA| USA FLO PPV"),
            ("dazn", "US: DAZN PPV 01 - old fight", "|NA| USA DAZN PPV"),
        ):
            item = _mapping_row(
                server_id="server_3",
                stream_id=stream_id,
                channel_name=channel_name,
                category_name=category_name,
                epg_id="",
            )
            item.update({"enabled": "FALSE", "action": "REVIEW"})
            fixture_rows.append(item)

        ignored = _mapping_row(
            server_id="server_3",
            stream_id="ignored",
            channel_name="NHL | 99 - ignored",
            category_name="|NA| USA NHL",
            epg_id="",
        )
        ignored.update({"enabled": "FALSE", "action": "IGNORE"})
        fixture_rows.append(ignored)

        quarantined = _mapping_row(
            server_id="server_3",
            stream_id="quarantined",
            channel_name="MLB 99: quarantined",
            category_name="|NA| USA MLB",
            epg_id="",
        )
        quarantined.update({"enabled": "FALSE", "action": "REVIEW"})
        fixture_rows.append(quarantined)

        quarantined_linear = _mapping_row(
            server_id="server_3",
            stream_id="quarantined-linear",
            channel_name="USA - ORDINARY NEWS HD",
            category_name="|NA| USA NEWS",
            epg_id="",
        )
        quarantined_linear.update({"enabled": "FALSE", "action": "REVIEW"})
        fixture_rows.append(quarantined_linear)

        rows = runner.parse_mapping_csv(
            _mapping_bytes(fixture_rows), {"server_3"}, require_enabled_servers=False
        )
        rows = [
            replace(row, reason=runner.EFFECTIVE_QUARANTINE_REASON)
            if row.stream_id in {"quarantined", "quarantined-linear"}
            else row
            for row in rows
        ]

        current_names = {
            "espn": "US (ESPN+ 001) | Football: Good Morning",
            "nhl": "NHL | 01 - 7:30pm Penguins at Flyers",
            "mlb": "MLB 01: Phillies x Braves",
            "flo": "(FLSP 001) | bikes: Tour of Langkawi",
            "dazn": "US: DAZN PPV 01 - Championship Fight",
            "ignored": "NHL | 99 - ignored",
            "quarantined": "MLB 99: quarantined",
            "quarantined-linear": "USA - ORDINARY NEWS HD",
        }
        output = io.StringIO(newline="")
        writer = csv.DictWriter(
            output,
            fieldnames=("server_id", "stream_id", "channel_name", "category_name"),
            lineterminator="\n",
        )
        writer.writeheader()
        writer.writerows(
            {
                "server_id": "server_3",
                "stream_id": row.stream_id,
                "channel_name": current_names[row.stream_id],
                "category_name": row.category_name,
            }
            for row in rows
        )

        projected, summary = runner.apply_provider_event_title_overrides(
            rows, output.getvalue().encode("utf-8"), {"server_3"}
        )
        by_stream = {row.stream_id: row for row in projected}
        self.assertEqual(summary["runtimeSyntheticRows"], 6)
        self.assertEqual(
            summary["runtimeSyntheticFamilies"],
            {
                "dazn_ppv": 1,
                "flosports": 1,
                "league_event": 3,
                "us_espn_plus": 1,
            },
        )
        for stream_id in (
            "espn",
            "nhl",
            "mlb",
            "flo",
            "dazn",
            "quarantined",
        ):
            with self.subTest(stream_id=stream_id):
                row = by_stream[stream_id]
                self.assertTrue(row.runtime_eligible)
                self.assertTrue(row.uses_local_synthetic)
                self.assertEqual(
                    row.runtime_synthetic_reason,
                    runner.PROVIDER_EVENT_RUNTIME_REASON,
                )
                self.assertEqual(row.channel_name, current_names[stream_id])
        self.assertFalse(by_stream["ignored"].runtime_eligible)
        self.assertFalse(by_stream["quarantined-linear"].runtime_eligible)
        self.assertEqual(
            by_stream["quarantined"].reason,
            runner.PROVIDER_EVENT_RUNTIME_REASON,
        )

        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "events.sqlite3")
            try:
                stats = runner.insert_synthetic_guides(
                    connection=connection,
                    rows=projected,
                    window_start=FIXED_NOW,
                    window_end=FIXED_NOW + 86400,
                    reference_epoch=FIXED_NOW,
                )
                programme_titles = {
                    title
                    for (title,) in connection.execute(
                        "SELECT title FROM programmes"
                    )
                }
            finally:
                connection.close()
        self.assertEqual(stats.schedules, 6)
        self.assertTrue(any("Football: Good Morning" in title for title in programme_titles))
        self.assertTrue(
            any("phillies x braves" in title.casefold() for title in programme_titles)
        )
        self.assertFalse(any("Schedule unavailable" in title for title in programme_titles))


class ProviderPlaylistLinkingTests(unittest.TestCase):
    def _inventory(self, rows: list[dict[str, str]]) -> bytes:
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=(
            "server_id", "stream_id", "channel_name", "category_name",
            "provider_event_name_alias", "provider_event_epg_id_alias",
            "provider_event_name_aliases",
        ), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        return output.getvalue().encode("utf-8")

    def _review(self, stream_id: str, name: str, category: str) -> dict[str, str]:
        row = _mapping_row(
            server_id="server_3", stream_id=stream_id, channel_name=name,
            category_name=category, epg_id="",
        )
        row.update(enabled="FALSE", action="REVIEW")
        return row

    def test_playlist_name_and_tvg_id_point_at_current_slot_schedule(self) -> None:
        stored = "US (ESPN+ 001) | Fairways of Life Sep 16 10:00AM ET"
        playlist = "US (ESPN+ 001) | Football: Good Morning Sep 30 10:00AM ET"
        current = "US (ESPN+ 001) | Red vs Blue Oct 15 7:00PM ET"
        tvg_name = "US (ESPN+ 001) | Another older playlist label"
        rows = runner.parse_mapping_csv(_mapping_bytes([
            self._review("1324067", stored, "|NA| USA ESPN+"),
        ]), {"server_3"}, require_enabled_servers=False)
        projected, summary = runner.apply_provider_event_title_overrides(
            rows, self._inventory([{
                "server_id": "server_3", "stream_id": "1324067",
                "channel_name": current, "category_name": "|NA| USA ESPN+",
                "provider_event_name_alias": playlist,
                "provider_event_epg_id_alias": "provider.espn.slot001",
                "provider_event_name_aliases": json.dumps([playlist, tvg_name]),
            }]), {"server_3"},
        )
        self.assertEqual(summary["playlistAliasRows"], 1)
        reference = int(datetime(2026, 10, 15, 16, tzinfo=timezone.utc).timestamp())
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "stage.sqlite3")
            try:
                runner.insert_synthetic_guides(
                    connection=connection, rows=projected, window_start=reference,
                    window_end=reference + 86400, reference_epoch=reference,
                )
                entries, streams, _ = runner.build_xml_entries(
                    rows=projected, connection=connection,
                    schedule_stats=runner.load_schedule_stats(connection, reference),
                    icon_overrides=runner.empty_icon_overrides(),
                )
                for alias in (stored, playlist, tvg_name, current, "provider.espn.slot001"):
                    self.assertIn(alias, entries)
                    self.assertEqual(entries[alias].channel_key, projected[0].epg_id)
                self.assertEqual(streams, {"1324067"})
                self.assertNotIn("1324067", entries)
                titles = [value[0] for value in connection.execute("SELECT title FROM programmes")]
                self.assertTrue(any(title.startswith("Next game: Red vs Blue") for title in titles))
                self.assertTrue(any(title == "Live (scheduled): Red vs Blue" for title in titles))
                self.assertFalse(any("Good Morning" in title for title in titles))
            finally:
                connection.close()

    def test_unproven_playlist_aliases_cannot_cross_slots_or_linear_channels(self) -> None:
        fixtures = [
            ("wrong-slot", "NFL | 01 - old game", "|NA| USA NFL", "NFL | 02 - other game"),
            ("linear", "Ordinary News", "News", "NFL | 01 - other game"),
            ("invalid-id", "NFL | 03 - game", "|NA| USA NFL", "NFL | 03 - game"),
        ]
        rows = runner.parse_mapping_csv(_mapping_bytes([
            self._review(key, name, category) for key, name, category, _ in fixtures
        ]), {"server_3"}, require_enabled_servers=False)
        projected, summary = runner.apply_provider_event_title_overrides(
            rows, self._inventory([{
                "server_id": "server_3", "stream_id": key,
                "channel_name": name, "category_name": category,
                "provider_event_name_alias": alias,
                "provider_event_epg_id_alias": "x" * 301 if key == "invalid-id" else "Unrelated.test",
            } for key, name, category, alias in fixtures]), {"server_3"},
        )
        self.assertEqual(summary["playlistAliasRows"], 0)
        self.assertTrue(all(not row.provider_name_aliases for row in projected))
        self.assertTrue(all(not row.provider_epg_id_aliases for row in projected))
        self.assertFalse(projected[1].runtime_eligible)

    def test_exact_nba_descriptive_names_get_information_without_quarantine_bypass(self) -> None:
        name = "NBA Summer League Mavericks vs. Thunder jul 16"
        fixtures = [self._review(key, name, "|NA| USA NBA") for key in (
            "1", "2", "3", "4",
        )]
        fixtures[-1]["action"] = "IGNORE"
        rows = runner.parse_mapping_csv(
            _mapping_bytes(fixtures), {"server_3"}, require_enabled_servers=False,
        )
        rows[1] = replace(rows[1], reason=runner.EFFECTIVE_QUARANTINE_REASON)
        projected, _ = runner.apply_provider_event_title_overrides(
            rows, self._inventory([{
                "server_id": "server_3", "stream_id": row.stream_id,
                "channel_name": name.replace("Thunder", "Bulls") if row.stream_id == "3" else name,
                "category_name": "|NA| USA NBA",
                "provider_event_name_alias": name,
                "provider_event_epg_id_alias": f"nba.{row.stream_id}",
            } for row in rows]), {"server_3"},
        )
        self.assertTrue(projected[0].runtime_eligible)
        self.assertEqual(projected[0].provider_epg_id_aliases, ("nba.1",))
        self.assertTrue(all(not row.runtime_eligible for row in projected[1:]))
        self.assertTrue(all(not row.provider_epg_id_aliases for row in projected[1:3]))
        reference = int(datetime(2026, 10, 15, 16, tzinfo=timezone.utc).timestamp())
        event = runner.decode_synthetic_event_title(projected[0], reference_epoch=reference)
        self.assertIsNotNone(event)
        self.assertIsNone(event.start_epoch)
        title = runner.synthetic_programme_title(projected[0], reference_epoch=reference)
        self.assertIn("Mavericks", title)
        self.assertFalse(title.startswith(("Live", "Next")))

    def test_shared_playlist_tvg_id_is_not_assigned_to_one_arbitrary_event(self) -> None:
        fixtures = [self._review(str(slot), f"NFL | {slot:02} - game", "|NA| USA NFL")
                    for slot in (1, 2)]
        rows = runner.parse_mapping_csv(_mapping_bytes(fixtures), {"server_3"}, require_enabled_servers=False)
        projected, _ = runner.apply_provider_event_title_overrides(
            rows, self._inventory([{
                "server_id": row.server_id, "stream_id": row.stream_id,
                "channel_name": row.channel_name, "category_name": row.category_name,
                "provider_event_name_alias": row.channel_name,
                "provider_event_epg_id_alias": "Shared.NFL.Events",
            } for row in rows]), {"server_3"},
        )
        self.assertTrue(all(row.runtime_eligible for row in projected))
        self.assertTrue(all(not row.provider_epg_id_aliases for row in projected))

    def test_playlist_tvg_id_alias_cannot_replace_real_canonical_guide(self) -> None:
        event = self._review("1", "NFL | 01 - Eagles at Bears", "|NA| USA NFL")
        linear = _mapping_row(
            server_id="server_3", stream_id="2", channel_name="Real Sports",
            category_name="Sports", epg_id="Real.Sports.test",
        )
        rows = runner.parse_mapping_csv(_mapping_bytes([event, linear]), {"server_3"})
        projected, _ = runner.apply_provider_event_title_overrides(
            rows, self._inventory([{
                "server_id": "server_3", "stream_id": "1",
                "channel_name": event["channel_name"], "category_name": event["category_name"],
                "provider_event_name_alias": event["channel_name"],
                "provider_event_epg_id_alias": "Real.Sports.test",
            }]), {"server_3"},
        )
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "stage.sqlite3")
            try:
                runner.insert_synthetic_guides(
                    connection=connection, rows=projected, window_start=FIXED_NOW,
                    window_end=FIXED_NOW + 86400, reference_epoch=FIXED_NOW,
                )
                connection.execute("INSERT INTO channels VALUES ('epgshare01', 'Real.Sports.test', 'Real.Sports.test', 'Real Sports', '')")
                connection.execute(
                    "INSERT INTO programmes VALUES ('epgshare01', 'Real.Sports.test', ?, ?, 'Real match', '', '', '[]', 1, '{}')",
                    (FIXED_NOW, FIXED_NOW + 3600),
                )
                connection.commit()
                entries, _, _ = runner.build_xml_entries(
                    rows=projected, connection=connection,
                    schedule_stats=runner.load_schedule_stats(connection, FIXED_NOW),
                    icon_overrides=runner.empty_icon_overrides(),
                )
                self.assertEqual(entries["Real.Sports.test"].source_key, "epgshare01")
                self.assertEqual(entries["Real.Sports.test"].entry_type, "canonical_epg_id")
            finally:
                connection.close()

    def test_spacing_only_event_name_changes_keep_exact_playlist_alias(self) -> None:
        old = "NFL  | 01 - game"
        current = "NFL | 01 - game"
        rows = runner.parse_mapping_csv(_mapping_bytes([
            self._review("1", old, "|NA| USA NFL"),
        ]), {"server_3"}, require_enabled_servers=False)
        projected, _ = runner.apply_provider_event_title_overrides(
            rows, self._inventory([{
                "server_id": "server_3", "stream_id": "1", "channel_name": current,
                "category_name": "|NA| USA NFL",
            }]), {"server_3"},
        )
        self.assertEqual(projected[0].channel_name, current)
        self.assertIn(old, projected[0].provider_name_aliases)

    def test_historical_mlb_pipe_mapping_links_current_start_stop_label(self) -> None:
        old = "MLB 02 | Dodgers x Phillies start:2026-07-21 23:40:00 stop:2026-07-22 06:53:20"
        current = "MLB 02 : Brewers x Dodgers Start:2026-10-16 01:00:00 stop 2026-10-16 08:13:20"
        raw = _mapping_row(
            server_id="server_3", stream_id="801200", channel_name=old,
            category_name="|NA| USA MLB", epg_id="PPV.EVENTS.Dummy.us",
            source="dummy", epg_feed="DUMMY_CHANNELS",
        )
        raw["action"] = "AUTO_DUMMY"
        rows = runner.parse_mapping_csv(_mapping_bytes([raw]), {"server_3"})
        rows[0] = replace(rows[0], enabled=False, action="REVIEW",
                          reason=runner.EFFECTIVE_QUARANTINE_REASON)
        projected, _ = runner.apply_provider_event_title_overrides(
            rows, self._inventory([{
                "server_id": "server_3", "stream_id": "801200",
                "channel_name": current, "category_name": "|NA| USA MLB",
            }]), {"server_3"},
        )
        self.assertTrue(projected[0].runtime_eligible)
        self.assertIn(old, projected[0].provider_name_aliases)
        reference = int(datetime(2026, 10, 15, 17, tzinfo=timezone.utc).timestamp())
        decoded = runner.decode_synthetic_event_title(projected[0], reference_epoch=reference)
        self.assertEqual(decoded.name, "Brewers x Dodgers")
        self.assertEqual(decoded.start_epoch, int(datetime(2026, 10, 16, tzinfo=timezone.utc).timestamp()))
        self.assertEqual(decoded.time_label, "Oct 15, 2026 8:00 PM EDT")
        self.assertEqual(decoded.explicit_end_epoch - decoded.start_epoch, 26000)
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "mlb.sqlite3")
            try:
                runner.insert_synthetic_guides(
                    connection=connection, rows=projected, window_start=reference,
                    window_end=reference + 2 * 86400, reference_epoch=reference,
                )
                entries, streams, _ = runner.build_xml_entries(
                    rows=projected, connection=connection,
                    schedule_stats=runner.load_schedule_stats(connection, reference),
                    icon_overrides=runner.empty_icon_overrides(),
                )
                self.assertIn(current, entries)
                self.assertIn(old, entries)
                self.assertEqual(streams, {"801200"})
                titles = {item[0] for item in connection.execute("SELECT title FROM programmes")}
                self.assertTrue(any(title.startswith("Next game: Brewers x Dodgers on") for title in titles))
                self.assertIn("Live (scheduled): Brewers x Dodgers", titles)
                self.assertIn("No upcoming event announced", titles)
                live_rows = list(connection.execute(
                    "SELECT start_epoch, stop_epoch FROM programmes WHERE title = ?",
                    ("Live (scheduled): Brewers x Dodgers",),
                ))
                self.assertEqual(live_rows, [(decoded.start_epoch, decoded.explicit_end_epoch)])
            finally:
                connection.close()

    def test_server3_source_clock_does_not_shift_other_servers_or_explicit_et(self) -> None:
        raw = _mapping_row(
            server_id="server_3", stream_id="1",
            channel_name="MLB 02 : Brewers x Dodgers Start:2026-10-16 01:00:00 stop 2026-10-16 08:13:20",
            category_name="|NA| USA MLB", epg_id="PPV.EVENTS.Dummy.us",
            source="dummy", epg_feed="DUMMY_CHANNELS",
        )
        raw["action"] = "AUTO_DUMMY"
        row = runner.parse_mapping_csv(_mapping_bytes([raw]), {"server_3"})[0]
        reference = int(datetime(2026, 10, 15, 17, tzinfo=timezone.utc).timestamp())
        for server_id, expected_hour in (("server_1", 5), ("server_2", 5), ("server_3", 0)):
            with self.subTest(server=server_id):
                event = runner.decode_synthetic_event_title(replace(row, server_id=server_id), reference_epoch=reference)
                self.assertEqual(event.start_epoch, int(datetime(2026, 10, 16, expected_hour, tzinfo=timezone.utc).timestamp()))
        explicit = replace(row, channel_name=(
            "US (ESPN+ 001) | Red vs Blue Oct 15 7:00AM ET (2026-10-15 07:00:15)"
        ), category_name="|NA| USA ESPN+")
        event = runner.decode_synthetic_event_title(explicit, reference_epoch=reference)
        self.assertEqual(event.start_epoch, int(datetime(2026, 10, 15, 11, 0, 15, tzinfo=timezone.utc).timestamp()))
        self.assertEqual(event.time_label, "Oct 15, 2026 7:00 AM EDT")
        # The same slot name means the same moment on every server.
        reference = int(datetime(2026, 12, 24, 20, tzinfo=timezone.utc).timestamp())
        dated = replace(row, channel_name=(
            "US (ESPN+ 019) | Basketball: Spurs vs. Knicks (Spurs vs. Knicks) (2026-12-25 12:00:05)"
        ), category_name="|NA| USA ESPN+")
        for server_id in ("server_1", "server_2", "server_3"):
            with self.subTest(dated_slot=server_id):
                event = runner.decode_synthetic_event_title(replace(dated, server_id=server_id), reference_epoch=reference)
                self.assertEqual(event.start_epoch, int(datetime(2026, 12, 25, 17, 0, 5, tzinfo=timezone.utc).timestamp()))
                self.assertEqual(event.time_label, "Dec 25, 2026 12:00 PM EST")


class SyntheticGuideTests(unittest.TestCase):
    def _dummy_row(
        self,
        *,
        stream_id: str,
        channel_name: str,
        category_name: str,
        epg_id: str,
    ) -> runner.MappingRow:
        raw = _mapping_row(
            server_id="server_1",
            stream_id=stream_id,
            channel_name=channel_name,
            category_name=category_name,
            epg_id=epg_id,
            source="dummy",
            epg_feed="DUMMY_CHANNELS",
        )
        raw["action"] = "AUTO_DUMMY"
        return runner.parse_mapping_csv(
            _mapping_bytes([raw]), {"server_1"}
        )[0]

    def test_channel_derived_titles_are_specific_but_do_not_invent_details(self) -> None:
        reference_epoch = int(
            datetime(2026, 9, 18, 12, 0, tzinfo=timezone.utc).timestamp()
        )
        fixtures = (
            (
                "HINDI-MOVIES 27 HD",
                "HINDI | MOVIES 24/7",
                "Movie.Dummy.us",
                "Hindi Movies",
            ),
            (
                "HINDI-ACTION ADVENTURE MOVIES HD",
                "HINDI | MOVIES 24/7",
                "Movie.Dummy.us",
                "Action & Adventure Movies",
            ),
            (
                "AKHIL HD",
                "PUNJABI | SINGERS 24/7",
                "24.7.Dummy.us",
                "Akhil Songs",
            ),
            (
                "AMAN HAYER HD",
                "PUNJABI | SINGERS 24/7",
                "24.7.Dummy.us",
                "Aman Hayer Songs",
            ),
            (
                "B PAARK",
                "PUNJABI | SINGERS 24/7",
                "24.7.Dummy.us",
                "B Paark Songs",
            ),
            (
                "PPV EVENT 09: UAE Warriors 65 (11.15 9:00 AM ET)",
                "PPV (LIVE ONLY MATCH TIME)",
                "PPV.EVENTS.Dummy.us",
                "UAE Warriors 65 (11.15 9:00 AM ET)",
            ),
            (
                "US (ESPN+ 001) | the Memorial Tournament presented by Workday",
                "SPORTS | ESPN+",
                "PPV.EVENTS.Dummy.us",
                "The Memorial Tournament Presented by Workday",
            ),
            (
                "PPV EVENT 02: Championship Fight (2026-09-18 20:30:00)",
                "PPV (LIVE ONLY MATCH TIME)",
                "PPV.EVENTS.Dummy.us",
                "Next event: Championship Fight on Sep 18, 2026 8:30 PM EDT",
            ),
            (
                "PPV EVENT 03: Placeholder Fight (2098-01-01 00:00:00)",
                "PPV (LIVE ONLY MATCH TIME)",
                "PPV.EVENTS.Dummy.us",
                "Placeholder Fight",
            ),
            (
                "PPV EVENT 04",
                "PPV (LIVE ONLY MATCH TIME)",
                "PPV.EVENTS.Dummy.us",
                "Event To Be Announced",
            ),
            (
                "US (ESPN+ 099) |",
                "SPORTS | ESPN+",
                "PPV.EVENTS.Dummy.us",
                "Event To Be Announced",
            ),
            (
                "CA | CFL 01:",
                "PPV (LIVE ONLY MATCH TIME)",
                "PPV.EVENTS.Dummy.us",
                "Event To Be Announced",
            ),
            (
                "LIVE EVENT 01 - NO EVENT",
                "PPV (LIVE ONLY MATCH TIME)",
                "PPV.EVENTS.Dummy.us",
                "No Event Scheduled",
            ),
            (
                "XXX: Fake Taxi FHD",
                "FOR Adults",
                "Adult.Programming.Dummy.us",
                "Adult Programming",
            ),
            (
                "ΡORN Movies HD",
                "Movies 24/7",
                "Adult.Programming.Dummy.us",
                "Adult Programming",
            ),
        )
        for index, (channel, category, epg_id, expected) in enumerate(fixtures):
            with self.subTest(channel=channel):
                row = self._dummy_row(
                    stream_id=str(index + 1),
                    channel_name=channel,
                    category_name=category,
                    epg_id=epg_id,
                )
                self.assertEqual(
                    runner.synthetic_programme_title(
                        row,
                        reference_epoch=reference_epoch,
                    ),
                    expected,
                )

    def test_generic_synthetic_title_uses_only_cleaned_channel_name(self) -> None:
        generic = self._dummy_row(
            stream_id="generic",
            channel_name="DSTV Super Motorsport FHD",
            category_name="Sports Africa",
            epg_id="Synthetic.Channel.local",
        )
        self.assertEqual(
            runner.synthetic_programme_classification(generic),
            "channelName",
        )
        self.assertEqual(
            runner.synthetic_programme_title(generic, reference_epoch=FIXED_NOW),
            "DSTV Super Motorsport",
        )

        continuous = self._dummy_row(
            stream_id="continuous",
            channel_name="Motorsport Archive HD",
            category_name="Sports 24/7",
            epg_id="24.7.Dummy.us",
        )
        self.assertEqual(
            runner.synthetic_programme_classification(continuous),
            "continuous24x7",
        )
        self.assertEqual(
            runner.synthetic_programme_title(
                continuous, reference_epoch=FIXED_NOW
            ),
            "Motorsport Archive",
        )

    def test_retired_unavailable_title_is_cleaned_at_public_output_boundary(self) -> None:
        self.assertEqual(
            runner.output_programme_title(
                "Schedule unavailable — USA - NEWS HD", "Fallback Channel"
            ),
            "News",
        )
        self.assertEqual(
            runner.output_programme_title(
                "Schedule unavailable", "USA - BBC AMERICA HD"
            ),
            "BBC America",
        )
        for title in ("Channel No Longer Available", "The Schedule Is Not Available",
                      "TV guide is not available", "No Data"):
            self.assertEqual(runner.output_programme_title(title, "USA - BBC AMERICA HD"), "BBC America")
        self.assertEqual(
            runner.output_programme_title("Real Programme", "Fallback Channel"),
            "Real Programme",
        )
        self.assertEqual(
            runner.output_programme_title("blue Sport 1 Live(lang=)", "CH| BLUE SPORT LIVE 1"), "blue Sport 1 Live")

    def test_server3_event_and_24x7_names_become_truthful_guide_titles(self) -> None:
        fixtures = (
            (
                "USA - BIG BROTHER CAMERA 1",
                "|NA| USA GENERAL",
                "PPV.EVENTS.Dummy.us",
                "event",
                "Big Brother Camera 1",
            ),
            (
                "US (ESPN+ 003) | Villanova vs Creighton",
                "|NA| USA ESPN+",
                "ESPN+.Dummy.us",
                "event",
                "Villanova vs Creighton",
            ),
            (
                "NFL | 03 - 1pm Patriots at Bills",
                "|NA| USA NFL",
                "PPV.EVENTS.Dummy.us",
                "event",
                "Patriots at Bills (1 PM, date not given)",
            ),
            (
                "(FLSP 001) | bikes: Tour of Langkawi",
                "|NA| USA FLO PPV",
                "Flo.Events.Dummy.us",
                "event",
                "Bikes: Tour of Langkawi",
            ),
            (
                "UK - BLEACHERS REPORT NBA 1",
                "|UK| PPV EVENTS",
                "PPV.EVENTS.Dummy.us",
                "event",
                "Bleachers Report NBA 1",
            ),
            (
                "##### [UK] 24/7 FLEX #####",
                "|UK| 24/7 FLEX",
                "24.7.Dummy.us",
                "continuous24x7",
                "Flex",
            ),
            (
                "ENG - 24/7 THE CAROL BURNETT SHOW",
                "|NA| 24/7 ENGLISH",
                "24.7.Dummy.us",
                "continuous24x7",
                "The Carol Burnett Show",
            ),
            (
                "UK - WILL FERRELL MOVIES",
                "|UK| 24/7 FLEX",
                "24.7.Dummy.us",
                "movie",
                "Will Ferrell Movies",
            ),
        )
        for index, (channel, category, epg_id, classification, title) in enumerate(
            fixtures, start=1
        ):
            with self.subTest(channel=channel):
                row = self._dummy_row(
                    stream_id=f"server3-{index}",
                    channel_name=channel,
                    category_name=category,
                    epg_id=epg_id,
                )
                self.assertEqual(
                    runner.synthetic_programme_classification(row), classification
                )
                self.assertEqual(
                    runner.synthetic_programme_title(
                        row, reference_epoch=FIXED_NOW
                    ),
                    title,
                )

    def test_event_time_formatting_is_eastern_and_dst_aware(self) -> None:
        row = self._dummy_row(
            stream_id="summer-event",
            channel_name="PPV EVENT 01: Summer Showcase (07.15 9:00 AM ET)",
            category_name="PPV (LIVE ONLY MATCH TIME)",
            epg_id="PPV.EVENTS.Dummy.us",
        )
        reference = int(
            datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc).timestamp()
        )
        decoded = runner.decode_synthetic_event_title(
            row,
            reference_epoch=reference,
        )
        self.assertIsNotNone(decoded)
        assert decoded is not None
        self.assertEqual(decoded.name, "Summer Showcase")
        self.assertEqual(decoded.time_label, "Jul 15, 2026 9:00 AM EDT")
        self.assertEqual(
            datetime.fromtimestamp(decoded.start_epoch, tz=timezone.utc),
            datetime(2026, 7, 15, 13, 0, tzinfo=timezone.utc),
        )

        explicit_year = self._dummy_row(
            stream_id="summer-event-with-year",
            channel_name="PPV EVENT 03: Summer Final (2026-07-15 09:00:00 ET)",
            category_name="PPV (LIVE ONLY MATCH TIME)",
            epg_id="PPV.EVENTS.Dummy.us",
        )
        decoded_explicit = runner.decode_synthetic_event_title(
            explicit_year,
            reference_epoch=reference,
        )
        self.assertIsNotNone(decoded_explicit)
        assert decoded_explicit is not None
        self.assertEqual(decoded_explicit.time_label, "Jul 15, 2026 9:00 AM EDT")
        self.assertEqual(
            datetime.fromtimestamp(decoded_explicit.start_epoch, tz=timezone.utc),
            datetime(2026, 7, 15, 13, 0, tzinfo=timezone.utc),
        )

        mismatched_zone = self._dummy_row(
            stream_id="summer-event-wrong-zone",
            channel_name="PPV EVENT 04: Bad Clock (2026-07-15 09:00:00 EST)",
            category_name="PPV (LIVE ONLY MATCH TIME)",
            epg_id="PPV.EVENTS.Dummy.us",
        )
        rejected = runner.decode_synthetic_event_title(
            mismatched_zone,
            reference_epoch=reference,
        )
        self.assertIsNotNone(rejected)
        assert rejected is not None
        self.assertEqual(rejected.name, "Bad Clock")
        self.assertEqual(rejected.time_label, "")
        self.assertIsNone(rejected.start_epoch)

        rollover = self._dummy_row(
            stream_id="new-year-event",
            channel_name="PPV EVENT 02: New Year Showcase (01.02 8:00 PM ET)",
            category_name="PPV (LIVE ONLY MATCH TIME)",
            epg_id="PPV.EVENTS.Dummy.us",
        )
        december_reference = int(
            datetime(2026, 12, 30, 12, 0, tzinfo=timezone.utc).timestamp()
        )
        decoded_rollover = runner.decode_synthetic_event_title(
            rollover,
            reference_epoch=december_reference,
        )
        self.assertIsNotNone(decoded_rollover)
        assert decoded_rollover is not None
        self.assertEqual(decoded_rollover.time_label, "Jan 2, 2027 8:00 PM EST")
        self.assertEqual(
            datetime.fromtimestamp(decoded_rollover.start_epoch, tz=timezone.utc),
            datetime(2027, 1, 3, 1, 0, tzinfo=timezone.utc),
        )

    def test_generic_dummy_id_gets_per_stream_day_blocks_and_xml_safe_title(self) -> None:
        rows = [
            self._dummy_row(
                stream_id="27",
                channel_name="HINDI-MOVIES 27 HD",
                category_name="HINDI | MOVIES 24/7",
                epg_id="Movie.Dummy.us",
            ),
            self._dummy_row(
                stream_id="28",
                channel_name="Rock & Roll <Live> HD",
                category_name="PUNJABI | SINGERS 24/7",
                epg_id="Movie.Dummy.us",
            ),
        ]
        self.assertNotEqual(rows[0].source_key, rows[1].source_key)
        self.assertNotEqual(rows[0].schedule_key, rows[1].schedule_key)
        self.assertTrue(rows[0].schedule_key.startswith("DUMMY_CHANNELS::"))

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            connection = runner.create_database(root / "synthetic.sqlite3")
            try:
                stats = runner.insert_synthetic_guides(
                    connection=connection,
                    rows=rows,
                    window_start=FIXED_NOW - 3600,
                    window_end=FIXED_NOW + 2 * 86400,
                )
                self.assertEqual(stats.schedules, 2)
                self.assertEqual(stats.block_hours, 24)
                durations = {
                    int(stop) - int(start)
                    for start, stop in connection.execute(
                        "SELECT start_epoch, stop_epoch FROM programmes"
                    )
                }
                self.assertEqual(durations, {24 * 3600})
                titles = {
                    str(source): str(title)
                    for source, title in connection.execute(
                        "SELECT source_key, title FROM programmes GROUP BY source_key, title"
                    )
                }
                self.assertEqual(titles[rows[0].source_key], "Hindi Movies")
                self.assertEqual(
                    titles[rows[1].source_key], "Rock & Roll <Live> Songs"
                )

                schedule_stats = runner.load_schedule_stats(connection, FIXED_NOW)
                entries, streams, conflicts = runner.build_xml_entries(
                    rows=rows,
                    connection=connection,
                    schedule_stats=schedule_stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
                self.assertEqual(streams, {"27", "28"})
                self.assertFalse(conflicts)
                output = root / "synthetic.xml.gz"
                runner.write_tivimate_xmltv(
                    destination=output,
                    entries=entries,
                    connection=connection,
                    window_start=FIXED_NOW - 3600,
                )
            finally:
                connection.close()

            with gzip.open(output, "rt", encoding="utf-8") as handle:
                xml = handle.read()
            parsed = ET.fromstring(xml)
            self.assertTrue(parsed.findall("programme"))
            self.assertIn("Rock &amp; Roll &lt;Live&gt; Songs", xml)

    def test_real_schedule_wins_same_name_collision_with_synthetic_guide(self) -> None:
        dummy = self._dummy_row(
            stream_id="dummy",
            channel_name="Shared Channel",
            category_name="24/7 Entertainment",
            epg_id="24.7.Dummy.us",
        )
        real = runner.parse_mapping_csv(
            _mapping_bytes(
                [
                    _mapping_row(
                        server_id="server_1",
                        stream_id="real",
                        channel_name="Shared Channel",
                        category_name="Entertainment",
                        epg_id="Shared.Real.us2",
                    )
                ]
            ),
            {"server_1"},
        )[0]
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "collision.sqlite3")
            try:
                runner.insert_synthetic_guides(
                    connection=connection,
                    rows=[dummy],
                    window_start=FIXED_NOW - 3600,
                    window_end=FIXED_NOW + 7 * 86400,
                    reference_epoch=FIXED_NOW,
                )
                connection.execute(
                    "INSERT INTO channels VALUES (?, ?, ?, ?, '')",
                    (
                        real.source_key,
                        real.epg_id,
                        real.epg_id,
                        real.channel_name,
                    ),
                )
                connection.execute(
                    "INSERT INTO programmes VALUES (?, ?, ?, ?, ?, '', '', '[]', ?, '{}')",
                    (
                        real.source_key,
                        real.epg_id,
                        FIXED_NOW - 1800,
                        FIXED_NOW + 3600,
                        "Verified Real Programme",
                        10,
                    ),
                )
                connection.commit()
                schedule_stats = runner.load_schedule_stats(connection, FIXED_NOW)
                entries, streams, _conflicts = runner.build_xml_entries(
                    rows=[dummy, real],
                    connection=connection,
                    schedule_stats=schedule_stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
            finally:
                connection.close()
        self.assertEqual(streams, {"dummy", "real"})
        self.assertEqual(entries["Shared Channel"].source_key, "epgshare01")
        self.assertEqual(entries["Shared Channel"].channel_key, "Shared.Real.us2")

    def test_duplicate_dummy_names_keep_unique_xmltv_stream_identities(self) -> None:
        rows = [
            self._dummy_row(
                stream_id=stream_id,
                channel_name="Duplicate Movie Channel",
                category_name="Movies 24/7",
                epg_id="Movie.Dummy.us",
            )
            for stream_id in ("one", "two")
        ]
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "duplicates.sqlite3")
            try:
                runner.insert_synthetic_guides(
                    connection=connection,
                    rows=rows,
                    window_start=FIXED_NOW - 3600,
                    window_end=FIXED_NOW + 86400,
                    reference_epoch=FIXED_NOW,
                )
                schedule_stats = runner.load_schedule_stats(connection, FIXED_NOW)
                entries, streams, _conflicts = runner.build_xml_entries(
                    rows=rows,
                    connection=connection,
                    schedule_stats=schedule_stats,
                    icon_overrides=runner.empty_icon_overrides(),
                )
            finally:
                connection.close()

        self.assertEqual(streams, {"one", "two"})
        self.assertIn("Duplicate Movie Channel", entries)
        for row in rows:
            self.assertIn(row.schedule_key, entries)
            self.assertEqual(entries[row.schedule_key].source_key, row.source_key)

    def test_exact_time_event_has_bounded_pre_event_and_post_event_blocks(self) -> None:
        row = self._dummy_row(
            stream_id="timed-event",
            channel_name="PPV EVENT 07: Championship Fight (2026-09-18 20:30:00 ET)",
            category_name="PPV (LIVE ONLY MATCH TIME)",
            epg_id="PPV.EVENTS.Dummy.us",
        )
        reference = int(
            datetime(2026, 9, 18, 12, 0, tzinfo=timezone.utc).timestamp()
        )
        event_start = int(
            datetime(2026, 9, 19, 0, 30, tzinfo=timezone.utc).timestamp()
        )
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "event.sqlite3")
            try:
                runner.insert_synthetic_guides(
                    connection=connection,
                    rows=[row],
                    window_start=int(
                        datetime(2026, 9, 18, tzinfo=timezone.utc).timestamp()
                    ),
                    window_end=int(
                        datetime(2026, 9, 21, tzinfo=timezone.utc).timestamp()
                    ),
                    reference_epoch=reference,
                )
                programmes = connection.execute(
                    "SELECT start_epoch, stop_epoch, title FROM programmes "
                    "ORDER BY start_epoch"
                ).fetchall()
            finally:
                connection.close()

        self.assertTrue(programmes)
        self.assertTrue(
            all(left[1] == right[0] for left, right in zip(programmes, programmes[1:]))
        )
        event_rows = [item for item in programmes if item[0] == event_start]
        self.assertEqual(
            event_rows,
            [
                (
                    event_start,
                    event_start + 6 * 3600,
                    "Live (scheduled): Championship Fight",
                )
            ],
        )
        self.assertTrue(
            all(
                title.startswith("Next event: ")
                for _start, stop, title in programmes
                if stop <= event_start
            )
        )
        self.assertTrue(
            all(
                title == "No upcoming event announced"
                for start, _stop, title in programmes
                if start >= event_start + 6 * 3600
            )
        )

    def test_review_and_disabled_dummy_rows_never_get_synthetic_programmes(self) -> None:
        active = _mapping_row(
            server_id="server_1",
            stream_id="active",
            channel_name="Active Loop",
            category_name="24/7 Entertainment",
            epg_id="24.7.Dummy.us",
            source="dummy",
            epg_feed="DUMMY_CHANNELS",
        )
        active["action"] = "AUTO_DUMMY"
        review = {
            **active,
            "stream_id": "review",
            "channel_name": "Private Review Sentinel",
            "action": "REVIEW",
            "enabled": "TRUE",
        }
        disabled = {
            **active,
            "stream_id": "disabled",
            "channel_name": "Disabled Sentinel",
            "enabled": "FALSE",
        }
        rows = runner.parse_mapping_csv(
            _mapping_bytes([active, review, disabled]), {"server_1"}
        )
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "eligibility.sqlite3")
            try:
                stats = runner.insert_synthetic_guides(
                    connection=connection,
                    rows=rows,
                    window_start=FIXED_NOW,
                    window_end=FIXED_NOW + 86400,
                    reference_epoch=FIXED_NOW,
                )
                source_ids = {
                    value
                    for (value,) in connection.execute(
                        "SELECT source_channel_id FROM channels"
                    )
                }
            finally:
                connection.close()
        self.assertEqual(stats.schedules, 1)
        self.assertEqual(source_ids, {f"synthetic:{rows[0].synthetic_identity}"})

    def test_default_blocks_are_bounded_at_production_dummy_scale(self) -> None:
        base = self._dummy_row(
            stream_id="0",
            channel_name="Continuous Loop 0",
            category_name="24/7 Entertainment",
            epg_id="24.7.Dummy.us",
        )
        rows = [
            replace(
                base,
                row_number=index + 2,
                stream_id=str(index),
                channel_name=f"Continuous Loop {index}",
                canonical_name=f"Continuous Loop {index}",
            )
            for index in range(12_879)
        ]
        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "scale.sqlite3")
            try:
                stats = runner.insert_synthetic_guides(
                    connection=connection,
                    rows=rows,
                    window_start=FIXED_NOW - 3 * 86400,
                    window_end=FIXED_NOW + 7 * 86400,
                    reference_epoch=FIXED_NOW,
                )
            finally:
                connection.close()
        self.assertEqual(stats.schedules, 12_879)
        self.assertEqual(stats.block_hours, 24)
        self.assertLess(stats.programme_rows, runner.MAX_SYNTHETIC_PROGRAMME_ROWS)

        with tempfile.TemporaryDirectory() as temporary:
            connection = runner.create_database(Path(temporary) / "unsafe.sqlite3")
            try:
                with self.assertRaisesRegex(runner.BuildError, "between 4 and 24"):
                    runner.insert_synthetic_guides(
                        connection=connection,
                        rows=[base],
                        window_start=FIXED_NOW,
                        window_end=FIXED_NOW + 86400,
                        block_hours=1,
                    )
            finally:
                connection.close()


class GuideCoverageTests(unittest.TestCase):
    def _rows(self) -> list[runner.MappingRow]:
        epgshare = _mapping_row(
            server_id="server_2",
            stream_id="epgshare",
            channel_name="EPGShare Channel",
            category_name="General",
            epg_id="EPGShare.test",
        )
        panel = _mapping_row(
            server_id="server_2",
            stream_id="panel",
            channel_name="Native Channel",
            category_name="General",
            epg_id="Panel.test",
            source="panel",
            epg_feed="server xmltv.php",
        )
        synthetic = _mapping_row(
            server_id="server_2",
            stream_id="synthetic",
            channel_name="Generic Local Channel",
            category_name="General",
            epg_id="Synthetic.Channel.local",
            source="dummy",
            epg_feed="DUMMY_CHANNELS",
        )
        synthetic["action"] = "AUTO_DUMMY"
        ignored = _mapping_row(
            server_id="server_2",
            stream_id="ignored",
            channel_name="Category Heading",
            category_name="Decoration",
            epg_id="Ignored.test",
        )
        ignored.update({"action": "IGNORE", "enabled": "FALSE"})
        quarantined = _mapping_row(
            server_id="server_2",
            stream_id="quarantined",
            channel_name="Quarantined Channel",
            category_name="General",
            epg_id="Quarantined.test",
        )
        quarantined.update({"action": "REVIEW", "enabled": "FALSE"})
        disabled_review = _mapping_row(
            server_id="server_2",
            stream_id="disabled-review",
            channel_name="Disabled Review Channel",
            category_name="General",
            epg_id="Disabled.test",
        )
        disabled_review.update({"action": "REVIEW", "enabled": "FALSE"})
        missing = _mapping_row(
            server_id="server_2",
            stream_id="missing",
            channel_name="Mapped Without Programmes",
            category_name="General",
            epg_id="Missing.test",
        )
        parsed = runner.parse_mapping_csv(
            _mapping_bytes(
                [
                    epgshare,
                    panel,
                    synthetic,
                    ignored,
                    quarantined,
                    disabled_review,
                    missing,
                ]
            ),
            {"server_2"},
        )
        return [
            replace(row, reason=runner.EFFECTIVE_QUARANTINE_REASON)
            if row.stream_id == "quarantined"
            else row
            for row in parsed
        ]

    def test_all_loaded_rows_are_reconciled_across_three_denominators(self) -> None:
        coverage = runner.build_guide_coverage(
            self._rows(),
            {"epgshare", "panel", "synthetic"},
            scope="server_2",
        )
        self.assertEqual(
            coverage["denominators"],
            {
                "literalLoadedMappingRows": 7,
                "channelRowsExcludingIgnoredNonChannels": 6,
                "actionableNonQuarantinedRows": 4,
            },
        )
        self.assertEqual(
            coverage["counts"],
            {
                "verifiedEpgShareReal": 1,
                "nativePanelReal": 1,
                "localSynthetic": 1,
                "realGuide": 2,
                "usefulGuide": 3,
                "ignoredNonChannel": 1,
                "uncovered": 3,
                "quarantinedReview": 1,
                "disabledReview": 1,
                "otherUncovered": 1,
                "actionableUncovered": 1,
            },
        )
        self.assertEqual(
            coverage["percentages"]["ofLiteralLoadedMappingRows"][
                "usefulGuide"
            ],
            42.86,
        )
        self.assertEqual(
            coverage["percentages"][
                "ofChannelRowsExcludingIgnoredNonChannels"
            ]["usefulGuide"],
            50.0,
        )
        self.assertEqual(
            coverage["percentages"]["ofActionableNonQuarantinedRows"][
                "usefulGuide"
            ],
            75.0,
        )
        self.assertEqual(
            coverage["localSyntheticClasses"]["channelName"][
                "count"
            ],
            1,
        )
        self.assertTrue(all(coverage["reconciliation"].values()))

    def test_programme_stream_absent_from_mapping_is_rejected(self) -> None:
        with self.assertRaisesRegex(
            runner.BuildError, "programme streams absent"
        ):
            runner.build_guide_coverage(
                self._rows(), {"not-loaded"}, scope="server_2"
            )


class StreamingBuildIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._temporary = tempfile.TemporaryDirectory()
        cls.root = Path(cls._temporary.name)
        cls.mapping_path = cls.root / "mapping.csv"
        cls.all_source_path = cls.root / "all-sources.xml.gz"
        cls.panel_source_path = cls.root / "server-2-panel.xml.gz"

        cls.mapping_path.write_bytes(
            _mapping_bytes(
                [
                    _mapping_row(
                        server_id="server_1",
                        stream_id="101",
                        channel_name="PTC Punjabi Gurbani",
                        category_name="Punjabi Religious",
                        epg_id="Gurbani.Punjabi.test",
                        source="epgshare01",
                        epg_feed="ALL_SOURCES1",
                    ),
                    _mapping_row(
                        server_id="server_1",
                        stream_id="102",
                        channel_name="Legacy Native Collision",
                        category_name="Sports",
                        epg_id="Collision.test",
                        source="panel",
                        epg_feed="server xmltv.php",
                    ),
                    _mapping_row(
                        server_id="server_1",
                        stream_id="103",
                        channel_name="Punjabi Movie Loop",
                        category_name="Punjabi 24/7 Movies",
                        epg_id="Movie.Dummy.us",
                        source="dummy",
                        epg_feed="DUMMY_CHANNELS",
                    ),
                    _mapping_row(
                        server_id="server_2",
                        stream_id="202",
                        channel_name="Willow Punjabi Cricket",
                        category_name="Punjabi Sports",
                        epg_id="Willow.Punjabi.test",
                        source="panel",
                        epg_feed="server xmltv.php",
                    ),
                    {
                        **_mapping_row(
                            server_id="server_1",
                            stream_id="review-enabled-private-stream-v1",
                            channel_name="Enabled Private Review Sentinel V1",
                            category_name="Private Review Category",
                            epg_id="Enabled.Private.Review.Sentinel.v1",
                        ),
                        "enabled": "TRUE",
                        "action": "REVIEW",
                    },
                    {
                        **_mapping_row(
                            server_id="server_1",
                            stream_id="review-disabled-private-stream-v1",
                            channel_name="Disabled Private Review Sentinel V1",
                            category_name="Private Review Category",
                            epg_id="Disabled.Private.Review.Sentinel.v1",
                            source="panel",
                            epg_feed="server xmltv.php",
                        ),
                        "enabled": "FALSE",
                        "action": "REVIEW",
                    },
                ]
            )
        )

        start = _xmltv_time(FIXED_NOW - 1_800)
        stop = _xmltv_time(FIXED_NOW + 3_600)
        all_source = f'''<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="Gurbani.Punjabi.test">
    <display-name>EPGShare Gurbani</display-name>
    <icon src="https://logos.example/gurbani.png"/>
  </channel>
  <channel id="Willow.Punjabi.test">
    <display-name>EPGShare Cricket Decoy</display-name>
  </channel>
  <channel id="Collision.test">
    <display-name>Unrelated EPGShare Collision</display-name>
  </channel>
  <channel id="Movie.Dummy.us">
    <display-name>Movie Dummy</display-name>
  </channel>
  <programme channel="Gurbani.Punjabi.test" start="{start}" stop="{stop}">
    <title>EPGShare Sikh Programme</title>
    <category>Religion</category>
  </programme>
  <programme channel="Willow.Punjabi.test" start="{start}" stop="{stop}">
    <title>EPGShare Cricket Decoy Programme</title>
  </programme>
  <programme channel="Collision.test" start="{start}" stop="{stop}">
    <title>Unrelated EPGShare Collision Programme</title>
  </programme>
  <programme channel="Movie.Dummy.us" start="{start}" stop="{stop}">
    <title>Movie programming</title>
  </programme>
</tv>
'''
        panel_source = f'''<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE tv SYSTEM "xmltv.dtd">
<tv>
  <channel id="Gurbani.Punjabi.test">
    <display-name>Native Server One Decoy</display-name>
  </channel>
  <channel id="Willow.Punjabi.test">
    <display-name>Native Willow</display-name>
    <icon src="https://logos.example/willow.png"/>
  </channel>
  <channel id="Collision.test">
    <display-name>Native Server One Collision</display-name>
  </channel>
  <programme channel="Gurbani.Punjabi.test" start="{start}" stop="{stop}">
    <title>Native Server One Decoy Programme</title>
  </programme>
  <programme channel="Willow.Punjabi.test" start="{start}" stop="{stop}">
    <title>Native Panel Cricket Programme</title>
    <category>Cricket</category>
  </programme>
  <programme channel="Collision.test" start="{start}" stop="{stop}">
    <title>Native Server One Collision Programme</title>
  </programme>
</tv>
'''
        _write_deterministic_gzip(cls.all_source_path, all_source)
        _write_deterministic_gzip(cls.panel_source_path, panel_source)

        cls.public_dirs: list[Path] = []
        for build_number in (1, 2):
            public_dir = cls.root / f"public-{build_number}"
            work_dir = cls.root / f"work-{build_number}"
            arguments = [
                "--mapping-file",
                str(cls.mapping_path),
                "--all-source-file",
                str(cls.all_source_path),
                "--panel-file",
                f"server_2={cls.panel_source_path}",
                "--public-dir",
                str(public_dir),
                "--work-dir",
                str(work_dir),
                "--icon-config",
                str(cls.root / "no-icon-overrides.csv"),
                "--servers",
                "server_1",
                "server_2",
                "--now-epoch",
                str(FIXED_NOW),
            ]
            # The legacy Server 1 row requests panel data. Supplying only
            # Server 2's fixture must never cause a Server 1 download attempt.
            with mock.patch.object(
                runner,
                "download_panel_xmltv",
                side_effect=AssertionError("unexpected native panel download"),
            ):
                result = runner.main(arguments)
            if result != 0:
                raise AssertionError(f"fixture build returned {result}")
            cls.public_dirs.append(public_dir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._temporary.cleanup()

    def test_live_sports_feed_is_published_and_linked(self) -> None:
        public = self.public_dirs[0]
        for server_id in ("server_1", "server_2"):
            with self.subTest(server_id=server_id):
                path = public / f"EPG/{server_id}_live_sports.json"
                payload = path.read_bytes()
                feed = json.loads(payload)
                self.assertEqual(feed["schemaVersion"], 1)
                self.assertEqual(feed["kind"], "skytv-live-sports")
                self.assertEqual(feed["serverId"], server_id)
                self.assertEqual(feed["generatedAt"], FIXED_NOW)
                self.assertIsInstance(feed["events"], list)
                manifest = json.loads(
                    (public / f"EPG/{server_id}_epg_manifest.json").read_text(
                        encoding="utf-8"
                    )
                )
                self.assertEqual(manifest["liveSportsFile"], path.name)
                self.assertEqual(manifest["liveSportsSchemaVersion"], 1)
                self.assertEqual(
                    manifest["liveSportsSha256"], hashlib.sha256(payload).hexdigest()
                )
                self.assertEqual(manifest["liveSportsEvents"], len(feed["events"]))
                self.assertNotIn("://", payload.decode("utf-8"))
        index = json.loads((public / "EPG/index.json").read_text(encoding="utf-8"))
        self.assertTrue(all(
            build["liveSportsFile"] == f"EPG/{build['serverId']}_live_sports.json"
            for build in index["builds"]
        ))

    def test_published_output_meets_data_contract(self) -> None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
        import check_contracts

        for public in self.public_dirs:
            with self.subTest(public=public.name):
                findings, summaries = check_contracts.run("public", public, 300)
                self.assertEqual(findings.violations, [])
                self.assertTrue(summaries)
                for summary in summaries:
                    self.assertEqual(
                        summary["xmltv"]["appProgrammesInXmltvPercent"], 100.0
                    )

    def test_server_source_selection_is_enforced_end_to_end(self) -> None:
        public = self.public_dirs[0]
        server_1_manifest = json.loads(
            (
                public
                / "reports/server_1/server_1_tivimate_manifest.json"
            ).read_text(encoding="utf-8")
        )
        server_2_manifest = json.loads(
            (
                public
                / "reports/server_2/server_2_tivimate_manifest.json"
            ).read_text(encoding="utf-8")
        )

        self.assertEqual(
            server_1_manifest["sourcePolicy"],
            "EPGSHARE_ALL_PLUS_CHANNEL_DERIVED",
        )
        self.assertFalse(server_1_manifest["nativePanelXmltvUsed"])
        self.assertEqual(server_1_manifest["server1LegacyPanelRowsQuarantined"], 2)
        self.assertEqual(server_1_manifest["combinedSourceDummyGuideStreams"], 1)
        self.assertEqual(server_1_manifest["syntheticGuideBlockHours"], 24)
        self.assertEqual(server_1_manifest["syntheticEventWindowHours"], 6)
        self.assertEqual(server_1_manifest["generatedSyntheticSchedules"], 1)
        self.assertEqual(
            server_1_manifest["downloadedUniqueSourceSchedulesRequested"], 1
        )
        self.assertEqual(
            server_1_manifest["syntheticGuidePolicy"],
            "CHANNEL_DERIVED_NO_INVENTED_PROGRAMME_DETAILS",
        )
        self.assertEqual(
            server_1_manifest["sourceProvenance"]["synthetic"]["inputMode"],
            "generated",
        )
        server_1_coverage = server_1_manifest["guideCoverage"]
        self.assertEqual(
            server_1_coverage["denominators"],
            {
                "literalLoadedMappingRows": 5,
                "channelRowsExcludingIgnoredNonChannels": 5,
                "actionableNonQuarantinedRows": 2,
            },
        )
        self.assertEqual(
            server_1_coverage["counts"]["verifiedEpgShareReal"], 1
        )
        self.assertEqual(server_1_coverage["counts"]["nativePanelReal"], 0)
        self.assertEqual(server_1_coverage["counts"]["localSynthetic"], 1)
        self.assertEqual(server_1_coverage["counts"]["usefulGuide"], 2)
        self.assertEqual(server_1_coverage["counts"]["uncovered"], 3)
        self.assertEqual(server_1_coverage["counts"]["disabledReview"], 1)
        self.assertEqual(server_1_coverage["counts"]["otherUncovered"], 2)
        self.assertEqual(
            server_1_coverage["percentages"][
                "ofLiteralLoadedMappingRows"
            ]["usefulGuide"],
            40.0,
        )
        self.assertEqual(
            server_1_coverage["localSyntheticClasses"]["movie"]["count"],
            1,
        )
        self.assertTrue(all(server_1_coverage["reconciliation"].values()))
        server_1_validation = json.loads(
            (
                public / "reports/server_1/server_1_validation.json"
            ).read_text(encoding="utf-8")
        )
        self.assertTrue(server_1_validation["server1PolicyEnforced"])

        self.assertEqual(server_2_manifest["sourcePolicy"], "MAPPING_SELECTED")
        self.assertTrue(server_2_manifest["nativePanelXmltvUsed"])
        self.assertEqual(
            server_2_manifest["guideCoverage"]["counts"]["nativePanelReal"],
            1,
        )

        app_manifest = json.loads(
            (public / "EPG/server_1_epg_manifest.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(app_manifest["guideCoverage"], server_1_coverage)
        global_index = json.loads(
            (public / "epg/index.json").read_text(encoding="utf-8")
        )
        global_coverage = global_index["guideCoverage"]
        self.assertEqual(
            global_coverage["denominators"]["literalLoadedMappingRows"], 6
        )
        self.assertEqual(global_coverage["counts"]["usefulGuide"], 3)
        self.assertEqual(global_coverage["counts"]["nativePanelReal"], 1)
        self.assertTrue(all(global_coverage["reconciliation"].values()))

        with gzip.open(
            public / "epg/server_1_tivimate.xml.gz", "rt", encoding="utf-8"
        ) as handle:
            server_1_xml = handle.read()
        with gzip.open(
            public / "epg/server_2_tivimate.xml.gz", "rt", encoding="utf-8"
        ) as handle:
            server_2_xml = handle.read()

        self.assertIn("EPGShare Sikh Programme", server_1_xml)
        self.assertNotIn("Native Server One Decoy Programme", server_1_xml)
        self.assertNotIn("Unrelated EPGShare Collision Programme", server_1_xml)
        self.assertNotIn("Native Server One Collision Programme", server_1_xml)
        self.assertIn("Punjabi Movies", server_1_xml)
        self.assertNotIn("Movie programming", server_1_xml)
        self.assertIn("Native Panel Cricket Programme", server_2_xml)
        self.assertNotIn("EPGShare Cricket Decoy Programme", server_2_xml)
        self.assertNotIn("https://logos.example/willow.png", server_2_xml)

    def test_app_v1_programme_tuples_remain_compatible(self) -> None:
        public = self.public_dirs[0]
        server_1 = _read_gzip_json(public / "EPG/server_1_epg.json.gz")
        server_2 = _read_gzip_json(public / "EPG/server_2_epg.json.gz")

        required_top_level = {
            "schemaVersion",
            "serverId",
            "generatedAt",
            "windowStart",
            "windowEnd",
            "streamToEpg",
            "programmes",
        }
        for payload in (server_1, server_2):
            self.assertEqual(payload["schemaVersion"], 1)
            self.assertTrue(required_top_level.issubset(payload))
            self.assertNotIn("streamMetadata", payload)
            for schedule in payload["programmes"].values():
                self.assertTrue(schedule)
                for programme in schedule:
                    self.assertIsInstance(programme, list)
                    self.assertEqual(len(programme), 3)
                    self.assertIs(type(programme[0]), int)
                    self.assertIs(type(programme[1]), int)
                    self.assertIs(type(programme[2]), str)
                    self.assertLess(programme[0], programme[1])

        self.assertEqual(
            server_1["streamToEpg"]["101"],
            "ALL_SOURCES1::Gurbani.Punjabi.test",
        )
        dummy_schedule_key = server_1["streamToEpg"]["103"]
        self.assertRegex(dummy_schedule_key, r"^DUMMY_CHANNELS::[0-9a-f]{64}$")
        self.assertEqual(
            server_2["streamToEpg"],
            {"202": "PANEL::Willow.Punjabi.test"},
        )
        self.assertEqual(
            server_1["programmes"]["ALL_SOURCES1::Gurbani.Punjabi.test"],
            [[FIXED_NOW - 1_800, FIXED_NOW + 3_600, "EPGShare Sikh Programme"]],
        )
        self.assertIn(dummy_schedule_key, server_1["programmes"])
        self.assertEqual(
            server_1["programmes"][dummy_schedule_key][0][2],
            "Punjabi Movies",
        )
        self.assertEqual(
            server_2["programmes"]["PANEL::Willow.Punjabi.test"],
            [[FIXED_NOW - 1_800, FIXED_NOW + 3_600, "Native Panel Cricket Programme"]],
        )

    def test_personalization_metadata_preserves_punjabi_sikh_and_cricket_semantics(self) -> None:
        public = self.public_dirs[0]
        server_1 = _read_gzip_json(public / "EPG/server_1_metadata.json.gz")
        server_2 = _read_gzip_json(public / "EPG/server_2_metadata.json.gz")

        sikh = server_1["streamMetadata"]["101"]
        self.assertEqual(sikh["guideMode"], "epgshare")
        self.assertEqual(sikh["primaryLanguage"], "pa")
        self.assertEqual(sikh["languages"], ["pa"])
        self.assertEqual(sikh["genre"], "religion")
        self.assertEqual(sikh["religions"], ["sikhism"])
        self.assertEqual(sikh["sports"], [])
        self.assertTrue(sikh["personalizationEligible"])
        self.assertIn("languages", sikh["personalizationEligibleDimensions"])
        self.assertIn("genre", sikh["personalizationEligibleDimensions"])
        self.assertIn("religions", sikh["personalizationEligibleDimensions"])

        cricket = server_2["streamMetadata"]["202"]
        self.assertEqual(cricket["guideMode"], "panel")
        self.assertEqual(cricket["primaryLanguage"], "pa")
        self.assertEqual(cricket["languages"], ["pa"])
        self.assertEqual(cricket["genre"], "sports")
        self.assertEqual(cricket["sports"], ["cricket"])
        self.assertEqual(cricket["religions"], [])
        self.assertTrue(cricket["personalizationEligible"])
        self.assertIn("sports", cricket["personalizationEligibleDimensions"])
        self.assertEqual(cricket["logoUrl"], "")

        movie = server_1["streamMetadata"]["103"]
        self.assertEqual(movie["guideMode"], "synthetic")

        self.assertEqual(server_1["filterSemantics"]["dimensions"], "AND")
        self.assertEqual(server_2["filterSemantics"]["dimensions"], "AND")
        self.assertTrue(
            server_1["filterSemantics"]["requiredDimensionsMustBeEligible"]
        )

    def test_generated_gzip_artifacts_are_valid_and_byte_deterministic(self) -> None:
        first, second = self.public_dirs
        artifacts = (
            "epg/server_1_tivimate.xml.gz",
            "epg/server_2_tivimate.xml.gz",
            "EPG/server_1_epg.json.gz",
            "EPG/server_2_epg.json.gz",
            "EPG/server_1_epg_v2.json.gz",
            "EPG/server_2_epg_v2.json.gz",
            "EPG/server_1_metadata.json.gz",
            "EPG/server_2_metadata.json.gz",
        )
        for relative in artifacts:
            with self.subTest(artifact=relative):
                first_path = first / relative
                second_path = second / relative
                first_bytes = first_path.read_bytes()
                self.assertEqual(first_bytes[:2], b"\x1f\x8b")
                self.assertEqual(first_bytes[4:8], b"\x00\x00\x00\x00")
                self.assertEqual(first_bytes, second_path.read_bytes())
                with gzip.open(first_path, "rb") as handle:
                    expanded = handle.read()
                self.assertTrue(expanded)
                if relative.endswith(".xml.gz"):
                    root = ET.fromstring(expanded)
                    self.assertEqual(root.tag, "tv")
                    self.assertTrue(root.findall("channel"))
                    self.assertTrue(root.findall("programme"))
                else:
                    self.assertIsInstance(json.loads(expanded), dict)

        server_1_manifest = json.loads(
            (
                first / "reports/server_1/server_1_tivimate_manifest.json"
            ).read_text(encoding="utf-8")
        )
        server_1_xml = first / "epg/server_1_tivimate.xml.gz"
        self.assertEqual(
            server_1_manifest["dataSha256"],
            hashlib.sha256(server_1_xml.read_bytes()).hexdigest(),
        )

    def test_rich_programmes_have_verified_manifests_and_legacy_projection(self) -> None:
        public = self.public_dirs[0]
        index = json.loads((public / "EPG/index.json").read_text(encoding="utf-8"))
        for build in index["builds"]:
            server_id = build["serverId"]
            legacy = _read_gzip_json(public / build["dataFile"])
            rich_path = public / build["richDataFile"]
            rich = _read_gzip_json(rich_path)
            manifest = json.loads((public / build["richManifestFile"]).read_text(encoding="utf-8"))
            with self.subTest(server=server_id):
                self.assertEqual(rich["schemaVersion"], 2)
                self.assertEqual(rich["programmeRowFormat"], "object")
                self.assertEqual(rich["streamToEpg"], legacy["streamToEpg"])
                self.assertEqual(rich["streamLogos"], legacy["streamLogos"])
                self.assertEqual({key: [[row["start"], row["stop"], row["title"]] for row in values]
                                  for key, values in rich["programmes"].items()}, legacy["programmes"])
                self.assertEqual(manifest["schemaVersion"], 2)
                self.assertEqual(manifest["dataSha256"], hashlib.sha256(rich_path.read_bytes()).hexdigest())
                self.assertEqual(manifest["compressedBytes"], rich_path.stat().st_size)
                self.assertEqual(manifest["programmeRows"], sum(map(len, rich["programmes"].values())))
                self.assertEqual(build["richDataSha256"], manifest["dataSha256"])
                self.assertIn("programmeFieldCounts", manifest)

    def test_public_indexes_retain_schema_v1_compatibility_fields(self) -> None:
        public = self.public_dirs[0]
        tivimate = json.loads(
            (public / "epg/index.json").read_text(encoding="utf-8")
        )
        app = json.loads((public / "EPG/index.json").read_text(encoding="utf-8"))
        health = json.loads((public / "health.json").read_text(encoding="utf-8"))

        self.assertEqual(health["guideSourceModifiedAt"], int(self.all_source_path.stat().st_mtime))
        self.assertEqual(tivimate["schemaVersion"], 1)
        self.assertIn("generatedAtUtc", tivimate)
        self.assertEqual(tivimate["targetApp"], "TVMeta / TiviMate")
        self.assertEqual(
            tivimate["mappingSource"],
            "PRIVATE_GOOGLE_SHEET_EPHEMERAL_SNAPSHOT",
        )
        for build in tivimate["builds"]:
            for key in ("file", "sha256", "compressedBytes", "builderVersion"):
                self.assertIn(key, build)
            self.assertTrue(build["file"].startswith("epg/"))

        self.assertEqual(app["schemaVersion"], 1)
        self.assertEqual(
            app["mappingPolicy"],
            "APPROVED_MAPPING_ROWS_ONLY_NO_AUTOMATIC_REMATCH",
        )
        self.assertEqual(
            app["mappingSource"],
            "PRIVATE_GOOGLE_SHEET_EPHEMERAL_SNAPSHOT",
        )
        for build in app["builds"]:
            self.assertTrue(build["dataFile"].startswith("EPG/"))
            self.assertTrue(build["manifestFile"].startswith("EPG/"))
            self.assertTrue(build["metadataFile"].startswith("EPG/"))

        self.assertEqual(health["servers"], 2)
        self.assertEqual(health["serverCount"], 2)
        self.assertEqual(health["generatedAtUtc"], health["generatedAtIso"])

    def test_public_metadata_review_reports_never_publish_private_notes(self) -> None:
        public = self.public_dirs[0]
        for server_id in ("server_1", "server_2"):
            report = (
                public
                / "reports"
                / server_id
                / f"{server_id}_metadata_review.csv"
            )
            with report.open("r", encoding="utf-8", newline="") as handle:
                headers = next(csv.reader(handle))
            self.assertNotIn("notes", headers)

    def test_public_reports_exclude_enabled_and_disabled_review_rows(self) -> None:
        forbidden_values = (
            "review-enabled-private-stream-v1",
            "Enabled Private Review Sentinel V1",
            "Enabled.Private.Review.Sentinel.v1",
            "review-disabled-private-stream-v1",
            "Disabled Private Review Sentinel V1",
            "Disabled.Private.Review.Sentinel.v1",
        )
        for public in self.public_dirs:
            report_files = sorted(
                path
                for path in public.rglob("*")
                if path.is_file() and path.suffix in {".csv", ".json"}
            )
            self.assertTrue(report_files)
            for report in report_files:
                content = report.read_text(encoding="utf-8")
                for forbidden in forbidden_values:
                    with self.subTest(
                        public=public.name,
                        report=report.name,
                        forbidden=forbidden,
                    ):
                        self.assertNotIn(forbidden, content)


if __name__ == "__main__":
    unittest.main(verbosity=2)
