#!/usr/bin/env python3
"""
Zoth AutoBot v2.4.0 — 5-Axis Context-Window Equilibrium Governor.

Upgrades in v2.4.0:
  - Hardened GovernorPolicy.from_dict with strict Schmitt-Trigger ordering
    (release < incubate < spawn), safe numeric coercion, and explicit validate_patch().
  - Capped dwell_ticks (eliminating 6s SSD disk churn) & preserved dwell across the
    Schmitt-Trigger hysteresis hold band [release_threshold, incubate_threshold) for
    both INCUBATING and FORGE_BOT previous states.
  - Eliminated cross-repo keyword hijacking, entropy-guard EVOLVE_BOT bypass,
    post-forge spurious EVOLVE_BOT, dead eff_r pressure branch, 2-repo 50/50 tie
    ambiguity, clock-skew budget pinning, and simulator budget spacing overflow.
  - Hardened cross-agent handoff clustering (active requirement, bounded activity gap,
    cross-runtime sibling alignment, full-cluster matched_bot check, 3-tier urgency sort).
"""

from __future__ import annotations

import math
import os
import re
import time
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Any

from context_monitor import SessionSnapshot, build_synthetic_snapshot
import notify
import peers
from synthesizer import strict_slugify, synthesize_bot_blueprint

_GENERIC_SIM_STOPWORDS = frozenset({
    "bot", "api", "app", "web", "os", "pro", "studio", "v2", "v3",
    "server", "client", "ai", "zoth", "project", "local", "tool", "tools",
})

_MEMORY_BOILERPLATE_PREFIXES = (
    "learned guardrail (observed error):",
    "[vault continuity]",
    "high-activity files:",
    "core active files:",
    "verified build/test checks:",
    "verification gates:",
    "latest git state:",
    "active objective:",
    "multi-repo product family unified:",
)


def _safe_float(raw: dict[str, Any], key: str, default: float, lo: float, hi: float) -> float:
    val = raw.get(key, default)
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
        if not math.isfinite(f):
            return default
        return round(max(lo, min(hi, f)), 3)
    except (TypeError, ValueError):
        return default


