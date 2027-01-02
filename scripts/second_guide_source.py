#!/usr/bin/env python3
"""A second free guide source, for channels that EPGShare has no listing of.

Open-EPG (www.open-epg.com) writes one XMLTV file for each country, and asks to
fetch a file once a day. ``fetch`` does that in a job of its own, and keeps of
all files what any list of channels can use, in two small files:

* ``channels.json``: every listing of the site, and whether it can be used;
* ``listings.xml.gz``: the programmes of those that can.

A name proves nothing about the times, and the site's files differ: Spain's
stand an hour late, Egypt's show other programmes, Serbia's have several clocks.
So a listing is used only when its hours are proven (``Clocks``): against other
guides of the channel, or those of the listings that came from the same website.
The same look at all of EPGShare finds listings there that stand at a wrong
hour (``at_right_hours``), for the builds too.

Some listings show another channel's programmes: thirty Arabic channels one
film channel's, Canada's Disney XD those of Cottage Life. The same programmes
under a name that has nothing in common give them away, and they are left out.

What the site sent stays in ``--site-dir``. While files are there, the job works
with them and does not ask the site.

``build_epg_streaming.take_second_source`` chooses a listing for each channel
that still needs one (``choose``), after everything else has been tried.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from collections.abc import Callable, Container, Iterable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
import csv
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache, partial
import gzip
import html
import io
import json
from pathlib import Path
import re
import sys
import time
from typing import Any, BinaryIO
import zlib
from zoneinfo import ZoneInfo

from lxml import etree
import requests

sys.path.insert(0, str(Path(__file__).resolve().parent))

import borrowed_listings
import guide_lengthening
import listed_stations
import listing_clocks
import provider_guide_owner
import provider_list_profile
import same_programmes
from side_by_side import for_each
import worldwide_channels
from xmltv_programmes import parse_xmltv_time

SITE = "https://www.open-epg.com"
FEED = "OPEN_EPG"
SOURCE = "openepg"  # its listings in a guide store
CHANNELS, LISTINGS = "channels.json", "listings.xml.gz"
SCHEMA_VERSION = 2
# What somebody saw in listings whose programmes are nowhere else, in files with wrong ones.
REVIEWED = Path(__file__).resolve().parents[1] / "config" / "second_guide_reviewed.csv"
ITS_OWN, UNSURE = "its own", "unsure"
SERVERS = ("server_1", "server_2", "server_3")
HOUR, DAY = 3600, 24 * 3600
# The site asks for one download of a file a day, and the job has this clock.
DAYS_IN = ZoneInfo("America/Toronto")
# For so long the builds rely on what the job saw of EPGShare's hours. It runs once a day, sometimes hours late.
KNOWN_SECONDS = 36 * HOUR
# So many listings of a file must show the same programmes as another guide, at the same difference in time.
# Those that begin at the same hour need more to have another clock than most of the file.
PROVING_LISTINGS, DIFFERING_LISTINGS = 3, 5
# So many listings of a file may have their programmes elsewhere under another channel's name, for each under their own.
STRANGE_SHARE = 0.5
# A listing without a guide of its own channel is compared with so many of that name in other countries. Where this share
# of them shows another hour, it is the listing's if more than ``DIFFERING_LISTINGS`` of the file show that hour too.
COMPARED_ABROAD, AGREEING_ABROAD_SHARE = 16, 0.75
# This share of those with the same programmes must have them at the same difference.
# And this share of all must have the same programmes, unless so many do. The others can
# be another edition with the same name, or have translated titles.
CLOCK_SHARE, PROGRAMMES_SHARE, ENOUGH_LISTINGS = 0.9, 0.5, 10
# The site joins a file from several websites. Listings that begin at the same hour mostly
# come from the same one, so they are judged by themselves first. For them this share is
# enough when most of the file agrees. It is also enough for a file that names in other
# countries had to help: some of these have a feed with hours of its own.
MOSTLY_SHARE = 0.8
# A channel can take one of the first listings that its name points at.
CHOICES = 3
# So many listings that show the same as one of ours are looked at.
TWINS = 12
# When so many listings of a file, and this share of them, show another channel's
# programmes, the others are used only if EPGShare has the same under their name.
WRONG_LISTINGS, WRONG_SHARE = 5, 0.05
# A website that doesn't have tomorrow's programmes yet gives today's again, for any day. News, music and prayer
# channels have days that are alike, a quarter of India's listings and fewer elsewhere. So half of a file has to.
SAME_PROGRAMMES, SAME_DAYS_SHARE = 5, 0.5
MAX_LIST_BYTES, MAX_FILE_BYTES = 8 << 20, 256 << 20
# So many listings of a file that is not proven are printed.
SHOWN_LISTINGS = 4

# Countries and suffixes that EPGShare has no feed for.
COUNTRY_WORDS: Mapping[str, str] = {
    "pk": "pk pak pakistan pakistani", "mk": "mk mkd macedonia macedonian",
    "ge": "georgia georgian", "ee": "ee est estonia estonian", "tz": "tz tza tnz tanzania", "gh": "gh gha ghana",
    "ug": "ug uga uganda", "zm": "zambia", "zw": "zimbabwe", "mw": "malawi", "sn": "sn sen senegal",
    "ci": "ci civ ivory-coast cote-d-ivoire", "mg": "madagascar", "mu": "mauritius", "mz": "mozambique",
    "pr": "puerto-rico", "si": "si slo svn slovenia slovenija", "tw": "tw twn taiwan", "tt": "tt tto trinidad",
    "uz": "uz uzbekistan", "ve": "ve ven venezuela", "py": "py pry paraguay", "hn": "hn honduras",
    "gt": "gt guatemala", "bo": "bo bol bolivia", "cn": "cn chn china chinese", "me": "mne montenegro crna-gora",
    "md": "moldova", "re": "reunion", "by": "by blr belarus belarusian беларусь",
    "kz": "kz kaz kazakhstan kazakh казахстан", "kg": "kg kgz kyrgyzstan",
}
MARKET_ALIASES: Mapping[str, str] = dict.fromkeys(("eg", "qa", "ma", "ps"), "ae")
AREAS: Mapping[str, tuple[str, ...]] = {
    **dict.fromkeys(("latin", "latino", "lat", "latam"), ("hn", "gt", "bo", "py", "ve", "pr")),
    **dict.fromkeys(("caribbean", "carribean", "carribbean", "carib"), ("tt",)),
    **dict.fromkeys(("exyu", "ex yu", "balkan"), ("si", "mk", "me")),
    # French-speaking Africa gets one offer, Canal+'s; the site has its guide for the Ivory Coast and for Senegal.
    **dict.fromkeys(("afrique", "benin", "burkina", "burkina faso", "cameroon", "cameroun", "central african republic", "chad",
                     "congo", "dr congo", "gabon", "guinee", "mali", "niger", "tchad", "togo"), ("ci", "sn")),
    "dstv afrique": ("za", "ng", "ke"), "azam": ("tz", "ug"),
}
# Few or no other guides list these countries' channels. Each of these programmes is on at one hour: PTV's news at 9 PM,
# the royal news that all Thai channels show at 8 PM, and the news at 7 PM that China's stations take from the first channel.
FIXED_HOURS: Mapping[str, tuple[ZoneInfo, Mapping[str, int]]] = {
    "pakistan": (ZoneInfo("Asia/Karachi"), {"Good Morning Pakistan": 9, "Green Mornings": 9, "Newsroom 9": 21, "Khabarnama": 21}),
    "thailand": (ZoneInfo("Asia/Bangkok"), {"ข่าวในพระราชสำนัก": 20}),
    "china": (ZoneInfo("Asia/Shanghai"), dict.fromkeys(
        ("新闻联播", "转播中央", "转播央视新闻联播", "转中央台新闻联播", "中央新闻联播"), 19)),
}
# One channel's two names, mostly an old and a new one; its programmes are listed under both.
RENAMED = frozenset(frozenset(names.split()) for names in (
    "boomerang cartoonito", "motortrend discoveryturbo", "fox fx", "mavtv racer", "trece 13", "24horas tve24h",
    "moremax cinemaxhits", "maschic amcseries", "uniresat equtv", "vidoc redtop", "viva globoplaynovelas",
    "sony setasia", "gacfamily greatamericanfamily", "jtv jewelry", "tln telelatino", "republicbangla rbangla",
    "trece 13argentina", "stargold atnmovies", "cinepluspremier ocs", "adultswim cartoon",
    "longan tayninh", "soctrang cantho3", "tiengiang dongthap2"))  # Vietnam joined provinces in 2025
_PLACES = frozenset({"canada", "usa", "nordic", "east", "west", "pacific"})
_FEED_CODE = re.compile(r"^(?:plex\.tv\.|\[[^\]]*\]\.|[a-z]{2}:\.)|\([^)]*\)")  # "plex.tv.", "[GOLF].", "en:.", "(HD)"
_EDITION = re.compile(r"\(([a-z]{2})\)", re.I)  # "Paramount.Network.(pl).cz"
_NO_EDITION = frozenset({"en", "uk", "us", "hd", "sd", "bh"})  # the English one is the same everywhere, and "BH" is Bosnia's own
_CALL_SIGN = re.compile(
    r"(?:[KW][A-Z]{2,3}|[KW]\d\d[A-Z]{2})-(?:DT|LD|CD|TV|LP|CA|D)\d?|C[A-Z]{3,4}(?:-DT)?(?=\.ca2?$)"
    r"|^C(?:B[A-Z]{2,3}|[FHIJK][A-Z]{2})(?:-DT)?(?=\..*\.ca2?$)")  # Canada's may name the city: "CHLT.Sherbrooke.ca2"
_ALSO_NAMED = re.compile(r"\(([^()]{3,})\)")  # "Canal.37.de.República.Dominicana.(CDN).sv"
_LOST_LETTERS = re.compile(r"\?[^\W\d_]|[^\W\d_]\?\?|\ufffd")
_WRITTEN_DATE = re.compile(r"\b(\d\d?)[-./](\d\d?)[-./](20\d\d)\b")
_ALWAYS_THE_SAME = re.compile(r"24/7|24-7|\b24 ?7\b|event|ppv|#####|═|━|▬|☰|◉.*◉", re.I)  # "2M MAROC ◉" can be recorded
_LISTED = re.compile(rb"\bmerged/([a-z]+)\.xml\.txt")

Programme = tuple[int, int, str]
Row = tuple[str, str, str]  # a channel of a list: server, name, category


@dataclass(frozen=True)
class Channel:
    """A television channel of one server, and the real guide that viewers see now."""

    server_id: str
    name: str
    category: str
    programmes: tuple[Programme, ...] = ()

    @property
    def row(self) -> Row:
        return self.server_id, self.name, self.category


@dataclass(frozen=True)
class Listing:
    """One of the site's listings: the file it is in and its ID there."""

    country: str
    own_id: str


