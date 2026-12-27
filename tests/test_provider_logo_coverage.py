"""Logo coverage lanes: provider stream icons and identical cross-server mappings."""
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder  # noqa: E402
import logo_enrichment as logos  # noqa: E402
import provider_logo_policy as policy  # noqa: E402
import sync_channel_inventory as sync  # noqa: E402

if __package__:
    from .test_build_epg_streaming import _mapping_bytes, _mapping_row
    from .test_sync_channel_inventory import FakeResponse
else:
    from test_build_epg_streaming import _mapping_bytes, _mapping_row
    from test_sync_channel_inventory import FakeResponse


GOOD = "https://cdn.logos.example/channels/news.png"
PANEL = "https://panel.private.test"


class ProviderLogoPolicyTests(unittest.TestCase):
    def vet(self, raw, hosts=("panel.private.test",), credentials=("acct", "s3cretpass")):
        return policy.vet_provider_logo_url(raw, private_hosts=hosts, credentials=credentials)

    def test_plain_public_image_url_is_accepted(self):
        self.assertEqual(self.vet(GOOD), (GOOD, ""))
        self.assertEqual(self.vet("http://img.example.org/a/b.webp"), ("http://img.example.org/a/b.webp", ""))

    def test_missing_and_malformed_urls_are_refused(self):
        for raw in ("", "   ", None, 7, "ftp://cdn.example/a.png", "/images/a.png", "logo.png",
                    "https://cdn.example/a.png?token=1", "https://a:b@cdn.example/a.png",
                    "https://cdn.example:8080/a.png", "https://cdn.example/a.png#x",
                    "https://localhost/a.png", "https://intranet.local/a.png", "x" * 3000):
            url, reason = self.vet(raw)
            self.assertEqual(url, "", raw)
            self.assertIn(reason, {"missing", "invalid_url"}, raw)

    def test_ip_hosted_icons_are_refused(self):
        self.assertEqual(self.vet("http://8.8.8.8/logos/a.png"), ("", "ip_host"))

    def test_provider_panel_hosts_and_their_domains_are_refused(self):
        for raw in ("https://panel.private.test/images/a.png",
                    "https://cdn.panel.private.test/a.png",
                    "https://img.private.test/a.png",
                    "https://cdn.example/mirror/panel.private.test/a.png",
                    "https://cdn.example/mirror/panel.private.test%2Fa.png"):
            self.assertEqual(self.vet(raw), ("", "provider_host"), raw)
        self.assertEqual(policy.registered_domain("a.b.example.co.uk"), "example.co.uk")

    def test_credentials_anywhere_in_the_url_are_refused(self):
        for raw in ("https://cdn.example/s3cretpass/a.png",
                    "https://cdn.example/x/S3CRETPASS-logo.png",
                    "https://cdn.example/x/s3cret%70ass.png",
                    "https://cdn.example/acct/a.png"):
            self.assertEqual(self.vet(raw), ("", "credential"), raw)
        # A short username is refused as a path segment, not as any substring.
        self.assertEqual(self.vet("https://cdn.example/tv/a.png", credentials=("tv",)), ("", "credential"))
        self.assertEqual(self.vet("https://cdn.example/tvlogos/a.png", credentials=("tv",))[1], "")

    def test_publishable_requires_image_suffix_or_successful_check(self):
        extensionless = "https://cdn.example/logo/123"
        self.assertTrue(policy.provider_logo_publishable(GOOD, {}))
        self.assertFalse(policy.provider_logo_publishable(extensionless, {}))
        self.assertTrue(policy.provider_logo_publishable(extensionless, {extensionless: {"status": "valid_image"}}))
        for status in ("http_error", "invalid_image"):
            self.assertFalse(policy.provider_logo_publishable(GOOD, {GOOD: {"status": status}}))
        self.assertTrue(policy.provider_logo_publishable(GOOD, {GOOD: {"status": "network_error"}}))

    def test_icon_candidates_follow_inventory_collection_shapes(self):
        self.assertEqual(policy.provider_icon_candidates([{"stream_id": 5, "stream_icon": GOOD}]), {"5": GOOD})
        self.assertEqual(policy.provider_icon_candidates({"streams": [{"stream_id": "6", "stream_icon": GOOD}]}), {"6": GOOD})
        conflict = [{"stream_id": "7", "stream_icon": GOOD}, {"stream_id": "7", "stream_icon": GOOD + "x"}]
        self.assertEqual(policy.provider_icon_candidates({"streams": conflict}), {})
        self.assertEqual(policy.provider_icon_candidates([{"stream_id": "8", "stream_icon": ""}]), {})
        self.assertEqual(policy.provider_icon_candidates("nonsense"), {})

    def inventory(self, rows, header=("server_id", "stream_id", "channel_name", "provider_logo_url")):
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=header, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
        return output.getvalue().encode("utf-8")

    def test_inventory_reader_rechecks_every_value(self):
        content = self.inventory([
            {"server_id": "server_1", "stream_id": "1", "provider_logo_url": GOOD},
            {"server_id": "server_1", "stream_id": "2", "provider_logo_url": "https://panel.private.test/a.png"},
            {"server_id": "server_1", "stream_id": "3", "provider_logo_url": "HTTPS://CDN.example/a.png"},
            {"server_id": "server_9", "stream_id": "4", "provider_logo_url": GOOD},
            {"server_id": "server_2", "stream_id": "5", "provider_logo_url": GOOD},
            {"server_id": "server_2", "stream_id": "5", "provider_logo_url": GOOD},
            {"server_id": "server_1", "stream_id": "6", "provider_logo_url": ""},
        ])
        result, counts = policy.provider_logos_from_inventory(
            content, {"server_1", "server_2"}, private_hosts=("panel.private.test",))
        self.assertEqual(result, {("server_1", "1"): GOOD})
        self.assertEqual(counts["accepted"], 1)
        self.assertEqual(counts["refused"], 4)
        old = self.inventory([{"server_id": "server_1", "stream_id": "1"}],
                             header=("server_id", "stream_id", "channel_name"))
        self.assertEqual(policy.provider_logos_from_inventory(old, {"server_1"})[0], {})


