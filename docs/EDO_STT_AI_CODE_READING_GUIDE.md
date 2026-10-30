# edo_stt_ai 코드 정독 가이드

기준: 2026-10-27 로컬 소스 정적 확인. 모델 추론·웹 실행·Java 빌드·DB 접속은 수행하지 않았다. 아래 순서는 학습을 위한 권장 순서이며, 실제 실행 순서는 별도로 표시한다. 기존 방울자막 앱과 독립된 소스이므로 방울자막의 모델·CPU 정책을 이 코드에 대입하지 않는다.

## 1. 먼저 전체 구조를 잡기

이 폴더에는 다음 세 부분이 있다.

| 부분 | 역할 | 시작점 |
|---|---|---|
| Python 분석 | 영상/음성 → 자막 → 주제 구간 → 제목·요약·태그 → 파일 | water_STT/main.py |
| Python 웹 관리자 | 설정 편집, 파일 업로드, 분석 및 STT 서버 프로세스 실행·상태 확인 | water_STT/manager.py |
| Java 데몬 | DB의 분석 요청 조회, Python 명령 실행, 결과 JSON 해석·DB 반영 | Java의 VideoAnlsMain.java |

**중요: Java가 함께 들어 있다고 해서 현재 Python과 바로 연결되는 것은 아니다.** Java가 만드는 명령 옵션과 현재 Python argparse가 다르다. 아래 Java 단계에서 반드시 대조한다.

Python의 주 실행 흐름:

```text
main() → 인자 해석·출력 폴더 준비 → run_pipeline()
  → VadSplitter.split(): 오디오 분할 또는 분할 캐시 재사용
  → 전사 JSON이 모두 있으면 로드
    없으면 local / server / api 중 선택해 청크 전사
  → merge_results(): 전체 시간축·텍스트·SRT 병합
  → SegmentPlanner.plan(): 주제 구간·제목·구간 요약 생성
  → Summarizer.summarize(): 영상 전체 요약·태그
  → 300초 이상이면 SRT 교정 요청
  → _plans_to_sections() → save_all()
  → 성공 판정에 따라 last_result.json 캐시 저장
```

웹으로 시작하면 그 앞에 “server-run → manager → 업로드 → main.py 자식 프로세스 실행”이 붙는다. STT 서버는 manager와 별개의 서버다.

## 2. 읽는 방법과 기록 양식

각 단계에서 아래 다섯 항목을 직접 써보고 다음 단계로 넘어간다.

1. **입력:** 어떤 타입·필드·시간 단위로 받는가?
2. **처리:** 핵심 규칙은 무엇이고 어떤 함수를 호출하는가?
3. **출력:** 누가 받아서 어디에 쓰는가?
4. **상태:** 캐시·파일·설정·전역 객체를 읽거나 바꾸는가?
5. **실패:** 예외를 올리는가, 빈 결과를 반환하는가, 대체 결과로 계속하는가?

함수 안에서 모르는 함수가 나올 때마다 끝없이 따라가지 말고, 이름과 입출력만 적고 현재 흐름을 먼저 끝낸다. 이후 아래 순서대로 구현을 채운다.

추천 추적 예시: “원본 120초 위치에서 시작한 청크 안의 3.2초 발화가 최종 JSON에서 어떤 시각으로 저장되는가?”와 “LLM 요청 한 번이 실패하면 최종 완료 여부는 어떻게 되는가?”를 끝까지 추적한다.

## 3. 권장 정독 순서

### 01. 사용 목적과 결과 모양

읽기: 상위 README.md → [USER_GUIDE.md](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/USER_GUIDE.md) → [settings.example.json](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/settings.example.json) → [formatter.py:54](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/output/formatter.py:54).

