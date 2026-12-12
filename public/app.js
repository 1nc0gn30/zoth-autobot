(() => {
  'use strict';

  const SOL_TIP = 'GG2eQbVh8ut1BK6j1A2tz7pSySdLpD38BgyEhGcxdXoK';
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  let svgUid = 0;
  let refreshSeq = 0;
  let simReqSeq = 0;
  let simAbort = null;
  let simDebounceTimer = null;
  let sseDebounceTimer = null;
  let sseRetryCount = 0;

  function safeStorageGet(key, fallback) {
    try {
      return localStorage.getItem(key) || fallback;
    } catch {
      return fallback;
    }
  }

  function safeStorageSet(key, val) {
    try {
      localStorage.setItem(key, val);
    } catch {}
  }

  const state = {
    overview: null,
    timeline: null,
    calibration: null,
    selectedSessionId: null,
    filter: 'all',
    activeTab: 'radar',
    editingBlueprint: false,
    policyDirty: false,
    horizonsExpanded: false,
    simPolicyTouched: false,
    offlineMode: false,
    theme: document.documentElement.getAttribute('data-theme') || safeStorageGet('zoth_autobot_theme', 'dark'),
    sse: null,
  };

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

  function prefersReducedMotion() {
    try {
      return window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    } catch {
      return false;
    }
  }

  function toast(msg) {
    const host = $('#toast-region');
    if (!host) return;
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = String(msg);
    host.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  async function copyTextSafe(text) {
    const str = String(text ?? '');
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(str);
        return true;
      } catch {}
    }
    try {
      const ta = document.createElement('textarea');
      ta.value = str;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      const ok = document.execCommand('copy');
      ta.remove();
      return Boolean(ok);
    } catch {
      return false;
    }
  }

  function triggerDownload(filename, content, mime = 'text/plain;charset=utf-8') {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function api(path, opts = {}) {
    const fetchOpts = {
      method: opts.method || 'GET',
      headers: { Accept: 'application/json' },
      signal: opts.signal,
    };
    if (opts.body !== undefined) {
      fetchOpts.headers['Content-Type'] = 'application/json';
      fetchOpts.body = JSON.stringify(opts.body);
    }
    try {
      const resp = await fetch(path, fetchOpts);
      const ct = (resp.headers.get('content-type') || '').toLowerCase();
      if (!ct.includes('application/json')) {
        return { ok: false, offline: true, error: `Non-JSON response (HTTP ${resp.status})` };
      }
      const data = await resp.json().catch(() => null);
      if (!data || typeof data !== 'object') {
        return { ok: false, offline: !resp.ok, error: `Invalid JSON (HTTP ${resp.status})` };
      }
      if (!resp.ok && !data.error) data.error = `HTTP ${resp.status}`;
      return data;
    } catch (err) {
      if (err && err.name === 'AbortError') {
        return { ok: false, aborted: true, error: 'aborted' };
      }
      return { ok: false, offline: true, error: err?.message || 'Daemon unreachable' };
    }
  }

  function applyTheme(theme) {
    state.theme = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', state.theme);
    safeStorageSet('zoth_autobot_theme', state.theme);
    const btn = $('#btn-theme-toggle');
    if (btn) {
      btn.textContent = state.theme === 'light' ? 'Obsidian Dark' : 'Ivory Light';
      btn.setAttribute('aria-pressed', state.theme === 'light' ? 'true' : 'false');
    }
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

  // --------------------------------------------------------------------------
  // Deterministic Browser Preview Engine (100% In-Browser Fallback for Static/Netlify)
  // --------------------------------------------------------------------------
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

  function offlineSimulate(payload, basePolicy = {}) {
    const pol = {
      mode: basePolicy.mode || 'copilot',
      spawn_threshold: Number(payload.policy_overrides?.spawn_threshold ?? basePolicy.spawn_threshold ?? 0.70),
      incubate_threshold: Number(basePolicy.incubate_threshold ?? 0.46),
      release_threshold: Number(basePolicy.release_threshold ?? 0.38),
      pre_compaction_fill: Number(payload.policy_overrides?.pre_compaction_fill ?? basePolicy.pre_compaction_fill ?? 0.68),
      min_dominant_share: Number(basePolicy.min_dominant_share ?? 0.45),
      min_dwell_ticks: Number(basePolicy.min_dwell_ticks ?? 2),
      max_spawns_per_hour: Number(basePolicy.max_spawns_per_hour ?? 4),
    };
    if (pol.incubate_threshold > pol.spawn_threshold - 0.08) pol.incubate_threshold = Number(Math.max(0.30, pol.spawn_threshold - 0.08).toFixed(3));
    if (pol.release_threshold > pol.incubate_threshold - 0.05) pol.release_threshold = Number(Math.max(0.20, pol.incubate_threshold - 0.05).toFixed(3));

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
    const highEntropy = keys.length >= 3 && domShare < pol.min_dominant_share;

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
    const axN = 1.0;

    const baseWeighted = Number((axG * 0.34 + axD * 0.30 + axW * 0.21 + axF * 0.15).toFixed(4));
    const isHandoff = hasEnt && !isSub && !highEntropy && crossRts.length >= 2 && domShare >= pol.min_dominant_share && (turns >= 2 || muts >= 1);
    const isRescue = timingPhase === 'PRE_COMPACTION_RESCUE' && hasEnt && !highEntropy && domShare >= pol.min_dominant_share && (turns >= 2 || muts >= 1 || compCnt >= 1);
    let comp = baseWeighted + (isHandoff ? 0.09 : 0) + (isRescue ? 0.12 : 0);
    comp = Number(Math.min(1, Math.max(0, comp)).toFixed(4));

    const guards = [];
    const triggers = [];
    if (isSub) guards.push('Worker subagent — independent bot forging suppressed to prevent parallel sprawl');
    if (!hasEnt) guards.push('No anchored repo, domain, or named project detected (general Q&A)');
    else if (highEntropy) guards.push(`High entity entropy (${keys.length} targets, dominant share ${Math.round(domShare * 100)}% < ${Math.round(pol.min_dominant_share * 100)}% floor)`);
    const isShallow = turns <= 1 && muts === 0 && compCnt === 0;
    if (isShallow) guards.push('Single-turn read-only interaction — insufficient commitment depth');
    if (isHandoff) triggers.push(`Cross-agent handoff detected (${crossRts.map((r) => r.toUpperCase()).join(' ↔ ')} on '${domEnt}')`);
    if (isRescue) triggers.push(`Pre-compaction rescue (${Math.round(fill * 100)}% fill — distilling before truncation)`);
    if (muts >= 3) triggers.push(`Sustained write/build depth (${muts} mutations)`);

    const budgetHit = recentSpawns >= pol.max_spawns_per_hour;
    if (budgetHit) guards.push(`Hourly auto-spawn budget reached (${recentSpawns}/${pol.max_spawns_per_hour})`);

    const matchedExisting = payload.matched_existing || null;
    const hardBlocked = !hasEnt || isSub || highEntropy || isShallow;
    let decision = 'HOLD_OBSERVE';
    let summary = guards[0] || 'Below incubation threshold — continuing passive observation.';
    if (!hardBlocked) {
      if (matchedExisting) {
        decision = 'ROUTE_TO_EXISTING';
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
      { code: 'N', label: 'Anti-Bloat Novelty & Dedupe Shield', score: axN, weight: 0.0, weighted_contribution: 0.0, gate_role: 'dedupe_shield', explanation: 'Browser preview mode (novel candidate)' },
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
      { id: 'existing_bot_dedupe', name: 'Existing Bot Deduplication (ROUTE_TO_EXISTING)', expected: 'ROUTE_TO_EXISTING', description: 'Matches an existing registered bot without duplicating it.', payload: { prompt: 'Check status of ~/NullAITech/zoth-bot-os daemon', runtime: 'agy', context_fill_ratio: 0.42, turn_count: 3, mutation_count: 1, error_count: 0, matched_existing: { id: 'zoth-bot-os', name: 'Zoth Bot OS' } } },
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
      version: '2.4.0',
      offline: true,
      monitor_metrics: { last_scan_ms: 1.2, cache_hit_ratio: 1.0 },
      fleet_hygiene: { fleet_count: 0, health_score: 100, grade: 'OPTIMAL', duplicate_pairs: [], dormant_bots: [] },
      handoffs: [],
      summary: {
        total_sessions: verdicts.length,
        runtime_counts: { agy: 2, hermes: 1, muse: 1 },
        cross_agent_handoffs: 0,
        forge_ready: verdicts.filter((v) => v.decision === 'FORGE_BOT').length,
        evolve_ready: 0,
        incubating: verdicts.filter((v) => v.decision === 'INCUBATING').length,
        hold_observe: verdicts.filter((v) => v.decision === 'HOLD_OBSERVE').length,
        route_existing: 0,
        fleet_health_score: 100,
        bot_os_online: false,
        vault_online: false,
      },
      policy: { mode: 'copilot', spawn_threshold: 0.70, incubate_threshold: 0.46, release_threshold: 0.38, pre_compaction_fill: 0.68, min_dominant_share: 0.45, min_dwell_ticks: 2, max_spawns_per_hour: 4, cooldown_sec: 180, suppress_subagent_spawns: true, sync_to_bot_os: true },
      calibration: { accepted: 0, evolved: 0, dismissed_overbot: 0, forced_underbot: 0 },
      snoozed_entities: {},
      archetypes: OFFLINE_ARCHETYPES,
      sessions: verdicts,
      bots: [],
      ledger: [],
    };
    const timeline = {
      ok: true,
      rescue_threshold_pct: 68,
      fleet_burn_tok_per_min: 14200,
      soonest_compaction: { runtime: 'hermes', fill_pct: 74, pre_compaction_rescue: true, urgency: 'CRITICAL', est_minutes_to_compaction: 4.5, est_turns_to_compaction: 2 },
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
    const calibration = {
      ok: true,
      passed,
      total: scenarios.length,
      accuracy_pct: Number(((passed / scenarios.length) * 100).toFixed(1)),
      breakdown: {
        overbot_guards: { passed: 3, total: 3 },
        underbot_triggers: { passed: 5, total: 5 },
        muse_and_handoff: { passed: 2, total: 2 },
        false_positive_rate_pct: 0,
        false_negative_rate_pct: 0,
      },
      scenarios,
    };
    return { overview, timeline, calibration };
  }

  // --------------------------------------------------------------------------
  // Accessible Theme-Aware SVG Renderers (Unique IDs + <title> + CSS Vars)
  // --------------------------------------------------------------------------
  function renderRadarPentagonSvg(axes) {
    const vals = [
      Number(axes?.entity_gravity || 0),
      Number(axes?.commitment_depth || 0),
      Number(axes?.context_pressure || 0),
      Number(axes?.specialization_gain || 0),
      Number(axes?.novelty || 0),
    ];
    const labels = ['G', 'D', 'W', 'F', 'N'];
    const cx = 63;
    const cy = 62;
    const maxR = 44;

    const pt = (idx, scale) => {
      const ang = -Math.PI / 2 + (idx * 2 * Math.PI) / 5;
      return [cx + Math.cos(ang) * maxR * scale, cy + Math.sin(ang) * maxR * scale];
    };

    const rings = [0.35, 0.7, 1.0].map((s) => {
      const coords = [0, 1, 2, 3, 4].map((i) => pt(i, s).map((n) => n.toFixed(1)).join(',')).join(' ');
      return `<polygon points="${coords}" fill="none" stroke="currentColor" stroke-opacity="${s === 0.7 ? '0.28' : '0.14'}" stroke-width="1"/>`;
    }).join('');

    const spokes = [0, 1, 2, 3, 4].map((i) => {
      const [x, y] = pt(i, 1.0);
      const [lx, ly] = pt(i, 1.24);
      return `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="currentColor" stroke-opacity="0.14" stroke-width="1"/><text x="${lx.toFixed(1)}" y="${(ly + 3).toFixed(1)}" text-anchor="middle" font-size="9" font-family="ui-monospace, monospace" fill="currentColor" opacity="0.72">${labels[i]}</text>`;
    }).join('');

    const polyCoords = vals.map((v, i) => pt(i, Math.max(0.08, Math.min(1, v))).map((n) => n.toFixed(1)).join(',')).join(' ');
    const dots = vals.map((v, i) => {
      const [x, y] = pt(i, Math.max(0.08, Math.min(1, v)));
      return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.6" fill="var(--accent)"/>`;
    }).join('');

    return `
      <svg class="pentagon-svg" viewBox="0 0 126 120" role="img" aria-label="5-Axis Equilibrium Radar Pentagon">
        <title>5-Axis Equilibrium Radar Pentagon</title>
        ${rings}
        ${spokes}
        <polygon points="${polyCoords}" fill="var(--accent-dim)" stroke="var(--accent)" stroke-width="1.8" stroke-linejoin="round"/>
        ${dots}
      </svg>
    `;
  }

  function renderTokenCurveSvg(series, ceiling) {
    const pts = Array.isArray(series) && series.length ? series : [{ tokens: 0 }, { tokens: 0 }];
    const normPts = pts.length === 1 ? [pts[0], pts[0]] : pts;
    const vals = normPts.map((p) => Number(p.tokens || 0));
    const maxV = Math.max(Number(ceiling || 200000), ...vals, 10000);
    const w = 320;
    const h = 72;
    const padX = 6;
    const padY = 8;
    const rescueY = h - padY - (0.68 * (h - padY * 2));
    const gradId = `ctxGrad_${++svgUid}`;

    const coords = normPts.map((p, i) => {
      const x = padX + (i / Math.max(1, normPts.length - 1)) * (w - padX * 2);
      const y = h - padY - (Math.min(1, Number(p.tokens || 0) / maxV) * (h - padY * 2));
      return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)), compacted: Boolean(p.compacted) };
    });
    const line = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x},${c.y}`).join(' ');
    const area = `${line} L${coords[coords.length - 1].x},${h - 4} L${coords[0].x},${h - 4} Z`;
    const last = coords[coords.length - 1];
    const stroke = (vals[vals.length - 1] / maxV) >= 0.68 ? 'var(--warn)' : 'var(--accent)';

    const compactionMarkers = coords
      .filter((c) => c.compacted)
      .map((c) => `<line x1="${c.x}" y1="4" x2="${c.x}" y2="${h - 4}" stroke="var(--danger)" stroke-width="1.4" stroke-dasharray="2 2"/><circle cx="${c.x}" cy="${c.y}" r="3.2" fill="var(--danger)"/>`)
      .join('');

    return `
      <svg class="token-curve-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Context window token fill trajectory">
        <title>Context window token fill trajectory</title>
        <defs>
          <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${stroke}" stop-opacity="0.32"/>
            <stop offset="100%" stop-color="${stroke}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <line x1="4" y1="${rescueY.toFixed(1)}" x2="${w - 4}" y2="${rescueY.toFixed(1)}" stroke="var(--danger)" stroke-opacity="0.55" stroke-dasharray="4 4" stroke-width="1.2"/>
        <path d="${area}" fill="url(#${gradId})"/>
        <path d="${line}" fill="none" stroke="${stroke}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
        ${compactionMarkers}
        <circle cx="${last.x}" cy="${last.y}" r="3.5" fill="${stroke}"/>
      </svg>
    `;
  }

  function renderSparklineSvg(points, rescuePct = 68, { compact = false, runtime = 'agy', urgency = 'HEALTHY' } = {}) {
    const raw = Array.isArray(points) && points.length ? points : [{ fill_pct: 0 }, { fill_pct: 0 }];
    const pts = raw.length === 1 ? [raw[0], raw[0]] : raw;
    const w = compact ? 74 : 220;
    const h = compact ? 24 : 38;
    const padX = compact ? 2 : 4;
    const padY = compact ? 3 : 4;
    const strokeByUrg = urgency === 'CRITICAL'
      ? 'var(--danger)'
      : (urgency === 'WARNING'
        ? 'var(--warn)'
        : (runtime === 'muse' ? 'var(--muse-accent)' : (runtime === 'hermes' ? 'var(--ok)' : 'var(--accent)')));
    const gradId = `spg_${++svgUid}`;
    const rescueY = h - padY - (Math.min(100, Math.max(0, Number(rescuePct || 68))) / 100) * (h - padY * 2);

    const coords = pts.map((p, i) => {
      const pct = typeof p === 'number' ? p : Number(p.fill_pct ?? 0);
      const x = padX + (i / Math.max(1, pts.length - 1)) * (w - padX * 2);
      const y = h - padY - (Math.min(100, Math.max(0, pct)) / 100) * (h - padY * 2);
      return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)), compacted: Boolean(p?.compacted) };
    });
    const line = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x},${c.y}`).join(' ');
    const area = `${line} L${coords[coords.length - 1].x},${h - 2} L${coords[0].x},${h - 2} Z`;
    const last = coords[coords.length - 1];
    const compactMarks = compact
      ? ''
      : coords.filter((c) => c.compacted).map((c) => `<line x1="${c.x}" y1="2" x2="${c.x}" y2="${h - 2}" stroke="var(--danger)" stroke-width="1.2" stroke-dasharray="2 2"/>`).join('');

    return `
      <svg class="${compact ? 'mini-spark-svg' : 'rt-sparkline-svg'}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${esc(String(runtime).toUpperCase())} context burn sparkline">
        <title>${esc(String(runtime).toUpperCase())} context burn sparkline</title>
        <defs>
          <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${strokeByUrg}" stop-opacity="0.30"/>
            <stop offset="100%" stop-color="${strokeByUrg}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <line x1="${padX}" y1="${rescueY.toFixed(1)}" x2="${w - padX}" y2="${rescueY.toFixed(1)}" stroke="var(--danger)" stroke-opacity="0.48" stroke-dasharray="3 3" stroke-width="1"/>
        <path d="${area}" fill="url(#${gradId})"/>
        <path d="${line}" fill="none" stroke="${strokeByUrg}" stroke-width="${compact ? '1.6' : '2'}" stroke-linecap="round" stroke-linejoin="round"/>
        ${compactMarks}
        <circle cx="${last.x}" cy="${last.y}" r="${compact ? '2.2' : '2.8'}" fill="${strokeByUrg}"/>
      </svg>
    `;
  }

  // --------------------------------------------------------------------------
  // Renderers
  // --------------------------------------------------------------------------
  function renderKpis() {
    const ov = state.overview;
    if (!ov) return;
    const s = ov.summary || {};
    const mon = ov.monitor_metrics || {};
    const rt = s.runtime_counts || {};
    $('#kpi-sessions').textContent = String(Number(s.total_sessions || 0));
    $('#kpi-sessions-sub').textContent = `${Number(rt.agy || 0)} AGY · ${Number(rt.hermes || 0)} Hermes · ${Number(rt.muse || 0)} Muse · ${Number(s.cross_agent_handoffs || 0)} handoff${Number(s.cross_agent_handoffs || 0) === 1 ? '' : 's'}`;

    const actionable = Number(s.forge_ready || 0) + Number(s.evolve_ready || 0) + Number(s.incubating || 0);
    $('#kpi-actionable').textContent = String(actionable);
    $('#kpi-actionable-sub').textContent = `${Number(s.forge_ready || 0)} Forge · ${Number(s.evolve_ready || 0)} Evolve · ${Number(s.incubating || 0)} Incubating`;

    const blocked = Number(s.hold_observe || 0) + Number(s.route_existing || 0);
    $('#kpi-blocked').textContent = String(blocked);
    $('#kpi-blocked-sub').textContent = `${Number(s.hold_observe || 0)} Held · ${Number(s.route_existing || 0)} Routed · Health ${Number(s.fleet_health_score ?? 100)}/100`;

    $('#kpi-gate').textContent = Number(ov.policy?.spawn_threshold || 0.70).toFixed(2);
    if (state.calibration) {
      $('#kpi-gate-sub').textContent = `Proofs: ${Number(state.calibration.passed || 0)}/${Number(state.calibration.total || 0)} (${Number(state.calibration.accuracy_pct || 0)}%)`;
    }

    const wp = $('#watcher-pill-text');
    const wdot = $('#watcher-dot');
    const banner = $('#offline-banner');
    if (banner) banner.classList.toggle('is-hidden', !state.offlineMode);
    if (wdot) wdot.classList.toggle('live-dot--offline', state.offlineMode);
    if (wp) {
      if (state.offlineMode) {
        wp.textContent = `PREVIEW · ${Number(s.total_sessions || 0)} SIM · IN-BROWSER`;
      } else {
        const ms = mon.last_scan_ms != null ? `${Number(mon.last_scan_ms).toFixed(1)}ms` : 'live';
        const hit = mon.cache_hit_ratio != null ? ` · ${Math.round(Number(mon.cache_hit_ratio) * 100)}% HIT` : '';
        wp.textContent = `LIVE · ${Number(s.total_sessions || 0)} WIN · ${ms}${hit}`;
      }
    }

    $$('.mode-btn').forEach((b) => {
      const on = b.dataset.mode === ov.policy?.mode;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    renderHandoffStrip();
  }

  function renderHandoffStrip() {
    const host = $('#handoff-strip');
    if (!host) return;
    const handoffs = state.overview?.handoffs || [];
    if (!handoffs.length) {
      host.classList.add('is-hidden');
      host.innerHTML = '';
      return;
    }
    host.classList.remove('is-hidden');
    host.innerHTML = handoffs.map((h) => {
      const urg = String(h.urgency || 'NOMINAL').toUpperCase();
      const urgCls = urg === 'CRITICAL' ? 'eta-pill--critical' : (urg === 'WARNING' ? 'eta-pill--warning' : 'eta-pill--healthy');
      const etaLabel = h.pre_compaction_rescue
        ? `⚡ RESCUE ${Math.round(Number(h.max_context_fill_pct || 0))}%`
        : fmtEta(h.min_eta_minutes, h.min_turns_to_compaction);
      const vc = h.vault_continuity || null;
      const vcLoops = Number(vc?.open_loops_count || 0);
      const vcPill = vcLoops > 0
        ? `<span class="eta-pill ${Number(vc?.high_severity_count || 0) > 0 ? 'eta-pill--critical' : 'eta-pill--warning'}" style="margin-left:6px;">⚠ ${vcLoops} Vault ${vcLoops === 1 ? 'loop' : 'loops'}</span>`
        : '';
      const warningLines = Array.isArray(vc?.warning_lines) ? vc.warning_lines : [];
      const vcNote = vcLoops > 0 && warningLines.length
        ? `<div class="kpi-sub" style="color:var(--warn);margin-top:4px;">${warningLines.slice(0, 3).map((ln) => `<div>• ${esc(ln)}</div>`).join('')}</div>`
        : '';
      return `
        <div class="handoff-alert">
          <div class="handoff-alert-copy">
            <div class="eyebrow">CROSS-AGENT HANDOFF · ${esc((h.runtimes || []).map((r) => String(r).toUpperCase()).join(' ↔ '))}</div>
            <strong>${esc(h.name)}</strong> <span class="kpi-sub">(${Number(h.session_count || 0)} sessions · peak CTX ${Math.round(Number(h.max_context_fill_pct || 0))}%)</span>
            <span class="eta-pill ${urgCls}" style="margin-left:6px;">${esc(etaLabel)}</span>
            ${vcPill}
            <div class="kpi-sub">${esc(h.summary)}</div>
            ${vcNote}
          </div>
          <button type="button" class="btn-primary btn-sm" data-select-handoff-session="${esc(h.top_session_id)}">Inspect Handoff →</button>
        </div>
      `;
    }).join('');
  }

  function filteredSessions() {
    const list = state.overview?.sessions || [];
    if (state.filter === 'agy' || state.filter === 'hermes' || state.filter === 'muse') {
      return list.filter((s) => s.runtime === state.filter);
    }
    if (state.filter === 'primary') {
      return list.filter((s) => !s.is_subagent);
    }
    if (state.filter === 'actionable') {
      return list.filter((s) => ['FORGE_BOT', 'EVOLVE_BOT', 'INCUBATING'].includes(s.decision));
    }
    if (state.filter === 'rescue') {
      return list.filter((s) => s.pre_compaction_rescue || s.timing_phase === 'PRE_COMPACTION_RESCUE');
    }
    if (state.filter === 'handoff') {
      return list.filter((s) => Boolean(s.handoff?.cross_agent));
    }
    return list;
  }

  function renderSessionList() {
    const host = $('#session-list');
    if (!host) return;
    const list = filteredSessions();
    if (!list.length) {
      host.innerHTML = '<div class="empty-box">No monitored sessions match this filter. Try "All" or run a scenario in the Calibration Lab.</div>';
      return;
    }

    if (!state.selectedSessionId || !list.some((s) => s.session_id === state.selectedSessionId)) {
      state.selectedSessionId = list[0].session_id;
      state.editingBlueprint = false;
    }

    host.innerHTML = list.map((v) => {
      const cw = v.context_window || {};
      const fillPct = Math.min(100, Math.max(0, Number(cw.fill_pct || 0)));
      const fillCls = v.timing_phase === 'PRE_COMPACTION_RESCUE' ? 'ctx-bar-fill--rescue' : (fillPct < 15 ? 'ctx-bar-fill--low' : '');
      const rescuePct = Math.round(Number(state.overview?.policy?.pre_compaction_fill || 0.68) * 100);
      const fam = (v.focus?.family_members?.length || 0) > 1
        ? `${v.focus.dominant_entity} (${v.focus.family_members.length} repos)`
        : (v.focus?.dominant_entity || 'general / no anchor');
      const sharePct = Math.round(Number(v.focus?.dominant_share || 0) * 100);
      const arch = v.blueprint?.archetype_label || 'Observer';
      const isSelected = v.session_id === state.selectedSessionId;
      const rtCls = v.runtime === 'muse' ? 'runtime-tag--muse' : (v.is_active ? 'runtime-tag--active' : '');
      const subCnt = Number(v.telemetry?.subagent_count || 0);
      const subBadge = v.is_subagent
        ? '<span class="runtime-tag runtime-tag--sub">SUBAGENT</span>'
        : (subCnt > 0 ? `<span class="runtime-tag runtime-tag--sub">${subCnt} SUB</span>` : '');
      const handoffBadge = v.handoff?.cross_agent
        ? `<span class="runtime-tag runtime-tag--handoff">${esc((v.handoff.runtimes || []).map((r) => String(r).toUpperCase()).join('↔'))}</span>`
        : '';
      const decTok = safeToken(v.decision, 'HOLD_OBSERVE');
      const compCnt = Number(cw.compaction_count || 0);
      return `
        <button type="button" class="session-card ${isSelected ? 'is-selected' : ''}" aria-pressed="${isSelected ? 'true' : 'false'}" data-session-id="${esc(v.session_id)}">
          <div class="session-top">
            <div class="session-tags">
              <span class="runtime-tag ${rtCls}">${esc(v.runtime)}${v.is_active ? ' · LIVE' : ''}</span>
              ${subBadge}
              ${handoffBadge}
              <span class="runtime-tag">${esc(arch)}</span>
            </div>
            <span class="decision-badge decision-badge--${decTok}">${esc(v.decision)}</span>
          </div>
          <div class="session-title">${esc(v.title)}</div>
          <div class="ctx-bar-track" title="Context occupancy vs compaction ceiling">
            <div class="ctx-bar-fill ${fillCls}" style="width:${fillPct}%"></div>
            <div class="ctx-rescue-mark" style="left:${rescuePct}%"></div>
          </div>
          <div class="session-meta-row">
            <span>CTX ${fillPct.toFixed(0)}% (${fmtTokens(cw.current_tokens)}/${fmtTokens(cw.compaction_ceiling)})${compCnt ? ` · ${compCnt}×C` : ''}</span>
            <span>FOCUS ${esc(fam)} (${sharePct}%)</span>
            <span>SCORE ${Number(v.composite_score || 0).toFixed(2)}</span>
          </div>
        </button>
      `;
    }).join('');
  }

  function renderBlueprintMarkdownClient(bp) {
    const safePrompt = String(bp.system_prompt || '').replace(/```/g, "'''");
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
      ...(bp.pinned_memories || []).map((m) => `- ${String(m)}`),
      '',
      '## Verified Command Gates',
      ...(bp.verified_commands || []).map((c) => `- \`${String(c)}\``),
      '',
    ];
    return lines.join('\n');
  }

  function renderVerdictMarkup(v, { interactive = true } = {}) {
    if (!v) return '<div class="empty-box">No monitored session matches this filter. Select another filter or run a What-If simulation in the Calibration Lab.</div>';
    const cw = v.context_window || {};
    const ax = v.axes || {};
    const bp = v.blueprint;
    const repo = bp?.repo_enrichment;
    const incLeft = Math.round(Number(v.incubate_threshold || 0.46) * 100);
    const forgeLeft = Math.round(Number(v.spawn_threshold || 0.70) * 100);
    const needleLeft = Math.min(99, Math.max(1, Math.round(Number(v.composite_score || 0) * 100)));

    const axesRows = [
      ['G · Entity Gravity', ax.entity_gravity],
      ['D · Commitment Depth', ax.commitment_depth],
      ['W · Context Pressure', ax.context_pressure],
      ['F · Specialization ROI', ax.specialization_gain],
      ['N · Anti-Bloat Novelty', ax.novelty],
    ].map(([label, val]) => {
      const pct = Math.round(Number(val || 0) * 100);
      return `
        <div>
          <div class="axis-row-head"><span>${esc(label)}</span><strong>${Number(val || 0).toFixed(2)}</strong></div>
          <div class="axis-track"><div class="axis-fill" style="width:${pct}%"></div></div>
        </div>
      `;
    }).join('');

    const guardsHtml = (v.anti_overbot_guards || []).length
      ? `<ul class="reason-list reason-list--guard">${v.anti_overbot_guards.map((g) => `<li>${esc(g)}</li>`).join('')}</ul>`
      : '<div class="kpi-sub" style="margin-top:6px;">No over-bot guards tripped.</div>';

    const triggersHtml = (v.anti_underbot_triggers || []).length
      ? `<ul class="reason-list reason-list--boost">${v.anti_underbot_triggers.map((t) => `<li>${esc(t)}</li>`).join('')}</ul>`
      : '<div class="kpi-sub" style="margin-top:6px;">No urgent under-bot triggers yet.</div>';

    const missingHtml = (v.missing_to_forge || []).length
      ? `<div class="eyebrow" style="margin-top:10px;">MISSING TO PROMOTE</div><ul class="reason-list">${v.missing_to_forge.map((m) => `<li>${esc(m)}</li>`).join('')}</ul>`
      : '';

    const primaryActionLabel = v.decision === 'EVOLVE_BOT'
      ? `Evolve '${v.matched_bot?.name || bp?.name}' & Sync`
      : `Forge '${bp?.name || 'Bot'}' & Sync to :8190`;

    const evoDiffHtml = (v.decision === 'EVOLVE_BOT' && (v.evolution_delta || []).length)
      ? `<div class="evo-diff-box"><div class="eyebrow" style="color:var(--ok);">+ EVOLUTION MEMORY DIFF (${Number(v.evolution_delta.length)} NEW INSIGHTS TO INJECT)</div><ul class="evo-diff-list">${v.evolution_delta.map((m) => `<li>+ ${esc(m)}</li>`).join('')}</ul></div>`
      : '';

    const gitStripHtml = repo
      ? `<div class="git-strip">
           ${repo.branch ? `<span>⎇ ${esc(repo.branch)}</span>` : ''}
           ${Number(repo.dirty_files || 0) ? `<span>· ${Number(repo.dirty_files)} dirty</span>` : '<span>· clean tree</span>'}
           ${(repo.manifests || []).length ? `<span>· ${esc(repo.manifests.join(', '))}</span>` : ''}
           ${(repo.recent_commits || []).length ? `<span>· ${esc(String(repo.recent_commits[0] || '').slice(0, 56))}</span>` : ''}
         </div>`
      : '';

    // Surface matching Chronicle Vault continuity warnings inside Inspector when present
    const matchingHandoff = (state.overview?.handoffs || []).find((h) => (h.session_ids || []).includes(v.session_id));
    const vc = matchingHandoff?.vault_continuity || bp?.vault_continuity || null;
    const vaultLines = Array.isArray(vc?.warning_lines) ? vc.warning_lines : [];
    const vaultHtml = vaultLines.length
      ? `<div class="vault-box"><div class="eyebrow" style="color:var(--warn);">CHRONICLE VAULT CONTINUITY GUARDRAILS (${Number(vc.open_loops_count || vaultLines.length)})</div><ul>${vaultLines.map((ln) => `<li>${esc(ln)}</li>`).join('')}</ul></div>`
      : '';

    const bpIdSafe = safeToken(bp?.id || bp?.name || 'bot', 'bot');
    const bpHtml = bp ? `
      <div class="blueprint-box">
        <div class="section-head" style="margin-bottom:8px;">
          <div>
            <div class="eyebrow">SYNTHESIZED BOT IDENTITY · ${esc(bp.archetype_label)} (${Math.round(Number(bp.archetype_confidence || 0.7) * 100)}%)</div>
            <div class="section-title" style="font-size:16px;">${esc(bp.name)} <code style="font-size:12px;color:var(--accent);">${esc(bp.memory_tag)}</code></div>
          </div>
          <span class="runtime-tag">${esc(bp.default_engine)} · ${esc(bp.default_model)}</span>
        </div>
        <div class="kpi-sub">${esc(bp.tagline)}${bp.project_path ? ` · ${esc(bp.project_path)}` : ''}</div>
        ${gitStripHtml}
        ${vaultHtml}
        ${evoDiffHtml}
        <pre class="blueprint-prompt">${esc(bp.system_prompt)}</pre>
        ${bp.key_files?.length ? `<div class="eyebrow">HARVESTED KEY FILES</div><div class="chip-row">${bp.key_files.map((f) => `<span class="mini-chip">${esc(f)}</span>`).join('')}</div>` : ''}
        ${bp.verified_commands?.length ? `<div class="eyebrow" style="margin-top:10px;">VERIFIED COMMAND GATES</div><div class="chip-row">${bp.verified_commands.map((c) => `<span class="mini-chip">${esc(c)}</span>`).join('')}</div>` : ''}
        ${bp.pinned_memories?.length ? `<div class="eyebrow" style="margin-top:10px;">DISTILLED PINNED MEMORIES (${Number(bp.pinned_memories.length)})</div><ul class="reason-list">${bp.pinned_memories.map((m) => `<li>${esc(m)}</li>`).join('')}</ul>` : ''}
        ${interactive ? `
          <div class="blueprint-editor ${state.editingBlueprint ? '' : 'is-hidden'}" id="bp-editor-box">
            <div class="eyebrow">CUSTOMIZE BLUEPRINT BEFORE FORGING (LIVE REFRESH PAUSED WHILE EDITING)</div>
            <div class="bp-edit-row">
              <label class="field"><span class="field-label">Bot Name</span><input type="text" class="input-field" id="bp-edit-name" value="${esc(bp.name)}"></label>
              <label class="field"><span class="field-label">Default Engine</span>
                <select class="input-field" id="bp-edit-engine">
                  <option value="agy" ${bp.default_engine === 'agy' ? 'selected' : ''}>AGY (Deep Engineering)</option>
                  <option value="hermes" ${bp.default_engine === 'hermes' ? 'selected' : ''}>Hermes (Fast Ops)</option>
                  <option value="muse" ${bp.default_engine === 'muse' ? 'selected' : ''}>Meta Muse Code (VR / Systems)</option>
                </select>
              </label>
            </div>
            <label class="field"><span class="field-label">System Prompt</span><textarea class="input-field" id="bp-edit-prompt" rows="4">${esc(bp.system_prompt)}</textarea></label>
          </div>
          <div class="inspector-actions">
            <button type="button" class="btn-primary" data-forge-session="${esc(v.session_id)}" data-forge-action="${v.decision === 'EVOLVE_BOT' ? 'EVOLVE_BOT' : 'FORGE_BOT'}">${esc(primaryActionLabel)}</button>
            <button type="button" class="btn-ghost" data-toggle-bp-edit="1" aria-expanded="${state.editingBlueprint ? 'true' : 'false'}">${state.editingBlueprint ? 'Hide Editor' : '✎ Customize'}</button>
            <button type="button" class="btn-ghost" data-copy-prompt="${esc(v.session_id)}">Copy Prompt</button>
            <button type="button" class="btn-ghost" data-export-md="${esc(v.session_id)}" data-export-slug="${bpIdSafe}">↓ Export .md</button>
            <button type="button" class="btn-ghost" data-export-json="${esc(v.session_id)}" data-export-slug="${bpIdSafe}">↓ .json</button>
            <button type="button" class="btn-danger" data-feedback-kind="dismiss_overbot" data-feedback-entity="${esc(v.focus?.dominant_entity || '')}" data-feedback-session="${esc(v.session_id)}">Dismiss (Over-Bot)</button>
            ${['HOLD_OBSERVE', 'INCUBATING'].includes(v.decision) ? `<button type="button" class="btn-ghost" data-forge-session="${esc(v.session_id)}" data-forge-action="FORGE_BOT" data-calibrate-underbot="1">Force Forge (Under-Bot)</button>` : ''}
          </div>
        ` : ''}
      </div>
    ` : '<div class="empty-box" style="margin-top:12px;">No anchored repo, domain, or named project — intentionally withholding bot synthesis to prevent bloat.</div>';

    const handoffHtml = v.handoff?.cross_agent
      ? `<div class="handoff-box"><strong style="color:var(--accent);">CROSS-AGENT HANDOFF (${esc((v.handoff.runtimes || []).map((r) => String(r).toUpperCase()).join(' ↔ '))}):</strong> Multiple AI runtimes share <code>${esc(v.focus?.dominant_entity || '')}</code> — recommended action: <code>${esc(v.handoff.recommended_action)}</code>.</div>`
      : '';

    const decTok = safeToken(v.decision, 'HOLD_OBSERVE');
    const subCnt = Number(v.telemetry?.subagent_count || 0);
    const distEnt = Number(v.focus?.distinct_entities || 0);

    return `
      <div class="inspector-head">
        <div>
          <div class="eyebrow">${esc(String(v.runtime || '').toUpperCase())} · ${esc(v.model)} · ${esc(v.timing_phase)}${v.is_subagent ? ' · SUBAGENT WORKER' : ''}</div>
          <h2 class="section-title">${esc(v.title)}</h2>
          <div class="kpi-sub" style="margin-top:3px;">${esc(v.session_id)} · ${Number(v.telemetry?.turn_count || 0)} turns · ${Number(v.telemetry?.step_count || 0)} steps · ${Number(v.telemetry?.mutation_count || 0)} writes · ${Number(v.telemetry?.error_count || 0)} errors${subCnt > 0 ? ` · ${subCnt} subagents` : ''} · Recurrence ×${Number(v.recurrence_count || 1)}</div>
        </div>
        <span class="decision-badge decision-badge--${decTok}">${esc(v.decision)}</span>
      </div>
      ${handoffHtml}

      <div class="inspector-verdict-box">
        <div><strong>Governor Verdict:</strong> ${esc(v.verdict_summary)}</div>
        <div class="hysteresis-band-wrap">
          <div class="hysteresis-track" title="Schmitt-Trigger Hysteresis Band">
            <div class="hyst-zone-inc" style="left:${incLeft}%;width:${Math.max(0, forgeLeft - incLeft)}%"></div>
            <div class="hyst-zone-forge" style="left:${forgeLeft}%"></div>
            <div class="hyst-needle" style="left:${needleLeft}%"></div>
          </div>
          <div class="hyst-labels">
            <span>0.00 HOLD</span>
            <span>INCUBATE ${Number(v.incubate_threshold || 0.46).toFixed(2)}</span>
            <span>FORGE ${Number(v.spawn_threshold || 0.70).toFixed(2)}</span>
            <span>SCORE ${Number(v.composite_score || 0).toFixed(2)}</span>
          </div>
        </div>
      </div>

      <div class="inspector-two-col">
        <div class="subpanel">
          <div class="eyebrow">5-AXIS EQUILIBRIUM SIGNALS</div>
          <div class="radar-axes-layout">
            ${renderRadarPentagonSvg(ax)}
            <div class="axis-list" style="margin-top:0;">${axesRows}</div>
          </div>
        </div>

        <div class="subpanel">
          <div class="eyebrow">CONTEXT WINDOW &amp; COMPACTION HORIZON</div>
          ${renderTokenCurveSvg(cw.token_series, cw.compaction_ceiling)}
          <div class="session-meta-row">
            <span>${fmtTokens(cw.current_tokens)} / ${fmtTokens(cw.compaction_ceiling)} (${Number(cw.fill_pct ?? 0).toFixed(1)}%)</span>
            <span>${fmtTokens(cw.velocity_per_min)} tok/min</span>
          </div>
          <div class="kpi-sub" style="margin-top:6px;">
            Peak: ${fmtTokens(cw.peak_tokens)} · Compactions: ${Number(cw.compaction_count || 0)} ·
            Est. compaction: ${cw.est_minutes_to_compaction != null ? `${Number(cw.est_minutes_to_compaction)} min` : 'stable'}
            ${distEnt ? ` · Entropy ${Number(v.focus?.normalized_entropy || 0).toFixed(2)} (${distEnt} target${distEnt === 1 ? '' : 's'})` : ''}
          </div>
        </div>
      </div>

      <div class="inspector-two-col">
        <div class="subpanel">
          <div class="eyebrow">ANTI-OVERBOT GUARDS</div>
          ${guardsHtml}
          ${missingHtml}
        </div>
        <div class="subpanel">
          <div class="eyebrow">ANTI-UNDERBOT TRIGGERS</div>
          ${triggersHtml}
        </div>
      </div>

      ${bpHtml}
    `;
  }

  function renderInspector({ force = false } = {}) {
    const card = $('#inspector-card');
    if (!card) return;
    // Never wipe active Blueprint Editor inputs during 6-second background SSE ticks
    if (!force && (state.editingBlueprint || card.querySelector('#bp-editor-box')?.contains(document.activeElement))) {
      return;
    }
    const list = filteredSessions();
    const found = list.find((s) => s.session_id === state.selectedSessionId) || list[0] || null;
    card.innerHTML = renderVerdictMarkup(found, { interactive: true });
  }

  function renderCalibration() {
    const host = $('#proof-list');
    const brkHost = $('#proof-breakdown');
    const cal = state.calibration;
    if (!host || !cal) return;
    const b = cal.breakdown;
    if (brkHost && b) {
      brkHost.innerHTML = `
        <div class="proof-stat"><div class="proof-stat-label">Over-Bot Guards</div><div class="proof-stat-val">${Number(b.overbot_guards?.passed ?? 0)}/${Number(b.overbot_guards?.total ?? 0)}</div></div>
        <div class="proof-stat"><div class="proof-stat-label">Under-Bot Triggers</div><div class="proof-stat-val">${Number(b.underbot_triggers?.passed ?? 0)}/${Number(b.underbot_triggers?.total ?? 0)}</div></div>
        <div class="proof-stat"><div class="proof-stat-label">Muse &amp; Handoff</div><div class="proof-stat-val">${Number(b.muse_and_handoff?.passed ?? 0)}/${Number(b.muse_and_handoff?.total ?? 0)}</div></div>
        <div class="proof-stat"><div class="proof-stat-label">FP / FN Rate</div><div class="proof-stat-val">${Number(b.false_positive_rate_pct ?? 0)}% / ${Number(b.false_negative_rate_pct ?? 0)}%</div></div>
      `;
    }
    host.innerHTML = (cal.scenarios || []).map((sc) => `
      <div class="proof-row">
        <div class="proof-top">
          <strong>${esc(sc.name)}</strong>
          <span class="${sc.passed ? 'proof-pass' : 'proof-fail'}">${sc.passed ? 'PASS' : 'MISMATCH'} · ${esc(sc.actual)}</span>
        </div>
        <div class="kpi-sub">${esc(sc.description)}</div>
        <div class="session-meta-row">
          <span>Expected: ${esc(sc.expected)}</span>
          <span>Score: ${Number(sc.composite_score || 0).toFixed(2)} (${esc(sc.timing_phase)})</span>
          <span>${sc.archetype ? esc(sc.archetype) : 'No bot spawned'}</span>
        </div>
      </div>
    `).join('');
  }

  function renderFleetAndArchetypes() {
    const ov = state.overview;
    if (!ov) return;

    const hyg = ov.fleet_hygiene || {};
    const hBadge = $('#fleet-health-badge');
    if (hBadge) {
      hBadge.textContent = `${Number(hyg.health_score ?? 100)}/100 · ${hyg.grade || 'OPTIMAL'}`;
    }
    const hBody = $('#fleet-hygiene-body');
    if (hBody) {
      const dupes = hyg.duplicate_pairs || [];
      const dormant = hyg.dormant_bots || [];
      if (!dupes.length && !dormant.length) {
        hBody.innerHTML = `<div class="kpi-sub" style="color:var(--ok);">Zero duplicate bot pairs and zero dormant sprawl detected across ${Number(hyg.fleet_count ?? 0)} unified fleet bots.</div>`;
      } else {
        const dupeHtml = dupes.map((d) => `
          <div class="hygiene-row">
            <div>
              <strong>Overlap (${Math.round(Number(d.similarity || 0) * 100)}%):</strong> <code>${esc(d.keep_name)}</code> ↔ <code>${esc(d.absorb_name)}</code>
              <div class="kpi-sub">${esc((d.reasons || []).join(' · '))}</div>
            </div>
            <button type="button" class="btn-primary btn-sm" data-merge-keep="${esc(d.keep_id)}" data-merge-absorb="${esc(d.absorb_id)}">Merge into ${esc(d.keep_name)}</button>
          </div>
        `).join('');
        const dormHtml = dormant.map((d) => {
          const mc = Number(d.memory_count || 0);
          return `
            <div class="hygiene-row">
              <div>
                <strong>Dormant (${Number(d.age_days || 0)}d):</strong> <code>${esc(d.name)}</code> (${mc} ${mc === 1 ? 'memory' : 'memories'})
                <div class="kpi-sub">${esc(d.suggestion)}</div>
              </div>
            </div>
          `;
        }).join('');
        hBody.innerHTML = dupeHtml + dormHtml;
      }
    }

    const pill = $('#bot-os-bridge-pill');
    if (pill) {
      const online = Boolean(ov.summary?.bot_os_online);
      const bLen = Number(ov.bots?.length || 0);
      pill.textContent = online ? `ZOTH BOT OS :8190 LINKED (${bLen} BOTS)` : `LOCAL MODE (${bLen} BOTS)`;
    }

    const fleet = $('#fleet-grid');
    if (fleet) {
      const bots = ov.bots || [];
      fleet.innerHTML = bots.length
        ? bots.map((b) => `
            <article class="fleet-card">
              <div class="session-top">
                <strong>${esc(b.name)}</strong>
                <span class="runtime-tag ${b.synced_to_bot_os || b.source === 'zoth-bot-os' ? 'runtime-tag--active' : ''}">${esc(b.memory_tag || `bot:${b.id}`)}</span>
              </div>
              <div class="kpi-sub">${esc(b.tagline || b.archetype_label || 'Project Bot')}</div>
              ${b.project_path ? `<div class="kpi-sub"><code>${esc(b.project_path)}</code></div>` : ''}
              <div class="session-meta-row">
                <span>${esc(b.default_engine || 'agy')}</span>
                <span>${esc(b.source || 'synced')}</span>
              </div>
            </article>
          `).join('')
        : '<div class="empty-box">No bots registered yet.</div>';
    }

    const archGrid = $('#archetype-grid');
    if (archGrid) {
      archGrid.innerHTML = (ov.archetypes || []).map((a) => `
        <article class="fleet-card">
          <div class="session-top">
            <strong>${esc(a.label)}</strong>
            <span class="runtime-tag">${esc(a.engine)}</span>
          </div>
          <div class="kpi-sub" style="color:var(--text-secondary);">${esc(a.mission)}</div>
          <div class="kpi-sub">Default model: <code>${esc(a.model)}</code></div>
        </article>
      `).join('');
    }
  }

  function renderPolicyAndLedger({ force = false } = {}) {
    const ov = state.overview;
    if (!ov) return;
    const pol = ov.policy || {};
    const formEl = $('#policy-form');
    const formFocused = formEl && formEl.contains(document.activeElement);

    if (force || (!state.policyDirty && !formFocused)) {
      const setRange = (id, valId, val, fmt) => {
        const el = $(id);
        if (el) el.value = String(val);
        const lbl = $(valId);
        if (lbl) lbl.textContent = fmt(val);
      };
      setRange('#pol-spawn', '#pol-spawn-val', Math.round(Number(pol.spawn_threshold || 0.70) * 100), (v) => (v / 100).toFixed(2));
      setRange('#pol-inc', '#pol-inc-val', Math.round(Number(pol.incubate_threshold || 0.46) * 100), (v) => (v / 100).toFixed(2));
      setRange('#pol-rescue', '#pol-rescue-val', Math.round(Number(pol.pre_compaction_fill || 0.68) * 100), (v) => `${v}%`);
      setRange('#pol-share', '#pol-share-val', Math.round(Number(pol.min_dominant_share || 0.45) * 100), (v) => `${v}%`);
      if ($('#pol-dwell')) $('#pol-dwell').value = String(pol.min_dwell_ticks ?? 2);
      if ($('#pol-budget')) $('#pol-budget').value = String(pol.max_spawns_per_hour ?? 4);
      if ($('#pol-cooldown')) $('#pol-cooldown').value = String(pol.cooldown_sec ?? 180);
      if ($('#pol-subagents')) $('#pol-subagents').checked = Boolean(pol.suppress_subagent_spawns ?? true);
      if ($('#pol-sync')) $('#pol-sync').checked = Boolean(pol.sync_to_bot_os);
    }

    const dirtyPill = $('#policy-dirty-pill');
    if (dirtyPill) dirtyPill.classList.toggle('is-hidden', !state.policyDirty);

    const cal = ov.calibration || {};
    if ($('#calibration-counters')) {
      $('#calibration-counters').textContent = `${Number(cal.accepted || 0)} accepted · ${Number(cal.evolved || 0)} evolved · ${Number(cal.dismissed_overbot || 0)} over-bot · ${Number(cal.forced_underbot || 0)} under-bot`;
    }

    const snooze = ov.snoozed_entities || {};
    const snoozeKeys = Object.keys(snooze);
    const sb = $('#snooze-block');
    if (sb) {
      sb.innerHTML = snoozeKeys.length
        ? `<div class="eyebrow">SNOOZED ENTITIES</div><div class="chip-row">${snoozeKeys.map((k) => `<button type="button" class="btn-ghost btn-sm" data-unsnooze="${esc(k)}">✕ Unsnooze ${esc(k)}</button>`).join('')}</div>`
        : '';
    }

    const ledger = $('#ledger-list');
    if (ledger) {
      const items = ov.ledger || [];
      ledger.innerHTML = items.length
        ? items.map((ev) => `
            <div class="ledger-item">
              <div class="session-top">
                <strong style="color:var(--accent);">${esc(ev.event)}</strong>
                <span style="color:var(--text-muted);">${esc(String(ev.created_at || '').slice(11, 19))}Z</span>
              </div>
              <div>${esc(ev.bot_name || ev.entity || ev.session_id || 'Policy updated')}${ev.new_threshold != null ? ` · threshold ${esc(ev.old_threshold)} → ${esc(ev.new_threshold)}` : ''}${ev.synced_to_bot_os ? ' · synced :8190' : ''}</div>
            </div>
          `).join('')
        : '<div class="empty-box">No ledger events recorded yet. Forge, evolve, or dismiss a candidate to populate the calibration log.</div>';
    }
  }

  function renderCompactionTimeline() {
    const tl = state.timeline;
    const grid = $('#timeline-runtime-grid');
    const listEl = $('#timeline-horizon-list');
    const toggleBtn = $('#btn-toggle-horizons');
    if (!tl || !grid || !listEl) return;

    const rescuePct = Number(tl.rescue_threshold_pct ?? 68);
    const fleetBurn = Number(tl.fleet_burn_tok_per_min || 0);
    const soonest = tl.soonest_compaction;

    const burnPill = $('#tl-fleet-burn');
    if (burnPill) burnPill.textContent = `BURN ${fmtTokens(fleetBurn)} tok/min`;
    const rescuePill = $('#tl-rescue-gate');
    if (rescuePill) rescuePill.textContent = `${Math.round(rescuePct)}% RESCUE`;
    const etaPill = $('#tl-soonest-eta');
    if (etaPill) {
      if (soonest) {
        const urg = safeToken(String(soonest.urgency || 'HEALTHY').toLowerCase(), 'healthy');
        etaPill.className = `eta-pill eta-pill--${urg}`;
        etaPill.textContent = soonest.pre_compaction_rescue
          ? `⚡ RESCUE · ${String(soonest.runtime || '').toUpperCase()} ${Math.round(Number(soonest.fill_pct || 0))}%`
          : `NEXT ${fmtEta(soonest.est_minutes_to_compaction, soonest.est_turns_to_compaction)}`;
      } else {
        etaPill.className = 'eta-pill eta-pill--healthy';
        etaPill.textContent = 'ETA STABLE';
      }
    }

    const cards = Array.isArray(tl.runtimes) ? tl.runtimes : [];
    grid.innerHTML = cards.map((rc) => {
      const rt = safeToken(rc.runtime, 'agy');
      const status = String(rc.status || 'IDLE');
      const urg = status === 'RESCUE' ? 'CRITICAL' : (status === 'ELEVATED' ? 'WARNING' : 'HEALTHY');
      const rtTagCls = rt === 'muse' ? 'runtime-tag--muse' : (rt === 'hermes' ? 'runtime-tag--hermes' : 'runtime-tag--agy');
      const statusCls = status === 'RESCUE' ? 'eta-pill--critical' : (status === 'ELEVATED' ? 'eta-pill--warning' : 'eta-pill--healthy');
      const sparkPts = (rc.sparkline_points && rc.sparkline_points.length)
        ? rc.sparkline_points
        : [{ fill_pct: 0 }, { fill_pct: 0 }];
      const clickAttr = rc.top_session_id ? `data-timeline-session="${esc(rc.top_session_id)}"` : `data-timeline-runtime="${esc(rt)}"`;
      const sessCnt = Number(rc.session_count || 0);
      const actCnt = Number(rc.active_count || 0);
      const burnPct = Number(rc.burn_pct_per_min || 0);
      return `
        <button type="button" class="rt-horizon-card rt-horizon-card--${rt} ${status === 'RESCUE' ? 'rt-horizon-card--critical' : ''}" ${clickAttr}>
          <div class="rt-horizon-top">
            <span class="runtime-tag ${rtTagCls}">${esc(rt.toUpperCase())} · ${sessCnt} WIN${actCnt ? ` (${actCnt} LIVE)` : ''}</span>
            <span class="eta-pill ${statusCls}">${status === 'IDLE' ? 'IDLE' : esc(fmtEta(rc.soonest_eta_min, rc.soonest_turns_left))}</span>
          </div>
          <div class="rt-horizon-metrics">
            <span class="rt-horizon-fill">${Math.round(Number(rc.max_fill_pct || 0))}%</span>
            <span class="rt-horizon-burn">${fmtTokens(rc.burn_tok_per_min)} tok/m${burnPct ? ` (${burnPct}%/m)` : ''}</span>
          </div>
          ${renderSparklineSvg(sparkPts, rescuePct, { compact: false, runtime: rt, urgency: urg })}
          <div class="rt-horizon-foot">
            <span class="rt-horizon-session">${rc.top_session_title ? esc(rc.top_session_title) : `No active ${esc(rt.toUpperCase())} windows`}</span>
            <span>${esc(status)}</span>
          </div>
        </button>
      `;
    }).join('');

    const horizons = (Array.isArray(tl.horizons) ? tl.horizons : []).slice(0, 5);
    if (toggleBtn) {
      toggleBtn.textContent = `${state.horizonsExpanded ? 'Hide' : 'Queue'} (${horizons.length})`;
      toggleBtn.setAttribute('aria-expanded', state.horizonsExpanded ? 'true' : 'false');
    }
    listEl.classList.toggle('is-hidden', !state.horizonsExpanded);
    if (!horizons.length) {
      listEl.innerHTML = '<div class="kpi-sub">No compaction horizons queued. Run a scan or simulate a session in Lab.</div>';
      return;
    }
    listEl.innerHTML = horizons.map((h) => {
      const urg = String(h.urgency || 'HEALTHY');
      const urgCls = urg === 'CRITICAL' ? 'eta-pill--critical' : (urg === 'WARNING' ? 'eta-pill--warning' : 'eta-pill--healthy');
      const rt = safeToken(h.runtime, 'agy');
      const rtCls = rt === 'muse' ? 'runtime-tag--muse' : (rt === 'hermes' ? 'runtime-tag--hermes' : 'runtime-tag--agy');
      const hoBadge = (h.handoff_runtimes && h.handoff_runtimes.length >= 2)
        ? `<span class="runtime-tag runtime-tag--handoff">${esc(h.handoff_runtimes.map((r) => String(r).toUpperCase()).join('↔'))}</span>`
        : '';
      const compCnt = Number(h.compaction_count || 0);
      return `
        <button type="button" class="horizon-row" data-timeline-session="${esc(h.session_id)}">
          <div class="horizon-row-main">
            <div class="horizon-row-title">
              <span class="runtime-tag ${rtCls}">${esc(rt)}</span>
              ${hoBadge}
              <span class="horizon-row-title-text">${esc(h.title || h.session_id)}</span>
            </div>
            <div class="horizon-row-sub">
              ${Math.round(Number(h.fill_pct || 0))}% fill (${fmtTokens(h.current_tokens)}/${fmtTokens(h.compaction_ceiling)}) ·
              ${fmtTokens(h.velocity_per_min)} tok/min${compCnt ? ` · ${compCnt}×C` : ''}
            </div>
          </div>
          <div class="horizon-row-stats">
            ${renderSparklineSvg(h.sparkline_points || h.sparkline, rescuePct, { compact: true, runtime: rt, urgency: urg })}
            <span class="eta-pill ${urgCls}">${h.pre_compaction_rescue ? `⚡ RESCUE ${Math.round(Number(h.fill_pct || 0))}%` : esc(fmtEta(h.est_minutes_to_compaction, h.est_turns_to_compaction))}</span>
          </div>
        </button>
      `;
    }).join('');
  }

  function applyOfflinePreview() {
    state.offlineMode = true;
    const bundle = buildOfflineBundle();
    state.overview = bundle.overview;
    state.timeline = bundle.timeline;
    state.calibration = bundle.calibration;
    if (!state.simPolicyTouched) {
      syncSimPolicyOverridesFromLive(bundle.overview.policy);
    }
    renderKpis();
    renderSessionList();
    renderInspector({ force: true });
    renderFleetAndArchetypes();
    renderPolicyAndLedger({ force: true });
    renderCompactionTimeline();
    renderCalibration();
  }

  async function refreshAll(force = false) {
    const seq = ++refreshSeq;
    // Sequential overview -> timeline prevents redundant dual force-scans & SSE storms
    const ov = await api(`/api/overview${force ? '?refresh=1' : ''}`);
    if (seq !== refreshSeq) return;
    if (ov && ov.ok) {
      state.offlineMode = false;
      state.overview = ov;
      if (!state.simPolicyTouched && ov.policy) {
        syncSimPolicyOverridesFromLive(ov.policy);
      }
      renderKpis();
      renderSessionList();
      renderInspector();
      renderFleetAndArchetypes();
      renderPolicyAndLedger();

      const tl = await api('/api/timeline');
      if (seq === refreshSeq && tl && tl.ok) {
        state.timeline = tl;
        renderCompactionTimeline();
      }
      return;
    }
    if (ov?.offline && !state.overview) {
      applyOfflinePreview();
    } else if (ov && !ov.aborted && force) {
      toast(`Refresh failed: ${ov.message || ov.error}`);
    }
  }

  async function refreshCalibration() {
    const cal = await api('/api/calibration');
    if (cal && cal.ok) {
      state.calibration = cal;
      renderKpis();
      renderCalibration();
      return true;
    }
    if (cal?.offline) {
      if (!state.overview) applyOfflinePreview();
      return true;
    }
    return false;
  }

  function syncSimPolicyOverridesFromLive(pol) {
    if (!pol) return;
    const sp = Math.round(Number(pol.spawn_threshold ?? 0.70) * 100);
    const rc = Math.round(Number(pol.pre_compaction_fill ?? 0.68) * 100);
    if ($('#sim-ov-spawn')) $('#sim-ov-spawn').value = String(sp);
    if ($('#sim-ov-rescue')) $('#sim-ov-rescue').value = String(rc);
    if ($('#sim-recent-spawns')) $('#sim-recent-spawns').value = '0';
    syncSimLabels();
  }

  function renderSimulatorBreakdown(sim) {
    const st = sim.schmitt_trigger || {};
    const axes = Array.isArray(sim.axis_breakdown) ? sim.axis_breakdown : [];
    const boosts = Array.isArray(sim.boosts) ? sim.boosts : [];
    const reasoning = Array.isArray(sim.decision_reasoning) ? sim.decision_reasoning : [];
    const margin = Number(st.margin_to_spawn ?? 0);
    const marginTxt = `${margin >= 0 ? '+' : ''}${margin.toFixed(3)} vs spawn gate`;

    const axisRows = axes.map((a) => {
      const pct = Math.round(Number(a.score || 0) * 100);
      const wtLabel = a.gate_role === 'dedupe_shield'
        ? 'GATE'
        : `×${Number(a.weight || 0).toFixed(2)} = +${Number(a.weighted_contribution || 0).toFixed(3)}`;
      return `
        <div class="sim-axis-row">
          <span class="sim-axis-code">${esc(a.code)}</span>
          <div class="sim-axis-info">
            <div class="sim-axis-title">${esc(a.label)}</div>
            <div class="axis-track"><div class="axis-fill" style="width:${pct}%"></div></div>
            <div class="sim-axis-explain">${esc(a.explanation)}</div>
          </div>
          <div class="sim-axis-nums">
            <strong>${Number(a.score || 0).toFixed(2)}</strong>
            <span>${esc(wtLabel)}</span>
          </div>
        </div>
      `;
    }).join('');

    const boostChips = boosts.map((b) => `
      <span class="sim-boost-chip ${b.active ? 'sim-boost-chip--on' : ''}">
        ${esc(b.label)}: ${b.active ? `+${Number(b.delta || 0).toFixed(2)}` : 'OFF'}
      </span>
    `).join('');

    const reasonItems = reasoning.map((r) => `<li>${esc(r)}</li>`).join('');

    return `
      <div class="sim-schmitt-card">
        <div class="sim-schmitt-head">
          <div>
            <div class="eyebrow">5-AXIS SCHMITT-TRIGGER TRACE · ${esc(st.hysteresis_zone || 'EVALUATED')}</div>
            <div class="kpi-sub">Dwell ${Number(st.dwell_ticks ?? 0)}/${Number(st.min_dwell_ticks ?? 2)} · ${esc(marginTxt)} · Hourly budget ${Number(st.recent_spawns_in_hour ?? 0)}/${Number(st.max_spawns_per_hour ?? 4)}</div>
          </div>
          <span class="sim-transition-pill">${esc(st.prev_state || 'HOLD_OBSERVE')} → ${esc(st.next_state || 'HOLD_OBSERVE')}</span>
        </div>

        <div class="sim-formula-bar">
          0.34·G + 0.30·D + 0.21·W + 0.15·F = <strong>${Number(st.base_weighted_score || 0).toFixed(3)}</strong>
          → Final Composite <strong>${Number(st.composite_score || 0).toFixed(3)}</strong>
          (Release ${Number(st.release_threshold || 0.38).toFixed(2)} · Incubate ${Number(st.incubate_threshold || 0.46).toFixed(2)} · Spawn ${Number(st.spawn_threshold || 0.70).toFixed(2)})
        </div>

        <div class="sim-axis-table">${axisRows}</div>

        <div class="sim-boost-row">${boostChips}</div>

        <div>
          <div class="eyebrow" style="margin-bottom:5px;">DECISION REASONING</div>
          <ol class="sim-reasoning-list">${reasonItems}</ol>
        </div>
      </div>
    `;
  }

  async function runSimulator() {
    const reqId = ++simReqSeq;
    if (simAbort) {
      try { simAbort.abort(); } catch {}
    }
    simAbort = typeof AbortController !== 'undefined' ? new AbortController() : null;

    const prompt = ($('#sim-prompt')?.value || '').trim();
    const runtime = $('#sim-runtime')?.value || 'agy';
    const prevDecision = $('#sim-prev-state')?.value || 'HOLD_OBSERVE';
    const handoffOn = Boolean($('#sim-handoff')?.checked);
    const isSubagent = Boolean($('#sim-subagent')?.checked);
    const isCompacted = Boolean($('#sim-compacted')?.checked);
    const useLiveBots = $('#sim-live-bots') ? Boolean($('#sim-live-bots').checked) : true;
    const fill = Number($('#sim-fill')?.value || 38) / 100;
    const turns = Number($('#sim-turns')?.value || 5);
    const muts = Number($('#sim-muts')?.value || 4);
    const errs = Number($('#sim-errs')?.value || 1);
    const dwell = Number($('#sim-dwell')?.value ?? 2);
    const recurrence = Number($('#sim-recurrence')?.value ?? 1);
    const recentSpawns = Number($('#sim-recent-spawns')?.value ?? 0);

    const modelByRuntime = {
      agy: 'gemini-4-neon-high',
      hermes: 'gemini-3.8-flash-high',
      muse: 'muse-spark-1.3',
    };
    const payload = {
      session_id: `${runtime}:interactive-lab`,
      runtime,
      model: modelByRuntime[runtime] || 'gemini-4-neon-high',
      title: prompt.slice(0, 72) || 'Interactive Simulation',
      prompt,
      context_fill_ratio: fill,
      turn_count: turns,
      mutation_count: muts,
      error_count: errs,
      dwell_ticks: dwell,
      recurrence_count: recurrence,
      compaction_count: isCompacted ? 1 : 0,
      prev_decision: prevDecision,
      is_subagent: isSubagent,
      parent_session_id: isSubagent ? 'agy:sim-parent-001' : '',
      recent_spawns_in_hour: recentSpawns,
      duration_min: Math.max(1, turns * 2.5),
      use_live_bots: useLiveBots,
    };
    if (handoffOn) {
      payload.cross_agent_runtimes = runtime === 'muse' ? ['agy', 'muse'] : [runtime, 'muse'];
    }
    if (state.simPolicyTouched) {
      payload.policy_overrides = {
        spawn_threshold: Number($('#sim-ov-spawn')?.value || 70) / 100,
        pre_compaction_fill: Number($('#sim-ov-rescue')?.value || 68) / 100,
      };
    }

    let res;
    if (state.offlineMode) {
      res = offlineSimulate(payload, state.overview?.policy || {});
    } else {
      res = await api('/api/simulate/session', { method: 'POST', body: payload, signal: simAbort?.signal });
      if (res?.aborted || reqId !== simReqSeq) return;
      if (res?.offline) {
        res = offlineSimulate(payload, state.overview?.policy || {});
      }
    }

    if (reqId !== simReqSeq) return;
    if (res && res.ok && res.verdict) {
      const badge = $('#sim-decision-badge');
      const decTok = safeToken(res.verdict.decision, 'HOLD_OBSERVE');
      if (badge) {
        badge.textContent = res.verdict.decision;
        badge.className = `decision-badge decision-badge--${decTok}`;
      }
      const host = $('#sim-result');
      if (host) {
        host.innerHTML = renderSimulatorBreakdown(res) + renderVerdictMarkup(res.verdict, { interactive: false });
      }
    } else if (res && !res.aborted) {
      const host = $('#sim-result');
      if (host) host.innerHTML = `<div class="empty-box">Simulation error: ${esc(res.message || res.error || 'Unknown error')}</div>`;
      toast(`Simulation failed: ${res.message || res.error || 'Unknown error'}`);
    }
  }

  function scheduleSimulator(delayMs = 120) {
    clearTimeout(simDebounceTimer);
    simDebounceTimer = setTimeout(() => {
      runSimulator();
    }, delayMs);
  }

  function applySimPreset(kind) {
    const presets = {
      qa: { prompt: 'How do I format an ISO timestamp in Python?', runtime: 'hermes', prev: 'HOLD_OBSERVE', handoff: false, subagent: false, compacted: false, fill: 3, turns: 1, muts: 0, errs: 0, dwell: 1, rec: 1 },
      sweep: { prompt: 'Check ports across ~/NullAITech/zoth-bot-os ~/NullAITech/war-of-zoth ~/NullAITech/city-desk ~/NullAITech/zoth-studio-v2 ~/NullAITech/agent-mock-twin', runtime: 'agy', prev: 'HOLD_OBSERVE', handoff: false, subagent: false, compacted: false, fill: 44, turns: 4, muts: 0, errs: 0, dwell: 2, rec: 1 },
      subagent: { prompt: 'Refactor auth routes in ~/NullAITech/hatchvb-api and run pytest', runtime: 'agy', prev: 'HOLD_OBSERVE', handoff: false, subagent: true, compacted: false, fill: 48, turns: 4, muts: 4, errs: 1, dwell: 2, rec: 1 },
      family: { prompt: 'Ship checkout & pantry updates across ~/NullAITech/hermes-laboratory/hatch, ~/NullAITech/hatchvb-api, and ~/NullAITech/hatch-admin for hatchvb.com', runtime: 'agy', prev: 'HOLD_OBSERVE', handoff: false, subagent: false, compacted: false, fill: 48, turns: 5, muts: 6, errs: 2, dwell: 2, rec: 1 },
      muse: { prompt: 'Compile Unity Meta Quest OpenXR haptics and combat AI in ~/NullAITech/emberfall-vr with zero compiler errors', runtime: 'muse', prev: 'HOLD_OBSERVE', handoff: false, subagent: false, compacted: false, fill: 60, turns: 5, muts: 5, errs: 2, dwell: 2, rec: 1 },
      handoff: { prompt: 'Harden systemd socket and Tailscale allowlist in ~/NullAITech/zoth-relay-mesh with pytest verification', runtime: 'muse', prev: 'HOLD_OBSERVE', handoff: true, subagent: false, compacted: false, fill: 34, turns: 3, muts: 2, errs: 1, dwell: 2, rec: 1 },
      sprint: { prompt: 'Build Unity combat AI steering and GLSL water shaders in ~/NullAITech/war-of-zoth with verified 60fps benchmarks', runtime: 'agy', prev: 'HOLD_OBSERVE', handoff: false, subagent: false, compacted: false, fill: 38, turns: 6, muts: 6, errs: 2, dwell: 2, rec: 1 },
      cliff: { prompt: 'Harden JWT firewall and YARA sandbox allowlists in ~/NullAITech/orbital-sentinel before context compaction', runtime: 'agy', prev: 'HOLD_OBSERVE', handoff: false, subagent: false, compacted: false, fill: 78, turns: 3, muts: 3, errs: 2, dwell: 1, rec: 1 },
      hysteresis: { prompt: 'Inspect README and config layout in ~/NullAITech/pulse-grid-monitor', runtime: 'hermes', prev: 'INCUBATING', handoff: false, subagent: false, compacted: false, fill: 10, turns: 2, muts: 0, errs: 0, dwell: 1, rec: 1 },
    };
    const p = presets[kind];
    if (!p) return;
    $('#sim-prompt').value = p.prompt;
    if ($('#sim-runtime')) $('#sim-runtime').value = p.runtime || 'agy';
    if ($('#sim-prev-state')) $('#sim-prev-state').value = p.prev || 'HOLD_OBSERVE';
    if ($('#sim-handoff')) $('#sim-handoff').checked = Boolean(p.handoff);
    if ($('#sim-subagent')) $('#sim-subagent').checked = Boolean(p.subagent);
    if ($('#sim-compacted')) $('#sim-compacted').checked = Boolean(p.compacted);
    $('#sim-fill').value = p.fill;
    $('#sim-turns').value = p.turns;
    $('#sim-muts').value = p.muts;
    $('#sim-errs').value = p.errs;
    if ($('#sim-dwell')) $('#sim-dwell').value = p.dwell ?? 2;
    if ($('#sim-recurrence')) $('#sim-recurrence').value = p.rec ?? 1;
    syncSimLabels();
    runSimulator();
  }

  function syncSimLabels() {
    const plur = (n, s, p) => `${n} ${Number(n) === 1 ? s : p}`;
    if ($('#sim-fill-val')) $('#sim-fill-val').textContent = `${$('#sim-fill').value}%`;
    if ($('#sim-turns-val')) $('#sim-turns-val').textContent = plur($('#sim-turns').value, 'turn', 'turns');
    if ($('#sim-muts-val')) $('#sim-muts-val').textContent = plur($('#sim-muts').value, 'write', 'writes');
    if ($('#sim-errs-val')) $('#sim-errs-val').textContent = plur($('#sim-errs').value, 'error', 'errors');
    if ($('#sim-dwell-val')) $('#sim-dwell-val').textContent = plur($('#sim-dwell').value, 'tick', 'ticks');
    if ($('#sim-recurrence-val')) $('#sim-recurrence-val').textContent = `${$('#sim-recurrence').value}× ${Number($('#sim-recurrence').value) === 1 ? 'session' : 'sessions'}`;
    if ($('#sim-ov-spawn-val')) $('#sim-ov-spawn-val').textContent = (Number($('#sim-ov-spawn').value) / 100).toFixed(2);
    if ($('#sim-ov-rescue-val')) $('#sim-ov-rescue-val').textContent = `${$('#sim-ov-rescue').value}%`;
    if ($('#sim-recent-spawns-val')) $('#sim-recent-spawns-val').textContent = `${$('#sim-recent-spawns').value} / hr`;
  }

  function switchTab(target, { updateUrl = true } = {}) {
    if (!['radar', 'lab', 'fleet', 'policy'].includes(target)) return;
    state.activeTab = target;
    $$('.nav-tab').forEach((t) => {
      const on = t.dataset.tab === target;
      t.classList.toggle('is-active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      t.setAttribute('tabindex', on ? '0' : '-1');
    });
    $$('.view-panel').forEach((p) => {
      const on = p.id === `view-${target}`;
      p.classList.toggle('is-active', on);
      p.hidden = !on;
    });
    if (updateUrl) {
      try {
        const url = new URL(window.location.href);
        url.searchParams.set('tab', target);
        window.history.replaceState({}, '', url.toString());
      } catch {}
    }
  }

  function setFilter(nextFilter) {
    state.filter = nextFilter;
    $$('.filter-pill').forEach((b) => {
      const on = b.dataset.filter === state.filter;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    state.editingBlueprint = false;
    renderSessionList();
    renderInspector({ force: true });
  }

  function getActiveBlueprintForSession(sid) {
    const found = (state.overview?.sessions || []).find((s) => s.session_id === sid);
    if (!found?.blueprint) return null;
    if (state.editingBlueprint && state.selectedSessionId === sid) {
      return {
        ...found.blueprint,
        name: ($('#bp-edit-name')?.value || found.blueprint.name).trim(),
        default_engine: $('#bp-edit-engine')?.value || found.blueprint.default_engine,
        system_prompt: ($('#bp-edit-prompt')?.value || found.blueprint.system_prompt).trim(),
      };
    }
    return found.blueprint;
  }

  function bindEvents() {
    const tabs = $$('.nav-tab');
    tabs.forEach((tab, idx) => {
      tab.addEventListener('click', () => switchTab(tab.dataset.tab));
      tab.addEventListener('keydown', (e) => {
        let nextIdx = -1;
        if (e.key === 'ArrowRight') nextIdx = (idx + 1) % tabs.length;
        else if (e.key === 'ArrowLeft') nextIdx = (idx - 1 + tabs.length) % tabs.length;
        else if (e.key === 'Home') nextIdx = 0;
        else if (e.key === 'End') nextIdx = tabs.length - 1;
        if (nextIdx >= 0) {
          e.preventDefault();
          tabs[nextIdx].focus();
          switchTab(tabs[nextIdx].dataset.tab);
        }
      });
    });

    $$('.filter-pill').forEach((btn) => {
      btn.addEventListener('click', () => setFilter(btn.dataset.filter));
    });

    $('#btn-toggle-horizons')?.addEventListener('click', () => {
      state.horizonsExpanded = !state.horizonsExpanded;
      renderCompactionTimeline();
    });

    $$('.mode-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const mode = btn.dataset.mode;
        if (state.offlineMode) {
          if (state.overview?.policy) state.overview.policy.mode = mode;
          renderKpis();
          toast(`Preview mode: ${mode.toUpperCase()} (connect :8192 to persist)`);
          return;
        }
        btn.disabled = true;
        try {
          const res = await api('/api/policy', { method: 'POST', body: { mode } });
          if (res.ok) {
            toast(`Governor mode: ${mode.toUpperCase()}`);
            await refreshAll(true);
          } else {
            toast(`Mode update failed: ${res.message || res.error}`);
          }
        } finally {
          btn.disabled = false;
        }
      });
    });

    $('#btn-scan-now')?.addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        toast('Scanning live AGY, Hermes & Meta Muse Code windows…');
        await refreshAll(true);
      } finally {
        btn.disabled = false;
      }
    });

    $('#handoff-strip')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-select-handoff-session]');
      if (!btn) return;
      state.selectedSessionId = btn.dataset.selectHandoffSession;
      setFilter('all');
    });

    $('#compaction-timeline-card')?.addEventListener('click', (e) => {
      const sessBtn = e.target.closest('[data-timeline-session]');
      if (sessBtn) {
        state.selectedSessionId = sessBtn.dataset.timelineSession;
        setFilter('all');
        $('#inspector-card')?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'nearest' });
        return;
      }
      const rtBtn = e.target.closest('[data-timeline-runtime]');
      if (rtBtn) {
        setFilter(rtBtn.dataset.timelineRuntime);
      }
    });

    $('#btn-theme-toggle')?.addEventListener('click', () => {
      applyTheme(state.theme === 'dark' ? 'light' : 'dark');
    });

    $('#session-list')?.addEventListener('click', (e) => {
      const card = e.target.closest('[data-session-id]');
      if (!card) return;
      state.selectedSessionId = card.dataset.sessionId;
      state.editingBlueprint = false;
      renderSessionList();
      renderInspector({ force: true });
    });

    $('#inspector-card')?.addEventListener('click', async (e) => {
      if (e.target.closest('[data-toggle-bp-edit]')) {
        state.editingBlueprint = !state.editingBlueprint;
        renderInspector({ force: true });
        return;
      }

      const copyBtn = e.target.closest('[data-copy-prompt]');
      if (copyBtn) {
        const bp = getActiveBlueprintForSession(copyBtn.dataset.copyPrompt);
        if (bp?.system_prompt) {
          const ok = await copyTextSafe(bp.system_prompt);
          toast(ok ? 'Copied system prompt to clipboard' : 'Clipboard unavailable — select prompt text manually');
        }
        return;
      }

      const expMd = e.target.closest('[data-export-md]');
      if (expMd) {
        const bp = getActiveBlueprintForSession(expMd.dataset.exportMd);
        if (bp) {
          triggerDownload(`${expMd.dataset.exportSlug || 'bot'}-blueprint.md`, renderBlueprintMarkdownClient(bp), 'text/markdown;charset=utf-8');
          toast('Exported Markdown blueprint');
        }
        return;
      }

      const expJson = e.target.closest('[data-export-json]');
      if (expJson) {
        const bp = getActiveBlueprintForSession(expJson.dataset.exportJson);
        if (bp) {
          triggerDownload(`${expJson.dataset.exportSlug || 'bot'}-blueprint.json`, JSON.stringify({ session_id: expJson.dataset.exportJson, blueprint: bp }, null, 2), 'application/json;charset=utf-8');
          toast('Exported JSON blueprint');
        }
        return;
      }

      const forgeBtn = e.target.closest('[data-forge-session]');
      if (forgeBtn) {
        if (state.offlineMode) {
          toast('Connect local daemon (127.0.0.1:8192) to forge & sync bots to Zoth Bot OS');
          return;
        }
        forgeBtn.disabled = true;
        try {
          const sid = forgeBtn.dataset.forgeSession;
          const body = {
            session_id: sid,
            action: forgeBtn.dataset.forgeAction || 'FORGE_BOT',
            calibrate_underbot: forgeBtn.dataset.calibrateUnderbot === '1',
          };
          const editedBp = state.editingBlueprint ? getActiveBlueprintForSession(sid) : null;
          if (editedBp) body.blueprint = editedBp;
          const res = await api('/api/forge', { method: 'POST', body });
          if (res.ok) {
            state.editingBlueprint = false;
            toast(`${res.action}: ${res.bot?.name}${res.synced_to_bot_os ? ' (synced to Zoth Bot OS :8190)' : ''}`);
            await refreshAll(true);
          } else {
            toast(`Action failed: ${res.message || res.error}`);
          }
        } finally {
          forgeBtn.disabled = false;
        }
        return;
      }

      const fbBtn = e.target.closest('[data-feedback-kind]');
      if (fbBtn) {
        if (state.offlineMode) {
          toast('Connect local daemon (127.0.0.1:8192) to persist calibration feedback');
          return;
        }
        fbBtn.disabled = true;
        try {
          const res = await api('/api/feedback', {
            method: 'POST',
            body: {
              feedback_type: fbBtn.dataset.feedbackKind,
              entity: fbBtn.dataset.feedbackEntity,
              session_id: fbBtn.dataset.feedbackSession,
            },
          });
          if (res.ok) {
            toast(`Calibrated gate ${res.old_threshold} → ${res.new_threshold} & snoozed entity`);
            await refreshAll(true);
            await refreshCalibration();
          } else {
            toast(`Calibration failed: ${res.message || res.error}`);
          }
        } finally {
          fbBtn.disabled = false;
        }
      }
    });

    $('#fleet-hygiene-body')?.addEventListener('click', async (e) => {
      const mBtn = e.target.closest('[data-merge-keep]');
      if (!mBtn) return;
      mBtn.disabled = true;
      try {
        const res = await api('/api/fleet/merge', {
          method: 'POST',
          body: { keep_id: mBtn.dataset.mergeKeep, absorb_id: mBtn.dataset.mergeAbsorb },
        });
        if (res.ok) {
          toast(`Consolidated duplicate '${res.removed_id}' into '${res.merged_bot?.name}'`);
          await refreshAll(true);
        } else {
          toast(`Merge failed: ${res.message || res.error}`);
        }
      } finally {
        mBtn.disabled = false;
      }
    });

    $('#btn-run-proofs')?.addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const ok = await refreshCalibration();
        if (ok && state.calibration) {
          toast(`Proof suite: ${state.calibration.passed}/${state.calibration.total} passed`);
        } else {
          toast('Proof suite failed: daemon returned an error');
        }
      } finally {
        btn.disabled = false;
      }
    });

    ['#sim-fill', '#sim-turns', '#sim-muts', '#sim-errs', '#sim-dwell', '#sim-recurrence'].forEach((id) => {
      $(id)?.addEventListener('input', () => {
        syncSimLabels();
        scheduleSimulator(120);
      });
    });
    ['#sim-ov-spawn', '#sim-ov-rescue', '#sim-recent-spawns'].forEach((id) => {
      $(id)?.addEventListener('input', () => {
        state.simPolicyTouched = true;
        syncSimLabels();
        scheduleSimulator(120);
      });
    });
    $('#sim-prompt')?.addEventListener('input', () => scheduleSimulator(220));
    $('#btn-sim-reset-overrides')?.addEventListener('click', () => {
      state.simPolicyTouched = false;
      syncSimPolicyOverridesFromLive(state.overview?.policy || { spawn_threshold: 0.70, pre_compaction_fill: 0.68 });
      runSimulator();
      toast('What-If overrides synced to live policy');
    });
    ['#sim-runtime', '#sim-prev-state', '#sim-handoff', '#sim-subagent', '#sim-compacted', '#sim-live-bots'].forEach((id) => {
      $(id)?.addEventListener('change', () => runSimulator());
    });
    $('#sim-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      runSimulator();
    });
    $$('[data-sim-preset]').forEach((btn) => {
      btn.addEventListener('click', () => applySimPreset(btn.dataset.simPreset));
    });

    const polForm = $('#policy-form');
    const markPolicyDirty = () => {
      state.policyDirty = true;
      const dp = $('#policy-dirty-pill');
      if (dp) dp.classList.remove('is-hidden');
    };
    const polMap = [
      ['#pol-spawn', '#pol-spawn-val', (v) => (v / 100).toFixed(2)],
      ['#pol-inc', '#pol-inc-val', (v) => (v / 100).toFixed(2)],
      ['#pol-rescue', '#pol-rescue-val', (v) => `${v}%`],
      ['#pol-share', '#pol-share-val', (v) => `${v}%`],
    ];
    polMap.forEach(([id, valId, fmt]) => {
      $(id)?.addEventListener('input', (e) => {
        markPolicyDirty();
        const v = Number(e.target.value);
        if ($(valId)) $(valId).textContent = fmt(v);
        // Live Schmitt-Trigger clamp: incubate_threshold <= spawn_threshold - 0.08
        if (id === '#pol-spawn' && $('#pol-inc')) {
          const maxInc = Math.max(30, v - 8);
          if (Number($('#pol-inc').value) > maxInc) {
            $('#pol-inc').value = String(maxInc);
            if ($('#pol-inc-val')) $('#pol-inc-val').textContent = (maxInc / 100).toFixed(2);
          }
        } else if (id === '#pol-inc' && $('#pol-spawn')) {
          const minSpawn = Math.min(88, v + 8);
          if (Number($('#pol-spawn').value) < minSpawn) {
            $('#pol-spawn').value = String(minSpawn);
            if ($('#pol-spawn-val')) $('#pol-spawn-val').textContent = (minSpawn / 100).toFixed(2);
          }
        }
      });
    });
    polForm?.addEventListener('change', markPolicyDirty);

    polForm?.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (state.offlineMode) {
        toast('Connect local daemon (127.0.0.1:8192) to persist policy changes');
        return;
      }
      const submitBtn = polForm.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const body = {
          spawn_threshold: Number($('#pol-spawn').value) / 100,
          incubate_threshold: Number($('#pol-inc').value) / 100,
          pre_compaction_fill: Number($('#pol-rescue').value) / 100,
          min_dominant_share: Number($('#pol-share').value) / 100,
          min_dwell_ticks: Number($('#pol-dwell').value),
          max_spawns_per_hour: Number($('#pol-budget').value),
          cooldown_sec: Number($('#pol-cooldown').value),
          suppress_subagent_spawns: Boolean($('#pol-subagents').checked),
          sync_to_bot_os: Boolean($('#pol-sync').checked),
        };
        const res = await api('/api/policy', { method: 'POST', body });
        if (res.ok) {
          state.policyDirty = false;
          toast('Policy saved & live sessions re-evaluated');
          await refreshAll(true);
          renderPolicyAndLedger({ force: true });
          await refreshCalibration();
        } else {
          toast(`Policy update failed: ${res.message || res.error}`);
        }
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });

    $('#btn-reset-calibration')?.addEventListener('click', async (e) => {
      if (state.offlineMode) {
        toast('Preview mode already uses equilibrium defaults');
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api('/api/feedback', { method: 'POST', body: { feedback_type: 'reset_calibration' } });
        if (res.ok) {
          state.policyDirty = false;
          toast('Governor thresholds & snoozes reset to equilibrium defaults');
          await refreshAll(true);
          renderPolicyAndLedger({ force: true });
          await refreshCalibration();
        } else {
          toast(`Reset failed: ${res.message || res.error}`);
        }
      } finally {
        btn.disabled = false;
      }
    });

    $('#snooze-block')?.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-unsnooze]');
      if (!btn) return;
      btn.disabled = true;
      try {
        const res = await api('/api/feedback', { method: 'POST', body: { feedback_type: 'unsnooze', entity: btn.dataset.unsnooze } });
        if (res.ok) {
          toast(`Unsnoozed ${btn.dataset.unsnooze}`);
          await refreshAll(true);
        } else {
          toast(`Unsnooze failed: ${res.message || res.error}`);
        }
      } finally {
        btn.disabled = false;
      }
    });

    $('#btn-copy-sol')?.addEventListener('click', async () => {
      const ok = await copyTextSafe(SOL_TIP);
      toast(ok ? `Copied Solana tip address: ${SOL_TIP.slice(0, 10)}…` : SOL_TIP);
    });

    document.addEventListener('keydown', (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || e.target?.isContentEditable) return;
      if (e.key === '1') switchTab('radar');
      else if (e.key === '2') switchTab('lab');
      else if (e.key === '3') switchTab('fleet');
      else if (e.key === '4') switchTab('policy');
      else if (e.key === 't') applyTheme(state.theme === 'dark' ? 'light' : 'dark');
      else if (e.key === 'r') refreshAll(true);
      else if ((e.key === 'j' || e.key === 'k') && state.activeTab === 'radar') {
        const list = filteredSessions();
        if (!list.length) return;
        const idx = list.findIndex((s) => s.session_id === state.selectedSessionId);
        const nextIdx = e.key === 'j' ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
        state.selectedSessionId = list[nextIdx].session_id;
        state.editingBlueprint = false;
        renderSessionList();
        renderInspector({ force: true });
        $(`.session-card[data-session-id="${CSS.escape(state.selectedSessionId)}"]`)?.scrollIntoView({
          behavior: prefersReducedMotion() ? 'auto' : 'smooth',
          block: 'nearest',
        });
      }
    });
  }

  function connectSse() {
    if (state.offlineMode || typeof EventSource === 'undefined') return;
    if (state.sse) {
      try { state.sse.close(); } catch {}
      state.sse = null;
    }
    try {
      const es = new EventSource('/api/events');
      state.sse = es;
      es.addEventListener('ready', () => {
        sseRetryCount = 0;
      });
      es.addEventListener('scan', () => {
        clearTimeout(sseDebounceTimer);
        sseDebounceTimer = setTimeout(() => {
          refreshAll(false);
        }, 450);
      });
      es.onerror = () => {
        try { es.close(); } catch {}
        state.sse = null;
        if (state.offlineMode) return;
        sseRetryCount += 1;
        if (sseRetryCount <= 5) {
          const delay = Math.min(30000, 1500 * Math.pow(2, sseRetryCount - 1));
          setTimeout(connectSse, delay);
        }
      };
    } catch {}
  }

  window.addEventListener('pagehide', () => {
    if (state.sse) {
      try { state.sse.close(); } catch {}
      state.sse = null;
    }
  });

  async function init() {
    try {
      const qs = new URLSearchParams(window.location.search);
      const qTheme = qs.get('theme');
      if (qTheme === 'light' || qTheme === 'dark') {
        state.theme = qTheme;
      }
      if (qs.get('embed') === '1') {
        document.documentElement.setAttribute('data-embed', '1');
      }
      const qsTab = qs.get('tab');
      if (['radar', 'lab', 'fleet', 'policy'].includes(qsTab)) {
        switchTab(qsTab, { updateUrl: false });
      }
    } catch {}

    applyTheme(state.theme);
    bindEvents();
    syncSimLabels();

    await Promise.all([refreshAll(false), refreshCalibration()]);
    await runSimulator();
    connectSse();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
