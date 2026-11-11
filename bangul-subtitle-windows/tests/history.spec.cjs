// 작업 기록 화면 검사.
// 취소, 개별 삭제, 일괄 삭제, 복구 가능한 되돌리기가 실제 로컬 API·SQLite 위에서 동작하는지 고정한다.
// 삭제·복구를 거쳐도 원본 영상 파일이 바뀌지 않는지(SHA-256) 확인한다.
// 서버: run_history_browser.py(검사 전용 영상 생성, /api/qa/history-seed 로 기록 채움, 모델 추론 없음).
'use strict';

const fs = require('node:fs'),
  path = require('node:path'),
  crypto = require('node:crypto');
const {
    test
  } = require('playwright/test'),
  {
    chromium
  } = require('playwright');
const {
  startServer,
  stopServer
} = require('./support/server.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..');
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/history'), 'history');
test.setTimeout(240000);
test('history supports cancel, individual delete, bulk delete and recoverable restore', async () => {
  const checks = [],
    failures = [],
    errors = [];
  let server, browser;
  const check = (name, ok, detail) => (ok ? checks : failures).push(detail ? {
      name,
      detail
    } : name),
    hash = f => crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');
  fs.mkdirSync(out, {
    recursive: true
  });
  try {
    const dir = path.join(out, 'fixture-' + Date.now());
    fs.mkdirSync(dir);
    server = await startServer({
      script: 'run_history_browser.py',
      dir,
      polls: 200
    });
    const url = server.url;
    const config = await (await fetch(url + '/api/config')).json(),
      headers = {
        'X-Workspace-Token': config.token
      };
    const seed = async () => (await fetch(url + '/api/qa/history-seed', {
      method: 'POST',
      headers
    })).json();
    await seed();
    const source = path.join(dir, 'review.mp4'),
      originalHash = hash(source);
    browser = await chromium.launch({
      channel: 'chrome',
      headless: true
    });
    for (const theme of ['light', 'dark']) for (const [width, height] of [[1440, 900], [390, 844]]) {
      const ids = await seed(),
        c = await browser.newContext({
          viewport: {
            width,
            height
          },
          reducedMotion: 'reduce'
        });
      await stillTransitions(c);
      await c.addInitScript(({
        theme,
        id
      }) => {
        localStorage.setItem('bangul-ui-theme', theme);
        localStorage.setItem('subtitle-batch', id);
      }, {
        theme,
        id: ids.current
      });
      const page = await c.newPage();
      page.on('pageerror', e => errors.push(String(e)));
      page.setDefaultTimeout(15000);
      await page.goto(url);
      await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
      await page.evaluate(() => document.fonts.ready);
      const prefix = `${theme} ${width}`;
      const rows = () => page.locator('#history-list .history-row');
      const rowButton = (name, action) => page.getByRole('button', {
        name: name + ' 작업 기록 ' + action,
        exact: true
      });
      async function open() {
        // 작업 기록 선택칸 맨 아래 '작업 기록 관리…' 항목으로 연다.
        await page.locator('#batch-select').selectOption('__manage_history__');
        await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length === 4 && !document.querySelector('#history-refresh').disabled);
      }
      async function tab(trash) {
        await page.locator(`[data-history-view=${trash ? 'trash' : 'active'}]`).click();
        await page.waitForFunction(() => !document.querySelector('#history-refresh').disabled);
      }
      await open();
      check(prefix + ': running records cannot be selected or deleted', await rowButton('처리 중 합성 영상.mp4', '삭제').isDisabled());
      check(prefix + ': modal fits and preserves the sidebar entry point', await page.evaluate(() => {
        const r = document.querySelector('#history-dialog').getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight && document.querySelector('#batch-select').getBoundingClientRect().width > 30 && document.querySelector('#manage-history').parentElement.id === 'batch-select';
      }));
      await page.screenshot({
        path: path.join(out, `${theme}-${width}-manage.png`)
      });
      page.once('dialog', d => d.dismiss());
      await rowButton('정리 연습.mp4', '삭제').click();
      check(prefix + ': cancelling deletion preserves four records', (await rows().count()) === 4);
      page.once('dialog', d => d.accept());
      await rowButton('정리 연습.mp4', '삭제').click();
      await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length === 3 && !document.querySelector('#history-refresh').disabled);
      check(prefix + ': individual delete removes only that visible record', (await page.locator(`#batch-select option[value="${ids.extra}"]`).count()) === 0);
      await tab(true);
      check(prefix + ': deleted item is in the recoverable trash', (await rows().count()) === 2);
      page.once('dialog', d => d.accept());
      await rowButton('정리 연습.mp4', '복원').click();
      await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length === 1 && !document.querySelector('#history-refresh').disabled);
      check(prefix + ': restore returns the same record to the selector', (await page.locator(`#batch-select option[value="${ids.extra}"]`).count()) === 1);
      await page.locator('#history-close').click();
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('저장하지 않은 합성 초안');
      await open();
      page.once('dialog', d => d.dismiss());
      await rowButton('검수 영상.mp4', '삭제').click();
      check(prefix + ': cancel preserves an unsaved edit', await page.evaluate(() => dirty() && state.editing && document.querySelector('.segment textarea').value === '저장하지 않은 합성 초안'));
      const other = await c.newPage();
      await other.goto(url);
      await other.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
      await other.locator('#edit').click();
      await other.locator('.segment textarea').first().fill('다른 화면의 합성 초안');
      let warning = '';
      page.once('dialog', async d => {
        warning = d.message();
        await d.accept();
      });
      await rowButton('검수 영상.mp4', '삭제').click();
      await page.waitForFunction(() => state.batch === null && !document.querySelector('#history-refresh').disabled);
      check(prefix + ': confirmed current deletion clears view only after server success', warning.includes('저장되지 않은') && (await page.evaluate(() => !state.editing && state.draft.size === 0 && localStorage.getItem('subtitle-batch') === null)));
      await other.waitForFunction(() => document.querySelector('#toast').textContent.includes('다른 화면에서 이 기록'));
      check(prefix + ': deletion in another tab preserves that tab unsaved draft', await other.evaluate(() => state.editing && dirty() && document.querySelector('.segment textarea').value === '다른 화면의 합성 초안'));
      await other.close();
      await tab(true);
      page.once('dialog', d => d.accept());
      await rowButton('검수 영상.mp4', '복원').click();
      await page.waitForFunction(() => !document.querySelector('#history-refresh').disabled);
      await page.locator('#history-close').click();
      await page.locator('#batch-select').selectOption(ids.current);
      await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
      check(prefix + ': restored record retains original saved subtitles', (await page.locator('.segment-text').first().innerText()) === '작업 전에는 장비 상태를 먼저 확인합니다.');
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('실패 시 보존할 합성 초안');
      await open();
      await fetch(url + '/api/qa/history-busy?target=current', {
        method: 'POST',
        headers
      });
      page.once('dialog', d => d.accept());
      await rowButton('검수 영상.mp4', '삭제').click();
      await page.waitForFunction(() => document.querySelector('#history-message').textContent.includes('진행 중'));
      check(prefix + ': server rechecks newly busy records without deleting any selection', await rowButton('검수 영상.mp4', '삭제').isDisabled());
      check(prefix + ': failed server deletion preserves the current unsaved draft', await page.evaluate(() => state.editing && dirty() && document.querySelector('.segment textarea').value === '실패 시 보존할 합성 초안'));
      await seed();
      await page.locator('#history-refresh').click();
      await page.waitForFunction(() => !document.querySelector('#history-refresh').disabled);
      page.once('dialog', d => d.accept());
      await page.locator('#history-delete-all').click();
      await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length === 1 && !document.querySelector('#history-refresh').disabled);
      check(prefix + ': bulk clear excludes the running record and resets selected history', await page.evaluate(() => state.batch === null && document.querySelector('#batch-select').options.length === 3 && document.querySelector('#history-delete-all').disabled));
      await tab(true);
      await page.locator('#history-select-all').check();
      page.once('dialog', d => d.accept());
      await page.locator('#history-apply').click();
      await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length === 0 && !document.querySelector('#history-refresh').disabled);
      await tab(false);
      check(prefix + ': bulk restore recovers all original records', (await rows().count()) === 5);
      await page.screenshot({
        path: path.join(out, `${theme}-${width}-restored.png`)
      });
      await page.keyboard.press('Escape');
      // close 이벤트는 비동기라 초점 복귀를 잠시 기다린다.
      check(prefix + ': Escape closes modal and returns keyboard focus', await page.waitForFunction(() => !document.querySelector('#history-dialog').open && Boolean(document.activeElement.closest('#batch-select')), null, {timeout: 2000}).then(() => true, () => false));
      check(prefix + ': cleanup never changes or deletes original video bytes', hash(source) === originalHash);
      await c.close();
    }
    check('no JavaScript exceptions', errors.length === 0, errors);
  } finally {
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      checks,
      failures,
      errors
    }, null, 2));
    if (browser) await browser.close();
    stopServer(server);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error('History browser contracts failed');
});
