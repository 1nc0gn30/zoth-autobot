#!/usr/bin/env python3
"""
Zoth AutoBot v4.1.0 — Bot Workspace Dossier, Touched Files, Git Activity, Media & Builder Inspector.

Provides workspace-confined, zero-dependency introspection for every bot in the fleet:
  - Recent git commits, touched files (A/M/D status), and dirty working-tree state
  - Media & deliverable artifacts produced inside the bot's workspace (images, video, audio, APKs, PDFs, 3D models)
  - Linked live AGY, Hermes & Meta Muse Code sessions across runtimes
  - Safe path-contained media file resolver for inline preview serving (/api/bots/<id>/media?file=...)
  - Local workspace discovery for the Custom Bot Builder
"""

from __future__ import annotations

import mimetypes
import os
import stat
import subprocess
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import context_monitor
import git_enricher
import synthesizer

_SKIP_DIRS = frozenset({
    ".git",
    "node_modules",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".venv",
    "venv",
    "env",
    ".gradle",
    "Library",
    "Temp",
    "Logs",
    "obj",
    "Obj",
    "Build",
    "Builds",
    "UserSettings",
    "MemoryCaptures",
    "build",
    "dist",
    "out",
    "chroot",
    "binary",
    "squashfs-root",
    "cache",
    "vendor",
    "Pods",
    "DerivedData",
    ".idea",
    ".vscode",
    ".turbo",
    ".svelte-kit",
    "target",
    ".next",
    ".nuxt",
    ".cache",
    ".parcel-cache",
    "coverage",
    "htmlcov",
})

_MEDIA_PRIORITY_DIRS = frozenset({
    "public", "assets", "screenshots", "media", "images", "img",
    "docs", "renders", "apks", "static", "icons",
})

_NESTED_CONTAINERS = frozenset({"hermes-laboratory", "bolt-sites"})

_MEDIA_EXT_KIND: dict[str, str] = {
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".gif": "image",
    ".svg": "image",
    ".mp4": "video",
    ".webm": "video",
    ".mov": "video",
    ".mp3": "audio",
    ".wav": "audio",
    ".ogg": "audio",
    ".apk": "build",
    ".aab": "build",
    ".pdf": "doc",
    ".glb": "3d",
    ".gltf": "3d",
}

_ALLOWED_MEDIA_MIME: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".apk": "application/vnd.android.package-archive",
    ".aab": "application/octet-stream",
    ".pdf": "application/pdf",
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
}

MAX_MEDIA_SERVE_BYTES = 25 * 1024 * 1024
MAX_WALK_ENTRIES = 1600
MAX_WALK_DEPTH = 5


def _iso_from_ts(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts), tz=timezone.utc).isoformat().replace("+00:00", "Z")
    except Exception:
        return ""


def _resolve_confined_workspace(raw_path: str) -> Path | None:
    raw = str(raw_path or "").strip()
    if not raw or "\x00" in raw:
        return None
    try:
        cand = Path(raw).expanduser().resolve()
    except Exception:
        return None
    if not cand.is_dir():
        return None
    if not git_enricher._is_within_allowed_roots(cand):
        return None
    roots = set(git_enricher._allowed_roots())
    if cand in roots:
        return None
    if cand.parent in roots and cand.name in _NESTED_CONTAINERS:
        return None
    return cand


def _run_safe_git(repo_dir: Path, args: list[str], timeout: float = 1.4) -> str:
    env = dict(os.environ)
    env["GIT_TERMINAL_PROMPT"] = "0"
    env.setdefault("LC_ALL", "C")
    try:
        res = subprocess.run(  # nosec B603 B607
            ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-c", "core.quotePath=false", "-C", str(repo_dir), *args],
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            env=env,
            check=False,
        )
        if res.returncode == 0:
            return res.stdout or ""
    except Exception:
        return ""
    return ""


