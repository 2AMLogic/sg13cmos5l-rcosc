# 0003: Trim bank

**Status: proposed**

The switched bank loads the timing node of the undivided #18 core (issue #23).
Removing the output divider calls for roughly twice the former ramp period.
With a 1 µm × 84 µm timing resistor, nominal probes at 25 °C, 1.2 V give **16.01553 MHz at code 144**, a signed
error of **+0.09703%**. Codes 143 and 145 give 16.05409 and 15.97667 MHz.
Selecting 144 over the three measured codes leaves 144 codes below and
239 above. A nearest-code claim over the entire bank requires the pending
sweep. [Undivided-core probe record](../../sim/trim-bank/records/20261230-010506-9698376-probes.md).

At the fast R·C endpoint (`mos_ff`, code 383) the probe reaches 14.85132 MHz.
At the slow R·C endpoint (`mos_ss`, code 0) it reaches 18.95221 MHz. Each
measurement checks one end of a different corner.

At `mos_ff`, 125 °C, 1.32 V and 20 fF, the final 5 µs gave
47.98995–47.99480% duty at code 0 (all 127 cycles below 48%) and 48.15158%
at code 383 (51 cycles within range). Reducing the maximum step from 50 ps
to 20 ps and the relative tolerance from 1e-4 to 1e-5 gave 47.98977–47.99457%
at code 0, again below the floor on all 127 cycles. The probes used typical
passives and zero capacitor temperature coefficient. The bare #18 core reached 47.91%
with its placeholder capacitor in its [verification run](../../sim/rcosc-core/records/20261229-192612-814f9ad-verify.md).

The ten-case coverage screen, the three 383-pair step screens and the
384-code hot-fast duty screen still require a fleet run on this netlist.
The earlier #5 campaign measured a divided oscillator with a 1/39 µm
resistor. Its results are identified below by design revision.
[Divided-core run](../../sim/trim-bank/runs/20261229-051920-0226398/NOTES.md).

The bounds are those of the [proposed target spec](../target-spec.md) at
`ba58940` ([0002](0002-target-spec.md)). All results here use schematic
netlists and nominal device matching.

## Decision

| Item | Choice |
|---|---|
| Trimmed quantity | Capacitance on the timing node `CAP`, in switched `cap_cmomi` units (PLUS on `CAP`, MINUS on the switched node, [0001](0001-timing-capacitor.md)) |
| Code | 9 bits, legal codes 0 to 383 |
| Mapping | `TRIM[3:0]` drives binary segments of 1, 2, 4, 8 units; segment `j` (16 units, `j` = 1 to 23) is on when `TRIM[8:4] >= j`. Units switched in = code |
| Tuning direction | Code up, frequency down (every step negative) |
| Unit | `cap_cmomi` 2 x 3.4 um, Metal1 to Metal4, `feed=double`; one 0.4/0.13 um `sg13_lv` NMOS to ground per unit |
| Fixed capacitance | None added. The off units and wiring are the minimum |
| Timing resistor | `rppd` W/L = 1/84 µm with the switched bank on the undivided core. The bare #18 core uses 1/287.7 µm with its placeholder capacitor. |
| Decoder | `design/trim_decode.sch`, static CMOS "greater than or equal" gates; `TRIM` is static |

Codes 384 to 511 are **not legal**: every segment is on there and the fine field
still cycles, so frequency repeats and is not monotone. Calibration must stop at
383.

## Why this topology

- **Capacitor, not resistor.** A switched resistor puts the switch's
  temperature- and supply-dependent resistance in series with the timing
  resistor. In a capacitor bank it only adds a time constant of the order of
  tens of picoseconds ([#5 switch record](../../sim/trim-bank/records/20261229-051920-0226398-switch-r2.md): doubling the on-resistance moves frequency by at most 0.038 %).
- **Not all binary.** A 9-bit binary bank exchanges 255 units for 256 at its
  middle carry. The sibling GF180 ladder failed there
  ([GF180 DR 0048](https://github.com/2AMLogic/gf180-rcosc/blob/939dd0846008c5246337dc2fcae8cc08fb5105ce/spec/decision-records/0048-row2-no-re-sizing-of-the-binary-trim-bank-meets-the-step-and-monotonicity-the-screen-is-negative-next-option-a-segmented-thermometer-upper-bank.md)).
  Here the largest exchange is 15 units for 16.
- **Not all thermometer.** That would take 383 select lines.
- **Identical units everywhere**, so nominal weights are exact: the model's
  capacitance has a feed term and is not proportional to `w x l`.

## Divided-core range and step measurements (#5)

**Range.** R·C from resistor `res_bcs` x capacitor 0.75 to `res_wcs` x 1.25 is
0.656 to 1.417 of typical (the 0.65 to 1.41 of 0001 with the model's resistor
corners). The bank must also absorb MOS corner and comparator delay, and keep an
unused code at each end. In all ten cases
(five MOS corners at both R·C extremes, 25 °C, 1.2 V) f(0) > 16 MHz > f(383),
and the selected code leaves at least 34 codes below and 66 above
([coverage record](../../sim/trim-bank/records/20261229-051920-0226398-coverage.md)).
At the four non-`tt` MOS corners "nearest code" assumes the bank stays monotone
outside the simulated 17-code window.

**Step.** At most 0.5 % (draft R4). One unit is about 6.85 fF on and 2.0 fF off
(AC probe of the model, switch included), so one code adds about 4.8 fF. The
relative step is largest at low codes. All 384 codes at `mos_tt` were swept at
the three R·C points; the worst steps are -0.3745 % (typical, 2 -> 3), -0.3250 %
(fast, 1 -> 2) and -0.4138 % (slow, 0 -> 1), all decreasing.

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
On the divided #5 core, with both allowances (the 50 fF included) scaled by 0
and by 1.5, the endpoints still bracket 16 MHz at the two corners closest to losing coverage. The margin
is small in one case: with no wiring capacitance, `mos_ff` fast has f(383) =
15.954 MHz, 0.29 % below target.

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
- The full 45-point calibration grid and the §1.2 frequency window across it.
- **Short-window drift on the #5 divided core** (125 °C, relevant to R6).
  Frequency over 8.5 to 10 us differs from the sweep window by -0.26 % at code 0 and -0.07 % at code 192, both outside the
  campaign's 0.05 % bound; at 25 °C both are within it
  ([checks record](../../sim/trim-bank/records/20261229-051920-0226398-checks.md)).
  Floating nodes of off segments are the suspected cause, not shown. Short-window
  data must not be used for 125 °C conclusions; this may call for a bleed or a
  different switch arrangement. The window is unchecked at other corners.
- Divided-core supply current (#5) was 124.1 uA at the code nearest 16 MHz
  at typical and up to 153.9 uA across the ten coverage cases, above the draft R9 limit of 120 uA
  (typical). The core alone was 105 uA.
