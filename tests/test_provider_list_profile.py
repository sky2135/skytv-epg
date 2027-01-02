from __future__ import annotations

import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import auto_match_inventory as automatch
import build_epg_streaming as builder
import provider_list_profile as profile
import read_provider_list as reader
import register_names
import second_guide_source
from playlist import Channel
from tests.test_build_epg_streaming import _mapping_bytes, _mapping_row

NOW = 1_800_000_000
INDIA = ("Zee.Keralam", "Asianet", "Surya", "Mazhavil.Manorama", "Amrita", "Kairali", "Jaihind",
         "Flowers", "Media.One", "Reporter", "Janam", "Safari")
TURKEY = ("Kanal.D", "Show", "Teve2", "Halk", "Sozcu", "Beyaz", "Tele1", "Ulke", "Fox.Life",
          "Kanal.7", "Tivibu.Spor", "A.Haber")
ARABIC = ("Aghapy", "SAT.7.Kids", "CTV.Coptic", "Noursat", "Al.Karma", "ME.Sat", "Suboro",
          "Mar.Mari", "Al.Horreya", "Nour.Mariam")
CATALOG = (
    *(f"{name}.in" for name in INDIA), *(f"{name}.HD.tr" for name in TURKEY),
    *(f"{name}.ae" for name in ARABIC), *(f"Swiss.{n}.Regional.ch" for n in range(50)),
    *(f"Malaysia.{n}.Regional.my" for n in range(50)),
    "Disney.Channel.in", "DISNEY.CHANNEL.tr", "Disney.Channel.HD.us2", "NTV.HD.tr", "NTV.HD.ca2",
    "Film4.HD.uk", "[TV4FILM].TV4.Film.se", "Sky.Sports.Golf.HD.ie", "AMC.HD.us2",
    "AMC.HD.(Pacific).us2", "Zee.TV.HD.uk", "Zee.TV.HD.UK.in", "Caracol.co", "Canal.7.HD.uy",
    "Canal.7.cr", "Syria.TV.ae", "Sportsnet.4K.ca2", "Sportsnet.East.ca2", "NFL-NewYorkJets.us",
    "Eleven.Sports.1.pl", "NDTV.24x7.in", "Friends.in",
)


def names(ids, style):
    return [(style(name.replace(".", " ")), "Everything") for name in ids]


def learn(rows):
    return profile.ListProfile(rows, profile.GuideCatalog.from_ids(CATALOG))


def guide(rows, name, category="Everything"):
    learned = learn([*rows, (name, category)])
    found = learned.candidates(learned.read(name, category))
    return found[0] if found else ""


class UnfamiliarListTests(unittest.TestCase):
    """The same channels must be recognised however a provider writes them."""

    STYLES = {
        "country code": lambda n: f"TR: {n}",
        "three letters": lambda n: f"TUR | {n} ᴴᴰ",
        "box drawing": lambda n: f"┃TR┃ {n} FHD",
        "bracketed word": lambda n: f"[Turkey] {n} (1080p)",
        "flag": lambda n: f"🇹🇷 {n}",
        "stars and small capitals": lambda n: f"★ TR ★ {n} ʜᴅ",
        "country last": lambda n: f"{n} HD (TR)",
        "dots, lower case": lambda n: "tr." + n.lower().replace(" ", "_") + "_hd",
        "quality first": lambda n: f"4K - TR - {n}",
        "code this provider invented": lambda n: f"QX7 ▎ {n}",
        "numbered, no label": lambda n: f"014. {n}",
    }

    def test_every_style_reaches_the_same_guides(self):
        for label, style in self.STYLES.items():
            rows = names(TURKEY, style)
            learned = learn(rows)
            found = [learned.candidates(learned.read(*row))[:1] for row in rows]
            with self.subTest(style=label):
                self.assertEqual(found, [(f"{name}.HD.tr",) for name in TURKEY])

    def test_native_category_is_enough(self):
        self.assertEqual(guide([], "Kanal D", "TÜRKİYE | ULUSAL"), "Kanal.D.HD.tr")

    def test_same_code_means_what_each_list_uses_it_for(self):
        self.assertEqual(guide(names(INDIA, lambda n: f"MY: {n}"), "MY: Disney Channel"), "Disney.Channel.in")
        self.assertEqual(guide(names(ARABIC, lambda n: f"CH - {n}"), "CH - Noursat"), "Noursat.ae")
        # Without evidence against it, a country code keeps its usual meaning.
        self.assertEqual(guide([], "TR: Disney Channel"), "DISNEY.CHANNEL.tr")

    def test_subject_labels_are_never_a_country(self):
        rows = names(INDIA, lambda n: f"NEWS | {n}")
        self.assertEqual(learn(rows).read("NEWS | Surya", "").markets, ())


class SafetyTests(unittest.TestCase):
    def test_other_country_and_other_coast_are_not_the_same_channel(self):
        self.assertEqual(guide([], "PL: Disney Channel"), "")
        self.assertEqual(guide([], "US: AMC (West)"), "AMC.HD.(Pacific).us2")
        self.assertEqual(guide([], "US: AMC HD"), "AMC.HD.us2")
        self.assertEqual(guide([], "CA: Sportsnet East HD"), "Sportsnet.East.ca2")

    def test_headings_and_numbered_names_need_a_country(self):
        self.assertEqual(guide([], "##### SY - SYRIA #####"), "")
        self.assertEqual(guide([], "SY - SYRIA TV"), "Syria.TV.ae")
        self.assertEqual(guide([], "LAT - CANAL 7", "|AM| GUATEMALA"), "")
        self.assertEqual(guide([], "LAT - CANAL 7", "|AM| COSTA RICA"), "Canal.7.cr")
        self.assertEqual(guide([], "LAT - CARACOL", "|AM| COLOMBIA"), "Caracol.co")

    def test_wrong_country_guide(self):
        learned = learn([])

        def fix(*row):
            return learned.foreign_guide(*row)[0]

        self.assertEqual(fix("TR | DISNEY CHANNEL", "INT | Turkey", "Disney.Channel.in"), ("DISNEY.CHANNEL.tr",))
        self.assertEqual(fix("TR: NTV HD", "TURKEY", "NTV.HD.ca2"), ("NTV.HD.tr",))
        self.assertEqual(fix("|SW| TV4 FILM", "INT | Scandinavia", "Film4.HD.uk"), ("[TV4FILM].TV4.Film.se",))
        # Right country, its Irish twin, a category that disagrees, or a row
        # that names the current guide's country itself: all left alone.
        self.assertEqual(fix("TR | DISNEY CHANNEL", "INT | Turkey", "DISNEY.CHANNEL.tr"), ())
        self.assertEqual(fix("UK: Sky Sports Golf", "UK SPORTS", "Sky.Sports.Golf.HD.ie"), ())
        self.assertEqual(fix("Disney Channel (TR)", "INDIA KIDS", "Disney.Channel.in"), ())
        self.assertEqual(fix("IN - ZEE TV UK", "|AS| INDIA", "Zee.TV.HD.uk"), ())

    def test_a_foreign_guide_stays_only_for_the_same_channel(self):
        ids = ["Cartoon.Network.HD.us2", "Cartoon.Network.dk", "Zee.Cinema.HD.in", "Sky.News.HD.uk", "Sky.News.ie",
               "SkyNewsUK.au", "Racing.TV.uk", "The.Family.Channel.us2", "4.TV.in", "Euronews.uk", "Euronews.al.dk",
               "beIN.Sports.USA.HD.us2", "beIN_SPORTS7_DIGITAL_Mono_EN.bein", "beIN_SPORTS1_DIGITAL_Mono_AR.bein",
               "ATN.Star.Plus.ca2", "STAR.PLUS.in", "RSI.La.1.ch", "KTV.in", "MTV.Music.uk", "MTV.Music.de"]
        learned = profile.ListProfile([("X", "")], profile.GuideCatalog.from_ids(ids))
        for name, category, guide_id, stays in (
            ("AL: Cartoon Network HD", "INT | Albania", "Cartoon.Network.HD.us2", False),
            ("AL: Family HD", "INT | Albania", "The.Family.Channel.us2", False),
            ("TR | TV 4 TV", "INT | Turkey", "4.TV.in", False),
            ("|AU| SKY News", "AUSTRALIA", "Sky.News.HD.uk", False),   # Australia has another Sky News
            ("AU - RACING", "|AU| AUSTRALIA", "Racing.TV.uk", False),  # not the whole name
            ("US beIN SPORTS 7", "US | Sports", "beIN_SPORTS7_DIGITAL_Mono_EN.bein", False),
            ("MY beIN Sports 1", "MALAYSIA", "beIN_SPORTS1_DIGITAL_Mono_AR.bein", False),
            ("AL: MY Music", "INT | Albania", "KTV.in", False),        # two countries, and neither is India
            ("NL: Zee Cinema", "NETHERLANDS", "Zee.Cinema.HD.in", True),
            ("NO: Sky News", "NORWAY", "Sky.News.HD.uk", True),
            ("SE: Euronews", "SWEDEN", "Euronews.uk", True),
            ("US (IN) SET Max", "USA ASIAN", "ATN.SET.Max.ca", True),
            ("IT: RSI La 1", "ITALY", "RSI.La.1.ch", True),            # a neighbour's
            ("TM: KTV (USA)", "TAMIL", "KTV.in", True),                # the category names India
            ("Sky News", "", "Sky.News.HD.uk", True),
        ):
            with self.subTest(name=name):
                self.assertEqual(learned.foreign_guide(name, category, guide_id)[1], stays)


class BuilderLaneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = builder.create_database(Path(self.temp.name) / "test.sqlite")
        self.addCleanup(self.db.close)

    def schedule(self, *channels, titles=("Morning news", "Evening film"), subtitles=()):
        for channel in channels:
            self.db.execute("INSERT OR IGNORE INTO channels VALUES(?,?,?,?,?)",
                            ("epgshare01", channel, channel, channel, ""))
            for index, title in enumerate(titles):
                start = NOW - 600 + index * 4 * 3600
                self.db.execute("INSERT INTO programmes VALUES(?,?,?,?,?,?,?,?,?,?)",
                                ("epgshare01", channel, start, start + (1 + index) * 4 * 3600,
                                 title, subtitles[index] if subtitles else "", "", "[]", 0, "{}"))

    def rows(self, *items):
        raws = []
        for index, (name, category, action, epg_id) in enumerate(items):
            dummy = action in {"AUTO_DUMMY"}
            raw = _mapping_row(
                server_id="server_2", stream_id=str(index + 1), channel_name=name,
                category_name=category, epg_id=epg_id, source="dummy" if dummy else "epgshare01",
                epg_feed="DUMMY_CHANNELS" if dummy else "ALL_SOURCES1")
            raw["action"] = action
            raws.append(raw)
        return builder.parse_mapping_csv(_mapping_bytes(raws), {"server_2"}, require_enabled_servers=False)

    def connect(self, rows, catalog=CATALOG):
        return builder.apply_learned_guide_connections(rows, self.db, catalog_ids=catalog, now_epoch=NOW)

    def test_an_empty_listing_hides_no_full_one_of_the_same_channel(self):
        """EPGShare has "Nat.Geo.Wild.tr" without programmes, and "NATIONAL.GEOGRAPHIC.WILD.tr" with them."""
        listed = ("Nat.Geo.Wild.tr", "NATIONAL.GEOGRAPHIC.WILD.tr", "Star.Channel.tr", "Stars.TV.tr", "Kanal.A.tr", "Kanal.A.Avrupa.tr")
        self.schedule("NATIONAL.GEOGRAPHIC.WILD.tr", "Stars.TV.tr", "Kanal.A.Avrupa.tr")
        rows = self.rows(*((name, "TURKEY", "AUTO_DUMMY", "Variety.Dummy.us")
                           for name in ("TR: NAT GEO WILD HD", "TR: STAR CHANNEL", "TR: KANAL A")))
        output, stats = self.connect(rows, (*CATALOG, *listed))
        self.assertEqual(output[0].epg_id, "NATIONAL.GEOGRAPHIC.WILD.tr")
        self.assertEqual([row.uses_local_synthetic for row in output], [False, True, True])
        self.assertEqual((stats["connectedRows"], stats["noCurrentScheduleRows"]), (1, 2))

    def test_wrong_country_guide_is_replaced_only_when_machine_chosen(self):
        self.schedule("DISNEY.CHANNEL.tr")
        name = ("TR | DISNEY CHANNEL", "INT | Turkey")
        rows = self.rows((*name, "AUTO_EPGSHARE", "Disney.Channel.in"), (*name, "MANUAL", "Disney.Channel.in"),
                         (*name, "APPROVED", "Disney.Channel.in"), (*name, "AUTO_EPGSHARE", "Disney.Channel.in"))
        rows[3] = replace(rows[3], reason=builder.EFFECTIVE_QUARANTINE_REASON)
        output, stats = self.connect(rows)
        self.assertEqual(output[0].epg_id, "DISNEY.CHANNEL.tr")
        self.assertEqual(output[0].metadata_evidence["guideConnection"]["replacedOtherCountryGuide"],
                         "Disney.Channel.in")
        self.assertEqual(output[1:], rows[1:])
        self.assertEqual((stats["correctedCountryRows"], stats["connectedRows"]), (1, 0))

    def test_a_row_without_its_own_guide_gets_the_one_under_the_channels_name_of_today(self):
        self.schedule("Show.HD.tr", "NTV.HD.tr", "NTV.HD.ca2")
        names = profile.TodaysNames({("tr", ("kanal", "old")): profile.TodaysName(("ntv",), only_here=False),
                                     ("tr", ("show",)): profile.TodaysName(("ntv",), only_here=False)})
        rows = self.rows(("TR: KANAL OLD FHD", "TURKEY", "AUTO_DUMMY", "Variety.Dummy.us"),
                         ("TR: SHOW", "TURKEY", "AUTO_DUMMY", "Variety.Dummy.us"),
                         ("TR: KANAL OLD FHD", "TURKEY", "AUTO_EPGSHARE", "NTV.HD.ca2"))  # another country's
        output, stats = builder.apply_learned_guide_connections(
            rows, self.db, catalog_ids=CATALOG, now_epoch=NOW, names=names)
        self.assertEqual([row.epg_id for row in output], ["NTV.HD.tr", "Show.HD.tr", "NTV.HD.tr"])  # a guide of its own name goes first
        self.assertEqual((stats["connectedRows"], stats["correctedCountryRows"], stats["otherCountryPlaceholderRows"]), (2, 1, 0))
        self.assertTrue(all(row.uses_local_synthetic for row in self.connect(rows)[0][:1]))

    def test_a_wrong_countrys_guide_gives_way_to_a_placeholder(self):
        self.schedule("NTV.HD.ca2")
        name = ("TR: NTV HD", "TURKEY")
        rows = self.rows((*name, "AUTO_EPGSHARE", "NTV.HD.ca2"), (*name, "MANUAL", "NTV.HD.ca2"))
        output, stats = self.connect(rows)
        self.assertTrue(output[0].uses_local_synthetic)
        self.assertEqual((output[0].action, output[0].source_key), ("AUTO_DUMMY", output[0].source_key))
        self.assertEqual(output[0].metadata_evidence["guideWithheld"]["otherCountryGuide"], "NTV.HD.ca2")
        self.assertEqual(output[1], rows[1])
        self.assertEqual((stats["otherCountryPlaceholderRows"], stats["noCurrentScheduleRows"]), (1, 0))

    def test_a_neighbours_guide_gives_way_to_the_channels_own(self):
        kids = ("Motu Patlu", "Doraemon", "Shinchan", "Oggy", "Chhota Bheem", "Rudra", "Pinaki", "Kicko")
        self.schedule("COLORS.HD.in", "Discovery.HD.uk", "Disc.Turbo.uk", "ETV.HD.in")
        self.schedule("COLORS.KANNADA.HD.in", titles=("Nandagokula", "Bigg Boss Kannada"))
        self.schedule("NICK.in", titles=kids)
        self.schedule("Nick.Kannada.in", titles=("మోటు పత్లు",) * len(kids))
        choice = "AUTO_EPGSHARE"
        rows = self.rows(
            ("IN | Colors FHD", "INR | Kannada", choice, "COLORS.HD.in"),
            ("IN | Nick", "INR | Kannada", choice, "NICK.in"),             # one channel in every language
            ("IN | ETV HD", "INR | Kannada", choice, "ETV.HD.in"),         # no such edition
            ("IN | Colors FHD", "INR | Kannada", "MANUAL", "COLORS.HD.in"),
            ("IN | Colors FHD", "IN | Entertainment", choice, "COLORS.HD.in"),
            ("UK | Discovery Turbo", "UK | Documentaries", choice, "Discovery.HD.uk"),
            ("UK | Discovery Channel HD", "UK | Documentaries", choice, "Discovery.HD.uk"),
        )
        output, stats = self.connect(rows, [
            *CATALOG, "COLORS.HD.in", "COLORS.KANNADA.HD.in", "NICK.in", "Nick.Kannada.in", "ETV.HD.in",
            "Discovery.HD.uk", "Disc.Turbo.uk"])
        self.assertEqual([row.epg_id for row in output], [
            "COLORS.KANNADA.HD.in", "NICK.in", "ETV.HD.in", "COLORS.HD.in", "COLORS.HD.in", "Disc.Turbo.uk",
            "Discovery.HD.uk"])
        self.assertEqual(output[0].metadata_evidence["guideConnection"]["replacedNeighbourGuide"], "COLORS.HD.in")
        self.assertEqual((stats["ownListingRows"], stats["correctedCountryRows"]), (2, 0))

    def test_the_programmes_tell_whether_a_language_has_its_own_channel(self):
        kids = ("Titoo", "Fukrey Boyzzz", "Oggy", "Rudra", "Kicko", "Pinaki", "Motu Patlu", "Shinchan")
        self.schedule("Zee.News.in", titles=("Aaj Ki Baat", "Desh Videsh"))
        self.schedule("Zee.Kannada.News.in", "ZEE.TELUGU.NEWS.in", titles=("Suddi", "Varthe"))
        self.schedule("DISCOVERY.KIDS.in", titles=kids)
        self.schedule("Discovery.Kids.Tamil.in", titles=("டிட்டூ",) * len(kids))
        self.schedule("REPUBLIC.TV.in", "Channel.Vision.in")
        self.schedule("R.Bangla.in", titles=("Agnibaan", "Shojashoji"))
        choice = "AUTO_EPGSHARE"
        rows = self.rows(
            ("IN | Zee News Tamil", "INDIA", choice, "Zee.News.in"),
            ("IN | Discovery Kids Hindi", "INDIA", choice, "DISCOVERY.KIDS.in"),
            ("IN | Republic Bangla", "INDIA", choice, "REPUBLIC.TV.in"),
            ("IN | Bangla Vision", "INDIA", choice, "Channel.Vision.in"),
            ("IN | Bangla Vision", "INDIA", "MANUAL", "Channel.Vision.in"))
        output, stats = self.connect(rows, [
            *CATALOG, "Zee.News.in", "Zee.Kannada.News.in", "ZEE.TELUGU.NEWS.in", "DISCOVERY.KIDS.in",
            "Discovery.Kids.Tamil.in", "REPUBLIC.TV.in", "R.Bangla.in", "Channel.Vision.in"])
        self.assertEqual([row.uses_local_synthetic for row in output], [True, False, False, True, False])
        self.assertEqual([row.epg_id for row in output[1:3]], ["DISCOVERY.KIDS.in", "R.Bangla.in"])
        self.assertEqual(output[3].metadata_evidence["guideWithheld"]["otherChannelGuide"], "Channel.Vision.in")
        self.assertEqual(output[4], rows[4])
        self.assertEqual((stats["ownListingRows"], stats["otherChannelPlaceholderRows"],
                          stats["otherCountryPlaceholderRows"], stats["noCurrentScheduleRows"]), (1, 2, 0, 0))

    def test_of_two_listings_of_one_channel_the_one_in_latin_letters_is_taken(self):
        news = ("Morning News", "Debate", "Headlines", "Weather", "Sports News", "Evening News", "Late News")
        hindi = ("सुबह की खबरें", "बहस", "सुर्खियां", "मौसम", "खेल समाचार", "शाम की खबरें", "रात की खबरें")
        self.schedule("ZEE.NEWS.HD.in", "AAJ.TAK.HD.in", titles=hindi)
        self.schedule("Zee.News.in", titles=news)
        self.schedule("Aaj.Tak.in", titles=news[:3])  # shows something else
        placeholder = ("AUTO_DUMMY", "Generic.Dummy.us")
        output, _ = self.connect(self.rows(
            ("IN: Zee News HD", "INDIAN NEWS", *placeholder), ("IN: Aaj Tak HD", "INDIAN NEWS", *placeholder),
        ), [*CATALOG, "ZEE.NEWS.HD.in", "Zee.News.in", "AAJ.TAK.HD.in", "Aaj.Tak.in"])
        self.assertEqual([row.epg_id for row in output], ["Zee.News.in", "AAJ.TAK.HD.in"])

    def test_a_channel_that_every_country_of_the_area_lists_alike(self):
        """"LAT - FORO TV" doesn't say which country's; where all show the same, it doesn't matter."""
        evening = [f"Noticias {hour}" for hour in range(8)]
        self.schedule("Canal.Foro.TV.mx", "Canal.Foro.TV.sv", titles=evening)
        self.schedule("Canal.Golden.mx", titles=evening)
        self.schedule("Canal.Golden.sv", titles=[f"Película {hour}" for hour in range(8)])
        self.schedule("Canal.Space.mx", titles=evening)  # and El Salvador's has no programmes: nothing to compare
        self.schedule("Canal.Univision.mx", "Canal.Univision.sv", titles=evening)
        names = [f"Canal.{name}.{country}" for name in ("Foro.TV", "Golden", "Space", "Univision") for country in ("mx", "sv")]
        rows = self.rows(*((name, "|SA| LATINO", "AUTO_DUMMY", "Variety.Dummy.us") for name in (
            "LAT - FORO TV UHD", "LAT - GOLDEN", "LAT - SPACE", "LAT - UNIVISION EAST")))  # the last one is America's
        output, stats = self.connect(rows, [*names, *CATALOG])
        self.assertEqual([row.epg_id for row in output], ["Canal.Foro.TV.mx", *["Variety.Dummy.us"] * 3])
        self.assertEqual((stats["connectedRows"], stats["noCurrentScheduleRows"]), (1, 0))
        self.assertLessEqual({"Canal.Foro.TV.mx", "Canal.Foro.TV.sv"}, automatch.learned_list_connection_ids(
            [{"server_id": row.server_id, "channel_name": row.channel_name, "category_name": row.category_name,
              "epg_id": row.epg_id, "action": row.action} for row in rows], [*names, *CATALOG]))

    def test_the_islands_of_the_caribbean_get_the_same_channels(self):
        """Where only one of them says something its listing will do, but not where two show something else."""
        evening = [f"Show {hour}" for hour in range(8)]
        self.schedule("TCM.bb", "CNN.jm", titles=evening)
        self.schedule("CNN.bb", titles=[f"News {hour}" for hour in range(8)])
        rows = self.rows(*((name, "AFRICA | CARIBBEAN", "AUTO_DUMMY", "Variety.Dummy.us") for name in ("CARIB: TCM", "CARIB: CNN")))
        output, _ = self.connect(rows, [*CATALOG, "TCM.jm", "TCM.bb", "CNN.jm", "CNN.bb"])
        self.assertEqual([row.epg_id for row in output], ["TCM.bb", "Variety.Dummy.us"])

    def test_a_brand_in_the_label_and_listings_that_differ_a_little(self):
        """Serbia and Bosnia both list Pink's channels. "Pink Extra" is a name, "Extra" and "Film" alone aren't."""
        day = [f"Emisija {hour}" for hour in range(10)]
        self.schedule(*(f"Pink.{name}.rs" for name in ("Extra", "Film", "Plus")), "Pink.Extra.(BIH).ba", titles=day)
        self.schedule("Pink.Film.(BiH).ba", titles=[*day, "Domovina", "Lovac"])  # ten of twelve
        self.schedule("Pink.Plus.(BIH).ba", titles=[*day, "Domovina", "Lovac", "Elita"])  # ten of thirteen: another feed
        self.schedule("Film.hr", "Film.(BIH).ba", titles=day)
        catalog = [*CATALOG, "Film.hr", "Film.(BIH).ba", "Pink.Film.(BiH).ba", *(
            f"Pink.{name}" for name in ("Film.rs", "Extra.rs", "Extra.(BIH).ba", "Plus.rs", "Plus.(BIH).ba"))]
        placeholder = "Generic.Dummy.us"
        output, _ = self.connect(self.rows(*((name, "EUROPE | EX-YU", "AUTO_DUMMY", placeholder) for name in (
            *(f"EX-YU PINK: {name}" for name in ("EXTRA", "FILM", "PLUS", "KIDS", "FOLK", "ACTION", "HORROR")),
            "EX-YU: FILM"))), catalog)
        self.assertEqual([row.epg_id for row in output], ["Pink.Extra.rs", "Pink.Film.rs", *[placeholder] * 6])

    def test_free_streaming_channels_take_the_listing_of_the_service_that_shows_them(self):
        streaming = {
            "US Real Crime": "plex.tv.Real.Crime.plex", "US BBC Food": "BBC.Food.distro",
            "US The Price is Right": "[PRICE].The.Price.is.Right.PEACOCK",
            "US (TB) Lone Star": "[LONESTR].Lone.Star.PEACOCK", "US (TB) Dove Channel": "plex.tv.Dove.Channel.plex",
            "US (TB) MyTime Movies": "plex.tv.MyTime.Movies.plex", "US (TB) TMZ": "TMZ.distro",
            "US (TB) Game Show Central": "plex.tv.Game.Show.Central.plex"}
        others = {
            "US Now Playing": "plex.tv.Now.Playing.plex",  # its listing says nothing
            "US Music Choice: Smooth Jazz": "plex.tv.Smooth.Jazz.plex",  # not that channel, but Music Choice's
            "24/7: Dr Phil": "plex.tv.Dr..Phil.plex",
            "UK Real Crime": "plex.tv.Real.Crime.plex"}  # shows other programmes than America's
        one_show = streaming["US The Price is Right"]
        self.schedule(*{*streaming.values()} - {one_show}, "plex.tv.Smooth.Jazz.plex", "plex.tv.Dr..Phil.plex",
                      "AMC.HD.us2")
        self.schedule(one_show, titles=("The Price Is Right",) * 2, subtitles=("Episode 101", "Episode 102"))
        self.schedule("plex.tv.Now.Playing.plex", titles=("Now Playing",) * 2)
        placeholder = "Generic.Dummy.us"
        output, stats = self.connect(self.rows(*(
            (name, "UK | Entertainment" if name.startswith("UK") else "US | Entertainment", "AUTO_DUMMY", placeholder)
            for name in (*streaming, *others, "US AMC", "US Disney Channel", "US Caracol", "US Sky Sports Golf"))),
            [*CATALOG, *streaming.values(), *others.values(), "plex.tv.AMC.plex"])
        self.assertEqual({row.channel_name: row.epg_id for row in output if row.epg_id != placeholder},
                         {**streaming, "US AMC": "AMC.HD.us2"})
        self.assertEqual(stats["connectedRows"], len(streaming) + 1)

    def test_arab_channels_take_the_listing_of_a_streaming_service(self):
        for epg_id, words in (("EN:.Asharq.sa", ("asharq",)), ("ar:.Al.Jadeed.ae", ("al", "jadeed"))):
            self.assertEqual((profile.guide_market(epg_id), profile.parse_streaming_id(epg_id)), ("ae", ("ae", words)))
        streaming = {"AR - ASHARQ": "EN:.Asharq.sa", "LB - ALJADEED FHD": "en:.Al.Jadeed.ae",
                     "AR - MARAYA": "EN:.Maraya.Channel.sa",
                     "Sport | Ar: Abu Dhabi Sports 1 HD": "en:.Abu.Dhabi.Sports.1.ae"}
        others = {
            "OSN - MOVIES ACTION": "EN:.Movies.Action.sa",  # a general name, and that one is Shahid's
            "AR - SKY NEWS": "en:.Sky.News.ae",  # Britain's, not Sky News Arabia
            "UK: GB News": "UK:.GB.News.be"}  # some of Rakuten's channels stand two hours early
        self.schedule(*streaming.values(), *others.values(), "ar:.Al.Jadeed.ae")
        placeholder = "Generic.Dummy.us"
        sports = [f"Sport | Ar: Dubai Sports {number}" for number in range(4)]  # so "Sport" is a label, and no maker's name
        output, _ = self.connect(self.rows(*(
            (name, "UK" if name.startswith("UK") else "ARABIC", "AUTO_DUMMY", placeholder)
            for name in (*streaming, *others, *sports))),
            [*CATALOG, *streaming.values(), *others.values(), "ar:.Al.Jadeed.ae"])
        self.assertEqual({row.channel_name: row.epg_id for row in output if row.epg_id != placeholder}, streaming)

    def test_channels_guessed_to_be_events_get_their_guide_but_event_slots_do_not(self):
        self.schedule("NFL-NewYorkJets.us", "Eleven.Sports.1.pl", "NDTV.24x7.in", "Friends.in")
        placeholder = ("AUTO_DUMMY", "PPV.EVENTS.Dummy.us")
        output, stats = self.connect(self.rows(
            ("NFL | New York Jets HD", "US | NFL Teams", *placeholder),
            ("PL | ELEVEN SPORTS 1 FHD", "INT | Poland", *placeholder),
            ("IN: NDTV 24x7", "INDIAN NEWS", "AUTO_DUMMY", "24.7.Dummy.us"),
            ("24/7: Friends", "INDIA 24X7", "AUTO_DUMMY", "24.7.Dummy.us"),
            ("PL: Eleven Sports 1", "PL | PPV EVENTS", *placeholder),
            ("PL: Eleven Sports 1", "POLAND (LIVE EVENT ONLY)", *placeholder),
        ))
        self.assertEqual([row.epg_id for row in output], [
            "NFL-NewYorkJets.us", "Eleven.Sports.1.pl", "NDTV.24x7.in", "24.7.Dummy.us", "PPV.EVENTS.Dummy.us",
            "Eleven.Sports.1.pl"])
        self.assertEqual(stats["connectedRows"], 4)