def scan_workspace_git_activity(workspace_path: str, *, max_commits: int = 8, max_files: int = 24) -> dict[str, Any]:
    """Read recent git commits, touched files & dirty working-tree entries inside a confined workspace."""
    ws = _resolve_confined_workspace(workspace_path)
    if ws is None:
        return {
            "available": False,
            "workspace_path": str(workspace_path or ""),
            "branch": "",
            "dirty_files": [],
            "recent_commits": [],
            "touched_files": [],
        }

    base = git_enricher.enrich_workspace(str(ws))
    git_root = git_enricher._find_git_root(ws, allow_outside_workspace=False)
    dirty_list: list[dict[str, str]] = []
    commits_out: list[dict[str, Any]] = []
    touched_seen: dict[str, dict[str, Any]] = {}

    if git_root is not None:
        try:
            rel_scope = ws.relative_to(git_root).as_posix()
        except ValueError:
            rel_scope = "."
        scope_args = ["--", rel_scope] if rel_scope and rel_scope != "." else []
        porcelain = _run_safe_git(git_root, ["status", "--porcelain=v1", "--untracked-files=normal", *scope_args])
        for line in porcelain.splitlines()[:40]:
            if len(line) < 4:
                continue
            code = line[:2].strip() or "M"
            fpath = line[3:].strip()
            if " -> " in fpath:
                fpath = fpath.split(" -> ", 1)[1].strip()
            if fpath:
                dirty_list.append({"status": code, "path": fpath[:180]})
                touched_seen.setdefault(fpath, {"path": fpath[:180], "status": code, "source": "working_tree", "count": 0})
                touched_seen[fpath]["count"] += 1

        log_raw = _run_safe_git(
            git_root,
            ["log", f"-n{max(1, min(15, int(max_commits)))}", "--date=iso-strict", "--pretty=format:__C__%h|%ad|%s", "--name-status", *scope_args],
        )
        cur_commit: dict[str, Any] | None = None
        for line in log_raw.splitlines():
            if line.startswith("__C__"):
                parts = line[5:].split("|", 2)
                if len(parts) == 3:
                    cur_commit = {
                        "hash": parts[0].strip(),
                        "date": parts[1].strip(),
                        "subject": synthesizer.sanitize_prompt_fragment(parts[2].strip(), max_len=140, untrusted=True),
                        "files": [],
                    }
                    commits_out.append(cur_commit)
                continue
            if cur_commit is not None and "\t" in line:
                segs = line.split("\t")
                st_code = segs[0].strip()[:2]
                fpath = segs[-1].strip()
                if fpath:
                    if len(cur_commit["files"]) < 10:
                        cur_commit["files"].append({"status": st_code, "path": fpath[:180]})
                    rec = touched_seen.setdefault(
                        fpath,
                        {"path": fpath[:180], "status": st_code, "source": "git_log", "count": 0, "last_commit": cur_commit["hash"]},
                    )
                    rec["count"] += 1

    touched_sorted = sorted(touched_seen.values(), key=lambda x: (1 if x.get("source") == "working_tree" else 0, int(x.get("count") or 0)), reverse=True)[:max_files]
    return {
        "available": True,
        "workspace_path": str(ws),
        "branch": str(base.get("branch") or ""),
        "manifests": list(base.get("manifests") or []),
        "inferred_commands": list(base.get("inferred_commands") or []),
        "dirty_count": len(dirty_list),
        "dirty_files": dirty_list[:20],
        "recent_commits": commits_out,
        "touched_files": touched_sorted,
    }


def scan_workspace_media(
    workspace_path: str,
    bot_id: str,
    *,
    max_items: int = 24,
) -> list[dict[str, Any]]:
    """Bounded, symlink-safe scan for images, videos, audio, builds & 3D artifacts inside a bot's workspace."""
    ws = _resolve_confined_workspace(workspace_path)
    if ws is None:
        return []
    clean_bid = synthesizer.strict_slugify(bot_id) or "bot"
    ws_str = str(ws)
    found: list[tuple[float, dict[str, Any]]] = []
    visited = 0

    for root, dirs, files in os.walk(ws_str, topdown=True, followlinks=False):
        rel_root = os.path.relpath(root, ws_str)
        depth = 0 if rel_root == "." else rel_root.count(os.sep) + 1
        if depth >= MAX_WALK_DEPTH:
            dirs[:] = []
        else:
            dirs[:] = sorted(
                (d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".git") and not (Path(root) / d).is_symlink()),
                key=lambda d: (0 if d.lower() in _MEDIA_PRIORITY_DIRS else 1, d.lower()),
            )

        for fname in files:
            visited += 1
            if visited > MAX_WALK_ENTRIES:
                break
            ext = Path(fname).suffix.lower()
            kind = _MEDIA_EXT_KIND.get(ext)
            if not kind:
                continue
            full_path = Path(root) / fname
            if full_path.is_symlink():
                continue
            try:
                resolved = full_path.resolve()
                resolved.relative_to(ws)
                st = resolved.stat()
            except Exception:
                continue
            if st.st_size <= 0 or st.st_size > MAX_MEDIA_SERVE_BYTES:
                continue
            rel_posix = resolved.relative_to(ws).as_posix()
            # Skip tiny favicons/node artifacts that aren't meaningful media unless few items exist
            item = {
                "rel_path": rel_posix,
                "name": fname,
                "kind": kind,
                "ext": ext,
                "size_bytes": int(st.st_size),
                "mtime": round(st.st_mtime, 1),
                "mtime_iso": _iso_from_ts(st.st_mtime),
                "preview_url": f"/api/bots/{urllib.parse.quote(clean_bid, safe='')}/media?file={urllib.parse.quote(rel_posix, safe='')}",
            }
            found.append((st.st_mtime, item))
        if visited > MAX_WALK_ENTRIES:
            break

    found.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in found[: max(1, min(60, int(max_items)))]]


