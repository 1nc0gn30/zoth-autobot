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
  let ssePollingTimer = null;
  let ssePollingFallback = false;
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
    doctor: null,
    alerts: [],
    alertsOpen: false,
    analytics: null,
    peerFleet: null,
    selectedSessionId: null,
    filter: 'all',
    searchQuery: '',
    sortBy: 'default',
    ledgerFilter: 'all',
    activeTab: 'radar',
    studioView: 'active',
    botSearch: '',
    botEngineFilter: 'all',
    botArchetypeFilter: 'all',
    botSort: 'active',
    botViewMode: 'cards',
    botVisibleCount: 12,
    activityFilter: 'all',
    selectedBotId: null,
    botDossier: null,
    dossierMediaFilter: 'all',
    editingBotId: null,
    cloningBotId: null,
    lastRouteContext: '',
    workspaces: [],
    backfillPreview: null,
    lightboxOpen: false,
    showreelOpen: false,
    editingBlueprint: false,
    replayOpenFor: null,
    replayCache: {},
    policyDirty: false,
    horizonsExpanded: false,
    simPolicyTouched: false,
    offlineMode: false,
    theme: document.documentElement.getAttribute('data-theme') || safeStorageGet('zoth_autobot_theme', 'dark'),
    sse: null,
  };

  const ENG = window.ZothAutoBotEngine || {};
  const {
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
    renderLedgerCsv,
    OFFLINE_ARCHETYPES,
    offlineSimulate,
    offlineSweepSensitivity,
    offlineReplayVerdict,
    offlineRoutePrompt,
    buildOfflineBundle,
  } = ENG;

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

  async function fetchTextSafe(path) {
    try {
      const resp = await fetch(path, { headers: { Accept: 'text/markdown, text/plain, */*' } });
      const text = await resp.text();
      if (!resp.ok) {
        return { ok: false, offline: resp.status >= 500 || resp.status === 404, error: `HTTP ${resp.status}`, text };
      }
      return { ok: true, text };
    } catch (err) {
      return { ok: false, offline: true, error: err?.message || 'Daemon unreachable', text: '' };
    }
  }

  function defaultBotPageSize() {
    return state.botViewMode === 'table' ? 24 : 12;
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

  const SHOWREEL_CLIPS = {
    showreel: {
      src: '/media/zoth-autobot-showreel.mp4',
      poster: '/media/zoth-autobot-showreel-poster.png',
      caption: '15.0s · 1280×720 60fps H.264 with -14.0 LUFS AAC stereo (2.05 MB) — 5-Axis Governor, 3-runtime auto-routing, and Bot Fleet Studio.',
    },
    fleet: {
      src: '/media/demo-fleet-studio.mp4',
      poster: '/media/poster-fleet-studio.png',
      caption: '10.7s · 1.27 MB H.264 — Bot Fleet Studio Compact Table, Work Dossiers, sandboxed media gallery & live Auto-Route Probe.',
    },
    radar: {
      src: '/media/demo-live-radar-lab.mp4',
      poster: '/media/poster-live-radar-lab.png',
      caption: '9.8s · 0.78 MB H.264 — Live Agent Radar, Compaction Horizon sparklines, Ivory Light Mode toggle & 9/9 Calibration Proof Lab.',
    },
    handoff: {
      src: '/media/demo-handoff-builder.mp4',
      poster: '/media/poster-handoff-builder.png',
      caption: '9.8s · 1.06 MB H.264 — Pre-compaction Context Handoff Briefs, Schmitt-Trigger trajectory replay & Workspace Auto-Harvest Bot Builder.',
    },
    cli: {
      src: '/media/demo-cli-terminal.mp4',
      poster: '/media/poster-cli-terminal.png',
      caption: '12.0s · 60fps H.264 with -14.0 LUFS AAC stereo (1.17 MB) — 10/10 doctor, 3/3 integrate, live route & 9/9 calibration terminal workflow.',
    },
  };

  function selectShowreelClip(clipId, { autoplay = true } = {}) {
    const tabs = $$('.showreel-clip-tab');
    const target = tabs.find((t) => t.dataset.clipId === clipId) || tabs[0];
    if (!target) return;
    const resolvedId = target.dataset.clipId || 'showreel';
    const meta = SHOWREEL_CLIPS[resolvedId] || SHOWREEL_CLIPS.showreel;
    tabs.forEach((t) => {
      const on = t === target;
      t.classList.toggle('is-active', on);
      t.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    const video = $('#showreel-video');
    const cap = $('#showreel-clip-caption');
    const rawLink = $('#showreel-raw-link');
    const nextSrc = target.dataset.clipSrc || meta.src;
    const nextPoster = target.dataset.clipPoster || meta.poster;
    if (cap) cap.textContent = target.dataset.clipCaption || meta.caption;
    if (rawLink) rawLink.href = nextSrc;
    if (video) {
      try { video.pause(); } catch {}
      if (video.getAttribute('src') !== nextSrc) {
        video.setAttribute('src', nextSrc);
        video.setAttribute('poster', nextPoster);
        video.load();
      } else {
        try { video.currentTime = 0; } catch {}
      }
      video.muted = false;
      if (autoplay) {
        const playPromise = video.play();
        if (playPromise && typeof playPromise.catch === 'function') {
          playPromise.catch(() => {});
        }
      }
    }
  }

  function openShowreelModal(clipId = 'showreel') {
    const modal = $('#showreel-modal');
    if (!modal) return;
    modal.hidden = false;
    state.showreelOpen = true;
    selectShowreelClip(clipId, { autoplay: true });
    $('#btn-close-showreel')?.focus();
  }

  function closeShowreelModal() {
    const modal = $('#showreel-modal');
    const video = $('#showreel-video');
    if (video) {
      try { video.pause(); } catch {}
      try { video.currentTime = 0; } catch {}
    }
    if (modal) modal.hidden = true;
    state.showreelOpen = false;
    $('#btn-showreel-open')?.focus();
  }

  // Engine helpers (fmtTokens, fmtEta, offlineSimulate, buildOfflineBundle) imported from /autobot_engine.js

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

  function renderTokenCurveSvg(series, ceiling, rescueFill = 0.68) {
    const pts = Array.isArray(series) && series.length ? series : [{ tokens: 0 }, { tokens: 0 }];
    const normPts = pts.length === 1 ? [pts[0], pts[0]] : pts;
    const vals = normPts.map((p) => Number(p.tokens || 0));
    const maxV = Math.max(Number(ceiling || 200000), ...vals, 10000);
    const w = 320;
    const h = 72;
    const padX = 6;
    const padY = 8;
    const rescueRatio = Math.min(0.95, Math.max(0.30, Number(rescueFill || 0.68)));
    const rescueY = h - padY - (rescueRatio * (h - padY * 2));
    const gradId = `ctxGrad_${++svgUid}`;

    const coords = normPts.map((p, i) => {
      const x = padX + (i / Math.max(1, normPts.length - 1)) * (w - padX * 2);
      const y = h - padY - (Math.min(1, Number(p.tokens || 0) / maxV) * (h - padY * 2));
      return { x: Number(x.toFixed(1)), y: Number(y.toFixed(1)), compacted: Boolean(p.compacted) };
    });
    const line = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x},${c.y}`).join(' ');
    const area = `${line} L${coords[coords.length - 1].x},${h - 4} L${coords[0].x},${h - 4} Z`;
    const last = coords[coords.length - 1];
    const stroke = (vals[vals.length - 1] / maxV) >= rescueRatio ? 'var(--warn)' : 'var(--accent)';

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
        const modeTag = ssePollingFallback ? 'POLLING' : 'LIVE';
        wp.textContent = `${modeTag} · ${Number(s.total_sessions || 0)} WIN · ${ms}${hit}`;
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
    let list = [...(state.overview?.sessions || [])];
    if (state.filter === 'agy' || state.filter === 'hermes' || state.filter === 'muse') {
      list = list.filter((s) => s.runtime === state.filter);
    } else if (state.filter === 'primary') {
      list = list.filter((s) => !s.is_subagent);
    } else if (state.filter === 'actionable') {
      list = list.filter((s) => ['FORGE_BOT', 'EVOLVE_BOT', 'INCUBATING'].includes(s.decision));
    } else if (state.filter === 'rescue') {
      list = list.filter((s) => s.pre_compaction_rescue || s.timing_phase === 'PRE_COMPACTION_RESCUE');
    } else if (state.filter === 'handoff') {
      list = list.filter((s) => Boolean(s.handoff?.cross_agent));
    }
    const q = (state.searchQuery || '').trim().toLowerCase();
    if (q) {
      list = list.filter((s) => {
        const hay = `${s.title || ''} ${s.session_id || ''} ${s.runtime || ''} ${s.focus?.dominant_entity || ''} ${s.blueprint?.archetype_label || ''} ${s.decision || ''}`.toLowerCase();
        return hay.includes(q);
      });
    }
    if (state.sortBy === 'actionable') {
      const rank = { FORGE_BOT: 0, EVOLVE_BOT: 1, INCUBATING: 2, ROUTE_EXISTING: 3, HOLD_OBSERVE: 4 };
      list.sort((a, b) => (rank[a.decision] ?? 9) - (rank[b.decision] ?? 9) || Number(b.composite_score || 0) - Number(a.composite_score || 0));
    } else if (state.sortBy === 'fill') {
      list.sort((a, b) => Number(b.context_window?.fill_pct || 0) - Number(a.context_window?.fill_pct || 0));
    } else if (state.sortBy === 'score') {
      list.sort((a, b) => Number(b.composite_score || 0) - Number(a.composite_score || 0));
    }
    return list;
  }

  function renderSessionList() {
    const host = $('#session-list');
    if (!host) return;
    const focusedSid = host.contains(document.activeElement)
      ? document.activeElement?.closest?.('[data-session-id]')?.dataset?.sessionId || null
      : null;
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
      const hermesProf = extractHermesProfile ? extractHermesProfile(v.session_id) : '';
      const profileBadge = hermesProf
        ? `<span class="runtime-tag runtime-tag--profile">${esc(hermesProf)}</span>`
        : '';
      const decTok = safeToken(v.decision, 'HOLD_OBSERVE');
      const compCnt = Number(cw.compaction_count || 0);
      return `
        <button type="button" class="session-card ${isSelected ? 'is-selected' : ''}" aria-pressed="${isSelected ? 'true' : 'false'}" data-session-id="${esc(v.session_id)}">
          <div class="session-top">
            <div class="session-tags">
              <span class="runtime-tag ${rtCls}">${esc(v.runtime)}${v.is_active ? ' · LIVE' : ''}</span>
              ${profileBadge}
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
    if (focusedSid) {
      host.querySelector(`[data-session-id="${CSS.escape(focusedSid)}"]`)?.focus({ preventScroll: true });
    }
  }

  // renderBlueprintMarkdownClient imported from /autobot_engine.js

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
            <button type="button" class="btn-ghost" data-toggle-bp-edit="1" aria-expanded="${state.editingBlueprint ? 'true' : 'false'}" aria-controls="bp-editor-box">${state.editingBlueprint ? 'Hide Editor' : '✎ Customize'}</button>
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
          <div class="replay-head">
            <div class="eyebrow">CONTEXT HORIZON</div>
            ${interactive ? `<div class="replay-btn-group"><button type="button" class="btn-ghost btn-sm" data-copy-brief="${esc(v.session_id)}" title="Copy secret-redacted Context Handoff Brief (Markdown)">📋 Brief</button><button type="button" class="btn-ghost btn-sm" data-send-to-lab="${esc(v.session_id)}" title="Load this live session into the Calibration Lab simulator">⚗ Lab</button><button type="button" class="btn-ghost btn-sm" data-replay-session="${esc(v.session_id)}" aria-expanded="${state.replayOpenFor === v.session_id ? 'true' : 'false'}" aria-controls="replay-drawer">${state.replayOpenFor === v.session_id ? '✕ Hide' : '▶ Replay'}</button></div>` : ''}
          </div>
          ${renderTokenCurveSvg(cw.token_series, cw.compaction_ceiling, state.overview?.policy?.pre_compaction_fill ?? 0.68)}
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
      ${interactive ? `<div id="replay-drawer">${(state.replayOpenFor === v.session_id && state.replayCache[v.session_id]) ? renderReplayMarkup(state.replayCache[v.session_id]) : ''}</div>` : ''}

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
    // Never wipe active Blueprint Editor inputs or keyboard focus during 6-second background SSE ticks
    if (!force && (state.editingBlueprint || card.contains(document.activeElement))) {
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

  function renderAlertsDrawer() {
    const badge = $('#alerts-count-badge');
    const drawer = $('#alerts-drawer');
    const listEl = $('#alerts-drawer-list');
    const toggleBtn = $('#btn-alerts-toggle');
    const alerts = Array.isArray(state.alerts) ? state.alerts : [];
    if (badge) badge.textContent = String(alerts.length);
    if (toggleBtn) toggleBtn.setAttribute('aria-expanded', state.alertsOpen ? 'true' : 'false');
    if (drawer) drawer.classList.toggle('is-hidden', !state.alertsOpen);
    if (!listEl) return;
    if (!alerts.length) {
      listEl.innerHTML = '<div class="empty-box">No transition alerts buffered yet. Alerts appear when a session crosses Pre-Compaction Rescue or promotes to FORGE_BOT / EVOLVE_BOT.</div>';
      return;
    }
    listEl.innerHTML = alerts.slice(0, 16).map((a) => {
      const sev = safeToken(a.severity || 'high', 'high');
      return `
        <div class="alert-row">
          <div class="alert-row-left">
            <span class="alert-sev alert-sev--${sev}">${esc(a.severity || 'high')}</span>
            <span class="runtime-tag">${esc(String(a.runtime || '').toUpperCase())}</span>
            <span>${esc(a.message || a.kind || 'Transition')}</span>
          </div>
          ${a.session_id ? `<button type="button" class="btn-ghost btn-sm" data-alert-inspect="${esc(a.session_id)}">Inspect →</button>` : ''}
        </div>
      `;
    }).join('');
  }

  function renderFleetAndArchetypes() {
    const ov = state.overview;
    if (!ov) return;

    const anHost = $('#analytics-grid');
    if (anHost) {
      const an = state.analytics;
      const sessions = ov.sessions || [];
      const totalS = Math.max(1, sessions.length);
      const blocked = Number(ov.summary?.hold_observe || 0) + Number(ov.summary?.route_existing || 0);
      const blockRate = an ? Number(an.overbot_block_rate_pct ?? 0) : Number(((blocked / totalS) * 100).toFixed(1));
      const prec = an ? Number(an.operator_precision_pct ?? 100) : 100.0;
      const topArch = an?.top_archetype?.label || sessions[0]?.blueprint?.archetype_label || 'Observer';
      const topArchCnt = Number(an?.top_archetype?.count ?? 0);
      const rts = ov.summary?.runtime_counts || {};
      const rtStr = `${Number(rts.agy || 0)}A · ${Number(rts.hermes || 0)}H · ${Number(rts.muse || 0)}M`;
      anHost.innerHTML = `
        <article class="analytics-card">
          <div class="eyebrow">OVER-BOT BLOCK RATE</div>
          <div class="analytics-val" style="color:var(--ok);">${blockRate.toFixed(1)}%</div>
          <div class="kpi-sub">${blocked} of ${sessions.length} windows held/routed</div>
        </article>
        <article class="analytics-card">
          <div class="eyebrow">OPERATOR PRECISION</div>
          <div class="analytics-val" style="color:var(--accent);">${prec.toFixed(1)}%</div>
          <div class="kpi-sub">${Number(ov.calibration?.accepted || 0)} accepted · ${Number(ov.calibration?.dismissed_overbot || 0)} dismissed</div>
        </article>
        <article class="analytics-card">
          <div class="eyebrow">TOP ACTIVE ARCHETYPE</div>
          <div class="analytics-val" style="font-size:0.98rem;">${esc(topArch)}</div>
          <div class="kpi-sub">${topArchCnt ? `${topArchCnt} active window(s)` : 'Dynamic synthesis across 8 roles'}</div>
        </article>
        <article class="analytics-card">
          <div class="eyebrow">RUNTIME DISTRIBUTION</div>
          <div class="analytics-val">${esc(rtStr)}</div>
          <div class="kpi-sub">${(ov.hermes_profiles || []).length ? `${ov.hermes_profiles.length} Hermes profile(s)` : 'AGY · Hermes · Muse unified'}</div>
        </article>
      `;
    }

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

    renderBotStudio();
    renderIntegrations();
    populateBotBuilderSelectors();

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
    renderPeerFleet();
  }

  function switchStudioView(viewName) {
    if (!['active', 'activity', 'trash', 'builder'].includes(viewName)) return;
    state.studioView = viewName;
    $$('.studio-subtab').forEach((btn) => {
      const on = btn.dataset.studioView === viewName;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    ['active', 'activity', 'trash', 'builder'].forEach((v) => {
      const pane = $(`#studio-panel-${v}`);
      if (pane) pane.classList.toggle('is-hidden', v !== viewName);
    });
    if (viewName === 'builder' && !state.workspaces.length && !state.offlineMode) {
      loadWorkspaces();
    }
  }

  function formatShortDate(iso) {
    if (!iso) return 'n/a';
    return String(iso).slice(0, 16).replace('T', ' ') + 'Z';
  }

  function formatBytes(sz) {
    const n = Number(sz || 0);
    if (n >= 1048576) return `${(n / 1048576).toFixed(1)} MB`;
    if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
    return `${n} B`;
  }

  function populateBotArchetypeFilter() {
    const sel = $('#bot-archetype-filter');
    if (!sel) return;
    const archs = state.overview?.archetypes || OFFLINE_ARCHETYPES || [];
    const bots = state.overview?.bots || [];
    const seenLabels = new Set();
    const opts = ['<option value="all">Archetype: All</option>'];
    for (const a of archs) {
      if (!a?.id) continue;
      seenLabels.add(String(a.label || '').toLowerCase());
      opts.push(`<option value="${esc(a.id)}">${esc(a.label || a.id)}</option>`);
    }
    for (const b of bots) {
      const lbl = String(b.archetype_label || '').trim();
      if (lbl && !seenLabels.has(lbl.toLowerCase())) {
        seenLabels.add(lbl.toLowerCase());
        opts.push(`<option value="label:${esc(lbl.toLowerCase())}">${esc(lbl)}</option>`);
      }
    }
    const nextHtml = opts.join('');
    if (sel.dataset.renderedSig !== nextHtml) {
      sel.innerHTML = nextHtml;
      sel.dataset.renderedSig = nextHtml;
    }
    if (Array.from(sel.options).some((o) => o.value === state.botArchetypeFilter)) {
      sel.value = state.botArchetypeFilter;
    } else {
      state.botArchetypeFilter = 'all';
      sel.value = 'all';
    }
  }

  function renderBotStudio() {
    const ov = state.overview || {};
    const bots = ov.bots || [];
    const deleted = ov.deleted_bots || [];
    const acts = ov.bot_activity || [];

    if ($('#studio-count-active')) $('#studio-count-active').textContent = String(bots.length);
    if ($('#studio-count-activity')) $('#studio-count-activity').textContent = String(acts.length);
    if ($('#studio-count-trash')) $('#studio-count-trash').textContent = String(deleted.length);

    populateBotArchetypeFilter();

    $$('[data-bot-view]').forEach((btn) => {
      const on = btn.dataset.botView === state.botViewMode;
      btn.classList.toggle('is-active', on);
      btn.setAttribute('aria-pressed', on ? 'true' : 'false');
    });

    const fleet = $('#fleet-grid');
    const pagBar = $('#fleet-pagination');
    if (fleet) {
      const q = String(state.botSearch || '').trim().toLowerCase();
      const engF = String(state.botEngineFilter || 'all').toLowerCase();
      const archF = String(state.botArchetypeFilter || 'all').toLowerCase();
      const archs = ov.archetypes || OFFLINE_ARCHETYPES || [];
      const archObj = archs.find((a) => String(a.id || '').toLowerCase() === archF);
      const archTargetLabel = archF.startsWith('label:')
        ? archF.slice(6)
        : String(archObj?.label || '').toLowerCase();

      const filtered = bots.filter((b) => {
        if (engF !== 'all' && String(b.default_engine || 'agy').toLowerCase() !== engF) return false;
        if (archF !== 'all') {
          const bArchId = String(b.archetype || b.archetype_id || '').toLowerCase();
          const bArchLbl = String(b.archetype_label || b.role_title || '').toLowerCase();
          const matchedId = !archF.startsWith('label:') && bArchId === archF;
          const matchedLabel = Boolean(archTargetLabel) && bArchLbl === archTargetLabel;
          if (!matchedId && !matchedLabel) return false;
        }
        if (!q) return true;
        const hay = `${b.id || ''} ${b.name || ''} ${b.tagline || ''} ${b.project_path || ''} ${b.archetype_label || ''} ${(b.keywords || []).join(' ')}`.toLowerCase();
        return hay.includes(q);
      });

      const memCountOf = (b) => (Array.isArray(b.pinned_memories) ? b.pinned_memories.length : Number(b.memory_count || 0));
      const sortMode = String(state.botSort || 'active');
      filtered.sort((a, b) => {
        if (sortMode === 'name') {
          return String(a.name || a.id || '').localeCompare(String(b.name || b.id || ''));
        }
        if (sortMode === 'updated') {
          const u = String(b.updated_at || '').localeCompare(String(a.updated_at || ''));
          return u !== 0 ? u : String(a.name || a.id || '').localeCompare(String(b.name || b.id || ''));
        }
        if (sortMode === 'memories') {
          const m = memCountOf(b) - memCountOf(a);
          if (m !== 0) return m;
          const r = Number(b.route_count || 0) - Number(a.route_count || 0);
          return r !== 0 ? r : String(a.name || a.id || '').localeCompare(String(b.name || b.id || ''));
        }
        // default: 'active' (Most Routed / Active)
        const r = Number(b.route_count || 0) - Number(a.route_count || 0);
        if (r !== 0) return r;
        const m = memCountOf(b) - memCountOf(a);
        if (m !== 0) return m;
        const u = String(b.updated_at || '').localeCompare(String(a.updated_at || ''));
        return u !== 0 ? u : String(a.name || a.id || '').localeCompare(String(b.name || b.id || ''));
      });

      const baseSize = defaultBotPageSize();
      const limit = Math.max(baseSize, Number(state.botVisibleCount || baseSize));
      const visible = filtered.slice(0, limit);
      const isTable = state.botViewMode === 'table';
      fleet.classList.toggle('fleet-grid--table', isTable);

      if (!visible.length) {
        fleet.innerHTML = `<div class="empty-box">${bots.length ? 'No bots match your current filters.' : 'No bots registered yet. Run Corpus Backfill or click + Build Bot.'}</div>`;
      } else if (isTable) {
        const rowsHtml = visible.map((b) => {
          const memCnt = memCountOf(b);
          const routes = Number(b.route_count || 0);
          const selCls = state.selectedBotId === b.id ? ' class="is-selected"' : '';
          const engLabel = String(b.default_engine || 'agy').toUpperCase();
          return `
            <tr${selCls}>
              <td>
                <div class="fleet-table-name">
                  <span>${esc(b.name || b.id)}</span>
                  <span class="runtime-tag ${b.synced_to_bot_os || b.source === 'zoth-bot-os' ? 'runtime-tag--active' : ''}">${esc(b.memory_tag || `bot:${b.id}`)}</span>
                </div>
                <div class="fleet-table-sub" title="${esc(b.tagline || b.archetype_label || '')}">${esc(b.archetype_label || b.tagline || 'Project Specialist Bot')}</div>
              </td>
              <td>${b.project_path ? `<code class="fleet-table-path" title="${esc(b.project_path)}">${esc(b.project_path)}</code>` : '<span class="kpi-sub">—</span>'}</td>
              <td><span class="runtime-tag">${esc(engLabel)}</span></td>
              <td class="fleet-table-num">${memCnt}</td>
              <td class="fleet-table-num">${routes}</td>
              <td>
                <div class="fleet-table-actions">
                  <button type="button" class="btn-primary btn-sm" data-inspect-bot="${esc(b.id)}">Inspect</button>
                  <button type="button" class="btn-ghost btn-sm" data-edit-bot="${esc(b.id)}" aria-label="Edit ${esc(b.name || b.id)}">✎</button>
                  <button type="button" class="btn-ghost btn-sm" data-delete-bot="${esc(b.id)}" data-bot-name="${esc(b.name || b.id)}" aria-label="Delete ${esc(b.name || b.id)}">🗑</button>
                </div>
              </td>
            </tr>
          `;
        }).join('');
        fleet.innerHTML = `
          <div class="fleet-table-wrap">
            <table class="fleet-table" aria-label="Active Bot Fleet">
              <thead>
                <tr>
                  <th>Bot &amp; Archetype</th>
                  <th>Workspace</th>
                  <th>Engine</th>
                  <th>Mems</th>
                  <th>Routes</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>${rowsHtml}</tbody>
            </table>
          </div>
        `;
      } else {
        fleet.innerHTML = visible.map((b) => {
          const memCnt = memCountOf(b);
          const routes = Number(b.route_count || 0);
          const activeClass = state.selectedBotId === b.id ? ' style="border-color:var(--border-strong);"' : '';
          const rts = Array.isArray(b.runtimes_used) && b.runtimes_used.length
            ? b.runtimes_used.map((r) => String(r).toUpperCase()).join('/')
            : String(b.default_engine || 'agy').toUpperCase();
          return `
            <article class="fleet-card"${activeClass}>
              <div class="session-top">
                <strong>${esc(b.name)}</strong>
                <span class="runtime-tag ${b.synced_to_bot_os || b.source === 'zoth-bot-os' ? 'runtime-tag--active' : ''}">${esc(b.memory_tag || `bot:${b.id}`)}</span>
              </div>
              <div class="kpi-sub">${esc(b.tagline || b.archetype_label || 'Project Specialist Bot')}</div>
              ${b.project_path ? `<div class="kpi-sub"><code>${esc(b.project_path)}</code></div>` : ''}
              <div class="session-meta-row">
                <span>${esc(rts)} · ${memCnt} mem${memCnt === 1 ? '' : 's'}</span>
                <span>${routes ? `${routes} route${routes === 1 ? '' : 's'}` : esc(b.source || 'synced')}</span>
              </div>
              <div class="bot-card-actions">
                <button type="button" class="btn-primary btn-sm" data-inspect-bot="${esc(b.id)}">Inspect Work &amp; Media →</button>
                <button type="button" class="btn-ghost btn-sm" data-edit-bot="${esc(b.id)}">✎ Edit</button>
                <button type="button" class="btn-ghost btn-sm" data-delete-bot="${esc(b.id)}" data-bot-name="${esc(b.name)}">🗑 Delete</button>
              </div>
            </article>
          `;
        }).join('');
      }

      if (pagBar) {
        if (!filtered.length) {
          pagBar.classList.add('is-hidden');
          pagBar.innerHTML = '';
        } else {
          pagBar.classList.remove('is-hidden');
          const remaining = filtered.length - visible.length;
          const step = baseSize;
          const filterNote = filtered.length !== bots.length ? ` (filtered from ${bots.length})` : '';
          const controls = remaining > 0
            ? `<div class="ledger-tools">
                 <button type="button" class="btn-ghost btn-sm" id="btn-bots-load-more">Load More (+${Math.min(step, remaining)})</button>
                 <button type="button" class="btn-ghost btn-sm" id="btn-bots-show-all">Show All (${filtered.length})</button>
               </div>`
            : (filtered.length > baseSize
              ? `<div class="ledger-tools"><button type="button" class="btn-ghost btn-sm" id="btn-bots-collapse">Show First ${baseSize}</button></div>`
              : '');
          pagBar.innerHTML = `
            <span class="kpi-sub fleet-count-label">Showing 1–${visible.length} of ${filtered.length}${esc(filterNote)}</span>
            ${controls}
          `;
        }
      }
    }

    renderBotDossier();
    renderBotActivity();
    renderDeletedBots();
  }

  function renderBotDossier({ force = false } = {}) {
    const host = $('#bot-dossier-panel');
    if (!host) return;
    if (!state.selectedBotId) {
      host.classList.add('is-hidden');
      host.innerHTML = '';
      return;
    }
    if (!force && (state.editingBotId || state.cloningBotId) && host.contains(document.activeElement)) {
      return;
    }
    host.classList.remove('is-hidden');
    const dos = state.botDossier;
    if (!dos || dos.bot?.id !== state.selectedBotId) {
      host.innerHTML = '<div class="empty-box">Scanning workspace git history, touched files, media artifacts &amp; linked sessions…</div>';
      return;
    }
    const b = dos.bot || {};
    const g = dos.git_activity || dos.git || {};
    const mediaItems = Array.isArray(dos.media) ? dos.media : (dos.media?.items || []);
    const mediaCounts = dos.media_counts || dos.media?.counts_by_kind || {};
    const sessions = dos.linked_sessions || [];
    const actEvs = dos.activity || [];
    const isEditing = state.editingBotId === b.id;
    const isCloning = state.cloningBotId === b.id;

    const editHtml = isEditing ? `
      <form class="dossier-panel" id="bot-edit-form" data-edit-bot-id="${esc(b.id)}">
        <div class="section-head" style="margin-bottom:4px;">
          <div class="eyebrow">EDIT BOT IDENTITY, PROMPT &amp; MEMORIES · POST /API/BOTS/${esc(b.id)}/UPDATE</div>
          <button type="button" class="btn-ghost btn-sm" id="btn-cancel-bot-edit">Cancel</button>
        </div>
        <div class="bot-builder-grid">
          <label class="field"><span class="field-label">Name</span><input type="text" id="be-name" class="input-field" value="${esc(b.name || '')}" required></label>
          <label class="field"><span class="field-label">Tagline</span><input type="text" id="be-tagline" class="input-field" value="${esc(b.tagline || '')}"></label>
          <label class="field"><span class="field-label">Workspace Path</span><input type="text" id="be-path" class="input-field" value="${esc(b.project_path || '')}"></label>
          <label class="field"><span class="field-label">Domain</span><input type="text" id="be-domain" class="input-field" value="${esc(b.domain || '')}"></label>
          <label class="field"><span class="field-label">Default Engine</span>
            <select id="be-engine" class="input-field">
              <option value="agy" ${b.default_engine === 'agy' ? 'selected' : ''}>AGY</option>
              <option value="hermes" ${b.default_engine === 'hermes' ? 'selected' : ''}>Hermes</option>
              <option value="muse" ${b.default_engine === 'muse' ? 'selected' : ''}>Meta Muse</option>
            </select>
          </label>
          <label class="field"><span class="field-label">Default Model</span><input type="text" id="be-model" class="input-field" value="${esc(b.default_model || '')}"></label>
        </div>
        <label class="field"><span class="field-label">Keywords (comma-separated)</span><input type="text" id="be-keywords" class="input-field" value="${esc((b.keywords || []).join(', '))}"></label>
        <label class="field"><span class="field-label">System Prompt</span><textarea id="be-prompt" class="input-field" rows="4">${esc(b.system_prompt || '')}</textarea></label>
        <div class="bot-builder-grid">
          <label class="field"><span class="field-label">Pinned Memories (one per line)</span><textarea id="be-memories" class="input-field" rows="3">${esc((b.pinned_memories || []).join('\n'))}</textarea></label>
          <label class="field"><span class="field-label">Guardrails (one per line)</span><textarea id="be-guardrails" class="input-field" rows="3">${esc((b.guardrails || []).join('\n'))}</textarea></label>
        </div>
        <label class="field"><span class="field-label">Verified Commands (one per line)</span><textarea id="be-commands" class="input-field" rows="2">${esc((b.verified_commands || []).join('\n'))}</textarea></label>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="submit" class="btn-primary btn-sm">Save &amp; Sync to :8190</button>
        </div>
      </form>
    ` : '';

    const cloneHtml = isCloning ? `
      <form class="dossier-panel" id="bot-clone-form" data-clone-bot-id="${esc(b.id)}">
        <div class="section-head" style="margin-bottom:4px;">
          <div class="eyebrow">CLONE BOT · POST /API/BOTS/${esc(b.id)}/CLONE</div>
          <button type="button" class="btn-ghost btn-sm" id="btn-cancel-bot-clone">Cancel</button>
        </div>
        <div class="bot-builder-grid">
          <label class="field"><span class="field-label">New Bot Name *</span><input type="text" id="bc-name" class="input-field" value="${esc(`${b.name || b.id} Copy`)}" required maxlength="80"></label>
          <label class="field"><span class="field-label">Workspace Path</span><input type="text" id="bc-path" class="input-field" value="${esc(b.project_path || '')}" placeholder="~/NullAITech/new-project"></label>
        </div>
        <div style="display:flex;justify-content:flex-end;gap:8px;">
          <button type="submit" class="btn-primary btn-sm">⧉ Create Clone</button>
        </div>
      </form>
    ` : '';

    const pinnedMems = Array.isArray(b.pinned_memories) ? b.pinned_memories.filter(Boolean) : [];
    const guardrails = Array.isArray(b.guardrails) ? b.guardrails.filter(Boolean) : [];
    const verifiedCmds = Array.isArray(b.verified_commands) ? b.verified_commands.filter(Boolean) : [];
    const kws = Array.isArray(b.keywords) ? b.keywords.filter(Boolean) : [];

    const brainSummaryHtml = `
      <details class="dossier-panel dossier-brain-panel" id="dossier-brain-panel" open>
        <summary class="dossier-brain-summary">
          <span class="dossier-brain-summary-left">
            <span class="dossier-brain-caret" aria-hidden="true">▸</span>
            <span class="eyebrow">BOT BRAIN SUMMARY · SYSTEM PROMPT, MEMORIES, GUARDRAILS &amp; COMMANDS</span>
          </span>
          <span class="kpi-sub">${pinnedMems.length} mem${pinnedMems.length === 1 ? '' : 's'} · ${guardrails.length} guardrail${guardrails.length === 1 ? '' : 's'} · ${verifiedCmds.length} cmd${verifiedCmds.length === 1 ? '' : 's'}</span>
        </summary>
        <div class="dossier-brain-body">
          <div>
            <div class="session-top" style="margin-bottom:6px;">
              <span class="eyebrow">SYSTEM PROMPT</span>
              <span class="runtime-tag">${esc(String(b.default_engine || 'agy').toUpperCase())}${b.default_model ? ` · ${esc(b.default_model)}` : ''}</span>
            </div>
            <pre class="dossier-prompt-pre">${esc(b.system_prompt || 'No custom system prompt stored — inherits archetype specialist directives.')}</pre>
            ${kws.length ? `<div class="touched-files-wrap" style="margin-top:8px;">${kws.slice(0, 14).map((k) => `<span class="file-chip">#${esc(k)}</span>`).join('')}</div>` : ''}
          </div>

          <div>
            <div class="eyebrow" style="margin-bottom:6px;">VERIFIED COMMANDS (1-CLICK COPY)</div>
            ${verifiedCmds.length
              ? `<div class="cmd-copy-row">${verifiedCmds.map((cmd) => `
                  <button type="button" class="cmd-copy-chip" data-copy-cmd="${esc(cmd)}" title="Click to copy command">
                    <code>${esc(cmd)}</code>
                    <span class="cmd-copy-hint" aria-hidden="true">Copy</span>
                  </button>
                `).join('')}</div>`
              : '<div class="kpi-sub">No verified commands configured yet. Use Edit Bot to add build/test gates.</div>'}
          </div>

          <div class="dossier-brain-grid">
            <div class="dossier-brain-block">
              <div class="eyebrow">PINNED MEMORIES (${pinnedMems.length})</div>
              ${pinnedMems.length
                ? `<ul class="dossier-bullet-list">${pinnedMems.map((m) => `<li>${esc(m)}</li>`).join('')}</ul>`
                : '<div class="kpi-sub">No pinned memories recorded yet.</div>'}
            </div>
            <div class="dossier-brain-block">
              <div class="eyebrow">OPERATING GUARDRAILS (${guardrails.length})</div>
              ${guardrails.length
                ? `<ul class="dossier-bullet-list dossier-bullet-list--guard">${guardrails.map((gr) => `<li>${esc(gr)}</li>`).join('')}</ul>`
                : '<div class="kpi-sub">No custom guardrails configured yet.</div>'}
            </div>
          </div>
        </div>
      </details>
    `;

    const commits = g.recent_commits || [];
    const touched = g.touched_files || [];

    const commitsHtml = commits.length
      ? commits.map((c) => `
          <div class="commit-row">
            <div class="commit-row-top">
              <span>${esc(c.hash || c.short_hash || '')}</span>
              <span>${esc(formatShortDate(c.date || c.rel_time || ''))}</span>
            </div>
            <div style="margin-top:3px;color:var(--text-primary);">${esc(c.subject)}</div>
            ${(c.files || []).length ? `<div class="kpi-sub">${c.files.slice(0, 4).map((f) => `${esc(f.status)} ${esc(f.path)}`).join(' · ')}</div>` : ''}
          </div>
        `).join('')
      : `<div class="kpi-sub">${g.available ? 'No recent git commits found.' : 'Workspace not linked to a local git repo.'}</div>`;

    const touchedHtml = touched.length
      ? `<div class="touched-files-wrap">${touched.slice(0, 16).map((f) => `<span class="file-chip">${esc(f.path)} (${Number(f.count || f.touches || 1)}×)</span>`).join('')}</div>`
      : '';

    const mediaKinds = ['all', 'image', 'video', 'audio', 'build', 'doc'];
    const activeMediaKind = mediaKinds.includes(state.dossierMediaFilter) ? state.dossierMediaFilter : 'all';
    const filteredMedia = activeMediaKind === 'all'
      ? mediaItems
      : mediaItems.filter((it) => String(it.kind || '').toLowerCase() === activeMediaKind);

    const mediaFilterBarHtml = `
      <div class="filter-pills dossier-media-pills" id="dossier-media-filter-bar" role="group" aria-label="Filter bot media by kind">
        ${mediaKinds.map((k) => {
          const cnt = k === 'all'
            ? mediaItems.length
            : Number(mediaCounts[k] ?? mediaItems.filter((it) => String(it.kind || '').toLowerCase() === k).length);
          const on = activeMediaKind === k;
          const label = k === 'all' ? 'All' : k;
          return `<button type="button" class="filter-pill ${on ? 'is-active' : ''}" data-media-filter="${esc(k)}" aria-pressed="${on ? 'true' : 'false'}">${esc(label)}${cnt ? ` (${cnt})` : ''}</button>`;
        }).join('')}
      </div>
    `;

    function safeMediaUrl(u) {
      const s = String(u || '').trim();
      return s.startsWith('/api/bots/') ? s : '#';
    }

    const mediaHtml = filteredMedia.length
      ? `<div class="media-gallery-grid">${filteredMedia.slice(0, 24).map((it) => {
          const isImg = it.kind === 'image';
          const safeUrl = safeMediaUrl(it.preview_url);
          const thumb = isImg && safeUrl !== '#'
            ? `<img class="media-thumb-img" src="${esc(safeUrl)}" alt="${esc(it.name || 'artifact')} produced by ${esc(b.name || b.id)}" loading="lazy">`
            : `<div class="media-thumb-badge">${esc((it.ext || it.kind || 'FILE').replace('.', '').toUpperCase())}</div>`;
          return `
            <button type="button" class="media-thumb-card" data-media-url="${esc(safeUrl)}" data-media-name="${esc(it.rel_path || it.name)}" data-media-kind="${esc(it.kind)}">
              ${thumb}
              <span class="media-thumb-name" title="${esc(it.rel_path)}">${esc(it.name)}</span>
              <span class="media-thumb-meta">${esc(it.kind)} · ${esc(formatBytes(it.size_bytes))}</span>
            </button>
          `;
        }).join('')}</div>`
      : `<div class="kpi-sub">${activeMediaKind === 'all'
          ? 'No images, videos, audio, builds, or PDFs detected in this workspace yet.'
          : `No ${esc(activeMediaKind)} artifacts detected in this workspace.`}</div>`;

    const linkedHtml = sessions.length
      ? sessions.map((s) => `
          <div class="commit-row">
            <div class="commit-row-top">
              <span>${esc(String(s.runtime || '').toUpperCase())} · ${esc(s.decision || '')}</span>
              <span>${Number(s.fill_pct || 0).toFixed(0)}% fill · ${Number(s.mutation_count || 0)} writes</span>
            </div>
            <div style="margin-top:2px;">${esc(s.title || s.session_id)}</div>
          </div>
        `).join('')
      : '<div class="kpi-sub">No live AGY/Hermes/Muse sessions currently matched to this bot.</div>';

    const actHtml = actEvs.length
      ? actEvs.slice(0, 12).map((ev) => `
          <div class="commit-row">
            <div class="commit-row-top">
              <span class="activity-badge activity-badge--${safeToken(ev.action, 'UPDATED')}">${esc(ev.action)}</span>
              <span>${esc(formatShortDate(ev.at || ev.ts))}</span>
            </div>
            <div style="margin-top:3px;">${esc(ev.detail || '')}</div>
          </div>
        `).join('')
      : '<div class="kpi-sub">No lifecycle events logged for this bot yet.</div>';

    host.innerHTML = `
      <div class="section-head" style="margin-bottom:0;">
        <div>
          <div class="eyebrow">BOT WORK DOSSIER · ${esc(b.archetype_label || 'Specialist')} ${g.branch ? `· BRANCH ${esc(g.branch)}` : ''}</div>
          <h3 class="section-title">${esc(b.name || b.id)} <code style="font-size:12px;">${esc(b.project_path || 'no workspace')}</code></h3>
        </div>
        <div class="ledger-tools">
          <button type="button" class="btn-ghost btn-sm" data-dossier-copy-context="${esc(b.id)}">📋 Copy Context</button>
          <button type="button" class="btn-ghost btn-sm" data-dossier-export-md="${esc(b.id)}">↓ Export .md</button>
          <button type="button" class="btn-ghost btn-sm" data-dossier-export-json="${esc(b.id)}">↓ Export .json</button>
          <button type="button" class="btn-ghost btn-sm" data-dossier-clone="${esc(b.id)}">${isCloning ? 'Hide Clone' : '⧉ Clone'}</button>
          <button type="button" class="btn-ghost btn-sm" data-edit-bot="${esc(b.id)}">${isEditing ? 'Hide Editor' : '✎ Edit Bot'}</button>
          <button type="button" class="btn-ghost btn-sm" id="btn-close-dossier">✕ Close</button>
        </div>
      </div>

      ${editHtml}
      ${cloneHtml}

      <div class="dossier-stats-grid">
        <div class="dossier-stat"><div class="eyebrow">RECENT COMMITS</div><div class="dossier-stat-val">${commits.length}</div><div class="kpi-sub">${Number(g.dirty_count || 0)} dirty file(s)</div></div>
        <div class="dossier-stat"><div class="eyebrow">TOUCHED FILES</div><div class="dossier-stat-val">${touched.length}</div><div class="kpi-sub">${esc((g.manifests || []).slice(0, 3).join(', ')) || 'tracked paths'}</div></div>
        <div class="dossier-stat"><div class="eyebrow">MEDIA &amp; ARTIFACTS</div><div class="dossier-stat-val">${mediaItems.length}</div><div class="kpi-sub">${Object.entries(mediaCounts).map(([k, v]) => `${Number(v) || 0} ${esc(k)}`).join(' · ') || 'images / video / builds'}</div></div>
        <div class="dossier-stat"><div class="eyebrow">MEMORIES &amp; ROUTES</div><div class="dossier-stat-val">${pinnedMems.length} / ${Number(b.route_count || 0)}</div><div class="kpi-sub">${sessions.length} live session(s)</div></div>
      </div>

      ${brainSummaryHtml}

      <div class="dossier-two-col">
        <div class="dossier-panel">
          <div class="eyebrow">RECENT WORK · GIT COMMITS &amp; TOUCHED FILES</div>
          <div class="commit-list">${commitsHtml}</div>
          ${touchedHtml}
        </div>
        <div class="dossier-panel">
          <div class="dossier-media-head">
            <div class="eyebrow">MEDIA &amp; ARTIFACTS PRODUCED (${filteredMedia.length}${activeMediaKind !== 'all' ? `/${mediaItems.length}` : ''})</div>
            ${mediaFilterBarHtml}
          </div>
          ${mediaHtml}
        </div>
      </div>

      <div class="dossier-two-col">
        <div class="dossier-panel">
          <div class="eyebrow">LINKED LIVE SESSIONS (AGY · HERMES · MUSE)</div>
          <div class="commit-list">${linkedHtml}</div>
        </div>
        <div class="dossier-panel">
          <div class="eyebrow">BOT LIFECYCLE &amp; ROUTING LOG</div>
          <div class="commit-list">${actHtml}</div>
        </div>
      </div>
    `;
  }

  function renderBotActivity() {
    const list = $('#bot-activity-list');
    if (!list) return;
    const allEvs = state.overview?.bot_activity || [];
    const af = String(state.activityFilter || 'all').toUpperCase();
    const evs = af === 'ALL' ? allEvs : allEvs.filter((e) => String(e.action || '').toUpperCase() === af);
    if (!evs.length) {
      list.innerHTML = `<div class="empty-box">No ${af === 'ALL' ? '' : `${esc(af)} `}bot activity events recorded yet.</div>`;
      return;
    }
    list.innerHTML = evs.slice(0, 120).map((e) => {
      const tok = safeToken(e.action || 'UPDATED', 'UPDATED');
      return `
        <div class="activity-row">
          <div class="alert-row-left">
            <span class="activity-badge activity-badge--${tok}">${esc(e.action || 'EVENT')}</span>
            <strong>${esc(e.bot_name || e.bot_id || '')}</strong>
            ${e.runtime ? `<span class="runtime-tag">${esc(String(e.runtime).toUpperCase())}</span>` : ''}
            <span style="color:var(--text-secondary);">${esc(e.detail || '')}</span>
          </div>
          <div class="ledger-tools">
            <span class="kpi-sub">${esc(formatShortDate(e.at || e.ts))}</span>
            ${e.bot_id && e.action !== 'DELETED' ? `<button type="button" class="btn-ghost btn-sm" data-inspect-bot="${esc(e.bot_id)}">Inspect →</button>` : ''}
          </div>
        </div>
      `;
    }).join('');
  }

  function renderDeletedBots() {
    const grid = $('#deleted-bots-grid');
    const emptyBtn = $('#btn-empty-trash');
    const deleted = state.overview?.deleted_bots || [];
    if (emptyBtn) {
      emptyBtn.disabled = deleted.length === 0;
      emptyBtn.textContent = deleted.length ? `🗑 Empty Trash (${deleted.length})` : '🗑 Empty Trash';
    }
    if (!grid) return;
    if (!deleted.length) {
      grid.innerHTML = '<div class="empty-box">Trash is empty — zero deleted bots.</div>';
      return;
    }
    grid.innerHTML = deleted.map((d) => `
      <article class="fleet-card">
        <div class="session-top">
          <strong>${esc(d.name || d.id)}</strong>
          <span class="activity-badge activity-badge--DELETED">DELETED</span>
        </div>
        <div class="kpi-sub">${esc(d.tagline || d.archetype_label || 'Deleted Bot')}</div>
        ${d.project_path ? `<div class="kpi-sub"><code>${esc(d.project_path)}</code></div>` : ''}
        <div class="kpi-sub">Deleted: ${esc(formatShortDate(d.deleted_at))}${d.delete_reason ? ` · ${esc(d.delete_reason)}` : ''}</div>
        <div class="bot-card-actions">
          <button type="button" class="btn-primary btn-sm" data-restore-bot="${esc(d.id)}">↩ Restore Bot</button>
          <button type="button" class="btn-ghost btn-sm" data-purge-bot="${esc(d.id)}" data-bot-name="${esc(d.name || d.id)}">✕ Purge Forever</button>
        </div>
      </article>
    `).join('');
  }

  function renderIntegrations() {
    const grid = $('#integration-grid');
    const pill = $('#integrations-summary-pill');
    const integ = state.overview?.integrations;
    if (!grid || !integ) return;
    const rts = integ.runtimes || {};
    if (pill) {
      pill.textContent = integ.all_ready
        ? `${integ.ready_count}/${integ.total_runtimes} RUNTIMES READY`
        : `${integ.ready_count || 0}/${integ.total_runtimes || 3} READY · SYNC NEEDED`;
    }
    grid.innerHTML = ['agy', 'hermes', 'muse'].map((rk) => {
      const r = rts[rk] || { label: rk.toUpperCase(), ready: false };
      const mcpOk = Boolean(r.mcp_registered ?? r.mcp_configured);
      const profLinked = r.profiles_linked ?? r.profiles_configured ?? 0;
      const profTxt = r.profiles_total != null ? ` · ${profLinked}/${r.profiles_total} profiles` : '';
      const cfgPath = r.paths?.mcp_config || r.paths?.config_yaml || r.paths?.settings_json || r.mcp_config_path || '';
      return `
        <article class="fleet-card">
          <div class="session-top">
            <strong>${esc(r.label || rk.toUpperCase())}</strong>
            <span class="runtime-tag ${r.ready ? 'runtime-tag--active' : ''}">${r.ready ? 'READY' : 'NOT WIRED'}</span>
          </div>
          <div class="session-meta-row">
            <span>MCP: ${mcpOk ? '✓ Linked' : '✕ Missing'}</span>
            <span>Skill/Rule: ${r.skill_installed ? '✓ Active' : '✕ Missing'}${esc(profTxt)}</span>
          </div>
          <div class="kpi-sub"><code>${esc(cfgPath)}</code></div>
        </article>
      `;
    }).join('');
  }

  function populateBotBuilderSelectors() {
    const archSel = $('#bb-archetype');
    const archs = state.overview?.archetypes || OFFLINE_ARCHETYPES || [];
    if (archSel && !archSel.options.length && archs.length) {
      archSel.innerHTML = archs.map((a) => `<option value="${esc(a.id)}">${esc(a.label)}</option>`).join('');
    }
    const wsSel = $('#bb-workspace-select');
    if (wsSel && state.workspaces.length) {
      const cur = wsSel.value;
      wsSel.innerHTML = '<option value="">— Select workspace to auto-harvest git &amp; commands —</option>' +
        state.workspaces.map((w) => `<option value="${esc(w.path)}">${esc(w.name)} (${esc(w.path)})</option>`).join('');
      if (cur) wsSel.value = cur;
    }
  }

  async function loadWorkspaces() {
    if (state.offlineMode) return;
    const res = await api('/api/workspaces?limit=100');
    if (res && res.ok && Array.isArray(res.workspaces)) {
      state.workspaces = res.workspaces;
      populateBotBuilderSelectors();
    }
  }

  async function loadBotDossier(botId, { edit = false } = {}) {
    const changed = state.selectedBotId !== botId;
    state.selectedBotId = botId;
    state.editingBotId = edit ? botId : null;
    state.cloningBotId = null;
    if (changed) state.dossierMediaFilter = 'all';
    switchStudioView('active');
    renderBotStudio();

    if (state.offlineMode) {
      const b = (state.overview?.bots || []).find((x) => x.id === botId);
      if (b) {
        state.botDossier = {
          ok: true,
          bot: b,
          git: { available: false, branch: 'main', dirty_count: 0, manifests: [], recent_commits: [], touched_files: [] },
          media: { available: false, total_count: 0, counts_by_kind: {}, items: [] },
          linked_sessions: [],
          activity: (state.overview?.bot_activity || []).filter((e) => e.bot_id === botId),
        };
        renderBotDossier({ force: true });
      }
      return;
    }

    const res = await api(`/api/bots/${encodeURIComponent(botId)}/detail`);
    if (res && res.ok) {
      state.botDossier = res;
      renderBotDossier({ force: true });
      $('#bot-dossier-panel')?.scrollIntoView({ behavior: prefersReducedMotion() ? 'auto' : 'smooth', block: 'nearest' });
    } else {
      toast(`Could not load bot dossier: ${res?.error || 'unknown error'}`);
    }
  }

  function openMediaLightbox(url, name, kind) {
    const lb = $('#media-lightbox');
    const body = $('#lightbox-body');
    const title = $('#lightbox-title');
    const link = $('#lightbox-open-link');
    if (!lb || !body) return;
    const rawUrl = String(url || '').trim();
    const safeUrl = rawUrl.startsWith('/api/bots/') ? rawUrl : '';
    if (!safeUrl) {
      toast('Blocked unsafe media URL');
      return;
    }
    if (title) title.textContent = name || 'Media Preview';
    if (link) link.href = safeUrl;
    if (kind === 'image') {
      body.innerHTML = `<img src="${esc(safeUrl)}" alt="${esc(name || 'Bot media artifact')}">`;
    } else if (kind === 'video') {
      body.innerHTML = `<video controls src="${esc(safeUrl)}"></video>`;
    } else if (kind === 'audio') {
      body.innerHTML = `<audio controls src="${esc(safeUrl)}" style="width:100%;"></audio>`;
    } else {
      body.innerHTML = `<div class="empty-box">Binary artifact <code>${esc(name)}</code> — click <strong>Open Raw ↗</strong> to download or inspect.</div>`;
    }
    state.lightboxOpen = true;
    lb.classList.remove('is-hidden');
  }

  function closeMediaLightbox() {
    const lb = $('#media-lightbox');
    if (!lb) return;
    state.lightboxOpen = false;
    lb.classList.add('is-hidden');
    if ($('#lightbox-body')) $('#lightbox-body').innerHTML = '';
  }

  function renderBackfillResults(data) {
    const host = $('#backfill-results');
    const applyBtn = $('#btn-backfill-apply');
    if (!host) return;
    if (!data || !data.ok) {
      host.innerHTML = `<div class="empty-box">Backfill scan failed: ${esc(data?.error || data?.message || 'unknown error')}</div>`;
      return;
    }
    const sm = data.summary || {};
    const cands = data.candidates || [];
    const actionable = cands.filter((c) => c.action === 'FORGE_BOT' || c.action === 'EVOLVE_BOT');
    if (applyBtn) applyBtn.disabled = actionable.length === 0;
    const head = `
      <div class="kpi-sub" style="margin-bottom:8px;">
        Scanned <strong>${Number(sm.scanned_sessions || 0)}</strong> historical sessions
        (AGY ${Number(sm.scanned_by_runtime?.agy || 0)} · Hermes ${Number(sm.scanned_by_runtime?.hermes || 0)} · Muse ${Number(sm.scanned_by_runtime?.muse || 0)})
        → <strong>${cands.length}</strong> project cluster(s) · <strong>${Number(sm.forge_candidates || 0)}</strong> new forge · <strong>${Number(sm.evolve_candidates || 0)}</strong> evolve.
      </div>
    `;
    if (!cands.length) {
      host.innerHTML = head + '<div class="empty-box">No missing project bots found for this lookback window.</div>';
      return;
    }
    host.innerHTML = head + '<div class="backfill-list">' + cands.map((c) => {
      const checked = (c.action === 'FORGE_BOT' || c.action === 'EVOLVE_BOT') && !c.applied ? 'checked' : '';
      const rts = (c.runtimes || []).map((r) => String(r).toUpperCase()).join(' + ');
      return `
        <div class="backfill-row">
          <label class="backfill-row-left">
            <input type="checkbox" class="bf-cand-check" value="${esc(c.slug)}" ${checked} ${c.applied ? 'disabled' : ''}>
            <div>
              <strong>${esc(c.name || c.slug)}</strong> <span class="runtime-tag">${esc(rts)}</span>
              <span class="decision-badge decision-badge--${safeToken(c.action, 'HOLD_OBSERVE')}" style="margin-left:4px;">${esc(c.applied ? 'SYNCED ✓' : c.action)}</span>
              <div class="kpi-sub">${esc(c.archetype_label || '')} · ${Number(c.session_count || 0)} sess · ${Number(c.total_mutations || 0)} writes · score ${Number(c.composite_score || 0).toFixed(2)}</div>
              ${c.workspace_path ? `<div class="kpi-sub"><code>${esc(c.workspace_path)}</code></div>` : ''}
            </div>
          </label>
          ${!c.applied && (c.action === 'FORGE_BOT' || c.action === 'EVOLVE_BOT')
            ? `<button type="button" class="btn-ghost btn-sm" data-bf-single="${esc(c.slug)}">⚡ Forge</button>`
            : ''}
        </div>
      `;
    }).join('') + '</div>';
  }

  function renderPeerFleet() {
    const grid = $('#peer-fleet-grid');
    const pill = $('#peer-fleet-summary-pill');
    if (!grid) return;
    const ov = state.overview || {};
    const pf = state.peerFleet || {
      online_nodes: 1,
      total_nodes: 1,
      fleet_sessions: Number(ov.summary?.total_sessions || 0),
      fleet_forge_ready: Number(ov.summary?.forge_ready || 0),
      nodes: [{
        peer_url: 'http://127.0.0.1:8192',
        host: 'local workstation',
        is_local: true,
        online: true,
        version: ov.version || '4.3.0',
        mode: ov.policy?.mode || 'copilot',
        sessions: Number(ov.summary?.total_sessions || 0),
        active: Number(ov.summary?.active_sessions || 0),
        forge_ready: Number(ov.summary?.forge_ready || 0),
        runtimes: {
          agy: Number(ov.summary?.agy_sessions || 0),
          hermes: Number(ov.summary?.hermes_sessions || 0),
          muse: Number(ov.summary?.muse_sessions || 0),
        },
        latency_ms: 0,
        error: '',
      }],
    };
    if (pill) {
      pill.textContent = `${pf.online_nodes}/${pf.total_nodes} NODES · ${pf.fleet_sessions} WIN · ${pf.fleet_forge_ready} FORGE`;
    }
    const nodes = pf.nodes || [];
    grid.innerHTML = nodes.map((n) => `
      <article class="fleet-card">
        <div class="session-top">
          <strong>${esc(n.host || n.peer_url)}</strong>
          <span class="runtime-tag ${n.online ? 'runtime-tag--active' : ''}">${n.online ? `ONLINE · v${esc(n.version || '4.3.0')}` : 'OFFLINE'}</span>
        </div>
        <div class="kpi-sub"><code>${esc(n.peer_url)}</code>${n.is_local ? ' · local' : ` · ${Number(n.latency_ms || 0).toFixed(1)}ms`}</div>
        ${n.online
          ? `<div class="session-meta-row">
              <span>${Number(n.sessions || 0)} windows (${Number(n.active || 0)} live)</span>
              <span>${Number(n.forge_ready || 0)} forge · ${esc(n.mode || 'copilot')}</span>
            </div>
            <div class="kpi-sub">AGY ${Number(n.runtimes?.agy || 0)} · Hermes ${Number(n.runtimes?.hermes || 0)} · Muse ${Number(n.runtimes?.muse || 0)}</div>`
          : `<div class="kpi-sub" style="color:var(--danger);">${esc(n.error || 'Unreachable')}</div>`}
        ${!n.is_local ? `<div style="margin-top:6px;"><button type="button" class="btn-ghost btn-sm" data-remove-peer="${esc(n.peer_url)}">✕ Remove Peer</button></div>` : ''}
      </article>
    `).join('');
  }

  async function refreshPeers(force = false) {
    if (state.offlineMode) {
      renderPeerFleet();
      return;
    }
    const res = await api(`/api/peers${force ? '?refresh=1' : ''}`);
    if (res && res.ok) {
      state.peerFleet = res;
      renderPeerFleet();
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
      if ($('#pol-webhook-url')) $('#pol-webhook-url').value = String(pol.webhook_url || '');
      if ($('#pol-webhook-severity')) $('#pol-webhook-severity').value = pol.webhook_min_severity === 'high' ? 'high' : 'critical';
      if ($('#pol-desktop-notify')) $('#pol-desktop-notify').checked = Boolean(pol.desktop_notifications);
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
      const allItems = ov.ledger || [];
      const lf = String(state.ledgerFilter || 'all').toLowerCase();
      const items = lf === 'all'
        ? allItems
        : allItems.filter((ev) => `${ev.event || ''} ${ev.type || ''} ${ev.action || ''}`.toLowerCase().includes(lf));
      ledger.innerHTML = items.length
        ? items.map((ev) => `
            <div class="ledger-item">
              <div class="session-top">
                <strong style="color:var(--accent);">${esc(ev.event || ev.type || 'event')}</strong>
                <span style="color:var(--text-muted);">${esc(String(ev.created_at || '').slice(11, 19))}Z</span>
              </div>
              <div>${esc(ev.bot_name || ev.entity || ev.session_id || (ev.status ? `Webhook HTTP ${ev.status}` : 'Policy updated'))}${ev.new_threshold != null ? ` · threshold ${esc(ev.old_threshold)} → ${esc(ev.new_threshold)}` : ''}${ev.synced_to_bot_os ? ' · synced :8190' : ''}</div>
            </div>
          `).join('')
        : `<div class="empty-box">No ${lf === 'all' ? '' : `${esc(lf)} `}ledger events recorded yet. Forge, evolve, or dismiss a candidate to populate the audit log.</div>`;
    }
  }

  function renderDoctor(doc) {
    const grid = $('#doctor-grid');
    const pill = $('#doctor-status-pill');
    if (!grid) return;
    if (!doc) return;
    if (pill) {
      const rss = doc.rss_mb != null ? ` · ${doc.rss_mb} MB RSS` : '';
      const incr = doc.monitor_metrics?.incremental_hits != null ? ` · ${doc.monitor_metrics.incremental_hits} incr hits` : '';
      pill.textContent = `${doc.status || 'OK'} · ${doc.passed}/${doc.total} PASS${rss}${incr}`;
    }
    grid.innerHTML = (doc.checks || []).map((c) => {
      const st = safeToken(c.status, 'warn');
      return `
        <div class="doctor-item">
          <div class="doctor-item-head">
            <strong style="font-size:0.82rem;">${esc(c.label)}</strong>
            <span class="doctor-badge doctor-badge--${st}">${esc(c.status)}</span>
          </div>
          <div class="kpi-sub">${esc(c.detail)}</div>
        </div>
      `;
    }).join('');
  }

  async function runDoctorCheck() {
    if (state.offlineMode) {
      const mockDoc = {
        ok: true,
        status: 'PREVIEW',
        passed: 3,
        total: 3,
        rss_mb: 0,
        checks: [
          { id: 'browser_engine', label: 'Shared Browser Engine (autobot_engine.js)', status: 'pass', detail: 'Deterministic 5-axis Governor & 9/9 proof suite active in-browser' },
          { id: 'calibration_proofs', label: '9-Scenario Equilibrium Proofs', status: 'pass', detail: '9/9 passed (100%) with 0% FP / 0% FN' },
          { id: 'local_daemon', label: 'Local Daemon (:8192)', status: 'warn', detail: 'Not connected — run zoth-autobot serve locally for live AGY/Hermes/Muse streams' },
        ],
      };
      state.doctor = mockDoc;
      renderDoctor(mockDoc);
      return true;
    }
    const res = await api('/api/doctor');
    if (res && res.checks) {
      state.doctor = res;
      renderDoctor(res);
      return true;
    }
    toast(`Doctor check failed: ${res?.message || res?.error || 'daemon unreachable'}`);
    return false;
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
    const focusedGridSess = grid.contains(document.activeElement)
      ? document.activeElement?.closest?.('[data-timeline-session]')?.dataset?.timelineSession || null
      : null;
    const focusedGridRt = !focusedGridSess && grid.contains(document.activeElement)
      ? document.activeElement?.closest?.('[data-timeline-runtime]')?.dataset?.timelineRuntime || null
      : null;
    const focusedListSess = listEl.contains(document.activeElement)
      ? document.activeElement?.closest?.('[data-timeline-session]')?.dataset?.timelineSession || null
      : null;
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
    if (focusedGridSess) {
      grid.querySelector(`[data-timeline-session="${CSS.escape(focusedGridSess)}"]`)?.focus({ preventScroll: true });
    } else if (focusedGridRt) {
      grid.querySelector(`[data-timeline-runtime="${CSS.escape(focusedGridRt)}"]`)?.focus({ preventScroll: true });
    } else if (focusedListSess) {
      listEl.querySelector(`[data-timeline-session="${CSS.escape(focusedListSess)}"]`)?.focus({ preventScroll: true });
    }
  }

  function applyOfflinePreview() {
    state.offlineMode = true;
    const bundle = buildOfflineBundle();
    state.overview = bundle.overview;
    state.timeline = bundle.timeline;
    state.calibration = bundle.calibration;
    state.alerts = [
      {
        id: 'preview-rescue-1',
        severity: 'critical',
        kind: 'PRE_COMPACTION_RESCUE',
        runtime: 'hermes',
        session_id: 'hermes:preview-cliff',
        message: "HERMES 'orbital-sentinel' crossed rescue horizon (74% fill → FORGE_BOT)",
      },
    ];
    if (!state.simPolicyTouched) {
      syncSimPolicyOverridesFromLive(bundle.overview.policy);
    }
    renderKpis();
    renderAlertsDrawer();
    renderSessionList();
    renderInspector({ force: true });
    renderFleetAndArchetypes();
    renderPolicyAndLedger({ force: true });
    renderCompactionTimeline();
    renderCalibration();
  }

  async function refreshAll(force = false) {
    const seq = ++refreshSeq;
    const wasOffline = state.offlineMode;
    // Sequential overview -> timeline prevents redundant dual force-scans & SSE storms
    const ov = await api(`/api/overview${force ? '?refresh=1' : ''}`);
    if (seq !== refreshSeq) return;
    if (ov && ov.ok) {
      state.offlineMode = false;
      state.overview = ov;
      const keepReplay = state.replayOpenFor && state.replayCache[state.replayOpenFor]
        ? { [state.replayOpenFor]: state.replayCache[state.replayOpenFor] }
        : {};
      state.replayCache = keepReplay;
      if (!state.simPolicyTouched && ov.policy) {
        syncSimPolicyOverridesFromLive(ov.policy);
      }
      renderKpis();
      renderSessionList();
      renderInspector();
      renderFleetAndArchetypes();
      renderPolicyAndLedger();

      if (wasOffline || (!state.sse && ssePollingFallback)) {
        sseRetryCount = 0;
        ssePollingFallback = false;
        clearInterval(ssePollingTimer);
        ssePollingTimer = null;
        connectSse();
      }

      const [tl, al, an] = await Promise.all([
        api('/api/timeline'),
        api('/api/alerts?limit=24'),
        api('/api/analytics'),
      ]);
      if (seq === refreshSeq && tl && tl.ok) {
        state.timeline = tl;
        renderCompactionTimeline();
      }
      if (seq === refreshSeq && al && al.ok) {
        state.alerts = Array.isArray(al.alerts) ? al.alerts : [];
        renderAlertsDrawer();
      }
      if (seq === refreshSeq && an && an.ok) {
        state.analytics = an;
        renderFleetAndArchetypes();
      }
      if (seq === refreshSeq && (state.activeTab === 'fleet' || state.peerFleet)) {
        refreshPeers(force);
      }
      return;
    }
    if (ov?.offline) {
      if (!state.overview || !state.offlineMode) {
        if (state.overview && !state.offlineMode) {
          toast('Local daemon (:8192) disconnected — switched to in-browser preview');
        }
        applyOfflinePreview();
      }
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
          <div class="replay-head">
            <div class="eyebrow" style="margin-bottom:0;">DECISION REASONING</div>
            <button type="button" class="btn-ghost btn-sm" id="btn-sim-sweep">⚡ Sweep Tipping Curve (5%–95%)</button>
          </div>
          <ol class="sim-reasoning-list">${reasonItems}</ol>
        </div>
        <div id="sim-sweep-box"></div>
      </div>
    `;
  }

  function renderReplayMarkup(rep) {
    if (!rep || !Array.isArray(rep.timeline)) return '';
    const tip = rep.tipping_point;
    const inc = rep.first_incubating;
    const tipText = tip
      ? `Tipping point: Step ${tip.step} @ ${tip.fill_pct}% fill (${tip.decision}, score ${Number(tip.composite_score).toFixed(2)})`
      : (inc ? `Entered INCUBATING @ ${inc.fill_pct}% fill · Never crossed FORGE gate` : 'Remained HOLD_OBSERVE across entire trajectory');
    const chips = rep.timeline.map((pt) => {
      const decTok = safeToken(pt.decision, 'HOLD_OBSERVE');
      const shortDec = pt.decision === 'FORGE_BOT' ? 'FORGE' : (pt.decision === 'EVOLVE_BOT' ? 'EVOLVE' : (pt.decision === 'INCUBATING' ? 'INCUB' : (pt.decision === 'ROUTE_EXISTING' ? 'ROUTE' : 'HOLD')));
      return `<span class="replay-step replay-step--${decTok}">S${Number(pt.step || 0)} · ${Math.round(Number(pt.fill_pct || 0))}% · ${shortDec} ${Number(pt.composite_score || 0).toFixed(2)}${pt.compacted ? ' ⚡C' : ''}</span>`;
    }).join('');
    return `
      <div class="replay-box">
        <div class="replay-head">
          <div class="eyebrow">CHRONOLOGICAL EQUILIBRIUM REPLAY (${Number(rep.total_steps || rep.timeline.length)} CHECKPOINTS)</div>
          <span class="kpi-sub">${esc(tipText)}</span>
        </div>
        <div class="replay-strip">${chips}</div>
      </div>
    `;
  }

  function renderSweepCurveMarkup(sw) {
    if (!sw || !Array.isArray(sw.fill_curve) || !sw.fill_curve.length) return '';
    const pts = sw.fill_curve;
    const gate = Number(sw.active_spawn_threshold || 0.70);
    const W = 600;
    const H = 92;
    const coords = pts.map((p, i) => {
      const x = 10 + (i / Math.max(1, pts.length - 1)) * (W - 20);
      const y = H - 10 - Math.min(1, Math.max(0, Number(p.composite_score || 0))) * (H - 20);
      return [x, y, p];
    });
    const poly = coords.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(' ');
    const gateY = (H - 10 - gate * (H - 20)).toFixed(1);
    const rescuePct = Math.round(Number(state.overview?.policy?.pre_compaction_fill ?? 0.68) * 100);
    const rescueX = (10 + ((Math.max(5, Math.min(95, rescuePct)) - 5) / 90) * (W - 20)).toFixed(1);
    const dots = coords.map(([x, y, p]) => {
      const col = ['FORGE_BOT', 'EVOLVE_BOT'].includes(p.decision)
        ? 'var(--accent)'
        : (p.decision === 'INCUBATING' ? 'var(--info)' : 'var(--text-muted)');
      return `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="3.1" fill="${col}"/>`;
    }).join('');
    const tipTxt = sw.forge_tipping_fill_pct != null
      ? `FORGE ignites @ ${sw.forge_tipping_fill_pct}% fill · Safe gate ceiling ${sw.safe_gate_ceiling != null ? sw.safe_gate_ceiling.toFixed(2) : 'n/a'}`
      : (sw.incubate_tipping_fill_pct != null ? `INCUBATING @ ${sw.incubate_tipping_fill_pct}% fill · Never crosses FORGE` : 'Blocked across 5%–95% fill (zero over-bot)');
    return `
      <div class="sweep-box">
        <div class="sweep-head">
          <div class="eyebrow">FILL SENSITIVITY TIPPING CURVE (5% → 95%)</div>
          <span class="kpi-sub">${esc(tipTxt)}</span>
        </div>
        <svg class="sweep-svg" viewBox="0 0 ${W} ${H}" role="img" aria-label="Context fill sensitivity tipping curve">
          <title>Context fill sensitivity tipping curve</title>
          <line x1="${rescueX}" y1="6" x2="${rescueX}" y2="${H - 6}" stroke="var(--danger)" stroke-dasharray="3 3" stroke-opacity="0.55" stroke-width="1"/>
          <line x1="10" y1="${gateY}" x2="${W - 10}" y2="${gateY}" stroke="var(--accent)" stroke-dasharray="4 3" stroke-opacity="0.7" stroke-width="1"/>
          <polyline fill="none" stroke="var(--accent)" stroke-width="2" stroke-linejoin="round" points="${poly}"/>
          ${dots}
        </svg>
        <div class="hyst-labels"><span>5% FILL</span><span>GATE ${gate.toFixed(2)}</span><span>${rescuePct}% RESCUE</span><span>95% FILL</span></div>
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

  function switchTab(target, { updateUrl = true, fetchPeers = true } = {}) {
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
    if (target === 'fleet' && fetchPeers) {
      refreshPeers(false);
      if (!state.workspaces.length && !state.offlineMode) loadWorkspaces();
    }
    if (updateUrl) {
      try {
        const url = new URL(window.location.href);
        url.searchParams.set('tab', target);
        window.history.replaceState({}, '', url.toString());
      } catch {}
    }
  }

  function setFilter(nextFilter) {
    state.filter = nextFilter || 'all';
    $$('.filter-pill[data-filter]').forEach((b) => {
      const on = b.dataset.filter === state.filter;
      b.classList.toggle('is-active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    });
    state.editingBlueprint = false;
    renderSessionList();
    renderInspector({ force: true });
  }

  function clearRadarSearch() {
    if (state.searchQuery) {
      state.searchQuery = '';
      if ($('#session-search')) $('#session-search').value = '';
    }
  }

  function getActiveBlueprintForSession(sid) {
    const found = (state.overview?.sessions || []).find((s) => s.session_id === sid);
    if (!found?.blueprint) return null;
    if (state.editingBlueprint && state.selectedSessionId === sid) {
      const edName = ($('#bp-edit-name')?.value || '').trim();
      const edPrompt = ($('#bp-edit-prompt')?.value || '').trim();
      return {
        ...found.blueprint,
        name: edName || found.blueprint.name,
        default_engine: $('#bp-edit-engine')?.value || found.blueprint.default_engine,
        system_prompt: edPrompt || found.blueprint.system_prompt,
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

    $$('.filter-pill[data-filter]').forEach((btn) => {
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

    $('#btn-alerts-toggle')?.addEventListener('click', () => {
      state.alertsOpen = !state.alertsOpen;
      renderAlertsDrawer();
    });

    $('#btn-close-alerts')?.addEventListener('click', () => {
      state.alertsOpen = false;
      renderAlertsDrawer();
      $('#btn-alerts-toggle')?.focus();
    });

    $('#btn-clear-alerts')?.addEventListener('click', async (e) => {
      if (state.offlineMode) {
        state.alerts = [];
        renderAlertsDrawer();
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api('/api/alerts/clear', { method: 'POST', body: {} });
        if (res && res.ok) {
          state.alerts = [];
          renderAlertsDrawer();
          toast(`Cleared ${Number(res.cleared || 0)} transition alert(s)`);
        } else {
          toast(`Clear alerts failed: ${res?.message || res?.error || 'unavailable'}`);
        }
      } finally {
        btn.disabled = false;
      }
    });

    $('#alerts-drawer-list')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-alert-inspect]');
      if (!btn) return;
      state.selectedSessionId = btn.dataset.alertInspect;
      state.alertsOpen = false;
      clearRadarSearch();
      renderAlertsDrawer();
      switchTab('radar');
      setFilter('all');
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
      clearRadarSearch();
      setFilter('all');
    });

    $('#compaction-timeline-card')?.addEventListener('click', (e) => {
      const sessBtn = e.target.closest('[data-timeline-session]');
      if (sessBtn) {
        state.selectedSessionId = sessBtn.dataset.timelineSession;
        clearRadarSearch();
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
        $('[data-toggle-bp-edit]')?.focus({ preventScroll: true });
        return;
      }

      const briefBtn = e.target.closest('[data-copy-brief]');
      if (briefBtn) {
        const sid = briefBtn.dataset.copyBrief;
        briefBtn.disabled = true;
        try {
          let brief = null;
          if (state.offlineMode) {
            const v = (state.overview?.sessions || []).find((x) => x.session_id === sid);
            brief = v && buildOfflineHandoffBrief ? buildOfflineHandoffBrief(v, state.overview?.policy) : null;
          } else {
            brief = await api(`/api/handoff-brief/${encodeURIComponent(sid)}?format=json`);
            if (brief?.offline) {
              const v = (state.overview?.sessions || []).find((x) => x.session_id === sid);
              brief = v && buildOfflineHandoffBrief ? buildOfflineHandoffBrief(v, state.overview?.policy) : brief;
            }
          }
          if (brief && brief.ok && brief.markdown) {
            const ok = await copyTextSafe(brief.markdown);
            toast(ok
              ? `Copied sanitized Context Handoff Brief (${brief.urgency || 'NOMINAL'} · ${Number(brief.fill_pct || 0).toFixed(0)}% fill)`
              : 'Clipboard unavailable — run `zoth-autobot brief` in terminal');
          } else {
            toast(`Brief unavailable: ${brief?.message || brief?.error || 'session not found'}`);
          }
        } finally {
          briefBtn.disabled = false;
        }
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

      const labBtn = e.target.closest('[data-send-to-lab]');
      if (labBtn) {
        const sid = labBtn.dataset.sendToLab;
        const v = (state.overview?.sessions || []).find((x) => x.session_id === sid);
        if (v) {
          const domEnt = v.focus?.dominant_entity || '';
          const cleanTitle = String(v.title || '').replace(/(?:~\/|\/home\/[^/\s]+\/)NullAITech\/[a-z0-9._/-]*/gi, '').trim();
          const promptTxt = domEnt ? `${cleanTitle || 'Work on project'} in ~/NullAITech/${domEnt}`.trim() : (v.title || '');
          const fillVal = Math.max(2, Math.min(95, Math.round(Number(v.context_window?.fill_pct ?? 35))));
          const turnsVal = Math.max(1, Math.min(15, Number(v.telemetry?.turn_count ?? 4)));
          const mutsVal = Math.max(0, Math.min(12, Number(v.telemetry?.mutation_count ?? 0)));
          const errsVal = Math.max(0, Math.min(8, Number(v.telemetry?.error_count ?? 0)));
          const rtVal = ['agy', 'hermes', 'muse'].includes(v.runtime) ? v.runtime : 'agy';
          if ($('#sim-prompt')) $('#sim-prompt').value = promptTxt;
          if ($('#sim-runtime')) $('#sim-runtime').value = rtVal;
          if ($('#sim-prev-state')) $('#sim-prev-state').value = 'HOLD_OBSERVE';
          if ($('#sim-fill')) $('#sim-fill').value = String(fillVal);
          if ($('#sim-turns')) $('#sim-turns').value = String(turnsVal);
          if ($('#sim-muts')) $('#sim-muts').value = String(mutsVal);
          if ($('#sim-errs')) $('#sim-errs').value = String(errsVal);
          if ($('#sim-dwell')) $('#sim-dwell').value = '2';
          if ($('#sim-recurrence')) $('#sim-recurrence').value = String(Math.max(1, Math.min(5, Number(v.recurrence_count ?? 1))));
          if ($('#sim-subagent')) $('#sim-subagent').checked = Boolean(v.is_subagent);
          if ($('#sim-handoff')) $('#sim-handoff').checked = Boolean(v.handoff?.cross_agent);
          if ($('#sim-compacted')) $('#sim-compacted').checked = Number(v.context_window?.compaction_count || 0) > 0;
          syncSimLabels();
          switchTab('lab');
          await runSimulator();
          $('#btn-sim-sweep')?.click();
          toast(`Loaded ${domEnt || sid} into Calibration Lab`);
        }
        return;
      }

      const repBtn = e.target.closest('[data-replay-session]');
      if (repBtn) {
        const sid = repBtn.dataset.replaySession;
        if (state.replayOpenFor === sid) {
          state.replayOpenFor = null;
          renderInspector({ force: true });
          $(`[data-replay-session="${CSS.escape(sid)}"]`)?.focus({ preventScroll: true });
          return;
        }
        const box = $('#replay-drawer');
        if (!box) return;
        repBtn.disabled = true;
        try {
          let rep = null;
          if (state.offlineMode) {
            const v = (state.overview?.sessions || []).find((x) => x.session_id === sid);
            rep = v ? offlineReplayVerdict(v, state.overview?.policy) : null;
          } else {
            rep = await api(`/api/replay/${encodeURIComponent(sid)}`);
          }
          if (rep && rep.ok) {
            state.replayCache[sid] = rep;
            if (state.selectedSessionId === sid) {
              state.replayOpenFor = sid;
              const liveBox = $('#replay-drawer');
              const liveBtn = $(`[data-replay-session="${CSS.escape(sid)}"]`);
              if (liveBox) liveBox.innerHTML = renderReplayMarkup(rep);
              if (liveBtn) {
                liveBtn.textContent = '✕ Hide';
                liveBtn.setAttribute('aria-expanded', 'true');
              }
            }
          } else {
            const v = (state.overview?.sessions || []).find((x) => x.session_id === sid);
            if (rep?.offline && v) {
              const fb = offlineReplayVerdict(v, state.overview?.policy);
              state.replayCache[sid] = fb;
              state.replayOpenFor = sid;
              const liveBox = $('#replay-drawer');
              if (liveBox) liveBox.innerHTML = renderReplayMarkup(fb);
            } else {
              toast(`Replay failed: ${rep?.error || 'unavailable'}`);
            }
          }
        } finally {
          repBtn.disabled = false;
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
      if (state.offlineMode) {
        toast('Connect local daemon (127.0.0.1:8192) to consolidate fleet duplicates');
        return;
      }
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

    $('#sim-result')?.addEventListener('click', async (e) => {
      const btn = e.target.closest('#btn-sim-sweep');
      if (!btn) return;
      const box = $('#sim-sweep-box');
      if (!box) return;
      btn.disabled = true;
      try {
        const ovSpawn = Number($('#sim-ov-spawn')?.value || 70) / 100;
        const ovRescue = Number($('#sim-ov-rescue')?.value || 68) / 100;
        const simRt = $('#sim-runtime')?.value || 'agy';
        const payload = {
          prompt: ($('#sim-prompt')?.value || '').trim(),
          runtime: simRt,
          prev_decision: $('#sim-prev-state')?.value || 'HOLD_OBSERVE',
          context_fill_ratio: Number($('#sim-fill')?.value || 38) / 100,
          turn_count: Number($('#sim-turns')?.value || 5),
          mutation_count: Number($('#sim-muts')?.value || 4),
          error_count: Number($('#sim-errs')?.value || 1),
          dwell_ticks: Number($('#sim-dwell')?.value || 2),
          recurrence_count: Number($('#sim-recurrence')?.value || 1),
          compaction_count: Boolean($('#sim-compacted')?.checked) ? 1 : 0,
          is_subagent: Boolean($('#sim-subagent')?.checked),
          recent_spawns_in_hour: Number($('#sim-recent-spawns')?.value || 0),
          cross_agent_runtimes: Boolean($('#sim-handoff')?.checked) ? (simRt === 'muse' ? ['agy', 'muse'] : [simRt, 'muse']) : [],
          use_live_bots: $('#sim-live-bots') ? Boolean($('#sim-live-bots').checked) : false,
          policy_overrides: { spawn_threshold: ovSpawn, pre_compaction_fill: ovRescue },
        };
        let sw = state.offlineMode
          ? offlineSweepSensitivity(payload, state.overview?.policy)
          : await api('/api/simulate/sweep', { method: 'POST', body: payload });
        if (sw?.offline) sw = offlineSweepSensitivity(payload, state.overview?.policy);
        const liveSweepBox = $('#sim-sweep-box');
        if (sw && sw.ok && liveSweepBox) {
          liveSweepBox.innerHTML = renderSweepCurveMarkup(sw);
        } else if (!sw?.ok) {
          toast(`Sweep failed: ${sw?.error || 'unavailable'}`);
        }
      } finally {
        btn.disabled = false;
      }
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

    const POLICY_PRESETS = {
      strict: { spawn: 76, inc: 52, rescue: 72, share: 50, dwell: 3, budget: 3, label: 'Strict Anti-Bloat (0.76)' },
      balanced: { spawn: 70, inc: 46, rescue: 68, share: 45, dwell: 2, budget: 4, label: 'Balanced Equilibrium (0.70)' },
      proactive: { spawn: 64, inc: 42, rescue: 62, share: 40, dwell: 1, budget: 6, label: 'Proactive Rescue (0.64)' },
    };
    $$('[data-policy-preset]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const p = POLICY_PRESETS[btn.dataset.policyPreset];
        if (!p) return;
        markPolicyDirty();
        if ($('#pol-spawn')) { $('#pol-spawn').value = String(p.spawn); if ($('#pol-spawn-val')) $('#pol-spawn-val').textContent = (p.spawn / 100).toFixed(2); }
        if ($('#pol-inc')) { $('#pol-inc').value = String(p.inc); if ($('#pol-inc-val')) $('#pol-inc-val').textContent = (p.inc / 100).toFixed(2); }
        if ($('#pol-rescue')) { $('#pol-rescue').value = String(p.rescue); if ($('#pol-rescue-val')) $('#pol-rescue-val').textContent = `${p.rescue}%`; }
        if ($('#pol-share')) { $('#pol-share').value = String(p.share); if ($('#pol-share-val')) $('#pol-share-val').textContent = `${p.share}%`; }
        if ($('#pol-dwell')) $('#pol-dwell').value = String(p.dwell);
        if ($('#pol-budget')) $('#pol-budget').value = String(p.budget);
        toast(`Applied preset: ${p.label} — click Save Policy to commit`);
      });
    });

    $('#btn-backup-state')?.addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const bundle = state.offlineMode
          ? {
              ok: true,
              schema: 'zoth-autobot-state/v1',
              exported_at: new Date().toISOString(),
              policy: state.overview?.policy || {},
              calibration: state.overview?.calibration || {},
              snoozed_entities: state.overview?.snoozed_entities || {},
              local_bots: {},
            }
          : await api('/api/state/export');
        if (bundle && bundle.ok) {
          triggerDownload('zoth-autobot-state-backup.json', JSON.stringify(bundle, null, 2), 'application/json;charset=utf-8');
          toast('Exported portable governor state backup (.json)');
        } else {
          toast(`State backup failed: ${bundle?.message || bundle?.error || 'unavailable'}`);
        }
      } finally {
        btn.disabled = false;
      }
    });

    $('#btn-restore-state')?.addEventListener('click', () => {
      $('#restore-state-file')?.click();
    });

    $('#restore-state-file')?.addEventListener('change', async (e) => {
      const file = e.target.files?.[0];
      e.target.value = '';
      if (!file) return;
      const restoreBtn = $('#btn-restore-state');
      if (restoreBtn) restoreBtn.disabled = true;
      try {
        const text = await file.text();
        const parsed = JSON.parse(text);
        if (!parsed || typeof parsed !== 'object') throw new Error('Invalid JSON object');
        if (state.offlineMode) {
          if (parsed.policy && state.overview) {
            const p = parsed.policy;
            state.overview.policy = {
              ...state.overview.policy,
              ...p,
              ...clampPolicyThresholds(p),
            };
            state.policyDirty = false;
            renderKpis();
            renderPolicyAndLedger({ force: true });
            toast('Applied backup policy in offline preview mode');
          } else {
            toast('Connect local daemon (:8192) to restore full state backup');
          }
          return;
        }
        const res = await api('/api/state/import', { method: 'POST', body: { bundle: parsed, merge_bots: true } });
        if (res && res.ok) {
          state.policyDirty = false;
          toast(`State restored (${Number(res.bots_restored || 0)} bots, ${Number(res.snoozed_count || 0)} snoozes)`);
          await refreshAll(true);
          renderPolicyAndLedger({ force: true });
          await refreshCalibration();
        } else {
          toast(`Restore rejected: ${res?.message || res?.error || 'invalid bundle'}`);
        }
      } catch (err) {
        toast(`Invalid backup JSON: ${err?.message || 'parse error'}`);
      } finally {
        if (restoreBtn) restoreBtn.disabled = false;
      }
    });

    $('#session-search')?.addEventListener('input', (e) => {
      state.searchQuery = e.target.value || '';
      renderSessionList();
      renderInspector({ force: true });
    });

    $('#session-sort')?.addEventListener('change', (e) => {
      state.sortBy = e.target.value || 'default';
      renderSessionList();
      renderInspector({ force: true });
    });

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
          webhook_url: String($('#pol-webhook-url')?.value || '').trim(),
          webhook_min_severity: String($('#pol-webhook-severity')?.value || 'critical'),
          desktop_notifications: Boolean($('#pol-desktop-notify')?.checked),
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

    $('#btn-refresh-peers')?.addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        await refreshPeers(true);
      } finally {
        btn.disabled = false;
      }
    });

    $('#btn-probe-peer')?.addEventListener('click', async (e) => {
      const urlVal = String($('#peer-url-input')?.value || '').trim();
      if (state.offlineMode) {
        toast('Peer probing requires the local :8192 daemon');
        return;
      }
      if (!urlVal) {
        toast('Enter a loopback, LAN, or Tailscale peer URL first');
        $('#peer-url-input')?.focus();
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api('/api/peers/probe', { method: 'POST', body: { peer_url: urlVal } });
        if (res.ok && res.node) {
          toast(`Peer reachable: v${res.node.version} · ${res.node.sessions} windows (${res.node.latency_ms}ms)`);
        } else {
          toast(`Peer probe failed: ${res.message || res.node?.error || res.error || 'unreachable'}`);
        }
      } finally {
        btn.disabled = false;
      }
    });

    $('#peer-add-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (state.offlineMode) {
        toast('Adding remote peers requires the local :8192 daemon');
        return;
      }
      const inp = $('#peer-url-input');
      const urlVal = String(inp?.value || '').trim();
      if (!urlVal) {
        toast('Enter a loopback, LAN, or Tailscale peer URL first');
        inp?.focus();
        return;
      }
      const submitBtn = e.currentTarget.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const existing = Array.isArray(state.overview?.policy?.peer_urls) ? [...state.overview.policy.peer_urls] : [];
        if (!existing.includes(urlVal)) existing.push(urlVal);
        const res = await api('/api/policy', { method: 'POST', body: { peer_urls: existing } });
        if (res.ok) {
          if (inp) inp.value = '';
          toast('Sovereign peer added');
          await refreshAll(false);
          await refreshPeers(true);
        } else {
          toast(`Peer rejected: ${res.message || res.error}`);
        }
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });

    $('#peer-fleet-grid')?.addEventListener('click', async (e) => {
      const rmBtn = e.target.closest('[data-remove-peer]');
      if (!rmBtn || state.offlineMode) return;
      const targetUrl = rmBtn.dataset.removePeer;
      rmBtn.disabled = true;
      try {
        const existing = Array.isArray(state.overview?.policy?.peer_urls) ? state.overview.policy.peer_urls : [];
        const next = existing.filter((u) => u !== targetUrl);
        const res = await api('/api/policy', { method: 'POST', body: { peer_urls: next } });
        if (res.ok) {
          toast('Peer removed from fleet');
          await refreshAll(false);
          await refreshPeers(true);
        } else {
          toast(`Remove peer failed: ${res.message || res.error}`);
        }
      } finally {
        rmBtn.disabled = false;
      }
    });

    $('#btn-test-webhook')?.addEventListener('click', async (e) => {
      const urlVal = String($('#pol-webhook-url')?.value || '').trim();
      if (state.offlineMode) {
        toast('Webhook probes require the local :8192 daemon (blocked in static browser preview)');
        return;
      }
      if (!urlVal) {
        toast('Enter a loopback, RFC-1918 LAN, or *.ts.net webhook URL first');
        $('#pol-webhook-url')?.focus();
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api('/api/alerts/test-webhook', { method: 'POST', body: { webhook_url: urlVal } });
        if (res.ok) {
          toast(`Webhook delivered (HTTP ${res.status}, ${res.latency_ms}ms${res.signed ? ', HMAC signed' : ''})`);
        } else {
          toast(`Webhook rejected/failed: ${res.message || res.error || `HTTP ${res.status}`}`);
        }
      } finally {
        btn.disabled = false;
      }
    });

    $('#btn-reset-calibration')?.addEventListener('click', async (e) => {
      if (state.offlineMode) {
        if (state.overview) {
          state.overview.policy = {
            mode: 'copilot',
            spawn_threshold: 0.70,
            incubate_threshold: 0.46,
            release_threshold: 0.38,
            pre_compaction_fill: 0.68,
            min_dominant_share: 0.45,
            min_dwell_ticks: 2,
            max_spawns_per_hour: 4,
            cooldown_sec: 180,
            suppress_subagent_spawns: true,
            sync_to_bot_os: true,
            webhook_url: '',
            webhook_min_severity: 'critical',
            desktop_notifications: false,
          };
        }
        state.policyDirty = false;
        renderKpis();
        renderPolicyAndLedger({ force: true });
        toast('Preview thresholds reset to equilibrium defaults');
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

    $('#snooze-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (state.offlineMode) {
        toast('Connect local daemon (127.0.0.1:8192) to manage entity snoozes');
        return;
      }
      const inp = $('#snooze-entity-input');
      const dur = $('#snooze-duration-select');
      const entity = (inp?.value || '').trim();
      if (!entity) {
        toast('Enter a project slug to snooze');
        return;
      }
      const mins = Number(dur?.value || 120);
      const submitBtn = e.currentTarget.querySelector('button[type="submit"]');
      if (submitBtn) submitBtn.disabled = true;
      try {
        const res = await api('/api/feedback', {
          method: 'POST',
          body: { feedback_type: 'snooze', entity, snooze_minutes: mins },
        });
        if (res.ok) {
          if (inp) inp.value = '';
          toast(`Snoozed '${entity}' for ${Math.round(mins / 60)}h`);
          await refreshAll(true);
        } else {
          toast(`Snooze failed: ${res.message || res.error}`);
        }
      } finally {
        if (submitBtn) submitBtn.disabled = false;
      }
    });

    $('#ledger-filter-bar')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-ledger-filter]');
      if (!btn) return;
      state.ledgerFilter = btn.dataset.ledgerFilter || 'all';
      $$('#ledger-filter-bar .filter-pill').forEach((c) => {
        const active = c === btn;
        c.classList.toggle('is-active', active);
        c.setAttribute('aria-pressed', active ? 'true' : 'false');
      });
      renderPolicyAndLedger();
    });

    $('#btn-export-ledger-csv')?.addEventListener('click', () => {
      const items = state.overview?.ledger || [];
      triggerDownload('zoth-autobot-ledger.csv', renderLedgerCsv(items), 'text/csv;charset=utf-8');
      toast(`Exported ${items.length} ledger event(s) as CSV`);
    });

    $('#btn-export-ledger-json')?.addEventListener('click', () => {
      const items = state.overview?.ledger || [];
      triggerDownload('zoth-autobot-ledger.json', JSON.stringify({ ok: true, count: items.length, entries: items }, null, 2), 'application/json;charset=utf-8');
      toast(`Exported ${items.length} ledger event(s) as JSON`);
    });

    $('#btn-run-doctor')?.addEventListener('click', async (e) => {
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const ok = await runDoctorCheck();
        if (ok && state.doctor) toast(`Doctor: ${state.doctor.status} (${state.doctor.passed}/${state.doctor.total} passed)`);
      } finally {
        btn.disabled = false;
      }
    });

    $('#snooze-block')?.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-unsnooze]');
      if (!btn) return;
      if (state.offlineMode) {
        toast('Connect local daemon (127.0.0.1:8192) to manage entity snoozes');
        return;
      }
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

    /* v4.0.0 & v4.1.0 — Bot Fleet Studio, Scalable Controls, Dossier Brain, Media Lightbox, Trash, Builder, Auto-Router & Backfill */
    $$('.studio-subtab').forEach((btn) => {
      btn.addEventListener('click', () => switchStudioView(btn.dataset.studioView));
    });

    $('#btn-open-builder')?.addEventListener('click', () => {
      switchStudioView('builder');
      $('#bb-name')?.focus();
    });

    $('#btn-import-bot')?.addEventListener('click', () => {
      $('#import-bot-file')?.click();
    });

    $('#import-bot-file')?.addEventListener('change', async (e) => {
      const file = e.target.files?.[0];
      e.target.value = '';
      if (!file) return;
      const importBtn = $('#btn-import-bot');
      if (importBtn) importBtn.disabled = true;
      try {
        const text = await file.text();
        const parsed = JSON.parse(text);
        if (!parsed || typeof parsed !== 'object') throw new Error('Invalid JSON object');

        const applyOfflineImport = () => {
          const raw = (parsed.bot && typeof parsed.bot === 'object') ? parsed.bot : parsed;
          const name = String(raw.name || raw.id || '').trim();
          if (!name) throw new Error('Bot bundle missing name or id');
          const id = safeToken(String(raw.id || name.toLowerCase().replace(/\s+/g, '-')), 'imported-bot');
          const rec = {
            ...raw,
            id,
            name,
            memory_tag: raw.memory_tag || `bot:${id}`,
            default_engine: ['agy', 'hermes', 'muse'].includes(raw.default_engine) ? raw.default_engine : 'agy',
            pinned_memories: Array.isArray(raw.pinned_memories) ? raw.pinned_memories : [],
            guardrails: Array.isArray(raw.guardrails) ? raw.guardrails : [],
            verified_commands: Array.isArray(raw.verified_commands) ? raw.verified_commands : [],
            keywords: Array.isArray(raw.keywords) ? raw.keywords : [id],
            updated_at: new Date().toISOString(),
            source: raw.source || 'imported-preview',
          };
          if (state.overview) {
            state.overview.bots = [rec, ...(state.overview.bots || []).filter((x) => x.id !== id)];
            state.overview.bot_activity = [
              { id: `ba_${Date.now()}`, ts: new Date().toISOString(), action: 'MADE', bot_id: id, bot_name: name, runtime: rec.default_engine, detail: 'Imported bot JSON bundle (preview)' },
              ...(state.overview.bot_activity || []),
            ];
          }
          switchStudioView('active');
          renderBotStudio();
          loadBotDossier(id, { edit: false });
          toast(`Imported bot '${name}' (preview)`);
        };

        if (state.offlineMode) {
          applyOfflineImport();
          return;
        }
        const res = await api('/api/bots/import', { method: 'POST', body: { bundle: parsed } });
        if (res?.offline) {
          applyOfflineImport();
          return;
        }
        if (res && res.ok) {
          const importedBot = res.bot || {};
          toast(`Imported bot '${importedBot.name || importedBot.id || 'bot'}'${res.synced_to_bot_os ? ' & synced :8190' : ''}`);
          switchStudioView('active');
          await refreshAll(true);
          if (importedBot.id) await loadBotDossier(importedBot.id, { edit: false });
        } else {
          toast(`Import rejected: ${res?.message || res?.error || 'invalid bot bundle'}`);
        }
      } catch (err) {
        toast(`Invalid bot JSON: ${err?.message || 'parse error'}`);
      } finally {
        if (importBtn) importBtn.disabled = false;
      }
    });

    $('#bot-search')?.addEventListener('input', (e) => {
      state.botSearch = e.target.value || '';
      state.botVisibleCount = defaultBotPageSize();
      renderBotStudio();
    });

    $('#bot-engine-filter')?.addEventListener('change', (e) => {
      state.botEngineFilter = e.target.value || 'all';
      state.botVisibleCount = defaultBotPageSize();
      renderBotStudio();
    });

    $('#bot-archetype-filter')?.addEventListener('change', (e) => {
      state.botArchetypeFilter = e.target.value || 'all';
      state.botVisibleCount = defaultBotPageSize();
      renderBotStudio();
    });

    $('#bot-sort')?.addEventListener('change', (e) => {
      state.botSort = e.target.value || 'active';
      state.botVisibleCount = defaultBotPageSize();
      renderBotStudio();
    });

    $$('[data-bot-view]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const mode = btn.dataset.botView === 'table' ? 'table' : 'cards';
        if (state.botViewMode === mode) return;
        state.botViewMode = mode;
        state.botVisibleCount = defaultBotPageSize();
        renderBotStudio();
      });
    });

    $('#fleet-pagination')?.addEventListener('click', (e) => {
      if (e.target.closest('#btn-bots-load-more')) {
        state.botVisibleCount = Number(state.botVisibleCount || defaultBotPageSize()) + defaultBotPageSize();
        renderBotStudio();
        return;
      }
      if (e.target.closest('#btn-bots-show-all')) {
        state.botVisibleCount = Math.max(1000, (state.overview?.bots || []).length);
        renderBotStudio();
        return;
      }
      if (e.target.closest('#btn-bots-collapse')) {
        state.botVisibleCount = defaultBotPageSize();
        renderBotStudio();
      }
    });

    $('#activity-filter-bar')?.addEventListener('click', (e) => {
      const btn = e.target.closest('[data-activity-filter]');
      if (!btn) return;
      state.activityFilter = btn.dataset.activityFilter || 'all';
      $$('#activity-filter-bar .filter-pill').forEach((c) => {
        const on = c === btn;
        c.classList.toggle('is-active', on);
        c.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      renderBotActivity();
    });

    $('#bot-fleet-studio-card')?.addEventListener('click', async (e) => {
      const inspBtn = e.target.closest('[data-inspect-bot]');
      if (inspBtn) {
        await loadBotDossier(inspBtn.dataset.inspectBot, { edit: false });
        return;
      }
      const editBtn = e.target.closest('[data-edit-bot]');
      if (editBtn) {
        const bid = editBtn.dataset.editBot;
        const alreadyOpen = state.selectedBotId === bid && state.editingBotId === bid;
        state.cloningBotId = null;
        await loadBotDossier(bid, { edit: !alreadyOpen });
        return;
      }
      const cloneToggleBtn = e.target.closest('[data-dossier-clone]');
      if (cloneToggleBtn) {
        const bid = cloneToggleBtn.dataset.dossierClone;
        state.editingBotId = null;
        state.cloningBotId = state.cloningBotId === bid ? null : bid;
        renderBotDossier({ force: true });
        if (state.cloningBotId) $('#bc-name')?.focus();
        return;
      }
      if (e.target.closest('#btn-cancel-bot-clone')) {
        state.cloningBotId = null;
        renderBotDossier({ force: true });
        return;
      }
      if (e.target.closest('#btn-close-dossier')) {
        state.selectedBotId = null;
        state.botDossier = null;
        state.editingBotId = null;
        state.cloningBotId = null;
        state.dossierMediaFilter = 'all';
        renderBotStudio();
        return;
      }
      if (e.target.closest('#btn-cancel-bot-edit')) {
        state.editingBotId = null;
        renderBotDossier({ force: true });
        return;
      }
      const copyCtxBtn = e.target.closest('[data-dossier-copy-context]');
      if (copyCtxBtn) {
        const bot = state.botDossier?.bot || (state.overview?.bots || []).find((x) => x.id === copyCtxBtn.dataset.dossierCopyContext);
        if (bot) {
          const ctxText = state.botDossier?.injectable_context || (buildOfflineBotContext ? buildOfflineBotContext(bot) : '');
          const ok = await copyTextSafe(ctxText);
          toast(ok ? `Copied <ZOTH_AUTOBOT_ACTIVE_BOT> context for '${bot.name || bot.id}'` : 'Clipboard unavailable — copy context from Bot Brain');
        }
        return;
      }
      const expMdBtn = e.target.closest('[data-dossier-export-md]');
      if (expMdBtn) {
        const bid = expMdBtn.dataset.dossierExportMd;
        const bot = state.botDossier?.bot || (state.overview?.bots || []).find((x) => x.id === bid);
        const slug = safeToken(bid, 'bot');
        expMdBtn.disabled = true;
        try {
          let mdText = '';
          if (!state.offlineMode) {
            const resp = await fetchTextSafe(`/api/bots/${encodeURIComponent(bid)}/export?format=md`);
            if (resp.ok && resp.text) mdText = resp.text;
          }
          if (!mdText && bot) {
            mdText = buildOfflineBotMarkdown ? buildOfflineBotMarkdown(bot) : renderBlueprintMarkdownClient(bot);
          }
          if (mdText) {
            triggerDownload(`${slug}-bot.md`, mdText, 'text/markdown;charset=utf-8');
            toast(`Exported Markdown card for '${bot?.name || bid}'`);
          } else {
            toast('Unable to export bot Markdown');
          }
        } finally {
          expMdBtn.disabled = false;
        }
        return;
      }
      const expJsonBtn = e.target.closest('[data-dossier-export-json]');
      if (expJsonBtn) {
        const bid = expJsonBtn.dataset.dossierExportJson;
        const bot = state.botDossier?.bot || (state.overview?.bots || []).find((x) => x.id === bid);
        const slug = safeToken(bid, 'bot');
        expJsonBtn.disabled = true;
        try {
          let bundle = null;
          if (!state.offlineMode) {
            const resp = await api(`/api/bots/${encodeURIComponent(bid)}/export?format=json`);
            if (resp && resp.ok !== false && !resp.offline) bundle = resp;
          }
          if (!bundle && bot) {
            bundle = {
              ok: true,
              schema: 'zoth-autobot-bot/v1',
              version: '4.3.0',
              exported_at: new Date().toISOString(),
              bot,
            };
          }
          if (bundle) {
            triggerDownload(`${slug}-bot.json`, JSON.stringify(bundle, null, 2), 'application/json;charset=utf-8');
            toast(`Exported JSON bundle for '${bot?.name || bid}'`);
          } else {
            toast('Unable to export bot JSON');
          }
        } finally {
          expJsonBtn.disabled = false;
        }
        return;
      }
      const copyCmdBtn = e.target.closest('[data-copy-cmd]');
      if (copyCmdBtn) {
        const cmd = copyCmdBtn.dataset.copyCmd || '';
        if (cmd) {
          const ok = await copyTextSafe(cmd);
          toast(ok ? `Copied command: ${cmd}` : cmd);
        }
        return;
      }
      const mediaFilterBtn = e.target.closest('[data-media-filter]');
      if (mediaFilterBtn) {
        state.dossierMediaFilter = mediaFilterBtn.dataset.mediaFilter || 'all';
        renderBotDossier({ force: true });
        return;
      }
      const mediaBtn = e.target.closest('[data-media-url]');
      if (mediaBtn) {
        openMediaLightbox(mediaBtn.dataset.mediaUrl, mediaBtn.dataset.mediaName, mediaBtn.dataset.mediaKind);
        return;
      }
      const emptyTrashBtn = e.target.closest('#btn-empty-trash');
      if (emptyTrashBtn) {
        const deletedList = state.overview?.deleted_bots || [];
        if (!deletedList.length) return;
        const count = deletedList.length;
        if (state.offlineMode) {
          state.overview.deleted_bots = [];
          renderBotStudio();
          toast(`Emptied ${count} bot${count === 1 ? '' : 's'} from Trash (preview)`);
          return;
        }
        emptyTrashBtn.disabled = true;
        try {
          const res = await api('/api/bots/trash/empty', { method: 'POST', body: {} });
          if (res?.offline) {
            state.overview.deleted_bots = [];
            renderBotStudio();
            toast(`Emptied ${count} bot${count === 1 ? '' : 's'} from Trash (preview)`);
          } else if (res && res.ok) {
            const purged = Number(res.purged_count ?? res.emptied_count ?? res.deleted_count ?? count);
            toast(`Emptied ${purged} bot${purged === 1 ? '' : 's'} from Trash`);
            await refreshAll(true);
          } else {
            toast(`Empty Trash failed: ${res?.error || res?.message || 'unknown error'}`);
          }
        } finally {
          renderDeletedBots();
        }
        return;
      }
      const delBtn = e.target.closest('[data-delete-bot]');
      if (delBtn) {
        const bid = delBtn.dataset.deleteBot;
        const bName = delBtn.dataset.botName || bid;
        if (state.offlineMode) {
          if (state.overview) {
            const idx = (state.overview.bots || []).findIndex((x) => x.id === bid);
            if (idx >= 0) {
              const [rem] = state.overview.bots.splice(idx, 1);
              state.overview.deleted_bots = [{ ...rem, deleted_at: new Date().toISOString() }, ...(state.overview.deleted_bots || [])];
              state.overview.bot_activity = [{ id: `ba_${Date.now()}`, ts: new Date().toISOString(), action: 'DELETED', bot_id: bid, bot_name: bName, detail: 'Moved to Trash (preview)' }, ...(state.overview.bot_activity || [])];
              if (state.selectedBotId === bid) { state.selectedBotId = null; state.botDossier = null; }
              renderBotStudio();
              toast(`Moved '${bName}' to Trash (preview)`);
            }
          }
          return;
        }
        delBtn.disabled = true;
        try {
          const res = await api(`/api/bots/${encodeURIComponent(bid)}/delete`, { method: 'POST', body: { reason: 'Deleted from Bot Fleet Studio' } });
          if (res && res.ok) {
            if (state.selectedBotId === bid) { state.selectedBotId = null; state.botDossier = null; }
            toast(`Moved '${bName}' to Trash (1-click restore available)`);
            await refreshAll(true);
          } else {
            toast(`Delete failed: ${res?.error || 'unknown error'}`);
          }
        } finally {
          delBtn.disabled = false;
        }
        return;
      }
      const resBtn = e.target.closest('[data-restore-bot]');
      if (resBtn) {
        const bid = resBtn.dataset.restoreBot;
        if (state.offlineMode) {
          const idx = (state.overview?.deleted_bots || []).findIndex((x) => x.id === bid);
          if (idx >= 0) {
            const [rec] = state.overview.deleted_bots.splice(idx, 1);
            state.overview.bots.unshift(rec);
            renderBotStudio();
            toast(`Restored '${rec.name || bid}' (preview)`);
          }
          return;
        }
        resBtn.disabled = true;
        try {
          const res = await api(`/api/bots/${encodeURIComponent(bid)}/restore`, { method: 'POST', body: {} });
          if (res && res.ok) {
            toast(`Restored '${res.bot?.name || bid}'${res.synced_to_bot_os ? ' & synced to :8190' : ''}`);
            await refreshAll(true);
          } else {
            toast(`Restore failed: ${res?.error || 'unknown error'}`);
          }
        } finally {
          resBtn.disabled = false;
        }
        return;
      }
      const purgeBtn = e.target.closest('[data-purge-bot]');
      if (purgeBtn) {
        const bid = purgeBtn.dataset.purgeBot;
        if (state.offlineMode) {
          state.overview.deleted_bots = (state.overview.deleted_bots || []).filter((x) => x.id !== bid);
          renderBotStudio();
          toast(`Purged '${bid}' (preview)`);
          return;
        }
        purgeBtn.disabled = true;
        try {
          const res = await api(`/api/bots/${encodeURIComponent(bid)}/delete`, { method: 'POST', body: { hard_delete: true } });
          if (res && res.ok) {
            toast(`Permanently purged '${bid}' from Trash`);
            await refreshAll(true);
          } else {
            toast(`Purge failed: ${res?.error || 'unknown error'}`);
          }
        } finally {
          purgeBtn.disabled = false;
        }
      }
    });

    $('#bot-fleet-studio-card')?.addEventListener('submit', async (e) => {
      const cloneForm = e.target.closest('#bot-clone-form');
      if (cloneForm) {
        e.preventDefault();
        const bid = cloneForm.dataset.cloneBotId;
        const newName = ($('#bc-name')?.value || '').trim();
        const newPath = ($('#bc-path')?.value || '').trim();
        if (!newName) {
          toast('New bot name is required');
          return;
        }
        const applyOfflineClone = () => {
          const src = state.botDossier?.bot || (state.overview?.bots || []).find((x) => x.id === bid);
          if (!src || !state.overview) return;
          const baseSlug = safeToken(newName.toLowerCase().replace(/\s+/g, '-'), `${bid}-copy`);
          let newId = baseSlug;
          let suffix = 2;
          while ((state.overview.bots || []).some((x) => x.id === newId)) {
            newId = `${baseSlug}-${suffix++}`;
          }
          const cloned = {
            ...src,
            id: newId,
            name: newName,
            project_path: newPath || src.project_path || '',
            memory_tag: `bot:${newId}`,
            route_count: 0,
            updated_at: new Date().toISOString(),
            source: 'cloned-preview',
          };
          state.overview.bots.unshift(cloned);
          state.overview.bot_activity = [
            { id: `ba_${Date.now()}`, ts: new Date().toISOString(), action: 'MADE', bot_id: newId, bot_name: newName, runtime: cloned.default_engine || 'agy', detail: `Cloned from '${src.name || bid}' (preview)` },
            ...(state.overview.bot_activity || []),
          ];
          state.cloningBotId = null;
          renderBotStudio();
          loadBotDossier(newId, { edit: false });
          toast(`Cloned '${src.name || bid}' → '${newName}' (preview)`);
        };
        if (state.offlineMode) {
          applyOfflineClone();
          return;
        }
        const btn = cloneForm.querySelector('button[type="submit"]');
        if (btn) btn.disabled = true;
        try {
          const res = await api(`/api/bots/${encodeURIComponent(bid)}/clone`, {
            method: 'POST',
            body: { name: newName, project_path: newPath },
          });
          if (res?.offline) {
            applyOfflineClone();
          } else if (res && res.ok) {
            state.cloningBotId = null;
            toast(`Cloned bot → '${res.bot?.name || newName}'${res.synced_to_bot_os ? ' & synced :8190' : ''}`);
            await refreshAll(true);
            if (res.bot?.id) await loadBotDossier(res.bot.id, { edit: false });
          } else {
            toast(`Clone failed: ${res?.error || res?.message || 'unknown error'}`);
          }
        } finally {
          if (btn) btn.disabled = false;
        }
        return;
      }

      const editForm = e.target.closest('#bot-edit-form');
      if (!editForm) return;
      e.preventDefault();
      const bid = editForm.dataset.editBotId;
      const patch = {
        name: ($('#be-name')?.value || '').trim(),
        tagline: ($('#be-tagline')?.value || '').trim(),
        project_path: ($('#be-path')?.value || '').trim(),
        domain: ($('#be-domain')?.value || '').trim(),
        default_engine: $('#be-engine')?.value || 'agy',
        default_model: ($('#be-model')?.value || '').trim(),
        keywords: ($('#be-keywords')?.value || '').trim(),
        system_prompt: ($('#be-prompt')?.value || '').trim(),
        pinned_memories: ($('#be-memories')?.value || '').trim(),
        guardrails: ($('#be-guardrails')?.value || '').trim(),
        verified_commands: ($('#be-commands')?.value || '').trim(),
      };
      if (state.offlineMode) {
        const b = (state.overview?.bots || []).find((x) => x.id === bid);
        if (b) {
          Object.assign(b, {
            ...patch,
            keywords: patch.keywords ? patch.keywords.split(',').map((s) => s.trim()).filter(Boolean) : [],
            pinned_memories: patch.pinned_memories ? patch.pinned_memories.split('\n').map((s) => s.trim()).filter(Boolean) : [],
            guardrails: patch.guardrails ? patch.guardrails.split('\n').map((s) => s.trim()).filter(Boolean) : [],
            verified_commands: patch.verified_commands ? patch.verified_commands.split('\n').map((s) => s.trim()).filter(Boolean) : [],
            updated_at: new Date().toISOString(),
          });
          if (state.botDossier && state.botDossier.bot?.id === bid) {
            state.botDossier.bot = b;
          }
        }
        state.editingBotId = null;
        renderBotStudio();
        renderBotDossier({ force: true });
        toast(`Updated '${patch.name || bid}' (preview)`);
        return;
      }
      const res = await api(`/api/bots/${encodeURIComponent(bid)}/update`, { method: 'POST', body: patch });
      if (res && res.ok) {
        state.editingBotId = null;
        toast(`Updated '${res.bot?.name || bid}'${res.synced_to_bot_os ? ' & synced :8190' : ''}`);
        await refreshAll(true);
        await loadBotDossier(bid, { edit: false });
      } else {
        toast(`Update failed: ${res?.error || res?.message || 'unknown error'}`);
      }
    });

    $('#bb-workspace-select')?.addEventListener('change', (e) => {
      const val = e.target.value;
      if (val && $('#bb-workspace-path')) {
        $('#bb-workspace-path').value = val;
        const w = state.workspaces.find((x) => x.path === val);
        if (w) {
          if ($('#bb-name') && !$('#bb-name').value.trim()) {
            $('#bb-name').value = w.name.replace(/[-_]+/g, ' ').replace(/\b\w/g, (m) => m.toUpperCase());
          }
          if ($('#bb-keywords') && !$('#bb-keywords').value.trim()) {
            $('#bb-keywords').value = [w.name, ...(w.manifests || [])].join(', ');
          }
        }
      }
    });

    $('#bb-archetype')?.addEventListener('change', (e) => {
      const arch = (state.overview?.archetypes || OFFLINE_ARCHETYPES || []).find((a) => a.id === e.target.value);
      if (arch) {
        if ($('#bb-engine')) $('#bb-engine').value = arch.engine || 'agy';
        if ($('#bb-model')) $('#bb-model').value = arch.model || 'gemini-4-neon-high';
        if ($('#bb-tagline') && !$('#bb-tagline').value.trim()) $('#bb-tagline').value = arch.label;
      }
    });

    $('#btn-bb-harvest')?.addEventListener('click', async (e) => {
      const ws = ($('#bb-workspace-path')?.value || $('#bb-workspace-select')?.value || '').trim();
      if (!ws) {
        toast('Select a local workspace or enter a path first');
        return;
      }
      const btn = e.currentTarget;
      const prevTxt = btn.textContent;
      btn.disabled = true;
      btn.textContent = 'Inspecting…';
      try {
        let info = null;
        if (!state.offlineMode) {
          const res = await api(`/api/workspaces/inspect?path=${encodeURIComponent(ws)}`);
          if (res && res.ok) {
            info = res;
          }
        }
        if (!info) {
          info = offlineInspectWorkspace ? offlineInspectWorkspace(ws, state.workspaces) : null;
        }
        if (!info) {
          toast(`Could not inspect workspace ${ws}`);
          return;
        }
        if ($('#bb-name') && info.suggested_name) $('#bb-name').value = info.suggested_name;
        if ($('#bb-archetype') && info.recommended_archetype_id) {
          const archSel = $('#bb-archetype');
          if (Array.from(archSel.options).some((o) => o.value === info.recommended_archetype_id)) {
            archSel.value = info.recommended_archetype_id;
          }
        }
        if ($('#bb-engine') && ['agy', 'hermes', 'muse'].includes(info.recommended_engine)) {
          $('#bb-engine').value = info.recommended_engine;
        }
        if ($('#bb-model') && info.recommended_model) $('#bb-model').value = info.recommended_model;
        if ($('#bb-tagline') && info.suggested_tagline) $('#bb-tagline').value = info.suggested_tagline;
        if ($('#bb-keywords') && Array.isArray(info.suggested_keywords)) {
          $('#bb-keywords').value = info.suggested_keywords.join(', ');
        }
        if ($('#bb-commands') && Array.isArray(info.inferred_commands)) {
          $('#bb-commands').value = info.inferred_commands.join('\n');
        }
        if ($('#bb-memories') && Array.isArray(info.starter_memories)) {
          $('#bb-memories').value = info.starter_memories.join('\n');
        }
        const branchTxt = info.branch ? `branch ${info.branch}` : 'local repo';
        const stackTxt = Array.isArray(info.manifests) && info.manifests.length
          ? info.manifests.slice(0, 3).join(', ')
          : 'inferred stack';
        toast(`Auto-filled from ${info.slug || ws} (${branchTxt} · ${stackTxt}${info.offline ? ' · preview' : ''})`);
      } finally {
        btn.disabled = false;
        btn.textContent = prevTxt;
      }
    });

    $('#bot-builder-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const spec = {
        name: ($('#bb-name')?.value || '').trim(),
        archetype: $('#bb-archetype')?.value || 'systems_daemon',
        archetype_id: $('#bb-archetype')?.value || 'systems_daemon',
        default_engine: $('#bb-engine')?.value || 'agy',
        default_model: ($('#bb-model')?.value || '').trim(),
        tagline: ($('#bb-tagline')?.value || '').trim(),
        domain: ($('#bb-domain')?.value || '').trim(),
        project_path: ($('#bb-workspace-path')?.value || '').trim(),
        keywords: ($('#bb-keywords')?.value || '').trim(),
        system_prompt: ($('#bb-prompt')?.value || '').trim(),
        pinned_memories: ($('#bb-memories')?.value || '').trim(),
        guardrails: ($('#bb-guardrails')?.value || '').trim(),
        verified_commands: ($('#bb-commands')?.value || '').trim(),
        sync_to_bot_os: Boolean($('#bb-sync')?.checked),
      };
      if (!spec.name) {
        toast('Bot name is required');
        return;
      }
      if (state.offlineMode) {
        const id = safeToken(spec.name.toLowerCase().replace(/\s+/g, '-'), 'custom-bot');
        const rec = {
          ...spec,
          id,
          memory_tag: `bot:${id}`,
          source: 'preview-builder',
          pinned_memories: spec.pinned_memories ? spec.pinned_memories.split('\n').filter(Boolean) : [],
          keywords: spec.keywords ? spec.keywords.split(',').map((s) => s.trim()).filter(Boolean) : [id],
          updated_at: new Date().toISOString(),
        };
        state.overview.bots.unshift(rec);
        state.overview.bot_activity.unshift({ id: `ba_${Date.now()}`, ts: new Date().toISOString(), action: 'MADE', bot_id: id, bot_name: spec.name, runtime: spec.default_engine, detail: 'Built in Custom Bot Builder (preview)' });
        e.currentTarget.reset();
        switchStudioView('active');
        renderBotStudio();
        toast(`Forged custom bot '${spec.name}' (preview)`);
        return;
      }
      const btn = e.currentTarget.querySelector('button[type="submit"]');
      if (btn) btn.disabled = true;
      try {
        const res = await api('/api/bots/create', { method: 'POST', body: spec });
        if (res && res.ok) {
          e.currentTarget.reset();
          toast(`Forged custom bot '${res.bot?.name || spec.name}'${res.synced_to_bot_os ? ' & synced to :8190' : ''}`);
          await refreshAll(true);
          if (res.bot?.id) await loadBotDossier(res.bot.id, { edit: false });
        } else {
          toast(`Bot build failed: ${res?.error || res?.message || 'unknown error'}`);
        }
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    $('#btn-install-integrations')?.addEventListener('click', async (e) => {
      if (state.offlineMode) {
        toast('Connect local daemon (127.0.0.1:8192) to install AGY/Hermes/Muse integrations');
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      try {
        const res = await api('/api/integrations/install', { method: 'POST', body: { runtimes: ['agy', 'hermes', 'muse'] } });
        if (res && res.ok) {
          toast(`Synced native AutoBot MCP + skills across AGY, Hermes & Muse (${res.status?.ready_count || 3}/3 ready)`);
          await refreshAll(true);
        } else {
          toast(`Integration sync failed: ${res?.error || 'unknown error'}`);
        }
      } finally {
        btn.disabled = false;
      }
    });

    const ROUTE_PRESETS = {
      autobot: {
        runtime: 'agy',
        workspace: '~/NullAITech/zoth-autobot',
        prompt: 'Fix SSE reconnect and Bot Studio export endpoints in server.py',
      },
      vr: {
        runtime: 'muse',
        workspace: '~/NullAITech/emberfall-vr',
        prompt: 'Compile Unity Meta Quest OpenXR haptics and GLSL shaders with 60fps benchmarks',
      },
      qa: {
        runtime: 'hermes',
        workspace: '',
        prompt: 'How do I sort a Python dictionary by value without mutating the original?',
      },
    };

    $$('[data-route-preset]').forEach((btn) => {
      btn.addEventListener('click', () => {
        const p = ROUTE_PRESETS[btn.dataset.routePreset];
        if (!p) return;
        if ($('#rt-runtime')) $('#rt-runtime').value = p.runtime;
        if ($('#rt-workspace')) $('#rt-workspace').value = p.workspace;
        if ($('#rt-prompt')) $('#rt-prompt').value = p.prompt;
        $('#route-test-form')?.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }));
      });
    });

    $('#route-test-form')?.addEventListener('submit', async (e) => {
      e.preventDefault();
      const rt = $('#rt-runtime')?.value || 'agy';
      const ws = ($('#rt-workspace')?.value || '').trim();
      const prompt = ($('#rt-prompt')?.value || '').trim();
      if (!prompt && !ws) {
        toast('Enter a workspace path or task prompt to test auto-routing');
        return;
      }
      let res;
      if (state.offlineMode) {
        res = offlineRoutePrompt(prompt, ws, rt, state.overview?.bots || []);
      } else {
        res = await api('/api/route', { method: 'POST', body: { prompt, workspace_path: ws, runtime: rt, turn_count: 3, mutation_count: 2 } });
        if (res?.offline) {
          res = offlineRoutePrompt(prompt, ws, rt, state.overview?.bots || []);
        }
      }
      const out = $('#route-test-result');
      if (!out) return;
      out.classList.remove('is-hidden');
      if (!res || !res.ok) {
        state.lastRouteContext = '';
        out.innerHTML = `<div class="kpi-sub" style="color:var(--danger);">Route check failed: ${esc(res?.error || 'unknown')}</div>`;
        return;
      }
      const act = String(res.action || 'NO_BOT_NEEDED');
      const badgeMap = { USE_EXISTING_BOT: 'ROUTE_EXISTING', EVOLVE_EXISTING_BOT: 'EVOLVE_BOT', FORGE_NEW_BOT: 'FORGE_BOT', NO_BOT_NEEDED: 'HOLD_OBSERVE' };
      state.lastRouteContext = String(res.injectable_context || '');
      out.innerHTML = `
        <div class="session-top">
          <div>
            <span class="decision-badge decision-badge--${safeToken(badgeMap[act] || 'HOLD_OBSERVE')}">${esc(act)}</span>
            <strong style="margin-left:8px;">Confidence ${Math.round(Number(res.confidence || 0) * 100)}%</strong>
          </div>
          <div class="ledger-tools">
            ${state.lastRouteContext ? '<button type="button" class="btn-ghost btn-sm" id="btn-copy-route-context">📋 Copy Injectable Context</button>' : ''}
            ${res.matched_bot ? `<button type="button" class="btn-ghost btn-sm" data-inspect-bot="${esc(res.matched_bot.id)}">Inspect ${esc(res.matched_bot.name)} →</button>` : ''}
          </div>
        </div>
        <div class="kpi-sub">${esc(res.reason || '')}</div>
        ${state.lastRouteContext ? `<pre class="route-context-pre">${esc(state.lastRouteContext)}</pre>` : ''}
      `;
      if (!state.offlineMode && res.matched_bot) {
        await refreshAll(false);
      }
    });

    $('#route-test-result')?.addEventListener('click', async (e) => {
      if (e.target.closest('#btn-copy-route-context')) {
        if (state.lastRouteContext) {
          const ok = await copyTextSafe(state.lastRouteContext);
          toast(ok ? 'Copied injectable bot context to clipboard' : 'Clipboard unavailable — select context block manually');
        }
        return;
      }
      const btn = e.target.closest('[data-inspect-bot]');
      if (btn) loadBotDossier(btn.dataset.inspectBot, { edit: false });
    });

    $('#btn-backfill-scan')?.addEventListener('click', async (e) => {
      if (state.offlineMode) {
        toast('Connect local daemon (127.0.0.1:8192) to scan full AGY/Hermes/Muse history');
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = 'Scanning…';
      try {
        const days = Number($('#bf-days')?.value ?? 90);
        const reqWs = Boolean($('#bf-require-ws')?.checked);
        const res = await api('/api/backfill', {
          method: 'POST',
          body: { apply: false, max_age_days: days, require_workspace: reqWs, agy_limit: 250, hermes_limit: 300, muse_limit: 150 },
        });
        state.backfillPreview = res;
        renderBackfillResults(res);
        if (res?.ok) toast(`Backfill scan complete: ${(res.candidates || []).length} project clusters discovered`);
      } finally {
        btn.disabled = false;
        btn.textContent = '🔍 Scan History';
      }
    });

    $('#btn-backfill-apply')?.addEventListener('click', async (e) => {
      if (state.offlineMode) return;
      const slugs = $$('.bf-cand-check:checked').map((cb) => cb.value).filter(Boolean);
      if (!slugs.length) {
        toast('Select at least one candidate project to forge');
        return;
      }
      const btn = e.currentTarget;
      btn.disabled = true;
      btn.textContent = 'Forging…';
      try {
        const days = Number($('#bf-days')?.value ?? 90);
        const reqWs = Boolean($('#bf-require-ws')?.checked);
        const res = await api('/api/backfill', {
          method: 'POST',
          body: { apply: true, selected_slugs: slugs, max_age_days: days, require_workspace: reqWs, agy_limit: 250, hermes_limit: 300, muse_limit: 150, sync_to_bot_os: true },
        });
        state.backfillPreview = res;
        renderBackfillResults(res);
        toast(`Forged/evolved ${res?.summary?.applied_count || 0} project bot(s) & synced to :8190`);
        await refreshAll(true);
      } finally {
        btn.disabled = false;
        btn.textContent = '⚡ Forge Selected';
      }
    });

    $('#backfill-results')?.addEventListener('click', async (e) => {
      const btn = e.target.closest('[data-bf-single]');
      if (!btn || state.offlineMode) return;
      const slug = btn.dataset.bfSingle;
      btn.disabled = true;
      try {
        const days = Number($('#bf-days')?.value ?? 90);
        const reqWs = Boolean($('#bf-require-ws')?.checked);
        const res = await api('/api/backfill', {
          method: 'POST',
          body: { apply: true, selected_slugs: [slug], max_age_days: days, require_workspace: reqWs, agy_limit: 250, hermes_limit: 300, muse_limit: 150, sync_to_bot_os: true },
        });
        if (res?.ok) {
          toast(`Forged & synced '${slug}' to Zoth Bot OS (:8190)`);
          state.backfillPreview = res;
          renderBackfillResults(res);
          await refreshAll(true);
        }
      } finally {
        btn.disabled = false;
      }
    });

    $('#btn-showreel-open')?.addEventListener('click', () => openShowreelModal('showreel'));
    $('#btn-close-showreel')?.addEventListener('click', closeShowreelModal);
    $('#showreel-modal')?.addEventListener('click', (e) => {
      if (e.target === $('#showreel-modal')) closeShowreelModal();
    });
    $$('.showreel-clip-tab').forEach((tab) => {
      tab.addEventListener('click', () => selectShowreelClip(tab.dataset.clipId || 'showreel', { autoplay: true }));
    });

    $('#btn-close-lightbox')?.addEventListener('click', closeMediaLightbox);
    $('#media-lightbox')?.addEventListener('click', (e) => {
      if (e.target === $('#media-lightbox')) closeMediaLightbox();
    });

    document.addEventListener('keydown', (e) => {
      if (e.metaKey || e.ctrlKey || e.altKey) return;
      const tag = (e.target?.tagName || '').toLowerCase();
      if (e.key === 'Escape') {
        if (state.showreelOpen) {
          closeShowreelModal();
          return;
        }
        if (state.lightboxOpen) {
          closeMediaLightbox();
          return;
        }
        if (e.target === $('#session-search') && state.searchQuery) {
          state.searchQuery = '';
          $('#session-search').value = '';
          renderSessionList();
          renderInspector({ force: true });
          return;
        }
        if (state.alertsOpen) {
          state.alertsOpen = false;
          renderAlertsDrawer();
          $('#btn-alerts-toggle')?.focus();
          return;
        }
        if (state.replayOpenFor && !state.editingBlueprint && tag !== 'input' && tag !== 'textarea' && tag !== 'select') {
          state.replayOpenFor = null;
          renderInspector({ force: true });
          return;
        }
      }
      if (tag === 'input' || tag === 'textarea' || tag === 'select' || e.target?.isContentEditable) return;
      if (e.key === '/' && state.activeTab === 'radar') {
        e.preventDefault();
        $('#session-search')?.focus();
      } else if (e.key === 'a') {
        state.alertsOpen = !state.alertsOpen;
        renderAlertsDrawer();
      } else if (e.key === '1') switchTab('radar');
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
        if (ssePollingFallback) {
          ssePollingFallback = false;
          clearInterval(ssePollingTimer);
          ssePollingTimer = null;
          renderKpis();
        }
      });
      es.addEventListener('scan', () => {
        clearTimeout(sseDebounceTimer);
        sseDebounceTimer = setTimeout(() => {
          refreshAll(false);
        }, 450);
      });
      es.addEventListener('alert', (ev) => {
        try {
          const al = JSON.parse(ev.data || '{}');
          if (al && al.message) {
            state.alerts = [al, ...(state.alerts || []).filter((x) => x.id !== al.id)].slice(0, 32);
            renderAlertsDrawer();
            toast(`⚡ ${al.message}`);
          }
        } catch {}
      });
      es.onerror = () => {
        try { es.close(); } catch {}
        state.sse = null;
        if (state.offlineMode) return;
        sseRetryCount += 1;
        if (sseRetryCount <= 5) {
          const delay = Math.min(30000, 1500 * Math.pow(2, sseRetryCount - 1));
          setTimeout(connectSse, delay);
        } else if (!ssePollingFallback) {
          ssePollingFallback = true;
          renderKpis();
          clearInterval(ssePollingTimer);
          ssePollingTimer = setInterval(() => {
            if (!state.offlineMode) refreshAll(false);
          }, 10000);
        }
      };
    } catch {}
  }

  window.addEventListener('pagehide', () => {
    clearInterval(ssePollingTimer);
    ssePollingTimer = null;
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
        switchTab(qsTab, { updateUrl: false, fetchPeers: false });
      }
    } catch {}

    applyTheme(state.theme);
    bindEvents();
    syncSimLabels();

    await Promise.all([refreshAll(false), refreshCalibration()]);
    if (state.activeTab === 'fleet' && !state.offlineMode) {
      await refreshPeers(false);
    }
    await runSimulator();
    connectSse();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
