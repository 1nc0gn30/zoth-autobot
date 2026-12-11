#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.0.0 — Fleet Hygiene, Duplicate Detection & Bot Consolidation Engine.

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

from synthesizer import slugify


def _token_set(text: str) -> set[str]:
    return {t for t in slugify(text).split("-") if len(t) >= 2}


def _parse_iso_age_days(raw: str | None, now: float) -> float | None:
    if not raw:
        return None
    try:
        t = str(raw).strip()
        if t.endswith("Z"):
            t = t[:-1] + "+00:00"
        ts = datetime.fromisoformat(t).timestamp()
        return round(max(0.0, (now - ts) / 86400.0), 1)
    except Exception:
        return None


def pairwise_bot_similarity(a: dict[str, Any], b: dict[str, Any]) -> tuple[float, list[str]]:
    """Compute similarity (0..1) and reasons between two existing bots."""
    reasons: list[str] = []
    score = 0.0

    id_a = slugify(str(a.get("id") or a.get("name") or ""))
    id_b = slugify(str(b.get("id") or b.get("name") or ""))
    if id_a and id_a == id_b:
        return 1.0, ["Identical bot slug"]

    dom_a = str(a.get("domain") or "").strip().lower()
    dom_b = str(b.get("domain") or "").strip().lower()
    if dom_a and dom_b and dom_a == dom_b:
        score = max(score, 0.95)
        reasons.append(f"Shared domain ({dom_a})")

    path_a = str(a.get("project_path") or "").strip().rstrip("/").lower()
    path_b = str(b.get("project_path") or "").strip().rstrip("/").lower()
    if path_a and path_b:
        if path_a == path_b:
            score = max(score, 0.94)
            reasons.append("Identical workspace path")
        elif path_a.startswith(path_b + "/") or path_b.startswith(path_a + "/"):
            score = max(score, 0.72)
            reasons.append("Nested monorepo workspace path")

    tok_a = _token_set(id_a) | _token_set(str(a.get("name") or ""))
    tok_b = _token_set(id_b) | _token_set(str(b.get("name") or ""))
    for kw in (a.get("keywords") or []):
        tok_a |= _token_set(str(kw))
    for kw in (b.get("keywords") or []):
        tok_b |= _token_set(str(kw))

    if tok_a and tok_b:
        inter = tok_a & tok_b
        union = tok_a | tok_b
        jacc = len(inter) / max(1, len(union))
        contain = len(inter) / max(1, min(len(tok_a), len(tok_b)))
        tok_sim = max(jacc, contain * 0.78)
        if tok_sim > score:
            score = tok_sim
        if inter and tok_sim >= 0.45:
            reasons.append(f"Shared identity tokens: {', '.join(sorted(inter)[:4])}")

    return round(min(1.0, score), 3), reasons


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
            sim, reasons = pairwise_bot_similarity(clean_bots[i], clean_bots[j])
            if sim >= duplicate_threshold:
                # Recommend keeping the bot with more memories or synced to Bot OS
                a, b = clean_bots[i], clean_bots[j]
                a_rank = (int(a.get("memory_count") or len(a.get("pinned_memories") or [])), 1 if a.get("source") == "zoth-bot-os" else 0)
                b_rank = (int(b.get("memory_count") or len(b.get("pinned_memories") or [])), 1 if b.get("source") == "zoth-bot-os" else 0)
                keep, absorb = (a, b) if a_rank >= b_rank else (b, a)
                duplicate_pairs.append({
                    "keep_id": keep.get("id"),
                    "keep_name": keep.get("name"),
                    "absorb_id": absorb.get("id"),
                    "absorb_name": absorb.get("name"),
                    "similarity": sim,
                    "reasons": reasons,
                })

    dormant_bots: list[dict[str, Any]] = []
    low_memory_bots: list[dict[str, Any]] = []
    for b in clean_bots:
        age = _parse_iso_age_days(b.get("last_used_at") or b.get("updated_at") or b.get("created_at"), now_ts)
        mem_count = int(b.get("memory_count") if b.get("memory_count") is not None else len(b.get("pinned_memories") or []))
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
    if len(clean_bots) > 25:
        penalty += min(25, (len(clean_bots) - 25) * 2)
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
    # Union keywords
    kws: list[str] = []
    for src in (primary.get("keywords") or [], secondary.get("keywords") or [], [secondary.get("id"), secondary.get("name")]):
        for kw in src:
            clean = str(kw or "").strip().lower()
            if len(clean) >= 2 and clean not in kws:
                kws.append(clean)
    merged["keywords"] = kws[:16]

    # Union pinned memories
    mems: list[str] = []
    for src in (primary.get("pinned_memories") or [], secondary.get("pinned_memories") or []):
        for m in src:
            clean = str(m or "").strip()
            if clean and clean not in mems:
                mems.append(clean)
    if secondary.get("tagline"):
        note = f"Consolidated from '{secondary.get('name')}' ({secondary.get('id')}): {secondary.get('tagline')}"
        if note not in mems:
            mems.append(note)
    merged["pinned_memories"] = mems[:10]

    # Fill missing domain/path from secondary
    if not merged.get("domain") and secondary.get("domain"):
        merged["domain"] = secondary["domain"]
    if not merged.get("project_path") and secondary.get("project_path"):
        merged["project_path"] = secondary["project_path"]

    merged["merged_from"] = list(dict.fromkeys([*(primary.get("merged_from") or []), str(secondary.get("id") or "")]))
    merged["updated_at"] = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    return merged
