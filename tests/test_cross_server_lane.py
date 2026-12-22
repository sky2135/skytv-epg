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
import country_identity_lane as country_lane  # noqa: E402
import cross_server_lane as lane  # noqa: E402
import learn_from_approved_report as report  # noqa: E402
import match_confidence as confidence  # noqa: E402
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
    automatic_mapping_provenance_note,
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
SCHEDULES = {"HBO.2.ro": STRONG, "Other.Film.ro": STRONG, "Good.Channel.us2": STRONG}
SECTIONS = {"RO1": ("HBO.2.ro", "Other.Film.ro"), "US2": ("Good.Channel.us2",)}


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


def support(stream_id: str, tier: str = "human", *, server_id: str = "server_2",
            name: str = "RO: HBO 2", epg_id: str = "HBO.2.ro", category: str = "EUROPE | ROMANIA",
            method: str = "strict") -> dict[str, str]:
    item = row(stream_id, name, server_id=server_id, category=category,
               enabled="TRUE", epg_id=epg_id, notes="")
    if tier == "human":
        item["action"] = "MANUAL"
    else:
        item["action"] = "AUTO_EPGSHARE"
        if tier == "legacy":
            item["notes"] = "auto-map-v1"
        else:
            item["notes"] = automatic_mapping_provenance_note(
                server_id=server_id, stream_id=stream_id, channel_name=name,
                category_name=category, epg_id=epg_id,
                match_method=lane.METHOD if tier == "lane" else method,
                market=epg_id.rsplit(".", 1)[1].upper(), source_sha256="a" * 64,
            )
            if tier == "lane":
                item["notes"] += " | cross-server-v1 source_server=server_3; tier=human; support_servers=1"
    return item


def provider(rows, server_id: str) -> sync.PanelInventory:
    categories = sorted({item["category_name"] for item in rows})
    ids = {name: f"cat{index}" for index, name in enumerate(categories)}
    return sync.PanelInventory(
        server_id=server_id, server_label=server_id, source="player_api",
        categories=[{"category_id": ids[name], "category_name": name} for name in categories],
        channels=[{
            "stream_id": item["stream_id"], "category_id": ids[item["category_name"]],
            "category_name": item["category_name"], "name": item["channel_name"],
            "epg_channel_id": "", "stream_icon": "",
        } for item in rows],
    )


def write_sources(base: Path, schedules, sections):
    channels = "".join(f'<channel id="{epg_id}"><display-name>{epg_id}</display-name></channel>'
                       for epg_id in schedules)
    programmes = "".join(
        f'<programme channel="{epg_id}" start="{start} +0000" stop="{stop} +0000"><title>{title}</title></programme>'
        for epg_id, items in schedules.items() for start, stop, title in items)
    with gzip.open(base / "all.xml.gz", "wb") as handle:
        handle.write(f'<?xml version="1.0"?><tv>{channels}{programmes}</tv>'.encode())
    lines = ["20260915120000"]
    for section, ids in sections.items():
        lines.extend((f"-- epg_ripper_{section} --", *ids))
    (base / "all.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")


def forged_binding(item):
    notes = item["notes"]
    marker = "binding_sha256="
    start = notes.index(marker) + len(marker)
    return {**item, "notes": notes[:start] + "0" * 64 + notes[start + 64:]}


class Engine:
    def build_inventory_profiles_v8(self, channels, category_names):
        return {}, {}


class Resolver:
    """v8 double: unmatched REVIEW with an explicit RO route unless overridden."""

    def __init__(self, overrides=None, routes=None):
        self.engine = Engine()
        self.overrides = dict(overrides or {})
        self.routes = dict(routes or {})
        self.registered = []

    def register_approved_aliases(self, aliases):
        self.registered.extend(aliases)
        return len(aliases)

    def resolve(self, item, **_kwargs):
        explicit, market = self.routes.get(item["channel_name"], (True, "RO"))
        query = SimpleNamespace(route_explicit=explicit, explicit_market=market,
                                route_plan=(market,) if market else ())
        return query, dict(self.overrides.get(item["channel_name"], {
            "action": "REVIEW", "source": "", "epg_id": "", "match_method": "unmatched",
            "reason": "no candidate in routed markets", "second_epg_id": "",
        }))


class Factory:
    def __init__(self, overrides=None, routes=None):
        self.resolver = Resolver(overrides, routes)

    def __call__(self, candidates, dummies):
        return MatcherRuntime(
            resolver=self.resolver, identity=IDENTITY,
            preflight=MatcherPreflight(True, "fixture"),
            approved_aliases_sha256="a" * 64, schedule_equivalences_sha256="b" * 64,
        )


