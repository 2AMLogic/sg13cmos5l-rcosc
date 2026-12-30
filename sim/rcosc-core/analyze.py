"""Turn a wave.txt from deck.py into the recorded quantities (issue #4).

Missing vectors, partial rows and traces ending before the requested stop
time raise ``IncompleteWaveform`` before the circuit is graded.

Definitions (all from the simulated waveform, core = before the divider):

* core period ``t_core``: mean spacing of rising edges of the ramp driver DRV.
  The output period is twice this.
* ramp time ``t_ramp``: per core period, the time CAP takes from VL to VH
  while rising plus from VH to VL while falling (VL, VH: the divider nodes at
  the same instant).
* delay ``t_delay = t_core - t_ramp``: the time CAP spends outside the
  threshold window. It holds the comparator, latch and driver propagation and
  the time CAP needs to come back from its overshoot.
* ramp, delay and propagation are ``None`` if in any graded cycle CAP turns
  round without crossing a threshold (``threshold_unreached_cycles``).
* propagation ``t_prop``: CAP crossing VH to DRV falling through VDD/2 plus
  CAP crossing VL to DRV rising.
* ``divide``: core periods per output period, 1 or 2.
* output frequency: one over the mean graded period *at the output pin*.
  ``clock_faults`` lists why that pin is not a clock running at the core rate
  over ``divide`` through the requested stop time; ``clock_ok`` means the list is empty.
"""

from __future__ import annotations

from pathlib import Path

#: Graded periods start here, ns after EN; SETTLE_LIMIT checks that choice.
GRADE_FROM_NS = 500.0
SETTLE_LIMIT = 0.001      # relative spread of graded periods, max-min over mean
STARTUP_BAND = 0.05       # README draft row: within +/-5 %
DIVIDE_TOL = 0.005        # each graded output period against two core periods


class IncompleteWaveform(ValueError):
    """The simulator's output is partial, so it says nothing about the circuit."""


def read(path: Path) -> dict[str, list[float]]:
    """Read the required vectors by name. Every line, header included, must be whole."""
    with path.open() as handle:
        header = handle.readline()
        if not header.endswith("\n"):
            raise IncompleteWaveform(f"{path.name}: no complete header line")
        names = header.split()
        required = {"time", "v(out)", "v(xdut.cap)", "v(xdut.drv)", "v(xdut.vh)",
                    "v(xdut.vl)", "v(xdut.nb)", "v(xdut.pb)", "v(xdut.st)", "i(vdd)"}
        missing = required.difference(names)
        if missing:
            raise IncompleteWaveform(f"{path.name}: missing columns: {', '.join(sorted(missing))}")
        if len(names) != len(set(names)):
            raise IncompleteWaveform(f"{path.name}: duplicate column names")
        columns: list[list[float]] = [[] for _ in names]
        for number, line in enumerate(handle, 2):
            values = line.split()
            # a cut inside the last number leaves a full count of fields
            if len(values) != len(names) or not line.endswith("\n"):
                raise IncompleteWaveform(f"{path.name}: line {number} is cut short "
                                         f"({len(values)} of {len(names)} fields)")
            for column, value in zip(columns, values):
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


def clock_faults(t_stop, t_core, drv_up, out_up, out_dn, start, divide=2) -> list[str]:
    """Why the output pin is not the core clock over ``divide`` up to ``t_stop``."""
    faults = []
    # A running clock repeats each kind of edge every period, so a tail longer
    # than one period (plus tolerance) means an edge is missing.
    for name, edges, cores in (("driver rising", drv_up, 1), ("output rising", out_up, divide),
                               ("output falling", out_dn, divide)):
        last = edges[-1] if edges else 0.0
        if t_stop - last > cores * t_core * (1 + DIVIDE_TOL):
            faults.append(f"last {name} edge at {last * 1e9:.1f} ns")
    graded = [x for x in out_up if x >= start]
    for a, b in zip(graded, graded[1:]):
        n = sum(a <= x < b for x in drv_up)
        if n != divide or abs((b - a) / (divide * t_core) - 1) > DIVIDE_TOL:
            faults.append(f"output period at {a * 1e9:.1f} ns is {(b - a) * 1e9:.3f} ns over "
                          f"{n} driver edges, not {divide} core periods of {t_core * 1e9:.3f} ns")
            break
    return faults


