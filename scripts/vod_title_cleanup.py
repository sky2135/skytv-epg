"""Conservative provider-label discovery; this module never confers identity.

The original display title and metadata stay untouched. The caller must verify
the returned query against official title/year evidence. Any prefix changed by
this fallback additionally requires independent poster or bound external proof.
"""
from __future__ import annotations

import re
from datetime import date

MAX_TITLE_CHARACTERS = 2048
MAX_DECORATIONS = 12

# These are observed provider labels, not inferred countries or audio tracks.
LEGACY_PREFIXES = frozenset((
    "AR BN CS DA DE EL EN ENG ES FA FI FR GU HE HI HU ID IN IT JA KM KN KO LO ML "
    "MR MS NE NL NO PA PB PL PT RO RU SI SK SO SV SW TA TE TH TL TR UK UR VI ZH"
).split())
ADDITIONAL_PREFIXES = frozenset((
    "EX NF LAT GR AL BG DK TG TM MA AF STH SOM KD SC TOP PK IR IS SPT IND"
).split())
QUALITY_PREFIXES = frozenset({"4K", "FHD", "UHD", "HD", "SD", "CAM"})
COMPACT_PREFIXES = frozenset({"DE", "PK", "IT", "FR"})
COUNTRY_LABELS = frozenset((
    "US UK GB AU CA FR DE IT JP KR ES MX BE BR PL SE ZA IN TR CO CH AR CN NO DK "
    "PK RU NL IL TW HK TH PH PT CZ SK HU RO RS HR SI GR AL BG BA AE EG SA LB IQ "
    "SY JO IR TN MA DZ BD NP LK NG GH AF IS IE NZ FI AT UA EE LT LV ID MY SG VN"
).split())
LANGUAGE_LABELS = frozenset((
    "hindi hin hi marathi mar mr tamil tam ta telugu tel te english eng en "
    "punjabi pun pan pa pb bengali bangla ben bn kannada kan kn malayalam mal ml "
    "malyalam malyalam malayalm gujarati gujrati guj gu urdu urd ur turkish tur tr "
    "french fre fra frn fr russian rus ru italian ita it spanish spa esp es "
    "chinese chi zho zh japanese jap jpn ja korean kor ko arabic ara ar "
    "german ger deu de portuguese por pt dutch dut nld nl polish pol pl "
    "persian fas per fa farsi nepali nep ne sinhala sinhalese sin si "
    "swedish swe sv danish dan da norwegian nor no finnish fin fi hebrew heb he "
    "indonesian ind id malay msa may ms vietnamese vie vi thai tha th greek gre ell el "
    "albanian alb sq romanian rum ron ro czech cze ces cs slovak slo slk sk "
    "hungarian hun hu ukrainian ukr uk"
).split())
# Observed provider tags that follow an explicit wrapped year as bare words,
# e.g. "Napad (2024) POLSKI" or "My Spy (2020) BG-AUDIO". Only these closed
# forms are removed, and only after the year; a title never ends this way.
TRAILING_TAGS = (
    r"POLSKI|DOKUMENT(?:ALNY)?|DUBBING|NAPISY|LEKTOR|LQ|HQ|KINO|TEATR|ANIMACJA|SUBS|HEVC|BACKUP"
    r"|CAM|HDCAM|-HDCAM-|TELESYNC|MAKEDONSKI|(?:BG|GR)[-. ]?AUDIO|DUAL[-. ]AUDIO"
    r"|NETFLIX|HBO\s+MAX|FOX|TVP\s+VOD"
)
TAIL_LANGUAGES = (
    r"HINDI|TAMIL|TELUGU|TELGUE|TELGU|KANNADA|MALAYALAM|MALYALAM|MALAYLAM|BENGALI|BANGLA|BANGALI"
    r"|MARATHI|GUJARATI|GUJRATI|PUNJABI|URDU|ENGLISH|TURKISH|ARABIC|BHOJPURI|ODIA"
)
TRAILING_TAG_TAIL = re.compile(
    rf"(?P<head>.*?\S)\s*(?P<year>\((?:19|20)\d{{2}}\)|\[(?:19|20)\d{{2}}\])"
    rf"(?P<tags>(?:\s*[+,/&]?\s*(?:{TRAILING_TAGS}|{TAIL_LANGUAGES})(?![\w.-]))+)"
    r"\s*[•.,]*\s*\Z", re.I)