# --- What we have ------------------------------------------------------------

def read_channels(live_dir: Path) -> list[Channel]:
    """The television channels in the published guides. Those that have one from here can't prove this source's hours."""
    channels = []
    for server_id in SERVERS:
        def published(name: str) -> Any:
            return json.loads(gzip.decompress((live_dir / "EPG" / f"{server_id}_{name}.json.gz").read_bytes()))
        guide = published("epg")
        report = live_dir / "reports" / server_id / f"{server_id}_guide_link_health.csv"
        with report.open(encoding="utf-8", newline="") as handle:
            real = {row["stream_id"] for row in csv.DictReader(handle)
                    if row["guide_kind"] == "real" and not is_listing(row["epg_id"])}
        for stream_id, channel in published("metadata")["streamMetadata"].items():
            name, category = channel["channelName"], channel["providerCategory"] or ""
            if channel.get("channelRole") == "linear" and not _ALWAYS_THE_SAME.search(f"{name} {category}"):
                channels.append(Channel(server_id, name, category, tuple(
                    (start, stop, title or "") for start, stop, title, *_
                    in guide["programmes"].get(guide["streamToEpg"].get(stream_id), ())) if stream_id in real else ()))
    return channels


# --- What the site has -------------------------------------------------------

class Site:
    """The site's files, each asked for once and then kept."""

    def __init__(self, directory: Path):
        self.directory, self.session = directory, requests.Session()
        self.changed: dict[str, list[str]] = {}  # which files the site changed when

    def fetched_at(self) -> int | None:
        """When the files in the directory came from the site."""
        try:
            return int((self.directory / "fetched-at.txt").read_text())
        except (OSError, ValueError):
            return None

    def get(self, path: str, limit: int) -> bytes:
        kept = self.directory / path.strip("/").replace("/", "_")
        if not kept.is_file():
            if self.fetched_at() is None:
                self.directory.mkdir(parents=True, exist_ok=True)
                (self.directory / "fetched-at.txt").write_text(str(int(time.time())))
            kept.write_bytes(self._ask(path, limit))
        return kept.read_bytes()

    def _ask(self, path: str, limit: int) -> bytes:
        """Never follows a redirect, and gives up after a second try."""
        for attempt in range(2):
            try:
                with self.session.get(SITE + path, headers={"User-Agent": "guide-builder/1.0"}, timeout=(10, 90),
                                      stream=True, allow_redirects=False) as answer:
                    if answer.status_code == 200:
                        self.changed.setdefault(answer.headers.get("Last-Modified", "")[:22], []).append(path)
                        content = bytearray()
                        for part in answer.iter_content(1 << 20):
                            content += part
                            if len(content) > limit:
                                raise ValueError("The site's file is too long.")
                        return bytes(content)
                    problem = f"status {answer.status_code}"
            except requests.RequestException as error:
                problem = type(error).__name__
            if not attempt:
                time.sleep(5)
        raise OSError(f"The site did not send a file ({problem}).")


def opened(content: bytes) -> BinaryIO:
    """A packed file. A server that says so in its answer has it unpacked on the way."""
    stream = io.BytesIO(content)
    return gzip.GzipFile(fileobj=stream) if content[:2] == b"\x1f\x8b" else stream


def read_names(text: bytes, country: str) -> dict[str, Listing]:
    """``ARYDigital.pk;ARY Digital.pk`` as {"ARY.Digital.pk": its listing}: written like EPGShare's IDs."""
    found: dict[str, Listing] = {}
    for line in text.decode("utf-8", "replace").splitlines():
        own_id, _, written = line.strip().partition(";")
        name, _, ending = written.rpartition(".")
        if own_id and name.strip():
            found.setdefault(".".join(name.split()) + "." + ending.strip().casefold(), Listing(country, own_id))
    return found


