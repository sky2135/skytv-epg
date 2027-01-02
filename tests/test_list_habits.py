"""Lists written in many providers' ways: each channel keeps the guide that it has in the plainest one."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import adult_channels
import channel_countries
import list_habits
import provider_list_profile as profile
from list_habits import Written

# What nearly every country has, so that only the country tells which listing is right.
EVERYWHERE = ("Discovery Channel", "Eurosport 1", "Nickelodeon", "Cartoon Network", "MTV", "Disney Channel", "National Geographic")
CHANNELS = {
    "gb": (*EVERYWHERE, "BBC One", "ITV2", "Dave", "Film4", "Sky Atlantic", "Sky Arts", "Quest Red", "Alibi", "More4", "E4",
           "TNT Sports 1", "Yesterday", "Gold", "Eden"),
    "tr": (*EVERYWHERE, "Kanal D", "Show TV", "TRT Belgesel", "TRT 1", "Halk TV", "Haber Global", "Beyaz TV", "Kanal 7",
           "Tivibu Spor", "TGRT Haber", "Ulke TV", "Minika Cocuk", "Dream Turk"),
    "de": (*EVERYWHERE, "Das Erste", "ZDF", "RTL", "ProSieben", "Kabel Eins", "Tele 5", "Arte", "Phoenix", "KiKA", "Sat.1 Gold",
           "WDR Fernsehen", "Super RTL", "ServusTV"),
    "mx": (*EVERYWHERE, "Azteca 7", "Canal Once", "Las Estrellas", "Imagen TV", "Multimedios", "Foro TV", "TUDN", "Canal 5",
           "ADN 40", "Milenio TV"),
    "cy": ("Sigma TV", "Omega TV", "Alpha Kyprou", "RIK 1", "RIK 2"),
}
NAMES = {"gb": "United Kingdom", "tr": "Turkey", "de": "Germany", "mx": "Mexico", "cy": "Cyprus"}
CODES = {country: {"gb": "UK"}.get(country, country.upper()) for country in CHANNELS}
LONG_CODES = {"gb": "GBR", "tr": "TUR", "de": "DEU", "mx": "MEX", "cy": "CYP"}
HERE = {"gb": "Royaume-Uni", "tr": "Turquie", "de": "Allemagne", "mx": "Mexique", "cy": "Chypre"}


def ids(names, country):
    return [f"{name.replace(' ', '.')}.{'uk' if country == 'gb' else country}" for name in names]


CATALOG = profile.GuideCatalog.from_ids([guide for country, names in CHANNELS.items() for guide in ids(names, country)])
ROWS = [(country, name, number) for number, (country, name) in enumerate(
    ((country, name) for country, names in CHANNELS.items() for name in names), 101)]


def flag(country):
    return "".join(chr(0x1F1E6 + ord(letter) - 97) for letter in country)


def glued(name):
    return "".join(word[:1].upper() + word[1:] for word in name.split())


def kind(number):
    return ("Entertainment", "Sports", "Movies")[number % 3]


# {how a list is written: (the name, the folder) of a channel}
LAYOUTS = {
    "UK: BBC One": lambda c, n, i: (f"{CODES[c]}: {n}", kind(i)),
    "UK | General": lambda c, n, i: (n, f"{CODES[c]} | {kind(i)}"),
    # behind the name
    "BBC One UK": lambda c, n, i: (f"{n} {CODES[c]}", kind(i)),
    "BBC One UK HD": lambda c, n, i: (f"{n} {CODES[c]} HD", kind(i)),
    "BBC One | UK | HD": lambda c, n, i: (f"{n} | {CODES[c]} | HD", kind(i)),
    "BBC One (UK)": lambda c, n, i: (f"{n} ({CODES[c]})", "Live"),
    "BBC One HD [GBR]": lambda c, n, i: (f"{n} HD [{LONG_CODES[c]}]", "Live"),
    "BBC One, United Kingdom": lambda c, n, i: (f"{n}, {NAMES[c]}", "Live"),
    # without a sign, or with another one
    "BBC_One_UK": lambda c, n, i: (f"{n} {CODES[c]}".replace(" ", "_"), "Live"),
    "bbc.one.uk": lambda c, n, i: (f"{n} {CODES[c]}".replace(" ", ".").lower(), "Live"),
    "UK BBC ONE": lambda c, n, i: (f"{CODES[c]} {n}".upper(), "Live"),
    "UK-BBC ONE": lambda c, n, i: (f"{CODES[c]}-{n}".upper(), "Live"),
    "UK_BBC_One": lambda c, n, i: (f"{CODES[c]}_{n}".replace(" ", "_"), "Live"),
    "UK/BBC One": lambda c, n, i: (f"{CODES[c]}/{n}", "Live"),
    "UNITED KINGDOM BBC ONE FHD": lambda c, n, i: (f"{NAMES[c]} {n} FHD".upper(), "Live"),
    "U.K.: BBC One": lambda c, n, i: (f"{'.'.join(CODES[c])}.: {n}", "Live"),
    "UK SPORTS | BBC One": lambda c, n, i: (f"{CODES[c]} {kind(i).upper()} | {n}", "Live"),
    "GBR - BBC One": lambda c, n, i: (f"{LONG_CODES[c]} - {n}", "Live"),
    # among other marks
    "4K-UK| BBC One": lambda c, n, i: (f"4K-{CODES[c]}| {n}", "Live"),
    "VIP UK: BBC One": lambda c, n, i: (f"VIP {CODES[c]}: {n}", "Live"),
    "|UK| FHD | BBC One": lambda c, n, i: (f"|{CODES[c]}| FHD | {n}", "Live"),
    "a flag": lambda c, n, i: (f"{flag(c)} {n}", "Live"),
    "a flag behind": lambda c, n, i: (f"{n} {flag(c)}", "Live"),
    "★ UK ★ BBC One": lambda c, n, i: (f"★ {CODES[c]} ★ {n}", "Live"),
    # numbers
    "101 BBC One": lambda c, n, i: (f"{i} {n}", f"{CODES[c]} | {kind(i)}"),
    "101. UK: BBC One": lambda c, n, i: (f"{i}. {CODES[c]}: {n}", "Live"),
    "[UK] 0101 - BBC One": lambda c, n, i: (f"[{CODES[c]}] {i:04} - {n}", "Live"),
    "BBC One (#101)": lambda c, n, i: (f"{n} (#{i})", f"{CODES[c]} | {kind(i)}"),
    # the picture, the stream and the provider
    "BBC OneHD": lambda c, n, i: (f"{CODES[c]}: {n}{'FHD' if n[-1].isdigit() else 'HD'}", "Live"),
    "BBC One 🅷🅳": lambda c, n, i: (f"{CODES[c]}: {n} 🅷🅳", "Live"),
    "BBC One Fᴴᴰ": lambda c, n, i: (f"{CODES[c]}: {n} Fᴴᴰ", "Live"),
    "BBC One (Backup 2)": lambda c, n, i: (f"{CODES[c]}: {n} (Backup {i % 3 + 1})", "Live"),
    "BBC One - FHD - 50fps - H265": lambda c, n, i: (f"{CODES[c]}: {n} - FHD - 50fps - H265", "Live"),
    "BBC One Zorro": lambda c, n, i: (f"{CODES[c]}: {n} Zorro", "Live"),
    "BBC One | best-iptv.net": lambda c, n, i: (f"{CODES[c]}: {n} | www.best-iptv.net", "Live"),
    "BBC One @BestIPTV": lambda c, n, i: (f"{CODES[c]}: {n} @BestIPTV", "Live"),
    "UK: BBC One | BBC One HD": lambda c, n, i: (f"{CODES[c]}: {n} | {n} HD", "Live"),
    "a sign that nobody sees": lambda c, n, i: (f"{CODES[c]}:\u200b {n}\u200e", "Live"),
    # folders
    "TV/UK/Sports": lambda c, n, i: (n, f"TV/{CODES[c]}/{kind(i)}"),
    "SPORTS UK": lambda c, n, i: (n, f"{kind(i).upper()} {CODES[c]}"),
    "Sports;UK": lambda c, n, i: (n, f"{kind(i)};{CODES[c]}"),
    "Royaume-Uni | Sports": lambda c, n, i: (n, f"{HERE[c]} | {kind(i)}"),
    "U K | Sports": lambda c, n, i: (n, f"{' '.join(CODES[c])} | {kind(i)}"),
    "GBR | Sports": lambda c, n, i: (n, f"{LONG_CODES[c]} | {kind(i)}"),
    "a flag as folder": lambda c, n, i: (n, f"{flag(c)} {kind(i)}"),
    "═══ UK ═══": lambda c, n, i: (n, f"═══ {CODES[c]} ═══"),
    "★ UNITED KINGDOM ★": lambda c, n, i: (n, f"★ {NAMES[c].upper()} ★"),
    "### UK VIP ###": lambda c, n, i: (n, f"### {CODES[c]} VIP ###"),
    "tvg-country": lambda c, n, i: (n, kind(i), CODES[c]),
    # words that only their capitals part
    "UK: BBCOneHD": lambda c, n, i: (f"{CODES[c]}: {glued(n)}HD", "Live"),
    "BBCOne in UK": lambda c, n, i: (glued(n), CODES[c]),
}


def with_headings(title):
    """The list with a title above each country's channels, and the same folders in every country."""
    rows, last = [], None
    for country, name, number in ROWS:
        if country != last:
            rows.append(Written(title(country), "Live"))
        rows.append(Written(name, kind(number)))
        last = country
    return rows