# A stray bullet after a closing wrapper, e.g. "Film (2023) •". A trailing
# apostrophe is deliberately not treated as decoration.
WRAPPER_JUNK = re.compile(r"(?P<head>.*[)\]])\s*•+\s*\Z")
# A provider sometimes repeats the display year: "Film (2009) (2009)" or
# "Film 2013 2013 (2013)". Only an identical repeated year is collapsed.
REPEATED_YEAR = re.compile(
    r"(?P<head>.*?[^\W\d_].*?)\s+(?:\((?P<wrapped>(?:19|20)\d{2})\)"
    r"|(?P<bare>(?:19|20)\d{2})\s+(?P<bare2>(?:19|20)\d{2}))\s*\((?P<year>(?:19|20)\d{2})\)\s*\Z")
# Decorated observed provider prefixes: "DE-[4K] - ", "DE-TOP - ", "D+ - ",
# "A+ - " (Disney+/Apple TV+ folders), "Ex - ".
DECORATED_PREFIX = re.compile(r"^(?:(?:DE|IT)-\[4K\]|DE-TOP|[AD]\+|Ex)\s+[-|]\s+")
# A label followed by a one-sided spaced dash: "EN -Title", "EX- Title".
# A dash glued on both sides ("EX-Husbands") is never treated as a label.
ASYMMETRIC_PREFIX = re.compile(r"^([A-Z]{2,3})(?:\s+[-|](?=\S)|[-|]\s+)")
# Language labels whose wrapped tail may be removed from a series title
# without a year: series rows carry no year, and the undated lane still
# demands a single exact official title in all of TMDB.
SERIES_LANGUAGE_LABELS = frozenset((
    "hindi tamil telugu kannada malayalam malyalam bengali bangla marathi gujarati gujrati "
    "punjabi urdu english turkish odia bhojpuri"
).split())
TECHNICAL_LABELS = frozenset({
    "multi", "multiaudio", "dualaudio", "multilanguage", "multilanguages",
    "multisub", "multisubs", "multisubtitles", "vostfr",
})
LEGACY_DECORATOR = re.compile(
    r"(?:4K|FHD|UHD|HD|SD|CAM|HDCAM|HDTS|HDTC|TS|TC|DUBBED|"
    r"(?:HINDI|MARATHI|TAMIL|TELUGU|ENGLISH|PUNJABI)(?:\s+DUBBED)?)\Z", re.I
)
WRAPPED_YEAR = re.compile(r"\((?:19|20)\d{2}\)|\[(?:19|20)\d{2}\]")
BARE_YEAR = re.compile(r"\s+(?:19|20)\d{2}\s*\Z")
TAIL_WRAPPER = re.compile(r"(?:\(([^()]*)\)|\[([^\[\]]*)\])\s*\Z")
TAIL_PIPE = re.compile(r"\s*\|\s*([^|]{1,120})\s*\Z")
YEAR_PUNCTUATION = re.compile(
    r"(.+)(\((?:19|20)\d{2}\)|\[(?:19|20)\d{2}\])\s*[.,:;!?。]+\s*\Z"
)
SPACED_PREFIX = re.compile(r"^([A-Z]{2,3}|4K)\s+[-|]\s+")
COMPACT_PREFIX = re.compile(r"^(DE|PK|IT|FR)-\s*(?=\S)")
YEAR_ONLY = re.compile(
    r"(?:(?:19|20)[0-9]{2}|\((?:19|20)[0-9]{2}\)|\[(?:19|20)[0-9]{2}\])"
    r"[.,:;!?。]*\Z"
)


