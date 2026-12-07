"""
summary_fixtures.py - 요약 API·수명주기 회귀 테스트용 결정적(deterministic) 모델 응답.

역할: 프롬프트의 구간별 분석 결과(제목 + 구간 요약) 목록을 읽어 {summary, tags} 스키마에 "형식상 유효한" 응답을 만든다.
  - summary : 제목·구간 요약 문장을 이어 붙이고, 3문장 미만이면 채우고 10문장을 넘으면 묶는다.
  - tags    : 제목의 어절 중복 없이 최대 10개.
왜: 이 대역은 전송·수명주기·저장 경로를 검증하기 위한 것이지, 생성 품질을 흉내 내지 않는다.
    실제 품질 판정은 run_summary_quality.py 와 사람 검토가 맡는다.
문장 분리는 제품과 같은 Kiwi(sentence_segmentation.kiwi_analyzer)를 쓴다.

다른 파일이 import 하는 이름이라 바꾸면 안 된다: answer (test_summary, run_analysis_browser.
  test_whitebox_core_summary 는 test_summary 를 거쳐 쓴다)
프롬프트 형식 의존: backend/app/summary_generation.py 의 요약 템플릿('[구간별 분석 결과 (제목 + 요약)]' 머리와
  '전체 영상 길이' 꼬리)과 cascade 줄 모양. 템플릿 문구가 바뀌면 answer 의 split 이 실패한다.
"""
import re   # cascade 줄에서 제목 뽑기


MIN_SUMMARY_SENTENCES = 3   # 요약 프롬프트의 목표 '200~500자 한 문단'에 맞춘 임의의 하한
MAX_SUMMARY_SENTENCES = 10  # 같은 목표의 상한(제품은 문장 수를 합격 기준으로 쓰지 않는다)
CASCADE_LINE = re.compile(r'^\d+\. \[[\d:]+ ~ [\d:]+\] (.+)$', re.M)   # "1. [00:00:00 ~ 00:00:09] 제목"


def answer(prompt, schema):
    """프롬프트와 응답 스키마를 받아 그 스키마에 맞는 응답 dict 를 돌려준다. 모르는 스키마면 AssertionError."""
    properties = schema['properties']
    if 'summary' not in properties or 'tags' not in properties:
        raise AssertionError('Unexpected summary output schema')
    from backend.app.sentence_segmentation import kiwi_analyzer   # 호출 시점 import: Kiwi 로딩은 무겁다
    # 템플릿 머리와 꼬리 사이의 cascade 목록만 잘라 낸다.
    body = prompt.split('[구간별 분석 결과 (제목 + 요약)]\n', 1)[1].split('\n\n전체 영상 길이', 1)[0]
    titles = CASCADE_LINE.findall(body)
    rows = [line.strip() for line in body.split('\n') if line.strip()]
    sentences = (
        sentence.text.rstrip('. ') + '.'
        for row in rows
        for sentence in kiwi_analyzer().split_into_sents(CASCADE_LINE.sub(r'\1', row), return_tokens=True)
    )
    texts = list(dict.fromkeys(sentences))  # 순서를 지키며 중복 문장 제거
    # 테스트 대역은 전송·수명주기만 검증하며, 생성 품질을 흉내 내지 않는다.
    if len(texts) < MIN_SUMMARY_SENTENCES:
        texts.insert(0, '이 강의는 ' + (titles[0] if titles else '목차') + '의 내용을 다룹니다.')
    if len(texts) < MIN_SUMMARY_SENTENCES:
        texts.append('자료의 내용을 확인합니다.')
    if len(texts) > MAX_SUMMARY_SENTENCES:
        texts = merge_into_groups(texts, MAX_SUMMARY_SENTENCES)
    # 제목 어절을 순서대로 중복 없이 최대 10개. 제목이 없으면 '목차' 하나.
    tags = list(dict.fromkeys(word for title in titles for word in title.split()))[:10] or ['목차']
    return dict(summary=' '.join(texts), tags=tags)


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
