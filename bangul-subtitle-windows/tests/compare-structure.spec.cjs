// 원문 대조 화면 검사.
// 분할·병합·추가로 자막 구조를 바꿔 저장한 뒤에도 대조 행이 원래 인식 결과와 맞게 정렬되는지 고정한다.
// 원문과 연결을 끊은 추가 자막이 이웃 원문을 빌려 오면 대조가 틀어지므로 그 경우를 따로 본다.
// 서버: run_review_browser.py(합성 영상·자막, 모델 추론 없음). 결과는 .state/compare-structure 에 남긴다.
//   (시나리오별 스크린샷 + report.json. 스크린샷은 눈으로 보는 용도이고 비교하지 않는다.)
// 왜: 대조 창(frontend/transcript.js)은 저장 자막의 source_ids 로 원문 자막을 묶어 한 행에 놓는다. 구조 편집이 쌓여도
//   원문(original_segments·recognition_original)은 바뀌지 않고, 모든 원문·저장 자막이 정확히 한 행에 한 번씩 나와야 한다.
// 시나리오는 앞 시나리오의 저장 결과 위에 이어서 쌓인다(01 문구 수정 → 02 병합 → 03 병합 두 번 → 04 분할 → ...).
// fixture: support/server.cjs, support/browser.cjs(Chrome·용어 검토 가짜 응답).
// Playwright 프로젝트: ui(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project ui compare-structure
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정).
'use strict';