# -- Layouts other providers use ------------------------------------------
# "|EN| Film", "\u2503EN\u2503 Film", "[EN] Film": a known label in its own wrapper.
WRAPPED_LABEL = re.compile(
    r"^\s*(?:[|\u2502\u2503\u2551]\s*(?P<bar>[^|\u2502\u2503\u2551]{2,12}?)\s*[|\u2502\u2503\u2551]"
    r"|\[(?P<square>[^\[\]]{2,12})\]|\((?P<round>[^()]{2,12})\))\s*(?:[-:]\s+)?(?=\S)")
# "4K-EN - Film", "AR-SUBS - Film": one label and what it adds to it.
COMPOUND_LABEL = re.compile(r"^(?P<label>[A-Z0-9+]{1,6}(?:-[A-Z0-9+]{1,6}){1,3})\s+[-|:]\s+(?=\S)")
# "EN: Film". Only labels that are not a word: "IT: Chapter Two" is "ES: Kapitel 2" in German.
COLON_LABEL = re.compile(r"^(?P<label>[A-Z]{2,3}):\s+(?=\S)")
COLON_LABELS = frozenset("EN ENG FR TR PL NL RU PT AR GR BG RO HU CS UK".split())
RANK = re.compile(r"^\d{1,3}\.\s*(?=\S)")
LABEL_EXTRAS = frozenset("SUB SUBS DUB DUBS S D B HDR HDR10 DV KIDS MULTI 8K 4K UHD FHD HD".split())
# Raised letters are decoration ("\u1d34\u1d30", "\u2074\u1d37"); a lone raised digit may be "Alien\u00b3".
RAISED_DIGITS = "\u00b2\u00b3\u00b9\u2070-\u2079"
RAISED_LETTERS = "\u02b0-\u02b8\u02e0-\u02e4\u1d2c-\u1d6a\u1d9b-\u1dbf\u2c7d"
RAISED = re.compile(
    rf"\s*(?=[{RAISED_DIGITS}]*[{RAISED_LETTERS}])[{RAISED_DIGITS}{RAISED_LETTERS}]{{2,}}\s*")
# File and release words that only ever follow the year.
RELEASE_WORD = (
    r"(?:2160p?|1080[pi]?|720p|576p|480p|3840p|4K|8K|UHD|FHD|HD|SD|HQ|LQ|HDR(?:10)?\+?|DV|DoVi|SDR|10bit|8bit"
    r"|WEB[-. ]?(?:DL|Rip)?|Blu-?Ray|B[DR]-?Rip|DVD-?(?:Rip|Scr)?|HD-?(?:Rip|TV|CAM|TS|TC)|CAM(?:Rip)?|TS|TC|REMUX"
    r"|[xh][. ]?26[45]|HEVC|AVC|AV1|XviD|DivX|AAC(?:[257][. ][01])?|E?AC-?3|DD[P+]?(?:[257][. ][01])?|DTS(?:-HD)?"
    r"|TrueHD|Atmos|[257][. ][01]|MULTI(?:[-. ]?(?:SUBS?|AUDIO|LANG))?|DUAL(?:[-. ]?AUDIO)?|DUBBED|DUB|SUBBED|SUBS?"
    r"|VOSTFR|VFF?|VFQ|TRUEFRENCH|PROPER|REPACK|EXTENDED|UNCUT|REMASTERED|IMAX|NF|AMZN|DSNP|HMAX|ATVP)")
RELEASE_TAIL = rf"(?:[\s._-]*[\[(]?{RELEASE_WORD}(?![A-Za-z0-9])[\])]?)+"
WRAPPED_YEAR_RELEASE = re.compile(
    rf"(?P<head>.*?\S)\s*[\[(](?P<year>(?:19|20)\d{{2}})[\])](?P<tail>{RELEASE_TAIL})\s*\Z", re.I)
BARE_YEAR_RELEASE = re.compile(
    rf"(?P<head>.*?[^\s._-])[\s._]+(?P<year>(?:19|20)\d{{2}})(?P<tail>{RELEASE_TAIL})(?:-[A-Za-z0-9]{{2,12}})?\s*\Z", re.I)
LEGACY_TAIL = re.compile(r"(?:\s*(?:\[(?:4K|FHD|UHD|HD|SD|CAM|HDCAM|HDTS|HDTC|TS|TC|DUBBED)\]"
                         r"|\((?:4K|FHD|UHD|HD|SD|CAM|HDCAM|HDTS|HDTC|TS|TC|DUBBED)\)))+", re.I)
