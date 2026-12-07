"""
api_models.py - HTTP 요청 본문(JSON)의 모양을 정하는 Pydantic 모델 모음.

전체 흐름에서의 위치:
  frontend/*.js 가 보낸 JSON → FastAPI 가 여기 모델로 검사 → upload_routes·video_routes·
  analysis_routes·batch_download_routes 의 라우트 함수가 검사된 값을 받는다.
  모양이 틀리면 FastAPI 가 422 로 거절하므로 라우트 함수까지 오지 않는다.
  여기서는 모양(타입·범위·길이)만 본다. 저장 버전 충돌(409)·상태 검사 같은 내용 검사는 Store·서비스가 한다.

원칙:
  1. 모든 모델은 extra='forbid' 다. 모르는 필드가 오면 조용히 버리지 않고 거절한다.
  2. 숫자 필드는 allow_inf_nan=False, strict=True 로 NaN·무한대·문자열 숫자를 막는다.
  3. 목록 길이·문자열 길이 상한은 비정상적으로 큰 요청을 막는 방어선이다.
     (근거 문서가 따로 없는 상한값이다. 화면은 이 값보다 훨씬 작은 요청만 보낸다.)

주의 (바꾸면 안 되는 것):
  - 클래스에 docstring 을 달지 않는다. Pydantic 은 docstring 을 JSON 스키마의 description 으로
    넣는데, StartBody·SaveBody 스키마는 tests/fixtures/behavior_baseline.json 에 바이트 단위로
    고정되어 있다. 설명은 # 주석으로만 단다.
  - 필드를 더하거나 기본값·상한을 바꾸면 그 스키마도 바뀐다(tests/test_behavior_baseline.py 가 비교한다).
    테스트는 StartBody·SaveBody 를 이 모듈에서 바로 import 한다.

모델과 쓰는 곳:
  upload_routes          StartBody, OutputStageBody, RestartBody, ResetBody
  video_routes           SaveBody, RenderBody, ReflowBody, ClipRetryBody, ReviewBody,
                         DictionaryCandidatesBody, DictionaryRegisterBody
  analysis_routes        OverviewBody
  batch_download_routes  BatchDownloadBody
  Change·SegmentEdit·ChapterEdit·SummaryEdit·ReviewChange·DictionaryPair 는 위 모델 안에 들어가는 부품이다.

단위: 시각(start·end·interval_seconds)은 초(float)다. revision 은 jobs.revision 과 같은 정수다.

의존: pydantic, config.DEFAULT_MODEL
"""
from typing import Literal   # 표준 라이브러리: 정해진 문자열 값만 받는 타입(모델 ID·생성 범위·분할 방식)

# pydantic: 타입 힌트로 요청 JSON 을 검사하는 라이브러리(FastAPI 가 본문 검사에 쓴다).
#   BaseModel(모델 바탕 클래스), ConfigDict(extra='forbid' 등 모델 설정), Field(범위·길이 제한),
#   model_validator(필드 사이의 관계 검사, StartBody 의 subtitles_only·output_stage 맞추기)
from pydantic import BaseModel, ConfigDict, Field, model_validator

# 내부 모듈: 요청에 model 이 없을 때의 기본 음성 인식 모델 ID('turbo')
from .config import DEFAULT_MODEL

# 계획 키(plan_key)·사전 버전은 SHA256 16진 문자열이라 길이가 정확히 64자다.
SHA256_HEX_LENGTH = 64


# ---------------------------------------------------------------------------
# 묶음 시작·재시작·초기화
# ---------------------------------------------------------------------------

