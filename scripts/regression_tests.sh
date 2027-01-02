#!/usr/bin/env bash
# The tests before a build. What is on main passed them when it came there (ci.yml), so the same files need them only once.
set -euo pipefail
passed="$(gh api "repos/$GITHUB_REPOSITORY/actions/workflows/ci.yml/runs?head_sha=$GITHUB_SHA&event=push&status=success" \
  --jq .total_count)" || passed=0
if [[ "$passed" =~ ^[1-9][0-9]*$ ]]; then
  echo "These files have passed the tests already (ci.yml)."
else
  python scripts/run_tests.py
fi
