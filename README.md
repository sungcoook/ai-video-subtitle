# AI 자막 워크스페이스

## 한국어 자막 검수 (2026-10-14)

**현재는 CSV 사용자 정의 용어 사전만 사용합니다. Kiwi 자동 맞춤법·띄어쓰기·형태소 검수는 제거했습니다.** 수정 버튼을 누르면 표준 Python csv/정규식 검색만 수행하며 kiwipiepy는 웹사이트 실행 의존성에서 제외했습니다. PC에 이미 설치된 패키지는 삭제하지 않았습니다.

### 사용자 정의 용어 사전

**사이트에서 수정한 표현도 선택해 등록할 수 있습니다.** 자막을 직접 고친 뒤 **변경 저장**을 누르면, 짧고 명확한 수정이 있을 때 ‘수정한 표현을 사전에 추가할까요?’ 목록이 나타납니다. 추가할 항목만 체크하고 **선택 항목 추가**를 누르세요. 모두 미선택이 기본이며 **넘어가기**를 누르면 CSV는 바뀌지 않습니다. 문구에 마우스를 올리면 저장 전후 문장을 확인할 수 있습니다.

자막 저장과 사전 추가는 별개입니다. 사전 추가가 실패해도 자막은 저장된 상태로 유지됩니다. 기존 사전 제안 적용·중복·문장 추가/삭제·숫자만 변경·한 글자·긴 문장 재작성 등은 후보에서 제외하거나 보수적으로 생략합니다. 따라서 모든 수정이 목록에 나오지는 않으며, 복잡한 표현은 CSV에 직접 등록할 수 있습니다. 후보는 문맥상 정답으로 보장되지 않으므로 다른 영상에도 적용할 가치가 있는 표현만 선택하세요.

선택 항목은 `incorrect,correct` UTF-8 BOM CSV에 추가되며 다음 검수 요청부터 반영됩니다. 추가 직전 원본은 `backend/dictionaries/backups/`에 자동 보존합니다. 다른 화면이나 Excel에서 CSV가 바뀌면 다시 확인하도록 안내합니다. 파일 잠금·쓰기 권한·디스크 오류에서도 원본 CSV와 자막을 보존합니다. 사이트에서 추가하는 동안 Excel/VS Code의 동시 CSV 편집은 피해주세요.

VS Code 또는 Excel에서 `backend/dictionaries/korean_terms.csv`를 수정합니다. 인코딩은 **UTF-8 BOM**, 열은 **incorrect,correct** 순서입니다. 왼쪽은 잘못 인식한 표현, 오른쪽은 교정할 표현입니다. 한 행에 매핑 하나를 등록하며 여러 오인식은 행을 나눕니다. `reason`은 제거했습니다. 기존 JSON은 보관용이며 운영 사전은 CSV입니다.

```csv
incorrect,correct
타자마,파자마
HR 디본관,HRD 본관
모비,로비
따페,카페
```

파일을 저장하면 **서버 재시작 없이 다음 검수 요청부터 반영**됩니다. 같은 문구의 서버 캐시도 사전 변경 시 무효화됩니다. 이미 검수 완료 상태에서 파일만 바꿨다면 수정 모드를 취소했다가 다시 **수정**을 누르세요(미저장 내용이 있으면 먼저 저장). 탭 전환만으로는 캐시를 재사용하므로 새 요청이 발생하지 않을 수 있습니다.

등록된 오인식 표현과 정확히 일치하는 구간에 **용어 확인 필요** 표시가 나오며 후보와 사유를 확인할 수 있습니다. 일반 조사 뒤붙임은 일부 지원하지만 임의 유사 단어나 문맥 오류를 추측하지 않습니다. 올바른 표현 자체는 사전에 있다는 이유로 강조하지 않습니다. 사용자의 클릭 없이 자동 교정하지 않습니다. 문맥에 따라 정상인 표현은 무조건 등록하지 말고 구체적인 구절로 등록하세요.

Excel에서는 **CSV UTF-8(쉼표로 분리)(*.csv)**로 저장합니다. 일반 CSV/CP949 또는 XLSX로 저장하지 않습니다. VS Code에서는 **UTF-8 with BOM으로 저장**을 선택합니다. 쉼표가 있는 표현은 CSV 따옴표로 감싸며 표현 내부 따옴표는 두 번 씁니다(Excel 저장 시 자동 처리). 헤더 순서·2개 컬럼을 유지하고 행을 추가하세요.

오인식과 올바른 표현이 같거나 중복·충돌하는 매핑은 오류입니다. CSV 형식·인코딩·파일 잠금 오류는 화면에 표시되며 편집·저장은 계속 가능합니다. Excel이 파일 읽기를 잠근 경우 저장 후 파일을 닫고 재검수하세요. 형식 오류를 고치면 다음 요청에서 복구됩니다. 최대 1MiB·10,000행입니다. 이 파일은 **오인식 검토 매핑**이며 Kiwi 형태소 분석용 사용자 사전이 아닙니다. 동적으로 Kiwi 단어를 등록하거나 Whisper 모델을 수정하지 않습니다.

주황색 표시는 CSV에 정확하게 등록된 잘못된 표현에만 적용합니다. 띄어쓰기·오타 추측·형태소 분석·유사도 후보는 생성하지 않습니다. 동일한 교정 전후 문구는 제외합니다. 안내 문구는 **주황색 표시는 사용자 사전에 등록된 교정 대상입니다. 클릭하면 수정됩니다.** 입니다. 후보가 없으면 **검토할 후보 없음**을 표시합니다.

