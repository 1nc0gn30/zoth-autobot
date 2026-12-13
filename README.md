<div align="center">

# Zoth AutoBot

Context-window governor that decides when to use, evolve, forge, or withhold a project bot across Antigravity, Hermes, and Muse.

[![Zoth AutoBot CI](https://github.com/1nc0gn30/zoth-autobot/actions/workflows/ci.yml/badge.svg)](https://github.com/1nc0gn30/zoth-autobot/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v4.1.0-D4AF37?style=flat-square)
![Python](https://img.shields.io/badge/python-3.10%2B%20stdlib%20only-34D399?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-A78BFA?style=flat-square)

![Zoth AutoBot Control Surface Preview](public/og-autobot.png)

| Warm scan | Live tail update | MCP tools | Third-party deps |
| --- | --- | --- | --- |
| `<8 ms` | `0.37 ms` | 18 | 0 |

</div>

**Documentation:** [Architecture Reference (`ARCHITECTURE.md`)](ARCHITECTURE.md) · [Multi-Runtime Integration Guide (`docs/INTEGRATION_GUIDE.md`)](docs/INTEGRATION_GUIDE.md) · [Changelog (`CHANGELOG.md`)](CHANGELOG.md) · [Engineering Roadmap (`ROADMAP.md`)](ROADMAP.md) · [Security Policy (`SECURITY.md`)](SECURITY.md)

## 30-Second Quickstart

```bash
git clone https://github.com/1nc0gn30/zoth-autobot.git
cd zoth-autobot

# 1. Start the Control Surface + SSE daemon on http://127.0.0.1:8192
python3 server.py

# 2. Run self-diagnostics and the 9-scenario equilibrium proof suite
python3 cli.py --local doctor --table
python3 cli.py --local calibration

# 3. Wire MCP + routing rules/skills into AGY, Hermes (+ all profiles), and Muse
python3 cli.py --local integrate --apply --table

# 4. Scan history and synthesize missing project bots (dry-run preview)
python3 cli.py --local backfill --days 180 --require-workspace --table

# 5. Serve the 18-tool JSON-RPC 2.0 stdio server to any MCP client
python3 mcp_server.py
```

## Request Flow

```mermaid
flowchart LR
    AGY["AGY transcripts<br/>transcript.jsonl"] --> MON["context_monitor.py<br/>incremental tail parse"]
    HER["Hermes state.db<br/>main + profiles"] --> MON
    MUS["Muse sessions<br/>session.jsonl"] --> MON
    MON --> GOV["governor.py<br/>5-axis Schmitt-trigger"]
    GOV --> SYN["synthesizer.py<br/>8 archetypes, redaction fence"]
    GOV --> BR["bridge.py<br/>atomic state, fleet, trash"]
    SYN --> SRV["server.py :8192<br/>UI, SSE, metrics"]
    BR --> SRV
    SRV --> CLI["cli.py / zoth-autobot"]
    BR --> MCP["mcp_server.py<br/>18 stdio tools"]
```

## What It Does & How It Works

1. **Multi-runtime context monitor (`context_monitor.py`)**:
   - Reads live **Antigravity (AGY)** (`~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl`), **multi-profile Hermes** (`~/.hermes/state.db` + `~/.hermes/profiles/*/state.db`, read-only with WAL awareness and `messages.compacted` tracking), and **Meta Muse Code** (`~/.local/share/muse/sessions/*/*/*/*/session.jsonl` + `tui-history.jsonl` with PID verification).
   - Uses `os.scandir()` directory indexes, literal-dot anchored matchers, and offset-based incremental JSONL tail parsing: **~988 ms** cold 3-runtime scan (down from `6,327 ms` baseline), **~7.5–8.2 ms** warm scan, **~0.6 ms** live 1.2 MB tail-append parse.
   - Clusters monorepo and sibling product families and flags worker subagents (`is_subagent`) to limit parallel bot sprawl.

2. **5-axis Schmitt-trigger equilibrium governor (`governor.py`)**:
   - **G — Entity Gravity & Shannon Focus:** blocks 1-turn Q&A noise, exact 50/50 2-repo ties, and multi-repo sweeps under `45%` share.
   - **D — Sustained Commitment Depth:** weights file writes, builds, and deploys 3x over reads plus cross-session recurrence.
   - **W — Context Compaction Horizon:** dampens windows under `4%`, peaks in `15%–68%`, and fires **Pre-Compaction Rescue** at `>= 68%` occupancy or post-compaction resets.
   - **F — Friction & Specialization ROI:** measures stack density and resolved tool errors where dedicated guardrails stop repeat loops.
   - **N — Anti-bloat deduplication & hysteresis:** deduplicates against live Zoth Bot OS bots (`ROUTE_EXISTING` / `EVOLVE_BOT` with post-forge idempotency) and enforces `release < incubate < spawn` hysteresis, dwell caps, hourly budgets, cooldowns, and symmetric `[0.55, 0.88]` calibration.
   - Ships trajectory replay plus a deterministic **9-scenario proof suite** (`9/9`, `100%` accuracy, `0%` FP / `0%` FN in `~12 ms`).

3. **Injection-safe 8-archetype synthesizer (`synthesizer.py` + `git_enricher.py`)**:
   - Sanitizes untrusted telemetry (redacts `sk-`, `ghp_`, `AKIA`, `Bearer`, URL credentials, PEM keys; strips ANSI/control characters and backticks; neutralizes override directives) and fences session evidence outside `Operating invariants:`.
   - Enriches workspace repos confined to `WORKSPACE_ROOT` (symlink escape blocking, bounded parent `.git` lookup, single `git status --porcelain=v1 -b` fork) across 8 archetypes: `Mobile Native Engineer`, `Systems & Daemon Architect`, `Full-Stack Web & Growth Operator`, `Game & Simulation Engineer`, `Security & Sentinel Auditor`, `AI Agent & Memory Orchestrator`, `Content & Distribution Engine`, `Product & Client Operations Lead`.

4. **Atomic state, signed webhooks, metrics, and diagnostics (`bridge.py` + `notify.py` + `lifecycle.py` + `diagnostics.py` + `server.py`)**:
   - Cross-process `fcntl.flock` (`data/.state.lock`) + `fsync()` + key-scoped atomic commits remove lost-update races and idle SSD churn.
   - Opt-in alert delivery (`notify.py`): HMAC-SHA256 signed webhooks confined to loopback, RFC-1918 LAN, or Tailscale (`100.64.0.0/10`, `*.ts.net`) with pinned-IP DNS-rebinding guards, per-session cooldown dedup, and optional `notify-send` desktop alerts.
   - Portable state backup/restore (`schema: "zoth-autobot-state/v1"`) with schema validation and atomic rollback on malformed input.
   - Hardened HTTP/SSE daemon: strict `urlparse` CORS allowlist, `POST` CSRF enforcement (`415`/`403`), 2 MB body cap (`413`), NUL-byte rejection (`400`), 64-subscriber SSE cap, `GET /metrics` Prometheus exposition, `SIGTERM` graceful shutdown, and `CSP frame-ancestors` for Studio embedding.

## Surfaces

- **Standalone Workstation:** `http://127.0.0.1:8192` (plus client-side Browser Preview engine for static Netlify deployments)
- **Zoth Studio v2 Route:** `http://127.0.0.1:3000/tools/zoth-autobot` (`?embed=1&theme=dark|light`)
- **Systemd User Unit:** `~/.config/systemd/user/zoth-autobot.service` (`TimeoutStopSec=10`, `MemoryMax=256M`, `TasksMax=64`, `~40 MB` RSS)
- **Global CLI:** `zoth-autobot` (`[project.scripts]` entry point in `pyproject.toml`) with JSON default, `--table` terminal output, `--local` offline mode, and `watch` live monitor
- **MCP Stdio Server:** `mcp_server.py`, JSON-RPC 2.0 over stdio (Model Context Protocol), **18 tools** + `ping`
- **Bot Fleet Studio (Tab 03, `/?tab=fleet`):** compact table with pagination, Bot Work Dossiers (recent git commits, touched files, workspace media gallery with SVG CSP sandbox), filterable activity feed (`MADE/UPDATED/EVOLVED/ROUTED/DELETED/RESTORED/MERGED`), Trash with Restore and Empty Trash, portable Bot Export/Import/Clone, Custom Bot Builder with Workspace Auto-Harvest, and full-history backfill (`backfill.py`)
- **Handoff Briefs:** secret-redacted, injection-sanitized Markdown/JSON briefs (`GET /api/handoff-brief/<id>`, `zoth-autobot brief`, `autobot_handoff_brief`, Tab 01 `Brief` button, offline fallback)
- **Observability & Federation:** `GET /metrics` Prometheus/OpenMetrics, SSE transition alerts (`GET /api/alerts` + `event: alert`), signed alert webhooks (`notify.py`), multi-host peer aggregation (`peers.py`, `GET /api/peers`, up to 8 nodes), state backup/restore
- **Bridges:** Zoth Bot OS (`http://127.0.0.1:8190/api/bots`) sync and TTL-cached continuity recall from Chronicle Vault (`http://127.0.0.1:8161/api/continuity/recall`)

## CLI & API

Global CLI defaults to JSON; add `--table` for aligned terminal output or `--local` for offline execution without the daemon.

| Command | Purpose |
| --- | --- |
| `zoth-autobot status` | Query daemon health (`GET /health` equivalent) |
| `zoth-autobot scan [--runtime all\|agy\|hermes\|muse]` | Scan and evaluate live context windows |
| `zoth-autobot timeline [--runtime ...] [--limit 24]` | Compaction Horizon timeline and burn rate |
| `zoth-autobot handoffs` | Active cross-runtime handoff clusters |
| `zoth-autobot continuity <q> [--project slug]` | Chronicle Vault open loops for a project |
| `zoth-autobot simulate --prompt ... --fill 0.62` | What-If 5-axis run with axis breakdown |
| `zoth-autobot sweep --prompt ... --runtime muse` | 5%–95% fill curve + 0.55–0.85 gate sweep |
| `zoth-autobot replay <session_id>` | Step-by-step trajectory replay |
| `zoth-autobot calibration` | 9-scenario Over-Bot / Under-Bot proof suite |
| `zoth-autobot doctor [--table]` | 9-point operational self-diagnostic |
| `zoth-autobot benchmark [--iterations 3]` | Cold, warm, tail-append, calibration timings |
| `zoth-autobot audit` | Fleet health (`0–100`) + duplicate pairs |
| `zoth-autobot bots [--table]` | Unified local + Zoth Bot OS registry |
| `zoth-autobot bot-detail <bot_id>` | Dossier: commits, files, media, sessions |
| `zoth-autobot bot-activity [--action ...]` | Filterable lifecycle and routing feed |
| `zoth-autobot bot-export <bot_id> [--out file]` | Portable single-bot bundle (`md`/`json`) |
| `zoth-autobot bot-clone <bot_id> --name ...` | Clone prompt, memories, guardrails |
| `zoth-autobot bot-delete <bot_id> [--hard]` | Move to Trash (or purge with `--hard`) |
| `zoth-autobot bot-restore <bot_id>` | Restore from Trash, re-sync to `:8190` |
| `zoth-autobot route "prompt" --cwd ... --runtime agy` | Return `USE_EXISTING_BOT` / `EVOLVE_EXISTING_BOT` / `FORGE_NEW_BOT` / `NO_BOT_NEEDED` |
| `zoth-autobot integrate --apply` | Write MCP + rules/skills into AGY, Hermes, Muse |
| `zoth-autobot backfill --days 180 [--apply]` | Cluster history; forge/evolve with `--apply` |
| `zoth-autobot forge <session_id>` | Forge or evolve a bot from a session |
| `zoth-autobot export <session_id> md` | Fence-safe Markdown/JSON blueprint |
| `zoth-autobot brief <session_id> [--md\|--json]` | Sanitized Context Handoff Brief |
| `zoth-autobot policy copilot` | Show/switch mode: `observe` / `copilot` / `autonomous` |
| `zoth-autobot ledger --type forge --limit 25` | Decision and calibration audit ledger |
| `zoth-autobot alerts [--test-webhook URL]` | Transition alerts + signed webhook probe |
| `zoth-autobot watch --interval 3` | Live terminal monitor with transition alerts |
| `zoth-autobot metrics` | Prometheus `0.0.4` exposition text |
| `zoth-autobot analytics` | Block rate, precision, runtime/archetype split |
| `zoth-autobot peers [--probe URL]` | Peer fleet summary or probe a peer URL |
| `zoth-autobot backup --out state.json` | Export portable state snapshot |
| `zoth-autobot restore state.json` | Validate and atomically restore snapshot |
| `zoth-autobot overview` | Full governor snapshot |
| `zoth-autobot mcp` | Run the stdio MCP server (18 tools) |

REST, SSE, and observability API (`127.0.0.1:8192`, verified against `server.py`):

| Method & Route | Description |
| --- | --- |
| `GET`/`HEAD /health` | Daemon health, version, mode, thresholds, scan count, SSE subscribers |
| `GET`/`HEAD /metrics` | Prometheus / OpenMetrics `0.0.4` telemetry exposition |
| `GET /api/overview` | Sessions, metrics, Hermes profiles, timeline, handoffs, hygiene, bots, policy, ledger |
| `GET /api/sessions?runtime=all\|agy\|hermes\|muse` | Scan and evaluate live context windows |
| `GET /api/sessions/<session_id>` | 5-axis verdict, focus cluster, reasoning, blueprint |
| `GET /api/replay/<session_id>` | Chronological replay with tipping point and checkpoints |
| `GET /api/timeline?runtime=...` | Burn sparklines, velocity (`tok/min`), compaction ETA |
| `GET /api/alerts?limit=30&severity=...` | Transition alert ring buffer + webhook delivery stats |
| `POST /api/alerts/clear` | Acknowledge and clear buffered alerts |
| `POST /api/alerts/test-webhook` | Signed `WEBHOOK_TEST` probe to a local/LAN/Tailscale URL |
| `GET /api/analytics` | Equilibrium data: block rate, precision, runtime/archetype split |
| `GET /api/peers?refresh=1` | Peer fleet aggregation (local + up to 8 peers) |
| `POST /api/peers/probe` | Validate and live-probe a candidate peer URL |
| `GET /api/handoffs` | Handoff clusters with Chronicle Vault continuity warnings |
| `GET /api/continuity/project?q=...&project=...` | TTL-cached Vault recall with offline fallback |
| `POST /api/simulate/session` | What-If 5-axis run with axis breakdown and trigger trace |
| `POST /api/simulate/sweep` | 19-point fill curve + 7-point gate sensitivity sweep |
| `POST /api/evaluate` | Evaluate a synthetic or replayed trajectory payload |
| `GET /api/calibration` | 9-scenario mathematical proof suite |
| `GET /api/doctor?bridges=1` | 9-point self-diagnostic incl. bridges and CLI parity |
| `GET /api/bots` | Unified local + Zoth Bot OS (`:8190`) registry |
| `GET /api/bots/<id>/detail` | Bot Work Dossier: commits, files, media, sessions, events |
| `GET /api/bots/<id>/media?file=...` | Workspace-confined media preview (SVG served sandboxed) |
| `GET /api/bots/deleted` | Trash contents with restore metadata |
| `GET /api/bots/activity?action=...&bot_id=...` | Filterable lifecycle and routing feed |
| `POST /api/bots/create` | Custom bot from Bot Builder, synced to `:8190` |
| `POST /api/bots/<id>/update` | Edit identity, prompt, memories, guardrails, engine |
| `POST /api/bots/<id>/delete` | Soft-delete to Trash (`hard_delete: true` purges) |
| `POST /api/bots/<id>/restore` | Restore from Trash, re-sync to Zoth Bot OS |
| `POST /api/bots/<id>/clone` | Clone a bot into a new slug |
| `POST /api/bots/import` | Validate and import a portable bot bundle |
| `POST /api/bots/trash/empty` | Bulk-purge Trash |
| `GET /api/workspaces` | Confined project repos + Auto-Harvest data |
| `GET /api/workspaces/inspect` | Inspect one workspace for the Bot Builder |
| `GET /api/integrations` / `POST /api/integrations/install` | Check or wire MCP + skills/rules per runtime |
| `POST /api/route` | Auto-detect `USE_EXISTING_BOT` / `EVOLVE_EXISTING_BOT` / `FORGE_NEW_BOT` / `NO_BOT_NEEDED` |
| `POST /api/backfill` | Cluster history (dry-run preview or `--apply` forge/evolve) |
| `GET /api/fleet/audit` | Fleet health score, duplicate pairs, dormant bots |
| `POST /api/fleet/merge` | Consolidate duplicates, migrate memories first |
| `GET /api/export/blueprint/<id>?format=md\|json` | Downloadable fence-safe blueprint |
| `GET /api/handoff-brief/<id>?format=json\|md` | Sanitized Context Handoff Brief + Vault continuity |
| `GET /api/state/export` | Portable `zoth-autobot-state/v1` JSON backup |
| `POST /api/state/import` | Validate and atomically restore a backup |
| `POST /api/forge` | Forge/evolve with Vault guardrails and Bot OS sync |
| `POST /api/feedback` | `dismiss_overbot`, `force_underbot`, `approve`, `snooze`, `unsnooze`, `reset_calibration` |
| `GET`/`POST /api/policy` | Read or atomically patch mode, thresholds, dwell, budgets |
| `GET /api/ledger?type=...&limit=...` | Filterable decision and calibration audit ledger |
| `GET /api/events` | SSE stream (`ready`, `scan`, `alert`; 64 max subscribers) |

## MCP Server

`zoth-autobot mcp` (also `python3 mcp_server.py`) serves the Model Context Protocol as a JSON-RPC 2.0 stdio server with **18 tools**, verified in `mcp_server.py`:

`autobot_scan_windows`, `autobot_handoffs`, `autobot_timeline`, `autobot_simulate_session`, `autobot_evaluate_context`, `autobot_forge_bot`, `autobot_feedback`, `autobot_fleet_audit`, `autobot_calibration_prove`, `autobot_project_continuity`, `autobot_doctor`, `autobot_replay_trajectory`, `autobot_alerts`, `autobot_peer_fleet`, `autobot_handoff_brief`, `autobot_route_bot`, `autobot_bot_studio`, `autobot_backfill_corpus`.

`runtime_integrator.py` registers this server plus routing rules/skills natively in AGY, Hermes (main + all profiles), and Meta Muse Code, so agents resolve `USE_EXISTING_BOT` / `EVOLVE_EXISTING_BOT` / `FORGE_NEW_BOT` / `NO_BOT_NEEDED` without manual lookup. See [`docs/INTEGRATION_GUIDE.md`](docs/INTEGRATION_GUIDE.md).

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

<details>
<summary>Repository map</summary>

```text
zoth-autobot/
├── server.py              # HTTP/SSE daemon (:8192), metrics, Studio embedding
├── cli.py                 # zoth-autobot CLI (JSON default, --table, --local)
├── mcp_server.py          # 18-tool JSON-RPC 2.0 stdio server
├── context_monitor.py     # 3-runtime incremental telemetry ingestion
├── governor.py            # 5-axis Schmitt-trigger equilibrium core
├── synthesizer.py         # 8-archetype fenced bot synthesis
├── bridge.py              # Atomic state, fleet CRUD, trash, export/import/clone
├── bot_activity.py        # Dossiers: commits, files, media, activity feed
├── backfill.py            # Full-history multi-runtime corpus backfill
├── runtime_integrator.py  # MCP + rules/skills wiring for AGY/Hermes/Muse
├── lifecycle.py           # Fleet health, duplicates, consolidation
├── notify.py              # Signed loopback/LAN/Tailscale webhooks
├── peers.py               # Multi-host peer fleet aggregation
├── diagnostics.py         # doctor checks + latency/RSS benchmarks
├── git_enricher.py        # WORKSPACE_ROOT-confined git enrichment
├── public/                # Control Surface (index.html, app.js, styles.css, og-autobot.png)
├── docs/INTEGRATION_GUIDE.md
├── prompts/               # Operator prompt packs
├── tests/                 # pytest suite + Node engine tests + E2E smoke
├── ARCHITECTURE.md CHANGELOG.md ROADMAP.md SECURITY.md CONTRIBUTING.md
├── pyproject.toml         # stdlib-only (dependencies = []), 3 console scripts
└── netlify.toml           # Static preview deploy
```

</details>

---

MIT License — engineered by **Neal Frazier Tech** ([@1nc0gn30](https://github.com/1nc0gn30)) · [NullAI Platform](https://nullai.tech) · 100% Free & Open-Access · [☕ Buy Us a Coffee](https://buy.stripe.com/3cIfZg27PdKo2D64Ocfw40X)