class NewProviderTests(unittest.TestCase):
    """Things a first look at a new provider's list got wrong."""

    AFRICA = ("Trace Africa", "Novelas TV", "Sunu Yeuf", "Vox Africa", "Cherifla TV", "Nollywood TV",
              "Africa 24", "Canal2", "RTG", "ORTM")
    ARAB = ("Rotana Drama", "Nour Mariam", "Al Sharqiya", "Dubai One", "Syria Drama", "Iqraa TV",
            "Al Jadeed", "Oman TV", "Saudi Sunnah")
    CATALOG = [*CATALOG,
        "beIN_SPORTS1_DIGITAL_Mono_AR.bein", "beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein",
        *(f"{name.replace(' ', '.')}.fr" for name in AFRICA),
        *(f"{name.replace(' ', '.')}.ae" for name in ARAB),
        "Cartoon.Network.ie", "Cartoon.Network.uk", "HUM.EUROPE.uk", "America.TV.us2", "America.TV.ar",
        "Takbeer.TV.uk", "Takbeer.TV.be", "OBN.ba", "Hayat.ba", "Bahrain.TV.ae", "Omroep.Gelderland.nl",
    ]

    def guide(self, name, category, rows=()):
        learned = profile.ListProfile(
            [*rows, (name, category)], profile.GuideCatalog.from_ids(self.CATALOG))
        return learned.candidates(learned.read(name, category))[:1]

    def test_bein_schedules_and_ball_letters(self):
        rows = [(f"AR: {name}", "AR| GENERAL") for name in self.ARAB]
        self.assertEqual(self.guide("AR: BEIN SP\u26bdRTS 1 HD", "AR| BEIN SPORTS", rows),
                         ("beIN_SPORTS1_DIGITAL_Mono_AR.bein",))
        self.assertEqual(self.guide("AR: BEIN SPORTS 1 ENGLISH", "AR| BEIN SPORTS", rows),
                         ("beIN_SPORTS1_ENGLISH_Digital_Mono_AR.bein",))

    def test_a_subtitle_note_is_no_part_of_the_name(self):
        for note in ("[SUB NL]", "(Sub NL - BE)", "[MULTI-SUB]", "(Subtitles)"):
            self.assertEqual(self.guide(f"NL: OMROEP GELDERLAND HD {note}", "EUROPE | NETHERLANDS"),
                             ("Omroep.Gelderland.nl",), note)

    def test_a_category_that_spells_out_a_code_defines_it(self):
        self.assertEqual(self.guide("BH: OBN", "BH| BOSNIA"), ("OBN.ba",))

    def test_country_without_a_feed_needs_a_name_found_nowhere_else(self):
        rows = [("PK: HUM TV EUROPE", "ASIA| PAKISTAN")]
        self.assertEqual(self.guide("PK: CARTOON NETWORK", "ASIA| PAKISTAN", rows), ())
        self.assertEqual(self.guide("PK: TAKBEER TV", "ASIA| PAKISTAN", rows), ())

    def test_radio_headings_and_stand_ins_take_no_guide(self):
        self.assertEqual(self.guide("NL: OMROEP GELDERLAND", "NL| REGIONAAL"), ("Omroep.Gelderland.nl",))
        self.assertEqual(self.guide("NL: OMROEP GELDERLAND", "NL| RADIO LIVE"), ())
        self.assertEqual(self.guide("###### BAHRAIN TV ######", "AR| BAHRAIN"), ())
        self.assertIsNone(profile.parse_guide_id("24.7.Dummy.us"))

    def test_radio_stations_that_do_not_say_so(self):
        """The rest of their group does: two in five are called radio or FM, and none has a picture."""
        catalog = profile.GuideCatalog.from_ids((
            "BBC.Two.HD.uk", "BBC.R2.uk", "BBC.Radio.Ulster.uk", "RTE.Two.HD.ie", "RTÉ2.ie", "RTÉ.2FM.uk", "U.and.GOLD.HD.uk",
            "Classic.FM.uk", "Heart.uk"))
        stations = [f".UK = {name}" for name in ("BBC 2", "Classic FM", "Gold", "Heart")]
        stations += [f".IRE = {name}" for name in ("RTE 2", "BBC Ulster", *(f"Radio {city}" for city in (
            "Kerry", "Cork", "Sligo", "Mayo", "Derry", "Omagh", "Belfast")), *(f"{name} FM" for name in (
                "Nova", "Ocean", "Tipp", "Spin", "Beat", "Iradio", "Galway Bay")))]
        television = ["UK: BBC 2", "IE: RTE 2"]
        listed = profile.ListProfile([(name, "") for name in (*stations, *television)], catalog)
        self.assertEqual([listed.candidates(listed.read(name, "")) for name in (*stations[:6], *television)], [
            ("BBC.R2.uk",), ("Classic.FM.uk",), (), ("Heart.uk",), ("RTÉ.2FM.uk",), ("BBC.Radio.Ulster.uk",),
            ("BBC.Two.HD.uk",), ("RTÉ2.ie",)])
        few = profile.ListProfile([(name, "") for name in stations[:12]], catalog)
        self.assertEqual(few.candidates(few.read(".UK = BBC 2", "")), ("BBC.Two.HD.uk",))

    def test_shared_initials_do_not_pick_one_country(self):
        rows = [(f"AF - {name}", "|AF| C+ AFRIQUE") for name in self.AFRICA if name not in {"RTG", "ORTM"}]
        rows += [(f"{code} - {name}", f"|AF| {country}") for name in ("Uno", "Dos", "Tres", "Quatro", "Cinco")
                 for code, country in (("MAL", "MALI"), ("CON", "CONGO"), ("GUI", "GUINEE"))]
        rows += [("CON - RTG", "|AF| CONGO"), ("GUI - RTG", "|AF| GUINEE")]
        self.assertEqual(self.guide("MAL - ORTM", "|AF| MALI", rows), ("ORTM.fr",))
        self.assertEqual(self.guide("CON - RTG", "|AF| CONGO", rows), ())

    def test_a_channel_sold_in_another_country_may_keep_other_hours(self):
        """TF1's evening runs hours later in the Caribbean than in France."""
        catalog = profile.GuideCatalog.from_ids(("TF1.fr", "France.2.fr", "Trace.Urban.fr", "Trace.Caribbean.fr"))
        sold = [(f"FR (C+CAR) {name}", "AFRICA | CARIBBEAN")
                for name in ("TF1", "France 2", "Trace Urban", "Trace Caribbean", "M6")]
        rows = [*sold, ("FR (C+CAR) TF1", "FRANCE | TV"), ("FR TF1", "AFRICA | CARIBBEAN")]
        learned = profile.ListProfile(rows, catalog)
        self.assertEqual([learned.candidates(learned.read(*row)) for row in rows], [
            (), (), (), ("Trace.Caribbean.fr",), (), ("TF1.fr",), ("TF1.fr",)])
        # A guide that is there already is left alone too: nobody can tell.
        self.assertEqual(learned.foreign_guide(*rows[0], "TF1.be"), ((), True))

    def test_a_channel_called_america_is_not_naming_the_country(self):
        learned = profile.ListProfile([], profile.GuideCatalog.from_ids(self.CATALOG))
        self.assertTrue(learned.foreign_guide("LAT - AMERICA TV", "|AM| ARGENTINA", "America.TV.us2")[0])


class CategoryCountryTests(unittest.TestCase):
    """A private label two countries share means the country its category names."""

    GERMAN = ("Das.Erste", "Kabel.Eins", "Nitro", "Sixx", "Vox", "Tele.5", "Phoenix", "Comedy.Central")
    MEXICAN = ("Las.Estrellas", "Azteca.Uno", "ADN.40", "Teleformula", "Multimedios")
    CATALOG = (
        *(f"{n}.de" for n in GERMAN), *(f"{n}.HD.be" for n in GERMAN), *(f"{n}.mx" for n in MEXICAN),
        *(f"WDR.{n}.be" for n in ("Koln", "Bonn", "Essen", "Aachen", "Dortmund", "Munster")),
        *(f"Region.{n}.de" for n in range(50)), *(f"Pan.America.{n}.uy" for n in range(12)),
        "ESPN.2.mx", "ESPN.2.HD.uy", "AXN.HD.uy", "AXN.HD.pe", "Discovery.HD.il", "5STARS.il",
        "Al.Majd.Quran.ae", "Al.Majd.Quran.al",
    )

    def setUp(self):
        german, mexican = ([n.replace(".", " ") for n in g] for g in (self.GERMAN, self.MEXICAN))
        rows = [(f"QX| {n}", "DE| QX RAW") for n in german]
        rows += [(f"QX| WDR {n}", "DE| QX RAW") for n in ("Koln", "Bonn", "Essen", "Aachen", "Dortmund", "Munster")]
        rows += [(f"MXC| Pan America {n}", "LAT| MEXICO VIP") for n in range(12)]
        rows += [(f"MXC| {n}", "LAT| MEXICO VIP") for n in (*mexican, "ESPN 2", "AXN")]
        rows += [("IS| Discovery", "IS| ISRAEL HD"), ("IS| 5 Stars", "IS| BOXES"), ("IS| Sport", "IS| ISRAEL VIP")]
        rows += [(f"IS| Show {n}", f"IS| BOX {n}") for n in range(6)]
        self.learned = profile.ListProfile(rows, profile.GuideCatalog.from_ids(self.CATALOG))

    def first(self, name, category):
        return (*self.learned.candidates(self.learned.read(name, category)), "")[0]

    def test_category_country_beats_a_neighbours_feed(self):
        self.assertEqual(self.first("QX| Das Erste", "DE| QX RAW"), "Das.Erste.de")
        self.assertEqual(self.first("MXC| ESPN 2", "LAT| MEXICO VIP"), "ESPN.2.mx")
        self.assertEqual(self.first("MXC| AXN", "LAT| MEXICO VIP"), "")  # Uruguay's hours differ

    def test_a_channel_known_in_one_feed_only_keeps_it(self):
        self.assertEqual(self.first("QX| WDR Koln", "DE| QX RAW"), "WDR.Koln.be")

    def test_a_word_a_feed_puts_before_every_name_is_not_part_of_it(self):
        feed = [*(f"Canal.Marca.{chr(97 + n)}{chr(97 + n)}a.cr" for n in range(24)), "Canal.TCM.(Costa.Rica).cr",
                "Canal.Discovery.Turbo.(Latinoamérica).cr", "Canal.5.de.Costa.Rica.cr"]
        rows = [("CR: TCM HD", "LATINO | COSTA RICA"), ("X", "LATINO")]
        learned = profile.ListProfile(rows, profile.GuideCatalog.from_ids(feed))
        for name, expected in (("TCM HD", "Canal.TCM.(Costa.Rica).cr"),
                               ("Discovery Turbo", "Canal.Discovery.Turbo.(Latinoamérica).cr"), ("5", "")):
            self.assertEqual((*learned.candidates(learned.read(name, "LATINO | COSTA RICA")), "")[0], expected)
        nordic = [f"Kanal.{chr(97 + n)}{chr(97 + n)}o.Norway.(NO,nb-NO).no" for n in range(24)]
        norway = profile.ListProfile([("NO: X", "")], profile.GuideCatalog.from_ids([*nordic, "NRK1.Norway.(NO,nb-NO).no"]))
        self.assertEqual(norway.candidates(norway.read("NOR| NRK1 HD", "")), ("NRK1.Norway.(NO,nb-NO).no",))

        indian = [f"{n}.{chr(97 + i)}{chr(97 + i)}o.{n}.in" for n in ("Tamil", "Telugu") for i in range(24)]
        india = profile.ListProfile([("IN: X", "")], profile.GuideCatalog.from_ids([*indian, "Zee.Movies.Tamil.in"]))
        self.assertEqual(india.candidates(india.read("IN: Zee Movies", "")), ())

        # Another country's edition is no guide for "somewhere in Latin America".
        self.assertEqual(learned.candidates(learned.read("TCM HD", "LATINO")), ())

    def test_a_listing_that_names_the_maker_last(self):
        catalog = profile.GuideCatalog.from_ids([
            "Comedia.por.M+.es", "Cine.Español.por.M+.es", "Por.la.Mañana.es", "Comedia.es"])
        learned = profile.ListProfile([("ES - X", "ESPAÑA")], catalog)
        for name, guides in (("ES - M+ COMEDIA HD", ("Comedia.por.M+.es",)), ("ES - COMEDIA HD", ("Comedia.es",)),
                             ("ES - M+ CINE ESPAÑOL", ("Cine.Español.por.M+.es",)), ("ES - LA MAÑANA", ())):
            with self.subTest(name=name):
                self.assertEqual(learned.candidates(learned.read(name, "ESPAÑA")), guides)
        self.assertEqual(catalog.same_name("M+.Comedia.es"), {"Comedia.por.M+.es"})

    def test_two_agreeing_categories_define_a_code(self):
        self.assertEqual(self.first("IS| 5 Stars", "IS| BOXES"), "5STARS.il")

    def test_short_words_in_a_title_are_not_countries(self):
        for category in ("AR| WATCH IT", "AR| AL-MAJD GROUP"):
            self.assertEqual(self.learned._country_of_category(category), "")
        self.assertEqual(self.learned._country_of_category("NORWAY GOLD"), "no")


