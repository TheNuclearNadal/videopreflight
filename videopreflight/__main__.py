"""Command line: videopreflight VIDEO [options]. Exit code 0 if every check passes, 1 otherwise."""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import __version__, check, report


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="videopreflight", description="Check a rendered video before you publish it.")
    p.add_argument("video", type=Path)
    p.add_argument("--size", help="exact WIDTHxHEIGHT, e.g. 1080x1920")
    p.add_argument("--speech-seconds", type=float, help="length of the voice track; the video must end 0.3-4 s after it")
    p.add_argument("--script", type=Path, help="the text that should be spoken")
    p.add_argument("--transcript", type=Path, help="transcript: .txt, Whisper .json, or [{expected, heard}] pairs")
    p.add_argument("--subtitles", type=Path, help=".ass or .srt file burned into or shipped with the video")
    p.add_argument("--lang", default="en", choices=["en", "it"], help="language for spelling out numbers")
    p.add_argument("--report", type=Path, help="folder for an HTML report with frames")
    p.add_argument("--json", action="store_true", help="print results as JSON")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args(argv)

    results = check(a.video, size=a.size, speech_seconds=a.speech_seconds, script=a.script,
                    transcript=a.transcript, subtitles=a.subtitles, lang=a.lang)
    if a.json:
        print(json.dumps([asdict(r) for r in results], ensure_ascii=False, indent=1))
    else:
        for r in results:
            print(f"{'PASS' if r.ok else 'FAIL'}  {r.name:10} {r.detail}")
    if a.report:
        print("report:", report(a.video, results, a.report), file=sys.stderr if a.json else sys.stdout)
    return 0 if all(r.ok for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
