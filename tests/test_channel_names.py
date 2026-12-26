"""The name a viewer reads for each channel: examples from three real lists."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import channel_groups as groups
import channel_names as names
import provider_list_profile as profile

CATALOG = (
    "Sky.Sports.News.HD.uk", "Sky.Sports.F1.HD.uk", "Sky.Cinema.Action.HD.uk", "BBC.One.EastHD.uk", "ITV1.HD.uk",
    "Nat.Geo.Wild.HD.uk", "Cartoon.Network.HD.uk", "Channel.5.HD.uk", "Channel.5.+1.uk", "HGTV.HD.us2",
    "HBO.HD.us2", "HBO.HD.(Pacific).us2", "Cartoon.Network.HD.us2", "ESPN2.HD.us2", "MSNBC.HD.us2", "truTV.HD.us2",
    "beIN.Sports.1.HD.fr", "beIN.Sports.2.HD.fr", "beIN.Sports.Max.4.HD.fr", "TF1.HD.fr", "Canal+.Sport.HD.fr",
    "TRT.World.HD.tr", "TRT.Belgesel.HD.tr", "Eurosport.1.HD.pl", "Eurosport.2.HD.pl", "HBO.HD.pl", "TVN.24.HD.pl",
    "Star.Maa.HD.in", "Star.Plus.HD.in", "Zee.Cinema.HD.in", "APTN.HD.ca2", "TSN1.HD.ca2", "Sportsnet.West.HD.ca2",
    "OSN.TV.ae", "Disney.Channel.HD.fr",
)

# A real list teaches its labels by the many names behind each. These do so here; no test looks at them.
BACKDROP = {
    ("UK: ", "UK | GENERAL"): "Alibi|Dave|Drama|Film4|Gold|LaLiga TV|LaLiga Extra|More4|Yesterday",
    ("UK HD : ", "UK | GENERAL"): "Al Jazeera|CNN|Euronews|GB News|Talk TV|Bloomberg",
    ("PL | Canal+ | ", "EUROPE | POLAND"): "Eurosport 2|HBO|Kino Polska|Polsat|TVP Info|TVN 24",
    ("PL: ", "POLAND FHD"): "Eurosport 1|Eurosport 2|HBO|TVN 24",
    ("US ", "US | General"): "Bravo|Freeform|Hallmark Channel|Syfy|TBS|truTV|HGTV|Fort Myers TV",
    ("US (ESPN+ 155) | ", "SPORTS | ESPN+"): "Football: UCLA vs. Oregon|Golf: Masters Highlights",
    ("CA ", "CA | Canada"): "City Vancouver|Global Toronto|Showcase|Slice|W Network|TSN 1",
    ("TR: ", "EUROPE | TURKEY"): "Haber Global|Kanal D|Show TV|Star TV|TRT World|Belgesel TV",
    ("FR: ", "EUROPE | FRANCE"): "Arte|France 2|France 3|Gulli|TMC|beIN Sports 2",
    ("24/7: ", "US : 24X7"): "Cheers|Frasier|Friends|Monk|Seinfeld|The Nanny",
    ("TELUGU: ", "TELUGU"): "ETV|Gemini TV|Maa Movies|Star Maa Gold|Zee Telugu|Sakshi TV",
    ("OSN - ", "|AR| OSN"): "Bloomberg|Discovery|Disney Junior|Moonbug Kids|Nickelodeon|TLC|MTV",
    ("ES DAZN | ", "NFL | LIVE ONLY"): "Boxeo|Copa del Rey|Formula Uno|Golf Total|MotoGP Extra",
    ("NFL | ", "NFL | LIVE ONLY"): "Bears|Colts|Giants|Rams|RedZone",
}
# The guide a station is connected to; copies join by it.
GUIDES = {"US abc 7 (WABC) New York": "WABC-DT.us_locals1", "US ABC (WABC)": "WABC-DT.us_locals1",
          "US New York, NY WABC ABC 7": "WABC-DT.us_locals1"}

# (name as the provider sends it, its category, what a viewer reads)
ONE_LIST = (
    # labels, brackets, bullets and picture marks go
    ("UK: SKY SPORTS NEWS ᶠᴴᴰ", "UK | NEWS", "Sky Sports News"),
    ("UK HD : Sky Sports News", "UK | NEWS", "Sky Sports News"),
    ("|UK| SKY SPORTS F1 HD (Backup)", "UK | SPORTS", "Sky Sports F1"),
    ("UK: Sky Cinema Action (4K)", "UK | MOVIES", "Sky Cinema Action"),
    ("✦ UK: ITV1 FHD ◉", "UK | GENERAL", "ITV1"),
    ("UK: BBC ONE 1080p", "UK | GENERAL", "BBC One"),
    ("UK: CHANNEL 5 HD", "UK | GENERAL", "Channel 5"),
    ("UK: NATGEO WILD HD", "UK | DOCUMENTARY", "Nat Geo Wild"),
    ("UK: Nat Geo Wild SD", "UK | DOCUMENTARY", "Nat Geo Wild"),
    ("IT| ƧKЧ ƧPӨЯT 24 FHD", "EUROPE | ITALY", "Sky Sport 24"),
    ("Discovery -HD (Local) ''hevc h.265''", "EUROPE | GERMANY", "Discovery"),
    ("PL | Canal+ | Eurosport 1 HD", "EUROPE | POLAND", "Eurosport 1"),
    ("PL | Canal+ | HBO FHD", "EUROPE | POLAND", "HBO"),
    ("PL | Canal+ | TVN24 HD", "EUROPE | POLAND", "TVN 24"),
    ("PL | Canal+ | TVN 24", "EUROPE | POLAND", "TVN 24"),
    ("CA (FR) APTN", "CA | Canada", "APTN · FR"),
    ("CA APTN", "CA | Canada", "APTN"),
    ("24/7: Diff'rent Strokes", "US : 24X7", "Diff'rent Strokes"),
    ("24/7: 20/20", "US : 24X7", "20/20"),
    ("24/7: The Office (UK)", "US : 24X7", "The Office UK"),
    ("UK: Survivor (RU)", "UK | GENERAL", "Survivor Russia"),
    ("CA RTN (RU)", "CA | Canada", "RTN"),
    ("24/7: FRIDAY THE 13TH", "US : 24X7", "Friday the 13th"),
    ("TR: NO EVENT STREAMING - 8K EXCLUSIVE", "TURKEY", "No Event Streaming - Exclusive"),
    ("TR - NOW HD", "TURKEY", "Now"),
    ("24/7: M*A*S*H", "US : 24X7", "M*A*S*H"),
    ("TR: 24 TV HD", "EUROPE | TURKEY", "24 TV"),
    ("GUJ: Gujarat First SD", "GUJARATI | TV", "Gujarat First"),
    ("HINDI-KADER KHAN MOVIES HD", "Bollywood Movies/Actors HINDI", "Kader Khan Movies"),
    ("BIGG BOSS 24X7 HINDI HD", "BIGG BOSS 24X7", "Bigg Boss 24x7 Hindi"),
    ("US: INSP HD", "US | General", "INSP"),
    ("UK: EURO CINEMA 1 ⱽᴵᴾ ᴿᴬᵂ", "UK | MOVIES", "Euro Cinema 1"),
    ("UK: SPORTS EXTRA 4 ᴿᴬᵂ ˢᵃᵗ", "UK | SPORTS", "Sports Extra 4"),
    ("US TELEMUNDO (KDEN) PARKER", "US | TELEMUNDO", "Telemundo Parker"),
    # a short word in a person's or a show's name is a word, in a channel's name an abbreviation
    ("HINDI-RAJKUMAAR RAO MOVIES HD", "Bollywood Movies/Actors 24/7", "Rajkumaar Rao Movies"),
    ("24/7: SINGER JAZ DHAMI", "US : 24X7", "Jaz Dhami"),
    ("24/7: SINGER GURI", "US : 24X7", "Guri"),
    ("24/7: WEBSERIES THE TEST CASE", "US : 24X7", "The Test Case"),
    ("24/7: Two Pints Of Lager And A Packet Of Crisps", "US : 24X7", "Two Pints of Lager and a Packet of Crisps"),
    ("24/7: Narcos: Mexico", "US : 24X7", "Narcos: Mexico"),
    ("24/7: James Bond - 007", "US : 24X7", "James Bond - 007"),
    ("24/7: Sex And The City", "US : 24X7", "Sex and the City"),
    # one odd writing is evened
    ("IN: Mnx HD", "INDIA | MOVIES", "MNX"),
    ("TR: 9xm", "INDIA | MUSIC", "9XM"),
    ("IN: B4u Kadak", "INDIA | MUSIC", "B4U Kadak"),
    # a free channel's source is not part of its name
    ("UK: YT Bangla Sahib", "PUNJABI | RELIGIOUS", "Bangla Sahib"),
    # what tells channels apart stays
    ("OSN - KIDS UHD", "|AR| OSN", "OSN Kids"),
    ("OSN - DISNEY CHANNEL HD", "|AR| OSN", "Disney Channel"),
    ("UK: M. LALIGA HD (BK-2)", "UK | SPORTS", "M. LaLiga"),
    ("UK: CHANNEL 5 +1", "UK | GENERAL", "Channel 5 +1"),
    ("US HBO (West)", "US | MOVIES", "HBO West"),
    ("US HBO (East)", "US | MOVIES", "HBO"),
    ("DSTV: Disney Junior Português [PT]", "DSTV | KIDS", "Disney Junior Português"),
    ("CA: SPORTSNET WEST HD", "CA | SPORTS", "Sportsnet West"),
    ("UK: BBC ONE (SCOTLAND)", "UK | GENERAL", "BBC One Scotland"),
    ("US Bally Sports Sun (Alt)", "US | Sports", "Bally Sports Sun Alt"),
    # capitals as other names and the guide write them
    ("TR: TRT BELGESEL HD", "EUROPE | TURKEY", "TRT Belgesel"),
    ("US MSNBC HD", "US | News", "MSNBC"),
    ("US TRUTV", "US | General", "truTV"),
    ("FR: BEIN SPORTS MAX 4 HD", "EUROPE | FRANCE", "beIN Sports Max 4"),
    ("FR: beIN SPORTS 1 FHD", "EUROPE | FRANCE", "beIN Sports 1"),
    ("TELUGU: STAR-MAA (FHD)", "TELUGU", "Star Maa"),
    # American stations
    ("US abc 7 (WABC) New York", "US | ABC", "ABC 7 New York"),
    ("US ABC (WABC)", "US | Locals", "ABC 7 New York"),
    ("US New York, NY WABC ABC 7", "US | Locals", "ABC 7 New York"),
    ("US FOX 24 FORT SMITH AR (KFTA)", "US | Fox", "FOX 24 Fort Smith, AR"),
    ("US PBS (KBDI) CO | Denver", "US | Locals", "PBS Denver, CO"),
    ("US PBS (WNMU) MI", "US | Locals", "PBS WNMU MI"),
    ("US CBS 8 DES MOINES IA (KCCI)", "US | CBS", "CBS 8 Des Moines, IA"),
    # slots keep their number and their event, without the time stamp
    ("US (ESPN+ 154) | NHL: OTT vs. BOS (OTT vs. BOS) (2026-10-05 19:30:40)", "SPORTS | ESPN+",
     "ESPN+ 154: NHL: OTT vs. BOS"),
    ("US (ESPN+ 480) |  (2098-12-31 08:07:33)", "SPORTS | ESPN+", "ESPN+ 480"),
    ("(FLSP 663) | volleyball:  St. Mary`s (TX) vs DBU _ Women`s (St. Mary`s (TX) vs DBU) (2026-10-09 19:01:20)",
     "SPORTS | FLSP", "FLSP 663: Volleyball: St. Mary's (TX) vs DBU - Women's"),
    ("(FLSP 953) | live:  Clark University vs Keene State _ Field Hockey (Clark (MA) vs Keene State) (2026-10-14 18:00:40)",
     "SPORTS | FLSP", "FLSP 953: Clark University vs Keene State - Field Hockey"),
    ("US (ESPN+ 313) | NCAA Football: Oklahoma St vs. Clemson (Oklahoma St vs. Clemson (ESP)) (2026-12-29 17:30:05)",
     "SPORTS | ESPN+", "ESPN+ 313: NCAA Football: Oklahoma St vs. Clemson (ESP)"),
    ("US (ESPN+ 182) | ESPN+: Mon_ 10/5 _ The Rich Eisen Show (Mon_ 10/5 _ The Rich Eisen Show) (2026-10-05 12:00:30)",
     "SPORTS | ESPN+", "ESPN+ 182: The Rich Eisen Show"),
    ("(FLSP 542) | live:  Washington and Lee vs Roanoke _ Field Hockey (W&L vs Roanoke) (2026-10-07 19:04:25)",
     "SPORTS | FLSP", "FLSP 542: Washington and Lee vs Roanoke - Field Hockey"),
    ("UK: DAZN PPV 27 - UCLA @ OHIO STATE | Sat 17 Jan 19:00 | 8K EXCLUSIVE", "UK | DAZN PPV",
     "DAZN PPV 27: UCLA @ Ohio State · Sat 17 Jan 19:00"),
    ("2. BUNDESLIGA BOCHUM - SCHALKE | Sat 31 Jan 12:55 | 8K EXCLUSIVE | SE: VIAPLAY PPV 9", "SWEDEN VIAPLAY PPV",
     "Viaplay PPV 9: 2. Bundesliga Bochum - Schalke · Sat 31 Jan 12:55"),
    ("AU | Stan Event 45 (LIVE EVENT ONLY)", "SPORTS | Stan Sports", "Stan Event 45"),
    ("US (ESPN+ 358) | WWE: WWE NXT (WWE NXT) (2026-10-06 20:00:35)", "SPORTS | ESPN+", "ESPN+ 358: WWE NXT"),
    ("PPV EVENT 13: WOW FC 23 (10.18 1:00 PM ET)", "PPV", "PPV Event 13: WOW FC 23 (10.18 1:00 PM ET)"),
    ("ES DAZN | NFL - Giants @ Rams (en castellano) | 22.09 02:15", "NFL | LIVE ONLY",
     "NFL: Giants @ Rams (en Castellano)"),
    # "MY" is a network where a channel number follows, though the folder is called "USA CW & MY"
    ("USA - MY 65 (WRBW) ORLANDO", "|NA| USA CW & MY", "MY 65 Orlando"),
    ("USA - MY 43 CLEVELAND OH (WUAB)", "|NA| USA CW & MY", "MY 43 Cleveland, OH"),
    ("PSL - A SPORTS HD", "WORLD CRICKET", "PSL - A Sports"),
    # headings stay headings
    ("##### UK - UNITED KINGDOM #####", "UK | GENERAL", "— United Kingdom —"),
)


def shown(rows: list[tuple[str, str]], catalog: tuple[str, ...] = CATALOG) -> list[str]:
    """What a viewer reads for each (name, category) of one list."""
    known = profile.GuideCatalog.from_ids(catalog)
    rows = [*rows, *((f"{label}{name}", category) for (label, category), found in BACKDROP.items()
                     for name in found.split("|"))]
    found = [groups.SourceRow(str(number), name, category, "ppv" if "PPV" in name or "ESPN+" in name else "linear",
                              real_guide=GUIDES.get(name, ""))
             for number, (name, category) in enumerate(rows)]
    learned = profile.ListProfile([(row.name, row.category) for row in found], known)
    result = names.names_by_server(
        {"server_1": found}, {"server_1": learned}, {"server_1": groups.group_channels(found, learned)}, catalog)
    return [result["server_1"][row.stream_id] for row in found]


class ChannelNameTests(unittest.TestCase):
    maxDiff = None

    def test_lists_and_guide_agree_on_capitals(self) -> None:
        lists = {
            "server_1": [("IN: Zee Zindagi", "INDIA"), ("UK: Mad Dog TV", "UK"), ("BG: bTV", "BULGARIA")],
            "server_2": [("IN | ZEE ZINDAGI", "INDIA"), ("UK | MAD Dog TV", "UK"), ("BD | BTV", "BANGLADESH")],
            "server_3": [("IN - Zee ZINdagi", "INDIA"), ("UK - MAD Dog TV", "UK"), ("BG - BTV", "BULGARIA")],
        }
        known = profile.GuideCatalog.from_ids(CATALOG)
        rows = {server: [groups.SourceRow(stream_id=str(number), name=name, category=category)
                         for number, (name, category) in enumerate(found)] for server, found in lists.items()}
        learned = {server: profile.ListProfile([(row.name, row.category) for row in found], known)
                   for server, found in rows.items()}
        result = names.names_by_server(rows, learned, {}, (*CATALOG, "Zee.Zindagi.in"))
        self.assertEqual({server: list(found.values()) for server, found in result.items()}, {
            "server_1": ["Zee Zindagi", "MAD Dog TV", "bTV"],
            "server_2": ["Zee Zindagi", "MAD Dog TV", "BTV"],           # Bangladesh's BTV is another channel
            "server_3": ["Zee Zindagi", "MAD Dog TV", "bTV"],
        })

    def test_copies_take_the_place_that_other_names_have_too(self) -> None:
        copies = [("CBS 12 Hutchinson", False), ("CBS 12 Wichita, KS", False)]
        spelling = names.Spelling([*(name for name, _ in copies), "NBC 3 Wichita, KS"])
        self.assertEqual(names._best(copies, spelling), "CBS 12 Wichita, KS")

    def test_examples(self) -> None:
        found = shown([(name, category) for name, category, _ in ONE_LIST])
        for (name, category, wanted), result in zip(ONE_LIST, found):
            with self.subTest(name=name, category=category):
                self.assertEqual(result, wanted)


if __name__ == "__main__":
    unittest.main()
