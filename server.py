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
from collections import Counter, deque
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

VERSION = "2.3.0"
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
        self._timeline_history: deque[dict[str, Any]] = deque(maxlen=120)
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

    def scan_and_evaluate(
        self,
        *,
        allow_autonomous: bool = False,
        agy_limit: int = 12,
        hermes_limit: int = 5,
        muse_limit: int = 5,
        force_bot_sync: bool = False,
    ) -> list[dict[str, Any]]:
        """Scan live AGY, Hermes & Meta Muse Code sessions, detect cross-agent handoffs, apply hysteresis & optionally auto-forge."""
        state = bridge.load_state()
        policy = governor.GovernorPolicy.from_dict(state.get("policy"))
        unified = bridge.get_unified_bots(force_refresh=force_bot_sync)
        existing_bots = unified["bots"]

        if os.environ.get("ZOTH_AUTOBOT_TEST_MODE") == "1":
            snapshots = [
                context_monitor.build_synthetic_snapshot(spec["payload"])
                for spec in governor.CALIBRATION_SCENARIOS.values()
            ]
        else:
            snapshots = context_monitor.scan_all_live_sessions(
                agy_limit=agy_limit,
                hermes_limit=hermes_limit,
                muse_limit=muse_limit,
            )

        # Compute real cross-session recurrence & cross-agent handoff runtime sets across top-level sessions
        recurrence = Counter(
            synthesizer.slugify(s.dominant_entity)
            for s in snapshots
            if s.dominant_entity and s.dominant_share >= 0.45 and not s.is_subagent
        )
        entity_runtimes: dict[str, set[str]] = {}
        for s in snapshots:
            if s.dominant_entity and s.dominant_share >= 0.45 and not s.is_subagent:
                slug = synthesizer.slugify(s.dominant_entity)
                if s.runtime and s.runtime != "synthetic":
                    entity_runtimes.setdefault(slug, set()).add(s.runtime)

        now_ts = time.time()
        orig_session_mem = dict(state.get("session_memory") or {})
        session_mem = dict(orig_session_mem)
        snoozed = dict(state.get("snoozed_entities") or {})
        recent_spawns = list(state.get("recent_spawn_timestamps") or [])
        forged_sessions = dict(state.get("forged_sessions") or {})
        state_dirty = False

        verdicts: list[dict[str, Any]] = []
        autonomous_events: list[dict[str, Any]] = []

        for snap in snapshots:
            dom_slug = synthesizer.slugify(snap.dominant_entity) if snap.dominant_entity else ""
            rec_count = max(1, recurrence.get(dom_slug, 1)) if dom_slug else 1
            cross_rts = sorted(entity_runtimes.get(dom_slug, set())) if dom_slug else None
            verdict = governor.evaluate_session(
                snap,
                existing_bots=existing_bots,
                policy=policy,
                session_memory=session_mem.get(snap.session_id),
                recurrence_count=rec_count,
                cross_agent_runtimes=cross_rts,
                snoozed_entities=snoozed,
                recent_spawn_timestamps=recent_spawns,
                now=now_ts,
            )

            # Update hysteresis dwell memory (track meaningful transitions to avoid disk churn)
            prev_rec = orig_session_mem.get(snap.session_id) or {}
            next_rec = {
                "decision": verdict["decision"],
                "dwell_ticks": verdict["dwell_ticks"],
                "dominant_entity": dom_slug,
                "composite_score": verdict["composite_score"],
                "updated_at": round(now_ts, 1),
            }
            if (
                prev_rec.get("decision") != next_rec["decision"]
                or prev_rec.get("dwell_ticks") != next_rec["dwell_ticks"]
                or prev_rec.get("dominant_entity") != next_rec["dominant_entity"]
                or abs(float(prev_rec.get("composite_score") or 0.0) - float(next_rec["composite_score"])) >= 0.01
            ):
                state_dirty = True
            session_mem[snap.session_id] = next_rec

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
                    state_dirty = True
                elif verdict["decision"] == "EVOLVE_BOT" and (verdict.get("pre_compaction_rescue") or (verdict.get("handoff") or {}).get("cross_agent")) and verdict.get("evolution_delta"):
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
                    state_dirty = True

            verdicts.append(verdict)

        # Keep session_memory compact (latest 80 sessions)
        if len(session_mem) > 80:
            ranked_keys = sorted(session_mem.keys(), key=lambda k: float(session_mem[k].get("updated_at", 0)), reverse=True)
            session_mem = {k: session_mem[k] for k in ranked_keys[:80]}
            state_dirty = True

        if state_dirty:
            state["session_memory"] = session_mem
            state["forged_sessions"] = forged_sessions
            bridge.save_state(state)

        with self._lock:
            self._verdicts = verdicts
            self._verdicts_by_id = {v["session_id"]: v for v in verdicts}
            self._last_scan_ts = now_ts
            self._scan_count += 1
            self._record_timeline_sample_locked(verdicts, now_ts, policy.pre_compaction_fill)

        self._broadcast("scan", {
            "scan_count": self._scan_count,
            "session_count": len(verdicts),
            "counts": dict(Counter(v["decision"] for v in verdicts)),
            "runtime_counts": dict(Counter(v["runtime"] for v in verdicts)),
            "autonomous_events": autonomous_events,
            "timestamp": round(now_ts, 2),
        })
        return verdicts

    def _record_timeline_sample_locked(
        self,
        verdicts: list[dict[str, Any]],
        now_ts: float,
        pre_compaction_fill: float,
    ) -> None:
        """Append a lightweight rolling burn-rate & fill sample (zero disk I/O)."""
        primaries = [v for v in verdicts if not v.get("is_subagent")]
        iso = datetime.fromtimestamp(now_ts, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        rescue_pct = round(pre_compaction_fill * 100.0, 1)

        def _agg(group: list[dict[str, Any]]) -> dict[str, Any]:
            if not group:
                return {
                    "count": 0,
                    "active_count": 0,
                    "avg_fill_pct": 0.0,
                    "max_fill_pct": 0.0,
                    "burn_tok_per_min": 0.0,
                    "min_eta_min": None,
                    "rescue_count": 0,
                }
            fills = [float((v.get("context_window") or {}).get("fill_pct") or 0.0) for v in group]
            vels = [float((v.get("context_window") or {}).get("velocity_per_min") or 0.0) for v in group]
            active_vels = [
                float((v.get("context_window") or {}).get("velocity_per_min") or 0.0)
                for v in group
                if v.get("is_active")
            ]
            etas: list[float] = []
            for v in group:
                eta_val = (v.get("context_window") or {}).get("est_minutes_to_compaction")
                if eta_val is not None:
                    etas.append(float(eta_val))
            rescues = sum(
                1
                for v in group
                if v.get("pre_compaction_rescue")
                or float((v.get("context_window") or {}).get("fill_pct") or 0.0) >= rescue_pct
            )
            return {
                "count": len(group),
                "active_count": sum(1 for v in group if v.get("is_active")),
                "avg_fill_pct": round(sum(fills) / len(fills), 1),
                "max_fill_pct": round(max(fills), 1),
                "burn_tok_per_min": round(sum(active_vels) if active_vels else max(vels), 1),
                "min_eta_min": round(min(etas), 1) if etas else None,
                "rescue_count": rescues,
            }

        sample = {
            "ts": round(now_ts, 2),
            "iso": iso,
            "scan_count": self._scan_count,
            "overall": _agg(primaries),
            "by_runtime": {
                rt: _agg([v for v in primaries if v.get("runtime") == rt])
                for rt in ("agy", "hermes", "muse")
            },
        }
        self._timeline_history.append(sample)

    def build_timeline(
        self,
        *,
        force_refresh: bool = False,
        runtime: str = "all",
        limit: int = 24,
        include_subagents: bool = False,
    ) -> dict[str, Any]:
        """Build rolling Compaction Horizon Timeline & Burn-Rate Sparkline payload across AGY, Hermes, and Muse."""
        verdicts = self.get_sessions(force_refresh=force_refresh)
        state = bridge.load_state()
        pol = governor.GovernorPolicy.from_dict(state.get("policy"))
        rescue_pct = round(pol.pre_compaction_fill * 100.0, 1)
        handoffs = governor.compute_cross_agent_handoffs(verdicts)
        rt_filter = (runtime or "all").strip().lower()
        cap = max(1, min(100, int(limit or 24)))

        with self._lock:
            rolling = list(self._timeline_history)
            scan_count = self._scan_count
            last_scan_ts = self._last_scan_ts

        def _session_sparkline(v: dict[str, Any]) -> list[dict[str, Any]]:
            cw = v.get("context_window") or {}
            ceiling = max(1, int(cw.get("compaction_ceiling") or 200_000))
            series = cw.get("token_series") or []
            pts: list[dict[str, Any]] = []
            for idx, pt in enumerate(series[-24:]):
                tok = int(pt.get("tokens") or 0)
                pts.append({
                    "idx": idx,
                    "fill_pct": round(min(100.0, (tok / ceiling) * 100.0), 1),
                    "tokens": tok,
                    "ts": pt.get("ts"),
                    "compacted": bool(pt.get("compacted")),
                })
            if not pts:
                cur_fill = float(cw.get("fill_pct") or 0.0)
                cur_tok = int(cw.get("current_tokens") or 0)
                pts = [
                    {"idx": 0, "fill_pct": cur_fill, "tokens": cur_tok, "ts": last_scan_ts, "compacted": False},
                    {"idx": 1, "fill_pct": cur_fill, "tokens": cur_tok, "ts": last_scan_ts, "compacted": False},
                ]
            return pts

        def _urgency(fill_pct: float, eta_min: float | None, is_rescue: bool) -> str:
            if is_rescue or fill_pct >= rescue_pct or (eta_min is not None and eta_min <= 10.0):
                return "CRITICAL"
            if fill_pct >= 45.0 or (eta_min is not None and eta_min <= 30.0):
                return "WARNING"
            return "HEALTHY"

        runtime_labels = {
            "agy": "Antigravity (AGY)",
            "hermes": "Hermes",
            "muse": "Meta Muse Code",
        }
        primaries = [v for v in verdicts if not v.get("is_subagent")]
        runtime_cards: list[dict[str, Any]] = []
        for rt in ("agy", "hermes", "muse"):
            members = [v for v in primaries if v.get("runtime") == rt]
            if not members:
                runtime_cards.append({
                    "runtime": rt,
                    "label": runtime_labels[rt],
                    "status": "IDLE",
                    "session_count": 0,
                    "active_count": 0,
                    "rescue_count": 0,
                    "avg_fill_pct": 0.0,
                    "max_fill_pct": 0.0,
                    "peak_fill_pct": 0.0,
                    "burn_tok_per_min": 0.0,
                    "burn_pct_per_min": 0.0,
                    "soonest_eta_min": None,
                    "soonest_turns_left": None,
                    "top_session_id": None,
                    "top_session_title": None,
                    "top_entity": None,
                    "sparkline_points": [],
                    "rolling_fill_series": [
                        round(float(((s.get("by_runtime") or {}).get(rt) or {}).get("max_fill_pct") or 0.0), 1)
                        for s in rolling[-30:]
                    ],
                })
                continue

            # Pick highest-pressure / soonest-compacting session as the runtime's lead horizon
            def _lead_rank(v: dict[str, Any]) -> tuple[int, int, float, float]:
                cw_v = v.get("context_window") or {}
                eta_v = cw_v.get("est_minutes_to_compaction")
                return (
                    1 if v.get("pre_compaction_rescue") else 0,
                    1 if v.get("is_active") else 0,
                    -(float(eta_v) if eta_v is not None else 99999.0),
                    float(cw_v.get("fill_pct") or 0.0),
                )

            ranked = sorted(members, key=_lead_rank, reverse=True)
            lead = ranked[0]
            fills = [float((v.get("context_window") or {}).get("fill_pct") or 0.0) for v in members]
            peaks = [float((v.get("context_window") or {}).get("peak_fill_pct") or 0.0) for v in members]
            vels = [float((v.get("context_window") or {}).get("velocity_per_min") or 0.0) for v in members]
            active_vels = [float((v.get("context_window") or {}).get("velocity_per_min") or 0.0) for v in members if v.get("is_active")]
            etas: list[float] = []
            turns_left: list[float] = []
            for v in members:
                cw_v = v.get("context_window") or {}
                eta_v = cw_v.get("est_minutes_to_compaction")
                if eta_v is not None:
                    etas.append(float(eta_v))
                turn_v = cw_v.get("est_turns_to_compaction")
                if turn_v is not None:
                    turns_left.append(float(turn_v))
            max_fill = round(max(fills), 1)
            soonest_eta = round(min(etas), 1) if etas else None
            soonest_turns = round(min(turns_left), 1) if turns_left else None
            burn_rate = round(sum(active_vels) if active_vels else max(vels), 1)
            lead_ceil = max(1, int((lead.get("context_window") or {}).get("compaction_ceiling") or 200_000))
            rescues = sum(
                1
                for v in members
                if v.get("pre_compaction_rescue")
                or float((v.get("context_window") or {}).get("fill_pct") or 0.0) >= rescue_pct
            )
            urg = _urgency(max_fill, soonest_eta, rescues > 0)
            status = "RESCUE" if urg == "CRITICAL" else ("ELEVATED" if urg == "WARNING" else "NOMINAL")

            runtime_cards.append({
                "runtime": rt,
                "label": runtime_labels[rt],
                "status": status,
                "session_count": len(members),
                "active_count": sum(1 for v in members if v.get("is_active")),
                "rescue_count": rescues,
                "avg_fill_pct": round(sum(fills) / len(fills), 1),
                "max_fill_pct": max_fill,
                "peak_fill_pct": round(max(peaks), 1),
                "burn_tok_per_min": burn_rate,
                "burn_pct_per_min": round((burn_rate / lead_ceil) * 100.0, 2),
                "soonest_eta_min": soonest_eta,
                "soonest_turns_left": soonest_turns,
                "top_session_id": lead["session_id"],
                "top_session_title": lead.get("title"),
                "top_entity": (lead.get("focus") or {}).get("dominant_entity") or "general",
                "sparkline_points": _session_sparkline(lead),
                "rolling_fill_series": [
                    round(float(((s.get("by_runtime") or {}).get(rt) or {}).get("max_fill_pct") or 0.0), 1)
                    for s in rolling[-30:]
                ],
            })

        # Build per-session Compaction Horizon entries
        source_sessions = verdicts if include_subagents else primaries
        if rt_filter and rt_filter != "all":
            source_sessions = [v for v in source_sessions if v.get("runtime") == rt_filter]

        horizons: list[dict[str, Any]] = []
        for v in source_sessions:
            cw = v.get("context_window") or {}
            fill_pct = float(cw.get("fill_pct") or 0.0)
            ceiling = max(1, int(cw.get("compaction_ceiling") or 200_000))
            vel = float(cw.get("velocity_per_min") or 0.0)
            eta_min = cw.get("est_minutes_to_compaction")
            is_rescue = bool(v.get("pre_compaction_rescue")) or fill_pct >= rescue_pct
            urg = _urgency(fill_pct, float(eta_min) if eta_min is not None else None, is_rescue)
            spark = _session_sparkline(v)
            horizons.append({
                "session_id": v["session_id"],
                "runtime": v.get("runtime"),
                "title": v.get("title"),
                "model": v.get("model"),
                "is_active": bool(v.get("is_active")),
                "is_subagent": bool(v.get("is_subagent")),
                "dominant_entity": (v.get("focus") or {}).get("dominant_entity") or "",
                "decision": v.get("decision"),
                "timing_phase": v.get("timing_phase"),
                "pre_compaction_rescue": bool(v.get("pre_compaction_rescue")),
                "fill_pct": round(fill_pct, 1),
                "peak_fill_pct": round(float(cw.get("peak_fill_pct") or fill_pct), 1),
                "current_tokens": int(cw.get("current_tokens") or 0),
                "compaction_ceiling": ceiling,
                "compaction_count": int(cw.get("compaction_count") or 0),
                "velocity_per_min": round(vel, 1),
                "burn_pct_per_min": round((vel / ceiling) * 100.0, 2),
                "est_minutes_to_compaction": eta_min,
                "est_turns_to_compaction": cw.get("est_turns_to_compaction"),
                "urgency": urg,
                "handoff_runtimes": (v.get("handoff") or {}).get("runtimes") if (v.get("handoff") or {}).get("cross_agent") else [],
                "sparkline": [p["fill_pct"] for p in spark],
                "sparkline_points": spark,
            })

        urgency_rank = {"CRITICAL": 0, "WARNING": 1, "HEALTHY": 2}
        horizons.sort(
            key=lambda h: (
                urgency_rank.get(h["urgency"], 3),
                float(h["est_minutes_to_compaction"]) if h["est_minutes_to_compaction"] is not None else 99999.0,
                -float(h["fill_pct"]),
            )
        )
        horizons = horizons[:cap]

        fleet_burn = round(sum(float(rc["burn_tok_per_min"]) for rc in runtime_cards), 1)
        soonest = next((h for h in horizons if h["est_minutes_to_compaction"] is not None), horizons[0] if horizons else None)

        return {
            "ok": True,
            "service": "zoth-autobot",
            "version": VERSION,
            "timestamp": round(time.time(), 2),
            "scan_count": scan_count,
            "last_scan_ts": round(last_scan_ts, 2),
            "runtime_filter": rt_filter,
            "rescue_threshold_pct": rescue_pct,
            "fleet_burn_tok_per_min": fleet_burn,
            "handoff_count": len(handoffs),
            "soonest_compaction": soonest,
            "runtimes": runtime_cards,
            "horizons": horizons,
            "rolling_samples": rolling[-40:],
        }

    def get_sessions(self, *, force_refresh: bool = False) -> list[dict[str, Any]]:
        with self._lock:
            stale = (time.time() - self._last_scan_ts) > 8.0 or not self._verdicts
        if force_refresh or stale:
            return self.scan_and_evaluate(allow_autonomous=False, force_bot_sync=force_refresh)
        with self._lock:
            return list(self._verdicts)

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        self.get_sessions(force_refresh=False)
        with self._lock:
            return self._verdicts_by_id.get(session_id)

    def build_overview(self, *, force_refresh: bool = False) -> dict[str, Any]:
        verdicts = self.get_sessions(force_refresh=force_refresh)
        state = bridge.load_state()
        bots_info = bridge.get_unified_bots(force_refresh=force_refresh)
        counts = dict(Counter(v["decision"] for v in verdicts))
        rt_counts = dict(Counter(v["runtime"] for v in verdicts))
        active_count = sum(1 for v in verdicts if v.get("is_active"))
        subagent_count = sum(1 for v in verdicts if v.get("is_subagent"))
        rescue_count = sum(1 for v in verdicts if v.get("pre_compaction_rescue"))
        handoffs = governor.compute_cross_agent_handoffs(verdicts)
        handoffs, vault_online = bridge.enrich_handoffs_with_vault(handoffs, force=False)
        hygiene = lifecycle.audit_fleet_hygiene(bots_info["bots"])
        primaries = [v for v in verdicts if not v.get("is_subagent")]
        active_burn = round(
            sum(
                float((v.get("context_window") or {}).get("velocity_per_min") or 0.0)
                for v in primaries
                if v.get("is_active")
            ),
            1,
        )
        etas: list[tuple[float, str, Any]] = []
        for v in primaries:
            eta_v = (v.get("context_window") or {}).get("est_minutes_to_compaction")
            if eta_v is not None:
                etas.append((float(eta_v), v["session_id"], v.get("runtime")))
        soonest_tuple = min(etas, key=lambda x: x[0]) if etas else None
        return {
            "ok": True,
            "service": "zoth-autobot",
            "version": VERSION,
            "port": int(os.environ.get("ZOTH_AUTOBOT_PORT", str(DEFAULT_PORT))),
            "scan_count": self._scan_count,
            "last_scan_ts": round(self._last_scan_ts, 2),
            "monitor_metrics": context_monitor.get_monitor_metrics(),
            "fleet_hygiene": hygiene,
            "handoffs": handoffs,
            "timeline_summary": {
                "fleet_burn_tok_per_min": active_burn,
                "soonest_eta_min": round(soonest_tuple[0], 1) if soonest_tuple else None,
                "soonest_session_id": soonest_tuple[1] if soonest_tuple else None,
                "soonest_runtime": soonest_tuple[2] if soonest_tuple else None,
                "rescue_threshold_pct": round(float(state["policy"].get("pre_compaction_fill", 0.68)) * 100.0, 1),
                "rolling_sample_count": len(self._timeline_history),
            },
            "summary": {
                "total_sessions": len(verdicts),
                "active_sessions": active_count,
                "subagent_sessions": subagent_count,
                "muse_sessions": rt_counts.get("muse", 0),
                "agy_sessions": rt_counts.get("agy", 0),
                "hermes_sessions": rt_counts.get("hermes", 0),
                "runtime_counts": rt_counts,
                "cross_agent_handoffs": len(handoffs),
                "pre_compaction_rescues": rescue_count,
                "forge_ready": counts.get("FORGE_BOT", 0),
                "evolve_ready": counts.get("EVOLVE_BOT", 0),
                "incubating": counts.get("INCUBATING", 0),
                "route_existing": counts.get("ROUTE_EXISTING", 0),
                "hold_observe": counts.get("HOLD_OBSERVE", 0),
                "unified_bots": bots_info["count"],
                "fleet_health_score": hygiene["health_score"],
                "bot_os_online": bots_info["bot_os_online"],
                "vault_online": vault_online,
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
            runtime_filter = (qs.get("runtime", ["all"])[0] or "all").strip().lower()
            sessions = ENGINE.get_sessions(force_refresh=refresh)
            runtime_counts = dict(Counter(s.get("runtime", "") for s in sessions))
            if runtime_filter and runtime_filter != "all":
                sessions = [s for s in sessions if s.get("runtime") == runtime_filter]
            self._send_json({
                "ok": True,
                "count": len(sessions),
                "runtime_filter": runtime_filter,
                "runtime_counts": runtime_counts,
                "sessions": sessions,
            })
            return

        if path == "/api/handoffs":
            refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
            sessions = ENGINE.get_sessions(force_refresh=refresh)
            handoffs = governor.compute_cross_agent_handoffs(sessions)
            handoffs, vault_online = bridge.enrich_handoffs_with_vault(handoffs, force=refresh)
            self._send_json({
                "ok": True,
                "count": len(handoffs),
                "vault_online": vault_online,
                "runtime_counts": dict(Counter(s.get("runtime", "") for s in sessions)),
                "handoffs": handoffs,
            })
            return

        if path == "/api/continuity/project":
            q_val = (qs.get("q", [""])[0] or "").strip()
            proj_val = (qs.get("project", [""])[0] or "").strip()
            refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
            payload = bridge.fetch_vault_continuity(q_val, project=proj_val, force=refresh)
            self._send_json(payload)
            return

        if path == "/api/timeline":
            refresh = qs.get("refresh", ["0"])[0] in {"1", "true", "yes"}
            runtime_filter = (qs.get("runtime", ["all"])[0] or "all").strip().lower()
            include_sub = qs.get("include_subagents", ["0"])[0] in {"1", "true", "yes"}
            raw_lim = qs.get("limit", ["24"])[0]
            try:
                lim = max(1, min(100, int(raw_lim)))
            except ValueError:
                lim = 24
            self._send_json(
                ENGINE.build_timeline(
                    force_refresh=refresh,
                    runtime=runtime_filter,
                    limit=lim,
                    include_subagents=include_sub,
                )
            )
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
            cross_rts = body.get("cross_agent_runtimes") if isinstance(body.get("cross_agent_runtimes"), list) else None
            verdict = governor.evaluate_session(
                snap,
                existing_bots=existing_bots,
                policy=pol,
                session_memory={"decision": "INCUBATING", "dwell_ticks": dwell, "dominant_entity": synthesizer.slugify(snap.dominant_entity)} if snap.dominant_entity else {},
                recurrence_count=max(1, int(body.get("recurrence_count") or 1)),
                cross_agent_runtimes=cross_rts,
            )
            self._send_json({"ok": True, "verdict": verdict})
            return

        if path == "/api/simulate/session":
            state = bridge.load_state()
            base_pol = governor.GovernorPolicy.from_dict(state.get("policy"))
            use_live_bots = bool(body.get("use_live_bots", True))
            existing_bots = list(body.get("existing_bots") or [])
            if use_live_bots and not existing_bots:
                existing_bots = bridge.get_unified_bots()["bots"]
            sim_result = governor.simulate_session_profile(
                body,
                existing_bots=existing_bots,
                base_policy=base_pol,
            )
            self._send_json(sim_result)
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
