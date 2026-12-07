"""
subtitle_reflow.py - 잘게 쪼개졌거나 너무 긴 자막을, 원문 문자와 실제 발화 시각만으로 읽기 좋게 다시 묶는다.

전체 흐름에서의 위치:
  STT 직후: segmentation.segment_subtitles(mode='auto'|'adaptive') → readable_regroup → 표시·편집용 자막
            (인식 원본 recognition_originals 는 그대로 두고, audit 은 outputs/segmentation_metadata 에 저장)
  검토 화면: '자막 자동 정리' → subtitle_reflow_preview.preview_reflow → readable_regroup (미리보기만)
  store: quality·fragmented_indices 로 현재 저장본의 분할 품질을 계산해 '분할 검토 필요'를 표시한다.
  checkpoints: POLICY 를 체크포인트 identity 에 넣어, 정책이 바뀐 뒤 옛 체크포인트로 이어 하지 않게 한다.
  처리 순서에서는 2단계(자막 분할)의 본체다. '시간' 방식과 자막 파일 등록은 이 모듈을 쓰지 않는다.

왜 따로 있나:
  Whisper 구간은 '인식하기 좋은 단위'라서 1~2어절로 잘게 쪼개지거나 한 구간이 수십 초가 되기도 한다.
  그대로 쓰면 화면 자막이 깜빡이거나 읽을 수 없게 길어진다. 이 모듈이 원문을 바꾸지 않는 범위에서만 경계를 다시 정한다.

원칙 (SEGMENTATION_REPAIR_20261026):
  1. 모델 구간은 인식 단위일 뿐 읽기 좋은 자막이라는 약속이 아니다.
  2. 원문 문자 span 을 빠짐·중복·변형 없이 쓴다. 다른 원본 구간 사이에 공백 한 칸만 넣는다.
  3. 시각은 원본 구간·단어의 실제 경계만 쓴다. 비례 보간하지 않는다.
  4. 화자 정보가 없다는 것을 같은 화자라는 증거로 쓰지 않는다. 알려진 화자 전환·대화 표시·
     1.2초 이상 휴지·단답·숫자 세기는 강한 경계로 지킨다.
  5. 안전한 후보가 없으면 원래 구간을 유지하고 '검토 필요'로 표시한다.

알고리즘:
  1. 재구성 대상 고르기: 반복되는 짧은 1~2어절 구간(fragmented_indices), 8초·48자 초과 구간,
     (adaptive 모드) 짧고 빠른 구간, 그리고 그 이웃 중 강한 경계가 아닌 것.
  2. 대상이 연속된 묶음(최대 1,200자)마다 단어를 원자(atom)로 나누고,
     Kiwi 문장 끝·어미·수식 관계와 휴지로 경계 비용을 매긴다(_boundaries).
  3. 동적 계획법(_partition)으로 원자 열을 자막들로 나누는 최소 비용 분할을 찾는다.
  4. 후보가 원문 계약(validate_candidate)과 품질 한도(읽기 속도·긴 자막 수·최대 길이)를
     악화시키지 않을 때만 채택하고, 아니면 원본을 유지하며 이유를 audit 에 남긴다.
  5. 그래도 홀로 남은 짧은 자막을 앞뒤 자막에 붙인다(_absorb_short_cues).

용어:
  원본(source)   - 입력 자막 한 줄. STT 직후에는 인식 구간, 미리보기에서는 화면 초안의 한 행이다.
  원자(atom)     - 더 쪼개지 않는 최소 조각. 실제 시각이 있는 어절이거나, 단어 시각을 믿을 수 없는 원본 통째다.
  묶음(run)      - 한 번에 재구성하는 연속된 원본들.
  span           - {'source_index','char_start','char_end'}: 원본 문구의 문자 구간(끝 미포함).
  coverage       - 출력 자막과 1:1 인 목록. 바뀌지 않은 원본에도 source_spans 를 붙여 전체 원문 계약을 검증한다.
  cps            - 초당 글자 수(공백 포함 글자 수 ÷ 길이 초).

단위:
  시각·길이·휴지는 모두 초(float)다. ms 정수는 쓰지 않는다. 글자 수는 공백을 포함한 len(text) 이고,
  짧은 자막 판단(SHORT_CUE_CHARS)만 공백을 뺀 글자 수를 쓴다.

주요 공개 함수:
  readable_regroup   - 재구성 입구. (자막, timing, 안내 문구)를 돌려주고 report 에 audit 을 채운다
  quality            - 자막 목록의 분할 품질 지표(store 가 검토 화면 표시에 쓴다)
  fragmented_indices - 과분할 패턴에 속한 자막 번호(store 가 쓴다)
  POLICY             - 분할 정책 이름(checkpoints 가 체크포인트 identity 에 넣는다)

의존:
    adaptive_segmentation - metrics, source_digest, validate_candidate, validate_timeline,
                            _dialogue_marker, _language (테스트가 subtitle_reflow._language 를 patch)
    sentence_segmentation - timed_units, is_protected_pair
    diagnostics           - exception_frames (후보 거부 위치 기록), describe (예상 밖 실패의 로그 요약)
    이 파일을 쓰는 모듈: segmentation·adaptive_segmentation(지연 import), subtitle_reflow_preview, store, checkpoints
    테스트: tests/test_readable_cues.py(품질·경계 규칙), tests/test_whitebox_text.py, tests/test_basis_segmentation.py
"""
# 표준 라이브러리:
#   bisect   - 원자 끝 위치에 해당하는 Kiwi 토큰을 이분 탐색(_boundaries)
#   logging  - 예상 밖 후보 실패를 서버 로그에 남김(문구는 남기지 않음)
#   math     - 유한 값 검사·과분할 창 기준 올림
#   re       - 문구 모양 규칙(숫자 세기·단독 응답·문장 부호·의존 명사)
#   deepcopy - 바꾸지 않은 원본을 출력할 때 입력 사전을 공유하지 않게 복사
import bisect
import logging
import math
import re
from copy import deepcopy

# 시각이 있는 단위 만들기(timed_units)와 끊으면 안 되는 쌍 판단(is_protected_pair)
from . import sentence_segmentation as language
# 공용 계약: 시간 허용 오차, 대화 표시 감지, Kiwi 분석 호출, 자막 지표, 원본 해시, 원문·시간표 검증
from .adaptive_segmentation import (TIME_TOLERANCE, _dialogue_marker, _language, metrics, source_digest,
                                    validate_candidate, validate_timeline)
# 예외를 문구 없이 요약(describe)하고 호출 위치 목록(exception_frames)을 audit 에 남긴다
from .diagnostics import describe, exception_frames

# ---------------------------------------------------------------------------
# 정책과 한도 (근거: docs/SEGMENTATION_REPAIR_20261026.md)
# ---------------------------------------------------------------------------

# 정책 이름이 바뀌면 그 전에 멈춘 작업의 체크포인트와 identity 가 맞지 않아, 이어 하기 전에
# 처음부터 다시 시작할지 확인을 받는다(ENGINEERING 5.3).
POLICY = 'readable-cues-v3'   # 체크포인트 identity·audit 에 들어간다. 규칙을 바꾸면 이름도 바꾼다
# audit JSON 의 형식 버전. store 가 읽을 수 있는 버전 목록(SEGMENTATION_AUDIT_VERSIONS)과 맞아야 한다.
AUDIT_VERSION = 2

# ── 자막 하나의 한도 ──
# 8초·48자는 '넘으면 재구성 대상이고, 새 후보는 넘지 않아야 한다'는 기준이다(ENGINEERING 5.3).
# 단어 시각이 없어 쪼갤 수 없는 원본은 넘은 채로 남고 '분할 검토 필요'로 표시된다.
MAX_SECONDS = 8.0             # 자막 최대 길이(초)
MAX_CHARS = 48                # 자막 최대 글자 수(24자×2줄 대리 지표, 실제 두 줄 보증 아님)
MAX_BLOCK_CHARS = 1200        # 한 번에 재구성하는 연속 묶음의 최대 글자 수(분석 비용 제한)
# MAX_SECONDS·MAX_CHARS 를 줄이면 재구성 대상과 쪼개는 자막이 늘고, 키우면 긴 자막이 그대로 남는다.
# 바꾸면 같은 원본에서 다른 자막이 나오므로 POLICY 이름도 바꿔야 한다. MAX_BLOCK_CHARS 는 결과보다 계산량에 영향을 주며,
# 줄이면 묶음 경계에서 강제로 끊기는 곳이 생긴다.

# ── 휴지(앞 자막 끝 ~ 뒤 자막 시작, 초) 세 단계 ──
#   LONG_PAUSE   1.2  이상: 강한 경계. 넘어서 합치지 않고, 묶음도 여기서 끊는다.
#   STRONG_PAUSE 0.35 이상: 끊기 좋은 자리(경계 비용 −2). 이웃을 대상에 끌어오지 않고 짧은 자막도 붙이지 않는다.
#   LIGHT_PAUSE  0.15 이상: 조금 끊기 좋은 자리(경계 비용 −0.5).
# 경험적 값(검증: tests/test_readable_cues.py, tests/test_whitebox_text.py).
LONG_PAUSE = 1.2              # 이 이상 쉬면 강한 경계(초)

