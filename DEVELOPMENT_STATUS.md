# 개발 현황 — 2026-10-13 종료 인수인계

## 2026-10-15 저장한 수정의 선택적 사전 등록

- 자막 ‘변경 저장’ 성공 후 짧고 명확한 수정만 inline 체크 목록으로 표시. 기본 미선택, 사용자가 선택 항목 추가 시에만 CSV 쓰기, 넘어가기는 무쓰기. 문맥 미리보기 tooltip. 복잡한 수정/공백/한 글자/숫자/문장 추가·삭제/기존 사전 적용/중복·모호한 매핑은 보수적으로 제외. Kiwi 비활성 유지.
- 서버 저장 revision 이력 기준 검증, 선택 행만 UTF-8 BOM 2열 CSV 추가. 임시 파일 검증·원본 자동백업·해시 재확인·atomic replace·lock. 오류나 Excel 잠금에도 이미 저장된 자막 유지, 중복 재시도/외부 변경 방어. 백업은 backend/dictionaries/backups/ (gitignore 적용). API/구현/제한은 최신 KOREAN_REVIEW.md.
- 단위/API16개(새6+기존10) 통과. 새 Chrome7그룹 test_runs/dictionary-learning-browser-20261015-101636/report.json, 기존 Chrome12그룹 test_runs/dictionary-review-browser-20261015-101837/report.json 통과. 미선택·넘어가기·실패·선택 등록·다음 영상 반영·원본/시간/4다운로드·반응형 확인. 운영 CSV 해시 보존. 운영 DB/영상/모델 변경 없이 격리 fixture 사용.
- 모든 문맥 교정을 정확히 어휘로 분리하는 기능은 아님. 사용자가 후보를 확인하고 선택해야 하며 미제시 항목은 수동 CSV로 등록. Excel/VS Code 동시 파일 저장은 피할 것. 신규 AI/패키지·장시간 추론·Git commit/push 없음.

## 2026-10-15 사전 2열·버튼 문구 간소화

- 운영 CSV는 incorrect,correct 순서의 UTF-8 BOM 2열. reason 제거, 기존4매핑 모두 유지(따페→카페 포함). 원본/사유는 backups/korean_terms-before-two-columns-20261015-094743.csv에 보존. JSON 원본 불변.
- 주황색 버튼은 기존단어→추천단어만 표시. 클릭/Enter·초안 변경·저장/취소·키보드·미저장 보호 유지. Kiwi 비활성 유지.
- 단위/API10개 + Chrome12그룹 통과: test_runs/dictionary-review-browser-20261015-094842/report.json. 두 열 파싱·버튼 정확한 문구·클릭/원본/시간/4형식·사전 갱신 및 오류 복구 확인. 기존사용자 데이터/추론/MP4·batch 변경 없음. 추가 설치·Git commit/push 없음.

## 2026-10-15 사용자 용어 사전 CSV 전환 완료

- 어제 중단 후 코드 확인: Kiwi import/초기화/자동 분석은 제거된 상태이며 사전 전용 서비스와 클릭 초안 교정 유지. 어제 Chrome 검증은 연결 대기 실패로 끝났으므로 통과로 기록하지 않음.
- 실제 korean_terms.json은 배열3항목/오인식3개, 로비/모비 빈 reason 포함. korean_terms.csv에 3행으로 이전하여 모든 필드·BOM·원본 해시 보존 검증. JSON은 그대로 보관. 기본 사전만 CSV로 변경.
- 표준 csv, utf-8-sig, strict 파싱, 빈 reason 지원. 매 요청 파일 해시·캐시 무효화 유지. 헤더/컬럼/중복/충돌·파일 접근/인코딩 오류 처리. 추가 설치/외부 모델/유사도 없음.
- 집중 단위/API10개 통과. Chrome12그룹 통과: test_runs/dictionary-review-browser-20261015-091629/report.json. 강조/클릭·취소·저장·4탭/다운로드·원본/시간·CSV 수정 무재시작 반영·오류에도 편집/복구·IME 이벤트 등 검증. 기존 정상 구간 테스트 선택자 오류를 수정한 뒤 통과.
- Excel 앱 직접 저장/물리 Windows IME/장시간 Whisper/MP4 재검증 없음. Excel CSV UTF-8 저장법, 잠금 시 닫고 재검수, 따옴표 처리 README 기록. 운영 SQLite/영상/자막/모델/기존 JSON은 수정하지 않음. Git commit/push 없음.

## 2026-10-14 검수 제안 클릭 적용·주/줍 표시 문제 개선

- 실제 Kiwi 출력 해주십시오→해 주십시오, 도와줍니다→도와 줍니다에서 기존 후보가 주→공백+주/줍→공백+줍으로 축소되어 시각적으로 동일한 글자처럼 보이는 문제 재현. 최초 회귀 테스트 실패 후 수정 통과. 공백 후보는 어절 전후 차이로 묶고 일부 불확실한 보조용언 경계는 제외. NFC/보이지 않는 문자·공백 표현만 다른 후보도 서버/UI 차단. 실제 외→왜 한 글자 오타 유지.
- 주황색 제안 클릭 또는 Tab/Enter/Space로 해당 범위만 공통 초안에 적용. 원문/위치/전체 검수 문구·IME/글자 수 확인. 다른 후보 위치 보정 후 유지·재검수. 적용은 저장과 별개, 취소는 마지막 저장본. Chrome Ctrl+Z 검증. 스크롤에서 같은 버튼을 다시 만들지 않아 포커스 유지.
- 단위/API14개 및 Chrome23그룹 통과(test_runs/korean-review-browser-20261014-165741/report.json). 정상12예제 오탐0, 오류4예제 탐지4. 기존 완료 자막60구간 읽기 전용 후보9개(정답 없어 미분류), 동일 후보0, DB 주파일 해시 보존(test_runs/korean-review-accuracy-20261014-165719/report.json).
- Chrome 입력/조합 이벤트·커서·줄바꿈·스크롤 확인, 물리 Windows IME는 사용자 확인 필요. execCommand 지원 Chrome에서 native Undo 검증, fallback 브라우저 및 탭 전환 후 Undo 이력 보존은 보장하지 않음. 기존 저장/비교/다운로드/재생·Whisper·MP4·batch 로직·사용자 사전 파일 보존. 장시간 추론/새 패키지/Git commit·push 없음. 상세 최신 KOREAN_REVIEW.md 참조.