완료된 영상에서 기존 **수정** 버튼을 누르면 편집을 즉시 시작하고 사용자 사전 매핑을 확인합니다. **주황색 제안의 ‘적용’ 버튼을 클릭하거나 Tab으로 선택한 뒤 Enter를 누르면 해당 부분만 현재 초안에 적용**합니다. 저장 전까지 다운로드에는 반영되지 않습니다. 적용 뒤 다른 후보는 위치를 보정해 유지하고 재검색합니다. 직접 입력으로 원문이 바뀐 오래된 후보는 적용하지 않습니다. **변경 저장**은 영구 저장, **취소**는 마지막 저장본 복구입니다. 현재 Chrome에서는 적용 직후 **Ctrl+Z**도 검증했으며 탭 전환으로 textarea가 재생성되면 브라우저의 입력 되돌리기 이력이 유지되지 않을 수 있습니다.

TXT/SRT/VTT/SMI 탭은 같은 편집 데이터를 사용합니다. 읽기 전용·저장·취소 후에는 검수 표시가 숨겨지며 표시용 태그는 자막·ZIP·MP4에 포함되지 않습니다. 입력 시 오래된 표시를 즉시 제거하고 약 650ms 후 재검수합니다. 검수 실패나 긴 구간의 검수 제외 상태에서도 편집·저장은 가능합니다.

버튼에는 **"기존단어" → "추천단어"**만 표시합니다. 클릭/Enter로 해당 초안만 변경되고 변경 저장 전에는 영구 저장되지 않습니다. 사전에 등록하지 않은 오류는 탐지하지 않습니다. 2열 전환 전 원본 CSV와 사유는 `backups/korean_terms-before-two-columns-20261015-094743.csv`에 보존했습니다. 상세 검증은 [KOREAN_REVIEW.md](KOREAN_REVIEW.md)를 참조합니다.

Windows에서 Chrome/Edge로 사용하는 로컬 자막 생성·검수 도구입니다. HTML/CSS/JavaScript 화면과 Python FastAPI를 사용하며 Node.js가 필요하지 않습니다. 추론은 CPU int8 방식의 faster-whisper로 실행합니다.

현재 Turbo는 한국어 파인튜닝 적용 전의 일반 `mobiuslabsgmbh/faster-whisper-large-v3-turbo` 캐시로 복구했습니다. `turbo` 별칭과 CPU/int8·오프라인 로딩을 유지합니다. 한국어 모델 폴더와 과거 결과/분석 로그는 보존하지만 새 Turbo 작업에서는 사용하지 않습니다.

## 디자인 개선 1단계: 토큰과 Pretendard

`frontend/tokens.css`에서 색상·간격·모서리·컨트롤 높이·텍스트 역할을 관리하고, `frontend/typography.css`에서 글자 위계를 적용합니다. 기존 `style.css`와 `portal.css`는 같은 색상 토큰을 참조합니다. 1단계는 글꼴과 토큰에 범위를 한정했습니다.

Pretendard 1.3.9 Variable WOFF2를 `/assets/fonts/pretendard/PretendardVariable.woff2`에서 제공합니다. 외부 CDN이나 시스템 폰트 설치 없이 font-display: swap으로 로딩하며, 원본의 SIL OFL 1.1 라이선스와 저작권 고지는 `frontend/fonts/pretendard/LICENSE.txt`에 보존합니다. 웹 UI만 적용했으며 영상 자막 렌더링의 폰트 설정은 유지합니다.

검증은 `python -B -X utf8 -m tests.design_stage1_browser`입니다. 새 시험 폴더의 비민감 문구로 폰트 로딩·글자 역할·네 탭·편집/비교·화면 크기만 확인하며 저장·Whisper 추론·MP4 렌더링은 실행하지 않습니다. 단계별 화면 피드백 후 헤더, 좌측 패널, 우측 패널 개선을 순서대로 진행합니다.

## 디자인 개선 2단계: 헤더·서비스 브랜딩

`frontend/header.css`에서 헤더 스타일을 분리합니다. 64px 높이와 본문 정렬선을 유지하고 방울이·서비스명·교육영상 업무 설명을 한 묶음으로 배치합니다. 캐릭터 원본은 수정하지 않고 52px 표시 영역을 사용합니다. 연결 상태와 로컬 실행 정보는 우측의 보조 정보로 정돈하고, 480px 이하의 작은 화면에서도 제목과 연결 상태를 우선 표시합니다.

검증은 `python -B -X utf8 -m tests.design_stage2_browser`입니다. 별도의 빈 시험 공간에서 1440×900/1280×768/1920×1080/480×768/360×768 헤더 정렬과 연결/재연결 상태를 확인합니다. 실제 데이터와 기능 JavaScript는 변경하지 않습니다. 헤더 피드백 후 3단계인 좌측 패널 개선으로 진행합니다.

## 디자인 개선 3단계: 좌측 설정·진행·영상 목록

`frontend/workspace-controls.css`에서 좌측의 세 영역을 구성합니다. 업로드·모델·구간 설정은 압축하고, 생성 버튼은 설정 스크롤 밖에 유지합니다. 처리 현황 아래 영상 목록만 독립적으로 스크롤하며 상태 갱신 중에도 스크롤 위치를 보존합니다. 지원 형식과 등록 정책은 작업 설정의 ‘등록 안내’에서 확인합니다.

`python -B -X utf8 -m tests.design_stage3_browser`는 별도 시험 공간에서 가상 영상 24개의 배치·스크롤·선택·모델·시간 입력·처리 상태 잠금을 확인합니다. 실제 추론이나 저장은 수행하지 않습니다. Chrome에서 Ctrl+F5 후 좌측을 확인하고, 화면 피드백 후 우측 자막 패널 개선으로 진행합니다.

