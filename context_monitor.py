#!/usr/bin/env python3
"""
Zoth AutoBot v2.4.0 — High-Efficiency Live AI Agent Context Window Monitor.

Upgrades in v2.4.0:
  - os.scandir() + cached AGY directory index cuts warm scan latency from ~120–240ms to <10ms
    across 1,000+ brain directories, plus AGY parent subagent_count roll-up.
  - Eliminated the ~200x Hermes active-context token discontinuity by combining api_call_count
    with active non-compacted message text length, full PRAGMA column introspection, URI-safe
    read-only SQLite + busy_timeout=2000, lock-resilient fallback, subagent over-fetch, and
    real messages.compacted tracking.
  - Eliminated false code-namespace domains (java.io, android.app, System.IO, unity.ai, etc.),
    substring stack-keyword collisions (quest/request, port/import, ios/ratios), JSON port
    noise, gerund named-project false positives, and user-prose mutation/error inflation.
  - Sliding-window burn velocity (immune to long idle gaps), lossless first/last/compacted
    token_series downsampling, step-0 preservation on giant JSONL lines, Muse encrypted_content
    model_completed preservation, verified /proc/{pid}/cmdline Muse PID checks, immutable
    dataclasses.replace() cache returns, and bounded caches.
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
import math
import os
import re
import sqlite3
import threading
import time
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(os.environ.get("ZOTH_WORKSPACE_ROOT", str(Path.home() / "NullAITech")))
AGY_BRAIN_ROOT = Path(os.environ.get("ZOTH_AGY_BRAIN_ROOT", str(Path.home() / ".gemini" / "antigravity-cli" / "brain")))
HERMES_DB_PATH = Path(os.environ.get("ZOTH_HERMES_DB", str(Path.home() / ".hermes" / "state.db")))
HERMES_PROFILES_ROOT = Path(os.environ.get("ZOTH_HERMES_PROFILES_ROOT", str(Path.home() / ".hermes" / "profiles")))
MUSE_SESSIONS_ROOT = Path(os.environ.get("ZOTH_MUSE_SESSIONS_ROOT", str(Path.home() / ".local" / "share" / "muse" / "sessions")))
MUSE_TUI_HISTORY_PATH = Path(os.environ.get("ZOTH_MUSE_TUI_HISTORY", str(Path.home() / ".local" / "share" / "muse" / "tui-history.jsonl")))
MUSE_RUNTIME_SESSIONS_ROOT = Path(
    os.environ.get("ZOTH_MUSE_RUNTIME_SESSIONS_ROOT", str(Path.home() / ".local" / "share" / "muse" / "runtime" / "muse" / "sessions"))
)

MODEL_CONTEXT_WINDOWS: list[tuple[str, int]] = [
    ("gemini-4", 1_000_000),
    ("gemini-3", 1_000_000),
    ("gemini-2.5", 1_000_000),
    ("gemini-2.0", 1_000_000),
    ("gemini-pro", 1_000_000),
    ("gemini-flash", 1_000_000),
    ("muse-spark", 512_000),
    ("muse-wonder", 256_000),
    ("muse", 256_000),
    ("claude-opus", 200_000),
    ("claude-sonnet", 200_000),
    ("claude-haiku", 200_000),
    ("gpt-5", 256_000),
    ("gpt-4.1", 1_000_000),
    ("gpt-4o", 128_000),
    ("o4-mini", 200_000),
    ("o3", 200_000),
    ("grok", 256_000),
    ("kimi", 256_000),
    ("deepseek", 128_000),
    ("qwen", 128_000),
    ("llama", 128_000),
    ("mistral", 128_000),
]

EFFECTIVE_COMPACTION_CEILINGS: list[tuple[str, int]] = [
    ("gemini-4-neon-xhigh", 520_000),
    ("gemini-4", 360_000),
    ("gemini-3", 300_000),
    ("gemini-2.5", 300_000),
    ("gemini-2.0", 300_000),
    ("gemini-pro", 300_000),
    ("gemini-flash", 300_000),
    ("muse-spark", 320_000),
    ("muse-wonder", 200_000),
    ("muse", 200_000),
    ("claude-opus", 175_000),
    ("claude-sonnet", 175_000),
    ("claude-haiku", 175_000),
    ("gpt-5", 200_000),
    ("gpt-4.1", 320_000),
    ("gpt-4o", 108_000),
    ("o4-mini", 170_000),
    ("o3", 170_000),
    ("grok", 200_000),
    ("kimi", 200_000),
    ("deepseek", 108_000),
    ("qwen", 108_000),
    ("llama", 108_000),
    ("mistral", 108_000),
]

_MODEL_WINDOW_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(rf"(?:^|[/_\-\s]){re.escape(pref)}(?:$|[/_\-\s.]|\d)", re.I), lim)
    for pref, lim in MODEL_CONTEXT_WINDOWS
]
_MODEL_CEILING_PATTERNS: list[tuple[re.Pattern[str], int]] = [
    (re.compile(rf"(?:^|[/_\-\s]){re.escape(pref)}(?:$|[/_\-\s.]|\d)", re.I), ceil)
    for pref, ceil in EFFECTIVE_COMPACTION_CEILINGS
]

# Container directories whose immediate child directory is the real project repo
_MONOREPO_CONTAINERS = {"hermes-laboratory", "bolt-sites", "projects", "clients", "apps", "packages"}

# Known canonical project-family aliases across multi-repo products
_PROJECT_FAMILY_ALIASES: dict[str, str] = {
    "hatch": "hatchvb",
    "hatchvb": "hatchvb",
    "hatchvb-api": "hatchvb",
    "hatch-api": "hatchvb",
    "hatch-admin": "hatchvb",
    "hatch-web": "hatchvb",
    "coastalcurb": "coastalcurb",
    "coastalcurb-api": "coastalcurb",
    "curb-admin": "coastalcurb",
    "vb-bin-butler": "coastalcurb",
    "hush": "hushvb",
    "hushvb": "hushvb",
    "hush-api": "hushvb",
    "cove": "netlify-bot",
    "cove-bot": "netlify-bot",
}

_SIBLING_SUFFIX_RE = re.compile(r"-(?:api|admin|web|app|mobile|cli|backend|frontend|worker|server|client|bot|site|ui)$", re.I)

_REPO_PATH_RE_CACHE: dict[str, re.Pattern[str]] = {}
_HOME_PROJECT_RE = re.compile(r"(?:~|/home/[^/\s\"']+)/([A-Za-z0-9][A-Za-z0-9._-]{2,48})(?:/([A-Za-z0-9._/-]+))?")
_HOME_NON_PROJECTS = {
    "nullaitech", "desktop", "documents", "downloads", "pictures", "videos",
    "music", "templates", "public", "snap", "bin", "tmp", "var", "opt", "usr",
    "etc", "lib", "local", "cache", "config", "share", "state",
}
_PROJECT_MARKERS = (
    ".git", "package.json", "pyproject.toml", "Cargo.toml", "go.mod",
    "build.gradle", "quest.json", "ProjectSettings", "Assets", "apks",
    "server.py", "Makefile", "Dockerfile", "docker-compose.yml",
    "CMakeLists.txt", "pubspec.yaml", "requirements.txt",
)

# Literal-dot anchored matchers (enables C-level memchr('.') jumps — 10x-40x faster on cold transcripts)
_TLD_DOT_RE = re.compile(r"\.(?:com|tech|io|app|org|net|dev|ai|pro)\b")
_CODE_IMPORT_LINE_RE = re.compile(r"^\s*(?:import|from|using|package|namespace)\b", re.I)
_FILE_EXT_RE = re.compile(r"\.(py|js|jsx|ts|tsx|mjs|vue|svelte|java|kt|kts|gradle|swift|xml|cs|unity|glsl|wgsl|rs|go|sh|sql|toml|yaml|yml|css|html|md|sol|yar|yara|c|cpp|h)\b")
# Port matcher (run on lowercased text with strict C-level substring pre-guard)
_PORT_RE = re.compile(r"(?:(?:127\.0\.0\.1|localhost|0\.0\.0\.0|\[::1\]):|(?:--port|\bport)\s+)(8[0-9]{3}|3000|5173|8768)\b")
_ERROR_SUBSTRINGS = (
    "command exited with code ",
    "assertionerror",
    "traceback (most recent",
    "securityerror",
    "syntaxerror",
    "typeerror",
    "referenceerror",
    "permission denied",
    "build failed",
    "failed tests/",
    "error:",
    "exception:",
)
_VERIFY_SUBSTRINGS = ("pytest", "gradlew", "npm ", "cargo ", "go test", "node --check", "curl ", "systemctl")
_TOKEN_SPLIT_TRANS = str.maketrans({c: " " for c in ".,;:!?()[]{}<>\"'/\\|`~@#$%^&*+=-"})
_SUBAGENT_SENDER_RE = re.compile(r"sender=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", re.I)
_NAMED_PROJECT_RE = re.compile(
    r"(?:new\s+(?:repo|project|bot)|working\s+on|build(?:ing)?\s+(?:a\s+)?(?:site|app|bot|repo)\s+(?:for|called|named)|dedicated\s+bot\s+for|focused\s+(?:strictly\s+)?on)\s+[\"']?([A-Za-z0-9][A-Za-z0-9&._-]{1,36}(?:\s+[A-Za-z0-9&._-]{1,24}){0,2})[\"']?",
    re.I,
)
_NAMED_GERUND_STOP = frozenset({
    "the", "this", "that", "new", "bot", "something", "it", "more", "some", "my", "our", "your",
    "parsing", "fixing", "checking", "running", "making", "adding", "updating", "writing",
    "reading", "debugging", "testing", "improving", "cleaning", "refactoring", "reversing",
    "sorting", "filtering", "converting", "formatting", "learning", "understanding", "solving",
    "creating", "getting", "setting", "using", "how", "what", "why", "an", "a",
})
_EXPLICIT_BOT_ASK_RE = re.compile(
    r"\b(?:make|create|spawn|forge|spin\s+up|build)\s+(?:a\s+)?(?:dedicated\s+)?(?:project\s+)?(?:auto\s*)?bot\b",
    re.I,
)
_VERIFY_CMD_RE = re.compile(
    r"(?:(?<!\w)(?:/opt/zothos-ai-env/bin/pytest|\./gradlew)|(?:\b(?:pytest|npm\s+run\s+build|npm\s+test|cargo\s+test|go\s+test|node\s+--check|curl\s+-sS\s+http://127\.0\.0\.1:\d+[^\n\"']{0,60}|systemctl\s+--user\s+(?:restart|status)\s+[a-z0-9_.-]+)))(?:\s+(?:-[A-Za-z0-9_-]+|[A-Za-z0-9_.-]*[/.:_][A-Za-z0-9_./:-]*|test[A-Za-z0-9_]*|lint[A-Za-z0-9_]*|assemble[A-Za-z0-9_]*)){0,3}",
    re.I,
)
_ERROR_LINE_RE = re.compile(
    r"(?:command exited with code [1-9]|assertionerror|traceback \(most recent|securityerror|syntaxerror|typeerror|referenceerror|permission denied|build failed|failed tests/|error:|exception:)"
)

_STOP_DOMAINS = {
    "example.com", "domain.com", "schema.org", "github.com", "google.com",
    "netlify.com", "stripe.com", "w3.org", "npmjs.com", "mozilla.org",
    "gradle.org", "android.com", "googleapis.com", "jsdelivr.net", "ts.net",
    "unity3d.com", "unity.com", "meta.com", "oculus.com", "khronos.org",
    "openai.com", "anthropic.com", "python.org", "pypi.org",
    # Language namespaces & common hosting/CDN domains
    "java.io", "java.net", "android.app", "system.io", "system.net",
    "unity.ai", "socket.io", "github.io", "netlify.app", "vercel.app",
    "pages.dev", "workers.dev", "fly.dev", "railway.app", "web.app",
    "firebaseapp.com", "cloudflare.com", "microsoft.com", "apple.com",
    "reactjs.org", "nodejs.org", "crates.io", "docs.rs", "deno.land",
    "localhost.localdomain", "fonts.googleapis.com", "fonts.gstatic.com",
}
_GENERIC_DIRS = {"bin", "docs", "tmp", "node_modules", "dist", "build", ".git", "data", "public", "src"}
_MUTATION_MARKERS = (
    "Made 1 replacement", "Applied ", "Created file", "write_file", "edit_file",
    "apply_patch", "replace_file", "create_file", "str_replace",
    "git commit", "npm run build", "assembleDebug", "systemctl --user restart",
    "netlify deploy", "BUILD SUCCESSFUL",
)
_MUSE_MUTATION_TOOLS = (
    "edit", "write", "create", "patch", "apply", "replace", "delete", "remove", "rename", "move",
)
_MUSE_BUILD_MUTATION_ARGS = (
    "gradlew assemble", "gradlew install", "npm run build", "git commit",
    "cargo build", "netlify deploy", "edit_file", "write_file",
)

# Single-pass O(N) stack keyword index: single tokens use C set intersection; multi-token phrases use C substring guard
_STACK_KEYWORDS_RAW: dict[str, tuple[str, ...]] = {
    "mobile_native": ("android", "gradle", "apk", "webview", "mainactivity", "androidmanifest", "adb", "kotlin", "swift", "ios"),
    "systems_daemon": ("systemd", "systemctl", "server.py", "tailscale", "nginx", "chroot", "squashfs", "daemon", "linux", "socket", "httpserver", "port"),
    "web_growth": ("react", "vite", "netlify", "seo", "schema.org", "tailwind", "stripe", "landing", "html", "css", "jsx", "tsx"),
    "game_sim": ("unity", "three.js", "webgl", "shader", "physics", "war-of-zoth", "canvas", "raycast", "voxel", "mesh", "fps", "meta quest", "openxr", "vr", "quest"),
    "security_audit": ("audit", "pentest", "firewall", "cors", "sandbox", "yara", "sigma", "vuln", "cve", "jwt", "auth", "allowlist", "redteam"),
    "ai_memory": ("transcript", "context window", "autobot", "auto bot", "hermes", "agy", "muse", "muse-spark", "muse-wonder", "chronicle", "vault", "mcp", "swarm", "embedding", "llm", "prompt"),
    "content_social": ("instagram", "youtube", "x.com", "tweet", "thread", "playbook", "social", "showreel", "video", "caption"),
    "client_ops": ("client", "pricing", "invoice", "delivery", "pantry", "bin valet", "hatchvb", "coastalcurb", "hushvb", "business", "storefront"),
}
_SINGLE_KW_TO_ARCHS: dict[str, list[str]] = {}
_PHRASE_KW_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = []
for _arch, _kws in _STACK_KEYWORDS_RAW.items():
    for _kw in _kws:
        if re.fullmatch(r"[a-z0-9_]+", _kw):
            _SINGLE_KW_TO_ARCHS.setdefault(_kw, []).append(_arch)
        else:
            _PHRASE_KW_PATTERNS.append((
                _arch,
                _kw,
                re.compile(r"(?<![a-z0-9_])" + re.escape(_kw) + r"(?![a-z0-9_])"),
            ))
_ALL_SINGLE_STACK_KWS: frozenset[str] = frozenset(_SINGLE_KW_TO_ARCHS.keys())
_SIGNAL_SCAN_CHAR_CAP = 12_000

_XML_META_RE = re.compile(
    r"<ADDITIONAL_METADATA>[\s\S]*?</ADDITIONAL_METADATA>|<CONTEXT_SUMMARY>[\s\S]*?</CONTEXT_SUMMARY>|<USER_SETTINGS_CHANGE>[\s\S]*?</USER_SETTINGS_CHANGE>|<USER_SETTINGS_CHANGE>[\s\S]*$",
    re.I,
)
_XML_TAG_RE = re.compile(r"</?(?:USER_REQUEST|ADDITIONAL_METADATA|CONTEXT_SUMMARY|SYSTEM_MESSAGE|USER_SETTINGS_CHANGE)>", re.I)

# Fingerprint, incremental tail & directory caches (cuts warm scan latency >60x and live-append parse >50x)
_CACHE_LOCK = threading.RLock()
_PARSE_STRIPES = tuple(threading.Lock() for _ in range(64))
_TRANSCRIPT_CACHE: dict[str, tuple[tuple[int, int, int], "SessionSnapshot"]] = {}
_AGY_INCR_CACHE: dict[str, dict[str, Any]] = {}
_AGY_DIR_INDEX: dict[str, dict[str, Any]] = {}
_MUSE_SESSION_CACHE: dict[str, tuple[tuple[Any, ...], "SessionSnapshot"]] = {}
_MUSE_INCR_CACHE: dict[str, dict[str, Any]] = {}
_MUSE_DIR_INDEX: dict[str, dict[str, Any]] = {}
_MUSE_RUNTIME_CACHE: dict[str, Any] = {"root": "", "sig": (), "items": {}}
_MUSE_TUI_CACHE: dict[str, Any] = {"path": "", "sig": None, "prompts": {}, "projects": {}}
_HOME_PROJECT_CACHE: dict[str, tuple[float, bool]] = {}
_HERMES_CACHE: dict[tuple[str, int, float], dict[str, Any]] = {}
AGY_FULL_SWEEP_INTERVAL_SEC = 60.0
MUSE_DIR_SWEEP_INTERVAL_SEC = 10.0
DIR_INDEX_MAX = 16
REPO_PATH_RE_CACHE_MAX = 32
HOME_PROJECT_CACHE_MAX = 512
HERMES_CACHE_MAX = 16
INCR_CACHE_MAX = 64
INCR_MAX_DELTA_BYTES = 512_000
MUSE_TUI_MAX_BYTES = 4 * 1024 * 1024

_MONITOR_METRICS: dict[str, Any] = {
    "cache_hits": 0,
    "cache_misses": 0,
    "incremental_hits": 0,
    "last_scan_ms": 0.0,
    "total_scans": 0,
}


def _stripe_lock(cache_key: str) -> threading.Lock:
    """Return a per-file striped lock so concurrent parses of the same file serialize safely."""
    return _PARSE_STRIPES[hash(cache_key) & 63]


def _repo_path_re(workspace_root: Path) -> re.Pattern[str]:
    root_name = re.escape(workspace_root.name or "NullAITech")
    key = root_name
    with _CACHE_LOCK:
        pat = _REPO_PATH_RE_CACHE.get(key)
        if pat is None:
            pat = re.compile(
                rf"(?:~/{root_name}|/home/[^/\s\"']+/{root_name})/([A-Za-z0-9._-]+)(?:/([A-Za-z0-9._/-]+))?"
            )
            if len(_REPO_PATH_RE_CACHE) >= REPO_PATH_RE_CACHE_MAX:
                _REPO_PATH_RE_CACHE.clear()
            _REPO_PATH_RE_CACHE[key] = pat
        return pat


def get_monitor_metrics() -> dict[str, Any]:
    with _CACHE_LOCK:
        hits = int(_MONITOR_METRICS["cache_hits"])
        misses = int(_MONITOR_METRICS["cache_misses"])
        incr = int(_MONITOR_METRICS["incremental_hits"])
        total = hits + misses
        return {
            "cache_hits": hits,
            "cache_misses": misses,
            "incremental_hits": incr,
            "cache_hit_ratio": round(hits / max(1, total), 3) if total else 0.0,
            "last_scan_ms": round(float(_MONITOR_METRICS["last_scan_ms"]), 2),
            "total_scans": int(_MONITOR_METRICS["total_scans"]),
            "cached_transcripts": len(_TRANSCRIPT_CACHE),
            "cached_muse_sessions": len(_MUSE_SESSION_CACHE),
            "incremental_sessions": len(_AGY_INCR_CACHE) + len(_MUSE_INCR_CACHE),
            "muse_tui_cached": _MUSE_TUI_CACHE["sig"] is not None,
        }


def clear_monitor_caches() -> None:
    with _CACHE_LOCK:
        _TRANSCRIPT_CACHE.clear()
        _AGY_INCR_CACHE.clear()
        _AGY_DIR_INDEX.clear()
        _MUSE_SESSION_CACHE.clear()
        _MUSE_INCR_CACHE.clear()
        _MUSE_DIR_INDEX.clear()
        _REPO_PATH_RE_CACHE.clear()
        _MUSE_RUNTIME_CACHE["root"] = ""
        _MUSE_RUNTIME_CACHE["sig"] = ()
        _MUSE_RUNTIME_CACHE["items"] = {}
        _MUSE_TUI_CACHE["path"] = ""
        _MUSE_TUI_CACHE["sig"] = None
        _MUSE_TUI_CACHE["prompts"] = {}
        _MUSE_TUI_CACHE["projects"] = {}
        _HOME_PROJECT_CACHE.clear()
        _HERMES_CACHE.clear()
        _MONITOR_METRICS["cache_hits"] = 0
        _MONITOR_METRICS["cache_misses"] = 0
        _MONITOR_METRICS["incremental_hits"] = 0
        _MONITOR_METRICS["last_scan_ms"] = 0.0
        _MONITOR_METRICS["total_scans"] = 0


def _is_home_project_dir(cand_dir: Path) -> bool:
    """Fast TTL-cached, bounded check whether a ~/dir outside ~/NullAITech is a real project repo."""
    key = str(cand_dir)
    now_ts = time.time()
    with _CACHE_LOCK:
        cached = _HOME_PROJECT_CACHE.get(key)
        if cached and (now_ts - cached[0]) < 120.0:
            return cached[1]
    is_proj = False
    try:
        if cand_dir.is_dir():
            for marker in _PROJECT_MARKERS:
                if (cand_dir / marker).exists():
                    is_proj = True
                    break
    except OSError:
        is_proj = False
    with _CACHE_LOCK:
        if len(_HOME_PROJECT_CACHE) >= HOME_PROJECT_CACHE_MAX and key not in _HOME_PROJECT_CACHE:
            oldest_key = min(_HOME_PROJECT_CACHE.keys(), key=lambda k: _HOME_PROJECT_CACHE[k][0])
            _HOME_PROJECT_CACHE.pop(oldest_key, None)
        _HOME_PROJECT_CACHE[key] = (now_ts, is_proj)
    return is_proj


def _clean_user_text(raw: str) -> str:
    txt = _XML_META_RE.sub(" ", raw or "")
    txt = _XML_TAG_RE.sub(" ", txt)
    return " ".join(txt.split()).strip()


def _truncate_title(raw: str, max_len: int = 84) -> str:
    txt = _clean_user_text(raw)
    if len(txt) <= max_len:
        return txt
    cut = txt[: max_len - 1].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return f"{cut or txt[: max_len - 1]}…"


def _parse_iso_ts(raw: str | float | int | None) -> float:
    if isinstance(raw, (int, float)):
        return float(raw)
    if not raw:
        return 0.0
    try:
        text = str(raw).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return 0.0


def resolve_model_windows(model: str) -> tuple[int, int]:
    """Return (raw_context_limit, effective_compaction_ceiling) using token-boundary matching."""
    low = (model or "").lower().strip()
    raw_limit = 200_000
    for pat, limit in _MODEL_WINDOW_PATTERNS:
        if pat.search(low):
            raw_limit = limit
            break
    compaction_limit = int(raw_limit * 0.85)
    for pat, ceiling in _MODEL_CEILING_PATTERNS:
        if pat.search(low):
            compaction_limit = ceiling
            break
    return raw_limit, compaction_limit


def _clean_repo_entity(raw_repo: str, sub_path: str = "") -> tuple[str, str]:
    """
    Resolve (entity_slug, relative_repo_path) while stripping trailing prose punctuation
    and unwrapping monorepo containers like hermes-laboratory/hatch -> ('hatch', 'hermes-laboratory/hatch').
    """
    top = (raw_repo or "").strip().strip("/").split("/")[0].rstrip(".,;:)")
    if not top or top.lower() in _GENERIC_DIRS or top.startswith("."):
        return "", ""
    if top.lower() in _MONOREPO_CONTAINERS and sub_path:
        parts = [p.rstrip(".,;:)") for p in sub_path.strip("/").split("/") if p.rstrip(".,;:)")]
        if parts and parts[0].lower() not in _GENERIC_DIRS and not parts[0].startswith("."):
            child = parts[0]
            return child.lower(), f"{top}/{child}"
    return top.lower(), top


def canonicalize_entity_family(entity: str, present_stems: set[str] | None = None) -> str:
    """
    Map sibling product repos (e.g., hatchvb-api, hatch-admin, hatch) to a single
    canonical project family so multi-service work on ONE product strengthens focus.
    """
    clean = re.sub(r"[^a-z0-9-]+", "-", (entity or "").lower()).strip("-")
    if not clean:
        return ""
    if clean in _PROJECT_FAMILY_ALIASES:
        return _PROJECT_FAMILY_ALIASES[clean]
    stem = _SIBLING_SUFFIX_RE.sub("", clean)
    if stem and stem != clean and len(stem) >= 3:
        if stem in _PROJECT_FAMILY_ALIASES:
            return _PROJECT_FAMILY_ALIASES[stem]
        if present_stems and stem in present_stems:
            return stem
    return clean


def _compute_sliding_velocity(
    token_series: list[dict[str, Any]],
    compaction_steps: list[int],
    compaction_ceiling: int,
    current_ctx_tokens: int,
    duration_min: float,
) -> tuple[float, float | None, float | None]:
    """Compute burn velocity & ETA over a recent active window (immune to long idle gaps)."""
    remaining = max(0, compaction_ceiling - current_ctx_tokens)
    if len(token_series) >= 2:
        segment = token_series
        if compaction_steps:
            last_c = compaction_steps[-1]
            post = [p for p in token_series if p["step"] >= last_c]
            if len(post) >= 2:
                segment = post
        # Use up to last 8 points for recent active burn velocity
        recent = segment[-8:]
        active_delta_tok = 0
        active_delta_min = 0.0
        active_pairs = 0
        for a, b in zip(recent, recent[1:]):
            dt_sec = max(0.0, float(b["ts"]) - float(a["ts"]))
            # Skip multi-hour idle pauses (> 15 min) when measuring active burn rate
            if dt_sec > 900.0 and len(recent) > 2:
                continue
            d_tok = max(0, int(b["tokens"]) - int(a["tokens"]))
            active_delta_tok += d_tok
            active_delta_min += dt_sec / 60.0
            active_pairs += 1
        if active_pairs == 0:
            active_delta_tok = max(0, int(recent[-1]["tokens"]) - int(recent[0]["tokens"]))
            active_delta_min = max(0.25, (float(recent[-1]["ts"]) - float(recent[0]["ts"])) / 60.0)
            active_pairs = max(1, len(recent) - 1)
        eff_min = max(0.25, active_delta_min)
        token_vel = round(active_delta_tok / eff_min, 1)
        avg_per_step = active_delta_tok / max(1, active_pairs)
        est_min = round(remaining / token_vel, 1) if token_vel > 100 else None
        est_turns = round(remaining / avg_per_step, 1) if avg_per_step > 100 else None
        return token_vel, est_min, est_turns
    if current_ctx_tokens > 0:
        token_vel = round(current_ctx_tokens / max(0.25, duration_min), 1)
        est_min = round(remaining / token_vel, 1) if token_vel > 100 else None
        return token_vel, est_min, None
    return 0.0, None, None


def _downsample_token_series(series: list[dict[str, Any]], max_points: int = 28) -> list[dict[str, Any]]:
    """Downsample token_series while ALWAYS preserving first, last, and all compacted points."""
    if len(series) <= max_points:
        return series
    n = len(series)
    pinned: set[int] = {0, n - 1}
    for i, pt in enumerate(series):
        if pt.get("compacted"):
            pinned.add(i)
    if len(pinned) >= max_points:
        keep = sorted(pinned)[-max_points:]
        if 0 not in keep:
            keep[0] = 0
        if (n - 1) not in keep:
            keep[-1] = n - 1
        return [series[i] for i in sorted(set(keep))]
    slots = max_points - len(pinned)
    unpinned = [i for i in range(1, n - 1) if i not in pinned]
    if unpinned and slots > 0:
        step = len(unpinned) / float(slots)
        for k in range(slots):
            pinned.add(unpinned[min(len(unpinned) - 1, int(k * step))])
    return [series[i] for i in sorted(pinned)]


@dataclass
class SessionSnapshot:
    session_id: str
    runtime: str  # "agy" | "hermes" | "muse" | "synthetic"
    title: str
    model: str
    is_active: bool
    started_at: float
    last_activity_at: float
    duration_min: float
    turn_count: int
    step_count: int
    tool_call_count: int
    mutation_count: int
    read_count: int
    error_count: int
    current_context_tokens: int
    peak_context_tokens: int
    compaction_count: int
    raw_context_limit: int
    compaction_ceiling: int
    context_fill_ratio: float
    raw_fill_ratio: float
    token_velocity_per_min: float
    est_minutes_to_compaction: float | None
    est_turns_to_compaction: float | None
    compression_streaks: int = 0
    explicit_bot_request: bool = False
    is_subagent: bool = False
    parent_session_id: str = ""
    subagent_count: int = 0
    dominant_entity: str = ""
    dominant_entity_type: str = ""  # "repo" | "domain" | "named" | ""
    dominant_share: float = 0.0
    entity_counts: dict[str, int] = field(default_factory=dict)
    family_members: list[str] = field(default_factory=list)
    workspace_path: str = ""
    domain: str = ""
    ports: list[str] = field(default_factory=list)
    extensions: dict[str, int] = field(default_factory=dict)
    key_files: list[str] = field(default_factory=list)
    verified_commands: list[str] = field(default_factory=list)
    pitfalls: list[str] = field(default_factory=list)
    user_prompts: list[str] = field(default_factory=list)
    token_series: list[dict[str, Any]] = field(default_factory=list)
    compaction_steps: list[int] = field(default_factory=list)
    stack_signals: dict[str, int] = field(default_factory=dict)
    source_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _anchor_workspace_hint(
    ws_path: str,
    raw_entity_counts: Counter[str],
    entity_types: dict[str, str],
    entity_paths: dict[str, str],
    *,
    weight: int = 4,
) -> None:
    """Directly anchor a real workspace_root / git_repo_root directory even outside ~/NullAITech."""
    cleaned = (ws_path or "").strip().rstrip("/")
    if not cleaned:
        return
    try:
        p = Path(cleaned).expanduser()
        home = Path.home()
        # Denylist comparison only (no temporary files created)
        deny_roots = {"/", os.path.join(os.sep, "tmp"), os.path.join(os.sep, "home"), str(WORKSPACE_ROOT)}
        if p == home or str(p) in deny_roots:
            return
        name = p.name.rstrip(".,;:)")
        low = name.lower()
        if not name or low in _HOME_NON_PROJECTS or low in _GENERIC_DIRS or name.startswith("."):
            return
        raw_entity_counts[low] += weight
        entity_types[low] = "repo"
        entity_paths[low] = str(p)
    except Exception:
        return


class _SignalAccumulator:
    """Incremental single-pass signal extractor supporting both full and append-only JSONL tail updates."""

    def __init__(
        self,
        *,
        workspace_root: Path = WORKSPACE_ROOT,
        anchored_workspaces: list[str] | None = None,
    ) -> None:
        self.workspace_root = workspace_root
        self.repo_re = _repo_path_re(workspace_root)
        self.ws_root_hint = workspace_root.name or "NullAITech"
        self.ws_root_str = str(workspace_root)
        self.home_dir_str = str(Path.home())

        self.raw_entity_counts: Counter[str] = Counter()
        self.entity_types: dict[str, str] = {}
        self.entity_paths: dict[str, str] = {}
        self.domains: Counter[str] = Counter()
        self.extensions: Counter[str] = Counter()
        self.files: Counter[str] = Counter()
        self.ports: Counter[str] = Counter()
        self.verified_cmds: list[str] = []
        self.pitfalls: list[str] = []
        self.user_prompts: list[str] = []
        self.stack_counts: Counter[str] = Counter()

        self.mutation_count = 0
        self.read_count = 0
        self.error_count = 0
        self.explicit_bot_request = False
        self.summary_compactions = 0
        self._anchored_set: set[str] = set()

        for ws in (anchored_workspaces or []):
            self.anchor_workspace(ws)

    def anchor_workspace(self, ws: str, *, weight: int = 4) -> None:
        clean = (ws or "").strip()
        if not clean or clean in self._anchored_set:
            return
        self._anchored_set.add(clean)
        _anchor_workspace_hint(clean, self.raw_entity_counts, self.entity_types, self.entity_paths, weight=weight)

    def ingest(self, texts: list[tuple[str, str, str]]) -> None:
        repo_re = self.repo_re
        ws_root_hint = self.ws_root_hint
        ws_root_str = self.ws_root_str
        home_dir_str = self.home_dir_str

        for role, kind, raw_text in texts:
            text = (raw_text or "").strip()
            if not text:
                continue
            weight = 3 if role == "user" else 1
            head_probe = text[:240]
            is_file_read_dump = role == "tool" and ("Showing lines " in head_probe or "Showing binary file" in head_probe)

            if "<CONTEXT_SUMMARY>" in text:
                self.summary_compactions += 1

            if role == "user":
                clean_prompt = _clean_user_text(text)
                if clean_prompt and not text.lstrip().startswith("<SYSTEM_MESSAGE>"):
                    self.user_prompts.append(clean_prompt[:320])
                    if len(self.user_prompts) > 24:
                        self.user_prompts = self.user_prompts[-12:]
                if _EXPLICIT_BOT_ASK_RE.search(clean_prompt or text[:4000]):
                    self.explicit_bot_request = True

            # Only count real tool executions as mutations/reads/errors (never user prose or source file dumps)
            if role == "tool" and not is_file_read_dump:
                tool_slice = text if len(text) <= 8000 else (text[:5000] + "\n" + text[-3000:])
                tool_low = tool_slice.lower()
                if any(marker in tool_slice for marker in _MUTATION_MARKERS):
                    self.mutation_count += 1
                elif "Command exited with code 0" in tool_slice:
                    self.read_count += 1
                if any(esub in tool_low for esub in _ERROR_SUBSTRINGS) and _ERROR_LINE_RE.search(tool_low):
                    self.error_count += 1
                    for line in tool_slice.splitlines():
                        if _ERROR_LINE_RE.search(line.lower()):
                            clean_err = " ".join(line.strip().split())[:180]
                            if clean_err and clean_err not in self.pitfalls and len(self.pitfalls) < 8:
                                self.pitfalls.append(clean_err)
                            break
                if (
                    ("Command exited with code 0" in tool_slice or "BUILD SUCCESSFUL" in tool_slice or "passed in" in tool_slice)
                    and any(vsub in tool_low for vsub in _VERIFY_SUBSTRINGS)
                ):
                    for m in _VERIFY_CMD_RE.finditer(tool_slice):
                        cmd = " ".join(m.group(0).strip().split())[:120]
                        if cmd and cmd not in self.verified_cmds and len(self.verified_cmds) < 8:
                            self.verified_cmds.append(cmd)
            elif is_file_read_dump:
                self.read_count += 1
                header_slice = text[:1500]
                if ws_root_hint in header_slice:
                    for m in repo_re.finditer(header_slice):
                        ent, rel_repo = _clean_repo_entity(m.group(1), m.group(2) or "")
                        if not ent:
                            continue
                        self.raw_entity_counts[ent] += weight
                        self.entity_types[ent] = "repo"
                        self.entity_paths[ent] = f"{ws_root_str}/{rel_repo}"
                        if m.group(2):
                            clean_sub = m.group(2).strip("/").rstrip(".,;:)")
                            if clean_sub:
                                self.files[f"{m.group(1).rstrip('.,;:)')}/{clean_sub}"] += 1
                continue

            scan_text = text if len(text) <= _SIGNAL_SCAN_CHAR_CAP else (text[:9000] + "\n" + text[-3000:])
            low = scan_text.lower()
            is_mut_tool = role == "tool" and any(mk in scan_text for mk in ("Made 1 replacement", "Applied ", "Created file", "edit_file", "write_file"))

            if ws_root_hint in scan_text:
                for m in repo_re.finditer(scan_text):
                    ent, rel_repo = _clean_repo_entity(m.group(1), m.group(2) or "")
                    if not ent:
                        continue
                    ev_w = weight + (2 if is_mut_tool else 0)
                    self.raw_entity_counts[ent] += ev_w
                    self.entity_types[ent] = "repo"
                    self.entity_paths[ent] = f"{ws_root_str}/{rel_repo}"
                    if m.group(2):
                        clean_sub = m.group(2).strip("/").rstrip(".,;:)")
                        if clean_sub:
                            self.files[f"{m.group(1).rstrip('.,;:)')}/{clean_sub}"] += 1

            if "~/" in scan_text or "/home/" in scan_text:
                for m in _HOME_PROJECT_RE.finditer(scan_text):
                    top = (m.group(1) or "").strip().rstrip(".,;:)")
                    low_top = top.lower()
                    if not top or low_top in _HOME_NON_PROJECTS or low_top in _GENERIC_DIRS or top.startswith("."):
                        continue
                    cand_str = f"{home_dir_str}/{top}"
                    if not _is_home_project_dir(Path(cand_str)):
                        continue
                    ev_w = weight + (2 if is_mut_tool else 0)
                    self.raw_entity_counts[low_top] += ev_w
                    self.entity_types[low_top] = "repo"
                    self.entity_paths[low_top] = cand_str
                    if m.group(2):
                        clean_sub = m.group(2).strip("/").rstrip(".,;:)")
                        if clean_sub:
                            self.files[f"{top}/{clean_sub}"] += 1

            if "." in low:
                low_len = len(low)
                cand_domains: list[tuple[str, str]] = []
                for m in _TLD_DOT_RE.finditer(low):
                    dot_pos = m.start()
                    end = m.end()
                    if end < low_len and low[end] == "." and end + 1 < low_len and low[end + 1].isalpha():
                        continue
                    i = dot_pos - 1
                    min_i = max(0, dot_pos - 63)
                    while i >= min_i and (low[i].isalnum() or low[i] == "-"):
                        i -= 1
                    start = i + 1
                    if start >= dot_pos or low[start] == "-" or low[dot_pos - 1] == "-":
                        continue
                    if start > 0 and low[start - 1] in "._/-":
                        continue
                    dom = low[start:end]
                    if dom in _STOP_DOMAINS or dom.endswith(".ts.net"):
                        continue
                    line_start = low.rfind("\n", 0, start) + 1
                    if _CODE_IMPORT_LINE_RE.match(low[line_start : start + 16]):
                        continue
                    label = low[start:dot_pos]
                    if label in {"www", "api", "cdn", "static", "assets", "dev", "docs", "localhost"}:
                        continue
                    cand_domains.append((dom, label))
                # Skip multi-domain fleet/catalog JSON dumps in non-user tool output so unrelated
                # domains from /api/overview or directory listings never pollute dominant focus.
                distinct_doms = {d for d, _ in cand_domains}
                if role == "user" or len(distinct_doms) < 4:
                    for dom, label in cand_domains:
                        self.domains[dom] += weight
                        if label not in self.raw_entity_counts:
                            self.entity_types[label] = "domain"
                        self.raw_entity_counts[label] += weight

            if role == "user":
                clean_u = _clean_user_text(scan_text)
                for m in _NAMED_PROJECT_RE.finditer(clean_u):
                    cand = " ".join(m.group(1).strip().split()).rstrip(".,;:?!")
                    low_cand = cand.lower()
                    first_word = low_cand.split(" ", 1)[0] if low_cand else ""
                    if (
                        2 <= len(cand) <= 36
                        and first_word not in _NAMED_GERUND_STOP
                        and low_cand not in {"new repo", "a bot", "dedicated bot"}
                    ):
                        slug = re.sub(r"[^a-z0-9]+", "-", low_cand).strip("-")
                        if slug and len(slug) >= 3:
                            self.raw_entity_counts[slug] += 4
                            self.entity_types.setdefault(slug, "named")

            if "." in scan_text:
                for m in _FILE_EXT_RE.finditer(scan_text):
                    st_ext = m.start()
                    if st_ext > 0 and (scan_text[st_ext - 1].isalnum() or scan_text[st_ext - 1] in "_-"):
                        self.extensions[m.group(1).lower()] += 1
            if "127.0.0.1:" in low or "localhost:" in low or "0.0.0.0:" in low or "[::1]:" in low or "--port " in low or " port " in low:
                for m in _PORT_RE.finditer(low):
                    self.ports[m.group(1)] += 1

            tokens = set(low.translate(_TOKEN_SPLIT_TRANS).split())
            for kw in (tokens & _ALL_SINGLE_STACK_KWS):
                for arch_key in _SINGLE_KW_TO_ARCHS[kw]:
                    self.stack_counts[arch_key] += 1
            for arch_key, phrase, pat in _PHRASE_KW_PATTERNS:
                if phrase in low and pat.search(low):
                    self.stack_counts[arch_key] += 1

    def finalize(self) -> dict[str, Any]:
        present_stems = {_SIBLING_SUFFIX_RE.sub("", k) for k in self.raw_entity_counts.keys()} | set(self.raw_entity_counts.keys())
        clustered_counts: Counter[str] = Counter()
        family_map: dict[str, list[str]] = {}
        clustered_types: dict[str, str] = {}
        clustered_paths: dict[str, str] = {}

        for raw_ent, cnt in self.raw_entity_counts.items():
            canon = canonicalize_entity_family(raw_ent, present_stems)
            clustered_counts[canon] += cnt
            family_map.setdefault(canon, [])
            if raw_ent not in family_map[canon]:
                family_map[canon].append(raw_ent)
            if self.entity_types.get(raw_ent) == "repo" or canon not in clustered_types:
                clustered_types[canon] = self.entity_types.get(raw_ent, "named")
            if raw_ent in self.entity_paths and (canon not in clustered_paths or raw_ent == canon):
                clustered_paths[canon] = self.entity_paths[raw_ent]

        total_ent_weight = sum(clustered_counts.values())
        dominant_entity = ""
        dominant_share = 0.0
        dominant_type = ""
        workspace_path = ""
        family_members: list[str] = []

        if clustered_counts:
            dominant_entity, top_w = clustered_counts.most_common(1)[0]
            dominant_share = round(top_w / max(1, total_ent_weight), 4)
            dominant_type = clustered_types.get(dominant_entity, "named")
            workspace_path = clustered_paths.get(dominant_entity, "")
            family_members = sorted(family_map.get(dominant_entity, [dominant_entity]))
            if not workspace_path:
                for cand_name in (dominant_entity, *family_members):
                    cand_dir = self.workspace_root / cand_name
                    if cand_dir.is_dir():
                        workspace_path = str(cand_dir)
                        dominant_type = "repo"
                        break

        top_domain = self.domains.most_common(1)[0][0] if self.domains else ""
        return {
            "entity_counts": dict(clustered_counts.most_common(10)),
            "dominant_entity": dominant_entity,
            "dominant_entity_type": dominant_type,
            "dominant_share": dominant_share,
            "family_members": family_members,
            "workspace_path": workspace_path,
            "domain": top_domain,
            "ports": [p for p, _ in self.ports.most_common(5)],
            "extensions": dict(self.extensions.most_common(12)),
            "key_files": [f for f, _ in self.files.most_common(10)],
            "verified_commands": list(self.verified_cmds),
            "pitfalls": list(self.pitfalls),
            "user_prompts": list(self.user_prompts[-6:]),
            "stack_signals": dict(self.stack_counts),
            "mutation_count": self.mutation_count,
            "read_count": self.read_count,
            "error_count": self.error_count,
            "explicit_bot_request": self.explicit_bot_request,
            "summary_compactions": self.summary_compactions,
        }


def _extract_signals_from_texts(
    texts: list[tuple[str, str, str]],
    *,
    workspace_root: Path = WORKSPACE_ROOT,
    anchored_workspaces: list[str] | None = None,
) -> dict[str, Any]:
    acc = _SignalAccumulator(workspace_root=workspace_root, anchored_workspaces=anchored_workspaces)
    acc.ingest(texts)
    return acc.finalize()


def _read_file_head_and_tail_nl(path: Path, size: int) -> tuple[bytes, bool]:
    """Read first 256 bytes as append-identity signature + whether file ends with newline."""
    try:
        with path.open("rb") as fh:
            head = fh.read(256)
            if size <= 0:
                return head, False
            fh.seek(max(0, size - 1))
            ends_nl = fh.read(1) == b"\n"
            return head, ends_nl
    except OSError:
        return b"", False


def _read_appended_jsonl(
    path: Path,
    offset: int,
    *,
    muse_filter: bool = False,
) -> tuple[list[dict[str, Any]], int]:
    """Read only newly appended JSONL lines starting at byte offset without losing partial writes."""
    try:
        with path.open("rb") as fh:
            fh.seek(offset)
            chunk = fh.read(INCR_MAX_DELTA_BYTES + 1)
    except OSError:
        return [], offset
    if not chunk or len(chunk) > INCR_MAX_DELTA_BYTES:
        return [], -1  # Signal fallback to full re-parse

    last_nl = chunk.rfind(b"\n")
    if last_nl != -1:
        complete_bytes = chunk[: last_nl + 1]
        new_offset = offset + last_nl + 1
    else:
        # Handle single trailing JSON line without newline if complete
        stripped = chunk.strip()
        if not stripped:
            return [], offset
        try:
            obj = json.loads(stripped.decode("utf-8", errors="replace"))
            if isinstance(obj, dict):
                return ([obj], offset + len(chunk))
        except Exception:
            pass
        return [], offset

    parsed: list[dict[str, Any]] = []
    for raw_ln in complete_bytes.decode("utf-8", errors="replace").splitlines():
        s = raw_ln.lstrip()
        if not s or s[0] != "{":
            continue
        if muse_filter:
            if '"reasoning_summary_delta"' in s:
                continue
            if '"encrypted_content"' in s and '"model_completed"' not in s:
                continue
            if not any(tok in s for tok in _MUSE_HIGH_SIGNAL_TOKENS):
                continue
        try:
            obj = json.loads(s)
            if isinstance(obj, dict):
                parsed.append(obj)
        except Exception:
            continue
    return parsed, new_offset


def _read_jsonl_window(path: Path, max_lines: int = 240) -> list[dict[str, Any]]:
    try:
        size = path.stat().st_size
        if size <= 1_800_000:
            raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        else:
            with path.open("rb") as fh:
                # Always preserve line 0 (even if giant) so started_at, title & subagent sender survive
                first_line = fh.readline(512_000)
                rest_head = fh.read(220_000)
                fh.seek(max(0, size - 1_200_000))
                tail_bytes = fh.read()
            head_lines: list[str] = []
            if first_line:
                head_lines.append(first_line.decode("utf-8", errors="replace").rstrip("\r\n"))
            if rest_head:
                extra = rest_head.decode("utf-8", errors="replace").splitlines()
                if len(extra) > 1:
                    head_lines.extend(extra[:-1])
            tail_lines = tail_bytes.decode("utf-8", errors="replace").splitlines()[1:]
            raw_lines = head_lines[:40] + tail_lines[-(max_lines - 40):]
    except Exception:
        return []

    if len(raw_lines) > max_lines:
        raw_lines = raw_lines[:40] + raw_lines[-(max_lines - 40):]

    parsed: list[dict[str, Any]] = []
    for ln in raw_lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                parsed.append(obj)
        except Exception:
            continue
    return parsed


def _safe_nonneg_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        v = int(val)
        return v if v >= 0 else default
    except (TypeError, ValueError):
        return default


def _ingest_agy_steps(
    acc: dict[str, Any],
    steps: list[dict[str, Any]],
    *,
    conv_id: str,
    check_step0: bool,
) -> None:
    """Ingest AGY transcript step objects into an incremental accumulator."""
    texts: list[tuple[str, str, str]] = []
    for idx, step in enumerate(steps):
        acc["step_count"] += 1
        ts = _parse_iso_ts(step.get("created_at"))
        if ts > 0:
            if acc["started_at"] == 0.0 or ts < acc["started_at"]:
                acc["started_at"] = ts
            if ts > acc["last_ts"]:
                acc["last_ts"] = ts

        src = str(step.get("source") or "").upper()
        stype = str(step.get("type") or "").upper()
        if step.get("model"):
            acc["model"] = str(step["model"])

        content = str(step.get("content") or "")
        thinking = str(step.get("thinking") or "")

        if check_step0 and idx == 0 and src == "SYSTEM" and "sender=" in content:
            sm = _SUBAGENT_SENDER_RE.search(content)
            if sm and sm.group(1).lower() != conv_id.lower():
                acc["is_subagent"] = True
                acc["parent_session_id"] = f"agy:{sm.group(1)}"

        if src == "USER" or stype in {"USER_INPUT", "USER_MESSAGE"}:
            acc["turn_count"] += 1
            if not acc["title"] and content.strip():
                clean_t = _truncate_title(content, 84)
                if clean_t:
                    acc["title"] = clean_t
            texts.append(("user", stype, content[:2500]))
        elif stype == "PLANNER_RESPONSE":
            in_tok = _safe_nonneg_int(step.get("input_tokens"), 0)
            cache_tok = _safe_nonneg_int(step.get("cache_read_tokens"), 0)
            out_tok = _safe_nonneg_int(step.get("output_tokens"), 0)
            ctx_tok = in_tok + cache_tok
            step_num = _safe_nonneg_int(step.get("step_index"), len(acc["token_series"]))
            if ctx_tok > 0:
                if acc["prev_ctx_tokens"] >= 40_000 and ctx_tok < int(acc["prev_ctx_tokens"] * 0.60):
                    acc["compaction_count"] += 1
                    acc["compaction_steps"].append(step_num)
                acc["prev_ctx_tokens"] = ctx_tok
                acc["current_ctx_tokens"] = ctx_tok
                if ctx_tok > acc["peak_ctx_tokens"]:
                    acc["peak_ctx_tokens"] = ctx_tok
                acc["token_series"].append({
                    "step": step_num,
                    "tokens": ctx_tok,
                    "output": out_tok,
                    "ts": round(ts or acc["last_ts"], 1),
                    "compacted": step_num in acc["compaction_steps"],
                })
                if len(acc["token_series"]) > 120:
                    acc["token_series"] = _downsample_token_series(acc["token_series"], max_points=80)
            if isinstance(step.get("tool_calls"), list):
                acc["explicit_tool_calls"] += len(step["tool_calls"])
                for tc in step["tool_calls"]:
                    texts.append(("tool", "TOOL_CALL", json.dumps(tc, ensure_ascii=False)[:1200]))
            if thinking:
                texts.append(("model", "THINKING", thinking[:1200]))
            if content:
                texts.append(("model", "RESPONSE", content[:1800]))
        elif src == "SYSTEM":
            if "USER_REQUEST" in content:
                acc["turn_count"] += 1
            texts.append(("system", stype, content[:1000]))
        else:
            acc["tool_result_steps"] += 1
            texts.append(("tool", stype, content[:1600]))

    if texts:
        acc["sig_acc"].ingest(texts)


def parse_agy_transcript(transcript_path: Path, *, now: float | None = None, use_cache: bool = True) -> SessionSnapshot | None:
    """Parse an Antigravity (AGY) transcript.jsonl using fingerprint + offset-based incremental tail caching."""
    if not transcript_path.is_file():
        return None
    now_ts = now if now is not None else time.time()
    try:
        st = transcript_path.stat()
        mtime = st.st_mtime
        st_size = st.st_size
        st_ino = st.st_ino
        fp = (st.st_mtime_ns, st_size, st_ino)
    except Exception:
        return None

    cache_key = str(transcript_path)
    with _stripe_lock(cache_key):
        prev_incr: dict[str, Any] | None = None
        if use_cache:
            with _CACHE_LOCK:
                cached = _TRANSCRIPT_CACHE.get(cache_key)
                if cached and cached[0] == fp:
                    _MONITOR_METRICS["cache_hits"] += 1
                    active_now = (now_ts - mtime) <= 900.0
                    if cached[1].is_active == active_now:
                        return cached[1]
                    updated = dataclasses.replace(cached[1], is_active=active_now)
                    _TRANSCRIPT_CACHE[cache_key] = (fp, updated)
                    return updated
                prev_incr = _AGY_INCR_CACHE.get(cache_key)
                _MONITOR_METRICS["cache_misses"] += 1

        conv_id = transcript_path.parent.parent.parent.name or transcript_path.parent.name or "unknown"
        head_sig, ends_nl = _read_file_head_and_tail_nl(transcript_path, st_size)
        acc: dict[str, Any] | None = None
        new_offset = st_size if ends_nl else 0

        # Fast offset-based incremental tail update for live growing append-only JSONL
        if (
            use_cache
            and prev_incr is not None
            and prev_incr["ino"] == st_ino
            and prev_incr["offset"] > 0
            and st_size > prev_incr["offset"]
            and (st_size - prev_incr["offset"]) <= INCR_MAX_DELTA_BYTES
            and head_sig
            and head_sig == prev_incr["head_sig"]
        ):
            delta_steps, next_off = _read_appended_jsonl(transcript_path, prev_incr["offset"], muse_filter=False)
            if next_off >= prev_incr["offset"]:
                acc = prev_incr["state"]
                acc["last_ts"] = max(acc["last_ts"], mtime)
                if delta_steps:
                    _ingest_agy_steps(acc, delta_steps, conv_id=conv_id, check_step0=False)
                new_offset = next_off
                with _CACHE_LOCK:
                    _MONITOR_METRICS["incremental_hits"] += 1

        if acc is None:
            steps = _read_jsonl_window(transcript_path)
            if not steps:
                return None
            # Guard against mid-read file growth so incremental tail never double-counts bytes
            try:
                post_st = transcript_path.stat()
                if post_st.st_size != st_size or post_st.st_ino != st_ino:
                    new_offset = 0
            except OSError:
                new_offset = 0
            acc = {
                "model": "",
                "started_at": 0.0,
                "last_ts": mtime,
                "turn_count": 0,
                "step_count": 0,
                "explicit_tool_calls": 0,
                "tool_result_steps": 0,
                "current_ctx_tokens": 0,
                "peak_ctx_tokens": 0,
                "prev_ctx_tokens": 0,
                "compaction_count": 0,
                "compaction_steps": [],
                "token_series": [],
                "title": "",
                "is_subagent": False,
                "parent_session_id": "",
                "sig_acc": _SignalAccumulator(),
            }
            _ingest_agy_steps(acc, steps, conv_id=conv_id, check_step0=True)

        started_at = acc["started_at"] or mtime
        last_ts = max(acc["last_ts"], mtime)
        duration_min = max(0.25, round((max(last_ts, started_at) - started_at) / 60.0, 2))
        model_final = acc["model"] or "gemini-4-neon-high"
        raw_limit, compaction_ceiling = resolve_model_windows(model_final)
        current_ctx_tokens = acc["current_ctx_tokens"]
        peak_ctx_tokens = acc["peak_ctx_tokens"]
        context_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, compaction_ceiling)), 4)
        raw_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, raw_limit)), 4)

        token_vel, est_min_to_compact, est_turns_to_compact = _compute_sliding_velocity(
            acc["token_series"],
            acc["compaction_steps"],
            compaction_ceiling,
            current_ctx_tokens,
            duration_min,
        )

        signals = acc["sig_acc"].finalize()
        compaction_count = max(acc["compaction_count"], int(signals.get("summary_compactions") or 0))
        title = acc["title"]
        if not title:
            if signals["dominant_entity"]:
                prefix = "AGY Subagent" if acc["is_subagent"] else "AGY"
                title = f"{prefix} · {signals['dominant_entity']}"
            else:
                title = f"AGY Session {conv_id[:8]}"

        token_series_out = _downsample_token_series(list(acc["token_series"]), max_points=28)
        tool_call_count = acc["explicit_tool_calls"] if acc["explicit_tool_calls"] > 0 else acc["tool_result_steps"]

        snap = SessionSnapshot(
            session_id=f"agy:{conv_id}",
            runtime="agy",
            title=title,
            model=model_final,
            is_active=(now_ts - mtime) <= 900.0,
            started_at=round(started_at, 1),
            last_activity_at=round(mtime, 1),
            duration_min=duration_min,
            turn_count=max(acc["turn_count"], 1 if len(token_series_out) >= 1 else 0),
            step_count=acc["step_count"],
            tool_call_count=tool_call_count,
            mutation_count=signals["mutation_count"],
            read_count=signals["read_count"],
            error_count=signals["error_count"],
            current_context_tokens=current_ctx_tokens,
            peak_context_tokens=max(peak_ctx_tokens, current_ctx_tokens),
            compaction_count=compaction_count,
            raw_context_limit=raw_limit,
            compaction_ceiling=compaction_ceiling,
            context_fill_ratio=context_fill_ratio,
            raw_fill_ratio=raw_fill_ratio,
            token_velocity_per_min=token_vel,
            est_minutes_to_compaction=est_min_to_compact,
            est_turns_to_compaction=est_turns_to_compact,
            compression_streaks=0,
            explicit_bot_request=signals["explicit_bot_request"],
            is_subagent=acc["is_subagent"],
            parent_session_id=acc["parent_session_id"],
            dominant_entity=signals["dominant_entity"],
            dominant_entity_type=signals["dominant_entity_type"],
            dominant_share=signals["dominant_share"],
            entity_counts=signals["entity_counts"],
            family_members=signals["family_members"],
            workspace_path=signals["workspace_path"],
            domain=signals["domain"],
            ports=signals["ports"],
            extensions=signals["extensions"],
            key_files=signals["key_files"],
            verified_commands=signals["verified_commands"],
            pitfalls=signals["pitfalls"],
            user_prompts=signals["user_prompts"],
            token_series=token_series_out,
            compaction_steps=list(acc["compaction_steps"]),
            stack_signals=signals["stack_signals"],
            source_path=str(transcript_path),
        )

        if use_cache:
            with _CACHE_LOCK:
                _TRANSCRIPT_CACHE[cache_key] = (fp, snap)
                if head_sig and new_offset > 0:
                    _AGY_INCR_CACHE[cache_key] = {
                        "ino": st_ino,
                        "offset": new_offset,
                        "head_sig": head_sig,
                        "ts": now_ts,
                        "state": acc,
                    }
                    if len(_AGY_INCR_CACHE) > INCR_CACHE_MAX:
                        oldest_i = sorted(_AGY_INCR_CACHE.items(), key=lambda kv: kv[1]["ts"])[:16]
                        for k, _ in oldest_i:
                            _AGY_INCR_CACHE.pop(k, None)
                if len(_TRANSCRIPT_CACHE) > 96:
                    oldest = sorted(_TRANSCRIPT_CACHE.items(), key=lambda kv: kv[1][0][0])[:32]
                    for k, _ in oldest:
                        _TRANSCRIPT_CACHE.pop(k, None)
        return snap


def scan_agy_sessions(
    *,
    brain_root: Path = AGY_BRAIN_ROOT,
    limit: int = 12,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    """Fast os.scandir() + directory-index cached scanner for AGY transcripts (<5ms warm)."""
    if not brain_root.is_dir():
        return []
    now = time.time()
    root_key = str(brain_root)
    cold_cutoff = (now - max_age_sec - 3600.0) if max_age_sec > 0 else 0.0

    with _CACHE_LOCK:
        idx_state = _AGY_DIR_INDEX.get(root_key)
        if idx_state is None:
            idx_state = {"last_full_sweep": 0.0, "entries": {}}
            _AGY_DIR_INDEX[root_key] = idx_state
        full_sweep = (now - float(idx_state["last_full_sweep"])) >= AGY_FULL_SWEEP_INTERVAL_SEC
        cached_entries: dict[str, tuple[float, bool]] = dict(idx_state["entries"])

    updated_entries: dict[str, tuple[float, bool]] = {}
    candidates: list[tuple[float, str]] = []
    suffix = "/.system_generated/logs/transcript.jsonl"

    try:
        with os.scandir(brain_root) as it:
            for entry in it:
                name = entry.name
                prev = cached_entries.get(name)
                # Skip statting known cold directories (keep checking empty dirs so newly written transcripts appear immediately)
                if not full_sweep and prev is not None:
                    prev_mtime, prev_has = prev
                    if prev_has and cold_cutoff > 0 and prev_mtime < cold_cutoff:
                        updated_entries[name] = prev
                        continue
                if not entry.is_dir(follow_symlinks=False):
                    continue
                tp_str = entry.path + suffix
                try:
                    st = os.stat(tp_str)
                except OSError:
                    updated_entries[name] = (0.0, False)
                    continue
                mtime = st.st_mtime
                updated_entries[name] = (mtime, True)
                if max_age_sec > 0 and (now - mtime) > max_age_sec:
                    continue
                candidates.append((mtime, tp_str))
    except OSError:
        return []

    with _CACHE_LOCK:
        if len(_AGY_DIR_INDEX) >= DIR_INDEX_MAX and root_key not in _AGY_DIR_INDEX:
            oldest_k = min(_AGY_DIR_INDEX.keys(), key=lambda k: float(_AGY_DIR_INDEX[k].get("last_full_sweep") or 0.0))
            _AGY_DIR_INDEX.pop(oldest_k, None)
        _AGY_DIR_INDEX[root_key] = {
            "last_full_sweep": now if full_sweep else float(idx_state["last_full_sweep"]),
            "entries": updated_entries,
        }

    candidates.sort(key=lambda item: item[0], reverse=True)
    out: list[SessionSnapshot] = []
    for _, tp_str in candidates[: max(0, int(limit))]:
        snap = parse_agy_transcript(Path(tp_str), now=now)
        if snap is not None:
            out.append(snap)

    # Roll up AGY subagent_count onto parent AGY snapshots
    sub_counts: Counter[str] = Counter()
    for snap in out:
        if snap.is_subagent and snap.parent_session_id:
            sub_counts[snap.parent_session_id] += 1
    if sub_counts:
        for i, snap in enumerate(out):
            if snap.session_id in sub_counts:
                out[i] = dataclasses.replace(snap, subagent_count=sub_counts[snap.session_id])
    return out


def _scan_hermes_db(
    *,
    db_path: Path,
    limit: int = 6,
    max_age_sec: float = 86_400.0,
    profile_name: str = "",
) -> list[SessionSnapshot]:
    """Read recent sessions from a single Hermes SQLite state.db safely in read-only mode with WAL-aware caching."""
    if not db_path.is_file() or limit <= 0:
        return []
    now = time.time()
    try:
        st = db_path.stat()
        wal = db_path.with_name(db_path.name + "-wal")
        wal_st = wal.stat() if wal.is_file() else None
        wal_sig = (wal_st.st_mtime_ns, wal_st.st_size) if wal_st is not None else (0, 0)
        sig = (st.st_mtime_ns, st.st_size, st.st_ino, wal_sig)
    except OSError:
        return []

    cache_key = (str(db_path), int(limit), float(max_age_sec))
    last_good_snaps: list[SessionSnapshot] = []
    with _CACHE_LOCK:
        entry = _HERMES_CACHE.get(cache_key)
        if entry is not None:
            last_good_snaps = list(entry["snapshots"])
            if entry["sig"] == sig:
                _MONITOR_METRICS["cache_hits"] += 1
                return [
                    dataclasses.replace(
                        s,
                        is_active=(s.is_active and (now - s.last_activity_at) <= 1800.0),
                    )
                    for s in last_good_snaps
                ]
        _MONITOR_METRICS["cache_misses"] += 1

    out: list[SessionSnapshot] = []
    conn: sqlite3.Connection | None = None
    try:
        uri = f"{db_path.resolve().as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=2.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 2000")

        sess_cols = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
        if "id" not in sess_cols:
            return []

        def _col(name: str, fallback_sql: str) -> str:
            return name if name in sess_cols else f"{fallback_sql} AS {name}"

        where_clauses: list[str] = []
        if "archived" in sess_cols:
            where_clauses.append("COALESCE(archived, 0) = 0")
        if "hidden" in sess_cols:
            where_clauses.append("COALESCE(hidden, 0) = 0")
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        order_expr = "COALESCE(last_activity_at, started_at)" if "last_activity_at" in sess_cols else _col("started_at", "0")
        if "last_activity_at" not in sess_cols and "started_at" not in sess_cols:
            order_expr = "rowid"

        fetch_limit = max(limit * 4, 24)
        select_cols = ", ".join([
            "id",
            _col("title", "''"),
            _col("model", "''"),
            _col("cwd", "''"),
            _col("git_repo_root", "''"),
            _col("started_at", "0"),
            _col("ended_at", "NULL"),
            _col("last_activity_at", "started_at" if "started_at" in sess_cols else "0"),
            _col("message_count", "0"),
            _col("tool_call_count", "0"),
            _col("input_tokens", "0"),
            _col("output_tokens", "0"),
            _col("cache_read_tokens", "0"),
            _col("api_call_count", "0"),
            _col("compression_fallback_streak", "0"),
            _col("compression_overload_streak", "0"),
            _col("parent_session_id", "''"),
            _col("source", "''"),
        ])
        # Schema-driven column projection (identifiers are hardcoded literals above, not user input)
        sess_query = " ".join(p for p in ("SELECT", select_cols, "FROM sessions", where_sql, "ORDER BY", order_expr, "DESC LIMIT ?") if p)
        rows = conn.execute(sess_query, (fetch_limit,)).fetchall()

        # Check messages table columns safely
        msg_cols: set[str] = set()
        try:
            msg_cols = {row["name"] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
        except Exception:
            msg_cols = set()
        has_messages = "session_id" in msg_cols and "content" in msg_cols
        has_compacted_col = "compacted" in msg_cols

        # Pre-filter rows by age & prioritize primaries BEFORE querying messages table (cuts SQLite I/O 4x)
        primary_rows: list[Any] = []
        subagent_rows: list[Any] = []
        sub_counts: Counter[str] = Counter()
        for r in rows:
            last_ts = _parse_iso_ts(r["last_activity_at"]) or _parse_iso_ts(r["started_at"]) or 0.0
            if max_age_sec > 0 and last_ts > 0 and (now - last_ts) > max_age_sec:
                continue
            raw_title = str(r["title"] or "")
            parent_sid = str(r["parent_session_id"] or "").strip()
            src_val = str(r["source"] or "").strip().lower()
            is_sub = bool(parent_sid or src_val == "subagent" or raw_title.strip().lower().startswith("subagent:"))
            if is_sub:
                if parent_sid:
                    p_key = f"hermes:{profile_name}:{parent_sid}" if (profile_name and profile_name != "main") else f"hermes:{parent_sid}"
                    sub_counts[p_key] += 1
                subagent_rows.append((r, True))
            else:
                primary_rows.append((r, False))

        selected_rows = primary_rows[:limit]
        if len(selected_rows) < limit:
            selected_rows.extend(subagent_rows[: max(0, limit - len(selected_rows))])

        # Batch message stats in one query for only the selected sessions
        msg_stats: dict[str, tuple[int, int]] = {}
        if has_messages and selected_rows:
            sids = [str(r["id"]) for r, _ in selected_rows]
            placeholders = ",".join("?" for _ in sids)
            try:
                if has_compacted_col:
                    agg_sql = "".join((
                        "SELECT session_id,",
                        " SUM(CASE WHEN COALESCE(compacted, 0) != 0 THEN 1 ELSE 0 END) AS comp_n,",
                        " SUM(CASE WHEN COALESCE(compacted, 0) = 0 THEN LENGTH(COALESCE(content, '')) ELSE 0 END) AS act_len",
                        " FROM messages WHERE session_id IN (",
                        placeholders,
                        ") GROUP BY session_id",
                    ))
                    agg_rows = conn.execute(agg_sql, sids).fetchall()
                    for ar in agg_rows:
                        msg_stats[str(ar["session_id"])] = (int(ar["comp_n"] or 0), int(ar["act_len"] or 0))
                else:
                    agg_sql = "".join((
                        "SELECT session_id, SUM(LENGTH(COALESCE(content, ''))) AS act_len",
                        " FROM messages WHERE session_id IN (",
                        placeholders,
                        ") GROUP BY session_id",
                    ))
                    agg_rows = conn.execute(agg_sql, sids).fetchall()
                    for ar in agg_rows:
                        msg_stats[str(ar["session_id"])] = (0, int(ar["act_len"] or 0))
            except Exception:
                pass

        primaries: list[SessionSnapshot] = []
        subagents: list[SessionSnapshot] = []

        for r, is_subagent in selected_rows:
            last_ts = _parse_iso_ts(r["last_activity_at"]) or _parse_iso_ts(r["started_at"]) or 0.0
            sid = str(r["id"])
            started_at = _parse_iso_ts(r["started_at"]) or last_ts or now
            model = str(r["model"] or "deepseek/deepseek-v4.1-flash")
            raw_limit, compaction_ceiling = resolve_model_windows(model)
            in_tok = _safe_nonneg_int(r["input_tokens"], 0)
            cache_tok = _safe_nonneg_int(r["cache_read_tokens"], 0)
            api_calls = _safe_nonneg_int(r["api_call_count"], 0)
            msg_count = max(1, _safe_nonneg_int(r["message_count"], 1))
            turn_est = max(1, msg_count // 2)

            raw_title = str(r["title"] or "")
            parent_sid = str(r["parent_session_id"] or "").strip()

            texts: list[tuple[str, str, str]] = []
            anchored_ws: list[str] = []
            if r["git_repo_root"]:
                anchored_ws.append(str(r["git_repo_root"]))
                texts.append(("tool", "GIT", str(r["git_repo_root"])))
            if r["cwd"]:
                anchored_ws.append(str(r["cwd"]))
                texts.append(("tool", "CWD", str(r["cwd"])))
            if raw_title:
                texts.append(("user", "TITLE", raw_title))

            compacted_msgs, active_chars = msg_stats.get(sid, (0, 0))
            if has_messages:
                try:
                    msg_rows = conn.execute(
                        "SELECT role, content FROM messages WHERE session_id = ? ORDER BY id DESC LIMIT 18",
                        (sid,),
                    ).fetchall()
                    for mr in reversed(msg_rows):
                        mrole = str(mr["role"] or "assistant").lower()
                        mapped = "user" if mrole == "user" else ("tool" if mrole == "tool" else "model")
                        texts.append((mapped, mrole.upper(), str(mr["content"] or "")[:1500]))
                except Exception:
                    pass

            # Smooth, continuous per-call active context estimate (eliminates ~200x discontinuity!)
            # Hermes stores cumulative input_tokens + cache_read_tokens summed across api_call_count calls.
            total_prompt_tok = in_tok + cache_tok
            text_est_ctx = int(active_chars / 3.8) if active_chars > 0 else 0
            if api_calls > 0 and total_prompt_tok > 0:
                per_call_ctx = int(total_prompt_tok / api_calls)
                est_ctx = min(raw_limit, max(text_est_ctx, per_call_ctx))
            elif total_prompt_tok > 0:
                divisor = max(1, turn_est)
                est_ctx = min(raw_limit, max(text_est_ctx, int(total_prompt_tok / divisor)))
            else:
                est_ctx = min(raw_limit, text_est_ctx)

            signals = _extract_signals_from_texts(texts, anchored_workspaces=anchored_ws)
            duration_min = max(0.5, round((max(last_ts, started_at) - started_at) / 60.0, 2))
            fill = round(min(1.0, est_ctx / max(1, compaction_ceiling)), 4)
            raw_fill = round(min(1.0, est_ctx / max(1, raw_limit)), 4)
            vel = round(est_ctx / duration_min, 1) if est_ctx > 0 else 0.0
            rem = max(0, compaction_ceiling - est_ctx)
            est_min = round(rem / vel, 1) if vel > 100 else None
            streaks = _safe_nonneg_int(r["compression_fallback_streak"], 0) + _safe_nonneg_int(r["compression_overload_streak"], 0)
            real_compactions = (1 if compacted_msgs > 0 else 0) + (1 if compacted_msgs >= 20 else 0)
            compaction_count = max(real_compactions, streaks, int(signals.get("summary_compactions") or 0))
            clean_title = _truncate_title(raw_title, 84) or f"Hermes · {signals['dominant_entity'] or sid[:8]}"

            if est_ctx > 0:
                t_series = [
                    {"step": 1, "tokens": max(1, int(est_ctx * 0.45)), "output": 0, "ts": started_at, "compacted": False},
                    {"step": msg_count, "tokens": est_ctx, "output": _safe_nonneg_int(r["output_tokens"], 0), "ts": last_ts, "compacted": compaction_count > 0},
                ]
            else:
                t_series = []

            full_sid = f"hermes:{profile_name}:{sid}" if profile_name else f"hermes:{sid}"
            full_parent = (f"hermes:{profile_name}:{parent_sid}" if profile_name else f"hermes:{parent_sid}") if parent_sid else ""
            titled = f"[{profile_name}] {clean_title}" if (profile_name and not clean_title.startswith(f"[{profile_name}]")) else clean_title
            snap = SessionSnapshot(
                session_id=full_sid,
                runtime="hermes",
                title=titled,
                model=model,
                is_active=(r["ended_at"] is None and (now - last_ts) <= 1800.0),
                started_at=round(started_at, 1),
                last_activity_at=round(last_ts, 1),
                duration_min=duration_min,
                turn_count=turn_est,
                step_count=msg_count,
                tool_call_count=_safe_nonneg_int(r["tool_call_count"], 0),
                mutation_count=signals["mutation_count"],
                read_count=signals["read_count"],
                error_count=signals["error_count"],
                current_context_tokens=est_ctx,
                peak_context_tokens=max(est_ctx, int(compaction_ceiling * 0.78) if compacted_msgs > 0 else est_ctx),
                compaction_count=compaction_count,
                raw_context_limit=raw_limit,
                compaction_ceiling=compaction_ceiling,
                context_fill_ratio=fill,
                raw_fill_ratio=raw_fill,
                token_velocity_per_min=vel,
                est_minutes_to_compaction=est_min,
                est_turns_to_compaction=round(rem / max(2500, est_ctx / max(1, msg_count)), 1) if est_ctx > 0 else None,
                compression_streaks=streaks,
                is_subagent=is_subagent,
                parent_session_id=full_parent,
                explicit_bot_request=signals["explicit_bot_request"],
                dominant_entity=signals["dominant_entity"],
                dominant_entity_type=signals["dominant_entity_type"],
                dominant_share=signals["dominant_share"],
                entity_counts=signals["entity_counts"],
                family_members=signals["family_members"],
                workspace_path=signals["workspace_path"] or str(r["git_repo_root"] or r["cwd"] or ""),
                domain=signals["domain"],
                ports=signals["ports"],
                extensions=signals["extensions"],
                key_files=signals["key_files"],
                verified_commands=signals["verified_commands"],
                pitfalls=signals["pitfalls"],
                user_prompts=signals["user_prompts"],
                token_series=t_series,
                stack_signals=signals["stack_signals"],
                source_path=str(db_path),
            )
            if is_subagent:
                subagents.append(snap)
            else:
                primaries.append(snap)

        # Roll up subagent_count onto primary Hermes sessions & prevent subagents crowding out primaries
        for i, ps in enumerate(primaries):
            if ps.session_id in sub_counts:
                primaries[i] = dataclasses.replace(ps, subagent_count=sub_counts[ps.session_id])

        out = primaries[:limit]
        remaining_slots = max(0, limit - len(out))
        if remaining_slots > 0:
            out.extend(subagents[:remaining_slots])
    except sqlite3.OperationalError:
        # On transient WAL lock contention, return last-good cached snapshots rather than dropping to []
        return [
            dataclasses.replace(s, is_active=(s.is_active and (now - s.last_activity_at) <= 1800.0))
            for s in last_good_snaps
        ]
    except Exception:
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    with _CACHE_LOCK:
        if len(_HERMES_CACHE) >= HERMES_CACHE_MAX and cache_key not in _HERMES_CACHE:
            oldest_k = min(_HERMES_CACHE.keys(), key=lambda k: float(_HERMES_CACHE[k]["fetched_at"]))
            _HERMES_CACHE.pop(oldest_k, None)
        _HERMES_CACHE[cache_key] = {"sig": sig, "fetched_at": now, "snapshots": list(out)}
    return [dataclasses.replace(s) for s in out]


def discover_hermes_profile_dbs(
    profiles_root: Path = HERMES_PROFILES_ROOT,
    *,
    max_age_sec: float = 86_400.0,
) -> list[tuple[str, Path]]:
    """Discover recently active ~/.hermes/profiles/<profile>/state.db databases cleanly."""
    if not profiles_root.is_dir():
        return []
    now = time.time()
    found: list[tuple[float, str, Path]] = []
    try:
        with os.scandir(profiles_root) as it:
            for entry in it:
                if not entry.is_dir(follow_symlinks=False) or entry.name.startswith("."):
                    continue
                cand = Path(entry.path) / "state.db"
                if not cand.is_file():
                    continue
                try:
                    mtime = cand.stat().st_mtime
                    wal = cand.with_name("state.db-wal")
                    if wal.is_file():
                        mtime = max(mtime, wal.stat().st_mtime)
                except OSError:
                    continue
                if max_age_sec > 0 and (now - mtime) > max_age_sec:
                    continue
                found.append((mtime, entry.name, cand))
    except OSError:
        return []
    found.sort(key=lambda item: item[0], reverse=True)
    return [(name, p) for _, name, p in found]


def scan_hermes_sessions(
    *,
    db_path: Path = HERMES_DB_PATH,
    profiles_root: Path | None = None,
    include_profiles: bool = True,
    limit: int = 6,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    """Read recent Hermes Agent sessions across main state.db AND active ~/.hermes/profiles/*/state.db."""
    if limit <= 0:
        return []
    all_snaps: list[SessionSnapshot] = []
    if db_path.is_file():
        all_snaps.extend(_scan_hermes_db(db_path=db_path, limit=limit, max_age_sec=max_age_sec, profile_name=""))

    # Only scan profiles automatically when using default HERMES_DB_PATH or an explicit profiles_root
    eff_profiles = profiles_root if profiles_root is not None else (HERMES_PROFILES_ROOT if include_profiles and db_path == HERMES_DB_PATH else None)
    if include_profiles and eff_profiles is not None and eff_profiles.is_dir():
        disc_profiles = discover_hermes_profile_dbs(eff_profiles, max_age_sec=max_age_sec)
        max_profs = len(disc_profiles) if limit >= 50 else 6
        per_prof_lim = max(4, min(limit, max(20, limit // max(1, len(disc_profiles))))) if limit >= 50 else max(2, min(limit, 4))
        for prof_name, prof_db in disc_profiles[:max_profs]:
            if prof_db.resolve() == db_path.resolve():
                continue
            all_snaps.extend(
                _scan_hermes_db(db_path=prof_db, limit=per_prof_lim, max_age_sec=max_age_sec, profile_name=prof_name)
            )

    if len(all_snaps) <= limit:
        all_snaps.sort(key=lambda s: (0 if not s.is_subagent else 1, -s.last_activity_at))
        return all_snaps

    primaries = [s for s in all_snaps if not s.is_subagent]
    subagents = [s for s in all_snaps if s.is_subagent]
    primaries.sort(key=lambda s: s.last_activity_at, reverse=True)
    subagents.sort(key=lambda s: s.last_activity_at, reverse=True)
    merged = primaries[:limit]
    if len(merged) < limit:
        merged.extend(subagents[: limit - len(merged)])
    return merged


def _parse_muse_ts(raw: Any) -> float:
    """Convert Meta Muse Code `recorded_at` microsecond/millisecond/second or ISO timestamp to epoch seconds."""
    if isinstance(raw, (int, float)):
        val = float(raw)
        if val > 1e14:
            return val / 1_000_000.0
        if val > 1e11:
            return val / 1_000.0
        return val
    return _parse_iso_ts(raw)


def _load_muse_tui_history(
    tui_history_path: Path = MUSE_TUI_HISTORY_PATH,
    *,
    use_cache: bool = True,
) -> tuple[dict[str, list[str]], dict[str, str]]:
    """Load ~/.local/share/muse/tui-history.jsonl using bounded tail read & fingerprint caching."""
    if not tui_history_path.is_file():
        return {}, {}
    try:
        st = tui_history_path.stat()
        sig = (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return {}, {}

    path_key = str(tui_history_path)
    if use_cache:
        with _CACHE_LOCK:
            if _MUSE_TUI_CACHE["path"] == path_key and _MUSE_TUI_CACHE["sig"] == sig:
                _MONITOR_METRICS["cache_hits"] += 1
                return (
                    {k: list(v) for k, v in _MUSE_TUI_CACHE["prompts"].items()},
                    dict(_MUSE_TUI_CACHE["projects"]),
                )
            _MONITOR_METRICS["cache_misses"] += 1

    prompts_by_session: dict[str, list[str]] = {}
    project_by_session: dict[str, str] = {}
    try:
        size = st.st_size
        if size <= MUSE_TUI_MAX_BYTES:
            raw_lines = tui_history_path.read_text(encoding="utf-8", errors="replace").splitlines()
        else:
            with tui_history_path.open("rb") as fh:
                fh.seek(max(0, size - MUSE_TUI_MAX_BYTES))
                raw_lines = fh.read().decode("utf-8", errors="replace").splitlines()[1:]
    except OSError:
        return {}, {}

    pending_prompt: str | None = None
    for line in raw_lines:
        clean = line.strip()
        if not clean:
            continue
        try:
            val = json.loads(clean)
        except Exception:
            continue
        if isinstance(val, str):
            pending_prompt = val.strip()
        elif isinstance(val, dict):
            sid = str(val.get("session") or "").strip()
            proj = str(val.get("project") or "").strip()
            if sid:
                if proj:
                    project_by_session[sid] = proj
                if pending_prompt:
                    prompts_by_session.setdefault(sid, []).append(pending_prompt)
            pending_prompt = None

    trimmed_prompts = {sid: plist[-16:] for sid, plist in prompts_by_session.items()}

    if use_cache:
        with _CACHE_LOCK:
            _MUSE_TUI_CACHE["path"] = path_key
            _MUSE_TUI_CACHE["sig"] = sig
            _MUSE_TUI_CACHE["prompts"] = {k: list(v) for k, v in trimmed_prompts.items()}
            _MUSE_TUI_CACHE["projects"] = dict(project_by_session)

    return trimmed_prompts, project_by_session


_MUSE_PID_RE = re.compile(r"\bpid=(\d+)")


def _is_live_muse_pid(pid: int | None) -> bool:
    if not pid or pid <= 0:
        return False
    proc_cmd = Path(f"/proc/{pid}/cmdline")
    if not proc_cmd.exists():
        return False
    try:
        cmdline = proc_cmd.read_bytes().replace(b"\x00", b" ").decode("utf-8", errors="replace").lower()
        return "muse" in cmdline
    except OSError:
        return False


def _load_muse_runtime_meta(runtime_root: Path = MUSE_RUNTIME_SESSIONS_ROOT) -> dict[str, dict[str, Any]]:
    """Read active Meta Muse Code runtime socket descriptors using os.scandir() + per-file mtime/size signature caching."""
    live: dict[str, dict[str, Any]] = {}
    if not runtime_root.is_dir():
        return live
    root_key = str(runtime_root)
    file_entries: list[tuple[str, str, int, int]] = []
    try:
        with os.scandir(runtime_root) as it:
            for entry in it:
                if not entry.name.endswith(".json") or not entry.is_file():
                    continue
                try:
                    st = entry.stat()
                except OSError:
                    continue
                file_entries.append((entry.name, entry.path, st.st_mtime_ns, st.st_size))
    except OSError:
        return live
    file_entries.sort(key=lambda item: item[0])
    files_sig = tuple((name, mtime_ns, size) for name, _, mtime_ns, size in file_entries)

    parsed_items: dict[str, tuple[dict[str, Any], int | None]] | None = None
    with _CACHE_LOCK:
        if _MUSE_RUNTIME_CACHE["root"] == root_key and _MUSE_RUNTIME_CACHE["sig"] == files_sig:
            parsed_items = dict(_MUSE_RUNTIME_CACHE["items"])

    if parsed_items is None:
        parsed_items = {}
        for _, fpath, _, _ in file_entries:
            try:
                with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                    meta = json.load(fh)
            except Exception:
                continue
            if not isinstance(meta, dict):
                continue
            sid = str(meta.get("session_id") or "").strip()
            if not sid:
                continue
            hint = str(meta.get("process_generation_hint") or "")
            pm = _MUSE_PID_RE.search(hint)
            pid = int(pm.group(1)) if pm else None
            parsed_items[sid] = (meta, pid)
        with _CACHE_LOCK:
            _MUSE_RUNTIME_CACHE["root"] = root_key
            _MUSE_RUNTIME_CACHE["sig"] = files_sig
            _MUSE_RUNTIME_CACHE["items"] = dict(parsed_items)

    for sid, (meta, pid) in parsed_items.items():
        pid_alive = _is_live_muse_pid(pid)
        live[sid] = {
            **meta,
            "pid": pid if pid_alive else None,
            "pid_alive": pid_alive,
        }
    return live


_MUSE_HIGH_SIGNAL_TOKENS = (
    '"runtime.session.metadata"',
    '"runtime.session.route_facts"',
    '"run.model.configured"',
    '"runtime.model_reconfigure.completed"',
    '"runtime.user_intent.accepted"',
    '"subagent.control.child_session_bound"',
    '"subagent.control.spawn_accepted"',
    '"model_completed"',
    '"assistant_tool_calls_committed"',
    '"tool_result_batch_committed"',
    '"assistant_message_committed"',
    '"reasoning_summary_committed"',
    '"todo_snapshot_updated"',
    '"goal_usage_attribution"',
    '"started"',
    '"failed"',
    '"terminal"',
    '"compaction',
    '"context_compacted"',
    '"context_truncated"',
)


def _read_muse_jsonl_window(
    path: Path,
    *,
    head_bytes: int = 96_000,
    tail_bytes: int = 960_000,
    max_events: int = 260,
) -> list[dict[str, Any]]:
    """
    Safely read high-signal events from a Meta Muse Code session.jsonl (1 KB to 1+ GB).
    Preserves line 0, never drops model_completed events containing encrypted_content,
    and skips streaming reasoning_summary_delta noise.
    """
    try:
        size = path.stat().st_size
        if size <= (head_bytes + tail_bytes):
            raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        else:
            with path.open("rb") as fh:
                first_line = fh.readline(256_000)
                rest_head = fh.read(head_bytes)
                fh.seek(max(0, size - tail_bytes))
                tail_raw = fh.read()
            head_lines: list[str] = []
            if first_line:
                head_lines.append(first_line.decode("utf-8", errors="replace").rstrip("\r\n"))
            if rest_head:
                extra = rest_head.decode("utf-8", errors="replace").splitlines()
                if len(extra) > 1:
                    head_lines.extend(extra[:-1])
            tail_lines = tail_raw.decode("utf-8", errors="replace").splitlines()[1:]
            raw_lines = head_lines + tail_lines
    except Exception:
        return []

    filtered: list[str] = []
    for ln in raw_lines:
        s = ln.lstrip()
        if not s or s[0] != "{":
            continue
        if '"reasoning_summary_delta"' in s:
            continue
        # Never drop model_completed even if it carries encrypted_content reasoning payloads
        if '"encrypted_content"' in s and '"model_completed"' not in s:
            continue
        if any(tok in s for tok in _MUSE_HIGH_SIGNAL_TOKENS):
            filtered.append(s)

    if len(filtered) > max_events:
        filtered = filtered[:32] + filtered[-(max_events - 32):]

    parsed: list[dict[str, Any]] = []
    for ln in filtered:
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                parsed.append(obj)
        except Exception:
            continue
    return parsed


def _is_muse_slash_cmd(prompt: str) -> bool:
    s = (prompt or "").strip()
    return s.startswith("/") and len(s.split()) <= 2


def _ingest_muse_events(acc: dict[str, Any], events: list[dict[str, Any]]) -> None:
    """Ingest Meta Muse Code JSONL event objects into an incremental accumulator."""
    texts: list[tuple[str, str, str]] = []
    home_str = str(Path.home())
    for idx, rec in enumerate(events):
        acc["event_count"] += 1
        ts = _parse_muse_ts(rec.get("recorded_at") or rec.get("timestamp") or rec.get("created_at"))
        if ts > 0:
            if acc["started_at"] == 0.0 or ts < acc["started_at"]:
                acc["started_at"] = ts
            if ts > acc["last_ts"]:
                acc["last_ts"] = ts

        ptype = str(rec.get("payload_type") or "")
        payload = rec.get("payload")
        if not isinstance(payload, dict):
            continue

        if ptype == "runtime.session.metadata":
            md = payload.get("record") or {}
            if isinstance(md, dict):
                if md.get("model_id"):
                    acc["model"] = str(md["model_id"])
                ws = str(md.get("workspace_root") or "").strip()
                if ws and ws != home_str:
                    acc["workspace_hint"] = ws
                    acc["sig_acc"].anchor_workspace(ws)
                    texts.append(("tool", "WORKSPACE", ws))
            continue

        if ptype == "runtime.session.route_facts":
            rf = payload.get("record") or {}
            if isinstance(rf, dict):
                cwd = str(rf.get("cwd") or "").strip()
                if cwd and cwd != home_str:
                    acc["workspace_hint"] = acc["workspace_hint"] or cwd
                    acc["sig_acc"].anchor_workspace(cwd)
                    texts.append(("tool", "CWD", cwd))
            continue

        if ptype == "run.model.configured":
            rm = payload.get("record") or {}
            if isinstance(rm, dict) and rm.get("model_id"):
                acc["model"] = str(rm["model_id"])
            continue

        if ptype == "runtime.model_reconfigure.completed":
            mr = payload.get("record") or {}
            eff = mr.get("effective") if isinstance(mr, dict) else None
            if isinstance(eff, dict) and eff.get("model_id"):
                acc["model"] = str(eff["model_id"])
            continue

        if ptype == "runtime.user_intent.accepted":
            acc["turn_count"] += 1
            blocks = payload.get("refill_blocks") or []
            for blk in blocks:
                if isinstance(blk, dict) and blk.get("text"):
                    ptxt = str(blk["text"]).strip()
                    if ptxt and not _is_muse_slash_cmd(ptxt):
                        acc["event_prompts"].append(ptxt)
                        if len(acc["event_prompts"]) > 24:
                            acc["event_prompts"] = acc["event_prompts"][:2] + acc["event_prompts"][-10:]
                        texts.append(("user", "USER_INTENT", ptxt[:2400]))
            continue

        if ptype in {"subagent.control.child_session_bound", "subagent.control.spawn_accepted"}:
            srec = payload.get("record") or {}
            if isinstance(srec, dict):
                cid = str(srec.get("child_session_id") or srec.get("subagent_id") or f"sub-{acc['event_count']}-{idx}")
                acc["observed_subagents"].add(cid)
            continue

        ev = payload.get("event")
        if not isinstance(ev, dict):
            continue
        kind = str(ev.get("kind") or "")
        kind_low = kind.lower()

        if kind_low in {"compaction_completed", "context_compacted", "context_truncated"} or (
            "compact" in kind_low and "started" not in kind_low and "tool" not in kind_low
        ):
            if not acc["pending_compaction_marker"]:
                acc["compaction_count"] += 1
                acc["pending_compaction_marker"] = True

        if kind == "started" and ev.get("prompt"):
            ptxt = str(ev["prompt"]).strip()
            if ptxt.startswith("Workflow child completion protocol:"):
                acc["is_subagent"] = True
            elif ptxt and not _is_muse_slash_cmd(ptxt):
                if not acc["event_prompts"] or acc["event_prompts"][-1] != ptxt:
                    acc["turn_count"] += 1
                    acc["event_prompts"].append(ptxt)
                    texts.append(("user", "STARTED_PROMPT", ptxt[:2400]))

        elif kind == "model_completed":
            if ev.get("model"):
                acc["model"] = str(ev["model"])
            usage = ev.get("usage") if isinstance(ev.get("usage"), dict) else {}
            in_tok = _safe_nonneg_int(usage.get("input_tokens"), 0)
            est_tok = _safe_nonneg_int(ev.get("estimated_prompt_tokens"), 0)
            cache_tok = _safe_nonneg_int(usage.get("cache_read_tokens") or usage.get("cached_tokens"), 0)
            out_tok = _safe_nonneg_int(usage.get("output_tokens"), 0)
            ctx_tok = max(in_tok, est_tok, cache_tok)
            step_num = _safe_nonneg_int(rec.get("sequence"), len(acc["token_series"]) + 1)
            if ctx_tok > 0:
                compacted_here = False
                if acc["pending_compaction_marker"]:
                    compacted_here = True
                    acc["compaction_steps"].append(step_num)
                    acc["pending_compaction_marker"] = False
                elif acc["prev_ctx_tokens"] >= 40_000 and ctx_tok < int(acc["prev_ctx_tokens"] * 0.60):
                    acc["compaction_count"] += 1
                    acc["compaction_steps"].append(step_num)
                    compacted_here = True
                acc["prev_ctx_tokens"] = ctx_tok
                acc["current_ctx_tokens"] = ctx_tok
                if ctx_tok > acc["peak_ctx_tokens"]:
                    acc["peak_ctx_tokens"] = ctx_tok
                acc["token_series"].append({
                    "step": step_num,
                    "tokens": ctx_tok,
                    "output": out_tok,
                    "ts": round(ts or acc["last_ts"], 1),
                    "compacted": compacted_here,
                })
                if len(acc["token_series"]) > 120:
                    acc["token_series"] = _downsample_token_series(acc["token_series"], max_points=80)

        elif kind == "goal_usage_attribution":
            raw_grec = ev.get("record")
            grec: dict[str, Any] = raw_grec if isinstance(raw_grec, dict) else {}
            raw_owner = grec.get("owner")
            owner: dict[str, Any] = raw_owner if isinstance(raw_owner, dict) else {}
            owner_type = str(owner.get("owner_type") or "")
            if owner_type == "workflow_child":
                acc["is_subagent"] = True
            if owner_type == "main_root" or (acc["is_subagent"] and owner_type == "workflow_child"):
                raw_qty = grec.get("quantity")
                qty: dict[str, Any] = raw_qty if isinstance(raw_qty, dict) else {}
                q_in = _safe_nonneg_int(qty.get("input_tokens"), 0)
                if q_in > acc["fallback_ctx_tokens"]:
                    acc["fallback_ctx_tokens"] = q_in

        elif kind == "assistant_tool_calls_committed":
            tcalls = ev.get("tool_calls") or []
            if isinstance(tcalls, list):
                acc["tool_call_count"] += len(tcalls)
                for tc in tcalls:
                    if not isinstance(tc, dict):
                        continue
                    tname = str(tc.get("name") or "tool")
                    tname_low = tname.lower()
                    targs = str(tc.get("args") or "")
                    if any(mk in tname_low for mk in _MUSE_MUTATION_TOOLS):
                        acc["muse_mutations"] += 1
                    elif any(rk in tname_low for rk in ("read", "list", "glob", "grep", "search", "view", "find")):
                        acc["muse_reads"] += 1
                    elif any(mk in targs.lower() for mk in _MUSE_BUILD_MUTATION_ARGS):
                        acc["muse_mutations"] += 1
                    texts.append(("tool", "TOOL_CALL", f"{tname}: {targs}"[:1400]))

        elif kind == "tool_result_batch_committed":
            results = ev.get("results") or []
            if isinstance(results, list):
                for res in results:
                    if not isinstance(res, dict):
                        continue
                    est_p = _safe_nonneg_int(res.get("estimated_prompt_tokens"), 0)
                    if est_p > acc["fallback_ctx_tokens"]:
                        acc["fallback_ctx_tokens"] = est_p
                    rtxt = str(res.get("text") or "").strip()
                    if rtxt:
                        texts.append(("tool", "TOOL_RESULT", rtxt[:1600]))

        elif kind == "assistant_message_committed":
            atxt = str(ev.get("text") or "").strip()
            if atxt:
                texts.append(("model", "RESPONSE", atxt[:1800]))

        elif kind == "reasoning_summary_committed":
            rtxt = str(ev.get("text") or "").strip()
            if rtxt:
                texts.append(("model", "THINKING", rtxt[:800]))

        elif kind == "todo_snapshot_updated":
            items = ev.get("items") or []
            if isinstance(items, list):
                todo_txt = " | ".join(str(it.get("text") or "") for it in items[:8] if isinstance(it, dict) and it.get("text"))
                if todo_txt:
                    texts.append(("model", "TODOS", todo_txt[:1000]))

        elif kind == "failed" or str(ev.get("terminal") or "").lower() in {"failed", "error"}:
            reason = str(ev.get("reason") or "Muse execution error").strip()
            texts.append(("tool", "ERROR", f"ERROR: {reason}"[:600]))

    if texts:
        acc["sig_acc"].ingest(texts)


def parse_muse_session(
    session_path: Path,
    *,
    tui_prompts: list[str] | None = None,
    tui_project: str = "",
    runtime_meta: dict[str, Any] | None = None,
    now: float | None = None,
    use_cache: bool = True,
    is_subagent: bool = False,
    parent_session_id: str = "",
) -> SessionSnapshot | None:
    """Parse a Meta Muse Code session.jsonl with fingerprint + offset-based incremental tail caching."""
    if not session_path.is_file():
        return None
    now_ts = now if now is not None else time.time()
    try:
        st = session_path.stat()
        mtime = st.st_mtime
        mtime_ns = st.st_mtime_ns
        st_size = st.st_size
        st_ino = st.st_ino
    except OSError:
        return None

    sess_dir = session_path.parent
    sid = sess_dir.name
    if not is_subagent and sess_dir.parent.name == "subagent":
        is_subagent = True
        parent_session_id = parent_session_id or f"muse:{sess_dir.parent.parent.name}"

    subagent_dir = sess_dir / "subagent"
    subagent_dir_count = 0
    if not is_subagent and subagent_dir.is_dir():
        try:
            subagent_dir_count = sum(1 for _ in os.scandir(subagent_dir))
        except OSError:
            subagent_dir_count = 0

    lock_file = sess_dir / ".session.lock"
    pid_alive = bool((runtime_meta or {}).get("pid_alive"))
    active_now = pid_alive or (lock_file.exists() and (now_ts - mtime) <= 1800.0) or ((now_ts - mtime) <= 900.0)

    prompts_list = list(tui_prompts or [])
    prompts_hash = hashlib.blake2b("\x00".join(prompts_list).encode("utf-8", errors="ignore"), digest_size=8).hexdigest() if prompts_list else ""
    cache_key = str(session_path)
    meta_sig = (prompts_hash, is_subagent, parent_session_id, tui_project)
    fp = (mtime_ns, st_size, st_ino, prompts_hash, subagent_dir_count, is_subagent, parent_session_id, tui_project)
    with _stripe_lock(cache_key):
        prev_incr: dict[str, Any] | None = None
        if use_cache:
            with _CACHE_LOCK:
                cached = _MUSE_SESSION_CACHE.get(cache_key)
                if cached and cached[0] == fp:
                    _MONITOR_METRICS["cache_hits"] += 1
                    if cached[1].is_active == active_now:
                        return cached[1]
                    updated = dataclasses.replace(cached[1], is_active=active_now)
                    _MUSE_SESSION_CACHE[cache_key] = (fp, updated)
                    return updated
                prev_incr = _MUSE_INCR_CACHE.get(cache_key)
                _MONITOR_METRICS["cache_misses"] += 1

        head_sig, ends_nl = _read_file_head_and_tail_nl(session_path, st_size)
        acc: dict[str, Any] | None = None
        new_offset = st_size if ends_nl else 0

        if (
            use_cache
            and prev_incr is not None
            and prev_incr["ino"] == st_ino
            and prev_incr["meta_sig"] == meta_sig
            and prev_incr["offset"] > 0
            and st_size > prev_incr["offset"]
            and (st_size - prev_incr["offset"]) <= INCR_MAX_DELTA_BYTES
            and head_sig
            and head_sig == prev_incr["head_sig"]
        ):
            delta_events, next_off = _read_appended_jsonl(session_path, prev_incr["offset"], muse_filter=True)
            if next_off >= prev_incr["offset"]:
                acc = prev_incr["state"]
                acc["last_ts"] = max(acc["last_ts"], mtime)
                if delta_events:
                    _ingest_muse_events(acc, delta_events)
                new_offset = next_off
                with _CACHE_LOCK:
                    _MONITOR_METRICS["incremental_hits"] += 1

        if acc is None:
            events = _read_muse_jsonl_window(session_path)
            if not events and not prompts_list:
                return None
            # Guard against mid-read file growth so incremental tail never double-counts bytes
            try:
                post_st = session_path.stat()
                if post_st.st_size != st_size or post_st.st_ino != st_ino:
                    new_offset = 0
            except OSError:
                new_offset = 0
            ws_init = (tui_project or "").strip()
            anchored_init = [ws_init] if (ws_init and ws_init != str(Path.home())) else []
            sig_acc = _SignalAccumulator(anchored_workspaces=anchored_init)
            tui_texts = [("user", "TUI_PROMPT", p_txt[:2200]) for p_txt in prompts_list if p_txt and not _is_muse_slash_cmd(p_txt)]
            if tui_texts:
                sig_acc.ingest(tui_texts)
            acc = {
                "model": "",
                "workspace_hint": ws_init,
                "started_at": 0.0,
                "last_ts": mtime,
                "turn_count": 0,
                "event_count": 0,
                "tool_call_count": 0,
                "muse_mutations": 0,
                "muse_reads": 0,
                "current_ctx_tokens": 0,
                "peak_ctx_tokens": 0,
                "prev_ctx_tokens": 0,
                "compaction_count": 0,
                "compaction_steps": [],
                "pending_compaction_marker": False,
                "token_series": [],
                "fallback_ctx_tokens": 0,
                "observed_subagents": set(),
                "event_prompts": [],
                "is_subagent": is_subagent,
                "sig_acc": sig_acc,
            }
            _ingest_muse_events(acc, events)

        current_ctx_tokens = acc["current_ctx_tokens"]
        peak_ctx_tokens = acc["peak_ctx_tokens"]
        raw_series = list(acc["token_series"])
        if current_ctx_tokens == 0 and acc["fallback_ctx_tokens"] > 0:
            current_ctx_tokens = acc["fallback_ctx_tokens"]
            peak_ctx_tokens = max(peak_ctx_tokens, acc["fallback_ctx_tokens"])
            raw_series.append({"step": 1, "tokens": acc["fallback_ctx_tokens"], "output": 0, "ts": round(acc["last_ts"], 1), "compacted": False})

        started_at = acc["started_at"] or mtime
        last_ts = max(acc["last_ts"], mtime)
        duration_min = max(0.25, round((max(last_ts, started_at) - started_at) / 60.0, 2))
        model_final = acc["model"] or "muse-spark-1.3"
        raw_limit, compaction_ceiling = resolve_model_windows(model_final)
        context_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, compaction_ceiling)), 4)
        raw_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, raw_limit)), 4)

        token_vel, est_min_to_compact, est_turns_to_compact = _compute_sliding_velocity(
            raw_series,
            acc["compaction_steps"],
            compaction_ceiling,
            current_ctx_tokens,
            duration_min,
        )

        signals = acc["sig_acc"].finalize()
        compaction_count = max(acc["compaction_count"], int(signals.get("summary_compactions") or 0))
        total_subagents = max(subagent_dir_count, len(acc["observed_subagents"]))
        eff_is_sub = bool(acc["is_subagent"])

        meaningful_prompts = [p for p in [*acc["event_prompts"], *prompts_list] if p and not _is_muse_slash_cmd(p) and not p.startswith("[WAR ROOM")]
        if meaningful_prompts:
            title = _truncate_title(meaningful_prompts[0], 84)
        elif signals["dominant_entity"]:
            prefix = "Muse Subagent" if eff_is_sub else "Muse"
            title = f"{prefix} · {signals['dominant_entity']}"
        else:
            title = f"Muse {'Subagent ' if eff_is_sub else 'Session '}{sid[:8]}"

        effective_turn_count = max(
            acc["turn_count"],
            len([p for p in prompts_list if p and not _is_muse_slash_cmd(p)]),
            1 if raw_series else 0,
        )
        effective_workspace = signals["workspace_path"]
        if not effective_workspace and acc["workspace_hint"] and acc["workspace_hint"] != str(Path.home()):
            effective_workspace = acc["workspace_hint"]

        token_series_out = _downsample_token_series(raw_series, max_points=28)

        snap = SessionSnapshot(
            session_id=f"muse:{sid}",
            runtime="muse",
            title=title,
            model=model_final,
            is_active=active_now,
            started_at=round(started_at, 1),
            last_activity_at=round(mtime, 1),
            duration_min=duration_min,
            turn_count=effective_turn_count,
            step_count=acc["event_count"],
            tool_call_count=acc["tool_call_count"],
            mutation_count=max(signals["mutation_count"], acc["muse_mutations"]),
            read_count=max(signals["read_count"], acc["muse_reads"]),
            error_count=signals["error_count"],
            current_context_tokens=current_ctx_tokens,
            peak_context_tokens=max(peak_ctx_tokens, current_ctx_tokens),
            compaction_count=compaction_count,
            raw_context_limit=raw_limit,
            compaction_ceiling=compaction_ceiling,
            context_fill_ratio=context_fill_ratio,
            raw_fill_ratio=raw_fill_ratio,
            token_velocity_per_min=token_vel,
            est_minutes_to_compaction=est_min_to_compact,
            est_turns_to_compaction=est_turns_to_compact,
            compression_streaks=0,
            explicit_bot_request=signals["explicit_bot_request"],
            is_subagent=eff_is_sub,
            parent_session_id=parent_session_id,
            subagent_count=total_subagents,
            dominant_entity=signals["dominant_entity"],
            dominant_entity_type=signals["dominant_entity_type"],
            dominant_share=signals["dominant_share"],
            entity_counts=signals["entity_counts"],
            family_members=signals["family_members"],
            workspace_path=effective_workspace,
            domain=signals["domain"],
            ports=signals["ports"],
            extensions=signals["extensions"],
            key_files=signals["key_files"],
            verified_commands=signals["verified_commands"],
            pitfalls=signals["pitfalls"],
            user_prompts=signals["user_prompts"],
            token_series=token_series_out,
            compaction_steps=list(acc["compaction_steps"]),
            stack_signals=signals["stack_signals"],
            source_path=str(session_path),
        )

        if use_cache:
            with _CACHE_LOCK:
                _MUSE_SESSION_CACHE[cache_key] = (fp, snap)
                if head_sig and new_offset > 0:
                    _MUSE_INCR_CACHE[cache_key] = {
                        "ino": st_ino,
                        "offset": new_offset,
                        "head_sig": head_sig,
                        "meta_sig": meta_sig,
                        "ts": now_ts,
                        "state": acc,
                    }
                    if len(_MUSE_INCR_CACHE) > INCR_CACHE_MAX:
                        oldest_i = sorted(_MUSE_INCR_CACHE.items(), key=lambda kv: kv[1]["ts"])[:16]
                        for k, _ in oldest_i:
                            _MUSE_INCR_CACHE.pop(k, None)
                if len(_MUSE_SESSION_CACHE) > 96:
                    oldest = sorted(_MUSE_SESSION_CACHE.items(), key=lambda kv: kv[1][0][0])[:32]
                    for k, _ in oldest:
                        _MUSE_SESSION_CACHE.pop(k, None)
        return snap


def _walk_muse_session_files(sessions_root: Path, *, max_age_sec: float, now: float) -> list[tuple[str, str]]:
    """Fast 4-level os.scandir() walk of <root>/<year>/<month>/<day>/<sid>/session.jsonl skipping cold date dirs."""
    discovered: list[tuple[str, str]] = []
    # Give a generous 48h buffer on date-folder mtime so timezone offsets never hide recent files
    dir_cutoff = (now - max_age_sec - 172_800.0) if max_age_sec > 0 else 0.0
    try:
        with os.scandir(sessions_root) as it_y:
            for yr in it_y:
                if not yr.is_dir(follow_symlinks=False):
                    continue
                with os.scandir(yr.path) as it_m:
                    for mo in it_m:
                        if not mo.is_dir(follow_symlinks=False):
                            continue
                        with os.scandir(mo.path) as it_d:
                            for dy in it_d:
                                if not dy.is_dir(follow_symlinks=False):
                                    continue
                                if dir_cutoff > 0:
                                    try:
                                        if dy.stat().st_mtime < dir_cutoff:
                                            continue
                                    except OSError:
                                        continue
                                with os.scandir(dy.path) as it_s:
                                    for sess in it_s:
                                        if not sess.is_dir(follow_symlinks=False):
                                            continue
                                        sp = os.path.join(sess.path, "session.jsonl")
                                        if os.path.isfile(sp):
                                            discovered.append((sp, sess.name))
    except OSError:
        return discovered
    return discovered


def scan_muse_sessions(
    *,
    sessions_root: Path = MUSE_SESSIONS_ROOT,
    tui_history_path: Path = MUSE_TUI_HISTORY_PATH,
    runtime_root: Path = MUSE_RUNTIME_SESSIONS_ROOT,
    limit: int = 5,
    include_subagents: bool = True,
    max_subagents_per_session: int = 2,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    """Scan Meta Muse Code sessions using os.scandir() + directory-index & fingerprint caching (<1ms warm)."""
    if not sessions_root.is_dir() or limit <= 0:
        return []
    now = time.time()
    prompts_by_sid, projects_by_sid = _load_muse_tui_history(tui_history_path)
    runtime_meta_map = _load_muse_runtime_meta(runtime_root)

    root_key = str(sessions_root)
    try:
        root_mtime_ns = sessions_root.stat().st_mtime_ns
    except OSError:
        return []

    indexed_files: list[tuple[str, str]] | None = None
    with _CACHE_LOCK:
        idx = _MUSE_DIR_INDEX.get(root_key)
        if (
            idx is not None
            and idx.get("root_mtime_ns") == root_mtime_ns
            and idx.get("max_age_sec") == max_age_sec
            and (now - float(idx.get("swept_at") or 0.0)) < MUSE_DIR_SWEEP_INTERVAL_SEC
        ):
            indexed_files = list(idx["files"])

    if indexed_files is None:
        indexed_files = _walk_muse_session_files(sessions_root, max_age_sec=max_age_sec, now=now)
        with _CACHE_LOCK:
            if len(_MUSE_DIR_INDEX) >= DIR_INDEX_MAX and root_key not in _MUSE_DIR_INDEX:
                oldest_k = min(_MUSE_DIR_INDEX.keys(), key=lambda k: float(_MUSE_DIR_INDEX[k].get("swept_at") or 0.0))
                _MUSE_DIR_INDEX.pop(oldest_k, None)
            _MUSE_DIR_INDEX[root_key] = {
                "root_mtime_ns": root_mtime_ns,
                "max_age_sec": max_age_sec,
                "swept_at": now,
                "files": list(indexed_files),
            }

    candidates: list[tuple[float, Path, str]] = []
    for sp_str, sid in indexed_files:
        try:
            mtime = os.stat(sp_str).st_mtime
        except OSError:
            continue
        is_live_pid = bool((runtime_meta_map.get(sid) or {}).get("pid_alive"))
        if max_age_sec > 0 and not is_live_pid and (now - mtime) > max_age_sec:
            continue
        candidates.append((mtime, Path(sp_str), sid))

    candidates.sort(key=lambda item: item[0], reverse=True)
    out: list[SessionSnapshot] = []
    for _, sp, sid in candidates[:limit]:
        snap = parse_muse_session(
            sp,
            tui_prompts=prompts_by_sid.get(sid),
            tui_project=projects_by_sid.get(sid, ""),
            runtime_meta=runtime_meta_map.get(sid),
            now=now,
        )
        if snap is not None:
            out.append(snap)

        if include_subagents and max_subagents_per_session > 0:
            sub_dir = os.path.join(str(sp.parent), "subagent")
            if os.path.isdir(sub_dir):
                sub_cands: list[tuple[float, Path]] = []
                try:
                    with os.scandir(sub_dir) as it_sub:
                        for child in it_sub:
                            if not child.is_dir(follow_symlinks=False):
                                continue
                            csp_str = os.path.join(child.path, "session.jsonl")
                            try:
                                cmtime = os.stat(csp_str).st_mtime
                            except OSError:
                                continue
                            if max_age_sec > 0 and (now - cmtime) > max_age_sec:
                                continue
                            sub_cands.append((cmtime, Path(csp_str)))
                except OSError:
                    sub_cands = []
                sub_cands.sort(key=lambda item: item[0], reverse=True)
                for _, csp in sub_cands[:max_subagents_per_session]:
                    sub_snap = parse_muse_session(
                        csp,
                        tui_project=projects_by_sid.get(sid, ""),
                        now=now,
                        is_subagent=True,
                        parent_session_id=f"muse:{sid}",
                    )
                    if sub_snap is not None:
                        out.append(sub_snap)
    return out


def _opt_int(payload: dict[str, Any], key: str, default: int) -> int:
    val = payload.get(key)
    if val is None or isinstance(val, bool):
        return default
    try:
        if isinstance(val, float) and not math.isfinite(val):
            return default
        return int(val)
    except (TypeError, ValueError, OverflowError):
        return default


def _opt_float(payload: dict[str, Any], key: str, default: float) -> float:
    val = payload.get(key)
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError, OverflowError):
        return default


def build_synthetic_snapshot(payload: dict[str, Any]) -> SessionSnapshot:
    now = time.time()
    session_id = str(payload.get("session_id") or f"sim:{int(now * 1000)}")
    runtime = str(payload.get("runtime") or "synthetic")
    model = str(payload.get("model") or ("muse-spark-1.3" if runtime == "muse" else "gemini-4-neon-high"))
    raw_limit, compaction_ceiling = resolve_model_windows(model)

    messages = payload.get("messages") if isinstance(payload.get("messages"), list) else []
    prompt = str(payload.get("prompt") or "").strip()
    texts: list[tuple[str, str, str]] = []
    for m in messages:
        if isinstance(m, dict):
            role = str(m.get("role") or "user").lower()
            mapped = "user" if role == "user" else ("tool" if role == "tool" else "model")
            texts.append((mapped, role.upper(), str(m.get("text") or m.get("content") or "")))
        elif isinstance(m, str):
            texts.append(("user", "USER", m))
    if prompt:
        texts.append(("user", "USER", prompt))

    signals = _extract_signals_from_texts(texts)

    if payload.get("context_fill_ratio") is not None:
        fill = max(0.0, min(1.0, _opt_float(payload, "context_fill_ratio", 0.0)))
        ctx_tokens = int(fill * compaction_ceiling)
    else:
        default_ctx = max(4_000, sum(len(t[2]) for t in texts) * 2)
        ctx_tokens = max(0, _opt_int(payload, "current_context_tokens", default_ctx))
        fill = round(min(1.0, ctx_tokens / max(1, compaction_ceiling)), 4)

    compaction_count = max(0, _opt_int(payload, "compaction_count", int(signals.get("summary_compactions") or 0)))
    default_peak = max(ctx_tokens, int(compaction_ceiling * 0.85)) if compaction_count else ctx_tokens
    peak_tokens = max(ctx_tokens, _opt_int(payload, "peak_context_tokens", default_peak))

    default_turns = max(1, sum(1 for r, _, _ in texts if r == "user"))
    turn_count = max(0, _opt_int(payload, "turn_count", default_turns))
    mutation_count = max(0, _opt_int(payload, "mutation_count", signals["mutation_count"]))
    tool_call_count = max(0, _opt_int(payload, "tool_call_count", mutation_count + signals["read_count"]))
    error_count = max(0, _opt_int(payload, "error_count", signals["error_count"]))
    duration_min = max(0.1, _opt_float(payload, "duration_min", max(1.0, turn_count * 2.2)))
    vel = max(0.0, _opt_float(payload, "token_velocity_per_min", round(ctx_tokens / max(0.5, duration_min), 1)))
    rem = max(0, compaction_ceiling - ctx_tokens)
    est_min = round(rem / vel, 1) if vel > 100 else None
    avg_step = ctx_tokens / max(1, max(1, turn_count) * 2)
    est_turns = round(rem / avg_step, 1) if avg_step > 100 else None

    series = [
        {"step": i + 1, "tokens": int(ctx_tokens * ((i + 1) / 6.0)), "output": 800, "ts": now - (5 - i) * 60, "compacted": False}
        for i in range(6)
    ]

    return SessionSnapshot(
        session_id=session_id,
        runtime=runtime,
        title=str(payload.get("title") or (signals["user_prompts"][0][:80] if signals["user_prompts"] else f"Simulation · {signals['dominant_entity'] or 'General'}")),
        model=model,
        is_active=bool(payload.get("is_active", True)),
        started_at=round(now - duration_min * 60.0, 1),
        last_activity_at=round(now, 1),
        duration_min=duration_min,
        turn_count=turn_count,
        step_count=max(len(texts), turn_count * 2),
        tool_call_count=tool_call_count,
        mutation_count=mutation_count,
        read_count=signals["read_count"],
        error_count=error_count,
        current_context_tokens=ctx_tokens,
        peak_context_tokens=peak_tokens,
        compaction_count=compaction_count,
        raw_context_limit=raw_limit,
        compaction_ceiling=compaction_ceiling,
        context_fill_ratio=round(fill, 4),
        raw_fill_ratio=round(min(1.0, ctx_tokens / max(1, raw_limit)), 4),
        token_velocity_per_min=vel,
        est_minutes_to_compaction=est_min,
        est_turns_to_compaction=est_turns,
        compression_streaks=max(0, _opt_int(payload, "compression_streaks", 0)),
        explicit_bot_request=bool(payload.get("explicit_bot_request", signals["explicit_bot_request"])),
        is_subagent=bool(payload.get("is_subagent", False)),
        parent_session_id=str(payload.get("parent_session_id") or ""),
        subagent_count=max(0, _opt_int(payload, "subagent_count", 0)),
        dominant_entity=str(payload.get("dominant_entity") or signals["dominant_entity"]),
        dominant_entity_type=str(payload.get("dominant_entity_type") or signals["dominant_entity_type"]),
        dominant_share=_opt_float(payload, "dominant_share", signals["dominant_share"]),
        entity_counts=payload.get("entity_counts") if isinstance(payload.get("entity_counts"), dict) else signals["entity_counts"],
        family_members=signals["family_members"],
        workspace_path=str(payload.get("workspace_path") or signals["workspace_path"]),
        domain=str(payload.get("domain") or signals["domain"]),
        ports=signals["ports"],
        extensions=signals["extensions"],
        key_files=signals["key_files"],
        verified_commands=signals["verified_commands"],
        pitfalls=signals["pitfalls"],
        user_prompts=signals["user_prompts"],
        token_series=series,
        stack_signals=signals["stack_signals"],
        source_path="synthetic",
    )


def scan_all_live_sessions(
    *,
    agy_limit: int = 12,
    hermes_limit: int = 5,
    muse_limit: int = 5,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    t0 = time.perf_counter()
    snaps = scan_agy_sessions(limit=agy_limit, max_age_sec=max_age_sec)
    snaps.extend(scan_hermes_sessions(limit=hermes_limit, max_age_sec=max_age_sec))
    snaps.extend(scan_muse_sessions(limit=muse_limit, max_age_sec=max_age_sec))
    snaps.sort(key=lambda s: (1 if s.is_active else 0, s.last_activity_at), reverse=True)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    with _CACHE_LOCK:
        _MONITOR_METRICS["last_scan_ms"] = elapsed_ms
        _MONITOR_METRICS["total_scans"] += 1
    return snaps
