#!/usr/bin/env python3
"""Fill unknown live-channel genres from narrow, explainable evidence.

Three kinds of evidence are accepted.  All are fill-only (a known, locked or
approved genre is never changed) and precision-first: every source that has
an opinion must name the same genre, otherwise the genre stays unknown.

* Provider group label (``provider_category_genre``), e.g.
  ``|EU| FRANCE ENFANTS`` or ``LIVE | MLS Pass``.  Only words that name a
  genre are used; a label naming two genres (``MUZYKA | DZIECI``) or a
  generic one (``GENERALE``) yields nothing.
* The XMLTV ``<category>`` values of the exact EPGShare schedule the channel
  is matched to (``programme_category_genre``).  Each programme is classified
  on its own, then one genre must hold a clear duration-weighted majority of
  the window.  Any adult-looking programme category disqualifies the channel.
* The identical EPGShare mapping on another server, when every donor whose
  genre rests on identity-grade evidence agrees on one genre.

No path here can produce ``adult``.  Adult classification stays with the
existing parental-safety rules, which run first.  Kids requires a stricter
programme majority, and adult evidence of any strength blocks every path.
"""
from __future__ import annotations

import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict
from dataclasses import replace
from typing import Any, Callable, Iterable, Mapping, Sequence

RULES_VERSION = "2026-12-18.1"

DEFAULT_SUBGENRES = {
    "sports": ["linear_sports"],
    "religion": ["worship"],
    "entertainment": ["general_entertainment"],
}

# Genres these paths may produce.  "adult" is never one of them.
EVIDENCE_GENRES = frozenset({
    "sports", "religion", "news", "entertainment", "movies", "kids",
    "documentary", "music", "lifestyle", "education", "shopping",
})

# Programme majority thresholds (duration weighted).
MIN_CLASSIFIED_PROGRAMMES = 4
MIN_CLASSIFIED_SHARE = 0.5
MIN_DOMINANT_SHARE = 0.7
MIN_KIDS_SHARE = 0.8
WINDOW_PAST_SECONDS = 2 * 86400
WINDOW_FUTURE_SECONDS = 7 * 86400
MAX_PROGRAMMES_PER_CHANNEL = 2000


def fold(value: object) -> str:
    """Accent-, case- and punctuation-insensitive form for term matching."""

    text = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", str(value or "")))
    text = "".join(character for character in text if not unicodedata.combining(character))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^\w+]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _terms(*values: str) -> re.Pattern[str]:
    words = sorted({fold(value) for value in values}, key=len, reverse=True)
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(word) for word in words) + r")(?!\w)")


# Provider group labels.  English words already understood by the builder's
# main rules are not repeated; these cover other languages and sport/league
# names the main rules do not know.  Generic labels ("GENERALE",
# "UNTERHALTUNG") are deliberately absent: such groups mix news, music and
# film channels, so they say nothing reliable about one channel.
_CATEGORY_TERMS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("sports", _terms(
        "deporte", "deportes", "deportivo", "deportivos", "futbol", "baloncesto",
        "liga", "ligue", "league", "liga de campeones", "champions league",
        "hockey", "epl", "efl", "spfl", "mls", "nrl", "afl", "f1", "formula 1",
        "motogp", "moto gp", "snooker", "darts", "pdc", "ufc", "spor", "calcio",
        "esporte", "esportes", "l equipe", "lequipe", "αθλητικα", "спорт",
    )),
    ("kids", _terms(
        "enfant", "enfants", "jeunesse", "kinder", "kinderen", "bambini",
        "ragazzi", "ninos", "infantil", "infantiles", "criancas", "dzieci",
        "cocuk", "παιδικα", "детские", "детский", "lasten", "barnkanaler",
    )),
    ("documentary", _terms(
        "documentaire", "documentaires", "documental", "documentales",
        "documentario", "documentari", "documentarios", "dokumentalne",
        "dokumentar", "dokumentation", "belgesel", "natur",
        "natuur", "ντοκιμαντερ", "документальные",
    )),
    ("music", _terms(
        "musique", "muziek", "musica", "muzyka", "musik", "muzik", "μουσικα",
        "музыка", "muzica",
    )),
    ("movies", _terms(
        "films", "filmes", "filmy", "filmowe", "pelicula", "peliculas", "cine",
        "sinema", "kino", "κινηματογραφος", "ταινιες", "кино",
    )),
    ("news", _terms(
        "info", "informacje", "informacion", "noticias", "nachrichten",
        "nieuws", "actualites", "notizie", "haber", "ειδησεις", "новости",
    )),
    ("religion", _terms(
        "religieux", "religion", "religiosos", "religioso", "dini",
    )),
)


