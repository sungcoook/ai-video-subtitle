"""
analysis_anchor.py - reference(water_STT) 방식의 목차 계획. 임베딩 창 비교로 주제 전환이 의심되는 지점을 고르고,
Qwen 이 그 근처에서 "구간 시작 발화"를 인용(anchor)하면 단어 시각에 맞춰 경계를 정한 뒤 구간별 제목·소제목·요약을 붙인다.

전체 흐름에서의 위치:
  analysis_topics.analyze
    → words_from_cues(인식 원본의 단어 시각, 없으면 자막 문구를 시간에 비례해 나눔)
    → window_signal(Harrier): 영상 길이별 창(30/60/90초)으로 이웃 창 유사도 → TextTiling depth 점수
    → plan_chapters(Qwen): 압축 텍스트 → Tier → 청크 → PLAN(anchor 인용) → 단어 시각 → LABEL(제목·소제목·요약)
                            → REFINE(T3 이음매) → REBALANCE(길이 균형)
    → snap_to_cues: anchor 시각을 가장 가까운 자막 시작으로 옮겨 소유 자막 목록을 만든다(경계는 항상 자막 사이).

  결과(chapters)는 analysis_topics 가 검증하고 analysis_service 가 analysis_runs.result 에 저장해 검토 화면의 목차에 나타난다
  (ENGINEERING 7.1).

용어:
  - 단어(Word): 인식 원본의 단어 하나와 초 단위 시작·끝. 이 파일의 모든 시각 계산의 바탕이다.
  - 압축 텍스트: 10초마다 '[HH:MM:SS] 텍스트' 한 줄로 줄인 전사. PLAN 의 입력이고 Tier 판정의 재료다.
  - Tier(T1~T3): 영상 길이·압축 텍스트 길이로 정한 등급. 권장 구간 수와 REFINE 실행 여부(T3 만)를 가른다.
  - 청크: 압축 텍스트를 프롬프트 하나에 들어가게 자른 시간 범위. PLAN 은 청크마다 한 번 요청한다.
  - anchor: 모델이 "이 발화에서 새 구간이 시작한다"고 전사에서 그대로 인용한 첫 6~10단어. 모델은 시각을 내지 않고,
            이 파일이 인용문을 단어 목록에서 찾아 그 단어의 시작 시각을 경계로 쓴다(모델이 시각을 지어내지 못하게 한다).
  - 창 신호(signal): Harrier 임베딩으로 만든 {'positions': [초], 'scores': [0..1]}. 점수가 높을수록 주제 전환이 의심된다.

핵심 원칙:
  1. 이 파일 안의 시각은 모두 초(float)다. 정수 ms 로 바뀌는 곳은 snap_to_cues 하나뿐이다(자막 줄의 start_ms·end_ms).
  2. 모델 응답은 언제나 JSON 스키마로 제한해 받는다. 내용이 이상하면 실패시키지 않고 규칙으로 메운다
     (못 찾은 anchor 는 균등 분할, 쓸 수 없는 제목은 원문 첫 문장).
  3. 입력은 자르지 않는 것이 기본이다. PLAN 은 청크를 더 나누고 LABEL 은 조각으로 나눠 읽는다.
     그래도 넘칠 때만 _Caller.ask 가 뒤를 잘라 보내고 그 횟수를 센다(truncated).
  4. 설정은 AnchorSettings 한 곳에 있고 모두 지문에 들어간다. 환경변수로 바꾸지 않는다.
  5. 취소: 모델 호출 직전마다 check() 를 부른다. check 가 던지는 예외는 잡지 않고 그대로 올린다.

reference 와 다른 점(로컬 Qwen3.5-4B 의 문맥 8,192토큰에 맞춘 것):
  - 청크 압축 텍스트 상한은 Tier 와 무관하게 5,000자다(reference T1 은 70,000자).
  - 임베딩 경계 후보를 PLAN 프롬프트에 넘긴다(reference 는 계산만 하고 넘기지 않았다. 사용자 확정).
  - 모든 LLM 응답은 JSON 스키마로 제한한다(자유 텍스트 파싱·온도 상향 재시도 없음).
  - 요청 전에 토큰 수를 재어 넘치면 청크·조각을 더 나눈다(자르기는 마지막 안전장치).
  - 구간 수가 바뀐 뒤에는 경계가 바뀐 구간만 다시 LABEL 한다(reference 는 전부 다시 요청).
  - REFINE 병합에 길이 한도를 둔다(reference 에는 없다. _refine 참고).
  - 영어(ko2en) 필드는 만들지 않는다(사용자 확정).

주요 공개 함수:
    words_from_cues    - 인식 원본(또는 자막 줄) → Word 목록
    window_signal      - Harrier 창 임베딩 → 주제 전환 신호
    plan_chapters      - PLAN → anchor 시각 → LABEL → REFINE → REBALANCE → 다시 LABEL (모델 호출은 모두 여기서 일어난다)
    snap_to_cues       - 초 단위 구간 → 자막 줄 소유 목록을 가진 chapters
    settings_fingerprint, fallback_title - analysis_topics 가 지문·대체 제목에 쓴다
    find_anchor, apply_anchors, split_chunks 등 나머지 - plan_chapters 의 부품이며 tests/test_analysis_topics.py 가 직접 부른다

의존:
    analysis_validation - fail (snap_to_cues 의 NO_TEXT)
    summary_style       - tidy(구간 요약 문체 보정), clip_sentences(문장 단위 길이 자르기)
    difflib(표준 라이브러리) - anchor 퍼지 매칭(rapidfuzz 를 추가하지 않는다)
  이 파일을 쓰는 모듈: analysis_topics(유일한 제품 호출처), tests/test_analysis_topics.py,
    tests/run_pipeline_timing.py(_Caller.ask 를 감싸 PLAN·LABEL 요청 시간을 잰다)
"""
# 표준 라이브러리만 쓴다(설치 없이 오프라인에서 돈다).
from collections import namedtuple         # Word(단어·시작·끝) 가벼운 불변 레코드
from dataclasses import asdict, dataclass  # AnchorSettings(frozen)와 지문용 사전 변환
import difflib                             # anchor 인용문 퍼지 매칭(SequenceMatcher)
import hashlib                             # 설정 지문 SHA256
import json                                # 설정 지문 재료 직렬화
import re                                  # 비교용 정규화, 대체 제목의 문장 나누기, '구간 N' 제목 판별
import statistics                          # REFINE 병합 한도·REBALANCE 의 평균 구간 길이

from .analysis_validation import fail                # 오류 코드가 붙은 409(snap_to_cues 의 NO_TEXT)
from .summary_style import clip_sentences, tidy      # 구간 요약 문체 보정, 문장 단위 길이 자르기

Word = namedtuple('Word', 'word start end')   # 단어 하나와 초 단위 시작·끝


@dataclass(frozen=True)
class AnchorSettings:
    """목차 계획 설정. 모든 필드가 fingerprint 에 들어가 바꾸면 기존 목차가 '갱신 필요'가 된다.
    값의 출처는 reference segment_planner.py·strategy.py·word_lookup.py 상수다(docs/REFERENCE_PIPELINE_ANALYSIS_20261101).

    호출: analysis_topics.SETTINGS 가 기본값으로 하나 만든다. 테스트는 model.anchor_settings 로 다른 값을 끼운다.
    단위: *_sec 는 초, *_chars 는 글자 수, *_ratio 는 구간 평균 길이에 곱하는 배수다.
    주의: frozen 이라 실행 중에 바꿀 수 없다. 환경변수로도 바꾸지 않는다(ENGINEERING 7.1).
          아래 줄 끝 주석이 없는 필드의 뜻:
            max_chunks             - 글자 상한만으로 나눌 때의 청크 수 상한(문맥에 안 드는 청크는 이 수를 넘어 더 나눈다)
            fuzzy_threshold        - anchor 를 찾았다고 보는 최소 유사도(difflib ratio, 0..1)
            rebalance_min_abs_sec  - 긴 구간으로 보려면 넘어야 하는 절대 길이(15분). REFINE 병합 한도에도 쓴다
            rebalance_max_iter     - REBALANCE 반복 횟수 상한(병합 또는 분할 한 번이 1회)
            rebalance_min_gap_sec  - 긴 구간을 나눌 때 양끝에서 떨어져야 하는 최소 거리
            title_chars            - 제목을 잘라 두는 글자 상한(지시는 20자, 스키마는 60자. 저장 검증 80자보다 작다)
    """
    compress_step_sec: int = 10        # 압축 텍스트 한 줄의 길이
    chunk_chars: int = 5000            # 청크 압축 텍스트 상한(reference T2/T3 값. T1 70,000자는 문맥에 안 들어간다)
    max_chunks: int = 12
    min_chunk_gap_sec: float = 180.0   # 청크 경계 사이 최소 간격
    candidates_per_chunk: int = 8      # PLAN 프롬프트에 넘기는 임베딩 경계 후보 수
    min_boundary_gap_sec: float = 30.0 # 이보다 가까운 경계는 버린다
    tier_t1_sec: int = 600             # 10분 미만 T1, 30분 미만 T2, 그 외 T3
    tier_t2_sec: int = 1800
    tier_t1_chars: int = 4000          # 압축 텍스트 길이로 등급을 올리는 기준
    tier_t2_chars: int = 12000
    window_step_sec: int = 15          # 임베딩 창 간격(창 크기는 영상 길이로 30/60/90초)
    anchor_words: int = 8              # anchor 매칭 창 단어 수(±2)
    fuzzy_threshold: float = .80
    refine_seam_sec: float = 60.0      # 청크 경계 ±이 범위의 이음매만 REFINE
    rebalance_min_ratio: float = .5    # 평균 × 이 값 미만이면 짧은 구간 → 병합
    rebalance_max_ratio: float = 1.8   # 평균 × 이 값 초과이고 min_abs 초과면 긴 구간 → 분할
    rebalance_min_abs_sec: float = 900.0
    rebalance_max_iter: int = 3
    rebalance_min_gap_sec: float = 120.0
    title_chars: int = 50
    summary_chars: int = 150           # 구간 요약 글자 상한. 넘으면 문장 단위로 줄인다(2026-11-17 사용자 보고: 길고 중간에서 끊김)


