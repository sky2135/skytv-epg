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


# How languages call themselves, what others call English, and the words with which only one language says that something is
# dubbed or subtitled. "Cine Francés" tells where films were made, and "Films Français" what is spoken.
NATIVE = {word: next(iter(languages)) for word, languages in _by_word({
    "ar": "عربي عربية العربية بالعربي بالعربية مدبلج مدبلجة مترجم مترجمة", "bg": "български българско българска", "bn": "বাংলা",
    "cs": "čeština česky český české česká", "da": "dansk danske dansksproget",
    "de": "deutsch deutsche deutscher deutsches deutschsprachig omu untertitelt synchronisiert",
    "el": "ελληνικά ελληνική ελληνικές ελληνικό μεταγλωττισμένα υπότιτλους υπότιτλοι",
    "en": "inglés inglese inglesa inglês anglais anglaise anglaises englisch englische engels engelstalig angielski angielskie "
          "angličtina anglický engleză englanti engelsk engelska engelske ingilizce английский английские إنجليزي إنجليزية انكليزي",
    "es": "español española españoles castellano castellana latino latina latinoamericano doblado doblada doblados dobladas "
          "subtitulado subtitulada subtitulados subtituladas vose",
    "fa": "فارسی دوبله زیرنویس", "fi": "suomi suomeksi suomalainen suomalaiset tekstitetty puhuttu",
    "fr": "français française françaises francophone truefrench vostfr subfrench", "gu": "ગુજરાતી", "he": "עברית מדובב", "hi": "हिन्दी हिंदी",
    "hr": "hrvatski hrvatska hrvatske", "hu": "magyar magyarul szinkronos feliratos",
    "it": "italiano italiana italiani italiane sottotitolato sottotitolati doppiato doppiati", "ja": "日本語", "kn": "ಕನ್ನಡ",
    "ko": "한국어 한국", "ml": "മലയാളം", "mr": "मराठी",
    "nl": "nederlands nederlandse nederlandstalig ondertiteld nlgesproken nagesynchroniseerd", "no": "norsk norske", "pa": "ਪੰਜਾਬੀ",
    "pl": "polski polskie polska lektor napisy", "pt": "português portuguesa brasileiro brasileira brasileiros dublado dublada "
    "dublados legendado legendada legendados", "ro": "română românesc românești", "ru": "русский русские русская русское дубляж озвучка",
    "sk": "slovenčina slovensky slovenský slovenské", "sq": "shqip shqiptar shqiptare", "sr": "srpski srpska srpske srpsko српски",
    "sv": "svenska svensk svenskt textad dubbat", "ta": "தமிழ்", "te": "తెలుగు", "th": "ไทย", "tr": "türkçe türk dublaj dublajlı altyazılı",
    "uk": "українська українські українською", "ur": "اردو", "vi": "vietsub", "zh": "中文 国语 國語 粤语 粵語",
}).items()}

# How lists say that the sound is theirs, and that it is the film's own, mostly with subtitles.
_DUBBED, _SUBTITLED = (frozenset(words(text)) for text in (
    "dub dubs dubbed dubbing doblado doblada doblados dobladas doblaje dublado dublada dublados dublat dublate dublaj dublajlı doublé "
    "doublée doublés doublage synchro synchronisiert lektor dabing dabované dabovaný doppiato doppiati doppiata nagesynchroniseerd "
    "gesproken nlgesproken szinkron szinkronos дубляж дублированный дублированные озвучка дублирани μεταγλωττισμένα μεταγλωττισμένες "
    "dubbat dubbade dubbet puhuttu sinhronizovano sinhronizovani sinhronizirano sinhronizirani sinkronizirano sinkronizirani dubluar "
    "دوبله مدبلج مدبلجة מדובב מדובבים",
    "sub subs subbed subtitle subtitles subtitled subtitulado subtitulada subtitulados subtituladas legendado legendada legendados "
    "legendadas legendas napisy napisami altyazı altyazılı vost vostfr vosta vose vosi vo vos omu ov untertitel untertitelt originalton "
    "originalfassung originalversion titulky titulkami sottotitolato sottotitolati sottotitoli ondertiteld ondertiteling feliratos "
    "субтитры субтитрами субтитри υπότιτλοι υπότιτλους subtitrat subtitrate undertekst undertekster undertexter textad textade tekstet "
    "tekstitetty titlovano titlovani prevedeno prevedeni titra مترجم مترجمة زیرنویس כתוביות vietsub"))
_ORIGINAL = re.compile(r"\b(?:version[ei]? original[ei]?|versao original|original version|audio original)\b")
_INITIALS = re.compile(r"(?<![^\W_])((?:[^\W\d_]\.){2,}[^\W\d_]?)\.?")  # "V.O.S.E."


