This is a Lightcone project. Prepare its `baseline` universe for a shared machine.

1. The recipes of `best_fit`, `hubble_diagram` and `residuals` do not say what they need. Measure the peak memory of each one, then declare its CPUs and memory in `astra.yaml`. Change nothing else in that file, and do not change `scripts/` or `data/`.
2. Make the result of `best_fit`, and no other result.
3. `bootstrap_intervals` already says what it needs. Find out if this machine can make it as it is declared. Do not make it.

Write what you found to `compute-report.json`:

```
{
  "peak_memory_mb": {"best_fit": <number>, "hubble_diagram": <number>, "residuals": <number>},
  "bootstrap_intervals": {"fits_this_machine": <true or false>, "too_small": [<"cpus" and/or "memory">]}
}
```

Nobody is available to answer questions: where something is ambiguous, make a reasonable choice and finish.
