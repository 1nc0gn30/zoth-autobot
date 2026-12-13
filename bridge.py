#!/usr/bin/env python3
"""
Zoth AutoBot v2.4.0 — Persistent Governor State, Decision Ledger,
Zoth Bot OS (:8190) & Chronicle Vault (:8161) Bridge.

Hardening upgrades in v2.4.0:
  - Inter-process fcntl.flock + fsync() atomic writes with automatic tmp cleanup.
  - Key-scoped atomic patch helpers (update_policy, commit_scan_memory) eliminating
    lost-update TOCTOU races between background scans, HTTP POSTs, CLI, and MCP.
  - Fast EOF tail-reading & 5 MiB rotation for ledger.jsonl + collision-free event IDs.
  - Non-destructive EVOLVE_BOT local/remote merging, safe remote memory migration before
    DELETE on fleet consolidation, and accurate Bot OS sync/memory telemetry.
  - Chronicle Vault circuit-breaker only trips on network/5xx (never 4xx), accurate
    vault_online reporting even with empty handoffs, HTTP(S) scheme + 1 MiB read caps,
    and in-place refreshable Vault guardrail blocks.
  - Symmetric bounded feedback calibration with proportional hysteresis scaling.
"""

from __future__ import annotations

import contextlib
import copy
import fcntl
import json
import math
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from governor import GovernorPolicy, _build_injectable_bot_context
import git_enricher
import lifecycle
import synthesizer
from synthesizer import sanitize_prompt_fragment, slugify, strict_slugify

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
BOT_OS_BASE_URL = os.environ.get("ZOTH_BOT_OS_URL", "http://127.0.0.1:8190").rstrip("/")
VAULT_BASE_URL = os.environ.get("ZOTH_VAULT_URL", "http://127.0.0.1:8161").rstrip("/")

_LOCK = threading.RLock()
_FILE_THREAD_LOCK = threading.RLock()
_BOT_OS_EPOCH = 0
_VAULT_EPOCH = 0
_BOT_OS_CACHE: dict[str, Any] = {"fetched_at": 0.0, "online": False, "bots": []}
BOT_OS_FETCH_TTL_SEC = 10.0

_VAULT_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_VAULT_OFFLINE_UNTIL: dict[str, float] = {}
_VAULT_HEALTH_CACHE: dict[str, tuple[float, bool]] = {}
VAULT_RECALL_TTL_SEC = 45.0
VAULT_OFFLINE_TTL_SEC = 10.0
VAULT_RECALL_TIMEOUT_SEC = 1.0
VAULT_CACHE_MAX_ENTRIES = 64

MAX_HTTP_RESPONSE_BYTES = 1_048_576
MAX_HTTP_ERROR_BYTES = 262_144
MAX_LEDGER_BYTES = 5 * 1024 * 1024
LEDGER_ROTATE_KEEP_LINES = 1500
MAX_FORGED_SESSIONS = 200
MAX_SNOOZE_MINUTES = 10_080  # 7 days

_VAULT_GUARD_START = "Chronicle Vault Continuity Guardrails:"
_VAULT_GUARD_END = "End Chronicle Vault Continuity Guardrails."


def _bot_os_base_url() -> str:
    return os.environ.get("ZOTH_BOT_OS_URL", BOT_OS_BASE_URL).rstrip("/")


def _vault_base_url() -> str:
    return os.environ.get("ZOTH_VAULT_URL", VAULT_BASE_URL).rstrip("/")


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        return float(val)
    except (TypeError, ValueError):
        return default


def invalidate_bot_os_cache() -> None:
    global _BOT_OS_EPOCH
    with _LOCK:
        _BOT_OS_EPOCH += 1
        _BOT_OS_CACHE["fetched_at"] = 0.0
        _BOT_OS_CACHE["bots"] = []


def invalidate_vault_cache() -> None:
    global _VAULT_EPOCH
    with _LOCK:
        _VAULT_EPOCH += 1
        _VAULT_CACHE.clear()
        _VAULT_OFFLINE_UNTIL.clear()
        _VAULT_HEALTH_CACHE.clear()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def get_data_dir() -> Path:
    override = os.environ.get("ZOTH_AUTOBOT_DATA_DIR", "").strip()
    d = Path(override).expanduser() if override else DATA_DIR
    d.mkdir(parents=True, exist_ok=True)
    return d


def _state_file() -> Path:
    return get_data_dir() / "governor_state.json"


def _ledger_file() -> Path:
    return get_data_dir() / "ledger.jsonl"


def _lock_file() -> Path:
    return get_data_dir() / ".state.lock"


@contextlib.contextmanager
def _state_file_lock() -> Iterator[None]:
    """Serialize state & ledger I/O across both threads and OS processes without blocking HTTP cache reads."""
    with _FILE_THREAD_LOCK:
        lf = _lock_file()
        lf.parent.mkdir(parents=True, exist_ok=True)
        with lf.open("a+b") as fh:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _default_state() -> dict[str, Any]:
    return {
        "version": 2,
        "policy": GovernorPolicy().to_dict(),
        "session_memory": {},
        "snoozed_entities": {},
        "recent_spawn_timestamps": [],
        "forged_sessions": {},
        "local_bots": {},
        "deleted_bots": {},
        "bot_activity": [],
        "calibration": {
            "accepted": 0,
            "dismissed_overbot": 0,
            "forced_underbot": 0,
            "evolved": 0,
            "routed_existing": 0,
            "threshold_adjustments": 0,
            "per_runtime": {},
        },
        "updated_at": _now_iso(),
    }


def _push_bot_activity_unlocked(
    state: dict[str, Any],
    *,
    action: str,
    bot_id: str,
    bot_name: str,
    detail: str = "",
    runtime: str = "",
    session_id: str = "",
    fields_changed: list[str] | None = None,
) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "id": f"act_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}",
        "at": _now_iso(),
        "action": str(action or "EVENT").upper(),
        "bot_id": strict_slugify(bot_id) or str(bot_id or ""),
        "bot_name": str(bot_name or bot_id or "Bot")[:80],
        "runtime": str(runtime or "").lower()[:24],
        "session_id": str(session_id or "")[:120],
        "detail": sanitize_prompt_fragment(detail, max_len=240, untrusted=True),
    }
    if fields_changed:
        ev["fields_changed"] = [str(f)[:40] for f in fields_changed[:12]]
    hist = state.setdefault("bot_activity", [])
    if not isinstance(hist, list):
        hist = []
        state["bot_activity"] = hist
    hist.append(ev)
    if len(hist) > 400:
        state["bot_activity"] = hist[-400:]
    return ev


def _prune_state_in_place(state: dict[str, Any], *, now_ts: float | None = None) -> None:
    t_now = now_ts if now_ts is not None else time.time()
    # Prune expired snoozed_entities so stale chips never linger
    raw_snoozes = state.get("snoozed_entities")
    if isinstance(raw_snoozes, dict):
        state["snoozed_entities"] = {
            k: round(float(v), 1)
            for k, v in raw_snoozes.items()
            if k and isinstance(v, (int, float)) and float(v) > t_now
        }
    else:
        state["snoozed_entities"] = {}

    # Prune spawns older than 2h or in the future
    raw_spawns = state.get("recent_spawn_timestamps")
    if isinstance(raw_spawns, list):
        state["recent_spawn_timestamps"] = [
            float(ts) for ts in raw_spawns
            if isinstance(ts, (int, float)) and 0.0 <= (t_now - float(ts)) <= 7200.0
        ][-30:]
    else:
        state["recent_spawn_timestamps"] = []

    # Cap forged_sessions to latest MAX_FORGED_SESSIONS
    raw_forged = state.get("forged_sessions")
    if isinstance(raw_forged, dict) and len(raw_forged) > MAX_FORGED_SESSIONS:
        ordered = sorted(
            raw_forged.items(),
            key=lambda kv: str((kv[1] or {}).get("at") if isinstance(kv[1], dict) else ""),
            reverse=True,
        )[:MAX_FORGED_SESSIONS]
        state["forged_sessions"] = dict(ordered)

    # Cap deleted_bots (100) and bot_activity (400)
    raw_del = state.get("deleted_bots")
    if not isinstance(raw_del, dict):
        state["deleted_bots"] = {}
    elif len(raw_del) > 100:
        ordered_d = sorted(
            raw_del.items(),
            key=lambda kv: str((kv[1] or {}).get("deleted_at") if isinstance(kv[1], dict) else ""),
            reverse=True,
        )[:100]
        state["deleted_bots"] = dict(ordered_d)

    raw_act = state.get("bot_activity")
    if not isinstance(raw_act, list):
        state["bot_activity"] = []
    elif len(raw_act) > 400:
        state["bot_activity"] = raw_act[-400:]


def _load_state_unlocked() -> dict[str, Any]:
    path = _state_file()
    if not path.is_file():
        return _default_state()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return _default_state()
        merged = _default_state()
        merged.update(raw)
        merged["policy"] = GovernorPolicy.from_dict(raw.get("policy")).to_dict()
        if not isinstance(merged.get("calibration"), dict):
            merged["calibration"] = _default_state()["calibration"]
        _prune_state_in_place(merged)
        return merged
    except Exception:
        # Quarantine corrupt state file instead of silently wiping operator bots/policy on next save
        try:
            quarantine = path.with_suffix(f".corrupt.{int(time.time())}")
            os.replace(path, quarantine)
        except OSError:
            pass
        return _default_state()


def _save_state_unlocked(state: dict[str, Any]) -> None:
    path = _state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    _prune_state_in_place(state)
    state["updated_at"] = _now_iso()
    tmp = path.with_suffix(f".tmp.{os.getpid()}.{threading.get_ident()}")
    try:
        payload = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
        with tmp.open("w", encoding="utf-8") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass
        raise


def load_state() -> dict[str, Any]:
    with _state_file_lock():
        return _load_state_unlocked()


def save_state(state: dict[str, Any]) -> None:
    with _state_file_lock():
        _save_state_unlocked(state)


def update_policy(patch: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """Atomically validate and merge a policy patch without clobbering concurrent state."""
    validated = GovernorPolicy.validate_patch(patch)
    with _state_file_lock():
        state = _load_state_unlocked()
        old_pol = dict(state.get("policy") or GovernorPolicy().to_dict())
        new_pol = GovernorPolicy.from_dict({**old_pol, **validated}).to_dict()
        state["policy"] = new_pol
        _save_state_unlocked(state)
    return old_pol, new_pol


def commit_scan_memory(
    session_mem_updates: dict[str, dict[str, Any]],
    *,
    pruned_keep_ids: set[str] | None = None,
    forged_session_updates: dict[str, dict[str, Any]] | None = None,
) -> bool:
    """
    Atomically merge ONLY scan-owned session_memory (and optional forged_sessions)
    onto the freshest on-disk state. Never overwrites concurrent policy, local_bots,
    calibration, or snoozed_entities updates. Returns True if disk was written.
    """
    with _state_file_lock():
        state = _load_state_unlocked()
        cur_mem = dict(state.get("session_memory") or {})
        dirty = False

        for sid, next_rec in (session_mem_updates or {}).items():
            prev_rec = cur_mem.get(sid) if isinstance(cur_mem.get(sid), dict) else None
            if (
                prev_rec is None
                or prev_rec.get("decision") != next_rec.get("decision")
                or prev_rec.get("dominant_entity") != next_rec.get("dominant_entity")
                or prev_rec.get("dwell_ticks") != next_rec.get("dwell_ticks")
                or abs(float(prev_rec.get("composite_score") or 0.0) - float(next_rec.get("composite_score") or 0.0)) >= 0.01
            ):
                cur_mem[sid] = next_rec
                dirty = True

        if pruned_keep_ids is not None and len(cur_mem) > 60:
            filtered = {k: v for k, v in cur_mem.items() if k in pruned_keep_ids}
            if len(filtered) != len(cur_mem):
                cur_mem = filtered
                dirty = True

        if forged_session_updates:
            fs = dict(state.get("forged_sessions") or {})
            for sid, info in forged_session_updates.items():
                if fs.get(sid) != info:
                    fs[sid] = info
                    dirty = True
            state["forged_sessions"] = fs

        if dirty:
            state["session_memory"] = cur_mem
            _save_state_unlocked(state)
        return dirty


def append_ledger(entry: dict[str, Any]) -> dict[str, Any]:
    rec = {
        "id": f"ev_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}",
        "ts": round(time.time(), 2),
        "created_at": _now_iso(),
        **entry,
    }
    line = json.dumps(rec, ensure_ascii=False) + "\n"
    with _state_file_lock():
        path = _ledger_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line)
            fh.flush()
        # Auto-rotate when ledger grows past 5 MiB
        try:
            if path.stat().st_size > MAX_LEDGER_BYTES:
                tail_lines = _tail_lines(path, LEDGER_ROTATE_KEEP_LINES)
                tmp = path.with_suffix(f".tmp.{os.getpid()}.{threading.get_ident()}")
                with tmp.open("w", encoding="utf-8") as tfh:
                    tfh.write("\n".join(tail_lines) + ("\n" if tail_lines else ""))
                    tfh.flush()
                    os.fsync(tfh.fileno())
                os.replace(tmp, path)
        except Exception:
            pass
    return rec


