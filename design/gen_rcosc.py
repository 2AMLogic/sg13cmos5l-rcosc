#!/usr/bin/env python3
"""Generate design/rcosc.sch, the xschem schematic of the oscillator core (issue #4).

The schematic is written rather than drawn because it is regular: every device
pin carries a ``devices/lab_pin.sym`` label at the pin's own coordinate, so the
netlist is exactly the net table below. Sizes and their reasons are in
design/sizing.md. Re-run after changing the table and commit both outputs:

    python3 design/gen_rcosc.py && ./design/netlist.sh
"""

from __future__ import annotations

from pathlib import Path

HEADER = """v {xschem version=3.4.7 file_version=1.2}
G {}
K {}
V {}
S {}
E {}
"""

#: Pin coordinates (dx, dy) of each symbol, in xschem units.
PINS = {
    "nfet": {"D": (20, -30), "G": (-20, 0), "S": (20, 30), "B": (20, 0)},
    "pfet": {"D": (20, 30), "G": (-20, 0), "S": (20, -30), "B": (20, 0)},
    "res": {"P": (0, -30), "M": (0, 30)},
    "cap": {"p": (0, -30), "m": (0, 30)},
    "mom": {"c0": (0, -30), "c1": (0, 30)},
}
SYMBOL = {
    "nfet": "sg13cmos5l_pr/sg13_lv_nmos.sym",
    "pfet": "sg13cmos5l_pr/sg13_lv_pmos.sym",
    "res": "sg13cmos5l_pr/rppd.sym",
    "cap": "devices/capa.sym",
    "mom": "sg13cmos5l_pr/cap_cmomi.sym",
}