class InventoryProviderLogoTests(unittest.TestCase):
    def session(self, streams):
        class Session:
            def get(self, _url, **kwargs):
                if kwargs.get("params", {}).get("action") == "get_live_categories":
                    return FakeResponse(200, [{"category_id": "1", "category_name": "News"}])
                return FakeResponse(200, streams)
        return Session()

    def test_only_vetted_icons_reach_the_private_inventory(self):
        streams = [
            {"stream_id": "1", "name": "Alpha", "category_id": "1", "stream_icon": GOOD},
            {"stream_id": "2", "name": "Beta", "category_id": "1", "stream_icon": PANEL + "/images/b.png"},
            {"stream_id": "3", "name": "Gamma", "category_id": "1", "stream_icon": "https://cdn.example/acct-9/s3cretpass/c.png"},
            {"stream_id": "4", "name": "Delta", "category_id": "1", "stream_icon": "https://cdn.example/d.png?u=acct-9"},
            {"stream_id": "5", "name": "Echo", "category_id": "1", "stream_icon": "http://203.0.113.9/e.png"},
            {"stream_id": "6", "name": "Foxtrot", "category_id": "1"},
        ]
        config = sync.ServerConfig("server_1", "Server 1", PANEL, "acct-9", "s3cretpass")
        result = sync.fetch_panel_inventory(self.session(streams), config, allow_insecure_http=False)
        found = {channel["stream_id"]: channel.get("provider_logo_url", "") for channel in result.channels}
        self.assertEqual(found, {"1": GOOD, "2": "", "3": "", "4": "", "5": "", "6": ""})
        rendered = json.dumps(result.channels)
        for secret in ("panel.private.test", "s3cretpass", "acct-9", "203.0.113.9"):
            self.assertNotIn(secret, rendered)
        rows = sync.inventory_rows([result])
        self.assertEqual({row["stream_id"]: row["provider_logo_url"] for row in rows}["1"], GOOD)

    def inventory_with(self, server_id, url):
        return sync.PanelInventory(server_id=server_id, server_label=server_id, categories=[],
                                   channels=[{"stream_id": "1", "name": "A", "provider_logo_url": url}],
                                   source="player_api")

    def test_every_servers_secrets_are_checked_again(self):
        configs = [
            sync.ServerConfig("server_1", "Server 1", PANEL, "acct-9", "s3cretpass"),
            sync.ServerConfig("server_2", "Server 2", "https://other-panel.test", "zed-77", "hunter22"),
        ]
        safe = self.inventory_with("server_1", GOOD)
        leaks_other_host = self.inventory_with("server_1", "https://img.other-panel.test/a.png")
        leaks_other_secret = self.inventory_with("server_1", "https://cdn.example/hunter22/a.png")
        counts = sync.restrict_provider_logos_to_all_servers(
            [safe, leaks_other_host, leaks_other_secret], configs, ["server_1", "server_2"],
            allow_insecure_http=False)
        self.assertEqual(safe.channels[0]["provider_logo_url"], GOOD)
        self.assertNotIn("provider_logo_url", leaks_other_host.channels[0])
        self.assertNotIn("provider_logo_url", leaks_other_secret.channels[0])
        self.assertEqual(counts["kept"], 1)
        self.assertEqual(counts["refused_provider_host"], 1)
        self.assertEqual(counts["refused_credential"], 1)

    def test_missing_server_policy_clears_every_icon(self):
        configs = [sync.ServerConfig("server_1", "Server 1", PANEL, "acct-9", "s3cretpass")]
        inventory = self.inventory_with("server_1", GOOD)
        counts = sync.restrict_provider_logos_to_all_servers(
            [inventory], configs, ["server_1", "server_2"], allow_insecure_http=False)
        self.assertNotIn("provider_logo_url", inventory.channels[0])
        self.assertEqual(counts["refused_incomplete_server_policy"], 1)


class BuildLogoFallbackTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.connection = builder.create_database(Path(self.directory.name) / "guide.sqlite3")

    def tearDown(self):
        self.connection.close()
        self.directory.cleanup()

    def rows(self, specs):
        raw = [_mapping_row(server_id=server, stream_id=stream, channel_name=f"Alpha {server} {stream}",
                            category_name="News", epg_id=epg, **({"source": "dummy", "epg_feed": "DUMMY_CHANNELS"}
                                                                if epg.endswith("Dummy.us") else {}))
               for server, stream, epg in specs]
        return builder.parse_mapping_csv(_mapping_bytes(raw), {server for server, _s, _e in specs})

    def test_identity_logo_wins_then_provider_icon_is_the_last_fallback(self):
        row = self.rows([("server_1", "1", "Alpha.us")])[0]
        overrides = builder.empty_icon_overrides()
        overrides.provider_logos = {("server_1", "1"): GOOD}
        self.assertEqual(builder.resolve_row_icon(row, self.connection, overrides), GOOD)
        row.logo_url = "https://upload.wikimedia.org/sheet.png"
        self.assertEqual(builder.resolve_row_icon(row, self.connection, overrides), row.logo_url)
        row.logo_url = ""
        overrides.verification = {GOOD: {"status": "invalid_image"}}
        self.assertEqual(builder.resolve_row_icon(row, self.connection, overrides), "")
        extensionless = "https://cdn.example/logo/1"
        overrides.provider_logos = {("server_1", "1"): extensionless}
        self.assertEqual(builder.resolve_row_icon(row, self.connection, overrides), "")
        overrides.verification = {extensionless: {"status": "valid_image"}}
        self.assertEqual(builder.resolve_row_icon(row, self.connection, overrides), extensionless)
        # The icon belongs to one stream only.
        other = self.rows([("server_1", "2", "Alpha.us")])[0]
        self.assertEqual(builder.resolve_row_icon(other, self.connection, overrides), "")

    def test_provenance_names_the_new_sources(self):
        provider = logos.logo_provenance(GOOD, provider_icon=GOOD)
        self.assertEqual((provider["kind"], provider["source"], provider["match"]),
                         ("provider_logo", "provider_stream_icon", "exact_stream"))
        shared = logos.logo_provenance(GOOD, shared_mapping_icon=GOOD, provider_icon=GOOD)
        self.assertEqual((shared["kind"], shared["source"], shared["match"]),
                         ("source_channel_logo", "cross_server_mapping", "identical_approved_mapping"))
        self.assertFalse(shared["brandVerified"])

    def indexed(self, items):
        overrides = builder.empty_icon_overrides()
        for item in items:
            overrides.rows.append(item)
            overrides.by_stream.setdefault((item.server_id, item.stream_id), []).append(item)
        return overrides

    def test_identical_mapping_on_another_server_shares_its_logo(self):
        rows = self.rows([("server_1", "1", "Alpha.us"), ("server_2", "9", "alpha.us"),
                          ("server_1", "2", "Alpha.us"), ("server_3", "4", "Beta.us")])
        url = "https://upload.wikimedia.org/alpha.png"
        overrides = self.indexed([builder.IconOverride("server_1", "1", "", "", url, 100, "REGISTRY_LOGO: exact")])
        shared = builder.build_shared_mapping_logos(rows, self.connection, overrides)
        # Same mapping on another server: shared. Same server only: not shared.
        self.assertEqual(shared, {("server_2", "9"): url})
        overrides.shared_mapping_logos = shared
        self.assertEqual(builder.resolve_row_icon(rows[1], self.connection, overrides), url)
        # Shared mapping logos outrank the provider's own icon.
        overrides.provider_logos = {("server_2", "9"): GOOD}
        self.assertEqual(builder.resolve_row_icon(rows[1], self.connection, overrides), url)

    def test_disagreeing_or_name_only_donors_share_nothing(self):
        rows = self.rows([("server_1", "1", "Alpha.us"), ("server_3", "2", "Alpha.us"), ("server_2", "9", "Alpha.us")])
        overrides = self.indexed([
            builder.IconOverride("server_1", "1", "", "", "https://upload.wikimedia.org/a.png", 100, "REGISTRY_LOGO: exact"),
            builder.IconOverride("server_3", "2", "", "", "https://upload.wikimedia.org/b.png", 100, "BRAND_LOGO: reviewed"),
        ])
        self.assertEqual(builder.build_shared_mapping_logos(rows, self.connection, overrides), {})
        name_only = self.indexed([builder.IconOverride("server_1", "1", "", "", "https://upload.wikimedia.org/a.png", 100, "SOURCE_NAME_LOGO: unique")])
        self.assertEqual(builder.build_shared_mapping_logos(rows, self.connection, name_only), {})

    def test_placeholders_and_disputed_identities_are_excluded(self):
        rows = self.rows([("server_1", "1", "Alpha.us"), ("server_2", "9", "Alpha.us"),
                          ("server_1", "3", "Movie.Dummy.us"), ("server_2", "8", "Movie.Dummy.us")])
        url = "https://upload.wikimedia.org/alpha.png"
        overrides = self.indexed([
            builder.IconOverride("server_1", "1", "", "", url, 100, "REGISTRY_LOGO: exact"),
            builder.IconOverride("server_1", "3", "", "", url, 100, "REGISTRY_LOGO: exact"),
        ])
        rows[1].metadata_evidence = {"identityReview": "selected_id_name_or_market_disagreement"}
        self.assertEqual(builder.build_shared_mapping_logos(rows, self.connection, overrides), {})


