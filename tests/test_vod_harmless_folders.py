import gzip
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import vod_harmless_folders as harmless


def item(title, adult, match):
    return {"title": title, "originalTitle": None, "overview": None, "adult": adult, "metadataMatch": match}


def folder(looked_up, adults=0, *unknown, name="Pakistani Dramas"):
    """A folder with so many looked-up titles, some of them for adults, and the names of unknown ones."""
    rows = [item(f"Drama {number}", number < adults, "matched_id") for number in range(looked_up)]
    return [{**row, "category": {"id": "7", "name": name}}
            for row in rows + [item(title, None, "unavailable") for title in unknown]]


def channel(name, *languages, **facts):
    return {"displayName": name, "languages": list(languages), "contentRating": "general", "channelRole": "linear",
            "guideMode": "epgshare", **facts}


NO_GUIDE = {"guideMode": "synthetic"}
CHANNELS = harmless.tv_channels([[
    channel("GEO TV · Pakistan", "ur"), channel("SUN TV", "ta"), channel("Sky Crime", "en"), channel("ROMANCE", "en"),
    channel("Pakistan TV", "ur"), channel("Tamil TV", "ta"), channel("RED PASSION", contentRating="adult"),
    channel("AAN TV", "ur", **NO_GUIDE), channel("ROOH E ISHQ", "ur", **NO_GUIDE), channel("SEVEN", "en", channelRole="ppv"),
    channel("MUN TV", "ur", logoProvenance={"match": "exact_registry_channel"}, **NO_GUIDE),
], [channel("AAN HD", "ur", **NO_GUIDE), channel("Red Passion", "en")]])


