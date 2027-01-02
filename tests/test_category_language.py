from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from category_language import (  # noqa: E402
    CategoryLanguageResolver, ProviderLanguageProfile, title_code, unresolved_tags,
)
import build_skytvplayer_catalog as app  # noqa: E402
from build_vod_catalogs import normalize_languages  # noqa: E402

# Real category names seen on three providers (Dec 2026).
TAGGED = [
    "VOD - NEW ADDED [EN]", "VOD - GERMANY 1990-2023 [DE]", "VOD - GREECE [GR]",
    "VOD - DANMARK [DK]", "VOD - IRAN [IR]", "VOD - SHAHID-VIP [AR]", "VOD - ALBANIA [AL]",
    "VOD - BULGARIA FILM [BG]", "VOD - NETFLIX [MULTISUB]", "SRS - QUEBEC SERIES [QC]",
    "VOD - LEKTOR / DUBBING / NAPISY [PL]", "VOD - أفلام عربية", "مسلسلات تركيه مدبلج",
    "مسلسلات تركيه مترجم", "VOD - SOMALIA", "VOD - GERMANY ANIME", "SRS - POLISH",
    "VOD - INDIA", "VOD - ICELAND [IS]", "VOD - FILMOVI [EXYU]",
]


def codes(result):
    return None if result is None else (result.codes, result.mode, result.source)


class CategoryNameTests(unittest.TestCase):
    def setUp(self):
        self.resolver = CategoryLanguageResolver(TAGGED)

    def test_bracket_tags_name_languages_and_markets(self):
        for name, expected in (
            ("VOD - NEW ADDED [EN]", ("en",)), ("VOD - GERMANY 1990-2023 [DE]", ("de",)),
            ("VOD - GREECE [GR]", ("el",)), ("VOD - DANMARK [DK]", ("da",)),
            ("VOD - IRAN [IR]", ("fa",)), ("SRS - QUEBEC SERIES [QC]", ("fr",)),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.resolver.resolve(name).codes, expected)

    def test_ar_is_arabic_for_a_provider_that_writes_language_tags(self):
        self.assertEqual(codes(self.resolver.resolve("VOD - SHAHID-VIP [AR]")), (("ar",), "market", "tag"))

    def test_ar_is_argentina_for_a_provider_that_only_writes_countries(self):
        resolver = CategoryLanguageResolver(["MX | Cine", "CO | Novelas", "CL | Series", "PE | Cine", "AR | Futbol"])
        self.assertTrue(resolver.country_convention)
        self.assertEqual(resolver.resolve("AR | Futbol").codes, ("es",))

    def test_prefix_and_suffix_tags_need_capitals_and_a_separator(self):
        resolver = CategoryLanguageResolver()
        self.assertEqual(resolver.resolve("DE | Kino").codes, ("de",))
        self.assertEqual(resolver.resolve("Kino | NL").codes, ("nl",))
        self.assertEqual(resolver.resolve("UK | Drama").codes, ("en",))
        self.assertIsNone(resolver.resolve("AT-X"))  # a Japanese channel, not Austria
        self.assertIsNone(resolver.resolve("De | kino".replace("De", "Dune")))
        self.assertIsNone(resolver.resolve("[Kids] Cartoons"))

    def test_unsupported_or_regional_tags_stay_unknown_and_are_reported(self):
        for name in ("VOD - ICELAND [IS]", "VOD - MACEDONIA [MK]", "VOD - NETFLIX [MULTISUB]"):
            with self.subTest(name=name):
                self.assertIsNone(self.resolver.resolve(name))
        self.assertEqual(unresolved_tags(TAGGED), ["VOD - ICELAND [IS]", "VOD - NETFLIX [MULTISUB]"])

    def test_bulgarian_and_albanian_folders_keep_the_original_sound(self):
        for name, language in (("VOD - ALBANIA [AL]", "sq"), ("SRS - FILMA SERI [ALB]", "sq"), ("SHQIPERI FILMA", "sq"),
                               ("VOD - BULGARIA FILM [BG]", "bg"), ("BG | Филми", "bg"), ("RS | FILMOVI", "sr"),
                               ("CROATIA MOVIES", "hr"), ("FILMOVI [BIH]", None), ("BOSNIA FILMOVI", "bs")):
            with self.subTest(name=name):
                evidence = self.resolver.resolve(name)
                self.assertEqual(evidence and evidence.combine("en"), language and ["en", language])
                self.assertEqual(evidence and evidence.combine(None), language and [language])

    def test_folders_of_former_yugoslavia_speak_three_languages(self):
        for name in ("VOD - FILMOVI [EXYU]", "SRS - STRANE SERIJE [EX-YU]", "EX-YU | FILMOVI", "FILMOVI EX YU"):
            with self.subTest(name=name):
                evidence = self.resolver.resolve(name)
                self.assertEqual(evidence.combine("en"), ["en", "sr", "hr", "bs"])  # with subtitles
                self.assertEqual(evidence.combine("hr"), ["hr"])
                self.assertEqual(evidence.combine("sl"), ["sr", "hr", "bs"])  # Slovenian: not in the lists
                self.assertEqual(evidence.combine(None), ["sr", "hr", "bs"])
        self.assertEqual(self.resolver.resolve("CRTANI DUBBED [EXYU]").combine("en"), ["sr", "hr", "bs"])
        self.assertIsNone(self.resolver.resolve("EX YUPPIES"))

    def test_language_words_are_left_to_the_catalog_builder(self):
        self.assertIsNone(self.resolver.resolve("SRS - POLISH"))
        self.assertIsNone(self.resolver.resolve("ENGLISH | NETFLIX"))
        self.assertIsNone(self.resolver.resolve("TURKISH SERIES SUB [EN]"))

    def test_market_words_and_script(self):
        self.assertEqual(codes(self.resolver.resolve("VOD - SOMALIA")), (("so",), "market", "market"))
        self.assertEqual(self.resolver.resolve("VOD - GERMANY ANIME").codes, ("de",))
        self.assertEqual(codes(self.resolver.resolve("VOD - أفلام عربية")), (("ar",), "market", "script"))
        self.assertEqual(self.resolver.resolve("ภาพยนตร์ไทย").codes, ("th",))
        self.assertEqual(self.resolver.resolve("فیلم ایرانی").codes, ("fa",))
        self.assertIsNone(self.resolver.resolve("VOD - INDIA"))  # many languages

    def test_dub_and_subtitle_words(self):
        self.assertEqual(self.resolver.resolve("مسلسلات تركيه مدبلج").mode, "dub")
        self.assertEqual(self.resolver.resolve("مسلسلات تركيه مترجم").mode, "sub")
        self.assertEqual(self.resolver.resolve("VOD - LEKTOR / DUBBING / NAPISY [PL]").mode, "mixed")


