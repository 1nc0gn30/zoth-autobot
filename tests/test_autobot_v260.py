#!/opt/zothos-ai-env/bin/python3
"""Comprehensive v2.6.0 test suite: multi-profile Hermes, incremental JSONL edge cases,
trajectory replay, tipping-curve sweep, HTTP/SSE/framing hardening, CLI/MCP parity,
diagnostics, git enricher, lifecycle & policy invariants."""

from __future__ import annotations

import http.client
import json
import os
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
import git_enricher
import governor
import lifecycle
import mcp_server
import server


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_BOT_OS_URL", "http://127.0.0.1:19999")
    monkeypatch.setenv("ZOTH_AUTOBOT_VAULT_URL", "http://127.0.0.1:19998")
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


def _req(base: str, path: str, *, method: str = "GET", body: Any = None, headers: dict[str, str] | None = None):
    hdrs = dict(headers or {})
    data = None
    if body is not None:
        if isinstance(body, (bytes, bytearray)):
            data = bytes(body)
        elif isinstance(body, str):
            data = body.encode("utf-8")
        else:
            data = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(f"{base}{path}", data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            return resp.status, (json.loads(raw) if raw.strip().startswith(("{", "[")) else raw), dict(resp.headers)
    except urllib.error.HTTPError as err:
        raw = err.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(raw)
        except Exception:
            parsed = raw
        return err.code, parsed, dict(err.headers)


def _create_hermes_db(db_path: Path, session_id: str, title: str, msg_text: str, *, input_tokens: int = 42_000, started_at: float | None = None) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    ts = started_at if started_at is not None else time.time() - 30.0
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE sessions (
                id TEXT PRIMARY KEY,
                source TEXT,
                model TEXT,
                title TEXT,
                started_at REAL,
                ended_at REAL,
                message_count INTEGER,
                tool_call_count INTEGER,
                input_tokens INTEGER,
                output_tokens INTEGER,
                cache_read_tokens INTEGER,
                parent_session_id TEXT
            );
            CREATE TABLE messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT,
                role TEXT,
                content TEXT,
                tool_name TEXT,
                timestamp REAL
            );
            """
        )
        conn.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, NULL)",
            (session_id, "cli", "gemini-3.8-flash-high", title, ts, 6, 4, input_tokens, 2400, 8000),
        )
        conn.execute(
            "INSERT INTO messages (session_id, role, content, tool_name, timestamp) VALUES (?, 'user', ?, NULL, ?)",
            (session_id, msg_text, ts),
        )
        conn.execute(
            "INSERT INTO messages (session_id, role, content, tool_name, timestamp) VALUES (?, 'assistant', ?, 'write_file', ?)",
            (session_id, f"Edited {msg_text} and ran pytest", ts + 10.0),
        )
        conn.commit()
    finally:
        conn.close()


# =========================================================================
# 1. MULTI-PROFILE HERMES DISCOVERY & INCREMENTAL JSONL EDGE CASES
# =========================================================================


def test_hermes_multi_profile_discovery_and_merging(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    main_db = tmp_path / "state.db"
    prof_root = tmp_path / "profiles"
    now = time.time()
    _create_hermes_db(main_db, "main-001", "Main ops", "Harden ~/NullAITech/zoth-relay-mesh daemon", started_at=now - 120)
    _create_hermes_db(prof_root / "zoth-builder" / "state.db", "bld-001", "Builder sprint", "Ship ~/NullAITech/war-of-zoth shaders", started_at=now - 20)
    _create_hermes_db(prof_root / "zoth-auditor" / "state.db", "aud-001", "Audit pass", "Audit ~/NullAITech/orbital-sentinel YARA rules", started_at=now - 60)

    # Stale profile (>7d old) should be skipped when max_age_sec=86400*7
    stale_db = prof_root / "old-archive" / "state.db"
    _create_hermes_db(stale_db, "old-001", "Ancient", "Old work in ~/NullAITech/ancient-repo", started_at=now - 900_000)
    os.utime(stale_db, (now - 900_000, now - 900_000))

    # Corrupt profile DB should fail gracefully without crashing scan
    bad_db = prof_root / "broken-prof" / "state.db"
    bad_db.parent.mkdir(parents=True, exist_ok=True)
    bad_db.write_bytes(b"not-a-sqlite-db")

    discovered = context_monitor.discover_hermes_profile_dbs(profiles_root=prof_root, max_age_sec=86400 * 7)
    names = [name for name, _ in discovered]
    assert "zoth-builder" in names
    assert "zoth-auditor" in names
    assert "old-archive" not in names

    # Scan combined default + multi-profile DBs
    monkeypatch.setattr(context_monitor, "HERMES_DB_PATH", main_db)
    monkeypatch.setattr(context_monitor, "HERMES_PROFILES_ROOT", prof_root)
    context_monitor.clear_monitor_caches()
    snaps = context_monitor.scan_hermes_sessions(db_path=main_db, limit=6, include_profiles=True, profiles_root=prof_root)
    sids = [s.session_id for s in snaps]
    assert "hermes:zoth-builder:bld-001" in sids
    assert "hermes:zoth-auditor:aud-001" in sids
    assert "hermes:main-001" in sids

    bld = next(s for s in snaps if s.session_id == "hermes:zoth-builder:bld-001")
    assert bld.title.startswith("[zoth-builder] ")
    assert bld.dominant_entity == "war-of-zoth"

    # Explicit include_profiles=False scans only main_db
    main_only = context_monitor.scan_hermes_sessions(db_path=main_db, limit=6, include_profiles=False)
    assert [s.session_id for s in main_only] == ["hermes:main-001"]


def test_incremental_jsonl_partial_line_truncation_and_inode_swap(tmp_path: Path):
    context_monitor.clear_monitor_caches()
    tp = tmp_path / "incr1111-2222-3333-4444-555555555555" / ".system_generated" / "logs" / "transcript.jsonl"
    tp.parent.mkdir(parents=True)

    line0 = json.dumps({
        "step_index": 0, "source": "USER", "type": "USER_INPUT",
        "created_at": "2026-12-11T01:00:00Z",
        "content": "Upgrade shaders in ~/NullAITech/war-of-zoth",
    }) + "\n"
    line1 = json.dumps({
        "step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE",
        "created_at": "2026-12-11T01:02:00Z", "model": "gemini-4-neon-xhigh",
        "input_tokens": 55_000, "cache_read_tokens": 5_000, "output_tokens": 400,
        "content": "Edited ~/NullAITech/war-of-zoth/combat.glsl",
    }) + "\n"
    tp.write_text(line0 + line1, encoding="utf-8")

    snap1 = context_monitor.parse_agy_transcript(tp)
    assert snap1 is not None and snap1.current_context_tokens == 60_000

    # Append a half-written JSON line without trailing newline — parser must ignore incomplete tail safely
    line2_full = json.dumps({
        "step_index": 2, "source": "MODEL", "type": "PLANNER_RESPONSE",
        "created_at": "2026-12-11T01:04:00Z", "model": "gemini-4-neon-xhigh",
        "input_tokens": 92_000, "cache_read_tokens": 8_000, "output_tokens": 500,
        "content": "Compiled ~/NullAITech/war-of-zoth/combat.glsl",
    }) + "\n"
    half = line2_full[:40]
    with tp.open("a", encoding="utf-8") as fh:
        fh.write(half)
    snap_partial = context_monitor.parse_agy_transcript(tp)
    assert snap_partial is not None
    assert snap_partial.current_context_tokens == 60_000

    # Finish writing the rest of line2 + newline -> incremental hit updates tokens to 100k!
    with tp.open("a", encoding="utf-8") as fh:
        fh.write(line2_full[40:])
    snap2 = context_monitor.parse_agy_transcript(tp)
    assert snap2 is not None and snap2.current_context_tokens == 100_000
    assert context_monitor.get_monitor_metrics()["incremental_hits"] >= 1

    # Truncate file smaller than cached offset -> falls back cleanly to cold parse
    tp.write_text(line0, encoding="utf-8")
    snap_trunc = context_monitor.parse_agy_transcript(tp)
    assert snap_trunc is not None and snap_trunc.current_context_tokens == 0

    # Replace file via atomic rename (new inode + different header) -> cold reparse
    tmp_swap = tp.with_suffix(".swap")
    tmp_swap.write_text(
        json.dumps({
            "step_index": 0, "source": "USER", "type": "USER_INPUT",
            "created_at": "2026-12-11T02:00:00Z",
            "content": "Audit ~/NullAITech/orbital-sentinel firewall",
        }) + "\n" + line1,
        encoding="utf-8",
    )
    os.replace(tmp_swap, tp)
    snap_swap = context_monitor.parse_agy_transcript(tp)
    assert snap_swap is not None and snap_swap.dominant_entity == "orbital-sentinel"


# =========================================================================
# 2. TRAJECTORY REPLAY & SENSITIVITY TIPPING-CURVE SWEEP
# =========================================================================


def test_replay_session_trajectory_progression_compaction_and_sparse_fallback(isolated_env: Path):
    # A. Multi-point progression with >16 points & compaction event preserved during downsampling
    snap = context_monitor.build_synthetic_snapshot({
        "session_id": "agy:replay-sprint",
        "prompt": "Build Unity combat shaders and NavMesh AI in ~/NullAITech/war-of-zoth",
        "runtime": "agy",
        "turn_count": 6,
        "mutation_count": 7,
        "error_count": 2,
        "context_fill_ratio": 0.45,
        "compaction_count": 1,
    })
    snap.token_series = [
        {"step": i + 1, "tokens": (25_000 + i * 16_000) if i != 12 else 40_000, "compacted": i == 12}
        for i in range(22)
    ]
    rep = governor.replay_session_trajectory(snap)
    assert rep["ok"] is True
    assert rep["total_steps"] <= 16
    assert any(pt["compacted"] for pt in rep["timeline"]), "Compaction checkpoint must survive downsampling"
    assert rep["final_decision"] == "FORGE_BOT"
    assert rep["first_incubating"] is not None
    assert rep["tipping_point"] is not None

    # B. Sparse (<2 points) falls back to 6-point synthetic ramp
    sparse = context_monitor.build_synthetic_snapshot({
        "session_id": "agy:sparse-replay",
        "prompt": "Refactor ~/NullAITech/zoth-relay-mesh daemon",
        "runtime": "agy",
        "turn_count": 5,
        "mutation_count": 5,
        "error_count": 1,
        "context_fill_ratio": 0.55,
    })
    sparse.token_series = [{"step": 1, "tokens": 198_000, "compacted": False}]
    rep_sparse = governor.replay_session_trajectory(sparse)
    assert rep_sparse["ok"] is True
    assert rep_sparse["total_steps"] == 6

    # C. Ephemeral Q&A never crosses INCUBATING or FORGE_BOT across entire replay
    qa = context_monitor.build_synthetic_snapshot({
        "session_id": "agy:qa-replay",
        "prompt": "How do I sort a Python dictionary by value?",
        "runtime": "agy",
        "turn_count": 1,
        "mutation_count": 0,
        "error_count": 0,
        "context_fill_ratio": 0.04,
    })
    rep_qa = governor.replay_session_trajectory(qa)
    assert rep_qa["first_incubating"] is None
    assert rep_qa["tipping_point"] is None
    assert all(pt["decision"] == "HOLD_OBSERVE" for pt in rep_qa["timeline"])


def test_sweep_threshold_sensitivity_curves_and_qa_guard(isolated_env: Path):
    sw = governor.sweep_threshold_sensitivity({
        "prompt": "Build Unity OpenXR haptics in ~/NullAITech/emberfall-vr",
        "runtime": "muse",
        "context_fill_ratio": 0.60,
        "turn_count": 5,
        "mutation_count": 5,
        "error_count": 2,
        "dwell_ticks": 2,
    })
    assert sw["ok"] is True
    assert len(sw["fill_curve"]) == 19
    assert sw["fill_curve"][0]["fill_pct"] == 5.0
    assert sw["fill_curve"][-1]["fill_pct"] == 95.0
    assert len(sw["gate_sweep"]) == 7
    assert sw["forge_tipping_fill_pct"] is not None
    assert sw["safe_gate_ceiling"] is not None and sw["safe_gate_ceiling"] >= 0.70
    # Rescue triggers cleanly at >= 70% fill (policy pre_compaction_fill = 0.68)
    pt70 = next(p for p in sw["fill_curve"] if p["fill_pct"] == 70.0)
    assert pt70["pre_compaction_rescue"] is True

    # Ephemeral Q&A stays HOLD_OBSERVE across every fill level 5%..95%
    qa_sw = governor.sweep_threshold_sensitivity({
        "prompt": "What is the capital of France?",
        "runtime": "agy",
        "turn_count": 1,
        "mutation_count": 0,
        "error_count": 0,
    })
    assert qa_sw["forge_tipping_fill_pct"] is None
    assert qa_sw["incubate_tipping_fill_pct"] is None
    assert qa_sw["safe_gate_ceiling"] is None
    assert all(p["decision"] == "HOLD_OBSERVE" for p in qa_sw["fill_curve"])


# =========================================================================
# 3. HTTP / SSE / FRAMING / AUTONOMOUS EVOLVE ROUTES
# =========================================================================


def test_v260_http_replay_sweep_doctor_options_and_validation(live_server):
    base, port = live_server

    # Replay 200 & 404
    code, rep, _ = _req(base, "/api/replay/sim:deep-sprint")
    assert code == 200 and rep["ok"] is True and rep["final_decision"] == "FORGE_BOT"
    code404, err404, _ = _req(base, "/api/replay/no-such-session")
    assert code404 == 404 and err404["error"] == "session_not_found"

    # Sweep 200, use_live_bots=True, and 400 on invalid existing_bots
    code, sw, _ = _req(base, "/api/simulate/sweep", method="POST", body={
        "prompt": "Upgrade ~/NullAITech/war-of-zoth shaders",
        "runtime": "agy", "turn_count": 5, "mutation_count": 5, "error_count": 2, "use_live_bots": True,
    })
    assert code == 200 and sw["ok"] is True and len(sw["fill_curve"]) == 19
    code400, _, _ = _req(base, "/api/simulate/sweep", method="POST", body={"prompt": "test", "existing_bots": "bad"})
    assert code400 == 400

    # Doctor & filtered ledger bad limit fallback
    code, doc, _ = _req(base, "/api/doctor?bridges=0")
    assert code == 200 and doc["ok"] is True and doc["version"] == server.VERSION
    code, led, _ = _req(base, "/api/ledger?limit=notanumber&type=POLICY_UPDATED")
    assert code == 200 and led["ok"] is True and led["type_filter"] == "POLICY_UPDATED"

    # OPTIONS preflight & HEAD /api/events
    code_opt, _, _ = _req(base, "/api/overview", method="OPTIONS")
    assert code_opt == 204
    code_head, _, hdrs_head = _req(base, "/api/events", method="HEAD")
    assert code_head == 200 and "text/event-stream" in hdrs_head.get("Content-Type", "")

    # Validation edge branches on POST endpoints
    assert _req(base, "/api/evaluate", method="POST", body={"policy": "not-dict"})[0] == 400
    assert _req(base, "/api/evaluate", method="POST", body={"existing_bots": "not-list"})[0] == 400
    assert _req(base, "/api/simulate/session", method="POST", body={"existing_bots": "not-list"})[0] == 400
    assert _req(base, "/api/forge", method="POST", body={"session_id": "sim:deep-sprint", "action": "DESTROY"})[0] == 400
    assert _req(base, "/api/feedback", method="POST", body={"feedback_type": "snooze", "entity": "foo", "snooze_minutes": "abc"})[0] == 400
    assert _req(base, "/api/feedback", method="POST", body={"feedback_type": "snooze", "entity": "foo", "snooze_minutes": True})[0] == 200
    assert _req(base, "/api/fleet/merge", method="POST", body={"keep_id": "ghost-a", "absorb_id": "ghost-b"})[0] == 404
    assert _req(base, "/api/scan", method="POST", body={"allow_autonomous": False})[0] == 200
    assert _req(base, "/api/unknown-post", method="POST", body={})[0] == 404

    # Calibrate underbot path on HOLD/INCUBATING forge with explicit blueprint
    code_f, res_f, _ = _req(base, "/api/forge", method="POST", body={
        "session_id": "sim:ephemeral-qa",
        "action": "FORGE_BOT",
        "calibrate_underbot": True,
        "blueprint": {"id": "manual-bot", "name": "Manual Bot", "system_prompt": "Test", "pinned_memories": ["m1"]},
    })
    assert code_f == 201 and res_f["ok"] is True

    # Low-level framing guards via raw HTTP: chunked, bad Content-Length, negative Content-Length, JSON array body
    for hdrs, raw_body in [
        ({"Content-Type": "application/json", "Transfer-Encoding": "chunked"}, b"0\r\n\r\n"),
        ({"Content-Type": "application/json", "Content-Length": "abc"}, b""),
        ({"Content-Type": "application/json", "Content-Length": "-5"}, b""),
        ({"Content-Type": "application/json", "Content-Length": "2"}, b"[]"),
    ]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
        try:
            conn.putrequest("POST", "/api/scan")
            for k, v in hdrs.items():
                conn.putheader(k, v)
            conn.endheaders()
            if raw_body:
                try:
                    conn.send(raw_body)
                except (BrokenPipeError, ConnectionResetError):
                    pass
            resp = conn.getresponse()
            assert resp.status == 400
            resp.read()
        finally:
            conn.close()


def test_sse_stream_ready_broadcast_slow_eviction_and_clean_shutdown(live_server):
    base, port = live_server

    # 1. Slow subscriber queue overflow eviction in _broadcast()
    slow_q = server.ENGINE.subscribe()
    assert slow_q is not None
    for idx in range(36):
        server.ENGINE._broadcast("scan", {"seq": idx})
    # Slow subscriber must have been removed from _subscribers after exceeding maxsize=32
    assert slow_q not in server.ENGINE._subscribers

    # 2. Live HTTP GET /api/events receives ready + scan broadcast, then exits cleanly on stop_watcher
    received: list[str] = []

    def _reader():
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=4)
        try:
            conn.request("GET", "/api/events")
            resp = conn.getresponse()
            assert resp.status == 200
            for _ in range(8):
                ln = resp.fp.readline().decode("utf-8", errors="ignore")
                if not ln:
                    break
                received.append(ln)
                if "event: scan" in "".join(received) and len(received) >= 4:
                    break
        finally:
            conn.close()

    th = threading.Thread(target=_reader, daemon=True)
    th.start()
    time.sleep(0.25)
    server.ENGINE._broadcast("scan", {"ping": 1})
    th.join(timeout=3.0)
    joined = "".join(received)
    assert "event: ready" in joined
    assert "event: scan" in joined


def test_autonomous_evolve_and_session_memory_pruning(isolated_env: Path):
    # Pre-seed >85 session_memory entries to trigger pruning + existing bot to trigger EVOLVE_BOT
    bridge.update_policy({"mode": "autonomous", "sync_to_bot_os": False})
    stale_mem = {f"old:sess-{i}": {"decision": "HOLD_OBSERVE", "dwell_ticks": 0, "updated_at": float(i)} for i in range(85)}
    bridge.commit_scan_memory(stale_mem)

    # Seed existing bot matching sim:pre-compaction ('orbital-sentinel') with minimal memories so EVOLVE_BOT fires!
    bridge.forge_or_evolve_bot(
        {
            "id": "orbital-sentinel",
            "name": "Orbital Sentinel",
            "project_path": "~/NullAITech/orbital-sentinel",
            "memory_tag": "bot:orbital-sentinel",
            "system_prompt": "Baseline sentinel prompt",
            "pinned_memories": ["Old baseline memory"],
            "keywords": ["orbital-sentinel"],
        },
        action="FORGE_BOT",
        session_id="seed:orbital",
        sync_to_bot_os=False,
    )

    eng = server.AutoBotEngine()
    verdicts = eng.scan_and_evaluate(allow_autonomous=True, persist_state=True)
    assert any(v["session_id"] == "sim:pre-compaction" and v["decision"] == "EVOLVE_BOT" for v in verdicts)
    st = bridge.load_state()
    assert len(st["session_memory"]) <= 75, f"Expected pruned session_memory <=75, got {len(st['session_memory'])}"
    assert "sim:pre-compaction" in st["forged_sessions"]


# =========================================================================
# 4. CLI & 12TH MCP TOOL PARITY
# =========================================================================


def test_cli_v260_replay_sweep_doctor_benchmark_and_error_paths(
    live_server,
    capsys: pytest.CaptureFixture[str],
):
    base, _ = live_server

    for argv in [
        ["--local", "replay", "sim:deep-sprint"],
        ["--url", base, "replay", "sim:deep-sprint"],
        ["--local", "sweep", "--prompt", "Build ~/NullAITech/war-of-zoth shaders", "--turns", "5", "--mutations", "5", "--no-live-bots"],
        ["--url", base, "sweep", "--prompt", "Build ~/NullAITech/war-of-zoth shaders", "--turns", "5", "--mutations", "5", "--no-live-bots"],
        ["--local", "doctor", "--no-bridges"],
        ["--url", base, "doctor", "--no-bridges"],
        ["--local", "benchmark", "--iterations", "1"],
        ["--local", "ledger", "--type", "POLICY_UPDATED", "--limit", "5"],
        ["--url", base, "ledger", "--type", "POLICY_UPDATED", "--limit", "5"],
    ]:
        rc = cli.run_cli(argv)
        assert rc == 0, f"CLI failed: {argv}"
        out = json.loads(capsys.readouterr().out)
        assert out.get("ok") is True

    # Missing session replay -> rc=1
    assert cli.run_cli(["--local", "replay", "no-such-session"]) == 1
    capsys.readouterr()
    assert cli.run_cli(["--url", base, "replay", "no-such-session"]) == 1
    capsys.readouterr()

    # Unreachable daemon -> clean rc=1 JSON error
    assert cli.run_cli(["--url", "http://127.0.0.1:19997", "status"]) == 1
    err_out = json.loads(capsys.readouterr().out)
    assert err_out["ok"] is False


def test_mcp_v260_replay_trajectory_and_doctor_tools(isolated_env: Path):
    # Tool list exposes 13 tools including autobot_doctor, autobot_replay_trajectory & autobot_alerts
    names = {t["name"] for t in mcp_server.TOOLS}
    assert len(mcp_server.TOOLS) == 14
    assert "autobot_doctor" in names
    assert "autobot_replay_trajectory" in names
    assert "autobot_alerts" in names

    # 1. autobot_doctor
    doc = mcp_server.execute_tool("autobot_doctor", {"check_bridges": False})
    assert doc["ok"] is True and doc["total"] >= 7

    # 2. autobot_replay_trajectory on live session_id
    rep = mcp_server.execute_tool("autobot_replay_trajectory", {"session_id": "sim:deep-sprint"})
    assert rep["ok"] is True and rep["final_decision"] == "FORGE_BOT"

    # 3. autobot_replay_trajectory on missing session_id
    miss = mcp_server.execute_tool("autobot_replay_trajectory", {"session_id": "sim:missing-id"})
    assert miss["ok"] is False and miss["error"] == "session_not_found"

    # 4. autobot_replay_trajectory synthetic sensitivity sweep
    sw = mcp_server.execute_tool("autobot_replay_trajectory", {
        "prompt": "Build Unity OpenXR haptics in ~/NullAITech/emberfall-vr",
        "runtime": "muse",
        "turn_count": 5,
        "mutation_count": 5,
        "error_count": 2,
    })
    assert sw["ok"] is True and len(sw["fill_curve"]) == 19


# =========================================================================
# 5. DIAGNOSTICS, GIT ENRICHER, LIFECYCLE & POLICY EDGE PATHS
# =========================================================================


def test_diagnostics_missing_sources_corrupt_db_and_bridges(tmp_path: Path, isolated_env: Path, monkeypatch: pytest.MonkeyPatch):
    bad_db = tmp_path / "corrupt.db"
    bad_db.write_bytes(b"corrupt")
    monkeypatch.setattr(context_monitor, "AGY_BRAIN_ROOT", tmp_path / "no-agy")
    monkeypatch.setattr(context_monitor, "HERMES_DB_PATH", bad_db)
    monkeypatch.setattr(context_monitor, "HERMES_PROFILES_ROOT", tmp_path / "no-profiles")
    monkeypatch.setattr(context_monitor, "MUSE_SESSIONS_ROOT", tmp_path / "no-muse")

    res = diagnostics.run_doctor(version="2.6.0", check_bridges=True, check_wrappers=False)
    by_id = {c["id"]: c for c in res["checks"]}
    assert by_id["agy_transcripts"]["status"] == "warn"
    assert by_id["hermes_sqlite"]["status"] == "warn"
    assert by_id["muse_sessions"]["status"] == "warn"
    assert by_id["bot_os_bridge"]["status"] == "warn"
    assert by_id["chronicle_vault_bridge"]["status"] == "warn"
    assert res["status"] == "DEGRADED"

    # Missing Hermes DB file altogether
    monkeypatch.setattr(context_monitor, "HERMES_DB_PATH", tmp_path / "missing.db")
    res2 = diagnostics.run_doctor(version="2.6.0", check_bridges=False, check_wrappers=False)
    assert next(c for c in res2["checks"] if c["id"] == "hermes_sqlite")["status"] == "warn"


def test_git_enricher_manifests_porcelain_variants_and_cache_eviction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("ZOTH_AUTOBOT_DISABLE_GIT_ENRICH", raising=False)
    monkeypatch.setenv("ZOTH_AUTOBOT_WORKSPACE_ROOT", str(tmp_path))
    git_enricher.clear_cache()

    # Porcelain header parser edge cases
    assert git_enricher._parse_porcelain_branch_and_dirty("## No commits yet on main\n?? a.py\n") == ("main", 1)
    assert git_enricher._parse_porcelain_branch_and_dirty("## Initial commit on dev\n") == ("dev", 0)
    assert git_enricher._parse_porcelain_branch_and_dirty("## HEAD (no branch)\n M x.py\n") == ("HEAD", 1)
    assert git_enricher._parse_porcelain_branch_and_dirty("## feat/x [ahead 2]\n") == ("feat/x", 0)

    # Multi-manifest repo: Cargo.toml + go.mod + Unity + corrupt package.json
    repo = tmp_path / "polyglot-app"
    repo.mkdir()
    (repo / "Cargo.toml").write_text("[package]\nname='poly'\n", encoding="utf-8")
    (repo / "go.mod").write_text("module example.com/poly\n", encoding="utf-8")
    (repo / "Assets").mkdir()
    (repo / "ProjectSettings").mkdir()
    (repo / "package.json").write_text("{corrupt-json", encoding="utf-8")

    info = git_enricher.enrich_workspace(str(repo))
    assert info["available"] is True
    assert {"Cargo.toml", "go.mod", "Unity", "package.json"}.issubset(set(info["manifests"]))
    assert "cargo test" in info["inferred_commands"]
    assert "go test ./..." in info["inferred_commands"]

    # Disabled env var & NUL path rejected cleanly
    assert git_enricher.enrich_workspace("bad\x00path")["available"] is False
    monkeypatch.setenv("ZOTH_AUTOBOT_DISABLE_GIT_ENRICH", "1")
    assert git_enricher.enrich_workspace(str(repo))["available"] is False
    monkeypatch.delenv("ZOTH_AUTOBOT_DISABLE_GIT_ENRICH")

    # LRU cache eviction when inserting > MAX_CACHE_ENTRIES
    git_enricher.clear_cache()
    for idx in range(git_enricher.MAX_CACHE_ENTRIES + 5):
        git_enricher._cache_put(f"/fake/{idx}", float(idx), {"available": False})
    assert len(git_enricher._ENRICH_CACHE) == git_enricher.MAX_CACHE_ENTRIES


def test_lifecycle_and_governor_policy_edge_invariants():
    # Lifecycle helpers
    assert lifecycle._safe_int(True, 7) == 7
    assert lifecycle._safe_int("bad", 9) == 9
    assert lifecycle._as_list(("a", "b")) == ["a", "b"]
    assert lifecycle._parse_iso_age_days("", time.time()) is None
    assert lifecycle._parse_iso_age_days("not-iso", time.time()) is None
    assert lifecycle._parse_iso_age_days("2026-12-01T00:00:00", time.time()) is not None

    # Pairwise identical slug & nested monorepo path
    sim_id, r_id = lifecycle.pairwise_bot_similarity({"id": "alpha"}, {"id": "alpha"})
    assert sim_id == 1.0 and "Identical bot slug" in r_id
    sim_nest, r_nest = lifecycle.pairwise_bot_similarity(
        {"id": "mono-root", "project_path": "~/NullAITech/mono"},
        {"id": "mono-sub", "project_path": "~/NullAITech/mono/packages/api"},
    )
    assert sim_nest >= 0.72 and any("Nested monorepo" in r for r in r_nest)

    # Audit fleet sprawl penalty (>25 bots) + low-memory bots
    many_bots = [{"id": f"bot-{i}", "name": f"Bot {i}", "pinned_memories": []} for i in range(28)]
    hyg = lifecycle.audit_fleet_hygiene(many_bots)
    assert hyg["low_memory_count"] == 28
    assert hyg["health_score"] < 60

    # Merge bot records: preserves verified_commands, fills domain/path, caps pinned_memories at 14 with note
    merged = lifecycle.merge_bot_records(
        {"id": "keep-bot", "name": "Keep", "pinned_memories": [f"M{i}" for i in range(14)], "verified_commands": ["pytest"]},
        {"id": "drop-bot", "name": "Drop", "tagline": "Legacy helper", "domain": "drop.dev", "project_path": "~/NullAITech/drop", "verified_commands": ["npm test"]},
    )
    assert len(merged["pinned_memories"]) == 14
    assert "Consolidated from" in merged["pinned_memories"][-1]
    assert merged["domain"] == "drop.dev"
    assert merged["project_path"] == "~/NullAITech/drop"
    assert merged["verified_commands"] == ["pytest", "npm test"]

    # GovernorPolicy defensive clamping on inverted / malformed inputs
    pol = governor.GovernorPolicy.from_dict({
        "mode": "INVALID_MODE",
        "spawn_threshold": 0.40,
        "incubate_threshold": 0.80,
        "release_threshold": 0.90,
        "pre_compaction_fill": "not-a-float",
        "min_dwell_ticks": True,
        "max_spawns_per_hour": -99,
        "cooldown_sec": "bad",
    })
    assert pol.mode == "copilot"
    assert pol.release_threshold < pol.incubate_threshold < pol.spawn_threshold
    assert pol.max_spawns_per_hour >= 1


# =========================================================================
# 6. DEEP COVERAGE: BRIDGE ROTATION/HTTP, GOVERNOR VALIDATION, MUSE INCR & SSE CAPACITY
# =========================================================================


def test_bridge_ledger_rotation_http_guards_feedback_and_remote_detail(
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    # _safe_int / _safe_float helpers
    assert bridge._safe_int(True, 3) == 3
    assert bridge._safe_int("bad", 4) == 4
    assert bridge._safe_float(True, 1.5) == 1.5
    assert bridge._safe_float("bad", 2.5) == 2.5

    # Ledger auto-rotation past MAX_LEDGER_BYTES + corrupt/non-dict line tolerance
    monkeypatch.setattr(bridge, "MAX_LEDGER_BYTES", 400)
    monkeypatch.setattr(bridge, "LEDGER_ROTATE_KEEP_LINES", 4)
    for idx in range(10):
        bridge.append_ledger({"event": "TEST_EVENT", "idx": idx, "pad": "x" * 60})
    with bridge._ledger_file().open("a", encoding="utf-8") as fh:
        fh.write("not-json-line\n[1, 2, 3]\n")
    entries = bridge.read_ledger(limit=20)
    assert 1 <= len(entries) <= 6

    # _http_json disallowed scheme
    c_scheme, p_scheme = bridge._http_json("file:///etc/passwd")
    assert c_scheme == 0 and "Disallowed URL scheme" in p_scheme["error"]

    # Local stub upstream HTTP server for 204 empty, oversized >cap, 500 plain-text error & remote bot detail
    class _Stub(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            if self.path == "/empty":
                self.send_response(204)
                self.end_headers()
            elif self.path == "/huge":
                body = b'{"data":"' + (b"A" * 256) + b'"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/err500":
                body = b"upstream exploded plain text"
                self.send_response(500)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/bots/alpha-bot":
                body = json.dumps({
                    "bot": {
                        "id": "alpha-bot",
                        "name": "Alpha Bot",
                        "memories": [{"content": "Keep flock atomic"}, "Verify zero paywalls"],
                    }
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _Stub)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        base = f"http://127.0.0.1:{port}"
        assert bridge._http_json(f"{base}/empty") == (204, {})
        c500, p500 = bridge._http_json(f"{base}/err500")
        assert c500 == 500 and p500["ok"] is False

        monkeypatch.setattr(bridge, "MAX_HTTP_RESPONSE_BYTES", 64)
        ch, ph = bridge._http_json(f"{base}/huge")
        assert ch == 200 and "exceeded" in ph["error"]
        monkeypatch.setattr(bridge, "MAX_HTTP_RESPONSE_BYTES", 1_048_576)

        monkeypatch.setenv("ZOTH_BOT_OS_URL", base)
        detail = bridge._fetch_remote_bot_detail("alpha-bot")
        assert detail is not None
        assert detail["pinned_memories"] == ["Keep flock atomic", "Verify zero paywalls"]
        assert bridge._fetch_remote_bot_detail("missing-bot") is None
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2.0)

    # record_operator_feedback: approve, snooze/unsnooze single + clear all, reset_calibration & ValueErrors
    r_app = bridge.record_operator_feedback("approve", entity="war-of-zoth", session_id="agy:s1", snooze_minutes="bad")
    assert r_app["ok"] is True
    bridge.record_operator_feedback("snooze", entity="noisy-a", snooze_minutes=30)
    bridge.record_operator_feedback("snooze", entity="noisy-b", snooze_minutes=30)
    bridge.record_operator_feedback("unsnooze", entity="noisy-a")
    assert "noisy-a" not in bridge.load_state()["snoozed_entities"]
    assert "noisy-b" in bridge.load_state()["snoozed_entities"]
    bridge.record_operator_feedback("unsnooze", entity="")
    assert bridge.load_state()["snoozed_entities"] == {}
    r_rst = bridge.record_operator_feedback("reset_calibration")
    assert r_rst["ok"] is True and r_rst["policy"]["spawn_threshold"] == 0.70

    with pytest.raises(ValueError):
        bridge.record_operator_feedback("snooze", entity="")
    with pytest.raises(ValueError):
        bridge.record_operator_feedback("bogus_kind")


def test_governor_validate_patch_focus_concentration_and_scoring_branches():
    # GovernorPolicy.validate_patch error branches
    with pytest.raises(ValueError):
        governor.GovernorPolicy.validate_patch("not-a-dict")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        governor.GovernorPolicy.validate_patch({"mode": "invalid"})
    for bad_float in [None, True, "abc", float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            governor.GovernorPolicy.validate_patch({"spawn_threshold": bad_float})
    for bad_int in [None, True, "abc"]:
        with pytest.raises(ValueError):
            governor.GovernorPolicy.validate_patch({"min_dwell_ticks": bad_int})
    with pytest.raises(ValueError):
        governor.GovernorPolicy.validate_patch({"sync_to_bot_os": "yes"})

    valid = governor.GovernorPolicy.validate_patch({
        "mode": "autonomous",
        "spawn_threshold": 0.74,
        "min_dwell_ticks": 3,
        "sync_to_bot_os": False,
    })
    assert valid["mode"] == "autonomous" and valid["spawn_threshold"] == 0.74 and valid["min_dwell_ticks"] == 3
    assert governor.GovernorPolicy.from_dict(None).mode == "copilot"

    # compute_focus_concentration edge filtering
    conc, share, ent = governor.compute_focus_concentration({"": 5, "ok": 4, "bad_bool": True, "bad_str": "nope", "neg": -2})
    assert conc == 1.0 and share == 1.0 and ent == 0.0
    assert governor.compute_focus_concentration({}) == (0.0, 0.0, 1.0)

    # compute_context_pressure_score across every timing band
    s_early, p_early = governor.compute_context_pressure_score(0.02, 0.0, None, 0, 0.68)
    assert p_early == "TOO_EARLY" and s_early < 0.25
    s_warm, p_warm = governor.compute_context_pressure_score(0.09, 2_000.0, 25.0, 0, 0.68)
    assert p_warm == "WARMING" and 0.28 <= s_warm <= 0.65
    s_opt, p_opt = governor.compute_context_pressure_score(0.38, 12_000.0, 12.0, 0, 0.68)
    assert p_opt == "OPTIMAL_WINDOW" and s_opt >= 0.70
    s_res, p_res = governor.compute_context_pressure_score(0.76, 18_000.0, 3.0, 0, 0.68)
    assert p_res == "PRE_COMPACTION_RESCUE" and s_res >= 0.90
    s_post, p_post = governor.compute_context_pressure_score(0.18, 4_000.0, 20.0, 0, 0.68, compaction_count=2, peak_fill_ratio=0.92)
    assert p_post == "PRE_COMPACTION_RESCUE" and s_post >= 0.94

    # _token_set edge cases
    assert governor._token_set("") == set()
    assert governor._token_set("bot-api-app") == {"bot", "api", "app"}
    assert governor._token_set("zoth-autobot", drop_generic=False) == {"zoth", "autobot"}


def test_muse_incremental_append_timestamps_and_hermes_limit_merging(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    # _parse_muse_ts microsecond / millisecond / second / ISO variants
    assert abs(context_monitor._parse_muse_ts(1_797_000_000_000_000) - 1_797_000_000.0) < 1.0
    assert abs(context_monitor._parse_muse_ts(1_797_000_000_000) - 1_797_000_000.0) < 1.0
    assert abs(context_monitor._parse_muse_ts(1_797_000_000) - 1_797_000_000.0) < 1.0
    assert context_monitor._parse_muse_ts("2026-12-11T10:00:00Z") > 0

    # Muse incremental JSONL append + compaction marker + truncation recovery
    context_monitor.clear_monitor_caches()
    muse_dir = tmp_path / "muse_sessions" / "sess-vr01"
    muse_dir.mkdir(parents=True)
    ms = muse_dir / "session.jsonl"
    rec1 = json.dumps({
        "sequence": 1,
        "recorded_at": 1_797_000_010_000_000,
        "payload": {"event": {"kind": "started", "prompt": "Compile Unity Meta Quest haptics in ~/NullAITech/emberfall-vr"}},
    }) + "\n"
    rec2 = json.dumps({
        "sequence": 2,
        "recorded_at": 1_797_000_020_000_000,
        "payload": {"event": {"kind": "model_completed", "model": "muse-spark-1.3", "usage": {"input_tokens": 80_000, "output_tokens": 1_200}}},
    }) + "\n"
    ms.write_text(rec1 + rec2, encoding="utf-8")
    s1 = context_monitor.parse_muse_session(ms)
    assert s1 is not None and s1.current_context_tokens == 80_000

    # Append compaction_completed + post-compaction model_completed -> hits incremental tail parser
    rec3 = json.dumps({
        "sequence": 3,
        "recorded_at": 1_797_000_050_000_000,
        "payload": {"event": {"kind": "compaction_completed"}},
    }) + "\n"
    rec4 = json.dumps({
        "sequence": 4,
        "recorded_at": 1_797_000_060_000_000,
        "payload": {"event": {"kind": "model_completed", "model": "muse-spark-1.3", "usage": {"input_tokens": 35_000, "output_tokens": 900}}},
    }) + "\n"
    with ms.open("a", encoding="utf-8") as fh:
        fh.write(rec3 + rec4)
    s2 = context_monitor.parse_muse_session(ms)
    assert s2 is not None and s2.current_context_tokens == 35_000
    assert s2.compaction_count >= 1
    assert context_monitor.get_monitor_metrics()["incremental_hits"] >= 1

    # Truncate Muse file -> resets cleanly
    ms.write_text(rec1, encoding="utf-8")
    s3 = context_monitor.parse_muse_session(ms)
    assert s3 is not None and s3.current_context_tokens == 0

    # Hermes multi-profile limit truncation (more total sessions than `limit`) + zero-limit guard
    assert context_monitor.scan_hermes_sessions(limit=0) == []
    main_db = tmp_path / "h_main.db"
    prof_root = tmp_path / "h_profiles"
    now = time.time()
    _create_hermes_db(main_db, "m1", "Main 1", "Work ~/NullAITech/proj-a", started_at=now - 10)
    _create_hermes_db(prof_root / "p1" / "state.db", "p1-s1", "Prof 1", "Work ~/NullAITech/proj-b", started_at=now - 20)
    _create_hermes_db(prof_root / "p2" / "state.db", "p2-s1", "Prof 2", "Work ~/NullAITech/proj-c", started_at=now - 30)
    _create_hermes_db(prof_root / "p3" / "state.db", "p3-s1", "Prof 3", "Work ~/NullAITech/proj-d", started_at=now - 40)
    capped = context_monitor.scan_hermes_sessions(db_path=main_db, profiles_root=prof_root, include_profiles=True, limit=2)
    assert len(capped) == 2

    # Transient sqlite3.OperationalError fallback returns last-good cached snapshots
    monkeypatch.setattr(
        sqlite3,
        "connect",
        lambda *_a, **_kw: (_ for _ in ()).throw(sqlite3.OperationalError("database is locked")),
    )
    os.utime(main_db, (now + 5, now + 5))
    fallback = context_monitor._scan_hermes_db(db_path=main_db, limit=2)
    assert len(fallback) >= 1


def test_server_watcher_error_recovery_and_sse_capacity_limit(
    live_server,
    monkeypatch: pytest.MonkeyPatch,
):
    base, _ = live_server

    # 1. SSE capacity exceeded returns 503
    monkeypatch.setattr(server, "MAX_SSE_SUBSCRIBERS", 1)
    q_hold = server.ENGINE.subscribe()
    assert q_hold is not None
    try:
        code, body, _ = _req(base, "/api/events")
        assert code == 503 and body["error"] == "sse_capacity_exceeded"
    finally:
        server.ENGINE.unsubscribe(q_hold)

    # 2. Watcher thread catches transient scan exceptions cleanly & increments watcher_error_count
    monkeypatch.delenv("ZOTH_AUTOBOT_TEST_MODE", raising=False)
    eng = server.AutoBotEngine()
    monkeypatch.setattr(eng, "scan_and_evaluate", lambda **_kw: (_ for _ in ()).throw(RuntimeError("boom-watcher")))
    eng.start_watcher(interval_sec=1.0)
    # Second call while alive is a safe no-op
    eng.start_watcher(interval_sec=1.0)
    time.sleep(0.2)
    eng.stop_watcher()
    tel = eng.get_health_telemetry()
    assert tel["watcher_error_count"] >= 1
    assert "boom-watcher" in tel["last_watcher_error"]


def test_muse_tui_history_downsampling_and_vault_4xx_circuit_behavior(
    tmp_path: Path,
    isolated_env: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    # 1. _load_muse_tui_history (alternating string prompt + session/project dict) + cache hit + large tail branch
    tui = tmp_path / "tui-history.jsonl"
    tui.write_text(
        "\n".join([
            json.dumps("Build Meta Quest OpenXR haptics in ~/NullAITech/emberfall-vr"),
            json.dumps({"session": "vr99", "project": "/home/zoth/NullAITech/emberfall-vr"}),
            "corrupt-json-line",
            "",
            json.dumps(["not-a-dict"]),
        ]) + "\n",
        encoding="utf-8",
    )
    context_monitor.clear_monitor_caches()
    prompts1, projs1 = context_monitor._load_muse_tui_history(tui)
    assert "vr99" in prompts1 and len(prompts1["vr99"]) == 1
    assert projs1.get("vr99") == "/home/zoth/NullAITech/emberfall-vr"
    # Second call hits _MUSE_TUI_CACHE cleanly
    prompts2, projs2 = context_monitor._load_muse_tui_history(tui)
    assert prompts2 == prompts1 and projs2 == projs1

    # Tail-read branch when tui-history exceeds MUSE_TUI_MAX_BYTES
    monkeypatch.setattr(context_monitor, "MUSE_TUI_MAX_BYTES", 80)
    prompts3, _ = context_monitor._load_muse_tui_history(tui, use_cache=False)
    assert isinstance(prompts3, dict)
    monkeypatch.setattr(context_monitor, "MUSE_TUI_MAX_BYTES", 524_288)

    # _is_live_muse_pid & _parse_iso_ts edge cases
    assert context_monitor._is_live_muse_pid(None) is False
    assert context_monitor._is_live_muse_pid(-1) is False
    assert context_monitor._is_live_muse_pid(999_999_999) is False
    assert context_monitor._parse_iso_ts("not-a-date") == 0.0
    assert context_monitor._parse_iso_ts("2026-12-11T10:00:00") > 0

    # 2. _downsample_token_series preserves compacted points and first/last anchors
    big_series = [
        {"step": i, "tokens": 10_000 + i * 1000, "compacted": i in {35, 90}}
        for i in range(130)
    ]
    down = context_monitor._downsample_token_series(big_series, max_points=40)
    assert len(down) <= 42
    assert down[0]["step"] == 0 and down[-1]["step"] == 129
    assert {pt["step"] for pt in down if pt.get("compacted")} == {35, 90}

    # 3. scan_muse_sessions with zero limit & missing directory returns []
    assert context_monitor.scan_muse_sessions(sessions_root=tmp_path / "no-muse", limit=4) == []
    assert context_monitor.scan_muse_sessions(sessions_root=tmp_path, limit=0) == []

    # 4. Chronicle Vault: 404 must NOT trip circuit breaker; 503 DOES trip offline breaker; 200 caches cleanly
    class _VaultStub(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            return

        def do_GET(self):
            if "project=trip503" in self.path:
                self.send_response(503)
                body = b'{"ok": false, "error": "down"}'
            elif "project=ok200" in self.path:
                self.send_response(200)
                body = json.dumps({
                    "ok": True,
                    "breakage_warnings": [{"title": "Check /usr/local/bin parity", "summary": "Avoid shadowing wrapper", "status": "open"}],
                    "repeated_asks": [{"title": "Rebuild Studio dist", "count": 3}],
                }).encode("utf-8")
            else:
                self.send_response(404)
                body = b'{"ok": false, "error": "not_found"}'
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _VaultStub)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        vurl = f"http://127.0.0.1:{port}"
        monkeypatch.setenv("ZOTH_VAULT_URL", vurl)
        bridge.invalidate_vault_cache()
        res404 = bridge.fetch_vault_continuity("zoth-autobot", project="zoth-autobot")
        assert res404["vault_online"] is False
        assert vurl not in bridge._VAULT_OFFLINE_UNTIL

        res200 = bridge.fetch_vault_continuity("ok200", project="ok200")
        assert res200["vault_online"] is True and len(res200["warning_lines"]) >= 1
        # Second call hits _VAULT_CACHE
        res200_cached = bridge.fetch_vault_continuity("ok200", project="ok200")
        assert res200_cached["vault_online"] is True and res200_cached["cached"] is True

        # 503 trips offline breaker cleanly
        res503 = bridge.fetch_vault_continuity("trip503", project="trip503")
        assert res503["vault_online"] is False
        assert vurl in bridge._VAULT_OFFLINE_UNTIL
        # Subsequent call short-circuits offline while breaker is active
        res503_fast = bridge.fetch_vault_continuity("other", project="other")
        assert res503_fast["vault_online"] is False
    finally:
        srv.shutdown()
        srv.server_close()
        th.join(timeout=2.0)


# =========================================================================
# 7. v2.7.0: PROMETHEUS /metrics, STATE BACKUP/RESTORE & MUSE SCANDIR INDEX
# =========================================================================


def test_v270_prometheus_metrics_state_backup_restore_and_cli(
    live_server,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
):
    base, _ = live_server

    # 1. GET /metrics returns valid Prometheus exposition format + HEAD /metrics
    code_m, raw_m, hdrs_m = _req(base, "/metrics")
    assert code_m == 200
    assert "text/plain" in hdrs_m.get("Content-Type", "")
    assert f'zoth_autobot_info{{version="{server.VERSION}"' in raw_m
    assert "zoth_autobot_sessions_total{runtime=\"agy\"}" in raw_m
    assert "zoth_autobot_decisions_total{decision=\"FORGE_BOT\"}" in raw_m
    assert "zoth_autobot_process_rss_bytes" in raw_m
    assert _req(base, "/metrics", method="HEAD")[0] == 200

    # 2. Overview includes hermes_profiles summary list
    code_ov, ov, _ = _req(base, "/api/overview")
    assert code_ov == 200 and isinstance(ov.get("hermes_profiles"), list)

    # 3. Export -> mutate -> restore portable state bundle via HTTP
    bridge.record_operator_feedback("snooze", entity="noisy-temp", snooze_minutes=60)
    code_exp, bundle, hdrs_exp = _req(base, "/api/state/export")
    assert code_exp == 200 and bundle["schema"] == "zoth-autobot-state/v1"
    assert "attachment" in hdrs_exp.get("Content-Disposition", "")
    assert "noisy-temp" in bundle["snoozed_entities"]

    # Mutate policy away, then import bundle back
    _req(base, "/api/policy", method="POST", body={"mode": "observe", "spawn_threshold": 0.82})
    bundle["policy"]["mode"] = "autonomous"
    bundle["policy"]["spawn_threshold"] = 0.74
    bundle["local_bots"]["restored-bot"] = {
        "id": "restored-bot",
        "name": "Restored Bot",
        "system_prompt": "Restored invariant prompt",
        "pinned_memories": ["Keep backups atomic"],
    }
    code_imp, imp_res, _ = _req(base, "/api/state/import", method="POST", body={"bundle": bundle, "merge_bots": True})
    assert code_imp == 200 and imp_res["ok"] is True and imp_res["bots_restored"] >= 1
    assert imp_res["policy"]["mode"] == "autonomous" and imp_res["policy"]["spawn_threshold"] == 0.74

    # Replace mode (merge_bots=False) & invalid bundle validation errors
    code_rep, rep_res, _ = _req(base, "/api/state/import", method="POST", body={"bundle": {"schema": "zoth-autobot-state/v1", "local_bots": {}}, "merge_bots": False})
    assert code_rep == 200 and rep_res["ok"] is True
    assert _req(base, "/api/state/import", method="POST", body={"schema": "unknown/v99"})[0] == 400
    assert _req(base, "/api/state/import", method="POST", body={"policy": "bad"})[0] == 400
    assert _req(base, "/api/state/import", method="POST", body={"snoozed_entities": "bad"})[0] == 400
    assert _req(base, "/api/state/import", method="POST", body={"local_bots": "bad"})[0] == 400

    # 4. CLI backup, restore, and metrics (both --local and --url)
    bak_file = tmp_path / "autobot-backup.json"
    assert cli.run_cli(["--local", "backup", "--out", str(bak_file)]) == 0
    assert bak_file.is_file()
    capsys.readouterr()
    assert cli.run_cli(["--local", "restore", str(bak_file)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert cli.run_cli(["--url", base, "backup", "--no-ledger", "--out", str(bak_file)]) == 0
    capsys.readouterr()
    assert cli.run_cli(["--url", base, "restore", str(bak_file), "--replace-bots"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert cli.run_cli(["--local", "restore", str(tmp_path / "missing.json")]) == 1
    capsys.readouterr()
    assert cli.run_cli(["--url", base, "restore", str(tmp_path / "missing.json")]) == 1
    capsys.readouterr()
    assert cli.run_cli(["--local", "metrics"]) == 0
    assert "zoth_autobot_info" in capsys.readouterr().out
    assert cli.run_cli(["--url", base, "metrics"]) == 0
    assert "zoth_autobot_info" in capsys.readouterr().out


def test_v270_muse_scandir_index_and_runtime_meta_cache(tmp_path: Path):
    context_monitor.clear_monitor_caches()
    sess_root = tmp_path / "sessions"
    rt_root = tmp_path / "runtime"
    rt_root.mkdir()
    # 4-level Muse structure: <root>/2026/12/11/<sid>/session.jsonl + subagent
    sdir = sess_root / "2026" / "12" / "11" / "vr-fast-01"
    sdir.mkdir(parents=True)
    sub_dir = sdir / "subagent" / "child-01"
    sub_dir.mkdir(parents=True)

    now_us = int(time.time() * 1_000_000)
    (sdir / "session.jsonl").write_text(
        json.dumps({"sequence": 1, "recorded_at": now_us, "payload": {"event": {"kind": "started", "prompt": "Build ~/NullAITech/emberfall-vr shaders"}}}) + "\n"
        + json.dumps({"sequence": 2, "recorded_at": now_us + 1000, "payload": {"event": {"kind": "model_completed", "model": "muse-spark-1.3", "usage": {"input_tokens": 90_000, "output_tokens": 1100}}}}) + "\n",
        encoding="utf-8",
    )
    (sub_dir / "session.jsonl").write_text(
        json.dumps({"sequence": 1, "recorded_at": now_us, "payload": {"event": {"kind": "started", "prompt": "Workflow child completion protocol: shader check ~/NullAITech/emberfall-vr"}}}) + "\n",
        encoding="utf-8",
    )
    (rt_root / "vr-fast-01.json").write_text(
        json.dumps({"session_id": "vr-fast-01", "process_generation_hint": "pid=99999999"}),
        encoding="utf-8",
    )

    # First scan populates _MUSE_DIR_INDEX & _MUSE_RUNTIME_CACHE; second scan hits both caches cleanly
    snaps1 = context_monitor.scan_muse_sessions(sessions_root=sess_root, tui_history_path=tmp_path / "none.jsonl", runtime_root=rt_root, limit=5)
    assert len(snaps1) == 2
    assert any(not s.is_subagent and s.current_context_tokens == 90_000 for s in snaps1)
    assert any(s.is_subagent for s in snaps1)

    snaps2 = context_monitor.scan_muse_sessions(sessions_root=sess_root, tui_history_path=tmp_path / "none.jsonl", runtime_root=rt_root, limit=5)
    assert len(snaps2) == 2
    assert str(sess_root) in context_monitor._MUSE_DIR_INDEX


# =========================================================================
# 8. v2.9.0: TRANSITION ALERTS API/SSE, 13TH MCP TOOL & CLI --table / watch
# =========================================================================


def test_v290_transition_alerts_mcp_and_cli_table_watch(
    live_server,
    capsys: pytest.CaptureFixture[str],
):
    base, _ = live_server

    # 1. Trigger scan -> populates transition alerts for FORGE_BOT / PRE_COMPACTION_RESCUE
    code, al, _ = _req(base, "/api/alerts?limit=20")
    assert code == 200 and al["ok"] is True and al["count"] >= 1
    assert any(a["kind"] in {"PRE_COMPACTION_RESCUE", "DECISION_PROMOTED"} for a in al["alerts"])

    # Severity filter & bad limit fallback
    code_c, al_c, _ = _req(base, "/api/alerts?limit=bad&severity=critical")
    assert code_c == 200 and al_c["severity_filter"] == "critical"
    assert all(a["severity"] == "critical" for a in al_c["alerts"])

    # Prometheus /metrics exposes zoth_autobot_alerts_buffered
    code_m, raw_m, _ = _req(base, "/metrics")
    assert code_m == 200 and "zoth_autobot_alerts_buffered" in raw_m

    # 2. 13th MCP tool autobot_alerts
    mcp_al = mcp_server.execute_tool("autobot_alerts", {"limit": 10, "severity": ""})
    assert mcp_al["ok"] is True and mcp_al["count"] >= 1

    # 3. CLI --table formatting across scan, doctor, timeline, alerts, bots, handoffs (local + daemon)
    for argv in [
        ["--local", "--table", "scan"],
        ["--local", "--table", "doctor", "--no-bridges"],
        ["--local", "--table", "timeline"],
        ["--local", "--table", "alerts"],
        ["--local", "--table", "bots"],
        ["--local", "--table", "handoffs"],
        ["--url", base, "--table", "scan"],
        ["--url", base, "--table", "alerts", "--severity", "critical"],
        ["--local", "watch", "--count", "1", "--interval", "0.2"],
        ["--url", base, "watch", "--count", "1", "--interval", "0.2"],
    ]:
        rc = cli.run_cli(argv)
        assert rc == 0, f"CLI v2.9.0 command failed: {argv}"
        out = capsys.readouterr().out
        assert len(out.strip()) > 20
