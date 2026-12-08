// 工程建模與驗證頁的瀏覽器走查（Playwright + Chromium）。
// 流程：開啟 → 計算 → 總覽 → 各分頁切換 → 搜尋 → 暫時試算 → 掃描 → 正式套用（確認對話框）→ 前後比較
//       → 新建案例的離開保護 → 人工驗算一筆 → Ctrl+S → 重新整理後載入 → 匯出報告。
// 用法：先啟動 web_launch.py，再執行
//   UI_PORT=8551 UI_SHOTS_DIR=ui_shots UI_TIMING_LOG=ui_timing.log UI_VIEWPORT=1366x768 node scripts/ui_walkthrough/walkthrough.js
// 選用：PLAYWRIGHT_PATH（playwright 模組位置）、CHROMIUM_PATH（瀏覽器執行檔）。
// 輸出：UI_SHOTS_DIR 內的截圖與 walkthrough.json（步驟結果、耗時、瀏覽器錯誤）。任何步驟失敗時結束碼為 1。
// 瀏覽器分頁崩潰時立即停止、結束碼 2（不自動重試）；要看 Chromium 的錯誤輸出加上 DEBUG=pw:browser。
// 預設以 --disable-gpu 執行（曾觀察到 GPU 行程記憶體存取違規 0xC0000005 後分頁崩潰）；UI_GPU=1 改用硬體 GPU。
// 耗時為瀏覽器端從點擊到目標文字出現（150 ms 輪詢）；伺服器端 select／run 耗時另見 UI_TIMING_LOG。
// 限制：可選取的靜態文字不在 Flutter web 的語意樹中，腳本只能以按鈕、欄位標籤等控制項判斷步驟是否完成；
//       數值、狀態文字與版面請看截圖。
// 本腳本是自動化走查，不能代替真人可用性測試或 Windows 桌面驗收。
const fs = require('fs');
const { chromium } = require(process.env.PLAYWRIGHT_PATH || 'playwright');

const PORT = process.env.UI_PORT || '8551';
const OUT = (process.env.UI_SHOTS_DIR || 'ui_shots') + '/';
const [W, H] = (process.env.UI_VIEWPORT || '1366x768').split('x').map(Number);
const AREA = { overview: ['總覽'], whatif: ['參數試算', '試算'], parameters: ['參數試算', '設備參數'], equipment: ['系統細節', '設備模型'],
  piping: ['系統細節', '管路設計'], charge: ['系統細節', '冷媒存量'], steady: ['系統細節', '穩態求解'], verification: ['驗證'], analysis: ['研究與報告'] };
const result = { viewport: `${W}x${H}`, steps: {}, timings_s: {}, errors: [] };
let page;