## 2026-10-14 Kiwi 후보 정확도 개선·외부 용어 사전

- 공백 경계 직접 비교·삽입 오른쪽1글자/삭제 공백 최소 강조, 실제 변경 없는 후보/동일 원문·제안 서버 및 UI 차단, 공백 제안의 국소 차이와 사유 표시. 기존의 주변 두 글자 강조·전체 문장 제안은 수정 위치를 과하게 표시했음. 완전 동일한 space 결과에서 기존 서버가 후보를 만드는 현상은 현재 예제·저장 자막에서는 재현되지 않았으며 사용자 원문 사례가 없어 전체 오탐 원인 확정은 아님.
- backend/dictionaries/korean_terms.json: correct/incorrect[]/reason. 타자마→파자마, HR 디본관→HRD 본관 명시적 후보. 형태소 사전과 별개이며 자동 수정/편집 거리 추측 없음. 다음 검수 요청마다 파일 내용 해시 확인·변경 시 캐시 무효화. JSON 오류 파일명/행/열 및 편집 유지, 복구 가능. README에 등록/추가 및 재검수 방법 기록.
- Kiwi0.24.0 기존 API/모델·1worker 유지, 새 패키지/모델 다운로드 없음. 11개 집중 단위/API 테스트 통과. 소규모 라벨 예제 정상10문장 오탐0, 오류4문장 탐지4(띄어쓰기/오타/용어2), 운영 정확도 일반화 불가.
- 기존 완료 자막60개 읽기 전용 분석, 후보10개(정답 없어 미분류), 동일 후보0, DB 주파일 해시 보존. test_runs/korean-review-accuracy-20261014-162238/report.json. 최종 Chrome19그룹 통과: test_runs/korean-review-browser-20261014-162543/report.json (최소 공백 강조, 용어4탭, 무재시작 파일 갱신, JSON 오류 stale 표시 제거, IME 이벤트·커서·이모지·저장/취소/다운로드/비교).
- 미탐: 미등록 음성 오인식·문맥 오류·공격적인 공백 교정 제외·표면형 불명확한 오타. 오탐: 명시적 매핑도 정상 문맥일 수 있고 Kiwi 제안이 문맥을 확정하지 못함. 실제 Windows 물리 IME와 전문용어 사례는 사용자 확인 필요. Whisper·시간·Store·MP4·batch 코드 변경 없음. 장시간 추론 및 Git commit/push 없음.

## 2026-10-14 Kiwi 한국어 자막 검수

- kiwipiepy/kiwipiepy_model 0.24.0 설치 상태와 API 확인. 추가 설치/모델 다운로드 없음. CoNg singleton, 단일 실행 lock, 구간당1,000자/요청8구간·총2,000자, 제한된 캐시 사용.
- 기존 수정 버튼에서 비동기 검수. 실제 space 제안과 양수 typo_cost·두 분석 합의가 있는 일부 오타만 표시. 고유명사/미등록어/영문/숫자/합성 명사 분할은 보수적으로 제외. 문맥이나 모든 맞춤법을 검사하지 않음.
- textarea 보존 + 주황색 배경 overlay. 입력/IME 조합 시작 시 기존 표시 제거, debounce 재검수, UTF-16 위치·스크롤·크기 동기화. 네 탭은 동일 draft/cache. 원문 자동 변경 없음, 저장/취소/읽기 전용에서 숨김. 검수 실패에도 편집 유지.
- 실제 Kiwi6개 + 네 형식9개 총15 테스트 통과. 실제 Chrome13그룹 통과: test_runs/korean-review-browser-20261014-160132/report.json. 물리 Windows 한글 IME, 실제 전문용어 오탐률은 수동 확인 필요. QA 영상의 Chrome 코덱 제한으로 이번 검증에서 재생/MP4를 새 검증했다고 주장하지 않음. 기존 관련 로직 변경 없음, 장시간 Whisper 테스트 없음.
- backend/main 검수 endpoint와 새 서비스, frontend 연결/overlay, requirements 및 README/DEPLOYMENT/KOREAN_REVIEW 문서 변경. 기존 운영 자막·모델·영상·result 및 이전 시험 결과 보존. Git commit/push 없음.

## 2026-10-14 일괄 다운로드 UI 위치·표시 조건 변경

좌측 영역을 제거하고 우측 하단의 기존 개별 다운로드 옆에 일괄 드롭다운 배치. 현재 batch의 영상 수2개 이상 + running/completed/partial/failed/interrupted 상태일 때 표시, 완료0개면 비활성화. draft/단일/빈 작업에서 숨기고 작업 전환 시 즉시 갱신하며 이력/새로고침으로 복원. 다섯 형식·SMI 인코딩·미저장/제외 확인·ZIP/MP4 준비·취소 API 그대로 재사용. 이번 변경은 frontend 및 Chrome 테스트/문서만이며 backend·DB 구조 변경 없음. Chrome23그룹 통과(test_runs/batch-download-browser-20261014-145030-7592/report.json),7해상도와1280~1800px 편집4버튼 한 줄 정렬 확인. 상세는 BATCH_DOWNLOAD_UI_20261014.md. 장시간 Whisper 추론 없음.

## 2026-10-14 일괄 다운로드 완료

- 현재 작업 TXT/SRT/VTT/SMI/자막 삽입 MP4 ZIP 구현. 전체/가능/제외 수·사유 확인, 미저장 경고, 저장 revision snapshot, 자연 정렬·한국어/충돌 파일명, SMI UTF-8/CP949 유지.
- 기존 export_text 재사용. MP4는 동일 revision의 정상 출력 재사용, 필요한 것만 기존 Worker 순차 생성. 준비 이후 추가 저장과 분리. 취소·실패 영상/원인·디스크/용량 제한·TTL·전송 종료 정리. 새 DB 테이블/기존 결과 마이그레이션 없음.
- 집중 단위/API8개 + 기존 순차 처리/저장/개별 MP4 회귀3개, 총11개 통과. 최종 ZIP 전송 정리 보강 후 관련2개 재확인 통과. 실패 테스트의 오류 로그는 의도한 오류 경로 검증임.
- Chrome 다섯 형식 실제 ZIP·저장본 일치/미저장 제외·파일명/개수·부분 확인·개별 다운로드·6해상도·단일/빈 작업·JS 오류 없음: 15그룹 통과(test_runs/batch-download-browser-20261014-133809-a7b3/report.json). 마지막 작업 전환 표시 보완 후 TXT/MP4 대표형식12그룹 통과(test_runs/batch-download-browser-20261014-134051-883d/report.json).
- 별도 테스트 폴더와 기존2초 영상 사용, Whisper 재추론/추가 패키지 설치 없음. 이전 커밋 소스71파일 백업 backups/before-batch-source-20261014-133932/source-before.zip의 CRC/SHA-256 확인. 기존 모델·영상·result·운영 결과/시험 자료 보존. Git add/commit/push 없음.
- 긴 MP4/10GiB급 실제 전송은 미검증. 기본10GiB·최소 여유512MiB·TTL1시간, 서버 재시작 후 ZIP 준비는 재요청. 상세: BATCH_DOWNLOAD_CHANGE_20261014.md.