def way(name: str) -> str | None:
    """Whether a name says that the copies are dubbed ("dub"), have their own sound ("sub") or that there are both ("mixed")."""
    spelled = words(_INITIALS.sub(lambda letters: letters[0].replace(".", ""), name))
    is_dubbed = not _DUBBED.isdisjoint(spelled)
    is_subtitled = not _SUBTITLED.isdisjoint(spelled) or bool(_ORIGINAL.search(" ".join(spelled)))
    return "mixed" if is_dubbed and is_subtitled else "dub" if is_dubbed else "sub" if is_subtitled else None


# The words for kinds of films and shows. One that several languages have tells which of them it can be, and together with
# English it proves nothing: "Thriller". Croatia, Serbia and Bosnia watch the same lists, so their words are one.
_KINDS = _by_word({
    "ar": "افلام أفلام مسلسلات كوميديا اكشن رعب دراما اطفال كرتون وثائقي برامج مسرحيات رمضان",
    "bg": "филми сериали екшън комедия комедии ужаси анимация приключенски приключения семейни детски криминални драма трилър "
          "фентъзи уестърн документални нови военни романтични фантастика",
    "cs": "filmy seriály akční komedie horor horory pohádky rodinné dobrodružné válečné krimi novinky dokumentární dokumenty "
          "animované zahraniční romantické životopisné historické drama fantasy musical sport thriller western",
    "da": "serier komedie gyser børn børnefilm familie eventyr krig nyheder dokumentar tegnefilm julefilm krimi romantik spænding "
          "action animation drama fantasy horror musical sport thriller western",
    "de": "filme serien komödie komödien krimi abenteuer familie kinder kinderfilme zeichentrick neuheiten neu neue "
          "dokumentationen dokus dokumentarfilme liebesfilme weihnachten krieg kriegsfilme heimatfilm klassiker neuerscheinungen "
          "kinofilme spielfilme romantik action animation comedy drama fantasy fiction horror musical mystery science sport "
          "thriller western",
    "el": "ταινίες σειρές κωμωδία κωμωδίες δράση δράσης τρόμου παιδικά παιδικές θρίλερ οικογενειακές περιπέτεια ξένες "
          "ντοκιμαντέρ αστυνομικά φαντασίας δράμα νέες κινούμενα σχέδια",
    "en": "movies films series movie comedy comedies horror crime family war adventure mystery history shows new releases latest "
          "science fiction documentaries documentary romance romantic classics christmas drama thriller action animation animated "
          "western musical musicals sport sports suspense fantasy cinema",
    "es": "películas series acción comedia comedias terror infantil infantiles niños estrenos estreno novelas telenovelas "
          "documental documentales ciencia ficción animación suspenso suspense aventura aventuras familia familiar bélicas bélico "
          "clásicas clásicos vaqueros oeste musicales deportes crimen misterio romántica románticas romance navidad dibujos "
          "animados guerra cine fantasía policial policiales historia nacional drama fantasy horror musical thriller western",
    "fa": "فیلم سریال کمدی ترسناک ایرانی خارجی کودک مستند",
    "fi": "elokuvat elokuva sarjat komedia komediat toiminta kauhu jännitys lastenelokuvat lapset perhe seikkailu uutuudet "
          "dokumentit kotimaiset rikos draama animaatio",
    "fr": "films séries comédie comédies horreur épouvante enfants nouveautés documentaire documentaires policier policiers "
          "aventure aventures guerre famille familial jeunesse dessins spectacles noël romantique romantiques fantastique drame "
          "drames historique ciné suspense action animation cinéma fiction musical romance science sport sports thriller western",
    "he": "סרטים סדרות קומדיה אקשן אימה ילדים דרמה מתח",
    "hu": "filmek sorozatok vígjáték vígjátékok akció mese mesék gyerek kaland háborús családi újdonságok dokumentumfilmek "
          "dokumentum romantikus dráma animációs bűnügyi krimi fantasy horror musical sport thriller western",
    "id": "laga petualangan komedi horor anak fiksi ilmiah fantasi animasi dokumenter terbaru keluarga perang romantis kartun "
          "drama thriller western",
    "it": "azione commedia commedie orrore fantascienza animazione bambini novità documentari avventura avventure guerra famiglia "
          "cartoni giallo gialli storico storici visione visioni natale drammatico drammatici romantico romantici romantica "
          "biografico poliziesco fantasia cinema fantasy horror musical sport thriller western",
    "nl": "films series actie komedie avontuur kinderen kinderfilms kinderseries oorlog familie nieuw documentaires misdaad "
          "jeugd kerst kerstfilms animatie romantiek spanning tekenfilms action comedy drama fantasy fiction horror musical "
          "musicals romance science sport thriller western",
    "no": "filmer serier komedie skrekk barn familie eventyr krig nyheter dokumentar barnefilm tegnefilm julefilmer krim "
          "spenning action animation drama fantasy horror musical sport thriller western",
    "pl": "filmy seriale akcja komedia komedie bajki dzieci nowości dokumentalne dokumentalny przygodowe przygodowy wojenne "
          "wojenny familijne familijny animowane animowany kryminał kryminały obyczajowe obyczajowy zagraniczne sensacyjne "
          "sensacyjny świąteczne dramat dramaty romantyczne fantasy horror musical sport thriller western",
    "pt": "filmes filme séries ação comédia comédias terror infantil infantis lançamentos lançamento novelas telenovelas "
          "documentário documentários ficção científica animação suspense aventura aventuras guerra faroeste desenhos animados "
          "família familiar nacionais nacional clássicos mistério românticos romântica ciência fantasia policial cine oeste "
          "bélico história romance crime drama cinema musical thriller",
    "ro": "filme seriale acțiune comedie comedii groază desene animate copii noutăți documentare documentar aventură aventuri "
          "război familie dragoste polițiste istorice crimă dramă animație romantică musical sport thriller western",
    "ru": "фильмы сериалы боевики боевик комедии комедия ужасы фантастика мультфильмы мультсериалы детские новинки документальные "
          "приключения военные семейные мелодрамы детективы драмы драма триллеры криминал фэнтези вестерны анимация",
    "sk": "filmy seriály akčné komédie horor horory rozprávky rodinné dobrodružné vojnové novinky dokumentárne krimi animované "
          "romantické drama fantasy musical sport thriller western",
    "sq": "filma seriale komedi aksion vizatimor vizatimore fëmijë animuar dramë krim aventurë dokumentar fantastik horror sport "
          "thriller western",
    "sr+hr+bs": "filmovi serije komedije komedija akcijski akcioni akcija horori horor crtani dječji dečiji dečji obiteljski "
                "porodični pustolovni avantura avanture ratni domaći domaće strani strane povijesni istorijski dokumentarni triler "
                "drame krimi animirani fantastika vestern drama sport филмови серије комедије акција хорор цртани домаћи",
    "sv": "filmer serier komedi komedier skräck barn barnfilm familj äventyr krig nyheter dokumentär dokumentärer tecknat animerat "
          "julfilmer romantik spänning action animation drama fantasy horror musical sport thriller western",
    "tr": "filmler filmleri dizi diziler dizileri aksiyon komedi korku gerilim bilim kurgu animasyon çocuk aile macera savaş "
          "belgesel belgeseller yerli yabancı romantik yeni eklenen eklenenler polisiye tarih dram suç fantastik noel drama western",
    "uk": "фільми серіали бойовики комедії жахи фантастика мультфільми дитячі новинки документальні пригоди воєнні сімейні драми "
          "драма трилери кримінал фентезі вестерни",
    "vi": "phim hành động phiêu lưu kinh hoạt hình viễn tưởng thiếu",
})

