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

**Not being built yet:**

- **Trim bank, capacitor device and layout.** The core uses an ideal placeholder
  capacitor (decision record 0001 proposes `cap_cmomi`) and has no trim bank
  (issue #5).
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
(proposed) chooses `cap_cmomi` and assumes ±25 % spread, which is wider than the
±20.6 % still shown in the draft table below.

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

| Parameter | Target | Stretch | Source, and what must be re-derived here |
|---|---|---|---|
| Supply (`VDD`) and temperature | 1.2 V ± 10 % (1.08–1.32 V), −40 to 125 °C, `sg13_lv` devices | — | 1.2 V core supply of [sg13cmos5l-stdcells](https://github.com/2AMLogic/sg13cmos5l-stdcells); temperature range of the PDK process specification. The sky130 sibling runs at 1.8 V, so comparator headroom and delay must be re-derived. |
| Output frequency after trim | 16.0 MHz | 32.0 MHz | [sky130-rcosc](https://github.com/2AMLogic/sky130-rcosc) proposed target |
| Trim coverage | Reaches 16.0 MHz with unused codes at both ends when R·C is anywhere from 0.69 to 1.37 of nominal, crossed with the MOS corners | — | Derived here: `rppd` corners (0.87 to 1.13, simulated) times an **assumed** ±20.6 % on the capacitor, taken from the interlevel-metal limits in the process specification. Issue #3 must confirm or replace the capacitor figure. Layout capacitance and comparator delay are not included. |
| Trim step | ≤ 0.5 % per code, monotone at every code | ≤ 0.25 % | sky130-rcosc proposed target |
| Frequency error with one trim at 25 °C, 1.2 V, code held | ±2.5 % over the supply and temperature range | ±1.2 % | sky130-rcosc proposed target. Re-derive the drift budget: resistor, comparator delay and supply terms all differ. Capacitor temperature drift is not modelled. |
| Startup from `EN` rising to within ±5 % | ≤ 2.0 µs | ≤ 0.8 µs | sky130-rcosc proposed target |
| Output duty cycle | 48–52 % at 50 % `VDD`, 20 fF load | 49–51 % | sky130-rcosc proposed target |
| Active supply current (`tt`, 25 °C, 1.2 V) | ≤ 120 µA | ≤ 60 µA | sky130-rcosc proposed target; re-derive at 1.2 V |
| Standby supply current (`EN` = 0) | OPEN | — | sky130-rcosc proposes 200 nA. Leakage differs here; set after a leakage simulation. |
| RMS period jitter | OPEN | — | sky130-rcosc proposes 0.1 % of the period and has not graded it. Needs a qualified transient-noise source first. |
| Area | ≤ 0.025 mm² | ≤ 0.015 mm² | sky130-rcosc proposed target. Re-derive: the MoM capacitor is less dense than the sky130 MIM and uses Metal1–Metal4, so nothing can be placed under it. |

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
