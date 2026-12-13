"""videopreflight: check a rendered video before you publish it.

Every check returns PASS or FAIL with the reason. No network, no models: it needs only ffmpeg/ffprobe on PATH.
The speech check compares your script with a transcript you already have (for example Whisper's JSON output).
"""
from __future__ import annotations

import difflib
import json
import re
import subprocess
import unicodedata
from dataclasses import dataclass
from pathlib import Path

__version__ = "0.1.0"


@dataclass
class Result:
    name: str
    ok: bool
    detail: str
    warn: bool = False  # passed, but worth a human look


def _run(args: list[str]) -> str:
    """ffmpeg's analysis filters write to stderr, so both streams are returned together."""
    r = subprocess.run(args, capture_output=True, text=True)
    return r.stdout + r.stderr


def probe(video: Path) -> dict:
    out = _run(["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(video)])
    j = json.loads(out)
    v = next((s for s in j.get("streams", []) if s["codec_type"] == "video"), None)
    a = next((s for s in j.get("streams", []) if s["codec_type"] == "audio"), None)
    num, den = (v or {}).get("avg_frame_rate", "0/1").split("/")
    return {"duration": float(j["format"]["duration"]), "video": v, "audio": a, "fps": float(num) / float(den or 1)}


# --- text comparison -------------------------------------------------------------------------------------------

_IT_UNITS = ("zero uno due tre quattro cinque sei sette otto nove dieci undici dodici tredici quattordici quindici "
             "sedici diciassette diciotto diciannove").split()
_IT_TENS = {2: "venti", 3: "trenta", 4: "quaranta", 5: "cinquanta", 6: "sessanta", 7: "settanta", 8: "ottanta", 9: "novanta"}
_EN_UNITS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
             "seventeen eighteen nineteen").split()
_EN_TENS = {2: "twenty", 3: "thirty", 4: "forty", 5: "fifty", 6: "sixty", 7: "seventy", 8: "eighty", 9: "ninety"}


def number_to_words(n: int, lang: str) -> str:
    """Transcribers write «40», scripts often say «forty»: numbers below 100 are spelled out before comparing."""
    units, tens = (_IT_UNITS, _IT_TENS) if lang == "it" else (_EN_UNITS, _EN_TENS)
    if n < 20:
        return units[n]
    d, u = divmod(n, 10)
    if u == 0:
        return tens[d]
    if lang == "it":
        t = tens[d][:-1] if u in (1, 8) else tens[d]
        return t + units[u]
    return f"{tens[d]} {units[u]}"


def normalize(text: str, lang: str = "en") -> str:
    t = unicodedata.normalize("NFKD", text.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    words = re.findall(r"[a-z0-9]+", t)
    return " ".join(number_to_words(int(w), lang) if w.isdigit() and int(w) < 100 else w for w in words)


def similarity(expected: str, heard: str, lang: str = "en") -> float:
    """Letter-level similarity (0-1): a one-letter slip stays high, a skipped sentence does not."""
    return difflib.SequenceMatcher(None, normalize(expected, lang), normalize(heard, lang)).ratio()


def read_transcript(path: Path) -> str | list[tuple[str, str]]:
    """Plain text, Whisper JSON ({"text"} or {"segments": [{"text"}]}), or line pairs [{"expected", "heard"}]."""
    raw = path.read_text(encoding="utf-8")
    if path.suffix != ".json":
        return raw
    j = json.loads(raw)
    if isinstance(j, list):
        return [(x["expected"], x["heard"]) for x in j]
    if "segments" in j:
        return " ".join(s["text"] for s in j["segments"])
    return j["text"]


# --- subtitles -------------------------------------------------------------------------------------------------

def _seconds(t: str) -> float:
    h, m, s = t.replace(",", ".").split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def read_subtitles(path: Path) -> list[tuple[float, float, str]]:
    """Cues from .ass (Dialogue lines) or .srt."""
    text = path.read_text(encoding="utf-8-sig")
    cues = []
    if path.suffix.lower() == ".ass":
        for line in text.splitlines():
            if line.startswith("Dialogue:"):
                c = line.split(",", 9)
                cues.append((_seconds(c[1]), _seconds(c[2]), re.sub(r"\{[^}]*\}", "", c[9])))
    else:
        for m in re.finditer(r"(\d+:\d+:\d+[,.]\d+)\s*-->\s*(\d+:\d+:\d+[,.]\d+)\s*\n(.*?)(?:\n\s*\n|\Z)", text, re.S):
            cues.append((_seconds(m[1]), _seconds(m[2]), m[3].strip()))
    return sorted(cues)


# --- the checks ------------------------------------------------------------------------------------------------

def check(video: Path, *, size: str | None = None, fps: tuple[float, float] = (23.9, 60.1),
          speech_seconds: float | None = None, tail: tuple[float, float] = (0.3, 4.0),
          duration: tuple[float, float] = (1.0, 600.0), script: Path | None = None, transcript: Path | None = None,
          subtitles: Path | None = None, lang: str = "en", min_line_score: float = 0.75,
          min_short_line_score: float = 0.6, min_text_score: float = 0.85) -> list[Result]:
    """Run every check that the given inputs allow. Thresholds are defaults tuned on short narrated clips."""
    res: list[Result] = []
    info = probe(video)
    v, a, dur = info["video"], info["audio"], info["duration"]

    # 1 format
    if not v:
        res.append(Result("format", False, "no video stream"))
    else:
        got = f"{v['width']}x{v['height']}"
        ok = (size is None or got == size) and fps[0] <= info["fps"] <= fps[1]
        res.append(Result("format", ok, f"{got} {v['codec_name']} {info['fps']:.2f} fps" + (f" (wanted {size})" if size and got != size else "")))

    # 2 duration
    if speech_seconds is not None:
        extra = dur - speech_seconds
        res.append(Result("duration", tail[0] <= extra <= tail[1],
                          f"video {dur:.1f} s, speech {speech_seconds:.1f} s, tail {extra:.1f} s (wanted {tail[0]}-{tail[1]})"))
    else:
        res.append(Result("duration", duration[0] <= dur <= duration[1], f"{dur:.1f} s (wanted {duration[0]}-{duration[1]})"))

    # 3 audio
    if not a:
        res.append(Result("audio", False, "no audio stream"))
    else:
        out = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-map", "0:a", "-af", "volumedetect", "-f", "null", "-"])
        mean = float(re.search(r"mean_volume: (-?[\d.]+|-inf)", out).group(1).replace("-inf", "-200"))
        peak = float(re.search(r"max_volume: (-?[\d.]+|-inf)", out).group(1).replace("-inf", "-200"))
        res.append(Result("audio", mean > -45 and peak < -0.1, f"mean {mean} dB, peak {peak} dB (silent below -45, clipping at -0.1)"))

    # 4 black frames
    out = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-vf", "blackdetect=d=0.4:pix_th=0.08", "-an", "-f", "null", "-"])
    black = re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", out)
    res.append(Result("black", not black, "none" if not black else "black at " + ", ".join(f"{float(s):.1f}-{float(e):.1f} s" for s, e in black)))

    # 5 frozen picture (the last 5 s may hold an end card)
    out = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-vf", "freezedetect=n=0.001:d=4", "-an", "-f", "null", "-"])
    frozen = [float(s) for s in re.findall(r"freeze_start: ([\d.]+)", out) if float(s) < dur - 5]
    res.append(Result("frozen", not frozen, "none" if not frozen else "still picture from " + ", ".join(f"{s:.1f} s" for s in frozen)))

    # 6 speech vs script
    if transcript:
        t = read_transcript(transcript)
        if isinstance(t, list):
            bad, look = [], []
            for exp, heard in t:
                s = similarity(exp, heard, lang)
                limit = min_short_line_score if len(normalize(exp, lang).split()) <= 2 else min_line_score
                line = f"«{exp}» heard «{heard}» ({s:.0%})"
                (bad if s < limit else look if s < 0.9 else []).append(line)
            detail = "every line above 90%" if not (bad or look) else "; ".join(bad + [f"listen: {x}" for x in look])
            res.append(Result("speech", not bad, detail, warn=bool(look)))
        elif script:
            s = similarity(script.read_text(encoding="utf-8"), t, lang)
            res.append(Result("speech", s >= min_text_score, f"script vs transcript {s:.0%} (wanted {min_text_score:.0%})"))

    # 7 subtitles
    if subtitles:
        cues = read_subtitles(subtitles)
        outside = [c[2] for c in cues if c[1] > dur + 0.05 or c[0] < 0]
        overlap = [cues[k + 1][2] for k in range(len(cues) - 1) if cues[k + 1][0] < cues[k][1] - 0.05]
        ok = bool(cues) and not outside and not overlap
        detail = f"{len(cues)} cues" + (f", past the end: {outside[:2]}" if outside else "") + (f", overlapping: {overlap[:2]}" if overlap else "")
        res.append(Result("subtitles", ok, detail if cues else "no cues found"))
    return res


def report(video: Path, results: list[Result], folder: Path, frames: int = 6) -> Path:
    """One HTML page with the results and evenly spaced frames, for a human to sign off."""
    import html
    folder.mkdir(parents=True, exist_ok=True)
    dur = probe(video)["duration"]
    shots = []
    for k in range(frames):
        t = dur * (k + 0.5) / frames
        f = folder / f"frame{k}.jpg"
        _run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=270:-1", str(f)])
        shots.append((t, f.name))
    rows = "".join(f"<tr><td>{r.name}</td><td class={'ok' if r.ok else 'ko'}>{'PASS' if r.ok else 'FAIL'}</td><td>{html.escape(r.detail)}</td></tr>" for r in results)
    figs = "".join(f"<figure><img src='{f}'><figcaption>{t:.1f} s</figcaption></figure>" for t, f in shots)
    page = folder / "report.html"
    page.write_text(f"""<!doctype html><meta charset=utf-8><title>{html.escape(video.name)}</title>
<style>body{{font:15px system-ui;margin:24px;max-width:900px}}td{{padding:4px 10px;border-bottom:1px solid #ddd}}
.ok{{color:#1a7f37;font-weight:600}}.ko{{color:#c62828;font-weight:600}}figure{{display:inline-block;margin:6px}}img{{border-radius:6px}}</style>
<h1>{html.escape(video.name)}</h1><p>{'All checks passed' if all(r.ok for r in results) else 'Some checks failed'}</p>
<table>{rows}</table><h2>Frames</h2>{figs}""", encoding="utf-8")
    return page
