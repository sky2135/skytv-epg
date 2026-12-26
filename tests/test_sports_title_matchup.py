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

    def test_the_second_name_ends_where_the_description_runs_on(self):
        """Christmas 2026: "Baseball: Melbourne v NZ D'Blacks G" and "Rugby: Stade Français Paris v Northampton Saints C"."""
        for title, description, expected in (
            ("Baseball", "Melbourne v NZ D'Blacks G1 Footage from game one of the series.", "Melbourne v NZ D'Blacks"),
            ("Premier League", "PL: Everton v Sunderland Coverage of Match Week 17 of the Premier League.",
             "Everton v Sunderland"),
            ("Test Cricket", "South Africa v England Temba Bavuma’s South Africa meet Joe Root’s England in Durban.",
             "South Africa v England"),
            ("Test Cricket", "2nd Test, Day 1: South Africa v England South Africa welcome Stephen Fleming's England.",
             "South Africa v England"),
            ("Scottish Football", "Kilmarnock v Rangers Kilmarnock and Rangers face off at Rugby Park.",
             "Kilmarnock v Rangers"),
            ("Football", "St. Mirren v Heart of Midlothian The Marbill Coaches Stadium hosts the game.",
             "St. Mirren v Heart of Midlothian"),
            ("Rugby Union", "Stade Français Paris v Northampton Saints Coverage of the pool game.",
             "Stade Français Paris v Northampton Saints"),
            ("Champions League", "Aston Villa vs. Paris Saint-Germain From Villa Park in Birmingham.",
             "Aston Villa v Paris Saint-Germain"),
            ("FA Cup", "Manchester City vs. Bradford City Quarterfinal.", "Manchester City v Bradford City"),
            ("Africa Cup of Nations Football", "E67 — Morocco vs Niger Africa Cup of Nations 2027.", "Morocco v Niger"),
            ("Premier League", "Hull City vs Liverpool [4K]Premier League 26/27.", "Hull City v Liverpool"),
            ("Premier League", "PL: TOT v BOU Goal Rush focusing on Tottenham Hotspur v Bournemouth and also the other "
             "games.", "Tottenham Hotspur v Bournemouth"),
            ("Women's Test Cricket", "Day 1: England v India For the first time in history, Lord's hosts it.",
             "England v India"),
            ("Bundesliga Soccer", "FC Bayern München vs. Werder Bremen Bayern Munich (16-3-1) aim to extend their lead "
             "as they host Werder Bremen (8-6-6). Bayern lost there.", "FC Bayern München v Werder Bremen"),
            ("Beach Soccer", "'S26/E25'. Poland vs. Belgium battle in the BSWW Euro Beach League Moldova.",
             "Poland v Belgium"),
        ):
            with self.subTest(description):
                self.assertEqual(f"{title}: {expected}", sports_title_with_matchup(title, description))

    def test_a_sentence_names_the_teams(self):
        for description, expected in (
            ("The Boston Celtics (20-9) host the Miami Heat (15-15) in NBA regular-season play.",
             "Boston Celtics v Miami Heat"),
            ("Watch Basketball action as Portland Trail Blazers takes on Detroit Pistons .",
             "Portland Trail Blazers v Detroit Pistons"),
            ("The No. 17 Oklahoma Sooners visit the No. 23 Missouri Tigers in SEC play.",
             "Missouri Tigers v Oklahoma Sooners"),
        ):
            with self.subTest(description):
                self.assertEqual(f"Live: Basketball: {expected}",
                                 sports_title_with_matchup("Live: Basketball", description))

    def test_of_several_games_none_is_the_one(self):
        for title, description in (
            ("EFL Cup Goals", "All the goals, including Bolton v Burnley, Stoke v Wrexham and Hull v Luton."),
            ("Europa League Show", "The best of Crystal Palace v TSG Hoffenheim and Sunderland v Dinamo Zagreb."),
            ("Orlando Soccer Insider", "Evan Weston and Miguel Gallardo host Orlando Soccer Insider."),
            ("NHL Hockey: Bruins at Islanders", "Boston v New York from UBS Arena."),
            # The first sentence is no team, and an old game keeps its plain title.
            ("Spanish Primera Division Soccer", "Matchday 17 of Liga. Real Madrid face Deportivo in the Riazor Stadium."),
        ):
            with self.subTest(description):
                self.assertEqual(title, sports_title_with_matchup(title, description))

    def test_live_coverage_says_so(self):
        """New Zealand's Sky has "Premier League" as a title, and "LIVE coverage" or "Highlights" below it."""
        coverage = "coverage of Match Week 17 of the Premier League between Fulham and Brighton & Hove Albion at Craven Cottage."
        for title, description, expected in (
            ("Premier League", f"PL: Fulham v Brighton LIVE {coverage}", "Live: Premier League: Fulham v Brighton"),
            ("Premier League", f"LIVE {coverage}", "Live: Premier League: Fulham v Brighton & Hove Albion"),
            ("Test Cricket", "Live coverage from the 3rd Test as Australia takes on New Zealand at the MCG.",
             "Live: Test Cricket: Australia v New Zealand"),
            ("Live: NHL Hockey", "Centre Bell is the venue for this fixture between the Montreal Canadiens and the "
             "Toronto Maple Leafs.", "Live: NHL Hockey: Montreal Canadiens v Toronto Maple Leafs"),
            # An old game keeps its plain title. With the teams it would look like one that is on now.
            ("Premier League", f"C{coverage[1:]}", "Premier League"),
            ("NHL Hockey", "Centre Bell is the venue for this fixture between the Montreal Canadiens and the "
             "Toronto Maple Leafs.", "NHL Hockey"),
            # Already marked, or no game.
            ("PREMIER LEAGUE LIVE: FULHAM v BRIGHTON", f"LIVE {coverage}", "PREMIER LEAGUE LIVE: FULHAM v BRIGHTON"),
            ("Premier League", "Live coverage from the draw in London.", "Premier League"),
        ):
            with self.subTest(description):
                self.assertEqual(expected, sports_title_with_matchup(title, description))

    def test_a_show_about_an_old_game_says_so(self):
        """The app takes "Arsenal v Man Utd" for the game and shows it as on now."""
        for title, description, expected in (
            ("Premier League", "PL: Arsenal v Man Utd Hls Highlights of Match Week 16 of the Premier League.",
             "Premier League: Arsenal v Man Utd (highlights)"),
            ("A-League: Women", "ALW: Adelaide Utd v Mariners Ext. Hls Extended highlights from Round 9 of the Women's "
             "A-League.", "A-League: Women: Adelaide Utd v Mariners (highlights)"),
            ("A-League", "ALM: Macarthur v Mariners Ext Hls Extended highlights from Round 9 of the A-League Men.",
             "A-League: Macarthur v Mariners (highlights)"),
            ("Champions League", "Watch Soccer action highlights as Club Brugge takes on Napoli.",
             "Champions League: Club Brugge v Napoli (highlights)"),
            ("Intl Cricket: Australia v BLACKCAPS", "Highlights from Day 3 of the third Test match.",
             "Intl Cricket: Australia v BLACKCAPS (highlights)"),
            ("Premier League", "Nine presents a replay of the 2026/27 Premier league match - Arsenal v Man United.",
             "Premier League: Arsenal v Man United (replay)"),
            ("AFL Thrillers - 2014 R16 PA v ESS", "Take a look back at the best matches between these sides.",
             "AFL Thrillers - 2014 R16 PA v ESS (replay)"),
            ("Premier League Fan's Vote", "1997:Coventry City v Manchester United Enjoy the greatest game of the club.",
             "Premier League Fan's Vote: Coventry City v Manchester United (replay)"),
            # What says so itself, or is live, stays as it is.
            ("BBL HL 26/27: MLR v HBH", "'Big Bash Twenty20 Blitz Highlights - Melbourne Renegades vs Hobart Hurricanes'.",
             "BBL HL 26/27: MLR v HBH"),
            ("Live: Test - AUS v NZL Day 2 Post Game", "Highlights of the day with our expert panel.",
             "Live: Test - AUS v NZL Day 2 Post Game"),
            ("Premier League: Hull City v Liverpool", "Live coverage, then the highlights show.",
             "Premier League: Hull City v Liverpool"),
        ):
            with self.subTest(title):
                self.assertEqual(expected, sports_title_with_matchup(title, description))


if __name__ == "__main__":
    unittest.main()
