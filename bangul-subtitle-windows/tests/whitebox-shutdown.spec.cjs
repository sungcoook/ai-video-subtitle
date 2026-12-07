// 서버 종료 버튼 화이트박스 검사.
// 확인 창 취소 시 요청 없음, 종료 실패(503) 시 알림과 버튼 복구, 저장 안 한 초안 경고, 성공 시 화면 잠금과 '서버 종료됨' 표시를 고정한다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_review_browser.py(종료 API 는 route 로 대체해 실제 서버는 끄지 않는다).
// 왜: 종료는 되돌릴 수 없는 동작이라 확인·실패 복구·초안 경고가 빠지면 작업을 잃는다. 실행기 없이 띄운 서버는
//   capabilities.server_shutdown 이 0 이라 버튼이 꺼지므로(frontend/server-control.js), /api/config 응답을 고쳐 켠다.
// fixture: support/server.cjs, support/browser.cjs.
// Playwright 프로젝트: whitebox(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project whitebox whitebox-shutdown
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, tests/README.md 의 브라우저 검사 조건 참고).
'use strict';

const {test, expect} = require('playwright/test');
const {startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, stubReview, useTheme} = require('./support/browser.cjs');
for (const theme of ['light', 'dark']) test(`shutdown confirmation and error handling (${theme})`, async () => {
  const server = await startServer({script: 'run_review_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    // stopped: 종료 요청이 받아들여진 뒤인지. requests: 종료 API 를 몇 번 불렀는지.
    let stopped = false,
      requests = 0;
    // 종료가 받아들여진 뒤에는 /api/config 를 연결 실패로 만들어, server-control.js waitForExit 가 '서버가 꺼짐'으로 보게 한다.
    // 그 전에는 실제 응답에서 server_shutdown 만 1 로 바꾼다.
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
    // 첫 종료 요청은 503 실패, 두 번째부터는 202 수락으로 답한다.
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
    await stubReview(page);
    await useTheme(page, theme);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    const shutdown = page.locator('#server-shutdown');
    await expect(shutdown).toBeEnabled();
    // 확인 창에서 취소하면 요청을 보내지 않는다.
    page.once('dialog', d => d.dismiss());
    await shutdown.click();
    expect(requests).toBe(0);
    await expect(shutdown).toBeEnabled();
    // 수락했지만 서버가 503 이면 서버 문구(detail)를 알림으로 보이고 버튼을 다시 켠다.
    page.once('dialog', d => d.accept());
    await shutdown.click();
    await expect(page.locator('#toast')).toContainText('검사용 종료 오류');
    expect(requests).toBe(1);
    await expect(shutdown).toBeEnabled();
    // 저장하지 않은 초안이 있으면 확인 문구가 그 사실을 알려야 하고, 취소하면 초안이 그대로 남는다.
    await page.locator('#edit').click();
    await page.locator('#subtitle-rows .segment textarea').first().fill('저장하지 않은 초안');
    page.once('dialog', d => {
      expect(d.message()).toContain('저장되지 않은');
      return d.dismiss();
    });
    await shutdown.click();
    expect(requests).toBe(1);
    await expect(page.locator('#subtitle-rows .segment textarea').first()).toHaveValue('저장하지 않은 초안');
    // 수락 → 202: 버튼이 꺼지고 <main> 이 inert 로 잠긴다. 이후 연결 확인이 실패하면 '서버 종료됨'이 된다
    // (확인 간격이 있어 넉넉히 15초 기다린다).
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
    await stopServer(server);
  }
});