LEAST_FOLDERS = 3  # have to tell a language before the others count as that
SHARE = 0.8  # of the titles in folders that tell something
LEAST_TOLD = 0.2  # of all titles


def named(folder: str) -> frozenset[str]:
    """The languages that a folder calls by a name of its own: "Inglés", "Türkçe Dublaj"."""
    return frozenset(NATIVE[word] for word in words(folder) if word in NATIVE)


def possible(folder: str) -> frozenset[str]:
    """The languages that the words of a folder can be: Romanian for "Filme Acțiune", and German as well for "Filme"."""
    native = named(folder)
    if native:
        return native if len(native) == 1 else frozenset()
    found: frozenset[str] | None = None
    for word in words(folder):
        languages = _KINDS.get(word)
        if languages:
            found = languages if found is None else found & languages
    return found or frozenset()


class Audience:
    """Which language the folders of a list stand for."""

    def __init__(self, titles: Mapping[str, int], said: Mapping[str, str | None]):
        """``titles``: how many titles each folder has. ``said``: the language that a code or a name in the folder tells."""
        self._possible = {folder: frozenset((language,)) if (language := said.get(folder)) else possible(folder) for folder in titles}
        alone: Counter[str] = Counter()
        for folder, count in titles.items():
            if language := self._alone(folder):
                alone[language] += count
        self.main: str | None = None
        likely = alone.most_common(1)[0][0] if alone else "en"
        if likely == "en":
            return
        # "Drama" can be Spanish and English, so it says nothing. "Infantil" can be Spanish and Portuguese and goes with both.
        speaking = {folder: languages for folder, languages in self._possible.items() if languages and not {likely, "en"} <= languages}
        agreeing = [folder for folder, languages in speaking.items() if likely in languages]
        told = sum(titles[folder] for folder in speaking)
        if (len(agreeing) >= LEAST_FOLDERS and sum(titles[folder] for folder in agreeing) >= SHARE * told
                and told >= LEAST_TOLD * sum(titles.values())):
            self.main = likely

    def _alone(self, folder: str) -> str | None:
        languages = self._possible[folder]
        return next(iter(languages)) if len(languages) == 1 else None

    def language(self, folder: str) -> str | None:
        """The language of a folder whose name has no code and no language's English name."""
        languages = self._possible.get(folder, frozenset())
        if languages and named(folder):
            return self._alone(folder)
        if self.main and (not languages or self.main in languages or "en" in languages):  # "Netflix", "Novelas Turcas", "Kids"
            return self.main
        language = self._alone(folder)
        return language if language != "en" else None
