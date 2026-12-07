// 테마 전체 동작 검사(격리된 합성 작업 폴더, 모델 추론 없음).
// 테마 선택 저장·새로고침 복원, 빠른 연속 클릭, 운영체제 설정과의 우선순위를 고정한다.
// 테마를 바꿔도 편집 중 초안·커서·한글 조합, 열린 메뉴, 재생 중 영상, 파형·진행 표시가 그대로인지,
// 결과·변경 요청을 새로 보내지 않는지 확인한다. 다크 표면 색이 중립 회색인지와 글자 대비도 잰다.
// 서버: run_review_browser.py(servers[0], 완료 자막 2개), run_analysis_browser.py(servers[1], 목차·요약 포함),
//   run_waveform_browser.py(servers[2], 실제 디코딩되는 음성이 있는 파형 영상). 세 서버를 처음에 함께 띄운다.
// 왜: 테마 전환이 화면을 다시 그리는 방식이면 편집 초안·한글 조합·열린 메뉴·재생 위치가 사라지고 결과를 다시 요청한다.
//   전환은 <html data-theme> 속성과 CSS 변수만 바꿔야 한다(frontend/theme.js). 첫 방문은 운영체제 설정과 무관하게 라이트다.
// theme.js 응답 끝에 검사용 코드를 이어 붙여(route) 테마가 본문·첫 프레임보다 먼저 정해지는지 잰다. 그래서 theme.js 는
//   줄바꿈으로 끝나야 한다(theme.js 머리 주석 참고).
// 판정 방식: check() 로 항목별 통과·실패를 모아 report.json(대비 실패 목록·행 밀도·브라우저 버전 포함)에 남기고,
//   실패가 있으면 마지막에 던진다.
// 산출물: .state/light-dark/theme-regression/(또는 BANGUL_DESIGN_ARTIFACTS/theme-regression/)의 report.json 과 상태별 스크린샷.
// fixture: support/server.cjs, support/browser.cjs(DESKTOP·allModelsReady), support/still-transitions.cjs.
// Playwright 프로젝트: design(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project design theme
//   (= npm run design 에 포함, BANGUL_TEST_PYTHON 지정).
'use strict';

const fs = require('node:fs'); // 결과 폴더·report.json
const path = require('node:path');
const {test} = require('playwright/test');
// 영상 자동 재생 인자를 넣어야 해서 support/browser.cjs launchChrome 대신 직접 띄운다.
const {chromium} = require('playwright');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, allModelsReady} = require('./support/browser.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/light-dark'), 'theme-regression');
// 상호작용 검사 뒤 Windows Chrome 프로필이 닫힐 시간을 정해진 한도 안에서 준다.
test.setTimeout(240000);
// 항목별 결과 모음(report.json 으로 저장). assets: /assets/ 아래 4xx·5xx 응답, contrast: 대비 실패 목록, metrics: 행 밀도.
const checks = [],
  failures = [],
  errors = [],
  assets = [],
  contrast = [],
  metrics = [];
const sleep = ms => new Promise(r => setTimeout(r, ms));
// 통과면 checks, 실패면 failures 에 쌓는다. detail 은 실패 원인 확인용 값.
function check(name, value, detail) {
  (value ? checks : failures).push(detail ? {
    name,
    detail
  } : name);
}
const serve = name => startServer({script: name + '.py', polls: 200});
// 화면을 열고 완료 작업의 자막 행이 그려지고 글꼴이 로드될 때까지 기다린다.
async function ready(page, url) {
  await page.goto(url);
  await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.job.state === 'completed' && document.querySelector('#subtitle-rows .segment'));
  await page.evaluate(() => document.fonts.ready);
}
/**
 * 보이는 글자 요소마다 글자색과 실제 바탕색(불투명한 첫 조상 바탕, 없으면 흰색)의 WCAG 명암 대비를 계산해
 * 기준 미달 목록을 돌려준다(브라우저 안에서 실행). 기준: 큰 글자(24px 이상 또는 18.66px 이상 굵게) 3:1, 그 밖 4.5:1.
 * 비활성 요소·화면 읽기 전용 글자·사전 밑줄 층·반투명 글자는 뺀다.
 */
