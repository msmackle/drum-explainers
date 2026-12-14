"""Use generated audio and real codecs, with no network or account required."""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pypdfium2
from scipy.io import wavfile

from drum_explainers import analysis, cli, lesson, media, score


def recording(path):
    """A kick, two close snare strokes, two descending toms and another snare."""
    rate = 44100
    signal = np.zeros(rate * 2)
    rng = np.random.default_rng(42)
    t = np.arange(round(.115*rate))/rate
    for when, freq in [(.05, 62), (.55, 211), (.633, 211), (.72, 168), (1.05, 114), (1.55, 211)]:
        stroke = np.sin(2*np.pi*freq*t)
        if freq == 211:
            stroke += .10*rng.normal(size=len(t))
        n = round(when*rate)
        signal[n:n+len(t)] += np.exp(-33*t)*stroke
    wavfile.write(path, rate, (np.column_stack([signal, signal])*16000).astype(np.int16))


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.track = self.root / "my take.wav"
        self.out = self.root / "result"
        recording(self.track)

    def run_cli(self, *args, expect=0):
        log = io.StringIO()
        with contextlib.redirect_stderr(log), contextlib.redirect_stdout(log):
            result = cli.main([str(self.track), "--out", str(self.out), *map(str, args)])
        self.assertEqual(result, expect, log.getvalue())
        return log.getvalue()

    def test_close_strokes_and_toms(self):
        hits, beats = analysis.analyze(self.track, 2, bpm=120, sensitivity=.9)
        self.assertEqual(beats, [0., .5, 1., 1.5])
        shells = [h for h in hits if h["voice"] in lesson.SHELLS]
        self.assertEqual([h["voice"] for h in shells], ["snare", "snare", "rack", "floor", "snare"])
        self.assertLess(abs(shells[1]["time"] - .633), .02)
        self.assertEqual(hits[0]["voice"], "kick")
        lesson.sticking(hits, lesson.DEFAULT_KIT)
        bars = score.prepare(dict(hits=hits, bars=[beats+[2.]]))
        self.assertEqual([h for col in bars[0]["columns"] for h in col["hits"]], hits)

    def test_silence_short_clip_and_pickup(self):
        wavfile.write(self.track, 44100, np.zeros((11025, 2), dtype=np.int16))
        hits, beats = analysis.analyze(self.track, .25)
        self.assertEqual(hits, [])
        self.assertEqual(beats, [0.])
        self.assertEqual(lesson.measures([.2, .7, 1.2, 1.7, 2.2], 2.7, [3, 2]),
                         [[0., .2], [.2, .7, 1.2, 1.7], [1.7, 2.2, 2.7]])

    def test_anticipated_downbeat_enters_new_bar_without_changing_click(self):
        plan = dict(bars=[[0., .5, 1.], [1., 1.5, 2.]],
                    hits=[{"time": .88}, {"time": .985}, {"time": 1.49}])
        bars = score.prepare(plan)
        self.assertEqual(bars[0]["beats"][-1], .985)
        self.assertEqual(bars[1]["beats"], [.985, 1.49, 2.])
        self.assertEqual(bars[1]["grid"], [1., 1.5, 2.])
        self.assertEqual(bars[1]["columns"][0]["hits"], [plan["hits"][1]])

    def test_tuplet_and_unisons(self):
        notes = [{"time": t} for t in (0, .004, 1/6, 2/6)]
        grid, groups = score.quantize(notes, 0, .5)
        self.assertEqual(grid, 3)
        self.assertEqual(len(groups[0]), 2)
        dense = [{"time": t/24} for t in range(12)]
        _, groups = score.quantize(dense, 0, .5)
        self.assertEqual(sum(map(len, groups.values())), 12)

    @patch("drum_explainers.media.subprocess.run")
    def test_youtube_single_download(self, download):
        url = "https://www.youtube.com/watch?v=example&list=test"
        info = json.dumps({"filepath": self.track.name, "title": "Test"})
        download.return_value = subprocess.CompletedProcess([], 101, info)
        self.assertEqual(media.youtube(url, self.root), (self.track, "Test"))
        command = download.call_args.args[0]
        self.assertEqual(command[-2:], ["--", url])
        self.assertIn("--no-playlist", command)
        with self.assertRaises(ValueError):
            media.youtube("https://youtube.com.example.org/watch", self.root)
        download.assert_called_once()
        download.return_value = subprocess.CompletedProcess([], 1, "")
        with self.assertRaisesRegex(ValueError, "local copy"):
            media.youtube(url, self.root)

    def test_errors_and_edited_timing(self):
        for flag in ["--bpm", "--duration", "--sensitivity", "--offset"]:
            self.run_cli("--ai", "off", flag, "nan", expect=1)
        self.run_cli("--ai", "off", "--analyze-only", "--bpm", "120")
        path = self.out / "lesson.json"
        original = path.read_bytes()
        self.assertIn("already exists", self.run_cli("--ai", "off", expect=1))
        self.assertEqual(original, path.read_bytes())
        edited = json.loads(original)
        edited["hits"].reverse()
        path.write_text(json.dumps(edited))
        self.assertIn("unsorted", self.run_cli("--force", "--lesson", path, expect=1))
        self.assertFalse((self.out / "lesson.mp4").exists())

    def test_render_reviewed_excerpt(self):
        self.run_cli("--ai", "off", "--start", ".4", "--duration", "1.5",
                     "--bpm", "120", "--drum-stem", self.track, "--analyze-only")
        path = self.out / "lesson.json"
        plan = json.loads(path.read_bytes())
        plan["title"] = "Jazz </script> & drums"
        plan["hits"][0].update(voice="floor", limb="R", review=False)
        path.write_text(json.dumps(plan))
        with patch("drum_explainers.coach.coach") as ai, patch("drum_explainers.analysis.analyze") as dsp:
            self.run_cli("--force", "--lesson", path, "--fps", "24", "--height", "720")
            ai.assert_not_called()
            dsp.assert_not_called()
        self.assertEqual(json.loads(path.read_bytes()), plan)
        self.assertEqual({p.name for p in self.out.iterdir()},
                         {"lesson.json", "score.pdf", "player.html", "lesson.mp4"})
        page = (self.out / "player.html").read_text(encoding="utf-8")
        self.assertIn("data:audio/mpeg;base64,", page)
        self.assertNotIn(plan["title"], page)
        embedded = json.loads(page.split('type="application/json">')[1].split("</script>")[0])
        self.assertEqual(embedded["hits"], plan["hits"])
        self.assertEqual(len(embedded["score"]), len(plan["bars"])+1)
        self.assertEqual(embedded["title"], plan["title"])
        with pypdfium2.PdfDocument(self.out / "score.pdf") as pdf:
            self.assertEqual(len(pdf), 1)
            self.assertIn("BAR 001", pdf[0].get_textpage().get_text_bounded())
        video = self.out / "lesson.mp4"
        info = json.loads(subprocess.check_output([
            "ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_chapters", video]))
        streams = {s["codec_type"]: s for s in info["streams"]}
        self.assertEqual(streams["video"]["height"], 720)
        self.assertEqual(streams["video"]["codec_name"], "h264")
        self.assertEqual(streams["audio"]["codec_name"], "aac")
        for key in ("video", "audio"):
            self.assertAlmostEqual(float(streams[key]["duration"]), 1.5, delta=.045)
        self.assertEqual(len(info["chapters"]), 1)
        subprocess.run(["ffmpeg", "-xerror", "-v", "error", "-i", video, "-f", "null", "-"],
                       check=True)


if __name__ == "__main__":
    unittest.main()
