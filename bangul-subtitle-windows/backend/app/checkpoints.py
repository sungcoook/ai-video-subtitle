"""Versioned raw recognition snapshots at fully returned decoder windows.

Never use a subtitle's end time as an audio resume cursor. The cursor is a
decoder seek on the persisted VAD-compressed audio; chunks map it to source time.
"""
import copy
import hashlib
import json
import math
import os
import re
import uuid
from importlib.metadata import version
from pathlib import Path

from .errors import DomainError, JobStopped


def checkpoint_manager(store, settings, job):
    if job['model'] == 'qwen3-asr':
        from .qwen_asr import QwenCheckpoints
        return QwenCheckpoints(store, settings)
    return Checkpoints(store, settings)


def packed(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as file:
        while block := file.read(1024 * 1024): digest.update(block)
    return digest.hexdigest()


def safe_directory(root, identifier):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', identifier):
        raise DomainError('작업 파일 식별자가 유효하지 않습니다.', 409)
    folder = root / identifier
    if root.resolve()!=root.absolute() or folder.resolve()!=folder.absolute():
        raise DomainError('작업 폴더의 링크 경로는 사용할 수 없습니다.',409)
    for part in (root, folder):
        if part.is_symlink() or getattr(part, 'is_junction', lambda: False)():
            raise DomainError('작업 폴더의 링크 경로는 사용할 수 없습니다.', 409)
    return folder


class Checkpoints:
    def __init__(self, store, settings):
        self.store, self.settings = store, settings
        self.root = settings.data / 'checkpoints'

    def identity(self, job, options):
        from .file_safety import regular_media_file
        from .recognition_model import PROMPT_POLICY
        from .subtitle_reflow import POLICY
        source = regular_media_file(job['path'])
        if not source.is_file():
            raise DomainError('원본 입력 영상이 없습니다. 체크포인트 재개를 중단했습니다.', 409)
        model = self.settings.model_path(job['model'], job.get('model_repo'))
        files = {}
        if model:
            for name in ('model.bin', 'config.json', 'tokenizer.json', 'vocabulary.json', 'vocabulary.txt'):
                path = model / name
                if path.is_file():
                    stat = path.stat()
                    files[name] = [stat.st_size, stat.st_mtime_ns]
        return dict(job_id=job['id'], batch_id=job['batch_id'], source_sha256=digest_file(source),
                    source_size=source.stat().st_size, source_path=str(source.resolve()),
                    model=job.get('model_repo', job['model']), model_revision=job.get('model_revision'),
                    model_files=files, faster_whisper=version('faster-whisper'),
                    ctranslate2=version('ctranslate2'),
                    options=options, segmentation=[job.get('segmentation_mode'), job['interval_seconds']],
                    prompt_policy=PROMPT_POLICY,segmentation_policy=POLICY)

    def read(self, job_id):
        with self.store.connection() as db:
            row = db.execute('SELECT content,digest FROM inference_checkpoints WHERE job_id=?', (job_id,)).fetchone()
        if not row: return None
        try:
            payload = json.loads(row['content'])
            if hashlib.sha256(row['content'].encode('utf-8')).hexdigest() != row['digest'] or payload['version'] != 1:
                raise ValueError('checksum/version')
            if (payload['status'] not in ('initialized','prepared','eof')
                    or type(payload['cursor']) is not int or payload['cursor']<0
                    or payload['identity']['job_id']!=job_id
                    or not isinstance(payload['raw'],list) or not isinstance(payload['prompt'],list)
                    or any(type(t) is not int for t in payload['prompt'])
                    or not math.isfinite(payload['original_boundary']) or payload['original_boundary']<0):
                raise ValueError('shape')
            end=0
            for chunk in payload['chunks']:
                if type(chunk['start']) is not int or type(chunk['end']) is not int or not end<=chunk['start']<chunk['end']:
                    raise ValueError('chunks')
                end=chunk['end']
            if payload['status']!='initialized' and not 0<=payload['cursor']<=payload['samples']:
                raise ValueError('cursor')
            self.validate_raw(payload['raw'])
            return payload
        except (ValueError, KeyError, TypeError, AttributeError, DomainError):
            raise DomainError('체크포인트가 손상되었습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409) from None

    def write(self, job_id, payload):
        raw = packed(payload)
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            job = db.execute('SELECT state FROM jobs WHERE id=?', (job_id,)).fetchone()
            if not job or job['state'] not in ('processing', 'stop_requested'):
                raise DomainError('현재 작업 상태에서는 체크포인트를 기록할 수 없습니다.', 409)
            db.execute('INSERT INTO inference_checkpoints VALUES (?,?,?) ON CONFLICT(job_id) DO UPDATE SET content=excluded.content,digest=excluded.digest',
                       (job_id, raw, hashlib.sha256(raw.encode('utf-8')).hexdigest()))

    def open(self, job, options, create=False):
        identity = self.identity(job, options)
        payload = self.read(job['id'])
        if payload is None:
            if not create:
                raise DomainError('이어하기 체크포인트가 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409)
            payload = dict(version=1, identity=identity, status='initialized', cursor=0,
                           raw=[], prompt=[], original_boundary=0, chunks=[], audio_sha256=None)
            self.write(job['id'], payload)
        elif payload['identity'] != identity:
            raise DomainError('입력 파일·모델·추론 설정이 체크포인트와 다릅니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409)
        if payload['status'] != 'initialized':
            path = safe_directory(self.root, job['id']) / 'audio.npy'
            if path.is_symlink() or not path.is_file() or digest_file(path) != payload['audio_sha256']:
                raise DomainError('체크포인트 음성 파일이 손상되거나 없습니다. 처음부터 재시작하려면 명시적으로 확인해주세요.', 409)
        return payload

    def prepare(self, model, job, payload):
        import numpy as np
        from faster_whisper.audio import decode_audio
        from faster_whisper.vad import VadOptions, get_speech_timestamps, collect_chunks
        folder = safe_directory(self.root, job['id'])
        folder.mkdir(parents=True, exist_ok=True)
        if payload['status'] == 'initialized':
            audio = decode_audio(job['path'], sampling_rate=16000)
            chunks = [{k:int(v) for k,v in c.items()} for c in get_speech_timestamps(audio, VadOptions())]
            parts, _ = collect_chunks(audio, chunks)
            compressed = np.concatenate(parts)
            partial = folder / (uuid.uuid4().hex + '.tmp')
            try:
                with partial.open('xb') as file:
                    np.save(file, compressed, allow_pickle=False)
                    file.flush(); os.fsync(file.fileno())
                partial.replace(folder / 'audio.npy')
            finally:
                partial.unlink(missing_ok=True)
            payload.update(status='prepared', chunks=chunks, samples=len(compressed),
                           audio_sha256=digest_file(folder / 'audio.npy'))
            self.write(job['id'], payload)
        return np.load(folder / 'audio.npy', mmap_mode='r', allow_pickle=False)

    def cleanup_completed(self, job_id):
        """Only newly owned checkpoint audio, after final SQLite commit."""
        folder=safe_directory(self.root,job_id)
        if not folder.is_dir(): return
        for path in folder.iterdir():
            if path.name!='audio.npy' and not re.fullmatch(r'[a-f0-9]{32}\.tmp',path.name):continue
            if path.is_symlink() or not path.is_file() or path.stat().st_nlink!=1:continue
            path.unlink()
        if not any(folder.iterdir()):folder.rmdir()

    def transcribe(self, model, job, options, check, phase):
        """Returns only completed raw results. check may raise JobStopped."""
        from faster_whisper.vad import SpeechTimestampsMap
        from faster_whisper.transcribe import restore_speech_timestamps
        payload = self.open(job, options, create=True)
        audio = self.prepare(model, job, payload)
        generator = None
        try:
            check()
            phase('transcription')
            cursor = payload['cursor']
            if payload['status'] == 'eof': return copy.deepcopy(payload['raw'])
            if audio.dtype.name != 'float32' or audio.ndim != 1 or cursor < 0 or cursor > len(audio):
                raise DomainError('체크포인트 음성 범위가 유효하지 않습니다.', 409)
            mapping = SpeechTimestampsMap(payload['chunks'], 16000) if payload['chunks'] else None
            raw = copy.deepcopy(payload['raw'])
            prompt = list(payload['prompt'])
            pending, group_seek = [], None
            native_options = {**options, 'vad_filter':False}
            if prompt: native_options['initial_prompt'] = list(prompt)
            if len(audio) > cursor:
                generator, _ = model.transcribe(audio[cursor:], **native_options)
                for segment in generator:
                    # seek is the start of a fully decoded feature window, not
                    # a segment end; a new seek proves the prior group returned.
                    seek = cursor + round(segment.seek * model.feature_extractor.time_per_frame * 16000)
                    if group_seek is not None and seek != group_seek:
                        boundary = seek / 16000
                        if seek <= group_seek or any(s.end + cursor / 16000 > boundary + .001 for s in pending):
                            raise DomainError('안전한 디코딩 창 경계를 확인할 수 없어 재개 위치를 저장하지 않았습니다.', 409)
                        for old in pending:
                            raw.append(self.absolute(old, cursor / 16000, payload['chunks'], restore_speech_timestamps))
                            prompt.extend(old.tokens)
                        if pending and pending[-1].temperature > .5: prompt = []
                        if hasattr(model,'prompt_context'):prompt=model.prompt_context(prompt)
                        # get_prompt uses only the last half-context tokens.
                        prompt = prompt[-(model.max_length // 2 - 1):]
                        payload.update(cursor=seek, raw=raw, prompt=prompt,
                                       original_boundary=mapping.get_original_time(boundary) if mapping else boundary)
                        self.validate_raw(raw)
                        self.write(job['id'], payload)
                        pending = []
                    group_seek = seek
                    check()
                    pending.append(segment)
                    position = segment.end + cursor / 16000
                    source_position = mapping.get_original_time(position, is_end=True) if mapping else position
                    self.store.update_job(job['id'], processed=source_position,
                        progress=min(.99, source_position / job['duration']) if job['duration'] else 0)
                    phase('transcription', progress=True)
            for old in pending:
                raw.append(self.absolute(old, cursor / 16000, payload['chunks'], restore_speech_timestamps))
            self.validate_raw(raw)
            payload.update(status='eof', cursor=len(audio), original_boundary=job['duration'], raw=raw)
            self.write(job['id'], payload)
            check()
            return raw
        finally:
            if generator is not None and hasattr(generator, 'close'): generator.close()
            del audio

    @staticmethod
    def absolute(segment, offset, chunks, restore):
        item = copy.deepcopy(segment)
        item.start += offset; item.end += offset
        if item.words:
            for word in item.words: word.start += offset; word.end += offset
        if chunks: item = next(iter(restore([item], chunks, 16000)))
        raw = dict(start=item.start, end=item.end, text=item.text.strip())
        if item.words: raw['words'] = [dict(start=w.start, end=w.end, word=w.word) for w in item.words]
        return raw

    @staticmethod
    def validate_raw(raw):
        previous = 0
        for item in raw:
            if (not item['text'].strip() or not all(math.isfinite(item[k]) for k in ('start','end'))
                    or item['start'] < previous - .001 or item['end'] <= item['start']):
                raise DomainError('체크포인트 구간의 순서·겹침·내용 검증에 실패했습니다.', 409)
            previous = item['end']
