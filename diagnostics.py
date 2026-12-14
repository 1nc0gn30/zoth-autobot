"""Operational self-diagnostics (doctor) and repeatable latency/memory benchmark harness for Zoth AutoBot."""

from __future__ import annotations

import json
import os
import platform
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

import bridge
import context_monitor
import governor
import runtime_integrator

ROOT = Path(__file__).resolve().parent


def _read_rss_mb() -> float:
    """Read current process Resident Set Size (MB) from /proc/self/status on Linux."""
    try:
        for line in Path("/proc/self/status").read_text(encoding="utf-8", errors="ignore").splitlines():
            if line.startswith("VmRSS:"):
                kb = int(line.split()[1])
                return round(kb / 1024.0, 2)
    except Exception:
        pass
    return 0.0


def run_doctor(
    *,
    version: str = "4.3.0",
    check_bridges: bool = True,
    check_wrappers: bool = True,
) -> dict[str, Any]:
    """Execute a comprehensive local self-check across runtime, storage, agent streams, proofs, bridges & CLI parity."""
    checks: list[dict[str, Any]] = []

    def _add(check_id: str, label: str, status: str, detail: str, *, extra: dict[str, Any] | None = None) -> None:
        item: dict[str, Any] = {"id": check_id, "label": label, "status": status, "detail": detail}
        if extra:
            item["extra"] = extra
        checks.append(item)

    # 1. Python runtime
    py_ver = platform.python_version()
    _add(
        "python_runtime",
        "Python 3 & Stdlib Runtime",
        "pass" if tuple(int(x) for x in py_ver.split(".")[:2]) >= (3, 10) else "warn",
        f"Python {py_ver} ({platform.system()} {platform.machine()})",
    )

    # 2. Data directory + fcntl.flock + governor_state.json integrity
    data_dir = bridge.get_data_dir()
    try:
        st = bridge.load_state()
        pol = governor.GovernorPolicy.from_dict(st.get("policy"))
        _add(
            "data_storage",
            "Atomic State & Lock Hygiene",
            "pass",
            f"{data_dir} writable & locked (mode={pol.mode}, gate={pol.spawn_threshold:.2f}, local_bots={len(st.get('local_bots') or {})})",
            extra={"data_dir": str(data_dir), "mode": pol.mode},
        )
    except Exception as exc:
        _add("data_storage", "Atomic State & Lock Hygiene", "fail", f"State load failed: {exc}")

    # 3. AGY transcript directory
    agy_root = context_monitor.AGY_BRAIN_ROOT
    if agy_root.is_dir():
        try:
            dir_cnt = sum(1 for e in os.scandir(agy_root) if e.is_dir(follow_symlinks=False))
            _add("agy_transcripts", "Antigravity (AGY) Transcripts", "pass", f"{agy_root} readable ({dir_cnt} conversation dirs)")
        except OSError as exc:
            _add("agy_transcripts", "Antigravity (AGY) Transcripts", "warn", f"Unreadable: {exc}")
    else:
        _add("agy_transcripts", "Antigravity (AGY) Transcripts", "warn", f"Not present at {agy_root}")

    # 4. Hermes SQLite DB + multi-profile read-only health
    hermes_db = context_monitor.HERMES_DB_PATH
    prof_dbs = context_monitor.discover_hermes_profile_dbs(max_age_sec=0)
    if hermes_db.is_file():
        try:
            uri = f"file:{hermes_db}?mode=ro"
            conn = sqlite3.connect(uri, uri=True, timeout=1.5)
            try:
                cols = [r[1] for r in conn.execute("PRAGMA table_info(sessions)").fetchall()]
                sess_cnt = int(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0])
            finally:
                conn.close()
            _add(
                "hermes_sqlite",
                "Hermes SQLite State DB",
                "pass" if "id" in cols else "warn",
                f"{hermes_db} readable ({sess_cnt} sessions, {len(cols)} cols, {len(prof_dbs)} profiles)",
            )
        except Exception as exc:
            _add("hermes_sqlite", "Hermes SQLite State DB", "warn", f"Read-only check failed: {exc}")
    else:
        _add("hermes_sqlite", "Hermes SQLite State DB", "warn", f"Not present at {hermes_db}")

    # 5. Meta Muse Code sessions directory
    muse_root = context_monitor.MUSE_SESSIONS_ROOT
    if muse_root.is_dir():
        _add("muse_sessions", "Meta Muse Code Sessions", "pass", f"{muse_root} readable")
    else:
        _add("muse_sessions", "Meta Muse Code Sessions", "warn", f"Not present at {muse_root}")

    # 6. Deterministic 9-scenario calibration proof suite
    t0 = time.perf_counter()
    cal = governor.run_calibration_suite()
    cal_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    _add(
        "calibration_proofs",
        "9-Scenario Equilibrium Proof Suite",
        "pass" if cal.get("ok") and cal.get("passed") == cal.get("total") else "fail",
        f"{cal.get('passed')}/{cal.get('total')} passed ({cal.get('accuracy_pct')}%) in {cal_ms}ms",
        extra={"passed": cal.get("passed"), "total": cal.get("total"), "latency_ms": cal_ms},
    )

    # 7 & 8. Live bridges (advisory when offline)
    if check_bridges:
        bot_ok, bots = bridge.fetch_bot_os_bots(force=True)
        _add(
            "bot_os_bridge",
            "Zoth Bot OS Bridge (:8190)",
            "pass" if bot_ok else "warn",
            f"Online ({len(bots)} remote bots)" if bot_ok else f"Offline/Standby ({bridge._bot_os_base_url()})",
        )
        vault_ok = bridge.check_vault_online(force=True)
        _add(
            "chronicle_vault_bridge",
            "Chronicle Vault Bridge (:8161)",
            "pass" if vault_ok else "warn",
            "Online (continuity guardrails active)" if vault_ok else f"Offline/Standby ({bridge._vault_base_url()})",
        )

    # 9. Global CLI wrapper & ZothOS chroot parity
    if check_wrappers:
        local_bin = Path.home() / ".local" / "bin" / "zoth-autobot"
        sys_bin = Path("/usr/local/bin/zoth-autobot")
        chroot_bin = Path.home() / "NullAITech" / "zoth-os" / "config" / "includes.chroot" / "usr" / "local" / "bin" / "zoth-autobot"
        existing_bins = [p for p in (local_bin, sys_bin, chroot_bin) if p.is_file()]
        if not existing_bins:
            _add("cli_wrapper_parity", "ZothOS CLI Wrapper Parity", "warn", "No global zoth-autobot wrapper installed")
        else:
            contents = {str(p): p.read_text(encoding="utf-8", errors="ignore") for p in existing_bins}
            unique = set(contents.values())
            all_exec = all(os.access(p, os.X_OK) for p in existing_bins)
            if len(unique) == 1 and all_exec:
                _add(
                    "cli_wrapper_parity",
                    "ZothOS CLI Wrapper Parity",
                    "pass",
                    f"{len(existing_bins)}/3 wrappers byte-identical & executable",
                    extra={"paths": list(contents.keys())},
                )
            else:
                _add(
                    "cli_wrapper_parity",
                    "ZothOS CLI Wrapper Parity",
                    "warn",
                    f"Wrapper drift detected across {', '.join(contents.keys())}",
                )

    # 10. Multi-Runtime MCP & Skill Hooks (AGY, Hermes + profiles, Meta Muse Code)
    try:
        integ = runtime_integrator.get_integration_status()
        ready_cnt = int(integ.get("ready_count") or 0)
        total_rt = int(integ.get("total_runtimes") or 0)
        rts = integ.get("runtimes") or {}
        parts: list[str] = []
        agy_info = rts.get("agy") or {}
        parts.append("AGY" if agy_info.get("ready") else "AGY pending")
        hermes_info = rts.get("hermes") or {}
        prof_tot = int(hermes_info.get("profiles_total") or 0)
        prof_lnk = int(hermes_info.get("profiles_linked") or 0)
        if prof_tot > 0:
            h_txt = f"Hermes {prof_lnk}/{prof_tot} profiles"
            if not hermes_info.get("ready"):
                h_txt += " pending"
            parts.append(h_txt)
        else:
            parts.append("Hermes" if hermes_info.get("ready") else "Hermes pending")
        muse_info = rts.get("muse") or {}
        parts.append("Muse" if muse_info.get("ready") else "Muse pending")
        _add(
            "runtime_integrations",
            "Multi-Runtime MCP & Skill Hooks",
            "pass" if total_rt > 0 and ready_cnt == total_rt else "warn",
            f"{ready_cnt}/{total_rt} ready ({', '.join(parts)})",
            extra={
                "ready_count": ready_cnt,
                "total_runtimes": total_rt,
                "all_ready": bool(integ.get("all_ready")),
            },
        )
    except Exception as exc:
        _add(
            "runtime_integrations",
            "Multi-Runtime MCP & Skill Hooks",
            "warn",
            f"Integration probe failed: {exc}",
        )

    passed = sum(1 for c in checks if c["status"] == "pass")
    warnings = sum(1 for c in checks if c["status"] == "warn")
    failed = sum(1 for c in checks if c["status"] == "fail")
    overall = "FAIL" if failed > 0 else ("DEGRADED" if warnings > 0 else "HEALTHY")

    return {
        "ok": failed == 0,
        "service": "zoth-autobot",
        "version": version,
        "status": overall,
        "passed": passed,
        "warnings": warnings,
        "failed": failed,
        "total": len(checks),
        "rss_mb": _read_rss_mb(),
        "monitor_metrics": context_monitor.get_monitor_metrics(),
        "checks": checks,
        "timestamp": round(time.time(), 2),
    }


