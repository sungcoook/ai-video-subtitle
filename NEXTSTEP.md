# 방울자막 — 다음 작업

## 목차·전체 요약 (2026-10-25)

목차 경계는 **Harrier OSS v1 270M + Python**, 제목은 **Qwen3.5-0.8B Q8_0**, 전체 요약은 사용자가 선택한 **Qwen3.5-4B Q4_K_M의 초기 직접 종합 방식**이 담당합니다. 영상마다 자막 추론 → 목차 → 제목 → 전체 요약을 마친 뒤 다음 영상을 처리하고, 요약까지 준비된 영상만 완료로 집계합니다.

전체 요약은 모든 목차의 제목과 실제 자막 전체를 입력해 **3~10문장의 한국어 한 문단**으로 작성합니다. 문맥 초과 영상만 모든 원문 조각을 읽는 내부 압축을 거칩니다. 제목 모델과 요약 모델은 동시에 상주시키지 않습니다. 기존 자동 준비가 두 모델을 확인하며 최초 준비에 캐시 포함 약8GB의 디스크 여유가 필요합니다.

검토 상단 전체 요약의 기본 접힘·실패/재시도·취소·갱신 표시와 기존 목차 JSON(v4/chapters_only)·km101·TXT/VTT/ZIP·과거 결과 읽기를 유지합니다. 전체 요약 API/저장은 schema_version=1이며 목차별 요약과 새 요약 파일 다운로드는 추가하지 않습니다. 저장 자막·목차·설정이 달라진 결과는 현재 결과로 표시하지 않습니다.

실제 실패 입력3목차/246자막에서 선택한 초기 실험과 동일한7문장을 한 번의 요청·약95.8초로 생성했습니다. 모델 peak약4.49GiB, Python+모델 표본 합산 peak약5.01GiB를 관측했습니다. 이는 앱 전체 최대 RAM이나 통제된 속도 비교가 아닙니다. 생성문의 과도한 일반화·근거 없는 효과 가능성은 남아 원문 대조가 필요하며, Rocky Linux와 다양한 실영상의 독립 사람 평가는 미완료입니다.

4B 도입 당시 Windows 전체 검사240개 중239 통과·FFmpeg1 건너뜀, Chrome67·Node4 통과. 실제 Harrier·제목0.8B·요약4B를 사용한 두 영상의 순차 완료와 기존 JSON/TXT 다운로드를 확인했습니다(STT는 고정 자막으로 대체한 검사).

현재 사양·설계 판단·회귀 검사·실측과 남은 한계는 [ENGINEERING](docs/ENGINEERING.md)과 [4B 통합 설계·검증](docs/QWEN4B_SUMMARY_INTEGRATION_20261025.md)에 기록합니다. 코드 변경은 서버 재시작 후 적용됩니다.

일반 부정을 금지 지침으로 오인하던 전체 요약 검사는 v6에서 분리했다. 실제 추가 강의는3문장·198.437초로 완료했고, 최종 전체248개 검사 중247 통과·FFmpeg1 건너뜀을 확인했다. [오탐 수정·선행 판정 기준·실제 검증](docs/SUMMARY_CONDITION_FIX_20261025.md)에 근거와 남은 한계를 기록한다. 약식 연도와 동의어·복합 조건의 의미 판정은 후속 검증 대상이다.

다음 검증은 튜닝 입력과 분리한 다양한 한국어 영상에서 핵심 대표성·독립 주제의 세부 설명·조건/부정/분류 보존을 사람 기준과 비교하는 것입니다. 긴 영상 압축에서 핵심 손실과 실제 대량 작업 재로딩·발열·앱 전체 RAM도 확인해야 합니다. 전체 요약 파일 출력은 사용자 형식 결정 후 추가합니다. Rocky/폐쇄망/실제 STT를 포함한 장시간 혼합 부하는 별도 검증합니다.

## 동작 보존 리팩토링 — 현재 상태

- 공통 예외·출력, API 등록, 완료 저장 준비, 업로드·ZIP 계획, 분석 실행과 추론 작업 본문을 순서대로 분리했다. UI 제품 분리는 최종 파형 검증 문제로 되돌렸으며 19개 계산 특성화는 유지한다.
- 최종 추적 소스 검사: unittest 158개 중 157 PASS/1 SKIP, Node 3 PASS, Chrome 143개 PASS/JS 예외 0. 적용 범위·계획·검증 한계는 [현재 리팩토링 문서](docs/REFACTORING.md)를 따른다.
- 계획 순서의 백엔드 분리를 완료했다. UI 계산 제품 분리는 파형 프레임 검증 문제로 되돌렸고 특성화만 유지했다. 후속은 기존 파형 시각 경계 문제 판단과 UI 분리 재검토, 실제 FFmpeg/libass 렌더 검사, 실제 영상의 목차/전체 요약 품질·장시간 비용과 설치 의존성 호환성 판단이다.
- 설치 패키지 축소·렌더 실행 변경은 호환성과 해당 실행 검증을 확보하기 전 진행하지 않는다.
<!-- REFACTORING_CURRENT_END -->
## GitHub 공식 구조 — 2026-10-23

- 최신 Windows 실행본을 단일 공식 프로젝트로 두며 저장소 기준 앱 경로는 `bangul-subtitle-windows/`다. 저장소 루트의 `방울자막 실행.bat`은 이 앱의 `start_windows.bat`을 호출한다.
- 상위 저장소에 있던 중복 구현은 GitHub의 새 트리에서 제외했다. 이전 파일은 기존 커밋과 `backup/canonical-windows-20261023` 복구 브랜치에 남아 있다.
- Python 환경, 모델 가중치, 영상·음성, 실행 DB와 사전 운영본은 로컬에 유지하고 Git 추적 대상에서 제외한다.
- 최신 Windows 작업본의 109개 추적 파일과 6개 미추적 소스·문서 파일(총 115개)을 새 경로로 복사했다. 복사한 각 파일의 SHA-256 일치 수는 115/115다. 두 모델 설치 산출 메타데이터, 가상환경, `.state`, 사용자 workspace, 가중치는 포함하지 않았다.
- 새 경로에서 Windows unittest 127개를 실행해 126개 통과·1개 스킵(FFmpeg 실행 파일 없음)을 확인했다. Python 59개와 JavaScript 14개 구문 검사, 백엔드 import 및 앱 루트 확인을 통과했다.
- 게시 트리 기준 Markdown 링크 31개 문서 검사에서 깨진 상대 링크 0개, 설정·실행 경로 검사는 기존 위치와 일치했다. 기능 코드와 API·출력 구현은 수정하지 않았다.

## Windows CPU 실행 설정 — 2026-10-22

- 실행기에도 남아 있던 `논리 프로세서 수 - 1`을 전체 수로 변경한다. `worker.cpu`는 설정값과 로드된 모델에 전달된 값을 별도로 공개하며 스레드 수를 모델 캐시 키에 포함한다.
- 실제 Documents 실행본은 15스레드·전체 affinity로 동작 중이었다. 프로세스 CPU 평균 89.67~90.58%, Windows 전체 Utility 99%를 관측했다. 이전에 신고된 30~50%는 재현되지 않았다. AboveNormal 우선순위 시험은 이득이 확인되지 않아 Normal로 복원했으며 작업을 중단하지 않았다.
- 16스레드의 속도 우위는 실측하지 않았다. 현재 작업을 방해하지 않으며, 다음 서버 시작에서 새 설정을 사용한다. 격리 회귀 40개 중 39개 통과·1개 스킵, Turbo 고정·Python 및 JS 구문 검사 통과. 상세 검증 범위와 결과는 ENGINEERING 3.1절에 기록한다.
- 실제 Documents 실행본에 누적 변경 소스 14개를 백업 후 반영하고 명세 94개 SHA256을 확인했다. 새 프로세스의 실행기·Settings는 16스레드를 반환했다. 기존 서버는 재시작하지 않았으며 복사 전후 현재 영상은 약 90.29%로 처리 중이었다. 진행 중 작업은 기존 15스레드를 유지한다.

## Windows 파일별 파형 UI — 2026-10-21

- 적용 범위: `bangul-subtitle-windows/`. 처리현황의 현재 영상에만 파형을 표시하고 영상 목록은 파일명·상태·재시도 버튼을 제공한다. 실제 원본 피크·로컬 WaveSurfer 7.12.12·확인된 STT 진행률의 650ms 보간을 사용한다. 전체 진행 막대는 제거했으며 완료 건수는 영상 목록 오른쪽에 표시한다. 현재 영상 파형은 자막 추론 진행률만 나타내고, 이후 목차·제목·요약은 단계별 상태로 표시한다. 구현 근거·검증 결과는 [ENGINEERING 3.4절 및 S-05](docs/ENGINEERING.md)를 따른다.
- 대용량: 전체 파일을 브라우저에 디코딩하지 않는다. 서버 8kHz 스트리밍·8,192개 min/max 버킷·단일 추출·경과 시간 제한 없음·3시간 길이 상한이며 초과/실패 시 기본 진행률로 대체한다. 200개 최대 작업·실제 수 GB 파일·장시간 STT와 파형 추출의 CPU 경합은 추가 실측 대상이다. 제한 분기의 합성 검사를 대용량 실기 측정으로 간주하지 않는다.
- 후속 검증: 회사 클라우드PC·Chrome 94·실제 업무 영상의 파형 코덱 범위와 부하. 이 Windows UI 결과가 아래 Rocky Linux 폐쇄망 운영 판정을 대체하지 않는다. 이번 UI 작업에서 Linux 소스 트리를 수정하지 않는다.
- 현재 PC에는 앱이 사용할 FFmpeg 실행 파일이 없어 자막 삽입 MP4의 실행 회귀 검사는 미실행이다. 기존 Worker 렌더 코드·MP4 API 계약은 유지하며, FFmpeg/libass가 준비된 환경에서는 `test_waveforms.py`의 관련 검사를 실행한다. 파형 추출 자체는 PyAV를 사용하므로 외부 FFmpeg 실행 파일이 필요하지 않다.

