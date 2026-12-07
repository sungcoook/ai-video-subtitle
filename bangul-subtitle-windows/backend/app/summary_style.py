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
    대안(택하지 않음): 모델에게 문체만 고쳐 쓰게 다시 묻는 방식. 실제 4B 실행에서 구간 9개 모두 다시 묻느라 약 7분이
    늘고 문장이 잘게 쪼개지며 한 구간은 고친 뒤에도 '~합니다'가 남았다(ENGINEERING 7.1).

핵심 원칙:
  1. 모델을 부르지 않는다. 규칙(정규식)과 Kiwi 형태소 분석만 쓰므로 같은 글이면 늘 같은 결과다.
  2. 확실한 경우만 바꾼다. 모르는 어미·높임(시)·명령·의문·청유, 직함 없는 사람 이름 주어는 그대로 둔다.
  3. 내용은 손대지 않는다. 문장 끝 어미와 문장 첫머리 지칭어·강사 주어만 바꾸고, 길이는 문장 단위로만 줄인다.
  한계: 규칙이 잡는 꼴만 고친다. 사람이 결과 문체를 채점한 적은 없고 tests/test_summary_style.py 의 예문으로만 고정돼 있다.
  이 파일의 규칙은 요약·목차 설정 지문에 직접 들어가지 않는다. 규칙을 바꾸면 호출 쪽 PIPELINE 번호를 올려야
  저장된 결과가 낡은 것으로 표시된다(summary_generation.PIPELINE, analysis_topics.PIPELINE_V2).

주요 공개 함수:
    tidy(text)                  - 해라체 통일 + 문장 첫머리 지칭어·강사 주어 제거
    clip_sentences(text, limit) - limit 글자 안에 드는 앞 문장들만 남긴다
    plain_endings(text) / strip_leads(text) - tidy 의 두 단계
    SENTENCE_END                - 문장 끝 정규식(summary_generation.sentence_count 도 쓴다)

의존: sentence_segmentation.kiwi_analyzer·kiwi_lock (Kiwi, 이미 쓰는 의존성. 분석기 하나를 스레드들이 잠금으로 나눠 쓴다)
      이 파일을 쓰는 모듈: analysis_anchor(구간 요약), summary_generation(전체 요약)
"""
import re   # 지칭어·강사 주어·문장 끝 정규식

# kiwi_analyzer: 앱 전체가 함께 쓰는 Kiwi 형태소 분석기(kiwipiepy)를 돌려준다. 어미·용언 품사를 가리고 활용형을 만드는 데 쓴다.
# kiwi_lock: 그 분석기를 한 번에 한 호출만 쓰게 하는 잠금(Worker 스레드와 API 스레드가 함께 쓴다).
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
# 바로 뒤 낱말이 꾸미는 말이면('강사는 중요한 점을…': 뒤 낱말이 하는·되는·있는 또는 한·된·인·할·던 으로 끝남) 떼면 문장이
# 깨지므로 떼지 않는다(끝의 부정 전방 탐색). 직함이 목록에 없는 주어('이도상 차장이 진행한 과정을…')도 그대로 남는다.
# 구조: (이름 낱말 0~2개) + 직함(교수·강사·강의자·강연자·발표자·연사·화자·진행자·교사·선생, 뒤에 '님' 가능) + 조사 + 공백
PERSON = re.compile(r'(?:[가-힣A-Za-z]+\s+){0,2}(?:교수|강사|강의자|강연자|발표자|연사|화자|진행자|교사|선생)님?'
                    r'(?:께서는|께서|은|는|이|가)\s+(?!\S*(?:하는|되는|있는|[한된인할던])\s)')
# 문장 끝(숫자 소수점 제외). 예: "…입니다. 다음" 의 '.', "3.5" 의 '.' 는 제외
SENTENCE_END = re.compile(r'[.!?。！？](?!\d)(?=\s|$)')


def plain_endings(text):
    """문장 끝 존댓말 어미를 해라체로 바꾼다. 어미와 그 앞 용언 줄기만 바꾸고 나머지 글자는 그대로 둔다.

    호출: tidy
    입력: text - 요약 글(여러 문장 가능)  출력: 어미를 바꾼 글. 바꿀 곳이 없으면 입력 그대로다.
    방법: Kiwi 형태소 중 종결 어미(EF)이면서 POLITE 에 든 것을 찾는다. 그 앞의 선어말 어미(EP: 었·겠 등)를
          거슬러 올라가 용언 줄기(head)를 찾고, 줄기부터 어미까지의 글자 범위를 Kiwi join 이 만든 활용형으로 바꾼다.
          - 선어말 어미가 끼어 있거나, 줄기가 형용사·지정사류(PLAIN_TAGS)거나, 있다·없다·계시다면 '다'
          - 줄기가 동사류(VERB_TAGS)면 'ㄴ다'(Kiwi 가 받침에 따라 'ㄴ다/는다'로 맞춘다)
          - 그 밖(명사 뒤 등 알 수 없는 꼴)은 건드리지 않는다
    주의: 바꿀 범위를 먼저 모은 뒤 글 뒤쪽부터 고친다(앞을 먼저 고치면 뒤 범위의 글자 위치가 밀린다).
          어미 바로 앞이 높임 선어말 어미 '시'면 그 문장은 바꾸지 않는다.
    """
    kiwi = kiwi_analyzer()
    edits = []
    with kiwi_lock:   # Worker 의 요약 보정과 API 스레드의 자막 정리가 같은 Kiwi 를 쓴다
        tokens = kiwi.tokenize(text)
        for index, token in enumerate(tokens):
            if token.tag != 'EF' or token.form not in POLITE or index == 0:
                continue
            # 어미 앞의 선어말 어미(EP)를 거슬러 올라가 용언 줄기 자리를 찾는다. '시'에서는 멈춘다.
            # 그래서 '시'와 어미 사이에 다른 선어말 어미가 끼면(시+었+습니다) 아래 '시' 검사에 걸리지 않고
            # '시'를 head 로 삼아 '다'를 붙인다.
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
    "본 강의에서 김 교수는 …"처럼 이어 나오면 둘 다 뗀다.

    호출: tidy (plain_endings 다음)
    방법: 글 맨 앞, 문장 끝 부호(. ! ? …) + 공백(한 칸 이상), 전각 부호(。！？) 바로 뒤(공백 없어도 됨)인 자리에서만
          LEAD·PERSON 을 찾아 지운다. 그래서 문장 중간의 '영상에서'·'교수는'은 남는다. 지운 뒤 글 앞뒤 공백을 뗀다.
    주의: 문장 사이가 줄바꿈이어도 공백 문자로 보아 다음 문장 첫머리로 친다. 반각 부호는 뒤에 공백이 있어야 하므로
          소수점(3.5)은 문장 끝으로 보지 않는다. 앞의 부호·공백은 지우지 않고 그대로 둔다(\1).
    """
    return re.sub(rf'(^|[.!?…]\s+|[。！？]\s*)(?:{LEAD.pattern}|{PERSON.pattern})+', r'\1', text).strip()