def run_benchmark(*, iterations: int = 3, version: str = "4.3.0") -> dict[str, Any]:
    """Run a repeatable cold, warm, incremental-append, and calibration benchmark."""
    iters = max(1, min(10, int(iterations or 3)))

    # 1. Cold & warm multi-runtime live scan
    context_monitor.clear_monitor_caches()
    t0 = time.perf_counter()
    cold_snaps = context_monitor.scan_all_live_sessions()
    cold_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    warm_samples: list[float] = []
    for _ in range(iters):
        tw0 = time.perf_counter()
        context_monitor.scan_all_live_sessions()
        warm_samples.append((time.perf_counter() - tw0) * 1000.0)
    warm_avg_ms = round(sum(warm_samples) / len(warm_samples), 2)

    # 2. Synthetic 1.2 MB growing AGY JSONL cold vs incremental tail-append speedup
    incr_cold_ms = 0.0
    incr_append_ms = 0.0
    with tempfile.TemporaryDirectory() as td:
        tp = Path(td) / "bench111-2222-3333-4444-555555555555" / ".system_generated" / "logs" / "transcript.jsonl"
        tp.parent.mkdir(parents=True)
        with tp.open("w", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "step_index": 0, "source": "USER", "type": "USER_INPUT",
                "created_at": "2026-12-11T01:00:00Z",
                "content": "Benchmark daemon in ~/NullAITech/zoth-autobot",
            }) + "\n")
            for i in range(1, 180):
                fh.write(json.dumps({
                    "step_index": i, "source": "MODEL", "type": "PLANNER_RESPONSE",
                    "created_at": "2026-12-11T01:05:00Z", "model": "gemini-4-neon-xhigh",
                    "input_tokens": 40_000 + i * 400, "cache_read_tokens": 10_000, "output_tokens": 300,
                    "content": "Bench payload " + ("x" * 6000),
                }) + "\n")
        tc0 = time.perf_counter()
        context_monitor.parse_agy_transcript(tp)
        incr_cold_ms = round((time.perf_counter() - tc0) * 1000.0, 2)

        with tp.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "step_index": 180, "source": "MODEL", "type": "PLANNER_RESPONSE",
                "created_at": "2026-12-11T01:06:00Z", "model": "gemini-4-neon-xhigh",
                "input_tokens": 185_000, "cache_read_tokens": 15_000, "output_tokens": 450,
                "content": "Verified pytest passed in ~/NullAITech/zoth-autobot",
            }) + "\n")
        ti0 = time.perf_counter()
        context_monitor.parse_agy_transcript(tp)
        incr_append_ms = round((time.perf_counter() - ti0) * 1000.0, 2)

    # 3. 9-scenario calibration suite speed
    tcal0 = time.perf_counter()
    cal = governor.run_calibration_suite()
    cal_ms = round((time.perf_counter() - tcal0) * 1000.0, 2)

    return {
        "ok": True,
        "service": "zoth-autobot",
        "version": version,
        "iterations": iters,
        "sessions_scanned": len(cold_snaps),
        "cold_all_runtimes_ms": cold_ms,
        "warm_all_runtimes_avg_ms": warm_avg_ms,
        "warm_speedup_x": round(cold_ms / max(0.05, warm_avg_ms), 1),
        "incremental_1mb_cold_ms": incr_cold_ms,
        "incremental_1mb_append_ms": incr_append_ms,
        "incremental_speedup_x": round(incr_cold_ms / max(0.05, incr_append_ms), 1),
        "calibration_9_proofs_ms": cal_ms,
        "calibration_accuracy_pct": cal.get("accuracy_pct"),
        "rss_mb": _read_rss_mb(),
        "monitor_metrics": context_monitor.get_monitor_metrics(),
        "timestamp": round(time.time(), 2),
    }
