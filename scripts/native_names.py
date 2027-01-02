"""What a channel is called in its own script: BS Asahi is "ＢＳ朝日１", and MBC 3 "إم بي سي 3".

Lists write such channels one way and the guides the other. The public register of channels (iptv-org) has only Latin
names, but it says under which name each of some 300 guide sites lists a channel. ``config/native_names.csv`` has those
in other scripts. They count as further names of the register's channel, so they lead to its guide and its genre, in
both directions (see ``register_names``).

    python3 scripts/native_names.py <folder with the register's channels.json, feeds.json and guides.json>

writes the table anew. The module is pure otherwise: no network, no clock.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
import csv
from functools import lru_cache
import json
from pathlib import Path
import re
import sys
from typing import Any
import unicodedata

PATH = Path(__file__).resolve().parents[1] / "config" / "native_names.csv"
_PICTURE = re.compile(r"(?:[uf]?hd|sd|[48]k)\+?", re.I)  # a feed of this name is the same channel, unlike "MiddleEast"
_BOTH = re.compile(r"[^()（）]+[(（]([^()（）]+)[)）]")  # "BNT1 (БНТ1)"
# What the register has wrong, seen when all names were read on 2 January 2027: these are other channels, or any.
_ANOTHER_CHANNEL = frozenset({
    ("NovaNews.bg", "Канал 4"), ("NovaNews.bg", "Kanal 4 (Канал 4)"), ("XizangTVChinese.cn", "新疆卫视"),
    ("LiyuanTV.cn", "文物宝库"), ("SuperChannel.cn", "环球奇观"), ("STChineseHomeland.cn", "中国影视"), ("MRT2Sat.mk", "МРТ 2"),
    ("UTV.uk", "UTV Уфа"), ("ducktv.sk", "СТС Kids"), ("FridayInternational.ru", "Пятница"), ("KinoUHD.ru", "Кино"),
    ("MBCMasrDrama.sa", "مصر دراما"),
})


@lru_cache(maxsize=None)
def read() -> Mapping[str, tuple[str, ...]]:
    """{the register's ID of a channel: its names in other scripts}"""
    found = defaultdict(list)
    with PATH.open(encoding="utf-8", newline="") as table:
        for row in csv.DictReader(table):
            found[row["channel"]].append(row["name"])
    return {channel: tuple(names) for channel, names in found.items()}


def with_them(channels: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The register's channels with these names behind their other ones."""
    return [{**channel, "alt_names": [*(channel.get("alt_names") or ()), *read().get(str(channel["id"]), ())]}
            for channel in channels]


# Arabic names of this kind are a channel's own only within its country: "the first", "sports", "culture", "Cinema 1".
_LITTLE = frozenset(
    "اول اولي ثاني ثانية ثالث ثالثة رابعة خامسة سادسة سابعة ثامنة تاسعة رياضة رياضية رياضي سبورت اخبار اخبارية اخباري نيوز ثقافة ثقافية "
    "ثقافي تعليمية وثايقية وثايقي سينما افلام دراما مسلسلات حكايات كوميديا كوميدي اطفال كيدز موسيقي قران كريم عامة عام وطنية مباشر "
    "برامج tv 1 2 3 4 5 6 7 8 9".split())


def says_little(name: Iterable[str]) -> bool:
    """Whether many countries can have a channel of this name, given as words: ("الاولي",), ("افلام", "1")."""
    words = [word.replace("ى", "ي").removeprefix("ال") for word in name]
    return any(map(in_another_script, words)) and _LITTLE.issuperset(words)


def in_another_script(name: str) -> bool:
    return any(char.isalpha() and not unicodedata.name(char, "").startswith("LATIN") for char in unicodedata.normalize("NFKC", name))


def listed_abroad(
    channels: Iterable[Mapping[str, Any]], feeds: Iterable[Mapping[str, Any]], guides: Iterable[Mapping[str, Any]],
) -> list[tuple[str, str]]:
    """(channel, name) of the table. A feed for another region is left out: "半島電視台英語頻道" is Al Jazeera English.

    "BS朝日 4K" gives BS Asahi its name, and not BS Asahi 4K.
    """
    known = {str(channel["id"]): channel for channel in channels if not channel.get("closed")}
    by_name = {(channel["country"], channel["name"].casefold()): channel_id for channel_id, channel in known.items()}
    others = {(feed["channel"], feed["id"]) for feed in feeds if not feed.get("is_main") and not _PICTURE.fullmatch(feed["id"])}
    found: dict[tuple[str, str], str] = {}
    for guide in guides:
        channel, name = guide.get("channel"), " ".join(str(guide.get("site_name") or "").split())
        if channel not in known or (channel, guide.get("feed")) in others or not in_another_script(name):
            continue
        both = _BOTH.fullmatch(name)
        channel = by_name.get((known[channel]["country"], _without_picture(known[channel]["name"]).casefold()), channel)
        for said in (name, both[1]) if both and not in_another_script(name[:both.start(1)]) else (name,):
            said = _without_picture(unicodedata.normalize("NFC", said))
            spelled = "".join(filter(str.isalnum, unicodedata.normalize("NFKC", said).casefold()))
            if (channel, said) not in _ANOTHER_CHANNEL:
                found.setdefault((channel, spelled), said)
    return sorted((channel, name) for (channel, _), name in found.items())


def _without_picture(name: str) -> str:
    """"BS Asahi" for "BS Asahi 4K"."""
    return re.sub(rf"(?<=\w)\s*{_PICTURE.pattern}\Z", "", name, flags=re.I)


def main(argv: Sequence[str] | None = None) -> int:
    (folder,) = sys.argv[1:] if argv is None else argv
    rows = listed_abroad(*(json.loads((Path(folder) / f"{file}.json").read_text(encoding="utf-8")) for file in ("channels", "feeds", "guides")))
    with PATH.open("w", encoding="utf-8", newline="") as table:
        writer = csv.writer(table, lineterminator="\n")
        writer.writerow(("channel", "name"))
        writer.writerows(rows)
    print(f"{len(rows):,} names of {len({channel for channel, _ in rows}):,} channels")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
