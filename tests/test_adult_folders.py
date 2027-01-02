"""What lists in any language write on movies and channels for adults."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from adult_folders import channels_for_adults, says_adult
import title_reading


class WordsTests(unittest.TestCase):
    def test_folders_for_adults(self):
        for folder in (
            "XXX", "VOD 18+", "|+18| VIP", "21+", "\U0001f51e VOD", "ＸＸＸ", "ᴬᴰᵁᴸᵀ", "Adult Movies", "X-Rated", "NSFW", "Brazzers",
            "Film Adulte", "Conteúdo Adulto", "Filme pentru adulți", "Erwachsenenfilme", "Volwassen", "Voksenfilm", "Vuxenfilm",
            "Aikuisviihde", "Dorośli", "Pro dospělé", "Felnőtt filmek", "Odrasli", "Filma për të rritur", "YETİŞKİN", "Взрослые",
            "Для дорослих", "За възрастни", "Για ενήλικες", "للكبار", "فیلم بزرگسالان", "סרטים למבוגרים", "成人", "アダルト", "성인",
            "ผู้ใหญ่", "Người lớn", "Dewasa", "Érotique", "Эротика", "Πορνό",
        ):
            self.assertTrue(says_adult(folder), folder)

    def test_folders_that_only_sound_like_it(self):
        for folder in (
            "Adult Swim", "Young Adult", "Jeunes Adultes", "Jovens Adultos", "Kids 6+", "12+", "Movies 2018+2019", "Disney+ 18", "1+1",
            "Top 21", "Romance", "Eros Now", "Pornic", "Adulthood", "Sex Education", "Hot new releases", "18 Wheels",
        ):
            self.assertFalse(says_adult(folder), folder)

    def test_folders_of_channels(self):
        """There an age says it too. A film that is "FSK 18" can be a horror film."""
        self.assertFalse(says_adult("FSK 18"))
        for folder in ("Взрослые", "成人", "FSK 18", "Ü18 | DE", "Ab 18", "Interdit aux moins de 18 ans", "-18", "18 ans et +", "18PLUS",
                       "A D U L T", "x x x", "Ночные каналы", "SEX", "Sexy TV"):
            self.assertTrue(channels_for_adults(folder), folder)
        for folder in ("Adult Swim", "Adult Contemporary", "U-18", "Sub 18", "Season 2017-18", "News18", "Sky Sport+ 18", "HOT",
                       "Sex and the City", "Ночные новости", "18"):
            self.assertFalse(channels_for_adults(folder), folder)

    def test_a_label_on_a_title(self):
        for title, label in (("XXX | A Name (2020)", "XXX"), ("\U0001f51e A Name (2020)", "18+"), ("A Name (2020) [+18]", "+18"),
                             ("ADULT - A Name (2020)", "ADULT"), ("Взрослые | A Name (2020)", "Взрослые")):
            reading = title_reading.read(title)
            self.assertEqual((reading.name, reading.year, reading.labels), ("A Name", "2020", (label,)), title)
        for name in ("Adults", "Porno", "xXx", "Young Adult", "Adult World", "xXx: State of the Union", "OnlyFans: Selling Sexy"):
            self.assertEqual(title_reading.read(f"{name} (2011)")[:2], (name, "2011"))


if __name__ == "__main__":
    unittest.main()
