#!/usr/bin/env python3
"""
Zoth AutoBot v4.3.0 — Zero-Dependency Stdio MCP Server (JSON-RPC 2.0).

Exposes all 18 Zoth AutoBot context-window equilibrium governor, routing, bot studio,
and corpus backfill tools directly to Antigravity (AGY), Hermes, Meta Muse Code, or any
MCP-compatible AI runtime:
  1. autobot_scan_windows       : Inspect live AGY/Hermes/Muse windows & verdicts
  2. autobot_handoffs           : Detect active cross-agent (AGY/Hermes/Muse) handoffs + Vault continuity
  3. autobot_timeline           : Inspect rolling Compaction Horizon & Burn-Rate timeline
  4. autobot_simulate_session   : Run What-If session profiles through the 5-axis Governor
  5. autobot_evaluate_context   : Score an arbitrary context trajectory without spawning
  6. autobot_forge_bot          : Forge or evolve a bot and sync to Zoth Bot OS (:8190)
  7. autobot_feedback           : Submit over-bot/under-bot calibration feedback
  8. autobot_fleet_audit        : Audit bot fleet for duplicates & dormant sprawl
  9. autobot_calibration_prove  : Run the 9-scenario mathematical equilibrium proof suite
 10. autobot_project_continuity : Query Chronicle Vault (:8161) continuity recall bridge
 11. autobot_doctor             : Run full operational self-diagnostics & parity checks
 12. autobot_replay_trajectory  : Replay a session's chronological Schmitt-Trigger trajectory or sensitivity sweep
 13. autobot_alerts             : Inspect recent equilibrium state-transition alerts (rescue / forge promotions)
 14. autobot_peer_fleet         : Aggregate multi-host Tailscale/LAN Zoth AutoBot peers or probe a peer node
 15. autobot_handoff_brief      : Compile a secret-redacted, prompt-injection-sanitized Context Handoff Brief
 16. autobot_route_bot          : Auto-detect when to USE an existing bot, EVOLVE it, or FORGE a new bot
 17. autobot_bot_studio         : Manage Bot Fleet Studio (detail, media/files, activity, create, update, delete, restore)
 18. autobot_backfill_corpus    : Scan full AGY, Hermes & Meta Muse Code history to discover or forge missing bots
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import backfill
import bot_activity
import bridge
import context_monitor
import diagnostics
import governor
import lifecycle
import notify
import peers
import runtime_integrator
import synthesizer

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "zoth-autobot-mcp", "version": "4.3.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "autobot_scan_windows",
        "description": "Scan live AGY, Hermes, and Meta Muse Code agent context windows and return 5-axis equilibrium verdicts plus cross-agent handoffs.",
        "annotations": {
            "title": "Scan Live Agent Context Windows",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "agy_limit": {"type": "integer", "default": 10, "minimum": 0, "maximum": 50},
                "hermes_limit": {"type": "integer", "default": 4, "minimum": 0, "maximum": 50},
                "muse_limit": {"type": "integer", "default": 5, "minimum": 0, "maximum": 50},
                "runtime": {"type": "string", "enum": ["all", "agy", "hermes", "muse"], "default": "all"},
            },
        },
    },
    {
        "name": "autobot_handoffs",
        "description": "Detect projects actively shared across multiple AI agent runtimes (AGY, Hermes, Meta Muse Code) enriched with Chronicle Vault continuity warnings.",
        "annotations": {
            "title": "Detect Cross-Agent Handoffs",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "autobot_timeline",
        "description": "Compute rolling Compaction Horizon Timeline & Burn-Rate telemetry across AGY, Hermes, and Meta Muse Code sessions.",
        "annotations": {
            "title": "Compaction Horizon Timeline",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "runtime": {"type": "string", "enum": ["all", "agy", "hermes", "muse"], "default": "all"},
                "limit": {"type": "integer", "default": 16, "minimum": 1, "maximum": 100},
                "include_subagents": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "autobot_simulate_session",
        "description": "Simulate an arbitrary What-If session profile through the real 5-axis Schmitt-Trigger Governor with exact per-axis weighted contributions and step-by-step decision reasoning.",
        "annotations": {
            "title": "Simulate 5-Axis Governor Session",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "required": ["prompt"],
            "properties": {
                "prompt": {"type": "string"},
                "runtime": {"type": "string", "enum": ["agy", "hermes", "muse"], "default": "agy"},
                "context_fill_ratio": {"type": "number", "default": 0.38},
                "turn_count": {"type": "integer", "default": 5},
                "mutation_count": {"type": "integer", "default": 4},
                "error_count": {"type": "integer", "default": 1},
                "duration_min": {"type": "number", "default": 12.0},
                "dwell_ticks": {"type": "integer", "default": 2},
                "recurrence_count": {"type": "integer", "default": 1},
                "compaction_count": {"type": "integer", "default": 0},
                "prev_decision": {"type": "string", "enum": ["HOLD_OBSERVE", "INCUBATING", "FORGE_BOT"], "default": "HOLD_OBSERVE"},
                "is_subagent": {"type": "boolean", "default": False},
                "explicit_bot_request": {"type": "boolean", "default": False},
                "recent_spawns_in_hour": {"type": "integer", "default": 0},
                "in_cooldown": {"type": "boolean", "default": False},
                "use_live_bots": {"type": "boolean", "default": True},
                "cross_agent_runtimes": {"type": "array", "items": {"type": "string"}},
                "policy_overrides": {"type": "object"},
            },
        },
    },
    {
        "name": "autobot_evaluate_context",
        "description": "Evaluate a synthetic or live prompt/transcript trajectory across the 5-axis Governor to check whether forging a bot right now would over-bot, under-bot, or hit equilibrium.",
        "annotations": {
            "title": "Evaluate Context Trajectory",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "required": ["prompt"],
            "properties": {
                "prompt": {"type": "string"},
                "runtime": {"type": "string", "enum": ["agy", "hermes", "muse", "synthetic"], "default": "synthetic"},
                "context_fill_ratio": {"type": "number", "default": 0.35},
                "turn_count": {"type": "integer", "default": 4},
                "mutation_count": {"type": "integer", "default": 3},
                "error_count": {"type": "integer", "default": 0},
                "cross_agent_runtimes": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
    {
        "name": "autobot_forge_bot",
        "description": "Forge a new specialist bot or evolve an existing bot from a Blueprint and sync it directly to Zoth Bot OS (:8190/api/bots).",
        "annotations": {
            "title": "Forge or Evolve Specialist Bot",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "required": ["blueprint"],
            "properties": {
                "blueprint": {"type": "object"},
                "action": {"type": "string", "enum": ["FORGE_BOT", "EVOLVE_BOT"], "default": "FORGE_BOT"},
                "session_id": {"type": "string", "default": ""},
                "evolution_delta": {"type": "array", "items": {"type": "string"}},
                "sync_to_bot_os": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "autobot_feedback",
        "description": "Calibrate the Governor threshold using operator feedback ('dismiss_overbot', 'force_underbot', 'approve', 'unsnooze', 'reset_calibration').",
        "annotations": {
            "title": "Submit Governor Calibration Feedback",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "required": ["feedback_type"],
            "properties": {
                "feedback_type": {"type": "string", "enum": ["dismiss_overbot", "force_underbot", "approve", "snooze", "unsnooze", "reset_calibration"]},
                "entity": {"type": "string", "default": ""},
                "session_id": {"type": "string", "default": ""},
                "snooze_minutes": {"type": "integer", "default": 120, "minimum": 5, "maximum": 10080},
                "note": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "autobot_fleet_audit",
        "description": "Audit the unified bot fleet for duplicate pairs, dormant low-ROI bots, and overall Fleet Health Score (0-100).",
        "annotations": {
            "title": "Audit Bot Fleet Hygiene",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "autobot_calibration_prove",
        "description": "Execute the 9-scenario deterministic Over-Bot / Under-Bot / Muse / Handoff mathematical proof suite against the active Governor policy.",
        "annotations": {
            "title": "Run 9-Scenario Calibration Proofs",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "autobot_project_continuity",
        "description": "Query Chronicle Vault (:8161) via TTL-cached, graceful-fallback recall bridge for open continuity loops, breakage warnings, and related memories for a project or query.",
        "annotations": {
            "title": "Query Chronicle Vault Continuity",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "project": {"type": "string", "default": ""},
                "refresh": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "autobot_doctor",
        "description": "Run operational self-diagnostics across Python runtime, atomic data storage, AGY/Hermes/Muse streams, 9-scenario calibration proofs, Bot OS & Vault bridges, CLI wrapper parity, multi-runtime hooks, and RSS memory.",
        "annotations": {
            "title": "Run Operational Diagnostics",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "check_bridges": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "autobot_replay_trajectory",
        "description": "Chronologically replay a monitored session_id's context trajectory through the 5-axis Governor to find the exact tipping step & fill %, OR run a 5%..95% fill/threshold sensitivity sweep for a synthetic prompt.",
        "annotations": {
            "title": "Replay Session Trajectory or Sweep",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "session_id": {"type": "string", "default": "", "description": "Live monitored session_id to replay chronologically"},
                "prompt": {"type": "string", "default": "", "description": "Optional synthetic prompt for threshold sensitivity sweep when session_id is omitted"},
                "runtime": {"type": "string", "enum": ["agy", "hermes", "muse"], "default": "agy"},
                "turn_count": {"type": "integer", "default": 5},
                "mutation_count": {"type": "integer", "default": 4},
                "error_count": {"type": "integer", "default": 1},
            },
        },
    },
    {
        "name": "autobot_alerts",
        "description": "Return recent equilibrium state-transition alerts (PRE_COMPACTION_RESCUE crossings and FORGE_BOT/EVOLVE_BOT promotions).",
        "annotations": {
            "title": "Inspect Equilibrium Transition Alerts",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer", "minimum": 1, "maximum": 64, "default": 20},
                "severity": {"type": "string", "enum": ["", "critical", "high"], "default": ""},
            },
        },
    },
    {
        "name": "autobot_peer_fleet",
        "description": "Aggregate multi-host Tailscale/LAN Zoth AutoBot peers into one unified fleet view or probe a candidate peer URL.",
        "annotations": {
            "title": "Aggregate Sovereign Peer Fleet",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "probe_url": {"type": "string", "default": ""},
                "force_refresh": {"type": "boolean", "default": False},
            },
        },
    },
    {
        "name": "autobot_handoff_brief",
        "description": "Compile a secret-redacted, prompt-injection-sanitized Context Handoff Brief (JSON + ready-to-paste Markdown) for an active AGY, Hermes, or Meta Muse Code session.",
        "annotations": {
            "title": "Compile Sanitized Handoff Brief",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "required": ["session_id"],
            "properties": {
                "session_id": {"type": "string", "description": "Monitored session_id (e.g. agy:..., hermes:..., muse:...)"},
                "include_vault": {"type": "boolean", "default": True, "description": "Include open Chronicle Vault (:8161) continuity warnings when online"},
            },
        },
    },
    {
        "name": "autobot_route_bot",
        "description": "Auto-detect for AGY, Hermes, or Meta Muse Code whether to USE an existing specialist bot (returning ready-to-inject memories, guardrails & commands), EVOLVE it, FORGE a new bot, or proceed without one.",
        "annotations": {
            "title": "Auto-Route Task to Specialist Bot",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "prompt": {"type": "string", "default": "", "description": "Current user prompt or task summary"},
                "workspace_path": {"type": "string", "default": "", "description": "Active repository or project directory path"},
                "runtime": {"type": "string", "enum": ["agy", "hermes", "muse"], "default": "agy"},
                "turn_count": {"type": "integer", "default": 3},
                "mutation_count": {"type": "integer", "default": 2},
                "record_usage": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "autobot_bot_studio",
        "description": "Manage the Bot Fleet Studio: inspect a bot's touched git files, media artifacts & recent sessions ('detail'), view lifecycle activity ('activity') or Trash ('deleted'), empty Trash ('empty_trash'), list/inspect workspaces ('workspaces', 'inspect_workspace'), export/clone bots ('export', 'clone'), or create/update/delete/restore bots.",
        "annotations": {
            "title": "Manage Bot Fleet Studio",
            "readOnlyHint": False,
            "destructiveHint": True,
            "idempotentHint": False,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "required": ["mode"],
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": [
                        "list",
                        "detail",
                        "activity",
                        "deleted",
                        "workspaces",
                        "inspect_workspace",
                        "integrations",
                        "create",
                        "update",
                        "delete",
                        "restore",
                        "export",
                        "clone",
                        "empty_trash",
                    ],
                },
                "bot_id": {"type": "string", "default": ""},
                "workspace_path": {"type": "string", "default": "", "description": "Workspace directory for mode='inspect_workspace' or optional target workspace for mode='clone'"},
                "new_name": {"type": "string", "default": "", "description": "Optional name for cloned bot when mode='clone'"},
                "spec": {"type": "object", "description": "Bot creation or update fields when mode is create or update"},
                "reason": {"type": "string", "default": ""},
                "hard_delete": {"type": "boolean", "default": False},
                "limit": {"type": "integer", "default": 40},
            },
        },
    },
    {
        "name": "autobot_backfill_corpus",
        "description": "Scan historical AGY, multi-profile Hermes, and Meta Muse Code conversations to discover missing real project bots (dry_run preview or apply forge/evolve into Zoth Bot OS).",
        "annotations": {
            "title": "Backfill Historical Multi-Runtime Corpus",
            "readOnlyHint": False,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": {
                "apply": {"type": "boolean", "default": False},
                "max_age_days": {"type": "integer", "default": 90, "minimum": 0, "maximum": 365},
                "agy_limit": {"type": "integer", "default": 180, "minimum": 0, "maximum": 500},
                "hermes_limit": {"type": "integer", "default": 220, "minimum": 0, "maximum": 500},
                "muse_limit": {"type": "integer", "default": 100, "minimum": 0, "maximum": 300},
                "selected_slugs": {"type": "array", "items": {"type": "string"}},
            },
        },
    },
]


def _int_arg(args: dict[str, Any], key: str, default: int, lo: int = 0, hi: int = 100) -> int:
    val = args.get(key)
    if val is None or isinstance(val, bool):
        return default
    return max(lo, min(hi, int(val)))


def _scan_and_evaluate_live(
    *,
    agy_limit: int = 10,
    hermes_limit: int = 4,
    muse_limit: int = 5,
    runtime_filter: str = "all",
    existing_bots: list[dict[str, Any]],
    pol: governor.GovernorPolicy,
    state: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    st = state if isinstance(state, dict) else bridge.load_state()
    session_mem = dict(st.get("session_memory") or {})
    snoozed = dict(st.get("snoozed_entities") or {})
    recent_spawns = list(st.get("recent_spawn_timestamps") or [])
    forged_sessions = dict(st.get("forged_sessions") or {})

    snaps = context_monitor.scan_all_live_sessions(
        agy_limit=agy_limit,
        hermes_limit=hermes_limit,
        muse_limit=muse_limit,
    )
    all_slugs: set[str] = {
        synthesizer.strict_slugify(s.dominant_entity)
        for s in snaps
        if s.dominant_entity and not s.is_subagent
    }
    all_slugs.discard("")
    recurrence = Counter(
        governor.canonical_group_slug(s.dominant_entity, all_slugs)
        for s in snaps
        if s.dominant_entity and s.dominant_share >= pol.min_dominant_share and not s.is_subagent
    )
    entity_runtimes: dict[str, set[str]] = {}
    entity_active_times: dict[str, list[tuple[bool, float, str]]] = {}
    for s in snaps:
        if s.dominant_entity and s.dominant_share >= pol.min_dominant_share and not s.is_subagent:
            slug = governor.canonical_group_slug(s.dominant_entity, all_slugs)
            if slug and s.runtime and s.runtime != "synthetic":
                entity_active_times.setdefault(slug, []).append((s.is_active, s.last_activity_at, s.runtime))
    for slug, entries in entity_active_times.items():
        if not any(act for act, _, _ in entries):
            continue
        max_t = max((ts for _, ts, _ in entries), default=0.0)
        for _, ts, rt in entries:
            if max_t <= 0.0 or ts <= 0.0 or (max_t - ts) <= 7200.0:
                entity_runtimes.setdefault(slug, set()).add(rt)

    verdicts: list[dict[str, Any]] = []
    for s in snaps:
        slug = governor.canonical_group_slug(s.dominant_entity, all_slugs) if s.dominant_entity else ""
        verdict = governor.evaluate_session(
            s,
            existing_bots=existing_bots,
            policy=pol,
            session_memory=session_mem.get(s.session_id),
            recurrence_count=max(1, recurrence.get(slug, 1)) if slug else 1,
            cross_agent_runtimes=sorted(entity_runtimes.get(slug, set())) if slug else None,
            snoozed_entities=snoozed,
            recent_spawn_timestamps=recent_spawns,
        )
        verdict["already_forged"] = s.session_id in forged_sessions
        verdicts.append(verdict)
    handoffs = governor.compute_cross_agent_handoffs(verdicts, min_dominant_share=pol.min_dominant_share, policy=pol)
    runtime_counts = dict(Counter(v["runtime"] for v in verdicts))
    rt = (runtime_filter or "all").strip().lower()
    if rt and rt != "all":
        verdicts = [v for v in verdicts if v.get("runtime") == rt]
    return verdicts, handoffs, runtime_counts


def execute_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    state = bridge.load_state()
    pol = governor.GovernorPolicy.from_dict(state.get("policy"))

    if name == "autobot_scan_windows":
        unified = bridge.get_unified_bots()
        verdicts, handoffs, runtime_counts = _scan_and_evaluate_live(
            agy_limit=_int_arg(args, "agy_limit", 10, 0, 50),
            hermes_limit=_int_arg(args, "hermes_limit", 4, 0, 50),
            muse_limit=_int_arg(args, "muse_limit", 5, 0, 50),
            runtime_filter=str(args.get("runtime") or "all"),
            existing_bots=unified["bots"],
            pol=pol,
            state=state,
        )
        return {
            "ok": True,
            "count": len(verdicts),
            "runtime_counts": runtime_counts,
            "handoffs": handoffs,
            "monitor": context_monitor.get_monitor_metrics(),
            "sessions": verdicts,
        }

    if name == "autobot_handoffs":
        unified = bridge.get_unified_bots()
        _, handoffs, runtime_counts = _scan_and_evaluate_live(
            existing_bots=unified["bots"],
            pol=pol,
            state=state,
        )
        handoffs, vault_online = bridge.enrich_handoffs_with_vault(handoffs, force=False)
        return {
            "ok": True,
            "count": len(handoffs),
            "vault_online": vault_online,
            "runtime_counts": runtime_counts,
            "handoffs": handoffs,
        }

    if name == "autobot_timeline":
        import server as autobot_server

        eng = autobot_server.AutoBotEngine()
        return eng.build_timeline(
            force_refresh=True,
            runtime=str(args.get("runtime") or "all"),
            limit=_int_arg(args, "limit", 16, 1, 100),
            include_subagents=bool(args.get("include_subagents", False)),
            persist_state=False,
        )

    if name == "autobot_simulate_session":
        use_live = bool(args.get("use_live_bots", True))
        existing = bridge.get_unified_bots()["bots"] if use_live else []
        return governor.simulate_session_profile(
            args,
            existing_bots=existing,
            base_policy=pol,
        )

    if name == "autobot_evaluate_context":
        unified = bridge.get_unified_bots()
        snap = context_monitor.build_synthetic_snapshot(args)
        cross_rt = args.get("cross_agent_runtimes") if isinstance(args.get("cross_agent_runtimes"), list) else None
        verdict = governor.evaluate_session(
            snap,
            existing_bots=unified["bots"],
            policy=pol,
            session_memory={"decision": "INCUBATING", "dwell_ticks": pol.min_dwell_ticks, "dominant_entity": synthesizer.strict_slugify(snap.dominant_entity)} if snap.dominant_entity else {},
            cross_agent_runtimes=cross_rt,
        )
        return {"ok": True, "verdict": verdict}

    if name == "autobot_forge_bot":
        bp = args.get("blueprint")
        if not isinstance(bp, dict):
            raise ValueError("blueprint object is required")
        raw_delta = args.get("evolution_delta")
        evo_delta = [str(x) for x in raw_delta if str(x or "").strip()] if isinstance(raw_delta, list) else None
        return bridge.forge_or_evolve_bot(
            bp,
            action=str(args.get("action") or "FORGE_BOT"),
            session_id=str(args.get("session_id") or ""),
            evolution_delta=evo_delta,
            sync_to_bot_os=bool(args.get("sync_to_bot_os", pol.sync_to_bot_os)),
        )

    if name == "autobot_feedback":
        return bridge.record_operator_feedback(
            str(args.get("feedback_type") or ""),
            entity=str(args.get("entity") or ""),
            session_id=str(args.get("session_id") or ""),
            snooze_minutes=_int_arg(args, "snooze_minutes", 120, 5, 10080),
            note=str(args.get("note") or ""),
        )

    if name == "autobot_fleet_audit":
        unified = bridge.get_unified_bots()
        return lifecycle.audit_fleet_hygiene(unified["bots"])

    if name == "autobot_calibration_prove":
        return governor.run_calibration_suite(policy=pol)

    if name == "autobot_project_continuity":
        return bridge.fetch_vault_continuity(
            str(args.get("query") or args.get("q") or ""),
            project=str(args.get("project") or ""),
            force=bool(args.get("refresh", False)),
        )

    if name == "autobot_doctor":
        import server as autobot_server
        return diagnostics.run_doctor(
            version=autobot_server.VERSION,
            check_bridges=bool(args.get("check_bridges", True)),
        )

    if name == "autobot_replay_trajectory":
        sid = str(args.get("session_id") or "").strip()
        if sid:
            import server as autobot_server
            eng = autobot_server.AutoBotEngine()
            snap = eng.get_snapshot(sid, persist_state=False)
            if snap is None:
                return {"ok": False, "error": "session_not_found", "session_id": sid}
            return governor.replay_session_trajectory(snap, policy=pol, existing_bots=bridge.get_unified_bots()["bots"])
        return governor.sweep_threshold_sensitivity(args, existing_bots=[], base_policy=pol)

    if name == "autobot_alerts":
        import server as autobot_server
        lim = _int_arg(args, "limit", 20, 1, 64)
        sev = str(args.get("severity") or "").strip().lower()
        eng = autobot_server.AutoBotEngine()
        eng.scan_and_evaluate(allow_autonomous=False, persist_state=False)
        alerts = eng.get_alerts(limit=lim, severity=sev)
        return {"ok": True, "count": len(alerts), "severity_filter": sev or "all", "alerts": alerts, "delivery": notify.get_delivery_stats()}

    if name == "autobot_peer_fleet":
        probe_u = str(args.get("probe_url") or "").strip()
        if probe_u:
            norm_p = peers.normalize_peer_url(probe_u)
            node = peers.probe_peer(norm_p, use_cache=False)
            return {"ok": bool(node.get("online")), "node": node}
        import server as autobot_server
        eng = autobot_server.AutoBotEngine()
        ov = eng.build_overview(force_refresh=bool(args.get("force_refresh", False)), persist_state=False)
        return peers.aggregate_peer_fleet(ov, pol.peer_urls, force_refresh=bool(args.get("force_refresh", False)))

    if name == "autobot_handoff_brief":
        sid = str(args.get("session_id") or "").strip()
        if not sid:
            raise ValueError("session_id is required")
        import server as autobot_server
        eng = autobot_server.AutoBotEngine()
        verdict, snap = eng.get_session_and_snapshot(sid, persist_state=False)
        if not verdict:
            return {"ok": False, "error": "session_not_found", "session_id": sid}
        vc = None
        if bool(args.get("include_vault", True)):
            dom = str((verdict.get("focus") or {}).get("dominant_entity") or "").strip()
            slug = synthesizer.strict_slugify(dom) if dom else ""
            if dom:
                vc = bridge.fetch_vault_continuity(dom, project=slug, force=False)
        return synthesizer.build_handoff_brief(
            snap,
            verdict,
            vault_continuity=vc,
            rescue_threshold_pct=round(pol.pre_compaction_fill * 100.0, 1),
        )

    if name == "autobot_route_bot":
        existing = bridge.get_unified_bots()["bots"]
        routed = governor.route_prompt_to_bot(
            str(args.get("prompt") or ""),
            workspace_path=str(args.get("workspace_path") or ""),
            runtime=str(args.get("runtime") or "agy"),
            existing_bots=existing,
            policy=pol,
            turn_count=_int_arg(args, "turn_count", 3, 1, 50),
            mutation_count=_int_arg(args, "mutation_count", 2, 0, 50),
        )
        if (
            bool(args.get("record_usage", True))
            and routed.get("matched_bot")
            and routed.get("action") in {"USE_EXISTING_BOT", "EVOLVE_EXISTING_BOT"}
        ):
            mb = routed["matched_bot"]
            bridge.record_bot_route_event(
                str(mb.get("id") or ""),
                bot_name=str(mb.get("name") or ""),
                runtime=str(routed.get("runtime") or "agy"),
                prompt_preview=str(args.get("prompt") or ""),
                workspace_path=str(args.get("workspace_path") or ""),
                score=float(routed.get("confidence") or 0.0),
            )
        return routed

    if name == "autobot_bot_studio":
        mode = str(args.get("mode") or "list").strip().lower()
        bid = str(args.get("bot_id") or "").strip()
        if mode == "list":
            return bridge.get_unified_bots()
        if mode == "deleted":
            deleted = bridge.list_deleted_bots()
            return {"ok": True, "count": len(deleted), "bots": deleted}
        if mode == "activity":
            items = bridge.list_bot_activity(limit=_int_arg(args, "limit", 40, 1, 200), bot_id=bid)
            return {"ok": True, "count": len(items), "activity": items}
        if mode == "workspaces":
            return {"ok": True, "workspaces": bot_activity.list_available_workspaces()}
        if mode == "inspect_workspace":
            ws_path = str(args.get("workspace_path") or args.get("path") or "").strip()
            if not ws_path:
                raise ValueError("workspace_path is required for mode='inspect_workspace'")
            return bot_activity.inspect_workspace_for_builder(ws_path)
        if mode == "integrations":
            return runtime_integrator.get_integration_status()
        if mode == "export":
            if not bid:
                raise ValueError("bot_id is required for mode='export'")
            return bridge.export_bot_bundle(bid)
        if mode == "clone":
            if not bid:
                raise ValueError("bot_id is required for mode='clone'")
            return bridge.clone_bot(
                bid,
                new_name=str(args.get("new_name") or args.get("name") or ""),
                project_path=str(args.get("workspace_path") or args.get("project_path") or ""),
                sync_to_bot_os=pol.sync_to_bot_os,
            )
        if mode == "empty_trash":
            return bridge.empty_trash()
        if mode == "detail":
            if not bid:
                raise ValueError("bot_id is required for mode='detail'")
            slug = synthesizer.strict_slugify(bid)
            bots_all = bridge.get_unified_bots()["bots"]
            target = next((b for b in bots_all if b["id"] == slug), None) or next(
                (b for b in bridge.list_deleted_bots() if b.get("id") == slug), None
            )
            if not target:
                return {"ok": False, "error": "bot_not_found", "bot_id": slug}
            import server as autobot_server
            eng = autobot_server.AutoBotEngine()
            verdicts_now = eng.get_sessions(force_refresh=False, persist_state=False)
            return bot_activity.build_bot_dossier(
                target,
                all_verdicts=verdicts_now,
                bot_activity=bridge.list_bot_activity(limit=40, bot_id=slug),
                ledger=bridge.read_ledger(limit=40),
            )
        if mode == "create":
            spec = args.get("spec") if isinstance(args.get("spec"), dict) else {}
            return bridge.create_custom_bot(spec, sync_to_bot_os=pol.sync_to_bot_os, source_label="mcp_studio")
        if mode == "update":
            if not bid:
                raise ValueError("bot_id is required for mode='update'")
            spec = args.get("spec") if isinstance(args.get("spec"), dict) else {}
            return bridge.update_bot(bid, spec, sync_to_bot_os=pol.sync_to_bot_os)
        if mode == "delete":
            if not bid:
                raise ValueError("bot_id is required for mode='delete'")
            return bridge.delete_bot(
                bid,
                reason=str(args.get("reason") or ""),
                sync_to_bot_os=pol.sync_to_bot_os,
                hard_delete=bool(args.get("hard_delete", False)),
            )
        if mode == "restore":
            if not bid:
                raise ValueError("bot_id is required for mode='restore'")
            return bridge.restore_bot(bid, sync_to_bot_os=pol.sync_to_bot_os)
        raise ValueError(f"Unsupported autobot_bot_studio mode: {mode}")

    if name == "autobot_backfill_corpus":
        raw_slugs = args.get("selected_slugs")
        sel = [str(x) for x in raw_slugs] if isinstance(raw_slugs, list) else None
        return backfill.run_corpus_backfill(
            agy_limit=_int_arg(args, "agy_limit", 180, 0, 500),
            hermes_limit=_int_arg(args, "hermes_limit", 220, 0, 500),
            muse_limit=_int_arg(args, "muse_limit", 100, 0, 300),
            max_age_days=_int_arg(args, "max_age_days", 90, 0, 365),
            apply=bool(args.get("apply", False)),
            selected_slugs=sel,
            sync_to_bot_os=pol.sync_to_bot_os,
        )

    raise ValueError(f"Unknown tool: {name}")


def handle_rpc_request(req: dict[str, Any]) -> dict[str, Any] | None:
    method = str(req.get("method") or "")
    has_id = "id" in req
    req_id = req.get("id")
    params = req.get("params") if isinstance(req.get("params"), dict) else {}

    # JSON-RPC 2.0: notifications (no "id" or notifications/*) must NEVER receive a reply
    if not has_id or method.startswith("notifications/"):
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": SERVER_INFO,
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}}

    if method == "tools/call":
        tname = str(params.get("name") or "")
        targs = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            payload = execute_tool(tname, targs)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2, ensure_ascii=False)}],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps({"ok": False, "error": str(exc)})}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def main() -> None:
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except Exception as exc:
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32700, "message": f"Parse error: {exc}"},
                }
                sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                continue
            if not isinstance(req, dict):
                err_resp = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid Request: expected JSON object"},
                }
                sys.stdout.write(json.dumps(err_resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
                continue
            resp = handle_rpc_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()
    except BrokenPipeError:
        return


if __name__ == "__main__":
    main()
