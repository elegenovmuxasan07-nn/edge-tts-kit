#!/usr/bin/env python3
"""
generate_uz_samples.py - make short Uzbek test clips with free Edge-TTS.

For every Uzbek voice that the live voice list does NOT rule out, it creates one
MP3 per test sentence. Real synthesis is the test: a voice is only reported as
working if its clips were actually created.

Usage:
    python generate_uz_samples.py
    python generate_uz_samples.py --out ~/storage/downloads/uz_samples   # Android/Termux
    python generate_uz_samples.py --apostrophe all     # also try ' and ’ spellings
    python generate_uz_samples.py --rate=+10%          # note the '=' for rate values

Output:
    <out>/<voice>/<id>_<spelling>.mp3
    <out>/samples_report.txt and samples_report.json

Whether oʻ and gʻ are pronounced correctly has to be judged by ear. This script
can only tell you that audio was produced, not that it sounds right.
"""

import argparse
import asyncio
import datetime
import json
import os
import re
import sys

from check_uz_voices import (
    TARGET_VOICES,
    check_voices,
    edge_tts_version,
    setup_console,
    synthesize,
)

# The three spellings people use for the Uzbek oʻ / gʻ letters.
FORMS = {
    "modifier": "\u02bb",     # ʻ  (correct Uzbek Latin letter)
    "ascii": "'",             # '  (plain apostrophe, what many keyboards give)
    "right-quote": "\u2019",  # ’  (curly apostrophe)
}

# any apostrophe-like mark right after o/g and before a letter -> o' / g' letter
_APOS = re.compile("([oOgG])[\u02bb\u02bc'\u2018\u2019`\u00b4](?=[A-Za-z])")


def apply_form(text, form):
    ch = FORMS[form]
    return _APOS.sub(lambda m: m.group(1) + ch, text)


def load_sentences(path):
    if not os.path.exists(path):
        print(f"Sentence file not found: {path}")
        sys.exit(2)
    sentences = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#"):
                sentences.append((f"s{len(sentences) + 1:02d}", line))
    if not sentences:
        print("No sentences found in", path)
        sys.exit(2)
    return sentences


async def run(args):
    sentences = load_sentences(args.sentences)
    forms = list(FORMS) if args.apostrophe == "all" else [args.apostrophe]
    out_dir = os.path.expanduser(args.out)
    os.makedirs(out_dir, exist_ok=True)

    # List check only; the clip synthesis itself is the real test.
    voice_report = await check_voices(args.voices, probe=False, attempts=args.attempts)
    if voice_report["voice_list_ok"]:
        print(f"Voice list OK ({voice_report['total_voices']} voices).")
    else:
        print("Could not fetch the voice list:", voice_report["voice_list_error"])
        print("Will still try to synthesize; clips decide what works.\n")

    results = []
    voice_summaries = []
    for v in voice_report["voices"]:
        name = v["voice"]
        if v["verdict"] == "NOT_FOUND" and not args.force:
            print(f"- {name}: NOT in the voice list, skipping (use --force to try anyway)")
            voice_summaries.append(
                {"voice": name, "status": "SKIPPED_NOT_LISTED", "ok": 0, "total": 0}
            )
            continue

        print(f"\n== {name} ==")
        ok_count = 0
        total = 0
        consecutive_fail = 0
        aborted = False
        for sid, text in sentences:
            for form in forms:
                if aborted:
                    break
                spoken = apply_form(text, form)
                path = os.path.join(out_dir, name, f"{sid}_{form}.mp3")
                total += 1
                ok, err = await synthesize(
                    spoken, name, path, rate=args.rate, attempts=args.attempts
                )
                results.append(
                    {
                        "voice": name,
                        "id": sid,
                        "spelling": form,
                        "text": spoken,
                        "file": path if ok else None,
                        "bytes": os.path.getsize(path) if ok else 0,
                        "ok": ok,
                        "error": err,
                    }
                )
                if ok:
                    ok_count += 1
                    consecutive_fail = 0
                    print(f"  OK    {sid}_{form}.mp3  ({os.path.getsize(path)} bytes)")
                else:
                    consecutive_fail += 1
                    print(f"  FAIL  {sid}_{form}.mp3  {err}")
                    if consecutive_fail >= 3:
                        print("  3 failures in a row, stopping this voice.")
                        aborted = True
                await asyncio.sleep(0.4)  # be polite to the free service
            if aborted:
                break

        if total and ok_count == total:
            status = "ALL_CLIPS_CREATED"
        elif ok_count:
            status = "PARTIAL"
        else:
            status = "NO_CLIPS_CREATED"
        voice_summaries.append(
            {"voice": name, "status": status, "ok": ok_count, "total": total}
        )

    report = {
        "created_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "edge_tts_version": edge_tts_version(),
        "voice_list_ok": voice_report["voice_list_ok"],
        "voice_list_error": voice_report["voice_list_error"],
        "rate": args.rate,
        "spellings": forms,
        "voices": voice_summaries,
        "clips": results,
    }
    with open(os.path.join(out_dir, "samples_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    lines = ["Uzbek sample clips - summary", f"Created: {report['created_at']}", ""]
    for s in voice_summaries:
        lines.append(f"{s['voice']}: {s['status']} ({s['ok']}/{s['total']} clips)")
    lines += [
        "",
        "Status words: ALL_CLIPS_CREATED means audio files exist. It does NOT",
        "mean the pronunciation of oʻ / gʻ is correct - listen and judge by ear.",
    ]
    text_report = "\n".join(lines)
    with open(os.path.join(out_dir, "samples_report.txt"), "w", encoding="utf-8") as f:
        f.write(text_report + "\n")

    print("\n" + text_report)
    print(f"\nClips folder: {out_dir}")
    return 0 if any(s["ok"] for s in voice_summaries) else 1


def main():
    setup_console()
    parser = argparse.ArgumentParser(description="Generate Uzbek Edge-TTS test clips.")
    parser.add_argument("--out", default="output", help="output folder")
    parser.add_argument("--sentences", default="uz_test_sentences.txt")
    parser.add_argument(
        "--apostrophe",
        choices=list(FORMS) + ["all"],
        default="modifier",
        help="how oʻ/gʻ are spelled in the text sent to the voice (default: modifier)",
    )
    parser.add_argument("--rate", default="+0%", help="speaking rate, e.g. --rate=+10%%")
    parser.add_argument("--voices", nargs="+", default=TARGET_VOICES)
    parser.add_argument("--force", action="store_true", help="try voices even if not listed")
    parser.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args()
    sys.exit(asyncio.run(run(args)))


if __name__ == "__main__":
    main()
