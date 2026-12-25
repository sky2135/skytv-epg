"""The name a viewer reads for each channel.

Providers dress their names up: ``|UK| SKY SPORTS NEWS ᶠᴴᴰ``, ``24/7: Friends``,
``US abc 7 (WABC) New York``, ``DE - SKY SPORT 14 UHD [EVENTS-ONLY]``. This
module writes the channel's own name from that: "Sky Sports News", "Friends",
"ABC 7 New York", "Sky Sport 14". Every app shows the result (``displayName`` in
the published metadata), so a channel has one name on every page and platform.
The rules are written down in ``docs/CHANNEL_NAMES.md``, with examples in
``tests/test_channel_names.py``.

What tells two channels apart stays: numbers, +1, West, a city, a language and
the event a name announces. Where two channels of one category would still read
the same, each gets back the note its provider tells them apart by.

Only the name on the screen changes. Matching, guides, logos and TiviMate keep
reading the provider's own name. The module is pure: no network, no clock.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field

try:
    from . import channel_groups as groups
    from . import provider_list_profile as profile
except ImportError:  # run as a script
    import channel_groups as groups
    import provider_list_profile as profile

POLICY_VERSION = 1

# --- Letters ---------------------------------------------------------------
_RAISED = str.maketrans("ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘʀꜱᴛᴜᴠᴡʏᴢ", "ABCDEFGHIJKLMNOPRSTUVWYZ")
_RAISED_WORD = re.compile(r"(?<=\s)[ᴀ-ᵡʰ-ʸⱽⁿᶜᶠᶻꜰꜱ]{2,}(?!\S)")      # "EURO CINEMA 1 ⱽᴵᴾ ᴿᴬᵂ"
_QUOTES = {ord("’"): "'", ord("`"): "'", ord("´"): "'", ord("‘"): "'"}
# "ƧKЧ ƧPӨЯT": letters of other alphabets drawn as Latin ones.
_DISGUISED = str.maketrans("ƧƨЧӨөЯЄИАВЕКМНОРСТУХІЈ", "SsYOoREИABEKMHOPCTYXIJ")
_MOJIBAKE = re.compile(r"[\u00c2-\u00f4][\u0080-\u00bf\u0152\u0153\u0160\u0161\u0178\u017d\u017e\u0192\u02c6\u02dc"
                       r"\u2013\u2014\u2018-\u201e\u2020-\u2022\u2026\u2030\u2039\u203a\u20ac\u2122]{1,3}")


def _unscrambled(match: re.Match[str]) -> str:
    """"Ã©" as "é": UTF-8 that was read as Windows-1252 on the way here."""
    raw = bytearray()
    for char in match.group():
        try:
            raw += char.encode("cp1252")
        except UnicodeEncodeError:
            raw += char.encode("latin-1", "ignore")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return match.group()


def written(name: object) -> str:
    """The provider's text in ordinary letters: styled ones, flags and symbols undone.

    Accents and other alphabets stay, unlike in the profile's own reading.
    """
    text = _MOJIBAKE.sub(_unscrambled, str(name or ""))
    text = profile._BALL.sub("o", text)
    text = profile._FLAG.sub(
        lambda found: "|" + "".join(chr(ord(c) - 0x1F1E6 + 65) for c in found.groups()) + "|", text)
    if re.search(r"[A-Za-z]{2}", text):
        text = _RAISED_WORD.sub(r"(\g<0>)", text)                            # a mark beside the name, as "(RAW)"
    text = "".join(
        " " if char.isspace() or 0x249C <= ord(char) <= 0x24E9 or char in "®©™" else char
        for char in text.translate(_RAISED | _QUOTES)
        if unicodedata.category(char) not in {"Cc", "Cf", "Cs", "Co", "Cn"} or char.isspace())
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\w+", lambda word: word.group().translate(_DISGUISED)
                  if re.search(r"[A-Za-z]", word.group()) and re.search(r"[ƧƨЧӨөЯЄ]", word.group())
                  else word.group(), text)
    if (code := re.match(r"([A-Z]{2,3})_(?=\w)", text)) and (  # "BD_Rupashi bangla"
            code.group(1).casefold() in profile._COUNTRY_INDEX or code.group(1).casefold() in profile._NO_FEED_WORDS):
        text = f"{code.group(1)}| {text[code.end():]}"
    return " ".join(text.split())


# --- Words -----------------------------------------------------------------
_PICTURE = profile._QUALITY
_PICTURE_SIZE = re.compile(r"^(?:\d{3,4}[pi]|[48]?k?g?uhd|u?hd(?:[48]k|[56]0))$")   # "3840p", "UHD8K"
_BARE_SIZES = frozenset({"480", "576", "720", "1080", "2160"})    # "TV8 1080"
_BEFORE_PICTURE = frozenset({"ultra", "full"})                    # "ULTRA FHD"
_GLUED_PICTURE = re.compile(
    r"^(.*\d)(?:FHD|UHD|HD|SD)$|^([A-Z]{4,})(?:FHD|UHD|HD)$|^(.*\w)[-_](?:FHD|UHD|HD|SD|4K|HEVC)$")
_COPY_WORDS = groups._SPARE - {"alt"} | {"local", "original", "orig", "source", "main", "low", "backup", "back", "up"}
_ANNOUNCES = frozenset("live no event events streaming now scheduled exclusive only solo".split())
_SAYS_NOTHING = _PICTURE | _COPY_WORDS | _ANNOUNCES
_COPY_NOTE = re.compile(  # what a bracket says about the copy, or about when it is on air
    r"(?i)\bonly\b|\bsolo\b|\b(?:live[ -]*)?e?ve+nts?\b|^live(?: match(?:es)?)?$|^multi\b|^sub(?:[ -]?\w\w)*$|"
    r"^stream[ -]?\d+$|^ch ?\d+$|^all day\b|^(?:tube|app|ott|new|vf|news|premium|if necessary)$")
_FREE_SERVICES = frozenset(  # where a free channel was taken from, not which one it is
    "rakuten tubi pluto plex roku xumo stirr distro freevee vizio".split())
_NOTHING_ON = re.compile(
    r"(?i)(?:^|(?<=[|:])|\s-+(?=\s))\s*-*\s*(?:there is )?no (?:scheduled |live )?(?:events?|games?|match(?:es)?)\b"
    r"(?:\s+(?:scheduled|streaming|today|now))*\s*-*\s*(?=$|[|(])")
_LEAGUES = frozenset(
    "nfl nba wnba nhl mlb mls milb ncaa ncaaf ncaab epl efl spfl nrl afl ipl psl ufc wwe f1 motogp".split())
# Words that make a name behind a league's label more than a team: "F1 | Sky Sports".
_NO_TEAM = frozenset("tv sport sports network league channel news radio".split())
_LANGUAGES = frozenset(
    "english hindi punjabi tamil telugu malayalam kannada marathi gujarati bengali bangla urdu arabic spanish "
    "french german italian portuguese turkish polish dutch russian persian greek nepali".split())
_NATIONS = frozenset({"scotland", "wales", "england", "northern ireland"})    # "BBC ONE (SCOTLAND)"
# Words that name a place in a series and no channel by themselves: "Game 5".
_NUMBERED = profile._GENERIC | frozenset(
    "game match race stream feed court mat table board stage cam day week part round hits hit league pass".split())
# What a channel shows, which is no name without its brand: "OSN Kids", "Yes Drama".
_GENERAL = frozenset(
    "action cinema comedy crime docu documentary drama entertainment family fan film films horror junior kids live "
    "movie movies music news one premiere romance serial series sport sports thriller".split())
_CALL_SIGN = re.compile(r"^[KW][A-Z]{2,3}(?:-?(?:DT|TV|LD|CD|LP|CA|D)\d?)?$")
_CITY_FIRST = re.compile(  # "New York, NY WABC ABC 7"
    r"^(?P<city>[^\d(]+), (?P<state>[A-Z]{2}) (?P<sign>[KW][A-Z]{2,3}(?:-[A-Z]+\d*)?) (?P<network>[A-Za-z]+(?: \d+)?)$")
_STATE_FIRST = re.compile(  # "PBS (KBDI) CO | Denver", without its bracket
    r"^(?P<network>[A-Za-z]+(?: \d+)?) (?P<state>[A-Z]{2}) [|-] (?P<city>.+)$")
_US_STATES = frozenset(
    "al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd "
    "oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy dc pr".split())
# How a country reads beside a channel's name, to tell two editions apart.
_COUNTRY_NAMES: Mapping[str, str] = {
    "us": "USA", "uk": "UK", "ie": "Ireland", "ca": "Canada", "in": "India", "au": "Australia",
    "nz": "New Zealand", "de": "Germany", "at": "Austria", "ch": "Switzerland", "fr": "France",
    "be": "Belgium", "nl": "Netherlands", "lu": "Luxembourg", "es": "Spain", "pt": "Portugal",
    "it": "Italy", "mt": "Malta", "pl": "Poland", "cz": "Czechia", "sk": "Slovakia", "hu": "Hungary",
    "ro": "Romania", "bg": "Bulgaria", "gr": "Greece", "cy": "Cyprus", "tr": "Turkey", "al": "Albania",
    "rs": "Serbia", "hr": "Croatia", "ba": "Bosnia", "se": "Sweden", "no": "Norway", "dk": "Denmark",
    "fi": "Finland", "ua": "Ukraine", "lv": "Latvia", "lt": "Lithuania", "il": "Israel", "is": "Iceland",
    "ae": "Arabic", "br": "Brazil", "mx": "Mexico", "ar": "Argentina", "cl": "Chile", "co": "Colombia",
    "pe": "Peru", "ec": "Ecuador", "uy": "Uruguay", "cr": "Costa Rica", "pa": "Panama", "sv": "El Salvador",
    "do": "Dominican Republic", "jm": "Jamaica", "bb": "Barbados", "za": "South Africa", "ng": "Nigeria",
    "ke": "Kenya", "id": "Indonesia", "my": "Malaysia", "sg": "Singapore", "ph": "Philippines",
    "th": "Thailand", "vn": "Vietnam", "hk": "Hong Kong", "jp": "Japan", "kr": "Korea", "mn": "Mongolia",
}
# Countries whose own channels are marked with a neighbour's language: "Historia (FR)".
_SPOKEN_NEXT_DOOR: Mapping[str, frozenset[str]] = {
    "ca": frozenset({"fr", "in"}), "be": frozenset({"fr", "nl", "de"}), "ch": frozenset({"de", "fr", "it"}),
    "lu": frozenset({"fr", "de"}), "us": frozenset({"es", "in", "ae"}),
}


def _key(text: str) -> str:
    return profile.label_key(text)


def _words(text: str) -> list[str]:
    return groups._raw_words(text)


def _is_shouting(text: str) -> bool:
    letters = [char for char in re.sub(r"(?<=\d)x(?=\d)", "", text) if char.lower() != char.upper()]    # "24x7"
    return len(letters) > 1 and all(char.isupper() for char in letters)


def _is_code(text: str) -> bool:
    """"PK", "CAFR", "C+CAR", "CAR-AMP": letters a provider files a channel under."""
    words = re.findall(r"[^\W_]+", profile._plain(text))
    return bool(words) and not any(word in profile._GENERIC for word in _words(text)) and (
        sum(map(len, words)) <= 4 or all(len(word) <= 3 for word in words)) and text.upper() == text


# --- Capitals --------------------------------------------------------------
_LEAGUE_NUMBER = re.compile(r"(?i)\W*\d\. (?:bundesliga|lig[ae]?|division)\b")            # "2. Bundesliga"
_LETTERS = re.compile(r"[^\W\d_]+")
_ROMAN = re.compile(r"^(?=[IVX]{2,5}$)X{0,3}(?:IX|IV|V?I{0,3})$")
# How a word can begin and end where people speak it: "KRAL" and "URFA", not "TVRI" and "APTN".
_BEGINS = frozenset(
    "b bh bl br c ch chr cl cr d dh dj dn dr dw f fl fr g gh gl gr h j jh k kh kl kr l ll m mb ml mr mw n nd ng nj p "
    "ph pl pr ps q r rh s sc sch scr sh shr sj sk sl sm sn sp spl spr sr st str sv sw t th thr tr ts tw v vl vr w wh "
    "wr x xm xt z zh zl zv".split()) | {""}
_ENDS = frozenset(
    "b bb bh br bs c ch ck cks ct d dd dh dr ds dt f ff ft g gg gh gs h hr j jr k kh ks l ld lf lk ll lls lm lp ls lt lts m "
    "mb mp ms n nch nd nds ng ngh ngs nh nk nkh nn ns nt nth nts p ph pp ps pt q r rb rc rch rd rds rf rg rk rks rl rm rn "
    "rp rq rs rt rth rts s sch sh sk sm sp sr ss st t tch th tr ts tt tts tz v w wn wns ws x xt z zz".split()) | {""}


def _can_be_said(word: str) -> bool:
    """Whether a word in capitals may be an ordinary word and not only an abbreviation."""
    if not word.isascii():
        return True
    found = re.fullmatch("([^AEIOUY]*)[AEIOUY](?:.*[AEIOUY])?([^AEIOUY]*)", word)
    return bool(found) and (len(word) > 5 or (
        found[1].casefold() in _BEGINS and found[2].casefold() in _ENDS and not re.search("[^AEIOUY]{4}", word)))


_SMALL_WORDS = frozenset(  # written small inside a name
    "a an and at by for from in of or the to vs with".split())
_SMALL_FOREIGN = frozenset(  # the same, but no part of an American city: "Des Moines"
    "da de del des di dos du et und van von y".split())
_LEFT_SMALL = _SMALL_WORDS | _SMALL_FOREIGN | frozenset(  # where the provider wrote them small
    "al aux che con el hrs il la las le les lo los oder on per por sur".split())
_SHORT_WORDS = frozenset(  # words of up to three letters that are no abbreviation
    "a all an and any are art at bad bay big box boy but by can car cat cup day dog eat end eye fan far few fi fly for "
    "fun get go god gun had has he her him his hot how ice in is it its joy key kid law let lot low mad man may me "
    "men mix my new no not now of off oil old on one or our out own pay pet pop red run sad sea see set she sky so son "
    "sun ten the to too top toy try two up us use war was way we wet who why win yes yet you zoo".split())


_INSIDE = re.compile(r"(?<=[^\W\d_] )(?:Of|And)(?= [^\W\d_])|"
                     r"(?:(?<= [Oo]f )|(?<= [IiOo]n )|(?<= [Tt]o )|(?<= [Aa]nd )|(?<=^[IiOo]n ))(?:The|A)(?= [^\W\d_])")
_ONE_SPELLING = {
    "mr": "Mr", "mrs": "Mrs", "jr": "Jr", "st": "St", "vs": "vs", "itunes": "iTunes", "youtube": "YouTube"}
_SHORTENED = frozenset(  # words cut short, which are no abbreviations of a channel: "St. Louis", "Ft Worth"
    "ch chnl dr ft hr hrs jr lt mr mrs ms mt mty nd plnt pts rd sgt sr st th tr trvl vol vs wk".split())
_BEHIND_NUMBER = frozenset("TH ST ND RD S H AM PM EME ÈME".split())       # "13TH", "80S", "24H", "13ÈME"


def _lower(text: str) -> str:
    return text.lower().replace("\u0307", "")


class Spelling:
    """How words are written where a name is not all in capitals.

    "SKY SPORTS NEWS" and "TRT BELGESEL" say nothing about capitals. Other
    names and the guide catalogue write "Sky Sports News", "TRT World" and
    "beIN", so those tell an abbreviation from a word.
    """

    def __init__(self, names: Iterable[str], events: Iterable[str] = ()):
        names = list(names)
        pairs: dict[str, Counter[str]] = defaultdict(Counter)
        for name in names:
            for pair in re.findall(r"(?=(?<![^\W\d_])([^\W\d_]{2,} [^\W\d_]{2,})(?![^\W\d_]))", name):
                if not pair.isupper() and not pair.islower():
                    pairs[pair.casefold().replace(" ", "")][pair] += 1
        self._pairs = {word: (found.most_common(1)[0][0], count) for word, found in pairs.items()
                       if (count := sum(found.values())) > 2}
        self._spaced = frozenset(
            " ".join(word for word in name.casefold().split() if word not in _PICTURE) for name in names)
        self._forms: dict[str, Counter[str]] = defaultdict(Counter)
        named = {word.casefold() for name in names for word in _LETTERS.findall(name)}
        # "DAZN 1" to "DAZN 90" have one vote. Teams' codes in events ("WAS @ VAN") have none.
        for shortest, texts in ((1, names), (4, events)):
            for text in {re.sub(r"\d+", "0", part) for text in texts for part in re.split(r"[()\[\]:|]", text)}:
                words = _LETTERS.findall(text)
                spoken = any(len(word) > 2 and word[0].isupper() and word[1:].islower() for word in words)
                for word in words:  # in "beIN SPORTS 1" and "SPORTS 1" the capitals say nothing
                    if len(word) >= shortest and (spoken or not (word.isupper() or word.islower())):
                        self._forms[word.casefold()][word] += 1
        self._from_events = frozenset(word for word in self._forms if word not in named)          # "PREM Rugby"

    @staticmethod
    def guide_names(guide_ids: Iterable[str]) -> list[str]:
        """The names in the guide catalogue: "Sky.Sports.News.HD.uk"."""
        return [re.sub(r"\.[a-z]{2}\d*\Z", "", str(guide_id)).replace(".", " ") for guide_id in guide_ids]

    def _word(self, word: str, *, first: bool, loud: bool, station: bool = False, title: bool = False) -> str:
        key = word.casefold()
        if key in _ONE_SPELLING:
            return _ONE_SPELLING[key]
        if not first and (key in _SMALL_WORDS or key in _SMALL_FOREIGN and not station):
            return key
        if key in _SMALL_FOREIGN and station:                                                # "Des Moines"
            return word.capitalize()
        if len(word) == 1 or _ROMAN.match(word):
            return word
        capital = word[0] + _lower(word[1:])
        spoken = _can_be_said(word)
        forms = None if title and key in self._from_events else self._forms.get(key)
        if forms and not (spoken and len(word) > 3 and forms == {word.upper(): 1}):        # one name proves little
            upper = forms.get(word.upper(), 0)
            styled = {form: count for form, count in forms.items()  # "beIN", "truTV"
                      if form not in {word.upper(), key, capital}}
            others = sum(forms.values()) - upper
            if len(word) < 4 and not spoken and 5 * upper > others:                     # "HR"
                return word.upper()
            # What can be spoken is rarely an abbreviation, a long word hardly ever.
            if upper > others * (4 if len(word) > 4 else 2 if spoken else 0.5):
                return word.upper()
            style = max(styled, key=lambda form: (styled[form], form), default="")
            if 3 * sum(styled.values()) >= forms.get(capital, 0) and (styled.get(style, 0) > 1 or style[:1].isupper()):
                return style
            return capital if spoken or capital in forms else word                  # one "bTV" makes no "Btv"
        if len(word) > 5 and key in self._pairs:                                        # "HBOMAX"
            return self._pairs[key][0]
        if len(word) > 5 and word.endswith("TV"):                                       # "PRIMATV"
            return self._word(word[:-2], first=first, loud=loud) + "TV"
        # Where names are usually not in capitals, a short word in them means it: "INSP".
        initials = len(word) < 6 and word.endswith("TV")                                # "ESTV"
        return capital if key in _SHORT_WORDS or (
            spoken and not initials and len(word) > (2 if title else 3 if loud else 4)) else word

    def usual(self, text: str) -> int:
        """How often the rarest word of [text] stands in other names: "Da Vinci" before "Davinci"."""
        return min((sum(self._forms.get(word.casefold(), {}).values()) for word in _LETTERS.findall(text)), default=0)

    def spaced(self, text: str) -> str:
        """"STAR-MAA" as "STAR MAA", where another list or guide writes it so."""
        words = text.replace("-", " ")
        return words if " " not in text and (text.count("-") > 1 or words.casefold() in self._spaced) else text

    def even(self, text: str) -> str:
        """[text], a name in mixed capitals, with its odd words evened: "Mtv Hits", "Canal+ SPORT 3"."""
        if text.islower() and " " in text:                                                 # "udaya music"
            return self.write(text.upper(), loud=False)

        def evened(found: re.Match[str]) -> str:
            word = found.group()
            forms = self._forms.get(word.casefold(), {})
            upper = forms.get(word.upper(), 0)
            if not (word.isupper() or word.islower() or word[1:].islower()):             # "BeIN", "NatGeo"
                pair, count = self._pairs.get(word.casefold(), ("", 0))
                if count >= 3 * sum(forms.values()):
                    return self.even(pair)
                best = max(forms, key=lambda form: (forms[form], form), default=word)
                return best if forms.get(best, 0) >= max(5, 5 * forms.get(word, 0)) else word
            if word.islower():                                                         # "Azteca uno", "John_wick"
                before, behind = text[:found.start()], text[found.end():]
                if word in _LEFT_SMALL or not re.search(r"[^\W\d_][^\W\d_]", before + behind):     # "sixx"
                    return word
                if len(word) < 5 and not _can_be_said(word.upper()):                   # "mta Muslim", "3abn"
                    return word.upper()
                if re.search(r"[\d']$", before):                                       # "7mate", "Diff'rent"
                    return word
                new = self._word(word.upper(), first=True, loud=False)
                return word.capitalize() if new.isupper() and not upper else new
            if word.isupper():  # three letters only where names clearly say so: "SKY sports 24"
                usual = forms.get(word.capitalize(), 0)
                clear = len(word) > 4 or len(word) == 4 and upper < sum(forms.values())       # not "WAGA", "SEAL"
                return self._word(word, first=True, loud=False) if clear or usual >= max(8, 5 * upper) else word
            if upper >= 5 and upper >= 5 * (sum(forms.values()) - upper) or re.fullmatch("[A-Z][a-z]?tv", word):
                return word.upper()
            if not found.start() and text[found.end():].startswith(" ") and len(word) < 4 and (
                    word.casefold() not in _LEFT_SMALL and upper > 6 and 2 * upper > 5 * forms.get(word, 0)):
                return word.upper()                                                    # "Ary Musik", "Et Now Swadesh"
            if not _can_be_said(word.upper()) and word.casefold() not in _SHORTENED and (
                    upper > 1 and upper >= 2 * forms.get(word, 0) or re.fullmatch("[^aeiouy]{2,3}|.+(?:bc|tvn?)", word.lower())):
                return word.upper()                                                    # "Axn White", "Mnx", "Mh One"
            usual = self._word(word.upper(), first=True, loud=False) if forms else word
            return word if usual.isupper() else usual                                  # "Bein Sports 1"
        text = re.sub(r"(?<=\d)X(?=\d)", "x", text)                                       # "24X7"
        text = _INSIDE.sub(lambda word: word.group().lower(), text)                       # "Sex And The City"
        text = re.sub(r"(?<!\w)(?:\d+(?!(?:th|nd|rd|pm|km|kg|ft|mm|m)\b)[b-df-gj-np-rtv-z]{1,3}|[A-Z]\d+[a-z])(?!\w)",
                      lambda word: word.group().upper(), text)                          # "9xm", "9x Jalwa", "B4u"
        return re.sub(r"(?<![^\W\d_])(?:[A-Z][a-z]{1,3}|[A-Z]{3,}|[a-z]{3,}|[A-Za-z]*[a-z][A-Z]+[A-Za-z]*|[A-Z]{2,}[a-z]+)"
                      r"(?![^\W\d_])", evened,
                      re.sub(r"\b[Tt]v(?=\d|\b)", "TV", text))

    def write(
        self, text: str, *, state: bool = False, station: bool = False, loud: bool = True, title: bool = False,
    ) -> str:
        """[text], which is all in capitals, as other names write it.

        [state]: its last word may be the code of an American state.
        [station]: it may hold a call sign, as "PBS KOCE CA".
        [loud]: the provider writes most names in capitals.
        [title]: a show or a person, as "SINGER JAZ DHAMI", where a short word is seldom an abbreviation.
        """
        words = list(_LETTERS.finditer(text))
        if len(text) < 3 and text.isalpha():                                                 # "ER", "ET"
            return text
        # "KADER KHAN MOVIES" is loud by itself, "INSP" is not.
        shouted = sum(len(found.group()) > 3 and _can_be_said(found.group()) for found in words) > 1
        result, place = [], 0
        for number, found in enumerate(words):
            word = found.group()
            before, behind = text[:found.start()], text[found.end():]
            if number and len(word) <= 2 and before.endswith("'") or (            # "WOMEN'S"
                    word in _BEHIND_NUMBER and before[-1:].isdigit()):
                new = _lower(word)
            elif state and number == len(words) - 1 and number > 1 and _lower(word) in _US_STATES:
                new = word
            elif len(word) == 4 and _CALL_SIGN.match(word) and _lower(word) not in self._forms and (
                    station or not number and behind.startswith(" TV")):
                new = word
            elif word == "DR" and behind.startswith("."):
                new = "Dr"
            else:
                first = (number == 0 and (word != "Y" or not before) or not before.endswith(" ")    # "M*A*S*H"
                         or re.match(r" (?:TV|FM)\b", behind) is not None)
                new = self._word(word, first=first, station=station, title=title and len(words) > 1,
                                 loud=loud or title or shouted and not (state and _CALL_SIGN.match(word)))
            if word == "X" and before[-1:].isdigit() and behind[:1].isdigit():                    # "24X7"
                new = "x"
            result += [text[place:found.start()], new]
            place = found.end()
        return "".join(result) + text[place:]


# --- Taking a name apart ---------------------------------------------------
_STAMP = re.compile(r"(?:\bst(?:art|op):\s*)?\(?\b\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}\)?")  # when an event starts
_DASHES = re.compile(r"\s+-+\s+|\s+-+(?=\S)(?!-)|(?<=\S)-+\s+")
_CODE_DASH = re.compile(r"^([A-Z]{2,4})-(?=\w)")                   # "UK-5 Star"
_WORD_DASH = re.compile(r"^([A-Z]{4,12})-(?=\w)")                  # "HINDI-ACTION MOVIES", "KIDS-BEN 10"
_AREA_WORD = re.compile(r"^([A-Za-z]{4,})\s+(?=\S)")               # "Carib ESPN1"
_GENRE_FIRST = re.compile(r"^([A-Za-z]+), ?(?=\S)(?![A-Z]{2}\b)")               # "RU: Cinema, Киносемья HD"
_ALWAYS_ON = re.compile(r"^24\s*[/x]\s*7\b\s*", re.I)
_ROLE = re.compile(r"(?i)(?:singer|actor|actress|director|web ?series) (?=.*[^\W\d_]{2})")
_ALWAYS_ON_CATEGORY = re.compile(r"(?i)\b24\s*[/x]\s*7\b")
_VERSUS = re.compile(r"(?i)\s(?:@|vs?\.?)\s")
_DAY_FIRST = re.compile(  # "Sun_ 6/7 _ ESPN FC", with the full date behind it
    r"(?:(?<=^)|(?<=: )|(?<=\| )|(?<=\())(?:(?:mon|tue|wed|thu|fri|sat|sun)\w*_? )?\d{1,2}/\d{1,2} _ (?=\S)", re.I)
_AREAS = frozenset(word for word in profile._COUNTRY_INDEX if len(word) > 5)


@dataclass(frozen=True)
class _Note:
    start: int
    end: int
    text: str


@dataclass(frozen=True)
class _Split:
    """Where the parts and bracketed notes of a written name stand in it."""

    text: str
    parts: tuple[tuple[int, int], ...]
    notes: tuple[_Note, ...]
    bare: str = ""                 # the text with its notes blanked out
    index: str = ""                # the "01." in front of a name


def _split(text: str) -> _Split:
    """The profile's own division into parts and notes, with their places kept."""
    work = list(text)
    index = ""
    if (found := profile._INDEX.match(text)) and not _LEAGUE_NUMBER.match(text):
        index = re.search(r"\d+", found.group()).group()
        work[:found.end()] = " " * found.end()
    notes: list[_Note] = []
    while found := profile._BRACKET.search("".join(work)):
        start, end = found.span()
        inner = text[start + 1:end - 1].strip()
        if _words(inner) and not notes and not _words("".join(work[:start])):
            work[start] = work[end - 1] = "|"  # a bracket that opens the name is a label
            continue
        notes = [note for note in notes if not start <= note.start < end]
        notes.append(_Note(start, end, inner))
        work[start:end] = "\x00" * (end - start)
    line = "".join(work)
    line = "".join(
        "|" if profile._separator(c) and not (
            c == ":" and line[i - 1:i].isdigit() and line[i + 1:i + 2].isdigit()                  # "16:30"
            or c == "*" and line[i - 1:i].isalnum() and line[i + 1:i + 2].isalnum())              # "M*A*S*H"
        else c for i, c in enumerate(line))
    line = _DASHES.sub(lambda dash: "|" * len(dash.group()), line)
    parts = []
    for found in re.finditer(r"[^|]+", line):
        start, end = found.span()
        while start < end and line[start] in " .,-/_\x00":
            start += 1
        while end > start and line[end - 1] in " .,-/_\x00":
            end -= 1
        if _words(line[start:end]):
            parts.append((start, end))
    return _Split(text, tuple(parts), tuple(sorted(notes, key=lambda note: note.start)),
                  "".join(work).replace("\x00", " "), index)