@lru_cache(maxsize=None)
def moment(value: bytes) -> int | None:
    """Seconds since 1970 for ``20261225180000 +0000``."""
    return parse_xmltv_time(value.decode("ascii", "replace"))


def read_listings(stream: BinaryIO, wanted: Iterable[str]) -> dict[str, list[tuple[int, int, str, bytes]]]:
    """(start, stop, title, what stands inside the element) of these IDs' programmes."""
    names = {html.escape(own_id, quote=quote).encode(): own_id for own_id in wanted for quote in (False, True)}
    found: dict[str, list[tuple[int, int, str, bytes]]] = defaultdict(list)
    for channel, start, element in same_programmes.Source(stream).programmes():
        own_id = names.get(channel)
        if own_id is None:
            continue
        opening = element.find(b">") + 1
        starts, stops = moment(start), moment(same_programmes._attribute(element[:opening], b' stop="'))
        inside = element[opening:-len(b"</programme>")]
        title = same_programmes._TITLE.search(inside)
        if starts is not None and stops is not None and starts < stops <= starts + DAY:
            found[own_id].append((starts, stops, same_programmes._text(title[1]) if title else "", inside))
    return {own_id: sorted(set(programmes)) for own_id, programmes in found.items()}


def telling_days(now: int) -> tuple[int, int]:
    """From yesterday until the day after tomorrow: when a programme has to start to count."""
    return now - 3 * DAY // 2, now + 2 * DAY


def read_hours(source: same_programmes.Source, wanted: Iterable[str], now: int) -> dict[str, list[Programme]]:
    """(start, stop, title) of these IDs' programmes in the ``telling_days``."""
    first, last = telling_days(now)
    names = {html.escape(epg_id, quote=quote).encode(): epg_id for epg_id in wanted for quote in (False, True)}
    found: dict[str, list[Programme]] = defaultdict(list)
    for channel, start, element in source.programmes():
        if (epg_id := names.get(channel)) is None or (starts := moment(start)) is None:
            continue
        if first <= starts <= last and (stops := moment(same_programmes._attribute(element, b' stop="'))):
            title = same_programmes._TITLE.search(element)
            found[epg_id].append((starts, stops, same_programmes._text(title[1]) if title else ""))
    return {epg_id: sorted(set(rows)) for epg_id, rows in found.items()}


# --- Whether a file is right --------------------------------------------------

def share_hours(own: Sequence[Sequence[Any]], other: Sequence[Sequence[Any]]) -> bool:
    """Whether enough of a listing's programmes begin while the other guide runs. Where one ends before the other begins,
    its last evening seems to fit 13 hours later, because India's serials are repeated in the morning."""
    return sum(other[0][0] <= start < other[-1][1] for start, *_ in own) >= guide_lengthening.SAME_CLOCK_PROGRAMMES


def clock_errors(own: Sequence[Programme], others: Sequence[Sequence[Programme]]) -> tuple[int, ...]:
    """Seconds to add to a listing so that it fits the other guides of the channel, by what most of them say.

    There are none where the programmes differ, and several, the best first, where these guides can't tell.
    """
    said = [hours for other in others if (hours := guide_lengthening.hours_that_fit(own, other))]
    if not said:
        return (0,) if any(guide_lengthening.same_broadcast(own, other)
                           and not guide_lengthening.fits_at_other_hours(own, other) for other in others) else ()
    votes = Counter(seconds for hours in said for seconds in hours)
    return tuple(seconds for seconds, count in votes.items() if count == max(votes.values()))


def moved(programmes: Iterable[Sequence[Any]], seconds: int) -> list[tuple[Any, ...]]:
    return [(start + seconds, stop + seconds, *rest) for start, stop, *rest in programmes]


def most_common(errors: Counter[int]) -> tuple[int, int]:
    """The clock error that most have, the smallest of them, and how many that are."""
    return max(errors.items(), key=lambda item: (item[1], -abs(item[0])), default=(0, 0))


def fixed_hours(country: str, listings: Mapping[str, Sequence[Sequence[Any]]]) -> int | None:
    """Seconds to add to a country's file so that the programmes in ``FIXED_HOURS`` are on at their hour, on two channels
    or more.

    A repeat at another hour is no fault: PTV Global shows the news of 9 PM again at 3 AM.
    """
    if country not in FIXED_HOURS:
        return None
    zone, hours = FIXED_HOURS[country]
    hours = {same_programmes._plain(name): hour for name, hour in hours.items()}
    errors: dict[str, set[int]] = {}
    for epg_id, programmes in listings.items():
        for start, _, title, *_ in programmes:
            plain = same_programmes._plain(title)
            for hour in {hour for name, hour in hours.items() if plain.startswith(name)}:
                shown = datetime.fromtimestamp(start, zone)
                late = (shown.hour - hour) * HOUR + shown.minute * 60
                near = round(late / guide_lengthening.HALF_HOUR) * guide_lengthening.HALF_HOUR
                errors.setdefault(epg_id, set()).update(
                    (-near,) if abs(late - near) <= guide_lengthening.ROUNDING_SECONDS else ())
    seconds, right = most_common(Counter(error for found in errors.values() for error in found))
    return seconds if right > 1 and right >= MOSTLY_SHARE * len(errors) else None


# --- Whose programmes they are --------------------------------------------------

@lru_cache(maxsize=None)
def name_in(epg_id: str) -> provider_guide_owner.Identity:
    """The name in an ID. A station's call sign says nothing about whose programmes it shows, so it is no name."""
    text = _FEED_CODE.sub("", epg_id)
    name, _, feed = text.rpartition(".")
    if feed == "us_locals1" or _CALL_SIGN.search(text):
        return provider_guide_owner.Identity(())
    found = provider_guide_owner.identity(" ".join(
        re.sub(r"(?<=[A-Z\d])HD$", "", word) for word in re.split(r"[._\s]+", name)))
    return provider_guide_owner.Identity(
        tuple(word for word in found.words if word not in _PLACES) or found.words, found.glued)


def unrelated(first: str, second: str) -> bool:
    """Whether two IDs surely name different channels."""
    one, two = name_in(first), name_in(second)
    return (provider_guide_owner.related(one, two) is False and frozenset({one.squeezed, two.squeezed}) not in RENAMED
            and not any(provider_guide_owner.identity(mark).words == one.words for mark in _ALSO_NAMED.findall(second)))


def feed_of(epg_id: str) -> str:
    """"ae", or "en:" for "en:.Abu.Dhabi.TV.ae", which comes from another website."""
    return epg_id[:3] if epg_id[2:4] == ":." else epg_id.rpartition(".")[2]


def confirmed(epg_id: str, twins: Iterable[str], lending: Container[str] = ()) -> bool:
    """Whether EPGShare has a listing's programmes under a name of this channel, in a feed that doesn't lend."""
    own = name_in(epg_id)
    return bool(own.words) and any(
        (name := name_in(other)).words and "".join(name.words).isascii() and feed_of(other) not in lending
        and provider_guide_owner.related(own, name) for other in twins)