class CombineTests(unittest.TestCase):
    def resolve(self, name):
        return CategoryLanguageResolver(TAGGED).resolve(name)

    def test_dubbing_market_replaces_original(self):
        self.assertEqual(self.resolve("VOD - GERMANY 1990-2023 [DE]").combine("en"), ["de"])

    def test_a_foreign_title_labelled_english_is_found_in_both_languages(self):
        # "EN - Squid Game": English viewers were not shown it while it counted as Korean only.
        self.assertEqual(self.resolve("VOD - NEW ADDED [EN]").combine("ko"), ["ko", "en"])
        self.assertEqual(self.resolve("VOD - NEW ADDED [EN]").combine("en"), ["en"])
        self.assertEqual(self.resolve("VOD - NEW ADDED [EN]").combine(None), ["en"])

    def test_subtitling_market_publishes_both(self):
        self.assertEqual(self.resolve("VOD - DANMARK [DK]").combine("en"), ["en", "da"])
        self.assertEqual(self.resolve("VOD - أفلام عربية").combine("en"), ["en", "ar"])
        self.assertEqual(self.resolve("VOD - أفلام عربية").combine("ar"), ["ar"])

    def test_explicit_dub_and_subtitle_labels(self):
        self.assertEqual(self.resolve("مسلسلات تركيه مدبلج").combine("tr"), ["ar"])
        self.assertEqual(self.resolve("مسلسلات تركيه مترجم").combine("tr"), ["tr", "ar"])
        self.assertEqual(self.resolve("VOD - LEKTOR / DUBBING / NAPISY [PL]").combine("en"), ["en", "pl"])


class BalkanTitlesTests(unittest.TestCase):
    """A title in one of the five languages of beta 2.1 says so, also when it is in nothing else."""

    def test_titles_say_bulgarian_and_serbian(self):
        for movie in (True, False):
            rows = [({"title": title, "category": {"name": folder}, "originalLanguage": original,
                      "language": "und", "languages": ["und"]}, (), original is not None, False)
                    for title, folder, original in (
                        ("Avatar", "FILM [BG]", "en"), ("Vazvishenie", "FILM [BG]", "bg"), ("Rane", "FILMOVI [EXYU]", "sr"),
                        ("Nobody knows it", "FILMOVI [EXYU]", None), ("Love.net", "GREECE [GR]", "bg"))]
            app.apply_provider_languages(rows, [], movie)
            self.assertEqual([item["languages"] for item, *_rest in rows],
                             [["en", "bg"], ["bg"], ["sr"], ["sr", "hr", "bs"], ["bg", "el"]])
            self.assertEqual([item["language"] for item, *_rest in rows], ["mul", "bg", "sr", "mul", "mul"])


def observations(prefix, category, originals, count=40):
    return [(f"{prefix} - Title {index}", category, originals[index % len(originals)])
            for index in range(count)]


