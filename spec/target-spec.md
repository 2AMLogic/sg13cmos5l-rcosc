# SG13CMOS5L trimmed 16 MHz RC oscillator: target specification

**Status: proposed**

Not ratified. No result may be graded as meeting or missing this specification
yet. Reasons and open items are in
[decision record 0002](decision-records/0002-target-spec.md). All bounds apply
to the extracted post-layout netlist; schematic results are reported as such.

Interface: `VDD`, `VSS`, static `EN` (high = run), static `TRIM` word,
`CLK_OUT`. With `EN` low the oscillator stops and `CLK_OUT` is low.

## 1. Table

`OPEN` means no number is proposed. `—` means the column does not apply.
The load is the capacitance on `CLK_OUT`. Corner sets are defined in section 2.
"Corner" is a deterministic corner sweep; "MC" is the Monte Carlo campaign of
section 2.

| ID | Parameter | Min | Typ | Max | Test condition | Load | Corners | Checked by |
|---|---|---|---|---|---|---|---|---|
| R1 | Supply `VDD` | 1.08 V | 1.2 V | 1.32 V | range for every row | — | — | — |
| R1t | Junction temperature | −40 °C | 25 °C | 125 °C | range for every row | — | — | — |
| R2 | Output frequency after trim (see R5) | 15.92 MHz | 16.0 MHz | 16.08 MHz | 25 °C, 1.2 V, calibrated code | 20 fF | G_cal | corner and MC |
| R3 | Trim coverage: unused codes beyond the selected code, at each end | 1 code | — | — | 25 °C, 1.2 V, every code swept; see 1.1 | 20 fF | G_cal | corner and MC |
| R4 | Trim step between adjacent codes, one direction at every code | > 0 | — | 0.5 % | 25 °C, 1.2 V, every code pair | 20 fF | G_cal | corner and MC |
| R5 | Calibration error after one trim | −0.5 % | — | +0.5 % | 25 °C, 1.2 V, code nearest 16 MHz | 20 fF | G_cal | corner and MC |
| R6 | Frequency error from 16 MHz, code held | −2.5 % | — | +2.5 % | R1 and R1t ranges, no re-trim | 20 fF | G_vt | corner and MC |
| R7 | Startup from `EN` rising to within ±5 % | — | — | 2.0 µs | code held; see 1.2 | 20 fF | G_vt | corner |
| R8 | Output duty cycle at 50 % `VDD`, every cycle | 48 % | — | 52 % | code held, steady state | 20 fF | G_vt | corner and MC |
| R9 | Active supply current, settled mean | — | — | 120 µA | `EN` = 1, calibrated code | 20 fF | G_ref (others recorded) | corner |
| R10 | Standby supply current, mean | — | — | OPEN | `EN` = 0, at least 10 µs after disable | 20 fF | G_ref (others recorded) | corner |
| R11 | RMS period jitter | — | — | OPEN | transient noise, calibrated code, at least 2048 periods | 20 fF | G_ref | one point, repeated noise seeds |
| R12 | Area, bounding box of the DRC-clean, LVS-matched layout | — | — | 0.025 mm² | layout | — | — | layout measurement |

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

At every point of G_cal the code nearest 16 MHz must have at least one unused
code on each side. The terms act together, in one circuit:

| Term | Value used | Status |
|---|---|---|
| Timing resistor (`rppd`) | ×0.874 to ×1.133 | simulated model values |
| Timing capacitor (`cap_cmomi`) | ×0.75 to ×1.25 | **assumed** ([0001](decision-records/0001-timing-capacitor.md), proposed) |
| R·C, product of the two | ×0.656 to ×1.417, a ratio of 2.16 | derived |
| MOS corners | five | in the sweep |
| Comparator and logic delay | in the circuit; 4.8 ns of a 31.1 ns core period at `tt`. Other MOS corners at 25 °C | `tt`: simulated, unmerged. Others: **OPEN** |
| Layout capacitance on the timing and comparator nodes | — | **OPEN** until extraction |

A term marked OPEN is not zero. R3 cannot be passed without it.

### 1.2 Definitions

