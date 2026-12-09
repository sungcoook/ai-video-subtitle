// 웹 화면 디자인 검사(격리된 합성 화면 캡처, 내장 Playwright 패키지로 실행).
// 영상·요약·목차 보기 묶음, 편집 중 주 동작, 키보드 조작(Tab·Escape·방향키), 200% 확대 상당 폭에서 가로 넘침 없음,
// 시작 버튼이 선택 파일을 바꾸지 않는지 등 화면 계약을 고정한다. 스크린숏과 report.json 을 out 폴더에 남긴다.
// 서버: run_review_browser.py(servers[0], 완료 자막 2개), run_analysis_browser.py(servers[1], 목차·요약 포함).
// 판정 방식: check() 로 항목 이름을 통과·실패에 모으고, 끝에서 report.json 을 쓴 뒤 실패가 있으면 assert 로 멈춘다
//   (도중에 예외가 나면 report.json 은 쓰이지 않는다).
// 환경 변수: BANGUL_DESIGN_CAPTURE(캡처 이름, 기본 'after'. 'before' 면 개편 전 화면 캡처용으로 밀도·사이드바 색 판정을 건너뜀),
//   BANGUL_DESIGN_ARTIFACTS(산출물 폴더, 기본 .state/web-redesign/<캡처 이름>), PLAYWRIGHT_MODULE(다른 playwright 패키지 경로).
// fixture: support/server.cjs, support/browser.cjs(DESKTOP·allModelsReady), support/still-transitions.cjs.
// Playwright 프로젝트: design(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project design web_design
//   (= npm run design 에 포함, BANGUL_TEST_PYTHON 지정).
'use strict';

