#!/usr/bin/env python3
"""Run agent-skills hook and skill specs as Harbor tasks, on one harness.

The specs stay in agent-skills, next to what they test: hook specs in
tests/<plugin>.yaml and skill-trigger specs in tests/skills/<plugin>.yaml.
This runner turns each test of each spec into one Harbor task from the
generic hook-task/ template, runs it with a plugin-installing agent from
plugin_agents.py, and reports one named check per piece of evidence.

    python run_hooks.py --agent-skills ../agent-skills --harness claude \
        --model claude-haiku-5-5 --out jobs/claude

What it keeps from agent-skills scripts/e2e-hooks.mjs:
- the spec format and its pin substitution (resolve_spec.mjs calls
  agent-skills' own lib.mjs);
- the evidence: expect_context, forbid_context, edits_file,
  expect_tmp_file / forbid_tmp_file, expect_stub_call;
- runs_commands: the session may run shell commands (a skill's script),
  with e2e-hooks' 10-turn budget;
- `attempts`: a failed test runs again, up to its attempts, because sessions
  are stochastic; real dispatch breakage fails every attempt anyway.

What it adds: skill-trigger specs. A skill test has a prompt and
expect_skill (the skill the agent must load) and/or forbid_skill (skills it
must not load), and no event. The plugin is installed the same way, so a
skill test checks that the installed plugin's skill descriptions make the
agent load the right skill.

What Harbor adds: each session runs in its own container, so its TMPDIR and
its config home belong to that session alone.

Exit status: 0 when every test passed, 1 when any test failed or on a setup
error, 2 on a bad command line. A markdown report goes to stdout and to $GITHUB_STEP_SUMMARY
when that is set; results.json goes to --out.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

from harbor_runs import HARNESSES, agent_kwargs, harbor_command, read_trials, run_harbor

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "hook-task"
# A round in which Harbor fails and records no trial did not start: its
# preflight gives `docker info` 10 s, and a busy runner can miss that. Such a
# round runs again, up to this many starts in a row, without using up a try.
HARBOR_STARTS = 3
HARBOR_RESTART_DELAY_S = 15
# Columns of the report, in this order, when any test has them.
CHECKS = [
    "file_edited",
    "session_start_context",
    "post_tool_use_context",
    "degraded_marker",
    "tmp_state",
    "stub_call",
    "skill_loaded",
    "forbidden_skill",
]
SKILL_TEST_FIELDS = {"name", "prompt", "expect_skill", "forbid_skill", "attempts"}


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def load_spec(agent_skills: Path, path: Path, kind: str) -> dict:
    proc = subprocess.run(
        ["node", str(HERE / "resolve_spec.mjs"), str(agent_skills), str(path)],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        sys.exit(f"{path}: could not resolve pins:\n{proc.stderr}")
    spec = yaml.safe_load(proc.stdout)
    if not spec.get("tests"):
        sys.exit(f"{path}: missing required field `tests`")
    for test in spec["tests"]:
        name = test.get("name")
        if kind == "hooks":
            if not test.get("event"):
                sys.exit(f"{path}: test `{name}` has no `event`")
            # The key, not its value: an empty skill field in a hook test is
            # still a check the verifier would skip.
            if "expect_skill" in test or "forbid_skill" in test:
                sys.exit(f"{path}: test `{name}` is a hook test — skill fields belong in tests/skills/<plugin>.yaml")
            if not test.get("expect_context") and not test.get("expect_stub_call"):
                sys.exit(f"{path}: test `{name}` asserts nothing — set expect_context and/or expect_stub_call")
        else:
            # Any other field would be ignored, so a typo or a hook field
            # must not look like a check.
            unknown = sorted(set(test) - SKILL_TEST_FIELDS)
            if unknown:
                sys.exit(f"{path}: test `{name}` has field(s) a skill test does not use: {', '.join(unknown)}")
            if not test.get("expect_skill") and not test.get("forbid_skill"):
                sys.exit(f"{path}: test `{name}` asserts nothing — set expect_skill and/or forbid_skill")
    return spec


def safe_rel(rel: str) -> Path:
    path = Path(rel)
    if path.is_absolute() or ".." in path.parts:
        sys.exit(f"spec file path {rel!r} must stay inside the project")
    return path


def as_list(value) -> list:
    if not value:
        return []
    return [value] if isinstance(value, str) else list(value)


def render_task(spec: dict, test: dict, dest: Path, kind: str) -> str:
    """Copy the template to dest and fill it for one test. Returns the task name."""
    plugin = spec["plugin"]
    prefix = "" if kind == "hooks" else "skill-"
    name = f"agent-skills/{prefix}{plugin}-{slug(test['name'])}"
    shutil.copytree(TEMPLATE, dest)

    toml = dest / "task.toml"
    toml.write_text(toml.read_text().replace('name = "agent-skills/hook-task"', f'name = "{name}"', 1))
    (dest / "instruction.md").write_text(test["prompt"].strip() + "\n")

    env = dest / "environment"
    for rel, content in (spec.get("project") or {}).items():
        target = env / "project" / safe_rel(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
    (env / "project").mkdir(exist_ok=True)

    stubs = env / "stubs"
    stubs.mkdir()
    (stubs / ".keep").write_text("")
    for stub, cfg in (spec.get("stubs") or {}).items():
        if not re.fullmatch(r"[\w.+-]+", stub):
            sys.exit(f"stub name {stub!r} must be a plain file name")
        cfg = cfg or {}
        stdout = str(cfg.get("stdout", "")).replace("'", "'\\''")
        script = stubs / stub
        script.write_text(
            "#!/bin/sh\n"
            f'echo "{stub} $*" >> /opt/hook-test/stub-invocations.log\n'
            f"printf '%s\\n' '{stdout}'\n"
            f"exit {int(cfg.get('exit', 0))}\n"
        )
        script.chmod(0o755)

    (env / "setup.sh").write_text("set -e\n" + "".join(f"{cmd}\n" for cmd in spec.get("setup") or []))
    (env / "hook-test.json").write_text(
        json.dumps(
            {
                "plugin": plugin,
                "test": test["name"],
                "kind": kind,
                "allow_shell": bool(test.get("allow_shell")),
                "runs_commands": bool(test.get("runs_commands")),
                "edits_file": test.get("edits_file"),
            },
            indent=2,
        )
        + "\n"
    )

    check = {
        "name": test["name"],
        "plugin": plugin,
        "event": test.get("event"),
        "expect_context": test.get("expect_context"),
        "forbid_context": as_list(test.get("forbid_context")),
        "edits_file": test.get("edits_file"),
        "expect_tmp_file": test.get("expect_tmp_file"),
        "forbid_tmp_file": test.get("forbid_tmp_file"),
        "expect_stub_call": test.get("expect_stub_call"),
        "expect_skill": test.get("expect_skill"),
        "forbid_skill": as_list(test.get("forbid_skill")),
    }
    (dest / "tests" / "check.json").write_text(json.dumps(check, indent=2) + "\n")
    return name


def run_round(args, round_no: int, tasks: dict[str, Path]) -> tuple[list[dict], int]:
    """Run the given tasks once each, as one Harbor job. Return its trials and Harbor's exit status."""
    dataset = args.out / "rounds" / f"r{round_no}"
    if dataset.exists():
        shutil.rmtree(dataset)
    dataset.mkdir(parents=True)
    for task_dir in tasks.values():
        shutil.copytree(task_dir, dataset / task_dir.name)

    job = f"round{round_no}"
    cmd = harbor_command(
        dataset, HARNESSES[args.harness]["agent"], args.out / "jobs", job, model=args.model,
        kwargs=agent_kwargs(args.harness, args.hooks == "on", args.ak), concurrent=args.n_concurrent,
    )
    status = run_harbor(cmd, args.agent_skills, f"{args.harness} round {round_no}: {len(tasks)} task(s)")
    return read_trials(args.out / "jobs" / job), status


