# 실행·일시중지 버튼 상태 일관성

## 확인한 불일치와 수정

이 UI는 React가 아닌 DOM 기반 JavaScript다. app.js의 updateControls/updateGenerationControls가 기존 상태를 읽고, CSS는 primary 클래스와 native disabled를 사용한다.

1. start에는 고정 primary가 있지만 generation-control에는 없어, running에서 실제 사용 가능한 일시중지가 보조 버튼으로 보였다. 기존 disabled 판정이 끝난 뒤 `running && !button.disabled`에만 primary를 부여한다. 버튼 가용 조건을 별도로 재구현하지 않는다.
2. stop API가 stop_requested를 반환해도 ‘일시중지되었습니다’라고 알렸다. 이 경우에는 요청 접수/현재 단계 정리 후 중지를 안내하고 버튼을 ‘일시중지 중’으로 표시한다. 서버 상세 안내가 없는 경우의 fallback도 요청 중 의미를 유지한다. stopped 응답은 중지 완료, 중지 요청과 완료가 경합한 terminal 응답은 이미 종료됐다고 안내한다.
3. 요청 시작/실패 시 updateControls는 실행 버튼을 즉시 갱신하지만 영상 선택/재시도 버튼은 renderQueue가 다시 실행될 때까지 이전 disabled 값을 유지했다. 클릭 핸들러의 busy 가드는 있으나 화면에서는 계속 사용할 수 있어 보였다. 기존 두 disabled 식을 updateQueueControls로 옮겨 두 경로에서 재사용한다. 클릭/API/예외 처리의 동작은 변경하지 않는다.
4. sidebar primary의 높은 specificity hover가 공통 pressed 스타일을 덮을 수 있었다. 같은 공용 selector 수준의 active 규칙을 추가해 기존 sidebar-action-active 토큰을 사용한다. 새로운 팔레트나 토큰을 만들지 않는다.

## 상태표

시작 버튼 글자는 `시작`이고 stopped에서만 `재시작`이다. stopped·reset_failed의 보조 버튼은 `작업 중단`(진행 중 `중단 중`, 원 안 빨간 네모 아이콘)이다(2026-11-01 사용자 지시). 아래 표는 버튼의 사용 가능 여부와 동작만 다룬다.

| 상태 | 시작/재시작 | 일시중지/초기화 |
|---|---|---|
| 업로드 전 | disabled | disabled |
| 업로드 후 draft | 기존 모델·worker·분할 설정이 유효하면 primary | disabled |
| running | disabled | checkpoint_control 지원/요청 중 아님이면 primary |
| 요청 전송 중 busy | 기존 조건대로 disabled | disabled·primary 해제 |
| stop_requested | disabled·일시중지 처리 중 | disabled·일시중지 중 |
| stopped | 기존 worker/지원 조건에 따라 primary(재시작 동작) | 기존 reset 지원 시 보조 `작업 중단`(초기화 동작) |
| resetting/reset_failed | disabled | 기존 초기화 중 disabled/실패 재시도 보조 행동 |
| completed/failed/partial/interrupted | 기존 새 작업 정책 유지 | disabled |
| 시작/중지/재시도 API 실패 | 원래 상태에 따라 복구 | 원래 상태에 따라 복구 |

백엔드 request_stop은 running 작업에서 중지 요청을 받으며 추론/목차/요약이 안전한 지점에서 정리된 뒤 stopped가 된다. 실행 중 단계별 임의 금지 조건을 UI에 추가하지 않는다. native 추론 내부에서 즉시 중단된다고 보장하지 않는다. worker 장애가 있어도 기존 중지 요청은 가능하므로 시작의 worker 가용 조건을 일시중지에 복제하지 않는다. stopped의 ‘재시작’은 기존 체크포인트 재개이며, 필요한 경우 기존 처음부터 재처리 확인을 그대로 거친다.

primary는 현재 주요 행동이고 disabled는 사용 불가다. 사용 가능한 수정/원본 비교/초기화/취소 등의 보조 버튼을 모두 파란 채움으로 바꾸지 않는다. 라이트 사이드바는 기존 투명 action 면이 파란 부모 면 위에 합성되며 다크 action 면은#1965D3다. 양 모드 모두 각 모드의 시작과 일시중지가 동일한 실제 계산 스타일을 사용한다.

## 관련 UI 점검 범위

