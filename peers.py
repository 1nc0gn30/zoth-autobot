"""
Zoth AutoBot — Multi-Host Tailscale / LAN Sovereign Peer Fleet Aggregation.

Aggregates live GET /api/overview telemetry across up to 8 peer Zoth AutoBot daemons
over loopback, RFC-1918 LAN, or Tailscale (100.64.0.0/10, *.ts.net) into one unified
multi-workstation radar — zero cloud egress, strict SSRF & DNS-rebinding guards,
bounded response reads, parallel ThreadPoolExecutor fan-out, and 15s TTL caching.
"""
from __future__ import annotations

import concurrent.futures
import copy
import json
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

import notify

MAX_PEER_URLS = 8
PEER_CACHE_TTL_SEC = 15.0
PEER_TIMEOUT_SEC = 2.5
MAX_PEER_RESPONSE_BYTES = 1_048_576  # 1 MiB cap per peer response

_LOCK = threading.Lock()
_PEER_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_LAST_COUNTS: dict[str, int] = {"configured": 0, "online": 0}


def normalize_peer_url(raw_url: str) -> str:
    """Validate and normalize a sovereign peer base URL (stripping trailing slashes & paths)."""
    s = str(raw_url or "").strip()
    if not s:
        return ""
    ok, err = notify.validate_webhook_url(s)
    if not ok:
        raise ValueError(err)
    parsed = urllib.parse.urlparse(s)
    base = f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    return base


def validate_peer_urls(raw_urls: Any) -> list[str]:
    """Strictly validate an incoming list of peer URLs (max 8, unique, sovereign-only)."""
    if raw_urls is None:
        return []
    if not isinstance(raw_urls, list):
        raise ValueError("peer_urls must be a JSON array of URL strings")
    if len(raw_urls) > MAX_PEER_URLS:
        raise ValueError(f"peer_urls cannot exceed {MAX_PEER_URLS} peers")
    out: list[str] = []
    seen: set[str] = set()
    for item in raw_urls:
        if not isinstance(item, str):
            raise ValueError("Each peer_urls entry must be a string")
        norm = normalize_peer_url(item)
        if norm and norm not in seen:
            seen.add(norm)
            out.append(norm)
    return out


def reset_peer_cache() -> None:
    with _LOCK:
        _PEER_CACHE.clear()
        _LAST_COUNTS["configured"] = 0
        _LAST_COUNTS["online"] = 0


def get_peer_metrics_snapshot() -> dict[str, int]:
    with _LOCK:
        return {"configured": int(_LAST_COUNTS["configured"]), "online": int(_LAST_COUNTS["online"])}


def _extract_actionable(sessions: list[Any], host_label: str, peer_url: str) -> list[dict[str, Any]]:
    highlights: list[dict[str, Any]] = []
    for s in sessions:
        if not isinstance(s, dict):
            continue
        dec = str(s.get("decision") or "")
        if dec not in {"FORGE_BOT", "EVOLVE_BOT"}:
            continue
        cw = s.get("context_window") if isinstance(s.get("context_window"), dict) else {}
        foc = s.get("focus") if isinstance(s.get("focus"), dict) else {}
        highlights.append({
            "host": host_label,
            "peer_url": peer_url,
            "session_id": str(s.get("session_id") or ""),
            "runtime": str(s.get("runtime") or ""),
            "decision": dec,
            "entity": str(foc.get("dominant_entity") or "general"),
            "fill_pct": round(float(cw.get("fill_pct") or 0.0), 1),
            "score": round(float(s.get("composite_score") or 0.0), 2),
            "pre_compaction_rescue": bool(s.get("pre_compaction_rescue")),
            "title": str(s.get("title") or "")[:90],
        })
    highlights.sort(key=lambda h: (not h["pre_compaction_rescue"], -h["score"], -h["fill_pct"]))
    return highlights[:4]


