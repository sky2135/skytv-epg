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
  the guide does not flag as previously shown and that is not a repeat of an
  earlier airing on the same schedule; or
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
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

SCHEMA_VERSION = 1
FEED_KIND = "skytv-live-sports"
PAST_WINDOW_SECONDS = 3 * 3600
FUTURE_WINDOW_SECONDS = 30 * 3600
# Repeats are detected against earlier airings this far before the window.
REPEAT_LOOKBACK_SECONDS = 24 * 3600
# Two teams that play again on another day don't start sooner than this.
NEXT_GAME_SECONDS = 18 * 3600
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
    r"|[(\[]\s*(?:live|ao\s+vivo|en\s+vivo|en\s+directo|directo|en\s+direct|"
    r"direct|diretta)\s*[)\]])\s*$",
    re.I,
)

# Words that mark a programme as something other than the live event itself.
_EXCLUDED_RE = re.compile(
    r"(?:\(\s*r\s*\)|\[\s*r\s*\]|\(\s*rpt\s*\)|\brepeat\b|\bre-?runs?\b|"
    r"\bhighlights?\b|\bhlts?\b|\bhl\b|\breplays?\b|\bclassics?\b|\bretro\b|"
    r"\brewind\b|\breload\b|\breview\b|\brecap\b|\bround-?up\b|\bmagazin[ee]?\b|"
    r"\bpreview\b|\bbest\s+of\b|\bbest\s+moments\b|\bgreatest\b|\bgoals?\s+of\b|"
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
_LISTING_QUALITY_RE = re.compile(r"\b(?:sd|hd|fhd|uhd|4k)\b", re.I)
_YEAR_RE = re.compile(r"(?<![\d/])((?:19|20)\d{2})(?:\s*[-/]\s*((?:19|20)?\d{2}))?(?![\d])")
_SHORT_YEAR_RE = re.compile(r"['’](\d{2})\b")
_NEXT_GAME_RE = re.compile(r"^\s*next\s+(?:game|event|match)\s*:", re.I)
_SCHEDULED_PREFIX_RE = re.compile(r"^\s*live\s*\(scheduled\)\s*:\s*", re.I)

# Ordered: the first rule whose pattern matches decides the sport.
_SPORT_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (sport, re.compile(pattern, re.I))
    for sport, pattern in (
        ("horse_racing", r"\b(?:horse\s+racing|harness\s+racing|greyhounds?|trav|galopp|"
                         r"sky\s+racing|racing\s+tv|tvg|trackside|hipismo|turf)\b"),
        ("darts", r"\b(?:darts|pdc)\b"),
        ("snooker", r"\b(?:snooker|pool)\b"),
        ("cricket", r"\b(?:cricket|odi|t20i?|twenty20|ipl|bbl|wbbl|psl|ilt20|sa20|wpl|cpl|"
                    r"ashes|sheffield\s+shield|super\s+smash|ranji|\d+(?:st|nd|rd|th)\s+test|"
                    r"test\s+(?:match|cricket|day))\b"),
        ("american_football", r"\b(?:nfl|cfl|american\s+football|football\s+americano|"
                              r"college\s+football|ncaa\s+football|ncaaf|super\s+bowl)\b"),
        ("australian_football", r"\b(?:afl|aussie\s+rules|australian\s+football)\b"),
        ("rugby", r"\b(?:rugby|nrl|super\s+rugby|six\s+nations|top\s+14|urc|epcr|"
                  r"premiership\s+rugby|pwr)\b"),
        ("field_hockey", r"\b(?:field\s+hockey|fih|hockey\s+india|hockey\s+sobre\s+(?:hierba|césped))\b"),
        ("ice_hockey", r"\b(?:hockey|nhl|ahl|khl|shl|ice\s+hockey|ishockey|eishockey|hóquei|"
                       r"hockey\s+sur\s+glace|ijshockey)\b"),
                ("basketball", r"\b(?:nba|wnba|euroleague|basketball|basquete|baloncesto|μπάσκετ|"
                       r"basket|pallacanestro)\b"),
        ("baseball", r"\b(?:mlb|baseball|beisbol|béisbol|kbo|npb)\b"),
        ("tennis", r"\b(?:tennis|tênis|tenis|atp|wta|davis\s+cup|wimbledon|"
                   r"roland\s+garros|us\s+open\s+tennis)\b"),
        ("golf", r"\b(?:golf|pga|lpga|dp\s+world\s+tour|ryder\s+cup|liv\s+golf)\b"),
        ("motorsport", r"\b(?:formula\s*[12e]|f1|f2|motogp|nascar|indycar|rally|wrc|"
                       r"supercars|motorsports?|grand\s+prix|moto\s*gp|dtm|wec)\b"),
        ("mma", r"\b(?:ufc|mma|mixed\s+martial\s+arts|bellator|pfl|one\s+championship|"
                r"one\s+friday\s+fights|martial\s+arts)\b"),
        ("boxing", r"\b(?:boxing|boxeo|boxe|boxen)\b"),
        ("wrestling", r"\b(?:wwe|aew|wrestling|lucha\s+libre|smackdown|monday\s+night\s+raw)\b"),
        ("cycling", r"\b(?:cycling|cyclocross|tour\s+de\s+france|vuelta|giro|uci|"
                    r"ciclismo|wielrennen)\b"),
        ("winter_sports", r"\b(?:skiing|ski|biathlon|snowboard|bobsleigh|bobsled|ibsf|"
                          r"skeleton|luge|curling|ski\s+jumping|nordic\s+combined|"
                          r"skoki|alpine|sci\s+alpino|salto\s+con\s+gli\s+sci|fis)\b"),
        ("athletics", r"\b(?:athletics|marathon|diamond\s+league|track\s+and\s+field)\b"),
        ("volleyball", r"\b(?:volleyball|voleibol|vôlei|volley|βόλεϊ|pallavolo)\b"),
        ("handball", r"\b(?:handball|balonmano|handebol|andebol|pallamano|χάντμπολ)\b"),
        ("soccer", r"\b(?:soccer|football|ποδόσφαιρο|futebol|fútbol|futbol|calcio|voetbal|fu(?:ß|ss)ball|"
                   r"piłka\s+nożna|nogomet|fotboll|fodbold|jalkapallo|premier\s+league|"
                   r"la\s+liga|serie\s+a|bundesliga|ligue\s+1|eredivisie|champions\s+league|"
                   r"europa\s+league|conference\s+league|uefa|fifa|fa\s+cup|efl|carabao|"
                   r"copa|mls|a-league|super\s+lig|primeira\s+liga|spfl|"
                   r"saudi\s+pro\s+league|futsal|futebol\s+de\s+salão)\b"),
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
# The same two teams play these on days in a row, no other sport.
_SERIES_SPORTS = frozenset({"baseball", "basketball", "cricket", "ice_hockey"})
# "Football" in a listing does not say which of them.
_FOOTBALL = frozenset({"soccer", "american_football", "australian_football"})

_TEAM_STOP_TOKENS = frozenset({
    "fc", "cf", "afc", "sc", "ac", "cd", "ud", "sv", "fk", "bk", "if", "the",
    "club", "de", "calcio", "sk", "ssc", "as", "rc", "vfb", "vfl", "tsg",
})
_TEAM_ALIASES = {
    "sa": "south africa", "rsa": "south africa", "eng": "england",
    "aus": "australia", "nz": "new zealand", "nzl": "new zealand",
    "ind": "india", "pak": "pakistan", "sl": "sri lanka", "ban": "bangladesh",
    "bd": "bangladesh", "wi": "west indies", "afg": "afghanistan",
    "zim": "zimbabwe", "ire": "ireland", "sco": "scotland", "ned": "netherlands",
    "man utd": "manchester united", "man united": "manchester united",
    "man city": "manchester city", "spurs": "tottenham hotspur",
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

    @property
    def is_sports_channel(self) -> bool:
        return self.genre in {"sports", "events"} or bool(
            set(self.sports) - {"unknown"}
        )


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

    @property
    def has_teams(self) -> bool:
        return bool(self.home and self.away)


@dataclass
class _Cluster:
    members: list[Candidate] = field(default_factory=list)

    @property
    def lead(self) -> Candidate:
        return min(self.members, key=_candidate_preference)


def clean_text(value: object, *, maximum: int = MAX_TEXT) -> str:
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = "".join(
        " " if character.isspace() else character
        for character in text
        if unicodedata.category(character) not in {"Cc", "Cf", "Cs"}
        or character.isspace()
    )
    return _SPACE_RE.sub(" ", text).strip()[:maximum].strip()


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
    return cleaned.strip(" -–—:|"), marked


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


def _dated_to_earlier_season(text: str, *, year: int) -> bool:
    for match in _YEAR_RE.finditer(text):
        first = int(match.group(1))
        second = match.group(2)
        latest = first
        if second:
            latest = int(second) if len(second) == 4 else (first // 100) * 100 + int(second)
            if latest < first:
                latest += 100
        if latest < year - 1 or (latest < year and not second and first < year):
            # A bare previous-year label in January can still be a current
            # season ("2026 Masters" airing in early 2027 is not plausible).
            return True
    for match in _SHORT_YEAR_RE.finditer(text):
        short = int(match.group(1))
        if 2000 + short < year - 1:
            return True
    return False


def _without_brackets(text: str) -> str:
    """Leave out what stands in brackets, and in brackets inside brackets."""

    while (shorter := _PARENTHETICAL_RE.sub(" ", text)) != text:
        text = shorter
    return text


def _clean_side(value: str) -> str:
    side = _without_brackets(value)
    side = _RANK_RE.sub(" ", " " + side)
    side = _SIDE_LEAGUE_PREFIX_RE.sub("", side.strip())
    side = re.sub(r"\s+(?:\d{1,2}[.:]\d{2}\s*(?:am|pm)?|kick-?off.*)$", "", side, flags=re.I)
    side = side.strip(" ,.;:-–—|•`'\"")
    side = clean_text(side.replace("`", "'"), maximum=60)
    if not side or not re.search(r"[^\W\d_]", side):
        return ""
    if len(side.split()) > 6:
        return ""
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
        if len(matched) > 1 or (matched and "•" in text):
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
        return sides[0], sides[1], context
    if not allow_dash:
        return None
    segments = [segment for segment in _SEGMENT_SPLIT_RE.split(base) if segment.strip()]
    for index in range(len(segments) - 1, -1, -1):
        segment = segments[index]
        if len(_DASH_SEPARATOR_RE.findall(segment)) != 1 or "," in segment:
            continue
        sides = _split_sides(segment, _DASH_SEPARATOR_RE)
        if sides is None:
            continue
        if any(
            len(side.split()) > 4 or _EVENT_WORD_RE.search(side) or re.search(r"\d", side)
            for side in sides
        ):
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
    if not short_tokens or len(short_tokens) > len(long_tokens):
        return False
    if not any(len(token) >= 4 for token in short_tokens):
        return False
    position = 0
    for token in short_tokens:
        while position < len(long_tokens) and not (
            len(token) >= 3 and long_tokens[position].startswith(token)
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
    )


def _keys_match(a: str, b: str) -> bool:
    if not a or not b:
        return False
    if a == b:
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


def _clean_league(value: str, *, sport: str) -> str:
    league, _ = strip_live_marker(value)
    league = _without_brackets(league)
    league = re.sub(r"^\s*(?:next\s+game|live)\s*:\s*", "", league, flags=re.I)
    league = clean_text(league.strip(" -–—:|,;•"), maximum=80)
    if fold(league) in {"", "sport", "sports", fold(sport.replace("_", " "))}:
        return ""
    return league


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
    year = datetime.fromtimestamp(start, timezone.utc).year
    if _dated_to_earlier_season(f"{raw_title} {raw_subtitle}", year=year):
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
    from_subtitle = False
    if matchup is None and subtitle:
        matchup = parse_matchup(subtitle, allow_at=us_context, allow_dash=marked)
        from_subtitle = matchup is not None

    if marked:
        if duration < MIN_LIVE_MARKED_SECONDS:
            return None
        if matchup is None and (
            not _EVENT_WORD_RE.search(title)
            or duration < MIN_LIVE_UNNAMED_SECONDS
            or _SHOW_NAMED_LIVE_RE.search(title)
        ):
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
        home, away, context = matchup
        league = _clean_league(title if from_subtitle else context, sport=sport)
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
    year = datetime.fromtimestamp(start, timezone.utc).year
    if _dated_to_earlier_season(text, year=year):
        return None
    sport = detect_sport(text) or detect_sport(channel.category)
    us_context = bool(_US_LEAGUE_RE.search(f"{text} {channel.category} {channel.name}"))
    matchup = parse_matchup(text, allow_at=us_context, allow_dash=False)
    if matchup is None:
        # Precision: an untimed-looking label without two sides is often a
        # show or a multi-game hub.  Keep only clearly named competitions.
        if not _EVENT_WORD_RE.search(text) or not sport or _SHOW_NAMED_LIVE_RE.search(text):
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
    named: dict[str, list[Candidate]] = defaultdict(list)
    for candidate in candidates:
        if candidate.sport_named and candidate.has_teams:
            for word in team_words(candidate.home, candidate.away):
                named[word].append(candidate)
    settled = []
    for candidate in candidates:
        if not candidate.sport_named and candidate.has_teams:
            teams = (candidate.home, candidate.away)
            same = {
                id(other): other for word in team_words(*teams) for other in named.get(word, ())
                if same_teams(teams, (other.home, other.away))
            }.values()
            now = {
                other.sport for other in same
                if _overlaps(candidate.start, candidate.stop, other.start, other.stop)
            }
            if len(now) == 1:
                candidate = replace(candidate, sport=next(iter(now)))
            elif same and candidate.sport not in (now or {other.sport for other in same}):
                candidate = replace(candidate, sport=UNKNOWN_SPORT)
        settled.append(candidate)
    return settled


def deduplicate(candidates: Iterable[Candidate]) -> list[_Cluster]:
    clusters: list[_Cluster] = []
    for candidate in sorted(candidates, key=_candidate_preference):
        for cluster in clusters:
            if any(_same_event(candidate, member) for member in cluster.members):
                cluster.members.append(candidate)
                break
        else:
            clusters.append(_Cluster([candidate]))
    return clusters


def _listing(channel: FeedChannel) -> str:
    """The guide behind a stream: "Sky.Sport.4.nz" and "SkySport4.HD.nz" are one."""
    return re.sub(r"[\W_]+", "", _LISTING_QUALITY_RE.sub("", channel.schedule)).casefold() or channel.stream_id


def without_repeats(clusters: Iterable[_Cluster]) -> list[_Cluster]:
    """One game for two teams that are listed at several times.

    Two teams meet once, and the other listings are repeats or stand at a wrong
    time: "Sport TV 2" shows last night's NBA game in the morning. The game is
    the listing with the best evidence, then the one in the most guides, then
    the earliest. A listing on another day is a second game when a guide calls
    it live or when enough guides have it: more than have the game, or half as
    many in a sport that is played in series.

    Listed at three times or more, never as live and never by two guides at
    once, a game is only repeated: the play itself was days ago.
    """

    def guides(cluster: _Cluster) -> int:
        return len({_listing(member.channel) for member in cluster.members})

    clusters = list(clusters)
    evidence = {
        id(cluster): min(_EVIDENCE_RANK[member.evidence] for member in cluster.members) for cluster in clusters
    }
    marked = _EVIDENCE_RANK["guide_live_title"]
    by_word: dict[str, list[_Cluster]] = defaultdict(list)
    dropped: set[int] = set()
    alone: list[tuple[_Cluster, list[_Cluster]]] = []
    for cluster in sorted(clusters, key=lambda item: (evidence[id(item)], -guides(item), item.lead.start)):
        lead = cluster.lead
        if not lead.has_teams:
            continue
        words = team_words(lead.home, lead.away)
        known = {
            id(other): other for word in words for other in by_word[word]
            if _same_sport(lead.sport, other.lead.sport)
            and same_teams((lead.home, lead.away), (other.lead.home, other.lead.away))
        }.values()
        for other in known:
            another_day = (abs(lead.start - other.lead.start) >= NEXT_GAME_SECONDS
                           and _utc_date(lead.start) != _utc_date(other.lead.start))
            many = (2 * guides(cluster) >= guides(other) if lead.sport in _SERIES_SPORTS
                    else guides(cluster) > guides(other))
            if not another_day or evidence[id(cluster)] > marked and not many:
                dropped.add(id(cluster))
        for word in words:
            by_word[word].append(cluster)
        alone.append((cluster, list(known)))
    for cluster, others in alone:
        times = [cluster, *others]
        if len(times) >= 3 and all(evidence[id(item)] > marked and guides(item) == 1 for item in times):
            dropped.update(map(id, times))
    return [cluster for cluster in clusters if id(cluster) not in dropped]


def _utc_date(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%d")


def _event_id(lead: Candidate, start: int) -> str:
    if lead.has_teams:
        identity = "|".join(sorted((_team_key(lead.home), _team_key(lead.away))))
        when = _utc_date(start)
    else:
        # "NBA Basketball" is another game two hours later.
        identity, when = fold(lead.title), str(start)
    digest = hashlib.sha256(f"{lead.sport}\0{identity}\0{when}".encode("utf-8"))
    return "ev_" + digest.hexdigest()[:20]


def _status(start: int, stop: int, now: int) -> str:
    if stop <= now:
        return STATUS_ENDED
    if start <= now:
        return STATUS_LIVE
    return STATUS_UPCOMING


def _event_payload(cluster: _Cluster, *, generated_at: int) -> dict[str, Any]:
    lead = cluster.lead
    confirmed = [member for member in cluster.members if member.guide_confirmed]
    timing = confirmed or cluster.members
    start = min(member.start for member in timing)
    stop = max(member.stop for member in timing)
    if stop - start > MAX_EVENT_SECONDS:
        stop = start + MAX_EVENT_SECONDS
    league = lead.league or next(
        (member.league for member in sorted(cluster.members, key=_candidate_preference) if member.league),
        "",
    )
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
    for member in sorted(
        by_stream.values(),
        key=lambda item: (
            not item.guide_confirmed,
            _EVIDENCE_RANK[item.evidence],
            -_QUALITY_RANK.get(quality_label(item.channel.name), 0),
            fold(item.channel.name),
            item.channel.stream_id,
        ),
    )[:MAX_CHANNELS_PER_EVENT]:
        entry: dict[str, Any] = {
            "streamId": member.channel.stream_id,
            "name": clean_text(member.channel.name, maximum=MAX_TEXT),
            "guideConfirmed": member.guide_confirmed,
            "live": member.evidence in {"guide_live_flag", "guide_live_title"},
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
        "guideLive": best_evidence in {"guide_live_flag", "guide_live_title"},
        "guideConfirmed": bool(confirmed),
        "channels": channels,
    }
    if league:
        payload["league"] = league
    if lead.has_teams:
        payload["home"] = lead.home
        payload["away"] = lead.away
    return payload


def build_feed(
    *,
    server_id: str,
    generated_at: int,
    candidates: Iterable[Candidate],
    past_seconds: int = PAST_WINDOW_SECONDS,
    future_seconds: int = FUTURE_WINDOW_SECONDS,
) -> dict[str, Any]:
    window_start = int(generated_at) - int(past_seconds)
    window_end = int(generated_at) + int(future_seconds)
    in_window = settle_sports(
        candidate for candidate in candidates
        if candidate.stop > window_start and candidate.start < window_end
    )
    events = [
        _event_payload(cluster, generated_at=int(generated_at))
        for cluster in without_repeats(deduplicate(in_window))
    ]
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
        by_id.setdefault(event["id"], event)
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
        earlier = first_seen.get(key)
        if earlier is not None and start - earlier >= 3600:
            repeated.add(index)
        else:
            first_seen.setdefault(key, start)
    return repeated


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
    "SCHEMA_VERSION",
    "build_feed",
    "classify_guide_programme",
    "classify_provider_event",
    "deduplicate",
    "detect_sport",
    "listed_teams",
    "may_be_sports_programme",
    "parse_matchup",
    "quality_label",
    "repeated_airings",
    "same_teams",
    "settle_sports",
    "strip_live_marker",
    "team_words",
    "validate_feed",
    "write_feed",
]
