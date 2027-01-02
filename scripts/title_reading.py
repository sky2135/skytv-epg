"""Read the name of a movie, a show or an episode the way any provider may write it.

"EN ★ MaXXXine - 2024", "D+ - Legion (2017) (US) S01 E02", "4K-AMZ - The Idea of You (2024)", "Der.Pate.1972.1080p.mkv"
and "Kurtlar Vadisi 1. Sezon 2. Bölüm" hold a name and a lot around it: a language, a service, the picture, the year,
the place among the episodes. ``vod_title_cleanup`` reads what our own servers write, from fixed lists of labels, and
each change there makes the daily build look up every title again. This module reads a list that nobody has seen before.

A name is cut into pieces where a bar, a star, a dash between spaces or a bracket stands, and every piece is asked what
it is. What is left is the name. Three things settle what a piece alone can't say:

* ``Habits``: what a list puts in front of many different names is a label, whether anybody knows it or not ("QXA - ").
  What it puts there once is part of a name ("Rebel Moon - Part One").
* ``Reading.others``: the other names that a title can have, such as the whole of "IT: Chapter Two" and each half of
  "Le Parrain (The Godfather)". Who knows the works picks the right one (``title_store``).
* the kind of the entry. An M3U playlist writes its episodes one by one, and "Episode 4" of a movie is part of its name.

No provider is named here. The words for "season" and "episode" come from some forty languages.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from datetime import date
from functools import lru_cache
import html
import re
from typing import NamedTuple
import unicodedata

try:
    from . import adult_folders
    from .category_language import _ISO639_1, _ISO639_3, _ISO3166, _MARKET_TAGS
    from .build_vod_catalogs import LANGUAGE_NAMES
    from .channel_countries import _BY_NAME
    from .list_language import NATIVE, words
    from .vod_series_language import language_word
    from .vod_title_cleanup import COPY_WORDS, PART_WORDS, RELEASE_WORD
except ImportError:
    import adult_folders
    from category_language import _ISO639_1, _ISO639_3, _ISO3166, _MARKET_TAGS
    from build_vod_catalogs import LANGUAGE_NAMES
    from channel_countries import _BY_NAME
    from list_language import NATIVE, words
    from vod_series_language import language_word
    from vod_title_cleanup import COPY_WORDS, PART_WORDS, RELEASE_WORD

LONGEST = 500  # characters that are looked at

# --- Characters --------------------------------------------------------------
_INVISIBLE = re.compile("[\u00ad\u200b\u200e\u200f\u202a-\u202e\u2060-\u2069\ufe00-\ufe0f\ufeff]")
_FLAG = re.compile("([\U0001f1e6-\U0001f1ff])([\U0001f1e6-\U0001f1ff])")
_FLAG_OF_A_NATION = re.compile("\U0001f3f4[\U000e0020-\U000e007f]+")  # England, Scotland and Wales
# "ᵁᴴᴰ", "⁴ᴷ". A raised digit alone belongs to the name: "Alien³".
_RAISED = re.compile("(?=[\u00b2\u00b3\u00b9\u2070-\u2079]*[\u02b0-\u02b8\u02e0-\u02e4\u1d2c-\u1d6a\u1d9b-\u1dbf\u2c7d])"
                     "[\u00b2\u00b3\u00b9\u2070-\u2079\u02b0-\u02b8\u02e0-\u02e4\u1d2c-\u1d6a\u1d9b-\u1dbf\u2c7d]{2,}")
_PART_OF_A_NAME = frozenset("°©®™№℃℉")
_BARS = frozenset("|¦│┃║")
_ORNAMENT = re.compile(r"(?:(?<=\s)|^)[•·»«›‹*=~>#]+(?=\s)|(?<=\s)[•·»«›‹*=~>]+$")
# UTF-8 that somebody read as Latin letters, or as an old Mac's: "PelÃ­culas", "PEL√çCULAS".
_GARBLED = {"cp1252": re.compile("[ÃÂÐÑØÙÎÏåäæçèéàáâ][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc"
                                 "\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]"),
            "mac_roman": re.compile("√[^\\s\\w]|√[äåçéèêëíìîïñóòôöõúùûüßæøÄÅÇÉÑÖÜ]|¬[^\\s\\w]")}


# "BGAUDiO", but "Claudio" is a name.
_GLUED_SOUND = re.compile(r"(?<![^\W_])(?!claudio)([a-z]{2,3})(?=audio(?![^\W_]))", re.I)


def _repaired(text: str) -> str:
    for encoding, garbled in _GARBLED.items():
        if garbled.search(text):
            try:
                return text.encode(encoding).decode("utf-8")
            except UnicodeError:
                continue
    return text


def plain(text: str) -> str:
    """The text with plain letters, and a bar for every sign that lists put between the parts of a title."""
    text = text[:LONGEST]
    if "&" in text:
        text = html.unescape(text)
    if not text.isascii():
        text = _INVISIBLE.sub("", _repaired(text)).replace("\U0001f51e", " [18+] ")
        text = _FLAG.sub(lambda flag: " [" + "".join(chr(ord(letter) - 0x1F1A5) for letter in flag.groups()) + "] ", text)
        text = _FLAG_OF_A_NATION.sub(" [GB] ", text)
        text = _RAISED.sub(lambda raised: f" [{unicodedata.normalize('NFKC', raised[0]).upper()}] ", text)
        text = unicodedata.normalize("NFKC", text)
        text = "".join("|" if letter in _BARS or unicodedata.category(letter) in ("So", "Co", "Cn", "Cs")
                       and letter not in _PART_OF_A_NAME else letter for letter in text)
    return " ".join(_ORNAMENT.sub("|", _GLUED_SOUND.sub(r"\1 ", text)).split())


# --- What a word can be ------------------------------------------------------
PLACE, PICTURE, SOUND, SERVICE, SORT, EXTRA, NUMBER = "place picture sound service sort extra number".split()
_LOOKS = rf"(?:{RELEASE_WORD}|HQ\d{{3,4}}p?|\d{{3,4}}p)"
_RELEASE, _LOOKS_AT_THE_END = re.compile(_LOOKS, re.I), re.compile(rf"(?<![^\W_]){_LOOKS}$", re.I)
_SOUNDS = frozenset((
    "audio dub dubs dubbed dubbing dublado dublat doblada doblado sub subs subbed subtitle subtitles subtitled subtitulada "
    "subtitulado legendado legendada legenda napisy lektor vost vostfr vosta vose vosi vo vos vf vff vfq vfi vfstfr truefrench "
    "multi multisub multisubs multiaudio multilang multilanguage dual dualaudio original org voiceover ondertiteld gesproken "
    "nlgesproken untertitel omu synchro altyazili altyazılı dublaj dublajli titulky dabing szinkron szinkronos feliratos "
    "tekstet undertekster undertexter مترجم مترجمة مدبلج مدبلجة msub msubs esub esubs").split())
_SERVICES = frozenset((
    "nf netflix amz amzn amazon prime d+ dsnp disney disney+ disneyplus hbo hbomax hmax max hulu atv+ atvp appletv+ a+ pmt+ "
    "pmtp p+ paramount+ stz starz sho showtime pcok peacock vix vix+ cr crunchyroll shahid osn osn+ zee5 sonyliv hotstar jio "
    "jiohotstar viki disc+ discovery+ canal+ rakuten mubi viaplay skyshowtime movistar+ globoplay star+ clarotv tubi roku "
    "blutv exxen gain puhutv tod bein watchit viu iqiyi wetv joyn videoland npo streamz voyo antena").split())
_SORTS = frozenset((
    "vod vods movie movies film films filme filmes series serie serien séries serial seriale tv tvshow tvshows cinema kino "
    "pelicula peliculas película películas فيلم افلام أفلام مسلسل مسلسلات фильм фильмы сериал сериалы").split())
_EXTRAS = frozenset((
    "top new vip trend trending best kids xxx 3d hdr imdb live full complete extended extendida uncut unrated remastered "
    "version edition cut director's directors theatrical backup tmp ai").split())
# A word that is also a name on its own, and the sign that it is meant as a label: capitals only.
_MARKETS = frozenset(_MARKET_TAGS) | {"ex", "exyu", "lat", "nor", "scan", "sca", "afr", "som", "sth", "alb", "sub", "esp", "ksa"}
_WORD_BREAK = re.compile(r"[\s/,&_]+|(?<=\w)[-.+](?=\w)|(?<=[^\W\d_])\+$")


@lru_cache(maxsize=65536)
def _sort_of(word: str, is_bracketed: bool) -> str | None:
    """What a label's word tells, or nothing if it is no word of a label."""
    plain = word.casefold().strip(".:;!'\"*")
    if not plain:
        return EXTRA
    if word == "xXx":  # Three ordinary films are written so, and what is for adults is "XXX".
        return None
    if plain in _SERVICES:
        return SERVICE
    if plain in _SOUNDS:
        return SOUND
    if _RELEASE.fullmatch(plain):
        return PICTURE
    if plain in _SORTS:
        return SORT
    is_written_as_code = word.isupper() or is_bracketed and len(plain) < 4
    if len(plain) == 2 and is_written_as_code and (plain in _ISO639_1 or plain in _ISO3166 or plain in _MARKETS):
        return PLACE
    if len(plain) in (3, 4) and is_written_as_code and (plain in _ISO639_3 or plain in _MARKETS or language_word(plain)):
        return PLACE
    if len(plain) > 3 and (language_word(plain) or plain in _BY_NAME or plain in _MARKETS) or "".join(words(plain)) in NATIVE:
        return PLACE
    if plain in _EXTRAS or re.fullmatch(r"\+\d\d|\d\d\+", plain) or adult_folders.says_adult(plain):
        return EXTRA
    if plain.isdigit() and len(plain) < 4:
        return NUMBER
    return None