def _safe_int(raw: dict[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    val = raw.get(key, default)
    if val is None or isinstance(val, bool):
        return default
    try:
        if isinstance(val, float) and not math.isfinite(val):
            return default
        return max(lo, min(hi, int(val)))
    except (TypeError, ValueError):
        return default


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
    webhook_url: str = ""
    webhook_min_severity: str = "critical"  # "critical" | "high"
    desktop_notifications: bool = False
    peer_urls: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def validate_patch(cls, patch: dict[str, Any]) -> dict[str, Any]:
        """Strictly validate an incoming API policy patch, raising ValueError on invalid types."""
        if not isinstance(patch, dict):
            raise ValueError("Policy payload must be a JSON object")
        cleaned: dict[str, Any] = {}
        float_fields = {
            "spawn_threshold": (0.55, 0.88),
            "incubate_threshold": (0.30, 0.65),
            "release_threshold": (0.20, 0.55),
            "pre_compaction_fill": (0.50, 0.90),
            "min_dominant_share": (0.30, 0.75),
            "similarity_dedupe_threshold": (0.35, 0.85),
        }
        int_fields = {
            "min_dwell_ticks": (1, 6),
            "max_spawns_per_hour": (1, 20),
            "cooldown_sec": (15, 1800),
        }
        bool_fields = {"suppress_subagent_spawns", "sync_to_bot_os", "desktop_notifications"}

        if "mode" in patch:
            mode = str(patch["mode"] or "").strip().lower()
            if mode not in {"copilot", "autonomous", "observe"}:
                raise ValueError("mode must be one of: copilot, autonomous, observe")
            cleaned["mode"] = mode

        if "webhook_url" in patch:
            if patch["webhook_url"] is None:
                cleaned["webhook_url"] = ""
            elif not isinstance(patch["webhook_url"], str):
                raise ValueError("webhook_url must be a string")
            else:
                wurl = patch["webhook_url"].strip()
                ok_url, err_url = notify.validate_webhook_url(wurl)
                if not ok_url:
                    raise ValueError(err_url)
                cleaned["webhook_url"] = wurl

        if "webhook_min_severity" in patch:
            wsev = str(patch["webhook_min_severity"] or "").strip().lower()
            if wsev not in {"critical", "high"}:
                raise ValueError("webhook_min_severity must be one of: critical, high")
            cleaned["webhook_min_severity"] = wsev

        if "peer_urls" in patch:
            cleaned["peer_urls"] = peers.validate_peer_urls(patch["peer_urls"])

        for k, (lo, hi) in float_fields.items():
            if k in patch:
                v = patch[k]
                if v is None or isinstance(v, bool):
                    raise ValueError(f"{k} must be a finite number")
                try:
                    fv = float(v)
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"{k} must be a finite number") from exc
                if not math.isfinite(fv):
                    raise ValueError(f"{k} must be a finite number")
                cleaned[k] = round(max(lo, min(hi, fv)), 3)

        for k, (lo, hi) in int_fields.items():
            if k in patch:
                v = patch[k]
                if v is None or isinstance(v, bool) or (isinstance(v, float) and not math.isfinite(v)):
                    raise ValueError(f"{k} must be a finite integer")
                try:
                    iv = int(v)
                except (TypeError, ValueError, OverflowError) as exc:
                    raise ValueError(f"{k} must be a finite integer") from exc
                cleaned[k] = max(lo, min(hi, iv))

        for k in bool_fields:
            if k in patch:
                if not isinstance(patch[k], bool):
                    raise ValueError(f"{k} must be a boolean")
                cleaned[k] = patch[k]

        return cleaned

    @classmethod
    def from_dict(cls, raw: dict[str, Any] | None) -> "GovernorPolicy":
        if not isinstance(raw, dict):
            return cls()
        base = cls()
        mode = str(raw.get("mode") or base.mode).strip().lower()
        if mode not in {"copilot", "autonomous", "observe"}:
            mode = base.mode
        spawn = _safe_float(raw, "spawn_threshold", base.spawn_threshold, 0.55, 0.88)
        incubate = _safe_float(raw, "incubate_threshold", base.incubate_threshold, 0.30, 0.65)
        release = _safe_float(raw, "release_threshold", base.release_threshold, 0.20, 0.55)

        # Enforce strict Schmitt-Trigger ordering: release < incubate < spawn
        if incubate > round(spawn - 0.08, 3):
            incubate = round(max(0.30, spawn - 0.08), 3)
        if release > round(incubate - 0.05, 3):
            release = round(max(0.20, incubate - 0.05), 3)

        raw_wurl = str(raw.get("webhook_url") or "").strip() if isinstance(raw.get("webhook_url"), str) else ""
        if raw_wurl:
            ok_url, _ = notify.validate_webhook_url(raw_wurl)
            if not ok_url:
                raw_wurl = ""
        wsev = str(raw.get("webhook_min_severity") or base.webhook_min_severity).strip().lower()
        if wsev not in {"critical", "high"}:
            wsev = base.webhook_min_severity
        clean_peers: list[str] = []
        if isinstance(raw.get("peer_urls"), list):
            for pu in raw["peer_urls"][: peers.MAX_PEER_URLS]:
                if isinstance(pu, str) and pu.strip():
                    try:
                        norm_p = peers.normalize_peer_url(pu)
                        if norm_p and norm_p not in clean_peers:
                            clean_peers.append(norm_p)
                    except ValueError:
                        continue

        return cls(
            mode=mode,
            spawn_threshold=spawn,
            incubate_threshold=incubate,
            release_threshold=release,
            pre_compaction_fill=_safe_float(raw, "pre_compaction_fill", base.pre_compaction_fill, 0.50, 0.90),
            min_dominant_share=_safe_float(raw, "min_dominant_share", base.min_dominant_share, 0.30, 0.75),
            min_dwell_ticks=_safe_int(raw, "min_dwell_ticks", base.min_dwell_ticks, 1, 6),
            max_spawns_per_hour=_safe_int(raw, "max_spawns_per_hour", base.max_spawns_per_hour, 1, 20),
            cooldown_sec=_safe_int(raw, "cooldown_sec", base.cooldown_sec, 15, 1800),
            similarity_dedupe_threshold=_safe_float(raw, "similarity_dedupe_threshold", base.similarity_dedupe_threshold, 0.35, 0.85),
            suppress_subagent_spawns=bool(raw.get("suppress_subagent_spawns", base.suppress_subagent_spawns)),
            sync_to_bot_os=bool(raw.get("sync_to_bot_os", base.sync_to_bot_os)),
            webhook_url=raw_wurl,
            webhook_min_severity=wsev,
            desktop_notifications=bool(raw.get("desktop_notifications", base.desktop_notifications)),
            peer_urls=clean_peers,
        )


def compute_focus_concentration(entity_counts: dict[str, Any]) -> tuple[float, float, float]:
    clean: dict[str, float] = {}
    for k, v in (entity_counts or {}).items():
        if not str(k or "").strip() or isinstance(v, bool):
            continue
        try:
            fv = float(v)
            if math.isfinite(fv) and fv > 0:
                clean[str(k)] = fv
        except (TypeError, ValueError):
            continue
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
    r = max(0.0, float(fill_ratio or 0.0))
    peak_r = max(r, float(peak_fill_ratio or 0.0))
    comp_cnt = max(0, int(compaction_count or 0))
    fail_streaks = max(0, int(compression_streaks or 0))

    # Effective maturity carries forward after a compaction without blindly latching rescue
    eff_r = max(r, peak_r * 0.88) if comp_cnt >= 1 else r
    vel_bonus = min(0.08, max(0.0, (float(token_velocity or 0.0) - 4000.0) / 40_000.0))

    # Scale turn-countdown rescue floor with custom pre_compaction_fill
    turns_cliff_floor = max(0.35, round(pre_compaction_fill - 0.12, 3))
    high_peak_compaction = comp_cnt >= 1 and (peak_r >= min(pre_compaction_fill, 0.50) or r >= pre_compaction_fill * 0.75)

    if (
        r >= pre_compaction_fill
        or fail_streaks >= 1
        or high_peak_compaction
        or (est_turns_left is not None and est_turns_left <= 4.0 and r >= turns_cliff_floor)
    ):
        # Avoid double-counting compression_streaks + compaction_count
        severity_count = max(fail_streaks, comp_cnt)
        bonus = min(0.06, max(0.0, max(r, peak_r) - pre_compaction_fill) * 0.25 + severity_count * 0.025)
        return round(min(1.0, 0.94 + bonus), 4), "PRE_COMPACTION_RESCUE"
    if eff_r >= 0.15:
        progress = (eff_r - 0.15) / max(0.05, pre_compaction_fill - 0.15)
        return round(min(0.92, 0.66 + progress * 0.22 + vel_bonus), 4), "OPTIMAL_WINDOW"
    if eff_r >= 0.04:
        progress = (eff_r - 0.04) / 0.11
        return round(min(0.65, 0.28 + progress * 0.34 + vel_bonus), 4), "WARMING"
    return round(max(0.08, eff_r * 6.5), 4), "TOO_EARLY"


def _token_set(text: str, *, drop_generic: bool = True) -> set[str]:
    slug = strict_slugify(text)
    if not slug:
        return set()
    toks = {t for t in slug.split("-") if len(t) >= 2}
    if drop_generic:
        specific = toks - _GENERIC_SIM_STOPWORDS
        return specific if specific else toks
    return toks


_ROUTE_UMBRELLA_DOMAINS = frozenset({
    "ts.net", "localhost", "127.0.0.1",
    "nullai.tech", "zoth.nullai.tech", "nealfrazier.tech", "757tech.pro",
    "github.com", "x.com", "twitter.com",
})

_ROUTE_GENERIC_KEYWORDS = frozenset({
    "ts.net", "localhost", "server", "client", "python", "react", "node",
    "build", "test", "tests", "app", "web", "api", "bot", "tool", "tools",
    "zoth", "hermes", "agy", "muse", "nullai", "studio", "project", "local",
})


def _norm_host_domain(raw: str) -> str:
    return str(raw or "").strip().lower().removeprefix("https://").removeprefix("http://").strip("/").split("/", 1)[0]


def compute_bot_similarity(snapshot: SessionSnapshot, bot: dict[str, Any]) -> float:
    score = 0.0
    dom_ent = strict_slugify(snapshot.dominant_entity) if snapshot.dominant_entity else ""
    bot_id = strict_slugify(str(bot.get("id") or bot.get("name") or ""))
    bot_domain = _norm_host_domain(str(bot.get("domain") or ""))
    bot_path = os.path.expanduser(str(bot.get("project_path") or "").strip()).rstrip("/").lower()
    snap_path = os.path.expanduser((snapshot.workspace_path or "").strip()).rstrip("/").lower()
    snap_dom = _norm_host_domain(snapshot.domain or "")

    if dom_ent and bot_id and dom_ent == bot_id:
        return 1.0
    if snap_dom and bot_domain and snap_dom == bot_domain and snap_dom not in _ROUTE_UMBRELLA_DOMAINS:
        return 0.98
    if snap_path and bot_path and (
        snap_path == bot_path
        or (bot_id and snap_path.endswith("/" + bot_id) and bot_path.endswith("/" + bot_id))
    ):
        return 0.96

    snap_tokens: set[str] = set()
    if dom_ent:
        snap_tokens |= _token_set(dom_ent)
    for fm in (snapshot.family_members or []):
        snap_tokens |= _token_set(str(fm))
    if snap_dom:
        snap_tokens |= _token_set(snap_dom.split(".")[0])
    if snap_path:
        snap_tokens |= _token_set(snap_path.rsplit("/", 1)[-1])

    # Primary bot identity tokens (id, name, path tail) weighted higher than secondary keywords
    primary_bot_tokens = _token_set(bot_id) | _token_set(str(bot.get("name") or ""))
    if bot_path:
        primary_bot_tokens |= _token_set(bot_path.rsplit("/", 1)[-1])

    kw_tokens: set[str] = set()
    raw_kws = bot.get("keywords")
    if isinstance(raw_kws, list):
        for kw in raw_kws:
            kw_tokens |= _token_set(str(kw))

    def _sim_pair(a: set[str], b: set[str], contain_weight: float) -> float:
        if not a or not b:
            return 0.0
        inter = len(a & b)
        if inter == 0:
            return 0.0
        union = len(a | b)
        jaccard = inter / max(1, union)
        # Prevent 1-token overlap against multi-token unrelated repos from inflating to 0.82
        min_len = min(len(a), len(b))
        if inter >= 2 or (inter == 1 and min_len == 1 and max(len(a), len(b)) <= 3):
            containment = inter / max(1, min_len)
            return max(jaccard, containment * contain_weight)
        return jaccard

    primary_sim = _sim_pair(snap_tokens, primary_bot_tokens, 0.82)
    kw_sim = _sim_pair(snap_tokens, primary_bot_tokens | kw_tokens, 0.68)
    score = max(primary_sim, kw_sim)
    return round(min(1.0, score), 4)


def _normalize_memory_body(text: str) -> str:
    low = re.sub(r"\s+", " ", str(text or "").strip().lower())
    # Strip leading [Archetype] tags and boilerplate headers
    low = re.sub(r"^\[[^\]]{2,40}\]\s*", "", low)
    for pref in _MEMORY_BOILERPLATE_PREFIXES:
        if low.startswith(pref):
            low = low[len(pref):].strip()
    return low


def _is_memory_covered(candidate: str, existing_memories: list[str], existing_blob: str) -> bool:
    norm_cand = _normalize_memory_body(candidate)
    if not norm_cand:
        return True
    if norm_cand in existing_blob:
        return True
    cand_toks = {t for t in re.findall(r"[a-z0-9_./:-]{3,}", norm_cand)}
    for ex in existing_memories:
        norm_ex = _normalize_memory_body(ex)
        if not norm_ex:
            continue
        if norm_cand == norm_ex or norm_cand in norm_ex or norm_ex in norm_cand:
            return True
        if cand_toks:
            ex_toks = {t for t in re.findall(r"[a-z0-9_./:-]{3,}", norm_ex)}
            if ex_toks:
                inter = len(cand_toks & ex_toks)
                if inter / max(1, min(len(cand_toks), len(ex_toks))) >= 0.78:
                    return True
    return False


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
    bots = [b for b in (existing_bots or []) if isinstance(b, dict)]
    prev = session_memory if isinstance(session_memory, dict) else {}
    snoozed = snoozed_entities if isinstance(snoozed_entities, dict) else {}
    # Guard against future/clock-skew timestamps pinning budget or cooldown
    recent_spawns = [
        float(ts) for ts in (recent_spawn_timestamps or [])
        if isinstance(ts, (int, float)) and 0.0 <= (now_ts - float(ts)) <= 3600.0
    ]

    # Axis 1: Entity Gravity & Shannon Focus Concentration (G)
    concentration, recomputed_share, norm_entropy = compute_focus_concentration(snapshot.entity_counts)
    # Respect un-truncated dominant_share if entity_counts was top-10 truncated
    if snapshot.dominant_share and 0.0 < float(snapshot.dominant_share) < recomputed_share:
        dom_share = round(float(snapshot.dominant_share), 4)
    else:
        dom_share = recomputed_share

    clean_entities = [
        k for k, v in (snapshot.entity_counts or {}).items()
        if str(k or "").strip() and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and float(v) > 0
    ]
    entity_count_distinct = len(clean_entities)
    total_entity_weight = sum(
        float(v) for k, v in (snapshot.entity_counts or {}).items()
        if str(k or "").strip() and isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)) and float(v) > 0
    )
    has_entity = bool((snapshot.dominant_entity or "").strip())

    is_high_entropy_sweep = bool(entity_count_distinct >= 3 and dom_share < pol.min_dominant_share)
    is_two_repo_tie = bool(entity_count_distinct == 2 and norm_entropy >= 0.96 and not snapshot.explicit_bot_request)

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
        if is_high_entropy_sweep:
            raw_g *= 0.45
        elif is_two_repo_tie:
            raw_g *= 0.65
        elif total_entity_weight <= 1.0 and snapshot.mutation_count == 0 and snapshot.turn_count <= 1:
            raw_g *= 0.55
        axis_entity_gravity = round(min(1.0, max(0.0, raw_g)), 4)

    # Axis 2: Sustained Commitment & Mutation Depth (D)
    turn_score = min(1.0, max(0.0, float(snapshot.turn_count or 0)) / 5.0)
    mutation_score = min(1.0, (max(0.0, float(snapshot.mutation_count or 0)) * 1.0 + max(0.0, float(snapshot.read_count or 0)) * 0.18) / 5.0)
    time_score = min(1.0, max(0.0, float(snapshot.duration_min or 0.0)) / 15.0)
    recurrence_bonus = min(0.24, max(0, int(recurrence_count or 1) - 1) * 0.12)
    compaction_maturity = 0.12 if int(snapshot.compaction_count or 0) >= 1 else 0.0
    axis_commitment = round(
        max(
            0.0,
            min(
                1.0,
                turn_score * 0.30
                + mutation_score * 0.45
                + time_score * 0.15
                + recurrence_bonus
                + compaction_maturity
                + (0.10 if snapshot.verified_commands else 0.0),
            ),
        ),
        4,
    )

    # Axis 3: Context Window Pressure & Compaction Timing (W)
    peak_fill = round(min(1.0, max(0.0, float(snapshot.peak_context_tokens or 0)) / max(1, int(snapshot.compaction_ceiling or 1))), 4)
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
    stack_total = sum(max(0.0, float(v)) for v in (snapshot.stack_signals or {}).values() if isinstance(v, (int, float)))
    ext_total = sum(max(0.0, float(v)) for v in (snapshot.extensions or {}).values() if isinstance(v, (int, float)))
    spec_density = min(1.0, (stack_total * 0.06) + (ext_total * 0.05) + (0.18 if snapshot.ports else 0.0))
    friction_gain = min(0.45, max(0.0, float(snapshot.error_count or 0)) * 0.11 + len(snapshot.pitfalls or []) * 0.08)
    axis_specialization = round(
        max(0.0, min(1.0, spec_density * 0.65 + friction_gain + (0.12 if len(snapshot.key_files or []) >= 3 else 0.0))),
        4,
    )

    # Axis 5: Anti-Bloat Novelty & Deduplication (N)
    best_match_bot: dict[str, Any] | None = None
    best_similarity = 0.0
    if has_entity and not is_high_entropy_sweep:
        for bot in bots:
            sim = compute_bot_similarity(snapshot, bot)
            if sim > best_similarity:
                best_similarity = sim
                best_match_bot = bot

    matched_existing = None
    if best_match_bot is not None and best_similarity >= pol.similarity_dedupe_threshold and not is_high_entropy_sweep:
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
        and not is_high_entropy_sweep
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
        and not is_high_entropy_sweep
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

    dom_slug = strict_slugify(snapshot.dominant_entity) if has_entity else ""
    snooze_until = float(snoozed.get(dom_slug, 0.0)) if dom_slug else 0.0
    is_snoozed = snooze_until > now_ts and not snapshot.explicit_bot_request

    budget_exhausted = len(recent_spawns) >= pol.max_spawns_per_hour and not snapshot.explicit_bot_request
    last_spawn_ts = max(recent_spawns) if recent_spawns else 0.0
    in_cooldown = (now_ts - last_spawn_ts) < pol.cooldown_sec and last_spawn_ts > 0 and not snapshot.explicit_bot_request and not pre_compaction_rescue

    subagent_blocked = bool(snapshot.is_subagent and pol.suppress_subagent_spawns and not snapshot.explicit_bot_request)
    if subagent_blocked:
        anti_overbot_guards.append(
            f"Worker subagent of {(snapshot.parent_session_id or 'parent')[:16]} — independent bot forging suppressed to prevent parallel sprawl"
        )

    if not has_entity:
        anti_overbot_guards.append("No anchored repo, domain, or named project detected (general Q&A)")
        missing_to_forge.append("Anchor work to a specific repo, domain, or named project")
    elif is_high_entropy_sweep:
        anti_overbot_guards.append(
            f"High entity entropy ({entity_count_distinct} targets, dominant share {round(dom_share * 100)}% < {round(pol.min_dominant_share * 100)}% floor)"
        )
        missing_to_forge.append(f"Focus >= {round(pol.min_dominant_share * 100)}% of activity on one target")
    elif is_two_repo_tie:
        anti_overbot_guards.append("Ambiguous 50/50 split across 2 repos — waiting for clear dominant focus")
        missing_to_forge.append("Concentrate edits on one primary repository")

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

    if timing_phase == "TOO_EARLY" and not snapshot.explicit_bot_request and not pre_compaction_rescue and composite < pol.spawn_threshold:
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
    prev_dwell = max(0, int(prev.get("dwell_ticks") or 0))
    prev_entity = str(prev.get("dominant_entity") or "")
    same_entity = bool(dom_slug and dom_slug == prev_entity)
    dwell_cap = max(pol.min_dwell_ticks, 6)
    in_hysteresis_hold = (
        same_entity
        and prev_state in {"INCUBATING", "FORGE_BOT"}
        and pol.release_threshold <= composite < pol.incubate_threshold
    )
    if same_entity and composite >= pol.incubate_threshold:
        dwell_ticks = min(dwell_cap, prev_dwell + 1)
    elif in_hysteresis_hold:
        # Preserve accumulated dwell inside hysteresis band instead of resetting to 0
        dwell_ticks = min(dwell_cap, max(1, prev_dwell))
    elif composite >= pol.incubate_threshold:
        dwell_ticks = 1
    else:
        dwell_ticks = 0

    decision = "HOLD_OBSERVE"
    verdict_summary = ""
    evolution_delta: list[str] = []

    if matched_existing is not None:
        matched_name = str(matched_existing.get("name") or matched_existing.get("id") or "bot")
        anti_overbot_guards.append(
            f"Matched existing bot '{matched_name}' (similarity {round(best_similarity * 100)}%) — duplicate forge blocked"
        )
        if blueprint:
            ex_mems = [
                str(m) for m in (matched_existing.get("pinned_memories") or [])
                if str(m or "").strip()
            ] + [
                str(g) for g in (matched_existing.get("guardrails") or [])
                if str(g or "").strip()
            ]
            ex_blob = (
                str(matched_existing.get("system_prompt") or "")
                + "\n"
                + str(matched_existing.get("tagline") or "")
                + "\n"
                + "\n".join(ex_mems)
            ).lower()
            candidates = blueprint.get("fresh_memories") or blueprint.get("pinned_memories") or []
            for mem in candidates:
                if not _is_memory_covered(str(mem), ex_mems, ex_blob):
                    evolution_delta.append(str(mem))

        should_evolve = bool(
            evolution_delta
            and not subagent_blocked
            and not is_snoozed
            and not is_two_repo_tie
            and (snapshot.mutation_count >= 2 or pre_compaction_rescue or is_cross_agent_handoff or snapshot.error_count >= 1 or snapshot.context_fill_ratio >= 0.40)
        )
        if should_evolve:
            decision = "EVOLVE_BOT"
            verdict_summary = f"Matched '{matched_name}' — harvest {len(evolution_delta)} fresh context insights into existing bot memory."
        else:
            decision = "ROUTE_EXISTING"
            matched_tag = matched_existing.get("memory_tag") or f"bot:{matched_existing.get('id') or ''}"
            verdict_summary = f"Bind session to existing '{matched_name}' ({matched_tag}) with zero sprawl."
    else:
        hard_blocked = (
            not has_entity
            or is_snoozed
            or subagent_blocked
            or (is_high_entropy_sweep and not snapshot.explicit_bot_request)
            or is_two_repo_tie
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
        elif composite >= pol.incubate_threshold or in_hysteresis_hold:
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
            "name": matched_existing.get("name") or matched_existing.get("id"),
            "memory_tag": matched_existing.get("memory_tag"),
            "similarity": best_similarity,
        } if matched_existing else None,
        "evolution_delta": evolution_delta[:6],
        "blueprint": blueprint,
        "anti_overbot_guards": anti_overbot_guards,
        "anti_underbot_triggers": anti_underbot_triggers,
        "missing_to_forge": missing_to_forge,
    }


