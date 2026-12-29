# SG13CMOS5L trimmed 16 MHz RC oscillator: target specification

**Status: proposed**

Not ratified. No result may be graded as meeting or missing this specification
yet. Reasons and open items are in
[decision record 0002](decision-records/0002-target-spec.md). All bounds apply
to the extracted post-layout netlist; schematic results are reported as such.

Interface: `VDD`, `VSS`, static `EN` (high = run), static `TRIM` word,
`CLK_OUT`. With `EN` low the oscillator stops and `CLK_OUT` is low (R13).

## 1. Table

`OPEN` means no number is proposed. `—` means the column does not apply.
The load is the capacitance on `CLK_OUT`. Corner sets are defined in section 2.
"Corner" denotes a deterministic sweep and "MC" denotes the Monte Carlo
campaign in section 2. The nominal `CLK_OUT` frequency (`f_nom`) is 16 MHz
for the target tier and 32 MHz for the optional stretch tier. Calibrate and
evaluate each tier separately using its own nominal frequency and saved code.

| ID | Parameter | Min | Typ | Max | Test condition | Load | Corners | Checked by |
|---|---|---|---|---|---|---|---|---|
| R1 | Supply `VDD` | 1.08 V | 1.2 V | 1.32 V | range for every row | — | — | — |
| R1t | Junction temperature | −40 °C | 25 °C | 125 °C | range for every row | — | — | — |
| R2 | Output frequency after trim (see R5) | 15.92 MHz | 16.0 MHz | 16.08 MHz | 25 °C, 1.2 V, calibrated code | 20 fF | G_cal | corner and MC |
| R3 | Trim coverage: unused codes beyond the selected code, at each end | 1 code | — | — | 25 °C, 1.2 V, every code swept; see 1.1 | 20 fF | G_cal | corner and MC |
| R4 | Trim step magnitude, % of the preceding code's frequency | > 0 | — | 0.5 % | 25 °C, 1.2 V, every adjacent pair in the declared direction (1.2) | 20 fF | G_cal | corner and MC |
| R5 | Calibration error from `f_nom` | −0.5 % | — | +0.5 % | 25 °C, 1.2 V, code nearest `f_nom` | 20 fF | G_cal | corner and MC |
| R6 | Frequency error from `f_nom`, code held | −2.5 % | — | +2.5 % | sampled G_vt points over the R1 and R1t ranges, no re-trim; not a claim between points | 20 fF | G_vt | corner and MC |
| R7 | Startup from `EN` rising to within ±5 % | — | — | 2.0 µs | code held; see 1.2 | 20 fF | G_vt | corner |
| R8 | Output duty cycle at 50 % `VDD`, every cycle | 48 % | — | 52 % | code held, steady state | 20 fF | G_vt | corner and MC |
| R9 | Active supply current, settled mean | — | — | 120 µA | `EN` = 1, calibrated code | 20 fF | G_ref (others recorded) | corner |
| R10 | Standby supply current, time average | — | — | OPEN | `EN` = 0, from 10 to 20 µs after disable (1.2) | 20 fF | G_ref (others recorded) | corner |
| R11 | RMS period jitter | — | — | OPEN | transient noise, calibrated code, at least 2048 periods | 20 fF | G_ref | one point, repeated noise seeds |
| R12 | Area, bounding box of the DRC-clean, LVS-matched layout | — | — | 0.025 mm² | layout | — | — | layout measurement |
| R13 | `CLK_OUT` level while disabled | — | — | 0.1 `VDD` | `EN` = 0, at every instant from 1 to 20 µs after disable (1.2) | 20 fF | G_vt | corner |

R6 is left out of any ratification for now: the merged supply record already
exceeds its window (see [0002](decision-records/0002-target-spec.md)). It stays
a proposed target with an unchanged bound.

Stretch values, not commitments:

| ID | Stretch |
|---|---|
| R2 | 32.0 MHz nominal, 31.92 to 32.08 MHz |
| R4 | 0.25 % |
| R5 | ±0.25 % |
| R6 | ±1.2 % |
| R7 | 0.8 µs |
| R8 | 49 to 51 % |
| R9 | 60 µA |
| R12 | 0.015 mm² |

### 1.1 R3: what trim coverage has to absorb

At every point of G_cal the code nearest `f_nom` must have at least one unused
code on each side. The terms act together, in one circuit:

| Term | Value used | Status |
|---|---|---|
| Timing resistor (`rppd`) | ×0.874 to ×1.133 | simulated model values |
| Timing capacitor (`cap_cmomi`) | ×0.75 to ×1.25 | **assumed** ([0001](decision-records/0001-timing-capacitor.md), proposed) |
| R·C, product of the two | ×0.656 to ×1.417, a ratio of 2.16 | derived |
| MOS corners | five | in the sweep |
| Comparator and logic delay | in the circuit; 4.8 ns of a 31.1 ns core period at `tt`, 27 °C. Other MOS corners at 25 °C | `tt`: simulated, schematic. Others: **OPEN** |
| Layout capacitance on the timing and comparator nodes | — | **OPEN** until extraction |