def settings_fingerprint(settings):
    """AnchorSettings 전체의 SHA256(16진수 64자).

    호출: analysis_topics.fingerprint (목차 설정 지문의 재료 넷 중 하나)
    왜: 필드 이름순으로 정렬한 JSON 을 해시하므로, 어느 값이든 바뀌면 지문이 달라져 기존 목차가 '갱신 필요'가 된다.
    """
    return hashlib.sha256(json.dumps(asdict(settings), sort_keys=True).encode()).hexdigest()


# ---------------------------------------------------------------------------
# 단어와 텍스트
# ---------------------------------------------------------------------------

def words_from_cues(cues):
    """인식 원본 [{start, end, text, words?}] → Word 목록. words 가 없는 줄은 어절을 시간에 비례해 나눈다.

    호출: analysis_topics.analyze
    입력: cues - 시각은 초(float). revision 0 이면 인식 원본(단어 시각 있음), 아니면 저장 자막 줄(words 없음)이다.
    출력: 시작 시각순 Word 목록. 뒤의 모든 함수는 이 정렬을 전제로 한다(범위 검색, 다음 단어 찾기).
    왜 균등 분할: 사용자가 고친 줄에는 단어 시각이 없다. 줄 길이를 어절 수로 똑같이 나눠도 경계는 마지막에
                  자막 시작으로 옮겨지므로(snap_to_cues) 줄 안의 오차는 결과에 남지 않는다.
    """
    words = []
    for cue in cues:
        # 단어 시각이 있는 줄: 인식기가 준 시각을 그대로 쓴다.
        if cue.get('words'):
            words.extend(Word(str(w['word']), float(w['start']), float(w['end'])) for w in cue['words'])
            continue
        # 단어 시각이 없는 줄: 공백으로 나눈 어절 k 번째에 [start + k*step, start + (k+1)*step] 을 준다.
        # 빈 줄은 tokens 가 비어 아무것도 더하지 않는다(max(…, 1) 은 0 나누기만 막는다).
        tokens = str(cue['text']).split()
        start, end = float(cue['start']), float(cue['end'])
        step = (end - start) / max(len(tokens), 1)
        words.extend(Word(token, start + k * step, start + (k + 1) * step) for k, token in enumerate(tokens))
    return sorted(words, key=lambda w: w.start)


def join_words(words):
    """단어가 공백으로 시작하면(영어) 그대로, 아니면(한국어 형태소) 사이에 공백을 넣어 잇는다.

    입력: Word 목록. 출력: 양끝 공백을 뗀 문자열 하나.
    왜: 단어는 ' word' 처럼 앞 공백을 달고 오기도 하고 공백 없이 오기도 한다. 공백이 겹치거나 빠지면
        anchor 인용문과 프롬프트 글자 수가 달라지므로 한 곳에서 같은 규칙으로 잇는다.
    """
    text = ''
    for word in words:
        # 첫 단어이거나 이미 한쪽에 공백이 있으면 그대로 붙이고, 아니면 공백 하나를 끼운다.
        text += word.word if (not text or word.word.startswith(' ') or text.endswith(' ')) else ' ' + word.word
    return text.strip()


def text_range(words, start, end):
    """[start, end) 와 겹치는 단어의 텍스트(경계에 걸친 단어는 양쪽에 들어간다).

    입력: start·end 는 초. 출력: join_words 로 이은 문자열(겹치는 단어가 없으면 빈 문자열).
    주의: '겹침'이 기준이라 경계 시각을 품은 단어는 앞 범위와 뒤 범위 양쪽 텍스트에 한 번씩 나온다.
          전사를 빠뜨리지 않는 쪽을 택한 것이다(중복 한 단어 < 누락 한 단어).
    """
    return join_words([w for w in words if w.start < end and w.end > start])


def hhmmss(sec):
    """초 → 'HH:MM:SS'(소수점 아래 버림, 음수는 0). 예: 3725.9 → '01:02:05'.

    프롬프트에 넣는 시각 표기다. 모델은 이 표기를 읽기만 하고 출력하지는 않는다(경계는 anchor 로 받는다).
    """
    t = int(max(0.0, sec))
    return f'{t // 3600:02d}:{(t % 3600) // 60:02d}:{t % 60:02d}'


def compress_text(words, start, end, step):
    """step 초마다 '[HH:MM:SS] 텍스트' 한 줄. PLAN 입력과 Tier 판정에 쓴다.

    입력: start·end·step 은 초(step 은 AnchorSettings.compress_step_sec = 10).
    출력: 줄바꿈으로 이은 문자열. 말이 없는 10초 칸은 줄을 만들지 않는다.
    예: '[00:00:00] 안녕하세요 오늘은 …\n[00:00:10] 먼저 안전모부터 …'
    주의: 줄 머리 시각은 칸의 시작이지 첫 단어의 시작이 아니다. 칸 경계에 걸친 단어는 두 줄에 다 나온다(text_range).
          이 글자 수(len)가 Tier 판정과 청크 상한 비교의 단위다.
    """
    lines, t = [], start
    while t < end:
        text = text_range(words, t, min(t + step, end))
        if text:
            lines.append(f'[{hhmmss(t)}] {text}')
        t += step
    return '\n'.join(lines)


# ---------------------------------------------------------------------------
# Tier 와 구간 수 범위 (reference strategy.py)
# ---------------------------------------------------------------------------

def select_tier(duration, text_len, settings):
    """영상 길이와 압축 텍스트 길이 중 더 높은 등급. T3 만 REFINE 을 한다.

    입력: duration - 초, text_len - 영상 전체 압축 텍스트의 글자 수.
    출력: 1·2·3 (T1·T2·T3).
    기준(AnchorSettings): 길이 10분 미만 T1 / 30분 미만 T2 / 그 외 T3, 글자 4,000 미만 T1 / 12,000 미만 T2 / 그 외 T3.
    왜 둘 중 큰 쪽: 짧지만 말이 빽빽한 영상은 길이로만 보면 T1 이지만 주제가 많다. 글자 수가 그것을 잡는다.
    """
    by_time = 1 if duration < settings.tier_t1_sec else 2 if duration < settings.tier_t2_sec else 3
    by_text = 1 if text_len < settings.tier_t1_chars else 2 if text_len < settings.tier_t2_chars else 3
    return max(by_time, by_text)


def target_range(tier, chunk_sec):
    """청크 하나에 권장하는 구간 수 (min, max).

    입력: chunk_sec - 그 청크의 길이(초). 출력: PLAN 프롬프트의 {target_min}~{target_max} 이고,
          max 는 plan_schema 의 maxItems 가 되어 모델이 그보다 많은 anchor 를 낼 수 없다.
    규칙(reference strategy.py):
      - T1(영상 전체가 한두 청크): 5분에 하나를 아래로(최소 2), 3분에 하나를 위로(최대 6, 그러나 min+1 이상).
        예: 9분 청크 → (2, 3), 20분 청크 → (4, 6).
        단, 기본 설정에서 T1 은 영상이 10분(tier_t1_sec) 미만일 때만 나오므로 청크도 10분 미만이고, 실제 값은
        언제나 (2, 3)이다. 20분 예와 상한 6 은 tier_t1_sec 를 늘린 설정에서만 닿는 reference 식의 범위다.
      - T2·T3(청크가 여럿): 청크 길이 5분 미만 (1, 1), 10분 미만 (1, 2), 그 외 (2, 3).
        청크마다 조금씩만 나누고 합계로 영상 전체 구간 수를 만든다.
    왜: PLAN 은 청크 하나씩만 보고 구간을 나눈다. 청크 길이에 맞춘 범위를 주어야 청크별 구간 수의 합이 영상 길이에
        비례하고, 상한을 스키마(maxItems)로 강제해 한 청크가 지나치게 잘게 나뉘는 것을 막는다.
    """
    minutes = chunk_sec / 60
    if tier == 1:
        low = max(2, round(minutes / 5))
        return low, max(low + 1, min(6, round(minutes / 3)))
    return (1, 1) if minutes < 5 else (1, 2) if minutes < 10 else (2, 3)


# ---------------------------------------------------------------------------
# 임베딩 창 신호 (reference boundary_detector.py)
# ---------------------------------------------------------------------------

def window_size(duration):
    """임베딩 창 하나의 길이(초): 30분 미만 30, 2시간 미만 60, 그 외 90 (ENGINEERING 7.1 2번).

    왜 길이별: 긴 영상은 주제 하나가 길어서 창이 짧으면 문장 단위 잡음이 신호를 덮는다.
    주의: 이 세 값과 두 기준(1800·7200초)은 AnchorSettings 에 없어 지문에 들어가지 않는다(바꾸면 PIPELINE_V2 를 올려야 한다).
    """
    return 30 if duration < 1800 else 60 if duration < 7200 else 90


def _depth_scores(sims):
    """TextTiling depth: 좌우로 처음 만나는 극대값까지의 깊이 합을 0..1 로 정규화.

    입력: sims - 이웃 창 유사도 목록(시간순, 값이 낮을수록 두 창의 내용이 다르다).
    출력: 같은 길이의 점수 목록. 1 에 가까울수록 "주변보다 유사도가 깊게 꺼진 골짜기" 즉 주제 전환 의심 지점이다.
    왜 유사도 그대로 쓰지 않나: 영상마다 유사도 수준이 달라 절대값으로는 비교할 수 없다. 양옆 봉우리에서 얼마나
        내려왔는지(깊이)를 보면 전체적으로 비슷한 강의에서도 상대적으로 꺼진 곳을 찾는다.
    """
    n = len(sims)
    depth = []
    for i in range(n):
        left = right = sims[i]
        # 왼쪽으로 가며 최고값을 올린다. 극대(왼쪽 이웃보다 크고 오른쪽 이웃 이상)를 만나면 그 봉우리에서 멈춘다.
        for j in range(i - 1, -1, -1):
            left = max(left, sims[j])
            if j > 0 and sims[j] > sims[j - 1] and sims[j] >= sims[min(j + 1, n - 1)]:
                break
        # 오른쪽도 같은 방법으로 첫 봉우리까지 본다.
        for j in range(i + 1, n):
            right = max(right, sims[j])
            if j < n - 1 and sims[j] > sims[j + 1] and sims[j] >= sims[j - 1]:
                break
        # 깊이 = (왼쪽 봉우리 - 골) + (오른쪽 봉우리 - 골). 골이 아니면 0 에 가깝다.
        depth.append((left - sims[i]) + (right - sims[i]))
    # 영상 안에서 최소 0, 최대 1 이 되게 맞춘다. 모든 깊이가 같으면(평평한 신호) 전부 0 이다.
    low, high = min(depth), max(depth)
    return [(d - low) / (high - low) if high > low else 0.0 for d in depth]


