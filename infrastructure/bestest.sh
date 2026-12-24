#!/bin/sh
# The weather file that ASHRAE Standard 140 uses, for the tests that compare us with its published results.
# It comes from NREL's BESTEST-GSR and is not kept in this repository.
set -eu
to="$(dirname "$0")/../services/api/tests/data/bestest"
from=https://raw.githubusercontent.com/NatLabRockies/BESTEST-GSR
file=measures/bestest_building_thermal_envelope_and_fabric_load_reporting/tests/725650TYCST.epw
mkdir -p "$to"
curl -fsSL --retry 3 -o "$to/725650TYCST.epw" "$from/80c3f2e56a501da996676086573f4c7f29fe9c5c/$file"
echo "1d0402144460a26265555a18a9cdfe4f0f7d9b4f57d6194847af7959b518571f  $to/725650TYCST.epw" | { sha256sum -c - 2>/dev/null || shasum -a 256 -c -; }
