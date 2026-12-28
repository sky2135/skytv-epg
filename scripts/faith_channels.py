"""Which channels are religious, and of which faith.

In the app "None" among the faith channels hides every religious channel, and
"Religious" among the kinds of channels brings them. So a game of "Dallas
Christian College", Bangladesh's news channel TBN 24 and the court show "Judge
Faith" must not count, and Daystar and EWTN, whose names say nothing, must not
be missed.

Two things tell: the words of the folder, the name and the guide ID, and the
public channel register (iptv-org) by the channel's own name.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Collection, Iterable, Mapping, Sequence

try:
    from . import channel_logos, provider_list_profile
except ImportError:  # run as a script
    import channel_logos
    import provider_list_profile

if TYPE_CHECKING:
    from channel_metadata_enrichment import ChannelRecord, ChannelRegistry

REVIEWED_PATH = Path(__file__).resolve().parents[1] / "config" / "faith_channels.json"

# Words that make a channel religious wherever they stand, and the faith that they tell.
_FAITHS = {
    "sikhism": (
        r"gurbani|gurkirpa|gurkibani|kirtan|simran|khalsa(?:al)?|sikh(?:ism)?|gur[a-z]{0,4}[vw]ara|guru\s?ghar|guru?\s?sikh|gurmat"
        r"|guru\s(?:nanak|granth|gobind|ram\s?das|arjan|ravidas\w*)|nanaksar|sgpc|golden\stemple|h[ae]rmandir|singh\ssabha"
        r"|dukh\s?ni[vw]aran|ratwara|(?:sri|shri|shree)\s\w+\ssahib|akaal|kanshi|sangat\stv"),
    "hinduism": (
        r"bhakti|aastha|astha|amritwani|shraddha|krishna|krsna|sadhna|satsang|sanskar|vedic|hindu(?:ism)?"
        # India's Ministry of Information and Broadcasting lists these as devotional (June 2024). Darshan shows temples.
        r"|prarthana(?!\sbha[vw]an)|(?:shubh|divya|ishwar)\stv|tata\splay\sdarshan"),
    "islam": (
        r"islam|islamic|islamsk\w*|muslim|quran|[ck]oran|sunnah?|masjid|makkah|mecca|madinah|iqra|madani|hidayat|takbeer"
        r"|ahle\s?bait|ahlul\s?bayt|hadith|karbala|imam\s(?:ali|hussein|hussain)"),
    "christianity": (
        r"christian|christianity|catholic|church|bible|gospel|tbn(?!\W{0,3}24\b)|3abn|ewtn|daystar|god\W?tv|hillsong"
        r"|sat\W?7\s(?:pars|arabic|turk|kids)|aghapy|padre\spio|radio\smaria|maria\svision|lumen\schristi|hope\s(?:channel|tv)"
        r"|prarthana\sbha[vw]an|calvary\stv"),
    "buddhism": r"buddhist|buddhism|buddha\s(?:tv|awaaz)",
    "jainism": r"jinvani|aadinath",
}
_NO_FAITH = r"religion|religions|religious|faith|worship"
# These tell only the faith, of a channel that is religious for another reason: "Zee Chitra Mandir" shows films.
_MORE = {
    "sikhism": r"nanak|guru|sahib|da(?:sh|s)mesh\w*|\w*sikhsabha|ek\s?onkar",
    "hinduism": r"mandir|temple|sai\sbaba|(?:maha)?ganpati|khandoba|sri\ssankara|ishwar",
    "islam": r"madina|peace\stv|paigham|qtv|mta|al\s?majd|zad\stv",
    "christianity": r"jesus|revelation|cbn|shubhavaarta",
    "buddhism": r"buddha",
    "jainism": r"jain|jainism",
    "judaism": r"jewish|judaism|torah",
}
# Schools and their teams are called so, too: "Okla. Christian", "Lancaster Bible", "Catholic".
_SCHOOLS = re.compile(r"\b(?:christian|catholic|church|bible|faith|temple)\b")
_SPORTS = re.compile(
    r"\b(?:sports?|espn|football|soccer|basketball|baseball|softball|volleyball|hockey|lacrosse|wrestling|tennis|golf|rugby)\b")
_GAME = re.compile(r"\s(?:vs?\.?|@)\s")
_NO_PROOF = re.compile(r"\bjudge\sfaith\b|\bgreat\samerican\sfaith\b")  # a court show, and films with lifestyle shows
# A placeholder guide has the kind in its ID that the channel had when it got it. That is no second witness.
_PLACEHOLDER = re.compile(r"(?m)^synthetic\.[a-z]+\.local$", re.IGNORECASE)


def _whole(words: str) -> re.Pattern[str]:
    return re.compile(rf"\b(?:{words})\b")


_FAITH_RES = {faith: _whole(words) for faith, words in _FAITHS.items()}
_MORE_RES = {faith: _whole(words) for faith, words in _MORE.items()}
_ANY = _whole("|".join((*_FAITHS.values(), _NO_FAITH)))


def _plain(text: object) -> str:
    text = "".join(letter for letter in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(letter))
    return re.sub(r"[^\S\n]+|[._]", " ", text.casefold())


@lru_cache(maxsize=8192)
def _evidence(text: str) -> str:
    """What the lines of a text, a folder, a name and a guide ID, can say of a faith."""
    plain = _NO_PROOF.sub(" ", _plain(_PLACEHOLDER.sub(" ", text)))
    lines = [line for line in plain.split("\n") if not _GAME.search(line)]
    kept = "\n".join(lines)
    return _SCHOOLS.sub(" ", kept) if _SPORTS.search(plain) else kept


def says_religious(text: object) -> bool:
    """Whether a folder, a channel's name or its guide ID says that it is a religious channel."""
    return bool(_ANY.search(_evidence(str(text or ""))))


