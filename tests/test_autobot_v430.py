"""Comprehensive v4.3.0 backend, protocol, MCP annotation, diagnostics & CLI verification suite."""

from __future__ import annotations

import http.client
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
import diagnostics
import mcp_server
import runtime_integrator
import server


@pytest.fixture()
def isolated_v430_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    monkeypatch.setenv("ZOTH_BOT_OS_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ZOTH_VAULT_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ZOTH_CHRONICLE_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_bot_os_cache()
    bridge.invalidate_vault_cache()
    context_monitor.clear_monitor_caches()
    runtime_integrator.invalidate_integration_cache()
    monkeypatch.setattr(server, "ENGINE", server.AutoBotEngine())
    return tmp_path


@pytest.fixture()
def live_v430_server(isolated_v430_env: Path):
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", port
    finally:
        httpd.shutdown()
        httpd.server_close()


def _http_req(
    base: str,
    path: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
) -> tuple[int, bytes, dict[str, str]]:
    req = urllib.request.Request(f"{base}{path}", headers=headers or {}, method=method)
    try:
        with urllib.request.urlopen(req, timeout=8.0) as resp:  # nosec B310
            return resp.status, resp.read(), {k.lower(): v for k, v in resp.headers.items()}
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), {k.lower(): v for k, v in exc.headers.items()}


def test_windows_endpoints_parity_with_sessions(live_v430_server) -> None:
    base, _ = live_v430_server

    # 1. GET /api/windows matches /api/sessions
    st_s, raw_s, _ = _http_req(base, "/api/sessions?refresh=1")
    st_w, raw_w, _ = _http_req(base, "/api/windows?refresh=1")
    assert st_s == 200 and st_w == 200
    sess_data = json.loads(raw_s)
    win_data = json.loads(raw_w)
    assert win_data["ok"] is True
    assert win_data["count"] == sess_data["count"]
    assert win_data["runtime_counts"] == sess_data["runtime_counts"]
    assert [s["session_id"] for s in win_data["sessions"]] == [s["session_id"] for s in sess_data["sessions"]]

    # 2. Runtime filter parity (?runtime=muse&refresh=1 and cached byte-identical parity)
    st_wm_r, raw_wm_r, _ = _http_req(base, "/api/windows?runtime=muse&refresh=1")
    st_sm, raw_sm, _ = _http_req(base, "/api/sessions?runtime=muse")
    st_wm, raw_wm, _ = _http_req(base, "/api/windows?runtime=muse")
    assert st_wm_r == 200 and st_sm == 200 and st_wm == 200
    wm_refreshed = json.loads(raw_wm_r)
    assert wm_refreshed["ok"] is True and wm_refreshed["runtime_filter"] == "muse"
    assert wm_refreshed["count"] == 2 and all(s["runtime"] == "muse" for s in wm_refreshed["sessions"])
    assert json.loads(raw_wm) == json.loads(raw_sm)

    # 3. HEAD /api/windows returns 200 with empty body
    st_wh, raw_wh, hdrs_wh = _http_req(base, "/api/windows", method="HEAD")
    assert st_wh == 200 and raw_wh == b""
    assert "application/json" in hdrs_wh.get("content-type", "")

    # 4. GET & HEAD /api/windows/<id> match /api/sessions/<id>, plus 404 on unknown id
    sid = sess_data["sessions"][0]["session_id"]
    st_s1, raw_s1, _ = _http_req(base, f"/api/sessions/{sid}")
    st_w1, raw_w1, _ = _http_req(base, f"/api/windows/{sid}")
    assert st_s1 == 200 and st_w1 == 200
    assert json.loads(raw_w1) == json.loads(raw_s1)

    st_w1h, raw_w1h, _ = _http_req(base, f"/api/windows/{sid}", method="HEAD")
    assert st_w1h == 200 and raw_w1h == b""

    st_404, raw_404, _ = _http_req(base, "/api/windows/does-not-exist-999")
    assert st_404 == 404 and json.loads(raw_404)["error"] == "session_not_found"


