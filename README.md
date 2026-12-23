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
dashboard/       # the results page: every run over time, model against model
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
3. **hub** (off until `hub_org` is set): uploads the runs to Harbor Hub.
4. **report**: one table of all tests, and the artifact `harbor-results`.

On a pull request from a branch of the same repository, `pr-comment.yml` then
posts the results as one PR comment: pass, fail or skipped per test and
harness, the tested commit, and a link to the run. Each run updates the same
comment. The caller grants it `pull-requests: write`, and no other job gets
that permission. A pull request from a fork gets no comment, because its token
cannot write; its results stay on the run's Summary page.

`hooks: false` turns the plugin's hooks off, so the same tests run with and
without hooks (only the skill checks among the small tests). Each caller
passes its own commit for the side under test and only the model keys; the
header comment holds the callers. A task the big test runs pins lightcone-cli
with `ARG LIGHTCONE_COMMIT=` in `environment/Dockerfile`.

`claude_model` runs both tests with another Claude model, for example to
compare a new one. By hand: run `harbor-self.yml` with that input.

`weekly.yml` runs every test each Monday with agent-skills and lightcone-cli
main, and `compare.yml` compares it with the last weekly run: it warns when a
test that passed now fails, or when the agent took clearly more steps (the
first sign of a skill that is out of date with the CLI). `harbor-self.yml`
runs the workflow on this repository's own PRs; run it by hand to choose each
input.

## The results page

`dashboard/index.html` shows every run over time: pass rate, steps, time and
cost per model, one model against another, each test run by run, and a link to
each Actions run. It is one file with no dependencies. It loads `runs.json`
from beside it; the one in this folder is made-up sample data.

`history.yml` fills it. After each run it saves the run's numbers (no
transcript, no error text) as one small file on the `harbor-history` branch,
then publishes the page on GitHub Pages. It also picks up the runs of
agent-skills and lightcone-cli once an hour, so those repositories need no
change and no extra permission. Before the first publish, set Pages to
"GitHub Actions" in this repository's settings.

To look at the page with the real numbers on your own computer:

```
python3 agent-skills/history.py collect --history /tmp/history --repo LightconeResearch/lightcone-evals
mkdir /tmp/site && cp dashboard/index.html /tmp/site/
python3 agent-skills/history.py build --history /tmp/history --out /tmp/site/runs.json
python3 -m http.server -d /tmp/site
```

## Links to Harbor Hub

The upload to [Harbor Hub](https://docs.harborframework.com/harbor-hub/upload)
is ready but off. It starts when a caller has both:

- the variable `HARBOR_HUB_ORG`: the Hub organization that owns the runs
- the secret `HARBOR_API_KEY`: a Hub API key, which gives full access to its
  account, so use an account made for CI

Each cell of the PR comment then links to its Harbor run, and so does the
results page. An upload holds the full transcripts, without the files in which
`drop_secret_files.py` found a model key. It is private to the organization;
`hub_visibility: public` opens it to everyone.
