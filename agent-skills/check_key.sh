#!/bin/bash
# Fail a leg whose harness has no model key: a forgotten key must not
# silently green the check. The keys are read from the environment.
case "$1" in
    claude)
        [ -n "$ANTHROPIC_API_KEY$CLAUDE_CODE_OAUTH_TOKEN" ] \
            || { echo "::error::The claude leg needs ANTHROPIC_API_KEY or CLAUDE_CODE_OAUTH_TOKEN"; exit 1; } ;;
    codex)
        [ -n "$OPENAI_API_KEY" ] \
            || { echo "::error::The codex leg needs OPENAI_API_KEY"; exit 1; } ;;
    *)
        echo "::error::unknown harness '$1'"; exit 1 ;;
esac
