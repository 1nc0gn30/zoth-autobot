#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.2.0 — 5-Axis Context-Window Equilibrium Governor.

Upgrades in v2.2.0:
  - Rolling Compaction Horizon & Burn-Rate telemetry enrichment on cross-agent handoffs.
  - Interactive Live Governor Simulator (`simulate_session_profile`) exposing exact
    per-axis weighted contributions, boosts, Schmitt-Trigger hysteresis transitions,
    and deterministic step-by-step decision reasoning.
  - First-class Meta Muse Code session governance (`muse-spark` / `muse-wonder`),
    cross-agent handoff continuity (AGY ↔ Hermes ↔ Muse), compaction maturity
    protection, subagent suppression, and 9-Scenario Mathematical Proof Suite.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, asdict
from typing import Any

from context_monitor import SessionSnapshot, build_synthetic_snapshot
from synthesizer import slugify, synthesize_bot_blueprint


@dataclass
class GovernorPolicy:
    mode: str = "copilot"  # "copilot" | "autonomous" | "observe"
    spawn_threshold: float = 0.70
    incubate_threshold: float = 0.46
    release_threshold: float = 0.38
    pre_compaction_fill: float = 0.68
    min_dominant_share: float = 0.45
    min_dwell_ticks: int = 2
    max_spawns_per_hour: int = 4
    cooldown_sec: int = 180
    similarity_dedupe_threshold: float = 0.56
    suppress_subagent_spawns: bool = True
    sync_to_bot_os: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "GovernorPolicy":
        if not isinstance(raw, dict):
            return cls()
        base = cls()
        mode = str(raw.get("mode") or base.mode).strip().lower()
        if mode not in {"copilot", "autonomous", "observe"}:
            mode = base.mode
        return cls(
            mode=mode,
            spawn_threshold=round(max(0.55, min(0.88, float(raw.get("spawn_threshold", base.spawn_threshold)))), 3),
            incubate_threshold=round(max(0.30, min(0.65, float(raw.get("incubate_threshold", base.incubate_threshold)))), 3),
            release_threshold=round(max(0.20, min(0.55, float(raw.get("release_threshold", base.release_threshold)))), 3),
            pre_compaction_fill=round(max(0.50, min(0.90, float(raw.get("pre_compaction_fill", base.pre_compaction_fill)))), 3),
            min_dominant_share=round(max(0.30, min(0.75, float(raw.get("min_dominant_share", base.min_dominant_share)))), 3),
            min_dwell_ticks=max(1, min(6, int(raw.get("min_dwell_ticks", base.min_dwell_ticks)))),
            max_spawns_per_hour=max(1, min(20, int(raw.get("max_spawns_per_hour", base.max_spawns_per_hour)))),
            cooldown_sec=max(15, min(1800, int(raw.get("cooldown_sec", base.cooldown_sec)))),
            similarity_dedupe_threshold=round(max(0.35, min(0.85, float(raw.get("similarity_dedupe_threshold", base.similarity_dedupe_threshold)))), 3),
            suppress_subagent_spawns=bool(raw.get("suppress_subagent_spawns", base.suppress_subagent_spawns)),
            sync_to_bot_os=bool(raw.get("sync_to_bot_os", base.sync_to_bot_os)),
        )


def compute_focus_concentration(entity_counts: dict[str, int]) -> tuple[float, float, float]:
    clean = {k: int(v) for k, v in (entity_counts or {}).items() if int(v) > 0}
    if not clean:
        return 0.0, 0.0, 1.0
    total = sum(clean.values())
    if len(clean) == 1:
        return 1.0, 1.0, 0.0
    probs = [v / total for v in clean.values()]
    entropy = -sum(p * math.log2(p) for p in probs if p > 0)
    max_entropy = math.log2(len(clean))
    norm_entropy = min(1.0, max(0.0, entropy / max(1e-9, max_entropy)))
    concentration = round(1.0 - norm_entropy, 4)
    dominant_share = round(max(probs), 4)
    return concentration, dominant_share, round(norm_entropy, 4)


def compute_context_pressure_score(
    fill_ratio: float,
    token_velocity: float,
    est_turns_left: float | None,
    compression_streaks: int,
    pre_compaction_fill: float,
    *,
    compaction_count: int = 0,
    peak_fill_ratio: float = 0.0,
) -> tuple[float, str]:
    r = max(0.0, float(fill_ratio))
    eff_r = max(r, float(peak_fill_ratio) * 0.88 if compaction_count >= 1 else r)
    vel_bonus = min(0.08, max(0.0, (token_velocity - 4000.0) / 40_000.0))

    if r >= pre_compaction_fill or compression_streaks >= 1 or compaction_count >= 1 or (est_turns_left is not None and est_turns_left <= 4.0 and r >= 0.56):
        return round(min(1.0, 0.94 + min(0.06, max(0.0, r - pre_compaction_fill) * 0.25 + (compression_streaks + compaction_count) * 0.025)), 4), "PRE_COMPACTION_RESCUE"
    if eff_r >= 0.15:
        progress = (eff_r - 0.15) / max(0.05, pre_compaction_fill - 0.15)
        return round(min(0.92, 0.66 + progress * 0.22 + vel_bonus), 4), "OPTIMAL_WINDOW"
    if eff_r >= 0.04:
        progress = (eff_r - 0.04) / 0.11
        return round(min(0.65, 0.28 + progress * 0.34 + vel_bonus), 4), "WARMING"
    return round(max(0.08, eff_r * 6.5), 4), "TOO_EARLY"


def _token_set(text: str) -> set[str]:
    return {t for t in slugify(text).split("-") if len(t) >= 2}


def compute_bot_similarity(snapshot: SessionSnapshot, bot: dict[str, Any]) -> float:
    score = 0.0
    dom_ent = slugify(snapshot.dominant_entity) if snapshot.dominant_entity else ""
    bot_id = slugify(str(bot.get("id") or bot.get("name") or ""))
    bot_domain = str(bot.get("domain") or "").strip().lower()
    bot_path = str(bot.get("project_path") or "").strip().rstrip("/").lower()
    snap_path = (snapshot.workspace_path or "").strip().rstrip("/").lower()
    snap_dom = (snapshot.domain or "").strip().lower()

    if dom_ent and bot_id and dom_ent == bot_id:
        return 1.0
    if snap_dom and bot_domain and snap_dom == bot_domain:
        return 0.98
    if snap_path and bot_path and (snap_path == bot_path or (snap_path.endswith("/" + bot_id) and bot_path.endswith("/" + bot_id))):
        return 0.96

    snap_tokens = set()
    if dom_ent:
        snap_tokens |= _token_set(dom_ent)
    for fm in (snapshot.family_members or []):
        snap_tokens |= _token_set(fm)
    if snap_dom:
        snap_tokens |= _token_set(snap_dom.split(".")[0])
    if snap_path:
        snap_tokens |= _token_set(snap_path.rsplit("/", 1)[-1])

    bot_tokens = _token_set(bot_id) | _token_set(str(bot.get("name") or ""))
    for kw in (bot.get("keywords") or []):
        bot_tokens |= _token_set(str(kw))
    if bot_path:
        bot_tokens |= _token_set(bot_path.rsplit("/", 1)[-1])

    if snap_tokens and bot_tokens:
        inter = len(snap_tokens & bot_tokens)
        union = len(snap_tokens | bot_tokens)
        jaccard = inter / max(1, union)
        containment = inter / max(1, min(len(snap_tokens), len(bot_tokens)))
        score = max(jaccard, containment * 0.82)

    return round(min(1.0, score), 4)


