# Zoth AutoBot (`zoth-autobot` · v4.3.0) — Architecture Reference

This document specifies the internal dataflow, routing sequence, security boundaries, and module layout of `zoth-autobot`, a zero-dependency Python 3.10+ daemon (`127.0.0.1:8192`, 56 OpenAPI 3.1 routes), 18-tool annotated JSON-RPC 2.0 stdio MCP server, ZothOS CLI, and Bot Fleet Studio web surface governing specialist project bots across **Antigravity (AGY)**, **multi-profile Hermes Agent**, and **Meta Muse Code**. For day-to-day CLI/API workflows, see [`docs/RECIPES.md`](docs/RECIPES.md).

---

## 1. End-to-End 3-Runtime Telemetry & Bot Studio Dataflow

```mermaid
flowchart TD
    subgraph RUNTIMES["Local AI Agent Runtimes (Read-Only Ingestion)"]
        AGY["Antigravity AGY (~/.gemini/antigravity-cli/brain/*/transcript.jsonl)"]
        HERMES["Multi-Profile Hermes (~/.hermes/state.db & profiles/*/state.db WAL)"]
        MUSE["Meta Muse Code (~/.local/share/muse/sessions/*/*/*/*/session.jsonl)"]
    end

    subgraph INGEST["Telemetry & Parsing Layer"]
        MON["context_monitor.py (os.scandir indexes, 64-stripe locks, incremental tail cache)"]
    end

    subgraph DECISION["Equilibrium & Synthesis Core"]
        GOV["governor.py (5-Axis Schmitt-Trigger: G, D, W, F, N + route_prompt_to_bot)"]
        SYN["synthesizer.py (8 Archetypes, Secret Redaction, Prompt-Injection Fence, Handoff Briefs)"]
        GIT["git_enricher.py (WORKSPACE_ROOT-confined git status, branch, manifests)"]
        LIFE["lifecycle.py (Fleet Health 0-100, Duplicate Detection, Safe Consolidation)"]
    end

    subgraph STATE_STUDIO["State, Dossiers & History Backfill"]
        BR["bridge.py (fcntl.flock + fsync atomic state, Bot CRUD, Trash, Activity Feed, Export/Import/Clone)"]
        ACT["bot_activity.py (Git Commits, Touched Files, Workspace Auto-Harvest, Media Scanner)"]
        BF["backfill.py (Full-History 3-Runtime Project Clustering & Batch Forge/Evolve)"]
        INT["runtime_integrator.py (Non-Destructive MCP + Rule/Skill Installer)"]
    end

    subgraph SURFACES["Control Surfaces & Delivery"]
        SRV["server.py (HTTP/SSE :8192, 56 OpenAPI Routes, /api/windows, /showcase, /metrics)"]
        MCP["mcp_server.py (JSON-RPC 2.0 Stdio Server - 18 Annotated Tools)"]
        CLI["cli.py (zoth-autobot CLI - JSON, --table, --local, openapi, showcase, watch)"]
        NOTIF["notify.py (Pinned-IP HMAC-SHA256 Webhooks & notify-send)"]
        PEERS["peers.py (Tailscale/LAN Peer Fleet Fan-Out, max 8 nodes)"]
        DIAG["diagnostics.py (10-Point Doctor & Latency/RSS Benchmark)"]
    end

    subgraph BRIDGES["Local Sovereign Bridges"]
        BOTOS["Zoth Bot OS (127.0.0.1:8190/api/bots)"]
        VAULT["Chronicle Vault (127.0.0.1:8161/api/continuity/recall)"]
        STUDIO["Zoth Studio v2 (127.0.0.1:3000/tools/zoth-autobot)"]
    end

    AGY --> MON
    HERMES --> MON
    MUSE --> MON

    MON --> GOV
    MON --> BF
    GIT --> SYN
    GIT --> ACT
    GOV --> SYN
    GOV --> LIFE

    GOV --> BR
    SYN --> BR
    BF --> GOV
    BF --> BR
    ACT --> SRV
    ACT --> BR
    INT --> SRV
    INT --> CLI

    BR --> BOTOS
    BR --> VAULT
    VAULT --> SYN

    GOV --> SRV
    GOV --> MCP
    GOV --> CLI
    BR --> SRV
    BR --> MCP
    BR --> CLI
    SRV --> NOTIF
    SRV --> PEERS
    DIAG --> SRV
    DIAG --> CLI
    DIAG --> MCP
    SRV --> STUDIO
```

