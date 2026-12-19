import unittest

from scripts.build_epg_streaming import sports_title_with_matchup


class SportsTitleMatchupTest(unittest.TestCase):
    def test_tour_description_names_host_first(self):
        self.assertEqual(
            "Live - One-Day International Cricket: India v Sri Lanka, 3rd ODI",
            sports_title_with_matchup(
                "Live - One-Day International Cricket",
                "3rd ODI of the Sri Lanka tour of India, 2026 takes place at the Narendra Modi Stadium.",
            ),
        )

    def test_versus_in_description(self):
        self.assertEqual(
            "Live - Premier League Football: Manchester United v Liverpool",
            sports_title_with_matchup("Live - Premier League Football",
                                      "Manchester United v Liverpool from Old Trafford."),
        )

    def test_titles_that_name_sides_or_are_not_sport_are_kept(self):
        kept = "Live - One Day International: India vs. Sri Lanka; Mid Show"
        self.assertEqual(kept, sports_title_with_matchup(kept, "England v Australia"))
        self.assertEqual("DJ Mix", sports_title_with_matchup("DJ Mix", "Alpha v Beta"))
        self.assertEqual("Live: One-Day International Cricket",
                         sports_title_with_matchup("Live: One-Day International Cricket", "3rd ODI."))
        self.assertEqual("Live - Test Cricket", sports_title_with_matchup("Live - Test Cricket", ""))


if __name__ == "__main__":
    unittest.main()
