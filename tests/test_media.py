from __future__ import annotations

import json
import shutil
import subprocess as sp
import sys
import tempfile
from pathlib import Path
from unittest import TestCase, skipUnless

from hybrid import Client
from hybrid.base import RUNTIME, binary
from hybrid.media import probe
from hybrid.store import Store


def fixture(directory):
    path = Path(directory) / "reference sample.mp4"
    sp.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=320x180:rate=24:duration=3",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            path,
        ],
        check=True,
    )
    return str(path)


@skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "needs ffmpeg")
class Media(TestCase):
    @classmethod
    def setUpClass(cls):
        RUNTIME.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=RUNTIME)
        cls.addClassCleanup(tmp.cleanup)
        cls.src = fixture(tmp.name)
        cls.client = Client(store=Store(Path(tmp.name) / "data"))

    def test_frame_rounding_and_caching(self):
        c = self.client
        params = {"at": "0.70,1.25", "width": 300, "profile": "sample", "provider": "ffmpeg"}
        result = c.execute("frames", self.src, **params)
        self.assertTrue(result["ok"], result)
        a, b = result["data"]["frames"]
        self.assertAlmostEqual(a["actual_time"], 17 / 24, places=4)
        self.assertEqual(a["time"], 0.7)
        self.assertEqual(b["time"], 1.25)
        self.assertEqual(Path(a["path"]).read_bytes()[:2], b"\xff\xd8")
        again = c.execute("frames", self.src, **params)
        self.assertTrue(again["cached"])
        self.assertFalse(c.execute("frames", self.src, **(params | {"profile": "another"}))["cached"])
        self.assertTrue(c.store.list("sample"))
        self.assertFalse(c.store.list("nonexistent"))
        Path(a["path"]).unlink()
        self.assertFalse(c.execute("frames", self.src, **params)["cached"])

    @skipUnless(binary("reader").is_file(), "optional reader")
    def test_two_real_implementations(self):
        for provider in ("ffmpeg", "reader"):
            x = self.client.execute("frames", self.src, provider=provider, at=["1.75", "0.7"], width=320)
            self.assertTrue(x["ok"], x)
            self.assertEqual(x["provider"], provider)
            frames = x["data"]["frames"]
            self.assertEqual([v["time"] for v in frames], [1.75, 0.7])
            self.assertAlmostEqual(frames[1]["actual_time"], 17 / 24, places=3)
            y = self.client.execute("clip", self.src, start="0.5", end="2", provider=provider)
            self.assertTrue(y["ok"], y)
            self.assertLess(abs(probe(y["data"]["path"])["duration"] - 1.5), 0.08)

    def test_eviction_owns_only_recorded_files(self):
        with tempfile.TemporaryDirectory(dir=RUNTIME) as tmp:
            store = Store(tmp)
            c = Client(store=store)
            a = c.execute("frames", self.src, at=["0.25"], provider="ffmpeg")
            old = Path(a["data"]["frames"][0]["path"])
            unrelated = old.with_name("untouched.txt")
            unrelated.write_text("preserve", encoding="utf-8")
            b = c.execute("frames", self.src, at=["0.25"], provider="ffmpeg", refresh=True)
            self.assertTrue(b["ok"])
            self.assertFalse(old.exists())
            self.assertTrue(unrelated.exists())
            self.assertTrue(Path(b["data"]["frames"][0]["path"]).exists())
            self.assertEqual(len(store.list("default")), 1)

    def test_invalid_ranges(self):
        for op, opts in [("frames", {"at": "50"}), ("clip", {"start": "2", "end": "4"})]:
            self.assertEqual(self.client.execute(op, self.src, **opts)["error"]["code"], "invalid_input")

    def test_storyboard(self):
        r = self.client.execute("storyboard", self.src, interval="1")
        self.assertTrue(r["ok"], r)
        self.assertEqual([x["time"] for x in r["data"]["frames"]], [0, 1, 2])
        self.assertFalse(r["coverage"]["complete"])

    def test_no_implicit_asr(self):
        x = self.client.execute("subtitles", self.src)
        self.assertEqual(x["error"]["code"], "no_subtitles")

    def test_real_subtitles(self):
        p = Path(self.src)
        s = p.with_suffix(".srt")
        s.write_text("1\n00:00:00,100 --> 00:00:00,800\nTest caption\n", encoding="utf8")
        movie = p.with_suffix(".mkv")
        sp.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                p,
                "-i",
                s,
                "-map",
                "0:v",
                "-map",
                "1:0",
                "-c",
                "copy",
                movie,
            ],
            check=True,
        )
        result = self.client.execute("subtitles", str(movie))
        self.assertTrue(result["ok"], result)
        self.assertIn("Test caption", result["data"]["text"])

    def test_cli_json(self):
        p = sp.run([sys.executable, "-I", "-B", "-m", "hybrid", "info", self.src], capture_output=True)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(json.loads(p.stdout)["data"]["width"], 320)
        bad = sp.run(
            [sys.executable, "-I", "-B", "-m", "hybrid", "unknown", "sensitive-value"],
            capture_output=True,
        )
        self.assertNotEqual(bad.returncode, 0)
        self.assertNotIn("sensitive-value", str(bad.stdout))