| 영역 | 확인한 소스/상태 | 판단 |
|---|---|---|
| 업로드/모델/분할 | updateControls·updateModelControls, drop-zone aria-disabled와 이벤트 가드 | 기존 잠금과 선택 상태 유지. 선택 색은 사용 가능 여부와 별도 의미 |
| 영상 선택/재시도 | renderQueue와 busy 가드 | 이번 즉시 갱신 보정 대상 |
| 수정/저장/비교/내보내기 | ready/blocked/dirty, 다운로드 메뉴 닫힘, 공용 disabled CSS | 기존 주요/보조 위계와 native disabled 유지 |
| 일괄 다운로드 | batch-download의 planning/available/downloading | 기존 요청 중 잠금·버전 확인 유지 |
| 목차/요약 | analysis/whole-summary의 loading/busy/resource/완료 조건 | 사용 가능·생성 중·완료를 별도로 표현하는 기존 규칙 유지 |
| 테마·서버 종료 | role switch/aria-checked, 요청 중 잠금/실패 복구 | 기존 기능 유지 |
| hover/focus/pressed/disabled | 공용 토큰·키보드 outline·native disabled | 실행 primary의 pressed 충돌만 보정 |

별도 개선 후보는 비활성 사유 안내를 각 버튼의 accessible description으로 공통화하는 일과 연결 단절/재연결 시 각 서비스별 조작 정책의 추가 점검이다. 이번 점검에서 해당 기능의 실패를 재현했다는 뜻은 아니며 기능 확대/대규모 구조 변경은 하지 않는다. 이전 미커밋 작업 기록 관리 기능은 이번 변경에 포함하지 않는다.

## 검증과 한계

격리 합성60초 영상·실제 업로드/시작/중지/재시작 API·SQLite·SSE를 사용한다. 테스트 서버만 모델 준비 판정과 큐 실행을 대체하고 실제 모델은 로드하지 않는다. QA 단계 전환은 합성 DB에서만 발생한다. 양 테마36개 상태 관측: 업로드 전/후, 시작 실패 복구, queued/processing, 처리 도중 테마 전환, 중지 요청 전송 지연, stop_requested, stopped, 재시작, 중지 API 실패, 미지원/지원 복구, 완료, 실패다. queued의 즉시 중지/재시작·중지와 완료 경합·중지 안내 누락 fallback도 확인한다. 중지·재시도 요청 중 영상 선택/재시도 즉시 비활성 및 실패 복구, 키보드 focus-visible·hover·pressed, 실제 시작/중지 버튼 계산 색/경계/글자 일치도 검사한다. 신규1개 runner 종료 코드0·JS 예외0을 확인했다.

기존 사이드바103·테마/기하204·검토/메뉴56, 총363개 단언의3개 browser runner 통과. 체크포인트 재시작12·영상별 처리/중지/재개10개 Python 회귀 통과. 영상별 흐름 검사 중 의도한 OSError 오류 주입 로그가 있으며 테스트 실패가 아니다. 기존 브라우저 fixture의 review503/합성 waveform422는 해당 보고서에 남아 있으므로 모든 HTTP 응답 성공으로 보고하지 않는다. 구문 검사 통과. 실제 사용자 데이터에 쓰지 않으며 서버 재시작 없이 정적 새로고침으로 적용한다.

```
node <playwright/cli.js> test --config=bangul-subtitle-windows/tests/generation-state.playwright.config.cjs
node <playwright/cli.js> test light-sidebar.spec.cjs theme-polish.spec.cjs web_design.spec.cjs --config=bangul-subtitle-windows/tests/playwright.config.cjs
python -B -m unittest discover -s tests -p test_checkpoint_routes.py
python -B -m unittest discover -s tests -p test_video_workflow.py
```

스테이징한 제품/테스트 소스만 Git tree에서 추출한 별도 복사본에서도36조건·JS 예외0·runner 종료 코드0(13.3초)을 확인했다. 기존 미커밋 작업 기록 기능에 의존하지 않는다. 커밋 대상 배포 자산191개의 체크섬도 스테이징한 바이트를 기준으로 모두 일치했다. 현재 실행 앱이 새 JavaScript/CSS를 제공하는 것을 읽기 전용 HTTP로 확인했다.

Chrome156.0.8078.48·Playwright1.62.1·DPR1/100%·주 시나리오1440×900, 기존 회귀390/1024/1440 등을 사용한다. 산출물은 무시된 앱 `.state/generation-state/`의 report.json/합성 캡처다. 실제 모델 실행 시의 일시중지 지연·Linux/Chrome94·보조기기 실기는 이번 검사 범위 밖이다. 추론 실행·체크포인트·저장·완료 API/백엔드·레이아웃·토큰 값은 변경하지 않는다.