def summarize_local_node(local_overview: dict[str, Any], *, local_port: int = 8192) -> dict[str, Any]:
    """Convert the local workstation overview into the uniform peer node telemetry schema."""
    summary = local_overview.get("summary") if isinstance(local_overview.get("summary"), dict) else {}
    pol = local_overview.get("policy") if isinstance(local_overview.get("policy"), dict) else {}
    mon = local_overview.get("monitor_metrics") if isinstance(local_overview.get("monitor_metrics"), dict) else {}
    sessions = local_overview.get("sessions") if isinstance(local_overview.get("sessions"), list) else []
    hostname = socket.gethostname() or "localhost"
    local_url = f"http://127.0.0.1:{int(local_overview.get('port') or local_port)}"
    return {
        "peer_url": local_url,
        "host": f"{hostname} (local)",
        "is_local": True,
        "online": True,
        "version": str(local_overview.get("version") or ""),
        "mode": str(pol.get("mode") or "copilot"),
        "sessions": int(summary.get("total_sessions") or 0),
        "active": int(summary.get("active_sessions") or 0),
        "forge_ready": int(summary.get("forge_ready") or 0),
        "evolve_ready": int(summary.get("evolve_ready") or 0),
        "rescues": int(summary.get("pre_compaction_rescues") or 0),
        "runtimes": {
            "agy": int(summary.get("agy_sessions") or 0),
            "hermes": int(summary.get("hermes_sessions") or 0),
            "muse": int(summary.get("muse_sessions") or 0),
        },
        "fleet_health_score": int(summary["fleet_health_score"]) if summary.get("fleet_health_score") is not None else 100,
        "scan_ms": round(float(mon.get("last_scan_ms") or 0.0), 2),
        "latency_ms": 0.0,
        "top_actionable": _extract_actionable(sessions, f"{hostname} (local)", local_url),
        "error": "",
    }


def probe_peer(raw_url: str, *, timeout: float = PEER_TIMEOUT_SEC, use_cache: bool = False) -> dict[str, Any]:
    """Validate, DNS-verify, and fetch compact overview telemetry from one sovereign peer."""
    try:
        base = normalize_peer_url(raw_url)
    except ValueError as exc:
        return {
            "peer_url": str(raw_url or "").strip(),
            "host": "invalid",
            "is_local": False,
            "online": False,
            "version": "",
            "mode": "",
            "sessions": 0,
            "active": 0,
            "forge_ready": 0,
            "evolve_ready": 0,
            "rescues": 0,
            "runtimes": {"agy": 0, "hermes": 0, "muse": 0},
            "fleet_health_score": 0,
            "scan_ms": 0.0,
            "latency_ms": 0.0,
            "top_actionable": [],
            "error": str(exc),
        }

    if not base:
        return {
            "peer_url": "",
            "host": "",
            "is_local": False,
            "online": False,
            "version": "",
            "mode": "",
            "sessions": 0,
            "active": 0,
            "forge_ready": 0,
            "evolve_ready": 0,
            "rescues": 0,
            "runtimes": {"agy": 0, "hermes": 0, "muse": 0},
            "fleet_health_score": 0,
            "scan_ms": 0.0,
            "latency_ms": 0.0,
            "top_actionable": [],
            "error": "peer_url_empty",
        }

    now_ts = time.time()
    if use_cache:
        with _LOCK:
            hit = _PEER_CACHE.get(base)
            if hit and (now_ts - hit[0]) < PEER_CACHE_TTL_SEC:
                return copy.deepcopy(hit[1])

    parsed = urllib.parse.urlparse(base)
    host_label = parsed.netloc
    ok_dns, pinned_ip, err_dns = notify.resolve_sovereign_ip(parsed.hostname or "")
    if not ok_dns:
        res = {
            "peer_url": base,
            "host": host_label,
            "is_local": False,
            "online": False,
            "version": "",
            "mode": "",
            "sessions": 0,
            "active": 0,
            "forge_ready": 0,
            "evolve_ready": 0,
            "rescues": 0,
            "runtimes": {"agy": 0, "hermes": 0, "muse": 0},
            "fleet_health_score": 0,
            "scan_ms": 0.0,
            "latency_ms": 0.0,
            "top_actionable": [],
            "error": err_dns,
        }
        if use_cache:
            with _LOCK:
                if len(_PEER_CACHE) > 32:
                    _PEER_CACHE.clear()
                _PEER_CACHE[base] = (now_ts, copy.deepcopy(res))
        return res

    opener = notify.build_pinned_opener(pinned_ip)
    req = urllib.request.Request(
        f"{base}/api/overview",
        headers={"Accept": "application/json", "User-Agent": "ZothAutoBot-PeerFleet/3.3.0"},
        method="GET",
    )
    t0 = time.perf_counter()
    try:
        with opener.open(req, timeout=max(0.5, min(8.0, float(timeout)))) as resp:
            raw = resp.read(MAX_PEER_RESPONSE_BYTES + 1)
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        if len(raw) > MAX_PEER_RESPONSE_BYTES:
            raise ValueError("Peer response exceeded 1 MiB safety cap")
        ov = json.loads(raw.decode("utf-8", errors="replace"))
        if not isinstance(ov, dict) or ov.get("service") != "zoth-autobot":
            raise ValueError("Remote endpoint is not a Zoth AutoBot daemon")
        summary = ov.get("summary") if isinstance(ov.get("summary"), dict) else {}
        pol = ov.get("policy") if isinstance(ov.get("policy"), dict) else {}
        mon = ov.get("monitor_metrics") if isinstance(ov.get("monitor_metrics"), dict) else {}
        sessions = ov.get("sessions") if isinstance(ov.get("sessions"), list) else []
        res = {
            "peer_url": base,
            "host": host_label,
            "is_local": False,
            "online": True,
            "version": str(ov.get("version") or ""),
            "mode": str(pol.get("mode") or ""),
            "sessions": int(summary.get("total_sessions") or 0),
            "active": int(summary.get("active_sessions") or 0),
            "forge_ready": int(summary.get("forge_ready") or 0),
            "evolve_ready": int(summary.get("evolve_ready") or 0),
            "rescues": int(summary.get("pre_compaction_rescues") or 0),
            "runtimes": {
                "agy": int(summary.get("agy_sessions") or 0),
                "hermes": int(summary.get("hermes_sessions") or 0),
                "muse": int(summary.get("muse_sessions") or 0),
            },
            "fleet_health_score": int(summary["fleet_health_score"]) if summary.get("fleet_health_score") is not None else 100,
            "scan_ms": round(float(mon.get("last_scan_ms") or 0.0), 2),
            "latency_ms": lat_ms,
            "top_actionable": _extract_actionable(sessions, host_label, base),
            "error": "",
        }
    except Exception as exc:
        lat_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        res = {
            "peer_url": base,
            "host": host_label,
            "is_local": False,
            "online": False,
            "version": "",
            "mode": "",
            "sessions": 0,
            "active": 0,
            "forge_ready": 0,
            "evolve_ready": 0,
            "rescues": 0,
            "runtimes": {"agy": 0, "hermes": 0, "muse": 0},
            "fleet_health_score": 0,
            "scan_ms": 0.0,
            "latency_ms": lat_ms,
            "top_actionable": [],
            "error": f"{type(exc).__name__}: {exc}"[:180],
        }

    if use_cache:
        with _LOCK:
            if len(_PEER_CACHE) > 32:
                _PEER_CACHE.clear()
            _PEER_CACHE[base] = (now_ts, copy.deepcopy(res))
    return res


