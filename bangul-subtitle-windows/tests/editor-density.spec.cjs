// 자막 편집 칸 크기·다크 패널·상단 표시 검사.
// 편집 칸이 내용 길이에 맞게 늘고 줄며, 그 과정에서 글자·커서 선택·초안·한글 조합 입력이 보존되는지 고정한다.
// 다크 테마 패널 공통 배경과 작은 화면의 상단 로고 표시도 함께 잰다. 측정값은 out 폴더의 보고서에 남긴다.
// 서버: run_review_browser.py(합성 작업 폴더, 모델 추론 없음).
// 왜: 편집 칸 높이를 내용에 맞추는 코드(frontend/subtitle-input-size.js)가 창 크기·테마가 바뀔 때 칸을 다시 만들거나 값을
//   다시 넣으면 커서·한글 조합 중인 글자·초안이 사라진다. 사전 밑줄 층(.review-backdrop)도 칸 크기를 따라가야 한다.
// 판정 방식: check() 로 항목별 통과·실패를 모아 report.json 에 남기고, 실패가 있으면 마지막에 던진다.
// 산출물: .state/ui-refinements/editor-contracts/(또는 BANGUL_DESIGN_ARTIFACTS/editor-contracts/)의 report.json.
// 검사 범위: 테마 2 × 폭 3(1440·1024·390).
// fixture: support/server.cjs, support/browser.cjs(Chrome·용어 검토 가짜 응답), support/still-transitions.cjs.
// Playwright 프로젝트: design(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project design editor-density
//   (= npm run design 에 포함, BANGUL_TEST_PYTHON 지정).
'use strict';