@dataclass
class Reading:
    """One provider name: the channel's own text and what was taken off it."""

    text: str = ""                 # the clean name; "" when nothing could be read
    event: str = ""                # what a slot such as "ESPN+ 154" announces
    country: str = ""              # as a label or note names it
    notes: tuple[str, ...] = ()    # labels and notes that may tell two channels apart
    index: str = ""
    picture: str = ""
    heading: bool = False
    title: bool = False            # a show or a person, from a category of 24/7 channels
    shouting: bool = False         # the provider wrote it in capitals only


class NameReader:
    """Reads one provider's names with what the list itself taught."""

    def __init__(self, rows: Sequence[groups.SourceRow], learned: profile.ListProfile):
        self.learned = learned
        self.proven = groups._proven_notes(rows)
        self._splits: dict[str, _Split] = {}
        self._said: dict[str, frozenset[str]] = {}
        self.packages: frozenset[str] = frozenset()
        self.areas: frozenset[str] = frozenset()
        self.suffixes: frozenset[str] = frozenset()
        behind: dict[str, set[tuple[str, ...]]] = defaultdict(set)
        before: dict[str, set[tuple[str, ...]]] = defaultdict(set)
        alone: set[tuple[str, ...]] = set()
        genres: Counter[str] = Counter()
        areas: Counter[str] = Counter()
        tongues: dict[str, Counter[str]] = defaultdict(Counter)
        dashed = Counter(word.group(1) for row in rows if (word := _WORD_DASH.match(self._split(row.name).text)))
        self.short_codes = sum(label.casefold() in profile._COUNTRY_INDEX for label in learned._space_labels) >= 8
        self.dashed = frozenset(word for word, count in dashed.items() if count >= 8)
        self.plus = frozenset(
            _key(word) for row in rows for word in re.findall(r"(\w+)\+(?=\s|$)", self._split(row.name).text))
        for row in rows:
            split = self._split(row.name)
            labels, _, own = self._labels(split, row.category)
            words = profile._name_words(" ".join(split.bare[a:b] for a, b in own))
            if not labels:
                alone.add(words)
            for key in {_key(label) for label in labels}:
                behind[key].add(words)
                tongues[key][" ".join(sorted(_LANGUAGES & self._category_words(row.category)))] += 1
            first = _AREA_WORD.match(split.text[slice(*own[0])]) if own else None
            if first and _key(first.group(1)) in profile._AREA_WORDS:
                areas[_key(first.group(1))] += 1
            if len(words) > 1:
                before[words[-1]].add(words)
            last = _words(split.notes[-1].text) if own and split.notes and split.notes[-1].end >= own[-1][1] else []
            if len(last) == 1:
                before[f"({last[0]})"].add((*words, last[0]))
            if comma := _GENRE_FIRST.match(split.text[slice(*own[0])] if own else ""):
                genres[_key(comma.group(1))] += 1
        # "IN-KN" stands in front of the names in "INR | Kannada".
        self.tongues = {
            label: language.capitalize() for label, found in tongues.items()
            if (language := max(found, key=found.__getitem__)) in _LANGUAGES
            and found[language] >= 5 and 4 * found[language] >= 3 * sum(found.values())}
        known = learned.catalog.markets
        # Behind a package ("PL | Canal+ | Eurosport 1") stand channels known by
        # themselves; behind a brand ("MC Radio | Gospel") they are not.
        self.packages = frozenset(
            label for label, names in behind.items()
            if 4 * sum(name in alone or bool(known(name)) for name in names) >= len(names))
        self.genres = frozenset(genre for genre, count in genres.items() if count >= 3)
        # Words that names in the guide catalogue begin with: "OSN TV", "Yes Network".
        self.openings = frozenset(
            words[0] for _, words in learned.catalog.ids.values() if len(words) > 1 and len(words[0]) > 2)
        self.openings -= {*_GENERAL, *_SAYS_NOTHING, *profile._GENERIC, *profile._COUNTRY_INDEX, *_LANGUAGES}
        self.areas = frozenset(area for area, count in areas.items() if count >= 8)     # "US Latin ESPN Deportes"
        # The same behind a name: "Das Erste Magenta", "TLC [ASTRO]", "RTS 1 EON".
        self.suffixes = frozenset(
            word for word, names in before.items()
            if len(names) >= 8 and len(plain := word.strip("()")) > 1 and not plain.isdigit()
            and plain not in (profile._GENERIC | set(profile._COUNTRY_INDEX) | _LANGUAGES | groups._COASTS | _PICTURE)
            and (bare := sum(bool(known(name[:-1])) for name in names)) >= (8 if len(plain) < 4 else 20)
            and 2 * bare >= len(names) and 10 * sum(bool(known(name)) for name in names) < len(names))

    def _split(self, name: str) -> _Split:
        if name not in self._splits:
            text = _NOTHING_ON.sub("|", _STAMP.sub(" ", written(name)))
            text = text if set(_words(text)) - _SAYS_NOTHING - set(profile._COUNTRY_INDEX) else written(name)
            self._splits[name] = _split(" ".join(text.split()))
        return self._splits[name]

    def _category_words(self, category: str) -> frozenset[str]:
        """The words of a category, with "24X7" as "24/7"."""
        if category not in self._said:
            self._said[category] = frozenset(_words(_ALWAYS_ON_CATEGORY.sub(" 24/7 ", written(category))))
        return self._said[category]

    def _is_known(self, text: str) -> bool:
        return bool(self.learned.catalog.markets(profile._name_words(text)))

    # -- labels ------------------------------------------------------------
    def _labels(
        self, split: _Split, category: str,
    ) -> tuple[list[str], list[str], list[tuple[int, int]]]:
        """(labels, words such as KIDS among them, the parts that are the channel's own)."""
        text = split.text
        parts = [part for part in split.parts if not self._says_nothing(text[slice(*part)], category)]
        if len(parts) == 1 and _key(text[slice(*parts[0])]) in profile._COUNTRY_INDEX:       # "TR - NOW HD"
            parts = [part for part in split.parts if set(_words(text[slice(*part)])) & _ANNOUNCES] or parts
        parts = parts or list(split.parts[-1:])
        said = self._category_words(category)
        labels: list[str] = []
        plain: list[str] = []
        if len(parts) > 1 and text.startswith("|") and text[parts[0][1]:].lstrip().startswith("|"):
            labels.append(text[slice(*parts.pop(0))])                               # "|TR.SPOR| EXXEN SPORT 3"
            plain.append(labels[-1])
        while parts:
            start, end = parts[0]
            piece = text[start:end]
            if len(parts) == 1 and _key(piece) in profile._AREA_WORDS:                        # "EX-YU: EXCLUSIVE"
                break
            if len(parts) > 1 and not _is_numbered(piece) and not _VERSUS.search(piece) and (
                    self.learned._is_label(piece) or _is_code(piece) and (              # "D-TR - EXXEN SPOR 3"
                        "-" in piece or _key(piece) in groups._INDIAN_LANGUAGES)):
                rest = text[slice(*parts[1])]
                if (len(parts) == 2 and _is_code(rest) and not _is_code(piece) and _key(piece) not in self.packages
                        and self._is_known(piece) and not self._is_known(f"{piece} {rest}")):
                    break  # "NICKELODEON | SI": the name comes first
                labels.append(piece)
                parts.pop(0)
                continue
            code = next((found for pattern in (profile._SPACE_LABEL, _CODE_DASH) if (found := pattern.match(piece))
                         and self._is_leading_code(found, piece, said, labels)), None)
            if code is None and (word := _WORD_DASH.match(piece) or _AREA_WORD.match(piece)):
                key = _key(word.group(1))
                if "-" in word.group():
                    label = key in said or key in profile._COUNTRY_INDEX or key in profile._NO_FEED_WORDS
                else:  # "Carib" in "INT | Caribbean"; "Asian (Hindi) Republic TV" in "US | Asian"
                    label = key in self.areas or not labels and any(
                        area in said and area != key and area.startswith(key) for area in _AREAS) or (
                        key in said and piece[word.end():word.end() + 1] in "([" and piece[-1:] not in ")]"
                        and not groups._network(key))                             # "TELEMUNDO (KDEN) PARKER"
                if label:
                    code = word
                    plain.append(word.group(1))
            if code is None or not _words(piece[code.end():]) or _key(piece[code.end():]) == "tv":  # "MY TV"
                break
            labels.append(code.group(1))
            start += code.end()
            while start < end and not text[start].isalnum() and text[start] in " -|:":
                start += 1
            for note in split.notes:  # the bracket after such a word is one as well
                if note.start == start:
                    start = note.end
                    while start < end and text[start] in " -|:":
                        start += 1
            parts[0] = (start, end)
        return labels, plain, parts

    def _is_leading_code(
        self, code: re.Match[str], piece: str, said: frozenset[str], labels: Sequence[str],
    ) -> bool:
        """Whether "GB DAZN 04" starts with a country, unlike "BR Fernsehen" and "US AT HOME"."""
        if code.group(1) in self.learned._space_labels:  # but "MY 62 Kansas City" is a station
            return not (groups._network(code.group(1)) and piece[code.end()].isdigit())
        key = _key(code.group(1))
        if "-" in code.group() and key in said:                    # "EPL-Everton" in "EPL | LIVE ONLY"
            return True
        if len(key) > 3 and profile.known_markets(key) and "-" not in code.group():     # "OMAN SPORT TV"
            return piece[code.end()] in "(["
        if key not in profile._COUNTRY_INDEX and key not in profile._AMBIGUOUS_CODES:
            return False
        # A list that writes most countries this way writes the others so too.
        return "-" in code.group() or key in said or piece[code.end()] in "([" or (
            (not labels or key in map(_key, labels)) and self.short_codes and not self._is_known(piece))

    # -- one name ----------------------------------------------------------
    def read(self, row: groups.SourceRow) -> Reading:
        split = self._split(row.name)
        text = split.text
        if profile._HEADING.match(text):
            return self._heading(split, row.category)
        labels, plain, own = self._labels(split, row.category)
        if not own:
            return Reading()
        home = {market for label in (*labels, *self._category_words(row.category))
                for market in profile.known_markets(_key(label))}
        if slot := self._slot(split, labels, own):
            name, notes, event = slot
            reading = self._plain(name, notes, row, home, slot=True)
            reading.event = self._event(text[slice(*event)], reading.text)
            countries = [profile.known_markets(_key(label)) for label in labels if len(_key(label)) > 1]
            reading.country = next((found[0] for found in countries if len(found) == 1), "")
            reading.shouting = _is_shouting(reading.text)
            return reading
        first = _key(text[slice(*own[0])])
        if len(own) == 2 and (first in profile._COUNTRY_INDEX or first in profile._NO_FEED_WORDS) and (
                _is_code(text[slice(*own[1])])):                     # "BD | BTV" in a list too short to teach its labels
            labels.append(text[slice(*own.pop(0))])
        tail: list[str] = []
        title = bool(_ALWAYS_ON_CATEGORY.search(row.category)) or any(map(_ALWAYS_ON.match, labels))
        while len(own) > 1 and (  # "BLOOMBERG |US|", "MINIMAX | SI", but "24/7 Narcos: Mexico"
                profile._COUNTRY_INDEX.get(_key(text[slice(*own[-1])])) or _is_code(text[slice(*own[-1])])) and not (
                title and text[own[-2][1]:own[-1][0]].strip() in {":", "-", "–"}):
            tail.append(text[slice(*own.pop())])
        begin, end = own[0][0], own[-1][1]
        behind = [note for note in split.notes if note.start >= begin and not any(
            end < start < note.start for start, _ in split.parts)]
        reading = self._plain(text[begin:end], [
            _Note(note.start - begin, note.end - begin, note.text) for note in behind], row, home)
        lead = [note.text for note in split.notes if note.end <= begin]
        names = []
        for label in (*labels, *lead, *tail):
            market = profile.known_markets(_key(label)) if len(_key(label)) > 1 else ()
            if len(market) == 1 and market[0] not in _SPOKEN_NEXT_DOOR.get(reading.country, ()):
                reading.country = market[0]
            elif self._says_nothing(label, row.category):
                reading.picture = f"{reading.picture} {label}".strip()
            elif not _ALWAYS_ON.match(label) and not set(_words(label)) <= profile._GENERIC:
                names.append(self.tongues.get(_key(label), label) if _is_code(label) else label)
        reading.index = split.index
        kept = self._kept_label([label for label in labels if label not in plain], [*lead, *plain],
                                reading.text, row.category)
        if kept:
            place = text.rfind(kept, 0, begin)
            colon = (place >= 0 and text[place + len(kept):begin].strip() == ":" and _key(kept) not in _LANGUAGES
                     and kept in labels)
            versus = _VERSUS.search(reading.text)
            reading.text = f"{kept}{':' if colon or versus else ''} {reading.text}"
            names = [name for name in names if _key(name) != _key(kept)]
        game = re.match(r"(\w+) \d{1,3} (?=\w.* (?:@|vs?\.?) )", reading.text)
        if game and _key(game.group(1)) in _LEAGUES:
            reading.text = f"{game.group().rstrip()}: {reading.text[game.end():]}"          # "WNBA 1 Sun @ Fever"
        reading.notes = (*reading.notes, *reversed(names))
        reading.title = title
        reading.shouting = _is_shouting(reading.text)
        return reading

    def _heading(self, split: _Split, category: str) -> Reading:
        texts = [split.text[a:b].strip(" #*=-_~•●▬═━■★✦") for a, b in split.parts]
        labels = []
        while len(texts) > 1 and self.learned._is_label(texts[0]):
            labels.append(texts.pop(0))
        text = " ".join(" ".join(texts).split())
        code, _, rest = text.partition(" ")
        if rest and len(code) < 4 and code.isupper() and _key(code) in profile._COUNTRY_INDEX and (
                profile.known_markets(_key(code)) == profile.known_markets(_key(category))):
            labels.append(code)
            text = rest
        countries = [found[0] for label in labels if len(found := profile.known_markets(_key(label))) == 1]
        return Reading(text=text, heading=True, shouting=_is_shouting(text), notes=tuple(labels[::-1]),
                       country=countries[0] if countries else "")

    @staticmethod
    def _slot(
        split: _Split, labels: Sequence[str], own: Sequence[tuple[int, int]],
    ) -> tuple[str, list[_Note], tuple[int, int]] | None:
        """(slot, its notes, where its event stands): "ESPN+ 154" of "US (ESPN+ 154) | NHL: ...".

        A numbered place for changing events. What stands behind it is the event.
        """
        text = split.text
        last = split.parts[-1]
        for before, part in zip(split.parts, split.parts[1:-1]):
            # "NHL FLORIDA - WINNIPEG | Sat 31 Jan 22:05 | 8K EXCLUSIVE | SE: VIAPLAY PPV 45"
            if _is_numbered(text[slice(*last)]) and set(_words(text[slice(*part)])) <= _SAYS_NOTHING:
                return text[slice(*last)], [], (split.parts[0][0], before[1])
        for note in split.notes:  # the first bracket behind nothing but short labels
            if any(end <= note.start and len(_key(text[start:end])) > 4
                   and not profile.known_markets(_key(text[start:end])) for start, end in split.parts):
                break
            if _is_numbered(note.text):
                return note.text, [], (note.end, len(text))
        start, end = own[0]
        head = text[start:end]
        behind = text[end:]
        # A dash is enough in "LIVE EVENT 26 - MAINSTAGE" and "NFL | 16 - Giants at Lions".
        dash = "|-" if {"event", "events", "ppv"} & set(_words(head)) or head.isdigit() else "|"
        if not re.match(rf"[\s)\]]*(?:\([^()]*\)\s*)*[:{dash}]", behind):
            return None
        if not any(char.isalpha() for char in head):  # "(Apple) (MLS) 001 | Chicago vs. Vancouver"
            brand = next((label for label in (
                *(note.text for note in reversed(split.notes) if note.end <= start), *reversed(labels))
                if not profile.known_markets(_key(label))), "")
            return (f"{brand} {head}", [], (end, len(text))) if brand else None
        if not _is_numbered(head):
            return None
        notes = [_Note(note.start - start, note.end - start, note.text) for note in split.notes
                 if start <= note.start and not re.search(rf"[:{dash}]", text[end:note.start])]
        end = max([end, *(note.end + start for note in notes)])
        return text[start:end], notes, (end, len(text))

    def _says_nothing(self, text: str, category: str) -> bool:
        """"4K", "ULTRA FHD", "LIVE", "8K EXCLUSIVE": no part of any channel's name."""
        words = _words(text)
        return bool(words) and all(
            self._is_picture(word, category) or word in _BEFORE_PICTURE or word in _SAYS_NOTHING
            or len(word) > 3 and word in self.suffixes for word in words
        ) and any(word not in _BEFORE_PICTURE for word in words)

    def _is_picture(self, word: str, category: str) -> bool:
        if word in groups._DOUBTFUL_NOTES:
            return (category, word) in self.proven
        return word in _PICTURE or bool(_PICTURE_SIZE.match(word))

    def _kept_label(self, labels: Sequence[str], others: Sequence[str], name: str, category: str) -> str:
        """The label that belongs to the name: "National League" of "Event 28"."""
        words = _words(name)
        if not any(char.isalpha() for char in name):  # "RUS - 1", but "UA - 1+1" and "24/7: 20/20" need no more
            return next((label for label in (*others[::-1], *labels[::-1])
                         if not self._says_nothing(label, category) and not _ALWAYS_ON.match(label)
                         and (re.fullmatch(r"\d{1,2}", name) or not _is_code(label))), "")
        known = self._is_known(name)
        bare = not known and all(word.isdigit() or word in _NUMBERED for word in words)
        general = not known and all(word.isdigit() or word in _GENERAL for word in words)
        said = self._category_words(category)
        for label in labels[::-1]:
            brand = self._brand(label)
            mine = set(_words(brand))
            if general and _key(brand) in self.openings and not mine <= set(words):
                return brand
            if not mine or mine <= set(words) or mine <= _SAYS_NOTHING | {"vip", "xxx"} or _ALWAYS_ON.match(brand):
                continue
            if not known and self._is_known(f"{brand} {name}"):  # "OSN | News"
                return brand
            league, *division = brand.split() or [""]
            if _key(league) in _LEAGUES and all(len(word) < 3 for word in division) and (   # "EFL CH"
                    bare or not known and not _NO_TEAM & set(words)):
                return league                                                # "MLB Toronto Blue Jays"
            if _key(brand) in self.packages or (_is_code(brand) or len(brand) < 4) and _key(brand) not in _LEAGUES and (
                    _key(brand) in profile._NO_FEED_WORDS or len(brand) < 4 or not self._is_known(brand)):
                continue
            if bare or not mine <= said:
                return brand
        return next((label for label in others[::-1] if bare and _key(label) in _LANGUAGES), "")

    @staticmethod
    def _brand(label: str) -> str:
        """A label without the country in it: "PINK" of "EX-YU PINK"."""
        if _key(label) in profile._COUNTRY_INDEX or not profile.known_markets(_key(label)):
            return "" if _key(label) in profile._COUNTRY_INDEX else label
        words = label.split()
        while words and profile._COUNTRY_INDEX.get(_key(words[0])):
            words.pop(0)
        while words and profile._COUNTRY_INDEX.get(_key(words[-1])):
            words.pop()
        return " ".join(words)

    # -- the parts of a name -----------------------------------------------
    @staticmethod
    def _event(text: str, slot: str) -> str:
        """What a slot announces, without the time stamp, repeats and the slot's own name."""
        text = profile._BRACKET.sub(
            lambda note: note.group() if set(_words(note.group())) - _PICTURE else " ", text)
        text = _DAY_FIRST.sub("", text)
        text = re.sub(r"\s+_+\s+", " - ", re.sub(r"(?<=\w)_\s+", ": ", text)).replace("_", "-")
        text = " · ".join(part.strip() for part in re.split(r"\|+|\s//\s", text)
                          if _words(part) and not set(_words(part)) <= _SAYS_NOTHING)
        text = re.sub(r"^\[([^\[\]]*)\]$", r"\1", text.strip())
        text = " ".join(text.split()).lstrip(" ·:;,-–—•)]}/").rstrip(" ·:;,-–—•/")
        if found := re.search(r"\(([^()]*(?:\([^()]*\)[^()]*)*)\)?$", text):
            before = text[:found.start()].rstrip()
            repeat = re.sub(r"\([^()]*\)?", " ", found.group(1))     # "Queens (NY) vs Bay - Men's (Queens (NY) vs Bay)"
            if before and _words(repeat) and (
                    set(_words(repeat)) <= set(_words(before)) or _VERSUS.search(repeat) and _VERSUS.search(before)):
                news = [note for note in re.findall(r"\(([^()]+)", found.group(1))      # "LA vs. NY (LA vs. NY (ESP))"
                        if not set(_words(note)) <= {*_words(before), *_US_STATES}]
                text = " ".join([before, *(f"({note.strip()})" for note in news)])
        if found := re.match(r"([^:·]{2,30})[:·]\s*(?=\S)", text):
            topic = found.group(1).strip()
            said = _words(topic)
            if set(said) <= {*_words(slot), "live"} or said == _words(text[found.end():])[:len(said)]:
                # "ESPN+: St John's vs. Butler", "WWE: WWE NXT"
                text = text[found.end():]
            elif topic.islower():                                     # "hockey: ", "fc: "
                text = f"{topic.capitalize() if len(topic) > 3 else topic.upper()}: {text[found.end():]}"
        words = set(_words(text))
        if not words or words <= _SAYS_NOTHING or len(words) < 2 and _is_code(text) or (
                len(words) < 5 and _COPY_NOTE.search(text)):
            return ""
        return text if text.count("(") == text.count(")") else re.sub(r"\s*\([^()]*$", "", text)

    def _plain(
        self, text: str, notes: Sequence[_Note], row: groups.SourceRow, home: set[str], *, slot: bool = False,
    ) -> Reading:
        """The channel's own text without picture words and notes about the copy."""
        reading = Reading()
        text = re.sub(r"\bL_(?=[AEIOUÉH])", "L'", text).replace("_", " ")           # "L_EQUIPE"
        text = re.sub(r"(?<=\w\w)-(?=TV\b)", " ", text)
        if (word := _WORD_DASH.match(text)) and word.group(1) in self.dashed:         # "HULU-MOVIES 1"
            text = f"{word.group(1)} {text[word.end():]}"
        picture: list[str] = []
        dropped: list[str] = []
        if re.match(r"(?i:YT) [^\W\d_]+ [^\W\d_]", text):                                  # "YT Bangla Sahib"
            text = f"   {text[3:]}"
            dropped.append("YouTube")
        if (role := _ROLE.match(text)) and _ALWAYS_ON_CATEGORY.search(row.category):      # "SINGER BABBU MAAN"
            text = " " * role.end() + text[role.end():]
            dropped.append(role.group().strip().capitalize())
        pieces: list[str] = []
        place = 0
        spoken = set(_words("".join(
            " " if any(note.start <= i < note.end for note in notes) else c for i, c in enumerate(text))))
        for note in notes:
            piece = re.sub(r"(?<=\w) \+\s*$", "+ ", text[place:note.start])         # "@prende + (Mexicali)"
            south_dakota = _CALL_SIGN.match(note.text) and re.search(r"[A-Za-z]{3} SD\s*$", piece)
            pieces.append(self._without_picture(piece, row.category, picture) + " SD" * bool(south_dakota))
            added = self._note(note.text, spoken, row, home, picture, dropped)
            game = " " in added and "(" not in added and _VERSUS.search(text)
            pieces.append(f"({added})" if game else added)                     # "Giants @ Rams (Spanish Broadcast)"
            place = max(place, note.end)
        pieces.append(self._without_picture(text[place:], row.category, picture))
        name = re.sub(r"\s+([,:;])", r"\1", " ".join(" ".join(pieces).split()))
        if _ALWAYS_ON.match(name) and _ALWAYS_ON_CATEGORY.search(row.category):
            rest = _ALWAYS_ON.sub("", name).lstrip(" :-|")
            name = rest if sum(char.isalpha() for char in rest) > 1 else name
        if (genre := _GENRE_FIRST.match(name)) and _key(genre.group(1)) in self.genres:
            pieces = [piece.strip() for piece in name[genre.end():].split(",") if _words(piece)]
            name = ", ".join({_key(piece): piece for piece in reversed(pieces)}.values()) or name
        name = re.sub(  # "CANAL+PREMIER LEAGUE", but "Crime+Investigation"
            r"(\w+)\+(?=[A-Za-z]{2})", lambda word: word.group() + " " * (_key(word.group(1)) in self.plus), name)
        name = re.sub(r"(?<=\w) \+(?= \d|$)(?<!^\d \+)", "+", name)         # "Punjabi +", "LIGUE1 + 10", not "1 + 1"
        tokens = name.split()
        while len(tokens) > 1 and (key := _key(tokens[-1])) and (
                key in self.suffixes or key in _BARE_SIZES and not slot and "radio" not in spoken):
            (dropped if key in self.suffixes else picture).append(tokens.pop().strip("()[]"))
        name = re.sub(r"(?i)\b(\w{3,}) (\1)\b",                          # "Claro CLARO SPORTS 3"
                      lambda twice: twice.group(1 if twice.group(1) != twice.group(2) else 0), " ".join(tokens))
        name = self._station(_tidy(name), dropped)
        reading.text, reading.picture, reading.notes = name, " ".join(picture), tuple(dropped)
        return reading

    @staticmethod
    def _station(name: str, dropped: list[str]) -> str:
        """An American station: its network, number and city, in that order."""
        if (found := _CITY_FIRST.match(name)) and groups._network(found["network"].split()[0]):
            dropped.append(found["sign"])
            name = f"{found['network']} {found['city']}, {found['state']}"
        elif (found := _STATE_FIRST.match(name)) and groups._network(found["network"].split()[0]) and (
                found["state"].casefold() in _US_STATES):
            name = f"{found['network']} {found['city']}, {found['state']}"
        elif (found := re.match(r"([A-Za-z]+)-(\S+)$", name)) and groups._network(found[1]) and (
                _CALL_SIGN.match(found[2])):                                             # "PBS-KMOS"
            name = f"{found[1]} {found[2].partition('-')[0]}"
        head, _, rest = name.partition(" ")
        signs = [note for note in dropped if _CALL_SIGN.match(note)]
        if signs and groups._network(head):
            number = head.lstrip("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")  # "ABC13 Hampton Roads"
            network = head[:len(head) - len(number)]
            name = " ".join(filter(None, (network.upper() if network.islower() else network, number, rest)))
            if all(word.isdigit() or word in _US_STATES for word in _words(rest)):
                # Nothing else says which station it is: "PBS (WNMU) MI".
                name = re.sub(r"^\S+(?: \d+)?", lambda found: f"{found.group()} {signs[0]}", name)
                dropped.remove(signs[0])
        return name

    def _without_picture(self, text: str, category: str, picture: list[str]) -> str:
        kept = []
        tokens = groups._QUALITY_PLUS.sub(r"\1", groups._CODEC.sub(r"h\1", text)).split(" ")
        for place, token in enumerate(tokens):
            words = _words(token)
            following = _words(" ".join(tokens[place + 1:]))[:1]
            if words and all(self._is_picture(word, category) for word in words) or (
                    len(words) == 1 and words[0] in _BEFORE_PICTURE
                    and following and self._is_picture(following[0], category)):
                picture.append(token.strip("()[]-*'\""))
                continue
            token = re.sub(r"^[FU]?HD(\d{1,2})$", r"\1", token)                    # "Bein Sports HD1"
            if glued := _GLUED_PICTURE.match(token):
                own = next(filter(None, glued.groups()))
                picture.append(token[len(own):].strip("-_"))
                token = own
            kept.append(token)
        return " ".join(kept)

    def _note(
        self, text: str, spoken: set[str], row: groups.SourceRow, home: set[str],
        picture: list[str], dropped: list[str],
    ) -> str:
        """What a bracketed note adds to the name; what it says about the copy is dropped."""
        words = _words(text)
        if not words or set(words) <= spoken:
            return ""
        if self._says_nothing(text, row.category):
            if words[0] in {"backup", "back", "bk", "bkp"}:
                dropped.append("Backup")
            else:
                picture.append(text)
            return ""
        station, _, city = (part.strip() for part in re.sub(
            r"\s+[-/]\s*|\s*[-/]\s+", "\x00", text).partition("\x00"))
        if _CALL_SIGN.match(station) and _key(station) not in groups._COASTS | profile._GENERIC:
            # "(WABC)", "(WGTU -Traverse City)"
            dropped.append(station)
            return city
        key = _key(text)
        market = profile._COUNTRY_INDEX.get(key, ())
        if len(market) == 1 and key not in _LANGUAGES | _NATIONS and home:
            if set(market) & (home | {near for place in home for near in _SPOKEN_NEXT_DOOR.get(place, ())}):
                dropped.append(text)
                return ""
            return _COUNTRY_NAMES[market[0]] if len(key) < 4 else text  # "The Office (UK)"
        shout = _is_shouting(text) and len(words) == 1 and not _is_shouting(row.name)
        if key in {"west", "pacific", "alt", "alternate"} or re.fullmatch(r"\+ ?\d+ ?[hH]?", text):
            return text
        if (key == "east" or key in _FREE_SERVICES or f"({key})" in self.suffixes or _COPY_NOTE.search(key)
                or not text.isdigit() and (len(key) <= 3 or _is_code(text) or shout)):
            dropped.append(text)
            return ""
        return f"({text})" if any(char.isdigit() for char in text) else text


