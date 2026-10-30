"""
analysis_boundaries.py - Harrier 임베딩으로 목차 경계를 고르는 의미 분할기(전역 최적화).

전체 흐름에서의 위치:
  analysis_topics.analyze → detect_boundaries(source, embedding, check)
    → 이 모듈이 "어느 자막에서 목차가 바뀌는가"만 정한다(제목은 analysis_generation 이 붙인다).
    → 결과 chapters(id·소유 자막 ID·시작/끝 ms)는 analysis_runs.result 에 저장되어
      검토 화면의 인라인 목차·이동 목록·목차 TXT/VTT/JSON 다운로드에 그대로 쓰인다.
  원문 자막의 문구·ID·시각은 절대 바꾸지 않는다. 경계는 항상 "기존 자막 사이"에만 놓인다.

알고리즘 (근거: docs/HARRIER_QWEN35_DESIGN.md "의미 분할 알고리즘과 근거"):
  1. 문맥 단위(context_units): 비어 있지 않은 자막을 순서대로 이어 붙여 약 100자(최대 420자·30초)
     단위로 묶는다. 문장부호에서 끊는 것을 선호한다. 분석 전용 묶음이며 자막은 그대로다.
  2. 임베딩: 각 단위와 초반 "명시 목차" 후보 제목(agenda_hints)을 Harrier 로 한 번씩 인코딩하고
     L2 정규화한다. 경계마다 다시 인코딩하지 않으므로 입력 수는 N + 목차 후보 수다.
  3. 경계 특징(boundary_features): 단위 경계 b 마다
     a. 다중 문맥 차이: 2·4·8·16 단위 창의 길이 가중 중심 벡터를 왼쪽/오른쪽에서 만들고
        1 - cos(왼쪽, 오른쪽) 를 창마다 구해 평균한다(semantic[b]). 클수록 주제가 다르다.
     b. robust z: semantic 의 중앙값과 MAD 로 표준화한다. MAD × 1.4826 은 정규분포 자료에서
        표준편차와 같은 값이 되도록 맞추는 상수다(1/Φ⁻¹(3/4) ≈ 1.4826). 이상치에 강하다.
     c. TextTiling 식 depth: 반경 안 왼쪽 최솟값·오른쪽 최솟값보다 얼마나 솟아 있는지의 합.
        이웃 평균 대비 상대 상승(drop), 국소 최댓값 여부도 본다.
     d. 담화 단서(정규식): 큰 전환 표현은 가산, 이어 말하기·질문-답·순번 나열은 감산한다.
     e. 명시 목차 순서 변화: 왼쪽/오른쪽 중심 벡터가 가장 닮은 목차 후보가 뒤 번호로 넘어가면 가산.
     이 점수는 후보를 버리지 않고 4단계의 "경계 보상"으로만 쓴다(정규식이 구간을 결정하지 않는다).
  4. 전역 DP(segment_dp): 보호 구간(목차 소개)을 뺀 모든 단위 경계를 후보로,
       목적함수 = Σ 구간 가중 SSE + 벌점 × (목차 수 - 1) - 보상 배율 × 벌점 × Σ 경계 점수
     를 최소화하는 목차 수 K(1..12)와 경계를 함께 고른다. 구간 SSE 는 prefix 합으로 O(1)에 구한다.
       SSE(구간) = Σw‖x‖² − ‖Σwx‖² / Σw   (가중 평균 주변의 흩어짐)
     벌점 = 2.5 × 전체 분산 × ln(N) / N 은 BIC 와 비슷하게 "목차 하나 늘릴 때 줄어야 할 오차"다.
     최소 600자·30초·1단위를 못 채우는 구간은 비용 ∞ 로 막는다. 짧은 입력은 한 목차를 허용한다.
  5. 국소 보정: analysis_refinement.refine_boundaries 가 각 경계 ±30초 안의 자막 시작점으로 옮긴다.
  6. 고정 ID(chapter-001…)와 소유 자막 목록을 만들고 validate_coverage 로 누락·중복·역순을 거부한다.

  계산량은 대략 O(N²D + K·N²), 최대 1,500 단위(비용 표 약 18MB float64). 한도를 넘으면 실패한다.
  사람 지정 경계 대비 정확도는 아직 측정하지 않았다(설계 문서 "검증·한계").

주의:
  - 테스트(tests/test_analysis_refinement.py)가 이 모듈의 context_units 를 patch 하므로
    detect_boundaries 는 호출 시점에 모듈 이름 context_units 로 찾아야 한다.
  - 아래 경험적 가중치·임계값은 바꾸면 기존 결과의 경계가 달라진다. 설정(BoundarySettings)에 있는 값은
    boundary_fingerprint 에 들어가 이전 체크포인트와 섞이지 않지만, 모듈 상수는 지문에 들어가지 않는다.

의존:
    numpy               - 벡터 연산
    analysis_validation - fail(코드가 붙은 DomainError), validate_coverage(소유권 검사)
    analysis_refinement - refine_boundaries (지연 import: 순환 참조 방지)
"""
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
import re
import statistics

import numpy as np

from .analysis_validation import fail, validate_coverage


# ---------------------------------------------------------------------------
# 담화 단서 정규식 (문맥 단위의 첫머리/끝을 본다)
# ---------------------------------------------------------------------------

