from __future__ import annotations

import gzip
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import audit_live_enrichment
import build_epg_streaming as builder
import tvmaze_programme_fill as tvmaze
from epg_programme_details import details_json, parse_details_json

if __package__:
    from .test_build_epg_streaming import _mapping_bytes, _mapping_row, _xmltv_time
else:
    from test_build_epg_streaming import _mapping_bytes, _mapping_row, _xmltv_time


NOW = 1_800_000_000  # 2027-01-15T08:00:00Z
NOW_ISO = datetime.fromtimestamp(NOW, tz=timezone.utc).isoformat()


def iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def api_item(
    *,
    episode_id: int = 9001,
    show_name: str = "Night Detectives",
    airstamp: int = NOW,
    network: str = "BBC One",
    network_id: int = 1,
    country: str = "GB",
    name: str = "The Locked Room",
    season: int | None = 2,
    number: int | None = 5,
    summary: str = "<p>A detective &amp; her partner investigate.</p>",
    image: str | None = "https://static.tvmaze.com/uploads/images/original_untouched/1/9001.jpg",
    genres: list[str] | None = None,
    show_summary: str = "<p>Crime drama series.</p>",
) -> dict:
    return {
        "id": episode_id,
        "url": f"https://www.tvmaze.com/episodes/{episode_id}/night-detectives",
        "name": name,
        "season": season,
        "number": number,
        "airdate": datetime.fromtimestamp(airstamp, tz=timezone.utc).date().isoformat(),
        "airstamp": iso(airstamp),
        "summary": summary,
        "image": {"medium": image, "original": image} if image else None,
        "show": {
            "id": episode_id + 100_000,
            "name": show_name,
            "genres": ["Drama", "Crime"] if genres is None else genres,
            "summary": show_summary,
            "image": None,
            "network": {"id": network_id, "name": network, "country": {"code": country}},
        },
    }


def episodes(*items: dict) -> list[tvmaze.TvmazeEpisode]:
    result = []
    for item in items:
        record = tvmaze.reduce_schedule_item(item, item["show"]["network"]["country"]["code"])
        assert record is not None
        result.append(tvmaze._episode_from_record(record))
    return result


def programme_xml(channel: str, start: int, title: str, extra: str = "", stop: int | None = None) -> str:
    return (f'<programme channel="{channel}" start="{_xmltv_time(start)}" '
            f'stop="{_xmltv_time(stop or start + 3600)}"><title>{title}</title>{extra}</programme>')


def source_xml(*programmes: str, channels: dict[str, str] | None = None) -> str:
    channels = channels or {"BBC.One.HD.uk": "BBC One HD"}
    channel_xml = "".join(
        f'<channel id="{channel_id}"><display-name>{name}</display-name></channel>'
        for channel_id, name in channels.items()
    )
    return f"<tv>{channel_xml}{''.join(programmes)}</tv>"


