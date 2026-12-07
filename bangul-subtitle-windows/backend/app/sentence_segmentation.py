"""
sentence_segmentation.py - 자막 분할 모듈들이 함께 쓰는 한국어 처리 도구(Kiwi·시각 단위·보호 쌍).

이름과 달리 문장 단위 분할 방식은 여기 없다(문장 방식은 삭제됐다, ENGINEERING 5.3).
자동·가독성 재구성(subtitle_reflow)이 쓰는 도구와, 앱 전체가 함께 쓰는 Kiwi 가 남아 있다.

전체 흐름에서의 위치:
  kiwi_lock·kiwi_analyzer - 형태소 분석기 Kiwi 하나를 앱 전체가 함께 쓴다
                            (adaptive_segmentation._language, question_generation, summary_style,
                             테스트 픽스처 tests/summary_fixtures.py)
  timed_units             - 원문을 실제 시각이 있는 단위로 나눈다(subtitle_reflow._atoms)
  is_protected_pair       - 사이를 끊으면 안 되는 두 조각인지(subtitle_reflow._boundaries)
  결과는 직접 화면·DB 에 나타나지 않는다. 재구성된 자막의 경계 위치로만 드러난다.
  처리 순서에서는 2단계(자막 분할)의 바닥 도구이고, 3·4·5단계(목차 문제의 근거 대조·요약 문체 보정)에도 Kiwi 를 빌려 준다.

왜 따로 있나:
  Kiwi 는 만들 때 형태소 사전과 모델 파일을 읽으므로 메모리와 시간이 든다. 모듈마다 따로 만들면 그 비용을 여러 번 내고,
  한 인스턴스를 여러 스레드가 동시에 부르면 안전하지 않다. 그래서 인스턴스 하나와 락 하나를 여기 모아 둔다.

핵심 원칙:
  1. 원문 문자만 쓴다. Kiwi 토큰은 '여기서 끊어도 되는가'의 증거일 뿐, 토큰 모양으로 원문을 바꾸지 않는다.
  2. 시각은 실제 단어 시각이나 원본 구간 전체만 쓴다. 글자 수에 비례한 시각 추정은 하지 않는다.
  3. 시각 단위는 초(float)다. 문자 위치(lo·hi)는 이어 붙인 문자열 안의 0 기준 위치이고 hi 는 포함하지 않는다.
  4. Kiwi 는 Worker 스레드(요약·문제)와 API 스레드(자막 자동 정리)가 함께 쓰므로 kiwi_lock 으로 한 호출씩만 쓴다.

주요 공개 함수:
  kiwi_analyzer     - 공용 Kiwi 를 처음 부를 때 만들어 돌려준다
  timed_units       - 원본 구간들을 실제 시각이 있는 단위 목록으로 바꾼다
  is_protected_pair - 두 조각 사이를 끊으면 안 되는지 판단한다

의존:
    kiwipiepy - Kiwi (지연 생성, 단일 작업자, 오타 교정 사전 없이)
    이 파일을 쓰는 모듈: adaptive_segmentation, subtitle_reflow, question_generation, summary_style
    테스트: tests/summary_fixtures.py(문장 분리), tests/test_whitebox_text.py(timed_units·is_protected_pair,
            kiwi_analyzer 를 가짜 Kiwi 로 patch)
"""
# 표준 라이브러리: math - 시각이 유한한지(isfinite), re - 보호 쌍 문자열 규칙, threading - 공용 Kiwi 락
import math
import re
import threading

# 숫자 세기 조각 하나와 일치한다(조각 전체가 숫자 말 하나 + 선택적 문장 부호).
# 일치 예: "하나,", "둘", "셋!", "시작~"   불일치 예: "하나만", "넷이서"
# 예: "하나, 둘, 셋" — 숫자 세기 조각끼리는 끊지 않는다
# 목록에 말을 더하면 그 말끼리 이웃한 경계를 자막 경계로 쓰지 못하게 되어 자막이 길어질 수 있고,
# 빼면 "하나 | 둘" 사이에서 자막이 갈릴 수 있다. subtitle_reflow.COUNT(숫자 세기 자막 감지)와는 별개 목록이다.
_COUNT = re.compile(r'^(?:하나|둘|셋|넷|다섯|여섯|일|이|삼|시작)[,~!?.…]*$')

