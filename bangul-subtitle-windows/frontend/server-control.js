'use strict';
(() => {
  const button = document.getElementById('server-shutdown');
  let stopping = false, checking = false, requesting = false;

  function connection(connected) {
    if (stopping || requesting) return true;
    button.disabled = !connected || !state.config?.capabilities.server_shutdown;
    return false;
  }

  async function waitForExit() {
    if (checking) return;
    checking = true;
    while (stopping) {
      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 2000);
      try {
        await fetch(appURL('/api/config'), {cache: 'no-store', signal: controller.signal});
      } catch (error) {
        if (error.name !== 'AbortError') {
          $('connection-text').textContent = '서버 종료됨';
          button.textContent = '종료됨';
          toast('서버가 종료되었습니다. 다시 사용하려면 방울자막 실행 파일을 실행해주세요.');
          break;
        }
      } finally { clearTimeout(timeout); }
      await new Promise(resolve => setTimeout(resolve, 500));
    }
    checking = false;
  }

  function accepted() {
    if (stopping) return;
    stopping = true;
    window.dispatchEvent(new Event('server-shutdown'));
    state.source?.close();
    state.source = null;
    ProgressStatus.connection(false);
    $('connection-dot').classList.remove('connected');
    $('connection-text').textContent = '서버 종료 중';
    button.disabled = true;
    button.textContent = '종료 중…';
    document.body.classList.add('server-stopping');
    const main = document.querySelector('main');
    main.setAttribute('inert', '');
    // Chrome < 102 ignores inert (pointer-events CSS only blocks the mouse); keep the keyboard out too.
    if (!('inert' in main)) {
      if (main.contains(document.activeElement)) document.activeElement.blur();
      for (const control of main.querySelectorAll('button, input, select, textarea, [tabindex]')) { control.disabled = true; control.tabIndex = -1; }
    }
    toast('진행 중인 작업을 정리하고 서버를 종료합니다.');
    waitForExit();
  }

  button.onclick = async () => {
    if (stopping || requesting || button.disabled) return;
    const message = dirty()
      ? '저장되지 않은 자막 변경이 있습니다. 저장하지 않고 서버를 종료할까요?'
      : '방울자막 서버를 종료할까요? 진행 중인 작업도 중단됩니다.';
    if (!confirm(message)) return;
    requesting = true;
    button.disabled = true;
    try {
      await api('/api/server/shutdown', {method: 'POST'});
      accepted();
    } catch (error) {
      requesting = false;
      button.disabled = false;
      toast(error.message, true);
    }
  };
  window.ServerControl = {connection, accepted, stoppingRequested: () => stopping};
  connection(Boolean(state.config));
})();