class DatabaseCase(unittest.TestCase):
    def build_db(self, xml: str, mapping_rows: list[dict[str, str]] | None = None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        mapping_rows = mapping_rows or [_mapping_row(
            server_id="server_1", stream_id="101", channel_name="UK: BBC ONE FHD",
            category_name="UK", epg_id="BBC.One.HD.uk",
        )]
        rows = builder.parse_mapping_csv(_mapping_bytes(mapping_rows), {"server_1"})
        source = root / "source.xml"
        source.write_text(xml, encoding="utf-8")
        connection = builder.create_database(root / "build.sqlite3")
        self.addCleanup(connection.close)
        wanted = {row.epg_id for row in rows if not row.uses_local_synthetic}
        builder.ingest_xmltv_source(connection=connection, path=source, source_key="epgshare01",
                                    wanted_ids=wanted, window_start=NOW - 86400)
        return connection, rows

    @staticmethod
    def programme(connection, start: int, channel: str = "BBC.One.HD.uk"):
        row = connection.execute(
            "SELECT title, subtitle, description, categories_json, details_json FROM programmes "
            "WHERE channel_key = ? AND start_epoch = ?", (channel, start)).fetchone()
        return {"title": row[0], "subtitle": row[1], "description": row[2],
                "categories": json.loads(row[3]), "details": parse_details_json(row[4])}


class NormalizationTests(unittest.TestCase):
    def test_channel_names_ignore_quality_country_and_punctuation(self):
        self.assertEqual(tvmaze.normalize_channel_name("BBC.One.HD", "GB"), "bbcone")
        self.assertEqual(tvmaze.normalize_channel_name("BBC One", "GB"), "bbcone")
        self.assertEqual(tvmaze.normalize_channel_name("StarPlus", "IN"), "starplus")
        self.assertEqual(tvmaze.normalize_channel_name("Star Plus HD India", "IN"), "starplus")
        self.assertEqual(tvmaze.normalize_channel_name("Sky Sports+", "GB"), "skysportsplus")
        # Regional editions remain distinct channels.
        self.assertNotEqual(tvmaze.normalize_channel_name("BBC One London", "GB"), "bbcone")

    def test_epg_id_country_comes_only_from_supported_suffixes(self):
        self.assertEqual(tvmaze.epg_id_country_and_stem("BBC.One.HD.uk"), ("GB", "BBC.One.HD"))
        self.assertEqual(tvmaze.epg_id_country_and_stem("CBS.us"), ("US", "CBS"))
        self.assertEqual(tvmaze.epg_id_country_and_stem("CTV.ca"), ("CA", "CTV"))
        self.assertEqual(tvmaze.epg_id_country_and_stem("StarPlus.in"), ("IN", "StarPlus"))
        self.assertEqual(tvmaze.epg_id_country_and_stem("ZDF.de"), ("", ""))
        self.assertEqual(tvmaze.epg_id_country_and_stem("Movie.Dummy.us"), ("", ""))
        self.assertEqual(tvmaze.epg_id_country_and_stem("NoSuffix"), ("", ""))

    def test_titles_compare_exactly_after_case_and_punctuation_folding(self):
        self.assertEqual(tvmaze.normalize_title("Law & Order: SVU"), tvmaze.normalize_title("law and order svu"))
        self.assertNotEqual(tvmaze.normalize_title("Night Detectives"), tvmaze.normalize_title("Night Detectives Live"))

    def test_schedule_items_are_reduced_and_bounded(self):
        record = tvmaze.reduce_schedule_item(api_item(), "GB")
        self.assertEqual(record["summary"], "A detective & her partner investigate.")
        self.assertEqual(record["show"]["network"], {"id": 1, "name": "BBC One", "country": "GB"})
        self.assertIsNone(tvmaze.reduce_schedule_item(api_item(country="US"), "GB"))
        web_only = api_item()
        web_only["show"]["network"] = None
        self.assertIsNone(tvmaze.reduce_schedule_item(web_only, "GB"))
        no_airstamp = api_item()
        no_airstamp["airstamp"] = "2027-01-15T08:00:00"  # no offset
        self.assertIsNone(tvmaze.reduce_schedule_item(no_airstamp, "GB"))
        unsafe_image = api_item(image="https://evil.example/x.jpg")
        self.assertEqual(tvmaze.reduce_schedule_item(unsafe_image, "GB")["image"], "")


class FetchAndCacheTests(unittest.TestCase):
    class Response:
        def __init__(self, status: int, payload=None):
            self.status_code = status
            self.content = json.dumps(payload).encode() if payload is not None else b""

    def test_fetch_writes_verified_cache_and_retries_rate_limits(self):
        calls = []
        responses = {
            ("GB", "2027-01-14"): [self.Response(429), self.Response(200, [api_item(airstamp=NOW - 86400)])],
            ("GB", "2027-01-15"): [self.Response(200, [api_item(episode_id=9002)])],
        }

        class Session:
            def get(self, url, *, params, headers, timeout):
                calls.append((url, params["country"], params["date"]))
                queue = responses.get((params["country"], params["date"]))
                return queue.pop(0) if queue else FetchAndCacheTests.Response(404)

        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary)
            manifest = tvmaze.fetch_schedules(
                destination, start_epoch=NOW - 3600, end_epoch=NOW + 3600,
                countries=("GB",), session=Session(), sleep=lambda _seconds: None, now=lambda: NOW,
            )
            self.assertEqual([entry["file"] for entry in manifest["files"]],
                             ["GB-2027-01-14.json", "GB-2027-01-15.json"])
            self.assertEqual(manifest["failures"], [])
            self.assertEqual(manifest["attribution"]["license"], "CC BY-SA 4.0")
            self.assertTrue(all(call[0] == tvmaze.API_URL for call in calls))
            self.assertEqual(len(calls), 3)  # one 429 retry

            loaded, status = tvmaze.load_schedules(destination)
            self.assertEqual(status["status"], "loaded")
            self.assertEqual([episode.episode_id for episode in loaded], [9001, 9002])

            # A modified cached file is rejected as a whole.
            path = destination / "GB-2027-01-15.json"
            path.write_text(path.read_text().replace("Night Detectives", "Injected Show"))
            loaded, status = tvmaze.load_schedules(destination)
            self.assertEqual(loaded, [])
            self.assertEqual(status, {"status": "unavailable", "reason": "TVmaze schedule file checksum mismatch."})

    def test_failed_requests_are_disclosed_and_missing_cache_is_skipped(self):
        class Session:
            def get(self, *_args, **_kwargs):
                raise ConnectionError("offline")

        with tempfile.TemporaryDirectory() as temporary:
            manifest = tvmaze.fetch_schedules(
                Path(temporary), start_epoch=NOW, end_epoch=NOW, countries=("IN",),
                session=Session(), sleep=lambda _seconds: None, now=lambda: NOW,
            )
            self.assertEqual(manifest["files"], [])
            self.assertEqual({item["result"] for item in manifest["failures"]}, {"request error"})
            self.assertEqual(tvmaze.load_schedules(Path(temporary))[1]["status"], "loaded")
            self.assertEqual(tvmaze.load_schedules(Path(temporary) / "absent")[1]["status"], "unavailable")
        self.assertEqual(tvmaze.load_schedules(None), ([], {"status": "disabled"}))