class PakistaniCategoryTests(unittest.TestCase):
    """Pakistani categories name the language only of titles nobody else could place."""

    def test_unknown_titles_are_urdu_and_known_ones_keep_their_language(self):
        resolver = CategoryLanguageResolver([])
        for name in ("Pakistani Dramas", "SRS - PAKISTAN", "VOD | Pakistani Telefilms", "URDU 1", "FILMS [PK]", "PK | FILMS"):
            result = resolver.resolve(name)
            self.assertEqual([result.combine(None), result.combine("tr"), result.combine("uz")],
                             [["ur"], ["tr"], ["ur"]], name)
        # Pakistani stage plays are performed in Punjabi, mixed with Urdu.
        self.assertEqual(resolver.resolve("PAKISTAN | STAGE DRAMA").combine(None), ["ur", "pa"])

    def test_a_slip_in_the_metadata_does_not_make_a_pakistani_drama_english_or_arabic(self):
        dramas = CategoryLanguageResolver([]).resolve("Pakistani Dramas")
        self.assertEqual([dramas.combine(code) for code in ("en", "ar", "fa", "pt")], [["ur"]] * 4)
        self.assertEqual([dramas.combine(code) for code in ("hi", "pa", "tr", "ur")], [["hi"], ["pa"], ["tr"], ["ur"]])
        for movie in (False, True):
            item = {"title": "Dil Awaiz", "category": {"name": "PAKISTANI DRAMA"}, "originalLanguage": "en",
                    "language": "und", "languages": ["und"]}
            app.apply_provider_languages([(item, (), True, False)], ["PAKISTANI DRAMA"], movie)
            self.assertEqual(item["languages"], ["ur"])

    def test_other_languages_and_mixed_markets_are_not_urdu(self):
        resolver = CategoryLanguageResolver([])
        for name in ("INDIA & PAKISTAN", "PAKISTANI PUNJABI", "PUNJABI MOVIES", "PAKET 4K", "TURKISH IN URDU"):
            self.assertIsNone(resolver.resolve(name), name)

    def test_series_and_movies_in_the_catalog(self):
        def items(movie):
            rows = [("Mera Yaar", None, False), ("Kuzey Guney", "tr", True), ("Maula Jatt", "pa", True),
                    ("Zindagi (Hindi)", None, False)]
            made = [({"title": title, "category": {"name": "Pakistani Dramas"}, "originalLanguage": original,
                      "language": "und", "languages": ["und"]}, (), verified, False) for title, original, verified in rows]
            app.apply_provider_languages(made, ["Pakistani Dramas"], movie)
            return [(item["language"], item["languages"]) for item, *_rest in made]
        self.assertEqual(items(False), [("ur", ["ur"]), ("tr", ["tr"]), ("pa", ["pa"]), ("hi", ["hi"])])
        self.assertEqual([language for language, _all in items(True)][0], "ur")
        self.assertEqual([language for language, _all in items(True)][2:], ["pa", "hi"])


