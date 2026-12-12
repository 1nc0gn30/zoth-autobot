# Zoth AutoBot (`zoth-autobot`) — Engineering Audit & Remediation Roadmap

> **Audit Baseline (`2026-12-11`):** `v2.3.0` uncommitted tree (`11,076` LOC, `26/26` baseline tests, live daemon stale on `v2.2.0`, `zoth-scaffold audit` `7/8`, cold AGY scan `6,327ms`, warm scan `118–242ms`, `governor_state.json` rewritten every 6s, Studio `:3000` iframe blocked by `X-Frame-Options`).
> **Completed Milestone (`v2.4.0`):** All Phases 1–6 remediated and verified (`66/66` pytest passing, `87%` statement coverage across all 9 Python modules, `zoth-scaffold audit` `8/8`, cold AGY scan `902ms` [7× faster], warm AGY scan `2.03ms` [60× faster], full 3-runtime warm scan `8.18ms`, zero idle SSD disk writes, live `:8192` + Studio `/tools/zoth-autobot` Dark & Ivory Light verified via `capture.mjs` + `read_file`).
> **Active Next Wave (`v2.5.0`):** Incremental tail parsing for live growing JSONL (`<2ms` live active-turn updates), extracted shared in-browser JS engine with Node `node:test` parity suite + headless browser E2E interaction tests, `zoth-autobot doctor` & `zoth-autobot benchmark` diagnostics, UI snooze manager & ledger filtering/export, and GitHub CI + `pyproject.toml` + `SECURITY.md` publish readiness.

---

## Executive Audit Summary (v2.4.0 Remediated)

| Layer | P0 Critical | P1 High | P2 Medium | P3 Low | Status |
|---|---:|---:|---:|---:|---|
| **Core Intelligence** (`context_monitor.py`, `governor.py`, `synthesizer.py`) | 2 | 11 | 7 | — | **Resolved (`f109372`, `f49060e`)** |
| **Backend, Bridge, MCP & CLI** (`server.py`, `bridge.py`, `lifecycle.py`, `git_enricher.py`, `mcp_server.py`, `cli.py`) | 2 | 8 | 8 | 3 | **Resolved (`f109372`)** |
| **Frontend, UX, SEO & Studio v2** (`public/*`, `zoth-studio-v2`) | 5 | 7 | 4 | 3 | **Resolved (`f49060e`, Studio `1549245`)** |

---

## Phase 1 — P0 Critical Security, Concurrency & Data-Integrity Remediations (`DONE`)

- [x] **1.1 Eliminate Lost-Update TOCTOU Race & Cross-Process State Corruption** (`bridge.py`, `server.py`, `cli.py`, `mcp_server.py`) — added `_scan_lock`, `fcntl.flock` (`data/.state.lock`), `fsync()`, atomic `update_policy()` & `commit_scan_memory()`, and `persist_state=False` on read-only paths.
- [x] **1.2 Fix Hermes Active-Context ~200× Token Discontinuity & SQLite Resilience** (`context_monitor.py`) — added `PRAGMA table_info` schema introspection, `api_call_count` + batched non-compacted message text normalization, WAL-aware cache keying, `busy_timeout=2000`, stale cache fallback, subagent over-fetch, and real `messages.compacted` counting.
- [x] **1.3 Defeat Indirect Prompt Injection & Secret Leakage in Bot Synthesis** (`synthesizer.py`, `server.py`) — added `sanitize_prompt_fragment()`, secret redaction, non-authoritative telemetry fencing, and Markdown backtick-fence escaping.
- [x] **1.4 Harden CORS, CSRF, Request Framing, `git_enricher` Containment & HTTP Surface** (`server.py`, `git_enricher.py`) — strict `urlparse` CORS + `Vary: Origin`, `POST` CSRF (`415`/`403`), `413`/`400` body validation, `HEAD`, raw & `%00` NUL rejection, `GET /api` `404`, `WORKSPACE_ROOT` confinement, bounded parent `.git` lookup, hardened git flags, single porcelain fork, 256 KiB manifest cap, deep-copy LRU cache.
- [x] **1.5 Unblock Local Studio Iframe & Add Embed/Theme Sync** (`server.py`, `public/app.js`, `zoth-studio-v2`) — `CSP frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000` + `?embed=1&theme=dark|light`.

