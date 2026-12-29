# sim

Testbenches and PVT corner results (ngspice). `harness/` is the shared
sim-harness core (see [harness/README.md](harness/README.md)), wired here to IHP
SG13CMOS5L.

## Set up

One command, from the repo root:

```
python3 sim/setup_env.py
```

It puts everything inside this checkout (`pdks/`, `.cache/`, both git-ignored):

| What | Pin ([pdk.json](pdk.json)) |
|---|---|
| `ihp-sg13cmos5l` and `ihp-sg13g2`, model files only | IHP-Open-PDK commit `f7bca326` (both trees) |
| ngspice | the one on `PATH` if 44 or later with OSDI support, else 47 built from a sha256-pinned tarball |
| OpenVAF-Reloaded | `osdi_0.4-153-g2e066436`, sha256-pinned |
| `psp103`, `psp103_nqs`, `r3_cmc`, `mosvar`, `cap_cmomi`, `cap_cmomf` OSDI | compiled from the pinned tree; hashes recorded in `osdi/BUILD.json` |

Needs linux-x86_64, Python 3.10+, git and network access; building ngspice also
needs gcc, make, bison and flex. Other platforms are not supported: the pinned
OpenVAF binary is linux-x86_64 only, and its version banner does not identify
the release, so a locally installed compiler cannot be checked against the pin.

Setup stops without touching the PDK checkout if its tracked files were edited.
Install paths may contain single spaces, but not quotes, `$`, braces or repeated
whitespace.

The harness then finds the PDK by itself. `PDK_ROOT` and `SG13CMOS5L_PDK_PATH`
override it, and a run refuses (exit 3) a PDK whose two trees are not both at
the pinned commit, or OSDI models with no matching `BUILD.json`. A shared PDK
store that has `ihp-sg13g2` at release 0.3.0 is refused for that reason.

## Run

```
cd sim
python3 -m harness.cli run rc-inverter-smoke --subset-reason "toolchain smoke point"
```

Tests (from the repo root; the simulation ones skip, with the reason, when the
pinned PDK is absent):

```
python3 -m unittest discover -s sim/tests -v
```

## Experiments

- [rc-inverter-smoke](rc-inverter-smoke/README.md): toolchain bring-up, one point.
- [rcosc-core](rcosc-core/README.md): timing core and comparators (comparator
  share, supply split, startup, resistor choice).
- [trim-bank](trim-bank/README.md): full trim-code sweeps, coverage at the joint
  R·C extremes, switch resistance.
- [noise-bench](noise-bench/README.md): injected device noise checked against
  `.noise`, on a 3-stage ring. Grades no spec row.
- `rc-cap-scale-control`: control that the capacitor scale factor sets the period.
- `rc-cap-section-control`: control that the PDK `cap_*` sections do not.
- `cap-compare`: what the models return for the candidate capacitors.

## Capacitor spread

The PDK's `cap_typ`, `cap_bcs` and `cap_wcs` sections load the same nominal MoM
models, so no `cap_*` section says anything about capacitor spread. The harness
applies an **assumed** scale factor instead (see
[the decision record](../spec/decision-records/0001-timing-capacitor.md)):

- put `m={cap_scale}` on every timing capacitor in the netlist fragment (a
  scaled corner is refused on a fragment that never uses it);
- corners `<mos>_cap_lo` / `<mos>_cap_hi` are 0.75 / 1.25 times nominal, and
  `--corners mos_cap` crosses them with the five MOS corners;
- every record lists each corner's factor and its source.

Resistor corners are not yet defined in the harness, and no temperature term is
applied to the capacitor. The accuracy benches need both.
