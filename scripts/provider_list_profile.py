"""Read any provider's channel list in one pass, without knowing the provider.

Every provider labels channels its own way: ``TR: TRT 1``, ``┃TR┃ TRT 1 ᴴᴰ``,
``[Turkey] TRT 1``, ``TRT 1 (TR)``, or a private code such as ``TRK``. The same
code even means different things: ``MY`` is Malayalam on one server and Malaysia
on another, ``CH`` is Switzerland or "Christian". A fixed dictionary therefore
only fits the providers it was written for.

This module learns a list's own conventions from the list itself. It splits a
name into labels and the channel's own name, then asks the EPGShare catalog
which country's channels sit behind each label and each category. If 25 names
behind ``MLY`` exist only in the Indian catalog, ``MLY`` means India here.
Known country codes and names are used too, but lose to clear evidence that
this provider uses the code for something else.

A channel connects only to a guide with the same whole name in its own
country. The module is pure: no network, no Sheet, no clock. It proposes
candidates; callers must still prove that a schedule is current.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import NamedTuple

try:
    from . import (
        broadcaster_listing, cyrillic_names, greek_names, hebrew_names, named_language, shortened_names, station_names,
        worldwide_channels)
except ImportError:  # run as a script
    import broadcaster_listing
    import cyrillic_names
    import greek_names
    import hebrew_names
    import named_language
    import shortened_names
    import station_names
    import worldwide_channels

METHOD = "learned-list-same-country-whole-name"
# How many other countries' listings of a worldwide channel are worth loading.
_GUIDES_FROM_ABROAD = 6
POLICY_VERSION = 1

# --- Countries -------------------------------------------------------------
# Market -> codes, English names, native names and adjectives seen as labels.
# Codes that providers use for different countries are in _AMBIGUOUS_CODES.
_COUNTRY_WORDS: Mapping[str, str] = {
    "us": "us usa united-states america american",
    "uk": "uk gb gbr eng england britain british united-kingdom scotland wales",
    "ie": "ie irl ire ireland irish",
    "ca": "ca can canada canadian",
    "in": "in ind india indian bharat hindi punjabi tamil telugu malayalam kannada marathi gujarati bengali",
    "au": "au aus australia australian aussie",
    "nz": "nz nzl new-zealand",
    "de": "de ger deu germany german deutsch deutschland",
    "at": "at aut austria osterreich",
    "ch": "ch sui che switzerland swiss schweiz suisse",
    "fr": "fr fra france french francais francaise",
    "be": "be bel belgium belgie belgique",
    "nl": "nl ned nld netherlands nederland holland dutch",
    "lu": "lu lux luxembourg luxemburg",
    "es": "es esp spa spain espana spanish",
    "pt": "pt por prt portugal portuguese",
    "it": "it ita italy italia italian italiano",
    "mt": "mt mlt malta",
    "pl": "pl pol poland polska polish polski",
    "cz": "cz cze czech czechia czech-republic cesko ceska",
    "sk": "sk svk slovakia slovensko",
    "hu": "hu hun hungary hungarian magyar",
    "ro": "ro rom rou romania romanian",
    "bg": "bg bul bgr bulgaria bulgarian българия",
    "gr": "gr gre grc greece greek hellas ελλαδα",
    "cy": "cy cyp cyprus κυπρος κυπριακα",
    "tr": "tr tur trk turkey turk turkiye turkish",
    "al": "al alb albania albanian shqip shqiperi kosovo",
    "rs": "rs srb serbia srbija serbian",
    "hr": "hr hrv cro croatia hrvatska croatian",
    "ba": "ba bih bosnia bosna",
    "se": "se swe sweden sverige swedish svenska",
    "no": "no nor norway norge norwegian norsk",
    "dk": "dk dan dnk denmark danmark danish dansk",
    "fi": "fi fin finland suomi finnish",
    "ua": "ua ukr ukraine ukraina україна украина",
    "ru": "ru rus russia russian россия русский",
    "cis": "belarus belarusian беларусь kazakhstan kazakh казахстан moldova молдова",
    "lv": "lv lva latvia latvija",
    "lt": "lt ltu lith lithuania lietuva",
    "il": "il isr israel israeli hebrew ישראל",
    "is": "isl iceland icelandic",
    "ae": "ae uae emirates arab arabic arabia eg egypt sa ksa saudi qa qatar kw kuwait iq iraq "
          "sy syria lb lebanon jo jordan ma mor morocco dz algeria tn tunisia ly libya om oman "
          "bh bahrain ye yemen ps palestine العربية عربي",
    "br": "br bra brazil brasil brazilian",
    "mx": "mx mex mexico mexican",
    "ar": "arg argentina",
    "cl": "cl chl chile",
    "co": "co col colombia",
    "pe": "pe per peru",
    "ec": "ec ecu ecuador",
    "uy": "uy ury uruguay",
    "cr": "costa-rica",
    "pa": "pan panama",
    "sv": "sv slv el-salvador",
    "do": "rd dominican dominican-republic dominicana republica-dominicana r-dominicana",
    "jm": "jm jam jamaica",
    "bb": "barbados",
    "za": "za rsa south-africa",
    "ng": "ng nga nigeria",
    "ke": "ke ken kenya",
    "id": "id idn ina indo indonesia",
    "my": "my mys malaysia malaysian",
    "sg": "sg sgp singapore",
    "ph": "ph phl philippines pinoy filipino",
    "th": "th tha thailand thai",
    "vn": "vn vnm vietnam viet",
    "hk": "hk hkg hong-kong",
    "jp": "jp jpn japan japanese",
    "kr": "kr kor korea korean",
    "mn": "mn mng mongolia",
}
# Areas that span several catalog countries. The name must exist in only one.
_AREA_WORDS: Mapping[str, tuple[str, ...]] = {
    "exyu": ("rs", "hr", "ba"), "ex yu": ("rs", "hr", "ba"), "balkan": ("rs", "hr", "ba"),
    "scandinavia": ("se", "no", "dk", "fi"), "nordic": ("se", "no", "dk", "fi"),
    "dstv": ("za", "ng", "ke"),
    "latin": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    "latino": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    "lat": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    "latam": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    **dict.fromkeys(("caribbean", "carribean", "carribbean", "carib"), ("jm", "bb", "do")),
}
AMERICAS = frozenset({"us", "ca", *_AREA_WORDS["latin"], *_AREA_WORDS["carib"]})
_SPANISH_NETWORKS = frozenset({"telemundo", "univision", "unimas"})  # of the United States
# Languages as their speakers write them, where the table above has only the English word.
_OWN_SPELLING: Mapping[str, str] = {"portugues": "portuguese", "espanol": "spanish", "turkce": "turkish"}
# Words behind a channel's name that make it another edition: "COLORS EU", "Nickelodeon Português".
_ELSEWHERE = frozenset({
    *_AREA_WORDS, *_OWN_SPELLING, "eu", "na", "europe", "asia", "apac", "africa", "america", "usa", "int", "intl", "world", "global", "mena"})
# A country's own name behind a channel's: "Sat 1 Austria", "Nick Jr Polska".
_LANDS = frozenset(
    "austria osterreich deutschland germany polska poland romania france italia espana spain portugal "
    "sverige sweden norge norway danmark denmark suomi finland nederland belgium belgique turkiye turkey "
    "hrvatska croatia srbija serbia bosna bulgaria hungary magyar slovensko cesko cyprus canada brasil".split())
# Settled by learning, or else by the category the channel is in.
_AMBIGUOUS_CODES: Mapping[str, tuple[str, ...]] = {"ar": ("ae", "ar"), "sw": ("se", "ch")}
# Countries EPGShare has no feed for. A list's Pakistani channels may still
# turn out to be known elsewhere ("HUM EUROPE" in the UK feed), but only a name
# that exists nowhere else proves it; "Cartoon Network" there is another edition.
_NO_FEED_WORDS = frozenset(
    "pk pak pakistan pakistani ir iran iranian persian afg afghanistan afghan "
    "bd bangladesh lk lanka np nepal nepali kh cambodia cambodian khmer laos myanmar burma burmese "
    "mongolia mongolian mk mkd macedonia macedonian armenia armenian "
    "az azerbaijan georgia georgian kz ee estonia estonian somali somalia "
    "suriname uganda uga ghana gha tanzania tza ethiopia eth zambia zimbabwe rwanda malawi".split())
# Broadcasters of India and Pakistan send one edition to Britain and the rest of
# Europe, and Britain's feed lists it: "COLORS EU", "GEO TV EU", "PTC PUNJABI UK".
_FOR_EUROPE = frozenset({"eu", "europe", "uk"})
_NEAR_INDIA = frozenset("pk pak pakistan pakistani bd bangladesh lk lanka np nepal nepali".split())
_COUNTRIES_OF_A_BRAND = 12  # Zee TV is in ten feeds, the Discovery Channel in fifty
# EPGShare publishes the Arab world as one feed under two suffixes.
_MARKET_ALIASES = {"sa": "ae"}
# Ukraine's feed also lists its neighbours' channels and says behind the name
# whose they are: "Дом.кино.[RU].ua", "Беларусь.1.[CIS].ua". "[EU]" is what all
# of them receive from elsewhere, unless the name ends with the country it is
# made for ("TiJi.Россия"). "[UA-RU]" is Ukraine's own with Russian titles.
_FEED_EDITION = re.compile(r"\.?\[(ru|cis|eu)\]\.ua\Z", re.I)
_RECEIVED_FROM_ELSEWHERE, _WHERE_RECEIVED = "eu", frozenset({"ru", "cis", "ua"})
# A smaller market's catalog mostly repeats its neighbour's channels. While
# learning, a name both carry counts for the larger market only.
_NEIGHBOUR_OF: Mapping[str, tuple[str, ...]] = {
    "ie": ("uk",), "at": ("de",), "ch": ("de", "fr", "it"), "lu": ("de", "fr"), "be": ("fr", "nl"),
    "sk": ("cz",), "cy": ("gr",), "mt": ("it", "uk"), "ng": ("za",), "ke": ("za",),
    "ba": ("rs", "hr"), "sg": ("my",),
}
# Notes behind a name that state the language there, not another country:
# "CA Addik TV (FR)" is Canadian.
_LANGUAGE_NOTES: Mapping[str, frozenset[str]] = {
    "ca": frozenset("fr fre fra french francais en eng english".split()),
    "be": frozenset("fr fre fra french nl dutch".split()),
    "ch": frozenset("de ger deu german fr fre fra french it ita italian".split()),
    "us": frozenset("es esp spa spanish en eng english".split()),
    "in": frozenset("en eng english".split()),
}
# India's networks have a channel for each language. A list that sorts them by
# language leaves it out of the name: "IN-KN | Colors" is Colors Kannada.
_EDITIONS: Mapping[str, Mapping[str, tuple[str, ...]]] = {"in": {
    **{language: (language,) for language in "tamil telugu malayalam kannada marathi punjabi odia".split()},
    **dict.fromkeys(("gujarati", "gujrati"), ("gujarati", "gujarat")),
    **dict.fromkeys(("bangla", "bengali"), ("bangla", "bengali")),
    "oriya": ("odia",), "assamese": ("assam",),
}}
_INDIA = "in"
# Channels sold in both have one schedule: "US (IN) Star Plus" is Canada's too.
_NORTH_AMERICA = frozenset({"us", "ca"})
# The same broadcast is also listed next door; used only when the channel's
# own country has no guide of that name.
_SHARED_BROADCAST: Mapping[str, str] = {"uk": "ie", "ie": "uk"}

# --- Words -----------------------------------------------------------------
_HIGH_QUALITY = frozenset({"hd", "fhd", "uhd", "4k", "8k", "hdr", "1080p", "2160p", "720p", "1080i"})
_HEIGHTS = frozenset({"480", "576", "720", "1080", "2160"})  # behind the channel's number: "BEIN SPORTS 4 480"
_SPELLED_OUT = frozenset({("full", "hd"), ("full", "uhd"), ("ultra", "fhd")})  # but "V Sport Ultra HD" is a channel
_QUALITY = _HIGH_QUALITY | {
    "sd", "hevc", "h264", "h265", "x264", "x265", "raw", "lq", "hq", "50fps", "60fps", "fps", "576p", "480p",
}
# Bracketed or trailing notes that never change which channel it is.
_IGNORED_NOTES = _QUALITY | {
    "backup", "back up", "local", "multi", "multi sub", "multi audio", "vip", "east", "test", "new", "live", "tv",
    "alt", "main", "low", "source", "original", "orig", "dolby", "premium", "ott",
}
_GENERIC = frozenset({
    "tv", "live", "news", "sports", "sport", "movies", "movie", "music", "kids", "cinema", "family",
    "channel", "series", "drama", "comedy", "action", "documentary", "documentaries", "general",
    "entertainment", "religion", "religious", "radio", "local", "test", "event", "events", "world",
    "international", "premium", "hits", "film", "films", "national", "regional", "culture", "info",
    "adult", "adults", "classic", "classics", "english", "backup", "ppv", "one", "plus", "max", "extra",
})
GENERIC_WORDS = _GENERIC | {"canal", "kanal"}
_TOPICS = frozenset(
    "news sport sports movie movies film films cinema music kids series documentary documentaries drama comedy action".split())
_TV_WORDS = frozenset("tv тв channel kanal канал telekanal телеканал".split())
_GENERAL_CYRILLIC = frozenset("кино kino музыка muzyka muzika спорт новости novosti детский detskiy фильм сериал serial".split())
# Free streaming services: "PLUTO TV | MTV" is a loop of old shows, not the channel.
FREE_SERVICES = frozenset("rakuten tubi pluto plex roku xumo stirr distro freevee vizio".split())
_SUBTITLES = re.compile(r"(?:multi )?(?:subs?|subtitles?|subtitled)(?: [a-z]{2,3})*")  # "[SUB NO]", "[SUB FI - SE]"
_SMALL_LETTERS = "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ"
_SMALL_CAPS = str.maketrans(
    dict(zip(_SMALL_LETTERS, "ABCDEFGHIJKLMNOPRSTUVWYZ"))
    | {"ı": "i", "ł": "l", "Ł": "L", "ø": "o", "Ø": "O", "đ": "d", "Đ": "D", "ß": "ss", "æ": "ae",
       "Æ": "AE", "œ": "oe", "Œ": "OE", "ð": "d", "þ": "th", "’": "'", "`": "'", "–": "-", "—": "-"}
)
# "ƧKЧ ƧPӨЯT": letters of other alphabets drawn as Latin ones, in a word that has real Latin ones too.
_DISGUISED = str.maketrans("ƧƨЧӨөЯЄАВЕКМНОРСТУХІЈ", "SsYOoREABEKMHOPCTYXIJ")
_DISGUISED_WORD = re.compile(r"\b(?=\w*[A-Za-z])(?=\w*[ƧƨЧӨөЯЄ])\w+")
_HEADING = re.compile(r"\s*([#*=\-_~•●▬═━■★✦])\s*\1\s*\1")  # "##### SD - SUDAN #####"
_BALL = re.compile("(?<=[A-Za-z])[\u26bd\U0001f3c0](?=[A-Za-z])")  # "SP\u26bdRTS"
_BEIN_TECHNICAL = re.compile(r"_(?:digital_mono|\d+_bein\.com)\S*\Z", re.I)
_FLAG = re.compile("([\U0001f1e6-\U0001f1ff])([\U0001f1e6-\U0001f1ff])")
_BRACKET = re.compile(r"\(([^()]*)\)|\[([^\[\]]*)\]|\{([^{}]*)\}")
_QUALITY_PLUS = re.compile(r"\b(4k|u?hd|fhd)\+(?!\w)", re.I)  # "TV 2 Sport 1 HD+"
# Nothing but labels before a bracket: "(MX) (IZ) Canal 5", "CA (Asian) ARY News".
_CODE = rf"[A-Z][A-Z+]{{1,3}}|(?i:{'|'.join(word for word in _AREA_WORDS if len(word) > 3 and word.isalpha())})"
_OPENING = re.compile(rf"[\s\x00]*(?:\|[^|]*\|[\s\x00]*)*(?:(?:{_CODE})[\s\x00]*)?")
_CODE_PAIR = re.compile(r"^([A-Z]{2,3})-([A-Z]{2,3})(?=\s*\||\s+\S)")  # "CA-FR RDS 2"
_DOTTED = re.compile(r"^([a-z]{2,3})\.(?=[^\s.]{2,})", re.I)
_INDEX = re.compile(r"^\W*\d{1,4}\s*[.)#]\s+(?=\S)")
_SPACE_LABEL = re.compile(rf"^({_CODE})\s+(?=\S)")
_TIGHT_DASH = re.compile(r"^([A-Z]{2,4})-(?=[A-Z][A-Za-z0-9])")
_SUFFIX = re.compile(r"\.([a-z]{2})\d*\Z", re.I)
_ID_CODE = re.compile(r"^\[[^\]]{1,16}\]\.?")
# Free streaming channels stand in EPGShare's list under the service that shows
# them: "plex.tv.Real.Crime.plex", "[PK12].Dateline.PEACOCK". These services list
# America's edition, which is the same on all of them. Other countries' editions
# show other programmes.
_STREAMING_FEEDS: Mapping[str, str] = {"plex": "us", "peacock": "us", "distro": "us"}
_STREAMING_ID = re.compile(r"(?:plex\.tv\.)?(.+)\.(plex|peacock|distro)\Z", re.I)
# The two Arab services put the language of the titles in front: "EN:.Asharq.sa".
_ARAB_STREAMING_ID = re.compile(r"(?:en|ar):\.(.+)\.(?:ae|sa)\Z", re.I)
_LAST_NUMBER = re.compile(r"(?<=[^\W\d_])(?=\d+\Z)")
# "RU: Kids,Мульт HD": a genre in front of the name. "Miami, FL WSVN" has a state.
GENRE_FIRST = re.compile(r"^([A-Za-z]+), ?(?=\S)")
_STATE = re.compile(r"[A-Z]{2}\b")

# "\u00c3\u00a9": the bytes of an UTF-8 letter, read as Windows-1252 on the way here.
_SCRAMBLED = re.compile(r"[\u00c2-\u00f4][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc"
                        r"\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]{1,3}")

LEAD, NOTE = "lead", "note"


def _unscrambled(text: str) -> str:
    """"Ã©" as "é"; anything that isn't such a pair stays."""
    def letter(match: re.Match[str]) -> str:
        raw = bytearray()
        for char in match.group():
            try:
                raw += char.encode("cp1252")
            except UnicodeEncodeError:
                raw += char.encode("latin-1", "ignore")
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return match.group()
    return text if text.isascii() else _SCRAMBLED.sub(letter, text)


