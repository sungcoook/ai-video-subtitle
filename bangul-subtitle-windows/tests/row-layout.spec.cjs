// 자막 행 배치 검사.
// 머리말 문구와 전체 폭 자막 선택 표시가 들어가도 모든 행이 같은 열 위치·높이(공통 행 형상)를 유지하는지 고정한다.
// BANGUL_MEASURE_ONLY=1 이면 판정 없이 측정만 하여 before 폴더에 남긴다(변경 전 기준 측정용).
// 왜: 선택된 자막 행(.active-caption)에 배경·왼쪽 선을 넣으면서 행 폭·격자·여백이 다른 행과 달라져 글이 밀리는 일을
//   막는다. 설계 기록은 docs/ROW_LAYOUT_20261029.md.
// 검사 범위: 테마 2 × 화면 4가지(1440·1024·390·320) × 보기/편집 × 행 3개(0번 보통, 16번 긴 문구, 17번 두 줄 문구).
// 서버: run_review_browser.py. 결과(측정값 report.json, 테마·폭별 스크린샷)는 .state/row-layout/after(또는 before)에 남는다.
// fixture: support/server.cjs, support/browser.cjs, support/still-transitions.cjs(전환을 꺼 끝 값을 바로 읽음).
// Playwright 프로젝트: ui(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project ui row-layout
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정).
'use strict';

