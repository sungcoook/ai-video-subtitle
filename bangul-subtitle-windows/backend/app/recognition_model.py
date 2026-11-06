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

의존:
    faster_whisper - WhisperModel (지연 import, 테스트는 설치 없이도 이 모듈을 import 한다)
"""
from functools import cached_property

PROMPT_POLICY = 'text-context-v2'


def text_context_tokens(tokens, timestamp_begin, dropped=frozenset()):
    """timestamp_begin 보다 작은 토큰(텍스트 토큰)만 int 로 남기고, dropped(쉼표 토큰)는 뺀다."""
    return [int(token) for token in tokens if token < timestamp_begin and int(token) not in dropped]


def comma_token_ids(vocab):
    """쉼표가 들어간 토큰 ID. vocab 은 tokenizers 의 get_vocab()(바이트 BPE 문자열 → ID)이며 ASCII ',' 는 그대로 보인다."""
    return frozenset(index for piece, index in vocab.items() if ',' in piece)


def create_whisper_model(path, **kwargs):
    """text-context-v2 정책을 쓰는 WhisperModel 을 만든다. kwargs 는 WhisperModel 생성 인자 그대로다."""
    from faster_whisper import WhisperModel

    class TextContextWhisperModel(WhisperModel):
        @cached_property
        def comma_tokens(self):
            return comma_token_ids(self.hf_tokenizer.get_vocab())

        def prompt_context(self, tokens):
            """체크포인트에 저장할 prompt 에서 timestamp·쉼표 토큰을 뺀다(checkpoints._save_window 가 부름)."""
            # Small·Medium 의 tokenizer.json 에는 <|0.00|> 이 없다. faster-whisper 의 timestamp_begin 과 같은 계산을 쓴다.
            last_special = self.hf_tokenizer.token_to_id('<|notimestamps|>')
            if last_special is None:
                raise ValueError('Whisper timestamp vocabulary is unavailable')
            return text_context_tokens(tokens, last_special + 1, self.comma_tokens)

        def get_prompt(self, tokenizer, previous_tokens, without_timestamps=False,
                       prefix=None, hotwords=None):
            """디코딩 중 창마다 만드는 prompt 에서도 이전 토큰의 timestamp·쉼표를 뺀다."""
            return super().get_prompt(
                tokenizer, text_context_tokens(previous_tokens, tokenizer.timestamp_begin, self.comma_tokens),
                without_timestamps=without_timestamps, prefix=prefix, hotwords=hotwords)

    return TextContextWhisperModel(str(path), **kwargs)
