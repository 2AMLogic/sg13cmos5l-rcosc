# noise-bench: injected device noise on an sg13_lv ring

An ngspice transient has no device noise. This bench adds it as sampled
current sources, checks them against `.noise`, and reads the period jitter of
a 3-stage inverter ring. **The ring is not the oscillator, and nothing here
grades the jitter row of the spec.**

```sh
python3 sim/setup_env.py
cd sim && python3 -m harness.noisebench   # local, single ngspice units, minutes
```

Commit `plan.json` and the harness first; the run refuses otherwise, so a
record always names the commit that declared its tolerance. It writes a new
JSON and Markdown pair under `records/`. At least one mis-scaled control is
required. Each amplitude must be positive, finite, distinct from the others,
and different from the nominal amplitude of 1. Exit status is 0 only if the
density check passes and every declared control fails. In the JSON, unbounded
dB values use the strings `"+inf"` and `"-inf"`. Finite dB values are numbers.

Use `--work DIR` to retain sample files and waveforms. Each invocation prints
the path to its own scratch directory under `DIR`. By default the bench uses
a temporary directory and removes it on exit.

## Method

- **Density**: `.noise` of each device alone, drain current sensed, at
  |Vgs| = |Vds| = 0.6 V.
- **Source**: one independent Gaussian sequence per MOSFET, shaped to that
  density in the frequency domain from a recorded seed (`harness/noise.py`,
  standard library), read by ngspice's `filesource` as a drain-source current.
  `trnoise` is not used.
- **Check**: the sources drive one inverter held at the same bias. The
  periodogram of the transient output is compared band by band with `.noise`
  of that circuit. A band passes only if its whole statistical interval is
  inside the tolerance, fails only if wholly outside, else is `unresolved`.
- **Ring**: noise off (the solver floor) and on, at the step and half of it,
  one replay and two more seeds.

`plan.json` holds every number. What the noise model leaves out, and the cost
of a spec-sized window, are listed in each record.

## Reading the ring number

This section is about the stationary ring bench; the bias-following sources
below replace it for the oscillator.

The sources hold one bias, the switching midpoint. That is **not** an upper
bound: a device's noise amplitude at other points of the cycle is up to about
18 dB above the injected one, and far below it when the device is off (table in
each record). The ring's picosecond figure shows that the bench resolves
injected noise above the solver floor. It is not a jitter estimate. Before the
oscillator is measured, the bias dependence has to be modelled or bounded.

## Bias-following sources (`harness/biasbench.py`)

The bench above holds each source at one bias. This one follows the operating
point, and is what the core jitter estimate uses. It does not replace the old
bench or its record.

```sh
python3 sim/setup_env.py
cd sim && python3 -m harness.biasbench --work /path/to/scratch   # local units + batch fleet
```

- **Source**: per MOSFET, `sqrt(sid(v)) * white + sqrt(sfl(v)) * flicker`
  between drain and source (`harness/biasnoise.py`). `sid` and `sfl` are the
  PSP model's operating-point white and 1/f drain noise, tabulated over
  (Vgs, Vds, Vsb) and read in the transient by `table3d`. The two parts are
  modulated separately, so the spectral shape changes with bias. 1/f
  modulation is quasi-static. Resistors get stationary 4kT/R noise.
- **Sequences**: white from `trrandom`, 1/f from seeded sample files through
  `filesource` (8 columns per file: ngspice 47 crashed on 61). `setseed` does
  not reproduce `trnoise`, so it is not used.
- **Checks**: fixed bias points against `.noise`, mis-scaled and
  held-at-0.6 V controls, the 0.6 V inverter check of the old bench, and a
  ramp whose jitter is derived from `.noise` alone.
- **Gate resistance**: `sid` excludes it, so each gate also gets a white
  4kT·Rg series voltage, Rg per geometry from `.noise`. At a fixed bias its
  drain current is what a device behind that source draws beyond a quiet twin.
  The known-answer ramp has no device, so its reference excludes this part.
  That subtraction is of powers, which assumes the two parts are uncorrelated.
  The table lookup reads Vgs at the outer gate node, without the injected noise.
  A missing or non-positive contribution stops the run.
- **Why PMOS Rg is so much smaller**: the model cards used (`rfmode=0`) set
  neither `rshg` nor `rgo`, only `rint`, a contact term that falls as 1/(W·L):
  1.3025e-11 Ω·m² (NMOS), 1e-12 Ω·m² (PMOS). A local `.noise` probe at
  `mos_tt`, 27 °C, W = 1/2/4 µm and L = 0.13/0.26/1 µm gave exactly
  `rint/(W·L)` for NMOS (100.19 Ω at 1/0.13). PMOS scales as 1/W but is 0.646,
  0.756 and 0.914 times `rint/(W·L)` at those lengths (2.48 Ω at 2/0.13). That
  length factor is not explained here.
- **Not modelled**: induced gate noise as a separate gate-drain correlated
  source, and gate and junction noise.
- **Resolution**: a 1000× copy of the nominal current shows what the solver
  resolves, band by band; there is no assumed floor.
- **Table range**: the core run saves the extremes of Vgs, Vds and Vsb over
  all devices and fails if they leave the tables, which `table3d` would clamp.

`bias_plan.json` holds every number; commit it before a run.

If the session ends while the `--checks-only` job is still on the fleet, rerun
the same command with `--attach JOB_ID` to collect it. The collected report is
accepted only if its deck, input, model and output hashes match.

## Records

- [20261230-020500-superseding-dbe951f](records/20261230-020500-superseding-dbe951f.md):
  the 47 ps estimate and the `below_floor` grades of the record below are
  superseded; there is no replacement result yet.
- [20261230-004951-dbe951f](records/20261230-004951-dbe951f.md)
  (bias-following sources): fixed points and the known-answer ramp pass, their
  controls fail; nominal core period jitter 47 ps RMS (95 % 44 to 50 ps, 512
  periods, exploratory). The half-step and replay core runs were not run.
- [20261228-212934-09daacd](records/20261228-212934-09daacd.md): density check
  passes, both controls fail; the spec-sized window does not fit one batch job
  (1.07 × the ceiling for this 6-device ring).
