#!/usr/bin/env node
/**
 * Deterministic 60fps Animated CLI Terminal Demo Renderer for Zoth AutoBot v4.3.0.
 *
 * Pipeline (zero third-party Node deps — Node >= 22 + system Chrome + ffmpeg + claude-motion sfx):
 *   1. Runs claude-motion procedural audio engine (cli_cue_sheet.py -> -14.0 LUFS WAV).
 *   2. Serves scripts/media/terminal_demo.html + local offline Inter/JetBrains fonts via loopback HTTP.
 *   3. Drives headless Chrome CDP frame-by-frame calling window.renderFrame(t) for 720 frames (12s @ 60fps).
 *   4. Pipes frames into ffmpeg (1280x720, H.264 yuv420p, bt709, +faststart).
 *   5. Muxes procedural -14.0 LUFS AAC stereo audio -> docs/media/demo-cli-terminal.mp4 (+ public/media/).
 *   6. Generates crisp palette-optimized 800x450 GIF (<= 2.4 MB) -> docs/media/demo-cli-terminal.gif.
 */

import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import http from 'node:http';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(__dirname, '..', '..');
const TIMELINE_PATH = path.join(__dirname, 'cli_timeline.json');
const HTML_PATH = path.join(__dirname, 'terminal_demo.html');
const CUE_SHEET_PATH = path.join(__dirname, 'cli_cue_sheet.py');
const SFX_PARENT = '/home/zoth/.gemini/config/skills/claude-motion/scripts';
const FONTS_DIR = '/home/zoth/NullAITech/zoth-studio-v2/public/fonts';

const DOCS_MEDIA = path.join(REPO, 'docs', 'media');
const PUB_MEDIA = path.join(REPO, 'public', 'media');
fs.mkdirSync(DOCS_MEDIA, { recursive: true });
fs.mkdirSync(PUB_MEDIA, { recursive: true });

const tl = JSON.parse(fs.readFileSync(TIMELINE_PATH, 'utf8'));
const FPS = tl.fps || 60;
const DURATION = tl.duration || 12.0;
const TOTAL_FRAMES = Math.round(DURATION * FPS);
const WIDTH = tl.width || 1280;
const HEIGHT = tl.height || 720;

const TMP_DIR = '/tmp/zoth-autobot-cli-demo-build';
fs.mkdirSync(TMP_DIR, { recursive: true });
const WAV_PATH = path.join(TMP_DIR, 'cli-sfx.wav');
const VIDEO_SILENT = path.join(TMP_DIR, 'cli-video-silent.mp4');
const MP4_DOCS = path.join(DOCS_MEDIA, 'demo-cli-terminal.mp4');
const MP4_PUB = path.join(PUB_MEDIA, 'demo-cli-terminal.mp4');
const GIF_DOCS = path.join(DOCS_MEDIA, 'demo-cli-terminal.gif');
const PALETTE_PATH = path.join(TMP_DIR, 'cli-palette.png');

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// Step 1: Synthesize -14.0 LUFS Procedural Typing & Chime Soundtrack
console.log('[cli-demo] 1/4 Synthesizing -14.0 LUFS procedural audio via claude-motion/scripts/sfx...');
const sfxOut = execFileSync(
  'python3',
  ['-m', 'sfx', CUE_SHEET_PATH, '--timeline', TIMELINE_PATH, '--out', WAV_PATH],
  {
    cwd: REPO,
    env: { ...process.env, PYTHONPATH: SFX_PARENT },
    encoding: 'utf8',
  }
);
console.log('[cli-demo] sfx:', sfxOut.trim());

