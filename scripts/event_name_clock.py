"""Read when an event takes place from the words in its channel's name.

Providers write the day, the clock and the time zone in any order they like:

    03. EPL 01 | Brentford vs Newcastle United (Sat 12:30 UK)
    LOI 10: Sligo Rovers FC vs Bohemian FC // UK Sat 1 Apr 7:45pm // ET Sat 1 Apr 2:45pm
    NFL | 06 - 12/26 8pm Commanders at Vikings
    Fite TV 18 HD: Bryce Henry vs Roderick Stewart - Sat,18 Oct 21:00 ET

One rule reads all of them: every clock takes the day and the zone that stand
beside it. Two things are never guessed.

* Which day is meant. A weekday without a date is the coming such day, counted
  from the time the name first appeared. An old name must not turn into next
  week's game, so the caller says when the name was first seen and when it was
  last known to be absent. If one such day went by in between, the day stays
  open. Once the name has stood there for more than a week, its event is over.
* Which clock is meant. Without a zone in the name the caller may offer the
  market's own zone; without that the event gets no start time. It is still
  called over once its day has passed everywhere on earth.

SKytv reads the same names on the device (ChannelNameEventGuide.kt). The names
in contracts/event_names_cases.json hold for both.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo

# A date without a year is only taken for a coming event this close to it.
NEARBY_DAYS = 31
# How long an event is counted as running when its name gives no end.
RUNNING_SECONDS = 3 * 3600
# A name without a date is written at most a week before its event.
WRITTEN_AHEAD_SECONDS = 8 * 86400
# A wall clock is within 14 hours of UTC everywhere on earth. One day after a
# clock of unknown zone its event is over, with ten hours left for the event.
OVER_EVERYWHERE_SECONDS = 24 * 3600
MAX_FUTURE_DAYS = 550
# Providers write a day like 2098-12-31 on a channel that has no event.
NO_EVENT_YEAR = 2090
MAX_RANGE_SECONDS = 48 * 3600

_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
# Monday, Thursday and Sunday Night Football.
_NIGHT_FOOTBALL = {"mnf": 0, "tnf": 3, "snf": 6}
_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

# Zone words with one meaning.  EST, EDT, BST and the like name one offset and
# are refused when the season contradicts them.  IST, CST and other words with
# several meanings are left unread.
_ZONES: dict[str, tuple[str, str]] = {
    "UK": ("Europe/London", ""), "BST": ("Europe/London", "BST"),
    "GMT": ("UTC", ""), "UTC": ("UTC", ""),
    "ET": ("America/New_York", ""), "EST": ("America/New_York", "EST"), "EDT": ("America/New_York", "EDT"),
    "PT": ("America/Los_Angeles", ""), "PST": ("America/Los_Angeles", "PST"), "PDT": ("America/Los_Angeles", "PDT"),
    "CET": ("Europe/Paris", "CET"), "CEST": ("Europe/Paris", "CEST"),
    "AEST": ("Australia/Brisbane", ""), "AEDT": ("Australia/Sydney", "AEDT"),
}
UNREAD_ZONE = "?"
_ZONE = r"(?:UK|BST|GMT|UTC|EST|EDT|ET|PST|PDT|PT|CEST|CET|AEST|AEDT)"
_OTHER_ZONE = (
    r"(?:IST|PKT|CST|CDT|CT|MST|MDT|MT|AKST|AKDT|HST|AST|ADT|NST|BRT|ART|MSK|TRT|SAST|WAT|CAT|EAT|"
    r"GST|AWST|ACST|ACDT|NZST|NZDT|JST|KST|SGT|HKT|WIB|EET|EEST|WET|WEST)"
)
_WEEKDAY = (
    r"(?:Mon(?:day)?|Tue(?:s(?:day)?)?|Wed(?:s|nesday)?|Thu(?:r(?:s(?:day)?)?)?|Fri(?:day)?|"
    r"Sat(?:urday)?|(?<!Connecticut )Sun(?:day)?|[MTS]NF)"
)
_MONTH = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|June?|July?|Aug(?:ust)?|"
    r"Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
_DATE = (
    rf"(?:\d{{1,2}}(?:st|nd|rd|th)?\s*{_MONTH}\.?(?:,?\s+20\d\d(?![\d:]))?"
    rf"|{_MONTH}\.?\s*\d{{1,2}}(?:st|nd|rd|th)?(?![\d:])(?:,?\s+20\d\d(?![\d:]))?"
    r"|20\d\d-\d{1,2}-\d{1,2}(?!\d)"
    r"|(?<![\d/.-])(?:\d{1,2}/\d{1,2}(?:/(?:20)?\d\d)?|\d{1,2}\.\d{1,2}(?:\.(?:20)?\d\d)?"
    r"|\d{1,2}-\d{1,2}(?:-(?:20)?\d\d)?)(?![\d/])"
    r"|\d{1,2}(?:st|nd|rd|th))"
)
_CLOCK = re.compile(
    r"(?<![\w:./+-])(?P<hour>\d{1,2})"
    r"(?:(?:[:.hH](?P<minute>[0-5]\d)(?::[0-5]\d)?)\s*(?P<half>[ap]\.?m\b\.?)?(?:\s?(?:h|hrs|uhr)\b)?"
    r"|(?P<packed>[0-5]\d)?\s*(?P<only_half>[ap]\.?m\b\.?))(?![\w:]|\.\d)",
    re.I,
)
# What may stand between the parts of one time.
_GLUE = r"[\s,)(\]\[@|–—-]{0,4}(?:at\s+)?"
_BEFORE_CLOCK = re.compile(
    rf"(?:(?<!\w)(?P<zone>{_ZONE}):?\s+)?"
    rf"(?:(?:(?<![\w-])|(?<=\d-))(?P<weekday>{_WEEKDAY})\b(?:[–—/-](?P<last_day>{_WEEKDAY})\b)?\.?[\s,]*)?"
    rf"(?:(?<!\w)(?P<date>{_DATE}){_GLUE})?"
    rf"(?:(?<![\w-])(?P<weekday_after>{_WEEKDAY})\b\.?{_GLUE})?$",
    re.I,
)
_AFTER_CLOCK = re.compile(
    # "12:30 West Brom" names a team, not Western European Summer Time.
    rf"^\s*(?:\(\s*)?(?:(?P<zone>{_ZONE})(?:\s+time)?|(?P<other>LOCAL|(?-i:{_OTHER_ZONE})))\b\s*\)?", re.I
)
_DAY_AFTER_CLOCK = re.compile(
    rf"^{_GLUE}(?:(?P<weekday>{_WEEKDAY})\b\.?[\s,]*)?(?:(?P<date>{_DATE}))?(?![\w:/])", re.I
)
_UNTIL = re.compile(r"^\s*(?:-|–|—|to|until)\s*$", re.I)
# "6:30/8pm" names two times and leaves open which is meant.
_SECOND_CLOCK = re.compile(r"^\s*/\s*\d{1,2}(?::[0-5]\d)?\s*(?:[ap]\.?m\b\.?)?(?![\w:/])", re.I)
# A day on its own: "(Sat)" or "| 16/08/24 |".
_LONE_DAY = re.compile(
    rf"(?:(?<=[(\[|])|(?<=//)|^)\s*(?:(?P<weekday>{_WEEKDAY})\b\.?[\s,]*)?(?P<date>{_DATE})?\s*(?=[)\]|]|//|$)", re.I
)
# "Bolton 12:30 Burnley 26/12": the hour stands between the two teams and the day behind them.
_DATE_AT_END = re.compile(rf"(?<=\s)(?!24/7|\d\.\d\b|\d{{1,2}}(?:st|nd|rd|th)\s*$)(?P<date>{_DATE})\s*$", re.I)
_SIDE_BEFORE = re.compile(r"[^\W\d_]{2}[^:|()\[\]]*$")
_SIDE_AFTER = re.compile(r"[^:|()\[\]]*[^\W\d_]{2}[^:|()\[\]]*")
_NOT_TWO_SIDES = re.compile(
    r"\b(?:vs?|versus|at|x|practice|qualifying|race|sprint|stage|round|day|session|final|heat|show|prelims|card)\b|@", re.I
)
_TWO_SIDES = re.compile(r"\s(?:vs?\.?|versus|at|x|@)\s", re.I)
_UNREAD_WORD_AFTER = re.compile(r"^\s*([A-Z]{2,5})\s*(?=[)\]|]|//|$)")
_WORDS_NOT_ZONES = frozenset({"HD", "SD", "FHD", "UHD", "HEVC", "LIVE", "PPV", "TV"})


@dataclass(frozen=True)
class NameTime:
    """One time written in a name, as far as the name gives it."""

    start: int
    end: int
    weekday: int | None = None
    day: int | None = None
    month: int | None = None
    year: int | None = None
    numbers: tuple[int, int] | None = None
    hour: int | None = None
    minute: int = 0
    until: tuple[int, int] | None = None
    zone: str = ""
    words: str = ""
    more_days: int = 0
    # It stands between the two sides of a game, where others write "vs".
    between_sides: bool = False

    @property
    def has_day(self) -> bool:
        return self.weekday is not None or self.day is not None or self.numbers is not None

    @property
    def relative(self) -> bool:
        """Whether the day depends on when the name was written."""
        return self.has_day and self.numbers is None and (self.day is None or self.month is None)


@dataclass(frozen=True)
class EventTime:
    """``status`` is scheduled, past or open; only scheduled has a start."""

    status: str
    words: str
    start_epoch: int | None = None
    end_epoch: int | None = None
    zone: str = ""


def _weekday(word: str | None) -> int | None:
    if not word:
        return None
    word = word[:3].casefold()
    return _NIGHT_FOOTBALL[word] if word in _NIGHT_FOOTBALL else _WEEKDAYS.index(word)


def _date_parts(word: str | None) -> dict:
    if not word:
        return {}
    month = re.search(_MONTH, word, re.I)
    if month:
        year = re.search(r"20\d\d$", word)
        rest = word[:year.start()] if year else word
        return {
            "month": _MONTHS.index(month.group()[:3].casefold()) + 1,
            "day": int(re.search(r"\d{1,2}", rest[:month.start()] + " " + rest[month.end():]).group()),
            "year": int(year.group()) if year else None,
        }
    numbers = [int(value) for value in re.findall(r"\d+", word)]
    if numbers[0] > 2000:
        return {"year": numbers[0], "month": numbers[1], "day": numbers[2]}
    if len(numbers) == 1:
        return {"day": numbers[0]}
    year = numbers[2] if len(numbers) > 2 else None
    return {"numbers": (numbers[0], numbers[1]), "year": year + 2000 if year is not None and year < 100 else year}


def _clock_parts(match: re.Match[str]) -> tuple[int, int] | None:
    """Hour and minute, or None for a clock that could be morning or evening."""
    hour = int(match.group("hour"))
    minute = int(match.group("minute") or match.group("packed") or 0)
    half = (match.group("half") or match.group("only_half") or "")[:1].casefold()
    if half:
        return (hour % 12 + (12 if half == "p" else 0), minute) if 1 <= hour <= 12 else None
    if hour > 23 or len(match.group("hour")) < 2:
        return None
    return hour, minute


def _words(text: str) -> str:
    """The provider's own words for a time, without the marks around them."""
    text = " ".join(re.sub(r"[()\[\]|@]", " ", text).split()).strip(" ,;:/–—-")
    text = re.sub(r"(\d:[0-5]\d):[0-5]\d", r"\1", text)
    text = re.sub(r"(?<!\d)(\d{1,2})([0-5]\d)\s*(?=[ap]\.?m\b)", r"\1:\2", text, flags=re.I)
    return re.sub(r"(?<=\d)\s*([ap])\.?m\b\.?", lambda half: f" {half.group(1).upper()}M", text, flags=re.I)


