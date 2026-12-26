#!/usr/bin/env python3
"""Which languages do multi-audio movies hold, and does their English describe the picture? (read-only)

A small sample of published movies: the head of each file names its tracks, and a few minutes of
some of them are listened to. A narrator speaks where every other language of the same file is
silent. One connection at a time, and only while the account has one free. Prints counts only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time

import requests
from faster_whisper import WhisperModel

import build_vod_catalogs as vod
from probe_audio_speech import RATE, Remote, Told, listen, speech, widened, words
from probe_audio_tracks import SERVER, File, account, mkv_tracks, mp4_tracks
from vod_provider_evidence import DeadlineSession, _error_category

# Published stream numbers, picked at random: English with a plain copy beside it, English without
# one, and other languages.
BESIDE = ((2618119, "mkv"), (2619598, "mkv"), (2623685, "mkv"), (2617957, "mkv"), (2618853, "mkv"), (2618449, "mkv"),
          (2619203, "mkv"), (2619590, "mkv"))
ALONE = ((2618758, "mkv"), (2619205, "mkv"), (2619547, "mkv"), (2617894, "mkv"))
OTHERS = ((2619580, "mkv"), (2725366, "mp4"), (2694994, "mp4"), (2612252, "mkv"), (2686671, "mp4"), (2623811, "mkv"))
SECONDS, START = 200, 1500
# What narrators say of the picture; people in a scene rarely speak of themselves this way.
SEEN = set("""looks walks turns stands sits opens closes runs watches smiles nods stares holds takes pulls pushes grabs picks puts steps
enters leaves glances gazes reaches moves lies climbs falls drives hands lifts drops raises lowers points shakes hugs kisses approaches
follows carries places throws kneels leans rises crosses heads stops wears spots notices""".split())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-insecure-http", action="store_true")
    args = parser.parse_args(argv)
    config = vod.load_server_config(SERVER, allow_insecure_http=args.allow_insecure_http)
    session = DeadlineSession(time.monotonic() + 1500, {"requests": 0}, 400)
    patience = time.monotonic() + 900
    files = requests.Session()
    files.trust_env = False
    model = None

    def free():
        while True:
            used, most = account(session, config)
            if used < most:
                return
            if time.monotonic() > patience:
                raise Told(f"{used} of {most} in use, so nothing more was opened")
            time.sleep(30)

    def address(number, kind):
        return f"{config.base_url}/movie/{config.username}/{config.password}/{number}.{kind}"

    try:
        chosen = []
        for group, rows in (("beside", BESIDE), ("alone", ALONE), ("others", OTHERS)):
            for number, kind in rows:
                free()
                began = time.monotonic()
                remote = File(files, address(number, kind))
                try:
                    tracks = [track for track in (mkv_tracks if kind == "mkv" else mp4_tracks)(remote) if track["type"] == "soun"]
                except Exception as error:  # Never the text: it can hold an address.
                    print(json.dumps({"group": group, "number": number, "not read": type(error).__name__}))
                    continue
                languages = [str(track.get("language") or "eng") for track in tracks]
                marked = [track for track in tracks if track.get("visual") or track.get("textdesc") or track.get("commentary")
                          or re.search(r"descri|narrat|comment|\bAD\b", str(track.get("name") or ""), re.I)]
                print(json.dumps({"group": group, "number": number, "tracks": languages, "channels": [track.get("channels") for track in tracks],
                                  "first": [i for i, track in enumerate(tracks) if track.get("default", 1)][:1],
                                  "marked as description or comment": len(marked), "took": round(time.monotonic() - began, 1)}))
                if group != "others" and "eng" in languages and len(set(languages)) > 1:
                    chosen.append((number, kind, languages))
                time.sleep(1)
        for number, kind, languages in chosen[:8]:
            free()
            began = time.monotonic()
            beside = [name for name in dict.fromkeys(languages) if name not in ("eng", "und")][:2]
            remote = Remote(files, address(number, kind))
            try:
                sounds = listen(remote, {"eng", *beside}, START, SECONDS)
            finally:
                remote.drop()
            english = speech(sounds["eng"])
            others = [speech(sounds[name]) for name in beside]
            spoken = others[0] | others[-1]
            alone = english & ~widened(spoken, 5)
            model = model or WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=4)
            heard = words(model, sounds["eng"])
            extra = [word for a, b, word in heard if alone[min(int((a + b) * 5), len(alone) - 1)]]
            print(json.dumps({"number": number, "beside": beside, "English": round(english.sum() / 10), "the others": round(spoken.sum() / 10),
                              "English alone": round(alone.sum() / 10), "the others alone": round((spoken & ~widened(english, 5)).sum() / 10),
                              "of": SECONDS, "words": len(heard), "words alone": len(extra), "narrator's verbs": sum(word in SEEN for word in extra),
                              "MB": round(remote.count / 1e6), "took": round(time.monotonic() - began)}))
    except Exception as error:
        print("failed:", error if isinstance(error, Told) else _error_category(error, SERVER), type(error).__name__,
              "at line", error.__traceback__.tb_next.tb_lineno if error.__traceback__.tb_next else error.__traceback__.tb_lineno)
        return 1
    finally:
        session.close()
        files.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
