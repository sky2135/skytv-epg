#!/usr/bin/env python3
"""Read one provider's channel list and show how well the engine understands it.

    python3 scripts/read_provider_list.py --guide-catalog epg_ripper_ALL_SOURCES1.txt \\
        --list new_provider.m3u --out refined.csv
    python3 scripts/read_provider_list.py --guide-catalog epg_ripper_ALL_SOURCES1.txt --benchmark

``--list`` takes an M3U playlist, an Xtream ``get_live_streams`` JSON file
(with ``--categories`` for ``get_live_categories``) or a table with name and
category columns, see ``playlist.py``. Nothing is written to the Sheet or the
site, and stream addresses, which can hold passwords, are never read into the
output. The list is read as ``playlist_guide.py`` does, which makes its whole guide:
``list_habits.py`` takes back what the list does to its names, and where it never names
a country, ``unnamed_countries.py`` finds out where its channels are from.

``--benchmark`` writes the same known channels the way fourteen different
providers might and reports how many are recognised. The names come from the
catalog, so it measures only how well labels and layouts are read; use a real
list with ``--list`` to see how a provider's own spellings do. Run it before and
after a change to how names are read.
"""
from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import list_habits  # noqa: E402
import playlist  # noqa: E402
import provider_list_profile as profile  # noqa: E402
import unnamed_countries  # noqa: E402

Row = tuple[str, str]  # channel name, category


def read_list(path: Path, categories: Path | None = None) -> tuple[playlist.Channel, ...]:
    return playlist.read(path.read_bytes(), categories.read_bytes() if categories else None).channels


def read_catalog(path: Path) -> profile.GuideCatalog:
    lines = (line.strip() for line in path.read_text(encoding="utf-8-sig").splitlines())
    return profile.GuideCatalog.from_ids(line for line in lines if line and not line.startswith("--"))


def refine(channels: Sequence[playlist.Channel], catalog: profile.GuideCatalog) -> list[dict[str, str]]:
    read_as = list_habits.to_read(
        [list_habits.Written(channel.name, channel.category, channel.country) for channel in channels], catalog)
    folders = unnamed_countries.folders(
        [unnamed_countries.Listed(name, folder, channel.guide_id)
         for channel, (name, folder) in zip(channels, read_as)], catalog)
    learned = profile.ListProfile([(name, folder) for (name, _), folder in zip(read_as, folders)], catalog)
    output = []
    for channel, (name, own_folder), folder in zip(channels, read_as, folders):
        reading = learned.read(name, folder)
        found = learned.candidates(reading)
        output.append({
            "channel_name": channel.name, "category": channel.category, "clean_name": " ".join(reading.words),
            "country": "/".join(reading.preferred or reading.markets),
            "country_from": reading.evidence if folder == own_folder else "guide-id-or-whole-list",
            "guide": found[0] if found else "", "other_guides": " ".join(found[1:4]),
        })
    return output


def scorecard(refined: Sequence[dict[str, str]]) -> dict[str, object]:
    total = len(refined)
    share = lambda count: f"{count:,} ({count / total:.1%})" if total else "0"  # noqa: E731
    unknown = Counter(row["category"] for row in refined if not row["country"])
    return {
        "channels": total,
        "country known": share(sum(bool(row["country"]) for row in refined)),
        "guide exists": share(sum(bool(row["guide"]) for row in refined)),
        "largest categories without a country": dict(unknown.most_common(8)),
    }


# --- Benchmark -------------------------------------------------------------
_COUNTRIES = {  # market: (three letters, English name, native name)
    "uk": ("GBR", "United Kingdom", "England"), "ca": ("CAN", "Canada", "Canada"),
    "in": ("IND", "India", "Bharat"), "tr": ("TUR", "Turkey", "Türkiye"),
    "de": ("GER", "Germany", "Deutschland"), "fr": ("FRA", "France", "France"),
    "es": ("ESP", "Spain", "España"), "it": ("ITA", "Italy", "Italia"),
    "pt": ("POR", "Portugal", "Portugal"), "pl": ("POL", "Poland", "Polska"),
    "nl": ("NED", "Netherlands", "Nederland"), "ro": ("ROM", "Romania", "România"),
    "gr": ("GRE", "Greece", "Ελλάδα"), "bg": ("BUL", "Bulgaria", "България"),
    "hu": ("HUN", "Hungary", "Magyar"), "cz": ("CZE", "Czech Republic", "Česko"),
    "se": ("SWE", "Sweden", "Sverige"), "ae": ("ARA", "Arabic", "العربية"),
}
_CAPS = str.maketrans("HDFUS", "ʜᴅꜰᴜꜱ")


def _flag(market: str) -> str:
    code = {"uk": "GB"}.get(market, market.upper())
    return "".join(chr(0x1F1E6 + ord(char) - 65) for char in code)


