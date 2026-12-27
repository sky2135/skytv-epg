from __future__ import annotations

import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import build_vod_catalogs as vod
import vod_series as series


NOW = "2026-10-16T12:00:00Z"
CONFIG = vod.ServerConfig("server_1", "https://provider.invalid", "exampleuser", "private-password-427")


def detail(episode_id: str = "900", *, added: str = "1760000000") -> dict:
    return {
        "episodes": {"0": [{
            "id": episode_id, "episode_num": 0, "title": "Special episode",
            "container_extension": "MKV", "added": added,
            "direct_source": "https://provider.invalid/series/exampleuser/private-password-427/900.mkv",
            "info": {"plot": "An episode overview.", "air_date": "2025-01-02", "duration": "01:02:03", "movie_image": "/still.jpg"},
        }]},
    }


def source(*ids: str, modified: str = "100") -> dict:
    return {"get_series": [{"series_id": item_id, "last_modified": modified} for item_id in ids], "series_details": {}}


def numbered_detail(*episodes: tuple[str, int, int]) -> dict:
    return {"episodes": [{"id": identifier, "season": season_number, "episode_num": episode_number}
                         for identifier, season_number, episode_number in episodes]}


class EpisodeNormalizationTests(unittest.TestCase):
    def test_specials_metadata_and_no_playback_fields(self) -> None:
        rows = series.normalize_episodes(detail(), CONFIG)
        self.assertEqual(len(rows), 1)
        item = rows[0]
        self.assertEqual(set(item), series.EPISODE_KEYS)
        self.assertEqual((item["seasonNumber"], item["episodeNumber"]), (0, 0))
        self.assertEqual(item["containerExtension"], "mkv")
        self.assertEqual(item["durationSeconds"], 3723)
        self.assertEqual(item["airDate"], "2025-01-02")
        self.assertEqual(item["stillUrl"], "https://image.tmdb.org/t/p/w500/still.jpg")
        self.assertEqual(item["addedAt"], "2025-10-09T08:53:20Z")
        encoded = json.dumps(rows)
        self.assertNotIn("provider.invalid", encoded)
        self.assertNotIn("private-password", encoded)
        self.assertNotIn("direct_source", encoded)

    def test_bad_identity_and_missing_numbers_are_skipped(self) -> None:
        value = {"episodes": [{"id": "../bad", "season": 1, "episode_num": 1}, {"id": "1", "season": True, "episode_num": 1}, {"id": "2", "season": 1}]}
        self.assertEqual(series.normalize_episodes(value), [])

    def test_private_artwork_and_unsafe_extension_are_removed(self) -> None:
        value = detail()
        row = value["episodes"]["0"][0]
        row["container_extension"] = "../mp4"
        row["info"]["movie_image"] = "https://provider.invalid/img.jpg?token=private"
        item = series.normalize_episodes(value, CONFIG)[0]
        self.assertIsNone(item["containerExtension"])
        self.assertIsNone(item["stillUrl"])

    def test_reflected_secret_is_rejected(self) -> None:
        value = detail()
        value["episodes"]["0"][0]["title"] = CONFIG.password
        with self.assertRaises(vod.CatalogBuildError):
            series.normalize_episodes(value, CONFIG)

    def test_conflicting_provider_ids_are_rejected(self) -> None:
        value = detail()
        duplicate = dict(value["episodes"]["0"][0], title="A different title")
        value["episodes"]["0"].append(duplicate)
        with self.assertRaises(vod.CatalogBuildError):
            series.normalize_episodes(value)

    def test_naive_added_time_stays_unknown_and_iso_offset_is_utc(self) -> None:
        self.assertIsNone(series._timestamp("2026-10-16T12:00:00"))
        self.assertEqual(series._timestamp("2026-10-16T08:00:00-04:00"), NOW)


    def test_every_kept_episode_reads_the_same_a_second_time(self):
        """One episode that changed on a second reading stopped two daily releases."""
        texts = ("A guest http://x.example/a sings", "a hthttp://q w", "x" * 1999 + " yz",
                 "x" * 295 + " http://aaaaaaaa b", "e\u0301" * 1500, "http://x.example")
        for image in ("http://images.example/a b ?size=1", "/still.jpg", None):
            for text in texts:
                with self.subTest(text=text[:30], image=image):
                    value = {"episodes": [{"id": "1", "season": 1, "episode_num": 2, "title": text,
                                           "info": {"plot": text, "movie_image": image}}]}
                    rows = series.normalize_episodes(value, CONFIG)
                    self.assertEqual(len(rows), 1)
                    self.assertNotIn("://", rows[0]["title"] + (rows[0]["overview"] or ""))
                    self.assertEqual(series.normalize_episodes({"episodes": rows}), rows)


