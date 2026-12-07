"""
analysis_schema.py - 목차·요약이 읽는 "고정 입력(snapshot)"과 KM101 투영 형식의 엄격한 계약.

전체 흐름에서의 위치:
  capture_source(db, job_id) 가 DB 의 자막(revision 0 이면 segments, 저장본이면 revisions)과 원본 인식
  결과를 읽어 SourceSnapshot 으로 고정한다. 이 JSON 이 analysis_requests·summary_runs 의 source_snapshot 에
  저장되고, 실행 때 validate_source 로 다시 읽어 snapshot_hash 가 같은지 확인한다.
  KM101 다운로드는 analysis_compat.km101 이 만든 사전을 Km101Projection 으로 검증한 뒤 내보낸다
  (analysis_validation.closed 를 거친다). 화면의 JSON 보기·결과 표·CSV 도 같은 투영에서 나온다.

  고정 입력을 두는 이유: 목차·요약은 수 분이 걸린다. 그사이 사용자가 자막을 저장해도 "어떤 자막으로
  만든 결과인지"가 흔들리지 않도록, 요청 시점의 자막을 통째로 JSON 으로 남기고 그 해시로 대조한다.

해시 세 종류(모두 SHA256 소문자 16진수 64자, 쓰임이 다르다):
  source_hash   - 자막 ID·시각·문구. analysis_requests.input_hash, 결과 input_hash, dedupe_key 재료
  layout_hash   - 자막 ID·시각·빈 줄 여부(문구 제외). "문구만 고친 저장"을 가려내는 신선도 판정용
  snapshot_hash - 고정 입력 전체(영상 정보·자막·원본 인식). 요청·실행·결과·체크포인트가 같은 입력인지 대조

원칙:
  1. 모든 계약은 strict·frozen·extra 금지다. "1" → 1 같은 형 변환, 모르는 필드를 허용하지 않는다.
  2. 시간은 정수 ms. DB 의 초(float)는 _milliseconds 로 반올림한다.
  3. 해시는 canonical_json(키 정렬)으로 만든다. 같은 내용이면 항상 같은 해시가 나온다.
  4. 오류 문구에 검증 입력·자막 본문을 넣지 않는다(SourceContractError 는 화면용 안전 문구만 가진다).
  5. 이 모듈은 DB 를 읽기만 한다(ensure_request_schema 의 테이블 생성만 예외). 모델·큐에 부작용이 없다.
  6. 결과 단위는 영상 한 개다. Km101Projection.local 은 길이 1 로 고정한다(폴더 전체를 합친 결과는 없다).

주요 공개 이름:
  SourceSnapshot(MediaSource·SourceSegment·RecognitionCue) - 고정 입력 계약
  capture_source  - DB → SourceSnapshot (트랜잭션 안에서만)
  validate_source - 저장된 JSON·dict → SourceSnapshot (엄격 검증)
  source_hash / layout_hash / snapshot_hash / layout_matches - 위 해시와 신선도 판정
  unique_object   - 중복 키를 거부하는 json.loads 훅(analysis_model 도 모델 응답에 쓴다)
  render_original_scripts / render_saved_scripts - KM101 대본 4종의 재료
  Km101Projection(ChapterVideoEntry·TimelineEntry·ContentsEntry·QuestionAnswerEntry) - KM101 출력 계약
  ensure_request_schema - analysis_requests 테이블 생성(Analyses.__init__ 이 부른다)

의존:
    pydantic  - 계약 검증
    json_text - canonical_json
    subtitle_exports - export_text (SRT 문자열 만들기, 지연 import: 순환 참조 방지)
  이 파일을 쓰는 모듈: analysis_requests, analysis_service, analysis_status, analysis_compat, analysis_overview,
    analysis_topics, analysis_model(unique_object), summary_service, summary_generation, question_generation,
    workflow_status(layout_matches)
"""
from __future__ import annotations   # 타입 표기를 정의 시점에 평가하지 않고 문자열로 둔다(pydantic 이 필요할 때 해석한다)

# 표준 라이브러리: hashlib(SHA256), json(저장된 JSON 읽기), math(NaN·무한대 확인), typing(필드 제약 표기)
import hashlib
import json
import math
from typing import Annotated, Literal

# pydantic: 데이터 계약(스키마) 검증 라이브러리. 고정 입력과 KM101 출력의 형·범위·필드 사이 규칙을 검사한다.
#   BaseModel(계약 클래스의 부모), ConfigDict(strict·frozen 설정), Field(길이·범위·정규식 제약),
#   AfterValidator·field_validator·model_validator(사용자 정의 검사 훅)
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator, model_validator

from .json_text import canonical_json   # 키 정렬·공백 없는 JSON 문자열(해시가 늘 같게 나오게 한다)


# ---------------------------------------------------------------------------
# 공용 필드 타입
# ---------------------------------------------------------------------------

def _nonblank(value):
    """Nonempty 타입의 뒤 검증기. 공백·줄바꿈만 있는 문자열을 거부하고 값은 다듬지 않고 그대로 돌려준다."""
    if not value.strip():
        raise ValueError('value must not be blank')
    return value