### Runtime Ingestion Mechanics (`context_monitor.py`)
- **AGY JSONL:** Indexed via `os.scandir()` (`_AGY_DIR_INDEX`). Live growing transcripts use offset-based incremental tail parsing (`_AGY_INCR_CACHE`) guarded by 64-stripe per-file locks (`_stripe_lock`), inode + 256-byte head signature checks, `post_st` mid-read growth guards, and `read_file` dump isolation (`text[:240]`).
- **Multi-Profile Hermes SQLite:** Opens `~/.hermes/state.db` and every active `~/.hermes/profiles/*/state.db` in read-only URI mode with WAL awareness, `PRAGMA table_info` schema introspection, `api_call_count` active-context normalization, ISO-8601 timestamp parsing (`_parse_iso_ts`), and `messages.compacted` tracking.
- **Meta Muse Code JSONL:** Uses 4-level `os.scandir()` (`_MUSE_DIR_INDEX`) + per-file `(name, mtime_ns, size)` runtime metadata caching (`_MUSE_RUNTIME_CACHE`), incremental tail cache (`_MUSE_INCR_CACHE`), `tui-history.jsonl` context recovery, and live PID verification.
- **Measured Performance:** Cold 3-runtime + multi-profile scan `516-988ms` (down from `6,327ms` baseline); warm scan `4.2-8.4ms`; live 1.2 MB JSONL tail append `0.35-0.65ms`.

---

## 2. Multi-Runtime Auto-Routing Sequence

When **AGY**, **Hermes Agent**, or **Meta Muse Code** begins non-trivial project work, the installed standing rule/skill calls `autobot_route_bot` (stdio MCP) or `POST /api/route` (HTTP `:8192`).

```mermaid
sequenceDiagram
    participant RT as "AGY / Hermes / Muse Runtime"
    participant API as "MCP (autobot_route_bot) or HTTP (POST /api/route)"
    participant GOV as "governor.route_prompt_to_bot()"
    participant BR as "bridge.py (Local State + Zoth Bot OS :8190)"

    RT->>API: Send prompt, workspace_path, runtime, turns, mutations
    API->>BR: get_unified_bots() + load policy
    BR-->>API: Active synced bots (excluding Trash)
    API->>GOV: Evaluate direct match + 5-Axis Governor verdict
    GOV->>GOV: Score workspace path (0.98), slug/family (0.92), domain (0.88), keywords (0.80)
    GOV->>GOV: Run 5-axis evaluate_session() + Dedupe Shield

    alt Existing bot matched (confidence >= 0.62) and no major delta
        GOV-->>API: USE_EXISTING_BOT + matched_bot + injectable_context
        API->>BR: record_bot_route_event() unless record_usage=false
        API-->>RT: Adopt "<ZOTH_AUTOBOT_ACTIVE_BOT>" memories, invariants & commands
    else Existing bot matched with sustained new writes (turns >= 4, writes >= 3, evolution_delta)
        GOV-->>API: EVOLVE_EXISTING_BOT + matched_bot + evolution_delta + injectable_context
        API->>BR: record_bot_route_event()
        API-->>RT: Adopt bot context & merge evolution_delta via autobot_forge_bot
    else No existing bot matched and 5-axis verdict == FORGE_BOT
        GOV-->>API: FORGE_NEW_BOT + suggested_blueprint
        API-->>RT: Offer or execute autobot_forge_bot (synced to :8190)
    else Ephemeral Q&A, multi-repo sweep (< 45% share), or subagent
        GOV-->>API: NO_BOT_NEEDED (anti-overbot guards listed)
        API-->>RT: Continue directly without creating a bot
    end
```

