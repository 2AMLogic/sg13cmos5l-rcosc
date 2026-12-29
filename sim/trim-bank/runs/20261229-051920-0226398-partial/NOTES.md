# Partial run: the sweep is not complete

`results.json` has `"complete": false`. 87 of 144 sweep decks and all 30 side
decks ran (netlists and decks from commit `0226398`). The batch fleet refused
capacity for the rest until the builder's time limit. The only records written
from this run are the two negative-control ones, whose data is complete.
Figures below are observations from the data, **not graded records**.

| Passives (`mos_tt`, 25 C, 1.2 V) | codes collected | failing adjacent pairs | largest step | code nearest 16 MHz in the collected range |
|---|---|---|---|---|
| typical | 0 to 231 | 0 of 231 | -0.375 % (2 -> 3) | 133: 15.981 MHz |
| fast (`res_bcs`, x0.75) | 80 to 383 | 0 of 303 | -0.252 % (80 -> 81) | 306: 15.988 MHz |
| slow (`res_wcs`, x1.25) | 0 to 159 | 0 of 159 | -0.414 % (0 -> 1) | 40: 16.006 MHz |

Endpoints at the other four MOS corners and both R*C extremes (`end_*`) all
bracket 16 MHz. Tight-solver re-runs that have a sweep counterpart differ by at
most 0.021 %.

**A check fails.** `mos_tt`, typical passives, 125 C: frequency over 8.5 to
10 us differs from the sweep window by -0.26 % at code 0 and -0.07 % at code
192 (bound 0.05 %). At 25 C it is under 0.003 %. A likely cause is the floating
switch nodes of off segments settling by leakage; this was not isolated. The
25 C calibration sweeps are not affected by this measurement, but a 125 C
held-code number from the short window would be.

**Still to run:** typical codes 232 to 383, fast 0 to 79, slow 160 to 383, the
MOS-corner code windows, and the switch-resistance budget run.

`logs.tar.gz` holds the simulator logs. To reuse them, unpack each
`<deck>.stdout` as `.cache/trim-runs/20261229-051920-0226398/<stage>/<deck>/stdout.bin`
(`<stage>` is `sweep` for `sweep_*`, else `side`), stage the inputs there with
`bank.stage(..., variants=trim_campaign.variants())`, write each deck with
`bank.compose`, and run `trim_campaign.py run 20261229-051920-0226398`; it
submits only the decks without a complete log. A fresh `run` also works.