- README·사용 설명서는 기능 지도를 얻기 위해 읽는다. 실제 동작은 코드와 대조한다.
- formatter의 to_output_json()에서 최종 키를 먼저 확인한다: summary_all_text, tag_all_text, error_message, local, timeline_text, contents_text.
- 샘플은 water_STT/results/js105.json과 상위 요약 결과파일의 JSON 중 하나만 골라 키 구조를 비교한다. 샘플이 현재 버전에서 생성됐다고 가정하지 않는다.
- 이 단계에서는 자막 전문을 정독할 필요가 없다.

**확인 질문:** “전체 요약·구간 요약·시간 포함 대본·시간 없는 대본은 각각 어느 필드인가?”

### 02. 실행 흐름의 지도

읽기: [main.py:528](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/main.py:528)의 main() → [build_parser():221](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/main.py:221) → [run_pipeline():244](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/main.py:244).

- 첫 회독에서는 run_pipeline의 세 단계와 저장 부분만 읽는다.
- 입력 검사, STT 캐시 우선 확인, auto의 서버→로컬 선택, skip_llm, 300초 교정 분기를 표시한다.
- 구간 계획 실패는 전체 구간 대체 결과로, 요약 실패는 로그 후 계속 진행할 수 있다.
- 처음부터 의존성 검사·로그 출력 문장을 모두 파고들 필요는 없다.

**확인 질문:** “STT 실패·구간 계획 실패·전체 요약 실패·파일 저장 실패는 호출자에게 같은 방식으로 전달되는가?”

### 03. 설정값이 들어오는 경로

읽기: [config/settings.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/config/settings.py) → settings.example.json → main.py의 argparse와 run_pipeline 앞부분 재확인.

- settings.json 로드 → 기본값 적용 → Settings 객체 생성 → 상대 경로의 프로젝트 루트 기준 해석을 따라간다.
- 모델 경로·장치·연산 정밀도·언어, 오디오 분할, STT 병렬 수, LLM 병렬 수·토큰 상한, 출력·캐시 경로를 묶어서 정리한다.
- CLI의 기본 mode는 auto, 웹 업로드 라우트의 기본 mode는 local이다. 설정 파일에 있는 값이 모든 진입점의 기본값으로 자동 적용되는지 따로 확인한다.
- 예제/기본 설정에 모델 이름이 있어도 실제 가중치나 서버가 준비됐다는 뜻은 아니다.

**확인 질문:** “명령 인자와 settings.json이 다르면 무엇이 우선하며, 설정을 저장한 뒤 이미 떠 있는 객체도 바뀌는가?”

### 04. 데이터 타입과 시간 좌표

읽기: [stt/whisper_types.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/whisper_types.py) → [audio_utils.py:85](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/audio_utils.py:85)의 AudioChunk → [srt_merger.py:61](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/srt_merger.py:61)의 MergedResult.

- AudioChunk → TranscribeResult → MergedResult의 연결을 그린다.
- 초(float)와 밀리초(int), 청크 상대 시각과 원본 절대 시각을 구분한다.
- WordSegment라는 이름만 보고 항상 단어 한 개라고 판단하지 않는다. 서버 모드는 SRT 블록 전체를 하나의 WordSegment로 만든다.

**확인 질문:** “start=3.2는 청크 기준인가 원본 기준인가? 어느 함수에서 오프셋을 더하는가?”

### 05. 오디오를 나누는 과정

읽기: [vad_splitter.py:53](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/vad_splitter.py:53)의 split() → _get_cut_points() → _export_chunks() → [audio_utils.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/audio_utils.py)의 load_audio(), get_silence_ranges(), find_nearest_silence(), export_chunk() → manifest 저장·로드.

- 실제 호출하는 무음 탐지는 pydub의 detect_silence다. VadSplitter라는 이름만으로 신경망 VAD를 사용한다고 해석하지 않는다.
- 목표 분할 시각 주변의 무음을 어떻게 고르는지, 무음이 없을 때 어디서 자르는지 확인한다.
- 긴 파일 무음 탐지의 슬라이스와 실제 STT용 청크는 다른 단위다.
- 캐시 폴더가 파일 stem으로 정해지는 점, manifest가 검사하는 파라미터와 파일 조건을 확인한다.