def provider_category_genre(category_name: object) -> str:
    """Genre named by a provider group label, or "" when none/ambiguous."""

    folded = fold(category_name)
    if not folded:
        return ""
    found = {genre for genre, pattern in _CATEGORY_TERMS if pattern.search(folded)}
    return next(iter(found)) if len(found) == 1 else ""


# XMLTV programme categories, matched as whole folded values.  Words that
# describe form rather than audience ("Animated", "Anime", "Family") are
# deliberately absent: adult animation uses them too.
_PROGRAMME_TERMS: dict[str, frozenset[str]] = {
    genre: frozenset(fold(value) for value in values)
    for genre, values in {
        "news": (
            "news", "newsmagazine", "news magazine", "public affairs", "current affairs",
            "weather", "politics", "world affairs", "bus./financial", "business & finance",
            "noticias", "noticiario", "noticiário", "nieuws", "nachrichten", "journal",
            "notiziario", "știri", "informativo", "informativos", "actualités", "magazine d'information",
            "новости", "ειδήσεις",
        ),
        "sports": (
            "sports", "sport", "sports talk", "sports event", "sports non-event", "action sports",
            "football", "soccer", "basketball", "hockey", "ice hockey", "baseball", "tennis",
            "golf", "boxing", "mma", "mixed martial arts", "wrestling", "pro wrestling",
            "motorsports", "motor sports", "motorsport", "auto racing", "motorcycle racing",
            "horse racing", "cycling", "curling", "rugby", "rugby union", "rugby league",
            "cricket", "volleyball", "lacrosse", "softball", "snooker", "darts", "athletics",
            "swimming", "skiing", "snowboarding", "surfing", "multi-sport event",
            "playoff sports", "classic sport event", "futsal", "pickleball", "table tennis",
            "american football", "college football", "college basketball", "magazine sportif",
            "mag sport", "sporttalkshow", "desporto", "deporte", "deportes", "esporte",
            "futebol", "fútbol", "voetbal", "calcio", "ciclismo", "atletismo", "basquetebol",
            "basketbal", "ποδόσφαιρο", "спорт", "futbolli", "motociclismo",
            "desporto motorizado", "drag racing", "rodeo", "badminton", "handball",
            "fußball", "eishockey", "formula 1", "wnba", "nba", "nfl", "nhl", "mlb",
        ),
        "kids": (
            "children", "kids", "children's", "childrens", "kinderen", "kinder", "enfants",
            "jeunesse", "bambini", "infantil", "infantiles", "cartoni animati", "dessin animé",
            "dessins animés", "fëmijë/të rinj", "under 5", "preschool", "pre-school",
        ),
        "movies": (
            "movie", "movies", "film", "films", "feature film", "filme", "filmes", "cinema",
            "elokuvat", "филм", "фильм", "película", "peliculas",
        ),
        "documentary": (
            "documentary", "documentaire", "documental", "documentales", "documentario",
            "documentário", "dokumentar", "dokument", "documentar", "program dokumentar",
            "docudrama", "nature", "animals", "science", "history", "biography",
            "war documentary", "world history", "american history", "ancient history",
            "environment", "documentaire scientifique", "documentaire de société",
            "natuur", "dieren", "dokumentation",
        ),
        "music": (
            "music", "concert", "music & radio", "r&b", "hip-hop & rap", "soul", "funk",
            "rock&pop", "club and dance", "music mix", "clips", "muziek", "musique",
            "musica", "música", "muzikë", "muzică", "hudební", "musik",
        ),
        "religion": (
            "religious", "religion", "christianity", "gospel", "spirituality", "islam",
            "religión", "religieux",
        ),
        "shopping": ("shopping", "auction", "teleshopping", "téléachat"),
        "lifestyle": (
            "cooking", "food", "travel", "house/garden", "home improvement", "how-to",
            "fashion", "lifestyle", "exercise", "home", "arts/crafts", "pets", "parenting",
            "culinair", "reizen", "viagens", "bouwen en verbouwen", "health", "fitness",
        ),
        "education": ("educational", "education"),
        "entertainment": (
            "series", "comedy", "drama", "sitcom", "soap", "talk", "talk show", "talk shows",
            "chat show", "reality", "reality show", "reality tv", "competition reality",
            "game show", "game shows", "variety", "entertainment", "sci-fi",
            "science fiction", "fantasy", "adventure", "action", "crime", "crime drama",
            "mystery", "thriller", "horror", "romance", "romantic comedy", "comedy drama",
            "anthology", "medical", "law", "western", "miniseries", "serial", "série",
            "séries", "serie", "comédie", "drame", "commedia", "drammatico", "dramë",
            "komedie", "humoristik", "krimi", "telenovela", "novela", "showbiz",
            "divertissement", "intrattenimento", "entretenimento", "sarjat", "сериал",
            "paranormal", "dark comedy", "historical drama", "action & adventure",
            "dramaseries", "téléréalité", "suspense", "detective",
        ),
    }.items()
}
_PROGRAMME_LOOKUP: dict[str, set[str]] = defaultdict(set)
for _genre, _values in _PROGRAMME_TERMS.items():
    for _value in _values:
        _PROGRAMME_LOOKUP[_value].add(_genre)