## 2026-10-14 재개 시 저장 상태 확인

- 어제 작성한 DEVELOPMENT_STATUS.md, NEXT_STEPS.md, README.md와 CMD 실행·Codex 재개 안내가 저장되어 있습니다. 아래 2026-10-13 기록은 당시 확인 결과이며 오늘 추론 테스트를 반복하지 않았습니다.
- 문서 정리 전 Git 상태는 main 브랜치, 최신 커밋 `3e6897d` (`chore: save work in progress`), 미커밋 변경 없음이었습니다. 아래와 NEXT_STEPS의 변경 목록은 어제 커밋 전 이력입니다.
- backups 폴더에는 기존 단계별 백업이 보존되어 있으나, 어제 종료용 신규 ZIP 및 git-status.txt는 확인되지 않았습니다. 해당 백업 생성·무결성 확인은 완료된 것으로 기록하지 않습니다. 오늘 요청은 미완료 문서 정리만이므로 새 ZIP은 생성하지 않았습니다.
- 일반 Turbo 복구 및 사용자 확인 20분 영상 성공 기록을 유지합니다. 현재 서버 실행·프로세스 종료 상태는 이번 문서 확인에서 재검증하지 않았습니다.
- 이번 재개 작업은 문서만 수정하며 소스코드·모델·결과 파일과 Git 이력을 변경하지 않습니다.

## 2026-10-13 종료 시점 최종 상태

이 절이 최신 기준입니다. 아래의 한국어 Turbo 적용/서버 실행 기록은 당시 이력이며 현재 운영 상태가 아닙니다.

**일반 Turbo 복구 완료:** `turbo → mobiuslabsgmbh/faster-whisper-large-v3-turbo`. 기존 캐시 재사용, CPU/int8·ko/transcribe·beam5·VAD·local_files_only 유지. Small/Medium/Large는 변경하지 않았습니다.

복구 후 사용자가 20분 영상의 정상 자막 생성을 직접 확인했다고 보고했습니다. DB에서도 작업 `00a332451c9248088d7475dd238e0ca5` completed 확인: **1,211.743875초, 237구간·원본 문구7,097자, 처리617.04초**, revision0. 정답 자막을 통한 정확도 수치는 아닙니다. 종료 준비에서는 재추론하지 않았습니다.

같은 영상의 한국어 파인튜닝 Turbo는 자동 단위에서도 **2구간·143자**로 상당 부분 누락했습니다. Small은225구간·7,113자였습니다. 짧은 조사에서 직접 호출과 웹 원본 결과가 일치했고 후처리 전 누락을 확인했습니다. **사용자 지시로 분석/비교 중단**, 실험 설정을 운영에 적용하지 않았습니다. 최종 근본 원인과 운영 해결책을 확정한 것은 아닙니다.

한국어 모델 `models/whisper-large-v3-turbo-korean-ct2`, 다른 모델/캐시, 영상·result·data·test_runs·outputs·업로드·백업은 보존했습니다. 분석 로그: `test_runs/omission-investigation-20261013-164648/`. 일반Turbo 복구시험: `test_runs/turbo-restored-20261013-172726/report.json`(12초,2구간84자,CPU/int8 로딩 성공).

### 현재 모델 경로

| 버튼 | 실제 저장소 | 확인된 위치 |
|---|---|---|
| Small | Systran/faster-whisper-small | 프로젝트 models/small |
| Medium | Systran/faster-whisper-medium | 사용자 HF 캐시 snapshots/08e178d48790749d25932bbc082711ddcfdfbc4f |
| Large | Systran/faster-whisper-large-v3 | 사용자 HF 캐시 snapshots/edaa852ec7e145841d8ffdb056a99866b5f0a478 |
| Turbo | mobiuslabsgmbh/faster-whisper-large-v3-turbo | 사용자 HF 캐시 snapshots/0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf |

캐시: `C:\Users\40053511\.cache\huggingface\hub\models--<조직>--<모델>\snapshots\<revision>`. 종료 전 실제 서버에서 4모델 available 확인. Medium의 과거 실제 추론19구간·저장·TXT/SRT·MP4·복구 성공 보고서 `test_runs/20261012-172426/report.json` 확인. Medium/Large는 이번 종료 준비에서 새 추론하지 않았습니다.

### 구현 및 검증 상태

| 기능 | 확인 근거 |
|---|---|
| 파일/폴더/하위 폴더/드롭 업로드·자연 정렬·순차 추론 | API/Chrome 심층15그룹. 등록만으로 추론하지 않음 확인. |
| 모델선택·오프라인 CPU/int8 STT | Small/일반Turbo 20분 운영 기록, 일반Turbo12초 복구시험. |
| 자동/3/5/7/10/직접 입력 자막 단위 | 작업/분할16개·실제 추론 보고서. 원본 텍스트 보존, 설정은 목표 길이. |
| TXT/SRT/VTT/SMI 공통 편집·저장·전체 비교·복원·다운로드 | Chrome12그룹/형식·API 시험. 기본UTF-8,SMI CP949 선택. 다운로드는 마지막 저장본 기준. |
| 원본 재생·현재 자막 강조·시간 이동·자동 추적·CC | Chrome9그룹/심층15그룹. 미저장 CC·전환/오류/자원정리 검증. |
| 자막 삽입 MP4 생성/다운로드 | 별도 짧은 영상으로 실제 FFmpeg 출력/다운로드·원본 보존 검증. |
| 정수1% 목표까지 표시·실제 처리 단계·경과/접속 상태 | Worker/API11개,Chrome8그룹. 확인되지 않은 진행률을 예측하지 않음. |
| 블루·화이트 UI·Pretendard·방울이·반응형 | 단계별 Chrome 검증. 확장 Video Speed Controller 도구 사이트 내 숨김. |

