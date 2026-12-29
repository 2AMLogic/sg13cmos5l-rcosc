# trim-bank

Sweeps of the trim bank (`design/rcosc_trim.spice`, decoder
`design/trim_decode.spice`), issue #5. Design and budgets:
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

The run is still **partial** (14 sweep decks missing): see
[the latest notes](runs/20261229-051920-0226398-partial2/NOTES.md).
