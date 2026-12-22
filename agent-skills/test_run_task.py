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


if __name__ == "__main__":
    unittest.main()