def _words(text: str) -> list[str]:
    return [word for word in _WORD_BREAK.split(text) if any(map(str.isalnum, word))]


@lru_cache(maxsize=65536)
def told_by(text: str, is_bracketed: bool = False) -> frozenset[str]:
    """What a piece tells about the copy; nothing if it is, or holds, a name."""
    text = text.strip(" -–—_:.")
    if text.casefold() in _SERVICES:
        return frozenset((SERVICE,))
    told = {_sort_of(word, is_bracketed) for word in _words(text)}
    if SOUND not in told and _RELEASE.fullmatch(text):  # "WEB-DL", but not "Multi Audio"
        return frozenset((PICTURE,))
    if None in told or NUMBER in told and not told - {NUMBER, PLACE, SERVICE}:  # "TN 07 AL", "11 22 63"
        return frozenset()
    return frozenset(told - {NUMBER})  # type: ignore[arg-type]


def says_nothing(label: str) -> bool:
    """Whether a label is a rating, a year or a kind of films."""
    return bool(_RATING.fullmatch(label) or _YEARS.fullmatch(label)) or label.casefold() in _GENRES or all(
        word.casefold() in _GENRES for word in _words(label))


def words_of(label: str, *sorts: str) -> list[str]:
    """The words of a label that tell one of these: "4K" of "4K-AMZ" for the picture."""
    return [word for word in _words(label) if _sort_of(word, True) in sorts]


def _is_label(text: str, is_bracketed: bool = False) -> bool:
    return bool(told_by(text, is_bracketed))


def _is_code(label: str) -> bool:
    """Whether a label stands for itself wherever it is: "EN", "D+" and "VOD", but not "Norway" or "New"."""
    return label.isupper() and len(label) <= 8 and bool(told_by(label) - {EXTRA})


# --- The year ----------------------------------------------------------------
_YEAR = r"(?:19|20)\d\d"
# "2021", "2019-2022", "2019-", "TV Series 2019–2022", "2021-05-03"
_YEARS = re.compile(rf"(?:(?:tv\s+)?(?:mini\s*)?series?\s+)?({_YEAR})(?:\s*[-–—/]\s*(?:{_YEAR}|\d\d|present|now)?"
                    rf"|[-./]\d\d?[-./]\d\d?)?", re.I)
_YEAR_BEHIND = re.compile(rf"(?<=\S)(?:\s*[-–—,:_]+\s*|[\s_]+)({_YEAR})(?:\s*[-–—]\s*(?:{_YEAR})?)?$")
# "Bring Me a Skin for Dancing in 2024": a number that the words in front of it ask for.
_ASKS_FOR_NUMBER = re.compile(r"(?:^|\s)(?:of|in|im|year|since|until|before|after|from|to|no|nr|part|von|en|del|anno|an)\.?\s*$", re.I)


def _can_be_year(year: str) -> bool:
    return int(year) <= date.today().year + 1