class CompanyInFrontTests(unittest.TestCase):
    """"(AR) Claro AXN HD": the company that sells the channels stands in front of every name of a folder."""

    NAMES = ("AXN", "HBO", "HBO POP", "SPACE", "TYC SPORTS", "MTV", "CINECANAL", "LIFETIME", "TOONCAST", "FILM AND ARTS",
             "HISTORY 2", "EL GOURMET")
    CATALOG = profile.GuideCatalog.from_ids((
        *(f"Canal.{name}.ar" for name in (
            "AXN.(Argentina)", "HBO.(Argentina)", "HBO.Pop", "Space.(Argentina)", "TyC.Sports", "MTV.(Argentina)",
            "Cinecanal.(Argentina)", "Lifetime.(Argentina)", "Tooncast", "Film.&.Arts", "History.2.(Argentina)",
            "Elgourmet", *(f"Provincia.{n}" for n in range(10)))),
        *(f"beIN.Sports.{n}.(HD).sg" for n in range(1, 13)), *(f"{n}.Sports.sg" for n in range(1, 13)),
        "Gem.TV.us2", "Movies.HD.us2", "Drama.TV.us2", "Kids.TV.HD.us2", "Action.TV.us2", "Docu.TV.us2", "Crime.TV.us2"))

    def learned(self, front, names, category):
        rows = [(f"{front} {name}", category) for name in names]
        return profile.ListProfile(rows, self.CATALOG), rows

    def test_the_channel_is_found_without_the_company(self):
        learned, rows = self.learned("(AR) Claro", self.NAMES, "Argentina")
        found = {name: next(iter(learned.candidates(learned.read(*row))), "") for name, row in zip(self.NAMES, rows)}
        self.assertEqual(found["AXN"], "Canal.AXN.(Argentina).ar")
        self.assertEqual(found["FILM AND ARTS"], "Canal.Film.&.Arts.ar")
        self.assertEqual(found["EL GOURMET"], "Canal.Elgourmet.ar")
        self.assertNotIn("", found.values())
        self.assertEqual(learned.read(*rows[0]).words, ("claro", "axn"))  # the name itself stays as it is

    def test_a_row_without_a_name_changes_nothing(self):
        """In a very large list one stood in such a folder."""
        rows = [(f"(AR) Claro {name}", "Argentina") for name in self.NAMES] + [("HD", "Argentina")]
        learned = profile.ListProfile(rows, self.CATALOG)
        self.assertEqual(learned.candidates(learned.read(*rows[0])), ("Canal.AXN.(Argentina).ar",))

    def test_one_name_among_others_is_no_company(self):
        learned = profile.ListProfile([("(AR) Claro AXN", "Argentina"), ("(AR) HBO", "Argentina")], self.CATALOG)
        self.assertEqual(learned.candidates(learned.read("(AR) Claro AXN", "Argentina")), ())

    def test_a_broadcaster_or_a_free_service_is_part_of_the_name(self):
        for front, names, category in (
            ("SG beIN", [f"SPORTS {n}" for n in range(1, 13)], "Singapore"),
            ("US Pluto", ["GEM", "MOVIES", "DRAMA", "KIDS", "ACTION", "DOCU", "CRIME", *map(str, range(6))], "US | Pluto"),
        ):
            learned, rows = self.learned(front, names, category)
            with self.subTest(front=front):
                self.assertEqual({learned.read(*row).carried for row in rows}, {()})


class NearlyTheSameNameTests(unittest.TestCase):
    IDS = (
        "VIASAT.HISTORY.HD.tr", "HABER.GLOBAL.HD.tr", "Arena.PREMIUM.1.rs", "Arena.PREMIUM.2.rs", "Arena.Sport.1.rs",
        "News.State.UK.UP.in", "News.9.in", "STAR.PRAVAH.in", "DD.Saptagiri.in", "Janta.TV.in", "RS.Bharat.in",
        "Al.Jazeera.HD.ae", "Al.Jazeera.Documentary.ae", "Al.sharqiya.News.HD.ae", "Al.Masar.ae", "Samira.HD.ae",
        "Comedy.Central.nl", "Comedy.Central.+1.uk", "BBC.R..Wales.uk", "Smithsonian.Channel.ca2", "World.Fishing.Network.us2",
        "SonLife.us2", "Sony.Movies.us2", "Mexicanal.mx", *(f"Swiss.{n}.Regional.ch" for n in range(50)),
        "Super.Écran.ca2", "Super.Écran.2.ca2", "Super.Écran.3.ca2", "M+.LALIGA.TV.es", "M+.LALIGA.TV.2.es",
        "CNBC.AWAAZ.in", "BBC.One.Wal.HD.uk", "DD.Sports.in", "Colors.Rishtey.in", "Colors.Marathi.in", "Colors.Tamil.in",
        *(f"ATN.{name}.ca" for name in ("Colors.Rishtey", "Colors.Marathi", "Colors.Bangla", *(f"Sur.{n}" for n in range(30)))),
        "Comedy.Gold.ca", "Fashion.ca", "E!.Entertainment.HD.pt")

    @classmethod
    def setUpClass(cls):
        cls.learned = profile.ListProfile([("X", "")], profile.GuideCatalog.from_ids(cls.IDS))

    def assertGuides(self, expected):
        for (name, category), epg_id in expected.items():
            with self.subTest(channel=name):
                self.assertEqual(
                    next(iter(self.learned.candidates(self.learned.read(name, category))), ""), epg_id)

    def test_the_same_words_in_another_order(self):
        self.assertGuides({
            ("TR - HISTORY VIASAT UHD", "TURKEY"): "VIASAT.HISTORY.HD.tr", ("TR - GLOBAL HABER", "TURKEY"): "HABER.GLOBAL.HD.tr",
            ("RS: ARENA 2 PREMIUM", "SERBIA"): "Arena.PREMIUM.2.rs", ("IN | News State UP-UK", "INDIA"): "News.State.UK.UP.in",
            ("US: FISHING WORLD NETWORK", "USA"): "World.Fishing.Network.us2",
            ("RS: ARENA 3 PREMIUM", "SERBIA"): "", ("IN | TV9 NEWS", "INDIA"): "",
        })

    def test_one_typing_mistake_in_a_long_word(self):
        self.assertGuides({
            ("IN - STAR PARVAH UHD", "INDIA"): "STAR.PRAVAH.in", ("IN - DD SAPTGIRI", "INDIA"): "DD.Saptagiri.in",
            ("AR - AL JAZERA FHD", "ARABIC"): "Al.Jazeera.HD.ae", ("AR - AL SHQRQIYA NEWS", "ARABIC"): "Al.sharqiya.News.HD.ae",
            ("NL: Comedy Cetral", "NETHERLANDS"): "Comedy.Central.nl", ("CA: Smithonian Channel", "CANADA"): "Smithsonian.Channel.ca2",
            ("PT: E! Entertainement FHD", "PORTUGAL"): "E!.Entertainment.HD.pt",
        })

    def test_two_letters_swapped_in_a_short_word(self):
        self.assertGuides({
            ("CA: Super Ercan 2 (FR)", "CANADA"): "Super.Écran.2.ca2", ("CA: Super Ercan 1 (FR)", "CANADA"): "Super.Écran.ca2",
            ("IN - CNBC AAWAZ", "INDIA"): "CNBC.AWAAZ.in", ("CA: Super Ecras 2", "CANADA"): "",
        })

    def test_the_first_channel_of_a_feed_that_only_numbers_the_others(self):
        self.assertGuides({
            ("ES - M. LALIGA 1 HD", "SPAIN"): "M+.LALIGA.TV.es", ("ES - M. LALIGA 2 HD", "SPAIN"): "M+.LALIGA.TV.2.es",
            ("ES - M. LALIGA 3 HD", "SPAIN"): "",
        })

    def test_a_word_written_as_its_first_letter(self):
        self.assertGuides({
            ("CA: COLORS R (E)", "CANADA"): "ATN.Colors.Rishtey.ca", ("CA: COLORS B", "CANADA"): "ATN.Colors.Bangla.ca",
            ("CA: COLORS X", "CANADA"): "", ("IN: D SPORTS", "INDIA"): "", ("UK: BBC ONE EAST W", "UK"): "",
        })

    def test_another_channel_with_a_like_name(self):
        self.assertGuides(dict.fromkeys((
            ("AR - AL MANAR", "ARABIC"), ("AR - SAMRRA TV", "ARABIC"), ("IN - JANATA TV", "INDIA"), ("IN - R BHARAT", "INDIA"),
            ("US: SONY LIFE", "USA"), ("MX - MEXICANA", "MEXICO"), ("UK: BBC WALES", "UK"), ("CA: AL JAZERA", "CANADA"),
        ), ""))


class CodeOfAnotherCountryTests(unittest.TestCase):
    """A code that means another country than usual in the category that writes it out."""

    AUSTRIAN = ("ORF 1", "ORF 2", "ATV", "PULS 4", "OE24", "ServusTV")
    AUSTRALIAN = ("Seven", "Nine", "Ten Bold", "SBS Food", "ABC Kids")
    CYPRIOT = ("RIK 1", "RIK 2", "Sigma", "Omega", "Capital")
    BRITISH = ("BBC One", "ITV", "Dave", "Film4", "Quest")
    CATALOG = tuple(f"{name.replace(' ', '.')}.{market}" for market, names in (
        ("at", AUSTRIAN), ("au", AUSTRALIAN), ("cy", CYPRIOT), ("uk", BRITISH), ("gr", ("ERT 1", "Skai", "Star Greece")),
        ("de", ("ARD", "Heimatkanal", "Sky Sport Austria 1")), ("ie", ("RTE One", "TG4")), ("dk", ("TV2 Charlie", "DR1")),
    ) for name in names)

    def setUp(self):
        self.rows = [(f"AU - {name} UHD", "|EU| AUSTRIA HD") for name in (*self.AUSTRIAN, "SKY SPORT AUSTRIA 1")]
        self.rows += [(f"AU - {name}", "|AU| AUSTRALIA") for name in self.AUSTRALIAN]
        self.rows += [(f"GR - {name} CYPRUS", "|GR| Κυπριακά") for name in self.CYPRIOT[:-1]]
        self.rows += [("GR - CAPITAL", "|GR| Κυπριακά"), ("GR - SKAI", "|GR| Κυπριακά"), ("GR - ERT 1", "|GR| Ελλάδα")]
        self.rows += [("GR - RIK 1", "|GR| Κυπριακά"), ("GR - SIGMA", "|GR| Κυπριακά")]
        self.rows += [(f"UK - {name}", "UK & IRELAND") for name in self.BRITISH]
        self.rows += [("DE: ARD", "EUROPE | DENMARK"), ("DK: DR1", "EUROPE | DENMARK")]
        self.learned = profile.ListProfile(self.rows, profile.GuideCatalog.from_ids(self.CATALOG))

    def guides(self, name, category):
        reading = self.learned.read(name, category)
        return reading.markets, (*self.learned.candidates(reading), "")[0]

    def test_a_code_that_begins_the_countrys_name(self):
        self.assertEqual(self.guides("AU - ORF 1 UHD", "|EU| AUSTRIA HD"), (("at",), "ORF.1.at"))
        self.assertEqual(self.guides("AU - OE 24 TV HD", "|EU| AUSTRIA HD"), (("at",), "OE24.at"))
        self.assertEqual(self.guides("AU - SBS FOOD", "|AU| AUSTRALIA"), (("au",), "SBS.Food.au"))
        self.assertEqual(self.guides("AU - SBS FOOD", "|EU| AUSTRIA HD"), (("at",), ""))  # whatever it is, not Australia's

    def test_a_small_countrys_channels_under_their_neighbours_code(self):
        self.assertEqual(self.guides("GR - SIGMA CYPRUS", "|GR| Κυπριακά"), (("cy",), "Sigma.cy"))
        self.assertEqual(self.guides("GR - RIK 1", "|GR| Κυπριακά"), (("cy",), "RIK.1.cy"))
        self.assertEqual(self.guides("GR - SKAI", "|GR| Κυπριακά"), (("cy",), "Skai.gr"))  # only Greece has one
        self.assertEqual(self.guides("GR - ERT 1", "|GR| Ελλάδα"), (("gr",), "ERT.1.gr"))

    def test_the_names_decide_where_the_category_holds_both(self):
        self.assertEqual(self.guides("UK - BBC ONE", "UK & IRELAND"), (("uk",), "BBC.One.uk"))
        self.assertEqual(self.guides("DE: ARD", "EUROPE | DENMARK"), (("de",), "ARD.de"))

    def test_a_channel_named_after_its_country_may_stand_in_the_neighbours_feed(self):
        self.assertEqual(self.guides("AU - SKY SPORT AUSTRIA 1 UHD", "|EU| AUSTRIA HD"), (("at",), "Sky.Sport.Austria.1.de"))
        self.assertEqual(self.guides("AU - HEIMATKANAL", "|EU| AUSTRIA HD"), (("at",), ""))  # may be a namesake


