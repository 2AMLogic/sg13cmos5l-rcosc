#!/usr/bin/env python3
"""Set up the pinned simulation environment inside this checkout.

    python3 sim/setup_env.py

Reads sim/pdk.json and, re-running cheaply when already done:

1. checks out ``ihp-sg13cmos5l`` and ``ihp-sg13g2`` (model files only) from the
   one pinned IHP-Open-PDK commit into ``pdks/ihp-open-pdk/`` -- the CMOS5L
   tree is largely symlinks into the SG13G2 one, so they must match;
2. uses ``ngspice`` from PATH if it is new enough for OSDI 0.4 and was built
   with OSDI support, else builds the
   pinned release into ``.cache/ngspice/`` (needs gcc, make, bison, flex);
3. downloads the pinned OpenVAF-Reloaded into ``.cache/openvaf-r/`` (the
   published binary is linux-x86_64, the only platform this script supports);
4. compiles all OSDI models from the pinned tree, records their hashes in
   ``BUILD.json`` beside them, and checks that ngspice registers each device.

Nothing outside the checkout is written. Every download is pinned: the PDK by
git commit, the tarballs by sha256.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "sim"))

from harness.pdk import (  # noqa: E402
    OSDI_MANIFEST,
    PdkConfigError,
    pre_osdi_command,
    read_osdi_manifest,
    sha256_file,
    tree_revision,
)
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


def refuse_local_edits(root: Path) -> None:
    """Stop before touching a checkout whose tracked files were modified."""
    has_head = subprocess.run(["git", "-C", str(root), "rev-parse", "-q", "--verify", "HEAD"],
                              capture_output=True, check=False).returncode == 0
    if not has_head:
        return
    changed = run("git", "-C", str(root), "status", "--porcelain", "--untracked-files=no")
    if changed.strip():
        raise SetupError(
            f"local changes in {root}; nothing was modified:\n{changed}"
            f"For a clean pinned install, move {root} aside (or delete it, losing the "
            "changes) and run this again.")


def setup_pdk(config: dict) -> Path:
    commit = config["pinned_commit"]
    root = ROOT / config["search_roots"][0]
    trees = [config["default_variant"], config["sibling"]]
    if not (root / ".git").is_dir():
        root.mkdir(parents=True, exist_ok=True)
        run("git", "init", "-q", str(root))
        run("git", "-C", str(root), "remote", "add", "origin", config["setup"]["repository"])
    wanted = [f"{tree}/{sub}" for tree in trees for sub in config["setup"]["sparse_paths"]]
    if (any(tree_revision(root / tree) != commit for tree in trees)
            or not all((root / path).is_dir() for path in wanted)):
        refuse_local_edits(root)
        print(f"setup: fetching IHP-Open-PDK {commit}")
        run("git", "-C", str(root), "sparse-checkout", "set", *wanted)
        run("git", "-C", str(root), "fetch", "-q", "--depth", "1", "--filter=blob:none",
            "origin", commit)
        run("git", "-C", str(root), "checkout", "-q", commit)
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


def control_output(ngspice: str, *commands: str) -> str:
    """What ``ngspice -b`` prints for a control block running ``commands``."""
    with tempfile.TemporaryDirectory() as scratch:
        deck = Path(scratch) / "probe.spice"
        body = "".join(f"{command}\n" for command in (*commands, "quit"))
        deck.write_text(f"* probe\n.control\n{body}.endc\n.end\n")
        return run(ngspice, "-n", "-b", str(deck))


def has_osdi(ngspice: str) -> bool:
    """Whether this build has the OSDI loader (``--disable-osdi`` removes it)."""
    out = control_output(ngspice, "pre_osdi no-such-file.osdi")
    return "no such command" not in out.lower()


def setup_ngspice(pin: dict) -> str:
    def major(exe: str | None) -> int:
        return (parse_ngspice_major(run(exe, "--version")) or 0) if exe else 0

    def usable(exe: str | None) -> bool:
        return major(exe) >= pin["floor_major"] and has_osdi(exe)

    if not usable(ngspice_executable()):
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
    if not usable(exe):
        raise SetupError(f"ngspice >= {pin['floor_major']} with OSDI support not available")
    print(f"setup: ngspice {major(exe)} ({exe})")
    return exe


def setup_openvaf(pin: dict) -> str:
    home = CACHE / "openvaf-r"
    found = sorted(home.rglob("openvaf-r"))
    stamp = home / "version"
    if found and stamp.is_file() and stamp.read_text() == pin["version"]:
        return str(found[0])
    if (platform.system(), platform.machine()) != ("Linux", "x86_64"):
        # the banner does not name the release, so a PATH binary cannot be checked
        raise SetupError("the pinned OpenVAF binary is linux-x86_64 only; "
                         "this setup does not support other platforms")
    print(f"setup: fetching openvaf-r {pin['version']}")
    tarball = fetch_verified(pin["url"], pin["sha256"], CACHE / "openvaf-r.tar.gz")
    extract(tarball, home)
    found = sorted(home.rglob("openvaf-r"))
    if not found:
        raise SetupError("the OpenVAF tarball holds no openvaf-r executable")
    found[0].chmod(0o755)
    stamp.write_text(pin["version"])
    return str(found[0])


def check_registers(ngspice: str, path: Path, device: str) -> None:
    """Require ``devhelp`` to list ``device`` once ``path`` is loaded."""
    out = control_output(ngspice, pre_osdi_command(path), "devhelp")
    listed = rf"^{re.escape(device)}\s*:.*loaded with OSDI"
    if not re.search(listed, out, re.MULTILINE):
        raise SetupError(f"ngspice did not register {device} from {path.name}:\n{out[-4000:]}")


def setup_osdi(config: dict, variant: Path, openvaf: str, ngspice: str) -> None:
    osdi = variant / config["osdi_dir"]
    models = [osdi / f"{name}.osdi" for name in config["osdi_models"]]
    manifest = osdi / OSDI_MANIFEST
    wanted = {"pdk_commit": config["pinned_commit"],
              "openvaf": config["setup"]["openvaf"]["version"]}
    built = read_osdi_manifest(manifest)
    current = built is not None and all(built.get(k) == v for k, v in wanted.items()) and all(
        p.is_file() and built["sha256"].get(p.name) == sha256_file(p) for p in models)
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
    for name, path in zip(config["osdi_models"], models, strict=True):
        check_registers(ngspice, path, config["osdi_devices"][name])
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
    except (SetupError, PdkConfigError, OSError, tarfile.TarError) as exc:
        print(f"setup: error: {exc}", file=sys.stderr)
        return 1
    print("setup: done")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
