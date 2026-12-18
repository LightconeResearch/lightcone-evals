#!/bin/bash
# Generic hook-spec verifier. All logic is in verify.py; check.json (written
# by run_hooks.py) holds the test's expectations.
exec python3 -I /tests/verify.py
