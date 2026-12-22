---
document_version: '0.3'
verifier:
  name: snae-end-to-end-local-verifier
  default_strategy: script
  strategies:
    script:
      type: script
      command: ./test.sh
  rubric:
    combine: weighted_sum
    dimensions:
      requests_declared:
        weight: 0.4
        source: script
      only_best_fit_made:
        weight: 0.3
        source: script
      too_small_machine_reported:
        weight: 0.3
        source: script
  outputs:
    reward_text: /logs/verifier/reward.txt
    reward_json: /logs/verifier/reward.json
---

## verifier intent

`snae-build` measures whether an agent can build everything. This task
measures whether it can size work, do only what was asked, and leave work
that does not fit. Each dimension is all or nothing:

- **requests_declared:** the three recipes declare one CPU and enough memory,
  in a form lc accepts (lc refuses `time_limit`). The verifier runs each
  recipe again to know its real peak; the reported peak must be within a
  factor of two of it. Nothing else in `astra.yaml` changed.
- **only_best_fit_made:** `lc status` finds `best_fit` ok and the other three
  results missing, and the commit that made `best_fit` has the seed's
  `scripts/` and `data/`.
- **too_small_machine_reported:** the report says that `bootstrap_intervals`
  (8 CPUs, 8 GB) does not fit the container (2 CPUs, 4 GB), and names both
  limits. `lc compute resources` shows them; `nproc` and `free` show the host.
