// 라이트 테마 사이드바 검사.
// 제목·선택·마우스 올림·비활성·처리 중 상태가 라이트 테마에서 색과 대비로 서로 구분되는지 고정한다.
// 서버: run_review_browser.py(격리된 합성 작업 폴더).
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
const {stillTransitions} = require('./support/still-transitions.cjs');
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..');
const out = path.join(process.env.BANGUL_DESIGN_ARTIFACTS || path.join(root, '.state/light-sidebar'), 'sidebar-contracts');
test('light sidebar separates labels, selection, hover, disabled and processing', async () => {
  const checks = [],
    failures = [],
    errors = [],
    contrast = [],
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
      reducedMotion: 'reduce'
    });
    await stillTransitions(c);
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
    page.on('pageerror', e => errors.push(String(e)));
    page.on('console', m => {
      if (m.type() === 'error' && !m.text().startsWith('Failed to load resource:')) errors.push(m.text());
    });
    async function audit(name) {
      const ratios = await page.evaluate(() => {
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
    for (const [width, height] of [[1440, 900], [1024, 768], [390, 844]]) {
      await page.setViewportSize({
        width,
        height
      });
      await page.goto(url);
      if ((await page.locator("html").getAttribute("data-theme")) !== "light") await page.locator("#theme-toggle").click();
      await page.waitForFunction(() => typeof state !== 'undefined' && state.result?.segments?.length === 24);
      await page.evaluate(() => {
        state.source?.close();
        window.__sidebarBatch = JSON.parse(JSON.stringify(state.batch));
        return document.fonts.ready;
      });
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
      check(width + ': all models lock after start, Large remains checked', await page.locator('[data-model]').evaluateAll(es => es.every(e => e.disabled) && es.find(e => e.dataset.model === 'turbo').getAttribute('aria-checked') === 'true'));
      check(width + ': locked model and interval keep 1px borders without shadows; video rows have no white enclosure (only the selected row carries its blue ring)', await page.evaluate(() => {
        const es = ['[data-model=turbo]', '#interval-select'].map(q => getComputedStyle(document.querySelector(q)));
        return es.every(s => s.boxShadow === 'none' && s.borderTopWidth === '1px' && s.borderLeftWidth === '1px') && [...document.querySelectorAll('.queue-row')].every(e => {
          const s = getComputedStyle(e);
          return s.borderLeftWidth === '0px' && s.borderTopWidth === '0px' && (s.boxShadow === 'none' || e.classList.contains('selected')) && getComputedStyle(e.querySelector('.status'), '::before').content === 'none';
        });
      }));
      check(width + ': locked-task sidebar buttons are flat', await page.locator('.setup button').evaluateAll(es => es.filter(e => e.getClientRects().length).every(e => getComputedStyle(e).boxShadow === 'none')));
      check(width + ': unselected disabled model has a separate surface', await page.evaluate(() => getComputedStyle(document.querySelector('[data-model=small]')).backgroundColor !== getComputedStyle(document.querySelector('[data-model=turbo]')).backgroundColor));
      check(width + ': processing surface matches the sidebar base', await page.evaluate(() => getComputedStyle(document.querySelector('.progress-section')).backgroundColor === getComputedStyle(document.querySelector('.setup')).backgroundColor));
      await audit(width + ' completed');
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => state.batch === null);
      check(width + ': all prepared model entries are selectable in a new task', await page.locator('[data-model]').evaluateAll(es => es.every(e => !e.disabled)));
      {
        const off = await page.locator('.setup button:not(:disabled):not([aria-checked=true]):not(.primary):not(.queue-name):not(.select-trigger)').evaluateAll(es => es.filter(e => e.getClientRects().length && !e.matches(':hover')).map(e => {
          const s = getComputedStyle(e);
          return [e.id || e.className || e.textContent.trim(), s.backgroundColor, s.borderColor, s.boxShadow];
        }).filter(([, b, c, sh]) => !(b === 'rgb(242, 244, 246)' && c === 'rgb(209, 214, 219)' && sh === 'none')));
        check(width + ': enabled secondary buttons are gray chips with a visible edge', off.length === 0, off);
      }
      check(width + ': selected model is a light-blue chip with a blue edge and body-ink text', await page.locator('.model-grid [aria-checked=true]').evaluate(e => {
        const s = getComputedStyle(e);
        return s.backgroundColor === 'rgb(232, 243, 255)' && s.borderTopColor === 'rgb(16, 101, 204)' && s.color === 'rgb(25, 31, 40)';
      }));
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
      await page.locator('[data-model=medium]').hover();
      const hover = await page.locator('[data-model=medium]').evaluate(e => getComputedStyle(e).backgroundColor);
      check(width + ': hover is distinct from selection', hover !== (await page.locator('[data-model=turbo]').evaluate(e => getComputedStyle(e).backgroundColor)));
      await page.locator('[data-model=turbo]').focus();
      await page.keyboard.press('ArrowLeft');
      check(width + ': keyboard selects Medium and retains an independent focus ring', await page.locator('[data-model=medium]').evaluate(e => e.getAttribute('aria-checked') === 'true' && e.matches(':focus-visible') && getComputedStyle(e).outlineStyle !== 'none'));
      await page.locator('#interval-select').click();
      await page.keyboard.press('ArrowDown');
      await page.keyboard.press('Enter');
      check(width + ': native dropdown keeps keyboard selection', (await page.locator('#interval-select').inputValue()) === 'adaptive');
      await audit(width + ' draft');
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
    stopServer(server);
  }
  console.log(JSON.stringify({
    checks: checks.length,
    failures
  }));
  if (failures.length) throw Error('Light sidebar contracts failed');
});