def read(channels, catalog=CATALOG):
    """[(the country that people see, the guide)] of each channel."""
    rows = list_habits.to_read([Written(*channel) for channel in channels], catalog)
    learned = profile.ListProfile(rows, catalog)
    countries = channel_countries.CountryReader(rows, learned)
    return [("".join(countries.country(*row)), next(iter(learned.candidates(learned.read(*row))), "")) for row in rows]


def names(*channels, folder="Live", catalog=CATALOG, among=()):
    """How these names are read in a list with those of ``among``."""
    return [name for name, _ in list_habits.to_read(
        [*(Written(name, folder) for name in channels), *(Written(*row) for row in among)], catalog)][:len(channels)]


class LayoutTests(unittest.TestCase):
    def test_every_layout_gives_the_same_guides_and_countries(self):
        expected = [(country.upper(), *ids([name], country)) for country, name, _ in ROWS]
        for layout, write in LAYOUTS.items():
            with self.subTest(layout=layout):
                self.assertEqual(expected, read(write(*row) for row in ROWS))

    def test_headings_above_the_channels(self):
        expected = [(country.upper(), *ids([name], country)) for country, name, _ in ROWS]
        for title in (lambda c: f"##### {NAMES[c].upper()} #####", lambda c: f"=== {HERE[c]} ===", lambda c: f"✦✦✦ {CODES[c]} ✦✦✦"):
            with self.subTest(title=title("gb")):
                self.assertEqual(expected, [found for channel, found in zip(with_headings(title), read(with_headings(title)))
                                            if channel.folder != "Live"])

    def test_a_list_with_a_single_channel(self):
        for name, folder in (("BBC One UK", ""), ("UK: BBC One", ""), ("UNITED KINGDOM BBC ONE", "Live"), ("BBC One HD", "TV/UK/Kids"),
                             ("\U0001f1ec\U0001f1e7 BBC One", ""), ("BBC One | GBR", ""), ("001. UK| BBC OneHD", "")):
            with self.subTest(name=name, folder=folder):
                self.assertEqual([("GB", "BBC.One.uk")], read([(name, folder)]))


