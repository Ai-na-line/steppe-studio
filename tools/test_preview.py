"""Run python tools/test_preview.py from the repository root."""
import unittest
if __package__:
    from .check_preview import check
else:
    from check_preview import check


class Preview(unittest.TestCase):
    def setUp(self):
        self.responses = {
            "/healthz": (200, b'{"ok":true,"version":"test"}'),
            "/": (401, b""), "/api/projects": (401, b""),
            "/m/": (200, b"/m/excerpts.js"), "/m/app.js": (200, b"STAGES"),
            "/m/excerpts.js": (200, b"Excerpts"), "/m/app.css": (200, b":root"),
        }

    def run_check(self):
        return check(8090, lambda port, path: self.responses[path])

    def test_normal(self):
        self.assertEqual(self.run_check(), "test")

    def test_public_data(self):
        self.responses["/api/projects"] = (200, b"[]")
        with self.assertRaises(ValueError):
            self.run_check()

    def test_missing_editor(self):
        self.responses["/m/excerpts.js"] = (200, b"<html>fallback</html>")
        with self.assertRaises(ValueError):
            self.run_check()

    def test_redirect(self):
        self.responses["/"] = (302, b"")
        with self.assertRaises(ValueError):
            self.run_check()

    def test_invalid_health(self):
        self.responses["/healthz"] = (200, b"[]")
        with self.assertRaises(ValueError):
            self.run_check()


if __name__ == "__main__":
    unittest.main()
