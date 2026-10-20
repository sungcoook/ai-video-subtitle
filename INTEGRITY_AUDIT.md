# 방울자막 무결성·업무망 호환성 감사

> 2026-10-20 6-5 후속: 전체 Git 이력에서 CSV 삭제 전 원본을 찾았으며 5개 항목을 로컬에 byte-exact 복구했다. A01의 이번 기본 API/교정/저장 검증은 통과했다. 10·11절은 각 단계 당시 상태로 보존한다. 최신 NO-GO 판정과 Rocky/Chrome94/폐쇄망 BLOCKED 근거는 [최종 감사](docs/audit/RELEASE_6_5_20261020.md)를 우선한다.

작성일: 2026-10-19. 기준 코드 `main / 1c24af9`, 감사 시작 시 작업 트리 clean. 이후 승인된 **정적 리소스·배포 경로 수정**의 결과를 이 문서에 갱신합니다. 감사 중 후속 수정 요청이 들어와 최초 보고서 저장과 정적 수정 단계를 연속 수행했습니다. Git commit/push는 하지 않습니다.

## 1. 범위와 근거

> **최신 상태:** 정적 리소스 수정은 `6f5ca18`에 커밋·푸시됐습니다. 2026-10-20 현재 파일 상태와 선별 보안 회귀는 11절을 우선합니다. 10절의 A01 복원 완료 기록과 달리 현재 기본 CSV가 없고 복구 근거가 확인되지 않아 P1로 다시 미해결 기록했습니다. 3~9절은 이전 단계 기록입니다.

- README/NEXTSTEP, `backend/app`의 API·Store·revision overlay·업로드 guard·Worker·ZIP·CSV, `frontend`의 문서/스타일/영상/편집/사전/요청 경로, requirements·환경 기록·기존 테스트를 조사했습니다.
- Windows Python 3.12.15 / SQLite 3.53.4 / FastAPI 0.143.0 / Starlette 1.7.0 / Uvicorn 0.54.0 / faster-whisper 1.2.1 / CTranslate2 4.8.2 / PyAV 18.1.0 / Kiwi 0.24.0 / ONNX Runtime 1.31.0 / httpx 0.28.1을 설치 메타데이터로 확인했습니다.
- 기존 운영 서버와 DB는 시험에 사용하지 않았습니다. `test_runs/integrity-audit-20261019/`의 별도 DB·합성 4초 영상·전용 Chrome 프로필/8784 서버로 검증했습니다. 실제 Whisper 추론·모델 다운로드·Linux 실행은 하지 않았습니다.
- 수정 전 API/정적 근거: `api-static-report.json`. 외부 DNS를 차단하고 localhost 연결을 유지한 Chrome 근거: `browser-report.json`. 둘 다 위 시험 폴더에 있습니다. 합성 원문만 사용했으며 회사 자막 내용을 보고서에 복사하지 않습니다.
- 아래 '재현'은 명시된 조건에 한합니다. 확인되지 않은 가능성, 미구현 기능, Linux 미실행을 실제 버그/검증 완료로 바꾸어 기록하지 않습니다.

## 2. 현재 구성·완료/미완료

FastAPI가 `/`와 `/assets`를 직접 제공하는 HTML/CSS/JavaScript 앱입니다. Vite/Express/React/Node 빌드·프론트엔드 개발 서버는 없습니다. SQLite·단일 추론/렌더 Worker·별도 ZIP 준비 스레드를 사용합니다. Small/Medium/Large/일반 Turbo의 CPU/int8·한국어 전사, 자동/적응형/5초/10초, 영상/CC, 텍스트·구간 편집/Undo/원자 저장, CSV 후보/선택 등록, 네 형식·ZIP·MP4가 구현돼 있습니다.

