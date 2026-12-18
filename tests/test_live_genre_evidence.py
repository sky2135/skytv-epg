"""Unknown live genres: provider group words, exact-schedule programmes, other servers."""
import csv
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_epg_streaming as builder  # noqa: E402
import live_genre_evidence as genres  # noqa: E402

NOW = 1_800_000_000
HOUR = 3600


def _csv(rows: list[dict[str, str]]) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=builder.SHEET_COLUMNS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode("utf-8")


def _row(server_id: str, stream_id: str, name: str, epg_id: str, category: str = "ALBANIA", **extra: str) -> dict[str, str]:
    row = {
        "server_id": server_id, "stream_id": stream_id, "enabled": "TRUE",
        "channel_name": name, "category_id": "1", "category_name": category,
        "action": "APPROVED", "source": "epgshare01", "epg_feed": "ALL_SOURCES1",
        "epg_id": epg_id,
    }
    row.update(extra)
    return row


def _schedule(connection, epg_id: str, categories: list[list[str]], *, hours: int = 2) -> None:
    for index, values in enumerate(categories):
        start = NOW + index * hours * HOUR
        connection.execute(
            "INSERT INTO programmes VALUES (?, ?, ?, ?, ?, '', '', ?, 1, '{}')",
            ("epgshare01", epg_id, start, start + hours * HOUR, f"Show {index}", json.dumps(values)),
        )
    connection.commit()


class ProviderCategoryTests(unittest.TestCase):
    def test_foreign_and_league_group_words_name_one_genre(self):
        cases = {
            "|EU| FRANCE ENFANTS": "kids", "|NL| KINDEREN": "kids", "|PT| CRIANÇAS": "kids",
            "|GR| Παιδικά": "kids", "|AS| TURKEY | COCUK": "kids",
            "|ES| DEPORTES": "sports", "|NA| HOCKEY LEAGUE": "sports", "EPL | LIVE ONLY": "sports",
            "LIVE | F1 / MotoGP / DIRTVision": "sports", "|ES| REPETICIÓN DE FÚTBOL": "sports",
            "|EU| FRANCE DOCUMENTAIRE": "documentary", "|PL| DOKUMENTALNE": "documentary",
            "|EU| FRANCE MUSIQUE": "music", "|ES| M.PELICULAS": "movies", "|PL| FILMOWE": "movies",
            "|EU| LE MEILLEUR DES FILMS": "movies", "|PL| INFORMACJE": "news",
        }
        for category, expected in cases.items():
            with self.subTest(category=category):
                self.assertEqual(genres.provider_category_genre(category), expected)

    def test_generic_ambiguous_and_market_labels_name_nothing(self):
        for category in ("|PL| MUZYKA | DZIECI", "|IT| GENERALE", "|DE| UNTERHALTUNG", "US : 24X7",
                         "EUROPE | POLAND", "|AR| SHAHID. VIP", "", None):
            with self.subTest(category=category):
                self.assertEqual(genres.provider_category_genre(category), "")