오늘 추가/수정: 네 형식/SMI·VTT, 영상 검수, 디자인/오류 정리, 진행 상태, 한국어 Turbo 적용 후 일반 Turbo 복구. 상세 기존 보고서는 그대로 보존했습니다. 한국어 모델의 이전 짧은 로딩/전사 성공은 긴 영상 적합성 보증이 아닙니다. 기존 통과 테스트는 종료 작업에서 반복하지 않았습니다.

### 미완료·주의사항

- 한국어 FT의 근본 원인/안전한 운영 프로필은 미확정·연구 중단. 승인 없이 재적용·비교·전체 긴 영상 반복 추론 금지.
- 실제 교육포털 CC/구형 플레이어CP949 연동, 다중 사용자·인증은 미검증/별도 범위. 대표 저장 오류는 검증했으나 모든 장애 상황 검증은 아님.
- Chrome 미지원 코덱 자동 변환 없음. 모델별 오인식은 사람이 검수. 마지막 자막 시각/문자 수만으로 정확도·누락을 단정하지 않음.
- Windows 서버 종료 시 SSE 소켓 WinError10054 로그가 발생하는 현상은 관찰됐고 깔끔한 종료 로그 개선은 미완료. 프로세스/포트 종료 여부를 별도 확인.
- environment-lock.txt의 일부 file:/// Conda빌드 참조 때문에 새PC 설치 재현성은 미확인. 승인된 wheel/환경 반입 검증이 필요.
- 완료 결과 덮어쓰기 없이 새 작업으로 다른 모델 시험. 종료 전 편집 저장, 추론/MP4 완료 후 서버 종료. --reload/다중workers 사용 금지.

### 환경·경로·Git

프로젝트 `C:\Users\40053511\subtitle-ai-project`, Python `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`, FFmpeg `tools/ffmpeg/bin/ffmpeg.exe`. Miniforge conda.bat/activate.bat 실재 확인.

실제 의존성: faster-whisper1.2.1, ctranslate2 4.8.2, av18.1.0, huggingface-hub2.2.0, fastapi0.143.0, uvicorn0.54.0, python-multipart0.0.32, httpx0.28.1. 주요 경로: backend/app/config.py·worker.py·main.py·store.py·segmentation.py, frontend/, data/workspace.sqlite3, outputs/model_metadata/.

Git 브랜치 **main**. PATH에서 Git이 인식되지 않아 `C:\Program Files\Git\cmd\git.exe --no-optional-locks branch/status`로 읽기 전용 확인. 당시 변경 목록은 NEXT_STEPS에 기록했습니다. 종료 백업 git-status.txt는 생성 완료되지 않았습니다. 이 종료 작업에서 add/commit/push/reset/restore 실행 없음.

Codex CLI 실체와 resume --last 도움말 확인. 도구의help에서 홈 경로 경고가 있어 일반CMD USERPROFILE/인증을 확인해야 함. 실제 세션 복원 성공은 미검증. 복원 실패 시 4문서로 재개하는 절차를 NEXT_STEPS에 기록.

진행 중 추론/MP4 없음 확인 후 제가 실행한 FastAPI PID17512를 Ctrl+C로 종료했습니다. 다른 프로그램은 종료하지 않았습니다. 다음 실행은 README의 CMD 절차를 따릅니다. 기존 데이터/모델은 백업ZIP에 넣지 않고 원위치에 보존합니다.



## 2026-10-13 진행률·실제 처리 단계 개선

- 소수점 없이 확인된 새 진행률까지 1%씩 브라우저에서 이동. 목표를 예측하거나 인위적으로 숫자를 올리지 않음. 실제 Worker 모델 로딩/음성 분석/인식/정리·저장/완료 단계, 전체/단계 경과 시간, 마지막 진행률 갱신 및 서버 응답 표시 추가.
- 긴 영상이 processing일 때 운영 서버/worker를 재시작하지 않음. 해당 작업 completed/100% 이후 단계 API를 추가하고 다른 추론/MP4가 없는 상태에서 재시작. 재시작 전후 DB 논리 내용·스키마 동일 확인. 기존 결과 보존.
- worker/API/기존 작업 11개 및 Chrome 8개 그룹 통과(test_runs/progress-ui-20261013-155234/). 실제 장시간 추론 재실행 없음. 초기화 누락은 백업 복구 후 기존 함수 보존 확인.
- 현재 서버 실행 중. Ctrl+F5 후 새 작업에서 확인. 상세·변경 파일: PROGRESS_UI_CHANGE_20261013.md. 패키지/Git 작업 없음.

## 2026-10-13 한국어 특화 Turbo 교체

- Turbo만 ghost613/faster-whisper-large-v3-turbo-korean으로 연결. 모델 폴더 models/whisper-large-v3-turbo-korean-ct2의 6개 파일 및 다운로드 해시/동일 revision 검증. 재다운로드/패키지 설치 없음.
- CPU/int8 오프라인 로딩 및 ko/transcribe 실제 추론 성공. test_video.mp4의 20초 clip으로 기존 Turbo 비교: 새 모델 로딩21.24초/전사30.29초, 기존14.51초/11.02초. 정답이 없어 정확도 개선 주장 없음.
- 새 Turbo API 작업에서 진행률·5초 후처리·편집 저장·TXT/SRT/VTT/SMI 다운로드 통과. 경로/이력/실패7개, 작업/분할16개, 네 형식9개 및 모델 UI Chrome5개 그룹 검증. 전체 브라우저/장시간 추론 미반복.
- 과거 model alias와 결과 보존, 새 작업의 model 필드에 repo ID 기록 및 outputs/model_metadata에 revision/옵션 저장. DB 컬럼·기존 행 변경 없음. Small/Medium/Large·기존 Turbo 파일/캐시 보존. 누락/로딩 실패에 다른 모델 대체 없음.
- 상세 및 Git 반영 파일: KOREAN_TURBO_CHANGE_20261013.md. 다운로드/업무망 반입: DEPLOYMENT.md. Git 작업 미실행. 서버 http://127.0.0.1:8000에서 Ctrl+F5 후 새 Turbo 확인.
- 실제 서버 config의 Turbo repo·4개 준비 상태 검증, 운영 DB 재시작 전후 전체 논리 내용/스키마 일치 확인. 서버 HF/Transformers 오프라인 환경 적용.