# --- Seasons and episodes ----------------------------------------------------
_SEASON = (r"(?:seasons?|saisons?|temporadas?|temp|staffeln?|stagion[ei]|sezon(?:ul|[aiu])?|seizoen(?:en)?|s[äa]songe?r?|s[æa]e?son|"
           r"sesong|kausi|évad|evad|[řr]ada|s[ée]ri[ea]s?|сезон[аи]?|σεζ[όο]ν|κ[ύυ]κλο[ςσ]|(?:ال)?موسم|עונה|فصل|시즌|シーズン|"
           r"सी[जज़]़?न|சீசன்|sesson|seson|seasson)")
_EPISODE = (r"(?:[ée]pisodes?|epis[oó]dios?|epizod[aey]?|epiz[óo]d|epizodi|episodi|episodul|eps?|folgen?|teil|odcin(?:ek|ki)|odc|"
            r"cap[íi]tulos?|cap|aflevering(?:en)?|afl|avsnitt|afsnit|jakso|d[íi]l|diel|rész|b[öo]l[üu]m|сери[яи]|серія|эпизод|"
            r"епизод|епізод|выпуск|επεισ[όο]διο|(?:ال)?حلقة|פרק|قسمت|에피소드|エピソード|एपिसोड)")
_GAP = r"[\s._:,|/#·-]*"
_STARTS = r"(?<![^\W_])(?<!['’])"
_ENDS = r"(?![^\W_])"
# "S01E02", "S1 Ep2", "S01 - E02", "S01.E02", "T01E02", "S01E01-E03", "1x02"
_PLACE_SHORT = re.compile(
    rf"{_STARTS}(?:s|t|ts|se)\s?(?P<season>\d{{1,4}}){_GAP}(?:eps?|e|cap|c|x)[\s.]?(?P<episode>\d{{1,4}})"
    rf"(?:\s*[-&+,]?\s*(?:ep|e)[\s.]?(?P<last>\d{{1,4}})|-(?P<until>\d{{1,4}}))?{_ENDS}", re.I)
_PLACE_CROSS = re.compile(rf"{_STARTS}(?P<season>\d{{1,2}})x(?P<episode>\d{{2,4}})(?:-(?:\d{{1,2}}x)?(?P<last>\d{{2,4}}))?{_ENDS}", re.I)
# "Season 1 Episode 2", "1. Sezon 2. Bölüm", "1 сезон 2 серия", "الموسم 1 الحلقة 2", "第1季第2集"
_PLACE_WORDS = re.compile(
    rf"{_STARTS}(?:{_SEASON}{_GAP}(?P<season>\d{{1,4}})|(?P<before>\d{{1,3}})(?:st|nd|rd|th|ª|º|η)?[\s.]*{_SEASON}){_ENDS}"
    rf"{_GAP}(?:{_STARTS}(?:{_EPISODE}|e){_GAP}(?P<episode>\d{{1,4}})|(?P<number>\d{{1,4}})[\s.]*{_EPISODE}){_ENDS}", re.I)
_PLACE_CHINESE = re.compile(r"第\s*(?P<season>\d{1,3})\s*季\s*(?:第\s*(?P<episode>\d{1,4})\s*[集话話回])?")
_PLACES = (_PLACE_SHORT, _PLACE_WORDS, _PLACE_CROSS, _PLACE_CHINESE)
# The episode alone: "EP 02", "Folge 5", "5. Bölüm", "E05"
_EPISODE_ALONE = re.compile(
    rf"{_STARTS}(?:{_EPISODE}{_GAP}(?P<episode>\d{{1,4}})|e(?P<short>\d{{1,4}})|(?P<number>\d{{1,4}})[\s.]*{_EPISODE}"
    rf"|第\s*(?P<chinese>\d{{1,4}})\s*[集话話回]){_ENDS}", re.I)
# The season alone: "Season 2", "S02", "2. Sezon", "S01-S05", "Complete Season 1", "Staffel 1-3", "(5 Seasons)"
_SEASON_ALONE = re.compile(
    rf"{_STARTS}(?:(?:complete|the\s+complete|full)\s+)?(?:{_SEASON}{_GAP}(?P<season>\d{{1,4}})|s(?P<short>\d{{1,2}})"
    rf"|(?P<number>\d{{1,2}})(?:st|nd|rd|th|ª|º)?[\s.]*{_SEASON})"
    rf"(?:\s*(?:[-–—&+]|to|bis|a|à)\s*(?:{_SEASON}\s*|s)?(?P<last>\d{{1,2}}))?{_ENDS}(?:\s*(?:complete|completa|complète|komplett))?", re.I)


class Place(NamedTuple):
    """Where an entry stands in its show."""
    season: int | None = None
    episode: int | None = None
    last: int | None = None  # of several episodes or seasons


def _place(text: str, is_episode: bool) -> tuple[Place, int, int] | None:
    """The season and episode that a text names, and where that stands."""
    for pattern in _PLACES:
        if found := pattern.search(text):
            named = found.groupdict()
            season = named["season"] or named.get("before")
            episode = named["episode"] or named.get("number")
            last = named.get("last") or named.get("until")
            first, until = int(episode) if episode else None, int(last) if last else None
            if until is not None and (first is None or not first < until <= first + 60):
                until = None
            return Place(int(season), first, until), *found.span()
    if is_episode and (found := _EPISODE_ALONE.search(text)):
        return Place(None, int(next(filter(None, found.groups())))), *found.span()
    return None


# --- Identifiers -------------------------------------------------------------
_TMDB = re.compile(r"[\[({]?\s*\b(?:tmdb|themoviedb)(?:[\s_-]?id)?[\s:=_-]*(\d{1,9})\b\s*[\])}]?", re.I)
_IMDB = re.compile(r"[\[({]?\s*(?:\bimdb(?:[\s_-]?id)?[\s:=_-]*)?\b(tt\d{7,10})\b\s*[\])}]?", re.I)
_OTHER_ID = re.compile(r"[\[({]\s*(?:tvdb|tvmaze|anidb)(?:[\s_-]?id)?[\s:=_-]*\d+\s*[\])}]", re.I)
# "⭐ 7.4", "IMDB 7.4", "7.4/10", "[8.1]"
_RATING = re.compile(r"(?:imdb|tmdb|rating|rate|score)?[\s:|]*\d(?:[.,]\d)?\s*/\s*10|(?:imdb|tmdb|rating|rate|score)[\s:|]*\d[.,]\d|\d[.,]\d", re.I)
_RANK = re.compile(r"(?:(?:#|top)\s*\d{1,4}\s*[:|.)-]+\s*|(?P<number>\d{1,4})\s*[.)]+(?:\s+|(?=[^\W\d])))(?=\S)", re.I)
_FILE = re.compile(r"\.(?:mkv|mp4|avi|m4v|mov|wmv|webm|divx|vob|mpe?g|m2ts|m3u8)$", re.I)
_GENRES = frozenset((
    "action adventure animation anime biography comedy crime documentary drama family fantasy history horror kids music "
    "musical mystery romance sci-fi scifi science fiction sport thriller war western komedi aksiyon dram komödie krimi "
    "comedia comédie drame aventura aventure terror horreur familia famille").split())
