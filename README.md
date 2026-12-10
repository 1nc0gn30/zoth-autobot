# Zoth AutoBot (`zoth-autobot`)

Context-window-aware **Autonomous Bot Governor** for running **Antigravity (AGY)** and **Hermes** AI agents — engineered to decide **when** to forge, evolve, route, or withhold a specialist bot and **what archetype/identity** that bot should embody.

**Zero over-botting. Zero under-botting. Exact timing before context compaction.**

- **Local Workstation URL:** `http://127.0.0.1:8192`
- **Systemd User Unit:** `~/.config/systemd/user/zoth-autobot.service`
- **CLI Binary:** `zoth-autobot` (`~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, ZothOS chroot)
- **Live Bridge Target:** Syncs forged & evolved bots directly into **Zoth Bot OS** (`http://127.0.0.1:8190/api/bots`)

## What It Does

1. **Live Context Window Monitoring (`context_monitor.py`)**:
   - Continuously inspects running Antigravity (`~/.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl`) and Hermes (`~/.hermes/state.db`, read-only) sessions.
   - Measures real `input_tokens + cache_read_tokens` occupancy against model-specific effective compaction ceilings, token burn velocity (`tok/min`), estimated minutes/turns to compaction, file mutations vs passive reads, verified test/build commands, and tool error friction.
2. **5-Axis Equilibrium Governor (`governor.py`)**:
   - **Axis 1 — Entity Gravity & Shannon Focus Concentration**: Computes $1 - H(E)/\log_2(|E|)$ and dominant entity share $p_{\max}$. Multi-repo exploration sweeps with high entropy are blocked (`HOLD_OBSERVE`) so the governor never over-bots during broad surveys.
   - **Axis 2 — Sustained Commitment & Mutation Depth**: Weights real file edits, builds, and deploys 3× over passive reads, plus cross-session recurrence across active agent runs. Ephemeral 1-turn Q&As stay below threshold.
   - **Axis 3 — Context Window Pressure & Compaction Timing**: Dampens immature contexts (`< 4%` fill), peaks in the optimal synthesis window (`15%–68%`), and triggers a **Pre-Compaction Rescue** cliff at `>= 68%` effective context occupancy (or `<= 4` estimated turns left) so institutional memory is distilled before truncation.
   - **Axis 4 — Friction & Specialization Gain**: Measures specialized stack markers and error retries where isolating a specialist bot with explicit guardrails yields the highest ROI.
   - **Axis 5 — Anti-Bloat Deduplication & Schmitt-Trigger Hysteresis**: Checks path, domain, slug, and token similarity against all existing bots in Zoth Bot OS (`:8190/api/bots`). Matches never duplicate — they emit `ROUTE_EXISTING` or `EVOLVE_BOT`. New candidates require consecutive dwell confirmations, respect hourly auto-spawn budgets and cooldowns, and tune thresholds dynamically from `Dismiss (Over-Bot)` and `Force Forge (Under-Bot)` operator feedback.
3. **Dynamic Archetype & Identity Synthesizer (`synthesizer.py`)**:
   - Classifies every focused context window into 8 operational archetypes (`Mobile Native Engineer`, `Systems & Daemon Architect`, `Full-Stack Web & Growth Operator`, `Game & Simulation Engineer`, `Security & Sentinel Auditor`, `AI Agent & Memory Orchestrator`, `Content & Distribution Engine`, `Product & Client Operations Lead`).
   - Synthesizes a tailored system prompt, recommended engine/model, harvested key files, verified command gates, learned pitfalls, and distilled pinned memories.

## REST & SSE API (`127.0.0.1:8192`)

| Method & Route | Description |
|---|---|
| `GET /health` | Daemon health, operating mode, current threshold, scan counter |
| `GET /api/overview` | Unified snapshot: live evaluated sessions, bots, policy, calibration, ledger |
| `GET /api/sessions?refresh=1` | Scan and evaluate live AGY + Hermes context windows |
| `GET /api/calibration` | Run built-in 5-scenario Over-Bot / Under-Bot mathematical proof suite |
| `POST /api/evaluate` | Evaluate any synthetic or replayed trajectory payload live |
| `POST /api/forge` | Forge a new bot or evolve an existing bot and sync to Zoth Bot OS `:8190` |
| `POST /api/feedback` | Submit `dismiss_overbot`, `force_underbot`, `approve`, `unsnooze`, or `reset_calibration` |
| `GET/POST /api/policy` | Read or update mode (`observe` / `copilot` / `autonomous`), thresholds, dwell ticks & budget |
| `GET /api/events` | Real-time Server-Sent Events stream for background watcher updates |

## ZothOS CLI & Systemd Commands

```bash
# Manage background watcher daemon
systemctl --user enable --now zoth-autobot.service
systemctl --user status zoth-autobot.service

# CLI commands
zoth-autobot status
zoth-autobot scan
zoth-autobot calibration
zoth-autobot bots
zoth-autobot policy copilot
zoth-autobot forge <session_id>
zoth-autobot ledger
zoth-autobot open
```

## Running Tests

```bash
/opt/zothos-ai-env/bin/pytest -v tests/test_autobot.py
```

---

Engineered by **Neal Frazier Tech** ([@1nc0gn30](https://github.com/1nc0gn30/zoth-autobot)) · [NullAI Platform](https://nullai.tech) · 100% Free & Open-Access
