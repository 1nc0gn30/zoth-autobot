#!/usr/bin/env node
/**
 * Live UI Walkthrough Video & High-Res Screenshot Harvester for Zoth AutoBot v4.2.0.
 *
 * Connects to the running Zoth AutoBot workstation (default http://127.0.0.1:8192)
 * via headless Chrome CDP (zero third-party deps) and captures:
 *   1. docs/media/demo-live-radar-lab.mp4 (+ public/media/) & .gif
 *   2. docs/media/demo-fleet-studio.mp4 (+ public/media/) & .gif
 *   3. 5 crisp 1280x760 PNG screenshots in docs/media/:
 *      - shot-radar-dark.png
 *      - shot-lab-simulator.png
 *      - shot-fleet-studio-dark.png
 *      - shot-fleet-studio-light.png
 *      - shot-bot-dossier.png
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
const TMP_DIR = '/tmp/zoth-autobot-demos-build';
fs.mkdirSync(DOCS_MEDIA, { recursive: true });
fs.mkdirSync(PUB_MEDIA, { recursive: true });
fs.mkdirSync(TMP_DIR, { recursive: true });

const FPS = 12;
const DEMO_W = 1280;
const DEMO_H = 720;
const SHOT_W = 1280;
const SHOT_H = 760;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const CDP_PORT = 9530 + Math.floor(Math.random() * 250);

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
    `--user-data-dir=/tmp/chrome-demos-${CDP_PORT}`,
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

async function injectClickRippleHelper() {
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
      await sleep(25);
    }
  }

  async function smoothScrollTo(targetY, seconds = 0.75) {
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

  async function scrollElementIntoView(selector, offsetTop = 104, seconds = 0.7) {
    const targetY = await evaluate(`(() => {
      const el = document.querySelector(${JSON.stringify(selector)});
      if (!el) return window.scrollY;
      const rect = el.getBoundingClientRect();
      return Math.max(0, Math.round(window.scrollY + rect.top - ${offsetTop}));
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

    // Encode palette-optimized 800x450 GIF (<= 2.8 MB)
    const encodeGif = (gifFps, colors) => {
      const vfPal = `fps=${gifFps},scale=800:-1:flags=lanczos,palettegen=max_colors=${colors}:stats_mode=diff`;
      const vfUse = `fps=${gifFps},scale=800:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=sierra2_4a:diff_mode=rectangle`;
      execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', outMp4Docs, '-vf', vfPal, palPath]);
      execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', outMp4Docs, '-i', palPath, '-lavfi', vfUse, outGifDocs]);
    };

    encodeGif(9, 160);
    let gifBytes = fs.statSync(outGifDocs).size;
    if (gifBytes > 2.8 * 1024 * 1024) {
      encodeGif(8, 112);
      gifBytes = fs.statSync(outGifDocs).size;
    }

    const mp4Bytes = fs.statSync(outMp4Docs).size;
    const dur = (frames / FPS).toFixed(2);
    console.log(`[demos] ${name}: ${dur}s (${frames} frames) | MP4 ${(mp4Bytes / 1e6).toFixed(2)}MB | GIF ${(gifBytes / 1e6).toFixed(2)}MB`);
  }

  return { grabFrame, hold, smoothScrollTo, scrollElementIntoView, clickAndCapture, finish };
}

async function saveShot(filename) {
  const snap = await send('Page.captureScreenshot', { format: 'png' });
  const out = path.join(DOCS_MEDIA, filename);
  fs.writeFileSync(out, Buffer.from(snap.result.data, 'base64'));
  console.log(`[shots] saved ${filename} (${(fs.statSync(out).size / 1e3).toFixed(1)} KB)`);
}

try {
  await connectCDP();
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Network.enable');

  // ═══════════════════════════════════════════════════════════════════════
  // 1. LIVE DEMO CLIP 1: demo-live-radar-lab (~9.5s)
  // ═══════════════════════════════════════════════════════════════════════
  console.log('[demos] 1/3 Recording demo-live-radar-lab...');
  await setViewport(DEMO_W, DEMO_H);
  await send('Page.navigate', { url: `${BASE}/?theme=dark` });
  await waitFor(`document.querySelector('#kpi-sessions')?.textContent?.trim() !== '—' && document.querySelectorAll('#session-list .session-item, #session-list .session-card, #session-list button').length > 0`, 12000);
  await sleep(700);
  await injectClickRippleHelper();

  const rec1 = createRecorder('demo-live-radar-lab');
  // 0.0-1.5s: Tab 01 Live Agent Radar (Obsidian Dark)
  await rec1.hold(1.5);
  // 1.5-2.8s: Toggle Ivory Light & hold
  await rec1.clickAndCapture('#btn-theme-toggle', 1.25);
  // 2.8-3.4s: Toggle back to Obsidian Dark
  await rec1.clickAndCapture('#btn-theme-toggle', 0.55);
  // 3.4-4.7s: Switch to Tab 02 Calibration Lab (9/9 PASS)
  await rec1.clickAndCapture('#tab-lab', 0.45);
  await waitFor(`document.querySelectorAll('#proof-list > *').length >= 5`, 6000);
  await rec1.hold(0.9);
  // 4.7-6.0s: Click 1-Turn Q&A -> HOLD_OBSERVE
  await rec1.clickAndCapture('[data-sim-preset="qa"]', 1.25);
  // 6.0-7.3s: Click Muse VR -> FORGE_BOT
  await rec1.clickAndCapture('[data-sim-preset="muse"]', 1.25);
  // 7.3-9.5s: Click Sweep Tipping Curve SVG & scroll cleanly to frame Tipping Curve + Verdict
  await rec1.clickAndCapture('#btn-sim-sweep', 0.35);
  await waitFor(`document.querySelector('#sim-sweep-box svg.sweep-svg')`, 6000);
  await sleep(180);
  await rec1.scrollElementIntoView('#sim-sweep-box', 240, 0.55);
  await rec1.hold(1.65);
  await rec1.finish();

  // ═══════════════════════════════════════════════════════════════════════
  // 2. LIVE DEMO CLIP 2: demo-fleet-studio (~10.0s)
  // ═══════════════════════════════════════════════════════════════════════
  console.log('[demos] 2/3 Recording demo-fleet-studio...');
  await setViewport(DEMO_W, DEMO_H);
  await send('Page.navigate', { url: `${BASE}/?tab=fleet&theme=dark` });
  await waitFor(`Number(document.querySelector('#studio-count-active')?.textContent || 0) > 0 && document.querySelectorAll('#fleet-grid > *').length > 0`, 12000);
  await sleep(750);
  await injectClickRippleHelper();

  const rec2 = createRecorder('demo-fleet-studio');
  // 0.0-1.5s: Bot Fleet Studio (76 bots, 100/100 optimal, Cards view)
  await rec2.hold(1.5);
  // 1.5-2.8s: Switch Cards -> Compact Table
  await rec2.scrollElementIntoView('#bot-fleet-studio-card', 108, 0.45);
  await rec2.clickAndCapture('[data-bot-view="table"]', 1.2);
  // 2.8-3.4s: Switch Compact Table -> Cards
  await rec2.clickAndCapture('[data-bot-view="cards"]', 0.5);
  // 3.4-6.3s: Search/locate zoth-autobot & Inspect Work & Media -> Dossier
  await evaluate(`(() => {
    const inp = document.querySelector('#bot-search');
    if (inp) {
      inp.value = 'Zoth AutoBot';
      inp.dispatchEvent(new Event('input', { bubbles: true }));
    }
  })()`);
  await sleep(250);
  await waitFor(`document.querySelector('[data-inspect-bot="zoth-autobot"]')`, 5000);
  await rec2.hold(0.35);
  await rec2.clickAndCapture('[data-inspect-bot="zoth-autobot"]', 0.45);
  await waitFor(`!document.querySelector('#bot-dossier-panel')?.classList.contains('is-hidden') && (document.querySelector('#bot-dossier-panel')?.innerText?.length || 0) > 80`, 8000);
  await sleep(300);
  await rec2.scrollElementIntoView('#bot-dossier-panel', 112, 0.55);
  await rec2.hold(1.85);
  // 6.3-10.0s: Scroll to Runtime Integration Hub (3/3 READY) & run Auto-Route probe (USE_EXISTING_BOT 98%)
  await rec2.scrollElementIntoView('#runtime-integration-card', 108, 0.85);
  await rec2.hold(0.6);
  await rec2.clickAndCapture('[data-route-preset="autobot"]', 0.4);
  await waitFor(`!document.querySelector('#route-test-result')?.classList.contains('is-hidden') && (document.querySelector('#route-test-result')?.innerText?.length || 0) > 20`, 6000);
  await rec2.scrollElementIntoView('#route-test-form', 180, 0.45);
  await rec2.hold(1.65);
  await rec2.finish();

  // ═══════════════════════════════════════════════════════════════════════
  // 3. FIVE CRISP 1280x760 HIGH-RES PRODUCT SCREENSHOTS
  // ═══════════════════════════════════════════════════════════════════════
  console.log('[demos] 3/3 Capturing 5 crisp 1280x760 product screenshots...');
  await setViewport(SHOT_W, SHOT_H);

  // Shot 1: shot-radar-dark.png (Tab 01 Live Agent Radar — Obsidian Dark)
  await send('Page.navigate', { url: `${BASE}/?theme=dark` });
  await waitFor(`document.querySelector('#kpi-sessions')?.textContent?.trim() !== '—' && document.querySelectorAll('#session-list > *').length > 0`, 12000);
  await sleep(800);
  await evaluate('window.scrollTo(0, 0)');
  await sleep(150);
  await saveShot('shot-radar-dark.png');

  // Shot 2: shot-lab-simulator.png (Tab 02 Calibration Lab & Tipping Curve — Obsidian Dark)
  await evaluate(`document.querySelector('#tab-lab')?.click()`);
  await waitFor(`document.querySelectorAll('#proof-list > *').length >= 5`, 6000);
  await sleep(250);
  await evaluate(`document.querySelector('[data-sim-preset="muse"]')?.click()`);
  await sleep(350);
  await evaluate(`document.querySelector('#btn-sim-sweep')?.click()`);
  await waitFor(`document.querySelector('#sim-sweep-box svg.sweep-svg')`, 6000);
  await sleep(350);
  // Frame BOTH the 9/9 Proof Suite on left AND the FORGE_BOT Verdict + Tipping Curve SVG on right!
  await evaluate(`(() => {
    const el = document.querySelector('#sim-sweep-box');
    if (el) {
      const rect = el.getBoundingClientRect();
      const target = Math.max(0, Math.round(window.scrollY + rect.top - 250));
      window.scrollTo(0, target);
    }
  })()`);
  await sleep(200);
  await saveShot('shot-lab-simulator.png');

  // Shot 3: shot-fleet-studio-dark.png (Tab 03 Bot Fleet Studio — Obsidian Dark)
  await send('Page.navigate', { url: `${BASE}/?tab=fleet&theme=dark` });
  await waitFor(`Number(document.querySelector('#studio-count-active')?.textContent || 0) > 0 && document.querySelectorAll('#fleet-grid > *').length > 0`, 12000);
  await sleep(800);
  await evaluate('window.scrollTo(0, 0)');
  await sleep(200);
  await saveShot('shot-fleet-studio-dark.png');

  // Shot 4: shot-fleet-studio-light.png (Tab 03 Bot Fleet Studio — Editorial Ivory Light)
  await evaluate(`document.querySelector('#btn-theme-toggle')?.click()`);
  await sleep(450);
  await evaluate('window.scrollTo(0, 0)');
  await sleep(150);
  await saveShot('shot-fleet-studio-light.png');

  // Shot 5: shot-bot-dossier.png (Tab 03 Bot Work & Media Dossier open on Zoth AutoBot — Obsidian Dark)
  await evaluate(`document.querySelector('#btn-theme-toggle')?.click()`);
  await sleep(350);
  await evaluate(`(() => {
    const inp = document.querySelector('#bot-search');
    if (inp) {
      inp.value = 'Zoth AutoBot';
      inp.dispatchEvent(new Event('input', { bubbles: true }));
    }
  })()`);
  await waitFor(`document.querySelector('[data-inspect-bot="zoth-autobot"]')`, 5000);
  await evaluate(`document.querySelector('[data-inspect-bot="zoth-autobot"]')?.click()`);
  await waitFor(`!document.querySelector('#bot-dossier-panel')?.classList.contains('is-hidden') && (document.querySelector('#bot-dossier-panel')?.innerText?.length || 0) > 80`, 8000);
  await sleep(500);
  await evaluate(`(() => {
    const el = document.querySelector('#bot-dossier-panel');
    if (el) {
      const rect = el.getBoundingClientRect();
      window.scrollTo(0, Math.max(0, Math.round(window.scrollY + rect.top - 108)));
    }
  })()`);
  await sleep(250);
  await saveShot('shot-bot-dossier.png');

  console.log('[demos] ALL DEMOS AND SCREENSHOTS CAPTURED SUCCESSFULLY!');
} finally {
  try { ws?.close(); } catch { /* ignore */ }
  chrome.kill('SIGKILL');
  fs.rmSync(`/tmp/chrome-demos-${CDP_PORT}`, { recursive: true, force: true });
}