class HarmlessFolderTests(unittest.TestCase):
    def test_twenty_titles_that_were_looked_up_vouch_for_the_others(self):
        rows = folder(20, 0, "Khuda Aur Muhabbat")
        self.assertEqual(harmless.settle(rows), 1)
        self.assertIs(rows[-1]["adult"], False)
        self.assertEqual(harmless.settle(folder(200, 1, "Khuda Aur Muhabbat")), 1)
        # One adult title too many, or no folder at all: nothing is known.
        self.assertEqual(harmless.settle(folder(199, 1, "Khuda Aur Muhabbat")), 0)
        self.assertEqual(harmless.settle(folder(400, 0, "STAGE DANCE CLIP", name=None)), 0)

    def test_five_are_enough_where_nothing_at_all_raises_a_doubt(self):
        self.assertEqual(harmless.settle(folder(5, 0, "Khuda Aur Muhabbat")), 1)
        self.assertEqual(harmless.settle(folder(4, 0, "Khuda Aur Muhabbat")), 0)
        self.assertEqual(harmless.settle(folder(19, 1, "Khuda Aur Muhabbat")), 0)
        self.assertEqual(harmless.settle(folder(19, 0, "Khuda Aur Muhabbat", "Crime Of Desire")), 0)
        self.assertEqual(harmless.settle(folder(19, 0, "Khuda Aur Muhabbat", name="ULLU")), 0)

    def test_a_provider_that_calls_everything_harmless_does_not_make_a_folder_clean(self):
        rows = folder(0, 0, "Unknown Film") + [{**row, "adult": False, "metadataMatch": "unavailable"} for row in folder(50)]
        self.assertEqual(harmless.settle(rows), 0)
        # What it calls adult counts against the folder, looked up or not.
        rows = folder(30, 0, "Unknown Film") + [{**folder(1)[0], "adult": True, "metadataMatch": "unavailable"}]
        self.assertEqual(harmless.settle(rows), 0)

    def test_a_doubtful_name_stays_unknown_in_a_clean_folder(self):
        names = ["Nympho The Lust Story", "Sex!fy", "Student Seduction (2023)", "Night Tales +18", "Xxxxx", "Hot Roommate",
                 "Crime Of Desire", "Bed Stories", "PL - SEKS - HISTORIA", "Contes érotiques", "Эротика", "Manchalo Ki Masti",
                 "KINK - Kiss Ishq N Konnections"]
        fine = ["Essex County", "Hotel Paradise", "Photograph", "Desiree", "Class of 1880", "Bedeni", "Mastic", "Avenue 5",
                "Ghar Jamai", "Kinkaku"]
        rows = folder(20, 0, *names, *fine)
        self.assertEqual(harmless.settle(rows), len(fine))
        self.assertEqual([row["title"] for row in rows if row["adult"] is None], names)
        rows = folder(20, 0, "Night Tales", "Cooking Show")
        rows[-2]["overview"], rows[-1]["overview"] = "An erotic anthology.", "Hot dishes for cold days."
        self.assertEqual(harmless.settle(rows), 1)
        self.assertIsNone(rows[-2]["adult"])

    def vouch(self, *names, titles=("Khaani",), looked_up=0, adults=0):
        """The folders among these that vouch for an unknown title."""
        return [name for name in names if harmless.settle(folder(looked_up, adults, *titles, name=name), CHANNELS)]

    def test_a_folder_named_after_a_tv_channel_vouches_for_its_shows(self):
        names = ["GEO TV", "SUN TAMIL", "ENGLISH | (Sky Crime)", "AAN TV", "MUN TV"]
        self.assertEqual(self.vouch(*names), names)
        self.assertEqual(harmless.settle(folder(0, 0, "Khaani", name="GEO TV")), 0)  # without the live lists

    def test_other_names_say_nothing(self):
        self.assertEqual(self.vouch(
            "SUN HINDI",  # Sun TV is Tamil
            "GEO KAHANI", "Red Passion",  # another channel, and one that a second list counts as adult
            "Romance", "PAKISTAN", "PAKISTAN | 4K", "TAMIL",  # a kind of film, a country and a language
            "ROOH E ISHQ",  # a provider's own channel with one series: no guide, no register, no second list
            "SEVEN",  # a place for events
            "ULLU", "PAKISTAN | STAGE DRAMA"), [])

    def test_a_folder_of_sport_religion_children_or_awards_vouches(self):
        names = ["FIFA WORLD CUP | QATAR REPLAY", "CRICKET | MOVIES & EVENTS", "QURAN MAJEED", "AWARDS SHOW",
                 "Fitness and Health", "ENGLISH | Great courses collection", "VOD - NIÑOS y FAMILIA [ES]",
                 "2026 رمضانك تونسي جزائري", "رمضان أطفال 2026", "مسلسلات دينية"]
        self.assertEqual(self.vouch(*names), names)
        self.assertEqual(self.vouch("Hot Sports", "Adult Cartoons", "Transport", "Award-winning erotic films"), [])

    def test_one_doubtful_or_adult_title_in_twenty_is_too_many(self):
        fine = [f"Drama {number}" for number in range(18)]
        self.assertEqual(self.vouch("GEO TV", titles=[*fine, "Khaani", "Crime Of Desire"]), ["GEO TV"])
        self.assertEqual(self.vouch("GEO TV", titles=[*fine, "Crime Of Desire"]), [])
        self.assertEqual(self.vouch("GEO TV", looked_up=56, adults=1), ["GEO TV"])
        self.assertEqual(self.vouch("GEO TV", looked_up=19, adults=1), [])

    def test_the_live_lists_are_read_as_they_are_published(self):
        with tempfile.TemporaryDirectory() as folder_name:
            lists = Path(folder_name)
            (lists / "server_1_metadata.json.gz").write_bytes(gzip.compress(json.dumps(
                {"streamMetadata": {"5": channel("GEO TV · Pakistan", "ur"), "6": {"channelName": "SUN TV"}}}).encode()))
            (lists / "server_2_metadata.json.gz").write_bytes(b"<html>404</html>")
            output, warnings = StringIO(), StringIO()
            with redirect_stdout(output), redirect_stderr(warnings):
                self.assertEqual(harmless.read_channels(lists), {("geo",): frozenset({"ur"})})
                self.assertEqual(harmless.read_channels(lists / "missing"), {})
        self.assertIn("1 TV channels", output.getvalue())
        self.assertIn("server_2_metadata.json.gz could not be read (BadGzipFile)", warnings.getvalue())
        self.assertEqual(harmless.read_channels(None), {})


if __name__ == "__main__":
    unittest.main()
