import copy
import gzip
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for source in (ROOT / "scripts", ROOT / "tests"):
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))

import build_skytvplayer_catalog as catalog
from episode_names import DEFAULT_CACHE, ListedSeason, ListedShow, save
import show_extras as extras
from shared_pictures import EPISODE_PICTURE, SharedPictures

LOKI = "84958"


def show(content_id, names, season=2, tmdb_id=LOKI, dates=None, language="en"):
    server, _, number = content_id.split(":")
    return {"id": number, "contentId": content_id, "providerSeriesId": number, "title": f"Show {number}",
            "tmdbId": tmdb_id, "category": {"id": "9", "name": "Shows"}, "language": language, "languages": [language],
            "episodeFiles": [], "episodes": [
                {"id": f"{number}{at}", "seasonNumber": season, "episodeNumber": at, "title": f"Show - S0{season}E{at:02}",
                 "airDate": (dates or [None] * len(names))[at - 1], "stillUrl": name and EPISODE_PICTURE + name}
                for at, name in enumerate(names, 1)]}


class ShowExtrasTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.app = Path(temporary.name) / "skytvplayer"

    def site(self, *shows, names=None):
        self.app.mkdir(parents=True, exist_ok=True)
        servers = []
        for server_id in sorted({item["contentId"].split(":")[0] for item in shows}):
            items = copy.deepcopy([item for item in shows if item["contentId"].startswith(server_id)])
            for item in items:
                if len(item["episodes"]) > catalog.MAX_SHARD_RECORDS:
                    catalog.write_episode_files(self.app, server_id, [item], "2026-12-25T10:00:00Z")
            servers.append({"serverId": server_id, "series": catalog.write_dataset(
                self.app, server_id, "series", items, "2026-12-25T10:00:00Z")})
        catalog.atomic_json(self.app / "index.json", {"generatedAt": "2026-12-25T10:00:00Z", "servers": servers})
        return extras.publish(self.app, names)

    def file(self, number):
        return json.loads(gzip.decompress((self.app / extras.DIRECTORY / f"shows_{number}.json.gz").read_bytes()))

    def test_one_picture_for_every_language_on_every_server(self):
        names = ["one.jpg", "two.jpg", "three.jpg"]
        counts = self.site(show("server_1:series:427", names), show("server_1:series:6209", names),
                           show("server_3:series:14253", names))
        # 84958 % 256 = 222: an app finds the file without an index.
        self.assertEqual({LOKI: {"pictures": {"2": {"1": "one.jpg", "2": "two.jpg", "3": "three.jpg"}}}},
                         self.file(222)["shows"])
        self.assertEqual((1, 3, 3, 0), tuple(counts[key] for key in ("shows", "pictures", "entries", "entriesThatDiffer")))
        self.assertEqual(257, len(list((self.app / extras.DIRECTORY).iterdir())))
        extras.validate(self.app)

    def test_an_entry_that_numbers_a_season_in_another_way_keeps_its_own(self):
        usual = ["pilot.jpg", "two.jpg", "three.jpg", "four.jpg"]
        self.site(show("server_1:series:1", usual), show("server_2:series:2", usual),
                  show("server_3:series:3", ["two.jpg", "three.jpg"]), show("server_3:series:4", [None, None, None]))
        found = self.file(222)["shows"][LOKI]
        self.assertEqual({"server_3:series:3": {"2": {"1": "two.jpg", "2": "three.jpg", "3": "", "4": ""}},
                          "server_3:series:4": {"2": {"1": "", "2": "", "3": "", "4": ""}}}, found["otherwise"])
        self.assertEqual("two.jpg", extras.picture_name(found, "server_3:series:3", 2, 1))
        self.assertIsNone(extras.picture_name(found, "server_3:series:4", 2, 1))
        self.assertEqual("pilot.jpg", extras.picture_name(found, "server_1:series:not-in-the-list-yet", 2, 1))
        self.assertIsNone(extras.picture_name(found, "server_1:series:1", 3, 1))

    def test_only_pictures_of_the_episode_itself_and_only_from_tmdb(self):
        item = show("server_1:series:1", ["poster.jpg"] * 3 + ["real.jpg", None])
        item["episodes"][4]["stillUrl"] = "http://pictures.example:8080/images/0123.jpg"
        self.site(item)
        self.assertEqual({"pictures": {"2": {"4": "real.jpg"}}}, self.file(222)["shows"][LOKI])

    def test_seasons_that_another_upload_of_the_same_language_and_server_has(self):
        first, second = ["2021-06-09", "2021-06-16", "2021-06-23"], ["2023-10-05", "2023-10-12", "2023-10-19"]
        half = show("server_1:series:9022", [None] * 3, season=1, dates=first)
        both = show("server_1:series:6209", [None] * 3, season=1, dates=first)
        both["episodes"] += show("server_1:series:6209", [None] * 3, season=2, dates=second)["episodes"]
        hindi = show("server_1:series:427", [None] * 3, season=1, dates=first, language="hi")
        elsewhere = show("server_3:series:14253", [None] * 3, season=1, dates=first)
        counts = self.site(half, both, hindi, elsewhere)
        self.assertEqual({LOKI: {"seasons": {"server_1:series:9022": {"2": "server_1:series:6209"}}}}, self.file(222)["shows"])
        self.assertEqual((1, 0, 1), tuple(counts[key] for key in ("shows", "pictures", "entriesWithMoreSeasons")))

    def test_a_season_that_only_the_list_of_tmdb_proves(self):
        # The Chestnut Man on server 1: a season in each entry, without a date or a name.
        first, second = (show(f"server_1:series:{number}", [None] * 6, season=season) for number, season in ((951, 1), (17053, 2)))
        self.site(first, second)
        self.assertEqual({}, self.file(222)["shows"])
        listed = {LOKI: ListedShow("2026-12-25", False, {number: ListedSeason(6) for number in (1, 2)})}
        self.assertEqual(2, self.site(first, second, names=listed)["entriesWithMoreSeasons"])
        self.assertEqual({"server_1:series:951": {"2": "server_1:series:17053"}, "server_1:series:17053": {"1": "server_1:series:951"}},
                         self.file(222)["shows"][LOKI]["seasons"])

    def test_a_show_with_very_many_episodes_is_read_from_its_own_files(self):
        self.site(show("server_1:series:1", [f"{at}.jpg" for at in range(catalog.MAX_SHARD_RECORDS + 20)]))
        self.assertEqual(catalog.MAX_SHARD_RECORDS + 20, len(self.file(222)["shows"][LOKI]["pictures"]["2"]))

    def test_shows_without_an_id_or_a_picture_are_left_out(self):
        counts = self.site(show("server_1:series:1", ["one.jpg"], tmdb_id=None), show("server_1:series:2", [None]))
        self.assertEqual((0, 0), (counts["shows"], counts["pictures"]))

    def test_the_result_is_that_of_the_title_lists(self):
        weekly = ["2023-10-05", "2023-10-12", "2023-10-19"]
        shows = [show("server_1:series:1", ["a.jpg", "b.jpg", "c.jpg"], dates=weekly),
                 show("server_1:series:2", [None] * 3, dates=weekly),
                 show("server_2:series:3", ["b.jpg", "c.jpg"], dates=weekly[1:])]
        shared = SharedPictures()
        for item in shows:
            shared.add(item["contentId"], item["tmdbId"], item["episodes"])
        shared.share(shows)
        self.site(*shows)
        found = self.file(222)["shows"][LOKI]
        self.assertEqual([["a.jpg", "b.jpg", "c.jpg"]] * 2 + [["b.jpg", "c.jpg"]], [
            [extras.picture_name(found, item["contentId"], 2, at) for at in range(1, len(item["episodes"]) + 1)] for item in shows])

    def test_the_names_of_episodes_that_a_service_only_numbers(self):
        known = {LOKI: ListedShow("2026-12-25", False, {2: ListedSeason(3, {1: "Ouroboros", 2: "Breaking Brad", 3: "1893"})}),
                 "7": ListedShow("2026-12-25", False, {1: ListedSeason(1, {1: "Pilot"})})}
        without_episodes = {**show("server_2:series:8", [], tmdb_id="7"), "episodes": []}
        counts = self.site(show("server_1:series:1", ["one.jpg", None, None]), without_episodes, names=known)
        self.assertEqual({"pictures": {"2": {"1": "one.jpg"}}, "last": {"2": 3},
                          "names": {"2": {"1": "Ouroboros", "2": "Breaking Brad", "3": "1893"}}}, self.file(222)["shows"][LOKI])
        self.assertEqual({"7": {"names": {"1": {"1": "Pilot"}}, "last": {"1": 1}}},
                         json.loads(gzip.decompress((self.app / extras.DIRECTORY / "shows_007.json.gz").read_bytes()))["shows"])
        self.assertEqual((2, 1, 4), (counts["shows"], counts["pictures"], counts["names"]))
        cache = self.app.parent / DEFAULT_CACHE.name
        save(cache, {"7": known["7"]})
        self.assertEqual(0, extras.main(["publish", "--app-dir", str(self.app), "--episode-names", str(cache)]))
        self.assertEqual(1, json.loads((self.app / extras.DIRECTORY / "index.json").read_text())["nameCount"])

    def test_what_happens_in_the_episodes_stands_in_files_of_its_own(self):
        told = {1: "Loki slips through time.", 2: "Mobius looks for Brad.", 3: "A fair in Chicago."}
        known = {LOKI: ListedShow("2026-12-25", False, {2: ListedSeason(3, stories=told)}),
                 "7": ListedShow("2026-12-25", False, {1: ListedSeason(2, stories={1: "A light goes out.", 2: "A ferry runs aground."})}),
                 "8": ListedShow("2026-12-25", False, {1: ListedSeason(1, stories={1: "Nothing for children."})})}
        silent, own, general, adult = (show(f"server_{server}:series:{number}", names, season, tmdb_id) for server, number, names, season, tmdb_id in (
            (3, 1, [None] * 3, 2, LOKI), (1, 2, [None] * 3, 2, LOKI), (2, 3, [None] * 2, 1, "7"), (2, 4, [None], 1, "8")))
        for number, episode in enumerate(own["episodes"], 1):
            episode["overview"] = f"What the service says of {number}."
        general["overview"] = "A family in a harbour town."
        for episode in general["episodes"]:
            episode["overview"] = general["overview"]
        adult["adult"] = True

        def stories(number):
            return json.loads(gzip.decompress((self.app / extras.STORY_DIRECTORY / f"stories_{number:03}.json.gz").read_bytes()))["shows"]

        # A server that tells everything needs none, and what the show is about is no story of an episode.
        self.assertEqual(0, self.site(own, names=known)["stories"])
        self.assertFalse((self.app / extras.STORY_DIRECTORY).exists())
        counts = self.site(silent, own, general, adult, names=known)
        self.assertEqual((2, 5, 0), (counts["showsWithStories"], counts["stories"], counts["shows"]))
        self.assertEqual({LOKI: {"stories": {"2": {str(number): text for number, text in told.items()}}, "last": {"2": 3}}}, stories(84958 % 512))
        self.assertEqual({"1": "A light goes out.", "2": "A ferry runs aground."}, stories(7)["7"]["stories"]["1"])
        self.assertEqual({}, stories(8))
        # Where the site has no room for all, the best known shows have theirs.
        silent["popularity"], general["popularity"] = 5.0, 80.0
        with mock.patch.object(extras, "MAX_STORY_TEXT", 60):
            self.assertEqual((1, 2), tuple(self.site(silent, general, names=known)[key] for key in ("showsWithStories", "stories")))
        self.site(silent, own, general, adult, names=known)
        path = self.app / extras.STORY_DIRECTORY / "stories_007.json.gz"
        path.write_bytes(gzip.compress(json.dumps({"schemaVersion": 1, "file": 7, "shows": {}}).encode()))
        with self.assertRaises(extras.ExtrasError):
            extras.validate(self.app)

    def test_a_publish_without_the_feed_is_valid_and_a_damaged_one_is_not(self):
        self.site(show("server_1:series:1", ["one.jpg"]))
        path = self.app / extras.DIRECTORY / "shows_222.json.gz"
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaises(extras.ExtrasError):
            extras.validate(self.app)
        self.assertEqual(0, extras.main(["publish", "--app-dir", str(self.app)]))
        path.unlink()
        self.assertEqual(1, extras.main(["validate", "--app-dir", str(self.app)]))
        for left in (self.app / extras.DIRECTORY).iterdir():
            left.unlink()
        (self.app / extras.DIRECTORY).rmdir()
        self.assertEqual(0, extras.main(["validate", "--app-dir", str(self.app)]))


if __name__ == "__main__":
    unittest.main()
