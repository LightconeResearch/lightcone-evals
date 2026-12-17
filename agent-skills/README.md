# agent-skills hook checks

Live checks that the agent-skills plugin hooks fire in real agent sessions,
run on Harbor (LCR-298). This replaces agent-skills `scripts/e2e-hooks.mjs`
(LCR-300). The checks that need no model (`validate`, `test-hooks`, `smoke`)
stay in agent-skills.

## What is where

The hook specs stay in agent-skills, next to the hook scripts
(`tests/<plugin>.yaml`; the format is documented at the top of
`tests/astra.yaml`). This folder holds the rest:

```
run_hooks.py        # renders one Harbor task per spec test, runs it, reports
resolve_spec.mjs    # fills the spec's tool pins with agent-skills' own lib.mjs
plugin_agents.py    # Harbor agents that install the real plugin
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
  | `reward` | every check passed |

- **Retries.** A test with `attempts: N` runs again, up to N times, until it
  passes. A session is stochastic; real dispatch breakage fails every try.

## Run it

Only in GitHub CI, with the org secrets: `.github/workflows/hooks.yml`, which
agent-skills calls on its PRs (the header comment has the caller), and
`hooks-self.yml`, which runs it on this repository's PRs against agent-skills
main. Models on each PR: Haiku for Claude Code, gpt-5.4-mini for Codex.
Harbor is pinned to 0.28.0.

To look at the rendered tasks without running a model:

```
uv run --no-project --with pyyaml python agent-skills/run_hooks.py \
  --agent-skills ../agent-skills --harness claude --model x --out /tmp/hooks --render-only
```
