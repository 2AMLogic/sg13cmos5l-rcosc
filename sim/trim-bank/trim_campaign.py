#!/usr/bin/env python3
"""Graded trim-bank runs for issue #5, on the batch fleet through ``klt sim``.

    python3 sim/trim-bank/trim_campaign.py run         # submit, collect, write runs/<id>/
    python3 sim/trim-bank/trim_campaign.py run <id>    # resume: collected jobs are reused
    python3 sim/trim-bank/trim_report.py sim/trim-bank/runs/<id>

The bounds are in bank.py and below, committed before the graded run. The
decoder truth table and the switch resistance are single local ngspice runs.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path

import bank
import fleet
import gen_trim
from harness import runner

HERE = Path(__file__).resolve().parent
TOP = gen_trim.CODES - 1
CHUNK = 8
#: Codes each side of the predicted code at a non-typical MOS corner.
WINDOW = 8
#: |f(tight) / f(base) - 1| must not exceed this.
CONVERGENCE_BOUND = 0.0005
#: |f(10 us) / f(sweep window) - 1| must not exceed this.
LONG_BOUND = 0.0005
#: Both sides of a fine carry, of the first segment and of the middle.
CHECK_CODES = (15, 16, 127, 128, 191, 192, 367, 368)
END_CODES = (0, 191, 192, TOP)
#: Negative control: SEL8 gets 14 units instead of 16, so 127 -> 128 reverses.
FAULT = {"segment": "SEL8", "units": 14, "codes": tuple(range(120, 136)), "pair": [127, 128]}
#: Switch bench corner (issue #5).
SW = {"mos": "mos_ss", "temp": -40.0, "vdd": 1.08}
NODE_SEGMENTS = ("F0", "F3", "SEL1", "SEL12", "SEL23")
NODE_CODES = (0, 9, 200, TOP)


def chunks(codes, n=CHUNK):
    return [tuple(codes[i:i + n]) for i in range(0, len(codes), n)]


def job(name, codes, rc="typ", **kw):
    kw.setdefault("t_stop_ns", bank.T_STOP_NS[rc])
    return bank.Job(name, tuple(codes), rc=rc, **kw)


def variants() -> dict[str, str]:
    netlist = bank.NETLIST.read_text()
    return {"dut_fault.spice": bank.faulty(netlist, FAULT["segment"], FAULT["units"]),
            "dut_w0.spice": bank.scaled_wire(netlist, 0.0),
            "dut_w15.spice": bank.scaled_wire(netlist, 1.5)}


def sweep_jobs() -> list[bank.Job]:
    return [job(f"sweep_{rc}_{c[0]:03d}", c, rc)
            for rc in bank.RC for c in chunks(range(TOP + 1))]


def duty_jobs() -> list[bank.Job]:
    return [job(f"duty_{c[0]:03d}", c, mos="mos_ff", temp=125.0, vdd=1.32,
                t_stop_ns=bank.DUTY_STOP_NS, from_ns=bank.DUTY_STOP_NS - bank.DUTY_WINDOW_NS,
                measure_duty=True, max_out_edges=160)
            for c in chunks(range(TOP + 1), 2)]


def side_jobs() -> list[bank.Job]:
    """Everything that does not depend on a sweep result."""
    jobs = [job(f"end_{m}_{rc}", (0, TOP), rc, mos=m)
            for rc in ("rclo", "rchi") for m in bank.MOS if m != "mos_tt"]
    jobs += [job(f"fault_{c[0]:03d}", c, dut="dut_fault.spice") for c in chunks(FAULT["codes"])]
    jobs += [job(f"tight_{rc}_{c[0]:03d}", c, rc, tmax_ps=20, reltol="1e-5")
             for rc in bank.RC for c in chunks(CHECK_CODES, 4)]
    jobs += [job(f"wire_{w}_{m}_{rc}", (0, TOP), rc, mos=m, dut=f"dut_{w}.spice")
             for w in ("w0", "w15") for rc, m in (("rclo", "mos_ff"), ("rchi", "mos_ss"))]
    jobs += [job(f"long_{t:g}c_{c:03d}", (c,), temp=t, t_stop_ns=10000.0, from_ns=8500.0)
             for t in (25.0, 125.0) for c in (0, 192)]
    jobs += [job(f"base125_{c:03d}", (c,), temp=125.0) for c in (0, 192)]
    jobs += [job(f"nodes_{c:03d}", (c,), "rchi", mos=SW["mos"], temp=SW["temp"], vdd=SW["vdd"],
                 nodes=NODE_SEGMENTS) for c in NODE_CODES]
    return jobs


def archived_identity(run_id: str, job: bank.Job, digest: str) -> dict | None:
    """The identity of a log that predates the per-submission files, from the
    committed partial results of this run, matched on the log's own hash."""
    for path in sorted((HERE / "runs").glob(f"{run_id}*/results.json")):
        data = json.loads(path.read_text())
        point = data["points"].get(job.id)
        if point and point["stdout_sha256"] == digest:
            staged = data["inputs"]["sha256"]
            return {"deck_sha256": point["deck_sha256"],
                    "inputs_sha256": {n: h for n, h in sorted(staged.items())
                                      if n == job.dut or not n.startswith("dut")}}
    return None


