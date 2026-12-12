#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.4.0 — Fast TTL-Cached, Workspace-Confined Git & Project Manifest Enricher.

Inspects a detected workspace directory (confined to WORKSPACE_ROOT by default) to extract:
  - Active git branch, dirty file count (single `git status --porcelain=v1 -b` fork), recent commits
  - Real build/test commands from package.json, build.gradle, pyproject.toml, Cargo.toml, go.mod
  - Detected stack manifests (Android, Vite/React, Python, Rust, Go, Unity, Netlify)

Security & resource invariants:
  - Confined to WORKSPACE_ROOT (plus optional ZOTH_AUTOBOT_EXTRA_WORKSPACE_ROOTS) unless explicitly
    allowed by trusted callers.
  - Hardened git subprocesses: stdin=DEVNULL, GIT_TERMINAL_PROMPT=0,
    -c core.fsmonitor=false -c core.hooksPath=/dev/null.
  - Bounded package.json reads (256 KiB) and bounded LRU cache (128 entries) returning deep copies.
"""

from __future__ import annotations

import copy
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
NEGATIVE_CACHE_TTL_SEC = 5.0
MAX_CACHE_ENTRIES = 128
MAX_PACKAGE_JSON_BYTES = 262_144
MAX_GIT_PARENT_DEPTH = 4


def _allowed_roots() -> list[Path]:
    default_root = Path(os.environ.get("ZOTH_AUTOBOT_WORKSPACE_ROOT", str(Path.home() / "NullAITech"))).expanduser()
    roots: list[Path] = []
    for raw in [str(default_root), *(os.environ.get("ZOTH_AUTOBOT_EXTRA_WORKSPACE_ROOTS", "").split(":"))]:
        cleaned = raw.strip()
        if not cleaned:
            continue
        try:
            roots.append(Path(cleaned).expanduser().resolve())
        except Exception:
            continue
    return roots


def _is_within_allowed_roots(resolved: Path) -> bool:
    for root in _allowed_roots():
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _find_git_root(start: Path, *, allow_outside_workspace: bool = False) -> Path | None:
    """Walk up to MAX_GIT_PARENT_DEPTH parents to find a .git directory/file (monorepo support)."""
    cur = start
    for _ in range(MAX_GIT_PARENT_DEPTH + 1):
        if not allow_outside_workspace and not _is_within_allowed_roots(cur):
            break
        if (cur / ".git").exists():
            return cur
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return None


def _run_git(repo_dir: Path, args: list[str], timeout: float = 1.2) -> str:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("LC_ALL", "C")
    try:
        proc = subprocess.run(
            [
                "git",
                "-c",
                "core.fsmonitor=false",
                "-c",
                "core.hooksPath=/dev/null",
                "-C",
                str(repo_dir),
                *args,
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=env,
        )
        if proc.returncode == 0:
            return (proc.stdout or "").strip()
    except Exception:
        pass
    return ""


def _parse_porcelain_branch_and_dirty(porcelain_out: str) -> tuple[str, int]:
    branch = ""
    dirty = 0
    for idx, line in enumerate(porcelain_out.splitlines()):
        if idx == 0 and line.startswith("## "):
            hdr = line[3:].strip()
            if hdr.startswith("No commits yet on "):
                branch = hdr[len("No commits yet on "):].strip()
            elif hdr.startswith("Initial commit on "):
                branch = hdr[len("Initial commit on "):].strip()
            elif "..." in hdr:
                branch = hdr.split("...", 1)[0].strip()
            elif " " in hdr:
                branch = hdr.split(" ", 1)[0].strip()
            else:
                branch = hdr
            if branch.startswith("HEAD") and "no branch" in hdr.lower():
                branch = "HEAD"
            continue
        if line.strip():
            dirty += 1
    return branch, dirty


def _cache_put(key: str, ts: float, value: dict[str, Any]) -> None:
    with _CACHE_LOCK:
        if len(_ENRICH_CACHE) >= MAX_CACHE_ENTRIES and key not in _ENRICH_CACHE:
            oldest_key = min(_ENRICH_CACHE.keys(), key=lambda k: _ENRICH_CACHE[k][0])
            _ENRICH_CACHE.pop(oldest_key, None)
        _ENRICH_CACHE[key] = (ts, copy.deepcopy(value))


def enrich_workspace(
    workspace_path: str,
    *,
    now: float | None = None,
    allow_outside_workspace: bool = False,
) -> dict[str, Any]:
    """Return cached repository intelligence for a workspace path inside allowed roots."""
    raw = (workspace_path or "").strip()
    if not raw or "\x00" in raw or os.environ.get("ZOTH_AUTOBOT_DISABLE_GIT_ENRICH") == "1":
        return {"available": False}

    now_ts = now if now is not None else time.time()
    try:
        p = Path(raw).expanduser().resolve()
    except Exception:
        return {"available": False}

    if not allow_outside_workspace and not _is_within_allowed_roots(p):
        return {"available": False, "blocked": True}

    cache_key = str(p)
    with _CACHE_LOCK:
        hit = _ENRICH_CACHE.get(cache_key)
        if hit:
            ttl = CACHE_TTL_SEC if hit[1].get("available") else NEGATIVE_CACHE_TTL_SEC
            if (now_ts - hit[0]) < ttl:
                return copy.deepcopy(hit[1])

    if not p.is_dir():
        empty = {"available": False, "path": cache_key}
        _cache_put(cache_key, now_ts, empty)
        return copy.deepcopy(empty)

    manifests: list[str] = []
    inferred_commands: list[str] = []
    stack_hints: list[str] = []

    # Detect manifests & real build/test scripts
    pkg_json = p / "package.json"
    if pkg_json.is_file():
        manifests.append("package.json")
        stack_hints.append("web_growth")
        try:
            with pkg_json.open("rb") as fh:
                raw_bytes = fh.read(MAX_PACKAGE_JSON_BYTES + 1)
            if len(raw_bytes) <= MAX_PACKAGE_JSON_BYTES:
                pkg = json.loads(raw_bytes.decode("utf-8", errors="replace"))
                scripts = pkg.get("scripts") if isinstance(pkg, dict) and isinstance(pkg.get("scripts"), dict) else {}
                for sname in ("test", "build", "lint"):
                    if sname in scripts:
                        inferred_commands.append(f"npm run {sname}")
        except Exception:
            pass

    if (
        (p / "android" / "app" / "build.gradle").is_file()
        or (p / "app" / "build.gradle").is_file()
        or (p / "app" / "build.gradle.kts").is_file()
        or (p / "AndroidManifest.xml").is_file()
        or (p / "app" / "src" / "main" / "AndroidManifest.xml").is_file()
    ):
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

    # Git telemetry (supports both repo roots and monorepo subdirectories)
    git_root = _find_git_root(p, allow_outside_workspace=allow_outside_workspace)
    is_git = git_root is not None
    branch = ""
    recent_commits: list[str] = []
    dirty_count = 0
    if is_git:
        st_out = _run_git(p, ["status", "--porcelain=v1", "-b"])
        if st_out:
            branch, dirty_count = _parse_porcelain_branch_and_dirty(st_out)
        if not branch:
            branch = _run_git(p, ["rev-parse", "--abbrev-ref", "HEAD"])
        log_out = _run_git(p, ["log", "--oneline", "-n", "4"])
        if log_out:
            recent_commits = [ln.strip()[:110] for ln in log_out.splitlines() if ln.strip()]

    result = {
        "available": True,
        "path": cache_key,
        "is_git": is_git,
        "git_root": str(git_root) if git_root else "",
        "branch": branch,
        "dirty_files": dirty_count,
        "recent_commits": recent_commits,
        "manifests": manifests,
        "inferred_commands": inferred_commands[:4],
        "stack_hints": sorted(set(stack_hints)),
    }
    _cache_put(cache_key, now_ts, result)
    return copy.deepcopy(result)


def clear_cache() -> None:
    with _CACHE_LOCK:
        _ENRICH_CACHE.clear()