_URGENCY_RANK = {"CRITICAL": 2, "WARNING": 1, "NOMINAL": 0}
_SIBLING_REPO_SUFFIXES = ("-api", "-admin", "-web", "-ui", "-cli", "-android", "-vr", "-server", "-client")


def canonical_group_slug(entity_or_slug: str, all_slugs: set[str] | None = None) -> str:
    """Collapse sibling repo suffixes (e.g. acme + acme-api -> acme) when the stem exists in all_slugs."""
    slug = strict_slugify(entity_or_slug)
    if not slug:
        return ""
    for suf in _SIBLING_REPO_SUFFIXES:
        if slug.endswith(suf) and len(slug) > len(suf) + 2:
            stem = slug[: -len(suf)]
            if all_slugs is None or stem in all_slugs:
                return stem
    return slug


def compute_cross_agent_handoffs(
    verdicts: list[dict[str, Any]],
    *,
    min_dominant_share: float = 0.45,
    max_activity_gap_sec: float = 7200.0,
    policy: GovernorPolicy | None = None,
) -> list[dict[str, Any]]:
    """Aggregate active multi-runtime project clusters (AGY <-> Hermes <-> Meta Muse Code)."""
    pol = policy or GovernorPolicy()
    # Build canonical sibling stem map across verdicts so e.g. acme + acme-api unify across runtimes
    all_slugs: set[str] = set()
    for v in verdicts:
        if v.get("is_subagent"):
            continue
        ent = str((v.get("focus") or {}).get("dominant_entity") or "").strip()
        slug = strict_slugify(ent)
        if slug:
            all_slugs.add(slug)

    groups: dict[str, list[dict[str, Any]]] = {}
    for v in verdicts:
        if v.get("is_subagent"):
            continue
        ent = str((v.get("focus") or {}).get("dominant_entity") or "").strip()
        share = float((v.get("focus") or {}).get("dominant_share") or 0.0)
        if not ent or share < min_dominant_share:
            continue
        slug = strict_slugify(ent)
        if not slug:
            continue
        groups.setdefault(canonical_group_slug(slug, all_slugs), []).append(v)

    handoffs: list[dict[str, Any]] = []
    for slug, members in groups.items():
        # Filter to recent/proximate sessions around the most recently active member
        ts_vals = [float((m.get("telemetry") or {}).get("last_activity_at") or 0.0) for m in members]
        max_ts = max(ts_vals) if ts_vals else 0.0
        if max_ts > 0.0:
            proximate = [
                m for m, ts in zip(members, ts_vals)
                if ts <= 0.0 or (max_ts - ts) <= max_activity_gap_sec
            ]
        else:
            proximate = list(members)

        # Require at least one live/active session (avoid clustering purely dead archived sessions)
        if not any(bool(m.get("is_active", True)) for m in proximate):
            continue

        runtimes = sorted({
            str(m.get("runtime") or "").strip().lower()
            for m in proximate
            if m.get("runtime") and str(m.get("runtime")).strip().lower() != "synthetic"
        })
        if len(runtimes) < 2:
            continue

        members = proximate
        primary = sorted(
            members,
            key=lambda m: (float(m.get("composite_score") or 0.0), float((m.get("telemetry") or {}).get("last_activity_at") or 0.0)),
            reverse=True,
        )[0]
        # Check ALL cluster members for an existing bot match (not just primary)
        matched = primary.get("matched_bot") or next((m.get("matched_bot") for m in members if m.get("matched_bot")), None)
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
        rescue_pct_gate = round(pol.pre_compaction_fill * 100.0, 1)
        if any_rescue or max_fill >= rescue_pct_gate or (min_eta is not None and min_eta <= 10.0):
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

    handoffs.sort(
        key=lambda h: (_URGENCY_RANK.get(h["urgency"], 0), h["session_count"], h["max_context_fill_pct"]),
        reverse=True,
    )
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

    dom_slug = strict_slugify(snap.dominant_entity) if snap.dominant_entity else ""
    if dom_slug and (target_dwell > 1 or prev_decision in {"INCUBATING", "FORGE_BOT"}):
        prev_mem = {
            "decision": prev_decision,
            "dwell_ticks": max(0, target_dwell - 1) if target_dwell > 0 else 0,
            "dominant_entity": dom_slug,
        }
    else:
        prev_mem = {}

    recurrence_count = _safe_int(body, "recurrence_count", 1, 1, 15)
    raw_cross = body.get("cross_agent_runtimes")
    cross_rts = [str(r).strip().lower() for r in raw_cross if str(r).strip()] if isinstance(raw_cross, list) else None

    recent_spawns_n = _safe_int(body, "recent_spawns_in_hour", 0, 0, 20)
    # Distribute synthetic spawns strictly inside the 3600s window so budget counts always match
    in_cooldown_flag = bool(body.get("in_cooldown", False))
    if recent_spawns_n > 0:
        min_age = max(10.0, pol.cooldown_sec / 3.0) if in_cooldown_flag else min(3500.0, float(pol.cooldown_sec) + 30.0)
        max_age = 3540.0
        if recent_spawns_n == 1:
            recent_spawns = [now_ts - min_age]
        else:
            span = max(1.0, max_age - min_age)
            step = span / (recent_spawns_n - 1)
            recent_spawns = [now_ts - (min_age + i * step) for i in range(recent_spawns_n)]
    else:
        recent_spawns = [now_ts - max(10.0, pol.cooldown_sec / 3.0)] if in_cooldown_flag else []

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
        any(tok in g.lower() for tok in ("no anchored", "entropy", "50/50 split", "subagent", "single-turn", "snoozed"))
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
        if prev_decision in {"INCUBATING", "FORGE_BOT"} and comp < pol.incubate_threshold and comp >= pol.release_threshold:
            reasoning.append(
                f"Schmitt-Trigger hysteresis hold: previous state {prev_decision} retained because {comp:.3f} >= release_threshold {pol.release_threshold:.2f} (prevents flicker)."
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
            session_memory={"decision": "INCUBATING", "dwell_ticks": pol.min_dwell_ticks, "dominant_entity": strict_slugify(snap.dominant_entity)} if key in {"deep_single_sprint", "project_family_clustering", "muse_deep_sprint"} else {},
            cross_agent_runtimes=spec.get("cross_agent_runtimes"),
        )
        ok = verdict["decision"] == spec["expected"]
        if ok:
            passed += 1
        elif spec["expected"] == "HOLD_OBSERVE" and verdict["decision"] in {"FORGE_BOT", "EVOLVE_BOT", "INCUBATING"}:
            false_positives += 1
        elif spec["expected"] == "EVOLVE_BOT" and verdict["decision"] == "FORGE_BOT":
            false_positives += 1
        elif spec["expected"] in {"FORGE_BOT", "EVOLVE_BOT"} and verdict["decision"] in {"HOLD_OBSERVE", "INCUBATING", "ROUTE_EXISTING"}:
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
            "false_positive_rate_pct": round((false_positives / max(1, overbot_total + dedupe_total)) * 100.0, 1),
            "false_negative_rate_pct": round((false_negatives / max(1, underbot_total + dedupe_total)) * 100.0, 1),
        },
        "scenarios": results,
    }


