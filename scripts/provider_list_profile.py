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

import html
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from copy import copy
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache
from itertools import pairwise
from typing import Any, NamedTuple

try:
    from . import (
        broadcaster_listing, cyrillic_names, east_asian_names, edition_names, greek_names, hebrew_names, home_country,
        initials, named_language, network_names, other_words, shortened_names, station_names, worldwide_channels)
except ImportError:  # run as a script
    import broadcaster_listing
    import cyrillic_names
    import east_asian_names
    import edition_names
    import greek_names
    import hebrew_names
    import home_country
    import initials
    import named_language
    import network_names
    import other_words
    import shortened_names
    import station_names
    import worldwide_channels

METHOD = "learned-list-same-country-whole-name"
# How many other countries' listings of a worldwide channel are worth loading.
_GUIDES_FROM_ABROAD = 6
POLICY_VERSION = 1
# The same names are taken apart in every step of a build: how many of them to remember.
_REMEMBERED = 200_000

# --- Countries -------------------------------------------------------------
# Market -> codes, English names, native names and adjectives seen as labels.
# Codes that providers use for different countries are in _AMBIGUOUS_CODES.
_COUNTRY_WORDS: Mapping[str, str] = {
    "us": "us usa united-states america american",
    "uk": "uk gb gbr eng england britain british united-kingdom scotland wales",
    "ie": "ie irl ire ireland irish",
    "ca": "ca can canada canadian",
    "in": "in ind india indian bharat hindi punjabi tamil telugu malayalam kannada marathi gujarati bengali "
          "bhojpuri odia oriya assam assamese haryanvi",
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
    "cis": "blr belarus belarusian беларусь kz kaz kazakhstan kazakh казахстан kg kgz kyrgyzstan moldova молдова",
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
    "dstv": ("za", "ng", "ke"), "azam": ("ke",),  # Tanzania, Uganda and Kenya; only Kenya has a guide
    "latin": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    "latino": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    "lat": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    "latam": ("mx", "ar", "co", "cl", "pe", "ec", "uy", "cr", "pa", "sv", "do"),
    **dict.fromkeys(("caribbean", "carribean", "carribbean", "carib"), ("jm", "bb", "do")),
}
# The countries of an area that share its language come first: Slovenia's HBO has other programmes than the one of
# its neighbours, and what the Dominican Republic gets is in Spanish.
_ONE_LANGUAGE = ("rs", "hr", "ba", "me"), ("jm", "bb", "tt")
# Jamaica, Barbados and Trinidad get the same channels: of 45 that two of their guides have, 38 show the same.
# So the listing of one of them will do where the others say nothing.
ISLANDS = frozenset({"jm", "bb", "tt"})
# The last seven are only in the second source (``more_countries``).
AMERICAS = frozenset({"us", "ca", *_AREA_WORDS["latin"], *_AREA_WORDS["carib"], "tt", "hn", "gt", "bo", "py", "ve", "pr"})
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
    "hrvatska croatia srbija serbia bosna bulgaria hungary magyar slovensko cesko cyprus canada brasil "
    "argentina chile colombia ecuador mexico peru uruguay".split())
# The same of countries whose channels may have it in their own name: "CNN Philippines", "ABC Australia", "DD India".
# It says nothing more where the whole name is no channel's ("Mnet Japan", "TV3 Ghana").
_LANDS_IN_NAMES = frozenset((
    "japan", "korea", "taiwan", "china", "india", "pakistan", "malaysia", "singapore", "philippines", "indonesia",
    "thailand", "vietnam", "australia", "new zealand", "south africa", "hong kong", "nigeria", "kenya", "ghana",
    "israel", "estonia", "latvia", "latvija", "lithuania", "lietuva", "iceland"))
_PARTNERS_THERE = frozenset({"abc", "cnbc", "cnn", "ndtv"})  # "CNBC Indonesia" is made there, CNBC isn't
# The one language of these countries says as little behind a name: "Nickelodeon Português [PT]", "AR - HODHOD ARABIC".
_OWN_LANGUAGE: Mapping[str, frozenset[str]] = {"pt": frozenset({"portugues"}), "ae": frozenset({"arabic"})}
# Words that one side writes and the other leaves out: "MLB" and "MLB Network", "A&E" and "A&E USA". A language
# is none of them ("Colors Tamil"), nor is "plus" ("AMC+"). Nor is one a "channel" and the other a "network":
# Canada's Weather Network isn't the Weather Channel.
_LEFT_OUT = frozenset({"tv", "channel"}), frozenset({"tv", "channel", "network"})
# Countries whose channels' names often open with "canal" or an article, which lists leave out or add.
_ROMANCE = frozenset("ar bo br cl co cr do ec es fr gt hn it mx pa pe pt py sv uy ve".split())
_OPENINGS = frozenset("canal el la las le les los il o".split())
# Words that make a longer name another channel's.
_SAYS_MORE = frozenset({
    "pacific", "alt", "overflow", "radio", "stream", *_ELSEWHERE, *_COUNTRY_WORDS["in"].split()[4:],
    "urdu", "bangla", "bhojpuri", "odia", "assam", "arabic", "english", "spanish", "espanol", "deportes"})
_AT_HOME: Mapping[str, frozenset[str]] = {
    "us": frozenset({"us", "usa", "america", "american"}), "uk": frozenset({"uk", "british"}),
    "ca": frozenset({"canada", "canadian"}), "in": frozenset({"india"}), "au": frozenset({"australia"}),
    **{market: frozenset(words.split()) & _LANDS for market, words in _COUNTRY_WORDS.items()
       if market not in {"us", "uk", "ca", "in", "au"}},
}
# Settled by learning, or else by the category the channel is in.
_AMBIGUOUS_CODES: Mapping[str, tuple[str, ...]] = {"ar": ("ae", "ar"), "sw": ("se", "ch")}
# Countries EPGShare has no feed for. A list's Pakistani channels may still
# turn out to be known elsewhere ("HUM EUROPE" in the UK feed), but only a name
# that exists nowhere else proves it; "Cartoon Network" there is another edition.
_NO_FEED_WORDS = frozenset(
    "pk pak pakistan pakistani ir iran iranian persian afg afghanistan afghan "
    "bd bangladesh lk lanka np nepal nepali kh cambodia cambodian khmer laos myanmar burma burmese "
    "mongolia mongolian mk mkd macedonia macedonian armenia armenian "
    "az azerbaijan georgia georgian ee estonia estonian somali somalia "
    "suriname uganda uga ghana gha tanzania tza ethiopia eth zambia zimbabwe rwanda malawi".split())
# Broadcasters of India and Pakistan send one edition to Britain and the rest of
# Europe, and Britain's feed lists it: "COLORS EU", "GEO TV EU", "PTC PUNJABI UK".
_FOR_EUROPE = frozenset({"eu", "europe", "uk"})
# Another edition goes to North America: "PAK - ARY DIGITAL (NA)", "GEO TV USA".
_FOR_AMERICA = frozenset({"na", "usa"})
_NEAR_INDIA = frozenset("pk pak pakistan pakistani bd bangladesh lk lanka np nepal nepali".split())
# What tells that a row in America is one of their channels.
_SOUTH_ASIAN = _NEAR_INDIA | frozenset(
    "in ind india indian asian desi hindi urdu punjabi tamil telugu malayalam kannada marathi gujarati bengali bangla "
    "odia oriya assamese sinhala bangladeshi lankan".split())
ARAB = "ae"  # the one feed of the Arab countries
# Which of them a label names: "MOR" is Morocco. "ARABIC" says nothing of a country.
_ARAB_COUNTRIES: Mapping[str, str] = {word: code for code, words in {
    "ae": "ae uae emirates", "eg": "eg egypt", "sa": "sa ksa saudi", "qa": "qa qatar", "kw": "kw kuwait", "iq": "iq iraq", "sy": "sy syria",
    "lb": "lb lebanon", "jo": "jo jordan", "ma": "ma mor morocco maroc", "dz": "dz algeria", "tn": "tn tunisia", "ly": "ly libya",
    "om": "om oman", "bh": "bh bahrain", "ye": "ye yemen", "ps": "ps palestine", "sd": "sudan", "mr": "mauritania",
}.items() for word in words.split()}
# Morocco's first channel and Egypt's have one name, which the Arab guides write in two ways: "Al.Aoula.ae" is Morocco's.
_MOROCCO = frozenset("ma mar mor maroc marocain morocco moroccan".split())
# Besides its own stations (``named_language.bangladeshi``) a list for Bangladesh has India's channels.
_BANGLADESH = frozenset({"bd", "bangladesh", "bangladeshi"})
_COUNTRIES_OF_A_BRAND = 12  # Zee TV is in ten feeds, the Discovery Channel in fifty
_A_FAMILY = 8  # so many names of a country begin with one word: "Zee" and "Star" in India, but not "Pogo"
_HAVE_STATIONS = frozenset("abc cbs nbc fox cw pbs ion telemundo univision".split())  # in American cities
# EPGShare publishes the Arab world as one feed under two suffixes.
_MARKET_ALIASES = {"sa": "ae"}
# Ukraine's feed also lists its neighbours' channels and says behind the name
# whose they are: "Дом.кино.[RU].ua", "Беларусь.1.[CIS].ua". "[EU]" is what all
# of them receive from elsewhere, unless the name ends with the country it is
# made for ("TiJi.Россия"). "[UA-RU]" is Ukraine's own with Russian titles.
_FEED_EDITION = re.compile(r"\.?\[(ru|cis|eu)\]\.ua\Z", re.I)
_RECEIVED_FROM_ELSEWHERE, _WHERE_RECEIVED = "eu", frozenset({"ru", "cis", "ua", "by", "kz", "kg"})
# "[CIS]" is Belarus, Kazakhstan and Kyrgyzstan together, whom the second guide source lists one by one.
_LISTED_TOGETHER: Mapping[str, str] = dict.fromkeys(("by", "kz", "kg"), "cis")
_ANY_EDITION = 3  # the last step of ``_learn_sounds``
# Their listings are partly in Cyrillic letters, too, and lists write all of their channels in Latin ones.
_CYRILLIC_BALKANS = frozenset({"bg", "mk", "rs", "ba", "me"})
# A smaller market's catalog mostly repeats its neighbour's channels. While
# learning, a name both carry counts for the larger market only.
_NEIGHBOUR_OF: Mapping[str, tuple[str, ...]] = {
    "ie": ("uk",), "at": ("de",), "ch": ("de", "fr", "it"), "lu": ("de", "fr"), "be": ("fr", "nl"),
    "sk": ("cz",), "cy": ("gr",), "mt": ("it", "uk"), "ng": ("za",), "ke": ("za",),
    "ba": ("rs", "hr"), "sg": ("my",),
}
# Countries of Africa whose guides one of the sources has; the first ones list their neighbours' channels too.
_AFRICA = ("ke", "ng", "za", "gh", "ug", "tz", "zm", "zw", "mw", "mz", "ci", "sn", "mg", "mu")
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
_HIMACHAL = {"hp": "himachal"}
_INDIAN_STATES = frozenset(
    "andhra assam bihar chhattisgarh chattisgarh delhi goa haryana himachal hp jammu jharkhand karnataka kashmir kerala "
    "ladakh maharashtra mp ncr northeast pradesh punjab rajasthan telangana up uttarakhand uttar".split())
# Channels sold in both have one schedule: "US (Hindi) SET Max" is Canada's too. Three big ones repeat their shows at
# other hours in each.
_NORTH_AMERICA = frozenset({"us", "ca"})
_EDITION_IN_EACH = frozenset({"starplus", "sony", "sonytv", "set", "zeetv"})
# These countries' channels have an edition for abroad too, with other hours and partly other programmes: "US (CN) Anhui
# Television". Europe's and the Arab ones are seen there as they are at home.
_EDITIONS_ABROAD = frozenset({"cn", "tw", "hk", "jp", "kr"})
# America gives these names to channels of its own: its TV One isn't Pakistan's, its Mega TV neither the Tamil one nor
# the Greek one, and its MTV not Lebanon's.
_AMERICAN_NAMESAKES = frozenset(
    "mtv tvone megatv newsnation movieplex metv realtv joytv smiletv visiontv primetv todaytv lifetv sonic channelone "
    "citychannel divinetv wintv foxtv ctv ntv set hstv btn".split())
# The same broadcast is also listed next door; used only when the channel's
# own country has no guide of that name.
_SHARED_BROADCAST: Mapping[str, str] = {"uk": "ie", "ie": "uk"}

# --- Words -----------------------------------------------------------------
_HIGH_QUALITY = frozenset({"hd", "fhd", "uhd", "4k", "8k", "hdr", "1080p", "2160p", "720p", "1080i"})
_ULTRA = frozenset({"4k", "uhd"})
# "NOW SPORTS 4K 2" is the second of three channels in 4K, and "NOW SPORTS 2 4K" a picture of Now Sports 2.
_CHANNEL_IN_4K, _BY_NUMBER_IN_4K = re.compile(r"(?i)\b(?:4k|uhd) \d\d?\b"), "channel in 4k"
_COASTS = frozenset({"east", "west"})
_HEIGHTS = frozenset({"480", "576", "720", "1080", "2160"})  # behind the channel's number: "BEIN SPORTS 4 480"
_SPELLED_OUT = frozenset({("full", "hd"), ("full", "uhd"), ("ultra", "fhd")})  # but "V Sport Ultra HD" is a channel
_QUALITY = _HIGH_QUALITY | {
    "sd", "hevc", "h264", "h265", "x264", "x265", "raw", "lq", "hq", "50fps", "60fps", "fps", "576p", "480p",
}
# Bracketed or trailing notes that never change which channel it is.
_IGNORED_NOTES = _QUALITY | {
    "backup", "back up", "local", "multi", "multi sub", "multi audio", "vip", "east", "test", "new", "live", "tv",
    "alt", "main", "low", "source", "original", "orig", "dolby", "premium", "ott", "national", "mobile", "liveevent",
}
_GENERIC = frozenset({
    "tv", "live", "news", "sports", "sport", "movies", "movie", "music", "kids", "cinema", "family",
    "channel", "series", "drama", "comedy", "action", "documentary", "documentaries", "general",
    "entertainment", "religion", "religious", "radio", "local", "test", "event", "events", "world",
    "international", "premium", "hits", "film", "films", "national", "regional", "culture", "info",
    "adult", "adults", "classic", "classics", "english", "backup", "ppv", "one", "plus", "max", "extra",
})
GENERIC_WORDS = _GENERIC | {"canal", "kanal"}
_KINDS = frozenset({"religious", "religion", "general", "entertainment", "documentary", "documentaries"})
_RELIGIOUS = frozenset({"religious"})
# Words behind a name that only say what the channel shows, and what the register calls that.
_SAYS_THE_KIND: Mapping[str, frozenset[str]] = {
    "news": frozenset({"news", "business", "weather"}),
    **dict.fromkeys("movie movies film films cinema".split(), frozenset({"movies"})),
    **dict.fromkeys("kids cartoon cartoons".split(), frozenset({"kids", "animation"})),
    **dict.fromkeys("devotional bhakti religious religion".split(), _RELIGIOUS),
    **dict.fromkeys("documentary documentaries infotainment".split(), frozenset({"documentary", "education", "science"})),
    **dict.fromkeys("sport sports".split(), frozenset({"sports"})),
    "music": frozenset({"music"}),
}
_TOPICS = frozenset(
    "news sport sports movie movies film films cinema music kids series documentary documentaries drama comedy action".split())