## 최종 디자인: 자막 검수·상태·반응형

`frontend/subtitle-workspace.css`에서 영상 제목, 네 형식 탭, 자막 본문·편집, 원본 비교, 하단 액션과 다운로드 메뉴를 통일했습니다. 선택 탭은 블루 밑줄, 저장은 주요 액션, 상태는 보조 표시를 사용합니다. 900px 이하 화면은 세로 배치하며 작은 화면에서도 액션과 다운로드 메뉴가 넘치지 않도록 구성합니다.

`python -B -X utf8 -m tests.design_final_browser`로 6개 해상도의 최종 화면을 확인합니다. 실제 편집·저장·네 파일 다운로드·짧은 시험 MP4 회귀는 `python -B -X utf8 -m tests.four_formats_browser`로 검증했습니다. 상세 적용과 결과는 `DESIGN_COMPLETION_20261013.md`를 참조합니다. 서버에서 Ctrl+F5 후 적용 화면을 확인할 수 있습니다.

## 영상과 자막을 함께 검수

처리 현황은 소수점 없이 정수로 표시하며 확인된 새 진행률까지 1%씩 순차 갱신합니다. 실제 모델 로딩 → 음성 분석 → 자막 인식 → 구간 정리/저장 → 완료 단계와 경과 시간·서버 응답·마지막 진행률 갱신 시각을 함께 표시합니다. 새 세그먼트가 나오지 않을 때 숫자를 임의로 올리지 않습니다. 매우 짧은 단계는 화면 갱신 사이에 끝날 수 있습니다. 상세: `PROGRESS_UI_CHANGE_20261013.md`.

Chrome Video Speed Controller 확장이 추가하는 별도 속도 도구는 이 사이트에서 숨깁니다. 영상 접힘 상태에서 구간 재생을 누르면 플레이어가 펼쳐집니다. 키보드로 자막 목록을 탐색하면 자동 따라가기가 중지됩니다. CC 갱신 실패 시 오래된 트랙을 숨기고 탭 재선택으로 재시도할 수 있습니다. 심층 점검 결과는 `DEEP_AUDIT_20261013.md`, 검증은 `python -B -X utf8 -m tests.video_review_browser --stage 11`을 참조합니다.

완료된 영상을 선택하면 우측 상단에서 원본을 재생할 수 있습니다. 재생 시 현재 자막 구간이 강조되고 각 자막의 ▶ 시간 버튼으로 해당 시점에 이동·재생합니다. CC 버튼으로 한국어 VTT 자막을 켜고 끄며, ‘현재 자막 따라가기’로 목록 자동 스크롤을 조절합니다. 영상 접기는 재생을 멈추고 편집 공간을 넓힙니다.

기존 ‘수정 → 변경 저장’ 기능을 유지합니다. 편집 시작 시 따라가기는 꺼지고 미저장 편집본도 CC에 반영됩니다. 미저장 여부를 표시하며 다운로드는 마지막 저장본을 사용합니다. 저장·취소·영상 전환 시 CC도 일관되게 갱신합니다. Chrome 미지원 원본은 안내를 표시하고 자막 편집/다운로드를 유지합니다. 자동 영상 변환은 하지 않습니다.

검증 명령: `python -B -X utf8 -m unittest tests.test_video_review -v`, `python -B -X utf8 -m tests.video_review_browser --stage 10`. 격리 시험 공간에서 동작하며 Whisper 재추론 없이 기존 test_video.mp4 읽기 전용 재생과 합성 시험 자막을 사용합니다. 상세 단계별 완료 기준·변경 파일·결과는 `VIDEO_REVIEW_COMPLETION_20261013.md`를 참조합니다.

## 실행

### 내일 일반 Windows CMD에서 실행

1. Windows CMD를 실행합니다.
2. 아래 권장 명령을 입력합니다. 환경 활성화 없이 지정된 Python을 직접 사용합니다.

```bat
cd /d "C:\Users\40053511\subtitle-ai-project"
set HF_HUB_OFFLINE=1
set TRANSFORMERS_OFFLINE=1
"C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe" -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

3. 필요할 때만 같은 CMD에서 가상환경을 활성화합니다.

```bat
call "C:\ProgramData\miniforge3\condabin\conda.bat" activate "C:\ProgramData\miniforge3\envs\subtitle-ai"
python -c "import sys; print(sys.executable)"
```

출력이 `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`인지 확인합니다. 활성화 실패 시 위 절대경로 실행법을 사용하고 임의 재설치하지 않습니다.

4. Chrome에서 **http://127.0.0.1:8000** 접속. 새 코드가 보이지 않으면 Ctrl+F5.
5. 서버 터미널에 Application startup complete/Uvicorn running 확인. 별도 CMD에서 다음을 실행하면 정상 응답은 200입니다.

```bat
"C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe" -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/api/config').status)"
```

6. 편집을 저장하고 추론/MP4 완료를 기다린 뒤 서버 실행 터미널에서 Ctrl+C. 프롬프트 복귀·포트 해제를 확인하고 PC를 종료합니다.
7. 오류 확인: 프로젝트 위치/정확한 Python → 현재 터미널 서버 로그 → 중복 서버/8000 포트 → 모델 파일과 SUBTITLE_MODEL_TURBO 확인. Turbo는 일반 모델 캐시 또는 models/turbo이며 한국어 모델 폴더를 현재 Turbo 환경변수로 지정하지 않습니다. 메모리/디스크 부족, FFmpeg 준비도 확인합니다. 데이터/instance.lock을 임의 삭제하지 말고 다른 프로그램 프로세스를 종료하지 않습니다.

### Codex 대화 재개

별도 CMD에서:

```bat
cd /d "C:\Users\40053511\subtitle-ai-project"
"C:\Users\40053511\Tools\codex\codex-x86_64-pc-windows-msvc.exe\codex-x86_64-pc-windows-msvc.exe" resume --last
```

실행 파일과 --last 지원은 설치된 CLI 도움말로 확인했습니다. 복원에 실패하면 같은 경로로 새 Codex를 실행하고 DEVELOPMENT_STATUS.md, NEXT_STEPS.md, SPEC.md, README.md를 읽도록 요청합니다. 마지막 기록이 이 대화인지 실제 복원 성공 여부는 아직 검증하지 않았습니다. 인증/홈 경고는 일반 CMD의 USERPROFILE을 확인하며 `.codex`를 삭제하거나 초기화하지 않습니다.

아래는 기존 PowerShell/Miniforge 실행법으로 보존합니다.

회사 Windows 클라우드 PC의 **PowerShell**에서 다음 명령을 실행합니다. 이 방법은 Conda 활성화 없이 정확한 환경의 Python을 직접 사용합니다.

```powershell
Set-Location 'C:\Users\40053511\subtitle-ai-project'
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

