"""The channels of China, Taiwan, Hong Kong, Japan and Korea by the names that lists there write.

The guide sources give such a channel one name, and lists write it in other ways:

* in two scripts, or with what it shows behind it: "CCTV-13.新闻.cn" is also "CCTV 13" and "CCTV新闻",
  "TLC.旅遊生活頻道.tw" is "TLC", "日テレプラス.ドラマ・アニメ・音楽ライブ.jp" is "日テレプラス";
* with or without a word for "channel": "年代新聞台.tw" is "年代新聞", "靖天戲劇HD.tw" is "靖天戲劇台";
* in the letters of the mainland or in those of Taiwan and Hong Kong: "東森新聞台" and "东森新闻台";
* with a word like "sports" in the other script: "SBS.Sports.kr" is "SBS 스포츠";
* China's provincial channels in English: "湖南卫视.cn" is "Hunan TV".

The module is pure: no network, no Sheet, no clock.
"""
from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass

MARKETS = frozenset({"cn", "tw", "hk", "jp", "kr"})
_CHINESE = frozenset({"cn", "tw", "hk"})
# Each letter of the first line is the one below it on the mainland. Those that stand in names of channels.
_TRADITIONAL = (
    "亞來倫偵備價優兒內創劇勁動務區嘆國圍園團報場塢夢奧娛婦學實寧寵寶岡島峽庫廈廣廳強愛慶懷戲戶搖數時書會東業極樂標檔欽歐歡歷氣測準溫滾漢"
    "濟濱瀘瀾灣烏無爾獎獻現環產畫當療發競節粵紀紅納絡絲經綜綫維網線緝緬緯總聖聞聯聲肅與興舊荊莊華萊藍藝蘇蘭衆術衛裝視親觀訊記許試話語誠證"
    "識豔豬貓貝財貢貴貿資賓質購賽贛車軍輪農遊運達遠選遼邊鄉鄭醫釣鉅銀錄錢錦錫鏡長門開間閩關陝陽際隨雙雲電靂韓頂順頭頻風養餘馬駐驚體魚魯鳳"
    "鷹麗麥黃點齊龍")
_SIMPLIFIED = (
    "亚来伦侦备价优儿内创剧劲动务区叹国围园团报场坞梦奥娱妇学实宁宠宝冈岛峡库厦广厅强爱庆怀戏户摇数时书会东业极乐标档钦欧欢历气测准温滚汉"
    "济滨泸澜湾乌无尔奖献现环产画当疗发竞节粤纪红纳络丝经综线维网线缉缅纬总圣闻联声肃与兴旧荆庄华莱蓝艺苏兰众术卫装视亲观讯记许试话语诚证"
    "识艳猪猫贝财贡贵贸资宾质购赛赣车军轮农游运达远选辽边乡郑医钓巨银录钱锦锡镜长门开间闽关陕阳际随双云电雳韩顶顺头频风养余马驻惊体鱼鲁凤"
    "鹰丽麦黄点齐龙")
