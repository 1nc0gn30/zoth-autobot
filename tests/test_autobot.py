#!/opt/zothos-ai-env/bin/python3
"""Comprehensive verification suite proving Zoth AutoBot never over-bots and never under-bots."""

from __future__ import annotations

import json
import os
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
import governor
import server
import synthesizer


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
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


def test_never_duplicates_existing_bot_routes_or_evolves_instead():
    existing = [{
        "id": "zoth-bot-os",
        "name": "Zoth Bot OS",
        "memory_tag": "bot:zoth-bot-os",
        "project_path": "/home/zoth/NullAITech/zoth-bot-os",
        "keywords": ["zoth-bot-os", "android"],
        "system_prompt": "Project bot for Zoth Bot OS.",
    }]
    # Light read-only check -> ROUTE_EXISTING
    light = context_monitor.build_synthetic_snapshot({
        "prompt": "Check status of ~/NullAITech/zoth-bot-os",
        "turn_count": 1,
        "mutation_count": 0,
        "context_fill_ratio": 0.12,
    })
    v_route = governor.evaluate_session(light, existing_bots=existing)
    assert v_route["decision"] == "ROUTE_EXISTING"
    assert v_route["matched_bot"]["id"] == "zoth-bot-os"

    # Deep mutation + verified build -> EVOLVE_BOT (never FORGE_BOT duplicate)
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
    # Even on dwell tick 1, pre-compaction rescue bypasses dwell wait so memory is not lost!
    verdict = governor.evaluate_session(snap, session_memory={})
    assert verdict["decision"] == "FORGE_BOT"
    assert verdict["timing_phase"] == "PRE_COMPACTION_RESCUE"
    assert verdict["pre_compaction_rescue"] is True
    assert verdict["blueprint"]["archetype"] == "security_audit"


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
    # Tick 1 -> INCUBATING (dwell 1/2)
    v1 = governor.evaluate_session(snap, policy=pol, session_memory={})
    assert v1["decision"] == "INCUBATING"
    assert v1["dwell_ticks"] == 1

    # Tick 2 with budget exhausted -> still held in INCUBATING!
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

    # Tick 2 with available budget -> FORGE_BOT!
    v2_ok = governor.evaluate_session(
        snap,
        policy=pol,
        session_memory={"decision": "INCUBATING", "dwell_ticks": 1, "dominant_entity": "war-of-zoth"},
        recent_spawn_timestamps=[],
        now=now,
    )
    assert v2_ok["decision"] == "FORGE_BOT"
    assert v2_ok["blueprint"]["archetype"] == "game_sim"


def test_built_in_calibration_proof_suite_passes_100_percent():
    res = governor.run_calibration_suite()
    assert res["ok"] is True
    assert res["passed"] == res["total"] == 5
    assert res["accuracy_pct"] == 100.0


# ----------------------------------------------------------------------------
# 2. Real AGY Transcript Parser & Archetype Synthesis
# ----------------------------------------------------------------------------
def test_parse_real_agy_transcript_jsonl(tmp_path: Path):
    conv_dir = tmp_path / "abc12345-test" / ".system_generated" / "logs"
    conv_dir.mkdir(parents=True)
    tp = conv_dir / "transcript.jsonl"
    lines = [
        {"step_index": 0, "source": "USER", "type": "USER_INPUT", "created_at": "2026-12-10T01:00:00Z", "content": "Upgrade Android WebView bridge in ~/NullAITech/zoth-mobile-kit"},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-12-10T01:01:00Z", "model": "gemini-4-neon-high", "input_tokens": 35000, "cache_read_tokens": 12000, "output_tokens": 900, "thinking": "Inspecting MainActivity.java and build.gradle"},
        {"step_index": 2, "source": "MODEL", "type": "GENERIC", "created_at": "2026-12-10T01:03:00Z", "content": "Made 1 replacement in /home/zoth/NullAITech/zoth-mobile-kit/android/app/MainActivity.java\nCommand exited with code 0\n./gradlew testDebugUnitTest BUILD SUCCESSFUL"},
        {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "created_at": "2026-12-10T01:05:00Z", "model": "gemini-4-neon-high", "input_tokens": 95000, "cache_read_tokens": 25000, "output_tokens": 1200, "thinking": "Ready to verify APK"},
    ]
    tp.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")

    snap = context_monitor.parse_agy_transcript(tp)
    assert snap is not None
    assert snap.runtime == "agy"
    assert snap.current_context_tokens == 120_000
    assert snap.dominant_entity == "zoth-mobile-kit"
    assert snap.mutation_count >= 1
    assert len(snap.token_series) == 2
    assert any("gradlew" in c for c in snap.verified_commands)

    bp = synthesizer.synthesize_bot_blueprint(snap)
    assert bp["archetype"] == "mobile_native"
    assert bp["memory_tag"] == "bot:zoth-mobile-kit"
    assert "MainActivity.java" in bp["system_prompt"]


