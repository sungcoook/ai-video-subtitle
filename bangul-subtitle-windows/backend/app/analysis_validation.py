"""
analysis_validation.py - 모델 출력과 목차 결과를 "기계적으로" 검증하는 공용 함수.

의미가 맞는지(요약이 사실인지)를 채점하지는 않는다. 아래처럼 확실히 틀린 것만 거른다.
  - closed(): 모델 JSON이 정해진 구조·타입과 정확히 같은지 (여분 필드·형 변환 불허)
  - check_evidence(): 생성 문구의 숫자·단위·한자가 근거 원문에 실제로 있는지
  - validate_coverage(): 목차들이 원문 자막을 빠짐없이, 순서대로, 한 번씩 소유하는지
  - korean(): 원문이 한국어면 생성 문구도 한국어인지(번역·새 문자 체계 금지)
  - fail(): 위 검사들이 실패를 알리는 공통 방법(오류 코드가 붙은 409 DomainError)

전체 흐름에서의 위치:
  목차 생성(analysis_topics: 제목 검사·목차 검증), 결과 조립과 km101 투영(analysis_compat: closed),
  요약 입력 준비(summary_context: validate_coverage)가 부른다. fail 은 analysis_anchor·summary_context·summary_generation·
  question_generation 도 자기 검증 실패를 알릴 때 쓴다.
  실패는 실행 행의 error·error_code 로 저장되어 화면에 보인다(Analyses.execute, 요약·문제 서비스도 같다).

핵심 원칙:
  - 순수 함수다. DB·파일·모델을 건드리지 않는다.
  - 오류 문구는 화면에 그대로 보인다. 자막 본문이나 모델 출력을 문구에 넣지 않는다.
  - 검사는 보수적이다. 원문에서 글자 그대로 확인되지 않는 숫자·한자·외국어는 틀린 것으로 본다.

의존: errors.DomainError
  이 파일을 쓰는 모듈: analysis_topics(check_evidence·korean·validate_coverage·fail), analysis_compat(closed·fail),
    analysis_anchor·summary_generation·question_generation(fail), summary_context(validate_coverage·fail)
"""
import json   # closed: 값을 JSON 문자열로 바꿔 pydantic 의 엄격한 JSON 검증에 넘긴다
import re     # 숫자·단위, 한자, 한글·영문·가나·키릴 문자 범위 찾기

from .errors import DomainError   # 상태 코드·오류 코드가 붙는 앱 공통 예외(화면에 message 가 그대로 보인다)


def fail(code, message, *, details=None):
    """오류 코드가 붙은 409 DomainError 를 던진다. code 는 화면·진단 로그·재시도 판단에 쓰인다.

    입력: code - 기계용 코드(예: OUTPUT_INVALID), message - 화면에 그대로 보일 한국어 문구
          details - 진단용 사전(선택). 예외의 diagnostics 속성으로 붙고, summary_service 가 진단 기록에 남긴다.
                    개수·타입 같은 값만 넣는다(본문을 넣지 않는다).
    출력: 없음(항상 예외). 그래서 호출 뒤의 코드는 실행되지 않는다.
    """
    error = DomainError(message, 409, code=code)
    if details is not None:
        error.diagnostics = details
    raise error


def closed(model, value):
    """value 를 pydantic 모델 model 로 엄격하게 검증해 돌려준다.

    JSON 으로 한 번 바꿔 검증하므로 배열은 불변 tuple 로 받고, "1" → 1 같은 형 변환은 하지 않는다.
    실패하면 OUTPUT_INVALID.

    호출: analysis_compat.km101 (Km101Projection 검증).
    입력: model - analysis_schema.FrozenContract 하위 클래스, value - dict·list 로 된 값
    출력: 검증된 모델 인스턴스(frozen). 호출자가 model_dump(mode='json') 으로 다시 사전으로 만든다.
    주의: allow_nan=False 라 NaN·무한대가 들어 있으면 json.dumps 가 ValueError 를 내고 OUTPUT_INVALID 가 된다.
          pydantic 오류 내용(어느 필드가 틀렸는지)은 문구에 싣지 않는다.
    """
    try:
        return model.model_validate_json(json.dumps(value, ensure_ascii=False, allow_nan=False), strict=True)
    except (ValueError, TypeError, OverflowError, RecursionError):
        fail('OUTPUT_INVALID', '모델의 분석 구조·타입을 검증하지 못했습니다.')