_TO_SIMPLIFIED = str.maketrans(_TRADITIONAL, _SIMPLIFIED)
_TO_TRADITIONAL = str.maketrans(_SIMPLIFIED, _TRADITIONAL)
# How lists there say that a stream has a good picture: "湖南卫视高清".
_PICTURE = re.compile(r"(超高清|超高畫質|超高画质)|(超清|蓝光|藍光)|(高清|高畫質|高画质|고화질)|(标清|標清)")
_PICTURE_WORDS = ("", " uhd ", " fhd ", " hd ", " sd ")
# The word for "channel" that ends a name or is left out.
_ENDINGS = ("電視台", "电视台", "頻道", "频道", "台")
_NEEDS_NO_ENDING = ("衛視", "卫视", "網", "网", "套", *_ENDINGS)
_NUMBERS = str.maketrans("一二三四五六", "123456")
_IN_LETTERS = str.maketrans("123456", "一二三四五六")
_NUMBERED = re.compile(r"(.*[^\x00-\x7f]) ?([一二三四五六]|[1-6])(台|套)")
# What a channel shows, in the letters of the lists -> in English.
_KINDS: Mapping[str, str] = {
    "新聞|ニュース|뉴스": "news", "體育|運動|スポーツ|스포츠": "sports", "電影|映画|영화|무비": "movies|movie",
    "戲劇|電視劇|ドラマ|드라마": "drama", "綜藝": "variety", "娛樂|예능": "entertainment", "兒童|少兒|キッズ|키즈": "kids",
    "音樂|音楽|음악|뮤직": "music", "科學|科教|사이언스": "science", "紀錄|紀實|記錄|다큐": "documentary",
    "財經|경제": "finance|business", "旅遊|여행": "travel", "英語|英文": "english", "プラス|플러스": "plus",
    "ゴルフ|골프": "golf", "歷史": "history", "美食": "food", "라이프": "life", "스토리": "story", "조이": "joy", "쇼핑|샵": "shop",
}
_PROVINCES: Mapping[str, str] = {
    "湖南": "hunan", "浙江": "zhejiang", "江苏": "jiangsu", "北京": "beijing", "广东": "guangdong", "深圳": "shenzhen",
    "安徽": "anhui", "山东": "shandong", "天津": "tianjin", "湖北": "hubei", "四川": "sichuan", "重庆": "chongqing",
    "辽宁": "liaoning", "黑龙江": "heilongjiang", "河南": "henan", "河北": "hebei", "江西": "jiangxi", "厦门": "xiamen",
    "广西": "guangxi", "云南": "yunnan", "贵州": "guizhou", "陕西": "shaanxi", "山西": "shanxi", "吉林": "jilin",
    "内蒙古": "inner mongolia", "宁夏": "ningxia", "青海": "qinghai", "甘肃": "gansu", "新疆": "xinjiang",
    "西藏": "tibet|xizang", "海南": "hainan",
}
_LATIN_FIRST = re.compile(r"([a-z0-9 ]*[a-z][a-z0-9 ]*?) ?([^\x00-\x7f][^a-z]*)")
_LATIN_LAST = re.compile(r"([^a-z]*[^\x00-\x7f]) ?([a-z][a-z0-9 ]*[a-z0-9])")
_NUMBER_BEHIND = re.compile(r"(.*?) ?(\d*)")


def _plain(text: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))


_IN_ENGLISH = {_plain(form): english.split("|") for words, english in _KINDS.items() for word in words.split("|")
               for form in (word, word.translate(_TO_SIMPLIFIED))}
_KOREAN = {"sports": "스포츠", "drama": "드라마", "news": "뉴스", "golf": "골프", "science": "사이언스", "plus": "플러스", "movies": "무비",
           "music": "뮤직", "kids": "키즈", "life": "라이프", "story": "스토리", "joy": "조이", "shop": "샵"}


def with_picture_words(text: str) -> str:
    """The name with the picture's quality as it is written elsewhere: "湖南卫视 hd" for "湖南卫视高清"."""
    return text if text.isascii() else _PICTURE.sub(lambda match: _PICTURE_WORDS[match.lastindex or 0], text)


def in_both_letters(market: str, name: str) -> Iterator[str]:
    """The name, and what the mainland or Taiwan and Hong Kong write for it."""
    yield name
    if market in _CHINESE and not name.isascii():
        yield from {name.translate(_TO_SIMPLIFIED), name.translate(_TO_TRADITIONAL)} - {name}


@dataclass(frozen=True)
class Other:
    """One more name of these listings."""

    market: str
    name: str
    epg_ids: frozenset[str]
    sure: bool                    # or only where the country has no channel of this name
    unless: tuple[str, ...] = ()  # ... and no other country one of these