## 2026-10-20 6-5 최종 판정 — NO-GO (이 절이 과거 상태보다 우선)

- 대상은 Rocky Linux + 폐쇄망 + Chrome 94.0.4606.81이다. Windows 회귀 통과만으로 운영 GO가 아니다. [최종 감사·항목별 상태·심각도 집계](docs/audit/RELEASE_6_5_20261020.md)를 기준으로 후속 작업한다.
- 1~3단계: 소스/파일 정리·파이프라인 감사·최소 결함 수정 기록을 재사용했다. 4단계: 지정 Conda 백엔드 85+추가24, 출력6 및 Chrome155 주요 E2E 기록을 재사용했다. 5단계: 격리 CPU/RAM/디스크 계측과 최소 성능/FFmpeg 보완 기록을 재사용했다. 6단계: 보안 선별 회귀를 재사용하고 이번 사전/정적 플랫폼 29개 및 Chrome155 69항목을 추가 검증했다. 각 단계의 Windows 한정 완료와 운영환경 미검증을 구분한다. 과거 환경 불명 112/167 집계를 현재 통과 수에 더하지 않는다.
- CSV: `41853b5` A(4개) → `7e7f75c` M(5개) → `9614252` D 이력을 확인했다. 삭제 직전 109바이트/BOM 원본 5개를 로컬에 복구했다. SHA-256 `4e2c9fc80ebd964aebfa18c6441c34f854856edc48284d5547ed5ed76af725a9`. 원본 재생성/임의 단어 추가는 없다. 이후 미커밋 추가 데이터의 존재·복구 여부는 미확인이다. 로컬 CSV는 ignore하고 빈 `korean_terms.example.csv`와 배치 절차만 원격 반영한다. 새 clone/배포에는 승인된 실제 사전을 별도 준비해야 한다.
- A01 로컬 복구 완료: 기본 경로 FastAPI review/candidates 모두200, 사전20개, Chrome 교정13/선택등록7 PASS. 주황색 표시·초안/명시 저장·재조회·4출력·오류 안내 해제·다음 검토 반영·백업을 확인했다. 운영 DB/CSV에 테스트 데이터를 쓰지 않았다.
- 최소 호환성 검사: 정적/FFmpeg9 PASS; Chrome155에서 Popover/dvh 기능 결손 주입49 PASS, 외부 페이지 도메인0·JS 예외0. 실제 Chrome94/125%·200% 확대 및 Rocky는 BLOCKED. 제품 CSS/JS/백엔드는 이번에 변경할 결함이 확인되지 않았다.
- 오프라인 범위: Windows Small 로딩/합성 무음 VAD 처리와 기본 API를 HF 오프라인 플래그·Python 외부 DNS/connect 차단 훅 아래 실행했다. 외부 Python 시도0. 브라우저의 외부 DNS 차단 시험과 분리된 근거이며 OS/네이티브 전체·Rocky 폐쇄망 PASS가 아니다.
- 남은 P0: 확인된 결함0. 남은 P1: 사내 공유 공개 시 인증/작업 접근 경계 미확정1건(조건부); 별도 P1급 릴리스 검증 gate3건(Rocky, 정확한Chrome94, 전체 폐쇄망). 과거 고정 결함15개에 대한 로컬 수정 확인과 이 gate를 혼합 집계하지 않는다. 기존 영상 길이 초과1건·SCA·장시간 자원 검증은 후속 위험이다.
- 보호: 시작 Git clean. 관측한 기존 자산138개 size/mtime 변경0, 읽을 수 있는 data/사전 hash 변경0. `data/instance.lock` 내용은 권한 거부로 미확인이다. 운영 DB/영상/출력/모델/캐시/백업 삭제·초기화·서버 재시작 없음. Git의 실제 사전 데이터는 새로 올리지 않는다.

다음 순서대로 진행한다.

1. 공유 공개 범위·인증/권한·TLS/방화벽·허용 Host/proxy를 확정하고 Chrome94 고정에 대한 조직의 잔여 보안 위험을 검토한다.
2. 실제 Rocky 버전/아키텍처/Python·CPU를 확인하고 승인된 wheelhouse/모델/FFmpeg/libass/한글 폰트/CSV를 반입한다. Linux 서비스 계정의 읽기·쓰기·SQLite 잠금·임시/출력/CSV 백업 권한, 경로·재시작 복구를 격리 자료로 검증한다. Windows DB 절대경로를 운영에서 자동 변환하지 않는다.
3. 정확한 Chrome94에서 1920×1080·1366×768·1280×720·768px, 실제125%/200% 확대, 폰트·SVG·레이아웃/스크롤·모달·TXT fallback·파일 선택/업로드·CC/SSE·주황색/저장/이력/다운로드와 콘솔을 검증한다.
4. OS/사내망 외부 연결을 차단한 실제 배포에서 필요한 모든 모델의 로딩·짧은 추론·전체 사용 흐름과 브라우저/서버의 외부 요청을 확인한다. 준비 PC의 다운로드와 대상의 offline 설치를 구분한다.
5. 기존 영상 길이 초과 구간1개를 보존 복사본에서 실제 음성과 대조하고, 승인된 환경에서 SCA·장시간 자원·실제 한글/체크포인트 경계 품질을 검증한다. 필요한 운영 수정을 별도 결정한다.

아래 절은 **각 단계 당시 기록**이다. CSV 미복원/이전 미커밋 목록/검증 불가 표현을 현재 사실로 재사용하지 말고 이 절과 최신 Git 상태를 확인한다.

## 2026-10-20 보안 및 운영 안정성 최종 확인

- 범위: 기존 `INTEGRITY_AUDIT.md`/`docs/SECURITY_INTEGRITY.md`와 5단계 Windows 성능·호환성 기록에서 발견된 항목의 현재 상태 및 회귀만 확인. `AGENTS.md`는 저장소 파일 목록에서 찾지 못함. 시작 Git 상태는 `main`이 `origin/main`과 동기화된 clean 상태였다.
- PASS: 지정 Conda Python 3.12.15에서 `tests.test_security_integrity`, `tests.test_upload_guard`, `tests.test_worker_render_limits`, `tests.test_static_assets` 총 32개, `tests.test_dictionary_learning` 6개. 모두 격리 DB/임시 파일·합성 입력 기반. 범위에는 cross-job ID/revision, symlink/hardlink·위장 미디어, Origin/token, 백업 보호, 업로드 크기/임시 공간/실패 정리, 렌더 제한·부분 파일 정리, Host/prefix/MIME/cache, CSV 원자 갱신이 포함된다. 예상 오류 주입 테스트의 `ERROR:root` 로그는 해당 assertion 성공과 함께 발생했다.
- 재현 P1 / 수정 보류: 과거 감사 10절은 기본 CSV 복원을 완료로 기록했으나 현재 `backend/dictionaries/korean_terms.csv`가 없고 Git 추적/ignore 대상도 아니다. 격리 SQLite와 synthetic completed 작업으로 기본 사전 경로를 비워 호출한 결과 `/review`와 `/dictionary-candidates` 모두 HTTP 503. 기존 사전 테스트 6개는 임시 CSV를 사용해 통과하므로 기본 배포 파일 부재를 덮지 못한다. 이 CSV는 사용자 사전 데이터일 수 있어 예시 생성·과거 내용 복원·커밋을 하지 않았다. 사전 소유자/보존본 확인 후 별도 승인된 복구가 필요하며, P1은 해결되지 않았다.
- 기존 보완 상태: A02 IME 경쟁 수정과 A05 Windows/Linux FFmpeg 선택 분기는 현재 코드 및 과거 회귀 근거와 일치한다. A05의 Linux 실행은 미검증. A03/A04 등의 Host·prefix 수정은 과거 Windows/Chrome 검사 범위에서 유효하나 운영 proxy/실제 허용 Host 설정은 현장 확인 필요.
- 제한된 코드/환경 확인: SQL은 기존 ID 바인딩·허용 필드 목록 및 cross-job 테스트를 재사용했고, 선택 조사에서 `shell=True`, `os.system`, `innerHTML`을 찾지 못했다. Worker는 argv 배열로 `Popen`을 호출한다. 정적 CSS/JS/SVG의 외부 URL 의존은 발견하지 못했으며 SVG namespace는 로컬 API URI, 글꼴은 저장소의 WOFF2를 사용한다. tracked secret/credential 이름 및 `.env` 파일은 발견되지 않았으나 Git 전체 이력의 비밀정보 부재를 인증하지는 않았다.
- 운영 범위/남은 위험: 포트 8000의 listener는 없었다. Python 프로세스 전수 조회는 Windows WMI 권한 거부로 확인 불가해 다른 인터페이스의 실제 노출 범위는 PASS가 아니다. 기본 서버 실행 예시는 `127.0.0.1`; 공유 작업 토큰은 사용자 인증/작업별 권한이 아니므로 사내망 다중 사용자 공개 전 인증·권한·TLS/방화벽이 필요하다. 디스크 사전 여유 검사만으로 동시 사용/실제 고갈을 막지 않으며 동일 OS 계정의 파일 교체 TOCTOU, 실제 디스크 고갈·강제 종료 미검증. OSV 네트워크 의존성 취약점 조회는 기존 연결 실패 기록대로 BLOCKED. Rocky/Podman·실제 Linux FFmpeg/권한/폰트, Chrome 94, ARM64는 미실행.
- 제품 코드 변경 없음. 새 보안 시스템·데이터·배포 방식은 만들지 않았다. 다음 조치는 CSV의 승인된 원본 확인 및 복구 결정, 실제 배포 Host/proxy와 사내망 접근 경계 확인, 승인된 네트워크에서 SCA, 대상 Rocky 환경의 오프라인 검증이다.

