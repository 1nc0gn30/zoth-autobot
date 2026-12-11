#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.0.0 — Zero-Dependency Stdio MCP Server (JSON-RPC 2.0).

Exposes Zoth AutoBot's context-window equilibrium governor directly to Antigravity
(AGY), Hermes, or any MCP-compatible AI runtime:
  - autobot_scan_windows       : Inspect live AGY/Hermes windows & governor verdicts
  - autobot_evaluate_context   : Score an arbitrary context trajectory without spawning
  - autobot_forge_bot          : Forge or evolve a bot and sync to Zoth Bot OS (:8190)
  - autobot_feedback           : Submit over-bot/under-bot calibration feedback
  - autobot_fleet_audit        : Audit bot fleet for duplicates & dormant sprawl
  - autobot_calibration_prove  : Run the 7-scenario mathematical equilibrium proof suite
"""

from __future__ import annotations

import json
import sys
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
SERVER_INFO = {"name": "zoth-autobot-mcp", "version": "2.0.0"}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "autobot_scan_windows",
        "description": "Scan live AGY and Hermes agent context windows and return 5-axis equilibrium verdicts (HOLD_OBSERVE, INCUBATING, ROUTE_EXISTING, EVOLVE_BOT, FORGE_BOT).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "agy_limit": {"type": "integer", "default": 10},
                "hermes_limit": {"type": "integer", "default": 4},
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
                "context_fill_ratio": {"type": "number", "default": 0.35},
                "turn_count": {"type": "integer", "default": 4},
                "mutation_count": {"type": "integer", "default": 3},
                "error_count": {"type": "integer", "default": 0},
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
        "description": "Execute the 7-scenario deterministic Over-Bot / Under-Bot mathematical proof suite against the active Governor policy.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def execute_tool(name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    args = arguments if isinstance(arguments, dict) else {}
    state = bridge.load_state()
    pol = governor.GovernorPolicy.from_dict(state.get("policy"))
    unified = bridge.get_unified_bots()

    if name == "autobot_scan_windows":
        snaps = context_monitor.scan_all_live_sessions(
            agy_limit=int(args.get("agy_limit") or 10),
            hermes_limit=int(args.get("hermes_limit") or 4),
        )
        verdicts = [governor.evaluate_session(s, existing_bots=unified["bots"], policy=pol) for s in snaps]
        return {"ok": True, "count": len(verdicts), "monitor": context_monitor.get_monitor_metrics(), "sessions": verdicts}

    if name == "autobot_evaluate_context":
        snap = context_monitor.build_synthetic_snapshot(args)
        verdict = governor.evaluate_session(
            snap,
            existing_bots=unified["bots"],
            policy=pol,
            session_memory={"decision": "INCUBATING", "dwell_ticks": pol.min_dwell_ticks, "dominant_entity": synthesizer.slugify(snap.dominant_entity)} if snap.dominant_entity else {},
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
            note=str(args.get("note") or ""),
        )

    if name == "autobot_fleet_audit":
        return lifecycle.audit_fleet_hygiene(unified["bots"])

    if name == "autobot_calibration_prove":
        return governor.run_calibration_suite(policy=pol)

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
