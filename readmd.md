# 업로드 저장 구조 개선 작업 기록

작업일: 2026-10-20

분석·수정 시작 커밋: `dafd70a723d7de1bed1a7b13d6e29222e043547b`

## 변경 결과

새로 등록하는 영상은 작업별 폴더에 저장하고, 실제 영상 파일명은 원본 이름을 그대로 유지한다. 같은 작업 안의 동명 파일도 덮어쓰거나 이름을 바꾸지 않도록 영상별 하위 폴더로 구분한다.

```text
기존 등록 영상 — 위치와 파일명을 그대로 유지
uploads/
  <영상 ID>.mp4

새 등록 영상
uploads/
  <작업 ID A>/
    <영상 ID 1>/
      수업.mp4
    <영상 ID 2>/
      수업.mp4
  <작업 ID B>/
    <영상 ID 3>/
      수업.mp4
```

작업 ID는 작업 기록의 batch ID, 영상 ID는 각 영상의 job ID다. ID는 폴더 구분에 사용하고 영상의 basename은 바꾸지 않는다. 한글·공백·괄호·`#`·작은따옴표 및 확장자 대소문자도 유지한다. 예를 들어 `한글 영상 (원본) #1's.MP4`는 실제 파일도 같은 이름이다.

브라우저 폴더 업로드의 상대 경로는 기존처럼 DB의 `relative_path`에 보존해 표시·정렬에 사용한다. 디스크에서는 위의 작업/영상 ID 폴더로 구분한다. 같은 상대 경로를 다시 올려도 별도 영상 ID를 만들며 기존 파일을 교체하지 않는다. 등록만으로 추론을 시작하지 않는 기존 동작도 유지한다.

## 구현

| 파일 | 변경 내용 |
|---|---|
| [backend/app/upload_storage.py](backend/app/upload_storage.py) | 요청 소유 폴더 생성, 원본 파일명 검사, 작업/영상 폴더 분리, 실패 파일·빈 폴더 정리 |
| [backend/app/main.py](backend/app/main.py) | 서버에서 작업 ID를 먼저 생성해 저장 경로와 DB 작업을 일치시킴. 실제 업로드 파일명 유지 및 상대 경로 basename 대조 |
| [backend/app/store.py](backend/app/store.py) | 내부 `new_batch_id` 키워드 인수 추가. 선택한 신규 ID로 DB 작업 생성. 기존 register 호출 및 API 입력 형태 유지 |
| [backend/app/reset_jobs.py](backend/app/reset_jobs.py) | 기존 단일 UUID 파일과 새 작업/영상 폴더 모두 소유 경로로 검증. 새 폴더 구조에서도 초기화 journal·격리·재시도 유지 |
| [tests/test_upload_storage.py](tests/test_upload_storage.py) | 원본 이름·동명 파일·바이트/해시·재생·Range·구버전 호환·체크포인트·실패 정리 등 회귀 검사 |
| [tests/test_reset_jobs.py](tests/test_reset_jobs.py) | 새 구조 초기화, 구/신 구조 혼합, 디렉터리 이동 실패 후 복구, 공유·미확인 파일 보호 검사 추가 |
| [tests/test_app.py](tests/test_app.py) | 영상 처리 순서를 basename 대신 실제 DB 입력 경로로 검증하도록 기존 fixture 조정 |
| [tests/test_upload_guard.py](tests/test_upload_guard.py) | 작업 폴더 수와 내부 원본 파일 목록으로 저장 결과 검증 |

DB 테이블·컬럼 변경이나 기존 운영 데이터 마이그레이션은 없다. 기존 UUID 파일의 이동·이름 변경·삭제를 자동 수행하지 않는다. `jobs.path`가 실제 파일 위치를 가리키므로 구/신 구조의 원본 제공·추론·렌더 입력을 같은 방식으로 조회할 수 있다. 기존 draft 작업에 새 영상을 추가하면 그 작업에 구/신 경로가 함께 존재할 수 있으며 초기화도 둘 다 처리한다.

## 충돌·실패·정리 규칙

- 파일명에 번호를 붙여 변경하지 않는다. 동명 파일은 영상 ID 폴더로 구분한다.
- 작업/영상 식별자를 검증하고 symlink·junction 경로를 거부한다. 영상 폴더는 배타적으로 생성하고 파일은 `xb` 모드로 만들어 기존 파일을 덮지 않는다.
- Windows/Linux에서 그대로 안전하게 쓰기 어려운 파일명은 임의 치환하지 않고 해당 항목을 거부한다. 경로 구분자, 금지 문자, 제어문자, 끝의 공백/점, `CON`/`NUL` 같은 예약 이름이 대상이다. 상대 경로의 basename이 업로드 파일명과 다른 요청도 거부한다.
- 잘못된 영상·용량 초과·DB 등록 실패 시 이번 요청이 만든 파일과 빈 폴더만 정리한다. 업로드 정리에서는 재귀 삭제를 사용하지 않는다.
- 기존 작업에 추가 업로드하다 실패해도 먼저 등록했던 영상은 유지한다. DB 등록 이후 응답 조회가 실패한 경우에도 등록된 영상은 삭제하지 않는다.
- 작업 초기화는 새 구조의 영상 폴더를 검증한 뒤 기존 journal 절차로 격리·삭제한다. 다른 영상/작업이 공유하는 경로나 영상 폴더 안의 미확인 파일이 있으면 초기화를 거부한다.
- 정상 초기화 뒤 작업 상위 폴더는 비어 있을 때만 제거한다. 작업 폴더 바로 아래 별도 파일이 있으면 그 파일과 폴더를 보존한다.

