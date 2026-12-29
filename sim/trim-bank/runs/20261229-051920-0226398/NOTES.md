# Completed run

Same run id as [`-partial`](../20261229-051920-0226398-partial/NOTES.md) and
[`-partial2`](../20261229-051920-0226398-partial2/NOTES.md), resumed once more.
`results.json` holds all 202 decks. 188 reuse committed logs after their deck,
staged-input and log hashes matched (the 44 staged files, OSDI objects and
netlist variants included, hashed the same as the archived run's). The other 14
(`sweep_typ_352` to `_376`, `sweep_rclo_000` to `_072`) ran on the batch fleet.
`logs.tar.gz` holds only those 14; the rest are in the two earlier archives.

The decoder and switch-resistance single runs were repeated locally.

To reproduce the report: `python3 sim/trim-bank/trim_report.py
sim/trim-bank/runs/20261229-051920-0226398` (keeps existing records that say the
same).

## Resume defect found and fixed

The first attempt at this resume also began resubmitting the archived sweep
decks: once a stage had an identity file from a new submission, restored logs
not listed in it were no longer matched against the committed hashes. That
resubmission was stopped and its jobs cancelled before any output was
collected. No data here comes from it. Fixed in `trim_campaign.output_of`, with
a test.

`sweep-rchi-r2` and `switch-r2` supersede the first revisions only in the run
pointer, commit and window wording; the measured numbers are unchanged.