---

## 3. Five-Axis Schmitt-Trigger Equilibrium Model (`governor.py`)

Every session snapshot is evaluated on five bounded axes `[0.0, 1.0]` before any bot recommendation is emitted:

| Axis | Weight / Role | Mathematical Mechanism |
|---|---|---|
| **G — Entity Gravity & Shannon Focus** | `0.34` | Computes dominant repository/project share and normalized Shannon entropy `H / log2(N)`. Blocks 1-turn Q&A (`no entity`), equal 50/50 2-repo read-only ties, and broad multi-repo sweeps (`>= 3` repos with `< 45%` dominant share). Clusters sibling product families (`hatch + hatchvb-api + hatch-admin -> hatchvb`). |
| **D — Sustained Commitment Depth** | `0.30` | Weights file writes, builds, and deploys `3x` over passive reads, combined with turn depth and cross-session recurrence. |
| **W — Context Compaction Horizon** | `0.21` | Dampens premature `< 4%` windows, peaks inside `15%-68%`, and adds a Pre-Compaction Rescue boost (`+0.12`) at `>= 68%` fill or post-compaction resets. |
| **F — Friction & Specialization ROI** | `0.15` | Scores specialized stack density (Android/Kotlin, Unity/Quest, systemd, security, web, AI/MCP) and resolved tool errors where dedicated guardrails prevent repeat failure loops. |
| **N — Anti-Bloat Dedupe & Hysteresis** | Gate / Shield | Deduplicates against live Zoth Bot OS (`:8190`) bots (`ROUTE_EXISTING` / `EVOLVE_BOT`), enforces strict Schmitt-trigger hysteresis (`release < incubate < spawn`, default `0.38 < 0.46 < 0.70`), minimum dwell ticks, worker subagent suppression (`is_subagent`), snooze TTLs, hourly spawn budgets, and symmetric `[0.55, 0.88]` calibration bounds. |

The deterministic 9-scenario calibration proof suite (`governor.run_calibration_suite()`) asserts `9/9` (`100%` accuracy, `0%` false positives, `0%` false negatives) in `~6-13ms`.

---

## 4. Security Boundary Table