class TitleCodeTests(unittest.TestCase):
    def profile(self):
        items = (observations("DE", "VOD - GERMANY 1990-2023 [DE]", ["en"])
                 + observations("GR", "VOD - GREECE [GR]", ["en", "el"])
                 + observations("AR", "VOD - أفلام عربية", ["ar", None])
                 + observations("TM", "VOD - INDIA", ["ta", "ta", "te", "en"])
                 + observations("MA", "VOD - INDIA", ["ml", "ml", "ta", "en"])
                 + observations("IN", "VOD - INDIA", ["hi"] * 8 + ["en", "ta"])
                 + observations("BG", "VOD - BULGARIA FILM [BG]", ["en"])
                 + observations("IS", "VOD - ICELAND [IS]", ["en"])
                 + observations("NF", "VOD - NETFLIX [MULTISUB]", ["en", "ko", "es"]))
        return ProviderLanguageProfile(TAGGED, items)

    def test_codes_are_learned_from_the_providers_own_evidence(self):
        profile = self.profile()
        self.assertTrue(profile.uses_title_codes)
        self.assertEqual({code: profile.title_codes[code] for code in ("de", "gr", "ar", "tm", "ma", "in", "bg", "is", "nf")},
                         {"de": "de", "gr": "el", "ar": "ar", "tm": "ta", "ma": "ml", "in": "hi",
                          "bg": "bg", "is": None, "nf": None})
        self.assertEqual(profile.unresolved()["titleCodes"], [("IS", 40), ("NF", 40)])

    def test_a_title_code_beats_its_category(self):
        profile = self.profile()
        evidence = profile.resolve("AR - Some Film", "VOD - NEW ADDED [EN]")
        self.assertEqual((evidence.codes, evidence.source), (("ar",), "title_tag"))
        self.assertEqual(profile.resolve("TM - Jailer", "VOD - INDIA").combine("en"), ["ta"])
        self.assertEqual(profile.resolve("NF - Squid Game", "VOD - NETFLIX [MULTISUB]"), None)

    def test_a_title_says_that_it_kept_its_sound(self):
        folders = ["VOD - PRIME+ [FR]", "VOD - SPAIN [ES]", "VOD - BAJKI [PL]"]
        profile = ProviderLanguageProfile(folders, sum((observations(folder[-3:-1], folder, ["en"], 40) for folder in folders), []))
        for title, folder, original, expected in (
                ("FR - Sardar Udham (VOSTFR) (2021)", folders[0], "hi", ["hi", "fr"]),
                ("FR - Shelter (2007) vostfr", folders[0], "en", ["en", "fr"]),
                ("FR - Annette (VOSTFR) (2021)", folders[0], "fr", ["fr"]),
                ("FR - Ghodwa (2022)(VOSTFR)", folders[0], None, ["fr"]),
                ("FR - Sardar Udham (2021)", folders[0], "hi", ["fr"]),
                ("FR - Narco Sub (2021)", folders[0], "en", ["fr"]),  # a name
                ("PL - WONKA (2023) NAPISY", folders[2], "en", ["en", "pl"]),
                ("ES - Dune (VOSE) (2021)", folders[1], "en", ["en", "es"]),
                ("ES - Dune (VOSTFR) (2021)", folders[1], "en", ["es"]),  # another language's word
                ("ES - Dune (ENG-SUB) (2021)", folders[1], "en", ["es"])):
            with self.subTest(title=title):
                self.assertEqual(profile.resolve(title, folder).of_copy(title).combine(original), expected)

    def test_a_title_says_that_it_was_dubbed(self):
        bulgarian, greek, arabic, polish = folders = ["VOD - BULGARIA FILM [BG]", "VOD - GREECE [GR]", "VOD - ARABIC [AR]",
                                                      "VOD - LEKTOR / DUBBING / NAPISY [PL]"]
        profile = ProviderLanguageProfile(folders, sum((observations(folder[-3:-1], folder, ["en"], 40) for folder in folders), []))
        for title, folder, original, expected in (
                ("BG - Josephine (2013) BG AUDIO", bulgarian, "fr", ["bg"]),
                ("BG - Dogs at the Opera (2023) BG.AUDIO", bulgarian, "ru", ["bg"]),
                ("BG - Josephine (2013)", bulgarian, "fr", ["fr", "bg"]),
                ("BG - Coming 2 America (2021) Dual-Audio", bulgarian, "en", ["en", "bg"]),
                ("GR - DC League of Super-Pets (2022)GR-AUDIO", greek, "en", ["el"]),
                ("GR - Minions: The Rise of Gru (GR dubbed 2022)", greek, "en", ["el"]),
                ("GR - 7 Bears (2025) (FR AUDIO)", greek, "fr", ["fr", "el"]),  # another language's sound
                ("AR - Detective Conan: The Scarlet Bullet Dubbed (2021)", arabic, "ja", ["ar"]),
                ("AR - \u0645\u0633\u0644\u0633\u0644 \u0627\u0644\u0645\u0644\u0643\u0629 \u0645\u062f\u0628\u0644\u062c", arabic, "tr", ["ar"]),
                ("PL - BARBIE (2023) DUBBING", polish, "en", ["pl"]),
                ("PL - KOD 8 (2019) LEKTOR IVO", polish, "en", ["pl"]),
                ("PL - LEKTOR (2008)", polish, "en", ["en", "pl"]),  # a name
                ("PL - DEADPOOL & WOLVERINE (2024) DUBBING + NAPISY", polish, "en", ["en", "pl"])):
            with self.subTest(title=title):
                self.assertEqual(profile.resolve(title, folder).of_copy(title).combine(original), expected)

    def test_a_folder_with_subtitles_says_what_its_unidentified_shows_speak(self):
        folder = "SRS - TURKISH ALBANIAN SUB [ALB]"
        profile = ProviderLanguageProfile([folder], observations("AL", "SRS - ALBANIAN SERIES [ALB]", ["en"], 60)
                                          + observations("AL", folder, [None], 10))
        evidence = profile.resolve("AL - Ayni Yagmur Altinda (2026)", folder)
        self.assertEqual(evidence.combine(None), ["tr", "sq"])
        self.assertEqual(evidence.combine("ar"), ["ar", "sq"])  # identified: made in Arabic
        self.assertEqual(profile.resolve("AL - Avatar", "SRS - ALBANIAN SERIES [ALB]").combine(None), ["sq"])

    def test_a_code_can_mean_another_language_in_one_folder(self):
        def learned(originals, folder="VOD - INDIA"):
            rows = (observations("GR", "VOD - GREECE [GR]", ["en", "el"], 120)
                    + observations("BG", "VOD - BULGARIA FILM [BG]", ["en"], 120)
                    + observations("GR", folder, originals.get("gr", ["gu"]))
                    + observations("BG", folder, originals.get("bg", ["bn", "bn", "bn", "en"])))
            return ProviderLanguageProfile(TAGGED, rows)

        profile = learned({"gr": ["gu", "gu", "gu", None]})
        self.assertEqual(profile.folder_codes, {("gr", "VOD - INDIA"): "gu", ("bg", "VOD - INDIA"): "bn"})
        for title, folder, original, expected in (
                ("GR - Hellaro", "VOD - INDIA", "gu", ["gu"]), ("GR - Karma 2023", "VOD - INDIA", None, ["gu"]),
                ("BG - House of Gucci", "VOD - INDIA", "en", ["bn"]), ("GR - Poor Things", "VOD - GREECE [GR]", None, ["el"])):
            with self.subTest(title=title):
                self.assertEqual(profile.resolve(title, folder).combine(original), expected)
        self.assertEqual(profile.resolve("BG - Avatar", "VOD - BULGARIA FILM [BG]").combine("en"), ["en", "bg"])
        # Too few, no majority, or a folder that names its language itself: the general meaning stays.
        self.assertEqual(learned({"gr": ["gu", None], "bg": ["bn", None]}).folder_codes, {})
        self.assertEqual(learned({"gr": ["gu", "hi"], "bg": ["bn", "en"]}).folder_codes, {})
        self.assertEqual(learned({}, "HINDI FILMS").folder_codes, {})
        self.assertEqual(learned({}, "VOD - NEW ADDED [EN]").folder_codes, {})
        # Films made in English are no sign that a code means English.
        spanish = ProviderLanguageProfile(TAGGED, observations("ES", "VOD - SAGA", ["en"]))
        self.assertEqual((spanish.title_codes["es"], spanish.folder_codes), ("es", {}))

    def test_providers_without_title_codes_never_read_title_words(self):
        items = [("DUNE - Part Two", "Movies", "en"), ("SAW - X", "Movies", "en")] + [
            (f"Film {index}", "Movies", "en") for index in range(60)]
        profile = ProviderLanguageProfile(["Movies"], items)
        self.assertFalse(profile.uses_title_codes)
        self.assertIsNone(profile.resolve("DUNE - Part Two", "Movies"))