class CrossServerIntegrationTests(unittest.TestCase):
    def run_lane(self, *, new=(), review=(), supports=(), schedules=SCHEDULES, sections=SECTIONS,
                 limit=500, country_limit=0, overrides=None, routes=None, quarantined=(),
                 inventory_overrides=None):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            write_sources(base, schedules, sections)
            inventory_rows = [dict(item) for item in (*new, *review, *supports)]
            for item in inventory_rows:
                item.update((inventory_overrides or {}).get((item["server_id"], item["stream_id"]), {}))
            servers = sorted({item["server_id"] for item in inventory_rows})
            return auto_match_and_spool(
                mapping_rows=[*review, *supports],
                inventories=[provider([item for item in inventory_rows if item["server_id"] == server], server)
                             for server in servers],
                new_rows=list(new), review_rows=list(review),
                quarantined_keys=quarantined,
                all_source_file=base / "all.xml.gz", all_source_catalog_file=base / "all.txt",
                spool_out=base / "spool.sqlite3", generated_at=GENERATED_AT,
                minimum_unique_channels=1, runtime_factory=Factory(overrides, routes),
                country_identity_limit=country_limit, cross_server_limit=limit,
            )

    @staticmethod
    def by_id(outcome):
        return {item["stream_id"]: item for item in outcome.rows}

    def assert_unchanged(self, outcome, stream_id="1"):
        result = self.by_id(outcome)[stream_id]
        self.assertEqual((result["action"], result["enabled"]), ("REVIEW", "FALSE"))
        self.assertNotIn(lane.NOTE_MARKER, result["notes"])
        return result

    def test_review_row_takes_the_human_approved_id_from_another_server(self):
        before = row("1")
        outcome = self.run_lane(review=[before], supports=[support("9", "human")])
        after = self.by_id(outcome)["1"]
        self.assertEqual((after["action"], after["enabled"], after["epg_id"]),
                         ("AUTO_EPGSHARE", "TRUE", "HBO.2.ro"))
        self.assertEqual((after["source"], after["epg_feed"]), ("epgshare01", "ALL_SOURCES1"))
        self.assertTrue(after["notes"].startswith(
            "auto-map-v2 method=cross_server_approved; market=RO; source_sha256="))
        self.assertIn(" | cross-server-v1 source_server=server_2; tier=human; support_servers=1 | auto-map-v1",
                      after["notes"])
        self.assertTrue(after["notes"].endswith("| discovery note"))
        self.assertIn("method=cross_server_approved", after["reason"])
        # The Sheet REVIEW boundary accepts it as an ordinary Smart-Rules approval.
        sync._validate_review_update(before, after)
        stats = outcome.cross_server_stats
        self.assertEqual(
            (stats["proposed_rows"], stats["probed_rows"], stats["applied_rows"],
             stats["review_applied_rows"], stats["human_support_rows"]),
            (1, 1, 1, 1, 1))
        self.assertEqual(outcome.recheck_approved_rows, 1)
        summary = outcome.summary_fields()
        self.assertEqual(summary["cross_server_review_applied_rows"], 1)
        self.assertEqual(summary["cross_server_limit"], 500)
        # Diagnostic confidence of the applied row.
        self.assertEqual(stats["confidence_scored_rows"], 1)
        self.assertEqual(stats["confidence_mean"], outcome.match_confidence_by_key[("server_1", "1")])
        self.assertGreaterEqual(stats["confidence_mean"], confidence.MEDIUM_BAND)
        # Never learned alias knowledge, never support for a later lane run.
        self.assertIsNone(integration._automatic_memory_provenance(after, expected_market="RO"))
        self.assertTrue(lane.is_lane_produced(after))
        self.assertFalse(confidence.is_approved_real_row(after))

    def test_new_row_takes_a_bound_automatic_approval(self):
        outcome = self.run_lane(new=[row("1")], supports=[support("9", "bound")])
        after = self.by_id(outcome)["1"]
        self.assertEqual((after["action"], after["enabled"], after["epg_id"]),
                         ("AUTO_EPGSHARE", "TRUE", "HBO.2.ro"))
        self.assertIn("tier=bound", after["notes"])
        stats = outcome.cross_server_stats
        self.assertEqual((stats["new_applied_rows"], stats["bound_support_rows"]), (1, 1))
        self.assertEqual(outcome.summary_fields()["auto_matched_rows"], 1)

    def test_country_identity_approval_is_bound_support(self):
        outcome = self.run_lane(new=[row("1")], supports=[support("9", "bound", method="country_exact_identity")])
        self.assertEqual(self.by_id(outcome)["1"]["enabled"], "TRUE")

    def test_disabled_by_default(self):
        outcome = self.run_lane(review=[row("1")], supports=[support("9")], limit=0)
        self.assert_unchanged(outcome)
        self.assertEqual(outcome.cross_server_stats["eligible_rows"], 0)
        self.assertEqual(outcome.summary_fields()["cross_server_applied_rows"], 0)

    def test_conflicting_approvals_leave_the_row_unchanged(self):
        cases = {
            "two other servers": [support("9", server_id="server_2"),
                                  support("8", server_id="server_3", epg_id="Other.Film.ro")],
            # A same-server approval cannot support, but it can still disagree.
            "same server dissent": [support("9", server_id="server_2"),
                                    support("7", server_id="server_1", epg_id="Other.Film.ro")],
            # Unbound legacy rows can veto.
            "legacy dissent": [support("9", server_id="server_2"),
                               support("8", "legacy", server_id="server_3", epg_id="Other.Film.ro")],
        }
        for label, supports in cases.items():
            with self.subTest(label):
                outcome = self.run_lane(review=[row("1")], supports=supports)
                self.assert_unchanged(outcome)
                self.assertEqual(outcome.cross_server_stats["conflict_rows"], 1)
                self.assertEqual(outcome.cross_server_stats["probed_rows"], 0)

    def test_weak_or_stale_support_is_refused(self):
        cases = {
            "legacy only": dict(supports=[support("9", "legacy")]),
            "same server only": dict(supports=[support("9", server_id="server_1")]),
            "provider label changed": dict(
                supports=[support("9")],
                inventory_overrides={("server_2", "9"): {"channel_name": "RO: HBO 2 Extra"}}),
            "quarantined support": dict(supports=[support("9")], quarantined=[("server_2", "9")]),
            "forged binding": dict(supports=[forged_binding(support("9", "bound"))]),
        }
        for label, kwargs in cases.items():
            with self.subTest(label):
                outcome = self.run_lane(review=[row("1")], **kwargs)
                self.assert_unchanged(outcome)
                self.assertEqual(outcome.cross_server_stats["refused_weak_support_rows"], 1)

    def test_lane_rows_and_placeholders_are_never_evidence(self):
        cases = {
            "lane produced": support("9", "lane"),
            "lane marker only": {**support("9", "legacy"), "notes": "cross-server-v1 source_server=server_3"},
            "disabled": {**support("9"), "enabled": "FALSE"},
            "synthetic": support("9", epg_id="Synthetic.Movie.local"),
            "review action": {**support("9"), "action": "REVIEW"},
        }
        for label, item in cases.items():
            with self.subTest(label):
                outcome = self.run_lane(review=[row("1")], supports=[item])
                self.assert_unchanged(outcome)
                self.assertEqual(outcome.cross_server_stats["no_support_rows"], 1)

    def test_no_chaining_through_a_lane_result(self):
        first = self.run_lane(review=[row("1")], supports=[support("9", server_id="server_3")])
        produced = self.by_id(first)["1"]
        self.assertEqual(produced["enabled"], "TRUE")
        outcome = self.run_lane(review=[row("5", server_id="server_2")], supports=[produced])
        self.assert_unchanged(outcome, "5")
        self.assertEqual(outcome.cross_server_stats["no_support_rows"], 1)

    def test_failed_programme_gate_is_refused(self):
        outcome = self.run_lane(review=[row("1")], supports=[support("9")],
                                schedules={**SCHEDULES, "HBO.2.ro": WEAK})
        self.assert_unchanged(outcome)
        stats = outcome.cross_server_stats
        self.assertEqual((stats["probed_rows"], stats["rejected_programme_gate_rows"], stats["applied_rows"]),
                         (1, 1, 0))
        self.assertEqual(outcome.recheck_rejected_programme_gates, 1)

    def test_id_missing_from_the_catalog_is_refused(self):
        outcome = self.run_lane(review=[row("1")], supports=[support("9", epg_id="HBO.Old.ro")])
        self.assert_unchanged(outcome)
        self.assertEqual(outcome.cross_server_stats["refused_catalog_rows"], 1)

    def test_special_rows_are_never_touched(self):
        special = [
            row("adult", "RO: HBO 2", category="ROMANIA | ADULTS"),
            row("music", genre="music"),
            row("music-name", "RO: HBO 2 Music"),
            row("radio", channel_role="radio"),
            row("event", channel_role="event"),
            row("ppv", channel_role="ppv"),
            row("virtual", channel_role="virtual"),
            row("timeshift", "RO: HBO 2 +1", channel_role=""),
            row("timeshift-2", "RO: HBO 2 (+2)"),
            row("heading", "##### ROMANIA #####"),
            row("generic", "Channel 24 HD"),
            row("quarantined"),
            row("native", server_id="server_3", source="panel", epg_feed="PANEL", epg_id="hbo2.ro"),
        ]
        outcome = self.run_lane(review=special, supports=[support("9")],
                                quarantined=[("server_1", "quarantined")])
        by_id = self.by_id(outcome)
        for original in special:
            with self.subTest(stream_id=original["stream_id"]):
                self.assertEqual(by_id[original["stream_id"]]["enabled"], "FALSE")
                self.assertNotIn("cross_server_approved", by_id[original["stream_id"]]["notes"])
        self.assertEqual(outcome.cross_server_stats["excluded_special_rows"], len(special))
        self.assertEqual(outcome.cross_server_stats["probed_rows"], 0)

    def test_matcher_decisions_are_never_overridden(self):
        dummy = {"RO: HBO 2": {
            "action": "AUTO_DUMMY", "source": "dummy", "epg_id": "24.7.dummy.us",
            "match_method": "safety_rule", "reason": "continuous 24/7 stream", "second_epg_id": "",
        }}
        outcome = self.run_lane(review=[row("1")], supports=[support("9")], overrides=dummy)
        self.assertNotEqual(self.by_id(outcome)["1"]["epg_id"], "HBO.2.ro")
        self.assertEqual(outcome.cross_server_stats["skipped_matcher_decided_rows"], 1)

        own_match = {"RO: HBO 2": {
            "action": "AUTO_EPGSHARE", "source": "epgshare01", "epg_id": "HBO.2.ro",
            "match_method": "strict", "reason": "exact", "second_epg_id": "",
        }}
        outcome = self.run_lane(review=[row("1")], supports=[support("9")], overrides=own_match)
        after = self.by_id(outcome)["1"]
        self.assertEqual((after["enabled"], after["epg_id"]), ("TRUE", "HBO.2.ro"))
        self.assertIn("method=strict", after["notes"])
        self.assertEqual(outcome.cross_server_stats["skipped_matcher_decided_rows"], 1)

    def test_withheld_v8_match_to_another_id_is_a_conflict(self):
        runner_up = {"RO: HBO 2": {
            "action": "AUTO_EPGSHARE", "source": "epgshare01", "epg_id": "Other.Film.ro",
            "match_method": "strict", "reason": "exact", "second_epg_id": "HBO.2.ro",
        }}
        outcome = self.run_lane(review=[row("1")], supports=[support("9")], overrides=runner_up)
        self.assert_unchanged(outcome)
        self.assertEqual(outcome.cross_server_stats["refused_matcher_conflict_rows"], 1)

    def test_withheld_v8_match_to_the_same_id_is_resolved(self):
        runner_up = {"RO: HBO 2": {
            "action": "AUTO_EPGSHARE", "source": "epgshare01", "epg_id": "HBO.2.ro",
            "match_method": "strict", "reason": "exact", "second_epg_id": "Other.Film.ro",
        }}
        outcome = self.run_lane(review=[row("1")], supports=[support("9")], overrides=runner_up)
        self.assertEqual(self.by_id(outcome)["1"]["enabled"], "TRUE")
        self.assertIn("method=cross_server_approved", self.by_id(outcome)["1"]["notes"])

    def test_hd_sd_variants_need_the_same_quality_label(self):
        schedules = {**SCHEDULES, "HBO.2.HD.ro": STRONG}
        sections = {"RO1": ("HBO.2.ro", "HBO.2.HD.ro", "Other.Film.ro"), "US2": ("Good.Channel.us2",)}
        outcome = self.run_lane(review=[row("1", "RO: HBO 2 HD")], supports=[support("9")],
                                schedules=schedules, sections=sections)
        self.assert_unchanged(outcome)
        self.assertEqual(outcome.cross_server_stats["refused_variant_rows"], 1)
        outcome = self.run_lane(review=[row("1", "RO: HBO 2")], supports=[support("9")],
                                schedules=schedules, sections=sections)
        self.assertEqual(self.by_id(outcome)["1"]["epg_id"], "HBO.2.ro")
        self.assertEqual(self.by_id(outcome)["1"]["enabled"], "TRUE")
        # Without catalog variants the label difference does not matter.
        outcome = self.run_lane(review=[row("1", "RO: HBO 2 HD")], supports=[support("9")])
        self.assertEqual(self.by_id(outcome)["1"]["enabled"], "TRUE")

    def test_market_rules(self):
        # The provider's own market has no approval (the support is Hungarian).
        outcome = self.run_lane(review=[row("1")], supports=[support(
            "9", name="HU: HBO 2", category="EUROPE | HUNGARY", epg_id="HBO.2.hu")],
            schedules={**SCHEDULES, "HBO.2.hu": STRONG},
            sections={**SECTIONS, "HU1": ("HBO.2.hu",)})
        self.assert_unchanged(outcome)
        self.assertEqual(outcome.cross_server_stats["no_support_rows"], 1)
        # v8 routes the label to a different explicit country.
        outcome = self.run_lane(review=[row("1", "HBO 2", category="ROMANIA")], supports=[support("9")],
                                routes={"HBO 2": (True, "HU")})
        self.assert_unchanged(outcome)
        self.assertEqual(outcome.cross_server_stats["refused_market_rows"], 1)
        # No market at all.
        outcome = self.run_lane(review=[row("1", "HBO 2", category="MOVIES")], supports=[support("9")],
                                routes={"HBO 2": (False, "")})
        self.assert_unchanged(outcome)
        self.assertEqual(outcome.cross_server_stats["no_market_rows"], 1)
        # v8's explicit market is used when the label has none.
        outcome = self.run_lane(review=[row("1", "HBO 2", category="MOVIES")], supports=[support("9")])
        self.assertEqual(self.by_id(outcome)["1"]["enabled"], "TRUE")

    def test_country_lane_runs_first(self):
        outcome = self.run_lane(new=[row("1")], supports=[support("9")], country_limit=500)
        after = self.by_id(outcome)["1"]
        self.assertEqual((after["enabled"], after["epg_id"]), ("TRUE", "HBO.2.ro"))
        self.assertIn("method=country_exact_identity", after["notes"])
        self.assertEqual(outcome.cross_server_stats["skipped_matcher_decided_rows"], 1)

    def test_per_server_cap_is_respected(self):
        review = [row(str(index)) for index in range(101)]
        review.append(row("other", server_id="server_3"))
        outcome = self.run_lane(review=review, supports=[support("9")], limit=100)
        stats = outcome.cross_server_stats
        self.assertEqual((stats["proposed_rows"], stats["probed_rows"], stats["deferred_by_limit_rows"]),
                         (102, 101, 1))
        approved = [item for item in outcome.rows if item["action"] == "AUTO_EPGSHARE" and item["enabled"] == "TRUE"]
        self.assertEqual(sum(item["server_id"] == "server_1" for item in approved), 100)
        self.assertEqual(sum(item["server_id"] == "server_3" for item in approved), 1)

    def test_new_batch_cap_still_applies(self):
        new = [row(str(index)) for index in range(100)]
        published = support("500", server_id="server_1")
        outcome = self.run_lane(new=new, supports=[support("9"), published], limit=2500)
        approved = [item for item in outcome.rows if item["enabled"] == "TRUE"]
        self.assertEqual(len(approved), 35)
        self.assertEqual(outcome.new_approval_deferred_rows, 65)
        self.assertEqual(outcome.cross_server_stats["new_applied_rows"], 35)

    def test_a_wholly_new_server_loads_in_one_run(self):
        new = [row(str(index)) for index in range(100)]
        outcome = self.run_lane(new=new, supports=[support("9")], limit=2500)
        self.assertEqual(sum(item["enabled"] == "TRUE" for item in outcome.rows), 100)
        self.assertEqual(outcome.new_approval_deferred_rows, 0)

    def test_invalid_limit_is_rejected(self):
        with self.assertRaises(integration.AutoMatchError):
            self.run_lane(review=[row("1")], supports=[support("9")], limit=7)


