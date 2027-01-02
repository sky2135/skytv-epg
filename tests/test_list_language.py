"""Which language a list is made for, from the words of its folders."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from list_language import Audience, possible, way, words

# Folders as lists for one country have them, with the words that everybody uses between them.
LISTS = {
    "bg": "Екшън;Приключенски;Комедии;Драма;Ужаси;Трилър;Криминални;Детски;Фантастика;Анимация;Документални;Сериали Netflix;4K",
    "cs": "Akční;Dobrodružné;Komedie;Drama;Horor;Thriller;Krimi;Pohádky;Sci-Fi;Fantasy;Western;Novinky;Seriály Netflix;4K",
    "da": "Action;Eventyr;Komedie;Drama;Gyser;Thriller;Krimi;Børn;Sci-Fi;Fantasy;Tegnefilm;Nyheder;Netflix Serier;4K",
    "de": "Action;Abenteuer;Komödie;Drama;Horror;Thriller;Krimi;Kinder & Familie;Science Fiction;Neu im Kino;Netflix Serien;4K UHD",
    "el": "Δράση;Περιπέτεια;Κωμωδία;Δράμα;Τρόμου;Θρίλερ;Παιδικά;Sci-Fi;Ντοκιμαντέρ;Νέες Ταινίες;Netflix Σειρές;4K",
    "es": "Acción;Aventura;Comedia;Drama;Terror;Suspenso;Infantil;Ciencia Ficción;Western;Estrenos;Series Netflix;4K;Anime",
    "fi": "Toiminta;Seikkailu;Komedia;Draama;Kauhu;Jännitys;Lapset;Sci-Fi;Western;Uutuudet;Netflix Sarjat;4K",
    "fr": "Action;Aventure;Comédie;Drame;Horreur;Thriller;Policier;Jeunesse;Science-Fiction;Western;Nouveautés;Séries Netflix;4K",
    "hu": "Akció;Kaland;Vígjáték;Dráma;Horror;Thriller;Krimi;Mese;Sci-Fi;Fantasy;Újdonságok;Netflix Sorozatok;4K",
    "id": "Laga;Petualangan;Komedi;Drama;Horor;Thriller;Anak;Fiksi Ilmiah;Animasi;Dokumenter;Terbaru;Serial Netflix;4K",
    "it": "Azione;Avventura;Commedia;Drammatico;Horror;Thriller;Giallo;Bambini;Fantascienza;Prime Visioni;Serie TV Netflix;4K",
    "nl": "Actie;Avontuur;Komedie;Drama;Horror;Thriller;Misdaad;Kinderen;Science Fiction;Nieuw;Netflix Series;4K",
    "no": "Action;Eventyr;Komedie;Drama;Skrekk;Thriller;Krim;Barn;Sci-Fi;Fantasy;Tegnefilm;Nyheter;Netflix Serier;4K",
    "pl": "Akcja;Przygodowe;Komedia;Dramat;Horror;Thriller;Kryminał;Dla dzieci;Science Fiction;Nowości;Seriale Netflix;4K",
    "pt": "Ação;Aventura;Comédia;Drama;Terror;Suspense;Crime;Infantil;Ficção Científica;Lançamentos;Séries Netflix;4K;Animes",
    "ro": "Acțiune;Aventură;Comedie;Dramă;Groază;Thriller;Copii;Science Fiction;Western;Noutăți;Seriale Netflix;4K",
    "ru": "Боевики;Приключения;Комедии;Драмы;Ужасы;Триллеры;Детские;Фантастика;Мультфильмы;Новинки;Сериалы Netflix;4K",
    "sk": "Akčné;Dobrodružné;Komédie;Dráma;Horor;Thriller;Krimi;Rozprávky;Sci-Fi;Fantasy;Novinky;Seriály Netflix;4K",
    "sq": "Aksion;Aventurë;Komedi;Dramë;Horror;Thriller;Krim;Fëmijë;Sci-Fi;Animuar;Dokumentar;Seriale Netflix;4K",
    "sr+hr+bs": "Akcija;Avantura;Komedija;Drama;Horor;Triler;Krimi;Crtani;Animirani;Dokumentarni;Serije Netflix;4K;Domaći filmovi",
    "sv": "Action;Äventyr;Komedi;Drama;Skräck;Thriller;Barn;Sci-Fi;Fantasy;Animerat;Nyheter;Netflix Serier;4K",
    "tr": "Aksiyon;Macera;Komedi;Dram;Korku;Gerilim;Çocuk;Bilim Kurgu;Western;Yeni Eklenenler;Netflix Dizileri;4K",
    "uk": "Бойовики;Пригоди;Комедії;Драми;Жахи;Трилери;Дитячі;Фантастика;Мультфільми;Новинки;Серіали Netflix;4K",
    "vi": "Phim Hành Động;Phiêu Lưu;Hài;Tâm Lý;Kinh Dị;Thiếu Nhi;Viễn Tưởng;Hoạt Hình;Phim Bộ Netflix;4K;Phim Lẻ",
}


class WordTests(unittest.TestCase):
    def test_words_without_accents_and_signs(self):
        for name, spelled in (("Películas: ACCIÓN", ("peliculas", "accion")), ("Łódź", ("lodz",)), ("Æon Flux", ("aeon", "flux")),
                              ("Schindler’s List", ("schindlers", "list")), ("أفلام", ("افلام",)), ("हिन्दी", ("हिनदी",)), ("★", ())):
            self.assertEqual(words(name), spelled)

    def test_what_the_words_of_a_folder_can_be(self):
        for folder, languages in (
                ("Filme Acțiune", {"ro"}), ("ACCIÓN", {"es"}), ("Türkçe Dublaj", {"tr"}), ("Фильмы", {"ru"}), ("أفلام اكشن", {"ar"}),
                ("Family Movies", {"en"}), ("2026", set()), ("Netflix", set()), ("Français | Deutsch", set())):
            self.assertEqual(possible(folder), languages, folder)
        self.assertEqual(possible("Filme"), {"de", "pt", "ro"})
        self.assertLessEqual({"en", "it"}, possible("Thriller"))


    def test_dubbed_and_subtitled(self):
        for name, told in (("Türkçe Dublaj", "dub"), ("Filme (OmU)", "sub"), ("V.O.S.E.", "sub"), ("VOSTFR", "sub"), ("Cine en Versión Original", "sub"),
                           ("Lektor / Napisy", "mixed"), ("Фильмы с субтитрами", "sub"), ("Nederlands gesproken", "dub"), ("Netflix Originals", None),
                           ("Filme", None)):
            self.assertEqual(way(name), told, name)


class AudienceTests(unittest.TestCase):
    def languages(self, folders, said=()):
        """The language of each folder; all have as many titles."""
        audience = Audience(dict.fromkeys(folders, 100), dict(said))
        return {folder: audience.language(folder) for folder in folders}

    def test_a_list_in_one_language_has_it_everywhere(self):
        spanish = "ACCIÓN", "Estrenos 2026", "Infantil", "Netflix", "4K", "Novelas Turcas", "Comedy"
        self.assertEqual(self.languages(spanish), dict.fromkeys(spanish, "es"))

    def test_lists_for_one_country(self):
        for language, folders in LISTS.items():
            with self.subTest(language):
                folders = folders.split(";")
                self.assertEqual(self.languages(folders), dict.fromkeys(folders, language))

    def test_a_folder_that_names_a_language_keeps_it(self):
        found = self.languages([*LISTS["es"].split(";"), "Inglés", "Dublado", "Doblado al Castellano"])
        self.assertEqual([found[folder] for folder in ("Inglés", "Dublado", "Doblado al Castellano")], ["en", "pt", "es"])

    def test_a_list_for_people_from_everywhere_has_none(self):
        self.assertEqual(self.languages(["ACCIÓN", "Estrenos", "Infantil", "Action", "Horror", "Netflix", "Filmy Akcja"]),
                         {"ACCIÓN": "es", "Estrenos": "es", "Infantil": None,  # or Portuguese
                          "Action": None, "Horror": None, "Netflix": None, "Filmy Akcja": "pl"})

    def test_english_words_prove_nothing(self):
        for folders in (("Action", "Horror", "New Releases", "Netflix", "Comedy", "Documentary"), ("Action", "Thriller", "Drama", "Western")):
            self.assertEqual(self.languages(folders), dict.fromkeys(folders))

    def test_two_folders_are_too_few(self):
        self.assertIsNone(self.languages(["ACCIÓN", "Estrenos", "Netflix"])["Netflix"])

    def test_what_codes_say_counts(self):
        folders = "DE | Neu", "DE | Top", "DE | Kids", "Netflix"
        self.assertEqual(self.languages(folders, {folder: "de" for folder in folders[:3]})["Netflix"], "de")

    def test_a_few_folders_do_not_speak_for_a_large_list(self):
        titles = {"ACCIÓN": 10, "Estrenos": 10, "Infantil": 10, "Netflix": 9000}
        self.assertIsNone(Audience(titles, {}).language("Netflix"))


if __name__ == "__main__":
    unittest.main()