def read_name_times(text: str) -> list[NameTime]:
    """Every time written in ``text``, in the order it stands there."""

    found: list[NameTime] = []
    clocks = list(_CLOCK.finditer(text))
    taken = 0
    skip = False
    for index, clock in enumerate(clocks):
        if skip:
            skip = False
            continue
        start, end = clock.span()
        before = _BEFORE_CLOCK.search(text, taken, start)
        # A clock with a dot or an "h" is only a clock beside a day.
        parts = _clock_parts(clock)
        weekday = last_day = date_word = zone = None
        if before is not None:
            weekday = before.group("weekday") or before.group("weekday_after")
            last_day = before.group("last_day")
            date_word, zone = before.group("date"), before.group("zone")
            if weekday or date_word or zone:
                start = before.start()
        until = None
        second = _SECOND_CLOCK.match(text[end:])
        if second is not None:
            parts, end = None, end + second.end()
        elif index + 1 < len(clocks) and _UNTIL.match(text[end:clocks[index + 1].start()]):
            until = _clock_parts(clocks[index + 1])
            if until is not None:
                end, skip = clocks[index + 1].end(), True
        after = _AFTER_CLOCK.match(text[end:])
        if after is not None:
            zone = after.group("zone") or UNREAD_ZONE
            end += after.end()
        elif not zone:
            word = _UNREAD_WORD_AFTER.match(text[end:])
            if word is not None and word.group(1) not in _WORDS_NOT_ZONES:
                zone = UNREAD_ZONE
                end += word.end()
        if not weekday and not date_word:
            day_after = _DAY_AFTER_CLOCK.match(text[end:])
            if day_after is not None and (day_after.group("weekday") or day_after.group("date")):
                weekday, date_word = day_after.group("weekday"), day_after.group("date")
                end += day_after.end()
        loose = not re.search(r":|[ap]\.?m", clock.group(), re.I)
        if loose and not weekday and not date_word:
            continue
        found.append(NameTime(
            start=start, end=end, words=_words(text[start:end]),
            weekday=_weekday(weekday), zone=(zone or "").upper(),
            hour=parts[0] if parts else None, minute=parts[1] if parts else 0, until=until,
            more_days=(_weekday(last_day) - _weekday(weekday)) % 7 if last_day else 0,
            **_date_parts(date_word),
        ))
        taken = end
    lone = [
        NameTime(start=match.start(), end=match.end(), words=_words(match.group()),
                 weekday=_weekday(match.group("weekday")), **_date_parts(match.group("date")))
        for match in _LONE_DAY.finditer(text)
        if (match.group("weekday") or (match.group("date") and re.search(r"[A-Za-z/.-]", match.group("date"))))
        and not any(match.start() < other.end and other.start < match.end() for other in found)
    ]
    between_sides = False
    if not lone and len(found) == 1 and not found[0].has_day:
        last = _DATE_AT_END.search(text, found[0].end)
        if last is not None:
            lone = [NameTime(start=last.start(), end=last.end(), words=_words(last.group()),
                             **_date_parts(last.group("date")))]
            between_sides = bool(
                _SIDE_BEFORE.search(text[:found[0].start]) and _SIDE_AFTER.fullmatch(text[found[0].end:last.start()])
                and not _NOT_TWO_SIDES.search(text)
            )
    if len(lone) == 1 and len(found) == 1 and not found[0].has_day:
        # "| 16/08/24 | St Patrick's VS Killeavy | 7:15 PM"
        day, clock_time = lone[0], found[0]
        joined = replace(clock_time, weekday=day.weekday, day=day.day, month=day.month, year=day.year,
                         numbers=day.numbers, words=f"{day.words} {clock_time.words}", between_sides=between_sides)
        return sorted([joined, day], key=lambda time: time.start)
    return sorted(found + lone, key=lambda time: time.start)