function audit() {
  const rgb = s => (s.match(/[\d.]+/g) || []).map(Number),
    lum = c => c.slice(0, 3).map(n => {
      n /= 255;
      return n <= .04045 ? n / 12.92 : Math.pow((n + .055) / 1.055, 2.4);
    }).reduce((a, n, i) => a + n * [.2126, .7152, .0722][i], 0);
  const bad = [];
  for (const e of document.querySelectorAll('body *')) {
    const text = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim();
    if (!text || text === '*' || e.closest(':disabled,[aria-disabled=true],.sr-only,script,style,.review-backdrop')) continue;
    const c = getComputedStyle(e),
      r = e.getBoundingClientRect();
    if (!e.getClientRects().length || c.visibility !== 'visible' || r.width < 2 || r.height < 2 || c.opacity === '0') continue;
    let p = e,
      bg;
    while (p) {
      const color = rgb(getComputedStyle(p).backgroundColor);
      if (color.length === 3 || color[3] > .99) {
        bg = color;
        break;
      }
      p = p.parentElement;
    }
    if (!bg) bg = [255, 255, 255];
    const fg = rgb(c.color);
    if (fg[3] !== undefined && fg[3] < 1) continue;
    const a = lum(fg),
      b = lum(bg),
      ratio = (Math.max(a, b) + .05) / (Math.min(a, b) + .05),
      large = parseFloat(c.fontSize) >= 24 || parseFloat(c.fontSize) >= 18.66 && parseInt(c.fontWeight) >= 700;
    if (ratio < (large ? 3 : 4.5)) bad.push({
      text: text.slice(0, 60),
      selector: e.id || e.className,
      ratio: +ratio.toFixed(2),
      fg: c.color,
      bg
    });
  }
  return bad;
}
test('themes preserve workspace state and restore explicit preferences', async () => {
  const servers = [];
  let browser;
  fs.mkdirSync(out, {
    recursive: true
  });
  try {
    for (const name of ['run_review_browser', 'run_analysis_browser', 'run_waveform_browser']) servers.push(await serve(name));
    // 설치된 Chrome 으로, 사용자 동작 없이도 video.play() 가 되게 띄운다.
    browser = await chromium.launch({
      channel: 'chrome',
      headless: true,
      args: ['--autoplay-policy=no-user-gesture-required']
    });
    // 페이지 예외·콘솔 오류(CSP 위반 포함, 자원 로드 실패 문구는 assets 로 따로 셈)·자원 4xx 를 모은다.
    const watch = p => {
      p.on('pageerror', e => errors.push(String(e)));
      p.on('console', m => {
        if (m.type() === 'error' && !m.text().startsWith('Failed to load resource:')) errors.push(m.text());
      });
      p.on('response', r => {
        if (r.url().includes('/assets/') && r.status() >= 400) assets.push({
          url: r.url(),
          status: r.status()
        });
      });
    };
    /**
     * 조건을 준 새 context 와 page 를 만든다.
     * prefs.os: 운영체제 색 설정('light' | 'dark'), prefs.value: 미리 저장해 둘 테마 값,
     * prefs.fail: 'all'(localStorage 접근 자체가 예외) | 'read'(getItem 예외) | 'write'(setItem 예외, 저장 공간 부족).
     * theme.js 응답 뒤에 window.__themeFirst 기록 코드를 붙여, 스크립트 직후·DOMContentLoaded·첫 프레임의 data-theme 를 남긴다.
     */
    async function context(prefs = {}) {
      const c = await browser.newContext({
        viewport: DESKTOP,
        reducedMotion: 'reduce',
        colorScheme: prefs.os || 'light'
      });
      await stillTransitions(c);
      await c.addInitScript(p => {
        if (p.value !== undefined) localStorage.setItem('bangul-ui-theme', p.value);
        if (p.fail === 'all') Object.defineProperty(window, 'localStorage', {
          get() {
            throw new DOMException('Denied', 'SecurityError');
          }
        });
        if (p.fail === 'read') Storage.prototype.getItem = function () {
          throw new DOMException('Denied', 'SecurityError');
        };
        if (p.fail === 'write') Storage.prototype.setItem = function () {
          throw new DOMException('Full', 'QuotaExceededError');
        };
      }, prefs);
      await c.route('**/assets/theme.js*', async route => {
        const r = await route.fetch();
        await route.fulfill({
          response: r,
          body: (await r.text()) + `;window.__themeFirst={afterScript:document.documentElement.dataset.theme};document.addEventListener('DOMContentLoaded',()=>{window.__themeFirst.dom=document.documentElement.dataset.theme;requestAnimationFrame(()=>window.__themeFirst.frame=document.documentElement.dataset.theme);},{once:true});`
        });
      });
      await allModelsReady(c);
      const page = await c.newPage();
      page.setDefaultTimeout(15000);
      watch(page);
      return {
        c,
        page
      };
    }
    // 첫 화면 테마 결정: [이름, 조건, 기대 테마]. 저장 값이 없거나 잘못됐거나 저장소가 막혀도 라이트이고,
    // 운영체제가 다크여도 첫 방문은 라이트다. 저장된 'dark' 만 다크로 연다. 어느 경우든 토글이 동작해야 한다.
    for (const [name, prefs, expected] of [['first', {
      os: 'dark'
    }, 'light'], ['light', {
      value: 'light',
      os: 'dark'
    }, 'light'], ['dark', {
      value: 'dark'
    }, 'dark'], ['invalid', {
      value: 'DARK'
    }, 'light'], ['read denied', {
      fail: 'read'
    }, 'light'], ['write denied', {
      fail: 'write'
    }, 'light'], ['all storage denied', {
      fail: 'all'
    }, 'light']]) {
      const {
        c,
        page
      } = await context(prefs);
      await ready(page, servers[0].url);
      check(name + ': initial theme and button agree', await page.evaluate(e => document.documentElement.dataset.theme === e && document.querySelector('#theme-toggle').getAttribute('aria-checked') === String(e === 'dark'), expected));
      check(name + ': theme applied before body and first animation frame', await page.evaluate(e => Object.values(window.__themeFirst).length === 3 && Object.values(window.__themeFirst).every(v => v === e), expected));
      await page.locator('#theme-toggle').click();
      check(name + ': page remains usable after toggle', await page.evaluate(e => document.documentElement.dataset.theme !== e && state.result?.segments?.length > 0, expected));
      await c.close();
    }
    const {
      c,
      page
    } = await context();
    // 이후 테마 전환이 결과·변경 요청을 만들지 않는지 보려고 모든 요청을 기록한다.
    const requests = [];
    page.on('request', r => requests.push({
      method: r.method(),
      url: r.url()
    }));
    await ready(page, servers[0].url);
    await page.locator('#theme-toggle').focus();
    await page.keyboard.press('Enter');
    check('Enter toggles with stable name and focus', await page.evaluate(() => document.documentElement.dataset.theme === 'dark' && document.activeElement.id === 'theme-toggle' && document.querySelector('#theme-toggle').getAttribute('aria-label') === '다크 모드'));
    await page.reload();
    await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.job.state === 'completed');
    check('refresh restores dark', (await page.locator('html').getAttribute('data-theme')) === 'dark');
    const revisit = await c.newPage();
    watch(revisit);
    await ready(revisit, servers[0].url);
    check('new page in same browser origin restores dark', (await revisit.locator('html').getAttribute('data-theme')) === 'dark');
    await revisit.close();
    await page.locator('#theme-toggle').focus();
    await page.keyboard.press('Space');
    check('Space returns to light and keeps focus', await page.evaluate(() => document.documentElement.dataset.theme === 'light' && document.activeElement.id === 'theme-toggle'));
    await page.emulateMedia({
      colorScheme: 'dark'
    });
    check('OS change does not override explicit light', (await page.locator('html').getAttribute('data-theme')) === 'light');
    // 연속 21번(홀수) 클릭 뒤에는 다크 한 상태로 정리되고, 저장 값·스위치·아이콘이 일치하며 전환 중 표시가 남지 않아야 한다.
    for (let i = 0; i < 21; i++) await page.locator('#theme-toggle').click({
      delay: 0
    });
    await sleep(200);
    check('21 rapid clicks leave one coherent dark state and one icon', await page.evaluate(() => document.documentElement.dataset.theme === 'dark' && localStorage.getItem('bangul-ui-theme') === 'dark' && document.querySelector('#theme-toggle').getAttribute('aria-checked') === 'true' && getComputedStyle(document.querySelector('.theme-sun')).display === 'none' && getComputedStyle(document.querySelector('.theme-moon')).display !== 'none' && !document.documentElement.classList.contains('theme-changing')));
    // SSE 를 닫아 서버 갱신이 화면을 다시 그리지 않게 한 뒤, 편집 초안·선택 범위·한글 조합 중 상태를 떠 둔다.
    await page.evaluate(() => state.source?.close());
    await sleep(500);
    await page.locator('#edit').click();
    await page.locator('.segment textarea').first().fill('테마를 전환해도 보존할 한국어 편집 초안입니다.');
    await page.evaluate(() => {
      const e = document.querySelector('.segment textarea');
      e.focus();
      e.setSelectionRange(3, 12);
      e.dispatchEvent(new CompositionEvent('compositionstart', {
        bubbles: true,
        data: '한'
      }));
      window.__editNode = e;
      window.__editBefore = {
        value: e.value,
        start: e.selectionStart,
        end: e.selectionEnd,
        composing: e.dataset.composing,
        draft: JSON.stringify(Array.from(state.draft.entries())),
        dirty: dirty()
      };
    });
    // 기존 사전 검토는 650 ms 지연(debounce)되므로 앞선 입력 처리가 끝나길 먼저 기다린다.
    await sleep(1100);
    const beforeRequests = requests.length;
    await page.locator('#theme-toggle').click();
    await sleep(210);
    check('editing node, draft, cursor selection and synthetic composition survive', await page.evaluate(() => {
      const e = document.querySelector('.segment textarea'),
        b = window.__editBefore;
      return e === window.__editNode && e.value === b.value && e.selectionStart === b.start && e.selectionEnd === b.end && e.dataset.composing === b.composing && JSON.stringify(Array.from(state.draft.entries())) === b.draft && dirty() === b.dirty && b.dirty === true && state.editing;
    }));
    // 전환 뒤 요청 중 변경 메서드이거나 결과 경로(자막·검토·원본·파형·목차·요약)인 것을 센다. 0 이어야 한다.
    const themeRequests = requests.slice(beforeRequests).filter(r => /POST|PUT|DELETE|PATCH/.test(r.method) || /\/(?:subtitles|review|source|waveform|analysis|summary)(?:\?|$)/.test(r.url));
    check('toggle sends no result requests or mutation requests', themeRequests.length === 0, themeRequests.length ? themeRequests : undefined);
    await page.evaluate(() => document.querySelector('.segment textarea').dispatchEvent(new CompositionEvent('compositionend', {
      bubbles: true,
      data: '한'
    })));
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    await ready(page, servers[0].url);
    // 열린 메뉴(단일 다운로드·일괄 다운로드·업로드 선택)는 테마 스위치를 눌러도 닫히지 않아야 한다.
    await page.locator('#download-toggle').click();
    await page.locator('#theme-toggle').click();
    check('single download menu remains open through theme click', await page.locator('#download-menu').isVisible());
    await page.keyboard.press('Escape');
    await page.locator('#batch-download-start').click();
    await page.locator('#theme-toggle').click();
    check('batch download menu remains open through theme click', await page.locator('#batch-download-menu').isVisible());
    await page.keyboard.press('Escape');
    await page.locator('#new-batch').click();
    await page.locator('#drop-zone').click();
    await page.locator('#theme-toggle').click();
    check('upload choices remain open through theme click', await page.locator('#upload-choice-menu').isVisible());
    await page.keyboard.press('Escape');
    await ready(page, servers[0].url);
    await page.waitForFunction(() => document.querySelector('#review-video').readyState >= 2);
    // 재생 중인 영상: 전환 뒤에도 같은 video 노드·같은 소스이고, 시간이 계속 흐르며, 다시 로드(emptied·loadedmetadata)가 없어야 한다.
    await page.evaluate(async () => {
      const v = document.querySelector('#review-video');
      v.muted = true;
      v.currentTime = .3;
      await v.play();
      window.__video = v;
      window.__videoBefore = {
        src: v.currentSrc,
        time: v.currentTime
      };
      window.__videoEvents = [];
      for (const name of ['emptied', 'loadedmetadata']) v.addEventListener(name, () => window.__videoEvents.push(name));
    });
    await page.locator('#theme-toggle').click();
    await sleep(250);
    check('playing video keeps same source/node, advances time and never reloads', await page.evaluate(() => {
      const v = document.querySelector('#review-video'),
        b = window.__videoBefore;
      return v === window.__video && v.currentSrc === b.src && v.currentTime > b.time && !v.paused && window.__videoEvents.length === 0;
    }));
    await page.evaluate(() => document.querySelector('#review-video').pause());
    await ready(page, servers[1].url);
    for (const theme of ['light', 'dark']) {
      if ((await page.locator('html').getAttribute('data-theme')) !== theme) await page.locator('#theme-toggle').click();
      // 759/761·1200/1201 은 반응형 경계(760px·1200px 전후)를 사이에 둔 폭이다. 폭마다 가로 넘침·스위치 가림·글자 대비를 본다.
      for (const [width, height] of [[1440, 900], [1366, 768], [1024, 600], [390, 844], [759, 600], [761, 600], [1200, 768], [1201, 768], [1024, 480]]) {
        await page.setViewportSize({
          width,
          height
        });
        await sleep(200);
        check(theme + ' ' + width + 'x' + height + ': no horizontal overflow or hidden theme button', await page.evaluate(() => {
          const b = document.querySelector('#theme-toggle').getBoundingClientRect();
          return document.documentElement.scrollWidth <= innerWidth + 1 && b.x >= 0 && b.right <= innerWidth && b.width >= 36;
        }));
        const density = await page.evaluate(() => {
          const e = document.querySelector('#subtitle-body'),
            r = e.getBoundingClientRect();
          return {
            width: innerWidth,
            height: innerHeight,
            bodyHeight: r.height,
            rows: [...e.querySelectorAll('.segment')].filter(s => {
              const b = s.getBoundingClientRect();
              return b.top >= r.top && b.bottom <= r.bottom;
            }).length
          };
        });
        metrics.push({
          theme,
          ...density
        });
        const b = await page.evaluate(audit);
        contrast.push({
          theme,
          width,
          height,
          state: 'read',
          failures: b
        });
        check(theme + ' ' + width + 'x' + height + ': read contrast', b.length === 0, b.length ? b : undefined);
      }
      // 자막과 요약을 길게 늘린 뒤, 목차/요약 곁 패널을 네 번 여닫아도 읽던 자막 행의 화면 위치가 2px 안으로 그대로인지.
      const restore = await page.evaluate(() => {
        const body = document.querySelector('#subtitle-body'),
          summary = document.querySelector('#whole-summary-content'),
          rows = document.querySelector('#subtitle-rows'),
          original = summary.textContent;
        const spacer = document.createElement('div');
        spacer.textContent = '읽기 위치 검증용 합성 문장입니다.\n'.repeat(60);
        rows.prepend(spacer);
        summary.textContent = '긴 전체 요약 합성 문장입니다.\n\n'.repeat(80);
        const cue = rows.querySelector('.segment');
        body.scrollTop += cue.getBoundingClientRect().top - body.getBoundingClientRect().top;
        const offset = cue.getBoundingClientRect().top - body.getBoundingClientRect().top,
          deltas = [];
        // 곁 패널: 목차/요약을 열고 닫아도 자막 읽기 위치는 그대로다.
        for (let step = 0; step < 4; step++) {
          document.querySelector('#overview-toggle').click();
          deltas.push(cue.getBoundingClientRect().top - body.getBoundingClientRect().top - offset);
        }
        spacer.remove();
        summary.textContent = original;
        return deltas;
      });
      check(theme + ': side panels keep the reading position', restore.every(n => Math.abs(n) < 2), restore);
      await page.locator('#overview-toggle').click();
      await page.locator('#overview .overview-close').click();
      check(theme + ': overview close returns focus to its trigger', await page.evaluate(() => document.activeElement.id === 'overview-toggle'));
      await page.setViewportSize({
        width: 1440,
        height: 900
      });
      await page.locator('#overview-toggle').click();
      await page.waitForFunction(() => !document.querySelector('#overview').hidden);
      await page.locator('#subtitle-body').evaluate(e => e.scrollTop = 50);
      const panel = await page.evaluate(() => ({
        scroll: document.querySelector('#subtitle-body').scrollTop,
        html: document.querySelector('#analysis-panel').innerHTML
      }));
      await page.locator('#theme-toggle').click();
      await sleep(200);
      check(theme + ': open side panel and transcript scroll survive theme click', await page.evaluate(b => document.querySelector('#subtitle-body').scrollTop === b.scroll && document.querySelector('#analysis-panel').innerHTML === b.html && !document.querySelector('#overview').hidden, panel));
      await page.locator('#theme-toggle').click();
      // 화면 상태를 차례로 바꾸며(앞 상태를 닫고 다음을 연다) 상태마다 글자 대비를 재고 스크린샷을 남긴다.
      for (const stateName of ['overview', 'edit', 'menu', 'compare', 'tooltip', 'toast', 'error-toast']) {
        if (stateName === 'edit') {
          await page.locator('#edit').click();   // 목차/요약 패널은 열린 채로 둔다
        }
        if (stateName === 'menu') {
          await page.locator('#cancel').click();
          await page.locator('#download-toggle').click();
        }
        if (stateName === 'compare') {
          await page.keyboard.press('Escape');
          await page.evaluate(() => {
            state.result.segments[0].original_text = '작업 전 장비를 점검합니다.';
            state.result.segments[0].saved_text = '작업 전 안전 장비를 확인합니다.';
          });
          await page.locator('#compare').click();
          check(theme + ': diff includes actual deletion and insertion marks', (await page.locator('#diff-body del').count()) > 0 && (await page.locator('#diff-body ins').count()) > 0);
        }
        if (stateName === 'tooltip') {
          await page.locator('#close-compare').click();
          await page.locator('#model-hint').focus();
        }
        if (stateName === 'toast') {
          await page.keyboard.press('Escape');
          await page.evaluate(() => toast('설정이 적용되었습니다.'));
        }
        if (stateName === 'error-toast') await page.evaluate(() => toast('요청을 확인하고 다시 시도해주세요.', true));
        await sleep(200);
        const b = await page.evaluate(audit);
        contrast.push({
          theme,
          state: stateName,
          failures: b
        });
        check(theme + ' ' + stateName + ': contrast', b.length === 0, b.length ? b : undefined);
        await page.screenshot({
          path: path.join(out, theme + '-' + stateName + '.png')
        });
      }
      await page.evaluate(() => document.querySelector('#toast').hidden = true);
      await ready(page, servers[1].url);
    }
    // 실제 디코딩한 음성, 확정된 진행률, 두 캔버스가 같은 객체로 유지되는지 본다.
    await page.goto(servers[2].url);
    await page.waitForFunction(() => typeof state !== 'undefined' && state.batch?.jobs.length === 4 && !state.busy);
    // 파형 서버의 영상 4개 중 wave-a(처리 중 50%)·wave-b(대기)만 남겨 처리 중 화면을 만든다.
    await page.evaluate(() => {
      state.source?.close();
      state.batch.jobs = state.batch.jobs.filter(j => ['wave-a', 'wave-b'].includes(j.id)).map((j, i) => ({
        ...j,
        position: i,
        state: i ? 'queued' : 'processing',
        progress: i ? 0 : .5,
        started: Date.now() / 1000 - 12
      }));
      state.batch.state = 'running';
      state.batch.completed = 0;
      state.selected = 'wave-a';
      renderQueue();
      renderProgress();
      updateControls();
      // 파형은 검토 영역의 선택 영상에 붙는다(2026-11-01). 선택을 바꾼 뒤 플레이어를 다시 맞춘다.
      ReviewPlayer.sync();
    });
    await page.locator('#review-waveform').scrollIntoViewIfNeeded();
    await page.waitForFunction(() => document.querySelector('#review-waveform').dataset.ready === 'true');
    await page.evaluate(() => {
      window.__waveNode = document.querySelector('#review-waveform');
      window.__waveHTML = window.__waveNode.innerHTML;
      window.__waveProgress = state.batch.jobs[0].progress;
    });
    // 짝수(4번) 전환 뒤 같은 파형 노드·같은 내용·같은 진행률이고 파형을 다시 요청하지 않아야 한다.
    const requestStart = requests.length;
    for (let i = 0; i < 4; i++) await page.locator('#theme-toggle').click();
    check('actual waveform/processing progress remain unchanged without re-extraction', (await page.evaluate(() => window.__waveNode === document.querySelector('#review-waveform') && window.__waveHTML === window.__waveNode.innerHTML && state.batch.jobs[0].progress === window.__waveProgress)) && !requests.slice(requestStart).some(r => r.url.includes('/waveform')));
    // 색 팔레트와 빠른 이동 관문: 실제 계산된 표면 색과 실시간 키보드 동작.
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    for (const theme of ['light', 'dark']) {
      // 이전·다음 영상 원형 버튼: 36px 원, 고정 이름·툴팁, 초점 외곽선 2px 이상, 평소·hover·누름 색이 다르고 움직이지 않음,
      // Enter·Space 로 이동하고 끝에서는 꺼짐, 아이콘·채움·초점의 대비 3:1 이상.
      await ready(page, servers[0].url);
      if ((await page.locator('html').getAttribute('data-theme')) !== theme) await page.locator('#theme-toggle').click();
      check(theme + ': panels use the specified shadow', await page.evaluate(theme => {
        const s = getComputedStyle(document.querySelector('.setup')),
          r = getComputedStyle(document.querySelector('.results'));
        // 라이트(TDS)는 카드에 그림자를 쓰지 않고 헤어라인으로 나눈다. 다크는 두 패널이 같은 그림자다.
        return theme === 'dark' ? s.boxShadow !== 'none' && s.boxShadow === r.boxShadow : s.boxShadow === 'none' && r.boxShadow === 'none';
      }, theme));
      if (theme === 'dark') check('dark structural surfaces are neutral RGB', await page.evaluate(() => ['body', '.app-header', '.setup', '.results', '.result-top', '.result-bottom', '#subtitle-body', '.progress-section'].every(selector => {
        const c = getComputedStyle(document.querySelector(selector)).backgroundColor.match(/[\d.]+/g).map(Number);
        return c[0] === c[1] && c[1] === c[2];
      })));
      const initial = await page.evaluate(() => state.selected);
      // Shift+Tab → Tab 으로 키보드 초점 이동을 거쳐야 :focus-visible 외곽선이 켜진다.
      await page.locator('#next').focus();
      await page.keyboard.press('Shift+Tab');
      await page.keyboard.press('Tab');
      check(theme + ': next has a 36px target, circle, fixed name, tooltip and visible focus', await page.locator('#next').evaluate(e => {
        const s = getComputedStyle(e),
          r = e.getBoundingClientRect();
        return r.width === 36 && r.height === 36 && s.borderRadius === '50%' && e.getAttribute('aria-label') === '다음 영상' && e.title === '다음 영상' && s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) >= 2;
      }));
      const normal = await page.locator('#next').evaluate(e => getComputedStyle(e).backgroundColor);
      await page.locator('#next').hover();
      const hover = await page.locator('#next').evaluate(e => getComputedStyle(e).backgroundColor);
      await page.mouse.down();
      const pressed = await page.locator('#next').evaluate(e => getComputedStyle(e).backgroundColor);
      await page.mouse.move(10, 10);
      await page.mouse.up();
      check(theme + ': circle distinguishes rest, hover and press without moving', normal !== hover && hover !== pressed && (await page.locator('#next').evaluate(e => getComputedStyle(e).transform === 'none')));
      await page.locator('#next').focus();
      await page.keyboard.press('Enter');
      await page.waitForFunction(id => state.selected !== id && state.result?.segments?.length, initial);
      check(theme + ': Enter navigates next and disables the final edge', await page.locator('#next').isDisabled());
      await page.locator('#previous').focus();
      await page.keyboard.press('Space');
      await page.waitForFunction(id => state.selected === id && state.result?.segments?.length, initial);
      check(theme + ': Space navigates previous and disables the first edge', await page.locator('#previous').isDisabled());
      await page.locator('#next').focus();
      const ratios = await page.evaluate(() => {
        const rgb = s => (s.match(/[\d.]+/g) || []).slice(0, 3).map(Number),
          lum = c => c.map(n => {
            n /= 255;
            return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4;
          }).reduce((a, n, i) => a + n * [.2126, .7152, .0722][i], 0),
          ratio = (a, b) => (Math.max(lum(a), lum(b)) + .05) / (Math.min(lum(a), lum(b)) + .05),
          q = getComputedStyle(document.querySelector('#next')),
          bar = getComputedStyle(document.querySelector('.result-top'));
        return {
          icon: ratio(rgb(q.color), rgb(q.backgroundColor)),
          focus: ratio(rgb(q.outlineColor), rgb(bar.backgroundColor)),
          fill: ratio(rgb(q.backgroundColor), rgb(bar.backgroundColor))
        };
      });
      check(theme + ': quick icon, fill and focus meet 3:1', Object.values(ratios).every(v => v >= 3), ratios);
    }
    check('no JavaScript or CSP console errors', errors.length === 0, errors.length ? errors : undefined);
    check('all application assets load', assets.length === 0, assets.length ? assets : undefined);
    await c.close();
  } finally {
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      checks,
      failures,
      errors,
      assets,
      contrast,
      metrics,
      browser: browser ? browser.version() : null
    }, null, 2));
    if (browser) await browser.close();
    for (const s of servers) await stopServer(s);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error(failures.length + ' theme contract failures; see ' + path.join(out, 'report.json'));
});
