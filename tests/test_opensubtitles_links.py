import gzip
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1] / 'scripts'
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import opensubtitles_links as links


def row(file_id, *, downloads=0, hi=False, ai=False, mt=False, language='en', files=1,
        feature_type='movie', tmdb_id=100, parent=None, season=None, episode=None):
    feature = {'feature_type': feature_type, 'tmdb_id': tmdb_id}
    if parent is not None:
        feature.update(parent_tmdb_id=parent, season_number=season, episode_number=episode)
    return {'id': str(file_id), 'type': 'subtitle', 'attributes': {
        'language': language, 'download_count': downloads, 'hearing_impaired': hi,
        'ai_translated': ai, 'machine_translated': mt, 'from_trusted': False,
        'feature_details': feature,
        'files': [{'file_id': file_id + part, 'file_name': 'x.srt'} for part in range(files)]}}


class Response:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self.payload, self.headers = status, payload, headers or {}

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses, self.urls, self.headers = list(responses), [], {}

    def get(self, url, timeout=None):
        self.urls.append(url)
        return self.responses.pop(0)


def client(responses):
    session = FakeSession(responses)
    return links.Client('key', session=session, sleep=lambda _s: None, clock=lambda: 0.0), session


class ChoosingTests(unittest.TestCase):
    def test_prefers_most_downloaded_human_non_hearing_impaired(self):
        payload = {'data': [row(1, downloads=900, hi=True), row(2, downloads=50),
                            row(3, downloads=5000, ai=True), row(4, downloads=70)]}
        self.assertEqual(links.best_movie(payload, 100), [4, 0])

    def test_falls_back_to_hearing_impaired_when_nothing_else(self):
        payload = {'data': [row(1, downloads=9, hi=True), row(2, downloads=99, mt=True)]}
        self.assertEqual(links.best_movie(payload, 100), [1, links.FLAG_HEARING_IMPAIRED])

    def test_rejects_other_titles_languages_and_multi_part(self):
        payload = {'data': [row(1, tmdb_id=101, downloads=10), row(2, language='fr'), row(3, files=2)]}
        self.assertIsNone(links.best_movie(payload, 100))
        self.assertIsNone(links.best_movie({'data': 'bad'}, 100))

    def test_season_groups_by_episode(self):
        payload = {'data': [
            row(10, feature_type='episode', parent=7, season=1, episode=1, downloads=5),
            row(11, feature_type='episode', parent=7, season=1, episode=1, downloads=50),
            row(12, feature_type='episode', parent=7, season=2, episode=1, downloads=500),
            row(13, feature_type='episode', parent=8, season=1, episode=2, downloads=500),
            row(14, feature_type='episode', parent=7, season=1, episode=3, hi=True)]}
        grouped = links.season_candidates(payload, 7, 1)
        self.assertEqual(sorted(grouped), [1, 3])
        self.assertEqual(links.best(grouped[1]), [11, 0])


class ClientTests(unittest.TestCase):
    def test_movie_request_is_sorted_lowercase(self):
        api, session = client([Response(200, {'data': [row(5, downloads=1)]})])
        self.assertEqual(api.movie(100), [5, 0])
        self.assertEqual(session.urls[0], links.API +
                         '?foreign_parts_only=exclude&languages=en&tmdb_id=100&type=movie')
        self.assertEqual(session.headers['Api-Key'], 'key')

    def test_season_follows_pages_and_retries_rate_limit(self):
        first = {'total_pages': 2, 'data': [row(1, feature_type='episode', parent=7, season=1, episode=1)]}
        second = {'total_pages': 2, 'data': [row(2, feature_type='episode', parent=7, season=1, episode=2)]}
        api, session = client([Response(200, first), Response(429, {}, {'Retry-After': '1'}),
                               Response(200, second)])
        self.assertEqual(api.season(7, 1), {'1': [1, 0], '2': [2, 0]})
        self.assertIn('page=2', session.urls[2])
        self.assertLess(session.urls[2].index('page='), session.urls[2].index('parent_tmdb_id='))

    def test_refused_key_stops(self):
        api, _session = client([Response(401, {})])
        with self.assertRaises(links.AuthenticationFailed):
            api.movie(1)


