# Zoth AutoBot (`zoth-autobot` · v4.1.0)

[![Zoth AutoBot CI](https://github.com/1nc0gn30/zoth-autobot/actions/workflows/ci.yml/badge.svg)](https://github.com/1nc0gn30/zoth-autobot/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v4.1.0-D4AF37)
![Python](https://img.shields.io/badge/python-3.10%2B%20stdlib%20only-34D399)
![MCP](https://img.shields.io/badge/MCP-18%20stdio%20tools-60A5FA)
![License](https://img.shields.io/badge/license-MIT-A78BFA)

![Zoth AutoBot Control Surface Preview](public/og-autobot.png)

Context-window-aware **Autonomous Bot Governor, Multi-Runtime Auto-Router & Bot Fleet Studio** for **Antigravity (AGY)**, **multi-profile Hermes Agent**, and **Meta Muse Code** — deciding **when** to use, evolve, forge, or withhold a dedicated project bot, wiring native MCP + skill auto-detection into all 3 runtimes, harvesting full conversation history, and managing every bot's git commits, touched files, media artifacts, activity timeline, Workspace Auto-Harvest, portable Bot Export/Import/Clone, Compact Table & Pagination, Trash/Restore/Empty Trash, and Custom Bot Builder.

**Documentation:** [Architecture Reference (`ARCHITECTURE.md`)](ARCHITECTURE.md) · [Multi-Runtime Integration Guide (`docs/INTEGRATION_GUIDE.md`)](docs/INTEGRATION_GUIDE.md) · [Changelog (`CHANGELOG.md`)](CHANGELOG.md) · [Engineering Roadmap (`ROADMAP.md`)](ROADMAP.md) · [Security Policy (`SECURITY.md`)](SECURITY.md)

**Zero over-botting. Zero under-botting. Zero third-party Python or JS runtime dependencies. `<8ms` warm scans across all 3 runtimes + multi-profile Hermes DBs. `0.37ms` live incremental tail updates. 100% Free & Open-Access.**

### Quickstart (Zero Dependencies)

```bash
git clone https://github.com/1nc0gn30/zoth-autobot.git
cd zoth-autobot

# 1. Start the local Control Surface & SSE daemon on http://127.0.0.1:8192
python3 server.py

# 2. Run operational self-diagnostics & 9-scenario mathematical equilibrium proofs
python3 cli.py --local doctor --table
python3 cli.py --local calibration

# 3. Wire native MCP + auto-routing rules/skills into AGY, Hermes (+ all profiles) & Meta Muse Code
python3 cli.py --local integrate --apply --table

# 4. Scan full AGY + Hermes + Muse history and synthesize missing project bots
python3 cli.py --local backfill --days 180 --require-workspace --table

# 5. Connect the 18-tool JSON-RPC 2.0 stdio MCP server to any MCP client
python3 mcp_server.py
```

---

- **Standalone Workstation:** `http://127.0.0.1:8192` (plus full client-side Browser Preview engine for static Netlify deployments)
- **Zoth Studio v2 Route:** `http://127.0.0.1:3000/tools/zoth-autobot` (`?embed=1&theme=dark|light` + `ZothAutoBotGodModeTool` with live 3-runtime Integration Readiness badges & inline Auto-Route Probe)
- **Systemd User Unit:** `~/.config/systemd/user/zoth-autobot.service` (`TimeoutStopSec=10`, `MemoryMax=256M`, `TasksMax=64`, `~40 MB` RSS)
- **Global CLI:** `zoth-autobot` (`~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, and ZothOS chroot) with JSON default, `--table` terminal UI, `--local` offline mode, `bot-export`/`bot-import`/`bot-clone`, and `watch` live monitor
- **MCP Stdio Server:** `mcp_server.py` (JSON-RPC 2.0, **18 tools** + `ping` + strict notification compliance)
- **Multi-Runtime Integration & Auto-Router:** `runtime_integrator.py` + `POST /api/route` / `autobot_route_bot` wire MCP + skills/rules directly into **AGY**, **Hermes (main + all profiles)**, and **Meta Muse Code** so agents automatically detect `USE_EXISTING_BOT` / `EVOLVE_EXISTING_BOT` / `FORGE_NEW_BOT` / `NO_BOT_NEEDED` — see [`docs/INTEGRATION_GUIDE.md`](docs/INTEGRATION_GUIDE.md)
- **Bot Fleet Studio & Full-History Backfill (`v4.1.0`):** Tab 03 (`/?tab=fleet`) exposes Compact Table & Pagination for large synced fleets, Bot Work Dossiers (recent git commits, touched files, inline workspace media gallery with SVG CSP sandbox), filterable Bot Activity Feed (`MADE/UPDATED/EVOLVED/ROUTED/DELETED/RESTORED/MERGED`), Trash with 1-click Restore & Empty Trash, portable Bot Export/Import/Clone, interactive Custom Bot Builder with Workspace Auto-Harvest, and full-history multi-runtime corpus backfill (`backfill.py`)
- **Context Handoff Briefs:** 1-click secret-redacted, prompt-injection-sanitized Markdown/JSON handoff briefs (`GET /api/handoff-brief/<id>`, `zoth-autobot brief`, `autobot_handoff_brief`, Tab 01 `📋 Brief` + offline fallback)
- **Observability & Federation:** Zero-dependency Prometheus/OpenMetrics (`GET /metrics`), SSE transition alerts (`GET /api/alerts` + `event: alert`), TOCTOU-free pinned-IP loopback/LAN/Tailscale signed alert webhooks (`notify.py`, HMAC-SHA256 + optional `notify-send`), multi-host Tailscale/LAN peer fleet aggregation (`peers.py`, `GET /api/peers`, up to 8 nodes), and portable state backup/restore (`zoth-autobot backup` / `restore`)
- **Live Bridges:** Non-destructive sync with **Zoth Bot OS** (`http://127.0.0.1:8190/api/bots`) and TTL-cached continuity recall from **Chronicle Vault** (`http://127.0.0.1:8161/api/continuity/recall`)

---

## What It Does & How It Works

1. **Multi-Runtime Context Window Monitor (`context_monitor.py`)**:
   - Inspects live **Antigravity (AGY)** (`~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl`), **multi-profile Hermes** (`~/.hermes/state.db` + active `~/.hermes/profiles/*/state.db` read-only with WAL awareness, `PRAGMA table_info` schema introspection, `api_call_count` active-context normalization, and `messages.compacted` tracking), and **Meta Muse Code** (`~/.local/share/muse/sessions/*/*/*/*/session.jsonl` + `tui-history.jsonl` + PID verification).
   - Uses `os.scandir()` directory indexing (`_AGY_DIR_INDEX`, `_MUSE_DIR_INDEX`), literal-dot `memchr`-anchored matchers, `read_file` dump isolation, and offset-based incremental JSONL tail parsing (`_AGY_INCR_CACHE`, `_MUSE_INCR_CACHE`):
     - Cold 3-runtime + multi-profile scan: **`~988ms`** (down from `6,327ms` baseline)
     - Warm 3-runtime + multi-profile scan: **`~7.5–8.2ms`** (`126×–298×` speedup)
     - Live 1.2 MB JSONL tail-append parse: **`~0.6ms`** (`48×–134×` speedup)
   - Clusters monorepo & sibling product families (`hatch + hatchvb-api + hatch-admin -> hatchvb`) and flags worker subagents (`is_subagent`) to suppress parallel bot sprawl.

2. **5-Axis Schmitt-Trigger Equilibrium Governor (`governor.py`)**:
   - **G — Entity Gravity & Shannon Focus:** Blocks 1-turn Q&A noise, exact 50/50 2-repo ties, and multi-repo sweeps (`< 45%` share).
   - **D — Sustained Commitment Depth:** Weights file writes, builds, and deploys 3× over reads plus cross-session recurrence.
   - **W — Context Compaction Horizon:** Dampens premature `< 4%` windows, peaks in `15%–68%`, and fires **Pre-Compaction Rescue** at `>= 68%` occupancy or post-compaction resets.
   - **F — Friction & Specialization ROI:** Measures stack density and resolved tool errors where dedicated guardrails prevent repeat loops.
   - **N — Anti-Bloat Deduplication & Hysteresis:** Deduplicates against live Zoth Bot OS bots (`ROUTE_EXISTING` / `EVOLVE_BOT` with post-forge idempotency), enforces strict `release < incubate < spawn` hysteresis, dwell caps, hourly budgets, cooldowns, and symmetric `[0.55, 0.88]` calibration.
   - Supports chronological **Trajectory Replay** (`replay_session_trajectory`), **5%–95% Fill & Spawn-Gate Sensitivity Sweeps** (`sweep_threshold_sensitivity`), and a deterministic **9-scenario mathematical proof suite** (`9/9`, `100%` accuracy, `0%` FP / `0%` FN in `~12ms`).

3. **Prompt-Injection-Safe 8-Archetype Synthesizer (`synthesizer.py` + `git_enricher.py`)**:
   - Sanitizes untrusted telemetry (redacting `sk-`, `ghp_`, `AKIA`, `Bearer`, URL creds, PEM keys; stripping ANSI/control chars and backticks; neutralizing override directives) and fences session evidence outside `Operating invariants:`.
   - Enriches local workspace repos (confined to `WORKSPACE_ROOT` with symlink escape blocking, bounded parent `.git` lookup, single `git status --porcelain=v1 -b` fork, hooks/fsmonitor disabled) across 8 archetypes: `Mobile Native Engineer`, `Systems & Daemon Architect`, `Full-Stack Web & Growth Operator`, `Game & Simulation Engineer`, `Security & Sentinel Auditor`, `AI Agent & Memory Orchestrator`, `Content & Distribution Engine`, and `Product & Client Operations Lead`.

4. **Atomic State, Signed Sovereign Webhooks, Prometheus Metrics & Diagnostics (`bridge.py` + `notify.py` + `lifecycle.py` + `diagnostics.py` + `server.py`)**:
   - Cross-process `fcntl.flock` (`data/.state.lock`) + `fsync()` + key-scoped atomic commits eliminate lost-update TOCTOU races and idle 6-second SSD churn.
   - Opt-in sovereign alert delivery (`notify.py`): HMAC-SHA256 signed webhooks (`X-Zoth-AutoBot-Signature: sha256=...`) strictly confined to loopback, RFC-1918 LAN, or Tailscale (`100.64.0.0/10`, `*.ts.net`) with socket-layer pinned-IP DNS-rebinding elimination (`resolve_sovereign_ip` + `build_pinned_opener`, blocking public internet, proxies, HTTP redirects & `169.254.169.254` cloud metadata), per-session cooldown deduplication, and optional local `notify-send` desktop alerts.
   - Portable state snapshot backup/restore (`schema: "zoth-autobot-state/v1"`) with strict schema validation and atomic rollback on malformed input.
   - Hardened HTTP/SSE daemon with strict `urlparse` CORS allowlist, `POST` CSRF enforcement (`415`/`403`), 2 MB body cap (`413`), NUL-byte rejection (`400`), 64-subscriber SSE cap with transition `event: alert` broadcasts, `GET /metrics` Prometheus exposition, `SIGTERM` graceful shutdown, and `CSP frame-ancestors` for Studio embedding.
   - Operational `diagnostics.py` powers 9-point `doctor` self-checks and repeatable `benchmark` latency/RSS measurements.

---

## REST, SSE & Observability API (`127.0.0.1:8192`)

| Method & Route | Description |
|---|---|
| `GET`/`HEAD /health` | Daemon health, version, mode, thresholds, scan count, SSE subscribers, watcher error telemetry |
| `GET`/`HEAD /metrics` | Prometheus / OpenMetrics `0.0.4` telemetry exposition (sessions, decisions, scan ms, cache ratio, RSS, bridges, alerts) |
| `GET /api/overview` | Unified live snapshot: sessions, monitor metrics, Hermes profile breakdown, timeline summary, handoffs, fleet hygiene, bots, policy, ledger |
| `GET /api/sessions?runtime=all\|agy\|hermes\|muse` | Scan & evaluate live AGY, multi-profile Hermes & Meta Muse Code context windows |
| `GET /api/sessions/<session_id>` | Detailed 5-axis verdict, focus cluster, reasoning & blueprint for one session |
| `GET /api/replay/<session_id>` | Chronological Schmitt-Trigger step-by-step replay returning `first_incubating`, exact `tipping_point`, and checkpoint timeline |
| `GET /api/timeline?runtime=...` | Rolling Compaction Horizon burn sparklines, burn velocity (`tok/min`), and compaction ETA |
| `GET /api/alerts?limit=30&severity=...` | Bounded transition alert ring buffer (`PRE_COMPACTION_RESCUE` crossings & `FORGE_BOT`/`EVOLVE_BOT` promotions) + webhook delivery stats |
| `POST /api/alerts/clear` | Acknowledge and clear buffered transition alerts |
| `POST /api/alerts/test-webhook` | Send a signed `WEBHOOK_TEST` probe to the configured or supplied local/LAN/Tailscale webhook URL |
| `GET /api/analytics` | Live equilibrium effectiveness (over-bot block rate, operator precision, runtime & archetype distribution) |
| `GET /api/peers?refresh=1` | Multi-host Tailscale/LAN peer fleet aggregation across local node + up to 8 configured sovereign peer daemons |
| `POST /api/peers/probe` | Validate (SSRF & DNS-rebinding guarded) and live-probe a candidate sovereign peer URL |
| `GET /api/handoffs` | Active multi-runtime handoff clusters enriched with Chronicle Vault (`:8161`) continuity warnings |
| `GET /api/continuity/project?q=...&project=...` | TTL-cached Chronicle Vault continuity recall with graceful offline fallback |
| `POST /api/simulate/session` | Interactive non-destructive What-If 5-axis simulator with full axis breakdown & Schmitt-Trigger trace |
| `POST /api/simulate/sweep` | 19-point (`5%..95%`) context-fill tipping curve + 7-point (`0.55..0.85`) spawn-gate sensitivity sweep |
| `POST /api/evaluate` | Evaluate any synthetic or replayed trajectory payload |
| `GET /api/calibration` | Run deterministic 9-scenario Over-Bot / Under-Bot / Muse / Handoff mathematical proof suite |
| `GET /api/doctor?bridges=1` | Run 9-point operational self-diagnostic across runtime, locks, AGY/Hermes/Muse, proofs, bridges & CLI parity |
| `GET /api/bots` | Unified local + Zoth Bot OS (`:8190`) bot registry |
| `GET /api/bots/<id>/detail` | Full Bot Work Dossier: git branch/commits, touched files, workspace media artifacts, linked sessions & lifecycle events |
| `GET /api/bots/<id>/media?file=...` | Workspace-confined media preview endpoint (rejects traversal/symlinks; serves SVG with `Content-Security-Policy: sandbox`) |
| `GET /api/bots/deleted` | Soft-deleted bots currently in Trash with 1-click restore metadata |
| `GET /api/bots/activity?action=...&bot_id=...` | Filterable global bot lifecycle & auto-routing activity feed (`MADE`, `UPDATED`, `EVOLVED`, `ROUTED`, `DELETED`, `RESTORED`, `MERGED`) |
| `POST /api/bots/create` | Create a custom specialist bot from the Bot Builder (with Workspace Auto-Harvest) & sync to Zoth Bot OS (`:8190`) |
| `POST /api/bots/<id>/update` | Edit an existing bot's identity, prompt, memories, guardrails, engine, or commands & sync to `:8190` |
| `POST /api/bots/<id>/delete` | Soft-delete a bot to Trash (or permanently purge with `hard_delete: true`); supports Empty Trash bulk cleanup |
| `POST /api/bots/<id>/restore` | Restore a soft-deleted bot from Trash and re-sync to Zoth Bot OS |
| `Bot Export / Import / Clone` | Portable per-bot JSON export, validated import, and 1-click bot cloning (`zoth-autobot bot-export` / `bot-import` / `bot-clone` + Tab 03 controls) |
| `GET /api/workspaces` | List valid confined local project repositories and run Workspace Auto-Harvest for the Custom Bot Builder |
| `GET /api/integrations` / `POST /api/integrations/install` | Check or non-destructively wire native AutoBot MCP + skills/rules across AGY, Hermes (+ profiles) & Meta Muse Code |
| `POST /api/route` | Auto-detect `USE_EXISTING_BOT`, `EVOLVE_EXISTING_BOT`, `FORGE_NEW_BOT`, or `NO_BOT_NEEDED` with injectable bot context |
| `POST /api/backfill` | Cluster historical AGY + multi-profile Hermes + Meta Muse Code sessions by project (dry-run preview or `--apply` batch forge/evolve) |
| `GET /api/fleet/audit` | Fleet health score (`0–100`), duplicate pair detection, and dormant bot audit |
| `POST /api/fleet/merge` | Safely consolidate overlapping bots, migrating remote memories before deleting absorbed duplicate |
| `GET /api/export/blueprint/<id>?format=md\|json` | Download fence-safe Markdown or JSON blueprint (`Content-Disposition: attachment`) |
| `GET /api/handoff-brief/<id>?format=json\|md` | Compile secret-redacted, prompt-injection-sanitized Context Handoff Brief (JSON or downloadable Markdown + Vault continuity) |
| `GET /api/state/export` | Download portable `zoth-autobot-state/v1` JSON backup (policy, calibration, snoozes, local bots, ledger tail) |
| `POST /api/state/import` | Validate and atomically restore a portable state backup bundle |
| `POST /api/forge` | Forge or evolve a bot with Vault continuity guardrails and non-destructive Zoth Bot OS sync |
| `POST /api/feedback` | Submit `dismiss_overbot`, `force_underbot`, `approve`, `snooze`, `unsnooze`, or `reset_calibration` |
| `GET`/`POST /api/policy` | Read or atomically patch operating mode, thresholds, dwell ticks, subagent suppression & budget |
| `GET /api/ledger?type=...&limit=...` | Tail-read and filter immutable decision & calibration audit ledger |
| `GET /api/events` | Real-time SSE stream (`ready`, `scan`, `alert`; `64` max subscribers, clean eviction sentinel) |

---

## ZothOS CLI & 18-Tool MCP Server

```bash
# Manage systemd user daemon
systemctl --user status zoth-autobot.service
systemctl --user restart zoth-autobot.service

# Native AGY, Hermes (+ profiles) & Meta Muse Code integration, auto-routing & history backfill
zoth-autobot integrate --apply --table
zoth-autobot backfill --days 180 --require-workspace --table
zoth-autobot backfill --days 180 --require-workspace --apply --table
zoth-autobot route "Fix WebSocket reconnect in server.py" --cwd ~/NullAITech/zoth-autobot --runtime agy --table
zoth-autobot bot-detail zoth-autobot
zoth-autobot bot-activity --table
zoth-autobot bot-export zoth-autobot --out zoth-autobot.bot.json
zoth-autobot bot-import zoth-autobot.bot.json
zoth-autobot bot-clone zoth-autobot --name "Zoth AutoBot Staging"
zoth-autobot bot-delete <bot_id> && zoth-autobot bot-restore <bot_id>

# Global CLI (JSON default; pass --table for aligned terminal output or --local for offline execution)
zoth-autobot doctor --table
zoth-autobot benchmark --iterations 3
zoth-autobot scan --table
zoth-autobot timeline --table
zoth-autobot alerts --table
zoth-autobot alerts --test-webhook http://127.0.0.1:9000/hook
zoth-autobot watch --interval 3
zoth-autobot handoffs --table
zoth-autobot continuity emberfall-vr --project emberfall-vr
zoth-autobot replay <session_id>
zoth-autobot sweep --prompt "Compile Quest VR shaders in ~/NullAITech/emberfall-vr" --runtime muse --turns 5 --mutations 5
zoth-autobot simulate --prompt "Compile Quest VR shaders in ~/NullAITech/emberfall-vr" --runtime muse --fill 62 --turns 5 --mutations 5 --handoff
zoth-autobot calibration
zoth-autobot audit
zoth-autobot bots --table
zoth-autobot ledger --type forge --limit 25
zoth-autobot policy copilot        # observe | copilot | autonomous
zoth-autobot forge <session_id>
zoth-autobot export <session_id> md
zoth-autobot brief <session_id> --md  # Ready-to-paste sanitized Context Handoff Brief (--json for JSON)
zoth-autobot backup --out autobot-state.json
zoth-autobot restore autobot-state.json
zoth-autobot metrics               # Prometheus 0.0.4 exposition
zoth-autobot analytics             # Block rate, operator precision, runtime & archetype breakdown
zoth-autobot peers --table         # Multi-host Tailscale/LAN peer fleet summary (--probe URL)
zoth-autobot mcp                   # JSON-RPC 2.0 stdio MCP server (18 tools)
zoth-autobot open                  # Open http://127.0.0.1:8192
```

**Exposed MCP Stdio Tools (`zoth-autobot mcp` — 18 Tools):**
`autobot_scan_windows`, `autobot_handoffs`, `autobot_timeline`, `autobot_simulate_session`, `autobot_evaluate_context`, `autobot_forge_bot`, `autobot_feedback`, `autobot_fleet_audit`, `autobot_calibration_prove`, `autobot_project_continuity`, `autobot_doctor`, `autobot_replay_trajectory`, `autobot_alerts`, `autobot_peer_fleet`, `autobot_handoff_brief`, `autobot_route_bot`, `autobot_bot_studio`, `autobot_backfill_corpus`.

---

## Verification & Test Suite

```bash
# Full automated Python verification suite across all 15 modules
pytest -v --cov=backfill --cov=bot_activity --cov=bridge --cov=cli --cov=context_monitor --cov=diagnostics --cov=git_enricher --cov=governor --cov=lifecycle --cov=mcp_server --cov=notify --cov=peers --cov=runtime_integrator --cov=server --cov=synthesizer tests/

# Static byte-compile, flake8 & strict Bandit security check (0 warnings, 0 Medium/High)
python3 -m py_compile *.py tests/*.py && flake8 --select=E9,F63,F7,F82,F401,F841,F811 *.py tests/*.py && bandit -ll *.py

# Zero-dependency Node.js shared browser engine unit tests (14 tests)
node --test tests/test_frontend_engine.mjs

# Headless Chrome CDP interactive E2E smoke test (live :8192 & static offline preview)
node tests/e2e_browser_smoke.mjs --base http://127.0.0.1:8192

# Pre-deployment guardrail audit (8/8 checks)
zoth-scaffold audit . --json
```

---

Engineered by **Neal Frazier Tech** ([@1nc0gn30](https://github.com/1nc0gn30/zoth-autobot)) · [NullAI Platform](https://nullai.tech) · 100% Free & Open-Access · [☕ Buy Us a Coffee](https://buy.stripe.com/3cIfZg27PdKo2D64Ocfw40X)