class ProgrammeCategoryTests(unittest.TestCase):
    def test_single_programme_rules(self):
        self.assertEqual(genres.programme_genre(["Children", "Animated"]), "kids")
        # Form words are not audience evidence: adult animation uses them too.
        self.assertEqual(genres.programme_genre(["Animated"]), "")
        self.assertEqual(genres.programme_genre(["Animated", "Comedy"]), "entertainment")
        self.assertEqual(genres.programme_genre(["Movie", "Comedy", "Romance"]), "movies")
        self.assertEqual(genres.programme_genre(["News", "Documentary"]), "")
        self.assertEqual(genres.programme_genre(["Sports talk", "Talk"]), "sports")
        self.assertEqual(genres.programme_genre(["Documentaire"]), "documentary")
        self.assertEqual(genres.programme_genre(["178"]), "")

    def test_duration_weighted_majority(self):
        rows = [(i * HOUR, (i + 1) * HOUR, ["News"]) for i in range(8)]
        rows += [(10 * HOUR, 12 * HOUR, ["Series"])]
        genre, detail = genres.programme_category_genre(rows)
        self.assertEqual(genre, "news")
        self.assertEqual(detail["share"], 0.8)

    def test_split_schedule_and_thin_evidence_stay_unknown(self):
        split = [(i * HOUR, (i + 1) * HOUR, ["News"] if i % 2 else ["Series"]) for i in range(10)]
        self.assertEqual(genres.programme_category_genre(split)[0], "")
        few = [(i * HOUR, (i + 1) * HOUR, ["News"]) for i in range(3)]
        self.assertEqual(genres.programme_category_genre(few)[0], "")
        mostly_blank = [(i * HOUR, (i + 1) * HOUR, ["News"] if i < 4 else []) for i in range(10)]
        self.assertEqual(genres.programme_category_genre(mostly_blank)[0], "")

    def test_kids_needs_a_stronger_majority(self):
        rows = [(i * HOUR, (i + 1) * HOUR, ["Children"] if i < 7 else ["Series"]) for i in range(10)]
        self.assertEqual(genres.programme_category_genre(rows)[0], "")
        rows = [(i * HOUR, (i + 1) * HOUR, ["Children"] if i < 9 else ["Series"]) for i in range(10)]
        self.assertEqual(genres.programme_category_genre(rows)[0], "kids")

    def test_any_mature_programme_blocks_every_genre(self):
        rows = [(i * HOUR, (i + 1) * HOUR, ["Children"]) for i in range(20)]
        rows.append((30 * HOUR, 31 * HOUR, ["Adult"]))
        genre, detail = genres.programme_category_genre(rows)
        self.assertEqual(genre, "")
        self.assertEqual(detail, {"blocked": "mature_programme_category"})
        for value in ("Erotica", "XXX", "18+", "Adults only"):
            self.assertTrue(genres.has_mature_category([value]), value)


class ApplyGenreEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.connection = builder.create_database(Path(self.temp.name) / "guide.sqlite3")

    def tearDown(self):
        self.connection.close()
        self.temp.cleanup()

    def apply(self, raw_rows):
        servers = {row["server_id"] for row in raw_rows}
        rows = builder.parse_mapping_csv(_csv(raw_rows), servers)
        updated, stats = builder.apply_live_genre_evidence(rows, self.connection, now_epoch=NOW)
        return {(row.server_id, row.stream_id): row for row in updated}, stats

    def test_programme_categories_fill_an_unknown_exact_schedule(self):
        _schedule(self.connection, "Klan.al", [["Series", "Drama"]] * 6)
        rows, stats = self.apply([_row("server_2", "1", "ALB: Klan", "Klan.al")])
        row = rows[("server_2", "1")]
        self.assertEqual(row.metadata.genre, "entertainment")
        self.assertEqual(row.metadata.subgenres, ["general_entertainment"])
        self.assertEqual(row.metadata_evidence["facets"]["genre"], "epgshare_programme_categories")
        self.assertEqual(row.metadata_evidence["genreEvidence"]["rulesVersion"], genres.RULES_VERSION)
        self.assertEqual(stats["filledRows"], 1)

    def test_kids_from_programmes_sets_the_kids_audience(self):
        _schedule(self.connection, "Toons.al", [["Children", "Animated"]] * 6)
        rows, _ = self.apply([_row("server_2", "1", "ALB: Toons", "Toons.al")])
        self.assertEqual(rows[("server_2", "1")].metadata.genre, "kids")
        self.assertEqual(rows[("server_2", "1")].metadata.audiences, ["kids"])
        self.assertEqual(rows[("server_2", "1")].metadata.content_rating, "general")

    def test_group_label_fills_a_placeholder_channel(self):
        rows, stats = self.apply([_row("server_3", "1", "FR - PIWI+", "Dummy.fr", category="|EU| FRANCE ENFANTS",
                                       source="dummy", epg_feed="DUMMY_CHANNELS", action="AUTO_DUMMY")])
        row = rows[("server_3", "1")]
        self.assertEqual(row.metadata.genre, "kids")
        self.assertEqual(row.metadata_evidence["facets"]["genre"], "provider_category_terms")
        self.assertEqual(stats["provider_category_termsRows"], 1)

    def test_group_label_and_programmes_that_disagree_leave_unknown(self):
        _schedule(self.connection, "Simpsons.fr", [["Comedy", "Series"]] * 6)
        rows, stats = self.apply([_row("server_3", "1", "FR - SIMPSONS", "Simpsons.fr", category="|EU| FRANCE ENFANTS")])
        self.assertEqual(rows[("server_3", "1")].metadata.genre, "unknown")
        self.assertEqual(stats["conflictRows"], 1)

    def test_identical_mapping_on_another_server_donates_an_identity_genre(self):
        rows, stats = self.apply([
            _row("server_1", "1", "UK: Sky News", "SkyNews.uk", category="UK| GENERAL"),
            _row("server_2", "1", "UK Sky 501", "SkyNews.uk", category="UK | Regional"),
        ])
        self.assertEqual(rows[("server_1", "1")].metadata.genre, "news")
        recipient = rows[("server_2", "1")]
        self.assertEqual(recipient.metadata.genre, "news")
        self.assertEqual(recipient.metadata_evidence["facets"]["genre"], "cross_server_identical_mapping")
        self.assertEqual(recipient.metadata_evidence["genreEvidence"]["donorServers"], ["server_1"])
        self.assertEqual(stats["cross_server_identical_mappingRows"], 1)

    def test_a_genre_from_the_donor_group_label_alone_is_not_donated(self):
        rows, _ = self.apply([
            _row("server_1", "1", "ITV", "ITV1.uk", category="SPORTS | RUGBY"),
            _row("server_2", "1", "UK ITV 1", "ITV1.uk", category="UK | Regional"),
        ])
        self.assertEqual(rows[("server_1", "1")].metadata.genre, "sports")
        self.assertEqual(rows[("server_2", "1")].metadata.genre, "unknown")

    def test_a_donor_genre_outside_the_evidence_genres_is_not_donated(self):
        # A locked Sheet genre such as "general" stopped the whole live build.
        for donor_genre in ("general", "events"):
            with self.subTest(donor_genre=donor_genre):
                rows, stats = self.apply([
                    _row("server_1", "1", "Shared One", "SharedOne.uk", category="UK | Regional",
                         genre=donor_genre, metadata_locked="TRUE"),
                    _row("server_2", "1", "UK Shared One", "SharedOne.uk", category="UK | Regional"),
                ])
                self.assertEqual(rows[("server_1", "1")].metadata.genre, donor_genre)
                self.assertEqual(rows[("server_2", "1")].metadata.genre, "unknown")
                self.assertEqual(stats.get("cross_server_identical_mappingRows", 0), 0)

    def test_disagreeing_donors_leave_unknown(self):
        rows, stats = self.apply([
            _row("server_1", "1", "Shared News", "Shared.uk"),
            _row("server_3", "1", "Shared Sports", "Shared.uk"),
            _row("server_2", "1", "UK Shared", "Shared.uk", category="UK | Regional"),
        ])
        self.assertEqual(rows[("server_2", "1")].metadata.genre, "unknown")
        self.assertEqual(stats["conflictRows"], 1)

    def test_adult_evidence_on_the_shared_schedule_blocks_kids(self):
        _schedule(self.connection, "Night.al", [["Children"]] * 6)
        rows, stats = self.apply([
            _row("server_1", "1", "Night XXX", "Night.al"),
            _row("server_2", "1", "ALB: Night", "Night.al", category="|NL| KINDEREN"),
        ])
        self.assertEqual(rows[("server_1", "1")].metadata.genre, "adult")
        self.assertEqual(rows[("server_2", "1")].metadata.genre, "unknown")
        self.assertEqual(rows[("server_2", "1")].metadata.audiences, ["general"])
        self.assertEqual(stats["adultBlockedRows"], 1)

    def test_mature_programme_category_blocks_kids_group_label(self):
        _schedule(self.connection, "Late.al", [["Children"]] * 5 + [["Erotic"]])
        rows, _ = self.apply([_row("server_2", "1", "ALB: Late", "Late.al", category="|NL| KINDEREN")])
        self.assertEqual(rows[("server_2", "1")].metadata.genre, "unknown")

    def test_known_locked_and_disputed_rows_are_never_changed(self):
        _schedule(self.connection, "Known.al", [["News"]] * 6)
        rows, _ = self.apply([
            _row("server_2", "1", "ALB: Movie Box", "Known.al"),
            _row("server_2", "2", "ALB: Locked", "Known.al", metadata_locked="TRUE"),
        ])
        self.assertEqual(rows[("server_2", "1")].metadata.genre, "movies")
        self.assertEqual(rows[("server_2", "2")].metadata.genre, "unknown")
        disputed = builder.parse_mapping_csv(_csv([_row("server_2", "3", "ALB: Other", "Known.al")]), {"server_2"})
        disputed = [builder.replace(disputed[0], metadata_evidence={"identityReview": "x"})]
        updated, _ = builder.apply_live_genre_evidence(disputed, self.connection, now_epoch=NOW)
        self.assertEqual(updated[0].metadata.genre, "unknown")

    def test_sports_codes_follow_the_filled_genre(self):
        rows, _ = self.apply([_row("server_3", "1", "OHL 07", "Dummy.ca", category="|NA| HOCKEY LEAGUE",
                                   source="dummy", epg_feed="DUMMY_CHANNELS", action="AUTO_DUMMY")])
        metadata = rows[("server_3", "1")].metadata
        self.assertEqual(metadata.genre, "sports")
        self.assertEqual(metadata.subgenres, ["linear_sports"])
        self.assertEqual(metadata.sports, ["multi_sport"])

    def test_never_produces_adult(self):
        self.assertNotIn("adult", genres.EVIDENCE_GENRES)
        rows = builder.parse_mapping_csv(_csv([_row("server_2", "1", "ALB: Klan", "Klan.al")]), {"server_2"})
        with self.assertRaises(ValueError):
            genres.with_genre(rows[0], "adult", ["x"], {}, lambda *_: [], lambda *_: [])