class VerificationCollectionTests(unittest.TestCase):
    def test_provider_icons_are_checked_after_existing_logos(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog = root / "icons.json"
            catalog.write_text(json.dumps({"channel_records": [{"epg_id": "A.us", "icon_url": "https://epg.example/a.png"}]}))
            inventory = root / "inventory.csv"
            inventory.write_text("server_id,stream_id,provider_logo_url\nserver_1,1," + GOOD + "\nserver_1,2,\n")
            urls = logos.collect_logo_verification_urls(catalog, provider_inventory_csv=inventory)
            self.assertEqual(urls, ["https://epg.example/a.png", GOOD])
            self.assertEqual(logos.collect_logo_verification_urls(catalog), ["https://epg.example/a.png"])

    def test_second_logos_are_checked_after_those_in_use(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            catalog, icons, mapping = root / "icons.json", root / "icons.csv", root / "mapping.csv"
            catalog.write_text(json.dumps({"channel_records": [{"epg_id": "A.us", "icon_url": "https://epg.example/a.png"}]}))
            mapping.write_text("server_id,stream_id,channel_name,epg_id,enabled,source\n"
                               "server_1,1,Alpha,A.us,TRUE,epgshare01\nserver_1,2,Old name,A.us,FALSE,epgshare01\n")
            icons.write_text("enabled,server_id,stream_id,epg_id,channel_name,icon_url,notes\n"
                             "true,server_1,2,,Beta,https://list.example/beta.png,SPARE_LOGO: iptv-org: Beta.us\n"  # renamed
                             "true,server_1,1,,Alpha,https://list.example/alpha.png,OWN_NAME_LOGO: iptv-org: Alpha.us\n")
            self.assertEqual(logos.collect_logo_verification_urls(catalog, icon_config=icons, mapping_csv=mapping), [
                "https://list.example/alpha.png", "https://epg.example/a.png", "https://list.example/beta.png"])


if __name__ == "__main__":
    unittest.main()