def output_of(work: Path, stage: str, job: bank.Job) -> Path | None:
    """The log of a submission of ``stage`` that ran exactly this deck and these
    inputs to the end of every code, if there is one."""
    want = fleet.identity(work, job)
    for log in [work / stage / job.id / "stdout.bin",
                *sorted(work.glob(f"{stage}-r*/{job.id}/stdout.bin"))]:
        if not log.is_file():
            continue
        recorded = work / f"{log.parents[1].name}-identity.json"
        have = json.loads(recorded.read_text()).get(job.id) if recorded.is_file() else None
        if have is None:
            # a restored log: a later submission's identity file does not list it
            have = archived_identity(work.name, job, hashlib.sha256(log.read_bytes()).hexdigest())
        if have == want and set(job.codes) <= set(bank.parse(log.read_text())):
            return log
    return None


def collect(work: Path, stage: str, jobs: list[bank.Job]) -> dict:
    """Submit the decks that have no complete output yet, then read them all."""
    for round_ in range(1, 4):
        missing = [j for j in jobs if output_of(work, stage, j) is None]
        if not missing:
            break
        name = stage
        while (work / f"{name}-request.json").exists():
            name = f"{stage}-r{int(name.rpartition('-r')[2]) + 1 if '-r' in name else 1}"
        try:
            fleet.submit(work, name, missing)
        except SystemExit as error:
            print(f"round {round_}: {str(error)[:500]}", file=sys.stderr, flush=True)
    logs = {j.id: output_of(work, stage, j) for j in jobs}
    lost = sorted(n for n, log in logs.items() if log is None)
    if lost:
        sys.exit(f"{stage}: no complete output for {len(lost)} decks: {lost[:8]}")
    raw = {n: bank.parse(log.read_text()) for n, log in logs.items()}
    points = {}
    for j in jobs:
        codes = {}
        for code in j.codes:
            codes[code] = bank.grade(raw[j.id][code], j)
            if j.nodes:
                codes[code]["nodes"] = raw[j.id][code]["nodes"]
        points[j.id] = {"job": asdict(j), "codes": codes,
                        "deck_sha256": fleet.identity(work, j)["deck_sha256"],
                        "stdout_sha256": hashlib.sha256(logs[j.id].read_bytes()).hexdigest(),
                        "log": logs[j.id].relative_to(work).as_posix()}
    return points


def freqs(points: dict, prefix: str) -> dict[int, float | None]:
    return {int(c): g["f_hz"] for name, p in points.items() if name.startswith(prefix)
            for c, g in p["codes"].items()}


def predict(lo: float, hi: float) -> int:
    """The code nearest 16 MHz if the period were linear in the code between a
    corner's two endpoint frequencies. It is not quite (a few codes off in
    mid-range), which WINDOW covers; the report fails a corner whose selected
    code lands on the window's edge."""
    return round(TOP * (1 / bank.F_NOM - 1 / lo) / (1 / hi - 1 / lo))


