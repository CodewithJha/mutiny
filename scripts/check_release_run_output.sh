#!/usr/bin/env bash
# Verify the offline sample campaign's output before replaying its findings.
set -euo pipefail

output="$1"
if grep -Fq "Execution mode: local + Hosted sync" "$output"; then
  echo "Release gate: --no-hosted unexpectedly selected Hosted sync" >&2
  exit 1
fi
if ! grep -Fq "Execution mode: local" "$output"; then
  echo "Release gate: missing local execution mode" >&2
  exit 1
fi
if ! grep -Fq "✓ regression → " "$output"; then
  echo "Release gate: missing saved regression output" >&2
  exit 1
fi