_NUMERALS = re.compile(r"(?:(?:part|pt|teil|parte|partie|chapter|vol(?:ume)?)\.?\s*)?(?:\d{1,2}|[ivx]{1,4})", re.I)
# A word that says how the copy looks, standing at the end of a name in capitals or with a digit: "Alien 4K", "Leo HDCAM".
_PICTURE_BEHIND = re.compile(
    rf"(?P<name>.*\S)[\s_.-]+(?:(?-i:{_LOOKS})|\d{{3,4}}p|4k|8k|(?-i:VOST(?:FR|A)?|VOSE|VO|SUBFR))\s*$", re.I)
# "Brahmastra Hindi Dubbed", "Dune English Audio", "Parasite with English Subtitles"
_SOUND_BEHIND = re.compile(r"(?P<name>.*\w(?<!\bwith))(?:[\s_.-]+with)?[\s_.-]+(?P<languages>[^\W\d_]{2,12}(?:\s?[-/+&]\s?[^\W\d_]{2,12})*)[\s_.-]+"
                           r"(?:dub(?:bed)?|audio|sub(?:s|bed|titles)?)\s*$", re.I)
# "مسلسل" says series, "فيلم" film, "مدبلج" dubbed and "مترجم" subtitled, "مدبلج للدارجة المغربية" in Moroccan Arabic.
_SORT_IN_FRONT = re.compile(r"(?:(?:ال)?(?:مسلسل|فيلم|فلم|مسرحية|برنامج|انمي|أنمي))[\s.:]+(?=\S)")
# "HDCAM فيلم الست": in front of a name in other letters it is no part of it.
_PICTURE_IN_FRONT = re.compile(rf"(?P<label>{_LOOKS}|4K|8K|TC)\s+(?=[^\W\d_a-zA-Z\u00c0-\u024f])")
_ARABIC_SOUND = re.compile(r"(?P<name>.*\S)[\s.]+(?:مدبلجة?|مترجمة?)(?:\s+(?:(?:لل|بال)\S+\s+)?\S+)?\s*$")
# "Case Closed Dubbed (2001)", "Duna Dublado": no known work's own name ends so.
_DUBBED_BEHIND = re.compile(r"(?P<name>.*\S)[\s_.-]+(?:dub|dubbed|dubbing|dublad[oa]|doblad[oa]|dublat|dublaj|lektor|subbed|"
                            r"legendad[oa]|subtitulad[oa]|napisy|altyaz[ıi]l[ıi])\s*$", re.I)


# "Transfusion 2023 German DL 1080p BluRay x264-GRP": the year of a file's name, and what only files say behind it.
_YEAR_OF_FILE = re.compile(rf"(?P<name>[^|()\[\]{{}}]*[^\s|()\[\]{{}}])[\s_-]+(?P<year>{_YEAR})\s+(?P<told>(?:[^\s|()\[\]{{}}]+\s+){{0,3}}?)"
                           rf"(?P<release>{_LOOKS}(?![^\W_]).*)", re.I)
_DOTTED = re.compile(rf"(?P<name>\S+?[._]{_YEAR})\s+(?P<rest>\S.*)")
# "(GR-SUB 2022)", "[2022 Hindi]"
_YEAR_AND_LABEL = re.compile(rf"(?P<label>.*[^\W\d].*?)[\s,/|-]+(?P<year>{_YEAR})|(?P<first>{_YEAR})[\s,/|-]+(?P<second>.*[^\W\d].*)")
# "Thirupathi 2006 Kannada Film 2006 (2006)"
_FILM_OF_YEAR = re.compile(rf"(?P<name>.*\S)\s+(?P<year>{_YEAR})\s+(?P<label>(?:[^\W\d_]+\s+)?film)(?:\s+(?P=year))?", re.I)
# "SALGIRAH 1969 Urdu"
_LABEL_BEHIND_YEAR = re.compile(rf"(?P<name>.*\S)\s+(?P<year>{_YEAR})\s+(?P<label>\S+(?:\s\S+)?)")
# "Godfather, The", but "China, IL" is a name.
_ARTICLE_BEHIND = re.compile(
    r"(?P<name>.+?),\s+(?P<article>(?:[Tt]he|[Aa]n?|[Dd]er|[Dd]ie|[Dd]as|[Ll]es?|[Ll]a|[Ll]'|[Ee]l|[Ll][oa]s|[Ii]l|[Ll]o|[Gg]li|[Dd]e"
    r"|[Hh]et|[Oo]s?|[Aa]s|[Dd]en|[Dd]et|THE))")


def show_part(title: str) -> str:
    """What the line of an episode says in front of the episode's place. It is the same for a whole season."""
    text = plain(title)
    found = _place(text, True)
    return text[:found[1]].strip() or text[found[2]:].strip() if found else text


# --- Pieces ------------------------------------------------------------------
class _Piece(NamedTuple):
    text: str
    bracket: bool
    before: str  # the sign in front of it: "|", "-", "/" or none


_CUT = re.compile(r"\s*(?P<bar>\|)[\s|]*|\s+(?P<dash>[-–—])[-–—]*\s+|\s+(?P<slash>/)/*\s+|(?P<open>[(\[{])|(?P<close>[)\]}])")


