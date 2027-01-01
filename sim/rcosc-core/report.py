#!/usr/bin/env python3
"""Write the issue #4 records from one campaign run: report.py runs/<run-id>

A record is written once and never rewritten (open mode "x").
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import analyze
import campaign
import deck

HERE = Path(__file__).resolve().parent
MOS = campaign.MOS


class Run:
    def __init__(self, path: Path) -> None:
        self.dir = path
        self.data = json.loads((path / "results.json").read_text())
        self.points = self.data["points"]
        self.tc_ppm = 0

    @property
    def passives(self) -> str:
        if "cap_factors" in self.data:
            return (f"Fixed cap_cmomi on CAP, res_typ, k=1, TC={self.tc_ppm:+d} ppm/K about 25 °C. "
                    "Decision record 0001 supplies the assumed spread and temperature coefficient. "
                    "CLAY_CAP (50 fF) and comparator wiring (5 fF per node) are fixed.")
        return ("Passives: res_typ and an ideal 400 fF timing capacitor, with 50 fF on CAP "
                "and 5 fF on each comparator node for layout.")

    def get(self, mos, temp, vdd, solver="base", held=False) -> dict:
        p = deck.Point(mos=mos, temp=temp, vdd=vdd, solver=solver,
                       hold=(0, 0) if held else None, cap_tc_ppm=0 if temp == 25 else self.tc_ppm)
        r = self.points[p.id]
        if not r.get("oscillates"):
            raise SystemExit(f"{mos} {temp} {vdd} {solver}: does not oscillate: {r}")
        return r

    def convergence(self, keys) -> tuple[list[str], bool]:
        """Table of the tight-solver change for (mos, temp, vdd, held) keys."""
        bound = self.data["convergence_bound"]
        rows = ["| Point | T_core base (ns) | T_core tight (ns) | change | settle spread base / tight | output clock | verdict |",
                "|---|---|---|---|---|---|---|"]
        ok = True
        for mos, temp, vdd, held in keys:
            a, b = (self.get(mos, temp, vdd, s, held) for s in campaign.SOLVERS)
            good = campaign.converged(a, b, bound)
            change = b["t_core_s"] / a["t_core_s"] - 1
            faults = a["clock_faults"] + b["clock_faults"]
            clock = a["clock_ok"] and b["clock_ok"]
            ok &= good
            rows.append(
                f"| {mos} {temp:g} C {vdd:.2f} V{' (bias held)' if held else ''} | "
                f"{a['t_core_s'] * 1e9:.4f} | {b['t_core_s'] * 1e9:.4f} | {change * 100:+.4f} % | "
                f"{a['settle_spread'] * 100:.4f} % / {b['settle_spread'] * 100:.4f} % | "
                f"{'ok' if clock else '; '.join(faults)} | {'pass' if good else 'FAIL'} |")
        return rows, ok

    def write(self, name: str, title: str, graded: tuple[list[str] | None, bool],
              body: list[str]) -> None:
        """``graded`` is a ``convergence`` result; rows are None for a record with no solver table."""
        rows, ok = graded
        d = self.data
        raw = d.get("regrade_of", d["run_id"])
        if self.tc_ppm:
            # as in the unit names: tcm100 for -100 ppm/K, tcp100 for +100
            name += f"-tc{'m' if self.tc_ppm < 0 else 'p'}{abs(self.tc_ppm)}"
        head = [
            f"# {title}", "",
            f"- Record: `{d['run_id']}-{name}`",
            f"- Verdict: **{'pass' if ok else 'fail'}** (solver convergence, settling and output clock; "
            "no spec row is ratified, issue #1)",
            f"- Commit `{d['git_commit']}`, netlist `design/rcosc.spice` sha256 `{d['netlist_sha256'][:16]}`",
            f"- Raw results, requests, klt reports and decks: `../runs/{raw}/`",
        ]
        if raw != d["run_id"]:
            head += [f"- Supersedes `{raw}-{name}`: the same waveforms (hashes checked, nothing "
                     f"re-simulated) graded at commit `{d['analysis_commit']}`, which also checks the "
                     "clock at the output pin through the stop time and takes f_out from it. "
                     f"Results: `../runs/{d['run_id']}/results.json`",
                     "- Model inputs: the run's staged files match the pinned PDK "
                     f"`{d['inputs']['pdk_commit'][:12]}` and netlist. Each waveform hash matches the original run."]
        head += [""]
        notes = self.dir.parent / raw / "NOTES.md"
        if notes.exists():
            head += ["## Run provenance", "", notes.read_text().rstrip(), ""]
        if rows is not None:
            # runs from before the key existed used the divide-by-two netlist
            edges, cores = (("two driver edges", "two core periods") if d.get("divide", 2) == 2
                            else ("one driver edge", "one core period"))
            head += [
                "## Solver convergence and settling", "",
                f"Bounds fixed in `campaign.py` / `analyze.py` before the run: the period may move by at most "
                f"{d['convergence_bound'] * 100:.2f} % from the base setting (tmax 50 ps, reltol 1e-4) to the tight "
                f"one (tmax 20 ps, reltol 1e-5). Graded periods start {d['grade_from_ns']:g} ns after EN, and "
                f"their (max - min) / mean must not exceed {d['settle_limit'] * 100:.1f} %. "
                f"The output must have edges up to the stop time, and every graded output period must "
                f"span {edges} and be within {analyze.DIVIDE_TOL * 100:.1f} % of {cores}.", "",
            ] + rows + [""]
        out = HERE / "records" / f"{d['run_id']}-{name}.md"
        out.parent.mkdir(exist_ok=True)
        with out.open("x") as handle:
            handle.write("\n".join(head + body) + "\n")
        print(out, "pass" if ok else "FAIL")


def delay_cell(value, scale, digits):
    # Comparator offset can reverse the ramp before a threshold crossing.
    return "undefined" if value is None else f"{value * scale:.{digits}f}"


def share(run: Run) -> None:
    core = ("`T_core` is the period before the divide-by-two" if run.data.get("divide", 2) == 2
            else "`T_core` is the output period (no divider)")
    keys = [(m, t, v, False) for m, t, v in campaign.SHARE_POINTS]
    body = [
        "## Comparator share of the period", "", run.passives, "",
        "Delay is separated from the waveform: `T_ramp` is the time per core period that CAP "
        "spends moving between the two divider voltages VL and VH (up plus down), and "
        "`T_delay = T_core - T_ramp` is the time it spends outside that window: comparator, "
        "latch and driver propagation plus the return from overshoot. "
        f"{core}. `t_prop` is threshold crossing to driver edge alone.", "",
        "| Point | f_out (MHz) | T_core (ns) | T_ramp (ns) | T_delay (ns) | share (%) | share, tight (%) | t_prop high / low (ns) | CAP swing (V) | VL / VH (V) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for m, t, v in campaign.SHARE_POINTS:
        r, x = run.get(m, t, v), run.get(m, t, v, "tight")
        body.append(
            f"| {m} {t:g} C {v:.2f} V | {r['f_out_hz'] / 1e6:.3f} | {r['t_core_s'] * 1e9:.3f} | "
            f"{delay_cell(r['t_ramp_s'], 1e9, 3)} | {delay_cell(r['t_delay_s'], 1e9, 3)} | "
            f"{delay_cell(r['delay_share'], 100, 2)} | "
            f"{delay_cell(x['delay_share'], 100, 2)} | {delay_cell(r['t_prop_h_s'], 1e9, 2)} / "
            f"{delay_cell(r['t_prop_l_s'], 1e9, 2)} | "
            f"{r['cap_min_v']:.3f} to {r['cap_max_v']:.3f} | {r['v_l']:.3f} / {r['v_h']:.3f} |")
    run.write("share", "Comparator share of the period", run.convergence(keys), body)


def split(run: Run, m: str, t: float, solver: str) -> dict:
    """Frequency change 1.08 -> 1.32 V over f(1.2 V), and its parts."""
    a = {v: run.get(m, t, v, solver) for v in campaign.SUPPLIES}
    b = {v: run.get(m, t, v, solver, held=True) for v in campaign.SUPPLIES}
    lo, mid, hi = campaign.SUPPLIES
    w = a[mid]["t_core_s"] / (a[lo]["t_core_s"] * a[hi]["t_core_s"])

    def law(v):
        vh, vl = b[v]["v_h"], b[v]["v_l"]
        return math.log((v - vl) / (v - vh)) + math.log(vh / vl)

    total = w * (a[lo]["t_core_s"] - a[hi]["t_core_s"])
    bias = w * ((a[lo]["t_core_s"] - b[lo]["t_core_s"]) - (a[hi]["t_core_s"] - b[hi]["t_core_s"]))
    delay = threshold = residual = None
    if b[lo]["t_delay_s"] is not None and b[hi]["t_delay_s"] is not None:
        delay = w * (b[lo]["t_delay_s"] - b[hi]["t_delay_s"])
    if b[mid]["t_ramp_s"] is not None:
        threshold = w * b[mid]["t_ramp_s"] * (law(lo) - law(hi)) / law(mid)
    if threshold is not None and delay is not None:
        residual = total - threshold - delay - bias
    return {"total": total, "threshold": threshold, "delay": delay, "bias": bias,
            "residual": residual,
            "hold_check": b[mid]["t_core_s"] / a[mid]["t_core_s"] - 1, "natural": a}


def supply(run: Run) -> None:
    keys = [(m, t, v, held) for m, t, _ in campaign.SHARE_POINTS
            for held in (False, True) for v in campaign.SUPPLIES]
    body = [
        "## Frequency change from 1.08 V to 1.32 V, R and C held", "", run.passives, "",
        "`df = (f(1.32) - f(1.08)) / f(1.2)`. A second set of runs holds the bias cell's two "
        "gate-source voltages at their 1.2 V values with ideal sources while the supply moves. "
        "With `T` the free-running core period, `T_h` the held-bias one and "
        "`w = T(1.2) / (T(1.08) T(1.32))`, the parts are:", "",
        "- **threshold**: what the RC law predicts from the measured divider voltages alone, "
        "`w * T_ramp_h(1.2) * (k(1.08) - k(1.32)) / k(1.2)`, "
        "`k = ln((VDD-VL)/(VDD-VH)) + ln(VH/VL)`.",
        "- **delay**: `w * (T_delay_h(1.08) - T_delay_h(1.32))`, the delay change at constant bias.",
        "- **bias**: `w * ([T - T_h](1.08) - [T - T_h](1.32))`, what letting the bias follow the supply adds.",
        "- **residual**: `df` minus the three. It equals the ramp-time change that the threshold law "
        "does not predict (driver resistance, voltage-dependent device capacitance, kickback).", "",
        "| Point | f at 1.08 / 1.20 / 1.32 V (MHz) | df | threshold | delay | bias | residual | df, tight | hold check |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    pct = lambda x: "undefined" if x is None else f"{x * 100:+.3f} %"
    for m, t, _ in campaign.SHARE_POINTS:
        s, x = split(run, m, t, "base"), split(run, m, t, "tight")
        f = " / ".join(f"{s['natural'][v]['f_out_hz'] / 1e6:.3f}" for v in campaign.SUPPLIES)
        body.append(f"| {m} {t:g} C | {f} | {pct(s['total'])} | {pct(s['threshold'])} | {pct(s['delay'])} | "
                    f"{pct(s['bias'])} | {pct(s['residual'])} | {pct(x['total'])} | {pct(s['hold_check'])} |")
    body += ["", "Hold check: the held-bias period at 1.2 V against the free-running one. It should be "
             "near zero; it is carried inside the bias part.", "",
             "| Point | VDD | V(NB) (V) | VDD - V(PB) (V) | I(VDD) (uA) | delay share (%) |", "|---|---|---|---|---|---|"]
    for m, t, _ in campaign.SHARE_POINTS:
        for v in campaign.SUPPLIES:
            r = run.get(m, t, v)
            body.append(f"| {m} {t:g} C | {v:.2f} | {r['v_nb']:.4f} | {r['v_sg_pb']:.4f} | "
                        f"{r['i_vdd_a'] * 1e6:.1f} | {delay_cell(r['delay_share'], 100, 2)} |")
    run.write("supply", "Supply sensitivity, split", run.convergence(keys), body)


def startup_us(r: dict) -> str:
    return "not reached" if r["startup_s"] is None else f"{r['startup_s'] * 1e6:.4f} us"


def startup_row(r: dict, label: str) -> str:
    return (f"| {label} | {r['f_out_hz'] / 1e6:.3f} | {r['first_edge_s'] * 1e9:.1f} | "
            f"{'not reached' if r['startup_s'] is None else format(r['startup_s'] * 1e9, '.1f')} | "
            f"{r['duty_min'] * 100:.2f} to {r['duty_max'] * 100:.2f} | {r['i_vdd_a'] * 1e6:.1f} |")


STIMULUS = ("Stimulus: VDD is up from t = 0 with EN low, the initial state is the DC operating point "
            "of that disabled circuit (no `.ic`, no `UIC`), and EN rises over 1 ns at 20 ns. Output "
            "load 20 fF. Startup is the time from EN to the first output rising edge after which "
            "every output period is within +/-5 % of the settled period.")
TABLE = ["| Point | f_out (MHz) | first edge (ns) | startup (ns) | duty (%) | I(VDD) (uA) |",
         "|---|---|---|---|---|---|"]


def typical(run: Run) -> None:
    keys = [("mos_tt", 25.0, 1.2, False)]
    r = run.get("mos_tt", 25.0, 1.2)
    body = ["## Startup, duty cycle and active current at typical", "", run.passives, "", STIMULUS, ""]
    body += TABLE + [startup_row(r, "mos_tt 25 C 1.20 V"),
                     startup_row(run.get("mos_tt", 27.0, 1.2), "mos_tt 27 C 1.20 V"), ""]
    body += ["Against the draft (unratified) README rows, at 25 C:", "",
             "| Row | Draft | Measured |", "|---|---|---|",
             f"| Startup to within +/-5 % | <= 2.0 us | {startup_us(r)} |",
             f"| Duty cycle, 20 fF | 48 to 52 % | {r['duty_min'] * 100:.2f} to {r['duty_max'] * 100:.2f} % |",
             f"| Active current | <= 120 uA | {r['i_vdd_a'] * 1e6:.1f} uA |",
             f"| Output frequency | 16.0 MHz (after trim) | {r['f_out_hz'] / 1e6:.3f} MHz (untrimmed core) |"]
    run.write("typical", "Typical operating point", run.convergence(keys), body)


def cold_start(run: Run) -> None:
    keys = [(m, -40.0, 1.08, False) for m in MOS]
    body = ["## Start from EN rising at -40 C, 1.08 V, five MOS corners", "", run.passives, "", STIMULUS, ""]
    body += TABLE + [startup_row(run.get(m, -40.0, 1.08), f"{m} -40 C 1.08 V") for m in MOS]
    graded = run.convergence(keys)
    running = all(run.get(m, -40.0, 1.08, s)["clock_ok"] for m in MOS for s in campaign.SOLVERS)
    body += ["", ("Each corner's output toggles through to the stop time." if running else
                  "**At least one corner's output does not run through to the stop time**; see the "
                  "output clock column.") + " This covers `res_typ` only."]
    run.write("cold-start", "Cold, low-supply startup", graded, body)


def resistors(run: Run) -> None:
    d = run.data["resistors"]
    body = ["## rppd against rhigh", "",
            "`.op` at 0.1 V, `w=1u l=100u`, `cornerRES.lib` sections. Temperature change is relative "
            "to 27 C in the same section; corner change is relative to `res_typ` at 27 C.", ""]
    for name in ("rppd", "rhigh"):
        nominal = d["res_typ@27"][f"r_{name}"]
        body += [f"### {name}", "", "| Section | -40 C (ohm) | 27 C (ohm) | 125 C (ohm) | -40 C vs 27 C | 125 C vs 27 C | 27 C vs res_typ |",
                 "|---|---|---|---|---|---|---|"]
        for c in campaign.RES_CORNERS:
            cold, room, hot = (d[f"{c}@{t}"][f"r_{name}"] for t in campaign.RES_TEMPS)
            body.append(f"| {c} | {cold:.1f} | {room:.1f} | {hot:.1f} | {(cold / room - 1) * 100:+.2f} % | "
                        f"{(hot / room - 1) * 100:+.2f} % | {(room / nominal - 1) * 100:+.2f} % |")
        body.append("")
    body += ["**Choice: rppd.** Its temperature drift is roughly a tenth of rhigh's, which one trim at "
             "25 C cannot remove, and its corner spread, which the trim must cover, is smaller.",
             "", "This is a model comparison with no solver settings to converge (DC operating points)."]
    run.write("resistor", "Timing resistor: rppd against rhigh", (None, True), body)


if __name__ == "__main__":
    run = Run(Path(sys.argv[1]).resolve())
    for tc in run.data.get("cap_tc_ppm", [0]):
        run.tc_ppm = tc
        for step in (share, supply, typical, cold_start):
            step(run)
    run.tc_ppm = 0
    if "regrade_of" not in run.data:
        resistors(run)
    if "cap_factors" in run.data:
        from cap_report import write
        if not write(run):
            sys.exit("Capacitor checks failed. See the recorded conditions and nominal result.")
