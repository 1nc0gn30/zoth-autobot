#!/usr/bin/env node
/**
 * Live UI Walkthrough #3 & Screenshot Harvester for Zoth AutoBot v4.3.0.
 *
 * Connects to the running Zoth AutoBot workstation (default http://127.0.0.1:8192)
 * via headless Chrome CDP (zero third-party deps) and captures:
 *   1. docs/media/demo-handoff-builder.mp4 (+ public/media/) & .gif
 *      - Act 1 (~4.8s): Tab 01 Live Agent Radar -> Sanitized Context Handoff Brief
 *                       -> Chronological Schmitt-Trigger Trajectory Replay
 *      - Act 2 (~5.0s): Tab 03 Bot Fleet Studio -> + Bot Builder
 *                       -> Local Workspace Auto-Harvest (live preview, never submits)
 *   2. Two crisp 1280x760 PNG screenshots in docs/media/:
 *      - shot-handoff-brief.png
 *      - shot-bot-builder.png
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '..', '..');
const BASE = (process.env.AUTOBOT_URL || 'http://127.0.0.1:8192').replace(/\/$/, '');
const DOCS_MEDIA = path.join(REPO, 'docs', 'media');
const PUB_MEDIA = path.join(REPO, 'public', 'media');
const TMP_DIR = '/tmp/zoth-autobot-handoff-builder-build';
fs.mkdirSync(DOCS_MEDIA, { recursive: true });
fs.mkdirSync(PUB_MEDIA, { recursive: true });
fs.mkdirSync(TMP_DIR, { recursive: true });

const FPS = 12;
const DEMO_W = 1280;
const DEMO_H = 720;
const SHOT_W = 1280;
const SHOT_H = 760;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CDP_PORT = 9610 + Math.floor(Math.random() * 250);

const chrome = spawn(
  'google-chrome',
  [
    '--headless=new',
    '--no-sandbox',
    '--disable-dev-shm-usage',
    '--disable-gpu',
    '--no-proxy-server',
    `--remote-debugging-port=${CDP_PORT}`,
    '--no-first-run',
    '--no-default-browser-check',
    '--hide-scrollbars',
    '--mute-audio',
    `--window-size=${SHOT_W},${SHOT_H}`,
    `--user-data-dir=/tmp/chrome-handoff-builder-${CDP_PORT}`,
    'about:blank',
  ],
  { stdio: 'ignore' }
);

let ws;
let seq = 0;
const pending = new Map();

async function connectCDP() {
  for (let i = 0; i < 60 && !ws; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${CDP_PORT}/json`)).json();
      const page = list.find((t) => t.type === 'page');
      if (page) ws = new WebSocket(page.webSocketDebuggerUrl);
    } catch { /* booting */ }
    if (!ws) await sleep(150);
  }
  if (!ws) throw new Error('Chrome CDP unavailable');
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pending.has(m.id)) {
      pending.get(m.id)(m);
      pending.delete(m.id);
    }
  });
}

const send = (method, params = {}) =>
  new Promise((resolve) => {
    const id = ++seq;
    pending.set(id, resolve);
    ws.send(JSON.stringify({ id, method, params }));
  });

const evaluate = async (expression) =>
  (await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }))?.result?.result?.value;

async function setViewport(width, height) {
  await send('Emulation.setDeviceMetricsOverride', {
    width,
    height,
    deviceScaleFactor: 1,
    mobile: false,
  });
}

async function waitFor(expr, timeoutMs = 12000) {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    try {
      if (await evaluate(`Boolean(${expr})`)) return true;
    } catch { /* retry */ }
    await sleep(120);
  }
  return false;
}