## 2026-10-13 사용자 제보 및 심층 점검 완료

- 1.00/화살표/−/+는 설치된 Chrome Video Speed Controller의 주입 도구임을 확장 소스로 확인. 사이트에서 최신/구형 Shadow DOM 호스트를 숨기고 클릭 차단. 브라우저 확장 설정은 변경하지 않음.
- 다운로드 메뉴 접근성 상태, 접힌 플레이어의 구간 재생, 키보드 따라가기 중지, 낮은 화면 높이 배치, 모바일 알림 가림, CC 실패 시 오래된 트랙 제거/재시도 보완.
- 심층 Chrome 15개 그룹(test_runs/video-review-stage11-20261013-142628/), 네 형식/MP4 Chrome 12개 그룹(test_runs/four-formats-20261013-142715/), unittest 26개 통과. 실제 Whisper 장시간 재추론 없음. 운영 DB에서 테스트/복원은 하지 않았으며 과거 백업과 차이가 있으므로 불변이라고 단정하지 않음.
- 상세: DEEP_AUDIT_20261013.md. 현재 서버 실행 중, Ctrl+F5 필요. 원본·모델·result·이전 시험 결과 보존, 패키지/Git 작업 없음.

## 2026-10-13 영상·자막 연결 검수 완료

- 단계 1~10의 완료 기준을 순서대로 확인하며 기능 추가 완료. 상세: VIDEO_REVIEW_COMPLETION_20261013.md.
- 원본 Range/HEAD 재생 API, 접이식 플레이어, 공통 구간 강조·시간 버튼 이동, 따라가기, 한국어 VTT CC, 네 탭 미저장 편집본/저장/취소 연동, 전환 시 요청·트랙·Blob 정리 구현.
- 편집·저장·비교·네 파일 다운로드·MP4 기능 유지. Chrome 미지원 AVI/원본 누락 안내 후에도 자막 작업 가능. 원본 자동 변환은 범위 제외.
- unittest 26개 통과, 영상 검수 Chrome 9개 그룹 통과(test_runs/video-review-stage10-20261013-135209/), 네 형식/MP4 Chrome 회귀 12개 그룹 통과(test_runs/four-formats-20261013-135309/). 기존 test_video.mp4 실제 Chrome 재생과 해시 불변 확인. 새 Whisper 추론·TTS·패키지·Git 작업 없음.
- 소스/재시작 전 DB 백업: backups/before-video-review-20261013-133822/. 기존 작업 모두 완료 상태 확인 후 서버 재시작. http://127.0.0.1:8000에서 Ctrl+F5.
- 실제 8000 서버의 원본/CC 읽기 전용 Chrome 확인 및 재시작 전후 DB 내용 일치 검증 완료(test_runs/video-review-live-20261013-135803/).

## 2026-10-13 디자인 개선 최종 완료

- 사용자 승인에 따라 남은 우측 검수 패널·버튼·상태·반응형 개선까지 완료. 상세: DESIGN_COMPLETION_20261013.md.
- subtitle-workspace.css 추가: 영상 제목 정보 행, 네 탭 밑줄 선택, 자막 번호/시간/본문 위계, 편집 입력·미리보기·비교, 저장/다운로드 강조 수준, 경고/오류/포커스/모바일 배치.
- 최종 단계 app.js·백엔드 변경 없음. 공통 세그먼트와 편집/저장/비교/출력 동작 유지. 원본 영상·모델·result·이전 결과 보존.
- 최종 Chrome 화면 검증 11개 그룹 통과(test_runs/design-final-20261013-105956/). 실제 네 형식 편집/저장/다운로드/복구/비교/2초 MP4 생성·다운로드 회귀 12개 그룹 통과(test_runs/four-formats-20261013-110028/). Whisper 재추론 없음.
- 현재 http://127.0.0.1:8000 실행 중. Ctrl+F5로 최종 UI 확인. 소스 백업: backups/before-design-final-20261013-105832/frontend.zip. 디자인 범위에서 미완료 작업 없음.

## 2026-10-13 디자인 개선 3단계

- 좌측을 설정 / 처리 현황 / 영상 목록으로 분리. 업로드 영역과 모델·구간 단위를 압축하고 등록 안내를 접음. 생성 버튼은 설정 스크롤 밖에 고정. 진행 상태는 항상 표시하며 목록은 독립 스크롤.
- 모델 선택은 연한 파랑, 생성 버튼은 주요 블루로 강조. 영상 목록에 선택 표시·상태 점·실패/재시도 표시 정리. SSE 재렌더링 시 목록 스크롤 위치 보존과 선택 항목 aria-current 추가. app.js의 renderQueue 외 코드는 변경하지 않음.
- Chrome 검증 12개 그룹 통과: 5개 화면 크기, 1280×768에서 구간 설정/생성 버튼/진행률/목록 표시, 24개 가상 영상의 스크롤 보존, 4개 모델 선택, 직접 입력 검증, 등록 안내 펼침, 가상 처리 중 42%·입력 잠금, JS 오류 없음.
- 결과: test_runs/design-stage3-20261013-105459/report.json 및 화면 이미지. 가상 상태를 이용한 UI 테스트이며 새 Whisper 추론·자막 저장·MP4 생성은 실행하지 않음. 실제 데이터/기존 결과 보존.
- 변경 전 백업: backups/before-design-stage3-20261013-104819/frontend.zip. 현재 서버 http://127.0.0.1:8000 정상 응답. Ctrl+F5 후 좌측 확인. 피드백 후 4단계 우측 탭·편집·저장·다운로드 정돈 진행.

## 2026-10-13 디자인 개선 2단계

- 1단계 화면 승인 후 헤더와 브랜딩만 개선. 64px 높이, 본문 패널과 정렬되는 컨테이너, 방울이 52px 표시 영역, 서비스명/교육영상 설명의 위계 정리.
- 우측 연결 상태는 기존 ID와 setConnected 동작을 유지하며 상태 알림 접근성 추가. 로컬 실행 정보는 단색 아이콘과 중성색 표시로 정돈. 작은 화면에서는 보조 설명을 축소.
- 헤더 스타일을 header.css로 분리하고 기존 CSS의 중복 헤더 규칙 정리. app.js와 백엔드/데이터/원본 이미지 변경 없음.
- Chrome 검증 9개 그룹 통과: 원본 이미지 일치, Pretendard·상태 로딩, 5개 화면 크기에서 64px/정렬/겹침/가로 넘침 확인, 연결/재연결 표시, JS 오류 없음. 1440/1920/480/360 화면 육안 확인.
- 결과: test_runs/design-stage2-20261013-104047/. 소스 백업: backups/before-design-stage2-20261013-103835/frontend.zip.
- 서버에서 Ctrl+F5로 새 헤더 확인 가능. 피드백 후 좌측 설정·진행·목록 영역으로 진행하며, 아직 좌측/우측 패널 구조는 변경하지 않음.