# 아래 네 타입은 계약 클래스의 필드에 붙여 쓰는 제약이다. strict 모드라 str ↔ int 변환은 일어나지 않는다.
#   Millis   - 시각·길이. 음수 금지. 상한은 여기서 두지 않고 SourceSnapshot 이 영상 길이로 막는다.
#   Nonempty - 길이 1 이상이면서 공백만은 아닌 문자열(ID·파일 이름·제목·문항 등).
#   Digest   - 정규식 ^[0-9a-f]{64}$ : 소문자 16진수 정확히 64자. 대문자·접두사("sha256:")는 맞지 않는다.
#   Clock    - 정규식 ^\d{2,}:[0-5]\d:[0-5]\d$ : 시는 2자리 이상(100시간 이상도 허용), 분·초는 00~59.
#              "1:02:03"(시 1자리)·"00:60:00"·"00:00:12.500"(소수)은 맞지 않는다.
Millis = Annotated[int, Field(ge=0)]                                       # 0 이상 정수 ms
Nonempty = Annotated[str, Field(min_length=1), AfterValidator(_nonblank)]  # 공백만 있는 문자열 금지
Digest = Annotated[str, Field(pattern=r'^[0-9a-f]{64}$')]                   # SHA256 소문자 16진수
Clock = Annotated[str, Field(pattern=r'^\d{2,}:[0-5]\d:[0-5]\d$')]  # KM101 시각(초 단위). 예: "01:02:03"


class SourceContractError(ValueError):
    """고정 입력을 만들거나 읽지 못했다는 오류. 화면에 그대로 보여도 되는 문구만 담는다.

    code: 기계용 코드, status: HTTP 상태(기본 409).
    검증 입력이나 자막 본문을 문구에 넣지 않는다.
    이 모듈이 내는 코드:
      SNAPSHOT_INVALID          - 구조·시간·버전이 계약과 다르다(저장본 JSON 을 읽지 못한 경우 포함)
      NO_TEXT                   - 내용 있는 자막이 한 줄도 없다(validate_source require_text=True)
      READ_TRANSACTION_REQUIRED - capture_source 를 트랜잭션 밖에서 불렀다(호출 코드의 실수)
      VIDEO_NOT_FOUND           - jobs 행이 없다(이것만 404)
      SOURCE_REVISION_CONFLICT  - 영상이 completed 가 아니거나 revision 이 범위 밖이다
      ORIGINAL_MISSING          - recognition_originals 행이 없다
      SOURCE_REVISION_MISSING   - revisions 에 그 저장본이 없다
    주의: DomainError 의 하위 클래스가 아니다. API 로 나가는 경로는 Analyses.store_source 처럼 DomainError 로
          바꿔 던지고, 판정 함수(layout_matches)는 잡아서 False 로 돌린다.
    """

    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code, self.status = code, status


class FrozenContract(BaseModel):
    """엄격·불변 계약의 공통 부모. 이 파일의 모든 계약 클래스가 상속한다.

    설정의 뜻:
      strict=True   - 형 변환 금지("1" 은 int 가 아니고, 1 은 str 이 아니다)
      frozen=True   - 만든 뒤 필드를 바꿀 수 없다(검증을 통과한 값이 나중에 달라지지 않는다)
      extra='forbid' - 선언하지 않은 필드가 있으면 실패한다(모델·옛 결과가 끼워 넣은 키를 통과시키지 않는다)
      revalidate_instances='always' - 이미 만든 인스턴스를 다시 넘겨도 검증을 다시 한다
                                      (validate_source 가 SourceSnapshot 을 받아도 규칙을 한 번 더 확인한다)
    주의: strict 라서 JSON 배열을 dict 로 직접 넘기면 tuple 필드에 list 가 맞지 않는다. 그래서 dict 입력은
          JSON 문자열로 바꿔 model_validate_json 으로 검증한다(validate_source, analysis_validation.closed).
    """
    model_config = ConfigDict(strict=True, frozen=True, extra='forbid',
                              revalidate_instances='always')


# ---------------------------------------------------------------------------
# 고정 입력(snapshot)
# ---------------------------------------------------------------------------

class MediaSource(FrozenContract):
    """영상 정보. filename 은 경로가 아닌 파일 이름만 허용한다(경로 조작 방지).

    필드(capture_source 가 jobs 행에서 채운다):
      job_id      - jobs.id. KM101 의 input_key 가 된다
      filename    - jobs.name(확장자 포함). KM101 의 input_name 은 여기서 확장자를 뗀 값이다
      sha256      - jobs.digest(영상 파일 해시)
      duration_ms - jobs.duration(초) × 1000 을 반올림한 값. 0 은 허용하지 않는다
    쓰임: 결과의 media 필드(job_id 제외)와 layout_matches 의 "같은 영상인가" 비교.
    """
    job_id: Nonempty
    filename: Nonempty
    sha256: Digest
    duration_ms: Annotated[int, Field(gt=0)]

    @model_validator(mode='after')
    def basename_only(self):
        """'.'·'..', 경로 구분자(/ \\), NUL, 콜론(드라이브 문자·대체 데이터 스트림)이 든 이름을 거부한다.

        왜: 이 이름이 다운로드 파일 이름과 ZIP 안 경로의 재료가 된다(analysis_exports.safe_stem 이 한 번 더 거른다).
        """
        if (self.filename in ('.', '..') or any(c in self.filename for c in '/\\\x00')
                or ':' in self.filename):
            raise ValueError('filename must be a media basename')
        return self


