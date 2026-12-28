"""Generic PDK discovery.

GENERIC CORE. No PDK path is ever hardcoded into a netlist or a testbench;
everything resolves through this module so the harness runs unchanged on a
developer box, a CI runner, or a fresh agent container. Unlike a
single-PDK harness, this module does not know the PDK's name, model file
names, or variant scheme in advance — those live in ``sim/pdk.json``, a
config file the block author writes once when bootstrapping (see
"EXTENSION POINT" below).

Resolution order (first hit wins):

1. ``<PDK_NAME_UPPER>_PDK_PATH`` -- absolute path to the *variant* directory
   itself, e.g. ``GF180_PDK_PATH=~/.volare/gf180mcuD`` when
   ``sim/pdk.json``'s ``"name"`` is ``"gf180"``.
2. ``PDK_ROOT`` (+ ``PDK``, default from config) -- the conventional
   open_pdks / volare / ciel / OpenLane environment.
3. ``sim/pdk.local.json`` -- machine-local override, git-ignored.
4. ``sim/pdk.json`` -- committed defaults: name, variant, search roots, and
   the relative paths to the files that make a variant directory "valid".
5. Built-in search roots -- volare store, ciel store, common install
   prefixes.

EXTENSION POINT -- ``sim/pdk.json`` (block-authored, not part of this core):

    {
      "name": "gf180",                          // required; drives the
                                                  // <NAME>_PDK_PATH env var
      "default_variant": "gf180mcuD",            // required
      "model_libs": {"mos": "...", "res": "..."}, // required: one file per
                                                  // corners.FAMILIES entry,
                                                  // relative to the variant
                                                  // dir
      "sibling": "ihp-sg13g2",                    // optional: a tree next to
                                                  // the variant that must be
                                                  // at the same revision
      "osdi_dir": "libs.tech/ngspice/osdi",       // optional, with
      "osdi_models": ["psp103"],                  // osdi_models: loaded by
                                                  // ``pre_osdi``
      "design_include": "libs.tech/ngspice/design.ngspice", // optional --
                                                  // global switches/params
                                                  // included ahead of the
                                                  // model library, if the
                                                  // PDK ships one
      "search_roots": ["pdks/x"]                 // optional, prepended to
                                                  // the built-in roots;
                                                  // relative to the repo root
    }

A block with PDK-specific derived properties -- gf180-sar-adc's
``Pdk.mim_stack`` / ``Pdk.mim_subckt()``, which map a variant to the metal
pair its MIM capacitor model sits between -- adds them by subclassing
:class:`Pdk` or wrapping :func:`find_pdk`'s result, not by editing this
module. That is exactly the kind of block-specific derived data this core
has no way to know in advance.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

HARNESS_DIR = Path(__file__).resolve().parent
SIM_DIR = HARNESS_DIR.parent
REPO_ROOT = SIM_DIR.parent

CONFIG_FILENAME = "pdk.json"
LOCAL_CONFIG_FILENAME = "pdk.local.json"
#: Written by ``sim/setup_env.py`` beside the OSDI objects it compiles.
OSDI_MANIFEST = "BUILD.json"

# Search roots used when nothing else pins the PDK down. Each is a directory
# expected to *contain* variant directories.
BUILTIN_SEARCH_ROOTS: tuple[str, ...] = (
    "~/.volare",
    "~/.ciel",
    "/usr/share/pdk",
    "/usr/local/share/pdk",
    "~/share/pdk",
    "/opt/pdk",
)

INSTALL_HINT = """\
PDK not found (or sim/pdk.json is not configured yet).

sim/pdk.json must name the PDK and the model file this harness resolves
paths against, e.g.:

    {
      "name": "<pdk-name>",
      "default_variant": "<variant>",
      "model_libs": {"mos": "path/relative/to/the/variant/dir/cornerMOS.lib"}
    }

This repo's sim/pdk.json is configured; install the pinned PDK with

    python3 sim/setup_env.py

Once configured, point the harness at an install with one of:

    export <NAME>_PDK_PATH=/path/to/<variant>       # exact variant dir
    # or the conventional pair:
    export PDK_ROOT=/path/to/pdk-root
    export PDK=<variant>

