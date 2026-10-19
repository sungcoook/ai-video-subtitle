# 한국어 자막 검수 구현 — 2026-10-14

## 최신 기능: 저장한 수정의 선택적 사전 등록 (2026-10-15)

‘변경 저장’ 성공 후 현재 영상의 직전 저장본과 새 저장본을 비교해, 짧은 단어 교체/영문 약어를 포함하는 짧은 구절만 목록으로 제시합니다. 필요할 때만 기존 자막 패널 안에 작은 체크 목록이 나타나며 초기 선택은 모두 해제입니다. ‘선택 항목 추가’만 CSV 쓰기를 실행하고 ‘넘어가기’는 변경하지 않습니다. 항목 tooltip은 실제 저장 전후 문장을 보여줍니다. CSV 추가 오류는 자막 저장 성공과 분리합니다.

후보 추출은 사용자 수정의 단어 diff이며 Kiwi·외부 API·새 모델·유사 단어 예측을 사용하지 않습니다. 변경 없는 문구, 삽입/삭제만인 경우, 공백만 변경, 숫자/한 글자, 2,000자 초과 세그먼트, 길거나 모호한 문장 교체는 생략합니다. 간단한 공통 조사/어미를 제거해 타자마를→파자마를에서 타자마→파자마를 제안합니다. 조사 분리는 문자열 기반이므로 항상 완벽하지 않습니다. 같은 표현을 여러 교정어로 수정한 경우는 제외하며 후보 최대50개를 표시합니다. 모든 수정의 자동 학습이 아니고 최종 사용자가 선택해야 합니다.

실제 저장 revision과 이전 revision snapshot을 서버에서 읽어 후보를 다시 검증합니다. 기존 사전에 등록된 표현·올바른 표현, 기존 주황색 버튼으로 적용한 교정(공통 조사 제거 쌍 포함)은 제안하지 않습니다. 저장하지 않거나 취소한 편집은 등록하지 않습니다. 영상 변경·다시 편집·새 revision은 이전 확인 화면을 무효화합니다. API는 기존 workspace token/동일 출처 정책을 사용하고 임의의 저장 이력과 무관한 매핑은 거절합니다.

API: POST /api/videos/{job_id}/dictionary-candidates (revision, excluded_pairs), POST /api/videos/{job_id}/dictionary-register (revision, dictionary_version, pairs, excluded_pairs). CSV 파일 버전 해시를 확인하고 실제 선택된 저장 이력의 매핑만 허용합니다. 중복 등록 재시도는 added0으로 처리합니다. 서버 내부 검수/등록 lock을 공유하고, 임시 CSV 전체 검증→원본 백업→내용 해시 재확인→os.replace 순서로 저장합니다. 기존 행의 원본 bytes와 BOM을 보존해 뒤에 선택 행만 추가합니다. 오류 시 임시 파일을 정리합니다. 백업은 CSV 폴더의 backups/에 생성하며 기존 gitignore에 제외됩니다. 외부 편집기는 앱 lock을 공유하지 않으므로 Excel/VS Code에서 동시에 파일을 저장하지 않는 것이 좋습니다.

검증: 단위/API16개 통과(새 등록6+기존 검수10). 선택 전 무쓰기·선택 항목만 추가·백업·중복·기존 제안/조사 포함 제외·여러 교정어 충돌·가짜 요청·stale revision/CSV·쓰기 실패·등록 중 외부 변경 보존·자막과 CSV 분리 확인. 실제 Chrome 새 기능7그룹 통과: test_runs/dictionary-learning-browser-20261015-101636/report.json. 미선택/넘어가기/실패 후 재확인/선택 추가/다음 영상 검수/4다운로드/원본·시간/1280·1440·1800px 확인. 기존 Chrome12그룹도 통과: test_runs/dictionary-review-browser-20261015-101837/report.json. 운영 CSV 해시 불변 확인, 운영 자막/모델/영상에는 쓰지 않았습니다. 물리 Windows IME·긴 Whisper/MP4 테스트는 반복하지 않았습니다.

변경 파일: backend/app/dictionary_learning.py, term_dictionary.py, main.py; frontend/dictionary-learning.js, dictionary-learning.css, app.js, korean-review.js, index.html; tests/test_dictionary_learning.py, dictionary_learning_browser.py; README.md, KOREAN_REVIEW.md, DEVELOPMENT_STATUS.md. DB 스키마·Whisper·Store 저장/자막 변환·MP4·일괄 다운로드 코드는 변경하지 않았으며 추가 패키지 설치/Git commit·push 없음.

