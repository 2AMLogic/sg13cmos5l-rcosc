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
point. One nominal estimate of the core is recorded:
47.42 ps RMS period jitter of `CLK_OUT` (95 % interval 40.77 to 53.25 ps over
8 seeds, 256 periods; `mos_tt`, `res_typ`, 27 °C, 1.2 V, 20 fF load), in record
[20270102-022454-6884b4d](records/20270102-022454-6884b4d.md). This
exploratory estimate grades no spec row. The measured window averaged 2.005 µs
per seed. The record lists what that window leaves out.

It is of the core as designed, with the `cap_cmomi` timing capacitor of issue
#19 at `cap_typ` and `cap_scale` = 1. The earlier figure, 48.43 ps (42.33 to
53.84 ps), is historical. Record
[20261230-093529-ff273ab](records/20261230-093529-ff273ab.md) measured the
core with an ideal 400 fF capacitor there: another netlist, with a mean period
of 62.192 ns against 62.646 ns now. An estimate belongs to the netlist it was
run on, so the changed core needed its own run. The two intervals overlap, so
these runs do not resolve a change in jitter. That record's
[window clarification](records/20261230-093529-ff273ab-window.md) makes the
comparison with 2048 periods.
The bench gives that capacitor no noise source. Its compact model has no noise
term, and its series resistance (0.57 Ω from the model's formula) is small
against the 75 kΩ timing resistor, which shares the timing node's noise with
it in that ratio. The core deck loads the `cap_typ` section and sets the
capacitor multiplier to 1.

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
- **Why PMOS Rg is smaller**. The pinned cards (`rfmode=0`) use the contact
  term `rint/(W_f L_f)` with `rint` equal to 1.3025e-11 Ω·m² for NMOS and
  1e-12 Ω·m² for PMOS. For the single-finger validation devices, the finger
  width equals the drawn width. NMOS also uses the drawn length. For PMOS,
  PSP adds `lvaro × (1 + lvarl × 1 µm/L)` to the drawn length. At L = 0.13 µm,
  this gives 0.20131 µm, reducing Rg by a factor of 0.64577. The resulting
  100.19 Ω (NMOS, 1 µm wide) and 2.48 Ω (PMOS, 2 µm wide) agree with the
  `.noise` extraction at `mos_tt`, 27 °C.
  [Model cards](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/f7bca32694fe3d58be0cc7d9df4b9f5db7161a14/ihp-sg13g2/libs.tech/ngspice/models/sg13g2_moslv_parm.lib#L344-L350)
  · [Finger geometry](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/f7bca32694fe3d58be0cc7d9df4b9f5db7161a14/ihp-sg13g2/libs.tech/verilog-a/psp103/PSP103_scaling.include#L27-L48)
  · [Gate resistance](https://github.com/IHP-GmbH/IHP-Open-PDK/blob/f7bca32694fe3d58be0cc7d9df4b9f5db7161a14/ihp-sg13g2/libs.tech/verilog-a/psp103/PSP103_scaling.include#L601-L605)
- **Not modelled**: induced gate noise as a separate gate-drain correlated
  source, and gate and junction noise.
- **Resolution**: a 1000× copy of the nominal current shows what the solver
  resolves, band by band; there is no assumed floor.
- **Table range**: the core run saves the extremes of Vgs, Vds and Vsb over
  all devices and fails if they leave the tables, which `table3d` would clamp.
  Each extreme is a tree of 4-input sources (`EXCURSION_FAN_IN`). A single
  source over all 61 devices gives the same trace and cost about a quarter of
  a core unit's run time on the fleet (see "Run time").

`bias_plan.json` holds every number; commit it before a run.

When a run replaces the core estimate of an earlier full record, name that
record and say why. The new record then cites the earlier estimate, its netlist
hash and the reason under "Supersedes". If any check or control does not grade
as required, the command returns 1 and the record supersedes nothing: it keeps
the run's figures as diagnostics. The earlier record is not edited.

```sh
python3 -m harness.biasbench --work /path/to/scratch \
  --supersedes RECORD --because "One sentence for the record."
```

Pass the same two options to `--collect-only`, which is the step that writes
the record.

**Run time.** The fleet's SG13CMOS5L image runs under the default profile,
which ends a job at 3600 s, and klt refuses the longer `simlong` profile for
this PDK. The plan allows 3300 s per unit and 3500 s per job. Run
20270102-022454-6884b4d fits: the eight nominal units took 2438 to 2617 s on an
m6i instance, and on a c7i the half-step unit took 2489 s and the replay
2118 s. The run before it did not fit
([record](records/20270101-234635-b5b2a98-core-time.md)): there the replay
took 2815 s on a c7i, the half-step unit was killed at 3300 s, and six of
eight seeds were killed on a c6i. The only change to the decks between the two
is how the bias extremes are formed (see "Table range"). The plan, the solver
options and the window are the same, and seeds 7201 and 7206, the two that
finished in the earlier run, give the same figures in both. The
[run-time note](records/20270102-022454-6884b4d-run-time.md) has the fleet
checks, the unit times and the probe behind the change.

The margin is small. Scaled by the ratio between the two instance types in
this run, the half-step unit would take about 3000 s on the slower one. The
estimator uses the first 32 complete periods after settling in each nominal
run and 16 in each half-step run. The earlier 5 µs transients exceeded the job
limit.

### Collecting a fleet run in a later session

From `sim/`, launch the four jobs and collect them in a later session with
the same source revision and pinned models:

```sh
python3 -m harness.biasbench --work /path/to/scratch --submit-only
python3 -m harness.biasbench --work /path/to/scratch --collect-only
```

Each launch writes a small receipt under `--work` as soon as the fleet returns
the ID. Keep `checks-job.json`, `others-job.json`, `seeds-job.json` and
`extra-job.json`. To collect on another host, copy them into its scratch
directory. Collection regenerates the decks and inputs, checks the receipt,
and verifies the job ID and deck, input, model and waveform hashes before
grading. A missing or mismatched receipt fails collection unless a verified
result is already present.

If only the launch log survives, use its four IDs on the new host.
Here the shell variables hold the IDs printed for each group.

```sh
python3 -m harness.biasbench --work /path/to/scratch \
  --attach "checks=$checks" --attach "others=$others" \
  --attach "seeds=$seeds" --attach "extra=$extra"
```

The default command also saves receipts. If it stops partway through launch,
rerun it with the same scratch directory: it reuses matching jobs, including
one whose ID reached only the launch log, and launches the missing ones. If a
launch was stopped before any ID was recorded, the job may be running: the run
refuses to launch it again and names the `*-pending.json` file to delete once
you have checked. A collection that fails leaves an earlier verified result in
place. A result reused for a request other than the one it was collected under
(or saved before results recorded the request) gets no new receipt. To replace
an expired or failed job, move its receipt aside and rerun. For a fixed-bias check, pass `--checks-only RECORD` to both commands.
An older fixed-bias job can be collected by ID with `--checks-only RECORD
--attach JOB_ID`.

## Records

- [20270102-022454-6884b4d](records/20270102-022454-6884b4d.md): the full
  bias-following run on the core with the `cap_cmomi` timing capacitor (issue
  #52). All 16 fixed-bias points, the inverter check and the ramp pass and
  their controls fail where required. Nominal core period jitter 47.42 ps RMS
  (95 % interval 40.77 to 53.25 ps; exploratory, R11 not graded). It
  supersedes the core estimate of 20261230-093529-ff273ab.
  Noise off gave 0.013 ps over 32 periods and 0.031 ps over 16 periods at half
  step. Noise on at half step and half sample spacing gave 36.75 ps over 16
  periods. The replay of seed 7201 reproduced its 36.62 ps.
  Over all twelve core units, after settling, the bias stayed inside the
  tables: Vgs −0.061 to 1.261 V (table −0.2 to 1.35), Vds 0 to 1.409 V
  (0 to 1.6), Vsb −0.209 to 1.064 V (−0.4 to 1.3).
  The [run-time note](records/20270102-022454-6884b4d-run-time.md) covers the
  fleet profile, the unit times and the change that made the run fit.
- [20270101-234635-b5b2a98-core-time](records/20270101-234635-b5b2a98-core-time.md):
  the first run for issue #52 on the core with the `cap_cmomi` timing
  capacitor. **No estimate.** Six of eight seed units and the half-step unit
  were killed at the 3300 s unit limit. The record gives the unit run times
  and what the completed units show. It supersedes nothing. The run above
  completed the measurement.
- [20261230-093529-ff273ab](records/20261230-093529-ff273ab.md): the full
  bias-following run, on the core with the ideal 400 fF timing capacitor. All 16 fixed-bias points, the inverter check and the
  ramp pass and their controls fail where required; nominal core period jitter
  48.43 ps RMS (exploratory). **Historical:** that netlist is no longer the
  design, and the run above supersedes this estimate. The [window clarification](records/20261230-093529-ff273ab-window.md)
  corrects this record's interpretation of low-frequency noise.
  Over the noise-on and noise-off runs, after settling, the bias stayed inside
  the tables: Vgs −0.062 to 1.263 V (table −0.2 to 1.35), Vds 0 to 1.409 V
  (0 to 1.6), Vsb −0.209 to 1.064 V (−0.4 to 1.3).
- [20261230-074021-1c0d94d](records/20261230-074021-1c0d94d.md): the fixed-bias
  check alone, collected from job `klt-sim-b903e488a374` in a later session
  than the one that submitted it. 16 of 16 points pass. The full run above
  grades the same job; its "core has not been re-run" note is out of date.
- [20261230-065302-6037547](records/20261230-065302-6037547.md) covers the
  NMOS-off 0.1–1 and 1–5 GHz bands and the 1,000-cycle known-answer ramp.
  Both band intervals and the ramp interval pass. The amplitude and stationary
  controls fail. It covered one fixed-bias unit; the records above cover all 32.
- [20261230-053827-0a0777b](records/20261230-053827-0a0777b.md) covers the
  gate-resistance extraction for all 23 geometries.
- [20261230-020500-superseding-dbe951f](records/20261230-020500-superseding-dbe951f.md):
  withdraws the clamped core estimate and the `below_floor` grades.
- [20261230-004951-dbe951f](records/20261230-004951-dbe951f.md) **Superseded.**
  Table clamping invalidated the core estimate. The off-state density grades
  used an assumed solver floor. The inverter and ramp checks predate the
  gate-resistance source.
- [20261228-212934-09daacd](records/20261228-212934-09daacd.md): density check
  passes, both controls fail; the spec-sized window does not fit one batch job
  (1.07 × the ceiling for this 6-device ring).