**확인 질문:** “다른 폴더의 같은 이름 영상이나 내용이 바뀐 영상이 같은 캐시를 만날 가능성을 무엇으로 막는가?” 코드에 실제로 있는 검사만 답한다.

### 06. 로컬 음성 인식 하나를 끝까지

읽기: [local_whisper.py:125](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/local_whisper.py:125)의 LocalWhisper → transcribe_chunks() → _transcribe_one() → _run_transcribe() → 상단 모델·장치 선택 함수.

- 모델 로드·재사용과 청크 병렬 처리를 구별한다.
- faster-whisper에 전달하는 옵션, word timestamps를 공통 타입으로 바꾸는 과정, 원본 시각 오프셋을 찾는다.
- 청크 캐시 읽기·쓰기와 전사 실패 결과가 병합 단계로 어떻게 전달되는지 기록한다.
- 여러 작업이 동시에 끝나도 최종 청크 순서를 어떻게 보장하는지 확인한다.

**확인 질문:** “모델은 청크마다 로드되는가? 실패한 청크가 있어도 나머지 결과를 쓸 수 있는가?”

### 07. 서버·API 음성 인식의 차이

읽기: [main.py:195](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/main.py:195)의 _resolve_whisper() → [server_whisper.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/server_whisper.py) → [srt_parser.py:71](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/srt_parser.py:71) → [api_whisper.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/api_whisper.py).

서버 내부는 [run_server.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt_server/run_server.py) → [model_loader.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt_server/model_loader.py) → [server.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt_server/server.py) → [transcriber.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt_server/transcriber.py) 순서로 읽는다.

- 서버 경로는 WAV 바이트 POST → SRT 응답 → SRT 블록을 공통 타입으로 변환한다.
- local/server/api가 같은 TranscribeResult를 돌려줘도 시각의 세밀함이 같다고 가정하지 않는다.
- auto의 최초 서버 확인과, 전사 중 ServerTranscribeError 발생 시 로컬 대체를 나눠 본다.
- HTTP 오류 재시도와 연결 오류 재시도의 차이, 서버 모델 상주와 동시 요청 제어를 확인한다.

**확인 질문:** “서버가 살아 있지만 모델은 미로딩일 때, 처리 도중 연결이 끊길 때 각각 어떤 경로로 가는가?”

### 08. 자막 병합과 SRT 생성

읽기: [srt_merger.py:108](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/stt/srt_merger.py:108)의 merge_results() → _remove_overlaps() → _build_srt() → extract_text_range().

- 청크 순서, 실패 결과 취급, 중복 제거 기준, 한 자막을 끝내는 규칙을 확인한다.
- words·full_text·srt_text가 같은 중간 결과에서 어떻게 만들어지는지 정리한다.
- MergedResult.duration_sec가 무엇을 기준으로 정해지는지 확인한다.
- 주제 구간의 경계와 화면 자막 한 줄의 경계는 다르다.

**확인 질문:** “중복 제거가 텍스트·시간 중 무엇을 기준으로 이루어지고, 주제 구간의 원문은 어떤 조건으로 추출되는가?”

### 09. 목차 생성의 전체 지도

읽기: [segment_planner.py:131](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/segment_planner.py:131)의 SegmentPlan → [plan():211](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/segment_planner.py:211) → [strategy.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/strategy.py).

plan()은 다음 순서로 표를 만들어 놓고 읽는다.