## 최신 운영 형식: incorrect,correct 두 열 (2026-10-15)

사용자 요청으로 CSV 순서를 잘못된 표현→올바른 표현으로 바꾸고 불필요한 reason 열을 제거했습니다. 사용자가 추가한 따페→카페 및 모비→로비의 사유를 포함한 기존 원본은 backups/korean_terms-before-two-columns-20261015-094743.csv에 그대로 보존했습니다. 기존 파일 마지막 행은 reason 셀이 없는 상태였으나 두 매핑 필드가 모두 있어 누락 없이 변환했습니다. 기존4매핑 전체 보존·UTF-8 BOM 및 새 헤더를 검증했습니다. 기존 JSON은 변경하지 않았습니다.

주황색 버튼은 `"기존단어" → "추천단어"`만 표시하며 사유·용어 확인 필요·적용 접미사를 제거했습니다. 클릭 가능 상태/툴팁/키보드·초안 변경·원문/위치 방어·저장/취소 동작은 유지합니다. 런타임 사전 구조/API 호환을 위한 빈 사유 필드는 내부에서만 유지하며 CSV 편집에는 필요하지 않습니다.

단위/API10개 및 Chrome12그룹 통과. 올바른 열 순서/누락·추가 열 오류, 쉼표·따옴표, 두 용어·버튼의 정확한 간단 문구, 클릭/Ctrl+Z/Enter/취소/저장·4형식·원본/시간, 무재시작 사전 갱신/오류 복구 포함. 결과 test_runs/dictionary-review-browser-20261015-094842/report.json. 기존 테스트의 JSON 이전 검증은 보관 JSON 매핑의 포함 여부를 검사해 이후 CSV에 사용자가 추가한 매핑을 허용하도록 수정했습니다.

변경: backend/app/term_dictionary.py, backend/dictionaries/korean_terms.csv, frontend/korean-review.js, 관련 테스트2개, README/DEPLOYMENT/KOREAN_REVIEW/DEVELOPMENT_STATUS. Whisper·자막 저장/변환·MP4·일괄 다운로드·기존 DB/영상/모델/JSON은 수정하지 않았습니다. 아래 3열 기록은 이전 이력입니다.

## 현재 운영: CSV 사전 전용 (2026-10-15)

Kiwi는 어제 제거된 상태를 유지합니다. 아래 Kiwi 개발 기록은 이력이며 현재는 Python csv/정규식으로 등록된 오인식 매핑만 찾습니다. 기존 API·클릭 초안 적용·저장/취소·네 탭 및 다운로드 코드는 그대로입니다.

기본 경로는 `backend/dictionaries/korean_terms.csv`, 인코딩은 UTF-8 BOM, 컬럼은 `correct,incorrect,reason`입니다. 오인식 하나당 한 행이며 사유가 비어 있어도 허용합니다. CSV를 strict 파싱하고 컬럼 수/순서·중복·충돌·동일 표현·1MiB/10,000행 제한을 검증합니다. 쉼표/따옴표/줄바꿈을 포함하는 셀도 표준 CSV 규칙으로 처리합니다. 매 요청에서 파일 내용을 읽고 해시 변경 시 기존 캐시를 비웁니다. 읽기 잠금·인코딩·형식 오류는 DomainError로 알리고 기존 편집·저장을 유지합니다. 실제 사용자 CSV 데이터를 오류 때 덮어쓰거나 JSON으로 몰래 대체하지 않습니다.

마이그레이션: 실제 JSON은 최상위 배열 3항목, 오인식 총3개입니다. 각각 CSV 3행으로 이전했으며 로비/모비의 빈 reason도 보존했습니다. CSV를 다시 읽어 모든 필드와 행이 원본의 펼친 목록과 일치함을 검증했습니다. 원본 JSON SHA-256 `ece40bf7b088a9f4dccd02a417e90d7c5bcc3d570bd873dddf4e086ed2ca73be` 보존. JSON은 삭제하지 않으며 현재 운영 사전으로 읽지 않습니다.

검증: `python -B -X utf8 -m unittest tests.test_korean_review -v` 10개 통과. 데이터 이전·BOM·빈 사유·여러 행·쉼표/따옴표/줄바꿈·잘못된 헤더/컬럼/인코딩·Excel 잠금 모의·수정 반영/오류 복구·Kiwi import 금지·원본/네 다운로드 유지 포함.