# ── 읽기 속도(cps, 자/초) ──
# READING_CPS 는 넘으면 안 되는 상한이고 PREFERRED_CPS 는 비용으로만 유도하는 목표다.
# 화면 쪽 같은 값: frontend/quality-analysis.js 의 cps 상한 18.
READING_CPS = 18              # 검토 화면이 '읽기 속도 높음'으로 보는 값. 새 후보의 상한
PREFERRED_CPS = 12            # 비용상 선호하는 읽기 속도(자/초). 엄격한 상한으로 쓰면 블록 전체가 거절됨이 관측됨
PREFERRED_SECONDS = 4         # 비용상 선호하는 자막 길이(초)
CPS_SLACK = .5                # 원래 최대 읽기 속도가 상한보다 높으면 그 값+0.5 까지 허용
STRONG_PAUSE = .35            # 이 이상 쉬면 경계 비용을 크게 낮추고, 이웃 끌어오기를 막는다(초)
LIGHT_PAUSE = .15             # 이 이상 쉬면 경계 비용을 조금 낮춘다(초)
MAX_CUE_ATOMS = 128           # DP 에서 자막 하나가 품을 수 있는 최대 원자 수(계산량 제한)
# PREFERRED_CPS·PREFERRED_SECONDS 는 _cue_shape_cost 의 목표값이다. PREFERRED_CPS 를 낮추면 더 잘게(느리게) 나누고,
# PREFERRED_SECONDS 를 늘리면 더 긴 자막을 선호한다. 둘 다 경험적 값(검증: tests/test_readable_cues.py).
MIN_CPS_CHECK_CHARS = 10      # 이보다 짧은 자막은 읽기 속도 높음으로 세지 않는다

# 과분할 패턴 감지 (SEGMENTATION_REPAIR_20261026: 4개 창에서 75% 이상이 짧은 1~2어절, 중앙 길이 1.8초 미만)
# 창 4개 중 ceil(4×0.75)=3개 이상이 '짧은 구간'이어야 한다. 중앙 길이는 정렬한 길이의 3번째 값(번호 2)이다.
# 왜 창으로 보나: 홀로 있는 정상적인 한 단어 응답("네.")까지 합치지 않으려고 '반복되는' 패턴만 고른다.
FRAGMENT_WINDOW = 4
FRAGMENT_SHARE = .75
FRAGMENT_MEDIAN_SECONDS = 1.8
FRAGMENT_MAX_GAP = .6         # 창 안 이웃 간 휴지가 이보다 길면 과분할로 보지 않는다(경험값)
FRAGMENT_SMALL_CHARS = 16     # '짧은 구간'의 글자 수 한도(경험값)
COUNTDOWN_MIN_RUN = 3         # 숫자 세기가 이만큼 이어지면 보호한다
FAST_SHORT_SECONDS = 2        # adaptive: 이보다 짧고 PREFERRED_CPS 보다 빠르면 재구성 대상
# FRAGMENT_* 를 느슨하게(SHARE·SMALL_CHARS·MEDIAN 을 키우거나 MAX_GAP 을 늘림) 하면 더 많은 구간이 과분할로 잡혀
# 합쳐지고, 화면의 '분할 검토 필요'도 더 자주 뜬다. 엄격하게 하면 반복되는 짧은 구간이 그대로 남는다.

# 홀로 남은 짧은 자막 붙이기(_absorb_short_cues). 실측 근거: ENGINEERING 8.2
# 짧은 자막 = 공백을 뺀 글자 수가 10 이하이거나 표시 시간이 1초 미만(둘 중 하나만 맞아도 된다).
# 휴지 기준은 0.35~1.2초 사이에서 결과가 거의 같아 STRONG_PAUSE 를 그대로 쓴다(ENGINEERING 5.3).
SHORT_CUE_CHARS = 10          # 공백을 뺀 글자 수가 이 이하면 짧은 자막. 5자는 줄어드는 양이 너무 적었다
SHORT_CUE_SECONDS = 1.0       # 이보다 짧게 표시되면 짧은 자막
SHORT_CUE_MAX_GAP = STRONG_PAUSE   # 이 이상 쉬면 따로 한 말로 보고 붙이지 않는다

# ── 문구 모양 규칙(정규식) ──
# 모두 원문 문자열 모양만 본다. 형태소 분석(Kiwi) 결과는 _boundaries 에서 따로 쓴다.
# COUNT: 어절 하나 전체가 고유어·한자어 수사나 아라비아 숫자이고 뒤에 문장 부호만 붙는다.
# 예: "하나", "3!", "십…" — 숫자 세기 첫 어절
# 3개 이상 이어지면 _countdown_indices 가 보호한다. 목록을 넓히면 "이 | 사 | 오" 같은 우연한 한 글자 자막 묶음도
# 숫자 세기로 보아 고치지 않고 남길 수 있다. sentence_segmentation._COUNT(경계 보호용)와 별개 목록이다.
COUNT = re.compile(r'^(?:하나|둘|셋|넷|다섯|여섯|일|이|삼|사|오|육|칠|팔|구|십|\d+)[.!?,…]*$')
# RESPONSE: 자막 문구 전체가 응답 말 하나(+문장 부호)일 때만 일치한다. "네, 맞습니다"는 일치하지 않는다.
# 예: "네.", "감사합니다!" — 단독 응답은 이웃과 합치지 않는다
RESPONSE = re.compile(r'^(?:네|예|아니요|아뇨|맞아요|그렇죠|그렇군요|감사합니다|고맙습니다)[.!?。！？…]*$')
# TERMINAL: 마침표·느낌표·물음표(전각 포함) 뒤에 닫는 따옴표·괄호와 공백만 남고 끝난다. 쉼표·줄임표는 아니다.
# 예: "끝났습니다.", "정말요?”" — 문장 부호로 끝남
TERMINAL = re.compile(r'[.!?。！？]["\'”’)]*\s*$')
# DEPENDENT: 뒤 조각이 아래 말 하나로 시작하고 바로 공백·문장 부호·끝이 온다. 조사가 붙은 "것이"는 일치하지 않는다.
# 예: "것", "수 있다", "있습니다." — 앞말에 기대는 의존 명사·보조 용언으로 시작함
DEPENDENT = re.compile(r'^(?:것|수|줄|바|때|데|듯|만큼|뿐|중|있습니다|없습니다|않습니다)(?:\s|[.!?,]|$)')
_COUNTDOWN_TAIL = re.compile(r'(?:시작|출발|끝)[.!?…]*')   # "셋 시작!" 의 뒷말
_NEGATION_LEFT = re.compile(r'(?:지|수)\s*$')              # "하지 | 않다", "할 수 | 없다"
_NEGATION_RIGHT = re.compile(r'^(?:않|못하|있|없)')
INTENSIFIERS = ('바로', '아주', '매우', '상당히')           # 뒤 말과 붙여 두는 부사
# 위 세 규칙(_NEGATION_*, INTENSIFIERS)은 _boundaries 에서 protected 를 켠다. 항목을 늘리면 끊을 수 없는 자리가 늘어
# 자막이 길어지고, 줄이면 "매우 | 중요하다" 처럼 꾸밈말만 자막 끝에 남는 경우가 생긴다.
# 경계 왼쪽의 '마지막 말'을 찾을 때 건너뛰는 Kiwi 품사 태그 접두사(문장 부호·기호·웹 토큰).
# 예: "했습니다." 의 마지막 토큰은 마침표(SF)이므로 그 앞의 어미(EF)를 본다.
PUNCTUATION_TAGS = ('SF', 'SP', 'SS', 'SE', 'SO', 'SW', 'W_')

# _repair_run 이 던지는 거부 문구 → audit 의 error.code. 여기 없는 문구는 'CANDIDATE_REJECTED' 가 된다.
# 키는 raise ValueError(...) 의 문구와 글자 하나까지 같아야 한다.
FAILURE_CODES = {'Reading speed would worsen': 'READING_SPEED_REGRESSION',
                 'Long subtitle limits would worsen': 'READABLE_LIMIT_REGRESSION'}


# ---------------------------------------------------------------------------
# 품질 지표와 과분할 감지 (store 도 쓴다)
# ---------------------------------------------------------------------------

