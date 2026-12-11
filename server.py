#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot — Context-Window-Aware Autonomous Bot Governor Server (Port 8192).

Zero-dependency Python 3 stdlib ThreadingHTTPServer with:
  - Background AGY & Hermes context-window watcher thread
  - 5-Axis Equilibrium Governor + Schmitt-Trigger hysteresis + Adaptive Calibration
  - Live SSE event stream (/api/events)
  - Direct two-way sync to Zoth Bot OS (:8190/api/bots)
  - Sovereign Control Surface served from public/
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import queue
import socket
import sys
import threading
import time
import urllib.parse
from collections import Counter
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "2.0.0"
DEFAULT_PORT = 8192

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import bridge
import context_monitor
import governor
import lifecycle
import synthesizer

PUBLIC_DIR = BASE_DIR / "public"


class QuietThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        _, exc, _ = sys.exc_info()
        if isinstance(exc, (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, socket.timeout)):
            return
        super().handle_error(request, client_address)


class AutoBotEngine:
    """Thread-safe coordinator holding live evaluated sessions, SSE subscribers & background watcher."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._last_scan_ts: float = 0.0
        self._scan_count: int = 0
        self._verdicts: list[dict[str, Any]] = []
        self._verdicts_by_id: dict[str, dict[str, Any]] = {}
        self._subscribers: list[queue.Queue[str]] = []
        self._stop_event = threading.Event()
        self._watcher_thread: threading.Thread | None = None

    def start_watcher(self, interval_sec: float = 6.0) -> None:
        if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
            return
        if self._watcher_thread and self._watcher_thread.is_alive():
            return

        def _loop() -> None:
            while not self._stop_event.is_set():
                try:
                    self.scan_and_evaluate(allow_autonomous=True)
                except Exception:
                    pass
                self._stop_event.wait(interval_sec)

        self._watcher_thread = threading.Thread(target=_loop, name="zoth-autobot-watcher", daemon=True)
        self._watcher_thread.start()

    def stop_watcher(self) -> None:
        self._stop_event.set()

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _broadcast(self, event_name: str, payload: dict[str, Any]) -> None:
        msg = f"event: {event_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
        with self._lock:
            dead: list[queue.Queue[str]] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(msg)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)

    def scan_and_evaluate(self, *, allow_autonomous: bool = False, agy_limit: int = 12, hermes_limit: int = 5) -> list[dict[str, Any]]:
        """Scan live agent sessions, compute cross-session recurrence, apply hysteresis & optionally auto-forge."""
        state = bridge.load_state()
        policy = governor.GovernorPolicy.from_dict(state.get("policy"))
        unified = bridge.get_unified_bots()
        existing_bots = unified["bots"]

        if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
            snapshots = [
                context_monitor.build_synthetic_snapshot(spec["payload"])
                for spec in governor.CALIBRATION_SCENARIOS.values()
            ]
        else:
            snapshots = context_monitor.scan_all_live_sessions(agy_limit=agy_limit, hermes_limit=hermes_limit)

        # Compute real cross-session recurrence across top-level sessions (exclude subagent double-counting)
        recurrence = Counter(
            synthesizer.slugify(s.dominant_entity)
            for s in snapshots
            if s.dominant_entity and s.dominant_share >= 0.45 and not s.is_subagent
        )

        now_ts = time.time()
        session_mem = dict(state.get("session_memory") or {})
        snoozed = dict(state.get("snoozed_entities") or {})
        recent_spawns = list(state.get("recent_spawn_timestamps") or [])
        forged_sessions = dict(state.get("forged_sessions") or {})

        verdicts: list[dict[str, Any]] = []
        autonomous_events: list[dict[str, Any]] = []

        for snap in snapshots:
            dom_slug = synthesizer.slugify(snap.dominant_entity) if snap.dominant_entity else ""
            rec_count = max(1, recurrence.get(dom_slug, 1)) if dom_slug else 1
            verdict = governor.evaluate_session(
                snap,
                existing_bots=existing_bots,
                policy=policy,
                session_memory=session_mem.get(snap.session_id),
                recurrence_count=rec_count,
                snoozed_entities=snoozed,
                recent_spawn_timestamps=recent_spawns,
                now=now_ts,
            )

            # Update hysteresis dwell memory
            session_mem[snap.session_id] = {
                "decision": verdict["decision"],
                "dwell_ticks": verdict["dwell_ticks"],
                "dominant_entity": dom_slug,
                "composite_score": verdict["composite_score"],
                "updated_at": round(now_ts, 1),
            }

            already_forged = snap.session_id in forged_sessions
            verdict["already_forged"] = already_forged

            # Autonomous mode execution (never double-forges the same session)
            if allow_autonomous and policy.mode == "autonomous" and not already_forged and verdict.get("blueprint"):
                if verdict["decision"] == "FORGE_BOT":
                    res = bridge.forge_or_evolve_bot(
                        verdict["blueprint"],
                        action="FORGE_BOT",
                        session_id=snap.session_id,
                        sync_to_bot_os=policy.sync_to_bot_os,
                    )
                    forged_sessions[snap.session_id] = {"bot_id": res["bot"]["id"], "at": res["ledger_event"]["created_at"]}
                    recent_spawns.append(now_ts)
                    existing_bots.append(res["bot"])
                    verdict["already_forged"] = True
                    autonomous_events.append(res["ledger_event"])
                elif verdict["decision"] == "EVOLVE_BOT" and verdict.get("pre_compaction_rescue") and verdict.get("evolution_delta"):
                    res = bridge.forge_or_evolve_bot(
                        verdict["blueprint"],
                        action="EVOLVE_BOT",
                        session_id=snap.session_id,
                        evolution_delta=verdict["evolution_delta"],
                        sync_to_bot_os=policy.sync_to_bot_os,
                    )
                    forged_sessions[snap.session_id] = {"bot_id": res["bot"]["id"], "at": res["ledger_event"]["created_at"]}
                    verdict["already_forged"] = True
                    autonomous_events.append(res["ledger_event"])

            verdicts.append(verdict)

        # Keep session_memory compact (latest 80 sessions)
        if len(session_mem) > 80:
            ranked_keys = sorted(session_mem.keys(), key=lambda k: float(session_mem[k].get("updated_at", 0)), reverse=True)
            session_mem = {k: session_mem[k] for k in ranked_keys[:80]}

        state["session_memory"] = session_mem
        state["forged_sessions"] = forged_sessions
        bridge.save_state(state)

        with self._lock:
            self._verdicts = verdicts
            self._verdicts_by_id = {v["session_id"]: v for v in verdicts}
            self._last_scan_ts = now_ts
            self._scan_count += 1

        self._broadcast("scan", {
            "scan_count": self._scan_count,
            "session_count": len(verdicts),
            "counts": dict(Counter(v["decision"] for v in verdicts)),
            "autonomous_events": autonomous_events,
            "timestamp": round(now_ts, 2),
        })
        return verdicts

    def get_sessions(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            stale = (time.time() - self._last_scan_ts) > 8.0 or not self._verdicts
        if force_refresh or stale:
            return self.scan_and_evaluate(allow_autonomous=False)
        with self._lock:
            return list(self._verdicts)

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        self.get_sessions(force_refresh=False)
        with self._lock:
            return self._verdicts_by_id.get(session_id)

    def build_overview(self, *, force_refresh: bool = False) -> dict[str, Any]:
        verdicts = self.get_sessions(force_refresh=force_refresh)
        state = bridge.load_state()
        bots_info = bridge.get_unified_bots()
        counts = dict(Counter(v["decision"] for v in verdicts))
        active_count = sum(1 for v in verdicts if v.get("is_active"))
        subagent_count = sum(1 for v in verdicts if v.get("is_subagent"))
        rescue_count = sum(1 for v in verdicts if v.get("pre_compaction_rescue"))
        hygiene = lifecycle.audit_fleet_hygiene(bots_info["bots"])
        return {
            "ok": True,
            "service": "zoth-autobot",
            "version": VERSION,
            "port": int(os.environ.get("ZOTH_AUTOBOT_PORT", str(DEFAULT_PORT))),
            "scan_count": self._scan_count,
            "last_scan_ts": round(self._last_scan_ts, 2),
            "monitor_metrics": context_monitor.get_monitor_metrics(),
            "fleet_hygiene": hygiene,
            "summary": {
                "total_sessions": len(verdicts),
                "active_sessions": active_count,
                "subagent_sessions": subagent_count,
                "pre_compaction_rescues": rescue_count,
                "forge_ready": counts.get("FORGE_BOT", 0),
                "evolve_ready": counts.get("EVOLVE_BOT", 0),
                "incubating": counts.get("INCUBATING", 0),
                "route_existing": counts.get("ROUTE_EXISTING", 0),
                "hold_observe": counts.get("HOLD_OBSERVE", 0),
                "unified_bots": bots_info["count"],
                "fleet_health_score": hygiene["health_score"],
                "bot_os_online": bots_info["bot_os_online"],
            },
            "policy": state["policy"],
            "calibration": state["calibration"],
            "snoozed_entities": state["snoozed_entities"],
            "archetypes": [
                {"id": a.id, "label": a.label, "engine": a.default_engine, "model": a.default_model, "accent": a.accent_color, "mission": a.mission}
                for a in synthesizer.ARCHETYPES.values()
            ],
            "sessions": verdicts,
            "bots": bots_info["bots"],
            "ledger": bridge.read_ledger(limit=25),
            "timestamp": round(time.time(), 2),
        }


ENGINE = AutoBotEngine()


class AutoBotHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:
        if os.environ.get("ZOTH_AUTOBOT_QUIET") == "1":
            return
        ts = time.strftime("%H:%M:%S")
        sys.stderr.write(f"[{ts}] {self.address_string()} {fmt % args}\n")

    def _send_headers(self, status: int, content_type: str, length: int | None = None, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Cache-Control", "no-store")
        origin = self.headers.get("Origin", "")
        if origin and (
            origin.startswith("http://127.0.0.1:")
            or origin.startswith("http://localhost:")
            or ".ts.net" in origin
        ):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")
        if length is not None:
            self.send_header("Content-Length", str(length))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()

    def _send_json(self, payload: dict[str, Any], status: int = HTTPStatus.OK) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_headers(int(status), "application/json; charset=utf-8", len(raw))
        self.wfile.write(raw)

    def _read_json_body(self) -> dict[str, Any]:
        raw_len = self.headers.get("Content-Length")
        if not raw_len:
            return {}
        try:
            length = int(raw_len)
        except ValueError:
            return {}
        if length <= 0 or length > 2_000_000:
            return {}
        raw = self.rfile.read(length)
        try:
            obj = json.loads(raw.decode("utf-8", errors="replace"))
            return obj if isinstance(obj, dict) else {}
        except Exception:
            return {}

    def _serve_static(self, rel_path: str) -> None:
        clean = (rel_path or "/").lstrip("/") or "index.html"
        target = (PUBLIC_DIR / clean).resolve()
        try:
            target.relative_to(PUBLIC_DIR.resolve())
        except ValueError:
            self._send_json({"ok": False, "error": "forbidden"}, HTTPStatus.FORBIDDEN)
            return
        if not target.is_file():
            # SPA catch-all to index.html for non-API routes
            if not clean.startswith("api/"):
                target = PUBLIC_DIR / "index.html"
            if not target.is_file():
                self._send_json({"ok": False, "error": "not_found"}, HTTPStatus.NOT_FOUND)
                return
        ctype, _ = mimetypes.guess_type(str(target))
        content_type = ctype or "application/octet-stream"
        if content_type.startswith("text/") or content_type in {"application/javascript", "application/json", "image/svg+xml"}:
            content_type += "; charset=utf-8"
        data = target.read_bytes()
        self._send_headers(int(HTTPStatus.OK), content_type, len(data))
        self.wfile.write(data)

    def _handle_sse(self) -> None:
        self._send_headers(
            int(HTTPStatus.OK),
            "text/event-stream; charset=utf-8",
            extra={"Connection": "keep-alive", "X-Accel-Buffering": "no"},
        )
        q = ENGINE.subscribe()
        try:
            hello = json.dumps({"ok": True, "service": "zoth-autobot", "version": VERSION, "ts": round(time.time(), 2)})
            self.wfile.write(f"event: ready\ndata: {hello}\n\n".encode("utf-8"))
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15.0)
                    self.wfile.write(msg.encode("utf-8"))
                    self.wfile.flush()
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, TimeoutError, OSError):
            pass
        finally:
            ENGINE.unsubscribe(q)

    def do_OPTIONS(self) -> None:
        self._send_headers(int(HTTPStatus.NO_CONTENT), "text/plain", 0)

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/") or "/"
        qs = urllib.parse.parse_qs(parsed.query)

        if path == "/health":
            state = bridge.load_state()
            self._send_json({
                "ok": True,
                "status": "ok",
                "service": "zoth-autobot",
                "version": VERSION,
                "mode": state["policy"]["mode"],
                "spawn_threshold": state["policy"]["spawn_threshold"],
                "scan_count": ENGINE._scan_count,
                "timestamp": round(time.time(), 2),
            })
            return

        if path == "/api/overview":
            refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
            self._send_json(ENGINE.build_overview(force_refresh=refresh))
            return

        if path == "/api/sessions":
            refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
            sessions = ENGINE.get_sessions(force_refresh=refresh)
            self._send_json({"ok": True, "count": len(sessions), "sessions": sessions})
            return

        if path.startswith("/api/sessions/"):
            sid = urllib.parse.unquote(path[len("/api/sessions/"):])
            found = ENGINE.get_session(sid)
            if not found:
                self._send_json({"ok": False, "error": "session_not_found", "session_id": sid}, HTTPStatus.NOT_FOUND)
                return
            self._send_json({"ok": True, "session": found})
            return

        if path == "/api/bots":
            self._send_json(bridge.get_unified_bots())
            return

        if path == "/api/fleet/audit":
            bots = bridge.get_unified_bots()["bots"]
            self._send_json(lifecycle.audit_fleet_hygiene(bots))
            return

        if path.startswith("/api/export/blueprint/"):
            sid = urllib.parse.unquote(path[len("/api/export/blueprint/"):])
            fmt = qs.get("format", ["md"])[0].lower()
            found = ENGINE.get_session(sid)
            bp = found.get("blueprint") if found else None
            if not bp:
                self._send_json({"ok": False, "error": "blueprint_not_found", "session_id": sid}, HTTPStatus.NOT_FOUND)
                return
            if fmt == "json":
                self._send_json({"ok": True, "session_id": sid, "blueprint": bp})
                return
            md_lines = [
                f"# {bp['name']} (`{bp['memory_tag']}`)",
                "",
                f"- **Archetype:** {bp['role_title']} ({round((bp.get('archetype_confidence') or 0.7) * 100)}%)",
                f"- **Default Engine / Model:** `{bp['default_engine']}` / `{bp['default_model']}`",
                f"- **Workspace:** `{bp.get('project_path') or 'n/a'}`",
                f"- **Domain:** `{bp.get('domain') or 'n/a'}`",
                "",
                "## System Prompt",
                "```text",
                bp.get("system_prompt", ""),
                "```",
                "",
                "## Distilled Pinned Memories",
                *[f"- {m}" for m in (bp.get("pinned_memories") or [])],
                "",
                "## Verified Command Gates",
                *[f"- `{c}`" for c in (bp.get("verified_commands") or [])],
            ]
            raw = ("\n".join(md_lines) + "\n").encode("utf-8")
            self._send_headers(int(HTTPStatus.OK), "text/markdown; charset=utf-8", len(raw))
            self.wfile.write(raw)
            return

        if path == "/api/policy":
            state = bridge.load_state()
            self._send_json({"ok": True, "policy": state["policy"], "calibration": state["calibration"], "snoozed_entities": state["snoozed_entities"]})
            return

        if path == "/api/ledger":
            raw_lim = qs.get("limit", ["40"])[0]
            try:
                lim = max(1, min(200, int(raw_lim)))
            except ValueError:
                lim = 40
            entries = bridge.read_ledger(limit=lim)
            self._send_json({"ok": True, "count": len(entries), "entries": entries})
            return

        if path == "/api/calibration":
            state = bridge.load_state()
            pol = governor.GovernorPolicy.from_dict(state.get("policy"))
            self._send_json(governor.run_calibration_suite(policy=pol))
            return

        if path == "/api/events":
            self._handle_sse()
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path.rstrip("/")
        body = self._read_json_body()

        if path == "/api/policy":
            state = bridge.load_state()
            merged = {**state.get("policy", {}), **body}
            new_pol = governor.GovernorPolicy.from_dict(merged)
            state["policy"] = new_pol.to_dict()
            bridge.save_state(state)
            bridge.append_ledger({"event": "POLICY_UPDATED", "policy": state["policy"]})
            # Re-evaluate immediately under the updated policy
            ENGINE.scan_and_evaluate(allow_autonomous=False)
            self._send_json({"ok": True, "policy": state["policy"]})
            return

        if path == "/api/evaluate":
            state = bridge.load_state()
            pol = governor.GovernorPolicy.from_dict(body.get("policy") or state.get("policy"))
            snap = context_monitor.build_synthetic_snapshot(body)
            use_live_bots = bool(body.get("use_live_bots", True))
            existing_bots = list(body.get("existing_bots") or [])
            if use_live_bots and not existing_bots:
                existing_bots = bridge.get_unified_bots()["bots"]
            dwell = int(body.get("dwell_ticks") or pol.min_dwell_ticks)
            verdict = governor.evaluate_session(
                snap,
                existing_bots=existing_bots,
                policy=pol,
                session_memory={"decision": "INCUBATING", "dwell_ticks": dwell, "dominant_entity": synthesizer.slugify(snap.dominant_entity)} if snap.dominant_entity else {},
                recurrence_count=max(1, int(body.get("recurrence_count") or 1)),
            )
            self._send_json({"ok": True, "verdict": verdict})
            return

        if path == "/api/forge":
            session_id = str(body.get("session_id") or "").strip()
            blueprint = body.get("blueprint") if isinstance(body.get("blueprint"), dict) else None
            action = str(body.get("action") or "").strip().upper()
            evolution_delta = body.get("evolution_delta") if isinstance(body.get("evolution_delta"), list) else None
            verdict = ENGINE.get_session(session_id) if session_id else None

            if not blueprint and verdict and isinstance(verdict.get("blueprint"), dict):
                blueprint = verdict["blueprint"]
            if not action:
                action = "EVOLVE_BOT" if (verdict and verdict.get("decision") == "EVOLVE_BOT") else "FORGE_BOT"
            if evolution_delta is None and verdict:
                evolution_delta = verdict.get("evolution_delta") or []

            if not blueprint:
                self._send_json({"ok": False, "error": "missing_blueprint", "message": "Provide a valid session_id with a detected project or an explicit blueprint object"}, HTTPStatus.BAD_REQUEST)
                return

            state = bridge.load_state()
            pol = governor.GovernorPolicy.from_dict(state.get("policy"))
            # If user manually forced a HOLD_OBSERVE session, record under-bot calibration signal too!
            if verdict and verdict.get("decision") in {"HOLD_OBSERVE", "INCUBATING"} and bool(body.get("calibrate_underbot", False)):
                bridge.record_operator_feedback(
                    "force_underbot",
                    entity=verdict["focus"].get("dominant_entity") or "",
                    session_id=session_id,
                    note="Operator manually forged session before threshold",
                )

            try:
                res = bridge.forge_or_evolve_bot(
                    blueprint,
                    action=action,
                    session_id=session_id,
                    evolution_delta=evolution_delta,
                    sync_to_bot_os=bool(body.get("sync_to_bot_os", pol.sync_to_bot_os)),
                )
            except ValueError as exc:
                self._send_json({"ok": False, "error": "invalid_blueprint", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            ENGINE.scan_and_evaluate(allow_autonomous=False)
            self._send_json(res, HTTPStatus.CREATED if action == "FORGE_BOT" else HTTPStatus.OK)
            return

        if path == "/api/feedback":
            fb_type = str(body.get("feedback_type") or "").strip()
            try:
                res = bridge.record_operator_feedback(
                    fb_type,
                    entity=str(body.get("entity") or ""),
                    session_id=str(body.get("session_id") or ""),
                    snooze_minutes=int(body.get("snooze_minutes") or 120),
                    note=str(body.get("note") or ""),
                )
            except ValueError as exc:
                self._send_json({"ok": False, "error": "bad_feedback", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
                return
            ENGINE.scan_and_evaluate(allow_autonomous=False)
            self._send_json(res)
            return

        if path == "/api/fleet/merge":
            keep_id = str(body.get("keep_id") or "").strip()
            absorb_id = str(body.get("absorb_id") or "").strip()
            try:
                res = bridge.consolidate_duplicate_bots(keep_id, absorb_id)
                ENGINE.scan_and_evaluate(allow_autonomous=False)
                self._send_json(res)
            except ValueError as exc:
                self._send_json({"ok": False, "error": "invalid_merge", "message": str(exc)}, HTTPStatus.BAD_REQUEST)
            except KeyError as exc:
                self._send_json({"ok": False, "error": "bot_not_found", "message": str(exc)}, HTTPStatus.NOT_FOUND)
            return

        if path == "/api/scan":
            allow_auto = bool(body.get("allow_autonomous", False))
            verdicts = ENGINE.scan_and_evaluate(allow_autonomous=allow_auto)
            self._send_json({"ok": True, "count": len(verdicts), "sessions": verdicts})
            return

        self._send_json({"ok": False, "error": "not_found", "path": path}, HTTPStatus.NOT_FOUND)


def create_server(host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> QuietThreadingHTTPServer:
    return QuietThreadingHTTPServer((host, port), AutoBotHandler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Zoth AutoBot — Context-Window Autonomous Bot Governor Server")
    parser.add_argument("--host", default=os.environ.get("ZOTH_AUTOBOT_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("ZOTH_AUTOBOT_PORT", str(DEFAULT_PORT))))
    parser.add_argument("--interval", type=float, default=6.0, help="Background context scan interval seconds")
    args = parser.parse_args()

    os.environ["ZOTH_AUTOBOT_PORT"] = str(args.port)
    httpd = create_server(args.host, args.port)
    ENGINE.start_watcher(interval_sec=args.interval)
    sys.stderr.write(f"Zoth AutoBot v{VERSION} listening on http://{args.host}:{args.port}\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        ENGINE.stop_watcher()
        httpd.server_close()


if __name__ == "__main__":
    main()