def replay_session_trajectory(
    snapshot: SessionSnapshot,
    *,
    policy: GovernorPolicy | None = None,
    existing_bots: list[dict[str, Any]] | None = None,
    cross_agent_runtimes: list[str] | None = None,
    max_steps: int = 16,
) -> dict[str, Any]:
    """
    Chronologically replay a session's context trajectory through the 5-axis Schmitt-Trigger Governor
    to pinpoint the exact step and context fill % where equilibrium crosses INCUBATING -> FORGE_BOT/EVOLVE_BOT.
    """
    import dataclasses

    pol = policy or GovernorPolicy()
    ceiling = max(1, int(snapshot.compaction_ceiling or 200_000))
    raw_lim = max(1, int(snapshot.raw_context_limit or ceiling))
    series = list(snapshot.token_series or [])
    if len(series) >= 2:
        if len(series) > max_steps:
            # Sample uniformly while preserving first, last, and compacted indices
            pinned: set[int] = {0, len(series) - 1}
            for i, pt in enumerate(series):
                if pt.get("compacted"):
                    pinned.add(i)
            rem = max(0, max_steps - len(pinned))
            unpinned = [i for i in range(1, len(series) - 1) if i not in pinned]
            if unpinned and rem > 0:
                step = len(unpinned) / float(rem)
                for k in range(rem):
                    pinned.add(unpinned[min(len(unpinned) - 1, int(k * step))])
            ordered = sorted(pinned)
            if len(ordered) > max_steps:
                # Always retain start (0) and final state (len(series) - 1) even when many compaction markers exist
                mid = ordered[1:-1][: max(0, max_steps - 2)]
                ordered = [ordered[0], *mid, ordered[-1]]
            points = [series[i] for i in ordered]
        else:
            points = series
    else:
        # Synthesize 6 progressive fill checkpoints from start to current occupancy
        cur_tok = max(1, int(snapshot.current_context_tokens or int(snapshot.context_fill_ratio * ceiling)))
        points = [
            {"step": i + 1, "tokens": max(1, int(cur_tok * frac)), "compacted": False}
            for i, frac in enumerate((0.12, 0.25, 0.42, 0.62, 0.82, 1.0))
        ]

    timeline: list[dict[str, Any]] = []
    sess_mem: dict[str, Any] = {}
    peak_so_far = 0
    compactions_so_far = 0
    tipping_point: dict[str, Any] | None = None
    first_incubating: dict[str, Any] | None = None
    total_pts = len(points)

    for idx, pt in enumerate(points):
        progress = (idx + 1) / float(max(1, total_pts))
        tok = max(0, int(pt.get("tokens") or 0))
        compacted_here = bool(pt.get("compacted"))
        if compacted_here:
            compactions_so_far += 1
        if tok > peak_so_far:
            peak_so_far = tok
        fill_r = round(min(1.0, tok / float(ceiling)), 4)
        raw_r = round(min(1.0, tok / float(raw_lim)), 4)

        step_snap = dataclasses.replace(
            snapshot,
            turn_count=max(1, int(round(max(1, snapshot.turn_count) * progress))),
            step_count=max(1, int(round(max(1, snapshot.step_count) * progress))),
            mutation_count=int(round(snapshot.mutation_count * progress)),
            read_count=int(round(snapshot.read_count * progress)),
            error_count=int(round(snapshot.error_count * progress)),
            duration_min=max(0.25, round(max(0.25, snapshot.duration_min) * progress, 2)),
            current_context_tokens=tok,
            peak_context_tokens=max(peak_so_far, tok),
            compaction_count=compactions_so_far if series else (snapshot.compaction_count if idx == total_pts - 1 else 0),
            context_fill_ratio=fill_r,
            raw_fill_ratio=raw_r,
        )
        verdict = evaluate_session(
            step_snap,
            existing_bots=existing_bots or [],
            policy=pol,
            session_memory=sess_mem,
            cross_agent_runtimes=cross_agent_runtimes,
        )
        sess_mem = {
            "decision": verdict["decision"],
            "dwell_ticks": verdict["dwell_ticks"],
            "dominant_entity": strict_slugify(snapshot.dominant_entity) if snapshot.dominant_entity else "",
        }
        rec = {
            "idx": idx,
            "step": int(pt.get("step") if pt.get("step") is not None else idx + 1),
            "progress_pct": round(progress * 100.0, 1),
            "tokens": tok,
            "fill_pct": round(fill_r * 100.0, 1),
            "decision": verdict["decision"],
            "composite_score": verdict["composite_score"],
            "timing_phase": verdict["timing_phase"],
            "dwell_ticks": verdict["dwell_ticks"],
            "compacted": compacted_here,
            "pre_compaction_rescue": verdict["pre_compaction_rescue"],
        }
        timeline.append(rec)
        if first_incubating is None and verdict["decision"] in {"INCUBATING", "FORGE_BOT", "EVOLVE_BOT"}:
            first_incubating = rec
        if tipping_point is None and verdict["decision"] in {"FORGE_BOT", "EVOLVE_BOT"}:
            tipping_point = rec

    final = timeline[-1] if timeline else None
    return {
        "ok": True,
        "session_id": snapshot.session_id,
        "runtime": snapshot.runtime,
        "title": snapshot.title,
        "dominant_entity": snapshot.dominant_entity,
        "total_steps": len(timeline),
        "spawn_threshold": pol.spawn_threshold,
        "incubate_threshold": pol.incubate_threshold,
        "first_incubating": first_incubating,
        "tipping_point": tipping_point,
        "final_decision": final["decision"] if final else "HOLD_OBSERVE",
        "final_score": final["composite_score"] if final else 0.0,
        "timeline": timeline,
    }


