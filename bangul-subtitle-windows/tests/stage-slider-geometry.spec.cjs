// 생성 범위 슬라이더 손잡이가 트랙 안 정확한 자리에 그려지는지 화면 픽셀로 검사한다(2026-11-11, 사용자 지시).
// 손잡이 중심이 트랙의 세로 가운데이고, 가로로는 고른 단계 자리(트랙 양 끝에서 트랙 높이 절반 안쪽 구간의 0·⅓·⅔·100%)인지 본다.
// (단계는 4개: 자막 생성·목차 구성·내용 요약·문제 생성. frontend/index.html #output-stage, generation-controls.js setOutputStage.)
// 레이아웃 좌표(getBoundingClientRect)만 보면 픽셀 맞춤·안티에일리어싱으로 생기는 어긋남을 놓치므로,
// 손잡이(SVG circle)·트랙(SVG rect)을 구분되는 색으로 칠한 뒤 스크린숏의 색 비율(가장자리 반투명 픽셀 포함) 무게중심으로 실제 그려진 중심을 잰다.
// 환경: 창 크기(좁은 화면~QHD), OS 배율·브라우저 확대(장치 배율 0.75~2, 확대 시 CSS 폭은 창 폭 / 배율), 라이트·다크,
//       단계 1~4, 평소·끄는 중(1.2배 확대) 상태. 서버: run_review_browser.py(영상을 새로 등록한 시작 전 작업에서 잰다).
// 끝의 동작 줄이기 test 는 전환이 실제로 도는지 보므로 support/still-transitions.cjs 를 붙이지 않는다.
// Playwright 프로젝트: design(playwright.config.cjs). 환경 15개 + 동작 줄이기 1개 = 16건.
//   실행: tests 폴더에서 npx playwright test --project design stage-slider-geometry (BANGUL_TEST_PYTHON 지정).
// 이 파일은 서버·브라우저를 test 마다 띄우지 않고 beforeAll 에서 한 번 띄워 16건이 함께 쓴다.
//   브라우저는 support/browser.cjs launchChrome(설치된 Chrome) 대신 Playwright 내장 Chromium(chromium.launch)이다.
// 실패 시 측정 밖 색이 섞인 스크린숏을 BANGUL_GEOMETRY_SHOTS(없으면 Playwright 결과 폴더)에 남긴다.
'use strict';

const path = require('node:path'); // 합성 영상·스크린숏 경로
const fs = require('node:fs'); // 실패 스크린숏 저장
const {test, expect, chromium} = require('@playwright/test');
const {startServer, stopServer} = require('./support/server.cjs');

// [이름, CSS 창 폭, CSS 창 높이, 장치 배율]. 브라우저 확대 z%는 창 폭/z, 배율 z와 같다.
// 배율이 정수가 아닌 경우(1.25·1.5·1.75·1.1·0.9·0.75·4/3)가 픽셀 맞춤 어긋남이 잘 생기는 조건이라 많이 넣었다.
const ENVIRONMENTS = [
  ['phone 390 @3', 390, 844, 3],
  ['tablet 768 @2', 768, 1024, 2],
  ['laptop 1280 @1', 1280, 800, 1],
  ['laptop 1366 @1', 1366, 768, 1],
  ['fhd 1440 @1', 1440, 900, 1],
  ['fhd 1920 @1', 1920, 1080, 1],
  ['qhd 2560 @1', 2560, 1440, 1],
  ['windows 125% 1536 @1.25', 1536, 864, 1.25],
  ['windows 150% 1280 @1.5', 1280, 720, 1.5],
  ['windows 175% 1097 @1.75', 1097, 617, 1.75],
  ['zoom 110% of 1440', 1309, 818, 1.1],
  ['zoom 90% of 1440', 1600, 1000, 0.9],
  ['zoom 75% of 1440', 1920, 1200, 0.75],
  ['zoom 200% of 1440', 720, 450, 2],
  ['zoom 133% of 1920', 1440, 812, 4 / 3]
];
// 실제 그려진 중심과 기대 중심의 허용 차이(장치 픽셀). 안티에일리어싱 추정 오차보다 크고, 눈에 띄는 1px 어긋남보다 작다.
const TOLERANCE_DEVICE_PX = 0.35;

let server;
let browser;
test.beforeAll(async () => {
  server = await startServer({script: 'run_review_browser.py'});
  browser = await chromium.launch();
});
test.afterAll(async () => {
  await browser?.close();
  await stopServer(server);
});

