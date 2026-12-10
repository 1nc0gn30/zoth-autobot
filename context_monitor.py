#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot — Live AI Agent Context Window Monitor.

Reads real-time context-window telemetry, token burn velocity, entity focus,
file mutations, command outcomes, and friction signals from:
  1. Running Antigravity (AGY) transcripts:
     ~/.gemini/antigravity-cli/brain/<conv_id>/.system_generated/logs/transcript.jsonl
  2. Running Hermes Agent SQLite sessions (read-only):
     ~/.hermes/state.db
  3. Synthetic / replayed trajectories submitted via /api/evaluate or /api/simulate.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time
from collections import Counter
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(os.environ.get("ZOTH_WORKSPACE_ROOT", str(Path.home() / "NullAITech")))
AGY_BRAIN_ROOT = Path(os.environ.get("ZOTH_AGY_BRAIN_ROOT", str(Path.home() / ".gemini" / "antigravity-cli" / "brain")))
HERMES_DB_PATH = Path(os.environ.get("ZOTH_HERMES_DB", str(Path.home() / ".hermes" / "state.db")))
HERMES_CTX_CACHE = Path(os.environ.get("ZOTH_HERMES_CTX_CACHE", str(Path.home() / ".hermes" / "context_length_cache.yaml")))

# Real context window limits by model family (tokens)
MODEL_CONTEXT_WINDOWS: list[tuple[str, int]] = [
    ("gemini-4", 1_000_000),
    ("gemini-3", 1_000_000),
    ("gemini-2.5", 1_000_000),
    ("gemini-pro", 1_000_000),
    ("claude-opus", 200_000),
    ("claude-sonnet", 200_000),
    ("claude-haiku", 200_000),
    ("gpt-5", 256_000),
    ("o3", 200_000),
    ("deepseek", 128_000),
    ("qwen", 128_000),
    ("llama", 128_000),
]

# Practical compaction ceiling: agents compact well before raw 100% hard window
# (AGY & Hermes begin aggressive context compaction around ~180k-220k on 1M models
# or ~80% of 200k models). Modeling effective compaction budget makes timing realistic!
EFFECTIVE_COMPACTION_CEILINGS: list[tuple[str, int]] = [
    ("gemini-4", 360_000),
    ("gemini-3", 300_000),
    ("gemini-2.5", 300_000),
    ("gemini-pro", 300_000),
    ("claude-opus", 175_000),
    ("claude-sonnet", 175_000),
    ("gpt-5", 200_000),
    ("deepseek", 108_000),
    ("qwen", 108_000),
]

_REPO_PATH_RE = re.compile(r"(?:~/NullAITech|/home/[^/\s\"']+/NullAITech)/([A-Za-z0-9._-]+)(?:/([A-Za-z0-9._/-]+))?")
_DOMAIN_RE = re.compile(r"\b([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.(?:com|tech|io|app|org|net|dev|ai|pro))\b", re.I)
_FILE_EXT_RE = re.compile(r"\b[A-Za-z0-9_.-]+\.(py|js|jsx|ts|tsx|java|kt|gradle|xml|cs|unity|glsl|wgsl|rs|go|sh|sql|toml|yaml|yml|css|html|md|sol|c|cpp|h)\b")
_PORT_RE = re.compile(r"(?:127\.0\.0\.1|localhost|:)(8[0-9]{3}|3000|5173|8768)\b")
_NAMED_PROJECT_RE = re.compile(
    r"(?:new\s+(?:repo|project|bot)|working\s+on|build(?:ing)?\s+(?:a\s+)?(?:site|app|bot|repo)\s+(?:for|called|named)|dedicated\s+bot\s+for|focused\s+(?:strictly\s+)?on)\s+[\"']?([A-Za-z0-9][A-Za-z0-9&._-]{1,36}(?:\s+[A-Za-z0-9&._-]{1,24}){0,2})[\"']?",
    re.I,
)
_EXPLICIT_BOT_ASK_RE = re.compile(
    r"\b(?:make|create|spawn|forge|spin\s+up|build)\s+(?:a\s+)?(?:dedicated\s+)?(?:project\s+)?(?:auto\s*)?bot\b",
    re.I,
)
_VERIFY_CMD_RE = re.compile(
    r"(?:(?<!\w)(?:/opt/zothos-ai-env/bin/pytest|\./gradlew)|(?:\b(?:pytest|npm\s+run\s+build|npm\s+test|cargo\s+test|go\s+test|node\s+--check|curl\s+-sS\s+http://127\.0\.0\.1:\d+[^\n\"']{0,60}|systemctl\s+--user\s+(?:restart|status)\s+[a-z0-9_.-]+)))(?:\s+[A-Za-z0-9_./:-]+){0,3}",
    re.I,
)
_ERROR_LINE_RE = re.compile(
    r"(?:Command exited with code [1-9]|AssertionError|Traceback \(most recent|SecurityError|SyntaxError|TypeError|ReferenceError|Permission denied|BUILD FAILED|FAILED tests/|ERROR:|Exception:)",
    re.I,
)