async function injectDemoHelpers() {
  await evaluate(`(() => {
    if (window.__autobotDemoClick) return true;
    const style = document.createElement('style');
    style.textContent = \`
      @keyframes abDemoPulse {
        0% { transform: translate(-50%,-50%) scale(0.5); opacity: 0.95; }
        100% { transform: translate(-50%,-50%) scale(2.1); opacity: 0; }
      }
      .ab-demo-ripple {
        position: fixed;
        z-index: 99999;
        width: 34px;
        height: 34px;
        border-radius: 999px;
        border: 2.5px solid #D4AF37;
        background: rgba(212, 175, 55, 0.24);
        pointer-events: none;
        animation: abDemoPulse 0.45s cubic-bezier(0.16,1,0.3,1) forwards;
      }
      #ab-demo-brief-modal {
        position: fixed;
        inset: 0;
        z-index: 9000;
        background: rgba(6, 7, 10, 0.78);
        backdrop-filter: blur(8px);
        display: flex;
        align-items: center;
        justify-content: center;
        padding: 24px;
      }
      #ab-demo-brief-card {
        width: min(940px, 94vw);
        max-height: 86vh;
        background: #12141B;
        border: 1px solid rgba(212, 175, 55, 0.42);
        border-radius: 14px;
        box-shadow: 0 24px 64px rgba(0, 0, 0, 0.65), 0 0 0 1px rgba(212, 175, 55, 0.14);
        display: flex;
        flex-direction: column;
        overflow: hidden;
        color: #F4F4F6;
      }
      .ab-brief-head {
        display: flex;
        align-items: flex-start;
        justify-content: space-between;
        gap: 16px;
        padding: 16px 20px 14px;
        background: linear-gradient(180deg, #171A23 0%, #12141B 100%);
        border-bottom: 1px solid rgba(255, 255, 255, 0.09);
      }
      .ab-brief-eyebrow {
        font-family: ui-monospace, 'JetBrains Mono', monospace;
        font-size: 11px;
        font-weight: 700;
        letter-spacing: 0.12em;
        color: #D4AF37;
        text-transform: uppercase;
        margin-bottom: 4px;
      }
      .ab-brief-title {
        font-size: 18px;
        font-weight: 700;
        color: #F4F4F6;
        margin: 0;
        line-height: 1.25;
      }
      .ab-brief-pills {
        display: flex;
        flex-wrap: wrap;
        gap: 8px;
        margin-top: 8px;
      }
      .ab-brief-pill {
        font-family: ui-monospace, 'JetBrains Mono', monospace;
        font-size: 11px;
        font-weight: 700;
        padding: 3px 9px;
        border-radius: 999px;
        border: 1px solid rgba(255, 255, 255, 0.12);
        background: #0E1016;
        color: #B8C0CF;
      }
      .ab-brief-pill--ok {
        color: #34D399;
        background: rgba(52, 211, 153, 0.14);
        border-color: rgba(52, 211, 153, 0.42);
      }
      .ab-brief-pill--gold {
        color: #F3D778;
        background: rgba(212, 175, 55, 0.14);
        border-color: rgba(212, 175, 55, 0.42);
      }
      .ab-brief-pill--warn {
        color: #FBBF24;
        background: rgba(245, 158, 11, 0.15);
        border-color: rgba(245, 158, 11, 0.42);
      }
      .ab-brief-pill--crit {
        color: #F87171;
        background: rgba(239, 68, 68, 0.15);
        border-color: rgba(248, 113, 113, 0.45);
      }
      #ab-demo-brief-body {
        padding: 16px 20px 18px;
        overflow-y: auto;
        background: #0B0D13;
        font-family: ui-monospace, 'JetBrains Mono', monospace;
        font-size: 12.5px;
        line-height: 1.62;
        color: #E2E7F0;
      }
      .ab-md-h1 {
        color: #F3D778;
        font-size: 15px;
        font-weight: 700;
        margin: 0 0 8px;
      }
      .ab-md-h2 {
        color: #D4AF37;
        font-size: 12.5px;
        font-weight: 700;
        letter-spacing: 0.04em;
        margin: 14px 0 6px;
        padding-bottom: 4px;
        border-bottom: 1px solid rgba(212, 175, 55, 0.2);
      }
      .ab-md-quote {
        color: #9AA3B5;
        border-left: 3px solid #D4AF37;
        padding: 4px 10px;
        margin: 6px 0 10px;
        background: rgba(212, 175, 55, 0.06);
        border-radius: 0 6px 6px 0;
      }
      .ab-md-li {
        margin: 3px 0;
        padding-left: 14px;
        position: relative;
        color: #DCE2EE;
      }
      .ab-md-li::before {
        content: '▸';
        position: absolute;
        left: 0;
        color: #34D399;
      }
      .ab-md-code {
        background: #171B26;
        border: 1px solid rgba(255,255,255,0.08);
        color: #7DD3FC;
        padding: 1px 5px;
        border-radius: 4px;
      }
      .ab-md-strong {
        color: #F8FAFC;
        font-weight: 700;
      }
      .ab-brief-foot {
        display: flex;
        align-items: center;
        justify-content: space-between;
        gap: 16px;
        padding: 10px 20px;
        background: #12141B;
        border-top: 1px solid rgba(255, 255, 255, 0.08);
        font-family: ui-monospace, 'JetBrains Mono', monospace;
        font-size: 11.5px;
        color: #9AA3B5;
        white-space: nowrap;
      }
      .ab-brief-foot span:first-child {
        overflow: hidden;
        text-overflow: ellipsis;
      }
      .ab-brief-foot span:last-child {
        flex-shrink: 0;
        color: #D4AF37;
        font-weight: 700;
      }
    \`;
    document.head.appendChild(style);

    window.__autobotDemoClick = (selector) => {
      const el = document.querySelector(selector);
      if (!el) return false;
      const r = el.getBoundingClientRect();
      const dot = document.createElement('div');
      dot.className = 'ab-demo-ripple';
      dot.style.left = (r.left + r.width / 2) + 'px';
      dot.style.top = (r.top + r.height / 2) + 'px';
      document.body.appendChild(dot);
      setTimeout(() => dot.remove(), 500);
      el.click();
      return true;
    };

    const esc = (s) => String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;');

    const formatInline = (txt) => esc(txt)
      .replace(/\\*\\*([^*]+)\\*\\*/g, '<span class="ab-md-strong">$1</span>')
      .replace(/\`([^\`]+)\`/g, '<span class="ab-md-code">$1</span>');

    window.__autobotOpenLiveBriefOverlay = async (sid) => {
      document.getElementById('ab-demo-brief-modal')?.remove();
      const resp = await fetch('/api/handoff-brief/' + encodeURIComponent(sid) + '?format=json');
      const data = await resp.json();
      if (!data || !data.ok || !data.markdown) return false;

      const urg = String(data.urgency || 'NOMINAL').toUpperCase();
      const urgClass = urg === 'CRITICAL'
        ? 'ab-brief-pill--crit'
        : urg === 'WARNING'
          ? 'ab-brief-pill--warn'
          : 'ab-brief-pill--ok';

      const lines = String(data.markdown).split('\\n');
      const rendered = lines.map((line) => {
        const t = line.trim();
        if (!t) return '';
        if (t.startsWith('# ')) return '<div class="ab-md-h1">' + formatInline(t.slice(2)) + '</div>';
        if (t.startsWith('## ')) return '<div class="ab-md-h2">' + formatInline(t.slice(3)) + '</div>';
        if (t.startsWith('> ')) return '<div class="ab-md-quote">' + formatInline(t.slice(2)) + '</div>';
        if (t.startsWith('- ')) return '<div class="ab-md-li">' + formatInline(t.slice(2)) + '</div>';
        return '<div style="margin:4px 0;">' + formatInline(t) + '</div>';
      }).join('');

      const modal = document.createElement('div');
      modal.id = 'ab-demo-brief-modal';
      modal.setAttribute('role', 'dialog');
      modal.setAttribute('aria-modal', 'true');
      modal.innerHTML = \`
        <div id="ab-demo-brief-card">
          <div class="ab-brief-head">
            <div>
              <div class="ab-brief-eyebrow">SANITIZED CONTEXT HANDOFF BRIEF · PRE-COMPACTION RESCUE</div>
              <h2 class="ab-brief-title">\${esc(data.project || 'Active Session')} — \${esc(data.decision || 'ROUTE_EXISTING')}</h2>
              <div class="ab-brief-pills">
                <span class="ab-brief-pill \${urgClass}">URGENCY: \${esc(urg)}</span>
                <span class="ab-brief-pill ab-brief-pill--gold">FILL: \${Number(data.fill_pct || 0).toFixed(1)}% · SCORE \${Number(data.composite_score || 0).toFixed(2)}</span>
                <span class="ab-brief-pill">RUNTIME: \${esc(String(data.runtime || 'agy').toUpperCase())}</span>
                <span class="ab-brief-pill ab-brief-pill--ok">✓ SECRET-REDACTED · COPIED</span>
              </div>
            </div>
            <button type="button" class="btn-ghost btn-sm" id="ab-demo-brief-close">✕ Close</button>
          </div>
          <div id="ab-demo-brief-body">\${rendered}</div>
          <div class="ab-brief-foot">
            <span>GET /api/handoff-brief?format=json · Zero-secret Markdown ready for AGY / Hermes / Muse</span>
            <span>CLI: zoth-autobot brief</span>
          </div>
        </div>
      \`;
      modal.querySelector('#ab-demo-brief-close').addEventListener('click', () => modal.remove());
      document.body.appendChild(modal);
      return true;
    };

    return true;
  })()`);
}

