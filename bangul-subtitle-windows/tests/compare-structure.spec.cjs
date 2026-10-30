// 원문 대조 화면 검사.
// 분할·병합·추가로 자막 구조를 바꿔 저장한 뒤에도 대조 행이 원래 인식 결과와 맞게 정렬되는지 고정한다.
// 원문과 연결을 끊은 추가 자막이 이웃 원문을 빌려 오면 대조가 틀어지므로 그 경우를 따로 본다.
// 서버: run_review_browser.py(합성 영상·자막, 모델 추론 없음). 결과는 .state/compare-structure 에 남긴다.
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
test('saved structural edits keep source-aligned comparison rows', async () => {
  const out = path.join(root, '.state/compare-structure');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: 'run_review_browser.py',
    dir,
    polls: 200
  });
  const url = server.url;
  let browser;
  const scenarios = [],
    errors = [];
  try {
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
    await page.route('**/api/videos/*/review', async r => {
      const d = r.request().postDataJSON();
      await r.fulfill({
        json: {
          dictionary_version: 'qa',
          items: d.segments.map(s => ({
            ...s,
            issues: []
          }))
        }
      });
    });
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    const original = await page.evaluate(() => JSON.stringify([state.result.original_segments.map(s => [s.id, s.start, s.end, s.original_text]), state.result.recognition_original]));
    async function begin() {
      await page.locator('#edit').click();
    }
    async function apply() {
      await page.getByRole('button', {
        name: '확인하고 초안에 적용',
        exact: true
      }).click();
    }
    async function merge() {
      await page.evaluate(() => SegmentEditor.merge(state.result.segments[0].id, 1));
      await apply();
    }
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
    async function compare(label, groupSizes) {
      await page.locator('#compare').click();
      await expect(page.locator('#compare-dialog')).toBeVisible();
      if (groupSizes) {
        await expect(page.locator('#diff-body .diff-row')).toHaveCount(24 - groupSizes[0] + 1);
        const sizes = await page.locator('#diff-body .diff-row').first().evaluate(e => [JSON.parse(e.dataset.originalIds).length, JSON.parse(e.dataset.savedIds).length]);
        expect(sizes).toEqual(groupSizes);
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
      expect(await page.evaluate(() => {
        const d = document.querySelector('#compare-dialog');
        return d.scrollWidth <= d.clientWidth + 1 && [...d.querySelectorAll('.diff-row')].every(r => r.children.length === 2);
      })).toBe(true);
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
    await page.locator('.segment textarea').first().fill('저장 후 다시 수정한 문구');
    await save();
    await page.reload();
    await page.waitForFunction(() => state.result?.structure_edited && !state.busy);
    await compare('08-reload-reedit', [4, 2]);
    // 원문 연결을 명시적으로 끊은 추가 자막은 이웃 원문을 절대 빌려 오지 않아야 한다.
    await begin();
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
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      scenarios,
      errors
    }, null, 2));
    if (browser) await browser.close();
    stopServer(server);
  }
});