A term marked OPEN is not zero. R3 cannot be passed without it.

### 1.2 Definitions

- **Enabled observation window.** A trace with `EN` high starts at the rising
  `EN` crossing at `VDD`/2 (time zero) or runs from steady operation, and
  extends to `T_end`, at least 10 µs later. Its settled window is the last
  5 µs before `T_end`. A point is settled only if that window holds at least
  16 complete cycles and no interval between successive rising crossings, nor
  from the last rising crossing to `T_end`, exceeds 1.5 times the window's mean
  period. An expected edge that is missing fails the point, however many valid
  cycles came before it.
- **Frequency** is the reciprocal of the mean period at `VDD`/2 over the
  complete cycles in the settled window. A point that is not settled has no
  frequency and fails every row graded on it (R2 to R9 as they apply).
- **Duty cycle (R8).** Every complete cycle in the settled window is graded,
  and the point must be settled.
- **Startup (R7).** Start from the disabled DC operating point with no forced
  initial condition. Start the timer when `EN` rises through `VDD`/2. An
  output cycle runs between successive rising crossings of `CLK_OUT` at
  `VDD`/2. A cycle qualifies if its frequency is within ±5 % of the settled
  frequency, its high reaches ≥ 0.9 `VDD` and its low reaches ≤ 0.1 `VDD`.
  The settled frequency is that of the settled window. Stop at the end of the
  first qualifying cycle after which all later complete cycles up to `T_end`
  also qualify. The point must be settled; otherwise startup fails.
- **Trim step (R4).** In ascending legal code order, compute
  `100 × (f_next − f_prev) / f_prev` for each pair, including segment
  boundaries. Each step must have the design's declared nonzero sign and its
  magnitude must meet the tier's limit.
- **Trim and frequency error (R2, R3, R5, R6).** Sweep all legal codes at
  25 °C and 1.2 V. Select the frequency closest to `f_nom`, breaking ties in
  favor of the lower code. Hold that code through the voltage and temperature
  sweep. For R5 at calibration and R6 throughout the sweep, the signed error
  in percent is `100 × (f − f_nom) / f_nom`.
- **Standby current (R10).** From steady operation at the calibrated code,
  disable the oscillator and keep `EN` low. Take time zero at the falling
  `EN` crossing at `VDD`/2. Integrate the current entering the macro at
  `VDD` from 10 to 20 µs and divide by 10 µs. Include all pulses in that
  interval. Use the same window at G_ref and at the other recorded points.
  This current does not show the output state; R13 does.
- **Disabled output (R13).** From steady operation at the calibrated code,
  take time zero at the falling `EN` crossing at `VDD`/2. `CLK_OUT` must be at
  or below 0.1 `VDD` at every instant from 1 to 20 µs. Run it twice, disabling
  once while `CLK_OUT` is high and once while it is low. The trace must cover
  the whole interval. The 1 µs deadline is an engineering choice.

## 2. Corners and Monte Carlo

| Set | Definition |
|---|---|
| G_ref | `mos_tt`, `res_typ`, capacitor ×1.0, 25 °C, 1.2 V |
| G_cal | {`mos_tt`, `ss`, `ff`, `sf`, `fs`} × {`res_bcs`, `res_typ`, `res_wcs`} × capacitor {×0.75, ×1.0, ×1.25}, at 25 °C, 1.2 V (45 points) |
| G_vt | G_cal × {−40, 0, 25, 85, 125 °C} × {1.08, 1.2, 1.32 V} × capacitor temperature coefficient {−100, +100 ppm/K} |

The capacitor in the deck is `C(T) = k × C_model × (1 + TC × (T − 25 °C))`,
with factor `k` and temperature coefficient `TC` as explicit terms
([0001](decision-records/0001-timing-capacitor.md)). `TC` has no effect at the
25 °C calibration point.
The PDK `cap_*` sections all load the same nominal model and are never evidence.

A G_vt pass is a pass on the sampled points only.

**Monte Carlo.** For each tier evaluated, report a separate result at each
of 21 process points: the 20 formed by crossing the five G_cal MOS corners with
{`res_bcs`, `res_wcs`} and capacitor factors {×0.75, ×1.25}, and the nominal
point (`mos_tt`, `res_typ`, ×1.0). Each result is a pass probability for device
mismatch **conditional on that process point**. It is not a die yield: the
points are not weighted by any process distribution, and this specification
makes no yield claim.

