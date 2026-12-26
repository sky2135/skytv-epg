"""A title without an English description takes the one in its own language."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_skytvplayer_catalog as app  # noqa: E402
import vod_own_texts  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession  # noqa: E402
from vod_tmdb import TmdbClient  # noqa: E402

FRENCH = "Une histoire en français, assez longue."
HUNGARIAN = "Egy magyar nyelvű leírás a filmről."


def translation(code, country, text):
    return {"iso_639_1": code, "iso_3166_1": country, "name": "", "data": {"title": "", "overview": text}}


class ChoiceTests(unittest.TestCase):
    TEXTS = {"fr": FRENCH, "hu": HUNGARIAN}

    def test_a_title_takes_the_text_in_its_own_language(self):
        self.assertEqual(vod_own_texts.choose(self.TEXTS, ["fr"], "fr"), FRENCH)
        self.assertEqual(vod_own_texts.choose(self.TEXTS, ["hu"], "fr"), HUNGARIAN)

    def test_the_language_it_was_brought_into_counts_and_not_the_one_it_was_made_in(self):
        self.assertEqual(vod_own_texts.choose(self.TEXTS, ["fr", "hu"], "fr"), HUNGARIAN)
        self.assertEqual(vod_own_texts.choose(self.TEXTS, ["fr", "pl", "hu"], "fr"), HUNGARIAN)
        self.assertIsNone(vod_own_texts.choose({"fr": FRENCH}, ["fr", "hu"], "fr"))  # People in Hungary can't read it.
        self.assertIsNone(vod_own_texts.choose({"zh": FRENCH}, ["zh", "en"], "zh"))

    def test_a_text_that_its_viewers_can_not_read_is_left_out(self):
        self.assertIsNone(vod_own_texts.choose(self.TEXTS, ["pl"], "fr"))
        self.assertIsNone(vod_own_texts.choose({}, ["fr"], "fr"))

    def test_of_a_title_whose_language_nobody_knows_the_language_of_the_work_counts(self):
        for unknown in (["und"], [None], []):
            self.assertEqual(vod_own_texts.choose(self.TEXTS, unknown, "fr"), FRENCH)
        self.assertIsNone(vod_own_texts.choose(self.TEXTS, ["und"], None))

    def test_an_english_text_goes_first(self):
        self.assertEqual(vod_own_texts.choose({**self.TEXTS, "en": "In English after all."}, ["hu"], "fr"),
                         "In English after all.")

    def test_the_work_with_the_most_titles_is_asked_for_first(self):
        class Client:
            asked = []

            def texts(self, *work):
                self.asked.append(work)
                return {"3": None, "7": {"fr": FRENCH}}.get(work[1], {})

        found = vod_own_texts.find([("movie", "5"), ("movie", "7"), ("series", "3"), ("movie", "7")], Client())
        self.assertEqual(Client.asked, [("movie", "7"), ("movie", "5"), ("series", "3")])
        self.assertEqual(found, {("movie", "7"): {"fr": FRENCH}})


class ClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def client(self, *responses):
        session = FakeSession(*responses)
        client = TmdbClient(self.folder, token="x" * 40, session=session, now=lambda: 1_798_000_000)
        self.addCleanup(client.close)
        return client, session

    def test_texts_by_language(self):
        client, session = self.client(FakeResponse({"id": 5, "translations": [
            translation("fr", "CA", FRENCH + " Et encore plus long."), translation("fr", "FR", FRENCH),
            translation("pt", "BR", "Um texto brasileiro bem comprido."), translation("nb", "NO", "En norsk tekst om filmen."),
            translation("en", "US", ""), translation("de", "DE", "Kurz."), translation("cn", "HK", "一段很長的中文描述,關於這部電影的故事和人物。"),
            translation("xx-9", "XX", FRENCH), {"iso_639_1": "it"}, None]}))
        texts = client.texts("movie", "5")
        self.assertEqual(set(texts), {"fr", "pt", "no", "zh"})
        self.assertEqual(texts["fr"], FRENCH)  # The text of France, not the longer one of Canada.
        self.assertTrue(session.calls[0][0].endswith("/movie/5/translations"))
        self.assertEqual(self.client()[0].texts("movie", "5"), texts)  # Without another request.

    def test_a_work_without_any_text_is_not_asked_for_again(self):
        self.assertEqual(self.client(FakeResponse({"id": 6, "translations": []}))[0].texts("series", "6"), {})
        self.assertEqual(self.client()[0].texts("series", "6"), {})
        self.assertEqual(self.client(FakeResponse({}, status=404))[0].texts("series", "8"), {})

    def test_no_answer_is_not_the_same_as_no_text(self):
        client, _session = self.client(*[FakeResponse({}, status=500)] * 5)
        with mock.patch("vod_tmdb.time.sleep"):
            self.assertIsNone(client.texts("movie", "7"))
        self.assertEqual(self.client(FakeResponse({"translations": [translation("fr", "FR", FRENCH)]}))[0].texts("movie", "7"),
                         {"fr": FRENCH})


class BuilderTests(unittest.TestCase):
    """The lists as a build makes them, with TMDB's answers made up."""

    WORKS = {"11": ("On aurait dû aller en Grèce", "fr", None), "12": ("Lumbye Mysteriet", "da", None),
             "13": ("Known Film", "en", "An English description."), "14": ("Der Alte", "de", None)}
    TEXTS = {("movie", "11"): {"fr": FRENCH}, ("movie", "12"): {"sv": "En svensk text om filmen."},
             ("series", "14"): {"de": "Ein deutscher Text über die Serie."}}

    def built(self, kind, source, **options):
        works, texts = self.WORKS, self.TEXTS

        class Client:
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None
            asked = []

            def __init__(self, *_args, **_options):
                self.stats = {"requests": 0}

            def enrich(self, item, _kind):
                title, language, text = works[str(item["id"])]
                return {"tmdbId": str(item["id"]), "matchStatus": "matched_search", "originalLanguage": language,
                        "originalTitle": title, "overview": text, "voteCount": 20}

            def texts(self, *work):
                self.asked.append(work)
                return texts.get(work, {})

            def reset_elapsed_budget(self, _seconds):
                pass

            close = enrichment_priority = lambda *_args: 0

        groups = [{"serverId": "server_1", "kind": kind, "prepared": app._prepare_catalog("server_1", kind, source, None)}]
        ready = app._prefetch_metadata(groups, Client(), 1, None, None, client_factory=Client,
                                       session_factory=lambda *_args: Client(), **options)
        items = app.make_items("server_1", kind, source, {"items": {}}, ready, "2026-12-26T00:00:00Z")
        return {item["id"]: item["overview"] for item in items}, Client.asked

    def test_movies(self):
        source = {
            "get_vod_streams": [dict(stream_id=n, name=name, category_id=folder) for n, name, folder in (
                (11, "FR - On aurait dû aller en Grèce (2024)", "1"), (12, "DK - Lumbye Mysteriet (2024)", "2"),
                (13, "EN - Known Film (2020)", "3"))],
            "get_vod_categories": [{"category_id": "1", "category_name": "VOD - FRANCE [FR]"},
                                   {"category_id": "2", "category_name": "VOD - DANMARK [DK]"},
                                   {"category_id": "3", "category_name": "VOD - ENGLISH [EN]"}]}
        found, asked = self.built("movie", source, text_requests=50)
        self.assertEqual(found, {"11": FRENCH, "12": None, "13": "An English description."})
        self.assertEqual(asked, [("movie", "11"), ("movie", "12")])
        self.assertEqual(self.built("movie", source), ({"11": None, "12": None, "13": "An English description."}, []))

    def test_what_the_server_says_about_a_show_goes_first(self):
        folders = [{"category_id": "1", "category_name": "SRS - GERMANY [DE]"}]
        for plot, text, times in (("", "Ein deutscher Text über die Serie.", 1), ("Der Server sagt es selbst.",) * 2 + (0,)):
            found, asked = self.built("series", {
                "get_series": [dict(series_id="14", name="DE - Der Alte (1977)", category_id="1", plot=plot)],
                "get_series_categories": folders, "series_details": {}}, text_requests=50)
            self.assertEqual((found, len(asked)), ({"14": text}, times))


if __name__ == "__main__":
    unittest.main()
