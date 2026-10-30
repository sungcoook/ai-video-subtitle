"""
recognition_model.py - faster-whisper 모델에 prompt 정책 `text-context-v1` 을 입힌 래퍼를 만든다.

전체 흐름에서의 위치:
  Worker.load_model → create_whisper_model() → checkpoints.transcribe 가 이 모델로 인식한다.
  PROMPT_POLICY 는 체크포인트 identity 에 들어가, 정책이 다른 체크포인트를 조용히 섞어 쓰지 않게 한다.

정책 text-context-v1 (ENGINEERING 5.2, SEGMENTATION_REPAIR_20261026):
  1. 앞 창에서 넘겨받는 prompt 에서 timestamp 토큰(<|0.00|> 이상)만 뺀다.
     앞 구간의 자막 시각 패턴이 다음 창에 학습되듯 번져 자막이 잘게 쪼개지는 것을 줄인다.
  2. 텍스트 문맥·현재 창의 timestamp·언어·beam·VAD 는 그대로 둔다.
  3. 라이브러리 설치 파일은 고치지 않고 하위 클래스로 get_prompt 만 바꾼다.

의존:
    faster_whisper - WhisperModel (지연 import, 테스트는 설치 없이도 이 모듈을 import 한다)
"""

PROMPT_POLICY = 'text-context-v1'


def text_context_tokens(tokens, timestamp_begin):
    """timestamp_begin 보다 작은 토큰(텍스트 토큰)만 int 로 남긴다."""
    return [int(token) for token in tokens if token < timestamp_begin]


def create_whisper_model(path, **kwargs):
    """text-context-v1 정책을 쓰는 WhisperModel 을 만든다. kwargs 는 WhisperModel 생성 인자 그대로다."""
    from faster_whisper import WhisperModel

    class TextContextWhisperModel(WhisperModel):
        def prompt_context(self, tokens):
            """체크포인트에 저장할 prompt 에서 timestamp 토큰을 뺀다(checkpoints._save_window 가 부름)."""
            boundary = self.hf_tokenizer.token_to_id('<|0.00|>')
            if boundary is None:
                raise ValueError('Whisper timestamp vocabulary is unavailable')
            return text_context_tokens(tokens, boundary)

        def get_prompt(self, tokenizer, previous_tokens, without_timestamps=False,
                       prefix=None, hotwords=None):
            """디코딩 중 창마다 만드는 prompt 에서도 이전 토큰의 timestamp 를 뺀다."""
            return super().get_prompt(
                tokenizer, text_context_tokens(previous_tokens, tokenizer.timestamp_begin),
                without_timestamps=without_timestamps, prefix=prefix, hotwords=hotwords)

    return TextContextWhisperModel(str(path), **kwargs)