/**
 * 스크린숏(PNG)에서 손잡이(자홍)·트랙(초록) 색 비율로 실제 그려진 위치를 잰다. 결과는 스크린숏의 장치 픽셀 좌표.
 * 분석은 같은 context 의 빈 페이지에서 canvas 로 PNG 를 풀어 한다(Node 쪽에 PNG 해석 라이브러리를 더하지 않으려고).
 * 출력: foreign(측정 색 밖 픽셀 수), thumbX·thumbY(손잡이 무게중심), thumbArea(손잡이 덮인 넓이),
 *   trackTop·trackHeight(트랙 세로 범위), trackLeft·trackWidth(트랙 가로 범위).
 */
async function measure(page, png) {
  const analysis = await page.context().newPage();
  try {
    return await analysis.evaluate(async source => {
      const image = new Image();
      image.src = source;
      await image.decode();
      const canvas = document.createElement('canvas');
      canvas.width = image.width;
      canvas.height = image.height;
      const draw = canvas.getContext('2d');
      draw.drawImage(image, 0, 0);
      const {data, width, height} = draw.getImageData(0, 0, image.width, image.height);
      // 픽셀 하나의 [R, G, B] 보기(알파 제외).
      const at = (x, y) => data.subarray((y * width + x) * 4, (y * width + x) * 4 + 3);
      // 손잡이: 자홍(255,0,255)의 덮인 비율 = R/255(배경은 R=0인 초록·검정뿐).
      let sum = 0, sx = 0, sy = 0;
      for (let y = 0; y < height; y++) {
        for (let x = 0; x < width; x++) {
          const m = at(x, y)[0] / 255;
          sum += m;
          sx += m * (x + .5);
          sy += m * (y + .5);
        }
      }
      // 트랙: 손잡이를 포함한 덮인 비율 = (R+G)/255(자홍+초록 섞임은 합이 255, 검정 배경과 섞이면 그 비율).
      const cover = (x, y) => Math.min(1, (at(x, y)[0] + at(x, y)[1]) / 255);
      // 세로 범위: 손잡이가 없는 트랙 가운데 열(가로 중앙이 아닌, 손잡이에서 먼 열)에서 덮인 비율의 합과 무게중심.
      const thumbX = sx / sum;
      const column = Math.floor(thumbX < width / 2 ? width * .75 : width * .25);
      let colSum = 0, colY = 0;
      for (let y = 0; y < height; y++) {
        const c = cover(column, y);
        colSum += c;
        colY += c * (y + .5);
      }
      // 가로 범위: 트랙 세로 가운데 행에서 덮인 비율의 합(= 그려진 폭)과 왼쪽 끝.
      const row = Math.floor(colY / colSum);
      let rowSum = 0, left = null;
      for (let x = 0; x < width; x++) {
        const c = cover(x, row);
        // 처음 덮인 픽셀이 일부만 덮였으면(c < 1) 그 픽셀 오른쪽 끝에서 c 만큼이 트랙이라고 보고 왼쪽 끝을 소수로 잡는다.
        if (left === null && c > 0) left = x + (1 - c);
        rowSum += c;
      }
      // 자홍(B=R)·초록·검정(B=0)의 섞임이면 B는 R과 같다. 다르면 측정 밖의 색이다.
      let foreign = 0;
      for (let i = 0; i < data.length; i += 4) {
        if (Math.abs(data[i + 2] - data[i]) > 8) foreign++;
      }
      return {foreign, thumbX, thumbY: sy / sum, thumbArea: sum, trackTop: colY / colSum - colSum / 2, trackHeight: colSum, trackLeft: left, trackWidth: rowSum};
    }, 'data:image/png;base64,' + png.toString('base64'));
  } finally {
    await analysis.close();
  }
}

