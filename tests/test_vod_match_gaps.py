"""Remaining VOD/TMDB match gaps: provider tags, prefixes and pinned-ID lanes."""
from __future__ import annotations

import json
import unittest.mock
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import vod_enrichment_artifacts as artifacts  # noqa: E402
import vod_tmdb as tmdb  # noqa: E402
from vod_title_cleanup import preprocess_provider_decorations as clean  # noqa: E402
from vod_title_cleanup import provider_classifier_removed as classifier_removed  # noqa: E402
from vod_title_cleanup import provider_cleanup_requires_corroboration as needs_proof  # noqa: E402
from test_vod_tmdb import FakeResponse, FakeSession, movie_details, release_dates  # noqa: E402

POSTER = "https://image.tmdb.org/t/p/w500/abc123.jpg"


class TrailingProviderTagTests(unittest.TestCase):
    def test_observed_tags_after_an_explicit_year_are_removed_without_extra_proof(self):
        cases = {
            "Napad (2024) POLSKI": "Napad (2024)",
            "Deadpool & Wolverine (2024) NAPISY KINO": "Deadpool & Wolverine (2024)",
            "My Spy (2020) Bg.Audio": "My Spy (2020)",
            "Black Lotus (2023) BG.AUDiO": "Black Lotus (2023)",
            "The Women (2008) BG-AUDIO": "The Women (2008)",
            "W drodze (2021) Dokument TVP VOD": "W drodze (2021)",
            "Spiderhead (2022) HEVC": "Spiderhead (2022)",
            "Get Away (2024) Backup": "Get Away (2024)",
            "Gladiator II (2024) CAM": "Gladiator II (2024)",
            "The Dark Knight (2008)Tamil Telugu Hindi": "The Dark Knight (2008)",
            "Die Hard 2 (1990) Tamil + Hindi + English": "Die Hard 2 (1990)",
            "Candy Cane Lane (2023) •": "Candy Cane Lane (2023)",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(clean(original), expected)
                self.assertFalse(needs_proof(original))

    def test_tags_without_a_wrapped_year_or_unknown_words_are_kept(self):
        for title in ("Napad POLSKI", "Napad 2024 POLSKI", "Polski (2024)", "Bad Boys II (2003)Part 2",
                      "Film (2024) English Vinglish", "Film (2024) POLSKI Story", "Adiyae! (2023) \u00a7",
                      "(2024) POLSKI"):
            with self.subTest(title=title):
                self.assertEqual(clean(title), title)

    def test_tags_reach_the_matcher_query_and_display_year(self):
        item = {"title": "PL - Napad (2024) POLSKI"}
        self.assertEqual(tmdb._title_and_year(item, cleanup=True, kind="movie"), ("Napad", "2024"))
        # The provider title binding still requires an exact official title.
        details = {**movie_details(), "title": "Napad", "original_title": "Napad", "release_date": "2024-02-02"}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key", session=FakeSession(FakeResponse(details)))
            result = client.enrich({**item, "tmdbId": "101"}, "movie")
            self.assertEqual((result["matchStatus"], result["tmdbId"]), ("matched_id", "101"))
        loose = {**details, "title": "The Napad", "original_title": "The Napad"}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key", session=FakeSession(FakeResponse(loose)))
            self.assertEqual(client.enrich({**item, "tmdbId": "101"}, "movie")["matchStatus"], "no_match")


class MarksAroundYearTests(unittest.TestCase):
    def test_a_year_among_other_marks_of_the_copy_is_read(self):
        cases = {
            "Leo (2023)'": "Leo (2023)", "Dasara (2023)\"": "Dasara (2023)", "Bimbisara (2022)`": "Bimbisara (2022)",
            "Haami 2 (2022) '": "Haami 2 (2022)", "Friendship (2025) (Hindi)`": "Friendship (2025)",
            "Park (2024 ) (Tamil)": "Park (2024)", "Turbo (2024) ( TELUGU)": "Turbo (2024)",
            "Vettai (2012) (Tamil": "Vettai (2012)", "Locker (2023) Tamil)": "Locker (2023)",
            "Ayngaran 2022),": "Ayngaran (2022)", "Underworld Endless War - (2011": "Underworld Endless War (2011)",
            "Crime Patrol {2026}": "Crime Patrol (2026)", "Pawo (2016) {GER]": "Pawo (2016)",
            "Fear(2025)(HD)(Malayalam)(Kanada)": "Fear (2025)", "Shastri (2024)(Bangali)": "Shastri (2024)",
            "Lokah Chapter 1: Chandra (2025)(Hindii)(HD)": "Lokah Chapter 1: Chandra (2025)",
            "Fast X (2023)[Tam, Tel, Hin, Eng)": "Fast X (2023)", "Fire (2025) (Tamil 5.1)": "Fire (2025)",
            "Premada Oorali (2026) | Kannada": "Premada Oorali (2026)", "Bol (2011) [PAK]": "Bol (2011)",
            "The Russian Deception (2024) (Eng-Sub)": "The Russian Deception (2024)",
            "Rango (2011)(D)": "Rango (2011)", "Wasp (2025) Lektor (AI)": "Wasp (2025)",
            "Come True (2020) (AMAZON , APPLE TV )": "Come True (2020)", "Mayan.2024.PreDVD": "Mayan.2024.PreDVD",
            "Loha-(1990) (1990)": "Loha (1990)", "Mili-1975 (1975)": "Mili (1975)",
            "Zero -2018": "Zero - 2018", "Rangmanch -2018": "Rangmanch - 2018",
            "Daadi Ki Shaadi - 2026 | Hindi | TS": "Daadi Ki Shaadi - 2026", "1920 - 2008 | Hindi": "1920 - 2008",
            "Bitter Coffee (2024) (Ac\u0131 Kahve) (Turkish)": "Bitter Coffee (2024)",
            "Blue Hair (2023) (Neela Mudi) (Malayalam)": "Blue Hair (2023)",
            "Baghead [HEVC] (2024)": "Baghead (2024)", "Crossing (LQ) (2023)": "Crossing (2023)",
            "Eternity (HDAM) (2025)": "Eternity (2025)", "The Creator HQ1080 (2023)": "The Creator (2023)",
            "Reagan FHD (2024)": "Reagan (2024)", "Chamak (Bangla) (2023)": "Chamak (2023)",
            "(2023) Laylat al-Eid": "Laylat al-Eid (2023)", "DNA - 2023 | Malayalam": "DNA - 2023",
            "The Dumpster Battle (2024)[Hin-Eng-Jap]": "The Dumpster Battle (2024)", "Section 31 (2025)n": "Section 31 (2025)",
            "Crazy Rich, Incredibly Broke (2026) [ARB+ENG]": "Crazy Rich, Incredibly Broke (2026)",
            "WYMIANA (2024) 18+": "WYMIANA (2024)", "Flow (2024) Bez Dialog\u00f3w": "Flow (2024)",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(clean(original), expected)
                self.assertFalse(needs_proof(original))

    def test_parts_of_an_event_never_take_the_identity_of_the_whole(self):
        for title in ("UFC 316: Dvalishvili vs. O'Malley 2 (2025) (Prelims)", "UFC 333: Volkanovski vs. Evloev (2026) (Main Card)",
                      "UFC Fight Night 248: Yan vs. Figueiredo (2024) (PPV)", "UFC Fight Night 255 (2025) Prelims",
                      "UFC 300 (2024) (Prelims) (English)", "Royal Rumble (2024) RAW",
                      "Nos meilleures ann\u00e9es (2003) P2", "City Singler (2017) 2", "Gala (2024) (Part 2)",
                      "The Freelancer (2023 Ep 5-7)", "WWE Night of Champions (2025) (Countdown Show)",
                      "FAME MMA 21 (18.05.2024)", "FIFA World Cup 2022 Day 04 Group D"):
            with self.subTest(title=title):
                self.assertEqual(clean(title), title)

    def test_a_year_that_is_the_title_or_is_read_already_is_left_alone(self):
        for title in ("FR - 1923", "Morbius - (2022)", "Re:ZERO -Starting Life in Another World- (2016)",
                      "Blade Runner -2049", "MASHLE- (2023)", "MILF Manor (US) (2023)", "Wonder Park (TV) (2007)",
                      "2012 (2009)", "Aliens 2042 (2023)"):
            with self.subTest(title=title):
                self.assertEqual(tmdb._title_and_year({"title": title}, cleanup=True, movie_query=True)[1],
                                 tmdb._title_and_year({"title": title})[1])
                self.assertIn(clean(title), (title, title.removeprefix("FR - ")))


class RepeatedYearTests(unittest.TestCase):
    def test_identical_repeated_display_years_collapse(self):
        for original, expected in (("Delhi-6 (2009) (2009)", "Delhi-6 (2009)"),
                                   ("Lucia 2013 2013 (2013)", "Lucia (2013)"),
                                   ("Bhai-Bhai 1956 (1956) (1956)", "Bhai-Bhai 1956 (1956)")):
            with self.subTest(original=original):
                self.assertEqual(clean(original), expected)
                self.assertFalse(needs_proof(original))
        self.assertEqual(tmdb._title_and_year({"title": "Lucia 2013 2013 (2013)"}, cleanup=True), ("Lucia", "2013"))

    def test_different_or_single_bare_years_are_identity_bearing(self):
        for title in ("Class of 1984 (1982)", "Ceremony 2021 (2021)", "Film (2012) (2013)",
                      "Film 2012 2013 (2013)", "1984 (1984)", "2013 2013 (2013)"):
            with self.subTest(title=title):
                self.assertEqual(clean(title), title)


class ProviderPrefixTests(unittest.TestCase):
    def test_observed_decorated_and_one_sided_prefixes_require_proof(self):
        cases = {
            "DE-[4K] - Bad Teacher (2011)": "Bad Teacher (2011)",
            "IT-[4K] - Example Film (2011)": "Example Film (2011)",
            "DE-TOP - Example Film (2009)": "Example Film (2009)",
            "D+ - The Lion Guard": "The Lion Guard",
            "A+ - Defending Jacob": "Defending Jacob",
            "Ex - Example Film (2023)": "Example Film (2023)",
            "EX- Blizine (2009)": "Blizine (2009)",
            "EN -Tucker: The Man and His Dream (1988)": "Tucker: The Man and His Dream (1988)",
            "IN- Crackdown (2020)": "Crackdown (2020)",
            "SPT - UFC 293: Adesanya vs. Strickland (2023)": "UFC 293: Adesanya vs. Strickland (2023)",
            "EN - CAM - Wicker (2026)": "Wicker (2026)",
        }
        for original, expected in cases.items():
            with self.subTest(original=original):
                self.assertEqual(clean(original), expected)
                self.assertTrue(needs_proof(original))

    def test_a_label_in_small_letters_is_one_when_it_is_no_word(self):
        for title, name in (("Pk- Laal Ishq", "Laal Ishq"), ("pk- romeo weds heer", "romeo weds heer"),
                            ("Pk - malika aliya", "malika aliya"), ("Hu - The Goldsmith (2022)", "The Goldsmith (2022)")):
            self.assertEqual(clean(title, kind="series"), name)
        self.assertTrue(needs_proof("Pk- Laal Ishq", kind="series"))
        for title in ("It - Chapter Two", "No - Man", "Ex- Wives", "Mr- Bean", "Pk-Laal Ishq", "Es - Kapitel 2"):
            self.assertEqual(clean(title, kind="series"), title)

    def test_a_file_name_can_be_followed_by_its_year_once_more(self):
        self.assertEqual(clean("40-Love.2021 (2021)", kind="movie"), "40-Love (2021)")
        self.assertEqual(clean("Shang-Chi.And.The.Legend.Of.The.Ten.Rings.2021 (2021)", kind="movie"),
                         "Shang-Chi And The Legend Of The Ten Rings (2021)")
        for title in ("40-Love.2021 (2020)", "WWE Monday Night Raw 08.06.2020"):
            self.assertEqual(clean(title, kind="movie"), title)

    def test_glued_dashes_unknown_labels_and_word_case_are_titles(self):
        for title in ("EX-Husbands (2024)", "Ex-Wife (2020)", "In - A Real Title (2025)",
                      "XYZ - A Film (2026)", "D+ Example", "A+ Students", "Ex Machina (2014)",
                      "ex - Example (2020)", "D+ - (2020)"):
            with self.subTest(title=title):
                self.assertEqual(clean(title), title)
                self.assertFalse(needs_proof(title))

    def test_new_prefix_still_needs_poster_and_never_trusts_the_provider_id_alone(self):
        with tempfile.TemporaryDirectory() as directory:
            session = FakeSession()
            client = tmdb.TmdbClient(Path(directory), token="key", session=session)
            result = client.enrich({"title": "DE-[4K] - Example Film (2025)", "tmdbId": "101", "artwork": {}}, "movie")
            self.assertEqual(result["matchStatus"], "no_match")
            self.assertEqual(session.calls, [])


class ArabicClassifierTests(unittest.TestCase):
    def test_film_and_programme_classifiers_need_raw_arabic_context_and_kind(self):
        self.assertEqual(clean("AR - فيلم المنسي", kind="movie"), "المنسي")
        self.assertTrue(needs_proof("AR - فيلم المنسي", kind="movie"))
        self.assertTrue(classifier_removed("AR - فيلم المنسي", kind="movie"))
        # "Programme" is often part of an official Arabic title; it stays.
        self.assertEqual(clean("AR - برنامج أسرار", kind="series"), "برنامج أسرار")
        self.assertFalse(classifier_removed("AR - برنامج أسرار", kind="series"))
        for title, kind in (("AR - فيلم المنسي", "series"), ("AR - فيلم المنسي", None),
                            ("فيلم المنسي", "movie"), ("EN - فيلم المنسي", "movie")):
            with self.subTest(title=title, kind=kind):
                self.assertIn("فيلم", clean(title, kind=kind))
                self.assertFalse(classifier_removed(title, kind=kind))

    def test_movie_classifier_query_needs_corroboration_before_any_request(self):
        item = {"title": "AR - فيلم المنسي (1993)", "tmdbId": "101", "artwork": {}}
        _key, _identifier, title, year = tmdb._enrichment_identity(item, "movie")
        self.assertTrue(tmdb._provider_query_context(item, "movie", title, year)[3])
        with tempfile.TemporaryDirectory() as directory:
            session = FakeSession()
            client = tmdb.TmdbClient(Path(directory), token="key", session=session)
            self.assertEqual(client.enrich(item, "movie")["matchStatus"], "no_match")
            self.assertEqual(session.calls, [])


    def test_movie_classifier_is_only_used_with_a_provider_id(self):
        item = {"title": "AR - فيلم هندي"}
        self.assertEqual(tmdb._title_and_year(item), ("فيلم هندي", None))
        _key, _identifier, title, year = tmdb._enrichment_identity(item, "movie")
        query, _year, binding, corroboration = tmdb._provider_query_context(item, "movie", title, year)
        self.assertEqual((query, binding, corroboration), ("فيلم هندي", None, False))

    def test_pinned_work_titled_with_the_classifier_keeps_its_display_title_match(self):
        item = {"title": "AR - فيلم هندي (2003)", "tmdbId": "532207",
                "artwork": {"posterUrl": "https://image.tmdb.org/t/p/w500/unrelated.jpg"}}
        details = {**movie_details(532207), "title": "Film Hindi", "original_title": "فيلم هندي",
                   "release_date": "2003-06-22"}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key", session=FakeSession(FakeResponse(details)),
                                     now=1_800_000_000)
            result = client.enrich(item, "movie")
            self.assertEqual((result["matchStatus"], result["tmdbId"]), ("matched_id", "532207"))
            offline = tmdb.TmdbClient(Path(directory), session=FakeSession(), now=1_800_000_001)
            self.assertEqual(offline.enrich(item, "movie")["tmdbId"], "532207")

    def test_pinned_classifier_title_still_needs_the_official_poster(self):
        item = {"title": "AR - فيلم المنسي (1993)", "tmdbId": "101", "artwork": {"posterUrl": POSTER}}
        details = {**movie_details(), "title": "The Forgotten", "original_title": "المنسي",
                   "release_date": "1993-05-31", "images": {"posters": [{"file_path": "/abc123.jpg"}]}}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key", session=FakeSession(FakeResponse(details)))
            self.assertEqual(client.enrich(item, "movie")["matchStatus"], "matched_poster")
        other = {**details, "poster_path": "/other.jpg", "images": {"posters": []}}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key", session=FakeSession(
                FakeResponse(other), FakeResponse({"id": 101, "posters": []})))
            self.assertEqual(client.enrich(item, "movie")["matchStatus"], "no_match")