def tidy(text):
    """존댓말 어미를 해라체로 바꾸고 지칭어 시작을 뗀다. 빈 글은 빈 글.

    호출: analysis_anchor.plan_chapters(목차 LABEL 의 구간 요약), summary_generation.generate(최종 전체 요약)
    입력: text - 모델이 쓴 요약 글  출력: 보정한 글(앞뒤 공백 제거). 공백뿐인 글은 Kiwi 를 부르지 않고 '' 를 돌려준다.
    순서: 어미를 먼저 바꾸고 첫머리를 뗀다(첫머리를 떼도 문장 끝 어미는 달라지지 않는다).
    예: "본 구간은 필요를 정의합니다. 이 영상에서는 사례를 다룹니다." → "필요를 정의한다. 사례를 다룬다."
    """
    text = text.strip()
    return strip_leads(plain_endings(text)) if text else text


def clip_sentences(text, limit):
    """limit 글자 안에 드는 앞 문장들만 남긴다. 문장 중간에서 자르지 않는다.

    호출: analysis_anchor.plan_chapters(구간 요약, limit = 설정 summary_chars 기본 150),
          summary_generation.generate(전체 요약, limit = SUMMARY_CHARS 350)
    입력: text - 문체 보정을 마친 글, limit - 글자 수 상한(len 기준)
    출력: limit 이하면 그대로. 넘으면 limit 안에서 끝나는 마지막 문장까지(앞뒤 공백 제거).
    왜(2026-11-17 사용자 보고): 소형 모델은 '150자 이내' 지시를 자주 넘겼고, 글자 수로 자르니 요약이 낱말 중간에서 끊겨
    생성하다 멈춘 것처럼 보였다. 첫 문장부터 limit 보다 길면 첫 문장은 남긴다(끊긴 글보다 긴 한 문장이 낫다).
    문장 끝이 하나도 없으면 그대로 둔다. 이때 구간 요약은 응답 스키마의 maxLength(400)가 길이를 막지만,
    전체 요약 스키마(summary_generation.SCHEMA)에는 maxLength 가 없어 긴 글이 그대로 남을 수 있다.
    주의: 결과가 limit 보다 길 수 있다(첫 문장이 길 때, 문장 끝 부호가 없을 때). 문장 끝은 SENTENCE_END 로 찾는다.
    """
    if len(text) <= limit:
        return text
    ends = [match.end() for match in SENTENCE_END.finditer(text)]
    if not ends:
        return text
    fit = [end for end in ends if end <= limit]
    return text[:fit[-1] if fit else ends[0]].strip()
