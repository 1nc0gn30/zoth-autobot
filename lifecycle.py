#!/usr/bin/env python3
"""
Zoth AutoBot v2.4.0 — Fleet Hygiene, Duplicate Detection & Bot Consolidation Engine.

Prevents long-term bot sprawl by:
  - Detecting overlapping/duplicate bot pairs across the unified fleet
  - Detecting dormant / low-signal bots (stale > 14d with sparse memory)
  - Computing an overall Fleet Health Score (0..100)
  - Performing safe bot consolidation (merging memories, keywords & prompts into the primary survivor)
"""

from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any

from synthesizer import strict_slugify

_GENERIC_IDENTITY_TOKENS = frozenset({
    "bot", "api", "app", "web", "os", "pro", "studio", "v2", "v3",
    "server", "client", "ai", "zoth", "project", "local", "tool", "tools",
    "hermes", "agy", "muse", "agent", "nullai", "tech", "com", "vr", "mcp",
})

_UMBRELLA_DOMAINS = frozenset({
    "nullai.tech",
    "zoth.nullai.tech",
    "nealfrazier.tech",
    "757tech.pro",
    "github.com",
    "localhost",
    "127.0.0.1",
    "ts.net",
})


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None or isinstance(val, bool):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _as_list(val: Any) -> list[Any]:
    if isinstance(val, list):
        return val
    if isinstance(val, tuple):
        return list(val)
    if isinstance(val, str) and val.strip():
        return [val.strip()]
    return []


def _token_set(text: str, *, drop_generic: bool = True) -> set[str]:
    slug = strict_slugify(text)
    if not slug:
        return set()
    toks = {t for t in slug.split("-") if len(t) >= 2}
    if drop_generic:
        specific = toks - _GENERIC_IDENTITY_TOKENS
        return specific if specific else toks
    return toks


def _parse_iso_age_days(raw: str | None, now: float) -> float | None:
    if not raw:
        return None
    try:
        t = str(raw).strip()
        if t.endswith("Z"):
            t = t[:-1] + "+00:00"
        dt = datetime.fromisoformat(t)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ts = dt.timestamp()
        return round(max(0.0, (now - ts) / 86400.0), 1)
    except Exception:
        return None


def pairwise_bot_similarity(a: dict[str, Any], b: dict[str, Any]) -> tuple[float, list[str]]:
    """Compute similarity (0..1) and reasons between two existing bots."""
    reasons: list[str] = []
    score = 0.0

    id_a = strict_slugify(str(a.get("id") or a.get("name") or ""))
    id_b = strict_slugify(str(b.get("id") or b.get("name") or ""))
    if id_a and id_b and id_a == id_b:
        return 1.0, ["Identical bot slug"]

    path_a = str(a.get("project_path") or "").strip().rstrip("/").lower()
    path_b = str(b.get("project_path") or "").strip().rstrip("/").lower()
    distinct_workspaces = bool(
        path_a
        and path_b
        and path_a != path_b
        and not path_a.startswith(path_b + "/")
        and not path_b.startswith(path_a + "/")
    )
    if path_a and path_b:
        if path_a == path_b:
            score = max(score, 0.94)
            reasons.append("Identical workspace path")
        elif path_a.startswith(path_b + "/") or path_b.startswith(path_a + "/"):
            score = max(score, 0.72)
            reasons.append("Nested monorepo workspace path")

    dom_a = str(a.get("domain") or "").strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
    dom_b = str(b.get("domain") or "").strip().lower().removeprefix("https://").removeprefix("http://").strip("/")
    if dom_a and dom_b and dom_a == dom_b and dom_a not in _UMBRELLA_DOMAINS and not distinct_workspaces:
        score = max(score, 0.95)
        reasons.append(f"Shared domain ({dom_a})")

    tok_a = _token_set(id_a) | _token_set(str(a.get("name") or ""))
    tok_b = _token_set(id_b) | _token_set(str(b.get("name") or ""))
    for kw in _as_list(a.get("keywords")):
        tok_a |= _token_set(str(kw))
    for kw in _as_list(b.get("keywords")):
        tok_b |= _token_set(str(kw))

    if tok_a and tok_b:
        inter = tok_a & tok_b
        union = tok_a | tok_b
        jacc = len(inter) / max(1, len(union))
        # Avoid single-token coincidence hijacking unless it is a distinctive multi-char stem
        if len(inter) >= 2 or (len(inter) == 1 and min(len(tok_a), len(tok_b)) == 1):
            contain = len(inter) / max(1, min(len(tok_a), len(tok_b)))
            tok_sim = max(jacc, contain * 0.78)
        else:
            tok_sim = jacc
        if tok_sim > score:
            score = tok_sim
        if inter and tok_sim >= 0.45:
            reasons.append(f"Shared identity tokens: {', '.join(sorted(inter)[:4])}")

    return round(min(1.0, score), 3), reasons


def _bot_memory_count(bot: dict[str, Any]) -> int:
    if bot.get("memory_count") is not None:
        return max(0, _safe_int(bot.get("memory_count"), 0))
    return len(_as_list(bot.get("pinned_memories")))