_STOP_DOMAINS = {
    "example.com", "domain.com", "schema.org", "github.com", "google.com",
    "netlify.com", "stripe.com", "w3.org", "npmjs.com", "mozilla.org",
    "gradle.org", "android.com", "googleapis.com", "jsdelivr.net",
}
_GENERIC_DIRS = {"bin", "docs", "tmp", "node_modules", "dist", "build", ".git", "data", "public", "src"}
_MUTATION_MARKERS = (
    "Made 1 replacement", "Applied ", "Created file", "write_file", "edit_file",
    "git commit", "npm run build", "assembleDebug", "systemctl --user restart",
    "netlify deploy", "BUILD SUCCESSFUL",
)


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


_XML_META_RE = re.compile(
    r"<ADDITIONAL_METADATA>[\s\S]*?</ADDITIONAL_METADATA>|<CONTEXT_SUMMARY>[\s\S]*?</CONTEXT_SUMMARY>|<USER_SETTINGS_CHANGE>[\s\S]*?</USER_SETTINGS_CHANGE>|<USER_SETTINGS_CHANGE>[\s\S]*$",
    re.I,
)
_XML_TAG_RE = re.compile(r"</?(?:USER_REQUEST|ADDITIONAL_METADATA|CONTEXT_SUMMARY|SYSTEM_MESSAGE|USER_SETTINGS_CHANGE)>", re.I)


def _clean_user_text(raw: str) -> str:
    txt = _XML_META_RE.sub(" ", raw or "")
    txt = _XML_TAG_RE.sub(" ", txt)
    return " ".join(txt.split()).strip()
def _clean_repo_entity(raw_repo: str) -> str:
    clean = (raw_repo or "").strip().strip("/").split("/")[0]
    if not clean or clean.lower() in _GENERIC_DIRS or clean.startswith("."):
        return ""
    return clean


