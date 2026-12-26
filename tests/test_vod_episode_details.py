from __future__ import annotations

from contextlib import redirect_stdout
from datetime import date, timedelta
import io
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_skytvplayer_catalog as app
import episode_names
from episode_names import ListedSeason, ListedShow
import vod_episode_details as details
from vod_series import normalize_episodes

ENGLISH = "The rest of the family looks for the man with the notebook."


def ordinal(day: str) -> int:
    return date.fromisoformat(day).toordinal()


def season(first: str, count: int, every: int = 7, names: dict[int, str] | None = None) -> ListedSeason:
    return ListedSeason(count, names or {}, {number: ordinal(first) + every * (number - 1) for number in range(1, count + 1)})


def show(**seasons: ListedSeason) -> ListedShow:
    return ListedShow("2026-12-26", False, {int(name[1:]): listed for name, listed in seasons.items()})


def files(title: str, number: int, episodes: range, first: str | None = None, *, every: int = 7, names: dict[int, str] | None = None,
          overview: str | None = None) -> list[dict]:
    """The files of a season, dated from ``first`` on, or without any details."""
    result = []
    for place, episode in enumerate(episodes):
        name = (names or {}).get(episode)
        day = (date.fromisoformat(first) + timedelta(every * place)).isoformat() if first else None
        result.append({
            "id": str(number * 1000 + episode), "seasonNumber": number, "episodeNumber": episode,
            "title": f"{title} - S{number:02}E{episode:02}" + (f" - {name}" if name else ""), "containerExtension": "mkv",
            "addedAt": None, "airDate": day, "overview": overview if first else None, "durationSeconds": 1400,
            "stillUrl": f"https://image.tmdb.org/t/p/w500/{title[:3]}{number}{episode}.jpg" if first else None})
    return result


