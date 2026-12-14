# Zoth AutoBot (`v4.3.0`) — Multi-Runtime Integration & Operations Guide

Copy-paste-ready setup and verification commands for wiring **Zoth AutoBot** (`http://127.0.0.1:8192`, 56 OpenAPI 3.1 routes, 18 annotated stdio MCP tools) into **Antigravity (AGY)**, **Hermes Agent (main + all profiles)**, **Meta Muse Code**, and **Claude Desktop**, running safe full-history corpus backfills, managing portable bots in Bot Fleet Studio, and federating Tailscale/LAN peers.

For end-to-end daily workflows (handoff rescue, corpus backfill, Tailscale peer fleet, Prometheus & OpenAPI), see the [Operator Cookbook & Recipes (`docs/RECIPES.md`)](RECIPES.md).

---

## Prerequisites & Daemon Verification

```bash
# Confirm binary parity across ~/.local/bin and /usr/local/bin
which -a zoth-autobot

# Start or verify the systemd user daemon on http://127.0.0.1:8192
systemctl --user enable --now zoth-autobot.service
systemctl --user status zoth-autobot.service --no-pager

# Run 10-point operational self-diagnostics (includes Multi-Runtime MCP & Skill Hooks)
zoth-autobot doctor --table
```

Expected: `HEALTHY (10/10 PASS)` across runtime, state lock, AGY/Hermes/Muse readers, 9/9 proofs, `:8190`/`:8161` bridges, CLI parity, and Multi-Runtime MCP & Skill Hooks.

---

## 1. Antigravity (AGY) Integration

`runtime_integrator.py` wires three files for AGY (creating timestamped `.bak` backups before modifying existing configs):
- MCP server config: `~/.gemini/config/mcp_config.json`
- Standing auto-routing rule: `~/.gemini/config/rules/zoth-autobot.md`
- Auto-detection skill: `~/.gemini/config/skills/zoth-autobot/SKILL.md`

### Automated Setup (Recommended)

```bash
# Preview changes without modifying disk
zoth-autobot integrate --runtimes agy --table

# Apply non-destructively (backs up existing mcp_config.json first)
zoth-autobot integrate --runtimes agy --apply --table
```

### Manual JSON Snippet (`~/.gemini/config/mcp_config.json`)

```json
{
  "mcpServers": {
    "zoth-autobot": {
      "command": "/usr/local/bin/zoth-autobot",
      "args": ["mcp"]
    }
  }
}
```

### Verify All 18 Annotated Stdio MCP Tools

Every tool registered by `mcp_server.py` includes standard MCP tool `annotations` (`readOnlyHint`, `destructiveHint`, `idempotentHint`, `openWorldHint`) so **AGY**, **Hermes**, **Meta Muse Code**, and **Claude Desktop** can safely auto-approve read-only diagnostics/scans while prompting or gating state-mutating calls.

```bash
printf '%s\n%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"verify","version":"1.0"}}}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/list","params":{}}' \
  | zoth-autobot mcp \
  | python3 -c '
import sys, json
for line in sys.stdin:
    msg = json.loads(line)
    if msg.get("id") == 2:
        tools = msg["result"]["tools"]
        ro = sum(1 for t in tools if (t.get("annotations") or {}).get("readOnlyHint"))
        print(f"MCP tools verified: {len(tools)} ({ro} read-only annotated)")
        for t in tools:
            ann = t.get("annotations") or {}
            print(f" - {t[\"name\"]} (readOnly={ann.get(\"readOnlyHint\")}, destructive={ann.get(\"destructiveHint\")})")
'
```

Expected: `MCP tools verified: 18` (`autobot_scan_windows` through `autobot_backfill_corpus`), all carrying explicit `annotations`.

```bash
# Verify live auto-routing as AGY
zoth-autobot route "Fix SSE reconnect race in server.py" \
  --cwd ~/NullAITech/zoth-autobot \
  --runtime agy --table
```

---

## 2. Hermes Agent (Main + Multi-Profile) Integration

`runtime_integrator.py` registers `zoth-autobot` across:
- Main YAML config: `~/.hermes/config.yaml` (`mcp_servers:` block, YAML-validated before write)
- JSON MCP manifest: `~/.hermes/mcp_servers.json`
- Every profile config: `~/.hermes/profiles/*/config.yaml`
- Skill file: `~/.hermes/skills/autonomous-ai-agents/zoth-autobot/SKILL.md`

### Automated Setup (Main + All Profiles)

```bash
# Dry-run preview across main Hermes + all discovered profiles
zoth-autobot integrate --runtimes hermes --table

# Apply across ~/.hermes/config.yaml, mcp_servers.json, skills & all profiles/*/config.yaml
zoth-autobot integrate --runtimes hermes --apply --table
```

### Manual Config Snippets

