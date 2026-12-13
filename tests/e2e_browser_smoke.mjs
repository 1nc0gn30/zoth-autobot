#!/usr/bin/env node
/**
 * Zero-dependency Headless Chrome CDP Interactive E2E Smoke Suite for Zoth AutoBot.
 * Exercises tabs, theme toggle, What-If simulator presets, blueprint editor, and checks
 * zero console errors, zero uncaught page errors, and zero horizontal overflow.
 *
 * Usage: node tests/e2e_browser_smoke.mjs --base http://127.0.0.1:8192
 */
import { spawn } from 'node:child_process';
import assert from 'node:assert/strict';

const baseIdx = process.argv.indexOf('--base');
const BASE = (baseIdx !== -1 && process.argv[baseIdx + 1] ? process.argv[baseIdx + 1] : 'http://127.0.0.1:8192').replace(/\/$/, '');
const PORT = 9350 + Math.floor(Math.random() * 400);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const chrome = spawn(
    'google-chrome',
    [
      '--headless=new',
      '--no-sandbox',
      '--disable-gpu',
      '--disable-dev-shm-usage',
      `--remote-debugging-port=${PORT}`,
      '--window-size=1440,900',
      'about:blank',
    ],
    { stdio: 'ignore' },
  );

  let ws = null;
  try {
    let wsUrl = null;
    for (let i = 0; i < 40; i++) {
      try {
        const targets = await fetch(`http://127.0.0.1:${PORT}/json`).then((r) => r.json());
        const page = targets.find((t) => t.type === 'page');
        if (page) {
          wsUrl = page.webSocketDebuggerUrl;
          break;
        }
      } catch {}
      await sleep(150);
    }
    assert.ok(wsUrl, 'Failed to connect to headless Chrome CDP target');

    ws = new WebSocket(wsUrl);
    await new Promise((res, rej) => {
      ws.addEventListener('open', res, { once: true });
      ws.addEventListener('error', rej, { once: true });
    });

    const consoleErrors = [];
    const pageErrors = [];
    let nextId = 1;
    const pending = new Map();

    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && pending.has(msg.id)) {
        const { res, rej } = pending.get(msg.id);
        pending.delete(msg.id);
        msg.error ? rej(new Error(msg.error.message || JSON.stringify(msg.error))) : res(msg.result);
      } else if (msg.method === 'Runtime.consoleAPICalled' && msg.params?.type === 'error') {
        consoleErrors.push(msg.params.args.map((a) => a.value ?? a.description ?? '').join(' '));
      } else if (msg.method === 'Runtime.exceptionThrown') {
        pageErrors.push(msg.params?.exceptionDetails?.text || 'Uncaught exception');
      }
    });

    const send = (method, params = {}) =>
      new Promise((res, rej) => {
        const id = nextId++;
        pending.set(id, { res, rej });
        ws.send(JSON.stringify({ id, method, params }));
      });

    const evalVal = async (expression) => {
      const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
      if (r.exceptionDetails) {
        throw new Error(`Eval failed: ${r.exceptionDetails.text}`);
      }
      return r.result?.value;
    };

    await send('Page.enable');
    await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });

    // 1. Navigate to workstation & verify initial radar render
    await send('Page.navigate', { url: `${BASE}/` });
    await sleep(1800);

    const init = await evalVal(`({
      engineLoaded: Boolean(window.ZothAutoBotEngine && window.ZothAutoBotEngine.offlineSimulate),
      title: document.title,
      sessions: document.querySelectorAll('.session-card').length,
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      theme: document.documentElement.getAttribute('data-theme'),
    })`);
    assert.equal(init.engineLoaded, true, 'ZothAutoBotEngine not loaded');
    assert.ok(init.sessions >= 1, 'Expected at least 1 session card rendered');
    assert.equal(init.overflow, 0, `Horizontal overflow on Radar tab: ${init.overflow}px`);

    // 1b. Click 📋 Brief & ▶ Replay inside Tab 01 Live Inspector & verify brief toast + chronological checkpoints
    const hasBriefBtn = await evalVal(`Boolean(document.querySelector('[data-copy-brief]'))`);
    assert.equal(hasBriefBtn, true, 'Missing 1-click Context Handoff Brief button ([data-copy-brief])');
    await evalVal(`document.querySelector('[data-copy-brief]')?.click()`);
    await sleep(350);
    await evalVal(`document.querySelector('[data-replay-session]')?.click()`);
    await sleep(600);
    const replaySteps = await evalVal(`document.querySelectorAll('#replay-drawer .replay-step').length`);
    assert.ok(replaySteps >= 2, `Expected >= 2 trajectory replay steps, got ${replaySteps}`);

    // 1c. Exercise session search & sort controls in Tab 01 Radar
    await evalVal(`(() => {
      const sel = document.querySelector('#session-sort');
      if (sel) { sel.value = 'fill'; sel.dispatchEvent(new Event('change')); }
      const inp = document.querySelector('#session-search');
      if (inp) { inp.value = 'zzz-unlikely-match-token'; inp.dispatchEvent(new Event('input')); }
    })()`);
    await sleep(200);
    const filteredEmpty = await evalVal(`document.querySelectorAll('.session-card').length`);
    assert.equal(filteredEmpty, 0, 'Session search did not filter unmatched query to 0');
    await evalVal(`(() => {
      const inp = document.querySelector('#session-search');
      if (inp) { inp.value = ''; inp.dispatchEvent(new Event('input')); }
    })()`);
    await sleep(200);

    // 1d. Click ⚗ Lab handoff button & verify Tab 02 opens with populated prompt + sweep SVG
    await evalVal(`document.querySelector('[data-send-to-lab]')?.click()`);
    await sleep(900);
    const labActive = await evalVal(`document.querySelector('#tab-lab')?.getAttribute('aria-selected')`);
    assert.equal(labActive, 'true', 'Send-to-Lab handoff did not activate Calibration Lab tab');
    const handoffSweep = await evalVal(`Boolean(document.querySelector('#sim-sweep-box svg.sweep-svg polyline'))`);
    assert.equal(handoffSweep, true, 'Send-to-Lab handoff did not auto-render sensitivity sweep');
    await evalVal(`document.querySelector('[data-tab="radar"]')?.click()`);
    await sleep(250);

    // 1e. Open topbar ⚡ Alerts drawer & verify it opens cleanly
    await evalVal(`document.querySelector('#btn-alerts-toggle')?.click()`);
    await sleep(200);
    const drawerOpen = await evalVal(`!document.querySelector('#alerts-drawer')?.classList.contains('is-hidden')`);
    assert.equal(drawerOpen, true, 'Transition Alerts drawer did not open');
    await evalVal(`document.querySelector('#btn-close-alerts')?.click()`);
    await sleep(150);

    // 2. Toggle Dark <-> Ivory Light theme
    await evalVal(`document.querySelector('#btn-theme-toggle')?.click()`);
    await sleep(150);
    const toggledTheme = await evalVal(`document.documentElement.getAttribute('data-theme')`);
    assert.notEqual(toggledTheme, init.theme, 'Theme toggle did not switch data-theme');

    // 3. Switch to Tab 02 Calibration Lab & test interactive What-If Simulator presets
    await evalVal(`document.querySelector('[data-tab="lab"]')?.click()`);
    await sleep(600);
    const proofsOk = await evalVal(`document.body.innerText.includes('PASS')`);
    assert.equal(proofsOk, true, 'Calibration proof suite PASS markers missing');

    await evalVal(`document.querySelector('[data-sim-preset="qa"]')?.click()`);
    await sleep(500);
    const qaDecision = await evalVal(`document.querySelector('#sim-decision-badge')?.textContent?.trim() || ''`);
    assert.equal(qaDecision, 'HOLD_OBSERVE', `Expected QA preset HOLD_OBSERVE, got ${qaDecision}`);

    await evalVal(`document.querySelector('[data-sim-preset="muse"]')?.click()`);
    await sleep(500);
    const museDecision = await evalVal(`document.querySelector('#sim-decision-badge')?.textContent?.trim() || ''`);
    assert.equal(museDecision, 'FORGE_BOT', `Expected Muse preset FORGE_BOT, got ${museDecision}`);

    // 3b. Click Sweep Tipping Curve inside Tab 02 Simulator & verify SVG curve renders
    await evalVal(`document.querySelector('#btn-sim-sweep')?.click()`);
    await sleep(700);
    const sweepSvg = await evalVal(`Boolean(document.querySelector('#sim-sweep-box svg.sweep-svg polyline'))`);
    assert.equal(sweepSvg, true, 'Sensitivity tipping curve SVG did not render');

    // 4. Switch to Tab 03 Bot Fleet Studio, Media, Auto-Router, Backfill & Builder
    await evalVal(`document.querySelector('[data-tab="fleet"]')?.click()`);
    await sleep(400);
    const analyticsCards = await evalVal(`document.querySelectorAll('#analytics-grid .analytics-card').length`);
    assert.equal(analyticsCards, 4, `Expected 4 analytics cards in Tab 03, got ${analyticsCards}`);
    const studioControlsOk = await evalVal(`Boolean(document.querySelector('#bot-archetype-filter') && document.querySelector('#bot-sort') && document.querySelector('[data-bot-view="cards"]') && document.querySelector('[data-bot-view="table"]') && document.querySelector('#btn-import-bot') && document.querySelector('#fleet-pagination'))`);
    assert.equal(studioControlsOk, true, 'Missing v4.1.0 scalable Bot Fleet Studio controls');
    const botCards = await evalVal(`document.querySelectorAll('#fleet-grid .fleet-card').length`);
    assert.ok(botCards >= 1, `Expected >= 1 bot card in Tab 03 Bot Fleet Studio, got ${botCards}`);
    assert.ok(botCards <= 12, `Expected default paginated Cards view <= 12 cards, got ${botCards}`);

    // 4a. Toggle Cards <-> Compact Table view and verify table rows & zero overflow
    await evalVal(`document.querySelector('[data-bot-view="table"]')?.click()`);
    await sleep(200);
    const tableRows = await evalVal(`document.querySelectorAll('#fleet-grid table.fleet-table tbody tr').length`);
    assert.ok(tableRows >= 1, `Expected >= 1 row in Compact Table view, got ${tableRows}`);
    const tableOverflow = await evalVal(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
    assert.equal(tableOverflow, 0, `Horizontal overflow in Compact Table view: ${tableOverflow}px`);
    await evalVal(`document.querySelector('[data-bot-view="cards"]')?.click()`);
    await sleep(200);

    const integCards = await evalVal(`document.querySelectorAll('#integration-grid .fleet-card').length`);
    assert.equal(integCards, 3, `Expected 3 runtime integration cards (AGY/Hermes/Muse), got ${integCards}`);

    // 4b. Inspect first bot dossier & verify Brain Summary, Header Actions & Media Filters
    await evalVal(`document.querySelector('[data-inspect-bot]')?.click()`);
    await sleep(600);
    const dossierCheck = await evalVal(`({
      open: !document.querySelector('#bot-dossier-panel')?.classList.contains('is-hidden'),
      hasCopyCtx: Boolean(document.querySelector('[data-dossier-copy-context]')),
      hasExportMd: Boolean(document.querySelector('[data-dossier-export-md]')),
      hasExportJson: Boolean(document.querySelector('[data-dossier-export-json]')),
      hasClone: Boolean(document.querySelector('[data-dossier-clone]')),
      hasEdit: Boolean(document.querySelector('#bot-dossier-panel [data-edit-bot]')),
      hasBrain: Boolean(document.querySelector('#dossier-brain-panel')),
      mediaPills: document.querySelectorAll('#dossier-media-filter-bar [data-media-filter]').length,
      overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
    })`);
    assert.equal(dossierCheck.open, true, 'Bot Work & Media Dossier did not open');
    assert.equal(dossierCheck.hasCopyCtx, true, 'Dossier missing Copy Context button');
    assert.equal(dossierCheck.hasExportMd, true, 'Dossier missing Export .md button');
    assert.equal(dossierCheck.hasExportJson, true, 'Dossier missing Export .json button');
    assert.equal(dossierCheck.hasClone, true, 'Dossier missing Clone button');
    assert.equal(dossierCheck.hasEdit, true, 'Dossier missing Edit Bot button');
    assert.equal(dossierCheck.hasBrain, true, 'Dossier missing Bot Brain Summary panel');
    assert.equal(dossierCheck.mediaPills, 6, `Expected 6 media filter pills, got ${dossierCheck.mediaPills}`);
    assert.equal(dossierCheck.overflow, 0, `Horizontal overflow with Bot Dossier open: ${dossierCheck.overflow}px`);
    await evalVal(`document.querySelector('[data-dossier-copy-context]')?.click()`);
    await evalVal(`document.querySelector('#dossier-media-filter-bar [data-media-filter="image"]')?.click()`);
    await sleep(150);
    await evalVal(`document.querySelector('#btn-close-dossier')?.click()`);
    await sleep(150);

    // Test Activity Feed, Trash (with Empty Trash button), and Bot Builder sub-tabs
    await evalVal(`document.querySelector('[data-studio-view="activity"]')?.click()`);
    await sleep(150);
    assert.equal(await evalVal(`!document.querySelector('#studio-panel-activity')?.classList.contains('is-hidden')`), true, 'Activity Feed sub-tab did not open');
    await evalVal(`document.querySelector('[data-studio-view="trash"]')?.click()`);
    await sleep(150);
    assert.equal(await evalVal(`!document.querySelector('#studio-panel-trash')?.classList.contains('is-hidden') && Boolean(document.querySelector('#btn-empty-trash'))`), true, 'Trash sub-tab or Empty Trash button missing');
    await evalVal(`document.querySelector('[data-studio-view="builder"]')?.click()`);
    await sleep(150);
    assert.equal(await evalVal(`Boolean(document.querySelector('#bot-builder-form') && document.querySelector('#bb-name') && document.querySelector('#btn-bb-harvest'))`), true, 'Custom Bot Builder form missing');
    await evalVal(`document.querySelector('[data-studio-view="active"]')?.click()`);
    await sleep(150);

    // 4c. Test Auto-Route Quick Presets & Copy Injectable Context button
    const routePresetsCount = await evalVal(`document.querySelectorAll('[data-route-preset]').length`);
    assert.equal(routePresetsCount, 3, `Expected 3 Auto-Route quick presets, got ${routePresetsCount}`);
    await evalVal(`document.querySelector('[data-route-preset="autobot"]')?.click()`);
    await sleep(500);
    const routeAutobot = await evalVal(`({
      visible: !document.querySelector('#route-test-result')?.classList.contains('is-hidden'),
      hasPre: Boolean(document.querySelector('#route-test-result .route-context-pre')),
      hasCopyBtn: Boolean(document.querySelector('#btn-copy-route-context')),
    })`);
    assert.equal(routeAutobot.visible, true, 'Auto-Route autobot preset did not render result');
    if (routeAutobot.hasPre) {
      assert.equal(routeAutobot.hasCopyBtn, true, 'Missing Copy Injectable Context button when context is present');
      await evalVal(`document.querySelector('#btn-copy-route-context')?.click()`);
    }
    await evalVal(`document.querySelector('[data-route-preset="qa"]')?.click()`);
    await sleep(450);
    const routeVisible = await evalVal(`!document.querySelector('#route-test-result')?.classList.contains('is-hidden')`);
    assert.equal(routeVisible, true, 'Auto-Route Q&A preset result did not render');
    const peerNodes = await evalVal(`document.querySelectorAll('#peer-fleet-grid .fleet-card').length`);
    assert.ok(peerNodes >= 1, `Expected >= 1 peer node card in Tab 03, got ${peerNodes}`);
    const archCards = await evalVal(`document.querySelectorAll('#archetype-grid .fleet-card').length`);
    assert.equal(archCards, 8, `Expected 8 archetype cards, got ${archCards}`);

    // 5. Switch to Tab 04 Policy, Audit Ledger & System Doctor
    await evalVal(`document.querySelector('[data-tab="policy"]')?.click()`);
    await sleep(300);
    const policyHasForm = await evalVal(`Boolean(document.querySelector('#policy-form') && document.querySelector('#snooze-form') && document.querySelector('#btn-export-ledger-csv') && document.querySelector('#btn-backup-state') && document.querySelector('#btn-restore-state') && document.querySelector('#pol-webhook-url') && document.querySelector('#btn-test-webhook'))`);
    assert.equal(policyHasForm, true, 'Policy/Snooze/Ledger/Backup/Webhook controls missing in Tab 04');
    await evalVal(`document.querySelector('[data-policy-preset="strict"]')?.click()`);
    await sleep(150);
    const presetSpawn = await evalVal(`document.querySelector('#pol-spawn-val')?.textContent?.trim()`);
    assert.equal(presetSpawn, '0.76', `Expected Strict preset 0.76, got ${presetSpawn}`);
    await evalVal(`document.querySelector('#btn-run-doctor')?.click()`);
    await sleep(700);
    const doctorItems = await evalVal(`document.querySelectorAll('#doctor-grid .doctor-item').length`);
    assert.ok(doctorItems >= 3, `Expected >= 3 doctor check cards, got ${doctorItems}`);

    // 6. Tablet (820px) & Mobile (390px) overflow checks across Fleet Studio & Radar
    await send('Emulation.setDeviceMetricsOverride', { width: 820, height: 1024, deviceScaleFactor: 1, mobile: false });
    await evalVal(`document.querySelector('[data-tab="fleet"]')?.click()`);
    await sleep(300);
    const tabletOverflow = await evalVal(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
    assert.equal(tabletOverflow, 0, `Tablet (820px) horizontal overflow on Tab 03: ${tabletOverflow}px`);

    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
    await evalVal(`document.querySelector('[data-bot-view="table"]')?.click()`);
    await sleep(250);
    const mobFleetOverflow = await evalVal(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
    assert.equal(mobFleetOverflow, 0, `Mobile (390px) horizontal overflow on Tab 03 Table view: ${mobFleetOverflow}px`);
    await evalVal(`document.querySelector('[data-tab="radar"]')?.click()`);
    await sleep(350);
    const mobOverflow = await evalVal(`document.documentElement.scrollWidth - document.documentElement.clientWidth`);
    assert.equal(mobOverflow, 0, `Mobile horizontal overflow: ${mobOverflow}px`);

    assert.deepEqual(consoleErrors, [], `Unexpected browser console errors: ${consoleErrors.join('; ')}`);
    assert.deepEqual(pageErrors, [], `Unexpected browser page errors: ${pageErrors.join('; ')}`);

    console.log(JSON.stringify({
      ok: true,
      base: BASE,
      sessions: init.sessions,
      qaDecision,
      museDecision,
      archCards,
      desktopOverflow: init.overflow,
      tabletOverflow,
      mobileFleetOverflow: mobFleetOverflow,
      mobileOverflow: mobOverflow,
      consoleErrors: 0,
      pageErrors: 0,
    }, null, 2));
  } finally {
    if (ws) ws.close();
    chrome.kill();
  }
}

main().catch((err) => {
  console.error('E2E smoke failed:', err);
  process.exit(1);
});
