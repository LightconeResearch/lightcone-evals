#!/usr/bin/env python3
"""Run one existing Harbor task (the big test) with the real plugin installed.

    python run_task.py --task ../lightcone-cli/snae-build --agent-skills ../agent-skills \\
        --stack-ref main --harness claude --model claude-sonnet-5-5 --out jobs/big-claude

The steps, each a gate for the next:
1. Pin the stack: the task image installs lightcone-cli at
   `ARG LIGHTCONE_COMMIT=`; a copy of the task gets the commit of --stack-ref
   (a SHA, never a branch name: Docker reuses a cached layer for an unchanged
   string).
2. The reference solution (Harbor's oracle agent) must score 1.0. It runs no
   model, so a failure here means the task or the stack broke, not the agent.
3. The agent: the plugin is installed the way a user installs it (the same
   agent classes as the small tests), with its hooks on or off.
4. `harbor analyze` judges the agent's trial by the task's rubric.toml. Its
   checks are reported, not gated; a failed analysis fails the run, as it did
   in the old eval.yml.

A pass is: oracle 1.0, agent reward 1.0 with no error, and an analysis.
results.json in --out has the same shape as run_hooks.py's, so one compare
step reads both. Exit status: 0 pass, 1 fail or setup error,
2 bad command line.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from harbor_runs import HARNESSES, agent_kwargs, harbor_command, read_trials, run_harbor

STACK_REPO = "https://github.com/LightconeResearch/lightcone-cli"
STACK_ARG = re.compile(r"^ARG LIGHTCONE_COMMIT=.*$", re.MULTILINE)
SHA = re.compile(r"[0-9a-f]{40}")
# The astra SessionStart primer, which the lightcone plugin bundles: in a
# task with ./astra.yaml it is in the session when the hooks are on, and
# missing when they are off. Reported, not gated, as proof of the hooks setting.
HOOK_MARKER = "Activate the astra skill when working with ASTRA analyses"
# Claude Code's own turn limit; the task's agent timeout still caps the run.
# The old eval.yml gave the same 200 turns.
HARNESS_TASK_KWARGS = {"claude": ["max_turns=200"], "codex": []}


def resolve_stack(ref: str) -> str:
    """The lightcone-cli commit for a SHA, branch or tag."""
    if SHA.fullmatch(ref):
        return ref
    out = subprocess.run(["git", "ls-remote", STACK_REPO, ref], capture_output=True, text=True, check=True).stdout
    shas = {line.split()[0] for line in out.splitlines()}
    if len(shas) != 1:
        sys.exit(f"lightcone-cli ref {ref!r} names {len(shas)} commits: {sorted(shas) or 'none'}")
    return shas.pop()


def pin_stack(task: Path, dest: Path, sha: str) -> Path:
    """Copy the task to dest and point its image at lightcone-cli `sha`."""
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(task, dest)
    dockerfile = dest / "environment" / "Dockerfile"
    text = dockerfile.read_text()
    if len(STACK_ARG.findall(text)) != 1:
        sys.exit(f"{task}: the Dockerfile must have exactly one `ARG LIGHTCONE_COMMIT=` line")
    dockerfile.write_text(STACK_ARG.sub(f"ARG LIGHTCONE_COMMIT={sha}", text))
    return dest


def only_trial(trials: list[dict], what: str) -> dict:
    if len(trials) != 1:
        return {"passed": False, "error": f"{what}: Harbor recorded {len(trials)} trials, not 1",
                "rewards": {}, "problems": [], "inconclusive": False, "cost_usd": None, "steps": None}
    return trials[0]


def hook_context_seen(trial_dir: Path) -> bool:
    """Whether the hook's context reached the agent's session files (the same
    files the hook-task verifier reads)."""
    return any(
        HOOK_MARKER in path.read_text(errors="replace")
        for path in (trial_dir / "agent").rglob("*")
        if path.is_file() and (path.suffix == ".jsonl" or path.name == "claude-code.txt")
    )


def analyze(trial_dir: Path, rubric: Path, model: str, out: Path) -> dict | None:
    """The rubric's checks for one trial, or None when the analysis failed."""
    cmd = ["harbor", "analyze", str(trial_dir), "-m", model, "-e", "docker", "-o", str(out),
           "--job-name", "analyze", "-q"]
    if rubric.exists():
        cmd += ["-r", str(rubric)]
    print("::group::harbor analyze", flush=True)
    status = subprocess.run(cmd).returncode
    print("::endgroup::", flush=True)
    path = trial_dir / "analysis.json"
    if status != 0 or not path.exists():
        return None
    data = json.loads(path.read_text())
    checks = {
        name: {"outcome": check.get("outcome"), "explanation": check.get("explanation", "")}
        for name, check in (data.get("checks") or {}).items()
    }
    return {"summary": data.get("summary", ""), "checks": checks, "cost_usd": data.get("estimated_cost_usd")}