// Step 2: Tiny loopback HTTP server for terminal_demo.html + offline Inter/JetBrains fonts
const server = http.createServer((req, res) => {
  const urlPath = (req.url || '/').split('?')[0];
  if (urlPath === '/' || urlPath === '/terminal_demo.html') {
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
const CDP_PORT = 9480 + Math.floor(Math.random() * 250);

// Step 3: Launch headless Chrome & stream deterministic frames into ffmpeg
console.log(`[cli-demo] 2/4 Rendering ${TOTAL_FRAMES} deterministic frames (${WIDTH}x${HEIGHT} @ ${FPS}fps)...`);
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
    `--user-data-dir=/tmp/chrome-cli-demo-${CDP_PORT}`,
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

  await send('Page.navigate', { url: `http://127.0.0.1:${HTTP_PORT}/terminal_demo.html` });
  await sleep(500);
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
      '-crf', '21',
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
    await evaluate(`window.renderFrame(${t.toFixed(6)}, ${FPS})`);
    const snap = await send('Page.captureScreenshot', { format: 'jpeg', quality: 96 });
    const buf = Buffer.from(snap.result.data, 'base64');

    if (!ff.stdin.write(buf)) {
      await new Promise((r) => ff.stdin.once('drain', r));
    }

    if ((f + 1) % 180 === 0 || f === TOTAL_FRAMES - 1) {
      const elapsed = ((Date.now() - tStart) / 1000).toFixed(1);
      console.log(`[cli-demo]   frame ${f + 1}/${TOTAL_FRAMES} (${elapsed}s)`);
    }
  }

  ff.stdin.end();
  await ffExit;
} finally {
  try { ws?.close(); } catch { /* ignore */ }
  chrome.kill('SIGKILL');
  server.close();
  fs.rmSync(`/tmp/chrome-cli-demo-${CDP_PORT}`, { recursive: true, force: true });
}

// Step 4: Mux video + -14.0 LUFS procedural audio
console.log('[cli-demo] 3/4 Muxing H.264 video + -14.0 LUFS AAC stereo soundtrack...');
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

// Guard MP4 <= 1.6 MB target (tighten CRF if needed)
let mp4Size = fs.statSync(MP4_DOCS).size;
if (mp4Size > 1.6 * 1024 * 1024) {
  console.log(`[cli-demo]   MP4 ${(mp4Size / 1e6).toFixed(2)}MB > 1.6MB, re-encoding at CRF 24...`);
  const tightened = path.join(TMP_DIR, 'cli-tight.mp4');
  execFileSync(
    'ffmpeg',
    [
      '-y', '-loglevel', 'error',
      '-i', MP4_DOCS,
      '-c:v', 'libx264', '-preset', 'medium', '-crf', '24',
      '-pix_fmt', 'yuv420p', '-color_range', 'tv',
      '-colorspace', 'bt709', '-color_primaries', 'bt709', '-color_trc', 'bt709',
      '-c:a', 'copy', '-movflags', '+faststart',
      tightened,
    ],
    { stdio: 'inherit' }
  );
  fs.renameSync(tightened, MP4_DOCS);
  mp4Size = fs.statSync(MP4_DOCS).size;
}
fs.copyFileSync(MP4_DOCS, MP4_PUB);

// Step 5: Generate crisp palette-optimized 800x450 GIF (<= 2.4 MB)
console.log('[cli-demo] 4/4 Encoding palette-optimized 800x450 GIF...');
const makeGif = (fpsVal, colors, dither) => {
  const vfPal = `fps=${fpsVal},scale=800:-1:flags=lanczos,palettegen=max_colors=${colors}:stats_mode=diff`;
  const vfUse = `fps=${fpsVal},scale=800:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=${dither}:diff_mode=rectangle`;
  execFileSync('ffmpeg', ['-y', '-loglevel', 'error', '-i', MP4_DOCS, '-vf', vfPal, PALETTE_PATH]);
  execFileSync('ffmpeg', [
    '-y', '-loglevel', 'error', '-i', MP4_DOCS, '-i', PALETTE_PATH,
    '-lavfi', vfUse, '-gifflags', '+transdiff+offsetting', GIF_DOCS,
  ]);
};

makeGif(15, 128, 'bayer:bayer_scale=4');
let gifSize = fs.statSync(GIF_DOCS).size;
if (gifSize > 2.4 * 1024 * 1024) {
  console.log(`[cli-demo]   GIF ${(gifSize / 1e6).toFixed(2)}MB > 2.4MB, tightening palette (96 colors, 12fps)...`);
  makeGif(12, 96, 'bayer:bayer_scale=5');
  gifSize = fs.statSync(GIF_DOCS).size;
}
if (gifSize > 2.4 * 1024 * 1024) {
  console.log(`[cli-demo]   GIF ${(gifSize / 1e6).toFixed(2)}MB > 2.4MB, tightening to 72-color flat palette...`);
  makeGif(12, 72, 'none');
  gifSize = fs.statSync(GIF_DOCS).size;
}

console.log('[cli-demo] DONE!');
console.log(`  MP4: ${MP4_DOCS} (${(mp4Size / 1e6).toFixed(2)} MB)`);
console.log(`  GIF: ${GIF_DOCS} (${(gifSize / 1e6).toFixed(2)} MB)`);