class NameBehindCodeTests(unittest.TestCase):
    """"AR - Pan (2015)" is the film Pan, not something in Punjabi, whose code is "pan"."""

    FOLDERS = {"EN": "VOD - NEW ADDED [EN]", "AR": "VOD - أفلام أجنبية", "NL": "VOD - NETHERLAND [NL]",
               "DE": "VOD - GERMANY 1990-2023 [DE]", "NF": "VOD - NETFLIX [MULTISUB]"}

    def languages(self, title, original, folder, others=None, movie=True):
        def item(name, category, language):
            return {"title": name, "category": {"name": category}, "language": "und", "languages": ["und"],
                    "originalLanguage": language}

        if others is None:
            others = [row for code, name in self.FOLDERS.items() for row in observations(code, name, ["en"], 30)]
        wanted = item(title, folder, original)
        app.apply_provider_languages([*((item(*row), [], True, False) for row in others),
                                      (wanted, [], original is not None, False)], list(self.FOLDERS.values()), movie)
        return wanted["languages"]

    def test_a_name_that_is_also_a_code_or_a_language_is_a_name(self):
        for title, original, expected in (
                ("AR - Pan (2015)", "en", ["en", "ar"]), ("EN - It (2017)", "en", ["en"]), ("EN - Fin (2021)", "en", ["en"]),
                ("NL - Ben-Hur (1959)", "en", ["en", "nl"]), ("AR - Hi-Five (2025)", "ko", ["ko", "ar"]),
                ("DE - Dutch (2021)", "en", ["de"]), ("EN - Ben & Ara (2017)", "en", ["en"]), ("AR - It - (2017)", None, ["ar"]),
                ("NF - Ben-Hur (1959)", "en", ["en"])):
            with self.subTest(title=title):
                self.assertEqual(self.languages(title, original, self.FOLDERS[title[:2]]), expected)
        self.assertEqual(self.languages("AR - Dan Da Dan (2024)", "ja", self.FOLDERS["AR"], movie=False), ["ja", "ar"])

    def test_a_label_behind_the_name_still_counts(self):
        for title in ("EN - Pan - Hindi (2015)", "EN - Pan (2015) (Hindi)", "EN - It | Hindi", "NF - Hi [HIN]"):
            with self.subTest(title=title):
                self.assertEqual(self.languages(title, "en", self.FOLDERS[title[:2]]), ["hi"])

    def test_without_codes_the_first_word_is_the_name(self):
        plain = [(f"Film {number}", "Movies", "en") for number in range(60)]
        for title, original, expected in (("RRR - Hindi", "te", ["hi"]), ("Time | Tamil", "en", ["ta"]),
                                          ("Time | Multi Audio", "en", ["en"])):
            with self.subTest(title=title):
                self.assertEqual(self.languages(title, original, "Movies", plain), expected)
        # Nor is a word a code that stands in front of a single title of a provider with codes.
        self.assertEqual(self.languages("RRR - Hindi", "te", self.FOLDERS["EN"]), ["hi"])