@dataclass
class SessionSnapshot:
    session_id: str
    runtime: str  # "agy" | "hermes" | "synthetic"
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
    raw_context_limit: int
    compaction_ceiling: int
    context_fill_ratio: float
    raw_fill_ratio: float
    token_velocity_per_min: float
    est_minutes_to_compaction: float | None
    est_turns_to_compaction: float | None
    compression_streaks: int = 0
    explicit_bot_request: bool = False
    dominant_entity: str = ""
    dominant_entity_type: str = ""  # "repo" | "domain" | "named" | ""
    dominant_share: float = 0.0
    entity_counts: dict[str, int] = field(default_factory=dict)
    workspace_path: str = ""
    domain: str = ""
    ports: list[str] = field(default_factory=list)
    extensions: dict[str, int] = field(default_factory=dict)
    key_files: list[str] = field(default_factory=list)
    verified_commands: list[str] = field(default_factory=list)
    pitfalls: list[str] = field(default_factory=list)
    user_prompts: list[str] = field(default_factory=list)
    token_series: list[dict[str, Any]] = field(default_factory=list)
    stack_signals: dict[str, int] = field(default_factory=dict)
    source_path: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _extract_signals_from_texts(
    texts: list[tuple[str, str, str]],
    *,
    workspace_root: Path = WORKSPACE_ROOT,
) -> dict[str, Any]:
    """
    Extract structured engineering signals from a list of (role, kind, text) tuples.
    role: "user" | "model" | "tool" | "system"
    """
    entity_counts: Counter[str] = Counter()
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

    stack_keywords = {
        "mobile_native": ("android", "gradle", "apk", "webview", "mainactivity", "manifest", "adb", "kotlin", "swift", "ios"),
        "systems_daemon": ("systemd", "systemctl", "server.py", "tailscale", "nginx", "chroot", "squashfs", "daemon", "linux", "socket", "httpserver", "port"),
        "web_growth": ("react", "vite", "netlify", "seo", "schema.org", "tailwind", "stripe", "landing", "html", "css", "jsx", "tsx"),
        "game_sim": ("unity", "three.js", "webgl", "shader", "physics", "war-of-zoth", "canvas", "raycast", "voxel", "mesh", "fps"),
        "security_audit": ("audit", "pentest", "firewall", "cors", "sandbox", "yara", "sigma", "vuln", "cve", "jwt", "auth", "allowlist", "redteam"),
        "ai_memory": ("transcript", "context window", "autobot", "auto bot", "hermes", "agy", "chronicle", "vault", "mcp", "swarm", "embedding", "llm", "prompt"),
        "content_social": ("instagram", "youtube", "x.com", "tweet", "thread", "playbook", "social", "showreel", "video", "caption"),
        "client_ops": ("client", "pricing", "invoice", "delivery", "pantry", "bin valet", "hatchvb", "coastalcurb", "hushvb", "business", "storefront"),
    }

    for role, kind, raw_text in texts:
        text = (raw_text or "").strip()
        if not text:
            continue
        low = text.lower()
        weight = 3 if role == "user" else 1

        if role == "user":
            clean_prompt = _clean_user_text(text)
            if clean_prompt and not text.lstrip().startswith("<SYSTEM_MESSAGE>"):
                user_prompts.append(clean_prompt[:320])
            if _EXPLICIT_BOT_ASK_RE.search(clean_prompt or text):
                explicit_bot_request = True

        # Mutations vs passive reads
        if any(marker in text for marker in _MUTATION_MARKERS):
            mutation_count += 1
        elif role == "tool" and ("Showing lines" in text or "Command exited with code 0" in text):
            read_count += 1

        # Errors & pitfalls
        if _ERROR_LINE_RE.search(text):
            error_count += 1
            for line in text.splitlines():
                if _ERROR_LINE_RE.search(line):
                    clean_err = " ".join(line.strip().split())[:180]
                    if clean_err and clean_err not in pitfalls and len(pitfalls) < 8:
                        pitfalls.append(clean_err)
                    break

        # Verified commands (paired with exit code 0 or pytest/gradle/build success)
        if "Command exited with code 0" in text or "BUILD SUCCESSFUL" in text or "passed in" in text or role == "model":
            for m in _VERIFY_CMD_RE.finditer(text):
                cmd = " ".join(m.group(0).strip().split())[:120]
                if cmd and cmd not in verified_cmds and len(verified_cmds) < 8:
                    verified_cmds.append(cmd)

        # Workspace repo entities
        for m in _REPO_PATH_RE.finditer(text):
            repo = _clean_repo_entity(m.group(1))
            if not repo:
                continue
            # Give extra gravity to edited/mutated repos
            ev_w = weight + (2 if any(mk in text for mk in ("Made 1 replacement", "Applied ", "Created file")) else 0)
            entity_counts[repo] += ev_w
            entity_types[repo] = "repo"
            entity_paths[repo] = str(workspace_root / repo)
            if m.group(2):
                rel_file = f"{repo}/{m.group(2).strip('/')}"
                files[rel_file] += 1

        # Distinct domains
        for m in _DOMAIN_RE.finditer(text):
            dom = m.group(1).lower()
            if dom in _STOP_DOMAINS or dom.endswith(".ts.net"):
                continue
            domains[dom] += weight
            ent_key = dom.split(".")[0]
            if ent_key not in entity_counts:
                entity_types[ent_key] = "domain"
            entity_counts[ent_key] += weight

        # Named projects when user talks about a brand/new repo not yet on disk
        if role == "user":
            for m in _NAMED_PROJECT_RE.finditer(text):
                cand = " ".join(m.group(1).strip().split())
                low_cand = cand.lower()
                if 2 <= len(cand) <= 36 and low_cand not in {"the", "this", "that", "new repo", "a bot", "something", "it"}:
                    slug = re.sub(r"[^a-z0-9]+", "-", low_cand).strip("-")
                    if slug and len(slug) >= 3:
                        entity_counts[slug] += 4
                        entity_types.setdefault(slug, "named")

        # File extensions & ports
        for m in _FILE_EXT_RE.finditer(text):
            extensions[m.group(1).lower()] += 1
        for m in _PORT_RE.finditer(text):
            ports[m.group(1)] += 1

        # Stack signals
        for arch_key, kws in stack_keywords.items():
            hits = sum(1 for kw in kws if kw in low)
            if hits:
                stack_counts[arch_key] += hits

    total_ent_weight = sum(entity_counts.values())
    dominant_entity = ""
    dominant_share = 0.0
    dominant_type = ""
    workspace_path = ""
    if entity_counts:
        dominant_entity, top_w = entity_counts.most_common(1)[0]
        dominant_share = round(top_w / max(1, total_ent_weight), 4)
        dominant_type = entity_types.get(dominant_entity, "named")
        workspace_path = entity_paths.get(dominant_entity, "")
        if not workspace_path:
            cand_dir = workspace_root / dominant_entity
            if cand_dir.is_dir():
                workspace_path = str(cand_dir)
                dominant_type = "repo"

    top_domain = domains.most_common(1)[0][0] if domains else ""

    return {
        "entity_counts": dict(entity_counts.most_common(10)),
        "dominant_entity": dominant_entity,
        "dominant_entity_type": dominant_type,
        "dominant_share": dominant_share,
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
    }


