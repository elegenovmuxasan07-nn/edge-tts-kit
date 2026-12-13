#!/usr/bin/env python3
"""
check_uz_voices.py - check whether the Uzbek Edge-TTS voices really exist.

It does two independent checks for each voice:
  1. LISTED : is the voice name in the live voice list returned by Microsoft's
              free Edge online service?
  2. PROBE  : can the voice actually synthesize a tiny audio clip?
              (this is the only real proof that a voice works)

Nothing is assumed. If the service cannot be reached, the verdict is UNKNOWN,
never "available".

Usage:
    python check_uz_voices.py
    python check_uz_voices.py --no-probe          # list check only
    python check_uz_voices.py --out my_output     # where reports are written

Needs internet access and:  pip install edge-tts   (free, no key, no account)
"""

import argparse
import asyncio
import datetime
import json
import os
import platform
import shutil
import sys
import tempfile

try:
    import edge_tts
except ImportError:
    print("edge-tts is not installed.\nRun:  pip install edge-tts")
    sys.exit(2)

TARGET_VOICES = ["uz-UZ-MadinaNeural", "uz-UZ-SardorNeural"]
PROBE_TEXT = "Salom, bu sinov."


def setup_console():
    """Make sure special letters (oʻ gʻ) print safely on any console."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def short_err(exc):
    text = f"{type(exc).__name__}: {exc}".replace("\n", " ")
    return text[:240]


def edge_tts_version():
    try:
        from importlib.metadata import version

        return version("edge-tts")
    except Exception:
        return "unknown"


async def fetch_voice_list(attempts=3):
    """Return (voices, error). voices is None when the service was unreachable."""
    last = ""
    for i in range(attempts):
        try:
            voices = await edge_tts.list_voices()
            return voices, ""
        except Exception as exc:  # network, TLS, service change, etc.
            last = short_err(exc)
            if i < attempts - 1:
                await asyncio.sleep(2 * (i + 1))
    return None, last


async def synthesize(text, voice, path, rate="+0%", attempts=3):
    """Create an MP3 with Edge-TTS. Return (ok, error)."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    last = ""
    for i in range(attempts):
        try:
            communicate = edge_tts.Communicate(text, voice, rate=rate)
            await communicate.save(path)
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


def decide_verdict(listed, probe):
    """listed: True/False/None   probe: 'ok' | 'failed' | 'skipped'"""
    if listed is False:
        return "NOT_FOUND"
    if probe == "ok":
        return "AVAILABLE"
    if probe == "failed":
        return "LISTED_BUT_SYNTHESIS_FAILED" if listed else "UNKNOWN"
    return "LISTED" if listed else "UNKNOWN"


async def check_voices(targets=None, probe=True, attempts=3):
    targets = targets or TARGET_VOICES
    voices, list_error = await fetch_voice_list(attempts)

    report = {
        "checked_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "edge_tts_version": edge_tts_version(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "voice_list_ok": voices is not None,
        "voice_list_error": list_error,
        "total_voices": len(voices) if voices is not None else None,
        "all_uzbek_voices_found": [],
        "voices": [],
    }

    names = {}
    if voices is not None:
        for v in voices:
            names[v.get("ShortName", "")] = v
        report["all_uzbek_voices_found"] = sorted(
            n for n, v in names.items()
            if n.lower().startswith("uz-") or str(v.get("Locale", "")).lower().startswith("uz")
        )

    probe_dir = tempfile.mkdtemp(prefix="uz_probe_") if probe else None
    try:
        for target in targets:
            info = names.get(target)
            listed = (target in names) if voices is not None else None
            entry = {
                "voice": target,
                "listed": listed,
                "gender": info.get("Gender") if info else None,
                "friendly_name": info.get("FriendlyName") if info else None,
                "probe": "skipped",
                "probe_error": "",
            }
            if probe and listed is not False:
                path = os.path.join(probe_dir, target + ".mp3")
                ok, err = await synthesize(PROBE_TEXT, target, path, attempts=attempts)
                entry["probe"] = "ok" if ok else "failed"
                entry["probe_error"] = err
            entry["verdict"] = decide_verdict(listed, entry["probe"])
            report["voices"].append(entry)
    finally:
        if probe_dir:
            shutil.rmtree(probe_dir, ignore_errors=True)

    return report


VERDICT_TEXT = {
    "AVAILABLE": "AVAILABLE - voice is in the list and really produced audio",
    "LISTED": "LISTED - voice is in the list (synthesis not tested in this run)",
    "LISTED_BUT_SYNTHESIS_FAILED": "LISTED, BUT synthesis failed",
    "NOT_FOUND": "NOT FOUND - the service does not list this voice",
    "UNKNOWN": "UNKNOWN - could not verify (service unreachable or synthesis failed)",
}


def format_report(report):
    lines = [
        "Edge-TTS Uzbek voice check",
        f"Time           : {report['checked_at']}",
        f"edge-tts       : {report['edge_tts_version']}   Python {report['python']}",
    ]
    if report["voice_list_ok"]:
        lines.append(
            f"Voice list     : OK ({report['total_voices']} voices total)"
        )
        found = report["all_uzbek_voices_found"]
        lines.append("Uzbek voices in list: " + (", ".join(found) if found else "none"))
    else:
        lines.append("Voice list     : FAILED - " + report["voice_list_error"])
    lines.append("")
    for v in report["voices"]:
        lines.append(f"* {v['voice']}")
        lines.append(f"    listed  : {v['listed']}")
        if v["gender"]:
            lines.append(f"    gender  : {v['gender']}")
        lines.append(f"    probe   : {v['probe']}")
        if v["probe_error"]:
            lines.append(f"    error   : {v['probe_error']}")
        lines.append(f"    VERDICT : {VERDICT_TEXT.get(v['verdict'], v['verdict'])}")
    if not report["voice_list_ok"]:
        lines += [
            "",
            "Could not reach the Edge voice service, so nothing above counts as",
            "tested. Check your internet connection, run `pip install -U edge-tts`,",
            "and try again.",
        ]
    return "\n".join(lines)


def write_reports(report, out_dir, base="voice_report"):
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, base + ".json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    with open(os.path.join(out_dir, base + ".txt"), "w", encoding="utf-8") as f:
        f.write(format_report(report) + "\n")


def main():
    setup_console()
    parser = argparse.ArgumentParser(description="Check Uzbek Edge-TTS voices.")
    parser.add_argument("--out", default="output", help="folder for the report files")
    parser.add_argument("--no-probe", action="store_true", help="skip the real synthesis test")
    parser.add_argument("--attempts", type=int, default=3, help="retries per network call")
    parser.add_argument("--voices", nargs="+", default=TARGET_VOICES, help="voice names to check")
    args = parser.parse_args()

    report = asyncio.run(
        check_voices(args.voices, probe=not args.no_probe, attempts=args.attempts)
    )
    print(format_report(report))
    write_reports(report, args.out)
    print(f"\nReport saved to: {os.path.join(args.out, 'voice_report.txt')} (+ .json)")

    all_good = all(v["verdict"] in ("AVAILABLE", "LISTED") for v in report["voices"])
    sys.exit(0 if all_good else 1)


if __name__ == "__main__":
    main()
