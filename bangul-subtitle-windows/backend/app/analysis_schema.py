"""Strict, immutable per-video source contracts; no model or queue side effects."""
from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator


def _nonblank(value):
    if not value.strip():
        raise ValueError('value must not be blank')
    return value


Millis = Annotated[int, Field(ge=0)]
Nonempty = Annotated[str, Field(min_length=1), AfterValidator(_nonblank)]
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]
Clock = Annotated[str, Field(pattern=r'^\d{2,}:[0-5]\d:[0-5]\d,\d{3}$')]


class SourceContractError(ValueError):
    """Safe domain message; never expose validation inputs or subtitle text."""

    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.status = code, status


class FrozenContract(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra='forbid',
                              revalidate_instances='always')


class MediaSource(FrozenContract):
    job_id: Nonempty
    filename: Nonempty
    sha256: Digest
    duration_ms: Annotated[int, Field(gt=0)]

    @model_validator(mode='after')
    def basename_only(self):
        if (self.filename in ('.', '..') or any(c in self.filename for c in '/\\\x00')
                or ':' in self.filename):
            raise ValueError('filename must be a media basename')
        return self


class SourceSegment(FrozenContract):
    id: Nonempty
    start_ms: Millis
    end_ms: Millis
    text: str
    source_ids: tuple[Nonempty, ...] | None = None

    @model_validator(mode='after')
    def valid_range(self):
        if self.start_ms >= self.end_ms or '\x00' in self.text:
            raise ValueError('invalid source segment')
        if self.source_ids is not None and len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError('duplicate source IDs')
        return self


class RecognitionCue(FrozenContract):
    sequence: Annotated[int, Field(gt=0)]
    start_ms: Millis
    end_ms: Millis
    text: Nonempty

    @model_validator(mode='after')
    def valid_range(self):
        if self.start_ms >= self.end_ms or '\x00' in self.text:
            raise ValueError('invalid recognition cue')
        return self


class SourceSnapshot(FrozenContract):
    snapshot_schema_version: Literal[1] = 1
    media: MediaSource
    source_revision: Annotated[int, Field(ge=0)]
    source_kind: Literal['stt_initial', 'saved_revision']
    correction_state: Literal['not_saved', 'saved_manual']
    segments: tuple[SourceSegment, ...]
    recognition_original: tuple[RecognitionCue, ...]

    @field_validator('snapshot_schema_version', mode='before')
    @classmethod
    def strict_version(cls, value):
        if type(value) is not int or value != 1:
            raise ValueError('unsupported snapshot version')
        return value

    @model_validator(mode='after')
    def consistent_source(self):
        initial = self.source_revision == 0
        if ((self.source_kind == 'stt_initial') != initial
                or (self.correction_state == 'not_saved') != initial):
            raise ValueError('revision and correction state disagree')
        ids, frontier = set(), 0
        for row in self.segments:
            if (row.id in ids or row.start_ms < frontier
                    or row.end_ms > self.media.duration_ms):
                raise ValueError('invalid source order, coverage or media range')
            ids.add(row.id)
            frontier = row.end_ms
        # Historical recognition cues remain verbatim and in their stored order.
        # They are not the partition used for new chapter ownership.
        for index, cue in enumerate(self.recognition_original, 1):
            if cue.sequence != index or cue.end_ms > self.media.duration_ms:
                raise ValueError('invalid recognition sequence or media range')
        if self.segments and not self.recognition_original:
            raise ValueError('missing immutable recognition original')
        return self


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False)


def source_hash(segments):
    """Version-2 integer-ms hash; does not replace the existing v1 hasher."""
    content = [{'id': s.id, 'start_ms': s.start_ms, 'end_ms': s.end_ms,
                'text': s.text} for s in segments]
    return hashlib.sha256(_json(content).encode('utf-8')).hexdigest()


def snapshot_hash(snapshot):
    snapshot = validate_source(snapshot)
    return hashlib.sha256(_json(snapshot.model_dump(mode='json')).encode('utf-8')).hexdigest()


