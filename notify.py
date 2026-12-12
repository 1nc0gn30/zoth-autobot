"""
Zoth AutoBot — Opt-In Sovereign Alert Delivery (Loopback / LAN / Tailscale Webhooks & Desktop Notify).

Zero-dependency stdlib delivery helper for PRE_COMPACTION_RESCUE and FORGE_BOT transition alerts:
- Strict SSRF-safe URL validation: allows ONLY http/https to loopback (127.0.0.1, localhost, ::1),
  RFC-1918 private LAN, or Tailscale CGNAT (100.64.0.0/10, *.ts.net). Explicitly blocks public
  internet endpoints, cloud metadata IPs (169.254.169.254), and non-HTTP schemes (file://, etc.).
- Optional HMAC-SHA256 signing via `X-Zoth-AutoBot-Signature: sha256=<hex>`.
- Non-blocking background dispatch with per-session cooldown deduplication so a 6s scan loop never
  floods downstream receivers.
"""
from __future__ import annotations

import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import shutil
import socket
import ssl
import subprocess  # nosec B404
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

_SOVEREIGN_V4_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # Tailscale CGNAT
)
_SOVEREIGN_V6_NETS = (
    ipaddress.ip_network("::1/128"),
    ipaddress.ip_network("fc00::/7"),  # IPv6 ULA
)
_HOST_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
_DELIVERY_COOLDOWN_SEC = 180.0
_MAX_COOLDOWN_KEYS = 256
_LOCK = threading.Lock()


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block all HTTP 30x redirects so SSRF/signature forwarding cannot escape validated hosts."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:
        return None


def build_pinned_opener(pinned_ip: str) -> urllib.request.OpenerDirector:
    """Build a proxy-free, redirect-free opener whose TCP sockets connect directly to pinned_ip (eliminates DNS-rebinding TOCTOU)."""
    target_ip = str(pinned_ip)

    class _PinnedHTTPConnection(http.client.HTTPConnection):
        def connect(self) -> None:
            self.sock = socket.create_connection((target_ip, self.port), self.timeout, self.source_address)
            if self._tunnel_host:
                self._tunnel()

    class _PinnedHTTPSConnection(http.client.HTTPSConnection):
        def connect(self) -> None:
            raw_sock = socket.create_connection((target_ip, self.port), self.timeout, self.source_address)
            if self._tunnel_host:
                self.sock = raw_sock
                self._tunnel()
            server_hostname = self._tunnel_host if self._tunnel_host else self.host
            ctx = getattr(self, "_context", None) or ssl.create_default_context()
            self.sock = ctx.wrap_socket(raw_sock, server_hostname=server_hostname)

    class _PinnedHTTPHandler(urllib.request.HTTPHandler):
        def http_open(self, req: urllib.request.Request) -> Any:
            return self.do_open(_PinnedHTTPConnection, req)

    class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
        def https_open(self, req: urllib.request.Request) -> Any:
            return self.do_open(_PinnedHTTPSConnection, req, context=ssl.create_default_context())

    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _NoRedirectHandler(),
        _PinnedHTTPHandler(),
        _PinnedHTTPSHandler(),
    )


SOVEREIGN_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirectHandler())

_STATS: dict[str, Any] = {
    "delivered": 0,
    "failed": 0,
    "desktop_sent": 0,
    "last_status": 0,
    "last_error": "",
    "last_delivered_at": 0.0,
    "last_latency_ms": 0.0,
}
_LAST_DISPATCH: dict[str, float] = {}


