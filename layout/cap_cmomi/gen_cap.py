"""Instantiate the PDK's cap_cmomi PCell and write it to GDS.

    PDK_ROOT=<store> klayout -zz -r layout/cap_cmomi/gen_cap.py -rd out=<gds>

Uses the standalone klayout binary and the PDK's own PCell library; nothing
about the geometry is drawn here.
"""

import os
import sys

import pya

tech = os.path.join(os.environ["PDK_ROOT"], "ihp-sg13cmos5l", "libs.tech", "klayout")
for sub in ("python", "python/pycell4klayout-api/source/python"):
    sys.path.insert(0, os.path.join(tech, sub))
import sg13cmos5l_pycell_lib  # noqa: E402,F401  (registers the library)

# cni only runs Tcl GUI callbacks when tkinter is loaded, and fails headless
# (no callback path). This cell has none, so keep them off.
sys.modules.pop("tkinter", None)

PARAMS = {"w": "30u", "l": "30u", "mmin": 1, "mmax": 4, "feed": "double"}
layout = pya.Layout()
layout.dbu = 0.001
# the PDK libraries are bound to their technology; without this the lookup fails
layout.technology_name = "sg13cmos5l"
cell = layout.create_cell("cap_cmomi", "SG13_dev", PARAMS)
if cell is None:  # klayout -r swallows SystemExit messages, so print
    print("error: cap_cmomi PCell not found in library SG13_dev", flush=True)
    sys.exit(1)
top = layout.create_cell("cap_cmomi_30x30")
top.insert(pya.CellInstArray(cell.cell_index(), pya.Trans()))
top.flatten(-1, True)
if top.bbox().empty():
    print("error: the PCell drew nothing", flush=True)
    sys.exit(1)
options = pya.SaveLayoutOptions()
options.write_context_info = False
options.add_cell(top.cell_index())
layout.write(out, options)  # noqa: F821  (-rd out=...)
