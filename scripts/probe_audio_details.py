#!/usr/bin/env python3
"""Which audio track do the providers' own details name for copies marked as multi-audio? (read-only)

Asks for the details of published titles in pairs: the marked copy that the app opens, and the plain
one that it hides. No file is opened. Prints counts only.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import build_vod_catalogs as vod
from vod_provider_evidence import DeadlineSession, _error_category
from vod_series_sound import _spoken

PAIRS = json.loads(Path(__file__).with_name("probe_audio_pairs.json").read_text())


def named(kind, answer):
    """The languages that the details name, with the number of files, and how many files name none."""
    if kind == "movies":
        files = [answer] if isinstance(answer, dict) else []
    else:
        seasons = answer.get("episodes") or {} if isinstance(answer, dict) else {}
        files = [row for part in (seasons.values() if isinstance(seasons, dict) else seasons)
                 for row in (part if isinstance(part, list) else [part]) if isinstance(row, dict)]
    counts = Counter()
    for file in files:
        counts.update(_spoken(file) or {"none"})
    return counts, len(files)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-insecure-http", action="store_true")
    args = parser.parse_args(argv)

    def group(name):
        server, kind = name.split()
        config = vod.load_server_config(server, allow_insecure_http=args.allow_insecure_http)
        action = "get_vod_info" if kind == "movies" else "get_series_info"

        def ask(row):
            language, marked, plain = row
            session = DeadlineSession(time.monotonic() + 200, {"requests": 0}, 20)
            try:
                return language, *(named(kind, vod._request_panel_json_once(session, config, action, item_id=identifier,
                                                                             maximum_bytes=8 * 1024 * 1024)) for identifier in (marked, plain))
            except Exception as error:
                return language, _error_category(error, server), None
            finally:
                session.close()

        with ThreadPoolExecutor(max_workers=4) as workers:
            answers = list(workers.map(ask, PAIRS[name]))
        totals = {"marked": Counter(), "plain": Counter()}
        lines = []
        for language, marked, plain in answers:
            if plain is None:
                totals["marked"][marked] += 1
                continue
            for side, (counts, files) in (("marked", marked), ("plain", plain)):
                own = [code for code in counts if code != "none"]
                verdict = ("nothing named" if not own else "only its published language" if own == [language]
                           else "another language" if language not in own else "its language and others")
                totals[side][verdict] += 1
            lines.append([language, dict(marked[0]), marked[1], dict(plain[0]), plain[1]])
        return name, totals, lines

    for name in PAIRS:
        name, totals, lines = group(name)
        print(json.dumps({"group": name, "pairs": len(PAIRS[name]), **{side: dict(value) for side, value in totals.items()}}))
        if name != "server_2 movies":
            for line in lines:
                print("   ", json.dumps(line))
        else:
            print("   ", json.dumps(Counter(f"{line[0]}: {'+'.join(sorted(line[1]))}" for line in lines).most_common(40)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