class CatalogIntegrationTests(unittest.TestCase):
    def test_movies_and_series_take_profile_languages_below_explicit_labels(self):
        def movie(title, category, original):
            return {"title": title, "category": {"name": category}, "language": "und",
                    "languages": ["und"], "originalLanguage": original}

        dubbed = movie("Avatar", "VOD - GERMANY 1990-2023 [DE]", "en")
        suffixed = movie("Avatar (Hindi)", "VOD - GERMANY 1990-2023 [DE]", "en")
        worded = dict(movie("Avatar", "ENGLISH | NETFLIX", "en"), language="en", languages=["en"])
        app.apply_provider_languages([(dubbed, [], True, False), (suffixed, [], True, False),
                                      (worded, [], True, True)], TAGGED, True)
        self.assertEqual(dubbed["languages"], ["de"])
        self.assertEqual(suffixed["languages"], ["hi"])
        self.assertEqual(worded["languages"], ["en"])

        series = {"title": "Derry Girls", "category": {"name": "VOD - DANMARK [DK]"},
                  "language": "und", "languages": ["und"], "originalLanguage": "en"}
        app.apply_provider_languages([(series, [], True, False)], TAGGED, False)
        self.assertEqual(series["language"], "mul")
        self.assertEqual(series["languages"], ["en", "da"])
        self.assertTrue(series["isMultilingual"])
        self.assertFalse(series["languageListComplete"])
        self.assertEqual(series["languageSource"], "provider_multilingual")
        app.validate_series_metadata(dict(series, originalPlatforms=[], airedEpisodeCount=None,
                                          serverEpisodeCount=None, episodeInventoryComplete=False,
                                          episodeInventoryCheckedAt=None))

    def test_a_label_that_names_no_language_leaves_it_to_the_category(self):
        for movie in (False, True):
            item = {"title": "Unconditional (Multi) (2026)", "category": {"name": "SRS - NEW ADDED [EN]"},
                    "language": "und", "languages": ["und"], "originalLanguage": None}
            app.apply_provider_languages([(item, [], False, False)], TAGGED, movie)
            self.assertEqual(item["languages"], ["en"])


class MovieFolderWordTests(unittest.TestCase):
    """A folder of movies that names languages in words: "ENGLISH | HINDI DUBBED", "VOD | English 2026"."""

    def languages(self, title, folder, original=None, *others, **facts):
        def row(title, folder, original, **facts):
            language, languages = normalize_languages((), folder)
            return ({"title": title, "category": {"name": folder}, "originalLanguage": original, "originalTitle": "\u2014",
                     "voteCount": 500, "language": language, "languages": languages, **facts},
                    (), original is not None, language != "und")
        rows = [row(title, folder, original, **facts), *(row(*other) for other in others)]
        app.apply_provider_languages(rows, [folder], True)
        return rows[0][0]["languages"]

    def test_the_title_names_its_own_copy(self):
        for title, folder, original, expected in (
                ("Rose (2026) [GER]", "VOD | English 2026", "de", ["de"]),
                ("Hellboy (2004) (Tamil)", "ENGLISH 1999-2020", "en", ["ta"]),
                ("Maharaja (2024) (Telugu)", "TAMIL | 2024", "ta", ["te"]),
                ("Alanis (2017) [ESP]", "VOD | English 2010-2019", "es", ["es"]),
                ("Sir\u0101t (2025)(ITA,SPA)", "ENGLISH | FHD 2025", "es", ["it", "es"]),
                ("Black Adam (2022) (HINDI+ENG)", "ENGLISH | FHD 2022", "en", ["hi", "en"]),
                ("Avatar (2009)", "ENGLISH | 4K", "en", ["en"])):
            with self.subTest(title=title):
                self.assertEqual(self.languages(title, folder, original), expected)

    def test_a_title_with_subtitles_is_found_in_the_language_of_its_sound(self):
        self.assertEqual(self.languages("Shelter (2007) VOSTFR", "FRENCH | FILMS", "en"), ["en", "fr"])
        self.assertEqual(self.languages("Shelter (2007)", "FRENCH | FILMS", "en"), ["fr"])

    def test_a_foreign_film_in_an_english_folder_is_found_in_both_languages(self):
        self.assertEqual(self.languages("Extreme Job (2019)", "ENGLISH 1999-2020", "ko"), ["ko", "en"])
        self.assertEqual(self.languages("Jailer (2023)", "TELUGU | 2023", "ta"), ["te"])  # India dubs
        self.assertEqual(self.languages("Extreme Job (2019)", "ENGLISH 1999-2020"), ["en"])
        self.assertEqual(self.languages("Test (2025) (Multi Languages)", "HINDI | 2025", "ta"), ["ta", "hi"])

    def test_a_barely_known_namesake_does_not_say_where_the_film_was_made(self):
        same = {"originalTitle": "Home Alone", "voteCount": 3}
        self.assertEqual(self.languages("Home Alone (2023)", "ENGLISH | 4K", "pt", **same), ["en"])
        self.assertEqual(self.languages("Home Alone (2023)", "ENGLISH | 4K", "pt", **{**same, "voteCount": 30}), ["pt", "en"])
        self.assertEqual(self.languages("Skull (2022)", "ENGLISH | 4K", "es", originalTitle="Calavera", voteCount=0), ["es", "en"])

    def test_a_dub_has_only_the_language_it_was_dubbed_into(self):
        for folder, expected in (
                ("ENGLISH | HINDI DUBBED", ["hi"]), ("ENGLISH | HINDI DUBBED CAM", ["hi"]),
                ("SOUTH INDIAN | HINDI DUBBED", ["hi"]), ("ENGLISH | ARABIC SUBTITLES", ["en", "ar"]),
                ("MULTI LANGUAGE | DUBBED", ["und"]), ("Tamil Dub / Telugu Dub", ["ta", "te"])):
            with self.subTest(folder=folder):
                self.assertEqual(normalize_languages((), folder)[1], expected)
        self.assertEqual(self.languages("T.I.M. (2023)", "ENGLISH | HINDI DUBBED", "en"), ["hi"])
        self.assertEqual(self.languages("Head to Head (2023)(Hin, Eng)", "ENGLISH | HINDI DUBBED"), ["hi", "en"])

    def test_a_language_field_of_the_provider_is_kept(self):
        item = {"title": "Amelie", "category": {"name": "Comedy"}, "originalLanguage": "fr", "language": "nl", "languages": ["nl"]}
        app.apply_provider_languages([(item, (), True, True)], ["Comedy"], True)
        self.assertEqual(item["languages"], ["nl"])

    def test_letters_only_this_provider_uses_are_learned_from_its_films(self):
        def films(mark, original, count=5, folder="VOD | Foreign"):
            return [(f"Film {number} (2026) [{mark}]", folder, original) for number in range(count)]
        french = films("FRN", "fr", 9) + films("FRN", "en", 1)
        for others, mark, expected in (
                (french, "FRN", ["fr"]), (french, "HIN+FRN", ["hi", "fr"]), (films("TAG", "tl"), "TAG", ["tl"]),
                (films("FRN", "fr", 4), "FRN", ["en"]),  # too few to tell
                (films("CAM", "ta", 30), "CAM", ["en"]),  # no language's name
                (films("GMA", "tl", 30), "GMA", ["en"])):  # not German either
            with self.subTest(mark=mark, others=len(others)):
                self.assertEqual(self.languages(f"Rose (2026) [{mark}]", "VOD | English 2026", None, *others), expected)