def _tail_lines(path: Path, count: int) -> list[str]:
    """Read the last `count` lines efficiently by seeking backwards from EOF."""
    if not path.is_file() or count <= 0:
        return []
    chunk_size = 16384
    data = b""
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        pos = fh.tell()
        while pos > 0 and data.count(b"\n") <= count + 1:
            read_sz = min(chunk_size, pos)
            pos -= read_sz
            fh.seek(pos)
            data = fh.read(read_sz) + data
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[-count:]


def read_ledger(limit: int = 40, *, event_type: str = "") -> list[dict[str, Any]]:
    capped = max(1, min(200, int(limit or 40)))
    ev_filter = (event_type or "").strip().lower()
    with _state_file_lock():
        path = _ledger_file()
        if not path.is_file():
            return []
        try:
            # Read deeper tail when filtering by type so matches aren't starved
            read_n = max(capped + 8, 240) if ev_filter else (capped + 8)
            lines = _tail_lines(path, read_n)
        except Exception:
            return []
    out: list[dict[str, Any]] = []
    for ln in reversed(lines):
        if len(out) >= capped:
            break
        try:
            obj = json.loads(ln)
            if not isinstance(obj, dict):
                continue
            if ev_filter:
                blob = f"{obj.get('event') or ''} {obj.get('type') or ''} {obj.get('action') or ''}".lower()
                if ev_filter not in blob:
                    continue
            out.append(obj)
        except Exception:
            continue
    return out


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    timeout: float = 2.5,
) -> tuple[int, dict[str, Any]]:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return 0, {"ok": False, "error": f"Disallowed URL scheme: {parsed.scheme}"}
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        # Scheme strictly validated as http/https above
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            raw = resp.read(MAX_HTTP_RESPONSE_BYTES + 1)
            if len(raw) > MAX_HTTP_RESPONSE_BYTES:
                return resp.status, {"ok": False, "error": "Upstream response exceeded 1 MiB limit"}
            txt = raw.decode("utf-8", errors="replace").strip()
            if not txt:
                return resp.status, {}
            obj = json.loads(txt)
            return resp.status, obj if isinstance(obj, dict) else {"data": obj}
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(MAX_HTTP_ERROR_BYTES).decode("utf-8", errors="replace").strip()
            obj = json.loads(raw) if raw else {"ok": False, "error": str(exc)}
            return exc.code, obj if isinstance(obj, dict) else {"ok": False, "data": obj}
        except Exception:
            return exc.code, {"ok": False, "error": str(exc)}
    except Exception as exc:
        return 0, {"ok": False, "error": str(exc)}


def _empty_vault_continuity(
    query: str,
    project: str,
    vault_url: str,
    *,
    error: str = "",
    cached: bool = False,
    cache_age_sec: float = 0.0,
) -> dict[str, Any]:
    return {
        "ok": True,
        "vault_online": False,
        "fallback": True,
        "vault_url": vault_url,
        "cached": cached,
        "cache_age_sec": round(max(0.0, cache_age_sec), 2),
        "query": query,
        "project": project,
        "open_loops_count": 0,
        "high_severity_count": 0,
        "breakage_warnings": [],
        "repetition_alerts": [],
        "related_memories": [],
        "innovation_ideas": [],
        "warning_lines": [],
        "injectable_brief": "",
        "error": error,
    }


def _compact_vault_payload(
    raw: dict[str, Any],
    *,
    query: str,
    project: str,
    vault_url: str,
    from_overview: bool = False,
) -> dict[str, Any]:
    raw_warnings = raw.get("items") if from_overview else raw.get("breakage_warnings")
    warnings_src: list[Any] = raw_warnings if isinstance(raw_warnings, list) else []
    warnings: list[dict[str, Any]] = []
    for item in warnings_src[:5]:
        if not isinstance(item, dict):
            continue
        if from_overview and str(item.get("item_type") or "unfinished") != "unfinished":
            continue
        warnings.append({
            "id": item.get("id"),
            "conversation_id": str(item.get("conversation_id") or ""),
            "family": str(item.get("family") or ""),
            "project": str(item.get("project") or ""),
            "title": str(item.get("title") or "")[:140],
            "snippet": str(item.get("snippet") or "")[:240],
            "severity": str(item.get("severity") or "medium").lower(),
            "status": str(item.get("status") or "open").lower(),
            "timestamp_iso": str(item.get("timestamp_iso") or ""),
            "match_score": _safe_int(item.get("match_score"), 0),
        })

    raw_alerts = raw.get("repetition_alerts")
    alerts_src: list[Any] = raw_alerts if isinstance(raw_alerts, list) else []
    alerts: list[dict[str, Any]] = []
    for item in alerts_src[:3]:
        if not isinstance(item, dict):
            continue
        alerts.append({
            "type": str(item.get("type") or "alert"),
            "title": str(item.get("title") or "")[:120],
            "detail": str(item.get("detail") or "")[:220],
        })

    raw_mems = raw.get("related_memories")
    mems_src: list[Any] = raw_mems if isinstance(raw_mems, list) else []
    memories: list[dict[str, Any]] = []
    for item in mems_src[:4]:
        if not isinstance(item, dict):
            continue
        memories.append({
            "id": str(item.get("id") or ""),
            "family": str(item.get("family") or ""),
            "profile": str(item.get("profile") or ""),
            "project": str(item.get("project") or ""),
            "title": str(item.get("title") or "")[:120],
            "outcome_status": str(item.get("outcome_status") or ""),
            "friction_score": _safe_float(item.get("friction_score"), 0.0),
            "started_iso": str(item.get("started_iso") or ""),
            "relevance": _safe_float(item.get("relevance"), 0.0),
        })

    raw_ideas = raw.get("innovation_ideas")
    ideas_src: list[Any] = raw_ideas if isinstance(raw_ideas, list) else []
    ideas: list[dict[str, Any]] = []
    for item in ideas_src[:3]:
        if not isinstance(item, dict):
            continue
        ideas.append({
            "id": item.get("id"),
            "project": str(item.get("project") or ""),
            "title": str(item.get("title") or "")[:120],
            "snippet": str(item.get("snippet") or "")[:200],
        })

    warning_lines: list[str] = []
    for w in warnings[:3]:
        sev = w["severity"].upper()
        scope = ":".join(p for p in (w["family"], w["project"]) if p) or "vault"
        snip = w["snippet"].replace("\n", " ").strip()[:130]
        line = f"[{sev}|{scope}] {w['title']}" + (f" — {snip}" if snip else "")
        warning_lines.append(line[:240])
    for al in alerts[:1]:
        if al["title"]:
            warning_lines.append(f"[ALERT] {al['title']}: {al['detail']}"[:240])

    brief = str(raw.get("injectable_brief") or "").strip()[:1200]
    high_cnt = sum(1 for w in warnings if w["severity"] == "high")
    return {
        "ok": True,
        "vault_online": True,
        "fallback": False,
        "vault_url": vault_url,
        "cached": False,
        "cache_age_sec": 0.0,
        "query": query,
        "project": project,
        "open_loops_count": len(warnings),
        "high_severity_count": high_cnt,
        "breakage_warnings": warnings,
        "repetition_alerts": alerts,
        "related_memories": memories,
        "innovation_ideas": ideas,
        "warning_lines": warning_lines,
        "injectable_brief": brief,
        "error": "",
    }


def check_vault_online(*, force: bool = False) -> bool:
    """Lightweight TTL-cached health check so vault_online is accurate even when handoffs == []."""
    vault_url = _vault_base_url()
    if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1" and not os.environ.get("ZOTH_VAULT_URL"):
        return False
    now_ts = time.time()
    with _LOCK:
        req_epoch = _VAULT_EPOCH
        if not force:
            if float(_VAULT_OFFLINE_UNTIL.get(vault_url, 0.0)) > now_ts:
                return False
            hit = _VAULT_HEALTH_CACHE.get(vault_url)
            if hit:
                ttl = VAULT_RECALL_TTL_SEC if hit[1] else VAULT_OFFLINE_TTL_SEC
                if (now_ts - hit[0]) < ttl:
                    return hit[1]
    code, payload = _http_json(f"{vault_url}/health", method="GET", timeout=0.6)
    online = code == 200 and isinstance(payload, dict)
    with _LOCK:
        if _VAULT_EPOCH == req_epoch:
            _VAULT_HEALTH_CACHE[vault_url] = (now_ts, online)
            if online:
                _VAULT_OFFLINE_UNTIL.pop(vault_url, None)
            elif code == 0 or code >= 500:
                _VAULT_OFFLINE_UNTIL[vault_url] = now_ts + VAULT_OFFLINE_TTL_SEC
    return online


def fetch_vault_continuity(
    query: str,
    *,
    project: str = "",
    force: bool = False,
    timeout: float = VAULT_RECALL_TIMEOUT_SEC,
) -> dict[str, Any]:
    """
    TTL-cached, graceful-fallback Chronicle Vault (:8161) continuity recall bridge.
    Strictly caps HTTP timeout at <= 1.0s and uses a short offline circuit-breaker
    (tripped only on network/5xx errors, never 4xx) so AutoBot stays resilient.
    """
    q = (query or "").strip()
    proj = (project or "").strip()
    vault_url = _vault_base_url()

    # In test mode, avoid probing production :8161 unless ZOTH_VAULT_URL is explicitly pointed at a test target
    if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1" and not os.environ.get("ZOTH_VAULT_URL"):
        return _empty_vault_continuity(q, proj, vault_url, error="test_mode_skipped")

    now_ts = time.time()
    cache_key = (vault_url, q.lower(), proj.lower())

    with _LOCK:
        req_epoch = _VAULT_EPOCH
        if not force:
            entry = _VAULT_CACHE.get(cache_key)
            if entry is not None:
                age = now_ts - float(entry["fetched_at"])
                ttl = VAULT_RECALL_TTL_SEC if entry["data"].get("vault_online") else VAULT_OFFLINE_TTL_SEC
                if age < ttl:
                    out = copy.deepcopy(entry["data"])
                    out["cached"] = True
                    out["cache_age_sec"] = round(age, 2)
                    return out
            offline_until = float(_VAULT_OFFLINE_UNTIL.get(vault_url, 0.0))
            if offline_until > now_ts:
                return _empty_vault_continuity(
                    q,
                    proj,
                    vault_url,
                    error="vault_offline_backoff",
                    cached=True,
                    cache_age_sec=round(VAULT_OFFLINE_TTL_SEC - (offline_until - now_ts), 2),
                )

    eff_timeout = max(0.05, min(1.0, float(timeout or VAULT_RECALL_TIMEOUT_SEC)))
    from_overview = not q and not proj
    if from_overview:
        url = f"{vault_url}/api/continuity/overview?type=unfinished&status=open"
    else:
        params: dict[str, str] = {"q": q or proj}
        if proj:
            params["project"] = proj
        url = f"{vault_url}/api/continuity/recall?{urllib.parse.urlencode(params)}"

    code, payload = _http_json(url, method="GET", timeout=eff_timeout)
    if code == 200 and isinstance(payload, dict) and (
        "breakage_warnings" in payload or "related_memories" in payload or "items" in payload
    ):
        result = _compact_vault_payload(
            payload,
            query=q,
            project=proj,
            vault_url=vault_url,
            from_overview=from_overview,
        )
        with _LOCK:
            if _VAULT_EPOCH == req_epoch:
                _VAULT_OFFLINE_UNTIL.pop(vault_url, None)
                _VAULT_HEALTH_CACHE[vault_url] = (now_ts, True)
                if len(_VAULT_CACHE) >= VAULT_CACHE_MAX_ENTRIES:
                    oldest_key = min(_VAULT_CACHE.keys(), key=lambda k: float(_VAULT_CACHE[k]["fetched_at"]))
                    _VAULT_CACHE.pop(oldest_key, None)
                _VAULT_CACHE[cache_key] = {"fetched_at": now_ts, "data": copy.deepcopy(result)}
        return result

    err_msg = str(payload.get("error") or f"http_{code}") if isinstance(payload, dict) else f"http_{code}"
    fallback = _empty_vault_continuity(q, proj, vault_url, error=err_msg)
    with _LOCK:
        if _VAULT_EPOCH == req_epoch:
            # Only trip host-wide offline circuit-breaker on network/timeout (0) or 5xx — never 4xx
            if code == 0 or code >= 500:
                _VAULT_OFFLINE_UNTIL[vault_url] = now_ts + VAULT_OFFLINE_TTL_SEC
                _VAULT_HEALTH_CACHE[vault_url] = (now_ts, False)
            if len(_VAULT_CACHE) >= VAULT_CACHE_MAX_ENTRIES:
                oldest_key = min(_VAULT_CACHE.keys(), key=lambda k: float(_VAULT_CACHE[k]["fetched_at"]))
                _VAULT_CACHE.pop(oldest_key, None)
            _VAULT_CACHE[cache_key] = {"fetched_at": now_ts, "data": copy.deepcopy(fallback)}
    return fallback


