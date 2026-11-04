/*
 * json-view.js - 자막 옆 곁 패널에 선택 영상의 결과 JSON을 보여 주는 개발자용 보기.
 *
 * 화면에서 맡는 부분: 보기 버튼 #json-toggle, 결과 칸 #json-view(#json-status·#json-code).
 * API: GET /api/videos/{id}/analysis/download?format=km101 - 다운로드 메뉴의 'JSON 다운로드'와 같은 내용이다.
 * 다른 파일과의 연결: transcript.js renderResult가 끝에서 window.JsonView.sync()를 불러 선택 영상을 따라간다.
 *   곁 패널에는 하나만 보인다: JSON을 켜면 목차/요약·표를 닫고, analysis.js·result-table.js가 자기 패널을 열 때 close()로 JSON을 닫는다.
 * 원칙: JSON 글은 textContent로만 넣는다(HTML로 해석되지 않게).
 */
(() => {
  let active = false; // JSON 보기가 켜져 있는지
  let shown = ''; // 지금 칸에 그린 영상·상태 키(같으면 다시 받지 않음)
  let request = 0; // 요청마다 증가. 영상을 바꾼 뒤 늦게 온 응답을 버린다.

  /** JSON 보기를 켜거나 끈다. 켜면 선택 영상의 JSON을 받는다. */
  function setActive(on) {
    active = on;
    $('json-toggle').setAttribute('aria-pressed', String(on));
    $('json-view').hidden = !on;
    // 곁 패널에는 하나만: 열린 목차/요약 패널을 그 닫기 버튼으로 닫는다(포커스 처리는 analysis.js가 맡음).
    if (on && !$('overview').hidden) $('overview').querySelector('.overview-close').click();
    if (on) window.ResultTable?.close();
    shown = '';
    if (on) sync();
  }

  /** 선택 영상이 바뀌었거나 처리 상태가 바뀌었으면 그 영상의 JSON을 다시 받아 그린다. */
  async function sync() {
    // 자막만 생성한 작업에는 JSON이 없으므로 선택 영상이 없는 것처럼 칩을 끄고 패널을 닫는다.
    const job = !state.batch?.subtitles_only && state.batch?.jobs.find(item => item.id === state.selected);
    $('json-toggle').disabled = !job;
    if (!job && active) setActive(false);
    if (!active || !job) return;
    const key = [job.id, job.state, job.workflow_state, job.revision].join(':');
    if (key === shown) return;
    shown = key;
    const token = ++request;
    $('json-status').textContent = `${job.name} · JSON을 불러오는 중입니다`;
    $('json-code').textContent = '';
    try {
      const data = await api(`/api/videos/${encodeURIComponent(job.id)}/analysis/download?format=km101`);
      if (token !== request) return;
      $('json-status').textContent = `${job.name} · JSON`;
      $('json-code').textContent = JSON.stringify(data, null, 2);
    } catch (error) {
      if (token !== request) return;
      // 목차가 아직 없거나 낡았으면 서버가 409로 이유를 알려 준다.
      $('json-status').textContent = `${job.name} · JSON이 아직 없습니다 · ${error.message}`;
    }
  }

  $('json-toggle').addEventListener('click', () => setActive(!active));

  window.JsonView = { sync, close: () => active && setActive(false) };
})();
