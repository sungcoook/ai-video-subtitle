"""자막 나누기(segment_subtitles)의 분기별 위임 경로를 고정한다. 모델·영상은 쓰지 않는다.

segment_subtitles 는 mode 에 따라 adaptive·sentence·auto(가독 재배치)·time(고정 길이) 구현 중
하나로 위임한다. 각 분기가 올바른 함수에 올바른 인자로 넘기는지, 잘못된 mode 는 어떤 구현도
부르기 전에 거부되는지를 patch 로 확인한다(기초 경로 basis path 검사).
"""
import unittest
from unittest.mock import patch, sentinel

from backend.app.segmentation import segment_subtitles


class SegmentationBasisPathTests(unittest.TestCase):
    def test_each_independent_dispatch_path(self):
        segments = [{'start': 0, 'end': 1, 'text': '원문'}]
        # (mode, 고정 길이 초, patch 대상, 기대 위치 인자, 기대 키워드 인자, 기대 반환값)
        cases = (
            ('adaptive', None, 'backend.app.adaptive_segmentation.adaptive_regroup',
             (segments, 10, sentinel.report), {}, sentinel.value),
            ('sentence', None, 'backend.app.sentence_segmentation.sentence_regroup',
             (segments,), {}, sentinel.value),
            ('auto', None, 'backend.app.subtitle_reflow.readable_regroup',
             (segments, 10, sentinel.report), {'mode': 'auto'}, sentinel.value),
            # time 분기는 (행, 타이밍) 두 값에 세 번째 None 을 붙여 돌려준다.
            ('time', 5, 'backend.app.segmentation.regroup',
             (segments, 5), {}, (sentinel.rows, sentinel.timing, None)),
        )
        for mode, seconds, target, args, kwargs, expected in cases:
            with self.subTest(mode=mode), patch(target) as dispatch:
                dispatch.return_value = (sentinel.rows, sentinel.timing) if mode == 'time' else sentinel.value
                self.assertEqual(segment_subtitles(segments, seconds, mode, 10, sentinel.report), expected)
                dispatch.assert_called_once_with(*args, **kwargs)

    def test_invalid_mode_exits_before_dispatch(self):
        with patch('backend.app.segmentation.regroup') as dispatch:
            with self.assertRaises(ValueError):
                segment_subtitles([], None, 'time')
            dispatch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
