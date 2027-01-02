#!/usr/bin/env python3
"""Write the record of one mismatch.py run from its draws.csv and inputs.json.

    python3 sim/rcosc-core/mismatch_report.py sim/rcosc-core/runs/<id>-mismatch

Every figure is computed from those two files, the fleet report the driver
left beside the run's scratch directory, and the earlier run named in
PREVIOUS, which the record cites for comparison. The tables use the base
solver; the tight one is the convergence check.

The units the driver planned are the denominators. A planned unit without a
row is listed as missing; a repeated or unplanned row, or one that disagrees
with the fleet report, is refused and no record is written.
"""

from __future__ import annotations

import csv
import json
import math
import shutil
import sys
from pathlib import Path

import campaign
import deck
import mismatch

HERE = Path(__file__).resolve().parent
#: The #25 study of the core with the ideal 400 fF timing capacitor.
PREVIOUS = "20261230-035641-cbd8797-mismatch"
#: Proposed R8 duty interval (not ratified, so nothing is graded against it).
DUTY_BOUNDS = (0.48, 0.52)
SUPPLIES = campaign.SUPPLIES
FLEET = ("grid-request.json", "grid-report.json")
NUMBERS = ("temp_c", "vdd", "graded_periods", "threshold_unreached_cycles", "t_core_s",
           "f_out_hz", "duty_mean", "duty_min", "duty_max", "t_prop_h_s", "t_prop_l_s",
           "cap_minus_vh_max_v", "mhil_delvto_v", "mhir_delvto_v", "mlil_delvto_v",
           "mlir_delvto_v")
SHIFTS = ("mhil", "mhir", "mlil", "mlir")
#: Printed for a statistic that the settled transients do not define.
NA = "not available"


