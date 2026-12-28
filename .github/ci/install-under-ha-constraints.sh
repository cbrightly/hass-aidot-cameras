#!/usr/bin/env bash
# Install the test dependencies the way Home Assistant installs an
# integration's requirements: under Home Assistant's own
# package_constraints.txt.
#
#   .github/ci/install-under-ha-constraints.sh <test plugin requirement> [pip arguments...]
#
# The test plugin pins one exact Home Assistant, and its fixtures are written
# against the versions that release pins. Left to itself pip takes the newest
# release of everything Home Assistant only gives a range for, which is a
# combination no install has. habluetooth 10.0.0 (2026-12-20) removed a
# function the plugin's Bluetooth fixture patches; Home Assistant 2026.10.4
# pins habluetooth 7.1.2, pip installed 10.0.1, and every test errored at
# setup on every pull request.
#
# The constraints file ships inside the homeassistant package. So the plugin
# is unpacked first, alone, to learn which Home Assistant it pins; that Home
# Assistant is unpacked, alone, for its constraints file; and then everything
# is resolved once, under it.
set -euo pipefail

if [ "$#" -lt 1 ]; then
  echo "usage: $0 <test plugin requirement> [pip arguments...]" >&2
  exit 2
fi
PLUGIN=$1
shift

pip install --no-deps "$PLUGIN"
HA=$(python - <<'PY'
from importlib.metadata import requires
import re

pins = [
    m.group(1)
    for r in requires("pytest-homeassistant-custom-component") or []
    if (m := re.fullmatch(r"homeassistant==([0-9][0-9A-Za-z.]*)", r.split(";")[0].strip()))
]
if len(pins) != 1:
    raise SystemExit(f"the test plugin pins {len(pins)} Home Assistant versions, expected 1: {pins}")
print(pins[0])
PY
)
pip install --no-deps "homeassistant==${HA}"
CONSTRAINTS=$(python - <<'PY'
import importlib.util
import pathlib

# Located without importing it: nothing Home Assistant needs is installed yet.
print(pathlib.Path(importlib.util.find_spec("homeassistant").origin).with_name("package_constraints.txt"))
PY
)
if [ ! -s "$CONSTRAINTS" ]; then
  echo "::error::homeassistant ${HA} has no package_constraints.txt at ${CONSTRAINTS}"
  exit 1
fi
echo "Home Assistant ${HA}; installing under ${CONSTRAINTS} ($(grep -c '==' "$CONSTRAINTS") pins)"
pip install -c "$CONSTRAINTS" "$PLUGIN" "$@"
