(() => {
  'use strict';

  const SOL_TIP = 'GG2eQbVh8ut1BK6j1A2tz7pSySdLpD38BgyEhGcxdXoK';
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = {
    overview: null,
    calibration: null,
    selectedSessionId: null,
    filter: 'all',
    theme: localStorage.getItem('zoth_autobot_theme') || 'dark',
    sse: null,
  };

  function esc(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function toast(msg) {
    const host = $('#toast-region');
    if (!host) return;
    const el = document.createElement('div');
    el.className = 'toast';
    el.textContent = msg;
    host.appendChild(el);
    setTimeout(() => el.remove(), 3400);
  }

  async function api(path, opts = {}) {
    const fetchOpts = { method: opts.method || 'GET', headers: { Accept: 'application/json' } };
    if (opts.body !== undefined) {
      fetchOpts.headers['Content-Type'] = 'application/json';
      fetchOpts.body = JSON.stringify(opts.body);
    }
    const resp = await fetch(path, fetchOpts);
    const data = await resp.json().catch(() => ({ ok: false, error: `HTTP ${resp.status}` }));
    if (!resp.ok && !data.error) data.error = `HTTP ${resp.status}`;
    return data;
  }

  function applyTheme(theme) {
    state.theme = theme === 'light' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', state.theme);
    try { localStorage.setItem('zoth_autobot_theme', state.theme); } catch {}
    const btn = $('#btn-theme-toggle');
    if (btn) btn.textContent = state.theme === 'light' ? 'Obsidian Dark' : 'Ivory Light';
  }

  function fmtTokens(n) {
    const num = Number(n || 0);
    if (num >= 1000) return `${(num / 1000).toFixed(1)}k`;
    return String(num);
  }

  function renderTokenCurveSvg(series, ceiling) {
    const pts = Array.isArray(series) && series.length ? series : [{ tokens: 0 }, { tokens: 0 }];
    const vals = pts.length === 1 ? [pts[0].tokens, pts[0].tokens] : pts.map((p) => Number(p.tokens || 0));
    const maxV = Math.max(Number(ceiling || 200000), ...vals, 10000);
    const w = 320;
    const h = 72;
    const padX = 6;
    const padY = 8;
    const rescueY = h - padY - (0.68 * (h - padY * 2));

    const coords = vals.map((v, i) => {
      const x = padX + (i / Math.max(1, vals.length - 1)) * (w - padX * 2);
      const y = h - padY - (Math.min(1, v / maxV) * (h - padY * 2));
      return [Number(x.toFixed(1)), Number(y.toFixed(1))];
    });
    const line = coords.map(([x, y], i) => `${i === 0 ? 'M' : 'L'}${x},${y}`).join(' ');
    const area = `${line} L${coords[coords.length - 1][0]},${h - 4} L${coords[0][0]},${h - 4} Z`;
    const [lx, ly] = coords[coords.length - 1];
    const stroke = (vals[vals.length - 1] / maxV) >= 0.68 ? '#f59e0b' : '#d4af37';

    return `
      <svg class="token-curve-svg" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Context window token fill trajectory">
        <defs>
          <linearGradient id="ctxGrad" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${stroke}" stop-opacity="0.34"/>
            <stop offset="100%" stop-color="${stroke}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <line x1="4" y1="${rescueY.toFixed(1)}" x2="${w - 4}" y2="${rescueY.toFixed(1)}" stroke="#ef4444" stroke-opacity="0.55" stroke-dasharray="4 4" stroke-width="1.2"/>
        <path d="${area}" fill="url(#ctxGrad)"/>
        <path d="${line}" fill="none" stroke="${stroke}" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>
        <circle cx="${lx}" cy="${ly}" r="3.5" fill="${stroke}"/>
      </svg>
    `;
  }

  function renderKpis() {
    const ov = state.overview;
    if (!ov) return;
    const s = ov.summary || {};
    $('#kpi-sessions').textContent = `${s.total_sessions ?? 0}`;
    $('#kpi-sessions-sub').textContent = `${s.active_sessions ?? 0} active now · ${s.pre_compaction_rescues ?? 0} rescue cliff`;

    const actionable = (s.forge_ready || 0) + (s.evolve_ready || 0) + (s.incubating || 0);
    $('#kpi-actionable').textContent = String(actionable);
    $('#kpi-actionable-sub').textContent = `${s.forge_ready || 0} Forge · ${s.evolve_ready || 0} Evolve · ${s.incubating || 0} Incubating`;

    const blocked = (s.hold_observe || 0) + (s.route_existing || 0);
    $('#kpi-blocked').textContent = String(blocked);
    $('#kpi-blocked-sub').textContent = `${s.hold_observe || 0} Held · ${s.route_existing || 0} Routed · ${s.unified_bots || 0} Fleet Bots`;

    $('#kpi-gate').textContent = Number(ov.policy?.spawn_threshold || 0.70).toFixed(2);
    if (state.calibration) {
      $('#kpi-gate-sub').textContent = `Proofs: ${state.calibration.passed}/${state.calibration.total} (${state.calibration.accuracy_pct}%)`;
    }

    const wp = $('#watcher-pill-text');
    if (wp) wp.textContent = `LIVE · ${s.total_sessions || 0} WINDOWS · SCAN #${ov.scan_count || 1}`;

    $$('.mode-btn').forEach((b) => b.classList.toggle('is-active', b.dataset.mode === ov.policy?.mode));
  }

  function filteredSessions() {
    const list = state.overview?.sessions || [];
    if (state.filter === 'actionable') {
      return list.filter((s) => ['FORGE_BOT', 'EVOLVE_BOT', 'INCUBATING'].includes(s.decision));
    }
    if (state.filter === 'rescue') {
      return list.filter((s) => s.pre_compaction_rescue || s.timing_phase === 'PRE_COMPACTION_RESCUE');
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
    }

    host.innerHTML = list.map((v) => {
      const cw = v.context_window || {};
      const fillPct = Math.min(100, Number(cw.fill_pct || 0));
      const fillCls = v.timing_phase === 'PRE_COMPACTION_RESCUE' ? 'ctx-bar-fill--rescue' : (fillPct < 15 ? 'ctx-bar-fill--low' : '');
      const rescuePct = Math.round((state.overview?.policy?.pre_compaction_fill || 0.68) * 100);
      const ent = v.focus?.dominant_entity || 'general / no anchor';
      const sharePct = Math.round((v.focus?.dominant_share || 0) * 100);
      const arch = v.blueprint?.archetype_label || 'Observer';
      const sel = v.session_id === state.selectedSessionId ? 'is-selected' : '';
      return `
        <button type="button" class="session-card ${sel}" data-session-id="${esc(v.session_id)}">
          <div class="session-top">
            <div class="session-tags">
              <span class="runtime-tag ${v.is_active ? 'runtime-tag--active' : ''}">${esc(v.runtime)}${v.is_active ? ' · LIVE' : ''}</span>
              <span class="runtime-tag">${esc(arch)}</span>
            </div>
            <span class="decision-badge decision-badge--${esc(v.decision)}">${esc(v.decision)}</span>
          </div>
          <div class="session-title">${esc(v.title)}</div>
          <div class="ctx-bar-track" title="Context occupancy vs compaction ceiling">
            <div class="ctx-bar-fill ${fillCls}" style="width:${fillPct}%"></div>
            <div class="ctx-rescue-mark" style="left:${rescuePct}%"></div>
          </div>
          <div class="session-meta-row">
            <span>CTX ${fillPct.toFixed(0)}% (${fmtTokens(cw.current_tokens)}/${fmtTokens(cw.compaction_ceiling)})</span>
            <span>FOCUS ${esc(ent)} (${sharePct}%)</span>
            <span>SCORE ${Number(v.composite_score || 0).toFixed(2)}</span>
          </div>
        </button>
      `;
    }).join('');
  }

  function renderVerdictMarkup(v, { interactive = true } = {}) {
    if (!v) return '<div class="empty-box">No verdict selected.</div>';
    const cw = v.context_window || {};
    const ax = v.axes || {};
    const bp = v.blueprint;
    const incLeft = Math.round((v.incubate_threshold || 0.46) * 100);
    const forgeLeft = Math.round((v.spawn_threshold || 0.70) * 100);
    const needleLeft = Math.min(99, Math.max(1, Math.round((v.composite_score || 0) * 100)));

    const axesRows = [
      ['Entity Gravity & Focus', ax.entity_gravity],
      ['Commitment & Mutation Depth', ax.commitment_depth],
      ['Context Pressure & Timing', ax.context_pressure],
      ['Specialization & Friction ROI', ax.specialization_gain],
      ['Anti-Bloat Novelty', ax.novelty],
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

    const bpHtml = bp ? `
      <div class="blueprint-box">
        <div class="section-head" style="margin-bottom:8px;">
          <div>
            <div class="eyebrow">SYNTHESIZED BOT IDENTITY · ${esc(bp.archetype_label)} (${Math.round((bp.archetype_confidence || 0.7) * 100)}%)</div>
            <div class="section-title" style="font-size:16px;">${esc(bp.name)} <code style="font-size:12px;color:var(--accent);">${esc(bp.memory_tag)}</code></div>
          </div>
          <span class="runtime-tag">${esc(bp.default_engine)} · ${esc(bp.default_model)}</span>
        </div>
        <div class="kpi-sub">${esc(bp.tagline)}${bp.project_path ? ` · ${esc(bp.project_path)}` : ''}</div>
        <pre class="blueprint-prompt">${esc(bp.system_prompt)}</pre>
        ${bp.key_files?.length ? `<div class="eyebrow">HARVESTED KEY FILES</div><div class="chip-row">${bp.key_files.map((f) => `<span class="mini-chip">${esc(f)}</span>`).join('')}</div>` : ''}
        ${bp.verified_commands?.length ? `<div class="eyebrow" style="margin-top:10px;">VERIFIED COMMAND GATES</div><div class="chip-row">${bp.verified_commands.map((c) => `<span class="mini-chip">${esc(c)}</span>`).join('')}</div>` : ''}
        ${bp.pinned_memories?.length ? `<div class="eyebrow" style="margin-top:10px;">DISTILLED PINNED MEMORIES (${bp.pinned_memories.length})</div><ul class="reason-list">${bp.pinned_memories.map((m) => `<li>${esc(m)}</li>`).join('')}</ul>` : ''}
        ${interactive ? `
          <div class="inspector-actions">
            <button type="button" class="btn-primary" data-forge-session="${esc(v.session_id)}" data-forge-action="${v.decision === 'EVOLVE_BOT' ? 'EVOLVE_BOT' : 'FORGE_BOT'}">${esc(primaryActionLabel)}</button>
            <button type="button" class="btn-danger" data-feedback-kind="dismiss_overbot" data-feedback-entity="${esc(v.focus?.dominant_entity || '')}" data-feedback-session="${esc(v.session_id)}">Dismiss (Over-Bot)</button>
            ${['HOLD_OBSERVE', 'INCUBATING'].includes(v.decision) ? `<button type="button" class="btn-ghost" data-forge-session="${esc(v.session_id)}" data-forge-action="FORGE_BOT" data-calibrate-underbot="1">Force Forge (Under-Bot)</button>` : ''}
          </div>
        ` : ''}
      </div>
    ` : '<div class="empty-box" style="margin-top:12px;">No anchored repo, domain, or named project — intentionally withholding bot synthesis to prevent bloat.</div>';

    return `
      <div class="inspector-head">
        <div>
          <div class="eyebrow">${esc(v.runtime).toUpperCase()} · ${esc(v.model)} · ${esc(v.timing_phase)}</div>
          <h2 class="section-title">${esc(v.title)}</h2>
          <div class="kpi-sub" style="margin-top:3px;">${esc(v.session_id)} · ${v.telemetry?.turn_count || 0} turns · ${v.telemetry?.step_count || 0} steps · ${v.telemetry?.mutation_count || 0} writes · ${v.telemetry?.error_count || 0} errors · Recurrence ×${v.recurrence_count || 1}</div>
        </div>
        <span class="decision-badge decision-badge--${esc(v.decision)}">${esc(v.decision)}</span>
      </div>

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
          <div class="axis-list">${axesRows}</div>
        </div>

        <div class="subpanel">
          <div class="eyebrow">CONTEXT WINDOW &amp; COMPACTION HORIZON</div>
          ${renderTokenCurveSvg(cw.token_series, cw.compaction_ceiling)}
          <div class="session-meta-row">
            <span>${fmtTokens(cw.current_tokens)} / ${fmtTokens(cw.compaction_ceiling)} (${cw.fill_pct ?? 0}%)</span>
            <span>${fmtTokens(cw.velocity_per_min)} tok/min</span>
          </div>
          <div class="kpi-sub" style="margin-top:6px;">
            Raw window: ${fmtTokens(cw.raw_limit)} (${cw.raw_fill_pct ?? 0}%) ·
            Est. compaction: ${cw.est_minutes_to_compaction != null ? `${cw.est_minutes_to_compaction} min` : 'stable'}
            ${v.focus?.distinct_entities ? ` · Entropy ${Number(v.focus.normalized_entropy || 0).toFixed(2)} (${v.focus.distinct_entities} targets)` : ''}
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

  function renderInspector() {
    const card = $('#inspector-card');
    if (!card) return;
    const list = state.overview?.sessions || [];
    const found = list.find((s) => s.session_id === state.selectedSessionId) || filteredSessions()[0] || null;
    card.innerHTML = renderVerdictMarkup(found, { interactive: true });
  }

  function renderCalibration() {
    const host = $('#proof-list');
    const cal = state.calibration;
    if (!host || !cal) return;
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
    const pill = $('#bot-os-bridge-pill');
    if (pill) {
      const online = ov.summary?.bot_os_online;
      pill.textContent = online ? `ZOTH BOT OS :8190 LINKED (${ov.bots?.length || 0} BOTS)` : `LOCAL MODE (${ov.bots?.length || 0} BOTS)`;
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

  function renderPolicyAndLedger() {
    const ov = state.overview;
    if (!ov) return;
    const pol = ov.policy || {};
    const setRange = (id, valId, val, fmt) => {
      const el = $(id);
      if (el) el.value = String(val);
      const lbl = $(valId);
      if (lbl) lbl.textContent = fmt(val);
    };
    setRange('#pol-spawn', '#pol-spawn-val', Math.round((pol.spawn_threshold || 0.70) * 100), (v) => (v / 100).toFixed(2));
    setRange('#pol-inc', '#pol-inc-val', Math.round((pol.incubate_threshold || 0.46) * 100), (v) => (v / 100).toFixed(2));
    setRange('#pol-rescue', '#pol-rescue-val', Math.round((pol.pre_compaction_fill || 0.68) * 100), (v) => `${v}%`);
    setRange('#pol-share', '#pol-share-val', Math.round((pol.min_dominant_share || 0.45) * 100), (v) => `${v}%`);
    if ($('#pol-dwell')) $('#pol-dwell').value = pol.min_dwell_ticks ?? 2;
    if ($('#pol-budget')) $('#pol-budget').value = pol.max_spawns_per_hour ?? 4;
    if ($('#pol-cooldown')) $('#pol-cooldown').value = pol.cooldown_sec ?? 180;
    if ($('#pol-sync')) $('#pol-sync').checked = Boolean(pol.sync_to_bot_os);

    const cal = ov.calibration || {};
    if ($('#calibration-counters')) {
      $('#calibration-counters').textContent = `${cal.accepted || 0} accepted · ${cal.evolved || 0} evolved · ${cal.dismissed_overbot || 0} over-bot · ${cal.forced_underbot || 0} under-bot`;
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
                <span style="color:var(--text-muted);">${esc((ev.created_at || '').slice(11, 19))}Z</span>
              </div>
              <div>${esc(ev.bot_name || ev.entity || ev.session_id || 'Policy updated')}${ev.new_threshold != null ? ` · threshold ${ev.old_threshold} → ${ev.new_threshold}` : ''}${ev.synced_to_bot_os ? ' · synced :8190' : ''}</div>
            </div>
          `).join('')
        : '<div class="empty-box">No ledger events recorded yet. Forge, evolve, or dismiss a candidate to populate the calibration log.</div>';
    }
  }

  async function refreshAll(force = false) {
    const ov = await api(`/api/overview${force ? '?refresh=1' : ''}`);
    if (ov && ov.ok) {
      state.overview = ov;
      renderKpis();
      renderSessionList();
      renderInspector();
      renderFleetAndArchetypes();
      renderPolicyAndLedger();
    }
  }

  async function refreshCalibration() {
    const cal = await api('/api/calibration');
    if (cal && cal.ok) {
      state.calibration = cal;
      renderKpis();
      renderCalibration();
    }
  }

  async function runSimulator() {
    const prompt = ($('#sim-prompt')?.value || '').trim();
    const fill = Number($('#sim-fill')?.value || 38) / 100;
    const turns = Number($('#sim-turns')?.value || 5);
    const muts = Number($('#sim-muts')?.value || 4);
    const errs = Number($('#sim-errs')?.value || 1);

    const payload = {
      session_id: 'sim:interactive-lab',
      title: prompt.slice(0, 72) || 'Interactive Simulation',
      prompt,
      context_fill_ratio: fill,
      turn_count: turns,
      mutation_count: muts,
      error_count: errs,
      duration_min: Math.max(1, turns * 2.5),
      use_live_bots: true,
    };

    const res = await api('/api/evaluate', { method: 'POST', body: payload });
    if (res && res.ok && res.verdict) {
      const badge = $('#sim-decision-badge');
      if (badge) {
        badge.textContent = res.verdict.decision;
        badge.className = `decision-badge decision-badge--${res.verdict.decision}`;
      }
      const host = $('#sim-result');
      if (host) host.innerHTML = renderVerdictMarkup(res.verdict, { interactive: false });
    }
  }

  function applySimPreset(kind) {
    const presets = {
      qa: { prompt: 'How do I format an ISO timestamp in Python?', fill: 3, turns: 1, muts: 0, errs: 0 },
      sweep: { prompt: 'Check ports across ~/NullAITech/zoth-bot-os ~/NullAITech/war-of-zoth ~/NullAITech/city-desk ~/NullAITech/zoth-studio-v2 ~/NullAITech/agent-mock-twin', fill: 44, turns: 4, muts: 0, errs: 0 },
      sprint: { prompt: 'Build Unity combat AI steering and GLSL water shaders in ~/NullAITech/war-of-zoth with verified 60fps benchmarks', fill: 38, turns: 6, muts: 6, errs: 2 },
      cliff: { prompt: 'Harden JWT firewall and YARA sandbox allowlists in ~/NullAITech/orbital-sentinel before context compaction', fill: 78, turns: 3, muts: 3, errs: 2 },
    };
    const p = presets[kind];
    if (!p) return;
    $('#sim-prompt').value = p.prompt;
    $('#sim-fill').value = p.fill;
    $('#sim-turns').value = p.turns;
    $('#sim-muts').value = p.muts;
    $('#sim-errs').value = p.errs;
    syncSimLabels();
    runSimulator();
  }

  function syncSimLabels() {
    if ($('#sim-fill-val')) $('#sim-fill-val').textContent = `${$('#sim-fill').value}%`;
    if ($('#sim-turns-val')) $('#sim-turns-val').textContent = `${$('#sim-turns').value} turns`;
    if ($('#sim-muts-val')) $('#sim-muts-val').textContent = `${$('#sim-muts').value} writes`;
    if ($('#sim-errs-val')) $('#sim-errs-val').textContent = `${$('#sim-errs').value} errors`;
  }

  function bindEvents() {
    $$('.nav-tab').forEach((tab) => {
      tab.addEventListener('click', () => {
        const target = tab.dataset.tab;
        $$('.nav-tab').forEach((t) => {
          const on = t.dataset.tab === target;
          t.classList.toggle('is-active', on);
          t.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        $$('.view-panel').forEach((p) => p.classList.toggle('is-active', p.id === `view-${target}`));
      });
    });

    $$('.filter-pill').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.filter = btn.dataset.filter;
        $$('.filter-pill').forEach((b) => b.classList.toggle('is-active', b.dataset.filter === state.filter));
        renderSessionList();
        renderInspector();
      });
    });

    $$('.mode-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const mode = btn.dataset.mode;
        const res = await api('/api/policy', { method: 'POST', body: { mode } });
        if (res.ok) {
          toast(`Governor mode: ${mode.toUpperCase()}`);
          await refreshAll(true);
        }
      });
    });

    $('#btn-scan-now')?.addEventListener('click', async () => {
      toast('Scanning live AGY & Hermes context windows…');
      await refreshAll(true);
    });

    $('#btn-theme-toggle')?.addEventListener('click', () => {
      applyTheme(state.theme === 'dark' ? 'light' : 'dark');
    });

    $('#session-list')?.addEventListener('click', (e) => {
      const card = e.target.closest('[data-session-id]');
      if (!card) return;
      state.selectedSessionId = card.dataset.sessionId;
      renderSessionList();
      renderInspector();
    });

    $('#inspector-card')?.addEventListener('click', async (e) => {
      const forgeBtn = e.target.closest('[data-forge-session]');
      if (forgeBtn) {
        forgeBtn.disabled = true;
        const res = await api('/api/forge', {
          method: 'POST',
          body: {
            session_id: forgeBtn.dataset.forgeSession,
            action: forgeBtn.dataset.forgeAction || 'FORGE_BOT',
            calibrate_underbot: forgeBtn.dataset.calibrateUnderbot === '1',
          },
        });
        if (res.ok) {
          toast(`${res.action}: ${res.bot?.name}${res.synced_to_bot_os ? ' (synced to Zoth Bot OS :8190)' : ''}`);
          await refreshAll(true);
        } else {
          toast(`Action failed: ${res.message || res.error}`);
          forgeBtn.disabled = false;
        }
        return;
      }

      const fbBtn = e.target.closest('[data-feedback-kind]');
      if (fbBtn) {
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
        }
      }
    });

    $('#btn-run-proofs')?.addEventListener('click', async () => {
      await refreshCalibration();
      toast(`Proof suite: ${state.calibration?.passed}/${state.calibration?.total} passed`);
    });

    ['#sim-fill', '#sim-turns', '#sim-muts', '#sim-errs'].forEach((id) => {
      $(id)?.addEventListener('input', () => {
        syncSimLabels();
        runSimulator();
      });
    });
    $('#sim-form')?.addEventListener('submit', (e) => {
      e.preventDefault();
      runSimulator();
    });
    $$('[data-sim-preset]').forEach((btn) => {
      btn.addEventListener('click', () => applySimPreset(btn.dataset.simPreset));
    });

    // Policy sliders live label updates
    const polMap = [
      ['#pol-spawn', '#pol-spawn-val', (v) => (v / 100).toFixed(2)],
      ['#pol-inc', '#pol-inc-val', (v) => (v / 100).toFixed(2)],
      ['#pol-rescue', '#pol-rescue-val', (v) => `${v}%`],
      ['#pol-share', '#pol-share-val', (v) => `${v}%`],
    ];
    polMap.forEach(([id, valId, fmt]) => {
      $(id)?.addEventListener('input', (e) => {
        if ($(valId)) $(valId).textContent = fmt(Number(e.target.value));
      });
    });

    $('#policy-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const body = {
        spawn_threshold: Number($('#pol-spawn').value) / 100,
        incubate_threshold: Number($('#pol-inc').value) / 100,
        pre_compaction_fill: Number($('#pol-rescue').value) / 100,
        min_dominant_share: Number($('#pol-share').value) / 100,
        min_dwell_ticks: Number($('#pol-dwell').value),
        max_spawns_per_hour: Number($('#pol-budget').value),
        cooldown_sec: Number($('#pol-cooldown').value),
        sync_to_bot_os: Boolean($('#pol-sync').checked),
      };
      const res = await api('/api/policy', { method: 'POST', body });
      if (res.ok) {
        toast('Policy saved & live sessions re-evaluated');
        await refreshAll(true);
        await refreshCalibration();
      }
    });

    $('#btn-reset-calibration')?.addEventListener('click', async () => {
      const res = await api('/api/feedback', { method: 'POST', body: { feedback_type: 'reset_calibration' } });
      if (res.ok) {
        toast('Governor thresholds & snoozes reset to equilibrium defaults');
        await refreshAll(true);
        await refreshCalibration();
      }
    });

    $('#snooze-block')?.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-unsnooze]');
      if (!btn) return;
      const res = await api('/api/feedback', { method: 'POST', body: { feedback_type: 'unsnooze', entity: btn.dataset.unsnooze } });
      if (res.ok) {
        toast(`Unsnoozed ${btn.dataset.unsnooze}`);
        await refreshAll(true);
      }
    });

    $('#btn-copy-sol')?.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(SOL_TIP);
        toast(`Copied Solana tip address: ${SOL_TIP.slice(0, 10)}…`);
      } catch {
        toast(SOL_TIP);
      }
    });
  }

  function connectSse() {
    try {
      const es = new EventSource('/api/events');
      state.sse = es;
      es.addEventListener('scan', () => {
        refreshAll(false);
      });
    } catch {}
  }

  async function init() {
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
