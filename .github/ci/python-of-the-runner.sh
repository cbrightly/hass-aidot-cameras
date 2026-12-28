#!/usr/bin/env bash
# Put the Python a runner of our own keeps for this job on the PATH.
#
#   .github/ci/python-of-the-runner.sh 3.14
#
# actions/setup-python installs into /Users/runner on every Mac, whatever the runner's
# tool directory is, and that takes an administrator. The runner keeps its Pythons as
# that action lays them out, and starts every job with a fresh copy.
set -euo pipefail
for python in "$RUNNER_TOOL_CACHE"/Python/"$1".*/*/bin/python; do
  if [ -x "$python" ]; then
    dirname "$python" >> "$GITHUB_PATH"
    "$python" --version
    exit 0
  fi
done
echo "::error::this runner has no Python $1 in $RUNNER_TOOL_CACHE/Python"
exit 1