# 순번 표현. 예: "제 2 장", "두 번째", "3. ", "1) ", "2번"
ORDINAL = re.compile(r"^(?:제\s*\d+\s*[장절부]|[첫두세네다섯여섯일곱여덟아홉열]+\s*번째|\d+\s*[.)번])\s*[,.:：]?\s*")
# 큰 주제 전환. 예: "네, 지금부터는 …", "이제 본격적으로 …", "다음 주제는 …", "마지막으로 …"
MAJOR = re.compile(r"^(?:네[,，]?\s*)?(?:지금부터(?:는)?|이제(?:부터)?\s*(?:다음|본격)|본격적으로|다음\s*(?:주제|장|시간)|마지막으로|끝으로)")
# 활동 전환. 예: "퀴즈를 풀어 보겠습니다", "정리해 보겠습니다", "알아보는 시간입니다"
ACTIVITY = re.compile(r"(?:퀴즈|정리|실천|다짐).{0,20}(?:풀어|살펴|알아|해보|하겠)|(?:알아|살펴|이야기).{0,15}(?:시간|하겠습니다)")
# 앞 말을 이어 가는 첫머리. 예: "하지만 …", "예를 들어 …", "이는 …", "네, 맞습니다"
CONTINUATION = re.compile(r"^(?:그러나|하지만|따라서|그렇기에|이를|이는|이것은|예를\s*들|특히|또한|그리고|그것|이러한|이때|네[,，]?\s*(?:맞습니다|말씀))")
# 약한 전환. 예: "그럼 …", "다음은 …", "먼저 …"
WEAK_TRANSITION = re.compile(r'^(?:그럼|다음은|우선|먼저)')
# 짧은 맞장구. 예: "네, 맞습니다.", "감사합니다"
SHORT_REPLY = re.compile(r'^(?:네[,，]?\s*)?(?:맞습니다|그렇습니다|그러시군요|감사합니다)[.!]?$')
# 설명이 이어질 것을 예고하는 끝맺음. 예: "… 라고 표현을 했는데요."
EXPLANATION_FOLLOWS = re.compile(r'(?:는데요|말하는데요|표현을 했는데요)[.!]?$')
# 문장 끝. 예: "…입니다.", "…일까요?" (닫는 따옴표 허용)
SENTENCE_END = re.compile(r'[.!?。！？][\s"”’]*$')
# 목차 소개 문장. 예: "오늘 강의 목차를 살펴보겠습니다", "목차를 알아보겠습니다"
AGENDA_INTRO = re.compile(r"(?:교육|강의|오늘|학습).{0,15}목차|목차.{0,15}(?:살펴|알아|보겠)")
# 순번 뒤가 목차 제목이 아니라 퀴즈일 때. 예: "1번 질문", "2번 정답", "3번 보기"
AGENDA_NOT_TITLE = re.compile(r"질문|정답|보기")

# ---------------------------------------------------------------------------
# 경험적으로 정한 가중치·한계 (설정으로 노출하지 않은 값)
# 근거: docs/HARRIER_QWEN35_DESIGN.md 에는 "보조 점수"라는 설명만 있고 수치 근거는 없다.
# 경험적으로 정한 값이며, 바꿀 때는 tests/test_analysis_topics.py·test_analysis_refinement.py 로 확인한다.
# ---------------------------------------------------------------------------

UNIT_WEIGHT_MIN_CHARS = 16       # 단위 가중치 sqrt(글자 수)의 하한: 아주 짧은 단위가 0에 가깝지 않게
UNIT_WEIGHT_MAX_CHARS = 200      # 상한: 긴 단위 하나가 중심 벡터를 독차지하지 않게
ROBUST_SCALE_FLOOR = .015        # MAD 가 0에 가까울 때(거의 같은 문장) z 가 폭주하지 않게
MAD_TO_STD = 1.4826              # 정규분포에서 MAD × 1.4826 = 표준편차 (통계 상수)
Z_MIN, Z_MAX = -1.0, 3.0         # robust z 를 자르는 범위
SEMANTIC_Z_WEIGHT = .40          # 점수에서 robust z 의 비중
DEPTH_WEIGHT = .25               # 점수에서 depth/scale 의 비중
DEPTH_CAP = 2.0                  # depth/scale 상한
MAJOR_TRANSITION = 1.0           # "지금부터·마지막으로" 같은 큰 전환의 강도
ACTIVITY_TRANSITION = .45        # "정리해 보겠습니다" 같은 활동 전환의 강도
WEAK_TRANSITION_STRENGTH = .12   # "그럼·먼저" 같은 약한 전환의 강도
CONTINUATION_START = .6          # "하지만·예를 들어"로 시작
QUESTION_ANSWER = .8             # 앞 단위가 질문으로 끝남(큰 전환 .9 미만일 때만)
QUESTION_TRANSITION_LIMIT = .9   # 이보다 강한 전환이면 질문-답 감산을 하지 않는다
SHORT_REPLY_BEFORE = .55         # 앞 단위가 맞장구이거나 매우 짧음
SHORT_REPLY_CHARS = 12           # "매우 짧음"의 기준 글자 수
EXPLANATION_CONTINUES = .6       # 앞 단위가 "…는데요"로 끝남
ENUMERATION = .5                 # 순번 나열은 목차보다 목록일 가능성이 크다
AGENDA_CHANGE_GAIN = 4.0         # 목차 후보 유사도 차이를 0..1 로 키우는 배율
SELECTION_CLOSE_RATIO = .15      # 1등·2등 목적함수 차이가 벌점의 15% 미만이면 "아슬아슬" 표시
AGENDA_SCAN_MIN, AGENDA_SCAN_MAX = 8, 30   # 목차 소개 문장을 찾는 초반 단위 수(전체의 1/4, 8~30)
AGENDA_LOOKAHEAD = 8             # 목차 소개 뒤 순번 항목을 찾는 단위 수
AGENDA_MIN_ITEMS, AGENDA_MAX_ITEMS = 2, 12   # 명시 목차로 인정하는 항목 수
NORM_EPSILON = 1e-12             # 0 나눗셈 방지
VARIANCE_EPSILON = 1e-12         # 이보다 작은 전체 분산은 부동소수 찌꺼기로 보고 0 으로 둔다


