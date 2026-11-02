# 로컬 Whisper 모델 관리

## 배치 목적과 현재 경로

프로젝트 폴더만 반입할 때 캐시에 있는 Medium/Large/Turbo가 빠질 수 있어, 2026-10-19에 네 운영 모델을 한곳에 배치했다. 기존 Small과 캐시는 변경하지 않았으며 외부 다운로드나 패키지 설치는 하지 않았다.

```text
models/
├─ small/
├─ medium/
├─ large-v3/
├─ turbo/
├─ MODEL_MANIFEST.json
├─ download-cache/                         # 기존 자료 보존
└─ whisper-large-v3-turbo-korean-ct2/        # 보관 실험 모델, 신규 Turbo 아님
```

각 운영 폴더에는 `model.bin`, `config.json`, `tokenizer.json`, vocabulary 파일과 해당 snapshot에 있던 보조 파일을 포함한다. 가중치 파일 하나만 옮기는 것으로 충분하지 않다. 프로젝트 루트가 바뀌어도 이 상대 구조를 유지하면 된다.

| ID | 저장소 | 보존 revision |
|---|---|---|
| small | Systran/faster-whisper-small | 536b0662742c02347bc0e980a01041f333bce120 |
| medium | Systran/faster-whisper-medium | 08e178d48790749d25932bbc082711ddcfdfbc4f |
| large-v3 | Systran/faster-whisper-large-v3 | edaa852ec7e145841d8ffdb056a99866b5f0a478 |
| turbo | mobiuslabsgmbh/faster-whisper-large-v3-turbo | 0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf |

Small의 revision은 기존 다운로드 metadata, 나머지는 복사 원본 snapshot 기준이다. `models/MODEL_MANIFEST.json`은 각 파일의 바이트 수·SHA-256·저장소·revision을 기록한 로컬 관리 자료이며 Git에서 제외된다. 모델을 교체하면 해당 기록도 별도 검증해야 한다.

## 실제 추론 경로 결정

1. `backend/app/config.py:Settings.model_path(name, repo_id)`가 로컬 폴더를 찾는다. 명시한 환경변수가 최우선이며, 없으면 작업 루트/소스 루트의 `models/<ID>`를 캐시보다 먼저 확인한다.
2. `backend/app/worker.py:Worker.load_model()`이 반환된 절대 경로를 직접 `WhisperModel`에 넘긴다. `device='cpu'`, `compute_type='int8'`, `local_files_only=True`, 기존 CPU 스레드 설정을 유지한다.
3. 모델 재사용 키에 실제 경로와 가중치 크기·수정 시각이 포함되므로 다음 로딩에서 경로가 바뀌면 기존 객체를 그대로 재사용하지 않는다. 이미 진행 중인 네이티브 추론을 교체하거나 강제 종료하지는 않는다.

현재 네 모델 환경변수 override는 없으므로 별도 소스 수정·사용자 절대 경로 하드코딩이 필요하지 않다. 다른 실행 환경에 `SUBTITLE_MODEL_*`가 설정돼 있으면 그 값이 우선하므로 확인한다. 명시적으로 고정해야 할 때는 서버를 실행하는 **동일 터미널**에서 다음과 같이 지정할 수 있다. 상대 경로는 소스 루트 기준이다.

```powershell
$env:SUBTITLE_MODEL_SMALL = 'models/small'
$env:SUBTITLE_MODEL_MEDIUM = 'models/medium'
$env:SUBTITLE_MODEL_LARGE_V3 = 'models/large-v3'
$env:SUBTITLE_MODEL_TURBO = 'models/turbo'
```

앱은 `.env`를 자동 로딩하지 않는다. 이번 작업은 실행 중 서버의 프로세스 환경을 바꾸거나 서버를 재시작하지 않았다. 기존 탐색 코드가 새 폴더를 발견하므로 기본 구성에서는 다음 로딩부터 적용된다.

## 복사 및 체크포인트 보호

캐시 snapshot의 symlink는 복사본의 실제 파일로 풀었다. 따라서 복사본이 기존 캐시 디렉터리를 링크로 의존하지 않는다. Medium/Large/Turbo는 임시 폴더에서 전체 파일 복사·원본/복사본 SHA-256·크기·수정 시각 일치를 검사한 뒤 최종 이름으로 변경했다. 기존 목적지 파일을 덮어쓰지 않았다.

체크포인트의 모델 식별은 파일 크기·mtime을 사용하므로 복사 시 이를 보존했다. `model_identity()`가 snapshot 경로 대신 로컬 폴더에서도 같은 revision을 반환하도록 다운로드 metadata 첫 행에 원본 revision을 유지했다. 이는 현재 중단 작업의 DB/체크포인트 내용을 수정한다는 뜻이 아니다. 미래에 다른 revision으로 바꾸면 기존 체크포인트의 재개가 거부될 수 있다.

캐시는 다른 프로그램이나 과거 작업에서 사용할 수 있어 삭제하지 않았다. 중복 저장 공간이 남아 있으며 캐시 정리는 별도 판단이 필요하다. 이 모델 폴더 정리는 업로드 영상·SQLite·CSV·백업·기존 실험 모델의 삭제 작업이 아니다.

## 검증과 이식 시 한계

- 네 모델의 필수 파일과 모든 복사 파일 해시 확인. Small은 변경 없이 해시 기록.
- `Settings.model_path()`가 네 프로젝트 폴더를 선택하고 `model_identity()`의 revision이 복사 전과 같음을 확인.
- 실제 `Worker.load_model()`→faster-whisper 생성자의 경로·CPU/int8·offline 인자를 검사하고 모델별 별도 프로세스에서 **네 모델 모두 로딩 통과**했다. 같은 Worker의 두 번째 로딩은 객체 재사용도 확인했다.
- 운영 `/api/config`는 HTTP 200, 네 모델 available=true. 모델 파일 존재 확인이지 네 모델의 실제 인식 정확도 측정은 아니다.
- 장시간 교육영상 재추론·업무 영상 수정·운영 DB 변경은 하지 않는다. 짧은 무음 API 검사는 실제 한국어 음성·경계 품질 검증을 대신하지 않는다.
- Git에는 가중치가 없으므로 다른 PC에는 `models/<ID>`의 **실제 파일**을 별도 반입한다. Windows에서 받은 wheel/FFmpeg 실행 파일을 Rocky Linux용으로 그대로 사용할 수는 없다. Linux CTranslate2 CPU 로딩과 저장 경로·권한을 별도 검증한다.

실행 증거는 Git 제외 `test_runs/model-organization-20261019/report.json`과 모델별 로그에 있다. 로딩 및 0.5초 합성 무음 transcribe 호출은 Small 5.109초, Medium 13.922초, Large-v3 25.328초, Turbo 13.828초에 완료됐다. 이는 한 번의 로딩/API 점검 시간이며 실제 음성의 처리 속도 비교가 아니다. 기본 VAD가 무음을 제외해 네 검사 모두 결과 0구간이었으므로 음성 디코딩 정확도·실제 발화 품질을 검증한 것으로 해석하지 않는다. 네 모델의 실제 가중치 로딩과 Worker에 전달한 로컬 경로는 별도로 검사했다.

상위 실행 안내는 [README](../../README.md), 잔여 검증은 [NEXTSTEP](NEXTSTEP.md) 참조.