class CountryTests(unittest.TestCase):
    """Where a word at one end of a name is a country, and where it isn't."""

    def test_a_code_that_is_also_an_american_state(self):
        catalog = profile.GuideCatalog.from_ids(("FOX.31.Denver.us", "HBO.us", "CNN.us", "Syfy.us", "TNT.us", "Caracol.co", "RCN.co"))
        among = [(name, "Live") for name in ("HBO", "CNN", "Syfy", "TNT", "RCN CO")]
        self.assertEqual(["FOX 31 Denver CO", "Colombia: Caracol"], names("FOX 31 Denver CO", "Caracol CO", catalog=catalog, among=among))

    def test_words_of_a_name(self):
        """In a list with "UK BBC One", too."""
        among = [(f"{CODES[country]} {name}", "Live") for country, name, _ in ROWS]
        for name in ("American Dad", "Made in Germany", "India Today", "French Connection"):
            with self.subTest(name=name):
                self.assertEqual([name], names(name, folder="24/7", among=among))

    def test_a_local_channel_of_a_network(self):
        """Its name has the country in it, for the first two also in a list that writes countries behind all names."""
        catalog = profile.GuideCatalog.from_ids((
            "CNN.pt", "CNN.Portugal.HD.pt", "AXN.pt", "AXN.PT.pt", "NDTV.in", "NDTV.India.in", "CNBC.id", "RCTI.id", "Euronews.bg",
            "BTV.bg", "CNA.sg",
            *ids(("RTP 1", "SIC", "TVI", "Hollywood", "Sport TV 1"), "pt")))
        for behind, name, read_as in (
                (" Portugal", "CNN Portugal", "Portugal: CNN Portugal"), (" PT", "AXN PT", "Portugal: AXN"),
                (" Portugal", "NDTV India", "India: NDTV India"),
                ("", "CNBC Indonesia", "CNBC Indonesia"), ("", "Euronews Bulgaria", "Bulgaria: Euronews"),
                ("", "CNA (Singapore)", "Singapore: CNA")):
            among = [(f"{known}{behind}", "Live") for known in ("RTP 1", "SIC", "TVI", "Hollywood")]
            with self.subTest(name=name):
                self.assertEqual([read_as], names(name, catalog=catalog, among=among))

    def test_a_country_inside_a_word(self):
        catalog = profile.GuideCatalog.from_ids(("Le.Figaro.TV.fr", "TF1.fr", "M6.fr", "France.2.fr", "Arte.fr", "W9.fr"))
        among = [(f"{name} France", "Live") for name in ("TF1", "M6", "Arte", "W9")]
        for name in ("Le Figaro TV Ile-de-France", "ICI Radio-Canada"):
            with self.subTest(name=name):
                self.assertEqual([name], names(name, catalog=catalog, among=among))

    def test_a_name_that_ends_with_its_country(self):
        """Each of these has a listing under its whole name."""
        catalog = profile.GuideCatalog.from_ids(("Comedy.Central.Austria.at", "Comedy.Central.de", "BBC.One.Scotland.uk", "BBC.One.uk"))
        for name in ("AT: Comedy Central Austria", "UK: BBC One (Scotland)"):
            with self.subTest(name=name):
                self.assertEqual([name], names(name, catalog=catalog))

    def test_a_country_in_the_name_of_a_channel_elsewhere(self):
        """Canada has an MTV India, and the Arab countries a beIN Sports 1 France (``config/channel_names.csv``)."""
        catalog = profile.GuideCatalog.from_ids((
            "MTV.India.ca", "MTV.in", "beIN.Sports.1.fr", "beIN.Sports.3.fr", "beIN.Sports.1.French.ae", "Canal+.Sport.fr"))
        for name, folder in (("CARIB | MTV INDIA", "CARIBBEAN"), ("8K | BEIN SPORTS 1 FRANCE", "AR | BEIN"), ("8K | BEIN SPORTS 3 FRANCE", "AR | BEIN")):
            with self.subTest(name=name):
                self.assertEqual([name], names(name, folder=folder, catalog=catalog))

    def test_a_code_that_the_next_steps_learn(self):
        """In this list "MY" behind "IN-" is Malayalam, and they see that it isn't Malaysia."""
        indian = ("Asianet", "Surya TV", "Mazhavil Manorama", "Flowers TV", "Kairali TV", "Amrita TV", "Media One", "Kaumudy TV")
        malaysian = ("TV3", "TV9", "8TV", "NTV7", "Astro Ria", "Astro Awani", "Astro Prima", "Astro Oasis", "Astro Ceria", "Astro Citra")
        catalog = profile.GuideCatalog.from_ids((*ids(indian, "in"), *ids(malaysian, "my")))
        among = [*((f"IN-MY | {name}", "Malayalam") for name in indian), *((f"MY | {name}", "Malaysia") for name in malaysian)]
        self.assertEqual(["IN-MY | Bigg Boss 24x7"], names("IN-MY | Bigg Boss 24x7", folder="Malayalam", catalog=catalog, among=among))

    def test_a_second_country_that_the_next_steps_see(self):
        """Theirs is right: this channel is Germany's, and the American one has another guide."""
        american = ("ABC News Live", "CBS Sports HQ", "Court TV", "Crackle", "Dabl", "Game Show Central", "Buzzr", "Stadium")
        catalog = profile.GuideCatalog.from_ids((*ids(american, "us"), *ids(("Tennis Channel",), "us"), *ids(("DF1", "Anixe"), "de")))
        among = [(f"US {name}", "US | Entertainment") for name in american]
        self.assertEqual(["US Tennis Channel (Deu) (Rakuten)"],
                         names("US Tennis Channel (Deu) (Rakuten)", folder="US | Entertainment", catalog=catalog, among=among))

    def test_a_code_that_is_short_for_a_word(self):
        catalog = profile.GuideCatalog.from_ids((*ids(("Teletica", "Repretel 6", "Canal 8"), "cr"), *ids(("Star 4K", "Willow"), "us")))
        self.assertEqual(["Costa Rica: Teletica", "CRI: Star 4K"], [name for name, _ in list_habits.to_read([
            Written("CRI: Teletica", "LATINO"), Written("CRI: Star 4K", "LIVE | CRICKET"), Written("CRI: Repretel 6", "LATINO"),
            Written("CRI: Canal 8", "LATINO")], catalog)][:2])

    def test_a_folder_code_with_two_meanings(self):
        """"AR" is Arabic in most lists, and Argentina in others."""
        arab, argentine = ("MBC 1", "MBC 2", "MBC 3", "Rotana Cinema"), ("El Trece", "Telefe", "TyC Sports", "America TV")
        catalog = profile.GuideCatalog.from_ids((*ids(arab, "ae"), *ids((*argentine, "MBC 1"), "ar")))
        for channels, folder in ((argentine, "Argentina | General"), (arab, "AR | General")):
            with self.subTest(channels=channels):
                self.assertEqual({folder}, {found for _, found in list_habits.to_read(
                    [Written(name, "AR | General") for name in channels], catalog)})

    def test_names_that_the_next_steps_read_by_themselves(self):
        """They would learn less from a list of which only some names were changed."""
        rows = [Written(f"{CODES[country]} {name}".upper(), "Live") for country, name, _ in ROWS if country != "cy"]
        self.assertEqual([(row.name, row.folder) for row in rows], list_habits.to_read(rows, CATALOG))

    def test_a_label_at_both_ends(self):
        """"EX-YU" is no country, and only the name as written leads to the guide."""
        catalog = profile.GuideCatalog.from_ids((*ids(("Arena Sport 4", "Nova TV", "HRT 1"), "hr"), *ids(("Arena Sport 4", "RTS 1"), "rs")))
        rows = [Written("EX-YU: ARENA SPORT 4 | HR", "EUROPE"), Written("EX-YU: NOVA TV | HR", "EUROPE"), Written("EX-YU: RTS 1 | RS", "EUROPE")]
        self.assertEqual([("HR", "Arena.Sport.4.hr"), ("HR", "Nova.TV.hr"), ("RS", "RTS.1.rs")], read(rows, catalog))


