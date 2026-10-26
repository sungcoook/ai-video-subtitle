"""Keep lexical context without teaching the next window a cue timestamp pattern."""

PROMPT_POLICY = 'text-context-v1'


def text_context_tokens(tokens, timestamp_begin):
    return [int(token) for token in tokens if token < timestamp_begin]


def create_whisper_model(path, **kwargs):
    from faster_whisper import WhisperModel

    class TextContextWhisperModel(WhisperModel):
        def prompt_context(self, tokens):
            boundary = self.hf_tokenizer.token_to_id('<|0.00|>')
            if boundary is None:
                raise ValueError('Whisper timestamp vocabulary is unavailable')
            return text_context_tokens(tokens, boundary)

        def get_prompt(self, tokenizer, previous_tokens, without_timestamps=False,
                       prefix=None, hotwords=None):
            return super().get_prompt(
                tokenizer, text_context_tokens(previous_tokens, tokenizer.timestamp_begin),
                without_timestamps=without_timestamps, prefix=prefix, hotwords=hotwords)

    return TextContextWhisperModel(str(path), **kwargs)