# ---------------------------------------------------------------------------
# 설정
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class BoundarySettings:
    """경계 계산 설정. 기본값과 환경변수 표는 docs/HARRIER_QWEN35_DESIGN.md 에 있다.

    환경변수: SUBTITLE_BOUNDARY_<필드 이름 대문자> (예: SUBTITLE_BOUNDARY_MAX_CHAPTERS=8).
    모든 필드는 boundary_fingerprint 로 분석 지문에 들어가므로, 값을 바꾸면 기존 목차는
    "설정이 바뀜(CONFIG_CHANGED)"으로 표시되고 체크포인트를 재사용하지 않는다.
    시간 단위는 ms, 글자 수는 공백 포함 문자 수다.
    """
    # 문맥 단위 만들기
    unit_chars: int = 100              # 목표 글자 수(이상이면 문장 끝에서 끊는다)
    unit_max_chars: int = 420          # 상한 글자 수
    unit_max_ms: int = 30000           # 상한 길이(ms)
    # 다중 문맥 창
    context_units: int = 2             # 예전 단일 창 설정(호환). context_windows 에 합쳐 쓴다
    context_windows: tuple[int, ...] = (2, 4, 8, 16)
    # 국소 peak(depth) 판정
    depth_radius: int = 16
    min_depth: float = .06
    relative_drop: float = .04
    depth_mad_scale: float = .5
    max_similarity: float = .92        # 이보다 닮은 경계는 peak 보상을 주지 않는다
    # 목차 최소 길이·개수
    min_chapter_ms: int = 30000
    min_chapter_units: int = 1
    min_chapter_chars: int = 600
    max_chapters: int = 12
    max_units: int = 1500              # DP 비용 표 크기를 제한하는 단위 수 한도
    single_gap_similarity: float = .55  # 단위가 둘뿐일 때 이보다 덜 닮으면 경계로 본다
    # DP 목적함수
    complexity_scale: float = 2.5
    complexity_penalty: float | None = None   # None 이면 전체 분산으로 자동 계산
    boundary_reward_scale: float = .55
    salience_reward: float = .50
    transition_weight: float = 1.30
    agenda_boundary_weight: float = .45
    continuation_weight: float = 1.0
    agenda_count_weight: float = .22
    agenda_alignment_weight: float = .20
    # 국소 보정(analysis_refinement)
    refine_radius_ms: int = 30000
    refine_max_candidates: int = 8
    refine_context_chars: int = 180
    refine_min_gain: float = .30

    def __post_init__(self):
        """잘못된 환경변수로 이상한 경계가 나오지 않게 범위를 검사한다(위반이면 ValueError)."""
        for key in ('unit_chars', 'unit_max_chars', 'unit_max_ms', 'context_units',
                    'depth_radius', 'min_chapter_units', 'min_chapter_chars',
                    'max_chapters', 'max_units'):
            if type(getattr(self, key)) is not int or getattr(self, key) < 1:
                raise ValueError('invalid boundary setting: ' + key)
        if (self.unit_max_chars < self.unit_chars or type(self.min_chapter_ms) is not int
                or self.min_chapter_ms < 0):
            raise ValueError('invalid boundary limits')
        if (not isinstance(self.context_windows, tuple) or not self.context_windows
                or any(type(value) is not int or value < 1 for value in self.context_windows)):
            raise ValueError('invalid context windows')
        if any(not math.isfinite(getattr(self, key)) or getattr(self, key) < 0 for key in (
                'min_depth', 'relative_drop', 'depth_mad_scale', 'complexity_scale',
                'boundary_reward_scale', 'salience_reward', 'transition_weight', 'agenda_boundary_weight',
                'continuation_weight', 'agenda_count_weight', 'agenda_alignment_weight')):
            raise ValueError('invalid boundary weight')
        if (not math.isfinite(self.max_similarity) or not 0 <= self.max_similarity <= 1
                or not math.isfinite(self.single_gap_similarity)
                or not 0 <= self.single_gap_similarity <= 1):
            raise ValueError('invalid cosine threshold')
        if (self.complexity_penalty is not None
                and (not math.isfinite(self.complexity_penalty) or self.complexity_penalty < 0)):
            raise ValueError('invalid complexity penalty')
        if (type(self.refine_radius_ms) is not int or not 0 <= self.refine_radius_ms <= 120000
                or type(self.refine_max_candidates) is not int or not 2 <= self.refine_max_candidates <= 16
                or type(self.refine_context_chars) is not int or not 32 <= self.refine_context_chars <= 1000
                or not math.isfinite(self.refine_min_gain) or self.refine_min_gain < 0):
            raise ValueError('invalid boundary refinement setting')

    @classmethod
    def from_environment(cls):
        """SUBTITLE_BOUNDARY_* 환경변수로 기본값을 덮어쓴 설정. context_windows 는 쉼표 구분."""
        defaults = asdict(cls())
        values = {}
        for key, default in defaults.items():
            raw = os.getenv('SUBTITLE_BOUNDARY_' + key.upper())
            if raw is None:
                continue
            if key == 'context_windows':
                values[key] = tuple(int(part.strip()) for part in raw.split(',') if part.strip())
            elif key == 'complexity_penalty':
                values[key] = float(raw)
            else:
                values[key] = type(default)(raw)
        return cls(**values)