## 2026-10-20 실제 브라우저 E2E 회귀

- 환경/격리: Windows 11, Chrome **155.0.8059.85**, `지정 Conda 환경` (Python 3.12.15). 기존 Chrome/CDP 스크립트는 격리된 `test_runs` DB·작은 합성 미디어·합성 CSV만 사용했다. 실제 Whisper 추론과 운영 자료 접근 없음.
- 재현·수정 1건: `video_review_browser --stage 11`의 360×768 화면에서 자막 목록 높이가 108px이었다(가로 overflow 없음). 480px 이하 CSS에 목록 `min-height:120px`만 적용했다. 이후 `video_review_browser --stage 10` 9개, `--stage 12` 9개 전부 PASS; 수정 후 360×768 영역 120px 및 360×640 짧은 화면 검사도 통과했다.
- PASS: `generation_control_browser` 18개(시작·정지·복구·오류·주요 폭·예외 없음); `batch_download_browser --formats txt srt vtt smi mp4` 23개(개별/ZIP·작업 전환·이력·취소·5개 출력·1800/1440/1280/900/480/360 폭·콘솔); `stability_browser` 17개(저장 중 추가 입력·중복 저장·실패·합성 IME·실 revision 충돌); `segment_editor_browser` 50개(구간 병합/분할/추가/시간·Undo·CSV 교정·원본 비교·공백·짧은 MP4·반응형). 구간 편집 첫 시도는 영상 currentTime assertion에서 실패했으나 메타데이터 준비 race였고, 제품/test 코드를 바꾸지 않은 재실행에서 currentTime 입력 포함 50개 모두 통과했다.
- 부분 실패/미검증: stage 11의 두 번째 실행에서는 반응형 assertion까지 통과했지만 이후 오래된 테스트가 현재 UI에 없는 `#interval-custom` 입력을 참조해 중단됐다. 현재 모델/구간 UI는 auto/adaptive/5초/10초이며 테스트가 과거 custom 입력을 가정하므로 해당 테스트 결과를 PASS로 세지 않았다. `review_tools_browser`도 현재 DOM에 없는 `data-review-tool=quality`/`split` 버튼을 클릭하려다 중단했다. 현행 마크업에는 TXT 원문 도구만 있어 해당 오래된 quality/split 팝오버 검증은 미실행으로 남긴다. assertions는 수정·완화하지 않았다.
- 미검증: Chrome 94 실기, OS 수준 물리 IME, 위 stale test가 기대하는 quality/split 팝오버와 stage11 후속 assertion, 전체 경로의 WCAG 포커스 감사. 통과한 브라우저의 console/runtime exception 확인은 각 보고서 범위에 한한다. 제품 변경은 모바일 자막 목록 최소 높이 CSS 한 건이며 README/NEXTSTEP에 기록한다.

## 2026-10-20 자막 출력물 정합성 최종 검증

- 환경/대상: 지정 Conda Python `지정 Conda 환경`; 기존 합성 영상·격리 SQLite 테스트 fixture만 사용. 운영 DB/영상/원본 자막 변경 없음.
- PASS 6개, 11.309초: SMI 한글·영문/특수문자 escape·여러 줄 및 공백 종료, 저장 revision의 네 형식 다운로드와 preview 동일성, 각 형식 ZIP 파일 바이트가 동일 저장본 serializer 결과와 일치, MP4의 captions.srt가 저장 SRT와 일치, 기존 MP4 캐시 재사용/새 revision 재생성, `0~2초` 및 `12~14초` 구간과 10초 공백의 TXT/SRT/VTT/SMI 타임라인 보존.
- 기존 선택 fixture에 영문 문장이 없어, 변경 없이 일회성 합성 serializer probe도 실행했다. 한글+`English`+태그/앰퍼샌드+2줄 입력을 TXT/SRT/VTT/SMI에 각각 넣고 본문·escape·줄바꿈 보존 assertion 네 형식 모두 PASS.
- 실제 렌더: 짧은 합성 영상 FFmpeg MP4 렌더·디코딩 테스트 통과. 렌더 실행 도중 다른 저장 revision이 생긴 경우 진행 중 렌더는 요청 snapshot을 유지하고 새 revision에서 다시 렌더되는 경로도 확인했다. 원본 영상 hash 보존 assertion 포함.
- 테스트별: `SAMIFormatTests.test_unicode_multiline_escaping_and_gap_end_clear` PASS; `FourFormatAPITests.test_save_all_downloads_and_preview_content_match` PASS; `FourFormatAPITests.test_four_tab_edits_do_not_change_mp4_saved_srt_or_original` PASS; `BatchDownloadTests.test_four_formats_sorted_saved_revisions_download_and_cleanup` PASS; `BatchDownloadTests.test_mp4_snapshot_reuse_rerender_failure_and_download` PASS; `HelpersTests.test_exact_ten_second_gap_is_preserved_in_all_text_formats` PASS. FAIL/BLOCKED 없음. MP4 테스트의 `ERROR:root` 로그는 의도적 렌더/ZIP 실패 경로 주입이며 해당 assertion은 통과했다.
- 한계: Whisper 인식 타임스탬프의 실제 정확도, 다른 플레이어에서의 렌더 결과, 장시간·대용량 다운로드는 이번에 검증하지 않았다. 제품 코드 변경 없음.

## 2026-10-20 백엔드·SQLite 최종 회귀

- 환경/격리: `지정 Conda 환경` (Python 3.12.15), Windows 11. 운영 DB·기존 작업을 사용하지 않고 기존 테스트의 임시 SQLite/합성 파일만 사용했다. 애플리케이션 코드 및 테스트 assertion 변경 없음.
- PASS, 핵심 85개: `test_checkpoints`+`test_batch_control` 20, `test_reset_jobs` 10, `test_segment_edits` 6, `test_app` 10, `test_batch_download` 8, `test_four_formats` 9, `test_worker_recovery`+`test_worker_render_limits` 9, `test_upload_guard` 10, `test_ffmpeg_platform` 3. 총괄 실행 51.052초, `OK`.
- PASS, 저장 무결성/호환성 추가 24개: `test_security_integrity` 14, `test_sentence_segmentation` 10. 총괄 실행 24.010초, `OK`. 두 명 동시 동일 revision 저장은 한 건만 성공하고 나머지는 409였으며, snapshot 생성 실패는 저장과 revision을 롤백했다. 구형 SQLite 스키마의 additive migration 후 기존 저장본·원본·revision 유지, 구형 API 및 기본 segmentation 설정도 합성 DB에서 확인했다.
- 확인된 동작: 저장 충돌·중복 시작/재시작·취소·재기동 복구·원본 불변·오류 응답 계약·업로드 오류 정리·ZIP/MP4 snapshot 및 기존 결과 보호가 포함됐다. 기존 짧은 합성 MP4 렌더 경로도 테스트에서 실행했다. Whisper 관련 worker/checkpoint는 mock 합성 추론이며 실제 모델 추론 결과로 분류하지 않는다.
- 로그 분류: `ERROR:root`/`WARNING:root`는 rollback, 실패 후 복구, invalid input, 공간 제한 등을 주입한 테스트에서 예상된 로그였고 해당 테스트는 모두 `ok`; unittest의 실패·오류는 0이다. BLOCKED 없음.
- 남은 위험: 실제 운영 DB에서의 마이그레이션은 수행하지 않았고 production 복사본도 테스트하지 않았다. 실제 Whisper 추론/정확도·native 자원, 전원 차단 및 실제 디스크 고갈, 별도 프로세스/네트워크 장애 시 경합은 이번 회귀의 범위가 아니다. DB/API 계약은 테스트 fixture 기준으로만 호환성을 확인했다.

## 2026-10-20 Windows·Rocky Linux·오프라인 검증

