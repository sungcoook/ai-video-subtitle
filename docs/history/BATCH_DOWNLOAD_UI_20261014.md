# 일괄 다운로드 UI 재배치 — 2026-10-14

좌측 처리 현황 아래 별도 일괄 영역을 완전히 제거하고 우측 고정 하단 작업 영역에서 개별 다운로드 뒤에 일괄 다운로드 드롭다운을 배치했습니다. 블루 의미 토큰·Pretendard·기존 컨트롤 높이와 간격을 사용하며 낮은 화면·작은 화면에서 겹치지 않도록 기존 flex 줄바꿈을 활용합니다. 준비 상태/취소/ZIP 받기도 우측 하단으로 이동했습니다.

## 표시 조건

현재 선택 batch의 jobs가2개 이상이며 state가 running/completed/partial/failed/interrupted일 때만 일괄 wrapper를 표시합니다. 완료0개는 표시하되 disabled. 완료1개 이상은 활성화하되 요청 중/결과 로딩/기존 ZIP 준비 중에는 일시 비활성화합니다. MP4 준비 부족은 그 메뉴 항목만 비활성화하며 다른 형식은 유지합니다. 전체 DB 완료 수를 사용하지 않습니다.

빈 작업·단일 작업·다중 등록만 한 draft는 hidden입니다. app.js의 기존 updateControls에서 optional BatchDownloadUI.update를 호출해 전환 즉시 복원/초기화합니다. SSE/새로고침도 같은 기준입니다. 결과가 없는 completed 영상의 최종 포함 가능 여부는 기존 download-plan의 검사·안내를 그대로 따릅니다.

## 기존 기능 재사용

각 TXT/SRT/VTT/SMI/MP4 메뉴 항목에서 기존 download-plan 및 downloads API를 호출합니다. 저장 revision 고정·미저장 경고·미완료/실패 제외·이름 충돌·MP4 재사용/순차 렌더·취소·ZIP 전송은 변경하지 않았습니다. 개별 다운로드와 메뉴는 상호 배타적으로 열리고 바깥 클릭/Escape로 닫으며 aria-expanded를 동기화합니다. 단일 영상 ZIP 백엔드 지원은 유지하지만 단일 영상 UI에 일괄 버튼은 없습니다.

## 변경 파일

- frontend/index.html: 좌측 제거·우측 메뉴와 상태 영역 이동.
- frontend/batch-download.js: 표시/활성 조건·형식 메뉴 이벤트·기존 준비 함수 연결.
- frontend/batch-download.css: 하단 토큰/메뉴 스타일, 불필요한 좌측 공간 보정 제거.
- frontend/app.js: 기존 상태 갱신에 optional UI 동기화1줄.
- tests/batch_download_browser.py: 현재 조건 A~G·5메뉴·ZIP·작업복원·반응형 검증으로 기대값 업데이트.
- README.md, DEVELOPMENT_STATUS.md, 이 문서: 최신 사용 안내. 이전 변경 보고서는 당시 이력으로 보존.

## 검증 방법

별도 test_runs에서 기존2초 시험 영상·격리된 저장 자막을 사용하고 Whisper는 실행하지 않습니다. 단일 hidden, 다중 draft hidden, started/완료0 disabled, 일부 완료 enabled와 제외 확인, 전체 완료 enabled, 과거 multi/single 새로고침 복원, 새 작업 숨김을 Chrome에서 확인합니다. TXT/SRT/VTT/SMI/MP4 ZIP을 실제 다운로드하고 저장본/미저장 제외·한국어/중복 이름·개별 다운로드를 확인합니다.

1800x900/1440x900/1280x768/1280x600/900x768/480x768/360x768에서 버튼과 메뉴의 위치·겹침/수평 넘침을 확인하고 편집 모드의 저장/취소/개별/일괄4개 버튼은1800/1440/1280에서 한 줄 중앙 정렬을 확인합니다. 세로 배치의 작은 화면은 기존 방식대로 작업 영역으로 스크롤해 메뉴를 확인합니다. 테스트 최종 결과 경로는 완료 보고에 기록합니다.

최종 Chrome 23그룹 통과: test_runs/batch-download-browser-20261014-145030-7592/report.json. 다섯 형식 ZIP 실제 전송, 저장본/미저장 제외·한국어 중복 이름·개별 다운로드 유지·표시 조건 A~G·7해상도·편집4버튼 정렬·JS 런타임 오류 없음·시험 영상 해시 유지 확인. toolbar-1440.png/toolbar-1280.png는 격리된 합성 자막의 시험 화면이며1280px 화면을 육안 확인했습니다.

현재 서버의 정적 리소스를 새로 읽으면 적용되므로 http://127.0.0.1:8000에서 Ctrl+F5를 누르세요. 새 JS/CSS 응답이 실제 파일과 동일함을 확인했습니다. 서버/추론 재시작·패키지 설치·기존 데이터 수정·Git commit/push 없음.
