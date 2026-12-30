#!/usr/bin/env python3
"""Issue #18: the committed netlist beside the baseline, over supply, temperature
and corners.

    python3 sim/rcosc-core/verify.py run [<id>]   # batch fleet; <id> resumes a refused run
    python3 sim/rcosc-core/verify.py report sim/rcosc-core/runs/<id>-verify

Both netlists run the same points: five MOS corners x -40/27/125 C x
1.08/1.20/1.32 V at res_typ. The baseline netlist is regenerated from
options.BASELINE and refused unless it is byte-identical to the one the #4
records simulated.
"""

from __future__ import annotations

import datetime
import json
import re
import subprocess
import sys
from pathlib import Path

import campaign
import deck
import options

HERE = Path(__file__).resolve().parent
BASELINE_RUN = "20261228-220645-a512430"
MOS = ("mos_tt", "mos_ss", "mos_ff", "mos_sf", "mos_fs")
TEMPS = (-40.0, 27.0, 125.0)
NETS = ("baseline", "chosen")


def keys() -> list[tuple[str, float, float, str]]:
    out = [(m, t, v, "res_typ") for m in MOS for t in TEMPS for v in campaign.SUPPLIES]
    return out


def point(key, solver) -> deck.Point:
    mos, temp, vdd, res = key
    return deck.Point(mos=mos, temp=temp, vdd=vdd, res=res, solver=solver)


def run(resume: str | None = None) -> None:
    sha = subprocess.run(["git", "rev-parse", "--short=7", "HEAD"], cwd=HERE,
                         capture_output=True, text=True, check=True).stdout.strip()
    dirty = subprocess.run(["git", "status", "--porcelain", "--", "design", "sim/rcosc-core"],
                           cwd=deck.ROOT, capture_output=True, text=True, check=True).stdout
    if dirty.strip():
        sys.exit(f"commit the design and testbench first:\n{dirty}")
    run_id = resume or f"{datetime.datetime.now(datetime.timezone.utc):%Y%m%d-%H%M%S}-{sha}-verify"
    work = deck.ROOT / ".cache" / "rcosc-runs" / run_id
    if resume:
        deck.verify_staged(work)
    else:
        work.mkdir(parents=True)
        deck.stage(work)

    baseline = options.netlist(work, "baseline", options.BASELINE)
    # klt netlist writes the schematic's location into a header comment
    path = work / baseline
    path.write_text(re.sub(r"(?m)^\*\* sch_path: .*$", "** sch_path: design/rcosc.sch",
                           path.read_text()))
    want = json.loads((HERE / "runs" / BASELINE_RUN / "results.json").read_text())["netlist_sha256"]
    if deck.harness_pdk.sha256_file(work / baseline) != want:
        sys.exit("the regenerated baseline netlist is not the one the #4 records simulated")
    duts = {"baseline": baseline, "chosen": "dut.spice"}
    # both netlists ride in one job, to need one launch, not two
    jobs = {f"{name}_{point(k, s).id}": (point(k, s), duts[name])
            for name in NETS for k in keys() for s in campaign.SOLVERS}
    divide = {duts["baseline"]: options.BASELINE["divide"],
              duts["chosen"]: campaign.gen_rcosc.SIZING["divide"]}
    results = options.run_stage(work, "both", jobs, divide)

    out = HERE / "runs" / run_id
    (out / "netlists").mkdir(parents=True)
    for dut in duts.values():
        (out / "netlists" / dut).write_text((work / dut).read_text())
    for kind in ("request", "report"):
        (out / f"both-{kind}.json").write_text((work / f"both-{kind}.json").read_text())
    (out / "results.json").write_text(json.dumps(
        {"run_id": run_id, "git_commit": sha, "inputs": deck.verify_staged(work),
         "netlist_sha256": {n: deck.harness_pdk.sha256_file(work / d) for n, d in duts.items()},
         "points": results}, indent=1) + "\n")
    print(out)
    report(out)


