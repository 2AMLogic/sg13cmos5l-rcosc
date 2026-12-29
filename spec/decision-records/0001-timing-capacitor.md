# 0001: Timing capacitor and its unmodelled spread

**Status: proposed**

Issue #3. Classification: proposes inputs to the "Trim coverage" spec row
(issue #1) without editing the row. Treat as unclear, so EE and market review.

## Decision

1. The timing capacitor is **`cap_cmomi`**, Metal1 to Metal4 (`mmin=1
   mmax=4`), with **MINUS on the grounded node**. Size is set by the design work.
2. Its spread is taken as **±25 % (factor 0.75 to 1.25). Assumed**: it is not a
   PDK corner and not a foundry MoM figure.
3. Its temperature coefficient is taken as **±100 ppm/K**, linear about 25 °C (the spec's calibration point): `C(T) = k × C_model × (1 + TC × (T − 25 °C))`, with `k` the spread factor.
   **Assumed**, with no source for this device.

## Comparison

Model values at `tt` from
[`sim/cap-compare`](../../sim/cap-compare/records/20261228-213112-b2b318e.md)
(27 °C unless stated). They are model outputs, not silicon data.

| | `cap_cmomi` | `cap_cmomf` | `sg13_moscap_n` | `sg13_moscap_p` |
|---|---|---|---|---|
| Density, fF/µm² | 1.09 in the core; 1.01 over the laid-out 31.2 × 30.01 µm cell | 1.29 (w × l; not laid out) | 11.8 at 0.6 V (gate area only) | 3.9 at 0.6 V (gate area only) |
| Voltage dependence, 0.05 / 0.3 / 0.6 / 1.15 V | none modelled | none modelled | 1.7 / 9.6 / 11.8 / 12.9 | 2.4 / 2.8 / 3.9 / 11.3 |
| Temperature, −40 to 125 °C | none modelled | none modelled | 3 % at 0.6 V; 1.5 to 4.0 at 0.05 V | 3.5 to 4.6 at 0.6 V |
| Source current held at 1.2 V, 10 × 10 µm (30 × 30 for MoM), −40 / 27 / 125 °C | 21 pA (model floor) | 1.2 pA (model floor) | 23 / 40 / 76 nA | 10 / 21 / 66 pA |
| Substrate coupling | modelled: 26 fF (2.8 %) on a 30 × 30 µm instance, on the MINUS side | **not modelled** | none added by the wrapper | none added by the wrapper |
| Series R and L | modelled | not modelled | gate resistance not examined | gate resistance not examined |
| Shield | none drawn (`subblock` adds a PWell block, not a shield) | same | n/a | n/a |
| Process spread | none | none | typical only (`moscap_tt`); a statistical section exists, not examined | same |
| Capacitor temperature coefficient / mismatch | none / none | none / none | via PSP103 / a mismatch section exists, not examined | same |
| LVS | recognised (see below) | PDK runset has an extraction rule; not checked here | in the PDK runset; no MOS capacitor class found in klt's curated deck | same |

### Why not the MOS capacitors

About ten times denser (n type), but the capacitance follows the voltage on it.
A relaxation timing node swings from near 0 V, where the n type loses most of
its capacitance and the p type is low over the lower half of the 1.2 V range.
The period would then depend on threshold, swing and supply. The n type also
leaks tens of nA, rising with temperature. The models have no process corners,
so the spread problem would not go away.

### Why `cap_cmomi` over `cap_cmomf`

`cap_cmomf` is 18 % denser than the `cap_cmomi` core and strictly proportional
to area. `cap_cmomi` is chosen because its model has the substrate and series
parasitics, so benches can see them, and because its coefficients come from
SG13G2 characterisation where `cap_cmomf`'s are simulation-derived. Neither is
confirmed on SG13CMOS5L silicon. The cost is area: at 1.01 fF/µm², 1 pF takes
about 1000 µm², 4 % of the draft 0.025 mm² area target.

### What the chosen model leaves out

Process spread, mismatch, temperature coefficient, voltage coefficient, dummy
fill and neighbouring-wire coupling. Substrate coupling is modelled on one
terminal only. Grounding MINUS shorts that path out in simulation; the drawn
structure couples both terminals, so extraction has to check the timing node.

### Layout consequences

- Metal1 to Metal4 are all used, so no thin metal is free for wiring under or
  through the capacitor. Count the whole cell, feed pads included, in the area.
- The cell quantizes to a 0.84 × 0.89 µm tile and adds a feed term, so C is not
  strictly proportional to `w × l`. Build a trim bank from identical instances.

## Capacitor spread: ±25 %

The only process-specification figure for capacitance between metals is the
parallel-plate interlevel one, 54 / 68 / 82 aF/µm² (±20.6 %, §3.7, Rev. 0.2),
which the draft spec used. A MoM capacitor is mostly lateral, so that figure is
not the right quantity. The same document gives line width limits (§3.2): ±40 nm
about target on every thin metal. The `cap_cmomi` cell draws 0.21 µm gaps
between opposite fingers. At fixed pitch, ±40 nm of width is ∓40 nm of gap, and
with C ∝ 1/gap:

    0.21 / 0.25 = 0.84        0.21 / 0.17 = 1.24        (-16 % / +24 %)

This is an estimate, not a bound: it takes all layers to move together and all
capacitance to be lateral, and it leaves out metal and dielectric thickness,
for which the specification gives no limits. It reaches past +20.6 % on the high
side, so the figure is widened to a symmetric ±25 %. Silicon data or a foundry
MoM figure supersedes it.

Consequence for the design: with the draft's `rppd` range of 0.87 to 1.13, R·C
runs from **0.65 to 1.41** of nominal (the draft row says 0.69 to 1.37). The trim
range needed rises from a ratio of 1.99 to 2.16.

## Temperature term: ±100 ppm/K

Neither the MoM models nor the process specification gives a capacitor
temperature coefficient. ±100 ppm/K is a judgement chosen to be generous for an
oxide-dielectric metal capacitor. The one figure in the PDK family, SG13G2's
MIM model (`TC1=3.6E-6`), is for a different structure and is far smaller. Over
−40 to 125 °C the assumption is −0.7 % / +1.0 % of capacitance, against a draft
±2.5 % frequency error budget. Both signs must be run.

## For the spec (issue #1)

| Input | Value | Basis |
|---|---|---|
| Capacitor spread | ×0.75 to ×1.25 | assumed, above |
| Capacitor temperature coefficient | ±100 ppm/K | assumed, above |
| R·C range for trim coverage | 0.65 to 1.41 | product with the draft's `rppd` range; layout capacitance and comparator delay not included |

## Evidence

- Scale factor moves an RC relaxation period as predicted (within 0.5 %;
  observed 0.014 %):
  [record](../../sim/rc-cap-scale-control/records/20261228-213107-77260a2.md)
- `cap_typ` → `cap_bcs` / `cap_wcs` leaves it unchanged:
  [record](../../sim/rc-cap-section-control/records/20261228-213110-14523f4.md)
- DRC and LVS of one instance, with tool versions and the LVS parameter gap:
  [`layout/cap_cmomi`](../../layout/cap_cmomi/README.md)

## Not done here

- The harness applies the spread but **not the temperature term**, and it has no
  resistor corners yet. Both are needed before any drift or accuracy claim.
- Trim coverage at the joint extremes, comparator delay included, belongs to the
  design work.
