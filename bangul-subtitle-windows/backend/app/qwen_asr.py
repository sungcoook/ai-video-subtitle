"""Offline Qwen recognition/alignment and resumable source-audio windows."""
import copy
import math
import os
import uuid
from importlib.metadata import version

from .checkpoints import Checkpoints, digest_file, safe_directory
from .errors import DomainError


def aligned_cues(text, timestamps, offset, duration):
    """Retain the exact ASR text; obtain all bounds from the forced aligner."""
    significant = [(i, ch) for i, ch in enumerate(text) if ch.isalnum() or ch == "'"]
    compact = ''.join(ch for _, ch in significant)
    positions, cursor = [], 0
    for item in timestamps:
        token = ''.join(ch for ch in item['text'] if ch.isalnum() or ch == "'")
        if not token or compact[cursor:cursor + len(token)] != token:
            raise DomainError('Qwen 단어 정렬 결과가 인식 원문과 일치하지 않습니다. 결과를 저장하지 않았습니다.')
        positions.append(cursor)
        cursor += len(token)
    if cursor != len(compact) or not timestamps:
        raise DomainError('Qwen 인식 원문의 단어 시각을 모두 확인할 수 없습니다.')
    words, pending, previous = [], '', 0.0
    for i, item in enumerate(timestamps):
        start, end = float(item['start_time']), float(item['end_time'])
        if (not all(math.isfinite(t) for t in (start, end)) or start < previous - .001
                or start < 0 or end < start or end > duration + .05):
            raise DomainError('Qwen 단어 시각의 순서 또는 음성 범위가 올바르지 않습니다.')
        end = min(end, duration)
        begin = significant[positions[i]][0] if i else 0
        finish = significant[positions[i + 1]][0] if i + 1 < len(positions) else len(text)
        token_text = pending + text[begin:finish]
        previous = end
        if end <= start:
            pending = token_text
            continue
        words.append(dict(start=offset + start, end=offset + end, word=token_text))
        pending = ''
    if pending and words:
        words[-1]['word'] += pending
    if not words:
        raise DomainError('Qwen 단어 정렬 결과에 유효한 발화 길이가 없습니다.')
    cues, group = [], []
    for word in words:
        if group and (word['start'] - group[-1]['end'] > .6
                      or group[-1]['end'] - group[0]['start'] >= 6
                      or len(''.join(w['word'] for w in group)) >= 52
                      or group[-1]['word'].rstrip().endswith(('.', '!', '?', '。', '！', '？'))):
            cues.append(dict(start=group[0]['start'], end=group[-1]['end'],
                             text=''.join(w['word'] for w in group).strip(), words=group))
            group = []
        group.append(word)
    if group:
        cues.append(dict(start=group[0]['start'], end=group[-1]['end'],
                         text=''.join(w['word'] for w in group).strip(), words=group))
    return cues


class QwenASR:
    def __init__(self, path, aligner, threads=None):
        import torch
        from transformers import AutoProcessor, AutoModelForMultimodalLM, AutoModelForTokenClassification
        torch.set_num_threads(max(1, threads or os.cpu_count() or 1))
        # CPU dynamic int8 reduces resident memory while keeping real alignment.
        def load(factory, location):
            model = factory.from_pretrained(str(location), local_files_only=True,
                dtype=torch.float32, attn_implementation='sdpa').eval()
            torch.ao.quantization.quantize_dynamic(model, {torch.nn.Linear}, dtype=torch.qint8, inplace=True)
            return model
        self.processor = AutoProcessor.from_pretrained(str(path), local_files_only=True)
        self.model = load(AutoModelForMultimodalLM, path)
        self.aligner_processor = AutoProcessor.from_pretrained(str(aligner), local_files_only=True)
        self.aligner = load(AutoModelForTokenClassification, aligner)

    def recognize(self, audio, offset, check, phase):
        import torch
        with torch.inference_mode():
            inputs = self.processor.apply_transcription_request(audio=audio, language='Korean').to('cpu', torch.float32)
            generated = self.model.generate(**inputs, max_new_tokens=512, do_sample=False)
            tokens = generated[:, inputs['input_ids'].shape[1]:]
            if tokens.shape[1] >= 512:
                raise DomainError('Qwen 출력 길이 제한에 도달했습니다. 잘린 자막은 저장하지 않았습니다.')
            text = self.processor.decode(tokens, return_format='transcription_only')[0].strip()
            check()
            if not text:
                return []
            phase('alignment')
            inputs, word_lists = self.aligner_processor.prepare_forced_aligner_inputs(
                audio=audio, transcript=text, language='Korean')
            inputs = inputs.to('cpu', torch.float32)
            logits = self.aligner(**inputs).logits
            timestamps = self.aligner_processor.decode_forced_alignment(logits=logits,
                input_ids=inputs['input_ids'], word_lists=word_lists,
                timestamp_token_id=self.aligner.config.timestamp_token_id)[0]
        return aligned_cues(text, timestamps, offset, len(audio) / 16000)


