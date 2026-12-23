import tempfile
import unittest
from pathlib import Path

import pr_comment as p
from test_compare import results


class PrComment(unittest.TestCase):
    def setUp(self):
        self.now = Path(tempfile.mkdtemp())

    def matrix(self, skipped=()):
        return p.cells(p.load(self.now), list(skipped))

    def test_each_cell_is_pass_fail_or_skipped(self):
        results(self.now, "small", [("astra/a", True, 3), ("astra/b", False, 4)])
        matrix = self.matrix([("big/snae-build", "claude")])
        self.assertEqual(matrix, {
            "astra/a": {"claude": p.PASS},
            "astra/b": {"claude": p.FAIL},
            "big/snae-build": {"claude": p.SKIPPED},
        })

    def test_a_result_wins_over_skipped(self):
        results(self.now, "big", [("big/snae-build", True, 10)])
        self.assertEqual(self.matrix([("big/snae-build", "claude")]), {"big/snae-build": {"claude": p.PASS}})

    def test_body_opens_with_the_marker_and_links_the_run(self):
        results(self.now, "small", [("astra/a", True, 3)])
        text = p.body(self.matrix(), "0123456789abcdef", "https://example.test/run/1", {"small": "success", "big": "skipped"})
        self.assertTrue(text.startswith(p.MARKER))
        self.assertIn("## ✅ Harbor checks", text)
        self.assertIn("Tested commit `0123456`", text)
        self.assertIn("[Actions run](https://example.test/run/1)", text)
        self.assertIn("| astra/a | ✅ pass |", text)

    def test_a_failed_test_or_job_marks_the_heading(self):
        results(self.now, "small", [("astra/a", False, 3)])
        self.assertIn("## ❌", p.body(self.matrix(), "abc", "u", {"small": "failure", "big": "skipped"}))
        self.assertIn("## ❌", p.body({}, "abc", "u", {"small": "failure", "big": "skipped"}))

    def test_a_harness_without_the_test_shows_a_dash(self):
        results(self.now, "small", [("astra/a", True, 3)])
        matrix = self.matrix([("big/snae-build", "codex")])
        self.assertIn("| astra/a | ✅ pass | – |", p.body(matrix, "abc", "u", {}))

    def test_a_cell_links_to_harbor_only_when_the_job_was_uploaded(self):
        tests = {"k": {"label": "astra/a", "harness": "claude", "passed": True, "harbor_job": "job-1"}}
        matrix = p.cells(tests, [])
        self.assertIn("| [✅ pass](https://hub.harborframework.com/jobs/job-1) |",
                      p.body(matrix, "abc", "u", {}, p.hub_links(tests, {"job-1"})))
        self.assertIn("| astra/a | ✅ pass |", p.body(matrix, "abc", "u", {}, p.hub_links(tests, set())))

    def test_names_from_spec_files_are_escaped(self):
        self.assertEqual(p.escape("a|b <img> `x` @team\nnext"),
                         "a&#124;b &lt;img&gt; &#96;x&#96; &#64;team next")

    def test_no_results_says_so(self):
        self.assertIn("No test wrote a result", p.body({}, "abc", "u", {"small": "failure"}))


if __name__ == "__main__":
    unittest.main()
