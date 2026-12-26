#!/usr/bin/env python3
"""Does the English track of a multi-audio file hold a narrator who describes the picture? (read-only)

Listens to a few minutes of a file, one connection at a time and only while the account has one
free. Prints counts of words and seconds, never an address, a credential or the text itself.
"""
from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
from collections import Counter

import av
import numpy as np
import requests
from faster_whisper import WhisperModel
from faster_whisper.vad import VadOptions, get_speech_timestamps

import build_vod_catalogs as vod
from probe_audio_tracks import SERVER, account
from vod_provider_evidence import DeadlineSession, _error_category

RATE = 16000
STEP = RATE // 10


class Told(Exception):
    """A reason in our own words, which is safe to print."""


class Remote(io.RawIOBase):
    """One remote file as a file object, with a single open connection."""

    def __init__(self, session, url):
        self.session, self.url, self.at, self.pos, self.answer, self.size, self.count = session, url, 0, 0, None, None, 0
        self._open(0)

    def _open(self, at):
        self.drop()
        self.answer = self.session.get(self.url, headers={**vod.PROVIDER_HEADERS, "Range": f"bytes={at}-", "Accept-Encoding": "identity"},
                                       timeout=(10, 30), stream=True, allow_redirects=True)
        if self.answer.status_code not in (200, 206) or self.answer.status_code == 200 and at:
            status = self.answer.status_code
            self.drop()
            raise Told(f"the file answered {status}")
        stated = self.answer.headers.get("Content-Range", "").rpartition("/")[2] or self.answer.headers.get("Content-Length", "")
        self.size = self.size or int(stated)
        self.at = at

    def drop(self):
        if self.answer is not None:
            self.answer.close()
            self.answer = None

    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos

    def tell(self):
        return self.pos

    def seekable(self):
        return True

    def readable(self):
        return True

    def read(self, length=-1):
        if self.pos >= self.size:
            return b""
        length = min(length if length and length > 0 else 1 << 20, self.size - self.pos)
        gap = self.pos - self.at
        if not 0 <= gap <= 2 << 20:
            self._open(self.pos)
            gap = 0
        while gap:
            skipped = len(self.answer.raw.read(min(gap, 1 << 18)))
            if not skipped:
                raise Told("the file ended early")
            gap -= skipped
            self.at += skipped
            self.count += skipped
        data = self.answer.raw.read(length)
        self.at += len(data)
        self.pos = self.at
        self.count += len(data)
        return data


def listen(remote, wanted, start, seconds):
    """The sound of the tracks in these languages, as 16 kHz mono, each beginning at ``start``."""
    with av.open(remote) as box:
        tracks = {}
        for track in box.streams.audio:
            language = (track.metadata.get("language") or "und").lower()
            if language in wanted and language not in tracks:
                tracks[language] = track
        sounds = {name: np.zeros(int(seconds * RATE), np.float32) for name in tracks}
        turn = {name: av.AudioResampler(format="s16", layout="mono", rate=RATE) for name in tracks}
        by_index = {track.index: name for name, track in tracks.items()}
        done = set()
        box.seek(int(start * av.time_base))
        for packet in box.demux(list(tracks.values())):
            if packet.dts is None:
                continue
            name = by_index[packet.stream.index]
            for frame in packet.decode():
                began = float(frame.pts * frame.time_base) - start
                if began >= seconds:
                    done.add(name)
                for piece in turn[name].resample(frame):
                    sound = piece.to_ndarray().reshape(-1).astype(np.float32) / 32768
                    at = int(began * RATE)
                    a, b = max(at, 0), min(at + len(sound), len(sounds[name]))
                    if b > a:
                        sounds[name][a:b] = sound[a - at:b - at]
            if len(done) == len(tracks):
                break
    remote.drop()
    return sounds


