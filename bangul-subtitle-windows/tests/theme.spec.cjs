// 테마 전체 동작 검사(격리된 합성 작업 폴더, 모델 추론 없음).
// 테마 선택 저장·새로고침 복원, 빠른 연속 클릭, 운영체제 설정과의 우선순위를 고정한다.
// 테마를 바꿔도 편집 중 초안·커서·한글 조합, 열린 메뉴, 재생 중 영상, 파형·진행 표시가 그대로인지,
// 결과·변경 요청을 새로 보내지 않는지 확인한다. 다크 표면 색이 중립 회색인지와 글자 대비도 잰다.
// 서버: run_review_browser.py, run_analysis_browser.py, run_waveform_browser.py.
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
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/light-dark'), 'theme-regression');
// 상호작용 검사 뒤 Windows Chrome 프로필이 닫힐 시간을 정해진 한도 안에서 준다.
test.setTimeout(240000);
const checks = [],
  failures = [],
  errors = [],
  assets = [],
  contrast = [],
  metrics = [];
const sleep = ms => new Promise(r => setTimeout(r, ms));
function check(name, value, detail) {
  (value ? checks : failures).push(detail ? {
    name,
    detail
  } : name);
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
async function ready(page, url) {
  await page.goto(url);
  await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.job.state === 'completed' && document.querySelector('#subtitle-rows .segment'));
  await page.evaluate(() => document.fonts.ready);
}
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
    browser = await chromium.launch({
      channel: 'chrome',
      headless: true,
      args: ['--autoplay-policy=no-user-gesture-required']
    });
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
    async function context(prefs = {}) {
      const c = await browser.newContext({
        viewport: {
          width: 1440,
          height: 900
        },
        reducedMotion: 'reduce',
        colorScheme: prefs.os || 'light'
      });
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
      await c.route('**/api/config', async route => {
        const r = await route.fetch(),
          d = await r.json();
        for (const m of d.models) m.available = true;
        await route.fulfill({
          response: r,
          json: d
        });
      });
      const page = await c.newPage();
      page.setDefaultTimeout(15000);
      watch(page);
      return {
        c,
        page
      };
    }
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
    for (let i = 0; i < 21; i++) await page.locator('#theme-toggle').click({
      delay: 0
    });
    await sleep(200);
    check('21 rapid clicks leave one coherent dark state and one icon', await page.evaluate(() => document.documentElement.dataset.theme === 'dark' && localStorage.getItem('bangul-ui-theme') === 'dark' && document.querySelector('#theme-toggle').getAttribute('aria-checked') === 'true' && getComputedStyle(document.querySelector('.theme-sun')).display === 'none' && getComputedStyle(document.querySelector('.theme-moon')).display !== 'none' && !document.documentElement.classList.contains('theme-changing')));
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
    const themeRequests = requests.slice(beforeRequests).filter(r => /POST|PUT|DELETE|PATCH/.test(r.method) || /\/(?:subtitles|review|source|waveform|analysis|summary)(?:\?|$)/.test(r.url));
    check('toggle sends no result requests or mutation requests', themeRequests.length === 0, themeRequests.length ? themeRequests : undefined);
    await page.evaluate(() => document.querySelector('.segment textarea').dispatchEvent(new CompositionEvent('compositionend', {
      bubbles: true,
      data: '한'
    })));
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    // 취소는 확인 창을 쓴다. 실제 사용자 데이터에 영향 없이 비동기 대체 확인도 수락한다.
    if (await page.locator('#cancel').isVisible()) await page.locator('#cancel').click();
    await ready(page, servers[0].url);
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
        for (const order of [['whole-summary', 'chapter-navigation'], ['chapter-navigation', 'whole-summary']]) {
          document.querySelector('#summary-toggle').click();
          document.querySelector('#chapters-toggle').click();
          for (const id of order) document.querySelector('#' + id + ' .overview-close').click();
          deltas.push(cue.getBoundingClientRect().top - body.getBoundingClientRect().top - offset);
        }
        spacer.remove();
        summary.textContent = original;
        return deltas;
      });
      check(theme + ': both overview close orders restore reading position', restore.every(n => Math.abs(n) < 2), restore);
      await page.locator('#summary-toggle').click();
      await page.locator('#whole-summary .overview-close').click();
      check(theme + ': overview close returns focus to its trigger', await page.evaluate(() => document.activeElement.id === 'summary-toggle'));
      await page.setViewportSize({
        width: 1440,
        height: 900
      });
      await page.locator('#summary-toggle').click();
      await page.locator('#chapters-toggle').click();
      await page.waitForFunction(() => !document.querySelector('#whole-summary').hidden && !document.querySelector('#chapter-navigation').hidden);
      await page.locator('#subtitle-body').evaluate(e => e.scrollTop = 50);
      const panel = await page.evaluate(() => ({
        scroll: document.querySelector('#subtitle-body').scrollTop,
        html: document.querySelector('#analysis-panel').innerHTML
      }));
      await page.locator('#theme-toggle').click();
      await sleep(200);
      check(theme + ': independent open panels and scroll survive theme click', await page.evaluate(b => document.querySelector('#subtitle-body').scrollTop === b.scroll && document.querySelector('#analysis-panel').innerHTML === b.html && !document.querySelector('#whole-summary').hidden && !document.querySelector('#chapter-navigation').hidden, panel));
      await page.locator('#theme-toggle').click();
      for (const stateName of ['overview', 'edit', 'menu', 'compare', 'tooltip', 'toast', 'error-toast']) {
        if (stateName === 'edit') {
          await page.locator('#summary-toggle').click();
          await page.locator('#chapters-toggle').click();
          await page.locator('#edit').click();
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
    const requestStart = requests.length;
    for (let i = 0; i < 4; i++) await page.locator('#theme-toggle').click();
    check('actual waveform/processing progress remain unchanged without re-extraction', (await page.evaluate(() => window.__waveNode === document.querySelector('#review-waveform') && window.__waveHTML === window.__waveNode.innerHTML && state.batch.jobs[0].progress === window.__waveProgress)) && !requests.slice(requestStart).some(r => r.url.includes('/waveform')));
    // 색 팔레트와 빠른 이동 관문: 실제 계산된 표면 색과 실시간 키보드 동작.
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    for (const theme of ['light', 'dark']) {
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
    for (const s of servers) stopServer(s);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error(failures.length + ' theme contract failures; see ' + path.join(out, 'report.json'));
});