## Phase 2 — P1 Core Engine: Performance, Governor Math, Monitor Parsers & Synthesizer (`DONE`)

- [x] **2.1 Eliminate 6-Second SSD Disk Churn & Cut Scan Latency 7×–60×** (`governor.py`, `server.py`, `context_monitor.py`) — capped `dwell_ticks`, dirty-checked disk writes (verified identical mtime/inode across idle ticks), `os.scandir()` + `_AGY_DIR_INDEX` + single-pass O(N) stack token set + `read_file` dump isolation (`6,327ms -> 902ms` cold AGY, `2.03ms` warm AGY, `8.18ms` full 3-runtime warm).
- [x] **2.2 Harden 5-Axis Governor Math, Hysteresis, Deduplication & Handoffs** (`governor.py`, `synthesizer.py`, `bridge.py`) — strict `release < incubate < spawn`, hold-band dwell preservation, cross-repo keyword/dedupe isolation, entropy gate on `EVOLVE_BOT`, post-forge idempotency (`_is_memory_covered`), 2-repo 50/50 ambiguity guard, symmetric `[0.55, 0.88]` calibration, active/`<=2h`/sibling-stem/3-tier urgency handoffs.
- [x] **2.3 Harden AGY/Muse Parsers, Noise Filters & Archetype/Model Routing** (`context_monitor.py`, `synthesizer.py`) — fixed `_DOMAIN_RE`, `_PORT_RE`, `_NAMED_PROJECT_RE`, tool-only error/mutation/verify detection, Muse `encrypted_content` + PID verification, lossless first/last/compacted `token_series` downsampling, tokenized entity matching (`swarm`/`middleware` != `war`), expanded extension map, and native Muse / `>160k`–`>200k` model escalation.

## Phase 3 — P1 Backend Infrastructure: SSE, Bridge, Lifecycle, MCP, CLI & Systemd (`DONE`)

