# rcosc-core

The undivided core (`design/rcosc.spice`) uses a fixed `cap_cmomi`. The current
campaign measures CLK_OUT with the #18 comparator and resistor sizes. At the
calibration point (25 °C, 1.20 V) it crosses all five MOS corners, all three
resistor sections and MoM factors 0.75, 1 and 1.25. At k=1 and res_typ it
repeats the #18 matrix of five MOS corners, −40/27/125 °C and 1.08/1.20/1.32 V
with each assumed TC (−100 and +100 ppm/K about 25 °C). A separate point at
27 °C has exactly unit scale for comparison to the post-#18 ideal capacitor.
The supply split holds the bias voltages from the matching 1.20 V run for each
TC and solver. The resistor DC comparisons ride with the held-bias decks.

`cap_report.py` reports the clock change against the **chosen** undivided
netlist in `20261229-192612-814f9ad-verify`. It also brackets the continuous
MoM trim requirement from measured periods at 25 °C. Bank codes and headroom
on the undivided core require #23. The original #4 and #18 records use ideal
timing capacitors. `options.py` reproduces the #18 comparison of divided
circuit options, and `verify.py` compares the current core to the #4 baseline.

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

Use a worker with the `batch-runner-submit` profile and `KLT_BATCH_PROVISION_SCRIPT` configured. Run `python3 sim/setup_env.py` first. The campaign submits through `klt sim --backend batch --wait-for-capacity 600`. If the held-bias job is interrupted, `campaign.py run <id>` verifies the free-bias job before reusing it. The reports include per-sign startup, current, duty, delay and supply split, and a combined calibration and temperature record.

Run the undivided core's duty and offset study (#25) from a clean checkout on
a Spot fleet submit host. Use a `klt sim` client that can split deck lists
(tested with 0.10.14). If the client cannot locate `batch-fleet-provision.sh`,
set `KLT_BATCH_PROVISION_SCRIPT` to its path.

The driver submits the nominal grid and 32 paired MOS mismatch seeds
at each early-turn point and at the worst duty point from #18. Both solver
settings use the same seed. The driver checks the staged netlist against #18
and reads the comparator input devices' applied PSP threshold shifts from
ngspice. The per-run CSV includes every attempted
transient, its status, the deck and waveform hashes, and measurements in SI
units (duty is a fraction).

```
python3 sim/setup_env.py
python3 sim/rcosc-core/mismatch.py
```

The 538 decks run in fleet jobs of at most 180 units. The client waits up to
600 seconds for capacity. Under `.cache/rcosc-runs/<run-id>/`, the driver
saves `grid-request.json`, `grid-report.json`, and the collected
`grid/<unit>/` directories with `wave.txt`, `stdout.bin` and `stderr.bin`.