## 2026-10-13 디자인 개선 1단계

- 사용자 승인에 따라 공통 디자인 토큰과 로컬 Pretendard만 우선 적용. 헤더/패널의 구조 재배치는 다음 단계 피드백 후 진행.
- tokens.css: 의미별 색상, 간격, 모서리, 컨트롤 높이, 글자 크기/굵기. 기존 두 CSS 파일의 하드코딩 색상을 공유 토큰으로 연결.
- typography.css: 한국어 본문 14px, 자막/편집 15px, 보조 정보 12px, 제목/라벨 위계와 숫자/코드 서체, 읽기 가능한 비활성 색상.
- PretendardVariable.woff2와 OFL LICENSE.txt를 수정 없이 복사. 원본과 복사본 일치, 로컬 폰트 단일 요청/실제 로딩 확인.
- Chrome 검증 8개 그룹 통과: 1440×900/1280×768/480×768 네 탭, 편집/비교 폰트, 가로 넘침 없음, 고정 액션, 데이터 변경/JS 오류 없음. 결과: test_runs/design-stage1-20261013-103142/.
- 실제 저장·AI 추론·MP4 재실행 없음. app.js와 백엔드는 변경하지 않음. 프론트엔드 변경 전 백업: backups/before-design-stage1-20261013-102720/frontend.zip.
- 현재 서버에서 Ctrl+F5로 확인 가능. 1280×768에서 좌측 진행/목록이 아래에 있는 기존 배치 문제는 좌측 패널 단계에서 해결할 예정.

## 2026-10-13 네 형식 탭·SMI 추가

- 우측 TXT/SRT/VTT/SMI 네 탭을 동일한 세그먼트/draft로 편집. 실제 파일 전체 미리보기도 다운로드와 같은 서버 변환기로 생성.
- 저장·미리보기의 문구 검증을 공유. 미리보기는 읽기 전용 DB 스냅샷에 임시 draft만 적용하며 저장하지 않음. 다운로드는 마지막 저장본을 사용한다고 표시.
- SAMI SMI의 밀리초 SYNC, 시작/끝/공백, 붙은/겹친 구간, 한국어·여러 줄·안전한 이스케이프 구현. UTF-8 기본, CP949 선택 옵션과 표현 불가 오류 안내.
- 형식/API/저장/VTT 회귀 **16개 통과**. Chrome **12개 검증 그룹 통과**: 네 탭 각각 편집→다른 세 탭 반영(16개 전환), 파일 내용 미리보기, 저장/새로고침, 실제 네 다운로드, CP949, 전체 비교, 실제 MP4, 4개 화면 크기/4탭, 런타임 오류 없음.
- 결과: `test_runs/four-formats-20261013-100557/report.json`. 비민감 시험 문구·합성 검은 영상만 사용, 새 Whisper 추론 없음. 기존 자료/캐시/결과 보존.
- 변경 전 백업: `backups/before-four-formats-20261013-095452/`. 변경 파일과 세부 검증: `CHANGE_REPORT_FOUR_FORMATS_20261013.md`.
- 현재 서버는 새 코드로 재시작했으며 `http://127.0.0.1:8000`에서 확인 가능. 아래는 이전 작업 기록을 보존한 내용.

## 2026-10-13 WebVTT 추가

- 다운로드 메뉴에 **VTT 다운로드 · CC 자막** 추가. 동일한 마지막 저장본에서 TXT/SRT/VTT 생성. 기존 하드 자막 MP4는 유지.
- UTF-8, WEBVTT 헤더, 소수점 밀리초 시각, cue 구분, text/vtt MIME, 일반 문구의 마크업 이스케이프 적용.
- 신규 형식/API 테스트 **6개 통과**. 실제 Chrome 자막 트랙 파싱 통과: 한국어·다중 줄·특수문자·저장본 문구 보존 확인.
- 브라우저 검증 보고서: `test_runs/vtt-20261013-094359/report.json`. 비민감 시험 문구만 사용했으며 기존 결과는 변경하지 않음.
- 수정 파일: backend/app/store.py, backend/app/main.py, frontend/index.html, frontend/app.js, README.md, 이 문서. 신규 파일: tests/test_webvtt.py, tests/webvtt_browser.py.
- 추가 패키지·새 AI 추론·Git 작업 없음. 교육포털 자체 CC UI의 동작은 해당 포털에 원본 MP4/VTT를 등록한 뒤 확인 필요.

## 2026-10-13 업데이트 — 방울이 브랜딩·블루 포털·자막 구간 단위

- 제공된 투명 PNG를 수정 없이 복사해 헤더 제목 왼쪽에 56px 범위로 표시. 중간 블루·하늘색·블루 그레이로 헤더/버튼/선택/탭/진행률/패널 스타일 정리.
- 자동·3/5/7/10초·직접 입력(1~60초) 추가. 새 작업 시작 시 고정. 단어 시각 기반 후처리로 분할·병합하며 실제 발화 경계를 유지.
- Whisper 원본 문구·시각·단어 정보를 별도 불변 저장. 재구성된 AI 원본과 저장본은 같은 구간 ID로 비교하고, 별도 원본 보기 제공.
- DB는 열과 원본 테이블만 추가. 기존 데이터/테스트 보고서/영상/스크립트/result/모델 캐시 보존. 변경 전 백업: `backups/before-brand-interval-20261013-092533/`.
- 단위·API·기존 자동 모드 회귀 **16개 통과**, 신규 Chrome 검증 포함 **21개 통과**.
- 실제 Small 전체 영상의 **5초 목표** 설정으로 원본 보존→재구성→편집 저장→TXT/SRT→MP4→재시작 복원 모두 통과. 결과: `test_runs/20261013-093155/`.
- 같은 실제 원본을 재추론하지 않고 후처리만 비교: 3초 30구간, 5초 18구간, 7초 13구간, 10초 9구간, 2.5초 36구간. 모든 경우 인식 문구 보존 확인.
- Chrome 5개 화면 크기 검증·초기 화면 육안 확인. 방울이 이미지 로딩, 설정값/직접 입력 검증, 처리 시작 후 설정 고정, 원본 보기 확인.
- 추가 패키지 설치 없음. 진행 중이던 사용자의 MP4 완료 후 서버 재시작. 현재 URL: `http://127.0.0.1:8000`.
- 오늘 테스트 결과와 변경 내역은 `CHANGE_REPORT_20261013.md`. 아래는 어제 종료 시점의 기록이며 당시 미검증 항목도 그대로 남김.

