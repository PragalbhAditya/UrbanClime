// Fresh screenshots (mode "shots") or a paced, captioned screen recording (mode "video") of UrbanClime on real data.
// Needs the app on :5173 in API mode with the real-mode API. Usage:
//   NODE_PATH=<repo>/frontend/node_modules node capture.js shots|video <outDir>
const { chromium } = require('playwright');
const fs = require('fs');
const [mode, OUT] = process.argv.slice(2);
const VIDEO = mode === 'video';
const DAY = '2024-06-09';

// Visible cursor, click ripple and a caption pill in the header gap (video only).
const OVERLAY = `addEventListener('DOMContentLoaded', () => {
  const st = document.createElement('style');
  st.textContent = \`
  #__cur{position:fixed;left:-50px;top:-50px;width:22px;height:22px;margin:-11px 0 0 -11px;border-radius:50%;background:rgba(255,255,255,.3);border:2px solid #fff;box-shadow:0 0 0 1px rgba(0,0,0,.6),0 2px 6px rgba(0,0,0,.5);z-index:2147483647;pointer-events:none;transition:transform .12s}
  #__cur.down{transform:scale(.7)}
  .__rip{position:fixed;width:46px;height:46px;margin:-23px 0 0 -23px;border-radius:50%;border:3px solid #f5b82e;z-index:2147483646;pointer-events:none;animation:__r .55s ease-out forwards}
  @keyframes __r{from{transform:scale(.3);opacity:1}to{transform:scale(1.4);opacity:0}}
  #__cap{position:fixed;top:10px;left:440px;max-width:440px;padding:6px 14px;border-radius:999px;background:#f5b82e;color:#14202e;font:700 14px/1.3 -apple-system,system-ui,sans-serif;z-index:2147483647;pointer-events:none;opacity:0;transition:opacity .35s;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}\`;
  document.head.append(st);
  const c = Object.assign(document.createElement('div'), { id: '__cur' });
  const cap = Object.assign(document.createElement('div'), { id: '__cap' });
  document.body.append(c, cap);
  addEventListener('mousemove', e => { c.style.left = e.clientX + 'px'; c.style.top = e.clientY + 'px' }, true);
  addEventListener('mousedown', e => {
    c.classList.add('down');
    const r = Object.assign(document.createElement('div'), { className: '__rip' });
    r.style.left = e.clientX + 'px'; r.style.top = e.clientY + 'px';
    document.body.append(r); setTimeout(() => r.remove(), 600);
  }, true);
  addEventListener('mouseup', () => c.classList.remove('down'), true);
  window.__cap = t => { cap.textContent = t; cap.style.opacity = t ? 1 : 0 };
})`;

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const browser = await chromium.launch();
  const ctx = await browser.newContext({
    viewport: { width: 1440, height: 900 },
    deviceScaleFactor: VIDEO ? 1 : 2,
    ...(VIDEO && { recordVideo: { dir: OUT, size: { width: 1440, height: 900 } } }),
  });
  if (VIDEO) await ctx.addInitScript(OVERLAY);
  const page = await ctx.newPage();
  const t0 = Date.now();
  const marks = [];
  let mx = 720, my = 450;

  const wait = ms => VIDEO ? page.waitForTimeout(ms) : Promise.resolve();
  const settle = async () => { await page.waitForLoadState('networkidle', { timeout: 60_000 }).catch(() => {}); await page.waitForTimeout(VIDEO ? 300 : 1200) };
  const shot = async name => { if (!VIDEO) { await page.evaluate(() => document.activeElement?.blur()); await settle(); await page.screenshot({ path: `${OUT}/${name}.png` }); console.log('shot', name) } };
  const segment = async (name, caption) => {
    marks.push({ name, t: (Date.now() - t0) / 1000 });
    if (VIDEO) await page.evaluate(t => window.__cap(t), caption);
  };
  async function moveTo(x, y, ms = 600) {
    const n = VIDEO ? Math.max(1, Math.round(ms / 25)) : 1;
    for (let i = 1; i <= n; i++) {
      const k = i / n, e = k < 0.5 ? 2 * k * k : 1 - (-2 * k + 2) ** 2 / 2; // ease in-out
      await page.mouse.move(mx + (x - mx) * e, my + (y - my) * e);
      if (VIDEO) await page.waitForTimeout(25);
    }
    mx = x; my = y;
  }
  async function click(loc, pause = 250) {
    await loc.scrollIntoViewIfNeeded();
    const b = await loc.boundingBox();
    await moveTo(b.x + b.width / 2, b.y + b.height / 2);
    await wait(pause);
    await page.mouse.click(mx, my);
  }
  async function clickAt(x, y, pause = 200) { await moveTo(x, y, 400); await wait(pause); await page.mouse.click(x, y) }
  async function scroll(dy, x = 930, y = 520, ms = 1200) {
    if (!VIDEO) return;
    await moveTo(x, y, 400);
    const n = Math.round(ms / 40);
    for (let i = 0; i < n; i++) { await page.mouse.wheel(0, dy / n); await page.waitForTimeout(40) }
  }
  async function dragSlider(loc, from, to, max, ms) { // hour sliders: 0..max
    const b = await loc.boundingBox(), y = b.y + b.height / 2, x = h => b.x + 8 + (b.width - 16) * h / max;
    await moveTo(x(from), y, 500); await page.mouse.down();
    await moveTo(x(to), y, ms); await page.mouse.up();
  }
  const go = name => click(page.getByRole('navigation', { name: 'Modules' }).getByRole('button', { name, exact: true }));
  const mapCenter = async () => { const b = await page.locator('.leaflet-container').first().boundingBox(); return [b.x + b.width / 2, b.y + b.height / 2] };

  // ---- Overview: open the app, pick the hottest modelled day ----
  await page.goto('http://localhost:5173/');
  await page.getByText('Briefing').waitFor({ timeout: 300_000 });
  await settle();
  await segment('01_overview', 'Real data · pick one of 16 Landsat days, 2021–2025');
  const day = page.getByRole('combobox', { name: 'Day' });
  await click(day, 500);
  await day.selectOption(DAY);
  await page.getByText('Briefing').waitFor();
  await settle();
  await segment('01_overview', 'Overview · Patna on 9 June 2024, 14:00 IST');
  await wait(4000);
  await scroll(500); await wait(2500); await scroll(-500, 930, 520, 700);
  await shot('01_overview');

  // ---- Heat Atlas: the day hour by hour, air vs surface, a cell, a hotspot ----
  await go('Heat Atlas');
  await page.locator('img.uc-heat').waitFor();
  await settle();
  await segment('02_heat_atlas', 'Heat Atlas · every hour of the day, every 100 m');
  await shot('02_heat_atlas');
  await wait(1500);
  const hour = page.getByTestId('hour-slider');
  await dragSlider(hour, 14, 6, 23, 2200); await wait(1200);
  await dragSlider(hour, 6, 22, 23, 4000); await wait(1200);
  await dragSlider(hour, 22, 14, 23, 2200); await wait(800);
  await segment('02_heat_atlas', 'Surface temperature vs air temperature (2 m)');
  await click(page.getByText('Air temperature (2 m)', { exact: true }), 300);
  await settle(); await wait(2500);
  await shot('03_heat_atlas_air');
  await click(page.getByText('Surface temperature', { exact: true }), 300);
  await settle();
  await segment('02_heat_atlas', 'Click any 100 m cell, or a ranked hotspot');
  const [cx, cy] = await mapCenter();
  await clickAt(cx - 15, cy - 15, 400);
  await page.getByTestId('cell-info').waitFor().catch(() => {});
  await wait(3000);
  await click(page.getByTestId('hotspot-table').locator('tbody tr').first(), 400);
  await settle(); await wait(3000);
  await shot('04_heat_atlas_hotspot');

  // ---- Heat Vulnerability ----
  await go('Heat Vulnerability');
  const hviRow = page.getByTestId('hvi-table').locator('tbody tr').first();
  await hviRow.waitFor({ timeout: 120_000 });
  await settle();
  await segment('03_vulnerability', 'Heat Vulnerability · heat × people × age × no shade');
  for (let i = 0; i < 3; i++) { await click(page.getByRole('button', { name: 'Zoom out' }), 200); await page.waitForTimeout(600) }
  await settle(); await wait(3000);
  await shot('05_heat_vulnerability');
  await click(hviRow, 500);
  await page.getByTestId('hvi-zone').waitFor();
  await settle(); await wait(2500);
  if (!VIDEO) await page.getByTestId('hvi-zone').evaluate(e => e.scrollIntoView({ block: 'center' }));
  await scroll(350, 420, 600); await wait(3000);
  await shot('06_heat_vulnerability_zone');

  // ---- Thermal Comfort ----
  await go('Thermal Comfort');
  await page.getByTestId('utci-table').waitFor({ timeout: 120_000 });
  await settle();
  await segment('04_thermal_comfort', 'Thermal Comfort · heat stress in sun vs shade');
  await wait(3000);
  await shot('07_thermal_comfort');
  await click(page.getByTestId('shade'), 400); await settle(); await wait(3000);
  await shot('08_thermal_comfort_shade');
  await click(page.getByTestId('shade'), 300); await settle();

  // ---- Heat Forecast and Data Explorer (screenshots only) ----
  if (!VIDEO) {
    await go('Heat Forecast'); await shot('09_heat_forecast');
    await go('Data Explorer'); await shot('10_data_explorer');
  }

  // ---- Cooling Planner: plant trees on a central block, re-run the physics ----
  await go('Cooling Planner');
  await page.getByTestId('draw').waitFor();
  await settle();
  await segment('05_cooling_planner', 'Cooling Planner · pick a measure, draw, re-run');
  await click(page.getByText('Plant trees', { exact: true }), 400);
  await wait(800);
  await click(page.getByRole('button', { name: 'Zoom out' }), 300); await page.waitForTimeout(700);
  await settle();
  await click(page.getByTestId('draw'), 400);
  const [px, py] = await mapCenter();
  for (const [dx, dy] of [[-60, -50], [50, -55], [62, 35], [-5, 58], [-66, 30]]) { await clickAt(px + dx, py + dy, 250); await wait(250) }
  await click(page.getByTestId('finish'), 300);
  await wait(600);
  await click(page.getByTestId('run'), 400);
  await page.getByTestId('whatif-result').waitFor({ timeout: 60_000 });
  await settle();
  await segment('05_cooling_planner', 'Exact re-run of only the edited cells');
  await wait(3500);
  await click(page.locator('label', { hasText: /^Change$/ }), 400);
  await settle(); await wait(3000);
  await shot('11_cooling_planner');
  if (!VIDEO) await page.getByTestId('whatif-result').evaluate(e => e.scrollIntoView({ block: 'start' }));
  await scroll(450, 420, 1200); await wait(4500);
  await shot('12_cooling_planner_result');
  await scroll(-450, 420, 600);

  // ---- Budget Optimizer: four plans for ₹5 crore ----
  await go('Budget Optimizer');
  await page.getByTestId('budget').waitFor();
  await settle();
  await segment('06_budget_optimizer', 'Budget Optimizer · four exact plans for ₹5 crore');
  await click(page.getByTestId('budget'), 300);
  await page.getByTestId('budget').fill('5');
  await click(page.getByTestId('optimize'), 400);
  await page.getByTestId('plan').waitFor({ timeout: 240_000 });
  await settle(); await wait(3500);
  await shot('13_budget_optimizer');
  const tabs = page.getByRole('tab');
  await segment('06_budget_optimizer', 'Compare the plans · unit costs are placeholders');
  for (let i = 1; i < await tabs.count(); i++) {
    await click(tabs.nth(i), 300); await settle(); await wait(3000);
    if (i === 1) await shot('14_budget_optimizer_equity');
  }
  await click(tabs.nth(0), 300); await wait(1000);

  // ---- Validation Lab ----
  await go('Validation Lab');
  await page.getByTestId('ablation').waitFor({ timeout: 120_000 });
  await settle();
  await segment('07_validation_lab', 'Validation Lab · scored on days never used to fit');
  await wait(3500);
  await shot('15_validation_lab');
  await scroll(700); await wait(3500); await scroll(700); await wait(3500);
  await scroll(-1400, 930, 520, 800);

  // ---- Reports ----
  await go('Reports');
  await page.getByTestId('report').filter({ hasText: 'from run' }).waitFor({ timeout: 120_000 });
  await settle();
  await segment('08_reports', 'Reports · a heat action report, printable as PDF');
  await wait(3000);
  await shot('16_reports');
  await scroll(800, 930, 520, 2000); await wait(3000);

  // ---- AI Intelligence ----
  await go('AI Intelligence');
  const ask = page.getByTestId('ask');
  await ask.waitFor();
  await segment('09_ai_assistant', 'AI Intelligence · answers grounded in this run');
  await click(ask, 300);
  await ask.pressSequentially('Which zones are most vulnerable, and how accurate is the model?', { delay: VIDEO ? 35 : 0 });
  await click(page.getByRole('button', { name: 'Ask', exact: true }), 400);
  await page.getByTestId('answer-meta').waitFor({ timeout: 60_000 });
  await settle(); await wait(6000);
  await shot('17_ai_assistant');
  await segment('end', '');

  fs.writeFileSync(`${OUT}/marks.json`, JSON.stringify(marks, null, 1));
  const video = page.video();
  await ctx.close();
  if (video) console.log('video', await video.path());
  await browser.close();
})().catch(e => { console.error(e); process.exit(1) });
