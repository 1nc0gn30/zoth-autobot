<div align="center">

# Zoth AutoBot (`v4.3.0`)

Context-window governor, multi-runtime auto-router & Bot Fleet Studio deciding when to use, evolve, forge, or withhold a project bot across **Antigravity (AGY)**, **multi-profile Hermes Agent**, and **Meta Muse Code**.

[![Zoth AutoBot CI](https://github.com/1nc0gn30/zoth-autobot/actions/workflows/ci.yml/badge.svg)](https://github.com/1nc0gn30/zoth-autobot/actions/workflows/ci.yml)
![Version](https://img.shields.io/badge/version-v4.3.0-D4AF37?style=flat-square)
![Python](https://img.shields.io/badge/python-3.10%2B%20stdlib%20only-34D399?style=flat-square)
![MCP](https://img.shields.io/badge/MCP-18%20annotated%20tools-60A5FA?style=flat-square)
![OpenAPI](https://img.shields.io/badge/OpenAPI%203.1-56%20routes-F59E0B?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-A78BFA?style=flat-square)

![Zoth AutoBot v4.3.0 15-Second Launch Showreel](docs/media/zoth-autobot-showreel.gif)

| Warm scan | Live tail update | MCP tools | OpenAPI routes | Doctor checks | Third-party deps |
| --- | --- | --- | --- | --- | --- |
| `<8 ms` | `0.37 ms` | 18 (annotated) | 56 | 10/10 | 0 |

</div>

> **▶ Full-Resolution 60fps Launch Showreel (`-14.0 LUFS` Audio):** [`docs/media/zoth-autobot-showreel.mp4`](docs/media/zoth-autobot-showreel.mp4) (`1280×720`, `15.0s`, `2.05 MB`) · **Live Showcase:** [`https://zoth.nullai.tech/autobot`](https://zoth.nullai.tech/autobot) · **Local Showcase:** `http://127.0.0.1:8192/showcase`
> **Live UI & CLI Walkthrough Videos:** [Bot Fleet Studio & Auto-Router (`demo-fleet-studio.mp4`)](docs/media/demo-fleet-studio.mp4) · [Live Agent Radar, Ivory Light & 9/9 Proof Lab (`demo-live-radar-lab.mp4`)](docs/media/demo-live-radar-lab.mp4) · [Handoff Brief, Replay & Bot Builder (`demo-handoff-builder.mp4`)](docs/media/demo-handoff-builder.mp4) · [CLI Terminal Workflow (`demo-cli-terminal.mp4`, `-14.0 LUFS` Audio)](docs/media/demo-cli-terminal.mp4)

**Documentation:** [Architecture Reference (`ARCHITECTURE.md`)](ARCHITECTURE.md) · [Multi-Runtime Integration Guide (`docs/INTEGRATION_GUIDE.md`)](docs/INTEGRATION_GUIDE.md) · [Operator Cookbook & Recipes (`docs/RECIPES.md`)](docs/RECIPES.md) · [Changelog (`CHANGELOG.md`)](CHANGELOG.md) · [Engineering Roadmap (`ROADMAP.md`)](ROADMAP.md) · [Security Policy (`SECURITY.md`)](SECURITY.md)

## 30-Second Quickstart

```bash
git clone https://github.com/1nc0gn30/zoth-autobot.git
cd zoth-autobot

# 1. Start the local Control Surface, /showcase page & SSE daemon on http://127.0.0.1:8192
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
    SYN --> SRV["server.py :8192<br/>UI, /showcase, SSE, Range MP4"]
    BR --> SRV
    SRV --> CLI["cli.py / zoth-autobot"]
    BR --> MCP["mcp_server.py<br/>18 stdio tools"]
```

## Example Videos & Live UI Walkthroughs

### 1. Bot Fleet Studio, Dossier, Media Gallery & Runtime Integration

![Bot Fleet Studio, Work Dossier, Media Gallery & Runtime Integration Walkthrough](docs/media/demo-fleet-studio.gif)

- **Full 60fps MP4:** [`docs/media/demo-fleet-studio.mp4`](docs/media/demo-fleet-studio.mp4) (`10.67s`, `1.27 MB`, H.264)
- **What this walkthrough demonstrates:** Switching across `76` synced bots in Compact Table & paginated card view, opening a Bot Work Dossier (recent git commits, touched files, sandboxed workspace media gallery), verifying `3/3 READY` native runtime hooks, and running a live `POST /api/route` probe returning an injectable `<ZOTH_AUTOBOT_ACTIVE_BOT>` context block.

### 2. Live Agent Radar, Ivory Light Mode & 9/9 Calibration Proof Lab

![Live Agent Radar, Editorial Ivory Light Mode & 9/9 Calibration Proof Lab Walkthrough](docs/media/demo-live-radar-lab.gif)

- **Full 60fps MP4:** [`docs/media/demo-live-radar-lab.mp4`](docs/media/demo-live-radar-lab.mp4) (`9.75s`, `0.78 MB`, H.264)
- **What this walkthrough demonstrates:** Live AGY, Hermes, and Meta Muse Code Compaction Horizon burn sparklines (`68%` rescue gate), toggling between Obsidian Dark and Editorial Ivory Light themes, and executing the deterministic 9-scenario Equilibrium Proof Suite (`9/9`, `0% FP` / `0% FN`) alongside the interactive What-If Governor Simulator.

### 3. Pre-Compaction Handoff Brief, Trajectory Replay & Workspace Auto-Harvest Builder

![Pre-Compaction Handoff Brief, Trajectory Replay & Workspace Auto-Harvest Bot Builder Walkthrough](docs/media/demo-handoff-builder.gif)

- **Full 60fps MP4:** [`docs/media/demo-handoff-builder.mp4`](docs/media/demo-handoff-builder.mp4) (`9.83s`, `1.06 MB`, H.264)
- **What this walkthrough demonstrates:** Selecting a live monitored window in Tab 01 to compile a secret-redacted, prompt-injection-sanitized Context Handoff Brief, stepping through chronological Schmitt-Trigger trajectory replay to inspect the exact tipping point, and opening Tab 03 Custom Bot Builder to run Workspace Auto-Harvest against a local repository.

### 4. Terminal CLI Workflow (`doctor` · `integrate` · `route` · `calibration`)

![Terminal CLI Workflow Demo executing doctor, integrate, route and calibration](docs/media/demo-cli-terminal.gif)

- **Full 60fps MP4 (`-14.0 LUFS` Audio):** [`docs/media/demo-cli-terminal.mp4`](docs/media/demo-cli-terminal.mp4) (`12.00s`, `60fps`, `-14.0 LUFS` AAC stereo audio, `1.17 MB`, H.264)
- **What this walkthrough demonstrates:** Running `zoth-autobot doctor --table` (`10/10 PASS` including Multi-Runtime MCP & Skill Hooks), `zoth-autobot integrate --table` (`3/3 READY` across AGY, 7-profile Hermes & Meta Muse Code), `zoth-autobot route` emitting an injectable `<ZOTH_AUTOBOT_ACTIVE_BOT>` block, and `zoth-autobot calibration` passing `9/9` (`0% FP` / `0% FN`).

### 5. Reproducible Media Pipeline (5 Stages)

Every showreel video, inline GitHub GIF, poster frame, and product screenshot in `docs/media/` and `public/media/` is deterministically reproducible with zero external Python/JS runtime dependencies:

```bash
bash scripts/media/build_all.sh
```

- **Stage 1 (`scripts/media/render_showreel.mjs`):** Drives system Chrome over CDP at 60fps to render the 15-second beat-synced showreel (`1280×720`) and mixes pure-Python procedural stereo SFX mastered to `-14.0 LUFS` AAC + palette-optimized GitHub GIF (`docs/media/zoth-autobot-showreel.{mp4,gif}` + poster).
- **Stage 2 (`scripts/media/capture_demos.mjs`):** Captures Live UI Walkthrough Demos #1–#2 (`demo-fleet-studio`, `demo-live-radar-lab`) and core product screenshots directly against `http://127.0.0.1:8192`.
- **Stage 3 (`scripts/media/capture_handoff_builder.mjs`):** Captures Live UI Walkthrough #3 (`demo-handoff-builder.{mp4,gif}`) plus `shot-handoff-brief.png` and `shot-bot-builder.png`.
- **Stage 4 (`scripts/media/render_cli_demo.mjs`):** Renders the 12-second 60fps animated CLI terminal walkthrough with `-14.0 LUFS` procedural stereo audio (`demo-cli-terminal.{mp4,gif}`).
- **Stage 5 (`scripts/media/build_review_sheet.py`):** Generates beat-aligned visual self-review contact sheets for both `zoth-autobot-showreel.mp4` and `demo-cli-terminal.mp4` to verify every keyframe before publishing.

---

## Visual Screenshot Gallery

| Live Agent Radar (Obsidian Dark) | Calibration Proof Lab & What-If Simulator |
|---|---|
| ![Live Agent Radar in Obsidian Dark showing multi-runtime Compaction Horizon sparklines and 5-axis inspector](docs/media/shot-radar-dark.png) | ![Calibration Lab showing 9/9 mathematical equilibrium proofs and interactive What-If Governor simulator](docs/media/shot-lab-simulator.png) |
| Real-time AGY, multi-profile Hermes & Meta Muse Code streams, burn velocity, and 5-axis Schmitt-Trigger inspector. | Deterministic 9/9 Over-Bot / Under-Bot / Handoff proof suite with live slider-driven sensitivity testing. |

| Bot Fleet Studio (Obsidian Dark) | Bot Fleet Studio (Editorial Ivory Light) |
|---|---|
| ![Bot Fleet Studio in Obsidian Dark displaying synced bots, Compact Table controls and 3-runtime integration cards](docs/media/shot-fleet-studio-dark.png) | ![Bot Fleet Studio in Editorial Ivory Light mode with high-contrast ink typography and warm bronze tokens](docs/media/shot-fleet-studio-light.png) |
| Active fleet pagination, Compact Table toggle, 3/3 Runtime Integration Hub, and inline Auto-Route Probe. | Editorial Ivory Light dual theme (`localStorage['zoth_autobot_theme']`) with high-contrast ink and bronze accents. |

| Pre-Compaction Context Handoff Brief | Custom Bot Builder & Workspace Auto-Harvest |
|---|---|
| ![Context Handoff Brief panel showing secret-redacted objective, verified commands and urgency banner](docs/media/shot-handoff-brief.png) | ![Custom Bot Builder pre-populated via Workspace Auto-Harvest with git branch, commands and starter memories](docs/media/shot-bot-builder.png) |
| Secret-redacted, prompt-injection-sanitized Markdown/JSON handoff brief ready to transfer before compaction. | One-click confined local repository inspection filling archetype, verified test gates, keywords, and pinned memories. |

| Bot Work Dossier, Git Commits & Sandboxed Media Gallery |
|---|
| ![Bot Work Dossier showing git branch commits, touched files, pinned memories and workspace media artifacts](docs/media/shot-bot-dossier.png) |
| Per-bot engineering dossier surfacing live workspace git commits, touched files, verified test commands, and SVG-sandboxed media previews. |

---

## Real CLI Example Outputs

All outputs below were captured directly from `cli.py` against a live local workstation (`AGY` + 7-profile `Hermes` + `Meta Muse Code` + `Zoth Bot OS :8190` + `Chronicle Vault :8161`).

### Auto-Route a Task (`zoth-autobot route`)

```text
$ zoth-autobot route "fix route_prompt_to_bot hysteresis" --cwd ~/NullAITech/zoth-autobot --runtime agy --table
AUTO-ROUTE DECISION: USE_EXISTING_BOT (confidence 0.99)
Runtime : AGY | Workspace: /home/zoth/NullAITech/zoth-autobot
Reason  : exact workspace match (/home/zoth/NullAITech/zoth-autobot); workspace slug matches bot 'zoth-autobot'
Bot     : Zoth AutoBot (zoth-autobot) · /home/zoth/NullAITech/zoth-autobot
--------------------------------------------------------------------------------
<ZOTH_AUTOBOT_ACTIVE_BOT id="zoth-autobot" name="Zoth AutoBot" archetype="Systems & Daemon Architect">
Memory tag: bot:zoth-autobot
Workspace: /home/zoth/NullAITech/zoth-autobot
Domain: https://zoth.nullai.tech/
System directives:
You are the dedicated Systems & Daemon Architect + AI Agent & Memory Orchestrator bot for Zoth AutoBot (memory tag: bot:zoth-autobot).
Primary workspace: /home/zoth/NullAITech/zoth-autobot (branch: main).
Active local ports: :8192, :8190, :3000.
Detected manifests: netlify.toml, python.
Core active files: zoth-autobot/cli.py, zoth-autobot/bridge.py, zoth-autobot/server.py, zoth-autobot/backfill.py, zoth-autobot/governor.py.
Verification gates: pytest | pytest -q tests/.
Operating invariants:
- Never replace live API daemons with static file servers; preserve /health and /api/* contracts.
- Keep CLI wrappers synchronized across ~/.local/bin, /usr/local/bin, and ZothOS chroot.
- [AI Agent & Memory Orchestrator] Measure real token pressure and decision accuracy; avoid brittle keyword-only heuristics.
</ZOTH_AUTOBOT_ACTIVE_BOT>
```

### Native 3-Runtime Integration Status (`zoth-autobot integrate --table`)

```text
$ zoth-autobot integrate --table
MULTI-RUNTIME INTEGRATION STATUS (3/3 READY · Binary: /usr/local/bin/zoth-autobot)
RUNTIME          STATE    MCP   SKILL/RULE   DETAIL
------------------------------------------------------------------------------------------------
Antigravity (AG  READY    OK    OK           /home/zoth/.gemini/config/mcp_config.json
Hermes Agent     READY    OK    OK           profiles 7/7
Meta Muse Code   READY    OK    OK           /home/zoth/.config/muse/settings.json
```

### Full-History Corpus Backfill Dry Run (`zoth-autobot backfill --table`)

```text
$ zoth-autobot backfill --days 180 --require-workspace --table
FULL-HISTORY CORPUS BACKFILL [DRY RUN] — scanned 469 sessions (AGY:200 HERMES:240 MUSE:29) -> 20 projects
SLUG                     ACTION      SCORE  SESS  RUNTIMES         WORKSPACE
----------------------------------------------------------------------------------------------------
world-of-zoth            EVOLVE_BOT   1.00  5     AGY              /home/zoth/world-of-zoth
zoth-autobot             EVOLVE_BOT   1.00  2     AGY              /home/zoth/NullAITech/zoth-autobot
zoth-lattice             EVOLVE_BOT   1.00  2     AGY              .../zoth/NullAITech/zoth-lattice-bot
hatchvb                  EVOLVE_BOT   1.00  1     AGY              /home/zoth/NullAITech/hatchvb-api
zoth-vps-studio-stream   EVOLVE_BOT   0.98  1     AGY              ...NullAITech/zoth-vps-studio-stream
coastalcurb              EVOLVE_BOT   0.96  1     AGY              /home/zoth/NullAITech/vb-bin-butler
hermes-zoth              EVOLVE_BOT   0.91  1     AGY              /home/zoth/NullAITech/hermes-zoth
zoth-stream-studio       ALREADY_CO   1.00  127   AGY+HERMES       ...oth/NullAITech/zoth-stream-studio
```

### 10-Point Operational Self-Diagnostics (`zoth-autobot doctor --table`)

```text
$ zoth-autobot doctor --table
ZOTH AUTOBOT DOCTOR v4.3.0 — HEALTHY (10/10 PASS, 40.55 MB RSS)
STATUS   CHECK                                DETAIL
------------------------------------------------------------------------------------------------
PASS     Python 3 & Stdlib Runtime            Python 3.12.13 (Linux x86_64)
PASS     Atomic State & Lock Hygiene          /home/zoth/NullAITech/zoth-autobot/data writable & locked (mode=copilot, gate=0.70, local_bots=75)
PASS     Antigravity (AGY) Transcripts        /home/zoth/.gemini/antigravity-cli/brain readable (1090 conversation dirs)
PASS     Hermes SQLite State DB               /home/zoth/.hermes/state.db readable (3606 sessions, 67 cols, 7 profiles)
PASS     Meta Muse Code Sessions              /home/zoth/.local/share/muse/sessions readable
PASS     9-Scenario Equilibrium Proof Suite   9/9 passed (100.0%) in 13.15ms
PASS     Zoth Bot OS Bridge (:8190)           Online (76 remote bots)
PASS     Chronicle Vault Bridge (:8161)       Online (continuity guardrails active)
PASS     ZothOS CLI Wrapper Parity            3/3 wrappers byte-identical & executable
PASS     Multi-Runtime MCP & Skill Hooks      3/3 ready (AGY, Hermes 7/7 profiles, Muse)
```

---

## Deployment Surfaces & Integrations

- **Standalone Workstation:** `http://127.0.0.1:8192` (with built-in **`▶ Showreel`** 5-clip video modal + full client-side Browser Preview engine for static Netlify deployments)
- **Standalone Showcase Landing Page:** `http://127.0.0.1:8192/showcase` (and Netlify `/showcase` with HTTP `206 Partial Content` Range streaming for all 5 `/media/*.mp4` videos)
- **Machine-Readable OpenAPI 3.1 Spec:** `GET /api/openapi.json` (and `zoth-autobot openapi`) documenting all **56 routes**, including `/api/windows` aliases for `/api/sessions`
- **Zoth Studio v2 Route:** `http://127.0.0.1:3000/tools/zoth-autobot` (`?embed=1&theme=dark|light` + `ZothAutoBotGodModeTool` with live 3-runtime Integration Readiness badges & inline Auto-Route Probe)
- **Systemd User Unit:** `~/.config/systemd/user/zoth-autobot.service` (`TimeoutStopSec=10`, `MemoryMax=256M`, `TasksMax=64`, `~40 MB` RSS)
- **Global CLI:** `zoth-autobot` (`~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, and ZothOS chroot) with JSON default, `--table` terminal UI, `--local` offline mode, `openapi`, `showcase`, `bot-export`/`bot-import`/`bot-clone`, and `watch` live monitor
- **MCP Stdio Server:** `mcp_server.py` (JSON-RPC 2.0, **18 tools** with standard `annotations` (`readOnlyHint`/`destructiveHint`/`idempotentHint`) + `ping` + strict notification compliance)
- **Multi-Runtime Integration & Auto-Router:** `runtime_integrator.py` + `POST /api/route` / `autobot_route_bot` wire MCP + skills/rules directly into **AGY**, **Hermes (main + all profiles)**, and **Meta Muse Code** so agents automatically detect `USE_EXISTING_BOT` / `EVOLVE_EXISTING_BOT` / `FORGE_NEW_BOT` / `NO_BOT_NEEDED` — see [`docs/INTEGRATION_GUIDE.md`](docs/INTEGRATION_GUIDE.md)
- **Bot Fleet Studio & Full-History Backfill:** Tab 03 (`/?tab=fleet`) exposes Compact Table & Pagination for large synced fleets, Bot Work Dossiers (recent git commits, touched files, inline workspace media gallery with SVG CSP sandbox), filterable Bot Activity Feed (`MADE/UPDATED/EVOLVED/ROUTED/DELETED/RESTORED/MERGED`), Trash with 1-click Restore & Empty Trash, portable Bot Export/Import/Clone, interactive Custom Bot Builder with Workspace Auto-Harvest, and full-history multi-runtime corpus backfill (`backfill.py`)
- **Context Handoff Briefs:** 1-click secret-redacted, prompt-injection-sanitized Markdown/JSON handoff briefs (`GET /api/handoff-brief/<id>`, `zoth-autobot brief`, `autobot_handoff_brief`, Tab 01 `📋 Brief` + offline fallback)
- **Observability & Federation:** Zero-dependency Prometheus/OpenMetrics (`GET /metrics`), SSE transition alerts (`GET /api/alerts` + `event: alert`), TOCTOU-free pinned-IP loopback/LAN/Tailscale signed alert webhooks (`notify.py`, HMAC-SHA256 + optional `notify-send`), multi-host Tailscale/LAN peer fleet aggregation (`peers.py`, `GET /api/peers`, up to 8 nodes), and portable state backup/restore (`zoth-autobot backup` / `restore`)
- **Live Bridges:** Non-destructive sync with **Zoth Bot OS** (`http://127.0.0.1:8190/api/bots`) and TTL-cached continuity recall from **Chronicle Vault** (`http://127.0.0.1:8161/api/continuity/recall`)

---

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

4. **Atomic State, Signed Sovereign Webhooks, Prometheus Metrics & Diagnostics (`bridge.py` + `notify.py` + `lifecycle.py` + `diagnostics.py` + `server.py`)**:
   - Cross-process `fcntl.flock` (`data/.state.lock`) + `fsync()` + key-scoped atomic commits eliminate lost-update TOCTOU races and idle 6-second SSD churn.
   - Opt-in sovereign alert delivery (`notify.py`): HMAC-SHA256 signed webhooks (`X-Zoth-AutoBot-Signature: sha256=...`) strictly confined to loopback, RFC-1918 LAN, or Tailscale (`100.64.0.0/10`, `*.ts.net`) with socket-layer pinned-IP DNS-rebinding elimination (`resolve_sovereign_ip` + `build_pinned_opener`, blocking public internet, proxies, HTTP redirects & `169.254.169.254` cloud metadata), per-session cooldown deduplication, and optional local `notify-send` desktop alerts.
   - Portable state snapshot backup/restore (`schema: "zoth-autobot-state/v1"`) with strict schema validation and atomic rollback on malformed input.
   - Hardened HTTP/SSE daemon with strict `urlparse` CORS allowlist, `POST` CSRF enforcement (`415`/`403`), 2 MB body cap (`413`), NUL-byte rejection (`400`), 64-subscriber SSE cap with transition `event: alert` broadcasts, `GET /metrics` Prometheus exposition, RFC 9110 `Accept-Ranges: bytes` / `206 Partial Content` media streaming, `SIGTERM` graceful shutdown, and `CSP frame-ancestors` for Studio embedding.
   - Operational `diagnostics.py` powers 10-point `doctor` self-checks (including Multi-Runtime MCP & Skill Hooks) and repeatable `benchmark` latency/RSS measurements.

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
| `zoth-autobot doctor [--table]` | 10-point operational self-diagnostic (incl. Multi-Runtime MCP & Skill Hooks) |
| `zoth-autobot openapi [--out file] [--table]` | Output OpenAPI 3.1.0 machine-readable API spec (56 routes) |
| `zoth-autobot showcase [--open] [--table]` | List `/showcase` URL, OpenAPI URL & verified media assets (or open in browser) |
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
|---|---|
| `GET /` & `GET /showcase` | Main multi-pane workstation (`index.html`) and standalone dual-theme video showcase landing page (`showcase.html`) |
| `GET`/`HEAD /media/<file>` | Static showreel/walkthrough media with `Accept-Ranges: bytes`, `206 Partial Content` seeking, `416` range checks & strict `404` JSON on missing paths |
| `GET`/`HEAD /health` | Daemon health, version, mode, thresholds, scan count, SSE subscribers, watcher error telemetry |
| `GET`/`HEAD /metrics` | Prometheus / OpenMetrics `0.0.4` telemetry exposition (sessions, decisions, scan ms, cache ratio, RSS, bridges, alerts) |
| `GET /api/openapi.json` | Machine-readable OpenAPI 3.1.0 specification documenting all 56 HTTP, SSE & media routes |
| `GET /api/overview` | Unified live snapshot: sessions, monitor metrics, Hermes profile breakdown, timeline summary, handoffs, fleet hygiene, bots, policy, ledger |
| `GET /api/sessions` & `GET /api/windows` (`?runtime=all\|agy\|hermes\|muse`) | Scan & evaluate live AGY, multi-profile Hermes & Meta Muse Code context windows (`/api/windows` is the official alias) |
| `GET /api/sessions/<id>` & `GET /api/windows/<id>` | Detailed 5-axis verdict, focus cluster, reasoning & blueprint for one context window |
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
| `GET /api/doctor?bridges=1` | Run 10-point operational self-diagnostic across runtime, locks, AGY/Hermes/Muse, proofs, bridges, CLI parity & Multi-Runtime MCP/Skill Hooks |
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

## MCP Server

`zoth-autobot mcp` (also `python3 mcp_server.py`) serves the Model Context Protocol as a JSON-RPC 2.0 stdio server with **18 annotated tools**, verified in `mcp_server.py`:

`autobot_scan_windows`, `autobot_handoffs`, `autobot_timeline`, `autobot_simulate_session`, `autobot_evaluate_context`, `autobot_forge_bot`, `autobot_feedback`, `autobot_fleet_audit`, `autobot_calibration_prove`, `autobot_project_continuity`, `autobot_doctor`, `autobot_replay_trajectory`, `autobot_alerts`, `autobot_peer_fleet`, `autobot_handoff_brief`, `autobot_route_bot`, `autobot_bot_studio`, `autobot_backfill_corpus`.

Every tool publishes standard MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) so read-only queries (`autobot_scan_windows`, `autobot_timeline`, `autobot_doctor`, `autobot_handoff_brief`, etc.) can be safely auto-approved while mutating tools (`autobot_forge_bot`, `autobot_bot_studio`, `autobot_backfill_corpus`) remain clearly flagged across **AGY**, **Hermes**, **Meta Muse Code**, and **Claude Desktop**.

`runtime_integrator.py` registers this server plus routing rules/skills natively in AGY, Hermes (main + all profiles), and Meta Muse Code, so agents resolve `USE_EXISTING_BOT` / `EVOLVE_EXISTING_BOT` / `FORGE_NEW_BOT` / `NO_BOT_NEEDED` without manual lookup. See [`docs/INTEGRATION_GUIDE.md`](docs/INTEGRATION_GUIDE.md) and [`docs/RECIPES.md`](docs/RECIPES.md).

## Verification & Test Suite

```bash
# Full automated Python verification suite across all 15 modules
pytest -v --cov=backfill --cov=bot_activity --cov=bridge --cov=cli --cov=context_monitor --cov=diagnostics --cov=git_enricher --cov=governor --cov=lifecycle --cov=mcp_server --cov=notify --cov=peers --cov=runtime_integrator --cov=server --cov=synthesizer tests/

# Static byte-compile, flake8 & strict Bandit security check (0 warnings, 0 Medium/High)
python3 -m py_compile *.py tests/*.py && flake8 --select=E9,F63,F7,F82,F401,F841,F811 *.py tests/*.py && bandit -q -ll *.py

# Zero-dependency Node.js shared browser engine unit tests (17 tests)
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
├── server.py              # HTTP/SSE daemon (:8192), OpenAPI 3.1 (56 routes), /showcase, metrics
├── cli.py                 # zoth-autobot CLI (JSON default, --table, --local, openapi, showcase)
├── mcp_server.py          # 18-tool annotated JSON-RPC 2.0 stdio server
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
├── diagnostics.py         # 10-point doctor checks + latency/RSS benchmarks
├── git_enricher.py        # WORKSPACE_ROOT-confined git enrichment
├── public/                # Control Surface (index.html, showcase.html, app.js, styles.css, media/)
├── docs/                  # INTEGRATION_GUIDE.md, RECIPES.md + media/ (5 videos, 7 screenshots)
├── scripts/media/         # 5-stage deterministic 60fps showreel, -14 LUFS audio & CDP demo pipeline
├── prompts/               # Operator prompt packs
├── tests/                 # pytest suite + Node engine tests + E2E smoke
├── ARCHITECTURE.md CHANGELOG.md ROADMAP.md SECURITY.md CONTRIBUTING.md
├── pyproject.toml         # stdlib-only (dependencies = []), 3 console scripts
└── netlify.toml           # Static preview deploy
```

</details>

---

MIT License — engineered by **Neal Frazier Tech** ([@1nc0gn30](https://github.com/1nc0gn30)) · [NullAI Platform](https://nullai.tech) · 100% Free & Open-Access · [☕ Buy Us a Coffee](https://buy.stripe.com/3cIfZg27PdKo2D64Ocfw40X)