class MarksTests(unittest.TestCase):
    """What a list writes behind a name to tell its streams apart."""

    def test_small_raised_letters_are_no_part_of_the_name(self):
        for name in ("TR: Kanal D ᴿᴬᵂ", "TR: Kanal D HD ᴿᴬᵂ ˢᵃᵗ", "TR: Kanal D ⁽ᴮᴷ⁾", "TR: Kanal Dᴴᴰ", "TR: ᴋᴀɴᴀʟ ᴅ ʜᴅ",
                     "TR: Kanal D ⓧ"):
            with self.subTest(name=name):
                self.assertEqual(guide([], name), "Kanal.D.HD.tr")
        # A raised number is a number, and a letter in front of a mark may be the list's own.
        for name, words in (("NL - ZIGGO SPORT HD ²", ("ziggo", "sport", "2")),
                            ("USA | NFL | Los Angeles Ramsⓧ", ("los", "angeles", "rams")),
                            ("BEIN SPORTS 4 Gᵁᴴᴰ", ("bein", "sports", "4"))):
            self.assertEqual(profile._name_words(" ".join(profile.split_name(name).parts[-1:])), words)

    def test_picture_quality_in_other_words(self):
        for text, words in (("BEIN SPORTS 4 480", "bein sports 4"), ("Studio 1080", "studio 1080"),
                            ("BEIN SPORTS 4 ULTRA FHD", "bein sports 4"), ("Movie Star FuLL HD", "movie star"),
                            ("V Sport Ultra HD", "v sport ultra"), ("Full House", "full house")):
            with self.subTest(name=text):
                self.assertEqual(" ".join(profile._name_words(text)), words)

    def test_the_codec_is_no_part_of_the_name(self):
        for name in ("TR: Kanal D -HD (Local) ''hevc h.265''", "TR: Kanal D HD x264", "TR: Kanal D (H 265)"):
            with self.subTest(name=name):
                self.assertEqual(guide([], name), "Kanal.D.HD.tr")

    def test_letters_drawn_with_those_of_another_alphabet(self):
        for text, read in (("ƧKЧ ƧPӨЯT 24", "SKY SPORT 24"), ("ЯTL", "RTL"), ("Первый", "Первый"), ("ЧЕ!", "ЧЕ!"),
                           ("POCCИЯ 24", "POCCИЯ 24")):  # written with a Latin P, O and C
            with self.subTest(text=text):
                self.assertEqual(profile.undisguised(text), read)
        italy = profile.GuideCatalog.from_ids(("Sky.Sport.24.HD.it", "Sky.Sport.Uno.HD.it"))
        rows = [("IT| ƧKЧ ƧPӨЯT 24 FHD", "EUROPE | ITALY"), ("IT| ƧKЧ ƧPӨЯT UNO", "EUROPE | ITALY")]
        learned = profile.ListProfile(rows, italy)
        self.assertEqual([learned.candidates(learned.read(*row)) for row in rows],
                         [("Sky.Sport.24.HD.it",), ("Sky.Sport.Uno.HD.it",)])

    def test_a_word_behind_many_names_is_the_lists_own(self):
        rows = names(TURKEY, lambda n: f"{n} -HD (Local) Vexo")
        learned = learn([(name, "TURKEY") for name, _ in rows])
        self.assertEqual([learned.candidates(learned.read(name, "TURKEY"))[:1] for name, _ in rows],
                         [(f"{name}.HD.tr",) for name in TURKEY])
        # What a word means behind one label says nothing about another label's channels.
        rows = [*((f"TR: {name.replace('.', ' ')} Vexo", "TURKEY") for name in TURKEY), ("UK: Film4 Vexo", "UK")]
        learned = learn(rows)
        self.assertEqual([learned.candidates(learned.read(*row)) for row in rows[-2:]], [("A.Haber.HD.tr",), ()])
        # Areas, languages and countries are other editions, and a few names prove nothing.
        for word, count in (("Asia", 12), ("EU", 12), ("Português", 12), ("Georgia", 12), ("Vexo", 7)):
            some = [(f"TR: {name.replace('.', ' ')} {word}", "TURKEY") for name in TURKEY[:count]]
            learned = learn(some)
            with self.subTest(word=word, names=count):
                self.assertEqual(learned.candidates(learned.read(*some[0])), ())

    def test_the_countrys_own_name_behind_a_channel(self):
        self.assertEqual(guide([], "TR: Teve2 Türkiye HD"), "Teve2.HD.tr")
        self.assertEqual(guide([], "TR: Teve2 Austria HD"), "")
        # "Sky Sport 4K" is a channel of its own, not "Sky Sport" of Italy.
        italy = profile.GuideCatalog.from_ids(("Sky.Sport.4K.it", "Comedy.Central.it", "Comedy.Central.HD.it"))
        for name, expected in (("Sky Sport Italia", ()), ("Comedy Central Italia HD", ("Comedy.Central.HD.it", "Comedy.Central.it"))):
            learned = profile.ListProfile([(f"IT: {name}", "ITALY")], italy)
            self.assertEqual(learned.candidates(learned.read(f"IT: {name}", "ITALY")), expected)

    def test_the_country_behind_a_channel_of_an_area(self):
        catalog = profile.GuideCatalog.from_ids(("Nick.Jr..(RS).rs", "Nick.Jr..hr", "Eurosport.1.HD.rs", "Eurosport.1.hr"))
        rows = [("EX-YU: NICK JR. | RS", "EUROPE | EX-YU"), ("EX-YU: EUROSPORT 1 | HR", "EUROPE | EX-YU"),
                ("CRO | EX-YU: NICK JR.", "EUROPE | EX-YU")]
        learned = profile.ListProfile(rows, catalog)
        self.assertEqual([learned.candidates(learned.read(*row)) for row in rows[:2]],
                         [("Nick.Jr..(RS).rs",), ("Eurosport.1.hr",)])

    def test_letters_that_were_read_with_the_wrong_table(self):
        self.assertEqual(profile._unscrambled("CA ICI TÃ©lÃ© MontrÃ©al â€“ Ã‰vasion"), "CA ICI Télé Montréal – Évasion")
        self.assertEqual(profile._unscrambled("São Paulo, Ã ça et là"), "São Paulo, Ã ça et là")
        catalog = profile.GuideCatalog.from_ids(("CFTM.Montréal.ca2", "TVP.3.Rzeszów.pl", *CATALOG))
        learned = profile.ListProfile([("PL: TVP 3 RzeszÃ³w", "Poland")], catalog)
        self.assertEqual(learned.candidates(learned.read("PL: TVP 3 RzeszÃ³w", "Poland")), ("TVP.3.Rzeszów.pl",))


