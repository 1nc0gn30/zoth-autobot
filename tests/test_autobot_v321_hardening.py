"""Regression tests for all adversarial code-review security, concurrency & UX hardening fixes."""
from __future__ import annotations

import http.client
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bridge
import cli
import context_monitor
import governor
import notify
import peers
import server


def test_ssrf_ipv6_mapped_metadata_6to4_port_and_redirect_blocking():
    # IPv6 IPv4-mapped metadata, 6to4, Teredo, 0.0.0.0/8, invalid port, empty labels MUST be blocked
    for bad in (
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://[::ffff:a9fe:a9fe]/",
        "http://[::ffff:8.8.8.8]/",
        "http://[2002:0808:0808::1]/",
        "http://[2001:0:4136:e378:8000:63bf:3fff:fdd2]/",
        "http://0.1.2.3:8080/hook",
        "http://127.0.0.1:abc/hook",
        "http://127.0.0.1:99999/hook",
        "http://.ts.net/hook",
        "http://.local/hook",
    ):
        ok, err = notify.validate_webhook_url(bad)
        assert ok is False and err, f"Expected SSRF bypass blocked for {bad!r}"

    # Legitimate IPv4-mapped loopback & Tailscale CGNAT still allowed
    assert notify.validate_webhook_url("http://[::ffff:127.0.0.1]:9000/hook")[0] is True
    assert notify.validate_webhook_url("http://[::ffff:100.64.0.1]:8192/hook")[0] is True

    # HTTP 302 redirect from loopback MUST NOT be followed by notify.send_webhook_sync OR peers.probe_peer
    target_hits: list[str] = []

    class _TargetH(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *a: Any) -> None:
            return

        def do_GET(self) -> None:
            target_hits.append("GET")
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"service":"zoth-autobot","version":"3.2.0"}')

        def do_POST(self) -> None:
            target_hits.append("POST")
            self.send_response(200)
            self.end_headers()

    t_srv = HTTPServer(("127.0.0.1", 0), _TargetH)
    t_port = t_srv.server_address[1]
    threading.Thread(target=t_srv.serve_forever, daemon=True).start()

    class _RedirH(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *a: Any) -> None:
            return

        def _redir(self) -> None:
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{t_port}/leaked")
            self.end_headers()

        do_GET = _redir
        do_POST = _redir

    r_srv = HTTPServer(("127.0.0.1", 0), _RedirH)
    r_port = r_srv.server_address[1]
    threading.Thread(target=r_srv.serve_forever, daemon=True).start()

    try:
        res_wh = notify.send_webhook_sync(f"http://127.0.0.1:{r_port}/hook", {"kind": "TEST"}, secret="topsecret")
        assert res_wh["ok"] is False and res_wh["status"] == 302
        res_pr = peers.probe_peer(f"http://127.0.0.1:{r_port}")
        assert res_pr["online"] is False
        assert target_hits == [], f"Redirect target was illegally contacted: {target_hits}"
    finally:
        r_srv.shutdown()
        r_srv.server_close()
        t_srv.shutdown()
        t_srv.server_close()


