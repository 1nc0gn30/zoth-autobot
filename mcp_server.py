#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.2.0 — Zero-Dependency Stdio MCP Server (JSON-RPC 2.0).

Exposes Zoth AutoBot's context-window equilibrium governor directly to Antigravity
(AGY), Hermes, Meta Muse Code, or any MCP-compatible AI runtime:
  - autobot_scan_windows       : Inspect live AGY/Hermes/Muse windows & verdicts
  - autobot_handoffs           : Detect active cross-agent (AGY/Hermes/Muse) handoffs
  - autobot_timeline           : Inspect rolling Compaction Horizon & Burn-Rate timeline
  - autobot_simulate_session   : Run What-If session profiles through the 5-axis Governor
  - autobot_evaluate_context   : Score an arbitrary context trajectory without spawning
  - autobot_forge_bot          : Forge or evolve a bot and sync to Zoth Bot OS (:8190)
  - autobot_feedback           : Submit over-bot/under-bot calibration feedback
  - autobot_fleet_audit        : Audit bot fleet for duplicates & dormant sprawl
  - autobot_calibration_prove  : Run the 9-scenario mathematical equilibrium proof suite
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

import bridge
import context_monitor
import governor
import lifecycle
import synthesizer

PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "zoth-autobot-mcp", "version": "2.3.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "autobot_scan_windows",
        "description": "Scan live AGY, Hermes, and Meta Muse Code agent context windows and return 5-axis equilibrium verdicts plus cross-agent handoffs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agy_limit": {"type": "integer", "default": 10},
                "hermes_limit": {"type": "integer", "default": 4},
                "muse_limit": {"type": "integer", "default": 5},
                "runtime": {"type": "string", "enum": ["all", "agy", "hermes", "muse"], "default": "all"},
            },
        },
    },
    {
        "name": "autobot_handoffs",
        "description": "Detect projects actively shared across multiple AI agent runtimes (AGY, Hermes, Meta Muse Code) that benefit from shared Project Bot memory sync.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "autobot_timeline",
        "description": "Compute rolling Compaction Horizon Timeline & Burn-Rate telemetry across AGY, Hermes, and Meta Muse Code sessions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "runtime": {"type": "string", "enum": ["all", "agy", "hermes", "muse"], "default": "all"},
                "limit": {"type": "integer", "default": 16},
            },
        },
    },
    {
        "name": "autobot_simulate_session",
        "description": "Simulate an arbitrary What-If session profile through the real 5-axis Schmitt-Trigger Governor with exact per-axis weighted contributions and step-by-step decision reasoning.",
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
                "dwell_ticks": {"type": "integer", "default": 2},
                "cross_agent_runtimes": {"type": "array", "items": {"type": "string"}},
                "policy_overrides": {"type": "object"},
            },
        },
    },
    {
        "name": "autobot_evaluate_context",
        "description": "Evaluate a synthetic or live prompt/transcript trajectory across the 5-axis Governor to check whether forging a bot right now would over-bot, under-bot, or hit equilibrium.",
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
        "inputSchema": {
            "type": "object",
            "required": ["blueprint"],
            "properties": {
                "blueprint": {"type": "object"},
                "action": {"type": "string", "enum": ["FORGE_BOT", "EVOLVE_BOT"], "default": "FORGE_BOT"},
                "session_id": {"type": "string", "default": ""},
                "sync_to_bot_os": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "autobot_feedback",
        "description": "Calibrate the Governor threshold using operator feedback ('dismiss_overbot', 'force_underbot', 'approve', 'unsnooze').",
        "inputSchema": {
            "type": "object",
            "required": ["feedback_type"],
            "properties": {
                "feedback_type": {"type": "string", "enum": ["dismiss_overbot", "force_underbot", "approve", "unsnooze", "reset_calibration"]},
                "entity": {"type": "string", "default": ""},
                "session_id": {"type": "string", "default": ""},
                "note": {"type": "string", "default": ""},
            },
        },
    },
    {
        "name": "autobot_fleet_audit",
        "description": "Audit the unified bot fleet for duplicate pairs, dormant low-ROI bots, and overall Fleet Health Score (0-100).",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "autobot_calibration_prove",
        "description": "Execute the 9-scenario deterministic Over-Bot / Under-Bot / Muse / Handoff mathematical proof suite against the active Governor policy.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "autobot_project_continuity",
        "description": "Query Chronicle Vault (:8161) via TTL-cached, graceful-fallback recall bridge for open continuity loops, breakage warnings, and related memories for a project or query.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "default": ""},
                "project": {"type": "string", "default": ""},
                "refresh": {"type": "boolean", "default": False},
            },
        },
    },
]