def sweep_threshold_sensitivity(
    payload: dict[str, Any],
    *,
    existing_bots: list[dict[str, Any]] | None = None,
    base_policy: GovernorPolicy | None = None,
) -> dict[str, Any]:
    """
    Sweep context fill (5%..95%) and spawn threshold (0.55..0.85) for any session profile
    to compute exact tipping points, decision stability bands, and safety margins.
    """
    pol = base_policy or GovernorPolicy()
    fill_curve: list[dict[str, Any]] = []
    forge_tipping_fill: float | None = None
    incubate_tipping_fill: float | None = None

    for pct in range(5, 100, 5):
        p_step = {
            **payload,
            "context_fill_ratio": round(pct / 100.0, 2),
            "context_fill_pct": pct,
        }
        sim = simulate_session_profile(p_step, existing_bots=existing_bots, base_policy=pol)
        v = sim["verdict"]
        pt = {
            "fill_pct": pct,
            "decision": v["decision"],
            "composite_score": v["composite_score"],
            "timing_phase": v["timing_phase"],
            "pre_compaction_rescue": v["pre_compaction_rescue"],
        }
        fill_curve.append(pt)
        if incubate_tipping_fill is None and v["decision"] in {"INCUBATING", "FORGE_BOT", "EVOLVE_BOT"}:
            incubate_tipping_fill = float(pct)
        if forge_tipping_fill is None and v["decision"] in {"FORGE_BOT", "EVOLVE_BOT"}:
            forge_tipping_fill = float(pct)

    gate_sweep: list[dict[str, Any]] = []
    safe_gate_ceiling: float | None = None
    for gate_int in range(55, 90, 5):
        gate = round(gate_int / 100.0, 2)
        raw_ov = payload.get("policy_overrides")
        ov = dict(raw_ov) if isinstance(raw_ov, dict) else {}
        ov["spawn_threshold"] = gate
        p_gate = {**payload, "policy_overrides": ov}
        sim = simulate_session_profile(p_gate, existing_bots=existing_bots, base_policy=pol)
        v = sim["verdict"]
        gate_sweep.append({
            "spawn_threshold": gate,
            "decision": v["decision"],
            "composite_score": v["composite_score"],
            "margin": round(v["composite_score"] - gate, 4),
        })
        if v["decision"] in {"FORGE_BOT", "EVOLVE_BOT"}:
            safe_gate_ceiling = gate

    return {
        "ok": True,
        "runtime": str(payload.get("runtime") or "agy"),
        "active_spawn_threshold": pol.spawn_threshold,
        "incubate_tipping_fill_pct": incubate_tipping_fill,
        "forge_tipping_fill_pct": forge_tipping_fill,
        "safe_gate_ceiling": safe_gate_ceiling,
        "fill_curve": fill_curve,
        "gate_sweep": gate_sweep,
    }


