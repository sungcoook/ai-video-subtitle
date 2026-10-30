"""
json_text.py - 해시를 계산하거나 저장할 때 쓰는 "항상 같은 모양"의 JSON 문자열.

같은 값이면 항상 같은 문자열이 나와야 SHA256 해시(입력 해시·체크포인트 무결성·설정 지문)가 재현된다.
  canonical_json - 키를 정렬한다. 사전의 키 순서와 무관하게 같은 해시가 필요할 때(체크포인트, 고정 입력)
  compact_json   - 키 순서를 그대로 둔다. 모델 프롬프트에 넣는 자료처럼 순서 자체가 의미일 때
둘 다 공백 없는 구분자, 한글을 그대로 두고(ensure_ascii=False), NaN·무한대는 거부한다.

주의: batch_export_plan 의 plan_key 는 이 함수를 쓰지 않는다(기본 구분자로 만든 해시가 이미 고정되어 있다).
"""
import json


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def compact_json(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