def _unique_object(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def validate_source(value, *, require_text=False):
    """Validate persisted JSON or a model, without disclosing invalid inputs."""
    try:
        if isinstance(value, SourceSnapshot):
            result = SourceSnapshot.model_validate(value)
        else:
            if isinstance(value, (str, bytes)):
                value = json.loads(value, object_pairs_hook=_unique_object)
            # JSON arrays are accepted for immutable tuples; scalar coercion is not.
            result = SourceSnapshot.model_validate_json(_json(value), strict=True)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise SourceContractError('SNAPSHOT_INVALID', '분석 기준 자막의 구조·시간·버전을 확인할 수 없습니다.') from None
    if require_text and not any(s.text.strip() for s in result.segments):
        raise SourceContractError('NO_TEXT', '분석할 자막 내용이 없습니다.')
    return result


def _milliseconds(value):
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0):
        raise ValueError('invalid seconds')
    return round(value * 1000)


def capture_source(db, job_id, revision=None, source_kind=None):
    """Read one revision within the caller's transaction; never write the DB."""
    if not db.in_transaction:
        raise SourceContractError('READ_TRANSACTION_REQUIRED', '분석 입력을 일관된 저장 시점에서 읽어야 합니다.')
    row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if row is None:
        raise SourceContractError('VIDEO_NOT_FOUND', '영상을 찾을 수 없습니다.', 404)
    job = dict(row)
    revision = job['revision'] if revision is None else revision
    if (type(revision) is not int or revision < 0 or revision > job['revision']
            or job['state'] != 'completed'):
        raise SourceContractError('SOURCE_REVISION_CONFLICT', '완료된 영상의 저장 자막 버전을 확인해주세요.')
    raw = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone()
    if raw is None:
        raise SourceContractError('ORIGINAL_MISSING', '원본 인식 자료가 없어 분석 입력을 복원할 수 없습니다.')
    if revision == 0:
        rows = [dict(r) for r in db.execute(
            'SELECT * FROM segments WHERE job_id=? ORDER BY sequence', (job_id,))]
        text_key = 'original_text'
    else:
        saved = db.execute('SELECT content FROM revisions WHERE job_id=? AND revision=?',
                           (job_id, revision)).fetchone()
        if saved is None:
            raise SourceContractError('SOURCE_REVISION_MISSING', '요청한 저장 자막 버전이 없습니다.')
        try:
            rows = json.loads(saved['content'])
        except (ValueError, TypeError):
            raise SourceContractError('SNAPSHOT_INVALID', '저장 자막 버전을 읽을 수 없습니다.') from None
        text_key = 'saved_text'
    try:
        segments = []
        for item in rows:
            segment = dict(id=item['id'], start_ms=_milliseconds(item['start']),
                           end_ms=_milliseconds(item['end']), text=item[text_key])
            if 'source_ids' in item:
                segment['source_ids'] = item['source_ids']
            segments.append(segment)
        recognition = [dict(sequence=i, start_ms=_milliseconds(s['start']),
                            end_ms=_milliseconds(s['end']), text=s['text'])
                       for i, s in enumerate(json.loads(raw['content']), 1)]
        return validate_source(dict(
            media=dict(job_id=job['id'], filename=job['name'], sha256=job['digest'],
                       duration_ms=_milliseconds(job['duration'])),
            source_revision=revision,
            source_kind=source_kind or ('stt_initial' if revision == 0 else 'saved_revision'),
            correction_state='not_saved' if revision == 0 else 'saved_manual',
            segments=segments, recognition_original=recognition))
    except SourceContractError:
        raise
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise SourceContractError('SNAPSHOT_INVALID', '분석 기준 자막을 안전하게 복원할 수 없습니다.') from None


def _render_scripts(cues):
    from .store import export_text
    rows = [dict(start=c.start_ms / 1000, end=c.end_ms / 1000, saved_text=c.text)
            for c in cues]
    srt = export_text(rows, 'srt').decode('utf-8')
    full = ' '.join(c.text.replace('\r\n', '\n').replace('\r', '\n').replace('\n', ' ')
                    for c in cues)
    return srt, full


def render_original_scripts(snapshot):
    return _render_scripts(validate_source(snapshot).recognition_original)


