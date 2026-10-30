// 서버 종료 버튼 화이트박스 검사.
// 확인 창 취소 시 요청 없음, 종료 실패(503) 시 알림과 버튼 복구, 저장 안 한 초안 경고, 성공 시 화면 잠금과 '서버 종료됨' 표시를 고정한다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_review_browser.py(종료 API 는 route 로 대체해 실제 서버는 끄지 않는다).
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
for (const theme of ['light', 'dark']) test(`shutdown confirmation and error handling (${theme})`, async () => {
  const out = path.join(root, '.state/whitebox-shutdown');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: 'run_review_browser.py',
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
    let stopped = false,
      requests = 0;
    await page.route('**/api/config', async r => {
      if (stopped) return r.abort('failed');
      const response = await r.fetch(),
        config = await response.json();
      config.capabilities.server_shutdown = 1;
      return r.fulfill({
        response,
        json: config
      });
    });
    await page.route('**/api/server/shutdown', r => {
      requests++;
      if (requests === 1) return r.fulfill({
        status: 503,
        json: {
          detail: '검사용 종료 오류'
        }
      });
      stopped = true;
      return r.fulfill({
        status: 202,
        json: {
          status: 'stopping'
        }
      });
    });
    await page.route('**/api/videos/*/review', r => {
      const d = r.request().postDataJSON();
      return r.fulfill({
        json: {
          dictionary_version: 'qa',
          items: d.segments.map(s => ({
            ...s,
            issues: []
          }))
        }
      });
    });
    await page.addInitScript(t => localStorage.setItem('bangul-ui-theme', t), theme);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    const shutdown = page.locator('#server-shutdown');
    await expect(shutdown).toBeEnabled();
    page.once('dialog', d => d.dismiss());
    await shutdown.click();
    expect(requests).toBe(0);
    await expect(shutdown).toBeEnabled();
    page.once('dialog', d => d.accept());
    await shutdown.click();
    await expect(page.locator('#toast')).toContainText('검사용 종료 오류');
    expect(requests).toBe(1);
    await expect(shutdown).toBeEnabled();
    await page.locator('#edit').click();
    await page.locator('#subtitle-rows .segment textarea').first().fill('저장하지 않은 초안');
    page.once('dialog', d => {
      expect(d.message()).toContain('저장되지 않은');
      return d.dismiss();
    });
    await shutdown.click();
    expect(requests).toBe(1);
    await expect(page.locator('#subtitle-rows .segment textarea').first()).toHaveValue('저장하지 않은 초안');
    page.once('dialog', d => d.accept());
    await shutdown.click();
    await expect(shutdown).toBeDisabled();
    await expect(page.locator('main')).toHaveAttribute('inert', '');
    await expect(page.locator('#connection-text')).toHaveText('서버 종료됨', {
      timeout: 15000
    });
    expect(requests).toBe(2);
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    stopServer(server);
  }
});