class FillTests(DatabaseCase):
    def test_fills_every_empty_field_with_attribution(self):
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives")))
        result = tvmaze.fill_programmes(connection, rows, episodes(api_item(airstamp=NOW + 240)))
        self.assertEqual(result["filledProgrammes"], 1)
        self.assertEqual(result["matchedChannels"], 1)
        filled = self.programme(connection, NOW)
        self.assertEqual(filled["title"], "Night Detectives")
        self.assertEqual(filled["subtitle"], "The Locked Room")
        self.assertEqual(filled["description"], "A detective & her partner investigate.")
        self.assertEqual(filled["categories"], ["Drama", "Crime"])
        self.assertEqual(filled["details"]["episode"], [
            {"system": "xmltv_ns", "value": "1.4."}, {"system": "onscreen", "value": "S02E05"}])
        self.assertEqual(filled["details"]["icon"],
                         "https://static.tvmaze.com/uploads/images/original_untouched/1/9001.jpg")
        self.assertEqual(filled["details"]["date"], "20270115")
        self.assertEqual(filled["details"]["metadataAttribution"], {
            "source": "TVmaze",
            "sourceUrl": "https://www.tvmaze.com/episodes/9001/night-detectives",
            "license": "CC BY-SA 4.0",
            "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0/",
            "fields": ["subtitle", "episode", "description", "icon", "categories", "date"],
        })
        self.assertEqual(result["filledFieldCounts"]["subtitle"], 1)

    def test_existing_source_data_is_never_overwritten(self):
        extra = ("<sub-title>Source Episode</sub-title><desc>Source description.</desc>"
                 "<category>Source Genre</category><episode-num system=\"onscreen\">S9 E9</episode-num>"
                 "<date>1999</date>")
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives", extra)))
        tvmaze.fill_programmes(connection, rows, episodes(api_item()))
        filled = self.programme(connection, NOW)
        self.assertEqual(filled["subtitle"], "Source Episode")
        self.assertEqual(filled["description"], "Source description.")
        self.assertEqual(filled["categories"], ["Source Genre"])
        self.assertEqual(filled["details"]["episode"], [{"system": "onscreen", "value": "S9 E9"}])
        self.assertEqual(filled["details"]["date"], "1999")
        # Only the empty artwork field was filled, and only it is attributed.
        self.assertEqual(filled["details"]["metadataAttribution"]["fields"], ["icon"])

    def test_complete_programme_is_left_untouched(self):
        extra = ("<sub-title>S</sub-title><desc>D</desc><category>C</category>"
                 "<episode-num system=\"onscreen\">S1 E1</episode-num><date>2020</date>"
                 "<icon src=\"https://art.example/a.jpg\"/>")
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives", extra)))
        before = self.programme(connection, NOW)
        result = tvmaze.fill_programmes(connection, rows, episodes(api_item()))
        self.assertEqual(result["alreadyCompleteProgrammes"], 1)
        self.assertEqual(result["filledProgrammes"], 0)
        self.assertEqual(self.programme(connection, NOW), before)

    def test_start_must_be_within_five_minutes(self):
        xml = source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives"),
                         programme_xml("BBC.One.HD.uk", NOW + 7200, "Night Detectives"))
        connection, rows = self.build_db(xml)
        result = tvmaze.fill_programmes(connection, rows, episodes(
            api_item(episode_id=1, airstamp=NOW - 300),         # exactly 5 minutes: allowed
            api_item(episode_id=2, airstamp=NOW + 7200 + 301),  # 5 min 1 s: rejected
        ))
        self.assertEqual(result["filledProgrammes"], 1)
        self.assertIn("metadataAttribution", self.programme(connection, NOW)["details"])
        self.assertEqual(self.programme(connection, NOW + 7200)["subtitle"], "")

    def test_title_must_match_the_show_name(self):
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives Special")))
        result = tvmaze.fill_programmes(connection, rows, episodes(api_item()))
        self.assertEqual(result["filledProgrammes"], 0)
        self.assertEqual(self.programme(connection, NOW)["details"], {})

    def test_channel_must_match_network_and_country(self):
        xml = source_xml(programme_xml("BBC.Two.uk", NOW, "Night Detectives"),
                         programme_xml("BBC.One.us", NOW, "Night Detectives"),
                         channels={"BBC.Two.uk": "BBC Two", "BBC.One.us": "BBC One"})
        mapping = [
            _mapping_row(server_id="server_1", stream_id="1", channel_name="BBC Two",
                         category_name="UK", epg_id="BBC.Two.uk"),
            _mapping_row(server_id="server_1", stream_id="2", channel_name="BBC One",
                         category_name="US", epg_id="BBC.One.us"),
        ]
        connection, rows = self.build_db(xml, mapping)
        result = tvmaze.fill_programmes(connection, rows, episodes(api_item()))
        self.assertEqual(result["matchedChannels"], 0)
        self.assertEqual(result["unmatchedChannels"], 2)
        self.assertEqual(result["filledProgrammes"], 0)

    def test_supported_markets_include_us_canada_and_india(self):
        xml = source_xml(programme_xml("CBS.us", NOW, "Evening Show"),
                         programme_xml("CTV.ca", NOW, "Evening Show"),
                         programme_xml("StarPlus.in", NOW, "Anupamaa"),
                         channels={"CBS.us": "CBS", "CTV.ca": "CTV", "StarPlus.in": "Star Plus"})
        mapping = [
            _mapping_row(server_id="server_1", stream_id=str(index), channel_name=epg_id,
                         category_name="General", epg_id=epg_id)
            for index, epg_id in enumerate(("CBS.us", "CTV.ca", "StarPlus.in"), 1)
        ]
        connection, rows = self.build_db(xml, mapping)
        result = tvmaze.fill_programmes(connection, rows, episodes(
            api_item(episode_id=11, show_name="Evening Show", network="CBS", network_id=2, country="US"),
            api_item(episode_id=12, show_name="Evening Show", network="CTV", network_id=3, country="CA"),
            api_item(episode_id=13, show_name="Anupamaa", network="Star Plus", network_id=4, country="IN"),
        ))
        self.assertEqual(result["filledProgrammes"], 3)
        self.assertTrue(self.programme(connection, NOW, "CBS.us")["details"]["metadataAttribution"]["sourceUrl"]
                        .startswith("https://www.tvmaze.com/episodes/11/"))
        self.assertTrue(self.programme(connection, NOW, "CTV.ca")["details"]["metadataAttribution"]["sourceUrl"]
                        .startswith("https://www.tvmaze.com/episodes/12/"))
        self.assertTrue(self.programme(connection, NOW, "StarPlus.in")["details"]["metadataAttribution"]["sourceUrl"]
                        .startswith("https://www.tvmaze.com/episodes/13/"))

    def test_more_than_one_candidate_episode_skips_the_programme(self):
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives")))
        result = tvmaze.fill_programmes(connection, rows, episodes(
            api_item(episode_id=1, airstamp=NOW), api_item(episode_id=2, airstamp=NOW + 120),
        ))
        self.assertEqual(result["ambiguousProgrammes"], 1)
        self.assertEqual(result["filledProgrammes"], 0)

    def test_one_episode_matching_two_programme_starts_fills_neither(self):
        xml = source_xml(programme_xml("BBC.One.HD.uk", NOW - 120, "Night Detectives", stop=NOW + 60),
                         programme_xml("BBC.One.HD.uk", NOW + 60, "Night Detectives"))
        connection, rows = self.build_db(xml)
        result = tvmaze.fill_programmes(connection, rows, episodes(api_item()))
        self.assertEqual(result["filledProgrammes"], 0)
        self.assertEqual(result["ambiguousProgrammes"], 2)

    def test_ambiguous_network_names_are_not_used(self):
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives")))
        result = tvmaze.fill_programmes(connection, rows, episodes(
            api_item(episode_id=1, network="BBC One", network_id=1),
            api_item(episode_id=2, show_name="Other", network="BBC ONE HD", network_id=99),
        ))
        self.assertEqual(result["unmatchedChannels"], 1)
        self.assertEqual(result["filledProgrammes"], 0)

    def test_generic_episode_names_are_not_used_as_titles(self):
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives")))
        tvmaze.fill_programmes(connection, rows, episodes(api_item(name="Episode 12", season=None, number=None)))
        filled = self.programme(connection, NOW)
        self.assertEqual(filled["subtitle"], "")
        self.assertNotIn("episode", filled["details"])
        self.assertNotIn("subtitle", filled["details"]["metadataAttribution"]["fields"])

    def test_show_summary_is_used_only_when_episode_summary_is_missing(self):
        connection, rows = self.build_db(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives")))
        tvmaze.fill_programmes(connection, rows, episodes(api_item(summary="")))
        self.assertEqual(self.programme(connection, NOW)["description"], "Crime drama series.")

    def test_placeholder_rows_are_skipped(self):
        xml = source_xml(programme_xml("BBC.One.HD.uk", NOW, "Schedule unavailable"))
        mapping = [
            _mapping_row(server_id="server_1", stream_id="101", channel_name="BBC One",
                         category_name="UK", epg_id="BBC.One.HD.uk"),
            _mapping_row(server_id="server_1", stream_id="102", channel_name="BBC One",
                         category_name="UK", epg_id="BBC.One.uk", source="dummy", epg_feed="DUMMY_CHANNELS"),
        ]
        connection, rows = self.build_db(xml, mapping)
        builder.insert_synthetic_guides(
            connection=connection, rows=rows, window_start=NOW - 3600, window_end=NOW + 86400,
            block_hours=24, event_window_hours=6, reference_epoch=NOW,
        )
        synthetic_before = connection.execute(
            "SELECT * FROM programmes WHERE source_key LIKE 'synthetic:%' ORDER BY start_epoch").fetchall()
        self.assertTrue(synthetic_before)
        result = tvmaze.fill_programmes(connection, rows, episodes(
            api_item(show_name="Schedule unavailable"),
            api_item(episode_id=2, show_name="BBC One", airstamp=synthetic_before[0][2]),
        ))
        self.assertEqual(result["filledProgrammes"], 0)
        self.assertEqual(result["placeholderProgrammesSkipped"], 1)
        self.assertEqual(connection.execute(
            "SELECT * FROM programmes WHERE source_key LIKE 'synthetic:%' ORDER BY start_epoch").fetchall(),
            synthetic_before)


class DetailSchemaTests(unittest.TestCase):
    def valid(self):
        return {"source": "TVmaze", "sourceUrl": "https://www.tvmaze.com/episodes/1",
                "license": "CC BY-SA 4.0", "licenseUrl": "https://creativecommons.org/licenses/by-sa/4.0/",
                "fields": ["subtitle"]}

    def test_attribution_is_validated(self):
        details_json({"metadataAttribution": self.valid()})
        for change in ({"fields": []}, {"fields": ["title"]}, {"fields": ["icon", "icon"]},
                       {"sourceUrl": "javascript:alert(1)"}, {"license": ""}, {"extra": "x"}):
            with self.subTest(change=change):
                with self.assertRaises(ValueError):
                    details_json({"metadataAttribution": {**self.valid(), **change}})
        incomplete = self.valid()
        del incomplete["licenseUrl"]
        with self.assertRaises(ValueError):
            details_json({"metadataAttribution": incomplete})

    def test_xmltv_credit_is_added_only_for_visible_tvmaze_text(self):
        attribution = {"metadataAttribution": {**self.valid(), "fields": ["description"]}}
        self.assertEqual(tvmaze.xmltv_description("Text.", attribution), f"Text. {tvmaze.XMLTV_ATTRIBUTION_TEXT}")
        self.assertEqual(tvmaze.xmltv_description("", attribution), tvmaze.XMLTV_ATTRIBUTION_TEXT)
        icon_only = {"metadataAttribution": {**self.valid(), "fields": ["icon"]}}
        self.assertEqual(tvmaze.xmltv_description("Source.", icon_only), "Source.")
        self.assertEqual(tvmaze.xmltv_description("Source.", {}), "Source.")


class EndToEndBuildTests(unittest.TestCase):
    def test_build_publishes_filled_details_with_attribution_and_passes_audit(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mapping = root / "mapping.csv"
            mapping.write_bytes(_mapping_bytes([
                _mapping_row(server_id="server_1", stream_id="101", channel_name="UK: BBC ONE",
                             category_name="UK", epg_id="BBC.One.HD.uk"),
                _mapping_row(server_id="server_1", stream_id="102", channel_name="Dummy",
                             category_name="UK", epg_id="Movie.Dummy.us", source="dummy", epg_feed="DUMMY_CHANNELS"),
            ]))
            source = root / "source.xml.gz"
            with gzip.open(source, "wt", encoding="utf-8") as handle:
                handle.write(source_xml(
                    programme_xml("BBC.One.HD.uk", NOW, "Night Detectives"),
                    programme_xml("BBC.One.HD.uk", NOW + 3600, "Late News",
                                  "<desc>Source news description.</desc>"),
                ))

            class Session:
                def get(self, url, *, params, **_kwargs):
                    payload = [api_item()] if params["country"] == "GB" else []
                    return FetchAndCacheTests.Response(200, payload)

            cache = root / "tvmaze"
            tvmaze.fetch_schedules(cache, start_epoch=NOW - 3600, end_epoch=NOW + 3600,
                                   session=Session(), sleep=lambda _seconds: None, now=lambda: NOW)
            public = root / "public"
            with mock.patch.object(builder, "download_panel_xmltv",
                                   side_effect=AssertionError("unexpected download")):
                self.assertEqual(builder.main([
                    "--mapping-file", str(mapping), "--all-source-file", str(source),
                    "--public-dir", str(public), "--work-dir", str(root / "work"),
                    "--icon-config", str(root / "no-icons.csv"), "--servers", "server_1",
                    "--tvmaze-schedule-dir", str(cache), "--now-epoch", str(NOW),
                ]), 0)

            with gzip.open(public / "EPG" / "server_1_epg_v2.json.gz", "rt", encoding="utf-8") as handle:
                rich = json.load(handle)
            self.assertEqual(rich["programmeAttribution"], [tvmaze.attribution_summary()])
            schedule = rich["programmes"]["ALL_SOURCES1::BBC.One.HD.uk"]
            filled, untouched = schedule
            self.assertEqual(filled["subtitle"], "The Locked Room")
            self.assertEqual(filled["description"], "A detective & her partner investigate.")
            self.assertEqual(filled["episode"][1], {"system": "onscreen", "value": "S02E05"})
            self.assertEqual(filled["metadataAttribution"]["license"], "CC BY-SA 4.0")
            self.assertEqual(untouched["description"], "Source news description.")
            self.assertNotIn("metadataAttribution", untouched)
            self.assertTrue(all("metadataAttribution" not in row for key, rows in rich["programmes"].items()
                                if key.startswith("DUMMY_CHANNELS::") for row in rows))

            # The v1 tuple feed keeps its exact shape and titles.
            with gzip.open(public / "EPG" / "server_1_epg.json.gz", "rt", encoding="utf-8") as handle:
                legacy = json.load(handle)
            self.assertEqual(legacy["programmes"]["ALL_SOURCES1::BBC.One.HD.uk"][0],
                             [NOW, NOW + 3600, "Night Detectives"])

            with gzip.open(public / "epg" / "server_1_tivimate.xml.gz", "rt", encoding="utf-8") as handle:
                xmltv = handle.read()
            self.assertIn("<sub-title>The Locked Room</sub-title>", xmltv)
            self.assertIn(f"A detective &amp; her partner investigate. {tvmaze.XMLTV_ATTRIBUTION_TEXT}", xmltv)
            self.assertIn("<desc>Source news description.</desc>", xmltv)

            manifest = json.loads((public / "reports" / "server_1" / "server_1_tivimate_manifest.json")
                                  .read_text(encoding="utf-8"))
            disclosure = manifest["sourceProvenance"]["tvmazeProgrammeDetails"]
            self.assertEqual(disclosure["filledProgrammes"], 1)
            self.assertEqual(disclosure["attribution"]["license"], "CC BY-SA 4.0")

            report = audit_live_enrichment.audit_public(public)
            self.assertEqual(report["totals"]["allProgrammeFieldCounts"]["metadataAttribution"], 1)

    def test_build_without_cache_is_unchanged_and_disclosed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            mapping = root / "mapping.csv"
            mapping.write_bytes(_mapping_bytes([_mapping_row(
                server_id="server_1", stream_id="101", channel_name="BBC One",
                category_name="UK", epg_id="BBC.One.HD.uk")]))
            source = root / "source.xml"
            source.write_text(source_xml(programme_xml("BBC.One.HD.uk", NOW, "Night Detectives")),
                              encoding="utf-8")
            public = root / "public"
            self.assertEqual(builder.main([
                "--mapping-file", str(mapping), "--all-source-file", str(source),
                "--public-dir", str(public), "--work-dir", str(root / "work"),
                "--icon-config", str(root / "no-icons.csv"), "--servers", "server_1",
                "--tvmaze-schedule-dir", str(root / "missing"), "--now-epoch", str(NOW),
            ]), 0)
            with gzip.open(public / "EPG" / "server_1_epg_v2.json.gz", "rt", encoding="utf-8") as handle:
                rich = json.load(handle)
            self.assertNotIn("programmeAttribution", rich)
            self.assertNotIn("subtitle", rich["programmes"]["ALL_SOURCES1::BBC.One.HD.uk"][0])
            manifest = json.loads((public / "reports" / "server_1" / "server_1_tivimate_manifest.json")
                                  .read_text(encoding="utf-8"))
            self.assertEqual(manifest["sourceProvenance"]["tvmazeProgrammeDetails"]["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
