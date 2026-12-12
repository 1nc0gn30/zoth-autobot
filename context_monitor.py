#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.1.0 — High-Efficiency Live AI Agent Context Window Monitor.

Capabilities:
  1. (mtime_ns, st_size) fingerprint caching for AGY transcripts, Hermes DB, AND
     Meta Muse Code sessions + tui-history.jsonl (reduces background CPU load
     ~150x while keeping live scans sub-millisecond even on 1GB+ Muse logs).
  2. Monorepo subproject resolution (e.g., hermes-laboratory/hatch -> hatch)
     & project-family clustering (hatchvb + hatchvb-api + hatch-admin -> hatchvb)
     so full-stack work across sibling repos reinforces focus instead of triggering
     false entropy blocks.
  3. Compaction-history tracking (peak_context_tokens, compaction_count,
     compaction_steps) so post-compaction sessions never look prematurely empty.
  4. Subagent worker detection (is_subagent, parent_session_id, subagent_count)
     across AGY and Meta Muse Code to prevent parallel worker sprawl.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import threading
import time
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(os.environ.get("ZOTH_WORKSPACE_ROOT", str(Path.home() / "NullAITech")))
AGY_BRAIN_ROOT = Path(os.environ.get("ZOTH_AGY_BRAIN_ROOT", str(Path.home() / ".gemini" / "antigravity-cli" / "brain")))
HERMES_DB_PATH = Path(os.environ.get("ZOTH_HERMES_DB", str(Path.home() / ".hermes" / "state.db")))
MUSE_SESSIONS_ROOT = Path(os.environ.get("ZOTH_MUSE_SESSIONS_ROOT", str(Path.home() / ".local" / "share" / "muse" / "sessions")))
MUSE_TUI_HISTORY_PATH = Path(os.environ.get("ZOTH_MUSE_TUI_HISTORY", str(Path.home() / ".local" / "share" / "muse" / "tui-history.jsonl")))
MUSE_RUNTIME_SESSIONS_ROOT = Path(
    os.environ.get("ZOTH_MUSE_RUNTIME_SESSIONS_ROOT", str(Path.home() / ".local" / "share" / "muse" / "runtime" / "muse" / "sessions"))
)

MODEL_CONTEXT_WINDOWS: list[tuple[str, int]] = [
    ("gemini-4", 1_000_000),
    ("gemini-3", 1_000_000),
    ("gemini-2.5", 1_000_000),
    ("gemini-pro", 1_000_000),
    ("muse-spark", 512_000),
    ("muse-wonder", 256_000),
    ("muse", 256_000),
    ("claude-opus", 200_000),
    ("claude-sonnet", 200_000),
    ("claude-haiku", 200_000),
    ("gpt-5", 256_000),
    ("o3", 200_000),
    ("deepseek", 128_000),
    ("qwen", 128_000),
    ("llama", 128_000),
]