class ReadingOfNamesTests(unittest.TestCase):
    """What providers put into names besides the channel's own, and how the source writes the same channel."""

    def assertGuides(self, listed_ids, rows, names=profile.NO_NAMES, others=()):
        catalog = profile.GuideCatalog.from_ids(listed_ids)
        for name, category, guide in rows:
            listed = profile.ListProfile([(name, category), *others], catalog)
            reading = listed.read(name, category)
            with self.subTest(name=name):
                self.assertEqual(next(iter((*listed.candidates(reading), *listed.renamed(reading, names))), ""), guide)

    def test_a_code_tight_before_the_name(self):
        known = ("Film4", "Quest", "Alibi", "Really", "Eden")
        self.assertGuides(("ITV1.uk", "5STAR.uk", "Dhoom.Music.in", *(f"{name}.uk" for name in known)), (
            ("UK-ITV 1", "Everything", "ITV1.uk"), ("UK-5 Star", "Everything", "5STAR.uk"),
            ("IN_DHOOM MUSIC", "Everything", "Dhoom.Music.in")),
            others=[(f"UK-{name}", "Everything") for name in known])

    def test_letters_and_the_whole_name(self):
        self.assertGuides(("Oprah.Winfrey.Network.HD.us2", "SNY.SportsNet.New.York.HD.us2", "FS1.Fox.Sports.1.HD.us2",
                           "NBA.Atlanta.Hawks.us", "Aboriginal.Peoples.Television.Network.HD.ca2"), (
            ("US OWN - Oprah Winfrey Network", "USA", "Oprah.Winfrey.Network.HD.us2"),
            ("US: SportsNet New York (SNY)", "USA", "SNY.SportsNet.New.York.HD.us2"),
            ("US: Fox Sports 1", "USA", "FS1.Fox.Sports.1.HD.us2"), ("US: FS1", "USA", "FS1.Fox.Sports.1.HD.us2"),
            ("US: NBA (ATL) Atlanta Hawks", "USA", "NBA.Atlanta.Hawks.us"),
            ("CA: APTN", "CANADA", "Aboriginal.Peoples.Television.Network.HD.ca2")))

    def test_canadas_channels_in_french(self):
        known = ("Global", "Slice", "Bravo", "Crave", "Citytv")
        self.assertGuides(("Canal.D.ca2", "Canal.D.fr", "MAX.ca2", *(f"{name}.ca2" for name in known)), (
            ("CA (FR) Canal D", "CA | Canada", "Canal.D.ca2"), ("CA Canal D (FR)", "CA | Canada", "Canal.D.ca2"),
            ("FR: Canal D", "FRANCE", "Canal.D.fr"), ("CA | FR | MAX", "CANADA", "MAX.ca2")),
            others=[(f"CA {name}", "CA | Canada") for name in known])

    def test_lost_letters(self):
        self.assertGuides(("TVN.Fabuła.pl", "Życie.TV.pl", "The.Boss.pl"), (
            ("PL: TVN Fabu?a", "POLAND", "TVN.Fabuła.pl"), ("PL: ?ycie TV", "POLAND", "Życie.TV.pl"),
            ("PL: TVN Fabu\ufffd\ufffda", "POLAND", "TVN.Fabuła.pl"), ("PL: THE BOSS?", "POLAND", "The.Boss.pl"),
            ("PL: TVN ?????a", "POLAND", "")))

    def test_a_plus_behind_the_picture_s_quality(self):
        self.assertGuides(("NESN.us2", "NESN.Plus.us2", "NICK.HD+.in"), (
            ("|4K| NESN UHD/4K+", "USA", "NESN.us2"), ("US: NESN+", "USA", "NESN.Plus.us2"), ("IN: Nick FHD+", "INDIA", "NICK.HD+.in")))

    def test_moroccos_first_channel_and_egypts(self):
        self.assertGuides(("Al.Aoula.ae", "Al.Oula.ae"), (
            ("MA - AL OULA FHD", "|AR| MOROCCO", "Al.Aoula.ae"), ("EG - AL OULA", "|AR| EGYPT", "Al.Oula.ae")))

    def test_a_station_named_after_its_city(self):
        self.assertGuides(("CW.Salem,.IN.us", "CBS.Columbia,.SC.us"), (
            ("US: CSI", "USA", ""), ("US: CBS EAST HD", "USA", ""), ("US: CBS Columbia SC", "USA", "CBS.Columbia,.SC.us")))

    def test_a_kind_of_channel_in_front_or_behind(self):
        names = profile.TodaysNames(kinds={("in", ("pogo",)): {"kids"}, ("in", ("nile", "tv")): {"general"}},
                                    countries={("sony", "kids"): {"in"}})
        self.assertGuides(("3ABN.Latino.us2", "POGO.in", "Nile.TV.in", "Ishwar.TV.in", "Sony.in"), (
            ("US: Religious 3ABN Latino", "USA", "3ABN.Latino.us2"), ("IN: POGO KIDS", "INDIA", "POGO.in"),
            ("IN: NILE TV NEWS", "INDIA", ""), ("IN: ISHWAR TV DEVOTIONAL", "INDIA | DEVOTIONAL", "Ishwar.TV.in"),
            ("IN: ISHWAR TV DEVOTIONAL", "INDIA", ""), ("IN: SONY KIDS", "INDIA", "")), names)

    def test_a_kind_that_begins_names_in_the_country_stays(self):
        self.assertGuides(("General.Hospital.Channel.us2", "3ABN.Latino.us2"), (
            ("US: General 3ABN Latino", "USA", ""),))

    def test_indias_second_feed_stands_behind_the_first(self):
        self.assertGuides(("Zee.Cinema.in", "Zee.Cinema.Tv.Channel.Today.in2", "Dangal.Tv.Of.Friday.in2"), (
            ("IN: ZEE CINEMA", "INDIA", "Zee.Cinema.in"), ("IN: DANGAL", "INDIA", "Dangal.Tv.Of.Friday.in2")))

    def test_what_a_feed_writes_around_every_name(self):
        """Thailand's two languages, the city of one of Brazil's operators, and words behind the name in Peru and Korea."""
        self.assertGuides(("EN.-.TRUESPORT.1.th", "TH.-.TRUESPORT.1.th", "São.Paulo/SP..Syfy.br", "São.Paulo/SP..Syfy.HD.³.br",
                           "São.Paulo/SP..TNT.HD.br", "TNT.br", "ANTENA.3.OTT.pe", "SPOTV.Prime2(유료).kr",
                           "SuperSport.OTT.za"), (
            ("TH: TRUESPORT 1", "THAILAND", "EN.-.TRUESPORT.1.th"), ("BR: SYFY HD", "BRASIL", "São.Paulo/SP..Syfy.HD.³.br"),
            ("BR: SYFY", "BRASIL", "São.Paulo/SP..Syfy.br"), ("BR: TNT HD", "BRASIL", "TNT.br"),
            ("PE: ANTENA 3", "PERU", "ANTENA.3.OTT.pe"), ("KR: SPOTV PRIME 2 HD", "KOREA", "SPOTV.Prime2(유료).kr"),
            ("ZA: SUPERSPORT OTT", "SOUTH AFRICA", "SuperSport.OTT.za")))  # there it is a channel's own word

    def test_one_of_a_family_of_regional_channels(self):
        regions = tuple(f"Spectrum.News.-.{place}.us2" for place in (
            "Albany.Capital.Region", "Buffalo", "Rochester", "Syracuse", "Charlotte", "Raleigh", "Austin", "Columbus"))
        self.assertGuides((*regions, "Spectrum.News.1.-.Dayton.-.STVA.us2", "Spectrum.News.1.-.(MA).Worcester.us2"), (
            ("US: SPECTRUM NEWS 1 ALBANY", "USA", "Spectrum.News.-.Albany.Capital.Region.us2"),
            ("US: SPECTRUM NEWS 1 DAYTON", "USA", "Spectrum.News.1.-.Dayton.-.STVA.us2"),
            ("US: SPECTRUM NEWS", "USA", ""), ("US: SPECTRUM NEWS DEPORTES", "USA", "")))

    def test_a_network_in_a_city_is_its_station(self):
        sports = tuple(f"NBC.Sports.{place}.HD.us2" for place in (
            "Bay.Area", "Boston", "California", "Chicago", "Northwest", "Philadelphia", "Washington", "Bay.Area.Plus"))
        self.assertGuides(sports, (
            ("US: NBC SPORTS BOSTON", "USA", "NBC.Sports.Boston.HD.us2"), ("US: NBC BOSTON", "USA", ""),
            ("US: NBC PHILADELPHIA", "USA", "")))

    def test_south_africas_service_is_sold_next_door(self):
        self.assertGuides(("NatGeo.Wild.za", "Citizen.TV.ke"), (
            ("DSTV: National Geographic WILD", "DSTV | DOCUMENTARY", "NatGeo.Wild.za"),
            ("DSTV: Citizen TV", "DSTV | NEWS", "Citizen.TV.ke")))

    def test_a_list_for_bangladesh_has_indias_channels_too(self):
        self.assertGuides(("NTV.in", "Zee.Bangla.in", "STAR.JALSHA.in"), (
            ("BD | Zee Bangla HD", "BANGLADESH", "Zee.Bangla.in"), ("BD_STAR JALSHA", "BENGALI | TV", "STAR.JALSHA.in"),
            ("BD_NTV Bangla", "BENGALI | TV", ""), ("BD | NTV News", "INR | Bangla", "")))

    def test_a_networks_only_listing_for_a_row_that_adds_a_language(self):
        names = profile.TodaysNames(countries={("aaj", "tak", "bangla"): {"in"}, ("aaj", "tak"): {"in"}})
        star = [f"Star{name}.in" for name in ("", *map(".{}".format, "Plus Gold Jalsha Maa Pravah Suvarna Utsav Vijay".split()))]
        self.assertGuides(("NATIONAL.GEOGRAPHIC.in", "Aaj.Tak.in", "Zee.News.in", "Zee.News.Kannada.in", "POGO.in", "Q.in", *star), (
            ("IN: NAT GEO TAMIL", "INDIA", "NATIONAL.GEOGRAPHIC.in"), ("IN: AAJ TAK BANGLA", "INDIA", ""),
            ("IN: ZEE NEWS TAMIL", "INDIA", ""), ("IN: POGO TELUGU", "INDIA", "POGO.in"),
            # A letter, and a word that many names begin with, don't tell the channel.
            ("IN: THE Q MARATHI", "INDIA", ""), ("IN: PUNJAB STAR", "INDIA", "")), names)

    def test_a_known_name_with_its_words_parted_in_another_way(self):
        def called(*words, other=()):
            return profile.TodaysName(words, only_here=False, further=other)
        names = profile.TodaysNames({
            ("ca", ("ztele",)): called("z"), ("ca", ("lassemblee", "nationale")): called("assemblee", "nationale", "cable", "tv"),
            ("ca", ("arte", "vie")): called("artv"), ("ca", ("art", "evie")): called("evie"), ("ca", ("ma", "tv")): called("mali")})
        self.assertGuides(("Z.ca2", "Assemblée.Nationale.Cable.TV.ca", "ARTV.ca", "Evie.ca", "Mali.ca"), (
            ("CA: Z TELE HD", "CANADA", "Z.ca2"), ("CA: L ASSEMBLEE NATIONALE", "CANADA", "Assemblée.Nationale.Cable.TV.ca"),
            ("CA: ARTE VIE", "CANADA", "ARTV.ca"), ("CA: ARTEVIE", "CANADA", ""),  # two channels' letters
            ("CA: MATV", "CANADA", "")), names)  # too few letters to tell

    def test_a_station_listed_by_its_number_and_its_country(self):
        self.assertGuides((
            "Canal.7.de.Costa.Rica.(Teletica).cr", "Canal.11.de.Costa.Rica.cr", "Canal.Extra.TV.42.de.Costa.Rica.cr",
            "Canal.13.de.Chile.cl", "Canal.24.Horas.(Chile).cl", "Canal.37.de.República.Dominicana.(CDN).do",
            "Canal.4.de.Guadalajara.(México).mx"), (
            ("CR: TELETICA HD", "COSTA RICA", "Canal.7.de.Costa.Rica.(Teletica).cr"),
            ("CR: CANAL 7", "COSTA RICA", "Canal.7.de.Costa.Rica.(Teletica).cr"),
            ("CR: CANAL 11", "COSTA RICA", "Canal.11.de.Costa.Rica.cr"),
            ("CR: EXTRA TV 42", "COSTA RICA", "Canal.Extra.TV.42.de.Costa.Rica.cr"),
            ("CL: CANAL 13 HD", "CHILE", "Canal.13.de.Chile.cl"), ("CL: CANAL 24", "CHILE", ""),
            ("DO: CDN", "REPUBLICA DOMINICANA", "Canal.37.de.República.Dominicana.(CDN).do"),
            ("MX: CANAL 4", "MEXICO", "")))  # Guadalajara's is no channel of the whole country

    def test_canal_or_an_article_in_front_that_one_side_leaves_out(self):
        with second_guide_source.with_its_countries():
            self.assertGuides((
                "RCN.co", "El.Trece.py", "El.Garage.ar", "Le.Figaro.TV.fr", "La.1.es", "El.Tiempo.co", "Plus.fr", "Sur.es",
                "Canal.Sur.es", "El.Mundo.pt", "Mundo.mx"), (
                ("CO: CANAL RCN", "COLOMBIA", "RCN.co"), ("PY: TRECE HD", "PARAGUAY", "El.Trece.py"),
                ("AR: GARAGE TV", "ARGENTINA", "El.Garage.ar"), ("FR: FIGARO TV", "FRANCE", "Le.Figaro.TV.fr"),
                ("ES: CANAL 1", "SPAIN", ""), ("FR: CANAL PLUS", "FRANCE", ""), ("ES: CANAL SUR", "SPAIN", "Canal.Sur.es")))

    def test_the_balkans_in_latin_letters(self):
        with second_guide_source.with_its_countries():
            self.assertGuides((
                "Сител.mk", "Канал.5.mk", "МРТ.1.mk", "Наша.ТВ.mk", "Алфа.mk", "Планета.Фолк.bg", "Диема.Фемили.bg",
                "Нова.телевизия.bg", "Magic.TV.Cyrillic.bg", "Тянков.Фолк.bg", "Канал.5.ua"), (
                ("MK: SITEL HD", "MACEDONIA", "Сител.mk"), ("MK: KANAL 5", "MACEDONIA", "Канал.5.mk"),
                ("MK: MRT 1", "MACEDONIA", "МРТ.1.mk"), ("MK: NASHA TV", "MACEDONIA", "Наша.ТВ.mk"),
                ("MK: NASA TV", "MACEDONIA", "Наша.ТВ.mk"), ("MK: ALFA TV", "MACEDONIA", "Алфа.mk"),
                ("BG: PLANETA FOLK", "BULGARIA", "Планета.Фолк.bg"), ("BG: DIEMA FAMILY", "BULGARIA", "Диема.Фемили.bg"),
                ("BG: NOVA TV", "BULGARIA", "Нова.телевизия.bg"), ("BG: MAGIC TV", "BULGARIA", "Magic.TV.Cyrillic.bg"),
                ("BG: TYANKOV FOLK", "BULGARIA", "Тянков.Фолк.bg")))

    def test_the_countries_of_an_area_that_share_a_language(self):
        """Slovenia's HBO has other programmes than its neighbours' one, and what the Dominican Republic gets is in Spanish."""
        rows = [("EX-YU: HBO 2", "EUROPE | EX-YU"), ("CARIB: TCM", "AFRICA | CARIBBEAN"), ("CARIB: ESPN", "AFRICA | CARIBBEAN"),
                ("CARIB: AXN", "AFRICA | CARIBBEAN"), ("CARIB: TELEMICRO", "AFRICA | CARIBBEAN")]
        catalog = profile.GuideCatalog.from_ids((
            "HBO.2.rs", "HBO.2.si", "TCM.jm", "TCM.do", "ESPN.Caribbean.jm", "ESPN.tt", "AXN.jm", "AXN.tt", "AXN.do", "Telemicro.do"))
        with profile.more_countries({}, aliases={}, areas={"carib": ("tt",), "caribbean": ("tt",), "exyu": ("si",), "ex yu": ("si",)}):
            learned = profile.ListProfile(rows, catalog)
            readings = [learned.read(*row) for row in rows]
            self.assertEqual([learned.candidates(reading)[:1] for reading in readings],
                             [("HBO.2.rs",), ("TCM.jm",), ("ESPN.Caribbean.jm",), (), ("Telemicro.do",)])
            self.assertEqual(learned.alike(readings[3]), (("AXN.jm",), ("AXN.tt",)))

    def test_a_code_of_two_meanings_has_the_one_that_its_channels_have(self):
        """"AR" is Arab here, and not Argentine. France's guide has as many of these channels, but that is no matter."""
        both, arab, french = ("LBCI", "Roya TV", "Al Jadeed"), ("Syria TV", "Al Resalah", "Alaraby TV"), ("Melody Aflam", "ART Aflam", "Hekayat")
        ids = ("MTV.us2", *(f"MTV.{country}" for country in ("uk", "de", "es", "it")), "Melody.Drama.us", *(f"{name}.{feed}".replace(" ", ".") for names, feeds in ((both, ("ae", "fr")), (arab, ("ae",)), (french, ("fr",)))
                            for name in names for feed in feeds))
        others = [(f"AR (TO) {name}", "US | Entertainment") for name in (*both, *arab, *french)]
        self.assertGuides(("Al.Jadeed.us", *ids), (
            ("AR (TO) MTV", "US | Entertainment", ""), ("US: MTV", "US | Entertainment", "MTV.us2"),
            ("AR (TO) Al Jadeed", "US | Entertainment", "Al.Jadeed.us"),  # America's edition, and not the one at home
            ("AR (TO) Melody Drama", "US | Entertainment", "Melody.Drama.us"),
            ("AR (TO) Syria TV", "US | Entertainment", "")), others=others)
        # Egypt lists the same channels, and Lebanon's MTV as well. America's is still another one.
        ids = ("MTV.ae", "MTV.us2", *(f"{name.replace(' ', '.')}.{feed}" for name in (*both, *arab) for feed in ("ae", "fr")))
        self.assertGuides(("Al.Jadeed.us", *ids), (
            ("AR (TO) MTV", "US | Entertainment", ""), ("AR (TO) Al Jadeed", "US | Entertainment", "Al.Jadeed.us"),
        ), others=others)

    def test_a_resold_channel_has_its_whole_name(self):
        indian = ("Zee Cinema", "Aaj Tak", "Zing", "Star Gold", "Zee Marathi", "Zee Tamil", "Hum TV", "Prime Asia")
        others = [(f"IN (TO) {name}", "US | Entertainment") for name in indian]
        home = (f"{name}.in".replace(" ", ".") for name in indian)
        self.assertGuides(("JUST.us", "Zee.Cinema.us", *home), (
            ("IN (TO) Just In", "US | Entertainment", ""), ("IN (TO) Zee Cinema", "US | Entertainment", "Zee.Cinema.us"),
        ), others=others)

    def test_bosnias_own_code(self):
        self.assertGuides(("TV.Sarajevo.HD.(BH).ba", "Paramount.Network.(pl).cz"), (
            ("BA - TV SARAJEVO", "BOSNIA", "TV.Sarajevo.HD.(BH).ba"), ("CZ - PARAMOUNT NETWORK", "CZECH", "")))

    def test_the_lists_own_word_before_many_names(self):
        names = ("AXN", "HBO", "Space", "TNT", "Cinecanal", "Lifetime", "Tooncast", "Discovery", "Universal")
        catalog = tuple(f"{name}.us2" for name in names)
        rows = [(f"US: Latin {name}", "US | Entertainment") for name in names]
        self.assertGuides(catalog, [(*rows[0], "AXN.us2")], others=rows)
        # Several countries of the area have HBO: theirs isn't America's.
        self.assertGuides((*catalog, "HBO.mx", "HBO.co", "HBO.ar", "HBO.cl"), [(*rows[1], "")], others=rows)
        # Without the word this one would be no name at all.
        self.assertGuides((*catalog, "Latin.TV.ACTION.us2"), [
            ("US: Latin Action HD", "US | Entertainment", "Latin.TV.ACTION.us2")], others=rows)

    def test_the_country_behind_a_channels_name(self):
        """Lists write "Mnet Japan" and "TV3 Ghana"; "CNN Philippines" is a channel of its own."""
        with second_guide_source.with_its_countries():
            self.assertGuides((
                "Mnet.jp", "TV3.gh", "CNN.ph", "CNBC.id", "Comedy.Central.my", "Comedy.Central.HD.my", "i24.News.Israel.il"), (
                ("JP: MNET JAPAN", "JAPAN", "Mnet.jp"), ("GH: TV3 GHANA", "GHANA", "TV3.gh"),
                ("PH: CNN PHILIPPINES", "PHILIPPINES", ""), ("ID: CNBC INDONESIA", "INDONESIA", ""),
                ("MY: COMEDY CENTRAL MALAYSIA HD", "MALAYSIA", "Comedy.Central.HD.my")))

    def test_the_coast_and_the_picture(self):
        """Sportsnet West and Sportsnet Pacific are two channels, and a 4K feed may show something else."""
        self.assertGuides((
            "Sportsnet.West.ca2", "Sportsnet.Pacific.ca2", "Sportsnet.East.ca2", "Now.Sports.4K.1.hk", "Now.Sports.1.hk"), (
            ("CA: SPORTSNET WEST HD", "CANADA", "Sportsnet.West.ca2"), ("CA: SPORTSNET PACIFIC", "CANADA", "Sportsnet.Pacific.ca2"),
            ("HK: NOW SPORTS 1 HD", "HONG KONG", "Now.Sports.1.hk"), ("HK: NOW SPORTS 1 4K", "HONG KONG", "Now.Sports.4K.1.hk")))

    def test_the_second_channel_in_4k_is_not_the_second_channel(self):
        """"NOW SPORTS 4K 2" has programmes of its own, while "4K" behind a name or without such a listing is a picture."""
        for name, guides in (
                ("HK: NOW SPORTS 4K 2", ("Now.Sports.4K.2.hk",)),
                ("HK: NOW SPORTS 2 4K", ("Now.Sports.4K.2.hk", "Now.Sports.2.hk")), ("HK: NOW GOLF 4K 2", ("Now.Golf.2.hk",))):
            with self.subTest(name=name):
                learned = profile.ListProfile([(name, "HONG KONG")], profile.GuideCatalog.from_ids(
                    ("Now.Sports.4K.2.hk", "Now.Sports.2.hk", "Now.Golf.2.hk")))
                self.assertEqual(learned.candidates(learned.read(name, "HONG KONG")), guides)

    def test_which_full_listing_stands_in_for_an_empty_one(self):
        """The same whole name in another spelling. One that only begins alike is another channel."""
        for name, category, empty, full, same in (
                ("CA: CTV COMEDY", "CANADA", "CTV.COMEDY.ca", "CTV.COMEDY.CHANNEL.ca2", True),
                ("AR: MBC MASER", "ARABIC", "MBC.Maser.ae", "MBC.Masr.ae", True),
                ("RU: KUHNYA TV", "RUSSIA", "Кухня.ТВ.[RU].ua", "Кухня.ru", True),
                ("RU: TV 3", "RUSSIA", "ТВ-3.Россия.[RU].ua", "ТВ3.ru", True),
                ("AR: AL HAWYAH", "ARABIC", "Al.Hawyah.ae", "Al.Hayah.ae", False),
                ("IN: ZEE CINEMA HD", "INDIA", "ZEE.CINEMA.in", "ZEE.CINEMALU.in", False),
                ("BR: BAND SP", "BRASIL", "Band.SP.br", "Band.Sports.br", False),
                ("US: TENNIS TV", "USA", "Tennis.TV.us", "Tennis.Channel.us", False),
                ("US: CBS SPORTS HQ", "USA", "CBS.Sports.HQ.us", "CBS.Sports.Network.us", False),
                ("HK: NOW SPORTS 2 4K", "HONG KONG", "Now.Sports.4K.2.hk", "Now.Sports.2.hk", False),
                ("HK: NOW SPORTS 2 4K", "HONG KONG", "Now.Sports.2.hk", "NowSports.2.hk", True)):
            with self.subTest(name=name, full=full):
                learned = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids((empty, full)))
                self.assertEqual(profile.behind_empty_ones(
                    {name: (learned, learned.read(name, category), (empty,))}, (empty, full)), {name: (full,)} if same else {})

    def test_initials_in_brackets_are_no_country(self):
        """"Investigation.Discovery.(ID).ng" isn't Indonesia's."""
        with second_guide_source.with_its_countries():
            self.assertGuides(("Investigation.Discovery.(ID).ng", "Discovery.(ID).ng"), (
                ("NG: INVESTIGATION DISCOVERY", "NIGERIA", "Investigation.Discovery.(ID).ng"), ("NG: DISCOVERY", "NIGERIA", "")))

    def test_one_written_name_for_a_service_of_several_countries(self):
        """South Africa's "SS Football" is the sports channel that the same service sells in Nigeria."""
        names = register_names.with_written_down(register_names.today([]), [
            {"country": country, "name": "SuperSport *", "listed_as": "SS *"} for country in ("za", "ng")])
        with second_guide_source.with_its_countries():
            self.assertGuides(("SS.Football.Plus.za", "SS.Football.Plus.ng", "SS.Extra.ng"), (
                ("DSTV: SuperSport Football Plus", "DSTV | SPORTS", "SS.Football.Plus.za"),
                ("NG: SUPERSPORT EXTRA", "NIGERIA", "SS.Extra.ng")), names)

    def test_a_province_behind_a_city(self):
        self.assertGuides(("CTV.Calgary.ca2",), (
            ("CA: CTV Calgary Alberta", "CANADA", "CTV.Calgary.ca2"), ("CA: CTV Calgary Ontario", "CANADA", "")))

    def test_a_code_in_brackets_that_only_the_channels_explain(self):
        """One list writes "[AZ]" behind South Africa's channels. Elsewhere that is Arizona."""
        african = ("SABC 1", "SABC 2", "Kyknet", "Mzansi Magic", "Moja Love", "Newzroom Afrika", "Via", "Soweto TV")
        listed = ("M-Net.za", "SuperSport.1.my", "KNXV-DT.us_locals1",
                  *(f"{name.replace(' ', '.')}.za" for name in african))
        others = [(f"DSTV: {name} FHD [AZ]", "DSTV | ENTERTAINMENT") for name in african]
        self.assertGuides(listed, (
            ("DSTV: M-Net [AZ]", "DSTV | ENTERTAINMENT", "M-Net.za"),
            ("MY - M-NET [AZ]", "|AS| MALAYSIA", ""),  # the row names its country already
            ("US: ABC 15 (AZ)", "USA", "")), others=others)

    def test_the_country_written_into_the_name(self):
        with second_guide_source.with_its_countries():
            self.assertGuides((
                "ESPN.pe", "ESPN.mx", "Pakapaka.ar", "Cable.Noticias.co", "Nickelodeon.pt", "Hodhod.ae", "CNN.HD.uk", "BBC.NEWS.HD.uk",
                "Teleamazonas.ec"), (
                ("LAT - ESPN PERU UHD", "|AM| PERU", "ESPN.pe"), ("LAT - ARGENTINA PAKAPAKA", "|AM| ARGENTINA", "Pakapaka.ar"),
                ("LAT - CABLE NOTICIAS COLOMBIA", "|AM| COLOMBIA", "Cable.Noticias.co"),
                ("PT: Nickelodeon Português [PT]", "PORTUGAL", "Nickelodeon.pt"), ("AE: HODHOD ARABIC", "ARABIC", "Hodhod.ae"),
                # What is left is a channel for the whole world, and these are others.
                ("PH - CNN PHILIPPINES", "|AS| PHILIPPINES", ""), ("AE: BBC NEWS ARABIC", "ARABIC", "")))

    def test_the_second_source_writes_a_country_before_some_names(self):
        with second_guide_source.with_its_countries():
            self.assertGuides(("CA.-.Gusto.ca", "BH.-.Arena.Sport.Premium.1.ba", "CY.-.Sigma.TV.gr", "AB.-.Groupe.fr"), (
                ("CA: GUSTO", "CANADA", "CA.-.Gusto.ca"), ("BA - ARENA SPORT PREMIUM 1", "BOSNIA", "BH.-.Arena.Sport.Premium.1.ba"),
                ("CY - SIGMA TV", "|EU| CYPRUS", "CY.-.Sigma.TV.gr"), ("GR - SIGMA TV", "|GR| GREECE", ""),
                ("FR - GROUPE", "|EU| FRANCE", "")))

    def test_a_service_named_in_brackets(self):
        self.assertGuides(("plex.tv.Grit.Xtra.plex", "ABC.News.Live.us2"), (
            ("US (RK) Grit Xtra", "US | Entertainment", "plex.tv.Grit.Xtra.plex"),
            ("US: ABC News Live (NYC)", "USA", "")))  # a city tells which one it is

    def test_sport_with_a_number_right_behind_it(self):
        self.assertGuides(("Abu.Dhabi.Sports.1.ae", "Abu.Dhabi.Sports.2.ae"), (
            ("AR: ABU DHABI SPORT1 HD", "ARABIC", "Abu.Dhabi.Sports.1.ae"), ("AR: ABU DHABI SPORT 2", "ARABIC", "Abu.Dhabi.Sports.2.ae")))

    def test_a_name_that_begins_with_a_code_of_the_list(self):
        """"CA" is Canada there, and Cà Mau a province of Vietnam."""
        canadian = ("CTV", "Citytv", "Global", "TSN 1", "YTV", "Slice", "Showcase", "W Network")
        others = [(f"CA - {name}", "|NA| CANADA") for name in canadian]
        self.assertGuides(("Cà.Mau.vn", "Mau.ca2", *(f"{name.replace(' ', '.')}.ca2" for name in canadian)), (
            ("VN - CA MAU HD", "|AS| VIETNAM", "Cà.Mau.vn"), ("CA - MAU", "|NA| CANADA", "Mau.ca2")), others=others)

    def test_africas_countries_list_each_others_channels(self):
        """Wasafi TV is Tanzania's and stands in Kenya's guide. Kenya and Uganda have an NTV each."""
        names = profile.TodaysNames(countries={
            ("wasafi",): {"tz"}, ("ntv",): {"ke", "ug"}, ("africa", "magic", "epic"): {"za"}, ("metro",): {"gh", "se"}})
        rows = (("TZ: Wasafi TV", "AFRICA | TANZANIA", (("Wasafi.TV.ke",),)), ("UG: NTV", "AFRICA | UGANDA", ()),
                ("DSTV: Africa Magic Epic [NG]", "AFRICA | DSTV", (("Africa.Magic.Epic.za",),)), ("GH: METRO TV", "AFRICA | GHANA", ()))
        with second_guide_source.with_its_countries():
            catalog = profile.GuideCatalog.from_ids(("Wasafi.TV.ke", "NTV.ke", "Africa.Magic.Epic.za", "Metro.TV.se"))
            listed = profile.ListProfile([row[:2] for row in rows], catalog)
            for name, category, guides in rows:
                with self.subTest(name=name):
                    self.assertEqual(listed.alike(listed.read(name, category), names), guides)

    def test_a_service_named_by_the_folder(self):
        """"AZ" in front is Azerbaijan, but Azam in the folder "|AF| AZAM NETWORK"."""
        azam = ("Citizen TV", "KTN News", "K24", "Inooro TV", "Kameme TV", "TV47")
        others = [(f"AZ - {name.upper()}", "|AF| AZAM NETWORK") for name in azam]
        self.assertGuides(("Nat.Geo.Wild.ke", *(f"{name.replace(' ', '.')}.ke" for name in azam)), (
            ("AZ - NATGEO WILD", "|AF| AZAM NETWORK", "Nat.Geo.Wild.ke"),), others=others)