class Sch:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.count = 0

    def place(self, kind: str, name: str, attrs: str, nets: dict[str, str]) -> None:
        x, y = 200 * (self.count % 10), 200 * (self.count // 10)
        self.count += 1
        self.lines.append(f"C {{{SYMBOL[kind]}}} {x} {y} 0 0 {{name={name} {attrs}}}")
        for pin, net in nets.items():
            dx, dy = PINS[kind][pin]
            self.lines.append(f"C {{devices/lab_pin.sym}} {x + dx} {y + dy} 0 1 "
                              f"{{name=p{self.count}_{pin} lab={net}}}")

    def fet(self, kind: str, name: str, w: float, l: float, d: str, g: str, s: str,
            m: int = 1) -> None:
        model = "sg13_lv_nmos" if kind == "nfet" else "sg13_lv_pmos"
        bulk = "VSS" if kind == "nfet" else "VDD"
        attrs = f"l={l:g}u w={w:g}u ng=1 m={m} mm_ok=1 model={model} spiceprefix=X"
        self.place(kind, name, attrs, {"D": d, "G": g, "S": s, "B": bulk})

    def n(self, name, w, l, d, g, s="VSS", m=1):
        self.fet("nfet", name, w, l, d, g, s, m)

    def p(self, name, w, l, d, g, s="VDD", m=1):
        self.fet("pfet", name, w, l, d, g, s, m)

    def res(self, name: str, w: float, l: float, a: str, b: str) -> None:
        attrs = f"w={w:g}u l={l:g}u model=rppd body=VSS spiceprefix=X b=0 m=1 mm_ok=1"
        self.place("res", name, attrs, {"P": a, "M": b})

    def cap(self, name: str, value: str, a: str, b: str = "VSS") -> None:
        self.place("cap", name, f"m=1 value={value}", {"p": a, "m": b})

    def inv(self, name, a, y, wn=1.0, wp=2.0, l=0.13):
        self.n(f"M{name}n", wn, l, y, a)
        self.p(f"M{name}p", wp, l, y, a)

    def nand2(self, name, a, b, y, wn=2.0, wp=2.0):
        self.p(f"M{name}pa", wp, 0.13, y, a)
        self.p(f"M{name}pb", wp, 0.13, y, b)
        self.n(f"M{name}na", wn, 0.13, y, a, f"{name}_mid")
        self.n(f"M{name}nb", wn, 0.13, f"{name}_mid", b)

    def tg(self, name, ng, pg, a, b, wn=1.0, wp=2.0):
        """Transmission gate: on when ng is high and pg is low."""
        self.fet("nfet", f"M{name}n", wn, 0.13, a, ng, b)
        self.fet("pfet", f"M{name}p", wp, 0.13, a, pg, b)


def build(s: dict, timing=None, ports=(), title=None) -> str:
    """The core sheet. ``timing(sch)`` replaces the fixed timing capacitor (the
    trim bank uses it), ``ports`` are extra input ports."""
    sch = Sch()
    sch.inv("enb", "EN", "ENB")

    # ---- bias: constant-gm (beta-multiplier) cell, so the comparator tail
    # current does not track the supply -------------------------------------
    lb = s["bias_l"]
    sch.p("MBP1", s["bias_wp"], lb, "NB", "PB")
    sch.p("MBP2", s["bias_wp"], lb, "PB", "PB")
    sch.n("MBN1", s["bias_wn"], lb, "NB", "NB")
    sch.n("MBN2", s["bias_wn"], lb, "PB", "NB", "RSX", m=s["bias_k"])
    sch.res("RBIAS", 1.0, s["rbias_l"], "RSX", "VSS")
    # start-up: ST rises after EN while NB is still low and pulls PB down
    sch.p("MSTP", 0.3, 20.0, "ST", "ENB")
    sch.n("MSTN", 10.0, 0.25, "ST", "NB")
    sch.n("MSTK", 0.5, 0.5, "PB", "ST")
    sch.n("MSTOFF", 1.0, 0.13, "ST", "ENB")
    # disabled: clamp both bias nodes off
    sch.p("MOFFP", 2.0, 0.13, "PB", "EN")
    sch.n("MOFFN", 2.0, 0.13, "NB", "ENB")

    # ---- ratiometric thresholds: VH = 2/3 VDD, VL = 1/3 VDD ----------------
    sch.p("MREF", 20.0, 0.13, "RTOP", "ENB")
    sch.res("RREF1", 0.5, s["rref_l"], "RTOP", "VH")
    sch.res("RREF2", 0.5, s["rref_l"], "VH", "VL")
    sch.res("RREF3", 0.5, s["rref_l"], "VL", "VSS")
    sch.cap("CVH", s["cref"], "VH")
    sch.cap("CVL", s["cref"], "VL")
    # delay compensation (issue #18): mirrors of the bias current push current
    # into VL and pull it from VH. The offset is a fixed voltage, so it narrows
    # the window relatively more at low VDD, where the delay is longest. Both
    # are off with the bias when EN = 0.
    if s["comp_wp"]:
        sch.p("MCMPL", s["comp_wp"], lb, "VL", "PB")
    if s["comp_wn"]:
        sch.n("MCMPH", s["comp_wn"], lb, "VH", "NB")

    # ---- high comparator: NMOS inputs (common mode 2/3 VDD) ----------------
    lc = s["cmp_l"]
    sch.n("MHT", s["tail_wn"], lb, "HS", "NB", m=s["tail_m"])
    sch.n("MHIL", s["pair_wn"], lc, "HD", "CAP", "HS")
    sch.n("MHIR", s["pair_wn"], lc, "HO", "VH", "HS")
    sch.p("MHML", s["load_wp"], lc, "HD", "HD")
    sch.p("MHMR", s["load_wp"], lc, "HO", "HD")
    sch.p("MHKO", 0.5, 0.13, "HO", "EN")
    sch.p("MHKD", 0.5, 0.13, "HD", "EN")
    # HO rises when CAP > VH; CMPH = buffered HO
    sch.inv("hi1", "HO", "HB", wn=s["hi_wn"], wp=s["hi_wp"])
    sch.inv("hi2", "HB", "CMPH")

    # ---- low comparator: PMOS inputs (common mode 1/3 VDD) -----------------
    sch.p("MLT", s["tail_wp"], lb, "LS", "PB", m=s["tail_m"])
    sch.p("MLIL", s["pair_wp"], lc, "LD", "VL", "LS")
    sch.p("MLIR", s["pair_wp"], lc, "LO", "CAP", "LS")
    sch.n("MLML", s["load_wn"], lc, "LD", "LD")
    sch.n("MLMR", s["load_wn"], lc, "LO", "LD")
    sch.n("MLKO", 0.5, 0.13, "LO", "ENB")
    sch.n("MLKD", 0.5, 0.13, "LD", "ENB")
    # LO rises when CAP < VL; CMPL = buffered LO
    sch.inv("li1", "LO", "LB", wn=s["li_wn"], wp=s["li_wp"])
    sch.inv("li2", "LB", "CMPL")

    # ---- enable-gated NAND SR latch: CHG = 1 charges CAP --------------------
    sch.nand2("sn", "CMPL", "EN", "SN")
    sch.nand2("rn", "CMPH", "EN", "RN")
    sch.nand2("q", "SN", "CHGB", "CHG")
    # CHGB = NAND3(RN, CHG, EN): EN = 0 forces CHG = 0 and CAP discharges
    for net in ("RN", "CHG", "EN"):
        sch.p(f"MQB{net}p", 2.0, 0.13, "CHGB", net)
    sch.n("MQBn1", 3.0, 0.13, "CHGB", "RN", "QB1")
    sch.n("MQBn2", 3.0, 0.13, "QB1", "CHG", "QB2")
    sch.n("MQBn3", 3.0, 0.13, "QB2", "EN")

    # ---- ramp: the driver charges and discharges CAP through R -------------
    sch.inv("d1", "CHG", "DB", wn=2.0, wp=4.0)
    sch.inv("d2", "DB", "DRV", wn=s["drv_wn"], wp=s["drv_wp"])
    sch.res("RTIM", 1.0, s["rtim_l"], "DRV", "CAP")
    if timing is None:
        attrs = (f"model=cap_cmomi w={s['ctim_w']:g}u l={s['ctim_l']:g}u mmin=1 mmax=4 "
                 "feed=double subblock=0 m='cap_scale' mm_ok=1 spiceprefix=X")
        sch.place("mom", "CTIM", attrs, {"c0": "CAP", "c1": "VSS"})
    else:
        timing(sch)
    # layout capacitance allowance (design/sizing.md)
    sch.cap("CLAY_CAP", s["clay_cap"], "CAP")
    for net in ("HO", "HD", "LO", "LD"):
        sch.cap(f"CLAY_{net}", s["clay_node"], net)

    # ---- output: the latch itself (divide = 1) or, as in the #4 core, a
    # divide-by-two (transmission-gate D flip-flop, D = Q-bar; divide = 2) ----
    # EN = 0 holds CLK_OUT low either way.
    if s["divide"] == 2:
        # CHGB clocks the master, CHG the slave; EN = 0 holds CLK_OUT low.
        sch.tg("fm1", "CHGB", "CHG", "FG", "FM")
        sch.nand2("fmn", "FM", "EN", "FMB", wn=1.0, wp=1.0)
        sch.inv("fm2i", "FMB", "FM2")
        sch.tg("fm2", "CHG", "CHGB", "FM2", "FM")
        sch.tg("fs1", "CHG", "CHGB", "FM2", "FS")
        sch.nand2("fsn", "FS", "EN", "FG", wn=1.0, wp=1.0)
        sch.inv("fsi", "FG", "FQ")
        sch.tg("fs2", "CHGB", "CHG", "FQ", "FS")
    sch.inv("o1", "FQ" if s["divide"] == 2 else "CHG", "OB")
    sch.inv("o2", "OB", "CLK_OUT", wn=3.0, wp=6.0)

    pins = [("ipin", "VDD"), ("ipin", "VSS"), ("ipin", "EN")]
    pins += [("ipin", net) for net in ports] + [("opin", "CLK_OUT")]
    return sheet(sch, pins, title or "design/rcosc.sch -- generated by design/gen_rcosc.py")


def sheet(sch: Sch, pins, title: str) -> str:
    """The .sch text of one flat sheet."""
    out = [HEADER,
           f"T {{sg13cmos5l-rcosc {title}}} -1400 -700 0 0 0.5 0.5 {{layer=7}}"]
    out += [f"C {{devices/{kind}.sym}} {-400 - 100 * i} -600 0 0 {{name=p_{net} lab={net}}}"
            for i, (kind, net) in enumerate(pins)]
    out += sch.lines + [""]
    return "\n".join(out)


#: Sizes in micrometres; capacitors in farads. See design/sizing.md.
SIZING = {
    "bias_l": 1.0, "bias_wp": 8.0, "bias_wn": 3.0, "bias_k": 4, "rbias_l": 40.0,
    "rref_l": 160.0, "cref": "100f",
    "comp_wp": 0.0, "comp_wn": 0.0, "divide": 1,
    "cmp_l": 0.25,
    "tail_wn": 3.0, "tail_wp": 8.0, "tail_m": 4,
    "pair_wn": 8.0, "load_wp": 6.0, "hi_wn": 1.0, "hi_wp": 2.0,
    "pair_wp": 16.0, "load_wn": 3.0, "li_wn": 2.0, "li_wp": 1.0,
    "drv_wn": 6.0, "drv_wp": 12.0,
    "rtim_l": 287.7, "ctim_w": 15.13, "ctim_l": 24.36, "clay_cap": "50f", "clay_node": "5f",
}

if __name__ == "__main__":
    out = Path(__file__).with_name("rcosc.sch")
    out.write_text(build(SIZING))
    print(f"wrote {out}")
