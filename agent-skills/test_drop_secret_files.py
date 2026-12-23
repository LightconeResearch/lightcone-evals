import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import drop_secret_files as d

KEY = "sk-proj-" + "Zq7" * 30  # a made-up key, never a real one
ENV = {"OPENAI_API_KEY": KEY}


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
        self.assertEqual(d.drop_secret_files(self.root, ENV), ([("trial/agent/trajectory.json", ["OPENAI_API_KEY"])], []))
        self.assertFalse(leak.exists())
        self.assertTrue(clean.exists())

    def test_unset_or_empty_variables_match_nothing(self):
        self.write("trial/result.json", "anything at all")
        self.assertEqual(d.drop_secret_files(self.root, {"OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "  "}), ([], []))

    def test_a_key_in_a_path_removes_the_file(self):
        (self.root / "trial" / KEY).mkdir()
        self.write(f"trial/{KEY}/clean.txt", "clean")
        self.assertEqual(d.drop_secret_files(self.root, ENV), ([(f"trial/{KEY}/clean.txt", ["OPENAI_API_KEY"])], []))

    def test_links_and_fifos_are_removed_unread(self):
        outside = Path(tempfile.mkdtemp())
        (outside / "file.txt").write_text("clean, but outside the job folder")
        (self.root / "trial" / "file-link").symlink_to(outside / "file.txt")
        (self.root / "trial" / "dir-link").symlink_to(outside, target_is_directory=True)
        os.mkfifo(self.root / "trial" / "pipe")  # a read would block
        found, other = d.drop_secret_files(self.root, ENV)
        self.assertEqual((found, other), ([], ["trial/dir-link", "trial/file-link", "trial/pipe"]))
        self.assertEqual(sorted(p.name for p in (self.root / "trial").iterdir()), ["agent"])
        self.assertTrue((outside / "file.txt").exists())

    def test_an_unreadable_or_vanished_file_does_not_stop_the_scan(self):
        self.write("trial/a-unreadable.txt", "x")
        self.write("trial/b-vanished.txt", "x")
        leak = self.write("trial/c-leak.txt", KEY)
        read, lstat = Path.read_bytes, Path.lstat

        def fake_read(path):
            if path.name == "a-unreadable.txt":
                raise PermissionError(path)
            return read(path)

        def fake_lstat(path):
            if path.name == "b-vanished.txt":
                raise FileNotFoundError(path)
            return lstat(path)

        with mock.patch.object(Path, "read_bytes", fake_read), mock.patch.object(Path, "lstat", fake_lstat):
            found, other = d.drop_secret_files(self.root, ENV)
        self.assertEqual(found, [("trial/c-leak.txt", ["OPENAI_API_KEY"])])
        self.assertEqual(other, ["trial/a-unreadable.txt"])
        self.assertFalse(leak.exists())

    def test_a_folder_that_cannot_be_listed_stops_the_scan(self):
        (self.root / "trial" / "locked").mkdir()
        scandir = os.scandir

        def fake_scandir(path):
            if Path(path).name == "locked":
                raise PermissionError(path)
            return scandir(path)

        with mock.patch("os.scandir", fake_scandir), self.assertRaises(PermissionError):
            d.drop_secret_files(self.root, ENV)

    def run_main(self, folder):
        out = io.StringIO()
        output = Path(tempfile.mkdtemp()) / "out"
        with mock.patch.dict(os.environ, {**ENV, "GITHUB_OUTPUT": str(output)}), mock.patch("sys.argv", ["x", str(folder)]), redirect_stdout(out):
            status = d.main()
        return status, out.getvalue(), output.read_text()

    def test_main_names_the_file_and_variable_never_the_value(self):
        self.write("trial/agent/log.txt", f"key {KEY}\n")
        status, out, output = self.run_main(self.root)
        self.assertEqual((status, output), (0, "found=true\n"))
        self.assertIn("::error::trial/agent/log.txt held the value of OPENAI_API_KEY", out)
        self.assertNotIn(KEY, out)

    def test_main_on_a_clean_or_missing_folder(self):
        self.assertEqual(self.run_main(self.root), (0, "", "found=false\n"))
        self.assertEqual(self.run_main(self.root / "none"), (0, "", "found=false\n"))

    def test_command_text_cannot_end_the_line(self):
        self.assertEqual(d.command_text("a\nb\r%"), "a%0Ab%0D%25")


if __name__ == "__main__":
    unittest.main()