class EuropeanEditionTests(unittest.TestCase):
    """Channels of India and Pakistan as they are sent to Britain and the rest of Europe."""

    CATALOG = profile.GuideCatalog.from_ids((
        "COLORS.HD.in", "Zee.TV.HD.in", "KTV.in", "Zing.in", "News.State.UK.UP.in", "Discovery.HD.in",
        "COLORS.HD.uk", "Zee.TV.HD.uk", "SONY.TV.HD.uk", "SONY.MAX.2.uk", "KTV.uk", "TV.One.uk", "HUM.EUROPE.uk",
        "HUM.Masala.uk", "GEO.TV.uk", "Islam.Ch.Urdu.uk", "British.Muslim.uk", "Zee.TV.nl", "GEO.Television.de",
        *(f"Discovery.{country}" for country in "uk de fr it es pt nl be dk se no fi pl cz".split())))

    def assertGuides(self, category, expected):
        learned = profile.ListProfile([(name, category) for name in expected], self.CATALOG)
        for name, epg_id in expected.items():
            with self.subTest(channel=name):
                self.assertEqual(next(iter(learned.candidates(learned.read(name, category))), ""), epg_id)

    def test_britain_lists_the_edition_for_europe(self):
        self.assertGuides("|AS| INDIA - EU", {
            "IN - COLORS EU": "COLORS.HD.uk", "IN - SONY TV EU": "SONY.TV.HD.uk", "IN - SONY MAX 2 EU": "SONY.MAX.2.uk",
            "IN - ZEE TV UK": "Zee.TV.HD.uk", "IN - ZEE TV EU": "Zee.TV.HD.uk",
            "IN - COLORS": "COLORS.HD.in",               # at home it has other hours
            "IN - ZING EU": "",                          # Britain doesn't list it
        })
        self.assertGuides("|AS| PAKISTAN", {
            "PAK - HUM EU": "HUM.EUROPE.uk", "PAK - HUM EUROPE": "HUM.EUROPE.uk", "PAK - HUM TV EU UHD": "HUM.EUROPE.uk",
            "PAK - HUM MASALA EU": "", "PAK - HUM NEWS EU": "HUM.Masala.uk",  # since January 2026
            "PAK - GEO TV UHD EU": "GEO.TV.uk",
            "PAK - ISLAM CH URDU EU": "Islam.Ch.Urdu.uk", "PAK - BRITSH MUSLIM EU": "British.Muslim.uk",
            "PAK - GEO TV": "",
        })
        self.assertGuides("PAKISTAN | TV", {"PK : HUM TV EUROPE": "HUM.EUROPE.uk", **dict.fromkeys((
            "PK : PTV HOME", "PK : ARY ZINDAGI", "PK : EXPRESS TV", "PK : GREEN TV", "PK : AAN TV"), "")})

    def test_the_edition_for_north_america(self):
        catalog = profile.GuideCatalog.from_ids(("ARY.Digital.us2", "GEO.TV.ca2", "Geo.News.us2", "ARY.News.uk", "TV.One.us2"))
        rows = {"PAK - ARY DIGITAL (NA)": "ARY.Digital.us2", "PAK - GEO TV USA": "GEO.TV.ca2", "PAK - ARY NEWS USA": "",
                "PAK - GEO NEWS": ""}
        others = [f"PAK - {name}" for name in ("PTV HOME", "ARY ZINDAGI", "EXPRESS TV", "GREEN TV", "AAN TV")]
        learned = profile.ListProfile([(name, "|AS| PAKISTAN") for name in (*rows, *others)], catalog)
        for name, guide in rows.items():
            with self.subTest(name=name):
                self.assertEqual(next(iter(learned.candidates(learned.read(name, "|AS| PAKISTAN"))), ""), guide)

    def test_a_name_that_britain_gives_to_a_channel_of_its_own(self):
        self.assertGuides("|AS| INDIA - EU", {
            "IN - KTV EU": "",                           # Kent's, not the Tamil one
            "IN - DISCOVERY EU": "",
        })
        self.assertGuides("|AS| PAKISTAN", {"PAK - TV ONE EU": ""})

    def test_other_rows_that_end_like_it(self):
        self.assertGuides("IN | News", {  # India's Uttarakhand
            "IN | News State UP-UK": "News.State.UK.UP.in"})
        self.assertGuides("NEDERLAND", {"NL - COLORS EU": ""})