def aggregate_peer_fleet(
    local_overview: dict[str, Any],
    peer_urls: list[str],
    *,
    force_refresh: bool = False,
    timeout: float = PEER_TIMEOUT_SEC,
) -> dict[str, Any]:
    """Concurrently aggregate local node + configured Tailscale/LAN Zoth AutoBot peers."""
    local_node = summarize_local_node(local_overview)
    clean_urls = [u for u in (peer_urls or []) if isinstance(u, str) and u.strip()][:MAX_PEER_URLS]
    remote_nodes: list[dict[str, Any]] = []

    if clean_urls:
        workers = min(4, len(clean_urls))
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futs = [pool.submit(probe_peer, u, timeout=timeout, use_cache=not force_refresh) for u in clean_urls]
            for fut in futs:
                remote_nodes.append(fut.result())

    remote_online = sum(1 for n in remote_nodes if n.get("online"))
    with _LOCK:
        _LAST_COUNTS["configured"] = len(clean_urls)
        _LAST_COUNTS["online"] = remote_online

    nodes = [local_node, *remote_nodes]
    online_nodes = [n for n in nodes if n.get("online")]
    rt_totals = {
        "agy": sum(int((n.get("runtimes") or {}).get("agy") or 0) for n in online_nodes),
        "hermes": sum(int((n.get("runtimes") or {}).get("hermes") or 0) for n in online_nodes),
        "muse": sum(int((n.get("runtimes") or {}).get("muse") or 0) for n in online_nodes),
    }
    highlights: list[dict[str, Any]] = []
    for n in online_nodes:
        highlights.extend(n.get("top_actionable") or [])
    highlights.sort(key=lambda h: (not h.get("pre_compaction_rescue"), -float(h.get("score") or 0.0), -float(h.get("fill_pct") or 0.0)))

    return {
        "ok": True,
        "version": str(local_overview.get("version") or "3.2.0"),
        "total_nodes": len(nodes),
        "online_nodes": len(online_nodes),
        "remote_peers": len(clean_urls),
        "remote_online": remote_online,
        "fleet_sessions": sum(int(n.get("sessions") or 0) for n in online_nodes),
        "fleet_active": sum(int(n.get("active") or 0) for n in online_nodes),
        "fleet_forge_ready": sum(int(n.get("forge_ready") or 0) for n in online_nodes),
        "fleet_evolve_ready": sum(int(n.get("evolve_ready") or 0) for n in online_nodes),
        "fleet_rescues": sum(int(n.get("rescues") or 0) for n in online_nodes),
        "runtime_totals": rt_totals,
        "peer_urls": clean_urls,
        "nodes": nodes,
        "actionable_highlights": highlights[:8],
        "timestamp": round(time.time(), 2),
    }