1. The draw budget is 299 draws at each point, 6279 per tier. Predeclare their
   seeds. Do not add draws after seeing results. One draw represents one die at
   that point. Sample the PDK MOS and resistor
   mismatch once per device and save the instance-to-offset mapping. Verify
   that each modeled mismatch term varies across draws. Reuse the same
   offsets for every code and operating condition of that die.
2. At 25 °C and 1.2 V, sweep every legal code and check R4. Select the
   code once and check R2, R3 and R5. Hold that code and check R6 and R8 on all
   30 combinations of the five G_vt temperatures, three supplies and two
   capacitor temperature coefficients at this process point.
3. Count one success only if every required row passes at every required
   point for that die. Under a partial ratification only ratified rows count;
   results for the others are still recorded. A missing, non-oscillating or unsettled result counts
   as a failed draw. Keep every declared draw in the denominator.
4. If the trim bank switches capacitor units, and their relative mismatch is
   neither modelled nor conservatively bounded (with the bound's source in a
   decision record), report R4 and the conditional pass probability as
   **unverified**. This applies to the R4 corner grade too. Other rows may be
   reported separately, but not as a combined per-die pass.
5. **Negative control.** Every campaign also runs a seeded degradation with the
   same deck, draw handling and grading code. Take the first 30 seeds of the
   nominal point, select each die's code as in item 2, then multiply the timing
   capacitance by 1.10 for the held-code sweep only. Every one of the 30 draws
   must fail R6 at 25 °C and 1.2 V. If any passes, the campaign has not detected
   the degradation and R2 to R6 and R8 are **unmet** by it. The control's draws
   are not counted in any pass probability.

At each process point, require the one-sided 95 % Clopper–Pearson lower bound
on the conditional pass probability to reach 99 %. With `n` successes in `n` draws,
the lower bound is `0.05^(1/n)`. Thus 299/299 suffices **at each point**.
For example, pooling 299 draws across four corners would give about 75 at
each, and 75/75 gives only 96.1 %. Confidence applies separately to each
point, without a simultaneous confidence claim across the 20 points.
The MoM capacitor model omits mismatch, including mismatch between trim units.
A common factor `k` preserves unit ratios and so cannot expose it.

### Bench regression cases

These synthetic inputs give expected results for the measurement rules.

| Check | Input | Expected result |
|---|---|---|
| R4 | Increasing bank, adjacent frequencies 20.000 then 20.090 MHz | +0.45 %. This pair passes target and exceeds the stretch limit. Reversing the pair fails the declared direction. |
| R5 | Closest available frequency is 31.920 MHz for the 32 MHz tier | −0.25 %, on the inclusive stretch limit. |
| R7 | Relative to `EN`, rising crossings at 25, 87.5 and 150 ns. The first cycle misses the high level. The second and all later cycles, every 62.5 ns up to `T_end` = 10 µs, meet the level and frequency limits. | Startup is 150 ns. |
| R7, R8, R2 to R6 | `T_end` = 10 µs. First rising crossing 25 ns, then sixteen full-swing 62.5 ns cycles at 50 % duty; after the last rising crossing (1025 ns) the output stays high. | Not settled. R7, R8 and the frequency rows fail. |
| R13 | After disable, `CLK_OUT` stays at `VDD`; supply current is 0.1 µA | Fails, although the current is negligible. |
| MC | Capacitive trim bank without a unit-mismatch model or bound; all 299 draws pass every simulated check | R4 and the conditional pass probability are unverified, not 299/299. |
| R10 | Current is 0.1 µA throughout the window except for 2.1 µA from 15 to 16 µs after disable | Mean is 0.30 µA. |
| MC negative control | 29 of the 30 degraded draws fail R6; one passes | Not detected. The campaign's R2 to R6 and R8 results are unmet. |
| MC | At one process point, one of 299 dies has no output at its last held-code point. All other results pass. | Count 298/299 at this point. It misses the confidence requirement. |

## 3. Source of each row

