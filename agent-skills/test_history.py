import io
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import history as h

JOB = "0a1b2c3d-0000-4000-8000-000000000001"
REPO = "Org/evals"


def trial(passed=True, **extra):
    return {"passed": passed, "graded": True, "error": None, "steps": 3, "cost_usd": 0.01, "harbor_job": JOB,
            "started_at": "2026-12-22T10:00:00Z", "finished_at": "2026-12-22T10:01:30Z",
            "phases": {"agent_execution": 60.0}, "problems": ["a tool's output"]} | extra


def results(tests, model="m", kind="hooks"):
    return {"harness": "claude", "model": model, "hooks": "on",
            "tests": [{"label": label, "kind": kind, "runs": runs} for label, runs in tests.items()]}


def archive(files: dict[str, object]) -> bytes:
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as out:
        for name, content in files.items():
            out.writestr(name, json.dumps(content))
    return data.getvalue()


class GitHub:
    """The GitHub API paths that collect reads, answered from memory."""

    def __init__(self):
        self.artifacts, self.zips = [], {}

    def add(self, artifact_id, run_id, files, fork=False, expired=False):
        self.artifacts.insert(0, {  # GitHub lists the newest first
            "id": artifact_id, "expired": expired, "created_at": f"2026-12-22T10:{artifact_id:02}:00Z",
            "workflow_run": {"id": run_id, "repository_id": 1, "head_repository_id": 2 if fork else 1}})
        self.zips[artifact_id] = files if isinstance(files, bytes) else archive(files)

    def __call__(self, path):
        if "?" in path:
            page = int(path.rsplit("page=", 1)[1])
            return json.dumps({"artifacts": self.artifacts[(page - 1) * 100:page * 100]}).encode()
        if path.endswith("/zip"):
            return self.zips[int(path.split("/")[-2])]
        return json.dumps({"id": int(path.rsplit("/", 1)[1]), "name": "Harbor self-test", "event": "pull_request",
                           "head_branch": "b", "head_sha": "abc", "html_url": "https://example.test/run",
                           "pull_requests": [{"number": 8}]}).encode()


class Collect(unittest.TestCase):
    def setUp(self):
        self.github, self.history = GitHub(), Path(tempfile.mkdtemp())
        patch = mock.patch.object(h, "gh", self.github)
        patch.start()
        self.addCleanup(patch.stop)

    def saved(self):
        return h.build(self.history)

    def test_a_run_is_saved_once_with_its_numbers(self):
        self.github.add(1, 10, {"results-small/results.json": results({"a/x": [trial(False), trial()]})})
        self.assertEqual(h.collect(REPO, self.history), 1)
        self.assertEqual(h.collect(REPO, self.history), 0)
        [run] = self.saved()
        self.assertEqual((run["repo"], run["run_id"], run["pr"], run["sha"]), (REPO, 10, 8, "abc"))
        [leg] = run["legs"]
        self.assertEqual((leg["suite"], leg["model"], leg["seconds"], leg["cost_usd"]), ("small", "m", 90.0, 0.02))
        self.assertEqual([t["passed"] for t in leg["tests"][0]["tries"]], [False, True])
        self.assertEqual(leg["tests"][0]["tries"][1]["phases"], {"agent_execution": 60.0})

    def test_a_run_that_an_earlier_collect_missed_is_picked_up(self):
        self.github.add(2, 11, {"r/results.json": results({"a/x": [trial()]})})
        h.collect(REPO, self.history)
        self.github.add(1, 10, {"r/results.json": results({"a/x": [trial()]})})
        self.assertEqual(h.collect(REPO, self.history), 1)
        self.assertEqual({run["run_id"] for run in self.saved()}, {10, 11})

    def test_more_than_one_page_of_artifacts(self):
        for i in range(1, 102):
            self.github.add(i, 1000 + i, {"r/results.json": results({"a/x": [trial()]})})
        self.assertEqual(h.collect(REPO, self.history), 101)

    def test_a_rerun_adds_only_the_legs_that_ran_again(self):
        same = results({"a/x": [trial()]}, model="one")
        self.github.add(1, 10, {"a/results.json": same, "b/results.json": results({"a/x": [trial(False)]}, model="two")})
        self.github.add(2, 10, {"a/results.json": same, "b/results.json": results({"a/x": [trial()]}, model="two")})
        h.collect(REPO, self.history)
        first, second = self.saved()
        self.assertEqual([leg["model"] for leg in first["legs"]], ["one", "two"])
        self.assertEqual([leg["model"] for leg in second["legs"]], ["two"])

    def test_forks_and_expired_artifacts_are_not_read(self):
        self.github.add(1, 10, {"r/results.json": results({"a/x": [trial()]})}, fork=True)
        self.github.add(2, 11, {"r/results.json": results({"a/x": [trial()]})}, expired=True)
        self.assertEqual(h.collect(REPO, self.history), 0)

    def test_a_bad_artifact_does_not_stop_the_good_ones(self):
        self.github.add(1, 10, b"not a zip")
        self.github.add(2, 11, {"r/results.json": ["not", "results"]})
        self.github.add(3, 12, {"r/results.json": results({"a/x": [trial()]})})
        with mock.patch("builtins.print") as printed:
            self.assertEqual(h.collect(REPO, self.history), 1)
        self.assertEqual(printed.call_count, 2)

    def test_too_large_an_artifact_is_refused(self):
        self.github.add(1, 10, {"r/results.json": results({"a/x": [trial()]})})
        with mock.patch.object(h, "MAX_UNPACKED", 10), mock.patch("builtins.print"):
            self.assertEqual(h.collect(REPO, self.history), 0)

    def test_a_run_without_results_is_saved_but_not_shown(self):
        self.github.add(1, 10, {"r/results.json": results({})})
        self.assertEqual(h.collect(REPO, self.history), 1)
        self.assertEqual(self.saved(), [])


class Leg(unittest.TestCase):
    def test_no_text_from_a_transcript_is_kept(self):
        text = json.dumps(h.leg(results({"a/x": [trial(error="ApiError: secret text", graded=False)]}), set()))
        self.assertNotIn("secret text", text)
        self.assertNotIn("tool's output", text)

    def test_the_harbor_job_is_kept_only_when_it_was_uploaded(self):
        data = results({"a/x": [trial()]})
        self.assertIsNone(h.leg(data, set())["tests"][0]["tries"][0]["harbor_job"])
        self.assertEqual(h.leg(data, {JOB})["tests"][0]["tries"][0]["harbor_job"], JOB)

    def test_results_from_before_the_new_fields(self):
        old = {"passed": False, "error": "ApiUsageLimitError: x", "steps": None, "cost_usd": None}
        leg = h.leg(results({"big/t": [old]}, kind="big"), set())
        self.assertEqual((leg["suite"], leg["seconds"], leg["cost_usd"]), ("big", None, None))
        self.assertFalse(leg["tests"][0]["tries"][0]["graded"])


if __name__ == "__main__":
    unittest.main()