| Boundary | Enforcement Modules | Exact Controls & Invariants |
|---|---|---|
| **Loopback CORS & POST CSRF** | `server.py` | Strict `urlparse(origin)` allowlist (`is_allowed_origin`: localhost, `127.0.0.1`, `[::1]`, RFC-1918, `*.ts.net`) + `Vary: Origin`. Mutating `POST` routes enforce `Sec-Fetch-Site` + `Origin` (`403`) and `Content-Type: application/json` (`415`). Enforces `2 MiB` body cap (`413`), rejects raw and `%00` NUL bytes (`400`), rejects `NaN`/`Infinity` JSON (`allow_nan=False`), caps SSE clients at `MAX_SSE_SUBSCRIBERS = 64` with eviction sentinel, and sets `Content-Security-Policy: frame-ancestors 'self' http://127.0.0.1:3000 http://localhost:3000`. |
| **Socket-Layer Pinned-IP SSRF & DNS-Rebinding Defense** | `notify.py`, `peers.py` | Explicit sovereign CIDR allowlist only: loopback, RFC-1918 LAN, Tailscale CGNAT (`100.64.0.0/10`), and `*.ts.net`. Unwraps IPv4-mapped IPv6 addresses (`::ffff:169.254.169.254`) to block cloud metadata and public internet egress. `resolve_sovereign_ip()` resolves once and `build_pinned_opener(pinned_ip)` binds custom `_PinnedHTTPConnection` / `_PinnedHTTPSConnection` sockets directly to the validated IP while preserving `Host` header and TLS SNI, paired with `ProxyHandler({})` and `_NoRedirectHandler` (blocking proxy/30x bypasses). Webhooks sign payloads with HMAC-SHA256 (`X-Zoth-AutoBot-Signature: sha256=<hex>`). CLI `_http_call()` restricts URL schemes to `http`/`https` (closing CWE-22 `file://`). |
| **Workspace-Confined Git & SVG CSP Sandbox Media** | `git_enricher.py`, `bot_activity.py`, `server.py` | All git inspections, Workspace Auto-Harvest scans, and media lookups resolve paths via `.resolve()` and verify containment under `ZOTH_AUTOBOT_WORKSPACE_ROOT` (default `~/NullAITech`, plus optional `ZOTH_AUTOBOT_EXTRA_WORKSPACE_ROOTS`), rejecting `..` traversal and symlink escapes. `git` subprocesses disable hooks and fsmonitor (`-c core.hooksPath=/dev/null -c core.fsmonitor=false`). `GET /api/bots/<id>/media?file=...` validates safe workspace-relative paths and forces `Content-Security-Policy: sandbox` on `image/svg+xml`. |
| **Prompt-Injection Fencing & Secret Redaction** | `synthesizer.py`, `bridge.py`, `public/autobot_engine.js` | `sanitize_prompt_fragment()` redacts `sk-`, `ghp_`, `AKIA`, `Bearer`, inline URL credentials, and PEM private keys; strips ANSI/control characters and backticks; neutralizes instruction-override strings; escapes Markdown code fences; and isolates untrusted session evidence outside `Operating invariants:` in both bot prompts and Context Handoff Briefs. CSV ledger exports neutralize spreadsheet formula prefixes (`=`, `+`, `-`, `@`). |
| **Atomic `fcntl.flock` State & Concurrency Isolation** | `bridge.py`, `context_monitor.py`, `server.py` | Inter-process exclusive locking via `fcntl.flock` (`data/.state.lock`) + `os.fsync()` + atomic `os.replace()` + `.tmp` cleanup. Key-scoped commits (`update_policy`, `commit_scan_memory`) eliminate lost-update TOCTOU races and idle 6-second SSD writes. `_FILE_THREAD_LOCK` is decoupled from HTTP cache `_LOCK` using monotonic `_BOT_OS_EPOCH` / `_VAULT_EPOCH` invalidation guards. Corrupt state files are quarantined automatically; `import_state_bundle()` validates schema (`zoth-autobot-state/v1`) and rolls back atomically on error. |

---

## 5. Module Map (15 Python Modules + 4 Core Frontend Files)

### Python Backend & CLI Modules (Zero Third-Party Dependencies)