def report(label: str, args, sha: str, oracle: dict, agent: dict | None, analysis: dict | None,
           reasons: list[str]) -> str:
    verdict = "pass" if not reasons else "**FAIL**"
    lines = [
        f"### Big test: {label} ({args.harness} / {args.model}, hooks {args.hooks})",
        "",
        f"lightcone-cli `{sha[:7]}`: {verdict}",
        "",
        "| step | result | reward | skills loaded | hook context | steps | cost |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, run in (("reference solution", oracle), ("agent", agent)):
        if run is None:
            lines.append(f"| {name} | not run | | | | | |")
            continue
        cost = "" if run.get("cost_usd") is None else f"${run['cost_usd']:.4f}"
        steps = "" if run.get("steps") is None else str(run["steps"])
        loaded = run["rewards"].get("skills_loaded", "")
        context = {True: "yes", False: "no"}.get(run.get("hook_context"), "")
        lines.append(f"| {name} | {'pass' if run['passed'] else '**FAIL**'} | "
                     f"{run['rewards'].get('reward', '')} | {loaded} | {context} | {steps} | {cost} |")
    if analysis:
        lines += ["", "Rubric (reported, not gated):"]
        mark = {"pass": "pass", "fail": "**fail**"}
        lines += [f"- {mark.get(c['outcome'], c['outcome'])} {name}: {c['explanation']}"
                  for name, c in analysis["checks"].items()]
    if reasons:
        lines += ["", "Failures:", *[f"- {r}" for r in reasons]]
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--task", type=Path, required=True, help="task folder, e.g. lightcone-cli/snae-build")
    parser.add_argument("--agent-skills", type=Path, required=True, help="agent-skills checkout (plugin source)")
    parser.add_argument("--plugin", default="lightcone", help="plugin to install")
    parser.add_argument("--stack-ref", default="main", help="lightcone-cli SHA, branch or tag")
    parser.add_argument("--harness", choices=sorted(HARNESSES), required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--hooks", choices=["on", "off"], default="on")
    parser.add_argument("--analysis-model", default="claude-sonnet-5-5")
    parser.add_argument("--out", type=Path, default=Path("jobs"))
    args = parser.parse_args()
    task, out = args.task.resolve(), args.out.resolve()
    agent_skills = args.agent_skills.resolve()
    out.mkdir(parents=True, exist_ok=True)
    label = task.name

    sha = resolve_stack(args.stack_ref)
    pinned = pin_stack(task, out / "task" / task.name, sha)
    reasons: list[str] = []

    run_harbor(harbor_command(pinned, "oracle", out / "jobs", "oracle"), agent_skills, "reference solution")
    oracle = only_trial(read_trials(out / "jobs" / "oracle"), "reference solution")
    agent = analysis = None
    if not oracle["passed"]:
        reasons.append(f"reference solution: {oracle['error'] or 'reward below 1.0'} "
                       "(the task or the stack is broken, not the agent)")
    else:
        kwargs = agent_kwargs(args.harness, args.hooks == "on",
                              [f"plugin={args.plugin}", *HARNESS_TASK_KWARGS[args.harness]])
        cmd = harbor_command(pinned, HARNESSES[args.harness]["agent"], out / "jobs", "agent",
                             model=args.model, kwargs=kwargs)
        run_harbor(cmd, agent_skills, f"{args.harness} agent")
        agent = only_trial(read_trials(out / "jobs" / "agent"), "agent")
        if agent["error"]:
            reasons.append(f"agent: {agent['error']}")
        elif not agent["passed"]:
            reasons.append(f"agent: reward {agent['rewards'].get('reward')} < 1.0")
        if agent.get("trial"):
            agent["hook_context"] = hook_context_seen(out / "jobs" / "agent" / agent["trial"])
            analysis = analyze(out / "jobs" / "agent" / agent["trial"], task / "rubric.toml",
                               args.analysis_model, out / "analyze")
            if analysis is None:
                reasons.append("the rubric analysis failed")

    text = report(label, args, sha, oracle, agent, analysis, reasons)
    print(text)
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a") as fh:
            fh.write(text)
    runs = [agent] if agent else []
    record = {
        "kind": "big", "label": f"big/{label}", "task": label, "attempts": 1,
        "stack": sha, "oracle": oracle, "analysis": analysis,
        "runs": [run | {"passed": run["passed"] and not reasons} for run in runs],
    }
    (out / "results.json").write_text(json.dumps(
        {"harness": args.harness, "model": args.model, "hooks": args.hooks,
         "passed": not reasons, "tests": [record]}, indent=2) + "\n")
    sys.exit(0 if not reasons else 1)


if __name__ == "__main__":
    main()
