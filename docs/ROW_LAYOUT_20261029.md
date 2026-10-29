# 헤더 문구와 자막 선택 영역 정리

## 요구와 현재 구현

사용자 확정 문구는 `AI 기반 생성 프로그램 (디지털러닝센터 제작)`이다. 기존 제작 span과10px 별도 스타일을 제거해 하나의 텍스트로 표시한다. 기존 설명의12px·보조색·400 굵기(420px 이하11px), 로고·제품명·64px 헤더·우측 조작을 유지한다. keep-all/break-word로 좁은 화면에서 제작 기관명을 중간에서 임의 분할하는 현상을 줄인다.

기존 CSS 적용 순서는 style → typography/header → subtitle-workspace → video-review → workspace-shell이다. box-sizing은 border-box이며 results는 flex column/overflow hidden, subtitle-body만 flex1/min-height0/overflow auto와 stable scrollbar-gutter를 가진다. 기존 본체의20/16/12px 패딩 안에서 행의 좌우 패딩은0이었다. 따라서 번호 열은 행 강조선에 붙고 배경은 양쪽 패딩만큼 좁아졌다. video-review의 선택행 마지막 자식 전용8px 우측 패딩은 본문 너비까지 선택 상태에 따라 바꿨다.

workspace-shell에 `--subtitle-gutter`로 기존 본체 가로 여백을 정의하고, 개별 segment 행만 같은 음수 margin으로 확장한다. block의 auto width 계산으로 목록 배경은 scrollbar를 제외한 clientWidth를 채운다. 모든 행에 동일한 gutter 패딩을 주어 번호/시간/본문의 기존 절대 시작 위치와 열/gap은 보존한다. 선택행 전용8px 패딩을 제거한다. 선택선·번호 사이 내부 간격은12~20px이며 선택선은 기존1px inset shadow이므로 border 폭에 따른 행 이동도 없다. 전역 overflow·스크롤바·선택 배경/선 색상 토큰·편집/저장/추론 코드는 변경하지 않는다. 목록 컨테이너 자체는 확장하지 않으므로 편집 도구·공백 추가·목차 제목·빈 화면·요약/목차 카드는 본체 패딩을 유지한다.

## 측정과 판정 기준

격리 합성60초 영상/24구간(긴 한글·명시적 여러 줄 포함), Chrome156.0.8078.48·Playwright1.62.1·DPR1·100%, 라이트/다크,1440×900·1024×768·390×844·320×844, 읽기/편집, 첫 행·긴17번·여러 줄18번을 스크롤한48조건이다. 변경 전과 후 동일 조건으로 기하/색을 측정하고 캡처한다. 기준은 헤더 잘림/겹침 없음, 행 너비=scrollport clientWidth, 번호 내부 간격12px 이상, 선택/비선택 동일 열/패딩/너비, 본문 우측 여백 동일, 가로 overflow 없음, 기존 선택색/선 보존이다.

| 뷰포트 폭 | 기존 선택 배경 폭 | 변경 후 폭 | 번호 열 앞 여백 |
|---:|---:|---:|---:|
|1440|952px|992px|20px|
|1024|628px|660px|16px|
|390|330px|354px|12px|
|320|260px|284px|12px|

양 테마에서 선택 배경은 기존 라이트#E5F0FF/다크#1B2F47, 강조선은#1464D6/#3F80E5의1px inset을 그대로 유지한다. 색상 토큰 파일은 수정하지 않는다. 새 row-layout.spec.cjs와 전용 Playwright config로 위 기준을 자동 검사한다. 변경 전 측정 모드는 BANGUL_MEASURE_ONLY=1로 실행한다. 산출물은 무시된 앱 `.state/row-layout/{before,after}/report.json`과 합성 캡처에 남긴다.

최종 관측: 신규48조건의1개 runner 통과, 기존 편집74·사이드바103·테마/기하204·검토/메뉴56, 합계437개 단언의4개 runner 통과다. 목록 전체 대신 개별 행만 확장하도록 범위를 좁힌 뒤 신규48조건과 편집/테마/검토3개 runner를 다시 실행해 모두 종료 코드0을 확인했다. JS 예외0이며 양 테마의 기하 동일성·동적 창 크기 변경·초안/커서/합성 IME 보존도 기존 검사로 확인했다. 기존 검토 fixture의 review503/합성 waveform422는 검사 보고서에 기록되어 있으며 모든 HTTP 응답이 정상이었다고 주장하지 않는다. 운영 DB·영상·결과 파일에는 쓰지 않으며 정적 새로고침으로 적용한다. Linux/Chrome94 실기·물리 IME·보조기기는 이번 검사 범위 밖이다.

```
node <playwright/cli.js> test --config=bangul-subtitle-windows/tests/row-layout.playwright.config.cjs
node <playwright/cli.js> test editor-density.spec.cjs light-sidebar.spec.cjs theme-polish.spec.cjs web_design.spec.cjs --config=bangul-subtitle-windows/tests/playwright.config.cjs
```