class PinnedMatcherTests(unittest.TestCase):
    """The real frozen v8 matcher withholds HD/SD variants; one approval elsewhere resolves them."""

    def run_pinned(self, review_name: str, supports, ids=("HBO.2.ro", "HBO.2.HD.ro")):
        review = [row("1", review_name)]
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            write_sources(base, {epg_id: STRONG for epg_id in ids}, {"RO1": ids})
            return auto_match_and_spool(
                mapping_rows=[*review, *supports],
                inventories=[provider(review, "server_1"), provider(list(supports), "server_2")],
                new_rows=[], review_rows=review,
                all_source_file=base / "all.xml.gz", all_source_catalog_file=base / "all.txt",
                spool_out=base / "spool.sqlite3", generated_at=GENERATED_AT,
                minimum_unique_channels=1, cross_server_limit=500,
            )

    def test_single_bound_approval_resolves_the_withheld_variant(self):
        outcome = self.run_pinned("RO: HBO 2", [support("9", "bound")])
        result = outcome.rows[0]
        self.assertEqual((result["epg_id"], result["enabled"]), ("HBO.2.ro", "TRUE"))
        self.assertIn("method=cross_server_approved", result["notes"])
        self.assertEqual(outcome.cross_server_stats["review_applied_rows"], 1)

    def test_approval_of_the_other_variant_conflicts_with_v8(self):
        outcome = self.run_pinned("RO: HBO 2", [support("9", "bound", name="RO: HBO 2 HD", epg_id="HBO.2.HD.ro")])
        self.assertEqual(outcome.rows[0]["enabled"], "FALSE")
        stats = outcome.cross_server_stats
        self.assertEqual(stats["applied_rows"], 0)
        self.assertEqual(stats["refused_matcher_conflict_rows"] + stats["refused_variant_rows"], 1)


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


