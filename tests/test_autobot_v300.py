#!/opt/zothos-ai-env/bin/python3
"""v3.0.0 Verification Suite: CWE-22 CLI URL scheme guard, /api/analytics, /api/alerts/clear,
CLI table/analytics parity, and deep branch coverage across cli, server, bridge & governor."""

from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bridge
import cli
import context_monitor
import git_enricher
import governor
import server


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_BOT_OS_URL", "http://127.0.0.1:19999")
    monkeypatch.setenv("ZOTH_VAULT_URL", "http://127.0.0.1:19998")
    monkeypatch.setenv("ZOTH_AUTOBOT_DISABLE_GIT_ENRICH", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    bridge.invalidate_bot_os_cache()
    bridge.invalidate_vault_cache()
    context_monitor.clear_monitor_caches()
    git_enricher.clear_cache()
    server.ENGINE = server.AutoBotEngine()
    yield tmp_path
    server.ENGINE.stop_watcher()


@pytest.fixture()
def live_server(isolated_env: Path):
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}", port
    server.ENGINE.stop_watcher()
    httpd.shutdown()
    httpd.server_close()
    t.join(timeout=2.0)


def _req(base: str, path: str, *, method: str = "GET", body: Any = None):
    hdrs: dict[str, str] = {}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        hdrs["Content-Type"] = "application/json"
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return resp.status, json.loads(raw)
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read().decode("utf-8", errors="replace"))


def test_v300_cli_blocks_non_http_url_schemes_cwe22(capsys: pytest.CaptureFixture[str]):
    for evil_url in ["file:///etc/passwd", "ftp://127.0.0.1:21", "gopher://127.0.0.1:70"]:
        code, raw = cli._http_call(evil_url, "/health")
        assert code == 0
        parsed = json.loads(raw)
        assert parsed["ok"] is False and parsed["error"] == "disallowed_url_scheme"

    rc = cli.run_cli(["--url", "file:///etc/passwd", "status"])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "disallowed_url_scheme"


def test_v300_analytics_endpoint_alerts_clear_and_cli_parity(
    live_server,
    capsys: pytest.CaptureFixture[str],
):
    base, _ = live_server

    # 1. GET /api/analytics returns runtime breakdown, archetype distribution, block rate & precision
    code, an = _req(base, "/api/analytics?refresh=1")
    assert code == 200 and an["ok"] is True
    assert an["version"] == server.VERSION
    assert an["total_sessions"] >= 1
    assert 0.0 <= an["overbot_block_rate_pct"] <= 100.0
    assert 0.0 <= an["operator_precision_pct"] <= 100.0
    assert len(an["runtime_breakdown"]) == 3
    assert len(an["archetype_distribution"]) >= 1

    # 2. POST /api/alerts/clear drains buffered transition alerts cleanly
    code_al, al_before = _req(base, "/api/alerts")
    assert code_al == 200 and al_before["count"] >= 1
    code_cl, cl_res = _req(base, "/api/alerts/clear", method="POST", body={})
    assert code_cl == 200 and cl_res["ok"] is True and cl_res["cleared"] >= 1
    code_after, al_after = _req(base, "/api/alerts")
    assert code_after == 200 and al_after["count"] == 0

    # 3. CLI analytics in both --local and daemon HTTP mode
    assert cli.run_cli(["--local", "analytics"]) == 0
    local_an = json.loads(capsys.readouterr().out)
    assert local_an["ok"] is True and len(local_an["runtime_breakdown"]) == 3

    assert cli.run_cli(["--url", base, "analytics"]) == 0
    http_an = json.loads(capsys.readouterr().out)
    assert http_an["ok"] is True and http_an["version"] == server.VERSION


def test_v300_cli_table_edge_cases_and_flag_hoisting(capsys: pytest.CaptureFixture[str]):
    # Unknown command table fallback & error payload fallback
    assert "err" in cli._format_table("scan", {"ok": False, "err": 1})
    assert "custom" in cli._format_table("unknown_cmd", {"ok": True, "custom": 42})
    assert "(no transition alerts" in cli._format_table("alerts", {"ok": True, "alerts": []})
    assert "(zero active cross-agent" in cli._format_table("handoffs", {"ok": True, "handoffs": [], "vault_online": False})

    # Table formatting for non-empty handoffs & bots
    ho_tbl = cli._format_table("handoffs", {
        "ok": True,
        "vault_online": True,
        "handoffs": [{"entity": "war-of-zoth", "runtimes": ["agy", "muse"], "urgency": "CRITICAL", "recommended_action": "FORGE_SHARED_BOT"}],
    })
    assert "war-of-zoth" in ho_tbl and "AGY<->MUSE" in ho_tbl
    bot_tbl = cli._format_table("bots", {
        "ok": True,
        "bot_os_online": True,
        "bots": [{"id": "war-of-zoth", "source": "zoth-bot-os", "pinned_memories": ["m1", "m2"], "name": "War of Zoth"}],
    })
    assert "war-of-zoth" in bot_tbl and "War of Zoth" in bot_tbl

    # _emit_output raw non-JSON string with table=True falls back cleanly to raw print
    cli._emit_output("scan", "plain text line", table=True)
    assert "plain text line" in capsys.readouterr().out

    # _hoist_global_flags preserves --url=..., --table, and args after --
    hoisted = cli._hoist_global_flags(["scan", "--runtime", "muse", "--url=http://127.0.0.1:8192", "--table", "--", "--local"])
    assert hoisted[:2] == ["--url=http://127.0.0.1:8192", "--table"]
    assert hoisted[-2:] == ["--", "--local"]


def test_v300_governor_edge_cases_snooze_cooldown_and_budget_exhaustion(isolated_env: Path):
    now = 1_797_050_000.0
    snap = context_monitor.build_synthetic_snapshot({
        "session_id": "agy:edge-sprint",
        "prompt": "Build Unity OpenXR shaders in ~/NullAITech/war-of-zoth",
        "runtime": "agy",
        "turn_count": 6,
        "mutation_count": 6,
        "error_count": 2,
        "context_fill_ratio": 0.48,
    })
    pol = governor.GovernorPolicy(max_spawns_per_hour=2, cooldown_sec=180)

    # 1. Snoozed entity suppresses forging -> HOLD_OBSERVE
    v_snooze = governor.evaluate_session(snap, policy=pol, snoozed_entities={"war-of-zoth": now + 3600.0}, now=now)
    assert v_snooze["decision"] == "HOLD_OBSERVE"
    assert any("snoozed" in g.lower() for g in v_snooze["anti_overbot_guards"])

    # 2. Recent spawn cooldown blocks immediate re-forge -> INCUBATING
    v_cool = governor.evaluate_session(
        snap,
        policy=pol,
        session_memory={"decision": "INCUBATING", "dwell_ticks": 3, "dominant_entity": "war-of-zoth"},
        recent_spawn_timestamps=[now - 30.0],
        now=now,
    )
    assert v_cool["decision"] == "INCUBATING"

    # 3. Hourly spawn budget exhausted -> INCUBATING
    v_bud = governor.evaluate_session(
        snap,
        policy=pol,
        session_memory={"decision": "INCUBATING", "dwell_ticks": 3, "dominant_entity": "war-of-zoth"},
        recent_spawn_timestamps=[now - 400.0, now - 800.0],
        now=now,
    )
    assert v_bud["decision"] == "INCUBATING"
