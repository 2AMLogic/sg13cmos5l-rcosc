# sg13cmos5l-rcosc

An RC relaxation oscillator on the [IHP SG13CMOS5L](https://github.com/IHP-GmbH/IHP-Open-PDK/tree/dev/ihp-sg13cmos5l) open PDK,
designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the open-source
flow — xschem + ngspice, with layout, DRC, and LVS through klayout-tools.

It makes an on-chip clock without a crystal: a resistor charges a capacitor, a
comparator switches at a threshold, and a digital trim word corrects the
frequency for the spread of the resistor and capacitor in manufacturing.

## Status

```
Area (measured, post-layout): not yet measured
Design stage: schematic-sim
```

<!-- The two fields above are correct as they stand for a repo where nothing is
     built yet, so there is nothing to fill in here — only to keep current. They
     are a fixed-location summary a chip-level integrator reads without parsing
     the prose below, so the keys, their spelling, and their order do not change.

     Area (measured, post-layout): the as-built area of a DRC-clean,
     LVS-matched layout, as a number with units (e.g. 1.059 mm²), taken from
     this repo's own committed measurement. Never a target, a plan, or an
     estimate — the ratified bound is the AREA row of the target-specification
     table below. Until a layout exists, the literal "not yet measured".

     Design stage: exactly one token, from this ladder, in order —
     spec | schematic-sim | layout-DRC-LVS-clean | extracted-verified | silicon
     — describing what this repo has produced and recorded evidence for, never
     what it is aiming at. One token; not a range, not a hedge, not prose. -->

**Early schematic stage.** The oscillator core has a schematic and recorded
simulations ([design/](design/README.md), [sim/rcosc-core/](sim/rcosc-core/README.md)).
No spec row is ratified, nothing is laid out, and nothing has been taped out or
measured on silicon.

The core's timing capacitor is a fixed Metal1–Metal4 `cap_cmomi`
([decision record 0001](spec/decision-records/0001-timing-capacitor.md),
proposed), simulated with that record's assumed spread. Untrimmed, the core
runs at 15.97 MHz at typical
([capacitor record](sim/rcosc-core/records/20270101-175535-ad47a00-cap.md)).

**Not being built yet:**

- **Trim bank on the current core, and layout.** A switched-capacitor trim
  bank has a schematic of its own, `design/rcosc_trim.sch`
  ([decision record 0003](spec/decision-records/0003-trim-bank.md), proposed),
  but it still uses the earlier divide-by-two core; moving it onto the current
  core is issue #23.
- **On-chip storage of the trim word.** The trim word is an input. Where it is
  stored is the integrator's choice.
- **Locking to an external clock.** This is a free-running oscillator. A
  frequency-locked loop would be a separate block.

**A known gap in the open models.** This process has no MIM capacitor. The two
metal-oxide-metal (MoM) capacitors in the PDK, `cap_cmomi` and `cap_cmomf`, have
no process-corner, mismatch or temperature data: every corner section returns
the same nominal value. Simulation alone therefore cannot show that the trim
range covers real capacitor spread.
[Decision record 0001](spec/decision-records/0001-timing-capacitor.md)
(proposed) chooses `cap_cmomi` and assumes ±25 % spread.

## Built agent-native

Every specification, decision record, testbench, and line of documentation in
this repo is produced by AI agents working from a ratified spec and an
append-only evidence trail — not human-authored work that agents merely
assisted with. Verification is the product: every claim traces to a recorded
result. Where the agents hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction gets
filed as a public issue against the tool itself, so the fix benefits everyone
using IHP SG13CMOS5L, not just this repo.

## Target specification (DRAFT — engineering to ratify, see issue #1)

The full text, with test conditions, corners, sources and public comparisons, is
[`spec/target-spec.md`](spec/target-spec.md) (`Status: proposed`); reasons are
in [decision record 0002](spec/decision-records/0002-target-spec.md).

| Parameter | Target | Stretch |
|---|---|---|
| Supply (`VDD`) and temperature | 1.2 V ± 10 % (1.08–1.32 V), −40 to 125 °C | — |
| Output frequency after trim | 16.0 MHz | 32.0 MHz |
| Trim coverage | At least one unused code at each end with resistor (×0.874–1.133), assumed capacitor (×0.75–1.25) and MOS corners crossed, comparator delay and layout capacitance included | — |
| Trim step, % of the preceding code's frequency | ≤ 0.5 %, monotone at every code | ≤ 0.25 % |
| Calibration error after one trim at 25 °C, 1.2 V | ±0.5 % | ±0.25 % |
| Frequency error over supply and temperature, code held | ±2.5 % | ±1.2 % |
| Startup from `EN` rising to within ±5 % | ≤ 2.0 µs | ≤ 0.8 µs |
| Output duty cycle, 20 fF load | 48–52 % | 49–51 % |
| Active supply current (`tt`, 25 °C, 1.2 V) | ≤ 120 µA | ≤ 60 µA |
| Standby supply current (`EN` = 0), mean from 10 to 20 µs after disable | OPEN | — |
| RMS period jitter | OPEN | — |
| Area | ≤ 0.025 mm² | ≤ 0.015 mm² |
| `CLK_OUT` while disabled, from 1 to 20 µs after disable | ≤ 0.1 `VDD` | — |

Every row is a draft. `OPEN` means no number is proposed yet. A value taken from
a sibling block is a starting point, not a result for this process.

Issue #1 takes this target spec through review. A separate EE reviewer and a
separate market reviewer, neither the author of the PR or of the design, read centrally pinned
instructions and record their reviews against the PR's current head; the
operator then ratifies, and the `2am/ratification` status turns green. The
review instructions are not stored in this repo, and a new push to the PR
starts the reviews over.

## Repo layout

```
design/        schematics (xschem)
layout/        physical verification (DRC/LVS) + its tooling; artifact locations set by the adopted flow
measurements/  silicon characterization (empty until tape-out)
sim/           analog testbenches + PVT corner results
spec/          ratified spec + decision records
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
