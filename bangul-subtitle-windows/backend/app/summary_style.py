"""
summary_style.py - 목차 구간 요약과 전체 요약의 문체를 맞춘다: 해라체(~한다) 통일, '본 영상은' 같은 지칭어·'홍길동 교수는' 같은 강사 주어 시작 제거.

전체 흐름에서의 위치:
  analysis_anchor.plan_chapters 의 LABEL(구간 요약)과 summary_generation.generate(전체 요약)가 모델 답을 받은 뒤
  tidy 로 넘긴다. 생성 프롬프트는 바꾸지 않았다: 전체 요약 지시문에 문체 규칙을 넣자 실제 4B 실행에서 요약이
  목차 요약 문장을 그대로 이어 붙여 890자가 됐다(규칙 없는 지시문은 같은 목차로 428자, 그대로 옮긴 문장 0개).

왜(2026-11-13 사용자 지시): 같은 영상 안에서도 요약이 '~합니다'와 '~한다'로 섞였고, 구간 요약 대부분이
    '본 구간은'·'본 영상은'·'이 구간은'으로 시작했다(사용자 DB 의 구간 요약 85개 중 36개가 지칭어로 시작,
    문장 끝은 '~합니다'류가 '~한다'류만큼 많았다).

방법: 문장 끝 존댓말 어미(ㅂ니다·습니다·어요 등)를 Kiwi 형태소 분석으로 바꾼다. 앞 형태소가 동사(VV·XSV·VX)면 'ㄴ다/는다',
    형용사·지정사(VA·XSA·VCP·VCN)·선어말 어미(었·겠)·있다/없다 뒤면 '다'를 붙이고 Kiwi join 으로 활용형을 만든다
    ('설명합니다→설명한다', '중요합니다→중요하다', '먹습니다→먹는다', '과정입니다→과정이다'). 모르는 형태(명령·의문 등)는 그대로 둔다.
    지칭어 시작은 규칙으로 뗀다(떼어도 문장이 성립한다).
    처음에는 모델에게 문체만 고쳐 쓰게 다시 물었는데, 실제 4B 실행에서 구간 9개 모두 다시 묻느라 약 7분이 늘고
    문장이 잘게 쪼개지며 한 구간은 고친 뒤에도 '~합니다'가 남아 이 방식으로 바꿨다(ENGINEERING 7.1).
의존: sentence_segmentation.kiwi_analyzer (Kiwi, 이미 쓰는 의존성)
"""
import re

from .sentence_segmentation import kiwi_analyzer, kiwi_lock

# 해라체로 바꾸는 문장 끝 존댓말 어미(Kiwi 형태). ㅂ니까(의문)·ㅂ시다(청유)·세요(높임 명령)는 바꾸지 않는다.
POLITE = {'ᆸ니다', '습니다', '읍니다', '어요', '아요', '여요', '에요', '예요'}
VERB_TAGS = ('VV', 'XSV', 'VX')                 # 'VV-I'(불규칙)도 VV 로 시작한다
PLAIN_TAGS = ('VA', 'XSA', 'VCP', 'VCN', 'EP')  # 형용사·지정사·선어말 어미 뒤는 '다'
EXISTENCE = {'있', '없', '계시'}                 # 동사로 분석돼도 '있는다'가 아니라 '있다'
# 문장 첫머리의 지칭어. 예: "본 영상은 ", "이 구간에서는 ", "해당 목차는 ", "영상은 ", "강의는 "
# 지시어 없는 "영상"·"강의"는 은·는·에서는만 뗀다("영상에서 본 장면을…"의 '영상에서'는 내용이다).
LEAD = re.compile(r'(?:(?:본|이|해당|이번)\s*(?:영상|동영상|구간|목차|강의|강좌|교육|자료|교재|부분|챕터)'
                  r'(?:에서는|에서|은|는)|(?:동?영상|강의|강좌)(?:에서는|은|는))\s+')
