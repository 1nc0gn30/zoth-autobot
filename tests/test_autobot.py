#!/usr/bin/env python3
"""Comprehensive v2.4.0 verification suite for Zoth AutoBot."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bridge
import cli
import context_monitor
import git_enricher
import governor
import lifecycle
import mcp_server
import server


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    monkeypatch.delenv("ZOTH_VAULT_URL", raising=False)
    context_monitor.clear_monitor_caches()
    git_enricher.clear_cache()
    bridge.invalidate_vault_cache()
    return tmp_path


@pytest.fixture()
def live_server(isolated_env: Path):
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        httpd.shutdown()
        httpd.server_close()


def _http_json(base: str, path: str, *, method: str = "GET", body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5.0) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


# ----------------------------------------------------------------------------
# 1. Mathematical Anti-Overbot & Anti-Underbot Proofs
# ----------------------------------------------------------------------------
def test_shannon_focus_concentration_separates_sweep_from_lock():
    conc_single, share_single, ent_single = governor.compute_focus_concentration({"war-of-zoth": 12})
    assert conc_single == 1.0 and share_single == 1.0 and ent_single == 0.0

    conc_sweep, share_sweep, ent_sweep = governor.compute_focus_concentration(
        {"repo-a": 4, "repo-b": 4, "repo-c": 4, "repo-d": 4, "repo-e": 4}
    )
    assert conc_sweep == 0.0 and share_sweep == 0.2 and ent_sweep == 1.0


def test_never_overbots_ephemeral_single_turn_qa():
    snap = context_monitor.build_synthetic_snapshot({
        "prompt": "How do I reverse a list in Python?",
        "turn_count": 1,
        "mutation_count": 0,
        "context_fill_ratio": 0.02,
    })
    verdict = governor.evaluate_session(snap)
    assert verdict["decision"] == "HOLD_OBSERVE"
    assert verdict["blueprint"] is None
    assert len(verdict["anti_overbot_guards"]) >= 1


def test_never_overbots_high_entropy_multi_repo_sweep():
    snap = context_monitor.build_synthetic_snapshot({
        "prompt": "Inspect ports across 5 repos",
        "turn_count": 5,
        "mutation_count": 0,
        "context_fill_ratio": 0.55,
        "entity_counts": {"a": 5, "b": 5, "c": 5, "d": 5, "e": 5},
        "dominant_entity": "a",
        "dominant_share": 0.20,
    })
    verdict = governor.evaluate_session(snap)
    assert verdict["decision"] == "HOLD_OBSERVE"
    assert any("entropy" in g.lower() for g in verdict["anti_overbot_guards"])


def test_project_family_clustering_prevents_hatchvb_underbot_and_fragmentation():
    snap = context_monitor.build_synthetic_snapshot({
        "messages": [
            {"role": "user", "text": "Work on ~/NullAITech/hermes-laboratory/hatch, ~/NullAITech/hatchvb-api, and ~/NullAITech/hatch-admin for hatchvb.com"},
            {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/hatchvb-api/server.py\nMade 1 replacement in /home/zoth/NullAITech/hatch-admin/App.jsx\nCommand exited with code 0\nnpm run build"},
        ],
        "turn_count": 5,
        "mutation_count": 6,
        "error_count": 2,
        "context_fill_ratio": 0.50,
    })
    assert snap.dominant_entity == "hatchvb"
    assert snap.dominant_share >= 0.90
    assert len(snap.family_members) >= 3
    verdict = governor.evaluate_session(snap)
    assert verdict["decision"] == "FORGE_BOT"
    assert verdict["blueprint"]["name"] == "HatchVB"


def test_subagent_worker_suppresses_redundant_parallel_forging():
    snap = context_monitor.build_synthetic_snapshot({
        "prompt": "Refactor auth routes in ~/NullAITech/hatchvb-api",
        "turn_count": 4,
        "mutation_count": 5,
        "error_count": 1,
        "context_fill_ratio": 0.58,
        "is_subagent": True,
        "parent_session_id": "agy:parent-1234",
    })
    verdict = governor.evaluate_session(snap)
    assert verdict["decision"] == "HOLD_OBSERVE"
    assert any("subagent" in g.lower() for g in verdict["anti_overbot_guards"])


def test_never_duplicates_existing_bot_routes_or_evolves_instead():
    existing = [{
        "id": "zoth-bot-os",
        "name": "Zoth Bot OS",
        "memory_tag": "bot:zoth-bot-os",
        "project_path": "/home/zoth/NullAITech/zoth-bot-os",
        "keywords": ["zoth-bot-os", "android"],
        "system_prompt": "Project bot for Zoth Bot OS.",
    }]
    light = context_monitor.build_synthetic_snapshot({
        "prompt": "Check status of ~/NullAITech/zoth-bot-os",
        "turn_count": 1,
        "mutation_count": 0,
        "context_fill_ratio": 0.12,
    })
    v_route = governor.evaluate_session(light, existing_bots=existing)
    assert v_route["decision"] == "ROUTE_EXISTING"
    assert v_route["matched_bot"]["id"] == "zoth-bot-os"

    deep = context_monitor.build_synthetic_snapshot({
        "messages": [
            {"role": "user", "text": "Build Android APK v2.1.0 in ~/NullAITech/zoth-bot-os"},
            {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/zoth-bot-os/android/app/MainActivity.java\n./gradlew lintDebug BUILD SUCCESSFUL"},
        ],
        "turn_count": 5,
        "mutation_count": 4,
        "error_count": 1,
        "context_fill_ratio": 0.48,
    })
    v_evolve = governor.evaluate_session(deep, existing_bots=existing)
    assert v_evolve["decision"] == "EVOLVE_BOT"
    assert len(v_evolve["evolution_delta"]) >= 1


def test_never_underbots_pre_compaction_rescue_cliff():
    snap = context_monitor.build_synthetic_snapshot({
        "messages": [
            {"role": "user", "text": "Harden firewall & YARA rules in ~/NullAITech/orbital-sentinel"},
            {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/orbital-sentinel/firewall.py\nAssertionError: leaked header"},
            {"role": "tool", "text": "Command exited with code 0\npytest tests/test_fw.py passed in 0.9s"},
        ],
        "turn_count": 3,
        "mutation_count": 2,
        "error_count": 2,
        "context_fill_ratio": 0.74,
    })
    verdict = governor.evaluate_session(snap, session_memory={})
    assert verdict["decision"] == "FORGE_BOT"
    assert verdict["timing_phase"] == "PRE_COMPACTION_RESCUE"
    assert verdict["pre_compaction_rescue"] is True
    assert verdict["blueprint"]["archetype"] == "security_audit"


def test_post_compaction_session_retains_maturity_and_never_looks_too_early():
    snap = context_monitor.build_synthetic_snapshot({
        "messages": [
            {"role": "user", "text": "<CONTEXT_SUMMARY>Continued work on ~/NullAITech/orbital-sentinel</CONTEXT_SUMMARY> Continue hardening"},
            {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/orbital-sentinel/firewall.py"},
        ],
        "turn_count": 2,
        "mutation_count": 2,
        "context_fill_ratio": 0.03,
        "compaction_count": 1,
        "peak_context_tokens": 280_000,
    })
    verdict = governor.evaluate_session(snap)
    assert verdict["timing_phase"] == "PRE_COMPACTION_RESCUE"
    assert verdict["decision"] == "FORGE_BOT"


def test_hysteresis_dwell_and_hourly_budget_prevent_rapid_sprawl():
    pol = governor.GovernorPolicy(min_dwell_ticks=2, max_spawns_per_hour=2, cooldown_sec=120)
    snap = context_monitor.build_synthetic_snapshot({
        "messages": [
            {"role": "user", "text": "Refactor Unity shaders, physics meshes, and combat steering in ~/NullAITech/war-of-zoth"},
            {"role": "tool", "text": "Made 1 replacement in /home/zoth/NullAITech/war-of-zoth/Assets/Water.glsl\nCommand exited with code 0\nnpm run build"},
        ],
        "turn_count": 3,
        "mutation_count": 2,
        "error_count": 2,
        "duration_min": 14.0,
        "context_fill_ratio": 0.56,
    })
    v1 = governor.evaluate_session(snap, policy=pol, session_memory={})
    assert v1["decision"] == "INCUBATING"
    assert v1["dwell_ticks"] == 1

    now = time.time()
    v2_budget = governor.evaluate_session(
        snap,
        policy=pol,
        session_memory={"decision": "INCUBATING", "dwell_ticks": 1, "dominant_entity": "war-of-zoth"},
        recent_spawn_timestamps=[now - 300, now - 600],
        now=now,
    )
    assert v2_budget["decision"] == "INCUBATING"
    assert any("budget" in g.lower() for g in v2_budget["anti_overbot_guards"])

    v2_ok = governor.evaluate_session(
        snap,
        policy=pol,
        session_memory={"decision": "INCUBATING", "dwell_ticks": 1, "dominant_entity": "war-of-zoth"},
        recent_spawn_timestamps=[],
        now=now,
    )
    assert v2_ok["decision"] == "FORGE_BOT"
    assert v2_ok["blueprint"]["archetype"] == "game_sim"


def test_built_in_9_scenario_calibration_proof_suite_passes_100_percent():
    res = governor.run_calibration_suite()
    assert res["ok"] is True
    assert res["passed"] == res["total"] == 9
    assert res["accuracy_pct"] == 100.0
    brk = res["breakdown"]
    assert brk["false_positive_rate_pct"] == 0.0
    assert brk["false_negative_rate_pct"] == 0.0
    assert brk["muse_and_handoff"]["passed"] == 2
    assert brk["muse_and_handoff"]["total"] == 2


# ----------------------------------------------------------------------------
# 2. Caching, Compaction Detection, Subagent Parsing & Git Enrichment
# ----------------------------------------------------------------------------
def test_transcript_fingerprint_cache_compaction_and_subagent_detection(tmp_path: Path):
    context_monitor.clear_monitor_caches()
    conv_dir = tmp_path / "abc12345-1111-2222-3333-444455556666" / ".system_generated" / "logs"
    conv_dir.mkdir(parents=True)
    tp = conv_dir / "transcript.jsonl"
    lines = [
        {"step_index": 0, "source": "USER", "type": "USER_INPUT", "created_at": "2026-12-10T01:00:00Z", "content": "<USER_REQUEST>Upgrade Android WebView bridge in ~/NullAITech/zoth-mobile-kit</USER_REQUEST>"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-12-10T01:01:00Z", "model": "gemini-4-neon-high", "input_tokens": 180000, "cache_read_tokens": 20000, "output_tokens": 900, "thinking": "Inspecting MainActivity.java and build.gradle"},
        {"step_index": 2, "source": "MODEL", "type": "GENERIC", "created_at": "2026-12-10T01:03:00Z", "content": "Made 1 replacement in /home/zoth/NullAITech/zoth-mobile-kit/android/app/MainActivity.java\nCommand exited with code 0\n./gradlew testDebugUnitTest BUILD SUCCESSFUL"},
        {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-12-10T01:05:00Z", "model": "gemini-4-neon-high", "input_tokens": 28000, "cache_read_tokens": 4000, "output_tokens": 1200, "thinking": "Post-compaction verification"},
    ]
    tp.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

    snap1 = context_monitor.parse_agy_transcript(tp)
    assert snap1 is not None
    assert snap1.title == "Upgrade Android WebView bridge in ~/NullAITech/zoth-mobile-kit"
    assert snap1.peak_context_tokens == 200_000
    assert snap1.current_context_tokens == 32_000
    assert snap1.compaction_count == 1
    assert any("gradlew" in c for c in snap1.verified_commands)

    # Second read of unchanged file hits fingerprint cache cleanly
    snap2 = context_monitor.parse_agy_transcript(tp)
    assert snap2 is snap1
    metrics = context_monitor.get_monitor_metrics()
    assert metrics["cache_hits"] == 1 and metrics["cache_misses"] == 1

    # Subagent transcript detection
    sub_dir = tmp_path / "bbbbbbbb-1111-2222-3333-444455556666" / ".system_generated" / "logs"
    sub_dir.mkdir(parents=True)
    sub_tp = sub_dir / "transcript.jsonl"
    sub_tp.write_text(json.dumps({
        "step_index": 0, "source": "SYSTEM", "type": "SYSTEM_MESSAGE",
        "created_at": "2026-12-10T01:05:00Z",
        "content": "[Message] sender=aaaaaaaa-1111-2222-3333-444455556666 work on ~/NullAITech/hatchvb-api",
    }) + "\n", encoding="utf-8")
    sub_snap = context_monitor.parse_agy_transcript(sub_tp)
    assert sub_snap is not None and sub_snap.is_subagent is True
    assert sub_snap.parent_session_id == "agy:aaaaaaaa-1111-2222-3333-444455556666"


def test_git_enricher_reads_live_repo_metadata(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_EXTRA_WORKSPACE_ROOTS", str(ROOT.parent))
    git_enricher.clear_cache()
    info = git_enricher.enrich_workspace(str(ROOT))
    assert info["available"] is True
    assert info["is_git"] is True
    assert isinstance(info["branch"], str) and len(info["branch"]) > 0
    assert "python" in info["manifests"]
    assert "netlify.toml" in info["manifests"]


# ----------------------------------------------------------------------------
# 3. Fleet Hygiene, Lifecycle Merge & MCP JSON-RPC Server
# ----------------------------------------------------------------------------
def test_fleet_hygiene_detects_duplicates_dormant_and_merges_cleanly():
    bots = [
        {"id": "hatchvb", "name": "HatchVB", "domain": "hatchvb.com", "project_path": "/home/zoth/NullAITech/hermes-laboratory/hatch", "keywords": ["hatchvb", "hatch"], "memory_count": 8, "pinned_memories": ["Stripe checkout live"], "updated_at": "2026-12-10T00:00:00Z"},
        {"id": "hatchvb-api", "name": "HatchVB API", "domain": "hatchvb.com", "project_path": "/home/zoth/NullAITech/hatchvb-api", "keywords": ["hatchvb-api", "hatchvb"], "memory_count": 1, "pinned_memories": ["FastAPI on :8140"], "updated_at": "2026-12-10T00:00:00Z"},
        {"id": "old-scratch", "name": "Old Scratch", "keywords": ["scratch"], "memory_count": 1, "updated_at": "2026-01-01T00:00:00Z"},
    ]
    audit = lifecycle.audit_fleet_hygiene(bots, now=time.time())
    assert audit["duplicate_count"] == 1
    assert audit["duplicate_pairs"][0]["keep_id"] == "hatchvb"
    assert audit["duplicate_pairs"][0]["absorb_id"] == "hatchvb-api"
    assert audit["dormant_count"] == 1
    assert audit["health_score"] < 85

    merged = lifecycle.merge_bot_records(bots[0], bots[1])
    assert "hatchvb-api" in merged["keywords"]
    assert any("FastAPI on :8140" in m for m in merged["pinned_memories"])


def test_mcp_stdio_jsonrpc_protocol_and_tools(isolated_env: Path):
    init_resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp["result"]["serverInfo"]["name"] == "zoth-autobot-mcp"
    assert init_resp["result"]["serverInfo"]["version"] == server.VERSION

    list_resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {
        "autobot_scan_windows",
        "autobot_handoffs",
        "autobot_timeline",
        "autobot_simulate_session",
        "autobot_evaluate_context",
        "autobot_forge_bot",
        "autobot_feedback",
        "autobot_fleet_audit",
        "autobot_calibration_prove",
        "autobot_project_continuity",
    } <= tool_names

    prove_resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "autobot_calibration_prove", "arguments": {}}})
    assert prove_resp["result"]["isError"] is False
    parsed = json.loads(prove_resp["result"]["content"][0]["text"])
    assert parsed["passed"] == 9 and parsed["accuracy_pct"] == 100.0

    tl_resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "autobot_timeline", "arguments": {"runtime": "muse"}}})
    assert tl_resp["result"]["isError"] is False
    tl_parsed = json.loads(tl_resp["result"]["content"][0]["text"])
    assert tl_parsed["ok"] is True and len(tl_parsed["runtimes"]) == 3

    sim_resp = mcp_server.handle_rpc_request({
        "jsonrpc": "2.0",
        "id": 5,
        "method": "tools/call",
        "params": {
            "name": "autobot_simulate_session",
            "arguments": {
                "prompt": "Compile Quest VR shaders in ~/NullAITech/emberfall-vr",
                "runtime": "muse",
                "context_fill_ratio": 0.62,
                "turn_count": 5,
                "mutation_count": 5,
                "error_count": 1,
                "use_live_bots": False,
            },
        },
    })
    assert sim_resp["result"]["isError"] is False
    sim_parsed = json.loads(sim_resp["result"]["content"][0]["text"])
    assert sim_parsed["ok"] is True and sim_parsed["verdict"]["decision"] == "FORGE_BOT"
    assert len(sim_parsed["axis_breakdown"]) == 5


# ----------------------------------------------------------------------------
# 4. End-to-End HTTP Server, Fleet Merge, Export & Calibration Lifecycle
# ----------------------------------------------------------------------------
def test_http_health_overview_calibration_export_and_static_ui(live_server: str):
    st, health = _http_json(live_server, "/health")
    assert st == 200 and health["ok"] is True and health["service"] == "zoth-autobot" and health["version"] == server.VERSION

    st_ov, ov = _http_json(live_server, "/api/overview?refresh=1")
    assert st_ov == 200 and ov["ok"] is True
    assert ov["summary"]["total_sessions"] == 9
    assert ov["summary"]["muse_sessions"] == 2
    assert "monitor_metrics" in ov and "fleet_hygiene" in ov and "handoffs" in ov and "timeline_summary" in ov
    assert len(ov["archetypes"]) == 8

    st_muse, muse_s = _http_json(live_server, "/api/sessions?runtime=muse")
    assert st_muse == 200 and muse_s["ok"] is True and muse_s["count"] == 2
    assert all(s["runtime"] == "muse" for s in muse_s["sessions"])

    st_ho, ho = _http_json(live_server, "/api/handoffs")
    assert st_ho == 200 and ho["ok"] is True and isinstance(ho["handoffs"], list)

    st_cal, cal = _http_json(live_server, "/api/calibration")
    assert st_cal == 200 and cal["passed"] == 9 and cal["accuracy_pct"] == 100.0

    # Export Markdown blueprint
    with urllib.request.urlopen(f"{live_server}/api/export/blueprint/sim:deep-sprint?format=md", timeout=5.0) as resp:
        md = resp.read().decode("utf-8")
        assert resp.status == 200 and "# War Of Zoth" in md and "## System Prompt" in md

    with urllib.request.urlopen(f"{live_server}/", timeout=5.0) as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "application/ld+json" in html
        assert f"v{server.VERSION}" in html
        assert "compaction-timeline-card" in html
        assert "sim-prev-state" in html
        assert "Muse" in html
        assert "https://buy.stripe.com/3cIfZg27PdKo2D64Ocfw40X" in html
        assert "GG2eQbVh8ut1BK6j1A2tz7pSySdLpD38BgyEhGcxdXoK" in html


def test_http_evaluate_forge_fleet_merge_feedback_and_policy_tuning(live_server: str):
    st, ev = _http_json(
        live_server,
        "/api/evaluate",
        method="POST",
        body={
            "prompt": "Build real-time systemd daemon and Tailscale proxy in ~/NullAITech/mesh-router",
            "turn_count": 5,
            "mutation_count": 5,
            "error_count": 1,
            "context_fill_ratio": 0.45,
            "use_live_bots": False,
        },
    )
    assert st == 200 and ev["ok"] is True and ev["verdict"]["decision"] == "FORGE_BOT"
    bp = ev["verdict"]["blueprint"]
    assert bp["id"] == "mesh-router"

    st_f, forged = _http_json(live_server, "/api/forge", method="POST", body={"blueprint": bp, "session_id": "sim:mesh"})
    assert st_f == 201 and forged["ok"] is True and forged["bot"]["id"] == "mesh-router"

    # Forge a near-duplicate bot intentionally to test Fleet Audit + Merge API
    dup_bp = {**bp, "id": "mesh-router-api", "name": "Mesh Router API", "pinned_memories": ["gRPC endpoint :8200"]}
    st_f2, _ = _http_json(live_server, "/api/forge", method="POST", body={"blueprint": dup_bp})
    assert st_f2 == 201

    st_aud, aud = _http_json(live_server, "/api/fleet/audit")
    assert st_aud == 200 and aud["duplicate_count"] >= 1

    st_m, merged = _http_json(live_server, "/api/fleet/merge", method="POST", body={"keep_id": "mesh-router", "absorb_id": "mesh-router-api"})
    assert st_m == 200 and merged["ok"] is True and merged["removed_id"] == "mesh-router-api"

    st_dup, ev_dup = _http_json(
        live_server,
        "/api/evaluate",
        method="POST",
        body={
            "prompt": "Check status of ~/NullAITech/mesh-router",
            "turn_count": 1,
            "mutation_count": 0,
            "context_fill_ratio": 0.15,
            "use_live_bots": True,
        },
    )
    assert st_dup == 200 and ev_dup["verdict"]["decision"] == "ROUTE_EXISTING"

    st_fb, fb = _http_json(live_server, "/api/feedback", method="POST", body={"feedback_type": "dismiss_overbot", "entity": "noisy-project"})
    assert st_fb == 200 and fb["new_threshold"] > fb["old_threshold"]

    st_fb2, fb2 = _http_json(live_server, "/api/feedback", method="POST", body={"feedback_type": "force_underbot", "entity": "noisy-project"})
    assert st_fb2 == 200 and fb2["new_threshold"] < fb2["old_threshold"]

    st_pol, pol = _http_json(live_server, "/api/policy", method="POST", body={"mode": "autonomous", "max_spawns_per_hour": 6, "suppress_subagent_spawns": True})
    assert st_pol == 200 and pol["policy"]["mode"] == "autonomous"

    st_led, led = _http_json(live_server, "/api/ledger")
    assert st_led == 200 and led["count"] >= 5


# ----------------------------------------------------------------------------
# 5. v2.1.0 Meta Muse Code Monitoring, Fingerprint Caching, Handoffs & CLI
# ----------------------------------------------------------------------------
def _write_muse_fixture(tmp_path: Path):
    """Build realistic Meta Muse Code sessions/*/*/*/*/session.jsonl + subagent + tui-history."""
    sess_id = "01a25d91-020f-7ec0-aed8-61a46c6b2d58"
    sess_dir = tmp_path / "sessions" / "2026" / "12" / "09" / sess_id
    sess_dir.mkdir(parents=True)
    sp = sess_dir / "session.jsonl"
    base_us = int((time.time() - 600) * 1_000_000)

    events = [
        {
            "sequence": 1,
            "recorded_at": base_us,
            "payload_type": "runtime.session.metadata",
            "payload": {"record": {"model_id": "muse-spark-1.3", "workspace_root": "/home/zoth/NullAITech/emberfall-vr"}},
        },
        {
            "sequence": 2,
            "recorded_at": base_us + 2_000_000,
            "payload_type": "runtime.user_intent.accepted",
            "payload": {"refill_blocks": [{"kind": "text", "text": "Fix Unity Meta Quest OpenXR haptics in ~/NullAITech/emberfall-vr"}]},
        },
        {
            "sequence": 3,
            "recorded_at": base_us + 60_000_000,
            "payload_type": "runtime.session",
            "payload": {
                "event": {
                    "kind": "model_completed",
                    "model": "muse-spark-1.3",
                    "estimated_prompt_tokens": 110_000,
                    "usage": {"input_tokens": 109_500, "cache_read_tokens": 98_000, "output_tokens": 420},
                }
            },
        },
        {
            "sequence": 4,
            "recorded_at": base_us + 90_000_000,
            "payload_type": "runtime.session",
            "payload": {
                "event": {
                    "kind": "assistant_tool_calls_committed",
                    "tool_calls": [
                        {"name": "edit_file", "args": json.dumps({"path": "/home/zoth/NullAITech/emberfall-vr/Assets/CombatHaptics.cs"})},
                        {"name": "edit_file", "args": json.dumps({"path": "/home/zoth/NullAITech/emberfall-vr/Assets/QuestRig.cs"})},
                    ],
                }
            },
        },
        {
            "sequence": 5,
            "recorded_at": base_us + 120_000_000,
            "payload_type": "runtime.session",
            "payload": {"event": {"kind": "failed", "reason": "CS1061 OVRInput haptics mismatch in CombatHaptics.cs"}},
        },
        {
            "sequence": 6,
            "recorded_at": base_us + 180_000_000,
            "payload_type": "runtime.session",
            "payload": {
                "event": {
                    "kind": "tool_result_batch_committed",
                    "results": [{"estimated_prompt_tokens": 195_000, "text": "Command exited with code 0\n./gradlew assembleDebug BUILD SUCCESSFUL"}],
                }
            },
        },
        {
            "sequence": 7,
            "recorded_at": base_us + 240_000_000,
            "payload_type": "runtime.session",
            "payload": {
                "event": {
                    "kind": "model_completed",
                    "model": "muse-spark-1.3",
                    "estimated_prompt_tokens": 192_458,
                    "usage": {"input_tokens": 191_617, "cache_read_tokens": 191_217, "output_tokens": 578},
                }
            },
        },
        {
            "sequence": 8,
            "recorded_at": base_us + 245_000_000,
            "payload_type": "runtime.session",
            "payload": {"event": {"kind": "assistant_message_committed", "text": "Emberfall Quest VR haptics now compile clean in ~/NullAITech/emberfall-vr."}},
        },
    ]
    sp.write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")

    # Add a child subagent session under subagent/<child>/session.jsonl
    child_id = "6cd18329-6971-7cf0-8115-af80a6afc4a8"
    child_dir = sess_dir / "subagent" / child_id
    child_dir.mkdir(parents=True)
    child_sp = child_dir / "session.jsonl"
    child_events = [
        {"sequence": 1, "recorded_at": base_us + 100_000_000, "payload_type": "runtime.session.metadata", "payload": {"record": {"model_id": "muse-spark-1.3"}}},
        {"sequence": 2, "recorded_at": base_us + 102_000_000, "payload_type": "runtime.session", "payload": {"event": {"kind": "started", "prompt": "Workflow child completion protocol:\nAudit ~/NullAITech/emberfall-vr shaders"}}},
        {"sequence": 3, "recorded_at": base_us + 115_000_000, "payload_type": "runtime.session", "payload": {"event": {"kind": "model_completed", "model": "muse-spark-1.3", "usage": {"input_tokens": 34_000, "cache_read_tokens": 0, "output_tokens": 220}}}},
    ]
    child_sp.write_text("\n".join(json.dumps(e) for e in child_events) + "\n", encoding="utf-8")

    # Add tui-history.jsonl with slash commands + real prompts
    tui_path = tmp_path / "tui-history.jsonl"
    tui_lines = [
        json.dumps("/usage"),
        json.dumps({"project": "/home/zoth/NullAITech/emberfall-vr", "session": sess_id}),
        json.dumps("Fix Unity Meta Quest OpenXR haptics in ~/NullAITech/emberfall-vr"),
        json.dumps({"project": "/home/zoth/NullAITech/emberfall-vr", "session": sess_id}),
        json.dumps("Compile clean Quest APK and verify haptics"),
        json.dumps({"project": "/home/zoth/NullAITech/emberfall-vr", "session": sess_id}),
    ]
    tui_path.write_text("\n".join(tui_lines) + "\n", encoding="utf-8")
    return sess_id, sp, child_id, child_sp, tui_path


def test_muse_session_parsing_fingerprint_cache_and_subagent_suppression(tmp_path: Path):
    context_monitor.clear_monitor_caches()
    sess_id, sp, child_id, _child_sp, tui_path = _write_muse_fixture(tmp_path)

    snaps1 = context_monitor.scan_muse_sessions(
        sessions_root=tmp_path / "sessions",
        tui_history_path=tui_path,
        runtime_root=tmp_path / "runtime",
        limit=5,
        include_subagents=True,
    )
    assert len(snaps1) == 2

    parent = next(s for s in snaps1 if not s.is_subagent)
    child = next(s for s in snaps1 if s.is_subagent)

    assert parent.session_id == f"muse:{sess_id}"
    assert parent.runtime == "muse"
    assert parent.model == "muse-spark-1.3"
    # Verify cache_read_tokens is NOT double-counted onto input_tokens (should be 192,458, not ~382k!)
    assert parent.current_context_tokens == 192_458
    assert parent.compaction_ceiling == 320_000
    assert parent.token_velocity_per_min > 0
    assert parent.est_minutes_to_compaction is not None and parent.est_minutes_to_compaction > 0
    assert parent.dominant_entity == "emberfall-vr"
    assert parent.subagent_count == 1
    assert parent.mutation_count >= 2
    assert parent.error_count >= 1
    assert not parent.title.startswith("/")

    assert child.session_id == f"muse:{child_id}"
    assert child.is_subagent is True
    assert child.parent_session_id == f"muse:{sess_id}"
    child_verdict = governor.evaluate_session(child)
    assert child_verdict["decision"] == "HOLD_OBSERVE"
    assert any("subagent" in g.lower() for g in child_verdict["anti_overbot_guards"])

    # Second scan hits fingerprint cache for tui-history.jsonl + both session.jsonl files
    snaps2 = context_monitor.scan_muse_sessions(
        sessions_root=tmp_path / "sessions",
        tui_history_path=tui_path,
        runtime_root=tmp_path / "runtime",
        limit=5,
        include_subagents=True,
    )
    assert snaps2[0] is snaps1[0]
    metrics = context_monitor.get_monitor_metrics()
    assert metrics["cache_hits"] >= 3
    assert metrics["cached_muse_sessions"] == 2
    assert metrics["muse_tui_cached"] is True

    # Appending compaction drop event invalidates cache and detects compaction_count == 1
    drop_ev = {
        "sequence": 9,
        "recorded_at": int(time.time() * 1_000_000),
        "payload_type": "runtime.session",
        "payload": {
            "event": {
                "kind": "model_completed",
                "model": "muse-spark-1.3",
                "estimated_prompt_tokens": 42_000,
                "usage": {"input_tokens": 41_500, "cache_read_tokens": 0, "output_tokens": 300},
            }
        },
    }
    with sp.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(drop_ev) + "\n")

    snaps3 = context_monitor.scan_muse_sessions(
        sessions_root=tmp_path / "sessions",
        tui_history_path=tui_path,
        runtime_root=tmp_path / "runtime",
        limit=5,
        include_subagents=False,
    )
    assert len(snaps3) == 1
    assert snaps3[0] is not parent
    assert snaps3[0].compaction_count == 1
    assert snaps3[0].peak_context_tokens == 192_458
    assert snaps3[0].current_context_tokens == 42_000
    verdict_post = governor.evaluate_session(snaps3[0])
    assert verdict_post["timing_phase"] == "PRE_COMPACTION_RESCUE"


def test_cross_agent_handoff_and_calibration_hysteresis_invariant(isolated_env: Path):
    snap_agy = context_monitor.build_synthetic_snapshot({
        "session_id": "agy:handoff-1",
        "runtime": "agy",
        "prompt": "Refactor systemd health routes in ~/NullAITech/zoth-relay-mesh",
        "turn_count": 3,
        "mutation_count": 2,
        "context_fill_ratio": 0.36,
    })
    snap_muse = context_monitor.build_synthetic_snapshot({
        "session_id": "muse:handoff-2",
        "runtime": "muse",
        "prompt": "Add pytest suite for ~/NullAITech/zoth-relay-mesh server.py",
        "turn_count": 3,
        "mutation_count": 2,
        "context_fill_ratio": 0.34,
    })

    v_agy = governor.evaluate_session(snap_agy, cross_agent_runtimes=["agy", "muse"])
    v_muse = governor.evaluate_session(snap_muse, cross_agent_runtimes=["agy", "muse"])
    assert v_agy["handoff"]["cross_agent"] is True
    assert v_muse["handoff"]["cross_agent"] is True
    assert v_muse["handoff"]["runtimes"] == ["agy", "muse"]
    assert any("cross-agent handoff" in t.lower() for t in v_muse["anti_underbot_triggers"])

    handoffs = governor.compute_cross_agent_handoffs([v_agy, v_muse])
    assert len(handoffs) == 1
    assert handoffs[0]["entity"] == "zoth-relay-mesh"
    assert handoffs[0]["runtimes"] == ["agy", "muse"]
    assert handoffs[0]["session_count"] == 2

    # Repeated force_underbot must preserve strict Schmitt-Trigger ordering: release < incubate < spawn
    for _ in range(10):
        res = bridge.record_operator_feedback("force_underbot", entity="zoth-relay-mesh", session_id="muse:handoff-2")
    pol = res["policy"]
    assert pol["release_threshold"] < pol["incubate_threshold"] < pol["spawn_threshold"]
    assert res["calibration"]["per_runtime"]["muse"]["forced_underbot"] == 10


def test_cli_local_commands_and_mcp_handoffs(isolated_env: Path, capsys: pytest.CaptureFixture[str]):
    rc_status = cli.run_cli(["--local", "status"])
    assert rc_status == 0
    st_out = json.loads(capsys.readouterr().out)
    assert st_out["version"] == server.VERSION

    rc_scan = cli.run_cli(["--local", "scan", "--runtime", "muse"])
    assert rc_scan == 0
    scan_out = json.loads(capsys.readouterr().out)
    assert scan_out["ok"] is True and scan_out["runtime_filter"] == "muse" and scan_out["count"] == 2

    # Post-subcommand --local flag also works seamlessly
    rc_tl = cli.run_cli(["timeline", "--runtime", "muse", "--local"])
    assert rc_tl == 0
    tl_out = json.loads(capsys.readouterr().out)
    assert tl_out["ok"] is True and tl_out["runtime_filter"] == "muse" and len(tl_out["runtimes"]) == 3

    rc_sim = cli.run_cli([
        "simulate",
        "--local",
        "--prompt",
        "Compile Quest VR shaders in ~/NullAITech/emberfall-vr",
        "--runtime",
        "muse",
        "--fill",
        "60",
        "--turns",
        "5",
        "--mutations",
        "5",
        "--handoff",
        "--no-live-bots",
    ])
    assert rc_sim == 0
    sim_out = json.loads(capsys.readouterr().out)
    assert sim_out["ok"] is True and sim_out["verdict"]["decision"] == "FORGE_BOT"
    assert len(sim_out["axis_breakdown"]) == 5 and len(sim_out["decision_reasoning"]) >= 2

    rc_cal = cli.run_cli(["--local", "calibration"])
    assert rc_cal == 0
    cal_out = json.loads(capsys.readouterr().out)
    assert cal_out["passed"] == 9 and cal_out["accuracy_pct"] == 100.0

    ho_resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "autobot_handoffs", "arguments": {}}})
    assert ho_resp["result"]["isError"] is False
    ho_payload = json.loads(ho_resp["result"]["content"][0]["text"])
    assert ho_payload["ok"] is True and isinstance(ho_payload["handoffs"], list)


# ----------------------------------------------------------------------------
# 6. v2.2.0 Compaction Horizon Timeline, Live Governor Simulator & Global CLI
# ----------------------------------------------------------------------------
def test_compaction_horizon_timeline_and_rolling_ring_buffer(live_server: str):
    st1, tl1 = _http_json(live_server, "/api/timeline?refresh=1")
    assert st1 == 200 and tl1["ok"] is True and tl1["version"] == server.VERSION
    assert [r["runtime"] for r in tl1["runtimes"]] == ["agy", "hermes", "muse"]
    muse_rt = next(r for r in tl1["runtimes"] if r["runtime"] == "muse")
    assert muse_rt["session_count"] == 2
    assert muse_rt["max_fill_pct"] >= 50.0
    assert muse_rt["burn_tok_per_min"] > 0
    assert len(muse_rt["sparkline_points"]) >= 2
    assert len(tl1["horizons"]) >= 2
    assert len(tl1["rolling_samples"]) >= 1

    # Second scan grows rolling ring buffer cleanly
    st2, tl2 = _http_json(live_server, "/api/timeline?refresh=1&runtime=muse&limit=5")
    assert st2 == 200 and tl2["ok"] is True and tl2["runtime_filter"] == "muse"
    assert all(h["runtime"] == "muse" for h in tl2["horizons"])
    assert len(tl2["rolling_samples"]) >= len(tl1["rolling_samples"]) + 1
    for h in tl2["horizons"]:
        assert "fill_pct" in h and "velocity_per_min" in h and "burn_pct_per_min" in h
        assert "est_minutes_to_compaction" in h and isinstance(h["sparkline"], list) and len(h["sparkline"]) >= 2


def test_live_governor_simulator_endpoint_and_schmitt_trigger_reasoning(live_server: str):
    # 1. Deep Muse sprint with cross-agent handoff -> FORGE_BOT + exact 5-axis math
    st1, sim1 = _http_json(
        live_server,
        "/api/simulate/session",
        method="POST",
        body={
            "prompt": "Compile Unity Meta Quest OpenXR haptics in ~/NullAITech/emberfall-vr",
            "runtime": "muse",
            "context_fill_pct": 60,
            "turn_count": 5,
            "mutation_count": 5,
            "error_count": 2,
            "dwell_ticks": 2,
            "cross_agent_runtimes": ["agy", "muse"],
            "use_live_bots": False,
        },
    )
    assert st1 == 200 and sim1["ok"] is True and sim1["simulated"] is True
    assert sim1["verdict"]["decision"] == "FORGE_BOT"
    assert len(sim1["axis_breakdown"]) == 5
    weighted_sum = round(sum(a["weighted_contribution"] for a in sim1["axis_breakdown"]), 4)
    assert abs(weighted_sum - sim1["schmitt_trigger"]["base_weighted_score"]) <= 0.002
    assert any(b["id"] == "cross_agent_handoff" and b["active"] is True for b in sim1["boosts"])
    assert len(sim1["decision_reasoning"]) >= 3

    # 2. Subagent worker hard block -> HOLD_OBSERVE
    st2, sim2 = _http_json(
        live_server,
        "/api/simulate/session",
        method="POST",
        body={
            "prompt": "Refactor routes in ~/NullAITech/hatchvb-api",
            "runtime": "agy",
            "context_fill_ratio": 0.55,
            "turn_count": 5,
            "mutation_count": 4,
            "is_subagent": True,
            "parent_session_id": "agy:parent-01",
            "use_live_bots": False,
        },
    )
    assert st2 == 200 and sim2["verdict"]["decision"] == "HOLD_OBSERVE"
    assert sim2["schmitt_trigger"]["hard_blocked"] is True

    # 3. Non-destructive policy override & hourly budget gate must NOT mutate live persisted policy
    _, pol_before = _http_json(live_server, "/api/policy")
    st3, sim3 = _http_json(
        live_server,
        "/api/simulate/session",
        method="POST",
        body={
            "prompt": "Build systemd daemon in ~/NullAITech/pulse-relay",
            "runtime": "agy",
            "context_fill_ratio": 0.45,
            "turn_count": 5,
            "mutation_count": 5,
            "recent_spawns_in_hour": 5,
            "policy_overrides": {"spawn_threshold": 0.84},
            "use_live_bots": False,
        },
    )
    assert st3 == 200 and sim3["verdict"]["decision"] == "INCUBATING"
    assert sim3["policy_used"]["spawn_threshold"] == 0.84
    assert sim3["schmitt_trigger"]["budget_exhausted"] is True
    _, pol_after = _http_json(live_server, "/api/policy")
    assert pol_after["policy"]["spawn_threshold"] == pol_before["policy"]["spawn_threshold"]

    # 4. Schmitt-Trigger hysteresis hold: prev INCUBATING holds in [release, incubate)
    st4, sim4 = _http_json(
        live_server,
        "/api/simulate/session",
        method="POST",
        body={
            "prompt": "Read config in ~/NullAITech/pulse-grid-monitor",
            "runtime": "hermes",
            "context_fill_ratio": 0.08,
            "turn_count": 2,
            "mutation_count": 0,
            "prev_decision": "INCUBATING",
            "dwell_ticks": 1,
            "policy_overrides": {"incubate_threshold": 0.55, "release_threshold": 0.35},
            "use_live_bots": False,
        },
    )
    assert st4 == 200 and sim4["verdict"]["decision"] == "INCUBATING"
    assert sim4["schmitt_trigger"]["prev_state"] == "INCUBATING"


def test_enriched_cross_agent_handoff_eta_and_unify_metadata():
    snap_agy = context_monitor.build_synthetic_snapshot({
        "session_id": "agy:eta-1",
        "runtime": "agy",
        "prompt": "Harden firewall routes in ~/NullAITech/orbital-sentinel",
        "turn_count": 4,
        "mutation_count": 3,
        "context_fill_ratio": 0.55,
        "duration_min": 10.0,
    })
    snap_muse = context_monitor.build_synthetic_snapshot({
        "session_id": "muse:eta-2",
        "runtime": "muse",
        "prompt": "Add pytest verification in ~/NullAITech/orbital-sentinel",
        "turn_count": 4,
        "mutation_count": 3,
        "context_fill_ratio": 0.72,
        "duration_min": 12.0,
    })
    v1 = governor.evaluate_session(snap_agy, cross_agent_runtimes=["agy", "muse"])
    v2 = governor.evaluate_session(snap_muse, cross_agent_runtimes=["agy", "muse"])
    handoffs = governor.compute_cross_agent_handoffs([v1, v2])
    assert len(handoffs) == 1
    ho = handoffs[0]
    assert ho["entity"] == "orbital-sentinel"
    assert ho["runtimes"] == ["agy", "muse"]
    assert ho["min_eta_minutes"] is not None and ho["min_eta_minutes"] > 0
    assert ho["max_burn_tok_per_min"] > 0
    assert ho["pre_compaction_rescue"] is True
    assert ho["urgency"] == "CRITICAL"
    assert ho["unify_action"] == "FORGE_BOT"
    assert len(ho["sessions"]) == 2


def test_global_cli_wrapper_delegates_all_v220_commands_and_matches_chroot(tmp_path: Path):
    local_bin = Path.home() / ".local" / "bin" / "zoth-autobot"
    chroot_bin = Path.home() / "NullAITech" / "zoth-os" / "config" / "includes.chroot" / "usr" / "local" / "bin" / "zoth-autobot"
    if not local_bin.is_file():
        pytest.skip("Global ~/.local/bin/zoth-autobot wrapper not installed in this environment")
    assert os.access(local_bin, os.X_OK)
    if chroot_bin.is_file():
        assert os.access(chroot_bin, os.X_OK)
        assert local_bin.read_text(encoding="utf-8") == chroot_bin.read_text(encoding="utf-8")

    env = {
        **os.environ,
        "ZOTH_AUTOBOT_TEST_MODE": "1",
        "ZOTH_AUTOBOT_DATA_DIR": str(tmp_path / "cli-data"),
    }

    help_res = subprocess.run([str(local_bin), "--help"], capture_output=True, text=True, check=True, env=env)
    assert f"v{server.VERSION}" in help_res.stdout
    for token in ("open", "serve", "scan", "--runtime", "handoffs", "continuity", "timeline", "simulate", "--local"):
        assert token in help_res.stdout

    st_res = subprocess.run([str(local_bin), "--local", "status"], capture_output=True, text=True, check=True, env=env)
    assert json.loads(st_res.stdout)["version"] == server.VERSION

    muse_res = subprocess.run([str(local_bin), "scan", "--runtime", "muse", "--local"], capture_output=True, text=True, check=True, env=env)
    muse_data = json.loads(muse_res.stdout)
    assert muse_data["ok"] is True and muse_data["runtime_filter"] == "muse" and muse_data["count"] == 2

    ho_res = subprocess.run([str(local_bin), "--local", "handoffs"], capture_output=True, text=True, check=True, env=env)
    assert json.loads(ho_res.stdout)["ok"] is True

    tl_res = subprocess.run([str(local_bin), "timeline", "--runtime", "muse", "--local"], capture_output=True, text=True, check=True, env=env)
    tl_data = json.loads(tl_res.stdout)
    assert tl_data["ok"] is True and tl_data["runtime_filter"] == "muse" and len(tl_data["runtimes"]) == 3


# ----------------------------------------------------------------------------
# 7. v2.3.0 Chronicle Vault Continuity Recall Bridge, Handoff & Prompt Enrichment
# ----------------------------------------------------------------------------
def _start_mock_vault_server(
    *,
    delay_sec: float = 0.0,
    warnings: list[dict] | None = None,
    alerts: list[dict] | None = None,
):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    hit_paths: list[str] = []
    sample_warnings = warnings if warnings is not None else [
        {
            "id": 77,
            "item_type": "unfinished",
            "conversation_id": "muse:mock-emberfall-99",
            "family": "muse",
            "project": "emberfall-vr",
            "category": "Game & Simulation",
            "title": "Quest OpenXR haptics null-reference on trigger release",
            "snippet": "Still failing when releasing left grip trigger after scene reload; guard OVRInput handle.",
            "severity": "high",
            "status": "open",
            "timestamp_iso": "2026-12-11T06:00:00Z",
            "match_score": 9,
        }
    ]
    sample_alerts = alerts if alerts is not None else [
        {
            "type": "recurring_topic",
            "title": "Recurring Topic Detected (4+ related past threads)",
            "detail": "emberfall-vr haptics hit friction across AGY & Muse before.",
        }
    ]

    class _MockVaultHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            pass

        def do_GET(self):
            hit_paths.append(self.path)
            if delay_sec > 0:
                time.sleep(delay_sec)
            if self.path.startswith("/api/continuity/overview"):
                payload = {"counts": {"unfinished_open": len(sample_warnings)}, "items": sample_warnings}
            else:
                payload = {
                    "query": self.path,
                    "breakage_warnings": sample_warnings,
                    "repetition_alerts": sample_alerts,
                    "related_memories": [
                        {
                            "id": "agy:mock-1",
                            "family": "agy",
                            "profile": "agy-cli",
                            "project": "emberfall-vr",
                            "title": "Emberfall OpenXR shader pass",
                            "outcome_status": "High-Friction / Stalled",
                            "friction_score": 62.0,
                            "started_iso": "2026-12-10T22:00:00Z",
                            "relevance": 11.5,
                        }
                    ],
                    "innovation_ideas": [],
                    "injectable_brief": "<CHRONICLE_CONTINUITY_BRIEF>Emberfall guardrail</CHRONICLE_CONTINUITY_BRIEF>",
                }
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockVaultHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{port}", hit_paths


def test_vault_continuity_bridge_ttl_cache_refresh_and_offline_timeout(
    live_server: str,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    srv, vault_url, hit_paths = _start_mock_vault_server()
    try:
        monkeypatch.setenv("ZOTH_VAULT_URL", vault_url)
        bridge.invalidate_vault_cache()

        # 1. First HTTP call populates cache from mock Chronicle Vault
        st1, d1 = _http_json(live_server, "/api/continuity/project?q=emberfall-vr&project=emberfall-vr")
        assert st1 == 200 and d1["ok"] is True and d1["vault_online"] is True
        assert d1["cached"] is False
        assert d1["open_loops_count"] == 1 and d1["high_severity_count"] == 1
        assert "OpenXR haptics" in d1["breakage_warnings"][0]["title"]
        assert len(d1["warning_lines"]) >= 1
        assert len(hit_paths) == 1

        # 2. Second identical call hits TTL cache (zero extra HTTP calls)
        st2, d2 = _http_json(live_server, "/api/continuity/project?q=emberfall-vr&project=emberfall-vr")
        assert st2 == 200 and d2["vault_online"] is True and d2["cached"] is True
        assert len(hit_paths) == 1

        # 3. refresh=1 bypasses TTL cache cleanly
        st3, d3 = _http_json(live_server, "/api/continuity/project?q=emberfall-vr&project=emberfall-vr&refresh=1")
        assert st3 == 200 and d3["vault_online"] is True and d3["cached"] is False
        assert len(hit_paths) == 2

        # 4. Empty query falls back to open unfinished overview from Vault
        st_ov, d_ov = _http_json(live_server, "/api/continuity/project")
        assert st_ov == 200 and d_ov["vault_online"] is True and d_ov["open_loops_count"] == 1
        assert any(p.startswith("/api/continuity/overview") for p in hit_paths)

        # 5. CLI continuity command reaches HTTP endpoint seamlessly
        rc_cont = cli.run_cli(["--url", live_server, "continuity", "emberfall-vr", "--project", "emberfall-vr"])
        assert rc_cont == 0
        cli_cont = json.loads(capsys.readouterr().out)
        assert cli_cont["vault_online"] is True and cli_cont["open_loops_count"] == 1

        # 6. MCP tool autobot_project_continuity uses the same TTL bridge
        mcp_res = mcp_server.handle_rpc_request({
            "jsonrpc": "2.0",
            "id": 77,
            "method": "tools/call",
            "params": {"name": "autobot_project_continuity", "arguments": {"query": "emberfall-vr", "project": "emberfall-vr"}},
        })
        assert mcp_res is not None and mcp_res["result"]["isError"] is False
        mcp_data = json.loads(mcp_res["result"]["content"][0]["text"])
        assert mcp_data["vault_online"] is True and mcp_data["open_loops_count"] == 1
    finally:
        srv.shutdown()
        srv.server_close()

    # 6. Offline Vault graceful fallback + negative backoff cache (no error thrown)
    monkeypatch.setenv("ZOTH_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_vault_cache()
    t0 = time.monotonic()
    st_off, d_off = _http_json(live_server, "/api/continuity/project?q=emberfall-vr")
    elapsed_off = time.monotonic() - t0
    assert st_off == 200 and d_off["ok"] is True and d_off["vault_online"] is False
    assert d_off["fallback"] is True and d_off["open_loops_count"] == 0
    assert elapsed_off < 1.2

    # 7. Slow / hanging Vault server obeys strict <=1.0s timeout gracefully
    slow_srv, slow_url, _ = _start_mock_vault_server(delay_sec=2.0)
    try:
        monkeypatch.setenv("ZOTH_VAULT_URL", slow_url)
        bridge.invalidate_vault_cache()
        t_start = time.monotonic()
        res_slow = bridge.fetch_vault_continuity("emberfall-vr", timeout=0.35)
        elapsed_slow = time.monotonic() - t_start
        assert res_slow["ok"] is True and res_slow["vault_online"] is False and res_slow["fallback"] is True
        assert elapsed_slow < 1.2
    finally:
        slow_srv.shutdown()
        slow_srv.server_close()


def test_handoffs_and_forged_evolved_bot_prompts_enriched_from_vault_with_offline_grace(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    srv, vault_url, _ = _start_mock_vault_server()
    try:
        monkeypatch.setenv("ZOTH_VAULT_URL", vault_url)
        bridge.invalidate_vault_cache()

        # 1. Cross-agent handoffs enriched with matching Vault continuity loops
        snap_agy = context_monitor.build_synthetic_snapshot({
            "session_id": "agy:ho-v230-1",
            "runtime": "agy",
            "prompt": "Fix shader compilation in ~/NullAITech/emberfall-vr",
            "turn_count": 4,
            "mutation_count": 3,
            "context_fill_ratio": 0.50,
            "duration_min": 10.0,
        })
        snap_muse = context_monitor.build_synthetic_snapshot({
            "session_id": "muse:ho-v230-2",
            "runtime": "muse",
            "prompt": "Fix OpenXR haptics in ~/NullAITech/emberfall-vr",
            "turn_count": 5,
            "mutation_count": 4,
            "context_fill_ratio": 0.65,
            "duration_min": 12.0,
        })
        v1 = governor.evaluate_session(snap_agy, cross_agent_runtimes=["agy", "muse"])
        v2 = governor.evaluate_session(snap_muse, cross_agent_runtimes=["agy", "muse"])
        base_handoffs = governor.compute_cross_agent_handoffs([v1, v2])
        enriched_handoffs, vault_online = bridge.enrich_handoffs_with_vault(base_handoffs)
        assert vault_online is True
        assert len(enriched_handoffs) == 1
        vc = enriched_handoffs[0]["vault_continuity"]
        assert vc["vault_online"] is True
        assert vc["open_loops_count"] == 1
        assert vc["high_severity_count"] == 1
        assert "OpenXR haptics" in vc["warning_lines"][0]

        # 2. Forging a bot injects Chronicle Vault Continuity Guardrails into prompt & pinned memories
        bp = v2["blueprint"]
        assert bp is not None
        forged = bridge.forge_or_evolve_bot(bp, action="FORGE_BOT", session_id="muse:ho-v230-2", sync_to_bot_os=False)
        assert forged["ok"] is True
        assert forged["vault_continuity"]["vault_online"] is True
        assert "Chronicle Vault Continuity Guardrails:" in forged["bot"]["system_prompt"]
        assert "OpenXR haptics" in forged["bot"]["system_prompt"]
        assert any("[Vault Continuity]" in m for m in forged["bot"]["pinned_memories"])
        assert forged["ledger_event"]["vault_loops_injected"] == 1

        # 3. Evolving the same bot is idempotent (does not duplicate the Guardrails heading)
        evolved = bridge.forge_or_evolve_bot(
            forged["bot"],
            action="EVOLVE_BOT",
            session_id="agy:ho-v230-1",
            evolution_delta=["Verified Unity Quest build green"],
            sync_to_bot_os=False,
        )
        assert evolved["ok"] is True
        assert evolved["bot"]["system_prompt"].count("Chronicle Vault Continuity Guardrails:") == 1
    finally:
        srv.shutdown()
        srv.server_close()

    # 4. Offline Vault: forging still succeeds seamlessly with clean fallback metadata
    monkeypatch.setenv("ZOTH_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_vault_cache()
    snap_offline = context_monitor.build_synthetic_snapshot({
        "session_id": "agy:offline-vault-forge",
        "runtime": "agy",
        "prompt": "Build zero-dependency daemon in ~/NullAITech/offline-relay",
        "turn_count": 5,
        "mutation_count": 4,
        "context_fill_ratio": 0.44,
    })
    v_off = governor.evaluate_session(snap_offline)
    res_off = bridge.forge_or_evolve_bot(v_off["blueprint"], action="FORGE_BOT", session_id="agy:offline-vault-forge", sync_to_bot_os=False)
    assert res_off["ok"] is True
    assert res_off["vault_continuity"]["vault_online"] is False
    assert "Chronicle Vault Continuity Guardrails:" not in res_off["bot"]["system_prompt"]


def test_http_handoffs_and_forge_enrichment_with_live_mock_vault(
    live_server: str,
    monkeypatch: pytest.MonkeyPatch,
):
    srv, vault_url, _ = _start_mock_vault_server()
    try:
        monkeypatch.setenv("ZOTH_VAULT_URL", vault_url)
        bridge.invalidate_vault_cache()

        # Inject two live-evaluated cross-agent sessions (AGY + Muse) on emberfall-vr into ENGINE
        snap_a = context_monitor.build_synthetic_snapshot({
            "session_id": "agy:http-ho-1",
            "runtime": "agy",
            "prompt": "Tune Quest shaders in ~/NullAITech/emberfall-vr",
            "turn_count": 4,
            "mutation_count": 3,
            "context_fill_ratio": 0.48,
            "duration_min": 9.0,
        })
        snap_m = context_monitor.build_synthetic_snapshot({
            "session_id": "muse:http-ho-2",
            "runtime": "muse",
            "prompt": "Fix OpenXR haptics in ~/NullAITech/emberfall-vr",
            "turn_count": 5,
            "mutation_count": 5,
            "context_fill_ratio": 0.66,
            "duration_min": 14.0,
        })
        va = governor.evaluate_session(snap_a, cross_agent_runtimes=["agy", "muse"])
        vm = governor.evaluate_session(snap_m, cross_agent_runtimes=["agy", "muse"])
        with server.ENGINE._lock:
            server.ENGINE._verdicts = [va, vm]
            server.ENGINE._verdicts_by_id = {v["session_id"]: v for v in [va, vm]}
            server.ENGINE._last_scan_ts = time.time()

        st_ho, ho = _http_json(live_server, "/api/handoffs")
        assert st_ho == 200 and ho["ok"] is True and ho["vault_online"] is True
        assert ho["count"] == 1
        h0 = ho["handoffs"][0]
        assert h0["entity"] == "emberfall-vr"
        assert h0["vault_continuity"]["vault_online"] is True
        assert h0["vault_continuity"]["open_loops_count"] == 1
        assert "OpenXR haptics" in h0["vault_continuity"]["warning_lines"][0]

        st_fg, fg = _http_json(
            live_server,
            "/api/forge",
            method="POST",
            body={"session_id": "muse:http-ho-2", "sync_to_bot_os": False},
        )
        assert st_fg == 201 and fg["ok"] is True
        assert fg["vault_continuity"]["vault_online"] is True
        assert "Chronicle Vault Continuity Guardrails:" in fg["bot"]["system_prompt"]
    finally:
        srv.shutdown()
        srv.server_close()