FILE_NAME = re.compile(r"((?:[A-Z0-9+]{2,4}\s+[-|]\s+)?)(.+)")
DOTTED_YEAR = re.compile(r"(?P<head>[^\s.]+(?:\.[^\s.]+)*)\.(?P<year>(?:19|20)\d{2})\Z")


def _known_label(label: str) -> str | None:
    """The provider label inside "4K-EN" or "AR-SUBS", or None if any part is unknown."""
    parts = label.strip().split("-")
    labels = [part for part in parts if part in PREFIX_LABELS and part not in LABEL_EXTRAS]
    if not labels or any(part not in PREFIX_LABELS and part not in LABEL_EXTRAS for part in parts):
        return None
    return labels[0]


def provider_layout(title: str, source_year: str | None = None) -> str:
    """Rewrite a layout from another provider as "LABEL - Title (Year)".

    Only the arrangement changes: "|EN| Film", "4K-EN - Film", "Film.2008.1080p"
    and "Film [2008] [4K] MULTI" say the same as "EN - Film (2008)". A plain
    language label is dropped, as the main parser does for "EN - ". Any other
    label, and "EN: Film", take the usual form, whose removal needs separate proof.
    """
    current = title.strip()
    raised = RAISED.sub(" ", current).strip()
    if any(character.isalnum() for character in raised):
        current = raised
    for pattern in (WRAPPED_LABEL, COMPOUND_LABEL, COLON_LABEL):
        match = pattern.match(current)
        if not match:
            continue
        text = next(value for value in match.groupdict().values() if value)
        label = _known_label(text)
        rest = current[match.end():].strip()
        if (label is None or pattern is COLON_LABEL and label not in COLON_LABELS
                or not any(character.isalnum() for character in rest)
                or _only_year_and_terminal_descriptors(rest)):
            continue
        if "TOP" in text.split("-"):  # "DE-TOP - 02. The Dark Knight": its place in the list
            label, rest = "TOP", RANK.sub("", rest)
        plain = label in LEGACY_PREFIXES and pattern is not COLON_LABEL
        current = rest if plain else f"{label} - {rest}"
        break
    wrapped = WRAPPED_YEAR_RELEASE.fullmatch(current)
    match = wrapped or BARE_YEAR_RELEASE.fullmatch(current) or DOTTED_YEAR.fullmatch(current)
    if match and not wrapped and (  # "Blade Runner 2049 HD" is not from 2049
            int(match.group("year")) > date.today().year + 1 or source_year not in (None, match.group("year"))):
        match = None
    if wrapped and LEGACY_TAIL.fullmatch(wrapped.group("tail")):
        match = None  # "(2025) [HD]" already belongs to the main parser
    if match and any(character.isalnum() for character in match.group("head")):
        head = match.group("head")
        if not wrapped:
            label, name = FILE_NAME.fullmatch(head).groups()
            if " " not in name:  # a file name; "G.D.N (2026)" is a title
                name = re.split(r"[._]a\.?k\.?a[._]", name, flags=re.I)[0]
                head = label + re.sub(r"[._]+", " ", name).strip()
        current = f"{head} ({match.group('year')})"
    return current


def _year_context(title: str, source_year: str | None) -> bool:
    if isinstance(source_year, str) and re.fullmatch(r"(?:19|20)\d{2}", source_year):
        return bool(title and any(character.isalnum() for character in title))
    for match in WRAPPED_YEAR.finditer(title):
        if any(character.isalnum() for character in title[:match.start()]):
            return True
    match = BARE_YEAR.search(title)
    return bool(match and any(character.isalpha() for character in title[:match.start()]))