def _is_numbered(text: str) -> bool:
    """"ESPN+ 154", "UEFA TV 32", "NFL 01": words and then a number."""
    words = [word for word in _words(text) if word not in _PICTURE]
    while len(words) > 2 and len(words[-1]) == 1 and words[-1].isalpha():
        words.pop()
    return len(words) > 1 and words[-1].isdigit() and len(words[-1]) < 5 and all(
        re.search(r"[^\W\d_]", letters) for letters in (text, "".join(words)))


def _tidy(name: str) -> str:
    """No separators or stray signs at the ends; one kind of dash inside."""
    name = re.sub(r"\(\s*\)|\[\s*\]", " ", name)
    for opening, closing in ("()", "[]"):
        while name.count(closing) > name.count(opening):       # "La Chaine Disney (FR))"
            name = name[::-1].replace(closing, "", 1)[::-1]
    name = re.sub(r"\s*\|+\s*", " - ", " ".join(name.split()))
    name = re.sub(r"^[^\w&#+(¡¿@'\"]+|[\s|:;,/_=~*<>^–—-]+$", "", name)
    return re.sub(r"^& ", "&", " ".join(name.split()))         # "&Pictures"


# --- The name of every row -------------------------------------------------
def _spelled(reading: Reading, spelling: Spelling, loud: bool) -> str:
    """The reading's name in ordinary capitals."""
    text = spelling.spaced(reading.text)
    if not reading.shouting:
        return spelling.even(text)
    network = bool(groups._network((_words(text) or [""])[0]))
    name = spelling.write(
        text, state=network or reading.country == "us", station=network, loud=loud, title=reading.title)
    if network and re.search(r"[a-z.] [A-Z]{2}$", name) and _lower(name[-2:]) in _US_STATES:
        name = f"{name[:-3]}, {name[-2:]}"                                             # "FOX 24 Fort Smith, AR"
    return name


