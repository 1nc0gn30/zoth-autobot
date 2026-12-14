# Zoth AutoBot v4.3.0 — Real-World Operator Cookbook & Recipes

Concrete, copy-paste workflows verified directly against `zoth-autobot` (`127.0.0.1:8192`) with zero external Python or JavaScript runtime dependencies.

---

## Recipe 1: Pre-Compaction Rescue & Cross-Runtime Handoff (AGY ↔ Hermes ↔ Meta Muse Code)

When an active coding session crosses `68%` context occupancy (or right before switching from Antigravity to Hermes or Meta Muse Code), compile a secret-redacted, prompt-injection-sanitized **Context Handoff Brief** and inspect the exact step where the governor tipped.

```bash
# 1. List active sessions sorted by pressure & decision
zoth-autobot scan --table

# 2. Step-by-step Schmitt-Trigger replay to verify exact tipping turn
zoth-autobot replay agy:<session_id> --table

# 3. Compile a sanitized, secret-redacted Markdown Context Handoff Brief
zoth-autobot brief agy:<session_id> --md > /tmp/handoff-brief.md

# 4. Inspect active cross-agent handoff clusters enriched with Chronicle Vault (:8161)
zoth-autobot handoffs --table
```

**In the UI (`http://127.0.0.1:8192`):** Open Tab **01 · Live Agent Radar**, select any active session, and click **`📋 Brief`** (copy/download Markdown) or **`▶ Replay`** (inspect chronological checkpoints).

---

## Recipe 2: Wire Native Auto-Routing Across AGY, Multi-Profile Hermes & Meta Muse Code

Register the 18-tool stdio MCP server (with standard `readOnlyHint`/`destructiveHint`/`idempotentHint` MCP annotations so read-only calls auto-approve safely) and auto-detection rules/skills across all three runtimes in one idempotent command:

```bash
# 1. Dry-run preview (creates zero changes)
zoth-autobot integrate --table

# 2. Apply non-destructively (creates timestamped .bak backups automatically)
zoth-autobot integrate --apply --table

# 3. Confirm 10/10 operational health including Multi-Runtime MCP & Skill Hooks
zoth-autobot doctor --table

# 4. Probe real task routing before starting work on a repository
zoth-autobot route "fix HTTP Range seeking on large MP4s" \
  --cwd ~/NullAITech/zoth-autobot \
  --runtime agy \
  --table
```

When `USE_EXISTING_BOT` fires, copy or inject the emitted `<ZOTH_AUTOBOT_ACTIVE_BOT ...>` block straight into the agent session.

---

## Recipe 3: Full-History Corpus Backfill & Zero-Bloat Fleet Hygiene

Audit months of Antigravity, multi-profile Hermes (`~/.hermes/state.db` + `~/.hermes/profiles/*/state.db`), and Meta Muse Code history to synthesize missing specialist project bots without duplicating existing ones:

```bash
# 1. Dry-run preview restricted to repos that still exist on disk
zoth-autobot backfill --days 180 --require-workspace --table

# 2. Forge / evolve missing project bots and sync to Zoth Bot OS (:8190)
zoth-autobot backfill --days 180 --require-workspace --apply --table

# 3. Run Fleet Hygiene audit (verify 100/100 score & 0 duplicate pairs)
zoth-autobot audit --table

# 4. Inspect any bot's git commits, touched files & workspace media artifacts
zoth-autobot bot-detail zoth-autobot --table
```

---

## Recipe 4: Custom Bot Builder, Workspace Auto-Harvest & Portable Bot Sharing

Export a tuned specialist bot as a portable JSON bundle or Markdown specification, clone it for a sibling repository, or restore an accidentally deleted bot from Trash:

```bash
# Export a single bot as portable JSON or Markdown
zoth-autobot bot-export zoth-autobot json --out /tmp/zoth-autobot.bot.json
zoth-autobot bot-export zoth-autobot md   --out /tmp/zoth-autobot.md

# Clone an existing bot into a new project workspace
zoth-autobot bot-clone zoth-autobot \
  --name "Zoth AutoBot Staging" \
  --cwd ~/NullAITech/zoth-autobot-staging

# Soft-delete to Trash, inspect activity feed, or restore in 1 command
zoth-autobot bot-delete zoth-autobot-staging
zoth-autobot bot-activity --limit 15 --table
zoth-autobot bot-restore zoth-autobot-staging
```

**In the UI (`http://127.0.0.1:8192/?tab=fleet`):** Click **`+ Build Bot`**, pick any local repository from the **Workspace Auto-Harvest** selector, and click **Auto-Harvest** to populate commands, git branch, guardrails, and memories automatically.

---

## Recipe 5: Sovereign Multi-Host Tailscale Peer Fleet & Signed Alert Webhooks

Monitor context pressure across a laptop, desktop workstation, and Tailscale VPS while keeping all traffic strictly inside loopback, RFC-1918 LAN, or Tailscale (`100.64.0.0/10`, `*.ts.net`) with pinned-IP DNS-rebinding guards:

```bash
# Probe a Tailscale/LAN peer running zoth-autobot (:8192)
zoth-autobot peers --probe http://100.64.0.12:8192 --table

# Test an HMAC-SHA256 signed sovereign alert webhook (X-Zoth-AutoBot-Signature)
zoth-autobot alerts --test-webhook http://127.0.0.1:9000/hooks/autobot --table

# Live terminal dashboard updating every 3 seconds
zoth-autobot watch --interval 3
```

---

## Recipe 6: Prometheus Metrics, OpenAPI 3.1 Introspection & Portable Backups

Integrate `:8192` into Prometheus/Grafana, Postman/Bruno/OpenAPI codegen, and scheduled backups:

```bash
# 1. Inspect OpenAPI 3.1.0 specification (56 live endpoints)
curl -fsS http://127.0.0.1:8192/api/openapi.json | jq '.info, (.paths | keys | length)'
zoth-autobot openapi --out /tmp/zoth-autobot-openapi.json

# 2. Scrape Prometheus / OpenMetrics 0.0.4 gauges & counters
curl -fsS http://127.0.0.1:8192/metrics | head -n 30

# 3. Query /api/windows (official alias for /api/sessions)
curl -fsS "http://127.0.0.1:8192/api/windows?runtime=all" | jq '{count, runtime_counts}'

# 4. Take an atomic portable state backup & restore safely
zoth-autobot backup --out ~/backups/zoth-autobot-state.json
zoth-autobot restore ~/backups/zoth-autobot-state.json
```

**Prometheus `scrape_configs` snippet:**

```yaml
scrape_configs:
  - job_name: zoth-autobot
    scrape_interval: 15s
    static_configs:
      - targets: ["127.0.0.1:8192"]
```