def audit_fleet_hygiene(
    bots: list[dict[str, Any]],
    *,
    dormant_days: float = 14.0,
    duplicate_threshold: float = 0.58,
    now: float | None = None,
) -> dict[str, Any]:
    """Audit the unified bot fleet for duplicates, dormant sprawl, and hygiene score."""
    now_ts = now if now is not None else time.time()
    clean_bots = [b for b in (bots or []) if isinstance(b, dict)]

    duplicate_pairs: list[dict[str, Any]] = []
    for i in range(len(clean_bots)):
        for j in range(i + 1, len(clean_bots)):
            a, b = clean_bots[i], clean_bots[j]
            id_a = strict_slugify(str(a.get("id") or a.get("name") or ""))
            id_b = strict_slugify(str(b.get("id") or b.get("name") or ""))
            if not id_a or not id_b or id_a == id_b:
                continue
            sim, reasons = pairwise_bot_similarity(a, b)
            if sim >= duplicate_threshold:
                # Recommend keeping the bot with more memories or synced to Bot OS
                a_rank = (_bot_memory_count(a), 1 if a.get("source") == "zoth-bot-os" else 0)
                b_rank = (_bot_memory_count(b), 1 if b.get("source") == "zoth-bot-os" else 0)
                keep, absorb = (a, b) if a_rank >= b_rank else (b, a)
                duplicate_pairs.append({
                    "keep_id": keep.get("id") or strict_slugify(str(keep.get("name") or "")),
                    "keep_name": keep.get("name") or keep.get("id"),
                    "absorb_id": absorb.get("id") or strict_slugify(str(absorb.get("name") or "")),
                    "absorb_name": absorb.get("name") or absorb.get("id"),
                    "similarity": sim,
                    "reasons": reasons,
                })

    dormant_bots: list[dict[str, Any]] = []
    low_memory_bots: list[dict[str, Any]] = []
    for b in clean_bots:
        age = _parse_iso_age_days(b.get("last_used_at") or b.get("updated_at") or b.get("created_at"), now_ts)
        mem_count = _bot_memory_count(b)
        if age is not None and age >= dormant_days and mem_count <= 2:
            dormant_bots.append({
                "id": b.get("id"),
                "name": b.get("name"),
                "age_days": age,
                "memory_count": mem_count,
                "suggestion": "Archive or consolidate — inactive with minimal institutional memory",
            })
        elif mem_count == 0:
            low_memory_bots.append({
                "id": b.get("id"),
                "name": b.get("name"),
                "suggestion": "Seed pinned memories from active session or prune",
            })

    # Compute overall Fleet Health Score (0..100)
    penalty = len(duplicate_pairs) * 18 + len(dormant_bots) * 9 + len(low_memory_bots) * 4
    if len(clean_bots) > 120:
        penalty += min(20, (len(clean_bots) - 120) * 2)
    health_score = max(10, min(100, 100 - penalty))
    grade = "OPTIMAL" if health_score >= 90 else ("HEALTHY" if health_score >= 75 else ("ATTENTION" if health_score >= 55 else "BLOATED"))

    return {
        "ok": True,
        "fleet_count": len(clean_bots),
        "health_score": health_score,
        "grade": grade,
        "duplicate_count": len(duplicate_pairs),
        "duplicate_pairs": duplicate_pairs,
        "dormant_count": len(dormant_bots),
        "dormant_bots": dormant_bots,
        "low_memory_count": len(low_memory_bots),
        "low_memory_bots": low_memory_bots[:8],
    }


def merge_bot_records(primary: dict[str, Any], secondary: dict[str, Any]) -> dict[str, Any]:
    """Merge two overlapping bot blueprints/records into a clean deduplicated survivor."""
    merged = dict(primary)

    # Union keywords safely (never iterate raw strings char-by-char)
    kws: list[str] = []
    for src in (_as_list(primary.get("keywords")), _as_list(secondary.get("keywords")), [secondary.get("id"), secondary.get("name")]):
        for kw in src:
            clean = str(kw or "").strip().lower()
            if len(clean) >= 2 and clean not in kws:
                kws.append(clean)
    merged["keywords"] = kws[:16]

    # Union pinned memories while always preserving secondary highlights + consolidation note
    mems: list[str] = []
    seen_low: set[str] = set()
    for src in (_as_list(primary.get("pinned_memories")), _as_list(secondary.get("pinned_memories"))):
        for m in src:
            clean = str(m or "").strip()
            low = clean.lower()
            if clean and low not in seen_low:
                seen_low.add(low)
                mems.append(clean)

    note = ""
    if secondary.get("tagline"):
        note = f"Consolidated from '{secondary.get('name') or secondary.get('id')}' ({secondary.get('id')}): {secondary.get('tagline')}"

    max_mems = 14
    if note and note.lower() not in seen_low:
        if len(mems) >= max_mems:
            mems = mems[: max_mems - 1] + [note]
        else:
            mems.append(note)
    else:
        mems = mems[:max_mems]
    merged["pinned_memories"] = mems
    merged["memory_count"] = max(len(mems), _bot_memory_count(primary), _bot_memory_count(secondary))

    # Union verified commands & guardrails when present
    cmds: list[str] = []
    for src in (_as_list(primary.get("verified_commands")), _as_list(secondary.get("verified_commands"))):
        for c in src:
            clean = str(c or "").strip()
            if clean and clean not in cmds:
                cmds.append(clean)
    if cmds:
        merged["verified_commands"] = cmds[:8]

    # Fill missing domain/path from secondary
    if not merged.get("domain") and secondary.get("domain"):
        merged["domain"] = secondary["domain"]
    if not merged.get("project_path") and secondary.get("project_path"):
        merged["project_path"] = secondary["project_path"]

    prev_merged = [str(x).strip() for x in _as_list(primary.get("merged_from")) if str(x or "").strip()]
    sec_id = str(secondary.get("id") or "").strip()
    if sec_id:
        prev_merged.append(sec_id)
    merged["merged_from"] = list(dict.fromkeys(prev_merged))
    merged["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return merged
