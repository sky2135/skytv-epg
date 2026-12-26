#!/usr/bin/env python3
"""Build the small per-server live sports feed published beside each app guide.

The feed lists sports events found in the same guide data the app downloads,
for a rolling window around the build.  It exists so the app does not have to
re-classify the complete guide to fill its Home "Live now" row: each event is
already deduplicated across channels and lists every stream that carries it.

Precision comes first.  An airing becomes an event only when the guide row
itself looks like a live sports event:

* an explicit live marker (XMLTV ``<live/>`` or a ``Live:``-style title
  prefix in a supported language) plus event structure (a matchup, or a
  competition/sport word), or
* a two-sided matchup on a sports channel lasting at least 90 minutes that
  the guide does not flag as previously shown, that is not a repeat of an
  earlier airing on the same schedule, and that other listings show to be
  played then (``proof_of_play``); or
* a provider event channel whose name announces a dated, timed game.

Highlights, replays, classics, magazines, news/talk shows, studio and
pre/post-game programming are rejected, as are rows dated to an earlier
season.  The feed never contains URLs, credentials or provider hosts: only
stream IDs and the channel names already published in the server metadata.
"""
from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

SCHEMA_VERSION = 1
FEED_KIND = "skytv-live-sports"
PAST_WINDOW_SECONDS = 3 * 3600
FUTURE_WINDOW_SECONDS = 30 * 3600
# Repeats are detected against earlier airings this far before the window.
REPEAT_LOOKBACK_SECONDS = 24 * 3600
# Two teams that play again on the next day don't start sooner than this: a
# game on Saturday evening, the next one on Sunday at noon.
NEXT_GAME_SECONDS = 16 * 3600
MIN_LIVE_MARKED_SECONDS = 20 * 60
MIN_INFERRED_SECONDS = 90 * 60
# A live title without two named sides must fill a real event slot.
MIN_LIVE_UNNAMED_SECONDS = 45 * 60
MAX_EVENT_SECONDS = 12 * 3600
MAX_EVENTS = 1_000
MAX_CHANNELS_PER_EVENT = 32
MAX_TEXT = 120
MAX_FEED_BYTES = 2 * 1024 * 1024

STATUS_LIVE = "live"
STATUS_UPCOMING = "upcoming"
STATUS_ENDED = "ended"

# Strongest first.  ``guide_live_flag`` is the XMLTV <live/> element,
# ``guide_live_title`` a live marker in the guide title, ``guide_schedule`` a
# matchup inferred from an ordinary sports listing, ``provider_schedule`` a
# provider event channel's announced start (not a guide listing).
EVIDENCE_ORDER = (
    "guide_live_flag",
    "guide_live_title",
    "guide_schedule",
    "provider_schedule",
)
_EVIDENCE_RANK = {value: index for index, value in enumerate(EVIDENCE_ORDER)}
_LIVE_EVIDENCE = frozenset({"guide_live_flag", "guide_live_title"})

# Default durations when a provider announces only a start time.
_DEFAULT_PROVIDER_SECONDS = {
    "soccer": 2 * 3600 + 15 * 60,
    "basketball": 2 * 3600 + 30 * 60,
    "ice_hockey": 2 * 3600 + 45 * 60,
    "baseball": 3 * 3600 + 15 * 60,
    "american_football": 3 * 3600 + 30 * 60,
    "cricket": 4 * 3600,
    "mma": 4 * 3600,
    "boxing": 4 * 3600,
}
_DEFAULT_PROVIDER_FALLBACK_SECONDS = 3 * 3600
# No game of two sides takes longer, extra time and build-up included.
_LONGEST_SECONDS = {
    "soccer": 3 * 3600,
    "rugby": 3 * 3600,
    "basketball": 3 * 3600,
    "handball": 3 * 3600,
    "field_hockey": 3 * 3600,
    "volleyball": 3 * 3600 + 30 * 60,
    "ice_hockey": 3 * 3600 + 30 * 60,
    "australian_football": 3 * 3600 + 30 * 60,
    "american_football": 4 * 3600 + 30 * 60,
    "baseball": 4 * 3600 + 30 * 60,
}
# Listings of one game start this close together.
SAME_START_SECONDS = 20 * 60
# The longest build-up that a broadcaster lists under the name of the game.
BUILD_UP_SECONDS = 90 * 60
# Lunch on a day of Test cricket, the longest break between two parts of a game.
PART_BREAK_SECONDS = 3600

_SPACE_RE = re.compile(r"\s+")
_QUALITY_RULES = (
    ("4K", re.compile(r"(?<![A-Za-z0-9])(?:4K|UHD|2160P?)(?![A-Za-z0-9])", re.I)),
    ("FHD", re.compile(r"(?<![A-Za-z0-9])(?:FHD|1080P?)(?![A-Za-z0-9])", re.I)),
    ("HD", re.compile(r"(?<![A-Za-z0-9])(?:HD|720P?)(?![A-Za-z0-9])", re.I)),
    ("SD", re.compile(r"(?<![A-Za-z0-9])SD(?![A-Za-z0-9])", re.I)),
)
_QUALITY_RANK = {"4K": 4, "FHD": 3, "HD": 2, "SD": 1}

_LIVE_PREFIX_RE = re.compile(
    r"^\s*(?:"
    r"live\b(?:\s*[:\-–—|])?|"
    r"en\s+vivo\b\s*[:\-–—|]?|en\s+directo\b\s*[:\-–—|]?|"
    r"en\s+direct\b\s*[:\-–—|]?|direct\s*[:\-–—|]|directo\s*[:\-–—|]|"
    r"ao\s+vivo\b\s*[:\-–—|]?|(?:in\s+)?diretta\b\s*[:\-–—|]?|"
    r"canl[ıi]\b\s*[:\-–—|]?|прямой\s+эфир\b\s*[:\-–—|]?|"
    r"пряко\b\s*[:,\-–—|]?|на\s+живо\b\s*[:\-–—|]?|uživo\b\s*[:\-–—|]?|"
    r"živě\b\s*[:\-–—|]?|na\s+żywo\b\s*[:\-–—|]?|élő\b\s*[:\-–—|]?|"
    r"suora\b\s*[:\-–—|]?|direkte?\b\s*[:\-–—|]?"
    r")\s*",
    re.I,
)
_LIVE_SUFFIX_RE = re.compile(
    r"\s*(?:[-–—|]\s*(?:ao\s+vivo|en\s+vivo|en\s+directo|en\s+direct|diretta)"
    r"|[(\[]\s*(?:live|ao\s+vivo|en\s+vivo|en\s+directo|directo|direto|en\s+direct|"
    r"direct|diretta)\s*[)\]])\s*$",
    re.I,
)
# "(L) PL: Tottenham vs Bournemouth" on Astro, "... (L)" on SPOTV.
_SHORT_LIVE_RE = re.compile(r"^\s*\(L\)\s*(?=\S)|(?<=\S)\s*\(L\)\s*$")
# "Everton v Sunderland LIVE", "PREMIER LEAGUE LIVE: ASTON VILLA v LEEDS UNITED".
_LIVE_BESIDE_SIDES_RE = re.compile(r"(?<=\S)\s+live(?=\s*:|\W*$)", re.I)

# Words that mark a programme as something other than the live event itself.
_EXCLUDED_RE = re.compile(
    r"(?:\(\s*r\s*\)|\[\s*r\s*\]|\(\s*rpt\s*\)|\brepeat\b|\bre-?runs?\b|"
    r"\bhighlights?\b|\bhlts?\b|\bhl\b|\breplays?\b|\bclassics?\b|\bretro\b|"
    r"\brewind\b|\breload\b|\breview\b|\brecap\b|\bround-?up\b|\bmagazin[ee]?\b|"
    r"\bpreview\b|\bantevis[ãa]o\b|\bbest\s+of\b|\bbest\s+moments\b|\bgreatest\b|\bgoals?\s+of\b|"
    r"\bgoals\b|\bnetbusters\b|\bfull\s+impact\b|\bshow\b|\bstudio\b|\bestúdio\b|"
    r"\bestudio\b|\bnews\b|\bnoticias\b|\bnotícias\b|\btalk\b|\bpodcast\b|"
    r"\bdocumentary\b|\bdocumental\b|\bstor(?:y|ies)\b|\blegends?\b|\bicons?\b|"
    r"\bbehind\s+the\s+scenes\b|\bcountdown\b|\bbuild-?up\b|\bpre[-\s]?game\b|"
    r"\bpre[-\s]?match\b|\bpré[-\s]?jogo\b|\bpre[-\s]?race\b|\bpost[-\s]?game\b|\bpost[-\s]?match\b|"
    r"\bpós-?jogo\b|\bpost-?race\b|\banalysis\b|\breaction\b|\btoday\b|\btonight\b|"
    r"\bsportscenter\b|\bcent(?:er|re)\b|\bdesk\b|\bbreakfast\b|\bweekly\b|"
    r"\bdaily\b|\binterview\b|\bmic'?d\b|\binside\b|\bplays\s+of\b|\bfilm\b|"
    r"\bgame\s*plan\b|\bchapters\b|\bspecial\b|\bdebate\b|\bquiz\b|\bdraw\b|"
    r"\bawards?\b|\bceremony\b|\bpress\s+conference\b|\bweigh-?ins?\b|"
    r"\bfantasy\b|\ben\s+diferido\b|\bresumen\b|\bresumo\b|\bmelhores\s+momentos\b|"
    r"\bcompacto\b|\blo\s+mejor\b|\bzusammenfassung\b|\bhöhepunkte\b|"
    r"\bsamenvatting\b|\bsintesi\b|\brésumé\b|\bseason\s+review\b|\byears\b|"
    r"^\s*vt\s*[-–—:]|\bdelayed\b|\bencore\b|\bwhiparound\b|\bredzone\b|"
    r"\bmailbag\b|\btraining\b|\bpractice\s+report\b|\bworkout\b|"
    r"\bgood\s+morning\b|\bnow\b|\bpesagem\b)",
    re.I,
)
_EXCLUDED_CATEGORY_RE = re.compile(
    r"\b(?:talk|news|debate|interview|magazine|documentary|jornalismo|reality|"
    r"weather|classic\s+sport|sports\s+magazine|sports\s+talk|current\s+affairs|"
    r"actuality|public\s+affairs)\b",
    re.I,
)

# Structure that makes a live-marked listing an event rather than a show.
_EVENT_WORD_RE = re.compile(
    r"\b(?:championships?|championnat|campeonato|cup|copa|coupe|coppa|pokal|"
    r"league|liga|ligue|lig|serie\s+a|bundesliga|premiership|eredivisie|"
    r"test|odi|t20i?|twenty20|ipl|bbl|psl|ilt20|sa20|grand\s+prix|gp|"
    r"world\s+cup|series|tour|masters|open|race|racing|qualifying|practice|"
    r"sprint|match|game|final|semi-?finals?|quarter-?finals?|play-?offs?|"
    r"day\s+\d+|round\s+\d+|round|stage|etappe|fights?|fight\s+night|bout|"
    r"darts|snooker|golf|cricket|tennis|rugby|football|soccer|futebol|fútbol|"
    r"futbol|calcio|voetbal|basketball|baseball|hockey|ishockey|volleyball|"
    r"handball|cycling|cyclocross|skiing|ski|biathlon|snowboard|bobsleigh|"
    r"skeleton|luge|athletics|swimming|f1|formula|motogp|nascar|indycar|nfl|"
    r"nba|nhl|mlb|wnba|mls|ncaa|college|afl|nrl|six\s+nations|wwe|aew|ufc|"
    r"boxing|mma|wrestling|curling|judo|judô|ibsf|uefa|fifa|efl|epl|pdc|"
    r"atp|wta|pga|lpga|wsl|shl|khl|a-league|super\s+rugby)\b",
    re.I,
)