def window_signal(words, duration, embedding, check, settings):
    """이웃 창의 의미 차이 신호 {'positions': [초], 'scores': [0..1]}. 단어 10개 이하이거나 60초 미만이면 None.

    호출: analysis_topics.analyze (Qwen 을 내린 상태에서 부르고, 끝나면 호출한 쪽이 embedding 을 닫는다)
    입력: words - 시간순 Word 목록, duration - 초, embedding - encode(texts, check) 를 가진 임베딩기(HarrierEmbedding),
          check - 취소 확인 콜백.
    출력: positions[i] 는 i 번째 창과 i+1 번째 창이 맞닿는 지점의 시각(초, 소수 둘째 자리), scores[i] 는 그 지점의 depth 점수.
          JSON 으로 그대로 체크포인트에 저장된다(analysis_topics 가 키 집합을 검사한다).
    왜: 모델에게 전사 전체에서 전환점을 찾게 하면 놓치거나 고르게 나누려 든다. 임베딩으로 의심 지점을 먼저 좁혀
        PLAN 프롬프트의 후보 시각, 청크 나누기, REBALANCE 분할 위치에 쓴다.
    주의: None 은 "신호 없음"이라는 정상 결과다. 뒤 단계는 후보 없이(중간점 분할로) 그대로 돈다.
    """
    # 너무 짧은 입력은 창이 한두 개뿐이라 신호가 의미 없다.
    if len(words) <= 10 or duration < 60:
        return None
    # 1) 창 만들기: 길이 size 초의 창을 step(15)초씩 밀어 겹치게 만든다. 마지막 창은 영상 끝에서 잘린다.
    size, step = window_size(duration), settings.window_step_sec
    windows = []
    start = 0.0
    while start < duration:
        end = min(start + size, duration)
        windows.append((start, end, text_range(words, start, end)))
        if end >= duration:
            break
        start += step
    if len(windows) < 2:
        return None
    # 2) 임베딩: 말이 없는 창은 빈 문자열 대신 공백 한 칸을 넣어 토크나이저가 빈 입력을 받지 않게 한다.
    vectors = embedding.encode([text or ' ' for _, _, text in windows], check)
    # 3) 이웃 창 유사도: 벡터가 L2 정규화돼 있으므로 내적이 곧 코사인 유사도다.
    sims = [sum(a * b for a, b in zip(vectors[i], vectors[i + 1])) for i in range(len(vectors) - 1)]
    # 4) 지점 시각: 앞 창의 끝과 뒤 창의 시작의 중간(두 창이 겹치는 부분의 가운데)이다.
    positions = [round((windows[i][1] + windows[i + 1][0]) / 2, 2) for i in range(len(windows) - 1)]
    return dict(positions=positions, scores=_depth_scores(sims))


def _candidates(signal, start, end, n):
    """범위 안에서 점수가 높은 후보 시각 n개(시간순).

    입력: start·end - 청크 범위(초, 양끝 포함), n - AnchorSettings.candidates_per_chunk(8).
    출력: 초 목록. PLAN 프롬프트의 '[임베딩 경계 후보]' 칸에 HH:MM:SS 로 들어간다. 신호가 없으면 빈 목록('(없음)').
    """
    if not signal:
        return []
    rows = [(p, s) for p, s in zip(signal['positions'], signal['scores']) if start <= p <= end]
    # 점수 내림차순으로 n개를 고른 뒤, 모델이 읽기 쉽게 시간순으로 되돌린다.
    rows.sort(key=lambda row: -row[1])
    return sorted(p for p, _ in rows[:n])


def _best_boundary_within(signal, start, end, existing, min_gap):
    """범위 안에서 신호가 가장 센 경계(양끝·기존 경계와 min_gap 이상). 신호가 없으면 중간점.

    호출: split_chunks(청크 나누기, min_gap 180초), _rebalance(긴 구간 나누기, min_gap 120초)
    입력: start·end·min_gap 은 초, existing - 이미 있는 경계 시각 목록.
    출력: 경계 시각(초) 또는 None(범위가 min_gap 의 두 배보다 짧거나, 조건에 맞는 자리가 없어 더 나눌 수 없음).
    주의: positions 는 영상 전체의 것이라 범위 밖 지점도 순서에 들어 있지만, 양끝 거리 조건이 걸러 낸다.
    """
    # 양쪽에 min_gap 씩 남길 수 없으면 나누지 않는다.
    if end - start < min_gap * 2:
        return None
    # 점수가 높은 지점부터 보며 처음으로 거리 조건을 모두 채우는 곳을 고른다.
    order = sorted(zip(signal['positions'], signal['scores']), key=lambda row: -row[1]) if signal else []
    for pos, _ in order:
        if pos - start >= min_gap and end - pos >= min_gap and all(abs(pos - b) >= min_gap for b in existing):
            return pos
    # 신호가 없거나 맞는 지점이 없으면 한가운데를 쓴다(기존 경계와 너무 가까우면 포기).
    mid = (start + end) / 2
    return mid if all(abs(mid - b) >= min_gap for b in existing) else None


def split_chunks(words, duration, compressed, signal, settings, fits=None):
    """압축 텍스트가 상한을 넘는 청크를 신호가 센 곳에서 둘로 나누기를 반복한다(reference _split_into_chunks).

    호출: plan_chapters
    입력: compressed - 영상 전체 압축 텍스트(글자 수만 본다), signal - window_signal 결과(None 가능).
    출력: 시간순 청크 목록 [{'start': 초, 'end': 초, 'text': 압축 텍스트, 'candidates': [초]}].
          청크들은 [0, duration] 을 빈틈·겹침 없이 덮는다. 나눌 필요가 없으면 청크 하나다.
    fits(chunk) - 그 청크의 PLAN 프롬프트가 문맥에 드는가. 주면 max_chunks 에 닿은 뒤에도 안 드는 청크를 더 나눈다.
    왜 청크로 나누나: Qwen 문맥은 8,192토큰이고 그중 출력·여유를 뺀 약 6,400토큰에 PLAN 프롬프트 전체가 들어가야 한다.
        긴 영상의 압축 텍스트를 한 번에 넣을 수 없으므로 시간 범위로 나눠 청크마다 PLAN 을 따로 요청한다.
        나누는 자리를 신호가 센 곳(주제 전환 의심 지점)으로 골라 청크 경계가 주제 한가운데를 끊는 일을 줄인다.
    더 못 나누는 경우: 범위가 min_chunk_gap_sec × 2(기본 360초)보다 짧거나, 고를 자리가 기존 경계와 180초 안쪽뿐이면
        _best_boundary_within 이 None 을 주고 나누기를 멈춘다.
    막는 결함: 4시간 영상은 청크 12개면 하나가 약 9,400자라 프롬프트가 넘쳐 뒤가 잘렸고, 그 부분은 목차를 나눌 때 보이지 않았다.
        문맥에 드는 영상은 이 단계가 아무것도 하지 않아 결과가 같다.
    """
    # 1) 글자 상한 기준 나누기: 상한(5,000자)을 넘는 청크 중 가장 긴 것을 골라 신호가 센 곳에서 둘로 나눈다.
    #    청크 수가 max_chunks(12)에 닿거나, 넘는 청크가 없거나, 나눌 자리가 없으면 멈춘다.
    bounds = []
    while len(compressed) > settings.chunk_chars and len(bounds) + 1 < settings.max_chunks:
        points = [0.0] + sorted(bounds) + [duration]
        sizes = [(len(compress_text(words, s, e, settings.compress_step_sec)), s, e)
                 for s, e in zip(points, points[1:])]
        oversized = [row for row in sizes if row[0] > settings.chunk_chars]
        if not oversized:
            break
        _, s, e = max(oversized)
        new = _best_boundary_within(signal, s, e, bounds, settings.min_chunk_gap_sec)
        if new is None:
            break
        bounds.append(new)

    def chunk(s, e):
        """[s, e] 범위의 청크 dict 하나(압축 텍스트와 그 범위의 후보 시각)."""
        return dict(start=s, end=e, text=compress_text(words, s, e, settings.compress_step_sec),
                    candidates=_candidates(signal, s, e, settings.candidates_per_chunk))

    # 2) 문맥 기준 나누기: 글자 수가 아니라 실제 토큰 수(fits)로 다시 본다. 안 드는 청크 중 시간이 가장 긴 것을
    #    같은 방법으로 나눈다. 여기서는 max_chunks 를 보지 않는다(자르는 것보다 요청이 늘어나는 편이 낫다).
    while fits:
        points = [0.0] + sorted(bounds) + [duration]
        over = [(s, e) for s, e in zip(points, points[1:]) if not fits(chunk(s, e))]
        if not over:
            break
        s, e = max(over, key=lambda row: row[1] - row[0])
        new = _best_boundary_within(signal, s, e, bounds, settings.min_chunk_gap_sec)
        if new is None:
            break   # 더 못 나누면(360초 미만 등, 위 docstring) _Caller.ask 의 안전장치(자르기)에 맡긴다
        bounds.append(new)
    # 3) 경계를 시간순으로 놓고 이웃한 두 점마다 청크 하나를 만든다.
    points = [0.0] + sorted(bounds) + [duration]
    return [chunk(s, e) for s, e in zip(points, points[1:])]


