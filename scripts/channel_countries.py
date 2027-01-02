"""Which country a channel belongs to, read the way its list writes it.

A short code means what the list uses it for: ``IS -`` is Israel in a folder
called ISRAEL, ``|SA|`` in front of Haiti, Suriname and the Latin channels is
no country at all, and ``AZ -`` in AZAM NETWORK stands for Azam. The app shows
the result behind channels of one name ("Discovery · UK") and the logo search
looks a name up in that country. A country nobody can be sure of stays open.
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from typing import Iterable, Mapping, Sequence

try:
    from . import provider_list_profile as profile
    from .channel_metadata_enrichment import COUNTRY_REGIONS
except ImportError:  # run as a script
    import provider_list_profile as profile
    from channel_metadata_enrichment import COUNTRY_REGIONS

# English names and the countries' own, for folders such as "|EU| ISRAEL".
NAMES: Mapping[str, str] = {
    "AE": "emirates,uae", "AF": "afghanistan", "AL": "albania,shqiperi", "AM": "armenia", "AO": "angola",
    "AR": "argentina", "AT": "austria,osterreich", "AU": "australia", "AZ": "azerbaijan", "BA": "bosnia,bosna",
    "BB": "barbados", "BD": "bangladesh", "BE": "belgium,belgie,belgique", "BF": "burkina", "BG": "bulgaria",
    "BH": "bahrain", "BJ": "benin", "BO": "bolivia", "BR": "brazil,brasil", "BW": "botswana", "BY": "belarus",
    "CA": "canada", "CD": "congo", "CH": "switzerland,swiss,suisse,schweiz", "CI": "ivory coast,cote d ivoire",
    "CL": "chile", "CM": "cameroon,cameroun", "CN": "china", "CO": "colombia", "CR": "costa rica", "CU": "cuba",
    "CV": "cape verde,cabo verde", "CY": "cyprus", "CZ": "czechia,czech republic,czech,cesko,ceska", "DE": "germany,deutschland",
    "DK": "denmark,danmark", "DO": "dominican republic,dominicana", "DZ": "algeria,algerie", "EC": "ecuador",
    "EE": "estonia,eesti", "EG": "egypt", "ER": "eritrea", "ES": "spain,espana", "ET": "ethiopia", "FI": "finland,suomi",
    "FR": "france", "GA": "gabon", "GB": "united kingdom,england,britain", "GE": "georgia", "GH": "ghana",
    "GN": "guinea,guinee", "GR": "greece,hellas", "GT": "guatemala", "GY": "guyana", "HK": "hong kong",
    "HN": "honduras", "HR": "croatia,hrvatska", "HT": "haiti", "HU": "hungary,magyar", "ID": "indonesia",
    "IE": "ireland", "IL": "israel", "IN": "india,bharat", "IQ": "iraq", "IR": "iran", "IS": "iceland",
    "IT": "italy,italia", "JM": "jamaica", "JO": "jordan", "JP": "japan", "KE": "kenya", "KH": "cambodia",
    "KR": "korea", "KW": "kuwait", "KZ": "kazakhstan", "LA": "laos", "LB": "lebanon", "LK": "sri lanka",
    "LT": "lithuania,lietuva", "LU": "luxembourg,luxemburg", "LV": "latvia,latvija", "LY": "libya",
    "MA": "morocco,maroc", "MD": "moldova", "ME": "montenegro", "MG": "madagascar", "MK": "macedonia", "ML": "mali",
    "MM": "myanmar,burma", "MN": "mongolia", "MR": "mauritania", "MT": "malta", "MU": "mauritius", "MW": "malawi",
    "MX": "mexico", "MY": "malaysia", "MZ": "mozambique", "NA": "namibia", "NG": "nigeria", "NI": "nicaragua",
    "NL": "netherlands,nederland,holland", "NO": "norway,norge", "NP": "nepal", "NZ": "new zealand", "OM": "oman",
    "PA": "panama", "PE": "peru", "PH": "philippines", "PK": "pakistan", "PL": "poland,polska", "PR": "puerto rico",
    "PS": "palestine", "PT": "portugal", "PY": "paraguay", "QA": "qatar", "RO": "romania", "RS": "serbia,srbija",
    "RU": "russia", "RW": "rwanda", "SA": "saudi arabia,saudi", "SD": "sudan", "SE": "sweden,sverige",
    "SG": "singapore", "SI": "slovenia,slovenija", "SK": "slovakia,slovensko", "SN": "senegal", "SO": "somalia",
    "SR": "suriname", "SV": "el salvador", "SY": "syria", "TG": "togo", "TH": "thailand", "TN": "tunisia,tunisie",
    "TR": "turkey,turkiye", "TT": "trinidad", "TW": "taiwan", "TZ": "tanzania", "UA": "ukraine,ukraina",
    "UG": "uganda", "US": "usa,united states", "UY": "uruguay", "UZ": "uzbekistan", "VE": "venezuela",
    "VN": "vietnam", "XK": "kosovo", "YE": "yemen", "ZA": "south africa", "ZM": "zambia", "ZW": "zimbabwe",
}
# Countries with few channels, by their names alone. Their codes mostly stand for something else: "TM" is Tamil, "TL" Telugu.
_RARE_NAMES: Mapping[str, str] = {
    "AD": "andorra", "AG": "antigua", "BI": "burundi", "BN": "brunei", "BS": "bahamas", "BT": "bhutan", "BZ": "belize",
    "CF": "central african republic", "DJ": "djibouti", "DM": "dominica", "FJ": "fiji", "GD": "grenada", "GM": "gambia",
    "GQ": "equatorial guinea", "GW": "guinea bissau", "KG": "kyrgyzstan", "KM": "comoros", "KN": "st kitts,saint kitts",
    "LC": "st lucia,saint lucia", "LI": "liechtenstein", "LR": "liberia", "LS": "lesotho", "MC": "monaco", "MO": "macau,macao",
    "MV": "maldives", "NE": "niger", "PG": "papua new guinea", "SC": "seychelles", "SL": "sierra leone", "SM": "san marino",
    "SS": "south sudan", "ST": "sao tome", "SZ": "eswatini,swaziland", "TD": "chad", "TJ": "tajikistan",
    "TL": "timor leste,east timor", "TM": "turkmenistan", "VC": "st vincent,saint vincent",
}
_BY_NAME = {name: code for table in (NAMES, _RARE_NAMES) for code, names in table.items() for name in names.split(",")}
ARAB = frozenset("AE BH DZ EG IQ JO KW LB LY MA MR OM PS QA SA SD SY TN YE".split())
CODES = {
    **{code.casefold(): code for code in NAMES},
    "uk": "GB", "usa": "US", "can": "CA", "aus": "AU", "ger": "DE", "deu": "DE", "fra": "FR", "ita": "IT", "esp": "ES",
    "por": "PT", "prt": "PT", "nld": "NL", "ned": "NL", "swe": "SE", "nor": "NO", "den": "DK", "dnk": "DK", "fin": "FI",
    "pol": "PL", "rom": "RO", "rou": "RO", "bul": "BG", "bgr": "BG", "hun": "HU", "gre": "GR", "grc": "GR", "tur": "TR",
    "alb": "AL", "srb": "RS", "hrv": "HR", "cro": "HR", "bih": "BA", "rus": "RU", "ukr": "UA", "isr": "IL", "irn": "IR",
    "irq": "IQ", "pak": "PK", "ind": "IN", "npl": "NP", "bgd": "BD", "phl": "PH", "phi": "PH", "ksa": "SA", "bra": "BR",
    "mex": "MX", "arg": "AR", "col": "CO", "chl": "CL", "som": "SO", "sen": "SN", "nga": "NG", "mkd": "MK",
}
# These also stand for a language, a continent or a kind of radio: Arabic, Africa, AM.
_DOUBTFUL = frozenset("ar af sv la am na my ml pa mt tg mr et".split())
# What a channel speaks doesn't tell where it is from: "PB: PRIME ASIA TV - CANADA".
SPOKEN = frozenset(
    "en eng english hi hin hindi pb pjb pun punjabi ta tam tamil te tel telugu mal malayalam kan kannada mar marathi "
    "guj gujarati ben bgl bengali bangla ur urd urdu arabic".split())


# Words of nearly every list's folders: "MY | General", "LT | Live TV".
_KINDS = frozenset(
    "live tv channel channels general entertainment sport sports movie movies cinema film films series kids music news "
    "documentary documentaries religion religious lifestyle culture education other others vip premium".split())
_CODE_AND_MARK = re.compile(r"\W*([A-Z]{2,3}) *[(\[]([^)\]]+)[)\]] *\w")  # "RU (TO) Gulli Girl"


def is_country(name: str) -> bool:
    """Whether these small letters without accents are a country's name or code: "south africa", "usa"."""
    return name in _BY_NAME or name in CODES


