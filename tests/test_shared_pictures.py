import hashlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from shared_pictures import EPISODE_PICTURE, SharedPictures, share_artwork

TMDB = "https://image.tmdb.org/t/p/"
CUT_OUT = TMDB + "w600_and_h900_bestv2/"
WEEKLY = ["2023-10-05", "2023-10-12", "2023-10-19", "2023-10-26", "2023-11-02", "2023-11-09"]


def own_copy(name):
    """The address under which server 1 keeps its copy of one of TMDB's pictures."""
    return f"http://pictures.example:8080/images/{hashlib.md5(name.encode()).hexdigest()}.jpg"


def season(number, pictures, dates=None, names=None, show="Show"):
    dates = dates or [None] * len(pictures)
    names = names or [None] * len(pictures)
    return [{"id": f"{number}{at}", "seasonNumber": number, "episodeNumber": at, "airDate": day, "stillUrl": picture,
             "title": f"{show} - S{number:02}E{at:02}" + (f" - {name}" if name else "")}
            for at, (picture, day, name) in enumerate(zip(pictures, dates, names), 1)]


def entry(content_id, episodes, tmdb_id="84958"):
    return {"contentId": content_id, "tmdbId": tmdb_id, "episodes": episodes}


def share(*items, shared=None):
    shared = shared or SharedPictures()
    for item in items:
        shared.add(item["contentId"], item["tmdbId"], item["episodes"])
    counts = shared.share(items)
    return [[episode["stillUrl"] for episode in item["episodes"]] for item in items], counts