# ---------------------------------------------------------------------------
# anchor → 단어 시각 (reference word_lookup.py)
# ---------------------------------------------------------------------------

# 글자·숫자·밑줄(\w, 한글 포함)이 아닌 것의 연속과 일치한다: 공백, 문장부호, 따옴표 등.
# 예: '작업 전에는, 안전모와…' → '작업전에는안전모와'. '가-힣' 은 \w 에 이미 들어 있어 결과를 바꾸지 않는다.
_NORMALIZE = re.compile(r'[^\w가-힣]+')


def normalize(text):
    """비교용 정규화: 공백·문장부호를 모두 지운 문자열(None 은 빈 문자열).

    왜: 모델은 인용하면서 띄어쓰기·쉼표를 조금씩 바꾼다. 글자만 남겨 비교해야 그런 차이로 anchor 를 놓치지 않는다.
    """
    return _NORMALIZE.sub('', text or '')


def find_anchor(anchor, words, start_idx, settings, end_idx=None):
    """anchor 문장을 words[start_idx:end_idx] 에서 6~10 단어 창으로 퍼지 매칭. (단어 번호, 유사도) 또는 (None, 최고 유사도).

    호출: apply_anchors(PLAN 의 anchor), _refine(REFINE 의 new_anchor_text)
    입력: anchor - 모델이 인용한 문자열, start_idx·end_idx - 찾을 단어 번호 범위(끝 제외, None 이면 목록 끝까지).
    출력: 유사도가 fuzzy_threshold(.80) 이상이면 (가장 잘 맞는 창의 첫 단어 번호, 유사도), 아니면 (None, 최고 유사도).
          인용이 4글자 미만이거나 범위가 비면 (None, 0.0).
    방법: 단어 번호 i 마다 길이 6~10단어(anchor_words ± 2) 창을 만들어 정규화한 글자열끼리 difflib 유사도를 잰다.
          창 길이를 바꿔 보는 이유는 모델이 센 "단어"와 인식기가 나눈 단어의 수가 다르기 때문이다.
    end_idx 가 막는 결함: 반복이 많은 강의에서 뒤 청크의 같은 말이 더 잘 맞으면 경계가 청크 끝으로 몰려
    그 청크의 나머지 목차가 사라졌다.
    주의: 단어 수 × 창 5개만큼 비교한다. real_quick_ratio·quick_ratio(유사도의 상한)로 가망 없는 창을 먼저 버려 시간을 줄인다.
    """
    # 창(최대 anchor_words+2 단어)보다 긴 인용은 앞 단어만 비교한다. 통째로 비교하면 긴 인용은 유사도가 기준에 못 미쳐 놓친다.
    target = normalize(''.join(anchor.split()[:settings.anchor_words + 2]))
    limit = len(words) if end_idx is None else min(end_idx, len(words))
    # 4글자 미만 인용은 어디에나 맞아 경계로 쓸 수 없다.
    if len(target) < 4 or start_idx >= limit:
        return None, 0.0
    best_idx, best = None, 0.0
    for i in range(start_idx, limit):
        # 창 길이 6·7·8·9·10 단어(anchor_words 8 기준). 아래 max(3, …) 은 anchor_words 를 작게 준 설정을 위한 하한이다.
        for size in range(max(3, settings.anchor_words - 2), settings.anchor_words + 3):
            # 끝에 단어가 모자라도 남은 단어만으로 한 번은 비교한다(reference 는 건너뛰어 마지막 구간 anchor 를 놓쳤다)
            end = min(i + size, limit)
            candidate = normalize(''.join(w.word for w in words[i:end]))
            if not candidate:
                continue
            matcher = difflib.SequenceMatcher(None, target, candidate)
            # 두 quick 값은 실제 ratio 보다 작지 않다. 지금 최고를 넘을 수 없는 창은 비싼 ratio() 를 건너뛴다.
            if matcher.real_quick_ratio() <= best or matcher.quick_ratio() <= best:
                continue
            ratio = matcher.ratio()
            if ratio > best:
                best_idx, best = i, ratio
                # 사실상 같은 글자열이면 더 볼 필요가 없다(같은 말이 뒤에 또 나와도 앞의 것을 쓴다).
                if ratio >= .99:
                    return best_idx, best
            # 창이 범위 끝에 닿았으면 더 긴 창도 같은 단어들이라 이 i 는 끝낸다.
            if end == limit:
                break
    return (best_idx if best >= settings.fuzzy_threshold else None), best


def snap_next(sec, words):
    """sec 이상에서 시작하는 첫 단어의 시작(없으면 마지막 끝).

    입력·출력 모두 초. words 는 시간순이고 비어 있지 않아야 한다(plan_chapters 가 빈 목록을 먼저 걸러 낸다).
    왜: 균등 분할로 메운 시각은 단어 한가운데일 수 있다. 경계를 단어 시작으로 옮겨 단어가 두 구간에 걸치는 일을 줄인다.
    """
    return next((w.start for w in words if w.start >= sec), words[-1].end)


def apply_anchors(anchors, words, range_start, range_end, settings, stats=None):
    """청크 안 anchor 목록 → 경계 시각 목록. 첫 anchor 는 청크 시작에 고정, 실패한 anchor 는 이웃 사이 균등 분할.

    호출: resolve_boundaries (청크마다 한 번)
    입력: anchors - 그 청크에서 모델이 인용한 문자열들(시간순이라고 지시했다), range_start·range_end - 청크 범위(초).
    출력: anchors 와 같은 길이의 구간 시작 시각 목록(초). 모두 [range_start, range_end] 안이다.
    왜 첫 anchor 고정: 프롬프트가 "첫 구간의 anchor 는 처리 범위의 첫 발화"라고 정했다. 찾을 필요가 없고,
        청크 시작이 곧 구간 시작이어야 청크 사이에 빈틈이 생기지 않는다.
    왜 균등 분할: 모델이 구간을 n개로 보았다는 판단은 살리고, 위치만 모를 때 가장 치우치지 않은 자리에 둔다.
    stats: 주면 {'searched': 찾아본 anchor 수(첫 anchor 제외), 'found': 실제로 찾은 수}에 더한다(매칭률 진단).
    """
    starts = [range_start]
    # 찾을 범위를 이 청크의 단어로 좁힌다(.01초는 반올림된 청크 시작과 단어 시작의 오차 여유).
    search_from = next((i for i, w in enumerate(words) if w.start >= range_start - .01), len(words))
    search_end = next((i for i, w in enumerate(words) if w.start >= range_end), len(words))
    # 1) 둘째 anchor 부터 차례로 찾는다. 찾으면 다음 anchor 는 그 뒤에서만 찾아 순서가 뒤집히지 않게 한다.
    #    못 찾으면 None 을 두고, 찾기 시작 위치는 그대로 둔다.
    for anchor in anchors[1:]:
        index, _ = find_anchor(anchor, words, search_from, settings, search_end)
        if stats is not None:
            stats['searched'] += 1
            stats['found'] += index is not None
        if index is None:
            starts.append(None)
            continue
        search_from = index + 1
        starts.append(words[index].start)
    # 2) 실패 자리 채우기: 앞뒤 성공 지점 사이를 균등 분할
    #    왼쪽은 바로 앞 값(이미 채워졌다), 오른쪽은 다음 성공 지점(없으면 청크 끝)이다.
    #    gap 은 그 사이를 나눌 칸 수다. 예: [0, None, None, 90] → 30, 60.
    for i, value in enumerate(starts):
        if value is None:
            j = next((k for k in range(i + 1, len(starts)) if starts[k] is not None), None)
            right = starts[j] if j is not None else range_end
            gap = (j if j is not None else len(starts)) - (i - 1)
            starts[i] = starts[i - 1] + (right - starts[i - 1]) / gap
    # 3) 모든 경계를 다음 단어 시작으로 옮기고 청크 범위 밖으로 나가지 않게 가둔다.
    return [range_start] + [min(max(snap_next(s, words), range_start), range_end) for s in starts[1:]]


def resolve_boundaries(anchor_lists, chunks, words, duration, settings, stats=None):
    """모든 청크의 anchor 를 시각으로 바꿔 [0, …, duration] 경계 목록을 만든다(너무 가까운 경계 제거).

    호출: plan_chapters (PLAN 응답을 모두 받은 뒤 한 번)
    입력: anchor_lists[i] 는 chunks[i] 의 anchor 문자열 목록(빈 목록 가능).
    출력: 오름차순 경계 시각(초). 첫 값 0.0, 마지막 값 duration. 이웃한 두 값이 구간 하나다.
    주의: 청크 시작도 경계에 들어간다(각 청크의 첫 anchor 가 청크 시작에 고정되므로). 주제가 이어지는데 청크 때문에
          생긴 경계인지는 T3 에서만 REFINE 이 모델에 다시 묻는다.
          anchor 를 하나도 못 받은 청크는 경계를 더하지 않아 앞 구간에 이어 붙는다.
    stats: apply_anchors 에 그대로 넘겨 매칭률 진단을 모은다.
    """
    # 집합에 모아 청크 사이에 겹치는 시각을 하나로 만든다(소수 둘째 자리로 반올림).
    found = {0.0, duration}
    for chunk, anchors in zip(chunks, anchor_lists):
        if anchors:
            found.update(round(s, 2) for s in apply_anchors(anchors, words, chunk['start'], chunk['end'], settings,
                                                            stats))
    # 앞 경계에서 min_boundary_gap_sec(30초) 안 되게 떨어진 경계는 버린다. 영상 끝만은 가까워도 넣는다.
    bounds = [0.0]
    for b in sorted(found)[1:]:
        if b - bounds[-1] >= settings.min_boundary_gap_sec or b == duration:
            bounds.append(b)
    if bounds[-1] < duration:
        bounds.append(duration)
    return bounds


