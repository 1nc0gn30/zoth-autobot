# Zoth AutoBot (`zoth-autobot` · v2.4.0)

Context-window-aware **Autonomous Bot Governor** for running **Antigravity (AGY)**, **Hermes Agent**, and **Meta Muse Code** AI sessions — deciding **when** to forge, evolve, route, or withhold a dedicated project bot and **which specialist archetype** it should embody.

**Zero over-botting. Zero under-botting. Sub-10ms warm scans across all 3 runtimes. 100% Free & Open-Access.**

- **Standalone Workstation:** `http://127.0.0.1:8192` (plus full client-side Browser Preview fallback when deployed statically on Netlify)
- **Zoth Studio v2 Route:** `http://127.0.0.1:3000/tools/zoth-autobot` (`?embed=1&theme=dark|light` + `ZothAutoBotGodModeTool`)
- **Systemd User Unit:** `~/.config/systemd/user/zoth-autobot.service` (`TimeoutStopSec=10`, `MemoryMax=256M`, `TasksMax=64`)
- **Global CLI:** `zoth-autobot` (`~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, and ZothOS chroot) delegating to `cli.py`
- **MCP Stdio Server:** `mcp_server.py` (JSON-RPC 2.0, **10 tools** + `ping` + strict notification compliance)
- **Live Bridges:** Non-destructive sync with **Zoth Bot OS** (`http://127.0.0.1:8190/api/bots`) and TTL-cached continuity recall from **Chronicle Vault** (`http://127.0.0.1:8161/api/continuity/recall`)

---

## What It Does & How It Works

1. **Multi-Runtime Context Window Monitor (`context_monitor.py`)**:
   - Inspects live **Antigravity (AGY)** (`~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl`), **Hermes** (`~/.hermes/state.db` read-only with WAL awareness, `PRAGMA table_info` schema introspection, `api_call_count` active-context normalization, and `messages.compacted` tracking), and **Meta Muse Code** (`~/.local/share/muse/sessions/*/*/*/*/session.jsonl` + `tui-history.jsonl` + PID verification).
   - Uses `os.scandir()` + `_AGY_DIR_INDEX` and single-pass O(N) token-set keyword scoring while isolating raw `read_file` dumps: **~2.0ms warm AGY scan**, **~8.2ms full 3-runtime warm scan**, **~902ms cold 12-session AGY scan**.
   - Clusters monorepo & sibling product families (`hatch + hatchvb-api + hatch-admin -> hatchvb`) and flags worker subagents (`is_subagent`) to suppress parallel bot sprawl.

2. **5-Axis Schmitt-Trigger Equilibrium Governor (`governor.py`)**:
   - **G — Entity Gravity & Shannon Focus:** Blocks 1-turn Q&A noise, exact 50/50 2-repo ties, and multi-repo sweeps (`< 45%` share).
   - **D — Sustained Commitment Depth:** Weights file writes, builds, and deploys 3× over reads plus cross-session recurrence.
   - **W — Context Compaction Horizon:** Dampens premature `< 4%` windows, peaks in `15%–68%`, and fires **Pre-Compaction Rescue** at `>= 68%` occupancy or post-compaction resets.
   - **F — Friction & Specialization ROI:** Measures stack density and resolved tool errors where dedicated guardrails prevent repeat loops.
   - **N — Anti-Bloat Deduplication & Hysteresis:** Deduplicates against live Zoth Bot OS bots (`ROUTE_EXISTING` / `EVOLVE_BOT` with post-forge idempotency via `_is_memory_covered`), enforces strict `release < incubate < spawn` hysteresis, dwell caps, hourly budgets, cooldowns, and symmetric `[0.55, 0.88]` feedback calibration.
   - Verified by a deterministic **9-scenario mathematical proof suite** (`9/9`, `100%` accuracy, `0%` FP / `0%` FN).

3. **Prompt-Injection-Safe 8-Archetype Synthesizer (`synthesizer.py` + `git_enricher.py`)**:
   - Sanitizes untrusted telemetry (redacting `sk-`, `ghp_`, `AKIA`, `Bearer`, URL creds, PEM keys; stripping ANSI/control chars and backticks; neutralizing override directives) and fences session evidence outside `Operating invariants:`.
   - Enriches local workspace repos (confined to `WORKSPACE_ROOT`, bounded parent `.git` lookup, single `git status --porcelain=v1 -b` fork, hooks/fsmonitor disabled) across 8 archetypes: `Mobile Native Engineer`, `Systems & Daemon Architect`, `Full-Stack Web & Growth Operator`, `Game & Simulation Engineer`, `Security & Sentinel Auditor`, `AI Agent & Memory Orchestrator`, `Content & Distribution Engine`, and `Product & Client Operations Lead`.

4. **Atomic State, Non-Destructive Bridges & Fleet Hygiene (`bridge.py` + `lifecycle.py` + `server.py`)**:
   - Cross-process `fcntl.flock` (`data/.state.lock`) + `fsync()` + key-scoped atomic commits eliminate lost-update TOCTOU races and idle 6-second SSD churn.
   - Hardened HTTP/SSE daemon with strict `urlparse` CORS allowlist, `POST` CSRF enforcement (`415`/`403`), 1 MiB body limit (`413`), NUL-byte rejection (`400`), 64-subscriber SSE cap, `SIGTERM` graceful shutdown, and `CSP frame-ancestors` for Studio embedding.
   - Non-destructive `EVOLVE_BOT` and `consolidate_duplicate_bots()` hydrate remote bot memories first and gate remote `DELETE` on survivor sync success.

---

## REST & SSE API (`127.0.0.1:8192`)

| Method & Route | Description |
|---|---|
| `GET`/`HEAD /health` | Daemon health, version, mode, thresholds, scan count, SSE subscribers, watcher error telemetry |
| `GET /api/overview` | Unified live snapshot: sessions, monitor cache metrics, timeline summary, handoffs, fleet hygiene, bots, policy, ledger |
| `GET /api/sessions?runtime=all\|agy\|hermes\|muse` | Scan & evaluate live AGY, Hermes & Meta Muse Code context windows |
| `GET /api/sessions/<session_id>` | Detailed 5-axis verdict, focus cluster, reasoning & blueprint for one session |
| `GET /api/timeline?runtime=...` | Rolling Compaction Horizon burn sparklines, burn velocity (`tok/min`), and compaction ETA |
| `GET /api/handoffs` | Active multi-runtime handoff clusters enriched with Chronicle Vault (`:8161`) continuity warnings |
| `GET /api/continuity/project?q=...&project=...` | TTL-cached Chronicle Vault continuity recall with graceful offline fallback |
| `POST /api/simulate/session` | Interactive non-destructive What-If 5-axis simulator with full axis breakdown & Schmitt-Trigger trace |
| `POST /api/evaluate` | Evaluate any synthetic or replayed trajectory payload |
| `GET /api/calibration` | Run deterministic 9-scenario Over-Bot / Under-Bot / Muse / Handoff mathematical proof suite |
| `GET /api/bots` | Unified local + Zoth Bot OS (`:8190`) bot registry |
| `GET /api/fleet/audit` | Fleet health score (`0–100`), duplicate pair detection, and dormant bot audit |
| `POST /api/fleet/merge` | Safely consolidate overlapping bots, migrating remote memories before deleting absorbed duplicate |
| `GET /api/export/blueprint/<id>?format=md\|json` | Download fence-safe Markdown or JSON blueprint (`Content-Disposition: attachment`) |
| `POST /api/forge` | Forge or evolve a bot with Vault continuity guardrails and non-destructive Zoth Bot OS sync |
| `POST /api/feedback` | Submit `dismiss_overbot`, `force_underbot`, `approve`, `unsnooze`, or `reset_calibration` |
| `GET`/`POST /api/policy` | Read or atomically patch operating mode, thresholds, dwell ticks, subagent suppression & budget |
| `GET /api/ledger` | Tail-read immutable decision & calibration audit ledger |
| `GET /api/events` | Real-time SSE stream (`64` max subscribers, clean eviction sentinel) |

---

## ZothOS CLI & 10-Tool MCP Server

```bash
# Manage systemd user daemon
systemctl --user status zoth-autobot.service
systemctl --user restart zoth-autobot.service

# Global CLI (works against :8192 daemon or offline via --local)
zoth-autobot status
zoth-autobot scan --runtime all
zoth-autobot scan --runtime muse
zoth-autobot timeline
zoth-autobot handoffs
zoth-autobot continuity emberfall-vr --project emberfall-vr
zoth-autobot simulate --prompt "Compile Quest VR shaders in ~/NullAITech/emberfall-vr" --runtime muse --fill 62 --turns 5 --mutations 5 --handoff
zoth-autobot calibration
zoth-autobot audit
zoth-autobot bots
zoth-autobot ledger
zoth-autobot policy copilot        # observe | copilot | autonomous
zoth-autobot forge <session_id>
zoth-autobot export <session_id> md
zoth-autobot mcp                   # JSON-RPC 2.0 stdio MCP server (10 tools)
zoth-autobot open                  # Open http://127.0.0.1:8192
```

**Exposed MCP Stdio Tools (`zoth-autobot mcp`):**
`autobot_scan_windows`, `autobot_handoffs`, `autobot_timeline`, `autobot_simulate_session`, `autobot_evaluate_context`, `autobot_forge_bot`, `autobot_feedback`, `autobot_fleet_audit`, `autobot_calibration_prove`, `autobot_project_continuity`.

---

## Verification & Test Suite

```bash
# Full automated Python verification suite (66 tests, ~87% statement coverage across all 9 modules)
/opt/zothos-ai-env/bin/pytest -v tests/

# Pre-deployment guardrail audit (8/8 checks)
zoth-scaffold audit . --json
```

---

Engineered by **Neal Frazier Tech** ([@1nc0gn30](https://github.com/1nc0gn30/zoth-autobot)) · [NullAI Platform](https://nullai.tech) · 100% Free & Open-Access · [☕ Buy Us a Coffee](https://buy.stripe.com/3cIfZg27PdKo2D64Ocfw40X)