class SourceSegment(FrozenContract):
    """지금 저장된 자막 한 줄. text 는 빈 문자열일 수 있다(목차·요약은 내용 있는 자막만 소유한다).

    필드:
      id         - 자막 줄 ID. 목차의 owned_segment_ids 가 이 값을 가리킨다
      start_ms / end_ms - 정수 ms. 시작 < 끝(길이 0 인 줄은 거부)
      text       - revision 0 이면 segments.original_text, 저장본이면 그 저장본의 saved_text
      source_ids - 저장본 행에 source_ids 키가 있을 때만 그대로 옮긴다(없으면 None). 중복은 거부한다
    주의: source_ids 는 source_hash·layout_hash 에 들어가지 않고 snapshot_hash 에만 들어간다.
    """
    id: Nonempty
    start_ms: Millis
    end_ms: Millis
    text: str
    source_ids: tuple[Nonempty, ...] | None = None

    @model_validator(mode='after')
    def valid_range(self):
        """시작 < 끝, 문구에 NUL 없음, source_ids 중복 없음을 확인한다. 줄 사이 순서·겹침은 SourceSnapshot 이 본다."""
        if self.start_ms >= self.end_ms or '\x00' in self.text:
            raise ValueError('invalid source segment')
        if self.source_ids is not None and len(set(self.source_ids)) != len(self.source_ids):
            raise ValueError('duplicate source IDs')
        return self


class RecognitionCue(FrozenContract):
    """수정되지 않는 원본 인식 결과 한 줄(recognition_originals). sequence 는 1부터 연속.

    필드: sequence - recognition_originals.content 배열에서의 순번(capture_source 가 1 부터 매긴다)
          start_ms / end_ms - 정수 ms, 시작 < 끝
          text - 인식된 문구. SourceSegment 와 달리 빈 문자열을 허용하지 않는다
    쓰임: KM101 의 timestamp_script(SRT)·full_script(이어 붙인 대본)의 재료(render_original_scripts).
          단어 시각(words)은 여기 담지 않는다. 목차 실행은 그것을 recognition_originals 에서 따로 읽는다.
    """
    sequence: Annotated[int, Field(gt=0)]
    start_ms: Millis
    end_ms: Millis
    text: Nonempty

    @model_validator(mode='after')
    def valid_range(self):
        """시작 < 끝, 문구에 NUL 없음을 확인한다. sequence 연속성과 영상 길이 안인지는 SourceSnapshot 이 본다."""
        if self.start_ms >= self.end_ms or '\x00' in self.text:
            raise ValueError('invalid recognition cue')
        return self


