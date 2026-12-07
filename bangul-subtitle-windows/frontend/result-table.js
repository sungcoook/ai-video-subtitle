/*
 * result-table.js - 선택 영상의 결과를 표로 보여 준다. 첫 행은 영상 전체, 다음 행부터 목차 하나씩이다. JSON 보기(json-view.js)와 별개다.
 *
 * 화면에서 맡는 부분: 보기 버튼 #table-toggle(글자는 CSV), 결과 칸 #result-table(#result-table-status·#result-table-scroll).
 *   7열이 곁 패널 폭에 들지 않아, 켜 있는 동안 자막 칸 자리까지 쓴다(workspace-shell.css).
 * API: GET /api/videos/{id}/analysis/download?format=table → {columns, rows} - 다운로드 메뉴의 'CSV 다운로드'와 같은 내용이다.
 *   열은 backend/app/analysis_exports.py TABLE_COLUMNS(번호·시작·끝·제목·소제목·요약·태그), 행은 같은 파일의 result_table이 만든다.
 *   한 칸에 여러 값(소제목·태그)은 서버가 ' | '로 이어 준다.
 * 다른 파일과의 연결: 켜고 끄기·받아 오기 뼈대는 analysis.js의 sidePanel이다(그래서 index.html에서 analysis.js 뒤에 로드).
 *   transcript.js renderResult 끝과 app.js의 SSE 메시지 처리 끝이 window.ResultTable.sync()를 불러 선택 영상·처리 상태를 따라간다.
 *   곁 패널에는 하나만 보인다: 표를 켜면 목차/요약·문제·JSON을 닫고, 다른 패널이 열릴 때 close()로 표를 닫는다.
 * 원칙: 칸의 글은 textContent로만 넣는다(HTML로 해석되지 않게).
 */
(() => {
  let subtitleTop = 0; // 표를 켜기 전 자막 칸 스크롤 위치(숨기면 0이 되므로 닫을 때 되돌린다)

  /**
   * 서버가 준 열·행으로 <table>을 만든다.
   * 입력: columns - 열 이름 문자열 배열, rows - 행마다 문자열 배열(첫 행은 영상 전체). 출력: table 요소.
   */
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

  window.ResultTable = sidePanel({
    toggle: 'table-toggle',
    panel: 'result-table',
    format: 'table',
    // 자막만 생성한 작업에는 표가 없다.
    eligible: () => !state.batch?.subtitles_only,
    // 표가 자막 칸 자리를 쓰는 동안 자막 칸이 숨어 스크롤이 0이 되므로, 켜기 직전 위치를 기억했다가 끌 때 되돌린다.
    toggled(on) {
      if (on) subtitleTop = $('subtitle-body').scrollTop;
      else $('subtitle-body').scrollTop = subtitleTop;
    },
    loading(job) {
      $('result-table-status').textContent = `${job.name} · CSV를 불러오는 중입니다`;
      $('result-table-scroll').replaceChildren();
    },
    loaded(job, data) {
      $('result-table-status').textContent = `${job.name} · CSV`;
      $('result-table-scroll').replaceChildren(build(data));
    },
    failed(job, error) {
      $('result-table-status').textContent = `${job.name} · CSV가 아직 없습니다 · ${error.message}`;
    }
  });
})();
