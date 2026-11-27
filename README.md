# `tts_engine.py` — Shared Festival TTS Engine

`tts_engine.py` is the shared Python processing core behind `ftts` and `mtts`. It handles text sanitization for Festival (`text2wave`), natural text chunking with pause markers, fault-tolerant synthesis with sentence/line fallback, and WAV sample fade-in/fade-out so downstream players receive clean, click-free audio segments.

## Repository Layout

    .
    ├── bin/
    │   ├── ftts            # Streaming playback wrapper (aplay + pause tags)
    │   └── mtts            # Batch playback wrapper (lame + merge + mpv)
    ├── engine/
    │   └── tts_engine.py   # Shared sanitization, chunking, synthesis, and WAV fading
    └── README.md

## Responsibilities

1. **Sanitization (`sanitize_text`):** Strips non-ASCII characters, removes symbols that can cause Festival errors, and collapses repeated punctuation.
2. **Chunking (`chunk_text`):** Splits input into manageable chunks (~160–260 characters) at sentence, clause, and paragraph boundaries while keeping decimal numbers (such as `3.14`) intact and emitting pause markers (`<CLAUSE>`, `<SENT>`, `<PARA>`).
3. **Fault-Tolerant Synthesis (`synth_one`, `synth_with_fallback`):** Runs `text2wave` with a configurable `Duration_Stretch`. If a chunk fails or crashes Festival, it splits into smaller sentence/line segments and skips only problematic segments rather than aborting the entire run.
4. **Click Reduction (`fade_wav`):** Applies a short fade-in (`10 ms`) and fade-out (`15 ms`) to 16-bit mono PCM WAV samples so waveform boundary jumps do not pop in `aplay` or `lame`.

## Installation

Make the wrapper scripts executable and symlink them into `~/.local/bin`:

    chmod +x bin/ftts bin/mtts
    ln -sf "$(pwd)/bin/ftts" ~/.local/bin/ftts
    ln -sf "$(pwd)/bin/mtts" ~/.local/bin/mtts

## CLI Usage

`tts_engine.py` reads input text from `stdin` and writes structured status lines to `stdout`:

    python3 engine/tts_engine.py --work-dir /tmp/tts_work --stretch 0.7 --include-pauses < input.txt

### Options

* `--work-dir DIR` *(required)*: Directory where generated `.wav` segments are written.
* `--stretch FLOAT` *(default: `0.7`)*: Festival `Duration_Stretch` value controlling speaking pace.
* `--include-pauses` *(flag)*: Emits `PAUSE\t<milliseconds>` lines at clause, sentence, and paragraph boundaries.

### Output Protocol (`stdout`)

* `WAV\t/path/to/seg_0000.wav` — A synthesized, faded WAV file ready for playback or encoding.
* `PAUSE\t180` — Suggested pause duration in milliseconds (emitted only when `--include-pauses` is set).

## How Wrappers Use It

* **`bin/ftts`:** Calls `tts_engine.py` with `--stretch 0.6 --include-pauses` and streams each `WAV` and `PAUSE` line immediately to `aplay`.
* **`bin/mtts`:** Calls `tts_engine.py` with `--stretch 0.7` (omitting `--include-pauses`), encodes each `WAV` segment to MP3 via `lame`, merges them into one file, and plays it with `mpv`.