def resolve_safe_bot_media_path(bot: dict[str, Any], rel_file: str) -> tuple[Path, str] | None:
    """Strictly resolve a bot workspace media file (prevents traversal, symlink escapes & non-media reads)."""
    if not isinstance(bot, dict):
        return None
    raw_rel = str(rel_file or "").strip()
    if not raw_rel or "\x00" in raw_rel or "\\" in raw_rel or raw_rel.startswith("/"):
        return None
    parts = Path(raw_rel).parts
    if not parts or any(p in ("..", "", ".") for p in parts):
        return None

    ws = _resolve_confined_workspace(str(bot.get("project_path") or ""))
    if ws is None:
        return None
    cur = ws
    for seg in parts:
        cur = cur / seg
        if cur.is_symlink():
            return None
    cand = cur
    try:
        resolved = cand.resolve()
        resolved.relative_to(ws)
    except Exception:
        return None
    if not git_enricher._is_within_allowed_roots(resolved):
        return None
    if not resolved.is_file():
        return None
    ext = resolved.suffix.lower()
    mime = _ALLOWED_MEDIA_MIME.get(ext) or mimetypes.guess_type(str(resolved))[0]
    if ext not in _ALLOWED_MEDIA_MIME or not mime:
        return None
    try:
        sz = resolved.stat().st_size
    except OSError:
        return None
    if sz <= 0 or sz > MAX_MEDIA_SERVE_BYTES:
        return None
    return resolved, mime


