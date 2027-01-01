#!/usr/bin/env python3
"""Run issue #25's nominal grid and paired MOS mismatch draws on the batch fleet.

    python3 sim/rcosc-core/mismatch.py

Use the committed undivided core and all nominal early-turn points plus the
minimum-duty point in its verified grid (REFERENCE). Each seed is one device
realization evaluated at each selected PVT and both solver settings.
"""

import argparse
import csv
import hashlib
import json
import math
import re
import subprocess
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import analyze
import campaign
import deck
import verify

HERE = Path(__file__).resolve().parent
# The verify run of the committed core (MoM timing capacitor, #19). The #25
# record used 20261229-192612-814f9ad-verify, the ideal-capacitor core.
REFERENCE = HERE / "runs/20270101-175655-ad47a00-verify/results.json"
SEEDS = range(101, 133)
# The #18 verification finished 180 units within the same 3000 s fleet job budget.
MAX_UNITS_PER_JOB = 180
# Read the applied PSP threshold shift from both transistors of each input pair.
PAIRS = {"mhil": "n", "mhir": "n", "mlil": "p", "mlir": "p"}
PROBES = {dev: f"@n.xdut.x{dev}.nsg13_lv_{kind}mos[delvto]" for dev, kind in PAIRS.items()}
METRICS = ("graded_periods", "threshold_unreached_cycles", "settle_spread", "t_core_s",
           "f_out_hz", "duty_mean", "duty_min", "duty_max", "t_prop_h_s", "t_prop_l_s",
           "cap_minus_vh_max_v", "cap_minus_vl_min_v")


def jobs(reference):
    grid = [verify.point(key, "base") for key in verify.keys()]
    nominal = {p: reference["points"][f"chosen_{p.id}"] for p in grid}
    worst = min(grid, key=lambda p: nominal[p]["duty_min"])
    for p in grid:
        draws = SEEDS if p == worst or nominal[p]["threshold_unreached_cycles"] else ()
        for section, seeds in ((p.mos, (SEEDS.start,)), (p.mos + "_mismatch", draws)):
            for seed in seeds:
                for solver in campaign.SOLVERS:
                    yield replace(p, mos=section, solver=solver), seed


def compose(point, seed):
    # .option seed acts during deck parsing, before the model's agauss calls.
    # A seed on the nominal section gives the same probes and waveform as #18.
    probes = "\n".join(f"print {v}" for v in PROBES.values())
    return (deck.compose(point).replace(".temp ", f".option seed={seed}\n.temp ")
            .replace("  save ", probes + "\n  save ")
            .replace(".endc", "  quit\n.endc"))


def read_shifts(unit, p):
    """Read the applied device shifts from the deck-list unit's engine streams."""
    log = (unit / "stdout.bin").read_text() + "\n" + (unit / "stderr.bin").read_text()
    error = re.search(r"^\s*(?:Error|Fatal|doAnalyses:).*", log, re.MULTILINE | re.IGNORECASE)
    if error:
        raise ValueError(error[0].strip())

    shifts = {}
    mismatch = p.mos.endswith("_mismatch")
    for dev, vector in PROBES.items():
        match = re.search(rf"^{re.escape(vector)} = (\S+)$", log, re.MULTILINE)
        if not match:
            raise ValueError(f"missing {vector}")
        value = float(match[1])
        if not math.isfinite(value) or (not mismatch and value != 0):
            raise ValueError(f"unexpected {vector} = {value}")
        shifts[f"{dev}_delvto_v"] = value
    if mismatch and not any(shifts.values()):
        raise ValueError("mismatch section gave zero threshold shifts on both input pairs")

    return shifts


def measure(wave, p):
    metrics = analyze.analyze(wave, p.vdd, p.t_en_ns, p.t_stop_ns, divide=1)
    result = {k: metrics[k] for k in METRICS if k in metrics}
    if not metrics["oscillates"]:
        result.update(status="non-oscillating", detail=f"{metrics['out_edges']} output edges")
    elif not metrics["clock_ok"]:
        result.update(status="clock fault", detail=", ".join(metrics["clock_faults"]))
    else:
        result["status"] = "settled" if metrics["settled"] else "unsettled"
    return result


