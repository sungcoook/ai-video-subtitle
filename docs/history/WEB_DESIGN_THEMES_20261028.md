# 2026-10-28 테마 전환 구현의 검증 기록

이 보고서의 차콜 시안·팔레트·점수는 당시 관측이다. 현재 시각 사양은 [뉴트럴 블랙·블루](NEUTRAL_BLACK_BLUE_20261029.md)와 [DESIGN](../../DESIGN.md)을 따른다. 이 기록의 옛 색상을 현재 토큰으로 사용하지 않는다.

기준일:2026-10-28 Asia/Seoul. **사용자 확정:** 기존 라이트 보존, 헤더 우측 태양/달 수동 전환, 선택 저장, 보기 버튼 발견성 개선, 실제 파형/기능/작업 상태 보존. **구현:** 아래 Windows 브라우저 검증 범위. Linux 이식 완료 또는 사용자 품질 평가 완료를 뜻하지 않는다.

## 기준·선택·개선

현재 Git 루트와 공식 앱/실행본을 재확인했다. 기준994c4b87bfb0c3645db708d93d57e4d17cd844ff는 origin/main과 같고, 명세177개가 양쪽에서 일치했다. 개인 메모 waterstt_study.txt만 미추적이며 제외했다. `ui-before-light-dark-20261028-994c4b8` 태그를 원격에 푸시하고 SHA 일치를 확인한 후 `codex/light-dark-theme`에서 작업했다.

같은 합성 데이터와 배치로①현재 강한 파랑/차콜②명도·채도를 보정한 파랑/차콜③보정 파랑 면적을 줄인 중성 조작을 렌더링했다. **시각 판단:**②balanced-blue 채택.①은 선택 영상·모델이 본문보다 두드러지고③은 선택 상태가 일반 조작과 가까웠다. 다크 바탕#11151B·읽기#20262E·도구#262E38와 행동#3567AD로 검토 내용과 주요 행동의 위계를 유지한다. 라이트의 기존 모든 변수값은 불변이다.

| 위치/상태 | Before | After | 이유·실제 확인 |
|---|---|---|---|
| 보기 버튼 기본 | 투명한 개별 면/경계, 화살표만 있음 | 아이콘·한국어 이름·표면·경계, 펼침 청색 경계 | 호버 전 발견성 개선. 양쪽 펼침/비활성/초점·긴 파일명 확인 |
| 다크 시안 편집 안내 | 고정 밝은 크림색 | 어두운 앰버 역할색 | 자막보다 튀는 띠 제거. 실제 편집 캡처/대비 확인 |
| 첫 구현 토스트 | 밝은 강조 글자색을 채움으로도 사용 | 일반/오류 알림 전용 어두운 채움 | 밝은 문구 대비 확보. 두 번째 실제 캡처/대비 확인 |
| 메뉴·네이티브 표면 | 일부 고정 흰색 | 소유 CSS에서 역할 변수 연결 | 인코딩 select·사전 목록·교정 mark·모달 차폐 확인 |
| 저장소 차단 | 기존 앱의 초기화/기록 복원이 예외에 취약 | 공통 안전 facade·세션 메모리 | 읽기/쓰기/전체 차단에서도 앱 사용·전환 확인 |

최소 두 차례 실제 캡처→이미지 확인→독립 검토→수정을 수행했다. 시안→첫 구현에서 밝은 교정 띠·표면을 수정했고, 첫 구현→두 번째에서 토스트·별도 구간 편집 차폐·저장 실패 세션 정합성을 보완했다. 같은 이미지만 다시 만든 것을 개선으로 계산하지 않았다.

## 전환·저장·기능 계약

`bangul-ui-theme`의 light/dark만 사용한다. 첫 방문·잘못된 값·읽기 실패는 light. 저장 light/dark는 새로고침·재방문에 복원한다. 저장 실패는 현재 페이지의 선택을 세션 메모리에 유지하고 앱을 계속 사용한다. 저장 범위는 해당 브라우저의 origin(프로토콜·호스트·포트)이다. 다른 주소/브라우저/저장 데이터 삭제 후에는 별도 설정이다. 서버 API/DB에는 테마를 저장하지 않으며 OS 감지나 세 번째 상태가 없다.