def _pieces(text: str) -> list[_Piece]:
    """A title cut at its bars, its dashes between spaces and its brackets."""
    pieces: list[_Piece] = []
    start, before, depth = 0, "", False

    def add(end: int, sign: str) -> None:
        nonlocal start, before
        if part := text[start:end].strip():
            pieces.append(_Piece(part, depth, before))
            before = sign
        else:
            before = sign or before

    def add_inside(end: int) -> None:
        if (told := _YEAR_AND_LABEL.fullmatch(text[start:end].strip())) and _is_label(told["label"] or told["second"], True):
            pieces.extend(_Piece(part.strip(), True, "") for part in told.groups() if part)
        else:
            add(end, "")

    for cut in _CUT.finditer(text):
        if cut["open"]:
            inside = re.match(r"[^()\[\]{}]*", text[cut.end():])[0]  # type: ignore[index]
            is_within = (cut.start() > 0 and text[cut.start() - 1].isalnum()
                         or text[cut.end() + len(inside) + 1:cut.end() + len(inside) + 2].isalnum())
            if is_within and len(inside) < 3 and not _is_label(inside, True):
                continue  # "(Un)Well", "S(e)oul"
            add(cut.start(), "")
            start, depth = cut.end(), True
        elif cut["close"]:
            if not depth:
                continue
            add_inside(cut.start())
            start, depth = cut.end(), False
        elif not depth:
            add(cut.start(), cut["bar"] or cut["dash"] and "-" or "/")
            start = cut.end()
    if depth:
        add_inside(len(text))
    else:
        add(len(text), "")
    return pieces


def _joined(pieces: Iterable[_Piece]) -> str:
    """The pieces of a name with the signs that stood between them."""
    pieces = list(pieces)
    if len(pieces) == 1:
        return pieces[0].text
    name = ""
    for piece in pieces:
        text = f"({piece.text})" if piece.bracket else piece.text
        name = text if not name else f"{name} {piece.before} {text}" if piece.before in ("-", "/") else f"{name} {text}"
    return name


def _trimmed(name: str) -> str:
    name = " ".join(name.split()).strip(" -–—|:;,/*=~_")
    return name.strip(")]} ") if name[-1:] in ")]}" and not any(sign in name for sign in "([{") else name


# --- What a list is used to --------------------------------------------------
def key(name: str) -> str:
    """The letters of a name, the same however its accents, signs and spaces are written."""
    text = unicodedata.normalize("NFKD", name.casefold())
    return "".join(letter for letter in text if letter.isalnum() or unicodedata.category(letter) == "Mc")


_COLON = re.compile(r"(?P<label>[^\s:|()\[\]][^:|()\[\]]{0,11}?)\s*:\s+(?=\S)")
_LOOSE_DASH = re.compile(r"(?P<label>[^\s|()\[\]-]{1,6})(?:\s+-|-\s+)(?=\S)")


def _front(text: str) -> tuple[str, str, str] | None:
    """What stands in front of the first sign of a title, the sign, and the rest."""
    if text[:1] in "([{":
        inside = re.match(r"[(\[{]\s*([^()\[\]{}]{1,24}?)\s*[)\]}]\s*[-|:]*\s*(?=\S)", text)
        return (inside[1], "(", text[inside.end():]) if inside else None
    text = text.lstrip("| ")
    cut = re.match(r"([^|()\[\]{}]{1,24}?)(?:\s*(\|)[\s|]*|\s+([-–—])[-–—]*\s+)(?=\S)", text)
    if cut:
        return cut[1], cut[2] or "-", text[cut.end():]
    if colon := _COLON.match(text):
        return colon["label"], ":", text[colon.end():]
    if dash := _LOOSE_DASH.match(text):
        return dash["label"], "~", text[dash.end():]
    return None


# A label that nobody knows stands in front of so many names, and a colon, which is part of many names, in front of more.
FEW_NAMES, MANY_NAMES = 8, 30
# So large a share of the titles behind it differ: "UFC 300 | Main Card" and "| Prelims" do not.
DIFFERENT = 0.6
# So large a share of them must be works that somebody knows, when a label doesn't look like a code.
KNOWN = 0.3
# So many titles show that a list writes its codes with a colon, a rank in front of its names ("DE-TOP - 05. Fight Club"),
# or a code in small letters.
COLONS, RANKS, CODES_SEEN = 5, 20, 5
NAMES_LOOKED_AT = 200


# What stands at the end of a title in brackets or behind a bar.
_ENDING = re.compile(r"(?:[\[(]\s*([^\[\]()|]{1,24}?)\s*[\])]|\|\s*([^\[\]()|]{1,24}))\s*$")
# What has letters and stands in brackets behind a name: no words follow, as in "You Can (Not) Redo".
_BEHIND = re.compile(r"(?<=\S)\s*[\[(]\s*([^\[\]()]*[^\W\d_][^\[\]()]*?)\s*[\])](?=\s*(?:$|[\[(|]))")


class Habits:
    """What a list writes around its names, learned from all of its titles at once."""

    def __init__(self, titles: Iterable[str] = (), is_known: Callable[[str], bool] | None = None):
        """``is_known`` says whether a title without its front part is a work that somebody knows."""
        behind: dict[tuple[str, bool], set[str]] = defaultdict(set)
        has_bar: Counter[str] = Counter()
        before: dict[str, set[str]] = defaultdict(set)
        inside: dict[str, set[str]] = defaultdict(set)
        seen: Counter[tuple[str, bool]] = Counter()
        small: Counter[str] = Counter()
        codes: Counter[str] = Counter()
        ranks: dict[str, set[str]] = defaultdict(set)
        for title in titles:
            text = plain(title)
            if (rank := _RANK.match(text)) and rank["number"]:
                ranks[""].add(rank["number"])
            if front := _front(text):
                label, sign, rest = front
                if (rank := _RANK.match(rest)) and rank["number"]:
                    ranks[label.casefold()].add(rank["number"])
                mark = label.casefold(), sign == ":"
                seen[mark] += 1
                if len(behind[mark]) < NAMES_LOOKED_AT:
                    behind[mark].add(rest)
                small[mark[0]] += not label.isupper()
                codes[mark[0]] += _is_code(label)
                has_bar[mark[0]] += sign == "|"
            if (ending := _ENDING.search(text)) and ending.start() and len(names := before[
                    (ending[1] or ending[2]).strip().casefold()]) < FEW_NAMES:
                names.add(text[:ending.start()])
            whole = front[2] if front else text
            for found in _BEHIND.finditer(whole):
                if len(names := inside[found[1].casefold()]) < 2:
                    names.add(whole[:found.start()].casefold())
        self.ranked = frozenset(label for label, numbers in ranks.items() if len(numbers) >= RANKS)
        self.has_colons = sum(count for (label, has_colon), count in seen.items() if has_colon and codes[label]) >= COLONS
        self.codes = frozenset(code for code, count in codes.items() if count >= CODES_SEEN)
        labels = set()
        for (label, has_colon), rests in behind.items():
            count = min(seen[label, has_colon], NAMES_LOOKED_AT)
            if count < FEW_NAMES or codes[label]:
                continue
            names = [rest for rest in rests if not _only_marks(rest)]
            if len(names) < DIFFERENT * count:
                continue
            is_code = len(label) <= 8 and len(label.split()) <= 2 and not small[label] and (
                not has_colon or self.has_colons or len(names) >= MANY_NAMES)
            if (is_code or has_bar[label] >= FEW_NAMES  # No name has a bar.
                    or is_known and sum(map(is_known, names)) >= KNOWN * len(names)):
                labels.add(label)
        self.labels = frozenset(labels)
        self.endings = frozenset(ending for ending, names in before.items()
                                 if len(names) >= FEW_NAMES and not _YEARS.fullmatch(ending))
        # "(Hum TV)" behind two names is no other name of either.
        self.shared = frozenset(text for text, names in inside.items() if len(names) > 1)

    def knows(self, label: str) -> bool:
        label = label.casefold()
        return label in self.labels or label in self.codes and label not in _WORDS_AND_CODES  # "Pk- Daam", not "Al- Hayba"


