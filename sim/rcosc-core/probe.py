"""One local operating point, for debugging only: python3 probe.py mos_tt 27 1.2"""
import json, subprocess, sys, tempfile, time

import deck, analyze, campaign


def main(args: list[str]) -> None:
    base = deck.ROOT / ".cache" / "probe"
    base.mkdir(parents=True, exist_ok=True)
    # a new directory every time, so a waveform found there is from this run
    work = deck.Path(tempfile.mkdtemp(prefix="_".join(args) + "-", dir=base))
    deck.stage(work)
    p = deck.Point(mos=args[0], temp=float(args[1]), vdd=float(args[2]),
                   solver=args[3] if len(args) > 3 else "base")
    (work / "deck.spice").write_text(deck.compose(p))
    t0 = time.time()
    r = subprocess.run(["ngspice", "-b", "deck.spice"], cwd=work, capture_output=True, text=True)
    if r.returncode != 0 or not (work / "wave.txt").exists():
        sys.exit(f"{r.stdout[-3000:]}{r.stderr[-3000:]}\nsimulation failed (ngspice exit {r.returncode}) in {work}")
    result = analyze.analyze(work / "wave.txt", p.vdd, p.t_en_ns, p.t_stop_ns,
                             campaign.gen_rcosc.SIZING["divide"])
    print(json.dumps(result, indent=1), time.time() - t0)


if __name__ == "__main__":
    main(sys.argv[1:])