class CrossServerUnitTests(unittest.TestCase):
    IDS = ("HBO.2.ro", "Other.Film.ro")

    def evaluate(self, *, item=None, base=None, supports=(support("9"),), ids=IDS, lane_name=lane.LANE_REVIEW,
                 current=None):
        snapshot = CatalogSnapshot.from_ids(
            ids, source_sha256="a" * 64,
            regions_by_id={epg_id: epg_id.rsplit(".", 1)[1].upper() for epg_id in ids},
            kinds_by_id={epg_id: "real" for epg_id in ids})
        index = lane.ApprovedSupportIndex.from_rows(
            supports,
            current_keys=current if current is not None else {(s["server_id"], s["stream_id"]) for s in supports})
        return lane.evaluate_row(
            key=("server_1", "1"), lane=lane_name, row=item or row("1"), base=base or base_proposal(),
            support=index,
            competitors=country_lane.CompetitorIndex.from_routes(
                (i, i.rsplit(".", 1)[1].upper()) for i in ids),
            matcher_catalog=snapshot)

    def test_candidate_carries_source_server_and_strongest_tier(self):
        outcome, candidate = self.evaluate(supports=(
            support("9", "bound", server_id="server_2"), support("8", "human", server_id="server_3")))
        self.assertEqual(outcome, "proposed_rows")
        self.assertEqual((candidate.epg_id, candidate.market, candidate.source_server, candidate.tier,
                          candidate.support_servers), ("HBO.2.ro", "RO", "server_3", "human", 2))
        proposal = lane.provisional_proposal(base_proposal(), candidate)
        self.assertTrue(proposal.eligible_for_finalization)
        self.assertEqual((proposal.match_method, proposal.target_epg_id, proposal.explicit_market),
                         (lane.METHOD, "HBO.2.ro", "RO"))
        self.assertIn("source_server=server_3", proposal.matcher_reason)

    def test_refusal_paths(self):
        cases = {
            "excluded_special_rows": dict(item=row("1", channel_role="radio")),
            "skipped_matcher_decided_rows": dict(base=base_proposal(match_method="panel")),
            "no_market_rows": dict(item=row("1", "HBO 2", category="MOVIES"),
                                   base=base_proposal(route_explicit=False, explicit_market="")),
            "no_support_rows": dict(supports=()),
            "conflict_rows": dict(supports=(support("9"), support("8", server_id="server_3",
                                                                  epg_id="Other.Film.ro"))),
            "refused_weak_support_rows": dict(current=set()),
            "refused_market_rows": dict(item=row("1", "HBO 2", category="ROMANIA"),
                                        base=base_proposal(explicit_market="HU")),
            "refused_matcher_conflict_rows": dict(base=base_proposal(
                match_method="contextual_fuzzy", target_epg_id="Other.Film.ro",
                target_source="epgshare01", matcher_action="AUTO_EPGSHARE")),
            "refused_catalog_rows": dict(ids=("Other.Film.ro",)),
            "refused_variant_rows": dict(item=row("1", "RO: HBO 2 HD"), ids=("HBO.2.ro", "HBO.2.HD.ro")),
        }
        for expected, kwargs in cases.items():
            with self.subTest(expected):
                outcome, candidate = self.evaluate(**kwargs)
                self.assertEqual(outcome, expected)
                self.assertIsNone(candidate)

    def test_lane_and_status_rules(self):
        self.assertEqual(self.evaluate(lane_name="placeholder")[0], "excluded_special_rows")
        self.assertEqual(self.evaluate(item=row("1", enabled="TRUE"))[0], "excluded_special_rows")
        self.assertEqual(self.evaluate(item=row("1", action="MANUAL"))[0], "excluded_special_rows")
        self.assertEqual(self.evaluate(lane_name=lane.LANE_NEW, item=row("1", action=""))[0], "proposed_rows")
        # Server 1 legacy panel rows may still be replaced by EPGShare.
        self.assertEqual(self.evaluate(item=row("1", source="panel", epg_id="x"))[0], "proposed_rows")
        self.assertEqual(lane.row_exclusion_reason(
            row("1", server_id="server_2", source="panel", epg_id="x"), lane=lane.LANE_REVIEW),
            "provider-native guide is preferred")
        for name in ("RO: HBO 2 +1", "HBO+1", "Channel 4+1", "HBO 2 + 1", "HBO Plus One", "HBO Timeshift"):
            with self.subTest(name=name):
                self.assertTrue(lane.row_exclusion_reason(row("1", name, channel_role=""), lane=lane.LANE_NEW))
        # A Sheet role of "linear" cannot hide the lane's own timeshift check.
        self.assertEqual(lane.row_exclusion_reason(row("1", "RO: HBO 2 +1", channel_role="linear"), lane=lane.LANE_NEW),
                         "timeshift channel")
        # With no Sheet role, the builder now infers the spaced "+1" itself.
        self.assertEqual(lane.row_exclusion_reason(row("1", "RO: HBO 2 +1", channel_role=""), lane=lane.LANE_NEW),
                         "channel role is not linear")
        for name in ("Canal+ Sport", "HBO 2"):
            with self.subTest(name=name):
                self.assertEqual(lane.row_exclusion_reason(row("1", name, channel_role=""), lane=lane.LANE_NEW), "")

    def test_bound_provenance_is_verified(self):
        item = support("9", "bound")
        self.assertEqual(lane.bound_auto_map_method(item, "ro"), "strict")
        self.assertEqual(lane.bound_auto_map_method(item, "hu"), "")
        self.assertEqual(lane.bound_auto_map_method({**item, "stream_id": "10"}, "ro"), "")
        self.assertEqual(lane.bound_auto_map_method({**item, "notes": item["notes"] + " | " + item["notes"]}, "ro"), "")
        index = lane.ApprovedSupportIndex.from_rows([item, support("8", "lane")], current_keys={("server_2", "9")})
        self.assertEqual([entry.tier for entries in index.by_key_market.values() for entry in entries], ["bound"])
        self.assertEqual(len(index), 1)

    def test_support_with_a_foreign_label_is_not_evidence(self):
        item = support("9", name="HU: HBO 2", category="EUROPE | HUNGARY")  # target is .ro
        self.assertEqual(len(lane.ApprovedSupportIndex.from_rows([item], current_keys=set())), 0)

    def test_annotate_notes(self):
        candidate = lane.CrossServerCandidate(("server_1", "1"), lane.LANE_REVIEW, "RO", "HBO.2.ro",
                                              "server_2", "human", 1)
        self.assertIsNone(lane.annotate_notes("auto-map-v1 method=strict", candidate))
        bound = automatic_mapping_provenance_note(
            server_id="server_1", stream_id="1", channel_name="RO: HBO 2", category_name="EUROPE | ROMANIA",
            epg_id="HBO.2.ro", match_method=lane.METHOD, market="RO", source_sha256="a" * 64)
        notes = lane.annotate_notes(bound + " | " + "x" * 400, candidate)
        self.assertLessEqual(len(notes), 500)
        self.assertIn(" | cross-server-v1 source_server=server_2; tier=human; support_servers=1 | auto-map-v1", notes)
        self.assertEqual(integration._AUTO_MAP_V2_PROVENANCE_RE.search(notes).group("method"), lane.METHOD)
        self.assertNotIn(lane.METHOD, integration.SAFE_REAL_METHODS)

    def test_quality_tags(self):
        self.assertEqual(lane.quality_tag("RO: HBO 2 FHD"), frozenset({"fhd"}))
        self.assertEqual(lane.quality_tag("RO: HBO 2"), frozenset())
        self.assertNotEqual(lane.quality_tag("HBO 2 HD"), lane.quality_tag("HBO 2 SD"))

    def test_selection_is_per_server_new_first_and_rotates_review_rows(self):
        def candidate(server, stream, kind):
            return lane.CrossServerCandidate((server, stream), kind, "RO", "HBO.2.ro", "server_3", "human", 1)
        items = [candidate("server_1", str(i), lane.LANE_REVIEW) for i in range(5)]
        items += [candidate("server_1", "n", lane.LANE_NEW), candidate("server_2", "x", lane.LANE_REVIEW)]
        selected, deferred = lane.select_within_limit(items, limit=2, rotation=0)
        self.assertEqual([c.key for c in selected], [("server_1", "n"), ("server_1", "0"), ("server_2", "x")])
        self.assertEqual(len(deferred), 4)
        rotated, _ = lane.select_within_limit(items, limit=2, rotation=1)
        self.assertEqual(rotated[1].key, ("server_1", "2"))

    def test_confidence_is_diagnostic_and_weighted(self):
        self.assertEqual(lane.METHOD, confidence.CROSS_SERVER_METHOD)
        self.assertEqual(confidence.method_points(lane.METHOD), 32)
        self.assertEqual(lane.confidence_stats([90, 40]),
                         {"confidence_scored_rows": 2, "confidence_mean": 65,
                          "confidence_min": 40, "confidence_low_rows": 1})
        self.assertEqual(lane.confidence_stats([])["confidence_scored_rows"], 0)

    def test_report_ignores_lane_rows(self):
        rows = [row("1"), support("9", "lane")]
        self.assertEqual(report.build_report(rows)["totals"].get("candidate_rows", 0), 0)
        rows = [row("1"), support("9", "bound")]
        self.assertEqual(report.build_report(rows)["totals"]["unanimous_rows"], 1)

    def test_limits_are_shared_and_validated(self):
        self.assertEqual(automation_config.CROSS_SERVER_LIMITS, lane.CROSS_SERVER_LIMITS)
        self.assertEqual(automation_config.validate_run_limits(cross_server_limit="500"),
                         {"cross_server_limit": 500})
        with self.assertRaises(ValueError):
            automation_config.validate_run_limits(cross_server_limit="7")
        for value in (7, True, "500", -1):
            with self.subTest(value=value), self.assertRaises(ValueError):
                lane.validate_limit(value)
        with self.assertRaises(sync.SyncError):
            sync.run_sync(table=None, inventories=(), output_dir=Path("."), generated_at=GENERATED_AT,
                          snapshot_out=Path("x"), cross_server_limit=7)
        self.assertEqual(sync.parse_args(["--cross-server-limit", "100"]).cross_server_limit, 100)
        self.assertEqual(sync.parse_args([]).cross_server_limit, 0)
        with self.assertRaises(SystemExit):
            sync.parse_args(["--cross-server-limit", "7"])

    def test_workflows_enable_the_bounded_lane_only_in_write_mode(self):
        publisher = (REPO_ROOT / ".github" / "workflows" / "main.yml").read_text(encoding="utf-8")
        self.assertIn("EPG_CROSS_SERVER_LIMIT: ${{ vars.EPG_CROSS_SERVER_LIMIT || '500' }}", publisher)
        self.assertIn('cross_server_limit=os.environ["EPG_CROSS_SERVER_LIMIT"]', publisher)
        self.assertIn('--cross-server-limit "$EPG_CROSS_SERVER_LIMIT"', publisher)
        self.assertIn("--cross-server-limit 0", publisher)
        self.assertIn('"cross_server_review_applied_rows"', publisher)
        manual = (REPO_ROOT / ".github" / "workflows" / "channel_inventory_sync.yml").read_text(encoding="utf-8")
        self.assertIn('--cross-server-limit "$CROSS_SERVER_LIMIT"', manual)
        self.assertIn("CROSS_SERVER_LIMIT: ${{ inputs.cross_server_limit }}", manual)
        self.assertIn('cross_server_limit=required("CROSS_SERVER_LIMIT")', manual)


if __name__ == "__main__":
    unittest.main()