def render_saved_scripts(snapshot):
    snapshot = validate_source(snapshot)
    if snapshot.correction_state == 'not_saved':
        return '', ''
    return _render_scripts(snapshot.segments)


class ContentsEntry(FrozenContract):
    main_title: Nonempty
    subtitle: Annotated[tuple[Nonempty, ...], Field(min_length=1)]


def clock_ms(value):
    hour, minute, rest = value.split(':')
    second, milli = rest.split(',')
    return ((int(hour) * 60 + int(minute)) * 60 + int(second)) * 1000 + int(milli)


class TimelineEntry(FrozenContract):
    timeline_start: Clock
    timeline_end: Clock
    timeline_title: Nonempty
    timeline_subtitle: Annotated[tuple[Nonempty, ...], Field(min_length=1)]
    # Historical v1/v2 read compatibility only. New v3 projections omit this field.
    timeline_summary: Nonempty | None = None

    @model_validator(mode='after')
    def positive_range(self):
        if clock_ms(self.timeline_start) >= clock_ms(self.timeline_end):
            raise ValueError('invalid timeline range')
        return self


class ChapterVideoEntry(FrozenContract):
    contents_text: Annotated[tuple[ContentsEntry, ...], Field(min_length=1)]
    timeline_text: Annotated[tuple[TimelineEntry, ...], Field(min_length=1)]
    input_key: Nonempty
    input_name: Nonempty
    timestamp_script: Nonempty
    timestamp_script_correction: str
    full_script: Nonempty
    full_script_correction: str

    @model_validator(mode='after')
    def consistent_chapters(self):
        if len(self.contents_text) != len(self.timeline_text):
            raise ValueError('contents and timeline disagree')
        frontier = 0
        for contents, timeline in zip(self.contents_text, self.timeline_text):
            if (contents.main_title != timeline.timeline_title
                    or contents.subtitle != timeline.timeline_subtitle
                    or clock_ms(timeline.timeline_start) < frontier):
                raise ValueError('contents and timeline disagree')
            frontier = clock_ms(timeline.timeline_end)
        if bool(self.timestamp_script_correction) != bool(self.full_script_correction):
            raise ValueError('correction scripts disagree')
        return self


class VideoAnalysisEntry(ChapterVideoEntry):
    tag_text: Annotated[tuple[Nonempty, ...], Field(min_length=1)]
    summary: Nonempty


class ChapterOnlyProjection(FrozenContract):
    schema_version: Literal[4]
    analysis_kind: Literal['chapters_only']
    error_message: Literal['']
    local: Annotated[tuple[ChapterVideoEntry, ...], Field(min_length=1, max_length=1)]


class KM101Result(FrozenContract):
    tag_all_text: Annotated[tuple[Nonempty, ...], Field(min_length=1)]
    summary_all_text: Nonempty
    error_message: Literal['']
    local: Annotated[tuple[VideoAnalysisEntry, ...], Field(min_length=1, max_length=1)]

    @model_validator(mode='after')
    def one_video_result(self):
        if (self.summary_all_text != self.local[0].summary
                or self.tag_all_text != self.local[0].tag_text):
            raise ValueError('top-level fields must refer to the same video')
        return self


def ensure_request_schema(db):
    """Additive schema helper; activation in the runtime belongs to stage S7."""
    db.execute('''CREATE TABLE IF NOT EXISTS analysis_requests (
        id TEXT PRIMARY KEY,
        job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
        source_revision INTEGER NOT NULL CHECK(source_revision>=0),
        source_kind TEXT NOT NULL CHECK(source_kind IN ('stt_initial','saved_revision')),
        parent_request_id TEXT REFERENCES analysis_requests(id) ON DELETE SET NULL,
        input_hash TEXT NOT NULL,
        snapshot_hash TEXT NOT NULL,
        snapshot_schema_version INTEGER NOT NULL CHECK(snapshot_schema_version=1),
        source_snapshot TEXT NOT NULL,
        config_fingerprint TEXT NOT NULL,
        dedupe_key TEXT NOT NULL UNIQUE,
        state TEXT NOT NULL CHECK(state IN ('pending','materialized','cancelled')),
        blocked_reason TEXT,
        created REAL NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS analysis_request_pending ON analysis_requests(state,created)')
