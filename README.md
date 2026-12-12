# Zoth AutoBot (`zoth-autobot` · v2.3.0)

Context-window-aware **Autonomous Bot Governor** for running **Antigravity (AGY)**, **Hermes**, and **Meta Muse Code** AI agents — engineered to decide **when** to forge, evolve, route, or withhold a specialist bot and **what archetype/identity** that bot should embody.

**Zero over-botting. Zero under-botting. Exact timing before context compaction across all 3 runtimes.**

- **Local Workstation URL:** `http://127.0.0.1:8192`
- **Zoth Studio v2 Route:** `http://127.0.0.1:3000/tools/zoth-autobot`
- **Systemd User Unit:** `~/.config/systemd/user/zoth-autobot.service`
- **Global CLI:** `zoth-autobot` (`~/.local/bin/zoth-autobot`, mirrored in ZothOS chroot) delegating to `cli.py` (`status`, `scan --runtime muse`, `handoffs`, `continuity`, `timeline`, `simulate`, `calibration`, `audit`, `bots`, `forge`, `export`, `mcp`, `--local`, plus `open`/`serve`)
- **MCP Stdio Server:** `mcp_server.py` (JSON-RPC 2.0, 10 tools including `autobot_handoffs`, `autobot_project_continuity`, `autobot_timeline`, `autobot_simulate_session`)
- **Live Bridge Targets:** Two-way integration with **Zoth Bot OS** (`http://127.0.0.1:8190/api/bots` & `/api/autobot/*`) and TTL-cached **Chronicle Vault** recall (`http://127.0.0.1:8161/api/continuity/recall`)

## What's New in v2.3.0

1. **TTL-Cached Chronicle Vault Continuity Recall Bridge (`bridge.py`, `GET /api/continuity/project?q=...`)**:
   - Connects AutoBot directly to Chronicle Vault (`:8161`) with a bounded 45s TTL cache, strict `<= 1.0s` timeout, and 10s offline circuit-breaker backoff so AutoBot remains sub-millisecond and resilient even when `:8161` is offline.
2. **Enriched Cross-Agent Handoffs & Forged/Evolved Bot Guardrails**:
   - Enriches `/api/handoffs` and `/api/overview` handoff clusters with `vault_continuity` (`open_loops_count`, `high_severity_count`, `breakage_warnings`, `warning_lines`) and idempotently injects open continuity guardrails into forged & evolved bot system prompts and pinned memories.

## What's New in v2.2.0

1. **Global CLI Delegation (`~/.local/bin/zoth-autobot` + ZothOS chroot + `cli.py`)**:
   - Cleanly delegates to `cli.py` while keeping `open`, `serve`, and `mcp` shortcuts so global `zoth-autobot` supports `--runtime muse`, `handoffs`, `timeline`, `simulate`, and offline `--local` execution in any flag order.
2. **Rolling Compaction Horizon Timeline & Burn-Rate Sparklines (`GET /api/timeline`)**:
   - Zero-disk-I/O in-memory rolling ring buffer (`deque(maxlen=120)`) preserving ~150× CPU fingerprint-cache efficiency while tracking context fill %, token burn velocity (`tok/min`), and compaction ETA across **AGY**, **Hermes**, and **Meta Muse Code** with live SVG burn-rate sparkline cards in Tab `01 · Live Agent Radar`.
3. **Interactive Live Governor Simulator & What-If Lab (`POST /api/simulate/session`)**:
   - Runs arbitrary session profiles (runtime, fill %, turns, mutations, errors, dwell ticks, recurrence, subagent, compaction reset, cross-agent handoff, live bot dedupe, and non-destructive What-If policy/budget overrides) through the real 5-axis Schmitt-Trigger governor and returns exact per-axis weighted contributions (`G`/`D`/`W`/`F`/`N`), boosts, hysteresis transition trace, and step-by-step decision reasoning.
