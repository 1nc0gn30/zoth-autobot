"""Focused edge-case, error-path & operational resilience tests for Zoth AutoBot v3.0.0."""
from __future__ import annotations

import http.client
import io
import json
import os
import queue
import sqlite3
import sys
import threading
import time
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
import diagnostics
import governor
import mcp_server
import server


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _start_test_server(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_BOT_OS_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ZOTH_AUTOBOT_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_vault_cache()
    server.ENGINE = server.AutoBotEngine()
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    return httpd, port, f"http://127.0.0.1:{port}"


def _stop_test_server(httpd: server.QuietThreadingHTTPServer) -> None:
    server.ENGINE.stop_watcher()
    httpd.shutdown()
    httpd.server_close()


# ---------------------------------------------------------------------------
# 1. context_monitor edge cases: incremental JSONL, large window, Muse & Hermes
# ---------------------------------------------------------------------------

def test_read_appended_jsonl_edge_cases(tmp_path: Path):
    p = tmp_path / "events.jsonl"
    # Trailing JSON line without newline
    p.write_text('{"kind":"ok","seq":1}', encoding="utf-8")
    recs, new_off = context_monitor._read_appended_jsonl(p, 0)
    assert len(recs) == 1 and recs[0]["seq"] == 1
    assert new_off == p.stat().st_size

    # Partial incomplete write without newline preserves offset
    with p.open("ab") as fh:
        fh.write(b'{"partial": ')
    recs2, off2 = context_monitor._read_appended_jsonl(p, new_off)
    assert recs2 == [] and off2 == new_off

    # Empty whitespace-only tail preserves offset
    p2 = tmp_path / "ws.jsonl"
    p2.write_text("   ", encoding="utf-8")
    assert context_monitor._read_appended_jsonl(p2, 0) == ([], 0)

    # Non-existent file returns empty & original offset
    assert context_monitor._read_appended_jsonl(tmp_path / "missing.jsonl", 12) == ([], 12)

    # Muse filter skips reasoning_summary_delta, encrypted_content & low-signal lines
    p3 = tmp_path / "muse.jsonl"
    p3.write_text(
        "\n".join([
            "not-json",
            '{"payload":{"event":{"kind":"reasoning_summary_delta","text":"hi"}}}',
            '{"payload":{"event":{"kind":"blob","encrypted_content":"abc"}}}',
            '{"payload":{"event":{"kind":"noop_noise"}}}',
            '{"payload":{"event":{"kind":"model_completed","encrypted_content":"ok","usage":{"input_tokens":500}}}}',
            '{"bad_json": ',
        ]) + "\n",
        encoding="utf-8",
    )
    m_recs, m_off = context_monitor._read_appended_jsonl(p3, 0, muse_filter=True)
    assert len(m_recs) == 1
    assert m_recs[0]["payload"]["event"]["kind"] == "model_completed"
    assert m_off == p3.stat().st_size

    # Delta exceeding INCR_MAX_DELTA_BYTES returns -1 fallback sentinel
    p4 = tmp_path / "big.jsonl"
    p4.write_bytes(b"x" * (context_monitor.INCR_MAX_DELTA_BYTES + 64))
    assert context_monitor._read_appended_jsonl(p4, 0) == ([], -1)


def test_read_jsonl_window_large_file_preserves_head_and_tail(tmp_path: Path):
    p = tmp_path / "huge.jsonl"
    pad = "a" * 4000
    lines = [json.dumps({"seq": i, "pad": pad}) for i in range(520)]  # > 2.0 MB
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert p.stat().st_size > 1_800_000
    recs = context_monitor._read_jsonl_window(p, max_lines=60)
    assert len(recs) <= 60
    assert recs[0]["seq"] == 0
    assert recs[-1]["seq"] == 519


def test_anchor_workspace_hint_denylist_and_muse_edge_events(tmp_path: Path):
    counts: Any = context_monitor.Counter()
    etypes: dict[str, str] = {}
    epaths: dict[str, str] = {}
    for bad in ("", "/", "/tmp", "/home", str(Path.home()), str(context_monitor.WORKSPACE_ROOT), "/opt/.hidden"):
        context_monitor._anchor_workspace_hint(bad, counts, etypes, epaths)
    assert not counts

    # Build a rich Muse session exercising route_facts, model_reconfigure, subagents, malformed token ints, >120 steps & subagent folder
    now = time.time()
    sess_dir = tmp_path / "2026" / "12" / "12" / "muse-edge-01"
    sess_dir.mkdir(parents=True)
    sub_dir = sess_dir / "subagent" / "child-01"
    sub_dir.mkdir(parents=True)
    # Cold old date dir to exercise dir_cutoff skip
    old_dir = tmp_path / "2024" / "01" / "01" / "ancient-01"
    old_dir.mkdir(parents=True)
    old_file = old_dir / "session.jsonl"
    old_file.write_text('{"ts": 1000}\n', encoding="utf-8")
    os.utime(old_dir.parent, (1_700_000_000, 1_700_000_000))

    ws_proj = str(tmp_path / "hyper-quantum-engine")
    events: list[dict[str, Any]] = [
        {"ts": now - 600, "payload_type": "runtime.session.route_facts", "payload": {"record": {"cwd": ws_proj}}},
        {"ts": now - 590, "payload_type": "runtime.model_reconfigure.completed", "payload": {"record": {"effective": {"model_id": "muse-spark-1.3"}}}},
        {"ts": now - 580, "payload_type": "subagent.control.spawn_accepted", "payload": {"record": {"child_session_id": "child-01"}}},
        {"ts": now - 570, "payload_type": "runtime.user_intent.accepted", "payload": {"refill_blocks": [{"text": f"Build {ws_proj} API and run pytest"}]}},
        {"ts": now - 560, "payload_type": "event", "payload": {"event": {"kind": "assistant_tool_calls_committed", "tool_calls": [
            {"name": "shell_exec", "args": "npm run build && pytest"},
            {"name": "read_file", "args": "server.py"},
            "non-dict-ignored",
        ]}}},
        {"ts": now - 550, "payload_type": "event", "payload": {"event": {"kind": "tool_result_batch_committed", "results": [
            {"estimated_prompt_tokens": "not-an-int", "text": "Build ok on hyper-quantum-engine"},
            {"estimated_prompt_tokens": 52000, "text": "Tests passed"},
            "ignored",
        ]}}},
        {"ts": now - 540, "payload_type": "event", "payload": {"event": {"kind": "goal_usage_attribution", "record": {
            "owner": {"owner_type": "main_root"},
            "quantity": {"input_tokens": 64000},
        }}}},
    ]
    # Add 125 model_completed records to exercise token_series > 120 downsampling
    for i in range(125):
        events.append({
            "ts": now - 500 + i * 2,
            "sequence": i + 1,
            "payload_type": "event",
            "payload": {"event": {"kind": "model_completed", "usage": {"input_tokens": 10000 + i * 400, "output_tokens": 120}}},
        })

    (sess_dir / "session.jsonl").write_text("\n".join(json.dumps(e) for e in events) + "\n", encoding="utf-8")
    sub_events = [
        {"ts": now - 100, "payload_type": "event", "payload": {"event": {"kind": "started", "prompt": "Workflow child completion protocol: audit hyper-quantum-engine"}}},
        {"ts": now - 90, "payload_type": "event", "payload": {"event": {"kind": "goal_usage_attribution", "record": {"owner": {"owner_type": "workflow_child"}, "quantity": {"input_tokens": 18000}}}}},
    ]
    (sub_dir / "session.jsonl").write_text("\n".join(json.dumps(e) for e in sub_events) + "\n", encoding="utf-8")

    snaps = context_monitor.scan_muse_sessions(
        sessions_root=tmp_path,
        tui_history_path=tmp_path / "missing.jsonl",
        runtime_root=tmp_path / "missing-rt",
        limit=5,
        include_subagents=True,
        max_age_sec=86400.0,
    )
    assert len(snaps) == 2
    primary = next(s for s in snaps if not s.is_subagent)
    child = next(s for s in snaps if s.is_subagent)
    assert primary.model == "muse-spark-1.3"
    assert len(primary.token_series) <= 80
    assert primary.mutation_count >= 1
    assert child.parent_session_id == "muse:muse-edge-01"

    # Second scan hits _MUSE_DIR_INDEX cache
    snaps2 = context_monitor.scan_muse_sessions(
        sessions_root=tmp_path,
        tui_history_path=tmp_path / "missing.jsonl",
        runtime_root=tmp_path / "missing-rt",
        limit=5,
        include_subagents=True,
        max_age_sec=86400.0,
    )
    assert len(snaps2) == 2

    # Home project markers recognize Unity/Quest (apks, Assets) & Makefile/Dockerfile projects outside ~/NullAITech
    for marker in ("apks", "Assets", "Makefile", "Dockerfile"):
        proj_dir = tmp_path / f"proj-{marker.lower()}"
        proj_dir.mkdir()
        target = proj_dir / marker
        if marker in {"apks", "Assets"}:
            target.mkdir()
        else:
            target.write_text("# marker\n", encoding="utf-8")
        assert context_monitor._is_home_project_dir(proj_dir) is True


def test_hermes_legacy_schema_and_corrupted_int_cells(tmp_path: Path):
    db = tmp_path / "legacy_state.db"
    conn = sqlite3.connect(str(db))
    # Minimal sessions schema WITHOUT started_at, last_activity_at, compacted column, plus string garbage in token columns
    conn.execute("""
        CREATE TABLE sessions (
            id TEXT PRIMARY KEY,
            title TEXT,
            model TEXT,
            cwd TEXT,
            message_count TEXT,
            tool_call_count TEXT,
            input_tokens TEXT,
            output_tokens TEXT,
            cache_read_tokens TEXT,
            api_call_count TEXT
        )
    """)
    conn.execute("CREATE TABLE messages (session_id TEXT, role TEXT, content TEXT)")
    conn.execute(
        "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        ("leg-1", "Refactor zoth-autobot", "gemini-3.8-flash-high", str(tmp_path / "zoth-autobot"), "bad", "oops", "nan", "bad", "0", "bad"),
    )
    conn.execute("INSERT INTO messages VALUES (?, ?, ?)", ("leg-1", "user", "Fix zoth-autobot server.py and run pytest"))
    conn.commit()
    conn.close()

    snaps = context_monitor.scan_hermes_sessions(db_path=db, limit=5, max_age_sec=0)
    assert len(snaps) == 1
    assert snaps[0].session_id == "hermes:leg-1"
    assert snaps[0].runtime == "hermes"


def test_synthetic_snapshot_string_messages_and_bad_opt_numbers():
    snap = context_monitor.build_synthetic_snapshot({
        "messages": ["Deploy ~/NullAITech/zoth-autobot", {"role": "tool", "content": "pytest passed"}],
        "context_fill_ratio": "not-a-float",
        "turn_count": "not-an-int",
        "mutation_count": True,  # bool rejected cleanly -> default
    })
    assert snap.turn_count >= 1
    assert snap.context_fill_ratio == 0.0


# ---------------------------------------------------------------------------
# 2. bridge, diagnostics & governor edge paths
# ---------------------------------------------------------------------------

def test_bridge_state_pruning_corrupt_recovery_and_vault_normalization(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    bridge.invalidate_vault_cache()
    st_path = bridge._state_file()
    st_path.parent.mkdir(parents=True, exist_ok=True)

    # Non-dict JSON recovers cleanly to default state
    st_path.write_text('["not", "a", "dict"]', encoding="utf-8")
    assert bridge.load_state()["policy"]["mode"] == "copilot"

    # Malformed JSON recovers cleanly to default state
    st_path.write_text("{corrupt json", encoding="utf-8")
    assert bridge.load_state()["policy"]["mode"] == "copilot"

    # Corrupt sub-structures & >MAX_FORGED_SESSIONS cap are pruned cleanly
    big_forged = {f"s-{i}": {"at": f"2026-12-12T00:{i:02d}:00Z"} for i in range(60)}
    st_path.write_text(json.dumps({
        "policy": {"mode": "copilot"},
        "calibration": "broken",
        "snoozed_entities": ["bad-type"],
        "recent_spawn_timestamps": "bad-type",
        "forged_sessions": big_forged,
    }), encoding="utf-8")
    loaded = bridge.load_state()
    assert isinstance(loaded["calibration"], dict)
    assert loaded["snoozed_entities"] == {}
    assert loaded["recent_spawn_timestamps"] == []
    assert len(loaded["forged_sessions"]) <= bridge.MAX_FORGED_SESSIONS

    # Normalize vault payload with from_overview=True and full nested lists + non-dict garbage
    norm = bridge._compact_vault_payload(
        {
            "items": [
                "skip-me",
                {"item_type": "done", "title": "Already finished"},
                {"item_type": "unfinished", "id": 1, "family": "agy", "project": "zoth-autobot", "title": "Finish tests", "snippet": "Run pytest", "severity": "high"},
            ],
            "repetition_alerts": ["skip", {"type": "repeat", "title": "Loop", "detail": "Repeated 3x"}],
            "related_memories": ["skip", {"id": "m1", "family": "hermes", "project": "zoth-autobot", "title": "Past run", "friction_score": 0.4, "relevance": 0.88}],
            "innovation_ideas": ["skip", {"id": 9, "project": "zoth-autobot", "title": "New idea", "snippet": "Try caching"}],
            "injectable_brief": "Check unfinished tests.",
        },
        query="zoth-autobot",
        project="zoth-autobot",
        vault_url="http://127.0.0.1:8161",
        from_overview=True,
    )
    assert norm["open_loops_count"] == 1
    assert norm["high_severity_count"] == 1
    assert len(norm["repetition_alerts"]) == 1
    assert len(norm["related_memories"]) == 1
    assert len(norm["innovation_ideas"]) == 1
    assert any("[ALERT] Loop" in ln for ln in norm["warning_lines"])


def test_diagnostics_missing_paths_and_governor_sim_edge_inputs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(context_monitor, "AGY_BRAIN_ROOT", tmp_path / "no-agy")
    monkeypatch.setattr(context_monitor, "HERMES_DB_PATH", tmp_path / "no-hermes.db")
    monkeypatch.setattr(context_monitor, "MUSE_SESSIONS_ROOT", tmp_path / "no-muse")
    report = diagnostics.run_doctor(check_bridges=False, check_wrappers=False)
    statuses = {c["id"]: c["status"] for c in report["checks"]}
    assert statuses["agy_transcripts"] == "warn"
    assert statuses["hermes_sqlite"] == "warn"
    assert statuses["muse_sessions"] == "warn"
    assert report["status"] == "DEGRADED"

    # Governor simulate_session_profile edge coercion branches
    res = governor.simulate_session_profile({
        "prompt": "Build ~/NullAITech/zoth-autobot backend and pytest",
        "runtime": "unknown-runtime",
        "context_fill_pct": "bad-pct",
        "prev_decision": "INVALID_STATE",
        "dwell_ticks": "bad-dwell",
        "policy": {"spawn_threshold": 0.72},
        "recent_spawns_in_hour": 1,
        "in_cooldown": True,
    })
    assert res["ok"] is True
    assert res["verdict"]["runtime"] == "agy"


# ---------------------------------------------------------------------------
# 3. server.py HTTP, CORS, SSE, Hermes multi-profile & main() lifecycle
# ---------------------------------------------------------------------------

def test_server_http_edge_cases_cors_sse_and_main(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    httpd, port, base = _start_test_server(tmp_path, monkeypatch)
    try:
        # OPTIONS preflight with allowed localhost:3000 Origin
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("OPTIONS", "/api/overview", headers={"Origin": "http://127.0.0.1:3000"})
        r_opt = conn.getresponse()
        r_opt.read()
        assert r_opt.status == 204
        assert r_opt.getheader("Access-Control-Allow-Origin") == "http://127.0.0.1:3000"

        # HEAD on /health and static index
        conn.request("HEAD", "/health")
        r_head = conn.getresponse()
        r_head.read()
        assert r_head.status == 200
        conn.request("HEAD", "/index.html")
        r_shead = conn.getresponse()
        r_shead.read()
        assert r_shead.status == 200

        # Static null-byte -> 400
        conn.request("GET", "/index%00.html")
        r_null = conn.getresponse()
        r_null.read()
        assert r_null.status == 400

        # POST empty body (no Content-Length or 0) on /api/alerts/clear -> 200
        conn.request("POST", "/api/alerts/clear", body=b"", headers={"Content-Type": "application/json"})
        r_empty = conn.getresponse()
        assert r_empty.status == 200 and json.loads(r_empty.read())["ok"] is True

        # POST non-dict JSON -> 400
        conn.request("POST", "/api/policy", body=b"[1,2,3]", headers={"Content-Type": "application/json"})
        r_arr = conn.getresponse()
        r_arr.read()
        assert r_arr.status == 400

        # POST malformed JSON -> 400
        conn.request("POST", "/api/policy", body=b"{bad", headers={"Content-Type": "application/json"})
        r_bad = conn.getresponse()
        r_bad.read()
        assert r_bad.status == 400

        # POST Transfer-Encoding: chunked -> 400
        conn.request("POST", "/api/policy", headers={"Content-Type": "application/json", "Transfer-Encoding": "chunked"})
        r_chk = conn.getresponse()
        r_chk.read()
        assert r_chk.status == 400
        conn.close()

        # SSE capacity limit (503 when saturated) + slow subscriber eviction on broadcast + stop_watcher wake
        filled_queues: list[queue.Queue[str | None]] = []
        for _ in range(server.MAX_SSE_SUBSCRIBERS):
            q = server.ENGINE.subscribe()
            assert q is not None
            filled_queues.append(q)
        assert server.ENGINE.subscribe() is None

        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(f"{base}/api/events", timeout=3)
        assert exc_info.value.code == 503

        # Saturate first queue so _broadcast evicts it cleanly
        slow_q = filled_queues[0]
        while not slow_q.full():
            slow_q.put_nowait("filler")
        server.ENGINE._broadcast("ping", {"ok": True})
        assert slow_q not in server.ENGINE._subscribers

        # Free remaining slots and connect real SSE client, receive ready + pushed event, then stop_watcher
        for q in filled_queues[1:]:
            server.ENGINE.unsubscribe(q)

        received: list[str] = []

        def _sse_reader():
            try:
                with urllib.request.urlopen(f"{base}/api/events", timeout=5) as resp:
                    for _ in range(6):
                        ln = resp.readline().decode("utf-8", errors="replace")
                        if not ln:
                            break
                        received.append(ln)
                        if "event: custom_test" in ln:
                            break
            except Exception:
                pass

        rt = threading.Thread(target=_sse_reader, daemon=True)
        rt.start()
        time.sleep(0.25)
        server.ENGINE._broadcast("custom_test", {"hello": "sse"})
        rt.join(timeout=3.0)
        assert any("event: ready" in ln for ln in received)
        assert any("event: custom_test" in ln for ln in received)

        # Hermes multi-profile overview breakdown
        server.ENGINE._verdicts = [
            {"session_id": "hermes:zoth-dev:s1", "runtime": "hermes", "is_active": True, "is_subagent": False, "decision": "HOLD_OBSERVE", "context_window": {}},
            {"session_id": "hermes:s2", "runtime": "hermes", "is_active": False, "is_subagent": False, "decision": "HOLD_OBSERVE", "context_window": {}},
        ]
        server.ENGINE._last_scan_ts = time.time()
        ov = server.ENGINE.build_overview(force_refresh=False)
        profs = {p["profile"]: p for p in ov["hermes_profiles"]}
        assert profs["zoth-dev"]["active"] == 1
        assert profs["main"]["sessions"] == 1

        # Missing index.html static fallback -> 404
        monkeypatch.setattr(server, "PUBLIC_DIR", tmp_path / "empty-public")
        (tmp_path / "empty-public").mkdir()
        with pytest.raises(urllib.error.HTTPError) as exc404:
            urllib.request.urlopen(f"{base}/missing-page", timeout=3)
        assert exc404.value.code == 404
    finally:
        _stop_test_server(httpd)

    # Exercise server.main() cleanly without blocking
    class _FakeHttpd:
        def serve_forever(self):
            raise KeyboardInterrupt()

        def shutdown(self):
            pass

        def server_close(self):
            self.closed = True

    fake = _FakeHttpd()
    monkeypatch.setattr(server, "create_server", lambda h, p: fake)
    monkeypatch.setattr(sys, "argv", ["server.py", "--host", "127.0.0.1", "--port", "0", "--interval", "2"])
    server.main()
    assert getattr(fake, "closed", False) is True


# ---------------------------------------------------------------------------
# 4. CLI HTTP-mode & offline-mode edge paths
# ---------------------------------------------------------------------------

def test_cli_http_mode_and_offline_error_paths(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    httpd, _port, base = _start_test_server(tmp_path, monkeypatch)
    try:
        # Exercise full HTTP daemon client branches in cli.py
        for argv in (
            ["--url", base, "status"],
            ["--url", base, "scan", "--runtime", "agy", "--table"],
            ["--url", base, "handoffs", "--table"],
            ["--url", base, "continuity", "zoth", "--project", "zoth-autobot", "--refresh"],
            ["--url", base, "timeline", "--runtime", "all", "--limit", "5", "--include-subagents", "--table"],
            ["--url", base, "simulate", "--prompt", "Build zoth-autobot tests", "--fill", "0.75"],
            ["--url", base, "overview"],
            ["--url", base, "calibration"],
            ["--url", base, "audit"],
            ["--url", base, "bots", "--table"],
            ["--url", base, "ledger", "--limit", "5", "--type", "POLICY_UPDATED"],
            ["--url", base, "doctor", "--no-bridges", "--table"],
            ["--url", base, "sweep", "--prompt", "Build zoth-autobot", "--fill", "0.70"],
            ["--url", base, "policy"],
            ["--url", base, "policy", "copilot"],
            ["--url", base, "metrics"],
            ["--url", base, "analytics"],
            ["--url", base, "alerts", "--severity", "high", "--table"],
            ["--url", base, "watch", "--count", "1", "--interval", "0.2"],
        ):
            rc = cli.run_cli(argv)
            out = capsys.readouterr().out
            assert rc == 0, f"CLI failed for {argv}: {out}"

        # Backup to file and restore via HTTP
        bfile = tmp_path / "cli_backup.json"
        assert cli.run_cli(["--url", base, "backup", "--out", str(bfile)]) == 0
        capsys.readouterr()
        assert bfile.is_file()
        assert cli.run_cli(["--url", base, "restore", str(bfile)]) == 0
        capsys.readouterr()

        # Restore missing file -> exit 1 (both HTTP & local)
        assert cli.run_cli(["--url", base, "restore", str(tmp_path / "nope.json")]) == 1
        capsys.readouterr()
        assert cli.run_cli(["--local", "restore", str(tmp_path / "nope.json")]) == 1
        capsys.readouterr()

        # Local forge/export missing session -> exit 1; local backup to stdout; local watch 1 tick
        assert cli.run_cli(["--local", "forge", "nonexistent-sid"]) == 1
        capsys.readouterr()
        assert cli.run_cli(["--local", "export", "nonexistent-sid"]) == 1
        capsys.readouterr()
        assert cli.run_cli(["--local", "backup"]) == 0
        assert "zoth-autobot-state/v1" in capsys.readouterr().out
        assert cli.run_cli(["--local", "watch", "--count", "1", "--interval", "0.2"]) == 0
        capsys.readouterr()
    finally:
        _stop_test_server(httpd)


# ---------------------------------------------------------------------------
# 5. MCP server edge tools & stdio framing errors
# ---------------------------------------------------------------------------

def test_mcp_edge_tools_and_stdio_loop(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_BOT_OS_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ZOTH_AUTOBOT_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_vault_cache()

    # autobot_forge_bot error when blueprint missing + success when valid
    r_err = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "autobot_forge_bot", "arguments": {}}})
    assert r_err is not None and r_err["result"]["isError"] is True

    r_ok = mcp_server.handle_rpc_request({
        "jsonrpc": "2.0",
        "id": 2,
        "method": "tools/call",
        "params": {
            "name": "autobot_forge_bot",
            "arguments": {
                "action": "FORGE_BOT",
                "session_id": "mcp-s1",
                "sync_to_bot_os": False,
                "blueprint": {"id": "mcp-bot", "name": "MCP Bot", "project": "zoth-autobot", "role": "Specialist", "skills": ["pytest"]},
            },
        },
    })
    assert r_ok is not None and r_ok["result"]["isError"] is False

    # autobot_feedback, autobot_fleet_audit, autobot_evaluate_context
    for tool_name, targs in (
        ("autobot_feedback", {"feedback_type": "snooze", "entity": "zoth-autobot", "snooze_minutes": 30}),
        ("autobot_fleet_audit", {}),
        ("autobot_evaluate_context", {"prompt": "Build zoth-autobot server.py", "context_fill_ratio": 0.72, "mutation_count": 6}),
    ):
        resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": tool_name, "arguments": targs}})
        assert resp is not None and resp["result"]["isError"] is False

    # stdio main() handles blank lines, parse error (-32700), non-dict (-32600), unknown method (-32601)
    fake_in = io.StringIO("\n{bad-json\n[1,2,3]\n{\"jsonrpc\":\"2.0\",\"id\":9,\"method\":\"unknown/op\"}\n")
    fake_out = io.StringIO()
    monkeypatch.setattr(sys, "stdin", fake_in)
    monkeypatch.setattr(sys, "stdout", fake_out)
    mcp_server.main()
    lines = [json.loads(ln) for ln in fake_out.getvalue().splitlines() if ln.strip()]
    codes = [item["error"]["code"] for item in lines]
    assert codes == [-32700, -32600, -32601]