def _best(names: Sequence[tuple[str, bool]], spelling: Spelling) -> str:
    """One name for the copies of a channel, from (name, written in capitals only)."""
    letters = Counter("".join(_words(name)) for name, _ in names)
    exact = Counter(name for name, _ in names)
    words = Counter(word for name, _ in names for word in set(_words(name)))

    def order(item: tuple[str, bool]) -> tuple:
        name, shouting = item
        station = bool(groups._network(name.split()[0]))
        mine = set(_words(name))
        return (
            station and not re.search(r"\d", name),                                        # "ABC 27 Harrisburg"
            station and any(_CALL_SIGN.match(word) for word in name.split()[1:]),
            -letters["".join(_words(name))], shouting, -sum(ord(char) > 127 for char in name), -exact[name],
            -len(re.findall(r"[^\W\d_] (?:\d|TV\b)", name)),                               # "CTV 2", not "CTV2"
            -sum(words[word] for word in mine) / max(1, len(mine)),       # what most copies say: "FOX 19 Cincinnati"
            -spelling.usual(name), len(name), name)

    return min(names, key=order)[0]


def display_names(
    rows: Sequence[groups.SourceRow], readings: Mapping[str, Reading],
    joined: Mapping[str, groups.ChannelGroup], spelling: Spelling,
) -> dict[str, str]:
    """The name to show for every row of one server, by stream ID.

    All copies of a channel share one name. Two channels of one category never
    do where their labels, brackets, numbers or picture tell them apart.
    """
    members: dict[str, list[groups.SourceRow]] = defaultdict(list)
    for row in rows:
        group = joined.get(row.stream_id)
        members[f"={group.group_id}" if group else row.stream_id].append(row)
    names: dict[str, str] = {}
    spoken = [reading.shouting for reading in readings.values() if re.search(r"[^\W\d_]{5}", reading.text)]
    loud = 2 * sum(spoken) > len(spoken)
    for entry, found in members.items():
        read = [readings[row.stream_id] for row in found]
        options = [(_spelled(item, spelling, loud), item.shouting) for item in read if _words(item.text)]
        name = _best(options, spelling) if options else _tidy(written(found[0].name)) or found[0].name
        if read[0].event:
            event = " · ".join(
                spelling.write(part) if _is_shouting(part) and re.search(r"[^\W\d_]{5}", part) else part
                for part in read[0].event.split(" · "))                                 # but "CIN @ HOU"
            name = f"{name}: {event}"
        names[entry] = name
    by_category: dict[str, dict[str, list[groups.SourceRow]]] = defaultdict(lambda: defaultdict(list))
    for entry, found in members.items():
        for row in found:
            by_category[row.category][entry].append(row)
    for entries in by_category.values():
        alike: dict[str, list[str]] = defaultdict(list)
        for entry in entries:
            alike[names[entry].casefold()].append(entry)
        for same in alike.values():
            if len(same) > 1:
                names.update(_told_apart({
                    entry: [readings[row.stream_id] for row in entries[entry]] for entry in same}, names))
    return {row.stream_id: f"— {names[entry]} —" if readings[row.stream_id].heading else names[entry]
            for entry, found in members.items() for row in found}


