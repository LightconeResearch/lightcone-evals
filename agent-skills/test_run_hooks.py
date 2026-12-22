import unittest

import run_hooks as r

KEY = "sk-ant-api03-" + "Qx9" * 30  # a made-up key, never a real one


def pieces(text, size=8):
    return {text[i:i + size] for i in range(len(text) - size + 1)}


class ShortError(unittest.TestCase):
    def test_a_key_split_by_the_tail_cut_is_dropped(self):
        end = " AGY_ERROR: quota exhausted"
        message = f"Command failed (exit 1): agy run\nstdout: tool said {KEY}{end}\nstderr: None"
        out = r.short_error(message, tail=len(end) + 40)  # the cut lands inside the key
        self.assertIn("AGY_ERROR: quota exhausted", out)
        self.assertFalse(any(p in out for p in pieces(KEY)), out)

    def test_a_key_split_by_the_head_cut_is_dropped(self):
        message = f"error near {KEY} and more text"
        out = r.short_error(message, head=10, tail=20)  # head + tail ends inside the key
        self.assertTrue(out.startswith("error near"), out)
        self.assertFalse(any(p in out for p in pieces(KEY)), out)

    def test_a_whole_key_stays_whole_for_github_to_mask(self):
        message = f"Command failed (exit 1): x\nstdout: {KEY} done\nstderr: None"
        self.assertIn(KEY, r.short_error(message))

    def test_stderr_comes_before_stdout_and_none_is_empty(self):
        message = "Command failed (exit 2): x\nstdout: out text\nstderr: err text"
        self.assertTrue(r.short_error(message).endswith("stderr ends: err text"))
        message = "Command failed (exit 2): x\nstdout: out text\nstderr: None"
        self.assertTrue(r.short_error(message).endswith("stdout ends: out text"))

    def test_the_result_is_one_line(self):
        message = "line one\nline two"
        self.assertNotIn("\n", r.short_error(message))


if __name__ == "__main__":
    unittest.main()
