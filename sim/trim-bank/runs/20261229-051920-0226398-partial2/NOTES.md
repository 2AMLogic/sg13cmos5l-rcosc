# Second partial run: 14 sweep decks still missing

Same run id as [`-partial`](../20261229-051920-0226398-partial/NOTES.md), resumed.
`results.json` has all 184 decks that have completed (`"complete": false`);
`logs.tar.gz` adds only the 67 logs not in the first archive.

**Graded records written from this data:**
[`sweep-rchi`](../../records/20261229-051920-0226398-sweep-rchi.md) (all 384 codes, pass) and
[`switch`](../../records/20261229-051920-0226398-switch.md) (pass).

**Missing:** `sweep_typ_352` to `_376` (typical codes 352 to 383) and
`sweep_rclo_000` to `_072` (fast codes 0 to 79). The fleet refused capacity.

Observations, **not graded records**:

- `mos_tt` typical, codes 0 to 351: no failing pair, largest step -0.375 % (2 -> 3),
  nearest code 133 (15.981 MHz).
- `mos_tt` fast, codes 80 to 383: no failing pair, largest step -0.252 % (80 -> 81),
  nearest code in this range 306 (15.988 MHz).
- Decoder: 552 of 552 outputs match the select lines.
- MOS-corner windows (all complete), 25 C, 1.2 V:

| MOS | R*C | f(0) MHz | f(383) MHz | codes run | code | residual | below / above | worst step in window | coverage check |
|---|---|---|---|---|---|---|---|---|---|
| mos_ss | rclo | 30.371 | 14.042 | 288 to 304 | 293 | -0.0064 % | 293 / 90 | -0.1575 % | holds |
| mos_ss | rchi | 18.211 | 7.340 | 28 to 44 | 34 | +0.0090 % | 34 / 349 | -0.3628 % | holds |
| mos_ff | rclo | 32.170 | 14.534 | 311 to 327 | 317 | -0.0142 % | 317 / 66 | -0.1546 % | holds |
| mos_ff | rchi | 19.046 | 7.528 | 40 to 56 | 46 | -0.1415 % | 46 / 337 | -0.3545 % | holds |
| mos_sf | rclo | 31.084 | 14.233 | 297 to 313 | 302 | +0.0656 % | 302 / 81 | -0.1580 % | holds |
| mos_sf | rchi | 18.513 | 7.402 | 32 to 48 | 38 | +0.0797 % | 38 / 345 | -0.3606 % | holds |
| mos_fs | rclo | 31.588 | 14.387 | 304 to 320 | 310 | -0.0324 % | 310 / 73 | -0.1566 % | holds |
| mos_fs | rchi | 18.819 | 7.483 | 37 to 53 | 43 | -0.1489 % | 43 / 340 | -0.3556 % | holds |

## To finish

The graded `trim_report.py` needs one `results.json` with every deck. Restore
both `logs.tar.gz` archives into `.cache/trim-runs/20261229-051920-0226398/`
(`side/`, `sweep/`, `window/`, `ron/` + `<deck>/stdout.bin`, decks written with
`bank.compose`) and run `trim_campaign.py run 20261229-051920-0226398`: only
the 14 decks above are submitted. Run `python3 sim/setup_env.py` first.
`trim_report.py` stops at the first record that already exists (append-only), so
it needs a small change to skip `negative-control`, `sweep-rchi` and `switch`.