브라우저에서 **http://127.0.0.1:8000**을 엽니다. 종료는 실행 터미널에서 `Ctrl+C`입니다. 진행 중인 추론 구간이 반환되면 작업이 중단되고 종료됩니다. 종료를 기다리는 동안 새 앱을 실행하지 마세요.

Conda를 활성화해서 실행하려면 **Miniforge Prompt**에서 다음을 사용합니다.

```bat
call C:\ProgramData\miniforge3\condabin\conda.bat activate subtitle-ai
cd /d C:\Users\40053511\subtitle-ai-project
python -c "import sys; print(sys.executable)"
python -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

Python 경로가 `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`인지 확인합니다. PowerShell에서 Conda 활성화를 원하면 다음을 사용합니다.

```powershell
& 'C:\ProgramData\miniforge3\shell\condabin\conda-hook.ps1'
conda activate subtitle-ai
Set-Location 'C:\Users\40053511\subtitle-ai-project'
python -B -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

회사 실행 정책 때문에 hook이 차단되면 정책을 변경하지 말고 첫 번째의 Python 절대 경로 명령을 사용합니다. Chrome 주소창에 `http://127.0.0.1:8000`을 입력하세요. 서버 종료 전 편집 중인 내용은 **변경 저장**으로 저장하고, 종료 터미널에서 `Application shutdown complete` 또는 프롬프트 복귀를 확인한 뒤 PC를 종료하세요.

내일 재개할 때는 먼저 [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md)와 [NEXT_STEPS.md](NEXT_STEPS.md)를 읽습니다. 오늘 테스트 DB와 결과는 `test_runs/`에 있으며, 기본 실행은 프로젝트 루트의 별도 `data/`를 사용하므로 초기 화면이 비어 있어도 테스트 결과가 삭제된 것이 아닙니다.

단일 앱 프로세스·단일 worker로 운영합니다. `--reload`와 다중 workers는 사용하지 않습니다. 데이터 폴더의 OS 잠금이 중복 실행을 차단합니다. localhost에만 바인딩하고, 인증·권한 기능 없이 사내망 전체에 공개하지 않습니다.

## 현재 작업 ZIP 일괄 다운로드

우측 자막 검수 하단의 **다운로드 ▾**는 선택 영상 한 개, 그 옆의 **일괄 다운로드 ▾**는 현재 작업의 완료 결과 ZIP입니다. 일괄 버튼은 현재 작업에 영상이 2개 이상이고 추론 시작 이력이 있을 때만 표시합니다. 등록 전/1개/다중 영상 등록만 한 draft 작업에서는 숨기며, 시작했지만 완료가 0개면 비활성화합니다. 과거 작업 선택·새로고침에서도 해당 작업의 저장된 상태로 복원하고 새 작업에서는 숨깁니다.

일괄 메뉴에서 TXT/SRT/VTT/SMI/MP4를 선택합니다. 확인창은 전체/가능/제외 수·제외 사유·각 파일의 저장 revision을 보여줍니다. 미완료·실패·인식 결과 없는 영상은 명시적으로 제외하고 가능한 결과만 받는 것은 확인 후 진행합니다. ZIP 준비/취소/받기 상태도 우측 하단에 표시합니다. 백엔드 API는 기존 그대로이며 단일 영상 ZIP API 지원 자체는 유지하지만 일반 단일 영상 UI에서는 일괄 버튼을 노출하지 않습니다.

미저장 편집본은 포함하지 않습니다. 확인창을 닫고 먼저 저장하거나 마지막 저장본으로 진행하세요. 대상 확인 이후 저장본이 달라지면 재확인을 요구하며, 실제 snapshot 고정 이후 추가 저장은 다음 ZIP에 반영됩니다. 원본 파일명 stem을 사용하고 충돌은 `_2` 등으로 구분합니다. SMI 인코딩은 일괄 메뉴에서 UTF-8/CP949를 선택합니다.

MP4를 명시적으로 요청한 경우에만 같은 revision의 정상 렌더를 재사용하고 필요한 영상만 기존 Worker에서 순차 생성합니다. 렌더 완료 개수·현재 영상·ZIP 생성 개수를 표시합니다. 한 영상이라도 생성 실패하면 영상/원인을 알리고 불완전한 ZIP은 제공하지 않습니다. 이미 완료된 정상 MP4는 보존합니다.