def run_grid(work, draws):
    stage = "grid"
    jobs_by_id = {f"{p.id}_{seed}": (p, seed) for p, seed in draws}
    decks = {unit: compose(p, seed) for unit, (p, seed) in jobs_by_id.items()}
    report = campaign.submit(work, stage, decks, max_units_per_job=MAX_UNITS_PER_JOB,
                             allow_unit_errors=True)
    units = {u["id"]: u for u in report["units"]}
    problems = campaign.artifact_problems(work, stage, decks, units)
    rows = []
    for unit, (p, seed) in jobs_by_id.items():
        row = dict(mos_section=p.mos, temp_c=p.temp, vdd=p.vdd, solver=p.solver, seed=seed,
                   deck_sha256=hashlib.sha256(decks[unit].encode()).hexdigest())
        if unit in problems:
            row.update(status="failed", detail=problems[unit])
        else:
            row["wave_sha256"] = units[unit]["output_sha256"]["wave.txt"]
            directory = work / stage / unit
            try:
                row.update(read_shifts(directory, p))
                row.update(measure(directory / "wave.txt", p))
            except (ValueError, OSError) as exc:
                row.update(status="failed", detail=str(exc))
        rows.append(row)
    return rows, report


def check_draws(rows):
    """Refuse unpaired or repeated draws even if all the measured shifts are nonzero."""
    failed = sum(r["status"] == "failed" for r in rows)
    if failed:
        raise ValueError(f"{failed} simulations failed (see detail in draws.csv)")
    shifts_by_seed = {}
    for row in rows:
        if row["mos_section"].endswith("_mismatch"):
            seed = int(row["seed"])
            shifts = tuple(row[f"{dev}_delvto_v"] for dev in PAIRS)
            if shifts_by_seed.setdefault(seed, shifts) != shifts:
                raise ValueError(f"input-pair threshold shifts changed within seed {seed}")
    if set(shifts_by_seed) != set(SEEDS) or len(set(shifts_by_seed.values())) != len(SEEDS):
        raise ValueError(f"expected {len(SEEDS)} distinct input-pair threshold-shift vectors")


def run(work, out, sha):
    work.mkdir(parents=True)
    deck.stage(work)
    reference = json.loads(REFERENCE.read_text())
    if deck.harness_pdk.sha256_file(work / "dut.spice") != reference["netlist_sha256"]["chosen"]:
        raise SystemExit(f"the staged DUT is not the one {REFERENCE.parent.name} verified")
    rows, report = run_grid(work, jobs(reference))
    manifest = deck.verify_staged(work)
    manifest.update(git_commit=sha, ngspice=report.get("environment", {}).get("engine_version"),
                    reference=REFERENCE.parent.name)
    out.mkdir()
    (out / "inputs.json").write_text(json.dumps(manifest, indent=2) + "\n")
    columns = ["mos_section", "temp_c", "vdd", "solver", "seed", "status", "detail",
               *METRICS, *(f"{dev}_delvto_v" for dev in PAIRS), "deck_sha256", "wave_sha256"]
    with (out / "draws.csv").open("x", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(out)
    check_draws(rows)
    if report["status"] != "pass":
        raise ValueError(f"batch status {report['status']} (see {work / 'grid-report.json'})")


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--", "sim", "design"],
                                    cwd=deck.ROOT, text=True)
    if dirty:
        raise SystemExit(f"commit the testbench and design first:\n{dirty}")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
    run_id = f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{sha[:7]}-mismatch"
    work = deck.ROOT / ".cache/rcosc-runs" / run_id
    run(work, HERE / "runs" / run_id, sha)


if __name__ == "__main__":
    main()
