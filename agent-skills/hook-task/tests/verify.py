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
  skill_loaded     the agent loaded the expect_skill skill (only if set)
  forbidden_skill  1 if the agent loaded a forbid_skill skill (bad)
  reward           1 if every check passed, else 0

The session trace is the raw session files the harness wrote under
/logs/agent: Claude's stream output (claude-code.txt) and its transcripts
(*.jsonl), and Codex's rollout files (*.jsonl). The skill checks read the
tool calls in the ATIF trajectory that Harbor writes to
/logs/agent/trajectory.json before verification, for every harness. No
model is involved.
"""

import json
import os
import re
from pathlib import Path

CHECK = json.loads(Path("/tests/check.json").read_text())
LOGS = Path("/logs/verifier")
AGENT_LOGS = Path("/logs/agent")
APP = Path("/app")
PRISTINE = Path("/opt/hook-test/pristine")
STUB_LOG = Path("/opt/hook-test/stub-invocations.log")
SESSION_TMP = Path(os.environ.get("HOOK_SESSION_TMP", "/hook-tmp"))
TRAJECTORY = AGENT_LOGS / "trajectory.json"
# A skill's own SKILL.md, read by hand. Codex has no Skill tool: it reads the
# file with a shell command, so its path is in the call's arguments.
SKILL_FILE = re.compile(r"skills/([A-Za-z0-9_.-]+)/SKILL\.md")
# The file's own frontmatter line: in the call's output only if the agent
# read the file's text, not if it listed or found the file.
SKILL_NAME_LINE = "name: {}"


def context_key(event: str) -> str:
    snake = "".join("_" + c.lower() if c.isupper() else c for c in event).lstrip("_")
    return f"{snake}_context"


def trace() -> str:
    parts = []
    for path in sorted(AGENT_LOGS.rglob("*")):
        if path.is_file() and (path.suffix == ".jsonl" or path.name == "claude-code.txt"):
            parts.append(path.read_text(errors="replace"))
    return "\n".join(parts)


def as_text(content) -> str:
    return content if isinstance(content, str) else json.dumps(content)


def read_steps() -> tuple[list[dict], str | None]:
    try:
        return json.loads(TRAJECTORY.read_text()).get("steps") or [], None
    except (OSError, ValueError) as exc:
        return [], f"no readable trajectory at {TRAJECTORY}: {exc}"


def skills_loaded() -> tuple[dict[str, str], str | None]:
    """Each skill the agent loaded, mapped to the tool call that loaded it.

    A skill counts as loaded when the agent calls a Skill tool with its name
    (Claude Code: {"skill": "<plugin>:<name>"} or {"skill": "<name>"}), or
    when a tool call names the skill's SKILL.md AND that call's output holds
    the file's own `name: <skill>` frontmatter line: the file's text reached
    the agent. A call that only lists or finds the file does not count.
    Returns (skills, problem): problem is set when there is no trajectory to
    read, so a missing trace never passes.
    """
    steps, problem = read_steps()
    if problem:
        return {}, problem
    outputs: dict[str, str] = {}
    for step in steps:
        for result in (step.get("observation") or {}).get("results") or []:
            if result.get("source_call_id"):
                outputs[result["source_call_id"]] = as_text(result.get("content"))
    found: dict[str, str] = {}
    for step in steps:
        for call in step.get("tool_calls") or []:
            function = call.get("function_name") or ""
            args = call.get("arguments")
            names = []
            if function.lower() == "skill" and isinstance(args, dict) and isinstance(args.get("skill"), str):
                names.append(args["skill"].rsplit(":", 1)[-1])
            output = outputs.get(call.get("tool_call_id") or "", "")
            names += [n for n in SKILL_FILE.findall(json.dumps(args)) if SKILL_NAME_LINE.format(n) in output]
            for name in names:
                found.setdefault(name, f"{function} {json.dumps(args)[:200]}")
    return found, None


def last_calls(limit: int = 4, width: int = 160) -> list[str]:
    """The agent's last tool calls: the tool name and the start of its input.

    A missing stub call or skill load alone does not say what the agent did
    instead; this puts it into the CI log, where the job's artifacts may be
    out of reach. Tool output stays out: it can hold file contents, and the
    log is public. The full trajectory is in the job's artifacts.
    """
    steps, problem = read_steps()
    if problem:
        return [problem]
    calls = [call for step in steps for call in step.get("tool_calls") or []]
    return [
        f"{call.get('function_name')} {json.dumps(call.get('arguments'))[:width]}"
        for call in calls[-limit:]
    ] or ["no tool calls"]


def skill_offered(name: str, width: int = 200) -> str:
    """The rows of the agent's skill list that name the skill.

    Codex puts its skill list in a developer message, under "## Skills"
    inside <skills_instructions>. Each row starts with "- "; a plugin with
    several skills is one row that names them after "|". "not in the skill
    list" means the agent was never offered the skill: a setup fault, not a
    trigger miss. Claude Code offers skills in its tool list, which the
    trajectory does not record, so "no skill list" there says nothing.
    """
    steps, problem = read_steps()
    if problem:
        return "unknown"
    lists = [
        text[text.index("## Skills"):].split("</skills_instructions>", 1)[0]
        for text in (
            as_text(step.get("message"))
            for step in steps
            if step.get("source") in ("system", "user")
        )
        if "## Skills" in text
    ]
    if not lists:
        return "no skill list in context"
    word = re.compile(rf"(?<![A-Za-z0-9_-]){re.escape(name)}(?![A-Za-z0-9_-])")
    rows = [
        line[:width]
        for text in lists
        for line in text.splitlines()
        if line.startswith("- ") and word.search(line)
    ]
    return f"listed: {rows}" if rows else "not in the skill list"


def summarize(lines: list[str], keep: int = 5, width: int = 120) -> str:
    """At most `keep` lines, each cut to `width` characters, and the count."""
    if not lines:
        return "none"
    shown = [line[:width] for line in lines[:keep]]
    more = f" (+{len(lines) - keep} more)" if len(lines) > keep else ""
    return f"{len(lines)}: {shown}{more}"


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

    # Hook tests only: a skill test (no event) has no hook markers to forbid.
    if CHECK.get("event"):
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
            problems.append(
                f"no {CHECK['expect_stub_call']!r} stub call; stub calls: {summarize(lines)}; "
                f"last tool calls: {last_calls()}"
            )

    skills: dict[str, str] = {}
    want_skill = CHECK.get("expect_skill")
    forbid_skills = CHECK.get("forbid_skill") or []
    if want_skill or forbid_skills:
        skills, problem = skills_loaded()
        if problem:
            problems.append(problem)
        if want_skill:
            checks["skill_loaded"] = int(want_skill in skills)
            if want_skill not in skills:
                problems.append(
                    f"skill {want_skill!r} not loaded (loaded: {sorted(skills) or 'none'}; "
                    f"skill list: {skill_offered(want_skill)}); "
                    f"last tool calls: {last_calls()}"
                )
        loaded_forbidden = [name for name in forbid_skills if name in skills]
        checks["forbidden_skill"] = int(bool(loaded_forbidden))
        if loaded_forbidden:
            problems.append(
                f"forbidden skill(s) {loaded_forbidden!r} loaded by: "
                f"{[skills[name][:160] for name in loaded_forbidden]}"
            )

    passed = not problems
    reward = {"reward": int(passed), **checks}
    (LOGS / "reward.json").write_text(json.dumps(reward) + "\n")
    details = {
        "test": CHECK["name"],
        "plugin": CHECK["plugin"],
        "event": CHECK.get("event"),
        "passed": passed,
        "inconclusive": edited is False,
        "problems": problems,
        "trace_bytes": len(text),
        "skills_loaded": skills,
    }
    (LOGS / "details.json").write_text(json.dumps(details, indent=2) + "\n")
    print(json.dumps(reward))
    for p in problems:
        print(f"- {p}")


main()
