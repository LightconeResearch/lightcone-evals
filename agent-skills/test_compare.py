import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import compare as c


def results(folder: Path, name: str, tests: list[tuple[str, bool, int | None]], hooks="on"):
    data = {"harness": "claude", "model": "m", "hooks": hooks,
            "tests": [{"label": label, "runs": [{"passed": passed, "steps": steps, "cost_usd": 0.5}]}
                      for label, passed, steps in tests]}
    (folder / name).mkdir(parents=True)
    (folder / name / "results.json").write_text(json.dumps(data))


class Compare(unittest.TestCase):
    def setUp(self):
        self.now, self.before = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())

    def test_warns_on_a_new_failure_and_on_clearly_more_steps(self):
        results(self.before, "small", [("a/x", True, 10), ("a/y", True, 10), ("a/z", True, 10)])
        results(self.now, "small", [("a/x", False, 10), ("a/y", True, 13), ("a/z", True, 12)])
        warnings = c.compare(c.load(self.now), c.load(self.before))
        self.assertEqual(warnings, ["claude/hooks-on/a/x: passed in the last run, fails now",
                                    "claude/hooks-on/a/y: agent steps went up from 10 to 13"])

    def test_small_step_counts_need_a_rise_of_three(self):
        results(self.before, "small", [("a/x", True, 2)])
        results(self.now, "small", [("a/x", True, 4)])
        self.assertEqual(c.compare(c.load(self.now), c.load(self.before)), [])

    def test_hooks_on_and_off_are_different_tests(self):
        results(self.before, "on", [("a/x", True, 10)])
        results(self.now, "off", [("a/x", False, 40)], hooks="off")
        self.assertEqual(c.compare(c.load(self.now), c.load(self.before)), [])

    def test_a_missing_previous_run_compares_nothing(self):
        results(self.now, "small", [("a/x", True, 10)])
        self.assertEqual(c.compare(c.load(self.now), c.load(self.before / "none")), [])

    def test_a_new_failure_with_more_steps_gives_one_warning(self):
        results(self.before, "small", [("a/x", True, 10)])
        results(self.now, "small", [("a/x", False, 40)])
        self.assertEqual(c.compare(c.load(self.now), c.load(self.before)),
                         ["claude/hooks-on/a/x: passed in the last run, fails now"])

    def test_uploaded_jobs_are_read_from_the_hub_job_list(self):
        self.assertEqual(c.uploaded_jobs(self.now), set())
        (self.now / "results-hub").mkdir()
        (self.now / "results-hub" / "uploaded.json").write_text('["job-1", "job-2"]')
        self.assertEqual(c.uploaded_jobs(self.now), {"job-1", "job-2"})

    def test_legs_with_no_tests_are_reported_not_failed(self):
        results(self.now, "small", [])
        with mock.patch.object(sys, "argv", ["compare.py", "--current", str(self.now)]), \
                mock.patch.dict(os.environ, {"GITHUB_STEP_SUMMARY": ""}), \
                mock.patch("builtins.print") as printed:
            c.main()
        text = printed.call_args.args[0]
        self.assertIn("### All tests", text)
        self.assertNotIn("**FAIL**", text)

    def test_a_run_with_no_results_fails(self):
        with mock.patch.object(sys, "argv", ["compare.py", "--current", str(self.now)]):
            with self.assertRaises(SystemExit) as stop:
                c.main()
        self.assertIn("no results.json", str(stop.exception.code))


if __name__ == "__main__":
    unittest.main()