class CollectTests(unittest.TestCase):
    def test_queue_order_and_recheck(self):
        cache = links.load_cache(Path('/nonexistent'))
        cache['targets'] = {'movies': [1, 2, 3], 'seasons': [[7, 1]]}
        cache['movies']['2'] = {'c': 100, 'f': [9, 0]}
        cache['movies']['3'] = {'c': 100}
        self.assertEqual(links.work_queue(cache, 101), [('movie', 1), ('season', (7, 1))])
        self.assertIn(('movie', 3), links.work_queue(cache, 100 + links.MISSING_RECHECK_DAYS))
        self.assertNotIn(('movie', 2), links.work_queue(cache, 100 + links.MISSING_RECHECK_DAYS))

    def test_run_collect_records_results(self):
        cache = links.load_cache(Path('/nonexistent'))
        cache['targets'] = {'movies': [100], 'seasons': [[7, 1]]}
        api, _ = client([Response(200, {'data': [row(5, downloads=3)]}),
                         Response(200, {'data': [row(6, feature_type='episode', parent=7, season=1, episode=4)]})])
        stats = links.run_collect(cache, api, 60, clock=lambda: 0.0, day=50)
        self.assertEqual(cache['movies']['100'], {'c': 50, 'f': [5, 0]})
        self.assertEqual(cache['seasons']['7:1'], {'c': 50, 'e': {'4': [6, 0]}})
        self.assertEqual(stats['episodesFound'], 1)

    def test_targets_from_local_catalogue(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            def put(name, value):
                data = json.dumps(value).encode()
                (root / name).write_bytes(gzip.compress(data) if name.endswith('.gz') else data)
            put('index.json', {'servers': [{'home': {'file': 'h.json.gz'}, 'movies': {'file': 'm.json'},
                                            'series': {'file': 's.json'}}]})
            put('h.json.gz', {'items': {'server_1:movie:2': {}}})
            put('m.json', {'shards': [{'file': 'm0.json.gz'}]})
            put('s.json', {'shards': [{'file': 's0.json.gz'}]})
            put('m0.json.gz', {'items': [
                {'contentId': 'server_1:movie:1', 'tmdbId': 11, 'popularity': 50},
                {'contentId': 'server_1:movie:2', 'tmdbId': 22, 'popularity': 1},
                {'contentId': 'server_1:movie:3', 'tmdbId': 33, 'adult': True},
                {'contentId': 'server_1:movie:4', 'tmdbId': None}]})
            put('s0.json.gz', {'items': [{'contentId': 'server_1:series:1', 'tmdbId': 7,
                                          'episodes': [{'seasonNumber': 1}, {'seasonNumber': 1}],
                                          'episodeFiles': [{'file': 'e0.json.gz'}]}]})
            put('e0.json.gz', {'items': [{'seasonNumber': 2}]})
            targets = links.collect_targets(links.Catalogue(str(root)))
        self.assertEqual(targets['movies'], [22, 11])
        self.assertEqual(sorted(targets['seasons']), [[7, 1], [7, 2]])


class PublishTests(unittest.TestCase):
    def test_publish_and_validate(self):
        cache = {'version': 1, 'movies': {'100': {'c': 1, 'f': [5, 0]}, '101': {'c': 1}},
                 'seasons': {'64:1': {'c': 1, 'e': {'1': [6, 1]}}}}
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            index = links.publish(cache, output, '2026-12-21T00:00:00Z')
            links.validate(output)
            self.assertEqual((index['movieCount'], index['episodeCount']), (1, 1))
            directory = output / 'subtitles' / 'en'
            movies = json.loads(gzip.decompress((directory / 'movies_04.json.gz').read_bytes()))
            self.assertEqual(movies['items'], {'100': [5, 0]})
            episodes = json.loads(gzip.decompress((directory / 'episodes_00.json.gz').read_bytes()))
            self.assertEqual(episodes['items'], {'64': {'1': {'1': [6, 1]}}})
            self.assertEqual(index['attribution'], 'Subtitles provided by OpenSubtitles.com')

    def test_validate_is_optional(self):
        with tempfile.TemporaryDirectory() as folder:
            links.validate(Path(folder))

    def test_missing_key_skips_quietly(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(links.main(['collect', '--cache', str(Path(folder) / 'c.json')]), 0)


if __name__ == '__main__':
    unittest.main()