def _scan_and_evaluate_live(
    *,
    agy_limit: int = 10,
    hermes_limit: int = 4,
    muse_limit: int = 5,
    runtime_filter: str = "all",
    existing_bots: list[dict[str, Any]],
    pol: governor.GovernorPolicy,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    snaps = context_monitor.scan_all_live_sessions(
        agy_limit=agy_limit,
        hermes_limit=hermes_limit,
        muse_limit=muse_limit,
    )
    recurrence = Counter(
        synthesizer.slugify(s.dominant_entity)
        for s in snaps
        if s.dominant_entity and s.dominant_share >= 0.45 and not s.is_subagent
    )
    entity_runtimes: dict[str, set[str]] = {}
    for s in snaps:
        if s.dominant_entity and s.dominant_share >= 0.45 and not s.is_subagent:
            slug = synthesizer.slugify(s.dominant_entity)
            entity_runtimes.setdefault(slug, set()).add(s.runtime)

    verdicts: list[dict[str, Any]] = []
    for s in snaps:
        slug = synthesizer.slugify(s.dominant_entity) if s.dominant_entity else ""
        verdicts.append(
            governor.evaluate_session(
                s,
                existing_bots=existing_bots,
                policy=pol,
                recurrence_count=max(1, recurrence.get(slug, 1)) if slug else 1,
                cross_agent_runtimes=sorted(entity_runtimes.get(slug, set())) if slug else None,
            )
        )
    handoffs = governor.compute_cross_agent_handoffs(verdicts)
    runtime_counts = dict(Counter(v["runtime"] for v in verdicts))
    rt = (runtime_filter or "all").strip().lower()
    if rt and rt != "all":
        verdicts = [v for v in verdicts if v.get("runtime") == rt]
    return verdicts, handoffs, runtime_counts


def execute_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    state = bridge.load_state()
    pol = governor.GovernorPolicy.from_dict(state.get("policy"))
    unified = bridge.get_unified_bots()

    if name == "autobot_scan_windows":
        verdicts, handoffs, runtime_counts = _scan_and_evaluate_live(
            agy_limit=int(args.get("agy_limit") or 10),
            hermes_limit=int(args.get("hermes_limit") or 4),
            muse_limit=int(args.get("muse_limit") or 5),
            runtime_filter=str(args.get("runtime") or "all"),
            existing_bots=unified["bots"],
            pol=pol,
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
        _, handoffs, runtime_counts = _scan_and_evaluate_live(
            existing_bots=unified["bots"],
            pol=pol,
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
            limit=int(args.get("limit") or 16),
        )

    if name == "autobot_simulate_session":
        return governor.simulate_session_profile(
            args,
            existing_bots=unified["bots"] if bool(args.get("use_live_bots", True)) else [],
            base_policy=pol,
        )

    if name == "autobot_evaluate_context":
        snap = context_monitor.build_synthetic_snapshot(args)
        cross_rt = args.get("cross_agent_runtimes") if isinstance(args.get("cross_agent_runtimes"), list) else None
        verdict = governor.evaluate_session(
            snap,
            existing_bots=unified["bots"],
            policy=pol,
            session_memory={"decision": "INCUBATING", "dwell_ticks": pol.min_dwell_ticks, "dominant_entity": synthesizer.slugify(snap.dominant_entity)} if snap.dominant_entity else {},
            cross_agent_runtimes=cross_rt,
        )
        return {"ok": True, "verdict": verdict}

    if name == "autobot_forge_bot":
        bp = args.get("blueprint")
        if not isinstance(bp, dict):
            raise ValueError("blueprint object is required")
        return bridge.forge_or_evolve_bot(
            bp,
            action=str(args.get("action") or "FORGE_BOT"),
            session_id=str(args.get("session_id") or ""),
            sync_to_bot_os=bool(args.get("sync_to_bot_os", True)),
        )

    if name == "autobot_feedback":
        return bridge.record_operator_feedback(
            str(args.get("feedback_type") or ""),
            entity=str(args.get("entity") or ""),
            session_id=str(args.get("session_id") or ""),
            note=str(args.get("note") or ""),
        )

    if name == "autobot_fleet_audit":
        return lifecycle.audit_fleet_hygiene(unified["bots"])

    if name == "autobot_calibration_prove":
        return governor.run_calibration_suite(policy=pol)

    if name == "autobot_project_continuity":
        return bridge.fetch_vault_continuity(
            str(args.get("query") or args.get("q") or ""),
            project=str(args.get("project") or ""),
            force=bool(args.get("refresh", False)),
        )

    raise ValueError(f"Unknown tool: {name}")


def handle_rpc_request(req: dict[str, Any]) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = str(req.get("method") or "")
    params = req.get("params") if isinstance(req.get("params"), dict) else {}

    if method == "notifications/initialized":
        return None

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
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
            if not isinstance(req, dict):
                continue
        except Exception:
            continue
        resp = handle_rpc_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