def speech(sound):
    mask = np.zeros(len(sound) // STEP, bool)
    for part in get_speech_timestamps(sound, VadOptions(min_silence_duration_ms=300, speech_pad_ms=100)):
        mask[part["start"] // STEP:part["end"] // STEP + 1] = True
    return mask


def widened(mask, steps):
    return np.convolve(mask, np.ones(2 * steps + 1), "same") > 0


def lag(one, two, most=300):
    """How many steps ``two`` runs behind ``one``, by loudness."""
    loud = [np.log1p(1000 * np.sqrt(np.mean(sound[:len(sound) // STEP * STEP].reshape(-1, STEP) ** 2, 1))) for sound in (one, two)]
    loud = [np.diff(value) for value in loud]
    scores = {}
    for shift in range(-most, most + 1):
        a = loud[0][max(0, -shift):len(loud[0]) - max(0, shift)]
        b = loud[1][max(0, shift):len(loud[1]) - max(0, -shift)]
        scores[shift] = float(np.corrcoef(a, b)[0, 1])
    best = max(scores, key=scores.get)
    return best, round(scores[best], 2)


def words(model, sound):
    parts, _ = model.transcribe(sound, language="en", beam_size=1, vad_filter=True, word_timestamps=True,
                                condition_on_previous_text=False)
    return [(word.start, word.end, re.sub(r"[^a-z']", "", word.word.lower())) for part in parts for word in part.words or ()]


COMMON = set("""a an the and or but if so to of in on at by for with from into up down out over off as is are was were be been am i you he she
it we they me him her us them my your his its our their this that these those there here what who how why when where not no yes do does did
have has had will would can could should just all one some oh well right now then than too very get got go going come know see like say said
i'm you're he's she's it's we're they're don't didn't can't that's there's let's what's""".split())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-insecure-http", action="store_true")
    args = parser.parse_args(argv)
    config = vod.load_server_config(SERVER, allow_insecure_http=args.allow_insecure_http)
    session = DeadlineSession(time.monotonic() + 1500, {"requests": 0}, 400)
    patience = time.monotonic() + 900
    files = requests.Session()
    files.trust_env = False
    model = WhisperModel("base.en", device="cpu", compute_type="int8", cpu_threads=4)

    def episodes(show):
        detail = vod._request_panel_json_once(session, config, "get_series_info", item_id=show, maximum_bytes=8 * 1024 * 1024)
        seasons = detail.get("episodes") or {}
        return [row for part in (seasons.values() if isinstance(seasons, dict) else seasons)
                for row in (part if isinstance(part, list) else [part])]

    def sounds(row, wanted, start, seconds):
        while True:
            used, most = account(session, config)
            if used < most:
                break
            if time.monotonic() > patience:
                raise Told(f"{used} of {most} in use, so nothing was opened")
            time.sleep(30)
        remote = Remote(files, f"{config.base_url}/series/{config.username}/{config.password}/{row['id']}.{row['container_extension']}")
        try:
            return listen(remote, wanted, start, seconds)
        finally:
            remote.drop()
            print("    read", round(remote.count / 1e6), "MB")

    try:
        multi, plain = episodes("54158"), episodes("54159")
        for number, start in ((0, 300), (1, 900)):
            seconds = 300
            began = time.monotonic()
            many = sounds(multi[number], {"eng", "hin"}, start, seconds)
            one = sounds(plain[number], {"eng"}, start, seconds)["eng"]
            shift, alike = lag(one, many["eng"])
            print(json.dumps({"episode": number + 1, "from": start, "seconds": seconds, "shift": shift / 10, "alike": alike,
                              "took": round(time.monotonic() - began)}))
            english, hindi, original = speech(many["eng"]), speech(many["hin"]), speech(one)
            original = np.roll(original, shift)
            total = len(english) / 10
            print(json.dumps({"seconds of speech": {"multi, English": english.sum() / 10, "multi, Hindi": hindi.sum() / 10,
                                                    "plain, English": original.sum() / 10},
                              "English speech in multi where the plain copy has none": round((english & ~widened(original, 5)).sum() / 10, 1),
                              "the other way round": round((original & ~widened(english, 5)).sum() / 10, 1),
                              "English speech in multi where its Hindi track has none": round((english & ~widened(hindi, 5)).sum() / 10, 1),
                              "of": total}))
            heard = {"multi": words(model, many["eng"]), "plain": words(model, one)}
            quiet = ~widened(original, 5)
            extra = [word for a, b, word in heard["multi"] if quiet[min(int(a * 10), len(quiet) - 1)] and quiet[min(int(b * 10), len(quiet) - 1)]]
            print(json.dumps({"words heard": {name: len(value) for name, value in heard.items()}, "words of multi in the pauses of plain": len(extra),
                              "commonest of them": [word for word, _ in Counter(word for word in extra if word and word not in COMMON).most_common(24)]}))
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
