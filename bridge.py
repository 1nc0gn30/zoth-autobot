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


def fetch_bot_os_bots() -> tuple[bool, list[dict[str, Any]]]:
    """Fetch live bots from Zoth Bot OS (:8190/api/bots) if reachable."""
    if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
        return False, []
    code, payload = _http_json(f"{BOT_OS_BASE_URL}/api/bots", timeout=1.8)
    if code == 200 and isinstance(payload.get("bots"), list):
        return True, [b for b in payload["bots"] if isinstance(b, dict)]
    return False, []


def get_unified_bots() -> dict[str, Any]:
    """Merge live Zoth Bot OS bots + local AutoBot catalog (deduplicated by slug)."""
    state = load_state()
    bot_os_online, remote_bots = fetch_bot_os_bots()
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
    Persist a forged or evolved bot locally AND sync it live to Zoth Bot OS (:8190/api/bots).
    """
    if not isinstance(blueprint, dict) or not blueprint.get("name"):
        raise ValueError("Blueprint with 'name' is required")

    bot_id = slugify(str(blueprint.get("id") or blueprint.get("name")))
    now_ts = time.time()
    now_iso = _now_iso()

    with _LOCK:
        state = load_state()
        existing_local = (state.get("local_bots") or {}).get(bot_id)
        pinned = list(blueprint.get("pinned_memories") or [])
        delta = list(evolution_delta or [])

        record = {
            **(existing_local or {}),
            **blueprint,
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
            "name": blueprint.get("name"),
            "tagline": blueprint.get("tagline"),
            "project_path": blueprint.get("project_path", ""),
            "domain": blueprint.get("domain", ""),
            "default_engine": blueprint.get("default_engine", "agy"),
            "default_model": blueprint.get("default_model", ""),
            "system_prompt": blueprint.get("system_prompt", ""),
            "color": blueprint.get("color", "#111622"),
            "accent_color": blueprint.get("accent_color", "#D4AF37"),
            "keywords": blueprint.get("keywords", []),
            "auto_created": True,
            "initial_memory": (pinned[0] if pinned else "") if action == "FORGE_BOT" else "",
        }
        code, resp = _http_json(f"{BOT_OS_BASE_URL}/api/bots", method="POST", body=payload, timeout=2.5)
        if code in (200, 201) and resp.get("ok"):
            synced = True
            bot_os_response = resp
            # Push remaining pinned memories or evolution deltas
            memories_to_push = (delta if action == "EVOLVE_BOT" else pinned[1:])[:4]
            for mem_text in memories_to_push:
                _http_json(
                    f"{BOT_OS_BASE_URL}/api/bots/{urllib.parse.quote(bot_id)}/memories",
                    method="POST",
                    body={"content": mem_text, "kind": "decision", "pinned": True, "source": "zoth-autobot"},
                    timeout=1.8,
                )

    ledger_ev = append_ledger({
        "event": action,
        "bot_id": bot_id,
        "bot_name": blueprint.get("name"),
        "archetype": blueprint.get("archetype_label"),
        "session_id": session_id,
        "synced_to_bot_os": synced,
        "memories_added": len(delta if action == "EVOLVE_BOT" else pinned),
    })

    return {
        "ok": True,
        "action": action,
        "bot": {**record, "synced_to_bot_os": synced},
        "synced_to_bot_os": synced,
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
    Adaptive calibration loop:
      - 'dismiss_overbot': raises spawn_threshold (+0.025, max 0.86) and snoozes entity
      - 'force_underbot': lowers spawn_threshold (-0.020, min 0.58)
      - 'approve': reinforces current calibration
      - 'unsnooze': clears snooze for an entity
    """
    kind = (feedback_type or "").strip().lower()
    if kind not in {"dismiss_overbot", "force_underbot", "approve", "unsnooze", "reset_calibration"}:
        raise ValueError(f"Unsupported feedback_type: {feedback_type}")

    with _LOCK:
        state = load_state()
        pol = GovernorPolicy.from_dict(state.get("policy"))
        ent_slug = slugify(entity) if entity else ""
        old_thresh = pol.spawn_threshold

        if kind == "dismiss_overbot":
            pol.spawn_threshold = round(min(0.86, pol.spawn_threshold + 0.025), 3)
            state["calibration"]["dismissed_overbot"] = int(state["calibration"].get("dismissed_overbot", 0)) + 1
            state["calibration"]["threshold_adjustments"] = int(state["calibration"].get("threshold_adjustments", 0)) + 1
            if ent_slug:
                state.setdefault("snoozed_entities", {})[ent_slug] = round(time.time() + max(5, snooze_minutes) * 60.0, 1)
        elif kind == "force_underbot":
            pol.spawn_threshold = round(max(0.58, pol.spawn_threshold - 0.020), 3)
            state["calibration"]["forced_underbot"] = int(state["calibration"].get("forced_underbot", 0)) + 1
            state["calibration"]["threshold_adjustments"] = int(state["calibration"].get("threshold_adjustments", 0)) + 1
            if ent_slug:
                state.setdefault("snoozed_entities", {}).pop(ent_slug, None)
        elif kind == "approve":
            state["calibration"]["accepted"] = int(state["calibration"].get("accepted", 0)) + 1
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
            }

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
        _http_json(f"{BOT_OS_BASE_URL}/api/bots/{urllib.parse.quote(a_slug)}", method="DELETE", timeout=2.0)

    ev = append_ledger({
        "event": "FLEET_MERGE",
        "keep_id": k_slug,
        "absorb_id": a_slug,
        "bot_name": merged.get("name"),
        "synced_to_bot_os": synced,
    })
    return {"ok": True, "merged_bot": merged, "removed_id": a_slug, "synced_to_bot_os": synced, "ledger_event": ev}

