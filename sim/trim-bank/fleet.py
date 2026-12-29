"""Send trim-bank decks to the batch fleet as one ``klt sim`` deck list."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

import bank

#: Capacity refusals are retried this many times, each with its own 600 s wait.
ATTEMPTS = 8


def identity(work: Path, job: bank.Job) -> dict:
    """What a log of ``job`` was produced from: the deck text and every staged
    model, OSDI object and netlist it reads."""
    staged = json.loads((work / bank.core.INPUTS).read_text())["sha256"]
    names = [n for n in staged if n == job.dut or not n.startswith("dut")]
    return {"deck_sha256": hashlib.sha256(bank.compose(job).encode()).hexdigest(),
            "inputs_sha256": {n: bank.harness_pdk.sha256_file(work / n) for n in sorted(names)}}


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
                                                        "max_units_per_job": 16}}
    # one per submission: the deck files are shared and rewritten by later ones
    (work / f"{stage}-identity.json").write_text(
        json.dumps({j.id: identity(work, j) for j in jobs}, indent=1) + "\n")
    path = work / f"{stage}-request.json"
    path.write_text(json.dumps(request, indent=1) + "\n")
    # --resume collects shards that already finished and submits only the rest
    command = ["klt", "sim", str(path), "--backend", "batch", "--resume",
               "--wait-for-capacity", "600", "-o", str(work / stage), "--format", "json"]
    for attempt in range(1, ATTEMPTS + 1):
        proc = subprocess.run(command, capture_output=True, text=True)
        sys.stderr.write(f"{stage} attempt {attempt}: {proc.stderr[-1500:]}\n")
        (work / f"{stage}-report.json").write_text(proc.stdout)
        try:
            status = json.loads(proc.stdout).get("status")
        except json.JSONDecodeError:
            status = None
        if status == "pass":
            break
        if "batch_no_capacity" not in proc.stdout + proc.stderr \
                and "batch_concurrency_cap" not in proc.stdout + proc.stderr:
            break
        time.sleep(30)
    if status != "pass":
        sys.exit(f"{stage}: klt sim status {status}: {proc.stdout[:3000]}")
    results = {}
    for job in jobs:
        stdout = (work / stage / job.id / "stdout.bin").read_text()
        results[job.id] = bank.parse(stdout)
        missing = set(job.codes) - set(results[job.id])
        if missing:
            sys.exit(f"{stage}/{job.id}: no output for codes {sorted(missing)}")
    return results
