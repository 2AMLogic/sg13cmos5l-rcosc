#!/usr/bin/env python3
"""Run issue #25's nominal grid and paired MOS mismatch draws locally.

    python3 sim/rcosc-core/mismatch.py [--jobs 8]

Use the undivided #18 netlist and all nominal early-turn points plus the
minimum-duty point in its verified grid. Each seed is one device realization
evaluated at each selected PVT and both solver settings.
"""

import argparse
import csv
import json
import math
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import analyze
import campaign
import deck
import verify
from harness import runner

HERE = Path(__file__).resolve().parent
REFERENCE = HERE / "runs/20261229-192612-814f9ad-verify/results.json"
SEEDS = range(101, 133)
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
        seeds = SEEDS if p == worst or nominal[p]["threshold_unreached_cycles"] else ()
        for seed in (None, *seeds):
            section = p.mos if seed is None else p.mos + "_mismatch"
            for solver in campaign.SOLVERS:
                yield replace(p, mos=section, solver=solver), seed


def compose(point, seed):
    # .option seed acts during deck parsing, before the model's agauss calls.
    # A seed on the nominal section gives the same probes and waveform as #18.
    probes = "\n".join(f"print {v}" for v in PROBES.values())
    return (deck.compose(point).replace(".temp ", f".option seed={seed}\n.temp ")
            .replace("  save ", probes + "\n  save ")
            .replace(".endc", "  quit\n.endc"))


def simulate(work, executable, job):
    p, draw = job
    seed = SEEDS.start if draw is None else draw
    unit = work / f"{p.id}_{seed}"
    unit.mkdir()
    for name in ("models", "dut.spice", *(f"{n}.osdi" for n in deck.OSDI)):
        (unit / name).symlink_to(work / name)
    path = unit / "deck.spice"
    path.write_text(compose(p, seed))
    row = dict(mos_section=p.mos, temp_c=p.temp, vdd=p.vdd, solver=p.solver, seed=seed,
               deck_sha256=deck.harness_pdk.sha256_file(path))
    wave = unit / "wave.txt"
    try:
        proc = subprocess.run([executable, "-n", "-b", path.name], cwd=unit,
                              capture_output=True, text=True, timeout=600)
        log = proc.stdout + "\n" + proc.stderr
        (unit / "ngspice.log").write_text(log)
        error = re.search(r"^\s*(?:Error|Fatal|doAnalyses:).*", log, re.MULTILINE | re.IGNORECASE)
        if proc.returncode or error or not wave.is_file():
            raise ValueError(error[0].strip() if error else f"exit {proc.returncode}, wave {wave.exists()}")

        for dev, vector in PROBES.items():
            match = re.search(rf"^{re.escape(vector)} = (\S+)$", log, re.MULTILINE)
            if not match:
                raise ValueError(f"missing {vector}")
            value = float(match[1])
            if not math.isfinite(value) or (draw is None and value != 0):
                raise ValueError(f"unexpected {vector} = {value}")
            row[f"{dev}_delvto_v"] = value
        if draw is not None and all(row[f"{dev}_delvto_v"] == 0 for dev in PAIRS):
            raise ValueError("mismatch section gave zero threshold shifts on both input pairs")

        row["wave_sha256"] = deck.harness_pdk.sha256_file(wave)
        metrics = analyze.analyze(wave, p.vdd, p.t_en_ns, p.t_stop_ns, divide=1)
        row.update({k: metrics[k] for k in METRICS if k in metrics})
        if not metrics["oscillates"]:
            row.update(status="non-oscillating", detail=f"{metrics['out_edges']} output edges")
        elif not metrics["clock_ok"]:
            row.update(status="clock fault", detail=", ".join(metrics["clock_faults"]))
        else:
            row["status"] = "settled" if metrics["settled"] else "unsettled"
    except (subprocess.TimeoutExpired, ValueError, OSError) as exc:
        row.update(status="failed", detail=str(exc))
    return row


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jobs", type=int, default=4, help="parallel single-threaded ngspice runs")
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be positive")
    dirty = subprocess.check_output(["git", "status", "--porcelain", "--", "sim", "design"],
                                    cwd=deck.ROOT, text=True)
    if dirty:
        raise SystemExit(f"commit the testbench and design first:\n{dirty}")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
    run_id = f"{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{sha[:7]}-mismatch"
    work = deck.ROOT / ".cache/rcosc-runs" / run_id
    work.mkdir(parents=True)
    deck.stage(work)
    reference = json.loads(REFERENCE.read_text())
    if deck.harness_pdk.sha256_file(work / "dut.spice") != reference["netlist_sha256"]["chosen"]:
        raise SystemExit("the staged DUT differs from the undivided #18 reference")
    version = runner.ngspice_version()
    executable = runner.ngspice_executable()
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        rows = list(pool.map(lambda job: simulate(work, executable, job), jobs(reference)))
    manifest = deck.verify_staged(work)
    manifest.update(git_commit=sha, ngspice=version, reference=REFERENCE.parent.name)
    out = HERE / "runs" / run_id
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


if __name__ == "__main__":
    main()