def names(listed: Iterable[tuple[str, str, tuple[str, ...]]]) -> Iterator[Other]:
    """What else the channels of (ID, country, words of its name) are called."""
    sure: dict[tuple[str, str], set[str]] = defaultdict(set)
    parts: dict[tuple[str, str], dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    unless: dict[tuple[str, str], tuple[str, ...]] = {}
    for epg_id, market, words in listed:
        if market not in MARKETS:
            continue
        name = " ".join(words)
        for whole in filter(None, (name, _without_description(epg_id) if market == "jp" else "")):
            for other in (whole, *_in_other_words(market, whole)):
                for written in in_both_letters(market, other):
                    if written != name:
                        sure[market, written].add(epg_id)
            channel = next(_without_ending(whole), whole).translate(_TO_SIMPLIFIED)
            for part, known_as in _parts(market, whole):
                for written in in_both_letters(market, part):
                    parts[market, written][channel].add(epg_id)
                    unless[market, written] = known_as
    for (market, name), epg_ids in sure.items():
        yield Other(market, name, frozenset(epg_ids), True)
    for (market, name), by_channel in parts.items():
        if len(by_channel) == 1 and (market, name) not in sure:
            yield Other(market, name, frozenset(*by_channel.values()), False, unless[market, name])


def _in_other_words(market: str, name: str) -> Iterator[str]:
    """Names that leave no doubt: with and without "channel", with a number in digits, or with the kind in English."""
    forms = [name]
    if numbered := _NUMBERED.fullmatch(name):
        before, number, ending = numbered.groups()
        forms += [f"{before}{number.translate(table)}{ending}" for table in (_NUMBERS, _IN_LETTERS)]
    for form in forms:
        yield from (form, *_endings(market, form))
    yield from _with_its_kind(market, name)
    if market == "cn" and name.endswith("卫视"):
        for province in filter(None, _PROVINCES.get(name[:-2], "").split("|")):
            yield from (f"{province} {word}" for word in ("tv", "satellite tv", "weishi", "stv", "television"))


def _without_ending(name: str) -> Iterator[str]:
    """"大愛" and "大愛電視" for "大愛電視台", the shorter one first."""
    return (short for ending in _ENDINGS if name.endswith(ending) and (short := name[:-len(ending)].rstrip()))


def _endings(market: str, name: str) -> Iterator[str]:
    """"年代新聞" for "年代新聞台", "靖天戲劇台" for "靖天戲劇", "discovery 頻道" for "discovery"."""
    if market in _CHINESE:
        yield from _without_ending(name)
        if market != "cn" and name.isascii():
            yield f"{name} 頻道"
        elif market != "cn" and not name[-1].isascii() and not name.endswith(_NEEDS_NO_ENDING):
            yield f"{name}台"


def _with_its_kind(market: str, name: str) -> Iterator[str]:
    """"tvbs news" for "tvbs 新聞台", and "sbs 스포츠" for "sbs sports"."""
    if halves := _LATIN_FIRST.fullmatch(name):
        kind, number = _NUMBER_BEHIND.fullmatch(next(_without_ending(halves[2]), halves[2])).groups()
        for english in _IN_ENGLISH.get(kind, ()):
            yield f"{halves[1]} {english} {number}".rstrip()
    first, _, last = name.rpartition(" ")
    if market == "kr" and first and last in _KOREAN:
        yield f"{first} {_plain(_KOREAN[last])}"


def _parts(market: str, name: str) -> Iterator[tuple[str, tuple[str, ...]]]:
    """Each script's half of a name, and the names elsewhere that would make the half another channel."""
    if halves := _LATIN_FIRST.fullmatch(name):
        latin, other = halves.groups()
        yield latin, tuple(_with_its_kind(market, name))
        if market == "cn" and (brand := latin.rstrip("0123456789 ")) != latin:
            yield f"{brand} {other}", ()  # "CCTV新闻"
    elif market != "jp" and (halves := _LATIN_LAST.fullmatch(name)):
        other = halves[1]
        yield halves[2], ()
    else:
        return
    said = next(_without_ending(other), other)
    if market != "jp" and len(unicodedata.normalize("NFC", said)) >= 4 and said not in _IN_ENGLISH:  # not "Now新聞台"'s "新聞台"
        yield other, ()
        yield from ((short, ()) for short in _endings(market, other))


def _without_description(epg_id: str) -> str:
    """"日テレプラス" for "日テレプラス.ドラマ・アニメ・音楽ライブ.jp", or "" for any other ID."""
    pieces = [piece for piece in re.split(r"[.\u3000]+", epg_id.rpartition(".")[0]) if piece]
    kept = [piece for piece in pieces if not {*"・･☆#"}.intersection(piece)]
    return " ".join(re.findall(r"[^\W_]+", _plain(" ".join(kept)))) if 0 < len(kept) < len(pieces) else ""