# ---------------------------------------------------------------------------
# 프롬프트와 스키마 (reference prompts.py ANCHOR_*·SUMMARY_*; ko2en 제거, 후보 시각 추가)
# ---------------------------------------------------------------------------
# 프롬프트는 str.format 템플릿이다. 중괄호 칸은 plan_chapters·_refine 이 채운다. 프롬프트 문구는 모델 출력에 영향을 주는
# 코드이므로, 고치면 analysis_topics.PIPELINE_V2 를 올려 기존 목차를 '갱신 필요'로 만들어야 한다.
# 시스템 프롬프트는 여기 없고 analysis_model.TITLE_SYSTEM_PROMPT 가 모든 요청에 붙는다.

# PLAN: 청크 하나의 압축 텍스트를 주고 구간 시작 발화(anchor_text)들을 받는다. 응답 형식은 plan_schema.
#   칸: {start}·{end}·{duration} - HH:MM:SS, {target_min}·{target_max} - target_range 결과,
#       {candidates} - 임베딩 후보 시각(한 줄에 하나, 없으면 '(없음)'), {text} - 압축 텍스트(넘치면 줄어드는 가변 칸).
PLAN_PROMPT = (
    '당신은 강의·발표·회의 영상의 구조 분석 전문가입니다.\n'
    '주어진 정보: 처리 범위, 압축된 전사 텍스트(각 줄 앞 [HH:MM:SS]는 그 발화의 시작 시각), '
    '임베딩 유사도로 고른 주제 전환 후보 시각.\n'
    '역할: 전사 텍스트를 읽고 주제가 실제로 전환되는 지점을 찾아, 각 구간이 시작되는 발화의 첫 6~10단어를 '
    '전사 텍스트에 있는 표현 그대로(오타·띄어쓰기 포함) anchor_text 로 인용하세요. 시각은 출력하지 마세요.\n'
    'anchor_text 규칙: "그래서", "이제" 같은 흔한 연결어로만 시작하지 말고 그 구간에만 나오는 표현을 고르세요. '
    '4단어 미만·15단어 초과는 금지합니다.\n'
    '구간 수: 아래 권장 범위를 지키되 하나의 완결된 주제를 한 구간으로 하고 너무 잘게 나누지 마세요(최소 2분 권장). '
    '첫 구간의 anchor_text 는 처리 범위의 첫 발화입니다. 후보 시각은 "이 근처에서 전환을 확인하라"는 힌트이며 '
    '전환이 없으면 무시하세요. segments 는 시간 순서입니다.\n\n'
    '[처리 범위]\n{start} ~ {end}\n전체 영상 길이: {duration}\n\n'
    '[구간 수 권장]\n이 범위는 {target_min}~{target_max}개 구간으로 나누세요\n\n'
    '[임베딩 경계 후보 - 이 근처에서 주제 전환을 확인]\n{candidates}\n\n'
    '[전사 텍스트]\n{text}')
# LABEL: 구간 하나의 원문 전체를 주고 제목·소제목·요약을 받는다. 응답 형식은 LABEL_SCHEMA.
#   칸: {index}·{count} - 몇 번째 구간인지(1부터), {start}·{end} - HH:MM:SS, {seconds} - 구간 길이(초, 정수),
#       {text} - 구간 원문(압축하지 않은 전사. 말이 없으면 '(텍스트 없음)').
#   지시의 글자 수(제목 20자·요약 150자)는 모델이 자주 넘기므로 코드가 다시 줄인다(title_chars, summary_chars).
LABEL_PROMPT = (
    '당신은 강의·발표·회의 콘텐츠 분석 전문가입니다. 하나의 구간 텍스트를 받아 한국어 제목·소제목·요약을 작성합니다.\n'
    '규칙: title 은 20자 이내로 핵심 주제만, subtitle 은 구간 안 세부 토픽을 실제로 다룬 수만큼 3~10개(각 15자 이내)'
    ' — 수칙·단계·종류처럼 여러 항목을 열거하면 항목마다 하나씩 적습니다(예: 수칙 10가지면 10개), '
    'summary 는 1~2문장, 100자 안팎(최대 150자)으로 핵심만 직접 서술("영상은 ~한다" 같은 제3자 묘사 금지). '
    '원문의 용어를 그대로 쓰고 번역·번호·원문에 없는 숫자를 쓰지 않습니다.\n\n'
    '[구간 정보]\n순서: {index}번 구간 (전체 {count}개 중)\n범위: {start} ~ {end} ({seconds}초)\n\n'
    '[구간 텍스트]\n{text}')
# 구간 원문이 문맥보다 길 때만 쓴다: 조각마다 LABEL 을 받은 뒤 이 프롬프트로 구간 하나의 결과로 합친다(원문을 자르지 않으려고).
#   응답 형식은 LABEL 과 같은 LABEL_SCHEMA 이고, 결과도 plan_chapters.label 이 같은 후처리(제목 자르기·대체, 문체 보정)를 한다.
#   칸: {index}·{count}·{start}·{end}·{seconds} - 구간 전체 기준(LABEL 과 같다),
#       {text} - 조각별 LABEL 결과를 '번호. [시작 ~ 끝] 제목 / 소제목 / 요약' 줄로 엮은 글(_label_in_parts). 원문은 넣지 않는다.
LABEL_MERGE_PROMPT = (
    '당신은 강의·발표·회의 콘텐츠 분석 전문가입니다. 하나의 구간이 길어 시간 순서대로 조각을 나눠 분석했습니다. '
    '조각별 결과를 합쳐 이 구간 전체의 한국어 제목·소제목·요약을 작성합니다.\n'
    '규칙: title 은 20자 이내로 구간 전체의 핵심 주제만, subtitle 은 구간 전체의 세부 토픽을 실제로 다룬 수만큼 3~10개(각 15자 이내)'
    ' — 조각에 걸쳐 열거된 항목(수칙·단계·종류)은 빠짐없이 항목마다 하나씩 적습니다, '
    'summary 는 1~2문장, 100자 안팎(최대 150자)으로 구간 전체 핵심만 직접 서술("영상은 ~한다" 같은 제3자 묘사 금지). '
    '조각 결과의 용어를 그대로 쓰고 번역·번호·조각 결과에 없는 숫자나 내용을 쓰지 않습니다.\n\n'
    '[구간 정보]\n순서: {index}번 구간 (전체 {count}개 중)\n범위: {start} ~ {end} ({seconds}초)\n\n'
    '[조각별 분석 결과]\n{text}')
# REFINE: 청크 이음매의 앞뒤 두 구간을 주고 합칠지(merge), 아니면 경계를 어디로 옮길지(new_anchor_text) 받는다.
#   칸: {prev_title}·{prev_summary}·{next_title}·{next_summary} - LABEL 결과,
#       {prev_text} - 앞 구간 원문의 끝 300자, {next_text} - 뒤 구간 원문의 앞 300자(경계 양옆만 보여 준다).
#   "제목이 비슷하면 적극적으로 merge" 는 reference 원문 그대로다. 4B 모델이 이 문구를 과하게 따르는 것은
#   _refine 의 병합 한도로 막는다(ENGINEERING 7.1 실영상 실측).
REFINE_PROMPT = (
    '당신은 영상 구간 경계 검증 전문가입니다. 두 청크 사이 이음매(앞 청크 마지막 구간 + 뒤 청크 첫 구간)를 판단합니다.\n'
    'merge=true: 두 제목이 거의 같거나 하나가 다른 것의 확장이다, 두 요약이 같은 내용이다, 뒤 구간이 앞 구간의 세부 설명이다, '
    '확실한 주제 전환 없이 청크 경계 때문에 나눠진 것 같다. 제목이 비슷하면 적극적으로 merge=true.\n'
    'merge=false 인데 경계 위치만 어색하면 더 자연스러운 경계 발화의 첫 6~10단어를 new_anchor_text 에 그대로 인용하고, '
    '적절하면 빈 문자열을 둡니다.\n\n'
    '[앞 청크 마지막 구간]\n제목: {prev_title}\n요약: {prev_summary}\n텍스트: {prev_text}\n\n'
    '[뒤 청크 첫 구간]\n제목: {next_title}\n요약: {next_summary}\n텍스트: {next_text}')

# anchor_text 글자 상한. 없으면 모델이 전사 텍스트를 끝없이 베껴 출력 한도(1,500토큰)에 닿아 목차 전체가
# OUTPUT_TRUNCATED 로 실패했다(GPU 실측 2026-11-17: 같은 요청을 다시 보내도 같은 폭주, 상한 100자를 걸면 137토큰에서 끝).
# 지시는 6~10단어(최대 15단어)이고 find_anchor 는 앞 anchor_words+2 단어만 비교하므로 넘치는 뒤쪽은 쓰이지 않는다.
ANCHOR_CHARS = 100
# LABEL 응답 형식: {"title": 문자열, "subtitle": [문자열 3~10개], "summary": 문자열}.
# 스키마의 maxLength 는 지시(제목 20자·소제목 15자·요약 150자)보다 넉넉하다. 스키마는 문법 제약 디코딩이라 상한에 닿으면
# 글자 중간에서 끊기므로, 여기서는 폭주만 막고 실제 길이는 프롬프트 지시와 plan_chapters 의 후처리가 맞춘다.
LABEL_SCHEMA = dict(type='object', properties=dict(
    title=dict(type='string', minLength=1, maxLength=60),
    # 소제목 3~10개(2026-11-03, 사용자 지시). reference 는 2~4개라 열거형 구간(예: 수칙 10가지)이 4개에서 끊겼다.
    subtitle=dict(type='array', minItems=3, maxItems=10, items=dict(type='string', minLength=1, maxLength=40)),
    summary=dict(type='string', minLength=1, maxLength=400)),
    required=['title', 'subtitle', 'summary'], additionalProperties=False)
