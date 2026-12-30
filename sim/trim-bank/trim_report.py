#!/usr/bin/env python3
"""Write the append-only records of one trim-bank run: trim_report.py runs/<id>"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import bank
import gen_trim

HERE = Path(__file__).resolve().parent
TOP = gen_trim.CODES - 1
F = bank.F_NOM
RESUMED = (" (the run was started at `0226398`, which ran the `side` stage and most of the sweep; "
           "it was resumed after the fleet refused capacity, with the same netlists and sweep "
           "decks, checked byte for byte; the window method and resume path changed in between, "
           "before any window result existed; the decks still missing after that were run "
           "later, reusing a log only where its deck and input hashes match)")
SPEC = ("`spec/target-spec.md` as merged at `ba58940` (status **proposed**, decision record "
        "0002). Nothing here is a grade against the specification: it is unratified and these "
        "are schematic results")


class Run:
    def __init__(self, path: Path) -> None:
        self.d = json.loads((path / "results.json").read_text())
        self.id = self.d["run_id"]

    def codes(self, prefix: str) -> dict[int, dict]:
        return {int(c): g for name, p in self.d["points"].items() if name.startswith(prefix)
                for c, g in p["codes"].items()}

    def freqs(self, prefix: str) -> dict[int, float | None]:
        return {c: g["f_hz"] for c, g in self.codes(prefix).items()}

    def record(self, name: str, title: str, ok: bool, body: list[str]) -> bool:
        folder = HERE / "records"
        folder.mkdir(exist_ok=True)
        stem, rev, previous = f"{self.id}-{name}", 1, None
        while (path := folder / f"{stem if rev == 1 else f'{stem}-r{rev}'}.md").exists():
            previous, rev = path, rev + 1
        resume_note = RESUMED if self.id == "20261229-051920-0226398" else ""
        head = [f"# {title}", "",
                f"- Record: `{path.stem}`",
                f"- Verdict: **{'pass' if ok else 'FAIL'}** (against the check stated below; "
                "no spec row is ratified)",
                f"- Spec revision: {SPEC}",
                f"- Commit `{self.d['git_commit']}`{resume_note}, `design/rcosc_trim.spice` sha256 "
                f"`{self.d['netlist_sha256'][:16]}`, PDK `{self.d['inputs']['pdk_commit'][:12]}`",
                f"- Data: `../runs/{self.id}/results.json` (per code; deck and log hashes)", ""]
        text = "\n".join(head + body) + "\n"
        if previous:
            if comparable(previous.read_text()) == comparable(text):
                return ok            # the existing record says the same: reuse it
            link = f"- Supersedes: [`{previous.stem}`]({previous.name}), whose content differs"
            text = "\n".join(head[:-1] + [link, ""] + body) + "\n"
        path.write_text(text)
        return ok


def comparable(text: str) -> str:
    """A record without what legitimately differs between two generations."""
    text = re.sub(r"(?m)^- (Record|Supersedes):.*\n", "", text)
    return re.sub(r"(?m)^- Commit .*?(`design/rcosc_trim\.spice`)", r"- \1", text)


def mhz(f: float | None, digits: int = 4) -> str:
    return "none" if f is None else f"{f / 1e6:.{digits}f}"


def change(f: float | None, base: float | None) -> float | None:
    return None if f is None or base is None else f / base - 1


def ua(g: dict) -> str:
    i = g.get("i_vdd_a")
    return "none" if i is None else f"{i * 1e6:.1f}"


def setup(mos: str, rc: str, temp: float = 25.0, vdd: float = 1.2) -> str:
    res, k = bank.RC[rc]
    return (f"MOS `{mos}`, resistor `{res}`, capacitor scale x{k:g} (assumed +/-25 %, decision "
            f"record 0001; applied as the `m` multiplier of every `cap_cmomi` unit, `cap_typ` "
            f"section; wiring allowances not scaled), {temp:g} C, {vdd:g} V, 20 fF load")


def window(rc: str) -> str:
    return (f"EN rises at {bank.T_EN_NS:g} ns from the disabled operating point; trace to "
            f"{bank.T_STOP_NS[rc]:g} ns; frequency is the reciprocal mean `CLK_OUT` period over "
            f"rising edges from {bank.T_EN_NS + bank.GRADE_FROM_NS:g} ns. This window is shorter "
            "than the draft's observation window (spec 1.2); see the checks record.")


def settling(b: dict) -> str:
    # Issue #5 records predate the explicit divide ratio.
    rises = "one ramp-driver edge" if b.get("divide", 2) == 1 else "two ramp-driver edges"
    return (f"Settled means at least {b['min_periods']} graded periods, (max - min)/mean <= "
            f"{b['spread']:.1%}, second-half mean within {b['drift']:.2%} of the first-half mean, "
            f"{rises} in every output period and no missing edge. A code that "
            "fails has no frequency.")


def pct(x: float | None) -> str:
    return "none" if x is None else f"{100 * x:+.4f} %"


def pair(row: dict | None) -> str:
    return "none" if row is None else f"{row['pair'][0]} -> {row['pair'][1]}"


def step_of(row: dict | None) -> str:
    return "none" if row is None else f"{pct(row['step'])} at {pair(row)}"


def nearest(freqs: dict[int, float | None]) -> dict | None:
    return bank.select_code(freqs) if any(f is not None for f in freqs.values()) else None


def crosses(freqs: dict[int, float | None]) -> bool:
    """Whether the settled codes of a run lie on both sides of 16 MHz."""
    valid = [f for f in freqs.values() if f is not None]
    return bool(valid) and max(valid) > F > min(valid)


def sweep_record(run: Run, rc: str) -> bool:
    codes = run.codes(f"sweep_{rc}_")
    freqs = {c: g["f_hz"] for c, g in codes.items()}
    r = bank.steps(freqs, run.d["bounds"]["step"])
    valid = [c for c, f in freqs.items() if f is not None]
    complete = sorted(freqs) == list(range(TOP + 1))
    ok = complete and len(valid) == len(freqs) and not r["failures"]
    by_kind = {}
    for c in range(TOP):
        a, b = freqs.get(c), freqs.get(c + 1)
        if a and b:
            by_kind.setdefault((c + 1) % gen_trim.SEGMENT_UNITS == 0, []).append((b - a) / a)
    sel = nearest(freqs)
    sel_text = "none" if sel is None else (
        f"{sel['code']}: {mhz(sel['f_hz'])} MHz ({pct(sel['residual'])}), "
        f"{sel['unused_below']} below, {sel['unused_above']} above")
    settled = [g for g in codes.values() if g["f_hz"] is not None]
    currents = [g["i_vdd_a"] * 1e6 for g in codes.values() if g.get("i_vdd_a") is not None]
    body = ["## Check", "",
            f"Every code 0 to {TOP} has a settled frequency, every adjacent step is negative "
            f"(declared direction) and at most {run.d['bounds']['step']:.1%} of the preceding "
            "code's frequency.", "",
            "## Conditions", "", setup("mos_tt", rc) + ".", "", window(rc), "",
            settling(run.d["bounds"]), "",
            "## Result", "",
            "| Quantity | Value |", "|---|---|",
            f"| Codes with a settled frequency | {len(valid)} of {TOP + 1} |",
            f"| Adjacent pairs checked | {r['pairs']} |",
            f"| Failing pairs | {len(r['failures'])} |",
            f"| f(0), f({TOP}) | {mhz(freqs.get(0))} MHz, {mhz(freqs.get(TOP))} MHz |",
            f"| Worst step | {step_of(r['worst'])} |",
            f"| Smallest step | {step_of(r['smallest'])} |",
            *[f"| {'Segment-boundary' if k else 'Within-segment'} steps ({len(v)}) | "
              f"{pct(max(v))} to {pct(min(v))} |" for k, v in sorted(by_kind.items())],
            f"| Largest spread, largest drift (settled codes) | "
            f"{max((g['spread'] for g in settled), default=0):.2e}, "
            f"{max((abs(g['drift']) for g in settled), default=0):.2e} |",
            f"| Code nearest 16 MHz | {sel_text} |",
            f"| Supply current, all codes | {min(currents, default=0):.1f} "
            f"to {max(currents, default=0):.1f} uA |",
            f"| Supply current at code {sel['code'] if sel else 'none'} | "
            f"{ua(codes[sel['code']]) if sel else 'none'} uA |"]
    missing = sorted(set(range(TOP + 1)) - set(valid))
    if missing:
        body += ["", f"Codes without a frequency: {missing}."]
    if r["failures"]:
        body += ["", "## Failures", ""] + [f"- {f}" for f in r["failures"]]
    return run.record(f"sweep-{rc}", f"Full code sweep, {rc} (mos_tt)", ok, body)


def coverage_record(run: Run) -> bool:
    rows, all_ok = [], True
    for rc in ("rclo", "rchi"):
        for mos in bank.MOS:
            if mos == "mos_tt":
                codes = run.codes(f"sweep_{rc}_")
                ends, how = codes, "full sweep"
            else:
                codes = run.codes(f"win_{mos}_{rc}")
                ends, how = run.codes(f"end_{mos}_{rc}"), f"{min(codes)} to {max(codes)}"
            freqs = {c: g["f_hz"] for c, g in codes.items()}
            lo, hi = ends[0]["f_hz"], ends[TOP]["f_hz"]
            sel = nearest(freqs)
            step = bank.steps(freqs, run.d["bounds"]["step"])
            inside = sel is not None and min(freqs) < sel["code"] < max(freqs)
            ok = (None not in freqs.values() and lo is not None and hi is not None
                  and lo > F > hi and inside and crosses(freqs) and not step["failures"]
                  and abs(sel["residual"]) <= run.d["bounds"].get("residual", 0.005)
                  and sel["unused_below"] >= 1 and sel["unused_above"] >= 1)
            all_ok &= ok
            chosen = ("none | none | none | none | none" if sel is None else
                      f"{sel['code']} | {mhz(sel['f_hz'])} | {pct(sel['residual'])} | "
                      f"{sel['unused_below']} | {sel['unused_above']}")
            code, f_hz, residual, below, above = chosen.split(" | ")
            prev, nxt = ((None, None) if sel is None else
                         (freqs.get(sel["code"] - 1), freqs.get(sel["code"] + 1)))
            rows.append(f"| {mos} | {rc} | {mhz(lo, 3)} | {mhz(hi, 3)} | {how} | {code} | "
                        f"{mhz(prev)} / {f_hz} / {mhz(nxt)} | "
                        f"{residual} | {below} | {above} | {step_of(step['worst'])} | "
                        f"{ua(codes[sel['code']]) if sel else 'none'} | {'pass' if ok else 'FAIL'} |")
    body = ["## Check", "",
            f"At each joint R*C extreme and MOS corner: f(0) > 16 MHz > f({TOP}), and the selected "
            "code leaves at least one unused code on each side." +
            (f" Its signed error must be within ±{run.d['bounds']['residual']:.1%}."
             if "residual" in run.d["bounds"] else ""), "",
            "**Selection rule:** the simulated code closest to 16 MHz, ties to the lower code. "
            "At `mos_tt` every code is simulated. At the other corners a window of consecutive "
            "codes is simulated around the code predicted by taking the period as linear in the "
            "code between that corner's two endpoints; the selected code must be strictly inside the "
            "window, every code in the window must be settled, the window must cross 16 MHz and "
            "pass the step check (decreasing). Being nearest over all codes then "
            "rests on the bank staying monotone outside the window at that corner, which was "
            "swept in full only at `mos_tt`.", "",
            "## Conditions", "",
            "`rclo`: " + setup("mos_*", "rclo") + ".", "",
            "`rchi`: " + setup("mos_*", "rchi") + ".", "",
            window("rclo"), "", window("rchi"), "", settling(run.d["bounds"]), "",
            "## Result", "",
            "| MOS | R*C | f(0) MHz | f(383) MHz | codes run | code | f MHz at code-1 / code / code+1 "
            "| residual | below | "
            "above | worst step in run | I(VDD) uA | |", "|" + "---|" * 13, *rows]
    return run.record("coverage", "Trim coverage at the joint R*C extremes and five MOS corners",
                      all_ok, body)


def duty_record(run: Run) -> bool:
    codes = run.codes("duty_")
    settled = {c: g for c, g in codes.items() if g["f_hz"] is not None}
    missing = sorted(set(range(TOP + 1)) - codes.keys())
    unsettled = sorted(codes.keys() - settled.keys())
    affected = sorted(c for c, g in settled.items() if g["cycles_outside"])
    low, high = run.d["bounds"]["duty"]
    body = ["## Conditions", "", setup("mos_ff", "typ", 125, 1.32) + ".",
            "Typical R and capacitor scale ×1, zero capacitor temperature coefficient, no mismatch. "
            "Each static code starts from the disabled DC operating point.",
            f"EN crosses half VDD at {bank.T_EN_NS + 0.5:g} ns. The final 5 µs of the 10 µs "
            f"enabled trace are graded ({bank.DUTY_STOP_NS - bank.DUTY_WINDOW_NS:g} to "
            f"{bank.DUTY_STOP_NS:g} ns). Spec §1.2 requires at least "
            f"{run.d['bounds']['duty_min_periods']} complete cycles with no rise-to-rise gap "
            "or final quiet tail longer than 1.5 mean periods. Each complete cycle must have "
            f"{run.d['bounds']['divide']} driver rise(s) and one output fall.",
            "", "## Result", "",
            f"Every complete cycle is checked at half VDD, high time divided by its own period. "
            f"The inclusive proposed range is {low:.0%}–{high:.0%}.",
            f"Settled codes: {len(settled)} of {TOP + 1}. "
            f"Complete cycles graded: {sum(g['periods'] for g in settled.values())}."]
    if settled:
        for key, label, select in (("duty_min", "Minimum", min), ("duty_max", "Maximum", max)):
            c = select(settled, key=lambda c: settled[c][key])
            body.append(f"{label} cycle duty: {settled[c][key]:.5%} at code {c}.")
    body += ["", f"Codes with any cycle outside the range ({len(affected)}): {affected or 'none'}.",
             f"Unsettled codes ({len(unsettled)}): {unsettled or 'none'}.",
             f"Missing codes ({len(missing)}): {missing or 'none'}."]
    body.extend(f"- Code {c}: {', '.join(codes[c]['faults'])}." for c in unsettled)
    return run.record("duty", "Hot-fast duty over all legal trim codes",
                      not (missing or unsettled or affected), body)


def fault_records(run: Run) -> bool:
    fault = run.d["fault"]
    codes = fault["codes"]
    out = True
    for name, title, freqs, expect, netlist in (
            ("negative-control-baseline", "Negative control, baseline",
             {c: f for c, f in run.freqs("sweep_typ_").items() if c in codes}, [],
             "the committed netlist (codes taken from the typical full sweep)"),
            ("negative-control-fault", "Negative control, one wrong segment weight",
             run.freqs("fault_"), [fault["pair"]],
             f"the committed netlist with segment {fault['segment']} given {fault['units']} "
             "units instead of 16 (`dut_fault.spice`)")):
        r = bank.steps(freqs, run.d["bounds"]["step"])
        flagged = [f["pair"] for f in r["failures"]]
        ok = flagged == expect and sorted(freqs) == list(codes)
        body = ["## Check", "",
                f"The checker (`bank.steps`, the one the sweep records use) over codes "
                f"{codes[0]} to {codes[-1]} must flag exactly: {expect or 'nothing'}. "
                "For the fault run, 'pass' means the fault was detected.", "",
                "## Conditions", "", f"Netlist: {netlist}.", "", setup("mos_tt", "typ") + ".", "",
                window("typ"), "", settling(run.d["bounds"]), "",
                "## Result", "", f"Flagged pairs: {flagged or 'none'}.", "",
                "| Code | f (MHz) | step from previous |", "|---|---|---|"]
        prev = None
        for c in sorted(freqs):
            f = freqs[c]
            step = pct(change(f, prev)) if prev and f else ""
            body.append(f"| {c} | {mhz(f, 5)} | {step} |")
            prev = f
        out &= run.record(name, title, ok, body)
    return out


def checks_record(run: Run) -> bool:
    b = run.d["bounds"]
    ok = True
    body = ["## Solver convergence", "",
            f"Codes at carries and boundaries re-run with tmax 20 ps, reltol 1e-5 (sweep: 50 ps, "
            f"1e-4). |change| <= {b['convergence']:.2%}.", "",
            "| R*C | code | sweep MHz | tight MHz | change |", "|---|---|---|---|---|"]
    for rc in bank.RC:
        base = run.freqs(f"sweep_{rc}_")
        for c, f in sorted(run.freqs(f"tight_{rc}_").items()):
            d = change(f, base[c])
            ok &= d is not None and abs(d) <= b["convergence"]
            body.append(f"| {rc} | {c} | {mhz(base[c], 5)} | {mhz(f, 5)} | {pct(d)} |")
    body += ["", "## Longer window", "",
             "`mos_tt`, typical passives, 1.2 V; frequency over 8.5 to 10 us against the sweep "
             f"window. Bound: |change| <= {b['long']:.2%}. An off segment's switch node floats and "
             "its DC level settles by leakage, so this looks for slow drift. The 25 C rows are the "
             "calibration-window comparison and count in this record's verdict. The 125 C rows do "
             "not: no calibration or coverage result here is at 125 C. They have their own "
             "result below.", "",
             "| T | code | sweep window MHz | 8.5 to 10 us MHz | change | within bound |",
             "|---|---|---|---|---|---|"]
    hot = []
    for t, prefix in ((25, "sweep_typ_"), (125, "base125_")):
        base = run.freqs(prefix)
        for c, f in sorted(run.freqs(f"long_{t}c_").items()):
            d = change(f, base[c])
            within = d is not None and abs(d) <= b["long"]
            if t == 25:
                ok &= within
            else:
                hot.append((c, d, within))
            body.append(f"| {t} C | {c} | {mhz(base[c], 5)} | {mhz(f, 5)} | {pct(d)} | "
                        f"{'yes' if within else 'NO'} |")
    failed = [f"code {c} ({pct(d)})" for c, d, within in hot if not within]
    body += ["", f"**125 C window result: {'FAIL' if failed else 'pass'}**"
             + (f", outside the bound at {', '.join(failed)}." if failed else ".")]
    if failed:
        body += ["", "Consequence: the short window does not give the settled frequency at 125 C. "
                 "No 125 C frequency taken from it may be used as evidence of held-code drift "
                 "(spec R6) or for the spec 1.2 observation window. That work needs a longer "
                 "window or a circuit change, and should first examine the floating nodes of the "
                 "off segments (suspected, not shown). Only `mos_tt`, typical passives, 1.2 V and "
                 "codes 0 and 192 were compared, at 25 C and 125 C: the window is unchecked at "
                 "the passive extremes, the other MOS corners and other temperatures."]
    body += ["", "## Wiring allowance sensitivity (recorded, not graded)", "",
             "Both wiring allowances scaled, at the corner nearest to losing coverage at each "
             "end. Coverage holds where f(0) > 16 MHz > f(383).", "",
             "| Corner | allowance | f(0) MHz | f(383) MHz | covers 16 MHz |", "|---|---|---|---|---|"]
    for rc, mos in (("rclo", "mos_ff"), ("rchi", "mos_ss")):
        for tag, label, prefix in (("w0", "x0", f"wire_w0_{mos}_{rc}"),
                                   ("base", "x1", f"end_{mos}_{rc}"),
                                   ("w15", "x1.5", f"wire_w15_{mos}_{rc}")):
            f = run.freqs(prefix)
            covers = f[0] is not None and f[TOP] is not None and f[0] > F > f[TOP]
            body.append(f"| {mos} {rc} | {label} | {mhz(f[0], 3)} | {mhz(f[TOP], 3)} | "
                        f"{'yes' if covers else 'NO'} |")
    dec = run.d["decoder"]
    dec_ok = not dec["mismatches"] and dec["checked"] == dec["expected"]
    ok &= dec_ok
    body += ["", "## Decoder", "",
             f"`design/trim_decode.spice`, DC operating point at every legal upper field, `mos_ss` "
             f"-40 C 1.08 V: {dec['checked']} outputs checked (expected {dec['expected']}), "
             f"{len(dec['mismatches'])} differ from the select lines the sweeps drive "
             "(levels within 1 % of the rail). The sweeps drive the select lines from ideal "
             "sources; this check is what ties them to the 9-bit code.",
             "", "## Linked records", "",
             f"Switch on-resistance: [`{run.id}-switch`]({run.id}-switch.md). Negative control: "
             f"[`baseline`]({run.id}-negative-control-baseline.md), "
             f"[`fault`]({run.id}-negative-control-fault.md)."]
    return run.record("checks", "Convergence, window, wiring sensitivity and decoder", ok,
                      ["## Check", "",
                       "Solver convergence, the 25 C (calibration) window comparison and the "
                       "decoder mapping, each against the bound in its section. The verdict does "
                       "**not** cover the 125 C window comparison, which is reported separately "
                       "below, or the wiring sensitivity.", ""] + body)


def switch_record(run: Run) -> bool:
    s = run.d["switch"]
    base, add = run.freqs("ronbase_"), run.freqs("ronadd_")
    rows, shifts = [], []
    for c in sorted(base):
        d = change(add[c], base[c])
        shifts.append(d)
        rows.append(f"| {c} | {mhz(base[c], 5)} | {mhz(add[c], 5)} | {pct(d)} |")
    s_base = change(base[192], base[191])
    s_add = change(add[192], add[191])
    ok = None not in shifts and s_add is not None and s_add < 0 \
        and abs(s_add) <= run.d["bounds"]["step"]
    nodes = run.codes("nodes_")
    body = ["## Check", "",
            "The 191 -> 192 boundary step stays in the declared direction and within budget with "
            "the worst switch resistance added a second time.", "",
            "## Conditions", "", setup("mos_ss", "rchi", -40, 1.08) + ".",
            "The bias range and budget runs use the largest-R*C passives (slowest code set). "
            "The DC resistance does not depend on them.", "", window("rchi"), "",
            "## Bias the switches see", "",
            "Switch drain (bank node) minimum and maximum over the graded window, segments "
            f"F0, F3, SEL1, SEL12, SEL23 at codes {sorted(nodes)}:", "",
            f"- on switches: {s['v_lo'] * 1e3:+.2f} to {s['v_hi'] * 1e3:+.2f} mV (source at 0 V, "
            "gate at 1.08 V)",
            f"- off switches: {s['off_node_range_v'][0]:+.3f} to {s['off_node_range_v'][1]:+.3f} V "
            "(gate at 0 V)", "",
            "## On-resistance", "",
            f"DC V/I of one unit switch (w={gen_trim.SWITCH_W} um, l={gen_trim.SWITCH_L} um) over "
            f"the on range, {s['points']} points: **worst {s['ron_worst_ohm']:.0f} ohm** at "
            f"{s['ron_worst_at_v'] * 1e3:+.2f} mV, best {s['ron_best_ohm']:.0f} ohm. A segment of "
            "m units has m switches and m capacitors in parallel, so every unit sees the same "
            "R*C.", "",
            "## Effect on step and coverage", "",
            f"Re-run with {s['ron_worst_ohm']:.0f} ohm per unit added in series with every switch "
            "(`dut_ron.spice`), which roughly doubles the on-resistance:", "",
            "| code | as designed MHz | resistance added MHz | change |", "|---|---|---|---|",
            *rows, "",
            f"Step 191 -> 192: {pct(s_base)} as designed, {pct(s_add)} with resistance added. "
            f"Largest frequency change over these codes: {pct(None if None in shifts else max(shifts, key=abs))}."]
    return run.record("switch", "Switch on-resistance at mos_ss, -40 C, 1.08 V", ok, body)


def main(path: str) -> int:
    """Write (or verify) every record; 1 if any check failed."""
    run = Run(Path(path))
    results = {f"sweep-{rc}": sweep_record(run, rc) for rc in bank.RC}
    results["coverage"] = coverage_record(run)
    if "duty" in run.d["bounds"]:
        results["duty"] = duty_record(run)
    results["negative-control"] = fault_records(run)
    results["checks"] = checks_record(run)
    results["switch"] = switch_record(run)
    print(results)
    return 0 if all(results.values()) else 1


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(sys.argv[1]))
