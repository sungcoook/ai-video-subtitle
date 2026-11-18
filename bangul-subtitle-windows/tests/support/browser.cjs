'use strict';
// Playwright spec 이 함께 쓰는 브라우저 쪽 준비 코드(Chrome 띄우기, 자주 쓰는 가짜 응답, 테마 지정).
const {chromium} = require('playwright');

// spec 대부분이 쓰는 데스크톱 화면 크기.
const DESKTOP = {width: 1440, height: 900};

/** 설치된 Chrome 을 화면 없이 띄운다. */
function launchChrome() {
  return chromium.launch({channel: 'chrome', headless: true});
}

/** 용어 검토 요청에 '지적 없음'으로 답하는 route 처리기(사전 없이 화면만 본다). */
function fakeReview(route) {
  const body = route.request().postDataJSON();
  return route.fulfill({json: {dictionary_version: 'qa', items: body.segments.map(segment => ({...segment, issues: []}))}});
}

/** context 또는 page 의 용어 검토 요청을 fakeReview 로 답한다. */
function stubReview(target) {
  return target.route('**/api/videos/*/review', fakeReview);
}

/** 첫 화면을 그리기 전에 저장된 테마를 정해 둔다. */
function useTheme(target, theme) {
  return target.addInitScript(value => localStorage.setItem('bangul-ui-theme', value), theme);
}

/** 서버의 실제 JSON 응답을 받아 mutate(data) 로 고친 뒤 돌려준다. */
function patchJson(target, pattern, mutate, options) {
  return target.route(pattern, async route => {
    const response = await route.fetch();
    const data = await response.json();
    await mutate(data, route);
    await route.fulfill({response, json: data});
  }, options);
}

/** /api/config 의 모델을 모두 준비됨으로 바꾼다(모델 내려받기 안내 없이 화면을 본다). */
function allModelsReady(target) {
  return patchJson(target, '**/api/config', data => {
    for (const model of data.models) model.available = true;
  });
}

module.exports = {DESKTOP, launchChrome, fakeReview, stubReview, useTheme, patchJson, allModelsReady};
