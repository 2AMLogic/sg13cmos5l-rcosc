"""Summarize the MoM campaign against the post-#18 baseline and the trim target."""

from __future__ import annotations

import json
from dataclasses import replace

import campaign
import deck

BASELINE = "20261229-192612-814f9ad-verify"
#: verify.py on the MoM core: the same 45 supply and temperature points at TC = 0.
MOM_GRID = "20270101-175655-ad47a00-verify"
TARGET_HZ = 16e6
CENTRE_BAND = 0.005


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
    bound = run.data["convergence_bound"]
    # The same settling, output-clock and convergence verdict as the core records.
    failed = []
    changes = []
    conditions = [p for p in campaign.natural_points() if p.solver == "base"]
    for p in conditions:
        a, b = (points[replace(p, solver=s).id] for s in campaign.SOLVERS)
        if not campaign.converged(a, b, bound):
            failed.append(p.id)
        if a.get("t_core_s") and b.get("t_core_s"):
            changes.append(abs(b["t_core_s"] / a["t_core_s"] - 1))

    def frequency(p):
        return points[p.id]["f_out_hz"] if p.id not in failed else None

    def mhz(f):
        return "unverified" if f is None else f"{f / 1e6:.4f}"

    run_id = run.data["run_id"]
    body = ["# Metal timing capacitor on the undivided core (issue #19)", "",
            f"- Record: `{run_id}-cap`",
            f"- Run [{run_id}](../runs/{run_id}/results.json), commit `{run.data['git_commit']}`, "
            f"netlist `design/rcosc.spice` sha256 `{run.data['netlist_sha256']}`, "
            f"PDK `{run.data['inputs']['pdk_commit']}`",
            "- No spec row is ratified (issue #1), so nothing here is a grade against the specification.",
            "", "The bench measures CLK_OUT with both comparators, latch, driver and 20 fF output load, "
            "so every frequency below includes comparator delay. "
            "The capacitor spread k = 0.75, 1, 1.25 and the temperature coefficient of ±100 ppm/K about "
            "25 °C are the **assumed** figures of "
            "[decision record 0001](../../../spec/decision-records/0001-timing-capacitor.md). They are "
            "not PDK corners: every deck loads the `cap_typ` section, and the PDK's `cap_bcs` and "
            "`cap_wcs` sections load the same model. The deck applies them as the multiplier of the "
            "timing MoM alone, "
            "k × (1 + TC × 10⁻⁶ × (T − 25)). The wiring allowances (50 fF on CAP, 5 fF per comparator "
            "node) are not scaled.", "",
            f"Checked {len(conditions)} free-bias operating points at both solver settings. "
            f"{len(failed)} failed the output clock, settling or the {100 * bound:g}% convergence bound."]
    if changes:
        body.append(f"Largest base-to-tight period difference was {100 * max(changes):.4f}%.")
    if failed:
        body.append("Failed points: " + ", ".join(failed))
    f_nom = frequency(nominal)
    body += ["", "## Device substitution at fixed timing resistance", "",
             f"`mos_tt`, `res_typ`, 27 °C, 1.20 V, k = 1 and TC = 0. The post-#18 core with the ideal "
             f"400 fF capacitor measured {mhz(reference)} MHz ([record]({BASELINE}.md)). The same core "
             f"with the MoM capacitor measured {mhz(f_nom)} MHz."]
    centred = f_nom is not None and abs(f_nom / TARGET_HZ - 1) <= CENTRE_BAND
    if f_nom is not None:
        error = f_nom / TARGET_HZ - 1
        body.append(f"Change from the ideal-capacitor baseline {(f_nom - reference) / 1e3:+.2f} kHz "
                    f"({100 * (f_nom / reference - 1):+.3f}%). Error from 16.000 MHz {100 * error:+.3f}% "
                    f"({'pass' if centred else 'FAIL'} against ±{100 * CENTRE_BAND:g}%).")
    grid = campaign.HERE / "runs" / MOM_GRID / "results.json"
    if grid.is_file():
        new = json.loads(grid.read_text())
        # only a grid of this run's netlist, and only points both runs verified
        if new["netlist_sha256"]["chosen"] == run.data["netlist_sha256"]:
            units = [u for u in new["points"] if u.startswith("chosen_") and u.endswith("_base")]
            tight = lambda d, u: d["points"][u[:-len("base")] + "tight"]
            ratios = [new["points"][u]["f_out_hz"] / old["points"][u]["f_out_hz"] - 1 for u in units
                      if all(campaign.converged(d["points"][u], tight(d, u), bound) for d in (old, new))]
            body.append(f"Over {len(ratios)} of the {len(units)} supply, temperature and MOS points "
                        f"that both [verify]({MOM_GRID}.md) grids cover (`res_typ`, TC = 0), the change "
                        f"is between {100 * min(ratios):+.3f}% and {100 * max(ratios):+.3f}%.")
    body += ["", "The change comes from the drawn size (the model gives 404.1 fF where the ideal "
             "capacitor was 400 fF) and from the model's series resistance and inductance. Schematic simulation "
             "cannot show the rest: grounding MINUS shorts the model's substrate branch, which is on the "
             "MINUS side only, and the model has no coupling from the timing node to substrate or to "
             "neighbouring wires. That needs layout extraction. "
             "[Geometry and multiplier checks](20261230-035038-0df6b59-cap-inputs.md)", "",
             "## Calibration range at 25 °C and 1.20 V", "",
             "Frequencies (MHz) of the fixed core at each joint corner. The last column interpolates "
             "the measured period to 62.5 ns between adjacent k settings: it is the multiplier of the "
             "drawn 404.1 fF MoM that gives 16 MHz at that MOS and resistor corner. A missing bracket "
             "or an unverified clock yields no estimate.", "",
             "| MOS | Resistor | k=0.75 | k=1 | k=1.25 | MoM multiplier at 16 MHz |",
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
        body += ["", "## Trim range needed (for #5 and #23)", "",
                 f"Untrimmed, the fixed core spans {mhz(min(raw))} to {mhz(max(raw))} MHz over these "
                 f"{len(raw)} points, a ratio of {max(raw) / min(raw):.3f}. Reaching 16 MHz takes a "
                 f"frequency correction between {100 * (TARGET_HZ / max(raw) - 1):+.2f}% and "
                 f"{100 * (TARGET_HZ / min(raw) - 1):+.2f}%.", "",
                 f"In drawn capacitance: a die whose MoM is at k needs the multiplier above divided by "
                 f"k. Over k = {min(factors):g} to {max(factors):g} that is {low:.3f} to {high:.3f} × the "
                 f"drawn 404.1 fF ({high / low:.3f}:1), with this timing resistor and the 50 fF allowance "
                 f"unchanged. Decision record 0001 gives 2.16:1 for R·C alone. The measured ratio is "
                 f"wider: the MoM also has to make up for the part of the timing-node capacitance that "
                 f"does not scale with k (the 50 fF allowance at least), and comparator delay is in it. "
                 f"Code headroom at each end and the bank's own wiring come on top.", "",
                 "The #5 bank is not on this core. It replaces the timing capacitor in the earlier "
                 "divide-by-two circuit, with a 1 × 39 µm timing resistor. There its ten endpoint pairs "
                 "gave f(0) / f(383) between 2.16 and 2.53, and bracketed 16 MHz with at least 34 codes "
                 "below and 66 above the selected code "
                 "([bank coverage](../../trim-bank/records/20261229-051920-0226398-coverage.md)). "
                 "Those figures do not transfer: this core has a 1 × 287.7 µm resistor, a smaller delay "
                 "share, and a fixed capacitor smaller than the bank's minimum. Whether the bank covers "
                 "the range above on this core is for the endpoint sweep of issue #23 to show."]
    else:
        body += ["", "## Trim range needed (for #5 and #23)", "",
                 "Unverified: not every joint corner brackets 16 MHz between measured k settings."]
    body += ["", "## Supply and temperature grid", "",
             "`res_typ` and k = 1. Each TC sign is held through its temperature sweep. Startup, duty, "
             "current and delay per point are in the run JSON.", "",
             "| MOS | T (°C) | TC (ppm/K) | 1.08 V (MHz) | 1.20 V (MHz) | 1.32 V (MHz) |",
             "|---|---:|---:|---:|---:|---:|"]
    drift = []
    for mos in campaign.MOS:
        at_cal = frequency(deck.Point(mos=mos, temp=25))
        for tc in run.data["cap_tc_ppm"]:
            box = []
            for t in campaign.RES_TEMPS:
                freqs = [frequency(deck.Point(mos=mos, temp=t, vdd=v, cap_tc_ppm=tc))
                         for v in campaign.SUPPLIES]
                box += freqs
                body.append(f"| {mos} | {t} | {tc:+d} | " + " | ".join(map(mhz, freqs)) + " |")
            if at_cal is None or any(f is None for f in box):
                drift.append(f"| {mos} | {tc:+d} | unverified | unverified |")
            else:
                drift.append(f"| {mos} | {tc:+d} | {100 * (min(box) / at_cal - 1):+.2f}% | "
                             f"{100 * (max(box) / at_cal - 1):+.2f}% |")
    body += ["", "Lowest and highest of the nine points above against the same corner at 25 °C and "
             "1.20 V. This is an untrimmed core at nominal passives, not the trimmed drift of the "
             "proposed spec.", "",
             "| MOS | TC (ppm/K) | lowest | highest |", "|---|---:|---:|---:|", *drift]
    path = campaign.HERE / "records" / f"{run_id}-cap.md"
    with path.open("x") as handle:
        handle.write("\n".join(body) + "\n")
    print(path)
    return not failed and centred and bracketed
