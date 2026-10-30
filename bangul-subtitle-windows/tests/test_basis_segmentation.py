"""Independent dispatch paths for subtitle segmentation; no model or media."""
import unittest
from unittest.mock import patch, sentinel

from backend.app.segmentation import segment_subtitles


class SegmentationBasisPathTests(unittest.TestCase):
    def test_each_independent_dispatch_path(self):
        segments = [{'start': 0, 'end': 1, 'text': '원문'}]
        cases = (
            ('adaptive', None, 'backend.app.adaptive_segmentation.adaptive_regroup', (segments, 10, sentinel.report), {}, sentinel.value),
            ('sentence', None, 'backend.app.sentence_segmentation.sentence_regroup', (segments,), {}, sentinel.value),
            ('auto', None, 'backend.app.subtitle_reflow.readable_regroup', (segments, 10, sentinel.report), {'mode': 'auto'}, sentinel.value),
            ('time', 5, 'backend.app.segmentation.regroup', (segments, 5), {}, (sentinel.rows, sentinel.timing, None)),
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