def faiths(text: object) -> list[str]:
    """The faiths that these names tell, of a channel that is religious."""
    evidence = _evidence(str(text or ""))
    sure = [faith for faith, words in _FAITH_RES.items() if words.search(evidence)]
    return sure or [faith for faith, words in _MORE_RES.items() if words.search(evidence)]


def reviewed_faiths(path: Path = REVIEWED_PATH) -> dict[str, str]:
    """The faith of a register's channel, where a person looked it up because no name tells it."""
    data = json.loads(path.read_text(encoding="utf-8"))
    return {channel: faith for faith, channels in data["faiths"].items() for channel in channels}


def _own_words(name: str) -> tuple[str, ...]:
    """The words of a name that are no kind, quality or number: "Nour Al Koddass" has two."""
    return tuple(word for word in channel_logos.words_of(name)
                 if len(word) > 3 and word not in provider_list_profile.GENERIC_WORDS and not word.isdigit())


class ReligiousNames:
    """The channels that the public register calls religious and nothing else, by the names that lists give them."""

    def __init__(self, registry: ChannelRegistry, reviewed: Mapping[str, str]) -> None:
        self._registry = registry
        self._reviewed = reviewed
        self._named: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))  # name, "tv" or "channel", IDs
        self._words: dict[str, set[str]] = defaultdict(set)  # word, IDs of the religious channels that have it
        elsewhere: set[str] = set()
        for record in registry.records.values():
            for name in record.names:
                words = channel_logos.words_of(name)
                if name != record.name and len("".join(words)) < 6:
                    continue  # "GSTV" is Good Shepherd TV there, and a news channel in Gujarat.
                for plain, kind in {channel_logos.without_kind(words), ("".join(words), "")}:
                    if len(plain) > 1:
                        self._named[plain][kind].add(record.channel_id)
                if self._is_religious(record):
                    for word in _own_words(name):
                        self._words[word].add(record.channel_id)
                else:
                    elsewhere.update(_own_words(name))
        for word in elsewhere:
            self._words.pop(word, None)

    def _is_religious(self, record: ChannelRecord) -> bool:
        fact = self._registry.curated_by_channel.get(record.channel_id)
        return record.categories == ("religious",) and (fact is None or fact.get("genre") == "religion")

    def _called(self, name: str) -> set[str]:
        """The register's channels of this name, with or without "TV" or "Channel", but no TV Islam for "Islam Channel"."""
        words, found = channel_logos.words_of(name), set()
        for plain, kind in {channel_logos.without_kind(words), ("".join(words), "")}:
            for other, channels in self._named.get(plain, {}).items():
                if kind == other or not kind or not other:
                    found |= channels
        return found

    def find(self, name: str, countries: Collection[str], languages: Collection[str] = ()) -> tuple[str, ...]:
        """The religious channels that a row can be by its name, () when it may as well be another kind of channel.

        In its own country the name is enough. Lists also carry channels from abroad: "Aghapy TV" of Egypt stands among
        the Arabic channels of the United States. There, and where nobody knows the country, "Horizon" and "Light TV" could
        be anybody's, so the name has to be one that only religious channels have.
        """
        records = [self._registry.records[channel] for channel in self._called(name)]
        home = [record for record in records if {record.country, *record.broadcast_countries}.intersection(countries)]
        found = home or records
        if not found or not all(map(self._is_religious, found)):
            return ()
        if not home and not self._unmistakable(name, countries, languages):
            return ()
        return tuple(sorted(record.channel_id for record in found))

    def _unmistakable(self, name: str, countries: Collection[str], languages: Collection[str]) -> bool:
        """Whether only religious channels have such a name.

        That is so for two words of its own, "Nour Al Koddass", and for a word that the whole register has in the names of
        religious channels alone. Among the channels of another country a single such channel must be in a language of that
        country: Turkey's Kurdish Diyar TV is not the one in Iran's list.
        """
        own = _own_words(name)
        if len(own) > 1:
            return True
        spoken = {*languages, *(code for country in countries for code in self._registry.country_languages.get(country, ()))}
        return any(
            not countries or len(carriers) > 1
            or any(spoken.intersection(self._registry.records[channel].languages) for channel in carriers)
            for word in own if (carriers := self._words.get(word)))

    def faiths(self, channels: Iterable[str]) -> list[str]:
        """The one faith of these channels, as a person looked it up or as their names tell it."""
        found = set()
        for channel in channels:
            record = self._registry.records.get(channel)
            told = [self._reviewed[channel]] if channel in self._reviewed else faiths("\n".join(record.names)) if record else []
            found.add(tuple(told))
        return list(found.pop()) if len(found) == 1 else []


