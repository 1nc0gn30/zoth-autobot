#!/usr/bin/env node
/**
 * Deterministic 60fps Launch Showreel Renderer for Zoth AutoBot v4.2.0.
 *
 * Pipeline (zero third-party Node deps — Node >= 22 + system Chrome + ffmpeg + claude-motion sfx):
 *   1. Runs claude-motion procedural audio engine (cue_sheet.py -> -14 LUFS WAV).
 *   2. Serves scripts/media/showreel.html + local offline Inter/JetBrains fonts via loopback HTTP.
 *   3. Drives headless Chrome CDP frame-by-frame calling window.renderFrame(t) for 900 exact frames (15s @ 60fps).
 *   4. Pipes PNG frames straight into ffmpeg (H.264, yuv420p, CRF 20, faststart) & saves Frame 0 poster PNG.
 *   5. Muxes procedural -14 LUFS soundtrack (AAC 192k stereo) -> docs/media/ + public/media/.
 *   6. Generates crisp palette-optimized 800x450 15fps GIF (<= 3.5 MB) -> docs/media/zoth-autobot-showreel.gif.
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '..', '..');
const TIMELINE_PATH = path.join(__dirname, 'timeline.json');
const HTML_PATH = path.join(__dirname, 'showreel.html');
const CUE_SHEET_PATH = path.join(__dirname, 'cue_sheet.py');
const SFX_PARENT = '/home/zoth/.gemini/config/skills/claude-motion/scripts';
const FONTS_DIR = '/home/zoth/NullAITech/zoth-studio-v2/public/fonts';

const DOCS_MEDIA = path.join(REPO, 'docs', 'media');
const PUB_MEDIA = path.join(REPO, 'public', 'media');
fs.mkdirSync(DOCS_MEDIA, { recursive: true });
fs.mkdirSync(PUB_MEDIA, { recursive: true });

const tl = JSON.parse(fs.readFileSync(TIMELINE_PATH, 'utf8'));
const FPS = tl.fps || 60;
const DURATION = tl.duration || 15.0;
const TOTAL_FRAMES = Math.round(DURATION * FPS);
const WIDTH = tl.width || 1280;
const HEIGHT = tl.height || 720;

const TMP_DIR = '/tmp/zoth-autobot-showreel-build';
fs.mkdirSync(TMP_DIR, { recursive: true });
const WAV_PATH = path.join(TMP_DIR, 'sfx.wav');
const VIDEO_SILENT = path.join(TMP_DIR, 'video-silent.mp4');
const MP4_DOCS = path.join(DOCS_MEDIA, 'zoth-autobot-showreel.mp4');
const MP4_PUB = path.join(PUB_MEDIA, 'zoth-autobot-showreel.mp4');
const POSTER_DOCS = path.join(DOCS_MEDIA, 'zoth-autobot-showreel-poster.png');
const POSTER_PUB = path.join(PUB_MEDIA, 'zoth-autobot-showreel-poster.png');
const GIF_DOCS = path.join(DOCS_MEDIA, 'zoth-autobot-showreel.gif');
const PALETTE_PATH = path.join(TMP_DIR, 'palette.png');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Step 1: Synthesize -14 LUFS Procedural Soundtrack via claude-motion sfx
console.log('[showreel] 1/4 Synthesizing -14 LUFS procedural soundtrack via claude-motion/scripts/sfx...');
const sfxOut = execFileSync(
  'python3',
  ['-m', 'sfx', CUE_SHEET_PATH, '--timeline', TIMELINE_PATH, '--out', WAV_PATH],
  {
    cwd: REPO,
    env: { ...process.env, PYTHONPATH: SFX_PARENT },
    encoding: 'utf8',
  }
);
console.log('[showreel] sfx:', sfxOut.trim());

// Step 2: Start tiny loopback HTTP server for showreel.html + offline fonts
const server = http.createServer((req, res) => {
  const urlPath = (req.url || '/').split('?')[0];
  if (urlPath === '/' || urlPath === '/showreel.html') {
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end(fs.readFileSync(HTML_PATH));
    return;
  }
  if (urlPath.startsWith('/fonts/')) {
    const fname = path.basename(urlPath);
    const fpath = path.join(FONTS_DIR, fname);
    if (fs.existsSync(fpath)) {
      res.writeHead(200, { 'Content-Type': 'font/woff2' });
      res.end(fs.readFileSync(fpath));
      return;
    }
  }
  res.writeHead(404);
  res.end('Not found');
});

await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
const HTTP_PORT = server.address().port;
const CDP_PORT = 9420 + Math.floor(Math.random() * 300);

// Step 3: Launch headless Chrome & stream exact 60fps PNG frames into ffmpeg
console.log(`[showreel] 2/4 Rendering ${TOTAL_FRAMES} deterministic frames (${WIDTH}x${HEIGHT} @ ${FPS}fps)...`);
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
    `--window-size=${WIDTH},${HEIGHT}`,
    `--user-data-dir=/tmp/chrome-showreel-${CDP_PORT}`,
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
  if (!ws) throw new Error('Failed to connect to headless Chrome CDP');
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

let ff;
try {
  await connectCDP();
  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: WIDTH,
    height: HEIGHT,
    deviceScaleFactor: 1,
    mobile: false,
  });

  await send('Page.navigate', { url: `http://127.0.0.1:${HTTP_PORT}/showreel.html` });
  await sleep(600);
  await evaluate('document.fonts.ready.then(() => true)');
  await sleep(150);

  ff = spawn(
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
      '-crf', '20',
      '-pix_fmt', 'yuv420p',
      '-color_range', 'tv',
      '-colorspace', 'bt709',
      '-color_primaries', 'bt709',
      '-color_trc', 'bt709',
      '-movflags', '+faststart',
      VIDEO_SILENT,
    ],
    { stdio: ['pipe', 'inherit', 'inherit'] }
  );

  const ffExit = new Promise((resolve, reject) => {
    ff.on('exit', (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg exited ${code}`))));
  });

  const tStart = Date.now();
  for (let f = 0; f < TOTAL_FRAMES; f++) {
    const t = f / FPS;
    await evaluate(`window.renderFrame(${t.toFixed(6)}, ${FPS}, ${DURATION})`);
    if (f === 0) {
      const pngSnap = await send('Page.captureScreenshot', { format: 'png' });
      const pngBuf = Buffer.from(pngSnap.result.data, 'base64');
      fs.writeFileSync(POSTER_DOCS, pngBuf);
      fs.copyFileSync(POSTER_DOCS, POSTER_PUB);
    }
    const snap = await send('Page.captureScreenshot', { format: 'jpeg', quality: 96 });
    const buf = Buffer.from(snap.result.data, 'base64');

    if (!ff.stdin.write(buf)) {
      await new Promise((r) => ff.stdin.once('drain', r));
    }

    if ((f + 1) % 150 === 0 || f === TOTAL_FRAMES - 1) {
      const elapsed = ((Date.now() - tStart) / 1000).toFixed(1);
      console.log(`[showreel]   frame ${f + 1}/${TOTAL_FRAMES} (${elapsed}s)`);
    }
  }

  ff.stdin.end();
  await ffExit;
} finally {
  try { ws?.close(); } catch { /* ignore */ }
  chrome.kill('SIGKILL');
  server.close();
  fs.rmSync(`/tmp/chrome-showreel-${CDP_PORT}`, { recursive: true, force: true });
}