_NUMBERING = re.compile(r"^\d{2,3}\.\s+(?=\S)")
_NOISE_FIELD = re.compile(
    r"^(?:(?:8K|4K|UHD|FHD|HD|SD|HEVC|LIVE|LIVE NOW|UPCOMING|EXCLUSIVE|B1G\+|\(D\))\s*)+$", re.I
)
# "GB-DAZN 75: ", "EPL 01 | ", "BTN+ 1 HD (D): ": the channel's place in a row of channels.
_SLOT = re.compile(
    r"^(?P<label>[^|:]{0,40}?[A-Za-z+)])[\s#]*(?P<number>\d{1,4})[a-z]?(?:\s+(?:8K|4K|UHD|FHD|HD|SD))*\s*(?:\(D\))?"
    r"\s*(?:[:|]|-(?=\s)|$)\s*(?P<rest>.*)$",
    re.I,
)
# A number after these words counts something in the event itself.
_COUNTED = re.compile(
    r"(?:\b(?:UFC|PFL|WWE|AEW|Bellator|Oktagon|KSW|BKFC|LFA|Fight Night|Week|Round|Day|Matchday|Gameweek|MD|GW|"
    r"Game|Match|Stage|Episode|Season|Series|Race|Heat|Part|Group|Session|Leg|Test|ODI|T20|Vol|Formula|U|Top|vs?\.?|at)|@)\s*$", re.I
)
_SLOT_WITHOUT_MARK = re.compile(
    r"^(?:(?:LIVE\s+)?EVENT|NFL|W?NBA|NCAA[A-Z]?|NHL|MLB|MLS)\s+\d{1,3}\s+(?=[^\W\d])", re.I
)
_SLOT_AT_END = re.compile(r"^(?:[A-Z]{2,3}\s*:\s*)?[^|:]{1,40}\b(?:PPV|EVENT)\s+\d{1,3}$", re.I)
# "Hornets vs Thunder @ Dec 18 7:00 PM :NBA 01"
_SLOT_BEHIND = re.compile(r"(?:^|\s):[A-Z][A-Z+]{1,9}\s*\d{1,3}\s*$", re.I)