def quality(cues):
    """자막 목록의 분할 품질 지표. audit 의 before/after 와 검토 화면 '분할 검토 필요' 표시에 쓰인다.

    호출: readable_regroup·_repair_run(채택 판단), store(현재 저장본의 segmentation_quality)
    입력: cues - [{'start': 초, 'end': 초, 'text'}]
    출력: count              자막 수
          short_under_1s     1초 미만 자막 수
          at_most_two_words  2어절 이하 자막 수
          long_over_8s       8초(+1ms 허용 오차) 초과 자막 수
          long_over_48chars  48자 초과 자막 수
          high_reading_speed 18자/초 초과이면서 10자 이상인 자막 수(아주 짧은 자막은 세지 않는다)
          peak_cps           가장 빠른 읽기 속도(자/초). 자막이 없으면 0, 길이 0 자막이 있으면 무한대
    주의: 키 이름은 audit JSON 과 화면(frontend/transcript.js)이 읽으므로 바꾸지 않는다.
    """
    durations = [float(cue['end'] - cue['start']) for cue in cues]
    return dict(count=len(cues), short_under_1s=sum(duration < 1 for duration in durations),
                at_most_two_words=sum(len(cue['text'].split()) <= 2 for cue in cues),
                long_over_8s=sum(duration > MAX_SECONDS + TIME_TOLERANCE for duration in durations),
                long_over_48chars=sum(len(cue['text']) > MAX_CHARS for cue in cues),
                high_reading_speed=sum(metrics(cue)['cps'] > READING_CPS
                                       and len(cue['text']) >= MIN_CPS_CHECK_CHARS for cue in cues),
                peak_cps=max((metrics(cue)['cps'] for cue in cues), default=0))