- Windows 실측 환경: Windows 11 10.0.26100, Miniforge `subtitle-ai` Python 3.12.15 64-bit AMD64, SQLite 3.53.4, faster-whisper 1.2.1, av 18.1.0. `pip check` 통과. Rocky/Chrome 94/Podman은 이 환경에서 실행하지 않았다.
- 현재 OS에서 확인: `tests.test_ffmpeg_platform`, `tests.test_static_assets`, `tests.test_upload_guard`, `tests.test_four_formats` 합계 28개 통과. 기존 FFmpeg Windows 번들 9.0.2가 선택되고 `subtitles`/`ass`(libass) 필터가 존재했다. 격리 임시 폴더의 198자 한글·공백·특수문자 SQLite 경로에서 DB 생성 및 한글 UTF-8 왕복 성공. 앱이 경로 부모 디렉터리를 생성했고 테스트 프로세스가 해당 임시 위치에 쓸 수 있었다.
- 오프라인/정적 리소스: HF 오프라인 플래그를 설정하고 로컬 `models/small` 존재 및 `local_files_only=True` 코드 경로를 확인했다(이번에는 모델 로딩·추론을 하지 않아 오프라인 추론 PASS가 아니다). `tests.test_static_assets`에서 루트·하위 경로의 로컬 CSS/JS/폰트 MIME·대소문자·ETag 검증 통과. 프런트엔드의 `http(s)` 문자열은 SVG namespace URI뿐이고 외부 CDN/폰트 참조는 없었다. 오프라인 Chrome 브라우저 검사는 Chrome GPU 프로세스 fatal 종료로 실패하여 UI 외부요청 검사는 BLOCKED다.
- 범위 밖/미검증: Linux 경로·대소문자 구분 파일시스템, chmod/서비스 계정·SQLite 잠금, Linux FFmpeg 실행/코덱/한글 글꼴, Rocky 9/10 wheel과 CPU 명령어 호환, 모델 오프라인 실제 로딩, 서버 복구·사내망 방화벽/접근통제, Podman 볼륨·SELinux, ARM64. 이번의 `test_ffmpeg_platform` Linux 분기는 mock이며 Rocky 검증이 아니다. Chrome 94도 실기 PASS가 아니다. 현재 확인은 Windows AMD64 한 대에 한정된다.
- Rocky 후속 재현(대상에 이미 준비된 도구/패키지만 사용, 설치·다운로드하지 말 것): `cat /etc/rocky-release; uname -m; python3 --version; python3 -m pip check; command -v ffmpeg; ffmpeg -hide_banner -filters | grep -E ' subtitles | ass '`; `python3 -B -m unittest tests.test_ffmpeg_platform tests.test_static_assets tests.test_upload_guard tests.test_four_formats -q`. 승인된 서비스 계정으로 격리 경로를 지정하고 `test -w "$SUBTITLE_WORKSPACE_ROOT"` 및 해당 경로 아래 한글 파일명 SQLite 쓰기/삭제 테스트를 수행한다. `HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1` 상태에서 로컬 모델만 로드하고 짧은 합성 음성 1회로 확인한다. 그 뒤 loopback 단일 worker로 서버를 시작해 `/api/config` 상태 코드와 assets/font를 확인하고 Ctrl+C 종료 및 재시작 후 작업 복구를 확인한다. 외부 DNS/인터넷은 차단된 상태로 검사한다.
- Podman은 이미지/Containerfile을 새로 만들지 않고 별도 배포 승인 후에만 검증한다: 기존 승인 이미지 digest, 비특권 서비스 사용자, 제한된 호스트 포트/loopback, 전용 데이터 볼륨의 UID/GID·`:Z` SELinux 라벨, 재시작 후 같은 격리 작업 복구, 종료 유예 및 로그/외부 통신 정책을 확인한다. 실제 Rocky/Podman 검증 전까지 배포 가능 판정은 보류한다. 제품 코드 변경 및 패키지 설치는 없었다.

## 2026-10-20 프론트엔드 성능 검사

- 환경/범위: Windows Chrome **155.0.8059.85**, Python 테스트 실행 파일은 `지정 Conda 환경`. 300개 합성 자막, 앱 격리 저장소, 기존 Chrome stage 12 플레이어 회귀를 사용했다. 실제 영상/Whisper 추론은 실행하지 않았다.
- 재현 및 수정 1건: video `timeupdate`마다 현재 자막을 찾는 것 외에도 모든 `.cue-jump` 버튼의 `disabled` 값을 전부 다시 쓰던 중복 O(n) 작업을 확인했다. seek/정지/종료/loadedmetadata 때만 버튼 상태를 갱신하고, 빈번한 timeupdate에서는 강조만 처리하도록 분리했다. 동일 300행에서 100 이벤트씩 20회 묶은 JS elapsed 중앙값/p95가 **9.6/11.2ms → 1.1/1.3ms**였다(중앙값 약 88.5% 감소). 이는 합성 Chrome 이벤트 dispatch 처리시간이며 실제 재생 전체 FPS/RSS 수치가 아니다.
- 분석/입력: `segment-editor.js`는 편집 분석을 350ms debounce 및 내용 key로 제한하고, 텍스트 input마다 전체 `renderResult()`를 호출하지 않는다. 저장 revision 캐시는 `quality-review.js` 모듈에 있으나 현재 브라우저 품질 UI 검사가 페이지와 불일치해 실사용 경로는 검증하지 못했다. 50,000개 합성 품질 분석은 약 **25.1ms → 24.1ms**로 사실상 동일하여 수정하지 않았다.
- 회귀: `tests.video_review_browser --stage 12` (Conda Python) 9개 확인 통과: 재생·seek·4탭 시각/강조·CC/트랙·편집/취소/저장·빠른 전환/SSE 및 콘솔/원본 보존. 실제 Whisper inference 없음.
- 테스트 한계: `tests.quality_browser`는 28개 분석 경계/대량 50,000건 계측을 실행했으나 기존 UI 검사 `type_counts`에서 중단됐다. 현재 페이지의 `#quality-filter` 옵션이 비어 있어 이 검사는 현재 UI와 불일치하며 해당 브라우저 UI assertions를 PASS로 세지 않았다. 200% 확대·50,000행 DOM 렌더·장시간 메모리/리스너 누수는 미측정이다. 임시 계측은 제거했고 테스트 코드 수정은 남기지 않았다.

## 2026-10-20 테스트 환경·결과 신뢰성 감사

- 기본 셸 `python`은 `기본 Python 3.12 인터프리터`이며 FastAPI 등 모듈이 없어 이전 일부 테스트 수집이 실패했다. 지정 Conda `지정 Conda 환경`에는 의존성이 준비되어 있었다. 과거 기록에 Python 경로가 없으면 소급 추정하지 않고 `환경 확인 불가`로 분류한다.
- Conda에서 체크포인트·작업 제어·초기화·편집/저장·앱/MP4·ZIP·worker·업로드·FFmpeg 플랫폼 관련 **85개** 회귀 통과. 별도 기존 5.013초 합성 클립 실제 small CPU/int8 smoke 1회: 로딩 1.841초, 추론 2.757초, 구간 1개. 회귀는 주로 격리 DB/합성 입력/Mock 모델이며 실제 모델 smoke는 정확도 확인이 아니다.
- 세 범주와 상세 명령, 과거 기록의 환경 추적 한계 및 미검증 범위를 [TEST_VALIDATION.md](TEST_VALIDATION.md)에 정리했다. README의 과거 집계와 Chrome 94 표현을 현행 판정과 구분했다. 운영 데이터/모델/DB 변경 및 패키지 설치 없음.

## 2026-10-20 파일 입출력·FFmpeg·디스크 검사

- 환경/의존성 확인: 셸 기본 `python`은 `기본 Python 3.12 인터프리터` (Python 3.12)이며 `fastapi`, `starlette`, `av`, `numpy`, `faster_whisper`, `uvicorn`, `httpx`, `multipart`, `psutil`이 모두 import 불가였다. 그래서 첫 시도에서 `tests.test_upload_guard`와 `tests.test_batch_download`는 `ModuleNotFoundError: No module named 'fastapi'`로 수집되지 않았다. 지정 Conda `지정 Conda 환경`에는 위 모듈이 모두 설치되어 있었다. 임의 설치 없이 해당 환경에서 이어 검사했다. `Settings().ffmpeg()`는 저장소 번들 `tools/ffmpeg/bin/ffmpeg.exe`를 반환했고 파일이 존재했다.
- 기존 격리 테스트: Conda 환경에서 `tests.test_upload_guard`, `tests.test_ffmpeg_platform`, `tests.test_batch_download` 총 21개 통과. 업로드 임시 multipart spool 종료, 크기/공간 부족·중단 시 부분 파일 정리, ZIP의 디스크 파일 생성·1MiB 청크 복사·취소·실패·TTL 삭제 범위·MP4 결과 캐시 재사용을 확인했다. ZIP 응답은 1MiB 스트리밍이며 전체 응답을 메모리에 모으지 않는다. 대량 스트레스나 긴 영상 렌더는 실행하지 않았다.
- 재현 및 수정 1건: 개별 MP4 API는 `submit_render()`에 용량/예약 공간 한도를 넘기지 않아 `Worker.render()`가 블로킹 `wait()` 경로로 감시 없이 FFmpeg를 기다렸다. ZIP MP4와 달리 개별 렌더는 크기·디스크 한도 및 cooperative stop 점검이 빠지는 경로를 코드와 격리 fake-process 테스트로 확인했다. 개별 렌더도 기존 `SUBTITLE_BATCH_MAX_MB`/`SUBTITLE_BATCH_RESERVE_MB` 한도를 전달하고, 250ms polling 중 취소·크기·여유 공간을 확인하도록 했다. 합성 FFmpeg가 11B partial을 쓰고 제한이 10B인 동일 조건에서 수정 전 로직은 wait 완료 후 11B를 final로 확정했지만, 수정 후에는 즉시 실패 처리·프로세스 종료·partial 11B 제거(final 0B)했다. free=9B/reserve=10B 조건도 수정 후 즉시 실패하고 partial을 제거했다. 이는 mock 파일 동작 비교이며 실제 렌더 성능 측정은 아니다.
- 회귀: `tests.test_worker_render_limits`, `tests.test_worker_recovery`, `tests.test_app`, `tests.test_four_formats` 28개 통과. 기존 실제 2초 합성 영상 FFmpeg 렌더 및 원본 불변 테스트 포함. 앞서 실행한 업로드·FFmpeg 플랫폼·batch ZIP 21개도 전부 통과했다. 대용량 파일·실제 디스크 고갈·강제 프로세스 종료는 시험하지 않았다.
- 보존/미검증: 업로드·ZIP·MP4 파일 삭제 정책과 저장 구조는 바꾸지 않았다. 업로드 원본 및 기존 완료 렌더 삭제 없음. 모델·사용자 데이터·운영 서버 미접촉. 반복 다운로드의 OS/프록시 캐시 정책과 운영 규모 디스크 증가량은 측정하지 않았다.