| 순서 | 처리 | 읽을 함수 |
|---|---|---|
| 1 | 텍스트 압축·Tier 결정 | _compress_text(), select_tier() |
| 2 | 의미 경계 신호 계산 | BoundaryDetector.compute_signal() |
| 3 | LLM 입력용 청크 분할·목표 수 배분 | _split_into_chunks(), _distribute_target_to_chunks() |
| 4 | 구간 시작 문구 생성 | _run_anchor_plan_gpt() |
| 5 | 문구를 실제 시각으로 변환 | _resolve_anchors() |
| 6 | 구간별 제목·소제목·요약 생성 | _run_label() |
| 7 | T3 이음매 조정·길이 균형 조정 | _run_refine(), _rebalance_by_duration() |
| 8 | 구간 수가 달라지면 LABEL 재실행 | plan()의 label_count 비교 |
| 9 | 실제 구간 원문·SRT 채우기 | extract_text_range(), _extract_segment_srt() |

**확인 질문:** “임베딩이 최종 목차를 단독 결정하는가? LLM은 시각을 직접 정하는가, 시작 발화 문구를 고르는가?”

### 10. 임베딩과 경계 후보의 원리

읽기: [embedder.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/embedder.py) → [boundary_detector.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/boundary_detector.py) → planner의 [_split_into_chunks():347](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/segment_planner.py:347), _find_best_boundary_within(), _top_candidates().

- 텍스트 창의 크기·간격 → 임베딩 벡터 → 이웃 창 유사도 → depth score 순서로 따라간다.
- 모델 경로/이름, E5 계열 접두사 처리, 장치 선택, 벡터 정규화·유사도 계산을 본다.
- 신호가 계산되지 않는 짧은 입력에서 청크 분할이 어떻게 작동하는지 확인한다.
- 70,000자·5,000자 같은 제한은 문자 수다. 토큰 상한과 구별한다.

**확인 질문:** “depth score가 높다는 뜻은 무엇이며, 그 위치가 곧 최종 구간 시작점이 되는가?”

### 11. LLM 통신 계층과 프롬프트

읽기: [vllm_client.py:53](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/llm/vllm_client.py:53)의 LLMMessage·LLMResponse → chat() → achat() → achat_many() → _build_payload() → [prompts.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/llm/prompts.py)의 ANCHOR_PLAN 관련 상수.

- 요청 payload·응답 파싱, 비동기 요청, 동시 실행 제한, 재시도·오류 반환을 구별한다.
- 코드의 “GPT”라는 주석과 실제 서버 URL·model 설정을 구분한다.
- 프롬프트는 각 호출 함수와 짝지어 읽는다. 이 단계에서 모든 템플릿을 암기할 필요는 없다.

**확인 질문:** “실패가 예외로 나오는가 LLMResponse.error로 나오는가? 병렬 응답의 입력 순서는 유지되는가?”

### 12. Anchor 문구를 시각으로 바꾸기 — 가장 중요한 부분

읽기: [_run_anchor_plan_gpt():474](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/segment_planner.py:474) → _build_anchor_plan_messages() → _parse_anchor_plan() → [_resolve_anchors():572](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/segment_planner.py:572) → [utils/word_lookup.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/utils/word_lookup.py).

word_lookup 안에서는 normalize_text() → find_anchor_in_words() → apply_anchors_to_segments() → snap_to_word_boundary() → 실패 보완 함수 순서로 읽는다.

- LLM이 선택한 anchor_text를 STT 원문에 대응시켜 경계 시각으로 만든다.
- 공백·기호 정규화, 유사 문자열 매칭, 검색 범위·점수 기준을 확인한다.
- 반복 발화·앵커 미발견·순서 역전·너무 가까운 경계의 처리 방법을 찾는다.
- _fill_failed_matches()와 _equal_split_fallback()을 읽고 정상 매칭과 대체 경계를 구별한다.
- 서버의 WordSegment가 문장 블록이면 “실제 단어 시작 시각”의 해상도가 로컬과 다를 수 있다.

**확인 질문:** “LLM이 원문에 없는 문구를 반환하면 어디서 실패를 감지하고 어떤 경계로 대체하는가?”

### 13. 제목·구간 요약과 경계 후조정

