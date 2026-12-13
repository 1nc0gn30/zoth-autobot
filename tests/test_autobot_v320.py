"""Zoth AutoBot v3.2.0 tests — Multi-Host Tailscale/LAN Sovereign Peer Fleet Aggregation."""
from __future__ import annotations

import json
import sys
import threading
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import bridge
import cli
import mcp_server
import notify
import peers
import server


class _MockPeerAutoBot:
    """Minimal loopback HTTP server mocking a remote Zoth AutoBot peer /api/overview."""

    def __init__(self, payload: dict[str, Any], *, status: int = 200) -> None:
        self.payload = payload
        self.status = status
        parent = self

        class _H(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def do_GET(self) -> None:
                body = json.dumps(parent.payload).encode("utf-8")
                self.send_response(parent.status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._httpd = HTTPServer(("127.0.0.1", 0), _H)
        self.port = self._httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_peer_url_validation_ssrf_and_cap():
    assert peers.validate_peer_urls(None) == []
    assert peers.validate_peer_urls([
        "http://127.0.0.1:8192/",
        "http://127.0.0.1:8192/api/overview",
        "https://vps-node.tail1234.ts.net:8192/",
        "http://100.64.10.22:8192",
    ]) == [
        "http://127.0.0.1:8192",
        "https://vps-node.tail1234.ts.net:8192",
        "http://100.64.10.22:8192",
    ]

    with pytest.raises(ValueError):
        peers.validate_peer_urls("not-a-list")
    with pytest.raises(ValueError):
        peers.validate_peer_urls([123])
    with pytest.raises(ValueError):
        peers.validate_peer_urls([f"http://127.0.0.1:{8200 + i}" for i in range(9)])
    for bad in (
        "https://public.example.com:8192",
        "http://169.254.169.254:8192",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            peers.validate_peer_urls([bad])


def test_peer_probe_dns_rebinding_non_autobot_and_cache(monkeypatch: pytest.MonkeyPatch):
    peers.reset_peer_cache()
    assert peers.probe_peer("")["error"] == "peer_url_empty"
    assert peers.probe_peer("https://evil.example.com")["online"] is False

    # DNS rebinding guard blocks *.ts.net resolving to public IP
    with monkeypatch.context() as m:
        m.setattr(notify.socket, "getaddrinfo", lambda h, p, *a, **kw: [(2, 1, 6, "", ("1.1.1.1", 0))])
        res_reb = peers.probe_peer("https://rebind.ts.net:8192", use_cache=True)
        assert res_reb["online"] is False and "outside sovereign" in res_reb["error"]

    # Remote endpoint that is not a Zoth AutoBot daemon fails validation cleanly
    not_autobot = _MockPeerAutoBot({"service": "other-app"})
    try:
        res_other = peers.probe_peer(not_autobot.url)
        assert res_other["online"] is False and "not a Zoth AutoBot" in res_other["error"]
    finally:
        not_autobot.close()


def test_multi_peer_aggregation_http_cli_metrics_and_mcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    peers.reset_peer_cache()
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_BOT_OS_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ZOTH_AUTOBOT_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_vault_cache()

    mock_peer = _MockPeerAutoBot({
        "ok": True,
        "service": "zoth-autobot",
        "version": "3.2.0",
        "policy": {"mode": "autonomous"},
        "monitor_metrics": {"last_scan_ms": 5.2},
        "summary": {
            "total_sessions": 7,
            "active_sessions": 2,
            "agy_sessions": 4,
            "hermes_sessions": 2,
            "muse_sessions": 1,
            "forge_ready": 2,
            "evolve_ready": 1,
            "pre_compaction_rescues": 1,
            "fleet_health_score": 96,
        },
        "sessions": [
            {
                "session_id": "muse:remote-1",
                "runtime": "muse",
                "decision": "FORGE_BOT",
                "composite_score": 0.91,
                "pre_compaction_rescue": True,
                "title": "Remote Quest VR build pipeline",
                "focus": {"dominant_entity": "vr-release-pack"},
                "context_window": {"fill_pct": 78.5},
            }
        ],
    })
    server.ENGINE = server.AutoBotEngine()
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    base = f"http://127.0.0.1:{port}"
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        # Reject external peer on POST /api/peers/probe -> 400
        req_bad = urllib.request.Request(
            f"{base}/api/peers/probe",
            data=json.dumps({"peer_url": "https://evil.com:8192"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req_bad, timeout=3)
        assert exc.value.code == 400

        # Probe valid loopback mock peer -> 200 online
        req_probe = urllib.request.Request(
            f"{base}/api/peers/probe",
            data=json.dumps({"peer_url": mock_peer.url}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_probe, timeout=5) as resp:
            pr = json.loads(resp.read())
        assert pr["ok"] is True
        assert pr["node"]["version"] == "3.2.0"
        assert pr["node"]["sessions"] == 7

        # Configure 1 online peer + 1 unreachable loopback peer via POST /api/policy
        req_pol = urllib.request.Request(
            f"{base}/api/policy",
            data=json.dumps({"peer_urls": [mock_peer.url, "http://127.0.0.1:1"]}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_pol, timeout=5) as resp:
            pol_d = json.loads(resp.read())
        assert pol_d["ok"] is True and len(pol_d["policy"]["peer_urls"]) == 2

        # GET /api/peers aggregates local + 1 online remote + 1 offline remote
        with urllib.request.urlopen(f"{base}/api/peers?refresh=1", timeout=6) as resp:
            agg = json.loads(resp.read())
        assert agg["ok"] is True
        assert agg["total_nodes"] == 3
        assert agg["online_nodes"] == 2
        assert agg["remote_peers"] == 2
        assert agg["remote_online"] == 1
        assert agg["fleet_sessions"] >= 7
        assert any(h["session_id"] == "muse:remote-1" for h in agg["actionable_highlights"])

        # Second call hits 15s peer cache cleanly
        with urllib.request.urlopen(f"{base}/api/peers", timeout=4) as resp:
            agg_cached = json.loads(resp.read())
        assert agg_cached["remote_online"] == 1

        # Prometheus /metrics exposes peer counts
        with urllib.request.urlopen(f"{base}/metrics", timeout=3) as resp:
            mtxt = resp.read().decode("utf-8")
        assert "zoth_autobot_peers_configured 2" in mtxt
        assert "zoth_autobot_peers_online 1" in mtxt

        # CLI peers (HTTP table, HTTP probe, --local table, --local probe)
        assert cli.run_cli(["--url", base, "peers", "--table"]) == 0
        tbl_out = capsys.readouterr().out
        assert "SOVEREIGN PEER FLEET" in tbl_out and "ONLINE" in tbl_out and "OFFLINE" in tbl_out
        assert cli.run_cli(["--url", base, "peers", "--probe", mock_peer.url]) == 0
        capsys.readouterr()
        assert cli.run_cli(["--local", "peers", "--table"]) == 0
        capsys.readouterr()
        assert cli.run_cli(["--local", "peers", "--probe", mock_peer.url]) == 0
        capsys.readouterr()
        assert cli.run_cli(["--local", "peers", "--probe", "https://public.evil.com"]) == 1
        capsys.readouterr()

        # MCP 14th tool autobot_peer_fleet
        lst = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert lst is not None and len(lst["result"]["tools"]) == 18
        call_agg = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "autobot_peer_fleet", "arguments": {}}})
        assert call_agg is not None and call_agg["result"]["isError"] is False
        assert json.loads(call_agg["result"]["content"][0]["text"])["remote_online"] == 1
        call_probe = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "autobot_peer_fleet", "arguments": {"probe_url": mock_peer.url}}})
        assert call_probe is not None and call_probe["result"]["isError"] is False
        assert json.loads(call_probe["result"]["content"][0]["text"])["ok"] is True
    finally:
        server.ENGINE.stop_watcher()
        httpd.shutdown()
        httpd.server_close()
        mock_peer.close()
