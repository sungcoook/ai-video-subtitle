"""
analysis_schema.py - 목차·요약이 읽는 "고정 입력(snapshot)"과 KM101 투영 형식의 엄격한 계약.

전체 흐름에서의 위치:
  capture_source(db, job_id) 가 DB 의 자막(revision 0 이면 segments, 저장본이면 revisions)과 원본 인식
  결과를 읽어 SourceSnapshot 으로 고정한다. 이 JSON 이 analysis_requests·summary_runs 의 source_snapshot 에
  저장되고, 실행 때 validate_source 로 다시 읽어 snapshot_hash 가 같은지 확인한다.
  KM101 다운로드(analysis_compat.saved_km101)는 Km101Projection 으로 형식을 검증한다.

원칙:
  1. 모든 계약은 strict·frozen·extra 금지다. "1" → 1 같은 형 변환, 모르는 필드를 허용하지 않는다.
  2. 시간은 정수 ms. DB 의 초(float)는 _milliseconds 로 반올림한다.
  3. 해시는 canonical_json(키 정렬)으로 만든다. 같은 내용이면 항상 같은 해시가 나온다.
  4. 오류 문구에 검증 입력·자막 본문을 넣지 않는다(SourceContractError 는 화면용 안전 문구만 가진다).
  5. 이 모듈은 DB 를 읽기만 한다. 모델·큐에 부작용이 없다.

의존:
    pydantic  - 계약 검증
    json_text - canonical_json
    subtitle_exports - export_text (SRT 문자열 만들기, 지연 import: 순환 참조 방지)
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from .json_text import canonical_json


# ---------------------------------------------------------------------------
# 공용 필드 타입
# ---------------------------------------------------------------------------

def _nonblank(value):
    if not value.strip():
        raise ValueError('value must not be blank')
    return value


Millis = Annotated[int, Field(ge=0)]                                       # 0 이상 정수 ms
Nonempty = Annotated[str, Field(min_length=1), AfterValidator(_nonblank)]  # 공백만 있는 문자열 금지
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]                   # SHA256 소문자 16진수
Clock = Annotated[str, Field(pattern=r'^\d{2,}:[0-5]\d:[0-5]\d$')]  # KM101 시각(초 단위). 예: "01:02:03"


class SourceContractError(ValueError):
    """고정 입력을 만들거나 읽지 못했다는 오류. 화면에 그대로 보여도 되는 문구만 담는다.

    code: 기계용 코드(SNAPSHOT_INVALID, NO_TEXT, VIDEO_NOT_FOUND …), status: HTTP 상태(기본 409).
    검증 입력이나 자막 본문을 문구에 넣지 않는다.
    """

    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.status = code, status


class FrozenContract(BaseModel):
    """엄격·불변 계약의 공통 부모."""
    model_config = ConfigDict(strict=True, frozen=True, extra='forbid',
                              revalidate_instances='always')


# ---------------------------------------------------------------------------
# 고정 입력(snapshot)
# ---------------------------------------------------------------------------

class MediaSource(FrozenContract):
    """영상 정보. filename 은 경로가 아닌 파일 이름만 허용한다(경로 조작 방지)."""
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
    """지금 저장된 자막 한 줄. text 는 빈 문자열일 수 있다(목차·요약은 내용 있는 자막만 소유한다)."""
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
    """수정되지 않는 원본 인식 결과 한 줄(recognition_originals). sequence 는 1부터 연속."""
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
    """영상 하나의 목차·요약 입력 전체. 요청 시점에 고정해 저장하고 실행 때 해시로 변경 여부를 확인한다.

    규칙: revision 0 ⇔ stt_initial ⇔ not_saved, 자막은 ID 중복 없이 시간순(겹침 금지)이고 영상 길이 안,
          자막이 있으면 원본 인식 결과도 있어야 한다.
    """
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
        # 원본 인식 결과는 저장된 문구·순서 그대로 둔다. 새 목차의 소유 단위로 쓰지 않는다.
        for index, cue in enumerate(self.recognition_original, 1):
            if cue.sequence != index or cue.end_ms > self.media.duration_ms:
                raise ValueError('invalid recognition sequence or media range')
        if self.segments and not self.recognition_original:
            raise ValueError('missing immutable recognition original')
        return self


# ---------------------------------------------------------------------------
# 해시·검증·읽기
# ---------------------------------------------------------------------------

def source_hash(segments):
    """자막(ID·정수 ms 시각·문구)만의 SHA256. analysis_requests.input_hash 와 결과 input_hash 로 저장된다."""
    content = [{'id': segment.id, 'start_ms': segment.start_ms, 'end_ms': segment.end_ms,
                'text': segment.text} for segment in segments]
    return hashlib.sha256(canonical_json(content).encode('utf-8')).hexdigest()


def layout_hash(segments):
    """자막 구성(ID·정수 ms 시각·빈 줄 여부)만의 SHA256. 문구만 고친 저장은 이 값을 바꾸지 않는다."""
    content = [{'id': segment.id, 'start_ms': segment.start_ms, 'end_ms': segment.end_ms,
                'blank': not segment.text.strip()} for segment in segments]
    return hashlib.sha256(canonical_json(content).encode('utf-8')).hexdigest()


def layout_matches(db, job_id, revision, snapshot):
    """revision 의 고정 입력(snapshot)으로 만든 목차·요약이 지금 자막에도 맞는가.

    문구만 고친 저장은 맞다(목차 경계는 자막 ID 로 묶여 있다). 영상·줄 ID·시각·빈 줄이 다르면 아니다.
    같은 revision 이면 읽지 않고 참이다. db 는 트랜잭션 안이어야 한다(capture_source).
    """
    job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
    if job is None:
        return False
    if job['revision'] == revision:
        return True
    try:
        frozen, now = validate_source(snapshot), capture_source(db, job_id)
    except SourceContractError:
        return False
    return frozen.media == now.media and layout_hash(frozen.segments) == layout_hash(now.segments)


def snapshot_hash(snapshot):
    """고정 입력 전체(영상 정보·자막·원본 인식)의 SHA256. 요청·실행·결과의 snapshot_hash 다."""
    snapshot = validate_source(snapshot)
    return hashlib.sha256(canonical_json(snapshot.model_dump(mode='json')).encode('utf-8')).hexdigest()


def unique_object(items):
    """json.loads 의 object_pairs_hook: 같은 키가 두 번 나오면 거부한다(모델 응답·저장 JSON 공용)."""
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def validate_source(value, *, require_text=False):
    """저장된 JSON 문자열·dict·SourceSnapshot 을 엄격히 검증해 SourceSnapshot 으로 돌려준다.

    require_text=True 면 내용 있는 자막이 하나도 없을 때 NO_TEXT.
    실패는 모두 SourceContractError(SNAPSHOT_INVALID)이며 입력 내용을 문구에 드러내지 않는다.
    """
    try:
        if isinstance(value, SourceSnapshot):
            result = SourceSnapshot.model_validate(value)
        else:
            if isinstance(value, (str, bytes)):
                value = json.loads(value, object_pairs_hook=unique_object)
            # JSON 배열은 불변 tuple 로 받되, 스칼라 형 변환은 허용하지 않는다.
            result = SourceSnapshot.model_validate_json(canonical_json(value), strict=True)
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise SourceContractError('SNAPSHOT_INVALID', '분석 기준 자막의 구조·시간·버전을 확인할 수 없습니다.') from None
    if require_text and not any(segment.text.strip() for segment in result.segments):
        raise SourceContractError('NO_TEXT', '분석할 자막 내용이 없습니다.')
    return result


def _milliseconds(value):
    """DB 의 초(int·float) → 반올림한 정수 ms. bool·음수·NaN·무한대는 거부한다."""
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0):
        raise ValueError('invalid seconds')
    return round(value * 1000)


def capture_source(db, job_id, revision=None, source_kind=None):
    """영상의 자막 revision 하나를 고정 입력으로 읽는다(쓰기 없음).

    호출: Store.complete(STT 저장 트랜잭션), analysis_service·summary_service·analysis_status 등
    입력: db - 이미 트랜잭션 안인 연결(일관된 저장 시점을 보장하려고 강제한다)
          revision - None 이면 지금 revision. 0 이면 segments.original_text, 그 외는 revisions 의 저장본
    출력: SourceSnapshot. 실패는 SourceContractError(코드별 화면 문구).
    """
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
        rows = [dict(row) for row in db.execute(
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
        recognition = [dict(sequence=sequence, start_ms=_milliseconds(cue['start']),
                            end_ms=_milliseconds(cue['end']), text=cue['text'])
                       for sequence, cue in enumerate(json.loads(raw['content']), 1)]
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


# ---------------------------------------------------------------------------
# KM101 투영 (format=km101 다운로드)
# ---------------------------------------------------------------------------

def _render_scripts(cues):
    """(SRT 문자열, 줄바꿈을 공백으로 바꿔 이은 전체 대본)."""
    from .subtitle_exports import export_text
    rows = [dict(start=cue.start_ms / 1000, end=cue.end_ms / 1000, saved_text=cue.text)
            for cue in cues]
    srt = export_text(rows, 'srt').decode('utf-8')
    full = ' '.join(cue.text.replace('\r\n', '\n').replace('\r', '\n').replace('\n', ' ')
                    for cue in cues)
    return srt, full


def render_original_scripts(snapshot):
    """원본 인식 결과의 (SRT, 전체 대본). KM101 timestamp_script·full_script 가 된다."""
    return _render_scripts(validate_source(snapshot).recognition_original)


def render_saved_scripts(snapshot):
    """사용자 저장본의 (SRT, 전체 대본). 저장한 적이 없으면 ('', '') → *_correction 필드가 빈다."""
    snapshot = validate_source(snapshot)
    if snapshot.correction_state == 'not_saved':
        return '', ''
    return _render_scripts(snapshot.segments)


class ContentsEntry(FrozenContract):
    """KM101 목차 항목(contents_text)."""
    main_title: Nonempty
    subtitle: Annotated[tuple[Nonempty, ...], Field(min_length=1)]


def clock_ms(value):
    """KM101 시각 "HH:MM:SS" → 정수 ms. 예: "00:00:12" → 12000."""
    hour, minute, second = value.split(':')
    return ((int(hour) * 60 + int(minute)) * 60 + int(second)) * 1000


AihubClock = Annotated[str, Field(pattern=r'^\d{2,}:[0-5]\d:[0-5]\d\.\d{3}$')]  # AIHub 시각. 예: "00:01:07.220"


class QuestionAnswerEntry(FrozenContract):
    """목차의 문항 하나. AIHub「영상 교육자료 기반 문제 생성 데이터」 question_answer[] 항목과 필드·순서·값 형식이 같다.

    answer 는 1부터 세는 정답 번호 배열, fib_info 는 '옳지 않은 것 고르기' 여부 문자열("true"/"false"),
    answer_level 은 보기 수에 따른 난이도(2지 = 1 … 5지 = 4), question_level 은 상·중·하다.
    보기는 2~5개이고 없는 보기(answer_3~5)는 AIHub 처럼 빈 문자열이다.
    question_script 는 근거 자막 원문이고 image_description 은 늘 빈 문자열이다(영상 화면은 분석하지 않는다).
    AIHub 에 없는 방울 추가 필드는 맨 뒤에 둔다: verification(내용 검증 상태: 'passed'=통과,
    'review'=확인 필요), verification_reasons(걸린 사유 코드, question_generation.rule_reasons·solve_reason).
    도입(2026-11-16) 전에 만든 문항은 verification 이 빈 값이다. 폐기한 모델 해설(explanation)은
    analysis_compat.km101 이 예전 결과에서 빼고 넘긴다.
    """
    question_script: Nonempty
    image_description: str
    audio_start_time: AihubClock
    audio_end_time: AihubClock
    question: Nonempty
    answer_1: Nonempty
    answer_2: Nonempty
    answer_3: str
    answer_4: str
    answer_5: str
    answer: Annotated[tuple[Annotated[int, Field(ge=1, le=5)], ...], Field(min_length=1)]
    fib_info: Literal['true', 'false']
    answer_level: Annotated[int, Field(ge=1, le=4)]
    question_level: Literal['상', '중', '하']
    verification: Literal['', 'passed', 'review'] = ''
    verification_reasons: tuple[str, ...] = ()


class TimelineEntry(FrozenContract):
    """KM101 시간표 항목(timeline_text). 시작 < 끝. 시각은 reference 처럼 초 단위다.

    question_answer 는 이 목차의 문항(상·중·하 순서)이다. 문제를 만들지 않았거나 낡았으면 빈 목록이다.
    """
    timeline_start: Clock
    timeline_end: Clock
    timeline_title: Nonempty
    timeline_subtitle: Annotated[tuple[Nonempty, ...], Field(min_length=1)]
    timeline_summary: str
    question_answer: tuple[QuestionAnswerEntry, ...] = ()

    @model_validator(mode='after')
    def positive_range(self):
        if clock_ms(self.timeline_start) >= clock_ms(self.timeline_end):
            raise ValueError('invalid timeline range')
        return self


class ChapterVideoEntry(FrozenContract):
    """KM101 영상 하나(local[0]). 필드와 순서는 reference 요약 결과파일(km101.json)과 같다.

    목차와 시간표가 같은 순서·제목이고 시간이 겹치지 않아야 한다. ko2en 세 필드는 항상 빈 문자열이다
    (영어 번역은 만들지 않는다. 사용자 확정 2026-11-01).
    """
    contents_text: Annotated[tuple[ContentsEntry, ...], Field(min_length=1)]
    timeline_text: Annotated[tuple[TimelineEntry, ...], Field(min_length=1)]
    input_key: Nonempty
    input_name: Nonempty
    tag_text: tuple[Nonempty, ...]
    timestamp_script: Nonempty
    timestamp_script_correction: str
    full_script: Nonempty
    full_script_correction: str
    summary: str
    ko2en_timestamp_script: Literal['']
    ko2en_full_script: Literal['']
    ko2en_summary: Literal['']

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


class Km101Projection(FrozenContract):
    """KM101 투영의 최상위. reference 결과 JSON(tag_all_text·summary_all_text·error_message·local)과 같다."""
    tag_all_text: tuple[Nonempty, ...]
    summary_all_text: str
    error_message: Literal['']
    local: Annotated[tuple[ChapterVideoEntry, ...], Field(min_length=1, max_length=1)]

    @model_validator(mode='after')
    def whole_fields_match_video(self):
        video = self.local[0]
        if self.tag_all_text != video.tag_text or self.summary_all_text != video.summary:
            raise ValueError('whole-video fields disagree with local[0]')
        return self


# ---------------------------------------------------------------------------
# 목차 요청 테이블
# ---------------------------------------------------------------------------

def ensure_request_schema(db):
    """analysis_requests 테이블(목차 요청 기록)을 없으면 만든다. 추가 전용이라 기존 행은 바뀌지 않는다."""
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
