"""
recognition_model.py - faster-whisper 모델에 prompt 정책 `text-context-v2` 를 입힌 래퍼를 만든다.

전체 흐름에서의 위치:
  Worker.load_model → create_whisper_model() → checkpoints.transcribe 가 이 모델로 인식한다.
  PROMPT_POLICY 는 체크포인트 identity 에 들어가, 정책이 다른 체크포인트를 조용히 섞어 쓰지 않게 한다.

정책 text-context-v2 (ENGINEERING 5.2, SEGMENTATION_REPAIR_20261026):
  1. 앞 창에서 넘겨받는 prompt 에서 timestamp 토큰(<|0.00|> 이상)을 뺀다.
     앞 구간의 자막 시각 패턴이 다음 창에 학습되듯 번져 자막이 잘게 쪼개지는 것을 줄인다(v1).
  2. 쉼표가 들어간 토큰(',', ' ,', '),' 등 30개)도 뺀다(v2, 2026-11-02).
     쉼표 많은 앞 문장을 문맥으로 주면 모델이 그 말투를 따라 해 쉼표가 더 늘고, 그 결과가 다시 문맥이 되어
     4시간 영상 후반에 거의 어절마다 쉼표가 붙었다(rs101 재현: 같은 음성에서 100자당 9.35 → 쉼표만 뺀 문맥 0.0).
  3. 나머지 텍스트 문맥(마침표·낱말)·현재 창의 timestamp·언어·beam·VAD 는 그대로 둔다.
  4. 라이브러리 설치 파일은 고치지 않고 하위 클래스로 get_prompt 만 바꾼다.
  5. 정책 이름이 바뀌면 그 전에 멈춘 작업은 이어 하지 않고 처음부터 다시 시작할지 확인을 받는다. 완료된 결과는 바뀌지 않는다.
  6. 장치(GPU·CPU)와 compute_type 은 이 모듈이 정하지 않는다. Worker 가 kwargs 로 넘긴다.

주요 공개 함수:
    create_whisper_model(path, **kwargs) - 정책을 입힌 WhisperModel 인스턴스를 만든다
    text_context_tokens / comma_token_ids - 정책의 순수 함수 부분(faster-whisper 없이 테스트할 수 있다)
    PROMPT_POLICY                         - 체크포인트 identity 에 들어가는 정책 이름

의존:
    faster_whisper - WhisperModel (지연 import, 테스트는 설치 없이도 이 모듈을 import 한다)
  이 파일을 쓰는 모듈: worker(create_whisper_model. load_model 안에서 지연 import 해 _load_on_gpu 에도 넘긴다),
      checkpoints(PROMPT_POLICY 는 identity 안에서 지연 import, 모델의 prompt_context 는 _save_window 가 부름).
      테스트: test_whitebox_core_config(순수 함수·prompt_context), test_readable_cues, test_compute_device·
      test_whitebox_core_worker(create_whisper_model 을 patch).
"""
# cached_property: 처음 읽을 때 한 번 계산해 인스턴스에 저장하는 속성(쉼표 토큰 집합에 쓴다)
from functools import cached_property

# prompt 정책 이름. checkpoints 가 체크포인트 identity 의 prompt_policy 로 저장한다. 정책 내용을 바꾸면 이름도 바꾼다.
PROMPT_POLICY = 'text-context-v2'


def text_context_tokens(tokens, timestamp_begin, dropped=frozenset()):
    """timestamp_begin 보다 작은 토큰(텍스트 토큰)만 int 로 남기고, dropped(쉼표 토큰)는 뺀다.

    입력: tokens - 앞 창까지의 토큰 ID 열, timestamp_begin - 첫 timestamp 토큰(<|0.00|>)의 ID,
          dropped - 뺄 토큰 ID 집합(쉼표 토큰)
    출력: 순서를 지킨 int 목록. JSON 체크포인트에 그대로 저장할 수 있다.
    왜 '작은 것만': Whisper 어휘는 timestamp 토큰이 맨 뒤에 모여 있어 ID 비교 하나로 걸러진다.
    """
    return [int(token) for token in tokens if token < timestamp_begin and int(token) not in dropped]


def comma_token_ids(vocab):
    """쉼표가 들어간 토큰 ID 의 frozenset.

    입력: vocab - tokenizers 의 get_vocab()(바이트 BPE 문자열 → ID). ASCII ',' 는 그대로 보인다.
    예: ',', ' ,', '),' 처럼 조각 문자열에 ',' 가 하나라도 있으면 포함한다.
    """
    return frozenset(index for piece, index in vocab.items() if ',' in piece)


def create_whisper_model(path, **kwargs):
    """text-context-v2 정책을 쓰는 WhisperModel 을 만든다. kwargs 는 WhisperModel 생성 인자 그대로다.

    호출: Worker.load_model·_load_on_gpu (device·compute_type·local_files_only·cpu_threads 를 넘긴다)
    입력: path - 로컬 모델 폴더 경로(str 로 바꿔 넘긴다)
    출력: TextContextWhisperModel 인스턴스. 생성 실패(파일 없음·메모리·GPU 오류)는 예외가 그대로 나간다.
    주의: 클래스를 함수 안에서 만든다. faster_whisper import 를 이 함수가 불릴 때까지 미루기 위해서다.
    """
    from faster_whisper import WhisperModel

    class TextContextWhisperModel(WhisperModel):
        # 어휘 전체를 훑는 계산이라 모델마다 한 번만 한다(cached_property).
        @cached_property
        def comma_tokens(self):
            """이 모델 어휘에서 쉼표가 들어간 토큰 ID 집합(prompt_context·get_prompt 가 뺄 토큰)."""
            return comma_token_ids(self.hf_tokenizer.get_vocab())

        def prompt_context(self, tokens):
            """체크포인트에 저장할 prompt 에서 timestamp·쉼표 토큰을 뺀다(checkpoints._save_window 가 부름).

            왜 따로 있는가: 재개할 때는 저장된 prompt 가 첫 창의 문맥이 된다. 저장본도 같은 정책이어야
                끊김 없이 인식한 결과와 재개한 결과의 문맥이 같다.
            주의: checkpoints 는 hasattr(model, 'prompt_context') 로 확인하고 부른다(이 메서드 이름에 의존).
            """
            # 일부 Whisper tokenizer.json(예전 Small·Medium)에는 <|0.00|> 이 없다. faster-whisper 의 timestamp_begin 과 같은 계산을 쓴다.
            # (<|notimestamps|> 바로 다음 ID 가 첫 timestamp 토큰이다.)
            last_special = self.hf_tokenizer.token_to_id('<|notimestamps|>')
            if last_special is None:
                raise ValueError('Whisper timestamp vocabulary is unavailable')
            return text_context_tokens(tokens, last_special + 1, self.comma_tokens)

        def get_prompt(self, tokenizer, previous_tokens, without_timestamps=False,
                       prefix=None, hotwords=None):
            """디코딩 중 창마다 만드는 prompt 에서도 이전 토큰의 timestamp·쉼표를 뺀다.

            faster-whisper 가 창마다 부르는 WhisperModel.get_prompt 를 덮어쓴다. previous_tokens 만 걸러
            부모 구현에 넘기고 나머지 인자는 그대로 전한다.
            """
            return super().get_prompt(
                tokenizer, text_context_tokens(previous_tokens, tokenizer.timestamp_begin, self.comma_tokens),
                without_timestamps=without_timestamps, prefix=prefix, hotwords=hotwords)

    return TextContextWhisperModel(str(path), **kwargs)
