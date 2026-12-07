"""자막 나누기(segment_subtitles)의 분기별 위임 경로를 고정한다. 모델·영상은 쓰지 않는다.

segment_subtitles 는 mode 에 따라 adaptive·auto(가독 재배치)·time(고정 길이) 구현 중
하나로 위임한다. 각 분기가 올바른 함수에 올바른 인자로 넘기는지, 잘못된 mode 는 어떤 구현도
부르기 전에 거부되는지를 patch 로 확인한다(기초 경로 basis path 검사).
대상: backend/app/segmentation.py 의 segment_subtitles (호출: subtitle_results.prepare_generated_segments).
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_basis_segmentation.py"   또는 전체 검사 scripts/test.ps1
"""
import unittest
from unittest.mock import patch, sentinel

from backend.app.segmentation import segment_subtitles   # 검사 대상: 분할 방식별 위임 함수


class SegmentationBasisPathTests(unittest.TestCase):
    """mode 별 위임 대상·인자와 잘못된 mode 거부를 본다."""

    def test_each_independent_dispatch_path(self):
        """adaptive·auto·time 이 각자 구현 함수를 한 번, 정해진 인자로 부르고 그 결과를 돌려준다."""
        segments = [{'start': 0, 'end': 1, 'text': '원문'}]
        # (mode, 고정 길이 초, patch 대상, 기대 위치 인자, 기대 키워드 인자, 기대 반환값)
        cases = (
            ('adaptive', None, 'backend.app.adaptive_segmentation.adaptive_regroup',
             (segments, 10, sentinel.report), {}, sentinel.value),
            ('auto', None, 'backend.app.subtitle_reflow.readable_regroup',
             (segments, 10, sentinel.report), {'mode': 'auto'}, sentinel.value),
            # time 분기는 (행, 타이밍) 두 값에 세 번째 None 을 붙여 돌려준다.
            ('time', 5, 'backend.app.segmentation.regroup',
             (segments, 5), {}, (sentinel.rows, sentinel.timing, None)),
        )
        for mode, seconds, target, args, kwargs, expected in cases:
            with self.subTest(mode=mode), patch(target) as dispatch:
                dispatch.return_value = (sentinel.rows, sentinel.timing) if mode == 'time' else sentinel.value
                # 네 번째 인자 10 은 영상 길이(초, duration)다.
                self.assertEqual(segment_subtitles(segments, seconds, mode, 10, sentinel.report), expected)
                dispatch.assert_called_once_with(*args, **kwargs)

    def test_invalid_mode_exits_before_dispatch(self):
        """time 방식인데 간격(seconds)이 None 이면 regroup 을 부르기 전에 ValueError 다."""
        with patch('backend.app.segmentation.regroup') as dispatch:
            with self.assertRaises(ValueError):
                segment_subtitles([], None, 'time')
            dispatch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
