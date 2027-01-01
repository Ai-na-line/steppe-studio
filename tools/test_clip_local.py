"""Local CLI integration checks using synthetic video and tones."""
import subprocess
import tempfile
import unittest
from pathlib import Path

if __package__:
    from .clip_local import export
else:
    from clip_local import export


class LocalClip(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.dest = self.folder / "output"
        self.source = self.folder / "test video.mp4"

    def render(self, start=0, seconds=1):
        return export(self.source, self.dest, start, seconds, ["9:16"], "fit", 50)

    def test_nonzero_start_and_source_preserved(self):
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "testsrc2=size=320x180:rate=24", "-f", "lavfi", "-i",
                        "sine=frequency=440", "-t", "2", "-c:v", "libx264", "-c:a", "aac",
                        str(self.source)], check=True)
        before = self.source.read_bytes()
        with self.assertRaises(ValueError):
            self.render(start=1.5)
        self.assertFalse(self.dest.exists())
        result = self.render(start=0.5)["9x16.mp4"]
        self.assertAlmostEqual(float(result["format"]["duration"]), 1, delta=.1)
        self.assertEqual(self.source.read_bytes(), before)
        self.assertTrue((self.dest / "report.json").is_file())

    def test_existing_folder(self):
        self.dest.mkdir()
        marker = self.dest / "keep.txt"
        marker.write_text("keep")
        with self.assertRaisesRegex(ValueError, "never replaced"):
            self.render()
        self.assertEqual(marker.read_text(), "keep")

    def test_invalid_selection(self):
        for start, seconds in [(-1, 1), (0, 0), (0, 181), (float("nan"), 1)]:
            with self.subTest(start=start, seconds=seconds), self.assertRaises(ValueError):
                self.render(start, seconds)
        self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