읽기: [_run_label():622](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/segmentation/segment_planner.py:622) + ANCHOR_LABEL 프롬프트 → _run_refine():723 + ANCHOR_REFINE 프롬프트 → _rebalance_by_duration():837 → _rebalance_try_merge_short():922.

- 처음 정한 경계가 이후 병합·분할로 달라지는 조건을 확인한다.
- 사용자 목표 구간 수는 상한 조정·청크 배분·후조정 제약을 받는다. 요청 숫자와 최종 숫자가 반드시 같지는 않다.
- 계획 파일 상단의 호출 횟수 설명만으로 총 요청 수를 계산하지 않는다. 후조정·전체 LABEL 재호출도 센다.
- 프롬프트가 요구하는 JSON과 파서가 실제 허용하는 응답을 대조한다.

**확인 질문:** “구간 수가 바뀔 때와 경계만 바뀔 때 제목·요약을 다시 만드는 조건이 같은가?”

### 14. 영상 전체 요약과 자막 교정

읽기: [summarizer.py:44](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/llm/summarizer.py:44) → SUMMARY 관련 프롬프트 → [main.py:416](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/main.py:416) 부근의 요약·교정 흐름 → CORRECTION 프롬프트.

- full_text 70,000자 이하: 목차와 전체 텍스트를 전달한다.
- 초과: 구간 제목·요약을 모은 cascade를 전달한다.
- 전체 요약·태그와 구간 제목·요약은 별도 호출이다.
- 300초 이상이면 SRT 교정 요청을 한다. 교정본을 merged.words나 목차 입력으로 다시 넣는지 확인한다.
- 영문 필드가 존재하는 것과 실제 생성 코드를 갖는 것은 별개다.

**확인 질문:** “긴 영상 전체 요약에 원문 전체가 들어가는가? 교정 SRT는 원래 SRT를 덮어쓰는가?”

### 15. 결과 저장과 완료 판정 — main.py로 돌아오기

읽기: [main.py:461](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/main.py:461) 부근 저장 흐름 → [_plans_to_sections():510](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/main.py:510) → [section_analyzer.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/llm/section_analyzer.py) → [formatter.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/output/formatter.py).

- SegmentPlan → SectionResult → timeline_text/contents_text → 최종 JSON을 필드별로 매핑한다.
- section_analyzer.py는 이 소스에서 SectionResult 변환용 데이터 클래스를 제공한다. 이름만 보고 별도 LLM 분석 단계라고 해석하지 않는다.
- JSON·원본 SRT·영문 SRT의 파일명과 utf-8-sig 인코딩, last_result.json 저장 조건을 본다.
- PipelineResult.is_ok는 error 유무만 검사한다. 구간별 오류·빈 요약·저장 예외가 최상위 error에 반영되는지 직접 확인한다.
- main.py에서 일부 영문 필드와 full_text_correction을 빈 문자열로 넣는 부분을 구분한다. 파일이 생성돼도 내용이 비어 있을 수 있다.

**확인 질문:** “프로세스 종료 코드 0은 자막·요약·교정·디스크 저장까지 모두 성공했다는 뜻인가?” 호출 경로를 근거로 답한다.

### 16. 웹 화면에서 실행되는 과정

읽기: [server-run.bat](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/server-run.bat) 또는 server-run.sh → [manager.py](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/manager.py) → [app.js](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/app.js) → [index.html](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/index.html) → [style.css](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/water_STT/style.css).

manager.py는 다음 순서로 나눠 본다.

1. /api/run: 업로드 파일 저장, CLI 인자 생성, main.py 프로세스 시작.
2. _popen(), _make_log_reader(): 실행 환경과 로그 수집.
3. /api/run/status, /api/run/cancel: 상태 폴링·중단.
4. /api/result/last, /api/result/latest: 화면 결과 복원 기준.
5. /api/settings, /api/prompts: 설정·프롬프트 파일 저장.
6. /api/stt/start, stop, status, log: 별도 STT 서버 프로세스 관리.