for (const [name, width, height, scale] of ENVIRONMENTS) {
  test(`stage slider thumb is centred in the track: ${name}`, async () => {
    const context = await browser.newContext({viewport: {width, height}, deviceScaleFactor: scale});
    try {
      const page = await context.newPage();
      await page.goto(server.url);
      await page.waitForFunction(() => typeof state === 'object' && state.config && !state.busy);
      // 시작 전 작업(영상 등록 직후)이라야 슬라이더가 풀려 있고 끄는 중 모양이 유지된다(끝난 작업은 앱이 다시 잠근다).
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => !state.batch && !state.busy);
      await page.locator('#files-input').setInputFiles(path.join(server.dir, 'review.mp4'));
      await page.waitForFunction(() => state.batch?.state === 'draft' && !state.busy);
      const report = [];
      for (const theme of ['light', 'dark']) {
        await page.evaluate(value => { document.documentElement.dataset.theme = value; }, theme);
        // 테마 전환 색 전환(유한한 애니메이션)이 끝난 뒤 찍는다. 끝나기 전에 찍으면 다른 색이 섞인다.
        await page.waitForFunction(() => document.getAnimations().every(animation => animation.playState !== 'running' || !Number.isFinite(animation.effect.getTiming().iterations)));
        // 평소·끄는 중 × 단계 1~4 를 모두 잰다.
        for (const dragging of [false, true]) {
          for (const level of [1, 2, 3, 4]) {
            // 색만 바꾸고(자리·크기에는 손대지 않음) 전환을 끈다. CSP는 CSSOM으로 바꾼 style을 막지 않는다.
            const layout = await page.evaluate(([value, drag]) => {
              const slider = document.querySelector('#output-stage');
              const track = slider.querySelector('.stage-slider-track');
              const thumb = slider.querySelector('.stage-slider-thumb');
              setOutputStage(value);
              if (slider.getAttribute('aria-disabled') !== 'false') throw new Error('slider must be unlocked for a draft batch');
              if (drag) slider.dataset.dragging = 'true';
              else delete slider.dataset.dragging;
              slider.scrollIntoView({block: 'center'});
              slider.querySelectorAll('*').forEach(element => { element.style.transition = 'none'; });
              // 트랙 둘레 20px까지 검은 바탕을 SVG 맨 아래에 깐다(SVG는 overflow: visible).
              const art = slider.querySelector('.stage-slider-art');
              let backdrop = art.querySelector('.qa-backdrop');
              if (!backdrop) {
                backdrop = document.createElementNS('http://www.w3.org/2000/svg', 'rect');
                backdrop.setAttribute('class', 'qa-backdrop');
                art.prepend(backdrop);
              }
              const box = track.getBoundingClientRect();
              for (const [key, value] of [['x', -20], ['y', -20], ['width', box.width + 40], ['height', box.height + 40]]) backdrop.setAttribute(key, value);
              backdrop.style.fill = 'rgb(0, 0, 0)';
              slider.querySelector('.stage-slider-rail').style.fill = 'rgb(0, 255, 0)';
              thumb.style.fill = 'rgb(255, 0, 255)';
              thumb.style.stroke = 'none';
              thumb.style.filter = 'none';
              slider.querySelector('.stage-slider-fill').style.visibility = 'hidden';
              slider.querySelectorAll('.stage-slider-dot').forEach(dot => { dot.style.visibility = 'hidden'; });
              const t = track.getBoundingClientRect();
              const k = thumb.getBoundingClientRect();
              return {track: {x: t.x, y: t.y, width: t.width, height: t.height}, thumb: {cx: k.x + k.width / 2, cy: k.y + k.height / 2, size: k.width}};
            }, [level, dragging]);
            // 바뀐 상태(끄는 중 1.2배 등)가 실제로 그려진 다음 프레임까지 기다린다. 기다리지 않으면 이전 프레임을 찍을 때가 있었다.
            expect(await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(getComputedStyle(document.querySelector('.stage-slider-thumb')).transform)))))).toBe(dragging ? 'matrix(1.2, 0, 0, 1.2, 0, 0)' : 'none');
            // 레이아웃 좌표: 세로 가운데, 가로 단계 자리. 손잡이 중심이 움직이는 구간은 트랙 양 끝에서 트랙 높이 절반(edge)만큼
            // 안쪽이고, 단계 4개를 그 구간의 (level - 1) / 3 자리에 둔다. 레이아웃은 계산값이라 0.01px 안으로 맞아야 한다.
            const edge = layout.track.height / 2;
            const expectX = layout.track.x + edge + (level - 1) / 3 * (layout.track.width - edge * 2);
            expect(Math.abs(layout.thumb.cy - (layout.track.y + edge)), `${theme} level ${level} drag ${dragging}: layout vertical`).toBeLessThan(.01);
            expect(Math.abs(layout.thumb.cx - expectX), `${theme} level ${level} drag ${dragging}: layout horizontal`).toBeLessThan(.01);
            // 그려진 픽셀: 트랙 바깥 4px까지(그 둘레는 검은 바탕) 잘라 찍는다.
            const clip = {x: layout.track.x - 4, y: layout.track.y - 4, width: layout.track.width + 8, height: layout.track.height + 8};
            const png = await page.screenshot({clip, animations: 'disabled'});
            const shot = await measure(page, png);
            // 측정 색(검정·초록·자홍과 그 섞임) 밖의 픽셀이 있으면 다른 요소가 덮은 것이다. 찍은 그림을 남기고 실패시킨다.
            if (shot.foreign) fs.writeFileSync(path.join(process.env.BANGUL_GEOMETRY_SHOTS || test.info().outputDir, `${theme}-L${level}-${dragging}.png`), png);
            expect(shot.foreign, `${theme} level ${level} drag ${dragging}: only measuring colours in the shot`).toBe(0);
            // 그려진 픽셀 기준으로 같은 기대 자리를 다시 계산해 실제 무게중심과의 차이(dx·dy, 장치 픽셀)를 잰다.
            const trackCenterY = shot.trackTop + shot.trackHeight / 2;
            const drawnEdge = shot.trackHeight / 2;
            const drawnExpectX = shot.trackLeft + drawnEdge + (level - 1) / 3 * (shot.trackWidth - drawnEdge * 2);
            const dy = shot.thumbY - trackCenterY;
            const dx = shot.thumbX - drawnExpectX;
            report.push(`${theme} L${level}${dragging ? ' drag' : ''}: dx ${dx.toFixed(3)} dy ${dy.toFixed(3)} track ${shot.trackWidth.toFixed(2)}x${shot.trackHeight.toFixed(2)} thumb⌀ ${(2 * Math.sqrt(shot.thumbArea / Math.PI)).toFixed(2)}`);
            expect(Math.abs(dy), `${theme} level ${level} drag ${dragging}: drawn vertical offset (device px)`).toBeLessThanOrEqual(TOLERANCE_DEVICE_PX);
            expect(Math.abs(dx), `${theme} level ${level} drag ${dragging}: drawn horizontal offset (device px)`).toBeLessThanOrEqual(TOLERANCE_DEVICE_PX);
            // 손잡이는 트랙 높이의 20/26(끄는 중 1.2배)이고 원 모양이다(넓이로 본 지름이 그 크기와 맞음).
            const diameter = 2 * Math.sqrt(shot.thumbArea / Math.PI);
            expect(Math.abs(diameter - shot.trackHeight * 20 / 26 * (dragging ? 1.2 : 1)), `${theme} level ${level} drag ${dragging}: thumb diameter ${diameter.toFixed(2)} (track ${shot.trackHeight.toFixed(2)})`).toBeLessThan(.6);
          }
        }
      }
      console.log(`[${name}] ` + report.join(' | '));
    } finally {
      await context.close();
    }
  });
}

