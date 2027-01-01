"""Tests for the identifier scan of the public-release skill, with the example blocklist."""
import contextlib
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1] / '.claude/skills/public-release'
SPEC = importlib.util.spec_from_file_location('check_identifiers', SKILL / 'scripts/check_identifiers.py')
check = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(check)
EXAMPLE = SKILL / 'private-identifiers.example.txt'


class Scan(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def scan(self, rules=EXAMPLE):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = check.main(['check', str(self.root), str(rules)])
        return code, out.getvalue()

    def test_clean(self):
        (self.root / 'a.md').write_text('example.com, 203.0.113.10, 10.0.0.0/8, aa:bb:cc:dd:ee:ff\n')
        self.assertEqual(self.scan()[0], 0)

    def test_a_hit_names_the_place_and_not_the_value(self):
        for value in ('jdoe', 'node-example-3', '.'.join(['192', '168', '7', '9']), 'example-employer'):
            with self.subTest(value=value):
                (self.root / 'a.py').write_text(f'x = 1\ny = "{value}"\n')
                code, out = self.scan()
                self.assertEqual(code, 1)
                self.assertIn('a.py:2', out)
                self.assertNotIn(value, out)

    def test_a_private_folder_name_is_withheld(self):
        (self.root / 'jdoe-backup').mkdir()
        (self.root / 'jdoe-backup/main.tf').write_text('ok\n')
        code, out = self.scan()
        self.assertEqual((code, 'jdoe' in out), (1, False))

    def test_review_hits_are_not_reported_as_clean(self):
        (self.root / 'a.md').write_text('see #1234\n')
        self.assertEqual(self.scan()[0], 3)

    def test_an_image_must_be_looked_at(self):
        (self.root / 'a.md').write_text('ok\n')
        (self.root / 'a.png').write_bytes(b'\x89PNG\0\0')
        code, out = self.scan()
        self.assertEqual(code, 3)
        self.assertIn('not-text', out)

    def test_nothing_checked_is_an_error(self):
        self.assertEqual(self.scan()[0], 2)
        (self.root / 'a.md').write_text('ok\n')
        self.assertEqual(self.scan(self.root / 'missing.txt')[0], 2)
        for text in ('', '# comment\n', 'warn x y\n', 'block x (\n', 'block x a*\n'):
            with self.subTest(text=text):
                (self.root / 'rules').write_text(text)
                self.assertEqual(self.scan(self.root / 'rules')[0], 2)


if __name__ == '__main__':
    unittest.main()
