"""Send trim-bank decks to the batch fleet as one ``klt sim`` deck list."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import bank


def submit(work: Path, stage: str, jobs: list[bank.Job]) -> dict[str, dict]:
    """Run ``jobs``; return {job id: {code: edge data}}. ``work`` must be staged."""
    decks = []
    for job in jobs:
        (work / f"{job.id}.spice").write_text(bank.compose(job))
        decks.append({"id": job.id, "deck": f"{job.id}.spice",
                      "inputs": [job.dut] + [f"{n}.osdi" for n in bank.core.OSDI],
                      "outputs": [], "timeout_s": 3000})
    request = {"backend": "batch", "models": {"pdk": "ihp-sg13cmos5l"}, "decks": decks,
               "options": {"max_workers": 16}, "batch": {"job_timeout_s": 3600,
                                                        "max_units_per_job": 32}}
    path = work / f"{stage}-request.json"
    path.write_text(json.dumps(request, indent=1) + "\n")
    proc = subprocess.run(
        ["klt", "sim", str(path), "--backend", "batch", "--wait-for-capacity", "600",
         "-o", str(work / stage), "--format", "json"],
        capture_output=True, text=True)
    sys.stderr.write(proc.stderr[-4000:])
    (work / f"{stage}-report.json").write_text(proc.stdout)
    report = json.loads(proc.stdout)
    if report.get("status") != "pass":
        sys.exit(f"{stage}: klt sim status {report.get('status')}: {proc.stdout[:3000]}")
    results = {}
    for job in jobs:
        stdout = (work / stage / job.id / "stdout.bin").read_text()
        results[job.id] = bank.parse(stdout)
        missing = set(job.codes) - set(results[job.id])
        if missing:
            sys.exit(f"{stage}/{job.id}: no output for codes {sorted(missing)}")
    return results
