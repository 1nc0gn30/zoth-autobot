#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.4.0 — Python CLI (HTTP daemon client + offline --local mode).

Supports inspecting live AGY, Hermes, and Meta Muse Code sessions, cross-agent
handoffs, Chronicle Vault continuity recall, rolling Compaction Horizon timelines,
interactive Live Governor simulations, calibration proofs, fleet hygiene, policy
updates, forging, and blueprint export from either the live :8192 daemon or
directly offline (--local) without mutating governor_state.json on read-only queries.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import bridge
import diagnostics
import governor
import lifecycle
import mcp_server
import notify
import peers
import server as autobot_server
import synthesizer

_VALUE_TAKING_OPTIONS = frozenset({
    "--runtime", "--project", "--limit", "--prompt", "--fill", "--turns",
    "--mutations", "--errors", "--dwell", "--recurrence", "--compactions",
    "--prev-decision", "--recent-spawns", "--spawn-threshold", "--rescue-fill",
    "--type", "--iterations", "--out", "--severity", "--interval", "--count",
    "--probe",
})


def _http_call(base_url: str, path: str, *, method: str = "GET", body: dict[str, Any] | None = None) -> tuple[int, str]:
    full_url = f"{base_url.rstrip('/')}{path}"
    parsed = urllib.parse.urlparse(full_url)
    if parsed.scheme not in {"http", "https"}:
        return 0, json.dumps({"ok": False, "error": "disallowed_url_scheme", "scheme": parsed.scheme})
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(full_url, data=data, headers=headers, method=method)
    try:
        # Scheme strictly validated as http/https above (bounded 4 MiB read)
        with urllib.request.urlopen(req, timeout=8.0) as resp:  # nosec B310
            return resp.status, resp.read(4_194_304).decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(1_048_576).decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        reason = getattr(exc, "reason", None) or exc
        return 0, json.dumps(
            {
                "ok": False,
                "error": "daemon_unreachable",
                "url": base_url,
                "detail": str(reason),
                "hint": "Pass --local for offline execution or start the daemon via 'systemctl --user start zoth-autobot.service'.",
            },
            indent=2,
        )


def _hoist_global_flags(argv: list[str]) -> list[str]:
    """Allow --local, --json, and --url before or after the subcommand without eating option values or args after `--`."""
    front: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok == "--":
            rest.extend(argv[i:])
            break
        if tok in _VALUE_TAKING_OPTIONS and i + 1 < len(argv):
            rest.extend([tok, argv[i + 1]])
            i += 2
            continue
        if tok in {"--local", "--json", "--table"}:
            front.append(tok)
            i += 1
        elif tok == "--url" and i + 1 < len(argv):
            front.extend([tok, argv[i + 1]])
            i += 2
        elif tok.startswith("--url="):
            front.append(tok)
            i += 1
        else:
            rest.append(tok)
            i += 1
    return front + rest


def _bar(pct: float, width: int = 10) -> str:
    clamped = max(0.0, min(100.0, float(pct or 0.0)))
    filled = int(round((clamped / 100.0) * width))
    return "[" + ("#" * filled) + ("-" * (width - filled)) + "]"


