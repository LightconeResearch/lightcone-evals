# agent-skills hook and skill checks

Live checks that the agent-skills plugin hooks fire, and that the plugin
skills load for the right prompts, in real agent sessions, run on Harbor
(LCR-298). This replaces agent-skills `scripts/e2e-hooks.mjs`
(LCR-300). The checks that need no model (`validate`, `test-hooks`, `smoke`)
stay in agent-skills.

## What is where

The specs stay in agent-skills, next to what they test: hook specs in
`tests/<plugin>.yaml` (the format is documented at the top of
`tests/astra.yaml`) and skill-trigger specs in `tests/skills/<plugin>.yaml`
(documented at the top of `tests/skills/lightcone.yaml`). This folder holds
the rest:

```
run_hooks.py        # the small tests: one Harbor task per spec test, runs it, reports
run_task.py         # the big test: one existing task, reference solution first, then the agent
harbor_runs.py      # what both share: harness table, Harbor command, trial records
compare.py          # merges all results and compares them with the last run's
pr_comment.py       # writes the results as the PR comment that pr-comment.yml posts
history.py          # saves each run's numbers for the results page (history.yml)
check_key.sh        # fails a leg whose harness has no model key
resolve_spec.mjs    # fills the spec's tool pins with agent-skills' own lib.mjs
plugin_agents.py    # Harbor agents that install the real plugin
drop_secret_files.py  # removes any job file that holds a model key, before upload
test_*.py           # unit tests of the helpers (no model, no key)
hook-task/          # the generic hook task: image, task.toml, verifier
```

- **Agent classes.** `PluginAgentMixin` uploads the plugin marketplace from an
  agent-skills checkout (`$AS_PLUGIN_SRC`) and reads the test config.
  `ClaudeCodePlugin` and `CodexPlugin` each add the marketplace and install
  the plugin with the harness's own CLI. Harbor rewrites Codex's
  `config.toml` before each run, which turns the plugin off, so
  `CodexPlugin` puts the marketplace and plugin entries back. `--skill`
  stays the "skills only" mode (SKILL.md files, no hooks).
- **Generic task.** For each spec test, `run_hooks.py` copies `hook-task/`
  and fills in the prompt, the fixture project, the setup commands, the
  stubs and the checks. The image keeps one TMPDIR for the session, so a
  hook's leftover state can be checked.
- **Checks.** The verifier reads the raw session files under `/logs/agent`
  and writes one named 0/1 value per check to `reward.json`:

  | check | 1 means |
  |---|---|
  | `session_start_context` / `post_tool_use_context` | the hook's `expect_context` marker is in the session trace |
  | `degraded_marker` | a `forbid_context` marker IS in the trace (bad) |
  | `file_edited` | the agent edited `edits_file`, so the hook had its chance |
  | `tmp_state` | `expect_tmp_file` is in the session's TMPDIR and `forbid_tmp_file` is not |
  | `stub_call` | a stub log line contains `expect_stub_call` |
  | `skill_loaded` | the agent loaded the `expect_skill` skill |
  | `forbidden_skill` | the agent loaded a `forbid_skill` skill (bad) |
  | `reward` | every check passed |

  A skill counts as loaded when the agent calls the harness's Skill tool
  with its name (Claude Code), or when a tool call names the skill's
  `SKILL.md` and its output holds the file's `name: <skill>` line, so the
  text reached the agent (Codex has no Skill tool; it reads the file). A
  call that only lists or finds the file does not count. The skill checks read the tool calls in
  the ATIF trajectory that Harbor writes to `/logs/agent/trajectory.json`
  before verification; without a trajectory the test fails.

- **Retries.** A test with `attempts: N` runs again, up to N times, until it
  passes. A session is stochastic; real dispatch breakage fails every try.
- **Public output.** The CI log and the job artifact of a public repository
  can be read by any signed-in GitHub user. GitHub masks a key in the log
  only where its whole value appears, so no cut in the report keeps part of
  a word that could be a key. GitHub does not look inside artifacts, so
  `drop_secret_files.py` removes each job file whose contents or path hold a
  model key before the upload, names the file and the variable (never the
  value), and the leg fails. It also removes every link, FIFO and other entry
  that is not a readable regular file, so the upload stays inside the job
  folder. If the scan does not finish, nothing is uploaded.

## Run it

Only in GitHub CI, with the org secrets: `.github/workflows/harbor.yml`, which
agent-skills and lightcone-cli call on their PRs (the header comment has the
callers), and `harbor-self.yml`, which runs it on this repository's PRs
against agent-skills main and lightcone-cli main (or, by hand, with any
`skills_ref`, `stack_ref`, `big`, `hooks` and `compare`). Models on each PR: Haiku for Claude Code, gpt-6-luna for Codex (the
models agent-skills' own e2e legs pin; on gpt-5.4-mini, Codex loaded the
expected skill in 4 of 8 skill tests, on gpt-6-luna in 8 of 8). Harbor is
pinned to 0.28.0. Harbor runs a trial again, up to 2 times, when it failed
before the agent started (a setup timeout, for example).

To look at the rendered tasks without running a model:

```
uv run --no-project --with pyyaml python agent-skills/run_hooks.py \
  --agent-skills ../agent-skills --harness claude --model x --out /tmp/hooks --render-only
```

`--kind hooks` or `--kind skills` runs one kind only; `--spec <plugin>` one
plugin.