class SourceSnapshot(FrozenContract):
    """영상 하나의 목차·요약 입력 전체. 요청 시점에 고정해 저장하고 실행 때 해시로 변경 여부를 확인한다.

    규칙: revision 0 ⇔ stt_initial ⇔ not_saved, 자막은 ID 중복 없이 시간순(겹침 금지)이고 영상 길이 안,
          자막이 있으면 원본 인식 결과도 있어야 한다.
    필드:
      snapshot_schema_version - 고정 입력 형식 버전. 지금은 1 뿐이다(analysis_requests 의 CHECK 와 같다)
      media                   - 영상 정보(MediaSource)
      source_revision         - 이 입력이 읽은 자막 revision(jobs.revision). 0 = 음성 인식 직후
      source_kind             - 'stt_initial'(revision 0) / 'saved_revision'(사용자가 저장한 revision 1 이상)
      correction_state        - 'not_saved'(revision 0) / 'saved_manual'. KM101 의 *_correction 대본을
                                채울지 정한다(render_saved_scripts)
      segments                - 그 revision 의 자막 줄 전체(빈 줄 포함), 시간순
      recognition_original    - 바뀌지 않는 인식 원본 줄 전체
    저장 위치: analysis_requests.source_snapshot(register_source 가 model_dump_json 으로 쓴다),
               summary_runs.source_snapshot.
    주의: 필드를 더하거나 이름을 바꾸면 이미 저장된 JSON 이 extra·누락으로 SNAPSHOT_INVALID 가 되고
          snapshot_hash 도 달라진다. 형식을 바꿀 때는 버전을 올리는 설계가 먼저다.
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
        """버전은 정확히 int 1 만 받는다. True(bool 은 int 의 하위 타입)나 1.0 을 1 로 보지 않는다.

        mode='before' 라 pydantic 의 형 검사보다 먼저 돈다.
        """
        if type(value) is not int or value != 1:
            raise ValueError('unsupported snapshot version')
        return value

    @model_validator(mode='after')
    def consistent_source(self):
        """필드 사이의 규칙을 확인한다(각 줄 자체의 규칙은 SourceSegment·RecognitionCue 가 이미 봤다)."""
        # 1) revision 0 ⇔ stt_initial ⇔ not_saved. 셋 중 하나라도 어긋나면 손상된 입력이다.
        initial = self.source_revision == 0
        if ((self.source_kind == 'stt_initial') != initial
                or (self.correction_state == 'not_saved') != initial):
            raise ValueError('revision and correction state disagree')
        # 2) 자막 줄: ID 중복 없음, 앞 줄의 끝보다 일찍 시작하지 않음(맞닿는 것은 허용), 영상 길이 안.
        #    frontier 는 지금까지 본 줄의 끝 시각(ms)이다. 줄 사이의 빈 시간은 허용한다.
        ids, frontier = set(), 0
        for row in self.segments:
            if (row.id in ids or row.start_ms < frontier
                    or row.end_ms > self.media.duration_ms):
                raise ValueError('invalid source order, coverage or media range')
            ids.add(row.id)
            frontier = row.end_ms
        # 3) 원본 인식 결과는 저장된 문구·순서 그대로 둔다. 새 목차의 소유 단위로 쓰지 않는다.
        #    그래서 sequence 가 1 부터 연속인지와 영상 길이 안인지만 보고, 줄 사이 겹침은 검사하지 않는다.
        for index, cue in enumerate(self.recognition_original, 1):
            if cue.sequence != index or cue.end_ms > self.media.duration_ms:
                raise ValueError('invalid recognition sequence or media range')
        # 4) 자막은 있는데 원본이 비어 있으면 KM101 의 원본 대본을 만들 수 없다.
        if self.segments and not self.recognition_original:
            raise ValueError('missing immutable recognition original')
        return self


# ---------------------------------------------------------------------------
# 해시·검증·읽기
# ---------------------------------------------------------------------------

def source_hash(segments):
    """자막(ID·정수 ms 시각·문구)만의 SHA256. analysis_requests.input_hash 와 결과 input_hash 로 저장된다.

    입력: segments - SourceSegment 들(SourceSnapshot.segments). 출력: 소문자 16진수 64자.
    쓰임: 요청 중복 방지 키(analysis_requests.register_source 의 dedupe_key), 실패한 부모 실행의 체크포인트를
          이어 써도 되는지(Analyses.recover: input_hash 가 같을 때만), 결과와 입력의 대응 검사(validate_result).
    주의: 문구 한 글자만 달라도 값이 달라진다. 영상 정보·원본 인식·source_ids 는 들어가지 않는다.
    """
    content = [{'id': segment.id, 'start_ms': segment.start_ms, 'end_ms': segment.end_ms,
                'text': segment.text} for segment in segments]
    return hashlib.sha256(canonical_json(content).encode('utf-8')).hexdigest()


def layout_hash(segments):
    """자막 구성(ID·정수 ms 시각·빈 줄 여부)만의 SHA256. 문구만 고친 저장은 이 값을 바꾸지 않는다.

    왜 빈 줄 여부(blank)를 넣는가: 목차는 내용 있는 자막만 소유한다(validate_coverage). 줄을 비우거나 빈 줄에
        글을 넣으면 ID·시각이 같아도 소유 범위가 달라지므로 구성이 바뀐 것으로 본다.
    왜 문구를 빼는가: 문구 수정마다 목차를 다시 만들면 영상 하나에 수 분이 걸린다(ENGINEERING 7.1 수정과 신선도).
        줄 나누기·합치기·시간 수정은 ID 나 시각이 바뀌어 이 값도 바뀐다.
    쓰임: layout_matches 만 부른다(저장하지 않고 그때마다 계산한다).
    """
    content = [{'id': segment.id, 'start_ms': segment.start_ms, 'end_ms': segment.end_ms,
                'blank': not segment.text.strip()} for segment in segments]
    return hashlib.sha256(canonical_json(content).encode('utf-8')).hexdigest()


def layout_matches(db, job_id, revision, snapshot):
    """revision 의 고정 입력(snapshot)으로 만든 목차·요약이 지금 자막에도 맞는가.

    문구만 고친 저장은 맞다(목차 경계는 자막 ID 로 묶여 있다). 영상·줄 ID·시각·빈 줄이 다르면 아니다.
    같은 revision 이면 읽지 않고 참이다. db 는 트랜잭션 안이어야 한다(capture_source).

    호출: analysis_status.current(목차 상태), Summaries.saved_is_current·status(요약 상태),
          workflow_status(처리 현황). 세 곳이 같은 함수를 써서 화면마다 판정이 어긋나지 않는다.
    입력: revision - 결과를 만든 자막 revision(analysis_runs.source_revision 등)
          snapshot - 그때 저장한 고정 입력 JSON 문자열(또는 SourceSnapshot)
    출력: bool. 예외를 내지 않는다(영상이 없거나 입력을 읽지 못하면 False = 갱신 필요).
    주의: 트랜잭션 밖에서 부르면 revision 이 다른 경우 capture_source 가 READ_TRANSACTION_REQUIRED 를 내고,
          그것이 여기서 False 로 바뀐다. 결과가 조용히 '갱신 필요'로 보이므로 호출자는 BEGIN 을 먼저 한다.
    """
    job = db.execute('SELECT revision FROM jobs WHERE id=?', (job_id,)).fetchone()
    if job is None:
        return False
    # 빠른 길: 결과를 만든 뒤 저장이 한 번도 없었다. 고정 입력을 풀어 비교할 필요가 없다.
    if job['revision'] == revision:
        return True
    # 느린 길: 그때의 고정 입력과 지금 저장본을 둘 다 읽어 영상 정보와 구성 해시를 비교한다.
    try:
        frozen, now = validate_source(snapshot), capture_source(db, job_id)
    except SourceContractError:
        return False
    return frozen.media == now.media and layout_hash(frozen.segments) == layout_hash(now.segments)


def snapshot_hash(snapshot):
    """고정 입력 전체(영상 정보·자막·원본 인식)의 SHA256. 요청·실행·결과의 snapshot_hash 다.

    입력: snapshot - JSON 문자열·dict·SourceSnapshot (먼저 validate_source 로 검증한다)
    출력: 소문자 16진수 64자. 검증 실패는 SourceContractError(SNAPSHOT_INVALID).
    쓰임: analysis_requests.snapshot_hash 열, 실행 직전의 손상·변경 확인(Analyses._validated_source),
          목차·요약·문제 체크포인트와 결과가 같은 입력에서 나왔는지 대조.
    주의: model_dump(mode='json') 이라 None 인 source_ids 와 기본값 필드도 해시에 들어간다.
          계약 필드를 바꾸면 같은 자막이라도 값이 달라진다.
    """
    snapshot = validate_source(snapshot)
    return hashlib.sha256(canonical_json(snapshot.model_dump(mode='json')).encode('utf-8')).hexdigest()


def unique_object(items):
    """json.loads 의 object_pairs_hook: 같은 키가 두 번 나오면 거부한다(모델 응답·저장 JSON 공용).

    입력: items - json 이 객체 하나를 읽을 때 넘기는 (키, 값) 쌍 목록. 출력: dict.
    왜: 기본 json.loads 는 중복 키에서 뒤의 값을 조용히 쓴다. 검증한 값과 실제 쓰는 값이 달라지는 것을 막는다.
    호출: validate_source(저장된 고정 입력), analysis_model(llama-server 응답 JSON).
    실패: ValueError('duplicate JSON key') - 호출자가 잡아 자기 오류 코드로 바꾼다.
    """
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError('duplicate JSON key')
        result[key] = value
    return result


def validate_source(value, *, require_text=False):
    """저장된 JSON 문자열·dict·SourceSnapshot 을 엄격히 검증해 SourceSnapshot 으로 돌려준다.

    require_text=True 면 내용 있는 자막이 하나도 없을 때 NO_TEXT.
    형식 실패는 모두 SourceContractError(SNAPSHOT_INVALID)이며 입력 내용을 문구에 드러내지 않는다.

    호출: 이 파일의 해시·렌더 함수, Analyses._validated_source(실행 직전), analysis_compat, analysis_overview,
          analysis_topics.analyze, summary_service 등 고정 입력을 받는 거의 모든 곳.
    입력 종류별 경로:
      SourceSnapshot - 그대로 다시 검증한다(revalidate_instances='always')
      str·bytes      - 중복 키를 거부하며 JSON 으로 읽은 뒤 아래 dict 경로로 간다
      dict           - canonical_json 문자열로 바꿔 model_validate_json(strict) 으로 검증한다
    주의: from None 으로 원인 예외를 끊는다. pydantic 오류 문구에는 입력 값(자막 본문)이 들어가므로
          traceback·로그로 새지 않게 하려는 것이다.
    """
    try:
        if isinstance(value, SourceSnapshot):
            result = SourceSnapshot.model_validate(value)
        else:
            if isinstance(value, (str, bytes)):
                value = json.loads(value, object_pairs_hook=unique_object)
            # JSON 배열은 불변 tuple 로 받되, 스칼라 형 변환은 허용하지 않는다.
            # (strict 에서 파이썬 list 는 tuple 필드에 맞지 않지만, JSON 문자열의 배열은 tuple 로 읽힌다.)
            result = SourceSnapshot.model_validate_json(canonical_json(value), strict=True)
    except (ValueError, TypeError, OverflowError, RecursionError):
        # pydantic.ValidationError 와 json.JSONDecodeError 는 ValueError 의 하위 클래스다.
        # OverflowError·RecursionError 는 비정상적으로 큰 수·깊은 중첩 입력에서 난다.
        raise SourceContractError('SNAPSHOT_INVALID', '분석 기준 자막의 구조·시간·버전을 확인할 수 없습니다.') from None
    # 형식은 맞지만 목차를 만들 글이 없는 경우. 목차 실행·결과 검증 경로가 require_text=True 로 부른다.
    if require_text and not any(segment.text.strip() for segment in result.segments):
        raise SourceContractError('NO_TEXT', '분석할 자막 내용이 없습니다.')
    return result


def _milliseconds(value):
    """DB 의 초(int·float) → 반올림한 정수 ms. bool·음수·NaN·무한대는 거부한다.

    예: 12.3456 → 12346, 0 → 0. 문자열 "12" 는 거부한다(형 변환 없음).
    주의: round 는 파이썬의 은행가 반올림이다(정확히 .5 인 값은 짝수 쪽). 같은 입력이면 항상 같은 값이라
          해시의 결정성에는 영향이 없다. 실패는 ValueError 이고 capture_source 가 SNAPSHOT_INVALID 로 바꾼다.
    """
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0):
        raise ValueError('invalid seconds')
    return round(value * 1000)


def capture_source(db, job_id, revision=None, source_kind=None):
    """영상의 자막 revision 하나를 고정 입력으로 읽는다(쓰기 없음).

    호출: analysis_requests.register_source(Store.complete 의 STT 저장 트랜잭션·사용자 요청·output_stage),
          Analyses.store_source, layout_matches, analysis_compat.saved_km101(수정 대본), summary_service.
    입력: db - 이미 트랜잭션 안인 연결(일관된 저장 시점을 보장하려고 강제한다)
          job_id - jobs.id
          revision - None 이면 지금 revision. 0 이면 segments.original_text, 그 외는 revisions 의 저장본
          source_kind - None 이면 revision 으로 정한다. 앱 코드의 호출은 revision·source_kind 를 넘기지 않는다
    출력: SourceSnapshot. 실패는 SourceContractError(코드별 화면 문구).
    단위: DB 의 start·end·duration 은 초(float)다. 여기서 정수 ms 로 바꾼다(_milliseconds).
    주의: 영상 state 가 'completed' 일 때만 읽는다. 인식 중·실패 영상은 SOURCE_REVISION_CONFLICT 다.
          Store.complete 는 jobs.state 를 completed 로 바꾼 뒤 같은 트랜잭션에서 이 함수를 부른다.
    """
    # 1) 트랜잭션 강제: jobs·segments·revisions·recognition_originals 를 따로 읽으므로, 그 사이에
    #    저장이 끼면 revision 과 자막이 서로 다른 시점의 것이 된다.
    if not db.in_transaction:
        raise SourceContractError('READ_TRANSACTION_REQUIRED', '분석 입력을 일관된 저장 시점에서 읽어야 합니다.')
    # 2) 영상과 revision 범위 확인. type(...) is not int 는 True/False(bool)도 거른다.
    row = db.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
    if row is None:
        raise SourceContractError('VIDEO_NOT_FOUND', '영상을 찾을 수 없습니다.', 404)
    job = dict(row)
    revision = job['revision'] if revision is None else revision
    if (type(revision) is not int or revision < 0 or revision > job['revision']
            or job['state'] != 'completed'):
        raise SourceContractError('SOURCE_REVISION_CONFLICT', '완료된 영상의 저장 자막 버전을 확인해주세요.')
    # 3) 인식 원본(영상마다 한 행, content 는 [{start, end, text, ...}] JSON 배열)
    raw = db.execute('SELECT content FROM recognition_originals WHERE job_id=?', (job_id,)).fetchone()
    if raw is None:
        raise SourceContractError('ORIGINAL_MISSING', '원본 인식 자료가 없어 분석 입력을 복원할 수 없습니다.')
    # 4) 자막 줄: revision 0 은 segments 테이블의 인식 직후 문구(original_text),
    #    1 이상은 revisions.content(JSON 배열)의 저장 문구(saved_text)를 쓴다.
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
    # 5) 초 → 정수 ms 로 바꿔 계약 모양의 dict 를 만들고 validate_source 로 엄격히 검증한다.
    #    행에 키가 없거나(KeyError) 시각이 숫자가 아니면 아래 except 가 SNAPSHOT_INVALID 로 바꾼다.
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
        # validate_source 가 이미 안전한 문구로 바꾼 오류는 그대로 올린다(아래 ValueError 분기에 다시 걸리지 않게).
        raise
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        raise SourceContractError('SNAPSHOT_INVALID', '분석 기준 자막을 안전하게 복원할 수 없습니다.') from None


# ---------------------------------------------------------------------------
# KM101 투영 (format=km101 다운로드)
# ---------------------------------------------------------------------------

def _render_scripts(cues):
    """(SRT 문자열, 줄바꿈을 공백으로 바꿔 이은 전체 대본).

    입력: cues - start_ms·end_ms·text 를 가진 줄들(RecognitionCue 또는 SourceSegment)
    출력: srt  - subtitle_exports.export_text(rows, 'srt') 결과를 UTF-8 로 푼 문자열(ms 정밀도 유지)
          full - 줄 안의 줄바꿈(CRLF·CR·LF)을 공백으로 바꾸고 줄 사이를 공백 하나로 이은 한 문단
    주의: export_text 는 초 단위 행(start·end·saved_text)을 받으므로 ms 를 1000 으로 나눠 넘긴다.
    """
    from .subtitle_exports import export_text
    rows = [dict(start=cue.start_ms / 1000, end=cue.end_ms / 1000, saved_text=cue.text)
            for cue in cues]
    srt = export_text(rows, 'srt').decode('utf-8')
    full = ' '.join(cue.text.replace('\r\n', '\n').replace('\r', '\n').replace('\n', ' ')
                    for cue in cues)
    return srt, full


def render_original_scripts(snapshot):
    """원본 인식 결과의 (SRT, 전체 대본). KM101 timestamp_script·full_script 가 된다.

    호출: analysis_compat.km101. 사용자가 자막을 고쳐도 이 두 값은 바뀌지 않는다(인식 원본은 불변).
    """
    return _render_scripts(validate_source(snapshot).recognition_original)


def render_saved_scripts(snapshot):
    """사용자 저장본의 (SRT, 전체 대본). 저장한 적이 없으면 ('', '') → *_correction 필드가 빈다.

    호출: analysis_compat.km101. saved_km101 은 여기에 "지금 저장본"(capture_source)을 넘긴다. 목차를 만든 뒤
          문구만 고친 저장도 최종 JSON 의 수정 대본에 들어가게 하려는 것이다(ENGINEERING 7.1).
    출력: timestamp_script_correction·full_script_correction 의 값. 둘은 함께 비거나 함께 찬다
          (ChapterVideoEntry.consistent_chapters 가 확인한다).
    """
    snapshot = validate_source(snapshot)
    if snapshot.correction_state == 'not_saved':
        return '', ''
    return _render_scripts(snapshot.segments)


class ContentsEntry(FrozenContract):
    """KM101 목차 항목(contents_text).

    필드: main_title - 목차 제목(같은 순번의 TimelineEntry.timeline_title 과 같아야 한다)
          subtitle   - 소제목 목록. 1개 이상이어야 한다. 목차에 소제목이 없으면 analysis_compat.km101 이
                       제목 하나를 대신 넣는다
    """
    main_title: Nonempty
    subtitle: Annotated[tuple[Nonempty, ...], Field(min_length=1)]


def clock_ms(value):
    """KM101 시각 "HH:MM:SS" → 정수 ms. 예: "00:00:12" → 12000.

    입력은 Clock 정규식을 통과한 문자열이어야 한다(이 함수는 형식을 검사하지 않는다).
    쓰임: TimelineEntry·ChapterVideoEntry 의 시간 순서 검사. 반대 방향 변환은 analysis_compat.km101_clock 이다.
    """
    hour, minute, second = value.split(':')
    return ((int(hour) * 60 + int(minute)) * 60 + int(second)) * 1000


# AIHub 문항의 근거 구간 시각. 정규식 ^\d{2,}:[0-5]\d:[0-5]\d\.\d{3}$ : Clock 뒤에 ".밀리초 3자리"가 붙는다.
# KM101 목차 시각(Clock, 초 단위)과 정밀도가 다르므로 타입을 따로 둔다. "00:01:07"(ms 없음)은 맞지 않는다.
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

    주의: extra 금지라 선언하지 않은 키가 하나라도 있으면 KM101 전체가 OUTPUT_INVALID 로 실패한다.
          question_generation 이 문항에 새 키를 더하면 이 클래스에도 같이 더해야 한다.
          answer 의 번호가 실제로 채워진 보기를 가리키는지, answer_level 이 보기 수와 맞는지는 여기서
          검사하지 않는다(형식과 범위만 본다). 그 검사는 문항을 만드는 쪽의 몫이다.
    """
    # 근거 자막 원문. audio_start_time·audio_end_time 이 그 구간의 시각이다(ms 3자리). 시작 < 끝은 검사하지 않는다.
    question_script: Nonempty
    image_description: str
    audio_start_time: AihubClock
    audio_end_time: AihubClock
    # 문항과 보기. 보기 1·2 는 필수, 3~5 는 없으면 빈 문자열(키는 늘 있어야 한다).
    question: Nonempty
    answer_1: Nonempty
    answer_2: Nonempty
    answer_3: str
    answer_4: str
    answer_5: str
    # 정답 번호(1~5) 배열. 1개 이상이면 되고 상한·중복은 검사하지 않는다.
    answer: Annotated[tuple[Annotated[int, Field(ge=1, le=5)], ...], Field(min_length=1)]
    # AIHub 는 이 값을 불리언이 아닌 문자열로 둔다. strict 라 True/False 를 넘기면 실패한다.
    fib_info: Literal['true', 'false']
    answer_level: Annotated[int, Field(ge=1, le=4)]
    question_level: Literal['상', '중', '하']
    # 방울 추가 필드. 기본값이 있어 검증 도입 전에 저장된 문항(키 없음)도 통과한다.
    verification: Literal['', 'passed', 'review'] = ''
    verification_reasons: tuple[str, ...] = ()