`python -B -X utf8 -m tests.korean_review_browser`: 실제 Chrome12그룹 통과. 기존 테스트의 잘못된 ‘정상 구간 무강조’ 선택자가 모든 구간을 검사하던 문제만 수정하여 재실행했습니다. 사전 표시/두 용어 클릭·키보드·Ctrl+Z·오래된 후보 방어·취소·저장·4탭/다운로드·시간/원본·CSV hot reload/오류·이모지/조합 이벤트를 검증했습니다. `test_runs/dictionary-review-browser-20261015-091629/report.json`. Excel 앱 직접 열기/저장은 미검증이며 표준 CSV 형식 왕복과 파일 접근 오류를 모의했습니다. 실제 물리 Windows IME·MP4/Whisper 장시간 테스트는 반복하지 않았습니다.

변경 파일: backend/app/term_dictionary.py, backend/dictionaries/korean_terms.csv, tests/test_korean_review.py, tests/korean_review_browser.py, README.md, DEPLOYMENT.md, KOREAN_REVIEW.md, DEVELOPMENT_STATUS.md. 기존 JSON·운영 SQLite·Whisper·영상·결과·모델·프론트엔드·저장/변환/다운로드 구현은 변경하지 않았습니다. 추가 설치/Git 이력 변경 없음. 이번 코드 버전 적용 후에는 CSV 내용 편집만으로 다음 요청에 반영됩니다. 이미 검수 완료한 화면은 수정 모드를 다시 열거나 문구를 편집해 새 요청을 발생시킵니다.

## 최신 변경: 명확한 공백 후보 및 사용자 클릭 적용

아래 초기 구현 기록은 이력입니다. 현재 후보 클릭은 **초안 교정 적용**이며 선택만 하는 동작은 변경됐습니다.

### 원인 재현

Kiwi 0.24.0 실제 출력: `해주십시오. → 해 주십시오.`, `도와줍니다. → 도와 줍니다.`. 이전 spacing_changes는 공백 삽입 오른쪽 한 글자를 original로 사용하고 suggestion에 공백+같은 글자를 넣었습니다. 따라서 `original='주', suggestion=' 주'` 또는 `'줍'/' 줍'`이 나왔습니다. 문자 비교에는 실제 공백 차이가 있어 통과하지만 시각적으로 같은 한 글자 제안처럼 보입니다. 이는 **백엔드 후보 범위를 한 글자로 축소한 설계와 UI 표현의 문제**이며 공백 경계 인덱스가 엉뚱한 곳으로 밀린 현상은 아니었습니다.

첫 회귀 테스트는 기존 함수의 suggestion.strip()==`주`로 실패했고 수정 후 `해주십시오. → 해 주십시오.`라는 어절 문구를 반환하여 통과했습니다. 실제 Kiwi에서도 단독 `주`, `줍`, 정상 `이 책을 주세요.`는 그대로입니다. 보조용언의 붙임 표기를 모델의 공백 선호만으로 확정 오류로 볼 수 없으므로 EC(어/아/여)+VX 경계의 공백 후보는 보수적으로 제외했습니다. 이는 모든 보조용언 표기를 교정하는 문법 규칙이 아니며 불확실한 후보를 줄이는 정책입니다. 이 필터로 일부 필요한 검토를 놓칠 수도 있습니다.

### 변경 내용