def _format_table(cmd: str, payload: dict[str, Any]) -> str:
    """Render a zero-dependency human-readable aligned terminal table for CLI commands."""
    if not isinstance(payload, dict) or not payload.get("ok", True):
        return json.dumps(payload, indent=2)

    if cmd == "scan":
        sessions = payload.get("sessions") or []
        lines = [
            f"ZOTH AUTOBOT SCAN ({len(sessions)} windows)",
            f"{'RUNTIME':8s} {'FILL':18s} {'SCORE':6s} {'DECISION':15s} {'FOCUS':20s} TITLE",
            "-" * 96,
        ]
        for s in sessions:
            cw = s.get("context_window") or {}
            fp = float(cw.get("fill_pct") or 0.0)
            rt = str(s.get("runtime") or "").upper()[:7]
            dec = str(s.get("decision") or "")[:14]
            ent = str((s.get("focus") or {}).get("dominant_entity") or "general")[:19]
            ttl = str(s.get("title") or "").replace("\n", " ")[:36]
            lines.append(f"{rt:8s} {_bar(fp)} {fp:4.0f}%  {float(s.get('composite_score') or 0.0):5.2f}  {dec:15s} {ent:20s} {ttl}")
        return "\n".join(lines)

    if cmd == "doctor":
        lines = [
            f"ZOTH AUTOBOT DOCTOR v{payload.get('version', '')} — {payload.get('status')} ({payload.get('passed')}/{payload.get('total')} PASS, {payload.get('rss_mb')} MB RSS)",
            f"{'STATUS':8s} {'CHECK':36s} DETAIL",
            "-" * 96,
        ]
        for c in payload.get("checks") or []:
            lines.append(f"{str(c.get('status') or '').upper():8s} {str(c.get('label') or '')[:35]:36s} {c.get('detail', '')}")
        return "\n".join(lines)

    if cmd == "timeline":
        lines = [
            f"COMPACTION HORIZON TIMELINE (Burn: {payload.get('fleet_burn_tok_per_min', 0)} tok/min, Rescue >= {payload.get('rescue_threshold_pct', 68)}%)",
            f"{'RUNTIME':10s} {'STATUS':10s} {'MAX FILL':18s} {'BURN/MIN':11s} {'ETA':10s} TOP SESSION",
            "-" * 96,
        ]
        for r in payload.get("runtimes") or []:
            fp = float(r.get("max_fill_pct") or 0.0)
            eta = f"{r['soonest_eta_min']}m" if r.get("soonest_eta_min") is not None else "stable"
            lines.append(
                f"{str(r.get('runtime') or '').upper():10s} {str(r.get('status') or ''):10s} "
                f"{_bar(fp)} {fp:4.0f}%  {float(r.get('burn_tok_per_min') or 0.0):8.0f}t/m {eta:10s} "
                f"{str(r.get('top_session_title') or '')[:32]}"
            )
        return "\n".join(lines)

    if cmd == "alerts":
        alerts = payload.get("alerts") or []
        lines = [f"EQUILIBRIUM TRANSITION ALERTS ({len(alerts)})", f"{'SEVERITY':10s} {'KIND':23s} {'RUNTIME':8s} MESSAGE", "-" * 96]
        if not alerts:
            lines.append("(no transition alerts recorded yet)")
        for a in alerts:
            lines.append(
                f"{str(a.get('severity') or '').upper():10s} {str(a.get('kind') or '')[:22]:23s} "
                f"{str(a.get('runtime') or '').upper():8s} {a.get('message', '')}"
            )
        return "\n".join(lines)

    if cmd == "bots":
        bots = payload.get("bots") or []
        lines = [f"UNIFIED BOT REGISTRY ({len(bots)} bots · Bot OS {'ONLINE' if payload.get('bot_os_online') else 'STANDBY'})", f"{'ID':24s} {'SOURCE':14s} {'MEM':5s} NAME", "-" * 80]
        for b in bots:
            mems = len(b.get("pinned_memories") or []) if isinstance(b.get("pinned_memories"), list) else int(b.get("memory_count") or 0)
            lines.append(f"{str(b.get('id') or '')[:23]:24s} {str(b.get('source') or '')[:13]:14s} {mems:<5d} {b.get('name', '')}")
        return "\n".join(lines)

    if cmd == "peers":
        nodes = payload.get("nodes") or []
        lines = [
            f"SOVEREIGN PEER FLEET ({payload.get('online_nodes', 0)}/{payload.get('total_nodes', 0)} nodes online · {payload.get('fleet_sessions', 0)} windows · {payload.get('fleet_forge_ready', 0)} forge-ready)",
            f"{'HOST':28s} {'STATE':8s} {'VER':7s} {'MODE':10s} {'WIN':4s} {'LIVE':4s} {'FORGE':5s} {'LATENCY':9s} DETAIL",
            "-" * 96,
        ]
        for n in nodes:
            st_txt = "ONLINE" if n.get("online") else "OFFLINE"
            lat_txt = f"{float(n.get('latency_ms') or 0.0):.1f}ms" if not n.get("is_local") else "local"
            det = n.get("error") or f"AGY:{(n.get('runtimes') or {}).get('agy', 0)} HERMES:{(n.get('runtimes') or {}).get('hermes', 0)} MUSE:{(n.get('runtimes') or {}).get('muse', 0)}"
            lines.append(
                f"{str(n.get('host') or '')[:27]:28s} {st_txt:8s} {str(n.get('version') or '-'):7s} {str(n.get('mode') or '-'):10s} "
                f"{int(n.get('sessions') or 0):<4d} {int(n.get('active') or 0):<4d} {int(n.get('forge_ready') or 0):<5d} {lat_txt:9s} {det}"
            )
        return "\n".join(lines)

    if cmd == "handoffs":
        hos = payload.get("handoffs") or []
        lines = [f"CROSS-AGENT HANDOFFS ({len(hos)} · Vault {'ONLINE' if payload.get('vault_online') else 'STANDBY'})", f"{'ENTITY':22s} {'RUNTIMES':18s} {'URGENCY':10s} ACTION", "-" * 80]
        if not hos:
            lines.append("(zero active cross-agent handoff clusters)")
        for h in hos:
            rts = "<->".join(str(r).upper() for r in (h.get("runtimes") or []))
            lines.append(f"{str(h.get('entity') or '')[:21]:22s} {rts[:17]:18s} {str(h.get('urgency') or ''):10s} {h.get('recommended_action', '')}")
        return "\n".join(lines)

    return json.dumps(payload, indent=2)


def _emit_output(cmd: str, raw_or_obj: Any, *, table: bool = False) -> None:
    if isinstance(raw_or_obj, str):
        if table:
            try:
                parsed = json.loads(raw_or_obj)
                if isinstance(parsed, dict):
                    print(_format_table(cmd, parsed))
                    return
            except Exception:
                pass
        print(raw_or_obj)
        return
    if table and isinstance(raw_or_obj, dict):
        print(_format_table(cmd, raw_or_obj))
        return
    print(json.dumps(raw_or_obj, indent=2))