# "NFL Live", "College Football Live": studio shows named after a league.
_SHOW_NAMED_LIVE_RE = re.compile(r"\w\s+live\s*$", re.I)
_NAMELESS_SHOW_RE = re.compile(
    r"\b(?:nba\s+tip-?off|layup\s+lines|game\s?day|nfl\s+(?:live|matchup)|football\s+life|"
    r"trophy\s+presentation|bowl\s+trophy|"
    r"mornings|numbers\s+game|espn\s+fc|analyse|b4)\b|\bkick-?off$",
    re.I,
)
_NEWS_CHANNEL_RE = re.compile(r"\bnews\b", re.I)
_US_LEAGUE_RE = re.compile(r"\b(?:nfl|nba|wnba|nhl|mlb|mls|ncaa|college|cfl)\b", re.I)
_EXPLICIT_SEPARATOR_RE = re.compile(
    r"\s+(?:vs\.?|v\.?|versus|@)\s+|\s+(?-i:x|X)\s+", re.I
)
_AT_SEPARATOR_RE = re.compile(r"\s+at\s+", re.I)
_DASH_SEPARATOR_RE = re.compile(r"\s+[-–—]\s+")
_SEGMENT_SPLIT_RE = re.compile(r"\s*[:;|•]\s*")
_PARENTHETICAL_RE = re.compile(r"\s*[(\[][^()\[\]]*[)\]]")
_RANK_RE = re.compile(r"(?:^|\s)#\s*\d{1,2}\s+")
_ORDINAL = r"(?:\d+(?:st|nd|rd|th)|first|second|third|fourth|fifth)"
# Which game it is, not who plays: "RSA v ENG 2nd Test D1", "Sharks v Saints Final Coverage",
# "Aston Villa v Leeds United Premier League Matchweek 17 2026/2027".
_BEHIND_SIDE_RE = re.compile(
    rf"(?<=\S)\s+(?:(?:{_ORDINAL}\s+)?(?:test|t20i?|odi)(?:\s+match)?(?:\s+\d+)?|"
    rf"{_ORDINAL}(?:\s+(?:leg|match|game|day))?|"
    r"(?:day|game|match|round|week|matchweek|matchday|session)\s+\d+|(?:mw|md|r|d|s|g)\d+|"
    r"(?:quarter|semi)[-\s]?finals?|(?:grand\s+)?final|(?-i:[EGPQS]F)|(?:19|20)?\d{2}\s*/\s*(?:20)?\d{2}|"
    r"(?:premier|champions|europa|conference)\s+league|la\s?liga|serie\s+a|bundesliga|ligue\s+1|fa\s+cup|"
    r"prem\s+rugby|coverage|goal\s+rush)$",
    re.I,
)
_BEFORE_SIDE_RE = re.compile(
    rf"^(?:(?:19|20)\d{{2}}\s+)?(?:(?:week|matchweek|matchday|round|game|match|day)\s+\d+|(?:mw|md|r)\d+|"
    rf"{_ORDINAL}\s+(?:test|t20i?|odi)|final)\)?[\s:–-]+(?=\S)",
    re.I,
)
# Some guides run the description on: "v Birmingham City in the Championship", "v Sunderland From Stadio Giuseppe",
# "v Faisalabad. The Women Tape".
_RUN_ON_RE = re.compile(r"(?:\s+(?:(?:from|watch|in\s+the)\b.*|the|in)|(?<=[^\W\d_]{4})\.\s.*)$", re.I)
# "NBA Basketball", and below it "The Boston Celtics host the Miami Heat in NBA regular-season play".
# A full stop behind a longer word ends a sentence, unlike in "St. Louis Blues": "Matchday 17 of Liga. Real Madrid face ...".
_DESCRIBED_SIDE = (
    r"(?:No\.\s?\d+\s+)?(?P<{}>[A-ZÀ-Þ\d][\w'’.&-]*(?:(?<![^\W\d_]{{4}}\.)\s+(?:[A-ZÀ-Þ\d][\w'’.&-]*|and|of|&)){{0,5}}?)"
    r"(?:\s+\(\d[\d-]*\))?"
)
_DESCRIBED_GAME_RE = re.compile(
    r"^(?:(?:Watch|Live)\b[^.]{0,60}\bas\s+)?(?:[Tt]he\s+)?" + _DESCRIBED_SIDE.format("home")
    + r"\s+(?:(?:play\s+)?hosts?(?:\s+to)?|plays?\s+against|faces?|takes?\s+on|(?P<visits>visits?))\s+(?:the\s+)?"
    + _DESCRIBED_SIDE.format("away") + r"(?=\s+(?:at|for|in|on)\s|\s*[.,](?:\s|$)|\s*$)"
)
_DESCRIBED_TEAMS_RE = re.compile(
    r"^The\s+" + _DESCRIBED_SIDE.format("home") + r"\s+and\s+the\s+" + _DESCRIBED_SIDE.format("away")
    + r"\s+\w+\s+teams\s+(?:meet|face\s+off)\b"
)
# "LIVE coverage from Round 10 of the A-League Men between Melbourne City and Auckland FC at AAMI Park".
_DESCRIBED_BETWEEN_RE = re.compile(
    r"^[^.]{0,200}?\b(?i:game|match|fixture|encounter|clash|derby|series|tie|contest|meeting|showdown|play-?off|"
    r"(?:quarter|semi)?-?final|eliminator|league|cup|trophy|championship|nations|men|women)(?:\s+\d{4})?"
    r"\s+between\s+(?:the\s+)?" + _DESCRIBED_SIDE.format("home") + r"\s+and\s+(?:the\s+)?"
    + _DESCRIBED_SIDE.format("away") + r"(?=\s+(?:at|for|from|in|on)\s|\s*[.,](?:\s|$)|\s*$)"
)
# Small words inside a name: "Heart of Midlothian", "Brighton and Hove Albion", "Estudiantes de La Plata".
_NAME_JOINS = frozenset({"&", "and", "da", "de", "del", "der", "di", "do", "du", "la", "le", "of", "y"})
_NUMBER_IN_NAME_RE = re.compile(r"\d+ers|[09]\d|1\.")  # Philadelphia 76ers, Schalke 04, 1. FC Köln
_AROUND_NAME = "\"“”'’()[]-–—,;:|"
_NAME_ENDS_RE = re.compile(r"[,;:|)\]!?]$|(?:(?<=[^\W\d_]{3})|(?<=\w)['’\"”])['’\"”]*\.$")  # not "St. Mirren", "K. Wilson"
# Many guides run on without a full stop: "Everton v Sunderland LIVE coverage", "Hurricanes v Brumbies QF1 Coverage",
# "South Africa v India In the first of three".
_BEHIND_NAME_RE = re.compile(
    r"(?!U\d)[A-Z]{1,2}\d+|\d+(?:st|nd|rd|th)|"
    r"(?i:action|after|both|boxing|coverage|day|ext?|extended|final|footage|from|full|game|group|highlights?|hls|hl|"
    r"hlts|in|it|kick-?off|leg|live|match|matchday|matchweek|on|over|professional|quarter-?finals?|recap|replay|round|"
    r"semi-?finals?|test|the|this|watch|week|with|wrap)"
)
# A name ends in front of these. In front of other small words, such as "welcome", the next sentence has begun.
_AFTER_NAME = frozenset({
    "a", "am", "and", "as", "at", "au", "by", "during", "em", "en", "for", "from", "im", "in", "no", "on", "to", "with",
})
_ARTICLES = frozenset({"a", "an", "the"})  # the word in front of one begins the next sentence: "Take a look back"
# What a description says of a game whose title doesn't: that it is live, or a show about an old game.
_DESCRIBED_AIRINGS = (
    # "PL: Everton v Sunderland LIVE coverage of Match Week 17", "Live coverage from the 3rd Test".
    ("live", re.compile(
        r"\bLIVE(?:\s*:|\s+(?:action|coverage|from)\b|\W*$)|^Live\s+(?:action|coverage)\s+(?:from|of)\b"
    )),
    # "Arsenal v Man Utd Hls Highlights of Match Week 16", "Watch Soccer action highlights as Club Brugge takes on
    # Napoli", "'CAF Champions League Blitz Highlights - Final: ASFAR vs Mamelodi Sundowns'".
    ("highlights", re.compile(
        r"\bHighlights\s+(?:of|[Ff]rom|match|[-–])\s|\b(?i:(?:action|blitz|extended|hls|match)\s+highlights)\b|"
        r"\b(?:A\s+compilation|A\s+recap|Recap|Wrap)\s+(?:of|from)\b"
    )),
    # "Nine presents a replay of the 2026/27 Premier league match", "A chance to relive a classic match",
    # "Take a look back at the best matches between these sides", "2015: Watford v Liverpool Enjoy the greatest ...".
    ("replay", re.compile(
        r"\b(?:presents\s+a|full)\s+replay\s+of\b|\b[Rr]elive\b|\b(?:Here,|We)\s+revisit\b|"
        r"\bA\s+classic\s+match\b|\b(?:A|[Tt]ake\s+a)\s+look\s+back\b|^(?:19|20)\d\d\s*:"
    )),
)
_CALLED_OLD_RE = re.compile(r"\b(?:hl(?:s|ts)?|highlights?|recaps?|repeats?|replays?)\b", re.I)
_LISTING_QUALITY_RE = re.compile(r"\b(?:sd|hd|fhd|uhd|4k)\b", re.I)
_YEAR_RE = re.compile(r"(?<![\d/])((?:19|20)\d{2})(?:\s*[-/]\s*((?:19|20)?\d{2}))?(?![\d])")
_SHORT_YEAR_RE = re.compile(r"['’](\d{2})(?:\s*[-/]\s*['’]?(\d{2}))?\b")
_NEXT_GAME_RE = re.compile(r"^\s*next\s+(?:game|event|match)\s*:", re.I)
_SCHEDULED_PREFIX_RE = re.compile(r"^\s*live\s*\(scheduled\)\s*:\s*", re.I)

