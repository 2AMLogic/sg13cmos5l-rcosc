#!/usr/bin/env python3
"""One local point, one code, for debugging: trim_probe.py <mos> <rc> <code> [temp] [vdd]"""
import subprocess, sys, tempfile, time
from pathlib import Path

import bank
from harness import runner


def main(args):
    base = bank.ROOT / ".cache" / "probe"
    base.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(dir=base))
    bank.stage(work)
    job = bank.Job("probe", (int(args[2]),), mos=args[0], rc=args[1],
                   temp=float(args[3]) if len(args) > 3 else 25.0,
                   vdd=float(args[4]) if len(args) > 4 else 1.2)
    (work / "deck.spice").write_text(bank.compose(job))
    t0 = time.time()
    exe = runner.ngspice_executable()
    if not exe:
        sys.exit("no ngspice: run python3 sim/setup_env.py")
    r = subprocess.run([exe, "-b", "deck.spice"], cwd=work, capture_output=True, text=True)
    edges = bank.parse(r.stdout)
    if not edges:
        sys.exit(f"{r.stdout[-3000:]}{r.stderr[-3000:]}\nfailed in {work}")
    print(bank.grade(edges[job.codes[0]], job), f"{time.time() - t0:.0f}s", work)


if __name__ == "__main__":
    main(sys.argv[1:])