## 검증

환경: Windows, `C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe`, Python 3.12.15. 패키지 설치 없이 기존 환경을 사용한다. API·DB 쓰기는 임시 workspace와 합성 미디어에 한정한다.

검증 명령:

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m unittest tests.test_upload_storage tests.test_upload_guard tests.test_reset_jobs tests.test_app tests.test_security_integrity tests.test_checkpoints tests.test_batch_control tests.test_static_assets tests.test_four_formats tests.test_video_review tests.test_worker_render_limits tests.test_worker_recovery -q
```

**통합 회귀 결과: 108개, 70.543초, OK(실패·오류·skip 0).**

검증에는 아래 항목이 포함된다.

- 한글·공백·괄호·작은따옴표·대문자 확장자 원본 파일명과 바이트/SHA-256 보존, source GET/HEAD/Range 응답.
- 다른 작업의 동명 영상, 같은 작업의 동명 영상·폴더 업로드·추가 업로드를 별도 경로로 유지. 이전 작업 영상과 자막 다운로드 불변.
- 기존 단일 UUID 경로와 새 경로 혼합 사용, DB 재열기, 새 경로의 checkpoint identity·재기동 복구·restart.
- 잘못된 영상·DB 등록 실패·추가 등록 실패·용량/공간 오류 뒤 소유 파일·빈 폴더 정리, 기존 영상 보호.
- 새 폴더의 초기화·부분 이동 실패 후 journal 복구·공유 경로 거부·미확인 파일 보호 및 기존 초기화 회귀.
- 합성 영상 기반 기존 추론 대역의 순차 처리·편집·출력, 새 원본명 경로의 짧은 실제 FFmpeg MP4 생성/디코딩, 네 자막 형식·미리보기·저장 버전 정합성.
- 토큰/Origin·링크·저장 충돌·SSE/Worker 실패 복구·URL prefix·정적 자산 검사.

실제 Whisper 가중치 추론을 수행한 결과는 아니다. 테스트 로그의 `ERROR:root`는 저장/렌더/조회/복구 실패를 의도적으로 주입한 케이스이며, 최종 unittest 결과와 함께 판단한다. 신규 저장 오류 검사는 기존 UploadGuard의 `OSError → 503` 응답 계약도 확인한다.

최종 검토에서는 multipart의 파일명에 폴더 경로가 섞인 요청도 basename으로 조용히 바꾸지 않고 거부하도록 확인했다. 그 뒤 아래 관련 검사를 다시 실행했다.

```powershell
& 'C:\ProgramData\miniforge3\envs\subtitle-ai\python.exe' -B -X utf8 -m unittest tests.test_upload_storage tests.test_upload_guard tests.test_app tests.test_static_assets -q
```

**최종 변경 후 재검증: 38개, 34.876초, OK(실패·오류·skip 0).** 앞의108개에 포함된 검사를 재실행한 것이므로 독립146개 통과로 합산하지 않는다. 새 저장 구조 검사12개와 새 초기화 검사5개를 추가했다. 변경 Python8파일의 AST 구문 검사, 이 문서의 상대 링크9개, 변경 파일 공백 검사도 통과했다.

## 적용 범위와 제한

- 변경은 새 업로드부터 적용한다. 이미 실행 중인 서버에는 정상 종료·재시작 후 새 코드가 적용된다. 이 작업에서는 운영 서버를 중지하거나 재시작하지 않는다.
- 이름과 폴더 구조를 개선한 것이며 영상 중복 복사 자체나 저장 용량은 줄이지 않는다. 내용 기반 중복 공유, 영상만 정리하는 UI, 결과 보존 삭제 기능은 이번 변경에 포함하지 않는다.
- 운영 DB·기존 업로드·사용자 영상·실제 CSV 사전·모델 가중치는 수정하거나 이동하지 않는다. 실제 Whisper 장시간 추론과 목표 Rocky Linux/Chrome 94 실기는 수행하지 않는다.
- 원본 이름 보존은 파일시스템의 파일명·전체 경로 길이 한도 안에서 가능하다. 저장 경로가 길거나 OS가 허용하지 않으면 등록이 실패할 수 있으며, 이를 우회해 이름을 바꾸거나 기존 파일을 덮지 않는다.
- [MANUAL.md](MANUAL.md)는 문서 앞부분에 명시한 `80fc75c...` 소스 기준의 교재다. 이 변경 이후의 업로드 저장 경로 차이는 본 작업 기록을 따른다.

Git 반영 대상은 위 구현·테스트와 이 기록 파일이다. 운영 자료와 무관한 변경을 함께 스테이징하지 않는다.
