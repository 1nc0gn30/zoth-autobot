#!/usr/bin/env python3
"""
Zoth AutoBot v4.1.0 — Native Multi-Runtime Integrator for Antigravity (AGY), Hermes Agent & Meta Muse Code.

Non-destructively wires Zoth AutoBot's 18-tool stdio MCP server and standing auto-detection rules/skills
directly into all three local agent runtimes so every runtime automatically detects:
  1. WHEN to USE an existing AutoBot-forged specialist bot (`autobot_route_bot`)
  2. WHEN to MAKE or EVOLVE a bot (`autobot_evaluate_context` / `autobot_forge_bot`)
  3. WHEN to emit a sanitized Context Handoff Brief before compaction (`autobot_handoff_brief`)
"""

from __future__ import annotations

import copy
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

MCP_SERVER_KEY = "zoth-autobot"
AUTOBOT_URL = "http://127.0.0.1:8192"
_STATUS_CACHE_LOCK = threading.Lock()
_STATUS_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}
_STATUS_CACHE_TTL_SEC = 30.0

_STANDING_RULE_MD = """# Zoth AutoBot — Autonomous Bot Auto-Detection & Routing Protocol

Zoth AutoBot (`http://127.0.0.1:8192`, MCP server `zoth-autobot`) governs specialist project bots across **Antigravity (AGY)**, **Hermes Agent**, and **Meta Muse Code**, synced with **Zoth Bot OS (`:8190`)** and **Chronicle Vault (`:8161`)**.

## 1. Detect WHEN to USE an Existing Bot (Before Non-Trivial Project Work)
- When starting work in a named repository, product workspace, or recurring domain:
  1. Call MCP tool `autobot_route_bot` with `{prompt, workspace_path, runtime}` (or run `zoth-autobot route "<prompt>" --cwd "<workspace>" --runtime <agy|hermes|muse>`).
  2. If `action == "USE_EXISTING_BOT"` or `"EVOLVE_EXISTING_BOT"`, immediately adopt the returned `injectable_context` (bot identity, pinned memories, operating invariants, verified build/test gates, and Chronicle Vault guardrails).
  3. Do NOT spawn a duplicate bot if `matched_bot` already covers the repository or sibling repo family.

## 2. Detect WHEN to MAKE or EVOLVE a Bot
- If `autobot_route_bot` returns `action == "FORGE_NEW_BOT"`, OR if a session accumulates sustained multi-turn writes (`>= 3` mutations) on a single anchored project without a dedicated bot, call `autobot_forge_bot` (or let `zoth-autobot.service` auto-forge in Autonomous mode).
- If the active context window approaches compaction (`>= 68%` occupancy), call `autobot_handoff_brief` to compile a secret-redacted handoff brief and evolve the project bot before truncation.

## 3. Fleet Visibility & Bot Management
- Use `autobot_bot_studio` (or open `http://127.0.0.1:8192/?tab=fleet`) to inspect all bots made, updated, routed, deleted/restorable, touched git files, and media artifacts produced by each bot.
"""

_SKILL_MD = """---
name: zoth-autobot
description: Auto-detect when to use, forge, evolve, or hand off dedicated Zoth AutoBot specialist project bots across Antigravity (AGY), Hermes Agent, and Meta Muse Code.
---

# Zoth AutoBot Multi-Runtime Auto-Detection Skill

Use the `zoth-autobot` MCP server (or `zoth-autobot` CLI) whenever you begin non-trivial work in a repository or approach context-window compaction:

1. **Auto-Route to Existing Specialist Bot (`autobot_route_bot`)**:
   - Pass `{prompt, workspace_path, runtime}` (`runtime`: `"agy"`, `"hermes"`, or `"muse"`).
   - If `action` is `"USE_EXISTING_BOT"` or `"EVOLVE_EXISTING_BOT"`, apply the returned `injectable_context` (`pinned_memories`, `guardrails`, `verified_commands`).
2. **Forge or Evolve Dedicated Project Bot (`autobot_forge_bot`)**:
   - Trigger only on focused, sustained project work (never 1-turn Q&A or broad multi-repo sweeps).
   - Syncs non-destructively to Zoth Bot OS (`http://127.0.0.1:8190/api/bots`).
3. **Pre-Compaction Sanitized Handoff Brief (`autobot_handoff_brief`)**:
   - When context fill nears `68%`, generate a secret-redacted Markdown handoff brief for seamless continuation across AGY, Hermes, or Muse.
4. **Inspect Bot Work, Media & Custom Builder (`autobot_bot_studio` / `autobot_backfill_corpus`)**:
   - Inspect touched git files, generated media artifacts, deleted/restorable bots, or run full-history corpus discovery.
"""


