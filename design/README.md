# design

Schematics (xschem), their exported netlists and sizing notes.

| Path | What it is |
|---|---|
| `rcosc.sch` | Oscillator core: bias, thresholds, two comparators, latch, ramp driver, timing R and C, divide-by-two, enable. `sg13_lv` MOS and `rppd` resistors. No trim bank yet (issue #5). |
| `gen_rcosc.py` | Writes `rcosc.sch` from its net table and sizing table. |
| `netlist.sh` | Exports `rcosc.spice` through `klt netlist`; `--check` reports a stale netlist. |
| `rcosc.spice` | Exported netlist (`.subckt rcosc VDD VSS EN CLK_OUT`). Never edited by hand. |
| `sizing.md` | Topology, sizes and why, placeholder capacitor, layout allowance, resistor choice. |

Regenerate after a change: `python3 design/gen_rcosc.py && ./design/netlist.sh`
(needs `python3 sim/setup_env.py` once, which fetches the PDK's xschem symbols).