class SeriesLanguageTailTests(unittest.TestCase):
    def test_undated_series_language_label_is_removed_for_the_unique_title_lane(self):
        self.assertEqual(clean("Spider-Noir (Kannada)", kind="series"), "Spider-Noir")
        self.assertEqual(clean("Chill Kor Na (Bangla)", kind="series"), "Chill Kor Na")
        self.assertEqual(clean("Love (Hindi + Tamil)", kind="series"), "Love")
        self.assertFalse(needs_proof("Spider-Noir (Kannada)", kind="series"))
        item = {"title": "Spider-Noir (Kannada)"}
        _key, _identifier, title, year = tmdb._enrichment_identity(item, "series")
        query, query_year, binding, corroboration = tmdb._provider_query_context(item, "series", title, year)
        self.assertEqual((query, query_year, corroboration), ("Spider-Noir", None, False))
        self.assertIsNotNone(binding)
        search = {"total_pages": 1, "results": [{"id": 77, "name": "Spider-Noir", "first_air_date": "2026-05-27"}]}
        details = {"id": 77, "name": "Spider-Noir", "original_name": "Spider-Noir", "first_air_date": "2026-05-27"}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key",
                                     session=FakeSession(FakeResponse(search), FakeResponse(details)))
            result = client.enrich(item, "series")
            self.assertEqual((result["matchStatus"], result["tmdbId"]), ("matched_search", "77"))
            self.assertEqual(client.last_match_diagnostic["reason"], "matched_unique_title")

    def test_movies_countries_and_unknown_labels_keep_the_year_requirement(self):
        for title, kind in (("Spider-Noir (Kannada)", "movie"), ("Spider-Noir (Kannada)", None),
                            ("The Office (US)", "series"), ("Show (Kids)", "series"),
                            ("Show (Hindi) (Kids)", "series"), ("(Kannada)", "series")):
            with self.subTest(title=title, kind=kind):
                self.assertEqual(clean(title, kind=kind), title)

    def test_two_same_title_works_still_leave_the_undated_series_unmatched(self):
        search = {"total_pages": 1, "results": [{"id": 77, "name": "Queens", "first_air_date": "2021-01-01"},
                                                {"id": 78, "name": "Queens", "first_air_date": "2024-01-01"}]}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key", session=FakeSession(FakeResponse(search)))
            self.assertEqual(client.enrich({"title": "Queens (Bangla)"}, "series")["matchStatus"], "no_match")


class PinnedIdAdjacentYearTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def client(self, *responses):
        return tmdb.TmdbClient(self.root, token="key", session=FakeSession(*responses), now=1_800_000_000)

    def test_supplied_id_one_year_off_matches_with_a_regional_release_and_reuses_cache(self):
        item = {"title": "Example Film (2024)", "tmdbId": "101"}
        client = self.client(FakeResponse(movie_details()), release_dates(101, "2025-04-03", "2024-11-20"))
        result = client.enrich(item, "movie")
        self.assertEqual((result["matchStatus"], result["tmdbId"]), ("matched_id", "101"))
        self.assertEqual(client.last_match_diagnostic["reason"], "matched_adjacent_year")
        self.assertTrue(client.session.calls[1][0].endswith("/movie/101/release_dates"))
        key, _identifier, title, year = tmdb._enrichment_identity(item, "movie")
        proof = client._read_identity_cache(key, item, "movie", title, year)[0]["identity"]
        self.assertEqual((proof["idAdjacentYearPolicy"], proof["sourceYear"], proof["year"]), (1, "2024", "2025"))
        offline = tmdb.TmdbClient(self.root, session=FakeSession(), now=1_800_000_001)
        self.assertEqual(offline.enrich(item, "movie")["tmdbId"], "101")
        # The proof never transfers to another provider year or another ID.
        for other in ({"title": "Example Film (2023)", "tmdbId": "101"},
                      {"title": "Example Film (2024)", "tmdbId": "102"}):
            with self.subTest(other=other):
                key, identifier, title, year = tmdb._enrichment_identity(other, "movie")
                cached = offline._main_identity_cache(key, other, "movie", identifier, title, year, remember=False)[0]
                self.assertTrue(cached is None or not cached["matchStatus"].startswith("matched_"))

    def test_without_a_release_in_the_provider_year_it_stays_unmatched(self):
        client = self.client(FakeResponse(movie_details()), release_dates(101, "2025-04-03", "2026-02-01"))
        result = client.enrich({"title": "Example Film (2024)", "tmdbId": "101"}, "movie")
        self.assertEqual(result["matchStatus"], "no_match")
        self.assertEqual(client.last_match_diagnostic["reason"], "year_mismatch")

    def test_malformed_or_failed_release_dates_defer_instead_of_guessing(self):
        for response in (FakeResponse({"id": 999, "results": []}), FakeResponse({"id": 101, "results": "x"}),
                         FakeResponse(status=500), ):
            with self.subTest(response=response.status_code), tempfile.TemporaryDirectory() as directory:
                responses = [FakeResponse(movie_details()), response]
                if response.status_code == 500:
                    responses += [FakeResponse(status=500), FakeResponse(status=500)]
                client = tmdb.TmdbClient(Path(directory), token="key", session=FakeSession(*responses))
                with unittest.mock.patch("time.sleep"):
                    result = client.enrich({"title": "Example Film (2024)", "tmdbId": "101"}, "movie")
                # Deferred like any failed lookup; never a match.
                self.assertEqual(result["matchStatus"], "unavailable")

    def test_two_years_off_series_search_and_wrong_title_never_use_the_lane(self):
        cases = (
            ({"title": "Example Film (2023)", "tmdbId": "101"}, "movie", [FakeResponse(movie_details())]),
            ({"title": "Another Film (2024)", "tmdbId": "101"}, "movie", [FakeResponse(movie_details())]),
            ({"title": "Example Show (2024)", "tmdbId": "101"}, "series",
             [FakeResponse({"id": 101, "name": "Example Show", "original_name": "Example Show",
                            "first_air_date": "2025-01-01"})]),
        )
        for item, kind, responses in cases:
            with self.subTest(item=item), tempfile.TemporaryDirectory() as directory:
                session = FakeSession(*responses)
                client = tmdb.TmdbClient(Path(directory), token="key", session=session)
                self.assertEqual(client.enrich(item, kind)["matchStatus"], "no_match")
                self.assertFalse(any("release_dates" in url for url, _options in session.calls))

    def test_a_poster_verified_for_another_work_vetoes_the_pinned_lane(self):
        client = self.client(FakeResponse(movie_details()))
        client.poster_index.add("movie", "555", ["/abc123.jpg"], {"names": ["other film"], "year": "2024"})
        item = {"title": "Example Film (2024)", "tmdbId": "101", "artwork": {"posterUrl": POSTER}}
        self.assertEqual(client.enrich(item, "movie")["matchStatus"], "no_match")
        self.assertEqual(len(client.session.calls), 1)

    def test_validator_refuses_every_unbound_variant(self):
        proof = {"names": ["example film"], "year": "2025", "sourceYear": "2024", "tmdbId": "101",
                 "mediaKind": "movie", "idAdjacentYearPolicy": 1}
        self.assertTrue(tmdb._id_adjacent_year_identity_matches(proof, "Example Film", "2024", "101"))
        for changed, identifier, year in (({}, None, "2024"), ({}, "102", "2024"), ({}, "101", "2026"),
                                          ({"sourceYear": "2026"}, "101", "2024"), ({"year": "2026"}, "101", "2024"),
                                          ({"idAdjacentYearPolicy": 2}, "101", "2024"),
                                          ({"idAdjacentYearPolicy": True}, "101", "2024"),
                                          ({"mediaKind": "series"}, "101", "2024"),
                                          ({"names": ["other"]}, "101", "2024")):
            with self.subTest(changed=changed, identifier=identifier, year=year):
                self.assertFalse(tmdb._id_adjacent_year_identity_matches({**proof, **changed}, "Example Film", year, identifier))
        # The search lane's validator never accepts the pinned-ID proof.
        self.assertFalse(tmdb._adjacent_year_identity_matches(proof, "Example Film", "2024"))
        self.assertFalse(tmdb._query_identity_matches(proof, "Example Film", "2024"))


class PinnedIdLooseTitleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def details(self, title):
        return {**movie_details(), "title": title, "original_title": title}

    def test_apostrophe_article_ampersand_and_spacing_differences_match_a_pinned_id(self):
        for provider, official in (("The Devils Brigade", "The Devil's Brigade"),
                                   ("Hunt", "The Hunt"),
                                   ("Hell and Back", "Hell & Back"),
                                   ("Opal Hunters: Red Dirt Roadtrip", "Opal Hunters: Red Dirt Road Trip")):
            with self.subTest(provider=provider), tempfile.TemporaryDirectory() as directory:
                item = {"title": f"{provider} (2025)", "tmdbId": "101"}
                client = tmdb.TmdbClient(Path(directory), token="key",
                                         session=FakeSession(FakeResponse(self.details(official))), now=1_800_000_000)
                result = client.enrich(item, "movie")
                self.assertEqual((result["matchStatus"], result["tmdbId"]), ("matched_id", "101"))
                offline = tmdb.TmdbClient(Path(directory), session=FakeSession(), now=1_800_000_001)
                self.assertEqual(offline.enrich(item, "movie")["tmdbId"], "101")

    def test_loose_title_needs_the_exact_year_a_provider_id_and_a_real_title(self):
        cases = (
            ({"title": "The Devils Brigade (2024)", "tmdbId": "101"}, "The Devil's Brigade"),
            ({"title": "Devils Brigade (2025)", "tmdbId": "101"}, "The Angels Brigade"),
            ({"title": "The Hunted (2025)", "tmdbId": "101"}, "The Hunt"),
            ({"title": "The Cat (2025)", "tmdbId": "101"}, "Cat"),
        )
        for item, official in cases:
            with self.subTest(item=item), tempfile.TemporaryDirectory() as directory:
                client = tmdb.TmdbClient(Path(directory), token="key",
                                         session=FakeSession(FakeResponse(self.details(official))))
                self.assertEqual(client.enrich(item, "movie")["matchStatus"], "no_match")
        # A search candidate (no provider ID) keeps exact title equality.
        search = {"total_pages": 1, "results": [{"id": 101, "title": "The Devil's Brigade", "release_date": "2025-01-01"}]}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key",
                                     session=FakeSession(FakeResponse(search), FakeResponse(self.details("The Devil's Brigade"))))
            self.assertEqual(client.enrich({"title": "The Devils Brigade (2025)"}, "movie")["matchStatus"], "no_match")

    def test_cleaned_provider_queries_keep_exact_official_titles(self):
        item = {"title": "PL - The Devils Brigade (2025) POLSKI", "tmdbId": "101"}
        with tempfile.TemporaryDirectory() as directory:
            client = tmdb.TmdbClient(Path(directory), token="key",
                                     session=FakeSession(FakeResponse(self.details("The Devil's Brigade"))))
            self.assertEqual(client.enrich(item, "movie")["matchStatus"], "no_match")

    def test_validator_refuses_unpinned_or_inexact_loose_proofs(self):
        proof = {"names": ["the devil s brigade"], "year": "2025", "tmdbId": "101", "idLooseTitlePolicy": 1}
        self.assertTrue(tmdb._id_loose_title_identity_matches(proof, "The Devils Brigade", "2025", "101"))
        for changed, identifier, year in (({}, None, "2025"), ({}, "102", "2025"), ({}, "101", "2024"),
                                          ({}, "101", None), ({"idLooseTitlePolicy": 2}, "101", "2025"),
                                          ({"idLooseTitlePolicy": None}, "101", "2025")):
            with self.subTest(changed=changed, identifier=identifier, year=year):
                self.assertFalse(tmdb._id_loose_title_identity_matches({**proof, **changed}, "The Devils Brigade",
                                                                       year, identifier))
        self.assertFalse(tmdb._query_identity_matches(proof, "The Devils Brigade", "2025"))
        self.assertEqual(tmdb._loose_title_key("The Devil's Brigade"), tmdb._loose_title_key("Devils Brigade"))
        self.assertNotEqual(tmdb._loose_title_key("Doctor"), tmdb._loose_title_key("Doctor Strange"))


