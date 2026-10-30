"""Korean content-word extraction and sentence splitting on the pinned Kiwi.

Used by the summary instruction-condition guard and summary test doubles.
"""
from .sentence_segmentation import _analyzer


STOP = set('것 수 때 등 가지 번째 부분 내용 경우 이후 방법 우리 오늘 여러분 지금 다음 네 이 저 그 사람 주변'.split())


def analyzer():
    return _analyzer()  # Existing pinned Kiwi; no new weights/dependencies.


def content(text):
    return {t.form for t in analyzer().tokenize(text)
            if (t.tag.startswith(('NN', 'VV', 'VA', 'SL')) or t.tag == 'MAG')
            and t.form not in STOP}


def sentence_parts(text):
    return list(analyzer().split_into_sents(text, return_tokens=True))
