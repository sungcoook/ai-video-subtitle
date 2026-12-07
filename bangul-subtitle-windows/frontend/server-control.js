/*
 * server-control.js - 헤더의 "서버 종료" 버튼. 서버에 종료를 요청하고, 실제로 꺼질 때까지 화면을 잠근다.
 *
 * 화면에서 맡는 부분: #server-shutdown 버튼, #connection-dot·#connection-text(연결 표시), <main>(종료 중 inert).
 * API:
 *   POST /api/server/shutdown - 종료 요청
 *   GET  /api/config - 종료 확인용. 연결이 거절될 때까지 계속 물어본다. 어떤 응답이든 오면 '아직 살아 있음'으로
 *        보므로, 실패 응답을 오류로 바꾸는 api() 대신 전역 fetch를 직접 쓴다.
 * 다른 파일과의 연결 (window.ServerControl, app.js 뒤에 로드):
 *   connection(connected) - app.js가 SSE 연결이 바뀔 때 부른다. 종료 중이면 true를 돌려줘
 *     app.js가 연결 표시를 덮어쓰지 않게 한다.
 *   accepted() - 종료가 받아들여졌을 때(이 버튼 또는 다른 창의 종료 알림) 화면을 종료 상태로 바꾼다.
 *   stoppingRequested() - 종료 중엔 새 요청을 보내지 않도록 폴링·재연결 전에 확인한다. 직접 부르는 곳:
 *     analysis.js statusPoller(목차와 whole-summary.js 전체 요약이 함께 쓰는 폴링), batch-download.js(준비 상태 확인),
 *     app.js(SSE 재연결·applyBatch·1초 주기).
 *   'server-shutdown' 이벤트 - 타이머·요청을 멈추는 신호. 받는 곳: analysis.js(두 폴링), korean-review.js(맞춤법 검사).
 * 이 파일이 쓰는 전역: app.js의 $·state·api·appURL·toast·dirty·closeEvents, window.ProgressStatus.
 * 로드 순서: downloads.js가 init()을 부른 뒤에 로드된다. init은 비동기라 이때 설정을 아직 받지 못했을 수 있으므로,
 *   맨 끝 connection(Boolean(state.config))은 그 시점 값으로 버튼을 맞추고 이후 init의 setConnected가 다시 맞춘다.
 * 전체 흐름에서의 위치: 앱 종료 단계. 서버 쪽은 main.py shutdown_server가 Worker를 멈추고 shutdown_callback으로 서버를 끝낸다.
 */
'use strict';
(() => {
  const PROBE_TIMEOUT_MS = 2000; // 종료 확인 요청 한 번의 시간 제한
  const PROBE_INTERVAL_MS = 500; // 종료 확인 간격

  const button = $('server-shutdown');
  let stopping = false; // 종료가 받아들여졌다
  let checking = false; // waitForExit 반복이 도는 중
  let requesting = false; // 종료 요청을 보내는 중

  /**
   * SSE 연결 상태에 맞춰 버튼을 켜고 끈다.
   * 입력: connected - 서버와 연결됐는지. 호출: app.js setConnected, 이 파일 맨 끝(로드 시 한 번).
   * 출력: 종료 중이거나 요청 중이면 true(호출한 쪽이 연결 표시를 바꾸지 않아야 함), 아니면 false.
   * 주의: 서버 capabilities.server_shutdown이 0이면(실행기 없이 띄운 서버) 연결돼도 버튼을 끈다.
   */
  function connection(connected) {
    if (stopping || requesting) return true;
    button.disabled = !connected || !state.config?.capabilities.server_shutdown;
    return false;
  }

  /**
   * 서버가 실제로 꺼졌는지 PROBE_INTERVAL_MS마다 확인한다.
   * 응답이 오거나 시간 초과(AbortError)면 아직 종료 중으로 보고 계속 묻는다.
   * 연결 자체가 실패하면(그 밖의 오류) 꺼진 것으로 보고 안내한다.
   */
  async function waitForExit() {
    if (checking) return;
    checking = true;
    while (stopping) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), PROBE_TIMEOUT_MS);
      try {
        await fetch(appURL('/api/config'), { cache: 'no-store', signal: controller.signal });
      } catch (error) {
        if (error.name !== 'AbortError') {
          $('connection-text').textContent = '서버 종료됨';
          button.textContent = '종료됨';
          toast('서버가 종료되었습니다. 다시 사용하려면 방울자막 실행 파일을 실행해주세요.');
          break;
        }
      } finally {
        clearTimeout(timeout);
      }
      await new Promise(resolve => setTimeout(resolve, PROBE_INTERVAL_MS));
    }
    checking = false;
  }

  /**
   * 종료가 받아들여졌다: 'server-shutdown' 이벤트를 보내고, SSE를 닫고, 화면 조작을 잠근다(main inert).
   * 여러 번 불려도 한 번만 처리한다.
   * 호출: 이 파일의 종료 버튼(요청 성공 뒤), app.js connectEvents('server-shutdown' SSE 이벤트, 다른 창이 종료를 요청한 경우).
   */
  function accepted() {
    if (stopping) return;
    stopping = true;
    window.dispatchEvent(new Event('server-shutdown'));
    closeEvents();
    ProgressStatus.connection(false);
    $('connection-dot').classList.remove('connected');
    $('connection-text').textContent = '서버 종료 중';
    button.disabled = true;
    button.textContent = '종료 중…';
    document.body.classList.add('server-stopping');
    const main = document.querySelector('main');
    main.setAttribute('inert', '');
    // Chrome 102 미만(배포 Chrome 94)은 inert 를 모른다 — CSS pointer-events 는 마우스만 막으므로 키보드도 막는다.
    if (!('inert' in main)) {
      if (main.contains(document.activeElement)) document.activeElement.blur();
      for (const control of main.querySelectorAll('button, input, select, textarea, [tabindex]')) {
        control.disabled = true;
        control.tabIndex = -1;
      }
    }
    toast('진행 중인 작업을 정리하고 서버를 종료합니다.');
    waitForExit();
  }

  // 저장하지 않은 수정이 있으면 확인 문구에서 따로 경고한다. confirm은 전역을 그대로 부른다(테스트가 바꿔 끼움).
  button.onclick = async () => {
    if (stopping || requesting || button.disabled) return;
    const message = dirty() ? '저장되지 않은 자막 변경이 있습니다. 저장하지 않고 서버를 종료할까요?' : '방울자막 서버를 종료할까요? 진행 중인 작업도 중단됩니다.';
    if (!confirm(message)) return;
    requesting = true;
    button.disabled = true;
    try {
      await api('/api/server/shutdown', { method: 'POST' });
      accepted();
    } catch (error) {
      requesting = false;
      button.disabled = false;
      toast(error.message, true);
    }
  };

  // 다른 파일이 쓰는 창구. stoppingRequested는 종료 요청 중(requesting)이 아니라 받아들여진 뒤(stopping)에만 참이다.
  window.ServerControl = { connection, accepted, stoppingRequested: () => stopping };
  connection(Boolean(state.config));
})();