# POST /api/batches/{id}/start
#   model: 화면 모델 ID(small·medium·turbo). 기본은 Large(turbo).
#   interval_seconds: '시간 간격'(time) 분할의 간격(초). 1 이상 60 이하의 숫자만 받는다(문자열 "5" 는 422).
#   segmentation_mode: 자막 분할 방식. None 이면 interval_seconds 유무로 time/auto 를 정한다
#     (upload_routes._segmentation_mode).
#   output_stage: 어디까지 만들지(subtitles=자막만, chapters=자막·목차, summary=요약까지, questions=문제까지).
#     화면 슬라이더 값이다.
#     None 이면 옛 화면·호출의 subtitles_only 로 정한다. 둘이 어긋나면 422 다.
class StartBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    model: Literal['small', 'medium', 'turbo'] = DEFAULT_MODEL
    interval_seconds: float | None = Field(default=None, ge=1, le=60, allow_inf_nan=False, strict=True)
    segmentation_mode: Literal['adaptive', 'auto', 'time'] | None = None
    subtitles_only: bool = Field(default=False, strict=True)  # 참이면 자막만 생성하고 목차·요약을 만들지 않는다
    output_stage: Literal['subtitles', 'chapters', 'summary', 'questions'] | None = None

    @model_validator(mode='after')
    def _settle_output_stage(self):
        # 옛 subtitles_only 와 새 output_stage 를 하나로 맞춘다. 라우트는 output_stage 만 읽는다.
        if self.output_stage is None:
            self.output_stage = 'subtitles' if self.subtitles_only else 'summary'
        elif self.subtitles_only and self.output_stage != 'subtitles':
            raise ValueError('subtitles_only 와 output_stage 가 일치하지 않습니다.')
        return self


# POST /api/batches/{id}/output-stage
#   output_stage: 일시중지된 묶음의 새 생성 범위(Store.change_output_stage). 옛 subtitles_only 형식은 받지 않는다.
class OutputStageBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    output_stage: Literal['subtitles', 'chapters', 'summary', 'questions']


# POST /api/batches/{id}/restart, /api/videos/{id}/retry
#   allow_from_beginning: 체크포인트를 쓸 수 없을 때 처음부터 다시 인식해도 된다는 사용자 확인.
class RestartBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    allow_from_beginning: bool = False


# POST /api/batches/{id}/reset
#   plan_key: GET .../reset-plan 이 돌려준 계획 해시. 계획을 본 뒤 상태가 바뀌었으면 거절된다.
#   confirm: 반드시 true. 실수로 보낸 요청을 막는다.
class ResetBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    plan_key: str = Field(min_length=SHA256_HEX_LENGTH, max_length=SHA256_HEX_LENGTH)
    confirm: Literal[True]


# ---------------------------------------------------------------------------
# 자막 저장·미리보기·재구성
# ---------------------------------------------------------------------------

# 자막 한 줄의 텍스트 변경. id 는 segments.id(또는 구조 편집 초안의 id).
class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    text: str = Field(max_length=10000)


# 구조 편집(나누기·합치기·시간 조정) 뒤의 자막 한 줄.
#   start·end: 초 단위. source_ids: 이 줄이 덮는 원래 segments.id 목록.
class SegmentEdit(Change):
    start: float = Field(ge=0, allow_inf_nan=False, strict=True)
    end: float = Field(gt=0, allow_inf_nan=False, strict=True)
    source_ids: list[str] = Field(max_length=100000)


# PUT /api/videos/{id}/subtitles, POST /api/videos/{id}/preview
#   revision: 화면이 불러온 저장 버전. DB 의 jobs.revision 과 다르면 409(다른 화면에서 저장됨).
#   changes: 텍스트만 바꾼 줄. segments: 구조 편집 전체 초안. 둘을 함께 보내면 거절된다(Store.save).
class SaveBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)
    changes: list[Change] = Field(max_length=100000)
    segments: list[SegmentEdit] | None = Field(default=None, min_length=1, max_length=100000)


# PUT /api/videos/{id}/overview 의 목차 한 개. id 는 결과의 chapter-001… 이고 시각·소유 범위는 고칠 수 없다.
class ChapterEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    id: str
    title: str = Field(max_length=80)
    subtitle: list[str] = Field(max_length=20)
    summary: str = Field(max_length=10000)


