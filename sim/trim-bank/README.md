# trim-bank

Sweeps of the trim bank (`design/rcosc_trim.spice`, decoder
`design/trim_decode.spice`), issues #5 and #23. Design and budgets:
[decision record 0003](../../spec/decision-records/0003-trim-bank.md).

```
python3 sim/trim-bank/trim_campaign.py run          # batch fleet; writes runs/<id>/
python3 sim/trim-bank/trim_campaign.py run <id>     # resume an interrupted run
python3 sim/trim-bank/trim_report.py sim/trim-bank/runs/<id>   # writes records/
python3 sim/trim-bank/trim_probe.py mos_tt typ 192  # one code, locally, debugging
```

`trim_campaign.py` reuses a log only when the deck and staged-input hashes
recorded for its submission match. `trim_report.py` keeps an existing record
that says the same, adds a `-r<n>` revision linking to it otherwise, and exits 1
if any check fails.

`trim_campaign.py` refuses to run with uncommitted changes under `design/` or
here. The checker, settling limits and bounds (`bank.py`, `trim_campaign.py`)
are committed before a graded run. Records and runs are append-only.

It does not use `harness.cli`: a deck runs several codes, one transient each,
and prints the output and ramp-driver edge times with `meas`, so no waveform is
kept. The simulator logs are not committed; `results.json` holds their sha256
and the deck hashes, and `bank.compose` reproduces the decks from the job
stored beside them.

The sweeps drive the bank's select lines from ideal sources (`bank.selects`);
the decoder is checked against that mapping separately.

## Undivided core (#23)

The current campaign uses the #18 latch output directly. Frequency screening at
25 °C checks one driver rise per output cycle and retains the #5 short windows.
It sweeps every code at `mos_tt` for typical, fast and slow R·C. The other four
MOS corners use endpoints and a 17-code window around the predicted crossing
at both R·C extremes. The coverage record checks the signed ±0.5% calibration
error and an unused code at each end.

The `duty` stage sweeps all 384 codes at `mos_ff`, 125 °C, 1.32 V and 20 fF.
It uses typical passives, nominal capacitor scale and zero temperature
coefficient for comparison with the #18 bare-core point. EN crosses 0.66 V
at 20.5 ns. The trace ends at 10020.5 ns, and the final 5000 ns supply the
complete cycles for the §1.2 duty screen. The decks set ngspice
`measureprec=12` to preserve the ordering of closely spaced driver and output
crossings at the end of the trace. The duty record reports extrema,
out-of-range codes and unsettled points. Per-code cycle counts and extrema
are in `results.json`. Run the batch and report commands above to generate
these records.

[Local sizing and hot endpoint probes](records/20261230-010506-9698376-probes.md)
record the initial measurements on the 1 µm × 84 µm design. The full batch
campaign is pending.

## Divided-core data and records (#5)

Run `20261229-051920-0226398` is complete
([`results.json`](runs/20261229-051920-0226398/results.json),
[notes](runs/20261229-051920-0226398/NOTES.md)). Spec revision:
`spec/target-spec.md` as merged at `ba58940` (status proposed). All records are
in [`records/`](records/), prefixed with the run id:

| Record | Result |
|---|---|
| [`sweep-typ`](records/20261229-051920-0226398-sweep-typ.md) | 384 codes settled, 383 steps decreasing; worst -0.3745 % at 2 -> 3 |
| [`sweep-rclo`](records/20261229-051920-0226398-sweep-rclo.md) | same; worst -0.3250 % at 1 -> 2 |
| [`sweep-rchi-r2`](records/20261229-051920-0226398-sweep-rchi-r2.md) | same; worst -0.4138 % at 0 -> 1 |
| [`coverage`](records/20261229-051920-0226398-coverage.md) | ten cases cover 16 MHz with unused codes at both ends |
| [`checks`](records/20261229-051920-0226398-checks.md) | convergence, 25 C window and decoder pass; **125 C window fails** |
| [`switch-r2`](records/20261229-051920-0226398-switch-r2.md) | pass |
| negative control: [`baseline`](records/20261229-051920-0226398-negative-control-baseline.md), [`fault`](records/20261229-051920-0226398-negative-control-fault.md) | fault flagged at 127 -> 128, baseline clean |

**Measurement window:** `EN` at 20 ns; rising edges from 520 ns to 1400 ns
(`rclo`), 1700 ns (`typ`) or 2100 ns (`rchi`). This is shorter than the spec 1.2
observation window.

**Not verified:** unit mismatch; extracted layout capacitance; held-code
voltage and temperature drift (spec R6); the spec 1.2 window and the 45-point
calibration grid; the short window anywhere but `mos_tt`, typical passives,
1.2 V, codes 0 and 192; codes outside the simulated windows at the four
non-`tt` MOS corners. At 125 C the short window is off by up to -0.26 % at the
codes compared, so do not use it for drift work.
