"""What run_hooks.py (the small tests) and run_task.py (the big test) share:
the harness table, the Harbor command, and how a trial is read back.

A trial's record, as both runners write it into results.json:
    task, trial, rewards, passed, problems, inconclusive, error, cost_usd,
    steps (the agent's steps in the trajectory, None if there is none),
    graded (False when the trial says nothing about the agent, for example a
    rate limit), started_at, finished_at, phases (seconds per phase),
    harbor_job (the id of the Harbor job that ran the trial)
"""

import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

# One agent class per harness, from plugin_agents.py. `kwargs` go to every
# run; `hooks_off` is the harness's own setting that turns every hook off,
# passed as the agent's native config (Harbor's `config` agent kwarg):
# Claude Code's documented `disableAllHooks` setting, and Codex's `hooks`
# feature flag (stable, on by default in Codex 0.179).
HARNESSES = {
    "claude": {
        "agent": "plugin_agents:ClaudeCodePlugin",
        "kwargs": [],
        "hooks_off": {"disableAllHooks": True},
    },
    "codex": {
        "agent": "plugin_agents:CodexPlugin",
        # Plugin hooks need a trust review before they run; this is the
        # documented switch for automation (e2e-hooks.mjs uses it too).
        "kwargs": ["dangerously_bypass_hook_trust=true"],
        "hooks_off": {"features": {"hooks": False}},
    },
}

# Errors before the agent starts say nothing about a hook or a skill. Harbor
# runs such a trial again (it deletes the failed trial first). Harbor's own
# table (harbor/models/trial/error_policy.py) marks these "not graded".
SETUP_ERRORS = (
    "EnvironmentStartTimeoutError",
    "SandboxBuildFailedError",
    "AgentSetupTimeoutError",
    "HealthcheckError",
    "AddTestsDirError",
    "DownloadVerifierDirError",
)
SETUP_RETRIES = 2

# The timed phases of a trial, as Harbor's result.json names them.
PHASES = ("environment_setup", "agent_setup", "agent_execution", "verifier")


def agent_kwargs(harness: str, hooks: bool, extra: list[str] = ()) -> list[str]:
    """The --ak values for one harness, with its hooks turned off if asked."""
    entry = HARNESSES[harness]
    kwargs = list(entry["kwargs"]) + list(extra)
    if not hooks:
        kwargs.append(f"config={json.dumps(entry['hooks_off'])}")
    return kwargs


def harbor_command(path: Path, agent: str, out: Path, job: str, model: str | None = None,
                   kwargs: list[str] = (), concurrent: int = 1) -> list[str]:
    """`harbor run` for one dataset or task, with the setup-error retries."""
    cmd = ["harbor", "run", "-p", str(path), "-a", agent]
    if model:
        cmd += ["-m", model]
    cmd += ["-e", "docker", "-o", str(out), "--job-name", job, "-n", str(concurrent), "-q", "-y",
            "--max-retries", str(SETUP_RETRIES)]
    for error in SETUP_ERRORS:
        cmd += ["--retry-include", error]
    for kv in kwargs:
        cmd += ["--ak", kv]
    return cmd


def run_harbor(cmd: list[str], agent_skills: Path, title: str) -> int:
    """Run Harbor with the plugin source and agent classes in reach. Return
    its exit status, which says nothing about the checks: the trials do."""
    env = {
        **os.environ,
        "AS_PLUGIN_SRC": str(agent_skills),
        "PYTHONPATH": os.pathsep.join(filter(None, [str(HERE), os.environ.get("PYTHONPATH")])),
    }
    print(f"::group::{title}", flush=True)
    print(" ".join(cmd), flush=True)
    status = subprocess.run(cmd, env=env).returncode
    print("::endgroup::", flush=True)
    return status


# GitHub masks a secret in the log only where its whole value appears, so a
# cut must not keep part of a key. A key is one word: any run of characters
# other than white space (a token can hold ".", "/", "+" or "=").
KEY_CHAR = r"\S"


def cut_head(text: str, size: int) -> str:
    """The first `size` characters of `text`, without a word that the cut splits."""
    if len(text) <= size:
        return text
    head = text[:size]
    return re.sub(f"{KEY_CHAR}+$", "", head) if re.match(KEY_CHAR, text[size]) else head


