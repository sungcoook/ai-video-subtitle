// 웹 화면 디자인 검사(격리된 합성 화면 캡처, 내장 Playwright 패키지로 실행).
// 영상·요약·목차 보기 묶음, 편집 중 주 동작, 키보드 조작(Tab·Escape·방향키), 200% 확대 상당 폭에서 가로 넘침 없음,
// 시작 버튼이 선택 파일을 바꾸지 않는지 등 화면 계약을 고정한다. 스크린숏과 report.json 을 out 폴더에 남긴다.
// 서버: run_review_browser.py, run_analysis_browser.py.
'use strict';

const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {
  test
} = require('playwright/test');
const {
  chromium
} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {
  startServer,
  stopServer
} = require('./support/server.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..');
const label = process.env.BANGUL_DESIGN_CAPTURE || 'after';
const out = process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/web-redesign', label);
fs.mkdirSync(out, {
  recursive: true
});
const failures = [],
  checks = [],
  measurements = [],
  errors = [],
  httpErrors = [],
  contrastFindings = [];
function check(name, value) {
  (value ? checks : failures).push(name);
}
async function serve(name) {
  const dir = path.join(out, name + '-' + Date.now());
  fs.mkdirSync(dir, {
    recursive: true
  });
  return startServer({
    script: name + '.py',
    dir,
    polls: 200
  });
}
test('blue workspace visual and interaction contracts', async () => {
  const servers = [];
  let browser;
  try {
    servers.push(await serve('run_review_browser'));
    servers.push(await serve('run_analysis_browser'));
    browser = await chromium.launch({
      channel: 'chrome',
      headless: true,
      args: ['--autoplay-policy=no-user-gesture-required']
    });
    const context = await browser.newContext({
      viewport: {
        width: 1440,
        height: 900
      },
      reducedMotion: 'reduce'
    });
    await stillTransitions(context);
    await context.route('**/api/config', async route => {
      const response = await route.fetch();
      const data = await response.json();
      for (const model of data.models) model.available = true;
      await route.fulfill({
        response,
        json: data
      });
    });
    const page = await context.newPage();
    page.on('pageerror', e => errors.push(String(e)));
    page.on('console', m => {
      if (m.type() === 'error' && !m.text().startsWith('Failed to load resource:')) errors.push(m.text());
    });
    page.on('response', r => {
      if (r.status() >= 400) httpErrors.push({
        status: r.status(),
        url: r.url()
      });
    });
    const screenshot = name => page.screenshot({
      path: path.join(out, name + '.png'),
      fullPage: false
    });
    async function open(url) {
      await page.goto(url);
      await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.job.state === 'completed' && document.querySelector('#subtitle-body .segment'));
      await page.evaluate(() => document.fonts.ready);
    }
    for (const [width, height] of [[1440, 900], [1366, 768], [1024, 600], [390, 844]]) {
      await page.setViewportSize({
        width,
        height
      });
      await open(servers[0].url);
      await page.waitForFunction(() => document.querySelector('#review-waveform .wave-canvas:not([hidden])') || document.querySelector('#review-waveform .wave-hint')?.textContent);
      await page.locator('.results').scrollIntoViewIfNeeded();
      check(width + ': player expanded by default', await page.locator('#player-content').isVisible() && (await page.locator('#player-toggle').getAttribute('aria-expanded')) === 'true');
      // 자막 밀도·정렬 기준은 영상을 접은 배치로 잰다(펼친 영상 높이만큼 자막이 덜 보이는 것은 의도된 기본 상태).
      await page.locator('#player-toggle').click();
      const metric = await page.evaluate(() => {
        const body = document.querySelector('#subtitle-body'),
          r = body.getBoundingClientRect();
        const row = body.querySelector('.segment'),
          time = row.querySelector('.cue-jump').getBoundingClientRect(),
          text = row.querySelector('.segment-text').getBoundingClientRect();
        const action = document.querySelector('.settings-action'),
          ar = action.getBoundingClientRect(),
          aside = document.querySelector('.setup').getBoundingClientRect();
        return {
          width: innerWidth,
          height: innerHeight,
          bodyHeight: r.height,
          topHeight: document.querySelector('.result-top').getBoundingClientRect().height,
          bottomHeight: document.querySelector('.result-bottom').getBoundingClientRect().height,
          infoText: document.querySelector('.result-info').textContent,
          fullCues: [...body.querySelectorAll('.segment')].filter(e => {
            const b = e.getBoundingClientRect();
            return b.top >= r.top && b.bottom <= r.bottom;
          }).length,
          overflow: document.documentElement.scrollWidth > innerWidth + 1 || body.scrollWidth > body.clientWidth + 1,
          aligned: time.right <= text.left && Math.abs(time.top - text.top) <= 4,
          collapsed: document.querySelector('#player-content').hidden,
          actionsInside: ar.bottom <= aside.bottom + 1,
          progressClear: document.querySelector('.progress-section').getBoundingClientRect().bottom <= document.querySelector('.setup-scroll').getBoundingClientRect().bottom + 1,
          sideHeights: [...document.querySelector('.setup-scroll').children].map(e => ({
            className: e.className,
            height: e.getBoundingClientRect().height
          })),
          font: getComputedStyle(body).fontFamily,
          sideBackground: getComputedStyle(document.querySelector('.setup')).backgroundColor
        };
      });
      measurements.push(metric);
      check(width + ': no horizontal overflow', !metric.overflow);
      check(width + ': output-stage slider track is 26px, labels fit, and it stays inside the sidebar', await page.evaluate(() => {
        const track = document.querySelector('#output-stage .stage-slider-track').getBoundingClientRect();
        const slider = document.querySelector('#output-stage').getBoundingClientRect();
        const aside = document.querySelector('.setup').getBoundingClientRect();
        const labels = [...document.querySelectorAll('.stage-slider-labels li')];
        const oneLine = labels.every(li => li.getBoundingClientRect().height <= 17 && li.scrollWidth <= li.clientWidth);
        return track.height === 26 && slider.left >= aside.left && slider.right <= aside.right && oneLine;
      }));
      check(width + ': time aligned', metric.aligned);
      check(width + ': player collapses by toggle', metric.collapsed);
      check(width + ': generation footer stays inside its panel', metric.actionsInside);
      if (width > 760 && height >= 768) check(width + ': progress footer is clear of generation actions', metric.progressClear);
      const contrast = await page.evaluate(() => {
        const rgb = s => (s.match(/[\d.]+/g) || []).map(Number),
          lum = c => {
            const v = c.slice(0, 3).map(n => {
              n /= 255;
              return n <= .04045 ? n / 12.92 : Math.pow((n + .055) / 1.055, 2.4);
            });
            return .2126 * v[0] + .7152 * v[1] + .0722 * v[2];
          };
        const failures = [];
        for (const e of document.querySelectorAll('body *')) {
          const text = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
          if (!text || text === '*' || e.closest('button:disabled,[aria-disabled=true],.sr-only,script,style')) continue;
          const c = getComputedStyle(e),
            r = e.getBoundingClientRect();
          if (!e.getClientRects().length || c.visibility !== 'visible' || r.width < 2 || r.height < 2) continue;
          let parent = e,
            bg;
          while (parent) {
            const color = rgb(getComputedStyle(parent).backgroundColor);
            if (color.length === 3 || color[3] > .99) {
              bg = color;
              break;
            }
            parent = parent.parentElement;
          }
          if (!bg) bg = [255, 255, 255];
          const fg = rgb(c.color);
          if (fg.length > 3 && fg[3] < 1) continue;
          const a = lum(fg),
            b = lum(bg),
            ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05);
          const large = parseFloat(c.fontSize) >= 24 || parseFloat(c.fontSize) >= 18.66 && parseInt(c.fontWeight) >= 700;
          if (ratio < (large ? 3 : 4.5)) failures.push({
            text: text.slice(0, 70),
            ratio: Number(ratio.toFixed(2)),
            color: c.color,
            background: bg
          });
        }
        return failures;
      });
      contrastFindings.push({
        width,
        failures: contrast
      });
      check(width + ': visible enabled text meets contrast target', contrast.length === 0);
      if (label !== 'before') {
        const minimum = {
          1440: 14,
          1366: 11,
          1024: 7,
          390: 8
        }[width];
        if (minimum) check(width + ': baseline cue density', metric.fullCues >= minimum);
        check(width + ': white sidebar card on the blue canvas', metric.sideBackground === 'rgb(255, 255, 255)');
      }
      await screenshot('completed-' + width);
      await page.locator('#download-toggle').click();
      const menu = await page.locator('#download-menu').boundingBox();
      check(width + ': download menu remains inside viewport', menu.x >= 0 && menu.x + menu.width <= width + 1 && menu.y >= 0 && menu.y + menu.height <= height + 1);
      await page.keyboard.press('Escape');
      if (width === 1440) {
        check('video, chapters/summary, questions, table and JSON share the ordered view group', await page.locator('.view-controls button').evaluateAll(elements => elements.map(e => e.id).join(',') === 'player-toggle,overview-toggle,question-toggle,table-toggle,json-toggle'));
        check('collapsed video consumes no separate header space', !(await page.locator('#review-player').isVisible()));
        await page.locator('#player-toggle').click();
        check('grouped video control expands media', (await page.locator('#review-player').isVisible()) && (await page.locator('#player-toggle').getAttribute('aria-expanded')) === 'true');
        await page.locator('#player-toggle').click();
        await page.locator('#edit').click();
        await screenshot('editing');
        check('editing leaves save as the sole primary action', await page.locator('#download-toggle').evaluate(e => getComputedStyle(e).backgroundColor === getComputedStyle(document.querySelector('#cancel')).backgroundColor));
        await page.locator('#cancel').click();
        await page.locator('#download-toggle').click();
        await screenshot('download');
        await page.keyboard.press('Escape');
        await page.locator('#compare').click();
        await screenshot('compare');
        await page.locator('#close-compare').click();
      }
    }
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    await open(servers[1].url);
    for (const [width, height] of [[759, 600], [761, 600], [1200, 768], [1201, 768], [1024, 480]]) {
      await page.setViewportSize({
        width,
        height
      });
      await open(servers[0].url);
      // 자막 공간 기준은 영상을 접은 배치로 잰다(영상은 기본으로 펼쳐져 있다, 2026-11-01).
      if ((await page.locator('#player-toggle').getAttribute('aria-expanded')) === 'true') await page.locator('#player-toggle').click();
      const edge = await page.evaluate(() => {
        const name = document.querySelector('#file-name');
        name.textContent = '가'.repeat(180) + '.mp4';
        const s = getComputedStyle(name);
        const body = document.querySelector('#subtitle-body');
        return {
          overflow: document.documentElement.scrollWidth > innerWidth + 1,
          nameHeight: name.getBoundingClientRect().height,
          lineHeight: parseFloat(s.lineHeight),
          bodyHeight: body.clientHeight
        };
      });
      check(width + 'x' + height + ': long filename stays within two lines and leaves transcript room', !edge.overflow && edge.nameHeight <= edge.lineHeight * 2 + 1 && edge.bodyHeight >= 160);
    }
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    await open(servers[1].url);
    const restoration = await page.evaluate(() => {
      const body = document.querySelector('#subtitle-body'),
        summary = document.querySelector('#whole-summary-content'),
        rows = document.querySelector('#subtitle-rows');
      const original = summary.textContent,
        spacer = document.createElement('div');
      spacer.textContent = '읽기 위치 보존을 위한 합성 문장입니다.\n'.repeat(60);
      spacer.className = 'whole-summary-content';
      rows.prepend(spacer);
      summary.textContent = '긴 요약에서 원래 읽던 자막으로 복귀해야 합니다.\n\n'.repeat(80);
      const cue = rows.querySelector('.segment');
      body.scrollTop += cue.getBoundingClientRect().top - body.getBoundingClientRect().top;
      const offset = cue.getBoundingClientRect().top - body.getBoundingClientRect().top;
      // 곁 패널(2026-11-02): 목차/요약을 열고 닫는 동안 자막 읽기 위치가 움직이지 않는다.
      const deltas = [];
      for (let step = 0; step < 4; step++) {
        document.querySelector('#overview-toggle').click();
        deltas.push(cue.getBoundingClientRect().top - body.getBoundingClientRect().top - offset);
      }
      spacer.remove();
      summary.textContent = original;
      return deltas;
    });
    check('opening, switching and closing side panels keeps the transcript position', restoration.every(n => Math.abs(n) < 2));
    await page.locator('#overview-toggle').click();
    await page.waitForFunction(() => document.querySelector('#whole-summary-state').textContent.includes('완료'));
    check('side panel shows the whole summary above the chapters beside the visible transcript', (await page.locator('#whole-summary').isVisible()) && (await page.locator('#chapter-navigation').isVisible()) && (await page.locator('#subtitle-body').isVisible()) && (await page.locator('#whole-summary').boundingBox()).y < (await page.locator('#chapter-navigation').boundingBox()).y);
    await page.locator('#subtitle-body').evaluate(e => e.scrollTop = 0);
    await screenshot('overview-1440');
    await page.setViewportSize({
      width: 390,
      height: 844
    });
    await page.locator('.results').scrollIntoViewIfNeeded();
    await screenshot('overview-390');
    const visualBatch = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => state.batch === null);
    await screenshot('empty-1440');
    check('empty workspace disables grouped video control', await page.locator('#player-toggle').isDisabled());
    await page.locator('#model-hint').focus();
    await page.waitForFunction(() => document.querySelector('#model-help').classList.contains('is-visible'));
    await screenshot('tooltip');
    await page.keyboard.press('Escape');
    check('tooltip dismisses with Escape', !(await page.locator('#model-help').evaluate(e => e.classList.contains('is-visible'))));
    // 작업 기록 줄은 선택칸 → 새 작업 순서다.
    await page.locator('#batch-select').focus();
    await page.keyboard.press('Tab');
    check('Tab reaches the new task button after work history', await page.evaluate(() => document.activeElement.id === 'new-batch'));
    await page.locator('#drop-zone').focus();
    await page.keyboard.press('Enter');
    check('keyboard opens upload choices', await page.locator('#upload-choice-menu').isVisible());
    await page.keyboard.press('Escape');
    check('Escape closes upload choices', !(await page.locator('#upload-choice-menu').isVisible()));
    await page.locator('[data-model=turbo]').focus();
    await page.keyboard.press('ArrowLeft');
    check('model radio keyboard arrow selects Medium', (await page.locator('[data-model=medium]').getAttribute('aria-checked')) === 'true');
    await page.keyboard.press('End');
    check('model radio End selects Large', (await page.locator('[data-model=turbo]').getAttribute('aria-checked')) === 'true');
    await page.setViewportSize({
      width: 720,
      height: 450
    });
    await page.locator('#start').scrollIntoViewIfNeeded();
    check('200 percent equivalent layout viewport has no horizontal overflow', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    // 화면 표시용 상태 가짜 데이터: 실제 데이터와 실제 모델 호출 없음.
    for (const visual of ['processing', 'stopped', 'failed']) {
      await page.evaluate(({
        visual,
        batch
      }) => {
        state.batch = JSON.parse(JSON.stringify(batch));
        state.batch.state = visual === 'processing' ? 'running' : visual === 'failed' ? 'partial' : 'stopped';
        const job = state.batch.jobs[0];
        job.name = '한글 자막과 목차를 검토하는 긴 이름의 합성 영상.mp4';
        job.state = visual;
        job.progress = .43;
        state.selected = job.id;
        state.result = null;
        state.loading = false;
        state.reviewedJob = null;
        renderQueue();
        renderProgress();
        renderResult();
        updateControls();
      }, {
        visual,
        batch: visualBatch
      });
      await screenshot(visual + '-1440');
    }
    // 늦게 오는 합성 시작 응답으로 실제 시작 처리기를 돌린다.
    await open(servers[0].url);
    await page.evaluate(() => {
      state.source?.close();
      state.source = null;
      state.batch.state = 'draft';
      for (const j of state.batch.jobs) j.state = 'waiting';
      for (const m of state.config.models) m.available = true;
      state.batch.worker = {
        accepting: true
      };
      state.result = null;
      state.reviewedJob = null;
      renderResult();
      updateControls();
    });
    await page.route('**/api/batches/*/start', async route => {
      const batch = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
      batch.state = 'running';
      batch.jobs[0].state = 'processing';
      await route.fulfill({
        json: batch
      });
    });
    await page.locator('#start').click();
    await page.waitForFunction(() => state.reviewedJob?.state === 'processing');
    check('start updates selected review without switching files', await page.locator('.processing-mascot').isVisible());
    await page.unroute('**/api/batches/*/start');
    check('no JavaScript or console errors', errors.length === 0);
    check('no failed application assets', httpErrors.filter(e => e.url.includes('/assets/')).length === 0);
    const report = {
      label,
      checks,
      failures,
      measurements,
      errors,
      httpErrors,
      contrastFindings,
      browser: await browser.version()
    };
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify(report, null, 2));
    console.log(JSON.stringify(report, null, 2));
    assert.equal(failures.length, 0, failures.join('\n'));
  } finally {
    if (browser) await browser.close();
    for (const server of servers) {
      try {
        await fetch(server.url + '/api/qa/shutdown', {
          method: 'POST'
        });
      } catch {}
      await new Promise(r => setTimeout(r, 400));
      stopServer(server);
    }
  }
});
