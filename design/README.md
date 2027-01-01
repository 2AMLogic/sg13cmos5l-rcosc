# design

Schematics (xschem), their exported netlists and sizing notes.

| Path | What it is |
|---|---|
| `rcosc.sch` | Oscillator core: bias, thresholds, two comparators, latch, ramp driver, timing R and C, enable. `sg13_lv` MOS and `rppd` resistors. Fixed `cap_cmomi` timing capacitor (PLUS on CAP, MINUS on VSS). |
| `gen_rcosc.py` | Writes `rcosc.sch` from its net table and sizing table. |
| `rcosc_trim.sch`, `trim_decode.sch` | The #4 core (still with its divide-by-two, not yet moved to the #18 core) with the switched `cap_cmomi` trim bank in place of the fixed capacitor, and the 9-bit code decoder ([decision record 0003](../spec/decision-records/0003-trim-bank.md), proposed). |
| `gen_trim.py` | Writes both from the bank's sizes. |
| `netlist.sh` | Exports the three `.spice` netlists through `klt netlist`; `--check` reports a stale one. |
| `*.spice` | Exported netlists (`rcosc VDD VSS EN CLK_OUT`; `rcosc_trim` adds `FINE0..3` and `SEL1..23`, driven by `trim_decode` from `TRIM[8:4]`, with `FINEb = TRIMb`). Never edited by hand. |
| `sizing.md` | Topology, sizes and why, metal timing capacitor, layout allowance, resistor choice. |

Regenerate after a change: `python3 design/gen_rcosc.py && python3 design/gen_trim.py && ./design/netlist.sh`
(needs `python3 sim/setup_env.py` once, which fetches the PDK's xschem symbols).

To simulate the core at nominal capacitance, include the PDK’s `cornerCAP.lib cap_typ` section, load `cap_cmomi.osdi` and define `.param cap_scale=1`. The core bench supplies these inputs.
