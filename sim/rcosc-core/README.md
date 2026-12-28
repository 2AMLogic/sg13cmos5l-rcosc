# rcosc-core

Measurements on the oscillator core (`design/rcosc.spice`), issue #4.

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
