"""Which language a list is made for, from the words of its folders."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from list_language import Audience, possible, words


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


class AudienceTests(unittest.TestCase):
    def languages(self, folders, said=()):
        """The language of each folder; all have as many titles."""
        audience = Audience(dict.fromkeys(folders, 100), dict(said))
        return {folder: audience.language(folder) for folder in folders}

    def test_a_list_in_one_language_has_it_everywhere(self):
        spanish = "ACCIÓN", "Estrenos 2026", "Infantil", "Netflix", "4K", "Novelas Turcas", "Comedy"
        self.assertEqual(self.languages(spanish), dict.fromkeys(spanish, "es"))

    def test_a_list_for_people_from_everywhere_has_none(self):
        self.assertEqual(self.languages(["ACCIÓN", "Estrenos", "Infantil", "Action", "Horror", "Netflix", "Filmy Akcja"]),
                         {"ACCIÓN": "es", "Estrenos": "es", "Infantil": None,  # or Portuguese
                          "Action": None, "Horror": None, "Netflix": None, "Filmy Akcja": "pl"})

    def test_english_words_prove_nothing(self):
        folders = "Action", "Horror", "New Releases", "Netflix"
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
