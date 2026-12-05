"""Run manifest: what produced a results folder (date, code version, environment, seeds, config).

Every experiment script writes `manifest_<script>.json` next to its results, so each number in the README can be
traced to the exact run that made it.
"""
from __future__ import annotations

import json
import platform
import subprocess
import sys
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path

PACKAGES = ("eclipse-sumo", "libsumo", "sumolib", "traci", "numpy", "pandas", "PyYAML", "streamlit", "plotly")


def _git(root: Path, *args: str) -> str | None:
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _version(pkg: str) -> str | None:
    try:
        return metadata.version(pkg)
    except metadata.PackageNotFoundError:
        return None


def build_manifest(root: Path, script: str, seeds: dict, config: dict) -> dict:
    status = _git(root, "status", "--porcelain")
    try:                                   # repo-relative: never record local (user) paths in published files
        script = Path(script).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        script = Path(script).name
    return {
        "script": script,
        "command": [Path(sys.argv[0]).name, *sys.argv[1:]],
        "date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git_commit": _git(root, "rev-parse", "HEAD"),
        "git_branch": _git(root, "rev-parse", "--abbrev-ref", "HEAD"),
        "git_uncommitted_changes": bool(status) if status is not None else None,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "packages": {p: _version(p) for p in PACKAGES},
        "seeds": seeds,
        "config": config,
    }


def write_manifest(out_dir: Path, root: Path, script: str, seeds: dict, config: dict) -> Path:
    """Write manifest_<script stem>.json into out_dir and return its path."""
    m = build_manifest(root, script, seeds, config)
    path = Path(out_dir) / f"manifest_{Path(script).stem}.json"
    path.write_text(json.dumps(m, indent=2, default=str))
    return path
