// 진행 상태 머리말 화이트박스 검사.
// 머리말 문구, 처리 중 제목 오른쪽의 '경과 mm:ss' 표시, 실패 뒤 집계 문구가 남지 않는지를 고정한다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_generation_browser.py.
'use strict';

const fs = require('node:fs'),
  path = require('node:path');
const {
    test,
    expect
  } = require('playwright/test'),
  {
    chromium
  } = require('playwright');
const {
  startServer,
  stopServer
} = require('./support/server.cjs');
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..');
for (const theme of ['light', 'dark']) test(`header copy and elapsed time in the progress heading (${theme})`, async () => {
  const out = path.join(root, '.state/whitebox-status');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: 'run_generation_browser.py',
    dir,
    polls: 300
  });
  let browser;
  const errors = [];
  try {
    const url = server.url;
    browser = await chromium.launch({
      channel: 'chrome',
      headless: true
    });
    const page = await browser.newPage({
      viewport: {
        width: 1440,
        height: 900
      }
    });
    page.on('pageerror', e => errors.push(String(e)));
    await page.addInitScript(t => localStorage.setItem('bangul-ui-theme', t), theme);
    await page.goto(url);
    await page.waitForFunction(() => state.config && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await expect(page.locator('.brand .subtitle')).toHaveText('AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작');
    // 제목 오른쪽에 경과 시간이 붙는다. 예전 상태 라벨과 아래 행은 없어졌다.
    const heading = page.locator('.progress-section .section-heading');
    await expect(heading.locator('#elapsed')).toHaveCount(1);
    await expect(page.locator('#batch-state, #failed-count, .progress-foot')).toHaveCount(0);
    await expect(page.locator('.progress-section')).not.toContainText(/실패 \d+개/);
    const geometry = await page.evaluate(() => {
      const h = document.querySelector('.progress-section h2').getBoundingClientRect(),
        e = document.querySelector('#elapsed').getBoundingClientRect(),
        s = document.querySelector('.progress-section').getBoundingClientRect();
      return {
        sameRow: Math.abs((h.top + h.bottom) / 2 - (e.top + e.bottom) / 2) < 4,
        rightAligned: Math.abs(s.right - e.right) < 40 && e.left > h.right,
        color: getComputedStyle(document.querySelector('#elapsed')).color
      };
    });
    expect(geometry.sameRow).toBe(true);
    expect(geometry.rightAligned).toBe(true);
    // 영상 하나를 등록·시작하고 처리 중으로 가져오면 경과 시간이 흐르는 시계로 보인다.
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => !state.batch && !state.busy);
    await page.locator('#drop-zone').click();
    const chooser = page.waitForEvent('filechooser');
    await page.locator('#pick-video').click();
    await (await chooser).setFiles(path.join(dir, 'review.mp4'));
    await page.waitForFunction(() => state.batch?.jobs?.length === 1 && !state.busy);
    await expect(page.locator('#elapsed')).toHaveText('작업 시작 전');
    await page.locator('#start').click();
    await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
    const batchId = await page.evaluate(() => state.batch.id),
      token = await page.evaluate(() => state.config.token);
    const step = async mode => {
      const r = await page.request.post(`${url}/api/qa/generation-step?batch_id=${batchId}&mode=${mode}`, {
        headers: {
          'X-Workspace-Token': token,
          Origin: url
        }
      });
      expect(r.ok()).toBe(true);
    };
    await step('claim');
    await expect(page.locator('#elapsed')).toHaveText(/^경과 \d{2}:\d{2}$/, {
      timeout: 15000
    });
    await step('fail');
    await expect(page.locator('#elapsed')).not.toHaveText(/^경과/, {
      timeout: 15000
    });
    await expect(page.locator('.progress-section')).not.toContainText(/실패 \d+개/);
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    stopServer(server);
  }
});
