'use strict';
// support/browser.cjs - Playwright spec 이 함께 쓰는 브라우저 쪽 준비 코드(Chrome 띄우기, 자주 쓰는 가짜 응답, 테마 지정).
//
// 왜 따로 있나: spec 마다 같은 launch 옵션·용어 검토 가짜 응답·테마 저장 코드를 반복하던 것을 한 곳에 모았다.
//   여기 값을 바꾸면 모든 spec 의 화면 크기·브라우저 조건이 같이 바뀐다.
// 부르는 쪽: tests/*.spec.cjs 대부분(DESKTOP·launchChrome 은 거의 전부, fakeReview·patchJson 은 whitebox-frontend,
//   allModelsReady 는 theme·web_design·light-sidebar). 서버 쪽 준비는 support/server.cjs 가 맡는다.
// 의존: playwright(브라우저 자동화 라이브러리, tests/package.json 의 @playwright/test 가 함께 설치한다).
const {chromium} = require('playwright'); // Chromium 계열 브라우저를 띄우는 진입점

// spec 대부분이 쓰는 데스크톱 화면 크기(px). 디자인 계약의 위치·크기 기대값이 이 크기를 전제로 한다.
const DESKTOP = {width: 1440, height: 900};

/**
 * 설치된 Chrome 을 화면 없이 띄운다.
 * 왜: 사용자가 실제로 쓰는 브라우저(run_windows.py 가 여는 Chrome)와 같은 엔진으로 보려고 Playwright 내장
 *   Chromium 대신 channel 'chrome' 을 쓴다. Chrome 이 설치돼 있지 않으면 launch 가 실패한다.
 * 출력: Browser 를 주는 Promise. 호출자가 끝날 때 browser.close() 한다.
 */
function launchChrome() {
  return chromium.launch({channel: 'chrome', headless: true});
}

/**
 * 용어 검토 요청에 '지적 없음'으로 답하는 route 처리기(사전 없이 화면만 본다).
 * 입력: route - Playwright Route. 요청 본문 {segments:[...]} 의 각 문장을 issues: [] 로 되돌린다.
 * 왜: 실제 검토(backend korean_review)는 사전 상태에 따라 밑줄·힌트가 생겨 화면 비교값이 흔들린다.
 */
function fakeReview(route) {
  const body = route.request().postDataJSON();
  return route.fulfill({json: {dictionary_version: 'qa', items: body.segments.map(segment => ({...segment, issues: []}))}});
}

/** context 또는 page 의 용어 검토 요청을 fakeReview 로 답한다. */
function stubReview(target) {
  return target.route('**/api/videos/*/review', fakeReview);
}

/**
 * 첫 화면을 그리기 전에 저장된 테마를 정해 둔다.
 * 입력: target - BrowserContext 또는 Page, theme - 'light' | 'dark'.
 * 왜: frontend/theme.js 가 문서 로드 즉시 localStorage 'bangul-ui-theme' 을 읽어 테마를 정하므로,
 *   페이지 스크립트보다 먼저 도는 addInitScript 로 넣어야 처음부터 그 테마로 그려진다.
 */
function useTheme(target, theme) {
  return target.addInitScript(value => localStorage.setItem('bangul-ui-theme', value), theme);
}

/**
 * 서버의 실제 JSON 응답을 받아 mutate(data) 로 고친 뒤 돌려준다.
 * 입력: pattern - route URL 패턴, mutate(data, route) - data 를 제자리에서 고치는 함수(async 가능),
 *   options - target.route 의 옵션(times 등) 그대로.
 * 왜: 응답 전체를 지어내지 않고 실제 서버 응답에서 필요한 필드만 바꿔, 나머지 형식이 앱과 어긋나지 않게 한다.
 */
function patchJson(target, pattern, mutate, options) {
  return target.route(pattern, async route => {
    const response = await route.fetch();
    const data = await response.json();
    await mutate(data, route);
    await route.fulfill({response, json: data});
  }, options);
}

/**
 * /api/config 의 모델을 모두 준비됨으로 바꾼다(모델 내려받기 안내 없이 화면을 본다).
 * 왜: 합성 서버에는 실제 Whisper 가중치가 없어 일부 모델이 '없음'으로 와서 선택지·안내 문구가 달라진다.
 */
function allModelsReady(target) {
  return patchJson(target, '**/api/config', data => {
    for (const model of data.models) model.available = true;
  });
}

module.exports = {DESKTOP, launchChrome, fakeReview, stubReview, useTheme, patchJson, allModelsReady};
