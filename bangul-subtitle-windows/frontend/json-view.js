/*
 * json-view.js - 자막 옆 곁 패널에 선택 영상의 결과 JSON을 보여 주는 개발자용 보기.
 *
 * 화면에서 맡는 부분: 보기 버튼 #json-toggle, 결과 칸 #json-view(#json-status·#json-code).
 * API: GET /api/videos/{id}/analysis/download?format=km101 - 다운로드 메뉴의 'JSON 다운로드'와 같은 내용이다
 *   (backend/app/analysis_routes.py download → 저장된 km101 투영). 현재 목차가 없거나 낡았으면 409라 failed로 그린다.
 * 다른 파일과의 연결: 켜고 끄기·받아 오기 뼈대는 analysis.js의 sidePanel이다(그래서 index.html에서 analysis.js 뒤에 로드).
 *   transcript.js renderResult 끝과 app.js의 SSE 메시지 처리 끝이 window.JsonView.sync()를 불러 선택 영상·처리 상태를 따라간다.
 *   브라우저 테스트(tests/whitebox-frontend.spec.cjs)도 sync()를 직접 부른다.
 *   곁 패널에는 하나만 보인다: JSON을 켜면 목차/요약·문제·표를 닫고, 다른 패널이 열릴 때 close()로 JSON을 닫는다.
 * 원칙: JSON 글은 textContent로만 넣는다(HTML로 해석되지 않게).
 */
window.JsonView = sidePanel({
  toggle: 'json-toggle',
  panel: 'json-view',
  format: 'km101',
  // 자막만 생성한 작업에는 JSON이 없다.
  eligible: () => !state.batch?.subtitles_only,
  loading(job) {
    $('json-status').textContent = `${job.name} · JSON을 불러오는 중입니다`;
    $('json-code').textContent = '';
  },
  loaded(job, data) {
    $('json-status').textContent = `${job.name} · JSON`;
    $('json-code').textContent = JSON.stringify(data, null, 2);
  },
  failed(job, error) {
    $('json-status').textContent = `${job.name} · JSON이 아직 없습니다 · ${error.message}`;
  }
});