def evaluate_session(
    snapshot: SessionSnapshot,
    *,
    existing_bots: list[dict[str, Any]] | None = None,
    policy: GovernorPolicy | None = None,
    session_memory: dict[str, Any] | None = None,
    recurrence_count: int = 1,
    cross_agent_runtimes: list[str] | None = None,
    snoozed_entities: dict[str, float] | None = None,
    recent_spawn_timestamps: list[float] | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    pol = policy or GovernorPolicy()
    now_ts = now if now is not None else time.time()
    bots = existing_bots or []
    prev = session_memory or {}
    snoozed = snoozed_entities or {}
    recent_spawns = [ts for ts in (recent_spawn_timestamps or []) if (now_ts - ts) <= 3600.0]

    # Axis 1: Entity Gravity & Shannon Focus Concentration (G)
    concentration, dom_share, norm_entropy = compute_focus_concentration(snapshot.entity_counts)
    entity_count_distinct = len([k for k, v in (snapshot.entity_counts or {}).items() if v > 0])
    has_entity = bool(snapshot.dominant_entity)
    specificity_bonus = 0.0
    if snapshot.dominant_entity_type == "repo" and snapshot.workspace_path:
        specificity_bonus = 0.22
    elif snapshot.dominant_entity_type == "domain" and snapshot.domain:
        specificity_bonus = 0.20
    elif snapshot.dominant_entity_type == "named":
        specificity_bonus = 0.14
    if len(snapshot.family_members) >= 2:
        specificity_bonus = min(0.28, specificity_bonus + 0.06)

    if not has_entity:
        axis_entity_gravity = 0.0
    else:
        raw_g = (dom_share * 0.52) + (concentration * 0.28) + specificity_bonus
        if entity_count_distinct >= 3 and dom_share < pol.min_dominant_share:
            raw_g *= 0.45
        axis_entity_gravity = round(min(1.0, max(0.0, raw_g)), 4)

    # Axis 2: Sustained Commitment & Mutation Depth (D)
    turn_score = min(1.0, snapshot.turn_count / 5.0)
    mutation_score = min(1.0, (snapshot.mutation_count * 1.0 + snapshot.read_count * 0.18) / 5.0)
    time_score = min(1.0, snapshot.duration_min / 15.0)
    recurrence_bonus = min(0.24, max(0, recurrence_count - 1) * 0.12)
    compaction_maturity = 0.12 if snapshot.compaction_count >= 1 else 0.0
    axis_commitment = round(
        min(1.0, turn_score * 0.30 + mutation_score * 0.45 + time_score * 0.15 + recurrence_bonus + compaction_maturity + (0.10 if snapshot.verified_commands else 0.0)),
        4,
    )

    # Axis 3: Context Window Pressure & Compaction Timing (W)
    peak_fill = round(min(1.0, snapshot.peak_context_tokens / max(1, snapshot.compaction_ceiling)), 4)
    axis_context_pressure, timing_phase = compute_context_pressure_score(
        snapshot.context_fill_ratio,
        snapshot.token_velocity_per_min,
        snapshot.est_turns_to_compaction,
        snapshot.compression_streaks,
        pol.pre_compaction_fill,
        compaction_count=snapshot.compaction_count,
        peak_fill_ratio=peak_fill,
    )

    # Axis 4: Friction & Specialization Gain (F)
    stack_total = sum((snapshot.stack_signals or {}).values())
    ext_total = sum((snapshot.extensions or {}).values())
    spec_density = min(1.0, (stack_total * 0.06) + (ext_total * 0.05) + (0.18 if snapshot.ports else 0.0))
    friction_gain = min(0.45, snapshot.error_count * 0.11 + len(snapshot.pitfalls) * 0.08)
    axis_specialization = round(min(1.0, spec_density * 0.65 + friction_gain + (0.12 if len(snapshot.key_files) >= 3 else 0.0)), 4)

    # Axis 5: Anti-Bloat Novelty & Deduplication (N)
    best_match_bot: dict[str, Any] | None = None
    best_similarity = 0.0
    for bot in bots:
        sim = compute_bot_similarity(snapshot, bot)
        if sim > best_similarity:
            best_similarity = sim
            best_match_bot = bot

    matched_existing = None
    if best_similarity >= pol.similarity_dedupe_threshold:
        dom_slug_check = slugify(snapshot.dominant_entity) if has_entity else ""
        bot_slug_check = slugify(str(best_match_bot.get("id") or best_match_bot.get("name") or "")) if best_match_bot else ""
        if not (entity_count_distinct >= 3 and dom_share < pol.min_dominant_share) or dom_slug_check == bot_slug_check:
            matched_existing = best_match_bot
    axis_novelty = round(max(0.0, 1.0 - (best_similarity if matched_existing else 0.0)), 4)

    anti_overbot_guards: list[str] = []
    anti_underbot_triggers: list[str] = []
    missing_to_forge: list[str] = []

    composite = (
        axis_entity_gravity * 0.34
        + axis_commitment * 0.30
        + axis_context_pressure * 0.21
        + axis_specialization * 0.15
    )

    # Cross-Agent Handoff & Multi-Runtime Continuity (AGY <-> Hermes <-> Meta Muse Code)
    handoff_runtimes = sorted(
        {str(r).strip().lower() for r in [*(cross_agent_runtimes or []), snapshot.runtime] if r and str(r).strip().lower() != "synthetic"}
    )
    is_cross_agent_handoff = bool(
        has_entity
        and not snapshot.is_subagent
        and len(handoff_runtimes) >= 2
        and dom_share >= pol.min_dominant_share
        and (snapshot.turn_count >= 2 or snapshot.mutation_count >= 1)
    )
    if is_cross_agent_handoff:
        composite = min(1.0, composite + 0.09)
        rt_chain = " ↔ ".join(r.upper() for r in handoff_runtimes)
        anti_underbot_triggers.append(
            f"Cross-agent handoff detected ({rt_chain} on '{snapshot.dominant_entity}') — shared bot memory prevents multi-runtime fragmentation"
        )

    pre_compaction_rescue = (
        timing_phase == "PRE_COMPACTION_RESCUE"
        and has_entity
        and dom_share >= pol.min_dominant_share
        and (snapshot.turn_count >= 2 or snapshot.mutation_count >= 1 or snapshot.compaction_count >= 1)
    )
    if pre_compaction_rescue:
        composite = min(1.0, composite + 0.12)
        if snapshot.compaction_count >= 1:
            anti_underbot_triggers.append(
                f"Compaction history detected ({snapshot.compaction_count} reset(s), peak {round(peak_fill * 100)}%) — preserving distilled memory"
            )
        else:
            anti_underbot_triggers.append(
                f"Pre-compaction rescue ({round(snapshot.context_fill_ratio * 100)}% of ceiling — distilling before truncation)"
            )

    if len(snapshot.family_members) >= 2:
        anti_underbot_triggers.append(f"Unified multi-repo product family: {', '.join(snapshot.family_members[:4])}")

    if recurrence_count >= 2 and has_entity:
        anti_underbot_triggers.append(f"Cross-session recurrence ({recurrence_count} sessions focused on '{snapshot.dominant_entity}')")

    if snapshot.explicit_bot_request and has_entity:
        composite = max(composite, pol.spawn_threshold + 0.06)
        anti_underbot_triggers.append("Explicit user intent to create a dedicated bot")

    if snapshot.mutation_count >= 3:
        anti_underbot_triggers.append(f"Sustained write/build depth ({snapshot.mutation_count} mutations)")

    if snapshot.error_count >= 2 and snapshot.pitfalls:
        anti_underbot_triggers.append(f"High friction ({snapshot.error_count} errors) — isolating guardrails prevents repeat loops")

    composite = round(min(1.0, max(0.0, composite)), 4)

    blueprint = synthesize_bot_blueprint(snapshot, matched_existing=matched_existing) if has_entity else None

    dom_slug = slugify(snapshot.dominant_entity) if has_entity else ""
    snooze_until = float(snoozed.get(dom_slug, 0.0)) if dom_slug else 0.0
    is_snoozed = snooze_until > now_ts and not snapshot.explicit_bot_request

    budget_exhausted = len(recent_spawns) >= pol.max_spawns_per_hour and not snapshot.explicit_bot_request
    last_spawn_ts = max(recent_spawns) if recent_spawns else 0.0
    in_cooldown = (now_ts - last_spawn_ts) < pol.cooldown_sec and last_spawn_ts > 0 and not snapshot.explicit_bot_request and not pre_compaction_rescue

    subagent_blocked = bool(snapshot.is_subagent and pol.suppress_subagent_spawns and not snapshot.explicit_bot_request)
    if subagent_blocked:
        anti_overbot_guards.append(
            f"Worker subagent of {snapshot.parent_session_id[:16]} — independent bot forging suppressed to prevent parallel sprawl"
        )

    if not has_entity:
        anti_overbot_guards.append("No anchored repo, domain, or named project detected (general Q&A)")
        missing_to_forge.append("Anchor work to a specific repo, domain, or named project")
    elif entity_count_distinct >= 3 and dom_share < pol.min_dominant_share:
        anti_overbot_guards.append(
            f"High entity entropy ({entity_count_distinct} targets, dominant share {round(dom_share * 100)}% < {round(pol.min_dominant_share * 100)}% floor)"
        )
        missing_to_forge.append(f"Focus >= {round(pol.min_dominant_share * 100)}% of activity on one target")

    is_shallow_single_turn = (
        snapshot.turn_count <= 1
        and snapshot.mutation_count == 0
        and snapshot.step_count <= 8
        and snapshot.compaction_count == 0
        and not snapshot.explicit_bot_request
    )
    if is_shallow_single_turn:
        anti_overbot_guards.append("Single-turn read-only interaction — insufficient commitment depth")
        missing_to_forge.append("Sustained multi-turn work or real file/build mutations")

    if timing_phase == "TOO_EARLY" and not snapshot.explicit_bot_request:
        anti_overbot_guards.append(f"Context window too immature ({round(snapshot.context_fill_ratio * 100)}% fill) — waiting for richer signal")
        missing_to_forge.append("Accumulate meaningful context before crystallizing bot memories")

    if is_snoozed:
        mins_left = max(1, int((snooze_until - now_ts) / 60))
        anti_overbot_guards.append(f"Operator dismissed '{dom_slug}' — snoozed for {mins_left}m")

    if budget_exhausted:
        anti_overbot_guards.append(f"Hourly auto-spawn budget reached ({len(recent_spawns)}/{pol.max_spawns_per_hour})")
    elif in_cooldown:
        anti_overbot_guards.append(f"Global spawn cooldown active ({int(pol.cooldown_sec - (now_ts - last_spawn_ts))}s remaining)")

    # Schmitt-Trigger Hysteresis & State Machine
    prev_state = str(prev.get("decision") or "HOLD_OBSERVE")
    prev_dwell = int(prev.get("dwell_ticks") or 0)
    prev_entity = str(prev.get("dominant_entity") or "")
    same_entity = bool(dom_slug and dom_slug == prev_entity)
    dwell_ticks = (prev_dwell + 1) if (same_entity and composite >= pol.incubate_threshold) else (1 if composite >= pol.incubate_threshold else 0)

    decision = "HOLD_OBSERVE"
    verdict_summary = ""
    evolution_delta: list[str] = []

    if matched_existing is not None:
        anti_overbot_guards.append(
            f"Matched existing bot '{matched_existing.get('name')}' (similarity {round(best_similarity * 100)}%) — duplicate forge blocked"
        )
        if blueprint:
            existing_text = (str(matched_existing.get("system_prompt") or "") + " " + str(matched_existing.get("tagline") or "")).lower()
            for mem in blueprint.get("pinned_memories") or []:
                if mem[:45].lower() not in existing_text:
                    evolution_delta.append(mem)
        should_evolve = bool(
            evolution_delta
            and not subagent_blocked
            and (snapshot.mutation_count >= 2 or pre_compaction_rescue or is_cross_agent_handoff or snapshot.error_count >= 1 or snapshot.context_fill_ratio >= 0.40)
        )
        if should_evolve:
            decision = "EVOLVE_BOT"
            verdict_summary = f"Matched '{matched_existing['name']}' — harvest {len(evolution_delta)} fresh context insights into existing bot memory."
        else:
            decision = "ROUTE_EXISTING"
            verdict_summary = f"Bind session to existing '{matched_existing['name']}' ({matched_existing.get('memory_tag')}) with zero sprawl."
    else:
        hard_blocked = (
            not has_entity
            or is_snoozed
            or subagent_blocked
            or (entity_count_distinct >= 3 and dom_share < pol.min_dominant_share and not snapshot.explicit_bot_request)
            or is_shallow_single_turn
        )

        if hard_blocked:
            decision = "HOLD_OBSERVE"
            verdict_summary = anti_overbot_guards[0] if anti_overbot_guards else "Observing context stream."
        elif composite >= pol.spawn_threshold:
            needs_dwell = (
                (dwell_ticks < pol.min_dwell_ticks)
                and not pre_compaction_rescue
                and not is_cross_agent_handoff
                and not snapshot.explicit_bot_request
                and snapshot.mutation_count < 3
                and snapshot.turn_count < 4
            )
            if budget_exhausted or in_cooldown or needs_dwell:
                decision = "INCUBATING"
                if needs_dwell:
                    anti_overbot_guards.append(f"Hysteresis dwell gate ({dwell_ticks}/{pol.min_dwell_ticks} consecutive confirmations)")
                    missing_to_forge.append(f"Hold focus for {pol.min_dwell_ticks - dwell_ticks} more scan tick(s)")
                verdict_summary = f"Candidate '{blueprint['name']}' ({blueprint['archetype_label']}) ready — gated by hysteresis/budget."
            else:
                decision = "FORGE_BOT"
                verdict_summary = (
                    f"Optimal moment reached ({timing_phase.replace('_', ' ').lower()}) — forge '{blueprint['name']}' as {blueprint['role_title']}."
                )
        elif composite >= pol.incubate_threshold or (prev_state == "INCUBATING" and same_entity and composite >= pol.release_threshold):
            decision = "INCUBATING"
            gap = round(max(0.01, pol.spawn_threshold - composite), 2)
            missing_to_forge.append(f"Need +{gap:.2f} composite evidence (currently {composite:.2f} / {pol.spawn_threshold:.2f})")
            verdict_summary = f"Incubating '{blueprint['name']}' ({blueprint['archetype_label']}) — gathering stronger commitment before forging."
        else:
            decision = "HOLD_OBSERVE"
            verdict_summary = "Below incubation threshold — continuing passive context observation."

    return {
        "session_id": snapshot.session_id,
        "runtime": snapshot.runtime,
        "title": snapshot.title,
        "model": snapshot.model,
        "is_active": snapshot.is_active,
        "is_subagent": snapshot.is_subagent,
        "parent_session_id": snapshot.parent_session_id,
        "decision": decision,
        "verdict_summary": verdict_summary,
        "composite_score": composite,
        "spawn_threshold": pol.spawn_threshold,
        "incubate_threshold": pol.incubate_threshold,
        "release_threshold": pol.release_threshold,
        "timing_phase": timing_phase,
        "dwell_ticks": dwell_ticks,
        "min_dwell_ticks": pol.min_dwell_ticks,
        "pre_compaction_rescue": pre_compaction_rescue,
        "recurrence_count": recurrence_count,
        "handoff": {
            "cross_agent": is_cross_agent_handoff,
            "runtimes": handoff_runtimes,
            "recommended_action": (
                "EVOLVE_SHARED_MEMORY"
                if (is_cross_agent_handoff and matched_existing)
                else ("FORGE_SHARED_BOT" if is_cross_agent_handoff else "SINGLE_RUNTIME")
            ),
        },
        "axes": {
            "entity_gravity": axis_entity_gravity,
            "commitment_depth": axis_commitment,
            "context_pressure": axis_context_pressure,
            "specialization_gain": axis_specialization,
            "novelty": axis_novelty,
        },
        "context_window": {
            "current_tokens": snapshot.current_context_tokens,
            "peak_tokens": snapshot.peak_context_tokens,
            "compaction_count": snapshot.compaction_count,
            "compaction_steps": snapshot.compaction_steps,
            "compaction_ceiling": snapshot.compaction_ceiling,
            "raw_limit": snapshot.raw_context_limit,
            "fill_ratio": snapshot.context_fill_ratio,
            "fill_pct": round(snapshot.context_fill_ratio * 100, 1),
            "peak_fill_pct": round(peak_fill * 100, 1),
            "raw_fill_pct": round(snapshot.raw_fill_ratio * 100, 1),
            "velocity_per_min": snapshot.token_velocity_per_min,
            "est_minutes_to_compaction": snapshot.est_minutes_to_compaction,
            "est_turns_to_compaction": snapshot.est_turns_to_compaction,
            "token_series": snapshot.token_series,
        },
        "focus": {
            "dominant_entity": snapshot.dominant_entity,
            "dominant_entity_type": snapshot.dominant_entity_type,
            "dominant_share": dom_share,
            "family_members": snapshot.family_members,
            "shannon_concentration": concentration,
            "normalized_entropy": norm_entropy,
            "distinct_entities": entity_count_distinct,
            "entity_counts": snapshot.entity_counts,
        },
        "telemetry": {
            "turn_count": snapshot.turn_count,
            "step_count": snapshot.step_count,
            "tool_call_count": snapshot.tool_call_count,
            "mutation_count": snapshot.mutation_count,
            "read_count": snapshot.read_count,
            "error_count": snapshot.error_count,
            "subagent_count": snapshot.subagent_count,
            "duration_min": snapshot.duration_min,
            "last_activity_at": snapshot.last_activity_at,
        },
        "matched_bot": {
            "id": matched_existing.get("id"),
            "name": matched_existing.get("name"),
            "memory_tag": matched_existing.get("memory_tag"),
            "similarity": best_similarity,
        } if matched_existing else None,
        "evolution_delta": evolution_delta[:6],
        "blueprint": blueprint,
        "anti_overbot_guards": anti_overbot_guards,
        "anti_underbot_triggers": anti_underbot_triggers,
        "missing_to_forge": missing_to_forge,
    }


def compute_cross_agent_handoffs(verdicts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Aggregate active multi-runtime project clusters (AGY <-> Hermes <-> Meta Muse Code)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for v in verdicts:
        if v.get("is_subagent"):
            continue
        ent = str((v.get("focus") or {}).get("dominant_entity") or "").strip()
        share = float((v.get("focus") or {}).get("dominant_share") or 0.0)
        if not ent or share < 0.45:
            continue
        slug = slugify(ent)
        groups.setdefault(slug, []).append(v)

    handoffs: list[dict[str, Any]] = []
    for slug, members in groups.items():
        runtimes = sorted({str(m.get("runtime") or "") for m in members if m.get("runtime") and m.get("runtime") != "synthetic"})
        if len(runtimes) < 2:
            continue
        primary = sorted(members, key=lambda m: (float(m.get("composite_score") or 0.0), float((m.get("telemetry") or {}).get("last_activity_at") or 0.0)), reverse=True)[0]
        matched = primary.get("matched_bot")
        max_fill = max(float((m.get("context_window") or {}).get("fill_pct") or 0.0) for m in members)
        etas: list[float] = []
        turns_left: list[float] = []
        for m in members:
            cw_m = m.get("context_window") or {}
            eta_val = cw_m.get("est_minutes_to_compaction")
            if eta_val is not None:
                etas.append(float(eta_val))
            turn_val = cw_m.get("est_turns_to_compaction")
            if turn_val is not None:
                turns_left.append(float(turn_val))
        min_eta = round(min(etas), 1) if etas else None
        min_turns = round(min(turns_left), 1) if turns_left else None
        max_burn = round(max(float((m.get("context_window") or {}).get("velocity_per_min") or 0.0) for m in members), 1)
        any_rescue = any(bool(m.get("pre_compaction_rescue")) for m in members)
        if any_rescue or max_fill >= 68.0 or (min_eta is not None and min_eta <= 10.0):
            urgency = "CRITICAL"
        elif max_fill >= 45.0 or (min_eta is not None and min_eta <= 30.0):
            urgency = "WARNING"
        else:
            urgency = "NOMINAL"

        member_summaries = [
            {
                "session_id": m["session_id"],
                "runtime": m.get("runtime"),
                "title": m.get("title"),
                "decision": m.get("decision"),
                "fill_pct": float((m.get("context_window") or {}).get("fill_pct") or 0.0),
                "est_minutes_to_compaction": (m.get("context_window") or {}).get("est_minutes_to_compaction"),
                "velocity_per_min": float((m.get("context_window") or {}).get("velocity_per_min") or 0.0),
                "pre_compaction_rescue": bool(m.get("pre_compaction_rescue")),
                "already_forged": bool(m.get("already_forged")),
            }
            for m in members
        ]
        already_unified = bool(matched and all(bool(m.get("already_forged")) or m.get("decision") == "ROUTE_EXISTING" for m in members))

        handoffs.append({
            "entity": slug,
            "name": (primary.get("blueprint") or {}).get("name") or slug,
            "runtimes": runtimes,
            "session_ids": [m["session_id"] for m in members],
            "session_count": len(members),
            "top_session_id": primary["session_id"],
            "top_decision": primary["decision"],
            "max_context_fill_pct": round(max_fill, 1),
            "min_eta_minutes": min_eta,
            "min_turns_to_compaction": min_turns,
            "max_burn_tok_per_min": max_burn,
            "pre_compaction_rescue": any_rescue,
            "urgency": urgency,
            "matched_bot": matched,
            "recommended_action": "EVOLVE_SHARED_MEMORY" if matched else "FORGE_SHARED_BOT",
            "unify_action": "EVOLVE_BOT" if matched else "FORGE_BOT",
            "already_unified": already_unified,
            "sessions": member_summaries,
            "summary": f"{' ↔ '.join(r.upper() for r in runtimes)} active on '{slug}' — unify context under shared Project Bot memory.",
        })

    handoffs.sort(key=lambda h: (1 if h["urgency"] == "CRITICAL" else 0, h["session_count"], h["max_context_fill_pct"]), reverse=True)
    return handoffs


def simulate_session_profile(
    payload: dict[str, Any],
    *,
    existing_bots: list[dict[str, Any]] | None = None,
    base_policy: GovernorPolicy | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    """
    Run an arbitrary session profile through the real 5-axis Schmitt-Trigger governor
    and return exact per-axis weighted contributions, boosts, hysteresis state transition,
    and deterministic step-by-step decision reasoning.
    """
    body = dict(payload or {})
    now_ts = now if now is not None else time.time()

    # Merge optional What-If policy overrides without mutating persisted policy
    base_pol_dict = (base_policy or GovernorPolicy()).to_dict()
    raw_overrides = body.get("policy_overrides")
    overrides: dict[str, Any] = dict(raw_overrides) if isinstance(raw_overrides, dict) else {}
    raw_policy = body.get("policy")
    if isinstance(raw_policy, dict):
        overrides = {**raw_policy, **overrides}
    pol = GovernorPolicy.from_dict({**base_pol_dict, **overrides})
    # Keep strict Schmitt-Trigger ordering release < incubate < spawn
    if pol.incubate_threshold >= pol.spawn_threshold:
        pol.incubate_threshold = round(max(0.30, pol.spawn_threshold - 0.14), 3)
    if pol.release_threshold >= pol.incubate_threshold:
        pol.release_threshold = round(max(0.20, pol.incubate_threshold - 0.06), 3)

    # Normalize fill ratio if caller passed percentage (0..100)
    if body.get("context_fill_ratio") is None and body.get("context_fill_pct") is not None:
        try:
            body["context_fill_ratio"] = max(0.0, min(1.0, float(body["context_fill_pct"]) / 100.0))
        except (TypeError, ValueError):
            body["context_fill_ratio"] = 0.38

    runtime = str(body.get("runtime") or "agy").strip().lower()
    if runtime not in {"agy", "hermes", "muse", "synthetic"}:
        runtime = "agy"
    body["runtime"] = runtime
    if not body.get("model"):
        body["model"] = {
            "agy": "gemini-4-neon-high",
            "hermes": "gemini-3.8-flash-high",
            "muse": "muse-spark-1.3",
        }.get(runtime, "gemini-4-neon-high")
    if not body.get("session_id"):
        body["session_id"] = f"{runtime}:sim-lab"

    snap = build_synthetic_snapshot(body)

    # Build Schmitt-Trigger previous memory state so What-If dwell & release hysteresis can be tested live
    prev_decision = str(body.get("prev_decision") or "HOLD_OBSERVE").strip().upper()
    if prev_decision not in {"HOLD_OBSERVE", "INCUBATING", "FORGE_BOT"}:
        prev_decision = "HOLD_OBSERVE"
    requested_dwell = body.get("dwell_ticks")
    if requested_dwell is None:
        target_dwell = pol.min_dwell_ticks
    else:
        try:
            target_dwell = max(0, min(8, int(requested_dwell)))
        except (TypeError, ValueError):
            target_dwell = pol.min_dwell_ticks

    dom_slug = slugify(snap.dominant_entity) if snap.dominant_entity else ""
    if dom_slug and (target_dwell > 1 or prev_decision == "INCUBATING"):
        prev_mem = {
            "decision": prev_decision,
            "dwell_ticks": max(0, target_dwell - 1) if target_dwell > 0 else 0,
            "dominant_entity": dom_slug,
        }
    else:
        prev_mem = {}

    recurrence_count = max(1, min(15, int(body.get("recurrence_count") or 1)))
    raw_cross = body.get("cross_agent_runtimes")
    cross_rts = [str(r).strip().lower() for r in raw_cross if str(r).strip()] if isinstance(raw_cross, list) else None

    recent_spawns_n = max(0, min(20, int(body.get("recent_spawns_in_hour") or 0)))
    # Space synthetic spawns beyond cooldown unless budget is hit or cooldown specifically requested
    in_cooldown_flag = bool(body.get("in_cooldown", False))
    if recent_spawns_n > 0:
        if in_cooldown_flag:
            recent_spawns = [now_ts - max(10, pol.cooldown_sec // 3) - (i * 200) for i in range(recent_spawns_n)]
        else:
            recent_spawns = [now_ts - (pol.cooldown_sec + 60) - (i * 180) for i in range(recent_spawns_n)]
    else:
        recent_spawns = [now_ts - max(10, pol.cooldown_sec // 3)] if in_cooldown_flag else []

    verdict = evaluate_session(
        snap,
        existing_bots=existing_bots or [],
        policy=pol,
        session_memory=prev_mem,
        recurrence_count=recurrence_count,
        cross_agent_runtimes=cross_rts,
        recent_spawn_timestamps=recent_spawns,
        now=now_ts,
    )

    ax = verdict["axes"]
    cw = verdict["context_window"]
    focus = verdict["focus"]
    tel = verdict["telemetry"]
    handoff = verdict["handoff"]
    matched = verdict.get("matched_bot")

    weights = {
        "entity_gravity": 0.34,
        "commitment_depth": 0.30,
        "context_pressure": 0.21,
        "specialization_gain": 0.15,
        "novelty": 0.0,
    }
    base_weighted = round(
        ax["entity_gravity"] * 0.34
        + ax["commitment_depth"] * 0.30
        + ax["context_pressure"] * 0.21
        + ax["specialization_gain"] * 0.15,
        4,
    )

    eta_txt = f"ETA ~{cw['est_minutes_to_compaction']}m" if cw.get("est_minutes_to_compaction") is not None else "stable ETA"
    axis_breakdown = [
        {
            "key": "entity_gravity",
            "code": "G",
            "label": "Entity Gravity & Shannon Focus",
            "score": ax["entity_gravity"],
            "weight": weights["entity_gravity"],
            "weighted_contribution": round(ax["entity_gravity"] * weights["entity_gravity"], 4),
            "explanation": (
                f"Anchored to '{focus['dominant_entity']}' ({round(focus['dominant_share'] * 100)}% share, "
                f"concentration {focus['shannon_concentration']:.2f}, {focus['distinct_entities']} target(s))"
                if focus.get("dominant_entity")
                else "No anchored repo, domain, or named project detected (general Q&A)"
            ),
        },
        {
            "key": "commitment_depth",
            "code": "D",
            "label": "Sustained Commitment & Mutations",
            "score": ax["commitment_depth"],
            "weight": weights["commitment_depth"],
            "weighted_contribution": round(ax["commitment_depth"] * weights["commitment_depth"], 4),
            "explanation": (
                f"{tel['turn_count']} turn(s), {tel['mutation_count']} write(s), "
                f"{tel['duration_min']:.1f}m duration, recurrence ×{verdict['recurrence_count']}"
                + (f", {cw['compaction_count']}× compaction maturity" if cw.get("compaction_count") else "")
            ),
        },
        {
            "key": "context_pressure",
            "code": "W",
            "label": "Context Window Pressure & Timing",
            "score": ax["context_pressure"],
            "weight": weights["context_pressure"],
            "weighted_contribution": round(ax["context_pressure"] * weights["context_pressure"], 4),
            "explanation": (
                f"{cw['fill_pct']}% fill ({verdict['timing_phase']}), "
                f"burn {round(cw['velocity_per_min'] / 1000.0, 1)}k tok/min, {eta_txt}"
            ),
        },
        {
            "key": "specialization_gain",
            "code": "F",
            "label": "Friction & Specialization ROI",
            "score": ax["specialization_gain"],
            "weight": weights["specialization_gain"],
            "weighted_contribution": round(ax["specialization_gain"] * weights["specialization_gain"], 4),
            "explanation": (
                f"{tel['error_count']} friction error(s), "
                f"{len((verdict.get('blueprint') or {}).get('key_files') or [])} key file(s), "
                f"archetype: {(verdict.get('blueprint') or {}).get('archetype_label') or 'Observer'}"
            ),
        },
        {
            "key": "novelty",
            "code": "N",
            "label": "Anti-Bloat Novelty & Dedupe Shield",
            "score": ax["novelty"],
            "weight": 0.0,
            "weighted_contribution": 0.0,
            "gate_role": "dedupe_shield",
            "explanation": (
                f"Matched existing bot '{matched['name']}' ({round(matched['similarity'] * 100)}% similarity) — blocks duplicate forge"
                if matched
                else f"Novel project (no existing bot >= {round(pol.similarity_dedupe_threshold * 100)}% similarity) — eligible to forge"
            ),
        },
    ]

    boosts = [
        {
            "id": "cross_agent_handoff",
            "label": "Cross-Agent Handoff Continuity",
            "delta": 0.09 if handoff.get("cross_agent") else 0.0,
            "active": bool(handoff.get("cross_agent")),
            "detail": " ↔ ".join(r.upper() for r in (handoff.get("runtimes") or [])) if handoff.get("cross_agent") else "Single runtime",
        },
        {
            "id": "pre_compaction_rescue",
            "label": "Pre-Compaction Rescue Boost",
            "delta": 0.12 if verdict.get("pre_compaction_rescue") else 0.0,
            "active": bool(verdict.get("pre_compaction_rescue")),
            "detail": f"Triggered at {cw['fill_pct']}% fill (gate {round(pol.pre_compaction_fill * 100)}%)" if verdict.get("pre_compaction_rescue") else f"Below {round(pol.pre_compaction_fill * 100)}% cliff",
        },
        {
            "id": "explicit_bot_request",
            "label": "Explicit User Bot Request",
            "delta": round(max(0.0, verdict["composite_score"] - min(1.0, base_weighted + (0.09 if handoff.get("cross_agent") else 0.0) + (0.12 if verdict.get("pre_compaction_rescue") else 0.0))), 4) if snap.explicit_bot_request else 0.0,
            "active": bool(snap.explicit_bot_request and bool(snap.dominant_entity)),
            "detail": "Direct user bot creation request" if snap.explicit_bot_request else "Automatic evaluation",
        },
    ]

    comp = verdict["composite_score"]
    if comp >= pol.spawn_threshold:
        hyst_zone = "ABOVE_SPAWN_GATE"
    elif comp >= pol.incubate_threshold:
        hyst_zone = "INCUBATE_BAND"
    elif comp >= pol.release_threshold:
        hyst_zone = "HYSTERESIS_HOLD_BAND"
    else:
        hyst_zone = "BELOW_RELEASE_GATE"

    hard_blocked = verdict["decision"] == "HOLD_OBSERVE" and any(
        any(tok in g.lower() for tok in ("no anchored", "entropy", "subagent", "single-turn", "snoozed"))
        for g in verdict.get("anti_overbot_guards") or []
    )
    budget_exhausted = recent_spawns_n >= pol.max_spawns_per_hour and not snap.explicit_bot_request

    schmitt_trigger = {
        "prev_state": prev_decision,
        "next_state": verdict["decision"],
        "base_weighted_score": base_weighted,
        "composite_score": comp,
        "release_threshold": pol.release_threshold,
        "incubate_threshold": pol.incubate_threshold,
        "spawn_threshold": pol.spawn_threshold,
        "pre_compaction_fill": pol.pre_compaction_fill,
        "dwell_ticks": verdict["dwell_ticks"],
        "min_dwell_ticks": pol.min_dwell_ticks,
        "hysteresis_zone": hyst_zone,
        "margin_to_spawn": round(comp - pol.spawn_threshold, 4),
        "margin_to_incubate": round(comp - pol.incubate_threshold, 4),
        "hard_blocked": hard_blocked,
        "dedupe_matched": matched is not None,
        "budget_exhausted": budget_exhausted,
        "recent_spawns_in_hour": recent_spawns_n,
        "max_spawns_per_hour": pol.max_spawns_per_hour,
    }

    reasoning: list[str] = [
        (
            f"Weighted 5-axis base = {base_weighted:.3f} "
            f"(0.34·G={axis_breakdown[0]['weighted_contribution']:.3f} + "
            f"0.30·D={axis_breakdown[1]['weighted_contribution']:.3f} + "
            f"0.21·W={axis_breakdown[2]['weighted_contribution']:.3f} + "
            f"0.15·F={axis_breakdown[3]['weighted_contribution']:.3f})."
        )
    ]
    active_boosts = [b for b in boosts if b["active"]]
    if active_boosts:
        b_desc = ", ".join(f"{b['label']} (+{b['delta']:.2f})" for b in active_boosts)
        reasoning.append(f"Active equilibrium boosts: {b_desc} → final composite = {comp:.3f}.")
    else:
        reasoning.append(f"No urgency boosts active → final composite = {comp:.3f} (spawn gate {pol.spawn_threshold:.2f}, incubate {pol.incubate_threshold:.2f}, release {pol.release_threshold:.2f}).")

    if matched is not None:
        reasoning.append(
            f"Axis N Dedupe Shield matched '{matched['name']}' ({round(matched['similarity'] * 100)}% overlap) → duplicate spawn blocked; routed to {verdict['decision']}."
        )
    elif hard_blocked:
        reasoning.append(f"Hard Over-Bot guard tripped: {verdict['anti_overbot_guards'][0]} → forced HOLD_OBSERVE.")
    elif verdict["decision"] == "FORGE_BOT":
        reasoning.append(
            f"Schmitt-Trigger passed ({comp:.3f} >= {pol.spawn_threshold:.2f}, dwell {verdict['dwell_ticks']}/{pol.min_dwell_ticks}) → FORGE_BOT '{(verdict.get('blueprint') or {}).get('name')}'."
        )
    elif verdict["decision"] == "INCUBATING":
        if prev_decision == "INCUBATING" and comp < pol.incubate_threshold and comp >= pol.release_threshold:
            reasoning.append(
                f"Schmitt-Trigger hysteresis hold: previous state INCUBATING retained because {comp:.3f} >= release_threshold {pol.release_threshold:.2f} (prevents flicker)."
            )
        elif comp >= pol.spawn_threshold:
            reasoning.append(
                f"Composite {comp:.3f} exceeds spawn gate {pol.spawn_threshold:.2f}, but held in INCUBATING by dwell/budget/cooldown guard ({verdict['dwell_ticks']}/{pol.min_dwell_ticks} dwell, {recent_spawns_n}/{pol.max_spawns_per_hour} hourly budget)."
            )
        else:
            reasoning.append(
                f"Composite {comp:.3f} sits in INCUBATE band [{pol.incubate_threshold:.2f}, {pol.spawn_threshold:.2f}) — gathering +{max(0.01, pol.spawn_threshold - comp):.2f} evidence before forging."
            )
    else:
        reasoning.append(
            f"Composite {comp:.3f} sits below incubate gate {pol.incubate_threshold:.2f} → passive HOLD_OBSERVE."
        )

    return {
        "ok": True,
        "simulated": True,
        "policy_used": pol.to_dict(),
        "input_profile": {
            "runtime": runtime,
            "model": snap.model,
            "context_fill_pct": round(snap.context_fill_ratio * 100.0, 1),
            "turn_count": snap.turn_count,
            "mutation_count": snap.mutation_count,
            "error_count": snap.error_count,
            "duration_min": snap.duration_min,
            "compaction_count": snap.compaction_count,
            "recurrence_count": recurrence_count,
            "is_subagent": snap.is_subagent,
            "explicit_bot_request": snap.explicit_bot_request,
            "cross_agent_runtimes": cross_rts or [],
            "prev_decision": prev_decision,
            "dwell_ticks": target_dwell,
            "recent_spawns_in_hour": recent_spawns_n,
        },
        "verdict": verdict,
        "axis_breakdown": axis_breakdown,
        "boosts": boosts,
        "schmitt_trigger": schmitt_trigger,
        "decision_reasoning": reasoning,
    }


CALIBRATION_SCENARIOS: dict[str, dict[str, Any]] = {
    "ephemeral_qa": {
        "name": "1-Turn General Q&A (Must NOT Over-Bot)",
        "expected": "HOLD_OBSERVE",
        "description": "Quick one-off syntax question with zero repo anchor or mutations.",
        "payload": {
            "session_id": "sim:ephemeral-qa",
            "title": "Quick jq JSON filter syntax",
            "model": "gemini-4-neon-high",
            "turn_count": 1,
            "mutation_count": 0,
            "error_count": 0,
            "context_fill_ratio": 0.02,
            "duration_min": 0.6,
            "prompt": "How do I filter an array of JSON objects by status == active using jq in bash?",
        },
    },
    "multi_repo_sweep": {
        "name": "5-Repo Broad Exploration Sweep (Must NOT Over-Bot)",
        "expected": "HOLD_OBSERVE",
        "description": "Agent reads 5 unrelated repos equally — high Shannon entity entropy, zero commitment.",
        "payload": {
            "session_id": "sim:multi-repo-sweep",
            "title": "Audit ports across 5 unrelated repos",
            "model": "gemini-4-neon-high",
            "turn_count": 4,
            "mutation_count": 0,
            "error_count": 0,
            "context_fill_ratio": 0.42,
            "duration_min": 8.0,
            "prompt": "Check ports across ~/NullAITech/zoth-bot-os ~/NullAITech/war-of-zoth ~/NullAITech/zoth-studio-v2 ~/NullAITech/city-desk ~/NullAITech/agent-mock-twin",
            "entity_counts": {
                "zoth-bot-os": 4,
                "war-of-zoth": 4,
                "zoth-studio-v2": 4,
                "city-desk": 4,
                "agent-mock-twin": 4,
            },
            "dominant_entity": "zoth-bot-os",
            "dominant_share": 0.20,
        },
    },
    "subagent_worker_dedupe": {
        "name": "Parallel Subagent Worker (Must NOT Spawn Redundant Bot)",
        "expected": "HOLD_OBSERVE",
        "description": "Child worker subagent spawned by parent orchestrator suppresses duplicate auto-forging.",
        "payload": {
            "session_id": "sim:subagent-worker",
            "title": "Subagent worker auditing hatchvb-api routes",
            "model": "gemini-4-neon-high",
            "turn_count": 3,
            "mutation_count": 3,
            "error_count": 1,
            "context_fill_ratio": 0.45,
            "duration_min": 8.0,
            "is_subagent": True,
            "parent_session_id": "agy:parent-0001",
            "prompt": "Refactor auth routes in ~/NullAITech/hatchvb-api and run pytest",
        },
    },
    "project_family_clustering": {
        "name": "Multi-Repo Product Family Sprint (Must Cluster & FORGE_BOT)",
        "expected": "FORGE_BOT",
        "description": "Work spans hermes-laboratory/hatch, hatchvb-api, and hatch-admin — unifies into one HatchVB bot instead of fragmenting or under-botting.",
        "payload": {
            "session_id": "sim:family-hatchvb",
            "title": "Ship HatchVB storefront, API, and admin updates",
            "model": "gemini-4-neon-high",
            "turn_count": 5,
            "mutation_count": 6,
            "error_count": 2,
            "context_fill_ratio": 0.48,
            "duration_min": 16.0,
            "messages": [
                {"role": "user", "text": "Upgrade checkout & pantry inventory across ~/NullAITech/hermes-laboratory/hatch, ~/NullAITech/hatchvb-api, and ~/NullAITech/hatch-admin for hatchvb.com"},
                {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/hatchvb-api/server.py\nMade 1 replacement in /home/zoth/NullAITech/hatch-admin/src/App.jsx\nCommand exited with code 0\nnpm run build"},
            ],
        },
    },
    "deep_single_sprint": {
        "name": "Deep Single-Project Build Sprint (Optimal FORGE_BOT)",
        "expected": "FORGE_BOT",
        "description": "Sustained multi-turn edits, verified builds, and 38% context fill locked onto one game repo.",
        "payload": {
            "session_id": "sim:deep-sprint",
            "title": "Build War of Zoth Unity combat AI & shaders",
            "model": "claude-opus-5-5-high",
            "turn_count": 6,
            "mutation_count": 7,
            "error_count": 2,
            "context_fill_ratio": 0.38,
            "duration_min": 18.0,
            "messages": [
                {"role": "user", "text": "Upgrade Unity combat steering and GLSL water shaders in ~/NullAITech/war-of-zoth"},
                {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/war-of-zoth/Assets/CombatAI.cs\nError: Shader compilation failed at line 42"},
                {"role": "tool", "text": "Applied 3 edits in /home/zoth/NullAITech/war-of-zoth/Assets/Water.glsl\nCommand exited with code 0\nnpm run build passed"},
                {"role": "user", "text": "Now add spatial hash grid collisions and benchmark 60fps in ~/NullAITech/war-of-zoth"},
            ],
        },
    },
    "pre_compaction_rescue": {
        "name": "74% Context Cliff Pre-Compaction Rescue (Must NOT Under-Bot)",
        "expected": "FORGE_BOT",
        "description": "Focused security sentinel work approaching compaction — distills memories before truncation.",
        "payload": {
            "session_id": "sim:pre-compaction",
            "title": "Harden zero-egress firewall rules before compaction",
            "model": "claude-sonnet-5-5-high",
            "turn_count": 3,
            "mutation_count": 2,
            "error_count": 2,
            "context_fill_ratio": 0.74,
            "duration_min": 14.0,
            "messages": [
                {"role": "user", "text": "Audit CORS allowlists, JWT auth boundaries, and YARA rules in ~/NullAITech/orbital-sentinel"},
                {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/orbital-sentinel/firewall.py\nAssertionError: wildcard origin leaked"},
                {"role": "tool", "text": "Command exited with code 0\npytest tests/test_firewall.py passed in 1.4s"},
            ],
        },
    },
    "existing_bot_evolve": {
        "name": "Existing Bot Active Work (Must EVOLVE_BOT, Never Duplicate)",
        "expected": "EVOLVE_BOT",
        "category": "dedupe",
        "description": "Session hits an existing bot's repo with new pitfalls/tests — evolves memories instead of duplicating.",
        "payload": {
            "session_id": "sim:existing-evolve",
            "title": "Add Android OTA SHA-256 verification to zoth-bot-os",
            "model": "gemini-4-neon-high",
            "turn_count": 5,
            "mutation_count": 4,
            "error_count": 1,
            "context_fill_ratio": 0.46,
            "duration_min": 12.0,
            "messages": [
                {"role": "user", "text": "Fix Android lint and add SHA-256 OTA verification in ~/NullAITech/zoth-bot-os"},
                {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/zoth-bot-os/android/app/src/main/java/MainActivity.java\n./gradlew lintDebug BUILD SUCCESSFUL"},
            ],
        },
        "mock_existing_bots": [
            {
                "id": "zoth-bot-os",
                "name": "Zoth Bot OS",
                "memory_tag": "bot:zoth-bot-os",
                "project_path": "/home/zoth/NullAITech/zoth-bot-os",
                "domain": "",
                "keywords": ["zoth-bot-os", "android"],
                "system_prompt": "Dedicated bot for Zoth Bot OS.",
            }
        ],
    },
    "muse_deep_sprint": {
        "name": "Meta Muse Code Deep Quest VR Sprint (Must FORGE_BOT)",
        "expected": "FORGE_BOT",
        "category": "muse",
        "description": "Meta Muse Code (muse-spark-1.3) compiles Unity C# Quest VR gameplay with verified fixes — governs Muse identically to AGY/Hermes.",
        "payload": {
            "session_id": "muse:sim-emberfall",
            "runtime": "muse",
            "title": "Compile & ship Emberfall Quest VR RPG combat haptics",
            "model": "muse-spark-1.3",
            "turn_count": 5,
            "mutation_count": 5,
            "error_count": 2,
            "context_fill_ratio": 0.60,
            "duration_min": 22.0,
            "subagent_count": 4,
            "messages": [
                {"role": "user", "text": "Fix Unity Meta Quest OpenXR haptics compiler errors in ~/NullAITech/emberfall-vr"},
                {"role": "tool", "text": "edit_file: /home/zoth/NullAITech/emberfall-vr/Assets/Scripts/CombatHaptics.cs\nERROR: CS1061 OVRInput does not contain definition"},
                {"role": "tool", "text": "edit_file: /home/zoth/NullAITech/emberfall-vr/Assets/Scripts/QuestRig.cs\nCommand exited with code 0\nBUILD SUCCESSFUL"},
            ],
        },
    },
    "cross_agent_handoff": {
        "name": "Cross-Agent Handoff AGY ↔ Muse (Must Sync & FORGE_BOT)",
        "expected": "FORGE_BOT",
        "category": "handoff",
        "description": "AGY and Meta Muse Code both modify the same repo — elevates shared bot memory synthesis before context fragments across runtimes.",
        "cross_agent_runtimes": ["agy", "muse"],
        "payload": {
            "session_id": "muse:sim-handoff-relay",
            "runtime": "muse",
            "title": "Cross-agent handoff hardening zoth-relay-mesh daemon",
            "model": "muse-spark-1.3",
            "turn_count": 3,
            "mutation_count": 2,
            "error_count": 1,
            "context_fill_ratio": 0.34,
            "duration_min": 10.0,
            "messages": [
                {"role": "user", "text": "Harden systemd socket and Tailscale allowlist in ~/NullAITech/zoth-relay-mesh"},
                {"role": "tool", "text": "edit_file: /home/zoth/NullAITech/zoth-relay-mesh/server.py\nCommand exited with code 0\npytest tests/test_relay.py passed in 0.8s"},
            ],
        },
    },
}


def run_calibration_suite(policy: GovernorPolicy | None = None) -> dict[str, Any]:
    """Execute all 9 built-in over-botting / under-botting / Muse / handoff proof scenarios."""
    pol = policy or GovernorPolicy()
    results = []
    passed = 0
    overbot_total = overbot_passed = 0
    underbot_total = underbot_passed = 0
    dedupe_total = dedupe_passed = 0
    muse_total = muse_passed = 0
    false_positives = 0
    false_negatives = 0

    for key, spec in CALIBRATION_SCENARIOS.items():
        snap = build_synthetic_snapshot(spec["payload"])
        mock_bots = spec.get("mock_existing_bots") or []
        verdict = evaluate_session(
            snap,
            existing_bots=mock_bots,
            policy=pol,
            session_memory={"decision": "INCUBATING", "dwell_ticks": pol.min_dwell_ticks, "dominant_entity": slugify(snap.dominant_entity)} if key in {"deep_single_sprint", "project_family_clustering", "muse_deep_sprint"} else {},
            cross_agent_runtimes=spec.get("cross_agent_runtimes"),
        )
        ok = verdict["decision"] == spec["expected"]
        if ok:
            passed += 1
        elif spec["expected"] == "HOLD_OBSERVE" and verdict["decision"] in {"FORGE_BOT", "EVOLVE_BOT"}:
            false_positives += 1
        elif spec["expected"] in {"FORGE_BOT", "EVOLVE_BOT"} and verdict["decision"] == "HOLD_OBSERVE":
            false_negatives += 1

        if spec["expected"] == "HOLD_OBSERVE":
            overbot_total += 1
            if ok:
                overbot_passed += 1
        elif spec["expected"] == "EVOLVE_BOT":
            dedupe_total += 1
            if ok:
                dedupe_passed += 1
        else:
            underbot_total += 1
            if ok:
                underbot_passed += 1

        if key in {"muse_deep_sprint", "cross_agent_handoff"}:
            muse_total += 1
            if ok:
                muse_passed += 1

        results.append({
            "id": key,
            "name": spec["name"],
            "description": spec["description"],
            "expected": spec["expected"],
            "actual": verdict["decision"],
            "passed": ok,
            "runtime": snap.runtime,
            "composite_score": verdict["composite_score"],
            "timing_phase": verdict["timing_phase"],
            "archetype": verdict["blueprint"]["archetype_label"] if verdict.get("blueprint") else None,
            "verdict_summary": verdict["verdict_summary"],
            "verdict": verdict,
        })
    return {
        "ok": True,
        "passed": passed,
        "total": len(results),
        "accuracy_pct": round((passed / max(1, len(results))) * 100.0, 1),
        "breakdown": {
            "overbot_guards": {"passed": overbot_passed, "total": overbot_total},
            "underbot_triggers": {"passed": underbot_passed, "total": underbot_total},
            "dedupe_guards": {"passed": dedupe_passed, "total": dedupe_total},
            "muse_and_handoff": {"passed": muse_passed, "total": muse_total},
            "false_positive_rate_pct": round((false_positives / max(1, overbot_total)) * 100.0, 1),
            "false_negative_rate_pct": round((false_negatives / max(1, underbot_total + dedupe_total)) * 100.0, 1),
        },
        "scenarios": results,
    }
