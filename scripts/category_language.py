"""Provider-agnostic language evidence from VOD category names.

Stage one of category refinement: every provider labels its categories in its
own way, so this module reads the conventions most panels share instead of
naming any one provider:

* language or market tags in a tag position: ``[DE]``, ``(FR)``, ``AR |``,
  ``| NL`` and three-letter forms such as ``ENG``, ``GER`` or ``ALB``;
* market words such as ``GERMANY`` or ``DANMARK`` for countries with one
  main language;
* the writing system of the name (``أفلام عربية`` is Arabic, ``ภาพยนตร์``
  is Thai) when nothing else in the name says more;
* a short code in front of each title (``DE - Avatar``, ``TM - Jailer``),
  learned per provider by ``ProviderLanguageProfile``, and once more per folder:
  ``GR`` is Greek in ``GREECE [GR]`` and Gujarati in a folder of Indian films.

Category language names ("HINDI", "ENGLISH | NETFLIX") are already read by
``build_vod_catalogs.normalize_languages``; this module stays silent for those
names so the two never disagree. ``CategoryLanguageResolver.words`` gives the
result to the movies in the same form as a tag, so a title that names its own
language wins here too, and a Korean film in "ENGLISH 1999-2020" counts as
Korean and English, like one in a folder "[EN]".

* Pakistani categories (``Pakistani Dramas``, ``URDU 1``, ``PK | FILMS``) say
  Urdu, except for the Turkish shows and the Punjabi and Indian films that are
  common there: they keep their own language. Any other language is a slip in the
  metadata, which calls one Pakistani drama in six English or Arabic.

Shows need one more step, because ``normalize_languages`` reads folder names
for movies only: ``SUN TAMIL`` or ``Hotstar Series - Malayalam`` names the
language of its shows (``CategoryLanguageResolver.named``), and a channel's
folder without such a word (``STAR JALSHA``) has the language nearly all of its
identified shows were made in, for the ones nobody could identify.

A two-letter tag can be a language code or a country code. A tag that is only
ever a language (``EN``) shows the provider writes languages, and then ``AR``
means Arabic. A provider whose tags are only countries (``MX``, ``CO``, ``CL``)
reads ``AR`` as Argentina. ``UK`` always means the United Kingdom.

The result also says how the category carries its language. A dubbing market
(German, French, Spanish ...) usually means dubbed audio; a subtitling market
(Dutch, Danish, Greek ...) or an explicit ``SUB`` label means the original audio
may remain, so both languages are published. Only the supported published
language codes are ever returned; anything else is left unknown and reported.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Iterable, Mapping

try:
    from .build_vod_catalogs import LANGUAGE_CODES, LANGUAGE_NAMES, normalize_languages
    from .vod_series_language import language_word
except ImportError:  # pragma: no cover - script execution path
    from build_vod_catalogs import LANGUAGE_CODES, LANGUAGE_NAMES, normalize_languages
    from vod_series_language import language_word

SUPPORTED = frozenset(LANGUAGE_CODES - {"und", "mul"})

# ISO 639-1 codes (all of them, so "is this token ever a language?" is exact).
_ISO639_1 = frozenset(
    "aa ab ae af ak am an ar as av ay az ba be bg bh bi bm bn bo br bs ca ce ch co cr "
    "cs cu cv cy da de dv dz ee el en eo es et eu fa ff fi fj fo fr fy ga gd gl gn gu "
    "gv ha he hi ho hr ht hu hy hz ia id ie ig ii ik io is it iu ja jv ka kg ki kj kk "
    "kl km kn ko kr ks ku kv kw ky la lb lg li ln lo lt lu lv mg mh mi mk ml mn mr ms "
    "mt my na nb nd ne ng nl nn no nr nv ny oc oj om or os pa pi pl ps pt qu rm rn ro "
    "ru rw sa sc sd se sg si sk sl sm sn so sq sr ss st su sv sw ta te tg th ti tk tl "
    "tn to tr ts tt tw ty ug uk ur uz ve vi vo wa wo xh yi yo za zh zu".split())

# ISO 3166-1 alpha-2 codes.
_ISO3166 = frozenset(
    "ad ae af ag ai al am ao aq ar as at au aw ax az ba bb bd be bf bg bh bi bj bl bm "
    "bn bo bq br bs bt bv bw by bz ca cc cd cf cg ch ci ck cl cm cn co cr cu cv cw cx "
    "cy cz de dj dk dm do dz ec ee eg eh er es et fi fj fk fm fo fr ga gb gd ge gf gg "
    "gh gi gl gm gn gp gq gr gs gt gu gw gy hk hm hn hr ht hu id ie il im in io iq ir "
    "is it je jm jo jp ke kg kh ki km kn kp kr kw ky kz la lb lc li lk lr ls lt lu lv "
    "ly ma mc md me mf mg mh mk ml mm mn mo mp mq mr ms mt mu mv mw mx my mz na nc ne "
    "nf ng ni nl no np nr nu nz om pa pe pf pg ph pk pl pm pn pr ps pt pw py qa re ro "
    "rs ru rw sa sb sc sd se sg sh si sj sk sl sm sn so sr ss st sv sx sy sz tc td tf "
    "tg th tj tk tl tm tn to tr tt tv tw tz ua ug um us uy uz va vc ve vg vi vn vu wf "
    "ws ye yt za zm zw".split())

# Countries whose market implies one published language. Multilingual markets
# (India, Pakistan, Canada, Belgium, Switzerland, ...) are deliberately absent.
_COUNTRY_LANGUAGE = {
    **dict.fromkeys("de at".split(), "de"),
    **dict.fromkeys("es mx ar co cl pe ve ec uy py bo cr pa do gt hn ni sv cu pr".split(), "es"),
    **dict.fromkeys("ae sa eg kw qa bh om jo lb sy iq ye ly tn dz ma sd ps mr".split(), "ar"),
    **dict.fromkeys("pt br".split(), "pt"),
    **dict.fromkeys("cn tw hk".split(), "zh"),
    **dict.fromkeys("us gb au nz ie gu".split(), "en"),
    "fr": "fr", "it": "it", "nl": "nl", "dk": "da", "no": "no", "se": "sv", "fi": "fi",
    "gr": "el", "ro": "ro", "hu": "hu", "pl": "pl", "cz": "cs", "sk": "sk", "ru": "ru",
    "ua": "uk", "tr": "tr", "ir": "fa", "il": "he", "th": "th", "vn": "vi", "kr": "ko",
    "jp": "ja", "id": "id", "my": "ms", "bn": "ms", "kh": "km", "la": "lo", "so": "so",
    "bd": "bn", "np": "ne", "bg": "bg", "al": "sq", "rs": "sr", "hr": "hr", "ba": "bs",
}

# Three-letter language codes (ISO 639-2/3, both bibliographic and terminology).
_ISO639_3 = {
    "ara": "ar", "ben": "bn", "zho": "zh", "chi": "zh", "ces": "cs", "cze": "cs",
    "dan": "da", "nld": "nl", "dut": "nl", "eng": "en", "fas": "fa", "per": "fa",
    "fil": "tl", "tgl": "tl", "fin": "fi", "fra": "fr", "fre": "fr", "deu": "de",
    "ger": "de", "ell": "el", "gre": "el", "guj": "gu", "heb": "he", "hin": "hi",
    "hun": "hu", "ind": None, "ita": "it", "jpn": "ja", "kan": "kn", "khm": "km",
    "kor": "ko", "lao": "lo", "msa": "ms", "may": "ms", "mal": "ml", "mar": "mr",
    "nep": "ne", "nor": "no", "pan": "pa", "pol": "pl", "por": "pt", "ron": "ro",
    "rum": "ro", "rus": "ru", "sin": "si", "slk": "sk", "slo": "sk", "som": "so",
    "spa": "es", "swa": "sw", "swe": "sv", "tam": "ta", "tel": "te", "tha": "th",
    "tur": "tr", "ukr": "uk", "urd": "ur", "vie": "vi", "alb": "sq", "sqi": "sq",
    "bul": "bg", "hrv": "hr", "srp": "sr", "bos": "bs",
    # Unsupported languages still count as language tags (reported, not guessed).
    "mkd": None, "slv": None, "isl": None, "ice": None, "afr": None, "cat": None,
}

# Widely used market abbreviations that are not ISO codes.
_MARKET_TAGS = {
    "uk": "en", "usa": "en", "lat": "es", "latam": "es", "latino": "es", "qc": "fr",
    "ksa": "ar", "uae": "ar", "gcc": "ar", "mena": "ar", "exyu": None, "ex-yu": None,
    "afr": None, "nordic": None, "scandi": None, "asia": None,
}

# "EX-YU | FILMOVI", "SERIJE [EXYU]": one audience, whose languages everybody there understands.
_EX_YUGOSLAVIA = re.compile(r"(?<![^\W\d_])ex[ -]?yu(?:goslavia)?(?![^\W\d_])")
_EX_YUGOSLAV_LANGUAGES = ("sr", "hr", "bs")

# Tags that say how a category carries languages rather than which one.
_SUBTITLE_TAGS = {"multisub", "multi-sub", "msub", "mu", "subs", "sub", "vostfr", "vost", "vose", "vo"}
_DUB_TAGS = {"vf", "vff", "vfq", "dub", "dubbed"}

_DUB_WORDS = re.compile(
    r"(?<![a-z])(?:dub|dubs|dubbed|dubbing|doblad[oa]s?|doblaje|dublaj|dublado|dublat|"
    r"synchro|synchronisiert|lektor|vf|vff|doublage|doublé)(?![a-z])|مدبلج", re.I)
_SEVERAL_WORDS = re.compile(r"\b(?:multi|dual|all languages?)")
_SUB_WORDS = re.compile(
    r"(?<![a-z])(?:sub|subs|subbed|subtitles?|subtitled|subtitulad[oa]s?|multisub|multi-sub|"
    r"napisy|vost|vostfr|vose|legendad[oa]s?|altyaz[ıi]l[ıi]|untertitel|ondertiteld|"
    r"tekstet|textad[e]?)(?![a-z])|مترجم", re.I)
# "FR - Shelter (2007) VOSTFR": the word for subtitles in the language of the copy. Titles use words
# such as "Sub" as names too, and "(ENG-SUB)" says nothing about a French copy.
_SUBTITLED_TITLE = {language: re.compile(rf"(?<![^\W\d_])(?:{words})(?![^\W\d_])", re.I) for language, words in {
    "fr": "vost(?:fr?)?|sous[- ]titr[eé]e?s?", "es": "vose|subtitulad[oa]s?", "it": "vosi|sottotitolat[oa]|sottotitoli",
    "de": "omd?u|untertitel", "pl": "napisy", "tr": "altyaz[ıi]l[ıi]"}.items()}
# "PL - BARBIE (2023) DUBBING", "AR - Case Closed Dubbed (2001)". "PL - LEKTOR (2008)" is a film of that name.
_DUBBED_TITLE = re.compile(rf"(?<![a-z])dubbed(?![a-z])|مدبلج|[(\[].*(?:{_DUB_WORDS.pattern})", re.I)
# "BG - Josephine (2013) BG AUDIO", "GR - DC League of Super-Pets (2022)GR-AUDIO"
_SPOKEN_TITLE = re.compile(r"(?<![^\W_])([a-z]{2,3})[ ._-]?audio(?![^\W_])", re.I)

# Market words for single-language countries, in English and the local spelling.
_MARKET_WORDS = {
    "de": "germany deutschland allemagne",
    "fr": "france",
    "es": "spain españa espana mexico méxico latino latinoamerica",
    "it": "italy italia",
    "pt": "portugal brazil brasil",
    "nl": "netherland netherlands nederland",
    "da": "denmark danmark",
    "no": "norway norge",
    "sv": "sweden sverige",
    "fi": "finland suomi",
    "el": "greece hellas",
    "ro": "romania românia",
    "hu": "hungary hungaria magyar magyarország",
    "pl": "poland polska polskie",
    "cs": "czechia česko",
    "ru": "russia россия",
    "uk": "ukraine україна",
    "tr": "turkey türkiye turkiye",
    "fa": "iran",
    "he": "israel",
    "th": "thailand",
    "vi": "vietnam",
    "ko": "korea",
    "ja": "japan",
    "zh": "china taiwan",
    "id": "indonesia",
    "ms": "malaysia",
    "so": "somalia",
    "bn": "bangladesh",
    "ne": "nepal",
    "ar": "egypt morocco tunisia algeria lebanon syria iraq saudi khaleeji",
    "bg": "bulgaria българия",
    "sq": "albania shqiperi shqiperia shqipëri shqipëria kosovo kosova",
    "sr": "serbia srbija",
    "hr": "croatia hrvatska",
    "bs": "bosnia bosna",
}
_MARKET_WORD_RE = [
    (code, re.compile(r"(?<![^\W\d_])(?:" + "|".join(map(re.escape, words.split())) + r")(?![^\W\d_])", re.I))
    for code, words in _MARKET_WORDS.items()
]

# Pakistan is no single-language market, so it never overrules a known language.
_PAKISTAN = re.compile(r"(?<![^\W\d_])(?:pakistani?|urdu)(?![^\W\d_])", re.I)
_PAKISTAN_TAGS = {"pk", "pak", "urd"}
_INDIA = re.compile(r"(?<![^\W\d_])(?:indian?|bollywood)(?![^\W\d_])", re.I)
# Pakistani stage plays are performed in Punjabi, mixed with Urdu.
_STAGE = re.compile(r"(?<![^\W\d_])stage(?![^\W\d_])", re.I)
# Works in these languages stand in Pakistani folders as what they are.
_AT_HOME_IN_PAKISTAN = frozenset({"ur", "pa", "hi", "tr"})

# Dubbing markets: the local audio usually replaces the original there
# (Indian-language and Somali catalogues carry dubs of foreign films too).
# Other markets (English, Nordic, Dutch, Greek, Arabic, ...) mostly subtitle.
DUBBING_LANGUAGES = frozenset("de fr es it pl ru uk hu tr cs sk fa th hi ta te ml kn mr bn pa gu so".split())

_TAG_IN_BRACKETS = re.compile(r"[\[({]\s*([^\[\](){}]{2,24}?)\s*[\])}]")
# A dash separates a tag only with spaces around it ("AT-X" is a name, not "AT").
_PREFIX_TAG = re.compile(r"^\s*([A-Za-z]{2,6})(?:\s*[|:]|\s+[-–—]\s)")
_SUFFIX_TAG = re.compile(r"(?:[|:]|\s[-–—]\s)\s*([A-Za-z]{2,6})\s*$")
_WORD_SEPARATORS = re.compile(r"\s*[/,+&]\s*")
# "(ES)" at the very end of "FR - Elite (2018) (ES)".
_COUNTRY_MARK = re.compile(r"\s*\(([A-Z]{2})\)\s*$")
# "[FRN]" or "[HIN+FRN]" behind a title.
_LETTER_MARKS = re.compile(r"[\[(][A-Z]{3}(?:\s*[+/,&|]\s*[A-Z]{3})*[\])]")

# Scripts used by a single published language, and the Arabic-script family.
_SCRIPTS = (
    ("HANGUL", "ko"), ("HIRAGANA", "ja"), ("KATAKANA", "ja"), ("THAI", "th"),
    ("HEBREW", "he"), ("GREEK", "el"), ("GURMUKHI", "pa"), ("GUJARATI", "gu"),
    ("TAMIL", "ta"), ("TELUGU", "te"), ("KANNADA", "kn"), ("MALAYALAM", "ml"),
    ("BENGALI", "bn"), ("SINHALA", "si"), ("KHMER", "km"), ("LAO", "lo"),
    ("DEVANAGARI", None), ("CJK", "zh"), ("ARABIC", "ar"),
)
_PERSIAN_LETTERS = set("پچژگکی")  # includes Farsi yeh (U+06CC); Arabic uses U+064A
_URDU_LETTERS = set("ٹڈڑںےۓ")


@dataclass(frozen=True)
class CategoryLanguage:
    """Language evidence one category name carries."""

    codes: tuple[str, ...]
    # "dub", "sub", "mixed", "market", "shared" (a market of several languages) or "fallback"
    # (a work keeps its own language).
    mode: str
    source: str  # "tag", "title_tag", "word", "field", "market", "script" or "learned"
    keeps: frozenset[str] = SUPPORTED  # with "fallback": the originals that count
    spoken: str | None = None  # with "sub": the original of a work nobody identified, "TURKISH ALBANIAN SUB"

    def gives_way_to(self, original: str | None) -> bool:
        return self.mode == "fallback" and original in self.keeps

    def of_copy(self, title: str | None) -> CategoryLanguage:
        """The same for one title, which can say itself that it was dubbed, or kept its sound and has subtitles."""
        title = title or ""
        if len(self.codes) != 1:
            return self
        words = _SUBTITLED_TITLE.get(self.codes[0])
        if words and words.search(title):
            return replace(self, mode="sub") if self.mode in {"market", "dub"} else self
        if self.mode in {"market", "mixed"}:
            spoken = {word.casefold() for word in _SPOKEN_TITLE.findall(title)}
            if _DUBBED_TITLE.search(title) or self.codes[0] in spoken | {_COUNTRY_LANGUAGE.get(word) for word in spoken}:
                return replace(self, mode="dub")
        return self

    def combine(self, original: str | None) -> list[str]:
        """Published languages for an item whose verified original is known or not."""
        codes = list(self.codes)
        original = original or self.spoken
        if self.gives_way_to(original):
            return [original]
        if self.mode == "fallback":
            return codes
        if self.mode == "shared":  # Foreign works carry subtitles there, a work from there is in its own language.
            return [original] if original in codes else [original, *codes] if original in SUPPORTED else codes
        if len(codes) > 1:
            return codes
        local = codes[0]
        if not original or original == local or original not in SUPPORTED:
            return [local]
        if self.mode == "dub":
            return [local]
        if self.mode in {"sub", "mixed"}:
            return [original, local]
        # A plain market: dubbing markets replace the original audio; the others
        # (English, Nordic, Dutch, Greek, Arabic, ...) may carry either.
        if local in DUBBING_LANGUAGES:
            return [local]
        return [original, local]


def _fold(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _pakistani(name: str) -> CategoryLanguage | None:
    folded = _fold(name)
    tagged = any(token in _PAKISTAN_TAGS for token, _where in _tokens(name))
    if not (tagged or _PAKISTAN.search(folded)) or _INDIA.search(folded):
        return None
    if _named_language(folded) and _language_word(folded) != "ur":
        return None  # "PAKISTANI PUNJABI", "TURKISH IN URDU": another language is named.
    codes = ("ur", "pa") if _STAGE.search(folded) else ("ur",)
    return CategoryLanguage(codes, "fallback", "market", _AT_HOME_IN_PAKISTAN)


def _named_language(folded: str) -> bool:
    for name in LANGUAGE_NAMES:
        if re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", folded):
            return True
    return False


def _tag_kind(token: str) -> str:
    """'language', 'country', 'both' (same meaning), 'ambiguous' or 'other'."""
    if len(token) != 2:
        return "language" if token in _ISO639_3 else "other"
    # A language reading we can never publish (Corsican "CO") leaves the country.
    country = token in _ISO3166
    language = token in _ISO639_1 and not (country and token not in SUPPORTED)
    if language and country:
        same = _COUNTRY_LANGUAGE.get(token) == token or (token not in SUPPORTED and token not in _COUNTRY_LANGUAGE)
        return "both" if same else "ambiguous"
    return "language" if language else "country" if country else "other"


def _tokens(name: str) -> list[tuple[str, str]]:
    """Candidate tags with their position; prefix/suffix tags must be capitals."""
    found: list[tuple[str, str]] = []
    for match in _TAG_IN_BRACKETS.finditer(name):
        inner = match.group(1)
        if not inner.isupper():
            continue
        for part in _WORD_SEPARATORS.split(inner):
            found.append((part.strip().casefold(), "bracket"))
    for pattern, where in ((_PREFIX_TAG, "prefix"), (_SUFFIX_TAG, "suffix")):
        match = pattern.search(name)
        if match and match.group(1).isupper():
            found.append((match.group(1).casefold(), where))
    return found


def _script_language(name: str) -> str | None:
    counts: Counter[str] = Counter()
    for char in name:
        if not char.isalpha():
            continue
        try:
            label = unicodedata.name(char)
        except ValueError:
            continue
        for script, _code in _SCRIPTS:
            if label.startswith(script) or (script == "CJK" and "IDEOGRAPH" in label):
                counts[script] += 1
                break
    if not counts:
        return None
    script, count = counts.most_common(1)[0]
    if count < 2:
        return None
    if script == "ARABIC":
        letters = set(name)
        if letters & _URDU_LETTERS:
            return "ur"
        if letters & _PERSIAN_LETTERS:
            return "fa"
        return "ar"
    if script == "CJK" and (counts["HIRAGANA"] or counts["KATAKANA"]):
        return "ja"
    return dict(_SCRIPTS)[script]


def _mode(folded: str, tag_mode: str | None) -> str:
    dub = bool(_DUB_WORDS.search(folded)) or tag_mode == "dub"
    sub = bool(_SUB_WORDS.search(folded)) or tag_mode == "sub"
    return "mixed" if dub and sub else "dub" if dub else "sub" if sub else "market"


class CategoryLanguageResolver:
    """Reads one provider's category names with that provider's tag convention."""

    def __init__(self, category_names: Iterable[str] = ()):
        category_names = list(category_names)
        kinds: dict[str, str] = {}
        for name in set(filter(None, category_names)):
            for token, _where in _tokens(name):
                kinds[token] = _tag_kind(token)
        language_only = sum(kind == "language" for kind in kinds.values())
        country_only = sum(kind == "country" for kind in kinds.values())
        # Only a provider that never writes a language-only tag reads an
        # ambiguous tag (AR, PA, SV ...) as a country.
        self.country_convention = language_only == 0 and country_only >= 3
        self.names = sorted(set(filter(None, category_names)))
        self._cache: dict[str, CategoryLanguage | None] = {}
        self._words: dict[str, CategoryLanguage | None] = {}

    def _tag_code(self, token: str) -> tuple[bool, str | None, str | None]:
        """(is a tag, supported code or None, implied mode)."""
        if token in _SUBTITLE_TAGS:
            return True, None, "sub"
        if token in _DUB_TAGS:
            return True, ("fr" if token.startswith("vf") else None), "dub"
        if token in _MARKET_TAGS:
            return True, _MARKET_TAGS[token], None
        if len(token) == 3 and token in _ISO639_3:
            return True, _ISO639_3[token], None
        kind = _tag_kind(token)
        if kind == "other":
            return False, None, None
        if kind == "country" or (kind == "ambiguous" and self.country_convention):
            code = _COUNTRY_LANGUAGE.get(token)
        else:
            code = token
        return True, (code if code in SUPPORTED else None), None

    def resolve(self, category_name: str | None) -> CategoryLanguage | None:
        if not category_name:
            return None
        if category_name in self._cache:
            return self._cache[category_name]
        result = self._resolve(category_name)
        if len(self._cache) < 20_000:
            self._cache[category_name] = result
        return result

    def words(self, name: str | None) -> CategoryLanguage | None:
        """Every language a folder of movies names in words: "ENGLISH | ARABIC SUBTITLES"."""
        name = name or ""
        if name not in self._words:
            language, codes = normalize_languages((), name)
            self._words[name] = None if language == "und" else CategoryLanguage(
                tuple(codes), _mode(_fold(name), None), "word")
        return self._words[name]

    def named(self, name: str | None) -> CategoryLanguage | None:
        """The one language a folder of shows names in words: "SUN TAMIL", "Zee5 Series - Hindi".

        "ENGLISH | NETFLIX" says nothing: those folders hold the originals of
        every country. Neither does a folder of several languages ("Hindi /
        Gujrati"), or one whose tag names another ("SOMALIA TURKISH SERIES [SO]").
        """
        folded = _fold(name or "")
        code = _language_word(folded)
        if (code is None or code == "en" or code not in SUPPORTED or _pakistani(name) is not None
                or _SEVERAL_WORDS.search(folded)
                or any(language_word(word) not in (None, code) for word in re.findall(r"[^\W\d_]{4,}", folded))):
            return None
        for token, _where in _tokens(name):
            is_tag, tagged, _implied = self._tag_code(token)
            if is_tag and tagged and tagged != code:
                return None
        return CategoryLanguage((code,), _mode(folded, None), "word")

    def _resolve(self, name: str) -> CategoryLanguage | None:
        folded = _fold(name)
        pakistani = _pakistani(name)
        if pakistani is not None:
            return pakistani
        if _named_language(folded):
            return None  # Language words are build_vod_catalogs' evidence.
        codes: list[str] = []
        tag_mode = None
        for token, _where in _tokens(name):
            is_tag, code, implied = self._tag_code(token)
            if not is_tag:
                continue
            tag_mode = tag_mode or implied
            if code and code not in codes:
                codes.append(code)
        if codes:
            return CategoryLanguage(tuple(codes), _mode(folded, tag_mode), "tag")
        if _EX_YUGOSLAVIA.search(folded):
            return CategoryLanguage(_EX_YUGOSLAV_LANGUAGES,
                                    "dub" if _mode(folded, tag_mode) == "dub" else "shared", "market")
        for code, pattern in _MARKET_WORD_RE:
            if pattern.search(folded) and code not in codes:
                codes.append(code)
        if len(codes) == 1:
            return CategoryLanguage(tuple(codes), _mode(folded, tag_mode), "market")
        if codes:
            return None  # Two markets in one name say nothing about audio.
        script = _script_language(name)
        if script:
            return CategoryLanguage((script,), _mode(folded, tag_mode), "script")
        return None


_TITLE_PREFIX = re.compile(r"^\s*([A-Za-z]{2,4})(?:-\[[^\]]{1,12}\])?\s*[-|:]\s")
# "|EN| Film", "\u2503EN\u2503 Film", "[EN] Film", "4K-EN - Film", "AR-SUBS - Film".
_WRAPPED_PREFIX = re.compile(r"^\s*(?:[|\u2502\u2503\u2551]\s*([A-Z]{2,4})\s*[|\u2502\u2503\u2551]|\[([A-Z]{2,4})\])\s*(?=\S)")
_COMPOUND_PREFIX = re.compile(r"^\s*(?:(?:4K|8K|UHD|FHD|HD)-)?([A-Z]{2,4}(?:-[A-Z]{1,5}){0,2})(?:-(?:4K|HDR))*\s+[-|:]\s")


def _code_and_name(title: str) -> tuple[str | None, str]:
    """A title without the short code in front of it: ("eng", "Beast (2022)") for "ENG - Beast (2022)"."""
    for pattern in (_TITLE_PREFIX, _WRAPPED_PREFIX, _COMPOUND_PREFIX):
        if match := pattern.match(title):
            return next(value for value in match.groups() if value).casefold(), title[match.end():]
    return None, title


def title_code(title: str | None) -> str | None:
    """The short code in front of a title, in small letters: "eng" for "ENG - Beast (2022)"."""
    return _code_and_name(title or "")[0]


def _abbreviation_languages(token: str) -> set[str]:
    """Languages whose name the code abbreviates: same first letter, letters in order."""
    found = set()
    for name, code in LANGUAGE_NAMES.items():
        if name[0] != token[0] or code not in SUPPORTED:
            continue
        rest = iter(name[1:])
        if all(letter in rest for letter in token[1:]):
            found.add(code)
    return found


def _language_words(folded: str) -> set[str]:
    return {code for name, code in LANGUAGE_NAMES.items()
            if re.search(rf"(?<![a-z]){re.escape(name)}(?![a-z])", folded)}


def _language_word(folded: str) -> str | None:
    found = _language_words(folded)
    return found.pop() if len(found) == 1 else None


class ProviderLanguageProfile:
    """One provider's language conventions, learned in a single pass.

    Besides category names, many panels put a short code in front of every
    title ("DE - Avatar", "AR - Lingaa", "TM - Jailer"). The profile turns on
    title codes only for a provider that uses them on most titles, then
    resolves each code from that provider's own evidence, in this order:

    1. the categories the code appears in ("GR" titles sit in "GREECE [GR]");
    2. a standard language code or market abbreviation ("DE", "ENG", "LAT");
    3. an abbreviation of a language name ("TM" Tamil, "MA" Malayalam, "PB"
       Punjabi), checked against the verified original languages of its titles;
    4. the verified original language of the code's titles, when one non-English
       language clearly dominates ("IN" titles are mostly Hindi films).

    A code that is the provider's own tag for a language the catalogue cannot
    publish ("IS" in "ICELAND [IS]") stays unknown rather than guessed.

    A code can mean something else in one folder: "BG" is Bengali and "GR"
    Gujarati in "VOD - INDIA". Such a folder has to show it (``_learn_in_folder``).

    A provider with title codes can also write behind a title where the work was
    made: "FR - Elite (2018) (ES)" is the French copy of a Spanish show. Its
    identified titles prove that (``marks_countries``); else "(ES)" stays the
    language.

    Behind a title a provider can also shorten languages in its own way: "[FRN]",
    "[JAP]", "[TAG]". Its identified titles prove those as well (``title_marks``).

    Codes it cannot resolve are reported for the second, assisted stage.
    """

    MIN_PREFIX_SHARE = 0.3
    MIN_CODE_ITEMS = 20
    MIN_LEARNED_ITEMS = 30
    DOMINANT_SHARE = 0.8
    LEARNED_SHARE = 0.7
    MIN_FOLDER_SHOWS = 10
    MIN_MARKED_ITEMS = 5

    def __init__(self, category_names: Iterable[str] = (),
                 observations: Iterable[tuple[str, str | None, str | None]] = (),
                 doubtful_english: Mapping[str, int] = {}):
        """``doubtful_english``: how many shows of a folder are English only by a match that proves little."""
        observations = list(observations)
        self.doubtful_english = doubtful_english
        names = list(category_names) + [category or "" for _title, category, _original in observations]
        self.categories = CategoryLanguageResolver(names)
        self.title_codes: dict[str, str | None] = {}
        self.code_counts: Counter[str] = Counter()
        self.folder_codes: dict[tuple[str, str], str] = {}
        self.marks_countries = False
        coded = 0
        by_category: dict[str, Counter[str]] = {}
        by_original: dict[tuple[str, str], Counter[str]] = {}
        self.folder_originals: dict[str, Counter[str]] = {}
        for title, category, original in observations:
            if original in SUPPORTED:
                self.folder_originals.setdefault(category or "", Counter())[original] += 1
            token = title_code(title)
            if token is None:
                continue
            coded += 1
            self.code_counts[token] += 1
            by_category.setdefault(token, Counter())[category or ""] += 1
            if original in SUPPORTED:
                by_original.setdefault((token, category or ""), Counter())[original] += 1
        self.title_marks = self._learn_marks(observations)
        self.uses_title_codes = bool(observations) and coded / len(observations) >= self.MIN_PREFIX_SHARE
        if not self.uses_title_codes:
            return
        in_folder = {key: code for key, originals in by_original.items()
                     if (code := self._learn_in_folder(*key, originals))}
        for token, folders in by_category.items():
            if folders.total() < self.MIN_CODE_ITEMS:
                continue
            # A folder with its own meaning says nothing about the code elsewhere.
            others = Counter({name: seen for name, seen in folders.items() if (token, name) not in in_folder})
            if others.total() >= self.MIN_CODE_ITEMS:
                folders = others
            originals = sum((by_original.get((token, name), Counter()) for name in folders), Counter())
            self.title_codes[token] = self._learn(token, folders.total(), folders, originals)
        for token, code in self.title_codes.items():  # "FR-HDR" without evidence of its own: "FR"
            if code is None and "-" in token:
                self.title_codes[token] = self.title_codes.get(token.split("-")[0])
        self.folder_codes.update((key, code) for key, code in in_folder.items() if code != self.title_codes.get(key[0]))
        marked = [_COUNTRY_LANGUAGE[country] == original for title, _category, original in observations
                  if original in SUPPORTED and (country := self._country_mark(title)) in _COUNTRY_LANGUAGE]
        self.marks_countries = (len(marked) >= self.MIN_LEARNED_ITEMS
                                and sum(marked) >= self.DOMINANT_SHARE * len(marked))

    def _category_code(self, name: str) -> str | None:
        resolved = self.categories.resolve(name)
        if resolved is not None and resolved.mode != "fallback":
            return resolved.codes[0] if len(resolved.codes) == 1 else None
        return _language_word(_fold(name)) if name else None

    def _learn(self, token: str, count: int, categories: Counter[str], originals: Counter[str]) -> str | None:
        votes: Counter[str] = Counter()
        own_tag = 0
        for name, seen in categories.items():
            if any(tag == token for tag, _where in _tokens(name)):
                own_tag += seen  # "BG" titles in "BULGARIA FILM [BG]": the same market tag.
            code = self._category_code(name)
            if code:
                votes[code] += seen
        if votes:
            code, seen = votes.most_common(1)[0]
            if seen >= self.DOMINANT_SHARE * count:
                return code
        is_tag, static, _mode = self.categories._tag_code(token)
        if static and (token in _ISO639_1 or token in _ISO639_3 or token in _MARKET_TAGS):
            return static
        if own_tag >= self.DOMINANT_SHARE * count:
            return None  # The provider's own tag for a language we cannot publish.
        verified = sum(originals.values())
        # A provider's own abbreviation of a language name ("TM" Tamil,
        # "MA" Malayalam, "PB" Punjabi), checked against its titles.
        candidates = _abbreviation_languages(token)
        if candidates:
            ranked = sorted(candidates, key=lambda code: (-originals[code], code))
            best = ranked[0]
            if len(candidates) == 1 and verified < self.MIN_LEARNED_ITEMS:
                return best
            if verified and originals[best] >= 0.1 * verified:
                return best
        if verified >= self.MIN_LEARNED_ITEMS:
            code, seen = originals.most_common(1)[0]
            if code != "en" and seen >= self.LEARNED_SHARE * verified:
                return code
        return None

    def _learn_marks(self, observations) -> dict[str, str]:
        """Three letters behind titles that no standard knows, and the language they stand for.

        They have to abbreviate the language's name, and nearly all identified
        titles that carry nothing else in the bracket were made in it.
        """
        originals: dict[str, Counter[str]] = {}
        for title, _category, original in observations:
            for mark in _LETTER_MARKS.findall(title or "") if original else ():
                if len(mark) == 5 and language_word(mark[1:-1]) is None:
                    originals.setdefault(mark[1:-1], Counter())[original] += 1
        return {token: code for token, seen in originals.items() if seen.total() >= self.MIN_MARKED_ITEMS
                for code in _abbreviation_languages(token.casefold()) - {"en"}
                if seen[code] >= self.DOMINANT_SHARE * seen.total()}

    def _learn_in_folder(self, token: str, folder: str, originals: Counter[str]) -> str | None:
        """The language a code stands for in one folder, whatever it means elsewhere.

        Only a folder that names no language itself can say so. The code has to
        abbreviate the language's name, and most of the folder's identified
        titles with that code must have been made in it. English never counts:
        films made in English stand in the folders of every language.
        """
        candidates = _abbreviation_languages(token) - {"en"}
        if (not candidates or originals.total() < self.MIN_LEARNED_ITEMS
                or self.categories.resolve(folder) is not None or _named_language(_fold(folder))
                or any(tag == token for tag, _where in _tokens(folder))):
            return None
        code = max(sorted(candidates), key=lambda language: originals[language])
        return code if 2 * originals[code] > originals.total() else None

    def resolve(self, title: str | None, category_name: str | None) -> CategoryLanguage | None:
        token = title_code(title) if self.uses_title_codes else None
        code = (self.folder_codes.get((token, category_name or "")) or self.title_codes.get(token)) if token else None
        if code:
            folded = _fold(category_name or "")
            mode = _mode(folded, None)
            others = _language_words(folded) - {code} if mode == "sub" else ()
            return CategoryLanguage((code,), mode, "title_tag", spoken=next(iter(others)) if len(others) == 1 else None)
        return self.categories.resolve(category_name)

    def _country_mark(self, title: str | None) -> str | None:
        """The country behind a title that carries one of the provider's codes in front."""
        match = _COUNTRY_MARK.search(title or "")
        if match is None or title_code(title) not in self.title_codes:
            return None
        country = match.group(1).casefold()
        return "gb" if country == "uk" else country if country in _ISO3166 else None

    def read_title(self, title: str | None) -> tuple[str | None, str | None]:
        """A title in the spelling everybody reads, and the language of the country it was made in.

        "Rose [HIN+FRN]" becomes "Rose [HIN+fr]". "FR - Elite (2018) (ES)" loses
        the country, which is Spanish. Both lose the provider's code in front:
        "AR - Pan (2015)" is the film Pan, not something in Punjabi ("pan").
        """
        title = title or ""
        if self.title_marks:
            title = _LETTER_MARKS.sub(lambda mark: re.sub(
                "[A-Z]{3}", lambda token: self.title_marks.get(token[0], token[0]), mark[0]), title)
        country = self._country_mark(title) if self.marks_countries else None
        if country:
            title = _COUNTRY_MARK.sub("", title)
        code, name = _code_and_name(title)
        return name if code in self.title_codes else title, _COUNTRY_LANGUAGE.get(country)

    def show_folder(self, category_name: str | None) -> CategoryLanguage | None:
        """What a folder of shows says when neither a tag nor the title does."""
        named = self.categories.named(category_name)
        if named is not None or self.uses_title_codes:
            return named
        originals = self.folder_originals.get(category_name or "", Counter())
        code, seen = originals.most_common(1)[0] if originals else (None, 0)
        certain = originals.total() - self.doubtful_english.get(category_name or "", 0)
        if (category_name and code != "en" and certain >= self.MIN_FOLDER_SHOWS
                and seen >= self.DOMINANT_SHARE * certain and 2 * seen > originals.total()):
            return CategoryLanguage((code,), "fallback", "learned")
        return None

    def unresolved(self) -> dict[str, list]:
        """Codes and category names the first stage could not place."""
        return {
            "titleCodes": sorted((token.upper(), self.code_counts[token])
                                 for token, code in self.title_codes.items() if code is None),
            "categories": unresolved_tags(self.categories_seen),
        }

    @property
    def categories_seen(self) -> list[str]:
        return list(self.categories.names)


@lru_cache(maxsize=1)
def _default_resolver() -> CategoryLanguageResolver:
    return CategoryLanguageResolver()


def category_language(category_name: str | None,
                      resolver: CategoryLanguageResolver | None = None) -> CategoryLanguage | None:
    return (resolver or _default_resolver()).resolve(category_name)


def unresolved_tags(category_names: Iterable[str]) -> list[str]:
    """Category names with a tag-like token that maps to no published language."""
    resolver = CategoryLanguageResolver(category_names)
    output = []
    for name in sorted(set(filter(None, category_names))):
        if resolver.resolve(name) is None and not _named_language(_fold(name)):
            if any(resolver._tag_code(token)[0] for token, _ in _tokens(name)):
                output.append(name)
    return output


def unpublished_folders(category_names: Iterable[str]) -> set[str]:
    """Folders whose tag stands for a language the lists cannot show: "ICELAND SERIES [IS]"."""
    return {name for name in unresolved_tags(category_names) if not _SEVERAL_WORDS.search(_fold(name))}