ZIP은 디스크에 청크 단위로 생성/전송합니다. 자동 다운로드가 차단되면 **ZIP 받기**를 누릅니다. 준비 취소·전송 종료/중단·만료·서버 종료 시 이 기능의 임시 ZIP/snapshot만 정리합니다. 최종 저장 성공은 Chrome 다운로드 목록에서 확인하세요. ZIP은 1회 전송 뒤 정리하므로 다시 받으려면 새로 준비합니다. 원본 영상·DB 자막·기존 렌더는 삭제하지 않습니다.

기본 용량 제한10GiB, 최소 여유512MiB, ZIP 보관1시간입니다. `SUBTITLE_BATCH_MAX_MB`, `SUBTITLE_BATCH_RESERVE_MB`, `SUBTITLE_BATCH_TTL_SECONDS`로 실행 전에 변경합니다. MP4와 ZIP을 함께 저장하므로 최종 ZIP 크기보다 더 많은 공간이 필요합니다. 준비 작업은 한 번에 하나이고 서버 재시작 후 자동 재개하지 않습니다.

집중 테스트는 `python -B -X utf8 -m unittest tests.test_batch_download -v`, Chrome 검증은 `python -B -X utf8 -m tests.batch_download_browser`입니다. 별도 test_runs와 기존 2초 영상으로 수행하며 Whisper 추론은 하지 않습니다. 상세: [BATCH_DOWNLOAD_CHANGE_20261014.md](BATCH_DOWNLOAD_CHANGE_20261014.md).

## 사용 순서

1. 파일 선택, 폴더 선택 또는 드래그 앤 드롭으로 영상을 등록합니다. 폴더의 하위 디렉터리도 포함합니다. 브라우저가 파일 바이트를 로컬 서버에 전송하며, 등록만으로 추론하지 않습니다.
2. Small / Medium / Large / Turbo 중 준비된 모델 하나를 선택하고 **자막 생성 시작**을 누릅니다. 파일명 숫자 자연 정렬 후 동명이면 상대 경로로 정렬하며, 한 번에 한 영상만 추론합니다. 중복 파일은 덮어쓰지 않고 별도 항목으로 등록합니다.
3. 전체·현재 영상의 처리 현황을 확인합니다. 진행률은 구간 종료 시각 / 영상 길이의 추정치이며, 완료 전에는 100%를 표시하지 않습니다. 실패 건수는 성공 건수와 별도로 표시합니다.
4. 완료 영상을 선택해 TXT/SRT/VTT/SMI로 검수합니다. **수정** 후 문구를 편집하고 **변경 저장**을 누릅니다. 타임코드는 읽기 전용이며, 네 탭 전환 중 같은 편집 내용이 유지됩니다.
5. **원본 비교**에서 AI 원본과 마지막 저장본의 모든 구간을 같은 행에 비교합니다. 삭제·교체는 빨강과 취소선, 추가·수정은 초록과 밑줄로 표시합니다. 긴 변경 문구는 계산량을 제한하기 위해 변경 범위 전체를 강조할 수 있습니다.
6. **다운로드**에서 마지막 저장본의 TXT/SRT/VTT/SMI 또는 자막이 삽입된 MP4를 받습니다. 기본 인코딩은 UTF-8(TXT는 BOM 포함)입니다. MP4 생성 전 편집을 저장하거나 취소해야 합니다.

### 네 형식의 공통 편집과 실제 파일 미리보기

TXT/SRT/VTT/SMI 탭은 같은 세그먼트 ID·시각·문구를 사용합니다. 어느 탭에서 수정하더라도 다른 탭의 입력창에 즉시 같은 draft가 표시됩니다. **변경 저장**은 공통 데이터만 저장하며 형식별 문자열을 별도로 저장하지 않습니다. 시간 정보는 기존처럼 읽기 전용입니다.

SRT는 번호와 콤마 밀리초 시각, VTT는 WEBVTT 헤더와 소수점 시각, SMI는 SAMI/SYNC의 밀리초 정보를 표시합니다. **실제 파일 내용 보기**를 펼치면 다운로드와 같은 서버 변환기가 만든 전체 파일 내용을 읽기 전용으로 확인할 수 있습니다. 편집 중에는 미저장 편집본을 미리 보고, 다운로드는 마지막 저장본을 사용한다는 안내를 표시합니다. 입력 중 파일 미리보기는 짧은 지연 후 갱신되며 탭의 문구는 같은 draft를 바로 사용합니다.

