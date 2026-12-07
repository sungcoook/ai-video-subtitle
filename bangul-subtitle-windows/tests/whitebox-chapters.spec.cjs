// 목차·요약 갱신 화이트박스 검사.
// 자막 구조를 고쳐 저장(리비전 증가)한 뒤 목차와 전체 요약이 이전 리비전의 대기 상태에 머물지 않고
// 다시 생성되는지 고정한다(과거 결함: 저장 후 요약이 '대기 중'으로 남고 갱신 버튼이 409).
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// JSON·CSV 결과 보기 칩, 수정 한 번으로 자막·목차·전체 요약을 함께 고치는 편집도 같은 흐름에서 확인한다.
// 서버: run_whitebox_chapters_browser.py(run_analysis_browser 의 합성 분석 서버. 문장 수가 바뀌어도 임베딩 대역이 맞춰 준다.
//   첫 화면은 자막 2개·목차 2개로 열린다).
// fixture: support/server.cjs, support/browser.cjs.
// Playwright 프로젝트: whitebox(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project whitebox whitebox-chapters
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, tests/README.md 의 브라우저 검사 조건 참고).
'use strict';

const {test, expect} = require('playwright/test');
const {startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, stubReview, useTheme} = require('./support/browser.cjs');
for (const theme of ['light', 'dark']) test(`chapter and summary refresh after structural edit (${theme})`, async () => {
  const server = await startServer({script: 'run_whitebox_chapters_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    // 목차·요약 재생성(합성 모델)을 기다리는 단계가 있어 기본 대기 시간을 15초로 늘린다.
    page.setDefaultTimeout(15000);
    page.on('pageerror', e => errors.push(String(e)));
    await stubReview(page);
    await useTheme(page, theme);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length === 2 && !state.busy && document.querySelectorAll('#chapter-list button').length === 2);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    // 결과 JSON 보기: { } JSON 칩을 누르면 자막 옆 곁 패널에 선택 영상의 JSON을 보이고(자막은 그대로 보임), 다시 누르면 닫힌다.
    await page.locator('#json-toggle').click();
    await expect(page.locator('#json-status')).toHaveText(/ · JSON$/);
    // [칩 눌림 상태, 자막 본문이 보이는지, JSON 에 local(목차 배열)이 있는지]를 한 번에 읽는다.
    expect(await page.evaluate(() => {
      const data = JSON.parse(document.querySelector('#json-code').textContent);
      return [document.querySelector('#json-toggle').getAttribute('aria-pressed'), getComputedStyle(document.querySelector('#subtitle-body')).display !== 'none', Array.isArray(data.local)];
    })).toEqual(['true', true, true]);
    await page.locator('#json-toggle').click();
    await expect(page.locator('#json-view')).toBeHidden();
    await expect(page.locator('#subtitle-body')).toBeVisible();
    // 결과 표 보기: CSV 칩은 JSON 칩과 따로 있다. 영상 전체 행과 목차 행을 자막 칸 자리까지 넓혀 보이고, JSON을 켜면 표는 닫힌다.
    await expect(page.locator('#table-toggle')).toHaveText('CSV');
    await page.locator('#table-toggle').click();
    // 표 행 3개 = 영상 전체 1행 + 목차 2행.
    await expect(page.locator('#result-table-scroll tbody tr')).toHaveCount(3);
    await expect(page.locator('#result-table-scroll tbody td').first()).toHaveText('전체');
    await expect(page.locator('#subtitle-body')).toBeHidden();
    await page.locator('#json-toggle').click();
    await expect(page.locator('#result-table')).toBeHidden();
    await expect(page.locator('#json-view')).toBeVisible();
    await expect(page.locator('#subtitle-body')).toBeVisible();
    await page.locator('#json-toggle').click();
    await page.locator('#overview-toggle').click();
    await expect(page.locator('#chapter-list button')).toHaveCount(2);
    // 첫 자막을 행 메뉴의 '자막 분할'로 5번째 글자·10초에서 둘로 나눠 초안에 넣는다.
    // 구조(자막 개수)가 바뀌는 편집이라 저장하면 목차·요약이 '갱신 필요'가 된다.
    async function split() {
      const row = page.locator('#subtitle-rows .segment').first();
      await row.locator('.segment-menu summary').click();
      await row.locator('.segment-menu').getByRole('button', {
        name: '자막 분할',
        exact: true
      }).click();
      await page.getByRole('textbox', {
        name: '텍스트 분할 위치'
      }).evaluate(e => {
        // 커서를 5번째 글자 뒤에 두고, 화면이 분할 위치를 다시 읽도록 select 이벤트를 직접 보낸다.
        e.setSelectionRange(5, 5);
        e.dispatchEvent(new Event('select'));
      });
      await page.getByRole('textbox', {
        name: '분할 시각',
        exact: true
      }).fill('00:00:10.000');
      await page.getByRole('button', {
        name: '분할 미리보기',
        exact: true
      }).click();
      await page.getByRole('button', {
        name: '확인하고 초안에 적용',
        exact: true
      }).click();
    }
    // 구조 편집 초안이 있는 동안은 목차 이동 버튼을 끄고 자막 사이 목차 머리(.transcript-chapter)를 숨긴다
    // (초안 기준으로는 목차 시각이 맞지 않는다). 편집을 취소하면 원래대로 돌아온다.
    await page.locator('#edit').click();
    await split();
    await expect(page.locator('#chapter-list button').first()).toBeDisabled();
    await expect(page.locator('.transcript-chapter')).toHaveCount(0);
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    await expect(page.locator('#chapter-list button').first()).toBeEnabled();
    await expect(page.locator('.transcript-chapter')).toHaveCount(2);
    // 이번에는 저장한다. 리비전이 0 → 1 이 되고 목차가 '갱신 필요'로 바뀐다.
    await page.locator('#edit').click();
    await split();
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing && state.result.job.revision === 1);
    await expect(page.locator('#chapter-count')).toContainText('갱신 필요');
    // 같은 영상의 저장은 목차/요약 패널을 닫지 않는다.
    await expect(page.locator('#overview')).toBeVisible();
    // 첫 목차 생성 요청(POST)만 503 으로 실패시켜 오류 알림을 확인하고, route 를 풀어 다시 누르면 실제로 생성돼야 한다.
    // GET(상태 조회)은 그대로 서버로 보낸다.
    const failedAnalysis = r => r.request().method() === 'POST' ? r.fulfill({
      status: 503,
      json: {
        detail: '목차 요청 테스트 오류'
      }
    }) : r.continue();
    await page.route('**/api/videos/*/analysis', failedAnalysis);
    await page.locator('#analysis-generate').click();
    await expect(page.locator('#toast')).toContainText('목차 요청 테스트 오류');
    await page.unroute('**/api/videos/*/analysis', failedAnalysis);
    await page.locator('#analysis-generate').click();
    await expect(page.locator('#chapter-count')).toContainText('준비 완료', {
      timeout: 30000
    });
    // 전체 요약은 같은 목차/요약 패널 위쪽에 이미 보인다.
    await expect(page.locator('#whole-summary')).toBeVisible();
    await expect(page.locator('#whole-summary-state')).toContainText('갱신 필요');
    // 전체 요약도 같은 방식으로 한 번 실패 → 재시도 성공을 본다. 요약 오류는 알림이 아니라 요약 칸 상태 문구에 보인다.
    const failedSummary = r => r.request().method() === 'POST' ? r.fulfill({
      status: 503,
      json: {
        detail: '요약 요청 테스트 오류'
      }
    }) : r.continue();
    await page.route('**/api/videos/*/summary', failedSummary);
    await page.locator('#summary-generate').click();
    await expect(page.locator('#whole-summary-status')).toContainText('요약 요청 테스트 오류');
    await page.unroute('**/api/videos/*/summary', failedSummary);
    await page.locator('#summary-generate').click();
    await expect(page.locator('#whole-summary-state')).toContainText('준비 완료', {
      timeout: 30000
    });
    await expect(page.locator('.transcript-chapter').first()).toBeVisible();
    // 수정 버튼 하나로 자막·목차·전체 요약을 함께 고친다. 패널은 열린 채('목차/요약' 버튼 눌림)이고,
    // 문구만 고친 저장은 목차·요약을 '갱신 필요'로 만들지 않는다.
    await page.locator('#edit').click();
    await expect(page.locator('#overview')).toBeVisible();
    await expect(page.locator('#overview-toggle')).toHaveAttribute('aria-expanded', 'true');
    const cue = page.locator('#subtitle-rows .segment textarea').first();
    await cue.fill((await cue.inputValue()) + ' 보충');
    await page.getByRole('textbox', {name: '제목', exact: true}).first().fill('사람이 고친 목차 제목');
    await page.getByRole('textbox', {name: '전체 요약', exact: true}).fill('사람이 고친 전체 요약');
    await page.getByRole('textbox', {name: '태그 (쉼표로 구분)', exact: true}).fill('안전, 점검');
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing && state.overviewDraft === null);
    await expect(page.locator('#toast')).toContainText('변경사항을 저장했습니다');
    await expect(page.locator('#chapter-count')).toContainText('준비 완료');
    await expect(page.locator('#chapter-list .chapter-jump').first()).toContainText('사람이 고친 목차 제목');
    await expect(page.locator('#whole-summary-state')).toHaveText('준비 완료');
    await expect(page.locator('#whole-summary-content')).toHaveText('사람이 고친 전체 요약');
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    await stopServer(server);
  }
});