class EpisodeDetailsTests(unittest.TestCase):
    def cleaned(self, rows, listed) -> set[tuple[int, int]]:
        """The episodes that lose their details; every other file has to stay as it is."""
        result = details.own(rows, listed)
        changed = set()
        for before, after in zip(rows, result, strict=True):
            if before == after:
                continue
            self.assertEqual({key: before[key] for key in ("id", "seasonNumber", "episodeNumber", "durationSeconds")},
                             {key: after[key] for key in ("id", "seasonNumber", "episodeNumber", "durationSeconds")})
            self.assertEqual((None, None, None), (after["airDate"], after["overview"], after["stillUrl"]))
            self.assertRegex(after["title"], r" - S\d\dE\d\d\Z")
            changed.add((before["seasonNumber"], before["episodeNumber"]))
        self.assertEqual(result, normalize_episodes({"episodes": result}))  # a publish reads them again
        if not changed:
            self.assertIs(rows, result)
        return changed

    def test_the_first_files_of_a_longer_season_are_a_shorter_namesakes(self):
        """Server 1: the anime "Death Note" of 2006, and the drama of 2015 with eleven episodes."""
        listed = show(s1=season("2006-10-04", 37, names={1: "Rebirth", 2: "Confrontation"}))
        rows = files("Death Note", 1, range(1, 12), "2015-07-05", names={1: "Death Note", 2: "Suspect and Pursuit"},
                     overview=ENGLISH) + files("Death Note", 1, range(12, 38))
        self.assertEqual({(1, number) for number in range(1, 12)}, self.cleaned(rows, listed))
        # Without a text, too ("The Good Wife" with the Japanese one of 2019).
        rows = files("The Good Wife", 1, range(1, 11), "2019-01-13") + files("The Good Wife", 1, range(11, 24))
        self.assertEqual(10, len(self.cleaned(rows, show(s1=season("2009-09-22", 23)))))

    def test_no_episode_is_older_than_its_show(self):
        """Server 2: the Indian "The Family Man" of 2019, and the American one of 1990."""
        listed = show(s1=season("2019-09-20", 10, 0), s2=season("2021-06-04", 9, 0), s3=season("2025-11-21", 7, 0))
        rows = (files("The Family Man", 1, range(1, 11), "1990-09-11", names={1: "Pilot"}, overview=ENGLISH)
                + files("The Family Man", 2, range(1, 10)) + files("The Family Man", 3, range(1, 8)))
        self.assertEqual({(1, number) for number in range(1, 11)}, self.cleaned(rows, listed))

    def test_the_first_day_of_a_show_on_all_files_is_another_shows(self):
        """Server 2 writes a show's first day or year, and its text, on the files of every season."""
        listed = show(s1=season("2018-09-14", 9, 0), s2=season("2019-02-15", 9, 0), s3=season("2024-07-26", 9, 0))
        rows = [row for number in (1, 2, 3)
                for row in files("The Dragon Prince", number, range(1, 10), "2024-01-01", every=0, overview=ENGLISH)]
        self.assertEqual(27, len(self.cleaned(rows, listed)))  # the third season began in that year, too
        own = [row for number in (1, 2, 3)
               for row in files("The Dragon Prince", number, range(1, 10), "2018-01-01", every=0, overview=ENGLISH)]
        self.assertEqual(set(), self.cleaned(own, listed))
        # "Street Food: Asia" has one season; no show begins on New Year's Day with nine episodes by chance.
        rows = files("Street Food Asia", 1, range(1, 10), "2022-01-01", every=0)
        self.assertEqual(9, len(self.cleaned(rows, show(s1=season("2019-04-26", 9, 0)))))

    def test_an_english_list_gives_the_first_day_anywhere(self):
        """Server 1: "Leverage" with the Korean one, which has more episodes than the first season."""
        listed = show(s1=season("2008-12-07", 13), s2=season("2009-07-15", 15))
        rows = files("Leverage", 1, range(1, 14), "2019-10-13", overview=ENGLISH) + files("Leverage", 2, range(1, 16))
        self.assertEqual({(1, number) for number in range(1, 14)}, self.cleaned(rows, listed))

    def test_the_day_of_another_country_is_no_proof(self):
        """Server 3: "Deep Water" with the days on which France saw it."""
        listed = show(s1=season("2019-08-14", 6))
        for text in (None, "La vie de trois femmes, au bord du lac, et le secret de leurs enfants."):
            rows = files("FR - Mystère en eaux troubles", 1, range(1, 7), "2021-12-24", every=0, overview=text)
            self.assertEqual(set(), self.cleaned(rows, listed))

    def test_a_single_odd_day_in_a_show_that_fits_is_no_proof(self):
        """A typing mistake in SpongeBob, and the pilot of 1986 that The Greatest American Hero never showed."""
        listed = show(s1=season("1999-05-01", 41), s4=season("2005-05-06", 38), s5=season("2007-02-19", 20))
        rows = (files("FR - Bob l'éponge", 1, range(1, 42), "1999-05-01") + files("FR - Bob l'éponge", 4, range(1, 38), "2005-05-06")
                + files("FR - Bob l'éponge", 4, range(38, 39), "2002-09-29") + files("FR - Bob l'éponge", 5, range(1, 21), "2007-02-19"))
        self.assertEqual(set(), self.cleaned(rows, listed))
        listed = show(s1=season("1981-03-18", 8), s2=season("1981-11-04", 22), s3=season("1982-10-29", 13))
        rows = (files("Hero", 1, range(1, 9), "1981-03-18") + files("Hero", 2, range(1, 23), "1981-11-04")
                + files("Hero", 3, range(1, 14), "1982-10-29") + files("Hero", 3, range(14, 15), "1986-02-13", overview=ENGLISH))
        self.assertEqual(set(), self.cleaned(rows, listed))

    def test_the_seasons_may_be_counted_in_another_way(self):
        """Server 3: the second season of "Sapphire & Steel" has the days of TMDB's third."""
        listed = show(s1=season("1979-07-10", 6), s2=season("1979-08-01", 6), s3=season("1982-01-06", 6))
        rows = files("Sapphire & Steel", 1, range(1, 7), "1979-07-10") + files("Sapphire & Steel", 2, range(1, 7), "1982-01-06")
        self.assertEqual(set(), self.cleaned(rows, listed))

    def test_the_name_of_an_episode_outweighs_its_day(self):
        """Server 1: the second season of "Laakhon Mein Ek" is of 2019, but TMDB dates it 2022."""
        names = {1: "The Village", 2: "The Camp", 3: "The Eyes", 4: "The Files"}
        listed = show(s1=season("2017-10-13", 6, 0), s2=season("2022-04-12", 4, 0, names))
        rows = (files("Laakhon Mein Ek", 1, range(1, 7), "2017-10-13", every=0)
                + files("Laakhon Mein Ek", 2, range(1, 5), "2019-04-12", every=0, names=names, overview=ENGLISH))
        self.assertEqual(set(), self.cleaned(rows, listed))

    def test_a_show_with_other_numbers_may_be_the_wrong_one(self):
        """The files say then which show it is (see vod_show_episodes)."""
        rows = files("Your Honor", 1, range(1, 7), "2015-04-02", overview=ENGLISH)
        self.assertEqual(set(), self.cleaned(rows, show(s1=season("2020-06-16", 12), s2=season("2021-11-19", 10))))
        # A season with twice as many files does not follow TMDB's count.
        rows = files("The Experience", 1, range(1, 5), "2005-06-05") + files("The Experience", 1, range(5, 24))
        self.assertEqual(set(), self.cleaned(rows, show(s1=season("2016-04-10", 13), s2=season("2017-11-05", 14))))

    def test_nothing_is_done_without_a_list_or_days(self):
        rows = files("Show", 1, range(1, 7), "1990-01-01")
        self.assertIs(rows, details.own(rows, None))
        self.assertIs(rows, details.own(rows, show(s1=ListedSeason(6))))
        self.assertIs(rows, details.own(rows, show()))

    def test_the_build_reads_the_collected_lists(self):
        listed = show(s1=season("2019-09-20", 3, 0))
        wrong = files("The Family Man", 1, range(1, 4), "1990-09-11", overview=ENGLISH)
        right = files("The Family Man", 1, range(1, 4), "2019-09-20", every=0)
        episodes = {"7": wrong, "8": right, "9": wrong}
        with redirect_stdout(io.StringIO()) as said:
            app._drop_strange_details([("server_2", {}, None)], [(episodes, {})],
                                      {"server_2:series:7": "93352", "server_2:series:8": "93352", "server_2:series:9": None},
                                      {"93352": listed})
            self.assertEqual([None, None, None], [row["airDate"] for row in episodes["7"]])
            self.assertIs(right, episodes["8"])
            self.assertIs(wrong, episodes["9"])  # nobody knows which show it is
            self.assertEqual("1990-09-11", wrong[0]["airDate"])
            self.assertIn("3 episodes of 1 shows", said.getvalue())
            episodes["7"] = wrong
            app._drop_strange_details([("server_2", {}, None)], [(episodes, {})], {"server_2:series:7": "93352"}, {})
            self.assertIs(wrong, episodes["7"])

    def test_the_last_day_of_a_running_show_comes_from_its_list(self):
        weekly = show(s1=season("2026-11-10", 10), s2=ListedSeason(3))  # to 12 January, and three without a day
        self.assertEqual("2026-12-22", weekly.last_shown("2026-12-26"))
        self.assertEqual("2026-12-29", weekly.last_shown("2026-12-29"))  # the same list knows the next one, too
        self.assertIsNone(weekly.last_shown("2026-11-09"))
        self.assertIsNone(show(s1=ListedSeason(3)).last_shown("2026-12-26"))

        def item(tmdb_id: str | None, last: str | None, first: str | None, *, added: str | None = None,
                 changed: str | None = "2026-12-20T08:00:00Z") -> dict:
            return {"tmdbId": tmdb_id, "lastAirDate": last, "releaseDate": first,
                    "latestEpisodeAddedAt": added, "providerLastModified": changed}

        series = [item("1", "2026-10-22", "2005-05-30"),  # TMDB was asked two months ago
                  item("2", "2026-12-24", "1999-01-01"),  # and here after the list was read
                  item("3", None, "2026-12-25"),          # before it began
                  item("4", None, "2027-03-01"),          # it has not begun yet
                  item("5", None, "2026"),                # only the year is known
                  item("6", "2020-05-01", "2016-01-01"),  # without a list
                  item(None, None, "2026-12-01"),         # nobody knows which show it is
                  # The server has nothing new of these, whatever it changed in them.
                  item("1", "2026-10-22", "2005-05-30", added="2023-03-01T08:00:00Z"),
                  item("1", "2026-10-22", "2005-05-30", changed=None)]
        listed = {"1": "2026-12-10", "2": "2026-12-17", "3": None, "4": None}
        self.assertEqual(2, app._renew_last_days(series, listed, "2026-12-26"))
        self.assertEqual(["2026-12-10", "2026-12-24", "2026-12-25", None, None, "2020-05-01", None, "2026-10-22", "2026-10-22"],
                         [one["lastAirDate"] for one in series])

    def test_the_title_build_has_the_lists_before_it_begins(self):
        steps = (ROOT / ".github/workflows/vod.yml").read_text().split("\n      - name: ")
        names = [step.split("\n", 1)[0] for step in steps]
        self.assertEqual(1, names.count("Restore the names of episodes"))
        build = next(step for step in steps if step.startswith("Build SKYTVPlayer movie and TV home database"))
        self.assertLess(names.index("Restore the names of episodes"), steps.index(build))
        self.assertIn(f"--episode-lists {episode_names.DEFAULT_CACHE}\n", build)


if __name__ == "__main__":
    unittest.main()
