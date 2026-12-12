#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot — Persistent Governor State, Decision Ledger & Zoth Bot OS Bridge.

Maintains:
  - Atomic governor state (policy, dwell hysteresis memory, snoozed entities,
    spawn timestamps, calibration metrics, locally forged bot catalog).
  - Append-only JSONL decision ledger (data/ledger.jsonl).
  - Live HTTP bridge to Zoth Bot OS (:8190/api/bots) so every forged or evolved
    bot automatically syncs to desktop Command Deck and Android APK!
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from governor import GovernorPolicy
import lifecycle
from synthesizer import slugify

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
BOT_OS_BASE_URL = os.environ.get("ZOTH_BOT_OS_URL", "http://127.0.0.1:8190").rstrip("/")
VAULT_BASE_URL = os.environ.get("ZOTH_VAULT_URL", "http://127.0.0.1:8161").rstrip("/")

_LOCK = threading.RLock()
_BOT_OS_CACHE: dict[str, Any] = {"fetched_at": 0.0, "online": False, "bots": []}
BOT_OS_FETCH_TTL_SEC = 10.0

_VAULT_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_VAULT_OFFLINE_UNTIL: dict[str, float] = {}
VAULT_RECALL_TTL_SEC = 45.0
VAULT_OFFLINE_TTL_SEC = 10.0
VAULT_RECALL_TIMEOUT_SEC = 1.0
VAULT_CACHE_MAX_ENTRIES = 64


def _bot_os_base_url() -> str:
    return os.environ.get("ZOTH_BOT_OS_URL", BOT_OS_BASE_URL).rstrip("/")


def _vault_base_url() -> str:
    return os.environ.get("ZOTH_VAULT_URL", VAULT_BASE_URL).rstrip("/")


def invalidate_bot_os_cache() -> None:
    with _LOCK:
        _BOT_OS_CACHE["fetched_at"] = 0.0
        _BOT_OS_CACHE["bots"] = []


def invalidate_vault_cache() -> None:
    with _LOCK:
        _VAULT_CACHE.clear()
        _VAULT_OFFLINE_UNTIL.clear()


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


def _default_state() -> dict[str, Any]:
    return {
        "version": 1,
        "policy": GovernorPolicy().to_dict(),
        "session_memory": {},
        "snoozed_entities": {},
        "recent_spawn_timestamps": [],
        "forged_sessions": {},
        "local_bots": {},
        "calibration": {
            "accepted": 0,
            "dismissed_overbot": 0,
            "forced_underbot": 0,
            "evolved": 0,
            "routed_existing": 0,
            "threshold_adjustments": 0,
        },
        "updated_at": _now_iso(),
    }


def load_state() -> dict[str, Any]:
    with _LOCK:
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
            return merged
        except Exception:
            return _default_state()


def save_state(state: dict[str, Any]) -> None:
    with _LOCK:
        path = _state_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        state["updated_at"] = _now_iso()
        tmp = path.with_suffix(f".tmp.{os.getpid()}.{threading.get_ident()}")
        tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)


def append_ledger(entry: dict[str, Any]) -> dict[str, Any]:
    rec = {
        "id": f"ev_{int(time.time() * 1000)}",
        "ts": round(time.time(), 2),
        "created_at": _now_iso(),
        **entry,
    }
    with _LOCK:
        path = _ledger_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def read_ledger(limit: int = 40) -> list[dict[str, Any]]:
    with _LOCK:
        path = _ledger_file()
        if not path.is_file():
            return []
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except Exception:
            return []
    out: list[dict[str, Any]] = []
    for ln in reversed(lines[-max(1, min(200, limit)):]):
        try:
            obj = json.loads(ln)
            if isinstance(obj, dict):
                out.append(obj)
        except Exception:
            continue
    return out