| Module | Size | Responsibility & Primary Entry Points |
|---|---|---|
| `context_monitor.py` | ~2,737L | Multi-runtime session scanner for AGY JSONL, multi-profile Hermes SQLite WAL DBs, and Meta Muse Code JSONL; `os.scandir()` indexes, 64-stripe incremental tail parsers, sibling family clustering, burn velocity (`tok/min`), and `scan_all_runtimes()`. |
| `bridge.py` | ~2,064L | Atomic `fcntl.flock` state & JSONL ledger persistence, Zoth Bot OS (`:8190`) non-destructive sync, TTL-cached Chronicle Vault (`:8161`) continuity recall, Bot CRUD (`create_custom_bot`, `update_bot`, `delete_bot`, `restore_bot`, Empty Trash, Bot Export/Import/Clone), Bot Activity Feed, and portable state backup/restore. |
| `server.py` | ~2,300L | Multi-threaded HTTP/1.1 + SSE daemon on `127.0.0.1:8192`, `AutoBotEngine` background scan loop, 56 REST/SSE/media routes including `GET /api/openapi.json` (OpenAPI 3.1.0), `GET /api/windows` & `GET /api/windows/<id>` aliases, `/showcase`, RFC 9110 `206 Partial Content` media streaming, `/metrics` Prometheus 0.0.4 exposition, transition alert ring buffer (`deque(maxlen=64)`), and CSRF/CORS/CSP security headers. |
| `governor.py` | ~1,989L | 5-axis Schmitt-Trigger equilibrium governor (`GovernorPolicy`, `evaluate_session`), cross-agent handoff detection (`compute_cross_agent_handoffs`), chronological replay (`replay_session_trajectory`), 5%-95% tipping sweep (`sweep_threshold_sensitivity`), 9-scenario calibration proofs, and task auto-router (`route_prompt_to_bot`). |
| `cli.py` | ~1,300L | Global `zoth-autobot` CLI supporting both HTTP daemon calls and `--local` offline execution, JSON default output, aligned `--table` terminal UI with ASCII fill bars, `openapi`, `showcase`, live `watch` monitor, Bot Studio CRUD/Export/Import/Clone, and `mcp` launcher. |
| `synthesizer.py` | ~775L | 8-archetype bot blueprint synthesizer (`synthesize_blueprint`), `sanitize_prompt_fragment()` secret redaction & prompt-injection fencing, and `build_handoff_brief()` sanitized Markdown/JSON handoff brief compiler. |
| `mcp_server.py` | ~820L | Zero-dependency JSON-RPC 2.0 stdio MCP server (`zoth-autobot mcp`) exposing 18 tools (`autobot_scan_windows` through `autobot_backfill_corpus`) with standard MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`), `ping`, and strict notification compliance. |
| `backfill.py` | ~497L | Full-history multi-runtime corpus harvester (`run_corpus_backfill`): scans AGY + multi-profile Hermes + Muse archives, strips subagent/generic noise, clusters sibling repo families, respects Trash deletions, previews dry-run candidates, and batch-forges/evolves bots. |
| `bot_activity.py` | ~486L | Workspace-confined git commit & touched-file scanner (`scan_workspace_git_activity`), bounded media/artifact scanner (`scan_workspace_media`), safe media path resolver (`resolve_safe_bot_media_path`), Workspace Auto-Harvest metadata extraction, and `build_bot_dossier()`. |
| `notify.py` | ~375L | Opt-in sovereign alert delivery: explicit CIDR allowlist, socket-layer `resolve_sovereign_ip()` + `build_pinned_opener()`, HMAC-SHA256 signing (`compute_signature`), per-session cooldown dedupe, and optional local `notify-send`. |
| `runtime_integrator.py` | ~368L | Non-destructive MCP + standing rule/skill installer (`get_integration_status`, `install_runtime_integrations`) across AGY, Hermes (main + all profiles), and Meta Muse Code with timestamped `.bak` backups. |
| `peers.py` | ~348L | Concurrent `ThreadPoolExecutor` multi-host Tailscale/LAN peer fleet aggregator (`probe_peer`, `aggregate_peer_fleet`), max 8 nodes, 15s TTL cache, 1 MiB response cap, reusing pinned-IP SSRF defense. |
| `lifecycle.py` | ~285L | Fleet hygiene auditor (`audit_fleet_hygiene`, 0-100 health score), duplicate pair detection, dormant bot audit, and memory-preserving duplicate consolidation (`consolidate_duplicate_bots`). |
| `diagnostics.py` | ~305L | 10-point operational self-diagnostic (`run_doctor`, including Check #10 `Multi-Runtime MCP & Skill Hooks`) and repeatable latency/RSS benchmark harness (`run_benchmark`). |
| `git_enricher.py` | ~263L | TTL-cached, `WORKSPACE_ROOT`-confined git & project manifest enricher (`enrich_workspace`) using a single `git status --porcelain=v1 -b` fork with hooks/fsmonitor disabled. |

### Frontend Control Surface Files (`public/`)

| File | Size | Responsibility |
|---|---|---|
| `public/index.html` | ~890L | Semantic 4-tab workstation shell (`01 · Live Agent Radar`, `02 · Calibration Lab & Simulator`, `03 · Bot Fleet Studio & Builder`, `04 · Policy, Ledger & Ops`), 5-clip `#showreel-modal`, Schema.org JSON-LD (`WebApplication` + `FAQPage`), OpenGraph/Twitter meta tags, and embedded `?embed=1&theme=` support. |
| `public/showcase.html` | ~1,520L | Standalone dual-theme (Obsidian Dark / Editorial Ivory Light) `/showcase` surface hosting the 15s 60fps launch showreel, 2×2 grid of all 4 live UI & CLI walkthrough videos, OpenAPI 3.1 link, and copyable multi-runtime quickstart tabs. |
| `public/app.js` | ~4,390L | Vanilla ES6 SSE/polling controller, 5-clip showreel modal controller, Tab 01 Radar search/sort/replay/brief, Tab 02 What-If Lab & 5%-95% SVG tipping curve, Tab 03 Bot Fleet Studio (Compact Table & Pagination, Work Dossiers, Media Lightbox, Activity Feed, Trash/Restore/Empty Trash, Custom Bot Builder with Workspace Auto-Harvest, Bot Export/Import/Clone, Runtime Integration Hub, Live Auto-Route Tester, Backfill Console, Peer Fleet), and Tab 04 Policy/Backup/Doctor UI. |
| `public/autobot_engine.js` | ~993L | Shared UMD pure-JS engine powering static Netlify offline previews (`buildOfflineBundle`, 5-axis simulator, 9-scenario proof mirror, sanitizer, offline Handoff Brief generator, formula-safe CSV/Markdown exporter), verified directly via `node --test tests/test_frontend_engine.mjs`. |
| `public/styles.css` | ~3,210L | Dual-theme Obsidian Gold (`dark`) and Editorial Ivory (`light`) styling (`public/zoth-ui.css` provides shared `@zoth/ui` design tokens), responsive desktop/tablet/mobile layouts, 44px minimum touch targets, zero `filter: blur`, and sticky mobile navigation. |

