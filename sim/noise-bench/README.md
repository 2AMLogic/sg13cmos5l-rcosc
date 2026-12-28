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

The sources hold one bias, the switching midpoint. That is **not** an upper
bound: a device's noise amplitude at other points of the cycle is up to about
18 dB above the injected one, and far below it when the device is off (table in
each record). The ring's picosecond figure shows that the bench resolves
injected noise above the solver floor. It is not a jitter estimate. Before the
oscillator is measured, the bias dependence has to be modelled or bounded.

## Records

- [20261228-212934-09daacd](records/20261228-212934-09daacd.md): density check
  passes, both controls fail; the spec-sized window does not fit one batch job
  (1.07 × the ceiling for this 6-device ring).