def _build_injectable_bot_context(bot: dict[str, Any]) -> str:
    """Compile a concise, ready-to-inject prompt block for AGY, Hermes, or Meta Muse Code."""
    name = str(bot.get("name") or bot.get("id") or "Project Bot")
    bid = str(bot.get("id") or "")
    arch = str(bot.get("archetype_label") or bot.get("role_title") or "Project Specialist")
    ws = str(bot.get("project_path") or "")
    dom = str(bot.get("domain") or "")
    lines = [
        f"<ZOTH_AUTOBOT_ACTIVE_BOT id=\"{bid}\" name=\"{name}\" archetype=\"{arch}\">",
        f"Memory tag: {bot.get('memory_tag') or f'bot:{bid}'}",
    ]
    if ws:
        lines.append(f"Workspace: {ws}")
    if dom:
        lines.append(f"Domain: https://{dom}/")
    sp = str(bot.get("system_prompt") or "").strip()
    if sp:
        lines.append("System directives:")
        lines.append(sp[:1200])
    cmds = [str(c).strip() for c in (bot.get("verified_commands") or []) if str(c or "").strip()]
    if cmds:
        lines.append("Verified commands: " + " | ".join(cmds[:5]))
    mems = [str(m).strip() for m in (bot.get("pinned_memories") or []) if str(m or "").strip()]
    if mems:
        lines.append("Pinned memories:")
        for m in mems[:8]:
            lines.append(f"- {m[:220]}")
    guards = [str(g).strip() for g in (bot.get("guardrails") or []) if str(g or "").strip()]
    if guards:
        lines.append("Operating guardrails:")
        for g in guards[:5]:
            lines.append(f"- {g[:200]}")
    lines.append("</ZOTH_AUTOBOT_ACTIVE_BOT>")
    return "\n".join(lines)