class LocalizedPosterTests(unittest.TestCase):
    def details(self):
        return {**movie_details(), "title": "Example Film", "original_title": "Example Film",
                "poster_path": "/english.jpg", "images": {"posters": [{"file_path": "/english.jpg"}]}}

    def test_prefix_poster_proof_checks_all_language_posters_once(self):
        item = {"title": "DE-[4K] - Example Film (2025)", "tmdbId": "101", "artwork": {"posterUrl": POSTER}}
        with tempfile.TemporaryDirectory() as directory:
            images = FakeResponse({"id": 101, "posters": [{"file_path": "/english.jpg"}, {"file_path": "/abc123.jpg"}]})
            session = FakeSession(FakeResponse(self.details()), images)
            client = tmdb.TmdbClient(Path(directory), token="key", session=session, now=1_800_000_000)
            result = client.enrich(item, "movie")
            self.assertEqual((result["matchStatus"], result["tmdbId"]), ("matched_poster", "101"))
            self.assertTrue(session.calls[1][0].endswith("/movie/101/images"))
            self.assertNotIn("params", {k: v for k, v in session.calls[1][1].items() if v})
            offline = tmdb.TmdbClient(Path(directory), session=FakeSession(), now=1_800_000_001)
            self.assertEqual(offline.enrich(item, "movie")["matchStatus"], "matched_poster")

    def test_absent_or_failed_all_language_posters_never_match(self):
        item = {"title": "DE-[4K] - Example Film (2025)", "tmdbId": "101", "artwork": {"posterUrl": POSTER}}
        for response, status in ((FakeResponse({"id": 101, "posters": [{"file_path": "/other.jpg"}]}), "no_match"),
                                 (FakeResponse({"id": 999, "posters": [{"file_path": "/abc123.jpg"}]}), "unavailable"),
                                 (FakeResponse({"id": 101}), "unavailable")):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as directory:
                client = tmdb.TmdbClient(Path(directory), token="key",
                                         session=FakeSession(FakeResponse(self.details()), response))
                self.assertEqual(client.enrich(item, "movie")["matchStatus"], status)


class ExportedProofTests(unittest.TestCase):
    def envelope(self, **proof_fields):
        metadata = tmdb._metadata(movie_details(), "movie", "matched_id")
        proof = {"names": ["example film", "original film"], "year": "2025", "originalTitle": "original film",
                 "tmdbId": "101", "mediaKind": "movie", "posterPaths": ["/abc123.jpg"], **proof_fields}
        return {"version": 1, "expiresAt": 2_000_000_000, "data": {
            "identityPolicy": tmdb.IDENTITY_POLICY, "matchStrategy": tmdb.MATCH_STRATEGY,
            "identity": proof, "metadata": metadata}}

    def test_new_policy_keys_are_exportable_and_unknown_keys_are_not(self):
        self.assertTrue(artifacts._positive(self.envelope(idAdjacentYearPolicy=1, sourceYear="2024")))
        self.assertTrue(artifacts._positive(self.envelope(idLooseTitlePolicy=1)))
        self.assertFalse(artifacts._positive(self.envelope(idCorroborationPolicy=1)))
        json.dumps(self.envelope(idLooseTitlePolicy=1))


if __name__ == "__main__":
    unittest.main()
