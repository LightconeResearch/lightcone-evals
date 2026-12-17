"""Hook-spec verifier: one named 0/1 check per piece of evidence.

It reads /tests/check.json (one test of an agent-skills tests/<plugin>.yaml
spec, written by run_hooks.py) and checks the same evidence as
agent-skills scripts/e2e-hooks.mjs:

  <event>_context  expect_context is in the session trace
                   (session_start_context, post_tool_use_context, ...)
  degraded_marker  1 if a forbid_context marker IS in the trace (bad)
  file_edited      the agent changed edits_file (only if the test sets it)
  tmp_state        expect_tmp_file / forbid_tmp_file hold for the session's
                   TMPDIR (only if the test sets one of them)
  stub_call        a stub log line contains expect_stub_call (only if set)
  reward           1 if every check passed, else 0

The session trace is the raw session files the harness wrote under
/logs/agent: Claude's stream output (claude-code.txt) and its transcripts
(*.jsonl), and Codex's rollout files (*.jsonl). No model is involved.
"""

import json
import os
from pathlib import Path

CHECK = json.loads(Path("/tests/check.json").read_text())
LOGS = Path("/logs/verifier")
AGENT_LOGS = Path("/logs/agent")
APP = Path("/app")
PRISTINE = Path("/opt/hook-test/pristine")
STUB_LOG = Path("/opt/hook-test/stub-invocations.log")
SESSION_TMP = Path(os.environ.get("HOOK_SESSION_TMP", "/hook-tmp"))


def context_key(event: str) -> str:
    snake = "".join("_" + c.lower() if c.isupper() else c for c in event).lstrip("_")
    return f"{snake}_context"


def trace() -> str:
    parts = []
    for path in sorted(AGENT_LOGS.rglob("*")):
        if path.is_file() and (path.suffix == ".jsonl" or path.name == "claude-code.txt"):
            parts.append(path.read_text(errors="replace"))
    return "\n".join(parts)


def main() -> None:
    LOGS.mkdir(parents=True, exist_ok=True)
    text = trace()
    checks: dict[str, int] = {}
    problems: list[str] = []

    marker = CHECK.get("expect_context")
    if marker:
        found = marker in text
        checks[context_key(CHECK["event"])] = int(found)
        if not found:
            problems.append(f"context marker {marker!r} not in the session trace")

    forbidden = [m for m in CHECK.get("forbid_context", []) if m in text]
    checks["degraded_marker"] = int(bool(forbidden))
    if forbidden:
        problems.append(f"degraded marker(s) {forbidden!r} found in the session trace")

    edited = None
    if CHECK.get("edits_file"):
        rel = CHECK["edits_file"]
        before = PRISTINE / rel
        after = APP / rel
        before_text = before.read_text() if before.exists() else None
        after_text = after.read_text() if after.exists() else None
        edited = before_text != after_text
        checks["file_edited"] = int(edited)
        if not edited:
            problems.append(f"the agent did not edit {rel}, so the hook was not tested")

    if CHECK.get("expect_tmp_file") or CHECK.get("forbid_tmp_file"):
        paths = [str(p.relative_to(SESSION_TMP)) for p in SESSION_TMP.rglob("*")] if SESSION_TMP.exists() else []
        ok = True
        want = CHECK.get("expect_tmp_file")
        if want and not any(want in p for p in paths):
            ok = False
            problems.append(f"no path containing {want!r} in the session's TMPDIR")
        bad = CHECK.get("forbid_tmp_file")
        left = [p for p in paths if bad and bad in p]
        if left:
            ok = False
            problems.append(f"leftover file(s) in the session's TMPDIR: {left}")
        checks["tmp_state"] = int(ok)

    if CHECK.get("expect_stub_call"):
        lines = STUB_LOG.read_text().splitlines() if STUB_LOG.exists() else []
        called = any(CHECK["expect_stub_call"] in line for line in lines)
        checks["stub_call"] = int(called)
        if not called:
            problems.append(f"no {CHECK['expect_stub_call']!r} stub call")

    passed = not problems
    reward = {"reward": int(passed), **checks}
    (LOGS / "reward.json").write_text(json.dumps(reward) + "\n")
    details = {
        "test": CHECK["name"],
        "plugin": CHECK["plugin"],
        "event": CHECK["event"],
        "passed": passed,
        "inconclusive": edited is False,
        "problems": problems,
        "trace_bytes": len(text),
    }
    (LOGS / "details.json").write_text(json.dumps(details, indent=2) + "\n")
    print(json.dumps(reward))
    for p in problems:
        print(f"- {p}")


main()