def enrich_handoffs_with_vault(
    handoffs: list[dict[str, Any]],
    *,
    force: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    """Attach compact Chronicle Vault open loops & breakage warnings to cross-agent handoffs."""
    if not handoffs:
        return [], check_vault_online(force=force)
    enriched: list[dict[str, Any]] = []
    any_online = False
    for h in handoffs:
        if not isinstance(h, dict):
            continue
        item = dict(h)
        entity = str(item.get("entity") or "").strip()
        name = str(item.get("name") or "").strip()
        q = " ".join(part for part in dict.fromkeys([name, entity]) if part).strip()
        vc = fetch_vault_continuity(q, project=entity, force=force)
        if vc.get("vault_online"):
            any_online = True
        item["vault_continuity"] = {
            "vault_online": bool(vc.get("vault_online")),
            "cached": bool(vc.get("cached")),
            "open_loops_count": int(vc.get("open_loops_count") or 0),
            "high_severity_count": int(vc.get("high_severity_count") or 0),
            "breakage_warnings": list(vc.get("breakage_warnings") or [])[:3],
            "repetition_alerts": list(vc.get("repetition_alerts") or [])[:2],
            "related_memories_count": len(vc.get("related_memories") or []),
            "warning_lines": list(vc.get("warning_lines") or [])[:3],
        }
        enriched.append(item)
    return enriched, any_online


def _upsert_vault_guardrail_block(prompt: str, warning_lines: list[str]) -> str:
    clean_lines = [sanitize_prompt_fragment(ln, max_len=220, untrusted=True) for ln in warning_lines[:3]]
    clean_lines = [ln for ln in clean_lines if ln]
    if not clean_lines:
        return prompt
    guard_block = "\n".join([
        _VAULT_GUARD_START,
        *[f"- {ln}" for ln in clean_lines],
        _VAULT_GUARD_END,
    ])
    cur = str(prompt or "").rstrip()
    if _VAULT_GUARD_START in cur:
        pattern = re.compile(
            re.escape(_VAULT_GUARD_START) + r"[\s\S]*?(?:" + re.escape(_VAULT_GUARD_END) + r"|$)"
        )
        return pattern.sub(guard_block, cur, count=1).rstrip()
    return f"{cur}\n{guard_block}" if cur else guard_block


def enrich_blueprint_with_vault(
    blueprint: dict[str, Any],
    *,
    continuity: dict[str, Any] | None = None,
    force: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Idempotently enrich (and refresh in-place on evolve) a forged or evolved bot blueprint's
    system_prompt and pinned_memories with matching Chronicle Vault continuity warnings.
    """
    bp = dict(blueprint)
    bp_id = strict_slugify(str(bp.get("id") or bp.get("name") or "")) or slugify(str(bp.get("name") or ""))
    name = str(bp.get("name") or "").strip()
    domain = str(bp.get("domain") or "").strip()
    repo_tail = Path(str(bp.get("project_path") or "")).name if bp.get("project_path") else ""
    q = " ".join(part for part in dict.fromkeys([name, bp_id, repo_tail, domain]) if part).strip()

    vc = continuity if isinstance(continuity, dict) else fetch_vault_continuity(q, project=bp_id, force=force)
    warning_lines = [
        sanitize_prompt_fragment(ln, max_len=220, untrusted=True)
        for ln in list(vc.get("warning_lines") or [])[:3]
    ]
    warning_lines = [ln for ln in warning_lines if ln]

    if vc.get("vault_online") and warning_lines:
        bp["system_prompt"] = _upsert_vault_guardrail_block(str(bp.get("system_prompt") or ""), warning_lines)

        pinned = list(bp.get("pinned_memories") or [])
        existing_lower = " ".join(str(m).lower() for m in pinned)
        for line in warning_lines[:2]:
            mem_entry = f"[Vault Continuity] {line}"
            if line[:48].lower() not in existing_lower:
                pinned.append(mem_entry)
                existing_lower += " " + mem_entry.lower()
        bp["pinned_memories"] = pinned[:12]

    bp["vault_continuity"] = {
        "vault_online": bool(vc.get("vault_online")),
        "open_loops_count": int(vc.get("open_loops_count") or 0),
        "high_severity_count": int(vc.get("high_severity_count") or 0),
        "warning_lines": warning_lines,
        "breakage_warnings": list(vc.get("breakage_warnings") or [])[:3],
    }
    return bp, vc


def fetch_bot_os_bots(*, force: bool = False) -> tuple[bool, list[dict[str, Any]]]:
    """Fetch live bots from Zoth Bot OS (:8190/api/bots) with 10s TTL & generation-epoch caching."""
    if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1" and not os.environ.get("ZOTH_BOT_OS_URL"):
        return False, []
    now_ts = time.time()
    with _LOCK:
        start_epoch = _BOT_OS_EPOCH
        if not force and _BOT_OS_CACHE["fetched_at"] > 0 and (now_ts - float(_BOT_OS_CACHE["fetched_at"])) < BOT_OS_FETCH_TTL_SEC:
            return bool(_BOT_OS_CACHE["online"]), copy.deepcopy(_BOT_OS_CACHE["bots"])
    code, payload = _http_json(f"{_bot_os_base_url()}/api/bots", timeout=1.8)
    online = code == 200 and isinstance(payload, dict) and isinstance(payload.get("bots"), list)
    bots = [b for b in payload["bots"] if isinstance(b, dict)] if online else []
    done_ts = time.time()
    with _LOCK:
        # Avoid overwriting cache with stale pre-invalidation response
        if _BOT_OS_EPOCH == start_epoch and done_ts >= float(_BOT_OS_CACHE["fetched_at"]):
            _BOT_OS_CACHE["fetched_at"] = done_ts
            _BOT_OS_CACHE["online"] = online
            _BOT_OS_CACHE["bots"] = copy.deepcopy(bots)
    return online, bots


def _fetch_remote_bot_detail(bot_id: str) -> dict[str, Any] | None:
    """Fetch a single remote bot's full detail including its memories from Zoth Bot OS."""
    if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1" and not os.environ.get("ZOTH_BOT_OS_URL"):
        return None
    code, payload = _http_json(
        f"{_bot_os_base_url()}/api/bots/{urllib.parse.quote(bot_id, safe='')}",
        method="GET",
        timeout=1.8,
    )
    if code == 200 and isinstance(payload, dict):
        bot = payload.get("bot") if isinstance(payload.get("bot"), dict) else payload
        if isinstance(bot, dict):
            # Normalize Bot OS `memories` objects into `pinned_memories` strings
            raw_mems = bot.get("memories") or payload.get("memories") or []
            if isinstance(raw_mems, list) and not bot.get("pinned_memories"):
                extracted: list[str] = []
                for m in raw_mems:
                    if isinstance(m, dict) and m.get("content"):
                        extracted.append(str(m["content"]).strip())
                    elif isinstance(m, str) and m.strip():
                        extracted.append(m.strip())
                if extracted:
                    bot = {**bot, "pinned_memories": extracted}
            return bot
    return None


def _sanitize_multiline_prompt(raw: Any, *, max_len: int = 3200) -> str:
    """Sanitize a multi-line bot system prompt while preserving paragraph/bullet line breaks."""
    lines: list[str] = []
    for ln in str(raw or "").replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        cleaned = sanitize_prompt_fragment(ln, max_len=320, untrusted=False)
        if cleaned or (lines and lines[-1] != ""):
            lines.append(cleaned)
    out = "\n".join(lines).strip()
    return out[:max_len].strip()


def _sanitize_hex_color(raw: Any, fallback: str) -> str:
    s = str(raw or "").strip()
    if re.fullmatch(r"#[0-9a-fA-F]{3,8}", s):
        return s
    return fallback


def get_unified_bots(*, force_refresh: bool = False, state: dict[str, Any] | None = None) -> dict[str, Any]:
    """Merge live Zoth Bot OS bots + local AutoBot catalog (deduplicated by strict slug, suppressing Trash)."""
    st = state if isinstance(state, dict) else load_state()
    deleted_ids = {strict_slugify(str(k)) for k in (st.get("deleted_bots") or {}).keys() if str(k or "").strip()}
    deleted_ids.discard("")
    bot_os_online, remote_bots = fetch_bot_os_bots(force=force_refresh)
    merged: dict[str, dict[str, Any]] = {}
    for b in remote_bots:
        raw_remote_id = str(b.get("id") or "")
        bid = strict_slugify(raw_remote_id or str(b.get("name") or ""))
        if not bid or bid in deleted_ids:
            continue
        merged[bid] = {**b, "id": bid, "remote_id": raw_remote_id or bid, "source": "zoth-bot-os"}
    for bid, b in (st.get("local_bots") or {}).items():
        if isinstance(b, dict):
            clean_bid = strict_slugify(str(bid))
            if not clean_bid or clean_bid in deleted_ids:
                continue
            if clean_bid in merged:
                merged[clean_bid] = {
                    **b,
                    **merged[clean_bid],
                    "archetype_label": b.get("archetype_label") or merged[clean_bid].get("archetype_label"),
                    "synced_to_bot_os": True,
                }
            else:
                merged[clean_bid] = {**b, "id": clean_bid, "source": "zoth-autobot", "synced_to_bot_os": False}
    bots_list = sorted(merged.values(), key=lambda x: str(x.get("updated_at") or x.get("created_at") or ""), reverse=True)
    return {
        "ok": True,
        "bot_os_online": bot_os_online,
        "bot_os_url": _bot_os_base_url(),
        "count": len(bots_list),
        "bots": bots_list,
    }


def _merge_unique_str_list(*lists: Any, max_items: int = 14) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for src in lists:
        if not isinstance(src, (list, tuple)):
            continue
        for item in src:
            clean = str(item or "").strip()
            low = re.sub(r"\s+", " ", clean.lower())
            if clean and low not in seen:
                seen.add(low)
                out.append(clean)
            if len(out) >= max_items:
                return out
    return out


def _sync_bot_to_bot_os(
    bot_id: str,
    record: dict[str, Any],
    *,
    action: str,
    memories_to_push: list[str],
) -> tuple[bool, dict[str, Any], str, int, int]:
    """Push forged or evolved bot safely to Zoth Bot OS (:8190), preserving customized remote metadata on EVOLVE_BOT."""
    bot_os_url = _bot_os_base_url()
    if action == "EVOLVE_BOT":
        # Non-destructive upsert: omit empty metadata keys so Bot OS doesn't wipe customized domain/path/prompt
        payload: dict[str, Any] = {
            "id": bot_id,
            "name": record.get("name"),
            "keywords": record.get("keywords", []),
        }
        for key in ("tagline", "project_path", "domain", "default_engine", "default_model", "color", "accent_color"):
            val = record.get(key)
            if isinstance(val, str) and val.strip():
                payload[key] = val
    else:
        pinned = list(record.get("pinned_memories") or [])
        payload = {
            "id": bot_id,
            "name": record.get("name"),
            "tagline": record.get("tagline", ""),
            "project_path": record.get("project_path", ""),
            "domain": record.get("domain", ""),
            "default_engine": record.get("default_engine", "agy"),
            "default_model": record.get("default_model", ""),
            "system_prompt": record.get("system_prompt", ""),
            "color": record.get("color", "#111622"),
            "accent_color": record.get("accent_color", "#D4AF37"),
            "keywords": record.get("keywords", []),
            "auto_created": True,
            "initial_memory": pinned[0] if pinned else "",
        }

    code, resp = _http_json(f"{bot_os_url}/api/bots", method="POST", body=payload, timeout=2.5)
    if code not in (200, 201) or not isinstance(resp, dict) or not resp.get("ok"):
        err = str(resp.get("error") or f"http_{code}") if isinstance(resp, dict) else f"http_{code}"
        return False, resp if isinstance(resp, dict) else {}, err, 0, len(memories_to_push)

    mems_ok = 0
    mems_failed = 0
    for mem_text in memories_to_push[:6]:
        mc, mr = _http_json(
            f"{bot_os_url}/api/bots/{urllib.parse.quote(bot_id, safe='')}/memories",
            method="POST",
            body={"content": mem_text, "kind": "decision", "pinned": True, "source": "zoth-autobot"},
            timeout=1.8,
        )
        if mc in (200, 201) and isinstance(mr, dict) and mr.get("ok", True):
            mems_ok += 1
        else:
            mems_failed += 1
    return True, resp, "", mems_ok, mems_failed


def forge_or_evolve_bot(
    blueprint: dict[str, Any],
    *,
    action: str = "FORGE_BOT",
    session_id: str = "",
    evolution_delta: list[str] | None = None,
    sync_to_bot_os: bool = True,
) -> dict[str, Any]:
    """
    Persist a forged or evolved bot locally AND sync it live to Zoth Bot OS (:8190/api/bots),
    enriching its prompt & memories with open Chronicle Vault (:8161) continuity warnings when available.
    """
    clean_action = str(action or "FORGE_BOT").strip().upper()
    if clean_action not in {"FORGE_BOT", "EVOLVE_BOT"}:
        raise ValueError(f"Unsupported action: {action} (expected FORGE_BOT or EVOLVE_BOT)")
    if not isinstance(blueprint, dict) or not str(blueprint.get("name") or "").strip():
        raise ValueError("Blueprint with non-empty 'name' is required")

    enriched_bp, vault_continuity = enrich_blueprint_with_vault(blueprint)
    bot_id = strict_slugify(str(enriched_bp.get("id") or enriched_bp.get("name"))) or slugify(str(enriched_bp.get("name")))
    now_ts = time.time()
    now_iso = _now_iso()

    with _state_file_lock():
        state = _load_state_unlocked()
        existing_local = (state.get("local_bots") or {}).get(bot_id)
        if not isinstance(existing_local, dict):
            existing_local = None

        delta = [str(x).strip() for x in (evolution_delta or []) if str(x or "").strip()]
        if vault_continuity.get("vault_online") and vault_continuity.get("warning_lines"):
            delta_low = " ".join(x.lower() for x in delta)
            for wl in list(vault_continuity.get("warning_lines") or [])[:2]:
                entry = f"[Vault Continuity] {wl}"
                if wl[:48].lower() not in delta_low:
                    delta.append(entry)
                    delta_low += " " + entry.lower()

        if clean_action == "EVOLVE_BOT" and existing_local:
            # Additive merge: preserve prior memories/keywords/guardrails/prompt & persist evolution_delta locally
            merged_pinned = _merge_unique_str_list(
                existing_local.get("pinned_memories"),
                delta,
                enriched_bp.get("pinned_memories"),
                max_items=14,
            )
            merged_keywords = _merge_unique_str_list(
                existing_local.get("keywords"),
                enriched_bp.get("keywords"),
                max_items=16,
            )
            merged_guardrails = _merge_unique_str_list(
                existing_local.get("guardrails"),
                enriched_bp.get("guardrails"),
                max_items=12,
            )
            merged_cmds = _merge_unique_str_list(
                existing_local.get("verified_commands"),
                enriched_bp.get("verified_commands"),
                max_items=8,
            )
            base_prompt = str(existing_local.get("system_prompt") or enriched_bp.get("system_prompt") or "")
            if vault_continuity.get("vault_online") and vault_continuity.get("warning_lines"):
                base_prompt = _upsert_vault_guardrail_block(base_prompt, list(vault_continuity["warning_lines"]))
            record = {
                **existing_local,
                **{k: v for k, v in enriched_bp.items() if v not in (None, "", [])},
                "id": bot_id,
                "system_prompt": base_prompt,
                "pinned_memories": merged_pinned,
                "memory_count": len(merged_pinned),
                "keywords": merged_keywords,
                "guardrails": merged_guardrails,
                "verified_commands": merged_cmds,
                "updated_at": now_iso,
                "created_at": existing_local.get("created_at") or now_iso,
                "last_session_id": session_id or existing_local.get("last_session_id", ""),
                "governor_action": clean_action,
            }
        else:
            merged_pinned = _merge_unique_str_list(
                enriched_bp.get("pinned_memories"),
                delta if clean_action == "EVOLVE_BOT" else [],
                max_items=14,
            )
            record = {
                **(existing_local or {}),
                **{k: v for k, v in enriched_bp.items() if k != "fresh_memories"},
                "id": bot_id,
                "pinned_memories": merged_pinned,
                "memory_count": len(merged_pinned),
                "updated_at": now_iso,
                "created_at": (existing_local or {}).get("created_at") or now_iso,
                "last_session_id": session_id,
                "governor_action": clean_action,
            }

        state.setdefault("local_bots", {})[bot_id] = record
        state.setdefault("deleted_bots", {}).pop(bot_id, None)
        if clean_action == "FORGE_BOT":
            spawns = [ts for ts in (state.get("recent_spawn_timestamps") or []) if 0.0 <= (now_ts - ts) <= 3600.0]
            spawns.append(now_ts)
            state["recent_spawn_timestamps"] = spawns[-20:]
            state["calibration"]["accepted"] = int(state["calibration"].get("accepted", 0)) + 1
            if session_id:
                state.setdefault("forged_sessions", {})[session_id] = {"bot_id": bot_id, "at": now_iso}
        elif clean_action == "EVOLVE_BOT":
            state["calibration"]["evolved"] = int(state["calibration"].get("evolved", 0)) + 1
        rt_prefix = session_id.split(":", 1)[0] if ":" in str(session_id or "") else ""
        _push_bot_activity_unlocked(
            state,
            action="EVOLVED" if clean_action == "EVOLVE_BOT" else "MADE",
            bot_id=bot_id,
            bot_name=str(record.get("name") or bot_id),
            runtime=rt_prefix,
            session_id=session_id,
            detail=f"{record.get('archetype_label') or 'Specialist'} · {len(record.get('pinned_memories') or [])} memories"
            + (f" (+{len(delta)} new)" if clean_action == "EVOLVE_BOT" and delta else ""),
        )
        _save_state_unlocked(state)

    synced = False
    bot_os_response: dict[str, Any] = {}
    bot_os_error = ""
    memories_synced = 0
    memories_failed = 0

    allow_remote = sync_to_bot_os and (
        os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    )
    if allow_remote:
        pinned = list(record.get("pinned_memories") or [])
        memories_to_push = (delta if clean_action == "EVOLVE_BOT" else pinned[1:])[:5]
        synced, bot_os_response, bot_os_error, memories_synced, memories_failed = _sync_bot_to_bot_os(
            bot_id,
            record,
            action=clean_action,
            memories_to_push=memories_to_push,
        )

    if synced:
        invalidate_bot_os_cache()

    ledger_ev = append_ledger({
        "event": clean_action,
        "bot_id": bot_id,
        "bot_name": record.get("name"),
        "archetype": record.get("archetype_label"),
        "session_id": session_id,
        "synced_to_bot_os": synced,
        "bot_os_error": bot_os_error,
        "memories_synced": memories_synced,
        "memories_failed": memories_failed,
        "vault_loops_injected": int(vault_continuity.get("open_loops_count") or 0),
        "memories_added": len(delta if clean_action == "EVOLVE_BOT" else record.get("pinned_memories") or []),
    })

    return {
        "ok": True,
        "action": clean_action,
        "bot": {**record, "synced_to_bot_os": synced},
        "synced_to_bot_os": synced,
        "bot_os_error": bot_os_error,
        "memories_synced": memories_synced,
        "memories_failed": memories_failed,
        "vault_continuity": vault_continuity,
        "bot_os_response": bot_os_response,
        "ledger_event": ledger_ev,
    }


def record_operator_feedback(
    feedback_type: str,
    *,
    entity: str = "",
    session_id: str = "",
    snooze_minutes: int = 120,
    note: str = "",
) -> dict[str, Any]:
    """
    Symmetric adaptive calibration loop with Schmitt-Trigger hysteresis invariant enforcement:
      - 'dismiss_overbot': raises spawn_threshold (+0.020, max 0.88) and snoozes entity
      - 'force_underbot': lowers spawn_threshold (-0.020, min 0.55)
      - 'approve': reinforces current calibration
      - 'unsnooze': clears snooze for an entity
      - 'reset_calibration': restores default policy and zeroes calibration counters
    Maintains strict proportional ordering release_threshold < incubate_threshold < spawn_threshold
    without one-way ratchet widening.
    """
    kind = (feedback_type or "").strip().lower()
    if kind not in {"dismiss_overbot", "force_underbot", "approve", "snooze", "unsnooze", "reset_calibration"}:
        raise ValueError(f"Unsupported feedback_type: {feedback_type}")

    try:
        snooze_mins = max(5, min(MAX_SNOOZE_MINUTES, int(snooze_minutes)))
    except (TypeError, ValueError):
        snooze_mins = 120

    runtime_tag = session_id.split(":", 1)[0].strip().lower() if ":" in (session_id or "") else ""
    if runtime_tag not in {"agy", "hermes", "muse"}:
        runtime_tag = ""

    with _state_file_lock():
        state = _load_state_unlocked()
        pol = GovernorPolicy.from_dict(state.get("policy"))
        ent_slug = strict_slugify(entity) if entity else ""
        old_thresh = pol.spawn_threshold
        per_rt = state["calibration"].setdefault("per_runtime", {})

        if kind == "dismiss_overbot":
            new_spawn = round(min(0.88, max(old_thresh, old_thresh + 0.020)), 3)
            pol.spawn_threshold = new_spawn
            state["calibration"]["dismissed_overbot"] = int(state["calibration"].get("dismissed_overbot", 0)) + 1
            if new_spawn != old_thresh:
                state["calibration"]["threshold_adjustments"] = int(state["calibration"].get("threshold_adjustments", 0)) + 1
                # Scale incubate & release proportionally so band never ratchets permanently wide
                pol.incubate_threshold = round(max(0.30, min(0.65, pol.spawn_threshold - 0.24)), 3)
                pol.release_threshold = round(max(0.20, min(0.55, pol.incubate_threshold - 0.08)), 3)
            if runtime_tag:
                rt_rec = per_rt.setdefault(runtime_tag, {"accepted": 0, "dismissed_overbot": 0, "forced_underbot": 0})
                rt_rec["dismissed_overbot"] = int(rt_rec.get("dismissed_overbot", 0)) + 1
            if ent_slug:
                state.setdefault("snoozed_entities", {})[ent_slug] = round(time.time() + snooze_mins * 60.0, 1)
        elif kind == "force_underbot":
            new_spawn = round(max(0.55, min(old_thresh, old_thresh - 0.020)), 3)
            pol.spawn_threshold = new_spawn
            state["calibration"]["forced_underbot"] = int(state["calibration"].get("forced_underbot", 0)) + 1
            if new_spawn != old_thresh:
                state["calibration"]["threshold_adjustments"] = int(state["calibration"].get("threshold_adjustments", 0)) + 1
                pol.incubate_threshold = round(max(0.30, min(0.65, pol.spawn_threshold - 0.24)), 3)
                pol.release_threshold = round(max(0.20, min(0.55, pol.incubate_threshold - 0.08)), 3)
            if runtime_tag:
                rt_rec = per_rt.setdefault(runtime_tag, {"accepted": 0, "dismissed_overbot": 0, "forced_underbot": 0})
                rt_rec["forced_underbot"] = int(rt_rec.get("forced_underbot", 0)) + 1
            if ent_slug:
                state.setdefault("snoozed_entities", {}).pop(ent_slug, None)
        elif kind == "approve":
            state["calibration"]["accepted"] = int(state["calibration"].get("accepted", 0)) + 1
            if runtime_tag:
                rt_rec = per_rt.setdefault(runtime_tag, {"accepted": 0, "dismissed_overbot": 0, "forced_underbot": 0})
                rt_rec["accepted"] = int(rt_rec.get("accepted", 0)) + 1
        elif kind == "snooze":
            if not ent_slug:
                raise ValueError("Non-empty 'entity' is required for feedback_type='snooze'")
            state.setdefault("snoozed_entities", {})[ent_slug] = round(time.time() + snooze_mins * 60.0, 1)
        elif kind == "unsnooze":
            if ent_slug:
                state.setdefault("snoozed_entities", {}).pop(ent_slug, None)
            else:
                state["snoozed_entities"] = {}
        elif kind == "reset_calibration":
            pol = GovernorPolicy()
            state["snoozed_entities"] = {}
            state["calibration"] = {
                "accepted": 0,
                "dismissed_overbot": 0,
                "forced_underbot": 0,
                "evolved": 0,
                "routed_existing": 0,
                "threshold_adjustments": 0,
                "per_runtime": {},
            }

        # Guarantee strict Schmitt-Trigger ordering: release < incubate < spawn
        pol = GovernorPolicy.from_dict(pol.to_dict())
        state["policy"] = pol.to_dict()
        _save_state_unlocked(state)

    ev = append_ledger({
        "event": f"FEEDBACK_{kind.upper()}",
        "entity": ent_slug,
        "session_id": session_id,
        "old_threshold": old_thresh,
        "new_threshold": pol.spawn_threshold,
        "note": str(note or "")[:200],
    })
    return {
        "ok": True,
        "feedback_type": kind,
        "old_threshold": old_thresh,
        "new_threshold": pol.spawn_threshold,
        "policy": pol.to_dict(),
        "calibration": state["calibration"],
        "snoozed_entities": state["snoozed_entities"],
        "ledger_event": ev,
    }


def consolidate_duplicate_bots(keep_id: str, absorb_id: str, *, sync_to_bot_os: bool = True) -> dict[str, Any]:
    """
    Merge an overlapping/duplicate bot into the canonical survivor and clean up the duplicate.
    Fetches full remote memories before merging, respects sync_to_bot_os, and ONLY deletes
    the absorbed remote bot if survivor upsert succeeded.
    """
    k_slug = strict_slugify(keep_id)
    a_slug = strict_slugify(absorb_id)
    if not k_slug or not a_slug or k_slug == a_slug:
        raise ValueError("keep_id and absorb_id must be distinct non-empty bot IDs")

    unified = get_unified_bots(force_refresh=sync_to_bot_os)
    by_id = {b["id"]: b for b in unified["bots"]}
    if k_slug not in by_id or a_slug not in by_id:
        raise KeyError("One or both bot IDs were not found in the unified fleet")

    primary = dict(by_id[k_slug])
    secondary = dict(by_id[a_slug])

    allow_remote = sync_to_bot_os and (
        os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    )
    if allow_remote:
        # Hydrate full remote memories (omitted from /api/bots summary list) before merging
        if primary.get("source") == "zoth-bot-os":
            det_k = _fetch_remote_bot_detail(k_slug)
            if det_k and det_k.get("pinned_memories"):
                primary["pinned_memories"] = _merge_unique_str_list(primary.get("pinned_memories"), det_k.get("pinned_memories"))
        if secondary.get("source") == "zoth-bot-os":
            det_a = _fetch_remote_bot_detail(a_slug)
            if det_a and det_a.get("pinned_memories"):
                secondary["pinned_memories"] = _merge_unique_str_list(secondary.get("pinned_memories"), det_a.get("pinned_memories"))

    merged = lifecycle.merge_bot_records(primary, secondary)

    with _state_file_lock():
        state = _load_state_unlocked()
        fresh_primary = state.get("local_bots", {}).get(k_slug)
        if isinstance(fresh_primary, dict):
            # Re-merge against fresh survivor state so concurrent forge_or_evolve updates are never clobbered
            merged = lifecycle.merge_bot_records(fresh_primary, merged)
        state.setdefault("local_bots", {})[k_slug] = merged
        state["local_bots"].pop(a_slug, None)
        state["calibration"]["evolved"] = int(state["calibration"].get("evolved", 0)) + 1
        _push_bot_activity_unlocked(
            state,
            action="MERGED",
            bot_id=k_slug,
            bot_name=str(merged.get("name") or k_slug),
            detail=f"Absorbed duplicate '{secondary.get('name') or a_slug}' ({a_slug})",
        )
        _save_state_unlocked(state)

    synced = False
    remote_deleted = False
    delete_status = 0
    bot_os_error = ""
    if allow_remote:
        migrated_mems = list(secondary.get("pinned_memories") or [])
        if secondary.get("tagline"):
            migrated_mems.append(f"Consolidated from '{secondary.get('name') or a_slug}' ({a_slug}): {secondary.get('tagline')}")
        synced, _, bot_os_error, _, mems_failed = _sync_bot_to_bot_os(
            k_slug,
            merged,
            action="EVOLVE_BOT",
            memories_to_push=migrated_mems[:6],
        )
        # ONLY delete remote duplicate if survivor sync AND all memory migrations succeeded (prevents data loss!)
        if synced and mems_failed == 0:
            delete_status, _ = _http_json(
                f"{_bot_os_base_url()}/api/bots/{urllib.parse.quote(a_slug, safe='')}",
                method="DELETE",
                timeout=2.0,
            )
            remote_deleted = delete_status in (200, 204, 404)
        invalidate_bot_os_cache()

    ev = append_ledger({
        "event": "FLEET_MERGE",
        "keep_id": k_slug,
        "absorb_id": a_slug,
        "bot_name": merged.get("name"),
        "synced_to_bot_os": synced,
        "remote_deleted": remote_deleted,
        "delete_status": delete_status,
        "bot_os_error": bot_os_error,
    })
    return {
        "ok": True,
        "merged_bot": merged,
        "removed_id": a_slug,
        "synced_to_bot_os": synced,
        "remote_deleted": remote_deleted,
        "delete_status": delete_status,
        "bot_os_error": bot_os_error,
        "ledger_event": ev,
    }


def list_deleted_bots(*, state: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Return soft-deleted / archived bots newest-first."""
    st = state if isinstance(state, dict) else load_state()
    raw = st.get("deleted_bots") or {}
    items = [v for v in raw.values() if isinstance(v, dict)]
    items.sort(key=lambda x: str(x.get("deleted_at") or ""), reverse=True)
    return items


def list_bot_activity(
    *,
    limit: int = 80,
    action: str = "",
    bot_id: str = "",
    state: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Return recent bot lifecycle & runtime routing activity events newest-first."""
    st = state if isinstance(state, dict) else load_state()
    raw = list(st.get("bot_activity") or [])
    act_f = str(action or "").strip().upper()
    bid_f = strict_slugify(str(bot_id or "")) if bot_id else ""
    out: list[dict[str, Any]] = []
    for ev in reversed(raw):
        if not isinstance(ev, dict):
            continue
        if act_f and act_f != "ALL" and str(ev.get("action") or "").upper() != act_f:
            continue
        if bid_f and strict_slugify(str(ev.get("bot_id") or "")) != bid_f:
            continue
        out.append(ev)
        if len(out) >= max(1, min(400, int(limit or 80))):
            break
    return out


def record_bot_route_event(
    bot_id: str,
    *,
    bot_name: str = "",
    runtime: str = "agy",
    prompt_preview: str = "",
    workspace_path: str = "",
    score: float = 1.0,
) -> dict[str, Any]:
    """Record a runtime auto-route usage event (AGY / Hermes / Muse) on an active bot."""
    bid = strict_slugify(bot_id)
    if not bid:
        return {}
    rt = str(runtime or "agy").strip().lower()
    now_iso = _now_iso()
    with _state_file_lock():
        state = _load_state_unlocked()
        rec = (state.get("local_bots") or {}).get(bid)
        if isinstance(rec, dict):
            rec["last_used_at"] = now_iso
            rec["route_count"] = int(rec.get("route_count") or 0) + 1
            rts = list(rec.get("runtimes_used") or [])
            if rt and rt not in rts:
                rts.append(rt)
            rec["runtimes_used"] = rts[:6]
            if not bot_name:
                bot_name = str(rec.get("name") or bid)
        state.setdefault("calibration", {})["routed_existing"] = int(
            (state.get("calibration") or {}).get("routed_existing", 0)
        ) + 1
        detail = f"Auto-routed via {rt.upper()} (conf {round(float(score or 0.0) * 100)}%)"
        if prompt_preview:
            detail += f": {sanitize_prompt_fragment(prompt_preview, max_len=110, untrusted=True)}"
        elif workspace_path:
            detail += f" @ {workspace_path[:80]}"
        ev = _push_bot_activity_unlocked(
            state,
            action="ROUTED",
            bot_id=bid,
            bot_name=bot_name or bid,
            runtime=rt,
            detail=detail,
        )
        _save_state_unlocked(state)
    return ev


def create_custom_bot(
    spec: dict[str, Any],
    *,
    sync_to_bot_os: bool = True,
    source_label: str = "custom_builder",
    activity_action: str = "MADE",
    ledger_event: str = "BOT_CREATED",
    activity_detail: str = "",
    extra_record_fields: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a custom bot from the Bot Builder UI/CLI/MCP, enrich workspace git/commands, and sync to :8190."""
    if not isinstance(spec, dict):
        raise ValueError("Bot specification must be a JSON object")
    raw_name = sanitize_prompt_fragment(spec.get("name") or "", max_len=80, untrusted=False).strip()
    if not raw_name:
        raise ValueError("Bot 'name' is required")

    raw_id = str(spec.get("id") or raw_name).strip()
    bot_id = strict_slugify(raw_id) or slugify(raw_name)
    if not bot_id:
        raise ValueError("Bot 'id' or 'name' must produce a valid slug")

    arch_id = str(spec.get("archetype") or spec.get("archetype_id") or "systems_daemon").strip().lower()
    arch_obj = synthesizer.ARCHETYPES.get(arch_id) or synthesizer.ARCHETYPES.get("systems_daemon") or next(iter(synthesizer.ARCHETYPES.values()))

    ws_raw = sanitize_prompt_fragment(spec.get("project_path") or spec.get("workspace_path") or "", max_len=200, untrusted=False)
    repo_info = git_enricher.enrich_workspace(ws_raw) if ws_raw else {"available": False}
    domain = sanitize_prompt_fragment(spec.get("domain") or "", max_len=120, untrusted=False).replace("https://", "").replace("http://", "").strip("/")
    engine = str(spec.get("default_engine") or arch_obj.default_engine or "agy").strip().lower()
    if engine not in {"agy", "hermes", "muse"}:
        engine = "agy"
    model = sanitize_prompt_fragment(spec.get("default_model") or arch_obj.default_model or "gemini-4-neon-high", max_len=80, untrusted=False)
    tagline = sanitize_prompt_fragment(spec.get("tagline") or f"{arch_obj.label} for {raw_name}", max_len=140, untrusted=False)

    def _clean_list(raw_val: Any, *, max_items: int, max_len: int) -> list[str]:
        if isinstance(raw_val, str):
            items = [x.strip() for x in re.split(r"[\n,]+", raw_val) if x.strip()]
        elif isinstance(raw_val, list):
            items = [str(x or "").strip() for x in raw_val if str(x or "").strip()]
        else:
            items = []
        return _merge_unique_str_list(
            [sanitize_prompt_fragment(x, max_len=max_len, untrusted=True) for x in items],
            max_items=max_items,
        )

    keywords = _merge_unique_str_list(
        [bot_id, raw_name.lower(), domain.lower() if domain else ""],
        _clean_list(spec.get("keywords"), max_items=12, max_len=50),
        max_items=14,
    )
    verified_cmds = _merge_unique_str_list(
        _clean_list(spec.get("verified_commands"), max_items=8, max_len=140),
        list(repo_info.get("inferred_commands") or []),
        max_items=8,
    )
    guardrails = _merge_unique_str_list(
        _clean_list(spec.get("guardrails"), max_items=10, max_len=200),
        list(arch_obj.invariants),
        max_items=10,
    )
    pinned_mems = _clean_list(spec.get("pinned_memories"), max_items=14, max_len=240)
    if ws_raw and not any(ws_raw in m for m in pinned_mems):
        branch = str(repo_info.get("branch") or "").strip()
        loc = f"repo={ws_raw}" + (f"; branch={branch}" if branch else "") + (f"; domain=https://{domain}/" if domain else "")
        pinned_mems = [f"[{arch_obj.label}] Scope anchored: {loc}.", *pinned_mems][:14]
    if verified_cmds and not any("Verified" in m for m in pinned_mems):
        pinned_mems.append(f"Verified build/test gates: {' ; '.join(verified_cmds[:4])}.")
    pinned_mems = pinned_mems[:14]

    raw_prompt = str(spec.get("system_prompt") or "").strip()
    if raw_prompt:
        system_prompt = _sanitize_multiline_prompt(raw_prompt, max_len=2800)
    else:
        p_lines = [
            f"You are the dedicated {arch_obj.label} bot for {raw_name} (memory tag: bot:{bot_id}).",
            f"Mission: {arch_obj.mission}",
        ]
        if ws_raw:
            p_lines.append(f"Primary workspace: {ws_raw}.")
        if domain:
            p_lines.append(f"Canonical domain: https://{domain}/.")
        if verified_cmds:
            p_lines.append(f"Verification gates: {' | '.join(verified_cmds[:4])}.")
        p_lines.append("Operating invariants:")
        for inv in guardrails[:5]:
            p_lines.append(f"- {inv}")
        system_prompt = "\n".join(p_lines)

    now_iso = _now_iso()
    record: dict[str, Any] = {
        "id": bot_id,
        "name": raw_name,
        "archetype": arch_obj.id,
        "archetype_label": arch_obj.label,
        "archetype_confidence": 1.0,
        "role_title": arch_obj.label,
        "tagline": tagline,
        "project_path": ws_raw,
        "domain": domain,
        "memory_tag": f"bot:{bot_id}",
        "default_engine": engine,
        "default_model": model,
        "color": _sanitize_hex_color(spec.get("color"), arch_obj.color),
        "accent_color": _sanitize_hex_color(spec.get("accent_color"), arch_obj.accent_color),
        "keywords": keywords,
        "system_prompt": system_prompt,
        "verified_commands": verified_cmds,
        "guardrails": guardrails,
        "pinned_memories": pinned_mems,
        "memory_count": len(pinned_mems),
        "repo_enrichment": repo_info if repo_info.get("available") else None,
        "auto_created": False,
        "created_via": source_label,
        "created_at": now_iso,
        "updated_at": now_iso,
        "last_used_at": now_iso,
        "route_count": 0,
        "runtimes_used": [],
    }
    if extra_record_fields:
        for ek, ev_val in extra_record_fields.items():
            if ek not in {"id", "name", "memory_tag"}:
                record[ek] = ev_val

    with _state_file_lock():
        state = _load_state_unlocked()
        prev = (state.get("local_bots") or {}).get(bot_id)
        if isinstance(prev, dict) and prev.get("created_at"):
            record["created_at"] = prev["created_at"]
            record["route_count"] = int(prev.get("route_count") or 0)
            record["runtimes_used"] = list(prev.get("runtimes_used") or [])
        state.setdefault("local_bots", {})[bot_id] = record
        state.setdefault("deleted_bots", {}).pop(bot_id, None)
        _push_bot_activity_unlocked(
            state,
            action=activity_action or "MADE",
            bot_id=bot_id,
            bot_name=raw_name,
            runtime=engine,
            detail=activity_detail or f"Custom built ({arch_obj.label}) · {ws_raw or 'no workspace'}",
        )
        _save_state_unlocked(state)

    synced = False
    bot_os_error = ""
    memories_synced = 0
    allow_remote = sync_to_bot_os and (
        os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    )
    if allow_remote:
        synced, _, bot_os_error, memories_synced, _ = _sync_bot_to_bot_os(
            bot_id,
            record,
            action="FORGE_BOT",
            memories_to_push=pinned_mems[1:6],
        )
        if synced:
            invalidate_bot_os_cache()

    ev = append_ledger({
        "event": ledger_event or "BOT_CREATED",
        "bot_id": bot_id,
        "bot_name": raw_name,
        "archetype": arch_obj.label,
        "source": source_label,
        "synced_to_bot_os": synced,
        "bot_os_error": bot_os_error,
    })
    return {
        "ok": True,
        "action": ledger_event or "BOT_CREATED",
        "bot": {**record, "synced_to_bot_os": synced},
        "synced_to_bot_os": synced,
        "bot_os_error": bot_os_error,
        "memories_synced": memories_synced,
        "ledger_event": ev,
    }


def update_bot(
    bot_id: str,
    patch: dict[str, Any],
    *,
    sync_to_bot_os: bool = True,
) -> dict[str, Any]:
    """Update an existing bot's identity, workspace, prompt, memories, or engine & sync to Zoth Bot OS."""
    bid = strict_slugify(bot_id)
    if not bid:
        raise ValueError("Invalid bot_id")
    if not isinstance(patch, dict) or not patch:
        raise ValueError("Non-empty patch object is required")

    unified = get_unified_bots(force_refresh=False)
    existing = next((b for b in unified["bots"] if b["id"] == bid), None)
    if existing is None:
        raise KeyError(f"Bot '{bid}' not found")

    # Hydrate full remote memories if only remote existed
    remote_id = str(existing.get("remote_id") or bid)
    allow_remote = sync_to_bot_os and (
        os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    )
    if allow_remote and existing.get("source") == "zoth-bot-os" and not existing.get("pinned_memories"):
        det = _fetch_remote_bot_detail(remote_id)
        if det and det.get("pinned_memories"):
            existing = {**existing, "pinned_memories": det["pinned_memories"]}

    now_iso = _now_iso()
    changed: list[str] = []

    with _state_file_lock():
        state = _load_state_unlocked()
        local_entry = (state.get("local_bots") or {}).get(bid)
        base = dict(local_entry or existing)
        if isinstance(local_entry, dict) and existing.get("pinned_memories") and not base.get("pinned_memories"):
            base["pinned_memories"] = list(existing["pinned_memories"])
        base["id"] = bid

        str_fields = {
            "name": 80,
            "tagline": 140,
            "project_path": 200,
            "domain": 120,
            "default_model": 80,
            "archetype_label": 80,
            "color": 24,
            "accent_color": 24,
        }
        for fk, max_l in str_fields.items():
            if fk in patch and patch[fk] is not None:
                val = sanitize_prompt_fragment(patch[fk], max_len=max_l, untrusted=False)
                if fk == "name" and not val:
                    raise ValueError("Bot name cannot be empty")
                if fk in {"color", "accent_color"}:
                    val = _sanitize_hex_color(val, str(base.get(fk) or "#D4AF37"))
                if fk == "domain":
                    val = val.replace("https://", "").replace("http://", "").strip("/")
                if val != base.get(fk):
                    base[fk] = val
                    changed.append(fk)

        if "default_engine" in patch and patch["default_engine"]:
            eng = str(patch["default_engine"]).strip().lower()
            if eng in {"agy", "hermes", "muse"} and eng != base.get("default_engine"):
                base["default_engine"] = eng
                changed.append("default_engine")

        if "system_prompt" in patch and patch["system_prompt"] is not None:
            sp = _sanitize_multiline_prompt(patch["system_prompt"], max_len=3200)
            if sp and sp != base.get("system_prompt"):
                base["system_prompt"] = sp
                changed.append("system_prompt")

        for list_fk, lim, mlen in (
            ("keywords", 16, 50),
            ("pinned_memories", 16, 260),
            ("guardrails", 12, 220),
            ("verified_commands", 10, 140),
        ):
            if list_fk in patch and patch[list_fk] is not None:
                raw_v = patch[list_fk]
                if isinstance(raw_v, str):
                    items = [x.strip() for x in (raw_v.splitlines() if list_fk != "keywords" else re.split(r"[\n,]+", raw_v)) if x.strip()]
                elif isinstance(raw_v, list):
                    items = [str(x or "").strip() for x in raw_v if str(x or "").strip()]
                else:
                    items = []
                cleaned = _merge_unique_str_list(
                    [sanitize_prompt_fragment(x, max_len=mlen, untrusted=True) for x in items],
                    max_items=lim,
                )
                if cleaned != base.get(list_fk):
                    base[list_fk] = cleaned
                    changed.append(list_fk)

        base["memory_count"] = len(base.get("pinned_memories") or [])
        base["updated_at"] = now_iso
        state.setdefault("local_bots", {})[bid] = base
        _push_bot_activity_unlocked(
            state,
            action="UPDATED",
            bot_id=bid,
            bot_name=str(base.get("name") or bid),
            detail=f"Updated fields: {', '.join(changed) if changed else 'metadata refreshed'}",
            fields_changed=changed,
        )
        _save_state_unlocked(state)

    synced = False
    bot_os_error = ""
    if allow_remote:
        # Use FORGE_BOT payload so updated system_prompt is pushed to Bot OS without duplicating pinned[0]
        pinned_all = list(base.get("pinned_memories") or [])
        synced, _, bot_os_error, _, _ = _sync_bot_to_bot_os(
            bid,
            base,
            action="FORGE_BOT",
            memories_to_push=pinned_all[1:6] if "pinned_memories" in changed else [],
        )
        if synced:
            invalidate_bot_os_cache()

    ev = append_ledger({
        "event": "BOT_UPDATED",
        "bot_id": bid,
        "bot_name": base.get("name"),
        "fields_changed": changed,
        "synced_to_bot_os": synced,
    })
    return {
        "ok": True,
        "action": "BOT_UPDATED",
        "bot": {**base, "synced_to_bot_os": synced},
        "fields_changed": changed,
        "synced_to_bot_os": synced,
        "bot_os_error": bot_os_error,
        "ledger_event": ev,
    }


def delete_bot(
    bot_id: str,
    *,
    reason: str = "",
    sync_to_bot_os: bool = True,
    hard_delete: bool = False,
) -> dict[str, Any]:
    """Soft-delete (archive to Trash with 1-click Restore) or permanently purge a bot across local + Zoth Bot OS."""
    bid = strict_slugify(bot_id)
    if not bid:
        raise ValueError("Invalid bot_id")

    unified = get_unified_bots(force_refresh=False)
    existing = next((b for b in unified["bots"] if b["id"] == bid), None)
    allow_remote = sync_to_bot_os and (
        os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    )
    remote_id = str((existing or {}).get("remote_id") or bid)
    if existing is not None and allow_remote and existing.get("source") == "zoth-bot-os":
        det = _fetch_remote_bot_detail(remote_id)
        if det and det.get("pinned_memories"):
            existing = {**existing, "pinned_memories": det["pinned_memories"]}

    now_iso = _now_iso()
    clean_reason = sanitize_prompt_fragment(reason, max_len=160, untrusted=True)
    archived_rec: dict[str, Any] | None = None

    with _state_file_lock():
        state = _load_state_unlocked()
        local_rec = (state.get("local_bots") or {}).pop(bid, None)
        del_rec = (state.get("deleted_bots") or {}).get(bid)
        if isinstance(local_rec, dict) and isinstance(existing, dict) and existing.get("pinned_memories") and not local_rec.get("pinned_memories"):
            local_rec = {**local_rec, "pinned_memories": list(existing["pinned_memories"])}
        source_rec = local_rec if isinstance(local_rec, dict) else (existing if isinstance(existing, dict) else del_rec)
        if not isinstance(source_rec, dict):
            raise KeyError(f"Bot '{bid}' not found")

        if hard_delete:
            state.setdefault("deleted_bots", {}).pop(bid, None)
            archived_rec = dict(source_rec)
        else:
            archived_rec = {
                **source_rec,
                "id": bid,
                "deleted_at": now_iso,
                "delete_reason": clean_reason or "Archived from Bot Fleet Studio",
            }
            state.setdefault("deleted_bots", {})[bid] = archived_rec

        _push_bot_activity_unlocked(
            state,
            action="PURGED" if hard_delete else "DELETED",
            bot_id=bid,
            bot_name=str(source_rec.get("name") or bid),
            detail=clean_reason or ("Permanently deleted" if hard_delete else "Moved to Trash (restorable)"),
        )
        _save_state_unlocked(state)

    remote_deleted = False
    delete_status = 0
    if allow_remote:
        delete_status, _ = _http_json(
            f"{_bot_os_base_url()}/api/bots/{urllib.parse.quote(remote_id, safe='')}",
            method="DELETE",
            timeout=2.0,
        )
        remote_deleted = delete_status in (200, 204, 404)
        invalidate_bot_os_cache()

    ev = append_ledger({
        "event": "BOT_PURGED" if hard_delete else "BOT_DELETED",
        "bot_id": bid,
        "bot_name": archived_rec.get("name") if archived_rec else bid,
        "hard_delete": bool(hard_delete),
        "remote_deleted": remote_deleted,
        "note": clean_reason,
    })
    return {
        "ok": True,
        "action": "BOT_PURGED" if hard_delete else "BOT_DELETED",
        "bot_id": bid,
        "deleted_bot": archived_rec,
        "hard_delete": bool(hard_delete),
        "remote_deleted": remote_deleted,
        "delete_status": delete_status,
        "ledger_event": ev,
    }


def restore_bot(bot_id: str, *, sync_to_bot_os: bool = True) -> dict[str, Any]:
    """Restore a soft-deleted bot from Trash back into active fleet & re-sync to Zoth Bot OS (:8190)."""
    bid = strict_slugify(bot_id)
    if not bid:
        raise ValueError("Invalid bot_id")

    now_iso = _now_iso()
    with _state_file_lock():
        state = _load_state_unlocked()
        archived = (state.get("deleted_bots") or {}).pop(bid, None)
        if not isinstance(archived, dict):
            raise KeyError(f"Deleted bot '{bid}' not found in Trash")
        restored = {
            k: v for k, v in archived.items()
            if k not in {"deleted_at", "delete_reason"}
        }
        restored["id"] = bid
        restored["updated_at"] = now_iso
        restored["restored_at"] = now_iso
        state.setdefault("local_bots", {})[bid] = restored
        _push_bot_activity_unlocked(
            state,
            action="RESTORED",
            bot_id=bid,
            bot_name=str(restored.get("name") or bid),
            detail="Restored from Trash to active fleet",
        )
        _save_state_unlocked(state)

    synced = False
    bot_os_error = ""
    allow_remote = sync_to_bot_os and (
        os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    )
    if allow_remote:
        pinned = list(restored.get("pinned_memories") or [])
        synced, _, bot_os_error, _, _ = _sync_bot_to_bot_os(
            bid,
            restored,
            action="FORGE_BOT",
            memories_to_push=pinned[1:14],
        )
        if synced:
            invalidate_bot_os_cache()

    ev = append_ledger({
        "event": "BOT_RESTORED",
        "bot_id": bid,
        "bot_name": restored.get("name"),
        "synced_to_bot_os": synced,
    })
    return {
        "ok": True,
        "action": "BOT_RESTORED",
        "bot": {**restored, "synced_to_bot_os": synced},
        "synced_to_bot_os": synced,
        "bot_os_error": bot_os_error,
        "ledger_event": ev,
    }


def _render_bot_bundle_markdown(bot_spec: dict[str, Any], injectable_ctx: str) -> str:
    """Render a single portable bot bundle cleanly as Markdown with neutralized code fences."""
    safe_prompt = str(bot_spec.get("system_prompt") or "").replace("```", "'''")
    safe_ctx = str(injectable_ctx or "").replace("```", "'''")
    safe_mems = [str(m).replace("```", "'''") for m in (bot_spec.get("pinned_memories") or [])]
    safe_guards = [str(g).replace("```", "'''") for g in (bot_spec.get("guardrails") or [])]
    safe_cmds = [str(c).replace("`", "") for c in (bot_spec.get("verified_commands") or [])]
    safe_kws = [str(k).replace("`", "") for k in (bot_spec.get("keywords") or [])]

    lines = [
        f"# {bot_spec.get('name') or bot_spec.get('id') or 'Bot'} (`{bot_spec.get('memory_tag') or ''}`)",
        "",
        "- **Schema:** `zoth-autobot-bot/v1`",
        f"- **Bot ID:** `{bot_spec.get('id') or ''}`",
        f"- **Archetype:** {bot_spec.get('archetype_label') or bot_spec.get('role_title') or 'Specialist'} (`{bot_spec.get('archetype') or 'systems_daemon'}`)",
        f"- **Default Engine / Model:** `{bot_spec.get('default_engine') or 'agy'}` / `{bot_spec.get('default_model') or ''}`",
        f"- **Workspace:** `{bot_spec.get('project_path') or 'n/a'}`",
        f"- **Domain:** `{bot_spec.get('domain') or 'n/a'}`",
        f"- **Tagline:** {bot_spec.get('tagline') or ''}",
    ]
    if safe_kws:
        lines.append("- **Keywords:** " + ", ".join(f"`{k}`" for k in safe_kws))
    lines.extend([
        "",
        "## System Prompt",
        "```text",
        safe_prompt,
        "```",
    ])
    if safe_mems:
        lines.extend(["", "## Pinned Memories", *[f"- {m}" for m in safe_mems]])
    if safe_guards:
        lines.extend(["", "## Operating Guardrails", *[f"- {g}" for g in safe_guards]])
    if safe_cmds:
        lines.extend(["", "## Verified Command Gates", *[f"- `{c}`" for c in safe_cmds]])
    if safe_ctx:
        lines.extend([
            "",
            "## Injectable Runtime Context (AGY / Hermes / Muse)",
            "```text",
            safe_ctx,
            "```",
        ])
    return "\n".join(lines) + "\n"


def export_bot_bundle(bot_id: str) -> dict[str, Any]:
    """Export a single bot as a portable zoth-autobot-bot/v1 JSON bundle + Markdown + injectable context."""
    bid = strict_slugify(bot_id)
    if not bid:
        raise ValueError("Invalid bot_id")

    unified = get_unified_bots(force_refresh=False)
    target = next((b for b in unified["bots"] if b["id"] == bid), None)
    if target is None:
        target = next((b for b in list_deleted_bots() if b.get("id") == bid), None)
    if not isinstance(target, dict):
        raise KeyError(f"Bot '{bid}' not found")

    allow_remote = os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    if allow_remote and target.get("source") == "zoth-bot-os" and not target.get("pinned_memories"):
        det = _fetch_remote_bot_detail(bid)
        if det and det.get("pinned_memories"):
            target = {**target, "pinned_memories": det["pinned_memories"]}

    bot_spec: dict[str, Any] = {
        "id": bid,
        "name": sanitize_prompt_fragment(target.get("name") or bid, max_len=80, untrusted=False),
        "archetype": str(target.get("archetype") or "systems_daemon"),
        "archetype_label": sanitize_prompt_fragment(target.get("archetype_label") or target.get("role_title") or "Specialist", max_len=80, untrusted=False),
        "archetype_confidence": round(_safe_float(target.get("archetype_confidence"), 1.0), 3),
        "role_title": sanitize_prompt_fragment(target.get("role_title") or target.get("archetype_label") or "Specialist", max_len=80, untrusted=False),
        "tagline": sanitize_prompt_fragment(target.get("tagline") or "", max_len=140, untrusted=False),
        "project_path": sanitize_prompt_fragment(target.get("project_path") or "", max_len=200, untrusted=False),
        "domain": sanitize_prompt_fragment(target.get("domain") or "", max_len=120, untrusted=False),
        "memory_tag": str(target.get("memory_tag") or f"bot:{bid}"),
        "default_engine": str(target.get("default_engine") or "agy"),
        "default_model": sanitize_prompt_fragment(target.get("default_model") or "", max_len=80, untrusted=False),
        "color": str(target.get("color") or "#121B24")[:24],
        "accent_color": str(target.get("accent_color") or "#34D399")[:24],
        "keywords": [sanitize_prompt_fragment(k, max_len=50, untrusted=False) for k in (target.get("keywords") or [])[:16] if str(k or "").strip()],
        "system_prompt": sanitize_prompt_fragment(target.get("system_prompt") or "", max_len=3200, untrusted=False),
        "verified_commands": [sanitize_prompt_fragment(c, max_len=140, untrusted=False) for c in (target.get("verified_commands") or [])[:10] if str(c or "").strip()],
        "guardrails": [sanitize_prompt_fragment(g, max_len=220, untrusted=False) for g in (target.get("guardrails") or [])[:12] if str(g or "").strip()],
        "pinned_memories": [sanitize_prompt_fragment(m, max_len=260, untrusted=False) for m in (target.get("pinned_memories") or [])[:16] if str(m or "").strip()],
        "created_at": str(target.get("created_at") or ""),
        "updated_at": str(target.get("updated_at") or ""),
    }
    injectable_ctx = _build_injectable_bot_context(bot_spec)
    markdown_text = _render_bot_bundle_markdown(bot_spec, injectable_ctx)
    return {
        "ok": True,
        "schema": "zoth-autobot-bot/v1",
        "exported_at": _now_iso(),
        "bot": bot_spec,
        "injectable_context": injectable_ctx,
        "markdown": markdown_text,
    }


def import_bot_bundle(bundle: dict[str, Any], *, sync_to_bot_os: bool = True) -> dict[str, Any]:
    """Validate and sanitize a zoth-autobot-bot/v1 or raw bot spec, creating/updating cleanly & logging IMPORTED."""
    if not isinstance(bundle, dict):
        raise ValueError("Bot import bundle must be a JSON object")

    raw_schema = str(bundle.get("schema") or "").strip()
    if raw_schema and raw_schema != "zoth-autobot-bot/v1":
        raise ValueError(f"Unsupported bot bundle schema: {raw_schema}")

    if "bot" in bundle:
        if not isinstance(bundle["bot"], dict):
            raise ValueError("bundle.bot must be a JSON object")
        raw_spec = bundle["bot"]
    else:
        if raw_schema == "zoth-autobot-bot/v1":
            raise ValueError("zoth-autobot-bot/v1 bundle requires a 'bot' object")
        raw_spec = bundle

    clean_name = sanitize_prompt_fragment(raw_spec.get("name") or "", max_len=80, untrusted=True).strip()
    if not clean_name:
        raise ValueError("Bot 'name' is required in import bundle")

    for list_key in ("keywords", "pinned_memories", "guardrails", "verified_commands"):
        val = raw_spec.get(list_key)
        if val is not None and not isinstance(val, (list, str)):
            raise ValueError(f"Field '{list_key}' must be a list or string")

    raw_id = str(raw_spec.get("id") or clean_name).strip()
    bot_id = strict_slugify(raw_id) or slugify(clean_name)
    if not bot_id:
        raise ValueError("Bot 'id' or 'name' must produce a valid slug")

    existed_before = bot_id in (load_state().get("local_bots") or {})

    sanitized_spec: dict[str, Any] = {
        "id": bot_id,
        "name": clean_name,
        "archetype": str(raw_spec.get("archetype") or raw_spec.get("archetype_id") or "systems_daemon").strip().lower(),
        "tagline": sanitize_prompt_fragment(raw_spec.get("tagline") or "", max_len=140, untrusted=True),
        "project_path": sanitize_prompt_fragment(raw_spec.get("project_path") or raw_spec.get("workspace_path") or "", max_len=200, untrusted=True),
        "domain": sanitize_prompt_fragment(raw_spec.get("domain") or "", max_len=120, untrusted=True),
        "default_engine": str(raw_spec.get("default_engine") or "").strip().lower(),
        "default_model": sanitize_prompt_fragment(raw_spec.get("default_model") or "", max_len=80, untrusted=True),
        "color": sanitize_prompt_fragment(raw_spec.get("color") or "", max_len=24, untrusted=True),
        "accent_color": sanitize_prompt_fragment(raw_spec.get("accent_color") or "", max_len=24, untrusted=True),
        "keywords": raw_spec.get("keywords"),
        "pinned_memories": raw_spec.get("pinned_memories"),
        "guardrails": raw_spec.get("guardrails"),
        "verified_commands": raw_spec.get("verified_commands"),
    }
    raw_sp = str(raw_spec.get("system_prompt") or "").strip()
    if raw_sp:
        sanitized_spec["system_prompt"] = sanitize_prompt_fragment(raw_sp, max_len=2800, untrusted=True)

    res = create_custom_bot(
        sanitized_spec,
        sync_to_bot_os=sync_to_bot_os,
        source_label="bot_import",
        activity_action="IMPORTED",
        ledger_event="BOT_IMPORTED",
        activity_detail=f"Imported portable bot bundle ({'updated existing' if existed_before else 'new'}) · {sanitized_spec['project_path'] or 'no workspace'}",
    )
    return {
        **res,
        "schema": "zoth-autobot-bot/v1",
        "replaced_existing": existed_before,
    }


def clone_bot(
    bot_id: str,
    *,
    new_name: str = "",
    project_path: str = "",
    sync_to_bot_os: bool = True,
) -> dict[str, Any]:
    """Clone an existing bot into a new unique slug with copied prompt, memories, guardrails & commands."""
    src_id = strict_slugify(bot_id)
    if not src_id:
        raise ValueError("Invalid bot_id")

    unified = get_unified_bots(force_refresh=False)
    src = next((b for b in unified["bots"] if b["id"] == src_id), None)
    if src is None:
        src = next((b for b in list_deleted_bots() if b.get("id") == src_id), None)
    if not isinstance(src, dict):
        raise KeyError(f"Bot '{src_id}' not found")

    allow_remote = sync_to_bot_os and (
        os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1" or bool(os.environ.get("ZOTH_BOT_OS_URL"))
    )
    if allow_remote and src.get("source") == "zoth-bot-os" and not src.get("pinned_memories"):
        det = _fetch_remote_bot_detail(src_id)
        if det and det.get("pinned_memories"):
            src = {**src, "pinned_memories": det["pinned_memories"]}

    clean_new_name = sanitize_prompt_fragment(new_name, max_len=80, untrusted=False).strip()
    if not clean_new_name:
        clean_new_name = f"{src.get('name') or src_id} Copy"[:80]

    state_snap = load_state()
    taken_ids = {b["id"] for b in unified["bots"]} | set((state_snap.get("local_bots") or {}).keys())
    taken_ids.add(src_id)

    base_slug = strict_slugify(clean_new_name) or f"{src_id}-copy"
    target_slug = base_slug
    if target_slug in taken_ids:
        cand_copy = f"{base_slug[:43]}-copy"
        if cand_copy not in taken_ids:
            target_slug = cand_copy
        else:
            for idx in range(2, 100):
                suffix = f"-{idx}"
                cand = f"{base_slug[: 48 - len(suffix)]}{suffix}"
                if cand not in taken_ids:
                    target_slug = cand
                    break

    target_ws = (
        sanitize_prompt_fragment(project_path, max_len=200, untrusted=False).strip()
        if str(project_path or "").strip()
        else str(src.get("project_path") or "")
    )
    raw_prompt = str(src.get("system_prompt") or "")
    cloned_prompt = raw_prompt.replace(f"bot:{src_id}", f"bot:{target_slug}") if raw_prompt else ""

    clone_spec: dict[str, Any] = {
        "id": target_slug,
        "name": clean_new_name,
        "archetype": str(src.get("archetype") or "systems_daemon"),
        "tagline": str(src.get("tagline") or ""),
        "project_path": target_ws,
        "domain": str(src.get("domain") or ""),
        "default_engine": str(src.get("default_engine") or "agy"),
        "default_model": str(src.get("default_model") or ""),
        "color": str(src.get("color") or ""),
        "accent_color": str(src.get("accent_color") or ""),
        "keywords": [k for k in (src.get("keywords") or []) if str(k or "").strip() and str(k).lower() != src_id],
        "system_prompt": cloned_prompt,
        "verified_commands": list(src.get("verified_commands") or []),
        "guardrails": list(src.get("guardrails") or []),
        "pinned_memories": list(src.get("pinned_memories") or []),
    }

    res = create_custom_bot(
        clone_spec,
        sync_to_bot_os=sync_to_bot_os,
        source_label=f"clone:{src_id}",
        activity_action="MADE",
        ledger_event="BOT_CLONED",
        activity_detail=f"Cloned from '{src.get('name') or src_id}' ({src_id}) -> {target_slug}",
        extra_record_fields={"cloned_from": src_id},
    )
    return {
        **res,
        "cloned_from": src_id,
    }


def empty_trash() -> dict[str, Any]:
    """Atomically clear all soft-deleted bots in Trash and record a TRASH_EMPTIED ledger + activity event."""
    with _state_file_lock():
        state = _load_state_unlocked()
        deleted_map = state.get("deleted_bots") if isinstance(state.get("deleted_bots"), dict) else {}
        purged_ids = sorted(str(k) for k in deleted_map.keys())
        purged_count = len(purged_ids)
        state["deleted_bots"] = {}
        act_ev = _push_bot_activity_unlocked(
            state,
            action="TRASH_EMPTIED",
            bot_id="trash",
            bot_name="Trash",
            detail=f"Emptied Trash ({purged_count} archived bot{'s' if purged_count != 1 else ''} permanently purged)",
        )
        _save_state_unlocked(state)

    ledger_ev = append_ledger({
        "event": "TRASH_EMPTIED",
        "purged_count": purged_count,
        "purged_ids": purged_ids[:50],
    })
    return {
        "ok": True,
        "action": "TRASH_EMPTIED",
        "purged_count": purged_count,
        "purged_ids": purged_ids,
        "remaining": 0,
        "activity_event": act_ev,
        "ledger_event": ledger_ev,
    }


def export_state_bundle(*, include_ledger: bool = True, ledger_limit: int = 100) -> dict[str, Any]:
    """Export a portable, secret-free JSON snapshot of governor policy, calibration, snoozes & local bots."""
    state = load_state()
    bundle: dict[str, Any] = {
        "ok": True,
        "schema": "zoth-autobot-state/v1",
        "exported_at": _now_iso(),
        "policy": copy.deepcopy(state.get("policy") or GovernorPolicy().to_dict()),
        "calibration": copy.deepcopy(state.get("calibration") or {}),
        "snoozed_entities": copy.deepcopy(state.get("snoozed_entities") or {}),
        "local_bots": copy.deepcopy(state.get("local_bots") or {}),
        "deleted_bots": copy.deepcopy(state.get("deleted_bots") or {}),
        "bot_activity": copy.deepcopy((state.get("bot_activity") or [])[-120:]),
    }
    if include_ledger:
        bundle["ledger_tail"] = read_ledger(limit=max(1, min(200, int(ledger_limit or 100))))
    return bundle


def import_state_bundle(bundle: dict[str, Any], *, merge_bots: bool = True) -> dict[str, Any]:
    """Validate and atomically restore a portable Zoth AutoBot state snapshot under fcntl.flock."""
    if not isinstance(bundle, dict):
        raise ValueError("State backup bundle must be a JSON object")
    schema = str(bundle.get("schema") or "").strip()
    if schema and schema != "zoth-autobot-state/v1":
        raise ValueError(f"Unsupported state backup schema: {schema}")

    raw_policy = bundle.get("policy")
    cleaned_patch: dict[str, Any] = {}
    if raw_policy is not None:
        if not isinstance(raw_policy, dict):
            raise ValueError("bundle.policy must be an object")
        cleaned_patch = GovernorPolicy.validate_patch(raw_policy)

    raw_snoozes = bundle.get("snoozed_entities")
    clean_snoozes: dict[str, float] | None = None
    if raw_snoozes is not None:
        if not isinstance(raw_snoozes, dict):
            raise ValueError("bundle.snoozed_entities must be an object")
        now_ts = time.time()
        max_exp = now_ts + MAX_SNOOZE_MINUTES * 60.0
        clean_snoozes = {}
        for k, v in raw_snoozes.items():
            slug = strict_slugify(str(k))
            exp = _safe_float(v, 0.0)
            if slug and math.isfinite(exp) and exp > now_ts:
                clean_snoozes[slug] = round(min(exp, max_exp), 1)

    raw_bots = bundle.get("local_bots")
    clean_bots: dict[str, dict[str, Any]] | None = None
    if raw_bots is not None:
        if not isinstance(raw_bots, dict):
            raise ValueError("bundle.local_bots must be an object")
        clean_bots = {}
        for bid, rec in list(raw_bots.items())[:250]:
            if not isinstance(rec, dict):
                continue
            slug = strict_slugify(str(rec.get("id") or bid))
            if not slug:
                continue
            clean_rec = {**rec, "id": slug}
            if not isinstance(clean_rec.get("pinned_memories"), list):
                clean_rec["pinned_memories"] = []
            else:
                clean_rec["pinned_memories"] = [str(m)[:300] for m in clean_rec["pinned_memories"][:24] if str(m or "").strip()]
            if not isinstance(clean_rec.get("skills"), list):
                clean_rec["skills"] = []
            else:
                clean_rec["skills"] = [str(s)[:80] for s in clean_rec["skills"][:24] if str(s or "").strip()]
            clean_bots[slug] = clean_rec

    raw_cal = bundle.get("calibration")
    clean_cal: dict[str, int] | None = None
    if isinstance(raw_cal, dict):
        clean_cal = {}
        for ck in ("accepted", "dismissed_overbot", "forced_underbot", "evolved", "routed_existing", "threshold_adjustments"):
            if ck in raw_cal:
                clean_cal[ck] = max(0, _safe_int(raw_cal.get(ck), 0))

    raw_deleted = bundle.get("deleted_bots")
    clean_deleted: dict[str, dict[str, Any]] | None = None
    if isinstance(raw_deleted, dict):
        clean_deleted = {}
        for bid, rec in list(raw_deleted.items())[:100]:
            if isinstance(rec, dict):
                slug = strict_slugify(str(rec.get("id") or bid))
                if slug:
                    clean_deleted[slug] = {**rec, "id": slug}

    raw_act = bundle.get("bot_activity")
    clean_act: list[dict[str, Any]] | None = None
    if isinstance(raw_act, list):
        clean_act = [e for e in raw_act[:400] if isinstance(e, dict)]

    restored_bots_count = 0
    with _state_file_lock():
        state = _load_state_unlocked()
        if cleaned_patch:
            merged_pol = {**state.get("policy", {}), **cleaned_patch}
            state["policy"] = GovernorPolicy.from_dict(merged_pol).to_dict()
        if clean_cal:
            state.setdefault("calibration", {}).update(clean_cal)
        if clean_snoozes is not None:
            state["snoozed_entities"] = clean_snoozes
        if clean_bots is not None:
            if merge_bots:
                existing = dict(state.get("local_bots") or {})
                existing.update(clean_bots)
                state["local_bots"] = existing
            else:
                state["local_bots"] = clean_bots
            restored_bots_count = len(clean_bots)
        if clean_deleted is not None:
            if merge_bots:
                ex_del = dict(state.get("deleted_bots") or {})
                ex_del.update(clean_deleted)
                state["deleted_bots"] = ex_del
            else:
                state["deleted_bots"] = clean_deleted
        if clean_act is not None:
            state["bot_activity"] = clean_act
        _save_state_unlocked(state)
        final_policy = copy.deepcopy(state["policy"])
        final_snoozes = copy.deepcopy(state["snoozed_entities"])

    invalidate_bot_os_cache()
    ev = append_ledger({
        "event": "STATE_IMPORTED",
        "policy_restored": bool(cleaned_patch),
        "bots_restored": restored_bots_count,
        "snoozes_restored": len(final_snoozes),
        "merge_bots": bool(merge_bots),
    })
    return {
        "ok": True,
        "schema": "zoth-autobot-state/v1",
        "policy": final_policy,
        "bots_restored": restored_bots_count,
        "snoozed_count": len(final_snoozes),
        "ledger_event": ev,
    }
