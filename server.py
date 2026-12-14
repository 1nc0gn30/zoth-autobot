#!/usr/bin/env python3
"""
Zoth AutoBot v4.3.0 — Context-Window-Aware Autonomous Bot Governor Server (Port 8192).

Zero-dependency Python 3 stdlib ThreadingHTTPServer with:
  - Single-flight serialized background AGY, Hermes & Meta Muse Code context-window watcher
  - 5-Axis Equilibrium Governor + Schmitt-Trigger hysteresis + Adaptive Calibration
  - 1-Click Sanitized Context Handoff Briefs (/api/handoff-brief/<session_id>)
  - Hardened SSE event stream (/api/events) with subscriber cap, eviction sentinel & clean shutdown
  - Strict Origin allowlist + CSRF protection (Content-Type + Sec-Fetch-Site + Origin) + Pinned-IP SSRF defense
  - Local Zoth Studio iframe support via CSP frame-ancestors
  - Graceful SIGTERM/SIGINT shutdown & direct two-way sync to Zoth Bot OS (:8190) & Chronicle Vault (:8161)
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import re
import signal
import socket
import sys
import threading
import time
import urllib.parse
from collections import Counter, deque
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "4.3.0"
DEFAULT_PORT = 8192
MAX_JSON_BODY_BYTES = 2_000_000
MAX_SSE_SUBSCRIBERS = 64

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

PUBLIC_DIR = BASE_DIR / "public"
_TS_NET_HOST_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*\.ts\.net$")
_SAFE_HOST_HDR_RE = re.compile(r"^(?:[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\])(?::\d{1,5})?$")


def build_openapi_spec(host_url: str = "http://127.0.0.1:8192") -> dict[str, Any]:
    """Build a zero-dependency OpenAPI 3.1.0 specification covering all live Zoth AutoBot routes."""
    clean_server = str(host_url or "http://127.0.0.1:8192").strip().rstrip("/") or "http://127.0.0.1:8192"

    def _json_resp(desc: str, schema_ref: str | None = None) -> dict[str, Any]:
        schema: dict[str, Any] = {"$ref": f"#/components/schemas/{schema_ref}"} if schema_ref else {"type": "object"}
        return {"description": desc, "content": {"application/json": {"schema": schema}}}

    def _op(
        op_id: str,
        summary: str,
        tag: str,
        *,
        params: list[dict[str, Any]] | None = None,
        req_body: dict[str, Any] | None = None,
        responses: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        obj: dict[str, Any] = {
            "operationId": op_id,
            "summary": summary,
            "tags": [tag],
            "responses": responses or {"200": _json_resp("Successful JSON response", "OkResponse")},
        }
        if params:
            obj["parameters"] = params
        if req_body:
            obj["requestBody"] = req_body
        return obj

    def _qparam(name: str, desc: str, schema: dict[str, Any] | None = None, *, required: bool = False) -> dict[str, Any]:
        return {
            "name": name,
            "in": "query",
            "required": required,
            "description": desc,
            "schema": schema or {"type": "string"},
        }

    def _pparam(name: str, desc: str) -> dict[str, Any]:
        return {
            "name": name,
            "in": "path",
            "required": True,
            "description": desc,
            "schema": {"type": "string"},
        }

    def _json_body(desc: str, props: dict[str, Any], *, required: list[str] | None = None) -> dict[str, Any]:
        schema: dict[str, Any] = {"type": "object", "properties": props}
        if required:
            schema["required"] = required
        return {
            "required": True,
            "description": desc,
            "content": {"application/json": {"schema": schema}},
        }

    runtime_param = _qparam("runtime", "Filter by agent runtime", {"type": "string", "enum": ["all", "agy", "hermes", "muse"], "default": "all"})
    refresh_param = _qparam("refresh", "Bypass short scan cache when set to 1/true", {"type": "string", "enum": ["0", "1"]})
    session_id_param = _pparam("session_id", "Monitored session ID (e.g. agy:..., hermes:..., muse:...)")
    bot_id_param = _pparam("id", "Canonical bot slug ID")
    sim_body = _json_body(
        "Synthetic or live session profile for 5-axis Governor evaluation",
        {
            "prompt": {"type": "string"},
            "runtime": {"type": "string", "enum": ["agy", "hermes", "muse"]},
            "context_fill_ratio": {"type": "number"},
            "turn_count": {"type": "integer"},
            "mutation_count": {"type": "integer"},
            "error_count": {"type": "integer"},
            "dwell_ticks": {"type": "integer"},
            "recurrence_count": {"type": "integer"},
            "compaction_count": {"type": "integer"},
            "prev_decision": {"type": "string", "enum": ["HOLD_OBSERVE", "INCUBATING", "FORGE_BOT"]},
            "use_live_bots": {"type": "boolean"},
            "policy_overrides": {"type": "object"},
        },
        required=["prompt"],
    )

    paths: dict[str, Any] = {
        "/health": {
            "get": _op("getHealth", "Daemon liveness, mode, scan count & SSE subscriber telemetry", "Observability", responses={"200": _json_resp("Health status", "HealthResponse")}),
        },
        "/metrics": {
            "get": _op("getMetrics", "Prometheus / OpenMetrics 0.0.4 telemetry exposition", "Observability", responses={"200": {"description": "OpenMetrics plain-text exposition", "content": {"text/plain; version=0.0.4": {"schema": {"type": "string"}}}}}),
        },
        "/showcase": {
            "get": _op("getShowcase", "Standalone dual-theme product showcase page with 60fps showreel", "Media & Showcase", responses={"200": {"description": "HTML showcase document", "content": {"text/html": {"schema": {"type": "string"}}}}}),
        },
        "/media/{file}": {
            "get": _op("getMediaAsset", "Stream showcase media asset with RFC 9110 Accept-Ranges / 206 Partial Content support", "Media & Showcase", params=[_pparam("file", "Media filename under public/media/")], responses={"200": {"description": "Full media asset bytes"}, "206": {"description": "Partial byte range content"}, "404": _json_resp("Media asset not found", "ErrorResponse"), "416": {"description": "Invalid Range header"}}),
        },
        "/api/openapi.json": {
            "get": _op("getOpenApiSpec", "OpenAPI 3.1.0 machine-readable API specification", "Observability", responses={"200": _json_resp("OpenAPI 3.1.0 document")}),
        },
        "/api/overview": {
            "get": _op("getOverview", "Unified workstation snapshot across sessions, handoffs, fleet, hygiene & policy", "Sessions & Windows", params=[refresh_param]),
        },
        "/api/sessions": {
            "get": _op("listSessions", "List evaluated AGY, Hermes & Meta Muse Code context windows", "Sessions & Windows", params=[runtime_param, refresh_param], responses={"200": _json_resp("Evaluated session verdicts", "SessionListResponse")}),
        },
        "/api/windows": {
            "get": _op("listWindows", "Official alias for /api/sessions returning live agent context windows", "Sessions & Windows", params=[runtime_param, refresh_param], responses={"200": _json_resp("Evaluated session verdicts", "SessionListResponse")}),
        },
        "/api/sessions/{session_id}": {
            "get": _op("getSession", "Fetch a single evaluated session verdict by session_id", "Sessions & Windows", params=[session_id_param], responses={"200": _json_resp("Session verdict"), "404": _json_resp("Session not found", "ErrorResponse")}),
        },
        "/api/windows/{session_id}": {
            "get": _op("getWindow", "Official alias for /api/sessions/{session_id}", "Sessions & Windows", params=[session_id_param], responses={"200": _json_resp("Session verdict"), "404": _json_resp("Session not found", "ErrorResponse")}),
        },
        "/api/replay/{session_id}": {
            "get": _op("replaySession", "Chronologically replay a session's Schmitt-Trigger trajectory to find tipping step", "Sessions & Windows", params=[session_id_param], responses={"200": _json_resp("Trajectory replay"), "404": _json_resp("Session not found", "ErrorResponse")}),
        },
        "/api/timeline": {
            "get": _op("getTimeline", "Rolling Compaction Horizon Timeline & Burn-Rate sparkline telemetry", "Sessions & Windows", params=[runtime_param, refresh_param, _qparam("limit", "Maximum horizon rows (1-100)", {"type": "integer", "default": 24}), _qparam("include_subagents", "Include worker subagent windows", {"type": "string", "enum": ["0", "1"]})]),
        },
        "/api/handoffs": {
            "get": _op("listHandoffs", "Active cross-agent (AGY/Hermes/Muse) handoff clusters enriched with Chronicle Vault", "Continuity & Handoffs", params=[refresh_param]),
        },
        "/api/handoff-brief/{session_id}": {
            "get": _op("getHandoffBrief", "Compile a secret-redacted, prompt-injection-sanitized Context Handoff Brief", "Continuity & Handoffs", params=[session_id_param, _qparam("format", "Output format", {"type": "string", "enum": ["json", "md"], "default": "json"}), _qparam("vault", "Include Chronicle Vault warnings (1/0)", {"type": "string", "enum": ["0", "1"], "default": "1"})], responses={"200": _json_resp("Sanitized handoff brief JSON or Markdown"), "404": _json_resp("Session not found", "ErrorResponse")}),
        },
        "/api/continuity/project": {
            "get": _op("getProjectContinuity", "Query Chronicle Vault (:8161) continuity recall bridge for open loops & warnings", "Continuity & Handoffs", params=[_qparam("q", "Search query or topic"), _qparam("project", "Canonical project slug"), refresh_param]),
        },
        "/api/simulate/session": {
            "post": _op("simulateSession", "Run a What-If session profile through the 5-axis Schmitt-Trigger Governor", "Governor & Calibration", req_body=sim_body),
        },
        "/api/simulate/sweep": {
            "post": _op("simulateSweep", "Run a 5%..95% fill and threshold sensitivity sweep for a session profile", "Governor & Calibration", req_body=sim_body),
        },
        "/api/evaluate": {
            "post": _op("evaluateContext", "Score an arbitrary synthetic or live context trajectory without spawning", "Governor & Calibration", req_body=sim_body),
        },
        "/api/calibration": {
            "get": _op("getCalibrationProofs", "Execute the 9-scenario deterministic Over-Bot / Under-Bot mathematical proof suite", "Governor & Calibration"),
        },
        "/api/doctor": {
            "get": _op("runDoctor", "Execute 10 operational self-diagnostics across storage, runtimes, proofs, bridges, wrappers & hooks", "Observability", params=[_qparam("bridges", "Probe live :8190 and :8161 bridges (1/0)", {"type": "string", "enum": ["0", "1"], "default": "1"})], responses={"200": _json_resp("Doctor report", "DoctorResponse")}),
        },
        "/api/analytics": {
            "get": _op("getAnalytics", "Equilibrium block rate, operator precision, runtime split & archetype distribution", "Observability", params=[refresh_param]),
        },
        "/api/alerts": {
            "get": _op("listAlerts", "Inspect buffered equilibrium state-transition alerts", "Alerts & Peers", params=[_qparam("limit", "Max alerts (1-64)", {"type": "integer", "default": 30}), _qparam("severity", "Filter by severity", {"type": "string", "enum": ["", "critical", "high"]})]),
        },
        "/api/alerts/clear": {
            "post": _op("clearAlerts", "Clear buffered transition alerts", "Alerts & Peers"),
        },
        "/api/alerts/test-webhook": {
            "post": _op("testWebhook", "Send an HMAC-SHA256 signed test alert to a sovereign loopback/LAN/Tailscale webhook URL", "Alerts & Peers", req_body=_json_body("Optional webhook override", {"webhook_url": {"type": "string"}, "secret": {"type": "string"}})),
        },
        "/api/peers": {
            "get": _op("listPeers", "Aggregate multi-host Tailscale/LAN sovereign Zoth AutoBot peers", "Alerts & Peers", params=[refresh_param]),
        },
        "/api/peers/probe": {
            "post": _op("probePeer", "Probe a candidate loopback/LAN/Tailscale peer daemon URL", "Alerts & Peers", req_body=_json_body("Peer URL to probe", {"peer_url": {"type": "string"}}, required=["peer_url"])),
        },
        "/api/bots": {
            "get": _op("listBots", "List unified local & Zoth Bot OS (:8190) specialist bots", "Bot Fleet Studio"),
        },
        "/api/bots/create": {
            "post": _op("createBot", "Create a custom specialist bot and optionally sync to Zoth Bot OS", "Bot Fleet Studio", req_body=_json_body("Custom bot specification", {"name": {"type": "string"}, "project_path": {"type": "string"}, "archetype": {"type": "string"}, "tagline": {"type": "string"}, "system_prompt": {"type": "string"}, "sync_to_bot_os": {"type": "boolean"}}, required=["name"]), responses={"201": _json_resp("Created bot record")}),
        },
        "/api/bots/import": {
            "post": _op("importBot", "Import a portable zoth-autobot-bot/v1 JSON bundle", "Bot Fleet Studio", req_body=_json_body("Portable bot bundle payload", {"bundle": {"type": "object"}, "sync_to_bot_os": {"type": "boolean"}}), responses={"201": _json_resp("Imported bot record")}),
        },
        "/api/bots/deleted": {
            "get": _op("listDeletedBots", "List soft-deleted bots currently in Trash", "Bot Fleet Studio"),
        },
        "/api/bots/activity": {
            "get": _op("listBotActivity", "Query global bot lifecycle and auto-routing activity feed", "Bot Fleet Studio", params=[_qparam("limit", "Max events (1-400)", {"type": "integer", "default": 80}), _qparam("action", "Action filter (MADE|UPDATED|EVOLVED|ROUTED|DELETED|RESTORED|MERGED)"), _qparam("bot_id", "Filter by canonical bot ID")]),
        },
        "/api/bots/trash/empty": {
            "post": _op("emptyBotTrash", "Permanently purge all soft-deleted bots from Trash", "Bot Fleet Studio"),
        },
        "/api/bots/{id}/detail": {
            "get": _op("getBotDetail", "Inspect bot dossier: git commits, touched files, media artifacts, linked sessions & activity", "Bot Fleet Studio", params=[bot_id_param], responses={"200": _json_resp("Bot dossier"), "404": _json_resp("Bot not found", "ErrorResponse")}),
        },
        "/api/bots/{id}/export": {
            "get": _op("exportBot", "Export a single bot bundle as portable JSON or Markdown", "Bot Fleet Studio", params=[bot_id_param, _qparam("format", "Export format", {"type": "string", "enum": ["json", "md"], "default": "json"})], responses={"200": _json_resp("Portable bot bundle"), "404": _json_resp("Bot not found", "ErrorResponse")}),
        },
        "/api/bots/{id}/media": {
            "get": _op("getBotMedia", "Serve a confined workspace media artifact for a bot (SVG sandboxed, symlinks denied)", "Bot Fleet Studio", params=[bot_id_param, _qparam("file", "Workspace-relative file path", required=True)], responses={"200": {"description": "Confined artifact binary"}, "404": _json_resp("Bot or media not found", "ErrorResponse")}),
        },
        "/api/bots/{id}/update": {
            "post": _op("updateBot", "Update an existing specialist bot's fields and sync to Zoth Bot OS", "Bot Fleet Studio", params=[bot_id_param], req_body=_json_body("Fields to update", {"name": {"type": "string"}, "tagline": {"type": "string"}, "system_prompt": {"type": "string"}, "pinned_memories": {"type": "array", "items": {"type": "string"}}, "sync_to_bot_os": {"type": "boolean"}}), responses={"200": _json_resp("Updated bot record"), "404": _json_resp("Bot not found", "ErrorResponse")}),
        },
        "/api/bots/{id}/delete": {
            "post": _op("deleteBot", "Soft-delete a bot to Trash (or permanently delete with hard_delete=true)", "Bot Fleet Studio", params=[bot_id_param], req_body=_json_body("Deletion parameters", {"reason": {"type": "string"}, "hard_delete": {"type": "boolean"}, "sync_to_bot_os": {"type": "boolean"}}), responses={"200": _json_resp("Deletion result"), "404": _json_resp("Bot not found", "ErrorResponse")}),
        },
        "/api/bots/{id}/restore": {
            "post": _op("restoreBot", "Restore a soft-deleted bot from Trash and re-sync to Zoth Bot OS", "Bot Fleet Studio", params=[bot_id_param], req_body=_json_body("Restore options", {"sync_to_bot_os": {"type": "boolean"}}), responses={"200": _json_resp("Restored bot record"), "404": _json_resp("Deleted bot not found", "ErrorResponse")}),
        },
        "/api/bots/{id}/clone": {
            "post": _op("cloneBot", "Clone an existing specialist bot into a new slug with optional workspace override", "Bot Fleet Studio", params=[bot_id_param], req_body=_json_body("Clone options", {"name": {"type": "string"}, "project_path": {"type": "string"}, "sync_to_bot_os": {"type": "boolean"}}), responses={"201": _json_resp("Cloned bot record"), "404": _json_resp("Bot not found", "ErrorResponse")}),
        },
        "/api/workspaces": {
            "get": _op("listWorkspaces", "Discover local git/project workspaces under allowed roots for Custom Bot Builder", "Integrations & Routing", params=[_qparam("limit", "Max workspaces (1-200)", {"type": "integer", "default": 80})]),
        },
        "/api/workspaces/inspect": {
            "get": _op("inspectWorkspace", "Auto-harvest archetype, manifests, branch, verified commands & memories for a local workspace", "Integrations & Routing", params=[_qparam("path", "Confined local workspace directory path", required=True)], responses={"200": _json_resp("Harvested workspace blueprint"), "400": _json_resp("Invalid path", "ErrorResponse"), "403": _json_resp("Path outside allowed roots", "ErrorResponse")}),
        },
        "/api/integrations": {
            "get": _op("getIntegrations", "Inspect native MCP server & rule/skill hook status across AGY, Hermes & Meta Muse Code", "Integrations & Routing"),
        },
        "/api/integrations/install": {
            "post": _op("installIntegrations", "Non-destructively wire AutoBot MCP + rules/skills into AGY, Hermes & Meta Muse Code", "Integrations & Routing", req_body=_json_body("Install parameters", {"runtimes": {"type": "array", "items": {"type": "string"}}, "dry_run": {"type": "boolean"}})),
        },
        "/api/route": {
            "post": _op("routePromptToBot", "Auto-detect whether to USE_EXISTING_BOT, EVOLVE_EXISTING_BOT, FORGE_NEW_BOT, or NO_BOT_NEEDED", "Integrations & Routing", req_body=_json_body("Routing task context", {"prompt": {"type": "string"}, "workspace_path": {"type": "string"}, "runtime": {"type": "string", "enum": ["agy", "hermes", "muse"]}, "turn_count": {"type": "integer"}, "mutation_count": {"type": "integer"}, "record_usage": {"type": "boolean"}})),
        },
        "/api/backfill": {
            "post": _op("runCorpusBackfill", "Scan historical AGY, multi-profile Hermes & Muse sessions to discover or forge missing project bots", "Integrations & Routing", req_body=_json_body("Backfill scan parameters", {"apply": {"type": "boolean"}, "max_age_days": {"type": "integer"}, "agy_limit": {"type": "integer"}, "hermes_limit": {"type": "integer"}, "muse_limit": {"type": "integer"}, "selected_slugs": {"type": "array", "items": {"type": "string"}}})),
        },
        "/api/fleet/audit": {
            "get": _op("auditFleet", "Audit bot fleet for duplicate clusters, dormant bots & Fleet Health Score (0-100)", "Bot Fleet Studio"),
        },
        "/api/fleet/merge": {
            "post": _op("mergeDuplicateBots", "Consolidate a duplicate bot into a canonical bot with zero-loss memory migration", "Bot Fleet Studio", req_body=_json_body("Merge bot IDs", {"keep_id": {"type": "string"}, "absorb_id": {"type": "string"}, "sync_to_bot_os": {"type": "boolean"}}, required=["keep_id", "absorb_id"])),
        },
        "/api/export/blueprint/{session_id}": {
            "get": _op("exportBlueprint", "Export synthesized specialist bot blueprint for a session (Markdown or JSON)", "Bot Fleet Studio", params=[session_id_param, _qparam("format", "Export format", {"type": "string", "enum": ["md", "json"], "default": "md"})], responses={"200": _json_resp("Blueprint Markdown or JSON"), "404": _json_resp("Blueprint not found", "ErrorResponse")}),
        },
        "/api/state/export": {
            "get": _op("exportState", "Export portable governor state snapshot (policy, calibration, snoozes, local bots & ledger)", "State & Policy", params=[_qparam("ledger", "Include audit ledger tail (1/0)", {"type": "string", "enum": ["0", "1"], "default": "1"})]),
        },
        "/api/state/import": {
            "post": _op("importState", "Validate and atomically restore a portable governor state backup bundle", "State & Policy", req_body=_json_body("Backup bundle wrapper", {"bundle": {"type": "object"}, "merge_bots": {"type": "boolean"}})),
        },
        "/api/forge": {
            "post": _op("forgeOrEvolveBot", "Forge a new specialist bot or evolve an existing bot from a session_id or blueprint", "Governor & Calibration", req_body=_json_body("Forge/evolve specification", {"session_id": {"type": "string"}, "blueprint": {"type": "object"}, "action": {"type": "string", "enum": ["FORGE_BOT", "EVOLVE_BOT"]}, "evolution_delta": {"type": "array", "items": {"type": "string"}}, "sync_to_bot_os": {"type": "boolean"}}), responses={"200": _json_resp("Evolved bot"), "201": _json_resp("Forged bot"), "400": _json_resp("Missing blueprint", "ErrorResponse")}),
        },
        "/api/feedback": {
            "post": _op("submitFeedback", "Calibrate Governor threshold or snooze/unsnooze an entity via operator feedback", "Governor & Calibration", req_body=_json_body("Calibration feedback", {"feedback_type": {"type": "string", "enum": ["dismiss_overbot", "force_underbot", "approve", "snooze", "unsnooze", "reset_calibration"]}, "entity": {"type": "string"}, "session_id": {"type": "string"}, "snooze_minutes": {"type": "integer"}, "note": {"type": "string"}}, required=["feedback_type"])),
        },
        "/api/policy": {
            "get": _op("getPolicy", "Read active Governor policy, adaptive calibration stats & snoozed entities", "State & Policy"),
            "post": _op("updatePolicy", "Atomically update Governor policy parameters (mode, thresholds, webhook, peer URLs)", "State & Policy", req_body=_json_body("Partial policy update", {"mode": {"type": "string", "enum": ["observe", "copilot", "autonomous"]}, "spawn_threshold": {"type": "number"}, "pre_compaction_fill": {"type": "number"}, "sync_to_bot_os": {"type": "boolean"}, "webhook_url": {"type": "string"}, "peer_urls": {"type": "array", "items": {"type": "string"}}})),
        },
        "/api/ledger": {
            "get": _op("listLedger", "Tail the decision, forge, feedback, policy & merge JSONL audit ledger", "State & Policy", params=[_qparam("limit", "Max ledger entries (1-200)", {"type": "integer", "default": 40}), _qparam("type", "Optional event type substring filter")]),
        },
        "/api/scan": {
            "post": _op("triggerScan", "Trigger an immediate serialized multi-runtime scan and evaluation pass", "Sessions & Windows", req_body=_json_body("Scan trigger options", {"allow_autonomous": {"type": "boolean"}})),
        },
        "/api/events": {
            "get": _op("streamEvents", "Server-Sent Events (SSE) live stream broadcasting scan summaries and transition alerts", "Observability", responses={"200": {"description": "SSE event stream (events: ready, scan, alert)", "content": {"text/event-stream": {"schema": {"type": "string"}}}}, "503": _json_resp("SSE subscriber cap reached", "ErrorResponse")}),
        },
    }

    return {
        "openapi": "3.1.0",
        "jsonSchemaDialect": "https://spec.openapis.org/oas/3.1/dialect/base",
        "info": {
            "title": "Zoth AutoBot API",
            "version": VERSION,
            "summary": "Context-Window-Aware Autonomous Bot Governor for Antigravity (AGY), Hermes Agent & Meta Muse Code",
            "description": (
                "Zero-dependency local sovereign REST, SSE, and observability API for the 5-Axis Equilibrium Governor, "
                "Cross-Agent Context Handoff Briefs, Multi-Runtime Auto-Router, Full-History Corpus Backfill, "
                "and Bot Fleet Studio."
            ),
            "contact": {
                "name": "Neal Frazier Tech (@1nc0gn30)",
                "url": "https://github.com/1nc0gn30/zoth-autobot",
            },
            "license": {
                "name": "MIT",
                "url": "https://opensource.org/licenses/MIT",
            },
        },
        "servers": [
            {"url": clean_server, "description": "Local Zoth AutoBot Governor Daemon"},
        ],
        "tags": [
            {"name": "Sessions & Windows", "description": "Live AGY, Hermes & Meta Muse Code context-window telemetry and replay"},
            {"name": "Governor & Calibration", "description": "5-axis Schmitt-Trigger simulation, proofs, forging & operator calibration"},
            {"name": "Bot Fleet Studio", "description": "Bot CRUD, dossiers, media previews, Trash/Restore, export/import/clone & hygiene"},
            {"name": "Integrations & Routing", "description": "Task-to-bot auto-routing, native 3-runtime MCP/skill hooks & corpus backfill"},
            {"name": "Continuity & Handoffs", "description": "Cross-agent handoff detection, Chronicle Vault recall & sanitized Handoff Briefs"},
            {"name": "Alerts & Peers", "description": "Transition alerts, signed sovereign webhooks & Tailscale/LAN peer aggregation"},
            {"name": "State & Policy", "description": "Atomic governor policy, JSONL ledger & portable state backup/restore"},
            {"name": "Observability", "description": "Health, Prometheus OpenMetrics, OpenAPI 3.1 spec, doctor & SSE events"},
            {"name": "Media & Showcase", "description": "Standalone /showcase page and RFC 9110 Range-streamed showreel media"},
        ],
        "paths": paths,
        "components": {
            "schemas": {
                "OkResponse": {
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                    "required": ["ok"],
                },
                "ErrorResponse": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean", "const": False},
                        "error": {"type": "string"},
                        "message": {"type": "string"},
                    },
                    "required": ["ok", "error"],
                },
                "HealthResponse": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean"},
                        "status": {"type": "string"},
                        "service": {"type": "string"},
                        "version": {"type": "string"},
                        "mode": {"type": "string"},
                        "spawn_threshold": {"type": "number"},
                        "scan_count": {"type": "integer"},
                        "sse_subscribers": {"type": "integer"},
                    },
                    "required": ["ok", "service", "version"],
                },
                "SessionListResponse": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean"},
                        "count": {"type": "integer"},
                        "runtime_filter": {"type": "string"},
                        "runtime_counts": {"type": "object"},
                        "sessions": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["ok", "count", "sessions"],
                },
                "DoctorResponse": {
                    "type": "object",
                    "properties": {
                        "ok": {"type": "boolean"},
                        "service": {"type": "string"},
                        "version": {"type": "string"},
                        "status": {"type": "string", "enum": ["HEALTHY", "DEGRADED", "FAIL"]},
                        "passed": {"type": "integer"},
                        "warnings": {"type": "integer"},
                        "failed": {"type": "integer"},
                        "total": {"type": "integer"},
                        "checks": {"type": "array", "items": {"type": "object"}},
                    },
                    "required": ["ok", "status", "total", "checks"],
                },
            },
        },
    }


class _BadRequestError(Exception):
    pass


class _PayloadTooLargeError(Exception):
    pass


def is_allowed_origin(origin: str) -> bool:
    """Strictly validate CORS/CSRF Origin headers (loopback or HTTPS *.ts.net)."""
    if not origin or "\r" in origin or "\n" in origin:
        return False
    try:
        parsed = urllib.parse.urlparse(origin)
    except Exception:
        return False
    if parsed.path not in ("", "/") or parsed.params or parsed.query or parsed.fragment:
        return False
    if parsed.username is not None or parsed.password is not None:
        return False
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    if host in {"127.0.0.1", "localhost"} and scheme in {"http", "https"}:
        return True
    if scheme == "https" and _TS_NET_HOST_RE.fullmatch(host):
        return True
    return False


def render_blueprint_markdown(bp: dict[str, Any]) -> str:
    """Render a blueprint cleanly as Markdown with escaped code fences."""
    safe_prompt = str(bp.get("system_prompt") or "").replace("```", "'''")
    safe_mems = [str(m).replace("```", "'''") for m in (bp.get("pinned_memories") or [])]
    safe_cmds = [str(c).replace("`", "") for c in (bp.get("verified_commands") or [])]
    md_lines = [
        f"# {bp.get('name') or 'Bot'} (`{bp.get('memory_tag') or ''}`)",
        "",
        f"- **Archetype:** {bp.get('role_title') or bp.get('archetype_label') or 'Specialist'} ({round((bp.get('archetype_confidence') or 0.7) * 100)}%)",
        f"- **Default Engine / Model:** `{bp.get('default_engine') or 'agy'}` / `{bp.get('default_model') or ''}`",
        f"- **Workspace:** `{bp.get('project_path') or 'n/a'}`",
        f"- **Domain:** `{bp.get('domain') or 'n/a'}`",
        "",
        "## System Prompt",
        "```text",
        safe_prompt,
        "```",
        "",
        "## Distilled Pinned Memories",
        *[f"- {m}" for m in safe_mems],
        "",
        "## Verified Command Gates",
        *[f"- `{c}`" for c in safe_cmds],
    ]
    return "\n".join(md_lines) + "\n"


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout)):
            return
        super().handle_error(request, client_address)


class AutoBotEngine:
    """Thread-safe coordinator holding live evaluated sessions, SSE subscribers & background watcher."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._scan_lock = threading.Lock()
        self._last_scan_ts: float = 0.0
        self._scan_count: int = 0
        self._watcher_error_count: int = 0
        self._last_watcher_error: str = ""
        self._verdicts: list[dict[str, Any]] = []
        self._verdicts_by_id: dict[str, dict[str, Any]] = {}
        self._snapshots_by_id: dict[str, context_monitor.SessionSnapshot] = {}
        self._timeline_history: deque[dict[str, Any]] = deque(maxlen=120)
        self._alerts: deque[dict[str, Any]] = deque(maxlen=64)
        self._alert_seq: int = 0
        self._last_alert_state: dict[str, tuple[str, bool]] = {}
        self._last_dispatched_state: dict[str, tuple[str, bool]] = {}
        self._subscribers: list[queue.Queue[str | None]] = []
        self._stop_event = threading.Event()
        self._watcher_thread: threading.Thread | None = None

    def get_health_telemetry(self) -> dict[str, Any]:
        with self._lock:
            return {
                "scan_count": self._scan_count,
                "last_scan_ts": round(self._last_scan_ts, 2),
                "sse_subscribers": len(self._subscribers),
                "watcher_error_count": self._watcher_error_count,
                "last_watcher_error": self._last_watcher_error,
            }

    def start_watcher(self, interval_sec: float = 6.0) -> None:
        if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
            return
        if self._watcher_thread and self._watcher_thread.is_alive():
            return
        safe_interval = max(1.0, float(interval_sec or 6.0))
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.scan_and_evaluate(allow_autonomous=True, persist_state=True)
                except Exception as exc:
                    err_txt = f"{type(exc).__name__}: {exc}"
                    with self._lock:
                        self._watcher_error_count += 1
                        self._last_watcher_error = err_txt[:240]
                    if os.environ.get("ZOTH_AUTOBOT_QUIET") != "1":
                        sys.stderr.write(f"[watcher error] {err_txt}\n")
                self._stop_event.wait(safe_interval)

        self._watcher_thread = threading.Thread(target=_loop, name="zoth-autobot-watcher", daemon=True)
        self._watcher_thread.start()

    def stop_watcher(self) -> None:
        self._stop_event.set()
        # Wake and cleanly close all active SSE streams
        with self._lock:
            for q in list(self._subscribers):
                try:
                    q.put_nowait(None)
                except queue.Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(None)
                    except Exception:
                        pass

    def subscribe(self) -> queue.Queue[str | None] | None:
        q: queue.Queue[str | None] = queue.Queue(maxsize=32)
        with self._lock:
            if len(self._subscribers) >= MAX_SSE_SUBSCRIBERS:
                return None
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str | None]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, event_name: str, payload: dict[str, Any]) -> None:
        msg = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self._lock:
            dead: list[queue.Queue[str | None]] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)
                # Push close sentinel so slow client exits cleanly instead of zombifying
                try:
                    q.get_nowait()
                    q.put_nowait(None)
                except Exception:
                    pass

    def scan_and_evaluate(
        self,
        *,
        allow_autonomous: bool = False,
        agy_limit: int = 12,
        hermes_limit: int = 5,
        muse_limit: int = 5,
        force_bot_sync: bool = False,
        persist_state: bool = True,
    ) -> list[dict[str, Any]]:
        """
        Scan live AGY, Hermes & Meta Muse Code sessions, detect cross-agent handoffs,
        apply hysteresis & optionally auto-forge. Serialized via _scan_lock and commits
        ONLY scan-owned keys atomically (zero TOCTOU self-clobbering).
        """
        with self._scan_lock:
            state = bridge.load_state()
            policy = governor.GovernorPolicy.from_dict(state.get("policy"))
            unified = bridge.get_unified_bots(force_refresh=force_bot_sync)
            existing_bots = list(unified["bots"])

            if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
                snapshots = [
                    context_monitor.build_synthetic_snapshot(spec["payload"])
                    for spec in governor.CALIBRATION_SCENARIOS.values()
                ]
            else:
                snapshots = context_monitor.scan_all_live_sessions(
                    agy_limit=agy_limit,
                    hermes_limit=hermes_limit,
                    muse_limit=muse_limit,
                )

            # Cross-session recurrence & active multi-runtime handoff sets (aligned with governor.canonical_group_slug)
            all_slugs: set[str] = {
                synthesizer.strict_slugify(s.dominant_entity)
                for s in snapshots
                if s.dominant_entity and not s.is_subagent
            }
            all_slugs.discard("")
            recurrence = Counter(
                governor.canonical_group_slug(s.dominant_entity, all_slugs)
                for s in snapshots
                if s.dominant_entity and s.dominant_share >= policy.min_dominant_share and not s.is_subagent
            )
            entity_runtimes: dict[str, set[str]] = {}
            entity_active_times: dict[str, list[tuple[bool, float, str]]] = {}
            for s in snapshots:
                if s.dominant_entity and s.dominant_share >= policy.min_dominant_share and not s.is_subagent:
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

            now_ts = time.time()
            orig_session_mem = dict(state.get("session_memory") or {})
            session_mem_updates: dict[str, dict[str, Any]] = {}
            snoozed = dict(state.get("snoozed_entities") or {})
            recent_spawns = list(state.get("recent_spawn_timestamps") or [])
            forged_sessions = dict(state.get("forged_sessions") or {})
            forged_updates: dict[str, dict[str, Any]] = {}

            verdicts: list[dict[str, Any]] = []
            autonomous_events: list[dict[str, Any]] = []

            for snap in snapshots:
                dom_slug = governor.canonical_group_slug(snap.dominant_entity, all_slugs) if snap.dominant_entity else ""
                rec_count = max(1, recurrence.get(dom_slug, 1)) if dom_slug else 1
                cross_rts = sorted(entity_runtimes.get(dom_slug, set())) if dom_slug else None
                verdict = governor.evaluate_session(
                    snap,
                    existing_bots=existing_bots,
                    policy=policy,
                    session_memory=orig_session_mem.get(snap.session_id),
                    recurrence_count=rec_count,
                    cross_agent_runtimes=cross_rts,
                    snoozed_entities=snoozed,
                    recent_spawn_timestamps=recent_spawns,
                    now=now_ts,
                )

                # Only store updated_at inside next_rec when material fields changed (prevents disk churn)
                prev_rec = orig_session_mem.get(snap.session_id) if isinstance(orig_session_mem.get(snap.session_id), dict) else None
                material_change = (
                    prev_rec is None
                    or prev_rec.get("decision") != verdict["decision"]
                    or prev_rec.get("dwell_ticks") != verdict["dwell_ticks"]
                    or prev_rec.get("dominant_entity") != dom_slug
                    or abs(float(prev_rec.get("composite_score") or 0.0) - float(verdict["composite_score"])) >= 0.01
                )
                if material_change:
                    session_mem_updates[snap.session_id] = {
                        "decision": verdict["decision"],
                        "dwell_ticks": verdict["dwell_ticks"],
                        "dominant_entity": dom_slug,
                        "composite_score": verdict["composite_score"],
                        "updated_at": round(now_ts, 1),
                    }

                already_forged = snap.session_id in forged_sessions
                verdict["already_forged"] = already_forged

                # Autonomous mode execution (never double-forges the same session)
                if persist_state and allow_autonomous and policy.mode == "autonomous" and not already_forged and verdict.get("blueprint"):
                    if verdict["decision"] == "FORGE_BOT":
                        res = bridge.forge_or_evolve_bot(
                            verdict["blueprint"],
                            action="FORGE_BOT",
                            session_id=snap.session_id,
                            sync_to_bot_os=policy.sync_to_bot_os,
                        )
                        f_info = {"bot_id": res["bot"]["id"], "at": res["ledger_event"]["created_at"]}
                        forged_sessions[snap.session_id] = f_info
                        forged_updates[snap.session_id] = f_info
                        recent_spawns.append(now_ts)
                        existing_bots.append(res["bot"])
                        verdict["already_forged"] = True
                        autonomous_events.append(res["ledger_event"])
                    elif (
                        verdict["decision"] == "EVOLVE_BOT"
                        and (verdict.get("pre_compaction_rescue") or (verdict.get("handoff") or {}).get("cross_agent"))
                        and verdict.get("evolution_delta")
                    ):
                        res = bridge.forge_or_evolve_bot(
                            verdict["blueprint"],
                            action="EVOLVE_BOT",
                            session_id=snap.session_id,
                            evolution_delta=verdict["evolution_delta"],
                            sync_to_bot_os=policy.sync_to_bot_os,
                        )
                        f_info = {"bot_id": res["bot"]["id"], "at": res["ledger_event"]["created_at"]}
                        forged_sessions[snap.session_id] = f_info
                        forged_updates[snap.session_id] = f_info
                        verdict["already_forged"] = True
                        autonomous_events.append(res["ledger_event"])

                verdicts.append(verdict)

            if persist_state and (session_mem_updates or forged_updates or len(orig_session_mem) > 80):
                keep_ids = {v["session_id"] for v in verdicts}
                if len(orig_session_mem) > 60:
                    ranked_prev = sorted(
                        orig_session_mem.keys(),
                        key=lambda k: float((orig_session_mem[k] or {}).get("updated_at", 0)),
                        reverse=True,
                    )[:60]
                    keep_ids |= set(ranked_prev)
                bridge.commit_scan_memory(
                    session_mem_updates,
                    pruned_keep_ids=keep_ids if len(orig_session_mem) + len(session_mem_updates) > 80 else None,
                    forged_session_updates=forged_updates or None,
                )

            new_alerts: list[dict[str, Any]] = []
            iso_now = datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
            with self._lock:
                self._verdicts = verdicts
                self._verdicts_by_id = {v["session_id"]: v for v in verdicts}
                self._snapshots_by_id = {s.session_id: s for s in snapshots}
                self._last_scan_ts = now_ts
                self._scan_count += 1
                scan_count_now = self._scan_count
                self._record_timeline_sample_locked(verdicts, now_ts, policy.pre_compaction_fill)

                # Record alerts into ring buffer on every scan, but track SSE/webhook dispatch separately
                # so read-only scans (persist_state=False) never swallow outbound webhooks/SSE alerts
                dispatch_alerts: list[dict[str, Any]] = []
                for v in verdicts:
                    sid = v["session_id"]
                    dec = str(v.get("decision") or "HOLD_OBSERVE")
                    rescue = bool(v.get("pre_compaction_rescue"))
                    prev_state = self._last_alert_state.get(sid)
                    self._last_alert_state[sid] = (dec, rescue)
                    prev_disp = self._last_dispatched_state.get(sid)
                    if persist_state:
                        self._last_dispatched_state[sid] = (dec, rescue)
                    if v.get("is_subagent"):
                        continue
                    ent = (v.get("focus") or {}).get("dominant_entity") or "general"
                    fill_p = float((v.get("context_window") or {}).get("fill_pct") or 0.0)
                    score_v = float(v.get("composite_score") or 0.0)

                    def _make_alert(kind: str, sev: str, msg: str) -> dict[str, Any]:
                        self._alert_seq += 1
                        return {
                            "id": f"al_{int(now_ts * 1000)}_{self._alert_seq}",
                            "ts": round(now_ts, 2),
                            "created_at": iso_now,
                            "kind": kind,
                            "severity": sev,
                            "session_id": sid,
                            "runtime": v.get("runtime"),
                            "entity": ent,
                            "decision": dec,
                            "fill_pct": round(fill_p, 1),
                            "score": round(score_v, 3),
                            "message": msg,
                        }

                    prev_dec = prev_state[0] if prev_state else None
                    prev_rescue = prev_state[1] if prev_state else False
                    al_obj: dict[str, Any] | None = None
                    if rescue and not prev_rescue:
                        al_obj = _make_alert("PRE_COMPACTION_RESCUE", "critical", f"{str(v.get('runtime') or '').upper()} '{ent}' crossed rescue horizon ({fill_p:.0f}% fill -> {dec})")
                        self._alerts.append(al_obj)
                        new_alerts.append(al_obj)
                    elif dec in {"FORGE_BOT", "EVOLVE_BOT"} and prev_dec != dec:
                        al_obj = _make_alert("DECISION_PROMOTED", "high", f"{str(v.get('runtime') or '').upper()} '{ent}' promoted to {dec} (score {score_v:.2f})")
                        self._alerts.append(al_obj)
                        new_alerts.append(al_obj)

                    if persist_state:
                        disp_dec = prev_disp[0] if prev_disp else None
                        disp_rescue = prev_disp[1] if prev_disp else False
                        if rescue and not disp_rescue:
                            dispatch_alerts.append(al_obj or _make_alert("PRE_COMPACTION_RESCUE", "critical", f"{str(v.get('runtime') or '').upper()} '{ent}' crossed rescue horizon ({fill_p:.0f}% fill -> {dec})"))
                        elif dec in {"FORGE_BOT", "EVOLVE_BOT"} and disp_dec != dec:
                            dispatch_alerts.append(al_obj or _make_alert("DECISION_PROMOTED", "high", f"{str(v.get('runtime') or '').upper()} '{ent}' promoted to {dec} (score {score_v:.2f})"))

                if len(self._last_alert_state) > 256:
                    active_sids = {v["session_id"] for v in verdicts}
                    self._last_alert_state = {k: val for k, val in self._last_alert_state.items() if k in active_sids}
                    self._last_dispatched_state = {k: val for k, val in self._last_dispatched_state.items() if k in active_sids}

            if persist_state:
                for al in dispatch_alerts[:6]:
                    self._broadcast("alert", al)
                    if policy.webhook_url or (policy.desktop_notifications and os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1"):
                        notify.dispatch_alert_async(
                            al,
                            webhook_url=policy.webhook_url,
                            min_severity=policy.webhook_min_severity,
                            desktop_notifications=bool(policy.desktop_notifications and os.environ.get("ZOTH_AUTOBOT_TEST_MODE") != "1"),
                            version=VERSION,
                        )
                self._broadcast("scan", {
                    "scan_count": scan_count_now,
                    "session_count": len(verdicts),
                    "counts": dict(Counter(v["decision"] for v in verdicts)),
                    "runtime_counts": dict(Counter(v["runtime"] for v in verdicts)),
                    "autonomous_events": autonomous_events,
                    "new_alerts": len(dispatch_alerts),
                    "timestamp": round(now_ts, 2),
                })
            return verdicts

    def get_alerts(self, *, limit: int = 30, severity: str = "") -> list[dict[str, Any]]:
        capped = max(1, min(64, int(limit or 30)))
        sev_f = (severity or "").strip().lower()
        with self._lock:
            items = list(reversed(self._alerts))
        if sev_f in {"critical", "high", "info"}:
            items = [a for a in items if str(a.get("severity") or "").lower() == sev_f]
        return items[:capped]

    def clear_alerts(self) -> int:
        with self._lock:
            cleared = len(self._alerts)
            self._alerts.clear()
        return cleared

    def build_analytics(self, *, force_refresh: bool = False, persist_state: bool = False) -> dict[str, Any]:
        """Compute live equilibrium effectiveness, runtime breakdown & archetype distribution (zero disk I/O)."""
        ov = self.build_overview(force_refresh=force_refresh, persist_state=persist_state)
        sessions = ov.get("sessions") or []
        cal = ov.get("calibration") or {}
        s = ov.get("summary") or {}

        runtime_breakdown: list[dict[str, Any]] = []
        for rt in ("agy", "hermes", "muse"):
            members = [v for v in sessions if v.get("runtime") == rt]
            fills = [float((v.get("context_window") or {}).get("fill_pct") or 0.0) for v in members]
            runtime_breakdown.append({
                "runtime": rt,
                "sessions": len(members),
                "active": sum(1 for v in members if v.get("is_active")),
                "forge_ready": sum(1 for v in members if v.get("decision") in {"FORGE_BOT", "EVOLVE_BOT"}),
                "avg_fill_pct": round(sum(fills) / len(fills), 1) if fills else 0.0,
                "max_fill_pct": round(max(fills), 1) if fills else 0.0,
            })

        arch_counts: Counter[str] = Counter()
        for v in sessions:
            lbl = (v.get("blueprint") or {}).get("archetype_label") or "Observer"
            arch_counts[str(lbl)] += 1
        archetype_distribution = [{"label": lbl, "count": cnt} for lbl, cnt in arch_counts.most_common(8)]

        total_s = max(1, len(sessions))
        blocked = int(s.get("hold_observe", 0)) + int(s.get("route_existing", 0))
        overbot_block_rate_pct = round((blocked / total_s) * 100.0, 1) if sessions else 0.0

        accepted = int(cal.get("accepted", 0)) + int(cal.get("evolved", 0))
        dismissed = int(cal.get("dismissed_overbot", 0))
        denom = accepted + dismissed
        precision_pct = round((accepted / denom) * 100.0, 1) if denom > 0 else 100.0

        return {
            "ok": True,
            "version": VERSION,
            "total_sessions": len(sessions),
            "overbot_block_rate_pct": overbot_block_rate_pct,
            "operator_precision_pct": precision_pct,
            "top_archetype": archetype_distribution[0] if archetype_distribution else {"label": "Observer", "count": 0},
            "runtime_breakdown": runtime_breakdown,
            "archetype_distribution": archetype_distribution,
            "hermes_profiles": ov.get("hermes_profiles") or [],
            "calibration": cal,
            "monitor_metrics": ov.get("monitor_metrics") or {},
            "alerts_buffered": len(self._alerts),
            "timestamp": round(time.time(), 2),
        }

    def _record_timeline_sample_locked(
        self,
        verdicts: list[dict[str, Any]],
        now_ts: float,
        pre_compaction_fill: float,
    ) -> None:
        """Append a lightweight rolling burn-rate & fill sample (zero disk I/O)."""
        primaries = [v for v in verdicts if not v.get("is_subagent")]
        iso = datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        rescue_pct = round(pre_compaction_fill * 100.0, 1)

        def _agg(group: list[dict[str, Any]]) -> dict[str, Any]:
            if not group:
                return {
                    "count": 0,
                    "active_count": 0,
                    "avg_fill_pct": 0.0,
                    "max_fill_pct": 0.0,
                    "burn_tok_per_min": 0.0,
                    "min_eta_min": None,
                    "rescue_count": 0,
                }
            fills = [float((v.get("context_window") or {}).get("fill_pct") or 0.0) for v in group]
            vels = [float((v.get("context_window") or {}).get("velocity_per_min") or 0.0) for v in group]
            active_vels = [
                float((v.get("context_window") or {}).get("velocity_per_min") or 0.0)
                for v in group
                if v.get("is_active")
            ]
            etas: list[float] = []
            for v in group:
                eta_val = (v.get("context_window") or {}).get("est_minutes_to_compaction")
                if eta_val is not None:
                    etas.append(float(eta_val))
            rescues = sum(
                1
                for v in group
                if v.get("pre_compaction_rescue")
                or float((v.get("context_window") or {}).get("fill_pct") or 0.0) >= rescue_pct
            )
            return {
                "count": len(group),
                "active_count": sum(1 for v in group if v.get("is_active")),
                "avg_fill_pct": round(sum(fills) / len(fills), 1),
                "max_fill_pct": round(max(fills), 1),
                "burn_tok_per_min": round(sum(active_vels) if active_vels else max(vels), 1),
                "min_eta_min": round(min(etas), 1) if etas else None,
                "rescue_count": rescues,
            }

        sample = {
            "ts": round(now_ts, 2),
            "iso": iso,
            "scan_count": self._scan_count,
            "overall": _agg(primaries),
            "by_runtime": {
                rt: _agg([v for v in primaries if v.get("runtime") == rt])
                for rt in ("agy", "hermes", "muse")
            },
        }
        self._timeline_history.append(sample)

    def build_timeline(
        self,
        *,
        force_refresh: bool = False,
        runtime: str = "all",
        limit: int = 24,
        include_subagents: bool = False,
        persist_state: bool = True,
    ) -> dict[str, Any]:
        """Build rolling Compaction Horizon Timeline & Burn-Rate Sparkline payload across AGY, Hermes, and Muse."""
        verdicts = self.get_sessions(force_refresh=force_refresh, persist_state=persist_state)
        state = bridge.load_state()
        pol = governor.GovernorPolicy.from_dict(state.get("policy"))
        rescue_pct = round(pol.pre_compaction_fill * 100.0, 1)
        handoffs = governor.compute_cross_agent_handoffs(verdicts, min_dominant_share=pol.min_dominant_share, policy=pol)
        rt_filter = (runtime or "all").strip().lower()
        cap = max(1, min(100, int(limit or 24)))

        with self._lock:
            rolling = list(self._timeline_history)
            scan_count = self._scan_count
            last_scan_ts = self._last_scan_ts

        def _session_sparkline(v: dict[str, Any]) -> list[dict[str, Any]]:
            cw = v.get("context_window") or {}
            ceiling = max(1, int(cw.get("compaction_ceiling") or 200_000))
            series = cw.get("token_series") or []
            pts: list[dict[str, Any]] = []
            for idx, pt in enumerate(series[-24:]):
                tok = int(pt.get("tokens") or 0)
                pts.append({
                    "idx": idx,
                    "fill_pct": round(min(100.0, (tok / ceiling) * 100.0), 1),
                    "tokens": tok,
                    "ts": pt.get("ts"),
                    "compacted": bool(pt.get("compacted")),
                })
            if not pts:
                cur_fill = float(cw.get("fill_pct") or 0.0)
                cur_tok = int(cw.get("current_tokens") or 0)
                pts = [
                    {"idx": 0, "fill_pct": cur_fill, "tokens": cur_tok, "ts": last_scan_ts, "compacted": False},
                    {"idx": 1, "fill_pct": cur_fill, "tokens": cur_tok, "ts": last_scan_ts, "compacted": False},
                ]
            return pts

        def _urgency(fill_pct: float, eta_min: float | None, is_rescue: bool) -> str:
            if is_rescue or fill_pct >= rescue_pct or (eta_min is not None and eta_min <= 10.0):
                return "CRITICAL"
            if fill_pct >= 45.0 or (eta_min is not None and eta_min <= 30.0):
                return "WARNING"
            return "HEALTHY"

        runtime_labels = {
            "agy": "Antigravity (AGY)",
            "hermes": "Hermes",
            "muse": "Meta Muse Code",
        }
        primaries = [v for v in verdicts if not v.get("is_subagent")]
        runtime_cards: list[dict[str, Any]] = []
        for rt in ("agy", "hermes", "muse"):
            members = [v for v in primaries if v.get("runtime") == rt]
            if not members:
                runtime_cards.append({
                    "runtime": rt,
                    "label": runtime_labels[rt],
                    "status": "IDLE",
                    "session_count": 0,
                    "active_count": 0,
                    "rescue_count": 0,
                    "avg_fill_pct": 0.0,
                    "max_fill_pct": 0.0,
                    "peak_fill_pct": 0.0,
                    "burn_tok_per_min": 0.0,
                    "burn_pct_per_min": 0.0,
                    "soonest_eta_min": None,
                    "soonest_turns_left": None,
                    "top_session_id": None,
                    "top_session_title": None,
                    "top_entity": None,
                    "sparkline_points": [],
                    "rolling_fill_series": [
                        round(float(((s.get("by_runtime") or {}).get(rt) or {}).get("max_fill_pct") or 0.0), 1)
                        for s in rolling[-30:]
                    ],
                })
                continue

            def _lead_rank(v: dict[str, Any]) -> tuple[int, int, float, float]:
                cw_v = v.get("context_window") or {}
                eta_v = cw_v.get("est_minutes_to_compaction")
                return (
                    1 if v.get("pre_compaction_rescue") else 0,
                    1 if v.get("is_active") else 0,
                    -(float(eta_v) if eta_v is not None else 99999.0),
                    float(cw_v.get("fill_pct") or 0.0),
                )

            ranked = sorted(members, key=_lead_rank, reverse=True)
            lead = ranked[0]
            fills = [float((v.get("context_window") or {}).get("fill_pct") or 0.0) for v in members]
            peaks = [float((v.get("context_window") or {}).get("peak_fill_pct") or 0.0) for v in members]
            vels = [float((v.get("context_window") or {}).get("velocity_per_min") or 0.0) for v in members]
            active_vels = [float((v.get("context_window") or {}).get("velocity_per_min") or 0.0) for v in members if v.get("is_active")]
            etas: list[float] = []
            turns_left: list[float] = []
            for v in members:
                cw_v = v.get("context_window") or {}
                eta_v = cw_v.get("est_minutes_to_compaction")
                if eta_v is not None:
                    etas.append(float(eta_v))
                turn_v = cw_v.get("est_turns_to_compaction")
                if turn_v is not None:
                    turns_left.append(float(turn_v))
            max_fill = round(max(fills), 1)
            soonest_eta = round(min(etas), 1) if etas else None
            soonest_turns = round(min(turns_left), 1) if turns_left else None
            burn_rate = round(sum(active_vels) if active_vels else max(vels), 1)
            lead_ceil = max(1, int((lead.get("context_window") or {}).get("compaction_ceiling") or 200_000))
            rescues = sum(
                1
                for v in members
                if v.get("pre_compaction_rescue")
                or float((v.get("context_window") or {}).get("fill_pct") or 0.0) >= rescue_pct
            )
            urg = _urgency(max_fill, soonest_eta, rescues > 0)
            status = "RESCUE" if urg == "CRITICAL" else ("ELEVATED" if urg == "WARNING" else "NOMINAL")

            runtime_cards.append({
                "runtime": rt,
                "label": runtime_labels[rt],
                "status": status,
                "session_count": len(members),
                "active_count": sum(1 for v in members if v.get("is_active")),
                "rescue_count": rescues,
                "avg_fill_pct": round(sum(fills) / len(fills), 1),
                "max_fill_pct": max_fill,
                "peak_fill_pct": round(max(peaks), 1),
                "burn_tok_per_min": burn_rate,
                "burn_pct_per_min": round((burn_rate / lead_ceil) * 100.0, 2),
                "soonest_eta_min": soonest_eta,
                "soonest_turns_left": soonest_turns,
                "top_session_id": lead["session_id"],
                "top_session_title": lead.get("title"),
                "top_entity": (lead.get("focus") or {}).get("dominant_entity") or "general",
                "sparkline_points": _session_sparkline(lead),
                "rolling_fill_series": [
                    round(float(((s.get("by_runtime") or {}).get(rt) or {}).get("max_fill_pct") or 0.0), 1)
                    for s in rolling[-30:]
                ],
            })

        source_sessions = verdicts if include_subagents else primaries
        if rt_filter and rt_filter != "all":
            source_sessions = [v for v in source_sessions if v.get("runtime") == rt_filter]

        horizons: list[dict[str, Any]] = []
        for v in source_sessions:
            cw = v.get("context_window") or {}
            fill_pct = float(cw.get("fill_pct") or 0.0)
            ceiling = max(1, int(cw.get("compaction_ceiling") or 200_000))
            vel = float(cw.get("velocity_per_min") or 0.0)
            eta_min = cw.get("est_minutes_to_compaction")
            is_rescue = bool(v.get("pre_compaction_rescue")) or fill_pct >= rescue_pct
            urg = _urgency(fill_pct, float(eta_min) if eta_min is not None else None, is_rescue)
            spark = _session_sparkline(v)
            horizons.append({
                "session_id": v["session_id"],
                "runtime": v.get("runtime"),
                "title": v.get("title"),
                "model": v.get("model"),
                "is_active": bool(v.get("is_active")),
                "is_subagent": bool(v.get("is_subagent")),
                "dominant_entity": (v.get("focus") or {}).get("dominant_entity") or "",
                "decision": v.get("decision"),
                "timing_phase": v.get("timing_phase"),
                "pre_compaction_rescue": bool(v.get("pre_compaction_rescue")),
                "fill_pct": round(fill_pct, 1),
                "peak_fill_pct": round(float(cw.get("peak_fill_pct") or fill_pct), 1),
                "current_tokens": int(cw.get("current_tokens") or 0),
                "compaction_ceiling": ceiling,
                "compaction_count": int(cw.get("compaction_count") or 0),
                "velocity_per_min": round(vel, 1),
                "burn_pct_per_min": round((vel / ceiling) * 100.0, 2),
                "est_minutes_to_compaction": eta_min,
                "est_turns_to_compaction": cw.get("est_turns_to_compaction"),
                "urgency": urg,
                "handoff_runtimes": (v.get("handoff") or {}).get("runtimes") if (v.get("handoff") or {}).get("cross_agent") else [],
                "sparkline": [p["fill_pct"] for p in spark],
                "sparkline_points": spark,
            })

        urgency_rank = {"CRITICAL": 0, "WARNING": 1, "HEALTHY": 2}
        horizons.sort(
            key=lambda h: (
                urgency_rank.get(h["urgency"], 3),
                float(h["est_minutes_to_compaction"]) if h["est_minutes_to_compaction"] is not None else 99999.0,
                -float(h["fill_pct"]),
            )
        )
        horizons = horizons[:cap]

        fleet_burn = round(sum(float(rc["burn_tok_per_min"]) for rc in runtime_cards), 1)
        soonest = next((h for h in horizons if h["est_minutes_to_compaction"] is not None), horizons[0] if horizons else None)

        return {
            "ok": True,
            "service": "zoth-autobot",
            "version": VERSION,
            "timestamp": round(time.time(), 2),
            "scan_count": scan_count,
            "last_scan_ts": round(last_scan_ts, 2),
            "runtime_filter": rt_filter,
            "rescue_threshold_pct": rescue_pct,
            "fleet_burn_tok_per_min": fleet_burn,
            "handoff_count": len(handoffs),
            "soonest_compaction": soonest,
            "runtimes": runtime_cards,
            "horizons": horizons,
            "rolling_samples": rolling[-40:],
        }

    def get_sessions(self, *, force_refresh: bool = False, persist_state: bool = True) -> list[dict[str, Any]]:
        with self._lock:
            stale = (time.time() - self._last_scan_ts) > 8.0 or not self._verdicts
        if force_refresh or stale:
            return self.scan_and_evaluate(
                allow_autonomous=False,
                force_bot_sync=force_refresh,
                persist_state=persist_state,
            )
        with self._lock:
            return list(self._verdicts)

    def get_snapshot(self, session_id: str, *, persist_state: bool = False) -> context_monitor.SessionSnapshot | None:
        _, snap = self.get_session_and_snapshot(session_id, persist_state=persist_state)
        return snap

    def get_session_and_snapshot(
        self,
        session_id: str,
        *,
        persist_state: bool = False,
    ) -> tuple[dict[str, Any] | None, context_monitor.SessionSnapshot | None]:
        """Atomically fetch (verdict, snapshot) from the same scan generation with 8s staleness check."""
        self.get_sessions(force_refresh=False, persist_state=persist_state)
        with self._lock:
            return self._verdicts_by_id.get(session_id), self._snapshots_by_id.get(session_id)

    def get_session(self, session_id: str, *, persist_state: bool = True) -> dict[str, Any] | None:
        self.get_sessions(force_refresh=False, persist_state=persist_state)
        with self._lock:
            return self._verdicts_by_id.get(session_id)

    @staticmethod
    def _compact_bot_card(b: dict[str, Any]) -> dict[str, Any]:
        """Project full bot record to compact Fleet Studio card fields so /api/overview stays well below 1 MiB."""
        mems = b.get("pinned_memories")
        mem_cnt = len(mems) if isinstance(mems, list) else int(b.get("memory_count") or 0)
        return {
            "id": b.get("id", ""),
            "name": b.get("name", ""),
            "tagline": b.get("tagline", ""),
            "project_path": b.get("project_path", ""),
            "domain": b.get("domain", ""),
            "memory_tag": b.get("memory_tag") or f"bot:{b.get('id', '')}",
            "archetype": b.get("archetype", ""),
            "archetype_label": b.get("archetype_label") or b.get("role_title") or "",
            "role_title": b.get("role_title") or b.get("archetype_label") or "",
            "default_engine": b.get("default_engine", "agy"),
            "default_model": b.get("default_model", ""),
            "keywords": list(b.get("keywords") or [])[:12],
            "memory_count": mem_cnt,
            "route_count": int(b.get("route_count") or 0),
            "runtimes_used": list(b.get("runtimes_used") or [])[:6],
            "source": b.get("source", "zoth-autobot"),
            "synced_to_bot_os": bool(b.get("synced_to_bot_os") or b.get("source") == "zoth-bot-os"),
            "created_at": b.get("created_at", ""),
            "updated_at": b.get("updated_at", ""),
            "last_used_at": b.get("last_used_at", ""),
            "deleted_at": b.get("deleted_at", ""),
            "delete_reason": b.get("delete_reason", ""),
        }

    def build_overview(self, *, force_refresh: bool = False, persist_state: bool = True) -> dict[str, Any]:
        verdicts = self.get_sessions(force_refresh=force_refresh, persist_state=persist_state)
        state = bridge.load_state()
        pol = governor.GovernorPolicy.from_dict(state.get("policy"))
        # Reuse already-loaded state & cached Bot OS bots (avoids 4x redundant flock + JSON reads)
        bots_info = bridge.get_unified_bots(force_refresh=False, state=state)
        counts = dict(Counter(v["decision"] for v in verdicts))
        rt_counts = dict(Counter(v["runtime"] for v in verdicts))
        active_count = sum(1 for v in verdicts if v.get("is_active"))
        subagent_count = sum(1 for v in verdicts if v.get("is_subagent"))
        rescue_count = sum(1 for v in verdicts if v.get("pre_compaction_rescue"))
        handoffs = governor.compute_cross_agent_handoffs(verdicts, min_dominant_share=pol.min_dominant_share, policy=pol)
        handoffs, vault_online = bridge.enrich_handoffs_with_vault(handoffs, force=False)
        hygiene = lifecycle.audit_fleet_hygiene(bots_info["bots"])
        primaries = [v for v in verdicts if not v.get("is_subagent")]
        active_burn = round(
            sum(
                float((v.get("context_window") or {}).get("velocity_per_min") or 0.0)
                for v in primaries
                if v.get("is_active")
            ),
            1,
        )
        etas: list[tuple[float, str, Any]] = []
        for v in primaries:
            eta_v = (v.get("context_window") or {}).get("est_minutes_to_compaction")
            if eta_v is not None:
                etas.append((float(eta_v), v["session_id"], v.get("runtime")))
        soonest_tuple = min(etas, key=lambda x: x[0]) if etas else None

        # Multi-profile Hermes breakdown (main + discovered ~/.hermes/profiles/<name>)
        prof_counts: dict[str, dict[str, Any]] = {}
        for v in verdicts:
            if v.get("runtime") != "hermes":
                continue
            sid_s = str(v.get("session_id") or "")
            parts = sid_s.split(":", 2)
            pname = parts[1] if len(parts) == 3 and parts[0] == "hermes" else "main"
            rec = prof_counts.setdefault(pname, {"profile": pname, "sessions": 0, "active": 0})
            rec["sessions"] += 1
            if v.get("is_active"):
                rec["active"] += 1
        hermes_profiles = sorted(prof_counts.values(), key=lambda r: (-r["active"], -r["sessions"], r["profile"]))

        with self._lock:
            scan_count = self._scan_count
            last_scan_ts = self._last_scan_ts
            rolling_count = len(self._timeline_history)

        return {
            "ok": True,
            "service": "zoth-autobot",
            "version": VERSION,
            "port": int(os.environ.get("ZOTH_AUTOBOT_PORT", str(DEFAULT_PORT))),
            "scan_count": scan_count,
            "last_scan_ts": round(last_scan_ts, 2),
            "monitor_metrics": context_monitor.get_monitor_metrics(),
            "hermes_profiles": hermes_profiles,
            "fleet_hygiene": hygiene,
            "handoffs": handoffs,
            "timeline_summary": {
                "fleet_burn_tok_per_min": active_burn,
                "soonest_eta_min": round(soonest_tuple[0], 1) if soonest_tuple else None,
                "soonest_session_id": soonest_tuple[1] if soonest_tuple else None,
                "soonest_runtime": soonest_tuple[2] if soonest_tuple else None,
                "rescue_threshold_pct": round(pol.pre_compaction_fill * 100.0, 1),
                "rolling_sample_count": rolling_count,
            },
            "summary": {
                "total_sessions": len(verdicts),
                "active_sessions": active_count,
                "subagent_sessions": subagent_count,
                "muse_sessions": rt_counts.get("muse", 0),
                "agy_sessions": rt_counts.get("agy", 0),
                "hermes_sessions": rt_counts.get("hermes", 0),
                "runtime_counts": rt_counts,
                "cross_agent_handoffs": len(handoffs),
                "pre_compaction_rescues": rescue_count,
                "forge_ready": counts.get("FORGE_BOT", 0),
                "evolve_ready": counts.get("EVOLVE_BOT", 0),
                "incubating": counts.get("INCUBATING", 0),
                "route_existing": counts.get("ROUTE_EXISTING", 0),
                "hold_observe": counts.get("HOLD_OBSERVE", 0),
                "unified_bots": bots_info["count"],
                "deleted_bots": len(state.get("deleted_bots") or {}),
                "fleet_health_score": hygiene["health_score"],
                "bot_os_online": bots_info["bot_os_online"],
                "vault_online": vault_online,
            },
            "deleted_bots": [self._compact_bot_card(d) for d in bridge.list_deleted_bots(state=state)[:30]],
            "bot_activity": bridge.list_bot_activity(limit=40, state=state),
            "integrations": runtime_integrator.get_integration_status(),
            "policy": state["policy"],
            "calibration": state["calibration"],
            "snoozed_entities": state["snoozed_entities"],
            "archetypes": [
                {"id": a.id, "label": a.label, "engine": a.default_engine, "model": a.default_model, "accent": a.accent_color, "mission": a.mission}
                for a in synthesizer.ARCHETYPES.values()
            ],
            "sessions": verdicts,
            "bots": [self._compact_bot_card(b) for b in bots_info["bots"]],
            "ledger": bridge.read_ledger(limit=25),
            "timestamp": round(time.time(), 2),
        }

    def render_prometheus_metrics(self) -> str:
        """Render zero-dependency Prometheus/OpenMetrics 0.0.4 telemetry snapshot."""
        ov = self.build_overview(force_refresh=False, persist_state=False)
        s = ov["summary"]
        mon = ov["monitor_metrics"]
        tel = self.get_health_telemetry()
        pol = ov["policy"]
        rss_bytes = int(round(diagnostics._read_rss_mb() * 1024 * 1024))
        mode_safe = str(pol.get("mode") or "copilot").replace('"', "")
        lines = [
            "# HELP zoth_autobot_info Zoth AutoBot build and operating mode info.",
            "# TYPE zoth_autobot_info gauge",
            f'zoth_autobot_info{{version="{VERSION}",mode="{mode_safe}"}} 1',
            "# HELP zoth_autobot_sessions_total Monitored agent sessions by runtime.",
            "# TYPE zoth_autobot_sessions_total gauge",
            f'zoth_autobot_sessions_total{{runtime="agy"}} {int(s.get("agy_sessions", 0))}',
            f'zoth_autobot_sessions_total{{runtime="hermes"}} {int(s.get("hermes_sessions", 0))}',
            f'zoth_autobot_sessions_total{{runtime="muse"}} {int(s.get("muse_sessions", 0))}',
            "# HELP zoth_autobot_decisions_total Session evaluations by governor decision.",
            "# TYPE zoth_autobot_decisions_total gauge",
            f'zoth_autobot_decisions_total{{decision="FORGE_BOT"}} {int(s.get("forge_ready", 0))}',
            f'zoth_autobot_decisions_total{{decision="EVOLVE_BOT"}} {int(s.get("evolve_ready", 0))}',
            f'zoth_autobot_decisions_total{{decision="INCUBATING"}} {int(s.get("incubating", 0))}',
            f'zoth_autobot_decisions_total{{decision="ROUTE_EXISTING"}} {int(s.get("route_existing", 0))}',
            f'zoth_autobot_decisions_total{{decision="HOLD_OBSERVE"}} {int(s.get("hold_observe", 0))}',
            "# HELP zoth_autobot_pre_compaction_rescues Active pre-compaction rescue triggers.",
            "# TYPE zoth_autobot_pre_compaction_rescues gauge",
            f'zoth_autobot_pre_compaction_rescues {int(s.get("pre_compaction_rescues", 0))}',
            "# HELP zoth_autobot_cross_agent_handoffs Active cross-agent handoff clusters.",
            "# TYPE zoth_autobot_cross_agent_handoffs gauge",
            f'zoth_autobot_cross_agent_handoffs {int(s.get("cross_agent_handoffs", 0))}',
            "# HELP zoth_autobot_fleet_health_score Unified bot fleet hygiene score (0-100).",
            "# TYPE zoth_autobot_fleet_health_score gauge",
            f'zoth_autobot_fleet_health_score {int(s.get("fleet_health_score", 100))}',
            "# HELP zoth_autobot_scan_duration_ms Most recent multi-runtime scan latency in milliseconds.",
            "# TYPE zoth_autobot_scan_duration_ms gauge",
            f'zoth_autobot_scan_duration_ms {float(mon.get("last_scan_ms", 0.0)):.2f}',
            "# HELP zoth_autobot_cache_hit_ratio Context monitor cache hit ratio (0-1).",
            "# TYPE zoth_autobot_cache_hit_ratio gauge",
            f'zoth_autobot_cache_hit_ratio {float(mon.get("cache_hit_ratio", 0.0)):.4f}',
            "# HELP zoth_autobot_incremental_hits_total Incremental JSONL tail-parse hits.",
            "# TYPE zoth_autobot_incremental_hits_total counter",
            f'zoth_autobot_incremental_hits_total {int(mon.get("incremental_hits", 0))}',
            "# HELP zoth_autobot_sse_subscribers Active SSE event subscribers.",
            "# TYPE zoth_autobot_sse_subscribers gauge",
            f'zoth_autobot_sse_subscribers {int(tel.get("sse_subscribers", 0))}',
            "# HELP zoth_autobot_watcher_errors_total Background watcher loop error count.",
            "# TYPE zoth_autobot_watcher_errors_total counter",
            f'zoth_autobot_watcher_errors_total {int(tel.get("watcher_error_count", 0))}',
            "# HELP zoth_autobot_process_rss_bytes Resident set size of the governor daemon in bytes.",
            "# TYPE zoth_autobot_process_rss_bytes gauge",
            f"zoth_autobot_process_rss_bytes {rss_bytes}",
            "# HELP zoth_autobot_bridge_online Bridge reachability (1=online, 0=standby).",
            "# TYPE zoth_autobot_bridge_online gauge",
            f'zoth_autobot_bridge_online{{bridge="bot_os"}} {1 if s.get("bot_os_online") else 0}',
            f'zoth_autobot_bridge_online{{bridge="chronicle_vault"}} {1 if s.get("vault_online") else 0}',
            "# HELP zoth_autobot_alerts_buffered Buffered equilibrium state transition alerts.",
            "# TYPE zoth_autobot_alerts_buffered gauge",
            f"zoth_autobot_alerts_buffered {len(self._alerts)}",
            "# HELP zoth_autobot_webhook_deliveries_total Successful sovereign webhook alert deliveries.",
            "# TYPE zoth_autobot_webhook_deliveries_total counter",
            f'zoth_autobot_webhook_deliveries_total {notify.get_delivery_stats()["delivered"]}',
            "# HELP zoth_autobot_webhook_failures_total Failed sovereign webhook alert deliveries.",
            "# TYPE zoth_autobot_webhook_failures_total counter",
            f'zoth_autobot_webhook_failures_total {notify.get_delivery_stats()["failed"]}',
            "# HELP zoth_autobot_peers_configured Configured Tailscale/LAN sovereign peer daemons.",
            "# TYPE zoth_autobot_peers_configured gauge",
            f'zoth_autobot_peers_configured {len(pol.get("peer_urls") or [])}',
            "# HELP zoth_autobot_peers_online Reachable Tailscale/LAN sovereign peer daemons from latest probe.",
            "# TYPE zoth_autobot_peers_online gauge",
            f'zoth_autobot_peers_online {peers.get_peer_metrics_snapshot()["online"]}',
        ]
        return "\n".join(lines) + "\n"


ENGINE = AutoBotEngine()


class AutoBotHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 20.0

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("ZOTH_AUTOBOT_QUIET") == "1":
            return
        ts = time.strftime("%H:%M:%S")
        sys.stderr.write(f"[{ts}] {self.address_string()} {fmt % args}\n")

    def _send_headers(self, status: int, content_type: str, length: int | None = None, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        extra_low = {k.lower() for k in (extra or {}).keys()}
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        if "content-security-policy" not in extra_low:
            # Allow local Zoth Studio (:3000) iframe embedding while blocking external clickjacking
            self.send_header("Content-Security-Policy", "frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if "cache-control" not in extra_low:
            self.send_header("Cache-Control", "no-store")
        self.send_header("Vary", "Origin")
        origin = self.headers.get("Origin", "")
        if origin and is_allowed_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, HEAD, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        if length is not None:
            self.send_header("Content-Length", str(length))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK, *, head_only: bool = False) -> None:
        raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        self._send_headers(int(status), "application/json; charset=utf-8", len(raw))
        if not head_only:
            self.wfile.write(raw)

    def _check_csrf_post(self) -> bool:
        """Reject cross-site and non-JSON simple-request CSRF attempts on mutating POST endpoints."""
        sec_fetch_site = (self.headers.get("Sec-Fetch-Site") or "").strip().lower()
        origin = (self.headers.get("Origin") or "").strip()
        if sec_fetch_site == "cross-site" and not (origin and is_allowed_origin(origin)):
            self._send_json({"ok": False, "error": "csrf_blocked", "message": "Cross-site POST rejected"}, HTTPStatus.FORBIDDEN)
            return False
        if origin and not is_allowed_origin(origin):
            self._send_json({"ok": False, "error": "origin_forbidden", "message": "Origin not allowed"}, HTTPStatus.FORBIDDEN)
            return False

        raw_len = self.headers.get("Content-Length")
        has_body = False
        if raw_len is not None:
            try:
                has_body = int(raw_len) > 0
            except ValueError:
                has_body = True
        if (self.headers.get("Transfer-Encoding") or "").strip():
            has_body = True

        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if has_body and ctype != "application/json":
            self._send_json(
                {"ok": False, "error": "unsupported_media_type", "message": "Content-Type must be application/json"},
                HTTPStatus.UNSUPPORTED_MEDIA_TYPE,
            )
            return False
        return True

    def _read_json_body(self) -> dict[str, Any]:
        if (self.headers.get("Transfer-Encoding") or "").strip():
            self.close_connection = True
            raise _BadRequestError("Transfer-Encoding is not supported on JSON endpoints")

        raw_len = self.headers.get("Content-Length")
        if raw_len is None or raw_len.strip() == "":
            return {}
        try:
            length = int(raw_len)
        except ValueError as exc:
            self.close_connection = True
            raise _BadRequestError("Invalid Content-Length header") from exc
        if length < 0:
            self.close_connection = True
            raise _BadRequestError("Negative Content-Length header")
        if length == 0:
            return {}
        if length > MAX_JSON_BODY_BYTES:
            self.close_connection = True
            raise _PayloadTooLargeError(f"Request body exceeds {MAX_JSON_BODY_BYTES} byte limit")
        raw = self.rfile.read(length)

        def _reject_non_finite(token: str) -> Any:
            raise ValueError(f"Non-standard JSON constant not allowed: {token}")

        try:
            obj = json.loads(raw.decode("utf-8"), parse_constant=_reject_non_finite)
        except Exception as exc:
            raise _BadRequestError(f"Malformed JSON body: {exc}") from exc
        if not isinstance(obj, dict):
            raise _BadRequestError("JSON request body must be an object")
        return obj

    def _serve_static(self, rel_path: str, *, head_only: bool = False) -> None:
        if "\x00" in (rel_path or ""):
            self._send_json({"ok": False, "error": "bad_path"}, HTTPStatus.BAD_REQUEST, head_only=head_only)
            return
        clean = (rel_path or "/").lstrip("/") or "index.html"
        if clean == "api" or clean.startswith("api/"):
            self._send_json({"ok": False, "error": "not_found", "path": "/" + clean}, HTTPStatus.NOT_FOUND, head_only=head_only)
            return
        if clean == "showcase":
            clean = "showcase.html"
        try:
            target = (PUBLIC_DIR / clean).resolve()
            target.relative_to(PUBLIC_DIR.resolve())
        except (ValueError, OSError):
            self._send_json({"ok": False, "error": "forbidden"}, HTTPStatus.FORBIDDEN, head_only=head_only)
            return
        if not target.is_file():
            if clean.startswith("media/") or clean.endswith((".mp4", ".webm", ".gif", ".png", ".jpg", ".jpeg", ".webp", ".svg")):
                self._send_json({"ok": False, "error": "not_found", "path": "/" + clean}, HTTPStatus.NOT_FOUND, head_only=head_only)
                return
            target = PUBLIC_DIR / "index.html"
            if not target.is_file():
                self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND, head_only=head_only)
                return
        ctype, _ = mimetypes.guess_type(str(target))
        content_type = ctype or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json", "image/svg+xml"}:
            content_type += "; charset=utf-8"

        file_size = target.stat().st_size
        is_media = content_type.startswith(("video/", "audio/", "image/"))
        extra_headers: dict[str, str] = {"Accept-Ranges": "bytes"}
        if is_media:
            extra_headers["Cache-Control"] = "public, max-age=3600"

        range_hdr = (self.headers.get("Range") or "").strip()
        if range_hdr.startswith("bytes=") and file_size > 0:
            spec = range_hdr[len("bytes="):].split(",", 1)[0].strip()
            parts = spec.split("-", 1)
            start = 0
            end = file_size - 1
            valid_range = False
            if len(parts) == 2:
                s_raw, e_raw = parts[0].strip(), parts[1].strip()
                try:
                    if s_raw == "" and e_raw != "":
                        suffix = int(e_raw)
                        if suffix > 0:
                            start = max(0, file_size - suffix)
                            end = file_size - 1
                            valid_range = True
                    elif s_raw != "":
                        start = int(s_raw)
                        end = int(e_raw) if e_raw != "" else (file_size - 1)
                        if 0 <= start <= end and start < file_size:
                            end = min(end, file_size - 1)
                            valid_range = True
                except ValueError:
                    valid_range = False
            if not valid_range:
                extra_headers["Content-Range"] = f"bytes */{file_size}"
                self._send_headers(int(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE), "text/plain; charset=utf-8", 0, extra=extra_headers)
                return
            chunk_len = (end - start) + 1
            extra_headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"
            self._send_headers(int(HTTPStatus.PARTIAL_CONTENT), content_type, chunk_len, extra=extra_headers)
            if not head_only:
                with target.open("rb") as fh:
                    fh.seek(start)
                    remaining = chunk_len
                    while remaining > 0:
                        buf = fh.read(min(65536, remaining))
                        if not buf:
                            break
                        self.wfile.write(buf)
                        remaining -= len(buf)
            return

        self._send_headers(int(HTTPStatus.OK), content_type, file_size, extra=extra_headers)
        if not head_only:
            with target.open("rb") as fh:
                while True:
                    buf = fh.read(65536)
                    if not buf:
                        break
                    self.wfile.write(buf)

    def _handle_sse(self) -> None:
        q = ENGINE.subscribe()
        if q is None:
            self._send_json({"ok": False, "error": "sse_capacity_exceeded"}, HTTPStatus.SERVICE_UNAVAILABLE)
            return
        self.close_connection = True
        try:
            self.request.settimeout(10.0)
        except OSError:
            pass
        self._send_headers(
            int(HTTPStatus.OK),
            "text/event-stream; charset=utf-8",
            extra={"Connection": "close", "X-Accel-Buffering": "no"},
        )
        try:
            hello = json.dumps({"ok": True, "service": "zoth-autobot", "version": VERSION, "ts": round(time.time(), 2)})
            self.wfile.write(f"event: ready\ndata: {hello}\n\n".encode("utf-8"))
            self.wfile.flush()
            while not ENGINE._stop_event.is_set():
                try:
                    msg = q.get(timeout=15.0)
                    if msg is None:
                        break
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    if ENGINE._stop_event.is_set():
                        break
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            pass
        finally:
            ENGINE.unsubscribe(q)

    def do_OPTIONS(self) -> None:
        self._send_headers(int(HTTPStatus.NO_CONTENT), "text/plain", 0)

    def do_HEAD(self) -> None:
        self._dispatch_get(head_only=True)

    def do_GET(self) -> None:
        self._dispatch_get(head_only=False)

    def _dispatch_get(self, *, head_only: bool = False) -> None:
        try:
            parsed = urllib.parse.urlparse(self.path)
            if "\x00" in parsed.path or "\x00" in urllib.parse.unquote(parsed.path):
                self._send_json({"ok": False, "error": "bad_path"}, HTTPStatus.BAD_REQUEST, head_only=head_only)
                return
            path = parsed.path.rstrip("/") or "/"
            qs = urllib.parse.parse_qs(parsed.query)

            if path == "/health":
                state = bridge.load_state()
                tel = ENGINE.get_health_telemetry()
                self._send_json(
                    {
                        "ok": True,
                        "status": "ok",
                        "service": "zoth-autobot",
                        "version": VERSION,
                        "mode": state["policy"]["mode"],
                        "spawn_threshold": state["policy"]["spawn_threshold"],
                        "scan_count": tel["scan_count"],
                        "sse_subscribers": tel["sse_subscribers"],
                        "watcher_error_count": tel["watcher_error_count"],
                        "last_watcher_error": tel["last_watcher_error"],
                        "timestamp": round(time.time(), 2),
                    },
                    head_only=head_only,
                )
                return

            if path == "/api/openapi.json":
                host_hdr = (self.headers.get("Host") or "").strip()
                if host_hdr and _SAFE_HOST_HDR_RE.fullmatch(host_hdr):
                    base_url = f"http://{host_hdr}"
                else:
                    base_url = f"http://127.0.0.1:{os.environ.get('ZOTH_AUTOBOT_PORT', str(DEFAULT_PORT))}"
                self._send_json(build_openapi_spec(host_url=base_url), head_only=head_only)
                return

            if path == "/api/overview":
                refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                self._send_json(ENGINE.build_overview(force_refresh=refresh), head_only=head_only)
                return

            if path in {"/api/sessions", "/api/windows"}:
                refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                runtime_filter = (qs.get("runtime", ["all"])[0] or "all").strip().lower()
                sessions = ENGINE.get_sessions(force_refresh=refresh)
                runtime_counts = dict(Counter(s.get("runtime", "") for s in sessions))
                if runtime_filter and runtime_filter != "all":
                    sessions = [s for s in sessions if s.get("runtime") == runtime_filter]
                self._send_json(
                    {
                        "ok": True,
                        "count": len(sessions),
                        "runtime_filter": runtime_filter,
                        "runtime_counts": runtime_counts,
                        "sessions": sessions,
                    },
                    head_only=head_only,
                )
                return

            if path == "/api/handoffs":
                refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                sessions = ENGINE.get_sessions(force_refresh=refresh)
                handoffs = governor.compute_cross_agent_handoffs(sessions, min_dominant_share=pol.min_dominant_share, policy=pol)
                handoffs, vault_online = bridge.enrich_handoffs_with_vault(handoffs, force=refresh)
                self._send_json(
                    {
                        "ok": True,
                        "count": len(handoffs),
                        "vault_online": vault_online,
                        "runtime_counts": dict(Counter(s.get("runtime", "") for s in sessions)),
                        "handoffs": handoffs,
                    },
                    head_only=head_only,
                )
                return

            if path == "/api/continuity/project":
                q_val = (qs.get("q", [""])[0] or "").strip()
                proj_val = (qs.get("project", [""])[0] or "").strip()
                refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                payload = bridge.fetch_vault_continuity(q_val, project=proj_val, force=refresh)
                self._send_json(payload, head_only=head_only)
                return

            if path == "/api/timeline":
                refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                runtime_filter = (qs.get("runtime", ["all"])[0] or "all").strip().lower()
                include_sub = qs.get("include_subagents", ["0"])[0] in {"1", "true", "yes"}
                raw_lim = qs.get("limit", ["24"])[0]
                try:
                    lim = max(1, min(100, int(raw_lim)))
                except ValueError:
                    lim = 24
                self._send_json(
                    ENGINE.build_timeline(
                        force_refresh=refresh,
                        runtime=runtime_filter,
                        limit=lim,
                        include_subagents=include_sub,
                    ),
                    head_only=head_only,
                )
                return

            if path.startswith("/api/sessions/") or path.startswith("/api/windows/"):
                prefix = "/api/sessions/" if path.startswith("/api/sessions/") else "/api/windows/"
                sid = urllib.parse.unquote(path[len(prefix):])
                found = ENGINE.get_session(sid)
                if not found:
                    self._send_json({"ok": False, "error": "session_not_found", "session_id": sid}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                self._send_json({"ok": True, "session": found}, head_only=head_only)
                return

            if path == "/api/bots":
                self._send_json(bridge.get_unified_bots(), head_only=head_only)
                return

            if path == "/api/bots/deleted":
                deleted = bridge.list_deleted_bots()
                self._send_json({"ok": True, "count": len(deleted), "bots": deleted}, head_only=head_only)
                return

            if path == "/api/bots/activity":
                raw_lim = qs.get("limit", ["80"])[0]
                act_f = (qs.get("action", [""])[0] or "").strip()
                bid_f = (qs.get("bot_id", [""])[0] or "").strip()
                try:
                    lim = max(1, min(400, int(raw_lim)))
                except ValueError:
                    lim = 80
                items = bridge.list_bot_activity(limit=lim, action=act_f, bot_id=bid_f)
                self._send_json({"ok": True, "count": len(items), "activity": items}, head_only=head_only)
                return

            if path == "/api/workspaces":
                raw_lim = qs.get("limit", ["80"])[0]
                try:
                    ws_lim = max(1, min(200, int(raw_lim)))
                except ValueError:
                    ws_lim = 80
                self._send_json({"ok": True, "workspaces": bot_activity.list_available_workspaces(limit=ws_lim)}, head_only=head_only)
                return

            if path == "/api/workspaces/inspect":
                raw_ws = (qs.get("path", [""])[0] or "").strip()
                if not raw_ws:
                    self._send_json(
                        {"ok": False, "error": "workspace_path_required", "message": "Query parameter 'path' is required"},
                        HTTPStatus.BAD_REQUEST,
                        head_only=head_only,
                    )
                    return
                inspected = bot_activity.inspect_workspace_for_builder(raw_ws)
                if not inspected.get("ok"):
                    st_err = (
                        HTTPStatus.FORBIDDEN
                        if inspected.get("error") == "workspace_outside_allowed_roots"
                        else HTTPStatus.BAD_REQUEST
                    )
                    self._send_json(inspected, st_err, head_only=head_only)
                    return
                self._send_json(inspected, head_only=head_only)
                return

            if path == "/api/integrations":
                self._send_json(runtime_integrator.get_integration_status(), head_only=head_only)
                return

            if path.startswith("/api/bots/") and path.endswith("/export"):
                raw_bid = urllib.parse.unquote(path[len("/api/bots/"):-len("/export")]).strip("/")
                fmt = (qs.get("format", ["json"])[0] or "json").strip().lower()
                try:
                    bundle = bridge.export_bot_bundle(raw_bid)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": "invalid_bot_id", "message": str(exc)}, HTTPStatus.BAD_REQUEST, head_only=head_only)
                    return
                except KeyError as exc:
                    self._send_json({"ok": False, "error": "bot_not_found", "message": str(exc)}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                safe_fname = synthesizer.slugify(str((bundle.get("bot") or {}).get("id") or raw_bid or "bot"))
                if fmt == "md":
                    raw_exp = str(bundle["markdown"]).encode("utf-8")
                    self._send_headers(
                        int(HTTPStatus.OK),
                        "text/markdown; charset=utf-8",
                        len(raw_exp),
                        extra={"Content-Disposition": f'attachment; filename="{safe_fname}-bot.md"'},
                    )
                    if not head_only:
                        self.wfile.write(raw_exp)
                    return
                raw_exp = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
                self._send_headers(
                    int(HTTPStatus.OK),
                    "application/json; charset=utf-8",
                    len(raw_exp),
                    extra={"Content-Disposition": f'attachment; filename="{safe_fname}-bot.json"'},
                )
                if not head_only:
                    self.wfile.write(raw_exp)
                return

            if path.startswith("/api/bots/") and path.endswith("/detail"):
                raw_bid = urllib.parse.unquote(path[len("/api/bots/"):-len("/detail")]).strip("/")
                bid = synthesizer.strict_slugify(raw_bid)
                bots_all = bridge.get_unified_bots()["bots"]
                target_bot = next((b for b in bots_all if b["id"] == bid), None)
                if not target_bot:
                    # Also allow inspecting archived bot in Trash
                    target_bot = next((b for b in bridge.list_deleted_bots() if b.get("id") == bid), None)
                if not target_bot:
                    self._send_json({"ok": False, "error": "bot_not_found", "bot_id": bid}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                verdicts_now = ENGINE.get_sessions(force_refresh=False, persist_state=False)
                dossier = bot_activity.build_bot_dossier(
                    target_bot,
                    all_verdicts=verdicts_now,
                    bot_activity=bridge.list_bot_activity(limit=80, bot_id=bid),
                    ledger=bridge.read_ledger(limit=80),
                )
                self._send_json(dossier, head_only=head_only)
                return

            if path.startswith("/api/bots/") and path.endswith("/media"):
                raw_bid = urllib.parse.unquote(path[len("/api/bots/"):-len("/media")]).strip("/")
                bid = synthesizer.strict_slugify(raw_bid)
                rel_file = (qs.get("file", [""])[0] or "").strip()
                bots_all = bridge.get_unified_bots()["bots"]
                target_bot = next((b for b in bots_all if b["id"] == bid), None)
                if not target_bot:
                    target_bot = next((b for b in bridge.list_deleted_bots() if b.get("id") == bid), None)
                if not target_bot:
                    self._send_json({"ok": False, "error": "bot_not_found"}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                media_res = bot_activity.read_safe_bot_media(target_bot, rel_file, head_only=head_only)
                if media_res is None:
                    self._send_json({"ok": False, "error": "media_not_found_or_denied"}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                raw_bytes, mime, byte_len, fname = media_res
                extra_h = {"Cache-Control": "private, max-age=60"}
                if mime == "image/svg+xml":
                    extra_h["Content-Security-Policy"] = "default-src 'none'; sandbox"
                elif mime in {"application/pdf", "application/vnd.android.package-archive", "application/octet-stream"}:
                    safe_dl = re.sub(r"[^A-Za-z0-9._-]+", "_", fname) or "artifact"
                    extra_h["Content-Disposition"] = f'attachment; filename="{safe_dl}"'
                self._send_headers(int(HTTPStatus.OK), mime, byte_len, extra=extra_h)
                if not head_only:
                    self.wfile.write(raw_bytes)
                return

            if path == "/api/fleet/audit":
                bots = bridge.get_unified_bots()["bots"]
                self._send_json(lifecycle.audit_fleet_hygiene(bots), head_only=head_only)
                return

            if path.startswith("/api/handoff-brief/"):
                sid = urllib.parse.unquote(path[len("/api/handoff-brief/"):])
                fmt = (qs.get("format", ["json"])[0] or "json").strip().lower()
                include_vault = qs.get("vault", ["1"])[0] not in {"0", "false", "no"}
                verdict, snap = ENGINE.get_session_and_snapshot(sid, persist_state=False)
                if not verdict:
                    self._send_json({"ok": False, "error": "session_not_found", "session_id": sid}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                vc = None
                if include_vault:
                    dom = str((verdict.get("focus") or {}).get("dominant_entity") or "").strip()
                    slug = synthesizer.strict_slugify(dom) if dom else ""
                    if dom:
                        vc = bridge.fetch_vault_continuity(dom, project=slug, force=False)
                pol = governor.GovernorPolicy.from_dict(bridge.load_state().get("policy"))
                brief = synthesizer.build_handoff_brief(
                    snap,
                    verdict,
                    vault_continuity=vc,
                    rescue_threshold_pct=round(pol.pre_compaction_fill * 100.0, 1),
                )
                if fmt == "md":
                    safe_fname = synthesizer.slugify(str(brief.get("entity_slug") or "session"))
                    raw = brief["markdown"].encode("utf-8")
                    self._send_headers(
                        int(HTTPStatus.OK),
                        "text/markdown; charset=utf-8",
                        len(raw),
                        extra={"Content-Disposition": f'attachment; filename="{safe_fname}-handoff-brief.md"'},
                    )
                    if not head_only:
                        self.wfile.write(raw)
                    return
                self._send_json(brief, head_only=head_only)
                return

            if path.startswith("/api/export/blueprint/"):
                sid = urllib.parse.unquote(path[len("/api/export/blueprint/"):])
                fmt = qs.get("format", ["md"])[0].lower()
                found = ENGINE.get_session(sid)
                bp = found.get("blueprint") if found else None
                if not bp:
                    self._send_json({"ok": False, "error": "blueprint_not_found", "session_id": sid}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                safe_fname = synthesizer.slugify(str(bp.get("id") or bp.get("name") or "bot"))
                if fmt == "json":
                    raw = json.dumps({"ok": True, "session_id": sid, "blueprint": bp}, ensure_ascii=False).encode("utf-8")
                    self._send_headers(
                        int(HTTPStatus.OK),
                        "application/json; charset=utf-8",
                        len(raw),
                        extra={"Content-Disposition": f'attachment; filename="{safe_fname}-blueprint.json"'},
                    )
                    if not head_only:
                        self.wfile.write(raw)
                    return
                raw = render_blueprint_markdown(bp).encode("utf-8")
                self._send_headers(
                    int(HTTPStatus.OK),
                    "text/markdown; charset=utf-8",
                    len(raw),
                    extra={"Content-Disposition": f'attachment; filename="{safe_fname}-blueprint.md"'},
                )
                if not head_only:
                    self.wfile.write(raw)
                return

            if path == "/api/policy":
                state = bridge.load_state()
                self._send_json(
                    {"ok": True, "policy": state["policy"], "calibration": state["calibration"], "snoozed_entities": state["snoozed_entities"]},
                    head_only=head_only,
                )
                return

            if path == "/api/ledger":
                raw_lim = qs.get("limit", ["40"])[0]
                ev_type = (qs.get("type", [""])[0] or "").strip()
                try:
                    lim = max(1, min(200, int(raw_lim)))
                except ValueError:
                    lim = 40
                entries = bridge.read_ledger(limit=lim, event_type=ev_type)
                self._send_json({"ok": True, "count": len(entries), "type_filter": ev_type or "all", "entries": entries}, head_only=head_only)
                return

            if path == "/metrics":
                raw = ENGINE.render_prometheus_metrics().encode("utf-8")
                self._send_headers(int(HTTPStatus.OK), "text/plain; version=0.0.4; charset=utf-8", len(raw))
                if not head_only:
                    self.wfile.write(raw)
                return

            if path == "/api/state/export":
                include_ledger = qs.get("ledger", ["1"])[0] not in {"0", "false"}
                bundle = bridge.export_state_bundle(include_ledger=include_ledger)
                raw = json.dumps(bundle, ensure_ascii=False, indent=2).encode("utf-8")
                self._send_headers(
                    int(HTTPStatus.OK),
                    "application/json; charset=utf-8",
                    len(raw),
                    extra={"Content-Disposition": 'attachment; filename="zoth-autobot-state-backup.json"'},
                )
                if not head_only:
                    self.wfile.write(raw)
                return

            if path == "/api/analytics":
                refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                self._send_json(ENGINE.build_analytics(force_refresh=refresh, persist_state=False), head_only=head_only)
                return

            if path == "/api/peers":
                refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
                st = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(st.get("policy"))
                ov = ENGINE.build_overview(force_refresh=refresh, persist_state=False)
                self._send_json(peers.aggregate_peer_fleet(ov, pol.peer_urls, force_refresh=refresh), head_only=head_only)
                return

            if path == "/api/alerts":
                raw_lim = qs.get("limit", ["30"])[0]
                sev_f = (qs.get("severity", [""])[0] or "").strip().lower()
                try:
                    lim = max(1, min(64, int(raw_lim)))
                except ValueError:
                    lim = 30
                ENGINE.get_sessions(force_refresh=False, persist_state=False)
                alerts = ENGINE.get_alerts(limit=lim, severity=sev_f)
                self._send_json({
                    "ok": True,
                    "count": len(alerts),
                    "severity_filter": sev_f or "all",
                    "alerts": alerts,
                    "delivery": notify.get_delivery_stats(),
                }, head_only=head_only)
                return

            if path == "/api/doctor":
                check_bridges = qs.get("bridges", ["1"])[0] not in {"0", "false"}
                self._send_json(
                    diagnostics.run_doctor(version=VERSION, check_bridges=check_bridges),
                    head_only=head_only,
                )
                return

            if path.startswith("/api/replay/"):
                sid = urllib.parse.unquote(path[len("/api/replay/"):])
                verdict, snap = ENGINE.get_session_and_snapshot(sid, persist_state=False)
                if snap is None:
                    self._send_json({"ok": False, "error": "session_not_found", "session_id": sid}, HTTPStatus.NOT_FOUND, head_only=head_only)
                    return
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                existing_bots = bridge.get_unified_bots()["bots"]
                cross_rts = (verdict or {}).get("handoff", {}).get("runtimes")
                rep = governor.replay_session_trajectory(
                    snap,
                    policy=pol,
                    existing_bots=existing_bots,
                    cross_agent_runtimes=cross_rts if isinstance(cross_rts, list) and len(cross_rts) >= 2 else None,
                )
                self._send_json(rep, head_only=head_only)
                return

            if path == "/api/calibration":
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                self._send_json(governor.run_calibration_suite(policy=pol), head_only=head_only)
                return

            if path == "/api/events":
                if head_only:
                    self._send_headers(int(HTTPStatus.OK), "text/event-stream; charset=utf-8", 0)
                    return
                self._handle_sse()
                return

            self._serve_static(path, head_only=head_only)
        except Exception as exc:
            sys.stderr.write(f"[zoth-autobot] GET internal_error on {self.path}: {exc}\n")
            self._send_json({"ok": False, "error": "internal_error", "message": "Internal server error"}, HTTPStatus.INTERNAL_SERVER_ERROR, head_only=head_only)

    def do_POST(self) -> None:
        if not self._check_csrf_post():
            return
        try:
            parsed = urllib.parse.urlparse(self.path)
            if "\x00" in parsed.path or "\x00" in urllib.parse.unquote(parsed.path):
                self._send_json({"ok": False, "error": "invalid_path"}, HTTPStatus.BAD_REQUEST)
                return
            path = parsed.path.rstrip("/")
            body = self._read_json_body()

            if path == "/api/state/import":
                merge_flag = bool(body.get("merge_bots", True))
                bundle = body.get("bundle") if isinstance(body.get("bundle"), dict) else body
                res = bridge.import_state_bundle(bundle, merge_bots=merge_flag)
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json(res)
                return

            if path == "/api/policy":
                _, new_pol = bridge.update_policy(body)
                bridge.append_ledger({"event": "POLICY_UPDATED", "policy": new_pol})
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json({"ok": True, "policy": new_pol})
                return

            if path == "/api/evaluate":
                state = bridge.load_state()
                raw_pol = body.get("policy")
                if raw_pol is not None and not isinstance(raw_pol, dict):
                    raise _BadRequestError("policy must be an object")
                pol = governor.GovernorPolicy.from_dict(raw_pol or state.get("policy"))
                snap = context_monitor.build_synthetic_snapshot(body)
                use_live_bots = bool(body.get("use_live_bots", True))
                raw_bots = body.get("existing_bots")
                if raw_bots is not None and not isinstance(raw_bots, list):
                    raise _BadRequestError("existing_bots must be a list")
                existing_bots = [b for b in (raw_bots or []) if isinstance(b, dict)]
                if use_live_bots and not existing_bots:
                    existing_bots = bridge.get_unified_bots()["bots"]
                raw_dwell = body.get("dwell_ticks")
                dwell = int(raw_dwell) if raw_dwell is not None and not isinstance(raw_dwell, bool) else pol.min_dwell_ticks
                raw_rec = body.get("recurrence_count")
                rec_n = max(1, int(raw_rec)) if raw_rec is not None and not isinstance(raw_rec, bool) else 1
                cross_rts = body.get("cross_agent_runtimes") if isinstance(body.get("cross_agent_runtimes"), list) else None
                verdict = governor.evaluate_session(
                    snap,
                    existing_bots=existing_bots,
                    policy=pol,
                    session_memory={"decision": "INCUBATING", "dwell_ticks": dwell, "dominant_entity": synthesizer.strict_slugify(snap.dominant_entity)} if snap.dominant_entity else {},
                    recurrence_count=rec_n,
                    cross_agent_runtimes=cross_rts,
                )
                self._send_json({"ok": True, "verdict": verdict})
                return

            if path == "/api/simulate/session":
                state = bridge.load_state()
                base_pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                use_live_bots = bool(body.get("use_live_bots", True))
                raw_bots = body.get("existing_bots")
                if raw_bots is not None and not isinstance(raw_bots, list):
                    raise _BadRequestError("existing_bots must be a list")
                existing_bots = [b for b in (raw_bots or []) if isinstance(b, dict)]
                if use_live_bots and not existing_bots:
                    existing_bots = bridge.get_unified_bots()["bots"]
                sim_result = governor.simulate_session_profile(
                    body,
                    existing_bots=existing_bots,
                    base_policy=base_pol,
                )
                self._send_json(sim_result)
                return

            if path == "/api/simulate/sweep":
                state = bridge.load_state()
                base_pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                use_live_bots = bool(body.get("use_live_bots", False))
                raw_bots = body.get("existing_bots")
                if raw_bots is not None and not isinstance(raw_bots, list):
                    raise _BadRequestError("existing_bots must be a list")
                existing_bots = [b for b in (raw_bots or []) if isinstance(b, dict)]
                if use_live_bots and not existing_bots:
                    existing_bots = bridge.get_unified_bots()["bots"]
                sweep_result = governor.sweep_threshold_sensitivity(
                    body,
                    existing_bots=existing_bots,
                    base_policy=base_pol,
                )
                self._send_json(sweep_result)
                return

            if path == "/api/forge":
                session_id = str(body.get("session_id") or "").strip()
                blueprint = body.get("blueprint") if isinstance(body.get("blueprint"), dict) else None
                action = str(body.get("action") or "").strip().upper()
                evolution_delta = body.get("evolution_delta") if isinstance(body.get("evolution_delta"), list) else None
                verdict = ENGINE.get_session(session_id) if session_id else None

                if not blueprint and verdict and isinstance(verdict.get("blueprint"), dict):
                    blueprint = verdict["blueprint"]
                if not action:
                    action = "EVOLVE_BOT" if (verdict and verdict.get("decision") == "EVOLVE_BOT") else "FORGE_BOT"
                if action not in {"FORGE_BOT", "EVOLVE_BOT"}:
                    raise _BadRequestError("action must be FORGE_BOT or EVOLVE_BOT")
                if evolution_delta is None and verdict:
                    evolution_delta = verdict.get("evolution_delta") or []

                if not blueprint:
                    self._send_json(
                        {"ok": False, "error": "missing_blueprint", "message": "Provide a valid session_id with a detected project or an explicit blueprint object"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return

                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                if verdict and verdict.get("decision") in {"HOLD_OBSERVE", "INCUBATING"} and bool(body.get("calibrate_underbot", False)):
                    bridge.record_operator_feedback(
                        "force_underbot",
                        entity=verdict["focus"].get("dominant_entity") or "",
                        session_id=session_id,
                        note="Operator manually forged session before threshold",
                    )

                res = bridge.forge_or_evolve_bot(
                    blueprint,
                    action=action,
                    session_id=session_id,
                    evolution_delta=evolution_delta,
                    sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                )
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json(res, HTTPStatus.CREATED if action == "FORGE_BOT" else HTTPStatus.OK)
                return

            if path == "/api/feedback":
                fb_type = str(body.get("feedback_type") or "").strip()
                raw_snooze = body.get("snooze_minutes", 120)
                if raw_snooze is None or isinstance(raw_snooze, bool):
                    snooze_mins = 120
                else:
                    try:
                        snooze_mins = int(raw_snooze)
                    except (TypeError, ValueError) as exc:
                        raise _BadRequestError("snooze_minutes must be an integer") from exc
                res = bridge.record_operator_feedback(
                    fb_type,
                    entity=str(body.get("entity") or ""),
                    session_id=str(body.get("session_id") or ""),
                    snooze_minutes=snooze_mins,
                    note=str(body.get("note") or ""),
                )
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json(res)
                return

            if path == "/api/fleet/merge":
                keep_id = str(body.get("keep_id") or "").strip()
                absorb_id = str(body.get("absorb_id") or "").strip()
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                sync_flag = bool(body.get("sync_to_bot_os", pol.sync_to_bot_os))
                try:
                    res = bridge.consolidate_duplicate_bots(keep_id, absorb_id, sync_to_bot_os=sync_flag)
                    ENGINE.scan_and_evaluate(allow_autonomous=False)
                    self._send_json(res)
                except KeyError as exc:
                    self._send_json({"ok": False, "error": "bot_not_found", "message": str(exc)}, HTTPStatus.NOT_FOUND)
                return

            if path == "/api/alerts/clear":
                cleared = ENGINE.clear_alerts()
                self._send_json({"ok": True, "cleared": cleared, "remaining": 0})
                return

            if path == "/api/alerts/test-webhook":
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                target_url = str(body.get("webhook_url") if "webhook_url" in body else pol.webhook_url).strip()
                if not target_url:
                    self._send_json(
                        {"ok": False, "error": "webhook_url_empty", "message": "Configure a loopback/LAN/Tailscale webhook URL first"},
                        HTTPStatus.BAD_REQUEST,
                    )
                    return
                ok_url, err_url = notify.validate_webhook_url(target_url)
                if not ok_url:
                    self._send_json({"ok": False, "error": "invalid_webhook_url", "message": err_url}, HTTPStatus.BAD_REQUEST)
                    return
                test_alert = {
                    "id": f"al_test_{int(time.time() * 1000)}",
                    "ts": round(time.time(), 2),
                    "severity": "critical",
                    "kind": "WEBHOOK_TEST",
                    "session_id": "zoth-autobot:self-test",
                    "runtime": "agy",
                    "entity": "zoth-autobot",
                    "decision": "FORGE_BOT",
                    "fill_pct": 72.0,
                    "score": 0.85,
                    "message": f"Zoth AutoBot v{VERSION} signed sovereign webhook verification probe",
                }
                secret_val = str(body.get("secret") or "").strip()
                res = notify.send_webhook_sync(target_url, test_alert, secret=secret_val, version=VERSION)
                bridge.append_ledger({
                    "event": "WEBHOOK_TEST",
                    "type": "webhook_test",
                    "ok": bool(res.get("ok")),
                    "status": res.get("status", 0),
                    "signed": bool(res.get("signed")),
                    "latency_ms": res.get("latency_ms", 0.0),
                })
                self._send_json({**res, "delivery": notify.get_delivery_stats()})
                return

            if path == "/api/peers/probe":
                raw_peer = str(body.get("peer_url") or "").strip()
                if not raw_peer:
                    self._send_json({"ok": False, "error": "peer_url_empty", "message": "peer_url is required"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    norm_peer = peers.normalize_peer_url(raw_peer)
                except ValueError as exc:
                    self._send_json({"ok": False, "error": "invalid_peer_url", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
                    return
                node = peers.probe_peer(norm_peer, use_cache=False)
                self._send_json({"ok": bool(node.get("online")), "node": node})
                return

            if path == "/api/bots/create":
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                res = bridge.create_custom_bot(
                    body,
                    sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                    source_label="bot_builder_ui",
                )
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json(res, HTTPStatus.CREATED)
                return

            if path == "/api/bots/import":
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                bundle = body.get("bundle") if isinstance(body.get("bundle"), dict) else body
                res = bridge.import_bot_bundle(
                    bundle,
                    sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                )
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json(res, HTTPStatus.CREATED)
                return

            if path == "/api/bots/trash/empty":
                res = bridge.empty_trash()
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json(res)
                return

            if path.startswith("/api/bots/") and path.endswith("/clone"):
                raw_bid = urllib.parse.unquote(path[len("/api/bots/"):-len("/clone")]).strip("/")
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                try:
                    res = bridge.clone_bot(
                        raw_bid,
                        new_name=str(body.get("name") or body.get("new_name") or ""),
                        project_path=str(body.get("project_path") or body.get("workspace_path") or ""),
                        sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                    )
                    ENGINE.scan_and_evaluate(allow_autonomous=False)
                    self._send_json(res, HTTPStatus.CREATED)
                except KeyError as exc:
                    self._send_json({"ok": False, "error": "bot_not_found", "message": str(exc)}, HTTPStatus.NOT_FOUND)
                return

            if path.startswith("/api/bots/") and path.endswith("/update"):
                raw_bid = urllib.parse.unquote(path[len("/api/bots/"):-len("/update")]).strip("/")
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                try:
                    res = bridge.update_bot(
                        raw_bid,
                        body,
                        sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                    )
                    ENGINE.scan_and_evaluate(allow_autonomous=False)
                    self._send_json(res)
                except KeyError as exc:
                    self._send_json({"ok": False, "error": "bot_not_found", "message": str(exc)}, HTTPStatus.NOT_FOUND)
                return

            if path.startswith("/api/bots/") and path.endswith("/delete"):
                raw_bid = urllib.parse.unquote(path[len("/api/bots/"):-len("/delete")]).strip("/")
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                try:
                    res = bridge.delete_bot(
                        raw_bid,
                        reason=str(body.get("reason") or ""),
                        sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                        hard_delete=bool(body.get("hard_delete", False)),
                    )
                    ENGINE.scan_and_evaluate(allow_autonomous=False)
                    self._send_json(res)
                except KeyError as exc:
                    self._send_json({"ok": False, "error": "bot_not_found", "message": str(exc)}, HTTPStatus.NOT_FOUND)
                return

            if path.startswith("/api/bots/") and path.endswith("/restore"):
                raw_bid = urllib.parse.unquote(path[len("/api/bots/"):-len("/restore")]).strip("/")
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                try:
                    res = bridge.restore_bot(
                        raw_bid,
                        sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                    )
                    ENGINE.scan_and_evaluate(allow_autonomous=False)
                    self._send_json(res)
                except KeyError as exc:
                    self._send_json({"ok": False, "error": "deleted_bot_not_found", "message": str(exc)}, HTTPStatus.NOT_FOUND)
                return

            if path == "/api/route":
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                existing = bridge.get_unified_bots(state=state)["bots"]
                raw_tc = body.get("turn_count")
                raw_mc = body.get("mutation_count")
                tc = max(1, min(50, int(3 if raw_tc is None or isinstance(raw_tc, bool) else raw_tc)))
                mc = max(0, min(50, int(2 if raw_mc is None or isinstance(raw_mc, bool) else raw_mc)))
                routed = governor.route_prompt_to_bot(
                    str(body.get("prompt") or ""),
                    workspace_path=str(body.get("workspace_path") or body.get("cwd") or ""),
                    runtime=str(body.get("runtime") or "agy"),
                    existing_bots=existing,
                    policy=pol,
                    turn_count=tc,
                    mutation_count=mc,
                )
                if (
                    bool(body.get("record_usage", True))
                    and routed.get("matched_bot")
                    and routed.get("action") in {"USE_EXISTING_BOT", "EVOLVE_EXISTING_BOT"}
                ):
                    mb = routed["matched_bot"]
                    bridge.record_bot_route_event(
                        str(mb.get("id") or ""),
                        bot_name=str(mb.get("name") or ""),
                        runtime=str(routed.get("runtime") or "agy"),
                        prompt_preview=str(body.get("prompt") or ""),
                        workspace_path=str(body.get("workspace_path") or body.get("cwd") or ""),
                        score=float(routed.get("confidence") or 0.0),
                    )
                self._send_json(routed)
                return

            if path == "/api/backfill":
                state = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(state.get("policy"))
                do_apply = bool(body.get("apply", False))
                raw_slugs = body.get("selected_slugs")
                sel_slugs = [str(x)[:80] for x in raw_slugs[:200]] if isinstance(raw_slugs, list) else None

                def _safe_bf_int(key: str, default: int, lo: int, hi: int) -> int:
                    v = body.get(key)
                    if v is None or isinstance(v, bool):
                        return default
                    return max(lo, min(hi, int(v)))

                res = backfill.run_corpus_backfill(
                    agy_limit=_safe_bf_int("agy_limit", 250, 0, 1500),
                    hermes_limit=_safe_bf_int("hermes_limit", 400, 0, 4000),
                    muse_limit=_safe_bf_int("muse_limit", 150, 0, 500),
                    max_age_days=_safe_bf_int("max_age_days", 90, 0, 3650),
                    min_sessions=_safe_bf_int("min_sessions", 1, 1, 10),
                    min_mutations=_safe_bf_int("min_mutations", 2, 0, 20),
                    require_existing_workspace=bool(body.get("require_existing_workspace", body.get("require_workspace", False))),
                    apply=do_apply,
                    selected_slugs=sel_slugs,
                    sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                )
                if do_apply:
                    ENGINE.scan_and_evaluate(allow_autonomous=False, force_bot_sync=True)
                self._send_json(res)
                return

            if path == "/api/integrations/install":
                raw_rts = body.get("runtimes")
                rts = [str(x) for x in raw_rts] if isinstance(raw_rts, list) else None
                res = runtime_integrator.install_runtime_integrations(
                    runtimes=rts,
                    dry_run=bool(body.get("dry_run", False)),
                )
                self._send_json(res)
                return

            if path == "/api/scan":
                allow_auto = bool(body.get("allow_autonomous", False))
                verdicts = ENGINE.scan_and_evaluate(allow_autonomous=allow_auto)
                self._send_json({"ok": True, "count": len(verdicts), "sessions": verdicts})
                return

            self._send_json({"ok": False, "error": "not_found", "path": path}, HTTPStatus.NOT_FOUND)
        except _PayloadTooLargeError as exc:
            self._send_json({"ok": False, "error": "payload_too_large", "message": str(exc)}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        except (_BadRequestError, ValueError, TypeError) as exc:
            self._send_json({"ok": False, "error": "bad_request", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            sys.stderr.write(f"[zoth-autobot] POST internal_error on {self.path}: {exc}\n")
            self._send_json({"ok": False, "error": "internal_error", "message": "Internal server error"}, HTTPStatus.INTERNAL_SERVER_ERROR)


def create_server(host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> QuietThreadingHTTPServer:
    return QuietThreadingHTTPServer((host, port), AutoBotHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Zoth AutoBot — Context-Window Autonomous Bot Governor Server")
    parser.add_argument("--host", default=os.environ.get("ZOTH_AUTOBOT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("ZOTH_AUTOBOT_PORT", str(DEFAULT_PORT))))
    parser.add_argument("--interval", type=float, default=6.0, help="Background context scan interval seconds (>= 1.0)")
    args = parser.parse_args()

    safe_interval = max(1.0, float(args.interval or 6.0))
    os.environ["ZOTH_AUTOBOT_PORT"] = str(args.port)
    httpd = create_server(args.host, args.port)
    ENGINE.start_watcher(interval_sec=safe_interval)

    def _graceful_stop(signum: int, _frame: Any) -> None:
        ENGINE.stop_watcher()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    try:
        signal.signal(signal.SIGTERM, _graceful_stop)
    except Exception:
        pass

    sys.stderr.write(f"Zoth AutoBot v{VERSION} listening on http://{args.host}:{args.port}\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ENGINE.stop_watcher()
        httpd.server_close()


if __name__ == "__main__":
    main()
