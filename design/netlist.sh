#!/usr/bin/env bash
# Export design/rcosc.sch to design/rcosc.spice with `klt netlist` (never raw xschem).
#   ./design/netlist.sh          rewrite the committed netlist
#   ./design/netlist.sh --check  exit non-zero if the committed netlist is stale
# Needs the pinned PDK (python3 sim/setup_env.py).
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export PDK_ROOT="${PDK_ROOT:-$root/pdks/ihp-open-pdk}"
export PDK="${PDK:-ihp-sg13cmos5l}"
cd "$root/design"
exec klt netlist rcosc.sch -o rcosc.spice --block --relative-paths --backend local \
    --rcfile "$PDK_ROOT/$PDK/libs.tech/xschem/xschemrc" "$@"