const fs = require('node:fs'); // 결과 폴더·report.json
const path = require('node:path');
const {test} = require('playwright/test');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, stubReview} = require('./support/browser.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/ui-refinements'), 'editor-contracts');
test('content-sized editors preserve text and selection, with shared dark panels', async () => {
  const checks = [],
    failures = [],
    errors = [],
    assets = [],
    measurements = [];
  // check(이름, 통과 여부, 상세): 통과면 checks, 실패면 failures 에 쌓는다.
  const check = (name, value, detail) => (value ? checks : failures).push(detail ? {
    name,
    detail
  } : name);
  let server, browser;
  fs.mkdirSync(out, {
    recursive: true
  });
  try {
    server = await startServer({script: 'run_review_browser.py', polls: 200});
    const url = server.url;
    browser = await launchChrome();
    const context = await browser.newContext({
      viewport: DESKTOP,
      reducedMotion: 'reduce'
    });
    await stillTransitions(context);
    await stubReview(context);
    const page = await context.newPage();
    page.setDefaultTimeout(15000);
    page.on('pageerror', e => errors.push(String(e)));
    // 콘솔 오류(CSP 위반 포함)도 실패로 센다. 자원 로드 실패 문구는 아래 assets 검사가 따로 세므로 뺀다.
    page.on('console', m => {
      if (m.type() === 'error' && !m.text().startsWith('Failed to load resource:')) errors.push(m.text());
    });
    page.on('response', r => {
      if (r.url().includes('/assets/') && r.status() >= 400) assets.push(r.url());
    });
    // 모든 편집 칸이 안쪽 스크롤 없이 내용을 다 담을 때까지(높이 맞춤이 끝날 때까지) 기다린다(반올림 1px 허용).
    async function fits() {
      await page.waitForFunction(() => [...document.querySelectorAll('.segment textarea')].every(e => e.scrollHeight <= e.clientHeight + 1));
    }
    for (const theme of ['light', 'dark']) for (const [width, height] of [[1440, 900], [1024, 768], [390, 844]]) {
      const key = theme + ' ' + width;
      await page.setViewportSize({
        width,
        height
      });
      await page.goto(url);
      await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.segments?.length === 24);
      // SSE 를 닫아 화면이 다시 그려지지 않게 하고, 모든 자막을 짧은 한 줄 문구로 바꿔 다시 그린다
      // (합성 자막의 긴 문구·두 줄 문구가 행 밀도 측정을 흔들지 않게).
      await page.evaluate(() => {
        state.source?.close();
        for (const [i, s] of state.result.segments.entries()) s.saved_text = s.original_text = `제 ${i + 1}구간에서 장비를 확인합니다.`;
        state.draft = new Map(state.result.segments.map(s => [s.id, s.saved_text]));
        renderResult();
        return document.fonts.ready;
      });
      if ((await page.locator('html').getAttribute('data-theme')) !== theme) await page.locator('#theme-toggle').click();
      // 왼쪽 설정 칸(.setup)과 오른쪽 결과 칸(.results)의 표면 스타일. 다크에서는 같아야 하고, 라이트는 흰 카드여야 한다.
      const panels = await page.evaluate(() => {
        const a = document.querySelector('.setup'),
          b = document.querySelector('.results'),
          sa = getComputedStyle(a),
          sb = getComputedStyle(b);
        return {
          background: [sa.backgroundColor, sb.backgroundColor],
          border: [sa.borderColor, sb.borderColor],
          radius: [sa.borderRadius, sb.borderRadius],
          shadow: [sa.boxShadow, sb.boxShadow],
          gap: getComputedStyle(document.querySelector('.workspace')).gap
        };
      });
      measurements.push({
        theme,
        width,
        height,
        panels
      });
      if (theme === 'dark') check(key + ': panel surface, border, radius and shadow match', Object.values(panels).filter(Array.isArray).every(v => v[0] === v[1]), panels);else check(key + ': white sidebar card remains', panels.background[0] === 'rgb(255, 255, 255)');
      // 머리말 높이 64px(header.css)와 그 안에 들어가는 한 줄 문구.
      check(key + ': header labels fit within the 64px frame', await page.evaluate(() => {
        const h = document.querySelector('.app-header').getBoundingClientRect(),
          d = document.querySelector('.brand .subtitle'),
          r = d.getBoundingClientRect();
        return h.height === 64 && d.textContent === 'AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작' && !document.querySelector('.brand-credit') && r.top >= h.top && r.bottom <= h.bottom && r.left >= h.left && r.right <= h.right;
      }));
      // 영상은 기본으로 펼쳐져 있다(2026-11-01). 편집 행 밀도 기준은 영상을 접은 배치로 잰다.
      if ((await page.locator('#player-toggle').getAttribute('aria-expanded')) === 'true') await page.locator('#player-toggle').click();
      await page.locator('#edit').click();
      await fits();
      const first = page.locator('.segment textarea').first();
      // 자막 칸 안에 완전히 들어오는 편집 행 수와 칸 높이. 폭별 최소 행 수(1440: 4, 1024·390: 3)를 기준으로 본다.
      const density = await page.evaluate(() => {
        const body = document.querySelector('#subtitle-body').getBoundingClientRect();
        return {
          bodyHeight: body.height,
          rows: [...document.querySelectorAll('#subtitle-rows .segment')].filter(e => {
            const r = e.getBoundingClientRect();
            return r.top >= body.top && r.bottom <= body.bottom;
          }).length,
          inputHeight: document.querySelector('.segment textarea').getBoundingClientRect().height
        };
      });
      measurements.push({
        theme,
        width,
        height,
        density
      });
      check(key + ': desktop gains a full editing row; wrapped mobile rows remain visible', density.rows >= {
        1440: 4,
        1024: 3,
        390: 3
      }[width], density);
      await first.fill('장비 확인');
      await fits();
      // 한 줄 칸 높이 44px 은 workspace-shell.css 의 .segment textarea min-height 다.
      check(key + ': short single line is 44px', await first.evaluate(e => e.getBoundingClientRect().height === 44));
      const multi = '첫 번째 줄입니다.\n두 번째 줄입니다.\n세 번째 줄입니다.';
      await first.fill(multi);
      await fits();
      check(key + ': explicit newlines grow the same editor', await first.evaluate((e, value) => e.value === value && e.getBoundingClientRect().height > 44, multi));
      const long = '긴 한글 문장이 줄바꿈되어도 모든 내용을 읽고 편집할 수 있어야 합니다. '.repeat(12);
      await first.fill(long);
      await fits();
      const longHeight = await first.evaluate(e => e.clientHeight);
      check(key + ': long Korean text fits without an internal scrollbar', await first.evaluate((e, value) => e.value === value && e.scrollHeight <= e.clientHeight + 1, long));
      await first.fill('다시 한 줄');
      await fits();
      check(key + ': deleting text shrinks the editor', await first.evaluate((e, height) => e.getBoundingClientRect().height === 44 && e.clientHeight < height, longHeight));
      // 키 입력이 아닌 경로(insertText, 붙여넣기 input 이벤트)로 들어온 글도 초안(state.draft)에 반영돼야 한다.
      await first.focus();
      await page.keyboard.insertText(' 붙여넣을 여러 글자');
      await fits();
      check(key + ': bulk browser text input updates the existing draft', await first.evaluate(e => state.draft.get(e.closest('.segment').dataset.segment) === e.value));
      await first.evaluate(e => {
        e.setRangeText('\n붙여넣기 첫 줄\n붙여넣기 둘째 줄', e.value.length, e.value.length, 'end');
        e.dispatchEvent(new InputEvent('input', {
          bubbles: true,
          inputType: 'insertFromPaste'
        }));
      });
      await fits();
      check(key + ': synthetic multiline paste grows and updates the draft', await first.evaluate(e => e.value.includes('\n붙여넣기 둘째 줄') && e.getBoundingClientRect().height > 44 && state.draft.get(e.closest('.segment').dataset.segment) === e.value));
      // 한글 조합 중(compositionstart 뒤, 끝나기 전) 상태를 만들고, 칸 노드·값·선택 범위·초안을 창에 떠 둔다.
      // 이어서 창 폭과 테마를 바꾼 뒤 같은 노드가 같은 값·선택·조합 표시(data-composing)를 유지하는지 비교한다.
      await page.evaluate(() => {
        const e = document.querySelector('.segment textarea');
        e.setSelectionRange(2, 5);
        e.dispatchEvent(new CompositionEvent('compositionstart', {
          bubbles: true,
          data: '한'
        }));
        window.__sizedInput = e;
        window.__sizedState = {
          value: e.value,
          start: e.selectionStart,
          end: e.selectionEnd,
          draft: JSON.stringify([...state.draft])
        };
      });
      await page.setViewportSize({
        width: width === 390 ? 1024 : 390,
        height
      });
      await fits();
      await page.locator('#theme-toggle').click();
      await fits();
      check(key + ': resize/theme preserve node, text, cursor, composition and draft', await page.evaluate(() => {
        const e = document.querySelector('.segment textarea'),
          b = window.__sizedState;
        return e === window.__sizedInput && e.value === b.value && e.selectionStart === b.start && e.selectionEnd === b.end && e.dataset.composing === 'true' && JSON.stringify([...state.draft]) === b.draft;
      }));
      await page.evaluate(() => document.querySelector('.segment textarea').dispatchEvent(new CompositionEvent('compositionend', {
        bubbles: true,
        data: '한'
      })));
      await page.setViewportSize({
        width,
        height
      });
      await fits();
      // 사전 밑줄 층은 textarea 테두리(1px) 안쪽에 겹쳐 그려지므로 높이가 같고 왼쪽·위가 1px 안쪽이어야 한다.
      await page.waitForFunction(() => {
        const e = document.querySelector('.segment textarea'),
          l = e.closest('.review-input').querySelector('.review-backdrop');
        return Math.abs(e.clientHeight - l.getBoundingClientRect().height) <= 1;
      });
      const overlay = await first.evaluate(e => {
        const l = e.closest('.review-input').querySelector('.review-backdrop'),
          a = e.getBoundingClientRect(),
          b = l.getBoundingClientRect();
        return {
          input: e.clientHeight,
          layer: b.height,
          left: b.left - a.left,
          top: b.top - a.top
        };
      });
      check(key + ': dictionary overlay tracks the resized textarea', Math.abs(overlay.input - overlay.layer) <= 1 && Math.abs(overlay.left - 1) <= 1 && Math.abs(overlay.top - 1) <= 1, overlay);
      check(key + ': no horizontal page overflow', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    }
    check('no JavaScript or CSP errors', errors.length === 0, errors);
    check('all local assets load', assets.length === 0, assets);
  } finally {
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      checks,
      failures,
      errors,
      assets,
      measurements
    }, null, 2));
    if (browser) await browser.close();
    await stopServer(server);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error('Editor contracts failed; see ' + path.join(out, 'report.json'));
});