class SheetSeedAndRoleTests(unittest.TestCase):
    def test_unlocked_sheet_unknown_genre_does_not_block_current_rules(self):
        metadata = builder.build_metadata({"channel_name": "FR - TFX", "category_name": "|EU| FRANCE GÉNÉRAL",
                                           "genre": "unknown", "metadata_status": "auto"}, 2)
        self.assertEqual(metadata.genre, "entertainment")
        locked = builder.build_metadata({"channel_name": "FR - TFX", "category_name": "|EU| FRANCE GÉNÉRAL",
                                         "genre": "unknown", "metadata_locked": "TRUE"}, 3)
        self.assertEqual(locked.genre, "unknown")
        explicit = builder.build_metadata({"channel_name": "FR - TFX", "category_name": "|EU| FRANCE GÉNÉRAL",
                                           "genre": "movies"}, 4)
        self.assertEqual(explicit.genre, "movies")

    def test_infer_role_timeshift_markers(self):
        for text in ("HBO +1", "HBO+1", "UK: Channel 4 (+1)", "Channel 4+1", "E4 + 1", "HBO Plus One",
                     "Sky Cinema Timeshift"):
            with self.subTest(text=text):
                self.assertEqual(builder.infer_role(text), "timeshift")
        for text in ("1+1", "UA: 1+1 International", "ITV +10", "HBO", "Canal+ Sport", "HBO++1"):
            with self.subTest(text=text):
                self.assertEqual(builder.infer_role(text), "linear")


if __name__ == "__main__":
    unittest.main()