class TimelineEntry(FrozenContract):
    """KM101 시간표 항목(timeline_text). 시작 < 끝. 시각은 reference 처럼 초 단위다.

    question_answer 는 이 목차의 문항(상·중·하 순서)이다. 문제를 만들지 않았거나 낡았으면 빈 목록이다.

    필드:
      timeline_start / timeline_end - "HH:MM:SS". 목차의 start_ms·end_ms 를 초로 반올림한 값(km101_clock)
      timeline_title    - 목차 제목(ContentsEntry.main_title 과 같다)
      timeline_subtitle - 소제목 목록, 1개 이상(ContentsEntry.subtitle 과 같다)
      timeline_summary  - 구간 요약. 빈 문자열을 허용한다
      question_answer   - 문항 목록. 순서는 question_generation 이 정하고 여기서는 검사하지 않는다
    주의: 초로 반올림하므로 반올림한 시작과 끝이 같아지는 아주 짧은 목차(1초 안팎)는 positive_range 에서
          실패하고 KM101 전체가 OUTPUT_INVALID 가 된다.
    """
    timeline_start: Clock
    timeline_end: Clock
    timeline_title: Nonempty
    timeline_subtitle: Annotated[tuple[Nonempty, ...], Field(min_length=1)]
    timeline_summary: str
    question_answer: tuple[QuestionAnswerEntry, ...] = ()

    @model_validator(mode='after')
    def positive_range(self):
        """시작 < 끝(초 단위 비교). 같은 값도 거부한다."""
        if clock_ms(self.timeline_start) >= clock_ms(self.timeline_end):
            raise ValueError('invalid timeline range')
        return self


