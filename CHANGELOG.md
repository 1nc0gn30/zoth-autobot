# Changelog — Zoth AutoBot (`zoth-autobot`)

All notable changes to `zoth-autobot` are documented in this file.

## [4.3.0] — 2026-12-14

### OpenAPI 3.1 Spec Endpoint, `/api/windows` Alias, Standard MCP Tool Annotations, 10-Check Doctor & `showcase`/`openapi` CLI
- **Eliminated Observed `/api/windows` 404 (`server.py`)**:
  - Added official `GET`/`HEAD /api/windows` (supporting `?runtime=...&refresh=1`) and `GET`/`HEAD /api/windows/<id>` aliases mirroring `/api/sessions` and `/api/sessions/<id>` so MCP/HTTP callers mapping `autobot_scan_windows` -> `/api/windows` resolve with zero 404s.
- **Zero-Dependency OpenAPI 3.1.0 Specification (`server.py`, `cli.py`)**:
  - Added `build_openapi_spec()` and `GET`/`HEAD /api/openapi.json` documenting all 56 live REST, SSE, media, and observability routes with safe `Host` header validation and reusable component schemas.
  - Added `zoth-autobot openapi [--out FILE] [--table]` supporting both live daemon and offline `--local` modes.
- **Standard MCP Tool Annotations Across All 18 Tools (`mcp_server.py`)**:
  - Added standard Model Context Protocol `annotations` (`title`, `readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) to every one of the 18 tools in `TOOLS` (14 pure read-only local tools + 4 accurately classified state-mutating tools), enabling safe read-only auto-approval in AGY, Hermes, Claude Desktop, and Cursor.
- **10th Operational Doctor Check & `showcase` CLI (`diagnostics.py`, `cli.py`)**:
  - Added 10th self-diagnostic check **`Multi-Runtime MCP & Skill Hooks`** (`runtime_integrations`) to `run_doctor()` probing AGY, Hermes (with profile count breakdown), and Meta Muse Code integration readiness (`PASS` when all runtimes ready, non-fatal `WARN` otherwise).
  - Added `zoth-autobot showcase [--table] [--open]` enumerating the local `/showcase` URL and verified `public/media/` & `docs/media/` assets with byte sizes.
- **Verification (`tests/test_autobot_v430.py`)**:
  - Added dedicated `v4.3.0` test suite verifying `/api/windows` & `/api/windows/<id>` parity, OpenAPI 3.1.0 schema & Host header safety, all 18 MCP tool annotations, 10-check `run_doctor()` (both pending/WARN and fully wired PASS), and `openapi`/`showcase` CLI modes.

## [4.2.0] — 2026-12-13

### 60fps Launch Showreel, Live UI Walkthrough Videos, Standalone `/showcase` Landing Page, Workstation Showreel Modal & HTTP Range Media Streaming
- **Reproducible 60fps Video & Procedural Audio Pipeline (`scripts/media/*`, `docs/media/*`, `public/media/*`)**:
  - Shipped 15.0s 1280×720 60fps H.264 Launch Showreel (`zoth-autobot-showreel.mp4` + inline GitHub autoplay `zoth-autobot-showreel.gif` + `zoth-autobot-showreel-poster.png`) mastered with pure-Python `-14.0 LUFS` procedural stereo audio.
  - Shipped live Chrome CDP UI walkthrough captures for Tab 03 Bot Fleet Studio & Auto-Route Probe (`demo-fleet-studio.mp4`/`.gif`) and Tab 01–02 Live Agent Radar, Ivory Light Mode & 9/9 Proof Lab (`demo-live-radar-lab.mp4`/`.gif`), plus 5 high-resolution UI screenshots (`shot-*.png`).
- **Standalone Product Showcase Page (`public/showcase.html`, `/showcase`)**:
  - Added self-contained Obsidian Dark & Editorial Ivory Light showcase landing page with autoplaying muted hero showreel + 1-click unmute/restart (`-14 LUFS`), verified telemetry strip (`76` synced bots, `100/100` fleet health, `18` MCP tools, `3/3` runtimes ready, `0` external deps, `~45ms` overview), 2-column live UI walkthrough video cards, interactive AGY/Hermes/Muse/CLI quickstart tabs with 1-click Copy, 5-axis architecture breakdown, full JSON-LD `@graph` (`SoftwareApplication` + `FAQPage`), and OpenGraph/Twitter meta tags.
- **Workstation Showreel Modal & HTTP `Range` Streaming (`public/index.html`, `public/app.js`, `public/styles.css`, `server.py`, `netlify.toml`)**:
  - Added `▶ Showreel` trigger button, `Showcase ↗` link, and accessible `#showreel-modal` dialog with 3 clip tabs (`15s Launch Showreel`, `Bot Fleet Studio Walkthrough`, `Radar & Calibration Lab`), unmuted playback on click, and Escape/backdrop/close reset.
  - Upgraded `server.py` with `/showcase` routing, strict `404` JSON responses on missing `/media/*` assets, and RFC 9110 `Accept-Ranges: bytes` / `206 Partial Content` / `416` media seeking, mirrored in `netlify.toml` redirects and media caching headers.
- **Flagship Video-Powered `README.md` & Release Parity**:
  - Upgraded `README.md` with inline hero GIF + full MP4/showcase links, walkthrough video embeds, 5-panel visual screenshot gallery, and live observed CLI outputs (`route`, `integrate`, `backfill`, `doctor`).
  - Added pytest coverage for `/showcase`, `/media/*.mp4` full/partial `206` byte ranges, `416` invalid ranges, and `404` missing media handling.

## [4.1.0] — 2026-12-13

### Workspace Auto-Harvest, Bot Export/Import/Clone, Compact Table & Pagination, Empty Trash, Architecture Docs & Studio Live Auto-Route
- **Bot Fleet Studio Scale & Portability (`v4.1.0`)**:
  - **Workspace Auto-Harvest:** One-click confined local repository inspection inside the Custom Bot Builder pre-filling archetype, manifests, branch metadata, verified build/test commands, and pinned memories.
  - **Bot Export / Import / Clone:** Portable per-bot JSON export (`zoth-autobot bot-export`), validated import (`zoth-autobot bot-import`), and 1-click clone (`zoth-autobot bot-clone`) synced cleanly to Zoth Bot OS (`:8190`) and tracked in the Bot Activity Feed.
  - **Compact Table & Pagination:** Toggleable Card / Compact Table fleet layout with pagination controls in Tab 03 (`/?tab=fleet`) for fast scanning and bulk management across large synced fleets (`76+` bots).
  - **Empty Trash:** Safe bulk permanent purge action in Tab 03 Trash alongside individual 1-click Restore.
- **Architecture & Multi-Runtime Integration Documentation (`ARCHITECTURE.md`, `docs/INTEGRATION_GUIDE.md`, `prompts/motion_graphics_showreel.md`)**:
  - Added [`ARCHITECTURE.md`](ARCHITECTURE.md) with GitHub-compatible Mermaid dataflow and auto-routing sequence diagrams, a 5-row Security Boundary Table, and a complete Module Map across all 15 Python modules and 4 core frontend files.
  - Added [`docs/INTEGRATION_GUIDE.md`](docs/INTEGRATION_GUIDE.md) with copy-paste setup & verification steps for Antigravity (AGY), Hermes Agent (main + profiles), Meta Muse Code, safe Corpus Backfill, Bot Fleet Studio Export/Import/Clone, and Tailscale/LAN Peer Federation.
  - Updated [`prompts/motion_graphics_showreel.md`](prompts/motion_graphics_showreel.md) to the `v4.1.0` 15-second launch film storyboard.
- **Zoth Studio v2 Live Auto-Route & Integration Readiness (`zoth-studio-v2`)**:
  - Added **Live Auto-Route & Integration Readiness** card in `ZothAutoBotGodModeTool.jsx` displaying live 3-runtime readiness badges (`AGY`, `Hermes + profiles`, `Meta Muse Code`) plus an inline `POST /api/route` Auto-Route Probe (with deterministic offline fallback) and `bot-export`/`bot-clone` CLI snippets.
  - Synced `v4.1.0` version and metadata across `ZothAutoBotGodModeTool.jsx`, `toolsData.js`, `toolsDocumentation.js`, and `site.js`.

## [4.0.0] — 2026-12-13

### Multi-Runtime Auto-Routing (AGY + Hermes + Muse), Full-History Corpus Backfill, Bot Fleet Studio, Media Gallery & Custom Bot Builder
- **Native Multi-Runtime Integration Hub (`runtime_integrator.py`, `GET /api/integrations`, `POST /api/integrations/install`, `zoth-autobot integrate`)**: Non-destructively registers `zoth-autobot mcp` and installs auto-detection standing rules & skills into **Antigravity (AGY)** (`~/.gemini/config/mcp_config.json`, rules & skills), **Hermes Agent** (`~/.hermes/config.yaml`, `~/.hermes/mcp_servers.json`, all `~/.hermes/profiles/*/config.yaml`, and skills), and **Meta Muse Code** (`~/.config/muse/settings.json` + `~/.config/muse/skills/zoth-autobot/SKILL.md`), with automatic timestamped `.bak` backups and zero third-party YAML/JSON dependencies.
- **Task-to-Bot Auto-Router (`governor.route_prompt_to_bot()`, `POST /api/route`, `zoth-autobot route`, 16th MCP tool `autobot_route_bot`)**: Automatically detects whether an incoming task/workspace in AGY, Hermes, or Meta Muse Code should `USE_EXISTING_BOT` (emitting a ready-to-inject `<ZOTH_AUTOBOT_ACTIVE_BOT>` context block), `EVOLVE_EXISTING_BOT`, `FORGE_NEW_BOT` (with synthesized blueprint), or `NO_BOT_NEEDED` (general Q&A), logging routed usage into the Bot Activity Feed.
- **Full-History Multi-Runtime Corpus Backfill (`backfill.py`, `POST /api/backfill`, `zoth-autobot backfill`, 18th MCP tool `autobot_backfill_corpus`)**: Scans historical AGY conversations, multi-profile Hermes SQLite DBs, and Meta Muse Code sessions, strips subagent/generic noise, clusters sibling product families, evaluates via the 5-axis Governor + Dedupe Shield, respects Trash deletions, and supports dry-run preview plus selective/batch forge & evolve synced live to Zoth Bot OS (`:8190`).
- **Bot Work Dossiers, Media Gallery, Trash/Restore, Activity Feed & Custom Bot Builder (`bot_activity.py`, `bridge.py`, `server.py`, `mcp_server.py`, `public/*`)**:
  - Workspace-confined git commit & touched-file scanner (`scan_workspace_git_activity`), bounded media/artifact scanner (`scan_workspace_media` for images, video, audio, PDFs, APKs, 3D GLB/GLTF), and safe `/api/bots/<id>/media?file=...` endpoint rejecting `..`/symlinks and enforcing `Content-Security-Policy: sandbox` on SVG previews.
  - Full Bot CRUD (`POST /api/bots/create`, `/api/bots/<id>/update`, `/api/bots/<id>/delete`, `/api/bots/<id>/restore`), Trash with 1-click Restore, global Bot Activity Feed (`MADE`, `UPDATED`, `EVOLVED`, `ROUTED`, `DELETED`, `RESTORED`, `MERGED`), and **17th MCP tool `autobot_bot_studio`**.
  - Upgraded Tab 03 (`03 · Bot Fleet Studio & Builder`) with Active Bots + Work/Media Dossier & Lightbox + Inline Editor, Activity Feed, Deleted/Trash, Custom Bot Builder (with local repo picker + auto-harvest), Runtime Integration Hub + Live Auto-Route Tester, and Corpus Backfill console.

## [3.3.0] — 2026-12-12

### 1-Click Sanitized Context Handoff Briefs, Pinned-IP TOCTOU Elimination, Parser Stripe-Locking & Full Frontend/Studio UX Parity
- **Context Handoff Briefs (`synthesizer.py`, `server.py`, `cli.py`, `mcp_server.py`, `public/*`, `zoth-studio-v2`)**: Added `build_handoff_brief()` producing secret-redacted, prompt-injection-sanitized, fence-escaped JSON + ready-to-paste Markdown briefs for transferring active context before compaction or across AGY ↔ Hermes ↔ Meta Muse Code. Exposed via `GET /api/handoff-brief/<session_id>?format=json|md`, `zoth-autobot brief <session_id> [--md|--json] [--no-vault]`, **15th stdio MCP tool `autobot_handoff_brief`**, Tab 01 **`📋 Brief`** button (with offline fallback in `autobot_engine.js`), and Studio **`📋 Copy Handoff Brief`**.
- **TOCTOU-Free Pinned-IP HTTP/HTTPS Connections (`notify.py`, `peers.py`)**: Replaced double-lookup DNS checks with `resolve_sovereign_ip()` + `build_pinned_opener(pinned_ip)` (custom `_PinnedHTTPConnection`/`_PinnedHTTPSConnection` connecting TCP directly to the validated IP while preserving `Host` header and TLS SNI, plus `ProxyHandler({})` and `_NoRedirectHandler`), eliminating DNS-rebinding TOCTOU at the socket layer.
- **Concurrency, Cache Epoch & Parser Hardening (`context_monitor.py`, `bridge.py`, `governor.py`, `server.py`, `cli.py`)**: Added 64-stripe per-file locking + mid-read growth guard (`post_st`) in `parse_agy_transcript()`/`parse_muse_session()`, bounded `_REPO_PATH_RE_CACHE` & dir indexes under `_CACHE_LOCK`, fixed empty-dir skipping in `scan_agy_sessions()`, switched `_load_muse_runtime_meta()` to per-file `(name, mtime_ns, size)` caching, parsed Hermes ISO-8601 timestamps via `_parse_iso_ts()`, decoupled `_FILE_THREAD_LOCK` from HTTP cache `_LOCK` with monotonic `_BOT_OS_EPOCH`/`_VAULT_EPOCH` invalidation guards, unified `governor.canonical_group_slug()` across handoffs and `scan_and_evaluate()`, added atomic `get_session_and_snapshot()`, fixed `watch --json` NDJSON streaming and corrupt `restore` exit `1`.
- **Frontend & Zoth Studio v2 UX Polish (`public/*`, `ZothAutoBotGodModeTool.jsx`)**: Preserved keyboard focus across 6s SSE ticks, invalidated stale replay/peer caches on refresh, added SSE-to-polling fallback & seamless offline↔online reconnect, dynamic `renderTokenCurveSvg` rescue line, mobile sticky nav bar & 44px touch-target specificity fix (`<=768px`), offline `buildOfflineBundle()` dynamic burn/breakdown, and Studio stale-state clearing + toggleable replay + accessibility attributes.

## [3.2.0] — 2026-12-12

### Multi-Host Tailscale/LAN Sovereign Peer Fleet Aggregation & 14th MCP Tool
- **Sovereign Peer Fleet Aggregator (`peers.py`, `governor.py`, `server.py`, `cli.py`)**: Added concurrent `ThreadPoolExecutor` peer fan-out (`GET /api/peers`, `POST /api/peers/probe`, 15s TTL cache, 1 MiB response cap) aggregating up to 8 loopback/RFC-1918/Tailscale (`100.64.0.0/10`, `*.ts.net`) peer Zoth AutoBot daemons alongside the local workstation — strictly reusing SSRF & DNS-rebinding guards with zero cloud egress.
- **Policy, Observability, CLI, MCP & Tab 03 UI (`public/*`, `mcp_server.py`)**: Persisted `peer_urls` cleanly inside `GovernorPolicy` (exported/restored via backup bundles), added `zoth_autobot_peers_configured` & `zoth_autobot_peers_online` to `/metrics`, added `zoth-autobot peers [--table] [--refresh] [--probe URL]`, added 14th stdio MCP tool `autobot_peer_fleet`, and built the Tab 03 **Sovereign Peer Fleet Aggregator** card (live probe, add/remove peers, unified node counts).
- **Verification**: Expanded automated suite to **124 Python tests** (`95%` total statement coverage across all 12 modules; `peers.py` `98%`), `12/12` Node tests, Live + Offline Chrome CDP E2E (`0` errors, `0px` overflow), strict `bandit -ll *.py` (`0` warnings, `0` issues), `zoth-scaffold audit` `8/8`.
- **Adversarial Review Hardening (`notify.py`, `peers.py`, `server.py`, `bridge.py`, `governor.py`, `context_monitor.py`, `cli.py`, `public/*`)**: Blocked HTTP 30x redirect & `ProxyHandler` SSRF bypasses via `SOVEREIGN_OPENER`, unwrapped IPv6 IPv4-mapped metadata (`::ffff:169.254.169.254`) and replaced `.is_private` with explicit sovereign CIDRs, fixed `notify-send` zombie processes + `--` separator, rejected `Infinity`/`NaN` JSON & non-exact `Transfer-Encoding`, quarantined corrupt state files, ensured `consolidate_duplicate_bots` requires 0 failed memory migrations before remote `DELETE`, prevented read-only scans from swallowing transition alerts, fixed Radar/Ledger `.filter-pill` selector collision, restored `--border-strong` borders on Alert Drawer/Replay/Doctor badges, and aligned `renderLedgerCsv` + offline Peer Fleet + Studio `ROUTE_EXISTING` parity.

## [3.1.0] — 2026-12-12

### SSRF-Safe Signed Sovereign Webhooks, Live Muse VR/Unity Project Anchoring, Strict Bandit & 95% Coverage
- **Opt-In Sovereign Alert Delivery (`notify.py`, `governor.py`, `server.py`, `cli.py`, `public/*`)**: Added zero-dependency HMAC-SHA256 signed webhook delivery (`X-Zoth-AutoBot-Signature`) and optional local `notify-send` desktop alerts for `PRE_COMPACTION_RESCUE` / `FORGE_BOT` transitions. Enforces strict SSRF & zero-cloud-egress validation (permitting ONLY loopback, RFC-1918 LAN, Tailscale CGNAT `100.64.0.0/10`, and `*.ts.net` with DNS-rebinding checks; blocking external hosts, `file://`, and `169.254.169.254` metadata IPs). Added `POST /api/alerts/test-webhook`, `zoth-autobot alerts --test-webhook`, Prometheus webhook counters, and Tab 04 delivery controls.
- **Live Muse VR / Unity / Makefile Project Detection (`context_monitor.py`)**: Expanded `_PROJECT_MARKERS` with `Assets`, `apks`, `Makefile`, `Dockerfile`, `docker-compose.yml`, `CMakeLists.txt`, `pubspec.yaml`, and `requirements.txt` — remediating a real Under-Bot false negative on live 213k-token Meta Quest VR sessions (`vr-release-pack`, 100% focus, `game_sim`). Hardened all remaining untrusted JSON/SQLite integer casts via `_safe_nonneg_int()`.
- **Strict Bandit Zero-Warning Security Gate & CI Upgrade (`context_monitor.py`, `.github/workflows/ci.yml`)**: Refactored dynamic SQLite schema projection and denylist checks so strict `bandit -ll *.py` (all confidence levels) exits `0` with **0 warnings and 0 Medium/High issues**.
- **Tablet Header Polish & Keyboard UX (`public/styles.css`, `public/app.js`)**: Eliminated tablet (`820px`) header orphan-button wrapping across Dark & Ivory Light themes (visually verified via Chrome CDP + `read_file`); added `Escape` (dismiss alerts/replay/search) and `a` (toggle alerts drawer) shortcuts.
- **Edge-Case & Soak Verification (`tests/test_autobot_edge_coverage.py`, `tests/test_autobot_v310.py`)**: Expanded suite to **118 Python tests** (**95% statement coverage** across all 11 modules) + 12 Node tests + live/offline Chrome CDP E2E + 200-iteration live multi-runtime soak verification (`-0.15 MB` RSS delta, `p50=23.9ms`, `99.5%` cache hit ratio).

## [3.0.0] — 2026-12-12

### Bandit Security Gate, Live Analytics, Topbar Alert Drawer & Studio Replay Parity
- **Bandit Static Security Gate & CWE-22 CLI Remediation (`cli.py`, `bridge.py`, `context_monitor.py`, `.github/workflows/ci.yml`)**: Enforced strict `http`/`https` URL scheme validation inside `cli._http_call()` (closing a real CWE-22 `file://` vector flagged by Bandit), audited and documented static SQLite/denylist checks so `bandit -ll -ii *.py` exits `0` with **zero Medium/High findings**, and added Bandit to GitHub Actions CI.
- **Live Equilibrium Analytics & Alert Management (`server.py`, `cli.py`, `public/*`)**: Added `GET /api/analytics` + `zoth-autobot analytics` (over-bot block rate %, operator precision %, runtime split, top active archetype) rendered as a 4-card Telemetry Strip in Tab 03; added `POST /api/alerts/clear` and a topbar **`⚡ Alerts (N)`** toggle drawer with one-click `Inspect →` and `Clear All`.
- **Zoth Studio v2 God-Mode Replay & Live Alerts (`zoth-studio-v2`)**: Added one-click `▶ Replay Trajectory` checkpoint chips inside the Studio Selected Inspector and a live `Transition Alerts` card sourced from `/api/alerts`.
- **Verification**: `104/104` Python tests (`92.5%` statement coverage across `5,455` statements), `12/12` Node unit tests, Live + Offline Chrome CDP E2E (`0` errors, `0px` overflow), `zoth-scaffold audit` `8/8`, `bandit` `0` Medium/High.

## [2.9.0] — 2026-12-12

### Transition Alerts, Terminal Table/Watch CLI & 13th MCP Tool
- **Real-Time Equilibrium Transition Alert Buffer & SSE Push (`server.py`, `public/app.js`)**: Added bounded in-memory `deque(maxlen=64)` alert buffer tracking genuine transitions (`PRE_COMPACTION_RESCUE` crossings and `FORGE_BOT`/`EVOLVE_BOT` promotions), wired `GET /api/alerts?limit=...&severity=...`, broadcast `event: alert` on `/api/events` (with live UI toast notifications), and added `zoth_autobot_alerts_buffered` to `/metrics`.
- **Aligned Terminal Table UI (`--table`) & Live `watch` Monitor (`cli.py`)**: Added zero-dependency aligned terminal tables with ASCII occupancy bars (`[######----]`) for `scan`, `doctor`, `timeline`, `alerts`, `bots`, and `handoffs`, plus `zoth-autobot watch [--interval S] [--count N] [--runtime ...]` while keeping JSON output as the strict default.
- **13th Stdio MCP Tool (`mcp_server.py`)**: Added `autobot_alerts` exposing buffered equilibrium transition alerts over JSON-RPC 2.0 stdio.
- **Test & Studio Parity**: Expanded automated suite to **100 Python tests** (`92%` statement coverage across all 10 modules) + **12 Node unit tests** + Live/Offline Chrome CDP E2E; synced Zoth Studio v2 `/tools/zoth-autobot` and all 3 ZothOS CLI wrappers.

## [2.8.0] — 2026-12-12

### 2.4× Cold-Scan Speedup, Fuzz-Hardened Parsers, Radar Search/Sort & Security Suite
- **2.4× Faster Cold Multi-Runtime Scans (`context_monitor.py`)**: Replaced backtracking word-boundary regexes (`_DOMAIN_RE`, `_FILE_EXT_RE`) with literal-dot `memchr`-anchored matchers (`_TLD_DOT_RE`, `_FILE_EXT_RE`), added fast C-level substring guards for `_ERROR_LINE_RE`, `_VERIFY_CMD_RE`, and `_PORT_RE`, switched stack tokenization to `str.translate` + `.split()`, and fixed `read_file` dump detection (`text[:240]`) past AGY's 2-line timestamp header. Cold all-runtimes scan dropped from `2,348ms` to **`988ms`** while boosting live focus signal purity (`72% -> 84%`).
- **Fuzz-Hardened Parsers (`context_monitor.py`)**: Added `_safe_nonneg_int()` guarding all untrusted JSON token/sequence casts in AGY and Meta Muse Code parsers (fixing a `ValueError` crash uncovered by fuzzing).
- **Radar Search/Sort & Browser State Restore (`public/index.html`, `public/app.js`, `public/styles.css`)**: Added Tab 01 session search input (`/` shortcut) + sort selector (`Recent & Live`, `Actionable First`, `Highest Fill %`, `Highest Score`), plus Tab 04 `↑ Restore (.json)` upload completing browser backup/restore.
- **Dedicated Security, Fuzz & 16-Thread Concurrency Suite (`tests/test_autobot_security_fuzz.py`)**: Added adversarial fuzz payloads across all 4 parsers, 10-vector secret/prompt-injection audit, `git_enricher` symlink escape blocking, HTTP traversal & CORS spoof rejection, atomic state-import rollback, and a 16-thread simultaneous HTTP read/write stress test (zero 500s, verified JSON/JSONL integrity).

## [2.7.0] — 2026-12-11

### 2× Faster Muse Indexing, Prometheus `/metrics`, State Backup/Restore & Lab Handoff
- **`os.scandir()` Muse Directory & Runtime Cache (`context_monitor.py`)**: Replaced `pathlib.glob("*/*/*/*/session.jsonl")` with 4-level `os.scandir()` + `_MUSE_DIR_INDEX` and `_MUSE_RUNTIME_CACHE`, cutting warm all-runtimes scan latency across AGY + 8 Hermes DBs + Muse from `15.6ms` to **`7.45ms`** (`298×` faster than cold).
- **Prometheus / OpenMetrics Exposition (`server.py`, `cli.py`)**: Added zero-dependency `GET /metrics` (`text/plain; version=0.0.4`) and `zoth-autobot metrics`.
- **Portable State Backup & Restore (`bridge.py`, `server.py`, `cli.py`)**: Added `export_state_bundle()` / `import_state_bundle()` (`schema: "zoth-autobot-state/v1"`), `GET /api/state/export`, `POST /api/state/import`, and `zoth-autobot backup` / `restore`.
- **UI Upgrades (`public/*`)**: Added `⚗ Lab` live-session-to-simulator handoff + auto-sweep in Tab 01, Hermes multi-profile badges (`extractHermesProfile`), 1-click Tab 04 calibration presets (`Strict 0.76`, `Balanced 0.70`, `Proactive 0.64`), and `↓ Backup State (.json)`.

## [2.6.0] — 2026-12-11

### Multi-Profile Hermes Discovery, Chronological Trajectory Replay & 5%–95% Tipping Curve
- **Multi-Profile Hermes Discovery (`context_monitor.py`, `diagnostics.py`)**: Auto-discovers active `~/.hermes/profiles/*/state.db` databases alongside `~/.hermes/state.db` (`hermes:<profile>:<sid>`, `[<profile>] ` title prefix, `hermes_profiles` breakdown in `/api/overview`).
- **Trajectory Replay & Sensitivity Sweep (`governor.py`, `server.py`, `cli.py`, `mcp_server.py`, `public/*`)**: Added `replay_session_trajectory()` (`GET /api/replay/<id>`, Tab 01 `▶ Replay` drawer persisted across SSE ticks) and `sweep_threshold_sensitivity()` (`POST /api/simulate/sweep`, Tab 02 19-point 5%–95% SVG tipping curve with 68% rescue knee marker), CLI `replay`/`sweep`, and 12th MCP tool `autobot_replay_trajectory`.
- **Coverage Expansion (`tests/test_autobot_v260.py`)**: Grew Python coverage to `92%` across all 10 modules.

## [2.5.0] — 2026-12-11

### Incremental JSONL Tail Parsing, Shared Browser Engine, Operational Doctor & CI Packaging
- **Offset-Based Incremental Tail Parsing (`context_monitor.py`)**: Added `_SignalAccumulator`, `_AGY_INCR_CACHE`, and `_MUSE_INCR_CACHE` (inode + 256-byte head signature + byte offset + partial-line safety + truncation fallback) achieving `48×–134×` speedup (`~0.44–0.65ms`) on live growing 1.2 MB JSONL transcripts.
- **Shared UMD Browser Engine & Automated Frontend Tests (`public/autobot_engine.js`, `tests/test_frontend_engine.mjs`, `tests/e2e_browser_smoke.mjs`)**: Extracted pure JS governor/proof/sanitizer/CSV/Markdown logic with zero-dependency Node unit tests and headless Chrome CDP E2E tests (passing on both live `:8192` and static offline previews).
- **Operational Diagnostics, Snooze & Filtered Ledger (`diagnostics.py`, `server.py`, `cli.py`, `mcp_server.py`, `public/*`)**: Added 9-point `doctor` (`GET /api/doctor`, `zoth-autobot doctor`, 11th MCP tool `autobot_doctor`), repeatable `benchmark` (`zoth-autobot benchmark`), `feedback_type="snooze"`, filtered ledger (`GET /api/ledger?type=...`), and formula-safe CSV/JSON ledger export.
- **Repository Packaging & CI (`pyproject.toml`, `SECURITY.md`, `.github/workflows/ci.yml`)**: Added PEP 621 metadata, vulnerability disclosure policy, and GitHub Actions CI workflow.

## [2.4.0] — 2026-12-11

### Security & Concurrency Hardening
- **Atomic Cross-Process State & Zero Idle SSD Churn (`bridge.py`, `server.py`)**: Added cross-process `fcntl.flock` (`data/.state.lock`), `fsync()`, atomic `.tmp` cleanup, single-flight `AutoBotEngine._scan_lock`, key-scoped `update_policy()` and `commit_scan_memory()`, and `persist_state=False` on read-only CLI/MCP scans.
- **Strict CORS, CSRF & HTTP Request Framing (`server.py`)**: Replaced `.ts.net` substring check with strict `urlparse(origin)` allowlisting + `Vary: Origin`, `POST` CSRF (`415`/`403`), body limit (`413`), malformed JSON `400`, `HEAD` support, raw & `%00` NUL-byte rejection, and unblocked local Studio iframe (`CSP frame-ancestors`).
- **Prompt Injection & Secret Redaction (`synthesizer.py`, `server.py`, `git_enricher.py`)**: Added `sanitize_prompt_fragment()`, secret redaction, non-authoritative telemetry fencing, Markdown fence escaping, and `WORKSPACE_ROOT`-confined git enrichment.
- **Core Parsers, Governor Math & Standalone/Studio Parity**: Fixed Hermes ~200× active-context continuity, 7× AGY scan speedup, non-destructive `EVOLVE_BOT` & fleet consolidation, `8/8` `zoth-scaffold audit`, `1200×630` `og-autobot.png`, and Zoth Studio v2 `/tools/zoth-autobot` parity.

## [2.3.0] — 2026-12-11
- Added TTL-cached Chronicle Vault (`:8161`) continuity recall bridge (`GET /api/continuity/project`), enriched handoff clusters with open-loop warnings, and injected continuity guardrails into forged/evolved bots.

## [2.2.0] — 2026-12-10
- Added rolling Compaction Horizon Timeline (`GET /api/timeline`), Live Governor Simulator (`POST /api/simulate/session`), enriched cross-agent handoff ETA/urgency metrics, and global `zoth-autobot` CLI delegation.

## [2.1.0] — 2026-12-09
- Added fingerprint-cached Meta Muse Code session monitoring, Cross-Agent Handoff detection, and expanded deterministic calibration proof suite to 9 scenarios.

## [2.0.0] — 2026-12-08
- Initial sovereign release: AGY + Hermes context monitor, 5-axis Schmitt-Trigger equilibrium governor, git-enriched 8-archetype synthesizer, fleet hygiene auditor, Zoth Bot OS (`:8190`) bridge, and stdio MCP server.