...or commit-free machine-local config in sim/pdk.local.json (same shape as
sim/pdk.json; local wins on every key).
"""


class PdkConfigError(RuntimeError):
    """``sim/pdk.json`` is missing a key this module cannot proceed without."""


class PdkNotFound(RuntimeError):
    """Raised when no usable PDK install can be located."""


def pre_osdi_command(path: Path) -> str:
    """The control-block line that loads the OSDI object at ``path``.

    ngspice splits an unquoted path at spaces; single quotes keep it whole.
    Even quoted it expands ``$`` and braces, ends the word at ``'`` and
    collapses runs of whitespace, so such a path is refused.
    """
    text = str(path)
    if re.search(r"['${}]|\s\s|[^\S ]", text):
        raise PdkConfigError(
            f"ngspice cannot load an OSDI model from {text!r}: move the install to a path "
            "without quotes, '$', braces or repeated whitespace")
    return f"pre_osdi '{text}'"


def read_osdi_manifest(path: Path) -> dict | None:
    """The build manifest at ``path``, or ``None`` if unreadable or malformed."""
    try:
        manifest = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if (not isinstance(manifest, dict)
            or not isinstance(manifest.get("pdk_commit"), str)
            or not isinstance(manifest.get("sha256"), dict)):
        return None
    return manifest


@dataclass(frozen=True)
class Pdk:
    """A located PDK install."""

    name: str            # e.g. "gf180" -- from sim/pdk.json's "name"
    path: Path            # the resolved variant directory
    variant: str          # e.g. "gf180mcuD"
    source: str           # how it was found (for provenance)
    model_libs: dict[str, str]  # corners.FAMILIES name -> relative .lib path
    design_include_rel: str | None = None
    sibling: str | None = None  # tree next to ``path`` at the same revision
    osdi_dir_rel: str | None = None
    osdi_models: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for path in self.osdi_paths:
            pre_osdi_command(path)  # refuse here, not in the middle of a run

    def model_lib(self, family: str) -> Path:
        """Model ``.lib`` file holding ``family``'s corner sections."""
        try:
            return self.path / self.model_libs[family]
        except KeyError:
            raise PdkConfigError(
                f"sim/pdk.json 'model_libs' names no file for device family {family!r}"
            ) from None

    @property
    def design_include(self) -> Path | None:
        """Global switches/params include, if the PDK config names one."""
        return (self.path / self.design_include_rel) if self.design_include_rel else None

    @property
    def osdi_paths(self) -> list[Path]:
        if not self.osdi_dir_rel:
            return []
        return [self.path / self.osdi_dir_rel / f"{m}.osdi" for m in self.osdi_models]

    @property
    def version(self) -> str:
        """Revision of the install: one string only when the variant tree and
        its sibling (if configured) agree, else both are spelled out so that
        the toolchain pin check reports the mismatch."""
        own = tree_revision(self.path)
        if not self.sibling:
            return own
        other = tree_revision(self.path.parent / self.sibling)
        if own == other:
            return own
        return f"{self.variant}={own} {self.sibling}={other}"

    def osdi_problems(self) -> list[str]:
        """Why the compiled models cannot be tied to this PDK revision."""
        if not self.osdi_paths:
            return []
        manifest = read_osdi_manifest(self.path / self.osdi_dir_rel / OSDI_MANIFEST)
        if manifest is None:
            return [f"no usable {OSDI_MANIFEST} beside the OSDI models, so what they "
                    "were compiled from is unknown (run sim/setup_env.py)"]
        built_from, hashes = manifest["pdk_commit"], manifest["sha256"]
        problems = []
        if built_from != self.version:
            problems.append(f"OSDI models were compiled from {built_from}, "
                            f"not from this install's {self.version}")
        for path in self.osdi_paths:
            if not path.is_file():
                problems.append(f"{path.name} is missing")
            elif hashes.get(path.name) != sha256_file(path):
                problems.append(f"{path.name} does not match {OSDI_MANIFEST}")
        return problems

    def provenance(self) -> dict:
        try:  # keep host paths out of records for a checkout-local install
            shown = self.path.relative_to(REPO_ROOT).as_posix()
        except ValueError:
            shown = str(self.path)
        return {
            "name": self.name,
            "path": shown,
            "variant": self.variant,
            "version": self.version,
            "discovered_via": self.source,
            "osdi_sha256": {
                p.name: sha256_file(p) for p in self.osdi_paths if p.is_file()
            },
        }


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _git(cwd: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(["git", "-C", str(cwd), *args],
                              capture_output=True, text=True, check=False)
    except OSError:
        return None
    return proc.stdout.strip() if proc.returncode == 0 else None


def tree_revision(tree: Path) -> str:
    """Best-effort revision of one PDK tree, else ``"unknown"``.

    Read from the fleet store's ``.pdk-store.json``, an open_pdks ``SOURCES``
    file, or the git checkout whose top level directly contains ``tree`` (not
    any enclosing repository). A checkout with modified tracked files is
    marked ``-dirty``.
    """
    store = tree / ".pdk-store.json"
    if store.is_file():
        try:
            return str(json.loads(store.read_text())["version"]).strip() or "unknown"
        except (OSError, ValueError, KeyError, TypeError):
            return "unknown"
    sources = tree / "SOURCES"
    if sources.is_file():
        text = sources.read_text().strip()
        if text:
            return text.splitlines()[0].strip()
    top = _git(tree, "rev-parse", "--show-toplevel") if tree.is_dir() else None
    if top and Path(top).resolve() == tree.resolve().parent:
        head = _git(tree, "rev-parse", "HEAD")
        if head:
            clean = _git(tree, "diff", "--quiet", "HEAD") is not None
            return head if clean else f"{head}-dirty"
    return "unknown"


def _expand(path: str) -> Path:
    """Expand ``~``/``$VAR``, then anchor to an absolute, lexically normalized path.

    The result is relative to the cwd at discovery time, never the cwd of a
    later simulator subprocess (which runs in its own workdir). Uses
    ``os.path.abspath`` semantics: ``..``/``.`` are collapsed textually and
    symlinks are NOT resolved, so a symlinked install keeps its spelling.
    """
    return Path(os.path.abspath(os.path.expandvars(os.path.expanduser(path))))


def _load_config(sim_dir: Path) -> dict:
    """Merge ``sim/pdk.json`` with ``sim/pdk.local.json`` (local wins)."""
    config: dict = {}
    for name in (CONFIG_FILENAME, LOCAL_CONFIG_FILENAME):
        candidate = sim_dir / name
        if candidate.is_file():
            try:
                config.update(json.loads(candidate.read_text()))
            except json.JSONDecodeError as exc:  # pragma: no cover - config typo
                raise PdkConfigError(f"{candidate} is not valid JSON: {exc}") from exc
    return config


def _require_config(config: dict, key: str, path_hint: Path) -> str:
    value = config.get(key)
    if not value:
        raise PdkConfigError(
            f"{path_hint / CONFIG_FILENAME}: missing required key {key!r}.\n\n" + INSTALL_HINT
        )
    return value


def _is_valid_variant_dir(path: Path, model_libs: dict[str, str]) -> bool:
    return all((path / rel).is_file() for rel in model_libs.values())


def find_pdk(sim_dir: Path | None = None) -> Pdk:
    """Locate a PDK install, or raise :class:`PdkNotFound` / :class:`PdkConfigError`."""
    sim_dir = sim_dir or SIM_DIR
    config = _load_config(sim_dir)

    name = _require_config(config, "name", sim_dir)
    model_libs = _require_config(config, "model_libs", sim_dir)
    if not isinstance(model_libs, dict):
        raise PdkConfigError(f"{sim_dir / CONFIG_FILENAME}: 'model_libs' must be an object")
    extras = {
        "model_libs": dict(model_libs),
        "design_include_rel": config.get("design_include"),
        "sibling": config.get("sibling"),
        "osdi_dir_rel": config.get("osdi_dir"),
        "osdi_models": tuple(config.get("osdi_models") or ()),
    }
    variant = os.environ.get("PDK") or config.get("variant") or config.get("default_variant")
    if not variant:
        raise PdkConfigError(
            f"{sim_dir / CONFIG_FILENAME}: missing 'default_variant' (or set $PDK)."
        )

    env_var = f"{name.upper()}_PDK_PATH"
    direct = os.environ.get(env_var)
    if direct:
        path = _expand(direct)
        if not _is_valid_variant_dir(path, model_libs):
            raise PdkNotFound(
                f"${env_var}={direct} does not look like a {name} variant directory "
                f"(expected {', '.join(model_libs.values())} under it).\n\n" + INSTALL_HINT
            )
        return Pdk(
            name=name, path=path, variant=path.name, source=env_var,
            **extras,
        )

    tried: list[str] = []

    pdk_root = os.environ.get("PDK_ROOT")
    if pdk_root:
        path = _expand(pdk_root) / variant
        tried.append(str(path))
        if _is_valid_variant_dir(path, model_libs):
            return Pdk(
                name=name, path=path, variant=variant, source="PDK_ROOT",
                **extras,
            )

    roots = list(config.get("search_roots") or ()) + list(BUILTIN_SEARCH_ROOTS)
    for root in roots:
        # a relative root is relative to the repo, not to the caller's cwd
        root_path = Path(os.path.expandvars(os.path.expanduser(root)))
        path = _expand(str(sim_dir.parent / root_path)) / variant
        tried.append(str(path))
        if _is_valid_variant_dir(path, model_libs):
            return Pdk(
                name=name, path=path, variant=variant, source=f"search_root:{root}",
                **extras,
            )

    raise PdkNotFound(
        "Looked for %s variant %r in:\n  %s\n\n%s"
        % (name, variant, "\n  ".join(tried), INSTALL_HINT)
    )

