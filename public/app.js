(() => {
  'use strict';

  const SOL_TIP = 'GG2eQbVh8ut1BK6j1A2tz7pSySdLpD38BgyEhGcxdXoK';
  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const state = {
    overview: null,
    timeline: null,
    calibration: null,
    selectedSessionId: null,
    filter: 'all',
    editingBlueprint: false,
    simPolicyTouched: false,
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
      return `<polygon points="${coords}" fill="none" stroke="currentColor" stroke-opacity="${s === 0.7 ? '0.26' : '0.12'}" stroke-width="1"/>`;
    }).join('');

    const spokes = [0, 1, 2, 3, 4].map((i) => {
      const [x, y] = pt(i, 1.0);
      const [lx, ly] = pt(i, 1.24);
      return `<line x1="${cx}" y1="${cy}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" stroke="currentColor" stroke-opacity="0.12" stroke-width="1"/><text x="${lx.toFixed(1)}" y="${(ly + 3).toFixed(1)}" text-anchor="middle" font-size="9" font-family="JetBrains Mono, monospace" fill="currentColor" opacity="0.65">${labels[i]}</text>`;
    }).join('');

    const polyCoords = vals.map((v, i) => pt(i, Math.max(0.08, Math.min(1, v))).map((n) => n.toFixed(1)).join(',')).join(' ');
    const dots = vals.map((v, i) => {
      const [x, y] = pt(i, Math.max(0.08, Math.min(1, v)));
      return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.6" fill="#d4af37"/>`;
    }).join('');

    return `
      <svg class="pentagon-svg" viewBox="0 0 126 120" role="img" aria-label="5-Axis Equilibrium Radar Pentagon">
        ${rings}
        ${spokes}
        <polygon points="${polyCoords}" fill="rgba(212,175,55,0.22)" stroke="#d4af37" stroke-width="1.8" stroke-linejoin="round"/>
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

    const coords = normPts.map((p, i) => {
      const x = padX + (i / Math.max(1, normPts.length - 1)) * (w - padX * 2);
      const y = h - padY - (Math.min(1, Number(p.tokens || 0) / maxV) * (h - padY * 2));
      return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)), compacted: Boolean(p.compacted) };
    });
    const line = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x},${c.y}`).join(' ');
    const area = `${line} L${coords[coords.length - 1].x},${h - 4} L${coords[0].x},${h - 4} Z`;
    const last = coords[coords.length - 1];
    const stroke = (vals[vals.length - 1] / maxV) >= 0.68 ? '#f59e0b' : '#d4af37';

    const compactionMarkers = coords
      .filter((c) => c.compacted)
      .map((c) => `<line x1="${c.x}" y1="4" x2="${c.x}" y2="${h - 4}" stroke="#ef4444" stroke-width="1.4" stroke-dasharray="2 2"/><circle cx="${c.x}" cy="${c.y}" r="3.2" fill="#ef4444"/>`)
      .join('');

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
        ${compactionMarkers}
        <circle cx="${last.x}" cy="${last.y}" r="3.5" fill="${stroke}"/>
      </svg>
    `;
  }

  function renderKpis() {
    const ov = state.overview;
    if (!ov) return;
    const s = ov.summary || {};
    const mon = ov.monitor_metrics || {};
    const rt = s.runtime_counts || {};
    $('#kpi-sessions').textContent = `${s.total_sessions ?? 0}`;
    $('#kpi-sessions-sub').textContent = `${rt.agy || 0} AGY · ${rt.hermes || 0} Hermes · ${rt.muse || 0} Muse · ${s.cross_agent_handoffs || 0} handoff${(s.cross_agent_handoffs || 0) === 1 ? '' : 's'}`;

    const actionable = (s.forge_ready || 0) + (s.evolve_ready || 0) + (s.incubating || 0);
    $('#kpi-actionable').textContent = String(actionable);
    $('#kpi-actionable-sub').textContent = `${s.forge_ready || 0} Forge · ${s.evolve_ready || 0} Evolve · ${s.incubating || 0} Incubating`;

    const blocked = (s.hold_observe || 0) + (s.route_existing || 0);
    $('#kpi-blocked').textContent = String(blocked);
    $('#kpi-blocked-sub').textContent = `${s.hold_observe || 0} Held · ${s.route_existing || 0} Routed · Health ${s.fleet_health_score ?? 100}/100`;

    $('#kpi-gate').textContent = Number(ov.policy?.spawn_threshold || 0.70).toFixed(2);
    if (state.calibration) {
      $('#kpi-gate-sub').textContent = `Proofs: ${state.calibration.passed}/${state.calibration.total} (${state.calibration.accuracy_pct}%)`;
    }

    const wp = $('#watcher-pill-text');
    if (wp) {
      const ms = mon.last_scan_ms != null ? `${Number(mon.last_scan_ms).toFixed(1)}ms` : 'live';
      const hit = mon.cache_hit_ratio != null ? ` · ${Math.round(mon.cache_hit_ratio * 100)}% HIT` : '';
      wp.textContent = `LIVE · ${s.total_sessions || 0} WIN · ${ms}${hit}`;
    }

    $$('.mode-btn').forEach((b) => b.classList.toggle('is-active', b.dataset.mode === ov.policy?.mode));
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
        ? `⚡ RESCUE ${Math.round(h.max_context_fill_pct || 0)}%`
        : fmtEta(h.min_eta_minutes, h.min_turns_to_compaction);
      const vc = h.vault_continuity || null;
      const vcLoops = Number(vc?.open_loops_count || 0);
      const vcPill = vcLoops > 0
        ? `<span class="eta-pill ${Number(vc?.high_severity_count || 0) > 0 ? 'eta-pill--critical' : 'eta-pill--warning'}" style="margin-left:6px;">⚠ ${vcLoops} Vault ${vcLoops === 1 ? 'loop' : 'loops'}</span>`
        : '';
      const vcNote = vcLoops > 0 && Array.isArray(vc?.warning_lines) && vc.warning_lines[0]
        ? `<div class="kpi-sub" style="color:var(--warn);margin-top:3px;">Vault guardrail: ${esc(vc.warning_lines[0])}</div>`
        : '';
      return `
        <div class="handoff-alert">
          <div class="handoff-alert-copy">
            <div class="eyebrow">CROSS-AGENT HANDOFF · ${esc((h.runtimes || []).map((r) => r.toUpperCase()).join(' ↔ '))}</div>
            <strong>${esc(h.name)}</strong> <span class="kpi-sub">(${h.session_count} sessions · peak CTX ${Math.round(h.max_context_fill_pct || 0)}%)</span>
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
      const fillPct = Math.min(100, Number(cw.fill_pct || 0));
      const fillCls = v.timing_phase === 'PRE_COMPACTION_RESCUE' ? 'ctx-bar-fill--rescue' : (fillPct < 15 ? 'ctx-bar-fill--low' : '');
      const rescuePct = Math.round((state.overview?.policy?.pre_compaction_fill || 0.68) * 100);
      const fam = (v.focus?.family_members?.length || 0) > 1
        ? `${v.focus.dominant_entity} (${v.focus.family_members.length} repos)`
        : (v.focus?.dominant_entity || 'general / no anchor');
      const sharePct = Math.round((v.focus?.dominant_share || 0) * 100);
      const arch = v.blueprint?.archetype_label || 'Observer';
      const sel = v.session_id === state.selectedSessionId ? 'is-selected' : '';
      const rtCls = v.runtime === 'muse' ? 'runtime-tag--muse' : (v.is_active ? 'runtime-tag--active' : '');
      const subBadge = v.is_subagent
        ? '<span class="runtime-tag runtime-tag--sub">SUBAGENT</span>'
        : ((v.telemetry?.subagent_count || 0) > 0 ? `<span class="runtime-tag runtime-tag--sub">${v.telemetry.subagent_count} SUB</span>` : '');
      const handoffBadge = v.handoff?.cross_agent
        ? `<span class="runtime-tag runtime-tag--handoff">${esc((v.handoff.runtimes || []).map((r) => r.toUpperCase()).join('↔'))}</span>`
        : '';
      return `
        <button type="button" class="session-card ${sel}" data-session-id="${esc(v.session_id)}">
          <div class="session-top">
            <div class="session-tags">
              <span class="runtime-tag ${rtCls}">${esc(v.runtime)}${v.is_active ? ' · LIVE' : ''}</span>
              ${subBadge}
              ${handoffBadge}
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
            <span>CTX ${fillPct.toFixed(0)}% (${fmtTokens(cw.current_tokens)}/${fmtTokens(cw.compaction_ceiling)})${cw.compaction_count ? ` · ${cw.compaction_count}×C` : ''}</span>
            <span>FOCUS ${esc(fam)} (${sharePct}%)</span>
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
    const repo = bp?.repo_enrichment;
    const incLeft = Math.round((v.incubate_threshold || 0.46) * 100);
    const forgeLeft = Math.round((v.spawn_threshold || 0.70) * 100);
    const needleLeft = Math.min(99, Math.max(1, Math.round((v.composite_score || 0) * 100)));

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
      ? `<div class="evo-diff-box"><div class="eyebrow" style="color:var(--ok);">+ EVOLUTION MEMORY DIFF (${v.evolution_delta.length} NEW INSIGHTS TO INJECT)</div><ul class="evo-diff-list">${v.evolution_delta.map((m) => `<li>+ ${esc(m)}</li>`).join('')}</ul></div>`
      : '';

    const gitStripHtml = repo
      ? `<div class="git-strip">
           ${repo.branch ? `<span>⎇ ${esc(repo.branch)}</span>` : ''}
           ${repo.dirty_files ? `<span>· ${repo.dirty_files} dirty</span>` : '<span>· clean tree</span>'}
           ${(repo.manifests || []).length ? `<span>· ${esc(repo.manifests.join(', '))}</span>` : ''}
           ${(repo.recent_commits || []).length ? `<span>· ${esc(repo.recent_commits[0].slice(0, 56))}</span>` : ''}
         </div>`
      : '';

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
        ${gitStripHtml}
        ${evoDiffHtml}
        <pre class="blueprint-prompt">${esc(bp.system_prompt)}</pre>
        ${bp.key_files?.length ? `<div class="eyebrow">HARVESTED KEY FILES</div><div class="chip-row">${bp.key_files.map((f) => `<span class="mini-chip">${esc(f)}</span>`).join('')}</div>` : ''}
        ${bp.verified_commands?.length ? `<div class="eyebrow" style="margin-top:10px;">VERIFIED COMMAND GATES</div><div class="chip-row">${bp.verified_commands.map((c) => `<span class="mini-chip">${esc(c)}</span>`).join('')}</div>` : ''}
        ${bp.pinned_memories?.length ? `<div class="eyebrow" style="margin-top:10px;">DISTILLED PINNED MEMORIES (${bp.pinned_memories.length})</div><ul class="reason-list">${bp.pinned_memories.map((m) => `<li>${esc(m)}</li>`).join('')}</ul>` : ''}
        ${interactive ? `
          <div class="blueprint-editor ${state.editingBlueprint ? '' : 'is-hidden'}" id="bp-editor-box">
            <div class="eyebrow">CUSTOMIZE BLUEPRINT BEFORE FORGING</div>
            <div class="bp-edit-row">
              <label class="field"><span class="field-label">Bot Name</span><input type="text" class="input-field" id="bp-edit-name" value="${esc(bp.name)}"></label>
              <label class="field"><span class="field-label">Default Engine</span>
                <select class="input-field" id="bp-edit-engine">
                  <option value="agy" ${bp.default_engine === 'agy' ? 'selected' : ''}>AGY (Deep Engineering)</option>
                  <option value="hermes" ${bp.default_engine === 'hermes' ? 'selected' : ''}>Hermes (Fast Ops)</option>
                </select>
              </label>
            </div>
            <label class="field"><span class="field-label">System Prompt</span><textarea class="input-field" id="bp-edit-prompt" rows="4">${esc(bp.system_prompt)}</textarea></label>
          </div>
          <div class="inspector-actions">
            <button type="button" class="btn-primary" data-forge-session="${esc(v.session_id)}" data-forge-action="${v.decision === 'EVOLVE_BOT' ? 'EVOLVE_BOT' : 'FORGE_BOT'}">${esc(primaryActionLabel)}</button>
            <button type="button" class="btn-ghost" data-toggle-bp-edit="1">${state.editingBlueprint ? 'Hide Editor' : '✎ Customize'}</button>
            <a class="btn-ghost" href="/api/export/blueprint/${encodeURIComponent(v.session_id)}?format=md" download="${esc(bp.id)}-blueprint.md" style="text-decoration:none;">↓ Export .md</a>
            <button type="button" class="btn-danger" data-feedback-kind="dismiss_overbot" data-feedback-entity="${esc(v.focus?.dominant_entity || '')}" data-feedback-session="${esc(v.session_id)}">Dismiss (Over-Bot)</button>
            ${['HOLD_OBSERVE', 'INCUBATING'].includes(v.decision) ? `<button type="button" class="btn-ghost" data-forge-session="${esc(v.session_id)}" data-forge-action="FORGE_BOT" data-calibrate-underbot="1">Force Forge (Under-Bot)</button>` : ''}
          </div>
        ` : ''}
      </div>
    ` : '<div class="empty-box" style="margin-top:12px;">No anchored repo, domain, or named project — intentionally withholding bot synthesis to prevent bloat.</div>';

    const handoffHtml = v.handoff?.cross_agent
      ? `<div class="handoff-box"><strong style="color:var(--accent);">CROSS-AGENT HANDOFF (${esc((v.handoff.runtimes || []).map((r) => r.toUpperCase()).join(' ↔ '))}):</strong> Multiple AI runtimes share <code>${esc(v.focus?.dominant_entity || '')}</code> — recommended action: <code>${esc(v.handoff.recommended_action)}</code>.</div>`
      : '';

    return `
      <div class="inspector-head">
        <div>
          <div class="eyebrow">${esc(v.runtime).toUpperCase()} · ${esc(v.model)} · ${esc(v.timing_phase)}${v.is_subagent ? ' · SUBAGENT WORKER' : ''}</div>
          <h2 class="section-title">${esc(v.title)}</h2>
          <div class="kpi-sub" style="margin-top:3px;">${esc(v.session_id)} · ${v.telemetry?.turn_count || 0} turns · ${v.telemetry?.step_count || 0} steps · ${v.telemetry?.mutation_count || 0} writes · ${v.telemetry?.error_count || 0} errors${(v.telemetry?.subagent_count || 0) > 0 ? ` · ${v.telemetry.subagent_count} subagents` : ''} · Recurrence ×${v.recurrence_count || 1}</div>
        </div>
        <span class="decision-badge decision-badge--${esc(v.decision)}">${esc(v.decision)}</span>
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
            <span>${fmtTokens(cw.current_tokens)} / ${fmtTokens(cw.compaction_ceiling)} (${cw.fill_pct ?? 0}%)</span>
            <span>${fmtTokens(cw.velocity_per_min)} tok/min</span>
          </div>
          <div class="kpi-sub" style="margin-top:6px;">
            Peak: ${fmtTokens(cw.peak_tokens)} · Compactions: ${cw.compaction_count || 0} ·
            Est. compaction: ${cw.est_minutes_to_compaction != null ? `${cw.est_minutes_to_compaction} min` : 'stable'}
            ${v.focus?.distinct_entities ? ` · Entropy ${Number(v.focus.normalized_entropy || 0).toFixed(2)} (${v.focus.distinct_entities} target${v.focus.distinct_entities === 1 ? '' : 's'})` : ''}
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
    const brkHost = $('#proof-breakdown');
    const cal = state.calibration;
    if (!host || !cal) return;
    const b = cal.breakdown;
    if (brkHost && b) {
      brkHost.innerHTML = `
        <div class="proof-stat"><div class="proof-stat-label">Over-Bot Guards</div><div class="proof-stat-val">${b.overbot_guards?.passed ?? 0}/${b.overbot_guards?.total ?? 0}</div></div>
        <div class="proof-stat"><div class="proof-stat-label">Under-Bot Triggers</div><div class="proof-stat-val">${b.underbot_triggers?.passed ?? 0}/${b.underbot_triggers?.total ?? 0}</div></div>
        <div class="proof-stat"><div class="proof-stat-label">Muse &amp; Handoff</div><div class="proof-stat-val">${b.muse_and_handoff?.passed ?? 0}/${b.muse_and_handoff?.total ?? 0}</div></div>
        <div class="proof-stat"><div class="proof-stat-label">FP / FN Rate</div><div class="proof-stat-val">${b.false_positive_rate_pct ?? 0}% / ${b.false_negative_rate_pct ?? 0}%</div></div>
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
      hBadge.textContent = `${hyg.health_score ?? 100}/100 · ${hyg.grade || 'OPTIMAL'}`;
    }
    const hBody = $('#fleet-hygiene-body');
    if (hBody) {
      const dupes = hyg.duplicate_pairs || [];
      const dormant = hyg.dormant_bots || [];
      if (!dupes.length && !dormant.length) {
        hBody.innerHTML = `<div class="kpi-sub" style="color:var(--ok);">Zero duplicate bot pairs and zero dormant sprawl detected across ${hyg.fleet_count ?? 0} unified fleet bots.</div>`;
      } else {
        const dupeHtml = dupes.map((d) => `
          <div class="hygiene-row">
            <div>
              <strong>Overlap (${Math.round(d.similarity * 100)}%):</strong> <code>${esc(d.keep_name)}</code> ↔ <code>${esc(d.absorb_name)}</code>
              <div class="kpi-sub">${esc((d.reasons || []).join(' · '))}</div>
            </div>
            <button type="button" class="btn-primary btn-sm" data-merge-keep="${esc(d.keep_id)}" data-merge-absorb="${esc(d.absorb_id)}">Merge into ${esc(d.keep_name)}</button>
          </div>
        `).join('');
        const dormHtml = dormant.map((d) => `
          <div class="hygiene-row">
            <div>
              <strong>Dormant (${d.age_days}d):</strong> <code>${esc(d.name)}</code> (${d.memory_count} ${d.memory_count === 1 ? 'memory' : 'memories'})
              <div class="kpi-sub">${esc(d.suggestion)}</div>
            </div>
          </div>
        `).join('');
        hBody.innerHTML = dupeHtml + dormHtml;
      }
    }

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
    if ($('#pol-subagents')) $('#pol-subagents').checked = Boolean(pol.suppress_subagent_spawns ?? true);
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

  function fmtEta(mins, turns) {
    if (mins == null || Number.isNaN(Number(mins))) return 'ETA STABLE';
    const m = Number(mins);
    const tPart = turns != null && !Number.isNaN(Number(turns)) ? ` · ~${Math.round(Number(turns))}t` : '';
    if (m < 1) return `<1m${tPart}`;
    if (m >= 60) return `ETA ${(m / 60).toFixed(1)}h`;
    return `ETA ${m.toFixed(m < 10 ? 1 : 0)}m${tPart}`;
  }

  function renderSparklineSvg(points, rescuePct = 68, { compact = false, runtime = 'agy', urgency = 'HEALTHY' } = {}) {
    const raw = Array.isArray(points) && points.length ? points : [{ fill_pct: 0 }, { fill_pct: 0 }];
    const pts = raw.length === 1 ? [raw[0], raw[0]] : raw;
    const w = compact ? 74 : 220;
    const h = compact ? 24 : 48;
    const padX = compact ? 2 : 4;
    const padY = compact ? 3 : 5;
    const strokeByUrg = urgency === 'CRITICAL'
      ? '#ef4444'
      : (urgency === 'WARNING'
        ? '#f59e0b'
        : (runtime === 'muse' ? '#a78bfa' : (runtime === 'hermes' ? '#34d399' : '#d4af37')));
    const gradId = `spg_${runtime}_${urgency}_${compact ? 'c' : 'f'}_${Math.round(rescuePct)}`;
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
      : coords.filter((c) => c.compacted).map((c) => `<line x1="${c.x}" y1="2" x2="${c.x}" y2="${h - 2}" stroke="#ef4444" stroke-width="1.2" stroke-dasharray="2 2"/>`).join('');

    return `
      <svg class="${compact ? 'mini-spark-svg' : 'rt-sparkline-svg'}" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="${esc(runtime.toUpperCase())} context burn sparkline">
        <defs>
          <linearGradient id="${gradId}" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="${strokeByUrg}" stop-opacity="0.32"/>
            <stop offset="100%" stop-color="${strokeByUrg}" stop-opacity="0.02"/>
          </linearGradient>
        </defs>
        <line x1="${padX}" y1="${rescueY.toFixed(1)}" x2="${w - padX}" y2="${rescueY.toFixed(1)}" stroke="#ef4444" stroke-opacity="0.48" stroke-dasharray="3 3" stroke-width="1"/>
        <path d="${area}" fill="url(#${gradId})"/>
        <path d="${line}" fill="none" stroke="${strokeByUrg}" stroke-width="${compact ? '1.6' : '2'}" stroke-linecap="round" stroke-linejoin="round"/>
        ${compactMarks}
        <circle cx="${last.x}" cy="${last.y}" r="${compact ? '2.2' : '3'}" fill="${strokeByUrg}"/>
      </svg>
    `;
  }

  function renderCompactionTimeline() {
    const tl = state.timeline;
    const grid = $('#timeline-runtime-grid');
    const listEl = $('#timeline-horizon-list');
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
        const urg = String(soonest.urgency || 'HEALTHY').toLowerCase();
        etaPill.className = `eta-pill eta-pill--${urg}`;
        etaPill.textContent = soonest.pre_compaction_rescue
          ? `⚡ RESCUE · ${String(soonest.runtime || '').toUpperCase()} ${Math.round(soonest.fill_pct || 0)}%`
          : `NEXT ${fmtEta(soonest.est_minutes_to_compaction, soonest.est_turns_to_compaction)}`;
      } else {
        etaPill.className = 'eta-pill eta-pill--healthy';
        etaPill.textContent = 'ETA STABLE';
      }
    }

    const cards = Array.isArray(tl.runtimes) ? tl.runtimes : [];
    grid.innerHTML = cards.map((rc) => {
      const rt = String(rc.runtime || 'agy');
      const status = String(rc.status || 'IDLE');
      const urg = status === 'RESCUE' ? 'CRITICAL' : (status === 'ELEVATED' ? 'WARNING' : 'HEALTHY');
      const rtTagCls = rt === 'muse' ? 'runtime-tag--muse' : (rt === 'hermes' ? 'runtime-tag--hermes' : 'runtime-tag--agy');
      const statusCls = status === 'RESCUE' ? 'eta-pill--critical' : (status === 'ELEVATED' ? 'eta-pill--warning' : 'eta-pill--healthy');
      const sparkPts = (rc.sparkline_points && rc.sparkline_points.length)
        ? rc.sparkline_points
        : [{ fill_pct: 0 }, { fill_pct: 0 }];
      const clickAttr = rc.top_session_id ? `data-timeline-session="${esc(rc.top_session_id)}"` : `data-timeline-runtime="${esc(rt)}"`;
      return `
        <button type="button" class="rt-horizon-card rt-horizon-card--${esc(rt)} ${status === 'RESCUE' ? 'rt-horizon-card--critical' : ''}" ${clickAttr}>
          <div class="rt-horizon-top">
            <span class="runtime-tag ${rtTagCls}">${esc(rt.toUpperCase())} · ${rc.session_count} WIN${rc.active_count ? ` (${rc.active_count} LIVE)` : ''}</span>
            <span class="eta-pill ${statusCls}">${status === 'IDLE' ? 'IDLE' : esc(fmtEta(rc.soonest_eta_min, rc.soonest_turns_left))}</span>
          </div>
          <div class="rt-horizon-metrics">
            <span class="rt-horizon-fill">${Math.round(Number(rc.max_fill_pct || 0))}%</span>
            <span class="rt-horizon-burn">${fmtTokens(rc.burn_tok_per_min)} tok/m${rc.burn_pct_per_min ? ` (${rc.burn_pct_per_min}%/m)` : ''}</span>
          </div>
          ${renderSparklineSvg(sparkPts, rescuePct, { compact: false, runtime: rt, urgency: urg })}
          <div class="rt-horizon-foot">
            <span class="rt-horizon-session">${rc.top_session_title ? esc(rc.top_session_title) : `No active ${esc(rt.toUpperCase())} windows`}</span>
            <span>${esc(rc.status)}</span>
          </div>
        </button>
      `;
    }).join('');

    const horizons = (Array.isArray(tl.horizons) ? tl.horizons : []).slice(0, 5);
    if (!horizons.length) {
      listEl.innerHTML = '<div class="kpi-sub">No compaction horizons queued. Run a scan or simulate a session in Lab.</div>';
      return;
    }
    listEl.innerHTML = horizons.map((h) => {
      const urg = String(h.urgency || 'HEALTHY');
      const urgCls = urg === 'CRITICAL' ? 'eta-pill--critical' : (urg === 'WARNING' ? 'eta-pill--warning' : 'eta-pill--healthy');
      const rt = String(h.runtime || 'agy');
      const rtCls = rt === 'muse' ? 'runtime-tag--muse' : (rt === 'hermes' ? 'runtime-tag--hermes' : 'runtime-tag--agy');
      const hoBadge = (h.handoff_runtimes && h.handoff_runtimes.length >= 2)
        ? `<span class="runtime-tag runtime-tag--handoff">${esc(h.handoff_runtimes.map((r) => r.toUpperCase()).join('↔'))}</span>`
        : '';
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
              ${fmtTokens(h.velocity_per_min)} tok/min${h.compaction_count ? ` · ${h.compaction_count}×C` : ''}
            </div>
          </div>
          <div class="horizon-row-stats">
            ${renderSparklineSvg(h.sparkline_points || h.sparkline, rescuePct, { compact: true, runtime: rt, urgency: urg })}
            <span class="eta-pill ${urgCls}">${h.pre_compaction_rescue ? `⚡ RESCUE ${Math.round(h.fill_pct)}%` : esc(fmtEta(h.est_minutes_to_compaction, h.est_turns_to_compaction))}</span>
          </div>
        </button>
      `;
    }).join('');
  }

  async function refreshTimeline(force = false) {
    const tl = await api(`/api/timeline${force ? '?refresh=1' : ''}`);
    if (tl && tl.ok) {
      state.timeline = tl;
      renderCompactionTimeline();
    }
  }

  async function refreshAll(force = false) {
    const [ov, tl] = await Promise.all([
      api(`/api/overview${force ? '?refresh=1' : ''}`),
      api(`/api/timeline${force ? '?refresh=1' : ''}`),
    ]);
    if (ov && ov.ok) {
      state.overview = ov;
      if (!state.simPolicyTouched && ov.policy) {
        syncSimPolicyOverridesFromLive(ov.policy);
      }
      renderKpis();
      renderSessionList();
      renderInspector();
      renderFleetAndArchetypes();
      renderPolicyAndLedger();
    }
    if (tl && tl.ok) {
      state.timeline = tl;
      renderCompactionTimeline();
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
            <div class="kpi-sub">Dwell ${st.dwell_ticks ?? 0}/${st.min_dwell_ticks ?? 2} · ${esc(marginTxt)} · Hourly budget ${st.recent_spawns_in_hour ?? 0}/${st.max_spawns_per_hour ?? 4}</div>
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

    const res = await api('/api/simulate/session', { method: 'POST', body: payload });
    if (res && res.ok && res.verdict) {
      const badge = $('#sim-decision-badge');
      if (badge) {
        badge.textContent = res.verdict.decision;
        badge.className = `decision-badge decision-badge--${res.verdict.decision}`;
      }
      const host = $('#sim-result');
      if (host) {
        host.innerHTML = renderSimulatorBreakdown(res) + renderVerdictMarkup(res.verdict, { interactive: false });
      }
    }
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

  function switchTab(target) {
    $$('.nav-tab').forEach((t) => {
      const on = t.dataset.tab === target;
      t.classList.toggle('is-active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('.view-panel').forEach((p) => p.classList.toggle('is-active', p.id === `view-${target}`));
  }

  function bindEvents() {
    $$('.nav-tab').forEach((tab) => {
      tab.addEventListener('click', () => switchTab(tab.dataset.tab));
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
      toast('Scanning live AGY, Hermes & Meta Muse Code windows…');
      await refreshAll(true);
    });

    $('#handoff-strip')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-select-handoff-session]');
      if (!btn) return;
      state.filter = 'all';
      $$('.filter-pill').forEach((b) => b.classList.toggle('is-active', b.dataset.filter === 'all'));
      state.selectedSessionId = btn.dataset.selectHandoffSession;
      state.editingBlueprint = false;
      renderSessionList();
      renderInspector();
    });

    $('#compaction-timeline-card')?.addEventListener('click', (e) => {
      const sessBtn = e.target.closest('[data-timeline-session]');
      if (sessBtn) {
        state.filter = 'all';
        $$('.filter-pill').forEach((b) => b.classList.toggle('is-active', b.dataset.filter === 'all'));
        state.selectedSessionId = sessBtn.dataset.timelineSession;
        state.editingBlueprint = false;
        renderSessionList();
        renderInspector();
        $('#inspector-card')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
        return;
      }
      const rtBtn = e.target.closest('[data-timeline-runtime]');
      if (rtBtn) {
        state.filter = rtBtn.dataset.timelineRuntime;
        $$('.filter-pill').forEach((b) => b.classList.toggle('is-active', b.dataset.filter === state.filter));
        renderSessionList();
        renderInspector();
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
      renderInspector();
    });

    $('#inspector-card')?.addEventListener('click', async (e) => {
      if (e.target.closest('[data-toggle-bp-edit]')) {
        state.editingBlueprint = !state.editingBlueprint;
        renderInspector();
        return;
      }

      const forgeBtn = e.target.closest('[data-forge-session]');
      if (forgeBtn) {
        forgeBtn.disabled = true;
        const sid = forgeBtn.dataset.forgeSession;
        const found = (state.overview?.sessions || []).find((s) => s.session_id === sid);
        const body = {
          session_id: sid,
          action: forgeBtn.dataset.forgeAction || 'FORGE_BOT',
          calibrate_underbot: forgeBtn.dataset.calibrateUnderbot === '1',
        };
        if (state.editingBlueprint && found?.blueprint) {
          body.blueprint = {
            ...found.blueprint,
            name: ($('#bp-edit-name')?.value || found.blueprint.name).trim(),
            default_engine: $('#bp-edit-engine')?.value || found.blueprint.default_engine,
            system_prompt: ($('#bp-edit-prompt')?.value || found.blueprint.system_prompt).trim(),
          };
        }
        const res = await api('/api/forge', { method: 'POST', body });
        if (res.ok) {
          state.editingBlueprint = false;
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

    $('#fleet-hygiene-body')?.addEventListener('click', async (e) => {
      const mBtn = e.target.closest('[data-merge-keep]');
      if (!mBtn) return;
      mBtn.disabled = true;
      const res = await api('/api/fleet/merge', {
        method: 'POST',
        body: { keep_id: mBtn.dataset.mergeKeep, absorb_id: mBtn.dataset.mergeAbsorb },
      });
      if (res.ok) {
        toast(`Consolidated duplicate '${res.removed_id}' into '${res.merged_bot?.name}'`);
        await refreshAll(true);
      } else {
        toast(`Merge failed: ${res.message || res.error}`);
        mBtn.disabled = false;
      }
    });

    $('#btn-run-proofs')?.addEventListener('click', async () => {
      await refreshCalibration();
      toast(`Proof suite: ${state.calibration?.passed}/${state.calibration?.total} passed`);
    });

    ['#sim-fill', '#sim-turns', '#sim-muts', '#sim-errs', '#sim-dwell', '#sim-recurrence'].forEach((id) => {
      $(id)?.addEventListener('input', () => {
        syncSimLabels();
        runSimulator();
      });
    });
    ['#sim-ov-spawn', '#sim-ov-rescue', '#sim-recent-spawns'].forEach((id) => {
      $(id)?.addEventListener('input', () => {
        state.simPolicyTouched = true;
        syncSimLabels();
        runSimulator();
      });
    });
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
        suppress_subagent_spawns: Boolean($('#pol-subagents').checked),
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

    // Keyboard shortcuts (ignored when typing inside inputs/textareas)
    document.addEventListener('keydown', (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || tag === 'select') return;
      if (e.key === '1') switchTab('radar');
      else if (e.key === '2') switchTab('lab');
      else if (e.key === '3') switchTab('fleet');
      else if (e.key === '4') switchTab('policy');
      else if (e.key === 't') applyTheme(state.theme === 'dark' ? 'light' : 'dark');
      else if (e.key === 'r') refreshAll(true);
      else if (e.key === 'j' || e.key === 'k') {
        const list = filteredSessions();
        if (!list.length) return;
        const idx = list.findIndex((s) => s.session_id === state.selectedSessionId);
        const nextIdx = e.key === 'j' ? Math.min(list.length - 1, idx + 1) : Math.max(0, idx - 1);
        state.selectedSessionId = list[nextIdx].session_id;
        state.editingBlueprint = false;
        renderSessionList();
        renderInspector();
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
    try {
      const qsTab = new URLSearchParams(window.location.search).get('tab');
      if (['radar', 'lab', 'fleet', 'policy'].includes(qsTab)) {
        switchTab(qsTab);
      }
    } catch {}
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