class NameTests(unittest.TestCase):
    """What goes from a name, and what stays."""

    def test_what_describes_the_stream(self):
        for written, read_as in (
                ("UK: Dave (Backup)", "UK: Dave"), ("UK: Dave [Server 2] [50fps]", "UK: Dave"), ("UK: Dave (FHD) (HEVC)", "UK: Dave FHD"),
                ("UK: Dave - 1080p - H265", "UK: Dave 1080P"), ("UK FHD: Dave", "UK: Dave FHD"), ("UK: Dave (7 days)", "UK: Dave"),
                # names and parts of names
                ("Pink: Premium", "Pink: Premium"), ("MC | Alternative", "MC | Alternative"), ("UK: Dave (-1HR)", "UK: Dave (-1HR)"),
                ("UK: ITV 2 (Granada)", "UK: ITV 2 (Granada)"), ("FHD", "FHD")):
            with self.subTest(written=written):
                self.assertEqual([read_as], names(written))

    def test_glued_quality(self):
        for written, read_as in (
                ("BBC OneHD", "BBC One HD"), ("Kanal DHD", "Kanal D HD"), ("ZDFHD", "ZDF HD"), ("Canal2HD", "Canal2 HD"),
                ("Channel 4HD", "Channel 4 HD"), ("MBC 34K", "MBC 3 4K"), ("SHOW TVFHD", "SHOW TV FHD"), ("bbc onehd", "bbc one hd"),
                ("Switchd", "Switchd"), ("KRHD", "KRHD"), ("KNSD", "KNSD"), ("UHD", "UHD"), ("101HD Movies", "101HD Movies")):
            with self.subTest(written=written):
                self.assertEqual(read_as, list_habits.clean(written))

    def test_names_without_spaces(self):
        names_of_a_list = ["TNTSport2 HD", "FOX49OsageBeach 4K", "KykNETKie", "beINSports1", "ČeskáTelevize1", "Horse&CountryTV", "TF1", "LBCTV"]
        self.assertEqual(
            ["TNT Sport 2 HD", "FOX 49 Osage Beach 4K", "Kyk NET Kie", "beIN Sports 1", "Česká Televize 1", "Horse&Country TV", "TF 1", "LBCTV"],
            list_habits._with_words_apart(names_of_a_list))
        for others in (["BBC One", "ITV 2", "SkyNews", "ESPN2"], ["CNN", "HBO", "ESPN2"]):
            with self.subTest(others=others):
                self.assertEqual(others, list_habits._with_words_apart(others))

    def test_a_folder_for_adults_stays_one(self):
        """Whatever else is read in it, because the app hides its channels."""
        for name, folder in (("Dave", "XXX"), ("Dave", "18+ | UK"), ("Dave", "Yetişkin | Türkiye"), ("Dave", "TV/UK/Adults"), ("Dave", "★ XXX ★"),
                             ("Dave", "Взрослые"), ("Dave", "FSK 18"), ("Dave", "🔞"), ("Dave", "A D U L T"), ("Dave", "🅰🅳🆄🅻🆃"),
                             ("Dave", "ᴀᴅᴜʟᴛ"), ("🔞 Dave", "UK"), ("Dave (XXX)", "UK")):
            with self.subTest(name=name, folder=folder):
                read_as, found = list_habits.to_read([Written(name, folder)], CATALOG)[0]
                self.assertTrue(adult_channels.says_adult(found) or adult_channels.says_adult(read_as), (read_as, found))

    def test_text_that_was_read_in_a_wrong_encoding(self):
        for name, page in (("Первый канал", "cp1251"), ("Ελλάδα", "cp1253"), ("Türkiye", "cp1254")):
            with self.subTest(name=name):
                self.assertEqual(name, list_habits.clean(name.encode().decode(page)))

    def test_games_stay_as_they_are(self):
        """Later steps read their numbers and hours."""
        for name in ("US (MLS 001) | Nashville vs. Miami (2025-10-18 17:55:00)", "33. Sports | No Event",
                     "NBA 01: Lakers vs Celtics @ 7:00 PM EST"):
            with self.subTest(name=name):
                self.assertEqual([name], names(name, folder="LIVE | Events"))

    def test_numbers_that_belong_to_the_name(self):
        among = [("3 Sat", "Live"), ("13 Ulica", "Live"), ("24 Horas", "Live"), ("7 Maravillas", "Live")]
        self.assertEqual([name for name, _ in among], names(*(name for name, _ in among)))