def heading(tests: list[dict]) -> str:
    kinds = {t["kind"] for t in tests}
    return {frozenset({"hooks"}): "Hook checks", frozenset({"skills"}): "Skill checks"}.get(
        frozenset(kinds), "Hook and skill checks"
    )


def report(args, tests: list[dict], results: dict[str, list[dict]]) -> tuple[str, bool]:
    columns = [c for c in CHECKS if any(c in t["rewards"] for runs in results.values() for t in runs)]
    lines = [
        f"### {heading(tests)}: {args.harness} / {args.model}",
        "",
        "| test | result | tries | steps | " + " | ".join(columns) + " |",
        "|---|---|---|---|" + "---|" * len(columns),
    ]
    all_passed = True
    notes = []
    for test in tests:
        runs = results.get(test["task"], [])
        passed = any(r["passed"] for r in runs)
        all_passed &= passed
        shown = next((r for r in runs if r["passed"]), runs[-1] if runs else None)
        if passed:
            verdict = "pass"
        elif not runs:
            verdict = "**FAIL** (no trial)"
        elif shown["error"]:
            verdict = "**FAIL** (error)"
        elif shown["inconclusive"]:
            verdict = "**FAIL** (file not edited)"
        else:
            verdict = "**FAIL**"
        cells = []
        for col in columns:
            value = shown["rewards"].get(col) if shown else None
            cells.append("" if value is None else str(int(value)))
        steps = "" if not shown or shown.get("steps") is None else str(shown["steps"])
        lines.append(f"| {test['label']} | {verdict} | {len(runs)}/{test['attempts']} | {steps} | " + " | ".join(cells) + " |")
        if not passed and shown:
            why = shown["error"] or "; ".join(shown["problems"]) or "no reward"
            notes.append(f"- {test['label']}: {why}")
    costs = [r["cost_usd"] for runs in results.values() for r in runs if r["cost_usd"] is not None]
    lines.append("")
    bad = {"degraded_marker": "a forbid_context marker was in the trace", "forbidden_skill": "a forbid_skill skill was loaded"}
    shown_bad = [c for c in bad if c in columns]
    if shown_bad:
        lines.append(" ".join(f"`{c}` = 1 is bad: {bad[c]}." for c in shown_bad))
    if costs:
        lines.append(f"Agent cost, all tries: ${sum(costs):.4f}")
    if notes:
        lines += ["", "Failures:", *notes]
    return "\n".join(lines) + "\n", all_passed