class CountryBehindTitleTests(unittest.TestCase):
    """"FR - Elite (2018) (ES)" is the French copy of a Spanish show."""

    FOLDER = "SRS - SERIES"

    def shows(self, marks=(("US", "en"), ("ES", "es"), ("DE", "de"), ("AR", "es"))):
        """Forty identified shows in each of four codes, with the country they were made in behind the title."""
        return [({"title": f"{code} - Show {number} (2020) ({marks[number % len(marks)][0]})",
                  "category": {"name": self.FOLDER}, "originalLanguage": marks[number % len(marks)][1]}, [], True, False)
                for code in ("FR", "DE", "EN", "NL") for number in range(40)]

    def languages(self, title, original=None, others=None):
        item = {"title": title, "category": {"name": self.FOLDER}, "originalLanguage": original}
        app.apply_provider_languages([*(self.shows() if others is None else others), (item, [], original is not None, False)],
                                     [self.FOLDER], False)
        return item["languages"], item["languageSource"]

    def test_the_code_in_front_names_the_copy_and_the_country_the_original(self):
        for title, original, expected in (
                ("FR - Elite (2018) (ES)", "es", ["fr"]), ("DE - Lupin (2021) (FR)", "fr", ["de"]),
                ("EN - Dark (2017) (DE)", "de", ["de", "en"]), ("NL - Yargi (2021) (TR)", "tr", ["tr", "nl"]),
                ("EN - The Office (2005) (US)", "en", ["en"])):
            with self.subTest(title=title):
                self.assertEqual(self.languages(title, original)[0], expected)

    def test_the_country_stands_in_for_an_original_nobody_identified(self):
        self.assertEqual(self.languages("EN - Vatanim Sensin (2016) (TR)")[0], ["tr", "en"])
        self.assertEqual(self.languages("NL - Cien Dias (2020) (AR)")[0], ["es", "nl"])  # Argentina, not Arabic
        self.assertEqual(self.languages("FR - Tatort (1970) (DE)")[0], ["fr"])
        self.assertEqual(self.languages("NL - Trezor (2026) (SI)")[0], ["nl"])  # Slovenia, not Sinhala
        self.assertEqual(self.languages("Tatort (1970) (DE)")[0], ["de"])  # without a code it is the only label

    def test_a_label_that_is_no_country_still_names_the_copy(self):
        self.assertEqual(self.languages("EN - Money Heist (2017) (Hindi)", "es"), (["hi"], "title_suffix"))

    def test_marks_that_do_not_fit_the_originals_stay_languages(self):
        dubs = self.shows((("ES", "en"), ("DE", "en"), ("FR", "en"), ("IT", "en")))
        self.assertEqual(self.languages("EN - Breaking Bad (2008) (ES)", "en", dubs)[0], ["es"])
        self.assertEqual(self.languages("EN - Elite (2018) (ES)", "es", self.shows()[:20])[0], ["es"])  # too few to tell


class OtherProviderCodeTests(unittest.TestCase):
    def test_wrapped_and_joined_codes_are_read(self):
        rows = [(f"{code} Film {number}", category, None) for number in range(25) for code, category in (
            ("|DE|", "MOVIES"), ("\u2503FR\u2503", "MOVIES"), ("[ES]", "MOVIES"),
            ("4K-IT -", "MOVIES"), ("FR-HDR -", "MOVIES"), ("IN-TL -", "TAMIL"))]
        profile = ProviderLanguageProfile((), rows)
        for title, language in (("|DE| Avatar", "de"), ("\u2503FR\u2503 Avatar", "fr"), ("[ES] Avatar", "es"),
                                ("4K-IT - Avatar", "it"), ("FR-HDR - Avatar", "fr"), ("IN-TL - Avatar", "ta")):
            with self.subTest(title=title):
                self.assertEqual(profile.resolve(title, "MOVIES").codes, (language,))
        self.assertIsNone(title_code("[REC]"))