def _told_apart(same: Mapping[str, Sequence[Reading]], names: Mapping[str, str]) -> dict[str, str]:
    """The names of channels that read alike, each with what its provider tells it apart by."""
    def common(values: Iterable[str]) -> str:
        found = set(values)
        return found.pop() if len(found) == 1 else ""  # copies of one channel that disagree say nothing

    shared = set.intersection(*(
        {_lower(note) for note in item.notes} for found in same.values() for item in found))

    def note(item: Reading, wanted: slice) -> str:
        return " ".join([text for text in item.notes if _lower(text) not in shared][wanted])

    clues: list[dict[str, str]] = [
        {entry: common(value(item) for item in found) for entry, found in same.items()} for value in (
            lambda item: _COUNTRY_NAMES.get(item.country, ""),
            lambda item: note(item, slice(1)),
            lambda item: note(item, slice(1, None)),
            lambda item: f"#{int(item.index)}" if item.index else "",
        )]
    clues.append({entry: _picture_of(found) for entry, found in same.items()})
    result = {entry: names[entry] for entry in same}
    pending = [list(same)]
    while pending:
        entries = pending.pop()
        kinds = [len({clue[entry].casefold() for entry in entries}) for clue in clues]
        if len(entries) < 2 or max(kinds) < 2:
            continue
        clue = clues[kinds.index(max(kinds))]  # the one that tells most of them apart
        apart: dict[str, list[str]] = defaultdict(list)
        for entry in entries:
            apart[clue[entry].casefold()].append(entry)
            if clue[entry]:
                result[entry] = f"{result[entry]} · {clue[entry]}"
        pending.extend(apart.values())
    return result


