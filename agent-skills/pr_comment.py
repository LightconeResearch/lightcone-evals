#!/usr/bin/env python3
"""Write the Harbor results as the body of one PR comment.

    python pr_comment.py --current results/ --sha SHA --run-url URL \
        --small RESULT --big RESULT [--big-legs JSON --big-task TASK]

--current holds the run's results.json files (see compare.py). The body is a
matrix of tests by harness, each cell pass, fail or skipped, with the tested
commit and a link to the Actions run. MARKER opens the body, so the workflow
finds the same comment again and updates it on each run.

Test names come from spec files, so every name is escaped: it cannot break
the table, open HTML or mention a GitHub user.
"""

import argparse
import json
import sys
from pathlib import Path

from compare import load

MARKER = "<!-- harbor-results -->"
PASS, FAIL, SKIPPED = "✅ pass", "❌ fail", "⏭️ skipped"


def escape(text: str) -> str:
    """Make text from a repository file safe inside a markdown table cell."""
    return (
        " ".join(text.split())
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace("|", "&#124;")
        .replace("`", "&#96;")
        .replace("@", "&#64;")
    )


def cells(tests: dict[str, dict], skipped: list[tuple[str, str]]) -> dict[str, dict[str, str]]:
    """Each test label's state per harness: pass, fail or skipped."""
    matrix: dict[str, dict[str, str]] = {}
    for test in tests.values():
        matrix.setdefault(test["label"], {})[test["harness"]] = PASS if test["passed"] else FAIL
    for label, harness in skipped:
        matrix.setdefault(label, {}).setdefault(harness, SKIPPED)
    return matrix


def body(matrix: dict[str, dict[str, str]], sha: str, run_url: str, jobs: dict[str, str]) -> str:
    harnesses = sorted({h for row in matrix.values() for h in row})
    failed = any(FAIL in row.values() for row in matrix.values()) or "failure" in jobs.values()
    lines = [
        MARKER,
        f"## {'❌' if failed else '✅'} Harbor checks",
        "",
        f"Tested commit `{sha[:7]}` · [Actions run]({run_url}) · "
        + ", ".join(f"{job} {result}" for job, result in jobs.items()),
        "",
    ]
    if matrix:
        lines += ["| test | " + " | ".join(harnesses) + " |", "|---" * (len(harnesses) + 1) + "|"]
        for label in sorted(matrix):
            row = matrix[label]
            lines.append(f"| {escape(label)} | " + " | ".join(row.get(h, "–") for h in harnesses) + " |")
    else:
        lines.append("No test wrote a result. The Actions run shows why.")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--run-url", required=True)
    parser.add_argument("--small", required=True, help="result of the small job")
    parser.add_argument("--big", required=True, help="result of the big job")
    parser.add_argument("--big-task", default="", help="task folder of the big test")
    parser.add_argument("--big-legs", default="[]", help="the big legs, as harbor.yml's big_legs input")
    args = parser.parse_args()
    skipped = []
    if args.big == "skipped" and args.big_task:
        label = f"big/{Path(args.big_task).name}"
        skipped = [(label, leg["harness"]) for leg in json.loads(args.big_legs)]
    matrix = cells(load(args.current), skipped)
    sys.stdout.write(body(matrix, args.sha, args.run_url, {"small": args.small, "big": args.big}))


if __name__ == "__main__":
    main()