def test_openapi_31_endpoint_and_host_sanitization(live_v430_server) -> None:
    base, port = live_v430_server

    # 1. GET /api/openapi.json returns valid OpenAPI 3.1.0 with >= 45 documented paths
    st, raw, hdrs = _http_req(base, "/api/openapi.json")
    assert st == 200
    assert "application/json" in hdrs.get("content-type", "")
    spec = json.loads(raw)
    assert spec["openapi"] == "3.1.0"
    assert spec["info"]["version"] == "4.3.0"
    assert spec["servers"][0]["url"] == base
    paths = spec["paths"]
    assert len(paths) >= 45

    required_paths = {
        "/health",
        "/metrics",
        "/showcase",
        "/media/{file}",
        "/api/openapi.json",
        "/api/overview",
        "/api/sessions",
        "/api/windows",
        "/api/windows/{session_id}",
        "/api/sessions/{session_id}",
        "/api/replay/{session_id}",
        "/api/timeline",
        "/api/handoffs",
        "/api/handoff-brief/{session_id}",
        "/api/continuity/project",
        "/api/simulate/session",
        "/api/simulate/sweep",
        "/api/evaluate",
        "/api/calibration",
        "/api/doctor",
        "/api/analytics",
        "/api/alerts",
        "/api/alerts/clear",
        "/api/alerts/test-webhook",
        "/api/peers",
        "/api/peers/probe",
        "/api/bots",
        "/api/bots/create",
        "/api/bots/import",
        "/api/bots/deleted",
        "/api/bots/activity",
        "/api/bots/trash/empty",
        "/api/bots/{id}/detail",
        "/api/bots/{id}/export",
        "/api/bots/{id}/media",
        "/api/bots/{id}/update",
        "/api/bots/{id}/delete",
        "/api/bots/{id}/restore",
        "/api/bots/{id}/clone",
        "/api/workspaces",
        "/api/workspaces/inspect",
        "/api/integrations",
        "/api/integrations/install",
        "/api/route",
        "/api/backfill",
        "/api/fleet/audit",
        "/api/fleet/merge",
        "/api/export/blueprint/{session_id}",
        "/api/state/export",
        "/api/state/import",
        "/api/forge",
        "/api/feedback",
        "/api/policy",
        "/api/ledger",
        "/api/scan",
        "/api/events",
    }
    assert required_paths.issubset(set(paths.keys()))

    # 2. HEAD /api/openapi.json works cleanly
    st_h, raw_h, _ = _http_req(base, "/api/openapi.json", method="HEAD")
    assert st_h == 200 and raw_h == b""

    # 3. Malicious Host header falls back cleanly without injection
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", "/api/openapi.json", headers={"Host": "evil.example/inject?x=1"})
        resp = conn.getresponse()
        body = json.loads(resp.read())
        assert resp.status == 200
        assert "evil.example" not in body["servers"][0]["url"]
        assert body["servers"][0]["url"].startswith("http://127.0.0.1:")
    finally:
        conn.close()


def test_mcp_all_18_tools_have_standard_annotations() -> None:
    assert mcp_server.SERVER_INFO["version"] == "4.3.0"
    resp = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 43, "method": "tools/list"})
    assert resp is not None
    tools = resp["result"]["tools"]
    assert len(tools) == 18

    expected_readonly = {
        "autobot_scan_windows",
        "autobot_handoffs",
        "autobot_timeline",
        "autobot_simulate_session",
        "autobot_evaluate_context",
        "autobot_fleet_audit",
        "autobot_calibration_prove",
        "autobot_project_continuity",
        "autobot_doctor",
        "autobot_replay_trajectory",
        "autobot_alerts",
        "autobot_peer_fleet",
        "autobot_handoff_brief",
        "autobot_route_bot",
    }
    expected_mutating: dict[str, tuple[bool, bool]] = {
        # tool_name -> (destructiveHint, idempotentHint)
        "autobot_forge_bot": (False, True),
        "autobot_feedback": (False, False),
        "autobot_bot_studio": (True, False),
        "autobot_backfill_corpus": (False, True),
    }
    assert expected_readonly | set(expected_mutating.keys()) == {t["name"] for t in tools}

    for tool in tools:
        ann = tool.get("annotations")
        assert isinstance(ann, dict), f"Missing annotations on {tool['name']}"
        assert isinstance(ann.get("title"), str) and len(ann["title"]) >= 5
        for hint_key in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert type(ann.get(hint_key)) is bool, f"{tool['name']}.{hint_key} must be bool"
        assert ann["openWorldHint"] is False

        if tool["name"] in expected_readonly:
            assert ann["readOnlyHint"] is True
            assert ann["destructiveHint"] is False
            assert ann["idempotentHint"] is True
        else:
            exp_destr, exp_idemp = expected_mutating[tool["name"]]
            assert ann["readOnlyHint"] is False
            assert ann["destructiveHint"] is exp_destr
            assert ann["idempotentHint"] is exp_idemp