def _private(market: str) -> str:
    index = list(_COUNTRIES).index(market)
    return f"Q{chr(65 + index)}X"


_KINDS = ("Sports", "Movies", "General", "News", "Kids")
ALONE = "Name HD, one country, never named"
STYLES: dict[str, Callable[[str, str, str], tuple[str, ...]]] = {  # name, category and guide ID
    "GBR| Name HD": lambda n, m, q: (f"{_COUNTRIES[m][0]}| {n} {q}", _COUNTRIES[m][1]),
    "┃UK┃ Name HD": lambda n, m, q: (f"┃{m.upper()}┃ {n} {q}", f"┃{m.upper()}┃ GENERAL"),
    "[Turkey] Name HD": lambda n, m, q: (f"[{_COUNTRIES[m][1]}] {n} {q}", "General"),
    "Name HD, native category": lambda n, m, q: (f"{n} {q}", f"{_COUNTRIES[m][2]} general"),
    "flag Name HD": lambda n, m, q: (f"{_flag(m)} {n} {q}", "General"),
    "Name HD (UK)": lambda n, m, q: (f"{n} {q} ({m.upper()})", "GENERAL CHANNELS"),
    "GBR NAME HD": lambda n, m, q: (f"{_COUNTRIES[m][0]} {n.upper()} {q}", "GENERAL"),
    "private code": lambda n, m, q: (f"{_private(m)}: {n} {q}", f"Pack {_private(m)}"),
    "★ UK ★ Name ʜᴅ": lambda n, m, q: (f"★ {m.upper()} ★ {n} {q.translate(_CAPS)}", "★ ALL ★"),
    "uk.name_hd": lambda n, m, q: (f"{m}.{n.lower().replace(' ', '_')}_{q.lower()}", "general"),
    "HD - UK - Name": lambda n, m, q: (f"{q} - {m.upper()} - {n}", "General"),
    "014. Name, country category": lambda n, m, q: (f"{random.randint(1, 999):03d}. {n} {q}", _COUNTRIES[m][1]),
    "Name HD, country only in the ID": lambda n, m, q: (f"{n} {q}", random.choice(_KINDS), f"{n.replace(' ', '')}.{m}@{q}"),
    ALONE: lambda n, m, q: (f"{n} {q}", random.choice(_KINDS)),
}


def benchmark(catalog: profile.GuideCatalog, *, per_country: int = 40, seed: int = 1) -> dict[str, dict[str, int]]:
    """Counts of right, missed and wrong-country channels for each style."""
    random.seed(seed)
    results = {}
    channels = {
        market: sorted({" ".join(words).title() for mine, words in catalog.ids.values() if mine == market})
        for market in _COUNTRIES
    }
    for style, write in STYLES.items():
        written = {
            market: [playlist.Channel("", *write(name, market, random.choice(("HD", "FHD", "SD"))))
                     for name in random.sample(names, min(per_country, len(names)))]
            for market, names in channels.items()}
        counts = Counter({"channels": 0, "right": 0, "missed": 0, "wrong country": 0})
        # One provider has them all, or each country has one of its own.
        for markets in ([market] for market in written) if style == ALONE else [list(written)]:
            rows = [row for market in markets for row in written[market]]
            truth = [market for market in markets for _ in written[market]]
            for market, found in zip(truth, refine(rows, catalog)):
                counts["channels"] += 1
                counts["missed" if not found["guide"] else "right" if profile.guide_market(found["guide"]) == market
                       else "wrong country"] += 1
        results[style] = dict(counts)
    return results


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--guide-catalog", type=Path, required=True,
                        help="EPGShare's ALL_SOURCES1 text list of guide names")
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--list", type=Path, dest="provider_list")
    what.add_argument("--benchmark", action="store_true")
    parser.add_argument("--categories", type=Path)
    parser.add_argument("--out", type=Path, help="write the refined list here as CSV")
    args = parser.parse_args(argv)
    catalog = read_catalog(args.guide_catalog)
    if args.benchmark:
        total: Counter[str] = Counter()
        for style, counts in benchmark(catalog).items():
            total.update(counts)
            print(f"{counts['right'] / counts['channels']:6.1%} right, {counts['wrong country']} wrong country  {style}")
        print(f"{total['right'] / total['channels']:6.1%} right overall, {total['missed']} missed, "
              f"{total['wrong country']} wrong country, of {total['channels']:,}")
        return 0
    refined = refine(read_list(args.provider_list, args.categories), catalog)
    if not refined:
        parser.error("no channels found in the list")
    if args.out:
        with args.out.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(refined[0]))
            writer.writeheader()
            writer.writerows(refined)
    print(json.dumps(scorecard(refined), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