NO_HABITS = Habits()


def _only_marks(text: str) -> bool:
    """Whether a text is no name: a year, a part, an episode, a number or labels."""
    pieces = _pieces(text)
    return all(_is_label(piece.text, piece.bracket) or _YEARS.fullmatch(piece.text) or _NUMERALS.fullmatch(piece.text)
               or all(word.casefold() in PART_WORDS or word.isdigit() for word in _words(piece.text)) for piece in pieces)


# --- Reading -----------------------------------------------------------------
class Reading(NamedTuple):
    """What the title of an entry says."""
    name: str
    year: str | None = None
    place: Place = Place()
    labels: tuple[str, ...] = ()  # what is said about the copy, in the list's own words: "EN", "4K", "Hindi"
    fronts: int = 0  # so many of these stand in front of the name
    others: tuple[tuple[str, str | None], ...] = ()  # other names that the title can have, each with its year
    second: str = ""  # a name in brackets behind the first: "(Tuzak)"
    behind: str = ""  # what stands behind the place of an episode: its own name
    stands_behind: bool = False  # the name itself does: "S01E02 - Pilot", "S01E02 - Breaking Bad"
    tmdb_id: str | None = None
    imdb_id: str | None = None
    is_part: bool = False  # of a work: "(Main Card)", "Part 2" behind the year

    @property
    def front(self) -> str:
        return self.labels[0] if self.fronts else ""

    @property
    def behind_it(self) -> tuple[str, ...]:
        """The labels behind the name."""
        return self.labels[self.fronts:]


def read(title: str, habits: Habits = NO_HABITS, *, kind: str | None = None) -> Reading:
    """The name of a title and what stands around it.

    ``kind`` is "movie", "series" for a whole show, "episode", or nothing when the list doesn't tell.
    """
    text = plain(title)
    tmdb_id = imdb_id = None
    if found := _TMDB.search(text):
        tmdb_id, text = found[1], f"{text[:found.start()]} {text[found.end():]}"
    if found := _IMDB.search(text):
        imdb_id, text = found[1].lower(), f"{text[:found.start()]} {text[found.end():]}"
    text = _OTHER_ID.sub(" ", text)
    text = _FILE.sub("", text.strip()).strip()
    if dotted := _DOTTED.fullmatch(text):  # "40-Love.2021 (2021)"
        text = f"{re.sub(r'[._]+', ' ', dotted['name'])} {dotted['rest']}"
    elif " " not in text and re.search(r"[._]", text) and not re.fullmatch(r"(?:\w[._]){2,}\w?[._]?", text):
        text = re.sub(r"[._]+", " ", text).strip()  # a file's name; "S.W.A.T." is a title
    of_file = _YEAR_OF_FILE.fullmatch(text)
    if of_file and _can_be_year(of_file["year"]) and not _ASKS_FOR_NUMBER.search(of_file["name"]):
        told = "".join(f"[{word}] " for word in of_file["told"].split())
        release = of_file["release"]
        if not _LOOKS_AT_THE_END.search(release):
            release = re.sub(r"-[^\W_]+$", "", release)  # who made the file: "x264-GRP"
        text = f"{of_file['name']} ({of_file['year']}) {told}[{release}]"
    else:
        of_file = None

    place, behind, stands_behind = Place(), "", False
    if kind != "movie" or _PLACE_SHORT.search(text):
        found_place = _place(text, kind == "episode")
        if found_place and (kind != "series" or found_place[0].episode is not None):
            place, start, end = found_place
            text, behind, stands_behind = _around(text[:start], text[end:])
    reading = _taken_apart(text, habits, kind in ("series", "episode", None) and place.season is None, kind is None)
    if place != Place():
        season = reading.place
        reading = reading._replace(place=Place(season.season, place.episode, place.last or season.last)
                                   if season.season is not None else place)
    if of_file and reading.year == of_file["year"]:  # or "Wonder Woman 1984 1080p"
        reading = reading._replace(others=(*reading.others, (f"{reading.name} {reading.year}", None)))
    if behind or stands_behind or tmdb_id or imdb_id:
        reading = reading._replace(behind=behind, stands_behind=stands_behind, tmdb_id=tmdb_id, imdb_id=imdb_id)
    return reading


@lru_cache(maxsize=4096)
def _taken_apart(text: str, habits: Habits, can_have_season: bool, is_of_no_kind: bool) -> Reading:
    """The name and the labels. All episodes of a season have the same text here, one after the other."""
    labels: list[str] = []
    pieces = _pieces(text)
    sort = _take_front(pieces, habits, labels)
    season = _take_season(pieces, is_of_no_kind) if can_have_season else None
    return _named(pieces, list(dict.fromkeys(labels)), sort, season or Place(), habits)