class ShowFolderTests(unittest.TestCase):
    """The language of a show's folder, for shows whose title names none."""

    def test_a_folder_that_names_one_language_gives_it_to_its_shows(self):
        resolver = CategoryLanguageResolver()
        for name, code in (("SUN TAMIL", "ta"), ("ZEE KANNADA", "kn"), ("Hotstar Series - Malayalam", "ml"),
                           ("Zee5 Series - Hindi", "hi"), ("TURKISH", "tr"), ("Chorki/Bangla", "bn")):
            with self.subTest(name=name):
                self.assertEqual(resolver.named(name).codes, (code,))

    def test_folders_of_every_country_or_of_several_languages_say_nothing(self):
        resolver = CategoryLanguageResolver()
        for name in ("ENGLISH | NETFLIX", "KOREAN (MULTI LANGUAGE)", "Netflix Series - Tamil, Telugu", "TURKISH IN URDU",
                     "Hindi / Gujrati Shemaroo",
                     "SRS - SOMALIA TURKISH SERIES [SO]", "Pakistani Dramas", "STAR JALSHA", "Netflix Series", "", None):
            with self.subTest(name=name):
                self.assertIsNone(resolver.named(name))

    def test_the_copy_in_a_language_folder_is_not_the_original(self):
        rows = [({"title": "Loki", "category": {"name": "TURKISH"}, "originalLanguage": "en"}, [], True, False),
                ({"title": "Loki", "category": {"name": "DISNEY PLUS"}, "originalLanguage": "en"}, [], True, False),
                ({"title": "Loki (Hindi)", "category": {"name": "TURKISH"}, "originalLanguage": "en"}, [], True, False),
                ({"title": "Kayal", "category": {"name": "SUN TAMIL"}, "originalLanguage": None}, [], False, False)]
        app.apply_provider_languages(rows, [], False)
        self.assertEqual([row[0]["languages"] for row in rows], [["tr"], ["en"], ["hi"], ["ta"]])

    def test_a_channel_folder_speaks_the_language_of_its_identified_shows(self):
        def rows(folder, languages, unknown="Unknown Show"):
            return [({"title": f"{folder} {number}", "category": {"name": folder}, "originalLanguage": code,
                      "voteCount": 40}, [], True, False)
                    for number, code in enumerate(languages)] + [
                    ({"title": unknown, "category": {"name": folder}, "originalLanguage": None}, [], False, False)]
        lists = (rows("STAR JALSHA", ["bn"] * 16 + ["ur", "en"]) + rows("GEMINI", ["te"] * 4)
                 + rows("MIXED", ["hi"] * 12 + ["en"] * 6) + rows("SKY ONE", ["en"] * 30, unknown="Another Show"))
        app.apply_provider_languages(lists, [], False)
        unknown = {row[0]["category"]["name"]: row[0]["languages"] for row in lists if row[0]["originalLanguage"] is None}
        self.assertEqual(unknown["STAR JALSHA"], ["bn"])
        self.assertEqual((unknown["GEMINI"], unknown["MIXED"]), (["und"], ["und"]))
        # The one Urdu show of the folder keeps its own language.
        self.assertIn(["ur"], [row[0]["languages"] for row in lists if row[0]["category"]["name"] == "STAR JALSHA"])

    def test_a_match_nobody_voted_on_does_not_speak_against_its_folder(self):
        def show(title, original, votes=0, network=None, folder="HUM TV"):
            return ({"id": title, "title": title, "category": {"name": folder}, "originalLanguage": original, "voteCount": votes,
                     "originalPlatforms": [{"name": network}] if network else []}, [], original is not None, False)
        rows = [*(show(f"Drama {number}", "ur", 1, "Hum TV") for number in range(12)),
                show("Dil Pe Dastak", "en"), show("Teri Chhaon Mein", "en", 0, "Hum TV"), show("Neem", "en", 3),
                show("Swiping America", "en", 0, "Max"), show("Hashtag", "it"), show("Loki", "en", 8000), show("Zid", None)]
        app.apply_provider_languages(rows, [], False)
        self.assertEqual({row[0]["title"]: row[0]["languages"] for row in rows[12:]}, {
            "Dil Pe Dastak": ["ur"], "Teri Chhaon Mein": ["ur"], "Neem": ["ur"],  # TMDB calls some of these dramas English.
            "Swiping America": ["en", "ur"], "Hashtag": ["it", "ur"], "Loki": ["en"], "Zid": ["ur"]})
        # Too few others, or shows made in English, leave everything as it was.
        for others in ([show(f"Drama {number}", "ur", 1) for number in range(4)],
                       [show(f"Drama {number}", "en", 50) for number in range(12)]):
            rows = [*others, show("Neem", "en"), show("Zid", None)]
            app.apply_provider_languages(rows, [], False)
            self.assertEqual(rows[-2][0]["languages"], ["en"])


if __name__ == "__main__":
    unittest.main()