# 문장 첫머리의 강의하는 사람 주어(2026-11-13 사용자 지시). 예: "홍길동 교수는 ", "김 강사가 ", "교수님은 ", "강의자는 "
# 이름은 강사를 가리키는 말 앞의 두 낱말까지로 본다. 이름만 있는 주어('최석용이')는 내용 속 인물('칸트가')과 구별할 수 없어 두고,
# 바로 뒤가 꾸미는 말이면('이도상 차장이 진행한 과정을…', '강사는 중요한 점을…') 떼면 문장이 깨지므로 두지 않는다.
PERSON = re.compile(r'(?:[가-힣A-Za-z]+\s+){0,2}(?:교수|강사|강의자|강연자|발표자|연사|화자|진행자|교사|선생)님?'
                    r'(?:께서는|께서|은|는|이|가)\s+(?!\S*(?:하는|되는|있는|[한된인할던])\s)')
# 문장 끝(숫자 소수점 제외). 예: "…입니다. 다음" 의 '.', "3.5" 의 '.' 는 제외
SENTENCE_END = re.compile(r'[.!?。！？](?!\d)(?=\s|$)')


def plain_endings(text):
    """문장 끝 존댓말 어미를 해라체로 바꾼다. 어미와 그 앞 용언 줄기만 바꾸고 나머지 글자는 그대로 둔다."""
    kiwi = kiwi_analyzer()
    edits = []
    with kiwi_lock:   # Worker 의 요약 보정과 API 스레드의 자막 정리가 같은 Kiwi 를 쓴다
        tokens = kiwi.tokenize(text)
        for index, token in enumerate(tokens):
            if token.tag != 'EF' or token.form not in POLITE or index == 0:
                continue
            stem = index - 1
            while stem > 0 and tokens[stem].tag == 'EP' and tokens[stem].form != '시':
                stem -= 1
            if tokens[index - 1].tag == 'EP' and tokens[index - 1].form == '시':
                continue   # '하세요'·'하십니다' 같은 높임은 바꾸지 않는다(요약에 드묾)
            head = tokens[stem]
            if index - 1 > stem or head.tag.startswith(PLAIN_TAGS) or head.form in EXISTENCE:
                ending = '다'
            elif head.tag.startswith(VERB_TAGS):
                ending = 'ᆫ다'   # Kiwi 가 받침에 따라 'ㄴ다/는다'로 맞춘다
            else:
                continue
            morphs = [(t.form, t.tag) for t in tokens[stem:index]] + [(ending, 'EF')]
            edits.append((head.start, token.start + token.len, kiwi.join(morphs)))
    for start, end, value in reversed(edits):
        text = text[:start] + value + text[end:]
    return text


def strip_leads(text):
    """각 문장 첫머리의 지칭어·강사 주어를 뗀다. 예: "본 영상은 마케팅을 설명한다." → "마케팅을 설명한다."
    "본 강의에서 김 교수는 …"처럼 이어 나오면 둘 다 뗀다."""
    return re.sub(rf'(^|(?<=[.!?…]\s))(?:{LEAD.pattern}|{PERSON.pattern})+', r'\1', text).strip()


def tidy(text):
    """존댓말 어미를 해라체로 바꾸고 지칭어 시작을 뗀다. 빈 글은 빈 글."""
    text = text.strip()
    return strip_leads(plain_endings(text)) if text else text


def clip_sentences(text, limit):
    """limit 글자 안에 드는 앞 문장들만 남긴다. 문장 중간에서 자르지 않는다.

    왜(2026-11-17 사용자 보고): 소형 모델은 '150자 이내' 지시를 자주 넘겼고, 글자 수로 자르니 요약이 낱말 중간에서 끊겨
    생성하다 멈춘 것처럼 보였다. 첫 문장부터 limit 보다 길면 첫 문장은 남긴다(끊긴 글보다 긴 한 문장이 낫다).
    문장 끝이 하나도 없으면 그대로 둔다(길이는 응답 스키마의 maxLength 가 막는다).
    """
    if len(text) <= limit:
        return text
    ends = [match.end() for match in SENTENCE_END.finditer(text)]
    if not ends:
        return text
    fit = [end for end in ends if end <= limit]
    return text[:fit[-1] if fit else ends[0]].strip()