def analyze(wave: Path, vdd: float, t_en_ns: float, t_stop_ns: float,
            divide: int = 2) -> dict:
    """``divide``: core periods per output period (2 for the #4 netlist)."""
    d = read(wave)
    t = d["time"]
    if not t or t[-1] < t_stop_ns * 1e-9 - 1e-12:
        end = f"at {t[-1] * 1e9:.1f} ns" if t else "with no samples"
        raise IncompleteWaveform(f"trace ends {end}, before the {t_stop_ns:.1f} ns stop time")
    cap, drv, out = d["v(xdut.cap)"], d["v(xdut.drv)"], d["v(out)"]
    vh, vl, idd = d["v(xdut.vh)"], d["v(xdut.vl)"], d["i(vdd)"]
    t_en = t_en_ns * 1e-9
    start = t_en + GRADE_FROM_NS * 1e-9
    drv_up = crossings(t, drv, vdd / 2, True)
    drv_dn = crossings(t, drv, vdd / 2, False)
    out_up = [x for x in crossings(t, out, vdd / 2, True) if x > t_en]
    out_dn = [x for x in crossings(t, out, vdd / 2, False) if x > t_en]
    edges = [x for x in drv_up if x >= start]
    graded_up = [x for x in out_up if x >= start]
    if len(edges) < 6 or len(out_up) < 6 or len(graded_up) < 3:
        return {"oscillates": False, "drv_edges": len(edges), "out_edges": len(out_up)}

    h_up = crossings(t, cap, vh, True)
    h_dn = crossings(t, cap, vh, False)
    l_up = crossings(t, cap, vl, True)
    l_dn = crossings(t, cap, vl, False)
    periods, ramps, props_h, props_l = [], [], [], []
    unreached = 0
    for a, b in zip(edges, edges[1:]):
        periods.append(b - a)
        # A comparator whose offset outweighs its delay trips before CAP gets
        # to the threshold. That cycle then has no ramp or delay time, and the
        # next cycle's crossing must not stand in for it. The cycle's own
        # driver edges (a, turn, b) bound every search; a threshold crossing
        # within 1 ps of the edge it causes counts as reached.
        turn = first_after(drv_dn, a)
        rise_l = first_after(l_up, a - 1e-12)
        rise_h = None if rise_l is None else first_after(h_up, rise_l)
        fall_h = first_after(h_dn, turn)
        fall_l = None if fall_h is None else first_after(l_dn, fall_h)
        if rise_h is None or rise_h > turn + 1e-12 or fall_l is None or fall_l > b + 1e-12:
            unreached += 1
            continue
        ramps.append((rise_h - rise_l) + (fall_l - fall_h))
        props_h.append(turn - rise_h)
        props_l.append(b - fall_l)

    t_core = mean(periods)
    f_out = 1 / mean([b - a for a, b in zip(graded_up, graded_up[1:])])
    faults = clock_faults(t_stop_ns * 1e-9, t_core, drv_up, out_up, out_dn, start, divide)
    # startup: first output period from which every later one is in the band
    out_periods = [b - a for a, b in zip(out_up, out_up[1:])]
    startup = None
    for i in range(len(out_periods) if not faults else 0):
        if all(abs(p * f_out - 1) <= STARTUP_BAND for p in out_periods[i:]):
            startup = out_up[i] - t_en
            break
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
        "clock_ok": not faults,
        "clock_faults": faults,
        "graded_periods": len(periods),
        "t_core_s": t_core,
        "f_out_hz": f_out,
        "threshold_unreached_cycles": unreached,
        "t_ramp_s": None if unreached else mean(ramps),
        "t_delay_s": None if unreached else t_core - mean(ramps),
        "delay_share": None if unreached else 1 - mean(ramps) / t_core,
        "t_prop_h_s": None if unreached else mean(props_h),
        "t_prop_l_s": None if unreached else mean(props_l),
        "settle_spread": spread,
        "settle_drift": mean(periods[half:]) / mean(periods[:half]) - 1,
        "settled": spread <= SETTLE_LIMIT,
        "startup_s": startup,
        "first_edge_s": out_up[0] - t_en,
        "duty_mean": mean(duties),
        "duty_min": min(duties),
        "duty_max": max(duties),
        "i_vdd_a": -average(idd),
        "v_h": average(vh),
        "v_l": average(vl),
        "cap_minus_vh_max_v": max(cap[i] - vh[i] for i in window),
        "cap_minus_vl_min_v": min(cap[i] - vl[i] for i in window),
        "cap_max_v": max(cap[i] for i in window),
        "cap_min_v": min(cap[i] for i in window),
        "v_nb": average(d["v(xdut.nb)"]),
        "v_sg_pb": average([vdd - v for v in d["v(xdut.pb)"]]),
        "v_st_max": max(d["v(xdut.st)"][i] for i in window),
    }
