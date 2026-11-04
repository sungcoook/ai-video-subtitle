// 목차·요약 갱신 화이트박스 검사.
// 자막 구조를 고쳐 저장(리비전 증가)한 뒤 목차와 전체 요약이 이전 리비전의 대기 상태에 머물지 않고
// 다시 생성되는지 고정한다(과거 결함: 저장 후 요약이 '대기 중'으로 남고 갱신 버튼이 409).
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_whitebox_chapters_browser.py.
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
for (const theme of ['light', 'dark']) test(`chapter and summary refresh after structural edit (${theme})`, async () => {
  const out = path.join(root, '.state/whitebox-chapters');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: 'run_whitebox_chapters_browser.py',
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
    page.setDefaultTimeout(15000);
    page.on('pageerror', e => errors.push(String(e)));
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
    await page.waitForFunction(() => state.result?.segments?.length === 2 && !state.busy && document.querySelectorAll('#chapter-list button').length === 2);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    // 결과 JSON 보기: { } JSON 칩을 누르면 자막 옆 곁 패널에 선택 영상의 JSON을 보이고(자막은 그대로 보임), 다시 누르면 닫힌다.
    await page.locator('#json-toggle').click();
    await expect(page.locator('#json-status')).toHaveText(/ · JSON$/);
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
    await page.locator('#edit').click();
    await split();
    await expect(page.locator('#chapter-list button').first()).toBeDisabled();
    await expect(page.locator('.transcript-chapter')).toHaveCount(0);
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    await expect(page.locator('#chapter-list button').first()).toBeEnabled();
    await expect(page.locator('.transcript-chapter')).toHaveCount(2);
    await page.locator('#edit').click();
    await split();
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing && state.result.job.revision === 1);
    await expect(page.locator('#chapter-count')).toContainText('갱신 필요');
    // 같은 영상의 저장은 목차/요약 패널을 닫지 않는다.
    await expect(page.locator('#overview')).toBeVisible();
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
    stopServer(server);
  }
});