def report(out: Path) -> None:
    d = json.loads((out / "results.json").read_text())
    failed = []
    r = {}
    for name in NETS:
        for k in keys():
            a, b = (d["points"][f"{name}_{point(k, s).id}"] for s in campaign.SOLVERS)
            good = (a.get("clock_ok") and b.get("clock_ok") and a["settled"] and b["settled"]
                    and abs(b["t_core_s"] / a["t_core_s"] - 1) <= campaign.CONVERGENCE_BOUND)
            if not good:
                failed.append(f"{name} {point(k, 'base').id}")
            r[name, k] = a
    change = max(abs(d["points"][u[:-len("base")] + "tight"]["t_core_s"] / a["t_core_s"] - 1)
                 for u, a in d["points"].items() if u.endswith("_base"))
    lo, mid, hi = campaign.SUPPLIES
    f = lambda n, m, t, v, res="res_typ": r[n, (m, t, v, res)]["f_out_hz"]
    pct = lambda x: f"{x * 100:+.2f} %"

    def df(n, m, t, res="res_typ"):
        return (f(n, m, t, hi, res) - f(n, m, t, lo, res)) / f(n, m, t, mid, res)

    body = [
        "# Committed netlist beside the baseline (issue #18)", "",
        f"- Record: `{d['run_id']}`",
        f"- Verdict: **{'fail' if failed else 'pass'}** (solver convergence, settling and output clock; "
        "no spec row is ratified, issue #1)",
        f"- Commit `{d['git_commit']}`, PDK `{d['inputs']['pdk_commit'][:12]}`",
        f"- Netlists sha256: baseline `{d['netlist_sha256']['baseline'][:16]}` (that of `{BASELINE_RUN}`), "
        f"chosen `{d['netlist_sha256']['chosen'][:16]}`",
        f"- Netlists, requests, klt reports and results: `../runs/{d['run_id']}/`",
        f"- {len(d['points']) // 2} points, each at both solver settings. Largest base-to-tight period "
        f"change {change * 100:.4f} % (bound {campaign.CONVERGENCE_BOUND * 100:.2f} %)."
        + (f" Failed points: {', '.join(failed)}." if failed else ""), "",
        ("Schematic only. Both netlists use the ideal 400 fF capacitor."
         if "XCTIM " not in (out / "netlists/dut.spice").read_text()
         else "The baseline uses the ideal 400 fF capacitor. The chosen core uses nominal "
              "cap_cmomi (k=1, TC=0).") + " Both include the fixed 50 fF allowance. "
              "This comparison holds passives nominal and excludes mismatch.", "",
        "## Supply: change from 1.08 V to 1.32 V, over f(1.2 V)", "",
        "| res | MOS | T (C) | baseline | chosen |", "|---|---|---|---|---|",
    ]
    cases = [(res, m, t) for (m, t, v, res) in keys() if v == mid]
    body += [f"| {res} | {m} | {t:g} | {pct(df('baseline', m, t, res))} | {pct(df('chosen', m, t, res))} |"
             for res, m, t in cases]
    body += ["", "Worst magnitude over the points above, beside the proposed R6 bound of +/-2.5 % "
             "(a 5.0 % window, over supply and temperature together). R6 is `proposed`, so nothing is "
             "graded against it.", "", "| Netlist | worst 1.08 to 1.32 V change | at |", "|---|---|---|"]
    for n in NETS:
        res, m, t = max(cases, key=lambda c: abs(df(n, c[1], c[2], c[0])))
        body.append(f"| {n} | {pct(df(n, m, t, res))} | {m} {t:g} C {res} |")

    body += ["", "## Temperature drift at 1.2 V, `res_typ`", "",
             "Relative to 27 C in the same corner.", "",
             "| MOS | baseline f(27 C) (MHz) | baseline -40 C / 125 C | chosen f(27 C) (MHz) | chosen -40 C / 125 C |",
             "|---|---|---|---|---|"]
    for m in MOS:
        row = [m]
        for n in NETS:
            room = f(n, m, 27.0, mid)
            row += [f"{room / 1e6:.3f}", " / ".join(pct(f(n, m, t, mid) / room - 1) for t in (-40.0, 125.0))]
        body.append("| " + " | ".join(row) + " |")

    body += ["", "## Supply and temperature together, `res_typ`", "",
             "Peak to peak of f over the nine (V, T) points of one corner, over that corner's "
             "f(27 C, 1.2 V). This is one held code at schematic level, not the R6 quantity "
             "(no trim, no `f_nom`, no R or C spread).", "",
             "| MOS | baseline | chosen |", "|---|---|---|"]
    for m in MOS:
        row = [m]
        for n in NETS:
            box = [f(n, m, t, v) for t in TEMPS for v in campaign.SUPPLIES]
            row.append(f"{(max(box) - min(box)) / f(n, m, 27.0, mid) * 100:.2f} %")
        body.append("| " + " | ".join(row) + " |")

    body += ["", "## Cold start, -40 C, 1.08 V", "",
             "Same stimulus and definitions as the baseline cold-start record.", "",
             "| MOS | baseline first edge / startup (ns) | chosen first edge / startup (ns) | baseline / chosen I(VDD) (uA) |",
             "|---|---|---|---|"]
    ns = lambda x: "not reached" if x is None else f"{x * 1e9:.1f}"
    for m in MOS:
        a, b = (r[n, (m, -40.0, lo, "res_typ")] for n in NETS)
        body.append(f"| {m} | {ns(a['first_edge_s'])} / {ns(a['startup_s'])} | {ns(b['first_edge_s'])} / "
                    f"{ns(b['startup_s'])} | {a['i_vdd_a'] * 1e6:.1f} / {b['i_vdd_a'] * 1e6:.1f} |")

    share = lambda n, m, t, v: (lambda x: "undefined" if x is None else f"{x * 100:.2f}")(
        r[n, (m, t, v, "res_typ")]["delay_share"])
    body += ["", "## Delay share of the period at 1.08 / 1.20 / 1.32 V, `res_typ`", "",
             "`undefined`: CAP turns round before reaching a threshold (comparator offset outweighs "
             "its delay), so there is no ramp time to subtract.", "",
             "| MOS | T (C) | baseline (%) | chosen (%) |", "|---|---|---|---|"]
    body += [f"| {m} | {t:g} | " + " | ".join(
        " / ".join(share(n, m, t, v) for v in campaign.SUPPLIES) for n in NETS) + " |"
        for m in MOS for t in TEMPS]

    body += ["", "## Delay share, supply current, duty and swing over all points", "",
             "| Netlist | delay share min / max (%) | points with no delay share | I(VDD) min / max (uA) | I(VDD) mos_tt 27 C 1.2 V | duty min / max (%) | VH - VL min / max (V) |",
             "|---|---|---|---|---|---|---|"]
    for n in NETS:
        rows = [r[n, k] for k in keys()]
        shares = [x["delay_share"] * 100 for x in rows if x["delay_share"] is not None]
        span = lambda get, fmt: f"{format(min(map(get, rows)), fmt)} / {format(max(map(get, rows)), fmt)}"
        body.append(f"| {n} | {min(shares):.2f} / {max(shares):.2f} | {len(rows) - len(shares)} of {len(rows)} | "
                    f"{span(lambda x: x['i_vdd_a'] * 1e6, '.1f')} | "
                    f"{r[n, ('mos_tt', 27.0, mid, 'res_typ')]['i_vdd_a'] * 1e6:.1f} | "
                    f"{min(x['duty_min'] for x in rows) * 100:.2f} / {max(x['duty_max'] for x in rows) * 100:.2f} | "
                    f"{span(lambda x: x['v_h'] - x['v_l'], '.3f')} |")
    path = HERE / "records" / f"{d['run_id']}.md"
    with path.open("x") as handle:
        handle.write("\n".join(body) + "\n")
    print(path, "fail" if failed else "pass")


if __name__ == "__main__":
    if sys.argv[1:2] == ["run"] and len(sys.argv) <= 3:
        run(*sys.argv[2:])
    elif sys.argv[1:2] == ["report"] and len(sys.argv) == 3:
        report(Path(sys.argv[2]).resolve())
    else:
        sys.exit(__doc__)
