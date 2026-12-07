/*
 * subtitle-input-size.js - 자막 검토 목록의 입력칸(textarea) 높이를 글 내용에 맞춘다.
 *
 * 화면에서 맡는 부분: #subtitle-rows 안의 .segment textarea.
 * API 호출 없음. 입력칸 노드나 값은 절대 바꾸지 않고 style.height만 바꾼다
 *   (노드를 바꾸면 한글 입력 중인 글자나 저장 안 한 초안이 사라질 수 있다).
 * 로드 순서: app.js보다 먼저 로드되므로 전역 $ 대신 document.getElementById를 쓴다.
 * 다른 파일과의 연결: window.SubtitleInputSize.fitAll() - transcript.js renderResult(자막 목록 다시 그리기)가 끝에 부른다
 *   (테스트 whitebox-frontend.spec.cjs도 직접 부른다). 이 파일은 다른 파일의 함수를 부르지 않는다.
 * 왜 따로 있는가: textarea는 내용이 늘어도 높이가 자라지 않아 긴 자막이 스크롤 안에 숨는다. CSS만으로는
 *   내용 높이에 맞출 수 없어(scrollHeight를 읽어야 함) 입력·너비 변화·글꼴 로드 때마다 높이를 다시 계산한다.
 * 전체 흐름에서의 위치: 검토 화면의 표시 보조. 서버 처리 단계와는 관계가 없다.
 */
(() => {
  'use strict';
  const selector = '.segment textarea'; // 높이를 맞출 대상. transcript.js editableSegment가 만드는 자막 행 입력칸
  let rows; // #subtitle-rows 요소. init 전에는 undefined라 fitAll이 직접 찾는다
  let width = -1; // 마지막으로 맞춘 목록 너비(px). 너비가 바뀔 때만 다시 맞춘다.
  let frame = 0; // 예약된 requestAnimationFrame ID (0이면 예약 없음)

  /** 입력칸 하나의 높이를 내용 높이(scrollHeight)+테두리로 맞춘다. 화면에 없거나 너비가 0이면 건너뛴다. */
  function fit(input) {
    if (!input.isConnected || !input.clientWidth) return;
    const style = getComputedStyle(input);
    const border = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
    // 먼저 0으로 줄여야 scrollHeight가 지금 높이가 아닌 내용 높이를 돌려준다(줄어드는 경우도 맞추기 위해).
    input.style.height = '0px';
    input.style.height = Math.ceil(input.scrollHeight + border) + 'px';
  }

  /** 목록 안의 모든 자막 입력칸 높이를 맞춘다. 행을 새로 그린 뒤(renderResult)와 너비·글꼴이 바뀐 뒤 부른다. */
  function fitAll() {
    (rows || document.getElementById('subtitle-rows'))?.querySelectorAll(selector).forEach(fit);
  }

  /** 여러 번 불려도 다음 프레임에 한 번만 fitAll을 실행한다. */
  function schedule() {
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      fitAll();
    });
  }

  window.SubtitleInputSize = Object.freeze({ fitAll });

  /**
   * 입력 이벤트·너비 관찰·글꼴 로드 대기를 연결하고 처음 한 번 맞춘다.
   * input 이벤트는 #subtitle-rows 한 곳에서 위임으로 받는다(행은 다시 그려질 때마다 새 노드가 되므로).
   */
  function init() {
    rows = document.getElementById('subtitle-rows');
    if (!rows) return;
    rows.addEventListener('input', event => {
      if (event.target.matches(selector)) fit(event.target);
    });
    // 목록 열의 너비만 관찰한다. 높이 변화로 다시 맞추면 맞춤 → 높이 변화 → 맞춤이 반복된다.
    new ResizeObserver(resizeEntries => {
      const next = resizeEntries[0].contentRect.width;
      if (next !== width) {
        width = next;
        schedule();
      }
    }).observe(rows);
    // 글꼴이 늦게 로드되면 줄바꿈 위치가 바뀌므로 한 번 더 맞춘다.
    document.fonts?.ready.then(schedule);
    fitAll();
  }

  // defer 스크립트라 보통 DOM이 이미 읽힌 상태(interactive)에서 실행되지만, 그렇지 않을 때를 대비해 DOMContentLoaded를 기다린다.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