## 현재 상태와 보존 원칙

사용자의 PC 종료 요청에 따라 신규 기능 개발과 새 장시간 추론 테스트를 중단했습니다. 소스와 설정은 디스크에 저장되어 있습니다. 마무리 과정에서는 문서와 `.gitignore`만 수정하며, 기존 앱 코드의 추가 변경이나 리팩터링은 하지 않습니다.

`test_whisper.py`, `test_whisper.ipynb`, `test_video.mp4`, `result/`, 기존 Hugging Face Whisper 캐시는 삭제하거나 덮어쓰지 않았습니다. 실제 통합 테스트에서는 원본 영상의 SHA-256이 실행 전후 같음을 확인했고, 기존 result 파일의 크기·수정 시각이 유지됨을 확인했습니다. 기존 자막 파일의 실제 내용은 검사하지 않았습니다. TTS를 설치하거나 음성을 생성하지 않았습니다. Git 초기화·커밋·원격 업로드는 하지 않았습니다.

## 오늘 구현한 기능

- Node.js 없는 HTML/CSS/JavaScript + FastAPI 앱, 한국어 2열 업무 화면, 패널 독립 스크롤과 고정 결과 액션.
- 파일·폴더·하위 폴더 업로드와 드래그 앤 드롭. 서버 UUID 경로, 컨테이너 검증, 용량·개수 제한, 제외 사유 표시. 중복은 별도 항목 등록.
- 파일명 자연 정렬과 상대 경로 보조 정렬. 업로드만으로 추론하지 않고 시작 버튼에서 모델·순서를 고정.
- Small / Medium / Large→large-v3 / Turbo 연결. CPU int8, 한국어, beam_size=5, VAD, 로컬 모델만 사용.
- 단일 worker 순차 추론, SSE 실제 진행 현황, 실패 후 다음 영상 처리, 재시도. 앱 중복 실행 방지 OS 잠금.
- SQLite 작업·원본·저장본·리비전 보관, 재시작 시 중단 상태 복구.
- 같은 세그먼트 기반 TXT/SRT, 읽기 전용 기본값, 문구 편집, 탭 전환 draft 유지, 원자적 저장, 저장 충돌 검사.
- 전체 구간 원본/저장본 비교, 동일 행 정렬, 문자 단위 빨강/초록 diff와 이전/다음 변경.
- 저장본 기준 UTF-8 TXT/SRT 실제 다운로드.
- 저장 리비전을 고정한 비동기 FFmpeg 하드 자막 MP4 생성·다운로드. 원본 영상과 별도 출력. 렌더링 상태·실패 처리.
- localhost 운영, 변경 요청 토큰·Origin 검사, 경로 순회 차단, 내부 경로 응답 제외, 외부 CDN 없는 화면.
- 실행 문서, 직접 의존성·테스트 의존성·전체 환경 버전 목록, 별도 통합 테스트와 브라우저 QA 스크립트.

## 실제 테스트 결과

| 검증 | 결과와 범위 |
|---|---|
| API·저장·worker 테스트 | 마지막 실행 **8/8 통과**, 건너뛴 테스트 없음. 정렬·등록 미시작·순차 처리·실패 계속 처리/재시도·저장 충돌·원본 불변·복원·요청 보호·실제 MP4 burn-in 픽셀 검증 |
| Small 실제 추론 | 원본 test_video.mp4 전체 영상, **12개 세그먼트**. 업로드→진행률→완료→수정 저장→TXT/SRT 다운로드→재시작 복원 통과 |
| Medium 전체 통합 | 같은 원본 전체 영상, **19개 세그먼트**. 위 항목과 **수정 자막 MP4 생성·다운로드까지 통과** |
| Large/Turbo 실제 추론 | 원본에서 별도로 추출한 **15초 구간**, 각각 **3개 세그먼트**, 같은 worker에서 순차 로딩·추론 통과 |
| Chrome headless QA | 마지막 실행 **18개 검증 항목 통과**. 실제 결과 편집·탭 유지·저장·전체 diff·다운로드·새로고침·MP4, 파일/폴더/하위 경로/드롭 등록 |
| 대량 UI | 테스트용 문구 **1,200개 구간**, 전체 표시와 비교 행 정렬 통과. 실제 DB의 자막을 대량 가짜 데이터로 바꾸지 않음 |
| 화면 크기 | 1440×900, 1280×768, 1440×768, 1280×900, 700×900. 수평 넘침과 JavaScript 런타임 오류 없음. 빈 화면 스크린샷 육안 확인 |
| 환경 | pip check 통과. faster-whisper 1.2.1 / av 18.1.0 유지. 모든 작성 Python 파일 구문 검사 통과 |

추론을 제어하는 단위/API 테스트는 테스트 전용 가짜 모델을 사용하며 실제 Small/Medium/Large/Turbo 추론은 별도 통합 테스트로 확인했습니다. 제품 화면에 목업 자막은 없습니다. 테스트 영상·자막은 외부로 전송하지 않았고 실제 자막 내용은 콘솔이나 대화에 출력하지 않았습니다.

### 결과 위치

- `test_runs/20261012-172217/report.json`: Small 결과. 당시 FFmpeg 준비 전이라 이 보고서의 MP4는 미검증으로 기록됨.
- `test_runs/20261012-172426/report.json`: Medium 전체 기능 통과 보고서.
- `test_runs/20261012-172426/edited.txt`, `edited.srt`, `edited_subtitled.mp4`: 수정 테스트를 적용한 다운로드 결과.
- 같은 폴더의 `ui-qa/report.json`: 최종 Chrome 18개 검증 결과.
- 같은 폴더의 `ui-qa/empty-*.png`: 실제 자막 내용이 없는 초기 화면 스크린샷.
- 같은 폴더의 `browser-downloads/`: 브라우저가 받은 TXT/SRT와 수정 리비전별 MP4.
- `test_runs/models-20261012-173314/report.json`: Large/Turbo 15초 실제 추론 결과.
- 테스트 DB는 각 테스트 폴더의 `data/workspace.sqlite3`에 보존됨. 브라우저 QA는 같은 테스트 DB의 저장 리비전을 추가로 변경했으므로 최초 report.json의 revision과 최신 DB revision이 다를 수 있음.

