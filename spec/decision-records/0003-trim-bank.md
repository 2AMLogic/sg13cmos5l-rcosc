# 0003: Trim bank

**Status: proposed**

Issue #5. A design decision. It changes no spec row or bound. Numbers it relies
on are schematic simulations. **The evidence is incomplete**: typical codes 352
to 383 and fast codes 0 to 79 have not been simulated, so the typical sweep, the
fast sweep, the coverage record and the checks record are missing (see the
[second partial run](../../sim/trim-bank/runs/20261229-051920-0226398-partial2/NOTES.md)). Records go in
[`sim/trim-bank/records/`](../../sim/trim-bank/records/).
Spec revision used: [`target-spec.md`](../target-spec.md) as merged at
`ba58940` (proposed, [0002](0002-target-spec.md)).

## Decision

| Item | Choice |
|---|---|
| Trimmed quantity | Capacitance on the timing node `CAP`, in switched `cap_cmomi` units (PLUS on `CAP`, MINUS on the switched node, [0001](0001-timing-capacitor.md)) |
| Code | 9 bits, legal codes 0 to 383 |
| Mapping | `TRIM[3:0]` drives binary segments of 1, 2, 4, 8 units; segment `j` (16 units, `j` = 1 to 23) is on when `TRIM[8:4] >= j`. Units switched in = code |
| Tuning direction | Code up, frequency down (every step negative) |
| Unit | `cap_cmomi` 2 x 3.4 um, Metal1 to Metal4, `feed=double`; one 0.4/0.13 um `sg13_lv` NMOS to ground per unit |
| Fixed capacitance | None added. The off units and wiring are the minimum |
| Timing resistor | `rppd` 1/39 um (the core alone uses 1/133 with its placeholder capacitor) |
| Decoder | `design/trim_decode.sch`, static CMOS "greater than or equal" gates; `TRIM` is static |

Codes 384 to 511 are **not legal**: every segment is on there and the fine field
still cycles, so frequency repeats and is not monotone. Calibration must stop at
383.

## Why this topology

- **Capacitor, not resistor.** A switched resistor puts the switch's
  temperature- and supply-dependent resistance in series with the timing
  resistor. In a capacitor bank it only adds a time constant of the order of
  tens of picoseconds ([switch record](../../sim/trim-bank/records/20261229-051920-0226398-switch.md): doubling the on-resistance moves frequency by at most 0.038 %).
- **Not all binary.** A 9-bit binary bank exchanges 255 units for 256 at its
  middle carry. The sibling GF180 ladder failed there
  ([GF180 DR 0048](https://github.com/2AMLogic/gf180-rcosc/blob/939dd0846008c5246337dc2fcae8cc08fb5105ce/spec/decision-records/0048-row2-no-re-sizing-of-the-binary-trim-bank-meets-the-step-and-monotonicity-the-screen-is-negative-next-option-a-segmented-thermometer-upper-bank.md)).
  Here the largest exchange is 15 units for 16.
- **Not all thermometer.** That would take 383 select lines.
- **Identical units everywhere**, so nominal weights are exact: the model's
  capacitance has a feed term and is not proportional to `w x l`.

## Budgets

**Range.** R·C from resistor `res_bcs` x capacitor 0.75 to `res_wcs` x 1.25 is
0.656 to 1.417 of typical (the 0.65 to 1.41 of 0001 with the model's resistor
corners). The bank must also absorb MOS corner and comparator delay, and keep an
unused code at each end. At both R·C extremes the endpoints bracket 16 MHz at
the four non-typical MOS corners. At `mos_tt` the fast code 0 has not been
simulated, so coverage there is **not yet shown**; the selected codes and residuals at the non-typical MOS corners are
in the second partial run's notes (observations, not yet a graded record).

**Step.** At most 0.5 % (draft R4). One unit is about 6.85 fF on and 2.0 fF off
(AC probe of the model, switch included), so one code adds about 4.8 fF. The
relative step is largest at low codes; the largest step seen so far is 0.414 %
(slow passives, 0 -> 1, from the complete 384-code record).

**The sizing was fitted, not derived.** Output period at the three joint points
follows `T = 8.5 ns + 35.7 ps/fF x (R/R0) x C` closely, with `C` the total on
`CAP` (first probe, unit 2 x 2.6 um, resistor 1/44). Unit length and resistor
were then chosen for margin at both ends.

## Wiring capacitance: an estimate

No layout exists. The netlist carries:

| Where | Value | Basis |
|---|---|---|
| `CAP`, core routing (`CLAY_CAP`, as before) | 50 fF | allowance from issue #4 |
| `CAP`, bank routing (`CLAY_BANK`) | 150 fF | about 1.5 mm of narrow metal joining 24 segments, at an assumed 0.1 fF/um |
| each switched node | 0.2 fF per unit | about 2 um of drain strap per unit at the same 0.1 fF/um |

Both the length and the per-length figure are engineering assumptions, not
extracted or taken from the process specification. Extraction replaces them.
With both allowances (the 50 fF included) scaled by 0 and by 1.5, the endpoints
still bracket 16 MHz at the two corners closest to losing coverage.

## Area

Not laid out. As a rough estimate only, 383 units of about 11 um² plus switches
and decoder is under 0.01 mm², against the draft's 0.025 mm² for the macro.

## Open

- **Unit mismatch is not modelled** (0001). Monotonicity here is nominal. The
  spec's Monte Carlo item 4 makes R4 *unverified* for a specification grade until
  unit mismatch is modelled or bounded. One unit is 1/16 of a segment, so the
  boundary step survives a relative segment mismatch of a few percent, but that
  is not a bound and no figure for this device exists.
- Layout capacitance, including coupling between segments, and switch placement.
- Supply and temperature drift with the code held (spec R6) is not examined here;
  the capacitor temperature coefficient is not applied (it is zero at 25 °C).
- **Drift at 125 °C**: frequency over 8.5 to 10 us differs from the 0.5 to
  1.7 us window by -0.26 % at code 0. The floating nodes of off segments are the
  suspected cause. Code 192 differs by -0.07 %. Both exceed the campaign's
  0.05 % long-window bound, so that check **fails**; the checks record that will
  carry it is not yet written. It matters for held-code temperature rows and for the
  observation window, and may call for a bleed or a different switch arrangement.
- Supply current: about 124 uA near 16 MHz at typical (first probe), above the
  draft R9 limit of 120 uA. The core alone was 105 uA.
