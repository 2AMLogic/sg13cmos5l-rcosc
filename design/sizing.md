# Oscillator core: topology and sizes (issue #4)

Schematic stage. Simulated values are in `sim/rcosc-core/records/`; this note
gives the sizes and the reasons. No spec row is ratified (issue #1).

## Topology

`CHG` commands the ramp driver, which charges and discharges `CAP` through
`R_tim`. `CAP` moves between `VL = VDD/3` and `VH = 2 VDD/3`; two comparators
set and reset a latch. Both thresholds and both driver rails scale with the
supply, so the ideal period `2 R C ln2` does not depend on VDD. The delay does.
A divide-by-two follows the core, so `CLK_OUT` = core frequency / 2 and the
core runs at about 32 MHz for 16 MHz out.

**Why two comparators.** At 1.08 V one input stage cannot serve both
thresholds: `VH` (0.72 V) suits an NMOS pair and `VL` (0.36 V) a PMOS pair.

**Why the divider.** The two comparators have unlike delays (about 1.0 and
2.4 ns at `tt`). Without a divider that difference lands directly on the duty
cycle, against a 48 to 52 % draft row on a 62.5 ns period. The cost is that the
core period is halved, so the delay share is about twice what an undivided core
would show.

**Enable.** `EN = 0` clamps both bias nodes off, opens the threshold divider's
header, forces the latch to discharge `CAP` to 0 V and holds `CLK_OUT` low.
From a rising `EN`, `CAP` starts below `VL` and the latch is set.

## Sizes (um)

| Block | Devices | Size (W/L) | Why |
|---|---|---|---|
| Bias | `MBP1`, `MBP2` PMOS mirror | 8/1 | Constant-gm (beta-multiplier) cell, so tail current follows the supply weakly; 1 um L against channel-length modulation. |
| Bias | `MBN1`, `MBN2` | 3/1, m=1 and m=4; `RBIAS` rppd 1/40 | Sets the current. Picked to keep total current under the 120 uA draft row at typical. |
| Start-up | `MSTP` 0.3/20, `MSTN` 10/0.25, `MSTK` 0.5/0.5 | | `MSTN` must hold `ST` near 0 V once `NB` is up. A weaker version left `MSTK` partly on at `ss`, -40 C, 1.08 V: extra bias current and a 1.6 % periodic wobble of the period. |
| Thresholds | `RREF1..3` rppd 0.5/160 each; `MREF` 20/0.13 | | Three equal segments; a wide header keeps its drop small. `CVH`, `CVL` 100 fF. |
| High comparator | NMOS pair 8/0.25, PMOS load 6/0.25, tail 3/1 m=4 | | NMOS inputs for the 2/3 VDD common mode. |
| Low comparator | PMOS pair 16/0.25, NMOS load 3/0.25, tail 8/1 m=4 | | PMOS inputs for the 1/3 VDD common mode. |
| Comparator output | inverter 2/1 (NMOS/PMOS) on the low side, 1/2 on the high side | 0.13 L | The low side's trip point is moved down to shorten its slower edge. |
| Latch, divider, gates | | 0.13 L, W 1 to 3 | Minimum length. |
| Ramp driver | 2/4 then 6/12 | 0.13 L | On-resistance small against `R_tim`. |
| Output | 1/2 then 3/6 | 0.13 L | Drives 20 fF. |
| Timing resistor | `RTIM` rppd 1/133 | | Centres typical on 16 MHz. |

## Capacitors

- **Timing capacitor, placeholder:** `CTIM` = 400 fF, an ideal capacitor.
  [Decision record 0001](../spec/decision-records/0001-timing-capacitor.md)
  (issue #3, **proposed**, merged while this design was being simulated) names
  `cap_cmomi` with MINUS grounded and an assumed +/-25 % spread. The netlist and
  records here do not use it yet; swapping it in, crossing the assumed spread
  with the resistor and MOS corners, and re-recording is still to do.
- **Layout capacitance allowance:** `CLAY_CAP` = 50 fF on `CAP`, and 5 fF on
  each comparator internal node (`HO`, `HD`, `LO`, `LD`). These are
  allowances, not extracted values. Post-layout extraction replaces them.

The ideal capacitors have no corner, so no result here covers capacitor spread.

## Resistor choice

**rppd** for the timing resistor, the threshold divider and the bias resistor.
`rhigh` has about ten times the temperature drift, which one trim cannot
remove, and a wider corner spread. Figures: the `-resistor` record in
`sim/rcosc-core/records/`.

## Not covered

Trim bank (#5: see [decision record 0003](../spec/decision-records/0003-trim-bank.md), a separate netlist this note's figures do not include), the `cap_cmomi` device and its assumed spread, layout, mismatch, jitter, standby
current, and passive corners on the oscillator itself (`res_bcs`, `res_wcs`).

## What the first records show

Run `20261228-220645-a512430` (records `-regrade-*`, which supersede the
first grading of the same waveforms), `res_typ`, placeholder capacitor.

| Quantity | `mos_tt` 27 C 1.2 V | `mos_ss` -40 C 1.08 V | `mos_ss` 125 C 1.08 V |
|---|---|---|---|
| Delay share of the period | 15.55 % | 21.75 % | 17.72 % |
| Frequency change, 1.08 to 1.32 V | +4.77 % | +6.60 % (`ss`, -40 C) | +5.15 % (`ss`, 125 C) |
| of which delay | +4.00 % | +5.75 % | +4.68 % |

**Supply sensitivity is the open problem.** The draft row allows +/-2.5 % over
supply and temperature together with the code held (not ratified, issue #1).
The supply change alone spans about that much or more. The thresholds cancel as
intended (about -0.01 %) and the bias adds little (0.2 to 0.6 %); most of it is
delay that changes with VDD at constant bias. Lowering it needs less delay
(more current, against the 120 uA draft row) or delay compensation. This issue
measures it and does not fix it.

At typical: 16.08 MHz untrimmed, 105 uA at 25 C, duty 49.9 %, startup 27 ns.
