"""
json_text.py - 해시를 계산하거나 저장할 때 쓰는 "항상 같은 모양"의 JSON 문자열.

같은 값이면 항상 같은 문자열이 나와야 SHA256 해시(입력 해시·체크포인트 무결성·설정 지문)가 재현된다.
  canonical_json - 키를 정렬한다. 사전의 키 순서와 무관하게 같은 해시가 필요할 때(체크포인트, 고정 입력)
  compact_json   - 키 순서를 그대로 둔다. 목록·사전의 순서 자체가 의미인 자료(지문에 넣는 프롬프트·설정 목록 등)
둘 다 공백 없는 구분자, 한글을 그대로 두고(ensure_ascii=False), NaN·무한대는 거부한다.

쓰는 곳:
  canonical_json  analysis_schema(입력·스냅숏 해시), checkpoints(체크포인트 digest), reset_jobs(초기화 계획 plan_key·
                  reset_intents 저장)
  compact_json    question_generation·summary_generation(결과 지문 해시), summary_context(목차 해시),
                  analysis_topics(체크포인트 상태의 깊은 복사·JSON 저장 가능 검사), diagnostics(JSONL 한 줄)

왜 따로 있는가: 같은 json.dumps 옵션을 모듈마다 적으면 하나만 달라져도 해시가 어긋나 체크포인트·결과 재사용이
    조용히 깨진다. 옵션을 한곳에 묶어 둔다.

주의: batch_export_plan 의 plan_key 는 이 함수를 쓰지 않는다(기본 구분자로 만든 해시가 이미 고정되어 있다).
      옵션을 바꾸면 이미 저장된 해시·지문과 맞지 않게 된다(체크포인트 재개 불가, 결과 재생성).
의존: 표준 라이브러리 json 만
"""
import json   # 표준 라이브러리: 파이썬 값을 JSON 문자열로 바꾼다


def canonical_json(value):
    """value 를 키 정렬·공백 없는 JSON 문자열로 바꾼다.

    입력: value - JSON 으로 바꿀 수 있는 값(dict·list·str·숫자·bool·None)
    출력: str. 같은 내용이면 사전 키 순서와 무관하게 항상 같은 문자열이다.
    실패: NaN·무한대가 있으면 ValueError, JSON 으로 바꿀 수 없는 값이면 TypeError.
    """
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def compact_json(value):
    """value 를 키 순서 그대로, 공백 없는 JSON 문자열로 바꾼다.

    입력·실패: canonical_json 과 같다.
    출력: str. 사전 키는 넣은 순서대로 나온다(같은 내용이어도 키 순서가 다르면 다른 문자열이다).
    """
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
