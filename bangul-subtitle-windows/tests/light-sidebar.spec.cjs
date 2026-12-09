// 라이트 테마 사이드바 검사.
// 제목·선택·마우스 올림·비활성·처리 중 상태가 라이트 테마에서 색과 대비로 서로 구분되는지 고정한다.
// 서버: run_review_browser.py(격리된 합성 작업 폴더). 첫 화면은 turbo(Large)로 시작해 완료된 작업이다.
// 이름은 라이트 사이드바지만 머리말 문구, 다크 테마의 의미 색(성공·연결·완료·삽입은 파랑, 경고·실패는 원래 색),
// 처리 단계 맥박(stage-glow)이 동작 줄이기에서도 도는지까지 함께 본다.
// 왜: 라이트 사이드바에서 제목·선택·hover·비활성이 같은 회색으로 보여 구분되지 않던 문제를 고친 기준을 고정한다.
//   대비 기준은 WCAG(글자 4.5:1, 테두리·초점·선택 표시 3:1)이다.
// 판정 방식: check() 로 항목별 통과·실패를 모아 report.json(대비·글꼴 측정값 포함)에 남기고, 실패가 있으면 마지막에 던진다.
// 산출물: .state/light-sidebar/sidebar-contracts/(또는 BANGUL_DESIGN_ARTIFACTS/sidebar-contracts/)의 report.json.
// fixture: support/server.cjs, support/browser.cjs(allModelsReady: 모델을 모두 준비됨으로), support/still-transitions.cjs
//   (CSS transition 만 끈다. 맥박은 animation 이라 그대로 돈다).
// Playwright 프로젝트: design(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project design light-sidebar
//   (= npm run design 에 포함, BANGUL_TEST_PYTHON 지정).
'use strict';