def _read_jsonl_window(path: Path, max_lines: int = 240) -> list[dict[str, Any]]:
    """Read up to max_lines (first 40 + last 200) from a potentially multi-MB JSONL transcript."""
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


def parse_agy_transcript(transcript_path: Path, *, now: float | None = None) -> SessionSnapshot | None:
    """Parse a single Antigravity (AGY) transcript.jsonl into a live SessionSnapshot."""
    if not transcript_path.is_file():
        return None
    now_ts = now if now is not None else time.time()
    try:
        st = transcript_path.stat()
        mtime = st.st_mtime
    except Exception:
        return None

    # Conv ID is parent of .system_generated/logs/transcript.jsonl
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
    token_series: list[dict[str, Any]] = []
    texts: list[tuple[str, str, str]] = []
    title = ""

    for step in steps:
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

        if src == "USER" or stype in {"USER_INPUT", "USER_MESSAGE"}:
            turn_count += 1
            if not title and content.strip():
                clean_t = _clean_user_text(content)
                if clean_t:
                    title = clean_t[:88]
            texts.append(("user", stype, content[:2500]))
        elif stype == "PLANNER_RESPONSE":
            in_tok = int(step.get("input_tokens") or 0)
            cache_tok = int(step.get("cache_read_tokens") or 0)
            out_tok = int(step.get("output_tokens") or 0)
            ctx_tok = in_tok + cache_tok
            if ctx_tok > 0:
                current_ctx_tokens = ctx_tok
                token_series.append({
                    "step": int(step.get("step_index") or len(token_series)),
                    "tokens": ctx_tok,
                    "output": out_tok,
                    "ts": round(ts or last_ts, 1),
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

    # Token burn velocity & estimated compaction horizon
    token_vel = 0.0
    est_min_to_compact: float | None = None
    est_turns_to_compact: float | None = None
    if len(token_series) >= 2:
        first_pt = token_series[0]
        last_pt = token_series[-1]
        delta_tok = max(0, last_pt["tokens"] - first_pt["tokens"])
        delta_min = max(0.25, (last_pt["ts"] - first_pt["ts"]) / 60.0)
        token_vel = round(delta_tok / delta_min, 1)
        avg_per_step = delta_tok / max(1, len(token_series) - 1)
        remaining = max(0, compaction_ceiling - current_ctx_tokens)
        if token_vel > 100:
            est_min_to_compact = round(remaining / token_vel, 1)
        if avg_per_step > 100:
            est_turns_to_compact = round(remaining / avg_per_step, 1)
    elif current_ctx_tokens > 0:
        token_vel = round(current_ctx_tokens / duration_min, 1)

    signals = _extract_signals_from_texts(texts)
    if not title:
        if signals["dominant_entity"]:
            title = f"AGY · {signals['dominant_entity']}"
        else:
            title = f"AGY Session {conv_id[:8]}"

    # Keep a compact 24-point token series for sparkline rendering
    if len(token_series) > 24:
        stride = max(1, len(token_series) // 24)
        token_series = token_series[::stride][-24:]

    is_active = (now_ts - mtime) <= 900.0  # updated within last 15 min

    return SessionSnapshot(
        session_id=f"agy:{conv_id}",
        runtime="agy",
        title=title,
        model=model or "gemini-4-neon-high",
        is_active=is_active,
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
        raw_context_limit=raw_limit,
        compaction_ceiling=compaction_ceiling,
        context_fill_ratio=context_fill_ratio,
        raw_fill_ratio=raw_fill_ratio,
        token_velocity_per_min=token_vel,
        est_minutes_to_compaction=est_min_to_compact,
        est_turns_to_compaction=est_turns_to_compact,
        compression_streaks=0,
        explicit_bot_request=signals["explicit_bot_request"],
        dominant_entity=signals["dominant_entity"],
        dominant_entity_type=signals["dominant_entity_type"],
        dominant_share=signals["dominant_share"],
        entity_counts=signals["entity_counts"],
        workspace_path=signals["workspace_path"],
        domain=signals["domain"],
        ports=signals["ports"],
        extensions=signals["extensions"],
        key_files=signals["key_files"],
        verified_commands=signals["verified_commands"],
        pitfalls=signals["pitfalls"],
        user_prompts=signals["user_prompts"],
        token_series=token_series,
        stack_signals=signals["stack_signals"],
        source_path=str(transcript_path),
    )


def scan_agy_sessions(
    *,
    brain_root: Path = AGY_BRAIN_ROOT,
    limit: int = 12,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    """Discover and parse recent Antigravity (AGY) sessions sorted by recency."""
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
    """Read recent Hermes Agent sessions safely in read-only mode."""
    if not db_path.is_file():
        return []
    now = time.time()
    out: list[SessionSnapshot] = []
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=1.5)
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            """
            SELECT id, title, model, cwd, git_repo_root, started_at, ended_at,
                   last_activity_at, message_count, tool_call_count,
                   input_tokens, output_tokens, cache_read_tokens,
                   compression_fallback_streak, compression_overload_streak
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
            # Hermes stores cumulative session tokens; approximate active window occupancy cleanly
            msg_count = max(1, int(r["message_count"] or 1))
            est_ctx = min(raw_limit, int((in_tok + cache_tok) / max(1, min(msg_count, 8)))) if in_tok > compaction_ceiling else (in_tok + cache_tok)

            texts: list[tuple[str, str, str]] = []
            if r["cwd"]:
                texts.append(("tool", "CWD", str(r["cwd"])))
            if r["git_repo_root"]:
                texts.append(("tool", "GIT", str(r["git_repo_root"])))
            if r["title"]:
                texts.append(("user", "TITLE", str(r["title"])))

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

            out.append(
                SessionSnapshot(
                    session_id=f"hermes:{sid}",
                    runtime="hermes",
                    title=str(r["title"] or f"Hermes · {signals['dominant_entity'] or sid[:8]}"),
                    model=model,
                    is_active=(r["ended_at"] is None and (now - last_ts) <= 1800.0),
                    started_at=round(started_at, 1),
                    last_activity_at=round(last_ts, 1),
                    duration_min=duration_min,
                    turn_count=max(1, msg_count // 2),
                    step_count=msg_count,
                    tool_call_count=int(r["tool_call_count"] or 0),
                    mutation_count=signals["mutation_count"],
                    read_count=signals["read_count"],
                    error_count=signals["error_count"],
                    current_context_tokens=est_ctx,
                    raw_context_limit=raw_limit,
                    compaction_ceiling=compaction_ceiling,
                    context_fill_ratio=fill,
                    raw_fill_ratio=raw_fill,
                    token_velocity_per_min=vel,
                    est_minutes_to_compaction=est_min,
                    est_turns_to_compaction=round(rem / max(2500, est_ctx / max(1, msg_count)), 1) if est_ctx > 0 else None,
                    compression_streaks=streaks,
                    explicit_bot_request=signals["explicit_bot_request"],
                    dominant_entity=signals["dominant_entity"],
                    dominant_entity_type=signals["dominant_entity_type"],
                    dominant_share=signals["dominant_share"],
                    entity_counts=signals["entity_counts"],
                    workspace_path=signals["workspace_path"] or str(r["git_repo_root"] or r["cwd"] or ""),
                    domain=signals["domain"],
                    ports=signals["ports"],
                    extensions=signals["extensions"],
                    key_files=signals["key_files"],
                    verified_commands=signals["verified_commands"],
                    pitfalls=signals["pitfalls"],
                    user_prompts=signals["user_prompts"],
                    token_series=[{"step": 1, "tokens": max(1000, int(est_ctx * 0.45)), "output": 0, "ts": started_at}, {"step": msg_count, "tokens": est_ctx, "output": int(r["output_tokens"] or 0), "ts": last_ts}],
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
    return out


def build_synthetic_snapshot(payload: dict[str, Any]) -> SessionSnapshot:
    """
    Build a SessionSnapshot from an arbitrary API payload or Calibration Lab scenario.
    Allows deterministic stress-testing of over-botting & under-botting edge cases.
    """
    now = time.time()
    session_id = str(payload.get("session_id") or f"sim:{int(now * 1000)}")
    runtime = str(payload.get("runtime") or "synthetic")
    model = str(payload.get("model") or "gemini-4-neon-high")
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

    # Allow explicit simulation overrides for token pressure, mutations, errors, etc.
    if payload.get("context_fill_ratio") is not None:
        fill = max(0.0, min(1.3, float(payload["context_fill_ratio"])))
        ctx_tokens = int(fill * compaction_ceiling)
    else:
        ctx_tokens = int(payload.get("current_context_tokens") or max(4_000, sum(len(t[2]) for t in texts) * 2))
        fill = round(min(1.0, ctx_tokens / max(1, compaction_ceiling)), 4)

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
        {"step": i + 1, "tokens": int(ctx_tokens * ((i + 1) / 6.0)), "output": 800, "ts": now - (5 - i) * 60}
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
        raw_context_limit=raw_limit,
        compaction_ceiling=compaction_ceiling,
        context_fill_ratio=round(fill, 4),
        raw_fill_ratio=round(min(1.0, ctx_tokens / max(1, raw_limit)), 4),
        token_velocity_per_min=vel,
        est_minutes_to_compaction=est_min,
        est_turns_to_compaction=est_turns,
        compression_streaks=int(payload.get("compression_streaks") or 0),
        explicit_bot_request=bool(payload.get("explicit_bot_request", signals["explicit_bot_request"])),
        dominant_entity=str(payload.get("dominant_entity") or signals["dominant_entity"]),
        dominant_entity_type=str(payload.get("dominant_entity_type") or signals["dominant_entity_type"]),
        dominant_share=float(payload.get("dominant_share") if payload.get("dominant_share") is not None else signals["dominant_share"]),
        entity_counts=payload.get("entity_counts") if isinstance(payload.get("entity_counts"), dict) else signals["entity_counts"],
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
    agy_limit: int = 10,
    hermes_limit: int = 5,
    max_age_sec: float = 86_400.0,
) -> list[SessionSnapshot]:
    """Return combined live AGY + Hermes snapshots sorted by activity and recency."""
    snaps = scan_agy_sessions(limit=agy_limit, max_age_sec=max_age_sec)
    snaps.extend(scan_hermes_sessions(limit=hermes_limit, max_age_sec=max_age_sec))
    snaps.sort(key=lambda s: (1 if s.is_active else 0, s.last_activity_at), reverse=True)
    return snaps