# 숫자와 그 뒤의 단위 한 덩어리. 예: "3", "1,500", "2.5kg", "30 퍼센트", "12개월"
#   (?<![\d.])        - 앞이 숫자·점이 아닐 때만 시작한다("2.5" 의 "5" 를 따로 잡지 않는다)
#   \d+(?:,\d{3})*    - 정수부. 천 단위 쉼표 허용
#   (?:\.\d+)?        - 소수부(선택)
#   (?:\s*(단위))?    - 공백을 사이에 둘 수 있는 단위 하나(선택). 긴 단위가 앞에 있어 "개월" 이 "개" 보다, "mm" 가 "m" 보다 먼저 맞는다
#   (?!\d)            - 뒤에 숫자가 이어지면 맞지 않는다
# 단위가 붙으면 숫자와 단위를 한 덩어리로 비교한다. 원문이 "3개" 인데 제목이 "3명" 이면 다른 값으로 본다.
# 한글 수사("세 가지")와 목록에 없는 단위는 다루지 않는다(숫자만 잡힌다).
NUMBER = re.compile(
    r'(?<![\d.])\d+(?:,\d{3})*(?:\.\d+)?'
    r'(?:\s*(?:퍼센트|킬로그램|밀리미터|킬로미터|시간|개월|분|초|년|월|일|명|개|회|배|도|세|원'
    r'|%|kg|mm|cm|km|mL|ml|mg|℃|°C|m|g|L))?'
    r'(?!\d)')

HAN = re.compile(r'[㐀-鿿]')  # 한자(CJK 통합 한자 + 확장 A)


def numbers(text):
    """text 안의 숫자·단위 표기 집합(공백 제거, 대소문자 무시).

    예: "약 30 퍼센트, 2.5KG" → {"30퍼센트", "2.5"} (대문자 KG 는 단위 목록에 없어 숫자만 남는다),
        "12개월 동안 3회" → {"12개월", "3회"}.
    호출: check_evidence(생성 문구와 근거 원문 양쪽에 같은 규칙을 적용해 집합을 비교한다).
    주의: "1,500" 과 "1500" 은 서로 다른 표기로 본다(쉼표를 지우지 않는다).
          단위 일치는 대소문자를 가리고 casefold 는 일치한 뒤에 한다. 그래서 원문 "2.5kg" 은 {"2.5kg"}, 제목 "2.5KG" 는
          {"2.5"} 가 되어 서로 다른 값으로 본다.
    """
    return {re.sub(r'\s+', '', match.group()).casefold() for match in NUMBER.finditer(text)}


def check_evidence(text, ids, allowed):
    """생성 문구 text 가 근거 자막 ids 범위를 벗어난 숫자·한자를 쓰지 않았는지 확인한다.

    입력: text - 모델이 만든 제목 등, ids - 근거 자막 ID 목록, allowed - {자막 ID: 자막} 허용 범위
    왜:  모델이 원문에 없는 숫자("3단계")나 한자를 지어내는 것을 막는다. 화면 제목은 원문과 대조 가능한 초안이어야 한다.
    호출: analysis_topics(LABEL 제목 채택 전 validate_title, snap 뒤 settle_title, 목차 검증 validate_new_chapters).
          사용자가 고친 목차(edited=True)에는 부르지 않는다.
    실패(모두 409): EVIDENCE_OUTSIDE(근거 ID 가 중복되거나 허용 범위 밖), UNSUPPORTED_SCRIPT(원문에 없는 한자),
                    UNSUPPORTED_NUMBER(원문에 없는 숫자·단위 표기).
    한계: 글자 집합만 비교한다. 숫자가 원문에 있기만 하면 뜻이 달라도 통과한다(의미는 채점하지 않는다).
    """
    # 1) 근거 ID 가 중복 없이 모두 허용 범위(그 목차가 소유한 자막) 안에 있어야 한다.
    if len(set(ids)) != len(ids) or any(segment_id not in allowed for segment_id in ids):
        fail('EVIDENCE_OUTSIDE', '분석 결과의 원문 근거가 소유 범위와 맞지 않습니다.')
    source = ' '.join(allowed[segment_id].text for segment_id in ids)
    # 2) 생성 문구의 한자는 낱자 단위로 모두 근거 자막에 있어야 한다.
    # 3) 숫자·단위 표기도 numbers() 로 뽑은 덩어리 단위로 모두 근거 자막에 있어야 한다.
    if not set(HAN.findall(text)).issubset(set(HAN.findall(source))):
        fail('UNSUPPORTED_SCRIPT', '분석 문구에 원문에서 확인할 수 없는 한자 표기가 있습니다.')
    if not numbers(text).issubset(numbers(source)):
        fail('UNSUPPORTED_NUMBER', '분석 문구의 숫자·단위가 원문 근거와 맞지 않습니다.')


