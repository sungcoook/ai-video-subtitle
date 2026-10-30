"""
summary_fixtures.py - 요약 API·수명주기 회귀 테스트용 결정적(deterministic) 모델 응답.

역할: 프롬프트의 자료 JSON 을 읽어 요약 단계 스키마별로 "형식상 유효한" 응답을 만든다.
  - 'note'     : 목차별 메모. 자료 문장 중 앞 4개를 이어 붙인다.
  - 'summary'  : 최종 요약. 문장이 3개 미만이면 채우고, 10개를 넘으면 10문장 이하로 묶는다.
  - 'selected' : 항목 선택. 스키마의 maxItems 만큼 앞에서 자르고, topics 가 있으면 enum 앞 3개를 고른다.
왜: 이 대역은 전송·수명주기·저장 경로를 검증하기 위한 것이지, 생성 품질을 흉내 내지 않는다.
    실제 품질 판정은 run_summary_quality.py 와 사람 검토가 맡는다.
문장 분리는 제품과 같은 Kiwi(sentence_segmentation.kiwi_analyzer)를 쓴다.

다른 파일이 import 하는 이름이라 바꾸면 안 된다: answer (test_summary, run_analysis_browser)
"""
import json


MIN_SUMMARY_SENTENCES = 3   # 요약 프롬프트의 목표 '3~10문장'(summary_generation)에 맞춘 하한
MAX_SUMMARY_SENTENCES = 10  # 같은 목표의 상한(제품은 문장 수를 합격 기준으로 쓰지 않는다)
NOTE_SENTENCES = 4          # 목차 메모에 담을 문장 수(임의의 작은 값).


def answer(prompt, schema):
    """프롬프트와 응답 스키마를 받아 그 스키마에 맞는 응답 dict 를 돌려준다. 모르는 스키마면 AssertionError."""
    properties = schema['properties']
    if 'summary' in properties or 'note' in properties:
        from backend.app.sentence_segmentation import kiwi_analyzer
        marker = '목차별 내부 요약:\n' if 'summary' in properties else '자료:\n'
        rows = json.JSONDecoder().raw_decode(prompt.split(marker)[1])[0]
        sentences = (
            sentence.text.rstrip('. ') + '.'
            for row in rows
            for sentence in kiwi_analyzer().split_into_sents(row['text'], return_tokens=True)
        )
        texts = list(dict.fromkeys(sentences))  # 순서를 지키며 중복 문장 제거
        if 'note' in properties:
            return dict(note=' '.join(texts[:NOTE_SENTENCES]))
        # 테스트 대역은 전송·수명주기만 검증하며, 생성 품질을 흉내 내지 않는다.
        if len(texts) < MIN_SUMMARY_SENTENCES:
            texts.insert(0, '이 강의는 ' + rows[0]['title'] + '의 내용을 다룹니다.')
        if len(texts) < MIN_SUMMARY_SENTENCES:
            texts.append('자료의 내용을 확인합니다.')
        if len(texts) > MAX_SUMMARY_SENTENCES:
            texts = merge_into_groups(texts, MAX_SUMMARY_SENTENCES)
        return dict(summary=' '.join(texts))
    if 'selected' in properties:
        rows = json.JSONDecoder().raw_decode(prompt.split('자료:\n')[1])[0]
        limits = properties['selected']['properties']
        selected = {key: values[:limits[key]['maxItems']] for key, values in rows.items()}
        result = dict(selected=selected)
        if 'topics' in properties:
            result['topics'] = properties['topics']['items']['enum'][:3]
        return result
    raise AssertionError('Unexpected summary output schema')


def merge_into_groups(texts, count):
    """문장들을 count 개 이하의 묶음으로 잇는다. 묶음 안 문장은 '이고'로 연결하고 마지막만 마침표로 끝낸다."""
    size = (len(texts) + count - 1) // count
    groups = []
    for start in range(0, len(texts), size):
        group = texts[start:start + size]
        joined = ' '.join(
            text.rstrip('. ') + ('이고' if index < len(group) - 1 else '.')
            for index, text in enumerate(group)
        )
        groups.append(joined)
    return groups
