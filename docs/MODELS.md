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

기본 요약·목차·제목 모델은 사용자 지시에 따라 **Qwen3-0.6B Q8_0**으로 지정한다. Qwen3.5 계열이나 Qwen ASR가 아니다. 고정 llama.cpp CPU 실행기와 기존 비사고 설정을 사용한다.

- 기본 profile: `qwen3-06b-q8`, `Qwen/Qwen3-0.6B-GGUF`.
- 파일: `Qwen3-0.6B-Q8_0.gguf`, 639,446,688바이트.
- revision: `23749fefcc72300e3a2ad315e1317431b06b590a`.
- SHA256: `9465e63a22add5354d9bb4b99e90117043c7124007664907259bd16d043bb031`.
- `DEFAULT_SPEC`이 앱·준비 도구·smoke 기본값을 결정한다. 실행 배치도 이 파일을 확인한다. 누락·불일치 시 4B로 자동 대체하지 않는다.
- `BASELINE`은 기존 Qwen3.5-4B Q4_K_M의 고정 명세로 보존하며 명시적 비교에 사용한다. 가중치·기존 저장 결과는 삭제하지 않는다.
- 준비 도구는 기본 0.6B의 `resource.json`을 기록하며, 명시적 4B 준비는 `resource-qwen35-4b-q4.json`으로 분리한다.
- 모델 변경으로 이전 분석/대기 요청의 fingerprint가 다르면 갱신 필요 또는 `CONFIG_CHANGED`로 표시한다. 사용자가 생성·갱신하면 새 모델 결과를 별도 revision으로 저장하며 이전 결과를 덮어쓰지 않는다.

명세와 다운로드 검증은 `analysis_model_spec.py`와 `prepare_analysis.py`가 담당한다. 선택은 사용자 요구이며 정식 품질 우위 판정이 아니다. 실제 검증과 한계는 [ENGINEERING 13절](ENGINEERING.md#13-자막-분석-기본-모델-교체)을 따른다.

## 과거 작업 호환성

Qwen ASR·Komix·Small 등의 모델 식별은 저장된 결과를 읽기 위해 보존한다. 새 API 요청·Worker 로딩에는 Turbo만 허용한다. Qwen 체크포인트 identity 검사와 이전 자료의 메타데이터는 유지하며, 보존된 supporting-model 명세를 신규 지원 모델 목록으로 해석하지 않는다.

가중치·캐시·사용자 DB를 삭제하거나 다른 모델로 대체하지 않는다. 과거 네 모델의 배치·검증 당시 기록은 [원문 보존](history/MODELS_before_refactoring.md)을 따른다. 과거 로딩 결과를 현재 지원 모델이나 현재 재검증 결과로 간주하지 않는다.

현재 검증과 한계는 [ENGINEERING](ENGINEERING.md), 설치 절차는 [Windows 안내](../bangul-subtitle-windows/README_WINDOWS.md)를 따른다.
