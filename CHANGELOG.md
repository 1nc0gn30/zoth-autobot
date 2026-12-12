# Changelog — Zoth AutoBot (`zoth-autobot`)

All notable changes to `zoth-autobot` are documented in this file.

## [2.4.0] — 2026-12-11

### Security & Concurrency Hardening
- **Atomic Cross-Process State & Zero Idle SSD Churn (`bridge.py`, `server.py`)**: Added cross-process `fcntl.flock` (`data/.state.lock`), `fsync()`, atomic `.tmp` cleanup, single-flight `AutoBotEngine._scan_lock`, key-scoped `update_policy()` and `commit_scan_memory()`, and `persist_state=False` on read-only CLI/MCP scans. Eliminated lost-update TOCTOU races and 6-second idle disk rewrites.
- **Strict CORS, CSRF & HTTP Request Framing (`server.py`)**: Replaced `.ts.net` substring check with strict `urlparse(origin)` allowlisting (`127.0.0.1`, `localhost`, exact `.ts.net` HTTPS suffix) + `Vary: Origin`. Enforced `Content-Type: application/json` (`415`), `Sec-Fetch-Site: cross-site` / disallowed `Origin` (`403`) on `POST`, 1 MiB body limit (`413`), malformed JSON `400`, `HEAD` support, NUL-byte (raw + `%00`) rejection, and `GET /api` `404`.
- **Prompt Injection & Secret Redaction (`synthesizer.py`, `server.py`)**: Added `sanitize_prompt_fragment()` redacting API keys (`sk-`, `ghp_`, `AKIA`, `Bearer`, URL creds, PEM blocks), stripping ANSI/control chars and backtick fences, neutralizing prompt-injection directives, and fencing untrusted session telemetry outside `Operating invariants:`. Escaped triple backticks inside `render_blueprint_markdown()`.
- **Safe `git_enricher.py`**: Confined git/manifest inspection to `WORKSPACE_ROOT` (with explicit `allow_outside_workspace` opt-in), added bounded parent `.git` discovery (up to 4 levels for monorepos), disabled `fsmonitor`/hooks/prompts (`stdin=DEVNULL`, `GIT_TERMINAL_PROMPT=0`), combined branch+dirty into one `git status --porcelain=v1 -b` fork, capped `package.json` at 256 KiB, and returned deep copies from the 128-entry LRU cache.
- **Unblocked Studio Iframe (`server.py`, `zoth-studio-v2`)**: Replaced loopback `X-Frame-Options: SAMEORIGIN` with `Content-Security-Policy: frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000` and wired `?embed=1&theme=dark|light`.

### Core Engine, Performance & Parsers
- **7×–30× Scan Speedup (`context_monitor.py`)**: Replaced `pathlib` scanning over 1,000+ AGY brain directories with `os.scandir()` + `_AGY_DIR_INDEX`, and replaced 8 multi-pass case-insensitive stack regexes with a single-pass O(N) token set intersection + C-guarded phrase index while isolating raw `read_file` dumps. Cold 12-session AGY scan dropped from `6,327ms` to `~902ms`; warm scan dropped from `118–242ms` to `~2.0ms` (full 3-runtime warm scan `~8.2ms`).
- **Hermes SQLite Continuity & Resilience (`context_monitor.py`)**: Fixed ~200× active-context discontinuity using `api_call_count` + batched non-compacted message text length, full `PRAGMA table_info` schema introspection, URI-safe read-only connections with `busy_timeout=2000`, stale cache fallback on transient lock, subagent over-fetch, and real `messages.compacted = 1` counting.
- **Governor Math, Dedupe & Bridge Safety (`governor.py`, `bridge.py`, `lifecycle.py`)**: Enforced `release < incubate < spawn`, capped `dwell_ticks` and preserved dwell across hysteresis hold band, eliminated high-entropy `EVOLVE_BOT` bypass and post-forge spurious evolution (`_is_memory_covered`), fixed cross-repo dedupe hijacking and 2-repo 50/50 ambiguity, hardened `compute_cross_agent_handoffs()` (active requirement, `<= 2h` gap, cross-runtime sibling stems, 3-tier urgency), made `EVOLVE_BOT` and `consolidate_duplicate_bots()` non-destructive (hydrating full remote memories and gating remote `DELETE` on survivor sync success), stopped Chronicle Vault 4xx responses from tripping the circuit breaker, and fixed `vault_online` reporting when `handoffs == []`.
- **SSE, MCP, CLI & Systemd Hardening (`server.py`, `mcp_server.py`, `cli.py`, `zoth-autobot.service`)**: Added 64-subscriber SSE cap with eviction sentinel, `SIGTERM` graceful shutdown, watcher error telemetry in `/health`, systemd `TimeoutStopSec=10` / `MemoryMax=256M` / `TasksMax=64`, JSON-RPC `ping`/notification/`-32700` compliance across all 10 MCP tools, safe CLI `--` hoisting, and synchronized identical `v2.4.0` wrappers across `~/.local/bin/zoth-autobot`, `/usr/local/bin/zoth-autobot`, and ZothOS chroot.

