---
document_version: '0.3'
verifier:
  name: snae-build-verifier
  default_strategy: script
  strategies:
    script:
      type: script
      command: ./test.sh
  rubric:
    combine: weighted_sum
    dimensions:
      spec_valid:
        weight: 0.25
        source: script
      outputs_current:
        weight: 0.5
        source: script
      publication_ready:
        weight: 0.25
        source: script
  outputs:
    reward_text: /logs/verifier/reward.txt
    reward_json: /logs/verifier/reward.json
---

## verifier intent

Mirror lightcone-cli's own eval gate — `astra validate astra.yaml` and
`lc materialize --check` up to date with at least one result made — with
partial credit for how many of the planned results the agent actually got
to `ok` (read from `lc status --json`). `publication_ready` also asks for
what `lc publish` needs before it makes a project public: a license under
`[project]` in the committed `pyproject.toml`. It is read as `lc publish`
reads it, since lc has no offline check for it, and it must be the MIT
license that `instruction.md` names.

The seed declares no output `format`, which ASTRA 0.1 requires, so the
untouched seed is invalid and scores 0 on all three dimensions.

The verifier also records two unweighted facts about how the agent got
there, read from the ATIF trajectory Harbor syncs to `/logs/agent` before
verification: `agent_steps` and `skills_loaded` (a Skill tool call, or a
`SKILL.md` read by hand). They are absent when there is no trajectory, as
for the oracle, and never move `reward`, so outcome scores stay comparable
across runs that measure steps and runs that do not.

## trace analysis

`rubric.toml` beside `task.toml` is this task's rubric for
`harbor analyze`: how well the skills guided the agent, where `lc`, `astra`
or the sandbox tripped it up, its detours, and reward hacking. It lives
outside `tests/` and `environment/`, so the agent under test never sees it.
