# 공식 Windows 모델 관리

공식 앱은 `bangul-subtitle-windows/`다. 음성 인식은 **Faster Whisper Large-v3 Turbo 하나**이며 텍스트 요약 모델과 역할이 다르다.

## 음성 인식

- 앱 ID: `turbo`.
- 저장소: `mobiuslabsgmbh/faster-whisper-large-v3-turbo`.
- 고정 revision: `0a363e9161cbc7ed1431c9597a8ceaf0c4f78fcf`.
- Windows CPU·CTranslate2 int8·`local_files_only=True`를 사용한다. 스레드는 기존 환경변수/설정 계약을 따른다.
- 최초 준비는 앱 폴더의 `download_models.bat`이다. 가중치는 Git에 넣지 않는다. `models/turbo/`의 설정·토크나이저와 모델 파일이 함께 필요하다.
- 실행기에서 `SUBTITLE_MODEL_TURBO`를 앱의 모델 폴더로 지정한다. 직접 서버 실행의 설정 탐색 순서는 기존 코드를 유지한다.

`models/MODEL_MANIFEST.json`은 **Git에 포함된 준비 명세**다. 실제 가중치·다운로드 캐시·설치 산출 `source.json`은 제외한다. 모델 교체·revision 변경은 이번 리팩토링에 포함하지 않는다.

## 텍스트 분석

경계는 Microsoft Harrier OSS v1 270M (MIT), 제목·영상 전체 요약은 Qwen3.5-0.8B Q8_0 (Apache-2.0)을 사용한다. 구간 요약은 생성하지 않는다. 공식 사용법·revision/SHA·메모리·추론 설정과 근거는 [현재 상세 설계](HARRIER_QWEN35_DESIGN.md)를 따른다.

- 모델: `models/harrier/`, `models/text-analysis/Qwen3.5-0.8B-Q8_0.gguf`.
- 실행: 검증된 llama.cpp b11789 CPU와 기존 Transformers/PyTorch CPU float32. Windows 버전은 requirements-windows.txt에 고정되어 있으며 새 패키지를 추가하지 않았다.
- 준비: 앱 시작 시 `prepare_analysis.py --check` 후 필요 리소스를 자동 준비한다. 명시 재검증은 `prepare_analysis.bat`이다. 추론 API는 내려받지 않는다. Harrier weight/tokenizer/config 고정 해시와 Qwen 크기/SHA를 확인한다.
- Linux: 대상용 의존성과 b11789 CPU llama-server를 준비하고 SUBTITLE_ANALYSIS_RUNTIME으로 지정한다. Linux에서 Windows zip을 추출하지 않는다. 실제 Rocky 설치/추론은 미검증이다.
- 오프라인: 준비 PC에서 리소스를 반입한다. SUBTITLE_EMBEDDING_MODEL/SUBTITLE_ANALYSIS_MODEL/SUBTITLE_ANALYSIS_RUNTIME은 고정 모델의 로컬 경로를 지정한다. 임의 다른 모델로 대체하는 설정이 아니다.
- 이전0.6B/4B 가중치·명세·결과는 읽기/명시 비교/복구용으로 남긴다. 설정 변경 결과는 stale이며 갱신한다. 사용자 자료·가중치·캐시는 Git에 포함하지 않는다.

## 과거 작업 호환성

Qwen ASR·Komix·Small 등의 모델 식별은 저장된 결과를 읽기 위해 보존한다. 새 API 요청·Worker 로딩에는 Turbo만 허용한다. Qwen 체크포인트 identity 검사와 이전 자료의 메타데이터는 유지하며, 보존된 supporting-model 명세를 신규 지원 모델 목록으로 해석하지 않는다.

가중치·캐시·사용자 DB를 삭제하거나 다른 모델로 대체하지 않는다. 과거 네 모델의 배치·검증 당시 기록은 [원문 보존](history/MODELS_before_refactoring.md)을 따른다. 과거 로딩 결과를 현재 지원 모델이나 현재 재검증 결과로 간주하지 않는다.

현재 검증과 한계는 [ENGINEERING](ENGINEERING.md), 설치 절차는 [Windows 안내](../bangul-subtitle-windows/README_WINDOWS.md)를 따른다.
