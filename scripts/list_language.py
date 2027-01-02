"""The language that a list is made for, from the words its folders are written in.

Many lists never write a language, because their people all speak the same one. Their folders are called "ACCIÓN",
"Estrenos 2026" and "Netflix", and every film in them is in Spanish. Going by the work alone, such a film would count as
English. So a folder in Spanish words is Spanish, and where nearly all folders that tell anything say the same, those that
tell nothing ("Netflix", "4K") are as well.

English words prove nothing: lists for people from everywhere use them, too. A list whose folders are partly English and
partly Spanish has no language of its own.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Mapping
from functools import lru_cache
import re
import unicodedata

_APOSTROPHES = re.compile("['\u2019\u02bc`\u00b4\u2018]")
# Letters that decomposing leaves alone, and the Arabic ones that lists write either way.
_LETTERS = str.maketrans({
    "ø": "o", "ł": "l", "đ": "d", "ð": "d", "ħ": "h", "ı": "i", "æ": "ae", "œ": "oe", "þ": "th",
    "أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})


@lru_cache(maxsize=65536)
def words(name: str) -> tuple[str, ...]:
    """The words of a name in small letters, without accents and signs."""
    text = unicodedata.normalize("NFKD", _APOSTROPHES.sub("", name).casefold().translate(_LETTERS)).translate(_LETTERS)
    return tuple("".join(
        letter if letter.isalnum() or unicodedata.category(letter) == "Mc" else " "
        for letter in text if not unicodedata.combining(letter) or unicodedata.category(letter) == "Mc").split())


def _by_word(of_language: Mapping[str, str]) -> dict[str, frozenset[str]]:
    found: dict[str, set[str]] = defaultdict(set)
    for language, text in of_language.items():
        for word in words(text):
            found[word].add(language)
    return {word: frozenset(languages) for word, languages in found.items()}


# How languages call themselves, and how they say that something is dubbed or subtitled. "Cine Francés" tells where films were
# made, and "Films Français" what is spoken.
NATIVE = {word: next(iter(languages)) for word, languages in _by_word({
    "ar": "عربي عربية العربية بالعربي بالعربية مدبلج مدبلجة مترجم مترجمة", "bg": "български българско българска", "bn": "বাংলা",
    "cs": "čeština česky český české česká", "da": "dansk danske dansksproget",
    "de": "deutsch deutsche deutscher deutsches deutschsprachig", "el": "ελληνικά ελληνική ελληνικές ελληνικό",
    "es": "español española españoles castellano castellana latino latina latinoamericano doblado doblada subtitulado subtitulada",
    "fa": "فارسی دوبله", "fi": "suomi suomeksi suomalainen suomalaiset",
    "fr": "français française françaises francophone truefrench vostfr subfrench", "gu": "ગુજરાતી", "he": "עברית", "hi": "हिन्दी हिंदी",
    "hr": "hrvatski hrvatska hrvatske", "hu": "magyar magyarul szinkronos feliratos", "it": "italiano italiana italiani italiane",
    "ja": "日本語", "kn": "ಕನ್ನಡ", "ko": "한국어 한국", "ml": "മലയാളം", "mr": "मराठी",
    "nl": "nederlands nederlandse nederlandstalig ondertiteld nlgesproken", "no": "norsk norske", "pa": "ਪੰਜਾਬੀ",
    "pl": "polski polskie polska lektor napisy", "pt": "português portuguesa brasileiro brasileira brasileiros dublado dublada "
    "dublados legendado legendada legendados", "ro": "română românesc românești", "ru": "русский русские русская русское",
    "sk": "slovenčina slovensky slovenský slovenské", "sq": "shqip shqiptar shqiptare", "sr": "srpski srpska srpske srpsko српски",
    "sv": "svenska svensk svenskt", "ta": "தமிழ்", "te": "తెలుగు", "th": "ไทย", "tr": "türkçe türk dublaj dublajlı altyazılı",
    "uk": "українська українські українською", "ur": "اردو", "zh": "中文 国语 國語 粤语 粵語",
}).items()}

# The words for kinds of films and shows. One that several languages have tells which of them it can be.
_KINDS = _by_word({
    "ar": "افلام أفلام مسلسلات كوميديا اكشن رعب دراما اطفال كرتون وثائقي برامج مسرحيات رمضان",
    "bg": "филми сериали екшън комедия комедии ужаси анимация приключенски семейни детски криминални драма",
    "cs": "filmy seriály akční komedie horor horory pohádky rodinné dobrodružné válečné krimi novinky dokumentární animované "
          "české zahraniční romantické",
    "da": "film serier komedie gyser børn børnefilm familie eventyr krig nyheder dokumentar tegnefilm danske julefilm",
    "de": "filme serien komödie komödien krimi abenteuer familie kinder kinderfilme zeichentrick neuheiten neu dokumentationen "
          "dokus liebesfilme weihnachten krieg heimatfilm klassiker neuerscheinungen kinofilme",
    "el": "ταινίες σειρές κωμωδία κωμωδίες δράση δράσης τρόμου παιδικά παιδικές θρίλερ οικογενειακές περιπέτεια ελληνικές "
          "ξένες ντοκιμαντέρ",
    "en": "movies films film series movie comedy comedies horror crime family kids war adventure mystery history shows new releases "
          "latest science documentaries documentary romance romantic classics christmas drama thriller action animation animated "
          "western musical musicals music sport sports suspense fantasy cinema",
    "es": "películas peliculas series acción comedia comedias terror infantil infantiles niños estrenos estreno novelas telenovelas "
          "documentales ciencia ficción animación suspenso suspense aventura aventuras familiar bélicas bélico clásicas clásicos "
          "vaqueros oeste musicales deportes crimen misterio romántica románticas navidad dibujos animados guerra cine",
    "fa": "فیلم سریال کمدی ترسناک ایرانی خارجی کودک مستند",
    "fi": "elokuvat elokuva sarjat komediat toiminta kauhu jännitys lastenelokuvat perhe seikkailu uutuudet dokumentit kotimaiset",
    "fr": "films séries comédie comédies horreur épouvante enfants nouveautés documentaires policier policiers aventure aventures "
          "guerre famille familial jeunesse dessins animés spectacles noël romantique fantastique",
    "he": "סרטים סדרות קומדיה אקשן אימה ילדים דרמה מתח",
    "hr": "filmovi serije komedije akcijski horori crtani dječji obiteljski pustolovni ratni domaći strani povijesni",
    "hu": "filmek sorozatok vígjáték akció horror mese mesék gyerek kaland háborús családi újdonságok dokumentumfilmek krimi "
          "romantikus",
    "it": "film azione commedia commedie orrore fantascienza animazione bambini novità documentari avventura guerra famiglia "
          "cartoni thriller giallo storico prima visione natale",
    "nl": "films series actie komedie avontuur kinderen kinderfilms kinderseries oorlog familie nieuw documentaires misdaad "
          "jeugd kerst kerstfilms nederlandse",
    "no": "filmer serier komedie skrekk barn familie eventyr krig nyheter dokumentar barnefilm julefilmer",
    "pl": "filmy seriale akcja komedia komedie bajki dzieci nowości dokumentalne przygodowe wojenne familijne animowane "
          "kryminał obyczajowe zagraniczne sensacyjne świąteczne",
    "pt": "filmes séries ação comédia terror infantil lançamentos lançamento novelas documentários ficção científica animação "
          "suspense aventura guerra faroeste desenhos família nacionais nacional clássicos crime drama",
    "ro": "filme seriale acțiune comedie groază desene animate copii noutăți documentare aventură război familie dragoste "
          "polițiste istorice",
    "ru": "фильмы сериалы боевики боевик комедии комедия ужасы фантастика мультфильмы мультсериалы детские новинки документальные "
          "приключения военные семейные мелодрамы детективы",
    "sk": "filmy seriály akčné komédie horory rozprávky rodinné dobrodružné vojnové novinky dokumentárne",
    "sq": "filma seriale komedi aksion vizatimor vizatimore humor fëmijë animuar",
    "sr": "filmovi serije komedije akcioni horori crtani dečiji dečji porodični avantura ratni domaći strani филмови серије",
    "sv": "filmer serier komedi komedier skräck barn barnfilm familj äventyr krig nyheter dokumentär dokumentärer tecknat "
          "julfilmer",
    "tr": "filmler filmleri dizi diziler dizileri aksiyon komedi korku gerilim bilim kurgu animasyon çocuk aile macera savaş "
          "belgesel belgeseller yerli yabancı romantik yeni eklenen polisiye tarih",
    "uk": "фільми серіали бойовики комедії жахи фантастика мультфільми дитячі новинки документальні пригоди воєнні сімейні",
})

LEAST_FOLDERS = 3  # have to tell a language before the others count as that
SHARE = 0.8  # of the titles in folders that tell something
LEAST_TOLD = 0.2  # of all titles


def possible(folder: str) -> frozenset[str]:
    """The languages that the words of a folder can be: Romanian for "Filme Acțiune", and German as well for "Filme"."""
    spelled = words(folder)
    native = {NATIVE[word] for word in spelled if word in NATIVE}
    if native:
        return frozenset(native) if len(native) == 1 else frozenset()
    found: frozenset[str] | None = None
    for word in spelled:
        languages = _KINDS.get(word)
        if languages:
            found = languages if found is None else found & languages
    return found or frozenset()


class Audience:
    """Which language the folders of a list stand for."""

    def __init__(self, titles: Mapping[str, int], said: Mapping[str, str | None]):
        """``titles``: how many titles each folder has. ``said``: the language that a code or a name in the folder tells."""
        self._possible = {folder: possible(folder) for folder in titles}
        told: Counter[str] = Counter()
        folders: Counter[str] = Counter()
        for folder, count in titles.items():
            language = said.get(folder) or self._alone(folder)
            if language:
                told[language] += count
                folders[language] += 1
        self.main: str | None = None
        if told:
            language, count = told.most_common(1)[0]
            if (language != "en" and folders[language] >= LEAST_FOLDERS and count >= SHARE * told.total()
                    and told.total() >= LEAST_TOLD * sum(titles.values())):
                self.main = language

    def _alone(self, folder: str) -> str | None:
        languages = self._possible[folder]
        return next(iter(languages)) if len(languages) == 1 else None

    def language(self, folder: str) -> str | None:
        """The language of a folder whose name has no code and no language's English name."""
        languages = self._possible.get(folder, frozenset())
        if self.main and (not languages or self.main in languages or "en" in languages):  # "Netflix", "Novelas Turcas", "Kids"
            return self.main
        language = self._alone(folder)
        return language if language != "en" else None