# What the programmes of a channel or a reviewed fact say of its kind goes before its name.
_PROVEN = re.compile(r"programme_categories|reviewed_broadcaster")


def _is_set(row: Any) -> bool:
    """Whether a person decided about a row, or it is for adults."""
    metadata = row.metadata
    return (metadata.locked or metadata.status == "approved" or metadata.source == "manual"
            or metadata.genre == "adult" or metadata.content_rating == "adult")


def _told_by_a_wrong_guide(row: Any) -> bool:
    """Whether nothing calls a channel religious but a guide that this run took off it, because it is another channel's.

    Argentina's America TV had the guide "Danbi.Christian.TV.us2" in the Sheet, and that ID was read for its kind.
    """
    evidence = row.metadata_evidence
    connected, withheld = evidence.get("guideConnection") or {}, evidence.get("guideWithheld") or {}
    wrong = (connected.get("replacedOtherCountryGuide"), connected.get("replacedNeighbourGuide"),
             withheld.get("otherCountryGuide"), withheld.get("otherChannelGuide"))
    return ("genre" not in evidence.get("facets", {}) and any(map(says_religious, wrong))
            and not says_religious("\n".join((row.category_name, row.channel_name, row.canonical_name, row.epg_id))))


def complete(rows: Sequence[Any], registry: ChannelRegistry | None, *,
             kind_of: Callable[[str], str]) -> tuple[list[Any], dict[str, int]]:
    """Mark the religious channels that only the register knows, and give the religious ones their faith.

    A channel that only another channel's guide called religious loses the mark.

    ``kind_of`` tells the kind that a channel's own name says. "Good News TV" stays a news channel. Where nobody knows the
    faith of a channel that is marked here, it stays empty: the app then goes by the language of the list, as before.
    """
    names = ReligiousNames(registry, reviewed_faiths()) if registry is not None else None
    counts: Counter[str] = Counter()
    completed = []
    for row in rows:
        metadata, evidence = row.metadata, row.metadata_evidence
        if _is_set(row):
            completed.append(row)
            continue
        updates: dict[str, Any] = {}
        channels: tuple[str, ...] = ()
        if names is not None and metadata.channel_role not in {"event", "ppv", "virtual"}:
            name = row.display_name or row.channel_name
            channels = names.find(name, metadata.countries, [code for code in metadata.languages if code != "und"])
            facets = evidence.get("facets", {})
            if (channels and metadata.genre != "religion" and not _PROVEN.search(facets.get("genre", ""))
                    and kind_of(name) in {"religion", "unknown"}):
                updates = {"genre": "religion", "subgenres": ["worship"], "sports": [], "religions": [], "audiences": ["general"]}
                evidence = {**evidence, "facets": {**facets, "genre": "register_religious_channel_of_this_name"},
                            "religiousChannels": list(channels)}
                counts["markedRows"] += 1
        if metadata.genre == "religion" and not channels and _told_by_a_wrong_guide(row):
            updates = {"genre": kind_of(f"{row.category_name}\n{row.channel_name}"), "subgenres": []}
            counts["unmarkedRows"] += 1
        religions = updates.get("religions", metadata.religions)
        if updates.get("genre", metadata.genre) != "religion":
            if religions:  # A game that was religious for its team's name is an event now.
                updates.update(religions=[], subgenres=[kind for kind in metadata.subgenres if kind != "worship"])
                counts["clearedRows"] += 1
        elif religions in ([], ["general_spirituality"]):
            known = channels or tuple(filter(None, [evidence.get("channelId")]))
            faith = (faiths("\n".join((row.category_name, row.channel_name, row.canonical_name)))
                     or (names.faiths(known) if names is not None and known else []))
            if faith and faith != religions:
                updates["religions"] = faith
                counts["faithRows"] += 1
        completed.append(
            replace(row, metadata=replace(metadata, **updates), metadata_evidence=evidence) if updates else row)
    return completed, dict(sorted(counts.items()))
