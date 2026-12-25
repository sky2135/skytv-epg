"""The day at Sri Harmandir Sahib, as a guide for the channels that show it.

SGPC's channels show Sri Harmandir Sahib in Amritsar and nothing else.  No guide
source lists them, but what happens there follows a published routine:

* https://old.sgpc.net/time_eng.asp, SGPC's routine from 18 December to 17 February;
* https://www.religionworld.in/golden-temple-amritsar/, the same for every month.
  Its winter agrees with SGPC's page;
* https://hs.sgpc.net/kirtan_duty_english_pdf.php, who sings at which hour.  In the
  second half of December 2026, with sunset at about 5:32 PM, the evening prayer was
  between 5:40 and 6:00 PM, and the Kirtan with Aarti went on until 7:30 PM.

The module is pure: no database, no network, no clock.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterator
from datetime import date, datetime, time, timedelta, timezone
from typing import NamedTuple

GUIDE_ID, NAME = "Sri.Harmandir.Sahib.(SGPC).in", "Sri Harmandir Sahib"

INDIA = timezone(timedelta(hours=5, minutes=30))
LATITUDE, LONGITUDE = 31.62, 74.877
# From this day on the doors open, and the last Hukamnama is read, at these times.
SEASONS = (
    ((2, 18), "02:45", "21:45"), ((3, 14), "02:30", "21:45"), ((4, 14), "02:15", "22:15"), ((5, 14), "02:00", "22:30"),
    ((7, 16), "02:15", "22:15"), ((8, 16), "02:30", "22:15"), ((9, 16), "02:30", "22:00"), ((10, 17), "03:00", "21:30"),
)
# The morning moves with the doors: minutes after they open, title and what happens.
MORNING = (
    (0, "Kirtan", "The doors of Sri Harmandir Sahib open and the Kirtan of the day begins."),
    (60, "Asa di Var", "Kirtan of Asa di Var."),
    (120, "Palki Sahib", "Sri Guru Granth Sahib Ji comes from Sri Akal Takht Sahib in the Palki, during Asa di Var."),
    (150, "First Hukamnama", "The first Hukamnama of the day."),
    (165, "Asa di Var", "The Kirtan of Asa di Var goes on, with the first Ardas."),
    (240, "Ardas and Hukamnama", "The end of Asa di Var, the second Ardas and the Hukamnama."),
    (270, "Kirtan", "Kirtan from Sri Harmandir Sahib, Amritsar."),
)
EVENING = (  # after sunset
    (0, "Rehras Sahib", "Sodar Rehras, the evening prayer, after sunset in Amritsar."),
    (20, "Aarti and Kirtan", "Aarti, and Kirtan from Sri Harmandir Sahib, Amritsar."),
    (110, "Kirtan", "Kirtan from Sri Harmandir Sahib, Amritsar."),
)
NIGHT = (  # after the last Hukamnama
    (0, "Last Hukamnama", "The last Hukamnama of the day."),
    (15, "Sukhasan", "Sri Guru Granth Sahib Ji returns to Sri Akal Takht Sahib in the Palki for the night."),
    (45, "Night in Amritsar", "The doors of Sri Harmandir Sahib are closed and its floor is washed. They open again with the first Kirtan."),
)

_NAME_WORDS = frozenset(
    "sri shri golden temple harmandir harimandir harmandar harimandar darbar sahib amritsar sgpc gurbani kirtan "
    "live tv sd hd fhd uhd 4k".split())
_NAMED = ({"sgpc"}, {"golden", "temple"}, {"harmandir"}, {"harimandir"}, {"harmandar"}, {"harimandar"},
          {"darbar", "sahib", "amritsar"})


class Programme(NamedTuple):
    start: int
    stop: int
    title: str
    description: str


def shown_on(channel_name: str) -> bool:
    """Whether a channel's name says that, and no other Gurdwara, club or town."""
    words = set(re.findall(r"[^\W_]+", channel_name.casefold()))
    return words <= _NAME_WORDS and any(named <= words for named in _NAMED)


def sunset(day: date) -> datetime:
    """Sunset in Amritsar, right to about a minute (NOAA's short formula)."""
    angle = math.tau / 365 * (day.timetuple().tm_yday - 0.5)
    clock_error = 229.18 * (0.000075 + 0.001868 * math.cos(angle) - 0.032077 * math.sin(angle)
                            - 0.014615 * math.cos(2 * angle) - 0.040849 * math.sin(2 * angle))
    tilt = (0.006918 - 0.399912 * math.cos(angle) + 0.070257 * math.sin(angle) - 0.006758 * math.cos(2 * angle)
            + 0.000907 * math.sin(2 * angle) - 0.002697 * math.cos(3 * angle) + 0.00148 * math.sin(3 * angle))
    north = math.radians(LATITUDE)
    half_day = math.degrees(math.acos(
        math.cos(math.radians(90.833)) / (math.cos(north) * math.cos(tilt)) - math.tan(north) * math.tan(tilt)))
    return datetime.combine(day, time(), timezone.utc) + timedelta(minutes=720 + 4 * (half_day - LONGITUDE) - clock_error)


def _day(day: date) -> tuple[datetime, datetime, datetime]:
    """When the doors open, the evening prayer begins and the last Hukamnama is read."""
    _, doors, last = next((season for season in reversed(SEASONS) if (day.month, day.day) >= season[0]), SEASONS[-1])
    evening = sunset(day).astimezone(INDIA).replace(second=0, microsecond=0) + timedelta(minutes=3)
    return (datetime.combine(day, time.fromisoformat(doors), INDIA), evening + timedelta(minutes=-evening.minute % 10),
            datetime.combine(day, time.fromisoformat(last), INDIA))


def _hours(start: datetime, stop: datetime) -> Iterator[datetime]:
    """The start, and every full hour that isn't within half an hour of either end."""
    yield start
    hour = start.replace(minute=0) + timedelta(hours=1)
    while hour <= stop - timedelta(minutes=30):
        if hour - start >= timedelta(minutes=30):
            yield hour
        hour += timedelta(hours=1)


def programmes(window_start: int, window_end: int) -> list[Programme]:
    """What is on between two moments, without a gap."""
    day = datetime.fromtimestamp(window_start, INDIA).date() - timedelta(days=1)
    last_day = datetime.fromtimestamp(window_end, INDIA).date() + timedelta(days=1)
    parts: list[tuple[datetime, str, str]] = []
    while day <= last_day:
        for begin, part in zip(_day(day), (MORNING, EVENING, NIGHT)):
            parts.extend((begin + timedelta(minutes=minutes), title, text) for minutes, title, text in part)
        day += timedelta(days=1)
    found = []
    for (start, title, text), (stop, *_) in zip(parts, parts[1:]):
        begins = [*(_hours(start, stop) if title == "Kirtan" else (start,)), stop]
        found.extend(Programme(int(begin.timestamp()), int(end.timestamp()), title, text)
                     for begin, end in zip(begins, begins[1:]))
    return [programme for programme in found if programme.stop > window_start and programme.start < window_end]