@lru_cache(maxsize=4096)
def _around(before: str, after: str) -> tuple[str, str, bool]:
    """The show of an episode and the episode's own name, from what stands on both sides of its place.

    And whether what is taken for the show stood behind.
    """
    opened = before.rstrip()
    if opened[-1:] in "([{" and opened:  # "Name (S01E02)"
        before, after = opened[:-1], re.sub(r"^\s*[)\]}]", "", after)
    has_name = any(not _is_label(piece.text, piece.bracket) or not piece.bracket and _likeness(piece.text) > 1
                   for piece in _pieces(before))
    if not has_name:  # "S01E02 - Name", "EN - S01E02 - Name"
        return f"{before} {after}" if before.strip() else after, "", True
    behind = []
    for piece in _pieces(after):  # "S01 E02 (2019) [4K]": these belong to the show's copy
        if _YEARS.fullmatch(piece.text) or _is_label(piece.text, piece.bracket):
            before = f"{before} ({piece.text})"
        else:
            behind.append(piece)
    return before, _trimmed(_joined(behind)), False


def _take_front(pieces: list[_Piece], habits: Habits, labels: list[str]) -> str:
    """Move the labels in front of a name out of its pieces. Gives back a rank or a word for "film" that was there, too."""
    sort = ""
    while pieces:
        piece = pieces[0]
        text = piece.text
        if not piece.bracket:
            label, end = "", 0
            if (rank := _RANK.match(text)) and (rank["number"] is None or rank["number"][0] == "0"
                                                or (labels[-1].casefold() if labels else "") in habits.ranked):
                end, sort = rank.end(), rank[0].strip()
            elif word := _SORT_IN_FRONT.match(text):
                end, sort = word.end(), word[0].strip(" .:")
            elif look := _PICTURE_IN_FRONT.match(text):
                label, end = look["label"], look.end()
            elif (colon := _COLON.match(text)) and (habits.knows(colon["label"]) or _is_code(colon["label"]) and (
                    habits.has_colons or colon["label"].casefold() not in _WORDS_AND_CODES)):
                label, end = colon["label"], colon.end()
            elif (dash := _LOOSE_DASH.match(text)) and (habits.knows(dash["label"]) or _is_code(dash["label"])):
                label, end = dash["label"], dash.end()
            if end and any(map(str.isalnum, text[end:])):
                if label:
                    labels.append(label)
                pieces[0] = _Piece(text[end:], False, "")
                continue
        rest = pieces[1:]
        if not rest:
            break
        if all(map(_is_a_mark, rest)):
            if not ((habits.knows(text) or text.casefold() in habits.codes) and _can_hold_a_name(rest)):
                break  # Nothing else can be the name: "IT (2017)", or "PK - 2014" in a list without such codes.
        elif not piece.bracket and rest[0].before not in ("|", "-") and not (rest[0].bracket and text[-1:] in "-–"):
            break  # "English (Hindi) ...", but "DE-[4K] - Name"
        if not (habits.knows(text) or _is_label(text, piece.bracket)):
            break
        labels.append(text.strip(" -–"))
        del pieces[0]
    return sort


# Codes that a name can begin with as well: "IT: Chapter Two", "ES: Welcome to Derry", "Al- Hayba".
_WORDS_AND_CODES = frozenset("it is in no so my me be am as at to us es de la al se id hd top new live max multi film kids series show".split())


def _is_a_mark(piece: _Piece) -> bool:
    return bool(_YEARS.fullmatch(piece.text) or _is_label(piece.text, piece.bracket) or _RATING.fullmatch(piece.text)
                or _SEASON_ALONE.fullmatch(piece.text))


def _can_hold_a_name(pieces: list[_Piece]) -> bool:
    """Whether labels can hold the name: "Dual" of "Dual (2022)", "1922" of "(1922) (2017)", "1923", but not "(2014) | 4K"."""
    return not pieces[0].bracket or sum(bool(_YEARS.fullmatch(piece.text)) for piece in pieces) > 1


def _take_season(pieces: list[_Piece], is_of_no_kind: bool) -> Place | None:
    """Take "Season 2" or "S01-S05" out of the name of a show."""
    for position in range(len(pieces) - 1, -1, -1):
        piece = pieces[position]
        if _YEARS.fullmatch(piece.text):  # "TV Series 2019-2022"
            continue
        found = None
        for match in _SEASON_ALONE.finditer(piece.text):
            found = match
        if found is None:
            continue
        before, after = piece.text[:found.start()].strip(), piece.text[found.end():].strip(" -–—.,:")
        if before and _is_label(after, True):  # "Dark S01 German 1080p"
            pieces.insert(position + 1, _Piece(after, True, ""))
            after = ""
        rest = _trimmed(f"{before} {after}")
        if not rest and position == 0 and len(pieces) == 1 or is_of_no_kind and not (rest or position):
            return None
        first = int(next(value for value in (found["season"], found["short"], found["number"]) if value))
        last = int(found["last"]) if found["last"] else None
        if rest:
            pieces[position] = _Piece(rest, piece.bracket, piece.before)
        else:
            del pieces[position]
        return Place(first, None, last if last and last > first else None)
    return None


