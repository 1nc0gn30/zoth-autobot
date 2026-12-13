"""Zoth AutoBot v4.0.0 tests — Bot CRUD/Trash/Activity, Media Security, Auto-Route, Corpus Backfill, Runtime Integrator & 18 MCP Tools."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import backfill
import bot_activity
import bridge
import cli
import context_monitor
import governor
import mcp_server
import runtime_integrator
import server


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    ws_root = tmp_path / "workspaces"
    ws_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("ZOTH_AUTOBOT_DATA_DIR", str(data_dir))
    monkeypatch.setenv("ZOTH_AUTOBOT_WORKSPACE_ROOT", str(ws_root))
    monkeypatch.setenv("ZOTH_AUTOBOT_TEST_MODE", "1")
    monkeypatch.delenv("ZOTH_BOT_OS_URL", raising=False)
    bridge.invalidate_bot_os_cache()
    return tmp_path


def _make_sample_repo(base_dir: Path, name: str = "orbital-atlas") -> Path:
    repo = base_dir / name
    repo.mkdir(parents=True, exist_ok=True)
    (repo / "pyproject.toml").write_text("[project]\nname='orbital-atlas'\n", encoding="utf-8")
    (repo / "app.py").write_text("print('orbital')\n", encoding="utf-8")
    assets = repo / "assets"
    assets.mkdir(exist_ok=True)
    # Minimal 1x1 PNG header bytes
    (assets / "preview.png").write_bytes(
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    )
    (assets / "badge.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'><rect width='10' height='10'/></svg>", encoding="utf-8")
    subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "ci@nullai.tech"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.name", "CI Bot"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "add", "."], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "feat: initial orbital atlas engine"], cwd=repo, check=True, capture_output=True)
    return repo


def test_bot_crud_trash_restore_and_activity_feed(isolated_env: Path) -> None:
    repo = _make_sample_repo(isolated_env / "workspaces", "orbital-atlas")

    created = bridge.create_custom_bot(
        {
            "name": "Orbital Atlas",
            "archetype_id": "systems_daemon",
            "project_path": str(repo),
            "domain": "atlas.nullai.tech",
            "default_engine": "agy",
            "keywords": "orbital-atlas, telemetry, daemon",
            "pinned_memories": ["Always run pytest before deploy"],
            "guardrails": ["Never bind 0.0.0.0"],
            "verified_commands": ["pytest -q"],
        },
        sync_to_bot_os=False,
    )
    assert created["ok"] is True
    bid = created["bot"]["id"]
    assert bid == "orbital-atlas"

    # Update bot
    upd = bridge.update_bot(
        bid,
        {
            "tagline": "Hardened Orbital Telemetry Specialist",
            "pinned_memories": ["Always run pytest before deploy", "Keep RSS under 128MB"],
        },
        sync_to_bot_os=False,
    )
    assert upd["ok"] is True
    assert upd["bot"]["tagline"] == "Hardened Orbital Telemetry Specialist"
    assert len(upd["bot"]["pinned_memories"]) == 2

    # Soft delete -> Trash
    deleted = bridge.delete_bot(bid, reason="Testing trash recovery", sync_to_bot_os=False)
    assert deleted["ok"] is True
    assert deleted["hard_delete"] is False
    trash = bridge.list_deleted_bots()
    assert any(t["id"] == bid for t in trash)
    assert not any(b["id"] == bid for b in bridge.get_unified_bots()["bots"])

    # 1-click Restore from Trash
    restored = bridge.restore_bot(bid, sync_to_bot_os=False)
    assert restored["ok"] is True
    assert any(b["id"] == bid for b in bridge.get_unified_bots()["bots"])
    assert not any(t["id"] == bid for t in bridge.list_deleted_bots())

    # Activity feed recorded MADE -> UPDATED -> DELETED -> RESTORED
    acts = bridge.list_bot_activity(limit=20, bot_id=bid)
    actions = {a["action"] for a in acts}
    assert {"MADE", "UPDATED", "DELETED", "RESTORED"}.issubset(actions)

    # Hard delete permanently purges
    purged = bridge.delete_bot(bid, sync_to_bot_os=False, hard_delete=True)
    assert purged["ok"] is True
    assert purged["hard_delete"] is True
    assert not any(t["id"] == bid for t in bridge.list_deleted_bots())


def test_bot_activity_git_media_and_traversal_confinement(isolated_env: Path) -> None:
    repo = _make_sample_repo(isolated_env / "workspaces", "media-forge")
    outside_secret = isolated_env / "secret.png"
    outside_secret.write_bytes(b"\x89PNG\r\n\x1a\n")
    escape_link = repo / "assets" / "escape.png"
    escape_link.symlink_to(outside_secret)

    ga = bot_activity.scan_workspace_git_activity(str(repo))
    assert ga["available"] is True
    assert ga["branch"] == "main"
    assert len(ga["recent_commits"]) == 1
    assert any(f["path"] == "app.py" for f in ga["touched_files"])

    media = bot_activity.scan_workspace_media(str(repo), "media-forge")
    rel_paths = {m["rel_path"] for m in media}
    assert "assets/preview.png" in rel_paths
    assert "assets/badge.svg" in rel_paths
    assert "assets/escape.png" not in rel_paths  # symlinks skipped!

    bot_rec = {"id": "media-forge", "name": "Media Forge", "project_path": str(repo)}
    resolved_png, mime_png = bot_activity.resolve_safe_bot_media_path(bot_rec, "assets/preview.png")
    assert resolved_png.name == "preview.png" and mime_png == "image/png"

    # Security checks: traversal, absolute path, NUL, symlink, disallowed ext
    for bad in ("../secret.png", "/etc/passwd", "assets/\x00preview.png", "assets/escape.png", "app.py"):
        assert bot_activity.resolve_safe_bot_media_path(bot_rec, bad) is None

    workspaces = bot_activity.list_available_workspaces(limit=20)
    assert any(w["slug"] == "media-forge" for w in workspaces)


def test_route_prompt_to_bot_all_branches(isolated_env: Path) -> None:
    repo = _make_sample_repo(isolated_env / "workspaces", "quantum-bus")
    existing = [
        {
            "id": "quantum-bus",
            "name": "Quantum Bus",
            "project_path": str(repo),
            "domain": "qbus.nullai.tech",
            "archetype_label": "Systems & Daemon Architect",
            "keywords": ["quantum-bus", "broker", "ipc"],
            "pinned_memories": ["Keep zero-copy ring buffer aligned"],
            "guardrails": ["Never block IO thread"],
            "verified_commands": ["pytest -q"],
            "system_prompt": "You own Quantum Bus.",
        }
    ]

    # 1. USE_EXISTING_BOT on workspace match
    use_res = governor.route_prompt_to_bot(
        "Fix ring buffer overflow in broker.py",
        workspace_path=str(repo),
        runtime="agy",
        existing_bots=existing,
        turn_count=2,
        mutation_count=1,
    )
    assert use_res["ok"] is True
    assert use_res["action"] == "USE_EXISTING_BOT"
    assert use_res["matched_bot"]["id"] == "quantum-bus"
    assert "<ZOTH_AUTOBOT_ACTIVE_BOT" in use_res["injectable_context"]

    # 2. NO_BOT_NEEDED on general Q&A
    qa_res = governor.route_prompt_to_bot(
        "How do I reverse a dictionary in Python?",
        workspace_path="",
        runtime="hermes",
        existing_bots=existing,
        turn_count=1,
        mutation_count=0,
    )
    assert qa_res["ok"] is True
    assert qa_res["action"] == "NO_BOT_NEEDED"
    assert qa_res["matched_bot"] is None

    # 3. FORGE_NEW_BOT on novel deep project
    forge_res = governor.route_prompt_to_bot(
        "Build Unity Meta Quest OpenXR combat shaders in ~/NullAITech/starlight-vr with 60fps benchmarks",
        workspace_path="",
        runtime="muse",
        existing_bots=existing,
        turn_count=6,
        mutation_count=6,
    )
    assert forge_res["ok"] is True
    assert forge_res["action"] == "FORGE_NEW_BOT"
    assert forge_res["suggested_blueprint"] is not None


def test_backfill_clusters_multi_runtime_and_respects_trash(isolated_env: Path) -> None:
    repo = _make_sample_repo(isolated_env / "workspaces", "helios-engine")
    snaps = [
        context_monitor.build_synthetic_snapshot({
            "session_id": "agy:bf-1",
            "runtime": "agy",
            "prompt": f"Build daemon routes and pytest suite in ~/NullAITech/helios-engine ({repo})",
            "project_path": str(repo),
            "context_fill_ratio": 0.45,
            "turn_count": 5,
            "mutation_count": 4,
            "error_count": 1,
        }),
        context_monitor.build_synthetic_snapshot({
            "session_id": "muse:bf-2",
            "runtime": "muse",
            "prompt": f"Refine shader pipeline in ~/NullAITech/helios-engine ({repo})",
            "project_path": str(repo),
            "context_fill_ratio": 0.52,
            "turn_count": 4,
            "mutation_count": 3,
            "error_count": 1,
        }),
        # Subagent & noise must be filtered out
        context_monitor.build_synthetic_snapshot({
            "session_id": "agy:sub-noise",
            "runtime": "agy",
            "prompt": f"Subagent worker in ~/NullAITech/helios-engine ({repo})",
            "project_path": str(repo),
            "is_subagent": True,
            "turn_count": 3,
            "mutation_count": 2,
        }),
    ]

    preview = backfill.run_corpus_backfill(custom_snapshots=snaps, apply=False, sync_to_bot_os=False)
    assert preview["ok"] is True
    assert preview["dry_run"] is True
    assert preview["summary"]["scanned_sessions"] == 3
    assert any(c["slug"] == "helios-engine" and c["action"] == "FORGE_BOT" and set(c["runtimes"]) == {"agy", "muse"} for c in preview["candidates"])

    applied = backfill.run_corpus_backfill(custom_snapshots=snaps, apply=True, sync_to_bot_os=False)
    assert applied["ok"] is True
    assert applied["dry_run"] is False
    assert applied["summary"]["applied_count"] >= 1
    assert any(b["id"] == "helios-engine" for b in bridge.get_unified_bots()["bots"])

    # Soft-delete -> backfill must skip trashed bot by default
    bridge.delete_bot("helios-engine", reason="user deleted", sync_to_bot_os=False)
    preview2 = backfill.run_corpus_backfill(custom_snapshots=snaps, apply=False, sync_to_bot_os=False)
    cand2 = next(c for c in preview2["candidates"] if c["slug"] == "helios-engine")
    assert cand2["action"] == "SKIPPED_TRASHED"


def test_runtime_integrator_isolated_home_all_three_runtimes(tmp_path: Path) -> None:
    fake_home = tmp_path / "home"
    (fake_home / ".gemini" / "config").mkdir(parents=True)
    (fake_home / ".gemini" / "config" / "mcp_config.json").write_text(
        json.dumps({"mcpServers": {"memory": {"command": "npx", "args": ["-y", "mem"]}}}),
        encoding="utf-8",
    )
    (fake_home / ".hermes" / "profiles" / "builder").mkdir(parents=True)
    (fake_home / ".hermes" / "config.yaml").write_text(
        "model:\n  default: demo\nmcp_servers:\n  existing:\n    command: echo\n",
        encoding="utf-8",
    )
    (fake_home / ".hermes" / "profiles" / "builder" / "config.yaml").write_text(
        "model:\n  default: demo\n",
        encoding="utf-8",
    )
    (fake_home / ".config" / "muse").mkdir(parents=True)
    (fake_home / ".config" / "muse" / "settings.json").write_text("{}", encoding="utf-8")

    st0 = runtime_integrator.get_integration_status(home_dir=fake_home, binary_path="/usr/local/bin/zoth-autobot")
    assert st0["all_ready"] is False
    assert st0["ready_count"] == 0

    res1 = runtime_integrator.install_runtime_integrations(home_dir=fake_home, binary_path="/usr/local/bin/zoth-autobot")
    assert res1["ok"] is True
    assert res1["status"]["all_ready"] is True
    assert res1["status"]["ready_count"] == 3
    assert res1["status"]["runtimes"]["hermes"]["profiles_linked"] == 1
    assert (fake_home / ".config" / "muse" / "skills" / "zoth-autobot" / "SKILL.md").is_file()
    assert (fake_home / ".gemini" / "config" / "rules" / "zoth-autobot.md").is_file()

    # Preserve existing MCP servers
    agy_cfg = json.loads((fake_home / ".gemini" / "config" / "mcp_config.json").read_text(encoding="utf-8"))
    assert "memory" in agy_cfg["mcpServers"]
    assert "zoth-autobot" in agy_cfg["mcpServers"]

    # Idempotent second pass
    res2 = runtime_integrator.install_runtime_integrations(home_dir=fake_home, binary_path="/usr/local/bin/zoth-autobot")
    assert res2["ok"] is True
    assert res2["status"]["ready_count"] == 3


def test_http_v400_endpoints_svg_sandbox_cli_and_18_mcp_tools(isolated_env: Path) -> None:
    repo = _make_sample_repo(isolated_env / "workspaces", "v4-http-bot")

    httpd = server.create_server("127.0.0.1", 0)
    port = httpd.server_address[1]
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"

    def _req(path: str, body: dict | None = None) -> tuple[int, bytes, dict[str, str]]:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(f"{base}{path}", data=data, headers=headers, method="POST" if data is not None else "GET")
        try:
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                return resp.status, resp.read(), {k.lower(): v for k, v in resp.headers.items()}
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), {k.lower(): v for k, v in exc.headers.items()}

    try:
        # 1. Create custom bot via HTTP
        st, raw, _ = _req("/api/bots/create", {
            "name": "V4 Http Bot",
            "project_path": str(repo),
            "archetype_id": "systems_daemon",
            "sync_to_bot_os": False,
        })
        assert st in (200, 201)
        created = json.loads(raw)
        assert created["ok"] is True
        bid = created["bot"]["id"]

        # 2. Bot dossier detail
        st, raw, _ = _req(f"/api/bots/{bid}/detail")
        assert st == 200
        det = json.loads(raw)
        assert det["ok"] is True
        assert det["git_activity"]["branch"] == "main"
        assert len(det["media"]) >= 2

        # 3. Safe media preview + SVG CSP sandbox + traversal rejection
        st, raw_svg, hdrs_svg = _req(f"/api/bots/{bid}/media?file=assets/badge.svg")
        assert st == 200
        assert "sandbox" in hdrs_svg.get("content-security-policy", "")
        assert b"<svg" in raw_svg

        st_bad, _, _ = _req(f"/api/bots/{bid}/media?file=../../etc/passwd")
        assert st_bad in (400, 403, 404)

        # 4. Route via HTTP
        st, raw, _ = _req("/api/route", {"prompt": "Fix app.py", "workspace_path": str(repo), "runtime": "agy", "turn_count": 2, "mutation_count": 1})
        assert st == 200
        routed = json.loads(raw)
        assert routed["action"] == "USE_EXISTING_BOT"
        assert routed["matched_bot"]["id"] == bid

        # 5. Update -> Delete -> Trash -> Restore via HTTP
        st, raw, _ = _req(f"/api/bots/{bid}/update", {"tagline": "Updated via HTTP"})
        assert st == 200 and json.loads(raw)["bot"]["tagline"] == "Updated via HTTP"

        st, raw, _ = _req(f"/api/bots/{bid}/delete", {"reason": "http delete test"})
        assert st == 200
        st, raw, _ = _req("/api/bots/deleted")
        assert st == 200 and any(b["id"] == bid for b in json.loads(raw)["bots"])

        st, raw, _ = _req(f"/api/bots/{bid}/restore", {})
        assert st == 200 and json.loads(raw)["ok"] is True

        # 6. Activity, Workspaces & Integrations endpoints
        st, raw, _ = _req("/api/bots/activity?limit=20")
        assert st == 200 and len(json.loads(raw)["activity"]) >= 4

        st, raw, _ = _req("/api/workspaces")
        assert st == 200 and any(w["slug"] == "v4-http-bot" for w in json.loads(raw)["workspaces"])

        st, raw, _ = _req("/api/integrations")
        assert st == 200 and "agy" in json.loads(raw)["runtimes"]

        # 6b. HTTP backfill dry-run
        st, raw, _ = _req("/api/backfill", {"apply": False, "max_age_days": 30})
        assert st == 200 and json.loads(raw)["ok"] is True

        # 7. CLI local smoke for v4.0.0 subcommands
        assert cli.run_cli(["--local", "route", "Fix app.py", "--cwd", str(repo), "--table"]) == 0
        assert cli.run_cli(["--local", "bot-activity", "--table"]) == 0
        assert cli.run_cli(["--local", "backfill", "--days", "30", "--table"]) == 0

        # 8. 18 MCP tools verification
        assert len(mcp_server.TOOLS) == 18
        r_mcp = mcp_server.execute_tool("autobot_route_bot", {"prompt": "Fix app.py", "workspace_path": str(repo), "runtime": "muse"})
        assert r_mcp["action"] == "USE_EXISTING_BOT"
        for studio_mode in ("list", "deleted", "activity", "workspaces", "integrations"):
            m_res = mcp_server.execute_tool("autobot_bot_studio", {"mode": studio_mode})
            assert m_res["ok"] is True
        s_mcp = mcp_server.execute_tool("autobot_bot_studio", {"mode": "detail", "bot_id": bid})
        assert s_mcp["ok"] is True and s_mcp["bot"]["id"] == bid
        b_mcp = mcp_server.execute_tool("autobot_backfill_corpus", {"apply": False, "max_age_days": 30})
        assert b_mcp["ok"] is True and b_mcp["dry_run"] is True
    finally:
        httpd.shutdown()
        httpd.server_close()
