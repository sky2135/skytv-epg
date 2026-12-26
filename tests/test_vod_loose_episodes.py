import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import build_skytvplayer_catalog as app
import vod_loose_episodes as loose
from vod_loose_episodes import Title

UNKNOWN = {"matchStatus": "unavailable", "tmdbId": None, "overview": None}
POP_IDOL = {"overview": "The Indian version of the Pop Idol format.", "adult": False, "posterUrl": "poster 13700",
            "backdropUrl": None}


def show(content_id, name, tmdb_id, overview="About the show."):
    return Title(content_id, name, {"matchStatus": "matched_search", "tmdbId": tmdb_id, "overview": overview, "adult": False,
                                    "posterUrl": f"poster {tmdb_id}", "backdropUrl": None, "releaseDate": "2004-10-28"})


SHOWS = [show("a", "The Kapil Sharma Show", "66465", "Kapil Sharma is back with his gang."),
         show("b", "THE KAPIL SHARMA SHOW", "66465", "Kapil Sharma is back with his gang."),
         show("c", "Indian Idol", "13700", POP_IDOL["overview"]),
         show("d", "WWE 24", "63191", "A journey through a day in the company."), show("e", "Star Wars", "1"),
         show("f", "House of Cards", "1425", "An American congressman."), show("g", "House of Cards", "79", "A British whip."),
         show("h", "Silent", "2", ""), Title("i", "Unknown", UNKNOWN), show("j", "WWE NXT", "31991", "Wrestlers portray heroes."),
         show("k", "Umang", "3")]


class LooseEpisodeTests(unittest.TestCase):
    def described(self, *names, details=UNKNOWN):
        settled = loose.settle([Title(name, name, details) for name in names], SHOWS)
        return {name: details["ofShow"]["overview"].split()[0] for name, details in settled.items()}

    def test_an_episode_gets_the_description_of_its_show(self):
        names = ("The Kapil Sharma Show (2020) Season 2 - Episode 161", "The Kapil Sharma Show Season 2 Episode 56 Melodious Armaan",
                 "The Kapil Sharma Show - Ep167", "Indian Idol 12.S12E01", "WWE.24.S01E28.WrestleMania.The.Show.Must.Go.On")
        self.assertEqual(list(self.described(*names).values()), ["Kapil", "Kapil", "Kapil", "The", "A"])

    def test_episodes_that_are_called_by_their_day_get_it_when_there_are_several(self):
        days = ("WWE.NXT.2020.08.05", "WWE NXT 2025 08 12", "WWE NXT - 2025-07-22", "WWE NXT 16th Sept 2020", "WWE NXT 7th August",
                "WWE NXT 19.8.20", "WWE.NXT.12th.June.2025.YT")
        self.assertEqual(self.described(*days), dict.fromkeys(days, "Wrestlers"))
        self.assertEqual(self.described(*days[:3]), dict.fromkeys(days[:3], "Wrestlers"))
        self.assertEqual(self.described(*days[:2]), {})  # One evening can be an event of its own.
        self.assertEqual(self.described("Umang 27th January 2024", *days[:2]), {})
        self.assertEqual(self.described("WWE NXT TakeOver 2020.8.24", "WWE NXT TakeOver 2021.8.24", "WWE NXT TakeOver 2022.8.24",
                                        "WWE NXT 2020", "WWE NXT 24", "WWE NXT"), {})

    def test_nothing_else_of_the_show_goes_to_the_episode(self):
        settled = loose.settle([Title("1", "Indian Idol 12.S12E01", UNKNOWN)], SHOWS)
        self.assertEqual(settled, {"1": {**UNKNOWN, "ofShow": POP_IDOL}})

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

    def test_an_episode_is_for_those_who_may_see_its_show(self):
        def marks(of_show, *own):
            class Client:
                def enrich(self, item, _kind):
                    return {**UNKNOWN, **({"ofShow": {"overview": "About the show.", "adult": of_show}} if item["id"] < "4" else {})}

            rows = [{"stream_id": number, "name": f"Indian Idol 12.S12E0{number}", **facts} for number, facts in enumerate(own, 1)]
            items = app.make_items("server_1", "movie", {"get_vod_categories": [], "get_vod_streams": rows}, {"items": {}},
                                   Client(), "2026-12-25T00:00:00Z")
            return [item["adult"] for item in items]

        self.assertEqual(marks(False, {}, {"is_adult": "0"}, {"is_adult": "1"}, {}, {"is_adult": "0"}), [False, False, True, None, None])
        self.assertEqual(marks(True, {}, {"is_adult": "0"}), [True, True])
        self.assertEqual(marks(None, {}, {"is_adult": "0"}), [None, None])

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
        self.assertEqual(ready.enrich(episode, "movie"), {**UNKNOWN, "ofShow": POP_IDOL})


if __name__ == "__main__":
    unittest.main()