기존 CSP는 script-src 'self'이며 스타일 nonce만 제공한다. 인라인 스크립트를 만들거나 CSP를 완화하지 않고 base 뒤·첫 CSS 앞의 classic blocking theme.js로 초기화한다. 저장 선택 판정과 클릭은 같은 normalize/apply를 사용한다. 초기 로드 전환 애니메이션은 없고 클릭 때만 한정한 큰 표면에140ms 색 전환을 적용한다.

루트 속성·aria-pressed·title만 갱신한다. 페이지 새로고침·자막/목록 렌더·플레이어 sync·API·모델을 호출하지 않는다. 클릭 전파를 멈춰 기존 바깥 클릭 닫기가 열린 메뉴를 닫지 않게 한다. 안정적인 이름 `다크 모드`, 현재 태양/달, 다음 동작 title, 버튼 초점 유지, Enter/Space를 확인했다.

Small/Medium/Large·기본turbo, 영상별 결과/소유 관계, 순차 처리/재시도, 저장본/초안/충돌/갱신 판정, 출력 형식은 유지한다. 파형 JS/CSS·분석/전체 요약 JS·서버 코드는 기준과 동일하다. 테마 작업을 위해 새 추론이나 사용자 데이터 조작을 실행하지 않았다.

## 실제 도구·자료 사용

| 자료/도구 | 산출물·적용 | 제한 |
|---|---|---|
| Emil skills / Apple design | 기존 로컬 고정 커밋2d228630…·MIT. 버튼 반응·모서리·상태·짧은 색 전환과 reduced-motion | 새 라이브러리 런타임 없음 |
| Impeccable | d34c87e1…·Apache2, 엔진0.1.18. 기존 제품 문맥·Operate·craft-floor, 독립 A/B 검토·detector | native overlay 미주입. source detector를 live 접근성 인증으로 사용하지 않음 |
| Taste skill | 12af471f…·MIT. 기존 앱/실제 파형 보존·캡처 비교·실제 inspector --app | 라이트 검사 FAIL0/WARN7. 고정 작은 글자, 합성2행의 빈 공간, 지정 청색 면적, 모바일 기존 여백은 문맥별 보류 |
| Material Kit | 54cdbf81…·MIT. 입력/버튼/표면/상태의 일관된 역할 참고 | Bootstrap·전체 테마·코드/브랜드 자산을 복사하지 않음 |
| Playwright Test | 고정1.62.1·Chrome156.0.8078.48, 합성 격리 DB/영상 | 모델 추론·운영 DB 검증과 구별 |
| Playwright MCP | 설치0.0.83 재사용.25개 tools handshake, 실제 navigate/테마·요약·목차 click/상태 snapshot/close | MCP 호출 오류0. no-audio fixture의 예상 HTTP422 console은 제품 JS 오류와 구별 |
| Figma | 인증 Starter/Full·기존 파일 NNtuBotB3QqGwQzRYZytec, 이번 세션 생성 후 파일/폰트 읽기 시도 | Starter MCP 호출 한도 거부. 이번 라이트/다크 프레임·폰트 일치를 만들거나 확인했다고 보고하지 않음 |