_GENERIC_PROGRAMME_GENRE = "entertainment"
_MATURE_PROGRAMME_RE = re.compile(
    r"(?<!\w)(?:adult|adults|adults only|erotic|erotica|erotik|erotique|xxx|porn|porno|"
    r"sex|sexy|nsfw|18|18\+|mature|charme|hot)(?!\w)"
)


def programme_genre(categories: Iterable[object]) -> str:
    """One programme's genre from its categories, or "" when unclear.

    A specific genre (news, kids, sports...) beats the generic
    entertainment forms (series, comedy...).  Two different specific genres
    on one programme are ambiguous.
    """

    genres: set[str] = set()
    for category in categories:
        genres.update(_PROGRAMME_LOOKUP.get(fold(category), ()))
    specific = genres - {_GENERIC_PROGRAMME_GENRE}
    if len(specific) == 1:
        return next(iter(specific))
    if not specific and _GENERIC_PROGRAMME_GENRE in genres:
        return _GENERIC_PROGRAMME_GENRE
    return ""


def has_mature_category(categories: Iterable[object]) -> bool:
    return any(_MATURE_PROGRAMME_RE.search(fold(category)) for category in categories)


def programme_category_genre(
    programmes: Iterable[tuple[int, int, Sequence[object]]],
) -> tuple[str, dict[str, Any]]:
    """Duration-weighted majority genre of one schedule's programmes.

    ``programmes`` yields ``(start, stop, categories)``.  Returns the genre
    (or "") and the counts behind the decision.
    """

    weights: Counter[str] = Counter()
    total = classified = 0
    classified_rows = 0
    for start, stop, categories in programmes:
        duration = max(0, min(int(stop) - int(start), 6 * 3600))
        if duration <= 0:
            continue
        categories = list(categories or ())
        if has_mature_category(categories):
            return "", {"blocked": "mature_programme_category"}
        total += duration
        genre = programme_genre(categories)
        if genre:
            weights[genre] += duration
            classified += duration
            classified_rows += 1
    detail: dict[str, Any] = {"classifiedProgrammes": classified_rows}
    if classified_rows < MIN_CLASSIFIED_PROGRAMMES or not total:
        return "", detail
    if classified / total < MIN_CLASSIFIED_SHARE:
        return "", detail
    genre, weight = max(sorted(weights.items()), key=lambda item: item[1])
    share = weight / classified
    detail["share"] = round(share, 3)
    if share < (MIN_KIDS_SHARE if genre == "kids" else MIN_DOMINANT_SHARE):
        return "", detail
    return genre, detail