def _is_sovereign_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Allow ONLY explicit loopback, RFC-1918 LAN, Tailscale CGNAT, or IPv6 ULA CIDRs (unwrap IPv4-mapped IPv6 first)."""
    if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped is not None:
        ip_obj = ip_obj.ipv4_mapped
    if isinstance(ip_obj, ipaddress.IPv4Address):
        return any(ip_obj in net for net in _SOVEREIGN_V4_NETS)
    return any(ip_obj in net for net in _SOVEREIGN_V6_NETS)


def validate_webhook_url(url: str) -> tuple[bool, str]:
    """Validate an opt-in webhook URL against strict loopback/LAN/Tailscale SSRF policy."""
    raw = str(url or "").strip()
    if not raw:
        return True, ""
    if len(raw) > 512 or any(ch in raw for ch in ("\r", "\n", "\x00", " ")):
        return False, "Webhook URL contains invalid characters or exceeds 512 chars"
    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme not in {"http", "https"}:
        return False, f"Disallowed webhook scheme '{parsed.scheme}': only http/https permitted"
    if parsed.username or parsed.password:
        return False, "Embedded credentials in webhook URL are not permitted"
    try:
        port = parsed.port
    except ValueError:
        return False, "Invalid port number in webhook URL"
    if port is not None and not (1 <= port <= 65535):
        return False, "Webhook URL port out of range (1-65535)"
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        return False, "Webhook URL is missing a hostname"
    if host in {"localhost", "ip6-localhost"}:
        return True, ""
    if (host.endswith(".ts.net") or host.endswith(".local")) and _HOST_LABEL_RE.match(host):
        return True, ""
    try:
        ip_obj = ipaddress.ip_address(host)
    except ValueError:
        return False, (
            f"External host '{host}' blocked by zero-cloud-egress policy; "
            "only localhost, loopback, RFC-1918 LAN, Tailscale CGNAT (100.64.0.0/10), or *.ts.net allowed"
        )
    if not _is_sovereign_ip(ip_obj):
        return False, f"IP address '{host}' is outside loopback/RFC-1918/Tailscale ranges"
    return True, ""


def compute_signature(payload_bytes: bytes, secret: str) -> str:
    """Compute hex HMAC-SHA256 webhook signature."""
    mac = hmac.new(secret.encode("utf-8"), payload_bytes, hashlib.sha256).hexdigest()
    return f"sha256={mac}"


def get_delivery_stats() -> dict[str, Any]:
    with _LOCK:
        return {
            "delivered": int(_STATS["delivered"]),
            "failed": int(_STATS["failed"]),
            "desktop_sent": int(_STATS["desktop_sent"]),
            "last_status": int(_STATS["last_status"]),
            "last_error": str(_STATS["last_error"]),
            "last_delivered_at": round(float(_STATS["last_delivered_at"]), 2),
            "last_latency_ms": round(float(_STATS["last_latency_ms"]), 2),
            "secret_configured": bool(os.environ.get("ZOTH_AUTOBOT_WEBHOOK_SECRET", "").strip()),
        }


def reset_delivery_state() -> None:
    """Reset in-memory stats and cooldown map (used in isolated unit tests)."""
    with _LOCK:
        _STATS.update({
            "delivered": 0,
            "failed": 0,
            "desktop_sent": 0,
            "last_status": 0,
            "last_error": "",
            "last_delivered_at": 0.0,
            "last_latency_ms": 0.0,
        })
        _LAST_DISPATCH.clear()


def resolve_sovereign_ip(host: str) -> tuple[bool, str, str]:
    """Resolve host once, verify EVERY returned IP against sovereign CIDRs (including localhost), and return (ok, pinned_ip, err)."""
    low = (host or "").strip().lower().rstrip(".")
    if not low:
        return False, "", "Missing hostname"
    try:
        ip_obj = ipaddress.ip_address(low)
        if _is_sovereign_ip(ip_obj):
            return True, str(ip_obj.ipv4_mapped if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped else ip_obj), ""
        return False, "", f"Blocked IP {low}"
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(low, None, proto=socket.IPPROTO_TCP)
    except OSError as exc:
        return False, "", f"DNS resolution failed for '{low}': {exc}"
    if not infos:
        return False, "", f"No addresses resolved for '{low}'"
    first_ip = ""
    for info in infos:
        addr = str(info[4][0]).split("%", 1)[0]
        try:
            ip_obj = ipaddress.ip_address(addr)
        except ValueError:
            return False, "", f"Invalid resolved address '{addr}'"
        if not _is_sovereign_ip(ip_obj):
            return False, "", f"Resolved address '{addr}' for '{low}' is outside sovereign network ranges"
        if not first_ip:
            first_ip = str(ip_obj.ipv4_mapped if isinstance(ip_obj, ipaddress.IPv6Address) and ip_obj.ipv4_mapped else ip_obj)
    return True, first_ip, ""


def _verify_resolved_host(host: str) -> tuple[bool, str]:
    """Verify host resolves strictly to sovereign loopback/LAN/Tailscale IPs."""
    ok, _ip, err = resolve_sovereign_ip(host)
    return ok, err


def send_webhook_sync(
    url: str,
    alert: dict[str, Any],
    *,
    secret: str = "",
    timeout: float = 3.0,
    version: str = "3.3.0",
) -> dict[str, Any]:
    """Synchronously validate, optionally HMAC-sign, and POST an alert payload."""
    clean_url = str(url or "").strip()
    if not clean_url:
        return {"ok": False, "status": 0, "error": "webhook_url_empty", "latency_ms": 0.0}
    ok_url, err_url = validate_webhook_url(clean_url)
    if not ok_url:
        with _LOCK:
            _STATS["failed"] += 1
            _STATS["last_error"] = err_url[:200]
        return {"ok": False, "status": 0, "error": err_url, "latency_ms": 0.0}

    parsed = urllib.parse.urlparse(clean_url)
    ok_dns, pinned_ip, err_dns = resolve_sovereign_ip(parsed.hostname or "")
    if not ok_dns:
        with _LOCK:
            _STATS["failed"] += 1
            _STATS["last_error"] = err_dns[:200]
        return {"ok": False, "status": 0, "error": err_dns, "latency_ms": 0.0}

    body_obj = {
        "schema": "zoth-autobot-alert/v1",
        "service": "zoth-autobot",
        "version": version,
        "sent_at": round(time.time(), 2),
        "alert": alert,
    }
    raw_bytes = json.dumps(body_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    eff_secret = str(secret or os.environ.get("ZOTH_AUTOBOT_WEBHOOK_SECRET", "")).strip()
    headers = {
        "Content-Type": "application/json; charset=utf-8",
        "User-Agent": f"ZothAutoBot/{version}",
        "X-Zoth-AutoBot-Event": str(alert.get("kind") or "ALERT"),
    }
    sig_preview = ""
    if eff_secret:
        sig = compute_signature(raw_bytes, eff_secret)
        headers["X-Zoth-AutoBot-Signature"] = sig
        sig_preview = sig[:23] + "…"

    opener = build_pinned_opener(pinned_ip)
    req = urllib.request.Request(clean_url, data=raw_bytes, headers=headers, method="POST")
    t0 = time.perf_counter()
    try:
        with opener.open(req, timeout=max(0.5, min(10.0, float(timeout)))) as resp:
            status = int(getattr(resp, "status", 200))
            resp.read(1024)
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        with _LOCK:
            _STATS["delivered"] += 1
            _STATS["last_status"] = status
            _STATS["last_error"] = ""
            _STATS["last_delivered_at"] = time.time()
            _STATS["last_latency_ms"] = lat_ms
        return {
            "ok": 200 <= status < 300,
            "status": status,
            "signed": bool(eff_secret),
            "signature_preview": sig_preview,
            "latency_ms": lat_ms,
            "error": "",
        }
    except urllib.error.HTTPError as exc:
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        err_msg = f"HTTP {exc.code}"
        with _LOCK:
            _STATS["failed"] += 1
            _STATS["last_status"] = int(exc.code)
            _STATS["last_error"] = err_msg
            _STATS["last_latency_ms"] = lat_ms
        return {"ok": False, "status": int(exc.code), "signed": bool(eff_secret), "latency_ms": lat_ms, "error": err_msg}
    except Exception as exc:
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        err_msg = f"{type(exc).__name__}: {exc}"[:180]
        with _LOCK:
            _STATS["failed"] += 1
            _STATS["last_status"] = 0
            _STATS["last_error"] = err_msg
            _STATS["last_latency_ms"] = lat_ms
        return {"ok": False, "status": 0, "signed": bool(eff_secret), "latency_ms": lat_ms, "error": err_msg}


def _send_desktop_notification(alert: dict[str, Any]) -> bool:
    """Fire an optional local desktop notification via notify-send when available."""
    bin_path = shutil.which("notify-send")
    if not bin_path:
        return False
    sev = str(alert.get("severity") or "high").lower()
    urgency = "critical" if sev == "critical" else "normal"
    title = f"Zoth AutoBot · {str(alert.get('kind') or 'ALERT').replace('_', ' ')}"
    body = str(alert.get("message") or "")[:200]
    try:
        subprocess.run(  # nosec B603
            [bin_path, "--urgency", urgency, "--app-name", "Zoth AutoBot", "--", title, body],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2.0,
            check=False,
        )
        with _LOCK:
            _STATS["desktop_sent"] += 1
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def dispatch_alert_async(
    alert: dict[str, Any],
    *,
    webhook_url: str = "",
    min_severity: str = "critical",
    desktop_notifications: bool = False,
    version: str = "3.1.0",
) -> bool:
    """Apply severity filter + per-session dedupe cooldown and dispatch asynchronously."""
    sev = str(alert.get("severity") or "high").lower()
    min_sev = str(min_severity or "critical").lower()
    if min_sev == "critical" and sev != "critical":
        return False
    clean_url = str(webhook_url or "").strip()
    if not clean_url and not desktop_notifications:
        return False

    dedupe_key = f"{alert.get('session_id') or ''}|{alert.get('kind') or ''}"
    now_ts = time.time()
    with _LOCK:
        prev = _LAST_DISPATCH.get(dedupe_key, 0.0)
        if (now_ts - prev) < _DELIVERY_COOLDOWN_SEC:
            return False
        if len(_LAST_DISPATCH) >= _MAX_COOLDOWN_KEYS:
            oldest = sorted(_LAST_DISPATCH.items(), key=lambda kv: kv[1])[:64]
            for k, _ in oldest:
                _LAST_DISPATCH.pop(k, None)
        _LAST_DISPATCH[dedupe_key] = now_ts

    def _worker() -> None:
        if clean_url:
            send_webhook_sync(clean_url, alert, version=version)
        if desktop_notifications:
            _send_desktop_notification(alert)

    threading.Thread(target=_worker, name="zoth-autobot-notify", daemon=True).start()
    return True
