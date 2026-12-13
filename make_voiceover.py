#!/usr/bin/env python3
"""
make_voiceover.py - turn a complete Uzbek script into ONE MP3 (free Edge-TTS).

How it works
  1. Reads your script (a text file, stdin, or --text).
  2. Cleans it lightly, splits it into short chunks at sentence boundaries.
  3. Synthesizes every chunk with Edge-TTS (no API key, no account).
  4. Joins the chunks into a single MP3.

Works on a phone in Termux with just Python + edge-tts. ffmpeg is OPTIONAL: it is
only used for pauses between paragraphs (--pause-ms) or a clean re-encode
(--reencode). Without ffmpeg the chunks are joined byte by byte, which normal MP3
players handle fine.

Examples
    python make_voiceover.py myscript.txt
    python make_voiceover.py myscript.txt --out ~/storage/downloads/voiceover.mp3
    python make_voiceover.py myscript.txt --voice uz-UZ-SardorNeural --rate=+8%
    python make_voiceover.py myscript.txt --dry-run      # no internet needed

Script format
    - Plain text, UTF-8. Blank line = new paragraph.
    - Lines starting with # are comments and are not spoken.
    - Write numbers as words ("yigirma besh", not "25"); Edge-TTS can misread digits.
    - oʻ / gʻ may be typed with ʻ, ' or ’. All are accepted (see --apostrophe).

Nothing here proves how a voice SOUNDS. Always listen to the result.
"""

import argparse
import asyncio
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile

from check_uz_voices import TARGET_VOICES, setup_console, short_err
from generate_uz_samples import FORMS, apply_form

import edge_tts

DEFAULT_VOICE = TARGET_VOICES[0]  # uz-UZ-MadinaNeural

_URL = re.compile(r"https?://\S+|www\.\S+")
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200d]")
_MARKUP = re.compile(r"[*_`~]+")
_SENT_SPLIT = re.compile(r"(?<=[.!?\u2026])\s+")
_SOFT_SPLIT = re.compile(r"(?<=[,;:])\s+")


# ----------------------------------------------------------------- text prep
def read_script(args):
    if args.text:
        return args.text
    if not args.script or args.script == "-":
        if sys.stdin.isatty():
            print("No script given. Pass a file, use --text, or pipe text in.")
            sys.exit(2)
        return sys.stdin.read()
    path = os.path.expanduser(args.script)
    if not os.path.exists(path):
        print(f"Script file not found: {path}")
        sys.exit(2)
    with open(path, encoding="utf-8-sig") as f:  # utf-8-sig drops a BOM if present
        return f.read()


def clean_paragraphs(raw, apostrophe):
    """Return a list of cleaned paragraphs (strings)."""
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln for ln in raw.split("\n") if not ln.strip().startswith("#")]
    paragraphs, current = [], []
    for ln in lines:
        if ln.strip():
            current.append(ln.strip())
        elif current:
            paragraphs.append(" ".join(current))
            current = []
    if current:
        paragraphs.append(" ".join(current))

    cleaned = []
    for p in paragraphs:
        p = _URL.sub("", p)
        p = _EMOJI.sub("", p)
        p = _MARKUP.sub("", p)
        p = re.sub(r"\s+", " ", p).strip()
        p = apply_form(p, apostrophe)
        if re.search(r"\w", p):
            cleaned.append(p)
    return cleaned


def split_long(sentence, max_chars):
    """Split one over-long sentence at , ; : and, as a last resort, at spaces."""
    if len(sentence) <= max_chars:
        return [sentence]
    pieces, cur = [], ""
    for part in _SOFT_SPLIT.split(sentence):
        if len(part) > max_chars:  # still too long: split on spaces
            if cur:
                pieces.append(cur)
                cur = ""
            words, buf = part.split(" "), ""
            for w in words:
                if buf and len(buf) + 1 + len(w) > max_chars:
                    pieces.append(buf)
                    buf = w
                else:
                    buf = (buf + " " + w).strip()
            if buf:
                pieces.append(buf)
            continue
        if cur and len(cur) + 1 + len(part) > max_chars:
            pieces.append(cur)
            cur = part
        else:
            cur = (cur + " " + part).strip()
    if cur:
        pieces.append(cur)
    return pieces


def make_chunks(paragraphs, max_chars):
    """Return a list of dicts: {text, para_end}. para_end marks a paragraph's last chunk."""
    chunks = []
    for p in paragraphs:
        pieces = []
        for s in _SENT_SPLIT.split(p):
            s = s.strip()
            if s:
                pieces.extend(split_long(s, max_chars))
        cur = ""
        para_chunks = []
        for piece in pieces:
            if cur and len(cur) + 1 + len(piece) > max_chars:
                para_chunks.append(cur)
                cur = piece
            else:
                cur = (cur + " " + piece).strip()
        if cur:
            para_chunks.append(cur)
        for i, text in enumerate(para_chunks):
            chunks.append({"text": text, "para_end": i == len(para_chunks) - 1})
    return chunks