## 2026-10-20 Whisper·작업 큐 자원 검사

- 범위/환경: Windows 11 10.0.26100, Python 3.12.10, 논리 CPU 6개. 운영 DB/서버/모델을 건드리지 않았고 Whisper 추론·모델 다운로드·장시간 작업은 실행하지 않았다. 현재 `av`, FastAPI, Uvicorn, NumPy, faster-whisper가 없어 앱·실제 모델 테스트는 실행 불가했다.
- 모델 로딩/재사용: `Worker.load_model()`은 최초 작업에서 lazy-load하며 `model_key=(이름, repo, 경로, model.bin 크기/mtime)`가 같으면 같은 객체를 재사용하고, 달라지면 단일 `self.model` 참조를 비우고 GC 후 바꾼다. CPU/int8, `local_files_only=True`, 설정된 `cpu_threads`는 코드에서 확인했다. fake constructor로 10회 요청·같은 키 재호출을 검사해 모델 mock 생성 5회, CPU/int8 옵션, 키 전환 시 이전 객체 교체를 확인했다. 실제 모델 로딩/재사용 시간 및 실제 CTranslate2 compute type은 측정하지 않았다. 이전 `test_runs/stage3-small-smoke-20261020/report.json`의 5.013초 입력/elapsed 7.843초는 로딩과 추론 구분이 없어 비교 기준으로 쓰지 않는다.
- 큐/격리: Worker는 전용 스레드 1개와 FIFO `queue.Queue`를 사용한다. 합성 mock 작업 5개에서 처리 순서 FIFO, 최대 동시 실행 1을 확인했다. 각 job은 자신의 모델/옵션/세그먼트 목록을 사용하고 체크포인트 identity도 job·입력 해시·모델 파일·옵션에 묶인다. 다른 job 결과와 섞이는 징후는 없었다. 모의 검증이며 다중 프로세스 운영은 범위 밖이다.
- 재현 및 수정 1건: 작업별 `Worker.activity`에 완료된 job의 phase/progress가 계속 남는 누적을 mock job 500개에서 재현했다. 수정 전 500개 항목, 얕은 자료 크기 합 249,500B, `tracemalloc` current allocation 증가 175,148B였다. 완료 상태는 Store에서 산출되므로 batch queue item 종료 시 activity를 비우도록 최소 수정했다. 같은 500 mock job 후 항목 0, 얕은 크기 0B, Python current allocation 증가 39,537B였다. 이 차이는 mock Python allocation이지 RSS/native 모델 메모리 절감 주장이 아니다.
- 회귀: `tests.test_worker_recovery.WorkerRecoveryTests` 6개 통과(기존 5개 복구/후속 작업 + 완료 telemetry 해제 및 Store terminal status assertion). 전체 `tests.test_worker_recovery`는 진행 조회 사례가 `av` import에서 막혔다. `tests.test_korean_turbo`는 FastAPI 미설치, checkpoint/batch-control 전체 회귀는 NumPy/FastAPI 의존성 부재로 이번 실행 BLOCKED. 기존 `test_runs/generation-control-20261019-112610/report.json` 14개 합성 decoder UI 항목 및 과거 139개 통합 회귀 기록은 과거 결과로 구분하며 이번 재실행 PASS로 취급하지 않는다.
- 취소·실패: 코드상 `finally`에서 generator `close()`를 시도하고 현재 세그먼트 list를 clear하며 로컬 참조를 해제한다. 실패 복구 후 queue worker가 다음 항목을 받는 현재 mock 회귀가 통과했다. 체크포인트 캐시는 재시도를 위해 실패 시 유지될 수 있고 완료 후 정리되는 정책이므로 즉시 삭제하지 않았다. stop 중 generator close·서버 재시작 복구의 전체 회귀는 이번 런타임에서 재실행하지 못했다.
- 판단: 성능·정확도에 영향 있는 모델 로딩/CPU 사용/실제 반복 메모리는 측정 불가이며 그 개선을 주장하지 않는다. 재현된 비정상 작업별 telemetry 누적 1건만 수정했다. 대형 모델 반복 로딩, GPU/신규 queue/패키지, 병렬 처리, 모델 교체는 하지 않았다. README는 모델/큐 설명과 과거 FFmpeg 상태 문구를 현행화했다.

## 2026-10-20 성능 기준선 측정 (격리 합성 저장 경로만 측정)

- 환경: Windows 11 10.0.26100, Python 3.12.10, 논리 CPU 6개. 격리된 임시 SQLite, 합성 작업 1개·짧은 한글 자막 20개, Whisper 미실행. `perf_counter_ns`로 지연, `process_time_ns`로 테스트 프로세스 CPU, Windows `GetProcessMemoryInfo`로 메모리, 임시 폴더 파일 크기 합으로 디스크 footprint를 측정했다.
- 20회 `Store.save` 중앙값 **15.0037ms**, p95 **16.6017ms**. DB 저장 함수만 측정했으며 HTTP/API 응답시간은 아니다. TXT/SRT 직렬화는 각 50회: TXT 중앙값 **0.0034ms**/p95 0.0051ms/출력 616B, SRT **0.0557ms**/p95 0.0733ms/출력 1,284B.
- 이 시험 프로세스 총 측정 구간 wall **648.733ms**, CPU **328.125ms**. 계측 구간 전후 working set **24,682,496B → 29,515,776B**, 프로세스 lifetime peak **30,261,248B**. 격리 DB 관련 파일은 측정 전 73,728B, 반복 저장 중 샘플 최대·종료 시 **167,936B**. 시스템 전체 디스크 I/O나 RAM 사용량으로 일반화하지 않는다.
- 서버 시작·첫 화면·대표 API 응답·브라우저 자막 DOM 렌더링은 미측정. 현재 Python 환경에 `av`, FastAPI, Uvicorn이 없어 앱 서버를 시작할 수 없고 Chrome 통합 계측도 불가했다. 수치를 추정하지 않았다.
- 비교 가능한 기존 기록은 없음. README 보관본의 50,000개 합성 자막 품질 분석 23.2/26.3ms는 다른 함수·입력 규모의 단일 실행이므로 이번 측정과 비교하지 않는다. 현재 측정에서만 보면 SQLite 저장 경로가 TXT/SRT 직렬화보다 큰 시간 후보지만, 20개 자막·한 PC에서의 함수 경계 측정이므로 실제 사용자 병목으로 단정하지 않는다. 추가 병목은 측정 공백 때문에 선정하지 않았다.
- 제품 코드·최적화·사용자 데이터·운영 프로세스 변경 없음. README 변경 없음. 다음 단계에서는 필요한 의존성이 이미 있는 격리 환경에서 앱 시작·HTTP·DOM 계측을 반복 측정하고, 같은 fixture와 방법으로 비교한다.

## 2026-10-20 다운로드·작업 이력 및 화면 품질 (현재 브라우저 검증 BLOCKED)