_MARKET = re.compile(r"^\(?\s*(?:[A-Z]{2,3}|CANADA|INDIA)\s*\)?\s*(?:[:|]|-(?=\s)|$)\s*")
_MARKETS = frozenset({
    "US", "USA", "UK", "GB", "CA", "CAN", "CANADA", "IN", "INDIA", "FR", "DE", "ES", "NL", "BR", "PK", "AU", "NZ", "UAE",
})


def is_noise(text: str) -> bool:
    """Whether a text only says how a stream is sent: "8K EXCLUSIVE"."""
    return bool(_NOISE_FIELD.match(text))


def _trim_field(field: str) -> str:
    field = re.sub(r"\s+_\s+", " - ", field)
    field = re.sub(r"(?<=\w)_(?=\w)", "-", field)
    field = re.sub(r"\(\s*\)|\[\s*\]", " ", field)
    # A bracket whose time was taken out: "Brentford vs Newcastle United ( ".
    field = re.sub(r"[(\[](?=\s|$)|(?:(?<=\s)|^)[)\]]", " ", field)
    field = " ".join(field.split())
    return re.sub(r"(?:\s+(?:at|on))$", "", field.strip(" |:;,@*/\t-–—"), flags=re.I).strip()


def _without_slot(fields: list[str]) -> list[str]:
    """The fields without the slot label in front, or unchanged when there is none."""

    slot = _SLOT.match(fields[0])
    if slot is None or (
        _COUNTED.search(slot.group("label")) and not slot.group("number").startswith("0")
    ):
        return fields
    rest = _trim_field(slot.group("rest"))
    return ([rest] if rest else []) + fields[1:] or fields


