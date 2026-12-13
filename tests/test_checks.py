"""Tests build tiny videos with ffmpeg's test sources, so they need only ffmpeg. Run: python -m unittest -v"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from videopreflight import check, normalize, number_to_words, read_subtitles, report, similarity

TMP = Path(tempfile.mkdtemp(prefix="vpf-"))


def make(name: str, *, seconds: float = 6, black_from: float | None = None, audio: str | None = "tone",
         frozen: bool = False) -> Path:
    """A 108x192 clip: moving test pattern (or a still frame), optional black stretch, tone/silence/no audio."""
    out = TMP / f"{name}.mp4"
    src = "testsrc2=size=108x192:rate=24" if not frozen else "color=c=gray:size=108x192:rate=24"
    vf = f"drawbox=c=black:t=fill:enable='gte(t,{black_from})'" if black_from is not None else "null"
    args = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{src}:duration={seconds}"]
    if audio == "tone":
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=44100:duration={seconds}", "-af", "volume=0.3"]
    elif audio == "silence":
        args += ["-f", "lavfi", "-i", f"anullsrc=r=44100:cl=mono", "-t", str(seconds)]
    args += ["-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p"] + (["-c:a", "aac"] if audio else ["-an"]) + ["-shortest", str(out)]
    subprocess.run(args, check=True)
    return out


def by_name(results):
    return {r.name: r for r in results}


class TextTests(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual(number_to_words(40, "it"), "quaranta")
        self.assertEqual(number_to_words(21, "it"), "ventuno")
        self.assertEqual(number_to_words(38, "it"), "trentotto")
        self.assertEqual(number_to_words(42, "en"), "forty two")

    def test_normalize_and_similarity(self):
        self.assertEqual(normalize("Così: 40!", "it"), "cosi quaranta")
        self.assertEqual(similarity("Anche quaranta.", "anche 40", "it"), 1.0)
        self.assertGreater(similarity("Sbagliata.", "Sbagliato."), 0.85)
        self.assertLess(similarity("The fridge and the washer.", "Hello everybody."), 0.6)

    def test_srt(self):
        p = TMP / "a.srt"
        p.write_text("1\n00:00:00,000 --> 00:00:01,500\nHello\n\n2\n00:00:01,500 --> 00:00:03,000\nworld\n", encoding="utf-8")
        self.assertEqual([c[2] for c in read_subtitles(p)], ["Hello", "world"])


class VideoTests(unittest.TestCase):
    def test_good_clip_passes(self):
        r = check(make("good"), size="108x192")
        self.assertTrue(all(x.ok for x in r), [x for x in r if not x.ok])

    def test_wrong_size(self):
        self.assertFalse(by_name(check(make("size"), size="1080x1920"))["format"].ok)

    def test_black_stretch(self):
        self.assertFalse(by_name(check(make("black", black_from=3)))["black"].ok)

    def test_silence_and_missing_audio(self):
        self.assertFalse(by_name(check(make("silent", audio="silence")))["audio"].ok)
        self.assertFalse(by_name(check(make("mute", audio=None)))["audio"].ok)

    def test_frozen_picture(self):
        self.assertFalse(by_name(check(make("still", seconds=12, frozen=True)))["frozen"].ok)

    def test_duration_against_speech(self):
        v = make("dur", seconds=6)
        self.assertTrue(by_name(check(v, speech_seconds=5))["duration"].ok)
        self.assertFalse(by_name(check(v, speech_seconds=1))["duration"].ok)

    def test_speech_pairs_and_subtitles(self):
        v = make("speech")
        pairs = TMP / "pairs.json"
        pairs.write_text(json.dumps([{"expected": "Hey you.", "heard": "Hey you"},
                                     {"expected": "The fridge, the washer.", "heard": "Hello everybody."}]))
        sp = by_name(check(v, transcript=pairs))["speech"]
        self.assertFalse(sp.ok)
        self.assertIn("fridge", sp.detail)
        subs = TMP / "s.srt"
        subs.write_text("1\n00:00:00,000 --> 00:00:02,000\nA\n\n2\n00:00:01,000 --> 00:00:09,000\nB\n", encoding="utf-8")
        self.assertFalse(by_name(check(v, subtitles=subs))["subtitles"].ok)

    def test_report(self):
        v = make("rep")
        page = report(v, check(v), TMP / "rep")
        self.assertTrue(page.exists())
        self.assertEqual(len(list((TMP / "rep").glob("frame*.jpg"))), 6)


if __name__ == "__main__":
    unittest.main()