# What a country's feed writes behind some names: "Spectrum.News.1.-.Dayton.-.STVA.us2", "DARK.amcchannels.es",
# "ANTENA.3.OTT.pe", and "SPOTV.Prime2(유료).kr" for a pay channel. In South Africa SuperSport OTT is a channel.
_FEED_MARKS: Mapping[str, frozenset[str]] = {
    "us": frozenset({"stva"}), "es": frozenset({"amcchannels"}), "pe": frozenset({"ott"}),
    "bg": frozenset({"cyrillic"}), "mk": frozenset({"cyrillic"}),  # "Magic.TV.Cyrillic.bg", with its titles in them
    "kr": frozenset({unicodedata.normalize("NFKD", "유료")})}
_FEED_MARKS = {market: _FEED_MARKS.get(market, frozenset()) | edition_names.TITLE_LANGUAGES.get(market, frozenset())
               for market in (*_FEED_MARKS, *edition_names.TITLE_LANGUAGES)}
# India's second feed writes "Zee.Cinema.Tv.Channel.Today.in2" and "Dangal.Tv.Of.Friday.in2".
_SECOND_FEED = ".in2"
_OF_TODAY = re.compile(r"(?:\.Tv)?(?:\.Channel)?\.(?:Today|Of\.[A-Z][a-z]+day)(?:\..*)?(?=\.in2\Z)")
# Thailand's feed has every channel twice, with its programmes in English and in Thai: "EN.-.TRUESPORT.1.th".
_IN_TWO_LANGUAGES = re.compile(r"\A(?:EN|TH)\.-\.+(?=.+\.th\Z)")
# One of Brazil's operators writes its city: "São.Paulo/SP..Syfy.HD.³.br". These networks have a station in every state.
_IN_ONE_CITY = re.compile(r"[^/]+/[A-Z]{2}\.+(?=[^.])(?!(?:Globo|Record|Band)(?:\.HD)?\.br\Z)(?=.+\.br\Z)")
_LEAGUES = frozenset("nba nfl nhl mlb mls wnba ncaa".split())
# "Spectrum.News.1.-.(MA).Worcester.us2" is in Massachusetts, not in Morocco.
_AMERICAN_STATES = frozenset(
    "al ak az ar ca co ct dc de fl ga hi ia id il in ks ky la ma md me mi mn mo ms mt nc nd ne nh nj nm nv ny oh ok "
    "or pa pr ri sc sd tn tx ut va vt wa wi wv wy".split())
_TV_WORDS = frozenset("tv тв channel kanal канал telekanal телеканал".split())
# "Channel", "television", "TV" and "satellite channel" in Arabic, as ``_plain`` leaves them. The first two stand in front of a
# name and are no part of it: "قناة النهار" is Al Nahar. "القناة 9" is Channel 9.
_ARABIC_TV_FIRST = re.compile(r"(?<![^\W_])(?:قناة|(?:ال)?تلي?فزيون)\s+(?=[^\W\d_])")
_ARABIC_TV = re.compile(r"(?<![^\W_])(?:(?:ال)?(?:قناة|تلي?فزيون|فضايية)|تي ?في)(?![^\W_])")
_ONE_SPELLING = {"sports": "sport", "тв": "tv", **dict.fromkeys("kanal канал telekanal телеканал".split(), "channel")}
_GENERAL_CYRILLIC = frozenset("кино kino музыка muzyka muzika спорт новости novosti детский detskiy фильм сериал serial".split())
# Free streaming services: "PLUTO TV | MTV" is a loop of old shows, not the channel.
FREE_SERVICES = frozenset("rakuten tubi pluto plex roku xumo stirr distro freevee vizio".split())
_SUBTITLES = re.compile(r"(?:multi )?(?:subs?|subtitles?|subtitled)(?: [a-z]{2,3})*")  # "[SUB NO]", "[SUB FI - SE]"
_SMALL_LETTERS = "ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ"
# "❷", "⓶", the Ethiopian "፪", the Arabic "٢" and the Hindi "२" as "2".
_DIGITS = {code: str(unicodedata.digit(chr(code))) for code in range(0x0660, 0x2794)
           if chr(code).isdigit() and not unicodedata.decomposition(chr(code))}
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
_PICTURE_PLUS = re.compile(r"\b(4k|8k|uhd)\+(?!\w)", re.I)  # "NESN UHD/4K+" isn't NESN+; only "Nick HD+" is a name
# Nothing but labels before a bracket: "(MX) (IZ) Canal 5", "CA (Asian) ARY News".
_CODE = rf"[A-Z][A-Z+]{{1,3}}|(?i:{'|'.join(word for word in _AREA_WORDS if len(word) > 3 and word.isalpha())})"
_OPENING = re.compile(rf"[\s\x00]*(?:\|[^|]*\|[\s\x00]*)*(?:(?:{_CODE})[\s\x00]*)?")
_CODE_PAIR = re.compile(r"^([A-Z]{2,3})-([A-Z]{2,3})(?=\s*\||\s+\S)")  # "CA-FR RDS 2"
_DOTTED = re.compile(r"^([a-z]{2,3})\.(?=[^\s.]{2,})", re.I)
_CODE_BEFORE_A_NAME = re.compile(r"^([A-Za-z]{2,3})_(?=[^\W_])")  # "BD_DHOOM MUSIC"
_INDEX = re.compile(r"^\W*\d{1,4}\s*[.)#]\s+(?=\S)")
_SPACE_LABEL = re.compile(rf"^({_CODE})\s+(?=\S)")
_TIGHT_DASH = re.compile(r"^([A-Z]{2,4})-(?=[A-Z0-9][A-Za-z0-9 ])")  # "UK-ITV 1", "UK-5 Star"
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
# What Rakuten streams in eleven countries of Europe: "UK:.Vevo.Pop.be". Some of these listings stand two hours
# early, so none is used. But where a country has such an edition, no other country's is right.
_RAKUTEN_ID = re.compile(r"([A-Z]{2}):\.(.+)\.be\Z")
_LAST_NUMBER = re.compile(r"(?<=[^\W\d_])(?=\d+\Z)")
# "RU: Kids,Мульт HD": a genre in front of the name. "Miami, FL WSVN" has a state.
GENRE_FIRST = re.compile(r"^([A-Za-z]+), ?(?=\S)")
_STATE = re.compile(r"[A-Z]{2}\b")

# "\u00c3\u00a9": the bytes of an UTF-8 letter, read as Windows-1252 on the way here.
_SCRAMBLED = re.compile(r"[\u00c2-\u00f4][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc"
                        r"\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]{1,3}")

# "Fabu?a", "?ycie": letters that were lost on the way here. "THE BOSS?" only asks.
_WITH_A_GAP = re.compile("[^\\W_]*[?\ufffd]+[^\\W_][^\\W_?\ufffd]*(?:[?\ufffd]+[^\\W_]*)*")
_GAP = re.compile("([?\ufffd]+)")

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
    return _plain_text(str(value or ""))


@lru_cache(_REMEMBERED)
def _plain_text(text: str) -> str:
    text = _BALL.sub("o", undisguised(_unscrambled(text).translate(_SMALL_CAPS)))
    text = _FLAG.sub(
        lambda m: "|" + "".join(chr(ord(c) - 0x1F1E6 + 65) for c in m.groups()) + "|", text)
    text = unicodedata.normalize("NFKD", text).translate(_DIGITS).replace("臺", "台")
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
    if not text.isascii():
        text = east_asian_names.with_picture_words(text)  # "湖南卫视高清"
        text = _ARABIC_TV.sub(" tv ", _ARABIC_TV_FIRST.sub("", text))
    text = re.sub(r"(?<=\d)(?=(?:[uf]?hd|sd)\b)|(?<=[^\W\x00-\x7f])(?=(?:[uf]?hd|sd|[48]k)\b)", " ", text)  # "Nova Sport 4HD", "翡翠台HD"
    text = re.sub(r"\b([hx])[ .]?(26[45])\b", r"\1\2", text)  # "''hevc h.265''"
    text = re.sub(r"\bbein ?sports?\b", "bein sports", text)  # one brand, written in four ways
    return re.findall(r"[^\W_]+", text)


@lru_cache(_REMEMBERED)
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
    return _split_name(str(name or ""))


@lru_cache(_REMEMBERED)
def _split_name(name: str) -> ParsedName:
    text = _plain(_without_raised_marks(_unscrambled(name))).strip()
    code = _CODE_BEFORE_A_NAME.match(text)
    if code and (known_markets(code[1].casefold()) or code[1].casefold() in _NO_FEED_WORDS):
        text = f"{code[1]}|{text[code.end():]}"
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
        if word in _QUALITY or word == "east" or (word, following) in _SPELLED_OUT or (
                word == "en" and following == "espanol"):  # "CNN en Español" and "CNN Español"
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


_ONE_SPORT = re.compile(r"\Asport(?=\d*\Z)")


def _loose(words: Sequence[str]) -> str:
    """Second-chance identity: "TV" and singular/plural "sport" do not matter, also in "ABU DHABI SPORT1"."""
    kept = [_ONE_SPORT.sub("sports", word) for word in words if word not in {"tv", "channel", "the"}]
    return "".join(kept)


def _without_tv(words: Sequence[str]) -> tuple[str, ...]:
    """"КВН ТВ" as "КВН"; () when no name of its own is left ("Кино ТВ")."""
    kept = tuple(word for word in words if word not in _TV_WORDS)
    joined = "".join(kept)
    return kept if len(joined) >= 3 and joined not in _GENERAL_CYRILLIC and not _GENERIC.issuperset(kept) else ()


def _alphabetical(name: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted({"sports": "sport"}.get(word, word) for word in name if word not in _TV_WORDS))


def _is_source(note: str) -> bool:
    """Whether a note in brackets names a service or is a provider's own code: "(Tubi)", "(APP)", "(ST)", but not "(NYC)"."""
    key = label_key(note)
    return key in FREE_SERVICES or key == "app" or note.isupper() and note.isalpha() and len(note) == 2 and key not in (
        _AMERICAN_STATES | _FOR_EUROPE | _FOR_AMERICA | _COUNTRY_INDEX.keys())


def _usable_key(words: Sequence[str]) -> bool:
    compact = "".join(words)
    if len(compact) < (2 if min(compact, default="") >= "\u3400" else 3) or not any(c.isalpha() for c in compact):  # "民視"
        return False
    return not all(word in _GENERIC or word.isdigit() for word in words)


def _initials(words: Sequence[str]) -> str:
    return "".join(word if word.isdigit() else word[0] for word in words)


def without_feed_marks(epg_id: str) -> str:
    """The ID without what its feed writes around every name: "Syfy.HD.br" for "São.Paulo/SP..Syfy.HD.³.br"."""
    epg_id = edition_names.at_home(epg_id)
    if epg_id.endswith(_SECOND_FEED):
        return _OF_TODAY.sub("", epg_id)
    if city := _IN_ONE_CITY.match(epg_id):
        return epg_id[city.end():].replace(".³", "")
    return _IN_TWO_LANGUAGES.sub("", epg_id)


def _name_and_market(epg_id: str) -> tuple[str, str]:
    """"Дом.кино", "ru" for "Дом.кино.[RU].ua"; the country is "" where the ID doesn't end in one."""
    epg_id = without_feed_marks(epg_id)
    match = _FEED_EDITION.search(epg_id) or _SUFFIX.search(epg_id)
    if match is None:
        return epg_id, ""
    name, market = epg_id[:match.start()], match.group(1).casefold()
    if market == _RECEIVED_FROM_ELSEWHERE:
        made_for = _COUNTRY_INDEX.get(label_key(name.rpartition(".")[2]), ())
        market = made_for[0] if made_for in (("ru",), ("ua",)) else market
    if market in edition_names.IN_THE_CIS and market not in _COUNTRY_WORDS:
        market = "cis"  # "8.канал.(Беларусь).[CIS].ua", while Belarus isn't one of the countries: see ``more_countries``
    return name, _MARKET_ALIASES.get(market, market)


def _short_form(epg_id: str) -> tuple[tuple[str, ...], ...]:
    """Both names of an ID that also gives the initials: "Country.Music.Television.(CMT)"."""
    base = _plain(_name_and_market(epg_id)[0]).replace(".", " ")
    for note in _BRACKET.finditer(base):
        short = _words("".join(filter(None, note.groups())))
        name = _name_words(f"{base[:note.start()]} {base[note.end():]}")
        if len(short) == 1 and len(short[0]) >= 2 and _initials(name) == short[0]:
            return ((short[0],), name) if len(short[0]) > 2 else (name,)
    return ()


def _feed_habits(parsed_ids: Sequence[tuple[str, str, tuple[str, ...]]]) -> set[tuple[str, str]]:
    """The word that one of a country's two feeds puts before nearly every name: "ATN.Gujarati.ca"."""
    feeds = Counter(_spelling(epg_id)[1] for epg_id, _, _ in parsed_ids)
    openings = Counter((_spelling(epg_id)[1], words[0]) for epg_id, _, words in parsed_ids if len(words) > 1)
    return {opening for opening, count in openings.items() if count >= 20 and 10 * count >= 7 * feeds[opening[0]]} | {
        opening for opening in openings if opening in edition_names.OPERATORS}