- 공백 원문/후보는 해당 어절 범위로 반환합니다. 삭제는 인접 두 어절을 포함합니다. 같은 범위의 공백 변경을 묶고 `spacing_edits`에 실제 공백 경계를 유지합니다. 다른 어절·문장·시간은 변경하지 않습니다. 고유명사/OOV/영문/숫자/명사 합성어 및 사전 매핑 구간 보호도 유지합니다.
- 서버와 UI에서 NFC 정규화, U+200B/U+2060/U+FEFF 제거, 공백 표현 표준화 후 동일한 후보를 제외합니다. 이는 비교용이며 원문 데이터는 정규화하거나 덮어쓰지 않습니다. 의미 있는 한 글자 `외→왜`는 유지합니다. 표시 original/suggestion과 실제 change 범위/내용이 일치해야 버튼을 만듭니다.
- 클릭 직전에 편집 모드, 현재 textarea, 전체 검수 당시 문구, draft, 원문 범위·교정 내용, IME 조합 상태 및 글자 수 제한을 확인합니다. 다른 문구이면 재검수하며 적용하지 않습니다. `change` 범위만 수정하고 기존 input 처리로 공통 draft·미저장 상태·파일/영상 미리보기를 갱신합니다. 저장 API는 호출하지 않습니다.
- 적용한 후보는 제거하고 겹치지 않는 다른 후보는 길이 차이만큼 UTF-16 위치를 보정해 유지합니다. 수정 범위와 겹치는 후보는 무효화해 재검수합니다. 별도 pending 집합으로 보정된 캐시가 있어도 재분석합니다. 직접 입력/Undo/IME는 기존 stale 표시 제거를 사용합니다.
- 후보에 ‘적용’, pointer/hover/active/focus 상태와 툴팁을 제공합니다. Enter/Space를 명시적으로 처리해 키보드로 적용합니다. 작은 안내에 초안 적용/저장 필요 피드백이 잠시 표시됩니다. 스크롤/크기 변경 때 같은 후보 버튼을 재생성하지 않아 포커스를 유지합니다.
- Chrome의 텍스트 삽입 명령으로 Undo 이력을 유지하고, 지원되지 않으면 setRangeText로 해당 범위만 적용합니다. [MDN의 execCommand 설명](https://developer.mozilla.org/en-US/docs/Web/API/Document/execCommand)처럼 이 명령은 deprecated이므로 현 대상 Chrome에서 Ctrl+Z를 직접 검증했습니다. 다른 브라우저의 fallback Undo, 탭 전환 후 DOM 재생성에 따른 Undo 보존은 보장하지 않습니다.

### 최종 검증

- 집중 단위/API14개 통과. 수정 전 실패/후 통과하는 한 글자 공백 표시 회귀, 동일/Unicode/invisible 후보의 서버 최종 차단, 정상 주/줍 및 보조용언, 실제 한 글자 오타, 경계/이모지/줄바꿈·원본 보존 포함.
- 실제 Chrome23그룹 통과: 클릭/Tab/Enter, native Ctrl+Z, 다른 후보 즉시 유지와 연속 위치 보정, 직접 수정 후 분리된 오래된 버튼의 방어, 저장 전 DB 미변경, 취소 복구, 저장된 TXT/SRT/VTT/SMI와 타임스탬프 일치, 기존 네 탭·JSON hot reload·오류·커서/조합 이벤트/스크롤·비교 검증. 결과 `test_runs/korean-review-browser-20261014-165741/report.json`.
- 예제 정상12문장 오탐0, 오류4문장 탐지4/4. 기존 완료 자막60개 읽기 전용: 후보9개(직전10개), 원문/제안 동일 후보0, DB 주파일 해시 동일. 정답 자료가 없으므로 후보9개를 실제 오류/오탐으로 판정하지 않았습니다. `test_runs/korean-review-accuracy-20261014-165719/report.json`. 실제 Windows 물리 IME는 별도 사용자 확인 필요.
- 미탐/오탐 한계: Kiwi는 음성·문맥을 확인하지 않으며 허용 표기와 전문용어를 완전하게 구분하지 못합니다. 미등록 오인식, 불명확한 표면형 오타, 보수적으로 제외한 공백 후보는 놓칩니다. 사전에 등록한 표현도 실제 문맥에서는 정상일 수 있어 클릭은 사용자의 판단에 따릅니다.

이번 변경 파일: backend/app/korean_review.py, frontend/korean-review.js, frontend/korean-review.css, tests/test_korean_review.py, tests/korean_review_browser.py, tests/korean_review_accuracy.py, README.md, KOREAN_REVIEW.md, DEVELOPMENT_STATUS.md. 사전 파일·Whisper·Store 저장/변환·시간 설정·MP4·batch API 변경 없음. 패키지/모델 설치·장시간 추론·Git commit/push 없음.

## 정확도 개선 및 용어 사전 추가

### 확인된 원인과 재현 범위

이전 코드의 띄어쓰기 탐지는 SequenceMatcher 공백 변경마다 좌우 글자를 포함해 표시하고, 국소 원문에 대한 제안으로 문장 전체를 반환했습니다. 이는 실제 변경되지 않는 인접 글자까지 칠하고 정확한 공백 위치를 숨겨 검토 가치를 낮춥니다. 서버에 동일 후보 제거의 최종 공통 검증이 없었고 UI도 original/suggestion 동일 여부를 확인하지 않았습니다. 동일 후보 응답을 넣으면 이전 UI가 표시하는 구조를 확인하고, 새 Chrome 회귀 테스트에서는 동일 후보 응답을 주입해 아무 강조도 나오지 않는 것을 검증했습니다.

다만 실제 Kiwi의 전체 `space()` 결과가 원문과 완전히 동일한데 이전 서버가 후보를 생성하는 현상은 정상 예제 및 현재 저장 자막 범위에서 재현되지 않았습니다. equal opcode를 건너뛰는 기존 조건이 있습니다. 사용자 사례의 구체적인 원문·후보가 없으므로 모든 보고된 오탐의 원인을 특정했다고 주장하지 않습니다. Kiwi가 문맥에 맞지 않는 공백을 제안할 수 있다는 한계도 남습니다.

### 개선 로직

- 공백을 제거한 동일 문자열의 **공백 경계**를 직접 매핑합니다. 반복된 한글에 대한 diff 정렬 의존성을 없앴습니다. 단어 경계에서 공백 1개가 추가/삭제되는 경우만 검토하며 선후행 공백, 탭·연속 공백 정규화는 제외합니다.
- 삽입은 공백 오른쪽 한 글자만 강조하고 `change`에 정확한 삽입 위치(길이0)를 담습니다. 삭제는 실제 공백만 강조합니다. tooltip과 후보 문구는 따옴표로 표현해 `"할" → " 할"` 차이와 공백 추가/삭제 사유를 확인할 수 있습니다.
- 서버 공통 반환 필터와 UI 필터가 동일 original/suggestion, 잘못된 범위, 현재 문구와 다른 원문, 실제 변경 없는 후보를 제거합니다. UTF-16 및 줄바꿈 offset을 유지합니다.
- 오타는 기존 2분석 합의·양수 typo_cost·확실한 표면형 매핑 조건을 유지하고 사유를 `오타 검토 필요`로 통일합니다. 낮은 점수나 OOV만으로 표시하지 않습니다.
- `backend/dictionaries/korean_terms.json`의 명시적 매핑은 `용어 확인 필요`로 표시합니다. `타자마 → 파자마`, `HR 디본관 → HRD 본관`을 초기 예제로 제공합니다. 사유와 제안의 출처를 UI에 표시하며 원문은 바꾸지 않습니다. 등록된 올바른 표현/오인식 매핑 구간은 Kiwi 후보와 겹치지 않게 보호합니다.
- 정확한 오인식 표현만 우선 탐지합니다. 일부 조사와 구두점 경계를 허용하고 `타자마켓`처럼 더 긴 별개 단어 속 부분 문자열은 제외합니다. 편집 거리 기반 유사 후보는 오탐 위험 때문에 **적용하지 않았습니다**. 필요 시 실제 사례를 확인하고 명시적 매핑을 늘립니다.
- 매 요청에서 1MiB 이하 파일을 읽어 SHA-256을 비교합니다. 사전이 바뀌면 검수 캐시를 비우며 파싱/정규식 재생성은 변경 때만 합니다. JSON/형식 오류는 구체적인 오류를 알리고 오래된 표시를 지웁니다. 편집은 유지됩니다. 파일 수정 후 다음 요청으로 재검수됩니다. 테스트용 경로는 `SUBTITLE_TERM_DICTIONARY`로 격리하고 기본은 프로젝트 backend/dictionaries입니다.

이는 Kiwi 형태소 분석 사용자 사전과 별개의 오인식 매핑 사전입니다. Kiwi.add_user_word를 동적으로 호출하지 않습니다. 하나의 Kiwi 객체와 CPU 작업 lock·요청 크기 제한을 유지하고 패키지/모델 설치나 외부 AI 호출은 없습니다.

### 정확도 검증

`tests.test_korean_review`: 11개 통과. 동일 원문/제안, 가시적 변경 없는 정규화 제외, 삽입·삭제 최소 범위, 두 명시적 용어 매핑, 정상 용어·약어/더 긴 단어 보호, hot reload·캐시 무효화·잘못된 JSON 복구·동일 매핑 거부, 기존 원본/다운로드 보존 검증을 포함합니다.

별도 라벨링된 소규모 예제: 정상10문장 → 오탐 문장0/후보0; 실제 오류로 정의한4문장 → 해당 사유 탐지4/4(띄어쓰기1·Kiwi 오타1·명시적 용어2). **일반적인 정확도 또는 운영 영상 정확도로 확장할 수 없는 회귀 예제**입니다.

기존 완료 자막60구간을 SQLite mode=ro로 읽어 검수: 검토 후보10개, space 원문과 동일27구간, 반환 후보의 원문/제안 동일0개. 정답이 없으므로 이10개를 실제 오류 또는 오탐으로 분류하지 않았습니다. DB 주파일 해시 동일, 자막 내용을 보고서에 복사하지 않았습니다. 결과 `test_runs/korean-review-accuracy-20261014-162238/report.json`.

Chrome은 새 격리 서버·복제 사전에서 19그룹 통과: 동일 후보 응답 제거, 두 용어·4탭, 서버 재시작 없는 사전 수정/삭제·캐시 갱신, JSON 오류 메시지/편집 유지·복구, 이모지 뒤 용어 위치, 여러 후보의 한국어 조합/커서, 올바른 표현 수동 수정/저장·후보 없음, 기존 저장/취소/비교/다운로드/스크롤 포함. 결과 `test_runs/korean-review-browser-20261014-162246/report.json` (이후 최종 보강 실행 결과는 개발 현황 참조).

변경: backend/app/korean_review.py, term_dictionary.py, main.py(사전 경로 주입), backend/dictionaries/korean_terms.json, frontend/korean-review.js, tests/test_korean_review.py, korean_review_browser.py, korean_review_accuracy.py, README.md, KOREAN_REVIEW.md, DEVELOPMENT_STATUS.md, DEPLOYMENT.md. Whisper·Store·자막 시간·변환·MP4·일괄 다운로드 코드는 변경하지 않았습니다.

## 범위와 근거

실제 설치 버전은 kiwipiepy 0.24.0 및 kiwipiepy_model 0.24.0입니다. [공식 GitHub](https://github.com/bab2min/kiwipiepy)와 설치된 API signature/docstring을 확인했습니다. 사용 API는 `Kiwi(num_workers=1, model_type='cong')`, `tokenize`, `space(reset_whitespace=False)`, `analyze(top_n=2, typos='basic', typo_cost_threshold=1.5)`, `join(return_positions=True)`입니다. 새로운 패키지나 데이터 다운로드 없이 현재 CoNg 데이터를 사용합니다.

이 기능은 범용 맞춤법 검사기가 아닙니다. 실제 띄어쓰기 제안과 근거 있는 일부 오타 후보만 표시하며 정답으로 단정하거나 원문을 바꾸지 않습니다. 단어 선택, 문맥 오류, 일반적인 모든 철자 오류는 다루지 않습니다. 예를 들어 정상적인 `개선되었습니다`가 형태소 재조합에서 `개선됐습니다`로 바뀌어도 오타 비용이 없으므로 강조하지 않습니다.

## 데이터 및 API

`POST /api/videos/{job_id}/review`는 기존 workspace 토큰·동일 출처 정책을 적용합니다. 요청은 저장 revision 및 현재 편집 중인 `{id,text}` 구간 목록입니다. 완료 상태·revision·구간 소속·중복 ID를 확인합니다. 최대 8구간, 구간당 1,000자, 요청당 총 2,000자이며 자막·이력·revision·다운로드 파일은 쓰지 않습니다. 서버는 lazy singleton Kiwi, 비차단 lock, 최대 128개 문구 캐시를 사용합니다. 다른 요청이 실행 중이면 429로 응답하며 클라이언트는 제한적으로 재시도합니다.

각 줄에서 공백을 제외한 문자열이 원문과 같은 `space()` 제안만 검토합니다. 변경 경계의 인접 글자 일부를 표시합니다. NNP·OOV·영문·숫자와 겹치는 범위, 명사끼리의 합성어 분할은 제외합니다. 오타는 실제 양수 `typo_cost`와 두 상위 분석의 동일 위치·동일 교정 표면형 합의가 필요합니다. 표면형 위치를 확실히 매핑할 수 없으면 표시하지 않습니다. 이는 오탐을 줄이는 정책이며 전문용어·인명 판별을 보장하지 않습니다. 서버 code point 인덱스를 UTF-16으로 변환해 이모지 뒤의 브라우저 위치도 맞춥니다.

## 편집 UI

기존 textarea를 유지하고 투명한 글자 레이어의 배경으로만 주황색을 칠합니다. 실제 글자·커서·한글 입력은 textarea가 담당하며 overlay는 pointer-events:none/aria-hidden입니다. 원문은 textContent로 렌더링하고 겹친 구간은 병합합니다. 글꼴·행간·패딩·너비를 맞추고 ResizeObserver 및 scroll 이벤트로 크기와 위치를 동기화합니다. 후보 버튼의 title에는 실제 Kiwi 제안이 표시되고 클릭은 원문 선택만 합니다.

입력·compositionstart 시 이전 표시를 지우며 입력을 덮어쓰거나 DOM 편집기를 다시 만들지 않습니다. 약 650ms debounce 후 미검수 문구만 순차 처리합니다. 응답 당시 영상/revision 세대와 문구가 일치하고 IME 조합 중이 아닐 때만 표시합니다. 탭 전환 시 같은 공통 세그먼트의 캐시를 복원합니다. 영상·revision 변경, 취소·저장·읽기 전용 전환은 이전 요청/표시를 무효화합니다. 긴 구간은 명시적인 수동 확인 안내를 남깁니다.

## 변경 범위

- backend/app/korean_review.py: 읽기 전용 Kiwi 서비스.
- backend/app/main.py: 제한된 요청 모델 및 검수 endpoint.
- backend/requirements.txt: 이미 설치된 두 Kiwi 패키지 pin.
- frontend/korean-review.js, korean-review.css: 비동기 검수·textarea overlay·후보 안내.
- frontend/app.js, index.html: 기존 수정/입력/화면 갱신에 최소 연결.
- tests/test_korean_review.py, tests/korean_review_browser.py: 실제 Kiwi 및 격리된 Chrome 검증.
- README.md, DEPLOYMENT.md, DEVELOPMENT_STATUS.md, 본 문서: 사용·오프라인 배포·검증 기록.

Whisper worker, Store 저장·변환 함수, 모델 설정, batch API, MP4 렌더링 코드는 변경하지 않습니다. 기존 영상·모델·result·운영 data·시험 결과를 삭제하거나 덮어쓰지 않습니다. 장시간 추론을 실행하지 않습니다.

## 테스트 결과

`python -B -X utf8 -m unittest tests.test_korean_review tests.test_four_formats -q`: 15개 통과(새 Kiwi 6개 + 기존 네 형식 집중 회귀 9개). 실제 Kiwi에서 정상 문장/기관명/정상 축약 미강조, 띄어쓰기 후보, `외→왜` 근거 있는 오타, 이모지/다중 줄 UTF-16 위치, 단일 검수 lock 및 API 요청 제한·원본 보존을 확인했습니다. 네 다운로드는 저장 데이터의 기존 변환 결과와 바이트 단위 일치합니다.

`python -B -X utf8 -m tests.korean_review_browser`: Chrome 13그룹 통과. 읽기 전용 표시 제외, 수정 시 실제 Kiwi 실행, 네 탭 공유, 조합 이벤트와 한국어 입력/커서 보존, 다중 줄 스크롤 동기화, 후보 툴팁/선택, 1280·1440·1800px 정렬, 저장/네 다운로드/AI 원본 비교, 두 영상 전환, 취소, HTTP 503에서도 편집 유지 확인. 결과: `test_runs/korean-review-browser-20261014-160132/report.json`; `spacing.png`, `editing.png`를 함께 보존합니다. 개발 과정의 실패한 테스트 폴더도 삭제하지 않았으며 최종 실행은 모두 통과했습니다.

## 사용자 확인

기존 실행 명령으로 서버를 실행한 뒤 http://127.0.0.1:8000 에서 완료 영상을 선택하고 **수정**을 누릅니다. 후보가 없는 문구는 주황색이 나오지 않는 것이 정상입니다. `업무를할수있습니다.` 및 `외 안 되나요?`는 별도 검증 문구입니다. 실제 자막을 수정했다면 저장 여부를 확인하고 네 형식의 파일 미리보기/다운로드를 비교합니다.

자동 Chrome 검증은 실제 Chromium textarea에서 한국어 Input.insertText와 composition 이벤트를 사용합니다. 물리 키보드의 Windows IME 조합과 실제 사용자의 장문 검수 품질은 별도 수동 확인이 필요합니다. 기존 짧은 검증 영상은 Chrome 미지원 코덱이므로 이 테스트만으로 영상 재생을 새롭게 검증했다고 주장하지 않습니다. 영상 재생·MP4·일괄 다운로드의 기존 구현은 유지하며 장시간 재검증하지 않습니다.
