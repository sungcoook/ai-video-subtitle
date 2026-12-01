"""자막 파일(SRT·VTT·SMI) 읽기 규칙을 고정한다(subtitle_import.parse_subtitle).

- 인코딩: UTF-8(BOM 포함)·UTF-16·CP949 를 읽는다.
- 정리: 태그·HTML 문자 제거, 여러 줄은 공백으로 잇기, 빈 cue·길이 0 이하 cue 제거, 겹침 자르기·같은 시각 합치기.
- SMI: 끝은 다음 SYNC, '&nbsp;'는 끝 표시, 여러 Class 면 첫 Class, 마지막 cue 는 3초.
- 결과는 저장 검사(validate_generated_segments)를 늘 통과하고, 길이는 마지막 끝 + 10초다.
"""
import tempfile
import unittest
from pathlib import Path

from backend.app.errors import DomainError
from backend.app.subtitle_import import (SMI_LAST_CUE_SECONDS, SUBTITLE_TAIL_SECONDS, is_subtitle_source,
                                         parse_subtitle)
from backend.app.subtitle_results import validate_generated_segments

SRT = """1
00:00:01,000 --> 00:00:03,500
<i>안녕하세요</i>
오늘 강의를 시작합니다

2
00:00:04,000 --> 00:00:06,000
첫 번째 &amp; 주제

3
00:00:07,000 --> 00:00:07,000
길이 0 은 버린다

4
00:00:08,000 --> 00:00:09,000

"""

VTT = """WEBVTT
Kind: captions

NOTE 이 블록은 무시한다

intro
00:01.000 --> 00:02.500 align:start
첫 줄

00:00:03.000 --> 00:00:04.000
<v 강사>둘째 줄</v>
"""

SMI = """<SAMI><HEAD><STYLE>.KRCC {Name:Korean;} .ENCC {Name:English;}</STYLE></HEAD><BODY>
<SYNC Start=1000><P Class=KRCC>첫 자막<br>둘째 줄
<P Class=ENCC>first
<SYNC Start=2500><P Class=KRCC>&nbsp;
<SYNC Start=3000><P Class=KRCC><font color="red">다음</font> 자막
<SYNC Start=4000><P Class=KRCC>마지막
</BODY></SAMI>"""


class SubtitleImportTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def parse(self, name, content, encoding='utf-8'):
        path = Path(self.folder.name) / name
        path.write_bytes(content.encode(encoding) if isinstance(content, str) else content)
        cues, duration = parse_subtitle(path)
        validate_generated_segments(cues, duration)
        return cues, duration

    def rows(self, cues):
        return [(cue['start'], cue['end'], cue['text']) for cue in cues]

    def test_srt_tags_lines_and_empty_cues(self):
        cues, duration = self.parse('a.srt', SRT)
        self.assertEqual(self.rows(cues), [(1.0, 3.5, '안녕하세요 오늘 강의를 시작합니다'), (4.0, 6.0, '첫 번째 & 주제')])
        self.assertEqual(duration, 6.0 + SUBTITLE_TAIL_SECONDS)
        self.assertTrue(all(cue['words'] == [] for cue in cues))

    def test_vtt_header_note_settings_and_short_times(self):
        cues, _ = self.parse('a.vtt', VTT)
        self.assertEqual(self.rows(cues), [(1.0, 2.5, '첫 줄'), (3.0, 4.0, '둘째 줄')])

    def test_smi_cp949_first_class_nbsp_and_last_cue(self):
        cues, duration = self.parse('a.smi', SMI, 'cp949')
        self.assertEqual(self.rows(cues), [(1.0, 2.5, '첫 자막 둘째 줄'), (3.0, 4.0, '다음 자막'),
                                           (4.0, 4.0 + SMI_LAST_CUE_SECONDS, '마지막')])
        self.assertEqual(duration, 4.0 + SMI_LAST_CUE_SECONDS + SUBTITLE_TAIL_SECONDS)

    def test_bom_and_utf16(self):
        for name, data in (('bom.srt', b'\xef\xbb\xbf' + SRT.encode('utf-8')), ('u16.srt', SRT.encode('utf-16'))):
            with self.subTest(name=name):
                cues, _ = self.parse(name, data)
                self.assertEqual(len(cues), 2)

    def test_overlap_is_clipped_and_same_start_is_merged(self):
        content = ('00:00:01,000 --> 00:00:05,000\n가\n\n'
                   '00:00:03,000 --> 00:00:06,000\n나\n\n'
                   '00:00:07,000 --> 00:00:08,000\n다\n\n'
                   '00:00:07,000 --> 00:00:09,000\n라\n\n'
                   '00:00:07,000 --> 00:00:09,000\n라\n')
        cues, _ = self.parse('o.srt', content)
        self.assertEqual(self.rows(cues), [(1.0, 3.0, '가'), (3.0, 6.0, '나'), (7.0, 9.0, '다 라')])

    def test_rejects_files_without_cues_or_bad_encoding(self):
        for name, data in (('empty.srt', 'no timing here'), ('blank.smi', '<SYNC Start=0><P>&nbsp;'),
                           ('bad.vtt', b'\xff\x00\xfe\x81\x82')):
            with self.subTest(name=name), self.assertRaises(DomainError):
                self.parse(name, data)

    def test_suffix_check(self):
        self.assertTrue(is_subtitle_source('강의.SMI'))
        self.assertFalse(is_subtitle_source('강의.mp4'))


if __name__ == '__main__':
    unittest.main()