// 동작 줄이기(Windows '애니메이션 효과' 끔)에서도 손잡이·채움이 미끄러져 옮겨 간다(사용자 결정, 2026-11-11).
// 클라우드 PC에서 손잡이가 바로 뛰어 옮겨 갔던 원인이 reduce 예외 규칙이었다.
test('stage slider still glides under reduced motion', async () => {
  const context = await browser.newContext({viewport: {width: 1440, height: 900}, reducedMotion: 'reduce'});
  try {
    const page = await context.newPage();
    await page.goto(server.url);
    await page.waitForFunction(() => typeof state === 'object' && state.config && !state.busy);
    // 단계를 반대쪽 끝으로 바꾸고 두 프레임 뒤, 손잡이(cx)와 채움(width)에 CSS 전환 애니메이션이 돌고 있는지 읽는다.
    const moving = await page.evaluate(async () => {
      const slider = document.querySelector('#output-stage');
      setOutputStage(slider.dataset.value === '1' ? 3 : 1);
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
      const running = element => element.getAnimations().map(animation => animation.transitionProperty);
      return {thumb: running(slider.querySelector('.stage-slider-thumb')), fill: running(slider.querySelector('.stage-slider-fill'))};
    });
    expect(moving.thumb).toContain('cx');
    expect(moving.fill).toContain('width');
  } finally {
    await context.close();
  }
});