def validate_coverage(chapters, segments):
    """목차들의 owned_segment_ids 를 이어 붙이면 내용 있는 원문 자막 ID 전체와 같아야 한다.

    그리고 각 목차의 start_ms/end_ms 는 소유한 첫 자막의 시작, 마지막 자막의 끝과 같아야 한다.

    호출: analysis_topics.validate_new_chapters(새 목차·사용자가 고친 목차), summary_context(요약 입력 준비).
    입력: chapters - [{'owned_segment_ids', 'start_ms', 'end_ms', ...}], segments - SourceSnapshot.segments
    실패(409): PARTITION_INCOMPLETE(빠짐·중복·순서 바뀜·빈 자막 소유), TIME_MISMATCH(시각이 소유 범위와 다름).
    """
    # 1) 목록 비교 하나로 빠짐·중복·순서 바뀜을 모두 잡는다. 빈 줄(공백뿐인 자막)은 어느 목차도 소유하지 않는다.
    expected = [segment.id for segment in segments if segment.text.strip()]
    actual = [segment_id for chapter in chapters for segment_id in chapter['owned_segment_ids']]
    if actual != expected:
        fail('PARTITION_INCOMPLETE', '목차의 전체 원문 소유 범위를 검증하지 못했습니다.')
    # 2) 목차 시각은 소유한 첫 자막의 시작 ms ~ 마지막 자막의 끝 ms 와 정확히 같아야 한다(정수 ms 비교).
    by_id = {segment.id: segment for segment in segments}
    for chapter in chapters:
        rows = [by_id[segment_id] for segment_id in chapter['owned_segment_ids']]
        # 막는 결함(W21): 소유 구간이 빈 목차에서 rows[0] 이 IndexError 를 냈다. TIME_MISMATCH 로 알린다.
        if not rows or chapter['start_ms'] != rows[0].start_ms or chapter['end_ms'] != rows[-1].end_ms:
            fail('TIME_MISMATCH', '목차 시각이 원문 소유 범위와 맞지 않습니다.')


# korean() 이 쓰는 문자 범위.
#   HANGUL           - 완성형 한글 음절(U+AC00~U+D7A3). 자모만 따로 쓴 글자(ㄱ, ㅏ)는 한글로 세지 않는다
#   LATIN_WORD       - 영문자가 이어진 한 덩어리. 대소문자를 구분해 비교한다("api" 와 "API" 는 다른 낱말)
#   KANA_OR_CYRILLIC - 히라가나·가타카나(U+3040~U+30FF)와 키릴 문자(U+0400~U+04FF)
HANGUL = re.compile('[가-힣]')
LATIN_WORD = re.compile('[A-Za-z]+')                       # 예: "API", "CPU"
KANA_OR_CYRILLIC = re.compile('[぀-ヿЀ-ӿ]')   # 예: "ひらがな", "Привет"


def korean(text, rows):
    """원문이 한국어면 text 도 한국어여야 한다. 원문에 있던 영문 약어만 허용한다.

    호출: analysis_topics(validate_new_chapters, 제목 검사 validate_title·settle_title → 실패 시 대체 제목)
    실패: LANGUAGE_INVALID (번역·새 문자 체계 도입)
    입력: text - 모델이 만든 제목, rows - 그 목차가 소유한 자막들(text 속성을 읽는다)
    통과 조건(원문에 한글이 한 글자라도 있을 때만 검사한다):
      text 에 한글이 있다 / 가나·키릴 문자가 없다 / text 의 영문 낱말이 모두 원문에 같은 철자로 있다.
    주의: 원문에 한글이 전혀 없으면(외국어 강의 구간) 아무 검사도 하지 않고 통과한다.
          한자는 여기서 보지 않는다(check_evidence 가 본다).
    """
    source = ' '.join(segment.text for segment in rows)
    if HANGUL.search(source):
        # 원문에 나온 영문 낱말만 허용한다. 예: 원문에 "API" 가 있으면 제목의 "API" 는 통과, "REST" 는 실패.
        allowed = set(LATIN_WORD.findall(source))
        if (not HANGUL.search(text) or KANA_OR_CYRILLIC.search(text)
                or not set(LATIN_WORD.findall(text)).issubset(allowed)):
            fail('LANGUAGE_INVALID', '제목과 요약은 번역 없이 한국어로 작성해야 합니다.')
