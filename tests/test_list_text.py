"""Files in old encodings, and packed ones."""
import bz2
import gzip
import io
import lzma
import unittest
import unittest.mock
import zipfile
import zlib

from scripts import list_text

NAMES = {
    "cp1254": ("Türkiye", "Kanal İstanbul", "Çocuk", "Aşk TV", "Güneydoğu TV"),
    "cp1251": ("Россия", "Первый канал", "Матч ТВ", "Новости", "Кино"),
    "koi8-r": ("Россия", "Первый канал", "Матч ТВ", "Новости", "Кино"),
    "cp1253": ("Ελλάδα", "ΣΚΑΪ", "ΕΡΤ1", "Ειδήσεις", "Αθλητικά"),
    "cp1255": ("ישראל", "כאן 11", "רשת 13", "ערוץ הילדים", "חדשות"),
    "cp1256": ("العربية", "الجزيرة مباشر", "قناة الإمارات", "رياضة"),
    "cp1250": ("Polska", "Łódź TV", "Śląsk", "Wiadomości", "Świat"),
    "cp1257": ("Lietuva", "Žinios", "Vaikų", "Įvairūs", "Pramogų"),
    "cp1252": ("España", "Películas", "Österreich", "Cinéma", "Programação", "På TV"),
    "cp874": ("ไทยรัฐ ทีวี", "ช่อง 3", "ข่าว", "กีฬา"),
    "gb18030": ("央视频道", "湖南卫视", "凤凰中文台", "体育"),
    "big5": ("民視新聞台", "台視", "東森新聞", "體育"),
    "euc-kr": ("한국", "채널A", "연합뉴스", "스포츠"),
    "shift-jis": ("日本テレビ", "フジテレビ", "スポーツ", "映画"),
}


def entries(names):
    return "".join(f'#EXTINF:-1 group-title="{name}",{name}\nhttp://a.invalid\n' for name in names)


class CodePageTests(unittest.TestCase):
    def test_the_letters_tell_the_code_page(self):
        for page, names in NAMES.items():
            with self.subTest(page):
                self.assertEqual(list_text.utf8(entries(names).encode(page)).decode(), entries(names))

    def test_a_list_joined_from_several(self):
        pages = ("cp1254", "cp1251", "cp1250", "cp1256")
        joined = b"".join(entries(NAMES[page]).encode(page) for page in pages) + entries(NAMES["koi8-r"]).encode()
        self.assertEqual(list_text.utf8(joined).decode(), "".join(entries(NAMES[page]) for page in (*pages, "koi8-r")))

    def test_one_damaged_name_leaves_the_others_alone(self):
        good = '[{"name":"Первый канал"},{"name":"'.encode()
        self.assertEqual(list_text.utf8(good + b'Cin\xe9ma"}]').decode(), '[{"name":"Первый канал"},{"name":"Cinéma"}]')
        self.assertEqual(list_text.utf8("#EXTINF:-1,Первый кана".encode() + b"\xd0\nx").decode(), "#EXTINF:-1,Первый кана\nx")  # cut in a letter


class FileTests(unittest.TestCase):
    TEXT = "#EXTM3U\n#EXTINF:-1,Łódź\nhttp://a.invalid\n"

    def same(self, content):
        self.assertEqual(list_text.utf8(content).decode(), self.TEXT)

    def test_wide_letters_with_and_without_a_mark(self):
        for encoding in ("utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "utf-32", "utf-32-le", "utf-32-be"):
            with self.subTest(encoding):
                self.same(self.TEXT.encode(encoding))
        self.same("\ufeff".encode() + self.TEXT.replace("\n", "\r\n").encode("utf-8-sig"))
        self.same(self.TEXT.replace("\n", "\r").encode())

    def test_packed_files(self):
        content = self.TEXT.encode()
        for packed in (gzip.compress(content), gzip.compress(gzip.compress(content)), bz2.compress(content), lzma.compress(content), zlib.compress(content)):
            self.same(packed)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as files:
            files.writestr("readme.txt", "x")
            files.writestr("list.m3u", content)
        self.same(archive.getvalue())

    def test_what_can_not_be_read(self):
        for content in (b"\x1f\x8bsecret", gzip.compress(b"secret" * 999)[:-9], b"PK\x03\x04secret", b"BZhsecret", bytes(range(32)) + b"secret" * 9):
            with self.assertRaises(list_text.UnreadableText) as caught:
                list_text.utf8(content)
            self.assertNotIn("secret", str(caught.exception))
        with unittest.mock.patch.object(list_text, "MAX_BYTES", 1000), self.assertRaises(list_text.UnreadableText):
            list_text.utf8(gzip.compress(b" " * 2000))


if __name__ == "__main__":
    unittest.main()
