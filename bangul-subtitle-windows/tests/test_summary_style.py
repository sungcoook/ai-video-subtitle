"""요약 문체 보정(summary_style)을 고정한다(2026-11-13 사용자 지시: '~한다' 통일, '본 영상은' 시작 제거).

- 존댓말 어미는 품사에 맞는 해라체로 바뀐다: 동사 '~ㄴ다/는다', 형용사·지정사·과거 '~다', 있다/없다.
- 명령('~하세요')은 바꾸지 않는다(인용된 수칙 등).
- 지칭어 시작('본 구간은', '이 영상에서는', '영상은')은 문장마다 떼고, 내용인 '영상에서 본 장면'은 남긴다.
실제 Kiwi 분석기를 쓴다(대역 없음).
"""
import unittest

from backend.app.summary_style import clip_sentences, tidy


class SummaryStyleTests(unittest.TestCase):
    def test_polite_endings_become_plain_by_part_of_speech(self):
        cases = {
            '개념을 설명합니다.': '개념을 설명한다.',
            '마케팅은 중요합니다.': '마케팅은 중요하다.',
            '도구 3개를 만듭니다.': '도구 3개를 만든다.',
            '밥을 먹습니다.': '밥을 먹는다.',
            '시장은 구매자 집합입니다.': '시장은 구매자 집합이다.',
            '문제가 아닙니다.': '문제가 아니다.',
            '세 가지가 있습니다.': '세 가지가 있다.',
            '고객 신뢰를 얻었습니다.': '고객 신뢰를 얻었다.',
            '사례를 다뤄요.': '사례를 다룬다.',
            '이미 해라체로 설명한다.': '이미 해라체로 설명한다.',
            '지금 멈추세요.': '지금 멈추세요.',
        }
        for text, expected in cases.items():
            self.assertEqual(tidy(text), expected, text)

    def test_lead_in_subjects_are_removed_from_every_sentence(self):
        self.assertEqual(tidy('본 구간은 필요를 정의합니다. 이 영상에서는 사례를 다룹니다.'), '필요를 정의한다. 사례를 다룬다.')
        self.assertEqual(tidy('영상은 교환을 설명한다.'), '교환을 설명한다.')
        self.assertEqual(tidy('영상에서 본 장면을 정리한다.'), '영상에서 본 장면을 정리한다.')
        self.assertEqual(tidy('  '), '')

    def test_instructor_subjects_are_removed_but_content_people_stay(self):
        """'홍길동 교수는' 같은 강사 주어는 뗀다(2026-11-13 사용자 지시). 내용 속 인물·꾸미는 말이 이어지는 주어는 둔다."""
        cases = {
            '홍일성 교수는 학습 목표를 설정합니다.': '학습 목표를 설정한다.',
            '김보혜 강사가 과목을 소개한다. 교수님은 상태를 나눈다.': '과목을 소개한다. 상태를 나눈다.',
            '강의자는 방식을 강조한다.': '방식을 강조한다.',
            '강의는 수질 관리를 설명한다.': '수질 관리를 설명한다.',
            '본 강의에서 김 교수는 시장을 정의한다.': '시장을 정의한다.',
            '칸트가 딜레마를 제시한다.': '칸트가 딜레마를 제시한다.',
            '학생들은 한 명 쪽을 고른다.': '학생들은 한 명 쪽을 고른다.',
            '이도상 차장이 진행한 과정을 다룬다.': '이도상 차장이 진행한 과정을 다룬다.',
            '강사는 중요한 점을 강조한다.': '강사는 중요한 점을 강조한다.',
        }
        for text, expected in cases.items():
            self.assertEqual(tidy(text), expected, text)

    def test_long_summaries_are_clipped_at_sentence_ends(self):
        """글자 수로 자르면 낱말 중간에서 끊겼다(2026-11-17 사용자 보고). 문장 단위로 줄이고, 첫 문장이 길면 첫 문장은 남긴다."""
        text = '첫 문장이다. 둘째 문장은 조금 더 길다. 셋째 문장은 3.5배 더 길게 이어진다.'
        self.assertEqual(clip_sentences(text, len(text)), text)
        self.assertEqual(clip_sentences(text, 25), '첫 문장이다. 둘째 문장은 조금 더 길다.')
        self.assertEqual(clip_sentences(text, 3), '첫 문장이다.')
        self.assertEqual(clip_sentences('마침표 없는 긴 글', 3), '마침표 없는 긴 글')


if __name__ == '__main__':
    unittest.main()