def _build_sim_payload(args: argparse.Namespace) -> dict[str, Any]:
    raw_fill = float(args.fill)
    fill_ratio = raw_fill / 100.0 if raw_fill > 1.0 else raw_fill
    payload: dict[str, Any] = {
        "prompt": args.prompt,
        "runtime": args.runtime,
        "context_fill_ratio": max(0.0, min(1.0, fill_ratio)),
        "turn_count": int(args.turns),
        "mutation_count": int(args.mutations),
        "error_count": int(args.errors),
        "dwell_ticks": int(args.dwell),
        "recurrence_count": int(args.recurrence),
        "compaction_count": int(args.compactions),
        "prev_decision": args.prev_decision,
        "is_subagent": bool(args.subagent),
        "explicit_bot_request": bool(args.explicit_request),
        "recent_spawns_in_hour": int(args.recent_spawns),
        "use_live_bots": not bool(args.no_live_bots),
    }
    if args.handoff:
        payload["cross_agent_runtimes"] = ["agy", "muse"] if args.runtime == "muse" else [args.runtime, "muse"]
    overrides: dict[str, Any] = {}
    if args.spawn_threshold is not None:
        overrides["spawn_threshold"] = float(args.spawn_threshold)
    if args.rescue_fill is not None:
        rf = float(args.rescue_fill)
        overrides["pre_compaction_fill"] = rf / 100.0 if rf > 1.0 else rf
    if overrides:
        payload["policy_overrides"] = overrides
    return payload