# Most channels with "racing" in their name show horses or greyhounds: "Racing TV", "Sky Racing 1", "Dubai Racing".
# "Sault Ste. Marie Greyhounds" plays ice hockey and "Spikers' Turf" is a volleyball league.
_HORSE_RACING = (
    r"\b(?:horse\s+racing|harness\s+racing|greyhound(?:s(?=\s+(?:racing|races?|live)\b))?|thoroughbreds?|"
    r"trav|galopp|hipismo|(?<!spikers\s)(?<!spikers['’]\s)turf(?!\s+wars?\b)|"
    r"(?:sky(?:\s+sports)?|dubai|fanduel)\s+racing|racing(?:\s+(?:tv|uk)|\.com)|tvg|equidia|trackside)\b"
)
HORSE_RACING_RE = re.compile(_HORSE_RACING, re.I)
# What the languages call a sport. None of these names a league.
_SPORT_NAMES = {
    "american_football": r"american\s+football|football\s+am[eé]ricain|f(?:ootball|[uú]tbol|utebol)\s+americano|"
                         r"futbol\s+amerykański|americký\s+fotbal|fotbal\s+american|amerikansk\s+fo(?:tboll|tball|dbold)|"
                         r"американский\s+футбол|американски\s+футбол|αμερικ[αά]νικο\s+ποδ[οό]σφαιρο|amerikan\s+futbolu|"
                         r"amerikai\s+futball|amerikkalainen\s+jalkapallo|američk[ia]\s+(?:fudbal|nogomet)|"
                         r"ameriški\s+nogomet|futboll(?:i)?\s+amerikan",
    "ice_hockey": r"hockey|ice\s+hockey|ishockey|eishockey|hóquei|hockey\s+sur\s+glace|ijshockey|hokej|jääkiekko|"
                  r"jégkorong|хокк?ей",
    "basketball": r"basketball|basquete(?:bol)?|baloncesto|μπάσκετ|basket|pallacanestro|košarka|koszykówka|basketbol|basketbal|"
                  r"basketboll|baschet|kosárlabda|koripallo|баскетбол|ל?כדורסל|ل?كرة\s+السلة",
    "tennis": r"tennis|tênis|tenis|теннис|тенис|теніс|τένις|טניס|ال?تنس|تنس",
    "volleyball": r"volleyball|voleibol|vôlei|volley|βόλεϊ|pallavolo|odbojka|siatkówka|voleybol|volejbal|volei|röplabda|"
                  r"lentopallo|волейбол|ל?כדורעף|ل?الكرة\s+الطائرة",
    "handball": r"handball|balonmano|handebol|andebol|pallamano|χάντμπολ|rukomet|rokomet|piłka\s+ręczna|hentbol|håndbold|"
                r"håndball|handboll|handbal|házená|hádzaná|kézilabda|käsipallo|гандбол|хандбал|ל?כדוריד|ل?كرة\s+اليد",
    "soccer": r"soccer|football|ποδόσφαιρο|futebol|fútbol|futbol|calcio|voetbal|fu(?:ß|ss)ball|piłka\s+nożna|nogomet|fotboll|"
              r"fodbold|jalkapallo|fudbal|fotbal|futbal|fotball|futboll|labdarúgás|футбол|ל?כדורגל|ل?كرة\s+القدم",
}
# Ordered: the first rule whose pattern matches decides the sport.
_SPORT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (sport, re.compile(pattern, re.I))
    for sport, pattern in (
        ("horse_racing", _HORSE_RACING),
        # No sport of its own in the feed, and not tennis.
        ("other", r"\b(?:table\s+tennis|tennis\s+de\s+table|t[eêé]nis\s+de\s+mesa|tenis\s+stołowy|"
                  r"(?:stoln[ií]|namizni)\s+tenis|настольный\s+теннис|ping[\s-]*pong)\b"),
        ("darts", r"\b(?:darts?|pdc|pikado|дартс)\b"),
        ("snooker", r"\b(?:snooker|pool|snuker|снукер|σνούκερ)\b"),
        ("cricket", r"\b(?:cricket|क्रिकेट|odi|t20i?|twenty20|ipl|bbl|wbbl|big\s+bash|psl|ilt20|sa20|wpl|cpl|"
                    r"ashes|sheffield\s+shield|super\s+smash|ranji|\d+(?:st|nd|rd|th)\s+test|"
                    r"test\s+(?:match|cricket|day))\b"),
        ("american_football", rf"\b(?:nfl|cfl|{_SPORT_NAMES['american_football']}|"
                              r"college\s+football|ncaa\s+football|ncaaf|super\s+bowl)\b"),
        ("australian_football", r"\b(?:afl|aussie\s+rules|australian\s+football)\b"),
        ("rugby", r"\b(?:rugby|nrl|super\s+rugby|six\s+nations|top\s+14|urc|epcr|"
                  r"premiership\s+rugby|pwr|svns|ragb[yi]|регби|ръгби)\b"),
        ("field_hockey", r"\b(?:field\s+hockey|fih|hockey\s+india|hockey\s+sobre\s+(?:hierba|césped)|"
                         r"hokej\s+na\s+tra(?:wie|vi))\b"),
        ("ice_hockey", rf"\b(?:nhl|ahl|khl|shl|{_SPORT_NAMES['ice_hockey']})\b"),
        ("basketball", r"\b(?:nba|wnba|euroleague|w?nbl|fiba|aba\s+liga|liga\s+endesa|acb|bnxt|"
                       rf"{_SPORT_NAMES['basketball']})\b"),
        ("baseball", r"\b(?:mlb|baseball|beisbol|béisbol|kbo|npb)\b"),
        ("tennis", r"\b(?:atp|wta|davis\s+cup|copp?a\s+davis|coupe\s+davis|wimbledon|roland\s+garros|"
                   rf"us\s+open\s+tennis|{_SPORT_NAMES['tennis']})\b"),
        ("golf", r"\b(?:golf|pga|lpga|dp\s+world\s+tour|ryder\s+cup|liv\s+golf|гольф|голф)\b"),
        ("motorsport", r"\b(?:formula\s*[12e]|form(?:el|ule|uła|a)\s*1|fórmula\s*1|формула[\s-]*1|φόρμουλα\s*1|"
                       r"f1|f2|motogp|nascar|indycar|rally|rallye|wrc|motociclismo|worldsbk|автоспорт|мотоспорт|"
                       r"supercars|motorsports?|grand\s+prix|moto\s*gp|dtm|wec|imsa|nhra|"
                       r"moto\s*[23]|superbikes?|(?<!bmx\s)supercross|motocross|speedway|żużel)\b"),
        ("mma", r"\b(?:ufc|mma|mixed\s+martial\s+arts|bellator|pfl|one\s+championship|"
                r"one\s+friday\s+fights|martial\s+arts|смешанные\s+единоборства)\b"),
        ("boxing", r"\b(?:boxing|boxeo|boxe|boxen|boks|boksning|ökölvívás|πυγμαχία|бокс|bkfc)\b"),
        ("wrestling", r"\b(?:wwe|aew|wrestling|lucha\s+libre|smackdown|monday\s+night\s+raw)\b"),
        ("cycling", r"\b(?:cycling|cyclocross|tour\s+de\s+france|vuelta|giro|uci|"
                    r"ciclismo|wielrennen)\b"),
        ("winter_sports", r"\b(?:skiing|ski|biathlon|snowboard|bobsleigh|bobsled|ibsf|"
                          r"skeleton|luge|curling|ski\s+jumping|nordic\s+combined|"
                          r"skoki|alpine|sci\s+alpino|salto\s+con\s+gli\s+sci|fis)\b"),
        ("athletics", r"\b(?:athletics|marathon|diamond\s+league|track\s+and\s+field)\b"),
        ("volleyball", rf"\b(?:spikers['’]?\s+turf|{_SPORT_NAMES['volleyball']})\b"),
        ("handball", rf"\b(?:ehf|{_SPORT_NAMES['handball']})\b"),
        ("soccer", rf"\b(?:{_SPORT_NAMES['soccer']}|premier\s+league|"
                   r"la\s*liga|serie\s+a|bundesliga|ligue\s*[12]|eredivisie|champions\s+league|liga\s+portugal|dfb|valioliiga|"
                   r"europa\s+league|conference\s+league|uefa|fifa|fa\s+cup|efl|carabao|"
                   r"copa|mls|a-league|s[uü]per\s+lig|primeira\s+liga|spfl|"
                   r"saudi\s+pro\s+league|futsal|futebol\s+de\s+salão|nwsl|usl|conmebol|libertadores|"
                   r"футзал|премьер[\s-]*лига)\b"),
    )
)
# Channel metadata vocabulary (build_epg_streaming.SPORTS) to feed sports.
_METADATA_SPORT_MAP = {
    "cricket": "cricket",
    "soccer": "soccer",
    "american_football": "american_football",
    "canadian_football": "american_football",
    "rugby_union": "rugby",
    "rugby_league": "rugby",
    "field_hockey": "field_hockey",
    "ice_hockey": "ice_hockey",
    "basketball": "basketball",
    "baseball": "baseball",
    "tennis": "tennis",
    "golf": "golf",
    "motorsport": "motorsport",
    "boxing": "boxing",
    "mma": "mma",
    "wrestling": "wrestling",
    "athletics": "athletics",
    "cycling": "cycling",
}
UNKNOWN_SPORT = "other"
# Words in front of a broadcaster's name in a guide's ID: "Canal.ESPN.3.ar".
_GUIDE_FILLERS = frozenset({"canal", "channel", "the", "tv", "logos"})
# The same two teams play these on days in a row, no other sport.
_SERIES_SPORTS = frozenset({"baseball", "basketball", "cricket", "ice_hockey"})
# "Football" in a listing does not say which of them.
_FOOTBALL = frozenset({"soccer", "american_football", "australian_football"})

_TEAM_STOP_TOKENS = frozenset({
    "fc", "cf", "afc", "sc", "ac", "cd", "ud", "sv", "fk", "bk", "if", "the",
    "club", "de", "calcio", "sk", "ssc", "as", "rc", "vfb", "vfl", "tsg",
})
# What a league's name holds beside the league: "Baloncesto NBA", "Basket: NBA" and "NBA Basketball" are one.
_SPORT_WORDS = frozenset({
    "americano", "baloncesto", "basket", "basketball", "cricket", "de", "english", "engelska", "football", "fotboll",
    "futbol", "hockey", "international", "ishockey", "l", "live", "rugby", "s", "soccer", "the",
})
_LEAGUE_ALIASES = {
    "championnat": "championship", "lnh": "nhl", "lphf": "pwhl", "mondial": "world", "premiership": "premier league",
    "w": "women",
}
# A league's name also carries its season and week: "PL 26/27", "NFL Domestic 2026/2027", "Int CRI '26".
_SEASON_RE = re.compile(
    r"\b(?:season\s+20\d\d|20\d\d\s*[/-]\s*(?:20)?\d{0,2}(?!\d)|\d\d\s*/\s*\d\d)\b|['’]\d\d\b|"
    r"\b(?:week|matchday|round)\s+\d+\b", re.I,
)
# What Sky calls its evenings, and its code for "live". None of these is a league.
_NO_LEAGUE_RE = re.compile(
    r"li|[fmst]nf|(?:\w+day\s+)?night\s+football|super\s+sunday|the\s+match|goal\s+rush\b.*", re.I
)
# "PL", "URC", "Int CRI".
_LABEL_RE = re.compile(r"(?:\w+\s)?[A-Z]{2,4}")
# "NHL", or a name that says itself that it is a league. "College Football", "Test Cricket" and "Major League
# Soccer" stay whole.
_NAMES_A_LEAGUE_RE = re.compile(
    r"[A-Z][A-Z\d]{2,5}|(?i:(?!major\s+league$)(?:.*\b(?:bundesliga|superliga|premiership|serie\s+a|top\s*14)\b.*|"
    r".*[^\W\d_][\s-]+(?:league|liga|ligue|championship|cup|trophy)\b.*|(?:league|liga|ligue)\s+\w.*))"
)
# "From Rogers Place in Edmonton", "Från Craven Cottage i London", "En provenance de la Place Bell, à Laval".
_PLACE_RE = re.compile(
    r"\b(?:From|Från|En provenance d(?:u|e l['’]|e la|e))\s*(?:the\s+)?(?P<place>[^\W\d_].*?)"
    r"(?=\s+(?:in|i|at)\s|,|\.(?:\s|$)|$)", re.I,
)
# Words of many teams, or of an arena's address: "in Bath, England, United Kingdom".
_COMMON_TEAM_WORDS = frozenset({
    "city", "club", "county", "east", "golden", "north", "real", "rovers", "south", "state", "town", "united",
    "university", "west", "women",
})
_TEAM_ALIASES = {
    "sa": "south africa", "rsa": "south africa", "eng": "england",
    "aus": "australia", "nz": "new zealand", "nzl": "new zealand",
    "ind": "india", "pak": "pakistan", "sl": "sri lanka", "ban": "bangladesh",
    "bd": "bangladesh", "wi": "west indies", "afg": "afghanistan",
    "zim": "zimbabwe", "ire": "ireland", "sco": "scotland", "ned": "netherlands",
    "man utd": "manchester united", "man united": "manchester united",
    "man city": "manchester city", "spurs": "tottenham hotspur",
    "nottm forest": "nottingham forest", "nott m forest": "nottingham forest",
    "hearts": "heart of midlothian", "stade toulousain": "toulouse",
    "blackcaps": "new zealand", "black caps": "new zealand", "all blacks": "new zealand",
    "proteas": "south africa", "springboks": "south africa", "wallabies": "australia",
    **{f"la {team}": f"los angeles {team}" for team in (
        "angels", "chargers", "clippers", "dodgers", "galaxy", "kings", "lakers", "rams", "sparks",
    )},
}
_TEAM_TOKEN_ALIASES = {
    "utd": "united", "st": "saint", "intl": "international", "ny": "new york",
}
# A league acronym in front of a side ("NFL 49ers") is not part of the team.
_SIDE_LEAGUE_PREFIX_RE = re.compile(
    r"^(?:nfl|nba|wnba|nhl|mlb|mls|bbl|wbbl|ipl|psl|cpl|ncaa|afl|nrl|epl|efl)\s+", re.I
)