def _descriptor(label: str) -> str | None:
    label = label.strip()
    if not label or len(label) > 120:
        return None
    if LEGACY_DECORATOR.fullmatch(label):
        return "legacy"
    if label in COUNTRY_LABELS:
        return "new"
    compact = re.sub(r"[\s_-]+", "", label.casefold())
    if compact in TECHNICAL_LABELS:
        return "new"
    parts = re.split(r"\s*[+,/&]\s*", label.casefold())
    if not 1 <= len(parts) <= 8:
        return None
    for part in parts:
        part = re.sub(r"\s+(?:audio|dubbed|sub|subs|subtitle|subtitles)\Z", "", part.strip())
        if part not in LANGUAGE_LABELS:
            return None
    return "new"


def _tail_edit(title: str, source_year: str | None) -> tuple[str, bool] | None:
    match = TAIL_WRAPPER.search(title)
    pipe = False
    if match:
        label = next(value for value in match.groups() if value is not None)
    else:
        match = TAIL_PIPE.search(title)
        if match is None:
            return None
        label = match.group(1)
        pipe = True
    descriptor = _descriptor(label)
    if descriptor is None:
        return None
    candidate = title[:match.start()].rstrip()
    # Pipe before a wrapped suffix is part of this observed provider field.
    pipe = pipe or candidate.endswith("|")
    candidate = re.sub(r"\s*\|\s*\Z", "", candidate).rstrip()
    if not candidate or not any(character.isalnum() for character in candidate):
        return None
    if (descriptor == "new" or pipe) and not _year_context(candidate, source_year):
        return None
    return candidate, descriptor == "new" or pipe


def _only_year_and_terminal_descriptors(title: str) -> bool:
    """Protect a possible short title when a prefix would erase all title text.

    This is a structural probe only, never a source of identity or year facts.
    Unlike normal tail cleanup it can inspect a numeric-only remainder, since
    finding only one year is exactly the reason not to remove the prefix.
    Unknown labels, title words and a second number stop the protection.
    """
    current = title.strip()
    for count in range(MAX_DECORATIONS + 1):
        if YEAR_ONLY.fullmatch(current):
            return True
        if count == MAX_DECORATIONS:
            return False
        match = TAIL_WRAPPER.search(current)
        if match:
            label = next(value for value in match.groups() if value is not None)
        else:
            match = TAIL_PIPE.search(current)
            if match is None:
                return False
            label = match.group(1)
        if _descriptor(label) is None:
            return False
        current = re.sub(r"\s*\|\s*\Z", "", current[:match.start()].rstrip()).rstrip()
        if not current:
            return False
    return False


# Arabic catalogue classifiers: "series" for series rows and "film" for movie
# rows. "Programme" is not one: it often belongs to the official title.
ARABIC_CLASSIFIERS = {"series": re.compile(r"^مسلسل[ .]+"),
                      "movie": re.compile(r"^(?:الفيلم|فيلم)[ .]+")}
PREFIX_LABELS = LEGACY_PREFIXES | ADDITIONAL_PREFIXES | QUALITY_PREFIXES


def _repeated_year(title: str) -> str | None:
    match = REPEATED_YEAR.fullmatch(title)
    if match is None:
        return None
    repeated = match.group("wrapped") or match.group("bare")
    if repeated != match.group("year") or match.group("bare2") not in (None, repeated):
        return None
    return f"{match.group('head').rstrip()} ({repeated})"


def _trailing_tags(title: str) -> str | None:
    match = TRAILING_TAG_TAIL.fullmatch(title)
    if match is None or not any(character.isalnum() for character in match.group("head")):
        return None
    return f"{match.group('head').rstrip()} {match.group('year')}"


def _language_only(label: str) -> bool:
    parts = re.split(r"\s*[+,/&]\s*", label.strip().casefold())
    return bool(parts) and all(part in SERIES_LANGUAGE_LABELS for part in parts)


def _series_language_tail(title: str) -> str | None:
    """Remove one wrapped dubbed-language label from an undated series title."""
    match = TAIL_WRAPPER.search(title)
    if match is None:
        return None
    label = next(value for value in match.groups() if value is not None)
    candidate = title[:match.start()].rstrip()
    if not _language_only(label) or not any(character.isalpha() for character in candidate):
        return None
    return candidate