def code_of(name: str) -> str:
    """"south africa" and "za" are "ZA"."""
    return _BY_NAME.get(name) or CODES.get(name, "")


def _iso(market: str) -> str:
    return "GB" if market == "uk" else market.upper()


def _in_order(code: str, word: str) -> bool:
    letters = iter(word)
    return word[:1] == code[:1] and all(letter in letters for letter in code)


def _short_for(code: str, country: str) -> bool:
    """"IS" for Israel, "CR" for Croatia."""
    return any(_in_order(code, name) for name in NAMES.get(country, "").split(","))


def _writes(word: str, country: str) -> bool:
    """"TUNISA" and "AZERBAYCAN" are misspelled countries, not words of their own."""
    return any(word.startswith(name) or SequenceMatcher(None, word, name).ratio() >= 0.8
               for name in NAMES.get(country, "").split(",") if name)


def _countries_in(words: Sequence[str]) -> set[str]:
    """The countries with these names, the longest first: "papua new guinea" isn't Guinea."""
    found, at = set(), 0
    while at < len(words):
        size = next((size for size in (3, 2, 1) if " ".join(words[at:at + size]) in _BY_NAME and at + size <= len(words)), 0)
        if size:
            found.add(_BY_NAME[" ".join(words[at:at + size])])
        at += size or 1
    return found


