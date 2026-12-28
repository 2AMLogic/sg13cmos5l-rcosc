"""Turn a wave.txt from deck.py into the recorded quantities (issue #4).

Definitions (all from the simulated waveform, core = before the divider):

* core period ``t_core``: mean spacing of rising edges of the ramp driver DRV.
  The output period is twice this.
* ramp time ``t_ramp``: per core period, the time CAP takes from VL to VH
  while rising plus from VH to VL while falling (VL, VH: the divider nodes at
  the same instant).
* delay ``t_delay = t_core - t_ramp``: the time CAP spends outside the
  threshold window. It holds the comparator, latch and driver propagation and
  the time CAP needs to come back from its overshoot.
* propagation ``t_prop``: CAP crossing VH to DRV falling through VDD/2 plus
  CAP crossing VL to DRV rising.
"""

from __future__ import annotations

from pathlib import Path

#: Graded periods start here, ns after EN; SETTLE_LIMIT checks that choice.
GRADE_FROM_NS = 500.0
SETTLE_LIMIT = 0.001      # relative spread of graded periods, max-min over mean
STARTUP_BAND = 0.05       # README draft row: within +/-5 %


def read(path: Path) -> dict[str, list[float]]:
    with path.open() as handle:
        names = handle.readline().split()
        columns: list[list[float]] = [[] for _ in names]
        for line in handle:
            for column, value in zip(columns, line.split()):
                column.append(float(value))
    return dict(zip(names, columns))


def crossings(t, y, level, rising: bool) -> list[float]:
    """Interpolated times at which y - level changes sign in one direction."""
    out = []
    for i in range(1, len(t)):
        a = y[i - 1] - (level[i - 1] if isinstance(level, list) else level)
        b = y[i] - (level[i] if isinstance(level, list) else level)
        if (a < 0 <= b) if rising else (a > 0 >= b):
            out.append(t[i - 1] + (t[i] - t[i - 1]) * a / (a - b))
    return out


def mean(x):
    return sum(x) / len(x)


def first_after(times, t0):
    return next((t for t in times if t > t0), None)


def analyze(wave: Path, vdd: float, t_en_ns: float) -> dict:
    d = read(wave)
    t = d["time"]
    cap, drv, out = d["v(xdut.cap)"], d["v(xdut.drv)"], d["v(out)"]
    vh, vl, idd = d["v(xdut.vh)"], d["v(xdut.vl)"], d["i(vdd)"]
    t_en = t_en_ns * 1e-9
    start = t_en + GRADE_FROM_NS * 1e-9
    drv_up = crossings(t, drv, vdd / 2, True)
    drv_dn = crossings(t, drv, vdd / 2, False)
    out_up = [x for x in crossings(t, out, vdd / 2, True) if x > t_en]
    out_dn = [x for x in crossings(t, out, vdd / 2, False) if x > t_en]
    edges = [x for x in drv_up if x >= start]
    if len(edges) < 6 or len(out_up) < 6:
        return {"oscillates": False, "drv_edges": len(edges), "out_edges": len(out_up)}

    h_up = crossings(t, cap, vh, True)
    h_dn = crossings(t, cap, vh, False)
    l_up = crossings(t, cap, vl, True)
    l_dn = crossings(t, cap, vl, False)
    periods, ramps, props_h, props_l = [], [], [], []
    for a, b in zip(edges, edges[1:]):
        rise_l = first_after(l_up, a - 1e-12)
        rise_h = first_after(h_up, rise_l)
        stop = first_after(drv_dn, rise_h)
        fall_h = first_after(h_dn, stop)
        fall_l = first_after(l_dn, fall_h)
        go = first_after(drv_up, fall_l)
        periods.append(b - a)
        ramps.append((rise_h - rise_l) + (fall_l - fall_h))
        props_h.append(stop - rise_h)
        props_l.append(go - fall_l)

    t_core = mean(periods)
    f_out = 1 / (2 * t_core)
    # startup: first output period from which every later one is in the band
    out_periods = [b - a for a, b in zip(out_up, out_up[1:])]
    startup = None
    for i in range(len(out_periods)):
        if all(abs(p * f_out - 1) <= STARTUP_BAND for p in out_periods[i:]):
            startup = out_up[i] - t_en
            break
    graded_up = [x for x in out_up if x >= start]
    duties = [(first_after(out_dn, a) - a) / (b - a)
              for a, b in zip(graded_up, graded_up[1:])]
    window = [i for i in range(len(t)) if edges[0] <= t[i] <= edges[-1]]
    span = t[window[-1]] - t[window[0]]

    def average(y):
        return sum((y[i] + y[i - 1]) / 2 * (t[i] - t[i - 1]) for i in window[1:]) / span

    spread = (max(periods) - min(periods)) / t_core
    half = len(periods) // 2
    return {
        "oscillates": True,
        "graded_periods": len(periods),
        "t_core_s": t_core,
        "f_out_hz": f_out,
        "t_ramp_s": mean(ramps),
        "t_delay_s": t_core - mean(ramps),
        "delay_share": 1 - mean(ramps) / t_core,
        "t_prop_h_s": mean(props_h),
        "t_prop_l_s": mean(props_l),
        "settle_spread": spread,
        "settle_drift": mean(periods[half:]) / mean(periods[:half]) - 1,
        "settled": spread <= SETTLE_LIMIT,
        "startup_s": startup,
        "first_edge_s": out_up[0] - t_en,
        "duty_min": min(duties),
        "duty_max": max(duties),
        "i_vdd_a": -average(idd),
        "v_h": average(vh),
        "v_l": average(vl),
        "cap_max_v": max(cap[i] for i in window),
        "cap_min_v": min(cap[i] for i in window),
        "v_nb": average(d["v(xdut.nb)"]),
        "v_sg_pb": average([vdd - v for v in d["v(xdut.pb)"]]),
        "v_st_max": max(d["v(xdut.st)"][i] for i in window),
    }