@dataclass(frozen=True)
class FeedChannel:
    """Public channel facts already present in the server metadata."""

    stream_id: str
    name: str
    category: str = ""
    genre: str = ""
    sports: tuple[str, ...] = ()
    role: str = ""
    # The guide this stream shows. Ten streams of one channel are one listing.
    schedule: str = ""
    server_id: str = ""

    @property
    def is_sports_channel(self) -> bool:
        return self.genre in {"sports", "events"} or bool(
            set(self.sports) - {"unknown"}
        )

    @property
    def guide(self) -> tuple[str, str]:
        """The guide's name and country: ("Sky.Sport.7", "nz")."""

        guide = self.schedule.rpartition(":")[2].removesuffix(".openepg")  # as second_guide_source writes them
        name, dot, country = guide.rpartition(".")
        # EPGShare splits America's guides: "us2", "us_locals1".
        return (name, re.match(r"[a-z]*", country.casefold()).group()) if dot else (guide, "")

    @property
    def broadcaster(self) -> str:
        """The first word of the guide's name, "sky"; beIN is one everywhere."""

        letters = "".join(
            c for c in unicodedata.normalize("NFKD", self.guide[0]) if not unicodedata.combining(c)
        )
        if "bein" in letters.casefold():
            return "bein"
        words = [word.casefold() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", letters)]
        # "plex.tv.Fubo.Sports.Network.plex" is Fubo's word, as "fuboSportsNetwork.ca" is.
        return next((word for word in words if word not in _GUIDE_FILLERS and word != self.guide[1]), letters)

    def belongs_to(self, team: str) -> bool:
        """Whether this is a team's own channel: "NBA-ChicagoBulls.us", "Motherwell.spfl".

        It lists nothing but the team's games. A club's own programme, such as
        "RealMadridTV.es", is mostly made of old ones.
        """

        name = re.sub(r"^[A-Z]{2,5}-", "", self.guide[0])
        return bool(name) and _letters(name) == _letters(team)


@dataclass(frozen=True)
class Candidate:
    """One channel airing that qualified as a sports event."""

    channel: FeedChannel
    sport: str
    title: str
    league: str
    home: str
    away: str
    start: int
    stop: int
    evidence: str
    guide_confirmed: bool
    # The listing itself names the sport; otherwise its channel suggested it.
    sport_named: bool = True
    # What the guide tells about the game below its title.
    about: str = ""
    # It names only the league and was put on the game that it shows.
    placed: bool = False

    @property
    def has_teams(self) -> bool:
        return bool(self.home and self.away)


@dataclass
class _Cluster:
    members: list[Candidate] = field(default_factory=list)
    # When the game is played, once ``settle_time`` has looked at the listings.
    played: tuple[int, int] | None = None

    @property
    def lead(self) -> Candidate:
        return min(self.members, key=_candidate_preference)

    @property
    def start(self) -> int:
        return self.played[0] if self.played else min(member.start for member in self._timing)

    @property
    def stop(self) -> int:
        stop = self.played[1] if self.played else max(member.stop for member in self._timing)
        return min(stop, self.start + MAX_EVENT_SECONDS)

    @property
    def _timing(self) -> list[Candidate]:
        return [member for member in self.members if member.guide_confirmed] or self.members


def clean_text(value: object, *, maximum: int = MAX_TEXT) -> str:
    # Small raised letters, "Fulham vs Brighton ᴸᶦᵛᵉ", would become "Lɪve".
    text = unicodedata.normalize("NFKC", str(value or "").replace("ᴸᶦᵛᵉ", "Live"))
    text = "".join(
        " " if character.isspace() else character
        for character in text
        if unicodedata.category(character) not in {"Cc", "Cf", "Cs"}
        or character.isspace()
    )
    return _SPACE_RE.sub(" ", text).strip()[:maximum].strip()


def _letters(value: object) -> str:
    return re.sub(r"[\W_]+", "", fold(value))


def fold(value: object) -> str:
    """Accent/case-insensitive comparison text."""

    text = unicodedata.normalize("NFKD", clean_text(value, maximum=400))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.casefold().replace("&", " and ")
    return _SPACE_RE.sub(" ", re.sub(r"[^\w]+", " ", text)).strip()


def quality_label(channel_name: str) -> str:
    for label, pattern in _QUALITY_RULES:
        if pattern.search(channel_name or ""):
            return label
    return ""


def strip_live_marker(text: str) -> tuple[str, bool]:
    """Remove one leading/trailing live marker and say whether one existed."""

    cleaned = clean_text(text, maximum=400)
    marked = False
    prefix = _LIVE_PREFIX_RE.match(cleaned)
    # "Live" must introduce something; "Lively" or a bare "Live" are not markers.
    if prefix and prefix.end() < len(cleaned) and not re.match(
        r"live[a-z]", cleaned, re.I
    ):
        cleaned = cleaned[prefix.end():]
        marked = True
    suffix = _LIVE_SUFFIX_RE.search(cleaned)
    if suffix and suffix.start() > 0:
        cleaned = cleaned[:suffix.start()]
        marked = True
    cleaned, short = _SHORT_LIVE_RE.subn("", cleaned)
    # "NFL Live" is a show. Beside two sides the word can only mean the game.
    beside = 0
    if _EXPLICIT_SEPARATOR_RE.search(cleaned):
        cleaned, beside = _LIVE_BESIDE_SIDES_RE.subn("", cleaned)
    return cleaned.strip(" -–—:|"), marked or short + beside > 0


def detect_sport(*texts: str) -> str:
    joined = " ".join(clean_text(text, maximum=400) for text in texts if text)
    if not joined:
        return ""
    for sport, pattern in _SPORT_RULES:
        if pattern.search(joined):
            return sport
    return ""


def _metadata_sport(channel: FeedChannel) -> str:
    # Event/PPV slot metadata describes the slot family, not today's payload.
    if channel.role in {"event", "ppv"}:
        return ""
    mapped = {
        _METADATA_SPORT_MAP[value] for value in channel.sports
        if value in _METADATA_SPORT_MAP
    }
    return next(iter(mapped)) if len(mapped) == 1 else ""


def _channel_name_sport(channel: FeedChannel) -> str:
    """A single-sport channel brand ("SuperSport Rugby") as the last resort."""

    if channel.role in {"event", "ppv"}:
        return ""
    return detect_sport(channel.name)


def _dated_to_earlier_season(text: str, *, start: int) -> bool:
    """Whether a listing names a season that was over when it was shown.

    "2026" can be the season that began in 2026, so it is over in July 2027, and
    "2026/27" is over in September 2027.
    """

    shown = datetime.fromtimestamp(start, timezone.utc)
    for first, second in (*_YEAR_RE.findall(text), *_SHORT_YEAR_RE.findall(text)):
        year = int(first) if len(first) == 4 else 2000 + int(first)
        if year > shown.year + 1:
            year -= 100  # "'94 Cup Final"
        if year < 1950:
            continue  # Como 1907 is a club.
        over = (year + 1, 7)
        if second:
            last = year // 100 * 100 + int(second[-2:])
            over = (last if last >= year else last + 100, 9)
        if (shown.year, shown.month) >= over:
            return True
    return False


def _without_brackets(text: str) -> str:
    """Leave out what stands in brackets, and in brackets inside brackets."""

    while (shorter := _PARENTHETICAL_RE.sub(" ", text)) != text:
        text = shorter
    return text


_AROUND_SIDE = " ,.;:-–—|•`'\""


def _clean_side(value: str) -> str:
    side = _without_brackets(value)
    side = _RANK_RE.sub(" ", " " + side)
    side = _SIDE_LEAGUE_PREFIX_RE.sub("", side.strip())
    side = re.sub(r"\s+(?:\d{1,2}[.:]\d{2}\s*(?:am|pm)?|kick-?off.*)$", "", side, flags=re.I)
    side = _RUN_ON_RE.sub("", _BEFORE_SIDE_RE.sub("", side.strip(_AROUND_SIDE)))
    while (shorter := _BEHIND_SIDE_RE.sub("", side.rstrip(_AROUND_SIDE))) != side:
        side = shorter
    side = clean_text(side.replace("`", "'"), maximum=60)
    if not side or not re.search(r"[^\W\d_]", side):
        return ""
    if len(side.split()) > 6:
        return ""
    return side


def _without_echo(side: str, spoken: Iterable[str]) -> str:
    """The side alone, where a guide runs its description on behind it.

    "Test Cricket: South Africa v England South Africa" goes on "... welcome
    England to Centurion". One word is not enough: North Melbourne plays Melbourne.
    """

    words, texts = side.split(), [f"{fold(text)} " for text in spoken]
    for number in range(1, len(words) - 1):
        echo = fold(" ".join(words[number:]))
        if echo and any(text.startswith(f"{echo} ") for text in texts):
            return " ".join(words[:number])
    return side


def _split_sides(segment: str, separator: re.Pattern[str]) -> tuple[str, str] | None:
    parts = separator.split(segment)
    if len(parts) != 2:
        return None
    home = parts[0]
    # "South Africa vs India, 1st T20I" -> keep the team part only.
    away = parts[1].split(",", 1)[0]
    home = home.rsplit(",", 1)[-1]
    home, away = _clean_side(home), _clean_side(away)
    if not home or not away or fold(home) == fold(away):
        return None
    return home, away


def parse_matchup(text: str, *, allow_at: bool = False, allow_dash: bool = False) -> tuple[str, str, str] | None:
    """Return ``(home, away, context)`` for a two-sided event title.

    ``context`` is the remaining competition text (for example ``1st Test``).
    Multi-game whip-arounds return ``None`` unless a parenthetical names the
    featured game.
    """

    text = clean_text(text, maximum=400)
    if not text:
        return None
    featured = [
        inner for inner in re.findall(r"[(\[]([^()\[\]]+)[)\]]", text)
        if _EXPLICIT_SEPARATOR_RE.search(f" {inner.strip()} ")
    ]
    base = _without_brackets(text)
    separators = [_EXPLICIT_SEPARATOR_RE]
    if allow_at:
        separators.append(_AT_SEPARATOR_RE)
    for separator in separators:
        segments = [
            segment for segment in _SEGMENT_SPLIT_RE.split(base) if segment.strip()
        ]
        matched = [segment for segment in segments if separator.search(segment)]
        if len(matched) > 1:
            if len(featured) == 1:
                matched = [featured[0]]
            else:
                return None
        if not matched:
            continue
        segment = matched[0]
        # "Final - Royal Challengers vs Gujarat Titans" -> the separator part.
        pieces = [piece for piece in _DASH_SEPARATOR_RE.split(segment) if piece.strip()]
        with_separator = [piece for piece in pieces if separator.search(piece)]
        if len(with_separator) == 1:
            segment = with_separator[0]
        sides = _split_sides(segment, separator)
        if sides is None:
            return None
        context_parts = [
            part for part in segments
            if part is not matched[0] and part.strip() and not separator.search(part)
        ]
        context_parts += [piece for piece in pieces if piece is not segment]
        context = clean_text(" ".join(context_parts), maximum=MAX_TEXT)
        return sides[0], _without_echo(sides[1], (sides[0], *context_parts)), context
    if not allow_dash:
        return None
    segments = [segment for segment in _SEGMENT_SPLIT_RE.split(base) if segment.strip()]
    for index in range(len(segments) - 1, -1, -1):
        segment = segments[index]
        # "NZ Super Smash - Round 1 Auckland" is a competition and its round.
        if (len(_DASH_SEPARATOR_RE.findall(segment)) != 1 or "," in segment
                or _EVENT_WORD_RE.search(segment) or re.search(r"\d", segment)):
            continue
        sides = _split_sides(segment, _DASH_SEPARATOR_RE)
        if sides is None or any(len(side.split()) > 4 for side in sides):
            continue
        if not all(side[0].isupper() for side in sides):
            continue
        context = clean_text(" ".join(segments[:index] + segments[index + 1:]))
        return sides[0], sides[1], context
    return None


def _team_key(name: str) -> str:
    folded = fold(_RANK_RE.sub(" ", " " + name))
    folded = _TEAM_ALIASES.get(folded, folded)
    tokens = [
        _TEAM_TOKEN_ALIASES.get(token, token)
        for token in folded.split() if token not in _TEAM_STOP_TOKENS
    ]
    return " ".join(tokens) or folded


def _ordered_prefixes(short_tokens: list[str], long_tokens: list[str]) -> bool:
    """"West Brom" for West Bromwich Albion, "C Palace" for Crystal Palace."""

    if not short_tokens or len(short_tokens) > len(long_tokens):
        return False
    if not any(len(token) >= 4 for token in short_tokens):
        return False
    position = 0
    for token in short_tokens:
        while position < len(long_tokens) and not (
            len(token) != 2 and long_tokens[position].startswith(token)
        ):
            position += 1
        if position == len(long_tokens):
            return False
        position += 1
    return True


@lru_cache(maxsize=65_536)
def _team_keys(name: str) -> frozenset[str]:
    """The team's key, and its own words where a nickname means another team too.

    "Spurs" is Tottenham in England and San Antonio in the NBA.
    """

    return frozenset({_team_key(name), fold(_RANK_RE.sub(" ", " " + name))})


def _sides_match(first: str, second: str) -> bool:
    return any(
        _keys_match(a, b) for a in _team_keys(first) for b in _team_keys(second)
    ) or _is_code(first, second) or _is_code(second, first)


def _is_code(code: str, name: str) -> bool:
    """"BOU" is Bournemouth when the other side fits as well."""

    return bool(re.fullmatch(r"[A-Z]{3}", code)) and _letters(name).startswith(code.casefold())


def _keys_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    # "Trailblazers" and "Trail Blazers" are one word and two.
    if a.replace(" ", "") == b.replace(" ", ""):
        return True
    a_tokens, b_tokens = set(a.split()), set(b.split())
    smaller, larger = sorted((a_tokens, b_tokens), key=len)
    if smaller and smaller <= larger and any(len(token) >= 3 for token in smaller):
        return True
    # "West Brom" / "West Bromwich Albion": every token prefixes a token of
    # the other name, in order, with at least one distinctive token.
    for short_name, long_name in ((a, b), (b, a)):
        if _ordered_prefixes(short_name.split(), long_name.split()):
            return True
    # Abbreviation such as "GT" for "Gujarat Titans".
    compact = [value for value in (a, b) if " " not in value and len(value) <= 4]
    for short in compact:
        other = b if short == a else a
        initials = "".join(token[0] for token in other.split())
        if len(other.split()) >= 2 and initials == short:
            return True
    return False


def same_teams(first: tuple[str, str], second: tuple[str, str]) -> bool:
    """The same two teams, whichever of them is named first."""

    return (
        _sides_match(first[0], second[0]) and _sides_match(first[1], second[1])
    ) or (
        _sides_match(first[0], second[1]) and _sides_match(first[1], second[0])
    )


def team_words(*names: str) -> frozenset[str]:
    """Word beginnings for finding listings of the same teams quickly.

    Two names that ``same_teams`` accepts share one, except bare initials.
    """

    return frozenset(
        word[:3] for name in names for key in _team_keys(name)
        for word in key.split() if len(word) >= 3
    )


def listed_teams(title: str, subtitle: str = "", categories: str = "") -> tuple[str, str] | None:
    """The two teams of an ordinary listing; ``None`` for shows and replays."""

    if any(text and _EXCLUDED_RE.search(text) for text in (title, subtitle)):
        return None
    us_context = bool(_US_LEAGUE_RE.search(f"{title} {subtitle} {categories}"))
    for text in (title, subtitle):
        matchup = parse_matchup(strip_live_marker(text)[0], allow_at=us_context) if text else None
        if matchup is not None:
            return matchup[0], matchup[1]
    return None


def _only_codes(matchup: Sequence[str]) -> bool:
    return all(re.fullmatch(r"[A-Z]{2,4}", side) for side in matchup[:2])


def _name_before(words: Sequence[str]) -> str:
    """The name at the end of these words: "Tottenham Hotspur" of "... focusing on Tottenham Hotspur"."""

    name: list[str] = []
    for word in reversed(words):
        bare = word.strip(_AROUND_NAME)
        if (word[-1] in ",;:|)]-–—" or name and _NAME_ENDS_RE.search(word) or _BEHIND_NAME_RE.fullmatch(bare)
                or not (bare[:1].isupper() or bare in _NAME_JOINS or _NUMBER_IN_NAME_RE.fullmatch(bare))):
            break
        name.insert(0, bare)
        if word[0] in _AROUND_NAME:
            break
    while name and name[0] in _NAME_JOINS:
        name.pop(0)
    return _clean_side(" ".join(name))


def _name_behind(words: Sequence[str], title: str) -> str:
    """The name at the beginning of these words, up to where the league or the next sentence begins.

    "Kilmarnock v Rangers Kilmarnock and Rangers face off": what is said again
    later is the name. Without that nobody can tell where it ends.
    """

    league = fold(_without_brackets(title)).split()[:2]
    name: list[str] = []
    ran_on = False
    for place, word in enumerate(words):
        bare = word.strip(_AROUND_NAME)
        following = words[place + 1].strip(_AROUND_NAME) if place + 1 < len(words) else ""
        if len(name) > 1 and bare in _ARTICLES and "the" in words and name[-1] not in words[place:]:
            name.pop()  # "v West Ham United Enjoy the greatest Premier League game"
            break
        if name and (
            word[0] in "([-–—|" or _BEHIND_NAME_RE.fullmatch(bare.rstrip("."))
            or len(league) == 2 and fold(" ".join(words[place:place + 3])).split()[:2] == league
            or bare == "A" and following[:1].islower()
        ):
            break
        joins = bare in _NAME_JOINS and (following[:1].isupper() or following in _NAME_JOINS)
        if not (bare[:1].isupper() or joins or _NUMBER_IN_NAME_RE.fullmatch(bare)):
            ran_on = bare[:1].islower() and bare not in _AFTER_NAME
            break
        name.append(bare)
        if _NAME_ENDS_RE.search(word):
            break
    if ran_on and len(name) > 1 or len(name) > 6:
        said = " . ".join(fold(sentence) for sentence in re.split(r"[.,;:]\s", " ".join(words))) + " "
        beginnings = (name[:number] for number in range(len(name), 0, -1))
        name = next((part for part in beginnings if f" {fold(' '.join(part))} " in said), [])
    return _clean_side(" ".join(name))


def described_teams(description: str, title: str = "") -> tuple[str, str] | None:
    """The two teams that a description names, for a title that names only the league.

    "The Boston Celtics host the Miami Heat in NBA regular-season play", or
    "PL: Everton v Sunderland LIVE coverage of Match Week 17". Of several games
    none is meant.
    """

    text = clean_text(description, maximum=2_000)
    sentence = _DESCRIBED_GAME_RE.match(text) or _DESCRIBED_TEAMS_RE.match(text)
    if sentence:
        sides = _clean_side(sentence["home"]), _clean_side(sentence["away"])
        hosts_a_show = fold(sides[1]) == fold(title)  # "Evan Weston and Miguel Gallardo host Orlando Soccer Insider"
        games = [] if hosts_a_show else [sides[::-1] if sentence.groupdict().get("visits") else sides]
    else:
        words = re.sub(r":(?=[^\W\d_])", ": ", _without_brackets(text)).split()  # "1997:Coventry City v ..."
        games = [
            (_name_before(words[:place]), _name_behind(words[place + 1:], title))
            for place, word in enumerate(words) if re.fullmatch(r"v|(?:vs|VS|Vs)\.?|versus", word)
        ]
    named = [side for game in games for side in game if side]
    games = [game for game in games if all(game) and fold(game[0]) != fold(game[1])]
    if not games and (strip_live_marker(title)[1] or described_airing(title, text) == "live"):
        # Not for an old game: with its teams it would look like one that is on now.
        between = _DESCRIBED_BETWEEN_RE.match(text)
        games = [(_clean_side(between["home"]), _clean_side(between["away"]))] if between else []
    if not games or not all(any(_sides_match(side, team) for team in games[0]) for side in named):
        return None  # "Crystal Palace v TSG Hoffenheim and Sunderland v Dinamo Zagreb"
    return min(games, key=_only_codes)


def described_airing(title: str, description: str) -> str:
    """"live", "highlights" or "replay" when only the description says which of them this is.

    A title such as "Premier League: Arsenal v Man Utd" is taken for the game,
    and shown as on now, unless it says otherwise.
    """

    if _CALLED_OLD_RE.search(title) or strip_live_marker(title)[1]:
        return ""
    text = clean_text(description, maximum=300)
    return next((airing for airing, words in _DESCRIBED_AIRINGS if words.search(text)), "")


def _names_several_games(title: str) -> bool:
    """A channel that shows them side by side: "NHL: TB vs. FLA • DET vs. NSH"."""

    return len(_EXPLICIT_SEPARATOR_RE.findall(title)) > 1


def _names_an_event(title: str) -> bool:
    """Whether a title without two sides is a competition: "PDC World Darts Championship", not "NBA Tip-Off"."""

    return bool(_EVENT_WORD_RE.search(title)) and not (
        _SHOW_NAMED_LIVE_RE.search(title) or _NAMELESS_SHOW_RE.search(title)
    )


def _clean_league(value: str, *, sport: str) -> str:
    league, _ = strip_live_marker(value)
    league = _without_brackets(league)
    league = re.sub(r"^\s*(?:next\s+game|live)\s*:\s*", "", league, flags=re.I)
    # "Basketball: NBA" is the NBA, and "Ποδόσφαιρο" alone no league: the card says the sport in front of it.
    name = _SPORT_NAMES.get(sport) or re.escape(sport.replace("_", " "))
    league = re.sub(rf"^\W*(?:{name})\s*(?:[-–—:|]|$)", "", league, flags=re.I)
    league = clean_text(league.strip(" -–—:|,;•"), maximum=80)
    return "" if fold(league) in {"", "sport", "sports"} else league


def _overlaps(first_start: int, first_stop: int, second_start: int, second_stop: int) -> bool:
    shared = min(first_stop, second_stop) - max(first_start, second_start)
    shortest = min(first_stop - first_start, second_stop - second_start)
    return shared > 0 and shared >= min(30 * 60, shortest // 2)


def classify_guide_programme(
    programme: Mapping[str, Any],
    channel: FeedChannel,
    *,
    reference_epoch: int,
    repeated: bool = False,
) -> Candidate | None:
    """Return a candidate for one real guide programme, or ``None``."""

    if programme.get("sourceType") == "synthetic" or _NEWS_CHANNEL_RE.search(channel.name):
        return None
    start, stop = programme.get("start"), programme.get("stop")
    if type(start) is not int or type(stop) is not int or stop <= start:
        return None
    duration = stop - start
    if duration > MAX_EVENT_SECONDS:
        return None
    raw_title = clean_text(programme.get("title"), maximum=400)
    raw_subtitle = clean_text(programme.get("subtitle"), maximum=400)
    if not raw_title or _NEXT_GAME_RE.match(raw_title) or _SCHEDULED_PREFIX_RE.match(raw_title):
        return None
    categories = [
        clean_text(value, maximum=80)
        for value in programme.get("categories") or ()
        if isinstance(value, str)
    ]
    broadcast = {
        str(value).casefold() for value in programme.get("broadcastType") or ()
    }
    if "previously-shown" in broadcast or programme.get("previouslyShown") is not None:
        return None
    title, title_live = strip_live_marker(raw_title)
    subtitle, subtitle_live = strip_live_marker(raw_subtitle)
    flag_live = "live" in broadcast
    marked = flag_live or title_live or subtitle_live
    for text in (raw_title, raw_subtitle):
        if text and _EXCLUDED_RE.search(text):
            return None
    if any(_EXCLUDED_CATEGORY_RE.search(value) for value in categories):
        return None
    if _dated_to_earlier_season(f"{raw_title} {raw_subtitle}", start=start):
        return None
    source_date = re.match(r"^(\d{4})(\d{2})(\d{2})", str(programme.get("date") or ""))
    if source_date:
        try:
            dated = datetime(*(int(part) for part in source_date.groups()), tzinfo=timezone.utc)
        except ValueError:
            dated = None
        if dated is not None and start - int(dated.timestamp()) > 2 * 86400:
            return None

    named_sport = detect_sport(title, subtitle) or detect_sport(*categories)
    sport = named_sport or _metadata_sport(channel) or _channel_name_sport(channel)
    sport_context = bool(sport) or channel.is_sports_channel
    if not sport_context:
        return None
    us_context = bool(_US_LEAGUE_RE.search(f"{title} {subtitle} {' '.join(categories)}"))
    matchup = parse_matchup(title, allow_at=us_context, allow_dash=marked)
    competition = title if matchup is None else matchup[2]
    # "BBL 26/27: ADS v SYT" stands over "Big Bash Twenty20 - Adelaide Strikers vs Sydney Thunder".
    if subtitle and (matchup is None or _only_codes(matchup)):
        matchup = parse_matchup(subtitle, allow_at=us_context, allow_dash=marked) or matchup

    if marked:
        if duration < MIN_LIVE_MARKED_SECONDS:
            return None
        if matchup is None:
            if (duration < MIN_LIVE_UNNAMED_SECONDS or not _names_an_event(title)
                    or _names_several_games(title)):
                return None
        evidence = "guide_live_flag" if flag_live else "guide_live_title"
    else:
        # Inferred from an ordinary listing: demand a matchup on a sports
        # channel, a full-length slot and no earlier airing of it.
        if matchup is None or not channel.is_sports_channel or repeated:
            return None
        if duration < MIN_INFERRED_SECONDS:
            return None
        evidence = "guide_schedule"

    if matchup is not None:
        home, away, _ = matchup
        league = _clean_league(competition, sport=sport)
        display = f"{home} vs {away}"
    else:
        home = away = ""
        display = clean_text(_without_brackets(title), maximum=MAX_TEXT)
        league = ""
    if not display:
        return None
    return Candidate(
        channel=channel,
        sport=sport or UNKNOWN_SPORT,
        title=display,
        league=league,
        home=home,
        away=away,
        start=start,
        stop=stop,
        evidence=evidence,
        guide_confirmed=True,
        sport_named=bool(named_sport),
        about=clean_text(f"{subtitle} {programme.get('description') or ''}", maximum=600),
    )


def classify_provider_event(
    channel: FeedChannel,
    *,
    name: str,
    start: int | None,
    explicit_stop: int | None = None,
) -> Candidate | None:
    """Return a candidate for a provider event channel's announced game."""

    if type(start) is not int or start <= 0:
        return None
    text = clean_text(name, maximum=400)
    text = re.sub(r"^\s*en\s+espa(?:ñ|n)ol\s*[_:\-]?\s*", "", text, flags=re.I)
    if not text or _EXCLUDED_RE.search(text):
        return None
    if _dated_to_earlier_season(text, start=start):
        return None
    sport = detect_sport(text) or detect_sport(channel.category)
    us_context = bool(_US_LEAGUE_RE.search(f"{text} {channel.category} {channel.name}"))
    matchup = parse_matchup(text, allow_at=us_context, allow_dash=False)
    if matchup is None:
        # Precision: an untimed-looking label without two sides is often a
        # show or a multi-game hub.  Keep only clearly named competitions.
        if not sport or not _names_an_event(text) or _names_several_games(text):
            return None
        home = away = ""
        display = clean_text(_without_brackets(text), maximum=MAX_TEXT)
        league = ""
    else:
        home, away, context = matchup
        display = f"{home} vs {away}"
        league = _clean_league(context, sport=sport)
    if not display:
        return None
    stop = explicit_stop if type(explicit_stop) is int and explicit_stop > start else (
        start + _DEFAULT_PROVIDER_SECONDS.get(sport, _DEFAULT_PROVIDER_FALLBACK_SECONDS)
    )
    if stop - start > MAX_EVENT_SECONDS:
        stop = start + MAX_EVENT_SECONDS
    return Candidate(
        channel=channel,
        sport=sport or UNKNOWN_SPORT,
        title=display,
        league=league,
        home=home,
        away=away,
        start=start,
        stop=stop,
        evidence="provider_schedule",
        guide_confirmed=False,
        sport_named=bool(sport),
    )


def _candidate_preference(candidate: Candidate) -> tuple[Any, ...]:
    return (
        not candidate.guide_confirmed,
        _EVIDENCE_RANK[candidate.evidence],
        candidate.sport == UNKNOWN_SPORT,
        not candidate.has_teams,
        not candidate.league,
        -_QUALITY_RANK.get(quality_label(candidate.channel.name), 0),
        candidate.start,
        candidate.channel.stream_id,
    )


def _same_sport(first: str, second: str) -> bool:
    return first == second or UNKNOWN_SPORT in {first, second} or {first, second} <= _FOOTBALL


def _same_event(first: Candidate, second: Candidate) -> bool:
    if not _same_sport(first.sport, second.sport):
        return False
    if not _overlaps(first.start, first.stop, second.start, second.stop):
        return False
    if first.has_teams != second.has_teams:
        return False
    if first.has_teams:
        return same_teams((first.home, first.away), (second.home, second.away))
    return fold(first.title) == fold(second.title)


def settle_sports(candidates: Iterable[Candidate]) -> list[Candidate]:
    """Let other listings of the same two teams decide an unnamed sport.

    "Oklahoma City vs Minnesota" names no sport, so only its channel suggests
    one: football for a copy in a football category, tennis for a copy in a
    tennis category.  Where a listing of the same teams at the same time does
    name the sport, that one counts.  Listings at another time only take a
    wrong suggestion away.  They don't give the sport, because this listing is
    then usually a repeat, and Home shows every game whose sport is known.
    """

    candidates = list(candidates)
    # Two hundred streams may show one listing. It is compared once.
    named: dict[str, set[tuple[str, str, str, int, int]]] = defaultdict(set)
    for candidate in candidates:
        if candidate.sport_named and candidate.has_teams:
            for word in team_words(candidate.home, candidate.away):
                named[word].add(
                    (candidate.sport, candidate.home, candidate.away, candidate.start, candidate.stop))

    @lru_cache(maxsize=None)
    def settled(sport: str, home: str, away: str, start: int, stop: int) -> str:
        same = {
            other for word in team_words(home, away) for other in named.get(word, ())
            if same_teams((home, away), other[1:3])
        }
        now = {other[0] for other in same if _overlaps(start, stop, *other[3:])}
        if len(now) == 1:
            return next(iter(now))
        return UNKNOWN_SPORT if same and sport not in (now or {other[0] for other in same}) else sport

    return [
        candidate if candidate.sport_named or not candidate.has_teams else replace(candidate, sport=settled(
            candidate.sport, candidate.home, candidate.away, candidate.start, candidate.stop))
        for candidate in candidates
    ]


def join_parts(candidates: Iterable[Candidate]) -> list[Candidate]:
    """One candidate for a game that a channel lists in parts.

    A day of Test cricket is three listings with lunch and tea between them. Only
    listings that say they are live are joined: the same game once more, right
    behind it, is a repeat.
    """

    joined: list[Candidate] = []
    latest: dict[tuple[str, str], int] = {}
    for candidate in sorted(candidates, key=lambda item: (item.start, item.stop)):
        if candidate.evidence in _LIVE_EVIDENCE and candidate.has_teams:
            stream = (candidate.channel.server_id, candidate.channel.stream_id)
            index = latest.get(stream)
            if index is not None:
                before = joined[index]
                if candidate.start - before.stop <= PART_BREAK_SECONDS and same_teams(
                    (before.home, before.away), (candidate.home, candidate.away)
                ):
                    joined[index] = replace(before, stop=max(before.stop, candidate.stop))
                    continue
            latest[stream] = len(joined)
        joined.append(candidate)
    return joined


def deduplicate(candidates: Iterable[Candidate]) -> list[_Cluster]:
    clusters: list[_Cluster] = []
    # Forty streams may show one listing. It is compared once.
    listings: dict[int, list[Candidate]] = {}
    known: dict[tuple[Any, ...], _Cluster] = {}
    for candidate in sorted(candidates, key=_candidate_preference):
        listing = (candidate.sport, candidate.title, candidate.home, candidate.away, candidate.start, candidate.stop)
        cluster = known.get(listing)
        if cluster is None:
            cluster = next((
                cluster for cluster in clusters
                if any(_same_event(candidate, other) for other in listings[id(cluster)])
            ), None)
            if cluster is None:
                cluster = _Cluster()
                clusters.append(cluster)
            known[listing] = cluster
            listings.setdefault(id(cluster), []).append(candidate)
        cluster.members.append(candidate)
    return clusters


def _voice(member: Candidate) -> str:
    """Whose word a listing is. A provider's event channels speak for the provider."""

    return member.channel.broadcaster if member.guide_confirmed else ""


def proof_of_play(together: Sequence[Candidate]) -> int:
    """How well listings that start together show that the game is played then: 2, 1 or not at all.

    2: one says so, or stands on a team's own channel or a provider's event
    channel. 1: broadcasters of two countries have it. The same old game seldom
    stands at the same hour in both, unless one broadcaster fills their channels.
    Any other listing is a repeat nine times out of ten: broadcasters fill the
    day with old games and seldom say that they are old.
    """

    if any(
        member.evidence != "guide_schedule"
        or member.channel.belongs_to(member.home) or member.channel.belongs_to(member.away)
        for member in together
    ):
        return 2
    broadcasters = {member.channel.broadcaster for member in together}
    countries = {member.channel.guide[1] for member in together} - {""}
    return int(min(len(broadcasters), len(countries)) >= 2)


def _by_start(listings: Sequence[Candidate]) -> list[list[Candidate]]:
    """For each start, the listings of a game that begin with it or soon after it."""

    return [
        [listing for listing in listings if 0 <= listing.start - first <= SAME_START_SECONDS]
        for first in sorted({listing.start for listing in listings})
    ]


def played_together(listings: Sequence[Candidate]) -> list[list[Candidate]]:
    """The listings of a game that start together, for each start at which they show that it is played."""

    return [together for together in _by_start(listings) if proof_of_play(together)]


def _told_by(listings: Iterable[Candidate]) -> Callable[[Candidate], str]:
    """Names the source of each listing: its broadcaster.

    Broadcasters that print one text count as one. 180 stations of Fox have it
    from the same guide.
    """

    printed: dict[str, str] = {}
    for listing in listings:
        if listing.about:
            printed[listing.about] = min(printed.get(listing.about, _voice(listing)), _voice(listing))
    return lambda listing: printed.get(listing.about, _voice(listing))


def _middle_end(listings: Sequence[Candidate]) -> int:
    """The middle one of the ends that a game's sources list.

    A broadcaster's last channel counts: its main one often leaves a long game
    for the next.
    """

    told_by = _told_by(listings)
    last: dict[str, int] = {}
    for listing in listings:
        last[told_by(listing)] = max(last.get(told_by(listing), 0), listing.stop)
    return sorted(last.values())[(len(last) - 1) // 2]


def _longest_end(sport: str, start: int) -> int:
    return start + _LONGEST_SECONDS.get(sport, MAX_EVENT_SECONDS)


def settle_time(cluster: _Cluster) -> _Cluster:
    """The game at the time it is played. ``played`` stays open if nothing shows that it is.

    Guides don't agree on it. One stands an hour early, one starts with the
    build-up, one repeats the game right behind it under one long listing. So
    the start is the one that most broadcasters have, and of two that equally
    many have, the later one: the earlier is the build-up. The end is the middle
    one of the broadcasters that start then.
    """

    if not cluster.lead.has_teams:
        return _Cluster(cluster.members, (cluster.start, cluster.stop))

    told_by = _told_by(cluster.members)

    def voices(group: Sequence[Candidate]) -> int:
        return len({told_by(member) for member in group if member.guide_confirmed})

    def begin(group: Sequence[Candidate]) -> int:
        return min(member.start for member in group)

    played = played_together(cluster.members)
    if not played:
        return cluster
    together = max(played, key=voices)
    # The start in a provider's channel name counts where no guide has the game.
    guides = [member for member in cluster.members if member.guide_confirmed]
    later = [
        group for group in _by_start(guides or cluster.members)
        if 0 <= begin(group) - begin(together) <= BUILD_UP_SECONDS and voices(group) >= voices(together)
    ]
    together = later[-1] if later else together
    timing = [member for member in together if member.guide_confirmed] or together
    starts = Counter(start for start, _ in {(member.start, told_by(member)) for member in timing})
    start = max(starts, key=lambda value: (starts[value], value))
    stop = min(max(_middle_end(timing), start + MIN_LIVE_MARKED_SECONDS), _longest_end(cluster.lead.sport, start))
    return _Cluster(
        [member for member in cluster.members if _overlaps(member.start, member.stop, start, stop)],
        (start, stop),
    )


def _listing(channel: FeedChannel) -> str:
    """The guide behind a stream: "Sky.Sport.4.nz" and "SkySport4.HD.nz" are one."""
    return re.sub(r"[\W_]+", "", _LISTING_QUALITY_RE.sub("", channel.schedule)).casefold() or channel.stream_id


def without_repeats(clusters: Iterable[_Cluster]) -> list[_Cluster]:
    """The games: one for two teams that are listed at several times.

    Two teams meet once, and the other listings are repeats or stand at a wrong
    time: "Sport TV 2" shows last night's NBA game in the morning. The game is
    the listing with the best evidence, then the one in the most guides, then
    the earliest. A listing on another day is a second game when it proves that
    by itself (``proof_of_play``) or when enough guides have it: more than have
    the game, or half as many in a sport that is played in series.
    """

    clusters = list(clusters)
    by_word: dict[str, list[_Cluster]] = defaultdict(list)
    for cluster in clusters:
        for word in team_words(cluster.lead.home, cluster.lead.away):
            by_word[word].append(cluster)
    games: dict[int, _Cluster] = {}

    def guides(cluster: _Cluster) -> int:
        return len({_listing(member.channel) for member in cluster.members})

    def repeated(cluster: _Cluster) -> bool:
        lead, proof = cluster.lead, proof_of_play(cluster.members)
        same = {
            id(other): other for word in team_words(lead.home, lead.away) for other in by_word[word]
            if _same_sport(lead.sport, other.lead.sport)
            and same_teams((lead.home, lead.away), (other.lead.home, other.lead.away))
        }
        known = [other for key, other in same.items() if key in games]
        for game in known:
            many = (2 * guides(cluster) >= guides(game) if lead.sport in _SERIES_SPORTS
                    else guides(cluster) > guides(game))
            if abs(cluster.start - game.start) < NEXT_GAME_SECONDS or proof < 2 and not many:
                return True
        # Broadcasters of two countries can have an old game at the same hour by
        # chance. It is old when as many others had it before.
        before = {
            _voice(member) for other in same.values() if cluster.start - other.start > BUILD_UP_SECONDS
            for member in other.members
        }
        return proof < 2 and not known and len(before) >= len({_voice(member) for member in cluster.members})

    def rank(cluster: _Cluster) -> tuple[int, int, int]:
        return (min(_EVIDENCE_RANK[member.evidence] for member in cluster.members), -guides(cluster), cluster.start)

    for cluster in sorted((cluster for cluster in clusters if cluster.played), key=rank):
        if not cluster.lead.has_teams or not repeated(cluster):
            games[id(cluster)] = cluster
    return [cluster for cluster in clusters if id(cluster) in games]


def _league_words(text: str) -> frozenset[str]:
    return frozenset(
        _LEAGUE_ALIASES.get(word, word) for word in fold(text).split()
        if word not in _SPORT_WORDS and not word.isdigit()
    )


def _names_somebody(listing: Candidate) -> bool:
    """Whether a description names a place or a player: "From Place Bell in Laval", not "2nd Test, Day 1."."""

    known = set(fold(listing.title).split()) | {"day", "test"}
    return any(
        fold(word) not in known
        for word in re.findall(r"(?<=[^\W\d_]|[,\d])\s+([^\W\d_a-zà-ÿ][^\W\d_]{2,})\b", listing.about)
    )


class _Known:
    """What the listings of a game tell about it, to find it again where a listing names only the league."""

    def __init__(self, game: _Cluster) -> None:
        lead = game.lead
        self.game, self.sport, self.start, self.stop = game, lead.sport, game.start, game.stop
        names: tuple[set[str], set[str]] = set(), set()
        self.leagues = {_league_words(member.league) for member in game.members}
        for member in game.members:
            as_lead = _sides_match(member.home, lead.home) and _sides_match(member.away, lead.away)
            for words, side in zip(names, (member.home, member.away) if as_lead else (member.away, member.home)):
                words.update(fold(side).split())
            if member.channel.belongs_to(member.home) or member.channel.belongs_to(member.away):
                self.leagues.add(_league_words(member.channel.guide[0].rpartition("-")[0]))  # "NBA-ChicagoBulls"
        self.leagues.discard(frozenset())
        self.teams = [
            {word for word in own - other if len(word) > 3} - _COMMON_TEAM_WORDS
            for own, other in (names, names[::-1])
        ]
        self.said = " ".join(["", *(fold(about) for about in {member.about for member in game.members}), ""])


def place_unnamed(games: Iterable[_Cluster]) -> list[_Cluster]:
    """The games, with the listings that name only a league on the game that they show.

    "NBA Basketball" on one channel is Celtics vs Heat on the next. The game is
    the one of that hour that the description speaks of: both teams, its arena,
    or in the same league one team ("From Portman Road in Ipswich"). A
    description that names nobody belongs to the league's only game then. A
    listing for which none or several fit keeps its own card.
    """

    games = list(games)
    known = [_Known(game) for game in games if game.lead.has_teams]
    shown: dict[int, list[Candidate]] = defaultdict(list)

    def game_of(listing: Candidate) -> _Known | None:
        league, words = _league_words(listing.title), set(fold(listing.about).split())
        found = _PLACE_RE.search(listing.about)
        place = f" {fold(found['place'])} " if found else ""
        fitting: list[tuple[int, _Known]] = []
        for game in known:
            shared = min(listing.stop, game.stop) - max(listing.start, game.start)
            if (not _same_sport(listing.sport, game.sport)
                    or 2 * shared < min(listing.stop - listing.start, game.stop - game.start)):
                continue
            teams = sum(1 for names in game.teams if names & words)
            there = bool(place) and place in game.said
            akin = any(
                league <= other or other <= league or len(league & other) > 1 for other in game.leagues
            ) if league else False
            if teams == 2 or there or league in game.leagues or teams and akin:
                fitting.append((teams + 2 * there, game))
        best = max((fit for fit, _ in fitting), default=0)
        likely = [game for fit, game in fitting if fit == best]
        return likely[0] if len(likely) == 1 and (best or not _names_somebody(listing)) else None

    unnamed = []
    for game in games:
        if game.lead.has_teams:
            continue
        alike: dict[tuple[Any, ...], list[Candidate]] = defaultdict(list)
        for listing in game.members:
            alike[listing.title, listing.about, listing.start, listing.stop].append(listing)
        left = []
        for listings in alike.values():
            found = game_of(listings[0])
            if found is None:
                left += listings
                continue
            lead = found.game.lead
            shown[id(found.game)] += [
                replace(listing, title=lead.title, league=lead.league, home=lead.home, away=lead.away, placed=True)
                for listing in listings
            ]
        if left:
            unnamed.append(settle_time(_Cluster(left)))

    def with_shown(game: _Known) -> _Cluster:
        if id(game.game) not in shown:
            return game.game
        members = game.game.members + join_parts(shown[id(game.game)])
        near = [
            member for member in members
            if member.guide_confirmed and -SAME_START_SECONDS <= game.start - member.start <= BUILD_UP_SECONDS
        ]
        # They don't move a game, but where most of all its listings last longer, so does the game.
        longer = min(_middle_end(near), _longest_end(game.sport, game.start)) if near else game.stop
        return _Cluster(members, (game.start, max(game.stop, longer)))

    return [with_shown(game) for game in known] + unnamed


def _utc_date(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d")


def _event_id(lead: Candidate, start: int) -> str:
    if lead.has_teams:
        identity = "|".join(sorted((_team_key(lead.home), _team_key(lead.away))))
        when = _utc_date(start)
    else:
        # "NBA Basketball" is another game two hours later.
        identity, when = fold(lead.title), str(start)
    return _digest(f"{lead.sport}\0{identity}\0{when}")


def _digest(identity: str) -> str:
    return "ev_" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:20]


def _status(start: int, stop: int, now: int) -> str:
    if stop <= now:
        return STATUS_ENDED
    if start <= now:
        return STATUS_LIVE
    return STATUS_UPCOMING


def _shown_channels(ranked: Sequence[Candidate]) -> list[Candidate]:
    """The channels that a game names, best first.

    A big game runs on 700. Each of the provider's categories gives its best one
    first, then one for each other description, which is another broadcast, often
    in another language. After that they take turns. So the team's own channel
    and the French one aren't lost behind 300 stations of ABC.
    """

    given: Counter[Any] = Counter()
    turns = []
    for place, member in enumerate(ranked):
        category = member.channel.category
        turn, another = given[category], not given[category, member.about]
        turns.append((2 if turn and not another else int(turn > 0), turn, place))
        given.update((category, (category, member.about)))
    return [ranked[place] for place in sorted(place for *_, place in sorted(turns)[:MAX_CHANNELS_PER_EVENT])]


def _usual_names(game: _Cluster) -> tuple[str, str]:
    """The two teams in the words of the game's sources.

    One channel writes "SA vs ENG" or "Tottenham Hotspurs". Of the names that two
    sources use, the longest says most: "Coventry City vs Chelsea".
    """

    lead, told_by = game.lead, _told_by(game.members)
    sources: dict[tuple[str, str], set[str]] = defaultdict(set)
    for member in game.members:
        if member.has_teams and not member.placed:
            names = member.home, member.away
            as_lead = _sides_match(member.home, lead.home) and _sides_match(member.away, lead.away)
            sources[names if as_lead else names[::-1]].add(told_by(member))

    def worth(names: tuple[str, str]) -> tuple[Any, ...]:
        letters = "".join(names)
        capitals = sum(map(str.isupper, letters)) > sum(map(str.islower, letters))
        return not capitals, min(len(sources[names]), 2), len(letters), names

    return max(sources, key=worth)


def _league_name(league: str, *, sport: str) -> str:
    """A league as a card writes it behind the sport: "NHL" for "NHL Ice Hockey", "PL" for "PL 26/27"."""

    name = clean_text(_SEASON_RE.sub(" ", league)).strip(" -–—:|,;•")
    called = _SPORT_NAMES.get(sport) or re.escape(sport.replace("_", " "))
    called = {"american_football": rf"{called}|football", "rugby": r"rugby(?:\s+(?:union|league))?"}.get(sport, called)
    for around in (rf"(?:{called})\s+(?P<league>.+)", rf"(?P<league>.+?)\s+(?:{called})"):
        found = re.fullmatch(around, name, re.I)
        if found and _NAMES_A_LEAGUE_RE.fullmatch(found["league"]):
            name = found["league"]
    if " " in name and name.isupper():
        name = " ".join(word if len(word) < 5 else word.capitalize() for word in name.split())
    return "" if _NO_LEAGUE_RE.fullmatch(name) else name


def _usual_league(game: _Cluster) -> str:
    """The league in the words that most of the game's sources use, else in those of the first.

    Sky writes "PL 26/27", and "SNF" on a Saturday evening, where others write
    "Premier League". Initials count for the name that they stand for, and "EFL"
    for "EFL Championship". A label such as "GPR 26/27" counts only where nobody
    writes a name.
    """

    told_by, sport = _told_by(game.members), game.lead.sport
    sources: dict[str, set[str]] = defaultdict(set)
    written: dict[str, str] = {}
    for member in sorted(game.members, key=_candidate_preference):
        name = "" if member.placed or not _same_sport(member.sport, sport) else _league_name(member.league, sport=sport)
        key = fold(name)
        if not key:
            continue
        written.setdefault(key, name)
        sources[key] |= set() if _SEASON_RE.search(member.league) and _LABEL_RE.fullmatch(name) else {told_by(member)}
    for short in [key for key in sources if " " not in key]:
        for key in sources:
            initials = "".join(word[0] for word in written[key].casefold().split())
            if key != short and (short == initials
                                 or key.startswith(f"{short} ") and _NAMES_A_LEAGUE_RE.fullmatch(written[key])):
                sources[key] |= sources.pop(short)
                break
    return written[max(sources, key=lambda key: len(sources[key]))] if sources else ""


def _event_payload(
    cluster: _Cluster, *, generated_at: int, names: tuple[str, str] | None = None, league: str = ""
) -> dict[str, Any]:
    lead, start, stop = cluster.lead, cluster.start, cluster.stop
    sport = lead.sport if lead.sport != UNKNOWN_SPORT else next(
        (member.sport for member in cluster.members if member.sport != UNKNOWN_SPORT),
        UNKNOWN_SPORT,
    )
    best_evidence = min(
        (member.evidence for member in cluster.members), key=_EVIDENCE_RANK.__getitem__
    )
    by_stream: dict[str, Candidate] = {}
    for member in sorted(cluster.members, key=_candidate_preference):
        by_stream.setdefault(member.channel.stream_id, member)
    channels = []
    for member in _shown_channels(sorted(
        by_stream.values(),
        key=lambda item: (
            not item.guide_confirmed,
            _EVIDENCE_RANK[item.evidence],
            -_QUALITY_RANK.get(quality_label(item.channel.name), 0),
            fold(item.channel.name),
            item.channel.stream_id,
        ),
    )):
        entry: dict[str, Any] = {
            "streamId": member.channel.stream_id,
            "name": clean_text(member.channel.name, maximum=MAX_TEXT),
            "guideConfirmed": member.guide_confirmed,
            "live": member.evidence in _LIVE_EVIDENCE,
            "start": member.start,
            "stop": member.stop,
        }
        quality = quality_label(member.channel.name)
        if quality:
            entry["quality"] = quality
        channels.append(entry)
    payload: dict[str, Any] = {
        "id": _event_id(lead, start),
        "sport": sport,
        "title": lead.title,
        "start": start,
        "stop": stop,
        "status": _status(start, stop, generated_at),
        "liveEvidence": best_evidence,
        "guideLive": best_evidence in _LIVE_EVIDENCE,
        "guideConfirmed": any(member.guide_confirmed for member in cluster.members),
        "channels": channels,
    }
    if league:
        payload["league"] = league
    if names:
        payload["home"], payload["away"] = names
        payload["title"] = f"{names[0]} vs {names[1]}"
    return payload


def build_feed(
    *,
    server_id: str,
    generated_at: int,
    candidates: Iterable[Candidate],
    past_seconds: int = PAST_WINDOW_SECONDS,
    future_seconds: int = FUTURE_WINDOW_SECONDS,
) -> dict[str, Any]:
    """The list of one server.

    ``candidates`` may hold the listings of all servers. Whether and when a game
    is played shows in all their guides, and the list names the channels of this
    server. Only beIN has Ipswich vs Brentford on one, and doesn't say "live".
    """
    window_start = int(generated_at) - int(past_seconds)
    window_end = int(generated_at) + int(future_seconds)

    def own(candidate: Candidate) -> bool:
        return candidate.channel.server_id in {"", server_id}

    # The day before the window shows which of its games are repeats.
    listed = settle_sports(
        candidate for candidate in candidates
        if candidate.stop > window_start - REPEAT_LOOKBACK_SECONDS and candidate.start < window_end
        and (candidate.has_teams or own(candidate))
    )
    events = []
    for game in place_unnamed(without_repeats(map(settle_time, deduplicate(join_parts(listed))))):
        members = list(filter(own, game.members))
        if members and game.stop > window_start:
            events.append(_event_payload(
                _Cluster(members, game.played), generated_at=int(generated_at),
                names=_usual_names(game) if game.lead.has_teams else None, league=_usual_league(game),
            ))
    # Live now first, then upcoming by start, then recently ended.
    order = {STATUS_LIVE: 0, STATUS_UPCOMING: 1, STATUS_ENDED: 2}
    events.sort(key=lambda event: (
        order[event["status"]],
        _EVIDENCE_RANK[event["liveEvidence"]],
        event["start"],
        event["title"].casefold(),
        event["id"],
    ))
    by_id: dict[str, dict[str, Any]] = {}
    for event in events:
        if event["id"] in by_id:
            # A game at 8 PM in New York and the next one at noon have one UTC date.
            event["id"] = _digest(f"{event['id']}\0{event['start']}")
        by_id[event["id"]] = event
    unique = list(by_id.values())[:MAX_EVENTS]
    counts = {status: 0 for status in order}
    for event in unique:
        counts[event["status"]] += 1
    return {
        "schemaVersion": SCHEMA_VERSION,
        "kind": FEED_KIND,
        "serverId": server_id,
        "generatedAt": int(generated_at),
        "generatedAtIso": datetime.fromtimestamp(int(generated_at), timezone.utc)
        .strftime("%Y-%m-%dT%H:%M:%SZ"),
        "windowStart": window_start,
        "windowEnd": window_end,
        "statusMeaning": "AS_OF_GENERATED_AT_RECOMPUTE_FROM_START_STOP",
        "counts": counts,
        "events": unique,
    }


def validate_feed(feed: Mapping[str, Any]) -> None:
    """Reject malformed or unsafe output before publication."""

    if feed.get("schemaVersion") != SCHEMA_VERSION or feed.get("kind") != FEED_KIND:
        raise ValueError("Live sports feed identity is invalid.")
    events = feed.get("events")
    if not isinstance(events, list) or len(events) > MAX_EVENTS:
        raise ValueError("Live sports feed events are invalid.")
    ids: set[str] = set()
    for event in events:
        if not isinstance(event, dict) or not re.fullmatch(r"ev_[0-9a-f]{20}", str(event.get("id"))):
            raise ValueError("Live sports event identity is invalid.")
        if event["id"] in ids:
            raise ValueError("Live sports event identity is duplicated.")
        ids.add(event["id"])
        if not (type(event.get("start")) is int and type(event.get("stop")) is int
                and event["stop"] > event["start"]):
            raise ValueError("Live sports event timing is invalid.")
        channels = event.get("channels")
        if not isinstance(channels, list) or not 1 <= len(channels) <= MAX_CHANNELS_PER_EVENT:
            raise ValueError("Live sports event channels are invalid.")
    rendered = json.dumps(feed, ensure_ascii=False)
    if re.search(r"(?i)\b(?:https?|rtmp|rtsp)://|username=|password=", rendered):
        raise ValueError("Live sports feed must not contain URLs or credentials.")
    if len(rendered.encode("utf-8")) > MAX_FEED_BYTES:
        raise ValueError("Live sports feed exceeds its size limit.")


def write_feed(destination: Path, feed: Mapping[str, Any]) -> dict[str, Any]:
    validate_feed(feed)
    payload = json.dumps(
        feed, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8") + b"\n"
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + ".tmp")
    temporary.write_bytes(payload)
    temporary.replace(destination)
    return {
        "liveSportsSchemaVersion": SCHEMA_VERSION,
        "liveSportsFile": destination.name,
        "liveSportsSha256": hashlib.sha256(payload).hexdigest(),
        "liveSportsBytes": len(payload),
        "liveSportsEvents": len(feed["events"]),
    }


def repeated_airings(
    programmes: Sequence[Mapping[str, Any]],
) -> set[int]:
    """Indexes of programmes whose matchup already aired earlier on a schedule."""

    first_seen: dict[str, int] = {}
    repeated: set[int] = set()
    for index, programme in sorted(
        enumerate(programmes), key=lambda item: (item[1].get("start", 0), item[0])
    ):
        title = clean_text(programme.get("title"), maximum=400)
        subtitle = clean_text(programme.get("subtitle"), maximum=400)
        bare_title, _ = strip_live_marker(title)
        bare_subtitle, _ = strip_live_marker(subtitle)
        us_context = bool(_US_LEAGUE_RE.search(
            " ".join(map(str, (title, subtitle, *(programme.get("categories") or ()))))))
        matchup = (parse_matchup(bare_title, allow_at=us_context)
                   or parse_matchup(bare_subtitle, allow_at=us_context))
        if matchup is None:
            continue
        key = "|".join(sorted((_team_key(matchup[0]), _team_key(matchup[1]))))
        start = int(programme.get("start") or 0)
        if int(programme.get("stop") or 0) - start < MIN_INFERRED_SECONDS:
            continue  # A quarter of an hour of the last Test is no earlier airing of this one.
        earlier = first_seen.get(key)
        if earlier is not None and start - earlier >= 3600:
            repeated.add(index)
        else:
            first_seen.setdefault(key, start)
    return repeated


# Every listing of two teams fits one of these SQL patterns, and many others do.
MATCHUP_PATTERNS = (
    "% v %", "% v. %", "% vs %", "% vs. %", "% versus %", "% @ %", "% x %", "% at %",
)
_PREFILTER_RE = re.compile(
    r"(?:\blive\b|ao\s+vivo|en\s+vivo|en\s+direct|diretta|canl[ıi]|пряко|"
    r"\bvs?\.?\s|\sx\s|\s@\s|\sat\s|\s[-–—]\s)",
    re.I,
)


def may_be_sports_programme(title: str, subtitle: str = "") -> bool:
    """Cheap filter before rich programme details are parsed."""

    return bool(_PREFILTER_RE.search(f" {title} {subtitle} "))


__all__ = [
    "Candidate",
    "FeedChannel",
    "MATCHUP_PATTERNS",
    "SCHEMA_VERSION",
    "build_feed",
    "classify_guide_programme",
    "classify_provider_event",
    "deduplicate",
    "detect_sport",
    "listed_teams",
    "may_be_sports_programme",
    "parse_matchup",
    "played_together",
    "proof_of_play",
    "quality_label",
    "repeated_airings",
    "same_teams",
    "settle_sports",
    "strip_live_marker",
    "team_words",
    "validate_feed",
    "write_feed",
]
