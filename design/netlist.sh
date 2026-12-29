#!/usr/bin/env bash
# Export design/*.sch to design/*.spice with `klt netlist` (never raw xschem).
#   ./design/netlist.sh          rewrite the committed netlists
#   ./design/netlist.sh --check  exit non-zero if a committed netlist is stale
# Needs the pinned PDK (python3 sim/setup_env.py).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PDK_ROOT="${PDK_ROOT:-$root/pdks/ihp-open-pdk}"
export PDK="${PDK:-ihp-sg13cmos5l}"
cd "$root/design"
for sheet in rcosc rcosc_trim trim_decode; do
    klt netlist "$sheet.sch" -o "$sheet.spice" --block --relative-paths --backend local \
        --rcfile "$PDK_ROOT/$PDK/libs.tech/xschem/xschemrc" "$@"
done