class _Folder:
    """What a category says: "|EU| ISRAEL", "PK | News"."""

    def __init__(self, category: str) -> None:
        self.key = profile.label_key(category)
        self.parts = [profile.label_key(part) for part in profile.split_name(category).parts]
        found = {code for part in self.parts for code in _countries_in(part.split())}
        self.words = frozenset(profile._words(category))
        self.countries = found
        self.country = next(iter(found)) if len(found) == 1 else ""

    def spells_out(self, label: str) -> bool:
        """"AZ" is AZAM NETWORK, "DM" DRAMA PLAY and "SV" SHAHID VIP. "DO" is DOCUMENTARY, but "GR" isn't GENERAL."""
        for part in self.parts:
            words = [] if part == label else part.split()
            if any(_writes(word, CODES.get(label, "")) for word in words):
                return False
            if not _KINDS.issuperset(words) and "".join(word[0] for word in words).startswith(label) or any(
                    len(word) > 3 and (word.startswith(label) if word in _KINDS else _in_order(label, word))
                    and not any(word.startswith(name) for name in _BY_NAME) for word in words):
                return True
        return False


class CountryReader:
    """The countries of one list's channels."""

    def __init__(self, rows: Iterable[tuple[str, str]], reader: profile.ListProfile) -> None:
        rows = list(rows)
        self._reader = reader
        self._folders = {category: _Folder(category) for category in {category for _, category in rows}}
        named: dict[str, set[str]] = defaultdict(set)
        for folder in self._folders.values():
            if len(folder.parts) > 1 and folder.country:
                named[folder.parts[0]].add(folder.country)
        # "|SA| HAITI", "|SA| SURINAME": a part of the world.
        self._areas = frozenset(code for code, countries in named.items() if len(countries) > 1)
        # "IN (TO)", "PT (TO)", "AR (TO)": who sells the channel. A few names such as "IR: MY TV" make no mark.
        self._marks: frozenset[str] = frozenset()
        behind: dict[str, Counter[str]] = defaultdict(Counter)
        ahead: dict[str, set[str]] = defaultdict(set)
        alone: Counter[str] = Counter()
        for name in {name for name, _ in rows}:
            front, _tail, marks, _words = self._labels(name)
            for before, label in zip(("", *front, *marks), (*front, *marks)):
                if before not in CODES:
                    alone[label] += 1
                    continue
                behind[label][before] += 1
                if label in CODES:
                    ahead[before].add(label)
        self._marks = frozenset(label for label, countries in behind.items()
                                if len(countries) > 1 and 3 * sum(countries.values()) >= alone[label])
        # "MK: RS - ", "MK: HR - ": Macedonia sells the channels of its neighbours.
        self._sellers = frozenset(label for label, countries in ahead.items() if len(countries) > 1)

    def _labels(self, name: str) -> tuple[list[str], list[str], list[str], list[str]]:
        """(labels in front, countries behind, other marks in brackets, the channel's words)."""
        front, tail, words, notes, *_ = self._reader._apart(profile.split_name(name))
        front, tail, notes = ([profile.label_key(label) for label in labels] for labels in (front, tail, notes))
        if not front and (found := _CODE_AND_MARK.match(name)):  # a code too rare in this list to be learned
            code, mark = found.group(1).casefold(), profile.label_key(found.group(2))
            if code in CODES and mark in self._marks:
                return [code], tail, [mark], words
        return front, tail, notes, words

    def _proof(self, evidence: profile.LabelEvidence | None, country: str) -> bool | None:
        """Whether the names behind a label are channels of that country; None when they don't tell."""
        mine = "uk" if country == "GB" else country.casefold()
        found = evidence.exclusives if evidence else {}
        total = sum(found.values())
        if found.get(mine, 0) >= 2 and 2 * sum(found[market] for market in found if profile._close(market, mine)) >= total:
            return True
        # Channels of a country without listings are never found under it.
        return False if total >= 4 and self._reader.catalog.sizes.get(mine, 0) >= 40 else None

    def _meaning(self, label: str, folder: _Folder, *, behind: bool = False) -> tuple[str, str]:
        """(the one country the list means by a label, else "area", "none" or "" where it doesn't tell)."""
        if label in SPOKEN or "+" in label:
            return "", "area" if label == "arabic" else ""
        if label in _BY_NAME:
            return _BY_NAME[label], ""
        code = CODES.get(label, "")
        proof = self._proof(self._reader.pairs.get((label, folder.key)), code) if code else None
        if folder.country and not proof and (code == folder.country or _short_for(label, folder.country)):
            return folder.country, ""
        if code and proof is None:
            proof = self._proof(self._reader.labels.get(label), code)
        found = self._reader._label_markets((label,), folder.key)[0]
        if proof or not behind and code in ARAB and found == ("ae",):  # listings know one market for all of them
            return code, ""
        if found == ("ae",) or len(found) > 1:
            return "", "area"
        market = _iso(found[0]) if found else ""
        if market and market != code and any(
                CODES.get(word) == market or _short_for(word, market) for word in label.split()):
            return market, ""
        if label in self._areas or label in self._marks or not behind and folder.spells_out(label):
            return "", "none"
        return ("" if behind or label in _DOUBTFUL else code), ""

    def _said(self, front: Sequence[str], tail: Sequence[str], folder: _Folder) -> tuple[str, bool, set[str]]:
        """(the country the labels name, whether one names an area, codes that are no country here)."""
        said: dict[str, str] = {}
        area = False
        misread = set()
        for label, behind in (*((label, False) for label in front), *((label, True) for label in tail)):
            country, other = self._meaning(label, folder, behind=behind)
            if country:
                said.setdefault(label, country)
            area = area or other == "area" and not behind
            if other == "none":
                misread.add(CODES.get(label, label.upper()))
        if len(said) > 1:
            for country in said.values():  # "CA (PH) GMA Life" in PHILIPPINES
                if country == folder.country or any(_writes(word, country) for word in folder.words):
                    return country, area, misread
            for seller in self._sellers.intersection(front[:1]):
                said.pop(seller, None)
        return next(iter(said.values()), ""), area, misread

    def country(self, name: str, category: str, known: Sequence[str] = ()) -> tuple[str, ...]:
        """The channel's country; ``known`` is what its guide or a public list says."""
        folder = self._folders.get(category) or _Folder(category)
        front, tail, marks, words = self._labels(name)
        country, area, misread = self._said(front, tail, folder)
        if country or folder.country:
            return (country or folder.country,)
        reading = self._reader.read(name, category)
        market = _iso(reading.markets[0]) if len(reading.markets) == 1 else ""
        if reading.evidence == "label" and any(_short_for(label, market) for label in front):
            return (market,)  # "SW | TV6" in "INT | Scandinavia"
        resold = not self._marks.isdisjoint((*front, *marks))  # "(TO) Travel XP" is not from the "US" of its folder
        for label in folder.parts:
            country, other = ("", "none") if label in self._areas else self._meaning(label, folder)
            if other == "none" or resold and country:
                misread.add(CODES.get(label, label.upper()))
            elif country and not area:
                return (country,)
            area = area or other == "area"
        known = tuple(country for country in known if country not in misread)
        if len(known) != 1 or not area or known[0] in map(_BY_NAME.get, words):
            return known
        around = ARAB if reading.markets == ("ae",) else {COUNTRY_REGIONS.get(_iso(market)) for market in reading.markets}
        written = {CODES.get(word) for word in folder.words if word not in self._areas}  # "|AR| BEIN SPORTS (UK)"
        return known if {known[0], COUNTRY_REGIONS.get(known[0])} & {*around, *written} else ()
