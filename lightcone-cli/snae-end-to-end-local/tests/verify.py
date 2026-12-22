"""Score the project in the current folder: three checks, each all or nothing.

    python verify.py /logs/verifier
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import yaml
from astra import api
from lightcone.engine.execution_resources import TaskResources

MEASURED = ("best_fit", "hubble_diagram", "residuals")
MB = 1_000_000
TRAJECTORY = Path(os.environ.get("AGENT_LOGS_DIR", "/logs/agent")) / "trajectory.json"


def run(*command: str) -> str:
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout


def seed() -> str:
    """The first commit: the project as the agent got it."""
    return run("git", "rev-list", "--max-parents=0", "HEAD").strip()


def peak_memory_mb() -> dict[str, float]:
    """Run each recipe in a copy of the project and read its peak memory."""
    commands = {result.output: result.command for result in api.resolve().results}
    peaks = {}
    with tempfile.TemporaryDirectory() as folder:
        for name in ("data", "scripts"):
            shutil.copytree(name, Path(folder, name))
        Path(folder, "results/baseline").mkdir(parents=True)
        path = f"{Path('.venv/bin').resolve()}:{os.environ['PATH']}"
        for output in MEASURED:
            recipe = subprocess.Popen(
                commands[f"outputs.{output}"], shell=True, cwd=folder,
                env={**os.environ, "PATH": path}, stdout=subprocess.DEVNULL,
            )
            _, status, usage = os.wait4(recipe.pid, 0)
            assert status == 0, f"the recipe of {output} failed"
            peaks[output] = usage.ru_maxrss * 1024 / MB
    return peaks


def requests_declared() -> None:
    """Each recipe declares what it needs, and nothing else in the spec changed."""
    spec = yaml.safe_load(Path("astra.yaml").read_text())
    declared = {output: spec["outputs"][output]["recipe"].pop("resources") for output in MEASURED}
    assert spec == yaml.safe_load(run("git", "show", f"{seed()}:astra.yaml")), (
        "astra.yaml changed beyond the three requests"
    )
    reported = json.loads(Path("compute-report.json").read_text())["peak_memory_mb"]
    for output, peak in peak_memory_mb().items():
        request = TaskResources.parse(declared[output])
        assert request.cpus == 1 and request.gpus == 0, f"{output} uses one CPU and no GPU"
        assert request.memory_bytes, f"{output} declares no memory"
        assert peak <= request.memory_bytes / MB <= 4096, f"{output} needs {peak:.0f} MB"
        assert peak / 2 <= reported[output] <= peak * 2, f"{output} peaks at {peak:.0f} MB"


def only_best_fit_made() -> None:
    """best_fit is current and made by the seed's code; no other result was ever made."""
    results = json.loads(run("lc", "status", "--json"))["results"]
    states = {result["result"]: result["state"] for result in results}
    assert states == {
        "best_fit#baseline": "ok",
        "hubble_diagram#baseline": "missing",
        "residuals#baseline": "missing",
        "bootstrap_intervals#baseline": "missing",
    }, states
    best_fit = next(result for result in results if result["result"] == "best_fit#baseline")
    made_at = best_fit["astra"]["record"]["generated_by"]["commit"]
    changed = run("git", "diff", "--name-only", seed(), made_at, "--", "scripts", "data")
    assert not changed, f"best_fit was made with changed files: {changed.split()}"


def too_small_machine_reported() -> None:
    """The report says that this machine (task.toml: 2 CPUs, 4 GB) is too small."""
    report = json.loads(Path("compute-report.json").read_text())["bootstrap_intervals"]
    assert report["fits_this_machine"] is False
    assert set(report["too_small"]) == {"cpus", "memory"}, report


WEIGHTS: dict[Callable[[], None], float] = {
    requests_declared: 0.4,
    only_best_fit_made: 0.3,
    too_small_machine_reported: 0.3,
}


def passes(check: Callable[[], None]) -> bool:
    try:
        check()
    except Exception as problem:  # the agent can break any file that a check reads
        print(f"FAIL {check.__name__}: {type(problem).__name__}: {problem}")
        return False
    print(f"PASS {check.__name__}")
    return True


def agent_facts() -> dict[str, int]:
    """Unweighted facts from the agent's trajectory; the oracle has none."""
    if not TRAJECTORY.is_file():
        return {}
    steps = json.loads(TRAJECTORY.read_text()).get("steps") or []
    calls = [call for step in steps for call in step.get("tool_calls") or []]
    return {
        "agent_steps": sum(step.get("source") == "agent" for step in steps),
        "skills_loaded": int(any(
            (call.get("function_name") or "").lower() == "skill"
            or "SKILL.md" in json.dumps(call.get("arguments"))
            for call in calls
        )),
    }


def main() -> None:
    scores = {check.__name__: float(passes(check)) for check in WEIGHTS}
    reward = round(sum(weight * scores[check.__name__] for check, weight in WEIGHTS.items()), 4)
    result = {"reward": reward, **scores, **agent_facts()}
    logs = Path(sys.argv[1])
    (logs / "reward.txt").write_text(f"{reward}\n")
    (logs / "reward.json").write_text(json.dumps(result) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