최근 이력: `9614252` 수동 구간 편집·인라인 검수, `1c24af9` 시간 겹침 차단/상세 안내. NEXTSTEP의 '미커밋'은 해당 문서 작성 당시 표현이며 현재 Git 사실과 다릅니다. 용량 관리·삭제, 정밀 구조 비교, 단어 시간 추천, 실제 신고 영상 조기 표시 원인 확정, Rocky/Podman 배포 검증은 미완료 또는 보류이며 존재 자체를 버그로 분류하지 않습니다.

## 3. 발견 사항과 심각도

P0=데이터 손상/심각한 보안/핵심 불능, P1=주요 기능 실패·배포 차단, P2=특정 조건 오류, P3=낮은 위험 개선. **이번 범위에서 P0는 확인하지 못했습니다.** 보안/데이터 무결성을 완전히 증명했다는 뜻은 아닙니다.

| ID | 구분/심각도 | 확인한 사실·발생 조건 | 대상·최소 수정 | 상태 |
|---|---|---|---|---|
| A01 | 재현 P1 | 기본 CSV가 Git/디스크 모두에 없음. 정상 완료 작업의 review와 dictionary-candidates는 503, 자막 저장은 200 | `backend/dictionaries/korean_terms.csv`, 배포 사전 경로. 삭제 의도와 보존본 확인 후 복구 또는 승인된 경로 배치. 예시로 덮어쓰지 않음 | 이번 정적 범위 밖·미수정 |
| A02 | 재현 P2 | 저장 요청 뒤 compositionstart, 새 input 전 응답 도착 시 editing=true인데 SegmentEditor.active=false. compositionend 뒤에도 구간 메뉴가 사용 불가 | `SegmentEditor.accepted()`, `app.js:save()`. IME 진행 시 구조 초안 종료를 지연하는 최소 수정과 별도 회귀 필요 | 이번 정적 범위 밖·미수정. 텍스트 유실은 이 재현에서 확인 안 됨 |
| A03 | 배포 조건 재현 P1 | IP/DNS Host로 GET하면 TrustedHost가 400. 기본 localhost 전용 설계이며 내부 서버 직접 접근 시 차단 | `main.py` Host allowlist. 운영 Host만 명시 허용하거나 프록시가 올바른 Host를 전달. 무조건 `*` 허용 금지 | Windows 수정·검증 완료, 9절 참조 |
| A04 | 배포 조건 재현 P1 | `/subtitle/`만 전달하는 프록시에서 HTML은 200이나 `/assets/tokens.css`는 404. HTML/CSS/API/영상 URL이 원점 루트를 가리킴 | HTML/base·CSS font URL·JS 요청 URL·ASGI root_path를 일관되게 처리 | Windows 수정·검증 완료, 9절 참조 |
| A05 | 플랫폼 조건 확인 P1 | tools/ffmpeg Windows 묶음을 Linux에도 복사하면 Settings.ffmpeg()가 `/usr/bin/ffmpeg`보다 exe를 우선 선택. 경로 탐색 모의로 확인, Linux 실행 미실시 | `config.py:ffmpeg()`. OS 분기 또는 Linux `SUBTITLE_FFMPEG` 명시 배치 | 이번 프론트엔드 범위 밖·미수정 |
| A06 | Chrome 재현 P2 | index 30행의 `style="display:none"`이 style-src-attr CSP에 차단. 첫 SVG가 숨겨지지 않고 높이 20px/display inline | `index.html`에서 기존 `.symbols` 클래스 재사용. CSP를 완화할 필요 없음 | Windows 수정·검증 완료, 9절 참조 |
| A07 | 응답 확인 P3 | WOFF2가 Windows에서 application/octet-stream. 이번 Chrome에서는 실제 Pretendard 로딩 성공 | 정적 응답 font/woff2 명시. 모든 CSS 손상의 원인으로 단정하지 않음 | Windows 수정·검증 완료, 9절 참조 |
| A08 | 코드 확인 P2 | 정적 파일/HTML에 Cache-Control 없음, 변경 후에도 일부 JS URL의 v=20261015 유지. ETag는 존재. 장기 캐시를 덧씌운 프록시에서 혼합 버전 위험 | HTML no-store, 정적 파일 no-cache/ETag 재검증. 프록시 캐시 정책도 점검 | Windows 수정·검증 완료, 9절 참조. 현재 오래된 캐시 오작동 자체는 미재현 |