class RestOfTheNameTests(unittest.TestCase):
    """Folders that have the rest of their channels' names."""

    CATALOG = profile.GuideCatalog.from_ids((
        *(f"{network}{city}.au" for city in ("Sydney", "Melbourne", "Perth") for network in ("7", "9", "10", "ABC")),
        "7mateSydney.au", "7mateMelbourne.au", "ABCHobart.au", "Nine.Gold.au",
        *ids(("Sky Sports Main Event", "Sky Sports Golf", "Sky Sports Cricket", "Sky Sports News", "Sky News", "Dave", "Sky Arts",
              "MTV Hits", "MTV"), "gb"), *ids(("NPO 1", "NPO 2", "NPO 3", "RTL 4", "RTL 5"), "nl"), *ids(("Trace Hits",), "fr"), *ids(("NRJ Hits",), "be")))
    CITIES = [(name, city) for city in ("Sydney", "Melbourne", "Perth") for name in ("Seven", "Channel 9", "10 HD", "ABC TV", "7mate", "2SER")]

    def names(self, *channels, folder, among=()):
        return names(*channels, folder=folder, catalog=self.CATALOG, among=among)

    def test_a_folder_named_after_a_city(self):
        found = dict(zip(self.CITIES, read(self.CITIES, self.CATALOG)))
        for city in ("Sydney", "Melbourne", "Perth"):
            for name, listed in (("Seven", "7"), ("Channel 9", "9"), ("10 HD", "10"), ("ABC TV", "ABC")):
                with self.subTest(city=city, name=name):
                    self.assertEqual(("AU", f"{listed}{city}.au"), found[name, city])
        self.assertEqual(("AU", "7mateMelbourne.au"), found["7mate", "Melbourne"])
        self.assertEqual(("AU", ""), found["7mate", "Perth"])  # not Sydney's, which is three hours ahead
        self.assertEqual(("AU", ""), found["2SER", "Sydney"])
        self.assertEqual(["Seven Sydney", "10 Sydney HD", "2SER"], self.names("Seven", "10 HD", "2SER", folder="AU | Sydney", among=self.CITIES))

    def test_one_known_name_is_enough_where_other_folders_are_cities(self):
        self.assertEqual(["ABC TV Hobart", "7HOFM"], self.names("ABC TV", "7HOFM", folder="Hobart", among=self.CITIES))
        self.assertEqual(["ABC TV", "7HOFM"], self.names("ABC TV", "7HOFM", folder="Hobart"))

    def test_a_folder_with_the_first_words_of_the_names(self):
        for folder in ("UK | Sky Sports", "SKY SPORTS UK", "Sky Sports HD | UK"):
            with self.subTest(folder=folder):
                self.assertEqual(["sky sports main event", "sky sports golf hd", "sky sports cricket", "sky sports news", "dave"], [
                    name.casefold() for name in self.names("Main Event", "Golf HD", "Cricket", "Sky Sports News", "Dave", folder=folder)])

    def test_numbers(self):
        self.assertEqual(["NPO 1", "NPO 2 HD"], self.names("1", "2 HD", folder="NL | NPO"))
        self.assertEqual(["RTL 4", "RTL 5", "RTL 7"], self.names("4", "5", "7", folder="NL | RTL Channels"))

    def test_an_american_city(self):
        self.assertEqual(["ABC NEW YORK", "NBC 4 NEW YORK HD", "FOX NEW YORK", "Dave"], self.names(
            "ABC", "NBC 4 HD", "FOX", "Dave", folder="US | NEW YORK LOCALS"))

    def test_folders_that_say_what_their_channels_show(self):
        for folder, channels in (
                ("UK | Sports", ("Sky", "Dave", "News")), ("UK | News", ("Sky", "Sky Sports", "MTV")), ("UK", ("1", "2", "3")),
                ("Hits", ("MTV", "Trace", "NRJ")),  # of three countries, so no city
                ("UK | Sky", ("Sky News", "Sky Arts", "Sky Sports Golf", "News", "Dave"))):
            with self.subTest(folder=folder):
                self.assertEqual([*channels], self.names(*channels, folder=folder))


if __name__ == "__main__":
    unittest.main()