def test_doctor_has_10_checks_including_runtime_integrations(
    isolated_v430_env: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = isolated_v430_env / "doctor_home"
    fake_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))
    runtime_integrator.invalidate_integration_cache()

    # 1. Default run_doctor() returns 10 checks; unwired temp home reports WARN cleanly (ok=True)
    doc = diagnostics.run_doctor(check_bridges=True, check_wrappers=True)
    assert doc["ok"] is True
    assert doc["version"] == "4.3.0"
    assert doc["total"] == 10
    assert len(doc["checks"]) == 10
    hook_chk = next(c for c in doc["checks"] if c["id"] == "runtime_integrations")
    assert hook_chk["label"] == "Multi-Runtime MCP & Skill Hooks"
    assert hook_chk["status"] == "warn"
    assert "0/3 ready" in hook_chk["detail"]

    # 2. Wire AGY, Hermes (+ 2 profiles), and Muse into isolated fake_home -> 10th check PASSes
    (fake_home / ".hermes" / "profiles" / "alpha").mkdir(parents=True)
    (fake_home / ".hermes" / "profiles" / "beta").mkdir(parents=True)
    (fake_home / ".hermes" / "config.yaml").write_text("model: demo\n", encoding="utf-8")
    (fake_home / ".hermes" / "profiles" / "alpha" / "config.yaml").write_text("model: a\n", encoding="utf-8")
    (fake_home / ".hermes" / "profiles" / "beta" / "config.yaml").write_text("model: b\n", encoding="utf-8")
    inst = runtime_integrator.install_runtime_integrations(home_dir=fake_home, binary_path="/usr/local/bin/zoth-autobot")
    assert inst["ok"] is True and inst["status"]["all_ready"] is True

    doc_wired = diagnostics.run_doctor(check_bridges=True, check_wrappers=True)
    assert doc_wired["total"] == 10
    wired_chk = next(c for c in doc_wired["checks"] if c["id"] == "runtime_integrations")
    assert wired_chk["status"] == "pass"
    assert "3/3 ready" in wired_chk["detail"]
    assert "Hermes 2/2 profiles" in wired_chk["detail"]

    # 3. Exception inside get_integration_status degrades gracefully to WARN
    def _boom(*_a: Any, **_kw: Any) -> dict[str, Any]:
        raise RuntimeError("simulated probe failure")

    monkeypatch.setattr(runtime_integrator, "get_integration_status", _boom)
    doc_err = diagnostics.run_doctor(check_bridges=False, check_wrappers=False)
    err_chk = next(c for c in doc_err["checks"] if c["id"] == "runtime_integrations")
    assert err_chk["status"] == "warn" and "simulated probe failure" in err_chk["detail"]