EFFECTIVE_COMPACTION_CEILINGS: list[tuple[str, int]] = [
    ("gemini-4", 360_000),
    ("gemini-3", 300_000),
    ("gemini-2.5", 300_000),
    ("gemini-pro", 300_000),
    ("muse-spark", 320_000),
    ("muse-wonder", 200_000),
    ("muse", 200_000),
    ("claude-opus", 175_000),
    ("claude-sonnet", 175_000),
    ("gpt-5", 200_000),
    ("deepseek", 108_000),
    ("qwen", 108_000),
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

_REPO_PATH_RE = re.compile(r"(?:~/NullAITech|/home/[^/\s\"']+/NullAITech)/([A-Za-z0-9._-]+)(?:/([A-Za-z0-9._/-]+))?")
_HOME_PROJECT_RE = re.compile(r"(?:~|/home/[^/\s\"']+)/([A-Za-z0-9][A-Za-z0-9._-]{2,48})(?:/([A-Za-z0-9._/-]+))?")
_HOME_NON_PROJECTS = {
    "nullaitech", "desktop", "documents", "downloads", "pictures", "videos",
    "music", "templates", "public", "snap", "bin", "tmp", "var", "opt", "usr",
    "etc", "lib", "local", "cache", "config", "share", "state",
}
_PROJECT_MARKERS = (".git", "package.json", "pyproject.toml", "Cargo.toml", "go.mod", "build.gradle", "quest.json", "ProjectSettings", "server.py")
_DOMAIN_RE = re.compile(r"\b([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:com|tech|io|app|org|net|dev|ai|pro))\b", re.I)
_FILE_EXT_RE = re.compile(r"\b[A-Za-z0-9_.-]+\.(py|js|jsx|ts|tsx|java|kt|gradle|xml|cs|unity|glsl|wgsl|rs|go|sh|sql|toml|yaml|yml|css|html|md|sol|c|cpp|h)\b")
_PORT_RE = re.compile(r"(?:127\.0\.0\.1|localhost|:)(8[0-9]{3}|3000|5173|8768)\b")
_SUBAGENT_SENDER_RE = re.compile(r"sender=([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b", re.I)
_NAMED_PROJECT_RE = re.compile(
    r"(?:new\s+(?:repo|project|bot)|working\s+on|build(?:ing)?\s+(?:a\s+)?(?:site|app|bot|repo)\s+(?:for|called|named)|dedicated\s+bot\s+for|focused\s+(?:strictly\s+)?on)\s+[\"']?([A-Za-z0-9][A-Za-z0-9&._-]{1,36}(?:\s+[A-Za-z0-9&._-]{1,24}){0,2})[\"']?",
    re.I,
)
_EXPLICIT_BOT_ASK_RE = re.compile(
    r"\b(?:make|create|spawn|forge|spin\s+up|build)\s+(?:a\s+)?(?:dedicated\s+)?(?:project\s+)?(?:auto\s*)?bot\b",
    re.I,
)
_VERIFY_CMD_RE = re.compile(
    r"(?:(?<!\w)(?:/opt/zothos-ai-env/bin/pytest|\./gradlew)|(?:\b(?:pytest|npm\s+run\s+build|npm\s+test|cargo\s+test|go\s+test|node\s+--check|curl\s+-sS\s+http://127\.0\.0\.1:\d+[^\n\"']{0,60}|systemctl\s+--user\s+(?:restart|status)\s+[a-z0-9_.-]+)))(?:\s+(?:-[A-Za-z0-9_-]+|[A-Za-z0-9_.-]*[/.:_][A-Za-z0-9_./:-]*|test[A-Za-z0-9_]*|lint[A-Za-z0-9_]*|assemble[A-Za-z0-9_]*)){0,3}",
    re.I,
)
_ERROR_LINE_RE = re.compile(
    r"(?:Command exited with code [1-9]|AssertionError|Traceback \(most recent|SecurityError|SyntaxError|TypeError|ReferenceError|Permission denied|BUILD FAILED|FAILED tests/|ERROR:|Exception:)",
    re.I,
)

_STOP_DOMAINS = {
    "example.com", "domain.com", "schema.org", "github.com", "google.com",
    "netlify.com", "stripe.com", "w3.org", "npmjs.com", "mozilla.org",
    "gradle.org", "android.com", "googleapis.com", "jsdelivr.net", "ts.net",
    "unity3d.com", "unity.com", "meta.com", "oculus.com", "khronos.org",
    "openai.com", "anthropic.com", "python.org", "pypi.org",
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

_XML_META_RE = re.compile(
    r"<ADDITIONAL_METADATA>[\s\S]*?</ADDITIONAL_METADATA>|<CONTEXT_SUMMARY>[\s\S]*?</CONTEXT_SUMMARY>|<USER_SETTINGS_CHANGE>[\s\S]*?</USER_SETTINGS_CHANGE>|<USER_SETTINGS_CHANGE>[\s\S]*$",
    re.I,
)
_XML_TAG_RE = re.compile(r"</?(?:USER_REQUEST|ADDITIONAL_METADATA|CONTEXT_SUMMARY|SYSTEM_MESSAGE|USER_SETTINGS_CHANGE)>", re.I)

# Fingerprint caches (150x CPU speedup across AGY, Hermes & Meta Muse Code)
_CACHE_LOCK = threading.RLock()
_TRANSCRIPT_CACHE: dict[str, tuple[int, int, "SessionSnapshot"]] = {}
_MUSE_SESSION_CACHE: dict[str, tuple[tuple[Any, ...], "SessionSnapshot"]] = {}
_MUSE_TUI_CACHE: dict[str, Any] = {"path": "", "sig": None, "prompts": {}, "projects": {}}
_HOME_PROJECT_CACHE: dict[str, tuple[float, bool]] = {}
_HERMES_CACHE: dict[str, Any] = {"sig": None, "fetched_at": 0.0, "snapshots": []}
HERMES_MIN_REFRESH_SEC = 30.0
_MONITOR_METRICS: dict[str, Any] = {
    "cache_hits": 0,
    "cache_misses": 0,
    "last_scan_ms": 0.0,
    "total_scans": 0,
}


def get_monitor_metrics() -> dict[str, Any]:
    with _CACHE_LOCK:
        hits = int(_MONITOR_METRICS["cache_hits"])
        misses = int(_MONITOR_METRICS["cache_misses"])
        total = hits + misses
        return {
            "cache_hits": hits,
            "cache_misses": misses,
            "cache_hit_ratio": round(hits / max(1, total), 3) if total else 0.0,
            "last_scan_ms": round(float(_MONITOR_METRICS["last_scan_ms"]), 2),
            "total_scans": int(_MONITOR_METRICS["total_scans"]),
            "cached_transcripts": len(_TRANSCRIPT_CACHE),
            "cached_muse_sessions": len(_MUSE_SESSION_CACHE),
            "muse_tui_cached": _MUSE_TUI_CACHE["sig"] is not None,
        }


def clear_monitor_caches() -> None:
    with _CACHE_LOCK:
        _TRANSCRIPT_CACHE.clear()
        _MUSE_SESSION_CACHE.clear()
        _MUSE_TUI_CACHE["path"] = ""
        _MUSE_TUI_CACHE["sig"] = None
        _MUSE_TUI_CACHE["prompts"] = {}
        _MUSE_TUI_CACHE["projects"] = {}
        _HOME_PROJECT_CACHE.clear()
        _HERMES_CACHE["sig"] = None
        _HERMES_CACHE["fetched_at"] = 0.0
        _HERMES_CACHE["snapshots"] = []
        _MONITOR_METRICS["cache_hits"] = 0
        _MONITOR_METRICS["cache_misses"] = 0
        _MONITOR_METRICS["last_scan_ms"] = 0.0
        _MONITOR_METRICS["total_scans"] = 0


def _is_home_project_dir(cand_dir: Path) -> bool:
    """Fast TTL-cached check whether a ~/dir outside ~/NullAITech is a real project repo."""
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
        return datetime.fromisoformat(text).timestamp()
    except Exception:
        return 0.0


def resolve_model_windows(model: str) -> tuple[int, int]:
    """Return (raw_context_limit, effective_compaction_ceiling) for a model name."""
    low = (model or "").lower()
    raw_limit = 200_000
    for prefix, limit in MODEL_CONTEXT_WINDOWS:
        if prefix in low:
            raw_limit = limit
            break
    compaction_limit = int(raw_limit * 0.85)
    for prefix, ceiling in EFFECTIVE_COMPACTION_CEILINGS:
        if prefix in low:
            compaction_limit = ceiling
            break
    return raw_limit, compaction_limit


def _clean_repo_entity(raw_repo: str, sub_path: str = "") -> tuple[str, str]:
    """
    Resolve (entity_slug, relative_repo_path) while unwrapping monorepo containers
    like hermes-laboratory/hatch -> ('hatch', 'hermes-laboratory/hatch').
    """
    top = (raw_repo or "").strip().strip("/").split("/")[0]
    if not top or top.lower() in _GENERIC_DIRS or top.startswith("."):
        return "", ""
    if top.lower() in _MONOREPO_CONTAINERS and sub_path:
        parts = [p for p in sub_path.strip("/").split("/") if p]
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
    # Dynamic stem clustering: if both 'acme' and 'acme-api' appear in the same session,
    # collapse 'acme-api' -> 'acme' automatically!
    stem = _SIBLING_SUFFIX_RE.sub("", clean)
    if stem and stem != clean and len(stem) >= 3:
        if stem in _PROJECT_FAMILY_ALIASES:
            return _PROJECT_FAMILY_ALIASES[stem]
        if present_stems and stem in present_stems:
            return stem
    return clean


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


def _extract_signals_from_texts(
    texts: list[tuple[str, str, str]],
    *,
    workspace_root: Path = WORKSPACE_ROOT,
) -> dict[str, Any]:
    raw_entity_counts: Counter[str] = Counter()
    entity_types: dict[str, str] = {}
    entity_paths: dict[str, str] = {}
    domains: Counter[str] = Counter()
    extensions: Counter[str] = Counter()
    files: Counter[str] = Counter()
    ports: Counter[str] = Counter()
    verified_cmds: list[str] = []
    pitfalls: list[str] = []
    user_prompts: list[str] = []
    stack_counts: Counter[str] = Counter()

    mutation_count = 0
    read_count = 0
    error_count = 0
    explicit_bot_request = False
    summary_compactions = 0

    stack_keywords = {
        "mobile_native": ("android", "gradle", "apk", "webview", "mainactivity", "manifest", "adb", "kotlin", "swift", "ios"),
        "systems_daemon": ("systemd", "systemctl", "server.py", "tailscale", "nginx", "chroot", "squashfs", "daemon", "linux", "socket", "httpserver", "port"),
        "web_growth": ("react", "vite", "netlify", "seo", "schema.org", "tailwind", "stripe", "landing", "html", "css", "jsx", "tsx"),
        "game_sim": ("unity", "three.js", "webgl", "shader", "physics", "war-of-zoth", "canvas", "raycast", "voxel", "mesh", "fps", "meta quest", "openxr", "vr", "quest"),
        "security_audit": ("audit", "pentest", "firewall", "cors", "sandbox", "yara", "sigma", "vuln", "cve", "jwt", "auth", "allowlist", "redteam"),
        "ai_memory": ("transcript", "context window", "autobot", "auto bot", "hermes", "agy", "muse", "muse-spark", "muse-wonder", "chronicle", "vault", "mcp", "swarm", "embedding", "llm", "prompt"),
        "content_social": ("instagram", "youtube", "x.com", "tweet", "thread", "playbook", "social", "showreel", "video", "caption"),
        "client_ops": ("client", "pricing", "invoice", "delivery", "pantry", "bin valet", "hatchvb", "coastalcurb", "hushvb", "business", "storefront"),
    }

    for role, kind, raw_text in texts:
        text = (raw_text or "").strip()
        if not text:
            continue
        low = text.lower()
        weight = 3 if role == "user" else 1

        if "<CONTEXT_SUMMARY>" in text:
            summary_compactions += 1

        if role == "user":
            clean_prompt = _clean_user_text(text)
            if clean_prompt and not text.lstrip().startswith("<SYSTEM_MESSAGE>"):
                user_prompts.append(clean_prompt[:320])
            if _EXPLICIT_BOT_ASK_RE.search(clean_prompt or text):
                explicit_bot_request = True

        if any(marker in text for marker in _MUTATION_MARKERS):
            mutation_count += 1
        elif role == "tool" and ("Showing lines" in text or "Command exited with code 0" in text):
            read_count += 1

        if _ERROR_LINE_RE.search(text):
            error_count += 1
            for line in text.splitlines():
                if _ERROR_LINE_RE.search(line):
                    clean_err = " ".join(line.strip().split())[:180]
                    if clean_err and clean_err not in pitfalls and len(pitfalls) < 8:
                        pitfalls.append(clean_err)
                    break

        if "Command exited with code 0" in text or "BUILD SUCCESSFUL" in text or "passed in" in text or role == "model":
            for m in _VERIFY_CMD_RE.finditer(text):
                cmd = " ".join(m.group(0).strip().split())[:120]
                if cmd and cmd not in verified_cmds and len(verified_cmds) < 8:
                    verified_cmds.append(cmd)

        for m in _REPO_PATH_RE.finditer(text):
            ent, rel_repo = _clean_repo_entity(m.group(1), m.group(2) or "")
            if not ent:
                continue
            ev_w = weight + (2 if any(mk in text for mk in ("Made 1 replacement", "Applied ", "Created file")) else 0)
            raw_entity_counts[ent] += ev_w
            entity_types[ent] = "repo"
            entity_paths[ent] = str(workspace_root / rel_repo)
            if m.group(2):
                rel_file = f"{m.group(1)}/{m.group(2).strip('/')}"
                files[rel_file] += 1

        # Also catch standalone home-directory project repos (e.g. /home/zoth/emberfall-rpg-vr)
        # only when verified as real project directories on disk so generic home paths never pollute signals.
        for m in _HOME_PROJECT_RE.finditer(text):
            top = (m.group(1) or "").strip()
            low_top = top.lower()
            if not top or low_top in _HOME_NON_PROJECTS or low_top in _GENERIC_DIRS or top.startswith("."):
                continue
            cand_dir = Path.home() / top
            if not _is_home_project_dir(cand_dir):
                continue
            ev_w = weight + (2 if any(mk in text for mk in ("Made 1 replacement", "Applied ", "Created file", "edit_file", "write_file")) else 0)
            raw_entity_counts[low_top] += ev_w
            entity_types[low_top] = "repo"
            entity_paths[low_top] = str(cand_dir)
            if m.group(2):
                rel_file = f"{top}/{m.group(2).strip('/')}"
                files[rel_file] += 1

        for m in _DOMAIN_RE.finditer(text):
            dom = m.group(1).lower()
            if dom in _STOP_DOMAINS or dom.endswith(".ts.net"):
                continue
            domains[dom] += weight
            ent_key = dom.split(".")[0]
            if ent_key not in raw_entity_counts:
                entity_types[ent_key] = "domain"
            raw_entity_counts[ent_key] += weight

        if role == "user":
            clean_u = _clean_user_text(text)
            for m in _NAMED_PROJECT_RE.finditer(clean_u):
                cand = " ".join(m.group(1).strip().split())
                low_cand = cand.lower()
                if 2 <= len(cand) <= 36 and low_cand not in {"the", "this", "that", "new repo", "a bot", "something", "it", "more"}:
                    slug = re.sub(r"[^a-z0-9]+", "-", low_cand).strip("-")
                    if slug and len(slug) >= 3:
                        raw_entity_counts[slug] += 4
                        entity_types.setdefault(slug, "named")

        for m in _FILE_EXT_RE.finditer(text):
            extensions[m.group(1).lower()] += 1
        for m in _PORT_RE.finditer(text):
            ports[m.group(1)] += 1

        for arch_key, kws in stack_keywords.items():
            hits = sum(1 for kw in kws if kw in low)
            if hits:
                stack_counts[arch_key] += hits

    # Project-family clustering: unify sibling repos (e.g. hatchvb + hatchvb-api + hatch-admin)
    present_stems = {_SIBLING_SUFFIX_RE.sub("", k) for k in raw_entity_counts.keys()} | set(raw_entity_counts.keys())
    clustered_counts: Counter[str] = Counter()
    family_map: dict[str, list[str]] = {}
    clustered_types: dict[str, str] = {}
    clustered_paths: dict[str, str] = {}

    for raw_ent, cnt in raw_entity_counts.items():
        canon = canonicalize_entity_family(raw_ent, present_stems)
        clustered_counts[canon] += cnt
        family_map.setdefault(canon, [])
        if raw_ent not in family_map[canon]:
            family_map[canon].append(raw_ent)
        # Prefer repo type & concrete workspace path
        if entity_types.get(raw_ent) == "repo" or canon not in clustered_types:
            clustered_types[canon] = entity_types.get(raw_ent, "named")
        if raw_ent in entity_paths and (canon not in clustered_paths or raw_ent == canon):
            clustered_paths[canon] = entity_paths[raw_ent]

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
                cand_dir = workspace_root / cand_name
                if cand_dir.is_dir():
                    workspace_path = str(cand_dir)
                    dominant_type = "repo"
                    break

    top_domain = domains.most_common(1)[0][0] if domains else ""

    return {
        "entity_counts": dict(clustered_counts.most_common(10)),
        "dominant_entity": dominant_entity,
        "dominant_entity_type": dominant_type,
        "dominant_share": dominant_share,
        "family_members": family_members,
        "workspace_path": workspace_path,
        "domain": top_domain,
        "ports": [p for p, _ in ports.most_common(5)],
        "extensions": dict(extensions.most_common(12)),
        "key_files": [f for f, _ in files.most_common(10)],
        "verified_commands": verified_cmds,
        "pitfalls": pitfalls,
        "user_prompts": user_prompts[-6:],
        "stack_signals": dict(stack_counts),
        "mutation_count": mutation_count,
        "read_count": read_count,
        "error_count": error_count,
        "explicit_bot_request": explicit_bot_request,
        "summary_compactions": summary_compactions,
    }


def _read_jsonl_window(path: Path, max_lines: int = 240) -> list[dict[str, Any]]:
    try:
        size = path.stat().st_size
        if size <= 1_800_000:
            raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        else:
            with path.open("rb") as fh:
                head_bytes = fh.read(260_000)
                fh.seek(max(0, size - 1_200_000))
                tail_bytes = fh.read()
            head_lines = head_bytes.decode("utf-8", errors="replace").splitlines()[:-1]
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


def parse_agy_transcript(transcript_path: Path, *, now: float | None = None, use_cache: bool = True) -> SessionSnapshot | None:
    """Parse an Antigravity (AGY) transcript.jsonl using (mtime_ns, size) caching."""
    if not transcript_path.is_file():
        return None
    now_ts = now if now is not None else time.time()
    try:
        st = transcript_path.stat()
        mtime = st.st_mtime
        mtime_ns = st.st_mtime_ns
        st_size = st.st_size
    except Exception:
        return None

    cache_key = str(transcript_path)
    if use_cache:
        with _CACHE_LOCK:
            cached = _TRANSCRIPT_CACHE.get(cache_key)
            if cached and cached[0] == mtime_ns and cached[1] == st_size:
                _MONITOR_METRICS["cache_hits"] += 1
                snap = cached[2]
                snap.is_active = (now_ts - mtime) <= 900.0
                return snap
            _MONITOR_METRICS["cache_misses"] += 1

    conv_id = transcript_path.parent.parent.parent.name
    steps = _read_jsonl_window(transcript_path)
    if not steps:
        return None

    model = ""
    started_at = 0.0
    last_ts = mtime
    turn_count = 0
    tool_call_count = 0
    current_ctx_tokens = 0
    peak_ctx_tokens = 0
    prev_ctx_tokens = 0
    compaction_count = 0
    compaction_steps: list[int] = []
    token_series: list[dict[str, Any]] = []
    texts: list[tuple[str, str, str]] = []
    title = ""
    is_subagent = False
    parent_session_id = ""

    for idx, step in enumerate(steps):
        ts = _parse_iso_ts(step.get("created_at"))
        if ts > 0:
            if started_at == 0.0 or ts < started_at:
                started_at = ts
            if ts > last_ts:
                last_ts = ts

        src = str(step.get("source") or "").upper()
        stype = str(step.get("type") or "").upper()
        if step.get("model"):
            model = str(step["model"])

        content = str(step.get("content") or "")
        thinking = str(step.get("thinking") or "")

        # Detect subagent worker invocations (step 0 system message from parent conv UUID)
        if idx == 0 and src == "SYSTEM" and "sender=" in content:
            sm = _SUBAGENT_SENDER_RE.search(content)
            if sm and sm.group(1).lower() != conv_id.lower():
                is_subagent = True
                parent_session_id = f"agy:{sm.group(1)}"

        if src == "USER" or stype in {"USER_INPUT", "USER_MESSAGE"}:
            turn_count += 1
            if not title and content.strip():
                clean_t = _truncate_title(content, 84)
                if clean_t:
                    title = clean_t
            texts.append(("user", stype, content[:2500]))
        elif stype == "PLANNER_RESPONSE":
            in_tok = int(step.get("input_tokens") or 0)
            cache_tok = int(step.get("cache_read_tokens") or 0)
            out_tok = int(step.get("output_tokens") or 0)
            ctx_tok = in_tok + cache_tok
            step_num = int(step.get("step_index") or len(token_series))
            if ctx_tok > 0:
                # Detect context compaction reset (sharp >45% drop after >=40k tokens)
                if prev_ctx_tokens >= 40_000 and ctx_tok < int(prev_ctx_tokens * 0.55):
                    compaction_count += 1
                    compaction_steps.append(step_num)
                prev_ctx_tokens = ctx_tok
                current_ctx_tokens = ctx_tok
                if ctx_tok > peak_ctx_tokens:
                    peak_ctx_tokens = ctx_tok
                token_series.append({
                    "step": step_num,
                    "tokens": ctx_tok,
                    "output": out_tok,
                    "ts": round(ts or last_ts, 1),
                    "compacted": step_num in compaction_steps,
                })
            if isinstance(step.get("tool_calls"), list):
                tool_call_count += len(step["tool_calls"])
                for tc in step["tool_calls"]:
                    texts.append(("tool", "TOOL_CALL", json.dumps(tc, ensure_ascii=False)[:1200]))
            if thinking:
                texts.append(("model", "THINKING", thinking[:1200]))
            if content:
                texts.append(("model", "RESPONSE", content[:1800]))
        elif src == "SYSTEM":
            if "USER_REQUEST" in content:
                turn_count += 1
            texts.append(("system", stype, content[:1000]))
        else:
            tool_call_count += 1
            texts.append(("tool", stype, content[:1600]))

    if started_at == 0.0:
        started_at = mtime
    duration_min = max(0.25, round((max(last_ts, started_at) - started_at) / 60.0, 2))
    raw_limit, compaction_ceiling = resolve_model_windows(model)
    context_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, compaction_ceiling)), 4)
    raw_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, raw_limit)), 4)

    token_vel = 0.0
    est_min_to_compact: float | None = None
    est_turns_to_compact: float | None = None
    if len(token_series) >= 2:
        # Measure velocity since the last compaction reset if one occurred
        segment = token_series
        if compaction_steps:
            last_c = compaction_steps[-1]
            post = [p for p in token_series if p["step"] >= last_c]
            if len(post) >= 2:
                segment = post
        first_pt = segment[0]
        last_pt = segment[-1]
        delta_tok = max(0, last_pt["tokens"] - first_pt["tokens"])
        delta_min = max(0.25, (last_pt["ts"] - first_pt["ts"]) / 60.0)
        token_vel = round(delta_tok / delta_min, 1)
        avg_per_step = delta_tok / max(1, len(segment) - 1)
        remaining = max(0, compaction_ceiling - current_ctx_tokens)
        if token_vel > 100:
            est_min_to_compact = round(remaining / token_vel, 1)
        if avg_per_step > 100:
            est_turns_to_compact = round(remaining / avg_per_step, 1)
    elif current_ctx_tokens > 0:
        token_vel = round(current_ctx_tokens / duration_min, 1)

    signals = _extract_signals_from_texts(texts)
    compaction_count = max(compaction_count, int(signals.get("summary_compactions") or 0))
    if not title:
        if signals["dominant_entity"]:
            prefix = "AGY Subagent" if is_subagent else "AGY"
            title = f"{prefix} · {signals['dominant_entity']}"
        else:
            title = f"AGY Session {conv_id[:8]}"

    if len(token_series) > 28:
        stride = max(1, len(token_series) // 28)
        token_series = token_series[::stride][-28:]

    snap = SessionSnapshot(
        session_id=f"agy:{conv_id}",
        runtime="agy",
        title=title,
        model=model or "gemini-4-neon-high",
        is_active=(now_ts - mtime) <= 900.0,
        started_at=round(started_at, 1),
        last_activity_at=round(mtime, 1),
        duration_min=duration_min,
        turn_count=max(turn_count, 1 if len(token_series) >= 1 else 0),
        step_count=len(steps),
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
        compression_streaks=compaction_count,
        explicit_bot_request=signals["explicit_bot_request"],
        is_subagent=is_subagent,
        parent_session_id=parent_session_id,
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
        token_series=token_series,
        compaction_steps=compaction_steps,
        stack_signals=signals["stack_signals"],
        source_path=str(transcript_path),
    )

    if use_cache:
        with _CACHE_LOCK:
            _TRANSCRIPT_CACHE[cache_key] = (mtime_ns, st_size, snap)
            # Evict stale entries if cache grows large
            if len(_TRANSCRIPT_CACHE) > 96:
                oldest = sorted(_TRANSCRIPT_CACHE.items(), key=lambda kv: kv[1][0])[:32]
                for k, _ in oldest:
                    _TRANSCRIPT_CACHE.pop(k, None)
    return snap


def scan_agy_sessions(
    *,
    brain_root: Path = AGY_BRAIN_ROOT,
    limit: int = 12,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    if not brain_root.is_dir():
        return []
    now = time.time()
    candidates: list[tuple[float, Path]] = []
    try:
        for conv_dir in brain_root.iterdir():
            if not conv_dir.is_dir():
                continue
            tp = conv_dir / ".system_generated" / "logs" / "transcript.jsonl"
            if not tp.is_file():
                continue
            try:
                mtime = tp.stat().st_mtime
            except OSError:
                continue
            if max_age_sec > 0 and (now - mtime) > max_age_sec:
                continue
            candidates.append((mtime, tp))
    except Exception:
        return []

    candidates.sort(key=lambda item: item[0], reverse=True)
    out: list[SessionSnapshot] = []
    for _, tp in candidates[:limit]:
        snap = parse_agy_transcript(tp, now=now)
        if snap is not None:
            out.append(snap)
    return out


def scan_hermes_sessions(
    *,
    db_path: Path = HERMES_DB_PATH,
    limit: int = 6,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    """Read recent Hermes Agent sessions safely in read-only mode with mtime/WAL caching."""
    if not db_path.is_file():
        return []
    now = time.time()
    try:
        st = db_path.stat()
        wal = db_path.with_name(db_path.name + "-wal")
        wal_sig = (wal.stat().st_mtime_ns, wal.stat().st_size) if wal.is_file() else (0, 0)
        sig = (st.st_mtime_ns, st.st_size, wal_sig, limit)
    except OSError:
        return []

    with _CACHE_LOCK:
        if _HERMES_CACHE["sig"] == sig or (_HERMES_CACHE["fetched_at"] > 0 and (now - _HERMES_CACHE["fetched_at"]) < HERMES_MIN_REFRESH_SEC):
            _MONITOR_METRICS["cache_hits"] += 1
            return list(_HERMES_CACHE["snapshots"])
        _MONITOR_METRICS["cache_misses"] += 1

    out: list[SessionSnapshot] = []
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.5)
        conn.row_factory = sqlite3.Row
        col_names = {row["name"] for row in conn.execute("PRAGMA table_info(sessions)").fetchall()}
        has_parent = "parent_session_id" in col_names
        has_source = "source" in col_names
        extra_cols = (
            (", parent_session_id" if has_parent else ", '' AS parent_session_id")
            + (", source" if has_source else ", '' AS source")
        )
        rows = conn.execute(
            f"""
            SELECT id, title, model, cwd, git_repo_root, started_at, ended_at,
                   last_activity_at, message_count, tool_call_count,
                   input_tokens, output_tokens, cache_read_tokens,
                   compression_fallback_streak, compression_overload_streak
                   {extra_cols}
            FROM sessions
            WHERE COALESCE(archived, 0) = 0 AND COALESCE(hidden, 0) = 0
            ORDER BY COALESCE(last_activity_at, started_at) DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

        for r in rows:
            last_ts = float(r["last_activity_at"] or r["started_at"] or 0.0)
            if max_age_sec > 0 and last_ts > 0 and (now - last_ts) > max_age_sec:
                continue
            sid = str(r["id"])
            started_at = float(r["started_at"] or last_ts or now)
            model = str(r["model"] or "deepseek/deepseek-v4.1-flash")
            raw_limit, compaction_ceiling = resolve_model_windows(model)
            in_tok = int(r["input_tokens"] or 0)
            cache_tok = int(r["cache_read_tokens"] or 0)
            msg_count = max(1, int(r["message_count"] or 1))
            turn_est = max(1, msg_count // 2)
            # Hermes SQLite stores cumulative session input_tokens across turns; estimate active window cleanly
            if in_tok > compaction_ceiling:
                est_ctx = min(raw_limit, int(in_tok / max(1, turn_est)))
            else:
                est_ctx = min(raw_limit, max(in_tok, cache_tok))

            raw_title = str(r["title"] or "")
            parent_sid = str(r["parent_session_id"] or "").strip()
            src_val = str(r["source"] or "").strip().lower()
            is_subagent = bool(
                parent_sid
                or src_val == "subagent"
                or raw_title.strip().lower().startswith("subagent:")
            )

            texts: list[tuple[str, str, str]] = []
            if r["cwd"]:
                texts.append(("tool", "CWD", str(r["cwd"])))
            if r["git_repo_root"]:
                texts.append(("tool", "GIT", str(r["git_repo_root"])))
            if raw_title:
                texts.append(("user", "TITLE", raw_title))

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

            signals = _extract_signals_from_texts(texts)
            duration_min = max(0.5, round((max(last_ts, started_at) - started_at) / 60.0, 2))
            fill = round(min(1.0, est_ctx / max(1, compaction_ceiling)), 4)
            raw_fill = round(min(1.0, est_ctx / max(1, raw_limit)), 4)
            vel = round(est_ctx / duration_min, 1) if est_ctx > 0 else 0.0
            rem = max(0, compaction_ceiling - est_ctx)
            est_min = round(rem / vel, 1) if vel > 100 else None
            streaks = int(r["compression_fallback_streak"] or 0) + int(r["compression_overload_streak"] or 0)
            clean_title = _truncate_title(raw_title, 84) or f"Hermes · {signals['dominant_entity'] or sid[:8]}"

            out.append(
                SessionSnapshot(
                    session_id=f"hermes:{sid}",
                    runtime="hermes",
                    title=clean_title,
                    model=model,
                    is_active=(r["ended_at"] is None and (now - last_ts) <= 1800.0),
                    started_at=round(started_at, 1),
                    last_activity_at=round(last_ts, 1),
                    duration_min=duration_min,
                    turn_count=turn_est,
                    step_count=msg_count,
                    tool_call_count=int(r["tool_call_count"] or 0),
                    mutation_count=signals["mutation_count"],
                    read_count=signals["read_count"],
                    error_count=signals["error_count"],
                    current_context_tokens=est_ctx,
                    peak_context_tokens=est_ctx,
                    compaction_count=streaks,
                    raw_context_limit=raw_limit,
                    compaction_ceiling=compaction_ceiling,
                    context_fill_ratio=fill,
                    raw_fill_ratio=raw_fill,
                    token_velocity_per_min=vel,
                    est_minutes_to_compaction=est_min,
                    est_turns_to_compaction=round(rem / max(2500, est_ctx / max(1, msg_count)), 1) if est_ctx > 0 else None,
                    compression_streaks=streaks,
                    is_subagent=is_subagent,
                    parent_session_id=f"hermes:{parent_sid}" if parent_sid else "",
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
                    token_series=[
                        {"step": 1, "tokens": max(1000, int(est_ctx * 0.45)), "output": 0, "ts": started_at, "compacted": False},
                        {"step": msg_count, "tokens": est_ctx, "output": int(r["output_tokens"] or 0), "ts": last_ts, "compacted": streaks > 0},
                    ],
                    stack_signals=signals["stack_signals"],
                    source_path=str(db_path),
                )
            )
    except Exception:
        return []
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass

    with _CACHE_LOCK:
        _HERMES_CACHE["sig"] = sig
        _HERMES_CACHE["fetched_at"] = now
        _HERMES_CACHE["snapshots"] = list(out)
    return out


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
    """Load ~/.local/share/muse/tui-history.jsonl using (mtime_ns, st_size) fingerprint caching."""
    if not tui_history_path.is_file():
        return {}, {}
    try:
        st = tui_history_path.stat()
        sig = (st.st_mtime_ns, st.st_size)
    except OSError:
        return {}, {}

    path_key = str(tui_history_path)
    if use_cache:
        with _CACHE_LOCK:
            if _MUSE_TUI_CACHE["path"] == path_key and _MUSE_TUI_CACHE["sig"] == sig:
                _MONITOR_METRICS["cache_hits"] += 1
                return _MUSE_TUI_CACHE["prompts"], _MUSE_TUI_CACHE["projects"]
            _MONITOR_METRICS["cache_misses"] += 1

    prompts_by_session: dict[str, list[str]] = {}
    project_by_session: dict[str, str] = {}
    try:
        raw_lines = tui_history_path.read_text(encoding="utf-8", errors="replace").splitlines()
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

    # Keep only the most recent 16 prompts per session to stay lightweight
    trimmed_prompts = {sid: plist[-16:] for sid, plist in prompts_by_session.items()}

    if use_cache:
        with _CACHE_LOCK:
            _MUSE_TUI_CACHE["path"] = path_key
            _MUSE_TUI_CACHE["sig"] = sig
            _MUSE_TUI_CACHE["prompts"] = trimmed_prompts
            _MUSE_TUI_CACHE["projects"] = project_by_session

    return trimmed_prompts, project_by_session


def _load_muse_runtime_meta(runtime_root: Path = MUSE_RUNTIME_SESSIONS_ROOT) -> dict[str, dict[str, Any]]:
    """Read active Meta Muse Code runtime socket descriptors & verify live PIDs."""
    live: dict[str, dict[str, Any]] = {}
    if not runtime_root.is_dir():
        return live
    try:
        for rpath in runtime_root.glob("*.json"):
            try:
                meta = json.loads(rpath.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue
            if not isinstance(meta, dict):
                continue
            sid = str(meta.get("session_id") or "").strip()
            if not sid:
                continue
            hint = str(meta.get("process_generation_hint") or "")
            pid: int | None = None
            if "pid=" in hint:
                try:
                    pid = int(hint.split("pid=", 1)[1].split()[0].strip(",;"))
                except ValueError:
                    pid = None
            pid_alive = bool(pid and os.path.exists(f"/proc/{pid}"))
            live[sid] = {
                **meta,
                "pid": pid if pid_alive else None,
                "pid_alive": pid_alive,
            }
    except OSError:
        pass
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
    'compact',
    'truncat',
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
    Uses bounded head+tail byte seeking and fast substring pre-filtering to skip bulky
    encrypted reasoning blobs and streaming delta noise.
    """
    try:
        size = path.stat().st_size
        if size <= (head_bytes + tail_bytes):
            raw_lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        else:
            with path.open("rb") as fh:
                head_raw = fh.read(head_bytes)
                fh.seek(max(0, size - tail_bytes))
                tail_raw = fh.read()
            head_lines = head_raw.decode("utf-8", errors="replace").splitlines()[:-1]
            tail_lines = tail_raw.decode("utf-8", errors="replace").splitlines()[1:]
            raw_lines = head_lines + tail_lines
    except Exception:
        return []

    filtered: list[str] = []
    for ln in raw_lines:
        if not ln or ln[0] != "{":
            continue
        if '"encrypted_content"' in ln or '"reasoning_summary_delta"' in ln:
            continue
        if any(tok in ln for tok in _MUSE_HIGH_SIGNAL_TOKENS):
            filtered.append(ln)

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
    """Parse a Meta Muse Code session.jsonl with (mtime_ns, st_size) fingerprint caching."""
    if not session_path.is_file():
        return None
    now_ts = now if now is not None else time.time()
    try:
        st = session_path.stat()
        mtime = st.st_mtime
        mtime_ns = st.st_mtime_ns
        st_size = st.st_size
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
            subagent_dir_count = sum(1 for _ in subagent_dir.iterdir())
        except OSError:
            subagent_dir_count = 0

    lock_file = sess_dir / ".session.lock"
    pid_alive = bool((runtime_meta or {}).get("pid_alive"))
    active_now = pid_alive or (lock_file.exists() and (now_ts - mtime) <= 1800.0) or ((now_ts - mtime) <= 900.0)

    prompts_list = list(tui_prompts or [])
    cache_key = str(session_path)
    fp = (mtime_ns, st_size, len(prompts_list), subagent_dir_count, is_subagent, tui_project)
    if use_cache:
        with _CACHE_LOCK:
            cached = _MUSE_SESSION_CACHE.get(cache_key)
            if cached and cached[0] == fp:
                _MONITOR_METRICS["cache_hits"] += 1
                snap = cached[1]
                snap.is_active = active_now
                return snap
            _MONITOR_METRICS["cache_misses"] += 1

    events = _read_muse_jsonl_window(session_path)
    if not events and not prompts_list:
        return None

    model = ""
    workspace_hint = (tui_project or "").strip()
    started_at = 0.0
    last_ts = mtime
    turn_count = 0
    tool_call_count = 0
    muse_mutations = 0
    muse_reads = 0
    current_ctx_tokens = 0
    peak_ctx_tokens = 0
    prev_ctx_tokens = 0
    compaction_count = 0
    compaction_steps: list[int] = []
    token_series: list[dict[str, Any]] = []
    fallback_ctx_tokens = 0
    texts: list[tuple[str, str, str]] = []
    observed_subagents: set[str] = set()
    event_prompts: list[str] = []

    for p_txt in prompts_list:
        if p_txt and not _is_muse_slash_cmd(p_txt):
            texts.append(("user", "TUI_PROMPT", p_txt[:2200]))

    for idx, rec in enumerate(events):
        ts = _parse_muse_ts(rec.get("recorded_at") or rec.get("timestamp") or rec.get("created_at"))
        if ts > 0:
            if started_at == 0.0 or ts < started_at:
                started_at = ts
            if ts > last_ts:
                last_ts = ts

        ptype = str(rec.get("payload_type") or "")
        payload = rec.get("payload")
        if not isinstance(payload, dict):
            continue

        if ptype == "runtime.session.metadata":
            md = payload.get("record") or {}
            if isinstance(md, dict):
                if md.get("model_id"):
                    model = str(md["model_id"])
                ws = str(md.get("workspace_root") or "").strip()
                if ws and ws != str(Path.home()):
                    workspace_hint = ws
                    texts.append(("tool", "WORKSPACE", ws))
            continue

        if ptype == "runtime.session.route_facts":
            rf = payload.get("record") or {}
            if isinstance(rf, dict):
                cwd = str(rf.get("cwd") or "").strip()
                if cwd and cwd != str(Path.home()):
                    workspace_hint = workspace_hint or cwd
                    texts.append(("tool", "CWD", cwd))
            continue

        if ptype == "run.model.configured":
            rm = payload.get("record") or {}
            if isinstance(rm, dict) and rm.get("model_id"):
                model = str(rm["model_id"])
            continue

        if ptype == "runtime.model_reconfigure.completed":
            mr = payload.get("record") or {}
            eff = mr.get("effective") if isinstance(mr, dict) else None
            if isinstance(eff, dict) and eff.get("model_id"):
                model = str(eff["model_id"])
            continue

        if ptype == "runtime.user_intent.accepted":
            turn_count += 1
            blocks = payload.get("refill_blocks") or []
            for blk in blocks:
                if isinstance(blk, dict) and blk.get("text"):
                    ptxt = str(blk["text"]).strip()
                    if ptxt and not _is_muse_slash_cmd(ptxt):
                        event_prompts.append(ptxt)
                        texts.append(("user", "USER_INTENT", ptxt[:2400]))
            continue

        if ptype in {"subagent.control.child_session_bound", "subagent.control.spawn_accepted"}:
            srec = payload.get("record") or {}
            if isinstance(srec, dict):
                cid = str(srec.get("child_session_id") or srec.get("subagent_id") or f"sub-{idx}")
                observed_subagents.add(cid)
            continue

        ev = payload.get("event")
        if not isinstance(ev, dict):
            continue
        kind = str(ev.get("kind") or "")
        kind_low = kind.lower()

        if "compact" in kind_low or "truncat" in kind_low:
            compaction_count += 1
            compaction_steps.append(int(rec.get("sequence") or len(token_series)))

        if kind == "started" and ev.get("prompt"):
            ptxt = str(ev["prompt"]).strip()
            if ptxt.startswith("Workflow child completion protocol:"):
                is_subagent = True
            elif ptxt and not _is_muse_slash_cmd(ptxt):
                if not event_prompts or event_prompts[-1] != ptxt:
                    turn_count += 1
                    event_prompts.append(ptxt)
                    texts.append(("user", "STARTED_PROMPT", ptxt[:2400]))

        elif kind == "model_completed":
            if ev.get("model"):
                model = str(ev["model"])
            usage = ev.get("usage") if isinstance(ev.get("usage"), dict) else {}
            # Muse reports cache_read_tokens as a subset of input_tokens (never additive)
            in_tok = int(usage.get("input_tokens") or 0)
            est_tok = int(ev.get("estimated_prompt_tokens") or 0)
            cache_tok = int(usage.get("cache_read_tokens") or usage.get("cached_tokens") or 0)
            out_tok = int(usage.get("output_tokens") or 0)
            ctx_tok = max(in_tok, est_tok, cache_tok)
            step_num = int(rec.get("sequence") or len(token_series) + 1)
            if ctx_tok > 0:
                if prev_ctx_tokens >= 40_000 and ctx_tok < int(prev_ctx_tokens * 0.55):
                    compaction_count += 1
                    compaction_steps.append(step_num)
                prev_ctx_tokens = ctx_tok
                current_ctx_tokens = ctx_tok
                if ctx_tok > peak_ctx_tokens:
                    peak_ctx_tokens = ctx_tok
                token_series.append({
                    "step": step_num,
                    "tokens": ctx_tok,
                    "output": out_tok,
                    "ts": round(ts or last_ts, 1),
                    "compacted": step_num in compaction_steps,
                })

        elif kind == "goal_usage_attribution":
            raw_grec = ev.get("record")
            grec: dict[str, Any] = raw_grec if isinstance(raw_grec, dict) else {}
            raw_owner = grec.get("owner")
            owner: dict[str, Any] = raw_owner if isinstance(raw_owner, dict) else {}
            owner_type = str(owner.get("owner_type") or "")
            if owner_type == "workflow_child":
                is_subagent = True
            if owner_type == "main_root" or (is_subagent and owner_type == "workflow_child"):
                raw_qty = grec.get("quantity")
                qty: dict[str, Any] = raw_qty if isinstance(raw_qty, dict) else {}
                q_in = int(qty.get("input_tokens") or 0)
                if q_in > fallback_ctx_tokens:
                    fallback_ctx_tokens = q_in

        elif kind == "assistant_tool_calls_committed":
            tcalls = ev.get("tool_calls") or []
            if isinstance(tcalls, list):
                tool_call_count += len(tcalls)
                for tc in tcalls:
                    if not isinstance(tc, dict):
                        continue
                    tname = str(tc.get("name") or "tool")
                    tname_low = tname.lower()
                    targs = str(tc.get("args") or "")
                    if any(mk in tname_low for mk in _MUSE_MUTATION_TOOLS):
                        muse_mutations += 1
                    elif any(rk in tname_low for rk in ("read", "list", "glob", "grep", "search", "view", "find")):
                        muse_reads += 1
                    elif any(mk in targs for mk in ("pytest", "gradlew", "npm run build", "git commit", "cargo ", "unity", "edit_file", "write_file")):
                        muse_mutations += 1
                    texts.append(("tool", "TOOL_CALL", f"{tname}: {targs}"[:1400]))

        elif kind == "tool_result_batch_committed":
            results = ev.get("results") or []
            if isinstance(results, list):
                for res in results:
                    if not isinstance(res, dict):
                        continue
                    est_p = int(res.get("estimated_prompt_tokens") or 0)
                    if est_p > fallback_ctx_tokens:
                        fallback_ctx_tokens = est_p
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

    if current_ctx_tokens == 0 and fallback_ctx_tokens > 0:
        current_ctx_tokens = fallback_ctx_tokens
        peak_ctx_tokens = max(peak_ctx_tokens, fallback_ctx_tokens)
        token_series.append({"step": 1, "tokens": fallback_ctx_tokens, "output": 0, "ts": round(last_ts, 1), "compacted": False})

    if started_at == 0.0:
        started_at = mtime
    duration_min = max(0.25, round((max(last_ts, started_at) - started_at) / 60.0, 2))
    model_final = model or "muse-spark-1.3"
    raw_limit, compaction_ceiling = resolve_model_windows(model_final)
    context_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, compaction_ceiling)), 4)
    raw_fill_ratio = round(min(1.0, current_ctx_tokens / max(1, raw_limit)), 4)

    token_vel = 0.0
    est_min_to_compact: float | None = None
    est_turns_to_compact: float | None = None
    if len(token_series) >= 2:
        segment = token_series
        if compaction_steps:
            last_c = compaction_steps[-1]
            post = [p for p in token_series if p["step"] >= last_c]
            if len(post) >= 2:
                segment = post
        first_pt = segment[0]
        last_pt = segment[-1]
        delta_tok = max(0, last_pt["tokens"] - first_pt["tokens"])
        delta_min = max(0.25, (last_pt["ts"] - first_pt["ts"]) / 60.0)
        token_vel = round(delta_tok / delta_min, 1)
        avg_per_step = delta_tok / max(1, len(segment) - 1)
        remaining = max(0, compaction_ceiling - current_ctx_tokens)
        if token_vel > 100:
            est_min_to_compact = round(remaining / token_vel, 1)
        if avg_per_step > 100:
            est_turns_to_compact = round(remaining / avg_per_step, 1)
    elif current_ctx_tokens > 0:
        token_vel = round(current_ctx_tokens / duration_min, 1)

    signals = _extract_signals_from_texts(texts)
    compaction_count = max(compaction_count, int(signals.get("summary_compactions") or 0))
    total_subagents = max(subagent_dir_count, len(observed_subagents))

    # Resolve cleanest human-readable title (prefer meaningful non-slash prompt from event or tui-history)
    meaningful_prompts = [p for p in [*event_prompts, *prompts_list] if p and not _is_muse_slash_cmd(p) and not p.startswith("[WAR ROOM")]
    title = ""
    if meaningful_prompts:
        title = _truncate_title(meaningful_prompts[0], 84)
    elif signals["dominant_entity"]:
        prefix = "Muse Subagent" if is_subagent else "Muse"
        title = f"{prefix} · {signals['dominant_entity']}"
    else:
        title = f"Muse {'Subagent ' if is_subagent else 'Session '}{sid[:8]}"

    effective_turn_count = max(
        turn_count,
        len([p for p in prompts_list if p and not _is_muse_slash_cmd(p)]),
        1 if token_series else 0,
    )
    effective_workspace = signals["workspace_path"]
    if not effective_workspace and workspace_hint and workspace_hint != str(Path.home()):
        effective_workspace = workspace_hint

    if len(token_series) > 28:
        stride = max(1, len(token_series) // 28)
        token_series = token_series[::stride][-28:]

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
        step_count=len(events),
        tool_call_count=tool_call_count,
        mutation_count=max(signals["mutation_count"], muse_mutations),
        read_count=max(signals["read_count"], muse_reads),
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
        compression_streaks=compaction_count,
        explicit_bot_request=signals["explicit_bot_request"],
        is_subagent=is_subagent,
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
        token_series=token_series,
        compaction_steps=compaction_steps,
        stack_signals=signals["stack_signals"],
        source_path=str(session_path),
    )

    if use_cache:
        with _CACHE_LOCK:
            _MUSE_SESSION_CACHE[cache_key] = (fp, snap)
            if len(_MUSE_SESSION_CACHE) > 96:
                oldest = sorted(_MUSE_SESSION_CACHE.items(), key=lambda kv: kv[1][0][0])[:32]
                for k, _ in oldest:
                    _MUSE_SESSION_CACHE.pop(k, None)
    return snap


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
    """Scan Meta Muse Code sessions (~/.local/share/muse/sessions/*/*/*/*/session.jsonl) with fingerprint caching."""
    if not sessions_root.is_dir():
        return []
    now = time.time()
    prompts_by_sid, projects_by_sid = _load_muse_tui_history(tui_history_path)
    runtime_meta_map = _load_muse_runtime_meta(runtime_root)

    candidates: list[tuple[float, Path]] = []
    try:
        # Walk YYYY/MM/DD/<session_id>/session.jsonl cleanly without recursively scanning subagent trees
        for sp in sessions_root.glob("*/*/*/*/session.jsonl"):
            if not sp.is_file():
                continue
            try:
                mtime = sp.stat().st_mtime
            except OSError:
                continue
            sid = sp.parent.name
            is_live_pid = bool((runtime_meta_map.get(sid) or {}).get("pid_alive"))
            if max_age_sec > 0 and not is_live_pid and (now - mtime) > max_age_sec:
                continue
            candidates.append((mtime, sp))
    except OSError:
        return []

    candidates.sort(key=lambda item: item[0], reverse=True)
    out: list[SessionSnapshot] = []
    for _, sp in candidates[:limit]:
        sid = sp.parent.name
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
            sub_dir = sp.parent / "subagent"
            if sub_dir.is_dir():
                sub_cands: list[tuple[float, Path]] = []
                try:
                    for child in sub_dir.iterdir():
                        csp = child / "session.jsonl"
                        if not csp.is_file():
                            continue
                        try:
                            cmtime = csp.stat().st_mtime
                        except OSError:
                            continue
                        if max_age_sec > 0 and (now - cmtime) > max_age_sec:
                            continue
                        sub_cands.append((cmtime, csp))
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
        fill = max(0.0, min(1.0, float(payload["context_fill_ratio"])))
        ctx_tokens = int(fill * compaction_ceiling)
    else:
        ctx_tokens = int(payload.get("current_context_tokens") or max(4_000, sum(len(t[2]) for t in texts) * 2))
        fill = round(min(1.0, ctx_tokens / max(1, compaction_ceiling)), 4)

    compaction_count = int(payload.get("compaction_count") or signals.get("summary_compactions") or 0)
    peak_tokens = int(payload.get("peak_context_tokens") or (max(ctx_tokens, int(compaction_ceiling * 0.85)) if compaction_count else ctx_tokens))

    turn_count = int(payload.get("turn_count") or max(1, sum(1 for r, _, _ in texts if r == "user")))
    mutation_count = int(payload.get("mutation_count") if payload.get("mutation_count") is not None else signals["mutation_count"])
    tool_call_count = int(payload.get("tool_call_count") if payload.get("tool_call_count") is not None else (mutation_count + signals["read_count"]))
    error_count = int(payload.get("error_count") if payload.get("error_count") is not None else signals["error_count"])
    duration_min = float(payload.get("duration_min") or max(1.0, turn_count * 2.2))
    vel = float(payload.get("token_velocity_per_min") or round(ctx_tokens / max(0.5, duration_min), 1))
    rem = max(0, compaction_ceiling - ctx_tokens)
    est_min = round(rem / vel, 1) if vel > 100 else None
    avg_step = ctx_tokens / max(1, turn_count * 2)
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
        is_active=True,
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
        compression_streaks=int(payload.get("compression_streaks") or compaction_count),
        explicit_bot_request=bool(payload.get("explicit_bot_request", signals["explicit_bot_request"])),
        is_subagent=bool(payload.get("is_subagent", False)),
        parent_session_id=str(payload.get("parent_session_id") or ""),
        subagent_count=int(payload.get("subagent_count") or 0),
        dominant_entity=str(payload.get("dominant_entity") or signals["dominant_entity"]),
        dominant_entity_type=str(payload.get("dominant_entity_type") or signals["dominant_entity_type"]),
        dominant_share=float(payload.get("dominant_share") if payload.get("dominant_share") is not None else signals["dominant_share"]),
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
