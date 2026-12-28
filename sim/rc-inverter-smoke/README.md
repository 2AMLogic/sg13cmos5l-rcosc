# rc-inverter-smoke

A 1.2 V step charges a `cap_cmomi` MoM capacitor through an `rppd` resistor; an
`sg13_lv` inverter switches as the node crosses its threshold. One point: `tt`
(`mos_tt`, `res_typ`, `cap_typ`), 27 C, 1.2 V.

It shows that the pinned toolchain works. It is not evidence about the
oscillator or a spec row, its limits are sanity bounds, and `cap_typ` says
nothing about capacitor spread.

Records are in `records/` (append-only), with logs and decks in `corners/`.

## Control that must fail

A section name that does not exist, in any of the three model libraries, must
stop the point. `sim/tests/test_smoke.py::test_control_wrong_section_name_fails`
checks this; ngspice 47 exits 1 with
`ERROR, library file .../cornerMOSlv.lib, section definition mos_no_such_section not found`.
