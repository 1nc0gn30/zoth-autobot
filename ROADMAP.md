# Zoth AutoBot (`zoth-autobot`) — Engineering Audit & Remediation Roadmap

> **Audit Baseline (`2026-12-11`, `ed43142`):** `v2.3.0` uncommitted tree (`26/26` baseline tests, live daemon stale on `v2.2.0`, `zoth-scaffold audit` `7/8`, cold AGY scan `6,327ms`, warm scan `118–242ms`, `governor_state.json` rewritten every 6s, Studio `:3000` iframe blocked by `X-Frame-Options`).
> **Verified Release State (`v3.3.0`):** All 10 Waves (Phases 1–18) completed and verified:
> - **Automated Tests & Security:** `132/132` Python tests (`94%` statement coverage across `6,278` statements in all 12 modules), `14/14` Node.js shared engine unit tests, Live `:8192` + Static Offline Preview Chrome CDP interactive E2E (`0` console errors, `0` page errors, `0px` desktop/tablet/mobile overflow), `py_compile`, `flake8` = 0 warnings, and strict `bandit -ll *.py` = **0 warnings & 0 Medium/High findings**.
> - **Performance & Soak Stability:** Cold 3-runtime + 8-DB multi-profile scan **`516–988ms`** (down from `6,327ms`), warm all-runtimes scan **`4.21–8.4ms`**, live 1.2 MB JSONL incremental tail append **`0.35–0.63ms`** (`49×–134×` speedup), 200-iteration full multi-runtime soak test **`-0.15 MB` RSS delta** (`99.5%` cache hit ratio), 9/9 calibration proofs **`6.3–13ms`** (`100%` accuracy).
> - **Guardrails & Operational Parity:** `zoth-scaffold audit` **`8/8 (100%)`**, `zoth-autobot doctor` **`HEALTHY 9/9 PASS`**, **15 stdio MCP tools**, 1-click sanitized Context Handoff Briefs, Prometheus `/metrics`, TOCTOU-free pinned-IP signed webhooks (`notify.py`), multi-host Tailscale/LAN peer fleet aggregation (`peers.py`), portable backup/restore, CLI `--table`/`watch`/`brief`/`peers`, identical wrappers across `~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, and ZothOS chroot, Zoth Studio v2 `/tools/zoth-autobot` rebuilt & visually verified via `read_file`.

---

## Completed Waves (Phases 1–14)

### Wave 1 (`v2.4.0`) — Security, Concurrency, Core Speedup & Studio Parity (`DONE`)
- [x] **Phase 1 — P0 Security, Concurrency & Data Integrity** (`f109372`): `fcntl.flock` + `fsync()` atomic state, `_scan_lock`, key-scoped `update_policy()`/`commit_scan_memory()`, Hermes ~200× active-context fix + `PRAGMA table_info` + WAL resilience, `sanitize_prompt_fragment()` + secret redaction, strict `urlparse` CORS + `POST` CSRF (`415`/`403`), `WORKSPACE_ROOT` `git_enricher` confinement, unblocked local Studio iframe (`CSP frame-ancestors`).
- [x] **Phase 2 — P1 Core Engine & 7× Scan Speedup** (`f109372`, `f49060e`): zero idle SSD disk writes, `os.scandir()` + `_AGY_DIR_INDEX`, hardened 5-axis Schmitt-Trigger hysteresis (`release < incubate < spawn`), entropy gate on `EVOLVE_BOT`, post-forge idempotency, cross-repo isolation, and active/`<=2h` handoff clustering.
- [x] **Phase 3 — P1 Backend Infrastructure**: 64-subscriber SSE cap + eviction sentinel, `SIGTERM` shutdown, watcher telemetry, non-destructive `EVOLVE_BOT` & fleet consolidation, Vault 4xx non-breaker policy, UUID ledger + tail-read + 5 MiB rotation, systemd resource limits.
- [x] **Phase 4 — Standalone Frontend UX, Offline Engine & `8/8` Guardrails** (`f49060e`): edit-safe SSE refresh, debounced `AbortController` simulator, client-side offline preview engine, WCAG AA Dark & Ivory Light themes, `1200×630` `og-autobot.png`, `zoth-scaffold audit` `8/8`.
- [x] **Phase 5 — Zoth Studio v2 Full Parity** (`zoth-studio-v2` `1549245`): fixed `toolsDocumentation.js`, `toolsData.js`, `site.js` `FAQPage`, `RealToolWorkspacePage.jsx` `?embed=1&theme=`, upgraded `ZothAutoBotGodModeTool.jsx`.
- [x] **Phase 6 — Initial Test Expansion (`26 -> 66` Tests, `87%` Coverage)** (`787b0e2`).

### Wave 2 (`v2.5.0`) — Incremental Tail Parsing, Shared JS Engine, Doctor & CI (`DONE`)
- [x] **Phase 7 — Offset-Based Incremental Tail Parsing** (`c1ff036`): `_SignalAccumulator` + `_AGY_INCR_CACHE` & `_MUSE_INCR_CACHE` (`0.44–0.65ms` live 1.2 MB append parse, partial-line safety, truncation/inode reset).
- [x] **Phase 8 — Shared UMD Browser Engine + Node Unit Tests + Chrome CDP E2E** (`c7abe2d`): `public/autobot_engine.js`, `tests/test_frontend_engine.mjs`, `tests/e2e_browser_smoke.mjs` (live + offline).
- [x] **Phase 9 — Operational `doctor` + `benchmark`, Snooze UI & Filtered Ledger Export** (`c275d9a`): `diagnostics.py`, `GET /api/doctor`, `GET /api/ledger?type=...`, formula-safe CSV/JSON export, inline Snooze form, 11th MCP tool `autobot_doctor`.
- [x] **Phase 10 — Packaging, Security Policy & GitHub Actions CI** (`917686e`): `pyproject.toml`, `SECURITY.md`, `.github/workflows/ci.yml`, tightened `.gitignore`.

### Wave 3 (`v2.6.0`) — Multi-Profile Hermes, Trajectory Replay & Tipping Curve (`DONE`)
- [x] **Phase 11 — Multi-Profile Hermes Discovery, Trajectory Replay & 5%–95% Sensitivity Sweep** (`7e696d5`, `5c5fba7`): auto-discovery of `~/.hermes/profiles/*/state.db`, `replay_session_trajectory()` (`GET /api/replay/<id>`, SSE-persistent Tab 01 `▶ Replay` drawer), `sweep_threshold_sensitivity()` (`POST /api/simulate/sweep`, Tab 02 SVG tipping curve with 68% rescue knee), 12th MCP tool `autobot_replay_trajectory`, and `tests/test_autobot_v260.py` (`86` tests, `92%` coverage).

### Wave 4 (`v2.7.0`) — Muse `os.scandir()` Speedup, Prometheus `/metrics` & Backup/Restore (`DONE`)
- [x] **Phase 12 — Muse Indexing, Observability & Portable Snapshots** (`5243dd5`): 4-level `os.scandir()` + `_MUSE_DIR_INDEX` (`15.6ms -> 7.45ms` warm multi-runtime scan), `GET /metrics` Prometheus `0.0.4` exposition, `zoth-autobot backup`/`restore` (`GET /api/state/export`, `POST /api/state/import`), Tab 01 `⚗ Lab` handoff + Hermes profile badges, Tab 04 calibration presets (`0.76` / `0.70` / `0.64`).

### Wave 5 (`v2.8.0`) — 2.4× Cold Speedup, Fuzz Hardening, Radar Search/Sort & Security Suite (`DONE`)
- [x] **Phase 13 — Anchored Matchers, Parser Fuzz Hardening & 16-Thread Stress Suite** (`1a23610`): literal-dot `memchr`-anchored matchers + `text[:240]` `read_file` dump isolation (`2,348ms -> 988ms` cold scan), `_safe_nonneg_int()` fuzz crash remediation, Tab 01 Search (`/` shortcut) + Sort bar, Tab 04 `↑ Restore (.json)` UI, `tests/test_autobot_security_fuzz.py` (fuzzing, 10-vector secret/injection audit, symlink escape blocking, CORS spoofing, 16-thread HTTP contention).

### Wave 6 (`v2.9.0`) — Transition Alerts SSE, CLI `--table`/`watch` & 13th MCP Tool (`DONE`)
- [x] **Phase 14 — Transition Alert Ring Buffer, Human Terminal UI & Release Sync** (`ae151f3`): bounded `deque(maxlen=64)` alert buffer + `GET /api/alerts` + SSE `event: alert` toast push, zero-dependency `--table` output & `zoth-autobot watch` monitor, 13th MCP tool `autobot_alerts`, Studio v2 sync.

### Wave 7 (`v3.0.0`) — Bandit CWE-22 Hardening, Live Analytics, Alert Drawer & Studio Replay (`DONE`)
- [x] **Phase 15 — Bandit Security Gate, `/api/analytics`, Alert Drawer & Studio Replay**: Closed CWE-22 `file://` URL scheme vector in `cli._http_call()`, added `bandit -ll -ii *.py` to CI (0 Medium/High), added `GET /api/analytics` + `zoth-autobot analytics` + Tab 03 4-card Analytics Strip, added `POST /api/alerts/clear` + topbar `⚡ Alerts` drawer with `Inspect →`, upgraded Zoth Studio v2 `ZothAutoBotGodModeTool.jsx` with live `▶ Replay Trajectory` & `Transition Alerts`, expanded suite to `104/104` Python tests (`92.5%` coverage).

### Wave 8 (`v3.1.0`) — SSRF-Safe Signed Webhooks, Live Muse VR Detection, Strict Bandit & 95% Coverage (`DONE`)
- [x] **Phase 16 — Sovereign Alert Delivery, Live Telemetry Accuracy & 95% Coverage**: Built zero-dependency `notify.py` with strict loopback/RFC-1918/Tailscale SSRF & DNS-rebinding guards, HMAC-SHA256 payload signing, per-session dedupe cooldown, optional `notify-send` alerts, `POST /api/alerts/test-webhook`, `zoth-autobot alerts --test-webhook`, Prometheus webhook counters, and Tab 04 webhook controls. Expanded `_PROJECT_MARKERS` for Unity/Quest/Makefile/Dockerfile projects outside `~/NullAITech`, eliminated all Bandit warnings (`bandit -ll *.py` = 0 warnings, 0 issues), polished Tablet header layout + `Escape`/`a` shortcuts, verified 200-iteration soak test (`-0.15 MB` RSS delta), and reached **118/118 Python tests (`95%` coverage)**.

### Wave 9 (`v3.2.0`) — Multi-Host Tailscale/LAN Sovereign Peer Fleet Aggregation & 14th MCP Tool (`DONE`)
- [x] **Phase 17 — Sovereign Peer Federation (`peers.py`, `GET /api/peers`, `POST /api/peers/probe`, CLI `peers`, `autobot_peer_fleet`, Tab 03 Peer Fleet UI)**: Added concurrent bounded-timeout Tailscale/LAN peer aggregation (max 8 peers, 15s TTL cache, 1 MiB response cap, strict SSRF & DNS-rebinding guards), Prometheus peer gauges, 14th MCP tool `autobot_peer_fleet`, CLI `zoth-autobot peers --table --probe`, Tab 03 Peer Fleet card, and `tests/test_autobot_v320.py` (`peers.py` 97%, total **124/124 Python tests**, `94.4%` coverage).

### Wave 10 (`v3.3.0`) — 1-Click Context Handoff Briefs, Pinned-IP TOCTOU Defense, Stripe-Locked Parsers & UX Parity (`DONE`)
- [x] **Phase 18 — Context Handoff Briefs & Adversarial Deep Hardening**: Shipped `synthesizer.build_handoff_brief()`, `GET /api/handoff-brief/<id>` (`json`/`md`), `zoth-autobot brief`, 15th MCP tool `autobot_handoff_brief`, Tab 01 `📋 Brief` + offline fallback, and Studio `📋 Copy Handoff Brief`. Closed every remaining review finding: socket-layer pinned-IP HTTP/HTTPS connections (`resolve_sovereign_ip` + `build_pinned_opener`), 64-stripe lock + mid-read growth guard in incremental JSONL parsers, Hermes ISO-8601 timestamp parsing, `_FILE_THREAD_LOCK` + `_BOT_OS_EPOCH`/`_VAULT_EPOCH` cache invalidation, unified `canonical_group_slug()`, atomic `get_session_and_snapshot()`, SSE focus preservation + polling fallback, mobile sticky nav + 44px touch targets, and Zoth Studio v2 state/accessibility hardening.

---

## Release & Publishing
- [x] **GitHub Public Release & Tag (`v3.3.0`)**: Published public `1nc0gn30/zoth-autobot` repository with MIT license, `CONTRIBUTING.md`, `SECURITY.md`, Python 3.11/3.12 + Node 22 CI workflow, `v3.3.0` tag, and GitHub Release.
