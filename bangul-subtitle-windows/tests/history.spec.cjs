// 작업 기록 화면 검사.
// 취소, 개별 삭제, 일괄 삭제, 복구 가능한 되돌리기가 실제 로컬 API·SQLite 위에서 동작하는지 고정한다.
// 삭제·복구를 거쳐도 원본 영상 파일이 바뀌지 않는지(SHA-256) 확인한다.
// 서버: run_history_browser.py(검사 전용 영상 생성, /api/qa/history-seed 로 기록 채움, 모델 추론 없음).
//   seed 는 완료(current, '검수 영상.mp4')·정리 연습(extra)·등록만(draft)·처리 중(busy)·휴지통(trash) 기록을 만들거나
//   처음 상태로 되돌린다. 그래서 첫 화면의 기록 목록은 4행(휴지통 1건 제외)이다.
// 왜: 기록 삭제는 SQLite 의 기록만 휴지통으로 옮겨야 하고 사용자 원본·저장하지 않은 초안을 잃으면 안 된다. 처리 중 기록은
//   지울 수 없고, 다른 탭에서 지운 경우에도 그 탭의 초안은 남아야 한다.
// 판정 방식: 다른 spec 과 달리 expect 로 바로 멈추지 않고 check() 로 항목별 통과·실패를 모아 report.json 에 남긴 뒤,
//   실패가 하나라도 있으면 마지막에 던진다(한 번에 여러 계약 위반을 보려고).
// 산출물: .state/history/history/(또는 BANGUL_DESIGN_ARTIFACTS/history/)에 report.json 과 테마·폭별 스크린샷.
// fixture: support/server.cjs, support/browser.cjs(launchChrome), support/still-transitions.cjs.
// Playwright 프로젝트: design(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project design history
//   (= npm run design 에 포함, BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정).
'use strict';