[Figma 기존 파일](https://www.figma.com/design/NNtuBotB3QqGwQzRYZytec)은 이번 디자인 산출물이 아니다. 이전 프레임의 Noto Sans KR 대체도 실제 웹 Pretendard와 일치한 것으로 취급하지 않는다. [현재 토큰](validation/UI_THEME_TOKENS_20261028.json)과 실제 브라우저가 최종 기준이다.

[지정 토글 글](https://leego.tistory.com/entry/React-%EB%8B%A4%ED%81%AC%EB%AA%A8%EB%93%9C-%EC%A0%81%EC%9A%A9%ED%95%98%EA%B8%B0-with-Styled-component-Context-API)의 실제 이미지2개를 별도 브라우저에서 로드하고 직접 확인했다. 태양/달의 간결한 아이콘 형태와 상태 전환만 반영했고 React 등을 추가하지 않았다. 검색 도구의 오래된 이미지 링크 실패와 실제 브라우저 성공을 구분했다.

[토스 컬러 시스템](https://toss.tech/article/43385)의 테마별 명도 보정·역할 구분, [디자인 시스템 사례](https://toss.tech/article/toss-design-system)의 공통 상태 구성, [Linear](https://linear.app/now/behind-the-latest-design-refresh)·[Spectrum](https://spectrum.adobe.com/foundations/composition/attention-hierarchy)의 행동 위계를 반영했다. 토스 전용 자산·글꼴·화면은 복제하지 않았다.

[비젠소프트](https://www.vizensoft.com/about/itinsight/read?no=816)·[이랜서](https://www.elancer.co.kr/blog/detail/293)는 표면 단계·수동 전환·저장·검증 관점을 검토했다. 자동 OS 감지는 사용자 확정 light 기본값보다 우선하지 않는다. [지정 네이버 글](https://m.blog.naver.com/designer-jw/222877616035)은 접근 실패로 본문 미확인이다. 내용 추정·접근 제한 우회는 하지 않았다.

기술 판정은 [W3C 버튼 패턴](https://www.w3.org/WAI/ARIA/apg/patterns/button/), [텍스트 대비](https://www.w3.org/WAI/WCAG22/Understanding/contrast-minimum.html), [MDN 저장소](https://developer.mozilla.org/en-US/docs/Web/API/Window/localStorage)·[color-scheme](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/color-scheme)을 확인했다. 비활성/장식/로고 적용 예외와 일반 글자4.5:1·큰 글자3:1을 구분했다.

## 독립 검토

- visual_review: 후보·두 차례 실제 이미지 확인. balanced 선택, 교정 안내/토스트 개선 채택, 최종 시각 차단 결함0. 작은 모델 별표 변경 제안은 확정 순빨강 요구 때문에 보류했다.
- theme_function_review: 메뉴 바깥 클릭·Storage 차단 위험을 사전 발견해 처리. Map 초안을 JSON.stringify하면 '{}'인 검사 결함과 없는 dirty 속성을 지적해 entries/dirty()로 고쳤다. 저장 실패 삭제 tombstone·양쪽 닫기/초점 검사를 추가했다. 최종 보고서94개 중 앞선92개 및 코드 검토 기준 차단0; 마지막 차이 mark2개는 주 에이전트 추가 확인이다.
- evidence_review: CSP·nonce·경로·DOM ID·라이트 토큰·원본 파형 불변 검토, A 결과와 격리한 detector B1회.5건은 기존10px 보조 글자1·숨겨진 모달을 카드로 분류3·라이트 메뉴 그림자 dark-glow1이다. 실제 위치/문맥별 분류를 남겼고 새로운 필수 수정 결함0. 초기에 라이트 disabled 변경을 잘못 지적한 것은 실제994 비교 후 철회했다.

질문 생략: 기본 모드·위치·형태·저장·디자인 재량이 사용자 지침에 확정됐고 추가 사용자 결정이 필요하지 않았다.

## 검증 결과와 재현

**총356개 브라우저 확인 항목 + Node5개 통과.**356개는 독립 테스트 케이스 수가 아니라 시나리오 내부 확인 항목 수다.

| 검사 | 결과 |
|---|---|
| 기존 Playwright 화면/동작 | 56확인 통과 |
| 신규 테마 Playwright | 94확인 통과. 첫 방문·유효/오류 값·OS 무관·읽기/쓰기/전체 차단·새로고침·재방문·21회 클릭 |
| 기존 CDP 읽기/편집/실제 다운로드 | 69확인 통과. TXT/SRT/VTT/SMI UTF8·CP949·저장본 내용 |
| 기존 요약/목차 | 81확인 통과 |
| 실제 AAC 파형 | 56확인 통과. 실제 복잡 진폭·색·52px·확정 진행·투명 주변 |
| Node 값/시간 계산 | 5통과 |
| 라이트 보존 | 기존 변수 변경0, 보호한14영역×4크기=56좌표/크기 차이0px. 헤더 새 버튼·보기 그룹은 허용 범위로 제외 |
| 밀도 | 양쪽1440/1366/1024/390에서 완전 자막14/11/7/8개, 본문634/510/310/604px. 기준과 동일 |
| 양쪽 활성 글자 대비 | 읽기9크기×2 + overview/edit/menu/실제diff/tooltip/일반·오류toast7상태×2=32조건 결함0. 별도 라이트16조건도0 |
| 경계/낮은 높이 | 759/761·1200/1201·1024×480, 긴 파일명, 초점·메뉴 범위. 양쪽 가로 넘침0 |
| 편집·재생 | 같은 textarea/초안Map/dirty/선택/합성composing, 같은 video/src·시간 증가·재로딩 이벤트0 |
| 패널·메뉴·파형 | 양 닫기 순서 읽기 위치/초점 복귀, 열린3종 메뉴 보존, 파형 노드/진행 불변·재요청0 |
| 네트워크·안정성 | 테마 전환의 추가 결과/쓰기 요청0, JS/실패 자산/CSP console 오류0. 기존 예상 API503/422는 별도 |
| 하위 경로 | /subtitle/ base·theme.js asset·API·다크 새로고침 복원 정상 |

초기 테마는 script 직후·DOMContentLoaded·첫 RAF 모두 같은 값인 것을 검증했다. 첫 화면의 물리 디스플레이 촬영을 했다는 뜻은 아니다. 요청 없는 전환 검사는 입력650ms 교정 debounce가 끝난 뒤1100ms를 기다려 관찰했다. 초기 실패를 API 예외로 숨기지 않았다. UI 검사 두 번은 완료 작업에서 숨겨진 업로드 선택기를 클릭하려는 검사 오류로 timeout, 수정 뒤 정상 완료했다.

재현: 준비된 Python을 BANGUL_TEST_PYTHON, 고정 Playwright1.62.1을 NODE_PATH에 지정하고 `playwright test --config tests/playwright.config.cjs` 실행. 기존 Python runners는 tests/run_review_browser.py·run_analysis_browser.py·run_waveform_browser.py, Node는 `node --test tests/test_frontend_values.cjs tests/test_waveform_timing.cjs`다. 격리 임시 폴더·동적 포트·합성 입력을 사용하고 운영 영상·DB와 실모델은 사용하지 않는다.

원본 로컬 산출물은 실행본 .state/light-dark/{baseline,concepts,pass1,pass2,theme-regression,detector-b,taste}, color-checks.json·mcp-results.json·prefix-and-zoom.json·toggle-reference.png다. Git에 올리는 재현 요약은 [검증 JSON](validation/UI_THEME_VALIDATION_20261028.json)이다. 스크린샷은 합성 데이터이며 완성/처리/실패 시각 상태와 실제 백엔드 상태 전환 시험을 구분한다.

## 특성별 평가

다음은 **스크린샷·상호작용 범위의 주관적 설계 평가**다. 점수는 실험 측정치·사용자 만족도·토스 대비 인증이 아니며 통과 체크를 대신하지 않는다. 기존에 없던 다크·토글·저장 정책은 구현 전 결함으로 감점하지 않았다.

| 항목 | 가중치 | 구현 전 | 최종 | 판단·남은 한계 |
|---|---:|---:|---:|---|
| 전체 조화/세부 | 15 | 94 | 96 | 양 테마 동일 구조·표면 체계. 긴 실제 업무 세션 품질 평가 미실행 |
| 다크 표면/파랑 | 15 | 해당없음 | 96 | 3안 비교·차콜/의미 있는 파랑. 사용자 선호 최종 평가는 별도 |
| 라이트 보존 | 10 | 100 | 100 | 기존 값·보호 기하·밀도 동일 |
| 테마 버튼 | 10 | 해당없음 | 97 | 지정 아이콘·고정 이름·상태·키보드 확인. 보조기기 실사용 미검증 |
| 보기 버튼 | 10 | 75 | 94 | 기본 개별 면/경계·아이콘 강화. 보존한30px의 조밀한 조작 영역은 유지 |
| 한국어/위계 | 15 | 92 | 92 | 본문15px/정렬 유지. 기존10~12px 보조 글자는 확대 없이 장시간 읽기에 한계 |
| 전환/저장/상태 | 10 | 해당없음 | 100 | 자동 검증한 상태 계약 통과. 물리 IME는 별도 |
| 반응형/접근성 | 10 | 90 | 90 | 실제200%·보조기기·구형 브라우저 미검증을 남겨 보수 평가 |
| 고유성/실제 파형 | 5 | 100 | 100 | 마스코트·실제 복잡 파형과 원래 의미 유지 |

가중 종합95.7/100. 구현 전의 해당없음 항목을0점으로 계산하지 않아 전후 총점은 비교하지 않는다. 남은 한계는 라이트 보존 조건 안에서 명시하며 신규 테마 결함으로 중복 감점하지 않는다. 라이트 보존·테마 동작·작업 상태·실제 화면 검토의 실행 범위는 통과다.

## 미검증·적용·복구

Rocky Linux·Chrome94 실기, 실제200% 브라우저 확대, 물리 한국어 IME/스크린리더, 장시간 사용자 업무 평가는 미검증이다. 자동화의 Ctrl+Equal은 DPR/innerWidth/visualScale가 모두 그대로여서 실제 확대 성공으로 기록하지 않았다. 이전 작은 뷰포트 등가 검사를 실제 확대라고 부르지 않는다. 핵심 새 CSS/JS는94 지원 범위의 루트 속성·CSS변수·color-scheme·기존 구조를 사용하지만 실기 통과를 보증하지 않는다.

공식 소스와 실행본의 명세 파일을 바이트 비교하고 변경분만 백업 후 동기화한다. 정적 자산은 theme 버전을 사용한다. 서버를 재시작하거나 진행 작업·사용자 데이터를 변경하지 않는다. source/tests/docs와 명세를 같은 커밋에 담아 main에 푸시하고 원격 SHA를 확인한다. 적용·무결성 확인의 실제 숫자는 아래 완료 관측에 기록한다.

복구는 이번 `feat: add persistent light and dark workspace themes` 커밋만 git revert하고 원격에 푸시한다. 원복된 frontend·테스트·SHA256SUMS를 실행본에 동기화하고, 이번에만 추가한 theme.js·theme.spec.cjs가 공식 소스에서 사라졌다면 실행본에서도 그 두 파일만 별도 보관 후 제거한다. 복구 태그의994c4b8은 조회 기준이며 강제 reset/push를 사용하지 않는다. 이전 기능 수정·영상·DB·모델은 보존한다.

### 완료 관측

공식 명세179개와 실행본179개 SHA256이 모두 일치했다. 이번 변경17개 앱/검사 파일과 명세를 백업 후 동기화했고 관련 루트 문서8개도 일치한다. 실제 사용자 서버의 HTML/변경 정적 자산15개가200이며 내용·버전이 실행본과 일치한다. 정적 자산 no-cache·HTML no-store를 확인했다. 서버 중지/재시작 명령은 수행하지 않았다. 사용자 데이터·영상·가중치·DB는 복사/변경/Git 대상에서 제외했다.

최종 배포·소스·검증 해시와 읽기/편집/실제 차이 표시·메뉴·파형·좁은 화면의 캡처를 확인했다. 로컬 갤러리와 PNG10개는 Codex 시각화 폴더의 bangul-theme-results.md에 정리한다. Git 커밋은 이 문서·설계·테스트·제품 소스·명세를 함께 포함한다. 원격 push와 SHA 검증은 최종 전달에서 실제 결과를 보고한다.
