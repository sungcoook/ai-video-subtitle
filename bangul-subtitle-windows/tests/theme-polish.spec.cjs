// 테마 전환 다듬기 검사.
// 라이트·다크가 같은 배치(위치·크기)와 글꼴을 공유하고, 바뀌는 것은 색뿐인지 노드별로 비교한다.
// 해·달 전환 스위치가 키보드(Space·Enter)로 동작하고 초점을 유지하며, 동작 줄이기 설정에서도 손잡이 이동 애니메이션이 남는지(2026-11-11 사용자 결정),
// 탭 아이콘이 정사각 이미지인지도 확인한다.
// 서버: run_review_browser.py.
'use strict';

const fs = require('node:fs'),
  path = require('node:path');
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
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..');
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/theme-polish'), 'parity');
test('themes share geometry and typography with an accessible sun moon switch', async () => {
  const checks = [],
    failures = [],
    errors = [],
    metrics = [];
  let server, browser;
  const check = (name, ok, detail) => (ok ? checks : failures).push(detail ? {
    name,
    detail
  } : name);
  fs.mkdirSync(out, {
    recursive: true
  });
  try {
    const dir = path.join(out, 'fixture-' + Date.now());
    fs.mkdirSync(dir);
    server = await startServer({
      script: 'run_review_browser.py',
      dir,
      polls: 200
    });
    const url = server.url;
    browser = await chromium.launch({
      channel: 'chrome',
      headless: true
    });
    const c = await browser.newContext({
        viewport: {
          width: 1440,
          height: 900
        },
        deviceScaleFactor: 1,
        reducedMotion: 'reduce'
      }),
      page = await c.newPage();
    page.on('pageerror', e => errors.push(String(e)));
    page.setDefaultTimeout(15000);
    async function ready(mode, width, height) {
      await page.setViewportSize({
        width,
        height
      });
      await page.goto(url);
      await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.segments?.length === 24);
      await page.evaluate(() => document.fonts.ready);
      await page.evaluate(mode => {
        state.source?.close();
        for (const m of state.config.models) m.available = true;
        state.batch.worker = {
          accepting: true
        };
        state.batch.state = 'completed';
        state.batch.completed = state.batch.workflow_completed = 2;
        state.batch.failed = state.batch.workflow_failed = 0;
        state.batch.jobs.forEach((j, i) => {
          j.name = j.relative_path = i ? '작업 검토 안내.mp4' : '현장 안전교육.mp4';
          j.state = 'completed';
          j.workflow_state = 'completed';
          j.workflow_phase = 'completed';
          j.started = 1000;
          j.finished = j.workflow_finished = 1060;
        });
        state.selected = state.batch.jobs[0].id;
        if (mode === 'draft') {
          state.batch.state = 'draft';
          state.batch.completed = state.batch.workflow_completed = 0;
          for (const j of state.batch.jobs) {
            j.state = 'waiting';
            j.workflow_state = 'queued';
            j.progress = 0;
            j.started = null;
          }
          state.result = null;
        }
        if (mode === 'processing' || mode === 'failed') {
          const j = state.batch.jobs[0];
          state.batch.state = mode === 'processing' ? 'running' : 'partial';
          state.batch.completed = state.batch.workflow_completed = 1;
          j.state = mode;
          j.workflow_state = mode === 'processing' ? 'processing' : 'failed';
          j.workflow_phase = 'transcription';
          j.progress = .43;
          j.started = Date.now() / 1000 - 12;
          if (mode === 'failed') {
            j.error = '합성 오류 · 재시도 표시 확인';
            state.batch.failed = state.batch.workflow_failed = 1;
          }
          state.result = null;
        }
        renderQueue();
        renderProgress();
        renderResult();
        updateControls();
      }, mode);
      // 검토 파형은 화면에 보일 때만 불러온다. 좁은 화면에서 검토 영역이 아래에 있으면 기다리지 않는다.
      if (['completed', 'edit', 'video', 'menu'].includes(mode)) await page.waitForFunction(() => {
        const host = document.querySelector('#review-waveform'),
          box = host.getBoundingClientRect();
        return host.dataset.ready === 'true' || !host.getClientRects().length || box.bottom < 0 || box.top > innerHeight;
      });
      if (mode === 'edit') await page.locator('#edit').click();
      if (mode === 'video') await page.waitForFunction(() => document.querySelector('#review-video').readyState >= 2);
      if (mode === 'menu') await page.locator('#download-toggle').click();
      await page.mouse.move(0, 0);
      await page.waitForTimeout(220);
    }
    function layout() {
      return [...document.querySelectorAll('body *')].filter(e => e.getClientRects().length && !e.closest('svg,.theme-thumb') && !['SCRIPT', 'STYLE', 'OPTION'].includes(e.tagName)).map(e => {
        const r = e.getBoundingClientRect(),
          s = getComputedStyle(e);
        return {
          tag: e.tagName,
          id: e.id,
          cls: typeof e.className === 'string' ? e.className : '',
          x: r.x,
          y: r.y,
          w: r.width,
          h: r.height,
          font: s.fontFamily,
          size: s.fontSize,
          weight: s.fontWeight,
          line: s.lineHeight,
          spacing: s.letterSpacing,
          padding: s.padding,
          margin: s.margin
        };
      });
    }
    for (const [width, height] of [[1440, 900], [1024, 768], [390, 844]]) for (const mode of ['completed', 'draft', 'processing', 'failed', 'edit', 'video', 'menu']) {
      await ready(mode, width, height);
      const samples = {};
      for (const theme of ['dark', 'light']) {
        if ((await page.locator('html').getAttribute('data-theme')) !== theme) await page.locator('#theme-toggle').click();
        await page.waitForTimeout(210);
        samples[theme] = await page.evaluate(layout);
        await page.screenshot({
          path: path.join(out, `${width}-${mode}-${theme}.png`)
        });
        check(`${width} ${mode} ${theme}: switch has stable name, checked state and geometry`, await page.locator('#theme-toggle').evaluate((e, theme) => {
          const r = e.getBoundingClientRect();
          return e.getAttribute('role') === 'switch' && e.getAttribute('aria-label') === '다크 모드' && e.getAttribute('aria-checked') === String(theme === 'dark') && r.width === 56 && r.height === 36 && getComputedStyle(e.querySelector(theme === 'dark' ? '.theme-moon' : '.theme-sun')).display !== 'none';
        }, theme));
        check(`${width} ${mode} ${theme}: switch knob follows the theme (light: TDS white knob, grey icon; dark: blue knob, white icon)`, await page.locator('.theme-thumb').evaluate((e, theme) => {
          const s = getComputedStyle(e);
          return theme === 'light' ? s.backgroundColor === 'rgb(255, 255, 255)' && s.color === 'rgb(78, 89, 104)' : s.backgroundColor === 'rgb(25, 101, 211)' && s.color === 'rgb(255, 255, 255)';
        }, theme));
        if (mode === 'completed' || mode === 'menu') {
          check(`${width} ${mode} ${theme}: export buttons share size, padding and type without clipped labels`, await page.evaluate(() => {
            const a = document.querySelector('#download-toggle'),
              b = document.querySelector('#batch-download-start'),
              ra = a.getBoundingClientRect(),
              rb = b.getBoundingClientRect(),
              sa = getComputedStyle(a),
              sb = getComputedStyle(b);
            return ra.height === 40 && rb.height === ra.height && ra.width === rb.width && sa.padding === sb.padding && sa.fontSize === sb.fontSize && a.scrollWidth <= a.clientWidth && b.scrollWidth <= b.clientWidth;
          }));
        }
        if (mode !== 'edit') check(`${width} ${mode} ${theme}: compare shares the edit border and control surface`, await page.evaluate(() => {
          const a = getComputedStyle(document.querySelector('#edit')),
            b = getComputedStyle(document.querySelector('#compare'));
          return a.borderColor === b.borderColor && a.borderWidth === b.borderWidth && a.borderStyle === b.borderStyle && a.backgroundColor === b.backgroundColor && b.borderColor !== 'rgba(0, 0, 0, 0)';
        }));
        if (theme === 'light') check(`${width} ${mode}: light sidebar stage text uses card ink or done blue and pulse uses the progress color`, await page.evaluate(() => {
          const es = [...document.querySelectorAll('.setup .workflow-stages li,.setup .workflow-stages small')].filter(e => e.getClientRects().length),
            root = getComputedStyle(document.documentElement);
          return es.every(e => ['rgb(25, 31, 40)', 'rgb(16, 101, 204)', 'rgb(103, 108, 124)'].includes(getComputedStyle(e).color)) && root.getPropertyValue('--color-stage-pulse').trim().toLowerCase() === root.getPropertyValue('--color-progress').trim().toLowerCase();
        }));
        if (theme === 'dark') check(`${width} ${mode}: both neutral panels are gently brighter than canvas`, await page.evaluate(() => {
          const a = getComputedStyle(document.querySelector('.setup')),
            b = getComputedStyle(document.querySelector('.results'));
          return a.backgroundColor === 'rgb(32, 32, 32)' && a.backgroundColor === b.backgroundColor && getComputedStyle(document.body).backgroundColor === 'rgb(15, 15, 15)';
        }));
      }
      const diff = [];
      if (samples.light.length !== samples.dark.length) diff.push('node count');else for (let i = 0; i < samples.light.length; i++) for (const key of Object.keys(samples.light[i])) if (samples.light[i][key] !== samples.dark[i][key]) diff.push({
        node: i,
        key,
        light: samples.light[i][key],
        dark: samples.dark[i][key]
      });
      metrics.push({
        width,
        height,
        mode,
        nodes: samples.dark.length,
        differences: diff
      });
      check(`${width} ${mode}: text, controls and workspace geometry are identical across themes`, diff.length === 0, diff.slice(0, 12));
    }
    for (const width of [320, 390, 1024, 1440]) {
      await page.setViewportSize({
        width,
        height: 900
      });
      check(width + ': header text fits beside the switch and server controls', await page.evaluate(() => {
        const c = document.querySelector('.connection').getBoundingClientRect(),
          d = document.querySelector('.brand .subtitle').getBoundingClientRect();
        return document.documentElement.scrollWidth <= innerWidth + 1 && d.right < c.left && d.bottom <= 64;
      }));
    }
    await page.locator('#theme-toggle').focus();
    await page.keyboard.press('Space');
    check('Space toggles the native switch and retains focus', await page.locator('#theme-toggle').evaluate(e => e.matches(':focus-visible') && e.getAttribute('aria-checked') === 'true'));
    await page.keyboard.press('Enter');
    check('Enter toggles back to light', (await page.locator('#theme-toggle').getAttribute('aria-checked')) === 'false');
    await page.emulateMedia({
      reducedMotion: 'reduce'
    });
    check('reduced motion keeps thumb travel animation', await page.locator('.theme-thumb').evaluate(e => getComputedStyle(e).transitionDuration !== '0s'));
    const icon = await page.evaluate(async () => {
      const e = document.querySelector('link[rel=icon]'),
        i = new Image();
      i.src = e.href;
      await i.decode();
      return {
        path: e.getAttribute('href'),
        width: i.naturalWidth,
        height: i.naturalHeight
      };
    });
    check('tab icon uses a dedicated square raster with transparent side padding', icon.path.includes('bangwooli_favicon.png') && icon.width === 64 && icon.height === 64, icon);
    check('no JavaScript exceptions', errors.length === 0, errors);
  } finally {
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      checks,
      failures,
      errors,
      metrics
    }, null, 2));
    if (browser) await browser.close();
    stopServer(server);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error('Theme parity failed');
});