def undisguised(text: str) -> str:
    """"ƧKЧ ƧPӨЯT" as "SKY SPORT"; a Russian word stays, also with Latin letters in it ("POCCИЯ")."""
    def latin(word: re.Match[str]) -> str:
        drawn = word.group().translate(_DISGUISED)
        return word.group() if re.search("[\u0400-\u04ff]", drawn) else drawn

    return text if text.isascii() else _DISGUISED_WORD.sub(latin, text)


def _plain(value: object) -> str:
    """Undo styled letters and accents; turn flags into ordinary labels."""
    text = _BALL.sub("o", undisguised(_unscrambled(str(value or "")).translate(_SMALL_CAPS)))
    text = _FLAG.sub(
        lambda m: "|" + "".join(chr(ord(c) - 0x1F1E6 + 65) for c in m.groups()) + "|", text)
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c))


def _raised(char: str) -> bool:
    """A small raised letter or digit, one in a circle or a small capital: "ᴿᴬᵂ", "ˢᵃᵗ", "ⓧ", "ʜᴅ"."""
    drawn = unicodedata.decomposition(char)
    return char in _SMALL_LETTERS or drawn.startswith("<circle>") or (
        drawn.startswith("<super>") and unicodedata.category(char)[0] in "LN" and char not in "ªº")


def _without_raised_marks(text: str) -> str:
    """The name without the marks a list writes small: "NOVA SPORTS 5 ᴿᴬᵂ ˢᵃᵗ".

    They tell how a stream is made, never which channel it is. A name that is
    itself written that way stays, and so does what stands in front of it.
    """
    if text.isascii() or 2 * sum(map(_raised, text)) >= sum(char.isalnum() for char in text):
        return text
    kept: list[str] = []
    for token in text.split():
        bare = "".join(char for char in token if not _raised(char))
        own = sum(map(str.isalnum, bare))
        # A raised digit is a number like any other: "ZIGGO SPORT HD ²".
        if not kept or not any(_raised(char) and not char.isdigit() for char in token):
            kept.append(token)
        elif own > 1 or own and not kept[-1][-1].isdigit():  # "CNNᴴᴰ", "KANAL Dᴴᴰ", not "BEIN SPORTS 4 Gᵁᴴᴰ"
            kept.append(bare)
    return " ".join(kept)


def _words(text: str) -> list[str]:
    text = text.casefold().replace("&", " and ").replace("+", " plus ")
    text = re.sub(r"['\"]", "", text)
    text = re.sub(r"(?<=\d)(?=(?:[uf]?hd|sd)\b)", " ", text)  # "Nova Sport 4HD"
    text = re.sub(r"\b([hx])[ .]?(26[45])\b", r"\1\2", text)  # "''hevc h.265''"
    text = re.sub(r"\bbein ?sports?\b", "bein sports", text)  # one brand, written in four ways
    return re.findall(r"[^\W_]+", text)


def label_key(text: str) -> str:
    return " ".join(re.findall(r"[^\W_]+|\+", _plain(text).casefold()))


def _separator(char: str) -> bool:
    """A symbol that ends a label, as opposed to one used inside names."""
    if char in "|:=~#*<>^;•":
        return True
    return ord(char) > 0x7F and unicodedata.category(char)[0] in "SCPZ" and char not in "'°·"


@dataclass(frozen=True)
class ParsedName:
    parts: tuple[str, ...]                # text between separators, in order
    notes: tuple[str, ...]                # bracketed text after the first part
    opening: tuple[str, ...] = ()         # those with nothing but labels before them


def split_name(name: object) -> ParsedName:
    text = _plain(_without_raised_marks(_unscrambled(str(name or "")))).strip()
    if " " not in text:
        text = _DOTTED.sub(r"\1|", text)
        text = text.replace("_", " ") if "_" in text else text
    text = _INDEX.sub("", text, count=1)
    pair = _CODE_PAIR.match(text)
    codes = [known_markets(code.casefold()) for code in pair.groups()] if pair else []
    if pair and all(codes) and codes[0] != codes[1]:  # unlike "UK-GB News"
        text = f"{pair.group(1)} ({pair.group(2)}){text[pair.end():]}"
    notes: list[str] = []
    opening: list[str] = []

    def bracket(match: re.Match[str]) -> str:
        inner = next(value for value in match.groups() if value is not None).strip()
        if not _words(inner):
            return " "
        if not _words(text[:match.start()]):
            return "|" + inner + "|"  # a bracket that opens the name is a label
        if _OPENING.fullmatch(text[:match.start()]) and _words(_BRACKET.sub(" ", text[match.end():])):
            opening.append(inner)
        notes.append(inner)
        return " \x00 "

    previous = None
    while previous != text:
        previous = text
        text = _BRACKET.sub(bracket, text, count=1)
    text = "".join(
        "|" if _separator(c) and not (c == ":" and text[i - 1:i].isdigit() and text[i + 1:i + 2].isdigit())
        else c for i, c in enumerate(text)
    )
    text = re.sub(r"\s+-+\s+|\s+-+(?=\S)(?!-)|(?<=\S)-+\s+", "|", text)
    parts = []
    for part in text.split("|"):
        while part.lstrip().startswith("\x00"):
            part = part.lstrip()[1:]
        part = re.sub(r"\s+", " ", part.replace("\x00", " ")).strip(" .,-/_")
        if _words(part):
            parts.append(part)
    return ParsedName(tuple(parts), tuple(notes), tuple(opening))


def _name_words(text: str) -> tuple[str, ...]:
    """The channel's own words: picture quality dropped, west coast unified."""
    words = []
    said = _words(text)
    for word, following in zip(said, [*said[1:], ""]):
        if word in _QUALITY or word == "east" or (word, following) in _SPELLED_OUT:
            continue
        words.append("pacific" if word == "west" else word)
    return tuple(words[:-1] if _ends_in_height(words) else words)


def _once(text: str) -> str:
    """One of the two names in "Кинохит,Кинохит HD" and in "Матч! Премьер HD,МАТЧ! Прем", which is cut."""
    first, _, again = text.partition(",")
    name, other = ("".join(_name_words(part)) for part in (first, again))
    return first.strip() if other and name.startswith(other) else text


def _ends_in_height(words: Sequence[str]) -> bool:
    return len(words) > 2 and words[-1] in _HEIGHTS and words[-2][-1].isdigit()


def _one_channel(found: Mapping[tuple[str, ...], set[str]]) -> frozenset[str]:
    """The IDs of these names when they are one channel's: the same name, or it in both alphabets."""
    alphabets = {any(alphabet("".join(words)) for alphabet in (cyrillic_names.in_cyrillic, hebrew_names.in_hebrew))
                 for words in found}
    return frozenset().union(*found.values()) if len(alphabets) == len(found) else frozenset()


def _loose(words: Sequence[str]) -> str:
    """Second-chance identity: "TV" and singular/plural "sport" do not matter."""
    kept = [{"sport": "sports"}.get(word, word) for word in words if word not in {"tv", "channel", "the"}]
    return "".join(kept)


def _without_tv(words: Sequence[str]) -> tuple[str, ...]:
    """"КВН ТВ" as "КВН"; () when no name of its own is left ("Кино ТВ")."""
    kept = tuple(word for word in words if word not in _TV_WORDS)
    joined = "".join(kept)
    return kept if len(joined) >= 3 and joined not in _GENERAL_CYRILLIC and not _GENERIC.issuperset(kept) else ()


def _alphabetical(name: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted({"sports": "sport"}.get(word, word) for word in name if word not in _TV_WORDS))


def _usable_key(words: Sequence[str]) -> bool:
    compact = "".join(words)
    if len(compact) < 3 or not any(c.isalpha() for c in compact):
        return False
    return not all(word in _GENERIC or word.isdigit() for word in words)


def _initials(words: Sequence[str]) -> str:
    return "".join(word if word.isdigit() else word[0] for word in words)


def _name_and_market(epg_id: str) -> tuple[str, str]:
    """"Дом.кино", "ru" for "Дом.кино.[RU].ua"; the country is "" where the ID doesn't end in one."""
    match = _FEED_EDITION.search(epg_id) or _SUFFIX.search(epg_id)
    if match is None:
        return epg_id, ""
    name, market = epg_id[:match.start()], match.group(1).casefold()
    if market == _RECEIVED_FROM_ELSEWHERE:
        made_for = _COUNTRY_INDEX.get(label_key(name.rpartition(".")[2]), ())
        market = made_for[0] if made_for in (("ru",), ("ua",)) else market
    return name, _MARKET_ALIASES.get(market, market)


def _short_form(epg_id: str) -> tuple[tuple[str, ...], ...]:
    """Both names of an ID that also gives the initials: "Country.Music.Television.(CMT)"."""
    base = _plain(_name_and_market(epg_id)[0]).replace(".", " ")
    for note in _BRACKET.finditer(base):
        short = _words("".join(filter(None, note.groups())))
        name = _name_words(f"{base[:note.start()]} {base[note.end():]}")
        if len(short) == 1 and len(short[0]) >= 3 and _initials(name) == short[0]:
            return (short[0],), name
    return ()