def load(run: Path) -> tuple[list[dict], dict]:
    with (run / "draws.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    for row in rows:
        row["seed"] = int(row["seed"])
        for key in NUMBERS:
            row[key] = float(row[key]) if row[key] else None
        row["mismatch"] = row["mos_section"].endswith("_mismatch")
        row["mos"] = row["mos_section"].removesuffix("_mismatch")
        row["point"] = (row["mos"], row["temp_c"], row["vdd"])
    return rows, json.loads((run / "inputs.json").read_text())


def reconcile(rows: list[dict], reference: dict, units: list[dict] | None = None) -> list[dict]:
    """One row per unit the driver planned from ``reference``, in its order. A
    planned unit with no row gets one with status "missing". ``units`` are the
    fleet report's; a run collected locally has none."""
    planned = {(p.mos, p.temp, p.vdd, p.solver, seed): f"{p.id}_{seed}"
               for p, seed in mismatch.jobs(reference)}
    found, fleet_units, problems = {}, {}, []
    for row in rows:
        key = (row["mos_section"], row["temp_c"], row["vdd"], row["solver"], row["seed"])
        if key in found or key not in planned:
            problems.append(f"{'repeated' if key in found else 'unplanned'} row {key}")
        found[key] = row
    for u in units or ():
        if u["id"] in fleet_units or u["id"] not in planned.values():
            problems.append(f"{'repeated' if u['id'] in fleet_units else 'unplanned'} "
                            f"fleet unit {u['id']}")
        fleet_units[u["id"]] = u
    out = []
    for key, unit in planned.items():
        row, u = found.get(key), fleet_units.get(unit, {})
        if row is None:
            section, temp, vdd, solver, seed = key
            mos = section.removesuffix("_mismatch")
            detail = "no row in draws.csv"
            if units is not None:
                detail += f"; fleet unit status: {u.get('status', 'not in the report')}"
            row = {"mos_section": section, "temp_c": temp, "vdd": vdd, "solver": solver,
                   "seed": seed, "mos": mos, "mismatch": mos != section,
                   "point": (mos, temp, vdd), "status": "missing", "detail": detail}
        elif units is not None and (row["status"] != "failed" or row["wave_sha256"]):
            # a row with measurements must come from this unit's deck and waveform
            want = ("pass", row["deck_sha256"], row["wave_sha256"])
            if (u.get("status"), u.get("deck_sha256"),
                    (u.get("output_sha256") or {}).get("wave.txt")) != want:
                problems.append(f"row {key} is not the result of fleet unit {unit}")
        out.append(row)
    if problems:
        raise ValueError("draws.csv does not match the planned units:\n  " + "\n  ".join(problems))
    return out


def mean_sd(values: list[float], digits: int, scale: float = 1) -> str:
    """Mean ± sample standard deviation, as far as the draws define them."""
    if not values:
        return NA
    mean = math.fsum(values) / len(values)
    if len(values) == 1:
        return f"{scale * mean:.{digits}f} (one draw, SD {NA})"
    sd = math.sqrt(math.fsum((v - mean) ** 2 for v in values) / (len(values) - 1))
    return f"{scale * mean:.{digits}f} ± {scale * sd:.{digits}f}"


def duty_span(draws: list[dict]) -> str:
    return (f"{pct(min(r['duty_min'] for r in draws), 3)}–"
            f"{pct(max(r['duty_max'] for r in draws), 3)}" if draws else NA)


def mhz(draws: list[dict]) -> list[float]:
    return [r["f_out_hz"] / 1e6 for r in draws]


def mhz_span(draws: list[dict]) -> str:
    return f"{min(mhz(draws)):.4f}–{max(mhz(draws)):.4f}" if draws else NA


def early(row: dict) -> bool:
    return bool(row["threshold_unreached_cycles"])


def outside(row: dict) -> tuple[bool, bool]:
    return row["duty_min"] < DUTY_BOUNDS[0], row["duty_max"] > DUTY_BOUNDS[1]


def summarize(rows: list[dict]) -> dict:
    """The record's figures. Draws that did not settle are listed, not averaged."""
    good = [r for r in rows if r["status"] == "settled"]
    base = [r for r in good if r["solver"] == "base"]
    nominal = {r["point"]: r for r in base if not r["mismatch"]}
    points = sorted({r["point"] for r in rows if r["mismatch"]},
                    key=lambda p: (campaign.MOS.index(p[0]), p[1], p[2]))
    draws = {p: sorted((r for r in base if r["mismatch"] and r["point"] == p),
                       key=lambda r: r["seed"]) for p in points}
    tight = {(r["mos_section"], r["temp_c"], r["vdd"], r["seed"]): r
             for r in good if r["solver"] == "tight"}
    pairs = [(r, tight[key]) for r in base
             if (key := (r["mos_section"], r["temp_c"], r["vdd"], r["seed"])) in tight]

    def period_change(mismatch: bool) -> float | None:
        return max((abs(b["t_core_s"] / a["t_core_s"] - 1) for a, b in pairs
                    if a["mismatch"] == mismatch), default=None)

    return {
        "rows": rows, "nominal": nominal, "points": points, "draws": draws,
        "not_settled": [r for r in rows if r["status"] != "settled"],
        "pairs": len(pairs),
        "period_change": {"nominal": period_change(False), "mismatch": period_change(True)},
        "duty_change": max((abs(b[k] - a[k]) for a, b in pairs
                            for k in ("duty_min", "duty_max")), default=None),
        "solver_disagreements": sum(early(a) != early(b) or outside(a) != outside(b)
                                    for a, b in pairs),
    }


def supply_changes(nominal: dict) -> list[float]:
    """|f(1.32 V) - f(1.08 V)| / f(1.20 V) of each MOS and temperature pair that
    settled at all three supplies."""
    lo, mid, hi = SUPPLIES
    return [abs(nominal[m, t, hi]["f_out_hz"] - nominal[m, t, lo]["f_out_hz"])
            / nominal[m, t, mid]["f_out_hz"] for m, t, v in nominal
            if v == mid and (m, t, lo) in nominal and (m, t, hi) in nominal]


def pct(x: float, digits: int) -> str:
    return f"{100 * x:.{digits}f}"


def pct_or_na(x: float | None, digits: int, unit: str = "%") -> str:
    return NA if x is None else pct(x, digits) + unit


def nominal_table(s: dict) -> list[str]:
    lines = ["| MOS | °C | " + " | ".join(f"{v:.2f} V" for v in SUPPLIES) + " |",
             "|---|---:|" + "---:|" * len(SUPPLIES)]
    for mos in campaign.MOS:
        for temp in campaign.RES_TEMPS:
            cells = []
            for vdd in SUPPLIES:
                r = s["nominal"].get((mos, float(temp), vdd))
                cells.append("not settled" if r is None else
                             f"{pct(r['duty_min'], 4)}–{pct(r['duty_max'], 4)}"
                             + (" †" if early(r) else ""))
            lines.append(f"| `{mos}` | {temp} | " + " | ".join(cells) + " |")
    return lines


def point_cells(point: tuple) -> str:
    mos, temp, vdd = point
    return f"| `{mos}` | {temp:g} | {vdd:.2f} |"


def duty_table(s: dict) -> list[str]:
    lines = ["| MOS | °C | VDD (V) | Draws | Cycle duty range (%) | Mean duty ± SD (%) | "
             f"Below {pct(DUTY_BOUNDS[0], 0)}% | Early turn |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for p in s["points"]:
        d = s["draws"][p]
        counts = (sum(outside(r)[0] for r in d), sum(early(r) for r in d)) if d else (NA, NA)
        lines.append(f"{point_cells(p)} {len(d)} | {duty_span(d)} | "
                     f"{mean_sd([r['duty_mean'] for r in d], 3, 100)} | "
                     f"{counts[0]} | {counts[1]} |")
    return lines


def frequency_table(s: dict) -> list[str]:
    lines = ["| MOS | °C | VDD (V) | Nominal (MHz) | Draw range (MHz) | Mean ± sample SD (MHz) |",
             "|---|---:|---:|---:|---:|---:|"]
    for p in s["points"]:
        d, nominal = s["draws"][p], s["nominal"].get(p)
        cell = f"{nominal['f_out_hz'] / 1e6:.4f}" if nominal else "not settled"
        lines.append(f"{point_cells(p)} {cell} | {mhz_span(d)} | {mean_sd(mhz(d), 4)} |")
    return lines


def shifts(row: dict) -> tuple[float, ...]:
    return tuple(row[f"{dev}_delvto_v"] for dev in SHIFTS)


def minus(text: str) -> str:
    return text.replace("-", "−")


def shift_text(volts: tuple[float, ...]) -> str:
    return ", ".join(minus(f"{1e3 * v:+.3f}") for v in volts)


def shifts_by_seed(rows: list[dict], seeds: list[int]) -> dict[int, set]:
    return {seed: {shifts(r) for r in rows if r["mismatch"] and r["seed"] == seed
                   and r["status"] == "settled"} for seed in seeds}


def against_reference(s: dict, reference: dict) -> dict:
    """The nominal grid beside the verify run the driver was bound to."""
    same, changes = 0, []
    rows = [r for r in s["rows"] if not r["mismatch"] and r["status"] == "settled"]
    for r in rows:
        p = deck.Point(mos=r["mos"], temp=r["temp_c"], vdd=r["vdd"], solver=r["solver"])
        ref = reference["points"][f"chosen_{p.id}"]
        same += r["wave_sha256"] == ref["wave_sha256"]
        changes.append(abs(r["t_core_s"] / ref["t_core_s"] - 1))
    return {"rows": len(rows), "same_waveform": same, "period_change": max(changes)}


def comparison_table(s: dict, old: dict) -> list[str]:
    lines = ["| MOS | °C | VDD (V) | Cycle duty range (%), ideal | with MoM | "
             "Draw range (MHz), ideal | with MoM | Mean frequency change (%) |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for p in s["points"]:
        a, b = old["draws"][p], s["draws"][p]
        change = NA
        if a and b:
            means = [math.fsum(mhz(d)) / len(d) for d in (a, b)]
            change = minus(f"{100 * (means[1] / means[0] - 1):+.3f}")
        lines.append(f"{point_cells(p)} {duty_span(a)} | {duty_span(b)} | {mhz_span(a)} | "
                     f"{mhz_span(b)} | {change} |")
    return lines


def fleet(report: dict) -> dict:
    """Jobs, client version and capacity waits from the klt report of the grid:
    one block per job of a split deck list, or the single job's own."""
    remote = report["environment"]["remote"]
    blocks = remote.get("shards") or [remote]
    retries = remote.get("capacity_retry_passes") or {}
    return {"jobs": [b["job_id"] for b in blocks], "status": report["status"],
            "units": report["unit_count"], "passed": report["passed"],
            "client": blocks[0].get("remote", blocks[0])["client_klt_version"],
            "provider": remote["provider"],
            "capacity_wait_s": blocks[0]["capacity_wait"]["requested_s"],
            "retried": sum(bool(v) for v in retries.values())}


def markdown(run_id: str, s: dict, inputs: dict, netlist: str, reference: dict,
             old: dict, old_inputs: dict, job: dict) -> str:
    sha = inputs["sha256"]["dut.spice"]
    nominal, points = s["nominal"], s["points"]
    if not nominal:
        raise ValueError(f"{run_id}: no nominal point settled, so there is nothing to report")
    cap = next(ln for ln in netlist.splitlines() if " cap_cmomi " in ln)
    solver = deck.SOLVER
    rows = s["rows"]
    conditions = {r["point"] for r in rows if not r["mismatch"]}
    settled_both = sum(all(r["status"] == "settled" for r in rows
                           if not r["mismatch"] and r["point"] == p) for p in conditions)
    marked = [p for p, r in nominal.items() if early(r)]
    worst = min(nominal, key=lambda p: nominal[p]["duty_min"])
    lowest, highest = (f(r[k] for r in nominal.values())
                       for f, k in ((min, "duty_min"), (max, "duty_max")))
    typical = nominal.get(("mos_tt", 27.0, 1.2))
    ref = against_reference(s, reference)
    seeds = sorted({r["seed"] for r in rows if r["mismatch"]})
    by_seed, old_by_seed = (shifts_by_seed(x["rows"], seeds) for x in (s, old))
    steady = {seed: next(iter(v)) for seed, v in by_seed.items() if len(v) == 1}
    same_shifts = sum(by_seed[x] == old_by_seed[x] for x in seeds)
    lost = {kind: [r for r in s["not_settled"] if r["mismatch"] == kind] for kind in (True, False)}
    draws = [r for p in points for r in s["draws"][p]]
    attempted = sum(r["mismatch"] and r["solver"] == "base" for r in rows)
    w = s["draws"].get(worst, [])
    inside = sum(not any(outside(r)) for r in w)
    below_points = sum(any(outside(r)[0] for r in s["draws"][p]) for p in points)
    w_old = old["draws"].get(worst, [])
    period = 1 / nominal[worst]["f_out_hz"]
    vh = [1e3 * nominal[p]["cap_minus_vh_max_v"] for p in marked]
    every = sum(nominal[p]["threshold_unreached_cycles"] == nominal[p]["graded_periods"]
                and nominal[p]["cap_minus_vh_max_v"] < 0 for p in marked)
    low, high = (pct(b, 0) for b in DUTY_BOUNDS)
    name = "`{}`, {:g} °C, {:.2f} V".format
    changes, pairs = supply_changes(nominal), len(conditions) // len(SUPPLIES)
    pairs_text = (f"the {pairs}" if len(changes) == pairs else
                  f"the {len(changes)} (of {pairs}) fully settled")

    if typical and None not in (typical["t_prop_h_s"], typical["t_prop_l_s"]):
        typical_text = (
            f"At 27 °C and 1.20 V in `mos_tt`, DRV reverses {1e9 * typical['t_prop_h_s']:.2f} ns "
            f"after CAP crosses VH and {1e9 * typical['t_prop_l_s']:.2f} ns after CAP crosses VL. "
            f"This gives {pct(typical['duty_mean'], 2)}% duty at "
            f"{typical['f_out_hz'] / 1e6:.3f} MHz. ")
    else:
        typical_text = f"The delays at 27 °C and 1.20 V in `mos_tt` are {NA}. "
    marked_text = (
        f"At {every} of the {len(marked)} marked points, CAP missed the instantaneous high "
        "threshold in every graded driver cycle. The peak of the sampled difference `CAP − VH` "
        f"ranged from {minus(f'{min(vh):.2f}')} to {minus(f'{max(vh):.2f}')} mV across the "
        "marked points. " if marked else "No settled nominal point is marked. ")
    coverage = (", and they cover the lowest nominal duty" if worst in marked else
                f", with the lowest nominal duty, {name(*worst)}" if worst in points else
                f". The lowest settled nominal duty, {name(*worst)}, has no draws")
    readbacks = (
        "With mismatch enabled, the readbacks for MHIL, MHIR, MLIL and MLIR were "
        + " and ".join(f"{shift_text(v)} mV for seed {seed}"
                       for seed, v in list(steady.items())[:2])
        if steady else "With mismatch enabled, no seed has a consistent settled readback")
    repeated = (f"the {len(points)} PVT points and both solvers" if not lost[True] else
                "that seed's settled transients")
    worst_text = (
        f"At the nominal worst point, the high threshold remained unreached in "
        f"{sum(early(r) for r in w)} of {len(w)} draws, while {inside} draws had duty inside "
        f"{low}–{high}%. " if w else "No draw settled at the nominal worst point. ")

    body = [
        "# Duty cycle and MOS mismatch on the core with the metal timing capacitor", "",
        "Characterization for issue #52: the issue #25 study repeated on the committed core, "
        "whose timing capacitor is the `cap_cmomi` of issue #19. No spec row is ratified "
        "(issue #1), so nothing here is a grade.", "",
        "## What this record supersedes", "",
        f"[Record {PREVIOUS}]({PREVIOUS}.md) measured the core with an ideal 400 fF timing "
        f"capacitor, DUT SHA-256 `{old_inputs['sha256']['dut.spice']}`. The committed core has a "
        f"`cap_cmomi` in its place, SHA-256 `{sha}`, so the duty and frequency figures of that "
        "record no longer describe it. This record replaces them. The earlier record and its "
        "run are unchanged, and its figures are quoted under \"Change from the ideal-capacitor "
        "core\" for comparison only.", "",
        "## Circuit and measurement", "",
        f"- Run `{run_id}`, testbench commit `{inputs['git_commit'][:7]}`. "
        f"[Per-run measurements](../runs/{run_id}/draws.csv), "
        f"[input hashes](../runs/{run_id}/inputs.json) and the fleet's "
        f"[request](../runs/{run_id}/{FLEET[0]}) and [report](../runs/{run_id}/{FLEET[1]}).",
        f"- [DUT netlist](../../../design/rcosc.spice), SHA-256 `{sha}`. It is the netlist that "
        f"[verify run {inputs['reference']}]({inputs['reference']}.md) graded, which the driver "
        "checks before it submits.",
        f"- Timing capacitor: `{cap}`. Every deck loads the `cap_typ` section and sets the "
        "multiplier to exactly 1 (`cap_k=1`, `cap_tc_ppm=0`). The PDK model has no mismatch "
        "(`mm_ok` is accepted and ignored), so the capacitor is the same in every draw. "
        "**Nothing here is evidence about capacitor spread.** The 50 fF layout allowance on "
        "CAP is unchanged. `CLK_OUT` has a 20 fF load. The oscillator is untrimmed.",
        f"- Batch fleet ({job['provider']}) through `klt sim --backend batch "
        f"--wait-for-capacity {job['capacity_wait_s']:g}`, client klt {job['client']}: "
        f"{job['units']} decks in {len(job['jobs'])} jobs, "
        + ", ".join(f"`{j}`" for j in job["jobs"]) + f". {job['passed']} units passed; the "
        f"report's status is `{job['status']}`. Jobs the fleet first refused for capacity, "
        f"which the client launched in a later retry pass of the same run: {job['retried']}.",
        f"- ngspice {inputs['ngspice']}, IHP SG13CMOS5L PDK `{inputs['pdk_commit']}`, PSP103. "
        "Each deck selects its MOS section in `cornerMOSlv.lib` and `res_typ` in "
        "`cornerRES.lib`. EN rises from 0 to VDD over 20–21 ns following a disabled DC "
        "operating point. Transients run to 1.2 µs.",
        "- The bench measures each complete output cycle starting at or after 520 ns. Duty is "
        "high time divided by rising-to-rising period, interpolating both edges at 50% VDD. "
        "Frequency is the reciprocal of the mean output period. The bench also checks for "
        "missing edges through the stop time, one output cycle per driver period, and "
        "driver-period spread (range/mean ≤ 0.1%).",
        "- Each nominal point and mismatch draw runs twice. The tables use the base Gear-2 "
        f"solver ({solver['base']['tmax_ps']} ps maximum step, relative tolerance "
        f"{solver['base']['reltol']}). The tight check uses {solver['tight']['tmax_ps']} ps and "
        f"{solver['tight']['reltol']}. The bound on relative core-period change is "
        f"{100 * campaign.CONVERGENCE_BOUND:g}%.", "",
        f"## Nominal duty across the {len(conditions)} points", "",
        "Each cell gives the minimum and maximum over complete settled cycles, in percent. "
        "A dagger marks a point where CAP missed a moving threshold on the expected ramp in "
        "at least one driver cycle (`threshold_unreached_cycles` in the CSV). This makes the "
        "bench's ramp/delay split undefined for that point.", "",
        *nominal_table(s), "",
        f"{settled_both} of {len(conditions)} points settled and passed the output-clock checks "
        f"at both settings. {ref['same_waveform']} of {ref['rows']} waveform hashes equal those "
        f"of the verify run, and the largest core-period difference from it is "
        f"{pct(ref['period_change'], 5)}%. Nominal duty spans {pct(lowest, 4)}–{pct(highest, 4)}%, "
        f"with {len(marked)} early-turn points. The worst 1.08–1.32 V frequency change across "
        f"{pairs_text} MOS/temperature pairs is "
        f"{pct_or_na(max(changes, default=None), 2)}, normalized by the 1.20 V frequency."
        + (" Nominal points with no settled base transient, left out of every nominal figure "
           f"here: {len(conditions) - len(nominal)}." if len(nominal) < len(conditions) else ""),
        "",
        f"{typical_text}{marked_text}At the worst "
        f"duty point, {name(*worst)}, the clock spent "
        f"{1e9 * nominal[worst]['duty_mean'] * period:.2f} ns high and "
        f"{1e9 * (1 - nominal[worst]['duty_mean']) * period:.2f} ns low on average. Nominal "
        f"points with a cycle outside the proposed {low}–{high}% R8 interval: "
        f"{sum(any(outside(r)) for r in nominal.values())}.", "",
        "## Local MOS mismatch", "",
        f"All {len(marked)} nominal early-turn points are included{coverage}. Each point has "
        f"{len(seeds)} {'planned ' if lost[True] else ''}draws "
        f"(seeds {seeds[0]}–{seeds[-1]} inclusive). A fresh ngspice process "
        "reads `.option seed` before elaborating each deck. Reusing the seeds across corners "
        "and solvers pairs the device realizations. The tables describe spread within each "
        "point.", "",
        "The decks select the corner's `mos_*_mismatch` section. It includes "
        "`sg13g2_moslv_mismatch.lib` and `sg13g2_moslv_mod_mismatch.lib`. Each MOS instance in "
        "the DUT has `mm_ok=1`. The PDK samples width, length, threshold shift (`delvto`), and "
        "mobility factor (`factuo`) per MOS instance. Resistors use their nominal section and "
        "the capacitor its one model throughout. Only local MOS variation is sampled.", "",
        "The four comparator input transistors reported zero PSP `delvto` in every nominal "
        f"deck{' that settled' if lost[False] else ''}. {readbacks}. "
        f"{len(set(steady.values()))} of {len(seeds)} "
        f"seeds produced distinct four-device readbacks, each repeated across {repeated}. "
        f"{same_shifts} of {len(seeds)} seeds read back "
        "the same shifts as in the earlier run, so "
        + ("the two runs" if same_shifts == len(seeds) else "only those seeds")
        + " compare the same device "
        "realizations. These probes verify device mismatch in the simulated DUT. The measured "
        "duty and frequency spread includes mismatch throughout the core.", "",
        "For each draw, the bench measures every settled cycle. The duty range below takes "
        "the lowest and highest cycle over all draws. The duty mean and sample standard "
        "deviation use one mean duty per draw (SD in percentage points). The counts give draws "
        f"with any cycle below {low}% and draws with any early turn.", "",
        *duty_table(s), "",
        "Frequency statistics likewise use one frequency per draw.", "",
        *frequency_table(s), "",
        f"{len(draws)} of {attempted} mismatch draws oscillated and settled at the base setting, "
        f"and {s['pairs']} of {len(rows) // 2} base and tight pairs settled at both. The largest "
        f"base-to-tight period change was {pct_or_na(s['period_change']['nominal'], 5)} on the "
        f"nominal grid and {pct_or_na(s['period_change']['mismatch'], 5)} on the mismatch draws. "
        f"Duty extrema moved by at most "
        f"{pct_or_na(s['duty_change'], 5, ' percentage points')} across all "
        f"solver pairs. The solvers disagreed on an early-turn flag or a comparison with the "
        f"proposed duty bounds in {s['solver_disagreements']} pairs.", "",
        f"{below_points} of the {len(points)} selected points had at least one draw below "
        f"{low}%. {worst_text}The highest observed cycle duty across the {len(points)} points was "
        f"{pct_or_na(max((r['duty_max'] for r in draws), default=None), 3)}. "
        "The figures describe the "
        f"{len(points)} sampled conditions with fixed passives and untrimmed schematic sizing. "
        "A yield estimate for R8 would require the specification's broader process, trim and "
        "mismatch coverage.", "",
        "## Change from the ideal-capacitor core", "",
        f"The \"ideal\" columns are recomputed from the [earlier run's measurements]"
        f"(../runs/{PREVIOUS}/draws.csv), which were collected locally; they are historical and "
        "describe a netlist that is no longer the core. Both runs use the same seeds, points "
        "and solver settings."
        + (" Excluded draws are left out of the MoM columns only, so those rows compare "
           "different sets of draws." if lost[True] else ""), "",
        *comparison_table(s, old), "",
        f"At {name(*worst)} the draws spanned {duty_span(w_old)}{'%' if w_old else ''} duty with "
        f"the ideal capacitor and {duty_span(w)}{'%' if w else ''} with "
        f"the MoM. Nominal duty there was {pct(old['nominal'][worst]['duty_min'], 3)}% and is "
        f"{pct(nominal[worst]['duty_min'], 3)}%. The [capacitor record]"
        "(20270101-175535-ad47a00-cap.md) gives the frequency change of the same substitution "
        "over the nominal grid.", "",
        "## Failed or excluded draws", ""]
    if s["not_settled"]:
        body += [f"{len(s['not_settled'])} of the {len(rows)} planned transients are left out of "
                 "every table above. Those with status `missing` have no row in `draws.csv`.",
                 "", "| MOS section | °C | VDD (V) | Solver | Seed | Status | Detail |",
                 "|---|---:|---:|---|---:|---|---|"]
        body += [f"| `{r['mos_section']}` | {r['temp_c']:g} | {r['vdd']:.2f} | {r['solver']} | "
                 f"{r['seed']} | {r['status']} | {r['detail']} |" for r in s["not_settled"]]
    else:
        body.append(f"None. All {len(rows)} transients are in `draws.csv` with status "
                    "`settled`: no failed simulation, clock fault or unsettled run, and no "
                    "draw was left out of a table.")
    body += ["", "## Reproduction", "",
             "From a clean checkout on a host that can submit to the batch fleet "
             "([bench setup](../README.md)):", "", "```",
             "python3 sim/setup_env.py", "python3 sim/rcosc-core/mismatch.py",
             "python3 sim/rcosc-core/mismatch_report.py sim/rcosc-core/runs/<run-id>", "```", "",
             "The driver collects each unit's waveform and engine streams under "
             "`.cache/rcosc-runs/<run-id>/grid/`; they are not committed. The CSV records the "
             "PSP probes, measurement status, cycle counts and hashes of each deck and "
             "waveform. Waveform hashes can vary with the fleet engine build.", ""]
    return "\n".join(body)


def write(run: Path) -> Path:
    """Copy the fleet's request and report beside the run, then write its record."""
    work = deck.ROOT / ".cache" / "rcosc-runs" / run.name
    for name in FLEET:
        if not (run / name).is_file():
            shutil.copy2(work / name, run / name)
    rows, inputs = load(run)
    old_rows, old_inputs = load(HERE / "runs" / PREVIOUS)
    if deck.harness_pdk.sha256_file(deck.NETLIST) != inputs["sha256"]["dut.spice"]:
        sys.exit(f"{run.name} simulated another netlist than design/rcosc.spice")
    reference, old_reference = (
        json.loads((HERE / "runs" / i["reference"] / "results.json").read_text())
        for i in (inputs, old_inputs))
    report = json.loads((run / FLEET[1]).read_text())
    text = markdown(run.name, summarize(reconcile(rows, reference, report["units"])), inputs,
                    deck.NETLIST.read_text(), reference,
                    summarize(reconcile(old_rows, old_reference)), old_inputs, fleet(report))
    record = HERE / "records" / f"{run.name}.md"
    with record.open("x") as f:
        f.write(text)
    return record


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    print(write(Path(sys.argv[1]).resolve()))