def window_jobs(points: dict) -> list[bank.Job]:
    jobs = []
    for rc in ("rclo", "rchi"):
        for m in bank.MOS:
            if m == "mos_tt":
                continue
            end = freqs(points, f"end_{m}_{rc}")
            if None in (end[0], end[TOP]):
                sys.exit(f"{m}/{rc}: cannot place the window, an endpoint has no frequency")
            mid = predict(end[0], end[TOP])
            codes = range(max(mid - WINDOW, 0), min(mid + WINDOW, TOP) + 1)
            jobs += [job(f"win_{m}_{rc}_{c[0]:03d}", c, rc, mos=m) for c in chunks(codes, 6)]
    return jobs


def ngspice(work: Path, name: str, text: str) -> str:
    (work / f"{name}.spice").write_text(text)
    exe = runner.ngspice_executable()
    if not exe:
        sys.exit("no ngspice: run python3 sim/setup_env.py")
    r = subprocess.run([exe, "-b", f"{name}.spice"], cwd=work,
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        sys.exit(f"{name}: ngspice exit {r.returncode}\n{r.stdout[-3000:]}{r.stderr[-3000:]}")
    return r.stdout


def decoder_check(work: Path) -> dict:
    """All 32 upper codes of the decoder netlist against the sweep's select lines."""
    shutil.copy2(bank.ROOT / "design" / "trim_decode.spice", work / "decode.spice")
    bits = gen_trim.TRIM[gen_trim.FINE_BITS:]
    srcs = "\n".join(f"V{b} {b.lower()} 0 0" for b in bits)
    runs = []
    for upper in range(1 << len(bits)):
        runs += [f"  alter V{b} = {1.08 if upper >> i & 1 else 0}" for i, b in enumerate(bits)]
        runs += [f"  op", f"  echo CODE {upper}"]
        runs += [f"  print v({s.lower()})" for s in gen_trim.SEL]
    out = ngspice(work, "decoder", "\n".join([
        "* trim decoder truth table", ".lib models/cornerMOSlv.lib mos_ss", ".temp -40",
        ".include decode.spice", "Vdd vdd 0 1.08", srcs,
        "Xdec vdd 0 " + " ".join(b.lower() for b in bits) + " "
        + " ".join(s.lower() for s in gen_trim.SEL) + " trim_decode",
        ".control", "  set num_threads=1", "  pre_osdi psp103.osdi", "  pre_osdi psp103_nqs.osdi", *runs,
        ".endc", ".end", ""]))
    bad, checked = [], 0
    for block in re.split(r"^CODE ", out, flags=re.M)[1:]:
        upper = int(block.split()[0])
        values = dict(re.findall(r"v\((sel\d+)\) = (\S+)", block))
        # legal codes only; upper values above SEGMENTS are not legal
        if upper > gen_trim.SEGMENTS:
            continue
        want = bank.selects(upper << gen_trim.FINE_BITS)
        for s in gen_trim.SEL:
            v = float(values[s.lower()])
            checked += 1
            if not (v > 0.99 * 1.08 if want[s] else v < 0.01 * 1.08):
                bad.append([upper, s, v])
    return {"checked": checked, "expected": (gen_trim.SEGMENTS + 1) * gen_trim.SEGMENTS,
            "mismatches": bad}


def switch_ron(work: Path, v_lo: float, v_hi: float) -> dict:
    """V/I of one unit switch, gate at VDD, over the on-node voltage range."""
    step = (v_hi - v_lo) / 40
    out = ngspice(work, "ron", f"""* unit switch on-resistance
.lib models/cornerMOSlv.lib {SW["mos"]}
.temp {SW["temp"]}
Vg g 0 {SW["vdd"]}
Vd d 0 0
XM d g 0 0 sg13_lv_nmos w={gen_trim.SWITCH_W}u l={gen_trim.SWITCH_L}u ng=1 m=1
.control
  pre_osdi psp103.osdi
  pre_osdi psp103_nqs.osdi
  set num_threads=1
  set numdgt=10
  dc Vd {v_lo} {v_hi} {step}
  print -i(vd)
.endc
.end
""")
    rows = [(float(a), float(b)) for a, b in
            re.findall(r"^\d+\s+([-+\d.eE]+)\s+([-+\d.eE]+)", out, flags=re.M)]
    # V/I is 0/0 at 0 V; skip the points within a microvolt of it
    ron = [(v, v / i) for v, i in rows if abs(v) > 1e-6]
    worst = max(ron, key=lambda r: r[1])
    return {"points": len(ron), "v_lo": v_lo, "v_hi": v_hi, "ron_worst_ohm": worst[1],
            "ron_worst_at_v": worst[0], "ron_best_ohm": min(r for _, r in ron)}


def on_range(points: dict) -> tuple[float, float, list[float]]:
    """(min, max) of the switch-node voltage over on switches, and of off ones."""
    on, off = [], []
    for code in NODE_CODES:
        state = bank.selects(code)
        nodes = points[f"nodes_{code:03d}"]["codes"][code]["nodes"]
        for seg in NODE_SEGMENTS:
            line = seg if seg.startswith("SEL") else f"FINE{seg[1:]}"
            (on if state[line] else off).extend(nodes[seg.lower()].values())
    return min(on), max(on), [min(off), max(off)]


def run(resume: str | None = None) -> None:
    sha = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "design", "sim/trim-bank"],
                           cwd=bank.ROOT, capture_output=True, text=True, check=True).stdout
    if dirty.strip():
        sys.exit(f"commit the design and testbench first:\n{dirty}")
    run_id = resume or f"{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{sha}"
    work = bank.ROOT / ".cache" / "trim-runs" / run_id
    if resume:
        inputs = json.loads((work / bank.core.INPUTS).read_text())
        for name, digest in inputs["sha256"].items():
            if bank.harness_pdk.sha256_file(work / name) != digest:
                sys.exit(f"staged input changed: {name}")
        if inputs["sha256"]["dut.spice"] != bank.harness_pdk.sha256_file(bank.NETLIST):
            sys.exit("the netlist differs from what this run staged")
    else:
        work.mkdir(parents=True)
        inputs = bank.stage(work, variants=variants())
    side = collect(work, "side", side_jobs())
    decoder = decoder_check(work)
    v_lo, v_hi, off = on_range(side)
    ron = switch_ron(work, v_lo, v_hi)
    ron["off_node_range_v"] = off
    # budget check: double the worst measured resistance, same codes and corner
    name = "dut_ron.spice"
    text = bank.in_series(bank.NETLIST.read_text(), ron["ron_worst_ohm"])
    (work / name).write_text(text)
    inputs["sha256"][name] = bank.harness_pdk.sha256_file(work / name)
    (work / bank.core.INPUTS).write_text(json.dumps(inputs, indent=1) + "\n")
    ron_jobs = [job(f"{tag}_{c[0]:03d}", c, "rchi", mos=SW["mos"], temp=SW["temp"],
                    vdd=SW["vdd"], dut=dut)
                for tag, dut in (("ronbase", "dut.spice"), ("ronadd", name))
                for c in chunks(END_CODES, 2)]
    # the remaining stages are independent of each other
    with ThreadPoolExecutor(4) as pool:
        stages = [pool.submit(collect, work, stage, jobs) for stage, jobs in
                  (("sweep", sweep_jobs()), ("duty", duty_jobs()),
                   ("window", window_jobs(side)), ("ron", ron_jobs))]
        points = dict(side)
        for stage in stages:
            points.update(stage.result())

    out = HERE / "runs" / run_id
    out.mkdir(parents=True)
    (out / "results.json").write_text(json.dumps({
        "run_id": run_id, "git_commit": sha,
        "netlist_sha256": bank.harness_pdk.sha256_file(bank.NETLIST),
        "bounds": {"step": bank.STEP_LIMIT, "sign": bank.SIGN, "spread": bank.SPREAD_LIMIT,
                   "divide": bank.gen_rcosc.SIZING["divide"], "residual": bank.CALIBRATION_LIMIT,
                   "duty": [bank.DUTY_MIN, bank.DUTY_MAX],
                   "duty_min_periods": bank.DUTY_MIN_PERIODS,
                   "drift": bank.DRIFT_LIMIT, "min_periods": bank.MIN_PERIODS,
                   "convergence": CONVERGENCE_BOUND, "long": LONG_BOUND},
        "cap_scale": bank.CAP_SCALE, "rc": bank.RC, "fault": FAULT,
        "inputs": inputs, "decoder": decoder, "switch": ron, "points": points},
        separators=(",", ":")) + "\n")
    print(out)


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"] and len(sys.argv) <= 3:
        run(*sys.argv[2:])
    else:
        sys.exit(__doc__)