### 재현 방법

- A01: 격리 완료 작업을 만든 뒤 기본 사전 경로로 `/review`, `/dictionary-candidates` 호출. 실제 운영 DB에는 쓰지 않습니다. 기존 CSV 파일을 재생성하지 않아도 현재 상태 그대로 재현됩니다.
- A02: 격리 Chrome에서 PUT 응답을 지연, 수정 후 저장, textarea에 compositionstart(추가 input 없이), 응답 해제, compositionend 후 시간 수정 메뉴 호출. `browser-report.json`의 `composition_save_race`와 `after_composition_end` 참조. 서버 저장 r은 유지되며 메뉴는 재진입 전 거부됩니다.
- A03: 격리 TestClient의 Host를 `192.0.2.10:8000`, `subtitle.internal`로 지정하면 각각 400. 회사 실제 주소가 아니며 테스트용 이름입니다.
- A04: 프록시 ASGI 래퍼가 `/subtitle/`만 앱에 전달하도록 구성, HTML이 지정한 `/assets/...`를 요청하면 프록시에서 404. 실제 회사 프록시가 같은 구성이라고 가정하지 않습니다.
- A05: Windows ffmpeg.exe가 존재하는 작업 사본에서 PATH 탐색을 `/usr/bin/ffmpeg`로 모의해도 반환은 프로젝트 exe. Linux에서 exe가 존재하지 않거나 환경변수로 올바른 실행 파일을 지정하면 이 조건은 다릅니다.
- A06: 새 프로필에서 CSP 위반 이벤트 기록. `style-src-attr / inline / line 30`, 첫 SVG 높이 20px 확인. 전체 CSS가 실패한 것은 아닙니다.

## 4. CSS·리소스 세부 감사

| 점검 | 수정 전 결과 |
|---|---|
| CDN·Google Fonts·외부 JS 모듈·외부 이미지 | 서비스 코드 참조 없음. SVG namespace URL은 다운로드 요청 아님 |
| CSS @import·외부 url | @import 없음. font url은 로컬 `/assets/fonts/...` 한 경로 |
| 실제 정적 응답 | HTML/CSS/JS/이미지/폰트 참조 29개 전부 200, CSS text/css와 JS text/javascript 정상 |
| 파일명 대소문자 | 경로의 각 디렉터리 항목을 실제 이름과 대조, 29개 exact_case=true |
| 파일 배포 포함 | 폰트 WOFF2/라이선스·브랜드 PNG는 Git 추적. references/는 서비스 실행 의존 경로가 아님 |
| 브라우저 | 로컬 CSS 15개 로드·Pretendard 실제 로드 성공, 외부 페이지 요청 도메인 0, JS 미처리 예외 0 |
| 반응형 | 폭 1920/1366/1024/768/390에서 문서 가로 overflow 없음. 모든 입력/보조공학 조합 검증은 아님 |
| MIME | CSS/JS/PNG 정상. WOFF2 octet-stream은 개선 대상이나 폰트 미로딩은 재현되지 않음 |
| CSP | 필요한 외부 리소스를 막는 문제가 아니라 자체 inline style 1개와 충돌 |
| 개발 서버/빌드 | Uvicorn 하나로 실행. Node 빌드 결과물 누락·Vite 개발 서버 종료로 스타일이 사라지는 구조 아님 |
| 프록시·캐시 | prefix-only 배포 404 재현. 캐시 재검증 정책과 브라우저/API 버전 혼합 방지 보강 필요 |