class SharedPicturesTests(unittest.TestCase):
    def test_loki_of_server_1_has_one_picture_for_each_episode_in_every_language(self):
        # As published on 25 December 2026. The owner saw season 2 without a picture: server 1 names
        # its own copies there, and only the lists of servers 2 and 3 name the originals.
        names = ["d4S2xNIEb0DNUxi3L6p1SDxNiLR", "wFbZaHRtG7xLgUJINdX2t8LHzTU", "bz0G1oeaNy0N9iBTUImfiQYFRez"]
        other = "cNyNfCWMdLpTXquuGzUvZwhBaVJ"
        copies = [own_copy(name) for name in names]
        hindi = entry("server_1:series:427", season(2, copies, WEEKLY[:3]))
        english = entry("server_1:series:6209", season(2, copies, WEEKLY[:3]))
        turkish = entry("server_1:series:6554", season(2, [copies[0], own_copy(other), own_copy("unknown")], WEEKLY[:3]))
        polish = entry("server_3:series:14253", season(2, [f"{TMDB}w185/{name}.jpg" for name in names], WEEKLY[:3]))
        pictures, counts = share(hindi, english, turkish, polish)
        self.assertEqual(pictures, [[f"{EPISODE_PICTURE}{name}.jpg" for name in names]] * 4)
        self.assertEqual(counts, {"episodes": 12, "filled": 0, "original": 10, "shared": 2})

    def test_a_tall_cut_out_becomes_the_whole_picture(self):
        pictures, _ = share(entry("server_1:series:1", season(1, [CUT_OUT + "gxh0k3aADsYkt9tgkfm2kGn2qQj.jpg"]), None))
        self.assertEqual(pictures, [[EPISODE_PICTURE + "gxh0k3aADsYkt9tgkfm2kGn2qQj.jpg"]])

    def test_a_language_without_pictures_gets_those_of_another(self):
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(6)], WEEKLY))
        # The dates of another country, a day later, and two episodes not on this server yet.
        bare = entry("server_1:series:2", season(1, [None] * 4, ["2023-10-06", "2023-10-13", "2023-10-20", "2023-10-27"]))
        pictures, counts = share(full, bare)
        self.assertEqual(pictures[1], pictures[0][:4])
        self.assertEqual(counts["filled"], 4)

    def test_the_picture_most_entries_have_wins_and_tmdb_before_a_servers_own(self):
        a, b, c = (entry(f"server_1:series:{at}", season(1, [picture] * 1 + [None] * 5, WEEKLY))
                   for at, picture in enumerate(["http://x.example/1.jpg", "http://x.example/1.jpg", f"{TMDB}w185/t.jpg"]))
        self.assertEqual([row[0] for row in share(a, b, c)[0]], [EPISODE_PICTURE + "t.jpg"] * 3)
        d, e, f = (entry(f"server_1:series:{at}", season(1, [f"{TMDB}w185/{name}.jpg"] + [None] * 5, WEEKLY))
                   for at, name in enumerate("zss"))
        self.assertEqual([row[0] for row in share(d, e, f)[0]], [EPISODE_PICTURE + "s.jpg"] * 3)

    def test_an_entry_that_numbers_the_season_differently_keeps_its_own(self):
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(6)], WEEKLY))
        # The double first episode is one here, so every later number means the next episode.
        shifted = entry("server_1:series:2", season(1, [None] * 5, WEEKLY[1:]))
        self.assertEqual(share(full, shifted)[0][1], [None] * 5)

    def test_names_tell_the_numbering_where_dates_cannot(self):
        released = ["2024-01-05"] * 4  # All on one day.
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(4)], released,
                                                 ["Pilot", "The Fall", "Home", "Chapter 9"]))
        same = entry("server_1:series:2", season(1, [None] * 3, names=["pilot", None, "HOME!"]))
        moved = entry("server_1:series:3", season(1, [None] * 3, released[:3], ["The Fall", "Home", "Chapter 9"]))
        pictures, _ = share(full, same, moved)
        self.assertEqual(pictures[1], pictures[0][:3])
        self.assertEqual(pictures[2], [None] * 3)

    def test_without_dates_and_names_only_the_same_episodes_are_the_same_season(self):
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(4)], ["2024-01-01"] * 4))
        alike = entry("server_1:series:2", season(1, [None] * 4, names=[f"Episode {at}" for at in range(1, 5)]))
        longer = entry("server_1:series:3", season(1, [None] * 5))
        pictures, _ = share(full, alike, longer)
        self.assertEqual(pictures[1], pictures[0])
        self.assertEqual(pictures[2], [None] * 5)

    def test_in_a_daily_show_the_next_day_is_the_next_episode(self):
        days = [f"2024-03-{day:02}" for day in range(4, 9)]
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(5)], days))
        shifted = entry("server_1:series:2", season(1, [None] * 4, days[1:]))
        same = entry("server_1:series:3", season(1, [None] * 4, days[:4]))
        pictures, _ = share(full, shifted, same)
        self.assertEqual(pictures[1], [None] * 4)
        self.assertEqual(pictures[2], pictures[0][:4])

    def test_an_episode_with_another_date_keeps_its_own_picture(self):
        dates = [f"2023-{month:02}-05" for month in range(2, 13)]
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(11)], dates))
        special = entry("server_1:series:2", season(1, [None] * 10 + [f"{TMDB}w300/special.jpg"], dates[:10] + ["2024-05-05"]))
        pictures, _ = share(full, special)
        self.assertEqual(pictures[1], pictures[0][:10] + [EPISODE_PICTURE + "special.jpg"])

    def test_a_remake_under_the_same_id_shares_nothing(self):
        old = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(3)], ["2018-11-02"] * 3))
        new = entry("server_1:series:2", season(1, [None] * 3, ["2020-05-12"] * 3))
        self.assertEqual(share(old, new)[0][1], [None] * 3)

    def test_the_shows_poster_on_every_episode_is_never_passed_on(self):
        poster = "https://artworks.thetvdb.com/banners/posters/74897-5.jpg"
        posters = entry("server_2:series:1", season(1, [poster] * 6, WEEKLY))
        bare = entry("server_2:series:2", season(1, [None] * 6, WEEKLY))
        self.assertEqual(share(posters, bare)[0], [[poster] * 6, [None] * 6])
        real = entry("server_3:series:3", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(6)], WEEKLY))
        posters["episodes"], bare["episodes"] = season(1, [poster] * 6, WEEKLY), season(1, [None] * 6, WEEKLY)
        pictures, _ = share(posters, bare, real)
        self.assertEqual(pictures[0], pictures[2])
        self.assertEqual(pictures[1], pictures[2])

    def test_a_picture_on_a_servers_own_machine_stays_with_the_entries_that_name_it(self):
        copies = [own_copy(f"nobody names the original {at}") for at in range(6)]
        poster = EPISODE_PICTURE + "poster.jpg"
        named = entry("server_1:series:1", season(1, copies, WEEKLY))
        bare = entry("server_1:series:2", season(1, [None] * 6, WEEKLY))
        elsewhere = entry("server_3:series:3", season(1, [poster] * 6, WEEKLY))
        self.assertEqual(share(named, bare, elsewhere)[0], [copies, [None] * 6, [poster] * 6])

    def test_shows_without_the_same_id_share_nothing(self):
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(6)], WEEKLY))
        for other in (None, "7"):
            with self.subTest(other):
                bare = entry("server_1:series:2", season(1, [None] * 6, WEEKLY), other)
                self.assertEqual(share(full, bare)[0][1], [None] * 6)

    def test_an_id_that_was_corrected_later_counts(self):
        shared = SharedPictures()
        rows = season(1, [None] * 6, WEEKLY)
        full = entry("server_1:series:1", season(1, [f"{TMDB}w300/{at}.jpg" for at in range(6)], WEEKLY))
        shared.add("server_1:series:1", "84958", full["episodes"])
        shared.add("server_1:series:2", "84958", rows)
        wrong = entry("server_1:series:2", rows, None)
        self.assertEqual(share(full, wrong, shared=shared)[0][1], [None] * 6)

    def test_the_rows_of_the_providers_cache_stay_as_they_are(self):
        rows = season(1, [CUT_OUT + "a.jpg"])
        share(entry("server_1:series:1", rows))
        self.assertEqual(rows[0]["stillUrl"], CUT_OUT + "a.jpg")

    def test_every_entry_of_a_title_has_its_most_common_poster_and_background(self):
        def movie(poster, backdrop, tmdb_id="7"):
            return {"tmdbId": tmdb_id, "artwork": {"posterUrl": poster, "backdropUrl": backdrop}}
        a, b, own = f"{TMDB}w500/a.jpg", f"{TMDB}w500/b.jpg", "http://x.example/own.jpg"
        items = [movie(a, None), movie(b, None), movie(b, b), movie(own, own), movie(None, None), movie(a, None, "8"), movie(own, None, None)]
        before = items[0]["artwork"]
        self.assertEqual(share_artwork(items), 7)
        self.assertEqual([item["artwork"]["posterUrl"] for item in items], [b] * 5 + [a, own])
        self.assertEqual([item["artwork"]["backdropUrl"] for item in items], [b] * 5 + [None, None])
        self.assertEqual(before, {"posterUrl": a, "backdropUrl": None})


if __name__ == "__main__":
    unittest.main()