- 현재 실행 시도: `python -B -m tests.batch_download_browser --formats txt`가 격리 서버의 `/api/config` 준비를 기다리다 실패했다. 원인은 `backend.app.main` import 시 `ModuleNotFoundError: No module named 'av'`이며, 이번 세션에서 Chrome UI를 실행·검증하지 못했다. 제품 수정은 하지 않았다.
- 참고 가능한 기존 격리 Chrome 보고서 `test_runs/batch-download-browser-20261014-145030-7592/report.json`: TXT/SRT/VTT/SMI/MP4 ZIP 실다운로드 및 정렬·저장본·제외 항목·확인 단계, 개별 SRT 다운로드, 편집 취소 후 보존, Escape 닫기, 1800×900부터 360×768까지 일부 버튼/메뉴 배치를 통과했다. 과거 실행이며 작업 이력 복구·삭제 확인 UI를 검증한 증거는 아니다.
- `test_runs/four-formats-20261013-142715/report.json`은 네 형식 개별 다운로드 내용·시각과 MP4 렌더 파일을 확인했다. `test_runs/quality-20261015-163350/report.json`은 1920/1366/768/375 문서 폭 등 일부 반응형 품질 UI를 기록했다. `test_runs/design-final-20261013-105956/report.json`은 1440/1280/1024/900/480/360폭을 검사했다. 이 보고서들은 과거 fixture 결과이며 이번 요구 폭/화면 조합의 현재 실행 결과가 아니다.
- 미검증/후속: 이번 실행에서 작업 이력·복구·삭제 확인, 로딩/실패/취소/중복 클릭 및 버튼 문구 일치, 200% 확대, 요청한 1920×1080·1366×768·1280×720·768px·375px 조합, 키보드 포커스 이동·화면낭독기 이름·오류 안내, `prefers-reduced-motion`, 긴 파일명/자막 및 WCAG 2.2 AA 적합성은 확인하지 못했다. WCAG 적합 판정은 하지 않는다.
- 기존 미커밋 변경은 보존했고 이번에 재현된 제품 결함은 없다. README 동작 변경은 없으며 이 기록만 반영한다. 의존성이 준비된 기존 앱 환경에서 다운로드/이력 브라우저 검사와 지정 뷰포트·200% 확대·키보드 검사를 재실행한다.

## 2026-10-20 자막 편집·저장 UI 안정성

- 기존 저장 안정성 근거 `test_runs/stability-20261019-153304/report.json`의 17 assertion은 지연 저장 중 추가 입력 보존, 중복 저장 차단, 실패/실 revision 충돌/취소, 합성 IME 조합, 조합 중 구조 초안 보존, 정상 저장·4형식, 사전 후보 클릭 및 원본 비교를 통과했다. 물리 IME는 시험하지 않았다. 해당 `tests.stability_browser`는 이번 재실행에서 `av` 미설치 import 오류로 BLOCKED였다.
- 격리 임시 SQLite의 `tests.test_segment_edits` 핵심 5개 테스트를 개별 실행해 병합 저장·원본 보호·4형식, 구조 미리보기의 읽기 전용 동작, 분할/추가/이후 텍스트 저장, SRT/VTT/SMI gap 보존, 충돌·잘못된 시간/겹침 거부가 모두 통과했다. 운영 DB·사용자 데이터는 사용하지 않았다.
- 이번에 고른 기존 누락 상황은 `<img src=x onerror=...>` 같은 실행 가능한 HTML 입력의 실제 브라우저 표시다. 프론트엔드 렌더 경로는 `textContent`/텍스트 노드 생성이며 `innerHTML` 등 HTML 주입 sink 검색은 발견되지 않았지만, 활성 payload의 브라우저 assertion은 `av` 부재로 실행할 수 없어 PASS로 기록하지 않는다.
- 기존 미커밋 `frontend/segment-editor.js`의 조합 중 baseline 보존 수정 및 `tests/stability_browser.py`의 해당 회귀 확장은 수정·staging하지 않았다. 이번 작업에서 새 프론트엔드 결함은 재현되지 않았다. 물리 IME와 active XSS payload 브라우저 검증은 미완료이며 README 동작 변경은 없다.

## 2026-10-20 플레이어·CC·자막 탐색 UI (기존 격리 회귀 재사용)

- 이번 작업에서 새 테스트 실행이나 제품 수정은 하지 않았다. 범위를 이미 덮는 격리 fixture 보고서를 확인해 중복 실행을 줄였다. 실제 Whisper 추론은 이 회귀에서 수행하지 않았다.
- `test_runs/segment-editor-20261019-153252/report.json`: 합성 구간 0–2초/12–14초, seek 시 2.05·6·11.9초 공백, 2초 cue의 끝 경계 제외, 정지 중 공백, 2배속 재생 중 다음 cue 진입 및 CC 켜기/끄기 assertion을 통과했다. 따라서 2–12초 공백에 다음 자막이 표시되지 않는 UI 회귀 근거가 있다.
- `test_runs/video-review-stage12-20261020-091240/report.json`: 재생/정지/seek, 네 형식 탭에서 현재 시각과 강조 행 일치, cue 클릭 후 seek·재생, follow-caption 스크롤, CC 문구와 native VTT track 동기화, 탭/편집 중 playhead 보존, 빠른 영상 전환 후 CC 및 리소스 동기화, runtime 오류 없음 assertion을 통과했다. `whisper_inference_run`은 false다.
- `test_runs/review-tools-20261015-165446/report.json`: 품질 검토·TXT·분할 도구 팝오버 열기/닫기, X·바깥 클릭·ESC, 키보드 열기와 포커스 복귀, 도구 내부 스크롤, 품질 항목 선택 후 영상 이동 assertion을 통과했다. 자막 목록 스크롤/follow-caption 동작도 stage12 회귀에서 검사했다.
- 실제 신고 영상에서 발생한 조기 자막 표시가 Whisper 원본 시각에서 시작됐는지는 여전히 미검증이다. 위 증거는 합성 시간축의 UI 회귀로 한정한다. 이번 작업에서 재현된 UI 결함은 없다.

## 2026-10-20 모델·분할 옵션·추론 상태 UI (BLOCKED)

- 코드 확인: `/api/config`의 모델 목록으로 선택 UI를 구성하며 현재 설정은 `small`, `medium`, `large-v3`, `turbo`다. 각 모델의 로컬 준비 여부가 선택 및 시작 조건에 반영된다. 분할 UI는 기본 `auto`, `adaptive`, 5초, 10초이며, 기존 `sentence` 모드는 해당 작업을 열 때만 호환 옵션으로 표시한다. 기존 작업 선택 시 모델·분할 설정을 복원한다.
- 시작 버튼은 빈 작업·미준비 모델·잘못된 시간·진행 중 요청/작업 스레드 오류에서 비활성화되며, `start()`도 `state.busy`를 검사한다. 진행률 표시는 서버가 확인한 값만 반영하고 종료 전 100%를 표시하지 않는다. SSE는 현재 batch ID만 적용하며 자막 응답은 요청 version과 선택 ID가 여전히 일치할 때만 적용한다.
- 이번 환경의 재실행: `tests.generation_control_browser`는 `numpy` import 실패, `tests.progress_status_browser`는 API 서버 준비 실패로 BLOCKED. `tests.test_adaptive_segmentation`도 `fastapi` import 실패. 따라서 모델 실제 가용 목록, 옵션 전환/설정 복원, 중복 클릭, 실패·완료 상태, SSE 및 늦은 응답 race는 이번 실행에서 PASS가 아니다.
- 참고 가능한 이전 격리 증거: `test_runs/generation-control-20261019-153241/report.json`의 18개 mock Chrome assertion은 대기→실행→일시중지/재개, SSE 재연결, 버튼 상태, 종료·초기화 문구, 예외 부재를 통과했다. 현재 실행 결과와 구분한다. 자동화에는 빠른 이중 시작 및 늦은 응답의 다른 작업 덮어쓰기 assertion이 없어, 의존성 복구 뒤 이 두 시나리오를 보강·검증한다.
- 이번 작업에서 제품 코드는 수정하지 않았다. README 변경은 없다. 실제 Whisper 추론은 수행하지 않았다.

## 2026-10-20 업로드·작업 목록 UI (부분 수정, 검증 BLOCKED)

- 기존 `tests.video_review_browser`의 업로드 assertion은 파일 input 등록 후 대기 상태·비자동 시작, 폴더의 중첩 경로·`video2`/`video10` 자연 정렬, 드롭 등록을 확인한다. 해당 자동화는 `av` import 오류로 실행되지 않았다. FastAPI/API 테스트도 이 Python 환경에는 `fastapi` 등 필수 모듈이 없어 실행할 수 없다. 연속 클릭·빠른 작업 전환·등록 취소, 빈 선택, 실제 업로드 진행/오류 UI, 크기 초과 브라우저 동작은 미검증이다.
- 재현된 안내 불일치 1건: 화면은 파일별 2,048MiB와 작업당 개수만 표시했지만 API는 한 번의 업로드 합계 8,192MiB 제한도 적용했다. API 구조는 그대로 두고 안내에 서버 설정의 합계 상한을 표시하도록 수정했으며, 기존 브라우저 검사에 설정값 일치 assertion을 추가했다. `MB` 표기는 실제 계산 단위에 맞춰 `MiB`로 고쳤다.
- 테스트 완료로 간주하지 않는다. 현재 가능한 검증은 브라우저/Python 자동화 실행이 환경 의존성 부족으로 BLOCKED이며 Chrome UI assertion은 미실행이다. Python 테스트 파일 문법 검사와 `git diff --check`는 통과했다. 업로드 계약 테스트를 실행할 수 있는 기존 앱 환경에서 `tests.video_review_browser --stage 1`, `tests.test_app`, `tests.test_upload_guard`를 재실행한다.

## 2026-10-20 첫 화면·정적 리소스 검증 (BLOCKED)