# REFINE 응답 형식: {"merge": true/false, "new_anchor_text": 문자열}. 경계가 적절하면 new_anchor_text 는 빈 문자열이다
# (그래서 minLength 가 없다). tests/test_analysis_topics.py 가 이 이름으로 길이 상한을 확인한다.
REFINE_SCHEMA = dict(type='object', properties=dict(merge=dict(type='boolean'),
                                                  new_anchor_text=dict(type='string', maxLength=ANCHOR_CHARS)),
                     required=['merge', 'new_anchor_text'], additionalProperties=False)


def plan_schema(target_max):
    """PLAN 응답 형식: {"segments": [{"anchor_text": 문자열}, …]} (1개 이상 target_max 개 이하).

    입력: target_max - target_range 의 max. 청크마다 다르므로 스키마를 요청마다 만든다.
    왜 maxItems: 권장 구간 수를 프롬프트 문장으로만 주면 모델이 넘긴다. 문법 제약으로 상한을 강제한다.
          하한은 1 이다(권장 min 은 강제하지 않는다. 전환이 없는 청크를 억지로 나누지 않게).
    """
    return dict(type='object', properties=dict(segments=dict(
        type='array', minItems=1, maxItems=max(1, target_max),
        items=dict(type='object', properties=dict(anchor_text=dict(type='string', minLength=1, maxLength=ANCHOR_CHARS)),
                   required=['anchor_text'], additionalProperties=False))),
        required=['segments'], additionalProperties=False)


# ---------------------------------------------------------------------------
# Qwen 호출
# ---------------------------------------------------------------------------