- **Frequency** is the reciprocal of the mean steady-state period at `VDD`/2.
- **Startup** ends at the end of the first cycle from which every later cycle is
  within ±5 % of the settled frequency, with high ≥ 0.9 `VDD` and low ≤ 0.1
  `VDD`. It starts from the DC operating point with `EN` low, with no forced
  initial condition.
- **Trim** is one point: all codes are swept at 25 °C and 1.2 V, the code
  nearest 16 MHz is kept (ties to the lower code), and it is not changed at any
  other temperature or supply.

## 2. Corners and Monte Carlo

| Set | Definition |
|---|---|
| G_ref | `mos_tt`, `res_typ`, capacitor ×1.0, 25 °C, 1.2 V |
| G_cal | {`mos_tt`, `ss`, `ff`, `sf`, `fs`} × {`res_bcs`, `res_typ`, `res_wcs`} × capacitor {×0.75, ×1.0, ×1.25}, at 25 °C, 1.2 V (45 points) |
| G_vt | G_cal × {−40, 0, 25, 85, 125 °C} × {1.08, 1.2, 1.32 V} × capacitor temperature coefficient {−100, +100 ppm/K} |

The capacitor factor and temperature coefficient are explicit terms in the deck.
The PDK `cap_*` sections all load the same nominal model and are never evidence.

A G_vt pass is a pass on the sampled points only.

**Monte Carlo.** Resistor and MOS mismatch drawn per device from the PDK
mismatch sections, on top of each G_cal passive extreme; each draw is trimmed
once and held. At least 299 draws with no failure give 95 % confidence of at
least 99 % pass. The seeds and count are declared before the run. Every
mismatch term is first shown to vary. The MoM capacitor has no mismatch model,
so capacitor mismatch, including between trim units, is **not covered**.

## 3. Source of each row

"Sibling" is the
[sky130-rcosc target spec](https://github.com/2AMLogic/sky130-rcosc/blob/2355566caa2efd03cf72d71a5097e23c0b468fbd/spec/target-spec.md)
at `2355566`, itself `proposed`: it is a source of a target, not evidence that
the target is reachable. "Process spec" is the PDK's
`SG13CMOS5L_os_process_spec.pdf` Rev. 0.2 (PDK commit `f7bca326`, SHA-256
`26e28c28…78cd`). "Unmerged record" is from pull request #13 (run
`20261228-220645-a512430`, head `0027aeb`): schematic only, ideal capacitor,
`res_typ`. It informs this draft and grades nothing.

| ID | Source | Re-derived for this process |
|---|---|---|
| R1 | 1.2 V core `sg13_lv` devices; ±10 % as in the draft. Temperature: process spec §1.5 extraction range | Replaces the sibling's 1.8 V. |
| R2 | Sibling R2; 16 MHz is also the STM32G031 HSI16 nominal (section 4) | Kept. The unmerged record runs 16.08 MHz untrimmed at typical. |
| R3 | Derived. Resistor: `rppd` at 27 °C, `res_bcs`/`res_wcs` over `res_typ` = 22656.9/25914.9 and 29373.3/25914.9 (unmerged `-resistor` record; process spec §2.2.2 sheet limits 235/260/285 Ω agree). Capacitor: 0001. Unused-code rule: sibling R4 | Whole calculation is new. The sibling's frequency-span bounds are not copied. |
| R4 | Sibling R3 | Not re-derived; no trim bank exists (#5). |
| R5 | Sibling R5; half of one R4 step is 0.25 % | Not re-derived. |
| R6 | Sibling R6 | Re-estimated and **at risk**; see decision record 0002. Bound not changed. |
| R7 | Sibling R7 | Unmerged record: 25 to 40 ns at the points run. Bound not tightened. |
| R8 | Sibling R8 | Unmerged record: 49.9 % at the points run. |
| R9 | Sibling R9 | Unmerged record: 105 µA at `tt`, 25 °C, 1.2 V, without trim bank. |
| R10 | none yet | OPEN. |
| R11 | none yet | OPEN. |
| R12 | Sibling R12 | Not re-derived. MoM density is 1.01 fF/µm² laid out (0001), and nothing goes under it. |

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
