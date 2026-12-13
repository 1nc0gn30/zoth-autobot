#!/usr/bin/env python3
"""
Zoth AutoBot v4.2.0 — Full-History AGY, Multi-Profile Hermes & Meta Muse Code Corpus Backfill Engine.

Scans historical conversations across all 3 AI runtimes, clusters sessions by canonical project
family, aggregates multi-session telemetry (turns, writes, commands, pitfalls, files), runs each
cluster through the 5-Axis Equilibrium Governor & Deduplication Shield, and previews or forges
all missing real project bots into local AutoBot + Zoth Bot OS (:8190).
"""

from __future__ import annotations

import os
import time
from collections import Counter
from pathlib import Path
from typing import Any

import bridge
import context_monitor
import governor
import synthesizer
from context_monitor import SessionSnapshot

_NOISE_SLUGS = frozenset({
    "tmp",
    "temp",
    "home",
    "zoth",
    "root",
    "user",
    "users",
    "workspace",
    "sandbox",
    "desktop",
    "downloads",
    "documents",
    "pictures",
    "videos",
    "music",
    "etc",
    "usr",
    "var",
    "opt",
    "bin",
    "sbin",
    "lib",
    "config",
    "cache",
    "local",
    "share",
    "logs",
    "log",
    "brain",
    "skills",
    "plugins",
    "tests",
    "test",
    "public",
    "src",
    "dist",
    "build",
    "node-modules",
    "general",
    "unknown",
    "default",
    "scratch",
    "research",
    "nullaitech",
    "hermes",
    "hermes-agent",
    "hermes-laboratory",
    "bolt-sites",
    "antigravity",
    "antigravity-cli",
    "muse",
    "gemini",
    "claude",
    "openai",
    "github",
    "google",
    "netlify",
    "vercel",
    "ts-net",
    "localhost",
    "azoth-local-agent",
    "nullai",
    "nullai-tech",
    "nealfrazier",
    "nealfrazier-tech",
})


