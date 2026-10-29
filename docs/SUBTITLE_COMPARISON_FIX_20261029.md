# 자막 병합 후 원본 비교 수정

## 실제 원인과 데이터 흐름

- 이 화면은 React가 아닌 일반 JavaScript DOM으로 구성된다. React key/state 오류가 아니다.
- `SegmentEditor.merge()`는 새로운 `draft:` UUID와 양쪽 구간의 중복 없는 `source_ids`를 만든다. 분할은 새 UUID 두 개에 같은 출처를 보존한다. 초안 적용 때 sequence는 다시 매기며, 시각은 각 조작의 검증을 거친다.
- `Store.save()` → `normalize_structure()`는 출처가 불변 원본 구간 ID인지 검증하고 revision snapshot에 저장한다. `Store._result()`는 `original_segments`와 현재 `segments`를 별도로 반환한다. 원본 DB 행과 recognition 원문은 구조 편집으로 덮어쓰지 않는다.
- `showCompare()`는 구조 편집 결과에서 `SegmentEditor.compare()`로 분기한다. 기존 분기는 출처를 읽지 않고 두 전체 배열을 각각 한 셀에 넣었다. 비교가 한 거대한 행이 되면서 이후 자막의 대응 위치, 변경 건수, 이전/다음 변경 탐색이 사라졌다. 기존 코드의 명시적 전체 구성 비교 fallback이 문제였다.
- 수정 전 격리 Chrome 재현: 일반 문구 수정은 정상이나 두 자막 병합/실제 API 저장 후 기대 비교 행23개 대신1개였다. 자동 회귀 검사를 먼저 작성해 이 실패를 확인했다. 배열 길이 변경 자체가 데이터 손상을 일으킨 것은 아니다.

## 변경과 판단 근거

제품 변경은 `frontend/segment-editor.js`에 한정한다. `comparisonGroups()`가 원본/저장본을 `source_ids`로 연결해 연결 성분별 두 셀을 만든다. 병합은 여러 원본→한 저장본, 분할은 한 원본→여러 저장본, 복합 편집은 다대다 묶음으로 표현한다. 각 원본/저장 구간은 한 번만 표시한다. 직접 추가는 원본 없는 독립 묶음이며 삭제된 원본도 별도로 남긴다. 재생 시각과 배열 순번은 메타데이터이며 대응 키로 쓰지 않는다.

각 셀은 개별 구간 번호/시각/본문을 보존한다. 묶음 내 본문 diff를 개별 본문 길이에 맞춰 나누어 표시하므로 원문 줄바꿈·한글·보충 문자도 보존한다. DOM에는 textContent를 사용해 HTML을 실행하지 않는다. 시각만 바뀌어도 변경 묶음으로 탐색할 수 있다. 일반 텍스트 수정의 기존 비교 분기는 유지한다. 구조 편집 초안이 아닌 마지막 저장 snapshot을 사용하며 비교 전환은 편집 상태를 변경하지 않는다.

DB migration, API 계약, 저장 revision 형식, 병합/분할/시간 수정, IME와 비동기 저장 처리, 디자인/CSS를 변경하지 않는다. 이전 작업의 미커밋 작업 기록 관리 변경은 이번 수정에 포함하지 않는다. 운영 DB/사용자 영상에 대한 쓰기·추론·재저장은 수행하지 않는다. 정적 JavaScript 변경이므로 서버 재시작 없이 새로고침으로 적용한다.

## 검증 기준과 재현

격리 합성60초 영상·24개 자막, 실제 저장 API/SQLite, Chrome headless·Playwright, DPR1. 일반 수정→저장→비교, 두 개 병합, 네 개 연속 병합, 분할, 시간 수정, 병합/분할 혼합, 반복 전환, 저장 후 재편집/새로고침을 검사한다. 원본 ID/시각/본문 및 recognition 원문 일치, 각 배열의 모든 구간을 중복 없이 표시, 출처 연결 일치, 출력 본문/밀리초 시각 보존, 두 셀 구조/가로 overflow 없음, 변경 탐색을 판정 기준으로 둔다. 추가로 출처 없는 자막·HTML처럼 보이는 문구/emoji를 확인한다. 양 테마·1440×900/390×900 반복 비교 화면을 캡처한다.

실행 명령(프로젝트 Python 환경/Node Playwright 모듈 경로 지정):

```
node <playwright/cli.js> test --config=bangul-subtitle-windows/tests/compare.playwright.config.cjs
node <playwright/cli.js> test editor-density.spec.cjs web_design.spec.cjs --config=bangul-subtitle-windows/tests/playwright.config.cjs
```

최종 관측: 새 비교 회귀1개 runner 통과(12개 비교/추가 조건, 요청8개 시나리오 포함, JS 예외0), 기존 편집74개·검토/메뉴56개 단언의2개 runner 통과. Chrome156.0.8078.48·Playwright1.62.1이다. 기존 Git HEAD fce1433에 이번 JavaScript/새 비교 테스트만 적용한 별도 격리 복사본에서도12조건이 통과했다(12.9초). 이는 미커밋 작업 기록 기능에 의존하지 않음을 확인한다. 기존 검토 fixture의 review503/합성 waveform422 응답은 해당 검사 보고서에 남아 있으며 전체 HTTP 오류가0이었다고 주장하지 않는다. JS 구문 검사도 통과했다.

추가 조건에서 직접 추가 구간과 원본 시작이 같은 경우의 묶음 정렬 기대값이 실패해, 저장본 시각을 우선하도록 보완한 뒤 비교/편집/검토 전체 관련 검사를 다시 실행해 모두 종료 코드0을 확인했다. 실행 산출물은 무시된 `.state/compare-structure/`의 report.json/합성 캡처이며 사용자 데이터가 아니다. 운영 DB를 사용한 병합/저장은 실행하지 않았다.

## 범위와 한계

출처는 구간 단위이므로 이미 병합된 자막을 다시 분할한 경우 어느 글자가 어느 원본에서 왔는지 추측하지 않고 연결된 원본 전체와 분할 저장본을 같은 묶음으로 보인다. 단어 수준 출처를 새로 저장하지 않는다. 큰 묶음의 문구 diff에는 기존250,000 곱 한도의 fallback을 사용한다. 100,000구간 규모 성능·물리 IME·보조기기·Linux/Chrome94 실기는 이번 검사 범위가 아니다. 기존 사용자 데이터의 의미 품질을 합성 검사로 보증하지 않는다.
