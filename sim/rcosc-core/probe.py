"""One local operating point, for debugging only: python3 probe.py mos_tt 27 1.2"""
import json, subprocess, sys, time
from pathlib import Path
import deck, analyze

work = deck.ROOT / ".cache" / "probe" / "_".join(sys.argv[1:])
work.mkdir(parents=True, exist_ok=True)
deck.stage(work)
args = sys.argv[1:]
p = deck.Point(mos=args[0], temp=float(args[1]), vdd=float(args[2]),
               solver=args[3] if len(args) > 3 else "base")
(work / "deck.spice").write_text(deck.compose(p))
t0 = time.time()
r = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=work, capture_output=True, text=True)
if not (work / "wave.txt").exists():
    sys.exit(r.stdout[-3000:] + r.stderr[-3000:])
print(json.dumps(analyze.analyze(work / "wave.txt", p.vdd, p.t_en_ns), indent=1), time.time() - t0)
