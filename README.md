# videopreflight

Check a rendered video before you publish it. Built for automated pipelines (AI voice-overs, 3D renders,
batch-made Shorts and TikToks) where nobody watches every file before it goes out.

Every check prints **PASS** or **FAIL** with the reason, and the exit code is non-zero if anything fails, so it can
gate a script or a CI job. It needs only `ffmpeg` and `ffprobe` on your PATH: no network, no models, no Python
dependencies.

```
$ videopreflight clip.mp4 --size 1080x1920 --speech-seconds 36.6 --transcript lines.json --subtitles clip.ass
PASS  format     1080x1920 h264 24.00 fps
PASS  duration   video 39.7 s, speech 36.6 s, tail 3.1 s (wanted 0.3-4.0)
PASS  audio      mean -21.9 dB, peak -5.3 dB (silent below -45, clipping at -0.1)
PASS  black      none
PASS  frozen     none
FAIL  speech     «The fridge, the washer.» heard «The fridge al washer» (72%)
PASS  subtitles  212 cues
```

## What it checks

| check | fails when |
|---|---|
| format | size differs from `--size`, or frame rate outside 24-60 fps |
| duration | the video does not end 0.3-4 s after the voice track (`--speech-seconds`), or is outside 1-600 s |
| audio | no audio stream, average below -45 dB (silent), or peak at 0 dB (clipping) |
| black | a black stretch longer than 0.4 s (`blackdetect`) |
| frozen | the picture stays still for more than 4 s, except in the last 5 s (end cards) |
| speech | the transcript differs from your script: per line below 75% (60% for one- or two-word lines), or the whole text below 85% |
| subtitles | cues past the end of the video, or overlapping cues (`.ass` or `.srt`) |

Speech is compared letter by letter after lowercasing, removing accents and punctuation, and spelling out numbers
below 100 (`--lang en` or `--lang it`), so «40» matches «forty». Lines between 75% and 90% pass but are flagged
«listen», because transcribers often mishear short words that were spoken correctly.

## Install

```
pip install git+https://github.com/TheNuclearNadal/videopreflight
```

or just copy the `videopreflight` folder: it is plain Python 3.10+.

## Transcripts

videopreflight does not transcribe. Bring a transcript from any tool:

- plain text (`.txt`), compared with `--script` as a whole;
- Whisper JSON (`{"text": ...}` or `{"segments": [{"text": ...}]}`), compared with `--script` as a whole;
- line pairs (`[{"expected": "...", "heard": "..."}]`), compared line by line, which tells you exactly what to fix.

## Report

`--report out/` writes `out/report.html` with the results and six evenly spaced frames, for a quick human sign-off.

## Use from Python

```python
from pathlib import Path
from videopreflight import check

results = check(Path("clip.mp4"), size="1080x1920", speech_seconds=36.6)
if not all(r.ok for r in results):
    raise SystemExit([r for r in results if not r.ok])
```

## Tests

```
python -m unittest -v
```

The tests build tiny clips with ffmpeg's test sources (moving pattern, black stretch, silence, still frame), so
they need only ffmpeg.

## License

MIT
