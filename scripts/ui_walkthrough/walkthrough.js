// 工程建模與驗證頁的瀏覽器走查（Playwright + Chromium）：八個分頁截圖、分頁切換／計算耗時、參數修改 → 失效 → 增量重算。
// 用法：先啟動 web_launch.py，再執行 UI_SHOTS_DIR=... UI_TIMING_LOG=... node scripts/ui_walkthrough/walkthrough.js
// 計時以伺服器端 log（select／run）為準；wall_s 的解析度為 50 ms 輪詢，不含瀏覽器繪製時間。
const { chromium } = require('playwright');
const out = (process.env.UI_SHOTS_DIR || 'ui_shots') + '/';
const T = {};
async function find(page, t, exact) {
  return await page.evaluate(([t, exact]) => {
    const els = Array.from(document.querySelectorAll('flt-semantics'));
    const m = els.filter(e => { const s = (e.getAttribute('aria-label') || e.textContent || '').trim();
      return exact ? (s === t || s.split('\n')[0] === t) : s.includes(t); });
    m.sort((a, b) => (a.textContent || '').length - (b.textContent || '').length);
    for (const e of m) { const r = e.getBoundingClientRect(); if (r.width > 0 && r.height > 0) return [r.x + r.width / 2, r.y + r.height / 2]; }
    return null; }, [t, exact]);
}
async function waitFor(page, t, ms, exact) { const s = Date.now(); while (Date.now() - s < ms) { if (await find(page, t, exact)) return (Date.now() - s) / 1000; await page.waitForTimeout(100); } return null; }
async function click(page, t, sx, exact = true) {
  let b = await find(page, t, exact);
  for (let i = 0; b && b[1] > 930 && i < 12; i++) { await page.mouse.move(sx, 600); await page.mouse.wheel(0, 400); await page.waitForTimeout(500); b = await find(page, t, exact); }
  if (!b) throw new Error('not found ' + t); await page.mouse.click(b[0], b[1]);
}
async function top(page) { await page.mouse.move(800, 400); for (let i = 0; i < 8; i++) { await page.mouse.wheel(0, -2000); await page.waitForTimeout(100); } await page.waitForTimeout(400); }
async function shot(page, name) { await page.mouse.move(1430, 950); await page.waitForTimeout(500); await page.screenshot({ path: out + name + '.png' }); }
async function scroll(page, dy) { await page.mouse.move(800, 500); await page.mouse.wheel(0, dy); await page.waitForTimeout(800); }
const fs = require('fs'); fs.mkdirSync(out, { recursive: true }); const LOG = process.env.UI_TIMING_LOG || 'ui_timing.log';
const save = () => fs.writeFileSync(out + 'ui_timings.json', JSON.stringify(T, null, 1));
const logText = () => fs.readFileSync(LOG, 'utf8');
const count = (re) => (logText().match(re) || []).length;
async function waitCount(page, re, n0, ms) { const s = Date.now(); while (Date.now() - s < ms) { if (count(re) > n0) return (Date.now() - s) / 1000; await page.waitForTimeout(50); } return null; }
function lastSelect(key) { const m = logText().match(new RegExp('select ' + key + ' ([0-9.]+) s', 'g')); return m ? parseFloat(m[m.length - 1].split(' ')[2]) : null; }
async function clickOption(page, prefix) {
  const opt = await page.evaluate((p) => { const e = Array.from(document.querySelectorAll('flt-semantics[role=button]')).find(x => (x.textContent || '').startsWith(p)); if (!e) return null; const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; }, prefix);
  if (!opt) throw new Error('option not found ' + prefix); await page.mouse.click(opt[0], opt[1]);
}
(async () => {
  fs.writeFileSync(LOG, '');
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1440, height: 960 } });
  let s = Date.now();
  await page.goto('http://127.0.0.1:' + (process.env.UI_PORT || '8551') + '/');
  for (let i = 0; i < 100; i++) { const sem = page.locator('flt-semantics-placeholder'); if (await sem.count()) { await sem.first().dispatchEvent('click'); break; } await page.waitForTimeout(200); }
  await waitFor(page, '工程建模與驗證', 30000, true); T.app_load_wall_s = (Date.now() - s) / 1000;
  let n = count(/select overview/g); await click(page, '工程建模與驗證', 130);
  T.open_engineering_wall_s = await waitCount(page, /select overview/g, n, 20000); T.open_engineering_server_s = lastSelect('overview'); save();
  await page.waitForTimeout(1500); await shot(page, '01_overview_before_run');
  n = count(/run .*accepted=True/g); await click(page, '計算全部（只算失效／未算案例）', 800);
  T.full_run_wall_s = await waitCount(page, /run .*accepted=True/g, n, 300000); save();
  await page.waitForTimeout(1500); await top(page); await shot(page, '01_overview');
  await scroll(page, 900); await shot(page, '01_overview_diagram');
  const tabs = [['02 設備參數', 'parameters'], ['03 設備模型', 'equipment'], ['04 管路設計', 'piping'], ['05 冷媒存量', 'charge'],
    ['06 穩態求解', 'steady'], ['07 計算驗證', 'verification'], ['08 研究分析', 'analysis'], ['01 系統總覽', 'overview']];
  const names = { parameters: '02_parameters', equipment: '03_equipment', piping: '04_piping', charge: '05_charge', steady: '06_steady', verification: '07_verification', analysis: '08_analysis' };
  T.first_switch = {}; T.second_switch = {};
  for (const [label, key] of tabs) {
    await top(page); const re = new RegExp('select ' + key + ' ', 'g'); n = count(re); await click(page, label, 800, false);
    T.first_switch[key] = { wall_s: await waitCount(page, re, n, 20000), server_s: lastSelect(key) };
    await page.waitForTimeout(2500); if (names[key]) await shot(page, names[key]); save();
  }
  for (const [label, key] of tabs) {
    await top(page); const re = new RegExp('select ' + key + ' ', 'g'); n = count(re); await click(page, label, 800, false);
    T.second_switch[key] = { wall_s: await waitCount(page, re, n, 20000), server_s: lastSelect(key) }; await page.waitForTimeout(300);
  }
  save();
  await top(page); await click(page, '03 設備模型', 800, false); await page.waitForTimeout(1000); await scroll(page, 1300); await page.waitForTimeout(1500); await shot(page, '03_equipment_figures');
  await top(page); await click(page, '07 計算驗證', 800, false); await page.waitForTimeout(1500); await shot(page, '07_guide_overview');
  n = count(/select verification /g); await click(page, '逐步演算', 800); T.trace_open_wall_s = await waitCount(page, /select verification /g, n, 20000); T.trace_open_server_s = lastSelect('verification'); save();
  await page.waitForTimeout(1500); await shot(page, '07_trace');
  n = count(/select verification /g); await click(page, '驗證矩陣與人工核對', 800); await waitCount(page, /select verification /g, n, 20000); T.matrix_open_server_s = lastSelect('verification'); save();
  await page.waitForTimeout(1500); await shot(page, '07_matrix');
  await click(page, '誤差比較', 800); await page.waitForTimeout(1500); await shot(page, '07_errors');
  await top(page); await click(page, '08 研究分析', 800, false); await page.waitForTimeout(800); await click(page, '設備匹配與性能瓶頸', 800); await page.waitForTimeout(1500); await shot(page, '08_matching');
  await top(page); await click(page, '水桶時間響應', 800); await page.waitForTimeout(2500); await shot(page, '08_tank');
  await top(page); await click(page, '圖表與報告匯出', 800); await page.waitForTimeout(4000); await shot(page, '08_report');
  // 顯示模式（基礎解讀／完整工程）、說明對話框、研究頁（追加規格）
  await top(page); await click(page, '06 穩態求解', 800, false); await page.waitForTimeout(1500); await shot(page, '06_steady_basic');
  await scroll(page, 900); await shot(page, '06_steady_basic_flow'); await scroll(page, 900); await shot(page, '06_steady_basic_interp');
  await top(page); n = count(/mode full /g); await click(page, '完整工程', 800); T.mode_to_full_wall_s = await waitCount(page, /mode full /g, n, 10000);
  T.mode_to_full_log = (logText().match(/mode full .*/g) || []).slice(-1)[0]; await page.waitForTimeout(1500); await shot(page, '06_steady_full');
  for (let k = 0; k < 6; k++) { await scroll(page, 900); } await shot(page, '06_steady_full_solver');
  await top(page); n = count(/mode basic /g); await click(page, '基礎解讀', 800); T.mode_to_basic_wall_s = await waitCount(page, /mode basic /g, n, 10000);
  T.mode_to_basic_log = (logText().match(/mode basic .*/g) || []).slice(-1)[0]; save(); await page.waitForTimeout(1000);
  await click(page, '說明：', 800, false); await page.waitForTimeout(1500); await shot(page, '06_term_dialog');
  await click(page, '關閉', 800); await page.waitForTimeout(800);
  // 對話框開啟時其他語意節點被遮罩；以分頁標籤是否可見判斷是否已關閉
  if (!(await find(page, '01 系統總覽', false))) { await page.keyboard.press('Escape'); await page.waitForTimeout(800); }
  T.term_dialog_closed = !!(await find(page, '01 系統總覽', false)); save(); await shot(page, '06_after_dialog');
  await top(page); await click(page, '01 系統總覽', 800, false); await page.waitForTimeout(1500); await scroll(page, 900); await shot(page, '01_status_and_guide');
  await top(page); await click(page, '07 計算驗證', 800, false); await page.waitForTimeout(800); await click(page, '驗證矩陣與人工核對', 800); await page.waitForTimeout(1500);
  await shot(page, '07_reading_order');
  await top(page); await click(page, '08 研究分析', 800, false); await page.waitForTimeout(800); await click(page, '壓縮機類比擬合與 UA 研究', 800);
  await page.waitForTimeout(8000); await shot(page, '08_studies');
  await top(page); await click(page, '敏感度分析', 800); await page.waitForTimeout(1500); await shot(page, '08_sensitivity_guide');
  // 參數修改 → 失效 → 增量重算
  await top(page); await click(page, '03 設備模型', 800, false); await page.waitForTimeout(1500);
  await click(page, '顯示並修改本頁參數', 800, false); await page.waitForTimeout(1500);
  for (let k = 0; k < 8; k++) { await scroll(page, 900); }
  const b = await find(page, '套用修改', true); await page.mouse.click(b[0] - 782, b[1]); await page.waitForTimeout(1200);
  await shot(page, '03_param_dropdown');
  await clickOption(page, 'P.CYC.SH_DEMO'); await page.waitForTimeout(1000);
  const b2 = await find(page, '套用修改', true);
  await page.mouse.click(b2[0] - 492, b2[1]); await page.waitForTimeout(300); await page.keyboard.type('6', { delay: 50 });
  await page.mouse.click(b2[0] - 217, b2[1]); await page.waitForTimeout(300); await page.keyboard.type('UI test', { delay: 50 }); await page.waitForTimeout(300);
  await shot(page, '03_edit_form');
  n = count(/select equipment /g); await page.mouse.click(b2[0], b2[1]);
  T.edit_apply_wall_s = await waitCount(page, /select equipment /g, n, 10000); T.edit_apply_server_rerender_s = lastSelect('equipment'); save();
  await page.waitForTimeout(800); await top(page); await shot(page, '03_after_edit');
  await click(page, '04 管路設計', 800, false); await page.waitForTimeout(1500); await shot(page, '04_stale');
  await click(page, '01 系統總覽', 800, false); await page.waitForTimeout(1500); await shot(page, '01_partial_stale');
  n = count(/run .*accepted=True/g); await click(page, '計算全部（只算失效／未算案例）', 800);
  T.incremental_run_wall_s = await waitCount(page, /run .*accepted=True/g, n, 300000);
  T.incremental_run_log = (logText().match(/run .*accepted=True.*/g) || []).slice(-1)[0]; save();
  await page.waitForTimeout(1500); await top(page); await shot(page, '01_after_incremental');
  // 追加規格：修改前後比較（02／06／08）與核心人工驗算指南（07）
  await click(page, '06 穩態求解', 800, false); await page.waitForTimeout(1500);
  for (let k = 0; k < 12 && !(await find(page, '修改前後比較', true)); k++) { await scroll(page, 700); }
  await shot(page, '06_compare_summary');
  await top(page); await click(page, '08 研究分析', 800, false); await page.waitForTimeout(800);
  n = count(/select analysis /g); await click(page, '參數與結果比較', 800); T.compare_open_wall_s = await waitCount(page, /select analysis /g, n, 20000);
  T.compare_open_server_s = lastSelect('analysis'); save(); await page.waitForTimeout(1500); await shot(page, '08_compare_baseline');
  await scroll(page, 900); await shot(page, '08_compare_tables'); await scroll(page, 900); await shot(page, '08_compare_results');
  await scroll(page, 1800); await shot(page, '08_compare_interpretation');
  await top(page); await click(page, '02 設備參數', 800, false); await page.waitForTimeout(1500);
  for (let k = 0; k < 12 && !(await find(page, '修改前後比較（相對比較基準）', false)); k++) { await scroll(page, 700); }
  await shot(page, '02_compare_card');
  await top(page); await click(page, '07 計算驗證', 800, false); await page.waitForTimeout(800); await click(page, '核心人工驗算指南', 800);
  await page.waitForTimeout(1500); await scroll(page, 600); await shot(page, '07_guide_list');
  const ex = await find(page, '展開', true);
  if (ex) { n = count(/select verification /g); await page.mouse.click(ex[0], ex[1]); T.guide_expand_wall_s = await waitCount(page, /select verification /g, n, 20000); }
  await page.waitForTimeout(1500); await scroll(page, 600); await shot(page, '07_guide_topic'); await scroll(page, 900); await shot(page, '07_guide_topic_compare');
  save(); console.log(JSON.stringify(T)); await browser.close();
})().catch(e => { save(); console.error('ERROR', e.message); process.exit(1); });