def _http_json(url: str, *, method: str = "GET", body: dict[str, Any] | None = None, timeout: float = 2.5) -> tuple[int, dict[str, Any]]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read().decode("utf-8", errors="replace")
            return exc.code, json.loads(raw) if raw.strip() else {"ok": False, "error": str(exc)}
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
            "match_score": int(item.get("match_score") or 0),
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
            "friction_score": float(item.get("friction_score") or 0.0),
            "started_iso": str(item.get("started_iso") or ""),
            "relevance": float(item.get("relevance") or 0.0),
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
    so AutoBot operates seamlessly even when Chronicle Vault is offline.
    """
    q = (query or "").strip()
    proj = (project or "").strip()
    vault_url = _vault_base_url()

    # In test mode, avoid probing production :8161 unless ZOTH_VAULT_URL is explicitly pointed at a test target
    if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1" and not os.environ.get("ZOTH_VAULT_URL"):
        return _empty_vault_continuity(q, proj, vault_url, error="test_mode_skipped")

    now_ts = time.time()
    cache_key = (vault_url, q.lower(), proj.lower())

    if not force:
        with _LOCK:
            entry = _VAULT_CACHE.get(cache_key)
            if entry is not None:
                age = now_ts - float(entry["fetched_at"])
                ttl = VAULT_RECALL_TTL_SEC if entry["data"].get("vault_online") else VAULT_OFFLINE_TTL_SEC
                if age < ttl:
                    out = dict(entry["data"])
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
            _VAULT_OFFLINE_UNTIL.pop(vault_url, None)
            if len(_VAULT_CACHE) >= VAULT_CACHE_MAX_ENTRIES:
                oldest_key = min(_VAULT_CACHE.keys(), key=lambda k: float(_VAULT_CACHE[k]["fetched_at"]))
                _VAULT_CACHE.pop(oldest_key, None)
            _VAULT_CACHE[cache_key] = {"fetched_at": now_ts, "data": dict(result)}
        return result

    err_msg = str(payload.get("error") or f"http_{code}") if isinstance(payload, dict) else f"http_{code}"
    fallback = _empty_vault_continuity(q, proj, vault_url, error=err_msg)
    with _LOCK:
        _VAULT_OFFLINE_UNTIL[vault_url] = now_ts + VAULT_OFFLINE_TTL_SEC
        if len(_VAULT_CACHE) >= VAULT_CACHE_MAX_ENTRIES:
            oldest_key = min(_VAULT_CACHE.keys(), key=lambda k: float(_VAULT_CACHE[k]["fetched_at"]))
            _VAULT_CACHE.pop(oldest_key, None)
        _VAULT_CACHE[cache_key] = {"fetched_at": now_ts, "data": dict(fallback)}
    return fallback


def enrich_handoffs_with_vault(
    handoffs: list[dict[str, Any]],
    *,
    force: bool = False,
) -> tuple[list[dict[str, Any]], bool]:
    """Attach compact Chronicle Vault open loops & breakage warnings to cross-agent handoffs."""
    if not handoffs:
        return [], False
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


def enrich_blueprint_with_vault(
    blueprint: dict[str, Any],
    *,
    continuity: dict[str, Any] | None = None,
    force: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """
    Idempotently enrich a forged or evolved bot blueprint's system_prompt and pinned_memories
    with matching open Chronicle Vault continuity loops & breakage warnings.
    """
    bp = dict(blueprint)
    bp_id = slugify(str(bp.get("id") or bp.get("name") or ""))
    name = str(bp.get("name") or "").strip()
    domain = str(bp.get("domain") or "").strip()
    repo_tail = Path(str(bp.get("project_path") or "")).name if bp.get("project_path") else ""
    q = " ".join(part for part in dict.fromkeys([name, bp_id, repo_tail, domain]) if part).strip()

    vc = continuity if isinstance(continuity, dict) else fetch_vault_continuity(q, project=bp_id, force=force)
    warning_lines = list(vc.get("warning_lines") or [])[:3]

    if vc.get("vault_online") and warning_lines:
        cur_prompt = str(bp.get("system_prompt") or "").rstrip()
        marker = "Chronicle Vault Continuity Guardrails:"
        if marker not in cur_prompt:
            guard_block = "\n".join(
                [
                    marker,
                    *[f"- {line}" for line in warning_lines],
                ]
            )
            bp["system_prompt"] = f"{cur_prompt}\n{guard_block}" if cur_prompt else guard_block

        pinned = list(bp.get("pinned_memories") or [])
        existing_lower = " ".join(str(m).lower() for m in pinned)
        for line in warning_lines[:2]:
            mem_entry = f"[Vault Continuity] {line}"
            if line[:48].lower() not in existing_lower:
                pinned.append(mem_entry)
                existing_lower += " " + mem_entry.lower()
        bp["pinned_memories"] = pinned[:9]

    bp["vault_continuity"] = {
        "vault_online": bool(vc.get("vault_online")),
        "open_loops_count": int(vc.get("open_loops_count") or 0),
        "high_severity_count": int(vc.get("high_severity_count") or 0),
        "warning_lines": warning_lines,
        "breakage_warnings": list(vc.get("breakage_warnings") or [])[:3],
    }
    return bp, vc


def fetch_bot_os_bots(*, force: bool = False) -> tuple[bool, list[dict[str, Any]]]:
    """Fetch live bots from Zoth Bot OS (:8190/api/bots) with 10s TTL caching."""
    if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
        return False, []
    now_ts = time.time()
    if not force:
        with _LOCK:
            if _BOT_OS_CACHE["fetched_at"] > 0 and (now_ts - float(_BOT_OS_CACHE["fetched_at"])) < BOT_OS_FETCH_TTL_SEC:
                return bool(_BOT_OS_CACHE["online"]), list(_BOT_OS_CACHE["bots"])
    code, payload = _http_json(f"{_bot_os_base_url()}/api/bots", timeout=1.8)
    online = code == 200 and isinstance(payload.get("bots"), list)
    bots = [b for b in payload["bots"] if isinstance(b, dict)] if online else []
    with _LOCK:
        _BOT_OS_CACHE["fetched_at"] = now_ts
        _BOT_OS_CACHE["online"] = online
        _BOT_OS_CACHE["bots"] = list(bots)
    return online, bots


def get_unified_bots(*, force_refresh: bool = False) -> dict[str, Any]:
    """Merge live Zoth Bot OS bots + local AutoBot catalog (deduplicated by slug)."""
    state = load_state()
    bot_os_online, remote_bots = fetch_bot_os_bots(force=force_refresh)
    merged: dict[str, dict[str, Any]] = {}
    for b in remote_bots:
        bid = slugify(str(b.get("id") or b.get("name") or ""))
        merged[bid] = {**b, "id": bid, "source": "zoth-bot-os"}
    for bid, b in (state.get("local_bots") or {}).items():
        if isinstance(b, dict):
            if bid in merged:
                merged[bid] = {**b, **merged[bid], "archetype_label": b.get("archetype_label") or merged[bid].get("archetype_label"), "synced_to_bot_os": True}
            else:
                merged[bid] = {**b, "id": bid, "source": "zoth-autobot", "synced_to_bot_os": False}
    bots_list = sorted(merged.values(), key=lambda x: str(x.get("updated_at") or x.get("created_at") or ""), reverse=True)
    return {
        "ok": True,
        "bot_os_online": bot_os_online,
        "bot_os_url": BOT_OS_BASE_URL,
        "count": len(bots_list),
        "bots": bots_list,
    }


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
    if not isinstance(blueprint, dict) or not blueprint.get("name"):
        raise ValueError("Blueprint with 'name' is required")

    enriched_bp, vault_continuity = enrich_blueprint_with_vault(blueprint)
    bot_id = slugify(str(enriched_bp.get("id") or enriched_bp.get("name")))
    now_ts = time.time()
    now_iso = _now_iso()

    with _LOCK:
        state = load_state()
        existing_local = (state.get("local_bots") or {}).get(bot_id)
        pinned = list(enriched_bp.get("pinned_memories") or [])
        delta = list(evolution_delta or [])
        if vault_continuity.get("vault_online") and vault_continuity.get("warning_lines"):
            delta_low = " ".join(str(x).lower() for x in delta)
            for wl in list(vault_continuity.get("warning_lines") or [])[:2]:
                entry = f"[Vault Continuity] {wl}"
                if wl[:48].lower() not in delta_low:
                    delta.append(entry)
                    delta_low += " " + entry.lower()

        record = {
            **(existing_local or {}),
            **enriched_bp,
            "id": bot_id,
            "updated_at": now_iso,
            "created_at": (existing_local or {}).get("created_at") or now_iso,
            "last_session_id": session_id,
            "governor_action": action,
        }
        state.setdefault("local_bots", {})[bot_id] = record
        if action == "FORGE_BOT":
            spawns = [ts for ts in (state.get("recent_spawn_timestamps") or []) if (now_ts - ts) <= 3600.0]
            spawns.append(now_ts)
            state["recent_spawn_timestamps"] = spawns[-20:]
            state["calibration"]["accepted"] = int(state["calibration"].get("accepted", 0)) + 1
            if session_id:
                state.setdefault("forged_sessions", {})[session_id] = {"bot_id": bot_id, "at": now_iso}
        elif action == "EVOLVE_BOT":
            state["calibration"]["evolved"] = int(state["calibration"].get("evolved", 0)) + 1
        save_state(state)

    synced = False
    bot_os_response: dict[str, Any] = {}
    if sync_to_bot_os and os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1":
        payload = {
            "id": bot_id,
            "name": enriched_bp.get("name"),
            "tagline": enriched_bp.get("tagline"),
            "project_path": enriched_bp.get("project_path", ""),
            "domain": enriched_bp.get("domain", ""),
            "default_engine": enriched_bp.get("default_engine", "agy"),
            "default_model": enriched_bp.get("default_model", ""),
            "system_prompt": enriched_bp.get("system_prompt", ""),
            "color": enriched_bp.get("color", "#111622"),
            "accent_color": enriched_bp.get("accent_color", "#D4AF37"),
            "keywords": enriched_bp.get("keywords", []),
            "auto_created": True,
            "initial_memory": (pinned[0] if pinned else "") if action == "FORGE_BOT" else "",
        }
        bot_os_url = _bot_os_base_url()
        code, resp = _http_json(f"{bot_os_url}/api/bots", method="POST", body=payload, timeout=2.5)
        if code in (200, 201) and resp.get("ok"):
            synced = True
            bot_os_response = resp
            # Push remaining pinned memories or evolution deltas
            memories_to_push = (delta if action == "EVOLVE_BOT" else pinned[1:])[:4]
            for mem_text in memories_to_push:
                _http_json(
                    f"{bot_os_url}/api/bots/{urllib.parse.quote(bot_id)}/memories",
                    method="POST",
                    body={"content": mem_text, "kind": "decision", "pinned": True, "source": "zoth-autobot"},
                    timeout=1.8,
                )

    if synced:
        invalidate_bot_os_cache()

    ledger_ev = append_ledger({
        "event": action,
        "bot_id": bot_id,
        "bot_name": enriched_bp.get("name"),
        "archetype": enriched_bp.get("archetype_label"),
        "session_id": session_id,
        "synced_to_bot_os": synced,
        "vault_loops_injected": int(vault_continuity.get("open_loops_count") or 0),
        "memories_added": len(delta if action == "EVOLVE_BOT" else pinned),
    })

    return {
        "ok": True,
        "action": action,
        "bot": {**record, "synced_to_bot_os": synced},
        "synced_to_bot_os": synced,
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
    Adaptive calibration loop with Schmitt-Trigger hysteresis invariant enforcement:
      - 'dismiss_overbot': raises spawn_threshold (+0.025, max 0.86) and snoozes entity
      - 'force_underbot': lowers spawn_threshold (-0.020, min 0.58)
      - 'approve': reinforces current calibration
      - 'unsnooze': clears snooze for an entity
    Always maintains release_threshold < incubate_threshold < spawn_threshold.
    """
    kind = (feedback_type or "").strip().lower()
    if kind not in {"dismiss_overbot", "force_underbot", "approve", "unsnooze", "reset_calibration"}:
        raise ValueError(f"Unsupported feedback_type: {feedback_type}")

    runtime_tag = session_id.split(":", 1)[0].strip().lower() if ":" in (session_id or "") else ""
    if runtime_tag not in {"agy", "hermes", "muse"}:
        runtime_tag = ""

    with _LOCK:
        state = load_state()
        pol = GovernorPolicy.from_dict(state.get("policy"))
        ent_slug = slugify(entity) if entity else ""
        old_thresh = pol.spawn_threshold
        per_rt = state["calibration"].setdefault("per_runtime", {})

        if kind == "dismiss_overbot":
            pol.spawn_threshold = round(min(0.86, pol.spawn_threshold + 0.025), 3)
            state["calibration"]["dismissed_overbot"] = int(state["calibration"].get("dismissed_overbot", 0)) + 1
            state["calibration"]["threshold_adjustments"] = int(state["calibration"].get("threshold_adjustments", 0)) + 1
            if runtime_tag:
                rt_rec = per_rt.setdefault(runtime_tag, {"accepted": 0, "dismissed_overbot": 0, "forced_underbot": 0})
                rt_rec["dismissed_overbot"] = int(rt_rec.get("dismissed_overbot", 0)) + 1
            if ent_slug:
                state.setdefault("snoozed_entities", {})[ent_slug] = round(time.time() + max(5, snooze_minutes) * 60.0, 1)
        elif kind == "force_underbot":
            pol.spawn_threshold = round(max(0.58, pol.spawn_threshold - 0.020), 3)
            state["calibration"]["forced_underbot"] = int(state["calibration"].get("forced_underbot", 0)) + 1
            state["calibration"]["threshold_adjustments"] = int(state["calibration"].get("threshold_adjustments", 0)) + 1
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
        if pol.incubate_threshold > round(pol.spawn_threshold - 0.14, 3):
            pol.incubate_threshold = round(max(0.30, pol.spawn_threshold - 0.14), 3)
        if pol.release_threshold > round(pol.incubate_threshold - 0.06, 3):
            pol.release_threshold = round(max(0.20, pol.incubate_threshold - 0.06), 3)

        state["policy"] = pol.to_dict()
        save_state(state)

    ev = append_ledger({
        "event": f"FEEDBACK_{kind.upper()}",
        "entity": ent_slug,
        "session_id": session_id,
        "old_threshold": old_thresh,
        "new_threshold": pol.spawn_threshold,
        "note": note[:200],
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
    """Merge an overlapping/duplicate bot into the canonical survivor and clean up the duplicate."""
    k_slug = slugify(keep_id)
    a_slug = slugify(absorb_id)
    if not k_slug or not a_slug or k_slug == a_slug:
        raise ValueError("keep_id and absorb_id must be distinct non-empty bot IDs")

    unified = get_unified_bots()
    by_id = {b["id"]: b for b in unified["bots"]}
    if k_slug not in by_id or a_slug not in by_id:
        raise KeyError("One or both bot IDs were not found in the unified fleet")

    merged = lifecycle.merge_bot_records(by_id[k_slug], by_id[a_slug])

    with _LOCK:
        state = load_state()
        state.setdefault("local_bots", {})[k_slug] = merged
        state["local_bots"].pop(a_slug, None)
        state["calibration"]["evolved"] = int(state["calibration"].get("evolved", 0)) + 1
        save_state(state)

    synced = False
    if sync_to_bot_os and os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1":
        res = forge_or_evolve_bot(
            merged,
            action="EVOLVE_BOT",
            evolution_delta=merged.get("pinned_memories") or [],
            sync_to_bot_os=True,
        )
        synced = bool(res.get("synced_to_bot_os"))
        _http_json(f"{_bot_os_base_url()}/api/bots/{urllib.parse.quote(a_slug)}", method="DELETE", timeout=2.0)

    if synced:
        invalidate_bot_os_cache()

    ev = append_ledger({
        "event": "FLEET_MERGE",
        "keep_id": k_slug,
        "absorb_id": a_slug,
        "bot_name": merged.get("name"),
        "synced_to_bot_os": synced,
    })
    return {"ok": True, "merged_bot": merged, "removed_id": a_slug, "synced_to_bot_os": synced, "ledger_event": ev}