def schedule_programmes(
    connection: sqlite3.Connection, source_key: str, channel_key: str,
    *, window_start: int, window_end: int,
) -> list[tuple[int, int, list[Any]]]:
    rows = connection.execute(
        "SELECT start_epoch, stop_epoch, categories_json FROM programmes "
        "WHERE source_key = ? AND channel_key = ? AND stop_epoch > ? AND start_epoch < ? "
        "ORDER BY start_epoch LIMIT ?",
        (source_key, channel_key, int(window_start), int(window_end), MAX_PROGRAMMES_PER_CHANNEL),
    ).fetchall()
    result = []
    seen: set[tuple[int, int]] = set()
    for start, stop, categories_json in rows:
        if (int(start), int(stop)) in seen:
            continue
        seen.add((int(start), int(stop)))
        try:
            categories = json.loads(categories_json or "[]")
        except (TypeError, ValueError):
            categories = []
        if not isinstance(categories, list):
            categories = []
        result.append((int(start), int(stop), [str(value) for value in categories][:64]))
    return result


def _fillable(row: Any) -> bool:
    """An automatic, unknown, non-adult genre that new evidence may fill."""

    metadata = row.metadata
    return (
        metadata.genre == "unknown"
        and not metadata.locked
        and metadata.status != "approved"
        and metadata.content_rating != "adult"
        and "adults" not in metadata.audiences
    )


def _exact_schedule(row: Any) -> bool:
    """The row is bound to a real, undisputed EPGShare schedule."""

    return (
        row.runtime_eligible
        and not row.uses_local_synthetic
        and row.source_key == "epgshare01"
        and bool(row.schedule_channel_key)
        and not row.metadata_evidence.get("identityReview")
    )


def _shared_key(row: Any) -> tuple[str, str]:
    return (row.source_key, row.schedule_channel_key.casefold())


IDENTITY_GENRE_FACETS = frozenset({"registry_channel_category", "reviewed_broadcaster_channel_fact"})


def _donor_genre(row: Any, identity_genre: Callable[[Any], str]) -> str:
    """A donor's genre only when it rests on identity-grade evidence."""

    metadata = row.metadata
    # Only genres this module may write can be donated; catalogue-wide values
    # such as "general" or "events" are not evidence for a specific genre.
    if not _exact_schedule(row) or metadata.genre not in EVIDENCE_GENRES:
        return ""
    facet = row.metadata_evidence.get("facets", {}).get("genre")
    if facet in IDENTITY_GENRE_FACETS:
        return metadata.genre
    if metadata.locked or metadata.source == "manual":
        return metadata.genre
    # Automatic genre: accept only when the channel's own name/guide ID says
    # it, not merely the provider group it was filed under.
    return metadata.genre if identity_genre(row) == metadata.genre else ""


