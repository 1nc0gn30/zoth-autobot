# Zoth AutoBot (`zoth-autobot` · v2.0.0)

Context-window-aware **Autonomous Bot Governor** for running **Antigravity (AGY)** and **Hermes** AI agents — engineered to decide **when** to forge, evolve, route, or withhold a specialist bot and **what archetype/identity** that bot should embody.

**Zero over-botting. Zero under-botting. Exact timing before context compaction.**

- **Local Workstation URL:** `http://127.0.0.1:8192`
- **Zoth Studio v2 Route:** `http://127.0.0.1:3000/tools/zoth-autobot`
- **Systemd User Unit:** `~/.config/systemd/user/zoth-autobot.service`
- **CLI Binary:** `zoth-autobot` (`~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, ZothOS chroot)
- **MCP Stdio Server:** `zoth-autobot mcp` (`mcp_server.py`, JSON-RPC 2.0)
- **Live Bridge Target:** Syncs forged & evolved bots directly into **Zoth Bot OS** (`http://127.0.0.1:8190/api/bots`)

## What It Does (v2.0.0)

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