def read_safe_bot_media(
    bot: dict[str, Any],
    rel_file: str,
    *,
    head_only: bool = False,
) -> tuple[bytes, str, int, str] | None:
    """TOCTOU-safe O_NOFOLLOW bounded media read returning (data, mime, size_bytes, filename) or None."""
    resolved_pair = resolve_safe_bot_media_path(bot, rel_file)
    if resolved_pair is None:
        return None
    fpath, mime = resolved_pair
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(fpath), flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            return None
        if st.st_size <= 0 or st.st_size > MAX_MEDIA_SERVE_BYTES:
            return None
        if head_only:
            return b"", mime, int(st.st_size), fpath.name
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            data = fh.read(MAX_MEDIA_SERVE_BYTES + 1)
        if not data or len(data) > MAX_MEDIA_SERVE_BYTES:
            return None
        return data, mime, len(data), fpath.name
    except OSError:
        return None
    finally:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def match_sessions_for_bot(bot: dict[str, Any], verdicts: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Find live/monitored AGY, Hermes & Muse sessions linked to a bot by ID, repo family, or workspace path."""
    if not isinstance(bot, dict) or not verdicts:
        return []
    bid = synthesizer.strict_slugify(str(bot.get("id") or bot.get("name") or ""))
    b_ws = str(bot.get("project_path") or "").strip().rstrip("/").lower()
    b_dom = str(bot.get("domain") or "").strip().lower()
    b_kws = {
        synthesizer.strict_slugify(str(k))
        for k in (bot.get("keywords") or [])
        if str(k or "").strip()
    }
    b_kws.discard("")
    if bid:
        b_kws.add(bid)

    linked: list[dict[str, Any]] = []
    for v in verdicts:
        if not isinstance(v, dict):
            continue
        matched_id = synthesizer.strict_slugify(str((v.get("matched_bot") or {}).get("id") or ""))
        focus = v.get("focus") or {}
        dom_slug = synthesizer.strict_slugify(str(focus.get("dominant_entity") or ""))
        fam = {synthesizer.strict_slugify(str(m)) for m in (focus.get("family_members") or []) if m}
        v_ws = str(focus.get("workspace_path") or (v.get("blueprint") or {}).get("project_path") or "").strip().rstrip("/").lower()
        v_dom = str(focus.get("domain") or "").strip().lower()

        is_hit = (
            (bid and matched_id == bid)
            or (bid and dom_slug == bid)
            or (bid and bid in fam)
            or (dom_slug and dom_slug in b_kws and float(focus.get("dominant_share") or 0.0) >= 0.45)
            or (b_ws and v_ws and (v_ws == b_ws or v_ws.startswith(b_ws + "/") or b_ws.startswith(v_ws + "/")))
            or (b_dom and v_dom and b_dom == v_dom and b_dom not in {"ts.net", "localhost"})
        )
        if not is_hit:
            continue
        cw = v.get("context_window") or {}
        tel = v.get("telemetry") or {}
        linked.append({
            "session_id": v.get("session_id"),
            "runtime": v.get("runtime"),
            "title": v.get("title"),
            "decision": v.get("decision"),
            "is_active": bool(v.get("is_active")),
            "is_subagent": bool(v.get("is_subagent")),
            "fill_pct": cw.get("fill_pct", 0.0),
            "composite_score": v.get("composite_score", 0.0),
            "mutation_count": tel.get("mutation_count", 0),
            "turn_count": tel.get("turn_count", 0),
            "last_activity_at": tel.get("last_activity_at", 0.0),
        })
    linked.sort(key=lambda x: (1 if x.get("is_active") else 0, float(x.get("last_activity_at") or 0.0)), reverse=True)
    return linked[:20]


def build_bot_dossier(
    bot: dict[str, Any],
    *,
    all_verdicts: list[dict[str, Any]] | None = None,
    bot_activity: list[dict[str, Any]] | None = None,
    ledger: list[dict[str, Any]] | None = None,
    max_media: int = 24,
) -> dict[str, Any]:
    """Assemble full work history, git commits, touched files, media artifacts & lifecycle events for one bot."""
    bid = synthesizer.strict_slugify(str(bot.get("id") or bot.get("name") or ""))
    ws = str(bot.get("project_path") or "")
    git_act = scan_workspace_git_activity(ws)
    media = scan_workspace_media(ws, bid, max_items=max_media)
    sessions = match_sessions_for_bot(bot, all_verdicts)

    # Filter bot-specific lifecycle/activity timeline
    events: list[dict[str, Any]] = []
    for ev in (bot_activity or []):
        if isinstance(ev, dict) and synthesizer.strict_slugify(str(ev.get("bot_id") or "")) == bid:
            events.append(ev)
    if not events and ledger:
        for ev in ledger:
            if not isinstance(ev, dict):
                continue
            ev_bid = synthesizer.strict_slugify(str(ev.get("bot_id") or ev.get("entity") or ""))
            if ev_bid == bid:
                events.append({
                    "id": ev.get("id", ""),
                    "at": ev.get("created_at", ""),
                    "action": ev.get("event") or ev.get("action") or "EVENT",
                    "bot_id": bid,
                    "bot_name": ev.get("bot_name") or bot.get("name") or bid,
                    "runtime": ev.get("runtime", ""),
                    "detail": ev.get("note") or ev.get("session_id") or ev.get("action") or "",
                })
    events.sort(key=lambda e: str(e.get("at") or ""), reverse=True)

    media_counts: dict[str, int] = {}
    for m in media:
        k = str(m.get("kind") or "other")
        media_counts[k] = media_counts.get(k, 0) + 1

    return {
        "ok": True,
        "bot": bot,
        "git_activity": git_act,
        "media": media,
        "media_counts": media_counts,
        "linked_sessions": sessions,
        "activity": events[:40],
        "inspected_at": round(time.time(), 1),
    }


def list_available_workspaces(*, limit: int = 80) -> list[dict[str, Any]]:
    """List valid project directories inside allowed workspace roots for the Custom Bot Builder."""
    roots = git_enricher._allowed_roots()
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    nested_containers = {"hermes-laboratory", "bolt-sites"}

    def _inspect_candidate(p: Path) -> None:
        if len(out) >= limit:
            return
        try:
            rp = p.resolve()
        except Exception:
            return
        key = str(rp)
        if key in seen or not rp.is_dir() or not git_enricher._is_within_allowed_roots(rp):
            return
        name = rp.name
        if name.startswith(".") or name in _SKIP_DIRS:
            return
        has_git = (rp / ".git").exists()
        detected_manifests = [
            mf
            for mf in ("package.json", "pyproject.toml", "Cargo.toml", "go.mod", "build.gradle", "build.gradle.kts", "netlify.toml", "Makefile", "Dockerfile", "Assets")
            if (rp / mf).exists()
        ]
        if not (has_git or detected_manifests):
            return
        seen.add(key)
        out.append({
            "slug": synthesizer.strict_slugify(name) or name.lower(),
            "name": name,
            "path": key,
            "is_git": has_git,
            "manifests": detected_manifests[:6],
        })

    for root in roots:
        if not root.is_dir():
            continue
        try:
            entries = sorted(os.scandir(root), key=lambda e: e.name.lower())
        except OSError:
            continue
        for entry in entries:
            if not entry.is_dir(follow_symlinks=False):
                continue
            p = Path(entry.path)
            if entry.name in nested_containers:
                try:
                    for sub in sorted(os.scandir(p), key=lambda e: e.name.lower()):
                        if sub.is_dir(follow_symlinks=False):
                            _inspect_candidate(Path(sub.path))
                except OSError:
                    pass
            else:
                _inspect_candidate(p)
            if len(out) >= limit:
                break
    return out


def inspect_workspace_for_builder(workspace_path: str) -> dict[str, Any]:
    """
    Confined live workspace auto-harvest inspector for the Custom Bot Builder.
    Extracts git branch, manifests, inferred commands, recommended archetype/engine/model,
    starter memories, recent touched files, and media count strictly within allowed workspace roots.
    """
    raw = str(workspace_path or "").strip()
    if not raw or "\x00" in raw:
        return {
            "ok": False,
            "error": "workspace_path_required",
            "workspace_path": raw,
        }
    try:
        cand = Path(raw).expanduser().resolve()
    except Exception:
        return {
            "ok": False,
            "error": "invalid_workspace_path",
            "workspace_path": raw,
        }
    if not git_enricher._is_within_allowed_roots(cand):
        return {
            "ok": False,
            "error": "workspace_outside_allowed_roots",
            "workspace_path": raw,
        }
    ws = _resolve_confined_workspace(str(cand))
    if ws is None:
        return {
            "ok": False,
            "error": "workspace_not_found",
            "workspace_path": str(cand),
        }

    slug = synthesizer.strict_slugify(ws.name) or "project-bot"
    suggested_name = synthesizer._humanize_entity_name(ws.name, "")
    repo_info = git_enricher.enrich_workspace(str(ws))
    git_act = scan_workspace_git_activity(str(ws), max_commits=6, max_files=16)
    media_items = scan_workspace_media(str(ws), slug, max_items=30)

    branch = str(git_act.get("branch") or repo_info.get("branch") or "")
    manifests = list(repo_info.get("manifests") or git_act.get("manifests") or [])
    inferred_commands = list(repo_info.get("inferred_commands") or git_act.get("inferred_commands") or [])

    # Collect bounded file extensions & fallback key files for archetype classification
    ext_counts: dict[str, int] = {}
    shallow_files: list[str] = []
    for tf in git_act.get("touched_files") or []:
        tpath = str(tf.get("path") or "").strip()
        if not tpath:
            continue
        ext = Path(tpath).suffix.lstrip(".").lower()
        if ext:
            ext_counts[ext] = ext_counts.get(ext, 0) + max(1, int(tf.get("count") or 1))

    ws_str = str(ws)
    scanned_shallow = 0
    for root, dirs, files in os.walk(ws_str, topdown=True, followlinks=False):
        rel_root = os.path.relpath(root, ws_str)
        depth = 0 if rel_root == "." else rel_root.count(os.sep) + 1
        if depth >= 2:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in _SKIP_DIRS and not d.startswith(".")]
        for fname in sorted(files):
            scanned_shallow += 1
            if scanned_shallow > 140:
                break
            if fname.startswith("."):
                continue
            ext = Path(fname).suffix.lstrip(".").lower()
            if ext:
                ext_counts[ext] = ext_counts.get(ext, 0) + 1
            rel_f = fname if rel_root == "." else f"{rel_root.replace(os.sep, '/')}/{fname}"
            if len(shallow_files) < 12:
                shallow_files.append(rel_f)
        if scanned_shallow > 140:
            break

    probe_snap = context_monitor.SessionSnapshot(
        session_id=f"inspect:{slug}",
        runtime="agy",
        title=suggested_name,
        model="",
        is_active=False,
        started_at=0.0,
        last_activity_at=0.0,
        duration_min=0.0,
        turn_count=1,
        step_count=1,
        tool_call_count=0,
        mutation_count=0,
        read_count=0,
        error_count=0,
        current_context_tokens=0,
        peak_context_tokens=0,
        compaction_count=0,
        raw_context_limit=200_000,
        compaction_ceiling=200_000,
        context_fill_ratio=0.0,
        raw_fill_ratio=0.0,
        token_velocity_per_min=0.0,
        est_minutes_to_compaction=None,
        est_turns_to_compaction=None,
        explicit_bot_request=False,
        is_subagent=False,
        dominant_entity=slug,
        dominant_entity_type="workspace",
        dominant_share=1.0,
        entity_counts={slug: 1},
        family_members=[slug],
        workspace_path=str(ws),
        domain="",
        ports=[],
        extensions=ext_counts,
        key_files=shallow_files[:8],
        verified_commands=inferred_commands,
        pitfalls=[],
        user_prompts=[],
        token_series=[],
        compaction_steps=[],
        stack_signals={},
        source_path=str(ws),
    )
    primary, _, _ = synthesizer.classify_archetype(probe_snap, repo_info=repo_info)
    rec_engine, rec_model = synthesizer._select_engine_and_model(probe_snap, primary)

    recent_touched = [
        str(tf.get("path"))
        for tf in (git_act.get("touched_files") or [])
        if isinstance(tf, dict) and tf.get("path")
    ][:12]
    if not recent_touched:
        recent_touched = shallow_files[:10]

    kw_candidates: list[str] = [slug, ws.name.lower()]
    kw_candidates.extend(tok for tok in slug.split("-") if len(tok) >= 3)
    for mf in manifests:
        mf_clean = synthesizer.strict_slugify(str(mf).replace(".json", "").replace(".toml", ""))
        if mf_clean:
            kw_candidates.append(mf_clean)
    kw_candidates.extend(str(h).lower() for h in (repo_info.get("stack_hints") or []))
    kw_candidates.append(primary.id)
    suggested_keywords: list[str] = []
    seen_kw: set[str] = set()
    for kw in kw_candidates:
        clean_kw = synthesizer.sanitize_prompt_fragment(kw, max_len=40, untrusted=False).lower()
        if clean_kw and clean_kw not in seen_kw:
            seen_kw.add(clean_kw)
            suggested_keywords.append(clean_kw)
        if len(suggested_keywords) >= 10:
            break

    starter_memories: list[str] = []
    anchor = f"[{primary.label}] Scope anchored: repo={ws}" + (f"; branch={branch}" if branch else "") + "."
    starter_memories.append(anchor)
    if manifests:
        starter_memories.append(f"Detected project manifests: {', '.join(manifests[:5])}.")
    if inferred_commands:
        starter_memories.append(f"Verified build/test gates: {' ; '.join(inferred_commands[:4])}.")
    if recent_touched:
        starter_memories.append(f"Primary active files: {', '.join(recent_touched[:5])}.")
    commits = git_act.get("recent_commits") or []
    if commits and isinstance(commits[0], dict) and commits[0].get("subject"):
        c0 = commits[0]
        starter_memories.append(f"Latest commit ({c0.get('hash', '')}): {c0['subject']}.")
    if len(starter_memories) < 3 and primary.invariants:
        starter_memories.append(primary.invariants[0])

    return {
        "ok": True,
        "workspace_path": str(ws),
        "slug": slug,
        "suggested_name": suggested_name,
        "branch": branch,
        "manifests": manifests,
        "inferred_commands": inferred_commands,
        "recommended_archetype_id": primary.id,
        "recommended_archetype_label": primary.label,
        "recommended_engine": rec_engine,
        "recommended_model": rec_model,
        "suggested_tagline": f"{primary.label} for {suggested_name}",
        "suggested_keywords": suggested_keywords,
        "starter_memories": starter_memories[:6],
        "recent_touched_files": recent_touched,
        "media_count": len(media_items),
    }