app.js는 fetch('/api/run') 또는 해당 문자열을 검색해 제출→폴링→결과 표시를 먼저 따라간다. 그다음 설정·프롬프트 화면을 읽는다.

**확인 질문:** “실행 버튼이 Python 함수를 직접 호출하는가, 새 프로세스를 만드는가? 화면 완료 판정과 실제 결과 품질 판정은 같은가?”

### 17. Java의 요청 처리와 Python 연결 계약

이하 경로는 Java 프로젝트 루트 기준이다.

읽기: [pom.xml](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/pom.xml)·start.sh → [VideoAnlsMain.java](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/src/daemon/VideoAnlsMain.java) → [LoadProperties.java](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/src/daemon/com/properties/LoadProperties.java)·config/config.example.properties → [AnlsRequestService.java](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/src/daemon/request/service/AnlsRequestService.java) → [AnlsRequestJob.java](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/src/daemon/request/service/AnlsRequestJob.java).

- main에서 요청 처리·결과 저장·프로세스 모니터 스레드를 시작한다.
- Service의 주기 조회·동시 실행 수·긴 과정 처리 정책을 읽고 Job의 실제 작업으로 내려간다.
- generateSummary()에서 실행 문자열, Python 실행 파일 경로, 작업 디렉터리, timeout, 기대 JSON 경로를 찾는다.
- AnlsRequestDao.java → config/mapper/sqlMap-AnlsRequest.xml → AnlsVo.java 순서로 DB 조회·상태 변경을 연결한다.

**반드시 대조할 현재 불일치:**

| 항목 | Java 코드 | 현재 water_STT |
|---|---|---|
| 옵션 | -k, -l, -w, -g, -c, -f, -n, -p, 일부 -a 구성 | build_parser()에 동일 옵션들이 정의돼 있지 않음 |
| 출력 이름 | -n으로 mediaId 전달·mediaId.json 기대 | --output-stem 또는 입력 파일 stem |
| Python 환경 | .venv 경로 사용 | server-run.bat은 venv 경로 사용 |

따라서 Java가 다른 버전의 Python 인터페이스를 대상으로 작성됐을 가능성이 있다. **현 소스가 즉시 통합 실행된다고 판단하지 않는다.** 이는 코드 정적 비교 결과이며 실제 실행 오류를 재현한 것은 아니다.

**확인 질문:** “Java가 만든 실제 명령 한 줄을 현재 build_parser가 받아들일 수 있는가?”

### 18. Java 결과 해석·DB 저장·운영 보조

읽기: [SaveResultService.java](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/src/daemon/result/service/SaveResultService.java) → [SaveResultJob.java](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/src/daemon/result/service/SaveResultJob.java) → result/domain의 CourseDto·VideoDto·VideoTimelineDto 및 관련 Vo → [SaveResultDao.java](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/src/daemon/result/dao/SaveResultDao.java) → [sqlMap-SaveResult.xml](C:/Users/user/Documents/윈도우방울자막/ai-video-subtitle/edo_stt_ai/stt-kwater-video-analysis-java(파이썬실행인터페이스)/stt-kwater-video-analysis-master/config/mapper/sqlMap-SaveResult.xml).

- run()에서 파일 읽기·JSON 파싱·성공/실패/재분석 분기를 먼저 읽는다.
- saveCourseInfo(), saveVideoInfo()에서 Python JSON 필드가 DB 어디에 들어가는지 표로 만든다.
- 이후 savePreview(), saveTimelineImage()에서 미리보기·타임라인 이미지 생성을 확인한다.
- 삭제 함수는 호출 조건과 대상 경로를 읽어서 정리 시점을 파악한다.
- 요청 상태 상수는 com/util/Code.java, DB 연결은 PrimarySessionFactory.java와 MyBatis-Config.xml로 따라간다.
- 마지막에 monitor/service/ProcessMonitorService.java → DAO·mapper, FileUtil·DateUtil·StringUtil·logger를 필요할 때 읽는다.
- Java의 과정 단위 스케줄링·저장은 기존 외부 연동 구조의 관찰이다. 방울자막의 영상별 요약 단위를 바꾸는 요구사항으로 해석하지 않는다.