def _merge_unique(lists: list[list[str]], *, max_items: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for lst in lists:
        for item in lst or []:
            clean = str(item or "").strip()
            low = clean.lower()
            if clean and low not in seen:
                seen.add(low)
                out.append(clean)
            if len(out) >= max_items:
                return out
    return out


def _pick_best_workspace(snaps: list[SessionSnapshot], canonical_slug: str) -> tuple[str, bool]:
    """Select the strongest workspace directory path across clustered sessions, preferring real dirs on disk."""
    candidates: list[str] = []
    for s in snaps:
        ws = str(s.workspace_path or "").strip()
        if ws and ws not in candidates:
            candidates.append(ws)

    # Also check standard local workspace root if canonical_slug matches an existing directory
    ws_root = Path(os.environ.get("ZOTH_AUTOBOT_WORKSPACE_ROOT", str(Path.home() / "NullAITech"))).expanduser()
    for direct in (
        ws_root / canonical_slug,
        ws_root / "hermes-laboratory" / canonical_slug,
        ws_root / "bolt-sites" / canonical_slug,
        Path.home() / canonical_slug,
    ):
        ds = str(direct)
        if direct.is_dir() and ds not in candidates:
            candidates.insert(0, ds)

    # Prefer directories whose basename closely matches canonical_slug (or family member)
    valid_dirs: list[tuple[int, str]] = []
    for c in candidates:
        try:
            p = Path(c).expanduser()
            if not p.is_dir():
                continue
            rp = p.resolve()
            if rp == Path.home().resolve() or rp == ws_root.resolve():
                continue
            b_slug = synthesizer.strict_slugify(rp.name)
            canon_alias = context_monitor._PROJECT_FAMILY_ALIASES.get(b_slug, b_slug)
            score = 2 if (b_slug == canonical_slug or canon_alias == canonical_slug) else (
                1 if (canonical_slug in b_slug or b_slug in canonical_slug) else 0
            )
            valid_dirs.append((score, str(rp)))
        except Exception:
            continue
    if valid_dirs:
        valid_dirs.sort(key=lambda t: t[0], reverse=True)
        return valid_dirs[0][1], True
    return (candidates[0] if candidates else ""), False


def _aggregate_cluster_snapshot(
    canonical_slug: str,
    snaps: list[SessionSnapshot],
) -> tuple[SessionSnapshot, bool]:
    """Combine multiple historical AGY/Hermes/Muse sessions for one project into a unified SessionSnapshot."""
    ordered = sorted(snaps, key=lambda s: float(s.last_activity_at or 0.0), reverse=True)
    latest = ordered[0]
    ws_path, ws_exists = _pick_best_workspace(ordered, canonical_slug)

    dom_counts: Counter[str] = Counter()
    ent_counts: Counter[str] = Counter()
    ext_counts: Counter[str] = Counter()
    domains: Counter[str] = Counter()
    stack_totals: dict[str, float] = {}
    runtimes = sorted({str(s.runtime or "agy").lower() for s in ordered if s.runtime})

    for s in ordered:
        if s.dominant_entity:
            dom_counts[s.dominant_entity] += max(1, s.turn_count + s.mutation_count)
        for k, v in (s.entity_counts or {}).items():
            ent_counts[k] += int(v or 0)
        for k, v in (s.extensions or {}).items():
            ext_counts[k] += int(v or 0)
        if isinstance(s.stack_signals, dict):
            for k, v in s.stack_signals.items():
                if isinstance(v, (int, float)):
                    stack_totals[str(k)] = round(stack_totals.get(str(k), 0.0) + float(v), 3)
        dom_clean = str(s.domain or "").strip().lower().removeprefix("https://").removeprefix("http://").strip("/").split("/", 1)[0]
        if dom_clean and dom_clean not in governor._ROUTE_UMBRELLA_DOMAINS:
            domains[dom_clean] += 1

    fam_members = _merge_unique(
        [[canonical_slug], *[list(s.family_members or []) for s in ordered]],
        max_items=8,
    )
    key_files = _merge_unique([list(s.key_files or []) for s in ordered], max_items=10)
    verified_cmds = _merge_unique([list(s.verified_commands or []) for s in ordered], max_items=8)
    pitfalls = _merge_unique([list(s.pitfalls or []) for s in ordered], max_items=6)
    prompts = _merge_unique([list(s.user_prompts or []) for s in ordered], max_items=6)
    ports = _merge_unique([[str(p) for p in (s.ports or [])] for s in ordered], max_items=4)

    total_turns = sum(max(1, int(s.turn_count or 0)) for s in ordered)
    total_steps = sum(max(1, int(s.step_count or 0)) for s in ordered)
    total_tools = sum(int(s.tool_call_count or 0) for s in ordered)
    total_muts = sum(int(s.mutation_count or 0) for s in ordered)
    total_reads = sum(int(s.read_count or 0) for s in ordered)
    total_errs = sum(int(s.error_count or 0) for s in ordered)
    total_comp = sum(int(s.compaction_count or 0) for s in ordered)
    peak_fill = max(float(s.context_fill_ratio or 0.0) for s in ordered)
    peak_tok = max(int(s.peak_context_tokens or s.current_context_tokens or 0) for s in ordered)
    best_share = max(float(s.dominant_share or 0.0) for s in ordered)
    best_dom = domains.most_common(1)[0][0] if domains else ""

    agg = SessionSnapshot(
        session_id=f"backfill:{canonical_slug}",
        runtime=latest.runtime if len(runtimes) == 1 else runtimes[0],
        title=f"Corpus Cluster · {canonical_slug} ({len(ordered)} sessions)",
        model=latest.model,
        is_active=any(bool(s.is_active) for s in ordered),
        started_at=min(float(s.started_at or latest.last_activity_at or 0.0) for s in ordered),
        last_activity_at=max(float(s.last_activity_at or 0.0) for s in ordered),
        duration_min=round(sum(float(s.duration_min or 0.25) for s in ordered), 2),
        turn_count=total_turns,
        step_count=total_steps,
        tool_call_count=total_tools,
        mutation_count=total_muts,
        read_count=total_reads,
        error_count=total_errs,
        current_context_tokens=peak_tok,
        peak_context_tokens=peak_tok,
        compaction_count=total_comp,
        raw_context_limit=latest.raw_context_limit,
        compaction_ceiling=latest.compaction_ceiling,
        context_fill_ratio=round(min(1.0, max(peak_fill, 0.28)), 4),
        raw_fill_ratio=latest.raw_fill_ratio,
        token_velocity_per_min=max(float(s.token_velocity_per_min or 0.0) for s in ordered),
        est_minutes_to_compaction=None,
        est_turns_to_compaction=None,
        explicit_bot_request=any(bool(s.explicit_bot_request) for s in ordered),
        is_subagent=False,
        dominant_entity=canonical_slug,
        dominant_entity_type="workspace" if ws_exists else (latest.dominant_entity_type or "repo"),
        dominant_share=round(max(best_share, 0.72 if len(ordered) >= 2 else best_share), 4),
        entity_counts={canonical_slug: max(8, sum(ent_counts.values()) or len(ordered) * 4)},
        family_members=fam_members,
        workspace_path=ws_path,
        domain=best_dom,
        ports=ports,
        extensions=dict(ext_counts.most_common(12)),
        key_files=key_files,
        verified_commands=verified_cmds,
        pitfalls=pitfalls,
        user_prompts=prompts,
        token_series=list(latest.token_series or []),
        compaction_steps=list(latest.compaction_steps or []),
        stack_signals=stack_totals,
        source_path="backfill" if not ws_exists else ws_path,
    )
    return agg, ws_exists


def run_corpus_backfill(
    *,
    agy_limit: int = 200,
    hermes_limit: int = 240,
    muse_limit: int = 120,
    max_age_days: int = 90,
    min_sessions: int = 1,
    min_mutations: int = 2,
    require_existing_workspace: bool = False,
    apply: bool = False,
    selected_slugs: list[str] | None = None,
    sync_to_bot_os: bool = True,
    custom_snapshots: list[SessionSnapshot] | None = None,
) -> dict[str, Any]:
    """
    Scan historical AGY, multi-profile Hermes & Meta Muse Code sessions, discover real project
    candidates with anti-overbot filtering, and optionally forge/evolve missing bots into the fleet.
    """
    t0 = time.perf_counter()
    state = bridge.load_state()
    pol = governor.GovernorPolicy.from_dict(state.get("policy"))
    unified = bridge.get_unified_bots(force_refresh=apply)
    existing_bots = list(unified["bots"])
    deleted_ids = set((state.get("deleted_bots") or {}).keys())

    max_age_sec = float(max(0, int(max_age_days)) * 86_400) if max_age_days and int(max_age_days) > 0 else 0.0

    if custom_snapshots is not None:
        snapshots = list(custom_snapshots)
    elif os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
        snapshots = [
            context_monitor.build_synthetic_snapshot(spec["payload"])
            for spec in governor.CALIBRATION_SCENARIOS.values()
        ]
    else:
        agy_snaps = context_monitor.scan_agy_sessions(limit=max(0, int(agy_limit)), max_age_sec=max_age_sec)
        hermes_snaps = context_monitor.scan_hermes_sessions(limit=max(0, int(hermes_limit)), max_age_sec=max_age_sec)
        muse_snaps = context_monitor.scan_muse_sessions(
            limit=max(0, int(muse_limit)),
            include_subagents=False,
            max_age_sec=max_age_sec,
        )
        snapshots = [*agy_snaps, *hermes_snaps, *muse_snaps]

    scanned_counts = {
        "agy": sum(1 for s in snapshots if s.runtime == "agy"),
        "hermes": sum(1 for s in snapshots if s.runtime == "hermes"),
        "muse": sum(1 for s in snapshots if s.runtime == "muse"),
        "total": len(snapshots),
    }

    # Build canonical slug map across all clean primary sessions
    raw_slugs: set[str] = set()
    for s in snapshots:
        if s.is_subagent or not s.dominant_entity:
            continue
        sl = synthesizer.strict_slugify(s.dominant_entity)
        if sl:
            raw_slugs.add(sl)

    clusters: dict[str, list[SessionSnapshot]] = {}
    filtered_noise = 0
    for s in snapshots:
        if s.is_subagent:
            filtered_noise += 1
            continue
        if not s.dominant_entity or float(s.dominant_share or 0.0) < pol.min_dominant_share:
            filtered_noise += 1
            continue
        norm = synthesizer.strict_slugify(s.dominant_entity)
        canon = context_monitor._PROJECT_FAMILY_ALIASES.get(norm, norm)
        canon = governor.canonical_group_slug(canon, raw_slugs)
        if not canon or len(canon) < 3 or canon in _NOISE_SLUGS:
            filtered_noise += 1
            continue
        clusters.setdefault(canon, []).append(s)

    selected_set = {
        synthesizer.strict_slugify(str(x))
        for x in (selected_slugs or [])
        if str(x or "").strip()
    }
    selected_set.discard("")

    candidates: list[dict[str, Any]] = []
    skipped_low_signal = 0
    for slug, members in clusters.items():
        agg_snap, ws_exists = _aggregate_cluster_snapshot(slug, members)
        runtimes = sorted({str(m.runtime or "agy").lower() for m in members if m.runtime and m.runtime != "synthetic"})
        verdict = governor.evaluate_session(
            agg_snap,
            existing_bots=existing_bots,
            policy=pol,
            session_memory={"dwell_ticks": max(pol.min_dwell_ticks, len(members)), "decision": "INCUBATING"},
            recurrence_count=len(members),
            cross_agent_runtimes=runtimes if len(runtimes) >= 2 else None,
            snoozed_entities=state.get("snoozed_entities") or {},
            recent_spawn_timestamps=[],
        )

        matched = verdict.get("matched_bot")
        decision = str(verdict.get("decision") or "HOLD_OBSERVE")
        if decision == "HOLD_OBSERVE":
            skipped_low_signal += 1
            continue

        # Anti-overbot corpus gate for brand-new bots
        if not matched:
            if len(members) < max(1, int(min_sessions)):
                skipped_low_signal += 1
                continue
            if agg_snap.mutation_count < max(0, int(min_mutations)) and len(members) < 2 and agg_snap.compaction_count == 0:
                skipped_low_signal += 1
                continue
            if require_existing_workspace and not ws_exists:
                skipped_low_signal += 1
                continue

        bp = verdict.get("blueprint")
        if not bp:
            skipped_low_signal += 1
            continue

        is_trashed = slug in deleted_ids
        if matched:
            status_action = "EVOLVE_BOT" if decision == "EVOLVE_BOT" else "ALREADY_COVERED"
        elif is_trashed:
            status_action = "SKIPPED_TRASHED"
        else:
            status_action = "FORGE_BOT"

        candidates.append({
            "slug": slug,
            "name": bp.get("name") or slug,
            "action": status_action,
            "governor_decision": decision,
            "matched_bot_id": matched.get("id") if isinstance(matched, dict) else None,
            "matched_bot_name": matched.get("name") if isinstance(matched, dict) else None,
            "archetype": bp.get("archetype"),
            "archetype_label": bp.get("archetype_label"),
            "default_engine": bp.get("default_engine"),
            "default_model": bp.get("default_model"),
            "runtimes": runtimes,
            "session_count": len(members),
            "sample_sessions": [m.session_id for m in members[:5]],
            "total_turns": agg_snap.turn_count,
            "total_mutations": agg_snap.mutation_count,
            "total_errors": agg_snap.error_count,
            "compaction_count": agg_snap.compaction_count,
            "composite_score": verdict.get("composite_score", 0.0),
            "workspace_path": agg_snap.workspace_path,
            "workspace_exists": ws_exists,
            "domain": agg_snap.domain,
            "key_files": agg_snap.key_files[:6],
            "verified_commands": agg_snap.verified_commands[:4],
            "evolution_delta": verdict.get("evolution_delta") or [],
            "blueprint": bp,
        })

    candidates.sort(
        key=lambda c: (
            1 if c["action"] == "FORGE_BOT" else (0 if c["action"] == "EVOLVE_BOT" else -1),
            1 if c["workspace_exists"] else 0,
            int(c["session_count"]),
            float(c["composite_score"]),
        ),
        reverse=True,
    )

    applied_summary = {"forged": [], "evolved": [], "skipped": [], "errors": []}
    if apply:
        for cand in candidates:
            slug = cand["slug"]
            if selected_set and slug not in selected_set:
                applied_summary["skipped"].append({"slug": slug, "reason": "not_selected"})
                continue
            if cand["action"] == "ALREADY_COVERED":
                applied_summary["skipped"].append({"slug": slug, "reason": "already_covered", "bot_id": cand["matched_bot_id"]})
                continue
            if cand["action"] == "SKIPPED_TRASHED" and slug not in selected_set:
                applied_summary["skipped"].append({"slug": slug, "reason": "in_trash"})
                continue

            act = "EVOLVE_BOT" if cand["action"] == "EVOLVE_BOT" else "FORGE_BOT"
            try:
                res = bridge.forge_or_evolve_bot(
                    cand["blueprint"],
                    action=act,
                    session_id=cand["sample_sessions"][0] if cand["sample_sessions"] else f"backfill:{slug}",
                    evolution_delta=cand.get("evolution_delta") or [],
                    sync_to_bot_os=sync_to_bot_os,
                )
                entry = {
                    "slug": slug,
                    "bot_id": (res.get("bot") or {}).get("id") or slug,
                    "name": (res.get("bot") or {}).get("name") or cand["name"],
                    "synced_to_bot_os": bool(res.get("synced_to_bot_os")),
                }
                if act == "EVOLVE_BOT":
                    applied_summary["evolved"].append(entry)
                else:
                    applied_summary["forged"].append(entry)
                if isinstance(res.get("bot"), dict):
                    existing_bots.append(res["bot"])
                cand["applied"] = True
                cand["applied_action"] = act
                cand["synced_to_bot_os"] = bool(res.get("synced_to_bot_os"))
            except Exception as exc:
                applied_summary["errors"].append({"slug": slug, "error": str(exc)[:180]})

    forgeable_n = sum(1 for c in candidates if c["action"] == "FORGE_BOT")
    evolvable_n = sum(1 for c in candidates if c["action"] == "EVOLVE_BOT")
    covered_n = sum(1 for c in candidates if c["action"] == "ALREADY_COVERED")
    applied_n = len(applied_summary["forged"]) + len(applied_summary["evolved"])
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    return {
        "ok": True,
        "dry_run": not bool(apply),
        "elapsed_ms": elapsed_ms,
        "max_age_days": int(max_age_days or 0),
        "scanned_counts": scanned_counts,
        "summary": {
            "scanned_sessions": scanned_counts["total"],
            "scanned_by_runtime": {
                "agy": scanned_counts["agy"],
                "hermes": scanned_counts["hermes"],
                "muse": scanned_counts["muse"],
            },
            "clusters_found": len(clusters),
            "candidate_count": len(candidates),
            "forge_candidates": forgeable_n,
            "evolve_candidates": evolvable_n,
            "already_covered": covered_n,
            "applied_count": applied_n,
            "filtered_out_noise": filtered_noise,
        },
        "filtered_out_noise": filtered_noise,
        "skipped_low_signal": skipped_low_signal,
        "clusters_found": len(clusters),
        "candidate_count": len(candidates),
        "forgeable_count": forgeable_n,
        "evolvable_count": evolvable_n,
        "already_covered_count": covered_n,
        "candidates": candidates,
        "applied": applied_summary if apply else None,
    }