// Step 4: Mux video + -14 LUFS procedural audio
console.log('[showreel] 3/4 Muxing H.264 video + -14 LUFS AAC stereo soundtrack...');
execFileSync(
  'ffmpeg',
  [
    '-y',
    '-loglevel', 'error',
    '-i', VIDEO_SILENT,
    '-i', WAV_PATH,
    '-map', '0:v:0',
    '-map', '1:a:0',
    '-c:v', 'copy',
    '-c:a', 'aac',
    '-b:a', '192k',
    '-ar', '48000',
    '-ac', '2',
    '-movflags', '+faststart',
    '-shortest',
    MP4_DOCS,
  ],
  { stdio: 'inherit' }
);
fs.copyFileSync(MP4_DOCS, MP4_PUB);

// Step 5: Generate crisp palette-optimized 800x450 15fps GIF (<= 3.5 MB)
console.log('[showreel] 4/4 Encoding palette-optimized 800x450 15fps GIF...');
const makeGif = (fpsVal, widthVal, colors, dither) => {
  const vfPal = `fps=${fpsVal},scale=${widthVal}:-1:flags=lanczos,palettegen=max_colors=${colors}:stats_mode=diff`;
  const vfUse = `fps=${fpsVal},scale=${widthVal}:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=${dither}:diff_mode=rectangle`;
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', MP4_DOCS, '-vf', vfPal, PALETTE_PATH]);
  execFileSync('ffmpeg', [
    '-y', '-loglevel', 'error', '-i', MP4_DOCS, '-i', PALETTE_PATH,
    '-lavfi', vfUse, '-gifflags', '+transdiff+offsetting', GIF_DOCS,
  ]);
};

makeGif(15, 800, 128, 'bayer:bayer_scale=4');
let gifSize = fs.statSync(GIF_DOCS).size;
if (gifSize > 3.5 * 1024 * 1024) {
  console.log(`[showreel]   GIF ${(gifSize / 1e6).toFixed(2)}MB > 3.5MB, tightening palette (96 colors, bayer_scale=5)...`);
  makeGif(15, 800, 96, 'bayer:bayer_scale=5');
  gifSize = fs.statSync(GIF_DOCS).size;
}
if (gifSize > 3.5 * 1024 * 1024) {
  console.log(`[showreel]   GIF ${(gifSize / 1e6).toFixed(2)}MB > 3.5MB, tightening to crisp 72-color flat palette...`);
  makeGif(15, 800, 72, 'none');
  gifSize = fs.statSync(GIF_DOCS).size;
}
if (gifSize > 3.5 * 1024 * 1024) {
  console.log(`[showreel]   GIF ${(gifSize / 1e6).toFixed(2)}MB > 3.5MB, tightening to 48-color flat palette...`);
  makeGif(15, 800, 48, 'none');
  gifSize = fs.statSync(GIF_DOCS).size;
}

const mp4Size = fs.statSync(MP4_DOCS).size;
const posterSize = fs.statSync(POSTER_DOCS).size;
console.log(`[showreel] DONE!`);
console.log(`  MP4:    ${MP4_DOCS} (${(mp4Size / 1e6).toFixed(2)} MB)`);
console.log(`  GIF:    ${GIF_DOCS} (${(gifSize / 1e6).toFixed(2)} MB)`);
console.log(`  Poster: ${POSTER_DOCS} (${(posterSize / 1e3).toFixed(1)} KB)`);