def test_infinity_nan_json_transfer_encoding_quarantine_and_import_safety(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_BOT_OS_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ZOTH_AUTOBOT_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_vault_cache()

    # Corrupt governor_state.json is quarantined instead of silently wiped
    st_path = bridge._state_file()
    st_path.parent.mkdir(parents=True, exist_ok=True)
    st_path.write_text("{corrupt-json", encoding="utf-8")
    loaded = bridge.load_state()
    assert loaded["policy"]["mode"] == "copilot"
    quarantined = list(st_path.parent.glob("governor_state.corrupt.*"))
    assert len(quarantined) == 1

    # import_state_bundle rejects/strips Infinity snooze, restores calibration & sanitizes pinned_memories type
    res_imp = bridge.import_state_bundle({
        "schema": "zoth-autobot-state/v1",
        "snoozed_entities": {"inf_ent": float("inf"), "valid-ent": time.time() + 99999999},
        "calibration": {"accepted": 7},
        "local_bots": {"myrepo": {"id": "myrepo", "name": "My Repo", "pinned_memories": 123, "skills": "bad"}},
    })
    assert res_imp["ok"] is True
    st = bridge.load_state()
    assert "inf-ent" not in st["snoozed_entities"]
    assert st["snoozed_entities"]["valid-ent"] <= time.time() + bridge.MAX_SNOOZE_MINUTES * 60.0 + 5.0
    assert st["calibration"]["accepted"] == 7
    assert st["local_bots"]["myrepo"]["pinned_memories"] == []
    assert st["local_bots"]["myrepo"]["skills"] == []

    # HTTP server rejects Infinity/NaN JSON bodies and non-exact Transfer-Encoding -> 400 (never 500)
    server.ENGINE = server.AutoBotEngine()
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("POST", "/api/policy", body=b'{"min_dwell_ticks": Infinity}', headers={"Content-Type": "application/json"})
        r_inf = conn.getresponse()
        r_inf.read()
        assert r_inf.status == 400

        conn.request("POST", "/api/policy", headers={"Content-Type": "application/json", "Transfer-Encoding": "gzip, chunked"})
        r_te = conn.getresponse()
        r_te.read()
        assert r_te.status == 400
        conn.close()

        # Read-only scan (persist_state=False) populates alert ring buffer WITHOUT swallowing subsequent SSE/webhook dispatch
        eng = server.AutoBotEngine()
        dispatched: list[str] = []
        orig_broadcast = eng._broadcast
        eng._broadcast = lambda ev, pl: (dispatched.append(ev), orig_broadcast(ev, pl))
        eng.scan_and_evaluate(allow_autonomous=False, persist_state=False)
        alerts = eng.get_alerts()
        assert len(alerts) > 0
        assert len({a["id"] for a in alerts}) == len(alerts)
        assert "alert" not in dispatched
        eng.scan_and_evaluate(allow_autonomous=False, persist_state=True)
        assert "alert" in dispatched

        # CLI HTTP-mode exit code 1 when HTTP 200 payload has ok: false + --probe flag hoisting
        assert cli._hoist_global_flags(["peers", "--probe", "--local"]) == ["--local", "peers", "--probe"] or cli._hoist_global_flags(["peers", "--probe", "http://127.0.0.1:1", "--local"]) == ["--local", "peers", "--probe", "http://127.0.0.1:1"]
        rc_fail = cli.run_cli(["--url", f"http://127.0.0.1:{port}", "peers", "--probe", "http://127.0.0.1:1"])
        assert rc_fail == 1
    finally:
        server.ENGINE.stop_watcher()
        httpd.shutdown()
        httpd.server_close()


def test_replay_retains_final_step_hermes_profile_subagents_and_peers_zero_health(tmp_path: Path):
    # 1. Replay retains final state even when >16 compacted points exist
    series = [{"step": i, "tokens": 50000 + i * 5000, "compacted": True} for i in range(22)]
    snap = context_monitor.build_synthetic_snapshot({"prompt": "Build ~/NullAITech/zoth-autobot", "context_fill_ratio": 0.80})
    snap.token_series = series
    rep = governor.replay_session_trajectory(snap, max_steps=12)
    assert rep["timeline"][-1]["step"] == 21

    # 2. sweep_threshold_sensitivity handles non-dict policy_overrides cleanly
    sw = governor.sweep_threshold_sensitivity({"prompt": "Build ~/NullAITech/zoth-autobot", "policy_overrides": "not-a-dict"})
    assert sw["ok"] is True

    # 3. peers.summarize_local_node preserves legitimate 0 fleet_health_score
    node = peers.summarize_local_node({"summary": {"fleet_health_score": 0}})
    assert node["fleet_health_score"] == 0

    # 4. Named Hermes profile counts subagents accurately
    db = tmp_path / "state.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, model TEXT, cwd TEXT, started_at REAL, last_activity_at REAL, message_count INT, tool_call_count INT, input_tokens INT, output_tokens INT, cache_read_tokens INT, api_call_count INT, parent_session_id TEXT, source TEXT)")
    now = time.time()
    conn.execute("INSERT INTO sessions VALUES ('p1','Main','gemini-3.8-flash-high','',?,?,6,2,10000,500,0,1,'','cli')", (now - 100, now - 10))
    conn.execute("INSERT INTO sessions VALUES ('c1','Subagent: child','gemini-3.8-flash-high','',?,?,2,1,2000,100,0,1,'p1','subagent')", (now - 90, now - 5))
    conn.commit()
    conn.close()
    snaps = context_monitor._scan_hermes_db(db_path=db, profile_name="dev-prof", limit=5, max_age_sec=0)
    prim = next(s for s in snaps if not s.is_subagent)
    assert prim.session_id == "hermes:dev-prof:p1"
    assert prim.subagent_count == 1
