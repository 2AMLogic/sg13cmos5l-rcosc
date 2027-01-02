# Oscillator core: topology and sizes (issues #4, #18, #19, #25, #52)

Schematic stage. Simulated values are in `sim/rcosc-core/records/`; this note
gives the sizes and the reasons. No spec row is ratified (issue #1).

## Topology

`CHG` commands the ramp driver, which charges and discharges `CAP` through
`R_tim`. `CAP` moves between `VL = VDD/3` and `VH = 2 VDD/3`; two comparators
set and reset a latch. Both thresholds and both driver rails scale with the
supply, so the ideal period `2 R C ln2` does not depend on VDD. The delay does.
The core runs at 16 MHz and `CLK_OUT` is the latch output `CHG`, buffered.

**Why two comparators.** At 1.08 V one input stage cannot serve both
thresholds: `VH` (0.72 V) suits an NMOS pair and `VL` (0.36 V) a PMOS pair.

**Why no divider (issue #18).** The #4 core ran at about 32 MHz into a
divide-by-two, which fixed the duty cycle at 50 % but made the delay about
twice as large a share of the period. Without the divider the share, and most of
the supply sensitivity with it, is much smaller. The price is that the unlike
delays of the two comparators (about 0.9 and 3.3 ns at `tt`) and their offsets
now land on the duty cycle; see below. `SIZING["divide"] = 2` in
`gen_rcosc.py` rebuilds the divided form.

**Enable.** `EN = 0` clamps both bias nodes off, opens the threshold divider's
header, forces the latch to discharge `CAP` to 0 V and holds `CLK_OUT` low (`CHG` is forced low).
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
| Latch, gates | | 0.13 L, W 1 to 3 | Minimum length. |
| Ramp driver | 2/4 then 6/12 | 0.13 L | On-resistance small against `R_tim`. |
| Output | 1/2 then 3/6 | 0.13 L | Drives 20 fF. |
| Timing resistor | `RTIM` rppd 1/287.7 | | Unchanged from #18, so the capacitor change is the only one. |

## Capacitors

- **Timing capacitor.** `XCTIM` is one `cap_cmomi`, W = 15.13 µm, L = 24.36 µm,
  with a double feed from Metal1 to Metal4. PLUS connects to CAP and MINUS to VSS.
  The 29 × 17 tiles and feed term give 404.101 fF in the pinned nominal model.
  The PDK PCell at these parameters draws a 26.16 × 15.77 µm bounding box
  ([geometry record](../sim/rcosc-core/records/20261230-035038-0df6b59-cap-inputs.md)).
  Measured results are under "Metal timing capacitor" below.
- **Variation.** The core bench multiplies only the MoM instance by
  `k × (1 + TC × (T − 25 °C))`, with k = 0.75, 1 or 1.25 and TC = ±100 ppm/K.
  Both figures are the assumptions of [decision record 0001](../spec/decision-records/0001-timing-capacitor.md),
  not PDK corners: the PDK's three capacitor sections load one model.
- **Layout capacitance allowance:** `CLAY_CAP` = 50 fF on `CAP`, and 5 fF on
  each comparator internal node (`HO`, `HD`, `LO`, `LD`). These are
  allowances, not extracted values. Post-layout extraction replaces them.

## Resistor choice

**rppd** for the timing resistor, the threshold divider and the bias resistor.
`rhigh` has about ten times the temperature drift, which one trim cannot
remove, and a wider corner spread. Figures: the `-resistor` record in
`sim/rcosc-core/records/`.

## Not covered

The trim bank is a separate, divided oscillator with its own resistor and
switched MoM array. Its coverage record applies to that circuit. [Decision
record 0003](../spec/decision-records/0003-trim-bank.md) describes the bank.
Issue #23 tracks its move to this core. Layout extraction, passive mismatch
and standby current remain open.

The jitter estimate on this core (#52) is 47.42 ps RMS period jitter of
`CLK_OUT`, with a 95 % interval of 40.77 to 53.25 ps over 8 seeds of 32
periods each
([record](../sim/noise-bench/records/20270102-022454-6884b4d.md)). It is one
nominal point: `mos_tt`, `res_typ`, 27 °C, 1.2 V, 20 fF load, and `cap_cmomi`
at `cap_typ` with `cap_scale` = 1. It is exploratory and grades no spec row.
The earlier 48.43 ps (#20) is historical: it was taken with the ideal
capacitor.

## Choice against supply sensitivity (issue #18)

The historical #18 measurements used `res_typ` and an ideal 400 fF capacitor. `df` is
`f(1.32 V) - f(1.08 V)` over `f(1.2 V)`; "worst" is over `mos_tt` 27 C and
`mos_ss` -40 and 125 C. Area is drawn gate area plus resistor body area, not a
layout area.

| Option | worst `df` | I(VDD), tt 27 C 1.2 V | area (um2) | Record |
|---|---|---|---|---|
| #4 core (baseline) | 6.59 % | 105.8 uA | 532 | `-options`, `-verify` |
| comparator tail x1.5 / x2 | 6.29 / 6.09 % | 135.3 / 164.4 uA | 555 / 578 | `-options` |
| threshold compensation 0.1 / 0.2 / 0.3 x bias | 6.49 / 6.35 / 6.11 % | 106.6 / 107.3 / 107.9 uA | 553 / 577 / 608 | `-options` |
| **no divider (chosen)** | **4.58 %** | **96.2 uA** | **683** | `-verify` |

- A faster comparator gains little for much current, past the 120 uA draft row.
- Compensation (mirrored bias current offsetting `VL` and `VH`) helps `mos_tt`
  and `ss` 125 C but hardly `ss` -40 C, and because the bias current varies with
  corner and temperature it spreads the frequency: at 0.3 x, `ss` runs from
  13.5 MHz (-40 C) to 18.1 MHz (125 C). The option sources stay in the
  generator, sized zero.
- Removing the divider lowers `df` at all 15 corner and temperature points and
  lowers current. It costs resistor area.

The `-options` record re-sized `RTIM` per option to the baseline's period at one
typical point. The chosen option was not in that run; it was compared on the
larger `-verify` grid (five MOS corners, -40/27/125 C, 1.08/1.20/1.32 V).

Delay share of the period, baseline / chosen:

| Point | 1.08 V | 1.20 V | 1.32 V |
|---|---|---|---|
| `mos_tt` 27 C | 17.69 / 11.22 % | 15.55 / 9.59 % | 13.94 / 8.37 % |
| `mos_ss` -40 C | 21.75 / 14.22 % | 18.58 / 11.67 % | 16.46 / 10.09 % |
| `mos_ss` 125 C | 17.72 / 11.18 % | 15.31 / 9.28 % | 13.52 / 7.87 % |

What got worse, or is not known:

- **Duty cycle** spans 47.91 to 49.86 % (baseline 49.86 to 49.94 %). The one
  point below the draft row's 48 % is `mos_ff` 125 C 1.32 V. The #18 comparison
  used nominal devices within each corner.
- **Settling after enable** (to within +/-5 %) at -40 C, 1.08 V takes 98 to
  114 ns (baseline 25 to 40 ns). The first edge itself comes slightly sooner.
- **Jitter** was not simulated on either core. A slope half as steep at each
  threshold is expected to raise it.
- At hot, fast, high-supply points a comparator trips **before** `CAP` reaches
  its threshold: offset outweighs delay, and no delay share exists there
  (7 of 45 points, 2 of 45 in the baseline). Issue #25 measures duty and frequency
  spread at these seven points under local MOS mismatch.
- Supply sensitivity is reduced, not removed.

With the ideal capacitor this core measured 16.08 MHz untrimmed, 96 µA and 49% duty at 27 °C.

## Duty cycle and MOS mismatch (issues #25, #52)

We retained the undivided sizing to measure the margin available before any
comparator retuning. The figures in the next two paragraphs are of the
committed core with the MoM timing capacitor (issue #52).
[Per-point results and mismatch settings](../sim/rcosc-core/records/20270101-221134-b5b2a98-mismatch.md)

At typical supply and temperature in `mos_tt`, the driver turns 0.87 ns after
the high-threshold crossing and 3.27 ns after the low one. The buffered latch
output is high for 49.02% of the period. At `mos_ff`, 125 °C, 1.32 V, CAP
stays at least 14.2 mV below the moving high threshold in the settled window.
Duty falls to 47.915%, below the proposed R8 floor of 48%. Nominal duty runs
from 47.92 to 49.86% over the 45 points, and seven of them turn early.

At that same point, 32 local MOS mismatch draws spanned 47.362–48.632% duty
and 15.851–17.091 MHz. All 32 settled, and 26 had at least one cycle below
48%. Each of the seven nominal early-turn points had at least one draw below
48%. The highest observed duty was 49.292%, within the proposed 52% ceiling.
The worst supply-frequency change on the 45-point nominal grid is 4.57%.
These measurements use `res_typ`, the MoM capacitor at its nominal value, and
a 20 fF output load. Only local MOS variation is sampled: the PDK capacitor
model has no mismatch, so the draws say nothing about capacitor spread.

**Historical, ideal 400 fF capacitor (issue #25).** The same seeds on the
earlier core gave 47.913% nominal duty at `mos_ff`, 125 °C, 1.32 V, and
47.360–48.630% duty and 15.967–17.215 MHz over the 32 draws there, 26 of them
with a cycle below 48%. The highest observed duty was 49.290% and the worst
supply-frequency change 4.58%, versus 6.59% for the divided core. The record
above supersedes these figures because the timing capacitor changed. At that
point duty rose by 0.002 percentage points and the mean draw frequency fell
by 0.72%.
[Earlier record](../sim/rcosc-core/records/20261230-035641-cbd8797-mismatch.md)

## Metal timing capacitor (issue #19)

All figures are `CLK_OUT` frequencies from schematic simulation, so comparator
delay is included. The capacitor factor k and the temperature coefficient are
the assumed figures of decision record 0001.
[Capacitor record](../sim/rcosc-core/records/20270101-175535-ad47a00-cap.md)

- **Centre.** At `mos_tt`, `res_typ`, 27 °C, 1.20 V and k = 1 the core runs at
  15.9654 MHz, 0.216% below 16.000 MHz. The capacitor was drawn at 404.1 fF
  rather than 400 fF to bring the ideal-capacitor core's 16.08 MHz down to
  16 MHz. The resistor is unchanged.
- **Change from the ideal capacitor.** −0.712% at that point, and between
  −0.724% and −0.695% over the 45 supply, temperature and MOS points. The model
  gives 404.1 fF where the ideal capacitor was 400 fF, and adds series
  resistance and inductance. Simulation cannot show coupling from the timing
  node to substrate or to other wires: the model's substrate branch is on the
  grounded MINUS side. That needs layout extraction.
- **Untrimmed spread.** Over five MOS corners, three resistor sections and
  k = 0.75, 1 and 1.25 at 25 °C and 1.20 V, the core runs from 11.93 to
  22.30 MHz.
- **Trim range needed.** Reaching 16 MHz at every one of those points takes
  0.659 to 1.614 times the drawn 404.1 fF (about 266 to 652 fF, 2.45:1), with
  this resistor and the 50 fF allowance unchanged. Code headroom comes on top.
  The #5 bank has not been simulated on this core. By the figures in its
  decision record (383 units at about 2.0 fF when off, 150 fF of bank wiring)
  it presents about 0.9 pF at code 0, above the most this core needs, so it
  cannot be attached to this resistor as it is. Issue #23 re-sizes the
  resistor and sweeps the bank on this core.
- **Temperature coefficient.** With −100 and +100 ppm/K the frequency at
  125 °C and 1.20 V (`mos_tt`) is 16.045 and 15.820 MHz. Over supply and
  temperature together, at nominal passives and against the same corner at
  25 °C and 1.20 V, the untrimmed core moves between −3.29% and +2.99%. Most
  of that is supply. The proposed R6 bound is ±2.5% after trim; it is not
  ratified, and nothing is graded against it here.
- **Little else moved.** Typical current is 96.2 µA and duty 49.02%, as with
  the ideal capacitor. The worst supply change is 4.57%, against 4.58%.