**폐쇄망이라서 CSS 전체가 반드시 깨지는 구조는 아닙니다.** 루트 배포에서는 로컬 리소스로 동작했습니다. 파일 누락·잘못된 prefix/Host·프록시의 잘못된 응답/캐시·구형 브라우저·실행 권한을 먼저 구분해야 합니다. 외부 DNS 차단은 시험 Chrome에만 적용했고 localhost까지 차단하지 않았습니다. 브라우저 전체/회사 방화벽/서버의 모든 패키지 동작을 네트워크 격리로 검증한 것은 아닙니다.

## 5. 데이터 무결성·오류 처리 검토

- `Store.connection()/save()`의 with-transaction, BEGIN IMMEDIATE, revision 검사와 snapshot/증가의 같은 commit은 확인됐습니다. 기존 `test_segment_edits`에 오류 삽입 롤백·동시 revision 충돌·원본 보존 시험이 있습니다. 실제 정전/전원 차단 내구성은 시험하지 않았습니다.
- `current_segments()`를 result/preview/렌더/ZIP이 사용하며 원시 recognition_originals와 분할 후 original_text는 보호 trigger로 분리됩니다. DB를 직접 편집하는 외부 도구까지 막는 정책은 아닙니다.
- 구조 변경의 출처/ID·시간 검증과 CSV 후보의 보수적 생략은 구현된 정책입니다. 혼합 구조/문구 수정의 후보 누락은 문서화된 한계이며 데이터 손상으로 단정하지 않습니다.
- 업로드 guard는 multipart 파싱 전 총량·임시 디스크·최종 디스크를 검사하고 실패한 요청 소유 파일을 정리합니다. 디스크 공간을 예약하지는 않으므로 다른 프로세스/렌더와의 동시 사용에서 고갈을 완전히 방지하지 못합니다.
- Worker 오류 복구는 제한된 실패 상태 재시도·health·SSE가 있습니다. DB 자체 손상 복구, 중단된 추론 이어하기는 제공하지 않습니다. 종료 join은 추론이 반환할 때까지 기다릴 수 있습니다.
- ZIP은 저장 revision 고정·한 번 전송 lease·취소·소유 폴더 정리를 구현합니다. `BatchDownloads._run()`의 cleanup/복구 중 추가 파일시스템 예외 방어와 tasks 무한 누적은 추가 검토 대상입니다. 아직 이를 현재 발생한 장애로 보고하지 않습니다.
- MP4 기본 개별 렌더는 batch 렌더와 달리 실행 중 용량/여유 검사·취소 루프를 사용하지 않습니다. 디스크 경쟁 위험은 코드상 존재하나 실제 고갈 시험은 하지 않았습니다. 이번 정적 수정의 범위 밖입니다.
- SRT 선행/후행 개행 합성 결과는 PyAV 파서에서 두 cue 모두 읽혔습니다. 개행이 있다는 이유만으로 자막 누락 버그로 보고하지 않습니다.
- 로그는 주로 예외 종류만 기록하고 API는 일반 오류를 반환합니다. 명시적인 프레임워크 DEBUG/외부 로그 설정과 회사 프록시 로그의 민감 정보 노출까지 감사한 것은 아닙니다.

## 6. 기본 보안 관측

격리 시험에서 토큰 없는 변경 요청 403, 다른 Origin 변경 요청 403, 정적 디렉터리 이탈 요청 404를 확인했습니다. 화면은 textContent/DOM 생성, VTT는 escape를 사용하며 임의 HTML 실행 경로는 이번 조사에서 확인하지 못했습니다. 이는 완전한 침투 시험이나 모든 XSS 부재 증명이 아닙니다.

현재 token은 사용자 인증/사용자별 권한이 아닙니다. 내부 서버를 다른 사용자에게 공개하려면 인증·권한·허용 Host·TLS/방화벽 설계는 별도 승인이 필요합니다. CSP를 `unsafe-inline`로 풀거나 Host를 무조건 `*`로 바꾸는 방식은 권장하지 않습니다.

## 7. Windows/Linux·오프라인 준비

