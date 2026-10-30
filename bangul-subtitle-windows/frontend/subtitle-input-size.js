/*
 * subtitle-input-size.js - 자막 검토 목록의 입력칸(textarea) 높이를 글 내용에 맞춘다.
 *
 * 화면에서 맡는 부분: #subtitle-rows 안의 .segment textarea.
 * API 호출 없음. 입력칸 노드나 값은 절대 바꾸지 않고 style.height만 바꾼다
 *   (노드를 바꾸면 한글 입력 중인 글자나 저장 안 한 초안이 사라질 수 있다).
 * 로드 순서: app.js보다 먼저 로드되므로 전역 $ 대신 document.getElementById를 쓴다.
 * 다른 파일과의 연결: window.SubtitleInputSize.fitAll() - renderResult(자막 목록 다시 그리기)가 끝에 부른다.
 */
(() => {
  'use strict';
  const selector = '.segment textarea';
  let rows;
  let width = -1; // 마지막으로 맞춘 목록 너비(px). 너비가 바뀔 때만 다시 맞춘다.
  let frame = 0; // 예약된 requestAnimationFrame ID (0이면 예약 없음)

  /** 입력칸 하나의 높이를 내용 높이(scrollHeight)+테두리로 맞춘다. 화면에 없거나 너비가 0이면 건너뛴다. */
  function fit(input) {
    if (!input.isConnected || !input.clientWidth) return;
    const style = getComputedStyle(input);
    const border = parseFloat(style.borderTopWidth) + parseFloat(style.borderBottomWidth);
    input.style.height = '0px';
    input.style.height = Math.ceil(input.scrollHeight + border) + 'px';
  }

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

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init, { once: true });
  else init();
})();