- 기존 `tests.test_static_assets`는 `fastapi` 미설치로 import 단계에서 실행되지 않았다. Chrome 실행 파일은 있으나 `av` 미설치로 격리 앱 서버가 시작되지 않아 첫 화면, 자산 로딩, 오류/외부 요청 및 초기 버튼·메뉴 목록을 브라우저에서 확인하지 못했다.
- 수정된 제품 코드는 없다. 원인 재현과 후속 실행을 위한 첫 화면 한정 Chrome 자동화는 `tests/first_screen_browser.py`에 두었다. `fastapi`와 `av`가 준비된 기존 프로젝트 환경에서 `python -B -m unittest tests.test_static_assets` 및 `python -B -m tests.first_screen_browser`를 실행하고, 기록된 결과를 갱신한다.
- Chrome 94 실기 검증은 수행하지 않았으며 PASS가 아니다. README 동작 변경은 없다.

## 2026-10-20 자막 파이프라인 3단계 후속 결과

- 완료: 합성·격리 데이터로 업로드→순차 Worker→추론 결과 검증→SQLite 원본/AI 분할/revision→검토→TXT/SRT/VTT/SMI·ZIP·MP4 경로를 확인했다. 관련 단위/API 112개와 최신 Chrome stage 12가 통과했다. `00:00~00:02`, `00:12~00:14` 공백 검증은 기존 결과를 재사용했고 브라우저 검사에서도 공백 중 활성 자막이 없었다.
- 수정: SSE가 `completed→completed` revision 변경을 놓치던 문제를 고쳤다. 읽기 화면과 VTT CC는 최신 저장본으로 갱신하며, 편집 중에는 외부 저장이 있어도 로컬 초안을 덮지 않고 revision 충돌로 보호한다.
- 수정: 완료 MP4 DB 행의 파일이 없거나 0바이트여도 캐시로 재사용하던 문제를 고쳤다. 무효 행은 실패 처리하고 같은 저장 revision으로 새 렌더를 만든다. 짧은 실제 MP4 생성·디코딩·자막 픽셀 검사를 통과했다.
- 실제 모델 제한 검사: 프로젝트 `models/small`을 CPU/int8/offline으로 로딩해 5초 클립을 추론했다. 로딩과 추론은 성공했지만 원시 구간 종료 6.98초가 입력 보고 길이 5.013초를 넘었다. 기존 생성 결과 시간 검증이 이를 저장하지 않는 정책은 유지한다. 이 값은 품질 또는 성능 대표값이 아니다.
- 보존: 운영 SQLite, 업로드/출력, 사용자 CSV, 모델·캐시, 백업 및 기존 미커밋 변경은 건드리지 않았다. 이번 변경과 무관한 `INTEGRITY_AUDIT.md`, `backend/app/config.py`, 이력 문서, `frontend/segment-editor.js`, `tests/stability_browser.py`, `docs/audit/`, `tests/test_ffmpeg_platform.py`는 staging하지 않는다.
- 다음 우선순위: 실제 신고 영상의 Whisper 원시 시각과 저장 시각을 읽기 전용으로 대조한다. 그다음 승인된 짧은 한국어 음성으로 네 모델 및 연속/체크포인트 재개 경계 품질을 비교한다. 실제 Chrome 94, Rocky Linux/Podman, 8GB 장시간·디스크 장애·전원 중단은 별도 환경에서 검증한다. 기존 운영 데이터의 영상 길이 초과 자막 1개는 격리 복사본에서 원인을 확인하기 전 자동 수정하지 않는다.

## 2026-10-19 보안·무결성 수정 후 재개 지점

- 완료: 저장 응답 스냅샷을 트랜잭션 안에서 구성, 실패 롤백·revision 동시 경쟁 검증. 생성 자막 시간/빈 내용 검증. 실패 체크포인트의 명시적 처음부터 재시도 확인과 원자적 상태 전환. ZIP 오류 복구 중 정리 오류 분리. DB 등록 영상 링크 경로 차단, 업로드 demuxer/file 프로토콜 제한, Origin 파싱 오류 403.
- 백업: `scripts/backup_workspace.py`의 SQLite 읽기 전용 온라인 백업·별도 복원·덮어쓰기 방지 검증. 운영 백업/복원 integrity/FK/revision/기본 시간 검사 정상, 논리 덤프 일치. **확장 검사에서 기존 영상 길이 초과 자막 1개 발견**. 운영 데이터는 변경하지 않았으므로 다음에 격리 복사본에서 해당 영상과 대조하고 별도 승인 후 수정 여부 결정.
- 실제 시험: 전체 167개(160 통과·7 skip), 후속 관련 50개 통과(신규 보안 14개 포함), 최신 Chrome 정적/편집/다운로드/재시도 확인·취소 47개와 생성 제어 18개 통과. 최초 범위 검증 실패는 2초 영상의 기존 합성 시간 픽스처를 바로잡은 뒤 통과. 상세 근거는 [기술 기록](docs/SECURITY_INTEGRITY.md), 로컬 `test_runs/security-integrity-*`와 해당 브라우저 report 참조.
- 남은 위험: 인증·사용자별 접근 제어 없음(사내망 공개 전 설계), 전체 의존성 CVE 조회 OSV 연결 실패, 일반 JSON 본문 크기 제한, 동일 OS 계정의 파일 교체 TOCTOU, ZIP 정리 실패 잔여 파일의 운영 정리 절차, 실제 Chrome 94/Linux/Podman·전원 장애·8GB 장시간 검증.
- 기존 작업 보호: CSV 복원, `config.py` FFmpeg OS 분기, `segment-editor.js` IME, `stability_browser.py`, 이력 문서·기존 감사 변경은 이번 수정과 분리한다. 실제 CSV·운영 데이터·로컬 감사와 테스트 산출물은 커밋 제외. 기존 운영 서버를 종료/재시작하지 않았다.
- 다음 순서: 기존 1개 시간 초과 원인 확인 → 인증/공개 범위 결정 → 승인된 네트워크에서 SCA → 잔여 P1/P2를 독립 재현 후 최소 수정. 신규 기능 개발은 이 잔여 항목과 혼합하지 않는다.

기준: **2026-10-19**, 현재 구조와 최근 커밋 `65f6605`(체크포인트·초기화), `069a625`(Chrome 94 사전 호환성)을 확인한 상태. 현재 안내는 [README](README.md), 이전 상세 구현 프롬프트와 일지 전체는 [보존 인수인계](docs/history/NEXTSTEP_before_cleanup.md)에 있습니다. 과거 계획을 신규 작업으로 그대로 재실행하지 않습니다.

## 1. 완료와 미완료 구분

- 구현·모의/격리 검사 완료: 수동 병합·분할·추가·시간 편집, 초안 Undo·취소·revision 저장, 시간 겹침 차단/상세 안내, 인라인 품질 검토, TXT 원문 도구 유지, CC 동작 문구, 체크포인트 중지·재개, stopped 작업의 확인 초기화, 좌우 제어 버튼.
- 코드 보완·최신 Chrome 검사 완료: 로컬 정적 파일 MIME/캐시/base·하위 경로, Chrome 94용 vh/Popover 대체 경로. **실제 Chrome 94와 Rocky Linux는 미검증**.
- 확인 완료: 합성 `00:00~00:02`, `00:12~00:14`의 공백은 SRT/VTT/SMI와 브라우저 활성 행에서 보존되고, TXT/SRT/VTT/SMI·ZIP은 최신 저장 revision을 사용함. 실제 신고 영상의 조기 표시가 Whisper 원시 시각에서 시작됐는지는 여전히 미확정이므로 화면 공백 회귀와 실제 인식 품질을 구분.
- 아직 제공하지 않음: 전체/작업별 용량 표시, 원본 영상만 삭제, 완료 작업을 포함한 일반 삭제/자동 보존기간, Linux·Podman 운영 배포, 로그인·사용자별 권한.

## 2. 먼저 보호·검토할 미커밋 작업

정리 시작 시부터 있던 다음 변경은 이번 파일 정리와 분리해서 보존합니다. 실제 최신 목록은 `git status`로 다시 확인합니다.

- `backend/app/config.py`: FFmpeg OS 분기.
- `frontend/segment-editor.js`, `tests/stability_browser.py`: IME 저장 응답 경합 보완.
- `tests/test_ffmpeg_platform.py`: 미추적 플랫폼 검사.
- `backend/dictionaries/korean_terms.csv`: 미추적 실제 사용자 사전. 임의 삭제·내용 수정·커밋 금지. 새 clone의 사전 배치 정책 필요.
- `INTEGRITY_AUDIT.md`: 기존 감사 후속 보완.
- 이전 README/NEXTSTEP의 미커밋 내용은 `docs/history/*_before_cleanup.md`에서 그대로 보존하며 이번 정리 커밋에는 포함하지 않음. 원래 경로 대비 변경 patch도 로컬 `test_runs/cleanup-20261019/`에 보존.

## 3. 권장 다음 순서

