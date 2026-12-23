import json
import tempfile
import unittest
from pathlib import Path

import harbor_runs as r

KEY = "sk-ant-oat01-" + "Qx9/+.=" * 10  # a made-up token, never a real one


class ShortError(unittest.TestCase):
    def test_a_key_split_by_the_tail_cut_is_dropped(self):
        end = " AGY_ERROR: quota exhausted"
        message = f"Command failed (exit 1): agy run\nstdout: tool said {KEY}{end}\nstderr: None"
        out = r.short_error(message, tail=len(end) + 40)  # the cut lands inside the key
        self.assertEqual(out, "Command failed (exit 1): agy run ... stdout ends: AGY_ERROR: quota exhausted")

    def test_a_key_split_by_the_head_cut_is_dropped(self):
        message = f"error near {KEY} and more text"
        out = r.short_error(message, head=10, tail=20)  # head + tail ends inside the key
        self.assertEqual(out, "error near")

    def test_a_whole_key_stays_whole_for_github_to_mask(self):
        message = f"Command failed (exit 1): x\nstdout: {KEY} done\nstderr: None"
        self.assertEqual(r.short_error(message), f"Command failed (exit 1): x ... stdout ends: {KEY} done")

    def test_stderr_comes_before_stdout_and_none_is_empty(self):
        message = "Command failed (exit 2): x\nstdout: out text\nstderr: err text"
        self.assertTrue(r.short_error(message).endswith("stderr ends: err text"))
        message = "Command failed (exit 2): x\nstdout: out text\nstderr: None"
        self.assertTrue(r.short_error(message).endswith("stdout ends: out text"))

    def test_the_result_is_one_line(self):
        message = "line one\nline two"
        self.assertNotIn("\n", r.short_error(message))


class AgentKwargs(unittest.TestCase):
    def test_hooks_on_passes_only_the_harness_kwargs(self):
        self.assertEqual(r.agent_kwargs("codex", True, ["plugin=lightcone"]),
                         ["dangerously_bypass_hook_trust=true", "plugin=lightcone"])

    def test_hooks_off_adds_the_harness_setting_as_native_config(self):
        self.assertEqual(r.agent_kwargs("claude", False), ['config={"disableAllHooks": true}'])
        self.assertEqual(r.agent_kwargs("codex", False)[-1], 'config={"features": {"hooks": false}}')


class AgentSteps(unittest.TestCase):
    def trial(self, steps):
        trial = Path(tempfile.mkdtemp())
        (trial / "agent").mkdir()
        if steps is not None:
            (trial / "agent" / "trajectory.json").write_text(json.dumps({"steps": steps}))
        return trial

    def test_counts_only_the_agent_steps(self):
        steps = [{"source": "user"}, {"source": "agent"}, {"source": "system"}, {"source": "agent"}]
        self.assertEqual(r.agent_steps(self.trial(steps)), 2)

    def test_no_trajectory_is_none(self):
        self.assertIsNone(r.agent_steps(self.trial(None)))


class ReadTrials(unittest.TestCase):
    def read(self, result):
        folder = Path(tempfile.mkdtemp())
        (folder / "t__abc").mkdir()
        (folder / "t__abc" / "result.json").write_text(json.dumps({"task_name": "t"} | result))
        return r.read_trials(folder)

    def test_phase_times_in_seconds(self):
        [trial] = self.read({
            "environment_setup": {"started_at": "2026-12-22T10:00:00Z", "finished_at": "2026-12-22T10:00:20.500000Z"},
            "agent_setup": {"started_at": "2026-12-22T10:00:20.500000Z", "finished_at": "2026-12-22T10:01:00Z"},
            "agent_execution": {"started_at": "2026-12-22T10:01:00Z", "finished_at": None},
            "verifier": None,
        })
        self.assertEqual(trial["phases"], {"environment_setup": 20.5, "agent_setup": 39.5})  # no end, no length

    def test_a_trial_with_no_timing_has_no_phases(self):
        [trial] = self.read({})
        self.assertEqual(trial["phases"], {})


if __name__ == "__main__":
    unittest.main()