# 공용 Kiwi 를 지키는 락. kiwi_analyzer() 로 얻은 객체를 쓰는 동안 호출자가 잡는다.
kiwi_lock = threading.Lock()   # Kiwi 인스턴스는 한 번에 한 호출만 쓴다
# 처음 kiwi_analyzer() 가 불릴 때 채워지는 공용 인스턴스(그 전에는 None).
_kiwi = None

# ---------------------------------------------------------------------------
# 공용 도구 (다른 모듈도 쓴다)
# ---------------------------------------------------------------------------

def kiwi_analyzer():
    """앱 전체가 함께 쓰는 Kiwi 를 처음 부를 때 만든다. 호출자는 kiwi_lock 을 잡고 써야 한다.

    맞춤법·띄어쓰기·오타 교정 기능은 쓰지 않는다(원문을 바꾸지 않기 위해).

    호출: adaptive_segmentation._language, question_generation(근거 대조용 명사 추출),
          summary_style(요약 문체 보정), tests/summary_fixtures.py
    출력: kiwipiepy.Kiwi 인스턴스(프로세스에 하나)
    왜 지연 생성인가: kiwipiepy import 와 Kiwi 생성을 처음 쓸 때까지 미룬다
                     (자막 재구성·요약·문제 생성을 쓰지 않는 실행에는 필요 없다).
    주의: 이 함수 자체는 락을 잡지 않는다. adaptive_segmentation._language 와 question_generation 은
          kiwi_lock 안에서 부르고, summary_style 은 락 밖에서 부른 뒤 분석만 락 안에서 한다.
    """
    global _kiwi
    # num_workers=1: 분석을 한 스레드로만 돌린다. load_typo_dict=False·typos=None: 오타 교정을 끈다.
    if _kiwi is None:
        from kiwipiepy import Kiwi
        _kiwi = Kiwi(num_workers=1, load_typo_dict=False, typos=None)
    return _kiwi

def timed_units(segments):
    """원본 구간들을 공백 한 칸으로 이은 문자열과, 실제 시각이 있는 단위 목록을 만든다.

    입력: segments - [{'start': 초, 'end': 초, 'text', 'words'?: [{'start','end','word'}]}] (시간순)
    출력: (text, units, modes)
          units - [{'lo','hi': text 안 문자 위치, 'start','end': 초, 'source': 원본 번호}]
          modes - {'word'} / {'segment'} / 둘 다. 구간마다 단어 시각을 썼는지 통째로 썼는지
    규칙: 단어 이어 붙인 문자열이 원문과 정확히 같고 시각이 모두 유효하면 단어 단위,
          아니면 원본 구간 하나를 한 단위로 둔다(비례 시각을 만들지 않음).
          ASR 단어가 한국어 어절의 일부일 수 있으므로, 앞 공백이 없는 단어는 앞 단위에 붙인다.
    실패: 원본 시각 역전·빈 문구 → ValueError

    호출: subtitle_reflow._atoms (원본 구간 하나씩 넘긴다)
    주의: text 는 각 구간 문구를 strip 한 뒤 이은 것이다. 원문의 바깥 공백이 사라지므로
          호출자는 text 가 원문과 같은지 따로 확인한다(subtitle_reflow._atoms).
          시점만 있는 단어(start=end)가 하나라도 있으면 그 구간은 통째로 한 단위가 된다
          (호출자가 미리 이웃 단어에 붙여 넘긴다).
    예: 구간 {'text': '안녕 하세요', 'words': ['안', '녕', ' 하세요']} → 단위 2개('안녕', ' 하세요')
    """
    text, units, modes = '', [], set()
    previous = 0.0
    for index, segment in enumerate(segments):
        # ── 1. 구간 자체 검증: 문구가 있고, 시각이 유한하며, 앞 구간 끝 이후에 시작하고, 길이가 있다 ──
        start, end = float(segment['start']), float(segment['end'])
        raw = segment['text']
        if (not isinstance(raw, str) or not raw.strip() or not math.isfinite(start)
                or not math.isfinite(end) or start < previous or end <= start):
            raise ValueError('invalid original timeline or text')
        previous = end
        # ── 2. 이어 붙인 문자열에 이 구간 문구를 더한다(구간 사이 공백 한 칸) ──
        # offset: 이 구간 문구가 text 안에서 시작하는 위치
        source = raw.strip()
        if text:
            text += ' '
        offset = len(text)
        text += source

        # ── 3. 단어 단위 시도 ──
        # local: 이 구간에서 만든 단위, cursor: joined 안에서 지금 단어의 시작 위치, last: 앞 단어 끝 시각
        words = segment.get('words') or []
        joined = ''.join(word['word'] for word in words)
        local, cursor, last = [], 0, start
        if words and joined.strip() == source:
            leading = len(joined) - len(joined.lstrip())   # 첫 단어 앞 공백(원문에서는 strip 됨)
            for word in words:
                word_start, word_end = float(word['start']), float(word['end'])
                part = word['word']
                # joined 기준 위치를 source 기준 위치로 옮긴다(앞 공백만큼 당기고 범위 안으로 자른다).
                lo = max(0, cursor - leading)
                hi = min(len(source), cursor + len(part) - leading)
                # 단어 시각이 구간 안에 있고, 길이가 있으며, 시간순일 때만 믿는다.
                # 하나라도 어기면 이 구간의 단어 단위를 모두 버린다.
                if not (math.isfinite(word_start) and math.isfinite(word_end)
                        and start <= word_start < word_end <= end and word_start >= last):
                    local = []
                    break
                # ASR 단어가 한국어 어절의 일부일 수 있다. 어절 가운데를 끊지 않는다.
                # 앞 공백 없이 시작하는 단어는 앞 단위의 끝(문자 위치·시각)을 늘려 붙인다.
                if local and not part[:1].isspace():
                    local[-1].update(hi=offset + hi, end=word_end)
                # 공백으로 시작하는 단어(또는 첫 단어)는 새 단위를 연다. 공백뿐인 단어는 건너뛴다.
                elif hi > lo and source[lo:hi].strip():
                    local.append(dict(lo=offset + lo, hi=offset + hi, start=word_start, end=word_end,
                                      source=index))
                cursor += len(part)
                last = word_end
        # ── 4. 단어 단위가 구간 문구를 처음부터 끝까지 덮을 때만 채택, 아니면 구간 통째로 한 단위 ──
        if local and local[0]['lo'] == offset and local[-1]['hi'] == len(text):
            units.extend(local)
            modes.add('word')
        else:
            units.append(dict(lo=offset, hi=len(text), start=start, end=end, source=index))
            modes.add('segment')
    return text, units, modes

