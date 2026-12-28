# cap_cmomi layout check (issue #3)

One `cap_cmomi` instance (`w=30u l=30u mmin=1 mmax=4 feed='double'`), drawn by
the PDK's own cell. It checks that the chosen device passes DRC and is
recognised by LVS. It is not the oscillator's timing capacitor: its size is set
by the design work.

## Results (2026-12-28)

| Check | Report | Result |
|---|---|---|
| `klt drc --deck sg13cmos5l` (curated) | `drc_curated.json` | `clean`, 20 rules checked; the report lists what the curated deck does not model |
| `klt drc --engine klayout` with the PDK's `ihp-sg13cmos5l.drc` | `drc_native.json` | 0 violations; klt grades the status `coverage_unknown` because it cannot count rules executed by a native deck |
| `klt lvs`, reference `W/L` = marker extents (30.01u / 31.2u) | `lvs_marker.json` | `match` |
| `klt lvs`, reference `W/L` = cell parameters (30u / 30u) | `lvs_schematic.json` | **`mismatch`** on `w_um`, `l_um` |
| PDK KLayout LVS runset, extraction | `pdk_runset_extracted.cir` | one `cap_cmomi`, `w=30.01u l=31.2u` |

LVS recognises the device, but extracts the recognition marker's bounding box,
which includes the feed pads. A reference netlist for LVS must therefore carry
the marker extents, while simulation must carry the cell parameters.
[klayout-tools#11789](https://github.com/2AMLogic/klayout-tools/issues/11789).

## Tool versions

- klt `0.10.15.dev615+ga14b44f11295` (the worker's build, not the pin in
  `../toolchain.json`, which requires only `drc` and was not used)
- KLayout application 0.30.12 (cell generation, native DRC, PDK runset);
  klt's `klayout` module 0.30.14 (curated DRC, klt extraction and LVS)
- PDK: IHP-Open-PDK `f7bca326`, the complete `ihp-sg13cmos5l` install in the
  shared store (`sim/setup_env.py` fetches model files only, not the cells)

## Reproduce

From the repo root, with `PDK_ROOT` at a complete install of that commit:

```
export PDK=ihp-sg13cmos5l
klayout -zz -r layout/cap_cmomi/gen_cap.py -rd out=$PWD/layout/cap_cmomi/cap_cmomi_30x30.gds
cd layout/cap_cmomi
klt drc cap_cmomi_30x30.gds --deck sg13cmos5l --format json -o drc_curated.json
klt drc cap_cmomi_30x30.gds --engine klayout --omit-deck-output --format json -o drc_native.json \
  --deck-file '$PDK_ROOT/ihp-sg13cmos5l/libs.tech/klayout/tech/drc/ihp-sg13cmos5l.drc'
klt lvs lvs_request_marker.json --format json -o lvs_marker.json
klt lvs lvs_request_schematic.json --format json -o lvs_schematic.json
klayout -b -r $PDK_ROOT/$PDK/libs.tech/klayout/tech/lvs/sg13cmos5l.lvs \
  -rd input=$PWD/cap_cmomi_30x30.gds -rd topcell=cap_cmomi_30x30 \
  -rd schematic=$PWD/ref_schematic.spice -rd report=/tmp/r.lvsdb \
  -rd target_netlist=/tmp/extracted.cir
```

The cell is generated with the standalone KLayout because `klt gen --pdk-pcell`
does not load this library
([klayout-tools#11790](https://github.com/2AMLogic/klayout-tools/issues/11790)).
The last command is used for extraction only; its compare result is not
evidence here.
