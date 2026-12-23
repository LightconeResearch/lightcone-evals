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
        matrix = self.matrix([("big/snae-build", "claude", "big")])
        self.assertEqual(matrix, {
            "astra/a": {"claude": {"m": p.PASS}},
            "astra/b": {"claude": {"m": p.FAIL}},
            "big/snae-build": {"claude": {"big": p.SKIPPED}},
        })

    def test_a_result_wins_over_skipped(self):
        results(self.now, "big", [("big/snae-build", True, 10)])
        self.assertEqual(self.matrix([("big/snae-build", "claude", "m")]), {"big/snae-build": {"claude": {"m": p.PASS}}})

    def test_body_opens_with_the_marker_and_links_the_run(self):
        results(self.now, "small", [("astra/a", True, 3)])
        text = p.body(self.matrix(), "0123456789abcdef", "https://example.test/run/1", {"small": "success", "big": "skipped"})
        self.assertTrue(text.startswith(p.MARKER))
        self.assertIn("## ✅ Harbor checks", text)
        self.assertIn("Tested commit `0123456`", text)
        self.assertIn("[Actions run](https://example.test/run/1)", text)
        self.assertIn("| astra/a | ✅ pass |", text)
        self.assertIn("Models: claude m", text)

    def test_a_failed_test_or_job_marks_the_heading(self):
        results(self.now, "small", [("astra/a", False, 3)])
        self.assertIn("## ❌", p.body(self.matrix(), "abc", "u", {"small": "failure", "big": "skipped"}))
        self.assertIn("## ❌", p.body({}, "abc", "u", {"small": "failure", "big": "skipped"}))

    def test_a_harness_without_the_test_shows_a_dash(self):
        results(self.now, "small", [("astra/a", True, 3)])
        matrix = self.matrix([("big/snae-build", "codex", "gpt")])
        self.assertIn("| astra/a | ✅ pass | – |", p.body(matrix, "abc", "u", {}))

    def test_a_cancelled_or_timed_out_job_is_not_green(self):
        results(self.now, "small", [("astra/a", True, 3)])
        for jobs in ({"small": "cancelled", "big": "skipped"}, {"small": "success", "big": "cancelled"}, {}):
            self.assertIn("## ❌", p.body(self.matrix(), "abc", "u", jobs), jobs)
        self.assertIn("## ❌", p.body({}, "abc", "u", {"small": "cancelled", "big": "skipped"}))
        self.assertIn("## ✅", p.body(self.matrix(), "abc", "u", {"small": "success", "big": "skipped"}))

    def test_two_models_of_one_harness_each_keep_their_result(self):
        results(self.now, "haiku", [("astra/a", True, 3)], model="haiku")
        results(self.now, "sonnet", [("astra/a", False, 3)], model="sonnet")
        text = p.body(self.matrix(), "abc", "u", {"small": "success", "big": "skipped"})
        self.assertIn("| astra/a | ✅ pass haiku<br>❌ fail sonnet |", text)
        self.assertIn("Models: claude haiku, sonnet", text)
        self.assertIn("## ❌", text)

    def test_names_from_spec_files_are_escaped(self):
        self.assertEqual(p.escape("a|b <img> `x` @team\nnext"),
                         "a&#124;b &lt;img&gt; &#96;x&#96; &#64;team next")

    def test_no_results_says_so(self):
        self.assertIn("No test wrote a result", p.body({}, "abc", "u", {"small": "failure"}))


if __name__ == "__main__":
    unittest.main()