Windows에서만 실행 검증했습니다. Linux/Podman 실가동·SELinux·볼륨 UID/GID·포트/방화벽·libc/CPU 명령어·한글 렌더는 미검증입니다. x86_64/ARM64용 패키지·Python ABI·CTranslate2/PyAV/ONNX/Kiwi wheel을 대상별로 준비해야 하며 Windows 가상환경/바이너리를 그대로 옮기지 않습니다. 모델 파일은 CT2 형식 재사용 후보지만 대상 CPU/int8 로딩은 실제 검증해야 합니다.

Python 런타임의 모델 로딩은 로컬 폴더와 local_files_only=True이며 다운로드 코드와 분리됩니다. `scripts/prepare_resources.py`만 명시 실행 시 GitHub/모델 저장소 다운로드를 수행합니다. 이번 시험에서는 실행하지 않았습니다. models/·HF 캐시·FFmpeg·사용자 영상/결과는 Git 제외이므로 소스 clone만으로 실행 리소스가 완성되지 않습니다.

Windows 작업 DB의 `jobs.path`는 절대 경로 문자열입니다. Linux에 DB/파일만 복사하면 source/추론/MP4 경로가 유효해지는 것이 아니므로 별도 이식 설계가 필요합니다. `Malgun Gothic` 강제 렌더 폰트도 Linux 기본 설치를 가정할 수 없습니다. 브라우저 Pretendard WOFF2와 FFmpeg 한글 폰트는 서로 다른 의존성입니다.

`backend/environment-lock.txt`는 Windows file:/// 빌드 경로와 개발 패키지가 포함된 과거 기록입니다. DEPLOYMENT의 일부 한국어 Turbo·설치 안내도 현재 일반 Turbo 설정과 불일치합니다. 현재 requirements와 대상 OS wheel 묶음을 따로 검증해야 합니다. 라이선스·회사 반입 절차는 임의 추정하지 않습니다.

## 8. 수정 범위·다음 단계

승인된 현재 범위는 A03/A04/A06/A07/A08의 정적 제공·배포 경로만입니다. 기존 프레임워크/화면 디자인·Whisper 설정·DB 스키마·자막 분할·저장·다운로드 생성 로직은 변경하지 않습니다. 외부 리소스를 새로 다운로드할 이유는 발견되지 않았습니다.

추가 승인이 필요한 작업: A01 실제 사전 복원/교체, A02 초안 상태 수정, A05 실행 프로그램/폰트 배치, 운영 DB 경로 변환, 사용자 인증/공개 범위, 패키지/컨테이너 반입, 대규모 데이터 정리. 정적 오류 수정만으로 이 작업들이 완료된 것으로 기록하지 않습니다.

수정 후 같은 API·정적·Chrome 시험을 새 폴더에서 수행하고 아래 결과를 갱신합니다. 새로운 테스트는 격리 DB/CSV만 사용하며 이미 실행 중인 서버는 재시작하지 않습니다.

## 9. 정적 호환성 수정 후 결과

2026-10-19 수정·격리 검증을 완료했습니다. **A03/A04/A06/A07/A08은 아래 조건에서 수정 확인**, A01/A02/A05는 이번 범위 밖으로 그대로 남습니다. 위 3절의 발견 조건은 수정 전 근거이며 이 절에 수정 후 결과를 기록합니다.