def write_results(args, tests: list[dict], results: dict[str, list[dict]], passed: bool) -> None:
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(
        json.dumps(
            {
                "harness": args.harness,
                "model": args.model,
                "hooks": args.hooks,
                "passed": passed,
                "tests": [
                    {k: v for k, v in t.items() if k != "dir"} | {"runs": results[t["task"]]} for t in tests
                ],
            },
            indent=2,
        )
        + "\n"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--agent-skills", type=Path, required=True, help="agent-skills checkout (specs and plugin source)")
    parser.add_argument("--harness", choices=sorted(HARNESSES), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--spec", action="append", default=[], help="plugin name (tests/<plugin>.yaml and tests/skills/<plugin>.yaml); default: every spec")
    parser.add_argument("--kind", choices=["all", "hooks", "skills"], default="all", help="which specs to run")
    parser.add_argument("--out", type=Path, default=Path("jobs"))
    parser.add_argument("--hooks", choices=["on", "off"], default="on",
                        help="off: the plugin's hooks are turned off, so only skill specs can run")
    parser.add_argument("--ak", action="append", default=[], help="extra agent kwarg key=value")
    parser.add_argument("-n", "--n-concurrent", type=int, default=8)
    parser.add_argument("--render-only", action="store_true", help="write the tasks and stop")
    args = parser.parse_args()
    args.agent_skills = args.agent_skills.resolve()
    if args.hooks == "off" and args.kind != "skills":
        sys.exit("--hooks off turns every hook off, so a hook spec can only fail: add --kind skills")
    args.out = args.out.resolve()

    spec_dirs = {"hooks": args.agent_skills / "tests", "skills": args.agent_skills / "tests" / "skills"}
    kinds = ["hooks", "skills"] if args.kind == "all" else [args.kind]
    spec_files: list[tuple[str, Path]] = []
    for kind in kinds:
        found = sorted(spec_dirs[kind].glob("*.yaml"))
        if args.spec:
            found = [p for p in found if p.stem in args.spec]
        spec_files += [(kind, p) for p in found]
    if args.spec:
        named = {p.stem for _, p in spec_files}
        missing = [name for name in args.spec if name not in named]
        if missing:
            sys.exit(f"no spec for {', '.join(missing)} in {', '.join(str(spec_dirs[k]) for k in kinds)}")
    if not spec_files and args.kind == "skills":
        # Skill specs are optional (hooks off runs only these): none is no failure.
        print(f"::notice::no skill specs in {spec_dirs['skills']}", flush=True)
        write_results(args, [], {}, True)
        return
    if not spec_files:
        sys.exit(f"no specs in {', '.join(str(spec_dirs[k]) for k in kinds)}")

    task_root = args.out / "tasks"
    if task_root.exists():
        shutil.rmtree(task_root)
    tests = []
    for kind, path in spec_files:
        spec = load_spec(args.agent_skills, path, kind)
        prefix = "" if kind == "hooks" else "skill-"
        for test in spec["tests"]:
            dest = task_root / f"{prefix}{spec['plugin']}-{slug(test['name'])}"
            if dest.exists():
                sys.exit(f"{path}: two tests render to {dest.name}")
            name = render_task(spec, test, dest, kind)
            tests.append(
                {
                    "task": name,
                    "dir": dest,
                    "kind": kind,
                    "plugin": spec["plugin"],
                    "name": test["name"],
                    "label": f"{prefix}{spec['plugin']}/{test['name']}",
                    "attempts": int(test.get("attempts") or 1),
                }
            )
    print(f"{len(tests)} test(s) from {', '.join(str(p.relative_to(args.agent_skills)) for _, p in spec_files)}", flush=True)
    if args.render_only:
        return

    results: dict[str, list[dict]] = {t["task"]: [] for t in tests}
    round_no = 0
    failed_starts = 0
    while True:
        pending = {
            t["task"]: t["dir"]
            for t in tests
            if not any(r["passed"] for r in results[t["task"]]) and len(results[t["task"]]) < t["attempts"]
        }
        if not pending:
            break
        round_no += 1
        trials, status = run_round(args, round_no, pending)
        if not trials and status != 0:
            failed_starts += 1
            if failed_starts < HARBOR_STARTS:
                print(f"::warning::Harbor exited {status} with no trial in round {round_no}; "
                      f"starting the round again in {HARBOR_RESTART_DELAY_S} s", flush=True)
                time.sleep(HARBOR_RESTART_DELAY_S)
                continue
        else:
            failed_starts = 0
        # Harbor may report the name with or without the "agent-skills/" prefix.
        by_short = {name.split("/", 1)[-1]: name for name in pending}
        seen = set()
        for trial in trials:
            trial["task"] = by_short.get(trial["task"].split("/", 1)[-1], trial["task"])
            if trial["task"] in pending:
                results[trial["task"]].append(trial)
                seen.add(trial["task"])
        # A task Harbor never ran still uses up a try, so the loop ends.
        error = "Harbor recorded no trial" if status == 0 else f"Harbor exited {status} and recorded no trial"
        for task in set(pending) - seen:
            results[task].append(
                {"task": task, "trial": None, "rewards": {}, "passed": False, "problems": [],
                 "inconclusive": False, "error": error, "cost_usd": None}
            )

    text, all_passed = report(args, tests, results)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a") as fh:
            fh.write(text)
    write_results(args, tests, results, all_passed)
    sys.exit(0 if all_passed else 1)


if __name__ == "__main__":
    main()
