import tempfile
import unittest
from pathlib import Path

import run_task as t

SHA = "0123456789abcdef0123456789abcdef01234567"


class PinStack(unittest.TestCase):
    def task(self, dockerfile: str) -> Path:
        task = Path(tempfile.mkdtemp()) / "snae"
        (task / "environment").mkdir(parents=True)
        (task / "environment" / "Dockerfile").write_text(dockerfile)
        return task

    def test_the_copy_gets_the_commit_and_the_task_stays(self):
        task = self.task("FROM x\nARG LIGHTCONE_COMMIT=old\nRUN y\n")
        dest = t.pin_stack(task, Path(tempfile.mkdtemp()) / "copy", SHA)
        self.assertIn(f"ARG LIGHTCONE_COMMIT={SHA}\n", (dest / "environment" / "Dockerfile").read_text())
        self.assertIn("ARG LIGHTCONE_COMMIT=old", (task / "environment" / "Dockerfile").read_text())

    def test_a_dockerfile_without_the_arg_is_refused(self):
        with self.assertRaises(SystemExit):
            t.pin_stack(self.task("FROM x\n"), Path(tempfile.mkdtemp()) / "copy", SHA)

    def test_a_sha_needs_no_lookup(self):
        self.assertEqual(t.resolve_stack(SHA), SHA)


class HookContext(unittest.TestCase):
    def trial(self, files: dict[str, str]) -> Path:
        trial = Path(tempfile.mkdtemp())
        for rel, text in files.items():
            path = trial / "agent" / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        return trial

    def test_the_marker_in_a_session_file_counts(self):
        self.assertTrue(t.hook_context_seen(self.trial({"sessions/a.jsonl": f"x {t.HOOK_MARKER} y"})))

    def test_other_files_and_no_marker_do_not(self):
        self.assertFalse(t.hook_context_seen(self.trial({"notes.txt": t.HOOK_MARKER, "s.jsonl": "x"})))


if __name__ == "__main__":
    unittest.main()