def event_title(text: str, times: list[NameTime]) -> str:
    """The event of a name: without its time, its slot number and technical words."""

    bare = text
    for time in sorted(times, key=lambda item: item.start, reverse=True):
        before = re.sub(r"\b(?:start|stop|end)\s*:?\s*$", "", bare[:time.start], flags=re.I)
        bare = before + (" vs " if time.between_sides else " ") + bare[time.end:]
    bare = _SLOT_BEHIND.sub("", _NUMBERING.sub("", bare.strip()))
    fields = [_trim_field(field) for field in re.split(r"\||//", bare)]
    fields = [field for field in fields if field and not _NOISE_FIELD.match(field)]
    if not fields:
        return ""
    numbered = re.fullmatch(r"\d{1,3}\s*(?:-\s*(.*))?", fields[1]) if len(fields) > 1 else None
    if numbered and (numbered.group(1) or len(fields) > 2):
        # "NFL | 14 - 4:25pm 49ers at Chiefs"
        fields = [numbered.group(1)] * bool(numbered.group(1)) + fields[2:]
    elif len(fields) > 1 and (
            fields[0].strip("() ").upper() in _MARKETS
            # "TH | MonoMax PL 01: Brentford vs Newcastle United"
            or re.fullmatch(r"[A-Z]{2,3}", fields[0]) and _without_slot(fields[1:]) != fields[1:]):
        fields = _without_slot(fields[1:])
    else:
        market = _MARKET.match(fields[0])
        behind = [fields[0][market.end():]] + fields[1:] if market and fields[0][market.end():] else fields
        shorter = _without_slot(behind)
        fields = shorter if shorter != behind else _without_slot(fields)
    if len(fields) > 1 and _SLOT_AT_END.match(fields[-1]):
        del fields[-1]
    title = " | ".join(dict.fromkeys(filter(None, (_SLOT_WITHOUT_MARK.sub("", field) for field in fields))))
    return title if len(re.findall(r"[^\W\d_]", title)) >= 3 else " ".join(text.split())