def is_protected_pair(left, right):
    """left 와 right 사이를 자막 경계로 끊으면 안 되는지.

    보호: 숫자 세기끼리("하나, 둘"), 서수("두 번째"), 시각·날짜 표현("3시 | 20분", "2026년 | 10월")

    호출: subtitle_reflow._boundaries (이웃한 두 원자의 문구를 넘긴다)
    입력: left·right - 원문 조각(바깥 공백은 여기서 지우고 본다)
    출력: True 면 두 조각을 같은 자막에 둔다. 단 1.2초 이상 휴지가 있으면 호출자가 보호를 푼다
          (subtitle_reflow._boundaries 가 그 경계를 hard 로 바꾸고 protected 를 끈다).
    영향: True 가 늘수록 _partition 이 고를 수 있는 끊는 자리가 줄어 자막이 길어지고, 보호된 구절이
          8초·48자를 넘으면 그 한도를 넘는 자막도 후보로 허용된다(subtitle_reflow._partition).
    주의: 문자열 모양만 보는 규칙이다. 형태소 분석을 쓰지 않으므로 "이" 같은 한 글자 조각도 숫자 세기로 본다
          (양쪽이 모두 숫자 세기 모양일 때만 보호하므로 영향이 작다).
    """
    left, right = left.strip(), right.strip()
    # 숫자 세기: 양쪽이 모두 _COUNT 와 일치해야 한다.
    if _COUNT.fullmatch(left) and _COUNT.fullmatch(right):
        return True
    # 서수("두 번째", "3번째"): '번째'로 끝나거나 '번째'로 시작하면 끊지 않는다
    if left.rstrip(',~').endswith('번째') or right.startswith('번째'):
        return True
    # ASR 단어 경계에 걸친 숫자 시각·날짜 표현은 함께 둔다.
    # 왼쪽: 숫자(+시·분·년·월)로 끝난다. 예: "3", "3시", "2026년"
    # 오른쪽: 숫자+단위(시·분·초·일·월)나 단위만으로 시작한다. 예: "20분", "10월", "시에"
    # 오른쪽은 re.match 라 시작 부분만 본다("시작" 처럼 '시'로 시작하는 일반 낱말도 왼쪽이 숫자로 끝나면 보호된다).
    return bool(re.search(r'\d+(?:시|분|년|월)?$', left)
                and re.match(r'(?:\d+(?:시|분|초|일|월)|시|분|초)', right))