const wait = ms => page.waitForTimeout(ms);
async function find(t, exact = false) {
  return await page.evaluate(([t, exact]) => {
    const m = Array.from(document.querySelectorAll('flt-semantics, input, textarea')).filter(e => {
      const s = (e.getAttribute('aria-label') || e.textContent || e.value || '').trim();
      return exact ? (s === t || s.split('\n')[0] === t) : s.includes(t);
    });
    m.sort((a, b) => (a.textContent || '').length - (b.textContent || '').length);
    for (const e of m) { const r = e.getBoundingClientRect(); if (r.width > 0 && r.height > 0) return [r.x + r.width / 2, r.y + r.height / 2]; }
    return null;
  }, [t, exact]);
}
async function waitFor(t, ms = 8000, exact = false) {
  const start = Date.now();
  while (Date.now() - start < ms) { if (await find(t, exact)) return (Date.now() - start) / 1000; await wait(150); }
  return null;
}
async function expect(t, ms = 8000) { const s = await waitFor(t, ms); if (s === null) throw new Error('畫面沒有出現：' + t); return s; }
async function scroll(dy) { await page.mouse.move(W * 0.6, H * 0.6); await page.mouse.wheel(0, dy); await wait(700); }
async function top() { await page.mouse.move(W * 0.6, H * 0.6); for (let i = 0; i < 8; i++) { await page.mouse.wheel(0, -3000); await wait(60); } await wait(400); }
// 找不到或在視窗外時向下捲動後重找
async function locate(t, exact = false) {
  let b = await find(t, exact);
  for (let i = 0; !b && i < 20; i++) { await wait(150); b = await find(t, exact); }
  for (let i = 0; (!b || b[1] > H - 20) && i < 16; i++) { await scroll(H * 0.4); b = await find(t, exact); }
  for (let i = 0; b && b[1] < 80 && i < 8; i++) { await scroll(-H * 0.4); b = await find(t, exact); }
  if (!b) throw new Error('找不到：' + t);
  return b;
}
async function click(t, exact = false) { const b = await locate(t, exact); await page.mouse.click(b[0], b[1]); await wait(700); }
async function type(label, value) { await click(label); await page.keyboard.press('Control+a'); await page.keyboard.type(value, { delay: 40 }); await wait(500); }
async function shot(name) { await page.mouse.move(W - 3, H - 3); await wait(400); await page.screenshot({ path: `${OUT}${W}_${name}.png` }); }
async function goTab(key) { await top(); for (const label of AREA[key]) { await click(label); await wait(400); } await wait(600); }
let crashed = false;
function abortOnCrash(name) {
  result.steps[name] = 'FAIL: 瀏覽器分頁崩潰';
  result.browser_crashed = name;
  fs.writeFileSync(`${OUT}${W}_walkthrough.json`, JSON.stringify(result, null, 1));
  console.log(JSON.stringify(result));
  process.exit(2);
}
async function step(name, fn) {
  try { await fn(); if (crashed) abortOnCrash(name); result.steps[name] = 'ok'; } catch (e) {
    if (crashed || /crashed|has been closed/i.test(e.message)) abortOnCrash(name);
    result.steps[name] = 'FAIL: ' + e.message;
    await shot('ERR_' + name).catch(() => {});
    await page.keyboard.press('Escape').catch(() => {});
    if (crashed) abortOnCrash(name);  // 截圖或復原期間才崩潰
  }
}
async function openEngineering() {
  const start = Date.now();
  for (let i = 0; ; i++) { try { await page.goto(`http://127.0.0.1:${PORT}/`); break; } catch (e) { if (i > 60) throw e; await wait(500); } }
  for (let i = 0; i < 100; i++) { const sem = page.locator('flt-semantics-placeholder'); if (await sem.count()) { await sem.first().dispatchEvent('click'); break; } await wait(200); }
  await waitFor('工程建模與驗證', 40000);
  // 視窗較窄時側欄收合成圖示列（寬約 75 px）；在側欄上捲到底後再點入口
  let entry = null;
  for (let i = 0; i < 12; i++) {
    entry = await find('工程建模與驗證', true);
    if (entry && entry[1] < H - 20 && entry[1] > 80) break;
    await page.mouse.move(45, H / 2); await page.mouse.wheel(0, 600); await wait(500);
  }
  if (!entry) throw new Error('找不到側欄入口');
  await wait(1200);
  entry = await find('工程建模與驗證', true);
  await page.mouse.click(entry[0], entry[1]); await wait(700);
  await expect('研究與報告', 20000);
  return (Date.now() - start) / 1000;
}

