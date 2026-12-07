// 생성 버튼 상태 검사.
// 생성 가능 여부, 주 동작 강조, 일시 정지·중지 피드백이 화면 곳곳에서 서로 어긋나지 않는지 고정한다.
// 실패한 중지 요청과 최종 실패 후 다시 시도 버튼까지 실제 업로드·시작 흐름으로 확인한다.
// 서버: run_generation_browser.py(가짜 작업 진행, 모델 추론 없음). /api/qa/generation-step 으로 작업 상태를
//   claim(처리 시작)·ack(중지 확인)·complete(완료)·fail(실패)로 직접 넘긴다.
// 왜: 시작 버튼·일시중지/작업 중단 버튼(#generation-control)·안내 문구(#start-reason)·알림이 각자 상태를 계산하던 시절
//   서로 어긋났다(가능한데 꺼짐, 강조가 두 곳). frontend/generation-controls.js 의 상태 흐름
//   running → stop_requested → stopped → (재시작) running 을 단계(phase)마다 버튼 활성·강조로 확인한다.
// 산출물: .state/generation-state/ 에 단계별 계산 스타일(report.json)과 테마별 스크린샷. 스크린샷은 비교하지 않는다.
// fixture: support/server.cjs, support/browser.cjs, support/still-transitions.cjs(전환을 꺼 색 끝 값을 바로 읽음).
// Playwright 프로젝트: ui(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project ui generation-state
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정).
'use strict';

