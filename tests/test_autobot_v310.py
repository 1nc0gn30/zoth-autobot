"""Zoth AutoBot v3.1.0 tests — SSRF-safe Sovereign Webhook Delivery, HMAC signing, policy & CLI probes."""
from __future__ import annotations

import json
import sys
import threading
import time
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
import governor
import mcp_server
import notify
import server


class _CaptureWebhookServer:
    def __init__(self, status: int = 200) -> None:
        self.received: list[dict[str, Any]] = []
        self.status = status
        parent = self

        class _H(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                ln = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(ln) if ln > 0 else b""
                parent.received.append({
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "raw": raw,
                    "json": json.loads(raw.decode("utf-8")) if raw else {},
                })
                self.send_response(parent.status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        self._httpd = HTTPServer(("127.0.0.1", 0), _H)
        self.port = self._httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/hook"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()


def test_webhook_url_ssrf_and_zero_cloud_egress_guard():
    # Allowed sovereign targets
    for good in (
        "",
        "http://127.0.0.1:9000/hook",
        "http://localhost:8080/alerts",
        "http://[::1]:9000/hook",
        "http://192.168.1.42:9123/hook",
        "http://10.0.0.5:8000/hook",
        "http://172.16.0.10:8000/hook",
        "http://100.64.12.34:8199/hook",  # Tailscale CGNAT
        "https://zoth-node.tail1234.ts.net/hook",
        "http://workstation.local:9000/hook",
    ):
        ok, err = notify.validate_webhook_url(good)
        assert ok is True, f"Expected allowed URL {good!r}, got error {err!r}"

    # Blocked external, cloud metadata, scheme-smuggling, credential & control-char attacks
    for bad in (
        "https://evil.example.com/exfil",
        "https://hooks.slack.com/services/T000/B000/XXX",
        "http://169.254.169.254/latest/meta-data/",
        "http://[fe80::1]/meta",
        "http://8.8.8.8/hook",
        "http://0.0.0.0:9000/hook",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
        "http://user:pass@127.0.0.1:9000/hook",
        "http://127.0.0.1:9000/hook\r\nX-Injected: 1",
        "http:///no-host",
    ):
        ok, err = notify.validate_webhook_url(bad)
        assert ok is False and err, f"Expected blocked URL {bad!r}"


def test_signed_webhook_delivery_hmac_verification_and_dedupe(monkeypatch: pytest.MonkeyPatch):
    notify.reset_delivery_state()
    secret = "sovereign-hmac-secret-v310"
    monkeypatch.setenv("ZOTH_AUTOBOT_WEBHOOK_SECRET", secret)
    cap = _CaptureWebhookServer(status=202)
    try:
        alert = {
            "id": "al_1",
            "severity": "critical",
            "kind": "PRE_COMPACTION_RESCUE",
            "session_id": "agy:s-hmac",
            "runtime": "agy",
            "entity": "zoth-autobot",
            "message": "AGY 'zoth-autobot' crossed rescue horizon",
        }
        res = notify.send_webhook_sync(cap.url, alert, version="3.1.0")
        assert res["ok"] is True
        assert res["status"] == 202
        assert res["signed"] is True
        assert res["signature_preview"].startswith("sha256=")
        assert len(cap.received) == 1
        rec = cap.received[0]
        expected_sig = notify.compute_signature(rec["raw"], secret)
        assert rec["headers"]["x-zoth-autobot-signature"] == expected_sig
        assert rec["headers"]["x-zoth-autobot-event"] == "PRE_COMPACTION_RESCUE"
        assert rec["json"]["schema"] == "zoth-autobot-alert/v1"

        # Async dispatch obeys severity gate & per-session dedupe cooldown
        assert notify.dispatch_alert_async(
            {**alert, "severity": "high"},
            webhook_url=cap.url,
            min_severity="critical",
        ) is False
        assert notify.dispatch_alert_async(alert, webhook_url=cap.url, min_severity="critical") is True
        assert notify.dispatch_alert_async(alert, webhook_url=cap.url, min_severity="critical") is False
        deadline = time.time() + 3.0
        while (len(cap.received) < 2 or notify.get_delivery_stats()["delivered"] < 2) and time.time() < deadline:
            time.sleep(0.05)
        assert len(cap.received) == 2

        stats = notify.get_delivery_stats()
        assert stats["delivered"] == 2
        assert stats["failed"] == 0
        assert stats["secret_configured"] is True
    finally:
        cap.close()

    # HTTP 500 receiver failure increments failed counter cleanly
    cap500 = _CaptureWebhookServer(status=500)
    try:
        res_err = notify.send_webhook_sync(cap500.url, {"kind": "TEST"})
        assert res_err["ok"] is False and res_err["status"] == 500
    finally:
        cap500.close()

    # Blocked external URL fails immediately without outbound socket
    res_blk = notify.send_webhook_sync("https://example.com/steal", {"kind": "TEST"})
    assert res_blk["ok"] is False and res_blk["status"] == 0


def test_policy_validation_http_test_webhook_metrics_cli_and_mcp(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
):
    notify.reset_delivery_state()
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_QUIET", "1")
    monkeypatch.setenv("ZOTH_AUTOBOT_BOT_OS_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("ZOTH_AUTOBOT_VAULT_URL", "http://127.0.0.1:1")
    bridge.invalidate_vault_cache()

    # GovernorPolicy.validate_patch enforces SSRF & enum guards
    with pytest.raises(ValueError):
        governor.GovernorPolicy.validate_patch({"webhook_url": "https://public.evil.com/hook"})
    with pytest.raises(ValueError):
        governor.GovernorPolicy.validate_patch({"webhook_min_severity": "low"})
    with pytest.raises(ValueError):
        governor.GovernorPolicy.validate_patch({"desktop_notifications": "yes"})

    # GovernorPolicy.from_dict silently strips corrupt/external persisted webhook URLs
    sanitized = governor.GovernorPolicy.from_dict({"webhook_url": "https://evil.com/x", "webhook_min_severity": "bogus"})
    assert sanitized.webhook_url == ""
    assert sanitized.webhook_min_severity == "critical"

    cap = _CaptureWebhookServer(status=200)
    server.ENGINE = server.AutoBotEngine()
    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    base = f"http://127.0.0.1:{port}"
    th = threading.Thread(target=httpd.serve_forever, daemon=True)
    th.start()
    try:
        # Reject external webhook URL on POST /api/policy -> 400
        req_bad = urllib.request.Request(
            f"{base}/api/policy",
            data=json.dumps({"webhook_url": "https://169.254.169.254/meta"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc:
            urllib.request.urlopen(req_bad, timeout=3)
        assert exc.value.code == 400

        # Save valid loopback webhook URL on POST /api/policy -> 200
        req_ok = urllib.request.Request(
            f"{base}/api/policy",
            data=json.dumps({"webhook_url": cap.url, "webhook_min_severity": "high"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_ok, timeout=3) as resp:
            pol_resp = json.loads(resp.read())
        assert pol_resp["ok"] is True
        assert pol_resp["policy"]["webhook_url"] == cap.url
        assert pol_resp["policy"]["webhook_min_severity"] == "high"

        # POST /api/alerts/test-webhook uses configured policy URL and delivers cleanly
        req_probe = urllib.request.Request(
            f"{base}/api/alerts/test-webhook",
            data=b"{}",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_probe, timeout=5) as resp:
            probe_data = json.loads(resp.read())
        assert probe_data["ok"] is True
        assert probe_data["status"] == 200
        assert probe_data["delivery"]["delivered"] >= 1
        kinds_before = [r["json"]["alert"]["kind"] for r in cap.received]
        assert "WEBHOOK_TEST" in kinds_before
        before_cli_cnt = len(cap.received)

        # GET /api/alerts includes delivery stats
        with urllib.request.urlopen(f"{base}/api/alerts", timeout=3) as resp:
            al_data = json.loads(resp.read())
        assert al_data["delivery"]["delivered"] >= 1

        # GET /metrics exposes webhook delivery counters
        with urllib.request.urlopen(f"{base}/metrics", timeout=3) as resp:
            metrics_txt = resp.read().decode("utf-8")
        assert "zoth_autobot_webhook_deliveries_total" in metrics_txt
        assert "zoth_autobot_webhook_failures_total" in metrics_txt

        # CLI alerts --test-webhook works in both HTTP & --local modes
        assert cli.run_cli(["--url", base, "alerts", "--test-webhook"]) == 0
        capsys.readouterr()
        assert cli.run_cli(["--local", "alerts", "--test-webhook", cap.url]) == 0
        capsys.readouterr()
        assert len(cap.received) == before_cli_cnt + 2

        # MCP autobot_alerts includes delivery stats & matches daemon VERSION
        init = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert init is not None and init["result"]["serverInfo"]["version"] == server.VERSION
        mcp_al = mcp_server.handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "autobot_alerts", "arguments": {}}})
        assert mcp_al is not None and mcp_al["result"]["isError"] is False
        mcp_payload = json.loads(mcp_al["result"]["content"][0]["text"])
        assert "delivery" in mcp_payload
    finally:
        server.ENGINE.stop_watcher()
        httpd.shutdown()
        httpd.server_close()
        cap.close()


def test_notify_dns_rebinding_desktop_and_unreachable_edges(monkeypatch: pytest.MonkeyPatch):
    notify.reset_delivery_state()
    # Empty URL fails cleanly
    assert notify.send_webhook_sync("", {"kind": "TEST"})["error"] == "webhook_url_empty"

    # DNS rebinding defense: *.ts.net resolving to public IP 8.8.8.8 must be rejected
    monkeypatch.setattr(notify.socket, "getaddrinfo", lambda host, port, proto=0: [(2, 1, 6, "", ("8.8.8.8", 0))])
    res_rebind = notify.send_webhook_sync("https://fake.ts.net/hook", {"kind": "TEST"})
    assert res_rebind["ok"] is False
    assert "outside sovereign" in res_rebind["error"]

    # DNS resolving to Tailscale CGNAT IP 100.64.5.9 passes host verification
    monkeypatch.setattr(notify.socket, "getaddrinfo", lambda host, port, proto=0: [(2, 1, 6, "", ("100.64.5.9", 0))])
    assert notify._verify_resolved_host("node.ts.net")[0] is True

    # DNS lookup failure handled cleanly
    def _fail_dns(host, port, proto=0):
        raise OSError("nxdomain")

    monkeypatch.setattr(notify.socket, "getaddrinfo", _fail_dns)
    assert notify._verify_resolved_host("missing.local")[0] is False

    # Connection refused on loopback port 1 records failure cleanly without raising
    res_conn = notify.send_webhook_sync("http://127.0.0.1:1/hook", {"kind": "TEST"}, timeout=0.5)
    assert res_conn["ok"] is False and res_conn["status"] == 0

    # Desktop notification helper mocked cleanly (verifies subprocess.run + '--' flag separator)
    spawned: list[list[str]] = []
    monkeypatch.setattr(notify.shutil, "which", lambda name: "/usr/bin/notify-send")
    monkeypatch.setattr(notify.subprocess, "run", lambda cmd, **kw: spawned.append(cmd))
    assert notify._send_desktop_notification({"severity": "critical", "kind": "PRE_COMPACTION_RESCUE", "message": "Rescue"}) is True
    assert spawned and "--urgency" in spawned[0] and "critical" in spawned[0] and "--" in spawned[0]

    # Missing notify-send returns False cleanly
    monkeypatch.setattr(notify.shutil, "which", lambda name: None)
    assert notify._send_desktop_notification({"severity": "high", "kind": "DECISION_PROMOTED", "message": "Forge"}) is False

