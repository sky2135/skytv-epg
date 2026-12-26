import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_skytvplayer_catalog as app
import vod_loose_episodes as loose
from vod_loose_episodes import Title

UNKNOWN = {"matchStatus": "unavailable", "tmdbId": None, "overview": None}


def show(content_id, name, tmdb_id, overview="About the show."):
    return Title(content_id, name, {"matchStatus": "matched_search", "tmdbId": tmdb_id, "overview": overview})


SHOWS = [show("a", "The Kapil Sharma Show", "66465", "Kapil Sharma is back with his gang."),
         show("b", "THE KAPIL SHARMA SHOW", "66465", "Kapil Sharma is back with his gang."),
         show("c", "Indian Idol", "13700", "The Indian version of the Pop Idol format."),
         show("d", "WWE 24", "63191", "A journey through a day in the company."), show("e", "Star Wars", "1"),
         show("f", "House of Cards", "1425", "An American congressman."), show("g", "House of Cards", "79", "A British whip."),
         show("h", "Silent", "2", ""), Title("i", "Unknown", UNKNOWN)]


class LooseEpisodeTests(unittest.TestCase):
    def described(self, *names, details=UNKNOWN):
        settled = loose.settle([Title(name, name, details) for name in names], SHOWS)
        return {name: details["ofShow"]["overview"].split()[0] for name, details in settled.items()}

    def test_an_episode_gets_the_description_of_its_show(self):
        names = ("The Kapil Sharma Show (2020) Season 2 - Episode 161", "The Kapil Sharma Show Season 2 Episode 56 Melodious Armaan",
                 "The Kapil Sharma Show - Ep167", "Indian Idol 12.S12E01", "WWE.24.S01E28.WrestleMania.The.Show.Must.Go.On")
        self.assertEqual(list(self.described(*names).values()), ["Kapil", "Kapil", "Kapil", "The", "A"])

    def test_nothing_else_of_the_show_goes_to_the_episode(self):
        settled = loose.settle([Title("1", "Indian Idol 12.S12E01", UNKNOWN)], SHOWS)
        self.assertEqual(settled, {"1": {**UNKNOWN, "ofShow": {"overview": "The Indian version of the Pop Idol format."}}})

    def test_a_film_and_a_show_of_two_works_get_nothing(self):
        self.assertEqual(self.described(
            "Star Wars Episode 4 A New Hope (1977)", "Star Wars", "House of Cards S01E01", "Silent S01E01", "Unknown S01E01",
            "Indian Idol Junior S01E01"), {})
        self.assertEqual(self.described("Indian Idol 12.S12E01", details=SHOWS[0].details), {})

    def test_the_provider_own_text_comes_first(self):
        class Client:
            def enrich(self, item, _kind):
                return {**UNKNOWN, "ofShow": {"overview": "About the show."}}

        rows = [{"stream_id": 1, "name": "Indian Idol 12.S12E01", "category_id": "1"},
                {"stream_id": 2, "name": "Indian Idol 12.S12E02", "category_id": "1", "plot": "The second evening."}]
        source = {"get_vod_categories": [{"category_id": "1", "category_name": "INDIAN IDOL"}], "get_vod_streams": rows}
        items = app.make_items("server_1", "movie", source, {"items": {}}, Client(), "2026-12-25T00:00:00Z")
        self.assertEqual({item["id"]: (item["overview"], item["tmdbId"], item["metadataMatch"]) for item in items},
                         {"1": ("About the show.", None, "unavailable"), "2": ("The second evening.", None, "unavailable")})

    def test_the_builder_compares_the_movies_with_the_shows_of_every_server(self):
        class Client:
            token = api_key = ""
            max_requests, cache_dir, _now = 0, Path("/tmp/none"), None

            def __init__(self, *_args, **_kwargs):
                self.stats = {"requests": 0}

            def enrich(self, item, kind):
                return dict(SHOWS[2].details if kind == "series" else UNKNOWN)

            def close(self):
                pass

        def group(server, kind, title):
            item = {"id": "1", "contentId": f"{server}:{kind}:1", "title": title, "tmdbId": None, "releaseDate": None,
                    "category": {"id": "1", "name": "Folder"}, "artwork": {"posterUrl": None}}
            return item, {"serverId": server, "kind": kind, "prepared": {
                "normalized": [item], "raw_rows": {}, "details": {}, "corrections": {}}}

        (episode, movies), (_show, shows) = group("server_1", "movie", "Indian Idol 12.S12E01"), group("server_2", "series", "Indian Idol")
        ready = app._prefetch_metadata([movies, shows], Client(), 1, None, None, client_factory=Client,
                                       session_factory=lambda *_args: Client())
        self.assertEqual(ready.enrich(episode, "movie"), {**UNKNOWN, "ofShow": {"overview": "The Indian version of the Pop Idol format."}})


if __name__ == "__main__":
    unittest.main()
