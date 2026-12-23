#!/usr/bin/env python3
"""Merge one run's results and compare them with the last run's.

    python compare.py --current results/ [--previous last/]

--current and --previous hold results.json files, at any depth: one per small
leg (run_hooks.py) and one per big leg (run_task.py). Each test is keyed by
harness, hooks setting and label, so a test is compared only with itself.

The comparison warns, and never fails: a test that passed last time and fails
now, and a test whose agent took clearly more steps (STEP_RISE, and at least
STEP_MIN_RISE more). More steps for the same score is how a skill that is out
of date with the CLI shows up first: the agent still gets there, the long way.
"""

import argparse
import json
import os
import sys
from pathlib import Path

STEP_RISE = 1.25
STEP_MIN_RISE = 3


def load(folder: Path | None) -> dict[str, dict]:
    """Every test in the results.json files under `folder`, by key."""
    tests: dict[str, dict] = {}
    if folder is None or not folder.is_dir():
        return tests
    for path in sorted(folder.rglob("results.json")):
        data = json.loads(path.read_text())
        for test in data.get("tests", []):
            runs = test.get("runs") or []
            shown = next((r for r in runs if r.get("passed")), runs[-1] if runs else {})
            key = f"{data['harness']}/hooks-{data.get('hooks', 'on')}/{test['label']}"
            tests[key] = {
                "key": key,
                "harness": data["harness"],
                "label": test["label"],
                "model": data.get("model"),
                "passed": any(r.get("passed") for r in runs),
                "steps": shown.get("steps"),
                "cost_usd": sum(r.get("cost_usd") or 0 for r in runs),
                "harbor_job": shown.get("harbor_job"),
            }
    return tests


def uploaded_jobs(folder: Path) -> set[str]:
    """The ids of the Harbor jobs that harbor.yml's hub job uploaded to
    Harbor Hub: empty while the upload is off."""
    return {job for path in folder.rglob("uploaded.json") for job in json.loads(path.read_text())}


def compare(current: dict[str, dict], previous: dict[str, dict]) -> list[str]:
    """At most one warning per test that got worse since the previous run.

    A new failure is the warning that matters; its step count adds nothing.
    """
    warnings = []
    for key, now in sorted(current.items()):
        before = previous.get(key)
        if not before:
            continue
        if before["passed"] and not now["passed"]:
            warnings.append(f"{key}: passed in the last run, fails now")
            continue
        s0, s1 = before["steps"], now["steps"]
        if s0 and s1 and s1 >= s0 * STEP_RISE and s1 - s0 >= STEP_MIN_RISE:
            warnings.append(f"{key}: agent steps went up from {s0} to {s1}")
    return warnings


def report(current: dict[str, dict], previous: dict[str, dict], warnings: list[str], has_previous: bool) -> str:
    lines = ["### All tests" + (" compared with the last run" if has_previous else ""), "",
             "| test | result | steps | last steps |", "|---|---|---|---|"]
    for key, now in sorted(current.items()):
        before = previous.get(key) or {}
        last = "" if before.get("steps") is None else str(before["steps"])
        steps = "" if now["steps"] is None else str(now["steps"])
        lines.append(f"| {key} | {'pass' if now['passed'] else '**FAIL**'} | {steps} | {last} |")
    cost = sum(t["cost_usd"] for t in current.values())
    lines += ["", f"Agent cost, all tests: ${cost:.4f}"]
    if not has_previous:
        lines += ["", "No earlier run to compare with."]
    if warnings:
        lines += ["", "Worse than the last run:", *[f"- {w}" for w in warnings]]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--previous", type=Path)
    args = parser.parse_args()
    # A leg with no tests (hooks off, and no skill specs) still writes a
    # results.json; only a run that wrote none at all has nothing to report.
    if not any(args.current.rglob("results.json")):
        sys.exit(f"no results.json under {args.current}")
    current, previous = load(args.current), load(args.previous)
    warnings = compare(current, previous)
    for warning in warnings:
        print(f"::warning::{warning}")
    text = report(current, previous, warnings, bool(previous))
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as fh:
            fh.write(text)


if __name__ == "__main__":
    main()
