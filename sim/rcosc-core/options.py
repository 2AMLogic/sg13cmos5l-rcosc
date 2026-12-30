#!/usr/bin/env python3
"""Issue #18: compare circuit options against the supply sensitivity.

    python3 sim/rcosc-core/options.py run [<id>]   # batch fleet; <id> resumes a refused run
    python3 sim/rcosc-core/options.py report sim/rcosc-core/runs/<id>-options

Each option is design/gen_rcosc.py's circuit with the sizes in OPTIONS changed.
RTIM is then re-sized from one typical point so that every option runs at the
baseline's core period there; without that the options would differ in delay
share for reasons that are not the option. The baseline is left as it was.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import analyze
import campaign
import deck

sys.path.insert(0, str(deck.ROOT / "design"))
import gen_rcosc  # noqa: E402

HERE = Path(__file__).resolve().parent

#: The circuit of the #4 records, spelled out so that it stays the baseline
#: after gen_rcosc.SIZING moves on.
BASELINE = {**gen_rcosc.SIZING, "comp_wp": 0.0, "comp_wn": 0.0, "tail_m": 4, "rtim_l": 133.0,
            "divide": 2}

#: name -> (sizes that differ from BASELINE, what it is)
OPTIONS = {
    "base": ({}, "baseline"),
    "fast6": ({"tail_m": 6}, "faster comparator: tail current x1.5"),
    "fast8": ({"tail_m": 8}, "faster comparator: tail current x2"),
    "comp10": ({"comp_wp": 0.8, "comp_wn": 0.3}, "threshold compensation: 0.1 x bias current"),
    "comp20": ({"comp_wp": 1.6, "comp_wn": 0.6}, "threshold compensation: 0.2 x bias current"),
    "comp30": ({"comp_wp": 2.4, "comp_wn": 0.9}, "threshold compensation: 0.3 x bias current"),
}
TRIM_POINT = deck.Point()      # mos_tt 27 C 1.2 V base


def netlist(work: Path, name: str, sizing: dict) -> str:
    """Write ``dut_<name>.spice`` in ``work`` with ``klt netlist``."""
    pdk = deck.checked_pdk()
    out = f"dut_{name}.spice"
    (work / "rcosc.sch").write_text(gen_rcosc.build(sizing, timing=lambda sch: sch.cap("CTIM", "400f", "CAP")))
    env = {**os.environ, "PDK_ROOT": str(pdk.path.parent), "PDK": pdk.path.name}
    subprocess.run(["klt", "netlist", "rcosc.sch", "-o", out, "--block", "--relative-paths",
                    "--backend", "local", "--rcfile",
                    str(pdk.path / "libs.tech" / "xschem" / "xschemrc")],
                   cwd=work, env=env, check=True, capture_output=True, text=True)
    return out


def compose(p: deck.Point, dut: str) -> str:
    return deck.compose(p).replace(".include dut.spice", f".include {dut}")


def area_um2(text: str) -> dict:
    """Drawn gate area of the MOSFETs and body area of the resistors. Not a
    layout area: no contacts, spacing, wells or routing; capacitors excluded."""
    total = {"mos": 0.0, "res": 0.0}
    for line in text.splitlines():
        fields = dict(f.split("=", 1) for f in line.split() if "=" in f)
        if line.startswith("X") and "w" in fields:
            kind = "res" if " rppd " in line else "mos"
            total[kind] += (float(fields["w"].rstrip("u")) * float(fields["l"].rstrip("u"))
                            * int(fields.get("m", 1)))
    return total


def run_stage(work: Path, stage: str, jobs: dict[str, tuple[deck.Point, str]],
              divide: dict[str, int] | None = None) -> dict:
    """jobs: unit id -> (point, netlist file). Returns unit id -> metrics.
    ``divide``: netlist file -> core periods per output period, default 2."""
    duts = tuple(sorted({d for _, d in jobs.values()}))
    decks = {u: compose(p, d) for u, (p, d) in jobs.items()}
    # a resumed run keeps a job only if its report hashes match today's files
    if campaign.reuse_problems(work, stage, decks, duts):
        campaign.submit(work, stage, decks, duts)
        problems = campaign.reuse_problems(work, stage, decks, duts)
        if problems:
            sys.exit(f"{stage}: collected results do not match the report:\n  "
                     + "\n  ".join(problems[:10]))
    results = {}
    for unit, (p, dut) in jobs.items():
        wave = work / stage / unit / "wave.txt"
        m = analyze.analyze(wave, p.vdd, p.t_en_ns, p.t_stop_ns, (divide or {}).get(dut, 2))
        m["point"] = {"mos": p.mos, "temp_c": p.temp, "vdd": p.vdd, "res": p.res,
                      "solver": p.solver, "netlist": dut}
        m["wave_sha256"] = hashlib.sha256(wave.read_bytes()).hexdigest()
        results[unit] = m
    return results


def run(resume: str | None = None) -> None:
    sha = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "design", "sim/rcosc-core"],
                           cwd=deck.ROOT, capture_output=True, text=True, check=True).stdout
    if dirty.strip():
        sys.exit(f"commit the design and testbench first:\n{dirty}")
    run_id = resume or f"{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{sha}-options"
    work = deck.ROOT / ".cache" / "rcosc-runs" / run_id
    if resume:
        deck.verify_staged(work)
    else:
        work.mkdir(parents=True)
        deck.stage(work)

    sizes = {n: {**BASELINE, **change} for n, (change, _) in OPTIONS.items()}
    duts = {n: netlist(work, n, s) for n, s in sizes.items()}
    first = run_stage(work, "centre", {f"{n}_centre": (TRIM_POINT, duts[n]) for n in OPTIONS})
    target = first["base_centre"]["t_core_s"]
    for n in OPTIONS:
        if n != "base":
            m = first[f"{n}_centre"]
            sizes[n]["rtim_l"] = round(sizes[n]["rtim_l"] * (target - m["t_delay_s"]) / m["t_ramp_s"], 1)
            duts[n] = netlist(work, f"{n}_c", sizes[n])

    jobs = {}
    for n in OPTIONS:
        for m, t, _ in campaign.SHARE_POINTS:
            for v in campaign.SUPPLIES:
                for s in campaign.SOLVERS:
                    p = deck.Point(mos=m, temp=t, vdd=v, solver=s)
                    jobs[f"{n}_{p.id}"] = (p, duts[n])
    results = run_stage(work, "points", jobs)

    out = HERE / "runs" / run_id
    (out / "netlists").mkdir(parents=True)
    for dut in duts.values():
        (out / "netlists" / dut).write_text((work / dut).read_text())
    for stage in ("centre", "points"):
        for kind in ("request", "report"):
            (out / f"{stage}-{kind}.json").write_text((work / f"{stage}-{kind}.json").read_text())
    (out / "results.json").write_text(json.dumps(
        {"run_id": run_id, "git_commit": sha, "inputs": deck.verify_staged(work),
         "options": {n: {"what": OPTIONS[n][1], "sizing": sizes[n], "netlist": duts[n],
                         "netlist_sha256": deck.harness_pdk.sha256_file(work / duts[n]),
                         "area_um2": area_um2((work / duts[n]).read_text())} for n in OPTIONS},
         "centre": first, "points": results}, indent=1) + "\n")
    print(out)
    report(out)


def report(out: Path) -> None:
    d = json.loads((out / "results.json").read_text())
    base_area = sum(d["options"]["base"]["area_um2"].values())
    lo, mid, hi = campaign.SUPPLIES
    summary = ["| Option | What | RTIM L (um) | df mos_tt 27 C | df mos_ss -40 C | df mos_ss 125 C | worst abs(df) | I(VDD) tt 27 C 1.2 V (uA) | I(VDD) max (uA) | area (um2) | vs base | checks |",
               "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    detail = ["| Option | Point | f at 1.08 / 1.20 / 1.32 V (MHz) | delay share at 1.08 / 1.20 / 1.32 V (%) | VH - VL at 1.08 / 1.20 / 1.32 V (V) |",
              "|---|---|---|---|---|"]
    bound = campaign.CONVERGENCE_BOUND
    all_ok = True
    for n, o in d["options"].items():
        dfs, currents, bad, typical = [], [], 0, None
        for m, t, _ in campaign.SHARE_POINTS:
            r = {}
            for v in campaign.SUPPLIES:
                a, b = (d["points"][f"{n}_{deck.Point(mos=m, temp=t, vdd=v, solver=s).id}"]
                        for s in campaign.SOLVERS)
                good = (a.get("clock_ok") and b.get("clock_ok") and a["settled"] and b["settled"]
                        and abs(b["t_core_s"] / a["t_core_s"] - 1) <= bound)
                bad += not good
                r[v] = a
                currents.append(a["i_vdd_a"])
            if (m, t) == ("mos_tt", 27.0):
                typical = r[mid]["i_vdd_a"]
            dfs.append((r[hi]["f_out_hz"] - r[lo]["f_out_hz"]) / r[mid]["f_out_hz"])
            join = lambda fmt: " / ".join(fmt(r[v]) for v in campaign.SUPPLIES)
            detail.append(f"| {n} | {m} {t:g} C | {join(lambda x: format(x['f_out_hz'] / 1e6, '.3f'))} | "
                          f"{join(lambda x: format(x['delay_share'] * 100, '.2f'))} | "
                          f"{join(lambda x: format(x['v_h'] - x['v_l'], '.3f'))} |")
        area = sum(o["area_um2"].values())
        all_ok &= not bad
        summary.append(
            f"| {n} | {o['what']} | {o['sizing']['rtim_l']:g} | "
            + " | ".join(f"{x * 100:+.2f} %" for x in dfs)
            + f" | {max(map(abs, dfs)) * 100:.2f} % | {typical * 1e6:.1f} | {max(currents) * 1e6:.1f} | "
              f"{area:.0f} | {(area / base_area - 1) * 100:+.1f} % | {'pass' if not bad else f'{bad} points FAIL'} |")
    body = [
        "# Circuit options against supply sensitivity (issue #18)", "",
        f"- Record: `{d['run_id']}`",
        f"- Verdict: **{'pass' if all_ok else 'fail'}** (solver convergence, settling and output clock; "
        "no spec row is ratified, issue #1)",
        f"- Commit `{d['git_commit']}`, PDK `{d['inputs']['pdk_commit'][:12]}`",
        f"- Netlists, requests, klt reports and results: `../runs/{d['run_id']}/`",
        "",
        "Passives: `res_typ`, the ideal placeholder capacitor of the baseline records (400 fF + 50 fF "
        "allowance); no capacitor corner. Schematic only. `df = (f(1.32) - f(1.08)) / f(1.2)`. "
        "RTIM of each option was re-sized from one point (mos_tt 27 C 1.2 V) to the baseline's core "
        "period there. Area is drawn gate area plus resistor body area only (no contacts, spacing or "
        "routing; capacitors excluded). The option sizes were chosen with these same points in view, "
        "so df here is not an independent check of the chosen size.", "",
        "## Summary", "", *summary, "", "## Per point", "", *detail,
    ]
    path = HERE / "records" / f"{d['run_id']}.md"
    with path.open("x") as handle:
        handle.write("\n".join(body) + "\n")
    print(path, "pass" if all_ok else "FAIL")


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"] and len(sys.argv) <= 3:
        run(*sys.argv[2:])
    elif sys.argv[1:2] == ["report"] and len(sys.argv) == 3:
        report(Path(sys.argv[2]).resolve())
    else:
        sys.exit(__doc__)