function createRecorder(name) {
  const outMp4Docs = path.join(DOCS_MEDIA, `${name}.mp4`);
  const outMp4Pub = path.join(PUB_MEDIA, `${name}.mp4`);
  const outGifDocs = path.join(DOCS_MEDIA, `${name}.gif`);
  const palPath = path.join(TMP_DIR, `${name}-pal.png`);

  const ff = spawn(
    'ffmpeg',
    [
      '-y',
      '-loglevel', 'error',
      '-f', 'image2pipe',
      '-vcodec', 'mjpeg',
      '-framerate', String(FPS),
      '-i', '-',
      '-vf', 'scale=in_range=full:out_range=limited,format=yuv420p',
      '-c:v', 'libx264',
      '-preset', 'medium',
      '-crf', '22',
      '-pix_fmt', 'yuv420p',
      '-color_range', 'tv',
      '-colorspace', 'bt709',
      '-color_primaries', 'bt709',
      '-color_trc', 'bt709',
      '-movflags', '+faststart',
      outMp4Docs,
    ],
    { stdio: ['pipe', 'inherit', 'inherit'] }
  );

  const ffExit = new Promise((resolve, reject) => {
    ff.on('exit', (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg ${name} exited ${code}`))));
  });

  let frames = 0;

  async function grabFrame() {
    const snap = await send('Page.captureScreenshot', { format: 'jpeg', quality: 96 });
    const buf = Buffer.from(snap.result.data, 'base64');
    if (!ff.stdin.write(buf)) {
      await new Promise((r) => ff.stdin.once('drain', r));
    }
    frames++;
  }

  async function hold(seconds) {
    const count = Math.max(1, Math.round(seconds * FPS));
    for (let i = 0; i < count; i++) {
      await grabFrame();
      await sleep(22);
    }
  }

  async function smoothScrollTo(targetY, seconds = 0.65) {
    const startY = (await evaluate('window.scrollY')) || 0;
    const steps = Math.max(2, Math.round(seconds * FPS));
    for (let i = 1; i <= steps; i++) {
      const u = i / steps;
      const eased = u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;
      const y = Math.round(startY + (targetY - startY) * eased);
      await evaluate(`window.scrollTo(0, ${y})`);
      await grabFrame();
      await sleep(18);
    }
  }

  async function smoothScrollContainer(selector, targetTop, seconds = 0.65) {
    const startTop = (await evaluate(`document.querySelector(${JSON.stringify(selector)})?.scrollTop || 0`)) || 0;
    const steps = Math.max(2, Math.round(seconds * FPS));
    for (let i = 1; i <= steps; i++) {
      const u = i / steps;
      const eased = u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;
      const y = Math.round(startTop + (targetTop - startTop) * eased);
      await evaluate(`(() => { const el = document.querySelector(${JSON.stringify(selector)}); if (el) el.scrollTop = ${y}; })()`);
      await grabFrame();
      await sleep(18);
    }
  }

  async function scrollElementIntoView(selector, extraGap = 16, seconds = 0.6) {
    const targetY = await evaluate(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return window.scrollY;
      const stickyH = Math.ceil(Math.max(
        document.querySelector('header')?.getBoundingClientRect()?.bottom || 0,
        document.querySelector('.topbar')?.getBoundingClientRect()?.bottom || 0,
        document.querySelector('.nav-tabs')?.getBoundingClientRect()?.bottom || 0,
        162
      ));
      const rect = el.getBoundingClientRect();
      return Math.max(0, Math.round(window.scrollY + rect.top - (stickyH + ${extraGap})));
    })()`);
    await smoothScrollTo(targetY, seconds);
  }

  async function clickAndCapture(selector, pauseAfter = 0.25) {
    await evaluate(`window.__autobotDemoClick(${JSON.stringify(selector)})`);
    await sleep(60);
    await hold(pauseAfter);
  }

  async function finish() {
    ff.stdin.end();
    await ffExit;
    fs.copyFileSync(outMp4Docs, outMp4Pub);

    // Encode palette-optimized 800x450 GIF (<= 2.6 MB)
    const encodeGif = (gifFps, colors, dither = 'sierra2_4a') => {
      const vfPal = `fps=${gifFps},scale=800:-1:flags=lanczos,palettegen=max_colors=${colors}:stats_mode=diff`;
      const vfUse = `fps=${gifFps},scale=800:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=${dither}:diff_mode=rectangle`;
      execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', outMp4Docs, '-vf', vfPal, palPath]);
      execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', outMp4Docs, '-i', palPath, '-lavfi', vfUse, '-gifflags', '+transdiff+offsetting', outGifDocs]);
    };

    encodeGif(9, 144, 'sierra2_4a');
    let gifBytes = fs.statSync(outGifDocs).size;
    if (gifBytes > 2.6 * 1024 * 1024) {
      encodeGif(8, 112, 'bayer:bayer_scale=4');
      gifBytes = fs.statSync(outGifDocs).size;
    }
    if (gifBytes > 2.6 * 1024 * 1024) {
      encodeGif(8, 84, 'none');
      gifBytes = fs.statSync(outGifDocs).size;
    }

    const mp4Bytes = fs.statSync(outMp4Docs).size;
    const dur = (frames / FPS).toFixed(2);
    console.log(`[handoff-builder] ${name}: ${dur}s (${frames} frames) | MP4 ${(mp4Bytes / 1e6).toFixed(2)}MB | GIF ${(gifBytes / 1e6).toFixed(2)}MB`);
  }

  return { grabFrame, hold, smoothScrollTo, smoothScrollContainer, scrollElementIntoView, clickAndCapture, finish };
}

async function saveShot(filename) {
  const snap = await send('Page.captureScreenshot', { format: 'png' });
  const out = path.join(DOCS_MEDIA, filename);
  fs.writeFileSync(out, Buffer.from(snap.result.data, 'base64'));
  console.log(`[shots] saved ${filename} (${(fs.statSync(out).size / 1e3).toFixed(1)} KB)`);
}

async function selectCleanActiveSession() {
  // Prefer a clean repo-anchored session (e.g. zoth-autobot or hermes-*) for crisp public demos
  await evaluate(`(() => {
    const cards = Array.from(document.querySelectorAll('#session-list [data-session-id], #session-list .session-item, #session-list .session-card'));
    const pick = cards.find((c) => /zoth-autobot|hermes-/i.test(c.innerText || ''))
      || cards.find((c) => /ROUTE_EXISTING|FORGE_BOT|EVOLVE_BOT/i.test(c.innerText || ''))
      || cards[0];
    if (pick) pick.click();
  })()`);
  await sleep(250);
  await waitFor(`Boolean(document.querySelector('[data-copy-brief]'))`, 5000);
}

async function openBriefForSelectedSession() {
  const sid = await evaluate(`document.querySelector('[data-copy-brief]')?.dataset?.copyBrief || ''`);
  await evaluate(`window.__autobotDemoClick('[data-copy-brief]')`);
  await sleep(320);

  // Use native brief drawer/modal if present in the UI; otherwise show live API overlay
  const hasNativeBrief = await evaluate(`Boolean(
    document.querySelector('#brief-modal:not([hidden]):not(.is-hidden), #handoff-brief-modal:not([hidden]):not(.is-hidden), #brief-drawer:not([hidden]):not(.is-hidden)')
  )`);
  if (!hasNativeBrief && sid) {
    await evaluate(`window.__autobotOpenLiveBriefOverlay(${JSON.stringify(sid)})`);
    await waitFor(`document.querySelector('#ab-demo-brief-body')?.innerText?.length > 80`, 6000);
  }
  return { sid, hasNativeBrief };
}

async function selectBestWorkspaceAndHarvest() {
  await waitFor(`document.querySelectorAll('#bb-workspace-select option').length > 1`, 8000);
  const chosen = await evaluate(`(() => {
    const sel = document.querySelector('#bb-workspace-select');
    if (!sel) return '';
    const opts = Array.from(sel.options).filter((o) => o.value);
    const preferred = opts.find((o) => /\\/zoth-autobot$/i.test(o.value) || /zoth-autobot/i.test(o.textContent))
      || opts.find((o) => /zoth-/i.test(o.value))
      || opts[0];
    if (!preferred) return '';
    sel.value = preferred.value;
    sel.dispatchEvent(new Event('change', { bubbles: true }));
    const pathInp = document.querySelector('#bb-workspace-path');
    if (pathInp && !pathInp.value) {
      pathInp.value = preferred.value;
      pathInp.dispatchEvent(new Event('input', { bubbles: true }));
    }
    return preferred.value;
  })()`);
  return chosen;
}

try {
  await connectCDP();
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Network.enable');

  // ═══════════════════════════════════════════════════════════════════════
  // 1. LIVE DEMO CLIP 3: demo-handoff-builder (~9.8s, 1280x720)
  // ═══════════════════════════════════════════════════════════════════════
  console.log('[handoff-builder] 1/2 Recording demo-handoff-builder (1280x720)...');
  await setViewport(DEMO_W, DEMO_H);
  await send('Page.navigate', { url: `${BASE}/?theme=dark` });
  await waitFor(`document.querySelector('#kpi-sessions')?.textContent?.trim() !== '—' && document.querySelector('[data-copy-brief]')`, 12000);
  await sleep(650);
  await injectDemoHelpers();
  await selectCleanActiveSession();

  // Frame the Live Session Inspector cleanly below sticky header so Frame 0 has zero clipped headers
  await evaluate(`(() => {
    const el = document.querySelector('#inspector-panel, .radar-grid, #session-list');
    const stickyH = Math.ceil(Math.max(
      document.querySelector('header')?.getBoundingClientRect()?.bottom || 0,
      document.querySelector('.topbar')?.getBoundingClientRect()?.bottom || 0,
      document.querySelector('.nav-tabs')?.getBoundingClientRect()?.bottom || 0,
      162
    ));
    if (el) {
      const rect = el.getBoundingClientRect();
      window.scrollTo(0, Math.max(0, Math.round(window.scrollY + rect.top - (stickyH + 14))));
    }
  })()`);
  await sleep(180);

  const rec = createRecorder('demo-handoff-builder');

  // ── ACT 1 (~4.7s): Tab 01 Live Agent Radar -> Sanitized Handoff Brief -> Schmitt-Trigger Trajectory Replay ──
  // 0.0-0.55s: Establish Live Session Inspector & Context Horizon on Frame 0
  await rec.hold(0.55);

  // 0.55-2.55s: Click 📋 Brief -> Sanitized Context Handoff Brief opens with live Markdown, hold & scroll inside
  const { hasNativeBrief } = await openBriefForSelectedSession();
  await rec.hold(1.1);
  if (!hasNativeBrief) {
    await rec.smoothScrollContainer('#ab-demo-brief-body', 190, 0.55);
    await rec.hold(0.35);
    await rec.clickAndCapture('#ab-demo-brief-close', 0.2);
  } else {
    await rec.hold(0.8);
    await rec.clickAndCapture('#brief-modal [data-close], #brief-modal button, #handoff-brief-modal button', 0.2);
  }

  // 2.75-4.75s: Click ▶ Replay -> Chronological Schmitt-Trigger Trajectory Replay checkpoints
  await rec.clickAndCapture('[data-replay-session]', 0.25);
  await waitFor(`document.querySelector('#replay-drawer .replay-box') && (document.querySelector('#replay-drawer')?.innerText?.length || 0) > 40`, 8000);
  await sleep(160);
  await rec.scrollElementIntoView('#replay-drawer', 140, 0.45);
  await rec.hold(1.45);

  // ── ACT 2 (~5.0s): Tab 03 Bot Fleet Studio -> + Bot Builder -> Live Workspace Auto-Harvest ──
  // Switch to Tab 03 Bot Fleet Studio & Builder
  await rec.clickAndCapture('#tab-fleet', 0.35);
  await waitFor(`document.querySelector('[data-studio-view="builder"]')`, 8000);
  await rec.scrollElementIntoView('#bot-fleet-studio-card', 12, 0.35);

  // Open + Bot Builder subtab
  await rec.clickAndCapture('[data-studio-view="builder"]', 0.35);
  const wsChosen = await selectBestWorkspaceAndHarvest();
  console.log(`[handoff-builder] selected local workspace: ${wsChosen}`);
  await rec.hold(0.35);

  // Click 🔍 Auto-Fill from Repo -> populates Name, Archetype, Engine, Model, Tagline, Keywords, Memories, Commands
  await rec.clickAndCapture('#btn-bb-harvest', 0.25);
  await waitFor(`(document.querySelector('#bb-name')?.value?.trim()?.length || 0) > 0 && (document.querySelector('#bb-memories')?.value?.trim()?.length || 0) > 0`, 8000);
  await sleep(180);

  // Hold on top populated fields, then smoothly scroll down to reveal Pinned Memories + Verified Commands (NEVER submit!)
  await rec.hold(1.25);
  await rec.scrollElementIntoView('#bb-memories', 96, 0.6);
  await rec.hold(1.55);

  await rec.finish();

  // ═══════════════════════════════════════════════════════════════════════
  // 2. TWO CRISP 1280x760 HIGH-RES PRODUCT SCREENSHOTS
  // ═══════════════════════════════════════════════════════════════════════
  console.log('[handoff-builder] 2/2 Capturing 2 crisp 1280x760 screenshots...');
  await setViewport(SHOT_W, SHOT_H);

  // Shot 1: docs/media/shot-handoff-brief.png
  await send('Page.navigate', { url: `${BASE}/?theme=dark` });
  await waitFor(`document.querySelector('#kpi-sessions')?.textContent?.trim() !== '—' && document.querySelector('[data-copy-brief]')`, 12000);
  await sleep(550);
  await injectDemoHelpers();
  await selectCleanActiveSession();
  await evaluate(`(() => {
    const el = document.querySelector('#inspector-panel, .radar-grid, #session-list');
    const stickyH = Math.ceil(Math.max(
      document.querySelector('header')?.getBoundingClientRect()?.bottom || 0,
      document.querySelector('.topbar')?.getBoundingClientRect()?.bottom || 0,
      document.querySelector('.nav-tabs')?.getBoundingClientRect()?.bottom || 0,
      162
    ));
    if (el) {
      const rect = el.getBoundingClientRect();
      window.scrollTo(0, Math.max(0, Math.round(window.scrollY + rect.top - (stickyH + 14))));
    }
  })()`);
  await sleep(150);
  await openBriefForSelectedSession();
  await sleep(250);
  await saveShot('shot-handoff-brief.png');

  // Shot 2: docs/media/shot-bot-builder.png
  await send('Page.navigate', { url: `${BASE}/?tab=fleet&theme=dark` });
  await waitFor(`document.querySelector('[data-studio-view="builder"]')`, 12000);
  await sleep(500);
  await injectDemoHelpers();
  await evaluate(`document.querySelector('[data-studio-view="builder"]')?.click()`);
  await selectBestWorkspaceAndHarvest();
  await evaluate(`document.querySelector('#btn-bb-harvest')?.click()`);
  await waitFor(`(document.querySelector('#bb-name')?.value?.trim()?.length || 0) > 0 && (document.querySelector('#bb-memories')?.value?.trim()?.length || 0) > 0`, 8000);
  await sleep(300);
  // Frame full Bot Studio header + subtabs + Auto-Harvest bar + Name/Archetype/Engine/Model/Tagline/Keywords cleanly
  // with zero clipping under the sticky header
  await evaluate(`(() => {
    const card = document.querySelector('#bot-fleet-studio-card');
    const stickyH = Math.ceil(Math.max(
      document.querySelector('header')?.getBoundingClientRect()?.bottom || 0,
      document.querySelector('.topbar')?.getBoundingClientRect()?.bottom || 0,
      document.querySelector('.nav-tabs')?.getBoundingClientRect()?.bottom || 0,
      162
    ));
    if (card) {
      const rect = card.getBoundingClientRect();
      window.scrollTo(0, Math.max(0, Math.round(window.scrollY + rect.top - (stickyH + 14))));
    }
  })()`);
  await sleep(200);
  await saveShot('shot-bot-builder.png');

  console.log('[handoff-builder] ALL CAPTURES COMPLETE!');
} finally {
  try { ws?.close(); } catch { /* ignore */ }
  chrome.kill('SIGKILL');
  fs.rmSync(`/tmp/chrome-handoff-builder-${CDP_PORT}`, { recursive: true, force: true });
}
