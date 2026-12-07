// 영상 이동·저장 대조 화이트박스 검사.
// 이전·다음 영상 이동, 자막 시점 이동, 저장 후 원문 대조(차이 앞뒤 이동)와 TXT 다운로드가 실제 버튼으로 동작하는지 고정한다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 왜: 이동·대조·다운로드는 저장하지 않은 초안을 버릴지 묻는 확인 창과 얽혀 있어, 초안이 새거나(다른 영상·파일로)
//   사라지는(취소했는데) 결함이 생기기 쉽다. 확인 창 취소·수락 두 갈래를 모두 실제 클릭으로 지난다.
// 서버: run_review_browser.py(60초 합성 영상, 완료된 작업 review-a·review-b, 각 2.5초짜리 자막 24개).
// fixture: support/server.cjs(서버), support/browser.cjs(Chrome·용어 검토 가짜 응답·테마).
// Playwright 프로젝트: whitebox(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project whitebox whitebox-navigation
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, tests/README.md 의 브라우저 검사 조건 참고).
'use strict';

const fs = require('node:fs'); // 내려받은 TXT 내용 읽기
const {test, expect} = require('playwright/test');
const {startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, stubReview, useTheme} = require('./support/browser.cjs');
// 테마마다 서버를 새로 띄워 앞 테마의 저장 결과가 다음 검사에 남지 않게 한다.
for (const theme of ['light', 'dark']) test(`video navigation and saved comparison (${theme})`, async () => {
  const server = await startServer({script: 'run_review_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    // 화면 스크립트에서 잡히지 않은 예외는 끝에서 빈 목록인지 확인한다.
    page.on('pageerror', e => errors.push(String(e)));
    await stubReview(page);
    await useTheme(page, theme);
    await page.goto(url);
    // 첫 영상(review-a)의 자막 24개가 다 그려지고 요청이 끝날 때까지 기다린다. state 는 frontend/app.js 의 전역이다.
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    // 첫 영상이므로 이전은 꺼지고 다음만 켜진다.
    await expect(page.locator('#previous')).toBeDisabled();
    await expect(page.locator('#next')).toBeEnabled();
    // 두 번째 자막의 시간 버튼을 누르면 플레이어가 열리고 그 자막 시작(2.5초) 근처로 간다(허용 0.5초).
    await page.locator('#subtitle-rows .cue-jump').nth(1).click();
    await expect(page.locator('#player-content')).toBeVisible();
    await page.waitForFunction(() => Math.abs(document.querySelector('#review-video').currentTime - 2.5) < .5);
    // 저장하지 않은 초안이 있을 때 다음 영상으로 가려 하면 확인 창이 뜬다. 취소하면 그대로 남아야 한다.
    await page.locator('#edit').click();
    await page.locator('#subtitle-rows .segment textarea').first().fill('저장하지 않은 초안');
    page.once('dialog', d => d.dismiss());
    await page.locator('#next').click();
    await expect(page.locator('#file-position')).toContainText('1 / 2');
    await expect(page.locator('#subtitle-rows .segment textarea').first()).toHaveValue('저장하지 않은 초안');
    // 수락하면 초안을 버리고 두 번째 영상으로 간다. 마지막 영상이라 다음이 꺼진다.
    page.once('dialog', d => d.accept());
    await page.locator('#next').click();
    await page.waitForFunction(() => state.selected === 'review-b' && !state.busy);
    await expect(page.locator('#next')).toBeDisabled();
    await expect(page.locator('#previous')).toBeEnabled();
    // 첫 영상으로 돌아오면 버린 초안은 남아 있지 않아야 한다.
    await page.locator('#previous').click();
    await page.waitForFunction(() => state.selected === 'review-a' && !state.busy);
    await page.locator('#edit').click();
    await expect(page.locator('#subtitle-rows .segment textarea').first()).not.toHaveValue('저장하지 않은 초안');
    // 서로 떨어진 두 행(1·3번째)을 고쳐 저장해, 원문 대조에서 차이가 두 군데 생기게 한다.
    await page.locator('#subtitle-rows .segment textarea').nth(0).fill('첫 번째 저장 수정');
    await page.locator('#subtitle-rows .segment textarea').nth(2).fill('세 번째 저장 수정');
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing);
    // 원문 대조: 차이 다음·이전 버튼이 서로 다른 차이 행(.diff-row.target)으로 오가야 한다.
    await page.locator('#compare').click();
    await expect(page.locator('#diff-next')).toBeEnabled();
    await expect(page.locator('#diff-prev')).toBeEnabled();
    await page.locator('#diff-next').click();
    const first = await page.locator('.diff-row.target').getAttribute('data-segment');
    await page.locator('#diff-next').click();
    const second = await page.locator('.diff-row.target').getAttribute('data-segment');
    expect(second).not.toBe(first);
    await page.locator('#diff-prev').click();
    await expect(page.locator('.diff-row.target')).toHaveAttribute('data-segment', first);
    await page.locator('#close-compare').click();
    await page.locator('#edit').click();
    // 다운로드는 저장된 자막만 담아야 한다. 편집 중 초안이 있으면 확인 창을 띄우고, 수락해도 파일에는 초안이 없다.
    await page.locator('#subtitle-rows .segment textarea').first().fill('다운로드되지 않아야 할 초안');
    await page.locator('#download-toggle').click();
    page.once('dialog', d => d.accept());
    const pending = page.waitForEvent('download');
    await page.locator('#download-txt').click();
    const file = await pending;
    const text = await fs.promises.readFile(await file.path(), 'utf8');
    expect(text).toContain('첫 번째 저장 수정');
    expect(text).not.toContain('다운로드되지 않아야 할 초안');
    // 편집 취소도 초안을 버릴지 묻는다. 수락해 편집을 끝내 둔다.
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    await stopServer(server);
  }
});