1. README·이 문서·git status/diff/log 확인. 실행 중 서버를 종료하지 말고 테스트 저장소를 격리.
2. 위 안정성 미커밋 변경을 개별 검토하고 IME 지연 응답·실제 Windows 한글 조합·FFmpeg 플랫폼 모의 검사를 실행. 사용자 사전은 staging 제외.
3. 짧은 승인된 한국어 음성에서 연속 추론과 반복 중지/체크포인트 재개의 경계 발화·누락·중복·절대 시각을 비교. 긴 교육영상 전체 재추론 금지. CPU 시간/RSS·오디오 캐시 사용량 측정. 현재 모의 호출 범위 검사가 음성 품질을 증명하는 것은 아님.
4. Chrome 94.0.4606.81 실기에서 신규 프로필·root/하위 경로·CSP/MIME·로컬 폰트/이미지·TXT 도구·모달·IME·CC·저장·다운로드 확인.
5. 대상 Rocky Linux/Python/CPU 조합과 승인된 오프라인 wheel/모델/FFmpeg/폰트 준비. Podman은 설계·볼륨 권한·SELinux·단일 Worker·종료 대기·인증부터 검증. 배포 완료로 기록하지 않음.
6. 별도 승인 후 용량 관리·안전 삭제 설계. 기존 stopped 초기화의 보호 정책을 일반 삭제에 무조건 확장하지 않음.

## 4. 남은 회귀 체크리스트

- [ ] 실제 한국어 체크포인트 경계 발화 및 반복 재개 품질, CPU/RSS·저장공간
- [ ] 물리 Windows IME 저장 중 조합·지연 응답·실패·충돌·추가 입력 보호
- [ ] 초기화 도중 프로세스 종료/권한·디스크 장애의 격리 환경 복구 확인
- [ ] 원본 비교의 복잡한 구조 편집 정렬과 조기 표시 신고 원본 읽기 전용 조사
- [ ] Chrome 94 실기·Rocky Linux·폐쇄망 의존성·Podman 검증
- [ ] 새 clone에서 CSV·모델·FFmpeg·테스트 fixture 별도 준비 절차 재현
- [ ] 오래된 브라우저 검사들의 과거 fixture/과거 UI 의존성 분리 (현시점 삭제 금지)

## 5. 재개 프롬프트

> README.md, NEXTSTEP.md, docs/FILE_AUDIT.md와 Git 상태·최근 diff를 먼저 확인하세요. docs/history는 과거 근거이며 해당 계획을 현재 미구현으로 가정하지 마세요. 체크포인트·초기화·구간 편집은 이미 구현되어 있으므로 재작성하지 않습니다. 기존 CSV·IME·FFmpeg·감사 문서의 미커밋 변경을 보호하고, 이번에 사용자가 지정한 잔여 항목만 별도 DB/저장소에서 검증·최소 수정하세요. 운영 DB/영상/모델/CSV/백업을 변경·삭제하지 말고 기존 서버를 종료하지 마세요. 테스트하지 않은 Chrome 94/Linux/실제 음성 품질을 완료로 보고하지 마세요. 결과는 목적·원인·함수·검증·한계를 구분해 README와 이 문서에 반영하고, Git 작업은 해당 요청의 승인 범위를 따르세요.

## 6. 최근 검사와 파일 정리

Chrome 예방 검사: 정적 단위 6개, 최신 Chrome 45개, Popover 미지원/dvh 제외 검사 47개, 생성 제어 18개 통과. 이는 실제 Chrome 94 검증이 아닙니다. 파일 정리의 최신 실행 결과·이동/삭제 목록·보존 이유는 [파일 감사](docs/FILE_AUDIT.md)에 기록합니다. 과거의 11:30 중단/14:00 재개 메모는 현재 작업 지시가 아닌 보존 이력입니다.

## 7. 모델 폴더 통합 — 2026-10-19

운영 Small/Medium/Large-v3/Turbo를 `models/<ID>`에 모았습니다. 캐시 링크는 실제 파일로 복사하고 해시·mtime·revision을 보존했습니다. 기존 Small/캐시/한국어 실험 모델은 삭제하지 않았습니다. 현재 Worker가 네 로컬 폴더의 절대 경로를 전달하며 경로 하드코딩/추론 옵션 변경은 없습니다. 자세한 경로·검증·이식 절차는 [모델 관리](docs/MODELS.md) 참조. 가중치와 로컬 manifest는 Git 제외입니다. 남은 검증은 실제 한국어 음성 품질·Rocky Linux 로딩이며 캐시 삭제는 별도 결정합니다.

## 8. 2026-10-19 작업 종료 및 2026-10-20 재개 안내

### 오늘 완료

- 3단계 범위를 FastAPI 저장·revision, 자막 시간 공백, 텍스트 출력과 ZIP 저장본 경로로 제한해 검증했다. 전체 재감사와 실제 Whisper 추론은 수행하지 않았다.
- 합성 자막 A `00:00:00.000~00:00:02.000`, B `00:00:12.000~00:00:14.000`의 10초 공백이 SRT/VTT에 유지됐다. SMI는 2초에 `&nbsp;`로 화면을 비우고 12초에 B를 표시했다. TXT의 한국어·특수문자와 텍스트 순서도 보존됐다.
- `video-review.js`의 활성 행 조건은 `start <= currentTime < end`이며, 격리 Chrome에서 자막 사이 공백에 활성 행이 없는 것을 확인했다. VTT 미리보기도 저장된 구간 시각을 사용한다.
- TXT/SRT/VTT/SMI와 ZIP은 `current_segments()`의 최신 저장 revision을 사용하고 낡은 revision 저장은 거부됐다. MP4는 최신 revision 검사와 revision별 캐시 선택 코드만 확인했으며 실제 렌더하지 않았다.
- 2초 구형 영상에 9초까지의 자막을 넣던 오래된 브라우저 테스트 픽스처를 영상 범위 안으로 수정하고, 정확한 10초 공백 회귀 테스트를 추가했다.
- 관련 단위 검사 4개, 정확한 공백 검사 1개, 격리 Chrome stage 4의 3개 항목이 통과했다. 최초 Chrome 실행 1회는 위 픽스처 오류로 실패했으며 성공으로 기록하지 않는다.
- 커밋 `ce225fe` (`test: 자막 무음 구간과 저장본 출력 회귀 검증`)가 생성됐다. 종료 확인 시 브랜치는 `main`, `HEAD...origin/main`은 `1 0`이어서 아직 원격에 push되지 않은 상태였다.

### 미완료·미검증

- 실제 신고 영상의 조기 표시 근본 원인과 Whisper 원본 ASR start/end 정확성은 확인하지 않았다. 원본을 읽기 전용으로 대조해 데이터 문제와 UI 문제를 구분해야 한다.
- 실제 Chrome 94, Rocky Linux/Podman, 실제 영상 MP4 렌더, 긴 영상·다중 작업의 장시간 처리, 실제 Whisper 모델 추론은 실행하지 않았다.
- 다중 작업 ID 혼합과 추론 취소·실패 전체 경로는 기존 감사·테스트 근거만 재사용했고 새로 전수 검사하지 않았다. 실제 영상 기반 출력 비교와 MP4 캐시 무효화 실기도 후속 과제다.
- 사내망 다중 사용자 인증·작업별 접근 제어와 기존 DB 복사본의 영상 길이 초과 자막 1개 원인 확인도 미완료다. 운영 DB를 자동 수정하지 않는다.

### 미커밋 변경 보호

종료 시 다음은 `ce225fe`와 무관하며 그대로 보존했다.

- 수정됨: `INTEGRITY_AUDIT.md`, `backend/app/config.py`(기존 FFmpeg 플랫폼 분기), `frontend/segment-editor.js`(기존 IME 저장 보호), `tests/stability_browser.py`(기존 IME 회귀), `docs/history/NEXTSTEP_before_cleanup.md`, `docs/history/README_before_cleanup.md`.
- 미추적: `backend/dictionaries/korean_terms.csv`(사용자 사전 데이터), `docs/audit/`(로컬 감사 자료), `tests/test_ffmpeg_platform.py`(기존 플랫폼 시험).
- staged 변경은 없었다. 위 파일을 자동 복구·삭제·커밋하지 않으며 SQLite, 영상, 출력, 모델·캐시, 백업과 `test_runs`도 건드리지 않는다.

### 2026-10-20 권장 재개 순서

1. 이 절과 `git status --short`, `git log -3 --oneline`, `HEAD...origin/main`을 확인한다. 3단계를 처음부터 반복하지 않는다.
2. `ce225fe`와 이 인수인계 커밋의 원격 반영 여부를 확인한다. 반영됐다면 시간 공백·revision 검사를 불필요하게 반복하지 않는다.
3. 실제 신고 영상의 DB/Whisper 원본 start/end와 다운로드 VTT 시각을 읽기 전용으로 비교한다. 사용자 자막과 운영 DB는 수정하지 않는다.
4. 필요 시 `HelpersTests.test_exact_ten_second_gap_is_preserved_in_all_text_formats`, `tests.video_review_browser --stage 4`, `BatchDownloadTests.test_four_formats_sorted_saved_revisions_download_and_cleanup`을 재사용한다.
5. 실제 결함이 재현될 때만 한 건씩 최소 수정한다. 이후 Chrome 94·Rocky Linux 등 환경이 필요한 미검증 항목을 별도 단계로 진행한다.
6. CSV 사전, SQLite, 업로드 원본, 수정 이력, 모델/캐시, 백업과 기존 미커밋 파일을 삭제·초기화·일괄 staging하지 않는다. `git add .`, `git reset --hard`, `git clean`, 강제 push를 사용하지 않는다.
