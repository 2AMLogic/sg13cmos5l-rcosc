# Negative control, baseline

- Record: `20261229-051920-0226398-negative-control-baseline`
- Verdict: **pass** (against the check stated below; no spec row is ratified)
- Spec revision: `spec/target-spec.md` as merged at `ba58940` (status **proposed**, decision record 0002). Nothing here is a grade against the specification: it is unratified and these are schematic results
- Commit `0226398`, `design/rcosc_trim.spice` sha256 `bec8ba1e87b66975`, PDK `f7bca32694fe`
- Data: `../runs/20261229-051920-0226398/results.json` (per code; deck and log hashes)

## Check

The checker (`bank.steps`, the one the sweep records use) over codes 120 to 135 must flag exactly: nothing. For the fault run, 'pass' means the fault was detected.

## Conditions

Netlist: the committed netlist (codes taken from the typical full sweep).

MOS `mos_tt`, resistor `res_typ`, capacitor scale x1 (assumed +/-25 %, decision record 0001; applied as the `m` multiplier of every `cap_cmomi` unit, `cap_typ` section; wiring allowances not scaled), 25 C, 1.2 V, 20 fF load.

EN rises at 20 ns from the disabled operating point; trace to 1700 ns; frequency is the reciprocal mean `CLK_OUT` period over rising edges from 520 ns. This window is shorter than the draft's observation window (spec 1.2); see the checks record.

Settled means at least 8 graded periods, (max - min)/mean <= 0.1%, second-half mean within 0.05% of the first-half mean, two ramp-driver edges in every output period and no missing edge. A code that fails has no frequency.

## Result

Flagged pairs: none.

| Code | f (MHz) | step from previous |
|---|---|---|
| 120 | 16.50230 |  |
| 121 | 16.46085 | -0.2512 % |
| 122 | 16.41991 | -0.2487 % |
| 123 | 16.37894 | -0.2495 % |
| 124 | 16.33818 | -0.2489 % |
| 125 | 16.29747 | -0.2492 % |
| 126 | 16.25742 | -0.2458 % |
| 127 | 16.21747 | -0.2457 % |
| 128 | 16.17727 | -0.2479 % |
| 129 | 16.13762 | -0.2451 % |
| 130 | 16.09825 | -0.2440 % |
| 131 | 16.05894 | -0.2442 % |
| 132 | 16.01976 | -0.2439 % |
| 133 | 15.98088 | -0.2427 % |
| 134 | 15.94242 | -0.2406 % |
| 135 | 15.90383 | -0.2421 % |