---

## 6. Wave 12–13 (`v4.1.0`–`v4.3.0`) Studio, OpenAPI & MCP Annotation Extensions

- **OpenAPI 3.1 Introspection (`GET /api/openapi.json`):** Zero-dependency machine-readable OpenAPI 3.1.0 schema enumerating all **56 HTTP, SSE, and Range-streamed media routes**, exportable via `zoth-autobot openapi [--out file]`.
- **`/api/windows` Official Alias:** `GET /api/windows` and `GET /api/windows/<session_id>` mirror `/api/sessions` and `/api/sessions/<session_id>` directly for tooling that standardizes on context-window terminology.
- **Standard MCP Tool Annotations (`mcp_server.py`):** All 18 stdio MCP tools publish standard MCP `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) so clients (**AGY**, **Hermes**, **Meta Muse Code**, **Claude Desktop**) can safely auto-approve read-only inspection calls while gating mutating operations (`autobot_forge_bot`, `autobot_bot_studio`, `autobot_backfill_corpus`).
- **10-Check Operational Doctor (`diagnostics.py`):** Adds Check #10 (`Multi-Runtime MCP & Skill Hooks`) verifying live AGY, multi-profile Hermes, and Meta Muse Code hook readiness alongside runtime, lock, reader, proof, bridge, and CLI parity checks.
- **5-Video Showcase & Operator Cookbook:** Standalone `/showcase` surface (`zoth-autobot showcase`) and 5-clip `#showreel-modal` covering the 15s showreel plus 4 UI/CLI walkthroughs, paired with runnable operator playbooks in [`docs/RECIPES.md`](docs/RECIPES.md).
- **Workspace Auto-Harvest & Portable Bot Fleet Studio:** Confined local repo inspection in Custom Bot Builder, portable per-bot Export/Import/Clone (`zoth-autobot bot-export` / `bot-import` / `bot-clone`), Compact Table & Pagination for 76+ synced bots, Empty Trash bulk purge, and Zoth Studio v2 live Integration Readiness + Auto-Route Probe on `/tools/zoth-autobot`.
