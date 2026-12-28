#!/usr/bin/env python3
"""Set up the pinned simulation environment inside this checkout.

    python3 sim/setup_env.py

Reads sim/pdk.json and, re-running cheaply when already done:

1. checks out ``ihp-sg13cmos5l`` and ``ihp-sg13g2`` (model files only) from the
   one pinned IHP-Open-PDK commit into ``pdks/ihp-open-pdk/`` -- the CMOS5L
   tree is largely symlinks into the SG13G2 one, so they must match;
2. uses ``ngspice`` from PATH if it is new enough for OSDI 0.4, else builds the
   pinned release into ``.cache/ngspice/`` (needs gcc, make, bison, flex);
3. downloads the pinned OpenVAF-Reloaded into ``.cache/openvaf-r/`` (the
   published binary is linux-x86_64; elsewhere put that version on PATH);
4. compiles all OSDI models from the pinned tree, records their hashes in
   ``BUILD.json`` beside them, and checks that ngspice loads each one.

Nothing outside the checkout is written. Every download is pinned: the PDK by
git commit, the tarballs by sha256.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))

from harness.pdk import OSDI_MANIFEST, sha256_file, tree_revision  # noqa: E402
from harness.runner import LOCAL_NGSPICE, ngspice_executable  # noqa: E402
from harness.toolchain import parse_ngspice_major  # noqa: E402

CACHE = ROOT / ".cache"


class SetupError(RuntimeError):
    pass


def run(*cmd: str, **kwargs) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False, **kwargs)
    if proc.returncode != 0:
        raise SetupError(f"{' '.join(cmd)} failed ({proc.returncode}):\n"
                         f"{proc.stdout[-4000:]}{proc.stderr[-4000:]}")
    return proc.stdout + proc.stderr


def fetch_verified(url: str, sha256: str, dest: Path) -> Path:
    """Download ``url`` to ``dest``; nothing unverified is ever left there."""
    if dest.is_file() and sha256_file(dest) == sha256:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        try:
            with urllib.request.urlopen(url, timeout=120) as response:
                while chunk := response.read(1 << 20):
                    digest.update(chunk)
                    tmp.write(chunk)
            if digest.hexdigest() != sha256:
                raise SetupError(f"checksum mismatch for {url}\n  expected {sha256}\n"
                                 f"  actual   {digest.hexdigest()}")
        except BaseException:
            os.unlink(tmp.name)
            raise
    os.replace(tmp.name, dest)
    return dest


def extract(tarball: Path, dest: Path) -> None:
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    with tarfile.open(tarball) as archive:
        if hasattr(tarfile, "data_filter"):
            archive.extractall(dest, filter="data")
        else:  # pragma: no cover - old Python; the tarball is sha256-pinned
            archive.extractall(dest)


def setup_pdk(config: dict) -> Path:
    commit = config["pinned_commit"]
    root = ROOT / config["search_roots"][0]
    trees = [config["default_variant"], config["sibling"]]
    if not (root / ".git").is_dir():
        root.mkdir(parents=True, exist_ok=True)
        run("git", "init", "-q", str(root))
        run("git", "-C", str(root), "remote", "add", "origin", config["setup"]["repository"])
    if any(tree_revision(root / tree) != commit for tree in trees):
        print(f"setup: fetching IHP-Open-PDK {commit}")
        sparse = [f"{tree}/{sub}" for tree in trees for sub in config["setup"]["sparse_paths"]]
        run("git", "-C", str(root), "sparse-checkout", "set", *sparse)
        run("git", "-C", str(root), "fetch", "-q", "--depth", "1", "--filter=blob:none",
            "origin", commit)
        run("git", "-C", str(root), "checkout", "-q", "--force", commit)
    for tree in trees:
        found = tree_revision(root / tree)
        if found != commit:
            raise SetupError(f"{root / tree} is at {found}, not the pinned {commit}")
    variant = root / config["default_variant"]
    dangling = [p for sub in config["setup"]["sparse_paths"]
                for p in (variant / sub).rglob("*") if p.is_symlink() and not p.exists()]
    if dangling:
        raise SetupError("dangling links in the PDK: " + ", ".join(map(str, dangling)))
    print(f"setup: PDK ok at {root.relative_to(ROOT)}")
    return variant


def setup_ngspice(pin: dict) -> str:
    def major(exe: str | None) -> int:
        return (parse_ngspice_major(run(exe, "--version")) or 0) if exe else 0

    if major(ngspice_executable()) < pin["floor_major"]:
        print(f"setup: building ngspice {pin['version']} (several minutes)")
        tarball = fetch_verified(pin["url"], pin["sha256"], CACHE / "ngspice.tar.gz")
        build = CACHE / "ngspice-build"
        extract(tarball, build)
        source = build / f"ngspice-{pin['version']}"
        prefix = LOCAL_NGSPICE.parent.parent
        run("./configure", f"--prefix={prefix}", "--with-x=no", "--with-readline=no",
            "--enable-xspice", "--enable-osdi", "--disable-debug", cwd=source)
        run("make", "-j2", cwd=source)
        run("make", "install", cwd=source)
    exe = ngspice_executable()
    if major(exe) < pin["floor_major"]:
        raise SetupError(f"ngspice >= {pin['floor_major']} not available")
    print(f"setup: ngspice {major(exe)} ({exe})")
    return exe


def setup_openvaf(pin: dict) -> str:
    home = CACHE / "openvaf-r"
    found = sorted(home.rglob("openvaf-r"))
    stamp = home / "version"
    if found and stamp.is_file() and stamp.read_text() == pin["version"]:
        return str(found[0])
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        exe = shutil.which("openvaf-r")
        if exe and pin["version"] in run(exe, "--version"):
            return exe
        raise SetupError(f"no pinned OpenVAF binary for this platform; put openvaf-r "
                         f"{pin['version']} on PATH")
    print(f"setup: fetching openvaf-r {pin['version']}")
    tarball = fetch_verified(pin["url"], pin["sha256"], CACHE / "openvaf-r.tar.gz")
    extract(tarball, home)
    found = sorted(home.rglob("openvaf-r"))
    if not found:
        raise SetupError("the OpenVAF tarball holds no openvaf-r executable")
    found[0].chmod(0o755)
    stamp.write_text(pin["version"])
    return str(found[0])


def setup_osdi(config: dict, variant: Path, openvaf: str, ngspice: str) -> None:
    osdi = variant / config["osdi_dir"]
    models = [osdi / f"{name}.osdi" for name in config["osdi_models"]]
    manifest = osdi / OSDI_MANIFEST
    wanted = {"pdk_commit": config["pinned_commit"],
              "openvaf": config["setup"]["openvaf"]["version"]}
    try:
        built = json.loads(manifest.read_text())
    except (OSError, ValueError):
        built = {}
    current = all(built.get(k) == v for k, v in wanted.items()) and all(
        p.is_file() and built.get("sha256", {}).get(p.name) == sha256_file(p) for p in models)
    if not current:
        print("setup: compiling OSDI models")
        manifest.unlink(missing_ok=True)
        for path in models:
            path.unlink(missing_ok=True)
        env = dict(os.environ, PATH=f"{Path(openvaf).parent}{os.pathsep}{os.environ['PATH']}")
        log = run("bash", "openvaf-compile-va.sh", env=env,
                  cwd=variant / "libs.tech" / "verilog-a")
        missing = [p.name for p in models if not p.is_file()]
        if missing:  # the PDK script does not stop on a failed compile
            raise SetupError(f"not compiled: {', '.join(missing)}\n{log[-4000:]}")
    for path in models:
        with tempfile.TemporaryDirectory() as scratch:
            deck = Path(scratch) / "load.spice"
            deck.write_text(f"* load check\n.control\npre_osdi {path}\ndevhelp\nquit\n.endc\n.end\n")
            out = run(ngspice, "-n", "-b", str(deck))
        lowered = out.lower()
        if any(s in lowered for s in ("only supports osdi", "couldn't be loaded",
                                      "undefined symbol", "error")):
            raise SetupError(f"ngspice cannot load {path.name}:\n{out[-4000:]}")
        print(f"setup: OSDI ok {path.name}")
    manifest.write_text(json.dumps(
        {**wanted, "sha256": {p.name: sha256_file(p) for p in models}}, indent=2) + "\n")


def main() -> int:
    config = json.loads((ROOT / "sim" / "pdk.json").read_text())
    try:
        variant = setup_pdk(config)
        ngspice = setup_ngspice(config["setup"]["ngspice"])
        openvaf = setup_openvaf(config["setup"]["openvaf"])
        setup_osdi(config, variant, openvaf, ngspice)
    except (SetupError, OSError, tarfile.TarError) as exc:
        print(f"setup: error: {exc}", file=sys.stderr)
        return 1
    print("setup: done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