def _named(pieces: list[_Piece], labels: list[str], sort: str, place: Place, habits: Habits) -> Reading:
    fronts = len(labels)
    year, year_at = _find_year(pieces)
    others: list[tuple[str, str | None]] = []
    is_part = False
    names: list[_Piece] = []
    marks: list[_Piece] = []
    for position, piece in enumerate(pieces):
        if position == year_at:
            continue
        text = piece.text
        is_first = position == 0 and not piece.bracket and len(pieces) > 1  # "2010 - Odyseja kosmiczna (1984)"
        if _is_label(text, piece.bracket) or _RATING.fullmatch(text) or _YEARS.fullmatch(text) and (
                year and not (is_first and text != year) or piece.bracket):
            marks.append(piece)
        elif year_at is not None and position > year_at > 0:  # Behind the year a list writes what it likes.
            words = [word.casefold() for word in _words(text)]
            is_part = is_part or any(word in PART_WORDS or word.isdigit() for word in words) or bool(_NUMERALS.fullmatch(text))
            marks.append(piece)
        elif names and (piece.before == "|" or piece.bracket) and (
                text.casefold() in habits.endings or all(word.casefold() in _GENRES for word in _words(text))):
            is_part = is_part or any(word.casefold() in PART_WORDS for word in _words(text))
            marks.append(piece)
        elif names and piece.bracket and text.casefold() in habits.shared:
            marks.append(piece)
        else:
            names.append(piece)
    is_year = year_at is not None and not pieces[year_at].bracket and not any(
        not piece.bracket for piece in marks if pieces.index(piece) < year_at)
    if not names and is_year:  # "1917", "1992 (Hindi)", "PL - 1923"
        names, year = [pieces[year_at]], None  # type: ignore[index]
    if not names and marks:  # Everything can be a label: "IT (2017)", "AR - PK (2014)", "[REC] (2007)"
        before = [piece for piece in marks if year_at is None or pieces.index(piece) < year_at] or marks
        names = [max(before, key=lambda piece: (not piece.bracket, _likeness(piece.text), before.index(piece)))]
        in_front = before[:before.index(names[0])]
        others.extend((piece.text, year) for piece in before if piece is not names[0] and not piece.bracket)
        labels += [piece.text for piece in in_front]
        fronts += len(in_front)
        marks = [piece for piece in marks if piece is not names[0] and piece not in in_front]
    if not names and year_at is not None:  # "(2012)"
        names, year = [pieces[year_at]], None
    if fronts and not year and len(names) == 1 and _YEARS.fullmatch(names[0].text):  # "EN - 1917", but "KA - 2024" is the film "Ka"
        others.append((labels[fronts - 1], names[0].text))
    labels += [piece.text for piece in marks]
    texts = [position for position, piece in enumerate(names) if not piece.bracket]
    main = [piece for position, piece in enumerate(names) if not piece.bracket or texts and position < texts[0]] or names
    name = whole = _trimmed(_joined(main))
    while True:
        if year is None and (found := _YEAR_BEHIND.search(name)):  # "Name 2021"
            number, short = found[1], _trimmed(name[:found.start()])
            if any(map(str.isalnum, short)) and _can_be_year(number):  # also "180 2026" and "2:22 2017"
                others.append((name, None))
                if not _ASKS_FOR_NUMBER.search(short):
                    name, year = short, number
                    continue
                others.append((short, number))
        if (found := _FILM_OF_YEAR.fullmatch(name)) and found["year"] == year and _is_label(found["label"]):
            labels.append(found["label"])
            name = found["name"]
            continue
        if year is None and (found := _LABEL_BEHIND_YEAR.fullmatch(name)) and _is_label(found["label"], True):
            labels.append(found["label"])
            name = f"{found['name']} {found['year']}"
            continue
        found = _PICTURE_BEHIND.fullmatch(name) or _ARABIC_SOUND.fullmatch(name)
        if found is None and (found := _SOUND_BEHIND.fullmatch(name)) and not _is_label(found["languages"], True):
            found = None
        found = found or _DUBBED_BEHIND.fullmatch(name)
        if found is None or key(found["name"]) in _ARTICLES:
            break
        labels.append(_trimmed(name[found.end("name"):]))
        name = _trimmed(found["name"])
        before, _space, last = name.rpartition(" ")
        if before and (last.isupper() and len(last) == 3 or language_word(last)) and PLACE in told_by(last):  # "No Way Up ENG 1080p"
            labels.append(last)
            name = _trimmed(before)
    while year and name.endswith(f" {year}") and any(map(str.isalpha, name[:-4])):  # "Kanasugara 2001 2001 (2001)"
        name = _trimmed(name[:-4])
        others.append((f"{name} {year}", year))
    if not sort and (found := _SORT_IN_FRONT.match(name)) and any(map(str.isalnum, name[found.end():])):  # "(2022) مسرحية كنز الدنيا"
        name, sort = name[found.end():], found[0].strip(" .:")
    if name != whole:
        others.append((whole, year))
    if found := _ARTICLE_BEHIND.fullmatch(name):
        others.append((name, year))
        name = f"{found['article']}{'' if found['article'][-1] in chr(39) else ' '}{found['name']}"
    plain = [piece for piece in pieces[:year_at] if not piece.bracket]
    if len(plain) > len([piece for piece in names if not piece.bracket]):  # "Kalki 2898 - AD (2024)"
        others.append((_trimmed(_joined(plain)), year))
    if len(names) > 1:
        others.append((_trimmed(_joined(names)), year))
        others.extend((_trimmed(re.sub(rf"(?<=\S)[\s,_-]+{year}$", "", piece.text)), year) for piece in names)
    if sort:  # "فيلم هندي" is a name
        others.append((f"{sort} {name}", year))
    others.extend((" ".join((*labels[position:fronts], name)), year) for position in range(fronts))  # "FR - Honduras - Name"
    if names and (lively := [piece for piece in marks if told_by(piece.text, piece.bracket) == {EXTRA}]):  # "PEEPLI [Live]"
        others.append((_trimmed(" ".join(piece.text for piece in pieces if piece in names or piece in lively)), year))
    unique = tuple(dict.fromkeys(other for other in others if other[0] and other != (name, year)))
    second = next((_trimmed(piece.text) for piece in names if piece.bracket and piece not in main), "")
    in_front = _apart(labels[:fronts])
    return Reading(name, year, place, tuple(dict.fromkeys((*in_front, *_apart(labels[fronts:])))), len(in_front), unique, second,
                   is_part=is_part)


def _apart(labels: Iterable[str]) -> tuple[str, ...]:
    """The labels, with the words about the picture on their own: "PL" and "1080p WEB" for "PL 1080p WEB"."""
    apart: dict[str, None] = {}
    for label in labels:
        told = told_by(label, True)
        if PICTURE in told and told & {PLACE, SOUND}:
            look = words_of(label, PICTURE)
            apart[" ".join(word for word in _words(label) if word not in look)] = None
            apart[" ".join(look)] = None
        else:
            apart[label] = None
    return tuple(apart)


_ARTICLES = frozenset("the a an der die das le la les el los las il lo de het".split())


def _likeness(text: str) -> int:
    """How much a label is like a name, for titles that hold nothing else: a country is, a code is not."""
    told = told_by(text, True)
    if told & {PICTURE, SOUND}:
        return 0
    if text.isupper() and len(text) < 5 or SERVICE in told:
        return 1
    return 2 if text.casefold() in LANGUAGE_NAMES else 3


def _find_year(pieces: list[_Piece]) -> tuple[str | None, int | None]:
    """The year of a title and the piece that says it: the last one in brackets, or one that stands alone."""
    found = [(len(piece.text) == 4 or piece.text.casefold().startswith(("tv", "mini", "s")), piece.bracket, position, match[1])
             for position, piece in enumerate(pieces) if (match := _YEARS.fullmatch(piece.text)) and _can_be_year(match[1])]
    if not found or len(pieces) == 1:
        return None, None
    *_, position, year = max(found)  # "A City (1987-1997) - 2021" is of 2021.
    return year, position