**`~/.hermes/config.yaml` (and `~/.hermes/profiles/<profile>/config.yaml`):**

```yaml
mcp_servers:
  zoth-autobot:
    command: /usr/local/bin/zoth-autobot
    args:
      - mcp
```

**`~/.hermes/mcp_servers.json`:**

```json
{
  "mcpServers": {
    "zoth-autobot": {
      "command": "/usr/local/bin/zoth-autobot",
      "args": ["mcp"]
    }
  }
}
```

### Verify Multi-Profile Discovery & Routing

```bash
# Confirm main + profile SQLite DB discovery and active sessions
zoth-autobot scan --runtime hermes --table

# Verify Hermes auto-routing
zoth-autobot route "Audit cron bridge sync and FTS5 recall" \
  --cwd ~/NullAITech/zoth-autobot \
  --runtime hermes --table

# Confirm profile registration counts in integration status
zoth-autobot integrate --json | python3 -m json.tool
```

---

## 3. Meta Muse Code Integration

`runtime_integrator.py` wires two files for Meta Muse Code:
- Settings & MCP config: `~/.config/muse/settings.json`
- Auto-detection skill: `~/.config/muse/skills/zoth-autobot/SKILL.md`

### Automated Setup

```bash
# Apply MCP + skill into ~/.config/muse/
zoth-autobot integrate --runtimes muse --apply --table

# Or wire all 3 runtimes (AGY + Hermes + Muse) in a single command
zoth-autobot integrate --apply --table
```

### Manual JSON Snippet (`~/.config/muse/settings.json`)

```json
{
  "mcpServers": {
    "zoth-autobot": {
      "command": "/usr/local/bin/zoth-autobot",
      "args": ["mcp"]
    }
  }
}
```

### Verify via Meta Muse Code CLI

```bash
# Verify registered MCP servers inside Meta Muse Code
muse mcp list

# Install or refresh the local skill directly if managing skills via Muse CLI
muse skills install ~/.config/muse/skills/zoth-autobot

# Confirm SKILL.md presence and test Muse auto-routing
head -n 12 ~/.config/muse/skills/zoth-autobot/SKILL.md
zoth-autobot route "Tune OpenXR controller haptics and shader pipeline" \
  --cwd ~/NullAITech/emberfall-vr \
  --runtime muse --table
```

---

## 4. Running Full-History Corpus Backfill Safely

`backfill.py` mines historical AGY transcripts, multi-profile Hermes SQLite DBs, and Meta Muse Code sessions, strips subagent/generic noise, clusters sibling repo families, runs the 5-axis Governor + Dedupe Shield, and skips bots previously moved to Trash.

Always follow the 3-step dry-run -> inspect -> apply workflow:

```bash
# Step 1: Dry-run preview (read-only; writes nothing to state or Zoth Bot OS :8190)
zoth-autobot backfill --days 180 --require-workspace --table

# Step 2: Inspect JSON cluster details, dominant shares, and matched workspaces
zoth-autobot backfill --days 180 --require-workspace --json | python3 -m json.tool | head -n 80

# Step 3A: Apply selectively to verified project slugs only
zoth-autobot backfill --days 180 --require-workspace --slugs zoth-autobot,zoth-studio-v2 --apply --table

# Step 3B: Or batch-apply all qualifying candidates with existing workspaces
zoth-autobot backfill --days 180 --require-workspace --apply --table
```

**Equivalent HTTP API (`POST /api/backfill`):**

```bash
curl -sS -X POST http://127.0.0.1:8192/api/backfill \
  -H 'Content-Type: application/json' \
  -d '{"days":180,"require_workspace":true,"apply":false}' | python3 -m json.tool
```

**Equivalent MCP Tool:** Invoke `autobot_backfill_corpus` with `{"max_age_days": 180, "require_existing_workspace": true, "apply": false}` first, review `candidates`, then pass `selected_slugs` with `"apply": true`.

---

## 5. Bot Fleet Studio, Workspace Auto-Harvest & Export / Import / Clone (`v4.1.0`)

Open **Bot Fleet Studio** in your browser at `http://127.0.0.1:8192/?tab=fleet` (or via Zoth Studio v2 at `http://127.0.0.1:3000/tools/zoth-autobot`).

### Daily Fleet Inspection & Trash Lifecycle

```bash
# List all active synced bots (local + Zoth Bot OS :8190)
zoth-autobot bots --table

# Inspect one bot's full Work Dossier (git branch, commits, touched files, media artifacts, linked sessions)
zoth-autobot bot-detail zoth-autobot

# Review recent bot lifecycle & auto-routing events (MADE, UPDATED, EVOLVED, ROUTED, DELETED, RESTORED, MERGED)
zoth-autobot bot-activity --table

# Soft-delete a bot to Trash, then restore it in 1 command
zoth-autobot bot-delete sample-bot
zoth-autobot bot-restore sample-bot
```