def boundary_fingerprint(settings):
    """설정 전체의 SHA256. analysis_topics.fingerprint 에 들어가 결과의 "같은 설정인가"를 가른다."""
    return hashlib.sha256(json.dumps(asdict(settings), sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------------------
# 문맥 단위와 명시 목차 후보
# ---------------------------------------------------------------------------

def context_units(rows, settings):
    """인접한 자막을 분석용 문맥 단위로 묶는다. 자막의 문구·ID·시각은 바꾸지 않는다.

    호출: detect_boundaries (테스트가 이 이름을 patch 한다)
    입력: rows - 비어 있지 않은 자막(start_ms·end_ms·text) 튜플, 원래 순서
    출력: [(자막, 자막, …), …] 단위 목록. 모든 자막이 정확히 한 번씩 들어간다.
    규칙: 누적 글자 수가 unit_chars 이상이면서 문장 끝이면 끊는다. 상한(unit_max_chars·unit_max_ms)을
          넘으면 무조건 끊는다. 마지막 자투리가 목표의 절반보다 짧으면 앞 단위에 붙인다.
    """
    units, pending, size = [], [], 0
    for row in rows:
        if not row.text.strip():
            continue
        # 이 자막을 더하면 상한을 넘는다면, 먼저 지금까지를 한 단위로 닫는다.
        if pending and (size + len(row.text) > settings.unit_max_chars
                        or row.end_ms - pending[0].start_ms > settings.unit_max_ms):
            units.append(tuple(pending))
            pending, size = [], 0
        pending.append(row)
        size += len(row.text)
        if size >= settings.unit_chars and (
                SENTENCE_END.search(row.text)
                or size >= settings.unit_max_chars
                or row.end_ms - pending[0].start_ms >= settings.unit_max_ms):
            units.append(tuple(pending))
            pending, size = [], 0
    if pending:
        if units and size < settings.unit_chars // 2:
            units[-1] += tuple(pending)
        else:
            units.append(tuple(pending))
    return units


def _unit_text(unit):
    return ' '.join(row.text.strip() for row in unit if row.text.strip())


def agenda_hints(units, texts):
    """초반에 말로 소개한 번호 목차("오늘 목차는 … 첫 번째 … 두 번째 …")를 약한 사전 정보로 찾는다.

    입력: units·texts - 문맥 단위와 그 문자열(같은 순서)
    출력: (hints, protected)
          hints     - [{'title': 항목 제목, 'unit': 단위 번호}] (2~12개, 없으면 [])
          protected - 목차 소개 구간 안의 단위 경계 번호 집합. 이 경계에서는 목차를 나누지 않는다
                      (소개하는 동안 주제 이름이 연달아 나와 의미 차이가 커 보이기 때문이다).
    """
    limit = min(AGENDA_SCAN_MAX, max(AGENDA_SCAN_MIN, len(units) // 4))
    for intro, text in enumerate(texts[:limit]):
        if not AGENDA_INTRO.search(text):
            continue
        found = []
        for index in range(intro + 1, min(intro + AGENDA_LOOKAHEAD + 1, len(units))):
            match = ORDINAL.match(texts[index])
            if match:
                title = texts[index][match.end():].strip(" ,.:：?!")
                if not title or AGENDA_NOT_TITLE.search(title):
                    break
                found.append({'title': title, 'unit': index})
            elif found:
                break
        if AGENDA_MIN_ITEMS <= len(found) <= AGENDA_MAX_ITEMS:
            return found, set(range(intro + 1, found[-1]['unit'] + 1))
    return [], set()


# ---------------------------------------------------------------------------
# 경계 특징
# ---------------------------------------------------------------------------

def _normalize(vector):
    return vector / max(float(np.linalg.norm(vector)), NORM_EPSILON)


def _neighbours(semantic, boundary, n):
    """경계 boundary 바로 앞·뒤 경계의 semantic 값(양 끝 경계 0·n 은 제외)."""
    values = [semantic[boundary - 1]] if boundary > 1 else []
    if boundary + 1 < n:
        values.append(semantic[boundary + 1])
    return values


def _multiscale_dissimilarity(prefix, n, windows):
    """경계마다 창 크기별 1 - cos(왼쪽 중심, 오른쪽 중심). 행 = 경계 0..n, 열 = 창."""
    per_scale = np.zeros((n + 1, len(windows)), dtype=np.float64)
    for boundary in range(1, n):
        for column, width in enumerate(windows):
            left = _normalize(prefix[boundary] - prefix[max(0, boundary - width)])
            right = _normalize(prefix[min(n, boundary + width)] - prefix[boundary])
            per_scale[boundary, column] = 1.0 - float(np.dot(left, right))
    return per_scale


def _robust_center(interior):
    """(중앙값, 척도). 척도 = MAD × 1.4826 이며 아주 작으면 ROBUST_SCALE_FLOOR 로 올린다."""
    median = float(np.median(interior)) if len(interior) else 0.0
    mad = float(np.median(np.abs(interior - median))) if len(interior) else 0.0
    return median, max(mad * MAD_TO_STD, ROBUST_SCALE_FLOOR)


def _valley_depths(semantic, n, radius):
    """TextTiling 식 depth 와 이웃 대비 상승폭(drop)을 경계 1..n-1 순서로 돌려준다.

    depth = (값 - 반경 안 왼쪽 최솟값)⁺ + (값 - 반경 안 오른쪽 최솟값)⁺
    drop  = 값 - 바로 앞·뒤 경계의 평균 (이웃이 없으면 값 그대로)
    """
    depths, drops = [], []
    for boundary in range(1, n):
        left = semantic[max(1, boundary - radius):boundary]
        right = semantic[boundary + 1:min(n, boundary + radius + 1)]
        depth = max(0.0, semantic[boundary] - min(left)) if len(left) else 0.0
        depth += max(0.0, semantic[boundary] - min(right)) if len(right) else 0.0
        neighbours = _neighbours(semantic, boundary, n)
        drop = semantic[boundary] - statistics.mean(neighbours) if neighbours else semantic[boundary]
        depths.append(float(depth))
        drops.append(float(drop))
    return depths, drops


def _depth_threshold(depths, settings):
    """peak 로 인정할 depth 기준 = max(최소 depth, 중앙값 + 배율 × MAD)."""
    median_depth = float(np.median(depths)) if depths else 0.0
    mad_depth = float(np.median(np.abs(np.asarray(depths) - median_depth))) if depths else 0.0
    return max(settings.min_depth, median_depth + settings.depth_mad_scale * mad_depth)


def _transition_cue(after, reasons):
    """뒤 단위 첫머리의 전환 표현 강도(0, .12, .45, 1.0)."""
    if MAJOR.match(after):
        reasons.append('major_transition')
        return MAJOR_TRANSITION
    if ACTIVITY.search(after):
        reasons.append('activity_transition')
        return ACTIVITY_TRANSITION
    if WEAK_TRANSITION.match(after):
        reasons.append('weak_transition')
        return WEAK_TRANSITION_STRENGTH
    return 0.0


def _continuation_cue(before, after, transition, reasons):
    """경계가 "말이 이어지는 중간"일 가능성(감산할 양). 근거마다 더한다."""
    continuation = 0.0
    if CONTINUATION.match(after):
        continuation += CONTINUATION_START
        reasons.append('discourse_continuation')
    if before.endswith(('?', '까요', '인가요')) and transition < QUESTION_TRANSITION_LIMIT:
        continuation += QUESTION_ANSWER
        reasons.append('question_answer')
    if SHORT_REPLY.match(before) or len(before) < SHORT_REPLY_CHARS:
        continuation += SHORT_REPLY_BEFORE
        reasons.append('short_reply_before')
    if EXPLANATION_FOLLOWS.search(before):
        continuation += EXPLANATION_CONTINUES
        reasons.append('explanation_follows')
    if ORDINAL.match(after):
        continuation += ENUMERATION
        reasons.append('enumeration_not_chapter')
    return continuation


def _agenda_change(prefix, boundary, n, width, hint_vectors, reasons):
    """왼쪽·오른쪽 문맥이 가장 닮은 명시 목차 항목이 뒤 번호로 넘어가면 0..1 강도를 준다."""
    left = _normalize(prefix[boundary] - prefix[max(0, boundary - width)]) @ hint_vectors.T
    right = _normalize(prefix[min(n, boundary + width)] - prefix[boundary]) @ hint_vectors.T
    left_best, right_best = int(np.argmax(left)), int(np.argmax(right))
    if right_best <= left_best:
        return 0.0
    change = float(np.clip(
        ((right[right_best] - right[left_best]) + (left[left_best] - left[right_best]))
        * AGENDA_CHANGE_GAIN, 0.0, 1.0))
    if change:
        reasons.append('ordered_agenda_change')
    return change


def boundary_features(units, texts, vectors, hint_vectors, hints, protected, settings):
    """단위 경계마다 "여기서 주제가 바뀐다"는 근거 점수를 만든다(후보는 버리지 않는다).

    호출: detect_boundaries
    입력: vectors      - (N, D) L2 정규화된 단위 임베딩
          hint_vectors - (H, D) 명시 목차 항목 임베딩, hints - agenda_hints 결과
          protected    - 목차로 나누지 않을 경계 번호 집합
    출력: (features, diagnostics)
          features[0..N] - 경계 0..N 의 {'unit', 'score', 'eligible', …근거}. 0·N 은 양 끝(점수 0).
          diagnostics    - 결과 JSON 의 semantic_boundaries 진단(창별 차이·depth 등)
    점수 = .40·z + .25·min(depth/척도, 2) + 전환 가중·전환 + 목차 가중·목차 변화 - 이어짐 가중·이어짐
           (+ peak 이면 salience_reward, 단위가 둘뿐이면 단일 경계 강도)
    """
    n = len(units)
    # ── 1. 길이 가중 prefix 합: 구간 중심 벡터를 O(1)에 구한다 ──
    lengths = np.asarray([max(1, len(text)) for text in texts], dtype=np.float64)
    weights = np.sqrt(np.clip(lengths, UNIT_WEIGHT_MIN_CHARS, UNIT_WEIGHT_MAX_CHARS))
    prefix = np.vstack([np.zeros(vectors.shape[1]), np.cumsum(vectors * weights[:, None], axis=0)])

    # ── 2. 다중 문맥 차이와 robust 표준화 ──
    windows = sorted(set((*settings.context_windows, settings.context_units)))
    per_scale = _multiscale_dissimilarity(prefix, n, windows)
    semantic = per_scale.mean(axis=1)
    median, scale = _robust_center(semantic[1:n])

    # ── 3. depth·drop 과 peak 기준 ──
    radius = max(settings.depth_radius, max(windows))
    raw_depths, drops = _valley_depths(semantic, n, radius)
    depth_threshold = _depth_threshold(raw_depths, settings)

    # ── 4. 경계별 점수 ──
    features = [{'unit': 0, 'score': 0.0, 'eligible': True}]
    for boundary in range(1, n):
        before, after = texts[boundary - 1], texts[boundary]
        reasons = []
        z = float(np.clip((semantic[boundary] - median) / scale, Z_MIN, Z_MAX))
        depth = raw_depths[boundary - 1]
        drop = drops[boundary - 1]
        similarity = float(1.0 - semantic[boundary])
        local_peak = all(semantic[boundary] >= value for value in _neighbours(semantic, boundary, n))

        transition = _transition_cue(after, reasons)
        continuation = _continuation_cue(before, after, transition, reasons)
        hint_change = 0.0
        if len(hints) >= 2:
            hint_change = _agenda_change(prefix, boundary, n, max(windows), hint_vectors, reasons)

        score = (SEMANTIC_Z_WEIGHT * z + DEPTH_WEIGHT * min(depth / scale, DEPTH_CAP)
                 + settings.transition_weight * transition
                 + settings.agenda_boundary_weight * hint_change
                 - settings.continuation_weight * continuation)
        salient = (local_peak and depth >= depth_threshold
                   and drop >= settings.relative_drop
                   and similarity <= settings.max_similarity)
        if salient:
            score += settings.salience_reward
        single_gap = n == 2 and similarity < settings.single_gap_similarity
        single_gap_strength = 0.0
        if single_gap:
            single_gap_strength = max(0.0, (settings.single_gap_similarity - similarity)
                                      / max(settings.single_gap_similarity, NORM_EPSILON))
        score += single_gap_strength
        if salient:
            reasons.append('multiscale_semantic_peak')
        if single_gap:
            reasons.append('single_gap')
        # 보호 구간이 아닌 모든 경계를 전역 최적화 후보로 남긴다. depth·전환 단서는 보상에만
        # 반영한다. 여기서 하드하게 거르면 실제 주제 전환을 DP 가 보기도 전에 잃을 수 있다.
        eligible = boundary not in protected
        features.append({
            'unit': boundary, 'score': float(score), 'eligible': eligible,
            'multiscale_dissimilarity': [float(value) for value in per_scale[boundary]],
            'similarity': similarity, 'semantic_z': z, 'valley_depth': depth,
            'relative_drop': drop, 'transition': transition,
            'continuation_penalty': continuation, 'agenda_change': hint_change,
            'single_gap_strength': single_gap_strength,
            'reasons': reasons
        })
    features.append({'unit': n, 'score': 0.0, 'eligible': True})

    diagnostics = {
        'context_windows': windows,
        'similarities': [float(1.0 - semantic[i]) for i in range(1, n)],
        'dissimilarities_by_window': [[float(value) for value in per_scale[i]] for i in range(1, n)],
        'depths': raw_depths, 'relative_drops': drops,
        'depth_threshold': float(depth_threshold),
        'eligible_unit_offsets': [feature['unit'] for feature in features[1:-1] if feature['eligible']],
        'protected_outline_boundaries': sorted(protected),
    }
    return features, diagnostics


# ---------------------------------------------------------------------------
# 전역 DP
# ---------------------------------------------------------------------------

def _weighted_prefixes(vectors, texts):
    """DP 용 prefix 합. 가중치 합이 1 이 되게 정규화한다.

    출력: weights(N), prefix_weight(N+1) = Σw, prefix_vector(N+1, D) = Σw·x, prefix_norm(N+1) = Σw‖x‖²
    """
    weights = np.sqrt(np.clip([len(text) for text in texts],
                              UNIT_WEIGHT_MIN_CHARS, UNIT_WEIGHT_MAX_CHARS)).astype(np.float64)
    weights /= weights.sum()
    prefix_weight = np.r_[0.0, np.cumsum(weights)]
    prefix_vector = np.vstack([np.zeros(vectors.shape[1]), np.cumsum(vectors * weights[:, None], axis=0)])
    prefix_norm = np.r_[0.0, np.cumsum(np.sum(vectors * vectors, axis=1) * weights)]
    return weights, prefix_weight, prefix_vector, prefix_norm


def _complexity_penalty(total_variance, n, settings):
    """목차 하나를 더 둘 때의 벌점. 지정값이 없으면 배율 × 전체 분산 × ln(N) / N (BIC 비슷한 형태)."""
    if settings.complexity_penalty is not None:
        return settings.complexity_penalty
    return (settings.complexity_scale * total_variance
            * math.log(max(n, 2)) / max(n, 2))


def _segment_costs(units, texts, positions, prefix_weight, prefix_vector, prefix_norm,
                   total_variance, settings):
    """후보 경계 사이 모든 구간의 가중 SSE 표. costs[i, j] = positions[i]..positions[j] 구간 비용.

    최소 단위·글자·시간을 못 채우는 구간은 ∞. 전체 한 구간(0 → 끝)은 짧아도 허용한다.
    출력: (costs, char_prefix)
    """
    m = len(positions)
    char_prefix = np.r_[0, np.cumsum([len(text) for text in texts])]
    starts = np.asarray([units[at][0].start_ms for at in positions[:-1]], dtype=np.int64)
    costs = np.full((m, m), np.inf, dtype=np.float64)
    for end_index in range(1, m):
        end = positions[end_index]
        begins = np.asarray(positions[:end_index], dtype=np.int64)
        # SSE = Σw‖x‖² − ‖Σwx‖² / Σw  (모든 시작점을 한 번에 계산)
        sums = prefix_vector[end] - prefix_vector[begins]
        mass = prefix_weight[end] - prefix_weight[begins]
        values = prefix_norm[end] - prefix_norm[begins] - np.sum(sums * sums, axis=1) / mass
        values = np.maximum(values, 0.0)
        durations = units[end - 1][-1].end_ms - starts[:end_index]
        legal = ((end - begins >= settings.min_chapter_units)
                 & (char_prefix[end] - char_prefix[begins] >= settings.min_chapter_chars)
                 & (durations >= settings.min_chapter_ms))
        costs[:end_index, end_index] = np.where(legal, values, np.inf)
    # 짧은 대본도 최소 길이와 무관하게 "목차 하나"는 유효한 결과로 남긴다.
    costs[0, m - 1] = total_variance
    return costs, char_prefix


def _solve(k_limit, positions, costs, boundary_scores, penalty, settings,
           prefix_vector=None, hint_prefix=None):
    """목차 수 1..k_limit 각각에 대해 최소 비용 분할을 채우는 DP.

    dp[k, j]       = 처음부터 positions[j] 까지를 목차 k 개로 나눌 때의 최소 비용
    previous[k, j] = 그때 마지막 목차가 시작한 후보 번호(역추적용, 없으면 -1)
    점화식: dp[k, j] = min_i dp[k-1, i] + costs[i, j] - 보상 배율 × 벌점 × boundary_scores[i]
    hint_prefix 가 있으면(명시 목차 정렬 모드) k 번째 목차가 k 번째 목차 항목과 가장 닮지 않을 때
    (best_hint - ordered_hint) 만큼 벌점을 더한다.
    """
    m = len(positions)
    dp = np.full((k_limit + 1, m), np.inf, dtype=np.float64)
    previous = np.full((k_limit + 1, m), -1, dtype=np.int64)
    dp[0, 0] = 0.0
    for chapter in range(1, k_limit + 1):
        for end_index in range(1, m):
            end = positions[end_index]
            begins = np.asarray(positions[:end_index], dtype=np.int64)
            values = dp[chapter - 1, :end_index] + costs[:end_index, end_index]
            if hint_prefix is not None:
                sums = prefix_vector[end] - prefix_vector[begins]
                norms = np.maximum(np.linalg.norm(sums, axis=1), NORM_EPSILON)
                scores = (hint_prefix[end] - hint_prefix[begins]) / norms[:, None]
                best_hint = scores.max(axis=1)
                ordered_hint = scores[:, chapter - 1]
                values += (settings.agenda_alignment_weight * penalty
                           * np.maximum(0.0, best_hint - ordered_hint))
            values -= settings.boundary_reward_scale * penalty * boundary_scores[:end_index]
            best = int(np.argmin(values))
            dp[chapter, end_index] = values[best]
            previous[chapter, end_index] = best
    return dp, previous


def _backtrack(previous, chapters, m):
    """previous 표를 끝에서 거슬러 올라가 후보 번호 경로(0 … m-1)를 만든다. 끊기면 None."""
    path = [m - 1]
    end_index = m - 1
    for count in range(chapters, 0, -1):
        end_index = int(previous[count, end_index])
        if end_index < 0:
            return None
        path.append(end_index)
    path.reverse()
    return path


def segment_dp(units, texts, vectors, features, hint_vectors, hints, settings):
    """전역 응집도와 경계 근거로 목차 수와 경계를 함께 고른다(원문 순서 유지).

    호출: detect_boundaries
    입력: vectors - (N, D) 정규화된 단위 임베딩, features - boundary_features 결과
    출력: (bounds, optimization)
          bounds       - [0, 경계 단위 번호…, N]
          optimization - 결과 JSON 진단(후보 해 전부·선택 여유 margin·벌점 등)
    두 번의 DP:
      - 자유 DP: 목차 수 1..max_k 전부
      - 명시 목차 정렬 DP: 초반 소개 목차가 H 개면, 목차 수 H 의 해만 "k 번째 목차 ≈ k 번째 항목"
        정렬 벌점을 넣어 다시 푼다. 목차 수 H 의 후보는 이 해로 바꾼다.
    목적함수 = DP 비용 + 벌점 × (K - 1) + 목차 수 사전(agenda_count_weight × 벌점 × (K - H)²)
    가장 작은 목적함수(동점이면 적은 목차)를 고른다. 1·2등 차이가 벌점의 15% 미만이면
    count_selection_is_close=True 로 남긴다(목차 수가 아슬아슬하게 정해졌다는 진단).
    실패: 단위 0개·한도 초과·합법 분할 없음 → DomainError(code=NO_TEXT/TOO_MANY_ANALYSIS_UNITS/
          PARTITION_INVALID). 화면 문구는 아래 그대로 보인다.
    """
    n = vectors.shape[0]
    if n > settings.max_units:
        fail('TOO_MANY_ANALYSIS_UNITS',
             f'분석 단위가 {n}개로 한도 {settings.max_units}개를 넘었습니다. 경계 계산 설정을 확인해주세요.')
    if n == 0:
        fail('NO_TEXT', '분석할 자막 내용이 없습니다.')

    # ── 1. prefix 합·전체 분산·벌점 ──
    weights, prefix_weight, prefix_vector, prefix_norm = _weighted_prefixes(vectors, texts)
    total_variance = max(float(prefix_norm[n] - np.dot(prefix_vector[n], prefix_vector[n])), 0.0)
    if total_variance < VARIANCE_EPSILON:
        total_variance = 0.0  # 모든 임베딩이 같을 때 남는 부동소수 찌꺼기를 없앤다.
    penalty = _complexity_penalty(total_variance, n, settings)

    # ── 2. 후보 경계와 구간 비용 표 ──
    positions = [0] + [feature['unit'] for feature in features[1:n] if feature['eligible']] + [n]
    positions = sorted(set(positions))
    m = len(positions)
    if m < 2:
        fail('PARTITION_INVALID', '목차 경계 후보를 구성하지 못했습니다.')
    costs, char_prefix = _segment_costs(units, texts, positions, prefix_weight, prefix_vector,
                                        prefix_norm, total_variance, settings)

    max_k = min(settings.max_chapters, m - 1,
                max(1, int(char_prefix[n]) // settings.min_chapter_chars))
    boundary_scores = np.asarray([features[position]['score'] for position in positions[:-1]],
                                 dtype=np.float64)
    boundary_scores[0] = 0.0  # 맨 앞(0)은 경계가 아니므로 보상하지 않는다.
    hint_prefix = None
    if hints:
        weighted_projection = (vectors * weights[:, None]) @ hint_vectors.T
        hint_prefix = np.vstack([np.zeros(len(hints)), np.cumsum(weighted_projection, axis=0)])

    # ── 3. 자유 DP와 명시 목차 정렬 DP ──
    general_dp, general_previous = _solve(max_k, positions, costs, boundary_scores, penalty, settings)
    ordered_dp = ordered_previous = None
    if hints and len(hints) <= max_k:
        ordered_dp, ordered_previous = _solve(len(hints), positions, costs, boundary_scores, penalty,
                                              settings, prefix_vector, hint_prefix)

    # ── 4. 목차 수별 해를 역추적하고 목적함수로 비교 ──
    solutions = []
    for chapters in range(1, max_k + 1):
        if hints and chapters == len(hints):
            dp, previous = ordered_dp, ordered_previous
        else:
            dp, previous = general_dp, general_previous
        if not math.isfinite(float(dp[chapters, m - 1])):
            continue
        path = _backtrack(previous, chapters, m)
        if not path:
            continue
        bounds = [positions[index] for index in path]
        count_prior = 0.0
        if hints:
            count_prior = settings.agenda_count_weight * penalty * (chapters - len(hints)) ** 2
        objective = float(dp[chapters, m - 1] + penalty * (chapters - 1) + count_prior)
        solutions.append({
            'chapters': chapters, 'objective': objective,
            'segment_and_boundary_cost': float(dp[chapters, m - 1]),
            'complexity_penalty': float(penalty * (chapters - 1)),
            'agenda_count_prior': float(count_prior), 'boundaries': bounds,
        })
    if not solutions:
        fail('PARTITION_INVALID', '최소 목차 길이를 만족하는 분할을 찾지 못했습니다.')

    # ── 5. 승자와 진단 ──
    winner = min(solutions, key=lambda solution: (solution['objective'], solution['chapters']))
    objectives = sorted(solution['objective'] for solution in solutions)
    margin = objectives[1] - objectives[0] if len(objectives) > 1 else None
    return winner['boundaries'], {
        'criterion': 'weighted_embedding_SSE + chapter_complexity - multiscale_boundary_reward + optional_agenda_prior',
        'global_variance': float(total_variance), 'per_extra_chapter_penalty': float(penalty),
        'min_content_chars': settings.min_chapter_chars, 'selected_chapters': winner['chapters'],
        'solutions': solutions, 'selection_margin': margin,
        'count_selection_is_close': margin is not None and margin < SELECTION_CLOSE_RATIO * penalty,
        'eligible_boundaries': positions[1:-1],
    }


# ---------------------------------------------------------------------------
# 공개 진입점
# ---------------------------------------------------------------------------

def _unit_vectors(embedding, encoded_texts, check):
    """임베딩을 받아 구조·수치를 검사하고 L2 정규화한다. 잘못되면 EMBEDDING_INVALID 로 실패."""
    raw_vectors = embedding.encode(encoded_texts, check)
    try:
        vectors = np.asarray(raw_vectors, dtype=np.float64)
    except (TypeError, ValueError):
        fail('EMBEDDING_INVALID', '임베딩 행렬의 구조를 확인하지 못했습니다.')
    if (vectors.ndim != 2 or vectors.shape[0] != len(encoded_texts)
            or vectors.shape[1] < 1 or not np.isfinite(vectors).all()):
        fail('EMBEDDING_INVALID', '임베딩 개수나 수치가 유효하지 않습니다.')
    norms = np.linalg.norm(vectors, axis=1)
    if np.any(norms < NORM_EPSILON):
        fail('EMBEDDING_INVALID', '영벡터 임베딩을 사용할 수 없습니다.')
    return vectors / norms[:, None]


def detect_boundaries(source, embedding, check, settings=None):
    """저장된 자막(source)을 목차 구간으로 나눈다. 제목은 붙이지 않는다.

    호출: analysis_topics.analyze (Worker 스레드, Harrier 가 로드된 동안)
    입력: source    - analysis_schema 의 고정 입력(segments: id·start_ms·end_ms·text)
          embedding - encode(texts, check) 를 가진 Harrier 래퍼
          check     - 취소 확인 콜백(취소되면 예외를 던진다)
    출력: (chapters, diagnostics)
          chapters    - [{'id': 'chapter-001', 'owned_segment_ids': [...], 'start_ms', 'end_ms'}]
          diagnostics - 결과 JSON 의 semantic_boundaries (단위 수·선택 경계·보정 내역·설정)
    """
    settings = settings or BoundarySettings.from_environment()
    # ── 1. 문맥 단위 ──
    rows = tuple(segment for segment in source.segments if segment.text.strip())
    units = context_units(rows, settings)
    if not units:
        fail('NO_TEXT', '분석할 자막 내용이 없습니다.')
    if len(units) > settings.max_units:
        fail('TOO_MANY_ANALYSIS_UNITS',
             f'분석 단위가 {len(units)}개로 한도 {settings.max_units}개를 넘었습니다. 경계 계산 설정을 확인해주세요.')

    # ── 2. 임베딩(단위 + 명시 목차 항목) ──
    texts = [_unit_text(unit) for unit in units]
    hints, protected = agenda_hints(units, texts)
    encoded_texts = texts + [hint['title'] for hint in hints]
    vectors = _unit_vectors(embedding, encoded_texts, check)
    unit_vectors = vectors[:len(units)]
    hint_vectors = vectors[len(units):]

    # ── 3. 경계 특징 → 전역 DP → 자막 시작점 보정 ──
    features, feature_diagnostics = boundary_features(
        units, texts, unit_vectors, hint_vectors, hints, protected, settings)
    bounds, optimization = segment_dp(
        units, texts, unit_vectors, features, hint_vectors, hints, settings)

    from .analysis_refinement import refine_boundaries
    cue_bounds, refinement = refine_boundaries(rows, units, bounds, embedding, check, settings)

    # ── 4. 목차 행과 소유권 검사 ──
    chapters, begin = [], 0
    for number, end in enumerate(cue_bounds[1:], 1):
        owned = rows[begin:end]
        chapters.append(dict(id=f'chapter-{number:03}',
                             owned_segment_ids=[segment.id for segment in owned],
                             start_ms=owned[0].start_ms, end_ms=owned[-1].end_ms))
        begin = end
    validate_coverage(chapters, source.segments)
    diagnostics = dict(unit_count=len(units),
                       embedding_inputs=len(encoded_texts) + refinement['embedding_inputs'],
                       coarse_embedding_inputs=len(encoded_texts),
                       selected_unit_offsets=bounds[1:-1], agenda_hints=hints,
                       selected_cue_offsets=cue_bounds[1:-1], refinement=refinement,
                       settings=asdict(settings), optimization=optimization, **feature_diagnostics)
    return chapters, diagnostics