### Frontend, Accessibility, SEO & Zoth Studio v2 Parity
- **Zero Edit-Wipe UI & 100% In-Browser Offline Preview Engine (`public/app.js`, `public/styles.css`, `public/index.html`)**: Guarded policy and blueprint editors from SSE overwrites, added 450ms debounced sequential refresh + debounced `AbortController` simulator, bundled deterministic in-browser 5-axis Governor + 9/9 proof suite + sample timeline for zero-backend Netlify previews, compacted the above-the-fold timeline, fixed WCAG AA Ivory Light/Obsidian Dark contrast, enforced 44px mobile touch targets, WAI-ARIA tablists, `:focus-visible`, `prefers-reduced-motion`, and generated a `1200×630` `public/og-autobot.png`. Achieved `8/8 (100%)` on `zoth-scaffold audit`.
- **Zoth Studio v2 Route Upgrade (`/tools/zoth-autobot`)**: Upgraded `ZothAutoBotGodModeTool.jsx`, `toolsDocumentation.js`, `toolsData.js`, `site.js` (`FAQPage`), and `RealToolWorkspacePage.jsx` to full `v2.4.0` parity with live + offline 5-axis simulator, AGY/Hermes/Muse sparklines, interactive inspector, 9/9 proof suite, and 10-tool MCP/CLI deck.
- **Test Expansion**: Grew automated suite from `26` to `66` tests covering Hermes SQLite, prompt injection, CORS/CSRF/HTTP framing, concurrency, mock Bot OS/Vault bridges, all 8 archetypes, MCP stdio wire protocol, and CLI (`87%+` total coverage across all 9 Python modules).

## [2.3.0] — 2026-12-11
- Added TTL-cached Chronicle Vault (`:8161`) continuity recall bridge (`GET /api/continuity/project`), enriched handoff clusters with open-loop warnings, and injected continuity guardrails into forged/evolved bots.

## [2.2.0] — 2026-12-10
- Added rolling Compaction Horizon Timeline (`GET /api/timeline`), Live Governor Simulator (`POST /api/simulate/session`), enriched cross-agent handoff ETA/urgency metrics, and global `zoth-autobot` CLI delegation.

## [2.1.0] — 2026-12-09
- Added fingerprint-cached Meta Muse Code session monitoring, Cross-Agent Handoff detection, and expanded deterministic calibration proof suite to 9 scenarios.

## [2.0.0] — 2026-12-08
- Initial sovereign release: AGY + Hermes context monitor, 5-axis Schmitt-Trigger equilibrium governor, git-enriched 8-archetype synthesizer, fleet hygiene auditor, Zoth Bot OS (`:8190`) bridge, and stdio MCP server.