def _feed_habits(parsed_ids: Sequence[tuple[str, str, tuple[str, ...]]]) -> set[tuple[str, str]]:
    """The word that one of a country's two feeds puts before nearly every name: "ATN.Gujarati.ca"."""
    feeds = Counter(_spelling(epg_id)[1] for epg_id, _, _ in parsed_ids)
    openings = Counter((_spelling(epg_id)[1], words[0]) for epg_id, _, words in parsed_ids if len(words) > 1)
    return {opening for opening, count in openings.items() if count >= 20 and 10 * count >= 7 * feeds[opening[0]]}


def _spelling(epg_id: str) -> tuple[str, str]:
    """(name as the feed spells it, feed) without picture quality: "Super.Écran.2", ".ca2"."""
    cut = len(_name_and_market(epg_id)[0])
    name = _LAST_NUMBER.sub(".", epg_id[:cut])  # "ESPN2" is "ESPN.2"
    words = (word for word in name.split(".") if word.strip("()").casefold() not in _QUALITY)
    return ".".join(words), epg_id[cut:].casefold()


@dataclass
class GuideCatalog:
    """EPGShare IDs by whole channel name and country."""

    exact: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    loose: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    # Further names of an ID, which say nothing about where a name is at home: see ``also_named``.
    also: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    # Free streaming channels, which say nothing about it either: see ``streaming``.
    streamed: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    ids: dict[str, tuple[str, tuple[str, ...]]] = field(default_factory=dict)
    sizes: Counter[str] = field(default_factory=Counter)
    # Every name, short and general ones too, word by word: see shortened().
    spelled: dict[str, dict[tuple[str, ...], set[str]]] = field(default_factory=dict)
    # Names in Cyrillic letters by their sound, one step after the other: see ``sounding``.
    sounds: dict[tuple[str, int, str], dict[tuple[str, ...], set[str]]] = field(default_factory=dict)
    # Israel's listings by their name, which is mostly in Hebrew letters: see ``israeli``.
    in_israel: dict[tuple[str, ...], set[str]] = field(default_factory=dict)
    # beIN's own listing, and the countries in which it has other channels.
    broadcaster: dict[broadcaster_listing.Channel, tuple[str, ...]] = field(default_factory=dict)
    broadcaster_elsewhere: frozenset[str] = frozenset()
    # Every name's words in alphabetical order, without "TV" and "channel": see ``reordered`` and ``misspelled``.
    _sorted: dict[str, dict[tuple[str, ...], set[str]]] = field(default_factory=dict, repr=False)
    _all_words: frozenset[str] = frozenset()
    _shortened: dict[tuple[str, tuple[str, ...], int], frozenset[str]] = field(default_factory=dict, repr=False)
    _brands: dict[str, frozenset[str]] = field(default_factory=dict, repr=False)
    _by_letter: dict[str, dict[str, list[tuple[frozenset[str], tuple[str, ...], set[str]]]]] = field(
        default_factory=dict, repr=False)

    @classmethod
    def from_ids(cls, epg_ids: Iterable[str]) -> "GuideCatalog":
        catalog = cls()
        epg_ids = tuple(epg_ids)
        catalog.broadcaster = broadcaster_listing.index(epg_ids)
        parsed_ids = []
        spelled = []
        for epg_id in epg_ids:
            if channel := parse_streaming_id(epg_id):
                catalog.streamed.setdefault((channel[0], _loose(channel[1])), set()).add(str(epg_id))
                continue
            if station := station_names.across_the_border(str(epg_id)):
                for other in station_names.other_names(station[0], station[1:]):
                    catalog.also.setdefault("".join(other), {}).setdefault(station[0], set()).add(str(epg_id))
                continue
            parsed = parse_guide_id(epg_id)
            if parsed is not None and not _other_edition(epg_id, parsed[0]) and not station_names.misleading(*parsed):
                spelled.append((str(epg_id), parsed[0], parse_guide_id(epg_id, by_capitals=True)[1]))
            if parsed is not None and parsed[0] == _RECEIVED_FROM_ELSEWHERE:
                continue  # says nothing about where a name is at home
            if parsed is not None and _usable_key(parsed[1]):
                parsed_ids.append((str(epg_id), *parsed))
                catalog.sizes[parsed[0]] += 1
            elif parsed is not None:  # "Channel 4" alone says too little, "Channel 4 London" enough
                for other in station_names.other_names(*parsed):
                    catalog.also.setdefault("".join(other), {}).setdefault(parsed[0], set()).add(str(epg_id))
        # Several feeds put one word before nearly every name: "Canal.TCM.mx".
        openings = Counter((market, words[0]) for _, market, words in parsed_ids if len(words) > 1)
        habits = {
            opening for opening, count in openings.items()
            if count >= 20 and 10 * count >= 7 * catalog.sizes[opening[0]]
        }
        # ... or its own country after them: "TLC.Norway.(NO,nb-NO).no". Several
        # such words tell editions apart instead: "Zee.Tamil.in", "Zee.Telugu.in".
        endings = Counter(
            (market, words[-1]) for _, market, words in parsed_ids
            if len(words) > 1 and len(words[-1]) > 3 and _COUNTRY_INDEX.get(words[-1]) == (market,))
        endings = {ending for ending, count in endings.items() if count >= 20}
        single = Counter(market for market, _ in endings)
        for epg_id, market, words in parsed_ids:
            catalog.ids[epg_id] = (market, words)
            names = [words]
            if (market, words[0]) in habits and _usable_key(words[1:]) and not (
                words[1].isdigit() or words[1] == "de"  # "Canal 5 de México" is a name
            ):
                names.append(words[1:])
            if (market, words[-1]) in endings and single[market] == 1 and _usable_key(words[:-1]):
                names.append(words[:-1])
            if maker_first := _maker_first(words):
                names.append(maker_first)
            if station_names.misleading(market, words):
                names = []
            for name in names:
                catalog.exact.setdefault("".join(name), {}).setdefault(market, set()).add(epg_id)
                catalog.loose.setdefault(_loose(name), {}).setdefault(market, set()).add(epg_id)
        catalog.broadcaster_elsewhere = frozenset(
            market for _, market, words in parsed_ids
            if words[0].startswith(broadcaster_listing.BRAND) and market != broadcaster_listing.HOME)
        in_one_feed = _feed_habits(parsed_ids)
        written = {_spelling(epg_id) for epg_id, _, _ in spelled}
        for epg_id, market, words in spelled:
            if market == hebrew_names.MARKET:
                catalog.in_israel.setdefault(hebrew_names.listed_name(words), set()).add(epg_id)
            names = catalog.spelled.setdefault(market, {})
            forms = [words]
            if (market, words[0]) in habits and words[1:] and not (words[1].isdigit() or words[1] == "de"):
                forms.append(words[1:])  # "Canal.FX.(México).mx"
            elif (_spelling(epg_id)[1], words[0]) in in_one_feed and _usable_key(words[1:]):
                forms.append(words[1:])  # "ATN.Colors.Rishtey.ca"
            forms.extend([form[:-1] for form in forms
                          if len(form) > 1 and (market, form[-1]) in endings and single[market] == 1])
            if catalog._without_its_number(epg_id, written):
                forms.append((*words, "1"))
            if maker_first := _maker_first(words):
                forms.append(maker_first)
            for form in forms:
                names.setdefault(shortened_names.tokens(form), set()).add(epg_id)
        catalog._learn_other_names(parsed_ids)
        catalog._learn_sounds(spelled)
        return catalog

    @staticmethod
    def _without_its_number(epg_id: str, written: Collection[tuple[str, str]]) -> bool:
        """Whether a feed with "Super.Écran", "Super.Écran.2" and no "Super.Écran.1" means the first by this ID."""
        name, feed = _spelling(epg_id)
        return (f"{name}.2", feed) in written and (f"{name}.1", feed) not in written

    def _learn_sounds(self, spelled: Sequence[tuple[str, str, tuple[str, ...]]]) -> None:
        """Fill ``sounds``, step by step: whole names, names without "TV", names without their brackets."""
        for epg_id, market, words in spelled:
            if market not in _WHERE_RECEIVED | {_RECEIVED_FROM_ELSEWHERE}:
                continue
            names = [words]
            if len(words) > 1 and _COUNTRY_INDEX.get(words[-1]) in ((market,), ("ru",)):
                names.append(words[:-1])  # "ТВ-3 Россия", "1+1 Україна", "TiJi Россия"
            name = _plain(_name_and_market(epg_id)[0])
            plain = _name_words(shortened_names.split_capitals(_BRACKET.sub(" ", name).replace(".", " ")))
            plain = plain[:-1] if plain[-1:] in (("европа",), ("europe",)) else plain
            if self._of_one_town(market, plain, [" ".join(_words(note[1] or "")) for note in _BRACKET.finditer(name)]):
                plain = ()
            for step, forms in enumerate((names, [_without_tv(name) for name in names], [plain])):
                for sound in {sound for form in forms if form for sound in cyrillic_names.sounds(form)}:
                    self.sounds.setdefault((market, step, sound), {}).setdefault(words, set()).add(epg_id)

    def _of_one_town(self, market: str, name: Sequence[str], notes: Sequence[str]) -> bool:
        """Whether a listing is one town's station: "МТВ (Волгоград)" isn't Russia's MTV, nor "7 канал (Нефтеюганск)" any other.

        Only for names that many have, so "Союз (Екатеринбург)" stays the one
        channel of its name wherever it is received.
        """
        if not any(note.isalpha() and note not in _COUNTRY_INDEX for note in notes):
            return False
        return all(word.isdigit() or word in _TV_WORDS for word in shortened_names.tokens(name)) or any(
            len(self.exact.get(sound, {}).keys() - {market}) > 2 for sound in cyrillic_names.sounds(name))

    def sounding(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """The country's one channel that sounds like this name: "Первый.канал.[RU].ua" for "PERVIY KANAL"."""
        if len("".join(words)) < 3 and not any(map(str.isalpha, "".join(words))):
            return frozenset()  # "RUS - 1 UHD"
        own_country = len(words) > 1 and _COUNTRY_INDEX.get(words[-1]) == (market,)  # "5KANAL UKRAINA"
        bare = _without_tv(words)
        for step, form in ((0, words), (0, words[:-1] if own_country else ()), (1, bare), (2, words), (2, bare)):
            found: dict[tuple[str, ...], set[str]] = {}
            for sound in cyrillic_names.sounds(form) if form else ():
                found.update(self.sounds.get((market, step, sound), {}))
            if found:
                return _one_channel(found)
        if market == _RECEIVED_FROM_ELSEWHERE:
            return frozenset()
        # "PYATIT KANAL", "GOSTIAH U SKAZKI": one letter off
        spelled = cyrillic_names.sounds(words)
        found = {}
        for (country, step, sound), channels in self.sounds.items():
            if country == market and step == 0 and any(cyrillic_names.one_letter_off(sound, own) for own in spelled):
                found.update(channels)
        return _one_channel(found)

    def israeli(self, words: Sequence[str]) -> frozenset[str]:
        """Israel's one channel of this name: "קשת.il" and "ערוץ.12.il" for "KESHET 12"."""
        for name in hebrew_names.asked_names(tuple(words), GENERIC_WORDS - {"one"}):  # ONE is a sports channel there
            if found := {listed: ids for listed, ids in self.in_israel.items() if hebrew_names.fits(name, listed)}:
                return _one_channel(found)
        return frozenset()

    def _learn_other_names(self, parsed_ids: Sequence[tuple[str, str, tuple[str, ...]]]) -> None:
        """Fill ``also``: what else a channel is called besides the name in its ID."""
        parsed_ids = [item for item in parsed_ids if not item[0].casefold().endswith(".bein")]
        written = {_spelling(epg_id) for epg_id, _, _ in parsed_ids}
        habits = _feed_habits(parsed_ids)

        def derived(epg_id: str, market: str, words: tuple[str, ...]) -> Iterable[tuple[str, ...]]:
            name, feed = _spelling(epg_id)
            yield from _short_form(epg_id)
            # "Canal.HISTORIA.es", but "Canal+ Sport" and "Canal 5 de México" are whole names.
            if ((feed, words[0]) in habits or words[0] == "canal") and _usable_key(words[1:]) and not (
                    words[1] == "plus" or words[1].isdigit() and "de" in words[2:3]):
                yield words[1:]
            # "CNN.International.se" is the CNN that Sweden has. "TVR.International.ro"
            # stands beside TVR 1 and is a channel of its own.
            plain = "".join(words[:-1])
            if words[-1] == "international" and _usable_key(words[:-1]) and not (
                    worldwide_channels.has_own_edition(plain, market)
                    or any(market in self.exact.get(plain + number, ()) for number in "12")):
                yield words[:-1]
            if (short := _without_feed_note(market, words)) and _usable_key(short):
                yield short
            if self._without_its_number(epg_id, written):
                yield (*words, "1")
            for name in greek_names.in_latin(words):
                yield from filter(None, (name, _without_tv(name)))

        for epg_id, market, words in parsed_ids:
            names = [*station_names.other_names(market, words)]
            if not station_names.misleading(market, words):
                names.extend(derived(epg_id, market, words))
                # "CNN.Türk.tr", "MTV.España.es", "Sky.News.Arabia.Arabic.sa": what the plain name means at home.
                for form in (words, *names):
                    while len(form) > 1 and _COUNTRY_INDEX.get(form[-1]) == (market,):
                        form = form[:-1]
                        if worldwide_channels.has_editions("".join(form)):
                            names.append(form)
            for other in names:
                self.also.setdefault("".join(other), {}).setdefault(market, set()).add(epg_id)

    def family(self, market: str, words: Sequence[str]) -> frozenset[str]:
        if not _usable_key(words):
            return frozenset()
        found = self.exact.get("".join(words), {}).get(market)
        if not found and len(_loose(words)) >= 4:
            found = self.loose.get(_loose(words), {}).get(market)
        return frozenset(found or ())

    def also_named(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """IDs that carry this name besides their own: "CTV Ottawa", "CMT", "Super Écran 1"."""
        return frozenset(self.also.get("".join(words), {}).get(market, ())) - self.family(market, words)

    def worldwide(self, words: Sequence[str], markets: Collection[str]) -> tuple[str, ...]:
        """Every country's listing of a channel that is the same everywhere.

        The own country's comes first, then those with English titles; () for
        any other channel's name.
        """
        channel = worldwide_channels.find("".join(words), markets)
        if channel is None:
            return ()
        first = worldwide_channels.ENGLISH_FEEDS
        listings = {
            (market, epg_id) for names in (self.exact, self.also) for name in channel.names
            for market, ids in names.get(name, {}).items() if channel.means(name, (market,)) for epg_id in ids}
        return tuple(epg_id for *_, epg_id in sorted(
            (market not in markets, first.index(market) if market in first else len(first),
             -self.sizes[market], len(epg_id), epg_id) for market, epg_id in listings))

    def streaming(self, words: Sequence[str], markets: Sequence[str]) -> tuple[str, ...]:
        """The streaming channel of this name, for a row of the one country it is listed for.

        An Arab channel's general name can be anybody's: "OSN - MOVIES ACTION"
        isn't Shahid's "EN:.Movies.Action.sa". And "SKY NEWS" there is Sky News
        Arabia, while "en:.Sky.News.ae" is Britain's.
        """
        if len(markets) != 1 or not _usable_key(words) or markets[0] == "ae" and (
                _GENERIC.issuperset(words) or worldwide_channels.has_own_edition(_loose(words), "ae")):
            return ()
        # The same programmes with English titles go before those with Arabic ones.
        return tuple(sorted(self.streamed.get((markets[0], _loose(words)), ()), key=lambda epg_id: (
            epg_id.startswith("ar:"), epg_id)))

    def same_name(self, guide_id: str) -> frozenset[str]:
        """Every EPGShare ID with this ID's country and whole name, however it is written."""
        parsed = parse_guide_id(guide_id, by_capitals=True)
        if parsed is None:
            return frozenset()
        market, words = parsed
        return frozenset(self.spelled.get(market, {}).get(shortened_names.tokens(words), ()))

    def same_name_anywhere(self, guide_id: str) -> frozenset[str]:
        """Every ID with this whole name in any country: "NRK1.dk" for "NRK1.Norway.(NO,nb-NO).no"."""
        market, words = self.ids.get(guide_id, ("", ()))
        return frozenset(
            epg_id for name in (words, words[:-1])
            for listed in [self.exact.get("".join(name), {})] if guide_id in listed.get(market, ())
            for ids in listed.values() for epg_id in ids)

    def shortened(self, market: str, words: Sequence[str], *, slack: int = 0) -> frozenset[str]:
        """The country's one channel of this name when either side shortens it.

        ``family`` refuses short and general names ("M6", "Film 4") because a
        list may use them in any country. Here the caller knows the country, so
        they count too, but only when both sides write the very same name.
        """
        key = market, shortened_names.tokens(words), slack
        if key not in self._shortened:
            self._shortened[key] = self._find_shortened(*key)
        return self._shortened[key]

    def _in_any_order(self, market: str) -> Mapping[tuple[str, ...], set[str]]:
        if market not in self._sorted:
            names = self._sorted[market] = defaultdict(set)
            for name, epg_ids in self.spelled.get(market, {}).items():
                names[_alphabetical(name)].update(epg_ids)
        return self._sorted[market]

    def reordered(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """The country's channel with the same words in another order: "HISTORY VIASAT" is "VIASAT.HISTORY.tr"."""
        name = _alphabetical(shortened_names.tokens(words))
        if not any(len(word) >= 3 and word.isalpha() and word not in GENERIC_WORDS for word in name):
            return frozenset()  # "TV9 NEWS" isn't "News.9"
        return frozenset(self._in_any_order(market).get(name, ()))

    def misspelled(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """The country's one channel whose name is a typing mistake away: "STAR PARVAH" is "STAR.PRAVAH.in".

        The mistake is in a long word that no guide has. "SONY LIFE" isn't
        "SonLife", and "AL MANAR" not "Al Masar". A name of one word needs a
        longer one: "SAMRRA" isn't "Samira", and "JANATA" not "Janta".
        """
        if not self._all_words:
            self._all_words = frozenset(word for names in self.spelled.values() for name in names for word in name)
        name = _alphabetical(shortened_names.tokens(words))
        wrong = [word for word in name if word.isalpha() and word not in self._all_words]
        if len(wrong) != 1 or len(wrong[0]) < (5 if len(name) > 1 else 7):
            return frozenset()
        rest = [word for word in name if word != wrong[0]]
        found = [
            (other, epg_ids) for other, epg_ids in self._in_any_order(market).items()
            if len(other) == len(name) and len(left := [word for word in other if word not in rest]) == 1
            and sorted((*rest, *left)) == list(other) and shortened_names.typing_mistake(wrong[0], left[0])
            and (len(wrong[0]) > 5 or sorted(wrong[0]) == sorted(left[0]))]  # "Super Ercan 2" has all letters
        return frozenset(found[0][1]) if len(found) == 1 else frozenset()

    def initialled(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """The country's one channel when the name writes a word as its first letter: "COLORS R" is Colors Rishtey.

        One of the other words must be a name: "D SPORTS" isn't "DD Sports". N, E, S
        and W may be a direction: "BBC ONE EAST W" isn't "BBC.One.Wal".
        """
        name = shortened_names.tokens(words)
        single = [at for at, word in enumerate(name) if len(word) == 1 and word.isalpha() and word not in "nesw"]
        if len(single) != 1 or not any(
                len(word) > 2 and word.isalpha() and word not in GENERIC_WORDS | {"the"} for word in name):
            return frozenset()
        at = single[0]
        found = [epg_ids for other, epg_ids in self.spelled.get(market, {}).items()
                 if len(other) == len(name) and len(other[at]) > 2 and other[at].startswith(name[at])
                 and other[:at] == name[:at] and other[at + 1:] == name[at + 1:]]
        return frozenset(found[0]) if len(found) == 1 else frozenset()

    def by_language(self, market: str, words: Sequence[str]) -> tuple[frozenset[str], frozenset[str], frozenset[str]]:
        """A network's listings: in the language that the name says, in others, and without one.

        "Republic Bangla" has ``R.Bangla``, ``R.Kannada`` and ``Republic.TV``.
        """
        spoken = named_language.languages(market, words)
        rest = named_language.without_language(market, words)
        own, others, plain = set(), set(), set()
        if spoken and set(rest) - GENERIC_WORDS:  # "Bangla Movies 2" names no network
            for listed, other, epg_ids in self._networks(market).get(rest[0][0], ()):
                if named_language.same_network(rest, other):
                    (own if listed & spoken else others if listed else plain).update(epg_ids)
        return frozenset(own), frozenset(others), frozenset(plain)

    def _networks(self, market: str) -> Mapping[str, list[tuple[frozenset[str], tuple[str, ...], set[str]]]]:
        """The country's listings by the first letter of their name: (its languages, the rest of the name, IDs)."""
        if market not in self._by_letter:
            by_letter = self._by_letter[market] = defaultdict(list)
            for name, epg_ids in self.spelled.get(market, {}).items():
                if rest := named_language.without_language(market, name, joined=True):
                    by_letter[rest[0][0]].append((named_language.languages(market, name, joined=True), rest, epg_ids))
        return self._by_letter[market]

    def _find_shortened(self, market: str, name: tuple[str, ...], slack: int) -> frozenset[str]:
        if not any(word.isalpha() for word in name):
            return frozenset()  # "24/7" is no name
        names = self.spelled.get(market, {})
        found = [other for other in names if "".join(other) == "".join(name)]
        if not found:
            if market not in self._brands:
                self._brands[market] = frozenset(word for other in names for word in other)
            for spare in (frozenset(), frozenset({"tv", "channel"})):
                found = found or [
                    other for other in names if other[0][0] == name[0][0] and shortened_names.same_channel(
                        name, other, generic=GENERIC_WORDS, brands=self._brands[market], spare=spare, slack=slack)]
        # Two different names may both seem to fit; one channel may also be
        # written in two ways, and then those two fit each other.
        if any(not shortened_names.same_channel(first, second, generic=(), spare={"tv", "channel"})
               for first in found for second in found if first != second):
            return frozenset()
        return frozenset(epg_id for other in found for epg_id in names[other])

    def markets(self, words: Sequence[str]) -> frozenset[str]:
        return frozenset(self.exact.get("".join(words), ())) if _usable_key(words) else frozenset()

    def markets_like(self, words: Sequence[str]) -> frozenset[str]:
        """Countries whose feed ``family`` would find this name in."""
        return frozenset(m for m in self.sizes if self.family(m, words))


def _maker_first(words: tuple[str, ...]) -> tuple[str, ...]:
    """"Comedia por M+" as lists write it: "M+ COMEDIA"."""
    at = words.index("por") if "por" in words[1:-1] else 0
    return (*words[at + 1:], *words[:at]) if at else ()


def _without_feed_note(market: str, words: tuple[str, ...]) -> tuple[str, ...]:
    """"BBC News (North America)", "CNBC Canadian Feed": the name without whom it is made for."""
    if market in _NORTH_AMERICA and words[-2:] == ("north", "america"):
        return words[:-2]
    if words[-1] == "feed" and _COUNTRY_INDEX.get("".join(words[-2:-1])) == (market,):
        short = words[:-2]
        return short[:-1] if short[-1:] == ("alt",) else short
    return ()


def parse_guide_id(epg_id: object, *, by_capitals: bool = False) -> tuple[str, tuple[str, ...]] | None:
    """(market, channel words) for an ID such as ``[TV4FILM].TV4.Film.se``.

    ``by_capitals`` also splits words where capitals do: ``SkySpMainEvHD.uk``.
    """
    text = str(epg_id or "").strip()
    if ".dummy." in text.casefold():
        return None  # a stand-in that carries no real schedule
    if text.casefold().endswith(".bein"):
        name = _BEIN_TECHNICAL.sub("", text[:-len(".bein")])
        words = _name_words(name.replace("_", " "))  # "beIN" is one word
        return ("ae", words) if name != text[:-len(".bein")] and words else None
    name, market = _name_and_market(text)
    if not market:
        return None
    base = _ID_CODE.sub("", _plain(name))
    if ":." in base:  # "ar:.…" rows are one feed's labels for another language
        return None
    base = base.replace(".", " ")
    own = {market, *_LABELS_BY_MARKET.get(market, ())}

    def keep(note: re.Match[str]) -> str:
        words = _words(note.group(1) or note.group(2) or note.group(3) or "")
        outside = "".join(_words(base[:note.start()]))
        if not words or all(w in _QUALITY for w in words) or " ".join(words) in own or market in words:
            return " "
        return " " if "".join(words) == outside else " " + " ".join(words) + " "

    base = _BRACKET.sub(keep, base)
    words = _name_words(shortened_names.split_capitals(base) if by_capitals else base)
    if len(words) > 1 and words[-1] == "latinoamerica" and market in _AREA_WORDS["latin"]:
        words = words[:-1]  # the edition this whole area receives
    return (market, words) if words else None


def parse_streaming_id(epg_id: object) -> tuple[str, tuple[str, ...]] | None:
    """(market, channel words) for a streaming channel's ID: ``plex.tv.Real.Crime.plex``, ``EN:.Asharq.sa``."""
    text = str(epg_id or "").strip()
    if match := _STREAMING_ID.fullmatch(text):
        market = _STREAMING_FEEDS[match.group(2).casefold()]
    elif match := _ARAB_STREAMING_ID.fullmatch(text):
        market = "ae"
    else:
        return None
    words = _name_words(_ID_CODE.sub("", _plain(match.group(1))).replace("[FAST]", " ").replace(".", " "))
    return (market, words) if _usable_key(words) else None


def _own_edition(epg_id: str) -> bool:
    """Whether an ID writes out in brackets that it is its own country's edition."""
    market = guide_market(epg_id)
    notes = (label_key(a or b or c) for a, b, c in _BRACKET.findall(_plain(epg_id).replace(".", " ")))
    return any(len(note) > 3 and _COUNTRY_INDEX.get(note) == (market,) for note in notes)


def _other_edition(epg_id: object, market: str) -> bool:
    """Whether an ID's brackets name another country: ``Paramount.Network.(pl).cz``."""
    notes = [known_markets(label_key(a or b or c)) for a, b, c in _BRACKET.findall(_plain(epg_id))]
    named = {found[0] for found in notes if len(found) == 1}
    return bool(named) and market not in named


def guide_market(epg_id: object) -> str:
    """The country whose feed an EPGShare ID belongs to, "" when unknown."""
    text = str(epg_id or "").strip()
    if text.casefold().endswith(".bein"):  # beIN's own feed is the Arabic service
        return "ae"
    if match := _STREAMING_ID.fullmatch(text):
        return _STREAMING_FEEDS[match.group(2).casefold()]
    return _name_and_market(text)[1]


def _country_index() -> tuple[dict[str, tuple[str, ...]], dict[str, frozenset[str]]]:
    index: dict[str, tuple[str, ...]] = dict(_AREA_WORDS)
    by_market: dict[str, frozenset[str]] = {}
    for market, words in _COUNTRY_WORDS.items():
        labels = frozenset(label_key(word.replace("-", " ")) for word in words.split())
        by_market[market] = labels
        for label in labels:
            index[label] = (market,)
    return index, by_market


_COUNTRY_INDEX, _LABELS_BY_MARKET = _country_index()


def read_more_countries(
    words: Mapping[str, str], *, aliases: Mapping[str, str], areas: Mapping[str, tuple[str, ...]],
) -> None:
    """Know these countries as well, for a guide source that lists more of them than EPGShare.

    From here on every label in this process is read that way, so only a program
    that looks for that source's guides may call it.
    """
    global _COUNTRY_WORDS, _MARKET_ALIASES, _AREA_WORDS, _NO_FEED_WORDS, _COUNTRY_INDEX, _LABELS_BY_MARKET
    taken = {word for said in words.values() for word in said.split()}  # Moldova is not Belarus's neighbour any more
    _COUNTRY_WORDS = {market: " ".join(word for word in said.split() if word not in taken)
                      for market, said in _COUNTRY_WORDS.items()} | dict(words)
    _MARKET_ALIASES = {**_MARKET_ALIASES, **aliases}
    _AREA_WORDS = {area: (*markets, *areas.get(area, ())) for area, markets in _AREA_WORDS.items()}
    _COUNTRY_INDEX, _LABELS_BY_MARKET = _country_index()
    _NO_FEED_WORDS = _NO_FEED_WORDS - {label for market in words for label in _LABELS_BY_MARKET[market]}


def states_language(country: str, market: str) -> bool:
    """Whether a note that names ``market`` on a row of ``country`` means the language there."""
    return any(known_markets(note) == (market,) for note in _LANGUAGE_NOTES.get(country, ()))


def _editions(markets: Iterable[str], about: Collection[str], words: Collection[str]) -> tuple[str, ...]:
    """How the country's networks write the one language that a row's labels name."""
    for market in markets:
        written = {_EDITIONS[market][word] for word in about if word in _EDITIONS.get(market, ())}
        if len(written) == 1 and not any(form in word for form in (*written,)[0] for word in words):
            return written.pop()
    return ()


def ambiguous_code(label: str) -> bool:
    """Whether providers use this code for different countries: "SW", "AR"."""
    return label.casefold() in _AMBIGUOUS_CODES


def near(markets: Iterable[str], market: str) -> bool:
    """Whether channels of these countries also stand in ``market``'s feed.

    Belgium gets France's edition, and the countries of former Yugoslavia
    share most of their channels. Latvia and Lithuania do not.
    """
    together = {market, *_AREA_WORDS["exyu"]} if market in _AREA_WORDS["exyu"] else {market}
    return any(own in together or market in _NEIGHBOUR_OF.get(own, ()) for own in markets)


def known_markets(label: str) -> tuple[str, ...]:
    """Countries a label names by itself: "TR", "UK FHD", "JOYN DE", "Turkey"."""
    if label in _COUNTRY_INDEX:
        return _COUNTRY_INDEX[label]
    words = [word for word in label.split() if word not in _QUALITY]
    if " ".join(words) in _COUNTRY_INDEX:
        return _COUNTRY_INDEX[" ".join(words)]
    for word in words:  # "ukhd", "uksd"
        stem = re.sub(r"(?:fhd|uhd|hd|sd|4k)\Z", "", word)
        if stem != word and stem in _COUNTRY_INDEX:
            return _COUNTRY_INDEX[stem]
    # Longer words name a country anywhere; two- and three-letter codes only
    # at either end, where providers put them.
    found: list[str] = []
    for size in (2, 1):
        for start in range(len(words) - size + 1):
            phrase = " ".join(words[start:start + size])
            if phrase in _COUNTRY_INDEX and phrase != "in" and (  # "made in Britain"
                len(phrase) > 3 or start == 0 or start + size == len(words)
            ):
                found.extend(m for m in _COUNTRY_INDEX[phrase] if m not in found)
        if found:
            break
    return tuple(found) if len(found) <= 1 or any(
        set(found) <= set(area) for area in _AREA_WORDS.values()) else ()


def _behind_the_country(label: str) -> str:
    """"pink" of "EX-YU PINK", where a label holds more than a country, its picture quality or a code."""
    words = label_key(label).split()
    for count in range(len(words) - 1, 0, -1):
        if " ".join(words[:count]) in _COUNTRY_INDEX:
            rest = words[count:]
            return " ".join(rest) if all(len(word) > 3 and word not in _QUALITY for word in rest) else ""
    return ""


@dataclass(frozen=True)
class LabelEvidence:
    """What the names behind one label say about its country."""

    names: int = 0                 # distinct names the catalog knows
    market: str = ""               # the country that explains most of them
    share: float = 0.0             # how many of the names it explains
    lead: float = 0.0              # runner-up's weight relative to the winner
    exclusive: int = 0             # names that exist in no other country
    exclusives: Mapping[str, int] = field(default_factory=dict)

    @property
    def clear(self) -> bool:
        return self.exclusive >= 4 and self.share >= 0.6 and self.lead <= 0.5


def _evidence(names: Mapping[str, frozenset[str]]) -> LabelEvidence:
    if not names:
        return LabelEvidence()
    weight: Counter[str] = Counter()
    raw: Counter[str] = Counter()
    exclusive: Counter[str] = Counter()
    for markets in names.values():
        raw.update(markets)
        credited = {
            m for m in markets if not any(big in markets for big in _NEIGHBOUR_OF.get(m, ()))
        }
        for market in credited:
            weight[market] += 1 / len(credited)
        if len(credited) == 1:
            exclusive.update(credited)
    ranked = sorted(weight.items(), key=lambda item: (-item[1], item[0]))
    market, best = ranked[0]
    return LabelEvidence(
        names=len(names), market=market, share=raw[market] / len(names),
        lead=ranked[1][1] / best if len(ranked) > 1 else 0.0, exclusive=exclusive[market],
        exclusives=dict(exclusive),
    )


def _close(first: str, second: str) -> bool:
    """Neighbours whose catalogs overlap: one can never disprove the other."""
    if first == second or second in _NEIGHBOUR_OF.get(first, ()) or first in _NEIGHBOUR_OF.get(second, ()):
        return True
    return any(first in area and second in area for area in _AREA_WORDS.values())


def _settle_known(
    known: tuple[str, ...], label: str, evidence: LabelEvidence, sizes: Mapping[str, int],
) -> tuple[str, ...]:
    """Weigh what a label says by itself against the names found behind it."""
    if not known:
        # "SPORTS" or "VIP" is a subject, whatever country fills it today.
        if all(word in _GENERIC or word in _IGNORED_NOTES for word in label.split()):
            return ()
        if evidence.clear:
            return (evidence.market,)
        # "LA" holds Mexican, Colombian and Argentine channels: Latin America.
        latin = sum(evidence.exclusives.get(market, 0) for market in _AREA_WORDS["latin"])
        total = sum(evidence.exclusives.values())
        return _AREA_WORDS["latin"] if latin >= 8 and 10 * latin >= 7 * total else ()
    total = sum(evidence.exclusives.values())
    own = sum(count for market, count in evidence.exclusives.items()
              if any(_close(market, mine) for mine in known))
    # A country with hardly any guides cannot be ruled out by missing names.
    covered = sum(sizes.get(market, 0) for market in known) >= 40
    if covered and total >= 8 and 10 * own <= total:  # this provider uses the code differently
        return (evidence.market,) if evidence.clear else ()
    return known


@dataclass(frozen=True)
class ChannelReading:
    """How one provider row reads once the list's conventions are known."""

    labels: tuple[str, ...]
    words: tuple[str, ...]
    joined: tuple[str, ...]        # the same, with a non-country label kept
    markets: tuple[str, ...]
    evidence: str                  # which clue named the country
    quality: frozenset[str]        # "hd", "4k", "east" and similar words present
    preferred: tuple[str, ...] = ()  # the category's country within a wider area
    named: bool = True             # the row names the country, rather than being learned
    unique_only: bool = False      # only a name no other country has is proof
    shared_initials: bool = False  # several of the list's countries use this short name
    no_guide: bool = False         # a radio station or a heading, never a television channel
    elsewhere: tuple[str, ...] = ()  # the label's usual country, when the category names another
    home: tuple[str, ...] = ()       # "US (Arabic) MBC", "CA-FR RDS": the country in front
    without_plus: tuple[str, ...] = ()  # "V Sport Golf HD+": the words with that sign ignored
    resold: bool = False             # "IN (TO) Zee Cinema" in "US": which country's edition is open
    editions: tuple[str, ...] = ()   # "IN-KN | Colors" in "INR | Kannada": the language its name leaves out
    branded: bool = False            # "Music Choice: Smooth Jazz", "24/7: Dr Phil": the words in front matter
    carried: tuple[str, ...] = ()    # "Claro AXN": the words without the TV company in front of all names there
    in_europe: tuple[str, ...] = ()  # "IN - COLORS EU": the name of an Indian or Pakistani channel's edition there


class TodaysName(NamedTuple):
    """What else a channel is called than in a list, see ``register_names``."""

    words: tuple[str, ...]  # its name of today, or nothing when the list uses that
    only_here: bool  # no other country has a channel with the list's name
    further: tuple[tuple[str, ...], ...] = ()  # its other names, also those of yesterday


# {(country, the name a list uses, as ``shortened_names.tokens``): the channel's other names}
TodaysNames = Mapping[tuple[str, tuple[str, ...]], TodaysName]


class OwnListing(NamedTuple):
    """What a machine's choice has to make way for."""

    better: tuple[str, ...] = ()   # the channel's own guides, best first
    stays: bool = True             # whether the present one may stay when none of them has programmes
    # The network's channels in other languages. If they show other programmes,
    # each language has its own, and the present guide is another channel's.
    siblings: tuple[str, ...] = ()


class ListProfile:
    """One provider list's own labels and what they mean."""

    def __init__(self, rows: Iterable[tuple[str, str]], catalog: GuideCatalog):
        self.catalog = catalog
        rows = [(str(name or ""), str(category or "")) for name, category in rows]
        parsed = [split_name(name) for name, _ in rows]
        self._space_labels = self._learn_space_labels(parsed)
        self._genres = self._learn_genres(parsed)
        remainders: dict[str, set[str]] = defaultdict(set)
        for item in parsed:
            parts = self._parts(item)
            for index, part in enumerate(parts):
                rest = "|".join(parts[:index] + parts[index + 1:])
                if rest and (index == 0 or parts[0] not in self._space_labels or len(parts[0]) <= 4):
                    remainders[label_key(part)].add(rest.casefold())
            for note in item.opening:
                remainders[label_key(note)].add("|".join(parts).casefold())
        self._defined = self._codes_named_by_categories(category for _, category in rows)
        self._repeated = frozenset(label for label, rest in remainders.items() if len(rest) >= 5)
        self._endings = self._learn_endings(parsed)
        self._companies = self._learn_companies(parsed, [label_key(category) for _, category in rows])
        self.labels: dict[str, LabelEvidence] = {}
        self.pairs: dict[tuple[str, str], LabelEvidence] = {}
        self.categories: dict[str, LabelEvidence] = {}
        by_label: dict[str, dict[str, frozenset[str]]] = defaultdict(dict)
        by_pair: dict[tuple[str, str], dict[str, frozenset[str]]] = defaultdict(dict)
        split = [(self._labels_and_words(item), label_key(category))
                 for item, (_, category) in zip(parsed, rows)]
        for (labels, words, _joined), category in split:
            markets = catalog.markets(words)
            if not markets:
                continue
            for label in labels:
                by_label[label]["".join(words)] = markets
                by_pair[(label, category)]["".join(words)] = markets
        self.labels = {key: _evidence(names) for key, names in by_label.items()}
        self.pairs = {key: _evidence(names) for key, names in by_pair.items()}
        by_category: dict[str, dict[str, frozenset[str]]] = defaultdict(dict)
        for (labels, words, _joined), category in split:
            markets = catalog.markets(words)
            if markets and category and not self._label_markets(labels, category)[0]:
                by_category[category]["".join(words)] = markets
        self.categories = {key: _evidence(names) for key, names in by_category.items()}
        # A code shared by several categories ("|SA| LATINO", "|SA| CARIBBEAN").
        by_code: dict[str, dict[str, frozenset[str]]] = defaultdict(dict)
        parts_of: dict[str, tuple[str, ...]] = {}
        for ((_labels, words, _joined), key), (_, category) in zip(split, rows):
            markets = catalog.markets(words)
            if not markets:
                continue
            if category not in parts_of:
                parts_of[category] = tuple(label_key(part) for part in split_name(category).parts)
            for part in parts_of[category]:
                by_code[part]["".join(words)] = markets
        self.category_codes = {key: _evidence(names) for key, names in by_code.items()}
        # "CON - RTG" and "GUI - RTG" are two countries' broadcasters: initials
        # that several unplaced codes share do not say which one the guide is.
        initials: dict[str, set[str]] = defaultdict(set)
        for (labels, words, _joined), category in split:
            short = "".join(words)
            if labels and len(short) <= 3 and short.isalpha() and not self._label_markets(labels, category)[0]:
                initials[short].add(labels[0])
        self._shared_initials = frozenset(name for name, found in initials.items() if len(found) > 1)

    # -- learning ----------------------------------------------------------
    @staticmethod
    def _codes_named_by_categories(categories: Iterable[str]) -> dict[str, tuple[str, ...]]:
        """Codes the list itself spells out: "BH| BOSNIA" makes BH Bosnia here."""
        used: Counter[str] = Counter()
        named: dict[str, Counter[tuple[str, ...]]] = defaultdict(Counter)
        for category in set(categories):
            parts = [label_key(part) for part in split_name(category).parts]
            if len(parts) < 2 or not 2 <= len(parts[0]) <= 3:
                continue
            used[parts[0]] += 1
            countries = {
                _COUNTRY_INDEX[word] for part in parts[1:] for word in part.split()
                if len(word) > 3 and word in _COUNTRY_INDEX
            }
            if len(countries) == 1:
                named[parts[0]].update(countries)
        return {
            code: next(iter(votes)) for code, votes in named.items()
            if len(votes) == 1 and (
                2 * sum(votes.values()) >= used[code]
                # "IS| ISRAEL HD", "IS| ISRAEL VIP", "IS| YES BOXES": a code with
                # no meaning of its own needs two categories that agree.
                or sum(votes.values()) >= 2 and not known_markets(code) and code not in _NO_FEED_WORDS)
        }

    def _learn_space_labels(self, parsed: Sequence[ParsedName]) -> frozenset[str]:
        """Codes separated by a space only ("US HGTV"), told apart from names
        such as "TRT 1" because removing them reveals known channels."""
        without: dict[str, set[str]] = defaultdict(set)
        with_code: dict[str, set[str]] = defaultdict(set)
        for item in parsed:
            for part in item.parts[:2]:
                match = _SPACE_LABEL.match(part) or _TIGHT_DASH.match(part)
                if not match:
                    continue
                rest, full = _name_words(part[match.end():]), _name_words(part)
                if self.catalog.markets(rest) and len("".join(rest)) > 3:
                    without[match.group(1)].add("".join(rest))
                if self.catalog.markets(full):
                    with_code[match.group(1)].add("".join(full))
        return frozenset(
            code for code, names in without.items()
            if len(names) >= (20 if len(code) > 4 else 3 if known_markets(code.casefold()) else 5)
            and len(names) > 3 * len(with_code.get(code, ()))
        )

    def _learn_genres(self, parsed: Sequence[ParsedName]) -> frozenset[str]:
        """Genres in front of known channels' names: "RU: Kids,Мульт HD", "RU: Kids,Рыжий"."""
        behind: dict[str, set[str]] = defaultdict(set)
        for item in parsed:
            for part in item.parts:
                if (genre := GENRE_FIRST.match(part)) and not _STATE.match(part, genre.end()):
                    words = _name_words(_once(part[genre.end():]))
                    if self.catalog.markets(words):
                        behind[label_key(genre.group(1))].add("".join(words))
        return frozenset(genre for genre, names in behind.items() if len(names) >= 3)

    def _learn_endings(self, parsed: Sequence[ParsedName]) -> frozenset[tuple[str, str]]:
        """(label, word) where the list puts the word behind many channels' names: "CA TSN 1 (FL)".

        Without the word the names are known channels, with it none is. It
        stands behind many different names: "BEIN SPORTS 1 XTRA" is one
        network's own word. Behind another label it may mean something:
        "US PBS Miami FL".
        """
        bare: dict[tuple[str, str], set[tuple[str, ...]]] = defaultdict(set)
        whole: Counter[tuple[str, str]] = Counter()
        for item in set(parsed):
            labels, _, words, _ = self._apart(item)
            if (len(words) < 2 or not words[-1].isalpha() or len(words[-1]) < 2 or words[-1] == "pacific"
                    or any(words[-1] in known for known in (_COUNTRY_INDEX, _NO_FEED_WORDS, _ELSEWHERE, _GENERIC))):
                continue
            ending = self._ending(labels, words)
            if self.catalog.markets(words):
                whole[ending] += 1
            elif self.catalog.markets(words[:-1]):
                bare[ending].add(tuple(words[:-1]))
        return frozenset(
            ending for ending, names in bare.items()
            if len(names) >= 8 and 2 * len({name[-1] for name in names}) >= len(names)
            and len(names) > 10 * whole[ending])

    def _learn_companies(self, parsed: Sequence[ParsedName], categories: Sequence[str]) -> dict[str, str]:
        """The TV company in front of every name of a category: "Claro AXN", "Claro HBO" in "Argentina".

        Without the company many of the names are known channels, with it none
        is: "beIN SPORTS 1" and "SUPERSPORT PSL" are whole names.
        """
        names: dict[str, set[tuple[str, ...]]] = defaultdict(set)
        for item, category in zip(parsed, categories):
            names[category].add(tuple(self._apart(item)[2]))
        companies: dict[str, str] = {}
        for category, found in names.items():
            company, count = next(iter(Counter(words[0] for words in found if words).most_common(1)), ("", 0))
            if count < 10 or 10 * count < 9 * len(found) or company in FREE_SERVICES | GENERIC_WORDS:
                continue
            carried = [words for words in found if words[0] == company]
            whole = sum(1 for words in carried if self.catalog.markets(words))
            if sum(1 for words in carried if self.catalog.markets(words[1:])) >= max(5, 10 * whole + 1):
                companies[category] = company
        return companies

    @staticmethod
    def _ending(labels: Sequence[str], words: Sequence[str]) -> tuple[str, str]:
        return label_key(labels[0]) if labels else "", words[-1]

    def _parts(self, item: ParsedName) -> list[str]:
        parts: list[str] = []
        for part in item.parts:
            for pattern in (_SPACE_LABEL, _TIGHT_DASH):
                match = pattern.match(part)
                if match and match.group(1) in self._space_labels:
                    parts.append(match.group(1))
                    part = part[match.end():].strip()
            if (genre := GENRE_FIRST.match(part)) and label_key(genre.group(1)) in self._genres:
                parts.append(genre.group(1))
                part = _once(part[genre.end():])
            if part:
                parts.append(part)
        return parts

    def _is_label(self, part: str) -> bool:
        key = label_key(part)
        return key in self._repeated or key in _COUNTRY_INDEX or key in _AMBIGUOUS_CODES or key in self._genres

    def _apart(self, item: ParsedName) -> tuple[list[str], list[str], list[str], list[str]]:
        """(labels in front, countries behind, the channel's words, notes that are no part of them)."""
        parts = [part for part in self._parts(item) if _name_words(part) or part is item.parts[-1]]
        tail: list[str] = []
        if (len(parts) > 2 and _COUNTRY_INDEX.get(label_key(parts[-1]))
                and self.catalog.markets(_name_words(parts[-2]))):
            tail.append(parts.pop())  # "EX-YU: NICKELODEON | HR", also where many labels stand before Nickelodeon
        labels: list[str] = []
        while len(parts) > 1 and self._is_label(parts[0]):
            labels.append(parts.pop(0))
        while len(parts) > 1 and _COUNTRY_INDEX.get(label_key(parts[-1])):
            tail.append(parts.pop())
        words = list(_name_words(" ".join(parts)))
        opening = {note for note in item.opening if labels and self._is_label(note)}
        behind: list[str] = []
        for note in item.notes:
            key = label_key(note)
            note_words = _name_words(note)
            if key in _IGNORED_NOTES or not note_words or len(key) == 1 or _SUBTITLES.fullmatch(key):
                continue
            if _COUNTRY_INDEX.get(key):
                tail.append(note)
            elif note in opening:  # "(MX) (IZ) Canal 5", "CA (Asian) ARY News"
                behind.append(note)
            else:  # "(West)", "(Phoenix)": part of which channel it is
                words.extend(note_words)
        return labels, tail, words, behind

    def _labels_and_words(
        self, item: ParsedName,
    ) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
        labels, tail, words, behind = self._apart(item)
        if len(words) > 1 and self._ending(labels, words) in self._endings and not self.catalog.markets(words):
            words.pop()
        brand = [part for part in (*labels, *behind)
                 if label_key(part) != "tv" and not known_markets(label_key(part))][-1:]
        brand = brand or [part for part in map(_behind_the_country, labels) if part][-1:]
        joined = tuple(_name_words(" ".join(brand))) + tuple(words) if brand else ()
        front = next(filter(None, (known_markets(label_key(part)) for part in reversed(labels))), ())
        languages = _LANGUAGE_NOTES.get(front[0], ()) if len(front) == 1 else ()
        spoken = [part for part in tail if label_key(part) in languages and part not in item.opening]
        places = [part for part in tail if part not in spoken]
        return (tuple(label_key(part) for part in (*places, *reversed(labels), *spoken, *behind)),
                tuple(words), joined)

    # -- reading -----------------------------------------------------------
    def _settle(self, label: str, evidence: LabelEvidence) -> tuple[str, ...]:
        known = self._defined.get(label) or known_markets(label)
        return _settle_known(known, label, evidence, self.catalog.sizes)

    def _label_markets(self, labels: Sequence[str], category: str) -> tuple[tuple[str, ...], str]:
        for label in labels:  # nearest to the channel name first
            found = self._settle(label, self.labels.get(label, LabelEvidence()))
            if category in _COUNTRY_INDEX and _COUNTRY_INDEX[category] == known_markets(label):
                return known_markets(label), "label"  # "MY" in "MALAYSIA", whatever it is elsewhere
            if not found or found != (self._defined.get(label) or known_markets(label)):
                # A private code may mean different things in different categories.
                pair = self.pairs.get((label, category), LabelEvidence())
                found = (self._settle(label, pair) if pair.clear else ()) or found
            if found:
                return found, "label"
        return (), ""

    def read(self, name: str, category: str) -> ChannelReading:
        item = split_name(name)
        labels, words, joined = self._labels_and_words(item)
        category_label = label_key(category)
        markets, evidence = self._label_markets(labels, category_label)
        if not markets:
            known = self._category_markets(category)
            markets = _settle_known(
                known, category_label, self.categories.get(category_label, LabelEvidence()),
                self.catalog.sizes)
            evidence = ("category" if known == markets else "learned-category") if markets else ""
            for label in labels:
                shared = tuple(m for m in _AMBIGUOUS_CODES.get(label, ()) if m in markets)
                if shared:
                    markets, evidence = shared, "label"
        elsewhere: tuple[str, ...] = ()
        coded = [label for label in labels if known_markets(label)]
        own = self._country_of_category(category) if evidence == "label" or len(markets) > 1 else ""
        if own and all(self._may_mean(label, own, category) for label in coded):
            # "GOLD| TV 2" in "NORWAY GOLD": a private label shared by several
            # countries means the one its category names, unless the channels
            # themselves say otherwise. So may "AU" in "AUSTRIA HD".
            label = (coded or labels or [category_label])[0]
            pair = self.pairs.get((label, category_label), LabelEvidence())
            if markets != (own,) and _settle_known((own,), label, pair, self.catalog.sizes) == (own,):
                foreign = coded and not any(_close(own, market) for market in markets)
                markets, elsewhere = (own,), () if own in markets or foreign else markets
        home: tuple[str, ...] = ()
        beside = [label for label in map(label_key, item.opening) if _COUNTRY_INDEX.get(label)]
        front = [label for label in labels if label not in beside and known_markets(label)]
        if beside and front:
            home = self._label_markets(front[-1:], category_label)[0]
            home = home if len(home) == 1 and home != markets else ()
        sold_in = () if beside else self._sold_in(item, markets, words, category)
        # "HD+" is mostly picture quality, but "Nick HD+" is also a channel of its own.
        unsigned = _QUALITY_PLUS.sub(r"\1", _plain(name))
        without_plus = (
            self._labels_and_words(split_name(unsigned))[1] if unsigned != _plain(name) else ())
        quality = frozenset(_words(_plain(name))) & (_HIGH_QUALITY | {"east"})
        preferred = ()
        if len(markets) > 1:  # "LAT - CARACOL" in "|AM| COLOMBIA"
            preferred = tuple(m for m in self._category_markets(category) if m in markets)
            if len(preferred) != 1:  # "LAT| MEXICO"
                preferred = tuple(m for m in (self._country_of_category(category),) if m in markets)
        about = {*labels, *(word for label in labels for word in label.split()), *category_label.split()}
        named = any(set(known_markets(word)) & set(markets) for word in about)
        opening = {label_key(note) for note in item.opening}  # "US (TUBI) Lone Star" is Lone Star
        return ChannelReading(
            labels, words, joined, markets, evidence, quality,
            preferred if len(preferred) == 1 else (),
            named=named,
            unique_only=(
                bool(about & _NO_FEED_WORDS) and not set(words) & _NO_FEED_WORDS
                and not any(known_markets(label) for label in labels)),
            shared_initials=(
                evidence.endswith("category") and not named and "".join(words) in self._shared_initials),
            no_guide="radio" in about or bool(_HEADING.match(str(name or ""))),
            elsewhere=elsewhere, home=home, without_plus=without_plus if without_plus != words else (),
            resold=bool(sold_in) and not any(_close(mine, theirs) for mine in markets for theirs in sold_in),
            editions=_editions((*home, *markets), about, words),
            branded=any(  # but "Sport | Ar: Abu Dhabi Sports 1" only says what kind of channel it is
                len(label) > 3 and label not in opening and not GENERIC_WORDS.issuperset(label.split())
                and not self._label_markets((label,), category_label)[0] for label in labels),
            carried=words[1:] if words and words[0] == self._companies.get(category_label) else (),
            in_europe=words[:-1] if words[-1:] and words[-1] in _FOR_EUROPE and (
                markets == (_INDIA,) or not markets and about & _NEAR_INDIA) else ())

    def _sold_in(
        self, item: ParsedName, markets: Sequence[str], words: Collection[str], category: str,
    ) -> tuple[str, ...]:
        """The countries a category names, when a mark behind the code tells who sells the channel there.

        "IN (TO) Zee Cinema" in "US | Entertainment", "FR (C+CAR) TF1" in
        "AFRICA | CARIBBEAN". A name with the place in it, "FR (C+CAR) Trace
        Caribbean", leaves no doubt.
        """
        parts = [label_key(part) for part in split_name(category).parts]
        if not any(self._is_label(note) for note in item.opening) or any(
                set(known_markets(part)) & set(markets) or set(part.split()) & set(words) for part in parts):
            return ()
        return self._category_markets(category)

    def _country_of_category(self, category: str) -> str:
        """The one country a category states: "DE| JOYN", "LAT| MEXICO", "NORWAY GOLD".

        Short words inside a title ("WATCH IT", "AL-MAJD") are not countries.
        """
        parts = [label_key(part) for part in split_name(category).parts]
        lead = ()
        if parts and (parts[0] in self._defined or parts[0] in _COUNTRY_INDEX or parts[0] in _AMBIGUOUS_CODES):
            # "|SA| HAITI": the channels in all "SA" categories say what SA means.
            codes = self.labels if parts[0] in self.labels else self.category_codes
            lead = self._settle(parts[0], codes.get(parts[0], LabelEvidence()))
        written = {
            _COUNTRY_INDEX[word] for part in parts for word in part.split()
            if len(word) > 3 and len(_COUNTRY_INDEX.get(word, ())) == 1
        }
        if len(written) == 1:
            country = next(iter(written))[0]
            if not lead or country in lead or self._may_mean(parts[0], country, category):
                return country
        return lead[0] if len(lead) == 1 else ""

    def _may_mean(self, code: str, country: str, category: str) -> bool:
        """Whether a code stands for the country its category writes out, though it is another one's.

        "AU" begins AUSTRIA as well, and a small country's channels often carry
        their larger neighbour's code: "GR" in "ΚΥΠΡΙΑΚΑ". The names behind it
        decide, for "DE: ARD" in "DENMARK" is German all the same.
        """
        written = [word for word in label_key(category).split()
                   if len(word) > 3 and _COUNTRY_INDEX.get(word) == (country,)]
        names = self.pairs.get((code, label_key(category)), LabelEvidence()).exclusives
        mine, usual = names.get(country, 0), sum(names.get(market, 0) for market in known_markets(code))
        if any(word.startswith(code) for word in written):
            return mine > usual or not usual
        return bool(written) and mine > usual and any(
            market in _NEIGHBOUR_OF.get(country, ()) for market in known_markets(code))

    def _category_markets(self, category: str) -> tuple[str, ...]:
        """The country a category names: "SPORTS | UK SPORTS", "|EU| BELGIUM VL"."""
        found = known_markets(label_key(category))
        for part in reversed(split_name(category).parts):
            if found:
                break
            key = label_key(part)
            code = len(key) <= 3 and key in self.labels  # "AR| BEIN SPORTS"
            if code or known_markets(key):
                found = self._settle(
                    key, self.labels[key] if code else self.category_codes.get(key, LabelEvidence()))
        return found

    def wrong_country(self, name: str, category: str, epg_id: str) -> tuple[str, ...]:
        """Better guides for a channel whose guide is another country's."""
        return self.foreign_guide(name, category, epg_id)[0]

    def foreign_guide(self, name: str, category: str, epg_id: str) -> tuple[tuple[str, ...], bool]:
        """(better guides, whether the present one may stay) for a machine's choice.

        Nothing changes unless the row's label or category names its country
        and neither of them names the present guide's. The row's own country's
        guide is always better. Without one, another country's stays when it is
        the same channel: in a neighbour's feed, in North America, for a
        worldwide channel, or when no other country knows the name.
        """
        current = guide_market(epg_id)
        reading = self.read(name, category)
        if not current or reading.evidence not in {"label", "category"} or reading.resold:
            return (), True
        mine = {*reading.markets, *reading.home}
        mine.update(_SHARED_BROADCAST[m] for m in reading.markets if m in _SHARED_BROADCAST)
        if current in mine or any(
            current in known_markets(word) and word != "america"  # "America TV" is in Argentina
            for word in (*_words(_plain(name)), *_words(_plain(category)))
        ):
            return self._of_the_labels_country(name, category, reading, epg_id), True
        from_category = self._category_markets(category)
        agree = not from_category or any(
            _close(own, other) for own in reading.markets for other in from_category)
        if not agree:  # two countries fit; it is a third one's guide
            mine.update(from_category)
        stays = (
            not (reading.named or reading.home)
            or any(_close(current, own) for own in mine)
            or current in _NORTH_AMERICA and any(
                _NORTH_AMERICA & set(known_markets(word)) for word in (*mine, *_words(_plain(name))))
            or epg_id in self.catalog.worldwide(reading.words, reading.markets)
            or self._known_there_only(reading.words, mine, epg_id)
        )
        better = self.candidates(reading) if agree else ()
        if stays:
            better = tuple(found for found in better if guide_market(found) in mine)
        return better, stays

    def _of_the_labels_country(self, name: str, category: str, reading: ChannelReading, epg_id: str) -> tuple[str, ...]:
        """The channel's own guides, where another country's was let in by nothing but a language.

        "UK-Colors Gujarati" and "MY Colors Tamil" have listings in Britain and
        Malaysia, and every country's Colors Tamil says Tamil. "US France 24
        (Arabic)" isn't America's France 24, which doesn't say Arabic.
        """
        current = guide_market(epg_id)
        own = () if current in {*reading.markets, *reading.home} else self._own_candidates(reading)
        if not own or reading.evidence != "label" or len(reading.markets) != 1:
            return ()
        foreign = {word for word in _words(_plain(name)) if current in known_markets(word)}
        only_a_language = foreign and foreign <= {*reading.words} & self._words_of(own[0]) & self._words_of(epg_id)
        return own if only_a_language or self._named_exactly(name, category, reading, own[0], epg_id) else ()

    def _known_there_only(self, words: Sequence[str], mine: Collection[str], epg_id: str) -> bool:
        """Whether this guide's country is the only one with a channel of this name.

        "NL: Zee Cinema" is India's channel wherever it is sold. "Family HD" or
        "TV 4" is too general a name to prove that, and "beIN SPORTS 7" isn't
        America's, which has a beIN SPORTS of its own.
        """
        current = guide_market(epg_id)
        name = "".join(words)
        if epg_id not in self.catalog.exact.get(name, {}).get(current, ()):
            return False
        distinctive = len("".join(
            word for word in words if word not in _GENERIC and not any(map(str.isdigit, word))))
        plain = [word for word in words if not word.isdigit()]
        return (
            (distinctive >= 4 or distinctive == 3 and len(name) >= 8)
            and all(_close(current, market) for market in self.catalog.markets_like(words))
            and (len(plain) == len(words) or not any(
                self.catalog.family(market, plain) or self.catalog.also_named(market, plain) for market in mine))
        )

    def candidates(self, reading: ChannelReading) -> tuple[str, ...]:
        """Guides with this whole name, best first: the own country's, then the
        free streaming channel's, and for a channel that is the same everywhere
        also a few other countries'."""
        if reading.no_guide or reading.shared_initials:
            return ()
        markets = () if reading.resold else reading.markets
        own = () if reading.resold else (
            *self._language_editions(reading), *self._own_candidates(reading)) or self._in_its_language(reading)[0]
        if _of_bangladesh(reading):
            own = tuple(epg_id for epg_id in own if not _indian_namesake(epg_id))
        own = own or self._american(reading) or self._in_europe(reading)
        names = (reading.joined, reading.words, reading.without_plus)
        streaming = next(filter(None, (
            self.catalog.streaming(words, markets) for words in (names[:1] if reading.branded else names))), ())
        abroad = next(filter(None, (self.catalog.worldwide(words, markets) for words in (*names, reading.carried))), ())
        return tuple(dict.fromkeys((*own, *streaming, *abroad[:_GUIDES_FROM_ABROAD])))

    def _in_europe(self, reading: ChannelReading) -> tuple[str, ...]:
        """India's and Pakistan's channels as Europe gets them: "COLORS.HD.uk" for "IN - COLORS EU".

        India's own Colors has other hours. "PAK - HUM EU" is "HUM.EUROPE.uk".
        Britain may have another channel of a short or general name: its KTV is
        Kent's, not the Tamil one, and its TV One isn't Pakistan's. What half the
        world calls Discovery is Britain's own there as well.
        """
        for name in ((*reading.in_europe, "europe"), reading.in_europe) if reading.in_europe else ():
            own = "".join(
                word for word in name if word not in GENERIC_WORDS | _FOR_EUROPE and not word.isdigit())
            if len(own) < 3 or len("".join(name)) < 5 or len(self.catalog.markets_like(name)) > _COUNTRIES_OF_A_BRAND:
                continue
            if found := self._own_candidates(replace(
                    reading, words=name, joined=name, markets=("uk",), named=True, unique_only=False,
                    preferred=(), home=(), elsewhere=(), without_plus=(), carried=(), in_europe=())):
                return found
        return ()

    def _american(self, reading: ChannelReading) -> tuple[str, ...]:
        """The United States' channel in a list of all Latin America or the Caribbean: "LAT - STARZ ENCORE", "CAR - BET HER".

        Such a channel is the same one on the islands: AWE, TLC, Daystar, MTV and
        four more have the American programmes there to the minute. HBO, ESPN and
        History have others, so no country besides the United States and Canada may
        know the name. Telemundo's channel for Latin America has no coasts. A row
        that also names one country, "LAT - MXC| CINEMA DINAMITA", is that country's.
        """
        if (len(reading.markets) < 3 or reading.preferred or not AMERICAS.issuperset(reading.markets)
                or any(map(str.isdigit, reading.words))):
            return ()
        found = self._own_candidates(replace(
            reading, markets=("us",), named=False, preferred=(), home=(), elsewhere=()))
        words = tuple(word for word in reading.words if word != "pacific")
        if words[:1] and words[0] in _SPANISH_NETWORKS and ("east" in reading.quality or words != reading.words):
            return found
        return tuple(epg_id for epg_id in found if self._only_in_north_america(words) or (
            not self._known_in(words) and self._only_in_north_america(self.catalog.ids[epg_id][1])))

    def _known_in(self, words: Sequence[str]) -> frozenset[str]:
        """The countries whose feed has a channel of this name, today's or another one of its names."""
        return self.catalog.markets_like(words) | {
            market for market in self.catalog.sizes if self.catalog.also_named(market, words)}

    def _only_in_north_america(self, words: Sequence[str]) -> bool:
        """"BET Her" and "3ABN", but no name of general words: "Comedy TV" could be anybody's."""
        own = "".join(word for word in words if word not in _GENERIC)
        known = self._known_in(words)
        return len(own) >= 4 and bool(known) and known <= _NORTH_AMERICA

    def renamed(self, reading: ChannelReading, names: TodaysNames) -> tuple[str, ...]:
        """Guides under another name of the channel: MGM+ for "EPIX", VIJAY TV for "STAR VIJAY" (see ``register_names``).

        A row that doesn't name its one country, or is marked for another one,
        needs a name that no other country has: Madagascar's "MATV" isn't
        the French one, but "MOI et CIE (FR)" is only in Canada.
        """
        markets = reading.home or reading.preferred or reading.markets
        found = {(market, names[market, name]) for market in markets
                 for name in {*map(shortened_names.tokens, (reading.words, reading.joined))} if (market, name) in names}
        if len(found) != 1 or reading.no_guide or reading.unique_only or reading.shared_initials or reading.resold:
            return ()
        market, name = next(iter(found))
        in_its_country = reading.named and len(markets) == 1 and all(
            market in (known_markets(label) or markets) for label in reading.labels)
        if not (in_its_country or name.only_here):
            return ()
        return self.listed_as(reading, market, name)

    def listed_as(self, reading: ChannelReading, market: str, name: TodaysName) -> tuple[str, ...]:
        """The country's guides under each of these names, best first.

        "Шансон.ТВ.International" has other hours than "SHANSON TV", so a row
        gets the edition for abroad only when it says so.
        """
        found = dict.fromkeys(epg_id for words in (name.words, *name.further) if words for epg_id in self._own_candidates(
            replace(reading, words=words, joined=words, without_plus=(), markets=(market,), preferred=(), home=(),
                    elsewhere=())))
        return tuple(epg_id for epg_id in found if "international" in reading.words
                     or "international" not in _words(epg_id.replace(".", " ")))

    def _shortened(self, reading: ChannelReading) -> frozenset[str]:
        """"SKY SPORTS PL" is "SkySp.PL.HD" in the guides.

        Only when the row itself names its country, because a short name fits
        something in most countries.
        """
        if len(reading.markets) != 1 or not reading.named or reading.unique_only:
            return frozenset()
        return next(filter(None, (
            self.catalog.shortened(reading.markets[0], words)
            for words in dict.fromkeys((reading.joined, reading.words, reading.carried)) if words)), frozenset())

    def _nearly(self, reading: ChannelReading) -> frozenset[str]:
        """The same words in another order, with one typing mistake, or one of them as its first letter.

        Only when the row itself names its country, as for ``_shortened``.
        """
        if len(reading.markets) != 1 or not reading.named or reading.unique_only:
            return frozenset()
        market, names = reading.markets[0], [name for name in dict.fromkeys(
            (reading.joined, reading.words, reading.carried)) if name]
        return next(filter(None, (
            *(self.catalog.reordered(market, name) for name in names),
            *(self.catalog.misspelled(market, name) for name in names if not reading.branded),
            *(self.catalog.initialled(market, name) for name in names if not reading.branded))), frozenset())

    def alike(self, reading: ChannelReading) -> tuple[tuple[str, ...], ...]:
        """Each country's listings of the name, best first, when several countries of the row's area have it.

        "LAT - FORO TV" stands in Mexico's guide and in El Salvador's. Only
        the programmes can tell whether that is one channel.
        """
        if (reading.no_guide or reading.unique_only or reading.resold
                or reading.home or "east" in reading.quality):  # Canada's Cinelatino and America's Univision East
            return ()
        for words in (reading.joined, reading.words, reading.without_plus, reading.carried):
            if all(word.isdigit() or word in GENERIC_WORDS for word in words):  # "Extra", but not "Pink Extra"
                continue
            for tier in (reading.preferred, reading.markets):
                listed = [ids for market in tier if (
                    ids := self.catalog.family(market, words) | self.catalog.also_named(market, words))]
                if listed:
                    return tuple(
                        tuple(sorted(ids, key=lambda epg_id: _variant_order(epg_id, reading))) for ids in listed
                    ) if len(listed) > 1 else ()
        return ()

    def _sounding(self, reading: ChannelReading) -> frozenset[str]:
        """"PERVIY KANAL" is "Первый.канал.(Россия).[RU].ua" in the guides, and "KESHET 12" is "קשת.il".

        A channel that comes from elsewhere is the same one only when no other
        country has the name: "viju History", but not "Animal Planet".
        """
        if len(reading.markets) != 1 or not reading.named or reading.unique_only:
            return frozenset()
        market = reading.markets[0]
        if market == hebrew_names.MARKET:
            return next(filter(None, map(self.catalog.israeli, (reading.joined, reading.words, reading.carried))), frozenset())
        names = [name for name in dict.fromkeys((
            reading.joined, reading.words, reading.without_plus,
            *map(cyrillic_names.present_name, (reading.joined, reading.words)))) if name]
        only_here = [name for name in names if market in _WHERE_RECEIVED and not self.catalog.markets(name)]
        return next(filter(None, (
            self.catalog.sounding(country, name)
            for country, choice in ((market, names), (_RECEIVED_FROM_ELSEWHERE, only_here)) for name in choice)), frozenset())

    def _language_editions(self, reading: ChannelReading) -> tuple[str, ...]:
        """The network's channels in the row's language: "COLORS.KANNADA.HD.in"."""
        found = {
            epg_id for market in (*reading.home, *reading.markets) for form in reading.editions
            for end in range(1, len(reading.words) + 1)
            for words in [(*reading.words[:end], form, *reading.words[end:])]
            for epg_id in self.catalog.family(market, words) | self.catalog.also_named(market, words)}
        return tuple(sorted(found, key=lambda epg_id: _variant_order(epg_id, reading)))

    def _in_its_language(self, reading: ChannelReading) -> list[tuple[str, ...]]:
        """The network's listings when the channel's own name says a language; see ``by_language``."""
        market = _INDIA if _INDIA in {*reading.home, *reading.markets} else ""
        return [tuple(sorted(found, key=lambda epg_id: _variant_order(epg_id, reading)))
                for found in self.catalog.by_language(market, reading.words)]

    def own_listing(self, name: str, category: str, epg_id: str) -> OwnListing:
        """Whether a machine's choice from the row's own country is a neighbour's.

        "UK: Discovery Turbo" on Discovery's, "IN-KN | Colors" on the Hindi
        channel's although there is a Colors Kannada, "Bangla Vision" on Channel
        Vision's. Names can't tell whether a language has its own programmes
        (Colors) or not (Nick); that is for the caller to compare.
        """
        reading = self.read(name, category)
        mine, current = {*reading.markets, *reading.home}, guide_market(epg_id)
        parsed = parse_guide_id(epg_id, by_capitals=True)
        if reading.resold or reading.no_guide or current and parsed is None:
            return OwnListing()
        guide = parsed[1] if parsed else ()
        if not mine and self._joined_by_chance(reading.words, guide):
            return OwnListing(stays=False)
        if reading.evidence not in {"label", "category"} or current and current not in mine:
            return OwnListing()
        if _of_bangladesh(reading) and _indian_namesake(epg_id):
            return OwnListing(stays=False)
        same = self.catalog.same_name(epg_id) | {epg_id}
        if editions := self._language_editions(reading):
            return OwnListing(() if same & {*editions} else editions)
        said = named_language.languages(current, reading.words)
        listed = named_language.languages(current, guide, joined=True)
        if said and not said & listed:
            own, others, plain = self._in_its_language(reading)
            if not listed and named_language.same_network(
                    named_language.without_language(current, reading.words), guide, spare=("tv", "news")):
                return OwnListing(own, siblings=others)  # "Aaj Tak Hindi News" on Aaj Tak's
            return OwnListing(own or plain, stays=False, siblings=tuple(
                found for found in (*others, *plain) if found not in same) if same & {*others} else ())
        own = self._own_candidates(reading)
        if same & {*own}:
            return OwnListing()
        if _only_a_number_in_common(reading.words, guide) or parsed and station_names.misleading(*parsed):
            return OwnListing(own, stays=False)  # "ICI.Tele.ca2" isn't Radio-Canada's ICI Télé
        if own and self._named_exactly(name, category, reading, own[0], epg_id):
            return OwnListing(own)
        row, guide = (shortened_names.tokens(words) for words in (reading.words, guide))
        if shortened_names.same_channel(row, guide, generic=(), spare={"tv", "channel"}, slack=2):
            return OwnListing()
        letters = "".join(guide)
        lacks = any(
            len(word) > 1 and word not in GENERIC_WORDS and word not in letters
            and not any(shortened_names.may_stand_for(other, word, generic=GENERIC_WORDS) for other in guide)
            for word in row)
        return OwnListing(own if lacks else ())

    def _words_of(self, epg_id: str) -> set[str]:
        """Every word of a listing's name, "HQ" and "Arabic" too, Greek ones also in Latin letters."""
        plain = _words(_plain(_name_and_market(epg_id)[0]).replace(".", " "))
        return {*plain, *(parse_guide_id(epg_id, by_capitals=True) or ("", ()))[1],
                *(word for name in greek_names.in_latin(plain) for word in name)}

    def _named_exactly(self, name: str, category: str, reading: ChannelReading, own: str, present: str) -> bool:
        """Whether the channel's own listing has its very name while the present one's says less, or more.

        Less: "B4U Music" on "B4U Canada", "CBS Sports HQ" on "CBS Sports Network".
        More: a Polish "Discovery" on "Discovery HD (niem.)", the German edition,
        "MTV [SUB FI]" on "MTV Sub". Whether they really are two channels, the
        programmes tell.
        """
        market, (_, guide) = guide_market(present), parse_guide_id(present, by_capitals=True) or ("", ())
        mine, technical = self._words_of(own), {*_words(_plain(name))} & {"4k", "uhd", "hq"}
        if any(only & mine and not only & technical for only in ({"4k", "uhd"}, {"hq"})):
            return False  # "CBS Sports HD" isn't CBS Sports HQ

        def told(word: str, listed: Collection[str]) -> bool:
            """Whether a list of words has this one, perhaps shortened, or it only names the guide's country."""
            return word in "".join(listed) or market in known_markets(word) or any(
                shortened_names.may_stand_for(*pair, generic=GENERIC_WORDS)
                for other in listed for pair in ((word, other), (other, word)))

        same_words = shortened_names.same_channel(  # "SkySp PL" is Sky Sports Premier League
            shortened_names.tokens(reading.words), shortened_names.tokens(guide), generic=(), slack=2)
        labels = _words(" ".join(reading.labels))
        said = {*({"hq"} & technical), *(() if same_words else reading.words),
                *(word for word in labels if len(word) > 3 and word not in GENERIC_WORDS)}
        if any(word in mine and not told(word, guide) for word in said):
            return True
        known, spare = {*reading.words, *reading.joined, *labels, *_words(_plain(category))}, _QUALITY | GENERIC_WORDS
        return not same_words and guide_market(own) == market and mine - spare == {*reading.words} - spare and any(
            word not in spare and not word.isdigit() and not told(word, known) for word in guide)

    def _joined_by_chance(self, words: Sequence[str], guide: Sequence[str]) -> bool:
        """Whether a guide fits a row of an unknown country only by a number or a word of many countries.

        What stands in front of the name isn't known either: "CRI: Star 4K" is
        not Canada's Star, and "BD_CHANNEL 24" not India's TV24.
        """
        row, listed = (tuple(word for word in shortened_names.tokens(name) if word not in _TV_WORDS)
                       for name in (words, guide))
        return len(row) == 2 and row[1:] == listed and not known_markets(row[0]) and (
            listed[0].isdigit() or len(self.catalog.markets_like(listed)) > 1)

    def _own_candidates(self, reading: ChannelReading) -> tuple[str, ...]:
        """Same-country guides with this whole name, best variant first."""
        markets = reading.markets
        if reading.unique_only and self.catalog.markets_like(reading.words) != frozenset(markets):
            return ()
        about = _COUNTRY_INDEX.get(" ".join(reading.words), ())
        if about and set(about) & {*markets, *reading.home} or about and not markets:
            return ()  # "##### SY - SYRIA #####" is a heading, not Syria TV
        # Half a continent has a "Canal 7"; the row must name its country.
        numbered = all(w.isdigit() or w in _GENERIC | {"canal", "kanal"} for w in reading.words)
        if numbered and len(markets) > 1:
            markets = ()
        names = [reading.joined, reading.words, reading.without_plus, reading.carried]
        if len(reading.words) > 2 and reading.words[-1] == _initials(reading.words[:-1]):
            names.append(reading.words[:-1])  # "Turner Classic Movies TCM"
        # Their feed writes "REN TV International" in Latin letters, and "РЕН ТВ" in its own.
        if (_WHERE_RECEIVED | {hebrew_names.MARKET}).issuperset(markets) and (found := self._sounding(reading)):
            return tuple(sorted(found, key=lambda epg_id: _variant_order(epg_id, reading)))
        for words in names:
            shared = [_SHARED_BROADCAST[m] for m in markets
                      if m in _SHARED_BROADCAST and reading.named]
            for tier in (reading.home, reading.preferred, markets, shared):
                own = {m: self.catalog.family(m, words) for m in tier}
                also = {m: self.catalog.also_named(m, words) for m in tier}
                found = [m for m in tier if own[m]] or [m for m in tier if also[m]]
                # "ESPN.Caribbean.jm" is the whole area's, "Canal.ESPN.(República.Dominicana).do" isn't.
                areas = {word for word, area in _AREA_WORDS.items() if area == tier and word not in "".join(words)}
                found = [m for m in tier for epg_id in own[m] | also[m]
                         if areas & {*_words(epg_id.replace(".", " "))}][:1] or found
                if len(found) > 1:
                    return ()  # the same name in two of the area's countries
                if len(tier) > 1 and any(_own_edition(epg_id) for m in found for epg_id in own[m] | also[m]):
                    return ()  # "Multimedios (Costa Rica)" is that country's edition
                if found:
                    # The own country may write the name shorter: "Discovery.Turbo.ie", "Disc.Turbo.uk".
                    return tuple(dict.fromkeys(
                        epg_id for ids in (
                            own[found[0]], also[found[0]], self._shortened(reading) if tier is shared else ())
                        for epg_id in sorted(ids, key=lambda epg_id: _variant_order(epg_id, reading))))
        # "Sat 1 Austria" is "SAT.1.at" there. "Sky Sport Italia" isn't "Sky.Sport.4K.it".
        own = reading.words[-1:] and _COUNTRY_INDEX.get(reading.words[-1])
        if len(markets) == 1 and own == tuple(markets) and reading.words[-1] in _LANDS:
            family = [epg_id for epg_id in self.catalog.family(markets[0], reading.words[:-1])
                      if reading.quality & {"4k", "uhd"} or not {"4k", "uhd"} & {*_words(epg_id.replace(".", " "))}]
            if len({tuple(word for word in _words(epg_id.replace(".", " ")) if word not in _QUALITY) for epg_id in family}) == 1:
                return tuple(sorted(family, key=lambda epg_id: _variant_order(epg_id, reading)))
        # Belgium's feed is the only one with "WDR Köln": same channel, so its
        # guide is right in a German category too. "Sky Sport Austria 1" stands
        # in Germany's alone, and its name leaves no doubt whose it is.
        told = len(markets) == 1 and any(
            word in _LANDS and _COUNTRY_INDEX.get(word) == tuple(markets) for word in reading.words)
        only = self.catalog.markets_like(reading.words)
        if len(only) == 1 and (only == {*reading.elsewhere} or told and only <= {*_NEIGHBOUR_OF.get(markets[0], ())}):
            return tuple(sorted(
                self.catalog.family(next(iter(only)), reading.words),
                key=lambda epg_id: _variant_order(epg_id, reading)))
        if found := self._shortened(reading) or self._nearly(reading):
            return tuple(sorted(found, key=lambda epg_id: _variant_order(epg_id, reading)))
        return broadcaster_listing.guides(
            reading.joined or reading.words, reading.markets, self.catalog.broadcaster,
            elsewhere=self.catalog.broadcaster_elsewhere)


def profiles_by_server(
    rows: Iterable[tuple[str, str, str]], catalog: GuideCatalog,
) -> dict[str, ListProfile]:
    """One profile per provider from (server, channel name, category) rows."""
    by_server: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for server_id, name, category in rows:
        by_server[server_id].append((name, category))
    return {server_id: ListProfile(items, catalog) for server_id, items in by_server.items()}


def _of_bangladesh(reading: ChannelReading) -> bool:
    """Whether a row is one of Bangladesh's stations, which stand among the Bengali channels of India."""
    return (bool({"bangla", "bengali"} & {*reading.editions, *reading.words}) or reading.words[:1] == ("bd",)) and (
        named_language.bangladeshi(reading.words))


def _indian_namesake(epg_id: str) -> bool:
    """An Indian listing that isn't Bengali: "NTV.in" is a Telugu channel's."""
    market, words = parse_guide_id(epg_id, by_capitals=True) or ("", ())
    return market == _INDIA and "bengali" not in named_language.languages(market, words, joined=True)


def _only_a_number_in_common(words: Sequence[str], guide: Sequence[str]) -> bool:
    """"CZ - SPORT 1" on "1TV.cz": the name says what the channel shows, the guide's doesn't."""
    row, listed = ({*shortened_names.tokens(name)} - _TV_WORDS for name in (words, guide))
    numbers = {word for word in row if word.isdigit()}
    return bool(numbers) and listed == numbers and bool(row - numbers) and _TOPICS.issuperset(row - numbers)


def _variant_order(epg_id: str, reading: ChannelReading) -> tuple[bool, int, bool, bool, bool, int, str]:
    """Same coast first, then no separate 4K feed for an ordinary channel, then HD."""
    guide = frozenset(_words(epg_id.replace(".", " "))) & (_HIGH_QUALITY | {"east"})
    return (
        epg_id.casefold().endswith("[ua-ru].ua"),  # Ukraine's own channel with Russian titles
        hebrew_names.rank(epg_id),
        ("east" in guide) != ("east" in reading.quality),
        bool(guide & {"4k", "uhd"}) and not reading.quality & {"4k", "uhd"},
        bool(guide - {"east"}) != bool(reading.quality - {"east"}),
        len(epg_id), epg_id,
    )
