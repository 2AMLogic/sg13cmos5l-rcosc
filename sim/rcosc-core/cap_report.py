"""Summarize the MoM campaign against the post-#18 baseline and the trim target."""

from __future__ import annotations

import json
from dataclasses import replace

import campaign
import deck

BASELINE = "20261229-192612-814f9ad-verify"
TARGET_HZ = 16e6


def trim_scale(factors, frequencies):
    """Interpolate period against effective MoM multiplier, only inside a measured bracket."""
    if any(a <= b for a, b in zip(frequencies, frequencies[1:])):
        return None
    for lo, hi, f_lo, f_hi in zip(factors, factors[1:], frequencies, frequencies[1:]):
        if f_lo >= TARGET_HZ >= f_hi:
            return lo + (hi - lo) * (1 / TARGET_HZ - 1 / f_lo) / (1 / f_hi - 1 / f_lo)
    return None


def write(run) -> bool:
    old = json.loads((campaign.HERE / "runs" / BASELINE / "results.json").read_text())
    nominal = deck.Point()
    reference = old["points"][f"chosen_{nominal.id}"]["f_out_hz"]
    points = run.points
    # Use the same settling, output-clock and convergence gates as the core records.
    failed = []
    changes = []
    conditions = [p for p in campaign.natural_points() if p.solver == "base"]
    for p in conditions:
        a, b = (points[replace(p, solver=s).id] for s in campaign.SOLVERS)
        if not all(x.get("clock_ok") and x.get("settled") for x in (a, b)):
            failed.append(p.id)
            continue
        delta = abs(b["t_core_s"] / a["t_core_s"] - 1)
        changes.append(delta)
        if delta > campaign.CONVERGENCE_BOUND:
            failed.append(p.id)

    def frequency(p):
        return points[p.id]["f_out_hz"] if p.id not in failed else None

    def mhz(f):
        return "unverified" if f is None else f"{f / 1e6:.4f}"

    run_id = run.data["run_id"]
    body = ["# Metal timing capacitor on the undivided core", "",
            f"Run [{run_id}](../runs/{run_id}/results.json), commit `{run.data['git_commit']}`, "
            f"DUT SHA-256 `{run.data['netlist_sha256']}`, PDK `{run.data['inputs']['pdk_commit']}`.",
            "", "The bench measures CLK_OUT with both comparators, latch, driver and 20 fF output load. "
            "Decision record 0001 assumes k = 0.75, 1, 1.25 and TC = ±100 ppm/K relative to 25 °C. "
            "Only the timing MoM multiplier is k × (1 + TC × 10⁻⁶ × (T − 25)). "
            "The cap_typ section loads the common nominal model. Wiring allowances stay fixed.", "",
            f"Checked {len(conditions)} "
            f"free-bias operating points at both solver settings. {len(failed)} failed clock, settling "
            f"or the {100 * campaign.CONVERGENCE_BOUND:g}% convergence gate."]
    if changes:
        body.append(f"Largest base-to-tight period difference on settled clocks was {100 * max(changes):.4f}%.")
    if failed:
        body.append("Failed points: " + ", ".join(failed))
    f_nom = frequency(nominal)
    body += ["", "## Device substitution at fixed timing resistance", "",
             f"mos_tt, res_typ, 27 °C, 1.20 V, k=1 and TC=0. The post-#18 ideal 400 fF baseline "
             f"measured {mhz(reference)} MHz ([record]({BASELINE}.md)). The MoM core measured "
             f"{mhz(f_nom)} MHz."]
    centred = f_nom is not None and abs(f_nom / TARGET_HZ - 1) <= 0.005
    if f_nom is not None:
        error = f_nom / TARGET_HZ - 1
        body.append(f"Change from baseline {(f_nom - reference) / 1e3:+.2f} kHz "
                    f"({100 * (f_nom / reference - 1):+.3f}%). Error from 16.000 MHz {100 * error:+.3f}% "
                    f"({'pass' if centred else 'FAIL'} within ±0.5%).")
    body += ["The model includes the drawn capacitance and series R and L. Grounding MINUS shorts "
             "its substrate branch. Coupling onto CAP from the layout requires extraction.", "",
             "## Calibration range at 25 °C and 1.20 V", "",
             "The three frequencies (MHz) are measured on the fixed core. The last column interpolates "
             "the measured period to 62.5 ns between adjacent k settings. A missing bracket or "
             "unverified clock yields no trim estimate.", "",
             "| MOS | Resistor | k=0.75 | k=1 | k=1.25 | effective MoM multiplier at 16 MHz |",
             "|---|---|---:|---:|---:|---:|"]
    factors = run.data["cap_factors"]
    trims, raw = [], []
    for mos in campaign.MOS:
        for res in campaign.RES_CORNERS:
            freqs = [frequency(deck.Point(mos=mos, res=res, cap_factor=k, temp=25)) for k in factors]
            k16 = None
            if all(f is not None for f in freqs):
                raw.extend(freqs)
                k16 = trim_scale(factors, freqs)
                if k16 is not None:
                    trims.append(k16)
            row = [mos, res, *map(mhz, freqs), "unverified" if k16 is None else f"{k16:.5f}"]
            body.append("| " + " | ".join(row) + " |")
    bracketed = len(trims) == len(campaign.MOS) * len(campaign.RES_CORNERS)
    if bracketed:
        low, high = min(trims) / max(factors), max(trims) / min(factors)
        body += ["", f"Fixed-core CLK_OUT spans {mhz(min(raw))}–{mhz(max(raw))} MHz. "
                 f"To reach 16 MHz the frequency correction ranges from "
                 f"{100 * (TARGET_HZ / max(raw) - 1):+.2f}% to {100 * (TARGET_HZ / min(raw) - 1):+.2f}%. "
                 f"At this RTIM, dividing the effective target multiplier by the actual process k "
                 f"gives a drawn-equivalent trim range of {low:.3f}–{high:.3f} × the fixed MoM "
                 f"({high / low:.3f}:1, before code headroom and wiring changes).",
                 "", "The #5 bank replaces CTIM, has 384 legal codes and uses its own 1 × 39 µm RTIM "
                 "and divide-by-two output. Its ten measured endpoint pairs bracketed 16 MHz with at "
                 "least 34 codes below and 66 above the selected code on that circuit. Its absolute "
                 "code range on this undivided core needs the #23 migration and endpoint sweep. "
                 "[Bank coverage](../../trim-bank/records/20261229-051920-0226398-coverage.md)"]
    else:
        body += ["", "Trim range unverified across the full joint grid."]
    body += ["", "## Post-#18 voltage and temperature grid", "",
             "res_typ and k=1. Full per-point startup, duty, current, delay and settling measurements "
             "are in the run JSON. Each TC sign is held constant through its temperature sweep.", "",
             "| MOS | T (°C) | TC (ppm/K) | 1.08 V (MHz) | 1.20 V (MHz) | 1.32 V (MHz) |",
             "|---|---:|---:|---:|---:|---:|"]
    for mos in campaign.MOS:
        for t in campaign.RES_TEMPS:
            for tc in run.data["cap_tc_ppm"]:
                freqs = [frequency(deck.Point(mos=mos, temp=t, vdd=v, cap_tc_ppm=tc))
                         for v in campaign.SUPPLIES]
                body.append(f"| {mos} | {t} | {tc:+d} | " + " | ".join(map(mhz, freqs)) + " |")
    path = campaign.HERE / "records" / f"{run_id}-cap.md"
    with path.open("x") as handle:
        handle.write("\n".join(body) + "\n")
    print(path)
    return not failed and centred and bracketed