def another_edition(epg_id: str, twins: Iterable[str]) -> str:
    """The listing that the country's own list has for another country: "Paramount.Network.(pl).cz" for Czechia's."""
    country = feed_of(epg_id)
    marks = {other: mark[1].casefold() if (mark := _EDITION.search(other)) else country
             for other in twins if feed_of(other).rstrip("2") == country}
    return "" if {country, *_NO_EDITION} & set(marks.values()) else next(iter(marks), "")


def read_reviewed(path: Path = REVIEWED) -> dict[str, str]:
    """{listing: what somebody saw in it}: ``ITS_OWN`` programmes, those of a channel named there, or ``UNSURE``."""
    with path.open(encoding="utf-8", newline="") as table:
        return {row["listing"]: row["shows"] for row in csv.DictReader(table)}


def wrong_listings(
    countries: Mapping[str, str], twins: Mapping[str, Sequence[str]], reviewed: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """The listings that show another channel's programmes, with that channel; "?" for one that is only doubtful.

    ``countries`` names the file of each listing of the site, ``twins`` holds
    EPGShare's listings with the same programmes. If one of them has a name of
    this channel, the others are a simulcast, a new name or a mistake there.
    That doesn't count for a feed that lends, one in which many channels have
    an unrelated channel's programmes. ``reviewed`` (``read_reviewed``) settles
    what is only doubtful, and what no other listing shows to be wrong.
    """
    reviewed = reviewed or {}
    listed, strange = Counter(), Counter()
    for epg_id in countries:
        for other in twins.get(epg_id, ()):
            listed[feed_of(other)] += 1
            strange[feed_of(other)] += unrelated(epg_id, other)
    lending = {feed for feed, count in strange.items() if count >= max(
        borrowed_listings.BORROWING_LISTINGS, borrowed_listings.BORROWING_SHARE * listed[feed])}

    doubted = [epg_id for epg_id in countries if not confirmed(epg_id, twins.get(epg_id, ()), lending)]
    wrong = {epg_id: owner for epg_id in doubted
             if (owner := next((other for other in twins.get(epg_id, ()) if unrelated(epg_id, other)), ""))}
    wrong |= {epg_id: owner for epg_id in countries if (owner := another_edition(epg_id, twins.get(epg_id, ())))}
    wrong |= {epg_id: reviewed[epg_id] for epg_id in countries
              if epg_id not in wrong and reviewed.get(epg_id, UNSURE) not in {ITS_OWN, UNSURE}}
    listed, found = Counter(countries.values()), Counter(countries[epg_id] for epg_id in wrong)
    return {epg_id: "?" for epg_id in doubted if reviewed.get(epg_id) != ITS_OWN
            and found[countries[epg_id]] >= max(WRONG_LISTINGS, WRONG_SHARE * listed[countries[epg_id]])} | wrong


@dataclass(frozen=True)
class Shared:
    """What EPGShare shows from yesterday until the day after tomorrow, at the right hours."""

    programmes: dict[str, list[tuple[Any, ...]]]
    hours: dict[str, int]              # {ID: seconds by which EPGShare's own times must be moved}
    errors: dict[str, dict[str, Any]]  # the same by listing, for the builds


def at_right_hours(
    programmes: Mapping[str, Sequence[Programme]], pictures: Mapping[str, str], shared_ids: Sequence[str],
    catalog: provider_list_profile.GuideCatalog,
) -> Shared:
    """EPGShare's ``programmes`` moved to the right hours. ``pictures`` has the address of a picture of each listing.

    ``listing_clocks`` says how: first the listings that were wrong before, then any other, and then single channels.
    """
    names = {epg_id: "".join(catalog.ids[epg_id][1]) for epg_id in shared_ids if epg_id in catalog.ids}
    listings = {epg_id: listing_clocks.listing_of(epg_id, pictures.get(epg_id, "")) for epg_id in shared_ids}
    titles = {epg_id: listing_clocks.telling_titles((start, title) for start, _, title in rows)
              for epg_id, rows in programmes.items()}
    hours: Counter[str] = Counter()
    errors: dict[str, dict[str, Any]] = {}

    def move(name: str, epg_ids: Iterable[str], seconds: int, confirming: int, compared: int, **more: Any) -> None:
        for epg_id in epg_ids:
            hours[epg_id] += seconds
            titles[epg_id] = {title: tuple(start + seconds for start in starts)
                              for title, starts in titles.get(epg_id, {}).items()}
        errors[name] = {"seconds": seconds + errors.get(name, {}).get("seconds", 0),
                        "confirming": confirming, "compared": compared, **more}

    known = listing_clocks.clock_errors({epg_id: pictures.get(epg_id, "") for epg_id in shared_ids},
                                        catalog.same_name, lambda epg_id: programmes.get(epg_id, ()))
    for name, (seconds, epg_ids, counts) in known.items():
        if seconds:
            move(name, epg_ids, seconds, counts["confirmingChannels"], counts["comparedChannels"])
    for name, error in listing_clocks.wrong_hours(titles, names, listings).items():
        move(name, error.channels, error.seconds, error.confirming, error.compared, right=list(error.right))
    along = {epg_id: seconds for epg_id, seconds in hours.items() if seconds}
    for epg_id, error in listing_clocks.wrong_channels(titles, names, listings, along).items():
        hours[epg_id] = error.seconds
        if error.seconds:
            errors[listing_clocks.channel_name(epg_id, pictures.get(epg_id, ""))] = {
                "seconds": error.seconds, "confirming": error.confirming, "compared": error.compared}
        else:
            errors[listings[epg_id]].setdefault("right", []).append(epg_id)
    return Shared({epg_id: moved(rows, hours[epg_id]) for epg_id, rows in programmes.items()}, hours, errors)


def twins(
    guides: Mapping[str, Sequence[Sequence[Any]]], stream: BinaryIO, hours: Mapping[str, int] | None = None,
) -> dict[str, tuple[str, ...]]:
    """The listings in EPGShare's file that show the same as each of these guides, all the time.

    ``hours`` says which of them stand at another hour there, see ``Shared``.
    """
    hours = hours or {}
    errors: dict[str, set[int]] = defaultdict(set)
    for epg_id, seconds in hours.items():
        errors[epg_id.rpartition(".")[2].rstrip("2")].add(seconds)
    asked = {(own, seconds): moved(programmes, -seconds) for own, programmes in guides.items()
             for seconds in {0, *errors[own.rpartition(".")[2]]}}
    found, text = same_programmes.find(asked, stream, parse_xmltv_time, most=TWINS)
    listed = read_listings(io.BytesIO(text), {epg_id for ids in found.values() for epg_id in ids})
    result: dict[str, tuple[str, ...]] = defaultdict(tuple)
    for (own, seconds), ids in found.items():
        result[own] += tuple(epg_id for epg_id in ids if hours.get(epg_id, 0) == seconds
                             and guide_lengthening.repeats(asked[own, seconds], listed.get(epg_id, ())))
    return dict(result)


# --- The day's work -----------------------------------------------------------

def is_old(programmes: Iterable[Sequence[Any]]) -> bool:
    """Whether a listing was written for other days: "Game On Hai (21-11-2025)" on 26 December 2026."""
    ages = []
    for start, _, title, *_ in programmes:
        for day, month, year in _WRITTEN_DATE.findall(title):
            try:
                ages.append(abs(start - datetime(int(year), int(month), int(day), tzinfo=timezone.utc).timestamp()))
            except ValueError:  # no such day
                continue
    return len(ages) > 1 and min(ages) > 30 * DAY


def one_day_again(programmes: Sequence[Sequence[Any]]) -> bool | None:
    """Whether a listing has the same programmes at the same time every day, None when it is too short to tell."""
    printed = {(start, title) for start, _, title, *_ in programmes}
    last = max((start for start, _ in printed), default=0)
    again = [(start + DAY, title) in printed for start, title in printed if start + DAY <= last]
    return sum(again) >= 0.95 * len(again) if len(again) >= SAME_PROGRAMMES else None


def copied_days(listings: Mapping[str, Sequence[Sequence[Any]]]) -> frozenset[str]:
    """The listings of a file that print one day again and again, when that is no habit of these channels but a fault
    of the file: 84 of Qatar's 143 had the programmes of the day before, beIN's films among them."""
    days = {epg_id: one_day_again(programmes) for epg_id, programmes in listings.items() if can_compare(programmes)}
    again = frozenset(epg_id for epg_id, same in days.items() if same)
    told = sum(same is not None for same in days.values())
    return again if len(again) >= max(WRONG_LISTINGS, SAME_DAYS_SHARE * told) else frozenset()


def tells_something(programmes: Iterable[Sequence[Any]], now: int) -> bool:
    """Whether a listing shows more than one thing: not "No EVENT Today", or "RTV 21 21:00 25-12-2026", all day."""
    return len({"".join(filter(str.isalpha, title)).casefold() for _, stop, title, *_ in programmes if stop > now} - {""}) > 1


def lost_its_letters(programmes: Iterable[Sequence[Any]]) -> bool:
    """Whether nobody can read a listing: "吏?援ъ??" was Korean before the site read it as something else."""
    titles = {title for _, _, title, *_ in programmes}
    lost = sum(bool(_LOST_LETTERS.search(title)) for title in titles)
    return lost > 2 and 3 * lost >= len(titles)


def can_compare(programmes: Sequence[Sequence[Any]]) -> bool:
    """Whether a guide says enough to judge another by it: India's channels often only repeat their own name."""
    return len(programmes) >= 4 and tells_something(programmes, 0)


def with_its_countries() -> AbstractContextManager[None]:
    """Everything that reads names for this source's listings stands in one of these."""
    return provider_list_profile.more_countries(COUNTRY_WORDS, aliases=MARKET_ALIASES, areas=AREAS)


def named_listings(
    rows: Iterable[Row], asking: Iterable[Row], listings: Container[str], catalog: provider_list_profile.GuideCatalog,
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> dict[Row, tuple[str, ...]]:
    """The site's listings that each asking channel's name points at, best first.

    ``rows`` are all channels of a server, because a list teaches how it writes its names. ``names`` are
    what else a channel is called (``register_names``); those come last: Norway's Viasport 1 is V Sport 1.
    """
    profiles = provider_list_profile.profiles_by_server(rows, catalog)
    stations = listed_stations.ListedStations.of(listings)

    def named(row: Row) -> tuple[str, ...]:
        server_id, name, category = row
        profile = profiles[server_id]
        reading = profile.read(name, category)
        # "(MX) ABC Channel 9 Tucson (Nogales)" and "Carib MY 33 (WBFS) Miami" are American too.
        if (reading.markets and provider_list_profile.AMERICAS.issuperset(reading.markets) and not reading.no_guide
                and (own := stations.named(name))):
            return own
        # "LAT - TVC" in "|AM| HONDURAS" is not Colombia's TVC, although only Colombia lists one.
        country = {*reading.preferred, *reading.home} if reading.preferred else {
            *reading.markets} if profile.known_in_its_area(reading, names) else None  # "Carib LOVE TV": not America's LOVE

        def first(epg_ids: Iterable[str]) -> list[str]:
            return [epg_id for epg_id in epg_ids if epg_id in listings and (
                country is None or provider_list_profile.guide_market(epg_id) in country)][:CHOICES]

        other = () if names is provider_list_profile.NO_NAMES else profile.renamed(reading, names)
        return tuple(dict.fromkeys((*first(profile.candidates(reading)), *first(other))))

    asking = list(asking)
    return {row: found for row, found in zip(asking, for_each(named, asking)) if found}


def behind_empty_ones(
    rows: Iterable[Row], asking: Iterable[Row], named: Mapping[Row, Sequence[str]], listings: Mapping[str, bool],
    shared_ids: Iterable[str], catalog: provider_list_profile.GuideCatalog,
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> dict[Row, tuple[str, ...]]:
    """What ``named_listings`` leaves out: the same name in another spelling, where the listings it found are all empty."""
    profiles = provider_list_profile.profiles_by_server(rows, catalog)

    def empty_ones(row: Row) -> tuple[str, ...]:
        profile = profiles[row[0]]
        reading = profile.read(*row[1:])
        if reading.preferred or any(listings[epg_id] for epg_id in named.get(row, ())):
            return ()
        epg_ids = tuple(dict.fromkeys((*profile.candidates(reading), *profile.renamed(reading, names))))
        return () if any(map(listings.get, epg_ids)) else epg_ids

    asking = list(asking)
    found = provider_list_profile.behind_empty_ones(
        {row: (profiles[row[0]], profiles[row[0]].read(*row[1:]), epg_ids)
         for row, epg_ids in zip(asking, for_each(empty_ones, asking)) if epg_ids},
        dict.fromkeys((*shared_ids, *listings)), names)
    return {row: own for row, epg_ids in found.items()  # what only EPGShare has, the build found before
            if (own := tuple(epg_id for epg_id in epg_ids if epg_id in listings))}


def listed_in_the_area(
    rows: Iterable[Row], asking: Iterable[Row], listings: Mapping[str, bool], shared_ids: Container[str],
    catalog: provider_list_profile.GuideCatalog, names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> dict[Row, tuple[tuple[str, ...], ...]]:
    """Each country's listings of an asking channel's name, where several countries of its area have it.

    "Carib TCM" stands in Jamaica's file and in Trinidad's. The programmes tell whether that is one channel.
    ``names`` see ``named_listings``. The IDs are those of our guide (``listing_id``), EPGShare's first.
    """
    profiles = provider_list_profile.profiles_by_server(rows, catalog)

    def listed(row: Row) -> tuple[tuple[str, ...], ...]:
        server_id, name, category = row
        reading = profiles[server_id].read(name, category)
        if reading.preferred:  # "LAT - TVN" in "|AM| PANAMA" isn't Chile's, which two other countries get
            return ()
        by_country = (([epg_id for epg_id in ids if epg_id in shared_ids][:CHOICES],
                       [listing_id(epg_id) for epg_id in ids if listings.get(epg_id)][:CHOICES])
                      for ids in profiles[server_id].alike(reading, names))
        return tuple((*shared, *own) for shared, own in by_country if shared or own)

    asking = list(asking)
    return {row: found for row, found in zip(asking, for_each(listed, asking)) if found}


def read_catalog(listings: Iterable[str], shared_ids: Iterable[str]) -> provider_list_profile.GuideCatalog:
    return provider_list_profile.GuideCatalog.from_ids(dict.fromkeys((*shared_ids, *listings)))


@dataclass
class Known:
    """What we know of the channels in a country's file, by the file's listings."""

    same: dict[str, tuple[str, ...]] = field(default_factory=dict)       # EPGShare's IDs of the channel
    elsewhere: dict[str, tuple[str, ...]] = field(default_factory=dict)  # those of its name in other countries, without one
    seen: dict[str, Channel] = field(default_factory=dict)               # a channel of ours with its guide

    @property
    def shared_ids(self) -> set[str]:
        return {epg_id for ids in (*self.same.values(), *self.elsewhere.values()) for epg_id in ids}


def known_channels(
    listings: Mapping[str, Listing], channels: Sequence[Channel],
    catalog: provider_list_profile.GuideCatalog, shared_ids: Iterable[str],
) -> dict[str, Known]:
    """What each country's file can be compared with."""
    shared = frozenset(shared_ids)
    known: dict[str, Known] = defaultdict(Known)
    rows = [channel.row for channel in channels]
    named = named_listings(rows, dict.fromkeys(rows), listings, catalog)
    for channel in channels:
        if can_compare(channel.programmes) and (epg_ids := named.get(channel.row)):
            known[listings[epg_ids[0]].country].seen.setdefault(epg_ids[0], channel)
    for epg_id, listing in listings.items():
        ids = {epg_id, *catalog.same_name(epg_id)} & shared
        parsed = provider_list_profile.parse_guide_id(epg_id)
        if not ids and parsed and worldwide_channels.find("".join(parsed[1]), (parsed[0],)):
            ids = {*catalog.worldwide(parsed[1], (parsed[0],))} & shared
        if ids:
            known[listing.country].same[epg_id] = tuple(sorted(ids)[:4])
        elif ids := catalog.same_name_anywhere(epg_id) & shared:
            known[listing.country].elsewhere[epg_id] = tuple(sorted(ids)[:COMPARED_ABROAD])
    return known


class Clocks:
    """Which clock each listing of a country's file has, by what we know of its channels."""

    def __init__(self, listings: Mapping[str, Sequence[Sequence[Any]]], known: Known,
                 shared: Mapping[str, Sequence[Sequence[Any]]]) -> None:
        self._listings = listings
        self._own: dict[str, tuple[int, ...]] = {}  # the ``clock_errors`` against other guides of the channel itself
        # Those against its name in other countries. That may be another channel, so there only the same programmes count.
        self._abroad: dict[str, Counter[int]] = {}
        self._together: dict[int, list[str]] = defaultdict(list)
        self._groups: dict[int, int | None] = {}
        for epg_id, programmes in listings.items():
            if not can_compare(programmes):
                continue
            self._together[self._begins(epg_id)].append(epg_id)
            same, elsewhere = ({other: shared[other] for other in ids.get(epg_id, ())
                                if can_compare(shared.get(other, ())) and share_hours(programmes, shared[other])}
                               for ids in (known.same, known.elsewhere))
            if epg_id in known.seen and share_hours(programmes, seen := known.seen[epg_id].programmes):
                same[""] = seen
            if same:
                self._own[epg_id] = clock_errors(programmes, [*same.values()])
            if said := Counter(errors[0] for rows in elsewhere.values() if len(errors := clock_errors(programmes, (rows,))) == 1):
                self._abroad[epg_id] = said
        self._shown = self._votes(listings, abroad=True)
        votes, least = self._votes(listings), CLOCK_SHARE
        if votes.total() < ENOUGH_LISTINGS:
            votes, least = self._shown, MOSTLY_SHARE
        seconds, right = most_common(votes)
        differ = sum(not errors for errors in self._own.values())
        self._mostly = seconds if right >= max(PROVING_LISTINGS, MOSTLY_SHARE * votes.total()) else None
        self.of_file = self._mostly if right >= least * votes.total() and right >= min(
            ENOUGH_LISTINGS, PROGRAMMES_SHARE * (votes.total() + differ)) else None
        self.counts = {"compared": votes.total() + differ, "same": right, "otherClock": votes.total() - right, "other": differ}

    def _begins(self, epg_id: str) -> int:
        return self._listings[epg_id][0][0] // HOUR

    def _vote(self, epg_id: str, abroad: bool) -> int | None:
        """The one error that a listing shows, by its name in other countries only if asked for."""
        if len(errors := self._own.get(epg_id, ())) == 1:
            return errors[0]
        return most_common(self._abroad[epg_id])[0] if abroad and epg_id in self._abroad else None

    def _votes(self, epg_ids: Iterable[str], *, abroad: bool = False) -> Counter[int]:
        return Counter(seconds for epg_id in epg_ids if (seconds := self._vote(epg_id, abroad)) is not None)

    def _proven(self, epg_ids: Sequence[str], *, abroad: bool = False) -> int | None:
        """The clock that these listings agree on. Another one than most of the file has needs more to speak for it:
        three channels of one broadcaster can be an hour off together, and say nothing of the others."""
        votes = self._votes(epg_ids, abroad=abroad)
        seconds, count = most_common(votes)
        if count < max(PROVING_LISTINGS, (MOSTLY_SHARE if seconds == self._mostly else CLOCK_SHARE) * votes.total()):
            return None
        broadcasters = {re.split(r"\W+", epg_id.casefold())[0] for epg_id in epg_ids if self._vote(epg_id, abroad) == seconds}
        return seconds if self._mostly in (None, seconds) or count >= DIFFERING_LISTINGS or (
            len(broadcasters) >= PROVING_LISTINGS) else None

    def _of_group(self, epg_id: str) -> int | None:
        """The clock of the listings that begin at the same hour. They take the file's while they are too few to tell,
        but not when what there is speaks against it."""
        begins = self._begins(epg_id)
        if begins not in self._groups:
            members = self._together[begins]
            votes = self._votes(members, abroad=True)
            clock = self._proven(members)
            if clock is None:
                clock = self._proven(members, abroad=True)
            if clock is None and votes.total() < PROVING_LISTINGS and (
                    self.of_file in votes or not votes and sum(member in self._own for member in members) < PROVING_LISTINGS):
                clock = self.of_file
            self._groups[begins] = clock
        return self._groups[begins]

    def of(self, epg_id: str) -> int | None:
        """Seconds to add to a listing's programmes, None while that is not proven."""
        errors = self._own.get(epg_id, ())
        if len(errors) == 1:
            return errors[0]
        said = self._abroad.get(epg_id, Counter())
        seconds, count = most_common(said)
        # The same programmes at the same minute elsewhere are no coincidence. Another hour can be a feed of its own:
        # Mediaset Italia is 12 hours later in Australia. It is an error if several listings of the file have it as well.
        if count and (not seconds or count >= AGREEING_ABROAD_SHARE * said.total() and self._shown[seconds] > DIFFERING_LISTINGS):
            return seconds
        clock = self._of_group(epg_id)
        if errors:  # its guides fit at several hours
            return clock if clock in errors else errors[0]
        return clock if clock in said or said.total() < 2 else None


class Proven:
    """The listings of the files with a proven clock. They can prove another file, of which nobody else knows anything."""

    def __init__(self, listings: Mapping[str, Sequence[Sequence[Any]]]) -> None:
        self.listings = listings
        self._titles = {epg_id: self._told(programmes) for epg_id, programmes in listings.items()}

    @staticmethod
    def _told(programmes: Iterable[Sequence[Any]]) -> dict[str, tuple[int, ...]]:
        return listing_clocks.telling_titles((start, title) for start, _, title, *_ in programmes)

    def same_as(self, listings: Mapping[str, Sequence[Sequence[Any]]]) -> dict[str, tuple[str, ...]]:
        """Those that show a listing's programmes, at whatever hour, and have a name of its channel:
        "OSN.TV.Crime.eg" is "OSNtv.Crime.English.sa".

        Nothing if too many stand there under another channel's name. Then the file's own names can't be trusted:
        on 1 January 2027 Qatar's "HGTV" had a children's programmes, and its "TLC" had HGTV's.
        """
        titles = {epg_id: self._told(programmes) for epg_id, programmes in listings.items()}
        shown_by: dict[str, list[str]] = defaultdict(list)
        for epg_id, shown in titles.items():
            for title in shown:
                shown_by[title].append(epg_id)
        found: dict[str, list[str]] = defaultdict(list)
        strange: set[str] = set()
        for other, theirs in self._titles.items():
            shared = Counter(epg_id for title in theirs.keys() & shown_by.keys() for epg_id in shown_by[title])
            for epg_id, count in shared.items():
                if count >= listing_clocks.SHARED_TITLES and listing_clocks.differences(titles[epg_id], theirs):
                    if provider_guide_owner.related(name_in(epg_id), name_in(other)):
                        found[epg_id].append(other)
                    else:
                        strange.add(epg_id)
        return {} if len(strange - found.keys()) > STRANGE_SHARE * len(found) else {
            epg_id: tuple(others) for epg_id, others in found.items()}


def right_listings(
    found: Mapping[str, Sequence[Sequence[Any]]], country: str, known: Known,
    shared: Mapping[str, Sequence[Sequence[Any]]], now: int, proven: Proven | None = None,
) -> tuple[dict[str, list[tuple[Any, ...]]], dict[str, Any]]:
    """The listings ``found`` in a country's file whose clock is proven, on the right one, and what was counted.

    ``proven`` is for a file that nothing else proves.
    """
    clocks = Clocks(found, known, shared)
    if clocks.of_file is None and clocks.counts["same"] < PROVING_LISTINGS:
        clocks.of_file = fixed_hours(country, found)
    seconds = {epg_id: clocks.of(epg_id) for epg_id in found}
    if proven and clocks.of_file is None and (same := proven.same_as(found)):
        by_others = Clocks(found, Known(same=same), proven.listings)
        if by_others.of_file is not None:
            clocks = by_others
            seconds = {epg_id: clocks.of(epg_id) if clock is None else clock for epg_id, clock in seconds.items()}
    for epg_id in [epg_id for epg_id in found if seconds[epg_id] is None][:SHOWN_LISTINGS]:  # for a look by hand
        print("  not proven:", epg_id, " | ".join(
            f"{time.strftime('%a %H:%M', time.gmtime(start))} {title[:40]}" for start, _, title, _ in found[epg_id][:12]))
    right = {epg_id: programmes for epg_id, clock in seconds.items() if clock is not None
             and tells_something(programmes := moved(found[epg_id], clock), now) and not is_old(programmes)
             and not lost_its_letters(programmes)}
    return right, {**clocks.counts, "movedSeconds": clocks.of_file, "clocks": dict(Counter(
        str(seconds[epg_id]) for epg_id in right).most_common())}


def read_site(get: Callable[[str, int], bytes]) -> dict[str, Listing]:
    """Every listing that the site names."""
    countries = sorted({name.decode() for name in _LISTED.findall(get("/app/guides.php", MAX_LIST_BYTES))})
    if not countries:
        raise ValueError("The site's page lists no files.")
    listings: dict[str, Listing] = {}
    for country in countries:
        try:
            names = read_names(get(f"/merged/{country}.xml.txt", MAX_LIST_BYTES), country)
        except (OSError, ValueError) as error:  # the others can still be used
            print(f"{country}: {error}", flush=True)
            continue
        for epg_id, listing in names.items():
            listings.setdefault(epg_id, listing)
    print(f"{len(listings):,} listings in {len(countries)} countries", flush=True)
    return listings


def build(
    channels: Sequence[Channel], shared_ids: Sequence[str], source: Callable[[], BinaryIO],
    get: Callable[[str, int], bytes], now: int,
) -> tuple[dict[str, Any], bytes]:
    """``channels.json`` and the text of ``listings.xml``. ``source`` opens EPGShare's file, ``get`` reads the site.

    The guides of our own ``channels`` only help to prove hours: some come from their provider, and no other has them.
    """
    listings = read_site(get)
    catalog = read_catalog(listings, shared_ids)
    with source() as stream:
        file = same_programmes.Source(stream)
        programmes = read_hours(file, shared_ids, now)  # comes before the pictures
        shared = at_right_hours(programmes, file.pictures(), shared_ids, catalog)
    known = known_channels(listings, channels, catalog, [  # where a listing has ended, its name in other countries tells
        epg_id for epg_id in shared_ids if can_compare(rows := shared.programmes.get(epg_id, ())) and rows[-1][1] > now])
    print("EPGShare's listings at a wrong hour: " + json.dumps(shared.errors), flush=True)

    in_file: dict[str, dict[str, Listing]] = defaultdict(dict)
    for epg_id, listing in listings.items():
        in_file[listing.country][epg_id] = listing
    files: dict[str, Any] = {}
    right: dict[str, list[tuple[Any, ...]]] = {}

    def judge(country: str, found: Mapping[str, Sequence[Sequence[Any]]], about: Mapping[str, Any],
              proven: Proven | None = None) -> None:
        its, counts = right_listings(found, country, known[country], shared.programmes, now, proven)
        right.update(its)
        files[country] = {**counts, **about, "listings": len(its)}
        print(country, json.dumps(files[country]), flush=True)

    unproven: dict[str, tuple[Mapping[str, Sequence[Sequence[Any]]], Mapping[str, Any]]] = {}
    for country, named in in_file.items():
        try:
            content = get(f"/files/{country}.xml.gz", MAX_FILE_BYTES)
            with opened(content) as stream:
                raw = read_listings(stream, {listing.own_id for listing in named.values()})
            found = {epg_id: rows for epg_id, listing in sorted(named.items()) if (rows := raw.get(listing.own_id))}
            if copied := copied_days(found):  # they prove no hours either
                print(f"  one day again and again: {len(copied)} of {len(found)} listings, like {min(copied)}")
                found = {epg_id: rows for epg_id, rows in found.items() if epg_id not in copied}
            judge(country, found, about := {"kB": len(content) >> 10, "ofListings": len(named)})
        except (OSError, EOFError, ValueError, zlib.error) as error:
            print(f"{country}: {error}", flush=True)
            continue
        if files[country]["movedSeconds"] is None:
            unproven[country] = found, about
    reviewed = read_reviewed()
    if unproven:
        proven = Proven({epg_id: programmes for epg_id, programmes in right.items()
                         if listings[epg_id].country not in unproven and reviewed.get(epg_id, ITS_OWN) == ITS_OWN})
        for country, file in unproven.items():
            judge(country, *file, proven)

    with source() as stream:
        same = twins(right, stream, shared.hours)
    wrong = wrong_listings({epg_id: listings[epg_id].country for epg_id in right}, same, reviewed)
    doubtful = sorted(epg_id for epg_id, owner in wrong.items() if owner == "?")
    print(f"{len(wrong)} listings left out that show another channel's programmes, or could: " + ", ".join(doubtful), flush=True)
    texts = {epg_id: text for epg_id, programmes in right.items()
             if epg_id not in wrong and (text := listing_text(epg_id, programmes, now))}
    return (
        {"schemaVersion": SCHEMA_VERSION, "fetchedAt": now, "files": files, "wrongHours": shared.errors,
         "leftOut": dict(sorted(wrong.items())), "listings": {epg_id: epg_id in texts for epg_id in listings}},
        b"\n".join((b'<?xml version="1.0" encoding="UTF-8"?>\n<tv>', *(
            f'<channel id="{html.escape(listing_id(epg_id))}"><display-name>{html.escape(epg_id)}</display-name></channel>'
            .encode() for epg_id in texts), *texts.values(), b"</tv>\n")))


_OURS = ".openepg"


def listing_id(epg_id: str) -> str:
    """The listing's ID in our guide. EPGShare may have one that is written the same way."""
    return epg_id + _OURS


def is_listing(epg_id: str) -> bool:
    """Whether an ID of our guide is one of this source's listings."""
    return epg_id.endswith(_OURS)


def source_id(epg_id: str) -> str:
    """The ID that the source itself gives a listing of our guide."""
    return epg_id.removesuffix(_OURS)


def listing_text(epg_id: str, programmes: Iterable[Sequence[Any]], now: int) -> bytes:
    """The <programme> elements that are not over yet, or nothing when they are not valid XML."""
    def written(at: int) -> str:
        return time.strftime("%Y%m%d%H%M%S +0000", time.gmtime(at))
    channel = html.escape(listing_id(epg_id))
    text = b"\n".join(
        f'<programme start="{written(start)}" stop="{written(stop)}" channel="{channel}">'.encode() + inside + b"</programme>"
        for start, stop, _, inside in programmes if stop > now)
    try:
        etree.fromstring(b"<tv>" + text + b"</tv>")
    except etree.XMLSyntaxError:
        return b""
    return text


# --- For the guide ------------------------------------------------------------

@dataclass(frozen=True)
class Kept:
    """What the daily job kept: every listing of the site, and whether it can be used."""

    listings: Mapping[str, bool]
    programmes: Path | None = None  # of those that can; None when the build's database holds them


def _read_about(directory: Path) -> dict[str, Any]:
    """``channels.json``; empty when it is missing or was written by another version."""
    try:
        about = json.loads((directory / CHANNELS).read_text(encoding="utf-8"))
        return about if about["schemaVersion"] == SCHEMA_VERSION else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def read_kept(directory: Path) -> Kept:
    """Without the files there is nothing to choose from."""
    return Kept(_read_about(directory).get("listings", {}), directory / LISTINGS)


def read_wrong_hours(directory: Path, now: int) -> dict[str, dict[str, Any]]:
    """EPGShare's listings that stood at a wrong hour (``Shared.errors``), if that was seen within ``KNOWN_SECONDS``."""
    about = _read_about(directory)
    return about["wrongHours"] if about and 0 <= now - about["fetchedAt"] <= KNOWN_SECONDS else {}


def choose(
    rows: Sequence[Row], asking: Iterable[Row], listings: Mapping[str, bool], shared_ids: Iterable[str],
    names: provider_list_profile.TodaysNames = provider_list_profile.NO_NAMES,
) -> tuple[dict[Row, str], dict[Row, tuple[tuple[str, ...], ...]]]:
    """The listing that the name of each asking channel points at, if it can be used, and for the others those of
    each country in their area (``listed_in_the_area``).

    ``rows`` are all channels of the lists that the asking ones stand in, ``names`` see ``named_listings``.
    """
    asking = [row for row in dict.fromkeys(asking) if not _ALWAYS_THE_SAME.search(" ".join(row[1:]))]
    if not asking or not listings:
        return {}, {}
    shared_ids = dict.fromkeys(shared_ids)
    with with_its_countries():
        catalog, chosen = read_catalog(listings, shared_ids), {}
        named = named_listings(rows, asking, listings, catalog, names)
        for row, epg_ids in (*named.items(), *behind_empty_ones(rows, asking, named, listings, shared_ids, catalog, names).items()):
            if own := next((epg_id for epg_id in epg_ids if listings[epg_id]), None):
                chosen[row] = listing_id(own)
        return chosen, listed_in_the_area(
            rows, [row for row in asking if row not in chosen], listings, shared_ids, catalog, names)


def same_day(one: int, other: int) -> bool:
    """Whether two moments are on one day of the job's clock.

    Counted in hours, a download late in the evening would put off the next noon's, and so every one after it.
    """
    return datetime.fromtimestamp(one, DAYS_IN).date() == datetime.fromtimestamp(other, DAYS_IN).date()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=("fetch",))
    parser.add_argument("--live-dir", type=Path, required=True, help="the published guides")
    parser.add_argument("--all-source-file", type=Path, required=True, help="EPGShare's listings")
    parser.add_argument("--all-source-catalog-file", type=Path, required=True, help="EPGShare's list of channels")
    parser.add_argument("--site-dir", type=Path, default=Path(".build/second-guide-site"), help="what the site sent")
    parser.add_argument("--directory", type=Path, default=Path(".build/second-guide"))
    args = parser.parse_args(argv)
    site, now = Site(args.site_dir), int(time.time())
    if site.fetched_at() is None:
        try:
            fetched_at = int(json.loads((args.directory / CHANNELS).read_text(encoding="utf-8"))["fetchedAt"])
        except (OSError, ValueError, KeyError, TypeError):
            fetched_at = 0
        if same_day(fetched_at, now):
            print(f"The site's files were fetched {(now - fetched_at) // HOUR} hours ago; it asks for once a day.")
            return 0
    shared_ids = [line.strip() for line in args.all_source_catalog_file.read_text(encoding="utf-8").splitlines() if line.strip()]
    with with_its_countries():
        about, text = build(
            read_channels(args.live_dir), shared_ids, partial(gzip.open, args.all_source_file, "rb"), site.get, now)
    about["fetchedAt"] = site.fetched_at()
    if site.changed:
        print("Files by the time the site changed them: " + json.dumps(
            {changed: len(paths) for changed, paths in sorted(site.changed.items())[-12:]}))
    args.directory.mkdir(parents=True, exist_ok=True)
    (args.directory / LISTINGS).write_bytes(gzip.compress(text, mtime=0))
    (args.directory / CHANNELS).write_text(json.dumps(about, ensure_ascii=False), encoding="utf-8")
    print("Second guide source: " + json.dumps({
        "files": len(about["files"]), "filesUsed": sum(file["listings"] > 0 for file in about["files"].values()),
        "megabytes": sum(file["kB"] for file in about["files"].values()) >> 10,
        "listings": len(about["listings"]), "usable": sum(about["listings"].values())}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