# PUT /api/videos/{id}/overview 의 전체 요약. tags 는 키워드 목록이다.
class SummaryEdit(BaseModel):
    model_config = ConfigDict(extra='forbid')
    summary: str = Field(max_length=10000)
    tags: list[str] = Field(max_length=30)


# PUT /api/videos/{id}/overview (목차·전체 요약 수동 수정)
#   analysis_run_id: 화면이 불러온 목차 결과의 analysis_id. 지금 결과와 다르면 409(그사이 다시 생성됨).
#   chapters: 결과의 모든 목차를 같은 순서로. summary: 현재 전체 요약이 있을 때만 보낸다.
class OverviewBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    analysis_run_id: str
    chapters: list[ChapterEdit] = Field(min_length=1, max_length=1000)
    summary: SummaryEdit | None = None


# POST /api/videos/{id}/render (자막 입힌 MP4)
class RenderBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)


# POST /api/videos/{id}/reflow (읽기 좋게 다시 나누기 미리보기, 저장하지 않음)
class ReflowBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)
    mode: Literal['auto', 'adaptive'] = 'adaptive'
    segments: list[SegmentEdit] = Field(min_length=1, max_length=100000)


# POST /api/videos/{id}/clip-retry (자막 한 줄 구간만 다시 인식)
class ClipRetryBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0, strict=True)
    segment_id: str = Field(min_length=1, max_length=128)


# ---------------------------------------------------------------------------
# 한국어 검토·용어 사전
# ---------------------------------------------------------------------------

# 검토 요청의 자막 한 줄. 일반 저장보다 텍스트 상한이 작다.
class ReviewChange(Change):
    text: str = Field(max_length=1000)


# POST /api/videos/{id}/review (맞춤법·용어 검토, 저장하지 않음). 한 번에 최대 8줄.
class ReviewBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=0)
    segments: list[ReviewChange] = Field(min_length=1, max_length=8)


# 사전 항목 한 쌍: 잘못 인식된 말 → 바른 말.
class DictionaryPair(BaseModel):
    model_config = ConfigDict(extra='forbid')
    incorrect: str = Field(min_length=1, max_length=100)
    correct: str = Field(min_length=1, max_length=100)


# POST /api/videos/{id}/dictionary-candidates
#   revision: 1 이상(사용자가 한 번은 저장해야 원본과 비교할 수정 내역이 생긴다).
#   excluded_pairs: 사용자가 후보에서 뺀 쌍.
class DictionaryCandidatesBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    revision: int = Field(ge=1)
    excluded_pairs: list[DictionaryPair] = Field(default_factory=list, max_length=1000)


# POST /api/videos/{id}/dictionary-register
#   dictionary_version: 후보 응답에 실려 온 사전 버전. 그 사이 사전이 바뀌었으면 거절된다.
class DictionaryRegisterBody(DictionaryCandidatesBody):
    dictionary_version: str = Field(min_length=SHA256_HEX_LENGTH, max_length=SHA256_HEX_LENGTH)
    pairs: list[DictionaryPair] = Field(min_length=1, max_length=50)


# ---------------------------------------------------------------------------
# 일괄 다운로드
# ---------------------------------------------------------------------------

# POST /api/batches/{id}/downloads
#   format·encoding: 자막 형식과 문자 인코딩. 허용값 검사는 BatchDownloads 가 한다.
#   plan_key: GET .../download-plan 이 돌려준 계획 해시(batch_export_plan).
#   allow_partial: 완료되지 않은 영상을 빼고 받는 것에 사용자가 동의했는지.
class BatchDownloadBody(BaseModel):
    model_config = ConfigDict(extra='forbid')
    format: str
    encoding: str = 'utf-8'
    plan_key: str = Field(min_length=SHA256_HEX_LENGTH, max_length=SHA256_HEX_LENGTH)
    allow_partial: bool = False