const fs = require('node:fs'); // 결과 폴더·report.json
const path = require('node:path');
const {test} = require('playwright/test');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, allModelsReady} = require('./support/browser.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/light-sidebar'), 'sidebar-contracts');
test('light sidebar separates labels, selection, hover, disabled and processing', async () => {
  const checks = [],
    failures = [],
    errors = [],
    contrast = [],
    metrics = [];
  let server, browser;
  // check(이름, 통과 여부, 상세): 통과면 checks, 실패면 failures 에 쌓는다.
  const check = (name, ok, detail) => (ok ? checks : failures).push(detail ? {
    name,
    detail
  } : name);
  fs.mkdirSync(out, {
    recursive: true
  });
  try {
    server = await startServer({script: 'run_review_browser.py', polls: 200});
    const url = server.url;
    browser = await launchChrome();
    const c = await browser.newContext({
      viewport: DESKTOP,
      reducedMotion: 'reduce'
    });
    await stillTransitions(c);
    await allModelsReady(c);
    const page = await c.newPage();
    page.on('pageerror', e => errors.push(String(e)));
    page.on('console', m => {
      if (m.type() === 'error' && !m.text().startsWith('Failed to load resource:')) errors.push(m.text());
    });
    /**
     * 사이드바 색 토큰 쌍의 명암 대비를 계산해 기록하고 기준(글자 4.5:1, 테두리·초점·선택 표시 3:1)을 판정한다.
     * 토큰 값은 .setup 의 계산된 CSS 변수에서 읽는다(#rrggbb 또는 rgb(...) 형식, 알파가 있으면 사이드바 바탕과 섞는다).
     */
    async function audit(name) {
      const ratios = await page.evaluate(() => {
        // rgb: 색 문자열 → [R, G, B]. lum: WCAG 상대 휘도(sRGB 감마 풀기 후 0.2126·0.7152·0.0722 가중합).
        // ratio: (밝은 휘도 + 0.05) / (어두운 휘도 + 0.05). alpha: 'rgb(... / a)' 의 알파(없으면 1).
        const rgb = s => s.trim().startsWith("#") ? s.trim().slice(1).match(/../g).map(n => parseInt(n, 16)) : (s.match(/[\d.]+/g) || []).slice(0, 3).map(Number),
          lum = c => c.map(n => {
            n /= 255;
            return n <= .04045 ? n / 12.92 : ((n + .055) / 1.055) ** 2.4;
          }).reduce((a, n, i) => a + n * [.2126, .7152, .0722][i], 0),
          ratio = (a, b) => (Math.max(lum(a), lum(b)) + .05) / (Math.min(lum(a), lum(b)) + .05),
          css = getComputedStyle(document.querySelector('.setup')),
          alpha = s => {
            const m = s.match(/\/\s*([\d.]+)(%?)\s*\)/);
            return m ? Number(m[1]) / (m[2] ? 100 : 1) : 1;
          },
          base = rgb(css.getPropertyValue('--color-sidebar')),
          token = n => {
            const v = css.getPropertyValue(n),
              a = alpha(v);
            return rgb(v).map((c, i) => c * a + base[i] * (1 - a));
          };
        return {
          base: ratio(token('--color-sidebar-ink'), token('--color-sidebar')),
          selected: ratio(token('--color-sidebar-ink'), token('--color-sidebar-selected')),
          hover: ratio(token('--color-sidebar-ink'), token('--color-sidebar-hover')),
          disabled: ratio(token('--color-sidebar-disabled-text'), token('--color-sidebar-disabled-bg')),
          edge: ratio(token('--color-sidebar-border'), token('--color-sidebar')),
          focus: ratio(token('--color-sidebar-focus'), token('--color-sidebar')),
          selectedMarker: ratio(token('--color-sidebar-selected-border'), token('--color-sidebar-selected'))
        };
      });
      contrast.push({
        name,
        ...ratios
      });
      check(name + ': text 4.5:1 and border/focus/marker 3:1', Object.entries(ratios).every(([k, v]) => v >= (['edge', 'focus', 'selectedMarker'].includes(k) ? 3 : 4.5)), ratios);
    }
    // 폭 3가지마다: 완료 작업(잠긴 설정) → 새 작업(고를 수 있는 설정) → 처리 중·실패 상태를 차례로 본다.
    for (const [width, height] of [[1440, 900], [1024, 768], [390, 844]]) {
      await page.setViewportSize({
        width,
        height
      });
      await page.goto(url);
      if ((await page.locator("html").getAttribute("data-theme")) !== "light") await page.locator("#theme-toggle").click();
      await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.segments?.length === 24);
      // SSE 를 닫고 완료 작업을 복사해 둔다. 뒤에서 '새 작업' 화면을 본 뒤 이 복사본으로 처리 중 상태를 만든다.
      await page.evaluate(() => {
        state.source?.close();
        window.__sidebarBatch = JSON.parse(JSON.stringify(state.batch));
        return document.fonts.ready;
      });
      // 사이드바 글자 위계(크기·굵기)가 다크 테마 기준과 같은지. 아래 기대 배열은 selectors 순서와 1:1 이다.
      const levels = await page.evaluate(() => {
        const selectors = ['.settings-section h2', '.batch-row .field-label', '.model-field legend', '.interval-field legend', '.queue-section h2', '.progress-section h2', '#batch-select', '#interval-select', '.model-grid button', '.queue-name span', '.queue-row .status', '.queue-completed', '#elapsed'];
        return selectors.map(selector => {
          const s = getComputedStyle(document.querySelector(selector));
          return {
            selector,
            size: s.fontSize,
            weight: s.fontWeight
          };
        });
      });
      metrics.push({
        width,
        height,
        levels
      });
      check(width + ': shared sidebar typography follows dark baseline', levels.every((s, i) => s.size === ['17px', '13px', '13px', '13px', '17px', '17px', '13px', '12px', '12px', '12px', '11px', '11px', '11px'][i] && s.weight === ['700', '500', '500', '500', '700', '700', '400', '400', '600', '600', '600', '400', '400'][i]), levels);
      check(width + ': all models lock after start, OpenAI Whisper remains checked', await page.locator('[data-model]').evaluateAll(es => es.every(e => e.disabled) && es.find(e => e.dataset.model === 'turbo').getAttribute('aria-checked') === 'true'));
      check(width + ': locked model and interval keep 1px borders without shadows; video rows have no white enclosure (only the selected row carries its blue ring)', await page.evaluate(() => {
        const es = ['[data-model=turbo]', '#interval-select'].map(q => getComputedStyle(document.querySelector(q)));
        return es.every(s => s.boxShadow === 'none' && s.borderTopWidth === '1px' && s.borderLeftWidth === '1px') && [...document.querySelectorAll('.queue-row')].every(e => {
          const s = getComputedStyle(e);
          return s.borderLeftWidth === '0px' && s.borderTopWidth === '0px' && (s.boxShadow === 'none' || e.classList.contains('selected')) && getComputedStyle(e.querySelector('.status'), '::before').content === 'none';
        });
      }));
      check(width + ': locked-task sidebar buttons are flat', await page.locator('.setup button').evaluateAll(es => es.filter(e => e.getClientRects().length).every(e => getComputedStyle(e).boxShadow === 'none')));
      check(width + ': unselected disabled model has a separate surface', await page.evaluate(() => getComputedStyle(document.querySelector('[data-model=cohere]')).backgroundColor !== getComputedStyle(document.querySelector('[data-model=turbo]')).backgroundColor));
      check(width + ': processing surface matches the sidebar base', await page.evaluate(() => getComputedStyle(document.querySelector('.progress-section')).backgroundColor === getComputedStyle(document.querySelector('.setup')).backgroundColor));
      await audit(width + ' completed');
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => state.batch === null);
      check(width + ': all prepared model entries are selectable in a new task', await page.locator('[data-model]').evaluateAll(es => es.every(e => !e.disabled)));
      {
        // 켜져 있는 보조 버튼(선택·주 동작·대기열 이름·선택 상자 제외)은 모두 회색 칩(#f2f4f6 바탕, #d1d6db 테두리, 그림자 없음)이어야 한다.
        // 기준에 맞지 않는 버튼만 [이름, 바탕, 테두리, 그림자]로 모은다.
        const off = await page.locator('.setup button:not(:disabled):not([aria-checked=true]):not(.primary):not(.queue-name):not(.select-trigger)').evaluateAll(es => es.filter(e => e.getClientRects().length && !e.matches(':hover')).map(e => {
          const s = getComputedStyle(e);
          return [e.id || e.className || e.textContent.trim(), s.backgroundColor, s.borderColor, s.boxShadow];
        }).filter(([, b, c, sh]) => !(b === 'rgb(242, 244, 246)' && c === 'rgb(209, 214, 219)' && sh === 'none')));
        check(width + ': enabled secondary buttons are gray chips with a visible edge', off.length === 0, off);
      }
      // 선택 모델 칩: --color-selected(#e8f3ff) 바탕, --color-primary(#1065cc) 테두리, --color-ink(#191f28) 글자.
      check(width + ': selected model is a light-blue chip with a blue edge and body-ink text', await page.locator('.model-grid [aria-checked=true]').evaluate(e => {
        const s = getComputedStyle(e);
        return s.backgroundColor === 'rgb(232, 243, 255)' && s.borderTopColor === 'rgb(16, 101, 204)' && s.color === 'rgb(25, 31, 40)';
      }));
      // hover·누름 색이 달라야 한다. 바탕색 전환(transition)은 still-transitions 로 꺼져 있어 180ms 대기는 여유분이다.
      const action = page.locator('#new-batch');
      await action.hover();
      await page.waitForTimeout(180);
      const hoverFill = await action.evaluate(e => getComputedStyle(e).backgroundColor);
      await page.mouse.down();
      await page.waitForTimeout(180);
      const pressedFill = await action.evaluate(e => getComputedStyle(e).backgroundColor);
      await page.mouse.move(0, 0);
      await page.mouse.up();
      check(width + ': pressed button differs from hover', pressedFill !== hoverFill);
      // 새 작업은 기본 모델 Cohere Transcribe 가 선택돼 있다. 선택되지 않은 OpenAI Whisper 에 hover 한다.
      await page.locator('[data-model=turbo]').hover();
      const hover = await page.locator('[data-model=turbo]').evaluate(e => getComputedStyle(e).backgroundColor);
      check(width + ': hover is distinct from selection', hover !== (await page.locator('[data-model=cohere]').evaluate(e => getComputedStyle(e).backgroundColor)));
      // 모델 칩은 라디오처럼 방향키로 고른다: Cohere Transcribe 에서 → 는 OpenAI Whisper. 초점 외곽선이 따로 보여야 한다.
      await page.locator('[data-model=cohere]').focus();
      await page.keyboard.press('ArrowRight');
      check(width + ': keyboard selects OpenAI Whisper and retains an independent focus ring', await page.locator('[data-model=turbo]').evaluate(e => e.getAttribute('aria-checked') === 'true' && e.matches(':focus-visible') && getComputedStyle(e).outlineStyle !== 'none'));
      // 분할 방식 선택 상자: 키보드 ↓ + Enter 로 첫 다음 항목('adaptive')이 골라져야 한다.
      await page.locator('#interval-select').click();
      await page.keyboard.press('ArrowDown');
      await page.keyboard.press('Enter');
      check(width + ': native dropdown keeps keyboard selection', (await page.locator('#interval-select').inputValue()) === 'adaptive');
      await audit(width + ' draft');
      // 처리 중 상태를 만든다: 첫 영상은 자막 완료 후 목차 제목 단계(chapter_titles)에서 처리 중.
      await page.evaluate(() => {
        state.batch = JSON.parse(JSON.stringify(window.__sidebarBatch));
        const j = state.batch.jobs[0];
        j.state = 'completed';
        j.workflow_state = 'processing';
        j.workflow_phase = 'chapter_titles';
        state.batch.state = 'running';
        state.result = null;
        ProgressStatus.connection(true);
        renderQueue();
        renderProgress();
        renderResult();
        updateControls();
      });
      check(width + ': stages keep uniform size, plain backgrounds and three labels', await page.evaluate(() => {
        const es = [...document.querySelectorAll('.workflow-stages li')],
          first = getComputedStyle(es[0]);
        return es.every(e => {
          const s = getComputedStyle(e);
          return s.backgroundColor === 'rgba(0, 0, 0, 0)' && s.fontSize === first.fontSize && s.fontWeight === first.fontWeight && ['대기', '진행 중', '완료'].includes(e.querySelector('small').textContent);
        }) && document.querySelector('#processing-stage').hidden && [...document.querySelectorAll('.queue-row .status')].every(e => ['대기', '진행 중', '완료'].includes(e.textContent));
      }));
      // 실패: 처리 단계 칸(#processing-stage)이 오류 표시와 --color-sidebar-error-surface(#ffe9ed) 바탕을 가져야 한다.
      await page.evaluate(() => {
        state.batch.state = 'partial';
        const j = state.batch.jobs[0];
        j.state = 'failed';
        j.workflow_state = 'failed';
        renderQueue();
        renderProgress();
      });
      check(width + ': failure keeps its semantic error surface', await page.evaluate(() => document.querySelector('#processing-stage').dataset.error === 'true' && getComputedStyle(document.querySelector('#processing-stage')).backgroundColor === 'rgb(255, 233, 237)'));
      for (const theme of ['light', 'dark']) {
        if ((await page.locator('html').getAttribute('data-theme')) !== theme) await page.locator('#theme-toggle').click();
        check(width + ' ' + theme + ': inline production credit fits and avoids header controls', await page.evaluate(() => {
          const h = document.querySelector('.app-header').getBoundingClientRect(),
            brand = document.querySelector('.brand-copy').getBoundingClientRect(),
            controls = document.querySelector('.connection').getBoundingClientRect(),
            copy = document.querySelector('.brand .subtitle'),
            r = copy.getBoundingClientRect();
          return copy.textContent === 'AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작' && !document.querySelector('.brand-credit') && h.height === 64 && r.top >= h.top && r.bottom <= h.bottom && r.right < controls.left && brand.bottom <= h.bottom;
        }));
        // 의미 색 토큰 값을 읽는다. 파형 진행색은 두 테마 모두 Toss 파랑(라이트 #3182f6, 다크 #3485fa).
        const palette = await page.evaluate(() => {
          const root = getComputedStyle(document.documentElement),
            side = getComputedStyle(document.querySelector('.setup'));
          return {
            success: root.getPropertyValue('--color-success').trim(),
            connection: root.getPropertyValue('--color-connection').trim(),
            done: root.getPropertyValue('--color-workflow-done').trim(),
            insert: root.getPropertyValue('--color-diff-insert-text').trim(),
            insertBg: root.getPropertyValue('--color-diff-insert-bg').trim(),
            sidebar: side.getPropertyValue('--color-sidebar-success').trim(),
            wave: root.getPropertyValue('--color-progress').trim(),
            warning: root.getPropertyValue('--color-warning').trim(),
            danger: root.getPropertyValue('--color-danger').trim()
          };
        });
        check(width + ' ' + theme + ': waveform progress is Toss blue in both themes', palette.wave.toLowerCase() === (theme === 'light' ? '#3182f6' : '#3485fa'), palette);
        if (theme === 'dark') {
          check(width + ': dark success, connection, completion and insert use blue roles', ['success', 'connection', 'done', 'insert', 'sidebar'].every(k => palette[k] === '#78afff') && palette.insertBg === '#1b2f47');
          check(width + ': dark warning and failure keep their meaning', palette.warning === '#efd091' && palette.danger === '#ffb4b0');
          await page.evaluate(() => {
            ProgressStatus.connection(true);
            state.batch.state = 'running';
            const j = state.batch.jobs[0];
            j.state = 'completed';
            j.workflow_state = 'processing';
            j.workflow_phase = 'chapter_titles';
            renderQueue();
            renderProgress();
          });
          check(width + ': rendered dark connection and completed stage status are blue', await page.evaluate(() => {
            const color = 'rgb(120, 175, 255)',
              done = document.querySelector('.workflow-stages [data-state=done] small'),
              active = document.querySelector('.workflow-stages [data-state=active]');
            return getComputedStyle(document.querySelector('.dot.connected')).backgroundColor === color && !!done && getComputedStyle(done).color === color && !!active && getComputedStyle(active, '::before').backgroundColor === color;
          }));
          // 대조 창을 열지 않고 삽입 표시(.diff-cell ins)를 임시로 붙여 실제 그려지는 색을 읽은 뒤 지운다.
          await page.evaluate(() => {
            const node = document.createElement('div');
            node.className = 'diff-cell';
            node.id = 'qa-insert';
            const ins = document.createElement('ins');
            ins.textContent = '합성 삽입 비교';
            node.append(ins);
            document.querySelector('.results').append(node);
          });
          check(width + ': rendered dark diff insertion is blue', await page.locator('#qa-insert ins').evaluate(e => getComputedStyle(e).color === 'rgb(120, 175, 255)' && getComputedStyle(e).backgroundColor === 'rgb(27, 47, 71)'));
          await page.locator('#qa-insert').evaluate(e => e.remove());
        } else check(width + ': light success and connection use the primary blue; diff insertion stays green', palette.success === '#1065cc' && palette.connection === '#1065cc' && palette.insert === '#11663e');
        // 실패 상태를 지우고 다시 처리 중으로 되돌린 뒤, 동작 줄이기를 끈 상태에서 맥박을 먼저 본다.
        await page.evaluate(() => {
          state.batch.state = 'running';
          const j = state.batch.jobs[0];
          j.state = 'completed';
          j.workflow_state = 'processing';
          j.workflow_phase = 'chapter_titles';
          delete j.error;
          delete j.workflow_error;
          ProgressStatus.connection(true);
          renderQueue();
          renderProgress();
        });
        await page.emulateMedia({
          reducedMotion: 'no-preference'
        });
        check(width + ' ' + theme + ': only active stage has a smooth status pulse in theme color', await page.evaluate(theme => {
          // 맥박은 TDS 단계 노드(li::before)가 맡는다.
          const active = document.querySelector('.workflow-stages [data-pulsing=true]'),
            p = getComputedStyle(active, '::before');
          return !!active && document.querySelectorAll('.workflow-stages [data-pulsing=true]').length === 1 && getComputedStyle(active.querySelector('small'), '::before').content === 'none' && p.backgroundColor === (theme === 'light' ? 'rgb(49, 130, 246)' : 'rgb(120, 175, 255)') && p.animationName === 'stage-glow' && p.animationDuration === '1.5s' && p.animationTimingFunction === 'ease-in-out';
        }, theme));
        // 이름만 붙고 키프레임이 없으면(앞 규칙의 CSS 문법 오류 등) 실제로는 깜빡이지 않는다. 실제 실행과 밝기 변화를 확인한다.
        check(width + ' ' + theme + ': active stage glow actually runs and changes opacity and halo', await page.evaluate(async () => {
          const active = document.querySelector('.workflow-stages [data-pulsing=true]');
          const running = document.getAnimations().some(a => a.animationName === 'stage-glow' && a.playState === 'running' && a.effect?.target === active);
          const seen = new Set(), glow = new Set();
          // 120ms 간격으로 8번(약 1초, 1.5초 주기의 2/3) 떠서 서로 다른 불투명도·그림자가 3가지 이상 나오는지 본다.
          for (let i = 0; i < 8; i++) {
            const style = getComputedStyle(active, '::before');
            seen.add((+style.opacity).toFixed(1));
            glow.add(style.boxShadow);
            await new Promise(r => setTimeout(r, 120));
          }
          // 밝기와 둘레 빛(box-shadow)이 함께 변해야 '빛나며 깜빡임'이다.
          return running && seen.size >= 3 && glow.size >= 3;
        }));
        await page.emulateMedia({
          reducedMotion: 'reduce'
        });
        // 동작 줄이기(2026-11-02): 다른 PC에서 Windows '애니메이션 효과'가 꺼져 단계가 멈춰 보였다. 설정과 상관없이 같은 빛을 낸다(사용자 결정).
        check(width + ' ' + theme + ': reduced motion keeps the same breathing glow on the active stage', await page.evaluate(async () => {
          const active = document.querySelector('.workflow-stages [data-pulsing=true]');
          const running = document.getAnimations().some(a => a.animationName === 'stage-glow' && a.playState === 'running' && a.effect?.target === active);
          const seen = new Set(), glow = new Set();
          for (let i = 0; i < 8; i++) {
            const style = getComputedStyle(active, '::before');
            seen.add((+style.opacity).toFixed(1));
            glow.add(style.boxShadow);
            await new Promise(r => setTimeout(r, 150));
          }
          return running && seen.size >= 3 && glow.size >= 3;
        }));
        // 일시중지된 작업과 서버 연결이 끊긴 작업은 진행 중처럼 보이면 안 되므로 맥박이 없어야 한다.
        await page.evaluate(() => {
          state.batch.state = 'stopped';
          renderQueue();
          renderProgress();
        });
        check(width + ' ' + theme + ': paused work has no active status or pulse', await page.evaluate(() => !document.querySelector('.workflow-stages [data-pulsing=true]') && [...document.querySelectorAll('.queue-row .status')].every(e => e.textContent !== '진행 중')));
        await page.evaluate(() => {
          state.batch.state = 'running';
          ProgressStatus.connection(false);
          renderProgress();
        });
        check(width + ' ' + theme + ': disconnected work does not pulse', await page.evaluate(() => !document.querySelector('.workflow-stages [data-pulsing=true]')));
      }
      check(width + ': no horizontal page overflow', await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1));
    }
    check('no JavaScript or CSP console errors', errors.length === 0, errors);
  } finally {
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      checks,
      failures,
      errors,
      contrast,
      metrics
    }, null, 2));
    if (browser) await browser.close();
    await stopServer(server);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error('Light sidebar contracts failed');
});
