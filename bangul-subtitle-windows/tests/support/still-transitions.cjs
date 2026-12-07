'use strict';
// support/still-transitions.cjs - 검사 전용: CSS transition만 끄고(animation은 그대로) 색·위치를 바로 끝 값으로 읽게 한다.
// 앱은 동작 줄이기에서도 전환을 끄지 않는다(2026-11-11 사용자 결정). 예전 spec은 reducedMotion: 'reduce'로
// 전환이 꺼진다는 것에 기대어 클릭 직후 값을 읽었으므로, 같은 조건을 이 스타일시트로 되돌린다.
// CSP(style-src nonce)는 CSSOM으로 만든 스타일시트를 막지 않는다.
/**
 * context 또는 page에 붙인다. 전환 자체를 확인하는 spec(theme-polish, stage-slider-geometry 끝 검사)에는 붙이지 않는다.
 * 부르는 쪽: editor-density·generation-state·history·light-sidebar·row-layout·theme·web_design·whitebox-frontend spec.
 * addInitScript 라서 이후 열리는 모든 문서(새로 고침 포함)에 매번 다시 적용된다.
 */
async function stillTransitions(target) {
  await target.addInitScript(() => {
    const sheet = new CSSStyleSheet();
    sheet.replaceSync('*, *::before, *::after { transition: none !important; }');
    document.adoptedStyleSheets = [...document.adoptedStyleSheets, sheet];
  });
}

module.exports = {stillTransitions};
