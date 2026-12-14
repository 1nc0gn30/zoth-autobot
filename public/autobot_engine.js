/* Zoth AutoBot Shared Pure Engine (Browser + Node.js UMD, zero dependencies) */
(function (root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.ZothAutoBotEngine = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  function esc(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function safeToken(str, fallback = 'default') {
    const clean = String(str ?? '').replace(/[^a-zA-Z0-9_-]/g, '');
    return clean || fallback;
  }

  function fmtTokens(n) {
    const num = Number(n || 0);
    if (num >= 1000) return `${(num / 1000).toFixed(1)}k`;
    return String(Math.round(num));
  }

  function fmtEta(mins, turns) {
    if (mins == null || Number.isNaN(Number(mins))) return 'ETA STABLE';
    const m = Number(mins);
    const tPart = turns != null && !Number.isNaN(Number(turns)) ? ` · ~${Math.round(Number(turns))}t` : '';
    if (m < 1) return `<1m${tPart}`;
    if (m >= 60) return `ETA ${(m / 60).toFixed(1)}h`;
    return `ETA ${m.toFixed(m < 10 ? 1 : 0)}m${tPart}`;
  }

  function clampPolicyThresholds(raw = {}) {
    let spawn = Number(raw.spawn_threshold ?? 0.70);
    let incubate = Number(raw.incubate_threshold ?? 0.46);
    let release = Number(raw.release_threshold ?? 0.38);
    if (!Number.isFinite(spawn)) spawn = 0.70;
    if (!Number.isFinite(incubate)) incubate = 0.46;
    if (!Number.isFinite(release)) release = 0.38;
    spawn = Math.min(0.95, Math.max(0.50, spawn));
    incubate = Math.min(Number((spawn - 0.08).toFixed(3)), Math.max(0.30, incubate));
    release = Math.min(Number((incubate - 0.05).toFixed(3)), Math.max(0.20, release));
    return {
      spawn_threshold: Number(spawn.toFixed(3)),
      incubate_threshold: Number(incubate.toFixed(3)),
      release_threshold: Number(release.toFixed(3)),
    };
  }

  function renderBlueprintMarkdownClient(bp = {}) {
    const safePrompt = String(bp.system_prompt || '').replace(/```/g, "'''");
    const safeMems = (bp.pinned_memories || []).map((m) => String(m).replace(/```/g, "'''"));
    const safeCmds = (bp.verified_commands || []).map((c) => String(c).replace(/`/g, ''));
    const lines = [
      `# ${bp.name || 'Bot'} (\`${bp.memory_tag || ''}\`)`,
      '',
      `- **Archetype:** ${bp.role_title || bp.archetype_label || 'Specialist'} (${Math.round(Number(bp.archetype_confidence || 0.7) * 100)}%)`,
      `- **Default Engine / Model:** \`${bp.default_engine || 'agy'}\` / \`${bp.default_model || ''}\``,
      `- **Workspace:** \`${bp.project_path || 'n/a'}\``,
      `- **Domain:** \`${bp.domain || 'n/a'}\``,
      '',
      '## System Prompt',
      '```text',
      safePrompt,
      '```',
      '',
      '## Distilled Pinned Memories',
      ...safeMems.map((m) => `- ${m}`),
      '',
      '## Verified Command Gates',
      ...safeCmds.map((c) => `- \`${c}\``),
      '',
    ];
    return lines.join('\n');
  }

  function csvSafeCell(val) {
    let s = String(val ?? '').replace(/\r?\n/g, ' ');
    if (/^[=+\-@\t\r]/.test(s)) {
      s = `'${s}`;
    }
    if (/[",]/.test(s)) {
      return `"${s.replace(/"/g, '""')}"`;
    }
    return s;
  }

  function renderLedgerCsv(events = []) {
    const header = ['id', 'timestamp', 'type', 'action', 'bot_id', 'entity', 'session_id', 'summary'];
    const rows = [header.join(',')];
    for (const ev of (Array.isArray(events) ? events : [])) {
      const summary = ev.note || ev.bot_name || ev.mode || ev.entity || (ev.status ? `HTTP ${ev.status}` : '');
      rows.push([
        csvSafeCell(ev.id || ''),
        csvSafeCell(ev.created_at || ev.ts_iso || ev.timestamp || ''),
        csvSafeCell(ev.event || ev.type || ''),
        csvSafeCell(ev.action || ev.feedback_type || ev.mode || ''),
        csvSafeCell(ev.bot_id || ''),
        csvSafeCell(ev.entity || ''),
        csvSafeCell(ev.session_id || ''),
        csvSafeCell(summary),
      ].join(','));
    }
    return rows.join('\n') + '\n';
  }

  const OFFLINE_ARCHETYPES = [
    { id: 'mobile_native', label: 'Mobile Native Engineer', engine: 'agy', model: 'gemini-4-neon-high', mission: 'Own native Android/iOS builds, WebView bridges, lifecycle safety, permissions, Lint parity, and signed APK OTA delivery.' },
    { id: 'systems_daemon', label: 'Systems & Daemon Architect', engine: 'agy', model: 'gemini-4-neon-high', mission: 'Own local HTTP/SSE daemons, systemd user units, Tailscale HTTPS bindings, CLI binaries, and zero-dependency reliability.' },
    { id: 'web_growth', label: 'Full-Stack Web & Growth Operator', engine: 'hermes', model: 'gemini-3.8-flash-high', mission: 'Own bespoke frontend architecture, SEO/AEO Schema.org graphs, Netlify builds, responsive multi-viewport UX, and conversion hygiene.' },
    { id: 'game_sim', label: 'Game & Simulation Engineer', engine: 'agy', model: 'claude-opus-5-5-high', mission: 'Own 3D/2D rendering pipelines, physics/AI combat loops, shaders, asset pipelines, and frame-rate stability.' },
    { id: 'security_audit', label: 'Security & Sentinel Auditor', engine: 'agy', model: 'claude-sonnet-5-5-high', mission: 'Own threat modeling, sandbox isolation, allowlists, auth/CORS boundaries, and deterministic defensive rules.' },
    { id: 'ai_memory', label: 'AI Agent & Memory Orchestrator', engine: 'agy', model: 'gemini-4-neon-high', mission: 'Own context-window governance, multi-agent orchestration, memory compaction/recall, and calibration telemetry.' },
    { id: 'content_social', label: 'Content & Distribution Engine', engine: 'hermes', model: 'gemini-3.8-flash-high', mission: 'Own release messaging, playbooks, motion showreels, social scheduling, and concrete technical storytelling.' },
    { id: 'client_ops', label: 'Product & Client Operations Lead', engine: 'hermes', model: 'gemini-3.8-flash-high', mission: 'Own brand deliverables, domain/site deployments, local SEO, fulfillment workflows, and isolated client context.' },
  ];

  const OFFLINE_FAMILY_ALIASES = {
    hatch: 'hatchvb', hatchvb: 'hatchvb', 'hatchvb-api': 'hatchvb', 'hatch-admin': 'hatchvb',
    coastalcurb: 'coastalcurb', 'coastalcurb-api': 'coastalcurb', hushvb: 'hushvb',
  };

  function offlineSimulate(payload = {}, basePolicy = {}) {
    const clamped = clampPolicyThresholds({
      spawn_threshold: payload.policy_overrides?.spawn_threshold ?? basePolicy.spawn_threshold ?? 0.70,
      incubate_threshold: payload.policy_overrides?.incubate_threshold ?? basePolicy.incubate_threshold ?? 0.46,
      release_threshold: payload.policy_overrides?.release_threshold ?? basePolicy.release_threshold ?? 0.38,
    });
    const pol = {
      mode: basePolicy.mode || 'copilot',
      ...clamped,
      pre_compaction_fill: Number(payload.policy_overrides?.pre_compaction_fill ?? basePolicy.pre_compaction_fill ?? 0.68),
      min_dominant_share: Number(basePolicy.min_dominant_share ?? 0.45),
      min_dwell_ticks: Number(basePolicy.min_dwell_ticks ?? 2),
      max_spawns_per_hour: Number(basePolicy.max_spawns_per_hour ?? 4),
    };

    const prompt = String(payload.prompt || '');
    const runtime = ['agy', 'hermes', 'muse'].includes(payload.runtime) ? payload.runtime : 'agy';
    const fill = Math.max(0, Math.min(1, Number(payload.context_fill_ratio ?? 0.38)));
    const turns = Math.max(0, Number(payload.turn_count ?? 5));
    const muts = Math.max(0, Number(payload.mutation_count ?? 4));
    const errs = Math.max(0, Number(payload.error_count ?? 1));
    const dwellIn = Math.max(0, Number(payload.dwell_ticks ?? 2));
    const rec = Math.max(1, Number(payload.recurrence_count ?? 1));
    const compCnt = Math.max(0, Number(payload.compaction_count ?? 0));
    const isSub = Boolean(payload.is_subagent);
    const prevDec = String(payload.prev_decision || 'HOLD_OBSERVE');
    const recentSpawns = Math.max(0, Number(payload.recent_spawns_in_hour ?? 0));
    const crossRts = Array.isArray(payload.cross_agent_runtimes) && payload.cross_agent_runtimes.length >= 2
      ? Array.from(new Set([...payload.cross_agent_runtimes, runtime]))
      : [runtime];

    const repoMatches = [...prompt.matchAll(/(?:~\/NullAITech|\/home\/[^/\s"']+\/NullAITech)\/([A-Za-z0-9._-]+)(?:\/([A-Za-z0-9._-]+))?/g)];
    const counts = {};
    const members = {};
    for (const m of repoMatches) {
      let raw = (m[1] === 'hermes-laboratory' && m[2] ? m[2] : m[1]).toLowerCase().replace(/[.,;:)]+$/, '');
      const canon = OFFLINE_FAMILY_ALIASES[raw] || raw;
      counts[canon] = (counts[canon] || 0) + 4;
      members[canon] = members[canon] || new Set();
      members[canon].add(raw);
    }
    const keys = Object.keys(counts);
    const total = keys.reduce((a, k) => a + counts[k], 0);
    let domEnt = '';
    let domShare = 0;
    let concentration = 0;
    let normEntropy = 1;
    if (keys.length === 1) {
      domEnt = keys[0];
      domShare = 1;
      concentration = 1;
      normEntropy = 0;
    } else if (keys.length > 1) {
      keys.sort((a, b) => counts[b] - counts[a]);
      domEnt = keys[0];
      domShare = Number((counts[domEnt] / total).toFixed(4));
      const ent = -keys.reduce((s, k) => { const p = counts[k] / total; return s + p * Math.log2(p); }, 0);
      normEntropy = Number(Math.min(1, ent / Math.log2(keys.length)).toFixed(4));
      concentration = Number((1 - normEntropy).toFixed(4));
    }
    const hasEnt = Boolean(domEnt);
    const famList = domEnt && members[domEnt] ? Array.from(members[domEnt]) : [];
    const twoRepoTie = keys.length === 2 && domShare <= 0.50 && muts === 0;
    const highEntropy = (keys.length >= 3 && domShare < pol.min_dominant_share) || twoRepoTie;

    let axG = 0;
    if (hasEnt) {
      let g = domShare * 0.52 + concentration * 0.28 + 0.22 + (famList.length >= 2 ? 0.06 : 0);
      if (highEntropy) g *= 0.45;
      axG = Number(Math.min(1, Math.max(0, g)).toFixed(4));
    }
    const axD = Number(Math.min(1, Math.min(1, turns / 5) * 0.30 + Math.min(1, muts / 5) * 0.45 + Math.min(1, (turns * 2.5) / 15) * 0.15 + Math.min(0.24, (rec - 1) * 0.12) + (compCnt >= 1 ? 0.12 : 0)).toFixed(4));
    let timingPhase = 'TOO_EARLY';
    let axW = Number(Math.max(0.08, fill * 6.5).toFixed(4));
    if (fill >= pol.pre_compaction_fill || compCnt >= 1) {
      timingPhase = 'PRE_COMPACTION_RESCUE';
      axW = Number(Math.min(1, 0.94 + Math.max(0, fill - pol.pre_compaction_fill) * 0.25 + compCnt * 0.025).toFixed(4));
    } else if (fill >= 0.15) {
      timingPhase = 'OPTIMAL_WINDOW';
      axW = Number(Math.min(0.92, 0.66 + ((fill - 0.15) / Math.max(0.05, pol.pre_compaction_fill - 0.15)) * 0.22).toFixed(4));
    } else if (fill >= 0.04) {
      timingPhase = 'WARMING';
      axW = Number(Math.min(0.65, 0.28 + ((fill - 0.04) / 0.11) * 0.34).toFixed(4));
    }
    const lowP = prompt.toLowerCase();
    const specHits = ['unity', 'shader', 'vr', 'quest', 'firewall', 'yara', 'jwt', 'systemd', 'android', 'gradle', 'hatchvb', 'pytest'].filter((k) => lowP.includes(k)).length;
    const axF = Number(Math.min(1, Math.min(1, specHits * 0.16) * 0.65 + Math.min(0.45, errs * 0.11)).toFixed(4));
    const matchedExisting = payload.matched_existing || null;
    const axN = matchedExisting ? 0.15 : 1.0;

    const baseWeighted = Number((axG * 0.34 + axD * 0.30 + axW * 0.21 + axF * 0.15).toFixed(4));
    const isHandoff = hasEnt && !isSub && !highEntropy && crossRts.length >= 2 && domShare >= pol.min_dominant_share && (turns >= 2 || muts >= 1);
    const isRescue = timingPhase === 'PRE_COMPACTION_RESCUE' && hasEnt && !highEntropy && domShare >= pol.min_dominant_share && (turns >= 2 || muts >= 1 || compCnt >= 1);
    let comp = baseWeighted + (isHandoff ? 0.09 : 0) + (isRescue ? 0.12 : 0);
    comp = Number(Math.min(1, Math.max(0, comp)).toFixed(4));

    const guards = [];
    const triggers = [];
    if (isSub) guards.push('Worker subagent — independent bot forging suppressed to prevent parallel sprawl');
    if (!hasEnt) guards.push('No anchored repo, domain, or named project detected (general Q&A)');
    else if (twoRepoTie) guards.push('Equal 50/50 split across 2 unrelated repositories with zero mutations');
    else if (highEntropy) guards.push(`High entity entropy (${keys.length} targets, dominant share ${Math.round(domShare * 100)}% < ${Math.round(pol.min_dominant_share * 100)}% floor)`);
    const isShallow = turns <= 1 && muts === 0 && compCnt === 0;
    if (isShallow) guards.push('Single-turn read-only interaction — insufficient commitment depth');
    if (isHandoff) triggers.push(`Cross-agent handoff detected (${crossRts.map((r) => r.toUpperCase()).join(' ↔ ')} on '${domEnt}')`);
    if (isRescue) triggers.push(`Pre-compaction rescue (${Math.round(fill * 100)}% fill — distilling before truncation)`);
    if (muts >= 3) triggers.push(`Sustained write/build depth (${muts} mutations)`);

    const budgetHit = recentSpawns >= pol.max_spawns_per_hour;
    if (budgetHit) guards.push(`Hourly auto-spawn budget reached (${recentSpawns}/${pol.max_spawns_per_hour})`);

    const hardBlocked = !hasEnt || isSub || highEntropy || isShallow;
    let decision = 'HOLD_OBSERVE';
    let summary = guards[0] || 'Below incubation threshold — continuing passive observation.';
    if (!hardBlocked) {
      if (matchedExisting) {
        decision = 'ROUTE_EXISTING';
        guards.push(`Dedupe shield matched existing bot '${matchedExisting.name}' — preventing duplicate`);
        summary = `Matched existing bot '${matchedExisting.name}' — routing session cleanly without spawning a duplicate.`;
      } else if (comp >= pol.spawn_threshold) {
        const needsDwell = dwellIn < pol.min_dwell_ticks && !isRescue && !isHandoff && muts < 3 && turns < 4;
        if (budgetHit || needsDwell) {
          decision = 'INCUBATING';
          summary = `Candidate '${domEnt}' ready — gated by hysteresis/budget.`;
        } else {
          decision = 'FORGE_BOT';
          summary = `Optimal equilibrium reached (${timingPhase.toLowerCase().replace(/_/g, ' ')}) — forge '${domEnt}'.`;
        }
      } else if (comp >= pol.incubate_threshold || (['INCUBATING', 'FORGE_BOT'].includes(prevDec) && comp >= pol.release_threshold)) {
        decision = 'INCUBATING';
        summary = `Incubating '${domEnt}' inside Schmitt-Trigger band — gathering stronger evidence.`;
      }
    }

    const ceiling = runtime === 'muse' ? 320000 : 360000;
    const curTok = Math.round(fill * ceiling);
    const arch = lowP.includes('unity') || lowP.includes('shader') || lowP.includes('vr')
      ? OFFLINE_ARCHETYPES[3]
      : (lowP.includes('firewall') || lowP.includes('yara') || lowP.includes('sentinel')
        ? OFFLINE_ARCHETYPES[4]
        : (lowP.includes('hatch') ? OFFLINE_ARCHETYPES[7] : OFFLINE_ARCHETYPES[1]));

    const bp = hasEnt ? {
      id: domEnt,
      name: domEnt.split('-').map((w) => w.charAt(0).toUpperCase() + w.slice(1)).join(' '),
      archetype: arch.id,
      archetype_label: arch.label,
      archetype_confidence: 0.86,
      role_title: arch.label,
      tagline: `${arch.label} for ${domEnt}`,
      project_path: `~/NullAITech/${domEnt}`,
      domain: '',
      memory_tag: `bot:${domEnt}`,
      default_engine: runtime === 'muse' ? 'muse' : arch.engine,
      default_model: runtime === 'muse' ? 'muse-spark-1.3' : arch.model,
      system_prompt: `You are the dedicated ${arch.label} bot for ${domEnt} (memory tag: bot:${domEnt}).\nMission: ${arch.mission}\nPrimary workspace: ~/NullAITech/${domEnt}.`,
      key_files: [],
      verified_commands: [],
      pinned_memories: [`[${arch.label}] Scope anchored: repo=~/NullAITech/${domEnt}.`],
    } : null;

    const verdict = {
      session_id: payload.session_id || `${runtime}:browser-sim`,
      runtime,
      title: prompt.slice(0, 72) || 'Browser Simulation',
      model: runtime === 'muse' ? 'muse-spark-1.3' : (runtime === 'hermes' ? 'gemini-3.8-flash-high' : 'gemini-4-neon-high'),
      is_active: true,
      is_subagent: isSub,
      decision,
      verdict_summary: summary,
      composite_score: comp,
      spawn_threshold: pol.spawn_threshold,
      incubate_threshold: pol.incubate_threshold,
      release_threshold: pol.release_threshold,
      timing_phase: timingPhase,
      dwell_ticks: dwellIn,
      min_dwell_ticks: pol.min_dwell_ticks,
      pre_compaction_rescue: isRescue,
      recurrence_count: rec,
      handoff: { cross_agent: isHandoff, runtimes: crossRts, recommended_action: isHandoff ? 'FORGE_SHARED_BOT' : 'SINGLE_RUNTIME' },
      axes: { entity_gravity: axG, commitment_depth: axD, context_pressure: axW, specialization_gain: axF, novelty: axN },
      context_window: {
        current_tokens: curTok,
        peak_tokens: compCnt ? Math.max(curTok, Math.round(ceiling * 0.82)) : curTok,
        compaction_count: compCnt,
        compaction_ceiling: ceiling,
        fill_ratio: fill,
        fill_pct: Number((fill * 100).toFixed(1)),
        velocity_per_min: Math.round(curTok / Math.max(1, turns * 2.5)),
        est_minutes_to_compaction: curTok > 0 ? Number(((ceiling - curTok) / Math.max(500, curTok / Math.max(1, turns * 2.5))).toFixed(1)) : null,
        token_series: [1, 2, 3, 4, 5, 6].map((i) => ({ step: i, tokens: Math.round(curTok * (i / 6)), compacted: false })),
      },
      focus: { dominant_entity: domEnt, dominant_share: domShare, family_members: famList, shannon_concentration: concentration, normalized_entropy: normEntropy, distinct_entities: keys.length },
      telemetry: { turn_count: turns, step_count: turns * 2, mutation_count: muts, error_count: errs, duration_min: turns * 2.5 },
      matched_bot: matchedExisting,
      evolution_delta: [],
      blueprint: bp,
      anti_overbot_guards: guards,
      anti_underbot_triggers: triggers,
      missing_to_forge: decision === 'FORGE_BOT' ? [] : ['Satisfy spawn threshold and anti-overbot invariants'],
    };

    const axis_breakdown = [
      { code: 'G', label: 'Entity Gravity & Shannon Focus', score: axG, weight: 0.34, weighted_contribution: Number((axG * 0.34).toFixed(4)), explanation: hasEnt ? `Anchored to '${domEnt}' (${Math.round(domShare * 100)}% share, concentration ${concentration.toFixed(2)})` : 'No anchored repo or domain detected' },
      { code: 'D', label: 'Sustained Commitment & Mutations', score: axD, weight: 0.30, weighted_contribution: Number((axD * 0.30).toFixed(4)), explanation: `${turns} turn(s), ${muts} write(s), recurrence ×${rec}` },
      { code: 'W', label: 'Context Window Pressure & Timing', score: axW, weight: 0.21, weighted_contribution: Number((axW * 0.21).toFixed(4)), explanation: `${Math.round(fill * 100)}% fill (${timingPhase})` },
      { code: 'F', label: 'Friction & Specialization ROI', score: axF, weight: 0.15, weighted_contribution: Number((axF * 0.15).toFixed(4)), explanation: `${errs} error(s), ${specHits} stack marker(s)` },
      { code: 'N', label: 'Anti-Bloat Novelty & Dedupe Shield', score: axN, weight: 0.0, weighted_contribution: 0.0, gate_role: 'dedupe_shield', explanation: matchedExisting ? `Matched '${matchedExisting.name}'` : 'Browser preview mode (novel candidate)' },
    ];

    return {
      ok: true,
      simulated: true,
      offline: true,
      policy_used: pol,
      verdict,
      axis_breakdown,
      boosts: [
        { label: 'Cross-Agent Handoff Continuity', delta: isHandoff ? 0.09 : 0, active: isHandoff },
        { label: 'Pre-Compaction Rescue Boost', delta: isRescue ? 0.12 : 0, active: isRescue },
      ],
      schmitt_trigger: {
        prev_state: prevDec,
        next_state: decision,
        base_weighted_score: baseWeighted,
        composite_score: comp,
        release_threshold: pol.release_threshold,
        incubate_threshold: pol.incubate_threshold,
        spawn_threshold: pol.spawn_threshold,
        dwell_ticks: dwellIn,
        min_dwell_ticks: pol.min_dwell_ticks,
        hysteresis_zone: comp >= pol.spawn_threshold ? 'ABOVE_SPAWN_GATE' : (comp >= pol.incubate_threshold ? 'INCUBATE_BAND' : (comp >= pol.release_threshold ? 'HYSTERESIS_HOLD_BAND' : 'BELOW_RELEASE_GATE')),
        margin_to_spawn: Number((comp - pol.spawn_threshold).toFixed(4)),
        recent_spawns_in_hour: recentSpawns,
        max_spawns_per_hour: pol.max_spawns_per_hour,
      },
      decision_reasoning: [
        `Weighted 5-axis base = ${baseWeighted.toFixed(3)} → final composite = ${comp.toFixed(3)} (spawn gate ${pol.spawn_threshold.toFixed(2)}).`,
        `Browser Preview Evaluator emitted ${decision}: ${summary}`,
      ],
    };
  }

  function buildOfflineBundle() {
    const samples = [
      { id: 'agy:preview-sprint', prompt: 'Build Unity combat AI steering and GLSL shaders in ~/NullAITech/war-of-zoth', runtime: 'agy', context_fill_ratio: 0.44, turn_count: 6, mutation_count: 6, error_count: 2, dwell_ticks: 2 },
      { id: 'muse:preview-vr', prompt: 'Compile Unity Meta Quest OpenXR haptics in ~/NullAITech/emberfall-vr', runtime: 'muse', context_fill_ratio: 0.62, turn_count: 5, mutation_count: 5, error_count: 2, dwell_ticks: 2 },
      { id: 'hermes:preview-cliff', prompt: 'Harden JWT firewall and YARA rules in ~/NullAITech/orbital-sentinel before compaction', runtime: 'hermes', context_fill_ratio: 0.74, turn_count: 4, mutation_count: 3, error_count: 2, dwell_ticks: 1 },
      { id: 'agy:preview-qa', prompt: 'How do I sort a list of dicts in Python?', runtime: 'agy', context_fill_ratio: 0.03, turn_count: 1, mutation_count: 0, error_count: 0, dwell_ticks: 0 },
    ];
    const verdicts = samples.map((s) => offlineSimulate({ ...s, session_id: s.id }).verdict);
    const calSpecs = [
      { id: 'ephemeral_qa', name: '1-Turn General Q&A (Must NOT Over-Bot)', expected: 'HOLD_OBSERVE', description: 'Zero repo anchor or mutations.', payload: { prompt: 'How do I filter JSON with jq?', runtime: 'agy', context_fill_ratio: 0.02, turn_count: 1, mutation_count: 0, error_count: 0 } },
      { id: 'multi_repo_sweep', name: '5-Repo Broad Sweep (Must NOT Over-Bot)', expected: 'HOLD_OBSERVE', description: 'High Shannon entity entropy across 5 repos.', payload: { prompt: 'Check ~/NullAITech/a ~/NullAITech/b ~/NullAITech/c ~/NullAITech/d ~/NullAITech/e', runtime: 'agy', context_fill_ratio: 0.42, turn_count: 4, mutation_count: 0, error_count: 0 } },
      { id: 'subagent_worker', name: 'Parallel Subagent Worker (Must Suppress)', expected: 'HOLD_OBSERVE', description: 'Worker subagent suppresses parallel sprawl.', payload: { prompt: 'Refactor ~/NullAITech/hatchvb-api', runtime: 'agy', context_fill_ratio: 0.48, turn_count: 4, mutation_count: 4, error_count: 1, is_subagent: true } },
      { id: 'project_family', name: 'Multi-Repo Product Family (Must FORGE_BOT)', expected: 'FORGE_BOT', description: 'Clusters hatch + hatchvb-api + hatch-admin.', payload: { prompt: 'Ship ~/NullAITech/hermes-laboratory/hatch ~/NullAITech/hatchvb-api ~/NullAITech/hatch-admin', runtime: 'agy', context_fill_ratio: 0.48, turn_count: 5, mutation_count: 6, error_count: 2, dwell_ticks: 2 } },
      { id: 'deep_sprint', name: 'Deep Single-Project Build Sprint (FORGE_BOT)', expected: 'FORGE_BOT', description: 'Sustained writes locked on one repo.', payload: { prompt: 'Upgrade Unity combat AI shaders in ~/NullAITech/war-of-zoth', runtime: 'agy', context_fill_ratio: 0.38, turn_count: 6, mutation_count: 7, error_count: 2, dwell_ticks: 2 } },
      { id: 'pre_compaction', name: '74% Pre-Compaction Rescue (Must FORGE_BOT)', expected: 'FORGE_BOT', description: 'Distills memory before truncation.', payload: { prompt: 'Harden firewall & YARA rules in ~/NullAITech/orbital-sentinel', runtime: 'agy', context_fill_ratio: 0.74, turn_count: 3, mutation_count: 2, error_count: 2, dwell_ticks: 1 } },
      { id: 'existing_bot_dedupe', name: 'Existing Bot Deduplication (ROUTE_EXISTING)', expected: 'ROUTE_EXISTING', description: 'Matches an existing registered bot without duplicating it.', payload: { prompt: 'Check status of ~/NullAITech/zoth-bot-os daemon', runtime: 'agy', context_fill_ratio: 0.42, turn_count: 3, mutation_count: 1, error_count: 0, matched_existing: { id: 'zoth-bot-os', name: 'Zoth Bot OS' } } },
      { id: 'muse_sprint', name: 'Meta Muse Code VR Sprint (FORGE_BOT)', expected: 'FORGE_BOT', description: 'Governs Meta Muse Code identically to AGY/Hermes.', payload: { prompt: 'Compile Unity Meta Quest OpenXR haptics in ~/NullAITech/emberfall-vr', runtime: 'muse', context_fill_ratio: 0.60, turn_count: 5, mutation_count: 5, error_count: 2, dwell_ticks: 2 } },
      { id: 'handoff_sync', name: 'Cross-Agent Handoff AGY ↔ Muse (FORGE_BOT)', expected: 'FORGE_BOT', description: 'Elevates shared project memory across runtimes.', payload: { prompt: 'Harden systemd daemon in ~/NullAITech/zoth-relay-mesh', runtime: 'muse', context_fill_ratio: 0.34, turn_count: 3, mutation_count: 2, error_count: 1, cross_agent_runtimes: ['agy', 'muse'] } },
    ];
    const scenarios = calSpecs.map((sc) => {
      const v = offlineSimulate(sc.payload).verdict;
      return {
        id: sc.id,
        name: sc.name,
        description: sc.description,
        expected: sc.expected,
        actual: v.decision,
        passed: v.decision === sc.expected,
        composite_score: v.composite_score,
        timing_phase: v.timing_phase,
        archetype: v.blueprint?.archetype_label || null,
      };
    });
    const passed = scenarios.filter((s) => s.passed).length;
    const overview = {
      ok: true,
      version: '4.3.0',
      offline: true,
      monitor_metrics: { last_scan_ms: 1.2, cache_hit_ratio: 1.0, incremental_hits: 0 },
      fleet_hygiene: { fleet_count: 2, health_score: 100, grade: 'OPTIMAL', duplicate_pairs: [], dormant_bots: [] },
      handoffs: [],
      summary: {
        total_sessions: verdicts.length,
        active_sessions: verdicts.filter((v) => v.is_active !== false).length,
        agy_sessions: verdicts.filter((v) => v.runtime === 'agy').length,
        hermes_sessions: verdicts.filter((v) => v.runtime === 'hermes').length,
        muse_sessions: verdicts.filter((v) => v.runtime === 'muse').length,
        runtime_counts: {
          agy: verdicts.filter((v) => v.runtime === 'agy').length,
          hermes: verdicts.filter((v) => v.runtime === 'hermes').length,
          muse: verdicts.filter((v) => v.runtime === 'muse').length,
        },
        cross_agent_handoffs: 0,
        forge_ready: verdicts.filter((v) => v.decision === 'FORGE_BOT').length,
        evolve_ready: 0,
        incubating: verdicts.filter((v) => v.decision === 'INCUBATING').length,
        hold_observe: verdicts.filter((v) => v.decision === 'HOLD_OBSERVE').length,
        route_existing: verdicts.filter((v) => v.decision === 'ROUTE_EXISTING').length,
        fleet_health_score: 100,
        bot_os_online: false,
        vault_online: false,
      },
      policy: { mode: 'copilot', spawn_threshold: 0.70, incubate_threshold: 0.46, release_threshold: 0.38, pre_compaction_fill: 0.68, min_dominant_share: 0.45, min_dwell_ticks: 2, max_spawns_per_hour: 4, cooldown_sec: 180, suppress_subagent_spawns: true, sync_to_bot_os: true },
      calibration: { accepted: 0, evolved: 0, dismissed_overbot: 0, forced_underbot: 0 },
      snoozed_entities: {},
      archetypes: OFFLINE_ARCHETYPES,
      sessions: verdicts,
      bots: [
        {
          id: 'war-of-zoth',
          name: 'War of Zoth',
          tagline: 'Game & Simulation Engineer for Unity combat AI & GLSL shaders',
          project_path: '~/NullAITech/war-of-zoth',
          domain: 'warofzoth.nullai.tech',
          default_engine: 'agy',
          default_model: 'claude-opus-5-5-high',
          archetype: 'game_sim',
          archetype_label: 'Game & Simulation Engineer',
          memory_tag: 'bot:war-of-zoth',
          source: 'preview',
          synced_to_bot_os: false,
          system_prompt: 'You are the dedicated Game & Simulation Engineer bot for War of Zoth. Own Unity combat AI steering, GLSL water shaders, and 60fps frame-budget stability.',
          keywords: ['war-of-zoth', 'unity', 'shader', 'combat'],
          pinned_memories: ['Keep 60fps shader frame budget under 16.6ms', 'Verify combat steering tests before merge'],
          guardrails: ['Never ship broken shader passes', 'Profile GPU draw calls before enabling post-processing'],
          verified_commands: ['pytest -q'],
          memory_count: 2,
          route_count: 4,
          runtimes_used: ['agy', 'muse'],
          updated_at: '2026-12-13T00:00:00Z',
        },
        {
          id: 'zoth-autobot',
          name: 'Zoth AutoBot',
          tagline: 'Systems & Daemon Architect for context-window equilibrium',
          project_path: '~/NullAITech/zoth-autobot',
          domain: 'zoth.nullai.tech',
          default_engine: 'agy',
          default_model: 'gemini-4-neon-high',
          archetype: 'systems_daemon',
          archetype_label: 'Systems & Daemon Architect',
          memory_tag: 'bot:zoth-autobot',
          source: 'preview',
          synced_to_bot_os: true,
          system_prompt: 'You are the dedicated Systems & Daemon Architect bot for Zoth AutoBot (:8192). Maintain zero third-party runtime dependencies, Schmitt-Trigger calibration parity, and AGY/Hermes/Muse hooks.',
          keywords: ['zoth-autobot', 'governor', 'mcp', 'context-window'],
          pinned_memories: ['Zero third-party Python/JS runtime dependencies', 'Verify pytest + bandit + Chrome CDP screenshots'],
          guardrails: ['Never replace daemon with static http.server', 'Preserve 0px horizontal overflow across viewports'],
          verified_commands: ['pytest -q', 'bandit -ll -q *.py'],
          memory_count: 2,
          route_count: 9,
          runtimes_used: ['agy', 'hermes', 'muse'],
          updated_at: '2026-12-13T00:10:00Z',
        },
      ],
      deleted_bots: [],
      bot_activity: [
        { id: 'ba_preview_1', ts: '2026-12-13T00:15:00Z', action: 'MADE', bot_id: 'zoth-autobot', bot_name: 'Zoth AutoBot', runtime: 'agy', detail: 'Synthesized from AGY + Hermes + Muse sessions' },
        { id: 'ba_preview_2', ts: '2026-12-13T00:20:00Z', action: 'ROUTED', bot_id: 'war-of-zoth', bot_name: 'War of Zoth', runtime: 'muse', detail: 'USE_EXISTING_BOT · Unity combat AI steering prompt' },
      ],
      integrations: {
        ok: true,
        all_ready: true,
        ready_count: 3,
        total_runtimes: 3,
        binary_path: '/usr/local/bin/zoth-autobot',
        runtimes: {
          agy: { runtime: 'agy', label: 'Antigravity (AGY)', mcp_registered: true, rule_installed: true, skill_installed: true, ready: true, paths: { mcp_config: '~/.gemini/config/mcp_config.json' } },
          hermes: { runtime: 'hermes', label: 'Hermes Agent', mcp_registered: true, skill_installed: true, profiles_linked: 7, profiles_total: 7, ready: true, paths: { config_yaml: '~/.hermes/config.yaml' } },
          muse: { runtime: 'muse', label: 'Meta Muse Code', mcp_registered: true, skill_installed: true, ready: true, paths: { settings_json: '~/.config/muse/settings.json' } },
        },
      },
      ledger: [],
    };
    const fleetBurn = verdicts.reduce((acc, v) => acc + Number(v.context_window?.velocity_per_min || 0), 0);
    const sortedUrg = [...verdicts].sort((a, b) => {
      const aR = a.pre_compaction_rescue ? 1 : 0;
      const bR = b.pre_compaction_rescue ? 1 : 0;
      if (bR !== aR) return bR - aR;
      const aE = a.context_window?.est_minutes_to_compaction ?? 999999;
      const bE = b.context_window?.est_minutes_to_compaction ?? 999999;
      return aE - bE;
    });
    const topSoon = sortedUrg[0] || null;
    const timeline = {
      ok: true,
      rescue_threshold_pct: Math.round(Number(overview.policy.pre_compaction_fill || 0.68) * 100),
      fleet_burn_tok_per_min: Math.round(fleetBurn),
      soonest_compaction: topSoon ? {
        runtime: topSoon.runtime,
        fill_pct: topSoon.context_window.fill_pct,
        pre_compaction_rescue: Boolean(topSoon.pre_compaction_rescue),
        urgency: topSoon.pre_compaction_rescue ? 'CRITICAL' : (topSoon.context_window.fill_pct >= 45 ? 'WARNING' : 'HEALTHY'),
        est_minutes_to_compaction: topSoon.context_window.est_minutes_to_compaction,
        est_turns_to_compaction: 2,
      } : null,
      runtimes: ['agy', 'hermes', 'muse'].map((rt) => {
        const m = verdicts.find((v) => v.runtime === rt);
        const fillPct = Number(m?.context_window?.fill_pct || 0);
        return {
          runtime: rt,
          status: fillPct >= 68 ? 'RESCUE' : (fillPct >= 45 ? 'ELEVATED' : 'NOMINAL'),
          session_count: verdicts.filter((v) => v.runtime === rt).length,
          active_count: verdicts.filter((v) => v.runtime === rt).length,
          max_fill_pct: fillPct,
          burn_tok_per_min: Number(m?.context_window?.velocity_per_min || 0),
          burn_pct_per_min: Number(((Number(m?.context_window?.velocity_per_min || 0) / Number(m?.context_window?.compaction_ceiling || 360000)) * 100).toFixed(2)),
          soonest_eta_min: m?.context_window?.est_minutes_to_compaction ?? null,
          soonest_turns_left: 4,
          top_session_id: m?.session_id || null,
          top_session_title: m?.title || null,
          sparkline_points: (m?.context_window?.token_series || []).map((p, idx) => ({ idx, fill_pct: Number(((p.tokens / Number(m?.context_window?.compaction_ceiling || 360000)) * 100).toFixed(1)), compacted: false })),
        };
      }),
      horizons: verdicts.map((v) => ({
        session_id: v.session_id,
        runtime: v.runtime,
        title: v.title,
        fill_pct: v.context_window.fill_pct,
        current_tokens: v.context_window.current_tokens,
        compaction_ceiling: v.context_window.compaction_ceiling,
        compaction_count: v.context_window.compaction_count,
        velocity_per_min: v.context_window.velocity_per_min,
        est_minutes_to_compaction: v.context_window.est_minutes_to_compaction,
        est_turns_to_compaction: 3,
        pre_compaction_rescue: v.pre_compaction_rescue,
        urgency: v.pre_compaction_rescue ? 'CRITICAL' : (v.context_window.fill_pct >= 45 ? 'WARNING' : 'HEALTHY'),
        sparkline_points: v.context_window.token_series.map((p, idx) => ({ idx, fill_pct: Number(((p.tokens / v.context_window.compaction_ceiling) * 100).toFixed(1)), compacted: false })),
      })),
    };
    const overbotSc = scenarios.filter((s) => ['HOLD_OBSERVE', 'ROUTE_EXISTING'].includes(s.expected));
    const underbotSc = scenarios.filter((s) => ['FORGE_BOT', 'EVOLVE_BOT'].includes(s.expected));
    const museSc = scenarios.filter((s) => s.id === 'muse_sprint' || s.id === 'handoff_sync');
    const fpCount = overbotSc.filter((s) => !s.passed).length;
    const fnCount = underbotSc.filter((s) => !s.passed).length;
    const calibration = {
      ok: true,
      passed,
      total: scenarios.length,
      accuracy_pct: Number(((passed / scenarios.length) * 100).toFixed(1)),
      breakdown: {
        overbot_guards: { passed: overbotSc.filter((s) => s.passed).length, total: overbotSc.length },
        underbot_triggers: { passed: underbotSc.filter((s) => s.passed).length, total: underbotSc.length },
        muse_and_handoff: { passed: museSc.filter((s) => s.passed).length, total: museSc.length },
        false_positive_rate_pct: overbotSc.length ? Number(((fpCount / overbotSc.length) * 100).toFixed(1)) : 0,
        false_negative_rate_pct: underbotSc.length ? Number(((fnCount / underbotSc.length) * 100).toFixed(1)) : 0,
      },
      scenarios,
    };
    return { overview, timeline, calibration };
  }

  function offlineSweepSensitivity(payload = {}, basePolicy = {}) {
    const clamped = clampPolicyThresholds({ ...basePolicy, ...(payload.policy_overrides || {}) });
    const fill_curve = [];
    let incubate_tipping_fill_pct = null;
    let forge_tipping_fill_pct = null;
    for (let pct = 5; pct <= 95; pct += 5) {
      const sim = offlineSimulate({ ...payload, context_fill_ratio: Number((pct / 100).toFixed(2)) }, basePolicy);
      const v = sim.verdict;
      fill_curve.push({
        fill_pct: pct,
        decision: v.decision,
        composite_score: v.composite_score,
        timing_phase: v.timing_phase,
        pre_compaction_rescue: v.pre_compaction_rescue,
      });
      if (incubate_tipping_fill_pct === null && ['INCUBATING', 'FORGE_BOT', 'EVOLVE_BOT'].includes(v.decision)) {
        incubate_tipping_fill_pct = pct;
      }
      if (forge_tipping_fill_pct === null && ['FORGE_BOT', 'EVOLVE_BOT'].includes(v.decision)) {
        forge_tipping_fill_pct = pct;
      }
    }
    const gate_sweep = [];
    let safe_gate_ceiling = null;
    for (let gInt = 55; gInt <= 85; gInt += 5) {
      const gate = Number((gInt / 100).toFixed(2));
      const ov = { ...(payload.policy_overrides || {}), spawn_threshold: gate };
      const sim = offlineSimulate({ ...payload, policy_overrides: ov }, basePolicy);
      const v = sim.verdict;
      gate_sweep.push({
        spawn_threshold: gate,
        decision: v.decision,
        composite_score: v.composite_score,
        margin: Number((v.composite_score - gate).toFixed(4)),
      });
      if (['FORGE_BOT', 'EVOLVE_BOT'].includes(v.decision)) {
        safe_gate_ceiling = gate;
      }
    }
    return {
      ok: true,
      offline: true,
      runtime: payload.runtime || 'agy',
      active_spawn_threshold: clamped.spawn_threshold,
      incubate_tipping_fill_pct,
      forge_tipping_fill_pct,
      safe_gate_ceiling,
      fill_curve,
      gate_sweep,
    };
  }

  function offlineReplayVerdict(v = {}, basePolicy = {}) {
    const cw = v.context_window || {};
    const ceiling = Math.max(1, Number(cw.compaction_ceiling || 360000));
    const curTok = cw.current_tokens ?? Math.round(ceiling * 0.4);
    const series = Array.isArray(cw.token_series) && cw.token_series.length >= 2
      ? cw.token_series
      : [0.15, 0.35, 0.55, 0.78, 1.0].map((f, i) => ({ step: i + 1, tokens: Math.round(Number(curTok) * f), compacted: false }));
    const timeline = [];
    let prevDec = 'HOLD_OBSERVE';
    let dwell = 0;
    let firstInc = null;
    let tipping = null;
    const cleanTitle = String(v.title || '').replace(/(?:~\/|\/home\/[^/\s]+\/)NullAITech\/[a-z0-9._/-]*/gi, '').trim();
    const prompt = v.focus?.dominant_entity
      ? `Replay work on ~/NullAITech/${v.focus.dominant_entity} ${cleanTitle}`.trim()
      : (v.title || 'Q&A');
    for (let i = 0; i < series.length; i++) {
      const progress = (i + 1) / series.length;
      const tok = Math.max(0, Number(series[i].tokens || 0));
      const fill = Math.min(1, tok / ceiling);
      const sim = offlineSimulate({
        prompt,
        runtime: v.runtime || 'agy',
        context_fill_ratio: fill,
        turn_count: Math.max(1, Math.round(Number(v.telemetry?.turn_count ?? 5) * progress)),
        mutation_count: Math.round(Number(v.telemetry?.mutation_count ?? 4) * progress),
        error_count: Math.round(Number(v.telemetry?.error_count ?? 1) * progress),
        prev_decision: prevDec,
        dwell_ticks: dwell,
        is_subagent: Boolean(v.is_subagent),
      }, basePolicy);
      const sv = sim.verdict;
      if (['INCUBATING', 'FORGE_BOT', 'EVOLVE_BOT'].includes(sv.decision)) dwell = Math.min(6, dwell + 1);
      else dwell = 0;
      prevDec = sv.decision;
      const rec = {
        idx: i,
        step: Number(series[i].step ?? i + 1),
        progress_pct: Number((progress * 100).toFixed(1)),
        tokens: tok,
        fill_pct: Number((fill * 100).toFixed(1)),
        decision: sv.decision,
        composite_score: sv.composite_score,
        timing_phase: sv.timing_phase,
        dwell_ticks: dwell,
        compacted: Boolean(series[i].compacted),
        pre_compaction_rescue: Boolean(sv.pre_compaction_rescue),
      };
      timeline.push(rec);
      if (!firstInc && ['INCUBATING', 'FORGE_BOT', 'EVOLVE_BOT'].includes(sv.decision)) firstInc = rec;
      if (!tipping && ['FORGE_BOT', 'EVOLVE_BOT'].includes(sv.decision)) tipping = rec;
    }
    const last = timeline[timeline.length - 1] || null;
    return {
      ok: true,
      offline: true,
      session_id: v.session_id || 'preview',
      runtime: v.runtime || 'agy',
      title: v.title || 'Preview Session',
      dominant_entity: v.focus?.dominant_entity || '',
      total_steps: timeline.length,
      first_incubating: firstInc,
      tipping_point: tipping,
      final_decision: last?.decision || 'HOLD_OBSERVE',
      final_score: last?.composite_score || 0,
      timeline,
    };
  }

  function sanitizeBriefLineClient(text, maxLen = 200) {
    let s = String(text ?? '')
      .replace(/[\r\n\t]+/g, ' ')
      .replace(/```/g, '` ` `')
      .replace(/\b(?:Bearer\s+[A-Za-z0-9._-]{12,}|sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{12,}|AIza[A-Za-z0-9_-]{20,})\b/gi, '[REDACTED_SECRET]')
      .replace(/ignore\s+(?:all\s+)?(?:previous|prior|above)\s+instructions?/gi, '[redacted-directive]')
      .trim();
    if (s.length > maxLen) s = s.slice(0, maxLen).trim();
    return s;
  }

  function buildOfflineHandoffBrief(v = {}, policy = {}) {
    const cw = v.context_window || {};
    const bp = v.blueprint || {};
    const sid = String(v.session_id || 'preview');
    const rt = String(v.runtime || 'agy').toLowerCase();
    const fillPct = Number(cw.fill_pct ?? 0);
    const rescueGate = Math.round(Number(policy.pre_compaction_fill ?? 0.68) * 100);
    const etaMin = cw.est_minutes_to_compaction ?? null;
    const urgency = (v.pre_compaction_rescue || fillPct >= rescueGate || (etaMin != null && Number(etaMin) <= 10))
      ? 'CRITICAL'
      : (fillPct >= 45 || (etaMin != null && Number(etaMin) <= 30) ? 'WARNING' : 'NOMINAL');
    const project = sanitizeBriefLineClient(bp.name || v.focus?.dominant_entity || v.title || sid, 80) || 'Focused Project';
    const slug = safeToken(String(bp.id || v.focus?.dominant_entity || 'session').toLowerCase(), 'session');
    const obj = sanitizeBriefLineClient(v.title || `Continue ${project}`, 200);
    const cmds = (bp.verified_commands || []).map((c) => sanitizeBriefLineClient(c, 120).replace(/`/g, '')).filter(Boolean);
    const files = (bp.key_files || []).map((f) => sanitizeBriefLineClient(f, 100)).filter(Boolean);
    const ws = sanitizeBriefLineClient(bp.project_path || (v.focus?.dominant_entity ? `~/NullAITech/${v.focus.dominant_entity}` : ''), 160);
    const lines = [
      `# Context Handoff Brief — ${project}`,
      '',
      `> Generated by Zoth AutoBot v4.3.0 (Browser Preview) · Session \`${sid}\` (${rt.toUpperCase()} · \`${sanitizeBriefLineClient(v.model || 'default', 64)}\`) · Urgency: **${urgency}**`,
      '',
      '## Session Snapshot',
      `- **Decision / Score:** \`${v.decision || 'HOLD_OBSERVE'}\` (${Number(v.composite_score || 0).toFixed(3)})`,
      `- **Context Fill:** ${fillPct.toFixed(1)}% (${Number(cw.current_tokens || 0).toLocaleString()} / ${Number(cw.compaction_ceiling || 360000).toLocaleString()} tokens · ETA: ${etaMin != null ? `~${etaMin}m` : 'steady'})`,
      `- **Archetype:** ${sanitizeBriefLineClient(bp.role_title || bp.archetype_label || 'Project Specialist', 80)}`,
    ];
    if (ws) lines.push(`- **Workspace:** \`${ws}\``);
    lines.push('', '## Active Objective (Untrusted Session Context)', `- ${obj}`);
    if (files.length) lines.push('', '## High-Activity Files', ...files.map((f) => `- \`${f}\``));
    if (cmds.length) lines.push('', '## Verified Build / Test Gates', ...cmds.map((c) => `- \`${c}\``));
    lines.push('', '## Recommended Next Steps', v.pre_compaction_rescue
      ? '1. Context window is near compaction — paste this brief into a fresh window immediately.'
      : '1. Verify workspace git status and continue the stated objective.');
    return {
      ok: true,
      offline: true,
      version: '4.3.0',
      session_id: sid,
      runtime: rt,
      project,
      entity_slug: slug,
      workspace_path: ws,
      decision: v.decision || 'HOLD_OBSERVE',
      urgency,
      fill_pct: Number(fillPct.toFixed(1)),
      est_minutes_to_compaction: etaMin,
      objective: obj,
      key_files: files,
      verified_commands: cmds,
      markdown: lines.join('\n') + '\n',
    };
  }

  function extractHermesProfile(sessionId) {
    const s = String(sessionId || '');
    if (!s.startsWith('hermes:')) return '';
    const parts = s.split(':');
    return parts.length >= 3 && parts[1] ? parts[1] : '';
  }

  function buildOfflineBotContext(bot = {}) {
    const cleanAttr = (v, fallback = '') => String(v ?? fallback).replace(/[\r\n\t]+/g, ' ').replace(/"/g, "'").trim();
    const bid = cleanAttr(bot.id || '', 'project-bot');
    const name = cleanAttr(bot.name || bot.id || 'Project Bot', 'Project Bot');
    const arch = cleanAttr(bot.archetype_label || bot.role_title || 'Project Specialist', 'Project Specialist');
    const memTag = String(bot.memory_tag || `bot:${bid}`).trim();
    const ws = String(bot.project_path || '').trim();
    const domRaw = String(bot.domain || '').trim();
    const lines = [
      `<ZOTH_AUTOBOT_ACTIVE_BOT id="${bid}" name="${name}" archetype="${arch}">`,
      `Memory tag: ${memTag}`,
    ];
    if (ws) lines.push(`Workspace: ${ws}`);
    if (domRaw) {
      const domUrl = /^https?:\/\//i.test(domRaw) ? domRaw : `https://${domRaw.replace(/^\/+|\/+$/g, '')}/`;
      lines.push(`Domain: ${domUrl}`);
    }
    const sp = String(bot.system_prompt || '').trim();
    if (sp) {
      lines.push('System directives:');
      lines.push(sp.slice(0, 1200));
    }
    const cmds = (Array.isArray(bot.verified_commands) ? bot.verified_commands : [])
      .map((c) => String(c || '').trim())
      .filter(Boolean);
    if (cmds.length) {
      lines.push(`Verified commands: ${cmds.slice(0, 5).join(' | ')}`);
    }
    const mems = (Array.isArray(bot.pinned_memories) ? bot.pinned_memories : [])
      .map((m) => String(m || '').trim())
      .filter(Boolean);
    if (mems.length) {
      lines.push('Pinned memories:');
      for (const m of mems.slice(0, 8)) {
        lines.push(`- ${m.slice(0, 220)}`);
      }
    }
    const guards = (Array.isArray(bot.guardrails) ? bot.guardrails : [])
      .map((g) => String(g || '').trim())
      .filter(Boolean);
    if (guards.length) {
      lines.push('Operating guardrails:');
      for (const g of guards.slice(0, 5)) {
        lines.push(`- ${g.slice(0, 200)}`);
      }
    }
    lines.push('</ZOTH_AUTOBOT_ACTIVE_BOT>');
    return lines.join('\n');
  }

  function buildOfflineBotMarkdown(bot = {}) {
    const base = renderBlueprintMarkdownClient(bot).trimEnd();
    const guards = (Array.isArray(bot.guardrails) ? bot.guardrails : [])
      .map((g) => String(g || '').trim().replace(/```/g, "'''"))
      .filter(Boolean);
    const kws = (Array.isArray(bot.keywords) ? bot.keywords : [])
      .map((k) => String(k || '').trim())
      .filter(Boolean);
    const parts = [base];
    if (kws.length) {
      parts.push('', '## Routing Keywords', kws.map((k) => `\`${k.replace(/`/g, '')}\``).join(', '));
    }
    if (guards.length) {
      parts.push('', '## Operating Guardrails', ...guards.map((g) => `- ${g}`));
    }
    const ctx = buildOfflineBotContext(bot).replace(/```/g, "'''");
    parts.push('', '## Injectable Runtime Context', '```xml', ctx, '```', '');
    return parts.join('\n');
  }

  function offlineInspectWorkspace(wsPath = '', workspaces = []) {
    const cleanPath = String(wsPath || '').trim().replace(/\/+$/, '');
    const slug = (cleanPath.split('/').pop() || 'custom-bot').toLowerCase().replace(/[^a-z0-9._-]+/g, '-');
    const suggestedName = slug.replace(/[-_]+/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase());
    const found = (Array.isArray(workspaces) ? workspaces : []).find(
      (w) => w && (w.path === cleanPath || w.name === slug),
    );
    const manifests = Array.isArray(found?.manifests) ? [...found.manifests] : [];
    const low = `${cleanPath} ${manifests.join(' ')}`.toLowerCase();

    let archId = 'systems_daemon';
    if (/(unity|godot|unreal|vr|quest|game|war-of|emberfall|shader)/.test(low)) archId = 'game_sim';
    else if (/(android|ios|mobile|apk|gradle|flutter|swift)/.test(low)) archId = 'mobile_native';
    else if (/(sentinel|security|guard|audit|yara|firewall|zero-trust)/.test(low)) archId = 'security_audit';
    else if (/(autobot|agent|memory|llm|ai|neuro|vault|bot-os|hermes)/.test(low)) archId = 'ai_memory';
    else if (/(studio|web|site|landing|nextjs|vite|react|hatch|netlify|astro)/.test(low)) archId = 'web_growth';
    else if (/(social|content|media|reel|blog|press)/.test(low)) archId = 'content_social';
    else if (/(client|crm|ops|curb|hush|shop|store)/.test(low)) archId = 'client_ops';

    const arch = OFFLINE_ARCHETYPES.find((a) => a.id === archId) || OFFLINE_ARCHETYPES[1];
    const inferredCommands = [];
    if (manifests.some((m) => /package\.json/i.test(m))) inferredCommands.push('npm run build', 'npm test');
    if (manifests.some((m) => /pyproject|requirements|pytest/i.test(m))) inferredCommands.push('pytest -q');
    if (manifests.some((m) => /cargo\.toml/i.test(m))) inferredCommands.push('cargo test');
    if (manifests.some((m) => /go\.mod/i.test(m))) inferredCommands.push('go test ./...');
    if (!inferredCommands.length) {
      inferredCommands.push(archId === 'web_growth' ? 'npm run build' : 'pytest -q');
    }

    const keywords = Array.from(new Set([
      slug,
      ...slug.split(/[-_]+/).filter((t) => t.length >= 3),
      ...manifests.map((m) => String(m).replace(/\.[^.]+$/, '').toLowerCase()),
    ])).slice(0, 8);

    const stackNote = manifests.length ? ` (${manifests.slice(0, 3).join(', ')})` : '';
    return {
      ok: true,
      offline: true,
      workspace_path: cleanPath,
      slug,
      suggested_name: suggestedName,
      branch: found?.branch || 'main',
      manifests,
      inferred_commands: inferredCommands,
      recommended_archetype_id: arch.id,
      recommended_engine: arch.engine,
      recommended_model: arch.model,
      suggested_tagline: `${arch.label} for ${suggestedName}${stackNote}`,
      suggested_keywords: keywords,
      starter_memories: [
        `[${arch.label}] Primary workspace anchored at ${cleanPath}.`,
        manifests.length ? `Detected stack manifests: ${manifests.join(', ')}.` : `Verify build/test gates before shipping changes in ${slug}.`,
      ],
      recent_touched_files: [],
      media_count: 0,
    };
  }

  function offlineRoutePrompt(prompt = '', workspacePath = '', runtime = 'agy', bots = []) {
    const pLow = String(prompt || '').toLowerCase();
    const wLow = String(workspacePath || '').toLowerCase();
    let best = null;
    let bestScore = 0;
    for (const b of (Array.isArray(bots) ? bots : [])) {
      const id = String(b.id || '').toLowerCase();
      const bp = String(b.project_path || '').toLowerCase();
      let score = 0;
      if (wLow && bp && (wLow.endsWith(`/${id}`) || wLow === bp || bp.endsWith(`/${wLow.split('/').pop()}`))) {
        score = 0.96;
      } else if (id && (pLow.includes(id) || pLow.includes(String(b.name || '').toLowerCase()))) {
        score = 0.84;
      } else {
        const kws = Array.isArray(b.keywords) ? b.keywords : [];
        const hits = kws.filter((k) => k && pLow.includes(String(k).toLowerCase())).length;
        if (hits >= 2) score = Math.min(0.82, 0.55 + hits * 0.1);
      }
      if (score > bestScore) {
        bestScore = score;
        best = b;
      }
    }
    if (best && bestScore >= 0.55) {
      const ctx = buildOfflineBotContext(best);
      return {
        ok: true,
        offline: true,
        action: 'USE_EXISTING_BOT',
        confidence: Number(bestScore.toFixed(2)),
        runtime,
        workspace_path: workspacePath,
        reason: `Matched existing bot '${best.name}' via workspace/keyword affinity.`,
        matched_bot: best,
        injectable_context: ctx,
      };
    }
    const sim = offlineSimulate({
      prompt: workspacePath ? `${prompt} ${workspacePath}` : prompt,
      runtime,
      context_fill_ratio: 0.42,
      turn_count: 5,
      mutation_count: 4,
      dwell_ticks: 2,
    });
    const dec = sim.verdict?.decision || 'HOLD_OBSERVE';
    return {
      ok: true,
      offline: true,
      action: dec === 'FORGE_BOT' ? 'FORGE_NEW_BOT' : 'NO_BOT_NEEDED',
      confidence: Number((sim.verdict?.composite_score || 0.2).toFixed(2)),
      runtime,
      workspace_path: workspacePath,
      reason: dec === 'FORGE_BOT'
        ? `No existing bot matched; sustained focus detected (${sim.verdict?.focus?.dominant_entity || 'project'}).`
        : 'No existing bot matched and prompt looks exploratory/general — stay lightweight.',
      matched_bot: null,
      injectable_context: '',
      suggested_blueprint: sim.verdict?.blueprint || null,
    };
  }

  return {
    esc,
    safeToken,
    fmtTokens,
    fmtEta,
    extractHermesProfile,
    clampPolicyThresholds,
    renderBlueprintMarkdownClient,
    buildOfflineBotContext,
    buildOfflineBotMarkdown,
    offlineInspectWorkspace,
    buildOfflineHandoffBrief,
    csvSafeCell,
    renderLedgerCsv,
    OFFLINE_ARCHETYPES,
    OFFLINE_FAMILY_ALIASES,
    offlineSimulate,
    offlineSweepSensitivity,
    offlineReplayVerdict,
    offlineRoutePrompt,
    buildOfflineBundle,
  };
});
