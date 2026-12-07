// 진행 상태 머리말 화이트박스 검사.
// 머리말 문구, 처리 중 제목 오른쪽의 '경과 mm:ss' 표시, 실패 뒤 집계 문구가 남지 않는지를 고정한다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_generation_browser.py(검수용 합성 서버에 작업 상태를 직접 넘기는 /api/qa/generation-step 을 더한 것).
// 왜: 예전 머리말의 상태 라벨·실패 개수 행(#batch-state, #failed-count, .progress-foot)을 없애고 경과 시간을
//   제목 줄로 옮겼다. 옛 요소가 되살아나거나 실패 뒤 '실패 n개' 문구가 남는 회귀를 막는다.
// fixture: support/server.cjs, support/browser.cjs.
// Playwright 프로젝트: whitebox(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project whitebox whitebox-status
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, tests/README.md 의 브라우저 검사 조건 참고).
'use strict';

const path = require('node:path'); // 합성 영상 경로 조립
const {test, expect} = require('playwright/test');
const {startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, useTheme} = require('./support/browser.cjs');
for (const theme of ['light', 'dark']) test(`header copy and elapsed time in the progress heading (${theme})`, async () => {
  const server = await startServer({script: 'run_generation_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    await useTheme(page, theme);
    await page.goto(url);
    await page.waitForFunction(() => state.config && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await expect(page.locator('.brand .subtitle')).toHaveText('AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작');
    // 제목 오른쪽에 경과 시간이 붙는다. 예전 상태 라벨과 아래 행은 없어졌다.
    const heading = page.locator('.progress-section .section-heading');
    await expect(heading.locator('#elapsed')).toHaveCount(1);
    await expect(page.locator('#batch-state, #failed-count, .progress-foot')).toHaveCount(0);
    await expect(page.locator('.progress-section')).not.toContainText(/실패 \d+개/);
    // 같은 줄: 제목과 경과 시간의 세로 중심 차이 4px 미만.
    // 오른쪽 정렬: 경과 시간 오른쪽 끝이 처리 현황 칸 오른쪽에서 40px(칸 안쪽 여백 정도) 안이고 제목보다 오른쪽에 있다.
    const geometry = await page.evaluate(() => {
      const h = document.querySelector('.progress-section h2').getBoundingClientRect(),
        e = document.querySelector('#elapsed').getBoundingClientRect(),
        s = document.querySelector('.progress-section').getBoundingClientRect();
      return {
        sameRow: Math.abs((h.top + h.bottom) / 2 - (e.top + e.bottom) / 2) < 4,
        rightAligned: Math.abs(s.right - e.right) < 40 && e.left > h.right
      };
    });
    expect(geometry.sameRow).toBe(true);
    expect(geometry.rightAligned).toBe(true);
    // 영상 하나를 등록·시작하고 처리 중으로 가져오면 경과 시간이 흐르는 시계로 보인다.
    // 새 작업 → 파일 선택 창으로 합성 영상(서버 작업 폴더의 review.mp4)을 등록한다.
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => !state.batch && !state.busy);
    await page.locator('#drop-zone').click();
    const chooser = page.waitForEvent('filechooser');
    await page.locator('#pick-video').click();
    await (await chooser).setFiles(path.join(server.dir, 'review.mp4'));
    await page.waitForFunction(() => state.batch?.jobs?.length === 1 && !state.busy);
    await expect(page.locator('#elapsed')).toHaveText('작업 시작 전');
    await page.locator('#start').click();
    await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
    const batchId = await page.evaluate(() => state.batch.id),
      token = await page.evaluate(() => state.config.token);
    // 실제 Worker 대신 QA API 로 작업 상태를 넘긴다. 앱의 보안 검사(토큰·Origin)를 지나도록 같은 헤더를 붙인다.
    const step = async mode => {
      const r = await page.request.post(`${url}/api/qa/generation-step?batch_id=${batchId}&mode=${mode}`, {
        headers: {
          'X-Workspace-Token': token,
          Origin: url
        }
      });
      expect(r.ok()).toBe(true);
    };
    // claim: 영상 하나를 처리 중으로 → '경과 mm:ss' 시계가 보인다.
    await step('claim');
    await expect(page.locator('#elapsed')).toHaveText(/^경과 \d{2}:\d{2}$/, {
      timeout: 15000
    });
    // fail: 실패로 끝내면 시계 문구가 사라지고, 실패 집계 문구도 생기지 않아야 한다.
    await step('fail');
    await expect(page.locator('#elapsed')).not.toHaveText(/^경과/, {
      timeout: 15000
    });
    await expect(page.locator('.progress-section')).not.toContainText(/실패 \d+개/);
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    await stopServer(server);
  }
});
