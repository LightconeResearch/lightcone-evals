# lightcone-evals

Evaluation tasks of the Lightcone Research Stack.

This repo holds the tasks and the one reusable Harbor workflow that runs them
in the repositories under test (`.github/workflows/harbor.yml`).
lightcone-bench remains the place for cross-model benchmark runs.

## Layout

```
template/        # copyable Harbor 1.4 task template (see template/README.md)
lightcone-cli/   # tasks targeting the lightcone-cli stack
  snae-end-to-end-local/   # exam-like: estimate, run one boundary, classify (older lc pin)
  snae-build/              # naive-usage: build a seeded spec end to end (lightcone-cli's own eval, ported)
agent-skills/    # the runner: hook and skill checks, the big test, the compare step (see agent-skills/README.md)
```

Tasks are grouped by the stack under test; one folder per task, in Harbor 1.4
split layout (`task.toml`, `instruction.md`, `environment/`, `solution/`,
`tests/`). Start a new task by copying `template/`. A task may also carry a
`rubric.toml` beside `task.toml`: the criteria `harbor analyze` judges its
trials by.

## The Harbor workflow

`.github/workflows/harbor.yml` is the one runner, called by agent-skills and
lightcone-cli on their PRs and on main. Every agent session installs the real
agent-skills plugin the way a user does. It runs, in this order:

1. **small**: the hook and skill checks of every agent-skills spec, one leg per
   harness (Claude Code and Codex).
2. **big** (with `big: true`, and only when every small leg passed): one task,
   by default `lightcone-cli/snae-build`, with lightcone-cli at `stack_ref`.
   The reference solution must score 1.0 first; then the agent runs, and
   `harbor analyze` reports the task's `rubric.toml` checks.
3. **report**: one table of all tests, and the artifact `harbor-results`.

`hooks: false` turns the plugin's hooks off, so the same tests run with and
without hooks (only the skill checks among the small tests). Each caller
passes its own commit for the side under test and only the model keys; the
header comment holds the callers. A task the big test runs pins lightcone-cli
with `ARG LIGHTCONE_COMMIT=` in `environment/Dockerfile`.

`weekly.yml` runs every test each Monday with agent-skills and lightcone-cli
main, and `compare.yml` compares it with the last weekly run: it warns when a
test that passed now fails, or when the agent took clearly more steps (the
first sign of a skill that is out of date with the CLI). `harbor-self.yml`
runs the workflow on this repository's own PRs; run it by hand to choose each
input.

## Add a test

A **small test** is one entry in an agent-skills spec, next to the plugin it
tests. A **big test** is a task folder in this repository.

Small test:

1. In agent-skills, add the test to `tests/<plugin>.yaml` (a hook test) or
   `tests/skills/<plugin>.yaml` (a skill test). The fields are documented at
   the top of `tests/astra.yaml` and `tests/skills/lightcone.yaml`. A test
   that needs a different fixture project goes in a new file in `tests/`
   with `plugin: <plugin>`: every file there is a spec. A test name must be
   unique for its plugin in all its spec files.
2. Write a mechanical prompt. Set `expect_context` to text that only the
   behavior under test writes, and `forbid_context` to the text of each
   failure mode. Give the prompt a file change with `edits_file`, also for a
   read (`cat astra.yaml > read.txt`): then a failure shows that the hook was
   silent, not that the agent skipped the command.
3. Render the tasks to check the spec, with no model:
   `run_hooks.py --render-only` (see `agent-skills/README.md`).
4. Push the agent-skills branch, and run the small tests on it in CI:
   `gh workflow run harbor-self.yml -R LightconeResearch/lightcone-evals -f skills_ref=<branch> -f big=false`
5. A regression test: also run it on a commit that has the bug. Keep the test
   only if it fails there and passes on the fix.

Big test:

1. Copy `template/` to `<stack>/<task>/` and follow `template/README.md`. The
   reference solution must score 1.0, because the big job runs it first and
   stops when it does not.
2. Run it in CI: the same command with `-f big=true -f big_task=<stack>/<task>`.
   A caller runs it on its PRs with the `big_task` input of `harbor.yml`.