class EpisodeEnrichmentTests(unittest.TestCase):
    def test_offline_details_are_normalized_without_any_request(self) -> None:
        value = source("1", "2")
        value["series_details"]["1"] = detail()
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json") as request:
            episodes, stats = series.enrich_series(value, "server_1", Path(folder), config=CONFIG, now=NOW)
        request.assert_not_called()
        self.assertEqual(stats["requests"], 0)
        self.assertEqual(stats["statusBySeries"], {"1": "available", "2": "pending"})
        self.assertEqual(episodes["1"][0]["id"], "900")

    def test_fresh_cache_reused_and_modified_fingerprint_invalidates(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()) as request:
            cache = Path(folder)
            episodes, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            self.assertEqual(stats["requests"], 1)
            cached, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now="2026-10-16T13:00:00Z")
            self.assertEqual(cached, episodes)
            self.assertEqual(stats["requests"], 0)
            self.assertEqual(stats["cacheHits"], 1)
            _, stats = series.enrich_series(source("1", modified="101"), "server_1", cache, CONFIG, object(), now="2026-10-16T13:00:00Z")
            self.assertEqual(stats["requests"], 1)
            self.assertEqual(request.call_count, 2)

    def test_failure_keeps_stale_episodes_and_does_not_reset_added_at(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()) as request:
            cache = Path(folder)
            first, _ = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            request.side_effect = vod.CatalogBuildError("provider request failed")
            stale, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now="2026-10-18T12:00:00Z")
            self.assertEqual(stats["statusBySeries"]["1"], "stale")
            self.assertEqual(first, stale)
            contents = next(cache.rglob("*.json")).read_text(encoding="utf-8")
            self.assertNotIn(CONFIG.password, contents)
            self.assertNotIn(CONFIG.base_url, contents)

    def test_a_bare_answer_takes_nothing_away_that_is_known(self) -> None:
        def answer(*_args, **_kwargs):
            return told

        def read(day):
            with mock.patch.object(vod, "request_panel_json", side_effect=answer):
                return series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=day)[0]["1"]

        told = detail()
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            first = read(NOW)
            row = told["episodes"]["0"][0]
            row["info"] = []  # as a server sends it when it says nothing
            told["episodes"]["0"].append(dict(row, id="901", episode_num=1))
            known, new = read("2026-10-18T12:00:00Z")
            self.assertEqual([known], first)
            self.assertEqual({new[fact] for fact in series.EPISODE_FACTS}, {None})
            self.assertEqual(read("2026-10-20T12:00:00Z"), [known, new])  # and once more, from what was kept
            row["info"] = {"plot": "Another story."}
            changed = read("2026-10-22T12:00:00Z")[0]
            self.assertEqual((changed["overview"], changed["airDate"], changed["durationSeconds"]), ("Another story.", None, None))
            row.update(title="Another episode", info=[])
            self.assertIsNone(read("2026-10-24T12:00:00Z")[0]["overview"])

    def test_budget_is_bounded_and_next_run_prioritizes_missing(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()) as request:
            cache = Path(folder)
            _, stats = series.enrich_series(source("1", "2", "3"), "server_1", cache, CONFIG, object(), max_requests=1, now=NOW)
            self.assertEqual(stats["statusBySeries"], {"1": "available", "2": "pending", "3": "pending"})
            self.assertEqual(stats["requests"], 1)
            series.enrich_series(source("1", "2", "3"), "server_1", cache, CONFIG, object(), max_requests=1, now="2026-10-18T12:00:00Z")
            self.assertEqual(request.call_args.kwargs["item_id"], "2")

    def test_negative_attempt_does_not_starve_other_missing_titles(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value={}) as request:
            cache = Path(folder)
            episodes, stats = series.enrich_series(source("1", "2"), "server_1", cache, CONFIG, object(), max_requests=1, now=NOW)
            self.assertEqual(episodes["1"], [])
            self.assertEqual(stats["statusBySeries"]["1"], "unavailable")
            _, stats = series.enrich_series(source("1", "2"), "server_1", cache, CONFIG, object(), max_requests=1, now="2026-10-16T13:00:00Z")
            self.assertEqual(request.call_args.kwargs["item_id"], "2")
            self.assertEqual(stats["requests"], 1)

    def test_expired_cache_is_marked_stale_without_network_session(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()) as request:
            cache = Path(folder)
            series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            _, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, now="2026-10-18T12:00:00Z")
            self.assertEqual(stats["statusBySeries"]["1"], "stale")
            self.assertEqual(stats["requests"], 0)
            self.assertEqual(request.call_count, 1)

    def test_elapsed_budget_stops_new_requests_and_keeps_all_series_statuses(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()) as request, mock.patch.object(series.time, "monotonic", side_effect=[0, 0, 91]):
            episodes, stats = series.enrich_series(source("1", "2"), "server_1", Path(folder), CONFIG, object(), now=NOW)
            self.assertEqual(request.call_count, 1)
            self.assertEqual(stats["requests"], 1)
            self.assertEqual(stats["budgetDeferred"], 1)
            self.assertTrue(stats["deadlineReached"])
            self.assertEqual(stats["statusBySeries"], {"1": "available", "2": "pending"})
            self.assertEqual(set(episodes), {"1", "2"})

    def test_parallel_workers_fetch_concurrently_and_respect_the_request_budget(self) -> None:
        import threading
        active, peak, lock = [0], [0], threading.Lock()
        gate = threading.Barrier(3, timeout=5)

        def fetch(*_args, **kwargs):
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            if kwargs["item_id"] in {"1", "2", "3"}:
                gate.wait()
            with lock:
                active[0] -= 1
            return detail(f"9{kwargs['item_id']}")

        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", side_effect=fetch) as request:
            episodes, stats = series.enrich_series(source("1", "2", "3", "4", "5", "6"), "server_1", Path(folder), CONFIG,
                                                   object(), max_requests=5, now=NOW, workers=3)
        self.assertEqual(peak[0], 3)
        self.assertEqual(request.call_count, 5)
        self.assertEqual(stats["requests"], 5)
        self.assertEqual(stats["budgetDeferred"], 1)
        self.assertEqual(stats["statusBySeries"]["6"], "pending")
        self.assertEqual(sum(status == "available" for status in stats["statusBySeries"].values()), 5)
        self.assertEqual(episodes["4"][0]["id"], "94")

    def test_worker_count_is_bounded(self) -> None:
        with tempfile.TemporaryDirectory() as folder, self.assertRaises(vod.CatalogBuildError):
            series.enrich_series(source("1"), "server_1", Path(folder), CONFIG, object(), now=NOW, workers=0)

    def test_oversized_optional_cache_does_not_discard_fetched_episodes(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()), mock.patch.object(series, "MAX_CACHE_BYTES", 32):
            cache = Path(folder)
            episodes, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            self.assertEqual(episodes["1"][0]["id"], "900")
            self.assertEqual(stats["statusBySeries"]["1"], "available")
            self.assertEqual(list(cache.rglob("*.json")), [])

    def test_supplement_preserves_oversized_success_and_processes_untouched_ids(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(series, "MAX_CACHE_BYTES", 32):
            cache = Path(folder)
            value = source("1", "2", "3")
            with mock.patch.object(vod, "request_panel_json", return_value=detail("900")) as request:
                first = series.enrich_series(value, "server_1", cache, CONFIG, object(), max_requests=1, now=NOW)
            self.assertEqual(first[1]["attemptedSeriesIds"], ["1"])
            self.assertEqual(list(cache.rglob("*.json")), [])

            def supplement(_session, _config, _action, *, item_id, **_kwargs):
                if item_id == "1":
                    raise AssertionError("A successful first-pass series must not be fetched again")
                if item_id == "2":
                    raise vod.CatalogBuildError("safe supplemental provider failure")
                return detail("902")

            with mock.patch.object(vod, "request_panel_json", side_effect=supplement) as request:
                episodes, stats = series.enrich_series(value, "server_1", cache, CONFIG, object(),
                    max_requests=2, now=NOW, previous=first)
            self.assertEqual([call.kwargs["item_id"] for call in request.call_args_list], ["2", "3"])
            self.assertEqual(episodes["1"], first[0]["1"])
            self.assertEqual(episodes["3"][0]["id"], "902")
            self.assertEqual(stats["statusBySeries"], {"1": "available", "2": "unavailable", "3": "available"})
            self.assertEqual(stats["attemptedSeriesIds"], ["2", "3"])
            self.assertEqual(stats["requests"], 2)
            self.assertEqual(stats["budgetDeferred"], 0)

    def test_supplement_does_not_retry_an_uncached_first_pass_failure(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(series, "MAX_CACHE_BYTES", 32):
            cache = Path(folder)
            value = source("1", "2")
            with mock.patch.object(vod, "request_panel_json", side_effect=vod.CatalogBuildError("safe failure")):
                first = series.enrich_series(value, "server_1", cache, CONFIG, object(), max_requests=1, now=NOW)
            with mock.patch.object(vod, "request_panel_json", return_value=detail("901")) as request:
                episodes, stats = series.enrich_series(value, "server_1", cache, CONFIG, object(),
                    max_requests=1, now=NOW, previous=first)
            self.assertEqual(request.call_args.kwargs["item_id"], "2")
            self.assertEqual(stats["attemptedSeriesIds"], ["2"])
            self.assertEqual(stats["statusBySeries"], {"1": "unavailable", "2": "available"})
            self.assertEqual(episodes["1"], [])

    def test_supplement_keeps_unattempted_stale_and_pending_series_eligible(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            normalized = series.normalize_episodes(detail("900"), CONFIG)
            previous = ({"1": normalized, "2": normalized, "3": []},
                        {"statusBySeries": {"1": "stale", "2": "available", "3": "pending"},
                         "attemptedSeriesIds": []})
            with mock.patch.object(vod, "request_panel_json", return_value=detail("901")) as request:
                episodes, stats = series.enrich_series(source("1", "2", "3"), "server_1", cache, CONFIG,
                    object(), max_requests=2, now=NOW, previous=previous)
            self.assertEqual([call.kwargs["item_id"] for call in request.call_args_list], ["1", "3"])
            self.assertEqual(episodes["2"], normalized)
            self.assertEqual(stats["attemptedSeriesIds"], ["1", "3"])
            self.assertEqual(stats["statusBySeries"], {"1": "available", "2": "available", "3": "available"})

    def test_previous_inventories_are_revalidated_and_foreign_ids_cannot_enter_output(self) -> None:
        bad = series.normalize_episodes(detail("900"), CONFIG)
        bad[0]["title"] = CONFIG.password
        foreign = series.normalize_episodes(detail("999"), CONFIG)
        previous = ({"1": bad, "999": foreign},
                    {"statusBySeries": {"1": "available", "999": "available"},
                     "attemptedSeriesIds": ["999", "1", "2"]})
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json") as request:
            episodes, stats = series.enrich_series(source("1"), "server_1", Path(folder), CONFIG,
                now=NOW, previous=previous)
        request.assert_not_called()
        self.assertEqual(episodes, {"1": []})
        self.assertEqual(stats["statusBySeries"], {"1": "pending"})
        self.assertEqual(stats["attemptedSeriesIds"], [])
        self.assertNotIn(CONFIG.password, json.dumps((episodes, stats)))


class SilentProviderTests(unittest.TestCase):
    """A provider that turns the build machine away says nothing about its shows."""

    DAY = "2026-10-18T12:00:00Z"
    LATER = "2026-10-18T13:00:00Z"

    def run_with(self, cache, value, answer, now, **options):
        with mock.patch.object(vod, "request_panel_json", side_effect=answer) as request:
            _, stats = series.enrich_series(value, "server_1", cache, CONFIG, object(), now=now, **options)
        return stats, [call.kwargs["item_id"] for call in request.call_args_list]

    @staticmethod
    def refuse(*_args, **_kwargs):
        raise vod.CatalogBuildError("server_1: provider credentials were rejected.")

    @staticmethod
    def answer(*_args, item_id, **_kwargs):
        return detail(f"9{item_id}")

    def test_shows_keep_waiting_and_are_asked_again_in_the_next_run(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1", "2"), self.answer, NOW)
            value = source("1", "2", *(str(number) for number in range(100, 200)))
            stats, asked = self.run_with(cache, value, self.refuse, self.DAY, workers=3)
            self.assertTrue(stats["providerRefused"])
            self.assertLess(len(asked), series.UNANSWERED_LIMIT + 3 + series.KNOWN_SHOWS_ASKED)
            self.assertEqual(set(asked[-2:]), {"1", "2"})  # Shows that were read before.
            self.assertEqual({stats["statusBySeries"][identifier] for identifier in asked[:-2]}, {"pending"})
            self.assertEqual(stats["statusBySeries"]["1"], "stale")
            # The same day, on a machine the provider answers.
            stats, again = self.run_with(cache, value, self.answer, self.LATER)
            self.assertFalse(stats["providerRefused"])
            self.assertEqual(set(stats["statusBySeries"].values()), {"available"})
            self.assertLessEqual(set(asked[:-2]), set(again))

    def test_a_run_without_a_single_answer_records_nothing_however_short(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1"), self.answer, NOW)
            stats, asked = self.run_with(cache, source("1", "2"), self.refuse, self.DAY)
            self.assertEqual((asked, stats["providerRefused"]), (["2", "1", "1"], True))
            self.assertEqual(stats["statusBySeries"], {"1": "stale", "2": "pending"})

    def test_broken_shows_are_recorded_while_the_provider_answers_others(self) -> None:
        broken = {str(number) for number in range(100, 130)}

        def answer(*_args, item_id, **_kwargs):
            return {} if item_id in broken else self.answer(item_id=item_id)

        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1"), self.answer, NOW)
            value = source("1", *sorted(broken), "500")
            stats, asked = self.run_with(cache, value, answer, self.DAY)
            self.assertFalse(stats["providerRefused"])
            self.assertEqual({stats["statusBySeries"][identifier] for identifier in broken}, {"unavailable"})
            self.assertEqual(stats["statusBySeries"]["500"], "available")
            self.assertEqual(stats["budgetDeferred"], 0)
            # A day later some are tried again at once. The others wait behind
            # shows nobody asked for, and before the known ones.
            value["get_series"].append({"series_id": "600", "last_modified": "1"})
            known = ["500", "1"]  # Asked once, after twelve failures in a row.
            stats, asked = self.run_with(cache, value, answer, "2026-10-19T14:00:00Z",
                                         max_requests=series.RETRIED_SHOWS + len(known) + 1)
            self.assertEqual(asked[series.UNANSWERED_LIMIT:series.UNANSWERED_LIMIT + len(known)], known)
            self.assertEqual(len(set(asked) & broken), series.RETRIED_SHOWS)
            self.assertEqual(asked[-1], "600")
            self.assertEqual({stats["statusBySeries"][identifier] for identifier in broken}, {"unavailable"})

    def test_a_new_server_that_refuses_is_not_asked_for_every_show(self) -> None:
        value = source(*(str(number) for number in range(100, 200)))
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            stats, first = self.run_with(cache, value, self.refuse, NOW)
            self.assertEqual((len(first), stats["providerRefused"]), (series.UNANSWERED_LIMIT, True))
            _, second = self.run_with(cache, value, self.refuse, "2026-10-16T13:00:00Z")
            self.assertFalse(set(first) & set(second))

    def test_the_run_says_why_shows_gave_nothing(self) -> None:
        def answer(*_args, item_id, **_kwargs):
            if item_id == "1":
                raise vod.CatalogBuildError("server_1: provider response is too large.")
            if item_id == "2":
                raise vod.TransientPanelRequestError("server_1: get_series_info provider returned HTTP 503.", http_status=503)
            repeated = detail("94")
            repeated["episodes"]["0"].append(dict(repeated["episodes"]["0"][0], title="Another title"))
            return {"3": {"episodes": []}, "4": repeated, "5": {}, "6": detail("96")}[item_id]

        with tempfile.TemporaryDirectory() as folder:
            stats, _ = self.run_with(Path(folder), source("1", "2", "3", "4", "5", "6"), answer, NOW)
        self.assertEqual(stats["withoutEpisodes"], {"conflictingIds": 1, "empty": 1, "httpError": 1, "tooLarge": 1, "unclear": 1})

    def test_the_size_limit_of_a_run_ends_it_and_blames_nobody(self) -> None:
        # The answers of well-known shows are long, so a run can reach its limit.
        budget = vod.DownloadBudget(limit=2)

        def answer(*_args, item_id, **_kwargs):
            if item_id == "2":
                raise vod.CatalogBuildError("server_1: provider response is too large.")
            budget.consume(1, "server_1")
            return detail(f"9{item_id}")

        with tempfile.TemporaryDirectory() as folder:
            stats, asked = self.run_with(Path(folder), source("1", "2", "3", "4", "5", "6"), answer, NOW)
        self.assertEqual(asked, ["1", "2", "3", "4"])
        self.assertEqual((stats["providerRefused"], stats["waiting"]), (False, 3))
        self.assertEqual(stats["attemptedSeriesIds"], ["1", "2", "3"])
        self.assertEqual(stats["withoutEpisodes"], {"sizeLimit": 1, "tooLarge": 1})

    def test_an_older_mark_without_proof_is_no_reading(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1", "2", "3"), lambda *_a, item_id, **_k: (
                {"episodes": []} if item_id == "1" else self.answer(item_id=item_id) if item_id == "3" else {}), NOW)
            for path in cache.rglob("*.json"):
                value = dict(json.loads(path.read_bytes()), schemaVersion=2)
                del value["sound"], value["bareLists"]
                path.write_text(json.dumps(value), encoding="utf-8")
            stats, asked = self.run_with(cache, source("1", "2", "3"), self.answer, "2026-10-16T13:00:00Z")
            self.assertEqual(asked, ["2"])
            self.assertEqual(stats["statusBySeries"], {"1": "unavailable", "2": "available", "3": "available"})

    def test_a_bare_list_is_asked_for_again_but_not_for_ever(self) -> None:
        def answer(*_args, item_id, **_kwargs):
            return told.get(item_id, detail(f"9{item_id}"))

        def asked_at(hour, *shows):
            return self.run_with(cache, source(*shows), answer, f"2026-10-16T{hour}:00:00Z")[1]

        bare = numbered_detail(("91", 1, 1))
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            told = {"1": bare}
            self.assertEqual(asked_at("12", "1", "2"), ["1", "2"])
            # Though it was read an hour ago, it comes before a show that nobody asked for yet.
            self.assertEqual(asked_at("13", "1", "2", "3"), ["1", "3"])
            told = {"1": {}}
            self.assertEqual(asked_at("14", "1", "2", "3")[0], "1")  # A failure is no bare list.
            told = {"1": bare}
            self.assertEqual(asked_at("15", "1", "2", "3"), ["1"])
            self.assertEqual(asked_at("16", "1", "2", "3"), [])  # It gave three.
            # From now on its turn comes with all others.
            self.assertEqual(self.run_with(cache, source("1"), answer, self.DAY)[1], ["1"])

    def test_lists_of_older_builds_are_asked_for_again_when_they_are_bare(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1", "2"), lambda *_a, item_id, **_k: (
                numbered_detail(("91", 1, 1)) if item_id == "1" else detail("92")), NOW)
            for path in cache.rglob("*.json"):
                value = dict(json.loads(path.read_bytes()), schemaVersion=series.SOUND_SCHEMA)
                del value["bareLists"]
                path.write_text(json.dumps(value), encoding="utf-8")
            _, asked = self.run_with(cache, source("1", "2"), self.answer, "2026-10-16T13:00:00Z")
            self.assertEqual(asked, ["1"])

    def test_what_older_builds_could_not_read_gets_its_turn_like_a_new_show(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1", "2"), lambda *_a, **_k: {"info": {}}, NOW)
            famous = {"2": 50.0, "3": 5.0, "1": 1.0}
            _, asked = self.run_with(cache, source("1", "2", "3"), lambda *_a, **_k: {"info": {}}, "2026-10-16T13:00:00Z",
                                     popularity=famous)
            self.assertEqual(asked, ["3"])
            for path in cache.rglob("*.json"):
                path.write_text(json.dumps(dict(json.loads(path.read_bytes()), schemaVersion=5)), encoding="utf-8")
            stats, asked = self.run_with(cache, source("1", "2", "3"), self.answer, "2026-10-16T14:00:00Z", popularity=famous)
            self.assertEqual(asked, ["2", "3", "1"])

    def test_the_newest_provider_change_is_read_first_and_unchanged_shows_last(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1", "2"), self.answer, NOW)
            value = source("1", "2", "3", "4", "5")
            for row, modified in zip(value["get_series"], ("1760000000", "100", "1750000000", "1770000000", "")):
                row["last_modified"] = modified
            _, asked = self.run_with(cache, value, self.answer, self.DAY)
            self.assertEqual(asked, ["1", "4", "3", "5", "2"])

    def test_unread_shows_come_by_how_well_known_they_are_behind_the_new_ones(self) -> None:
        value = source("1", "2", "3", "4", "5")
        # The third was added four days ago, and nobody knows it yet.
        for row, modified in zip(value["get_series"], ("1750000000", "1740000000", "1792000000", "1730000000", "1760000000")):
            row["last_modified"] = modified
        with tempfile.TemporaryDirectory() as folder:
            _, asked = self.run_with(Path(folder), value, self.answer, self.DAY, popularity={"1": 3.5, "2": 250.0, "4": 40.0, "5": 3.5})
            self.assertEqual(asked, ["3", "2", "4", "5", "1"])

    def test_shows_that_wait_for_something_get_the_longer_time(self) -> None:
        def ask(**limits):
            with tempfile.TemporaryDirectory() as folder:
                cache = Path(folder)
                self.run_with(cache, source("1"), self.answer, NOW)
                with mock.patch.object(series.time, "monotonic", side_effect=itertools.count(0, 6)):
                    return self.run_with(cache, source("1", "2", "3"), self.answer, self.DAY, deadline_seconds=10, **limits)

        stats, asked = ask(waiting_seconds=100)  # the first was read before and has not changed
        self.assertEqual((asked, stats["deadlineReached"], stats["budgetDeferred"], stats["waiting"]), (["2", "3"], True, 1, 0))
        stats, asked = ask()
        self.assertEqual((asked, stats["deadlineReached"], stats["budgetDeferred"], stats["waiting"]), (["2"], True, 2, 1))


class EpisodeSoundTests(unittest.TestCase):
    """What the files say about their sound is kept beside the episodes."""

    DAY = "2026-10-18T12:00:00Z"

    @staticmethod
    def spoken(*_args, item_id, **_kwargs):
        value = detail(f"9{item_id}")
        value["episodes"]["0"][0]["info"]["audio"] = {"codec_name": "aac", "tags": {"language": "eng"}}
        return value

    def run_with(self, cache, value, answer, now, **options):
        with mock.patch.object(vod, "request_panel_json", side_effect=answer) as request:
            episodes, stats = series.enrich_series(value, "server_1", cache, CONFIG, object(), now=now, **options)
        return episodes, stats, [call.kwargs["item_id"] for call in request.call_args_list]

    def older(self, cache):
        """The files of a build that did not keep the sound."""
        for path in cache.rglob("*.json"):
            value = dict(json.loads(path.read_bytes()), schemaVersion=3)
            del value["sound"], value["bareLists"]
            path.write_text(json.dumps(value), encoding="utf-8")

    def test_the_sound_is_kept_and_survives_a_failed_request(self) -> None:
        heard = {"1": {"episodes": 1, "languages": {"en": 1}}}
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            episodes, stats, _ = self.run_with(cache, source("1"), self.spoken, NOW)
            self.assertEqual(stats["soundBySeries"], heard)
            self.assertNotIn("audio", json.dumps(episodes))
            for now, value in (("2026-10-16T13:00:00Z", source("1")), (self.DAY, source("1", modified="101"))):
                _, stats, _ = self.run_with(cache, value, lambda *_a, **_k: {}, now)
                self.assertEqual(stats["soundBySeries"], heard)

    def test_unheard_shows_are_asked_once_and_before_changed_ones(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            cache = Path(folder)
            self.run_with(cache, source("1", "2", "3", "4"), lambda *_a, item_id, **_k: detail(f"9{item_id}"), NOW)
            self.older(cache)
            value = source("1", "2", "3", "4", "5")
            value["get_series"][0]["last_modified"] = "101"
            options = {"unheard_series_ids": {"3", "4", "5"}, "priority_series_ids": ("2",)}
            episodes, stats, asked = self.run_with(
                cache, value, lambda *_a, item_id, **_k: {} if item_id == "4" else self.spoken(item_id=item_id),
                "2026-10-16T13:00:00Z", **options)
            self.assertEqual((asked[0], set(asked[1:4]), asked[4:]), ("2", {"3", "4", "5"}, ["1"]))
            self.assertEqual(set(stats["soundBySeries"]), {"1", "2", "3", "5"})
            self.assertEqual(len(episodes["4"]), 1)  # The answer failed, the episodes stay.
            _, stats, asked = self.run_with(cache, value, self.spoken, "2026-10-16T14:00:00Z", **options)
            self.assertEqual(asked, ["2"])
            self.assertEqual(set(stats["soundBySeries"]), {"1", "2", "3", "5"})

    def test_a_second_pass_and_a_forged_note(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            first = self.run_with(Path(folder), source("1", "2"), self.spoken, NOW, max_requests=1)[:2]
        with tempfile.TemporaryDirectory() as folder:  # The first pass left nothing on disk.
            _, stats, asked = self.run_with(Path(folder), source("1", "2"), self.spoken, NOW, previous=first)
            self.assertEqual((asked, set(stats["soundBySeries"])), (["2"], {"1", "2"}))
            first[1]["soundBySeries"] = {"1": {"episodes": 1, "languages": {"xx": 5}}}
            _, stats, _ = self.run_with(Path(folder), source("1"), self.spoken, NOW, previous=first)
            self.assertEqual(stats["soundBySeries"], {})


class EpisodeInventoryFactsTests(unittest.TestCase):
    def test_complete_inventory_counts_episode_identity_not_quality_files(self) -> None:
        value = source("1", "2")
        value["series_details"]["1"] = numbered_detail(("900", 0, 0), ("901", 1, 1), ("902", 1, 1))
        with tempfile.TemporaryDirectory() as folder:
            episodes, stats = series.enrich_series(value, "server_1", Path(folder), CONFIG, now=NOW)
        self.assertEqual(len(episodes["1"]), 3)
        self.assertEqual(stats["inventoryBySeries"], {
            "1": {"serverEpisodeCount": 2, "episodeInventoryComplete": True, "episodeInventoryCheckedAt": NOW},
            "2": {"serverEpisodeCount": None, "episodeInventoryComplete": False, "episodeInventoryCheckedAt": None},
        })

    def test_explicit_valid_empty_mapping_list_and_seasons_are_complete_zero(self) -> None:
        for payload in ({}, [], {"1": [], "0": []}):
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(vod, "request_panel_json", return_value={"episodes": payload}) as request:
                cache = Path(folder)
                episodes, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
                self.assertEqual(episodes, {"1": []})
                self.assertEqual(stats["statusBySeries"], {"1": "unavailable"})
                self.assertEqual(stats["inventoryBySeries"]["1"], {
                    "serverEpisodeCount": 0, "episodeInventoryComplete": True, "episodeInventoryCheckedAt": NOW})
                _, reused = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now="2026-10-16T13:00:00Z")
                self.assertEqual(request.call_count, 1)
                self.assertEqual(reused["inventoryBySeries"], stats["inventoryBySeries"])

    def test_a_list_of_seasons_is_read_like_seasons_with_their_numbers(self) -> None:
        # A show with specials: PHP writes the seasons 0, 1 and 2 without their numbers.
        special, pilot, second, late = numbered_detail(("90", 0, 1), ("91", 1, 1), ("92", 1, 2), ("93", 2, 1))["episodes"]
        del special["season"], late["season"]
        listed, complete = series._normalize_inventory({"info": {}, "episodes": [[special], [pilot, second], [late], []]}, CONFIG)
        self.assertTrue(complete)
        self.assertEqual([(row["id"], row["seasonNumber"], row["episodeNumber"]) for row in listed],
                         [("90", 0, 1), ("91", 1, 1), ("92", 1, 2), ("93", 2, 1)])
        self.assertEqual((listed, complete), series._normalize_inventory(
            {"info": {}, "episodes": {"0": [special], "1": [pilot, second], "2": [late]}}, CONFIG))
        # Among single episodes a list is no season, and with a broken episode a season is not whole.
        self.assertEqual([row["id"] for row in listed[1:3]], [row["id"] for row in series._normalize_inventory(
            {"episodes": [pilot, second, [late]]}, CONFIG)[0]])
        self.assertFalse(series._normalize_inventory({"episodes": [pilot, second, [late]]}, CONFIG)[1])
        self.assertFalse(series._normalize_inventory({"episodes": [[special], [{"id": "94"}]]}, CONFIG)[1])

    def test_malformed_authentication_and_error_envelopes_are_unknown_not_zero(self) -> None:
        invalid = (
            {}, [], None, {"episodes": None}, {"episodes": "private malformed"},
            {"episodes": {"1": {}}}, {"episodes": {}, "error": "private error"},
            {"episodes": [], "errors": ["private error"]},
            {"episodes": [], "user_info": {"auth": 0}},
            {"episodes": [], "user_info": {"auth": 1, "status": "Expired"}},
            {"episodes": {}, "success": "FALSE"}, {"episodes": {}, "status": False},
            {"episodes": {}, "message": "private authentication failure"},
            {"episodes": {}, "info": []}, {"episodes": {}, "seasons": "private-invalid"},
        )
        for payload in invalid:
            with self.subTest(payload=payload), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(vod, "request_panel_json", return_value=payload):
                _, stats = series.enrich_series(source("1"), "server_1", Path(folder), CONFIG, object(), now=NOW)
            self.assertEqual(stats["statusBySeries"]["1"], "unavailable")
            self.assertEqual(stats["inventoryBySeries"]["1"], {
                "serverEpisodeCount": None, "episodeInventoryComplete": False, "episodeInventoryCheckedAt": None})
            self.assertNotIn("private", json.dumps(stats))

    def test_partial_response_keeps_valid_rows_but_never_certifies_partial_count(self) -> None:
        value = numbered_detail(("900", 1, 1))
        value["episodes"].extend([{"id": "901", "season": 1}, "invalid row"])
        value["episodes"] = {"1": value["episodes"], "2": {"invalid": "season rows"}}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=value):
            episodes, stats = series.enrich_series(source("1"), "server_1", Path(folder), CONFIG, object(), now=NOW)
        self.assertEqual([row["id"] for row in episodes["1"]], ["900"])
        self.assertEqual(stats["statusBySeries"]["1"], "available")
        self.assertIsNone(stats["inventoryBySeries"]["1"]["serverEpisodeCount"])
        self.assertFalse(stats["inventoryBySeries"]["1"]["episodeInventoryComplete"])
        self.assertIsNone(stats["inventoryBySeries"]["1"]["episodeInventoryCheckedAt"])

    def test_stale_failure_and_partial_refresh_keep_episodes_and_last_verified_facts(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json") as request:
            cache = Path(folder)
            request.return_value = numbered_detail(("900", 1, 1), ("901", 1, 2))
            first, initial = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            request.side_effect = vod.CatalogBuildError("safe provider failure")
            stale, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now="2026-10-18T12:00:00Z")
            self.assertEqual(stale, first)
            historical = {"serverEpisodeCount": 2, "episodeInventoryComplete": False, "episodeInventoryCheckedAt": NOW}
            self.assertEqual(stats["inventoryBySeries"]["1"], historical)
            self.assertEqual(stats["statusBySeries"]["1"], "stale")
            request.side_effect = None
            partial = numbered_detail(("902", 1, 3))
            partial["episodes"].append({"id": "903", "episode_num": 4})
            request.return_value = partial
            combined, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(),
                now="2026-10-19T12:00:00Z", priority_series_ids=("1",))
            self.assertEqual([item["id"] for item in combined["1"]], ["900", "901", "902"])
            self.assertEqual(stats["inventoryBySeries"]["1"], historical)
            cached = json.loads(next(cache.rglob("*.json")).read_bytes())
            self.assertEqual(cached["schemaVersion"], series.CACHE_SCHEMA)
            self.assertEqual(cached["episodeInventoryCheckedAt"], NOW)
            self.assertEqual(cached["fetchedAt"], "2026-10-19T12:00:00Z")
            self.assertEqual(initial["inventoryBySeries"]["1"]["serverEpisodeCount"], 2)

    def test_expired_inventory_without_network_keeps_historical_count_incomplete(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()):
            cache = Path(folder)
            series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            _, stats = series.enrich_series(source("1", "2"), "server_1", cache, CONFIG, now="2026-10-18T12:00:00Z")
        self.assertEqual(stats["inventoryBySeries"]["1"], {
            "serverEpisodeCount": 1, "episodeInventoryComplete": False, "episodeInventoryCheckedAt": NOW})
        self.assertIsNone(stats["inventoryBySeries"]["2"]["serverEpisodeCount"])

    def test_v1_cache_migrates_conservatively_and_priority_rechecks_it(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()) as request:
            cache = Path(folder)
            first, _ = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            path = next(cache.rglob("*.json"))
            value = json.loads(path.read_bytes())
            value = {key: item for key, item in value.items() if key in series.LEGACY_CACHE_KEYS}
            value["schemaVersion"] = 1
            path.write_text(json.dumps(value), encoding="utf-8")
            migrated, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now="2026-10-16T13:00:00Z")
            self.assertEqual(migrated, first)
            self.assertEqual(request.call_count, 1)
            self.assertIsNone(stats["inventoryBySeries"]["1"]["serverEpisodeCount"])
            self.assertFalse(stats["inventoryBySeries"]["1"]["episodeInventoryComplete"])
            _, verified = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(),
                now="2026-10-16T14:00:00Z", priority_series_ids=["1"])
            self.assertEqual(request.call_count, 2)
            self.assertTrue(verified["inventoryBySeries"]["1"]["episodeInventoryComplete"])
            self.assertEqual(json.loads(path.read_bytes())["schemaVersion"], series.CACHE_SCHEMA)

    def test_changed_and_explicit_priorities_precede_normal_missing_titles(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()) as request:
            cache = Path(folder)
            series.enrich_series(source("2", "3"), "server_1", cache, CONFIG, object(), now=NOW)
            request.reset_mock()
            value = source("1", "2", "3")
            value["get_series"][1]["last_modified"] = "101"
            _, stats = series.enrich_series(value, "server_1", cache, CONFIG, object(), max_requests=2,
                now="2026-10-16T13:00:00Z", priority_series_ids=("3",))
            self.assertEqual([call.kwargs["item_id"] for call in request.call_args_list], ["3", "2"])
            self.assertEqual(stats["statusBySeries"]["1"], "pending")
            self.assertEqual(stats["budgetDeferred"], 1)
        for invalid in ("private-identifier", tuple(str(index) for index in range(1001))):
            with tempfile.TemporaryDirectory() as folder, self.assertRaises(vod.CatalogBuildError):
                series.enrich_series(source("1"), "server_1", Path(folder), now=NOW, priority_series_ids=invalid)

    def test_supplement_preserves_uncached_inventory_facts_and_stale_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(series, "MAX_CACHE_BYTES", 32):
            cache = Path(folder)
            value = source("1", "2")
            with mock.patch.object(vod, "request_panel_json", return_value=detail()):
                first = series.enrich_series(value, "server_1", cache, CONFIG, object(), max_requests=1, now=NOW)
            with mock.patch.object(vod, "request_panel_json", side_effect=vod.CatalogBuildError("safe failure")):
                second = series.enrich_series(value, "server_1", cache, CONFIG, object(), max_requests=1, now=NOW, previous=first)
            self.assertEqual(second[1]["inventoryBySeries"]["1"], first[1]["inventoryBySeries"]["1"])
            stale_previous = (first[0], {**first[1], "statusBySeries": {"1": "stale", "2": "pending"}, "attemptedSeriesIds": []})
            with mock.patch.object(vod, "request_panel_json", side_effect=vod.CatalogBuildError("safe failure")):
                episodes, stats = series.enrich_series(value, "server_1", cache, CONFIG, object(), max_requests=1,
                    now="2026-10-18T12:00:00Z", previous=stale_previous)
            self.assertEqual(episodes["1"], first[0]["1"])
            self.assertEqual(stats["inventoryBySeries"]["1"], {
                "serverEpisodeCount": 1, "episodeInventoryComplete": False, "episodeInventoryCheckedAt": NOW})

    def test_partial_refresh_does_not_expand_the_episode_bound(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(series, "MAX_EPISODES_PER_SERIES", 2), \
                mock.patch.object(vod, "request_panel_json") as request:
            cache = Path(folder)
            request.return_value = numbered_detail(("900", 1, 1), ("901", 1, 2))
            first, _ = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            request.return_value = {"episodes": {"1": [{"id": "902", "episode_num": 3}], "2": "invalid"}}
            episodes, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(),
                now="2026-10-18T12:00:00Z")
            self.assertEqual(episodes, first)
            self.assertEqual(stats["inventoryBySeries"]["1"]["serverEpisodeCount"], 2)
            self.assertFalse(stats["inventoryBySeries"]["1"]["episodeInventoryComplete"])

    def test_cache_and_supplement_cannot_supply_unvalidated_complete_counts(self) -> None:
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(vod, "request_panel_json", return_value=detail()):
            cache = Path(folder)
            first = series.enrich_series(source("1"), "server_1", cache, CONFIG, object(), now=NOW)
            path = next(cache.rglob("*.json"))
            original = json.loads(path.read_bytes())
            for changes in ({"serverEpisodeCount": 99}, {"serverEpisodeCount": True},
                            {"episodeInventoryCheckedAt": "private-invalid-time"},
                            {"fetchedAt": "2026-10-16T11:00:00Z"}):
                path.write_text(json.dumps({**original, **changes}), encoding="utf-8")
                episodes, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, now=NOW)
                self.assertEqual(episodes["1"], [])
                self.assertIsNone(stats["inventoryBySeries"]["1"]["serverEpisodeCount"])
                self.assertFalse(stats["inventoryBySeries"]["1"]["episodeInventoryComplete"])
            forged = (first[0], {**first[1], "inventoryBySeries": {"1": {
                "serverEpisodeCount": 99, "episodeInventoryComplete": True, "episodeInventoryCheckedAt": NOW}}})
            episodes, stats = series.enrich_series(source("1"), "server_1", cache, CONFIG, now=NOW, previous=forged)
            self.assertEqual(episodes["1"], first[0]["1"])
            self.assertIsNone(stats["inventoryBySeries"]["1"]["serverEpisodeCount"])


if __name__ == "__main__":
    unittest.main()


class MovieLanguageFallbackTests(unittest.TestCase):
    def fallback(self, title, category, original, verified=True):
        import build_skytvplayer_catalog as app
        item = {"title": title, "category": {"id": "1", "name": category}, "originalLanguage": original}
        return app._movie_language(item, [], verified, None, (title, None))

    def test_verified_original_language_fills_an_unknown_movie(self) -> None:
        self.assertEqual(self.fallback("Rocky (1976)", "BLOCKBUSTER", "en"),
                         {"language": "en", "languages": ["en"]})
        self.assertEqual(self.fallback("83 (2021)", "INDIAN | 4K", "hi"),
                         {"language": "hi", "languages": ["hi"]})

    def test_title_suffix_wins_over_the_original_language(self) -> None:
        self.assertEqual(self.fallback("Jailer (2023) (Hindi)", "INDIAN | GENERAL", "ta"),
                         {"language": "hi", "languages": ["hi"]})

    def test_possible_dubs_and_unverified_matches_stay_unknown(self) -> None:
        self.assertEqual(self.fallback("Jailer (2023)", "INDIAN | 4K", "ta"), {})
        self.assertEqual(self.fallback("Rocky (1976)", "INDIAN | GENERAL", "en"), {})
        self.assertEqual(self.fallback("Rocky (1976)", "BLOCKBUSTER", "en", verified=False), {})
