/*
 * result-table.js - 선택 영상의 결과를 표로 보여 준다. 첫 행은 영상 전체, 다음 행부터 목차 하나씩이다. JSON 보기(json-view.js)와 별개다.
 *
 * 화면에서 맡는 부분: 보기 버튼 #table-toggle(글자는 CSV), 결과 칸 #result-table(#result-table-status·#result-table-scroll).
 *   7열이 곁 패널 폭에 들지 않아, 켜 있는 동안 자막 칸 자리까지 쓴다(workspace-shell.css).
 * API: GET /api/videos/{id}/analysis/download?format=table → {columns, rows} - 다운로드 메뉴의 'CSV 다운로드'와 같은 내용이다.
 * 다른 파일과의 연결: transcript.js renderResult가 끝에서 window.ResultTable.sync()를 불러 선택 영상을 따라간다.
 *   곁 패널에는 하나만 보인다: 표를 켜면 목차/요약·JSON을 닫고, analysis.js·json-view.js가 자기 패널을 열 때 close()로 표를 닫는다.
 * 원칙: 칸의 글은 textContent로만 넣는다(HTML로 해석되지 않게).
 */
(() => {
  let active = false; // 표 보기가 켜져 있는지
  let shown = ''; // 지금 칸에 그린 영상·상태 키(같으면 다시 받지 않음)
  let request = 0; // 요청마다 증가. 영상을 바꾼 뒤 늦게 온 응답을 버린다.
  let subtitleTop = 0; // 표를 켜기 전 자막 칸 스크롤 위치(숨기면 0이 되므로 닫을 때 되돌린다)

  /** 표 보기를 켜거나 끈다. 켜면 선택 영상의 표를 받는다. */
  function setActive(on) {
    if (on) subtitleTop = $('subtitle-body').scrollTop;
    active = on;
    $('table-toggle').setAttribute('aria-pressed', String(on));
    $('result-table').hidden = !on;
    // 곁 패널에는 하나만: 열린 목차/요약 패널을 그 닫기 버튼으로 닫는다(포커스 처리는 analysis.js가 맡음).
    if (on && !$('overview').hidden) $('overview').querySelector('.overview-close').click();
    if (on) window.JsonView?.close();
    shown = '';
    if (on) sync();
    else $('subtitle-body').scrollTop = subtitleTop;
  }

  /** 서버가 준 열·행으로 <table>을 만든다. */
  function build({ columns, rows }) {
    const table = document.createElement('table');
    const head = table.createTHead().insertRow();
    for (const column of columns) {
      const cell = document.createElement('th');
      cell.scope = 'col';
      cell.textContent = column;
      head.append(cell);
    }
    const body = table.createTBody();
    const subtitle = columns.indexOf('소제목');
    rows.forEach((row, index) => {
      const line = body.insertRow();
      row.forEach((value, column) => {
        // 전체 행은 소제목이 늘 비어 있으므로 전체 요약이 그 칸까지 써서 행 높이를 줄인다.
        if (!index && column === subtitle) return;
        const cell = line.insertCell();
        cell.textContent = value;
        if (!index && column === subtitle + 1) cell.colSpan = 2;
      });
    });
    return table;
  }

  /** 선택 영상이 바뀌었거나 처리 상태가 바뀌었으면 그 영상의 표를 다시 받아 그린다. */
  async function sync() {
    // 자막만 생성한 작업에는 표가 없으므로 선택 영상이 없는 것처럼 칩을 끄고 패널을 닫는다.
    const job = !state.batch?.subtitles_only && state.batch?.jobs.find(item => item.id === state.selected);
    $('table-toggle').disabled = !job;
    if (!job && active) setActive(false);
    if (!active || !job) return;
    const key = [job.id, job.state, job.workflow_state, job.revision].join(':');
    if (key === shown) return;
    shown = key;
    const token = ++request;
    $('result-table-status').textContent = `${job.name} · CSV를 불러오는 중입니다`;
    $('result-table-scroll').replaceChildren();
    try {
      const data = await api(`/api/videos/${encodeURIComponent(job.id)}/analysis/download?format=table`);
      if (token !== request) return;
      $('result-table-status').textContent = `${job.name} · CSV`;
      $('result-table-scroll').replaceChildren(build(data));
    } catch (error) {
      if (token !== request) return;
      // 목차가 아직 없거나 낡았으면 서버가 409로 이유를 알려 준다.
      $('result-table-status').textContent = `${job.name} · CSV가 아직 없습니다 · ${error.message}`;
    }
  }

  $('table-toggle').addEventListener('click', () => setActive(!active));

  window.ResultTable = { sync, close: () => active && setActive(false) };
})();