const fs = require('node:fs'); // 결과 폴더·report.json
const path = require('node:path');
const {test, expect} = require('playwright/test');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {launchChrome, stubReview} = require('./support/browser.cjs');
const {stillTransitions} = require('./support/still-transitions.cjs');
// true 면 판정(expect)을 건너뛰고 측정값만 before 폴더에 남긴다.
const measure = process.env.BANGUL_MEASURE_ONLY === '1';
test('header copy and full-width caption selection preserve shared row geometry', async () => {
  const out = path.join(root, '.state/row-layout', measure ? 'before' : 'after');
  fs.mkdirSync(out, {
    recursive: true
  });
  const server = await startServer({script: 'run_review_browser.py', polls: 200});
  let browser;
  const samples = [],
    errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({
      reducedMotion: 'reduce'
    });
    await stillTransitions(page);
    page.on('pageerror', e => errors.push(String(e)));
    await stubReview(page);
    for (const theme of ['light', 'dark']) for (const [width, height] of [[1440, 900], [1024, 768], [390, 844], [320, 844]]) {
      await page.setViewportSize({
        width,
        height
      });
      await page.goto(url);
      await page.waitForFunction(() => state.result?.segments.length === 24 && !state.busy);
      // SSE(state.source)를 닫아 측정 중 화면이 다시 그려지지 않게 하고, 테마를 바꾼 뒤 글꼴 로드를 기다린다.
      await page.evaluate(t => {
        state.source?.close();
        document.documentElement.dataset.theme = t;
        return document.fonts.ready;
      }, theme);
      for (const editing of [false, true]) {
        if (editing) await page.locator('#edit').click();
        for (const index of [0, 16, 17]) {
          // 재생 위치 대신 클래스를 직접 붙여 i 번째 행을 선택 상태로 만들고 화면 가운데로 옮긴다.
          await page.evaluate(i => {
            document.querySelectorAll('.active-caption').forEach(e => e.classList.remove('active-caption'));
            const row = document.querySelectorAll('#subtitle-rows .segment')[i];
            row.classList.add('active-caption');
            row.scrollIntoView({
              block: 'center'
            });
          }, index);
          // 선택 행과 바로 다음(선택되지 않은) 행, 자막 칸, 머리말의 위치·크기와 계산된 스타일을 함께 잰다.
          const sample = await page.evaluate(() => {
            const row = document.querySelector('.active-caption'),
              next = row.nextElementSibling,
              body = document.querySelector('#subtitle-body'),
              num = row.querySelector('.segment-number'),
              content = row.lastElementChild,
              brand = document.querySelector('.brand .subtitle'),
              header = document.querySelector('.app-header'),
              controls = document.querySelector('.connection');
            const rect = e => {
                const r = e.getBoundingClientRect();
                return {
                  left: r.left,
                  right: r.right,
                  top: r.top,
                  bottom: r.bottom,
                  width: r.width,
                  height: r.height
                };
              },
              style = e => {
                const s = getComputedStyle(e);
                return {
                  grid: s.gridTemplateColumns,
                  padding: s.padding,
                  background: s.backgroundColor,
                  shadow: s.boxShadow,
                  right: s.paddingRight
                };
              };
            return {
              row: rect(row),
              next: rect(next),
              body: rect(body),
              number: rect(num),
              content: rect(content),
              brand: rect(brand),
              header: rect(header),
              controls: rect(controls),
              rowStyle: style(row),
              nextStyle: style(next),
              contentStyle: style(content),
              nextContentStyle: style(next.lastElementChild),
              clientWidth: body.clientWidth,
              bodyOverflow: body.scrollWidth - body.clientWidth,
              pageOverflow: document.documentElement.scrollWidth - innerWidth,
              text: brand.textContent,
              credit: !!document.querySelector('.brand-credit'),
              copySize: getComputedStyle(brand).fontSize
            };
          });
          samples.push({
            theme,
            width,
            height,
            editing,
            index,
            ...sample
          });
          if (!measure) {
            // 머리말: 정해진 문구 한 줄, 별도 제작자 줄(.brand-credit) 없음, 머리말 상자 안에 있고 연결 표시와 겹치지 않음.
            // 행: 번호 왼쪽 여백 12px 이상, 행이 자막 칸 폭을 꽉 채우고(±1px), 다음 행과 폭·격자·여백·오른쪽 여백이 같다.
            //   내용은 행 오른쪽에서 11px 이상 안쪽, 자막 칸·페이지 모두 가로 넘침 없음(1px 허용).
            // 색: tokens.css 의 --color-selected(라이트 #e8f3ff, 다크 #1b2f47)와 --color-selected-edge(#3182f6 / #3f80e5)를
            //   workspace-shell.css 가 배경과 1px 안쪽 왼쪽 선으로 쓴다.
            expect(sample.text).toBe('AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작');
            expect(sample.credit).toBe(false);
            expect(sample.brand.bottom).toBeLessThanOrEqual(sample.header.bottom + .5);
            expect(sample.brand.top).toBeGreaterThanOrEqual(sample.header.top);
            expect(sample.brand.right).toBeLessThan(sample.controls.left);
            expect(sample.number.left - sample.row.left).toBeGreaterThanOrEqual(12);
            expect(Math.abs(sample.row.width - sample.clientWidth)).toBeLessThanOrEqual(1);
            expect(Math.abs(sample.row.left - sample.body.left)).toBeLessThanOrEqual(1);
            expect(sample.row.width).toBe(sample.next.width);
            expect(sample.rowStyle.grid).toBe(sample.nextStyle.grid);
            expect(sample.rowStyle.padding).toBe(sample.nextStyle.padding);
            expect(sample.contentStyle.right).toBe(sample.nextContentStyle.right);
            expect(sample.content.right).toBeLessThanOrEqual(sample.row.right - 11);
            expect(sample.bodyOverflow).toBeLessThanOrEqual(1);
            expect(sample.pageOverflow).toBeLessThanOrEqual(1);
            expect(sample.rowStyle.background).toBe(theme === 'light' ? 'rgb(232, 243, 255)' : 'rgb(27, 47, 71)');
            expect(sample.rowStyle.shadow).toBe(`${theme === 'light' ? 'rgb(49, 130, 246)' : 'rgb(63, 128, 229)'} 1px 0px 0px 0px inset`);
          }
        }
        // 보기 모드에서만 테마·폭별 전체 페이지 스크린샷을 남긴다.
        if (!editing) await page.screenshot({
          path: path.join(out, `${theme}-${width}.png`),
          fullPage: true
        });
      }
    }
    expect(errors).toEqual([]);
  } finally {
    fs.writeFileSync(path.join(out, 'report.json'), JSON.stringify({
      samples,
      errors
    }, null, 2));
    if (browser) await browser.close();
    await stopServer(server);
  }
});
