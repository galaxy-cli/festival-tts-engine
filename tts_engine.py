#!/usr/bin/env python3
"""Shared Festival TTS engine: sanitization, chunking, synthesis, and WAV fading."""

import argparse
import os
import re
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

SOFT_MAX = 160
HARD_MAX = 260
PAUSE_MS = {"<CLAUSE>": 90, "<SENT>": 180, "<PARA>": 420}


def sanitize_text(raw: str) -> str:
    ascii_text = raw.encode("ascii", errors="ignore").decode("ascii")
    ascii_text = re.sub(r"[`~@#$%^&*_=+\\|<>{}\[\]]", " ", ascii_text)
    ascii_text = re.sub(r"([!\"#$%&'()*+,\-./:;<=>?@\[\\\]^_`{|}~])\1+", r"\1 ", ascii_text)
    return ascii_text


def chunk_text(raw: str):
    cleaned = sanitize_text(raw)
    buf = []

    def flush(tag=""):
        nonlocal buf
        text = re.sub(r"\s+", " ", " ".join(buf)).strip()
        if text:
            yield ("TEXT", text)
            if tag:
                yield ("PAUSE", PAUSE_MS[tag])
        buf = []

    for raw_line in cleaned.splitlines():
        line = raw_line.strip()
        if not line:
            yield from flush("<PARA>")
            continue
        for tok in line.split():
            if re.fullmatch(r"[-=*_]{3,}", tok):
                yield from flush("<PARA>")
                continue
            buf.append(tok)
            cur = " ".join(buf)
            is_decimal = bool(re.fullmatch(r"[0-9]+\.[0-9]+", tok))
            ends_sent = (not is_decimal) and bool(re.search(r"[.!?][\"')\]]*$", tok))
            ends_clause = bool(re.search(r"[,;:—-]$", tok))
            if ends_sent and len(cur) >= 20:
                yield from flush("<SENT>")
            elif ends_clause and len(cur) >= SOFT_MAX:
                yield from flush("<CLAUSE>")
            elif len(cur) >= HARD_MAX:
                yield from flush("<SENT>")

    yield from flush("")


def fade_wav(src: Path, dst: Path, fade_in_ms: float = 10.0, fade_out_ms: float = 15.0) -> None:
    with wave.open(str(src), "rb") as r:
        params = r.getparams()
        nframes = r.getnframes()
        frames = r.readframes(nframes)

    if params.sampwidth == 2 and params.nchannels == 1 and nframes > 0:
        samples = list(struct.unpack("<" + "h" * nframes, frames))
        fi = min(int(params.framerate * (fade_in_ms / 1000.0)), nframes // 2)
        fo = min(int(params.framerate * (fade_out_ms / 1000.0)), nframes // 2)
        for i in range(fi):
            samples[i] = int(samples[i] * (i / max(fi, 1)))
        for i in range(fo):
            idx = nframes - 1 - i
            samples[idx] = int(samples[idx] * (i / max(fo, 1)))
        frames = struct.pack("<" + "h" * nframes, *samples)

    with wave.open(str(dst), "wb") as w:
        w.setparams(params)
        w.writeframes(frames)


def synth_one(text: str, out_wav: Path, stretch: float = 0.7) -> bool:
    raw_wav = out_wav.with_suffix(".raw.wav")
    completed = False
    try:
        res = subprocess.run(
            ["text2wave", "-eval", f"(Parameter.set 'Duration_Stretch {stretch})", "-o", str(raw_wav)],
            input=text + "\n",
            text=True,
            capture_output=True,
            start_new_session=True,
        )
        if res.returncode != 0 or not raw_wav.exists() or raw_wav.stat().st_size == 0:
            return False
        fade_wav(raw_wav, out_wav)
        completed = out_wav.exists() and out_wav.stat().st_size > 0
        return completed
    except KeyboardInterrupt:
        out_wav.unlink(missing_ok=True)
        raise
    finally:
        raw_wav.unlink(missing_ok=True)
        if not completed:
            out_wav.unlink(missing_ok=True)


def synth_with_fallback(text: str, base_path: Path, stretch: float) -> list[Path]:
    if synth_one(text, base_path, stretch):
        return [base_path]

    # Line/sentence fallback if a chunk crashes Festival
    results = []
    sub_parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if re.search(r"[A-Za-z0-9]", s)]
    for idx, part in enumerate(sub_parts):
        sub_wav = base_path.with_name(f"{base_path.stem}_sub{idx}.wav")
        if synth_one(part, sub_wav, stretch):
            results.append(sub_wav)
        else:
            print(f"tts_engine: warning: skipped problematic segment", file=sys.stderr)
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work-dir", required=True)
    ap.add_argument("--stretch", type=float, default=0.7)
    ap.add_argument("--include-pauses", action="store_true")
    args = ap.parse_args()

    raw_text = sys.stdin.read()
    if not raw_text.strip():
        print("tts_engine: input text is empty", file=sys.stderr)
        return 1

    work_dir = Path(args.work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    seq = 0
    produced_any = False
    for kind, val in chunk_text(raw_text):
        if kind == "PAUSE":
            if args.include_pauses and produced_any:
                print(f"PAUSE\t{val}", flush=True)
            continue

        wav_path = work_dir / f"seg_{seq:04d}.wav"
        seq += 1
        for generated in synth_with_fallback(val, wav_path, args.stretch):
            produced_any = True
            print(f"WAV\t{generated}", flush=True)

    try:
            for kind, val in chunk_text(raw_text):
                if kind == "PAUSE":
                    if args.include_pauses and produced_any:
                        print(f"PAUSE\t{val}", flush=True)
                    continue

                wav_path = work_dir / f"seg_{seq:04d}.wav"
                seq += 1
                for generated in synth_with_fallback(val, wav_path, args.stretch):
                    produced_any = True
                    print(f"WAV\t{generated}", flush=True)
        except KeyboardInterrupt:
            return 130

        return 0 if produced_any else 1

if __name__ == "__main__":
    sys.exit(main())