(async () => {
  fs.mkdirSync(OUT, { recursive: true });
  const options = { args: process.env.UI_GPU === '1' ? [] : ['--disable-gpu'] };
  if (process.env.CHROMIUM_PATH) options.executablePath = process.env.CHROMIUM_PATH;
  result.browser_args = options.args;
  const browser = await chromium.launch(options);
  page = await browser.newPage({ viewport: { width: W, height: H } });
  page.on('crash', () => { crashed = true; });
  page.on('console', m => { if (m.type() === 'error') result.errors.push(m.text().slice(0, 200)); });
  page.on('pageerror', e => result.errors.push('pageerror ' + e.message.slice(0, 200)));

  await step('01_open', async () => { result.timings_s.open = await openEngineering(); await shot('01_before_run'); });
  await step('02_run_all', async () => {
    await click('計算待更新案例');
    result.timings_s.full_run = await expect('結果為最新', 240000);
    await wait(1200); await top(); await shot('02_overview');
  });
  await step('03_tabs', async () => {
    for (const pass of ['first', 'second']) {
      for (const key of ['whatif', 'parameters', 'equipment', 'piping', 'charge', 'steady', 'verification', 'analysis', 'overview']) {
        const start = Date.now(); await goTab(key);
        result.timings_s[`${pass}_switch_${key}`] = (Date.now() - start) / 1000;
        if (pass === 'first') await shot('03_tab_' + key);
      }
    }
  });
  await step('04_search', async () => {
    await goTab('whatif');
    await type('搜尋名稱、英文、符號或 ID', 'ETA_IS');
    await expect('壓縮機等熵效率'); await shot('04_search');
    await click('壓縮機等熵效率'); await wait(1200); await shot('04_selected');
  });
  await step('05_trial', async () => {
    await type('新值', '0.78'); await shot('05_typed');
    await click('暫時試算（不改案例）');
    result.timings_s.trial = await expect('暫時試算（未保存）', 90000);
    await top(); await shot('05_trial');
  });
  await step('06_scan', async () => {
    await top(); await click('單參數掃描', true); await wait(800);
    await click('執行掃描');
    result.timings_s.scan = await expect('匯出探索資料', 200000);
    await wait(1000); await locate('匯出探索資料'); await shot('06_scan');
    await click('匯出探索資料'); await wait(2000); await top(); await shot('06_scan_exported');
    await top(); await click('前後比較', true);
  });
  await step('07_formal_apply', async () => {
    await top();
    await type('修改理由（正式套用必填）', 'UI walkthrough');
    await shot('07_form');
    await click('套用並重算', true);
    await expect('套用', 8000); await expect('取消'); await shot('07_confirm');
    await click('套用', true);
    result.timings_s.apply_and_rerun = await expect('結果為最新', 240000);
    await wait(1200); await top(); await shot('07_after_apply');
  });
  await step('08_guard', async () => {
    await click('案例與計算選項'); await click('新建案例…'); await expect('案例代號');
    await type('案例代號', 'walk2'); await click('建立', true);
    await expect('捨棄並繼續'); await shot('08_guard');
    await click('取消', true); await wait(800);
    await expect('案例與計算選項');
  });
  await step('09_manual', async () => {
    await goTab('verification'); await click('G02'); await wait(1500);
    await top(); await click('3 人工計算'); await wait(1000);
    await top(); await click('V03 C01-D'); await wait(1200);
    await type('人工計算結果', '450000'); await type('核對者', 'walkthrough'); await shot('09_manual_input');
    await top(); await click('4 結果比對'); await wait(1200); await shot('09_manual_compare');
    await click('記錄', true); await wait(1500); await shot('09_manual_recorded');
  });
  await step('10_save', async () => {
    await top(); await page.keyboard.press('Control+s');
    await wait(2000);
    // 工作目錄已有同代號存檔時會先詢問是否覆寫
    if (await find('覆寫', true)) { result.overwrite_prompt = true; await shot('10_overwrite'); await click('覆寫', true); await wait(1500); }
    await shot('10_saved');
  });
  await step('11_reload', async () => {
    await openEngineering();
    await click('案例與計算選項'); await click('載入案例…'); await expect('取消');
    // 下拉選單的標籤不在語意樹中：以「載入」按鈕的位置推算下拉箭頭
    const load = await locate('載入', true);
    await page.mouse.click(load[0] + 54, load[1] - 68); await wait(1000); await shot('11_options');
    await page.mouse.click(load[0] - 283, load[1] - 10); await wait(800); await shot('11_picked'); await click('載入', true);
    await expect('計算待更新案例', 15000); await wait(1500); await shot('11_loaded');
    if (await find('知道了', true)) throw new Error('載入後出現錯誤訊息');
  });
  await step('12_export', async () => {
    await click('計算待更新案例'); await expect('結果為最新', 240000);
    await goTab('analysis'); await click('報告匯出', true); await wait(3000); await shot('12_report_page');
    await click('匯出報告（MD + PDF）'); await wait(8000); await shot('12_export');
  });

  fs.writeFileSync(`${OUT}${W}_walkthrough.json`, JSON.stringify(result, null, 1));
  console.log(JSON.stringify(result));
  await browser.close();
  process.exit(Object.values(result.steps).every(v => v === 'ok') ? 0 : 1);
})().catch(e => { console.error('ERROR', e.message); process.exit(1); });
