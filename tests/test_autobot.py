#!/opt/zothos-ai-env/bin/python3
"""Comprehensive v2.0.0 verification suite for Zoth AutoBot."""

from __future__ import annotations

import json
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
import context_monitor
import git_enricher
import governor
import lifecycle
import mcp_server
import server
import synthesizer


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    context_monitor.clear_monitor_caches()
    git_enricher.clear_cache()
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


def test_built_in_7_scenario_calibration_proof_suite_passes_100_percent():
    res = governor.run_calibration_suite()
    assert res["ok"] is True
    assert res["passed"] == res["total"] == 7
    assert res["accuracy_pct"] == 100.0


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


def test_git_enricher_reads_live_repo_metadata():
    git_enricher.clear_cache()
    info = git_enricher.enrich_workspace(str(ROOT))
    assert info["available"] is True
    assert info["is_git"] is True
    assert info["branch"] == "main"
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

    list_resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"autobot_scan_windows", "autobot_evaluate_context", "autobot_forge_bot", "autobot_feedback", "autobot_fleet_audit", "autobot_calibration_prove"} <= tool_names

    prove_resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "autobot_calibration_prove", "arguments": {}}})
    assert prove_resp["result"]["isError"] is False
    parsed = json.loads(prove_resp["result"]["content"][0]["text"])
    assert parsed["passed"] == 7 and parsed["accuracy_pct"] == 100.0


# ----------------------------------------------------------------------------
# 4. End-to-End HTTP Server, Fleet Merge, Export & Calibration Lifecycle
# ----------------------------------------------------------------------------
def test_http_health_overview_calibration_export_and_static_ui(live_server: str):
    st, health = _http_json(live_server, "/health")
    assert st == 200 and health["ok"] is True and health["service"] == "zoth-autobot" and health["version"] == "2.0.0"

    st_ov, ov = _http_json(live_server, "/api/overview?refresh=1")
    assert st_ov == 200 and ov["ok"] is True
    assert ov["summary"]["total_sessions"] == 7
    assert "monitor_metrics" in ov and "fleet_hygiene" in ov
    assert len(ov["archetypes"]) == 8

    st_cal, cal = _http_json(live_server, "/api/calibration")
    assert st_cal == 200 and cal["passed"] == 7 and cal["accuracy_pct"] == 100.0

    # Export Markdown blueprint
    with urllib.request.urlopen(f"{live_server}/api/export/blueprint/sim:deep-sprint?format=md", timeout=5.0) as resp:
        md = resp.read().decode("utf-8")
        assert resp.status == 200 and "# War Of Zoth" in md and "## System Prompt" in md

    with urllib.request.urlopen(f"{live_server}/", timeout=5.0) as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "application/ld+json" in html
        assert "v2.0.0" in html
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
