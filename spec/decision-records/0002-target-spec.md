# 0002: Target specification

**Status: proposed**

Issue #1. Classification: sets spec rows, so EE and market review. Proposes
[`spec/target-spec.md`](../target-spec.md). Ratification is a later change.

Issue #1 calls this record `DR-0001`. The number 0001 was already taken by the
[timing capacitor record](0001-timing-capacitor.md), so this is 0002.

## Decisions

### 16 MHz stays the target at 1.2 V

The merged schematic [timing-core records](../../sim/rcosc-core/records/) (run
`20261228-220645-a512430`) reach 16.08 MHz at `tt`, 25 °C, 1.2 V with 105 µA.
Delay takes 15.6 % of the period at `tt`, 27 °C, 1.2 V and 21.8 % at `ss`,
−40 °C, 1.08 V. That is a large share but leaves a
working oscillator, so lowering the frequency is not proposed. It used an ideal
capacitor and `res_typ`, so it says nothing about R3.

The 32 MHz stretch is kept only as a stretch. Nothing shows it is reachable:
the core would have half the period with a similar delay, and the current
already exceeds the 60 µA stretch at 16 MHz.

### R4 follows the trim-bank measurement

The percentage limits come from the sibling. For each adjacent pair we use
the preceding code's frequency as the denominator, as specified in the
[trim-bank acceptance criteria](https://github.com/2AMLogic/sg13cmos5l-rcosc/issues/5).
This measures the fractional change a calibration search encounters as it
steps through the bank. The sibling normalizes by the tier's nominal
frequency, giving a fixed 80 kHz limit. Here the allowed step in hertz
varies across the bank. R5 therefore checks the selected code's residual
directly against 16 MHz for target or 32 MHz for stretch.

### R6 stays at ±2.5 %, outside the ratification set

The window is 5.0 % wide. The merged
[supply record](../../sim/rcosc-core/records/20261228-220645-a512430-regrade-supply.md)
exceeds it on the supply axis alone, with R and C held:

| Point | 1.08 to 1.32 V, peak to peak | Share of the window | Part from comparator delay |
|---|---|---|---|
| `tt`, 27 °C | 4.77 % | 0.95× | 84 % |
| `ss`, −40 °C | 6.60 % | 1.32× | 87 % |

After one-point calibration at 1.2 V, frequency at 1.08 V is 2.7 % low at `tt`,
27 °C and 3.9 % low at `ss`, −40 °C. Either exceeds the −2.5 % limit.

Temperature adds to this. A hand estimate, not an oscillator result: `rppd`
rises about 2.05 % from 25 to 125 °C (model and process spec TC1 170 ppm/K, TC2
0.4 ppm/K²) and the assumed +100 ppm/K adds 1.0 % of capacitance. For a pure RC
period that is −3.0 % in frequency, or about −2.5 % scaled by an RC share of
about 0.85. A hand sum at 125 °C and 1.08 V, of the supply shift at `ss`,
125 °C (−2.9 %), that estimate (−2.5 %) and the calibration limit (−0.5 %),
is about −5.9 %. It omits drift of the delay itself.

So R6 is left out of any ratification until the delay's supply sensitivity has
been reduced and simulated. No issue owns that work yet. The bound is not
relaxed: the public parts in the spec's section 4 hold about ±2 % over
temperature. Changing it needs its own record.

### R3 is a set of conditions, not one R·C number

The draft gave R·C 0.69 to 1.37. From unrounded resistor values and the 0001
capacitor assumption it is **0.656 to 1.417** (0001 quotes 0.65 to 1.41 from
the rounded 0.87 and 1.13). The row asks for margin codes at every joint
corner, because delay and wiring capacitance do not scale with R·C.

Delay that differs between MOS corners widens the needed range. Illustration
only: the RC part to be trimmed is the target core period (31.25 ns) less the
delay. With 4.8 ns at the fast R·C end and 5.9 ns at the slow end, the ratio
grows from 2.16 to 2.16 × 26.4 / 25.3 = 2.25. The 5.9 ns is the `ss`, −40 °C,
1.2 V figure, not a 25 °C one, so the row leaves those delays OPEN.

Layout capacitance has no sourced number. Pull request #13 uses 50 fF beside
400 fF as an allowance; it is not used here.

The spec does not choose the trim element; #5 does. At R4's 0.5 % step, the
illustrative 2.25 span needs at least 163 steps (ln 2.25 / ln 1.005), so about
166 codes with R3's margin, and an LSB near 1/200 of the smallest setting. A
capacitive bank at that resolution is the case where Monte Carlo item 4 reports
R4 as unverified.

### Monte Carlo is conditional, and its cost has no owner

The capacitor spread is assumed and the corners are stacked extremes, so there
is no process distribution to sample. Each point's bound is therefore a
conditional pass probability, not a yield. The nominal point is included because
the 20 extreme points never sample it. A single weighted-process population, as
the sibling uses, would need sourced distributions that we do not have.

The draw budget is 6279 dies per tier. With about 166 codes and 30 held points
that is about 1.2 million transients. The timing-core schematic decks took about
29 s for a 1.2 µs transient at the base setting; scaled linearly to 10 µs this
is about 240 s each, or about 80,000 core-hours per tier, before post-layout
parasitics. This is an extrapolation. No issue owns or funds the campaign, and
until it is run the MC grades stay unreported. Reducing the budget needs a
record that says what confidence is lost.

The negative control raises the timing capacitance 10 % after calibration. For
an RC share near 0.85 that moves frequency by about −8 %, well outside R6, so a
campaign that does not flag it is not measuring the held-code frequency.

### Standby current: graded at typical, number OPEN

Allow 10 µs for the disable transient, then average the supply current over
the next 10 µs. Anchoring both ends to the falling enable edge makes the
result reproducible even if the current pulses during standby. Grade at
`tt`, 25 °C, 1.2 V and record the same mean at the other corners and
temperatures. Hot leakage is reported separately from the typical-point grade.

No number yet. The sibling's 200 nA and the SiT8008B 0.2 µA typical are for
1.8 V parts, one of them a packaged MEMS oscillator. The process spec gives NMOS
off-current of 10^−10 A/µm target and 10^−9 A/µm maximum for the 0.13 µm
device, so the total depends on device widths that are still changing. The
number follows a leakage simulation of the committed netlist over MOS corners,
supply and temperature.

### RMS period jitter: method fixed, number OPEN

Graded at `tt`, 25 °C, 1.2 V from transient noise over at least 2048 periods.
The candidate is the sibling's 0.1 % of the period (62.5 ps), an engineering
choice there with no measurement behind it here, so it is not put in the table.

Before a number can be graded:

- Pull request #11 measured a 1.3 µs noise transient on a six-MOSFET ring.
  Scaling linearly in simulated time at the same timestep and sample spacing
  to 2048 periods at 16 MHz (128 µs) projects about 3864 s of runtime and a
  1.25 GB sample file for six sources. The projected runtime exceeds the
  3600 s batch job ceiling. [Noise-bench cost record](https://github.com/2AMLogic/sg13cmos5l-rcosc/blob/94b85eddaf604611d2fe81d372816b82d1751112/sim/noise-bench/records/20261228-212934-09daacd.md#cost-of-the-spec-row-window)
- Its sources are stationary at one bias; noise at other points of the cycle is
  up to about 18 dB higher in amplitude. The bias dependence must be modelled
  or bounded.
- Splitting the window into shorter seeded runs would fit the ceiling but drops
  noise slower than one segment. Doing so needs that loss bounded.

### Rows added and left out

- **Added: R5, calibration error.** R2 and R6 are meaningless without a stated
  trim point and residual.
- **Left out: area efficiency** (sibling R13). It is a layout-review convention
  with limits that are an engineering choice, not a property a user of the
  clock sees, and there is no layout to set them from. R12 bounds the area.
- **Added: R13, disabled output low.** The interface requires it, and the R10
  current mean cannot see an output stuck high. 0.1 `VDD` matches the low level
  used for startup; 1 µs is a choice with no measurement behind it.

### A stopped clock fails

Grading only complete cycles would pass a clock that stops after a few good
ones. The spec therefore requires a settled window that reaches the end of the
trace. Its lengths (10 µs trace, 5 µs window, 16 cycles, 1.5 periods) are
engineering choices. A stop after `T_end` is not observed.

## Assumptions a reviewer should weigh

- ±25 % capacitor spread and ±100 ppm/K are assumptions, not foundry data.
- Capacitor mismatch is not modelled, so R4 monotonicity across trim segments
  cannot be shown by Monte Carlo if the bank is capacitive. The spec then
  reports R4 and the conditional pass probability as unverified until unit mismatch is modelled or
  bounded.
- The 20 fF load, and most numeric bounds, come from a sibling spec that is
  itself not ratified.
- R10 and R11 are OPEN. They can be left out of a partial ratification.

## What ratification still needs

- A reduced and simulated delay supply sensitivity before R6 can be ratified.
  The timing-core records for #4 and the noise-bench cost record for #6 (#11)
  are merged.
- A cost owner for the Monte Carlo campaign.
- The trim design (#5) for R3 and R4.
- `Status: RATIFIED`, or ratified rows marked, before review is requested; an EE
  and a market review; the operator's ratification.
- The `README.md` table updated to match and `DRAFT` removed.
