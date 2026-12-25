"""A channel without a guide shows its own name as the programme, in the words viewers read on it."""
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from scripts import build_epg_streaming as runner
from scripts import provider_presentation as presentation
from tests.test_build_epg_streaming import _mapping_row
from tests.test_build_epg_streaming import _snapshot_mapping_bytes as _mapping_bytes

NOW = int(datetime(2026, 12, 25, 16, tzinfo=timezone.utc).timestamp())


def placeholder(name, shown, category, epg_id="Synthetic.Channel.local"):
    raw = _mapping_row(server_id="server_3", stream_id="1", channel_name=name, category_name=category,
                       epg_id=epg_id, source="dummy", epg_feed="DUMMY_CHANNELS")
    raw["action"] = "AUTO_DUMMY"
    row = runner.parse_mapping_csv(_mapping_bytes([raw]), {"server_3"})[0]
    return replace(row, display_name=shown)


def on_now(row):
    """What the finished guide says is on, as the build writes it."""
    with tempfile.TemporaryDirectory() as temporary:
        connection = runner.create_database(Path(temporary) / "guide.sqlite3")
        try:
            runner.insert_synthetic_guides(connection=connection, rows=[row], window_start=NOW,
                                           window_end=NOW + 86400, reference_epoch=NOW)
            return connection.execute("SELECT title FROM programmes WHERE start_epoch <= ? AND stop_epoch > ?",
                                      (NOW, NOW)).fetchone()[0]
        finally:
            connection.close()


class PlaceholderTitleTests(unittest.TestCase):
    def check(self, cases):
        for name, shown, category, title in cases:
            with self.subTest(name=name):
                row = placeholder(name, shown, category)
                self.assertEqual(on_now(row), title)
                self.assertEqual(runner.synthetic_programme_title(row, reference_epoch=NOW), title)

    def test_a_channel_is_called_what_its_viewers_read(self):
        self.check((
            ("PAK - GNN NEWS FHD", "GNN News", "|PK| PAKISTAN", "GNN News"),
            ("AR - NILE SPORT LQ", "Nile Sport", "|AR| EGYPT", "Nile Sport"),
            ("AR - BEIN SPORTS 3 4K", "beIN Sports 3 · 4K", "|AR| BEIN SPORTS", "beIN Sports 3"),
            ("------- Ντοκυμαντέρ -------", "— Ντοκυμαντέρ —", "|GR| Γενικά", "Ντοκυμαντέρ"),
            ("ENG - 24/7 FAST & FURIOUS", "24/7 Fast & Furious", "|EN| 24/7 ENGLISH", "Fast & Furious"),
            ("TR: BOSS Movies 1 HD", "Boss Movies 1", "TR | MOVIES", "Boss Movies 1"),
            ("PAKISTANI-AIMA BAIG HD", "Aima Baig", "PAKISTANI | SINGERS 24/7", "Aima Baig Songs"),
            ("PUNJABI-OLD SONGS HD", "Old Songs", "PUNJABI | SINGERS 24/7", "Old Songs"),
        ))

    def test_an_event_channel_without_an_event_is_only_its_name(self):
        self.check((
            ("BTN+ 30 HD (D)", "BTN+ 30", "|NA| USA BTN+ PPV", "BTN+ 30"),
            ("GB DAZN 17 (LIVE EVENT ONLY)", "DAZN 17 · UK", "UK | DAZN PPV", "DAZN 17"),
        ))

    def test_a_game_is_named_once_and_without_its_service(self):
        self.check((
            ("US (ESPN+ 477) | ESPN+: The Citadel vs. UNC Greensboro (The Citadel vs. UNC Greensboro) (2026-12-30 19:01:25)",
             "ESPN+ 477: The Citadel vs. UNC Greensboro", "|NA| USA ESPN+",
             "Next game: The Citadel vs. UNC Greensboro on Dec 30, 2026 7:01 PM EST"),
            ("US (ESPN+ 237) | Hockey: Red Wings vs. Sabres (Sabres Broadcast) (2026-12-28 18:30:00)",
             "ESPN+ 237: Hockey: Red Wings vs. Sabres (Sabres Broadcast)", "|NA| USA ESPN+",
             "Next game: Hockey: Red Wings vs. Sabres (Sabres Broadcast) on Dec 28, 2026 6:30 PM EST"),
            ("US (ESPN+ 003) | Villanova vs Creighton", "ESPN+ 003: Villanova vs Creighton", "|NA| USA ESPN+",
             "Villanova vs Creighton"),
        ))

    def test_the_words_of_the_event_count_when_the_shown_name_says_something_else(self):
        # An event is read from the name of this hour, never from a shown name that lacks or adds a word.
        self.check((
            ("US (ESPN+ 003) | Villanova vs Creighton (2026-12-28 18:30:00)", "ESPN+ 003: Drake vs Bradley",
             "|NA| USA ESPN+", "Next game: Villanova vs Creighton on Dec 28, 2026 6:30 PM EST"),
        ))

    def test_a_heading_between_event_channels_reads_like_every_heading(self):
        self.check((
            ("###### PPV LIVE EVENTS ######", "— PPV Live Events —", "|NA| PPV LIVE EVENT", presentation.BRAND_TITLE),
        ))


if __name__ == "__main__":
    unittest.main()