def _preprocess_flags(title: str, source_year: str | None, kind: str | None) -> tuple[str, bool, bool]:
    """Return (query, any prefix/classifier removed, Arabic classifier removed)."""
    if not isinstance(title, str):
        return "", False, False
    if len(title) > MAX_TITLE_CHARACTERS:
        return title, False, False
    original = title.strip()
    current = provider_layout(original, source_year)
    classifier_pattern = ARABIC_CLASSIFIERS.get(kind or "")
    arabic_context = classifier_pattern is not None and re.match(r"^AR\s+[-|]\s+", original) is not None
    new_rule, prefix_changed, classifier_removed = current != original, False, False
    for _ in range(MAX_DECORATIONS):
        if arabic_context:
            classifier = classifier_pattern.match(current)
            if classifier:
                candidate = current[classifier.end():].strip()
                if candidate and any(character.isalnum() for character in candidate):
                    current, new_rule, prefix_changed = candidate, True, True
                    classifier_removed = True
                    arabic_context = False
                    continue
        prefix = SPACED_PREFIX.match(current)
        if not (prefix and prefix.group(1) in PREFIX_LABELS):
            prefix = DECORATED_PREFIX.match(current)
        if not prefix:
            prefix = ASYMMETRIC_PREFIX.match(current)
            prefix = prefix if prefix and prefix.group(1) in PREFIX_LABELS else None
        if prefix:
            candidate = current[prefix.end():].strip()
            if (candidate and any(character.isalnum() for character in candidate)
                    and not _only_year_and_terminal_descriptors(candidate)):
                current, new_rule, prefix_changed = candidate, True, True
                continue
        prefix = COMPACT_PREFIX.match(current)
        if prefix and _year_context(current, source_year):
            candidate = current[prefix.end():].strip()
            if (candidate and any(character.isalnum() for character in candidate)
                    and not _only_year_and_terminal_descriptors(candidate)):
                current, new_rule, prefix_changed = candidate, True, True
                continue
        punctuation = YEAR_PUNCTUATION.fullmatch(current)
        if punctuation and any(character.isalnum() for character in punctuation.group(1)):
            current = (punctuation.group(1) + punctuation.group(2)).rstrip()
            new_rule = True
            continue
        junk = WRAPPER_JUNK.fullmatch(current)
        if junk and _year_context(junk.group("head"), source_year):
            current, new_rule = junk.group("head").rstrip(), True
            continue
        for edit in (_repeated_year, _trailing_tags):
            candidate = edit(current)
            if candidate is not None:
                break
        if candidate is not None:
            current, new_rule = candidate, True
            continue
        tail = _tail_edit(current, source_year)
        if tail is None and kind == "series" and not _year_context(current, source_year):
            candidate = _series_language_tail(current)
            tail = (candidate, True) if candidate is not None else None
        if tail is None:
            break
        current, added = tail
        new_rule |= added
    else:
        # Do not split a malformed decoration chain over this and the legacy
        # parser's independent bound, accidentally making a deep input usable.
        if (_tail_edit(current, source_year) is not None
                or SPACED_PREFIX.match(current) or COMPACT_PREFIX.match(current)):
            return original, False, False
    # Let the existing parser own existing-only labels and its original bound.
    return (current, prefix_changed, classifier_removed) if new_rule else (original, False, False)


def _preprocess(title: str, source_year: str | None, kind: str | None) -> tuple[str, bool]:
    current, prefix_changed, _classifier = _preprocess_flags(title, source_year, kind)
    return current, prefix_changed


def preprocess_provider_decorations(
    title: str, *, source_year: str | None = None, kind: str | None = None
) -> str:
    """Return a discovery query without modifying a year or identity field."""
    return _preprocess(title, source_year, kind)[0]


def provider_cleanup_requires_corroboration(
    title: str, *, source_year: str | None = None, kind: str | None = None
) -> bool:
    """Every prefix removal in this fallback requires independent proof."""
    return _preprocess(title, source_year, kind)[1]


def provider_classifier_removed(
    title: str, *, source_year: str | None = None, kind: str | None = None
) -> bool:
    """Whether an Arabic catalogue classifier word was removed for ``kind``."""
    return _preprocess_flags(title, source_year, kind)[2]