def run_cli(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    norm_argv = _hoist_global_flags(raw_argv)

    parser = argparse.ArgumentParser(
        prog="zoth-autobot",
        description=f"Zoth AutoBot v{autobot_server.VERSION} — AGY, Hermes & Meta Muse Code Context-Window Governor CLI",
    )
    parser.add_argument(
        "--url",
        default=f"http://{os.environ.get('ZOTH_AUTOBOT_HOST', '127.0.0.1')}:{os.environ.get('ZOTH_AUTOBOT_PORT', '8192')}",
        help="Governor daemon base URL",
    )
    parser.add_argument("--local", action="store_true", help="Run directly in-process without contacting HTTP daemon")
    parser.add_argument("--json", action="store_true", help="Force JSON output (including export)")
    parser.add_argument("--table", action="store_true", help="Render human-readable aligned terminal table (scan, doctor, timeline, alerts, bots, handoffs)")

    sub = parser.add_subparsers(dest="command")
    sub.add_parser("status", help="Query governor daemon health")

    p_scan = sub.add_parser("scan", aliases=["sessions"], help="Scan & evaluate live AGY, Hermes & Muse sessions")
    p_scan.add_argument("--runtime", choices=["all", "agy", "hermes", "muse"], default="all")

    sub.add_parser("handoffs", help="List active cross-agent handoff clusters (AGY <-> Hermes <-> Muse)")

    p_cont = sub.add_parser("continuity", help="Recall Chronicle Vault (:8161) open loops & breakage warnings for a project")
    p_cont.add_argument("query", nargs="?", default="", help="Project name, repo slug, or search query")
    p_cont.add_argument("--project", default="", help="Optional exact Chronicle Vault project slug")
    p_cont.add_argument("--refresh", action="store_true", help="Bypass TTL cache")

    p_tl = sub.add_parser("timeline", help="Inspect rolling Compaction Horizon Timeline & Burn-Rate across runtimes")
    p_tl.add_argument("--runtime", choices=["all", "agy", "hermes", "muse"], default="all")
    p_tl.add_argument("--limit", type=int, default=24)
    p_tl.add_argument("--include-subagents", action="store_true")

    p_sim = sub.add_parser("simulate", help="Run an interactive What-If session profile through the 5-axis Governor")
    p_sim.add_argument(
        "--prompt",
        default="Upgrade Unity combat AI steering and GLSL water shaders in ~/NullAITech/war-of-zoth with verified 60fps benchmarks",
        help="Simulated prompt / transcript excerpt",
    )
    p_sim.add_argument("--runtime", choices=["agy", "hermes", "muse"], default="agy")
    p_sim.add_argument("--fill", type=float, default=0.38, help="Context fill ratio (0.0-1.0) or percentage (2-100)")
    p_sim.add_argument("--turns", type=int, default=5)
    p_sim.add_argument("--mutations", type=int, default=4)
    p_sim.add_argument("--errors", type=int, default=1)
    p_sim.add_argument("--dwell", type=int, default=2)
    p_sim.add_argument("--recurrence", type=int, default=1)
    p_sim.add_argument("--compactions", type=int, default=0)
    p_sim.add_argument("--prev-decision", choices=["HOLD_OBSERVE", "INCUBATING", "FORGE_BOT"], default="HOLD_OBSERVE")
    p_sim.add_argument("--handoff", action="store_true", help="Simulate cross-agent handoff (AGY <-> Muse)")
    p_sim.add_argument("--subagent", action="store_true", help="Simulate worker subagent session")
    p_sim.add_argument("--explicit-request", action="store_true", help="Simulate explicit user bot creation request")
    p_sim.add_argument("--recent-spawns", type=int, default=0, help="Simulate prior auto-spawns in the last hour")
    p_sim.add_argument("--spawn-threshold", type=float, default=None, help="What-If override for spawn_threshold")
    p_sim.add_argument("--rescue-fill", type=float, default=None, help="What-If override for pre_compaction_fill")
    p_sim.add_argument("--no-live-bots", action="store_true", help="Ignore existing fleet bots during simulation")

    sub.add_parser("overview", help="Full governor overview snapshot")
    sub.add_parser("calibration", aliases=["prove"], help="Run 9-scenario Over-Bot / Under-Bot / Muse / Handoff proof suite")
    sub.add_parser("audit", help="Run bot fleet hygiene & duplicate audit")
    sub.add_parser("bots", help="List unified bots")
    p_led = sub.add_parser("ledger", help="Show decision & calibration audit ledger")
    p_led.add_argument("--type", dest="event_type", default="", help="Optional event type filter (e.g. forge, feedback, policy, merge)")
    p_led.add_argument("--limit", type=int, default=40, help="Max ledger entries to return (default: 40)")

    p_doc = sub.add_parser("doctor", help="Run operational self-diagnostics across storage, AGY/Hermes/Muse, proofs, bridges & CLI wrappers")
    p_doc.add_argument("--no-bridges", action="store_true", help="Skip live HTTP probes to :8190 and :8161")

    p_bench = sub.add_parser("benchmark", help="Run repeatable cold, warm, incremental-append & calibration latency benchmark")
    p_bench.add_argument("--iterations", type=int, default=3, help="Warm scan iterations to average (default: 3)")

    p_rep = sub.add_parser("replay", help="Chronologically replay a live session's equilibrium trajectory step-by-step")
    p_rep.add_argument("session_id")

    p_swp = sub.add_parser("sweep", help="Sweep context fill (5%..95%) and spawn threshold sensitivity for a profile")
    p_swp.add_argument(
        "--prompt",
        default="Upgrade Unity combat AI steering and GLSL water shaders in ~/NullAITech/war-of-zoth with verified 60fps benchmarks",
        help="Simulated prompt / transcript excerpt",
    )
    p_swp.add_argument("--runtime", choices=["agy", "hermes", "muse"], default="agy")
    p_swp.add_argument("--fill", type=float, default=0.38)
    p_swp.add_argument("--turns", type=int, default=5)
    p_swp.add_argument("--mutations", type=int, default=4)
    p_swp.add_argument("--errors", type=int, default=1)
    p_swp.add_argument("--dwell", type=int, default=2)
    p_swp.add_argument("--recurrence", type=int, default=1)
    p_swp.add_argument("--compactions", type=int, default=0)
    p_swp.add_argument("--prev-decision", choices=["HOLD_OBSERVE", "INCUBATING", "FORGE_BOT"], default="HOLD_OBSERVE")
    p_swp.add_argument("--handoff", action="store_true")
    p_swp.add_argument("--subagent", action="store_true")
    p_swp.add_argument("--explicit-request", action="store_true")
    p_swp.add_argument("--recent-spawns", type=int, default=0)
    p_swp.add_argument("--spawn-threshold", type=float, default=None)
    p_swp.add_argument("--rescue-fill", type=float, default=None)
    p_swp.add_argument("--no-live-bots", action="store_true")

    p_pol = sub.add_parser("policy", help="Show or switch governor operating mode")
    p_pol.add_argument("mode", nargs="?", choices=["observe", "copilot", "autonomous"])

    p_forge = sub.add_parser("forge", help="Forge or evolve a bot from a session_id")
    p_forge.add_argument("session_id")

    p_exp = sub.add_parser("export", help="Export blueprint for a session")
    p_exp.add_argument("session_id")
    p_exp.add_argument("format", nargs="?", choices=["md", "json"], default="md")

    p_brief = sub.add_parser("brief", help="Generate a sanitized, secret-redacted Context Handoff Brief (Markdown or JSON)")
    p_brief.add_argument("session_id", help="Session ID to compile a handoff brief for (e.g. agy:..., hermes:..., muse:...)")
    p_brief.add_argument("--md", action="store_true", help="Emit ready-to-paste Markdown (default unless --json is set)")
    p_brief.add_argument("--no-vault", action="store_true", help="Skip Chronicle Vault (:8161) continuity lookup")

    p_bak = sub.add_parser("backup", help="Export portable governor state snapshot (policy, calibration, snoozes, local bots)")
    p_bak.add_argument("--out", default="", help="Optional output file path (prints JSON to stdout when omitted)")
    p_bak.add_argument("--no-ledger", action="store_true", help="Exclude ledger tail from backup bundle")

    p_rst = sub.add_parser("restore", help="Validate and restore a portable governor state backup JSON file")
    p_rst.add_argument("file", help="Path to JSON backup bundle exported by `zoth-autobot backup`")
    p_rst.add_argument("--replace-bots", action="store_true", help="Replace local_bots catalog instead of merging")

    sub.add_parser("metrics", help="Print Prometheus/OpenMetrics 0.0.4 telemetry exposition")
    sub.add_parser("analytics", help="Show equilibrium block rates, operator precision, runtime & archetype distribution")

    p_al = sub.add_parser("alerts", help="Show recent equilibrium state-transition alerts (rescue / forge promotions)")
    p_al.add_argument("--limit", type=int, default=20, help="Max alerts to display (default: 20)")
    p_al.add_argument("--severity", choices=["", "critical", "high"], default="", help="Optional severity filter")
    p_al.add_argument("--test-webhook", nargs="?", const="__POLICY__", default=None, help="Send a signed test alert to the configured or supplied local/Tailscale webhook URL")

    p_w = sub.add_parser("watch", help="Live terminal monitor polling context windows and printing transition alerts")
    p_w.add_argument("--interval", type=float, default=3.0, help="Refresh interval in seconds (default: 3.0)")
    p_w.add_argument("--count", type=int, default=0, help="Number of ticks before exiting (0 = continuous until Ctrl+C)")
    p_w.add_argument("--runtime", choices=["all", "agy", "hermes", "muse"], default="all")

    p_peers = sub.add_parser("peers", help="Aggregate multi-host Tailscale/LAN Zoth AutoBot peers or probe a peer URL")
    p_peers.add_argument("--refresh", action="store_true", help="Bypass 15s peer cache")
    p_peers.add_argument("--probe", default="", help="Probe a single candidate peer URL (loopback/LAN/Tailscale only)")

    sub.add_parser("mcp", help="Run JSON-RPC 2.0 stdio MCP server")

    args = parser.parse_args(norm_argv)
    cmd = args.command or "status"
    if cmd == "sessions":
        cmd = "scan"
    elif cmd == "prove":
        cmd = "calibration"

    if cmd == "mcp":
        mcp_server.main()
        return 0

    if cmd == "benchmark":
        res = diagnostics.run_benchmark(iterations=args.iterations, version=autobot_server.VERSION)
        print(json.dumps(res, indent=2))
        return 0

    if args.local:
        state = bridge.load_state()
        pol = governor.GovernorPolicy.from_dict(state.get("policy"))
        if cmd == "status":
            print(
                json.dumps(
                    {
                        "ok": True,
                        "status": "ok",
                        "service": "zoth-autobot",
                        "version": autobot_server.VERSION,
                        "mode": pol.mode,
                        "spawn_threshold": pol.spawn_threshold,
                        "local": True,
                    },
                    indent=2,
                )
            )
            return 0
        if cmd == "calibration":
            print(json.dumps(governor.run_calibration_suite(policy=pol), indent=2))
            return 0
        if cmd == "audit":
            print(json.dumps(lifecycle.audit_fleet_hygiene(bridge.get_unified_bots()["bots"]), indent=2))
            return 0
        if cmd == "bots":
            _emit_output("bots", bridge.get_unified_bots(), table=args.table and not args.json)
            return 0
        if cmd == "ledger":
            entries = bridge.read_ledger(limit=args.limit, event_type=args.event_type)
            print(json.dumps({"ok": True, "count": len(entries), "type_filter": args.event_type or "all", "entries": entries}, indent=2))
            return 0
        if cmd == "doctor":
            doc = diagnostics.run_doctor(version=autobot_server.VERSION, check_bridges=not bool(args.no_bridges))
            _emit_output("doctor", doc, table=args.table and not args.json)
            return 0 if doc.get("ok") else 1
        if cmd == "replay":
            eng = autobot_server.AutoBotEngine()
            snap = eng.get_snapshot(args.session_id, persist_state=False)
            if snap is None:
                print(json.dumps({"ok": False, "error": "session_not_found", "session_id": args.session_id}))
                return 1
            res = governor.replay_session_trajectory(snap, policy=pol, existing_bots=bridge.get_unified_bots()["bots"])
            print(json.dumps(res, indent=2))
            return 0
        if cmd == "sweep":
            sim_payload = _build_sim_payload(args)
            existing = [] if args.no_live_bots else bridge.get_unified_bots()["bots"]
            res = governor.sweep_threshold_sensitivity(sim_payload, existing_bots=existing, base_policy=pol)
            print(json.dumps(res, indent=2))
            return 0
        if cmd == "policy":
            if args.mode:
                _, new_pol = bridge.update_policy({"mode": args.mode})
                bridge.append_ledger({"event": "POLICY_UPDATED", "policy": new_pol, "source": "cli_local"})
                print(json.dumps({"ok": True, "policy": new_pol}, indent=2))
            else:
                print(json.dumps({"ok": True, "policy": state["policy"]}, indent=2))
            return 0
        if cmd == "simulate":
            sim_payload = _build_sim_payload(args)
            existing = [] if args.no_live_bots else bridge.get_unified_bots()["bots"]
            res = governor.simulate_session_profile(sim_payload, existing_bots=existing, base_policy=pol)
            print(json.dumps(res, indent=2))
            return 0
        if cmd == "continuity":
            res = bridge.fetch_vault_continuity(args.query, project=args.project, force=bool(args.refresh))
            print(json.dumps(res, indent=2))
            return 0
        if cmd == "timeline":
            eng = autobot_server.AutoBotEngine()
            tl = eng.build_timeline(
                force_refresh=True,
                runtime=args.runtime,
                limit=args.limit,
                include_subagents=bool(args.include_subagents),
                persist_state=False,
            )
            _emit_output("timeline", tl, table=args.table and not args.json)
            return 0
        if cmd in {"scan", "handoffs", "overview"}:
            eng = autobot_server.AutoBotEngine()
            ov = eng.build_overview(force_refresh=True, persist_state=False)
            if cmd == "overview":
                print(json.dumps(ov, indent=2))
            elif cmd == "handoffs":
                _emit_output(
                    "handoffs",
                    {
                        "ok": True,
                        "count": len(ov["handoffs"]),
                        "vault_online": ov["summary"]["vault_online"],
                        "runtime_counts": ov["summary"]["runtime_counts"],
                        "handoffs": ov["handoffs"],
                    },
                    table=args.table and not args.json,
                )
            else:
                sessions = ov["sessions"]
                if args.runtime != "all":
                    sessions = [s for s in sessions if s.get("runtime") == args.runtime]
                _emit_output(
                    "scan",
                    {
                        "ok": True,
                        "count": len(sessions),
                        "runtime_filter": args.runtime,
                        "runtime_counts": ov["summary"]["runtime_counts"],
                        "sessions": sessions,
                    },
                    table=args.table and not args.json,
                )
            return 0
        if cmd == "forge":
            eng = autobot_server.AutoBotEngine()
            verdict = eng.get_session(args.session_id, persist_state=False)
            if not verdict or not verdict.get("blueprint"):
                print(json.dumps({"ok": False, "error": "blueprint_not_found", "session_id": args.session_id}))
                return 1
            action = "EVOLVE_BOT" if verdict.get("decision") == "EVOLVE_BOT" else "FORGE_BOT"
            res = bridge.forge_or_evolve_bot(
                verdict["blueprint"],
                action=action,
                session_id=args.session_id,
                evolution_delta=verdict.get("evolution_delta") or [],
                sync_to_bot_os=pol.sync_to_bot_os,
            )
            print(json.dumps(res, indent=2))
            return 0
        if cmd == "export":
            eng = autobot_server.AutoBotEngine()
            verdict = eng.get_session(args.session_id, persist_state=False)
            bp = verdict.get("blueprint") if verdict else None
            if not bp:
                print(json.dumps({"ok": False, "error": "blueprint_not_found", "session_id": args.session_id}))
                return 1
            eff_fmt = "json" if args.json else args.format
            if eff_fmt == "md":
                sys.stdout.write(autobot_server.render_blueprint_markdown(bp))
            else:
                print(json.dumps({"ok": True, "session_id": args.session_id, "blueprint": bp}, indent=2))
            return 0
        if cmd == "brief":
            eng = autobot_server.AutoBotEngine()
            verdict, snap = eng.get_session_and_snapshot(args.session_id, persist_state=False)
            if not verdict:
                print(json.dumps({"ok": False, "error": "session_not_found", "session_id": args.session_id}))
                return 1
            vc = None
            if not args.no_vault:
                dom = str((verdict.get("focus") or {}).get("dominant_entity") or "").strip()
                slug = synthesizer.strict_slugify(dom) if dom else ""
                if dom:
                    vc = bridge.fetch_vault_continuity(dom, project=slug, force=False)
            brief = synthesizer.build_handoff_brief(
                snap,
                verdict,
                vault_continuity=vc,
                rescue_threshold_pct=round(pol.pre_compaction_fill * 100.0, 1),
            )
            if args.json and not args.md:
                print(json.dumps(brief, indent=2))
            else:
                sys.stdout.write(brief["markdown"])
            return 0
        if cmd == "backup":
            bundle = bridge.export_state_bundle(include_ledger=not args.no_ledger)
            raw = json.dumps(bundle, indent=2)
            if args.out:
                out_p = Path(args.out).expanduser()
                try:
                    out_p.write_text(raw + "\n", encoding="utf-8")
                except OSError as exc:
                    print(json.dumps({"ok": False, "error": "write_failed", "file": str(out_p), "message": str(exc)}))
                    return 1
                print(json.dumps({"ok": True, "written": str(out_p), "bytes": len(raw)}))
            else:
                print(raw)
            return 0
        if cmd == "restore":
            src = Path(args.file).expanduser()
            if not src.is_file():
                print(json.dumps({"ok": False, "error": "file_not_found", "file": str(src)}))
                return 1
            try:
                bundle = json.loads(src.read_text(encoding="utf-8"))
                res = bridge.import_state_bundle(bundle, merge_bots=not args.replace_bots)
            except (OSError, ValueError, TypeError) as exc:
                print(json.dumps({"ok": False, "error": "restore_failed", "file": str(src), "message": str(exc)}))
                return 1
            print(json.dumps(res, indent=2))
            return 0
        if cmd == "metrics":
            eng = autobot_server.AutoBotEngine()
            sys.stdout.write(eng.render_prometheus_metrics())
            return 0
        if cmd == "analytics":
            eng = autobot_server.AutoBotEngine()
            print(json.dumps(eng.build_analytics(force_refresh=True, persist_state=False), indent=2))
            return 0
        if cmd == "alerts":
            if args.test_webhook is not None:
                st = bridge.load_state()
                pol = governor.GovernorPolicy.from_dict(st.get("policy"))
                target_url = pol.webhook_url if args.test_webhook == "__POLICY__" else str(args.test_webhook).strip()
                res = notify.send_webhook_sync(
                    target_url,
                    {
                        "id": "al_cli_test",
                        "severity": "critical",
                        "kind": "WEBHOOK_TEST",
                        "runtime": "agy",
                        "entity": "zoth-autobot",
                        "message": f"Zoth AutoBot v{autobot_server.VERSION} CLI webhook verification probe",
                    },
                    version=autobot_server.VERSION,
                )
                print(json.dumps({**res, "delivery": notify.get_delivery_stats()}, indent=2))
                return 0 if res.get("ok") else 1
            eng = autobot_server.AutoBotEngine()
            eng.scan_and_evaluate(allow_autonomous=False, persist_state=False)
            al = eng.get_alerts(limit=args.limit, severity=args.severity)
            _emit_output(
                "alerts",
                {"ok": True, "count": len(al), "severity_filter": args.severity or "all", "alerts": al, "delivery": notify.get_delivery_stats()},
                table=args.table and not args.json,
            )
            return 0
        if cmd == "peers":
            if args.probe:
                try:
                    norm_p = peers.normalize_peer_url(args.probe)
                except ValueError as exc:
                    print(json.dumps({"ok": False, "error": "invalid_peer_url", "message": str(exc)}, indent=2))
                    return 1
                node = peers.probe_peer(norm_p, use_cache=False)
                print(json.dumps({"ok": bool(node.get("online")), "node": node}, indent=2))
                return 0 if node.get("online") else 1
            eng = autobot_server.AutoBotEngine()
            st = bridge.load_state()
            pol = governor.GovernorPolicy.from_dict(st.get("policy"))
            ov = eng.build_overview(force_refresh=bool(args.refresh), persist_state=False)
            agg = peers.aggregate_peer_fleet(ov, pol.peer_urls, force_refresh=bool(args.refresh))
            _emit_output("peers", agg, table=args.table and not args.json)
            return 0

        if cmd == "watch":
            import time as _time
            eng = autobot_server.AutoBotEngine()
            interval = max(0.2, float(args.interval or 3.0))
            max_ticks = max(0, int(args.count or 0))
            tick = 0
            try:
                while max_ticks == 0 or tick < max_ticks:
                    tick += 1
                    ov = eng.build_overview(force_refresh=True, persist_state=False)
                    sessions = ov["sessions"] if args.runtime == "all" else [s for s in ov["sessions"] if s.get("runtime") == args.runtime]
                    if args.json:
                        print(json.dumps({"ok": True, "tick": tick, "count": len(sessions), "sessions": sessions}))
                    else:
                        print(_format_table("scan", {"ok": True, "sessions": sessions}))
                    if max_ticks == 0 or tick < max_ticks:
                        _time.sleep(interval)
            except KeyboardInterrupt:
                pass
            return 0

    # HTTP daemon client mode
    if cmd == "status":
        code, text = _http_call(args.url, "/health")
    elif cmd == "scan":
        q = f"?refresh=1&runtime={urllib.parse.quote(args.runtime)}" if args.runtime != "all" else "?refresh=1"
        code, text = _http_call(args.url, f"/api/sessions{q}")
    elif cmd == "handoffs":
        code, text = _http_call(args.url, "/api/handoffs?refresh=1")
    elif cmd == "continuity":
        params: dict[str, str] = {}
        if args.query:
            params["q"] = args.query
        if args.project:
            params["project"] = args.project
        if args.refresh:
            params["refresh"] = "1"
        qs_part = f"?{urllib.parse.urlencode(params)}" if params else ""
        code, text = _http_call(args.url, f"/api/continuity/project{qs_part}")
    elif cmd == "timeline":
        params_list = [f"runtime={urllib.parse.quote(args.runtime)}", f"limit={int(args.limit)}"]
        if args.include_subagents:
            params_list.append("include_subagents=1")
        code, text = _http_call(args.url, f"/api/timeline?{'&'.join(params_list)}")
    elif cmd == "simulate":
        code, text = _http_call(args.url, "/api/simulate/session", method="POST", body=_build_sim_payload(args))
    elif cmd == "overview":
        code, text = _http_call(args.url, "/api/overview?refresh=1")
    elif cmd == "calibration":
        code, text = _http_call(args.url, "/api/calibration")
    elif cmd == "audit":
        code, text = _http_call(args.url, "/api/fleet/audit")
    elif cmd == "bots":
        code, text = _http_call(args.url, "/api/bots")
    elif cmd == "ledger":
        params = [f"limit={int(args.limit)}"]
        if args.event_type:
            params.append(f"type={urllib.parse.quote(args.event_type)}")
        code, text = _http_call(args.url, f"/api/ledger?{'&'.join(params)}")
    elif cmd == "doctor":
        qs_b = "?bridges=0" if args.no_bridges else ""
        code, text = _http_call(args.url, f"/api/doctor{qs_b}")
    elif cmd == "replay":
        code, text = _http_call(args.url, f"/api/replay/{urllib.parse.quote(args.session_id, safe='')}")
    elif cmd == "sweep":
        code, text = _http_call(args.url, "/api/simulate/sweep", method="POST", body=_build_sim_payload(args))
    elif cmd == "policy":
        if args.mode:
            code, text = _http_call(args.url, "/api/policy", method="POST", body={"mode": args.mode})
        else:
            code, text = _http_call(args.url, "/api/policy")
    elif cmd == "forge":
        code, text = _http_call(args.url, "/api/forge", method="POST", body={"session_id": args.session_id})
    elif cmd == "export":
        eff_fmt = "json" if args.json else args.format
        code, text = _http_call(
            args.url, f"/api/export/blueprint/{urllib.parse.quote(args.session_id, safe='')}?format={eff_fmt}"
        )
    elif cmd == "brief":
        eff_fmt = "json" if (args.json and not args.md) else "md"
        v_flag = "&vault=0" if args.no_vault else ""
        code, text = _http_call(
            args.url, f"/api/handoff-brief/{urllib.parse.quote(args.session_id, safe='')}?format={eff_fmt}{v_flag}"
        )
    elif cmd == "backup":
        qs_l = "?ledger=0" if args.no_ledger else ""
        code, text = _http_call(args.url, f"/api/state/export{qs_l}")
        if 200 <= code < 300 and args.out:
            out_p = Path(args.out).expanduser()
            try:
                out_p.write_text(text + ("\n" if not text.endswith("\n") else ""), encoding="utf-8")
            except OSError as exc:
                print(json.dumps({"ok": False, "error": "write_failed", "file": str(out_p), "message": str(exc)}))
                return 1
            print(json.dumps({"ok": True, "written": str(out_p), "bytes": len(text)}))
            return 0
    elif cmd == "restore":
        src = Path(args.file).expanduser()
        if not src.is_file():
            print(json.dumps({"ok": False, "error": "file_not_found", "file": str(src)}))
            return 1
        try:
            bundle = json.loads(src.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(json.dumps({"ok": False, "error": "invalid_json", "file": str(src), "message": str(exc)}))
            return 1
        code, text = _http_call(
            args.url,
            "/api/state/import",
            method="POST",
            body={"bundle": bundle, "merge_bots": not args.replace_bots},
        )
    elif cmd == "metrics":
        code, text = _http_call(args.url, "/metrics")
    elif cmd == "analytics":
        code, text = _http_call(args.url, "/api/analytics")
    elif cmd == "alerts":
        if args.test_webhook is not None:
            payload_w = {} if args.test_webhook == "__POLICY__" else {"webhook_url": str(args.test_webhook).strip()}
            code, text = _http_call(args.url, "/api/alerts/test-webhook", method="POST", body=payload_w)
        else:
            params_a = [f"limit={int(args.limit)}"]
            if args.severity:
                params_a.append(f"severity={urllib.parse.quote(args.severity)}")
            code, text = _http_call(args.url, f"/api/alerts?{'&'.join(params_a)}")
    elif cmd == "peers":
        if args.probe:
            code, text = _http_call(args.url, "/api/peers/probe", method="POST", body={"peer_url": args.probe})
        else:
            q_p = "?refresh=1" if args.refresh else ""
            code, text = _http_call(args.url, f"/api/peers{q_p}")
    elif cmd == "watch":
        import time as _time
        interval = max(0.2, float(args.interval or 3.0))
        max_ticks = max(0, int(args.count or 0))
        q_w = f"?refresh=1&runtime={urllib.parse.quote(args.runtime)}" if args.runtime != "all" else "?refresh=1"
        tick = 0
        try:
            while max_ticks == 0 or tick < max_ticks:
                tick += 1
                wcode, wtext = _http_call(args.url, f"/api/sessions{q_w}")
                if not (200 <= wcode < 300):
                    print(wtext)
                    return 1
                _emit_output("scan", wtext, table=not args.json)
                if max_ticks == 0 or tick < max_ticks:
                    _time.sleep(interval)
        except KeyboardInterrupt:
            pass
        return 0
    else:
        parser.print_help()
        return 0

    _emit_output(cmd, text, table=args.table and not args.json)
    if not (200 <= code < 300):
        return 1
    if cmd in {"doctor", "peers", "alerts"}:
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict) and parsed.get("ok") is False:
                return 1
        except Exception:
            pass
    return 0


def main(argv: list[str] | None = None) -> int:
    return run_cli(argv)


if __name__ == "__main__":
    raise SystemExit(main())