def digit_warning(paragraphs):
    found = []
    for p in paragraphs:
        found.extend(re.findall(r"\S*\d\S*", p))
    return found


# ---------------------------------------------------------- option handling
def fix_option(value, unit, name):
    """Make '10%' -> '+10%', validate the shape edge-tts expects."""
    v = value.strip()
    if re.fullmatch(r"\d+" + unit, v):
        v = "+" + v
    if not re.fullmatch(r"[+-]\d+" + unit, v):
        print(f"Bad {name} value '{value}'. Expected like +10{unit} or -10{unit}")
        print(f"(use an equals sign: --{name}=-10{unit})")
        sys.exit(2)
    return v


# ---------------------------------------------------------------- synthesis
async def synth_part(text, voice, rate, pitch, volume, path, attempts):
    last = ""
    for i in range(attempts):
        try:
            comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch, volume=volume)
            await comm.save(path)
            if os.path.exists(path) and os.path.getsize(path) > 1000:
                return True, ""
            last = "service returned an empty or too-small audio file"
        except Exception as exc:
            last = short_err(exc)
        if os.path.exists(path):
            try:
                os.remove(path)
            except OSError:
                pass
        if i < attempts - 1:
            await asyncio.sleep(2 * (i + 1))
    return False, last


def part_name(index, voice, rate, pitch, volume, text):
    key = f"{voice}|{rate}|{pitch}|{volume}|{text}".encode("utf-8")
    return f"part_{index:04d}_{hashlib.sha1(key).hexdigest()[:10]}.mp3"


# ------------------------------------------------------------------ joining
def join_plain(part_paths, out_path):
    """Byte-by-byte join. Edge-TTS parts share one format, so this plays fine."""
    with open(out_path, "wb") as out:
        for p in part_paths:
            with open(p, "rb") as f:
                shutil.copyfileobj(f, out)


def join_ffmpeg(chunks_paths, para_ends, pause_ms, out_path, workdir):
    """Join with ffmpeg: optional silence after each paragraph, clean re-encode."""
    ff = shutil.which("ffmpeg")
    silence = None
    if pause_ms > 0:
        silence = os.path.join(workdir, "silence.mp3")
        cmd = [
            ff, "-y", "-loglevel", "error", "-f", "lavfi",
            "-i", "anullsrc=r=24000:cl=mono", "-t", f"{pause_ms / 1000:.3f}",
            "-c:a", "libmp3lame", "-b:a", "48k", silence,
        ]
        subprocess.run(cmd, check=True)

    def q(path):
        return "'" + path.replace("'", "'\\''") + "'"

    list_path = os.path.join(workdir, "concat.txt")
    with open(list_path, "w", encoding="utf-8") as f:
        for i, p in enumerate(chunks_paths):
            f.write(f"file {q(os.path.abspath(p))}\n")
            if silence and para_ends[i] and i != len(chunks_paths) - 1:
                f.write(f"file {q(os.path.abspath(silence))}\n")

    cmd = [
        ff, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", list_path,
        "-c:a", "libmp3lame", "-b:a", "64k", "-ar", "24000", "-ac", "1", "-f", "mp3", out_path,
    ]
    subprocess.run(cmd, check=True)