def resolve_autobot_binary() -> str:
    for cand in (
        "/usr/local/bin/zoth-autobot",
        str(Path.home() / ".local" / "bin" / "zoth-autobot"),
    ):
        if Path(cand).is_file() and os.access(cand, os.X_OK):
            return cand
    found = shutil.which("zoth-autobot")
    if found:
        return found
    return str(Path(__file__).resolve().parent / "cli.py")


def _mcp_command_args(binary_path: str) -> tuple[str, list[str]]:
    if binary_path.endswith(".py"):
        return "python3", [str(Path(binary_path).resolve().parent / "mcp_server.py")]
    return binary_path, ["mcp"]


def _backup_file_once(path: Path) -> str:
    if not path.is_file():
        return ""
    ts = time.strftime("%Y%m%d%H%M%S", time.gmtime())
    bak = path.with_name(f"{path.name}.bak.{ts}")
    try:
        shutil.copy2(path, bak)
        return str(bak)
    except OSError:
        return ""


def _write_text_atomic(path: Path, content: str, *, default_mode: int = 0o600) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    orig_mode = default_mode
    try:
        if path.exists():
            orig_mode = path.stat().st_mode & 0o777
    except OSError:
        orig_mode = default_mode
    tmp = path.with_suffix(f"{path.suffix}.tmp.{os.getpid()}.{threading.get_ident()}")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, orig_mode)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.chmod(tmp, orig_mode)
        except OSError:
            pass
        os.replace(tmp, path)
    except Exception:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _merge_json_mcp(path: Path, *, binary_path: str, dry_run: bool) -> dict[str, Any]:
    cmd, args = _mcp_command_args(binary_path)
    desired = {"command": cmd, "args": args}
    existed = path.is_file()
    data: dict[str, Any] = {}
    if existed:
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                data = parsed
        except Exception as exc:
            return {"path": str(path), "ok": False, "error": f"invalid_json: {exc}"}

    servers = data.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        data["mcpServers"] = servers

    existing_entry = servers.get(MCP_SERVER_KEY)
    already = (
        isinstance(existing_entry, dict)
        and existing_entry.get("command") == cmd
        and existing_entry.get("args") == args
    )
    if already:
        return {"path": str(path), "ok": True, "changed": False, "status": "already_configured"}

    if dry_run:
        return {"path": str(path), "ok": True, "changed": True, "status": "would_update"}

    bak = _backup_file_once(path) if existed else ""
    servers[MCP_SERVER_KEY] = desired
    _write_text_atomic(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return {"path": str(path), "ok": True, "changed": True, "status": "updated", "backup": bak}


def _yaml_has_autobot_mcp(text: str) -> bool:
    try:
        import yaml  # type: ignore
        parsed = yaml.safe_load(text)
        if isinstance(parsed, dict):
            ms = parsed.get("mcp_servers")
            return isinstance(ms, dict) and isinstance(ms.get(MCP_SERVER_KEY), dict)
    except ImportError:
        pass
    except Exception:
        return False
    # Fallback regex check scoped under mcp_servers:
    m = re.search(r"(?m)^mcp_servers:\s*(?:#.*)?\n((?:[ \t]+.*\n?)*)", text)
    return bool(m and re.search(r"(?m)^[ \t]+zoth-autobot:\s*(?:#.*)?$", m.group(1)))


def _merge_hermes_yaml_mcp(path: Path, *, binary_path: str, dry_run: bool) -> dict[str, Any]:
    """Safely insert zoth-autobot under mcp_servers in Hermes config.yaml without clobbering existing YAML."""
    if not path.is_file():
        return {"path": str(path), "ok": True, "changed": False, "status": "skipped_missing"}
    raw = path.read_text(encoding="utf-8")
    if _yaml_has_autobot_mcp(raw):
        return {"path": str(path), "ok": True, "changed": False, "status": "already_configured"}

    prior_keys: set[str] = set()
    yaml_mod: Any = None
    try:
        import yaml as _yaml  # type: ignore
        yaml_mod = _yaml
        parsed_before = yaml_mod.safe_load(raw)
        if isinstance(parsed_before, dict) and isinstance(parsed_before.get("mcp_servers"), dict):
            prior_keys = set(parsed_before["mcp_servers"].keys())
    except ImportError:
        yaml_mod = None
    except Exception as exc:
        return {"path": str(path), "ok": False, "error": f"yaml_parse_error: {exc}"}

    cmd, args = _mcp_command_args(binary_path)
    cmd_q = json.dumps(cmd)

    def _build_block(indent: str) -> str:
        sub = indent + "  "
        arr = "\n".join(f"{sub}  - {json.dumps(a)}" for a in args)
        return f"{indent}{MCP_SERVER_KEY}:\n{sub}command: {cmd_q}\n{sub}args:\n{arr}\n"

    # Match any top-level mcp_servers: declaration (empty {}, null/~, comment, inline flow map, or block map)
    m_empty = re.search(r"(?m)^mcp_servers:\s*(?:\{\s*\}|null|~)?\s*(?:#[^\n]*)?$", raw)
    m_inline = re.search(r"(?m)^mcp_servers:\s*\{[^\n]+\}\s*(?:#[^\n]*)?$", raw)

    if m_inline is not None and m_empty is None and yaml_mod is not None:
        # Expand inline flow map cleanly so prior servers are preserved
        parsed_cur = yaml_mod.safe_load(raw)
        cur_ms = dict((parsed_cur.get("mcp_servers") or {}) if isinstance(parsed_cur, dict) else {})
        cur_ms[MCP_SERVER_KEY] = {"command": cmd, "args": args}
        dumped_ms = yaml_mod.safe_dump({"mcp_servers": cur_ms}, sort_keys=False).rstrip("\n")
        updated = re.sub(r"(?m)^mcp_servers:\s*\{[^\n]+\}\s*(?:#[^\n]*)?$", lambda _m: dumped_ms, raw, count=1)
    elif m_empty is not None:
        # Detect existing child indentation under mcp_servers: (e.g. 2 vs 4 spaces)
        after = raw[m_empty.end():]
        m_child = re.search(r"^\n([ ]+)\S", after)
        indent = m_child.group(1) if m_child else "  "
        block = _build_block(indent).rstrip("\n")
        updated = raw[: m_empty.start()] + f"mcp_servers:\n{block}" + raw[m_empty.end():]
    else:
        block = _build_block("  ")
        sep = "" if raw.endswith("\n") else "\n"
        updated = f"{raw}{sep}\nmcp_servers:\n{block}"

    # Validate YAML syntax and ensure ALL pre-existing mcp_servers keys survived
    if yaml_mod is not None:
        try:
            parsed = yaml_mod.safe_load(updated)
            ms_after = parsed.get("mcp_servers") if isinstance(parsed, dict) else None
            if not isinstance(ms_after, dict) or MCP_SERVER_KEY not in ms_after:
                return {"path": str(path), "ok": False, "error": "yaml_validation_failed"}
            if not prior_keys.issubset(set(ms_after.keys())):
                return {"path": str(path), "ok": False, "error": "yaml_prior_keys_lost"}
        except Exception as exc:
            return {"path": str(path), "ok": False, "error": f"yaml_parse_error: {exc}"}

    if dry_run:
        return {"path": str(path), "ok": True, "changed": True, "status": "would_update"}

    bak = _backup_file_once(path)
    _write_text_atomic(path, updated, default_mode=0o600)
    return {"path": str(path), "ok": True, "changed": True, "status": "updated", "backup": bak}


def _ensure_markdown_file(path: Path, content: str, *, dry_run: bool) -> dict[str, Any]:
    if path.is_file():
        try:
            if path.read_text(encoding="utf-8") == content:
                return {"path": str(path), "ok": True, "changed": False, "status": "already_configured"}
        except OSError:
            pass
    if dry_run:
        return {"path": str(path), "ok": True, "changed": True, "status": "would_write"}
    _write_text_atomic(path, content, default_mode=0o644)
    return {"path": str(path), "ok": True, "changed": True, "status": "written"}


def invalidate_integration_cache() -> None:
    with _STATUS_CACHE_LOCK:
        _STATUS_CACHE.clear()


def get_integration_status(
    *,
    home_dir: Path | None = None,
    binary_path: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Inspect live MCP & auto-detection rule/skill integration status across AGY, Hermes & Meta Muse Code."""
    home = (home_dir or Path.home()).expanduser()
    bin_path = binary_path or resolve_autobot_binary()
    cache_key = (str(home), bin_path)
    now_m = time.monotonic()
    if not force:
        with _STATUS_CACHE_LOCK:
            hit = _STATUS_CACHE.get(cache_key)
            if hit is not None and (now_m - hit[0]) < _STATUS_CACHE_TTL_SEC:
                return copy.deepcopy(hit[1])

    # 1. Antigravity (AGY)
    agy_mcp_path = home / ".gemini" / "config" / "mcp_config.json"
    agy_rule_path = home / ".gemini" / "config" / "rules" / "zoth-autobot.md"
    agy_skill_path = home / ".gemini" / "config" / "skills" / "zoth-autobot" / "SKILL.md"
    agy_mcp_ok = False
    if agy_mcp_path.is_file():
        try:
            d = json.loads(agy_mcp_path.read_text(encoding="utf-8"))
            agy_mcp_ok = isinstance((d.get("mcpServers") or {}).get(MCP_SERVER_KEY), dict)
        except Exception:
            agy_mcp_ok = False
    agy_rule_ok = agy_rule_path.is_file()
    agy_skill_ok = agy_skill_path.is_file()

    # 2. Hermes Agent (main + profiles)
    hermes_cfg = home / ".hermes" / "config.yaml"
    hermes_json = home / ".hermes" / "mcp_servers.json"
    hermes_skill = home / ".hermes" / "skills" / "autonomous-ai-agents" / "zoth-autobot" / "SKILL.md"
    hermes_yaml_ok = hermes_cfg.is_file() and _yaml_has_autobot_mcp(hermes_cfg.read_text(encoding="utf-8", errors="ignore"))
    hermes_json_ok = False
    if hermes_json.is_file():
        try:
            hd = json.loads(hermes_json.read_text(encoding="utf-8"))
            hermes_json_ok = isinstance((hd.get("mcpServers") or {}).get(MCP_SERVER_KEY), dict)
        except Exception:
            hermes_json_ok = False
    profiles_dir = home / ".hermes" / "profiles"
    prof_total = 0
    prof_linked = 0
    if profiles_dir.is_dir():
        for p in sorted(profiles_dir.iterdir()):
            pcfg = p / "config.yaml"
            if p.is_dir() and pcfg.is_file():
                prof_total += 1
                if _yaml_has_autobot_mcp(pcfg.read_text(encoding="utf-8", errors="ignore")):
                    prof_linked += 1
    hermes_skill_ok = hermes_skill.is_file()

    # 3. Meta Muse Code
    muse_cfg = home / ".config" / "muse" / "settings.json"
    muse_skill = home / ".config" / "muse" / "skills" / "zoth-autobot" / "SKILL.md"
    muse_mcp_ok = False
    if muse_cfg.is_file():
        try:
            md = json.loads(muse_cfg.read_text(encoding="utf-8"))
            muse_mcp_ok = isinstance((md.get("mcpServers") or {}).get(MCP_SERVER_KEY), dict)
        except Exception:
            muse_mcp_ok = False
    muse_skill_ok = muse_skill.is_file()

    runtimes = {
        "agy": {
            "label": "Antigravity (AGY)",
            "installed": (home / ".gemini").is_dir(),
            "mcp_registered": agy_mcp_ok,
            "rule_installed": agy_rule_ok,
            "skill_installed": agy_skill_ok,
            "ready": agy_mcp_ok and agy_rule_ok and agy_skill_ok,
            "paths": {
                "mcp_config": str(agy_mcp_path),
                "rule": str(agy_rule_path),
                "skill": str(agy_skill_path),
            },
        },
        "hermes": {
            "label": "Hermes Agent",
            "installed": (home / ".hermes").is_dir(),
            "mcp_registered": hermes_yaml_ok and hermes_json_ok,
            "yaml_registered": hermes_yaml_ok,
            "json_registered": hermes_json_ok,
            "profiles_linked": prof_linked,
            "profiles_total": prof_total,
            "skill_installed": hermes_skill_ok,
            "ready": (hermes_yaml_ok or not hermes_cfg.is_file()) and hermes_json_ok and hermes_skill_ok,
            "paths": {
                "config_yaml": str(hermes_cfg),
                "mcp_servers_json": str(hermes_json),
                "skill": str(hermes_skill),
            },
        },
        "muse": {
            "label": "Meta Muse Code",
            "installed": (home / ".config" / "muse").is_dir() or (home / ".local" / "share" / "muse").is_dir(),
            "mcp_registered": muse_mcp_ok,
            "skill_installed": muse_skill_ok,
            "ready": muse_mcp_ok and muse_skill_ok,
            "paths": {
                "settings_json": str(muse_cfg),
                "skill": str(muse_skill),
            },
        },
    }
    result = {
        "ok": True,
        "binary_path": bin_path,
        "daemon_url": AUTOBOT_URL,
        "all_ready": all(r["ready"] for r in runtimes.values()),
        "ready_count": sum(1 for r in runtimes.values() if r["ready"]),
        "total_runtimes": len(runtimes),
        "runtimes": runtimes,
    }
    with _STATUS_CACHE_LOCK:
        if len(_STATUS_CACHE) > 16:
            _STATUS_CACHE.clear()
        _STATUS_CACHE[cache_key] = (time.monotonic(), copy.deepcopy(result))
    return result


def install_runtime_integrations(
    *,
    runtimes: list[str] | None = None,
    home_dir: Path | None = None,
    binary_path: str | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Non-destructively wire Zoth AutoBot MCP + auto-detection rules/skills into AGY, Hermes & Meta Muse Code."""
    home = (home_dir or Path.home()).expanduser()
    bin_path = binary_path or resolve_autobot_binary()
    targets = {r.strip().lower() for r in (runtimes or ["agy", "hermes", "muse"]) if r and r.strip()}
    if "all" in targets or not targets:
        targets = {"agy", "hermes", "muse"}

    results: dict[str, Any] = {}

    if "agy" in targets:
        agy_steps = [
            _merge_json_mcp(home / ".gemini" / "config" / "mcp_config.json", binary_path=bin_path, dry_run=dry_run),
            _ensure_markdown_file(home / ".gemini" / "config" / "rules" / "zoth-autobot.md", _STANDING_RULE_MD, dry_run=dry_run),
            _ensure_markdown_file(home / ".gemini" / "config" / "skills" / "zoth-autobot" / "SKILL.md", _SKILL_MD, dry_run=dry_run),
        ]
        results["agy"] = {"ok": all(s.get("ok") for s in agy_steps), "steps": agy_steps}

    if "hermes" in targets:
        h_steps = [
            _merge_hermes_yaml_mcp(home / ".hermes" / "config.yaml", binary_path=bin_path, dry_run=dry_run),
            _merge_json_mcp(home / ".hermes" / "mcp_servers.json", binary_path=bin_path, dry_run=dry_run),
            _ensure_markdown_file(
                home / ".hermes" / "skills" / "autonomous-ai-agents" / "zoth-autobot" / "SKILL.md",
                _SKILL_MD,
                dry_run=dry_run,
            ),
        ]
        profiles_dir = home / ".hermes" / "profiles"
        if profiles_dir.is_dir():
            for p in sorted(profiles_dir.iterdir()):
                pcfg = p / "config.yaml"
                if p.is_dir() and pcfg.is_file():
                    h_steps.append(_merge_hermes_yaml_mcp(pcfg, binary_path=bin_path, dry_run=dry_run))
        results["hermes"] = {"ok": all(s.get("ok") for s in h_steps), "steps": h_steps}

    if "muse" in targets:
        m_steps = [
            _merge_json_mcp(home / ".config" / "muse" / "settings.json", binary_path=bin_path, dry_run=dry_run),
            _ensure_markdown_file(
                home / ".config" / "muse" / "skills" / "zoth-autobot" / "SKILL.md",
                _SKILL_MD,
                dry_run=dry_run,
            ),
        ]
        results["muse"] = {"ok": all(s.get("ok") for s in m_steps), "steps": m_steps}

    invalidate_integration_cache()
    status_after = get_integration_status(home_dir=home, binary_path=bin_path, force=True)
    return {
        "ok": all(v.get("ok") for v in results.values()),
        "dry_run": bool(dry_run),
        "binary_path": bin_path,
        "results": results,
        "status": status_after,
    }