## 아직 검증하지 않은 항목

- Large/Turbo의 **전체 영상** 처리와 장시간 메모리·성능 특성. 15초 실제 추론은 확인됨.
- 실제 영상을 여러 개 넣은 장시간 연속 추론. 단일 worker 순서/동시 실행 차단은 제어 테스트로 검증함.
- MOV/MKV/AVI/WEBM 각 컨테이너의 실제 사용자 영상, 오디오 없는 영상·실제 무음 영상 등 전체 코덱 조합.
- 실제 디스크 부족·쓰기 권한 상실·강제 PC 종료 도중 저장/렌더링, 중단 후 재개 전 과정. 저장 원자성과 중단 복구 코드는 있으나 실제 장애 주입은 미완료.
- 회사 인터넷 차단 환경에서의 전체 실행·재부팅 후 실행, Edge 직접 검증, 수동 키보드/스크린리더와 미저장 이탈 경고 전체 흐름.
- MP4의 실제 자막 위치·줄바꿈·동기화 품질에 대한 사용자 재생 검수. 파일 생성·다운로드와 burn-in 픽셀은 검증됨.
- 기본 데이터 폴더로 일반 사용자 작업을 여러 날 운영하는 검증.

## 오류 및 미해결 문제

최종 자동 검증에 남아 있는 실패는 없습니다. 이것이 모든 환경과 경계 조건에 대한 완료 인증을 의미하지는 않습니다.

오늘 수정/해결한 문제:

- pip show의 CP949 출력 오류: UTF-8 실행과 메타데이터 조회로 버전 확인. 패키지 손상 아님.
- Gyan 직접 다운로드 정체: 본인이 시작한 다운로드 프로세스를 종료하고 동일 배포자의 GitHub 미러에서 다운로드·SHA-256 검증 완료.
- 새 작업 화면에 이전 영상 MP4 완료 상태가 남음: 선택 영상 기준 표시로 수정, 최종 브라우저 QA 통과.
- 작업 전환 중 오래된 조회가 섞일 가능성: 조회 버전 검사와 작업 전환 시 UI 잠금/초기화. 최종 브라우저 QA 통과.
- 브라우저 테스트가 동일 파일명 다운로드의 덮어쓰기를 실패로 오판함: 파일 수정 시각·크기와 최신 저장 문구까지 검증하도록 수정. 최종 QA 통과.
- API 테스트의 의도적 추론 실패에서 `Inference failed (RuntimeError)` 로그가 발생함: 실패 후 다음 영상 진행/재시도 검증용이며 테스트 실패가 아님.

내일 우선 검토할 사항:

- 폴더의 영상 외 파일도 현재 업로드 개수 제한에 포함될 수 있어, 문서가 많은 폴더의 등록 UX는 추가 검토 필요.
- 진행 중 종료는 다음 추론 구간이 반환될 때까지 기다릴 수 있음. 종료 중 OS 잠금은 유지됨. 강제 종료 동작은 별도 검증 필요.
- 대량 결과는 DOM 전체를 렌더링함. 1,200개는 통과했지만 훨씬 큰 결과의 성능은 미검증.
- 대형/비정상 업로드의 요청 전체 크기 제한과 컨테이너 검사 격리 등 운영 수준 강화는 별도 검토 필요.
- 사용자 인증·권한 분리, 타임코드 편집, ZIP, 미리보기 플레이어는 현재 초기 범위 밖. 미저장 draft는 서버 저장 전에는 재시작 복원 대상이 아님.

## 설치 환경과 FFmpeg

Python: `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`, 3.12.15.

승인 후 추가한 패키지:

| 패키지 | 버전 |
|---|---|
| fastapi | 0.143.0 |
| uvicorn | 0.54.0 |
| python-multipart | 0.0.32 |
| httpx | 0.28.1 |
| starlette | 1.7.0 |
| pydantic / pydantic-core | 2.14.1 / 2.50.1 |
| annotated-doc / annotated-types | 0.0.5 / 0.8.0 |
| typing-inspection | 0.4.4 |
| opentelemetry-api | 1.45.1 |
| httpcore / certifi | 1.0.9 / 2026.7.22 |

기존 faster-whisper **1.2.1**과 av **18.1.0**은 유지했습니다. 전체 환경 버전은 `backend/environment-lock.txt`에 있습니다. Node.js, TTS, 브라우저 자동화 패키지는 추가 설치하지 않았습니다.

FFmpeg **9.0.2 essentials**: `tools/ffmpeg/bin/ffmpeg.exe`, ffprobe도 같은 bin 폴더에 있습니다. subtitles/libass와 libx264를 사용합니다. Windows `C:\Windows\Fonts\malgun.ttf`의 존재를 확인했습니다. 시스템 PATH는 변경하지 않았습니다. `tools/ffmpeg/source.json`에 배포 URL과 SHA-256, 같은 폴더에 라이선스를 저장했습니다. Small은 `models/small/`에 새로 준비했으며 기존 캐시는 유지했습니다.

## 내일 가장 먼저 할 작업

1. README의 Python 절대 경로 명령으로 localhost 서버를 실행하고, Chrome에서 초기 화면·4개 모델·FFmpeg 상태를 확인합니다. 재설치나 장시간 추론부터 시작하지 않습니다.
2. Medium의 기존 테스트 DB를 별도 설정으로 열어 저장된 자막·비교·MP4를 사용자와 확인합니다. 원본 테스트 자료는 변경하지 않습니다.
3. 아직 검증하지 않은 종료/복구·미저장 경고·저장 실패를 짧은 테스트로 우선 확인합니다.
4. 필요한 경우에만 SPEC의 나머지 경계 상황과 실제 영상 연속 처리를 검증합니다. 상세 순서는 NEXT_STEPS.md에 있습니다.

`.gitignore`에서 회사 참고자료 `references/` 전체, 영상/음성/자막 형식, 결과/DB/모델/FFmpeg/테스트/백업을 제외했습니다. 이후 Git 작업은 사용자가 별도로 진행합니다.
