import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import drop_secret_files as d

KEY = "sk-proj-" + "Zq7" * 30  # a made-up key, never a real one


class DropSecretFiles(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        (self.root / "trial" / "agent").mkdir(parents=True)

    def write(self, rel, text):
        path = self.root / rel
        path.write_text(text)
        return path

    def test_removes_only_files_that_hold_a_key(self):
        leak = self.write("trial/agent/trajectory.json", f'{{"output": "OPENAI_API_KEY={KEY}"}}')
        clean = self.write("trial/result.json", '{"reward": 1}')
        removed = d.drop_secret_files(self.root, {"OPENAI_API_KEY": KEY})
        self.assertEqual(removed, [("trial/agent/trajectory.json", ["OPENAI_API_KEY"])])
        self.assertFalse(leak.exists())
        self.assertTrue(clean.exists())

    def test_unset_or_empty_variables_match_nothing(self):
        self.write("trial/result.json", "anything at all")
        self.assertEqual(d.drop_secret_files(self.root, {"OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "  "}), [])

    def test_a_link_is_read_through_and_only_the_link_goes(self):
        target = Path(tempfile.mkdtemp()) / "outside.txt"
        target.write_text(KEY)
        (self.root / "trial" / "link.txt").symlink_to(target)
        removed = d.drop_secret_files(self.root, {"OPENAI_API_KEY": KEY})
        self.assertEqual(removed, [("trial/link.txt", ["OPENAI_API_KEY"])])
        self.assertTrue(target.exists())

    def test_main_names_the_file_and_variable_never_the_value_and_fails(self):
        self.write("trial/agent/log.txt", f"key {KEY}\n")
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": KEY}), mock.patch("sys.argv", ["x", str(self.root)]), redirect_stdout(out):
            status = d.main()
        self.assertEqual(status, 1)
        self.assertIn("trial/agent/log.txt", out.getvalue())
        self.assertIn("OPENAI_API_KEY", out.getvalue())
        self.assertNotIn(KEY, out.getvalue())

    def test_main_passes_on_a_missing_folder(self):
        with mock.patch("sys.argv", ["x", str(self.root / "none")]):
            self.assertEqual(d.main(), 0)


if __name__ == "__main__":
    unittest.main()