const fs = require('node:fs'); // 결과 폴더·report.json
const path = require('node:path');
const {test, expect} = require('playwright/test');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, stubReview} = require('./support/browser.cjs');
const out = path.join(root, '.state/compare-structure');
fs.mkdirSync(out, {recursive: true});
test('saved structural edits keep source-aligned comparison rows', async () => {
  const server = await startServer({script: 'run_review_browser.py', polls: 200});
  const url = server.url;
  let browser;
  const scenarios = [],
    errors = [];
  try {
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    await stubReview(page);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    // 원문 자막의 [id, 시작, 끝, 원문]과 원래 인식 결과를 떠 둔다. 시나리오마다 이 값이 그대로인지 비교한다.
    const original = await page.evaluate(() => JSON.stringify([state.result.original_segments.map(s => [s.id, s.start, s.end, s.original_text]), state.result.recognition_original]));
    // 아래 도우미는 메뉴를 거치지 않고 segment-editor.js 의 전역 SegmentEditor 로 편집 창을 바로 연다
    // (메뉴 클릭 경로는 whitebox-editor.spec.cjs 가 본다).
    async function begin() {
      await page.locator('#edit').click();
    }
    async function apply() {
      await page.getByRole('button', {
        name: '확인하고 초안에 적용',
        exact: true
      }).click();
    }
    // 첫 자막을 다음 자막과 병합한다.
    async function merge() {
      await page.evaluate(() => SegmentEditor.merge(state.result.segments[0].id, 1));
      await apply();
    }
    // 첫 자막을 5번째 글자·1.25초에서 나눈다.
    async function split() {
      await page.evaluate(() => SegmentEditor.split(state.result.segments[0].id));
      const box = page.getByRole('textbox', {
        name: '텍스트 분할 위치'
      });
      await box.evaluate(e => {
        e.setSelectionRange(5, 5);
        e.dispatchEvent(new Event('select'));
      });
      await page.getByRole('textbox', {
        name: '분할 시각',
        exact: true
      }).fill('00:00:01.250');
      await page.getByRole('button', {
        name: '분할 미리보기',
        exact: true
      }).click();
      await apply();
    }
    async function save() {
      await page.locator('#save').click();
      await page.waitForFunction(() => !state.busy && !state.editing);
    }
    /**
     * 대조 창을 열어 검사하고 스크린샷을 남긴 뒤 닫는다.
     * label: 시나리오 이름(스크린샷 파일 이름). groupSizes: 첫 행의 [원문 개수, 저장 개수]. 없으면 구조가 그대로(24행)라는 뜻.
     * groupSizes 가 있으면 행 수 = 24 - 원문 묶음 크기 + 1(첫 행만 묶이고 나머지는 1:1)이다.
     */
    async function compare(label, groupSizes) {
      await page.locator('#compare').click();
      await expect(page.locator('#compare-dialog')).toBeVisible();
      if (groupSizes) {
        await expect(page.locator('#diff-body .diff-row')).toHaveCount(24 - groupSizes[0] + 1);
        const sizes = await page.locator('#diff-body .diff-row').first().evaluate(e => [JSON.parse(e.dataset.originalIds).length, JSON.parse(e.dataset.savedIds).length]);
        expect(sizes).toEqual(groupSizes);
        // 모든 원문 id 와 저장 id 가 행들에 정확히 한 번씩 나오고, 각 저장 자막의 source_ids 가 같은 행의 원문 안에 있는지.
        expect(await page.evaluate(() => {
          const data = state.result,
            rows = [...document.querySelectorAll('#diff-body .diff-row')],
            left = rows.flatMap(r => JSON.parse(r.dataset.originalIds)),
            right = rows.flatMap(r => JSON.parse(r.dataset.savedIds));
          return left.length === data.original_segments.length && new Set(left).size === left.length && right.length === data.segments.length && new Set(right).size === right.length && rows.every(r => {
            const ids = JSON.parse(r.dataset.originalIds);
            return JSON.parse(r.dataset.savedIds).every(id => data.segments.find(s => s.id === id).source_ids.every(source => ids.includes(source)));
          });
        })).toBe(true);
        await expect(page.locator('#diff-next')).toBeEnabled();
        await page.locator('#diff-next').click();
        await expect(page.locator('.diff-row.target')).toHaveCount(1);
      } else await expect(page.locator('#diff-body .diff-row')).toHaveCount(24);
      expect(await page.evaluate(() => JSON.stringify([state.result.original_segments.map(s => [s.id, s.start, s.end, s.original_text]), state.result.recognition_original]))).toBe(original);
      // 대조 창에 가로 스크롤이 없고(반올림 1px 허용) 모든 행이 원문·저장 두 칸으로 되어 있는지.
      expect(await page.evaluate(() => {
        const d = document.querySelector('#compare-dialog');
        return d.scrollWidth <= d.clientWidth + 1 && [...d.querySelectorAll('.diff-row')].every(r => r.children.length === 2);
      })).toBe(true);
      // 각 칸의 자막 항목: 첫 자식은 시각 표시(app.js timecode 를 '.' 소수점으로), 나머지 노드를 이은 글이 원문/저장 문구와 같은지.
      if (groupSizes) expect(await page.evaluate(() => [...document.querySelectorAll('#diff-body .diff-row')].every(row => [0, 1].every(side => [...row.children[side].children].filter(c => c.dataset.segment).every(c => {
        const source = (side ? state.result.segments : state.result.original_segments).find(s => s.id === c.dataset.segment);
        return [...c.childNodes].slice(1).map(n => n.textContent).join('') === (side ? source.saved_text : source.original_text) && c.firstChild.textContent.includes(timecode(source.start).replace(',', '.'));
      }))))).toBe(true);
      scenarios.push(label);
      await page.screenshot({
        path: path.join(out, label + '.png')
      });
      await page.locator('#close-compare').click();
    }
    await begin();
    await page.locator('.segment textarea').first().fill('일반 문구 수정입니다.');
    await save();
    await compare('01-text');
    await begin();
    await merge();
    await save();
    await compare('02-merge-two', [2, 1]);
    await begin();
    await merge();
    await merge();
    await save();
    await compare('03-merge-four', [4, 1]);
    await begin();
    await split();
    await save();
    await compare('04-split', [4, 2]);
    await begin();
    // 05: 시간만 바꾼 편집은 묶음 구조([4, 2])를 바꾸지 않는다.
    await page.evaluate(() => SegmentEditor.timeEdit(state.result.segments[0].id));
    await page.getByRole('textbox', {
      name: '시작 시각',
      exact: true
    }).fill('00:00:00.100');
    await page.getByRole('button', {
      name: '시간 수정 미리보기',
      exact: true
    }).click();
    await apply();
    await save();
    await compare('05-time', [4, 2]);
    await begin();
    await merge();
    await split();
    await save();
    await compare('06-mixed', [4, 2]);
    // 07: 테마(data-theme 를 직접 바꿈)와 폭(390·1440)을 바꿔도 대조 배치가 깨지지 않는지.
    for (const theme of ['dark', 'light']) for (const width of [390, 1440]) {
      await page.setViewportSize({
        width,
        height: 900
      });
      await page.evaluate(t => {
        document.documentElement.dataset.theme = t;
      }, theme);
      await compare('07-toggle-' + theme + '-' + width, [4, 2]);
    }
    await begin();
    // 08: 구조 편집을 저장한 뒤 다시 문구만 고치고 새로 고침해도 같은 묶음이 유지되는지.
    await page.locator('.segment textarea').first().fill('저장 후 다시 수정한 문구');
    await save();
    await page.reload();
    await page.waitForFunction(() => state.result?.structure_edited && !state.busy);
    await compare('08-reload-reedit', [4, 2]);
    // 원문 연결을 명시적으로 끊은 추가 자막은 이웃 원문을 절대 빌려 오지 않아야 한다.
    await begin();
    // 0~0.05초에 꺾쇠·이모지가 든 자막을 넣는다. 원문 id 는 빈 배열이어야 하고, 글은 HTML 로 해석되지 않고 그대로 보여야 한다.
    await page.evaluate(() => SegmentEditor.add(0, .1));
    await page.getByRole('textbox', {
      name: '추가할 자막 문구'
    }).fill('<추가 자막> 😀');
    await page.getByRole('textbox', {
      name: '시작 시각',
      exact: true
    }).fill('00:00:00.000');
    await page.getByRole('textbox', {
      name: '종료 시각',
      exact: true
    }).fill('00:00:00.050');
    await page.getByRole('button', {
      name: '추가 미리보기',
      exact: true
    }).click();
    await apply();
    await save();
    await page.locator('#compare').click();
    const added = page.locator('#diff-body .diff-row').first();
    expect(await added.getAttribute('data-original-ids')).toBe('[]');
    await expect(added).toContainText('<추가 자막> 😀');
    await expect(added.locator('script')).toHaveCount(0);
    await page.locator('#close-compare').click();
    scenarios.push('09-unlinked-addition');
    expect(errors).toEqual([]);
  } finally {
    // 실패해도 어느 시나리오까지 통과했는지 남긴다.
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      scenarios,
      errors
    }, null, 2));
    if (browser) await browser.close();
    await stopServer(server);
  }
});