const fs = require('node:fs'); // 결과 폴더·report.json
const path = require('node:path');
const {test, expect} = require('playwright/test');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome} = require('./support/browser.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const out = path.join(root, '.state/generation-state');
fs.mkdirSync(out, {recursive: true});
test('generation availability, action emphasis and pause feedback agree', async () => {
  const server = await startServer({script: 'run_generation_browser.py', polls: 200});
  let browser;
  const phases = [],
    errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({
      viewport: DESKTOP,
      reducedMotion: 'reduce'
    });
    await stillTransitions(page);
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(url);
    await page.waitForFunction(() => state.config && !state.busy && state.batch);
    const start = page.locator('#start'),
      pause = page.locator('#generation-control');
    // QA API 로 작업 상태를 넘긴다. 화면의 api()(app.js) 를 써서 토큰 헤더를 앱과 똑같이 붙인다.
    async function step(mode) {
      await page.evaluate(async m => {
        await api(`/api/qa/generation-step?batch_id=${state.batch.id}&mode=${m}`, {
          method: 'POST'
        });
      }, mode);
    }
    /**
     * 지금 단계의 버튼 상태를 판정하고 계산 스타일을 phases 에 기록한다.
     * canStart: 시작 버튼이 켜져야 하는지, canControl: #generation-control 이 켜져야 하는지,
     * emphasized: #generation-control 이 주 동작 강조(.primary)여야 하는지. 출력: 두 버튼의 색·글자 등.
     */
    async function phase(theme, label, canStart, canControl, emphasized) {
      // 마우스를 구석으로 옮겨 hover 색이 측정값에 섞이지 않게 한다.
      await page.mouse.move(0, 0);
      if (canStart) await expect(start).toBeEnabled();else await expect(start).toBeDisabled();
      if (canControl) await expect(pause).toBeEnabled();else await expect(pause).toBeDisabled();
      expect(await pause.evaluate(e => e.classList.contains('primary'))).toBe(emphasized);
      const styles = await page.evaluate(() => {
        const s = e => {
          const c = getComputedStyle(e);
          return {
            bg: c.backgroundColor,
            ink: c.color,
            border: c.borderColor,
            opacity: c.opacity,
            cursor: c.cursor,
            disabled: e.disabled,
            label: e.textContent.trim()
          };
        };
        return {
          start: s(document.querySelector('#start')),
          control: s(document.querySelector('#generation-control')),
          status: state.batch?.state
        };
      });
      phases.push({
        theme,
        label,
        ...styles
      });
      return styles;
    }
    // 테마마다 같은 흐름을 한 서버에서 이어 돈다(테마는 머리말 토글로 바꾼다).
    for (const theme of ['light', 'dark']) {
      if ((await page.locator('html').getAttribute('data-theme')) !== theme) await page.locator('#theme-toggle').click();
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => !state.batch && !state.busy);
      await phase(theme, 'empty', false, false, false);
      await page.locator('#files-input').setInputFiles(path.join(server.dir, 'review.mp4'));
      await page.waitForFunction(() => state.batch?.state === 'draft' && state.batch.jobs.length === 1 && !state.busy);
      const initial = await phase(theme, 'uploaded', true, false, false);
      // 첫 시작 요청은 503 으로 실패시킨다. 알림 뒤에도 업로드 직후와 같은 상태(시작 가능)로 돌아와야 한다.
      await page.route('**/api/batches/*/start', r => r.fulfill({
        status: 503,
        json: {
          detail: '합성 시작 실패'
        }
      }), {
        times: 1
      });
      await start.click();
      await page.waitForFunction(() => !state.busy && document.querySelector('#toast').textContent.includes('합성 시작 실패'));
      await phase(theme, 'start-failed', true, false, false);
      await start.click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      // 처리 중에는 강조가 시작 버튼에서 일시중지 버튼으로 옮겨 가고, 그 색은 업로드 직후 시작 버튼 색과 같아야 한다.
      const running = await phase(theme, 'queued-running', false, true, true);
      expect(running.control.bg).toBe(initial.start.bg);
      expect(running.control.ink).toBe(initial.start.ink);
      expect(running.control.border).toBe(initial.start.border);
      // 아직 처리 중인 영상이 없으면(대기만) 일시중지가 정리 단계 없이 곧바로 stopped 가 된다.
      await pause.click();
      await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
      await phase(theme, 'queued-stopped-immediately', true, true, false);
      await expect(page.locator('#toast')).toContainText('방울이가 쉬고 있어요');
      await start.click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await phase(theme, 'queued-restarted', false, true, true);
      // 키보드 초점 표시(:focus-visible 외곽선), hover 색, 누름(active) 색이 서로 달라야 한다.
      // Tab 을 한 번 눌러 키보드 조작 모드로 만든 뒤 focus() 해야 :focus-visible 이 켜진다.
      await page.keyboard.press('Tab');
      await pause.focus();
      expect(await pause.evaluate(e => e.matches(':focus-visible') && getComputedStyle(e).outlineStyle !== 'none')).toBe(true);
      await pause.hover();
      const hover = await pause.evaluate(e => getComputedStyle(e).backgroundColor);
      expect(hover).not.toBe(running.control.bg);
      await page.mouse.down();
      const pressed = await pause.evaluate(e => getComputedStyle(e).backgroundColor);
      expect(pressed).not.toBe(hover);
      await page.mouse.move(0, 0);
      await page.mouse.up();
      // 영상이 실제 처리 중일 때 테마를 바꿨다 돌려도 버튼 상태가 그대로인지.
      await step('claim');
      await page.waitForFunction(() => state.batch.jobs[0].state === 'processing');
      await phase(theme, 'processing', false, true, true);
      await page.locator('#theme-toggle').click();
      await phase(theme === 'light' ? 'dark' : 'light', 'mid-run-theme-switch', false, true, true);
      await page.locator('#theme-toggle').click();
      await phase(theme, 'processing-theme-restored', false, true, true);
      await page.screenshot({
        path: path.join(out, theme + '-processing.png')
      });
      // 중지 요청을 release() 할 때까지 붙잡아, 요청이 오가는 동안(state.busy) 두 버튼과 대기열 이름이 모두 꺼지는지 본다.
      let release;
      const held = new Promise(r => release = r);
      await page.route('**/api/batches/*/stop', async r => {
        await held;
        await r.continue();
      }, {
        times: 1
      });
      await pause.click();
      await page.waitForFunction(() => state.busy);
      await phase(theme, 'stop-request-pending', false, false, false);
      await expect(page.locator('#queue .queue-name')).toBeDisabled();
      release();
      await page.waitForFunction(() => state.batch?.state === 'stop_requested' && !state.busy);
      await phase(theme, 'stop-requested', false, false, false);
      await expect(pause).toContainText('일시중지 중');
      await expect(page.locator('#toast')).toContainText('마무리하고 쉴게요');
      await page.screenshot({
        path: path.join(out, theme + '-stop-requested.png')
      });
      // 서버 문구(stop_notice)가 없을 때는 기본 안내('현재 처리 단계를 정리한 뒤 ...')를 보인다.
      await page.evaluate(() => {
        delete state.batch.stop_notice;
        updateControls();
      });
      await expect(page.locator('#start-reason')).toContainText('정리한 뒤');
      // Worker 가 중지를 확인하면 stopped: 시작 버튼은 '재시작', 조작 버튼은 '작업 중단'(작업 초기화)이 된다.
      // 재시작은 확인 창을 거친다.
      await step('ack');
      await page.waitForFunction(() => state.batch?.state === 'stopped');
      await phase(theme, 'stopped', true, true, false);
      await expect(start).toHaveText('재시작');
      await expect(pause).toContainText('작업 중단');
      page.once('dialog', d => d.accept());
      await start.click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await phase(theme, 'restarted', false, true, true);
      // 중지 요청이 실패하면 상태를 거짓으로 바꾸지 않고 같은 조작 버튼을 다시 쓸 수 있게 돌려놓는다.
      await page.route('**/api/batches/*/stop', r => r.fulfill({
        status: 503,
        json: {
          detail: '합성 일시중지 실패'
        }
      }), {
        times: 1
      });
      await pause.click();
      await page.waitForFunction(() => !state.busy && document.querySelector('#toast').textContent.includes('합성 일시중지 실패'));
      await phase(theme, 'stop-failed', false, true, true);
      // 서버가 체크포인트 제어를 지원하지 않으면(이전 서버, capabilities.checkpoint_control ≠ 1) 조작 버튼을 끈다.
      await page.evaluate(() => {
        state.config.capabilities.checkpoint_control = 0;
        updateControls();
      });
      await phase(theme, 'unsupported-stop', false, false, false);
      await page.evaluate(() => {
        state.config.capabilities.checkpoint_control = 1;
        updateControls();
      });
      await phase(theme, 'supported-again', false, true, true);
      // 경합: 일시중지 요청이 서버에 닿기 직전에 작업이 끝난 경우. 서버는 '이미 종료' 응답을 주고 화면은 완료 상태가 된다.
      await page.route('**/api/batches/*/stop', async r => {
        await step('complete');
        await r.continue();
      }, {
        times: 1
      });
      await pause.click();
      await page.waitForFunction(() => state.batch?.state === 'completed' && !state.busy);
      await phase(theme, 'completed', false, false, false);
      await expect(page.locator('#toast')).toContainText('이미 종료되었습니다');
      // 두 번째 실제 업로드·시작으로 최종 실패와 다시 시도 버튼을 확인한다.
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => !state.batch && !state.busy);
      await page.locator('#files-input').setInputFiles(path.join(server.dir, 'review.mp4'));
      await page.waitForFunction(() => state.batch?.state === 'draft' && !state.busy);
      await start.click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await step('fail');
      await page.waitForFunction(() => state.batch?.state === 'failed');
      await phase(theme, 'failed', false, false, false);
      await expect(page.locator('#queue .retry')).toBeEnabled();
      // 재시도는 처리 중에도 받아 줄 뒤에 세운다. 일시중지 정리 중·초기화 중에만 버튼을 끈다(서버 409).
      expect(await page.evaluate(() => ['running', 'stop_requested', 'resetting'].map(value => {
        state.batch = { ...state.batch, state: value };
        updateQueueControls();
        return document.querySelector('#queue .retry').disabled;
      }))).toEqual([false, true, true]);
      await page.waitForFunction(() => state.batch.state === 'failed' && !document.querySelector('#queue .retry').disabled);   // 다음 SSE 가 되돌린다
      await page.screenshot({
        path: path.join(out, theme + '-failed.png')
      });
      // 다시 시도 요청을 붙잡아 두는 동안 다시 시도·대기열 이름 버튼이 꺼지고, 503 뒤에는 다시 켜져야 한다.
      let releaseRetry;
      const heldRetry = new Promise(r => releaseRetry = r);
      await page.route('**/api/videos/*/retry', async r => {
        await heldRetry;
        await r.fulfill({
          status: 503,
          json: {
            detail: '합성 재시도 실패'
          }
        });
      }, {
        times: 1
      });
      await page.locator('#queue .retry').click();
      await page.waitForFunction(() => state.busy);
      await expect(page.locator('#queue .retry')).toBeDisabled();
      await expect(page.locator('#queue .queue-name')).toBeDisabled();
      releaseRetry();
      await page.waitForFunction(() => !state.busy && document.querySelector('#toast').textContent.includes('합성 재시도 실패'));
      await expect(page.locator('#queue .retry')).toBeEnabled();
      await expect(page.locator('#queue .queue-name')).toBeEnabled();
    }
    expect(errors).toEqual([]);
  } finally {
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      phases,
      errors
    }, null, 2));
    if (browser) await browser.close();
    await stopServer(server);
  }
});
