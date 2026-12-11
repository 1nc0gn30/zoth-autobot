#!/opt/zothos-ai-env/bin/python3
"""
Zoth AutoBot v2.0.0 — Dynamic Archetype & Git-Enriched Bot Identity Synthesizer.

Solves "WHAT to be as a bot": fuses live context-window file extensions,
stack telemetry, verified commands, error pitfalls, AND real git/manifest
workspace intelligence (active branch, recent commits, build scripts) into
an exact specialist bot archetype, concrete system prompt, and pinned memories.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from context_monitor import SessionSnapshot
import git_enricher

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def slugify(raw: str) -> str:
    clean = _SLUG_RE.sub("-", (raw or "").lower().replace("&", " and ")).strip("-")
    return clean[:48] or "project-bot"


@dataclass(frozen=True)
class ArchetypeSpec:
    id: str
    label: str
    default_engine: str
    default_model: str
    color: str
    accent_color: str
    mission: str
    invariants: tuple[str, ...]


ARCHETYPES: dict[str, ArchetypeSpec] = {
    "mobile_native": ArchetypeSpec(
        id="mobile_native",
        label="Mobile Native Engineer",
        default_engine="agy",
        default_model="gemini-4-neon-high",
        color="#111622",
        accent_color="#D4AF37",
        mission="Own native Android/iOS builds, WebView bridges, lifecycle safety, permissions, Lint parity, and signed APK OTA delivery.",
        invariants=(
            "Run JVM unit tests and Android Lint (0 Errors) before shipping any APK.",
            "Keep WebView bridges backward-compatible and verify mobile 390px visual layout via headless capture.",
        ),
    ),
    "systems_daemon": ArchetypeSpec(
        id="systems_daemon",
        label="Systems & Daemon Architect",
        default_engine="agy",
        default_model="gemini-4-neon-high",
        color="#121B24",
        accent_color="#34D399",
        mission="Own local HTTP/SSE daemons, systemd user units, Tailscale HTTPS bindings, CLI binaries, and zero-dependency reliability.",
        invariants=(
            "Never replace live API daemons with static file servers; preserve /health and /api/* contracts.",
            "Keep CLI wrappers synchronized across ~/.local/bin, /usr/local/bin, and ZothOS chroot.",
        ),
    ),
    "web_growth": ArchetypeSpec(
        id="web_growth",
        label="Full-Stack Web & Growth Operator",
        default_engine="hermes",
        default_model="gemini-3.8-flash-high",
        color="#0E4B39",
        accent_color="#D6A24A",
        mission="Own bespoke frontend architecture, SEO/AEO Schema.org graphs, Netlify builds, responsive multi-viewport UX, and conversion hygiene.",
        invariants=(
            "Verify zero horizontal overflow across 375px, 768px, and 1440px and zero console errors.",
            "Maintain 100% open-access tools with clean Buy Us a Coffee + Solana tip attribution.",
        ),
    ),
    "game_sim": ArchetypeSpec(
        id="game_sim",
        label="Game & Simulation Engineer",
        default_engine="agy",
        default_model="claude-opus-5-5-high",
        color="#1E162B",
        accent_color="#F59E0B",
        mission="Own 3D/2D rendering pipelines, physics/AI combat loops, shaders, asset pipelines, and frame-rate stability.",
        invariants=(
            "Profile frame budget and memory allocations; preserve deterministic simulation state.",
            "Verify visual rendering and shader compilation with zero runtime exceptions.",
        ),
    ),
    "security_audit": ArchetypeSpec(
        id="security_audit",
        label="Security & Sentinel Auditor",
        default_engine="agy",
        default_model="claude-sonnet-5-5-high",
        color="#2B141A",
        accent_color="#EF4444",
        mission="Own threat modeling, sandbox isolation, allowlists, auth/CORS boundaries, and deterministic defensive rules.",
        invariants=(
            "Reject untrusted path traversal, wildcard origins, and unauthenticated host mutations.",
            "Verify every boundary with negative test cases before declaring hardened.",
        ),
    ),
    "ai_memory": ArchetypeSpec(
        id="ai_memory",
        label="AI Agent & Memory Orchestrator",
        default_engine="agy",
        default_model="gemini-4-neon-high",
        color="#141824",
        accent_color="#D4AF37",
        mission="Own context-window governance, multi-agent orchestration, memory compaction/recall, and calibration telemetry.",
        invariants=(
            "Measure real token pressure and decision accuracy; avoid brittle keyword-only heuristics.",
            "Distill concrete facts, verified commands, and pitfalls before context compaction.",
        ),
    ),
    "content_social": ArchetypeSpec(
        id="content_social",
        label="Content & Distribution Engine",
        default_engine="hermes",
        default_model="gemini-3.8-flash-high",
        color="#2A1E17",
        accent_color="#E85D3F",
        mission="Own release messaging, playbooks, motion showreels, social scheduling, and concrete technical storytelling.",
        invariants=(
            "Use concrete metrics, verified hashes, and mechanics; ban vague marketing hype adjectives.",
            "Dry-run social automation playbooks before live dispatch.",
        ),
    ),
    "client_ops": ArchetypeSpec(
        id="client_ops",
        label="Product & Client Operations Lead",
        default_engine="hermes",
        default_model="gemini-3.8-flash-high",
        color="#14231D",
        accent_color="#CBA35C",
        mission="Own brand deliverables, domain/site deployments, local SEO, fulfillment workflows, and isolated client context.",
        invariants=(
            "Keep client brand assets, NAP data, and operational facts isolated under this bot's memory tag.",
            "Verify live domain health and mobile UX after every deployment.",
        ),
    ),
}

_EXT_TO_ARCH: dict[str, str] = {
    "java": "mobile_native",
    "kt": "mobile_native",
    "gradle": "mobile_native",
    "xml": "mobile_native",
    "cs": "game_sim",
    "unity": "game_sim",
    "glsl": "game_sim",
    "wgsl": "game_sim",
    "py": "systems_daemon",
    "sh": "systems_daemon",
    "sql": "systems_daemon",
    "jsx": "web_growth",
    "tsx": "web_growth",
    "html": "web_growth",
    "css": "web_growth",
    "toml": "web_growth",
}


def classify_archetype(
    snapshot: SessionSnapshot,
    *,
    repo_info: dict[str, Any] | None = None,
) -> tuple[ArchetypeSpec, ArchetypeSpec | None, float]:
    """Determine primary + optional secondary bot archetype and confidence (0..1)."""
    scores: dict[str, float] = {k: 0.0 for k in ARCHETYPES}

    for k, count in (snapshot.stack_signals or {}).items():
        if k in scores:
            scores[k] += float(count) * 1.4

    for ext, count in (snapshot.extensions or {}).items():
        arch_id = _EXT_TO_ARCH.get(ext.lower())
        if arch_id:
            scores[arch_id] += float(count) * 1.8

    if repo_info and repo_info.get("available"):
        for hint in repo_info.get("stack_hints") or []:
            if hint in scores:
                scores[hint] += 3.2

    if snapshot.domain:
        scores["web_growth"] += 3.0
        scores["client_ops"] += 2.5

    if snapshot.ports:
        scores["systems_daemon"] += 3.0

    ent_low = (snapshot.dominant_entity or "").lower()
    if any(tok in ent_low for tok in ("bot", "agent", "vault", "memory", "swarm", "hermes", "agy")):
        scores["ai_memory"] += 4.5
    if any(tok in ent_low for tok in ("war", "game", "sim", "voxel", "3d")):
        scores["game_sim"] += 5.0
    if any(tok in ent_low for tok in ("sentinel", "guard", "jail", "firewall", "audit", "yara")):
        scores["security_audit"] += 5.0
    if any(tok in ent_low for tok in ("curb", "hatch", "hush", "store", "shop")):
        scores["client_ops"] += 5.5

    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    primary_id, primary_val = ranked[0]
    secondary_id, secondary_val = ranked[1] if len(ranked) > 1 else ("", 0.0)

    if primary_val <= 0.0:
        primary_id = "systems_daemon" if snapshot.workspace_path else "ai_memory"
        confidence = 0.45
        secondary = None
    else:
        total_top = primary_val + max(secondary_val, 0.5)
        confidence = round(min(0.98, max(0.50, primary_val / total_top)), 2)
        secondary = ARCHETYPES[secondary_id] if secondary_val >= primary_val * 0.45 and secondary_val >= 3.0 else None

    return ARCHETYPES[primary_id], secondary, confidence


def _humanize_entity_name(entity: str, domain: str) -> str:
    raw = (entity or "").strip()
    if not raw and domain:
        raw = domain.split(".")[0]
    if not raw:
        return "Focused Project"
    special_full = {
        "hatchvb": "HatchVB",
        "coastalcurb": "Coastal Curb",
        "hushvb": "Hush VB",
        "zoth-bot-os": "Zoth Bot OS",
        "zoth-autobot": "Zoth AutoBot",
        "netlify-bot": "Cove Netlify Bot",
    }
    if raw.lower() in special_full:
        return special_full[raw.lower()]
    parts = re.split(r"[-_.\s]+", raw)
    special = {"os": "OS", "ai": "AI", "ui": "UI", "ux": "UX", "api": "API", "cli": "CLI", "vb": "VB", "agy": "AGY", "mcp": "MCP", "seo": "SEO", "aeo": "AEO", "v2": "v2", "v3": "v3"}
    out = [special.get(p.lower(), p.capitalize()) for p in parts if p]
    return " ".join(out) or "Focused Project"


def synthesize_bot_blueprint(
    snapshot: SessionSnapshot,
    *,
    matched_existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compile a git-enriched, context-distilled Project Bot blueprint."""
    repo_info = git_enricher.enrich_workspace(snapshot.workspace_path) if snapshot.workspace_path else {"available": False}
    primary, secondary, arch_conf = classify_archetype(snapshot, repo_info=repo_info)

    if matched_existing:
        bot_id = str(matched_existing.get("id") or slugify(snapshot.dominant_entity or snapshot.title))
        name = str(matched_existing.get("name") or _humanize_entity_name(snapshot.dominant_entity, snapshot.domain))
    else:
        raw_ent = snapshot.dominant_entity or (snapshot.domain.split(".")[0] if snapshot.domain else "") or snapshot.title[:32]
        bot_id = slugify(raw_ent)
        name = _humanize_entity_name(raw_ent, snapshot.domain)

    memory_tag = f"bot:{bot_id}"
    role_title = f"{primary.label}" + (f" + {secondary.label}" if secondary else "")
    tagline = f"{role_title} for {name}"

    # Merge session verified commands + manifest-inferred build/test commands
    all_cmds: list[str] = []
    for c in [*(snapshot.verified_commands or []), *(repo_info.get("inferred_commands") or [])]:
        clean_c = str(c or "").strip()
        if clean_c and clean_c not in all_cmds:
            all_cmds.append(clean_c)

    prompt_lines = [
        f"You are the dedicated {role_title} bot for {name} (memory tag: {memory_tag}).",
        f"Mission: {primary.mission}",
    ]
    if snapshot.workspace_path:
        branch_note = f" (branch: {repo_info['branch']})" if repo_info.get("branch") else ""
        prompt_lines.append(f"Primary workspace: {snapshot.workspace_path}{branch_note}.")
    if len(snapshot.family_members) > 1:
        prompt_lines.append(f"Unified project family: {', '.join(snapshot.family_members[:5])}.")
    if snapshot.domain:
        prompt_lines.append(f"Canonical domain: https://{snapshot.domain}/.")
    if snapshot.ports:
        prompt_lines.append(f"Active local ports: {', '.join(':' + p for p in snapshot.ports[:3])}.")
    if repo_info.get("manifests"):
        prompt_lines.append(f"Detected manifests: {', '.join(repo_info['manifests'])}.")
    if snapshot.key_files:
        prompt_lines.append(f"Core active files: {', '.join(snapshot.key_files[:5])}.")
    if all_cmds:
        prompt_lines.append(f"Verification gates: {' | '.join(all_cmds[:4])}.")
    prompt_lines.append("Operating invariants:")
    for inv in primary.invariants:
        prompt_lines.append(f"- {inv}")
    if snapshot.pitfalls:
        prompt_lines.append(f"- Avoid known session pitfalls: {snapshot.pitfalls[0]}")

    pinned_memories: list[str] = []
    if snapshot.workspace_path or snapshot.domain:
        loc_parts = []
        if snapshot.workspace_path:
            loc_parts.append(f"repo={snapshot.workspace_path}")
        if repo_info.get("branch"):
            loc_parts.append(f"branch={repo_info['branch']}")
        if snapshot.domain:
            loc_parts.append(f"domain=https://{snapshot.domain}/")
        if snapshot.ports:
            loc_parts.append(f"ports={','.join(snapshot.ports[:3])}")
        pinned_memories.append(f"[{primary.label}] Scope anchored: {'; '.join(loc_parts)}.")
    if len(snapshot.family_members) > 1:
        pinned_memories.append(f"Multi-repo product family unified: {', '.join(snapshot.family_members[:6])}.")
    if snapshot.key_files:
        pinned_memories.append(f"High-activity files: {', '.join(snapshot.key_files[:6])}.")
    if all_cmds:
        pinned_memories.append(f"Verified build/test checks: {' ; '.join(all_cmds[:4])}.")
    if repo_info.get("recent_commits"):
        pinned_memories.append(f"Latest git state: {repo_info['recent_commits'][0]}")
    for pit in snapshot.pitfalls[:2]:
        pinned_memories.append(f"Learned guardrail (observed error): {pit}")
    if snapshot.user_prompts:
        pinned_memories.append(f"Active objective: {snapshot.user_prompts[-1][:220]}")

    keywords: list[str] = []
    for cand in (bot_id, name.lower(), snapshot.domain.lower(), *(snapshot.family_members or []), *(snapshot.entity_counts.keys())):
        clean_kw = str(cand or "").strip().lower()
        if len(clean_kw) >= 3 and clean_kw not in keywords:
            keywords.append(clean_kw)
        if len(keywords) >= 12:
            break

    return {
        "id": bot_id,
        "name": name,
        "archetype": primary.id,
        "archetype_label": primary.label,
        "secondary_archetype": secondary.id if secondary else None,
        "secondary_archetype_label": secondary.label if secondary else None,
        "archetype_confidence": arch_conf,
        "role_title": role_title,
        "tagline": tagline,
        "project_path": snapshot.workspace_path,
        "domain": snapshot.domain,
        "memory_tag": memory_tag,
        "default_engine": primary.default_engine,
        "default_model": primary.default_model,
        "color": primary.color,
        "accent_color": primary.accent_color,
        "keywords": keywords,
        "system_prompt": "\n".join(prompt_lines),
        "key_files": snapshot.key_files[:6],
        "verified_commands": all_cmds[:5],
        "guardrails": list(primary.invariants) + snapshot.pitfalls[:2],
        "pinned_memories": pinned_memories[:7],
        "repo_enrichment": repo_info if repo_info.get("available") else None,
        "auto_created": True,
    }