4. **Enriched Cross-Agent Handoff ETA Telemetry (`governor.py`, `/api/handoffs`)**:
   - Computes `min_eta_minutes`, `min_turns_to_compaction`, `max_burn_tok_per_min`, `urgency`, and `unify_action` per cross-agent handoff cluster for 1-click unification into Shared Project Bots inside Zoth Bot OS (`02 · Project Bots`).

## Earlier v2.1.0 Milestones

1. **Fingerprint-Cached Meta Muse Code Session Monitor (`context_monitor.py`)**:
   - Monitors `~/.local/share/muse/sessions/*/*/*/*/session.jsonl`, `~/.local/share/muse/tui-history.jsonl`, and `~/.local/share/muse/runtime/muse/sessions/*.json` alongside AGY transcripts and Hermes SQLite sessions.
   - Bounded head+tail seeking + substring pre-filtering parses even **1 GB+** Muse session logs in milliseconds while `(mtime_ns, st_size)` fingerprint caching preserves ~150× CPU efficiency.
   - Tracks accurate non-double-counted `muse-spark` / `muse-wonder` context occupancy, microsecond-precision token velocity, compaction drops, Quest/Unity/home-repo focus, and Muse `subagent/` worker trees.
2. **Cross-Agent Handoff & Multi-Runtime Continuity (`governor.py`, `/api/handoffs`)**:
   - Automatically detects when 2+ runtimes (`AGY ↔ Hermes ↔ Muse`) focus on the same project family and elevates shared Project Bot memory synthesis so context never fragments across agents.
3. **Hardened Over-Bot / Under-Bot Calibration & 9-Scenario Proof Suite**:
   - Expands deterministic proof suite to 9 scenarios (including `muse_deep_sprint` & `cross_agent_handoff`) with explicit Over-Bot / Under-Bot / Muse / FP-FN rate breakdown.
   - Enforces strict Schmitt-Trigger ordering (`release < incubate < spawn`) during adaptive operator calibration and tracks per-runtime feedback counters.
   - Reduces daemon disk/network churn via 10s TTL Bot OS cache + dirty-checked state persistence.

1. **Sub-Millisecond Cached Context Window Monitor (`context_monitor.py`)**:
   - Continuously inspects running Antigravity (`~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl`) and Hermes (`~/.hermes/state.db`, read-only with 30s refresh throttle) sessions using `(mtime_ns, st_size)` fingerprint caching (reducing background CPU load ~150×).
   - **Monorepo & Project-Family Clustering**: Unwraps container directories (`hermes-laboratory/hatch` → `hatch`) and unifies sibling product repos (`hatch + hatchvb-api + hatch-admin` → `hatchvb`) so full-stack work across one product strengthens entity gravity instead of triggering false entropy blocks.
   - **Compaction-History & Subagent Awareness**: Detects real token drops (`peak_context_tokens`, `compaction_count`, `compaction_steps`) so post-compaction sessions retain maturity, and flags worker subagents (`is_subagent`) to prevent parallel worker sprawl.
2. **5-Axis Equilibrium Governor (`governor.py`)**:
   - **Entity Gravity & Shannon Focus Concentration ($G$)**: Blocks broad multi-repo surveys (`< 45%` share) and 1-turn general Q&As (`HOLD_OBSERVE`).
   - **Sustained Commitment & Mutation Depth ($D$)**: Weights file edits/builds/deploys 3× over reads and tracks cross-session recurrence.
   - **Context Window Pressure & Pre-Compaction Rescue ($W$)**: Dampens premature `< 4%` contexts, peaks in `15%–68%`, and triggers **Pre-Compaction Rescue** at `>= 68%` effective occupancy or after compaction resets so knowledge is distilled before truncation.
   - **Friction & Specialization Gain ($F$)**: Measures stack density and resolved error pitfalls where isolating a specialist bot prevents repeat loops.
   - **Anti-Bloat Deduplication & Schmitt-Trigger Hysteresis ($N$)**: Deduplicates against all live Zoth Bot OS bots (`ROUTE_EXISTING` / `EVOLVE_BOT` with explicit Memory Diff), enforces dwell confirmations + hourly auto-spawn budgets + cooldowns, and self-calibrates thresholds from `Dismiss (Over-Bot)` and `Force Forge (Under-Bot)` feedback.
