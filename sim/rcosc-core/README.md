# rcosc-core

Measurements on the oscillator core (`design/rcosc.spice`): the undivided core
of #18 with the fixed `cap_cmomi` timing capacitor of #19. Every frequency is
taken at `CLK_OUT`, so comparator delay is in it.

`campaign.py` runs:

- **Calibration cross** at 25 °C and 1.20 V: five MOS corners, three resistor
  sections and capacitor factors 0.75, 1 and 1.25.
- **Supply and temperature grid** at `res_typ` and factor 1: five MOS corners,
  −40/27/125 °C and 1.08/1.20/1.32 V, once with each capacitor temperature
  coefficient (−100 and +100 ppm/K about 25 °C).
- **One point** at 27 °C with the capacitor multiplier exactly 1, to compare
  with the ideal-capacitor core of #18.
- **Supply split**: held-bias runs that take the bias voltages from the matching
  1.20 V run for each coefficient and solver. The resistor DC comparison rides
  in the same job.

The factor and the coefficient are the assumed figures of
[decision record 0001](../../spec/decision-records/0001-timing-capacitor.md).
The deck applies them as an explicit multiplier of the timing MoM. Every deck
loads `cap_typ`: the PDK's three capacitor sections load one model, so a
capacitor section is never spread evidence.

`report.py` writes the share, supply, typical and cold-start records once per
coefficient sign (`-tcm100`, `-tcp100`), the resistor record, and the `-cap`
record from `cap_report.py`: change from the ideal-capacitor core, centring
against 16 MHz, the trim range the joint extremes need, and the grid.

`verify.py` runs the committed core beside the #4 baseline over the same grid
with the coefficient at zero. `options.py` reproduces the #18 comparison of
divided-circuit options; those netlists keep the ideal 400 fF capacitor.
Records dated 2026 are of cores with that ideal capacitor.

It does not use `harness.cli`: the quantities come from waveform analysis, so
it composes its own decks and sends them as a `klt sim` deck list.

```
python3 sim/rcosc-core/campaign.py run              # batch fleet; writes runs/<id>/
python3 sim/rcosc-core/report.py sim/rcosc-core/runs/<id>   # writes records/
python3 sim/rcosc-core/probe.py mos_tt 27 1.2        # one local point, debugging
python3 sim/rcosc-core/campaign.py regrade <id>     # re-analyze cached waveforms
```

`campaign.py` refuses to run with uncommitted changes under `design/` or here.
Its convergence bound and `analyze.py`'s settling limit and definitions are
committed before a graded run. Records and runs are append-only. Waveforms are
not committed (their sha256 is in `results.json`); the committed decks
reproduce them.

Every deck sets `num_threads=1`: on a loaded host ngspice 47's default threading
made this circuit hundreds of times slower.

Use a worker with the `batch-runner-submit` profile and
`KLT_BATCH_PROVISION_SCRIPT` configured. Run `python3 sim/setup_env.py` first.
The campaign submits through `klt sim --backend batch --wait-for-capacity 600`.
If the held-bias job is interrupted, `campaign.py run <id>` verifies the
free-bias job before reusing it.

## Duty and MOS mismatch (#25, #52)

Run the undivided core's duty and offset study from a clean checkout on
a Spot fleet submit host. Use a `klt sim` client that can split deck lists
(tested with 0.10.14 and 0.10.19). If the client cannot locate
`batch-fleet-provision.sh`, set `KLT_BATCH_PROVISION_SCRIPT` to its path.

The driver submits the nominal grid and 32 paired MOS mismatch seeds
at each early-turn point and at the worst duty point of the verify run named
in the script (`REFERENCE`). Both solver settings use the same seed. The
driver checks the staged netlist against that run's netlist hash
and reads the comparator input devices' applied PSP threshold shifts from
ngspice. The per-run CSV includes every attempted
transient, its status, the deck and waveform hashes, and measurements in SI
units (duty is a fraction).

```
python3 sim/setup_env.py
python3 sim/rcosc-core/mismatch.py
python3 sim/rcosc-core/mismatch_report.py sim/rcosc-core/runs/<id>-mismatch
```

`mismatch_report.py` copies the fleet's request and report beside the run and
writes the record from `draws.csv` and `inputs.json`. It first matches the CSV
to the units the driver planned and to the fleet report. A repeated or
unplanned row, or one whose hashes are not its fleet unit's, is refused and no
record is written. A draw that did not settle, or a planned unit with no row,
is listed in the record and left out of its tables. The record also
compares the run with the #25 run named in the script (`PREVIOUS`).

Records:

- [20270101-221134-b5b2a98-mismatch](records/20270101-221134-b5b2a98-mismatch.md):
  the core with the MoM timing capacitor (#52). All 538 transients settled.
  At `mos_ff`, 125 °C, 1.32 V the 32 draws span 47.362–48.632% duty and
  15.851–17.091 MHz.
- [20261230-035641-cbd8797-mismatch](records/20261230-035641-cbd8797-mismatch.md):
  the core with the ideal 400 fF capacitor (#25), 47.360–48.630% and
  15.967–17.215 MHz at the same point. Historical: the record above
  supersedes it because the timing capacitor changed.

The 538 decks run in fleet jobs of at most 180 units. The client waits up to
600 seconds for capacity. Under `.cache/rcosc-runs/<run-id>/`, the driver
saves `grid-request.json`, `grid-report.json`, and the collected
`grid/<unit>/` directories with `wave.txt`, `stdout.bin` and `stderr.bin`.
