# rcosc-core

Measurements on the oscillator core (`design/rcosc.spice`), issues #4 and #18.
`options.py` compares circuit options against supply sensitivity; `verify.py`
runs the committed netlist beside the #4 baseline over supply, temperature and
MOS corners. Records before `-verify` of #18 are of the divide-by-two core.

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

For the undivided core's duty and offset study (#25), run the nominal grid and
32 paired local MOS mismatch seeds at each early-turn point and at the worst
duty point from #18. Both solver settings use the same seed. The driver checks
the staged netlist against #18 and reads the comparator input devices' applied
PSP threshold shifts from ngspice. The per-run CSV includes every attempted
transient, its status, the deck and waveform hashes, and measurements in SI
units (duty is a fraction).

```
python3 sim/setup_env.py
python3 sim/rcosc-core/mismatch.py --jobs 8
```