def _spelling(epg_id: str) -> tuple[str, str]:
    """(name as the feed spells it, feed) without picture quality: "Super.Écran.2", ".ca2"."""
    epg_id = without_feed_marks(epg_id)
    cut = len(_name_and_market(epg_id)[0])
    name = _LAST_NUMBER.sub(".", epg_id[:cut])  # "ESPN2" is "ESPN.2"
    words = (word for word in name.split(".") if word.strip("()").casefold() not in _QUALITY)
    return ".".join(words), epg_id[cut:].casefold()


@dataclass(eq=False)
class GuideCatalog:
    """EPGShare IDs by whole channel name and country. Steps that ask for the same IDs share one, so none may change it."""

    exact: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    loose: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    # Further names of an ID, which say nothing about where a name is at home: see ``also_named``.
    also: dict[str, dict[str, set[str]]] = field(default_factory=dict)
    # Free streaming channels, which say nothing about it either: see ``streaming``.
    streamed: dict[tuple[str, str], set[str]] = field(default_factory=dict)
    # (country, name) of what Rakuten streams in Europe: see ``_RAKUTEN_ID``.
    rakuten: set[tuple[str, str]] = field(default_factory=set)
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
    # The country's names by their first letter, their numbers and a piece of them: see ``_find_shortened``.
    _by_piece: dict[str, dict[tuple[str, tuple[str, ...], str], list[tuple[str, ...]]]] = field(
        default_factory=dict, repr=False)
    _by_start: dict[str, dict[str, list[tuple[str, ...]]]] = field(default_factory=dict, repr=False)
    _by_letter: dict[str, dict[str, list[tuple[frozenset[str], tuple[str, ...], set[str]]]]] = field(
        default_factory=dict, repr=False)

    @classmethod
    def from_ids(cls, epg_ids: Iterable[str]) -> "GuideCatalog":
        return _catalog_of(tuple(epg_ids))

    @classmethod
    def _read(cls, epg_ids: tuple[str, ...]) -> "GuideCatalog":
        catalog = cls()
        catalog.broadcaster = broadcaster_listing.index(epg_ids)
        parsed_ids, spelled, abroad, streams = [], [], [], []
        for epg_id in epg_ids:
            if station_names.in_a_city(str(epg_id)):  # "CW.Salem,.IN.us" answers to its whole name, not to "US CSI"
                if parsed := parse_guide_id(epg_id):
                    catalog.ids[str(epg_id)] = parsed
                    catalog.exact.setdefault("".join(parsed[1]), {}).setdefault(parsed[0], set()).add(str(epg_id))
                continue
            if match := _RAKUTEN_ID.fullmatch(str(epg_id)):
                name = _loose(_name_words(_plain(html.unescape(match.group(2))).replace(".", " ")))
                catalog.rakuten.update((market, name) for market in known_markets(match.group(1).casefold()))
                continue
            if channel := parse_streaming_id(epg_id):
                catalog.streamed.setdefault((channel[0], _loose(channel[1])), set()).add(str(epg_id))
                streams.append((str(epg_id), *channel))
                continue
            if station := station_names.across_the_border(str(epg_id)):
                for other in station_names.other_names(station[0], station[1:]):
                    catalog.also.setdefault("".join(other), {}).setdefault(station[0], set()).add(str(epg_id))
                continue
            parsed = parse_guide_id(epg_id)
            if station_names.shows_another(str(epg_id)) or parsed is not None and worldwide_channels.at_a_wrong_hour(
                    _loose(parsed[1]), parsed[0]):
                continue
            # India's second feed names tonight's films where the first has "Movie To Be Announced". It stands behind the
            # first, and so does what another country's file has: "TV3.EE.ru" behind Estonia's own "TV3.ee".
            if parsed is not None and (str(epg_id).endswith(_SECOND_FEED) or edition_names.from_a_neighbour(str(epg_id))):
                for name in {parsed[1], _without_tv(parsed[1])} - {()}:
                    catalog.also.setdefault("".join(name), {}).setdefault(parsed[0], set()).add(str(epg_id))
                abroad.append((str(epg_id), *parsed))
                continue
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
        in_english = edition_names.with_english_titles(spelled)  # "HBO.English.hk" beside "HBO.CJK.hk"
        parsed_ids, spelled = ([(epg_id, market, words[:-1] if epg_id in in_english and len(words) > 1 else words)
                                for epg_id, market, words in listed] for listed in (parsed_ids, spelled))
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
            forms.extend(initials.both_names(words))
            forms.extend(_behind_its_number(market, words))
            if market in _CYRILLIC_BALKANS:
                forms.extend(cyrillic_names.in_latin(words))
            for form in forms:
                names.setdefault(shortened_names.tokens(form), set()).add(epg_id)
        catalog._learn_other_names(parsed_ids)
        catalog._learn_sounds(spelled)
        catalog._learn_sounds(abroad, known={*catalog.sounds})
        catalog._learn_networks(parsed_ids, streams)
        return catalog

    @staticmethod
    def _without_its_number(epg_id: str, written: Collection[tuple[str, str]]) -> bool:
        """Whether a feed with "Super.Écran", "Super.Écran.2" and no "Super.Écran.1" means the first by this ID."""
        name, feed = _spelling(epg_id)
        return (f"{name}.2", feed) in written and (f"{name}.1", feed) not in written

    def _learn_sounds(self, spelled: Sequence[tuple[str, str, tuple[str, ...]]], *, known: Collection[tuple[str, int, str]] = ()) -> None:
        """Fill ``sounds``, step by step: whole names, names without "TV", names without their brackets.

        And for what comes from elsewhere a fourth: without whom it is made for, "Discovery.Восточная.Европа.[EU].ua".
        What sounds like one of the ``known`` names, the country lists itself.
        """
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
                    if (market, step, sound) not in known:
                        self.sounds.setdefault((market, step, sound), {}).setdefault(words, set()).add(epg_id)
            if market == _RECEIVED_FROM_ELSEWHERE and plain and not cyrillic_names.comes_later(epg_id):
                for form in (bare := cyrillic_names.without_region(plain), *initials.both_names(bare)):
                    for sound in cyrillic_names.sounds(form):
                        self.sounds.setdefault((market, _ANY_EDITION, sound), {}).setdefault(form, set()).add(epg_id)

    def _of_one_town(self, market: str, name: Sequence[str], notes: Sequence[str]) -> bool:
        """Whether a listing is one town's station: "МТВ (Волгоград)" isn't Russia's MTV, nor "7 канал (Нефтеюганск)" any other.

        Only for names that many have, so "Союз (Екатеринбург)" stays the one
        channel of its name wherever it is received.
        """
        if not any(note.isalpha() and note not in _COUNTRY_INDEX for note in notes):
            return False
        return all(word.isdigit() or word in _TV_WORDS for word in shortened_names.tokens(name)) or any(
            len(self.exact.get(sound, {}).keys() - {market}) > 2 for sound in cyrillic_names.sounds(name))

    def sounding(self, market: str, words: Sequence[str], *, any_edition: bool = False) -> frozenset[str]:
        """The country's one channel that sounds like this name: "Первый.канал.[RU].ua" for "PERVIY KANAL".

        ``any_edition`` of what comes from elsewhere: "Viasat.History.CEE.[EU].ua" for "VIASAT HISTORY".
        """
        if len("".join(words)) < 3 and not any(map(str.isalpha, "".join(words))):
            return frozenset()  # "RUS - 1 UHD"
        own_country = len(words) > 1 and _COUNTRY_INDEX.get(words[-1]) == (market,)  # "5KANAL UKRAINA"
        bare = _without_tv(words)
        for step, form in ((_ANY_EDITION, words), (_ANY_EDITION, bare)) if any_edition else (
                (0, words), (0, words[:-1] if own_country else ()), (1, bare), (2, words), (2, bare)):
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
            yield from initials.both_names(words)  # "SNY.SportsNet.New.York"
            yield from filter(_usable_key, _behind_its_number(market, words))
            for name in (*greek_names.in_latin(words), *(
                    cyrillic_names.in_latin(words) if market in _CYRILLIC_BALKANS else ())):
                yield from filter(None, (name, _without_tv(name)))

        for epg_id, market, words in parsed_ids:
            names = []
            if not station_names.misleading(market, words):
                names.extend(derived(epg_id, market, words))
                # "CNN.Türk.tr", "MTV.España.es", "Sky.News.Arabia.Arabic.sa": what the plain name means at home.
                for form in (words, *names):
                    while len(form) > 1 and _COUNTRY_INDEX.get(form[-1]) == (market,):
                        form = form[:-1]
                        if worldwide_channels.has_editions("".join(form)):
                            names.append(form)
            if edition_names.code_in_front(epg_id):  # "CA (Asian) CA SS TV" writes it, too
                names.append((market, *words))
            for other in (*station_names.other_names(market, words), *names):
                for name in east_asian_names.in_both_letters(market, "".join(other)):
                    self.also.setdefault(name, {}).setdefault(market, set()).add(epg_id)
        for more in east_asian_names.names(parsed_ids):
            words = _name_words(more.name)
            if _usable_key(words) and (more.sure or not more.name.isascii() or not (
                    self.family(more.market, words) or self.also_named(more.market, words)
                    or any(self.markets_like(_name_words(name)) for name in more.unless))):
                self.also.setdefault("".join(words), {}).setdefault(more.market, set()).update(more.epg_ids)
        # "CNBC.Africa.za" is the CNBC that South Africa has.
        for market, name, epg_ids in edition_names.plain_names(parsed_ids):
            plain = "".join(name)
            if (_usable_key(name) and not self.family(market, name) and not self.also_named(market, name)
                    and worldwide_channels.find(plain, (market,)) is None
                    and not worldwide_channels.has_own_edition(plain, market)
                    and len(self.markets_like(name)) >= edition_names.KNOWN_ELSEWHERE):
                self.also.setdefault(plain, {}).setdefault(market, set()).update(epg_ids)

    def _learn_networks(self, listed: Iterable[tuple[str, str, tuple[str, ...]]],
                        streams: Iterable[tuple[str, str, tuple[str, ...]]]) -> None:
        """Let "Modern Marvels by History" answer to "Modern Marvels" too, unless another channel of the country does."""
        named: dict[tuple[str, tuple[str, ...]], dict[tuple[str, ...], list[tuple[str, bool]]]] = {}
        for free, items in ((False, listed), (True, streams)):
            for epg_id, market, words in items:
                channel, network = network_names.parted(words)
                if network_names.says_enough(channel, GENERIC_WORDS):
                    named.setdefault((market, channel), {}).setdefault(network, []).append((epg_id, free))
        for (market, channel), networks in named.items():
            if len(networks) > 1 or market in self.also.get("".join(channel), ()) or self.family(market, channel) or (
                    market, _loose(channel)) in self.streamed:
                continue
            for epg_id, free in next(iter(networks.values())):
                if free:
                    self.streamed.setdefault((market, _loose(channel)), set()).add(epg_id)
                else:
                    self.also.setdefault("".join(channel), {}).setdefault(market, set()).add(epg_id)

    def family(self, market: str, words: Sequence[str]) -> frozenset[str]:
        if not _usable_key(words):
            return frozenset()
        found = self.exact.get("".join(words), {}).get(market)
        if not found and len(_loose(words)) >= 4:
            found = self.loose.get(_loose(words), {}).get(market)
        return frozenset(found or ())

    def restored(self, name: str, markets: Sequence[str]) -> str:
        """"TVN Fabu?a" as "TVN Fabula", where one word of the countries' guides has letters in place of the lost ones."""
        known = {word for market in markets or self.spelled for listed in self.spelled.get(market, {}) for word in listed}

        def whole(word: re.Match[str]) -> str:
            pieces = _GAP.split(_plain(word.group()).casefold())
            fitting = re.compile("".join(  # two marks may be the two bytes of one letter
                f".{{{(len(piece) + 1) // 2},{len(piece)}}}" if at % 2 else re.escape(piece)
                for at, piece in enumerate(pieces)))
            found = list(filter(fitting.fullmatch, known))
            return found[0] if len(found) == 1 and len("".join(pieces[::2])) > 2 else word.group()

        return _WITH_A_GAP.sub(whole, name)

    def also_named(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """IDs that carry this name besides their own: "CTV Ottawa", "CMT", "Super Écran 1"."""
        if not words:
            return frozenset()
        return frozenset(self.also.get("".join(words), {}).get(market, ())) - self.family(market, words)

    def without_land(self, market: str, words: tuple[str, ...]) -> tuple[str, ...]:
        """"Mnet" for "Mnet Japan" in Japan; () where the whole name can be a channel's own: "ABC Australia"."""
        for count in (1, 2):
            land, short = " ".join(words[-count:]), words[:-count]
            if short and land in _LANDS_IN_NAMES and _COUNTRY_INDEX.get(land) == (market,) and not (
                    "".join(short) in _PARTNERS_THERE or worldwide_channels.has_own_edition("".join(short), market)
                    or self.markets_like(words)):
                return short
        return ()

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
            (market not in markets, first.index(market) if market in first else len(first), -self.sizes[market],
             edition_names.titles_fewer_can_read(epg_id), len(epg_id), epg_id) for market, epg_id in listings))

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

    def brands(self) -> frozenset[str]:
        """Every word of any listing's name."""
        if not self._all_words:
            self._all_words = frozenset(word for names in self.spelled.values() for name in names for word in name)
        return self._all_words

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
        name, known = _alphabetical(shortened_names.tokens(words)), self.brands()
        wrong = [word for word in name if word.isalpha() and word not in known]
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

    def _family_of(self, market: str, word: str) -> tuple[frozenset[str], list[tuple[str, ...]]]:
        """The names that begin with a word, and the further words most of them share: ("sports",) for "fanduel"."""
        if market not in self._by_start:
            by_start = self._by_start[market] = defaultdict(list)
            for name in self.spelled.get(market, {}):
                by_start[name[0]].append(name)
        names = self._by_start[market].get(word, [])
        shared = Counter(said for name in names for said in {*name[1:3]} if said.isalpha())
        return frozenset(said for said, count in shared.items() if 10 * count >= 6 * len(names)), names

    def longer(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """The one channel of a family of regional ones whose name says more about its place.

        "SPECTRUM NEWS 1 ALBANY" is "Spectrum.News.-.Albany.Capital.Region",
        "FANDUEL DETROIT" FanDuel Sports Network Detroit and "ZEE PUNJAB HARYANA"
        "Zee.Punjab.Haryana.HP". But "NBC PHILADELPHIA" is NBC's station there,
        and not NBC Sports. In a family whose names have nothing but the
        first word in common, the further words must be states of India: "TRT
        DIYANET" isn't TRT Diyanet Çocuk. They may never tell another channel:
        no number, no general word and no language.
        """
        name = shortened_names.tokens(words)
        shared, names = self._family_of(market, name[0]) if name else (frozenset(), [])
        if len(names) < _A_FAMILY or name[0] in _HAVE_STATIONS and shared.isdisjoint(name):
            return frozenset()
        silent = shared | _LEFT_OUT[1]
        asked = [word for word in name[1:] if word not in silent]
        first = len(name) - len(asked) > 1 and asked[:1] == ["1"]  # "Spectrum News 1" has "Spectrum.News" and "Spectrum.News.1"
        asked = asked[1:] if first else asked
        only_west = bool(shared) and asked == ["pacific"]  # "FANDUEL WEST" is a region's, like "FANDUEL SOUTH"
        if not only_west and not any(
                len(word) > 2 and word.isalpha() and word not in GENERIC_WORDS and word not in _SAYS_MORE for word in asked):
            return frozenset()
        found = []
        for other in names:
            listed = [_HIMACHAL.get(word, word) if market == _INDIA else word for word in other[1:] if word not in silent]
            listed = listed[1:] if shared and listed[:1] == ["1"] else listed
            rest = iter(listed)
            if all(word in rest for word in asked) and not any(
                    len(word) < 2 or word.isdigit() or word in GENERIC_WORDS or word in _SAYS_MORE or not shared and not (
                        market == _INDIA and word in _INDIAN_STATES)
                    for word in (Counter(listed) - Counter(asked))):
                found.append((other, tuple(listed)))
        exactly = [item for item in found if item[1] == tuple(asked)]  # "South", beside "South Tennessee"
        found = exactly if exactly or only_west else found
        return frozenset(epg_id for other, _ in found for epg_id in self.spelled[market][other]) if (
            len({listed for _, listed in found}) == 1) else frozenset()

    def by_initials(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """The country's one channel whose whole name these letters begin: "APTN", "RDS Info".

        Each letter begins a word. Two words are too few ("FBI" isn't Fox
        Business), and a team is no channel ("NBN" isn't the Brooklyn Nets).
        """
        if not words or not 3 <= len(words[0]) <= 6 or self.markets(words) or len(self._family_of(market, words[0])[1]) > 2:
            return frozenset()  # "MSG Plus", "MSG National" and more: MSG isn't MovieSphere Gold
        short, rest = words[0], shortened_names.tokens(words[1:])
        found = {
            name: epg_ids for name, epg_ids in self.spelled.get(market, {}).items()
            if initials.may_begin(short, name[0]) and name[0] not in _LEAGUES and name[len(name) - len(rest):] == rest
            and len(name) - len(rest) > 2 and initials.stand_for(short, name[:len(name) - len(rest)], inside=0)}
        return frozenset(next(iter(found.values()))) if len(found) == 1 else frozenset()

    def begins(self, market: str, words: Sequence[str]) -> bool:
        """Whether a listing of the country has this name, alone or with more behind it."""
        name = shortened_names.tokens(words)
        return any(other[:len(name)] == name for other in self.spelled.get(market, {}))

    def in_other_words(self, market: str, words: Sequence[str]) -> frozenset[str]:
        """The country's channel of exactly this name, for the few ways to write a name of ``other_words``."""
        if all(word.isdigit() or word in GENERIC_WORDS for word in words):
            return frozenset()
        return self.family(market, words) | frozenset(self.spelled.get(market, {}).get(shortened_names.tokens(words), ()))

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
        alike = self._with_a_piece_of(market, name)
        found, spare = self._by_piece[market].get(("", (), "".join(name)), []), frozenset()
        if not found:
            if market not in self._brands:
                self._brands[market] = frozenset(word for other in names for word in other)
            some, more = _LEFT_OUT
            for spare in (frozenset(), some, more | _AT_HOME.get(market, frozenset())):
                if found := [other for other in alike if shortened_names.same_channel(
                        name, other, generic=GENERIC_WORDS, brands=self._brands[market], spare=spare, slack=slack)
                             and not ("channel" in name and "network" in other or "network" in name and "channel" in other)]:
                    break
            found = found or self._without_an_opening(market, name)
        # Two different names may both seem to fit; one channel may also be
        # written in two ways, and then those two fit each other.
        if any(not shortened_names.same_channel(first, second, generic=(), spare=spare | _LEFT_OUT[0])
               for first in found for second in found if first != second):
            return frozenset()
        ids = frozenset(epg_id for other in found for epg_id in names[other])
        if spare <= _LEFT_OUT[0]:
            return ids
        return frozenset(  # "Sky Sport Italia" isn't "Sky.Sport.4K.it"
            epg_id for epg_id in ids if {"4k", "uhd"}.isdisjoint(_words(epg_id.replace(".", " "))))

    def _without_an_opening(self, market: str, name: tuple[str, ...]) -> list[tuple[str, ...]]:
        """"Canal RCN" is "RCN.co" and "Trece" is "El.Trece.py": one side leaves the word in front out."""
        bare = _without_opening(name) or name
        if market not in _ROMANCE or GENERIC_WORDS.issuperset(bare) or not any(
                word.isalpha() and len(word) >= (3 if name[0] == "canal" else 4) for word in bare):
            return []
        return next((found for form in dict.fromkeys((bare, _without_tv(bare))) if form for opening in ("", "-")
                     if (found := self._by_piece[market].get((opening, (), "".join(form))))), [])

    def _with_a_piece_of(self, market: str, name: tuple[str, ...]) -> list[tuple[str, ...]]:
        """The country's names that could be this one written in another way."""
        if market not in self._by_piece:
            by_piece = self._by_piece[market] = defaultdict(list)
            for other in self.spelled.get(market, {}):
                by_piece["", (), "".join(other)].append(other)  # "1-2-3.tv" is "123.tv"
                if market in _ROMANCE and (bare := _without_opening(other)):
                    by_piece["-", (), "".join(bare)].append(other)
                for piece in shortened_names.pieces(other):
                    by_piece[other[0][0], shortened_names.numbers(other), piece].append(other)
        start = name[0][0], shortened_names.numbers(name)
        return list(dict.fromkeys(
            other for piece in shortened_names.pieces(name) for other in self._by_piece[market].get((*start, piece), ())))

    def markets(self, words: Sequence[str]) -> frozenset[str]:
        return frozenset(self.exact.get("".join(words), ())) if _usable_key(words) else frozenset()

    def markets_like(self, words: Sequence[str]) -> frozenset[str]:
        """Countries whose feed ``family`` would find this name in."""
        if not _usable_key(words):
            return frozenset()
        loose = _loose(words)
        listed = (self.exact.get("".join(words), {}), self.loose.get(loose, {}) if len(loose) >= 4 else {})
        return frozenset(market for found in listed for market, epg_ids in found.items() if epg_ids and market in self.sizes)

    def markets_also_named(self, words: Sequence[str]) -> frozenset[str]:
        """Countries in which ``also_named`` would find this name."""
        return frozenset(market for market in self.also.get("".join(words), ())
                         if market in self.sizes and self.also_named(market, words))


def _without_opening(name: tuple[str, ...]) -> tuple[str, ...]:
    return name[1:] if len(name) > 1 and name[0] in _OPENINGS and name[1] != "plus" else ()


def _behind_its_number(market: str, words: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    """Both names of a station that is listed by its number and its country.

    "Canal.7.de.Costa.Rica.(Teletica).cr" is "Canal 7" there, and "Teletica".
    """
    for at in range(2, len(words) - 1):
        if words[at] == "de" and words[at - 1].isdigit():
            for end in range(at + 2, min(at + 4, len(words)) + 1):
                if _COUNTRY_INDEX.get(" ".join(words[at + 1:end])) == (market,):
                    return tuple(filter(None, (words[:at], words[end:])))
    return ()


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
    own = {market, *_LABELS_BY_MARKET.get(market, ()), *_OWN_CODES.get(market, ())}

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
    while len(words) > 1 and words[-1] in _FEED_MARKS.get(market, ()):
        words = words[:-1]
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


# What a country's guide calls its own country, though the code is another one's: "TV.Sarajevo.HD.(BH).ba".
_OWN_CODES: Mapping[str, frozenset[str]] = {"ba": frozenset({"bh", "bih"})}


def _other_edition(epg_id: object, market: str) -> bool:
    """Whether an ID's brackets name another country: ``Paramount.Network.(pl).cz``, but not "Investigation.Discovery.(ID).ng"."""
    if _short_form(str(epg_id)):
        return False
    notes = [known_markets(label_key(a or b or c)) for a, b, c in _BRACKET.findall(_plain(epg_id))]
    named = {found[0] for found in notes if len(found) == 1}
    if any(label_key(a or b or c) in _OWN_CODES.get(market, ()) for a, b, c in _BRACKET.findall(_plain(epg_id))):
        return False
    return bool(named) and market not in named and not (market == "us" and all(
        label_key(a or b or c) in _AMERICAN_STATES or not found
        for (a, b, c), found in zip(_BRACKET.findall(_plain(epg_id)), notes)))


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


def _in_one_language(markets: Sequence[str]) -> tuple[str, ...]:
    """The countries of an area that share its language, when others stand next to them."""
    for group in _ONE_LANGUAGE:
        found = tuple(market for market in markets if market in group)
        if 1 < len(found) < len(markets):
            return found
    return ()


@lru_cache(maxsize=None)
def _words_of_area(markets: tuple[str, ...]) -> frozenset[str]:
    """What an area with these countries is called, or one in which these share the language."""
    return frozenset(word for word, area in _AREA_WORDS.items() if markets and markets in (area, _in_one_language(area)))


def _forget_readings() -> None:
    for remembered in (known_markets, _split_name, _catalog_of, _profile_of, _words_of_area):
        remembered.cache_clear()


@contextmanager
def more_countries(
    words: Mapping[str, str], *, aliases: Mapping[str, str], areas: Mapping[str, tuple[str, ...]],
) -> Iterator[None]:
    """Know these countries as well, for a guide source that lists more of them than EPGShare.

    Every label is read that way meanwhile, so this is only for looking for that source's guides.
    """
    global _COUNTRY_WORDS, _MARKET_ALIASES, _AREA_WORDS, _NO_FEED_WORDS, _COUNTRY_INDEX, _LABELS_BY_MARKET
    before = _COUNTRY_WORDS, _MARKET_ALIASES, _AREA_WORDS, _NO_FEED_WORDS, _COUNTRY_INDEX, _LABELS_BY_MARKET
    try:
        taken = {word for said in words.values() for word in said.split()}  # Moldova is not Belarus's neighbour any more
        _COUNTRY_WORDS = {market: " ".join(word for word in said.split() if word not in taken)
                          for market, said in _COUNTRY_WORDS.items()} | dict(words)
        _MARKET_ALIASES = {**_MARKET_ALIASES, **aliases}
        _AREA_WORDS = {area: (*_AREA_WORDS.get(area, ()), *areas.get(area, ())) for area in dict.fromkeys((*_AREA_WORDS, *areas))}
        _COUNTRY_INDEX, _LABELS_BY_MARKET = _country_index()
        _NO_FEED_WORDS = _NO_FEED_WORDS - {label for market in words for label in _LABELS_BY_MARKET[market]}
        _forget_readings()
        yield
    finally:
        _COUNTRY_WORDS, _MARKET_ALIASES, _AREA_WORDS, _NO_FEED_WORDS, _COUNTRY_INDEX, _LABELS_BY_MARKET = before
        _forget_readings()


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


@lru_cache(_REMEMBERED)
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
    listed: Mapping[str, int] = field(default_factory=dict)  # how many of the names each country has

    @property
    def clear(self) -> bool:
        return self.exclusive >= 4 and self.share >= 0.6 and self.lead <= 0.5

    @property
    def leads(self) -> bool:
        """Whether one country has most of the names: enough to choose between the countries of one name."""
        return self.names >= 3 and self.exclusive >= 2 and self.share >= 0.5 and self.lead <= 0.5


def evidence_of(names: Mapping[str, frozenset[str]]) -> LabelEvidence:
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
        exclusives=dict(exclusive), listed=dict(raw),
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
    radio: bool = False            # a station that doesn't say so, see ``_radio_layouts``
    elsewhere: tuple[str, ...] = ()  # the label's usual country, when the category names another
    home: tuple[str, ...] = ()       # "US (Arabic) MBC", "CA-FR RDS": the country in front
    without_plus: tuple[str, ...] = ()  # "V Sport Golf HD+": the words with that sign ignored
    resold: tuple[str, ...] = ()     # the countries where somebody sells it: "IN (TO) Zee Cinema" in "US"
    sold_to: str = ""                # "US (Hindi) Aaj Tak": the country whose edition of India's channel this is
    editions: tuple[str, ...] = ()   # "IN-KN | Colors" in "INR | Kannada": the language its name leaves out
    branded: bool = False            # "Music Choice: Smooth Jazz", "24/7: Dr Phil": the words in front matter
    carried: tuple[str, ...] = ()    # "Claro AXN": the words without the TV company in front of all names there
    in_europe: tuple[str, ...] = ()  # "IN - COLORS EU": the name of an Indian or Pakistani channel's edition there
    in_america: tuple[str, ...] = ()  # "PAK - ARY DIGITAL (NA)": the same for North America
    also: tuple[tuple[str, ...], ...] = ()  # further names that the row gives: "OWN - Oprah Winfrey Network"
    last: tuple[str, ...] = ()       # "D2H | AAJ TAK": the name without an unknown mark before it
    unmarked: tuple[str, ...] = ()   # "US (RK) Grit Xtra", "Rush Sports (APP)": without the mark in brackets
    folder: tuple[str, ...] = ()     # the words of its category
    rakuten: bool = False            # "US Real Wild (Rakuten)": what that streams in Europe, and not America's Real Wild


# What stands around the code in front of a name: ".UK = BBC 1" and not "UK: BBC 1".
_LAYOUT = re.compile(r"([^\w\s]*)\s*\w{2,5}\s*([^\w\s]+)\s*(?=\w)")
_SAYS_RADIO = re.compile(r"(?<![^\W_])(?:radio|fm)(?![^\W_])", re.I)
_SAYS_TELEVISION = re.compile(r"(?<![^\W_])(?:tv|sd|[fu]?hd|[48]k|hevc|h26[45]|raw|lq|hq|(?:1080|720|576|480)p?)(?![^\W_])", re.I)
_RADIO_STATIONS = 20


class TodaysName(NamedTuple):
    """What else a channel is called than in a list, see ``register_names``."""

    words: tuple[str, ...]  # its name of today, or nothing when the list uses that
    only_here: bool  # no other country has a channel with the list's name
    further: tuple[tuple[str, ...], ...] = ()  # its other names, also those of yesterday
    eastern: bool = False  # only for a row that says "East" itself: "CA ABC" can be Buffalo's as well


_AN_HOUR_LATER = ("plus", "1")
_ENOUGH_LETTERS = 5  # "MA TV" in the French Caribbean isn't MaTV in the Alps


class TodaysNames(dict[tuple[str, tuple[str, ...]], TodaysName]):
    """{(country, the name a list uses, as ``shortened_names.tokens``): the channel's other names}."""

    def __init__(self, names: Mapping[tuple[str, tuple[str, ...]], TodaysName] | None = None,
                 countries: Mapping[tuple[str, ...], Collection[str]] | None = None,
                 brands: Mapping[tuple[str, tuple[str, ...]], tuple[str, ...]] | None = None,
                 kinds: Mapping[tuple[str, tuple[str, ...]], Collection[str]] | None = None,
                 plus_one: Collection[tuple[str, tuple[str, ...]]] = ()):
        super().__init__(names or {})
        self.countries = countries or {}  # where a channel has, or had, this name
        self.brands = brands or {}  # {(country, how a name begins): how the guides begin it}: "SS Football"
        self.kinds = kinds or {}  # {(country, a name): what the channel shows, as the register calls it}
        self.plus_one = plus_one  # {(country, a name)} of the channels that are sent again an hour later

    @cached_property
    def _by_letters(self) -> Mapping[tuple[str, str], TodaysName]:
        """By the letters alone, because lists write "Z TELE" and "L ASSEMBLEE" for Ztélé and L'Assemblée."""
        found: dict[tuple[str, str], set[TodaysName]] = defaultdict(set)
        for (market, name), today in self.items():
            if len(letters := "".join(name)) >= _ENOUGH_LETTERS:
                found[market, letters].add(today)
        return {key: next(iter(names)) for key, names in found.items() if len(names) == 1}

    def of(self, market: str, words: Sequence[str], own: str = "") -> TodaysName | None:
        """What else the country's channel of this name is called. "GOLD +1" is "U and GOLD+1" when "GOLD" is "U and GOLD".

        ``own`` is the channel's own country when it shares ``market`` with others. What that says comes first.
        """
        if own and (mine := self.of(own, words)):
            shared = self.of(market, words)
            return mine._replace(further=tuple(filter(None, dict.fromkeys(
                (*mine.further, shared.words, *shared.further))))) if shared else mine
        name = shortened_names.tokens(words)
        found = self.get((market, name)) or self._by_letters.get((market, "".join(name)))
        if not found and name[-2:] == _AN_HOUR_LATER and (main := self.of(market, name[:-2])):
            return TodaysName((*main.words, *_AN_HOUR_LATER) if main.words else (), False,
                              tuple((*other, *_AN_HOUR_LATER) for other in main.further))
        for end in range(len(name) - 1, 0, -1):
            if brand := self.brands.get((market, name[:end])):
                whole = (*brand, *name[end:])
                return found._replace(further=(*found.further, whole)) if found else TodaysName(
                    whole, self.countries_of(words) == {market})
        return found

    def sent_again(self, epg_id: str) -> bool:
        """Whether the register knows a "+1" of the channel in a listing."""
        market, words = parse_guide_id(epg_id, by_capitals=True) or ("", ())
        return (market, shortened_names.tokens(words)) in self.plus_one

    @cached_property
    def _only_there(self) -> Mapping[tuple[str, ...], str]:
        """The country of each name that no other has, also where nothing but ``WRITTEN_DOWN`` knows it."""
        return {name: market for (market, name), today in self.items() if today.only_here}

    def countries_of(self, words: Sequence[str]) -> set[str]:
        """Where the register has a channel of this name, or the name or a brand that begins it is written down."""
        name = shortened_names.tokens(words)
        return {*self.countries.get(name, ()), *filter(None, (self._only_there.get(name),)), *(
            market for market, brand in self.brands if len(brand) < len(name) and name[:len(brand)] == brand)}


NO_NAMES = TodaysNames()  # without a register


class _Apart(NamedTuple):
    """A row's name taken to pieces."""

    labels: list[str]  # in front of the channel's name
    tail: list[str]    # countries behind it
    words: list[str]   # the name
    behind: list[str]  # notes that are no part of it
    also: tuple[tuple[str, ...], ...] = ()  # its further names: "SportsNet New York (SNY)", "OWN - Oprah Winfrey Network"
    last: tuple[str, ...] = ()  # the name without an unknown mark before it or its country behind: "D2H | AAJ TAK"
    unmarked: tuple[str, ...] = ()  # the name without an unknown mark in brackets: "US (RK) Grit Xtra"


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
        self._readings: dict[tuple[str, str], ChannelReading] = {}
        self._rows = rows = [(str(name or ""), str(category or "")) for name, category in rows]
        parsed = [split_name(name) for name, _ in rows]
        self._space_labels = self._learn_space_labels(parsed)
        self._genres = self._learn_genres(parsed)
        self._notes = self._learn_notes(parsed)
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
        self._taken_apart: dict[ParsedName, _Apart] = {}
        self._endings = self._learn_endings(parsed)
        folders = [label_key(category) for _, category in rows]
        self._companies = self._learn_companies(parsed, folders)
        self._fronts = self._learn_fronts(parsed, folders)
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
        self.labels = {key: evidence_of(names) for key, names in by_label.items()}
        self.pairs = {key: evidence_of(names) for key, names in by_pair.items()}
        by_category: dict[str, dict[str, frozenset[str]]] = defaultdict(dict)
        for (labels, words, _joined), category in split:
            markets = catalog.markets(words)
            if markets and category and not self._label_markets(labels, category)[0]:
                by_category[category]["".join(words)] = markets
        self.categories = {key: evidence_of(names) for key, names in by_category.items()}
        # How many of the list's known channels are behind labels of each country.
        self._carried = Counter(
            markets[0] for (labels, words, _joined), category in split
            if catalog.markets(words) and len(markets := self._label_markets(labels, category)[0]) == 1)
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
        self.category_codes = {key: evidence_of(names) for key, names in by_code.items()}
        # "CON - RTG" and "GUI - RTG" are two countries' broadcasters: initials
        # that several unplaced codes share do not say which one the guide is.
        initials: dict[str, set[str]] = defaultdict(set)
        for (labels, words, _joined), category in split:
            short = "".join(words)
            if labels and len(short) <= 3 and short.isalpha() and not self._label_markets(labels, category)[0]:
                initials[short].add(labels[0])
        self._shared_initials = frozenset(name for name, found in initials.items() if len(found) > 1)

    def choosing_from(self, catalog: GuideCatalog) -> ListProfile:
        """This list as it was learned, with other listings to choose from."""
        other = copy(self)
        other.catalog = catalog
        return other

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

    @staticmethod
    def _layout(name: str, category: str) -> tuple[str, ...]:
        found = _LAYOUT.match(_plain(name))
        return label_key(category), *(found.groups() if found else ())

    @cached_property
    def _radio_layouts(self) -> frozenset[tuple[str, ...]]:
        """(folder, how its rows are laid out) of the radio stations that don't say so: ".UK = BBC 1", ".IRE = Nova FM".

        Two in five rows of such a group say it, and none speaks of television or a picture.
        """
        groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
        for name, category in self._rows:
            groups[self._layout(name, category)].append(_plain(name))
        return frozenset(
            group for group, names in groups.items()
            if len(names) >= _RADIO_STATIONS and 5 * sum(map(bool, map(_SAYS_RADIO.search, names))) >= 2 * len(names)
            and not any(map(_SAYS_TELEVISION.search, names)))

    def _learn_notes(self, parsed: Sequence[ParsedName]) -> frozenset[str]:
        """Codes in brackets behind names that no table knows, and the channels tell: in one list "[AZ]" is South
        Africa's, "DSTV: SABC 1 FHD [AZ]". A state of America is none of them, "ABC 15 (AZ)"."""
        names: dict[str, dict[str, frozenset[str]]] = defaultdict(dict)
        for item in parsed:
            for note in {*item.notes} - {*item.opening}:
                key = label_key(note)
                if len(key) == 2 and key.isalpha() and not (
                        key in _IGNORED_NOTES or known_markets(key) or self._of_one_country(item.parts[:-1])):
                    words = _name_words(item.parts[-1])
                    if markets := self.catalog.markets(words):
                        names[key]["".join(words)] = markets
        return frozenset(key for key, known in names.items()
                         if (evidence := evidence_of(known)).clear and evidence.market != "us")

    @staticmethod
    def _of_one_country(labels: Iterable[str]) -> bool:
        """Whether a label says it already: "MY - SUPERSPORT 1 [SP]" is Malaysia's."""
        return any(len(known_markets(label_key(label))) == 1 for label in labels)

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
            labels, _, words, *_ = self._apart(item)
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
            carried = [words for words in found if words[:1] == (company,)]
            whole = sum(1 for words in carried if self.catalog.markets(words))
            if sum(1 for words in carried if self.catalog.markets(words[1:])) >= max(5, 10 * whole + 1):
                companies[category] = company
        return companies

    def _learn_fronts(self, parsed: Sequence[ParsedName], folders: Sequence[str]) -> frozenset[tuple[str, str]]:
        """(label, word) where the list puts a word of its own before many channels' names: "US Latin ESPN Deportes".

        As for ``_learn_endings``: without the word a third of the names are known channels, and with it hardly one
        is. SuperSport has dozens of channels, and here and there is a "Blitz" or a "Grandstand". Every sport and
        every kind is some channel's name, so "SuperSport Golf" doesn't count. A company that has a whole folder is
        none of these words, see ``_learn_companies``.
        """
        bare: dict[tuple[str, str], set[tuple[str, ...]]] = defaultdict(set)
        every: dict[tuple[str, str], set[tuple[str, ...]]] = defaultdict(set)
        whole: Counter[tuple[str, str]] = Counter()
        companies: set[tuple[str, str]] = set()
        for item, folder in dict.fromkeys(zip(parsed, folders)):
            labels, _, words, *_ = self._apart(item)
            if len(words) < 2 or not words[0].isalpha() or len(words[0]) < 2 or not labels and words[0] not in _GENERIC:
                continue  # without a label "Sky" and "Nat" stand in front of many names
            front = label_key(labels[0]) if labels else "", words[0]
            every[front].add(tuple(words))
            if self._companies.get(folder) == words[0]:
                companies.add(front)
            if self.catalog.markets(words):
                whole[front] += 1
            elif self.catalog.markets(words[1:]) and not (GENERIC_WORDS | home_country.TOPICS).issuperset(words[1:]):
                bare[front].add(tuple(words[1:]))
        return frozenset(
            front for front, names in bare.items() if front not in companies
            and len(names) >= 6 and 2 * len({name[0] for name in names}) >= len(names) and len(names) > 5 * whole[front]
            and 3 * len(names) >= len(every[front]))

    @staticmethod
    def _ending(labels: Sequence[str], words: Sequence[str]) -> tuple[str, str]:
        return label_key(labels[0]) if labels else "", words[-1]

    def _without_marks(self, labels: Sequence[str], words: list[str]) -> list[str]:
        """The name without the list's own words in front and behind."""
        if (len(words) > 1 and (label_key(labels[0]) if labels else "", words[0]) in self._fronts
                and not self._a_kind(words[1:]) and not self.catalog.markets(words) and not self._edition_of_an_area(words)):
            words = words[1:]
        if len(words) > 1 and self._ending(labels, words) in self._endings and not (
                self.catalog.markets(words) or self._edition_of_a_city(words)):
            words = words[:-1]
        return words

    def _edition_of_a_city(self, words: Sequence[str]) -> bool:
        """Whether the city behind a network's name matters: "Las Estrellas (Tijuana)" is two hours later than elsewhere.

        "Canal 6 (METRO)" has a listing, and "Canal 6" without a city has none.
        """
        known = self.catalog.markets_also_named(words)
        return station_names.on_another_clock(words) or bool(known) and known.isdisjoint(
            self.catalog.markets(words[:-1]) | self.catalog.markets_also_named(words[:-1]))

    @staticmethod
    def _a_kind(words: Sequence[str]) -> bool:
        """Whether one general word is all there is: "Yes Action" in Israel is no channel "Action"."""
        kept = [word for word in words if word not in _TV_WORDS]
        return len(kept) < 2 and (GENERIC_WORDS | home_country.TOPICS).issuperset(kept)

    def _edition_of_an_area(self, words: Sequence[str]) -> bool:
        """Whether the words in front of a name make it another channel: "US Latin HBO" isn't America's HBO.

        HBO has an edition in that area, so several of its countries list the name.
        """
        area = _AREA_WORDS.get(words[0], ())
        return len(area) > 2 and len(self.catalog.markets_like(words[1:]) & {*area}) > 2

    def _parts(self, item: ParsedName) -> list[str]:
        parts: list[str] = []
        for part in item.parts:
            for pattern in (_SPACE_LABEL, _TIGHT_DASH):
                match = pattern.match(part)
                if match and match.group(1) in self._space_labels and not (  # "VN - CA MAU": no Canadian channel
                        parts and self.catalog.markets(_name_words(part))):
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

    def _apart(self, item: ParsedName) -> _Apart:
        """The pieces of a name, which several steps ask for."""
        if item not in self._taken_apart:
            self._taken_apart[item] = self._take_apart(item)
        return self._taken_apart[item]

    def _take_apart(self, item: ParsedName) -> _Apart:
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
        last = _name_words(parts[-1]) if len(parts) > 1 and self._is_mark(parts[:-1]) else ()
        opening = {note for note in item.opening if labels and self._is_label(note)}
        behind: list[str] = []
        short: list[str] = []
        marked = [*words]  # the name without notes that may say where it comes from
        for note in item.notes:
            key = label_key(note)
            note_words = _name_words(note)
            if key in _IGNORED_NOTES or not note_words or len(key) == 1 or _SUBTITLES.fullmatch(key):
                continue
            if key in self._notes and not self._of_one_country(labels) or _COUNTRY_INDEX.get(key) and not (
                    labels and note_words == (key,) and self._begins_a_word(key, words)):
                tail.append(note)
            elif note in opening:  # "(MX) (IZ) Canal 5", "CA (Asian) ARY News"
                behind.append(note)
            elif note_words == (key,) and initials.repeat(key, words) and not self.catalog.markets((*words, key)):
                short.append(key)  # "NBA (ATL) Atlanta Hawks", "New England Cable News (NECN)"
            else:  # "(West)", "(Phoenix)": part of which channel it is
                words.extend(note_words)
                if not (labels and note in item.opening or _is_source(note)):
                    marked.extend(note_words)
        also = [*initials.both_names(words)]
        for key in short:
            if len(key) > 2 and (place := initials.spelled_out(key, words)):  # "NBC New England Cable News (NECN)"
                also.extend(((key, *words[place[1]:]), tuple(words[place[0]:])))
        code = label_key(labels[-1]) if labels else ""  # "RO - CINEMAX RO"
        if not last and len(words) > 1 and words[-1] == code and len(code) <= 3 and code in _COUNTRY_INDEX:
            last = tuple(words[:-1])
        return _Apart(labels, tail, words, behind, tuple(dict.fromkeys(also)), last,
                      tuple(marked) if marked and marked != words else ())

    @staticmethod
    def _begins_a_word(code: str, words: Sequence[str]) -> bool:
        """Whether a code in brackets only abbreviates the name: "NBA (IND) Indiana Pacers", but not "(IND) India TV"."""
        return len(code) == 3 and any(
            len(word) > 5 and word.startswith(code) and word not in _COUNTRY_INDEX for word in words)

    def _is_mark(self, parts: Sequence[str]) -> bool:
        """Whether what stands in front is a code or a general word, and no part of any channel's name: "D2H", "MY-News"."""
        words = [word for part in parts for word in _name_words(part)]
        return all(known_markets(word) or word in _GENERIC or len(word) <= 4 and word not in self.catalog.brands()
                   for word in words)

    def _labels_and_words(
        self, item: ParsedName,
    ) -> tuple[tuple[str, ...], tuple[str, ...], tuple[str, ...]]:
        labels, tail, words, behind, *_ = self._apart(item)
        words = self._without_marks(labels, words)
        if len(labels) > 1 and len(country := known_markets(label_key(labels[-2]))) == 1 and (
                label_key(labels[-1]) in _LANGUAGE_NOTES.get(country[0], ())):
            labels = (*labels[:-2], labels[-1], labels[-2])  # "CA (FR) CANAL D" is Canada's, in French
        brand = [part for part in (*labels, *behind)
                 if label_key(part) != "tv" and not known_markets(label_key(part))][-1:]
        if brand and GENERIC_WORDS.issuperset(label_key(brand[0]).split()) and self.catalog.markets(words):
            brand = []  # "IN-NEWS | India TV" is India TV, and not "News TV India"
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
        if not known and len(found := _AMBIGUOUS_CODES.get(label, ())) > 1:
            # "AR" is Arab or Argentine. France and Egypt list many Arab channels too, but aren't asked.
            for counts in (evidence.exclusives, evidence.listed):
                best, other = sorted(found, key=lambda market: -counts.get(market, 0))[:2]
                if counts.get(best, 0) >= 3 and counts[best] >= 4 * counts.get(other, 0):
                    return (best,)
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
        """What one row says. Every step of a build asks again, so each row is read only once."""
        reading = self._readings.get((name, category))
        if reading is None:
            reading = self._read(name, category)
            if _WITH_A_GAP.search(str(name or "")):
                reading = self._read(self.catalog.restored(name, reading.markets), category)
            self._readings[name, category] = reading
        return reading

    def _read(self, name: str, category: str) -> ChannelReading:
        if _PICTURE_PLUS.search(plain := _plain(name)):
            name = _PICTURE_PLUS.sub(r"\1", plain)
        item = split_name(name)
        labels, words, joined = self._labels_and_words(item)
        if "oula" in words and not _MOROCCO.isdisjoint((
                *(word for label in labels for word in label.split()), *label_key(category).split())):
            words, joined = (tuple("aoula" if word == "oula" else word for word in name) for name in (words, joined))
        apart = self._apart(item)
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
        coded = [label for label in labels if known_markets(label) or label in _AMBIGUOUS_CODES and self._settle(
            label, self.labels.get(label, LabelEvidence()))]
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
        quality = frozenset(_words(_plain(name))) & (_HIGH_QUALITY | _COASTS)
        if _CHANNEL_IN_4K.search(_plain(name)):
            quality |= {_BY_NUMBER_IN_4K}
        preferred = ()
        if len(markets) > 1:  # "LAT - CARACOL" in "|AM| COLOMBIA"
            preferred = tuple(m for m in self._category_markets(category) if m in markets)
            if len(preferred) != 1:  # "LAT| MEXICO"
                preferred = tuple(m for m in (self._country_of_category(category),) if m in markets)
        about = {*labels, *(word for label in labels for word in label.split()), *category_label.split()}
        radio = self._layout(name, category) in self._radio_layouts
        receives = not about.isdisjoint(_BANGLADESH) and (not markets or markets == (_INDIA,))
        if receives and not markets:
            markets, evidence = (_INDIA,), "label"
        spelled_out = {" ".join(pair) for label in (*labels, category_label) for pair in pairwise(label.split())}
        named = receives or any(set(known_markets(words)) & set(markets) for words in about | spelled_out)  # "united kingdom"
        opening = {label_key(note) for note in item.opening}  # "US (TUBI) Lone Star" is Lone Star
        folder = tuple(category_label.split())
        short = {label for label in labels for word in folder if word in _AREA_WORDS and word.startswith(label)}  # "AZ" for Azam
        south_asian = len(words) > 1 and (markets == (_INDIA,) or not about.isdisjoint(_NEAR_INDIA))
        return ChannelReading(
            labels, words, joined, markets, evidence, quality,
            preferred if len(preferred) == 1 else (),
            named=named,
            unique_only=(
                bool((about - short) & _NO_FEED_WORDS) and not set(words) & _NO_FEED_WORDS
                and not any(known_markets(label) for label in labels) and not receives),
            shared_initials=(
                evidence.endswith("category") and not named and "".join(words) in self._shared_initials),
            no_guide="radio" in about or radio or bool(_HEADING.match(str(name or ""))), radio=radio,
            elsewhere=elsewhere, home=home, without_plus=without_plus if without_plus != words else (),
            resold=() if any(_close(mine, theirs) for mine in markets for theirs in sold_in) else tuple(sold_in),
            sold_to=self._sold_to(labels, category_label, markets) if evidence == "label" else "",
            editions=_editions((*home, *markets), about, words),
            branded=any(  # but "Sport | Ar: Abu Dhabi Sports 1" only says what kind of channel it is
                len(label) > 3 and label not in opening and not GENERIC_WORDS.issuperset(label.split())
                and not self._label_markets((label,), category_label)[0] for label in labels),
            carried=words[1:] if words and words[0] == self._companies.get(category_label) else (),
            in_europe=words[:-1] if south_asian and words[-1] in _FOR_EUROPE else (),
            in_america=words[:-1] if south_asian and words[-1] in _FOR_AMERICA else (),
            also=(*apart.also, *(((apart.words[-1], *words),) if (  # "MY - AWANI [ASTRO]" is Astro Awani
                len(words) and [*words] == apart.words[:-1] and len(apart.words[-1]) > 2) else ())),
            last=apart.last, unmarked=apart.unmarked, folder=folder, rakuten="rakuten" in map(label_key, item.notes))

    def _sold_to(self, labels: Sequence[str], category: str, markets: tuple[str, ...]) -> str:
        """The country that gets India's or China's channel: "US (Hindi) Aaj Tak", "US Asian SUN TV (Tamil)".

        Each code counts as this list means it: "MY" can be Malayalam.
        """
        if markets != (_INDIA,) and not (len(markets) == 1 and markets[0] in _EDITIONS_ABROAD):
            return ""
        meant = {self._label_markets((label,), category)[0] for label in labels
                 if label not in _LANGUAGE_NOTES[_INDIA]} - {(), markets}
        country = next(iter(meant))[0] if len(meant) == 1 and len(next(iter(meant))) == 1 else ""
        return "" if country in _EDITIONS_ABROAD and markets != (_INDIA,) else country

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
        if reading.sold_to:  # India's hours are no other country's
            stays = current in _markets_sold(reading) and not _american_namesake(reading, epg_id)
            return () if stays else self.candidates(reading), stays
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
        if reading.radio:
            return self._radio_station(reading)
        if reading.no_guide or reading.shared_initials:
            return ()
        if reading.sold_to:
            return self._as_sold_there(reading)
        markets = () if reading.resold else reading.markets
        own = self._resold_there(reading) if reading.resold else (
            *self._language_editions(reading), *self._own_candidates(reading)) or self._in_its_language(reading)[0]
        if _of_bangladesh(reading):
            own = tuple(epg_id for epg_id in own if not _indian_namesake(epg_id))
        own = own or self._american(reading) or self._in_europe(reading)
        names = (reading.joined, reading.words, reading.without_plus)
        streaming = next(filter(None, (
            self.catalog.streaming(words, markets) for words in (names[:1] if reading.branded else names))), ())
        abroad = next(filter(None, (self.catalog.worldwide(words, markets) for words in (*names, reading.carried))), ())
        if reading.rakuten:
            own = streaming = ()
        found = tuple(dict.fromkeys((*own, *streaming, *abroad[:_GUIDES_FROM_ABROAD])))
        if _BY_NUMBER_IN_4K in reading.quality and any(map(_says_4k, found)):
            found = tuple(filter(_says_4k, found))
        if not found and reading.named and len(markets) == 1:
            return next(filter(None, (
                self.candidates(replace(reading, words=name, joined=(), without_plus=(), also=(), last=(), unmarked=()))
                for name in self._barer_names(reading))), ())
        return tuple(epg_id for epg_id in found if not _american_namesake(reading, epg_id))

    def _radio_station(self, reading: ChannelReading) -> tuple[str, ...]:
        """".UK = BBC 2" is "BBC.R2.uk" and ".IRE = RTE 2" is "RTÉ.2FM.uk", never the television channels of those names.

        "Gold" isn't "U.and.GOLD.HD.uk": no radio station is listed in HD.
        """
        words = reading.words
        names = [(*words[:at], "radio", *words[at:]) for at in range(len(words), 0, -1)]
        names += [(*words[:-1], name) for name in (f"r{words[-1]}", f"{words[-1]}fm")] if (
            words and words[-1].isdecimal()) else [words]
        found = next(filter(None, (self._own_candidates(replace(
            reading, words=name, joined=name, without_plus=(), also=(), last=())) for name in names)), ())
        return () if any("hd" in epg_id.casefold().split(".") for epg_id in found) else found

    @staticmethod
    def _barer_names(reading: ChannelReading) -> Iterator[tuple[str, ...]]:
        """What is left of a name that nobody lists without its source, its country and its network:
        "US (RK) Grit Xtra", "CA (Asian) CA SS TV", "Deal or No Deal: Powered by Banijay"."""
        if reading.unmarked and not GENERIC_WORDS.issuperset(reading.unmarked):
            yield reading.unmarked
        if len(reading.words) > 1 and len(reading.words[0]) == 2 and _COUNTRY_INDEX.get(reading.words[0]) == reading.markets:
            yield reading.words[1:]
        for name in (reading.joined, reading.words, reading.unmarked):
            yield from network_names.other_names(name, GENERIC_WORDS)

    def _resold_there(self, reading: ChannelReading) -> tuple[str, ...]:
        """"AR (TO) Al Jadeed" in "US | Entertainment": what America or Canada list.

        "AR (TO) MTV" is Lebanon's, and not America's: many countries have an
        MTV, but no Arab guide. And which of the two Zee TVs this is stays open.
        """
        known = self.catalog.markets_like(reading.words)
        if (_NORTH_AMERICA.isdisjoint(reading.resold) or "".join(reading.words) in _EDITION_IN_EACH
                or known.isdisjoint(reading.markets) and len(known - _NORTH_AMERICA) > 3):
            return ()
        return next(filter(None, (self._own_candidates(replace(  # its whole name: "Just In" isn't America's JUST
            reading, markets=(market,), labels=(), last=(), resold=()))
            for market in sorted(_NORTH_AMERICA, reverse=True))), ())

    def _as_sold_there(self, reading: ChannelReading) -> tuple[str, ...]:
        """India's channels as another country gets them: "ATN.Vijay.TV.ca" for "US (IN) Vijay TV".

        They run at other hours there, often with other programmes: of 65 that
        America and Canada list, 11 had India's hours. So India's own listing
        is never used. "US Asian Zee (Kannada)" is no other Zee there either.
        And "US (TW) CTV" isn't Canada's.
        """
        if reading.markets != (_INDIA,) and "".join(reading.words) in _AMERICAN_NAMESAKES:
            return ()
        editions = self._language_editions(replace(reading, home=()))
        if reading.editions and not editions and reading.words in self._sold_in_no_language:
            return ()  # "TV Asia (Telugu)" beside "(Hindi) TV Asia"
        find = self._language_editions if editions else self.candidates
        return next(filter(None, map(find, _editions_sold(reading))), ())

    @cached_property
    def _sold_in_no_language(self) -> frozenset[tuple[str, ...]]:
        """The channels sold abroad that the list names without a language besides Hindi."""
        readings = (self.read(name, category) for name, category in self._rows)
        return frozenset(reading.words for reading in readings if reading.sold_to and not reading.editions)

    def _in_europe(self, reading: ChannelReading) -> tuple[str, ...]:
        """India's and Pakistan's channels as Europe gets them: "COLORS.HD.uk" for "IN - COLORS EU".

        India's own Colors has other hours. "PAK - HUM EU" is "HUM.EUROPE.uk".
        Britain may have another channel of a short or general name: its KTV is
        Kent's, not the Tamil one, and its TV One isn't Pakistan's. What half the
        world calls Discovery is Britain's own there as well. The edition for
        North America, "PAK - GEO TV (NA)", stands in America's guide.
        """
        names = ((*reading.in_europe, "europe"), reading.in_europe) if reading.in_europe else ()
        for market, name in (*(("uk", name) for name in names), *(
                (market, reading.in_america) for market in ("us", "ca") if reading.in_america)):
            own = "".join(
                word for word in name if word not in GENERIC_WORDS | _FOR_EUROPE and not word.isdigit())
            if len(own) < 3 or len("".join(name)) < 5 or len(self.catalog.markets_like(name)) > _COUNTRIES_OF_A_BRAND:
                continue
            if found := self._own_candidates(replace(
                    reading, words=name, joined=name, markets=(market,), named=True, unique_only=False,
                    preferred=(), home=(), elsewhere=(), without_plus=(), carried=(), in_europe=(), in_america=(),
                    unmarked=())):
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
        return self.catalog.markets_like(words) | self.catalog.markets_also_named(words)

    def _only_in_north_america(self, words: Sequence[str]) -> bool:
        """"BET Her" and "3ABN", but no name of general words: "Comedy TV" could be anybody's."""
        own = "".join(word for word in words if word not in _GENERIC)
        known = self._known_in(words)
        return len(own) >= 4 and bool(known) and known <= _NORTH_AMERICA

    def renamed(self, reading: ChannelReading, names: TodaysNames) -> tuple[str, ...]:
        """Guides under another name of the channel: MGM+ for "EPIX", VIJAY TV for "STAR VIJAY" (see ``register_names``).

        A row that doesn't name its one country, or is marked for another one,
        needs a name that no other country has: Madagascar's "MATV" isn't
        the French one, but "MOI et CIE (FR)" is only in Canada. Where no
        country is named at all, the channel's own may be known (``at_home``).
        """
        if reading.sold_to:
            return next(filter(None, (self.renamed(there, names) for there in _editions_sold(reading))), ())
        markets = reading.home or reading.preferred or reading.markets
        if not markets:
            return self.at_home(reading, names)
        if (reading.no_guide or reading.unique_only or reading.shared_initials or reading.resold or reading.rakuten
                or _of_bangladesh(reading)):  # which no guide source lists
            return ()
        if only := self._its_only_listing(reading, names):
            return only
        own = self._arab_country(reading) if markets == (ARAB,) else ""
        found = {(market, name) for market in markets for words in {reading.words, reading.joined, reading.carried}
                 if words and (name := names.of(market, words, own))}
        if not found and reading.named and len(markets) == 1 and self._says_only(reading, markets[0]):
            return self._without_its_kind(reading, markets[0], names)
        area = len(markets) == 1 or markets in map(known_markets, (*reading.labels, *reading.folder))  # "DSTV"
        if len({name for _, name in found}) != 1 or len(found) > 1 and not area:
            return ()  # one name written down for several countries of an area is no second opinion
        for market, name in sorted(found, key=lambda item: markets.index(item[0])):
            if (reading.named and area and self._says_only(reading, market) or name.only_here) and not (
                    name.eastern and "east" not in reading.quality):
                if listed := self.listed_as(reading, market, name):
                    return listed
        return ()

    @staticmethod
    def _arab_country(reading: ChannelReading) -> str:
        """Whose channel a row of the Arab feed is, "eg" in "EG: AL OULA" and in "Egypt | News", or ""."""
        for words in ([word for label in reading.labels for word in label.split()], reading.folder):
            if said := {_ARAB_COUNTRIES[word] for word in words if word in _ARAB_COUNTRIES}:
                return said.pop() if len(said) == 1 else ""
        return ""

    def _without_its_kind(self, reading: ChannelReading, market: str, names: TodaysNames) -> tuple[str, ...]:
        """"POGO" for "Pogo Kids", and "Ishwar TV" for "Ishwar TV Devotional".

        The last word may only say what the register knows of the channel
        anyway, and the whole name be nobody's, nor how one begins: "Nile News"
        isn't Nile TV, and "CNN News" in India is CNN News18. In a folder of
        religious channels nobody else is called "Devotional".
        """
        for words in filter(None, dict.fromkeys((reading.joined, reading.words))):
            name, kinds = words[:-1], _SAYS_THE_KIND.get(words[-1], frozenset())
            known = kinds & {*names.kinds.get((market, shortened_names.tokens(name)), ()), *(
                _RELIGIOUS if any(_SAYS_THE_KIND.get(word) == _RELIGIOUS for word in reading.folder) else ())}
            if (not known or not name or market in names.countries.get(shortened_names.tokens(words), ())
                    or self.catalog.begins(market, words)):
                continue
            shorter = replace(reading, words=name, joined=(), also=(), last=())
            if found := (*self._language_editions(shorter), *self.catalog.in_other_words(market, name)):
                return tuple(sorted(dict.fromkeys(found), key=lambda epg_id: _variant_order(epg_id, shorter)))
            if other := names.of(market, name):
                return self.listed_as(shorter, market, other)
        return ()

    @staticmethod
    def _says_only(reading: ChannelReading, market: str) -> bool:
        """Whether no label of the row names another country. "CA NOOVO (FR)" is in French, and "US (Arabic) ART America"
        is the Arab network's channel for America."""
        return all(market in (known_markets(label) or (market,)) or label in _LANGUAGE_NOTES.get(market, ())
                   or market in reading.home and {*reading.markets}.issuperset(known_markets(label))
                   for label in reading.labels)

    def at_home(self, reading: ChannelReading, names: TodaysNames) -> tuple[str, ...]:
        """Guides for a row that names no country, when its name or its folder tells where the channel is at home.

        See ``home_country``. "KIDS" has "Super Hungama", which only India has,
        and "FOOTBALL" has "TNT SPORT 2": Brazil and Chile have one too, but
        most of that folder is British. What more than a few countries list has
        an edition in each ("Baby TV"), and so has a free streaming channel: the
        "Vevo Pop" in "UK | Music" isn't America's, and "Qello Concerts", which
        the register doesn't know, has other hours in Spain, India and America.
        """
        for words in self._names_without_country(reading):
            if any((market, _loose(words)) in self.catalog.rakuten for market in known_markets(" ".join(reading.folder))):
                return ()
            listed, known = self._where_known(words, names)
            home = home_country.find(listed, known, _NEIGHBOUR_OF) if len(listed) <= _COUNTRIES_OF_A_BRAND else ""
            folder = self.categories.get(" ".join(reading.folder), LabelEvidence())
            if not home and folder.leads and folder.market in listed and any(
                    folder.market == country or _close(folder.market, country) for country in known):
                home = folder.market
            if home not in {"us", *known} and ("us", _loose(words)) in self.catalog.streamed:
                return ()
            if home and (found := self._own_candidates(replace(
                    reading, words=words, joined=words, markets=(home,), named=True, without_plus=(), carried=(), also=(),
                    last=()))):
                return found
            # A network's 4K channel has its own programmes: "Astro SuperSport UHD" isn't today's Astro Premier League.
            if (not listed and len(only := names.countries_of(words)) == 1 and (other := names.of(*only, words))
                    and (not other.words or {*words} <= {*other.words} or {"4k", "uhd"}.isdisjoint(reading.quality))):
                return self.listed_as(replace(reading, words=words, joined=words, markets=(*only,), named=True),
                                      *only, other)
        return ()

    def _names_without_country(self, reading: ChannelReading) -> tuple[tuple[str, ...], ...]:
        """The names of a row that says nothing about its country, if they are names: not "Golf TV" or "4K 1", nor the
        show that a folder "24/7 CineMania" repeats."""
        if (reading.markets or reading.no_guide or reading.unique_only or reading.shared_initials
                or {"24", "7"}.issubset(reading.folder)
                or not home_country.FOR_ADULTS.isdisjoint((*reading.folder, *reading.labels, *reading.words))
                or not all(home_country.says_topic(label, reading.folder) for label in reading.labels)):
            return ()
        own = {words: "".join(word for word in words if word.isalpha() and word not in GENERIC_WORDS | home_country.TOPICS)
               for words in (reading.joined, reading.words) if words}
        return tuple(words for words, letters in own.items() if len(letters) > 3 or len(letters) == 3 and len("".join(words)) > 5)

    def _where_known(self, words: Sequence[str], names: TodaysNames) -> tuple[set[str], set[str]]:
        """The countries of the guide source, and those of the register, that have a name or its brand: "Sony Ten 2" and
        "Sony Ten"."""
        listed, known = set(), set()
        for name in dict.fromkeys((tuple(words), tuple(word for word in words if not word.isdigit()))):
            listed |= self._known_in(name)
            known |= self._registered_in(name, names)
        return listed, known

    @staticmethod
    def _registered_in(words: Sequence[str], names: TodaysNames) -> set[str]:
        """The countries where the register has a channel of this name, as the guide source calls them."""
        name, other = shortened_names.tokens(words), {"sport": "sports", "sports": "sport"}
        found = set()
        for spelled in (name, tuple(other.get(word, word) for word in name)):
            for form in (spelled, tuple(word for word in spelled if word not in _TV_WORDS | {"network"})):
                found.update(feeds[0] if len(feeds := _COUNTRY_INDEX.get(country, ())) == 1 else country
                             for country in names.countries.get(form, ()))
        return found

    def known_in_its_area(self, reading: ChannelReading, names: TodaysNames) -> bool:
        """Whether a country of the row's area has a channel of this name, by the register: Jamaica's "Love TV"."""
        return len(reading.markets) > 2 and not self._registered_in(reading.words, names).isdisjoint(reading.markets)

    def listed_as(self, reading: ChannelReading, market: str, name: TodaysName) -> tuple[str, ...]:
        """The country's guides under each of these names, best first.

        "Шансон.ТВ.International" has other hours than "SHANSON TV", so a row
        gets the edition for abroad only when it says so.
        """
        found = dict.fromkeys(epg_id for words in (name.words, *name.further) if words for epg_id in self._own_candidates(
            replace(reading, words=words, joined=words, without_plus=(), markets=(market,), preferred=(), home=(),
                    elsewhere=())))
        found = tuple(epg_id for epg_id in found if not {"international", "internacional"}.isdisjoint(reading.words)
                      or "international" not in _words(epg_id.replace(".", " ")))
        if found or reading.branded:  # "24/7: Nash Bridges" is the provider's own loop, not the free channel
            return found
        return next(filter(None, (
            self.catalog.streaming(words, (market,)) for words in (name.words, *name.further) if words)), ())

    def _shortened(self, reading: ChannelReading) -> frozenset[str]:
        """"SKY SPORTS PL" is "SkySp.PL.HD" in the guides.

        Only when the row itself names its country, because a short name fits
        something in most countries.
        """
        if len(reading.markets) != 1 or not reading.named or reading.unique_only:
            return frozenset()
        return next(filter(None, (
            self.catalog.shortened(reading.markets[0], words)
            for words in dict.fromkeys((reading.joined, reading.words, reading.carried, *reading.also)) if words)), frozenset())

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

    def alike(self, reading: ChannelReading, names: TodaysNames = NO_NAMES) -> tuple[tuple[str, ...], ...]:
        """Each country's listings of the name, best first, when several countries of the row's area have it,
        or several of those that share a language.

        "LAT - FORO TV" stands in Mexico's guide and in El Salvador's, and
        "Court TV" in a folder "NEWS" in America's and Britain's. Only the
        programmes can tell whether that is one channel. A row without any
        country needs a name that the register has in none of the others:
        Mexico's Antena TV isn't the one in the Czech and the Polish guide.
        """
        if (reading.no_guide or reading.unique_only or reading.resold or reading.sold_to or reading.rakuten
                or reading.home or "east" in reading.quality):  # Canada's Cinelatino and America's Univision East
            return ()
        for words in (reading.joined, reading.words, reading.without_plus, reading.carried, reading.unmarked):
            if all(word.isdigit() or word in GENERIC_WORDS for word in words) and (  # "Extra", but not "Pink Extra"
                    words[:2] != ("canal", "plus") or not reading.named):
                continue
            anywhere, at_home = (), self._registered_in(words, names)
            if not reading.markets and words in self._names_without_country(reading) and at_home <= self._known_in(words):
                anywhere = sorted(self._known_in(words), key=lambda market: (
                    market not in at_home, -self._carried[market], market))
            next_door = self._next_door(reading, words, at_home)
            for tier in (reading.preferred, _in_one_language(reading.markets), reading.markets, next_door, anywhere):
                listed = [ids for market in tier if (
                    ids := self.catalog.family(market, words) | self.catalog.also_named(market, words))]
                if listed:
                    return tuple(
                        tuple(sorted(ids, key=lambda epg_id: _variant_order(epg_id, reading))) for ids in listed
                    ) if len(listed) > 1 or tier is next_door else ()
        return ()

    def _next_door(self, reading: ChannelReading, words: Sequence[str], at_home: Collection[str]) -> tuple[str, ...]:
        """Where else in Africa a channel is listed that its own country's guide doesn't have.

        "DSTV: Wasafi TV (Tanzania)" stands in Kenya's guide, because one company serves many countries there.
        The name must be one channel's: Uganda and Kenya have an NTV each. What the company calls its own,
        "DSTV: AfricaMagic Epic [ZA]", is the same in all its guides.
        """
        if len(reading.markets) != 1 or not reading.named or reading.markets[0] not in _AFRICA:
            return ()
        if company := next((area for label in reading.labels if len(area := known_markets(label)) > 1 and (
                reading.markets[0] in area)), ()):
            return tuple(market for market in company if market != reading.markets[0])
        listed = self._known_in(words)
        return tuple(market for market in _AFRICA if market in listed) if (
            listed <= {*_AFRICA} and len(at_home) < 2 and at_home <= {*_AFRICA}) else ()

    def _sounding(self, reading: ChannelReading) -> frozenset[str]:
        """"PERVIY KANAL" is "Первый.канал.(Россия).[RU].ua" in the guides, and "KESHET 12" is "קשת.il".

        A channel that comes from elsewhere is the same one only when no other
        country has the name: "viju History", but not "Animal Planet". Ukraine
        has no edition of its own where its feed lists none, so it gets that
        one: "Discovery.Восточная.Европа.[EU].ua".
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
        unlisted = [name for name in names if market == "ua" and not (
            self.catalog.family(market, name) or self.catalog.also_named(market, name))]
        return next(filter(None, (
            *(self.catalog.sounding(country, name) for country, choice in (
                (market, names), (_LISTED_TOGETHER.get(market, ""), names), (_RECEIVED_FROM_ELSEWHERE, only_here))
              if country for name in choice),
            *(self.catalog.sounding(_RECEIVED_FROM_ELSEWHERE, name, any_edition=True) for name in unlisted))), frozenset())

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

    def _its_only_listing(self, reading: ChannelReading, names: TodaysNames) -> tuple[str, ...]:
        """The network's one listing when the row adds a language: "NAT GEO TAMIL" is National Geographic.

        "Zee News Tamil" isn't Zee News, which has listings in other languages,
        and "Aaj Tak Bangla" is a channel of its own for the register. Without
        its language, a name must be more than a letter or a brand that many
        names begin with: "Punjab Star" isn't Star, nor "The Q Marathi" Q.
        """
        own, others, plain = self._in_its_language(reading)
        left = [word for word in shortened_names.tokens(named_language.without_language(_INDIA, reading.words)) if word != "the"]
        if own or others or not plain or not names.countries or not left or (
                _INDIA in names.countries.get(shortened_names.tokens(reading.words), ())):
            return ()
        return () if len(left) == 1 and (
            len(left[0]) < 3 or len(self.catalog._family_of(_INDIA, left[0])[1]) >= _A_FAMILY) else plain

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
        if _of_bangladesh(reading) and _indian_namesake(epg_id) or _american_namesake(reading, epg_id):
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
        names = [reading.joined, reading.words, reading.without_plus, reading.carried, *reading.also]
        if len(markets) == 1:
            names.append(station_names.without_province(markets[0], reading.words))
        # Their feed writes "REN TV International" in Latin letters, and "РЕН ТВ" in its own.
        if (_WHERE_RECEIVED | {hebrew_names.MARKET}).issuperset(markets) and (found := self._sounding(reading)):
            return tuple(sorted(found, key=lambda epg_id: _variant_order(epg_id, reading)))
        for words in names:
            shared = [_SHARED_BROADCAST[m] for m in markets
                      if m in _SHARED_BROADCAST and reading.named]
            for tier in (reading.home, reading.preferred, _in_one_language(markets), markets, shared):
                own = {m: self.catalog.family(m, words) for m in tier}
                also = {m: self.catalog.also_named(m, words) for m in tier}
                found = [m for m in tier if own[m]] or [m for m in tier if also[m]]
                # "ESPN.Caribbean.jm" is the whole area's, "Canal.ESPN.(República.Dominicana).do" isn't.
                areas = {word for word in _words_of_area(tuple(tier)) if word not in "".join(words)}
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
        for market, words in self._without_the_country(reading):
            family = [epg_id for epg_id in self.catalog.family(market, words) or self.catalog.also_named(market, words)
                      if reading.quality & {"4k", "uhd"} or not {"4k", "uhd"} & {*_words(epg_id.replace(".", " "))}]
            if len({self.catalog.ids.get(epg_id, epg_id) for epg_id in family}) == 1:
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
        if reading.named and len(markets) == 1:
            last = reading.last or self._without_kind(markets[0], reading.words)
            if last and (found := self._own_candidates(replace(reading, words=last, joined=(), also=(), last=()))):
                return found
            if not reading.unique_only and (found := next(filter(None, (
                    *(self.catalog.longer(markets[0], words) for words in (reading.words, *reading.also)),
                    self.catalog.by_initials(markets[0], reading.words),
                    *(self.catalog.in_other_words(markets[0], words) for words in (
                        other_words.variants(markets[0], reading.words) if self._says_only(reading, markets[0]) else ())
                      ))), None)):
                return tuple(sorted(found, key=lambda epg_id: _variant_order(epg_id, reading)))
        if reading.named and len(markets) > 1 and all(markets[0] in _NEIGHBOUR_OF.get(other, ()) for other in markets[1:]):
            return self._own_candidates(replace(reading, markets=markets[:1]))  # "DSTV" is South Africa's, and sold next door
        return broadcaster_listing.guides(
            reading.joined or reading.words, reading.markets, self.catalog.broadcaster,
            elsewhere=self.catalog.broadcaster_elsewhere)

    def _without_the_country(self, reading: ChannelReading) -> Iterator[tuple[str, tuple[str, ...]]]:
        """"ESPN Argentina" and "Argentina Pakapaka" are Argentina's ESPN and Pakapaka. Not where the rest is a channel
        for the whole world: "CNN Philippines" wasn't CNN International."""
        words, markets = reading.words, reading.markets
        for word, rest in ((words[-1], words[:-1]), (words[0], words[1:])) if len(words) > 1 else ():
            country = _COUNTRY_INDEX.get(word, ()) if word in _LANDS else tuple(
                market for market in markets if len(markets) == 1 and word in _OWN_LANGUAGE.get(market, ()))
            if len(country) == 1 and country[0] in markets and not worldwide_channels.is_one("".join(rest)):
                yield country[0], rest
        if len(markets) == 1 and (rest := self.catalog.without_land(markets[0], words)):
            yield markets[0], rest

    def _without_kind(self, market: str, words: tuple[str, ...]) -> tuple[str, ...]:
        """"3ABN Latino" for "Religious 3ABN Latino": a kind of channel that no name in the country begins with.

        "Sport TV 2" isn't TV2, so words that names are made of don't count.
        """
        return words[1:] if words[:1] and words[0] in _KINDS and not GENERIC_WORDS.issuperset(words[1:]) and not (
            self.catalog.begins(market, words[:1])) else ()


def profiles_by_server(
    rows: Iterable[tuple[str, str, str]], catalog: GuideCatalog,
) -> dict[str, ListProfile]:
    """One profile per provider from (server, channel name, category) rows."""
    by_server: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for server_id, name, category in rows:
        by_server[server_id].append((name, category))
    return {server_id: _profile_of(tuple(items), catalog) for server_id, items in by_server.items()}


def behind_empty_ones(
    asking: Mapping[Any, tuple[ListProfile, ChannelReading, Sequence[str]]], catalog_ids: Iterable[str],
    names: TodaysNames = NO_NAMES,
) -> dict[Any, tuple[str, ...]]:
    """Other listings for the channels whose own ones (the last of each three) have no programmes now.

    "Al.Nahar.Arabic.sa" is empty and hid "Al.Nahar.TV.ae", which is full. Only the same name in another spelling
    counts, with "TV", "channel" or "network" or without: "Discovery.sg" isn't Discovery Asia. And a 4K channel that is
    listed for itself has its own programmes: "Now.Sports.2.hk" doesn't stand in for "Now.Sports.4K.2.hk".
    """
    empty = {epg_id for *_, epg_ids in asking.values() for epg_id in epg_ids}
    if not empty:
        return {}
    others = GuideCatalog._read(tuple(epg_id for epg_id in catalog_ids if epg_id not in empty))
    profiles = {profile: profile.choosing_from(others) for profile, *_ in asking.values()}
    result = {}
    for key, (profile, reading, epg_ids) in asking.items():
        if any("hq" in _words(shortened_names.split_capitals(epg_id).replace(".", " ")) for epg_id in epg_ids):
            continue  # "CBS.Sports.HQ.us" and "ShopHQ.us" are whole names, not CBS Sports and a shop
        listed = {parsed for epg_id in epg_ids if (parsed := parse_guide_id(epg_id, by_capitals=True))}
        called = {reading.words, *(name for _, name in listed)}
        in_4k = not reading.quality.isdisjoint(_ULTRA) and any(map(_says_4k, epg_ids))
        found = dict.fromkeys((*profiles[profile].candidates(reading), *profiles[profile].renamed(reading, names)))
        if own := tuple(epg_id for epg_id in found if (parsed := parse_guide_id(epg_id, by_capitals=True))
                        and any(parsed[0] == market for market, _ in listed) and (not in_4k or _says_4k(epg_id))
                        and any(_same_in_another_spelling(parsed[1], name) for name in called)):
            result[key] = own
    return result


def _says_4k(epg_id: str) -> bool:
    return not _ULTRA.isdisjoint(_words(epg_id.replace(".", " ")))


def _same_in_another_spelling(words: Sequence[str], name: Sequence[str]) -> bool:
    """"CTV Comedy" and "CTV.COMEDY.CHANNEL", "MBC Drama+" and "MBC+.Drama", "MBC Maser" and "MBC.Masr".

    Nothing proves the find here, so a word may be left out or have one other vowel, but not be written shorter: "Zee
    Cinema" isn't Zee Cinemalu, "Band SP" isn't Band Sports and "Al Hawyah" isn't Al Hayah. Nor may one word stand for
    another ("Weather Channel" and "Weather Network"), or only a topic be left: "Tennis TV" isn't Tennis. A country's
    name says more than that: Sky Sport Austria 3 isn't Sky Sport 3.
    """
    one, other = ([_ONE_SPELLING.get(word, word) for word in shortened_names.tokens(part)] for part in (words, name))
    if sorted(one) == sorted(other):
        return True
    (first, silent), (second, unsaid) = (
        ([word for word in tokens if word not in _LEFT_OUT[1]], {*_LEFT_OUT[1].intersection(tokens)}) for tokens in (one, other))
    if silent and unsaid and silent != unsaid or all(
            word in GENERIC_WORDS or word.isdigit() or len(word) == 1 for word in first):
        return False
    return "".join(first) == "".join(second) or sorted(first) == sorted(second) or (
        silent == unsaid and len(first) == len(second) > 1 and [
            shortened_names.another_vowel(*pair) for pair in zip(first, second) if pair[0] != pair[1]] == [True])


# A build asks five times for the same lists, and a profile reads every name once.
_catalog_of = lru_cache(maxsize=4)(GuideCatalog._read)
_profile_of = lru_cache(maxsize=12)(ListProfile)


def _of_bangladesh(reading: ChannelReading) -> bool:
    """Whether a row is one of Bangladesh's stations, which stand among the Bengali channels of India."""
    return not {"bangla", "bengali", *_BANGLADESH}.isdisjoint((*reading.editions, *reading.words, *reading.labels)) and (
        named_language.bangladeshi(reading.words))


def _markets_sold(reading: ChannelReading) -> tuple[str, ...]:
    """Where the edition of the country that gets a channel is listed: also next door, in North America."""
    country = reading.sold_to
    if country not in _NORTH_AMERICA or "".join(reading.words) in _EDITION_IN_EACH:
        return (country,)
    return (country, *sorted(_NORTH_AMERICA - {country}))


def _editions_sold(reading: ChannelReading) -> list[ChannelReading]:
    """The row as if it were a channel of the country that gets it, and then of the one next door."""
    labels = tuple(label for label in reading.labels if known_markets(label) != reading.markets)
    return [replace(reading, sold_to="", labels=labels, markets=(market,), home=(), preferred=(), elsewhere=())
            for market in _markets_sold(reading)]


def _american_namesake(reading: ChannelReading, epg_id: str) -> bool:
    """Whether a channel from abroad only shares its name with one of America's: "TV.ONE.HD.us2" for "US (Urdu) TV One"."""
    return "".join(reading.words) in _AMERICAN_NAMESAKES and guide_market(epg_id) in _NORTH_AMERICA and (
        bool(reading.resold) or not _SOUTH_ASIAN.isdisjoint((*reading.labels, *reading.folder)))


def _indian_namesake(epg_id: str) -> bool:
    """An Indian listing that isn't Bengali: "NTV.in" is a Telugu channel's."""
    market, words = parse_guide_id(epg_id, by_capitals=True) or ("", ())
    return market == _INDIA and "bengali" not in named_language.languages(market, words, joined=True)


def _only_a_number_in_common(words: Sequence[str], guide: Sequence[str]) -> bool:
    """"CZ - SPORT 1" on "1TV.cz": the name says what the channel shows, the guide's doesn't."""
    row, listed = ({*shortened_names.tokens(name)} - _TV_WORDS for name in (words, guide))
    numbers = {word for word in row if word.isdigit()}
    return bool(numbers) and listed == numbers and bool(row - numbers) and _TOPICS.issuperset(row - numbers)


def _variant_order(epg_id: str, reading: ChannelReading) -> tuple[bool | int | str, ...]:
    """The whole country's first, then no separate 4K feed for an ordinary channel, then the same coast, then HD.

    Canada's Sportsnet West and Sportsnet Pacific are two channels, so the word that the row uses counts.
    """
    guide = frozenset(_words(epg_id.replace(".", " "))) & (_HIGH_QUALITY | _COASTS)
    return (
        bool(_IN_ONE_CITY.match(epg_id)),
        edition_names.from_a_neighbour(epg_id),
        edition_names.titles_fewer_can_read(epg_id),
        reading.markets == ("ua",) and not cyrillic_names.says_ukrainian(epg_id),
        epg_id.casefold().endswith("[ua-ru].ua"),  # Ukraine's own channel with Russian titles
        hebrew_names.rank(epg_id),
        bool(guide & {"4k", "uhd"}) and not reading.quality & {"4k", "uhd"},
        ("east" in guide) != ("east" in reading.quality),
        ("west" in guide) != ("west" in reading.quality),
        bool(guide - _COASTS) != bool(reading.quality - _COASTS),
        len(epg_id), epg_id,
    )