3. **Git-Enriched 8-Archetype Synthesizer (`synthesizer.py` + `git_enricher.py`)**:
   - Enriches blueprints with live repo branch, dirty count, manifests (`package.json`, `build.gradle`, `netlify.toml`, `Unity`, `Cargo.toml`), recent commits, and inferred build/test scripts.
   - Classifies *what to be as a bot* across 8 operational archetypes (`Mobile Native Engineer`, `Systems & Daemon Architect`, `Full-Stack Web & Growth Operator`, `Game & Simulation Engineer`, `Security & Sentinel Auditor`, `AI Agent & Memory Orchestrator`, `Content & Distribution Engine`, `Product & Client Operations Lead`).
4. **Fleet Hygiene & Duplicate Consolidation (`lifecycle.py`)**:
   - Computes a `0–100` Fleet Health Score, detects near-duplicate bot pairs and dormant bots, and provides 1-tap `Merge & Dedupe` consolidation synced to Zoth Bot OS `:8190`.
5. **Native MCP Server (`mcp_server.py`)**:
   - Exposes `autobot_scan_windows`, `autobot_evaluate_context`, `autobot_forge_bot`, `autobot_feedback`, `autobot_fleet_audit`, and `autobot_calibration_prove` over JSON-RPC 2.0 stdio.

## REST & SSE API (`127.0.0.1:8192`)

| Method & Route | Description |
|---|---|
| `GET /health` | Daemon health, operating mode, threshold, scan counter |
| `GET /api/overview` | Unified snapshot: live sessions, monitor cache metrics, fleet hygiene, bots, policy, ledger |
| `GET /api/sessions?refresh=1` | Scan & evaluate live AGY + Hermes context windows |
| `GET /api/calibration` | Run 7-scenario Over-Bot / Under-Bot mathematical proof suite |
| `GET /api/fleet/audit` | Run duplicate & dormant sprawl fleet hygiene audit |
| `POST /api/fleet/merge` | Consolidate overlapping bots into one canonical survivor |
| `GET /api/export/blueprint/<id>?format=md\|json` | Export synthesized bot blueprint as Markdown or JSON |
| `POST /api/evaluate` | Evaluate any synthetic or replayed trajectory payload live |
| `POST /api/forge` | Forge or evolve a bot and sync to Zoth Bot OS `:8190` |
| `POST /api/feedback` | Submit `dismiss_overbot`, `force_underbot`, `approve`, `unsnooze`, or `reset_calibration` |
| `GET/POST /api/policy` | Read or update mode, thresholds, dwell ticks, subagent suppression & budget |
| `GET /api/events` | Real-time SSE stream for background watcher updates |

## ZothOS CLI & MCP Commands

```bash
# Manage systemd user daemon
systemctl --user status zoth-autobot.service
systemctl --user restart zoth-autobot.service

# CLI commands
zoth-autobot status
zoth-autobot scan
zoth-autobot calibration
zoth-autobot audit
zoth-autobot bots
zoth-autobot policy copilot
zoth-autobot forge <session_id>
zoth-autobot export <session_id> md
zoth-autobot mcp
zoth-autobot open
```

## Running Tests

```bash
/opt/zothos-ai-env/bin/pytest -v tests/test_autobot.py
```

---

Engineered by **Neal Frazier Tech** ([@1nc0gn30](https://github.com/1nc0gn30/zoth-autobot)) · [NullAI Platform](https://nullai.tech) · 100% Free & Open-Access
