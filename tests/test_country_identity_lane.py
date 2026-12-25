from __future__ import annotations

import gzip
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace


REPO_ROOT = Path(__file__).resolve().parents[1]
for import_path in (REPO_ROOT / "scripts", REPO_ROOT / "src"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

import auto_match_inventory as integration  # noqa: E402
import automation_config  # noqa: E402
import build_epg_streaming as streaming  # noqa: E402
import country_identity_lane as lane  # noqa: E402
import skytv_epg_country_identity as ci  # noqa: E402
import sync_channel_inventory as sync  # noqa: E402
from auto_match_inventory import MatcherRuntime, auto_match_and_spool  # noqa: E402
from skytv_epg_auto_match_v1 import (  # noqa: E402
    CatalogSnapshot,
    MatcherIdentity,
    MatcherPreflight,
    MatchProposal,
    STRICT_ENGINE_SOURCE_SHA256,
    STRICT_MATCHER_BUILD_ID,
    STRICT_MATCHER_SOURCE_SHA256,
    STRICT_MATCHER_VERSION,
)


GENERATED_AT = "2026-09-15T12:00:00Z"
STRONG = (("20260915130000", "20260915170000", "Film One"),
          ("20260915170000", "20260915200000", "Film Two"))
WEAK = (("20260915130000", "20260915140000", "Film One"),)
IDENTITY = MatcherIdentity(
    version=STRICT_MATCHER_VERSION,
    build_id=STRICT_MATCHER_BUILD_ID,
    source_sha256=STRICT_MATCHER_SOURCE_SHA256,
    engine_source_sha256=STRICT_ENGINE_SOURCE_SHA256,
)


def row(stream_id: str, name: str = "RO: HBO 2", *, server_id: str = "server_1",
        category: str = "EUROPE | ROMANIA", **extra: str) -> dict[str, str]:
    result = {column: "" for column in streaming.SHEET_COLUMNS}
    result.update({
        "server_id": server_id, "server_label": server_id, "stream_id": stream_id,
        "enabled": "FALSE", "channel_name": name, "canonical_name": name,
        "category_id": "cat", "category_name": category, "action": "REVIEW",
        "source": "epgshare01", "epg_feed": "ALL_SOURCES1", "epg_id": "",
        "genre": "movies", "channel_role": "linear", "metadata_status": "review",
        "metadata_locked": "FALSE", "notes": "discovery note",
    })
    result.update(extra)
    return result


def placeholder(source: dict[str, str]) -> dict[str, str]:
    active = dict(source)
    integration._apply_coverage_fallback(
        key=(source["server_id"], source["stream_id"]), original=source,
        patched=active, source_sha256="a" * 64,
    )
    return active


def provider(rows, server_id: str = "server_1") -> sync.PanelInventory:
    return sync.PanelInventory(
        server_id=server_id, server_label=server_id, source="player_api",
        categories=[{"category_id": "cat", "category_name": rows[0]["category_name"]}],
        channels=[{
            "stream_id": item["stream_id"], "category_id": "cat",
            "category_name": item["category_name"], "name": item["channel_name"],
            "epg_channel_id": "", "stream_icon": "",
        } for item in rows],
    )


def write_sources(base: Path, schedules: dict[str, tuple], sections: dict[str, tuple[str, ...]]):
    channels = "".join(f'<channel id="{epg_id}"><display-name>{epg_id}</display-name></channel>'
                       for epg_id in schedules)
    programmes = "".join(
        f'<programme channel="{epg_id}" start="{start} +0000" stop="{stop} +0000"><title>{title}</title></programme>'
        for epg_id, items in schedules.items() for start, stop, title in items)
    # Without the clock in its header, two runs a second apart have the same file.
    (base / "all.xml.gz").write_bytes(gzip.compress(
        f'<?xml version="1.0"?><tv>{channels}{programmes}</tv>'.encode(), mtime=0))
    lines = ["20260915120000"]
    for section, ids in sections.items():
        lines.extend((f"-- epg_ripper_{section} --", *ids))
    (base / "all.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


class Engine:
    def build_inventory_profiles_v8(self, channels, category_names):
        return {}, {}


class Resolver:
    """v8 double: unmatched REVIEW unless a channel name is overridden."""

    def __init__(self, overrides=None):
        self.engine = Engine()
        self.overrides = dict(overrides or {})

    def resolve(self, item, **_kwargs):
        query = SimpleNamespace(route_explicit=True, explicit_market="RO", route_plan=("RO",))
        return query, dict(self.overrides.get(item["channel_name"], {
            "action": "REVIEW", "source": "", "epg_id": "", "match_method": "unmatched",
            "reason": "no candidate in routed markets", "second_epg_id": "",
        }))


class Factory:
    def __init__(self, overrides=None):
        self.resolver = Resolver(overrides)

    def __call__(self, candidates, dummies):
        return MatcherRuntime(
            resolver=self.resolver, identity=IDENTITY,
            preflight=MatcherPreflight(True, "fixture"),
            approved_aliases_sha256="a" * 64, schedule_equivalences_sha256="b" * 64,
        )


FAMILY = {"HBO.2.ro": STRONG, "HBO.2.HD.ro": STRONG, "Good.Channel.us2": STRONG}
FAMILY_SECTIONS = {"RO1": ("HBO.2.ro", "HBO.2.HD.ro"), "US2": ("Good.Channel.us2",)}


class CountryLaneIntegrationTests(unittest.TestCase):
    def run_lane(self, *, schedules=FAMILY, sections=FAMILY_SECTIONS, new=(), placeholders=(),
                 review=(), mapping=(), limit=500, overrides=None, quarantined=()):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            write_sources(base, schedules, sections)
            inventory_rows = [*new, *placeholders, *review]
            servers = sorted({item["server_id"] for item in inventory_rows})
            return auto_match_and_spool(
                mapping_rows=[*mapping, *placeholders, *review],
                inventories=[provider([item for item in inventory_rows if item["server_id"] == server], server)
                             for server in servers],
                new_rows=list(new), review_rows=list(review), synthetic_upgrade_rows=list(placeholders),
                quarantined_keys=quarantined,
                all_source_file=base / "all.xml.gz", all_source_catalog_file=base / "all.txt",
                spool_out=base / "spool.sqlite3", generated_at=GENERATED_AT,
                minimum_unique_channels=1, runtime_factory=Factory(overrides),
                country_identity_limit=limit,
            )

    def test_new_row_gets_plainest_family_id_after_programme_gate(self):
        outcome = self.run_lane(new=[row("1")])
        result = outcome.rows[0]
        self.assertEqual((result["action"], result["enabled"], result["epg_id"]),
                         ("AUTO_EPGSHARE", "TRUE", "HBO.2.ro"))
        self.assertEqual((result["source"], result["epg_feed"]), ("epgshare01", "ALL_SOURCES1"))
        self.assertTrue(result["notes"].startswith("auto-map-v2 method=country_exact_identity; market=RO; "))
        self.assertIn("| auto-map-v1", result["notes"])
        self.assertIn("method=country_exact_identity", result["reason"])
        stats = outcome.country_identity_stats
        self.assertEqual((stats["probed_rows"], stats["applied_rows"], stats["new_applied_rows"]), (1, 1, 1))
        summary = outcome.summary_fields()
        self.assertEqual(summary["country_identity_applied_rows"], 1)
        self.assertEqual(summary["country_identity_limit"], 500)
        # Country approvals never become learned matcher knowledge.
        self.assertIsNone(integration._automatic_memory_provenance(result, expected_market="RO"))

    def test_disabled_by_default(self):
        outcome = self.run_lane(new=[row("1")], limit=0)
        self.assertEqual((outcome.rows[0]["action"], outcome.rows[0]["enabled"]), ("REVIEW", "FALSE"))
        self.assertEqual(outcome.country_identity_stats["probed_rows"], 0)
        self.assertEqual(outcome.summary_fields()["country_identity_applied_rows"], 0)

    def test_failed_programme_gate_is_refused(self):
        outcome = self.run_lane(new=[row("1")], schedules={"HBO.2.ro": WEAK, "Good.Channel.us2": STRONG},
                                sections={"RO1": ("HBO.2.ro",), "US2": ("Good.Channel.us2",)})
        self.assertEqual((outcome.rows[0]["action"], outcome.rows[0]["enabled"]), ("REVIEW", "FALSE"))
        self.assertEqual(outcome.country_identity_stats["rejected_programme_gate_rows"], 1)
        self.assertEqual(outcome.country_identity_stats["applied_rows"], 0)
        self.assertEqual(outcome.new_rejected_programme_gates, 1)

    def test_only_gate_passing_family_member_is_used(self):
        outcome = self.run_lane(new=[row("1")], schedules={**FAMILY, "HBO.2.ro": WEAK})
        self.assertEqual(outcome.rows[0]["epg_id"], "HBO.2.HD.ro")
        self.assertEqual(outcome.rows[0]["enabled"], "TRUE")

    def test_family_members_with_different_schedules_are_refused(self):
        other = (STRONG[0], ("20260915170000", "20260915200000", "Different Film"))
        outcome = self.run_lane(new=[row("1")], schedules={**FAMILY, "HBO.2.HD.ro": other})
        self.assertEqual((outcome.rows[0]["action"], outcome.rows[0]["enabled"]), ("REVIEW", "FALSE"))
        self.assertIn("different schedules", outcome.rows[0]["reason"])
        self.assertEqual(outcome.country_identity_stats["rejected_schedule_conflict_rows"], 1)

    def test_ambiguous_identities_are_refused(self):
        cases = (
            # Same name in two markets named by the category.
            (row("1", "Pink Hits", category="EUROPE | EX-YU"),
             {"Pink.Hits.rs": STRONG, "Pink.Hits.hr": STRONG},
             {"RS1": ("Pink.Hits.rs",), "HR1": ("Pink.Hits.hr",)}),
            # A differently suffixed same-market identity is a competitor.
            (row("1"), {"HBO.2.ro": STRONG, "HBO.2.ro2": STRONG}, {"RO1": ("HBO.2.ro",), "RO2": ("HBO.2.ro2",)}),
        )
        for new, schedules, sections in cases:
            with self.subTest(sections=sections):
                outcome = self.run_lane(new=[new], schedules=schedules, sections=sections)
                self.assertEqual(outcome.rows[0]["enabled"], "FALSE")
                self.assertEqual(outcome.country_identity_stats["ambiguous_rows"], 1)
                self.assertEqual(outcome.country_identity_stats["probed_rows"], 0)

    def test_neighbouring_market_feed_is_never_applied(self):
        outcome = self.run_lane(
            new=[row("1", "UK - SKY SPORTS GOLF", category="|UK| SPORTS", genre="sports")],
            schedules={"Sky.Sports.Golf.ie": STRONG}, sections={"IE1": ("Sky.Sports.Golf.ie",)})
        self.assertEqual(outcome.rows[0]["enabled"], "FALSE")
        self.assertEqual(outcome.country_identity_stats["refused_secondary_market_rows"], 1)

    def test_linear_placeholder_is_upgraded_and_passes_sheet_validation(self):
        before = placeholder(row("1"))
        self.assertEqual(before["epg_id"], "Synthetic.Movie.local")
        outcome = self.run_lane(placeholders=[before])
        after = outcome.rows[0]
        self.assertEqual((after["action"], after["enabled"], after["epg_id"]), ("AUTO_EPGSHARE", "TRUE", "HBO.2.ro"))
        self.assertEqual(outcome.country_identity_stats["placeholder_applied_rows"], 1)
        self.assertEqual(outcome.synthetic_upgrade_real_rows, 1)
        sync._validate_review_update(before, after)

    def test_special_manual_and_review_rows_are_never_upgraded(self):
        special = [
            placeholder(row("adult", "RO: HBO 2", category="ROMANIA | ADULTS")),
            placeholder(row("event", genre="sports")),
            placeholder(row("music", genre="music")),
            placeholder(row("radio", channel_role="radio")),
            placeholder(row("event-role", channel_role="event")),
            placeholder(row("quarantined")),
        ]
        families = {item["stream_id"]: item["epg_id"] for item in special}
        self.assertEqual(families["adult"], "Synthetic.Adult.local")
        self.assertEqual(families["event"], "Synthetic.Event.local")
        self.assertEqual(families["music"], "Synthetic.Music.local")
        review = row("review")  # existing REVIEW rechecks are outside this lane
        outcome = self.run_lane(placeholders=special, review=[review],
                                quarantined=[("server_1", "quarantined")])
        by_id = {item["stream_id"]: item for item in outcome.rows}
        for original in special:
            with self.subTest(stream_id=original["stream_id"]):
                self.assertEqual(by_id[original["stream_id"]], original)
        self.assertEqual((by_id["review"]["action"], by_id["review"]["enabled"]), ("REVIEW", "FALSE"))
        self.assertEqual(outcome.country_identity_stats["excluded_special_rows"], len(special))
        self.assertEqual(outcome.country_identity_stats["probed_rows"], 0)

    def test_matcher_classifications_are_never_overridden(self):
        overrides = {"RO: HBO 2": {
            "action": "AUTO_DUMMY", "source": "dummy", "epg_id": "24.7.dummy.us",
            "match_method": "safety_rule", "reason": "continuous 24/7 stream", "second_epg_id": "",
        }}
        outcome = self.run_lane(new=[row("1")], overrides=overrides)
        self.assertNotEqual(outcome.rows[0]["epg_id"], "HBO.2.ro")
        self.assertEqual(outcome.rows[0]["enabled"], "FALSE")
        self.assertEqual(outcome.country_identity_stats["skipped_matcher_decided_rows"], 1)

    def test_per_server_cap_is_respected(self):
        rows = [placeholder(row(str(index))) for index in range(101)]
        rows.append(placeholder(row("other", server_id="server_2")))
        outcome = self.run_lane(placeholders=rows, limit=100)
        stats = outcome.country_identity_stats
        self.assertEqual((stats["proposed_rows"], stats["probed_rows"], stats["deferred_by_limit_rows"]),
                         (102, 101, 1))
        self.assertEqual(stats["placeholder_applied_rows"], 101)
        upgraded = [item for item in outcome.rows if item["action"] == "AUTO_EPGSHARE"]
        self.assertEqual(sum(item["server_id"] == "server_1" for item in upgraded), 100)
        self.assertEqual(sum(item["server_id"] == "server_2" for item in upgraded), 1)


class PinnedMatcherTests(unittest.TestCase):
    """The real frozen v8 matcher withholds variant families; the lane resolves them."""

    def run_pinned(self, name: str, ids: tuple[str, ...], schedules=None):
        rows = [row("1", name)]
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            write_sources(base, schedules or {epg_id: STRONG for epg_id in ids}, {"RO1": ids})
            return auto_match_and_spool(
                mapping_rows=[], inventories=[provider(rows)], new_rows=rows,
                all_source_file=base / "all.xml.gz", all_source_catalog_file=base / "all.txt",
                spool_out=base / "spool.sqlite3", generated_at=GENERATED_AT,
                minimum_unique_channels=1, country_identity_limit=500,
            )

    def test_variant_runner_up_is_resolved_by_country_identity(self):
        outcome = self.run_pinned("RO: HBO 2", ("HBO.2.ro", "HBO.2.HD.ro"))
        self.assertEqual((outcome.rows[0]["epg_id"], outcome.rows[0]["enabled"]), ("HBO.2.ro", "TRUE"))
        self.assertIn("method=country_exact_identity", outcome.rows[0]["notes"])

    def test_variant_family_with_different_schedules_stays_review(self):
        other = (STRONG[0], ("20260915170000", "20260915200000", "Different Film"))
        outcome = self.run_pinned("RO: HBO 2", ("HBO.2.ro", "HBO.2.HD.ro"),
                                  {"HBO.2.ro": STRONG, "HBO.2.HD.ro": other})
        self.assertEqual(outcome.rows[0]["enabled"], "FALSE")

    def test_runner_up_outside_the_family_stays_review(self):
        outcome = self.run_pinned("RO: History HD", ("History.ro", "History.Channel.ro"))
        self.assertEqual(outcome.rows[0]["enabled"], "FALSE")
        self.assertEqual(outcome.country_identity_stats["ambiguous_rows"], 1)

    def test_unique_v8_match_keeps_its_own_method(self):
        outcome = self.run_pinned("RO: History HD", ("History.ro",))
        self.assertEqual(outcome.rows[0]["enabled"], "TRUE")
        self.assertNotIn("country_exact_identity", outcome.rows[0]["notes"])
        self.assertEqual(outcome.country_identity_stats["skipped_matcher_decided_rows"], 1)


def base_proposal(**changes) -> MatchProposal:
    values = dict(
        server_id="server_1", stream_id="1", channel_name="RO: HBO 2", category_name="EUROPE | ROMANIA",
        matcher_action="REVIEW", target_source="", target_feed="", target_epg_id="", match_method="unmatched",
        matcher_reason="", second_epg_id="", route_explicit=True, explicit_market="RO", route_plan=("RO",),
        eligible_for_finalization=False, decision_reason="No safe candidate was found",
        matcher_identity=IDENTITY, catalog_source_sha256="a" * 64,
    )
    values.update(changes)
    return MatchProposal(**values)


class CountryLaneUnitTests(unittest.TestCase):
    IDS = ("HBO.2.ro", "HBO.2.HD.ro", "HBO.2.hu")

    def evaluate(self, base=None, item=None, ids=IDS, groups=None):
        snapshot = CatalogSnapshot.from_ids(
            ids, source_sha256="a" * 64,
            regions_by_id={epg_id: epg_id.rsplit(".", 1)[1].upper() for epg_id in ids},
            kinds_by_id={epg_id: "real" for epg_id in ids})
        return lane.evaluate_row(
            key=("server_1", "1"), lane=lane.LANE_NEW, row=item or row("1"), base=base or base_proposal(),
            country_catalog=ci.CountryCatalog(ids),
            competitors=lane.CompetitorIndex.from_routes((i, i.rsplit(".", 1)[1].upper()) for i in ids),
            matcher_catalog=snapshot, same_market_groups=groups)

    def test_candidate_ids_follow_preferred_order(self):
        outcome, candidate = self.evaluate()
        self.assertEqual(outcome, "proposed_rows")
        self.assertEqual(candidate.candidate_ids, ("HBO.2.ro", "HBO.2.HD.ro"))
        self.assertEqual(candidate.market, "RO")

    def test_only_rows_without_a_v8_decision_qualify(self):
        for base in (base_proposal(match_method="strict"), base_proposal(match_method="safety_rule"),
                     base_proposal(matcher_action="AUTO_DUMMY", match_method=""),
                     base_proposal(match_method="panel"),
                     base_proposal(eligible_for_finalization=True, matcher_action="AUTO_EPGSHARE"),
                     base_proposal(match_method="", decision_reason="Matcher failed closed (TypeError): x")):
            with self.subTest(base=(base.matcher_action, base.match_method)):
                self.assertEqual(self.evaluate(base=base)[0], "skipped_matcher_decided_rows")
        self.assertEqual(self.evaluate(base=base_proposal(match_method="contextual_fuzzy"))[0], "proposed_rows")

    def test_unrouted_all_identity_is_a_competitor(self):
        index = lane.CompetitorIndex.from_routes((("HBO.2.ro", "RO"), ("HBO2", "ALL"), ("HBO.2.hu", "HU")))
        self.assertEqual(index.competitors(("ro",), "hbo2"), frozenset({"HBO.2.ro", "HBO2"}))

    def test_withheld_v8_variant_match_requires_every_competitor_in_the_family(self):
        withheld = dict(matcher_action="AUTO_EPGSHARE", match_method="canonical_identity",
                        target_source="epgshare01", target_epg_id="HBO.2.ro")
        runner_up = base_proposal(**withheld, second_epg_id="HBO.2.HD.ro",
                                  decision_reason=lane.SECOND_EPG_ID_REASON)
        self.assertEqual(self.evaluate(base=runner_up)[0], "proposed_rows")
        outsider = base_proposal(**withheld, second_epg_id="HBO.2.hu", decision_reason=lane.SECOND_EPG_ID_REASON)
        self.assertEqual(self.evaluate(base=outsider)[0], "ambiguous_rows")
        family_veto = base_proposal(**withheld, decision_reason=lane.SAME_MARKET_FAMILY_VETO_REASON)
        self.assertEqual(self.evaluate(base=family_veto)[0], "ambiguous_rows")  # group unknown
        for group, expected in ((frozenset({"HBO.2.ro", "HBO.2.HD.ro"}), "proposed_rows"),
                                (frozenset({"HBO.2.ro", "HBO.Two.ro"}), "ambiguous_rows")):
            with self.subTest(group=sorted(group)):
                self.assertEqual(self.evaluate(base=family_veto, groups={"HBO.2.ro": group})[0], expected)
        other_reason = base_proposal(**withheld, decision_reason="Target catalog region is missing or ambiguous")
        self.assertEqual(self.evaluate(base=other_reason)[0], "skipped_matcher_decided_rows")

    def test_conflicting_v8_market_or_candidate_is_ambiguous(self):
        self.assertEqual(self.evaluate(base=base_proposal(explicit_market="HU"))[0], "ambiguous_rows")
        self.assertEqual(self.evaluate(base=base_proposal(explicit_market="EXYU"))[0], "proposed_rows")
        other = ("HBO.2.ro", "HBO.Two.ro")
        fuzzy = base_proposal(match_method="contextual_fuzzy", target_epg_id="HBO.Two.ro",
                              target_source="epgshare01", matcher_action="AUTO_EPGSHARE")
        self.assertEqual(self.evaluate(base=fuzzy, ids=other)[0], "ambiguous_rows")

    def test_special_rows_are_excluded(self):
        for item in (row("1", "RO: XXX Hot", category="ROMANIA"), row("1", "Channel 24 HD", category="ROMANIA"),
                     row("1", "##### ROMANIA #####"), row("1", channel_role="radio"),
                     row("1", channel_role="", category="ROMANIA | RADIO")):
            with self.subTest(name=item["channel_name"], role=item["channel_role"]):
                self.assertEqual(self.evaluate(item=item)[0], "excluded_special_rows")

    def test_selection_is_per_server_new_first_and_rotates_placeholders(self):
        def candidate(server, stream, kind):
            return lane.CountryCandidate((server, stream), kind, "RO", "hbo2", ("HBO.2.ro",))
        items = [candidate("server_1", str(i), lane.LANE_PLACEHOLDER) for i in range(5)]
        items += [candidate("server_1", "n", lane.LANE_NEW), candidate("server_2", "x", lane.LANE_PLACEHOLDER)]
        selected, deferred = lane.select_within_limit(items, limit=2, rotation=0)
        self.assertEqual([c.key for c in selected],
                         [("server_1", "n"), ("server_1", "0"), ("server_2", "x")])
        self.assertEqual(len(deferred), 4)
        rotated, _ = lane.select_within_limit(items, limit=2, rotation=1)
        self.assertEqual(rotated[1].key, ("server_1", "2"))

    def test_limits_are_shared_and_validated(self):
        self.assertEqual(automation_config.COUNTRY_IDENTITY_LIMITS, lane.COUNTRY_IDENTITY_LIMITS)
        self.assertEqual(automation_config.validate_run_limits(country_identity_limit="500"),
                         {"country_identity_limit": 500})
        for value in (7, True, "500", -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                lane.validate_limit(value)
        with self.assertRaises(sync.SyncError):
            sync.run_sync(table=None, inventories=(), output_dir=Path("."), generated_at=GENERATED_AT,
                          snapshot_out=Path("x"), country_identity_limit=7)

    def test_publisher_enables_bounded_lane_only_in_write_mode(self):
        publisher = (REPO_ROOT / ".github" / "workflows" / "main.yml").read_text(encoding="utf-8")
        self.assertIn("EPG_COUNTRY_IDENTITY_LIMIT: ${{ vars.EPG_COUNTRY_IDENTITY_LIMIT || '500' }}", publisher)
        self.assertIn('--country-identity-limit "$EPG_COUNTRY_IDENTITY_LIMIT"', publisher)
        self.assertIn("--country-identity-limit 0", publisher)
        manual = (REPO_ROOT / ".github" / "workflows" / "channel_inventory_sync.yml").read_text(encoding="utf-8")
        self.assertIn('--country-identity-limit "$COUNTRY_IDENTITY_LIMIT"', manual)


if __name__ == "__main__":
    unittest.main()