| 항목 | 변경과 최종 상태 | 근거 |
|---|---|---|
| A03 Host | `Settings.allowed_hosts` 및 `SUBTITLE_ALLOWED_HOSTS`로 운영 Host 명시 설정 가능. 기본 localhost 보호 유지 | 승인 예시 Host 200, 미허용 Host 400 단위 테스트 |
| A04 prefix | `Settings.root_path`, HTML base, 상대 assets/font 경로, `appURL()`, ASGI path 정규화 적용 | 루트/하위 mount 실제 Chrome 성공. 접두사 제거 프록시 정적 응답 200. prefixed 업로드·source·저장·4출력·수신 용량 제한/API no-store 검증 |
| A06 CSP | inline style 대신 기존 `.symbols` 클래스 | 새 Chrome에서 CSP 위반 0, 숨김 SVG 높이 0, 실제 도구 SVG 표시 확인 |
| A07 MIME | `LocalStaticFiles.get_response()`에서 font/woff2 등 명시 | 폰트 200/font/woff2 및 Pretendard 실제 로드 확인 |
| A08 cache | HTML no-store, 정적 no-cache/ETag 재검증 | 헤더와 If-None-Match 304 검증. 실제 회사 프록시 캐시 정책은 미검증 |

수정 파일: `backend/app/config.py`, `main.py`, `upload_guard.py`, `frontend/index.html`, `tokens.css`, `app.js`, `video-review.js`, `korean-review.js`. 테스트 `tests/test_static_assets.py`, `tests/static_assets_browser.py` 추가. README 12절 설정 표와 15.9절에 원인·설계·함수·운영 방법·제약을 기록했습니다. 업로드 guard의 변경은 접두사를 제외한 경로 일치 검사만이며 용량/저장 정책은 변경하지 않았습니다. Whisper·분할·DB 구조·다운로드 생성 로직은 수정하지 않았습니다.

### 실행한 테스트

- 정적/API 관련 6모듈(`test_static_assets`, `test_upload_guard`, `test_app`, `test_video_review`, `test_four_formats`, `test_dictionary_learning`) **40개 통과**. 이후 prefix-stripping 프록시 사례를 추가하고 static/upload **15개 통과**. 실행이 겹치므로 총 55개의 독립 테스트로 계산하지 않습니다.
- `tests.static_assets_browser` 최종 **35항목 통과 / 정적 응답 54건 정상**. 결과 `test_runs/static-assets-20261019-102109/report.json`, 화면 `page.png`. 새 Chrome 프로필·캐시 비활성화, 외부 DNS 차단과 localhost 예외로 실행했습니다. 페이지의 외부 요청 도메인 0, 미처리 JS 예외 0, CSP 위반 0입니다. 루트와 `/subtitle/`에서 영상·CC·자막·사전 교정·저장·네 형식 및 실제 SRT 파일 다운로드를 확인했습니다.
- 폭 1920/1366/1024/768/390px 가로 overflow 없음. 루트와 접두사 화면의 주요 grid·글꼴·제목 값 일치. 모든 CSS 규칙이나 모든 브라우저 조합의 시각적 동일성을 증명한 것은 아닙니다.
- 기존 저장 회귀 `tests.stability_browser` **15항목 통과**, `test_runs/stability-20261019-101723/report.json`. A02의 추가 composition/구조 편집 경쟁 재현은 이 기존 회귀의 검증 범위를 벗어나므로 A02를 해결로 표시하지 않습니다.
- 테스트는 별도 DB/CSV/합성 영상만 사용했습니다. 운영 서버 재시작·모델 다운로드·기존 영상 재추론·운영 데이터 변경은 하지 않았습니다. 격리 API 오류 주입에서 출력되는 오류 로그는 예상된 실패 처리 검증입니다.

### 다음 단계와 기술적 한계

Windows에서 확인된 수정이며 Linux/Podman 실가동은 미검증입니다. 대상 환경의 정확한 파일 대소문자·권한·컨테이너 포함 파일·SELinux·프록시 prefix/Host·MIME·캐시를 재검증해야 합니다. 오프라인용 패키지·모델·Linux FFmpeg·자막 렌더링 폰트 준비는 별도입니다. 서버 전체의 외부 네트워크 차단 검증도 아닙니다.