const fs = require('node:fs'); // 결과 폴더·report.json, 원본 영상 읽기
const path = require('node:path');
const crypto = require('node:crypto'); // 원본 영상 SHA-256
const {test} = require('playwright/test');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {launchChrome} = require('./support/browser.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/history'), 'history');
// 테마 2 × 폭 2 = 4번 같은 흐름을 도는 긴 검사라 설정 기본값(180초)보다 늘린다.
test.setTimeout(240000);
test('history supports cancel, individual delete, bulk delete and recoverable restore', async () => {
  const checks = [],
    failures = [],
    errors = [];
  let server, browser;
  // check(이름, 통과 여부, 상세): 통과면 checks, 실패면 failures 에 쌓는다. hash: 파일 SHA-256.
  const check = (name, ok, detail) => (ok ? checks : failures).push(detail ? {
      name,
      detail
    } : name),
    hash = f => crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');
  fs.mkdirSync(out, {
    recursive: true
  });
  try {
    server = await startServer({script: 'run_history_browser.py', polls: 200});
    const url = server.url;
    // QA API 는 브라우저 밖(Node fetch)에서 부르므로 /api/config 의 작업 공간 토큰을 직접 헤더에 붙인다.
    const config = await (await fetch(url + '/api/config')).json(),
      headers = {
        'X-Workspace-Token': config.token
      };
    const seed = async () => (await fetch(url + '/api/qa/history-seed', {
      method: 'POST',
      headers
    })).json();
    await seed();
    const source = path.join(server.dir, 'review.mp4'),
      originalHash = hash(source);
    browser = await launchChrome();
    // 조합마다 seed 로 기록을 처음 상태로 되돌리고 새 context 를 만든다. 테마와 열 작업(subtitle-batch = current)을
    // 첫 화면 전에 localStorage 에 넣어, 완료된 '검수 영상.mp4' 작업이 열린 상태로 시작한다.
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
      // 행 버튼은 접근성 이름 '<영상 이름> 작업 기록 <삭제|복원>' 으로 찾는다(history.js 가 aria-label 로 붙인다).
      const rowButton = (name, action) => page.getByRole('button', {
        name: name + ' 작업 기록 ' + action,
        exact: true
      });
      async function open() {
        // 작업 기록 선택칸 맨 아래 '작업 기록 관리…' 항목으로 연다.
        await page.locator('#batch-select').selectOption('__manage_history__');
        await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length === 4 && !document.querySelector('#history-refresh').disabled);
      }
      // 기록 창의 '기록/휴지통' 탭을 바꾸고 목록을 다시 받을 때까지(새로 고침 버튼이 켜질 때까지) 기다린다.
      async function tab(trash) {
        await page.locator(`[data-history-view=${trash ? 'trash' : 'active'}]`).click();
        await page.waitForFunction(() => !document.querySelector('#history-refresh').disabled);
      }
      await open();
      check(prefix + ': running records cannot be selected or deleted', await rowButton('처리 중 합성 영상.mp4', '삭제').isDisabled());
      // 기록 창이 화면 안에 들어오고, 여는 입구('작업 기록 관리…' 항목)가 작업 선택칸 안에 그대로 있는지.
      check(prefix + ': modal fits and preserves the sidebar entry point', await page.evaluate(() => {
        const r = document.querySelector('#history-dialog').getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight && document.querySelector('#batch-select').getBoundingClientRect().width > 30 && document.querySelector('#manage-history').parentElement.id === 'batch-select';
      }));
      await page.screenshot({
        path: path.join(out, `${theme}-${width}-manage.png`)
      });
      // 개별 삭제: 확인 창 취소 → 그대로 4행. 수락 → 3행, 작업 선택칸에서도 빠짐. 휴지통에는 trash + 방금 지운 것 = 2행.
      // 복원하면 휴지통에 1행이 남고 선택칸에 같은 기록이 돌아온다.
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
      // 지금 열린 작업의 삭제: 저장하지 않은 초안이 있으면 취소 시 초안이 그대로 남아야 한다.
      await page.locator('#history-close').click();
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('저장하지 않은 합성 초안');
      await open();
      page.once('dialog', d => d.dismiss());
      await rowButton('검수 영상.mp4', '삭제').click();
      check(prefix + ': cancel preserves an unsaved edit', await page.evaluate(() => dirty() && state.editing && document.querySelector('.segment textarea').value === '저장하지 않은 합성 초안'));
      // 같은 작업을 연 두 번째 탭에도 초안을 만든 뒤, 첫 탭에서 삭제를 수락한다. 첫 탭은 서버 성공 뒤에만 화면을 비우고
      // (state.batch null, 초안·저장된 작업 id 제거), 두 번째 탭은 안내 알림만 받고 자기 초안을 지키는지 본다.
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
      // 휴지통에서 복원한 작업은 원래 저장 자막(합성 서버의 첫 문구)을 그대로 갖고 있어야 한다.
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
      // 경합: 기록 창을 연 뒤 그 작업이 처리 중으로 바뀐 경우. 서버가 다시 확인해 삭제를 거절하고('진행 중' 안내),
      // 화면은 그 행의 삭제 버튼을 끄며 초안을 지킨다.
      await fetch(url + '/api/qa/history-busy?target=current', {
        method: 'POST',
        headers
      });
      page.once('dialog', d => d.accept());
      await rowButton('검수 영상.mp4', '삭제').click();
      await page.waitForFunction(() => document.querySelector('#history-message').textContent.includes('진행 중'));
      check(prefix + ': server rechecks newly busy records without deleting any selection', await rowButton('검수 영상.mp4', '삭제').isDisabled());
      check(prefix + ': failed server deletion preserves the current unsaved draft', await page.evaluate(() => state.editing && dirty() && document.querySelector('.segment textarea').value === '실패 시 보존할 합성 초안'));
      // 전체 삭제: seed 로 되돌린 뒤 실행하면 처리 중(busy) 1행만 남고, 열린 작업이 지워져 선택이 비워진다.
      // 이어서 휴지통 전체 선택 → 복원으로 5건(기존 휴지통 1건 포함)이 모두 기록 목록에 돌아와야 한다.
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
    await stopServer(server);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error('History browser contracts failed');
});
