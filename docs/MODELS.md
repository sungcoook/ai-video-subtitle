# 공식 Windows 모델 관리

공식 앱은 `bangul-subtitle-windows/`다. 음성 인식 모델(Faster Whisper)과 텍스트 분석 모델(Harrier·Qwen)은 역할이 다르다. 아래 값은 2026-11-01 현재 코드(`backend/app/config.py`, `analysis_model_spec.py`, `analysis_embedding.py`, `MODEL_FILES.txt`) 기준이다.

## 음성 인식

사용자가 작업을 시작할 때 **Small·Medium·Large** 중 하나를 고른다(사용자 확정 R-02). 기본은 Large이며 내부 ID는 `turbo`다(`config.py` `ACTIVE_MODELS`, `DEFAULT_MODEL`).

| 화면 이름 | 앱 ID | 저장소 | 고정 revision | 가중치 |
|---|---|---|---|---|
| Small | `small` | `Systran/faster-whisper-small` | `536b0662742c02347bc0e980a01041f333bce120` | `models/small/model.bin` (483,546,902 B) |
| Medium | `medium` | `Systran/faster-whisper-medium` | `08e178d48790749d25932bbc082711ddcfdfbc4f` | `models/medium/model.bin` (1,527,906,378 B) |
| Large | `turbo` | `mobiuslabsgmbh/faster-whisper-large-v3-turbo` | `0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf` | `models/turbo/model.bin` (1,617,884,929 B) |

- 원래 Large-v3는 새 추론에 쓰지 않는다. 지원을 끝낸 모델(qwen3-asr·komix·large-v3)의 코드는 2026-10-31에 삭제했고, 그 모델로 저장된 옛 작업은 읽기만 되며 재시작하면 409로 거절된다.
- Windows CPU·CTranslate2 int8·`local_files_only=True`로 연다(`worker.py` `load_model`). 로컬 파일이 없으면 다른 모델로 대체하지 않고 실패시킨다.
- 최초 준비는 `방울자막 실행.bat`(= `start_windows.bat`)이 `download_models.py --check`로 확인하고 없는 모델을 받는다. 수동 준비는 `download_models.bat`. 모델 폴더에는 `model.bin`·`config.json`·`tokenizer.json`과 `vocabulary.json` 또는 `vocabulary.txt`가 있어야 한다(`config.py` `REQUIRED_MODEL_FILES`).
- 모델 폴더 위치는 환경변수 `SUBTITLE_MODEL_<ID 대문자>`(예 `SUBTITLE_MODEL_TURBO`)로 바꿀 수 있다(`config.py` `model_path`). 기본은 `models/<id>/`. 실행기(`run_windows.py`)는 사용자가 정한 값을 덮어쓰지 않는다(2026-11-03). 다만 실행 bat의 모델 확인·받기(`download_models.py`)는 이 변수를 보지 않고 늘 `models/<id>/`를 확인한다.
- `models/MODEL_MANIFEST.json`은 Git에 포함된 준비 명세(파일별 크기·SHA256)다. 가중치·다운로드 캐시는 Git에 넣지 않는다.

## 텍스트 분석

목차 창 신호(임베딩)는 Microsoft Harrier OSS v1 270M(MIT), 목차 계획(anchor)·제목·소제목·구간 요약·전체 요약·키워드는 **Qwen3.5-4B Q4_K_M(Apache-2.0) 하나를 공유**한다(사용자 결정, ENGINEERING 7.2). 알고리즘·추론 설정과 근거는 [ENGINEERING](ENGINEERING.md) 7절을 따른다.

| 역할 | 모델 | 고정 식별 | 위치 |
|---|---|---|---|
| 목차 창 신호 임베딩 | `microsoft/harrier-oss-v1-270m` | revision `31de22b673913c7d658c0f03f792d77c2dcf8ebd`, `model.safetensors` SHA256 `90933b68…cb51a` (536,221,640 B) | `models/harrier/` + `resource.json` |
| 목차 계획·제목·소제목·구간 요약·전체 요약·키워드 | `Qwen/Qwen3.5-4B`, GGUF `unsloth/Qwen3.5-4B-GGUF` Q4_K_M | revision `e87f176479d0855a907a41277aca2f8ee7a09523`, SHA256 `00fe7986…ef11a4` (2,740,937,888 B) | `models/text-analysis/Qwen3.5-4B-Q4_K_M.gguf` + `resource.json` |
| 실행기 | llama.cpp `b11789` Windows CPU x64 `llama-server` | ZIP SHA256 `b99906dc…ed8f0` | `tools/llama/` |

- 추론 설정: 문맥 8,192 토큰, 출력 예약 1,500, 여유 256, 제목 발췌 예산 2,800, temperature .2, top_p .8, top_k 20, presence .2, seed 42, thinking 끔(`analysis_model_spec.py` `DEFAULT_SPEC`). Harrier는 Transformers/PyTorch CPU float32, last-token pooling, L2 정규화.
- 준비: 앱 시작 시 `prepare_analysis.py --check` 뒤 필요하면 `prepare_analysis.bat /auto`가 GGUF·llama.cpp ZIP·Harrier를 내려받고 크기·SHA256을 확인한다. 추론 중에는 내려받지 않는다.
- 패키지: Windows 버전은 `requirements-windows.txt`에 고정(torch 2.8.0, transformers 5.20.2 등). llama.cpp는 pip 패키지가 아니라 실행 파일이다.
- Linux: 대상 OS용 `llama-server`를 직접 두고 `SUBTITLE_ANALYSIS_RUNTIME`으로 지정한다(Windows ZIP을 Linux에서 풀지 않는다). 실제 Rocky 설치·추론은 미검증이다.
- 오프라인·경로 변경: `SUBTITLE_EMBEDDING_MODEL`(Harrier 폴더), `SUBTITLE_TEXT_MODEL`(GGUF 파일; 옛 이름 `SUBTITLE_ANALYSIS_MODEL`·`SUBTITLE_SUMMARY_MODEL`은 2026-11-02 부터 읽지 않는다), `SUBTITLE_ANALYSIS_RUNTIME`(llama-server)으로 **고정 모델의 로컬 경로**를 지정한다. 다른 모델로 바꾸는 설정이 아니며, 해시가 다르면 거절된다.
- 모델·설정 지문(`fingerprint`)이 바뀌면 저장된 목차·요약은 "갱신 필요(stale)"가 되고 자동으로 덮어쓰지 않는다. 0.6B·0.8B 비교 프로필은 2026-10-31에 삭제했다(과거 측정 기록은 Git 이력과 `docs/history/`).

## 과거 작업 호환성

- 삭제한 음성 인식 모델(qwen3-asr·komix·large-v3)로 만든 작업은 저장된 자막을 읽을 수 있지만 새 요청·Worker 로딩에는 Small·Medium·Large(turbo)만 허용한다.
- 가중치·캐시·사용자 DB를 삭제하거나 다른 모델로 대체하지 않는다. 과거 모델의 배치·검증 당시 기록은 [원문 보존](history/MODELS_before_refactoring.md)을 따르며, 그 결과를 현재 지원 모델이나 현재 재검증 결과로 간주하지 않는다.

현재 검증과 한계는 [ENGINEERING](ENGINEERING.md), 설치 절차는 [Windows 안내](../bangul-subtitle-windows/README_WINDOWS.md)를 따른다.
