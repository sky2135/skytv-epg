"""Channels of China, Taiwan, Hong Kong, Japan and Korea, as the sources and as the lists there write them."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import east_asian_names
import provider_list_profile as profile
import second_guide_source

LISTED = (
    "CCTV-1.综合.cn", "CCTV-13.新闻.cn", "CCTV-5.体育.cn", "湖南卫视.cn", "北京卫视.cn", "TLC.旅遊生活頻道.tw", "年代新聞台.tw",
    "靖天戲劇HD.tw", "東森新聞台.tw", "TVBS新聞台.tw", "中天新聞台.tw", "三立台灣台.tw", "民視.tw", "翡翠台.hk", "Now新聞台.hk",
    "日テレプラス.ドラマ・アニメ・音楽ライブ.jp", "テレビ朝日.jp", "SBS.Sports.kr", "KBS.Drama.kr", "tvN.kr", "CGV.플러스.kr", "OBS.플러스.kr",
)


def found(name, category):
    with second_guide_source.with_its_countries():
        learned = profile.ListProfile([(name, category)], profile.GuideCatalog.from_ids(LISTED))
        return next(iter(learned.candidates(learned.read(name, category))), "")


class NamesInListsTests(unittest.TestCase):
    def test_in_one_script_or_the_other(self):
        for name, category, listing in (
                ("CN: CCTV 13", "CHINA", "CCTV-13.新闻.cn"), ("CN: CCTV新闻", "CHINA", "CCTV-13.新闻.cn"),
                ("CN: CCTV5 体育", "CHINA", "CCTV-5.体育.cn"), ("TW: TLC", "TAIWAN", "TLC.旅遊生活頻道.tw"),
                ("TW: 旅遊生活頻道", "TAIWAN", "TLC.旅遊生活頻道.tw"), ("TW: TVBS NEWS", "TAIWAN", "TVBS新聞台.tw"),
                ("JP: 日テレプラス", "JAPAN", "日テレプラス.ドラマ・アニメ・音楽ライブ.jp"), ("KR: SBS 스포츠", "KOREA", "SBS.Sports.kr"),
                ("KR: KBS 드라마", "KOREA", "KBS.Drama.kr")):
            with self.subTest(name=name):
                self.assertEqual(found(name, category), listing)

    def test_with_and_without_the_word_for_channel(self):
        for name, listing in (("TW: 年代新聞", "年代新聞台.tw"), ("TW: 靖天戲劇台", "靖天戲劇HD.tw"), ("TW: 中天新聞", "中天新聞台.tw")):
            with self.subTest(name=name):
                self.assertEqual(found(name, "TAIWAN"), listing)

    def test_the_letters_of_the_mainland_and_of_taiwan(self):
        for name, category, listing in (("TW: 东森新闻台", "TAIWAN", "東森新聞台.tw"), ("CN: 湖南衛視", "CHINA", "湖南卫视.cn"),
                                        ("TW: 三立臺灣臺", "TAIWAN", "三立台灣台.tw")):
            with self.subTest(name=name):
                self.assertEqual(found(name, category), listing)

    def test_chinas_provinces_in_english(self):
        for name in ("CN: HUNAN TV", "CN: Hunan Satellite TV HD", "CN: 湖南卫视高清"):
            with self.subTest(name=name):
                self.assertEqual(found(name, "CHINA"), "湖南卫视.cn")
        self.assertEqual(found("CN: BEIJING TV", "CHINA"), "北京卫视.cn")

    def test_two_letters_are_a_whole_name_there(self):
        self.assertEqual(found("TW: 民視", "TAIWAN"), "民視.tw")
        self.assertEqual(found("HK: 翡翠台HD", "HONG KONG"), "翡翠台.hk")

    def test_what_stays_without_a_guide(self):
        for name, category in (("TW: 新聞台", "TAIWAN"),  # four stations' half of a name
                               ("HK: 新聞台", "HONG KONG"), ("KR: 플러스", "KOREA"), ("CN: CCTV", "CHINA"), ("CN: CCTV 2", "CHINA"),
                               ("TW: 湖北卫视", "TAIWAN")):
            with self.subTest(name=name):
                self.assertEqual(found(name, category), "")


class PictureWordTests(unittest.TestCase):
    def test_the_quality_in_chinese_and_korean(self):
        for text, plain in (("湖南卫视高清", "湖南卫视 hd "), ("東森新聞 超高畫質", "東森新聞  uhd "), ("CCTV1 蓝光", "CCTV1  fhd "),
                            ("SBS 고화질", "SBS  hd "), ("HBO HD", "HBO HD"), ("高清戏剧", " hd 戏剧")):
            with self.subTest(text=text):
                self.assertEqual(east_asian_names.with_picture_words(text), plain)

    def test_the_tables_of_letters_fit(self):
        self.assertEqual(len(east_asian_names._TRADITIONAL), len(east_asian_names._SIMPLIFIED))
        self.assertEqual(list(east_asian_names.in_both_letters("jp", "東森")), ["東森"])  # Japan has letters of its own
        self.assertEqual(set(east_asian_names.in_both_letters("tw", "東森新聞")), {"東森新聞", "东森新闻"})


if __name__ == "__main__":
    unittest.main()