현재 앱 기본 CSV 부재(A01), IME 구조 편집 경쟁(A02), Linux에 Windows FFmpeg를 함께 복사하는 위험(A05)은 미해결입니다. 먼저 사전 삭제 의도와 보존본을 확인하고, 별도 승인 범위에서 A02 회귀를 추가해 수정한 뒤 Linux 실행 파일/폰트와 실제 프록시 검증을 진행하는 순서를 권장합니다. 이번 변경 적용에는 정상 서버 재시작이 필요하며 기존 실행 서버는 그대로 두었습니다. Git commit/push는 하지 않았습니다.

## 10. 확인된 오류 안정성 보완 결과 — 2026-10-19

> 후속 작업 제어 개발에서 수정된 플랫폼 테스트를 포함한 관련 84개 전체 실행이 통과했습니다. 아래 최초 실행의 시험 코드 오류는 해결됐으며 당시 결과는 이력으로 보존합니다. 최신 저장 Chrome 17항목과 정적 Chrome 35항목도 재통과했습니다(README 15.11절). 이번 신규 백엔드 작업 제어는 별도 테스트/문서 범위이며 광범위한 감사 항목 전체 해결을 뜻하지 않습니다.

시작 HEAD `6f5ca18`, 작업 트리 clean을 확인했습니다. P0는 새로 확인되지 않았습니다. 신규 기능·스키마 변경·운영 데이터 수정 없이 재현된 A01/A02/A05만 수정했습니다. 이번 단계는 commit/push하지 않았습니다.

| ID | 최종 상태 | 실제 원인·최소 수정·근거 |
|---|---|---|
| A01 P1 | 복원 완료 | 사용자에게 삭제된 CSV 복원 여부를 질문하고 'Git의 마지막 CSV 복원' 승인을 받음. `9614252^:backend/dictionaries/korean_terms.csv` 109 bytes를 그대로 복원하고 byte equality 확인. JSON/예시 덮어쓰기 없음. 사전 검수·갱신·선택 등록 회귀 실행 |
| A02 P2 | 재현 후 수정·Chrome 검증 완료 | compositionstart만 발생한 응답 경쟁에서 accepted()가 baseline을 해제. 조합 중 baseline 종료를 막아 editing/active 불일치 해결. 수정 전 새 assertion 실패, 수정 후 17항목 통과 |
| A05 조건부 P1 | 선택 로직 수정·모의 검증 완료 | bundled exe 자동 탐색을 Windows에 한정. Linux는 override 또는 PATH 사용. 3개 플랫폼/override 테스트 통과. Linux 실제 실행은 미검증 |
| A03/A04/A06/A07/A08 | 이전 수정 유지·Chrome 재검증 | 정적 브라우저 35항목, 54응답 정상. 외부 페이지 요청/CSP 위반/미처리 JS 예외 0 |

### 테스트 근거

- 새 A02 재현: `tests.stability_browser` 수정 전 `composition_without_input_preserves_structural_draft` assertion 실패. 수정 후 `test_runs/stability-20261019-102513/report.json` 17항목 통과. 실시간 추가 입력·실패·충돌·취소·사전 클릭·원본 비교·4형식 포함. 합성 composition 이벤트이며 물리 IME 전환경 검증 아님.
- 단위/API 11모듈 74개 실행: 73개 통과, 플랫폼 모의 1개 오류. 이는 `os.name` 모의가 Windows pathlib를 잘못 바꾼 시험 코드 문제였습니다. `sys.platform` 모의로 고친 뒤 플랫폼 테스트 3개 재실행 모두 통과. 수정 후 전체 74개 재실행으로 기록하지 않습니다. 모듈 목록과 범위는 README 15.10절 참조.
- 테스트는 원자 저장/롤백·revision 충돌·Whisper 원본 보호·구조 시간/순서·Worker 실패/DB 복구·단일/다중 업로드·용량/정리·CSV·4형식·ZIP·기존 MP4 경로를 포함합니다. 실제 Whisper 추론은 모의이며 업무용 교육영상 재추론 없음. 오류 주입 ERROR 로그와 실패 assertion을 혼동하지 않습니다.
- 정적 브라우저 근거 `test_runs/static-assets-20261019-102613/report.json`. 새 프로필·캐시 비활성화·외부 DNS 차단/localhost 예외, 루트/접두사·5개 폭·영상/CC·저장/다운로드 확인.
- 변경 코드: `config.py:Settings.ffmpeg()`, `segment-editor.js:accepted()`, 기존 CSV 복원. 테스트: `test_ffmpeg_platform.py` 추가, `stability_browser.py` 재현 확장. 문서: README/본 보고서/NEXTSTEP.

