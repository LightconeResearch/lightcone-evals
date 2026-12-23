#!/usr/bin/env python3
"""Keep the small numbers of every Harbor run, for the results page.

    python history.py collect --history DIR --repo OWNER/NAME [--repo ...]
    python history.py build --history DIR --out runs.json

collect reads each repository's `harbor-results` artifacts (harbor.yml's
report job uploads one per run) and writes one file per artifact:
DIR/runs/<owner>/<name>/<run id>-<artifact id>.json. An artifact that has its
file is skipped, so a run that was missed, for example while another collect
was at work, is picked up by the next one. GitHub keeps artifacts for 90 days
by default, so that is how late a run can still be saved.

build joins all files into the one runs.json that dashboard/index.html loads.

A record keeps numbers and names only. Transcripts, error messages and the
rubric's text stay in the artifact. Artifacts of runs from a fork are not
read: a fork can change the workflow that writes them.

collect needs `gh` with a token that can read Actions in each repository.
"""

import argparse
import io
import json
import subprocess
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path

from compare import uploaded_jobs

ARTIFACT = "harbor-results"
MAX_UNPACKED = 20_000_000  # bytes; a real one is under 100 kB
TRY_FIELDS = ("passed", "graded", "steps", "cost_usd", "phases")


def gh(path: str) -> bytes:
    """One GET request to the GitHub API."""
    return subprocess.run(["gh", "api", path], check=True, stdout=subprocess.PIPE).stdout


def artifacts(repo: str) -> list[dict]:
    """The repository's readable harbor-results artifacts, oldest first."""
    found, page = [], 1
    while True:
        batch = json.loads(gh(f"repos/{repo}/actions/artifacts?name={ARTIFACT}&per_page=100&page={page}"))["artifacts"]
        found += batch
        if len(batch) < 100:
            break
        page += 1
    own = [a for a in found if a["workflow_run"]["head_repository_id"] == a["workflow_run"]["repository_id"]]
    return sorted((a for a in own if not a["expired"]), key=lambda a: a["id"])


def seconds_between(start: str | None, end: str | None) -> float | None:
    if not (start and end):
        return None
    return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 1)


def total(values: list[float | None]) -> float | None:
    """The sum of the known values, or None when none is known."""
    known = [v for v in values if v is not None]
    return sum(known) if known else None


def one_try(run: dict, uploaded: set[str]) -> dict:
    """One try of one test. A results.json from before `graded` existed counts
    a try with an error as not graded."""
    record = {field: run.get(field) for field in TRY_FIELDS}
    if "graded" not in run:
        record["graded"] = run.get("error") is None
    record["seconds"] = seconds_between(run.get("started_at"), run.get("finished_at"))
    record["harbor_job"] = run["harbor_job"] if run.get("harbor_job") in uploaded else None
    return record


def leg(data: dict, uploaded: set[str]) -> dict:
    """One results.json: one harness and model on one suite of tests."""
    runs = [run for test in data["tests"] for run in test["runs"]]
    starts = [run["started_at"] for run in runs if run.get("started_at")]
    ends = [run["finished_at"] for run in runs if run.get("finished_at")]
    return {
        "harness": data["harness"],
        "model": data["model"],
        "hooks": data["hooks"],
        "suite": "big" if any(test["kind"] == "big" for test in data["tests"]) else "small",
        "seconds": seconds_between(min(starts, default=None), max(ends, default=None)),
        "cost_usd": total([run.get("cost_usd") for run in runs]),
        "tests": [{"label": test["label"], "tries": [one_try(run, uploaded) for run in test["runs"]]}
                  for test in data["tests"]],
    }


def legs(folder: Path) -> list[dict]:
    """Every leg of one unpacked harbor-results artifact that ran a test."""
    uploaded = uploaded_jobs(folder)
    found = [leg(json.loads(path.read_text()), uploaded) for path in sorted(folder.rglob("results.json"))]
    return [entry for entry in found if entry["tests"]]


def unpack(data: bytes, folder: Path) -> None:
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        if sum(member.file_size for member in archive.infolist()) > MAX_UNPACKED:
            raise ValueError("the artifact is too large to be a harbor-results artifact")
        archive.extractall(folder)


def record(repo: str, artifact: dict, run: dict, run_legs: list[dict]) -> dict:
    pulls = run["pull_requests"]
    return {
        "repo": repo,
        "run_id": run["id"],
        "workflow": run["name"],
        "event": run["event"],
        "branch": run["head_branch"],
        "sha": run["head_sha"],
        "pr": pulls[0]["number"] if pulls else None,
        "created_at": artifact["created_at"],
        "url": run["html_url"],
        "legs": run_legs,
    }


def saved_legs(folder: Path, run_id: int) -> list[dict]:
    """The legs already saved for a run: a re-run of the failed jobs uploads
    the results of the other jobs once more."""
    return [entry for path in folder.glob(f"{run_id}-*.json") for entry in json.loads(path.read_text())["legs"]]


def collect(repo: str, history: Path) -> int:
    """Save each artifact of `repo` that has no file yet. Return how many."""
    folder = history / "runs" / repo
    folder.mkdir(parents=True, exist_ok=True)
    count = 0
    for artifact in artifacts(repo):
        run_id = artifact["workflow_run"]["id"]
        path = folder / f"{run_id}-{artifact['id']}.json"
        if path.exists():
            continue
        try:
            with tempfile.TemporaryDirectory() as unpacked:
                unpack(gh(f"repos/{repo}/actions/artifacts/{artifact['id']}/zip"), Path(unpacked))
                found = legs(Path(unpacked))
        except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as error:
            # One bad artifact must not stop the good ones; it is tried again
            # at each collect until GitHub deletes it.
            print(f"::warning::{path.name} is not saved: {type(error).__name__}")
            continue
        before = saved_legs(folder, run_id)
        run = json.loads(gh(f"repos/{repo}/actions/runs/{run_id}"))
        new = record(repo, artifact, run, [entry for entry in found if entry not in before])
        path.write_text(json.dumps(new, separators=(",", ":")) + "\n")
        count += 1
    return count


def build(history: Path) -> list[dict]:
    """Every saved run that has a result, oldest first."""
    records = [json.loads(path.read_text()) for path in history.glob("runs/*/*/*.json")]
    return sorted((r for r in records if r["legs"]), key=lambda r: (r["created_at"], r["run_id"]))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    collect_args = commands.add_parser("collect")
    collect_args.add_argument("--history", type=Path, required=True)
    collect_args.add_argument("--repo", action="append", required=True)
    build_args = commands.add_parser("build")
    build_args.add_argument("--history", type=Path, required=True)
    build_args.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "collect":
        for repo in args.repo:
            print(f"{repo}: {collect(repo, args.history)} new run(s) saved")
    else:
        runs = build(args.history)
        args.out.write_text(json.dumps({"runs": runs}, separators=(",", ":")) + "\n")
        print(f"{len(runs)} run(s) in {args.out}")


if __name__ == "__main__":
    sys.exit(main())