_PICTURE_NAMES: Mapping[str, tuple[int, str]] = {
    "8k": (9, "8K"), "4k": (8, "4K"), "uhd": (8, "4K"), "2160p": (8, "4K"), "fhd": (7, "FHD"), "1080p": (7, "FHD"),
    "1080": (7, "FHD"), "hd": (6, "HD"), "720p": (6, "HD"), "720": (6, "HD"), "raw": (5, "RAW"), "hevc": (4, "HEVC"),
    "sd": (3, "SD"), "576p": (3, "SD"), "480p": (2, "SD"), "480": (2, "SD"), "lq": (1, "LQ"),
}


def _picture_of(found: Sequence[Reading]) -> str:
    """The best picture among a channel's copies: "4K"."""
    return max((_PICTURE_NAMES.get(word, (0, "")) for item in found for word in _words(item.picture)),
               default=(0, ""))[1]


def names_by_server(
    rows: Mapping[str, Sequence[groups.SourceRow]], learned: Mapping[str, profile.ListProfile],
    joined: Mapping[str, Mapping[str, groups.ChannelGroup]], guide_ids: Iterable[str] = (),
) -> dict[str, dict[str, str]]:
    """The name to show for every row, by server and stream ID."""
    readings: dict[str, dict[str, Reading]] = {}
    for server_id, found in rows.items():
        reader = NameReader(found, learned[server_id])
        readings[server_id] = {row.stream_id: reader.read(row) for row in found}
    every = [reading for read in readings.values() for reading in read.values()]
    spelling = Spelling(
        [*(reading.text for reading in every), *Spelling.guide_names(guide_ids)], [reading.event for reading in every])
    names = {server_id: display_names(found, readings[server_id], joined.get(server_id, {}), spelling)
             for server_id, found in rows.items()}
    return _agreed(names, readings, guide_ids, spelling)