def _zone_info(zone: str) -> tuple[tzinfo | None, str]:
    name, only = _ZONES.get(zone, ("", ""))
    return (ZoneInfo(name) if name else None), only


def _instant(day: date, hour: int, minute: int, zone: tzinfo, only: str) -> int | None:
    """The moment of a wall clock, or None when it is missing, doubled or out of season."""
    moments = []
    for fold in (0, 1):
        local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone, fold=fold)
        if local.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None) != local.replace(tzinfo=None):
            continue
        if only and local.tzname() != only:
            continue
        moment = int(local.timestamp())
        if moment not in moments:
            moments.append(moment)
    return moments[0] if len(moments) == 1 else None


def _dates_of(time: NameTime, near: date, month_first: bool | None) -> list[date]:
    """The dates a day-and-month can mean, nearest first."""
    if time.numbers is not None:
        first, second = time.numbers
        orders = {(first, second), (second, first)}
        if month_first is not None and time.weekday is None and max(first, second) <= 12:
            orders = {(second, first)} if month_first else {(first, second)}
    else:
        orders = {(time.day, time.month)}
    years = [time.year] if time.year else range(near.year - 8, near.year + 2)
    dates = set()
    for day, month in orders:
        for year in years:
            try:
                value = date(year, month, day)
            except (TypeError, ValueError):
                continue
            if time.weekday is None or value.weekday() == time.weekday:
                dates.add(value)
    return sorted(dates, key=lambda value: (abs((value - near).days), value))


def _coming_day(time: NameTime, after: int, zone: tzinfo, only: str) -> int | None:
    """The coming day a weekday names, or today's while the event is running."""
    local = datetime.fromtimestamp(after - RUNNING_SECONDS, zone).date()
    for offset in range(NEARBY_DAYS + 1 if time.day else 8):
        day = local + timedelta(days=offset)
        if day.weekday() != time.weekday or (time.day and day.day != time.day):
            continue
        moment = _instant(day, time.hour, time.minute, zone, only)
        if moment is not None and moment + RUNNING_SECONDS > after:
            return moment
    return None