def duration_text(path):
    probe = shutil.which("ffprobe")
    if not probe:
        return None
    try:
        res = subprocess.run(
            [probe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nk=1:nw=1", path],
            capture_output=True, text=True, timeout=30,
        )
        secs = float(res.stdout.strip())
        return f"{int(secs // 60)}:{int(secs % 60):02d} ({secs:.1f} s)"
    except Exception:
        return None


# --------------------------------------------------------------------- main
async def run(args):
    raw = read_script(args)
    paragraphs = clean_paragraphs(raw, args.apostrophe)
    if not paragraphs:
        print("The script has no speakable text.")
        return 2
    chunks = make_chunks(paragraphs, args.max_chars)

    rate = fix_option(args.rate, "%", "rate")
    pitch = fix_option(args.pitch, "Hz", "pitch")
    volume = fix_option(args.volume, "%", "volume")

    words = sum(len(c["text"].split()) for c in chunks)
    print(f"Script: {len(paragraphs)} paragraph(s), {len(chunks)} chunk(s), {words} words")
    print(f"Voice : {args.voice}   rate {rate}  pitch {pitch}  volume {volume}")

    digits = digit_warning(paragraphs)
    if digits:
        shown = ", ".join(digits[:6]) + (" ..." if len(digits) > 6 else "")
        print(f"WARNING: digits found ({shown}). Edge-TTS may misread them; "
              "write numbers as words.")

    if args.dry_run:
        print("\n--dry-run: nothing is sent to the internet.\n")
        for i, c in enumerate(chunks, 1):
            mark = "  [paragraph end]" if c["para_end"] else ""
            print(f"{i:03d} ({len(c['text'])} chars){mark}\n    {c['text']}")
        return 0

    out_path = os.path.abspath(os.path.expanduser(args.out))
    out_dir = os.path.dirname(out_path)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(out_path))[0]
    parts_dir = os.path.join(out_dir, f".{stem}_parts")
    os.makedirs(parts_dir, exist_ok=True)

    part_paths, reused, created, failed = [], 0, 0, []
    consecutive = 0
    for i, c in enumerate(chunks, 1):
        path = os.path.join(
            parts_dir, part_name(i, args.voice, rate, pitch, volume, c["text"])
        )
        part_paths.append(path)
        if not args.no_resume and os.path.exists(path) and os.path.getsize(path) > 1000:
            reused += 1
            consecutive = 0
            print(f"[{i}/{len(chunks)}] reused from earlier run")
            continue
        ok, err = await synth_part(
            c["text"], args.voice, rate, pitch, volume, path, args.attempts
        )
        if ok:
            created += 1
            consecutive = 0
            print(f"[{i}/{len(chunks)}] ok ({os.path.getsize(path)} bytes)")
        else:
            failed.append((i, err))
            consecutive += 1
            print(f"[{i}/{len(chunks)}] FAILED: {err}")
            if consecutive >= 3:
                print("3 chunks in a row failed. Stopping.")
                break
        await asyncio.sleep(0.3)  # be polite to the free service

    if failed:
        print(f"\nNo MP3 was written: {len(failed)} chunk(s) failed, and a file with")
        print("missing sentences would be misleading.")
        print("Check your connection, run `python check_uz_voices.py`, and consider")
        print("`pip install -U edge-tts`. Run the same command again: finished")
        print(f"chunks are kept in {parts_dir} and will be reused.")
        return 1

    want_ffmpeg = args.pause_ms > 0 or args.reencode
    have_ffmpeg = shutil.which("ffmpeg") is not None
    tmp_out = out_path + ".tmp"
    method = "plain join"
    if want_ffmpeg and have_ffmpeg:
        work = tempfile.mkdtemp(prefix="vo_")
        try:
            join_ffmpeg(part_paths, [c["para_end"] for c in chunks],
                        args.pause_ms, tmp_out, work)
            method = "ffmpeg join" + (f" with {args.pause_ms} ms paragraph pauses"
                                      if args.pause_ms > 0 else "")
        except Exception as exc:
            print(f"ffmpeg step failed ({short_err(exc)}); using plain join instead.")
            join_plain(part_paths, tmp_out)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    else:
        if want_ffmpeg:
            print("ffmpeg not found, so pauses/re-encode are skipped. In Termux you can")
            print("add it with: pkg install ffmpeg   (optional)")
        join_plain(part_paths, tmp_out)
    os.replace(tmp_out, out_path)

    if not args.keep_parts:
        shutil.rmtree(parts_dir, ignore_errors=True)

    size = os.path.getsize(out_path)
    print(f"\nDone: {out_path}")
    print(f"Size : {size} bytes   Join: {method}   "
          f"Chunks: {created} new, {reused} reused")
    dur = duration_text(out_path)
    if dur:
        print(f"Length: {dur}")
    print("Audio was created. Listen to it yourself before using it: this script")
    print("cannot judge how natural the Uzbek sounds.")
    return 0


def main():
    setup_console()
    ap = argparse.ArgumentParser(
        description="Convert a complete Uzbek script into one MP3 with free Edge-TTS."
    )
    ap.add_argument("script", nargs="?", help="script text file (or - for stdin)")
    ap.add_argument("--text", help="speak this text instead of a file")
    ap.add_argument("--out", default="output/voiceover.mp3", help="output MP3 path")
    ap.add_argument("--voice", default=DEFAULT_VOICE, help=f"default {DEFAULT_VOICE}")
    ap.add_argument("--rate", default="+0%", help="speed, e.g. --rate=+8%% or --rate=-5%%")
    ap.add_argument("--pitch", default="+0Hz", help="e.g. --pitch=-5Hz")
    ap.add_argument("--volume", default="+0%", help="e.g. --volume=+10%%")
    ap.add_argument("--max-chars", type=int, default=400,
                    help="max characters per chunk (default 400)")
    ap.add_argument("--apostrophe", choices=list(FORMS), default="modifier",
                    help="spelling of oʻ/gʻ sent to the voice (default modifier)")
    ap.add_argument("--pause-ms", type=int, default=0,
                    help="silence after each paragraph (needs ffmpeg, optional)")
    ap.add_argument("--reencode", action="store_true",
                    help="clean re-encode with ffmpeg (optional)")
    ap.add_argument("--keep-parts", action="store_true", help="keep per-chunk MP3 files")
    ap.add_argument("--no-resume", action="store_true", help="do not reuse earlier chunks")
    ap.add_argument("--attempts", type=int, default=3, help="retries per chunk")
    ap.add_argument("--dry-run", action="store_true",
                    help="show the chunks without contacting the internet")
    args = ap.parse_args()
    sys.exit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