class IndiaInAmericaTests(unittest.TestCase):
    """India's channels as America, Canada and Britain get them: at other hours, often with other programmes."""

    CATALOG = profile.GuideCatalog.from_ids((
        "VIJAY.TV.in", "SUN.TV.in", "Aaj.Tak.in", "ZEE.TV.in", "ZEE.KANNADA.in", "MEGA.TV.in", "COLORS.HD.in", "NDTV.24x7.in",
        "SUN.MUSIC.in", "Sun.Music.us", "TV.Asia.us", "AAJ.TAK.us", "AAPKA.Colors.US.us2", "Zee.TV.us2", "Mega.TV.HD.us2",
        "TV.ONE.HD.us2", "COLORS.HD.uk",
        *(f"ATN.{name}.ca" for name in ("Vijay.TV", "Star.Plus", *(f"Show{letter}" for letter in "ABCDEFGHIJKLMNOPQRST"))),
        *(f"{name}.{feed}" for name in ("Bravo", "Film.One", "History", "Syfy") for feed in ("us2", "uk"))))

    ROWS = [(f"{code} {name}", f"{code} | Entertainment") for code in ("US", "UK")
            for name in ("Bravo", "Film One", "History", "Syfy")]

    def setUp(self):
        self.listed = profile.ListProfile(self.ROWS, self.CATALOG)

    def test_the_listing_of_the_country_that_gets_it(self):
        for name, category, guide in (
            ("US (IN) Vijay TV", "US | Entertainment", "ATN.Vijay.TV.ca"), ("US (Hindi) Aaj Tak", "US | Asian", "AAJ.TAK.us"),
            ("US (Hindi) Aapka Colors", "US | Asian", "AAPKA.Colors.US.us2"), ("UK (Hindi) Colors", "UK | Asian", "COLORS.HD.uk"),
            ("US (Tamil) SUN TV", "US | Asian", ""),      # only India lists it
            ("US Zee (Kannada)", "US | Asian", ""),       # Zee Kannada, which isn't America's Zee TV
            ("US (Tamil) Mega TV", "US | Asian", ""),     # America's Mega TV is in Miami
            ("US (Urdu) TV One", "US | Asian", ""), ("US: TV One", "USA | ENTERTAINMENT", "TV.ONE.HD.us2"),
            ("IN: SUN TV", "INDIA", "SUN.TV.in"), ("IN: NDTV 24x7 (ENG)", "INDIA", "NDTV.24x7.in"),
        ):
            with self.subTest(name=name):
                self.assertEqual(next(iter(self.listed.candidates(self.listed.read(name, category))), ""), guide)

    def test_a_channel_in_two_languages(self):
        rows = [(name, "US | Asian") for name in ("US (Hindi) TV Asia", "US TV Asia (Telugu)", "US Sun Music (Tamil)")]
        listed = profile.ListProfile([*rows, *self.ROWS], self.CATALOG)
        self.assertEqual([listed.candidates(listed.read(*row)) for row in rows], [("TV.Asia.us",), (), ("Sun.Music.us",)])

    def test_india_s_listing_leaves_such_a_row(self):
        for name, guide, expected in (
            ("US (IN) Vijay TV", "VIJAY.TV.in", (("ATN.Vijay.TV.ca",), False)), ("US (IN) Sun TV", "SUN.TV.in", ((), False)),
            ("US (IN) SAB TV", "ATN.SAB.TV.ca", ((), True)),
            ("US (IN) Star Plus", "ATN.Star.Plus.ca", ((), False)),  # America repeats its shows at other hours
        ):
            with self.subTest(name=name):
                self.assertEqual(self.listed.foreign_guide(name, "US | Entertainment", guide), expected)
        self.assertFalse(self.listed.own_listing("US: TV One", "USA ASIAN", "TV.ONE.HD.us2").stays)


class AmericanChannelTests(unittest.TestCase):
    """Channels of the United States in lists of all Latin America or the Caribbean."""

    CATALOG = profile.GuideCatalog.from_ids((
        "Starz.Encore.HD.us2", "Starz.HD.us2", "Starz.HD.(Pacific).us2", "BET.Her.us2", "3ABN.us2", "The.Africa.Channel.us2",
        "Magnolia.Network.HD.us2", "Magnolia.Network.ca2", "Game.Show.Network.HD.us2", "Comedy.TV.HD.us2",
        "Discovery.Turbo.TV.us2", "HBO.East.us2", "HBO.West.us2", "UNIVERSO.HD.us2", "NBA.League.Pass.1.us2", "TBS.HD.us2",
        "TBS.jp", "Telemundo.Satellite.Feed.us2", "Telemundo.Satellite.Feed.Pacific.us2",
        *(f"Canal.{name}.({country}).{code}" for name in ("Telemundo", "HBO", "Discovery.Turbo")
          for country, code in (("México", "mx"), ("Chile", "cl"), ("Panamá", "pa"))),
        "Cala.Classics.jm", "CNC3.jm", "Hype.TV.Jamaica.jm", "Synergy.TV.jm", "TVJ.Sports.jm", "Caribvision.bb",
        "Rush.Sports.bb", "RUSH.Prime.bb"))

    def assertGuides(self, category, expected):
        learned = profile.ListProfile([(name, category) for name in expected], self.CATALOG)
        for name, epg_id in expected.items():
            with self.subTest(channel=name):
                self.assertEqual(next(iter(learned.candidates(learned.read(name, category))), ""), epg_id)

    def test_a_channel_that_only_north_america_has(self):
        self.assertGuides("|SA| CARRIBEAN", {
            "CAR - HYPE TV JAMAICA": "Hype.TV.Jamaica.jm", "CAR - SYNERGY TV": "Synergy.TV.jm",
            "CAR - TVJ SPORTS": "TVJ.Sports.jm", "CAR - CARIBVISION": "Caribvision.bb",
            # The islands' own, as the lists write them.
            "CAR - CALA CLASSIC": "Cala.Classics.jm", "CAR - CNC3 TRINIDAD": "CNC3.jm", "CAR - RUSH": "Rush.Sports.bb",
            "CAR - RUSH SPORTS PRIME": "RUSH.Prime.bb", "CAR - RUSH +": "",
            "CAR - BET HER": "BET.Her.us2", "CAR - 3ABN HD": "3ABN.us2", "CAR - AFRICA CHANNEL": "The.Africa.Channel.us2",
            "CAR - MAGNOLIA NETWORK": "Magnolia.Network.HD.us2", "CAR - GAME SHOW NETWORK": "Game.Show.Network.HD.us2",
            "CAR - TBS": "", "CAR - COMEDY TV": "",     # Japan has the one, and the other says too little
            "CAR - NBA LEAGUE PASS 1": "",              # every service has numbers of its own
        })
        self.assertGuides("|SA| LATINO", {
            "LAT - STARZ ENCORE UHD": "Starz.Encore.HD.us2", "LAT - NBC UNIVERSO UHD": "UNIVERSO.HD.us2",
            "LAT - DISCOVERY TURBO": "",                # Latin America's shows something else
        })
        self.assertGuides("|AM| MEXICO", {"LAT - MXC| STARZ ENCORE": ""})  # Mexico's, if anybody's
        self.assertGuides("AFRICA | DSTV", {"DSTV: BET Her": ""})

    def test_a_coast_tells_the_american_network(self):
        self.assertGuides("|SA| LATINO", {
            "LAT - STARZ EAST UHD": "Starz.HD.us2", "LAT - STARZ WEST UHD": "Starz.HD.(Pacific).us2",
            "LAT - TELEMUNDO EAST UHD": "Telemundo.Satellite.Feed.us2",
            "LAT - TELEMUNDO WEST UHD": "Telemundo.Satellite.Feed.Pacific.us2",
            "LAT - TELEMUNDO": "", "LAT - HBO EAST": "", "LAT - HBO WEST": "",  # Latin America's HBO has coasts as well
        })


class SyncTests(unittest.TestCase):
    def test_reserves_schedules_for_placeholders_and_wrong_country_guides(self):
        base = {"server_id": "server_2", "enabled": "TRUE"}
        reserved = automatch.learned_list_connection_ids([
            {**base, "channel_name": "TR: Kanal D", "category_name": "TURKEY", "action": "AUTO_DUMMY"},
            {**base, "channel_name": "TR: NTV", "category_name": "TURKEY", "action": "AUTO_EPGSHARE",
             "epg_id": "NTV.HD.ca2"},
            {**base, "channel_name": "TR: Show TV", "category_name": "TURKEY", "action": "MANUAL",
             "epg_id": "Show.in"},
        ], CATALOG)
        self.assertEqual(reserved, {"Kanal.D.HD.tr", "NTV.HD.tr"})

    def test_reserves_the_name_in_another_spelling_for_when_the_listing_is_empty(self):
        self.assertEqual(automatch.learned_list_connection_ids([{
            "server_id": "server_2", "enabled": "TRUE", "channel_name": "IN: Aadinath TV", "category_name": "INDIA",
            "action": "AUTO_DUMMY"}], ("Aadinath.TV.in", "AADINATH.in", "AASTHA.in")), {"Aadinath.TV.in", "AADINATH.in"})

    def test_only_a_wholly_new_server_skips_the_batch_limit(self):
        new = {("server_1", "9"), ("server_3", "1"), ("server_3", "2")}
        self.assertEqual(automatch.first_import_servers(new, {("server_1", "1")}), {"server_3"})
        # An empty mapping may be a failed read, so the limit stays.
        self.assertEqual(automatch.first_import_servers(new, set()), frozenset())


class SharedReadingTests(unittest.TestCase):
    """A build asks for the same lists in several steps, and each name is read once."""

    def test_the_same_list_is_read_once(self):
        ids = ("Das.Erste.de", "CNN.us", "CNN.uk")
        catalog = profile.GuideCatalog.from_ids(ids)
        self.assertIs(profile.GuideCatalog.from_ids(list(ids)), catalog)
        self.assertIsNot(profile.GuideCatalog.from_ids(ids[:2]), catalog)
        rows = [("server_1", "DE: Das Erste HD", "Germany"), ("server_2", "US: CNN", "USA")]
        first, again = profile.profiles_by_server(rows, catalog), profile.profiles_by_server(iter(rows), catalog)
        self.assertEqual(list(first), ["server_1", "server_2"])
        for server_id, reading in first.items():
            self.assertIs(again[server_id], reading)
        self.assertIsNot(profile.profiles_by_server(rows[:1] * 2, catalog)["server_1"], first["server_1"])

    def test_other_countries_need_another_reading(self):
        ids = ("Das.Erste.de", "CNN.us")
        before = profile.GuideCatalog.from_ids(ids)
        with second_guide_source.with_its_countries():
            inside = profile.GuideCatalog.from_ids(ids)
            self.assertIsNot(inside, before)
        self.assertIsNot(profile.GuideCatalog.from_ids(ids), inside)


class ReaderTests(unittest.TestCase):
    def read(self, name, text):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / name
            path.write_text(text, encoding="utf-8")
            return [(channel.name, channel.category) for channel in reader.read_list(path)]

    def test_reads_common_list_formats_without_stream_addresses(self):
        row = ("TR: Kanal D, HD", "TURKEY, ULUSAL")
        self.assertEqual(self.read("a.m3u", (
            '#EXTM3U\n#EXTINF:-1 tvg-id="" tvg-name="x" group-title="TURKEY, ULUSAL",TR: Kanal D, HD\n'
            "http://host/live/user/secret/1.ts\n")), [row])
        self.assertEqual(self.read("a.json", '[{"name": "TR: Kanal D, HD", "category_name": "TURKEY, ULUSAL"}]'), [row])
        self.assertEqual(self.read("a.csv", 'channel_name,category_name\n"TR: Kanal D, HD","TURKEY, ULUSAL"\n'), [row])
        self.assertEqual(self.read("b.m3u", "#EXTM3U\n#EXTINF:-1,Kanal D\nhttp://host/1\n"), [("Kanal D", "")])

    def test_refined_list_and_benchmark(self):
        catalog = profile.GuideCatalog.from_ids(CATALOG)
        refined = reader.refine([Channel("", *row) for row in names(TURKEY, lambda n: f"QX7: {n} HD")], catalog)
        self.assertEqual({row["country"] for row in refined}, {"tr"})
        self.assertEqual(reader.scorecard(refined)["guide exists"], "12 (100.0%)")
        for style, counts in reader.benchmark(catalog).items():
            with self.subTest(style=style):
                self.assertEqual(counts["wrong country"], 0)
                self.assertGreater(counts["right"] / counts["channels"], 0.6)


if __name__ == "__main__":
    unittest.main()