def with_genre(row: Any, genre: str, methods: Sequence[str], detail: Mapping[str, Any],
               infer_sports: Callable[[Any, str], list[str]],
               infer_religions: Callable[[Any, str], list[str]]) -> Any:
    if genre not in EVIDENCE_GENRES:
        raise ValueError(f"Unsupported evidence genre {genre!r}")
    metadata = row.metadata
    updates: dict[str, Any] = {"genre": genre}
    if not metadata.subgenres:
        updates["subgenres"] = list(DEFAULT_SUBGENRES.get(genre, []))
    updates["sports"] = infer_sports(row, genre) if genre == "sports" else []
    updates["religions"] = infer_religions(row, genre) if genre == "religion" else []
    if genre == "kids" and metadata.audiences == ["general"]:
        updates["audiences"] = ["kids"]
    evidence = dict(row.metadata_evidence)
    facets = dict(evidence.get("facets", {}))
    facets["genre"] = methods[0] if len(methods) == 1 else "+".join(methods)
    evidence["facets"] = facets
    evidence["genreEvidence"] = {"rulesVersion": RULES_VERSION, "methods": list(methods), **detail}
    return replace(row, metadata=replace(metadata, **updates), metadata_evidence=evidence)


def apply_genre_evidence(
    rows: Sequence[Any],
    connection: sqlite3.Connection,
    *,
    now_epoch: int,
    identity_genre: Callable[[Any], str],
    infer_sports: Callable[[Any, str], list[str]],
    infer_religions: Callable[[Any, str], list[str]],
) -> tuple[list[Any], dict[str, int]]:
    """Fill unknown genres; every available source must name the same genre.

    Sources: the provider group label, the exact EPGShare schedule's
    programme categories, and identity-grade genres of the identical
    EPGShare mapping on other servers.  Any disagreement, or any adult
    signal on the shared schedule, leaves the genre unknown.
    """

    donors: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    adult_keys: set[tuple[str, str]] = set()
    for row in rows:
        if not row.source_key == "epgshare01" or not row.schedule_channel_key:
            continue
        if row.metadata.genre == "adult" or row.metadata.content_rating == "adult" or "adults" in row.metadata.audiences:
            adult_keys.add(_shared_key(row))
            continue
        genre = _donor_genre(row, identity_genre)
        if genre:
            donors[_shared_key(row)][row.server_id].add(genre)

    window = (int(now_epoch) - WINDOW_PAST_SECONDS, int(now_epoch) + WINDOW_FUTURE_SECONDS)
    programme_cache: dict[tuple[str, str], tuple[str, dict[str, Any]]] = {}
    stats: Counter[str] = Counter()
    output = list(rows)
    for index, row in enumerate(rows):
        if not _fillable(row):
            continue
        stats["consideredRows"] += 1
        candidates: dict[str, str] = {}
        detail: dict[str, Any] = {}
        category = provider_category_genre(row.category_name)
        if category:
            candidates["provider_category_terms"] = category
        if _exact_schedule(row):
            key = _shared_key(row)
            if key in adult_keys:
                stats["adultBlockedRows"] += 1
                continue
            schedule = (row.source_key, row.schedule_channel_key)
            if schedule not in programme_cache:
                programme_cache[schedule] = programme_category_genre(schedule_programmes(
                    connection, row.source_key, row.schedule_channel_key,
                    window_start=window[0], window_end=window[1],
                ))
            programme, programme_detail = programme_cache[schedule]
            if programme_detail.get("blocked"):
                stats["adultBlockedRows"] += 1
                continue
            if programme:
                candidates["epgshare_programme_categories"] = programme
                detail.update(programme_detail)
            donor_servers = {
                server_id: values for server_id, values in donors.get(key, {}).items()
                if server_id != row.server_id
            }
            donor_genres = {genre for values in donor_servers.values() for genre in values}
            if len(donor_genres) > 1:
                stats["conflictRows"] += 1
                continue
            if donor_genres:
                candidates["cross_server_identical_mapping"] = next(iter(donor_genres))
                detail["donorServers"] = sorted(donor_servers)
        genres = set(candidates.values())
        if not genres:
            continue
        if len(genres) > 1:
            stats["conflictRows"] += 1
            continue
        methods = sorted(candidates)
        output[index] = with_genre(row, next(iter(genres)), methods, detail,
                                   infer_sports, infer_religions)
        for method in methods:
            stats[method + "Rows"] += 1
        stats["filledRows"] += 1
    return output, {name: stats[name] for name in sorted(stats)}
