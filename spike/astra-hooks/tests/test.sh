#!/bin/bash
# Hook-dispatch verifier. Reads the raw session files the harness wrote under
# /logs/agent (Claude: sessions/projects/**/*.jsonl; Codex: sessions/**/rollout-*.jsonl)
# and records one named 0/1 fact per check. No model is involved.
set +e
LOGS=/logs/verifier; mkdir -p "$LOGS"
TRACE=$(find /logs/agent -name '*.jsonl' -type f -exec cat {} + 2>/dev/null)
has() { printf '%s' "$TRACE" | grep -qF -- "$1" && echo 1 || echo 0; }
edited=$(tail -n 3 /app/astra.yaml | grep -qF '# e2e-touch' && echo 1 || echo 0)
session_start=$(has 'E2E fixture')
post_tool_use=$(has 'ASTRA validation passed')
# lightcone plugin's own SessionStart hook: any of its messages proves it ran
lightcone_session_start=$(has 'Lightcone CLI')
degraded=0
for m in 'Could not run' 'is not installed' 'not validated' 'validation FAILED'; do
  [ "$(has "$m")" = 1 ] && degraded=1
done
find /logs/agent -name '*.jsonl' -type f > "$LOGS/trace-files.txt" 2>&1
printf '{"file_edited": %s, "session_start_context": %s, "post_tool_use_context": %s, "degraded_marker": %s, "lightcone_session_start": %s}\n' \
  "$edited" "$session_start" "$post_tool_use" "$degraded" "$lightcone_session_start" > "$LOGS/reward.json"
cat "$LOGS/reward.json"
exit 0