**확인 질문:** “Python 결과 파일 존재, JSON 파싱 성공, DB 반영 성공은 각각 어디서 판정하며 실패하면 어느 상태로 돌아가는가?”

## 4. 첫 회독에서 뒤로 미뤄도 되는 파일

- **segmentation/segment_adjuster.py:** 현재 Python 소스 검색에서 다른 파일의 import·호출을 찾지 못했다. 활성 경계 흐름은 SegmentPlanner를 기준으로 읽고 나중에 별도 설계를 비교한다.
- **각 __init__.py, style.css:** 주요 흐름을 파악한 뒤 확인한다.
- **setup.bat/setup.sh, requirements.txt, 설치가이드:** 실행 환경까지 분석할 때 의존성 검사·모델/FFmpeg 준비와 함께 읽는다.
- **Java JsonTest.java와 일반 유틸:** 실제 주 경로의 호출 여부를 먼저 확인한다.
- **ffmpeg/LICENSE:** 외부 도구의 배포·라이선스 확인용이다. 인식 알고리즘 구현 파일은 아니다.

## 5. 정독 중 특히 주의할 해석

1. **주석보다 실제 호출 흐름:** main.py 머리말의 간단한 LLM 호출 설명보다 SegmentPlanner.plan()의 실제 단계가 더 복잡하다.
2. **세 가지 분할 단위:** STT 오디오 청크, LLM 입력 청크, 최종 주제 구간을 구별한다.
3. **프롬프트 목표와 보장 구분:** 요청한 구간 수·정확한 시작점·번역 필드가 코드 차원에서 보장되는지 따로 확인한다.
4. **캐시가 있으면 다른 경로 실행:** 모델 코드를 읽었어도 해당 실행에서 실제 모델이 호출됐다는 뜻은 아니다.
5. **실패 후 계속 진행 가능:** 최상위 완료, 개별 구간 성공, 요약 내용 존재, 파일 저장 성공을 나누어 추적한다.
6. **오류 처리 경로도 코드:** main.py의 ConnectionError 처리에서 settings.vllm_base_url을 참조하지만 Settings는 vllm_server_url을 정의한다. 해당 예외 분기가 실행되면 추가 오류 가능성이 있으므로 분석 항목으로 기록한다. 재현 실행은 하지 않았다.
7. **외부 모델 호출과 로컬 계산 구분:** 임베딩 모델·Whisper 모델·vLLM 서버는 서로 다른 역할·자원·장애 경로를 가진다.

## 6. 정독 완료 기준과 다음 질문

다음 네 결과를 직접 만들 수 있으면 전체 흐름을 상당 부분 이해한 것이다.

- 입력 파일 한 개가 최종 JSON이 될 때까지의 함수 호출 그림.
- AudioChunk → TranscribeResult → MergedResult → SegmentPlan → SectionResult → JSON 필드 대응표.
- local/server/api/cached 네 경로의 차이와 시각 정밀도 표.
- STT·PLAN·LABEL·REFINE·요약·교정·저장별 실패 전달 표.

질문할 때는 “12번 word_lookup의 find_anchor_in_words()에서 ○○ 조건이 왜 필요한지”처럼 **단계 번호 + 파일/함수 + 막힌 조건**을 알려주면 해당 입력 예시를 만들어 함께 추적할 수 있다.

첫 시작은 **01 → 02 → 03 → 04**까지만 진행하는 것을 권한다. 먼저 출력 모양·전체 흐름·설정·공통 타입을 잡은 뒤 05부터 세부 구현을 읽는다.