class QwenCheckpoints(Checkpoints):
    def identity(self, job, options):
        result = super().identity(job, options)
        signatures = {}
        for label, folder in (('asr', self.settings.model_path(job['model'])),
                              ('aligner', self.settings.aligner_path())):
            if folder:
                signatures[label] = {p.name: [p.stat().st_size, p.stat().st_mtime_ns]
                    for p in folder.iterdir() if p.suffix in ('.safetensors', '.json', '.jinja')}
        result.update(qwen_files=signatures, transformers=version('transformers'), torch=version('torch'))
        return result

    def prepare(self, model, job, payload):
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import get_speech_timestamps, VadOptions
        folder = safe_directory(self.root, job['id'])
        folder.mkdir(parents=True, exist_ok=True)
        if payload['status'] == 'initialized':
            audio = decode_audio(job['path'], sampling_rate=16000)
            if job['duration']:
                audio = audio[:int(job['duration'] * 16000)]
            windows, active = [], None
            limit = payload['identity']['options']['chunk_seconds'] * 16000
            speech = get_speech_timestamps(audio, VadOptions())
            for span in speech:
                start, end = int(span['start']), int(span['end'])
                if active and end - active['start'] <= limit:
                    active['end'] = end
                    continue
                if active: windows.append(active)
                while end - start > limit:
                    windows.append(dict(start=start, end=start + limit))
                    start += limit
                active = dict(start=start, end=end)
            if active: windows.append(active)
            partial = folder / (uuid.uuid4().hex + '.tmp')
            try:
                with partial.open('xb') as stream:
                    np.save(stream, audio, allow_pickle=False)
                    stream.flush(); os.fsync(stream.fileno())
                partial.replace(folder / 'audio.npy')
            finally:
                partial.unlink(missing_ok=True)
            payload.update(status='prepared', chunks=windows, samples=len(audio),
                           audio_sha256=digest_file(folder / 'audio.npy'))
            self.write(job['id'], payload)
        return np.load(folder / 'audio.npy', mmap_mode='r', allow_pickle=False)

    def transcribe(self, model, job, options, check, phase):
        payload = self.open(job, options, create=True)
        audio = self.prepare(model, job, payload)
        try:
            if any(w['end'] > len(audio) or w['end'] - w['start'] > options['chunk_seconds'] * 16000
                   for w in payload['chunks']):
                raise DomainError('Qwen 체크포인트의 음성 창 범위가 올바르지 않습니다.', 409)
            if payload['cursor'] not in {0, *(w['end'] for w in payload['chunks']), payload['samples']}:
                raise DomainError('Qwen 재개 위치가 확정된 음성 창 경계와 다릅니다.', 409)
            if payload['status'] == 'eof': return copy.deepcopy(payload['raw'])
            raw = copy.deepcopy(payload['raw'])
            for window in payload['chunks']:
                start, end = window['start'], window['end']
                if end <= payload['cursor']: continue
                check()
                phase('transcription')
                items = model.recognize(audio[start:end], start / 16000, check,
                                        lambda name: phase(name))
                raw.extend(items)
                self.validate_raw(raw)
                payload.update(cursor=end, raw=raw, original_boundary=end / 16000)
                self.write(job['id'], payload)
                self.store.update_job(job['id'], processed=end / 16000,
                    progress=min(.99, end / 16000 / job['duration']) if job['duration'] else 0)
                phase('transcription', progress=True)
                check()
            payload.update(status='eof', cursor=len(audio), raw=raw, original_boundary=job['duration'])
            self.write(job['id'], payload)
            check()
            return raw
        finally:
            del audio
