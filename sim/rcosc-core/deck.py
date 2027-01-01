"""Compose one oscillator-core deck and read its waveform back (issue #4).

The deck refers to the models, the OSDI objects and the DUT netlist by paths
relative to its own directory, so the same bytes run locally and as a
``klt sim`` deck-list unit on the batch fleet.
"""

from __future__ import annotations

import json
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
NETLIST = ROOT / "design" / "rcosc.spice"
OSDI = ("psp103", "psp103_nqs", "r3_cmc", "mosvar", "cap_cmomi", "cap_cmomf")
#: Written by stage() beside the decks: what the run's simulator inputs were.
INPUTS = "inputs.json"

sys.path.insert(0, str(ROOT / "sim"))
from harness import pdk as harness_pdk  # noqa: E402
from harness import toolchain  # noqa: E402

#: Solver settings. "base" is graded; "tight" is the convergence check.
SOLVER = {
    "base": {"tmax_ps": 50, "reltol": "1e-4"},
    "tight": {"tmax_ps": 20, "reltol": "1e-5"},
}


@dataclass(frozen=True)
class Point:
    mos: str = "mos_tt"
    temp: float = 27.0
    vdd: float = 1.2
    res: str = "res_typ"
    solver: str = "base"
    t_stop_ns: float = 1200.0
    t_en_ns: float = 20.0
    #: (V(NB), VDD - V(PB)) to hold the bias at; None leaves the bias cell free.
    hold: tuple[float, float] | None = None

    # Decision record 0001. k and the signed TC are independent assumptions.
    cap_factor: float = 1.0
    cap_tc_ppm: int = 0

    @property
    def id(self) -> str:
        temp = f"{self.temp:g}".replace("-", "m")
        scale = f"_k{self.cap_factor:g}" if self.cap_factor != 1 else ""
        tc = f"_tc{self.cap_tc_ppm}" if self.cap_tc_ppm else ""
        held = "_held" if self.hold else ""
        return (f"{self.mos}_{self.res}{scale}{tc}_{temp}c_{self.vdd:.2f}v_{self.solver}{held}"
                .replace(".", "p").replace("-", "m"))


def checked_pdk() -> harness_pdk.Pdk:
    """The PDK install, refused unless it is the pinned revision and its OSDI
    objects match their build manifest (the harness's own checks)."""
    pdk = harness_pdk.find_pdk()
    pinned = toolchain.load_pins()["pdk_version"]
    problems = pdk.osdi_problems()
    if pdk.version != pinned:
        problems.insert(0, f"PDK is at {pdk.version}, not the pinned {pinned}")
    if problems:
        sys.exit("unverified model inputs; nothing was simulated:\n  " + "\n  ".join(problems))
    return pdk


def sources(pdk: harness_pdk.Pdk) -> dict[str, Path]:
    """Staged relative path -> the file it must be a copy of."""
    ngspice = pdk.path / "libs.tech" / "ngspice"
    files = {p.relative_to(ngspice).as_posix(): p
             for p in sorted((ngspice / "models").rglob("*")) if p.is_file()}
    files.update({f"{name}.osdi": ngspice / "osdi" / f"{name}.osdi" for name in OSDI})
    files["dut.spice"] = NETLIST
    return files


def input_mismatches(workdir: Path, expected: dict[str, str]) -> list[str]:
    """Staged files that are missing, extra or differ from ``expected`` hashes."""
    names = set(expected) | {p.relative_to(workdir).as_posix()
                             for p in (workdir / "models").rglob("*") if p.is_file()}
    return sorted(n for n in names
                  if not (workdir / n).is_file()
                  or harness_pdk.sha256_file(workdir / n) != expected.get(n))


def manifest(pdk: harness_pdk.Pdk) -> dict:
    return {"pdk_commit": pdk.version,
            "sha256": {n: harness_pdk.sha256_file(p) for n, p in sources(pdk).items()}}


def stage(workdir: Path) -> None:
    """Copy the verified models, OSDI objects and DUT netlist next to the decks."""
    pdk = checked_pdk()
    for name, source in sources(pdk).items():
        (workdir / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, workdir / name)
    (workdir / INPUTS).write_text(json.dumps(manifest(pdk), indent=1) + "\n")
    verify_staged(workdir)


def verify_staged(workdir: Path) -> dict:
    """The run's input manifest, refused unless the staged files, the manifest
    and the pinned install with today's netlist all still agree."""
    if not (workdir / INPUTS).is_file():
        sys.exit(f"{workdir}: no {INPUTS}, so the staged inputs cannot be verified")
    recorded = json.loads((workdir / INPUTS).read_text())
    if recorded != manifest(checked_pdk()):
        sys.exit(f"{workdir}: the PDK or netlist differs from what this run staged")
    bad = input_mismatches(workdir, recorded["sha256"])
    if bad:
        sys.exit(f"{workdir}: staged inputs changed: {', '.join(bad)}")
    return recorded


def compose(p: Point, *, dut: str = "dut.spice") -> str:
    s = SOLVER[p.solver]
    osdi = "\n".join(f"  pre_osdi {name}.osdi" for name in OSDI)
    held = ""
    if p.hold:
        # Bias part of the supply split: tail gate-source voltages held at
        # their 1.2 V values while VDD moves. Enabled from t=0 with EN.
        nb, vsg = p.hold
        held = (f"Vhnb xdut.nb 0 PWL(0 0 {p.t_en_ns}n 0 {p.t_en_ns + 1}n {nb})\n"
                f"Vhpb vdd xdut.pb PWL(0 0 {p.t_en_ns}n 0 {p.t_en_ns + 1}n {vsg})\n")
    return f"""* rcosc core @ {p.id} -- generated by sim/rcosc-core/deck.py
.param vdd_val={p.vdd}
.lib models/cornerMOSlv.lib {p.mos}
.lib models/cornerRES.lib {p.res}
.lib models/cornerCAP.lib cap_typ
.param cap_k={p.cap_factor} cap_tc_ppm={p.cap_tc_ppm} temp_c={p.temp}
.param cap_scale='cap_k*(1+cap_tc_ppm*1e-6*(temp_c-25))'
.temp {p.temp}
.include {dut}

* Supply is up from t=0 with EN low; the operating point is the disabled state.
* No .ic and no UIC: nothing pre-seeds the oscillation.
Vdd vdd 0 {{vdd_val}}
Ven en 0 PWL(0 0 {p.t_en_ns}n 0 {p.t_en_ns + 1}n {{vdd_val}})
Xdut vdd 0 en out rcosc
{held}Cload out 0 20f

.options reltol={s["reltol"]} method=gear maxord=2
.control
set num_threads=1
set numdgt=10
set noaskquit
set wr_singlescale
set wr_vecnames
{osdi}
  save v(en) v(out) v(xdut.cap) v(xdut.drv) v(xdut.vh) v(xdut.vl) v(xdut.nb) v(xdut.pb) v(xdut.st) i(vdd)
  tran {s["tmax_ps"]}p {p.t_stop_ns}n 0 {s["tmax_ps"]}p
  wrdata wave.txt v(out) v(xdut.cap) v(xdut.drv) v(xdut.vh) v(xdut.vl) v(xdut.nb) v(xdut.pb) v(xdut.st) i(vdd)
.endc
.end
"""