class ChapterVideoEntry(FrozenContract):
    """KM101 영상 하나(local[0]). 필드와 순서는 reference 요약 결과파일(km101.json)과 같다.

    목차와 시간표가 같은 순서·제목이고 시간이 겹치지 않아야 한다. ko2en 세 필드는 항상 빈 문자열이다
    (영어 번역은 만들지 않는다. 사용자 확정 2026-11-01).

    13개 필드(ENGINEERING 7.1 format=km101):
      contents_text / timeline_text - 목차와 시간표. 같은 목차를 두 모양으로 싣는다. 각각 1개 이상
      input_key   - 영상 ID(jobs.id), input_name - 확장자를 뗀 영상 이름
      tag_text    - 전체 요약의 태그. 현재 요약이 없으면 빈 목록
      timestamp_script / full_script - 인식 원본의 SRT / 이어 붙인 대본(비면 안 된다)
      timestamp_script_correction / full_script_correction - 사용자 저장본의 같은 두 값. 저장한 적이 없으면 ""
      summary     - 전체 요약. 현재 요약이 없으면 ""
      ko2en_*     - 항상 ""(Literal 이라 다른 값이면 실패한다)
    주의: 필드 선언 순서가 곧 출력 JSON 의 키 순서다(model_dump 는 선언 순서를 따른다). 순서를 바꾸면
          reference 결과 파일과 키 순서가 달라진다.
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
        """목차(contents_text)와 시간표(timeline_text)가 같은 목차를 가리키는지, 시간이 겹치지 않는지 확인한다."""
        # 1) 개수가 같아야 한다(zip 은 짧은 쪽에서 멈추므로 먼저 본다).
        if len(self.contents_text) != len(self.timeline_text):
            raise ValueError('contents and timeline disagree')
        # 2) 같은 순번끼리 제목·소제목이 같고, 앞 목차의 끝보다 일찍 시작하지 않는다(초 단위, 맞닿는 것은 허용).
        frontier = 0
        for contents, timeline in zip(self.contents_text, self.timeline_text):
            if (contents.main_title != timeline.timeline_title
                    or contents.subtitle != timeline.timeline_subtitle
                    or clock_ms(timeline.timeline_start) < frontier):
                raise ValueError('contents and timeline disagree')
            frontier = clock_ms(timeline.timeline_end)
        # 3) 수정 대본 두 개는 함께 비거나 함께 차야 한다(render_saved_scripts 가 한 번에 만든다).
        if bool(self.timestamp_script_correction) != bool(self.full_script_correction):
            raise ValueError('correction scripts disagree')
        return self


class Km101Projection(FrozenContract):
    """KM101 투영의 최상위. reference 결과 JSON(tag_all_text·summary_all_text·error_message·local)과 같다.

    필드:
      tag_all_text     - 전체 태그. local[0].tag_text 와 같은 값
      summary_all_text - 전체 요약. local[0].summary 와 같은 값
      error_message    - 항상 ""(실패한 영상은 투영 자체를 만들지 않으므로 오류 문구를 싣는 경우가 없다)
      local            - 영상 목록이지만 길이는 정확히 1 이다. 결과 단위가 영상 한 개이기 때문이다
    만드는 곳: analysis_compat.km101 (closed(Km101Projection, value) 뒤 model_dump(mode='json')).
    쓰는 곳: km101 JSON 다운로드, 화면의 JSON 보기·결과 표, CSV, 단일·일괄 ZIP.
    """
    tag_all_text: tuple[Nonempty, ...]
    summary_all_text: str
    error_message: Literal['']
    local: Annotated[tuple[ChapterVideoEntry, ...], Field(min_length=1, max_length=1)]

    @model_validator(mode='after')
    def whole_fields_match_video(self):
        """최상위의 전체 태그·요약이 local[0] 의 값과 같은지 확인한다(같은 값을 두 곳에 싣는 형식이다)."""
        video = self.local[0]
        if self.tag_all_text != video.tag_text or self.summary_all_text != video.summary:
            raise ValueError('whole-video fields disagree with local[0]')
        return self


# ---------------------------------------------------------------------------
# 목차 요청 테이블
# ---------------------------------------------------------------------------

def ensure_request_schema(db):
    """analysis_requests 테이블(목차 요청 기록)을 없으면 만든다. 추가 전용이라 기존 행은 바뀌지 않는다.

    호출: Analyses.__init__ (analysis_runs 를 만든 직후, 같은 연결에서).
    행 하나의 뜻: "이 영상의 이 자막(고정 입력)으로 이 설정의 목차를 만들어 달라"는 요청 한 번.
    쓰는 곳: analysis_requests.register_source(INSERT), Analyses.request·recover·cancel 과 output_stage(상태 변경).
    """
    # 열의 뜻:
    #   id                      - 요청 ID(uuid4 hex). analysis_runs.request_id 가 가리킨다
    #   job_id                  - 영상. 영상이 지워지면 요청도 지워진다(ON DELETE CASCADE)
    #   source_revision         - 고정 입력이 읽은 자막 revision(0 = 인식 직후)
    #   source_kind             - 'stt_initial' / 'saved_revision' (SourceSnapshot.source_kind 와 같은 값)
    #   parent_request_id       - 이 요청이 잇는 직전 요청. 실패한 부모 실행의 체크포인트를 이어 쓰는 데 쓴다.
    #                             부모가 지워지면 NULL 이 된다(ON DELETE SET NULL)
    #   input_hash              - source_hash(자막 ID·시각·문구)
    #   snapshot_hash           - snapshot_hash(고정 입력 전체)
    #   snapshot_schema_version - 고정 입력 형식 버전. 1 만 허용한다
    #   source_snapshot         - SourceSnapshot JSON 문자열(자막 전체가 들어 있어 행이 크다)
    #   config_fingerprint      - 요청 시점의 analysis_topics.fingerprint(모델·설정 지문)
    #   dedupe_key              - (영상, revision, input_hash, 설정 지문, 부모) 의 SHA256. UNIQUE 라 같은 요청은 한 행뿐
    #   state                   - pending(실행 전) → materialized(analysis_runs 행 생성됨) / cancelled
    #   blocked_reason          - pending 인데 실행하지 못하는 사유(CONFIG_CHANGED·MODEL_MISSING). 없으면 NULL
    #   created                 - 요청 시각(time.time(), 초)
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
    # Analyses.recover 가 "state='pending' 인 요청을 created 순서로" 읽는 질의를 위한 색인.
    db.execute('CREATE INDEX IF NOT EXISTS analysis_request_pending ON analysis_requests(state,created)')
