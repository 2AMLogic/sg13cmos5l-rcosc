"""Bias-following device noise for an ngspice transient (issue #20).

Standard library only; no simulator is started here.

PSP reports each MOSFET's drain noise at an operating point as two numbers:
``sid`` (white, A^2/Hz) and ``sfl`` (flicker, A^2/Hz at 1 Hz, falling as 1/f).
Both are tabulated over (Vgs, Vds, Vsb) for every device geometry. In the
transient, each MOSFET gets a current source between drain and source

    i(t) = sqrt(sid(v(t))) * w(t) + sqrt(sfl(v(t))) * p(t)

where ``w`` is a white and ``p`` a 1/f sequence of unit one-sided density
(1/Hz, and 1/f per Hz), independent for every device, and ``v(t)`` is the
instantaneous bias. ``w`` comes from ngspice ``trrandom`` (held samples,
seeded by ``setseed``); ``p`` from a seeded sample file read by ``filesource``.
``trnoise`` is not used: ``setseed`` does not reproduce it. The two parts are modulated separately, so the change
of spectral shape with bias is carried. What is not carried: any memory in the
flicker process (the usual quasi-static form).

``sid`` does not include the thermal noise of the gate resistance, which PSP
reports separately and which reaches the drain through gm and the gate
capacitances. It is a white voltage source 4kT*Rg in series with each gate,
with Rg read from ``.noise`` for each geometry.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from . import noise

#: Table values are scaled so that the node voltages carrying them are of order one.
WHITE_SCALE = 1e12
FLICKER_SCALE = 1e9
BOLTZMANN = 1.380649e-23
#: Columns per ``filesource``; ngspice 47 crashed reading 61 from one file.
FLICKER_GROUP = 8

MOS_MODELS = {"sg13_lv_nmos": 1, "sg13_lv_pmos": -1}
#: Two-terminal PDK capacitors, left without a source. The compact model has no
#: noise term. Its only resistance in the signal path is the series one, under
#: 1 ohm for the timing device against a timing resistor of tens of kilohms, and
#: the two share the kT/C noise of the timing node in that ratio.
NOISELESS_MODELS = {"cap_cmomi"}


@dataclass(frozen=True)
class Mos:
    name: str
    d: str
    g: str
    s: str
    b: str
    model: str
    geometry: str  # "w=.. l=.. ng=.. m=.."

    @property
    def cls(self) -> str:
        """Table class: devices with the same model and geometry share tables."""
        kind = "n" if MOS_MODELS[self.model] > 0 else "p"
        return kind + "_" + re.sub(r"[^0-9a-z]+", "_", self.geometry.replace("=", ""))


@dataclass(frozen=True)
class Resistor:
    name: str
    a: str
    b: str
    body: str
    geometry: str


def parse(netlist: str) -> tuple[list[Mos], list[Resistor], list[str]]:
    """MOSFETs, ``rppd`` resistors and the other element lines of one subcircuit
    (capacitors, which get no source)."""
    mos, res, other = [], [], []
    for line in netlist.splitlines():
        words = line.split()
        if not words or line[0] in "*.+":
            if line.startswith("+"):
                raise ValueError("continuation lines are not supported")
            continue
        name = words[0]
        if name[0] in "Xx" and len(words) > 5 and words[5] in MOS_MODELS:
            values = dict(w.split("=", 1) for w in words[6:] if "=" in w)
            geometry = " ".join(f"{k}={values[k]}" for k in ("w", "l", "ng", "m") if k in values)
            mos.append(Mos(name, *words[1:5], words[5], geometry))
        elif name[0] in "Xx" and len(words) > 4 and words[4] == "rppd":
            values = [w for w in words[5:] if w.split("=")[0] in ("w", "l", "m", "b")]
            res.append(Resistor(name, *words[1:4], " ".join(values)))
        elif name[0] in "Cc" or (name[0] in "Xx" and len(words) > 3
                                  and words[3] in NOISELESS_MODELS):
            other.append(line)
        else:
            raise ValueError(f"no noise model decision for element: {line}")
    return mos, res, other


def axis(spec: list[float]) -> list[float]:
    """``[start, stop, step]`` as an inclusive list."""
    start, stop, step = spec
    n = round((stop - start) / step)
    return [round(start + i * step, 9) for i in range(n + 1)]


def table_text(title: str, xs, ys, zs, value) -> str:
    """An ngspice ``table3d`` file; ``value(ix, iy, iz)`` gives each entry."""
    lines = [f"* {title}", str(len(xs)), str(len(ys)), str(len(zs)),
             " ".join(f"{v:g}" for v in xs), " ".join(f"{v:g}" for v in ys),
             " ".join(f"{v:g}" for v in zs)]
    for iz in range(len(zs)):
        for iy in range(len(ys)):
            lines.append(" ".join(f"{value(ix, iy, iz):.6e}" for ix in range(len(xs))))
        lines.append("")
    return "\n".join(lines) + "\n"


def table_models(classes) -> list[str]:
    return [f'.model tab{k}{c} table3d (order=2 offset=0 gain=1 file="{c}.{k}.table")'
            for c in sorted(classes) for k in "wf"]


def white_source(node: str, nt: float) -> str:
    """Held Gaussian samples of unit RMS every ``nt``; times ``white_gain(nt)``
    their one-sided density is sinc(f*nt)**2 per Hz."""
    return f"V{node} {node} 0 dc 0 trrandom(2 {nt!r} 0 1 0)"


def white_gain(nt: float) -> float:
    """Held samples of unit RMS every ``nt`` have low-frequency density 2*nt."""
    return 1 / math.sqrt(2 * nt)


def flicker_table(dt: float, n: int) -> tuple[list[float], list[float]]:
    """Amplitude density to synthesize at spacing ``dt`` so that the linearly
    interpolated sequence has density 1/f up to the Nyquist frequency."""
    lo, hi = 1 / (n * dt), 0.5 / dt
    freqs = [lo * (hi / lo) ** (i / 400) for i in range(401)]
    return freqs, [1 / math.sqrt(f) * (math.pi * f * dt / math.sin(math.pi * f * dt)) ** 2
                   for f in freqs]


def flicker_files(stem: str, columns: int) -> list[str]:
    return [f"{stem}-{g}.txt" for g in range(math.ceil(columns / FLICKER_GROUP))]


def flicker_lengths(stop: float, dt: float) -> tuple[int, int]:
    """Number of filesource rows and length of the Fourier transform used to generate them."""
    rows = math.ceil(stop / dt) + 2
    return rows, 1 << rows.bit_length()


def flicker_texts(stem: str, columns: int, stop: float, dt: float, seed: int) -> dict[str, str]:
    """``filesource`` tables of ``columns`` independent 1/f sequences to ``stop``."""
    rows, n = flicker_lengths(stop, dt)
    table = flicker_table(dt, n)
    seqs = noise.synthesize([(*table, seed * 1000 + i) for i in range(columns)], n, dt)
    out = {}
    for g, name in enumerate(flicker_files(stem, columns)):
        part = seqs[g * FLICKER_GROUP:(g + 1) * FLICKER_GROUP]
        out[name] = "".join(f"{i * dt:.8e} " + " ".join(f"{s[i]:.4e}" for s in part) + "\n"
                            for i in range(rows))
    return out


def flicker_source(nodes: list[str], stem: str) -> list[str]:
    """One voltage source per node, column by column of ``flicker_files``."""
    lines = []
    for g, name in enumerate(flicker_files(stem, len(nodes))):
        part = nodes[g * FLICKER_GROUP:(g + 1) * FLICKER_GROUP]
        zeros, ones = " ".join(["0"] * len(part)), " ".join(["1"] * len(part))
        lines += [f"aflk{g} %v([" + " ".join(part) + f"]) flk{g}",
                  f'.model flk{g} filesource (file="{name}" amploffset=[{zeros}] '
                  f"amplscale=[{ones}] timeoffset=0 timescale=1 timerelative=false "
                  "amplstep=false)"]
    return lines


def bias_nodes(m: Mos, tag: str) -> list[str]:
    """Source-referred |Vgs|, |Vds|, |Vsb|, valid when drain and source swap."""
    d, g, s, b = (f"v({n})" for n in (m.d, m.g, m.s, m.b))
    if MOS_MODELS[m.model] > 0:
        src = f"min({d},{s})"
        vgs, vsb = f"{g}-{src}", f"{src}-{b}"
    else:
        src = f"max({d},{s})"
        vgs, vsb = f"{src}-{g}", f"{b}-{src}"
    return [f"Bx{tag} x{tag} 0 v={vgs}",
            f"By{tag} y{tag} 0 v=abs({d}-{s})",
            f"Bz{tag} z{tag} 0 v={vsb}"]


def mos_source(m: Mos, tag: str, nt: float, scale: float = 1.0,
               frozen: tuple[float, float, float] | None = None,
               ports: tuple[str, str] | None = None,
               flicker: str | None = "") -> list[str]:
    """Elements injecting ``m``'s noise. ``frozen`` holds the tables at one bias
    (the stationary control); ``ports`` redirects the current, for the checks.
    ``flicker`` names the node carrying the 1/f sequence ("" for ``nf<tag>``,
    None to inject the white part only)."""
    if frozen is None:
        lines = bias_nodes(m, tag)
    else:
        lines = [f"V{a}{tag} {a}{tag} 0 {v!r}" for a, v in zip("xyz", frozen)]
    a, b = ports or (m.d, m.s)
    nodes = f"%v(x{tag}) %v(y{tag}) %v(z{tag})"
    gain_w = scale * white_gain(nt) / WHITE_SCALE
    gain_f = scale / FLICKER_SCALE
    white = f"Bi{tag} {a} {b} i={gain_w!r}*v(aw{tag})*v(nw{tag})"
    lines += [f"aw{tag} {nodes} %v(aw{tag}) tabw{m.cls}", white_source(f"nw{tag}", nt)]
    if flicker is None:
        return lines + [white]
    return lines + [
        f"af{tag} {nodes} %v(af{tag}) tabf{m.cls}",
        f"{white}+{gain_f!r}*v(af{tag})*v({flicker or 'nf' + tag})",
    ]


def resistor_source(r: Resistor, tag: str, ohm: float, temp_c: float, nt: float,
                    scale: float = 1.0) -> list[str]:
    """Stationary thermal noise 4kT/R of one resistor; no flicker."""
    gain = scale * math.sqrt(4 * BOLTZMANN * (temp_c + 273.15) / ohm) * white_gain(nt)
    return [white_source(f"nr{tag}", nt), f"Br{tag} {r.a} {r.b} i={gain!r}*v(nr{tag})"]


def gate_source(inner: str, outer: str, tag: str, ohm: float, temp_c: float, nt: float,
                scale: float = 1.0) -> list[str]:
    """Thermal noise 4kT*Rg of one gate, in series between ``outer`` and ``inner``."""
    gain = scale * math.sqrt(4 * BOLTZMANN * (temp_c + 273.15) * ohm) * white_gain(nt)
    return [white_source(f"eg{tag}", nt), f"Bg{tag} {inner} {outer} v={gain!r}*v(eg{tag})"]


#: Nodes carrying the extremes of every MOSFET's bias, inside the subcircuit.
EXCURSION_NODES = tuple((f"{a}{f}", a, f) for a in "xyz" for f in ("min", "max"))

#: Inputs of one source in an extreme's tree. ngspice evaluates a B source's
#: derivative for each of its inputs on every Newton iteration, and each
#: derivative of a nested min/max walks the whole expression. One source over
#: all N devices therefore costs about N squared per iteration, which was some
#: 60 % of a 61-device core unit's run time. Sources of a few inputs feeding
#: one another give the same value for about N.
EXCURSION_FAN_IN = 4


def excursion_sources(tags: list[str]) -> list[str]:
    """Running min and max of Vgs (x), Vds (y) and Vsb (z) over all devices, so
    a run can be checked against the table axes it was interpolated from. Each
    extreme is a tree of ``EXCURSION_FAN_IN``-input sources ending at its node
    in ``EXCURSION_NODES``."""
    def fold(func: str, items: list[str]) -> str:
        if len(items) == 1:
            return items[0]
        half = len(items) // 2
        return f"{func}({fold(func, items[:half])},{fold(func, items[half:])})"
    lines = []
    for node, a, func in EXCURSION_NODES:
        items, level = [f"v({a}{t})" for t in tags], 0
        while len(items) > EXCURSION_FAN_IN:
            reduced = []
            for j in range(0, len(items), EXCURSION_FAN_IN):
                group = items[j:j + EXCURSION_FAN_IN]
                if len(group) == 1:  # nothing to reduce: it joins the next level as it is
                    reduced.append(group[0])
                    continue
                mid = f"{node}_{level}_{j // EXCURSION_FAN_IN}"
                lines.append(f"Be{mid} {mid} 0 v={fold(func, group)}")
                reduced.append(f"v({mid})")
            items, level = reduced, level + 1
        lines.append(f"Be{node} {node} 0 v={fold(func, items)}")
    return lines


def noisy_netlist(netlist: str, ohms: dict[str, float], rg: dict[str, float], temp_c: float,
                  nt: float, scale: float, flicker_stem: str) -> str:
    """``netlist`` with every MOSFET's and resistor's noise source added inside
    its ``.subckt``."""
    mos, res, _ = parse(netlist)
    extra = [f"* injected noise: {len(mos)} MOSFETs, {len(res)} resistors, scale {scale!r}"]
    for i, m in enumerate(mos):
        extra += mos_source(m, f"m{i}", nt, scale)
        extra += gate_source(f"gnm{i}", m.g, f"m{i}", rg[m.cls], temp_c, nt, scale)
    extra += excursion_sources([f"m{i}" for i in range(len(mos))])
    extra += flicker_source([f"nfm{i}" for i in range(len(mos))], flicker_stem)
    for i, r in enumerate(res):
        extra += resistor_source(r, f"r{i}", ohms[r.name], temp_c, nt, scale)
    lines = netlist.splitlines()
    # each device's gate moves to the node behind its series source
    inner = {m.name: f"gnm{i}" for i, m in enumerate(mos)}
    for j, line in enumerate(lines):
        words = line.split()
        if words and words[0] in inner:
            words[2] = inner[words[0]]
            lines[j] = " ".join(words)
    ends = [i for i, ln in enumerate(lines) if ln.strip().lower().startswith(".ends")]
    if len(ends) != 1:
        raise ValueError("expected exactly one .subckt")
    return "\n".join(lines[:ends[0]] + extra + lines[ends[0]:]) + "\n"