const fs = require('node:fs'); // 산출물 폴더·report.json
const path = require('node:path');
const assert = require('node:assert/strict'); // 마지막 실패 판정
const {test} = require('playwright/test');
// 영상 자동 재생 인자를 넣어야 해서 support/browser.cjs launchChrome 대신 직접 띄운다.
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, allModelsReady} = require('./support/browser.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const label = process.env.BANGUL_DESIGN_CAPTURE || 'after';
const out = process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/web-redesign', label);
fs.mkdirSync(out, {
  recursive: true
});
// 항목별 결과 모음. httpErrors: 400 이상 응답 전체(끝에서 /assets/ 만 판정), contrastFindings: 폭별 대비 미달 글자.
const failures = [],
  checks = [],
  measurements = [],
  errors = [],
  httpErrors = [],
  contrastFindings = [];
function check(name, value) {
  (value ? checks : failures).push(name);
}
const serve = name => startServer({script: name + '.py', polls: 200});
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
      viewport: DESKTOP,
      reducedMotion: 'reduce'
    });
    await stillTransitions(context);
    await allModelsReady(context);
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
    // 화면을 열고 완료 작업의 자막 행이 그려지고 글꼴이 로드될 때까지 기다린다.
    async function open(url) {
      await page.goto(url);
      await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.job.state === 'completed' && document.querySelector('#subtitle-body .segment'));
      await page.evaluate(() => document.fonts.ready);
    }
    // 대표 화면 크기 4가지에서 완료 화면의 배치·대비·자막 밀도를 잰다. 1440 에서는 보기 묶음·편집·다운로드·대조도 본다.
    for (const [width, height] of [[1440, 900], [1366, 768], [1024, 600], [390, 844]]) {
      await page.setViewportSize({
        width,
        height
      });
      await open(servers[0].url);
      // 파형이 그려졌거나 '파형 없음' 안내가 뜰 때까지 기다린다(늦게 그려지면 배치가 바뀐다).
      await page.waitForFunction(() => document.querySelector('#review-waveform .wave-canvas:not([hidden])') || document.querySelector('#review-waveform .wave-hint')?.textContent);
      await page.locator('.results').scrollIntoViewIfNeeded();
      check(width + ': player expanded by default', await page.locator('#player-content').isVisible() && (await page.locator('#player-toggle').getAttribute('aria-expanded')) === 'true');
      // 자막 밀도·정렬 기준은 영상을 접은 배치로 잰다(펼친 영상 높이만큼 자막이 덜 보이는 것은 의도된 기본 상태).
      await page.locator('#player-toggle').click();
      // 측정값(report.json 의 measurements): 자막 칸 높이, 칸 안에 완전히 보이는 자막 수, 가로 넘침, 시간 버튼과 문구 정렬
      // (시간 버튼이 문구 왼쪽, 윗줄 4px 안), 사이드바 생성 버튼·처리 현황이 사이드바 안에 들어오는지 등.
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
      // 생성 범위 슬라이더: 트랙 높이 26px, 단계 이름이 한 줄(17px 이하·잘림 없음), 사이드바 안.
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
      // 좁은 화면(760px 이하, 한 단 배치)과 낮은 화면에서는 처리 현황이 생성 버튼과 겹칠 수 있어 판정하지 않는다.
      if (width > 760 && height >= 768) check(width + ': progress footer is clear of generation actions', metric.progressClear);
      // 보이는 켜진 글자의 WCAG 대비(큰 글자 3:1, 그 밖 4.5:1). 바탕은 불투명한 첫 조상 바탕, 없으면 흰색. 반투명 글자는 뺀다.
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
        // 폭별 최소 자막 수(영상을 접은 배치). 라이트 사이드바 카드는 바탕(tokens.css --color-canvas) 위에서 흰색이어야 한다.
        const minimum = {
          1440: 14,
          1366: 11,
          1024: 7,
          390: 8
        }[width];
        if (minimum) check(width + ': baseline cue density', metric.fullCues >= minimum);
        check(width + ': white sidebar card on the canvas', metric.sideBackground === 'rgb(255, 255, 255)');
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
        // 편집 중에는 저장만 주 동작이다: 다운로드 버튼 바탕이 보조 버튼(취소)과 같아야 한다.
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
    // 반응형 경계(760·1200px 전후)와 낮은 화면에서 아주 긴 파일 이름(180자)이 두 줄 안에 머물고, 자막 칸이 160px 이상 남는지.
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
    // 자막과 요약을 길게 늘린 뒤, 목차/요약 곁 패널을 네 번 여닫아도 읽던 자막 행 위치가 2px 안으로 그대로인지.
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
    // 뒤의 처리 중·일시중지·실패 캡처에 쓸 작업 복사본.
    const visualBatch = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => state.batch === null);
    await screenshot('empty-1440');
    check('empty workspace disables grouped video control', await page.locator('#player-toggle').isDisabled());
    // 모델 칩 두 개(Cohere Transcribe·OpenAI Whisper): 7개 창 크기 × 라이트·다크에서 순서·이름·글자 넘침·두 칩의 높이와
    // 윗선·폭이 같은지, 칩이 사이드바 안에 있는지, 페이지 가로 스크롤이 없는지 본다. 끝나면 테마·창 크기를 되돌린다.
    const firstTheme = await page.evaluate(() => document.documentElement.getAttribute('data-theme'));
    for (const theme of ['light', 'dark']) {
      await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), theme);
      for (const [width, height] of [[1440, 900], [1366, 768], [1024, 768], [1024, 600], [800, 900], [720, 450], [390, 844]]) {
        await page.setViewportSize({
          width,
          height
        });
        await page.locator('#models').scrollIntoViewIfNeeded();
        const chips = await page.evaluate(() => {
          const buttons = [...document.querySelectorAll('#models [data-model]')],
            rects = buttons.map(b => b.getBoundingClientRect()),
            setup = document.querySelector('.setup').getBoundingClientRect();
          return {
            models: buttons.map(b => b.dataset.model),
            names: buttons.map(b => b.textContent.trim()),
            enabled: buttons.every(b => !b.disabled),
            fits: buttons.every(b => b.scrollWidth <= b.clientWidth + 1 && b.scrollHeight <= b.clientHeight + 1),
            rects: rects.map(r => [Math.round(r.top), Math.round(r.height), Math.round(r.width)]),
            inside: rects.every(r => r.left >= setup.left - 1 && r.right <= setup.right + 1),
            noScroll: document.documentElement.scrollWidth <= innerWidth + 1
          };
        });
        measurements.push({
          name: 'model chips',
          theme,
          width,
          height,
          rects: chips.rects
        });
        const [a, b] = chips.rects;
        check(`${theme} ${width}x${height}: two model chips in order with full names`, JSON.stringify([chips.models, chips.names]) === JSON.stringify([['cohere', 'turbo'], ['Cohere Transcribe', 'OpenAI Whisper']]) && chips.enabled);
        check(`${theme} ${width}x${height}: model chip text fits, chips share top, height and width`, chips.fits && Math.abs(a[0] - b[0]) <= 1 && Math.abs(a[1] - b[1]) <= 1 && Math.abs(a[2] - b[2]) <= 1 && a[1] >= 33, chips.rects);
        check(`${theme} ${width}x${height}: model chips stay inside the sidebar without page scroll`, chips.inside && chips.noScroll);
      }
    }
    await page.evaluate(value => document.documentElement.setAttribute('data-theme', value), firstTheme);
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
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
    // 모델 칩은 라디오 그룹 키보드 규칙을 따른다: → 는 다음(OpenAI Whisper), Home 은 처음(Cohere Transcribe).
    await page.locator('[data-model=cohere]').focus();
    await page.keyboard.press('ArrowRight');
    check('model radio keyboard arrow selects OpenAI Whisper', (await page.locator('[data-model=turbo]').getAttribute('aria-checked')) === 'true');
    await page.keyboard.press('Home');
    check('model radio Home selects Cohere Transcribe', (await page.locator('[data-model=cohere]').getAttribute('aria-checked')) === 'true');
    // 1440×900 을 200% 확대한 것과 같은 CSS 창 크기.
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
    // 완료 작업을 시작 전 상태로 꾸미고, 시작 요청에는 첫 영상이 처리 중인 작업을 돌려준다(route).
    // 시작 뒤에도 보던 영상이 바뀌지 않고 그 영상의 처리 중 화면(마스코트)으로 바뀌어야 한다.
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
    for (const server of servers) await stopServer(server);
  }
});