def _agreed(
    names: Mapping[str, Mapping[str, str]], readings: Mapping[str, Mapping[str, Reading]], guide_ids: Iterable[str],
    spelling: Spelling,
) -> dict[str, dict[str, str]]:
    """[names] with one use of capitals where lists and the guide write the same channel: "Euronews" for "EuroNews".

    A name that a provider or the guide wrote in small letters too says more than one read from capitals only.
    """
    def key(text: str, country: str) -> tuple[str, str]:
        return _lower(text), "" if len(text) > 3 else country or f"?{text}"            # "bTV" and "BTV" are two

    votes: dict[tuple[str, str], Counter[str]] = defaultdict(Counter)
    for server_id, found in names.items():
        mine: dict[tuple[tuple[str, str], str], int] = {}
        for stream_id, name in found.items():
            form = (key(base := name.partition(" · ")[0], readings[server_id][stream_id].country), base)
            mine[form] = max(mine.get(form, 0), 1 if readings[server_id][stream_id].shouting else 2)
        for (channel, form), weight in mine.items():
            votes[channel][form] += weight
    forms: Counter[tuple[tuple[str, str], str]] = Counter()
    for guide_id in set(guide_ids):
        form = " ".join(_ONE_SPELLING.get(word.casefold(), word) for word in Spelling.guide_names([guide_id])[0].split()
                        if word.casefold() not in _PICTURE)
        country = re.search(r"\.([a-z]{2})\d*\Z", guide_id)
        channel = key(form, country.group(1) if country else "")
        if channel not in votes:
            continue
        if not form.isupper() and (evened := spelling.even(form)).casefold() == form.casefold():
            form = evened
        capitals = [word for word in _LETTERS.findall(form) if len(word) > 2 and word.isupper() and _can_be_said(word)]
        small = {*re.findall(r"(?:(?<=[ -])|(?<=^))[a-z]{2,}(?![^\W\d_])", form)} - _LEFT_SMALL
        if not small and len(capitals) < 2 and not any(len(word) > 3 for word in capitals) and (
                not re.match(r"[a-z]{2,}\b", form)):
            forms[channel, form] += 1                                # not "B4U KADAK", "Polsat JIM JAM", "fyi"
    for (channel, form), count in forms.items():
        votes[channel][form] += min(4, count + 1)

    def best(name: str, country: str) -> str:
        base, dot, note = name.partition(" · ")
        forms = votes[key(base, country)]
        return f"{max(forms, key=lambda form: (forms[form], form == base, form))}{dot}{note}"

    return {server_id: {stream_id: best(name, readings[server_id][stream_id].country) for stream_id, name in found.items()}
            for server_id, found in names.items()}