"Sibling" is the
[sky130-rcosc target spec](https://github.com/2AMLogic/sky130-rcosc/blob/2355566caa2efd03cf72d71a5097e23c0b468fbd/spec/target-spec.md)
at `2355566`, itself `proposed`: it is a source of a target, not evidence that
the target is reachable. "Process spec" is the PDK's
`SG13CMOS5L_os_process_spec.pdf` Rev. 0.2 (PDK commit `f7bca326`, SHA-256
`26e28c28…78cd`). "Timing-core record" is one of the merged
[timing-core records](../sim/rcosc-core/records/) of run
`20261228-220645-a512430` (the `regrade` record where one exists): schematic
only, ideal capacitor, `res_typ` except the resistor record. It informs this
draft and grades nothing.

| ID | Source | Re-derived for this process |
|---|---|---|
| R1 | 1.2 V core `sg13_lv` devices; ±10 % as in the draft. Temperature: process spec §1.5 extraction range | Replaces the sibling's 1.8 V. |
| R2 | Sibling R2; 16 MHz is also the STM32G031 HSI16 nominal (section 4) | Kept. The `regrade-typical` record runs 16.08 MHz untrimmed at typical, 25 °C. |
| R3 | Derived. Resistor: `rppd` at 27 °C, `res_bcs`/`res_wcs` over `res_typ` = 22656.9/25914.9 and 29373.3/25914.9 (`-resistor` timing-core record. The process spec §2.2.2 sheet limits 235/260/285 Ω are ±9.6 %, narrower than the model's −12.6/+13.4 %; the wider model range is used). Capacitor: 0001. Unused-code rule: sibling R4 | Whole calculation is new. The sibling's frequency-span bounds are not copied. |
| R4 | Sibling R3 percentage limits and the step definition from [trim-bank issue #5](https://github.com/2AMLogic/sg13cmos5l-rcosc/issues/5) | The allowed step in Hz scales with the preceding code's frequency. The sibling caps every pair at 80 kHz. |
| R5 | Sibling R5 | Proposed bound retained. Check the selected code directly against the tier's nominal frequency. |
| R6 | Sibling R6 | Re-estimated and **at risk**; see decision record 0002. Bound not changed. |
| R7 | Sibling R7 | First rising output edge at 25 to 40 ns in the timing-core records (27.2 ns at typical, 25 °C). The analyzer timestamps the opening edge and omits the two level checks. R7 completion time is unmeasured. [Measurement code](https://github.com/2AMLogic/sg13cmos5l-rcosc/blob/aedb65eb4c629d1a1e504bedfbd97880c726610d/sim/rcosc-core/analyze.py#L118-L123) |
| R8 | Sibling R8 | Timing-core records: 49.9 % at the points run. |
| R9 | Sibling R9 | `regrade-typical` record: 105 µA at `tt`, 25 °C, 1.2 V, without trim bank. |
| R10 | none yet | OPEN. |
| R11 | none yet | OPEN. |
| R12 | Sibling R12 | Not re-derived. MoM density is 1.01 fF/µm² laid out (0001), and nothing goes under it. |
| R13 | Interface requirement above; deadline and level are engineering choices | No oscillator result yet. |

The sibling's area-efficiency row (R13) is left out; see decision record 0002.

## 4. Public comparison

"Characterised", "design" and "simulation" figures are **not production
tested**. "Limit, basis not stated" means the datasheet prints a min or max and
we found no statement of how it is assured.

| Part | Figure | Value | Kind |
|---|---|---|---|
| ST STM32G031 HSI16 [1] | frequency at 3.0 V, 30 °C | 15.88 to 16.08 MHz | characterised, not guaranteed by test |
| | temperature drift, 0 to 85 °C / −40 to 125 °C | ±1 % / −2 to +1.5 % | characterised |
| | supply drift, 1.62 to 3.6 V | −0.1 to +0.05 % | characterised |
| | trim step | 0.2 / 0.3 / 0.4 % (min/typ/max); −8 to −1.8 % at three boundaries | characterised |
| | duty cycle | 45 to 55 % | design |
| | startup / stabilisation | 0.8 / 3 µs typical; 1.2 / 5 µs max | design |
| | current | 155 µA typical, 190 µA max | design |
| TI TM4C123GH6PM PIOSC [2] | frequency, factory / recalibrated | ±3 % / ±1 % | limit; ±1 % guaranteed only at the recalibration voltage and temperature |
| | startup | 1 µs max | simulation |
| TI MSPM0G3507 SYSOSC [3] | 32 MHz, internal resistor, loop on, −40 to 125 °C | −2.1 to +1.6 % | limit, basis not stated |
| | same, loop off | −2.6 to +1.8 % | limit, basis not stated |
| SiTime SiT8008B, 1.8 V (MEMS, packaged) [4] | standby current | 0.2 µA typical | typical |
| | | 1.3 µA max | limit, basis not stated |

These are products with different supplies, processes and loads. None is a
like-for-like target for a 1.2 V macro.

1. [DS12992 Rev 4](https://www.st.com/resource/en/datasheet/stm32g031c6.pdf), Table 41.
2. [SPMS376E](https://www.ti.com/lit/ds/symlink/tm4c123gh6pm.pdf), Table 24-15.
3. [SLASEX6C](https://www.ti.com/lit/ds/symlink/mspm0g3507.pdf), section 7.9.1.
4. [SiT8008B datasheet](https://www.sitime.com/sites/default/files/gated/SiT8008B-datasheet.pdf), Table 1.