class _Caller:
    """토큰 예산 안에서 모델을 부른다. 프롬프트가 넘치면 가변 텍스트를 3/4 로 줄이기를 반복한다.

    호출: plan_chapters 가 영상 하나에 하나 만들어 PLAN·LABEL·REFINE 모든 요청에 쓴다.
    입력: model - spec(context_tokens·max_output_tokens·safety_tokens)·generate 를 가진 텍스트 모델
          (LlamaTextModel 또는 테스트 대역), check - 취소 확인 콜백.
    필드: cap   - 프롬프트에 쓸 수 있는 토큰 수 = 문맥 - 출력 예약 - 여유(기본 사양이면 8192 - 1500 - 256 = 6436)
          calls - 모델에 보낸 요청 수(진단 llm_calls)
    주의: 동시 요청은 없다(Worker 스레드 하나가 차례로 부른다). 토큰을 셀 때마다 서버에 요청이 한두 번 간다.
    """

    def __init__(self, model, check):
        self.model, self.check = model, check
        spec = model.spec
        self.cap = spec.context_tokens - spec.max_output_tokens - spec.safety_tokens
        self.calls = 0
        self.truncated = 0   # 안전장치로 텍스트를 잘라 보낸 호출 수(정상이면 0. 0이 아니면 그만큼 품질이 떨어졌다)

    def fits(self, prompt):
        """완성된 프롬프트가 cap 안에 드는가(True/False).

        실제 모델이면 prompt_tokens(채팅 템플릿·시스템 프롬프트까지 적용한 길이)로 잰다.
        그 메서드가 없는 테스트 대역이면 token_count 에 256 을 더해 템플릿 몫을 어림한다.
        """
        count = getattr(self.model, 'prompt_tokens', None)
        tokens = count(prompt) if count else self.model.token_count(prompt) + 256
        return tokens <= self.cap

    def ask(self, template, fields, variable, schema):
        """template.format(**fields, **{variable: text}) 로 요청한다.

        입력: fields - 템플릿 칸 값 dict, variable - 넘칠 때 줄여도 되는 칸 이름('text'·'prev_text'), schema - 응답 JSON 스키마.
        출력: 모델 응답 dict(스키마 형식). 실패는 model.generate 의 DomainError 가 그대로 올라간다.
        PLAN 은 청크를 더 나누고(split_chunks fits), LABEL 은 조각으로 나눠 읽어(_label_in_parts) 넘치지 않게 한다.
        그래도 넘치면(min_chunk_gap_sec × 2 = 360초 미만이라 더 나눌 수 없는 청크 등) 마지막 안전장치로 뒤를 3/4 씩
        잘라 보내고 truncated 를 센다.
        """
        text = fields[variable]
        # 드는지 확인 → 안 들면 가변 칸의 뒤 1/4 을 버리고 다시 확인. 50자 아래로는 줄이지 않고 그대로 보낸다
        # (그때도 넘치면 model.generate 가 문맥 초과 409 로 거절한다).
        while True:
            self.check()
            prompt = template.format(**dict(fields, **{variable: text}))
            if self.fits(prompt) or len(text) < 50:
                break
            text = text[:len(text) * 3 // 4]
        # 한 번이라도 줄였으면 호출 하나로 센다(몇 번 줄였는지가 아니라 잘린 요청 수).
        if text != fields[variable]:
            self.truncated += 1
        self.calls += 1
        return self.model.generate(prompt, schema, self.check)


# ---------------------------------------------------------------------------
# 계획 본체 (reference SegmentPlanner.plan)
# ---------------------------------------------------------------------------

# 모델이 내용 없이 '구간', '구간 3', '구간3' 처럼 답한 제목과 일치한다. 이런 제목은 대체 제목으로 바꾼다.
_PLACEHOLDER = re.compile(r'^구간\s*\d*$')


def fallback_title(text, index):
    """LABEL 이 쓸 수 없을 때: 첫 문장 20자(+…) 또는 '구간 N'.

    호출: plan_chapters(제목이 비었거나 검사에 걸림), snap_to_cues(제목이 빈 구간), analysis_topics.settle_title
    입력: text - 그 구간의 원문, index - 구간 번호(1부터).
    출력: 마침표·느낌표·물음표·줄바꿈으로 자른 첫 문장. 20자를 넘으면 앞 20자 + '...'(마침표 세 개). 원문이 비면 '구간 N'.
    왜: 제목 하나가 나쁘다고 목차 전체를 실패시키지 않는다(reference 와 같은 대체 규칙). 원문 첫 문장은
        원문에 있는 글자만 쓰므로 제목 근거 검사(숫자·한자)를 대개 통과한다.
    """
    first = next((s.strip() for s in re.split(r'[.!?\n]', text or '') if s.strip()), '')
    if not first:
        return f'구간 {index}'
    return first[:20].rstrip() + '...' if len(first) > 20 else first


def _label_in_parts(caller, words, start, end, fields):
    """구간 원문이 문맥보다 길 때: 원문을 빠짐없이 연속 조각으로 나눠 조각마다 LABEL 을 받고 하나로 합친다.
    조각 수는 모든 조각의 LABEL 프롬프트가 문맥에 들 때까지 2, 3, … 로 늘린다(조각을 이으면 구간 원문 전체다).

    호출: plan_chapters 의 label (구간 원문의 LABEL 프롬프트가 한 번에 안 들 때만)
    입력: start·end - 구간 범위(초), fields - 구간 전체 기준으로 채운 LABEL 칸(index·count 는 조각에도 그대로 쓴다).
    출력: LABEL_SCHEMA 형식 dict 하나(구간 전체의 제목·소제목·요약).
    비용: 조각 수 + 1 번 요청한다(조각별 LABEL + LABEL_MERGE_PROMPT 한 번).
    왜: 뒤를 잘라 보내면 구간 뒷부분이 제목·요약에서 빠진다. 시간이 늘어도 원문 전체를 읽게 한다(ENGINEERING 7.1, 사용자 확정).
    """
    span = [w for w in words if w.start < end and w.end > start]   # text_range 와 같은 단어들
    # 단어가 하나뿐이면 나눌 수 없다. 그대로 보내고 넘치면 caller.ask 의 안전장치가 처리한다.
    if len(span) < 2:
        return caller.ask(LABEL_PROMPT, fields, 'text', LABEL_SCHEMA)
    # 1) 조각 수 정하기: 2조각부터 시작해 모든 조각이 문맥에 들 때까지 하나씩 늘린다.
    #    size 는 올림 나눗셈(-(-a // b))이라 단어가 남지 않는다. 조각의 시각은 구간 범위 안으로 가둔다.
    #    끝까지(단어 하나씩) 가도 안 들면 마지막 나눔을 그대로 쓰고 caller.ask 가 자른다.
    for count in range(2, len(span) + 1):
        size = -(-len(span) // count)
        pieces = [span[i:i + size] for i in range(0, len(span), size)]
        asks = [dict(fields, start=hhmmss(max(start, piece[0].start)), end=hhmmss(min(end, piece[-1].end)),
                     seconds=int(min(end, piece[-1].end) - max(start, piece[0].start)), text=join_words(piece))
                for piece in pieces]
        if all(caller.fits(LABEL_PROMPT.format(**ask)) for ask in asks):
            break
    # 2) 조각마다 LABEL 을 받는다(시간순).
    results = [caller.ask(LABEL_PROMPT, ask, 'text', LABEL_SCHEMA) for ask in asks]
    # 3) 조각 결과를 '번호. [시작 ~ 끝] 제목 / 소제목 / 요약' 글로 엮어 합치기 프롬프트에 넣는다.
    lines = [f"{i}. [{ask['start']} ~ {ask['end']}] {str(result.get('title', '')).strip()}\n"
             f"   소제목: {', '.join(str(s).strip() for s in result.get('subtitle', []))}\n"
             f"   요약: {str(result.get('summary', '')).strip()}"
             for i, (ask, result) in enumerate(zip(asks, results), 1)]
    return caller.ask(LABEL_MERGE_PROMPT, dict(fields, text='\n'.join(lines)), 'text', LABEL_SCHEMA)


def plan_chapters(words, duration, model, check, *, signal, settings, validate_title=None, report=None):
    """단어 목록 → [{start, end, title, subtitle, summary}] (초 단위, 시간순).

    호출: analysis_topics.analyze (Qwen 을 띄운 뒤. 체크포인트에 목차가 있으면 부르지 않는다)
    입력: words - 시간순 Word 목록, duration - 영상 길이(초), model - 텍스트 모델(_Caller 참고), check - 취소 확인
          signal - window_signal 결과(None 가능), validate_title(title, start, end) - 제목 검사(실패 시 예외 → 대체 제목)
          report - dict 를 주면 tier·청크·호출 수·anchor 통계를 넣는다
    출력: 구간 목록. 첫 구간 start 는 0.0, 마지막 구간 end 는 duration 이고 구간끼리 빈틈·겹침이 없다.
          title 은 빈 문자열이 아니고, subtitle 은 문자열 목록(빈 목록 가능), summary 는 문자열이다.
          단어가 하나도 없으면 모델을 부르지 않고 '전체' 구간 하나를 돌려준다.
    순서: 압축 텍스트 → Tier → 청크 → 1) PLAN → anchor 시각 → 2) LABEL → 3) REFINE(T3) → 4) REBALANCE → 5) 다시 LABEL.
    주의: 이 함수 안에서는 저장하지 않는다. 도중에 취소되면 받은 응답은 버려지고 다음 실행은 PLAN 부터 다시 한다
          (체크포인트는 analysis_topics 가 창 신호와 완성된 목차 두 지점에만 둔다).
          모델 호출이 실패하면(DomainError) 그대로 올라가 목차 실행 전체가 실패한다.
    """
    if not words:
        return [dict(start=0.0, end=duration, title='전체', subtitle=[], summary='')]
    caller = _Caller(model, check)
    # 영상 전체 압축 텍스트의 글자 수로 Tier 를 정한다(청크별이 아니다).
    compressed = compress_text(words, 0.0, duration, settings.compress_step_sec)
    tier = select_tier(duration, len(compressed), settings)

    def plan_fields(chunk, low, high):
        """청크 하나의 PLAN_PROMPT 칸 값. 후보 시각이 없으면 '(없음)' 을 적는다."""
        return dict(start=hhmmss(chunk['start']), end=hhmmss(chunk['end']), duration=hhmmss(duration),
                    target_min=low, target_max=high,
                    candidates='\n'.join(hhmmss(p) for p in chunk['candidates']) or '(없음)', text=chunk['text'])

    def plan_fits(chunk):
        """그 청크의 PLAN 프롬프트가 문맥에 드는가(split_chunks 의 fits). 실제 보낼 프롬프트와 같은 글로 잰다."""
        return caller.fits(PLAN_PROMPT.format(**plan_fields(chunk, *target_range(tier, chunk['end'] - chunk['start']))))

    chunks = split_chunks(words, duration, compressed, signal, settings, fits=plan_fits)
    targets = [target_range(tier, c['end'] - c['start']) for c in chunks]

    # ── 1. PLAN: 청크마다 anchor 인용 ──
    # 청크 하나에 요청 한 번. 응답에서 빈 anchor_text 는 버린다. 모델은 시각을 내지 않으므로
    # resolve_boundaries 가 인용문을 단어 목록에서 찾아 경계 시각(초)으로 바꾼다.
    anchor_lists = []
    for chunk, (low, high) in zip(chunks, targets):
        answer = caller.ask(PLAN_PROMPT, plan_fields(chunk, low, high), 'text', plan_schema(high))
        anchor_lists.append([str(s.get('anchor_text', '')).strip() for s in answer.get('segments', [])
                             if str(s.get('anchor_text', '')).strip()])
    anchor_stats = {'searched': 0, 'found': 0}   # 진단용 anchor 매칭 수(첫 anchor 제외)
    bounds = resolve_boundaries(anchor_lists, chunks, words, duration, settings, anchor_stats)

    # ── 2. LABEL: 구간마다 제목·소제목·요약 ──
    # labels 는 (시작, 끝) → LABEL 결과 캐시다. REFINE·REBALANCE 뒤에 경계가 그대로인 구간은 다시 묻지 않는다.
    labels = {}

    def label(start, end, index, total):
        """구간 하나의 {title, subtitle, summary}. 같은 (시작, 끝)은 캐시에서 꺼낸다(모델을 다시 부르지 않는다).

        입력: start·end - 초, index·total - 프롬프트에 적는 '몇 번째 구간 / 전체 몇 개'.
        주의: 캐시 키에 index·total 은 없다. 구간 수가 바뀌어도 범위가 같으면 앞서 받은 결과를 그대로 쓴다.
        """
        key = (round(start, 2), round(end, 2))
        if key in labels:
            return labels[key]
        text = text_range(words, start, end)
        fields = dict(index=index, count=total, start=hhmmss(start), end=hhmmss(end), seconds=int(end - start),
                      text=text or '(텍스트 없음)')
        # 원문 전체가 한 번에 들면 요청 한 번, 안 들면 조각으로 나눠 읽고 합친다(원문을 자르지 않는다).
        if caller.fits(LABEL_PROMPT.format(**fields)):
            answer = caller.ask(LABEL_PROMPT, fields, 'text', LABEL_SCHEMA)
        else:
            answer = _label_in_parts(caller, words, start, end, fields)
        # 제목 후처리: 길이 상한(title_chars)으로 자르고, 비었거나 '구간 N' 꼴이거나 호출자의 검사
        # (analysis_topics: 제목의 숫자·한자가 그 시간대 자막에 있는가, 한국어인가)에 걸리면 대체 제목을 쓴다.
        title = str(answer.get('title', '')).strip()[:settings.title_chars]
        try:
            if not title or _PLACEHOLDER.match(title):
                raise ValueError('placeholder')
            if validate_title:
                validate_title(title, start, end)
        except Exception:   # 모델이 낸 제목이 검사에 걸리면 실패 대신 원문 첫 문장으로 대체한다(reference 와 같다)
            title = fallback_title(text, index)
        # 요약 후처리(모델 호출 없음): 문체를 고친 뒤 summary_chars(150자) 안에 드는 앞 문장까지만 남긴다.
        # 소제목은 빈 항목만 버리고 그대로 둔다.
        summary = tidy(str(answer.get('summary', '')))   # 해라체 통일·'본 구간은' 시작 제거(summary_style)
        value = dict(title=title,
                     subtitle=[str(s).strip() for s in answer.get('subtitle', []) if str(s).strip()],
                     summary=clip_sentences(summary, settings.summary_chars))
        labels[key] = value
        return value

    def labelled(bounds):
        """경계 목록 [b0, b1, …] → 구간 dict 목록. 이웃한 두 경계마다 label 을 붙인다(캐시에 있으면 호출 없음)."""
        pairs = list(zip(bounds, bounds[1:]))
        return [dict(start=s, end=e, **label(s, e, i, len(pairs))) for i, (s, e) in enumerate(pairs, 1)]

    plans = labelled(bounds)

    # ── 3. REFINE (T3): 청크 이음매 병합·이동 ──
    # 청크가 하나면 이음매가 없다. T1·T2 는 하지 않는다(ENGINEERING 7.1 7번).
    if tier == 3 and len(chunks) > 1:
        plans = _refine(plans, chunks, words, caller, settings)
    # ── 4. REBALANCE: 길이 균형 ──
    # 모델을 부르지 않는다. 합치거나 나눈 구간은 제목·요약이 빈 채로 나온다.
    if len(plans) >= 2:
        plans = _rebalance(plans, signal, settings)
    # ── 5. 경계가 바뀐 구간만 다시 LABEL (캐시된 구간은 그대로) ──
    # REFINE·REBALANCE 가 남긴 제목은 쓰지 않고 최종 경계로 labelled 를 다시 돈다. 범위가 그대로인 구간은 캐시에서 나오고,
    # 합쳐지거나 나뉘거나 경계가 옮겨진 구간만 새로 요청한다. 구간 번호(index)는 최종 순서로 다시 매겨지지만
    # 캐시에서 나온 구간은 처음 물을 때의 번호로 받은 결과다.
    plans = labelled([plans[0]['start']] + [p['end'] for p in plans])
    # 진단(analysis_topics 가 diagnostics 의 'anchor_plan' 항목으로 결과에 남긴다):
    #   tier - 'T1'~'T3', chunks - 청크 수, llm_calls - 모델 요청 수, anchors - PLAN 이 낸 anchor 수(청크 첫 anchor 포함),
    #   anchors_searched·anchors_found - 단어 목록에서 찾아본 anchor 수(청크 첫 anchor 제외)와 실제로 찾은 수.
    #     found / searched 가 매칭률이다(못 찾은 anchor 는 균등 분할로 메웠다).
    #   boundaries - PLAN 직후의 구간 수(REFINE·REBALANCE 전), window_points - 창 신호 지점 수,
    #   truncated_calls - 안전장치로 잘라 보낸 요청 수(정상이면 0).
    if report is not None:
        # matched 는 이름과 달리 모델이 낸(빈 문자열을 뺀) anchor 수다(옛 진단 키를 유지한다). 매칭 성공 수는 anchors_found.
        matched = sum(1 for lst in anchor_lists for _ in lst)
        report.update(tier=f'T{tier}', chunks=len(chunks), llm_calls=caller.calls, anchors=matched,
                      anchors_searched=anchor_stats['searched'], anchors_found=anchor_stats['found'],
                      boundaries=len(bounds) - 1, window_points=len(signal['positions']) if signal else 0,
                      truncated_calls=caller.truncated)
    return plans


def _refine(plans, chunks, words, caller, settings):
    """청크 시작 경계 ±refine_seam_sec 안의 이음매마다 merge 또는 경계 이동을 모델에 묻는다.
    병합 한도: 합친 길이가 REBALANCE 의 '긴 구간' 기준(평균 × rebalance_max_ratio 와 rebalance_min_abs_sec 중 큰 값)을
    넘으면 merge 답을 무시하고 경계를 둔다. 실측에서 4B 모델이 이음매 4곳을 모두 합쳐 33분 영상이 2구간이 된 것을 막는다.

    호출: plan_chapters (T3 이고 청크가 둘 이상일 때만)
    입력: plans - LABEL 을 마친 구간 목록(이 목록과 안의 dict 를 직접 고친다), chunks - split_chunks 결과.
    출력: 같은 plans 목록(구간 수가 줄거나 경계 시각이 바뀌어 있을 수 있다). 제목·요약은 여기서 고치지 않는다.
    왜: 청크 경계는 글자 수 때문에 생긴 것이라 주제가 이어지는 곳에 놓일 수 있다. PLAN 은 청크 하나만 보므로
        이음매 양쪽을 함께 보여 주고 다시 판단하게 한다.
    주의: 한도 limit 은 시작할 때의 평균 구간 길이로 한 번만 계산한다(병합이 진행돼도 바뀌지 않는다).
          이음매 하나에 모델 요청 한 번이다.
    """
    # 이음매 시각: 둘째 청크부터의 시작(첫 청크의 시작 0 은 이음매가 아니다).
    seams = {round(c['start'], 1) for c in chunks[1:]}
    limit = max(statistics.mean(p['end'] - p['start'] for p in plans) * settings.rebalance_max_ratio,
                settings.rebalance_min_abs_sec)
    # 뒤에서 앞으로 돈다. 병합으로 목록이 줄어도 아직 보지 않은 앞쪽 번호는 그대로다.
    for i in range(len(plans) - 2, -1, -1):
        prev, nxt = plans[i], plans[i + 1]
        # 두 구간의 경계가 어느 이음매에서도 refine_seam_sec(60초) 이상 떨어져 있으면 청크 때문에 생긴 경계가 아니다.
        if not any(abs(prev['end'] - s) < settings.refine_seam_sec for s in seams):
            continue
        # 경계 양옆 300자씩만 보여 준다. 넘칠 때 줄이는 칸은 prev_text 다.
        fields = dict(prev_title=prev['title'], prev_summary=prev['summary'],
                      prev_text=text_range(words, prev['start'], prev['end'])[-300:],
                      next_title=nxt['title'], next_summary=nxt['summary'],
                      next_text=text_range(words, nxt['start'], nxt['end'])[:300])
        answer = caller.ask(REFINE_PROMPT, fields, 'prev_text', REFINE_SCHEMA)
        if answer.get('merge'):
            # 병합: 합친 길이가 한도 이하일 때만 두 구간을 하나로 만든다(앞 구간의 제목을 임시로 달고 있다가
            # plan_chapters 5단계에서 새 범위로 다시 LABEL 된다). 한도를 넘으면 아무것도 하지 않는다.
            if nxt['end'] - prev['start'] <= limit:
                plans[i:i + 2] = [dict(prev, end=nxt['end'])]
        elif str(answer.get('new_anchor_text', '')).strip():
            # 경계 이동: 새 anchor 를 두 구간 범위 안에서만 찾는다. 찾은 시각이 지금 경계와 10초 넘게 다르고
            # 두 구간 안쪽일 때만 옮긴다. 10초는 설정이 아니라 여기 박힌 경험적 값이다(지문에 들어가지 않는다).
            start_idx = next((k for k, w in enumerate(words) if w.start >= prev['start']), 0)
            end_idx = next((k for k, w in enumerate(words) if w.start >= nxt['end']), len(words))
            index, _ = find_anchor(answer['new_anchor_text'], words, start_idx, settings, end_idx)
            if index is not None and abs(words[index].start - prev['end']) > 10 and prev['start'] < words[index].start < nxt['end']:
                prev['end'] = nxt['start'] = words[index].start
    return plans


def _rebalance(plans, signal, settings):
    """짧은 구간은 인접 구간과 합치고 긴 구간은 신호가 센 곳에서 나눈다(reference _rebalance_by_duration).

    호출: plan_chapters (구간이 둘 이상일 때. Tier 와 무관하게 항상)
    입력: plans - 구간 목록(직접 고친다), signal - window_signal 결과(None 이면 긴 구간을 한가운데서 나눈다).
    출력: 같은 plans 목록. 합치거나 나눈 구간은 title·summary 가 빈 문자열, subtitle 이 빈 목록이다
          (plan_chapters 5단계가 새 범위로 LABEL 한다).
    규칙: 한 바퀴에 한 가지만 한다(최대 rebalance_max_iter = 3 바퀴).
      1) 가장 짧은 구간이 평균 × rebalance_min_ratio(.5) 미만이면 이웃 중 더 짧은 쪽과 합치고 다음 바퀴로 간다.
      2) 아니면, 가장 긴 구간이 평균 × rebalance_max_ratio(1.8) 초과이고 rebalance_min_abs_sec(900초)도 초과일 때
         신호가 가장 센 곳(양끝에서 rebalance_min_gap_sec = 120초 이상)에서 둘로 나눈다.
      3) 둘 다 아니거나 나눌 자리가 없으면 끝낸다.
    왜: PLAN 은 청크마다 따로 나누고 REFINE 은 이음매에서 합치기만 하므로, 영상 전체로 보면 평균보다 아주 짧거나
        긴 구간이 남을 수 있다. 화면 목차가 고르게 쓰이도록 길이만 보고 마지막으로 맞춘다.
    주의: 평균은 바퀴마다 다시 계산한다. 모델을 부르지 않으므로 여기서는 취소 확인도 없다.
    """
    for _ in range(settings.rebalance_max_iter):
        if len(plans) < 2:
            break
        lengths = [p['end'] - p['start'] for p in plans]
        avg = statistics.mean(lengths)
        # 1) 짧은 구간 병합
        if min(lengths) < avg * settings.rebalance_min_ratio:
            i = lengths.index(min(lengths))
            # 합칠 이웃 j: 맨 앞 구간은 뒤와, 맨 뒤 구간은 앞과, 가운데 구간은 더 짧은 쪽(같으면 앞)과 합친다.
            j = i - 1 if i > 0 and (i == len(plans) - 1 or lengths[i - 1] <= lengths[i + 1]) else i + 1
            lo, hi = min(i, j), max(i, j)
            plans[lo:hi + 1] = [dict(start=plans[lo]['start'], end=plans[hi]['end'], title='', subtitle=[], summary='')]
            continue
        # 2) 긴 구간 분할: 두 기준 중 하나라도 넘지 않으면 균형이 맞은 것으로 보고 끝낸다.
        if max(lengths) <= avg * settings.rebalance_max_ratio or max(lengths) <= settings.rebalance_min_abs_sec:
            break
        i = lengths.index(max(lengths))
        cut = _best_boundary_within(signal, plans[i]['start'], plans[i]['end'], [], settings.rebalance_min_gap_sec)
        if cut is None:
            break
        plans[i:i + 1] = [dict(start=plans[i]['start'], end=cut, title='', subtitle=[], summary=''),
                          dict(start=cut, end=plans[i]['end'], title='', subtitle=[], summary='')]
    return plans


# ---------------------------------------------------------------------------
# 자막 경계로 옮기기
# ---------------------------------------------------------------------------

def snap_to_cues(plans, rows):
    """구간 시각을 가장 가까운 자막 시작으로 옮겨 chapters[{id, owned_segment_ids, start_ms, end_ms, title, subtitle, summary}].

    호출: analysis_topics.analyze (plan_chapters 바로 뒤)
    입력: plans - plan_chapters 결과(초 단위), rows - 내용 있는 자막 줄(시간순, id·start_ms·end_ms·text 를 가진 객체).
    출력: chapters 목록. id 는 'chapter-001' 부터 연속, start_ms·end_ms 는 소유한 첫 줄의 시작·마지막 줄의 끝(정수 ms),
          owned_segment_ids 와 source_segment_ids 는 같은 목록이다. 모든 rows 가 정확히 한 목차에 속한다.
    규칙: 경계는 자막 사이에만 놓인다. 둘째 구간부터 그 시작 시각에 가장 가까운 자막 시작을 고르되, 앞 경계보다
          뒤에 있는 자막에서만 고른다. 그래서 두 경계가 같은 자막에 가장 가까워도 뒤 경계는 다음 자막으로 밀려
          목차마다 자막이 한 줄 이상 남는다. 고를 자막이 더 없으면 남은 구간은 버리고(제목·요약도 버려진다)
          마지막으로 만든 목차가 남은 자막을 모두 가진다.
    실패: rows 가 비면 NO_TEXT(409 DomainError).
    왜: anchor 시각은 단어 시작이라 자막 줄 한가운데일 수 있다. 저장 결과는 목차가 자막 줄을 통째로 소유하는
        형식(owned_segment_ids, validate_coverage 가 빠짐·중복 없이 검사)이고, 검토 화면·요약·문제 생성도 자막 줄
        단위로 목차를 나눠 읽으므로 경계를 자막 사이로 옮겨야 한다.
    주의: 이 함수가 초(float)를 정수 ms 로 바꾸는 유일한 곳이다. 제목이 빈 구간은 소유 자막의 첫 문장으로 채운다.
          경계가 옮겨지면 제목의 근거 자막이 이웃 목차로 넘어갈 수 있어, 호출한 쪽이 settle_title 로 제목을 다시 검사한다.
    """
    if not rows:
        fail('NO_TEXT', '분석할 자막 내용이 없습니다.')
    # 1) 구간 시작마다 자를 자막 번호(cuts)를 고른다. previous 는 바로 앞 경계의 자막 번호다(첫 목차는 0번에서 시작).
    cuts, previous = [], 0
    for plan in plans[1:]:
        target = plan['start'] * 1000
        index = min(range(previous + 1, len(rows)), key=lambda k: abs(rows[k].start_ms - target), default=None)
        if index is None:
            break
        cuts.append(index)
        previous = index
    # 2) 자막 번호 범위 [begin, end) 마다 목차 하나. zip 은 가장 짧은 쪽에 맞추므로 버려진 구간은 여기서 빠진다.
    starts = [0] + cuts
    ends = cuts + [len(rows)]
    chapters = []
    for number, (begin, end, plan) in enumerate(zip(starts, ends, plans), 1):
        owned = rows[begin:end]
        chapters.append(dict(id=f'chapter-{number:03}', owned_segment_ids=[row.id for row in owned],
                             source_segment_ids=[row.id for row in owned],
                             start_ms=owned[0].start_ms, end_ms=owned[-1].end_ms,
                             title=plan['title'] or fallback_title(' '.join(row.text for row in owned), number),
                             subtitle=list(plan['subtitle']), summary=plan['summary']))
    return chapters