def cut_tail(text: str, size: int) -> str:
    """The last `size` characters of `text`, without a word that the cut splits."""
    if len(text) <= size:
        return text
    tail = text[-size:]
    return re.sub(f"^{KEY_CHAR}+", "", tail) if re.match(KEY_CHAR, text[-size - 1]) else tail


def short_error(message: str, head: int = 200, tail: int = 300) -> str:
    """Cut a trial's exception message to its start and the end of the failed
    command's output.

    Harbor words a failed command as "Command failed (exit N): <command>",
    then "stdout: <stdout>", then "stderr: <stderr>", and writes "None" for an
    empty stream. The cause (for example agy's AGY_ERROR line or a rate-limit
    record) is at the end of whichever stream holds it, so a plain head cut
    hides it. Prefer the stderr tail, else the stdout tail, on one line so it
    stays inside its list item in the summary. The tail can hold the end of a
    tool's output (an agent's JSON event stream), so no cut keeps part of a key.
    """
    first, sep, rest = message.partition("\nstdout: ")
    if not sep:
        return " ".join(cut_head(message, head + tail).split())
    stdout, _, stderr = rest.partition("\nstderr: ")
    text = cut_head(first.splitlines()[0], head) if first else ""
    for name, stream in (("stderr", stderr), ("stdout", stdout)):
        stream = stream.strip()
        if stream and stream != "None":
            return f"{text} ... {name} ends: {' '.join(cut_tail(stream, tail).split())}"
    return text


def agent_steps(trial_dir: Path) -> int | None:
    """The agent's own steps in the trial's ATIF trajectory, or None without one.

    A step is one entry with source "agent" (a model turn, with or without
    tool calls); the user's prompt and system messages do not count.
    """
    path = trial_dir / "agent" / "trajectory.json"
    try:
        steps = json.loads(path.read_text()).get("steps") or []
    except (OSError, ValueError):
        return None
    return sum(1 for step in steps if step.get("source") == "agent")


def phase_seconds(result: dict) -> dict[str, float]:
    """How long each phase of a trial took. A phase that did not start or did
    not finish is left out: it has no length."""
    seconds = {}
    for phase in PHASES:
        timing = result.get(phase) or {}
        start, end = timing.get("started_at"), timing.get("finished_at")
        if start and end:
            seconds[phase] = round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 1)
    return seconds


def harbor_job_id(job_dir: Path) -> str | None:
    """The id Harbor gave the job, or None when the job wrote no result."""
    path = job_dir / "result.json"
    return json.loads(path.read_text())["id"] if path.exists() else None


def read_trials(job_dir: Path) -> list[dict]:
    """Every trial Harbor recorded in one job folder, as a trial record."""
    trials = []
    harbor_job = harbor_job_id(job_dir)
    for result_path in sorted(job_dir.glob("*/result.json")):
        result = json.loads(result_path.read_text())
        if "task_name" not in result:
            continue
        trial_dir = result_path.parent
        details_path = trial_dir / "verifier" / "details.json"
        details = json.loads(details_path.read_text()) if details_path.exists() else {}
        rewards = (result.get("verifier_result") or {}).get("rewards") or {}
        error = result.get("exception_info")
        agent = result.get("agent_result") or {}
        trials.append(
            {
                "task": result["task_name"],
                "trial": trial_dir.name,
                "rewards": rewards,
                "passed": rewards.get("reward") == 1 and not error,
                "problems": details.get("problems", []),
                "inconclusive": details.get("inconclusive", False),
                "error": f"{error['exception_type']}: {short_error(error['exception_message'])}" if error else None,
                "cost_usd": agent.get("cost_usd"),
                "steps": agent_steps(trial_dir),
                # Harbor's own verdict (models/trial/error_policy.py).
                "graded": result.get("reward_valid"),
                "started_at": result.get("started_at"),
                "finished_at": result.get("finished_at"),
                "phases": phase_seconds(result),
                "harbor_job": harbor_job,
            }
        )
    return trials