def test_cli_openapi_and_showcase_local_and_http(
    live_v430_server,
    isolated_v430_env: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    base, _ = live_v430_server

    # 1. CLI --local openapi (JSON, --table, --out)
    assert cli.run_cli(["--local", "openapi"]) == 0
    oa_local = json.loads(capsys.readouterr().out)
    assert oa_local["openapi"] == "3.1.0"
    assert oa_local["info"]["version"] == "4.3.0"
    assert "/api/windows" in oa_local["paths"]

    assert cli.run_cli(["--local", "--table", "openapi"]) == 0
    oa_tbl = capsys.readouterr().out
    assert "ZOTH AUTOBOT OPENAPI 3.1.0" in oa_tbl
    assert "/api/windows" in oa_tbl

    oa_file = isolated_v430_env / "openapi.json"
    assert cli.run_cli(["--local", "openapi", "--out", str(oa_file)]) == 0
    oa_w = json.loads(capsys.readouterr().out)
    assert oa_w["ok"] is True and oa_file.is_file()
    assert json.loads(oa_file.read_text(encoding="utf-8"))["openapi"] == "3.1.0"

    # 2. CLI HTTP openapi + --out
    assert cli.run_cli(["--url", base, "openapi"]) == 0
    oa_http = json.loads(capsys.readouterr().out)
    assert oa_http["openapi"] == "3.1.0" and oa_http["servers"][0]["url"] == base

    oa_http_file = isolated_v430_env / "openapi_http.json"
    assert cli.run_cli(["--url", base, "openapi", "--out", str(oa_http_file)]) == 0
    capsys.readouterr()
    assert oa_http_file.is_file()

    # 3. CLI --local showcase (JSON + --table + --open mocked)
    assert cli.run_cli(["--local", "showcase"]) == 0
    sc_local = json.loads(capsys.readouterr().out)
    assert sc_local["ok"] is True
    assert sc_local["version"] == "4.3.0"
    assert sc_local["showcase_url"].endswith("/showcase")
    assert sc_local["public_media_count"] >= 4
    assert sc_local["docs_media_count"] >= 4
    assert sc_local["total_bytes"] > 0

    assert cli.run_cli(["--local", "showcase", "--table"]) == 0
    sc_tbl = capsys.readouterr().out
    assert "ZOTH AUTOBOT SHOWCASE v4.3.0" in sc_tbl
    assert "zoth-autobot-showreel.mp4" in sc_tbl

    opened_urls: list[str] = []
    monkeypatch.setattr(cli.webbrowser, "open", lambda url: opened_urls.append(url) or True)
    assert cli.run_cli(["--url", base, "showcase", "--open"]) == 0
    sc_http = json.loads(capsys.readouterr().out)
    assert sc_http["ok"] is True
    assert sc_http["opened"] is True
    assert sc_http["showcase_http_status"] == 200
    assert opened_urls == [f"{base}/showcase"]


def test_domain_attribution_blocks_bulk_dump_and_prefers_matched_bot(tmp_path: Path) -> None:
    import synthesizer

    ws_root = tmp_path / "NullAITech"
    repo = ws_root / "zoth-autobot"
    repo.mkdir(parents=True)

    # 1. Bulk multi-domain tool output (e.g. /api/overview listing 5 unrelated bots) must not pollute top_domain
    events = [
        ("user", "prompt", f"Fix route_prompt_to_bot inside {repo}/governor.py"),
        (
            "tool",
            "run_command",
            "fleet: alpha-site.org beta-site.org gamma-site.org delta-site.org epsilon-site.org",
        ),
    ]
    sig = context_monitor._extract_signals_from_texts(events, workspace_root=ws_root, anchored_workspaces=[str(repo)])
    assert sig["dominant_entity"] == "zoth-autobot"
    assert sig["domain"] == ""

    # 2. Single explicit project domain in user prompt still attaches cleanly
    sig_single = context_monitor._extract_signals_from_texts(
        [("user", "prompt", f"Deploy {repo}/index.html to autobot.dev")],
        workspace_root=ws_root,
        anchored_workspaces=[str(repo)],
    )
    assert sig_single["domain"] == "autobot.dev"

    # 3. Matched bot's canonical domain takes precedence over an incidental scraped domain in build_handoff_brief
    verdict = {
        "session_id": "agy:test-dom",
        "runtime": "agy",
        "decision": "ROUTE_EXISTING",
        "composite_score": 0.85,
        "focus": {"dominant_entity": "zoth-autobot", "domain": "unrelated-scrape.org", "workspace_path": str(repo)},
        "matched_bot": {"id": "zoth-autobot", "name": "Zoth AutoBot", "domain": "https://zoth.nullai.tech/"},
        "context_window": {"fill_pct": 42.0, "current_tokens": 84000, "compaction_ceiling": 200000},
        "blueprint": {"name": "Zoth AutoBot", "archetype": "systems_daemon"},
    }
    brief = synthesizer.build_handoff_brief(None, verdict)
    assert brief["domain"] == "zoth.nullai.tech"
    assert "zoth.nullai.tech" in brief["markdown"]
    assert "unrelated-scrape.org" not in brief["markdown"]