def _resolve(
    time: NameTime, *, now: int, seen: int | None, absent: int | None,
    default_zone: str, month_first: bool | None,
) -> tuple[str, int | None, tzinfo | None, str]:
    reference = seen if seen is not None else now
    zone, only = _zone_info(time.zone)
    if zone is None and not time.zone and default_zone:
        zone, only = ZoneInfo(default_zone), ""
    if time.relative:
        written_ahead = WRITTEN_AHEAD_SECONDS + time.more_days * 86400
        unsettled = "past" if seen is not None and now - seen > written_ahead else "open"
        if time.weekday is None or time.more_days:  # "Sat-Wed 08:00" has a start on each of its days.
            return unsettled, None, zone, only
        if time.day:
            around = datetime.fromtimestamp(reference, timezone.utc).date()
            if not any(
                day.weekday() == time.weekday and day.day == time.day
                for day in (around + timedelta(days=offset) for offset in range(-1, NEARBY_DAYS + 1))
            ):
                # No Saturday the 19th in the coming month: that day is over.
                return "past", None, zone, only
        if time.hour is None or zone is None or seen is None or absent is None:
            return unsettled, None, zone, only
        first = _coming_day(time, absent, zone, only)
        second = _coming_day(time, seen, zone, only)
        if first is None or first != second:
            return unsettled, None, zone, only
        return "scheduled", first, zone, only
    near = datetime.fromtimestamp(reference, zone or timezone.utc).date()
    dates = _dates_of(time, near, month_first)
    if not dates:
        return "open", None, zone, only
    if time.numbers is not None and time.weekday is None and month_first is None:
        # 11/09 is a date in September or in November.
        nearby = {value for value in dates if time.year or abs((value - near).days) <= 183}
        if len(nearby) > 1:
            latest = max(nearby)
            passed = datetime(latest.year, latest.month, latest.day, tzinfo=timezone.utc).timestamp()
            return ("past" if passed + 2 * 86400 < now else "open"), None, zone, only
    day = dates[0]
    dated = time.year is not None or time.weekday is not None
    if zone is None or time.hour is None:
        hour, minute = (23, 59) if time.hour is None else (time.hour, time.minute)
        latest = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc).timestamp()
        if latest + OVER_EVERYWHERE_SECONDS < now and (day - near).days <= NEARBY_DAYS:
            return "past", None, zone, only
        return "open", None, zone, only
    moment = _instant(day, time.hour, time.minute, zone, only)
    if moment is None:
        return "open", None, zone, only
    distance = (moment - reference) / 86400
    if distance > (MAX_FUTURE_DAYS if dated else NEARBY_DAYS):
        return "open", None, zone, only
    if not dated and absent is None and moment + RUNNING_SECONDS > now:
        # "29/12 05:30" may stand there since last year.
        return "open", None, zone, only
    if not dated and distance < -NEARBY_DAYS:
        # A passed date without a year: which year it was is not known, only that it is over.
        # A new name with such a date may mean next year, so that stays open.
        fresh = absent is not None and now - absent < NEARBY_DAYS * 86400
        return ("open" if fresh else "past"), None, zone, only
    return "scheduled", moment, zone, only


def event_time(
    times: list[NameTime], *, now: int, seen: int | None = None,
    absent: int | None = None, default_zone: str = "", month_first: bool | None = None,
) -> EventTime | None:
    """When the event of a name takes place, or None when the name has no time.

    ``seen`` is when the name first appeared and ``absent`` the last moment it
    was known not to be there; leave both out when the name's age is unknown.
    """

    if any(time.year and time.year >= NO_EVENT_YEAR for time in times):
        return None
    usable = times
    if any(time.zone == UNREAD_ZONE for time in times):
        # A zone nobody can read casts doubt on every clock but one with its own zone.
        usable = [time for time in times if time.zone in _ZONES] or times
        default_zone = ""
    dated = [time for time in usable if time.has_day]
    if not usable:
        return None
    years = {time.year for time in dated if time.year}
    if len(years) == 1:
        # "Jun 07 7:30AM ET (2026-06-07 07:30:00)": one of the two gives the year.
        dated = [time if time.year or time.relative else replace(time, year=next(iter(years))) for time in dated]
    if not dated:
        old = seen is not None and now - seen > WRITTEN_AHEAD_SECONDS
        return EventTime("past" if old else "open", " // ".join(dict.fromkeys(time.words for time in usable)))
    clocked = [time for time in dated if time.hour is not None]
    readable = clocked or dated
    results = [
        (time, *_resolve(time, now=now, seen=seen, absent=absent,
                         default_zone=default_zone, month_first=month_first))
        for time in readable
    ]
    named = [result for result in results if result[0].zone] or results
    words = " // ".join(dict.fromkeys(result[0].words for result in results))
    scheduled = [result for result in named if result[1] == "scheduled"]
    if all(result[1] == "past" or (result[1] == "scheduled" and result[2] + 2 * 86400 < now)
           for result in named) and len({result[2] for result in named}) != 1:
        # Two clocks that disagree by an hour still agree that it is over.
        return EventTime("past", words)
    if scheduled and len(scheduled) == len(named):
        starts = {result[2] for result in scheduled}
        if len(starts) != 1:
            return EventTime("open", words)
        time, _status, start, zone, only = scheduled[0]
        end = None
        if time.until is not None and zone is not None:
            day = datetime.fromtimestamp(start, zone).date()
            for later in (day, day + timedelta(days=1)):
                moment = _instant(later, *time.until, zone, only)
                if moment is not None and 0 < moment - start <= MAX_RANGE_SECONDS:
                    end = moment
                    break
        return EventTime("scheduled", words, start, end, str(zone))
    return EventTime("past" if all(result[1] == "past" for result in named) else "open", words)