SMI는 `<SAMI>` 문서, 한국어 KRCC 클래스, `SYNC Start` 밀리초 시각, 끝/공백의 `&nbsp;`, 여러 줄의 `<br>`를 생성합니다. HTML 특수문자는 안전하게 이스케이프합니다. 붙어 있는 구간은 같은 시각의 다음 문구로 전환하며, 겹치는 구간은 해당 시각에 활성인 문구를 함께 유지합니다. 기준: [Microsoft SAMI 1.0](https://learn.microsoft.com/en-us/previous-versions/windows/desktop/dnacc/understanding-sami-1.0).

다운로드 메뉴의 **SMI 인코딩**에서 기본 UTF-8 또는 구형 플레이어용 CP949를 선택합니다. CP949 파일에는 `_cp949.smi` 이름을 사용합니다. 표현할 수 없는 이모지 등의 문자는 손실 치환하지 않고 UTF-8을 선택하라는 안내를 표시합니다. 실제 구형 플레이어별 지원은 해당 환경에서 확인하세요.

관련 API는 `POST /api/videos/{id}/preview?format=txt|srt|vtt|smi`(임시 draft 미리보기, DB 변경 없음), `GET /api/videos/{id}/download?format=txt|srt|vtt|smi`(저장본)입니다. SMI만 `encoding=cp949` 옵션을 지원합니다.

이번 변경의 검증: `python -B -X utf8 -m unittest tests.test_four_formats tests.test_webvtt tests.test_app.AppTests.test_save_conflict_original_export_and_persistence -v`. 브라우저 검증은 `python -B -X utf8 -m tests.four_formats_browser`입니다. 별도 시험 폴더와 비민감 문구·영상으로 실행하며 Whisper 추론은 시작하지 않습니다.

### 교육포털 CC용 WebVTT 다운로드

**변경 저장** 후 다운로드 메뉴의 **VTT 다운로드 · CC 자막**을 선택합니다. SRT와 VTT는 동일한 마지막 저장본·구간 단위·시작/종료 시각으로 생성됩니다. 미저장 변경은 다운로드에 포함되지 않습니다. 기존 TXT/SRT와 자막 삽입 MP4 메뉴도 유지됩니다.

VTT는 UTF-8, `WEBVTT` 헤더, 빈 줄로 분리한 cue, `HH:MM:SS.mmm` 타임스탬프를 사용하며 `text/vtt; charset=utf-8`으로 전달합니다. 문구의 `<`, `>`, `&`는 자막 마크업으로 해석되지 않도록 이스케이프하여 실제 표시 문구를 보존합니다. 밀리초 반올림 후 길이가 0이 되는 극히 짧은 cue는 VTT 규칙에 맞춰 1ms로 내보냅니다. 저장된 자막 데이터 자체는 변경하지 않습니다.

교육포털에는 원본 MP4와 VTT를 별도로 등록합니다. 포털 플레이어에서 해당 VTT를 한국어 자막 트랙으로 연결하면 CC로 켜고 끄는 방식으로 사용할 수 있습니다. 일반 HTML 연결 예시는 다음과 같습니다. 실제 CC UI와 등록 절차는 교육포털 플레이어 설정에 따릅니다.

```html
<video controls src="original.mp4">
  <track kind="subtitles" src="saved.vtt" srclang="ko" label="한국어">
</video>
```

형식 기준: [W3C WebVTT](https://www.w3.org/TR/webvtt1/). 포털에서 자막을 서비스할 때도 VTT의 MIME 형식을 `text/vtt`로 설정합니다. 다른 출처의 자막 파일을 연결한다면 해당 포털의 CORS 설정이 필요할 수 있습니다.

새 검증은 `python -B -X utf8 -m unittest tests.test_webvtt -v`이며 6개 테스트가 있습니다. `python -B -X utf8 -m tests.webvtt_browser`는 별도 테스트 폴더에서 Chrome의 실제 `<track>` 파싱을 확인합니다. 기존 결과나 원본 영상에 추론을 다시 실행하지 않습니다.

### 자막 구간 단위

모델 선택 아래에서 **자동 / 3초 / 5초 / 7초 / 10초 / 직접 입력**을 선택합니다. 직접 입력은 1~60초이며 소수 입력도 가능합니다. 모델과 구간 단위는 새 작업의 **자막 생성 시작** 시점에 고정되고 재시도에도 유지됩니다. 기존 완료 결과는 기존 자동 구간으로 보존됩니다.

자동은 기존 Whisper 구간을 그대로 사용합니다. 초 단위를 선택하면 단어 시각을 함께 인식한 후, 후처리에서 해당 길이의 시간창에 속한 단어를 분할·병합합니다. 단어를 중간에서 자르거나 무음 구간에 빈 자막을 만들지 않으므로 설정은 **목표 길이**이며 모든 구간이 정확히 같은 길이는 아닙니다. 단어 시각이 없거나 원문과 일치하지 않으면 원문을 우선 보존하고 띄어쓰기 경계의 시각을 추정합니다. 띄어쓰기 없는 긴 단어는 강제로 자르지 않습니다.

재구성한 구간 하나의 데이터로 TXT/SRT 표시, 편집, 저장, 비교, 다운로드, MP4를 처리합니다. 비교의 기준은 해당 단위로 재구성한 AI 원본이며, 재구성 전의 Whisper 문구·시각·단어 정보는 별도로 불변 저장됩니다. 비교 화면의 **Whisper 원본 보기**에서 원래 인식 결과를 확인할 수 있습니다. 기존 DB는 열과 원본 보관 테이블만 추가하며 기존 구간 ID·원본·저장본·리비전을 변경하지 않습니다.

헤더의 방울이 이미지는 사용자가 제공한 `references/bangwooli_header.png`를 수정 없이 `frontend/images/`로 복사한 리소스입니다. 블루 포털 스타일은 기존 레이아웃 CSS 위에 `frontend/portal.css`를 적용합니다.

읽기 전용 결과와 편집 draft, 저장본, 불변 AI 원본은 구분합니다. 미저장 상태로 파일·작업을 이동하거나 페이지를 닫으면 확인합니다. 저장되지 않은 draft는 새로고침 후 복원하지 않으며 저장된 내용과 작업 이력은 SQLite에서 복원합니다. 다른 탭에서 같은 자막을 저장하면 리비전 충돌을 알리고 기존 draft를 유지합니다. 최신 결과를 불러온 후 다시 편집해주세요.

MP4 렌더링은 요청 시점의 저장 리비전을 고정합니다. 추론과 동일한 worker 큐를 사용하므로 실행 중인 배치 뒤에 렌더링합니다. 생성 중에는 상태를 표시하며, 완료된 파일만 다운로드합니다. 렌더링 중 자막을 추가 수정해도 이미 요청한 MP4의 리비전은 바뀌지 않습니다. 새 저장본으로 MP4를 받으려면 다시 요청하세요.

실패한 추론은 진행 중인 배치가 끝난 후 대기열의 **재시도**로 처리합니다. 재시작으로 중단된 작업은 실패/중단 상태로 복구하며 자동으로 추론을 재개하지 않습니다. 완료 결과를 덮어쓰는 재추론·작업 삭제 기능은 제공하지 않습니다. 다른 모델로 다시 처리하려면 새 작업에 영상을 등록합니다.

## 파일 구조와 기존 자료 보존

```text
backend/app/        API, 설정, SQLite 저장 계층, 단일 worker
frontend/           로컬 정적 HTML/CSS/JavaScript
scripts/            승인된 리소스 준비, 로컬 브라우저 QA 지원
tests/              API·worker 테스트, 실제 영상 및 브라우저 통합 테스트
data/               실행 시 생성되는 SQLite와 인스턴스 잠금
uploads/            서버 ID로 저장한 업로드 복사본
outputs/            렌더링별 SRT와 새 MP4
models/small/       별도로 준비한 Small 모델
tools/ffmpeg/       프로젝트 내 FFmpeg와 출처·체크섬
test_runs/          실제 통합 테스트 전용 DB·업로드·내보내기·검증 보고서
```

기존 `test_whisper.py`, `test_whisper.ipynb`, `test_video.mp4`, `result/`와 Hugging Face 캐시는 앱에서 변경하지 않습니다. 앱은 기존 테스트 스크립트를 import하거나 실행하지 않습니다. 업로드에는 UUID 파일명을 사용하고 상대 경로는 표시용으로만 보관합니다.

`.gitignore`는 DB·업로드·결과·모델·FFmpeg·환경 파일·실제 미디어·자막·테스트 산출물·로컬 백업과 **references/ 전체 회사 참고자료**를 제외합니다. TXT 결과는 `result/`, `outputs/`, `test_runs/` 등 생성 위치 전체 제외로 보호됩니다. 다른 경로에 둔 실제 TXT 자막은 Git 작업 전에 별도로 제외하세요. 이 개발 작업은 Git 초기화·커밋·푸시를 수행하지 않습니다.

## 의존성 및 오프라인 실행

확인된 환경은 Python 3.12.15, faster-whisper 1.2.1, PyAV 18.1.0입니다. PyAV 버전을 임의로 올리지 마세요. `backend/requirements.txt`는 직접 실행 의존성, `backend/requirements-test.txt`는 httpx를 포함한 테스트 의존성입니다. `backend/environment-lock.txt`에는 검증 환경의 전체 패키지 버전을 기록합니다.

현재 환경에는 승인 후 FastAPI, Uvicorn, python-multipart, httpx 및 관련 의존성을 추가했습니다. 런타임 설치나 자동 다운로드는 없습니다. 새 환경에 설치하거나 인터넷에 연결하기 전에는 관리자의 승인된 절차를 따르세요.

모델 연결은 다음과 같습니다.

| 화면 | 모델 ID | 준비 위치 |
|---|---|---|
| Small | small | 프로젝트 `models/small/` 또는 기존 캐시 |
| Medium | medium | 기존 Systran/faster-whisper-medium 캐시 |
| Large | large-v3 | 기존 Systran/faster-whisper-large-v3 캐시 |
| Turbo | turbo | 기존 `mobiuslabsgmbh/faster-whisper-large-v3-turbo` 캐시 또는 `models/turbo/` |

로컬 폴더의 model.bin, config.json, tokenizer.json 및 vocabulary 파일을 확인합니다. 한국어 Turbo는 tokenizer_config.json·preprocessor_config.json까지 6개 파일을 확인합니다. 기존 캐시는 읽기 전용으로 사용하며 CPU int8, `local_files_only=True`, `language="ko"`, `task="transcribe"`, beam_size=5, VAD를 적용합니다. 모델이 없거나 로딩에 실패하면 오류를 표시하며 다운로드하거나 다른 모델로 대체하지 않습니다.

Turbo 버튼 이름과 크기는 유지하며 툴팁에 ‘일반 Whisper Large-v3 Turbo · 기존 모델’을 표시합니다. Large는 일반 Whisper Large-v3입니다. 한국어 모델로 생성된 과거 결과에는 한국어 모델 이력을 그대로 표시합니다. 새 작업은 기존 DB의 model 필드에 정확한 일반 Turbo repo ID를 기록하고 공개 API에는 호환용 별칭과 model_repo/model_revision을 제공합니다. 체크포인트 revision과 실행 옵션은 새 작업의 `outputs/model_metadata/<ID>.json`에 기록합니다. 기존 DB 컬럼·행·자막 결과를 마이그레이션하거나 덮어쓰지 않습니다.

보관된 한국어 모델 출처는 [Hugging Face 모델 저장소](https://huggingface.co/ghost613/faster-whisper-large-v3-turbo-korean)입니다. 해당 모델의 이전 검증 보고서와 원인 분석 로그는 그대로 보존합니다. 현재 운영 Turbo는 일반 모델 캐시이며 다운로드하지 않습니다. 업무망 배치는 [DEPLOYMENT.md](DEPLOYMENT.md)를 참조합니다. 모델 파일은 Git에 포함하지 않습니다.

프로젝트 FFmpeg는 FFmpeg 공식 다운로드 페이지가 안내하는 Gyan 빌드의 GitHub 배포본을 사용하며, 다운로드 SHA-256을 검증합니다. 출처는 `tools/ffmpeg/source.json`, 배포 라이선스는 같은 폴더에 있습니다. 시스템 PATH는 변경하지 않습니다. 이 빌드의 재배포는 포함된 GPL 라이선스 조건을 검토해야 합니다.

FFmpeg의 subtitles/libass 필터와 libx264를 사용합니다. Windows 기본 Malgun Gothic 폰트로 한국어를 렌더링합니다. 필터에는 서버가 만든 ASCII 파일명만 전달하고 사용자 영상 경로는 shell 없이 인자 배열로 전달합니다. FFmpeg가 없거나 subtitles 필터가 없으면 MP4 메뉴를 비활성화하고 이유를 표시합니다.

업무망 반입 시 승인된 PC에서 Python 3.12/Windows용 전체 wheel 묶음, 검증한 모델 폴더, FFmpeg 실행 파일·라이선스, 소스와 시스템 한국어 폰트를 준비하세요. 승인된 wheel 묶음으로 `pip install --no-index --find-links <wheel폴더> -r backend/environment-lock.txt`를 사용할 수 있습니다. 모델 번들의 라이선스와 소프트웨어 반입 정책도 확인합니다. 외부 CDN, 폰트 API, 외부 영상 업로드를 사용하지 않습니다.

## 설정

환경 변수는 실행 터미널에서 필요할 때만 설정합니다. 시스템 설정은 변경하지 않습니다.

| 변수 | 기본값 / 용도 |
|---|---|
| SUBTITLE_WORKSPACE_ROOT | 프로젝트 루트. DB·업로드·출력 분리용 |
| SUBTITLE_MAX_FILE_MB | 2048. 파일별 제한 |
| SUBTITLE_MAX_FILES | 200. 작업당 영상 수 제한 |
| SUBTITLE_CPU_THREADS | 4. CPU 추론 스레드 수 |
| SUBTITLE_FFMPEG | 선택적 FFmpeg 실행 파일 절대 경로 |
| SUBTITLE_MODEL_SMALL / MEDIUM / LARGE_V3 / TURBO | 모델별 로컬 폴더. 절대 경로 또는 프로젝트 루트 기준 상대 경로 |
| SUBTITLE_MODEL_TURBO_LEGACY | 선택 사항. 과거 일반 Turbo 작업 재시도용 로컬 폴더 |
| HF_HUB_CACHE | Hugging Face 캐시 위치 |

모델 변수의 실제 이름은 `SUBTITLE_MODEL_SMALL`, `SUBTITLE_MODEL_MEDIUM`, `SUBTITLE_MODEL_LARGE_V3`, `SUBTITLE_MODEL_TURBO`입니다. 기존 캐시 기본 위치는 사용자 홈의 `.cache/huggingface/hub`입니다.

## 테스트

API·저장·worker·보안·MP4 burn-in 테스트:

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m unittest tests.test_app -v
```

추론을 제어하는 API 테스트는 가짜 모델을 테스트에만 주입하며, 제품 앱에는 목업 결과가 없습니다. FFmpeg 테스트는 실제 인코딩과 영상 픽셀을 검증합니다. FFmpeg 미준비 시 해당 테스트만 건너뜁니다.

구간 단위·단어 보존·구 DB 마이그레이션·편집/내보내기/MP4 연계 테스트는 `python -B -X utf8 -m unittest tests.test_segmentation -v`로 실행합니다. 새 초 단위의 실제 추론 검증은 아래 통합 테스트에 `--interval 5`를 추가합니다. 기본 옵션 생략은 자동 구간이며, 실행별로 새 테스트 폴더가 생성됩니다.

사용자가 허용한 루트 `test_video.mp4`를 이용하는 실제 추론·수정·다운로드·재시작·MP4 통합 테스트:

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m tests.real_video_integration --model medium
```

실제 영상을 읽고 로컬에만 처리하므로 사용자 허가 후 실행하세요. 실행별 `test_runs/날짜-시각/`에 결과와 report.json을 저장하고 원본 자막 내용은 콘솔에 출력하지 않습니다. Small도 지원합니다. FFmpeg 미준비 시 보고서에 MP4 미검증을 명시합니다.

완료한 테스트 폴더를 대상으로 Chrome/Edge headless UI 테스트:

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m tests.browser_integration 'test_runs\<완료한 테스트 폴더>'
```

테스트 앱과 브라우저는 테스트 전용 데이터 폴더, localhost 8765/9233, 별도 프로필로 실행하고 종료합니다. 다른 앱이 해당 포트를 사용 중이면 종료하거나 테스트 포트를 변경하세요. 실제 자막을 화면에 불러오지만 스크린샷은 내용 없는 초기 화면만 저장합니다. 사용자 Chrome/Edge 프로필은 사용하지 않습니다.

Large와 Turbo는 `python -B -m tests.model_smoke`로 기존 테스트 영상의 15초 구간을 별도 파일로 추출해 순차 추론할 수 있습니다. 원본 영상은 변경하지 않으며 결과는 `test_runs/models-날짜-시각/`에 기록합니다. 이 테스트에도 원본 영상 사용 허가와 FFmpeg 준비가 필요합니다.

## 범위와 제한

- 로컬 단일 사용자 MVP입니다. 사용자 인증·권한 분리·사내망 다중 사용자 운영은 별도 단계입니다.
- 타임코드 편집, 완료 결과 덮어쓰기 재추론은 포함하지 않습니다. 원본 영상 플레이어와 자막 연결 검수, 현재 작업 저장본 ZIP 일괄 다운로드를 제공합니다.
- 미저장 draft는 브라우저 메모리에만 존재하며 저장 성공 후 서버에 영속화됩니다.
- 업로드 용량·영상 인코딩 시간이 클 수 있습니다. 디스크 공간을 확보하고 프로젝트 내부 업로드·산출물 보존 기간은 운영 정책으로 관리하세요.
- MP4는 새 파일로 재인코딩합니다. 기본 자막 스타일은 한국어 폰트, 흰 글자와 외곽선이며 사용자 지정 스타일 편집은 제공하지 않습니다.