def route_prompt_to_bot(
    prompt: str,
    *,
    workspace_path: str = "",
    runtime: str = "agy",
    existing_bots: list[dict[str, Any]] | None = None,
    policy: GovernorPolicy | None = None,
    turn_count: int = 3,
    mutation_count: int = 2,
) -> dict[str, Any]:
    """
    Auto-detect for AGY, Hermes & Meta Muse Code whether an incoming task/workspace should:
      - USE_EXISTING_BOT (returns full matched bot + injectable context block)
      - EVOLVE_EXISTING_BOT (matched bot + fresh context to merge)
      - FORGE_NEW_BOT (focused project without a bot yet + synthesized blueprint)
      - NO_BOT_NEEDED (general Q&A, ambiguous multi-repo sweep, or shallow task)
    """
    pol = policy or GovernorPolicy()
    bots = [b for b in (existing_bots or []) if isinstance(b, dict)]
    rt = str(runtime or "agy").strip().lower()
    if rt not in {"agy", "hermes", "muse"}:
        rt = "agy"

    clean_prompt = str(prompt or "").strip()
    clean_ws = str(workspace_path or "").strip()
    ws_norm = os.path.expanduser(clean_ws).rstrip("/").lower() if clean_ws else ""
    ws_slug = strict_slugify(Path(os.path.expanduser(clean_ws)).name) if clean_ws else ""

    # 1. Direct workspace or explicit prompt match against existing bots
    best_bot: dict[str, Any] | None = None
    best_conf = 0.0
    best_rank: tuple[float, int, int, str] = (0.0, 0, 0, "")
    match_reasons: list[str] = []

    prompt_low = clean_prompt.lower()
    prompt_tokens = set(re.findall(r"[a-z0-9][a-z0-9_-]{2,}", prompt_low))

    def _has_boundary_match(needle: str, *, is_domain: bool = False) -> bool:
        if not needle:
            return False
        if is_domain:
            pat = rf"(?<![a-z0-9.-]){re.escape(needle)}(?![a-z0-9-])"
        else:
            pat = rf"(?<![a-z0-9_-]){re.escape(needle)}(?![a-z0-9_-])"
        return bool(re.search(pat, prompt_low))

    for bot in bots:
        bid = strict_slugify(str(bot.get("id") or bot.get("name") or ""))
        if not bid:
            continue
        score = 0.0
        reasons: list[str] = []

        b_ws = os.path.expanduser(str(bot.get("project_path") or "").strip()).rstrip("/").lower()
        if ws_norm and b_ws:
            if ws_norm == b_ws:
                score = max(score, 0.99)
                reasons.append(f"exact workspace match ({bot.get('project_path')})")
            elif ws_norm.startswith(b_ws + "/"):
                prefix_score = round(min(0.98, 0.95 + min(0.03, len(b_ws) / 1000.0)), 4)
                score = max(score, prefix_score)
                reasons.append(f"workspace subpath match ({bot.get('project_path')})")
            elif strict_slugify(Path(b_ws).name) == ws_slug and ws_slug:
                score = max(score, 0.90)
                reasons.append(f"workspace repo name match ({ws_slug})")

        if ws_slug and (ws_slug == bid or canonical_group_slug(ws_slug, {bid, ws_slug}) == bid):
            score = max(score, 0.92)
            reasons.append(f"workspace slug matches bot '{bid}'")

        b_dom = _norm_host_domain(str(bot.get("domain") or ""))
        if b_dom and b_dom not in _ROUTE_UMBRELLA_DOMAINS and _has_boundary_match(b_dom, is_domain=True):
            score = max(score, 0.88)
            reasons.append(f"domain '{b_dom}' mentioned in prompt")

        if bid in prompt_tokens or (len(bid) >= 4 and _has_boundary_match(bid)):
            score = max(score, 0.84)
            reasons.append(f"bot slug '{bid}' referenced in prompt")

        b_name_low = str(bot.get("name") or "").strip().lower()
        if b_name_low and len(b_name_low) >= 4 and _has_boundary_match(b_name_low):
            score = max(score, 0.82)
            reasons.append(f"bot name '{bot.get('name')}' referenced in prompt")

        kws = [str(k or "").strip().lower() for k in (bot.get("keywords") or []) if len(str(k or "").strip()) >= 3]
        kw_hits = [
            k for k in kws
            if k not in _ROUTE_GENERIC_KEYWORDS
            and k not in _ROUTE_UMBRELLA_DOMAINS
            and (k in prompt_tokens or (len(k) >= 5 and _has_boundary_match(k)))
        ]
        if kw_hits:
            kw_score = min(0.80, 0.56 + 0.10 * len(kw_hits))
            if kw_score > score:
                score = kw_score
            reasons.append(f"keyword match ({', '.join(kw_hits[:3])})")

        mem_n = len(bot.get("pinned_memories") or []) if isinstance(bot.get("pinned_memories"), list) else int(bot.get("memory_count") or 0)
        cand_rank = (score, len(reasons), mem_n, bid)
        if score > 0.0 and cand_rank > best_rank:
            best_conf = score
            best_rank = cand_rank
            best_bot = bot
            match_reasons = reasons

    # 2. Also run full 5-axis Governor evaluation on synthetic prompt+workspace snapshot
    eff_turns = max(1, int(3 if turn_count is None else turn_count))
    eff_muts = max(0, int(2 if mutation_count is None else mutation_count))
    combined_prompt = f"{clean_prompt}\nWorkspace: {clean_ws}" if clean_ws else clean_prompt
    snap = build_synthetic_snapshot({
        "session_id": f"{rt}:route-probe",
        "runtime": rt,
        "title": clean_prompt[:80] or (Path(os.path.expanduser(clean_ws)).name if clean_ws else "Route Probe"),
        "prompt": combined_prompt,
        "workspace_path": clean_ws,
        "context_fill_ratio": 0.36,
        "turn_count": eff_turns,
        "mutation_count": eff_muts,
        "error_count": 0,
    })
    verdict = evaluate_session(
        snap,
        existing_bots=bots,
        policy=pol,
        session_memory={"dwell_ticks": pol.min_dwell_ticks, "decision": "INCUBATING"},
    )

    if best_bot is None and isinstance(verdict.get("matched_bot"), dict):
        matched_id = strict_slugify(str(verdict["matched_bot"].get("id") or ""))
        best_bot = next((b for b in bots if strict_slugify(str(b.get("id") or "")) == matched_id), verdict["matched_bot"])
        best_conf = round(max(0.70, float(verdict["matched_bot"].get("similarity") or 0.72)), 3)
        match_reasons = [f"5-axis deduplication shield matched '{best_bot.get('name') or matched_id}'"]

    if best_bot is not None and best_conf >= 0.62:
        verdict_matched_id = strict_slugify(str((verdict.get("matched_bot") or {}).get("id") or ""))
        best_bid = strict_slugify(str(best_bot.get("id") or best_bot.get("name") or ""))
        same_bot_delta = (verdict.get("evolution_delta") or []) if (verdict_matched_id and verdict_matched_id == best_bid) else []
        should_evolve = (
            verdict.get("decision") == "EVOLVE_BOT"
            and bool(same_bot_delta)
            and eff_turns >= 4
            and eff_muts >= 3
        )
        act = "EVOLVE_EXISTING_BOT" if should_evolve else "USE_EXISTING_BOT"
        return {
            "ok": True,
            "action": act,
            "runtime": rt,
            "workspace_path": clean_ws,
            "confidence": round(best_conf, 3),
            "reason": "; ".join(match_reasons[:3]) or f"Matched existing bot '{best_bot.get('name')}'",
            "matched_bot": best_bot,
            "injectable_context": _build_injectable_bot_context(best_bot),
            "evolution_delta": same_bot_delta,
            "suggested_blueprint": None,
            "verdict_score": verdict.get("composite_score", 0.0),
        }

    if verdict.get("decision") == "FORGE_BOT" and verdict.get("blueprint"):
        return {
            "ok": True,
            "action": "FORGE_NEW_BOT",
            "runtime": rt,
            "workspace_path": clean_ws,
            "confidence": round(float(verdict.get("composite_score") or 0.75), 3),
            "reason": verdict.get("verdict_summary") or "Focused project detected with no dedicated bot yet.",
            "matched_bot": None,
            "injectable_context": "",
            "evolution_delta": [],
            "suggested_blueprint": verdict["blueprint"],
            "verdict_score": verdict.get("composite_score", 0.0),
        }

    return {
        "ok": True,
        "action": "NO_BOT_NEEDED",
        "runtime": rt,
        "workspace_path": clean_ws,
        "confidence": round(max(0.0, 1.0 - float(verdict.get("composite_score") or 0.0)), 3),
        "reason": (verdict.get("anti_overbot_guards") or [verdict.get("verdict_summary") or "General or low-commitment prompt — proceed without spawning a bot."])[0],
        "matched_bot": None,
        "injectable_context": "",
        "evolution_delta": [],
        "suggested_blueprint": None,
        "verdict_score": verdict.get("composite_score", 0.0),
    }
