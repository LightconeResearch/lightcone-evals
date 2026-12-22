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

    def test_a_link_to_a_file_is_removed_unread(self):
        target = Path(tempfile.mkdtemp()) / "outside.txt"
        target.write_text("clean, but outside the job folder")
        (self.root / "trial" / "link.txt").symlink_to(target)
        self.assertEqual(d.drop_secret_files(self.root, {"OPENAI_API_KEY": KEY}), [])
        self.assertFalse((self.root / "trial" / "link.txt").is_symlink())
        self.assertTrue(target.exists())

    def test_a_key_in_a_path_removes_the_file(self):
        (self.root / "trial" / KEY).mkdir()
        self.write(f"trial/{KEY}/clean.txt", "clean")
        removed = d.drop_secret_files(self.root, {"OPENAI_API_KEY": KEY})
        self.assertEqual(removed, [(f"trial/{KEY}/clean.txt", ["OPENAI_API_KEY"])])

    def test_a_fifo_is_removed_unread(self):
        fifo = self.root / "trial" / "pipe"
        os.mkfifo(fifo)
        self.assertEqual(d.drop_secret_files(self.root, {"OPENAI_API_KEY": KEY}), [])  # returns, no block
        self.assertFalse(fifo.exists())

    def test_a_link_to_a_folder_is_removed_unfollowed(self):
        outside = Path(tempfile.mkdtemp())
        (outside / "secret.txt").write_text(KEY)
        (self.root / "trial" / "out").symlink_to(outside, target_is_directory=True)
        self.assertEqual(d.drop_secret_files(self.root, {"OPENAI_API_KEY": KEY}), [])
        self.assertFalse((self.root / "trial" / "out").exists())
        self.assertTrue((outside / "secret.txt").exists())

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