- [x] **3.1 SSE & HTTP Server Stability** (`server.py`, `zoth-autobot.service`) — 64-subscriber cap + eviction sentinel, `SIGTERM` graceful shutdown, watcher error telemetry in `/health`, `TimeoutStopSec=10` / `MemoryMax=256M` / `TasksMax=64`.
- [x] **3.2 Zoth Bot OS Bridge, Chronicle Vault Bridge & Lifecycle Hardening** (`bridge.py`, `lifecycle.py`) — non-destructive `EVOLVE_BOT`, safe `consolidate_duplicate_bots()` migrating full remote memories & gating remote `DELETE` on survivor sync success, 4xx non-breaker Vault policy, accurate `check_vault_online()`, in-place Vault guardrail refresh, UUID ledger IDs + tail-read + rotation, UTC-aware naive ISO dates, safe list coercion.
- [x] **3.3 MCP Protocol Compliance & Global CLI / Chroot Synchronization** (`mcp_server.py`, `cli.py`, wrappers) — `ping`, silent notifications, `-32700`/`-32600`, all 10 tools synchronized, `--`-safe CLI hoisting, identical `v2.4.0` wrappers across `~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, and ZothOS chroot.

## Phase 4 — Standalone Frontend UX, Offline Engine, Accessibility & Guardrail 8/8 (`DONE`)

- [x] **4.1 Zero Edit-Wipe SSE, Debounced Simulator & Full In-Browser Offline Engine** (`public/app.js`) — `policyDirty`/`editingBlueprint` guards, `refreshSeq`, debounced `AbortController` simulator, deterministic in-browser 5-axis engine + 9/9 proof suite (`errors: []` on static preview server).
- [x] **4.2 Visual Hierarchy, Accessibility (WCAG AA) & Responsive Polish** (`public/index.html`, `public/styles.css`, `public/app.js`, `public/icon.svg`) — compact above-the-fold sparkline strip, WCAG AA Dark & Ivory Light contrast, 44px mobile touch targets, WAI-ARIA tablist, `:focus-visible`, `prefers-reduced-motion`, FOUC-free boot, Vault guardrails in Inspector & Handoffs.
- [x] **4.3 SEO/AEO, OG Image, Canonical Alignment & `zoth-scaffold audit` 8/8** (`public/*`) — generated `1200×630` `public/og-autobot.png`, unified canonicals, adopted `public/zoth-ui.css`, scored **8/8 (100%)**.

## Phase 5 — Zoth Studio v2 Full Parity (`/tools/zoth-autobot`) (`DONE`)

- [x] **5.1 Fix Documentation Schema, Metadata & Embed Wiring** (`zoth-studio-v2` commit `1549245`) — fixed `toolsDocumentation.js`, bumped `toolsData.js` to `v2.4.0`, added `FAQPage` in `site.js`, wired `?embed=1&theme=` in `RealToolWorkspacePage.jsx`, copied `public/og-autobot.png`.
- [x] **5.2 Upgrade `ZothAutoBotGodModeTool.jsx` & Visual Verification** — rebuilt & synced `/opt/zoth-studio/dist/`; visually verified both unblocked live `:8192` embed iframe AND God-Mode Deck (live simulator, AGY/Hermes/Muse sparklines, `VAULT ONLINE` badge, interactive inspector, 9/9 proofs, 10-tool CLI deck, zero overflow).

## Phase 6 — Comprehensive Test Suite, Benchmarks, Docs & Verification (`DONE`)

- [x] **6.1 Expand Pytest Suite (`26 -> 66` Tests, `87%` Coverage)** (`tests/test_autobot.py`, `tests/test_autobot_v240.py`) — all 9 Python modules at `82%–99%` statement coverage.
- [x] **6.2 Benchmarks, Live Daemon, Visual Loop & Docs Parity** — synchronized `README.md`, `CHANGELOG.md`, `prompts/motion_graphics_showreel.md`, `ROADMAP.md`; live `:8192` healthy on `v2.4.0`.

---

## Wave 2 (`v2.5.0`) — Deep Performance, Frontend Testing, Diagnostics & Packaging

- [ ] **Phase 7 — Offset-Based Incremental Tail Parsing (`context_monitor.py`)**
  - Cache `(ino, byte_offset, head_sig, incremental_accumulator)` for append-only active AGY and Meta Muse Code JSONL streams so live growing transcripts parse newly appended lines in **< 2ms** instead of re-reading 1.8 MB from byte 0 (with automatic full re-parse fallback on truncation, rotation, or inode change).
- [ ] **Phase 8 — Modular Browser Engine + Node.js Unit Test Suite & Interactive CDP E2E Suite**
  - Extract pure browser governor/proof/sanitizer/Markdown logic into shared `public/autobot_engine.js` (loaded by `public/index.html` and imported cleanly by Node.js).
  - Add zero-dependency `node:test` suite (`tests/test_frontend_engine.mjs`) verifying 100% parity with Python 9-scenario calibration proofs, XSS escaping, threshold clamping, and Markdown fence escaping.
  - Add automated interactive headless Chrome E2E verification (`tests/e2e_browser_smoke.mjs`) exercising all 4 tabs, simulator presets/sliders, theme toggle, snooze/unsnooze, and blueprint editor with zero console/page errors.
- [ ] **Phase 9 — Operational Diagnostics (`doctor` + `benchmark`), Snooze UI & Ledger Filter/Export**
  - Implement `diagnostics.py` powering `GET /api/doctor`, `zoth-autobot doctor`, `zoth-autobot benchmark`, and 11th MCP tool `autobot_doctor` (verifying daemon health, `data/` lockability, AGY/Hermes/Muse source health, Bot OS `:8190` + Vault `:8161` bridges, 9/9 proofs, CLI/chroot parity, cold/warm/incremental latencies, and RSS memory).
  - Add ledger query filtering (`GET /api/ledger?limit=...&type=...`), CSV/JSON audit ledger export, and 1-click **Snooze / Active Snoozes manager** (`POST /api/feedback` `snooze`/`unsnooze`) in the standalone UI (Tab 01 Inspector + Tab 04 Policy/Ledger).
- [ ] **Phase 10 — Repository Packaging, CI Workflow, Security Policy & Final Publish Gate**
  - Add `pyproject.toml`, `.github/workflows/ci.yml` (Python `pytest` + Node `node --test` + `py_compile` + HTML/guardrail check), `SECURITY.md`, tightened `.gitignore`, full v2.5.0 sync across CLI wrappers, ZothOS chroot, Zoth Studio v2, docs, visual screenshots, and final repo-wide secret scan.