### 남은 위험과 다음 검증

운영 DB와 기존 결과 파일은 변경하지 않았습니다. DB 스키마/트랜잭션·Whisper·분할 알고리즘 수정 없음. 기존 서버 재시작 없음. 실제 프로세스 강제 종료/디스크 고갈·Linux/Podman·물리 IME 전조합·대규모 병행 부하는 미실행입니다.

ZIP cleanup 추가 파일시스템 예외와 장기 tasks 누적, 개별 MP4 디스크 경쟁은 잠재 위험이며 현재 장애로 재현하지 않았습니다. 근거 없이 전체 작업 큐를 바꾸지 않았습니다. 실제 신고 영상 조기 표시 원인, Windows DB 절대 경로의 Linux 이식, Linux 폰트·SELinux·패키지/CPU·프록시는 후속 검증 대상입니다. 인증/권한·DB 이식/스키마·운영 데이터 정리 등 위험 있는 변경은 별도 설계/승인 후 진행합니다.

## 11. 선별 보안·운영 회귀 — 2026-10-20

현재 기본 사전 파일 `backend/dictionaries/korean_terms.csv`는 작업 트리에 없고 Git 추적·ignore 대상도 아니다. 이는 10절의 복원 완료 기록과 현재 상태가 다르다는 뜻이다. 격리 SQLite와 synthetic completed 작업에서 기본 사전 경로를 비워 호출했을 때 `/review`와 `/dictionary-candidates` 모두 HTTP 503을 반환했다. 임의 CSV 생성/복원은 하지 않았으며 보존본과 소유자 확인 후 승인된 복구가 필요하다. 기존 503 복구·CSV 안정성 자체를 검증하는 단위 테스트 6개는 테스트용 CSV를 사용해 통과했지만 기본 배포 파일 부재는 이 테스트에 포함되지 않는다. 따라서 A01은 현재 P1 미해결이다.

지정 Conda Python 3.12.15에서 `test_security_integrity` 14개, `test_upload_guard` 10개, `test_worker_render_limits` 2개, `test_static_assets` 6개, `test_dictionary_learning` 6개가 통과했다. 모두 격리 fixture 기반이며 운영 자료·실제 대형 모델·대용량 부하는 사용하지 않았다. 예상 오류 주입에 따른 ERROR 로그는 해당 assertion 통과와 함께 발생했다. 선택 코드 조사에서 shell 명령 문자열 실행·DOM `innerHTML`·정적 외부 URL 의존은 발견하지 않았다. 전체 Git 이력의 비밀정보 검증이나 전수 보안 감사는 수행하지 않았다.

포트 8000에는 listener가 없었으나, WMI 권한 거부로 Python 프로세스 전체의 listener 확인은 불가했다. 기본 실행 예시의 bind는 loopback이며 현재 실행 서버의 다른 인터페이스 노출 여부를 확인한 것은 아니다. 공유 workspace token은 사용자 인증/작업 권한을 제공하지 않는다. 사내망 다중 사용자 노출 전 별도 인증·권한 및 네트워크 경계가 필요하다. OSV 조회의 기존 네트워크 BLOCKED, Rocky/Podman·실제 Linux FFmpeg 및 파일 권한, Chrome 94, ARM64, 실제 디스크 고갈·강제 종료, 동일 계정 파일 교체 TOCTOU는 미검증으로 유지한다. 제품 코드·사용자 데이터를 변경하지 않았다.
