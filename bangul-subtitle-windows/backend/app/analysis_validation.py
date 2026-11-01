"""
analysis_validation.py - 모델 출력과 목차 결과를 "기계적으로" 검증하는 공용 함수.

의미가 맞는지(요약이 사실인지)를 채점하지는 않는다. 아래처럼 확실히 틀린 것만 거른다.
  - closed(): 모델 JSON이 정해진 구조·타입과 정확히 같은지 (여분 필드·형 변환 불허)
  - check_evidence(): 생성 문구의 숫자·단위·한자가 근거 원문에 실제로 있는지
  - validate_coverage(): 목차들이 원문 자막을 빠짐없이, 순서대로, 한 번씩 소유하는지
  - korean(): 원문이 한국어면 생성 문구도 한국어인지(번역·새 문자 체계 금지)

호출: analysis_topics(목차·제목), analysis_anchor(제목 검사), summary_context 등
"""
import json
import re

from .errors import DomainError


def fail(code, message, *, details=None):
    """오류 코드가 붙은 409 DomainError 를 던진다. code 는 화면·진단 로그·재시도 판단에 쓰인다."""
    error = DomainError(message, 409, code=code)
    if details is not None:
        error.diagnostics = details
    raise error


def closed(model, value):
    """value 를 pydantic 모델 model 로 엄격하게 검증해 돌려준다.

    JSON 으로 한 번 바꿔 검증하므로 배열은 불변 tuple 로 받고, "1" → 1 같은 형 변환은 하지 않는다.
    실패하면 OUTPUT_INVALID (제목 생성은 이 코드를 보고 한 번 재시도한다).
    """
    try:
        return model.model_validate_json(json.dumps(value, ensure_ascii=False, allow_nan=False), strict=True)
    except (ValueError, TypeError, OverflowError, RecursionError):
        fail('OUTPUT_INVALID', '모델의 분석 구조·타입을 검증하지 못했습니다.')


# 숫자와 그 뒤의 단위 한 덩어리. 예: "3", "1,500", "2.5kg", "30 퍼센트", "12개월"
NUMBER = re.compile(
    r'(?<![\d.])\d+(?:,\d{3})*(?:\.\d+)?'
    r'(?:\s*(?:퍼센트|킬로그램|밀리미터|킬로미터|시간|개월|분|초|년|월|일|명|개|회|배|도|세|원'
    r'|%|kg|mm|cm|km|mL|ml|mg|℃|°C|m|g|L))?'
    r'(?!\d)')

HAN = re.compile(r'[㐀-鿿]')  # 한자(CJK 통합 한자 + 확장 A)


def numbers(text):
    """text 안의 숫자·단위 표기 집합(공백 제거, 대소문자 무시)."""
    return {re.sub(r'\s+', '', match.group()).casefold() for match in NUMBER.finditer(text)}


def check_evidence(text, ids, allowed):
    """생성 문구 text 가 근거 자막 ids 범위를 벗어난 숫자·한자를 쓰지 않았는지 확인한다.

    입력: text - 모델이 만든 제목 등, ids - 근거 자막 ID 목록, allowed - {자막 ID: 자막} 허용 범위
    왜:  모델이 원문에 없는 숫자("3단계")나 한자를 지어내는 것을 막는다. 화면 제목은 원문과 대조 가능한 초안이어야 한다.
    """
    if len(set(ids)) != len(ids) or any(segment_id not in allowed for segment_id in ids):
        fail('EVIDENCE_OUTSIDE', '분석 결과의 원문 근거가 소유 범위와 맞지 않습니다.')
    source = ' '.join(allowed[segment_id].text for segment_id in ids)
    if not set(HAN.findall(text)).issubset(set(HAN.findall(source))):
        fail('UNSUPPORTED_SCRIPT', '분석 문구에 원문에서 확인할 수 없는 한자 표기가 있습니다.')
    if not numbers(text).issubset(numbers(source)):
        fail('UNSUPPORTED_NUMBER', '분석 문구의 숫자·단위가 원문 근거와 맞지 않습니다.')


def validate_coverage(chapters, segments):
    """목차들의 owned_segment_ids 를 이어 붙이면 내용 있는 원문 자막 ID 전체와 같아야 한다.

    그리고 각 목차의 start_ms/end_ms 는 소유한 첫 자막의 시작, 마지막 자막의 끝과 같아야 한다.
    """
    expected = [segment.id for segment in segments if segment.text.strip()]
    actual = [segment_id for chapter in chapters for segment_id in chapter['owned_segment_ids']]
    if actual != expected:
        fail('PARTITION_INCOMPLETE', '목차의 전체 원문 소유 범위를 검증하지 못했습니다.')
    by_id = {segment.id: segment for segment in segments}
    for chapter in chapters:
        rows = [by_id[segment_id] for segment_id in chapter['owned_segment_ids']]
        # W21: 소유 구간이 빈 목차는 IndexError 대신 TIME_MISMATCH
        if not rows or chapter['start_ms'] != rows[0].start_ms or chapter['end_ms'] != rows[-1].end_ms:
            fail('TIME_MISMATCH', '목차 시각이 원문 소유 범위와 맞지 않습니다.')


HANGUL = re.compile('[가-힣]')
LATIN_WORD = re.compile('[A-Za-z]+')                       # 예: "API", "CPU"
KANA_OR_CYRILLIC = re.compile('[぀-ヿЀ-ӿ]')   # 예: "ひらがな", "Привет"


def korean(text, rows):
    """원문이 한국어면 text 도 한국어여야 한다. 원문에 있던 영문 약어만 허용한다.

    호출: analysis_topics.validate_new_chapters, analysis_anchor(제목 검사 → 실패 시 대체 제목)
    실패: LANGUAGE_INVALID (번역·새 문자 체계 도입)
    """
    source = ' '.join(segment.text for segment in rows)
    if HANGUL.search(source):
        allowed = set(LATIN_WORD.findall(source))
        if (not HANGUL.search(text) or KANA_OR_CYRILLIC.search(text)
                or not set(LATIN_WORD.findall(text)).issubset(allowed)):
            fail('LANGUAGE_INVALID', '제목과 요약은 번역 없이 한국어로 작성해야 합니다.')