# ----------------------------------------------------------------------------
# 3. End-to-End HTTP Server, Adaptive Calibration & Forge Lifecycle
# ----------------------------------------------------------------------------
def test_http_health_overview_calibration_and_static_ui(live_server: str):
    st, health = _http_json(live_server, "/health")
    assert st == 200 and health["ok"] is True and health["service"] == "zoth-autobot" and health["version"] == "1.0.0"

    st_ov, ov = _http_json(live_server, "/api/overview?refresh=1")
    assert st_ov == 200 and ov["ok"] is True
    assert ov["summary"]["total_sessions"] == 5
    assert len(ov["archetypes"]) == 8

    st_cal, cal = _http_json(live_server, "/api/calibration")
    assert st_cal == 200 and cal["passed"] == 5 and cal["accuracy_pct"] == 100.0

    # Verify static index.html serves cleanly with Schema.org & Buy Us a Coffee link
    with urllib.request.urlopen(f"{live_server}/", timeout=5.0) as resp:
        html = resp.read().decode("utf-8")
        assert resp.status == 200
        assert "application/ld+json" in html
        assert "https://buy.stripe.com/3cIfZg27PdKo2D64Ocfw40X" in html
        assert "GG2eQbVh8ut1BK6j1A2tz7pSySdLpD38BgyEhGcxdXoK" in html


def test_http_evaluate_forge_feedback_and_policy_tuning(live_server: str):
    # 1. Evaluate custom deep sprint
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
    assert st == 200 and ev["ok"] is True
    assert ev["verdict"]["decision"] == "FORGE_BOT"
    bp = ev["verdict"]["blueprint"]
    assert bp["id"] == "mesh-router"

    # 2. Forge blueprint via /api/forge
    st_f, forged = _http_json(live_server, "/api/forge", method="POST", body={"blueprint": bp, "session_id": "sim:mesh"})
    assert st_f == 201 and forged["ok"] is True and forged["bot"]["id"] == "mesh-router"

    # 3. Subsequent evaluation on same repo now deduplicates cleanly (never FORGE_BOT again!)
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

    # 4. Feedback 'dismiss_overbot' tightens threshold + snoozes entity
    st_fb, fb = _http_json(
        live_server,
        "/api/feedback",
        method="POST",
        body={"feedback_type": "dismiss_overbot", "entity": "noisy-project"},
    )
    assert st_fb == 200 and fb["new_threshold"] > fb["old_threshold"]
    assert "noisy-project" in fb["snoozed_entities"]

    # 5. Feedback 'force_underbot' lowers threshold cleanly
    st_fb2, fb2 = _http_json(
        live_server,
        "/api/feedback",
        method="POST",
        body={"feedback_type": "force_underbot", "entity": "noisy-project"},
    )
    assert st_fb2 == 200 and fb2["new_threshold"] < fb2["old_threshold"]
    assert "noisy-project" not in fb2["snoozed_entities"]

    # 6. Policy update & Ledger audit trail
    st_pol, pol = _http_json(live_server, "/api/policy", method="POST", body={"mode": "autonomous", "max_spawns_per_hour": 6})
    assert st_pol == 200 and pol["policy"]["mode"] == "autonomous" and pol["policy"]["max_spawns_per_hour"] == 6

    st_led, led = _http_json(live_server, "/api/ledger")
    assert st_led == 200 and led["count"] >= 4