def fragmented_indices(sources):
    """과분할 패턴에 속한 자막 번호 집합. 홀로 있는 정상적인 한 단어 응답은 고르지 않는다.

    FRAGMENT_WINDOW 개씩 미끄러지는 창마다: 강한 경계·긴 휴지가 없고, 짧은 구간이 75% 이상이며,
    중앙 길이가 1.8초 미만이면 창 전체를 고른다. 숫자 세기 구간은 제외한다.

    호출: readable_regroup(입력의 대상 고르기와 출력에 남은 과분할 세기), store(현재 저장본 품질)
    입력: sources - 시간순 자막 [{'start': 초, 'end': 초, 'text', 'speaker_id'?}]
    출력: 0 기준 자막 번호 집합. 자막이 4개 미만이면 창을 만들 수 없어 빈 집합이다.
    '짧은 구간': 2어절 이하이면서 16자 이하(FRAGMENT_SMALL_CHARS).
    """
    result = set()
    protected = _countdown_indices(sources)
    for begin in range(max(0, len(sources) - FRAGMENT_WINDOW + 1)):
        items = sources[begin:begin + FRAGMENT_WINDOW]
        # 창 안에 숫자 세기가 하나라도 있으면 이 창은 보지 않는다.
        if any(index in protected for index in range(begin, begin + FRAGMENT_WINDOW)):
            continue
        # 창 안 이웃 사이에 강한 경계나 0.6초 넘는 휴지가 있으면 '이어 말하다 쪼개진 것'이 아니다.
        if any(_hard_boundary(left, right) or right['start'] - left['end'] > FRAGMENT_MAX_GAP
               for left, right in zip(items, items[1:])):
            continue
        # 짧은 구간 수와 길이 중앙값을 재서 기준(3개 이상, 1.8초 미만)을 넘으면 창 4개를 모두 고른다.
        # 창이 한 칸씩 미끄러지므로 긴 과분할 구간은 겹친 창들의 합집합으로 잡힌다.
        small = sum(len(cue['text'].split()) <= 2 and len(cue['text']) <= FRAGMENT_SMALL_CHARS
                    for cue in items)
        durations = sorted(cue['end'] - cue['start'] for cue in items)
        required = math.ceil(FRAGMENT_WINDOW * FRAGMENT_SHARE)
        if small >= required and durations[len(durations) // 2] < FRAGMENT_MEDIAN_SECONDS:
            result.update(range(begin, begin + FRAGMENT_WINDOW))
    return result


# ---------------------------------------------------------------------------
# 재구성 입구
# ---------------------------------------------------------------------------

def readable_regroup(sources, duration=None, report=None, *, mode='adaptive', analyzer=None):
    """자동·가독성 방식의 표시용 자막을 만든다.

    호출: segmentation(mode='auto'·'adaptive', 지연 import), adaptive_regroup, preview_reflow
    입력: sources - 원본 자막 [{'start': 초, 'end': 초, 'text', 'words'?, 'speaker_id'?}]
          duration - 영상 길이(초, None 이면 길이 검사 생략), report - audit 을 채워 받을 사전
          mode - 'auto' 또는 'adaptive'(짧고 빠른 구간도 대상), analyzer - 테스트용 Kiwi 대체물
    출력: (cues, timing, note)
          cues   - 바뀐 묶음은 source_spans 를 가진 새 자막, 나머지는 원본 사본
          timing - '<mode>-reflow' / 'adaptive-original' / 'original'
          note   - 화면 안내 문구 또는 None
          report - audit v2 (정책·원본 해시·before/after 지표·묶음별 결정과 거부 이유)
    주의: 입력 sources 는 바꾸지 않는다. 마지막에 전체 출력을 원본 계약으로 다시 검증한다.

    timing 값(jobs.segmentation_timing 에 저장되고 화면이 '원본 그대로인지' 판단하는 데 쓴다):
          'auto-reflow'·'adaptive-reflow' - 한 곳 이상 재구성함
          'adaptive-original'             - 가독성 방식인데 바꿀 곳이 없었음
          'original'                      - 자동 방식인데 바꿀 곳이 없었음
          ('auto-original' 은 이 함수가 만들지 않는다. store.complete 가 audit 저장에 실패해 원구간으로 되돌릴 때
           mode + '-original' 로 붙이는 값이며, store.result 는 그 두 값을 '원구간 유지'로 본다.)
    audit 의 status: 'needs_review'(과분할·긴 자막·빠른 자막이 남았거나 후보가 거부됨) /
          'adjusted'(재구성했고 남은 문제 없음) / 'unchanged'(바꾸지 않았고 문제도 없음)
    실패: 원본 시간표가 계약을 어기면 ValueError. 지금 이 예외를 화면용 오류로 바꾸는 호출자는 없다
          (subtitle_reflow_preview 경로에서는 main 의 일반 예외 처리기를 거쳐 500 이 된다. BUG_NOTES.md 참고).
          묶음 하나의 후보 실패는 예외가 아니라 '원본 유지 + audit 기록'으로 끝난다.
    왜 audit 을 남기나: 저장 쪽(store.complete)은 audit 을 쓰지 못하면 재구성 결과를 받아들이지 않는다(ENGINEERING 5.3).
    """
    # ── 0. 원본 검증과 대상 고르기 ──
    # fragments: 과분할 패턴 번호, countdown: 숫자 세기 번호(보호), selected: 재구성 대상 번호
    validate_timeline(sources, duration)
    fragments = fragmented_indices(sources)
    countdown = _countdown_indices(sources)
    selected = _select_sources(sources, mode, fragments, countdown)

    # ── 1. 대상 묶음마다 후보를 만들고 채택 여부를 결정 ──
    # outputs: 돌려줄 자막, coverage: outputs 와 1:1 이며 모든 항목이 source_spans 를 가진 검증용 목록,
    # decisions: audit 에 남길 묶음별 결정
    outputs, coverage, decisions = [], [], []
    keep_apart = set(countdown)   # 붙이지 않을 원본 번호: 숫자 세기, 분석에 실패해 원본을 유지한 묶음
    index = 0
    while index < len(sources):
        # 대상이 아닌 원본은 사본을 그대로 내보낸다(결정 기록도 남기지 않는다).
        if index not in selected:
            outputs.append(deepcopy(sources[index]))
            coverage.append(_whole_source(sources, index))
            index += 1
            continue
        # index 부터 이어지는 묶음을 잡고 후보를 만든다. 앞 출력 자막 하나(outputs[-1:])와
        # 뒤 원본 하나(sources[stop:stop+1])를 넘겨 이음매의 시간표도 함께 검증한다.
        indices = _damaged_run(sources, index, selected, fragments)
        stop = indices[-1] + 1
        original = sources[index:stop]
        candidate, reason, failure = _repair_run(sources, indices, original, outputs[-1:],
                                                 sources[stop:stop + 1], duration, analyzer)
        # 후보가 있어도 시각·문구가 원본과 똑같으면 바뀌지 않은 것으로 본다.
        changed = bool(candidate and [(cue['start'], cue['end'], cue['text']) for cue in candidate]
                       != [(cue['start'], cue['end'], cue['text']) for cue in original])
        if not changed:
            # 후보는 나왔지만 원본과 같고 긴 자막이 그대로 남았다: 쪼갤 단어 시각이나 안전한 경계가 없었다는 뜻이다.
            if candidate and (quality(original)['long_over_8s'] or quality(original)['long_over_48chars']):
                reason = 'reliable_word_times_or_safe_boundary_unavailable'
            outputs.extend(deepcopy(original))
            for source_index in indices:
                coverage.append(_whole_source(sources, source_index))
        else:
            # 채택: 후보 자막은 이미 source_spans 를 가지므로 출력과 검증용 목록에 같은 객체를 넣는다.
            outputs.extend(candidate)
            coverage.extend(candidate)
        decisions.append(_decision(indices, original, candidate, changed, reason, failure))
        # 후보가 거부된 묶음은 다음 단계에서도 이웃과 붙이지 않는다(분석이 실패한 문구를 건드리지 않는다).
        if failure:
            keep_apart.update(indices)
        index = stop
    # 재구성 뒤에도 홀로 남은 짧은 자막을 이웃에 붙인다(outputs·coverage·decisions 를 제자리에서 고친다).
    _absorb_short_cues(sources, outputs, coverage, decisions, keep_apart)

    # ── 2. 전체 출력 재검증과 audit ──
    # 묶음별 검증을 통과했어도 전체를 한 번 더 본다: 시간표, 그리고 모든 원본 문자가 한 번씩만 쓰였는지.
    # 여기서 어기면 ValueError 가 호출자까지 올라간다(부분 결과를 돌려주지 않는다).
    validate_timeline(outputs, duration)
    if sources:
        validate_candidate(sources, list(range(len(sources))), coverage, duration)
    # remaining: 출력에 아직 남은 과분할 번호, applied: 실제로 바꾼 결정 수(붙이기 포함)
    remaining = fragmented_indices(outputs)
    before, after = quality(sources), quality(outputs)
    applied = sum(decision['action'] != 'keep' for decision in decisions)
    # 검토 필요: 과분할·8초 초과·48자 초과·빠른 자막이 남았거나, 후보가 예외로 거부된 묶음('kept_...')이 있다.
    needs_review = bool(remaining or after['long_over_8s'] or after['long_over_48chars']
                        or after['high_reading_speed']
                        or any(decision['reason'].startswith('kept_') for decision in decisions))
    if needs_review:
        status = 'needs_review'
    elif applied:
        status = 'adjusted'
    else:
        status = 'unchanged'
    # audit v2 의 고정 필드:
    #   viewing_quality='human_review_pending' - 사람이 영상과 함께 본 평가는 하지 않았다는 표시
    #   text_integrity='exact_source_spans'    - 원문 문자 span 을 그대로 썼다는 표시
    #   duration_checked                       - 영상 길이 검사를 했는지(duration 이 주어졌는지)
    #   point_word_times                       - 시작=끝인 '시점' 단어 수(이웃 단어에 붙여 처리한 수의 상한)
    #   applied / reviewed                     - 바꾼 결정 수 / 살펴본 결정 수
    audit = dict(version=AUDIT_VERSION, policy=POLICY, mode=mode, source_digest=source_digest(sources),
                 source_count=len(sources), viewing_quality='human_review_pending',
                 text_integrity='exact_source_spans', duration_checked=duration is not None,
                 point_word_times=sum(1 for source in sources for word in source.get('words', [])
                                      if word['start'] == word['end']),
                 applied=applied, reviewed=len(decisions), status=status, needs_review=needs_review,
                 fragmented_source_count=len(fragments), fragmented_output_count=len(remaining),
                 before=before, after=after, decisions=decisions)
    if report is not None:
        report.update(audit)

    # ── 3. 화면 표시용 timing·안내 ──
    # 안내 문구는 바꾼 곳이 있을 때 '몇 개 → 몇 개'를, 검토가 필요하면 확인 요청을 덧붙인다. 둘 다 아니면 None.
    if applied:
        timing = mode + '-reflow'
    elif mode == 'adaptive':
        timing = mode + '-original'
    else:
        timing = 'original'
    note = f'자막 구간 {len(sources)}개 → {len(outputs)}개 · {applied}곳 재구성.' if applied else ''
    if needs_review:
        note += ' 안전하게 정리하지 못한 구간이 있어 원문과 시각을 확인해주세요.'
    return outputs, timing, note.strip() or None


# ---------------------------------------------------------------------------
# 대상 고르기
# ---------------------------------------------------------------------------

def _speaker_boundary(left, right):
    """두 자막 사이에 '알려진' 화자 전환이 있는지.

    한쪽이라도 speaker_id 가 있고 둘이 다르면 True 다. 둘 다 없으면 False 다:
    화자 정보가 없다는 것은 전환의 증거도, 같은 화자라는 증거도 아니다(원칙 4).
    한쪽만 있는 경우도 '다르다'로 보아 합치지 않는 쪽을 택한다.
    """
    left_speaker, right_speaker = left.get('speaker_id'), right.get('speaker_id')
    return bool((left_speaker or right_speaker) and left_speaker != right_speaker)


def _hard_boundary(left, right):
    """두 자막 사이가 강한 경계인지: 긴 휴지·화자 전환·대화 표시·단독 응답.

    호출: fragmented_indices, _select_sources, _damaged_run, _joined_cue
    입력: left·right - 시간순으로 이웃한 자막 {'start','end','text','speaker_id'?} (시각은 초)
    조건(하나만 맞아도 강한 경계):
      1. 휴지(right.start − left.end)가 LONG_PAUSE(1.2초) 이상
      2. 알려진 화자 전환(_speaker_boundary)
      3. 어느 한쪽 문구에 대화 표시·대괄호 표시가 있음(_dialogue_marker)
      4. 어느 한쪽 문구 전체가 단독 응답("네." 등, RESPONSE)
    강한 경계를 넘어서는 합치지 않고, 재구성 묶음도 여기서 끊는다.
    """
    return (right['start'] - left['end'] >= LONG_PAUSE or _speaker_boundary(left, right)
            or _dialogue_marker(left['text']) or _dialogue_marker(right['text'])
            or bool(RESPONSE.fullmatch(left['text'].strip()) or RESPONSE.fullmatch(right['text'].strip())))


def _countdown_indices(sources):
    """'하나 / 둘 / 셋 시작' 처럼 숫자 세기가 3개 이상 이어진 자막 번호. 재구성하지 않고 그대로 둔다.

    호출: fragmented_indices(창에서 제외), readable_regroup(대상에서 제외, 붙이기 금지)
    숫자 세기 자막: 첫 어절이 COUNT 와 일치하고, 뒤에 말이 있다면 '시작·출발·끝'(+문장 부호)뿐이다.
    이어짐이 끊기는 경우: 숫자 세기가 아닌 자막, 1.2초 이상 휴지, 알려진 화자 전환.
    3개(COUNTDOWN_MIN_RUN) 미만으로 끝난 이어짐은 보호하지 않는다("일" 한 줄만으로는 숫자 세기로 보지 않는다).
    근거: 모듈 원칙 4(숫자 세기는 강한 경계로 지킨다).
    """
    protected = set()
    # run: 지금까지 이어진 숫자 세기 자막 번호
    run = []
    for index, source in enumerate(sources):
        # 문구를 '첫 어절 / 나머지'로 나눠 모양을 본다. 예: "셋 시작!" → ['셋', '시작!']
        parts = source['text'].strip().split(maxsplit=1)
        matches = bool(parts and COUNT.fullmatch(parts[0])
                       and (len(parts) == 1 or _COUNTDOWN_TAIL.fullmatch(parts[1])))
        # 이어짐이 끊겼다: 지금까지 모은 것이 3개 이상이면 보호 목록에 넣고 새로 센다.
        if not matches or (run and (source['start'] - sources[run[-1]]['end'] >= LONG_PAUSE
                                    or _speaker_boundary(sources[run[-1]], source))):
            if len(run) >= COUNTDOWN_MIN_RUN:
                protected.update(run)
            run = []
        # 끊긴 자리의 자막 자체가 숫자 세기면 새 이어짐의 첫 항목이 된다.
        if matches:
            run.append(index)
    # 목록 끝까지 이어진 숫자 세기를 마저 처리한다.
    if len(run) >= COUNTDOWN_MIN_RUN:
        protected.update(run)
    return protected


def _select_sources(sources, mode, fragments, countdown):
    """재구성 대상 번호 집합: 과분할 + 너무 긴 구간 + (adaptive) 짧고 빠른 구간 + 붙일 이웃 − 숫자 세기.

    호출: readable_regroup
    입력: mode - 'auto'·'adaptive', fragments - fragmented_indices 결과, countdown - _countdown_indices 결과
    자동과 가독성의 차이는 여기 한 곳이다: 가독성만 '2초 미만이면서 12자/초보다 빠른 구간'을 대상에 더한다.
    주의: 이웃 끌어오기는 한 겹만 한다(처음 고른 대상의 바로 앞뒤). 끌려온 이웃의 이웃까지 번지지 않는다.
    """
    selected = set(fragments)
    for index, source in enumerate(sources):
        measure = metrics(source)
        # 48자 또는 8초를 넘는 구간(두 방식 공통)
        if measure['characters'] > MAX_CHARS or measure['duration'] > MAX_SECONDS:
            selected.add(index)
        # 가독성 방식만: 짧은데 빨리 지나가는 구간
        if (mode == 'adaptive' and measure['cps'] > PREFERRED_CPS and measure['duration'] < FAST_SHORT_SECONDS
                and index not in countdown):
            selected.add(index)
    # 맺음말이 홀로 남지 않도록, 강한 경계가 아니고 가까운 이웃 구간을 함께 묶는다.
    # '가까운' = 두 구간 사이 휴지가 STRONG_PAUSE(0.35초) 미만. 숫자 세기 이웃은 끌어오지 않는다.
    for index in sorted(selected.copy()):
        for neighbor in (index - 1, index + 1):
            if 0 <= neighbor < len(sources) and neighbor not in countdown:
                first, second = sorted((index, neighbor))
                if (not _hard_boundary(sources[first], sources[second])
                        and sources[second]['start'] - sources[first]['end'] < STRONG_PAUSE):
                    selected.add(neighbor)
    # 과분할 창이나 긴 구간으로 뽑혔더라도 숫자 세기는 마지막에 다시 뺀다.
    selected -= countdown
    return selected


def _oversized(source):
    """원본 하나가 8초 또는 48자를 넘는지(허용 오차 없이 비교). _damaged_run 이 묶음을 끊을 자리를 정할 때 쓴다."""
    return source['end'] - source['start'] > MAX_SECONDS or len(source['text']) > MAX_CHARS


def _damaged_run(sources, begin, selected, fragments):
    """begin 부터 이어지는 재구성 묶음의 원본 번호 목록. 강한 경계·1,200자에서 멈춘다.

    단어 시각이 있는 긴 구간은 혼자서도 고칠 수 있다. 그 안의 위험한 단어 하나 때문에 이웃 문장
    여러 개가 함께 거절되지 않도록, 과분할이 아닌 긴 구간과는 묶지 않는다.

    호출: readable_regroup
    입력: begin - 대상(selected)에 든 원본 번호, fragments - 과분할 번호 집합
    출력: begin 을 포함해 연속된 원본 번호 목록(최소 1개)
    묶음을 끊는 조건: 다음 원본이 대상이 아님 / 강한 경계 / 합친 글자 수(구간 사이 공백 1칸 포함)가 1,200자 초과 /
                    과분할이 아닌 두 원본 중 하나가 8초·48자 초과
    막는 결함: 긴 문장 여러 개를 한 묶음에 넣었다가 경계 하나의 실패로 묶음 전체가 거절됐다(SEGMENTATION_REPAIR_20261026).
    """
    indices = [begin]
    # size: 지금까지 묶은 문구의 글자 수(원본 사이 공백 포함)
    size = len(sources[begin]['text'])
    index = begin + 1
    while (index < len(sources) and index in selected
           and not _hard_boundary(sources[index - 1], sources[index])
           and size + len(sources[index]['text']) + 1 <= MAX_BLOCK_CHARS):
        # 앞뒤 둘 다 과분할이 아니고 한쪽이 긴 구간이면 여기서 끊어 긴 구간을 따로 처리한다.
        if (index - 1 not in fragments and index not in fragments
                and (_oversized(sources[index - 1]) or _oversized(sources[index]))):
            break
        indices.append(index)
        size += len(sources[index]['text']) + 1
        index += 1
    return indices


# ---------------------------------------------------------------------------
# 후보 만들기와 채택 판단
# ---------------------------------------------------------------------------

def _repair_run(sources, indices, original, previous_output, next_source, duration, analyzer):
    """묶음 하나의 재구성 후보를 만들고 검증한다. 실패하면 (None, 'kept_<예외>', 오류 기록).

    채택 조건: 원문 계약 통과, 앞뒤 자막과 시간표가 이어짐, 최대 읽기 속도가 상한을 넘지 않음,
              긴 자막 수와 최대 길이·글자 수가 원본보다 나빠지지 않음.

    호출: readable_regroup (묶음마다 한 번)
    입력: indices - 묶음의 원본 번호, original - 그 원본들(sources[indices] 와 같은 조각),
          previous_output - 바로 앞 출력 자막 0~1개, next_source - 바로 뒤 원본 0~1개(이음매 검증용),
          duration - 영상 길이(초) 또는 None, analyzer - 테스트용 Kiwi 대체물
    출력: (candidate, reason, failure)
          성공 - (자막 목록, 'measured_boundaries_and_language', None)
          실패 - (None, 'kept_ValueError' 같은 이유, {'type','code','frames'})
    읽기 속도 상한: max(18, 원본의 최대 cps + 0.5). 원본이 이미 18자/초보다 빠르면 그 수준까지는 허용한다.
          엄격한 12자/초 상한은 빠른 실제 어구 때문에 묶음 전체를 거절하는 문제가 관측됐다(SEGMENTATION_REPAIR_20261026).
    주의: 어떤 예외도 밖으로 내보내지 않는다. 재구성 실패가 자막 생성 전체를 실패시키지 않게 하려는 것이다.
          ValueError 는 정상적인 '후보 거부'이고, 그 밖의 예외는 버그일 수 있어 로그에 예외 종류와 위치만 남긴다
          (자막 문구는 남기지 않는다).
    """
    reason = 'measured_boundaries_and_language'
    try:
        # 1) 묶음의 모든 원본을 원자로 나눠 한 줄로 잇는다.
        atoms = [atom for source_index in indices for atom in _atoms(sources[source_index], source_index)]
        # 단독 응답·대화 표시는 _boundaries 에서 강한 경계가 되어 이웃 발화와 합쳐지지 않는다.
        # 2) 읽기 속도 상한을 정하고 최소 비용 분할을 찾는다(분할이 없으면 ValueError).
        reading_limit = max(READING_CPS, quality(original)['peak_cps'] + CPS_SLACK)
        candidate = _partition(atoms, sources, analyzer, reading_limit)
        # 3) 원문 계약(문자 빠짐·중복·변형 없음)과, 앞뒤 자막까지 이은 시간표를 검증한다.
        validate_candidate(sources, indices, candidate, duration)
        validate_timeline(previous_output + candidate + next_source, duration)
        # 4) 품질이 나빠지지 않았는지: 최대 읽기 속도
        before, after = quality(original), quality(candidate)
        if after['peak_cps'] > max(READING_CPS, before['peak_cps'] + CPS_SLACK):
            raise ValueError('Reading speed would worsen')
        # 5) 품질이 나빠지지 않았는지: 8초·48자 초과 자막 수, 그리고 가장 긴 자막의 길이·글자 수.
        #    longest·widest 는 '한도(8초·48자)와 원본 최댓값 중 큰 쪽'이다. 원본이 이미 한도를 넘었으면 그만큼은 허용한다.
        longest = max(MAX_SECONDS, max(cue['end'] - cue['start'] for cue in original)) + TIME_TOLERANCE
        widest = max(MAX_CHARS, max(len(cue['text']) for cue in original))
        if (after['long_over_8s'] > before['long_over_8s']
                or after['long_over_48chars'] > before['long_over_48chars']
                or max(cue['end'] - cue['start'] for cue in candidate) > longest
                or max(len(cue['text']) for cue in candidate) > widest):
            raise ValueError('Long subtitle limits would worsen')
        return candidate, reason, None
    except Exception as exc:
        if not isinstance(exc, ValueError):
            # 후보 거부(ValueError)가 아닌 실패는 버그일 수 있다. 원본을 유지하되 흔적을 남긴다.
            logging.warning('Subtitle reflow candidate failed (%s)', describe(exc))
        # audit 에 남길 오류 기록: 예외 종류, 거부 코드(FAILURE_CODES), 호출 위치. 예외 문구 자체는 코드로만 바꿔 남긴다.
        failure = dict(type=type(exc).__name__, code=FAILURE_CODES.get(str(exc), 'CANDIDATE_REJECTED'),
                       frames=exception_frames(exc))
        return None, 'kept_' + type(exc).__name__, failure


def _decision(indices, original, candidate, changed, reason, failure):
    """audit decisions 항목 하나: 어떤 원본을 어떻게(merge·split·reflow·keep) 바꿨고 왜 그랬는지.

    호출: readable_regroup(묶음마다), _absorb_short_cues(붙일 때마다, reason='isolated_short_cue')
    action: 'keep'   바뀌지 않음(대상이 아니었던 것이 아니라, 살펴봤지만 그대로 둔 것)
            'merge'  자막 수가 줄어듦 / 'split' 늘어남 / 'reflow' 수는 같고 경계만 바뀜
    출력: {'source_indices', 'action', 'reason', 'before': 원본 지표, 'after': 결과 지표,
           'outputs': 바뀐 자막의 시각과 source_spans(바뀌지 않았으면 빈 목록), 'error'?: 거부 기록}
    주의: outputs 에 자막 문구는 넣지 않는다(시각과 문자 위치만). 문구는 원본과 span 으로 다시 만들 수 있다.
    """
    # 자막 수의 증감으로 동작 이름을 정한다.
    if not changed:
        action = 'keep'
    elif len(candidate) < len(original):
        action = 'merge'
    elif len(candidate) > len(original):
        action = 'split'
    else:
        action = 'reflow'
    shown = candidate if changed else original
    decision = dict(source_indices=indices, action=action, reason=reason,
                    before=[metrics(cue) for cue in original], after=[metrics(cue) for cue in shown],
                    outputs=[{key: cue[key] for key in ('start', 'end', 'source_spans')} for cue in candidate]
                    if changed else [])
    if failure:
        decision['error'] = failure
    return decision


def _whole_source(sources, index):
    """바꾸지 않은 원본 하나가 자기 문자 전체를 덮는다는 coverage 항목.

    원본 사전을 복사하고 source_spans(0 ~ 문구 길이) 하나를 붙인다. 원본 자체에는 손대지 않는다.
    readable_regroup 의 마지막 전체 검증과 _absorb_short_cues 가 이 모양에 의존한다.
    """
    return {**sources[index],
            'source_spans': [dict(source_index=index, char_start=0, char_end=len(sources[index]['text']))]}


# ---------------------------------------------------------------------------
# 홀로 남은 짧은 자막 붙이기
# ---------------------------------------------------------------------------

def _joined_cue(left, right, sources, keep_apart):
    """이웃한 두 자막을 합친 자막. 합치면 안 되면 None.

    막는 경우: 숫자 세기·분석 실패 묶음, 강한 경계, SHORT_CUE_MAX_GAP 이상 휴지, 8초·48자 초과, 읽기 속도 악화.

    호출: _absorb_short_cues
    입력: left·right - coverage 항목(둘 다 source_spans 를 가진다), keep_apart - 붙이지 않을 원본 번호 집합
    출력: {'start','end','text','source_spans'} (시각은 left 시작 ~ right 끝) 또는 None
    읽기 속도: 합친 자막의 cps 가 max(18, 왼쪽 cps, 오른쪽 cps) 를 넘으면 막는다.
              두 자막 중 더 빠른 쪽보다 빨라지지만 않으면 된다는 뜻이다.
    """
    # 두 자막의 span 을 원자처럼 다뤄 _cue 로 합친다. span 마다 자막 전체 시각을 주지만
    # _cue 는 첫 원자의 시작과 마지막 원자의 끝만 쓰므로 결과 시각은 left 시작 ~ right 끝이 된다.
    atoms = [dict(start=cue['start'], end=cue['end'], source=span['source_index'],
                  lo=span['char_start'], hi=span['char_end'])
             for cue in (left, right) for span in cue['source_spans']]
    # 보호된 원본이 한 조각이라도 끼어 있거나, 둘 사이를 0.35초 이상 쉬었으면 붙이지 않는다.
    if any(atom['source'] in keep_apart for atom in atoms) or right['start'] - left['end'] >= SHORT_CUE_MAX_GAP:
        return None
    # 재구성 자막에는 speaker_id 가 없어 원본에서 찾아 강한 경계를 판단한다.
    left_source = sources[left['source_spans'][-1]['source_index']]
    right_source = sources[right['source_spans'][0]['source_index']]
    if _hard_boundary({**left, 'speaker_id': left_source.get('speaker_id')},
                      {**right, 'speaker_id': right_source.get('speaker_id')}):
        return None
    # 합친 결과가 한도(8초·48자)와 읽기 속도를 지키는지 본다.
    joined = _cue(atoms, sources)
    measure = metrics(joined)
    if (measure['duration'] > MAX_SECONDS + TIME_TOLERANCE or measure['characters'] > MAX_CHARS
            or measure['cps'] > max(READING_CPS, metrics(left)['cps'], metrics(right)['cps'])):
        return None
    return joined


def _absorb_short_cues(sources, outputs, coverage, decisions, keep_apart):
    """짧은 자막을 앞이나 뒤 자막에 붙여 outputs·coverage(서로 1:1)를 고치고 decisions 에 남긴다.

    방향: 문장 끝을 넘지 않는 쪽을 먼저 고르고, 둘 다 같으면 더 가까운 쪽에 붙인다. 문장 끝을 넘는 쪽밖에 없어도
          휴지 없이 이어 말한 경우('…입니다. 자')에는 붙인다. 앞뒤로 쉬는 단독 발화는 _joined_cue 가 막아 그대로 남는다.

    호출: readable_regroup (묶음별 재구성이 모두 끝난 뒤 한 번)
    입력: outputs·coverage - 길이가 같은 목록(제자리에서 고친다), decisions - audit 결정 목록(뒤에 덧붙인다),
          keep_apart - 붙이지 않을 원본 번호 집합
    짧은 자막: 공백을 뺀 글자 수 10 이하 또는 표시 시간 1초 미만(ENGINEERING 5.3, 사용자 지시 2026-11-05).
    한계(ENGINEERING 5.3): 한 자막에 두 문장이 들어가는 경우가 조금 늘어난다. 사람이 영상과 함께 본 평가는 하지 않았다.
    주의: 붙인 뒤에는 합쳐진 자막부터 다시 본다. 합친 것이 여전히 짧으면 또 붙을 수 있다.
          붙일 곳이 없으면 다음 자막으로 넘어가므로 반복은 반드시 끝난다(붙일 때마다 목록이 하나 줄어든다).
    """
    index = 0
    while index < len(coverage):
        cue = coverage[index]
        # 짧지 않은 자막(10자 초과이면서 1초 이상)은 건너뛴다.
        if len(''.join(cue['text'].split())) > SHORT_CUE_CHARS and cue['end'] - cue['start'] >= SHORT_CUE_SECONDS:
            index += 1
            continue
        # 붙일 후보(앞·뒤)를 (문장 끝을 넘는가, 휴지 초, 합칠 쌍의 왼쪽 번호) 로 모은다.
        # 튜플 정렬이므로 문장 끝을 넘지 않는 쪽(False)이 먼저, 같으면 휴지가 짧은 쪽이 먼저다.
        #   앞에 붙이기: 앞 자막이 문장 부호로 끝났으면 문장 끝을 넘는 것이다.
        #   뒤에 붙이기: 이 자막이 문장 부호로 끝났으면 문장 끝을 넘는 것이다.
        options = []
        if index:
            options.append((bool(TERMINAL.search(coverage[index - 1]['text'])),
                            cue['start'] - coverage[index - 1]['end'], index - 1))
        if index + 1 < len(coverage):
            options.append((bool(TERMINAL.search(cue['text'])), coverage[index + 1]['start'] - cue['end'], index))
        # 좋은 순서대로 시도해 처음 합쳐지는 쪽을 채택한다. 둘 다 막히면(for-else) 그대로 두고 다음으로 간다.
        for _, _, first in sorted(options):
            pair = coverage[first:first + 2]
            joined = _joined_cue(*pair, sources, keep_apart)
            if joined:
                # 결정 기록에는 합쳐진 원본 번호를 나온 순서대로 중복 없이 넣는다.
                # outputs 와 coverage 의 같은 두 칸을 합친 자막 하나로 바꿔 1:1 을 유지한다.
                indices = list(dict.fromkeys(span['source_index'] for span in joined['source_spans']))
                decisions.append(_decision(indices, pair, [joined], True, 'isolated_short_cue', None))
                coverage[first:first + 2] = outputs[first:first + 2] = [joined]
                index = first
                break
        else:
            index += 1


# ---------------------------------------------------------------------------
# 원자·경계·동적 계획법
# ---------------------------------------------------------------------------

def _atoms(source, index):
    """원본 구간 하나를 실제 시각이 있는 원자 목록으로 나눈다. 믿을 단어 시각이 없으면 통째로 한 원자.

    원자: {'start','end': 초, 'text': 원문 조각, 'source': 원본 번호, 'lo','hi': 원문 안 문자 위치}
    시작·끝이 같은 점(point) 단어는 혼자 설 수 없으므로 정확한 문자를 이웃 원자에 붙인다
    (앞 원자와 가까우면 앞에, 아니면 다음 원자 앞에).

    호출: _repair_run (묶음의 원본마다)
    입력: source - 원본 {'start','end','text','words'?: [{'start','end','word'}]}, index - 그 원본 번호
    출력: 원자 목록(최소 1개). 원자들의 [lo, hi) 는 0 부터 문구 끝까지 빈틈없이 이어진다.
          첫 원자의 시작과 마지막 원자의 끝은 원본 구간의 시작·끝으로 맞춘다(바깥 발화 시각을 지키기 위해).
    통째로 한 원자가 되는 경우: 단어 시각이 없음 / 시각이 구간 밖이거나 역전 / 맨 뒤에 붙일 곳 없는 점 단어가 남음 /
          단어를 이은 문자열이 원문과 다름 / 원문에 바깥 공백이 있음.
    막는 결함: 길이 0 인 정렬 단어를 독립 분할점으로 쓰면 길이 0 자막이 생긴다. 시각을 비례 추정하지 않고
          이웃 실측 단위에 원문 그대로 붙인다(SEGMENTATION_REPAIR_20261026).
    """
    # ── 1. 점 단어를 이웃 단어에 붙여 '길이가 있는 단어' 목록(measured)을 만든다 ──
    # pending: 아직 붙일 곳을 찾지 못한 점 단어들, last: 앞 단어 끝 시각, valid: 단어 시각을 믿을 수 있는지
    measured, pending, last, valid = [], [], source['start'], True
    for word in source.get('words') or []:
        word_start, word_end = word['start'], word['end']
        # 시각이 유한하고, 구간 안에 있고, 뒤집히지 않았고, 앞 단어 끝 이후여야 한다. 아니면 단어 시각 전체를 버린다.
        if not (math.isfinite(word_start) and math.isfinite(word_end)
                and source['start'] <= word_start <= word_end <= source['end'] and word_start >= last):
            valid = False
            break
        last = word_end
        if word_start == word_end:
            # 점 단어: 앞 단어가 있고(대기 중인 점 단어는 없고) 1.2초 안쪽이면 앞 단어 뒤에 글자를 붙이고 끝 시각을 늘린다.
            if measured and not pending and word_start - measured[-1]['end'] < LONG_PAUSE:
                measured[-1]['word'] += word['word']
                measured[-1]['end'] = word_end
            # 맨 앞이거나 앞 단어와 멀면 대기시켰다가 다음에 오는 길이 있는 단어 앞에 붙인다.
            else:
                pending.append(word)
        else:
            # 길이 있는 단어: 대기 중인 점 단어가 있으면 글자를 앞에 붙이고 시작 시각을 첫 점 단어 시각으로 당긴다.
            item = dict(word)
            if pending:
                item['word'] = ''.join(point['word'] for point in pending) + item['word']
                item['start'] = pending[0]['start']
                pending = []
            measured.append(item)
    # ── 2. 어절 단위로 묶는다(sentence_segmentation.timed_units) ──
    # 단어 시각을 믿을 수 없거나 붙일 곳 없는 점 단어가 남았으면 words 를 비워 통째 한 단위가 되게 한다.
    aligned = {**source, 'words': measured if valid and not pending else []}
    text, units, modes = language.timed_units([aligned])
    # timed_units 는 바깥 공백을 지울 수 있다. 그것을 원문 수정으로 받아들이지 않는다.
    if modes != {'word'} or text != source['text']:
        return [dict(start=source['start'], end=source['end'], text=source['text'],
                     source=index, lo=0, hi=len(source['text']))]
    # ── 3. 단위를 원자로 바꾼다 ──
    # 각 원자의 문자 구간은 '앞 원자 끝 ~ 이 단위 끝'이다. 단위 사이 공백은 뒤 원자의 앞에 붙어 문자가 빠지지 않는다.
    result, lo = [], 0
    for unit in units:
        hi = unit['hi']
        result.append(dict(start=unit['start'], end=unit['end'], text=text[lo:hi],
                           source=index, lo=lo, hi=hi))
        lo = hi
    # 첫 단어 앞·마지막 단어 뒤의 여백을 원자에 포함시켜, 묶음의 바깥 시각이 원본 구간과 정확히 같게 한다.
    result[0]['start'] = source['start']
    result[-1]['end'] = source['end']
    return result


def _cue(atoms, sources):
    """원자 연속 구간을 자막 하나로 만든다. 같은 원본의 이어진 원자는 span 하나로 합친다.

    호출: _partition(후보 자막), _joined_cue(짧은 자막 붙이기)
    입력: atoms - 시간순 원자(최소 1개), sources - 원본 전체(문구를 span 으로 다시 잘라 오기 위해)
    출력: {'start': 첫 원자 시작(초), 'end': 마지막 원자 끝(초), 'text', 'source_spans'}
    문구: 각 span 이 가리키는 원문 조각을 공백 한 칸으로 잇는다. 그래서 서로 다른 원본 사이에만 새 공백이 생기고,
          같은 원본 안의 문자는 한 글자도 바뀌지 않는다(adaptive_segmentation 의 계약 2와 같은 규칙).
    """
    spans = []
    for atom in atoms:
        # 앞 span 과 같은 원본이고 문자 위치가 맞닿으면 끝만 늘린다. 아니면 새 span 을 연다.
        if spans and spans[-1]['source_index'] == atom['source'] and spans[-1]['char_end'] == atom['lo']:
            spans[-1]['char_end'] = atom['hi']
        else:
            spans.append(dict(source_index=atom['source'], char_start=atom['lo'], char_end=atom['hi']))
    text = ' '.join(sources[span['source_index']]['text'][span['char_start']:span['char_end']]
                    for span in spans)
    return dict(start=atoms[0]['start'], end=atoms[-1]['end'], text=text, source_spans=spans)


def _boundaries(atoms, analyzer):
    """이웃 원자 사이마다 경계 정보를 매긴다.

    cost(낮을수록 끊기 좋음, 경험값 — 검증: tests/test_readable_cues.py):
      종결(문장 부호·EF 어미) −5, 연결 어미(EC) −2,
      관형형(ETM)·관형사(MM)·관형격 조사(JKG) 뒤 +4, 다음이 의존 명사·보조 용언 +4,
      휴지 0.35초 이상 −2 / 0.15초 이상 −0.5, Kiwi 문장 끝과 종결이 겹치면 −1 더.
    protected: 끊지 않는다(숫자·서수·시각 표현, 관형 수식, 강조 부사, '하지 않다'류 부정).
    hard: 1.2초 이상 휴지. 이 경계를 넘는 자막은 만들지 않는다(protected 보다 우선).

    호출: _partition
    입력: atoms - 묶음의 원자 열(2개 이상), analyzer - 테스트용 Kiwi 대체물
    출력: 길이 len(atoms)−1 의 목록. boundaries[i] 는 원자 i 와 i+1 사이의 경계다.
          각 항목: {'cost': float, 'terminal': 문장이 끝나는 자리인가, 'protected': bool, 'hard': bool}
    Kiwi 품사 태그: EF 종결 어미, EC 연결 어미, ETM 관형형 전성 어미, MM 관형사, JKG 관형격 조사('의').
    왜 비용인가: 규칙 하나로 끊을 자리를 정하지 않고 여러 단서를 더해, _partition 이 묶음 전체에서 가장 나은 조합을 고르게 한다.
    계수의 영향: 음수 값을 키우면(−5 → −8 등) 그 단서가 있는 자리에서 더 자주 끊어 자막이 짧아지고 수가 늘며,
          양수 벌점을 줄이면 꾸밈말 뒤·의존 명사 앞에서 끊기는 자막이 늘어난다. 계수는 _cue_shape_cost 의 값(자막 하나 고정 1.5 등)과
          크기를 맞춰 정한 것이라 하나만 바꾸면 균형이 깨진다. 바꾸면 POLICY 이름도 바꾼다.
    """
    # ── 1. 원자 문구를 이어 분석용 문자열을 만들고, 원자마다 끝 문자 위치(ends)를 기록한다 ──
    # 서로 다른 원본 사이에는 공백 한 칸을 넣는다(_cue 가 문구를 만드는 규칙과 같다).
    text = ''
    ends = []
    for index, atom in enumerate(atoms):
        if index and atom['source'] != atoms[index - 1]['source']:
            text += ' '
        text += atom['text']
        ends.append(len(text))
    # ── 2. Kiwi 로 문장 끝 위치와 토큰을 얻는다(토큰을 끝 위치순으로 정렬해 이분 탐색한다) ──
    sentence_ends, tokens = _language(text, analyzer)
    tokens = sorted(tokens, key=lambda token: token.end)
    token_ends = [token.end for token in tokens]
    boundaries = []
    # ── 3. 이웃 원자 쌍마다 비용과 보호 여부를 매긴다 ──
    for index, left in enumerate(atoms[:-1]):
        right = atoms[index + 1]
        # 왼쪽 원자 끝 위치 이전에 끝나는 마지막 토큰을 찾고, 문장 부호·기호 토큰은 거슬러 올라가 건너뛴다.
        # tag: 왼쪽 원자의 '마지막 말'의 품사(없으면 빈 문자열).
        position = bisect.bisect_right(token_ends, ends[index]) - 1
        while position >= 0 and tokens[position].tag.startswith(PUNCTUATION_TAGS):
            position -= 1
        tag = tokens[position].tag if position >= 0 else ''
        # 문장이 끝나는 자리: 원문이 문장 부호로 끝나거나 마지막 말이 종결 어미다.
        terminal = bool(TERMINAL.search(left['text']) or tag.startswith('EF'))
        if terminal:
            score = -5.0
        elif tag.startswith('EC'):
            score = -2.0
        else:
            score = 0.0
        # 꾸미는 말(관형형·관형사·'~의') 바로 뒤는 꾸밈을 받는 말과 떨어지므로 끊기 나쁘다.
        if tag.startswith(('ETM', 'MM', 'JKG')):
            score += 4
        # 뒤 원자가 의존 명사·보조 용언으로 시작하면 앞말과 떨어지므로 끊기 나쁘다.
        if DEPENDENT.match(right['text'].strip()):
            score += 4
        # 실제로 쉰 자리는 끊기 좋다. gap 은 초 단위 휴지다.
        gap = right['start'] - left['end']
        if gap >= STRONG_PAUSE:
            score -= 2
        elif gap >= LIGHT_PAUSE:
            score -= .5
        # Kiwi 가 본 문장 끝과 위의 종결 판단이 같은 자리를 가리키면 더 확실한 문장 끝이다.
        if ends[index] in sentence_ends and terminal:
            score -= 1
        # 보호: 문자열 모양 규칙(숫자 세기·서수·시각 표현)부터 본다.
        protected = language.is_protected_pair(left['text'], right['text'])
        # 수식어와 '하지 않다'류 보조 부정은 꾸미는 말과 붙여 둔다.
        if tag.startswith(('MM', 'ETM')) or left['text'].strip() in INTENSIFIERS:
            protected = True
        # 예: "하지 | 않습니다", "할 수 | 없다" — 왼쪽이 '지'·'수'로 끝나고 오른쪽이 않·못하·있·없 으로 시작한다.
        if _NEGATION_LEFT.search(left['text']) and _NEGATION_RIGHT.match(right['text'].strip()):
            protected = True
        # 1.2초 이상 쉬었으면 보호보다 휴지가 우선한다: hard 로 표시하고 protected 는 끈다.
        hard = gap >= LONG_PAUSE
        boundaries.append(dict(cost=score, terminal=terminal, protected=protected and not hard, hard=hard))
    return boundaries


def _cue_shape_cost(text, chars, duration, cps):
    """자막 하나의 모양 비용(경험적 계수, 검증: tests/test_readable_cues.py). 낮을수록 좋다.

    1.5 + 0.1·(길이−4초)²          약 4초를 선호
    1초 미만 +12+8·(1−길이), 2초 미만 +2·(2−길이)   너무 짧은 자막 벌점
    2어절 이하이면서 12자 미만 +5   과분할 재발 방지
    +0.2·max(0, 12−글자) + max(0, (글자−36)/12)²   너무 적거나 많은 글자
    +3·max(0, (cps−12)/4)²          12자/초보다 빠르면 벌점
    8초·48자 초과 +20               단어 시각이 없어 쪼갤 수 없는 원본만 허용되는 경우
    덧셈 순서는 부동소수 결과를 유지하려고 원래 순서 그대로 둔다.

    호출: _partition (후보 자막마다)
    입력: text - 자막 문구, chars - 공백 포함 글자 수, duration - 길이(초), cps - 자/초
    기본값 1.5 는 자막마다 붙는 고정 비용이다. 그래서 자막 수가 늘수록 총비용이 커진다.
    한도 초과 벌점 +20 은 금지가 아니다: 쪼갤 수 없는 원자 하나짜리 자막은 한도를 넘어도 후보로 남아야 분할이 성립한다.
    계수의 영향: 고정 비용 1.5 를 키우면 자막 수를 줄이는(합치는) 쪽으로, 줄이면 잘게 나누는 쪽으로 기운다.
          짧은 자막 벌점(12·8·2·5)을 줄이면 1~2초짜리 짧은 자막이 다시 늘어난다(과분할 재발).
          ENGINEERING 8.7 R10: 이 계수들은 readable-cues-v3 결과를 정하는 값이라 이름 붙은 상수로 옮기지 않았다.
    """
    value = 1.5 + .1 * (duration - PREFERRED_SECONDS) ** 2
    # 짧은 자막 벌점: 1초 미만은 크게, 1~2초는 조금.
    if duration < 1:
        value += 12 + 8 * (1 - duration)
    elif duration < 2:
        value += 2 * (2 - duration)
    # 2어절 이하이면서 12자 미만: 과분할로 되돌아가는 모양이다.
    if len(text.split()) <= 2 and chars < 12:
        value += 5
    # 글자 수: 12자보다 적으면 모자란 글자마다 0.2, 36자를 넘으면 제곱으로 커진다(48자에서 +1).
    value += max(0, 12 - chars) * .2 + max(0, (chars - 36) / 12) ** 2
    # 읽기 속도: 12자/초를 넘는 만큼 제곱으로 커진다(16자/초에서 +3).
    value += max(0, (cps - PREFERRED_CPS) / 4) ** 2 * 3
    # 믿을 단어 시각이 없는 원본은 쪼갤 수 없는 원자다.
    if duration > MAX_SECONDS or chars > MAX_CHARS:
        value += 20
    return value


def _partition(atoms, sources, analyzer, reading_limit):
    """원자 열을 자막들로 나누는 최소 비용 분할(동적 계획법).

    cost[end] = 원자 0..end-1 을 자막들로 나눈 최소 비용, previous[end] = 마지막 자막의 시작 원자.
    자막 [begin, end) 후보는 다음이면 건너뛴다:
      안에 hard 경계가 있음 / 길이·글자 한도를 넘는데 안 경계가 모두 protected 는 아님 /
      바깥 경계(begin-1, end-1)가 protected / 읽기 속도가 reading_limit 초과
    비용 = 모양 비용 + 끝 경계 cost + 안에 들어간 종결 경계마다 +4(문장 두 개를 한 자막에 넣지 않게).
          +4 를 키우면 짧은 문장도 따로 자막이 되어 자막 수가 늘고, 줄이면 짧은 문장 여러 개가 한 자막에 모인다.
    실패: 가능한 분할이 없으면 ValueError (호출자가 원본을 유지한다).

    호출: _repair_run
    입력: atoms - 묶음의 원자 열(시간순, 1개 이상), reading_limit - 자막 하나의 cps 상한(자/초)
    출력: 자막 목록 [{'start','end','text','source_spans'}]. 원자를 빠짐없이 순서대로 한 번씩 쓴다.
    계산량 제한: 끝 위치마다 최대 MAX_CUE_ATOMS(128)개의 시작 위치만 본다. 묶음 자체도 1,200자 이하다.
    주의: 원자가 하나뿐이면 Kiwi 를 부르지 않고 그 원자를 자막 하나로 돌려준다(한도 검사도 하지 않는다.
          채택 여부는 _repair_run 의 품질 비교가 정한다).
    """
    if len(atoms) == 1:
        return [_cue(atoms, sources)]
    boundaries = _boundaries(atoms, analyzer)
    n = len(atoms)
    cost = [float('inf')] * (n + 1)
    previous = [None] * (n + 1)
    cost[0] = 0
    # ── 채우기: end 는 자막이 끝나는 원자 위치(미포함), begin 은 시작 위치. begin 을 뒤에서 앞으로 넓혀 간다 ──
    for end in range(1, n + 1):
        for begin in range(end - 1, max(-1, end - MAX_CUE_ATOMS - 1), -1):
            # inner: 이 자막 안에 들어가는 경계들(원자가 하나면 비어 있다)
            inner = boundaries[begin:end - 1]
            # 안에 1.2초 이상 휴지가 있다. 더 앞으로 넓혀도 계속 포함되므로 이 end 는 여기서 그만 본다(break).
            if end - begin > 1 and any(boundary['hard'] for boundary in inner):
                break
            cue = _cue(atoms[begin:end], sources)
            duration = cue['end'] - cue['start']
            chars = len(cue['text'])
            # 8초·48자를 넘는다. 넓힐수록 더 넘으므로 그만 본다(break).
            # 예외: 안 경계가 모두 protected 면(끊을 수 없는 구절) 한도를 넘어도 후보로 둔다. 원자 하나짜리도 그대로 둔다.
            if end - begin > 1 and (duration > MAX_SECONDS + TIME_TOLERANCE or chars > MAX_CHARS):
                if not all(boundary['protected'] for boundary in inner):
                    break
            # 이 자막의 앞이나 뒤 경계가 protected 면 거기서 끊을 수 없다. 이 시작 위치만 건너뛴다(continue).
            if begin and boundaries[begin - 1]['protected']:
                continue
            if end < n and boundaries[end - 1]['protected']:
                continue
            # begin 까지 나누는 방법이 아직 없으면 이어 붙일 수 없다.
            if not math.isfinite(cost[begin]):
                continue
            # 읽기 속도 상한을 넘는 자막은 만들지 않는다(더 넓히면 느려질 수 있으므로 break 가 아니라 continue).
            cps = chars / duration
            if cps > reading_limit:
                continue
            # 비용 = 모양 비용 + (묶음 끝이 아니면) 끝 경계 비용 + 안에 삼킨 문장 끝마다 4
            value = _cue_shape_cost(cue['text'], chars, duration, cps)
            if end < n:
                value += boundaries[end - 1]['cost']
            value += sum(4 for boundary in inner if boundary['terminal'])
            candidate = cost[begin] + value
            if candidate < cost[end]:
                cost[end] = candidate
                previous[end] = begin
    # 끝까지 닿는 분할이 하나도 없다: 보호 경계·읽기 속도·한도를 모두 지키는 나누기가 없다는 뜻이다.
    if previous[n] is None:
        raise ValueError('No protected timed partition')

    # ── 역추적 ──
    # 끝(n)에서 previous 를 따라 0 까지 거슬러 올라가며 자막 범위 [begin, end) 를 모으고, 뒤집어 시간순으로 만든다.
    ranges = []
    end = n
    while end:
        begin = previous[end]
        ranges.append((begin, end))
        end = begin
    return [_cue(atoms[begin:end], sources) for begin, end in reversed(ranges)]