def _fits(time: NameTime, day: date) -> bool:
    """Whether a day has all that a name says of it."""
    if time.weekday is not None and day.weekday() != time.weekday:
        return False
    if time.year and day.year != time.year:
        return False
    if time.numbers is not None:
        return time.numbers in {(day.day, day.month), (day.month, day.day)}
    return time.day in {None, day.day} and time.month in {None, day.month}


def fitting_moments(times: list[NameTime], *, first: int, last: int, default_zone: str = "") -> frozenset[int]:
    """The moments between two others that have the clock of a name, and its day as far as it gives one.

    "1pm" fits once a day. Nothing fits a clock without a zone, a match over several
    days, or two clocks that never show the same moment.
    """

    clocked = [time for time in times if time.hour is not None]
    alone = [time for time in times if time.hour is None]
    if not clocked or not all(time.has_day for time in alone) or any(
            time.zone == UNREAD_ZONE or time.more_days for time in times):
        return frozenset()
    fitting = []
    for time in clocked:
        zone, only = _zone_info(time.zone)
        if zone is None and default_zone:
            zone = ZoneInfo(default_zone)
        if zone is None:
            return frozenset()
        begin = datetime.fromtimestamp(first, zone).date()
        days = (begin + timedelta(days=number) for number in range((last - first) // 86400 + 2))
        moments = (
            _instant(day, time.hour, time.minute, zone, only)
            for day in days if all(_fits(part, day) for part in (time, *alone))
        )
        fitting.append({moment for moment in moments if moment is not None and first <= moment <= last})
    return frozenset(set.intersection(*fitting))


def gives_a_date(text: str) -> bool:
    """Whether the times in ``text`` name a date, not only a weekday or a clock."""
    return any(time.has_day and not time.relative for time in read_name_times(text))


def gives_a_year(text: str) -> bool:
    return any(time.year for time in read_name_times(text))


def series_of(text: str) -> str:
    """The row of channels that a name belongs to: "efl" of "EFL01: ...", ":tsn+" of "... :TSN+  11"."""
    behind = _SLOT_BEHIND.search(text)
    label = behind.group() if behind else re.match(r"\D*", _NUMBERING.sub("", text)).group()
    label = re.sub(r"[\d\s]+", " ", label).strip().casefold()
    return label if len(label) <= 24 and re.search(r"[^\W\d_]{2}", label) and not _TWO_SIDES.search(label) else ""


def names_an_event(text: str) -> bool:
    """Whether a name gives an event's day and clock, as no ordinary channel does."""
    return any(
        time.has_day and time.hour is not None and not (time.year and time.year >= NO_EVENT_YEAR)
        for time in read_name_times(text)
    )


__all__ = [
    "EventTime", "NameTime", "event_time", "event_title", "fitting_moments", "gives_a_date", "gives_a_year",
    "names_an_event", "read_name_times", "series_of",
]