### Portable Bot Export, Import & Clone (`v4.1.0`)

```bash
# Export a single specialist bot definition (identity, system prompt, pinned memories, commands) to JSON
zoth-autobot bot-export zoth-autobot --out zoth-autobot.bot.json

# Import a portable bot JSON bundle into local state & sync to Zoth Bot OS (:8190)
zoth-autobot bot-import zoth-autobot.bot.json

# Clone an existing bot as a clean starting point for a sibling project or variant
zoth-autobot bot-clone zoth-autobot --name "Zoth AutoBot Staging"
```

### Browser Studio Controls (`/?tab=fleet`)
- **Compact Table & Pagination:** Toggle between detailed Cards and Compact Table view with page navigation when managing large fleets (`76+` bots).
- **Workspace Auto-Harvest:** In the **Custom Bot Builder**, pick any confined local repo under `~/NullAITech` and trigger **Auto-Harvest** to populate stack archetype, manifests, verified commands, and initial memories automatically.
- **Empty Trash:** Inside the **Deleted / Trash** sub-view, restore individual bots with 1 click or purge all soft-deleted entries with **Empty Trash**.

---

## 6. Tailscale / LAN Peer Federation & Sovereign Webhooks

Zoth AutoBot enforces strict loopback, RFC-1918 LAN, and Tailscale (`100.64.0.0/10`, `*.ts.net`) socket-layer pinned-IP confinement with zero cloud egress.

### Peer Fleet Federation (Up to 8 Sovereign Nodes)

```bash
# Live-probe a Tailscale or LAN peer daemon (SSRF & DNS-rebinding guarded)
zoth-autobot peers --probe http://workstation-2.tailnet.ts.net:8192

# Persist peer URLs via policy API (replaces peer_urls list atomically)
curl -sS -X POST http://127.0.0.1:8192/api/policy \
  -H 'Content-Type: application/json' \
  -d '{"peer_urls":["http://workstation-2.tailnet.ts.net:8192"]}' | python3 -m json.tool

# Aggregate live session counts, actionable verdicts & health across local + peer nodes
zoth-autobot peers --refresh --table
```

### Signed Sovereign Alert Webhooks (HMAC-SHA256)

```bash
# Send a signed WEBHOOK_TEST probe to a local, LAN, or Tailscale receiver
zoth-autobot alerts --test-webhook http://127.0.0.1:9000/hook

# Verify signature header on the receiving server:
#   X-Zoth-AutoBot-Signature: sha256=<hmac_sha256_hex(raw_body, webhook_secret)>

# Export / restore full governor state (policy, peers, calibration, snoozes, local bots)
zoth-autobot backup --out autobot-state.json
zoth-autobot restore autobot-state.json
```

---

## 7. OpenAPI 3.1 Introspection, `/api/windows` Alias & Showcase (`v4.3.0`)

`server.py` publishes an OpenAPI 3.1.0 schema covering all **56 routes** along with `/api/windows` aliases for `/api/sessions`:

```bash
# Inspect or export the 56-route OpenAPI 3.1.0 specification
curl -fsS http://127.0.0.1:8192/api/openapi.json | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["openapi"], d["info"]["version"], len(d["paths"]), "paths")'
zoth-autobot openapi --out /tmp/zoth-autobot-openapi.json

# Query active context windows via the official /api/windows alias
curl -fsS "http://127.0.0.1:8192/api/windows?runtime=all" | python3 -m json.tool | head -n 30

# Enumerate verified /showcase media assets or launch the local showcase page
zoth-autobot showcase --table
```

See [Operator Cookbook & Recipes (`docs/RECIPES.md`)](RECIPES.md) for full end-to-end recipes covering pre-compaction rescue, multi-host Tailscale peering, and Prometheus scraping.

---

## Quick Troubleshooting

| Symptom | Check & Fix |
|---|---|
| `zoth-autobot` invokes an older binary | Run `which -a zoth-autobot` and verify `~/.local/bin/zoth-autobot` matches `/usr/local/bin/zoth-autobot`. |
| Studio `/tools/zoth-autobot` shows offline banner | Start `systemctl --user start zoth-autobot.service` and confirm `curl -fsS http://127.0.0.1:8192/health`. |
| Hermes profile sessions missing | Verify `~/.hermes/profiles/<name>/state.db` exists and run `zoth-autobot doctor --table` + `zoth-autobot integrate --runtimes hermes --apply --table`. |
| Peer probe rejected (`invalid_peer_url`) | Only loopback, RFC-1918 LAN (`10/8`, `172.16/12`, `192.168/16`), Tailscale CGNAT (`100.64.0.0/10`), and `*.ts.net` are permitted; public IPs and cloud metadata (`169.254.169.254`) are blocked by design. |
