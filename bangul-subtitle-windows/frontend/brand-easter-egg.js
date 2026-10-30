/*
 * brand-easter-egg.js - 헤더의 방울이 캐릭터를 10초 안에 10번 누르면 춤 애니메이션을 보여 준다.
 *
 * 화면에서 맡는 부분: 헤더의 .brand-character 이미지.
 * API 호출·저장 없음. 클릭 횟수는 이 페이지 안에서만 센다.
 * 다른 파일과의 연결: CSS 클래스 .brand-character-dancing 과 애니메이션 'bangwooli-dance'(header.css).
 */
(() => {
  'use strict';
  const character = document.querySelector('.brand-character');
  if (!character) return;

  const CLICK_WINDOW_MS = 10000; // 이 시간 안에 눌러야 횟수가 이어진다
  const CLICKS_TO_PLAY = 10;
  const FALLBACK_MS = 3200; // 애니메이션 종료 이벤트가 오지 않을 때 복구 시간

  let firstClick = null;
  let clicks = 0;
  let playing = false;

  function resetClicks() {
    firstClick = null;
    clicks = 0;
  }

  /**
   * 춤 애니메이션을 한 번 재생한다.
   * 출력: 재생이 끝나고 원래 이미지로 돌아온 뒤 끝나는 Promise.
   * 주의: 나중에 프레임 애니메이션으로 바꿀 때는 이 함수의 재생 방식만 바꾼다.
   *   재생이 끝날 때까지 Promise를 끝내지 않아야 연속 재생이 막힌다.
   */
  function playEasterEgg() {
    return new Promise(resolve => {
      let fallback;
      const finish = event => {
        if (event && (event.target !== character || event.animationName !== 'bangwooli-dance')) return;
        clearTimeout(fallback);
        character.removeEventListener('animationend', finish);
        character.removeEventListener('animationcancel', finish);
        character.classList.remove('brand-character-dancing');
        resolve();
      };
      character.addEventListener('animationend', finish);
      character.addEventListener('animationcancel', finish);
      character.classList.add('brand-character-dancing');
      // CSS가 없거나 브라우저가 애니메이션을 취소해도 원래 상태로 돌아오게 한다.
      fallback = setTimeout(finish, FALLBACK_MS);
    });
  }

  character.addEventListener('dragstart', event => event.preventDefault());
  character.addEventListener('click', async event => {
    // 키보드 클릭(event.detail === 0)과 재생 중 클릭은 세지 않는다.
    if (event.button !== 0 || event.detail === 0 || playing) return;
    const now = performance.now();
    if (firstClick === null || now - firstClick > CLICK_WINDOW_MS) {
      resetClicks();
      firstClick = now;
    }
    clicks += 1;
    if (clicks < CLICKS_TO_PLAY) return;
    playing = true;
    resetClicks();
    try {
      await playEasterEgg();
    } finally {
      resetClicks();
      playing = false;
    }
  });
})();
