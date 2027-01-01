"""Offline test. Run python tools/test_excerpts.py from the repository root."""
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import unittest

from pydantic import ValidationError
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio import excerpts as clips, smart


class Excerpts(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name)
        self.video = self.out / "video_en.mp4"
        self.video.touch()
        self.durs = [1.25, 2.75]
        self.p = {"timings": {"en": self.durs}, "script": {"scenes": [{"narration": "New script"}]}}
        self.track = self.out / "subs_en.srt"
        self.track.write_text(smart.make_srt(["Old recording.", "", "What did the caravan carry?",
                                              "A story from the mountains."], [1.25, .5, 1, 1.25]), "utf8")
        self.film = clips.timeline(self.p, self.out, "en")
        self.span = clips.Span(first=1, last=1)

    def req(self, **kw):
        return clips.Export(source=self.film["source"], spans=[self.span], **kw)

    def test_cues_survive_new_script_and_preserve_card_pause(self):
        self.assertTrue(self.film["legacy"])
        self.assertEqual(self.film["rows"][0]["text"], "Old recording.")
        srt = clips.subtitles(self.film["rows"][1:])
        self.assertIn("00:00:00,500 --> 00:00:01,150", srt)
        self.assertNotIn("New script", srt)
        self.assertNotIn("Old recording", srt)
        self.assertIn("mountains", srt)

    def test_invalid_spans_stale_sources_and_input(self):
        for first, last in [(0, 2), (1, 0)]:
            req = self.req()
            req.spans = [clips.Span(first=first, last=last)]
            with self.assertRaises(ValueError):
                clips.validate(req, self.film)
        req = self.req()
        req.spans *= 2
        with self.assertRaises(ValueError):
            clips.validate(req, self.film)
        for kw in ({"focus": -1}, {"focus": 101}, {"ratio": "4:5"}, {"layout": "unknown"}):
            with self.assertRaises(ValidationError):
                self.req(**kw)
        with self.assertRaises(ValidationError):
            clips.Export(source=self.film["source"], spans=[self.span] * 4)
        self.video.write_bytes(b"new film")
        with self.assertRaises(ValueError):
            clips.validate(self.req(), clips.timeline(self.p, self.out, "en"))
        self.p["film_meta"] = {"en": {"burned": False, "source": self.film["source"]}}
        with self.assertRaises(ValueError):
            clips.timeline(self.p, self.out, "en")
        with self.assertRaises(ValueError):
            clips.discard(self.out, "../video_en")
        self.assertTrue(self.video.exists())

    def test_limits_missing_and_burned_subtitles(self):
        for film in ({**self.film, "burned": True}, {**self.film, "has_text": False}):
            with self.assertRaises(ValueError):
                clips.validate(self.req(), film)
            clips.validate(self.req(captions="off"), film)
        self.track.unlink()
        self.assertFalse(clips.timeline(self.p, self.out, "en")["has_text"])
        self.film["rows"][1]["end"] = 200
        with self.assertRaises(ValueError):
            clips.validate(self.req(), self.film)

    def test_ffmpeg_outputs(self):
        sp.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24",
                "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "4", "-c:a", "aac",
                "-c:v", "libx264", "-threads", "2", str(self.video)], check=True)
        original = self.video.read_bytes()
        self.film = clips.timeline(self.p, self.out, "en")
        for ratio, layout, captions in (("9:16", "fit", "gold"), ("9:16", "crop", "white"),
                                        ("1:1", "fit", "off"), ("16:9", "crop", "white")):
            req = self.req(ratio=ratio, layout=layout, focus=15, captions=captions)
            clips.validate(req, self.film)
            item = clips.render(self.out, "en", self.film, req, self.span, self.durs)
            self.assertTrue((self.out / item["file"]).exists())
            self.assertIn("caravan", (self.out / item["srt"]).read_text("utf8"))
            self.assertEqual(item["seconds"], 2.75)
            self.assertEqual(original, self.video.read_bytes())
            clips.discard(self.out, item["id"])
        self.assertEqual(sorted(self.out.iterdir()), [self.track, self.video])


if __name__ == "__main__":
    unittest.main()

