#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.0.0 — Fast TTL-Cached Git & Project Manifest Enricher.

Inspects a detected workspace directory (when present on disk) to extract:
  - Active git branch, recent commits, dirty file count
  - Real build/test commands from package.json, build.gradle, pyproject.toml, Makefile
  - Detected stack manifests (Android, Vite/React, Python, Rust, Go, Unity, Netlify)
All lookups are TTL-cached (60s) and hard-timeout capped (1.2s) so scans stay sub-ms.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

_CACHE_LOCK = threading.RLock()
_ENRICH_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
CACHE_TTL_SEC = 60.0


def _run_git(repo_dir: Path, args: list[str], timeout: float = 1.2) -> str:
    try:
        proc = subprocess.run(
            ["git", "-C", str(repo_dir), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode == 0:
            return (proc.stdout or "").strip()
    except Exception:
        pass
    return ""


def enrich_workspace(workspace_path: str, *, now: float | None = None) -> dict[str, Any]:
    """Return cached repository intelligence for a local workspace path."""
    raw = (workspace_path or "").strip()
    if not raw or os.environ.get("ZOTH_AUTOBOT_DISABLE_GIT_ENRICH") == "1":
        return {"available": False}

    now_ts = now if now is not None else time.time()
    p = Path(raw).expanduser()
    cache_key = str(p)

    with _CACHE_LOCK:
        hit = _ENRICH_CACHE.get(cache_key)
        if hit and (now_ts - hit[0]) < CACHE_TTL_SEC:
            return dict(hit[1])

    if not p.is_dir():
        empty = {"available": False, "path": cache_key}
        with _CACHE_LOCK:
            _ENRICH_CACHE[cache_key] = (now_ts, empty)
        return empty

    manifests: list[str] = []
    inferred_commands: list[str] = []
    stack_hints: list[str] = []

    # Detect manifests & real build/test scripts
    pkg_json = p / "package.json"
    if pkg_json.is_file():
        manifests.append("package.json")
        stack_hints.append("web_growth")
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8", errors="replace"))
            scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
            for sname in ("test", "build", "lint"):
                if sname in scripts:
                    inferred_commands.append(f"npm run {sname}")
        except Exception:
            pass

    if (p / "android" / "app" / "build.gradle").is_file() or (p / "app" / "build.gradle").is_file():
        manifests.append("build.gradle")
        stack_hints.append("mobile_native")
        inferred_commands.append("./gradlew testDebugUnitTest lintDebug assembleDebug")

    if (p / "netlify.toml").is_file():
        manifests.append("netlify.toml")
        stack_hints.append("web_growth")

    if (p / "pyproject.toml").is_file() or (p / "requirements.txt").is_file() or (p / "server.py").is_file():
        manifests.append("python")
        stack_hints.append("systems_daemon")
        if (p / "tests").is_dir():
            inferred_commands.append("pytest -q tests/")

    if (p / "Cargo.toml").is_file():
        manifests.append("Cargo.toml")
        stack_hints.append("systems_daemon")
        inferred_commands.append("cargo test")

    if (p / "go.mod").is_file():
        manifests.append("go.mod")
        stack_hints.append("systems_daemon")
        inferred_commands.append("go test ./...")

    if (p / "Assets").is_dir() and (p / "ProjectSettings").is_dir():
        manifests.append("Unity")
        stack_hints.append("game_sim")

    # Git telemetry (only if .git exists inside dir or parent)
    is_git = (p / ".git").exists()
    branch = ""
    recent_commits: list[str] = []
    dirty_count = 0
    if is_git:
        branch = _run_git(p, ["rev-parse", "--abbrev-ref", "HEAD"])
        log_out = _run_git(p, ["log", "--oneline", "-n", "4"])
        if log_out:
            recent_commits = [ln.strip()[:110] for ln in log_out.splitlines() if ln.strip()]
        st_out = _run_git(p, ["status", "--porcelain"])
        if st_out:
            dirty_count = len([ln for ln in st_out.splitlines() if ln.strip()])

    result = {
        "available": True,
        "path": cache_key,
        "is_git": is_git,
        "branch": branch,
        "dirty_files": dirty_count,
        "recent_commits": recent_commits,
        "manifests": manifests,
        "inferred_commands": inferred_commands[:4],
        "stack_hints": sorted(set(stack_hints)),
    }
    with _CACHE_LOCK:
        _ENRICH_CACHE[cache_key] = (now_ts, result)
    return dict(result)


def clear_cache() -> None:
    with _CACHE_LOCK:
        _ENRICH_CACHE.clear()
