// 생성 버튼 상태 검사.
// 생성 가능 여부, 주 동작 강조, 일시 정지·중지 피드백이 화면 곳곳에서 서로 어긋나지 않는지 고정한다.
// 실패한 중지 요청과 최종 실패 후 다시 시도 버튼까지 실제 업로드·시작 흐름으로 확인한다.
// 서버: run_generation_browser.py(가짜 작업 진행, 모델 추론 없음).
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
const {stillTransitions} = require('./support/still-transitions.cjs');
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..');
test('generation availability, action emphasis and pause feedback agree', async () => {
  const out = path.join(root, '.state/generation-state');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: 'run_generation_browser.py',
    dir,
    polls: 200
  });
  let browser;
  const phases = [],
    errors = [];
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
      },
      reducedMotion: 'reduce'
    });
    await stillTransitions(page);
    page.on('pageerror', e => errors.push(String(e)));
    await page.goto(url);
    await page.waitForFunction(() => state.config && !state.busy && state.batch);
    const start = page.locator('#start'),
      pause = page.locator('#generation-control');
    async function step(mode) {
      await page.evaluate(async m => {
        await api(`/api/qa/generation-step?batch_id=${state.batch.id}&mode=${m}`, {
          method: 'POST'
        });
      }, mode);
    }
    async function phase(theme, label, canStart, canControl, emphasized) {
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
    for (const theme of ['light', 'dark']) {
      if ((await page.locator('html').getAttribute('data-theme')) !== theme) await page.locator('#theme-toggle').click();
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => !state.batch && !state.busy);
      await phase(theme, 'empty', false, false, false);
      await page.locator('#files-input').setInputFiles(path.join(dir, 'review.mp4'));
      await page.waitForFunction(() => state.batch?.state === 'draft' && state.batch.jobs.length === 1 && !state.busy);
      const initial = await phase(theme, 'uploaded', true, false, false);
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
      const running = await phase(theme, 'queued-running', false, true, true);
      expect(running.control.bg).toBe(initial.start.bg);
      expect(running.control.ink).toBe(initial.start.ink);
      expect(running.control.border).toBe(initial.start.border);
      await pause.click();
      await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
      await phase(theme, 'queued-stopped-immediately', true, true, false);
      await expect(page.locator('#toast')).toContainText('방울이가 쉬고 있어요');
      await start.click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await phase(theme, 'queued-restarted', false, true, true);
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
      await page.evaluate(() => {
        delete state.batch.stop_notice;
        updateControls();
      });
      await expect(page.locator('#start-reason')).toContainText('정리한 뒤');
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
      await page.locator('#files-input').setInputFiles(path.join(dir, 'review.mp4'));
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
    stopServer(server);
  }
});
