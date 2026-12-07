"""자막 파일(SRT·VTT·SMI) 읽기 규칙을 고정한다(subtitle_import.parse_subtitle).

- 인코딩: UTF-8(BOM 포함)·UTF-16·CP949 를 읽는다.
- 정리: 태그·HTML 문자 제거, 여러 줄은 공백으로 잇기, 빈 cue·길이 0 이하 cue 제거, 겹침 자르기·같은 시각 합치기.
- SMI: 끝은 다음 SYNC, '&nbsp;'는 끝 표시, 여러 Class 면 첫 Class, 마지막 cue 는 3초.
- 결과는 저장 검사(validate_generated_segments)를 늘 통과하고, 길이는 마지막 끝 + 10초다.
왜: 자막 파일 업로드(upload_routes)는 음성 인식 대신 이 결과를 그대로 저장하고 목차 단계로 넘긴다(worker._import_subtitles).
  읽기 규칙이 흔들리면 저장 검사에서 막히거나 시각이 어긋난 자막이 목차·요약 입력이 된다.
fixture: 아래 SRT·VTT·SMI 문자열 상수(각 규칙을 한 번씩 건드리도록 만든 합성 자막). 파일은 임시 폴더에 쓴다.
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_subtitle_import.py"
  전체 검사는 scripts/test.ps1.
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
    """parse_subtitle 의 형식별 읽기·정리 규칙과 is_subtitle_source 의 확장자 판별을 임시 파일로 검사한다."""

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)

    def parse(self, name, content, encoding='utf-8'):
        """content(문자열이면 encoding 으로 인코딩, 바이트면 그대로)를 임시 파일 name 으로 쓰고 parse_subtitle 로 읽는다.

        결과가 저장 검사(validate_generated_segments)를 통과하는지도 함께 확인한 뒤 (cue 목록, 길이 초)를 돌려준다.
        """
        path = Path(self.folder.name) / name
        path.write_bytes(content.encode(encoding) if isinstance(content, str) else content)
        cues, duration = parse_subtitle(path)
        validate_generated_segments(cues, duration)
        return cues, duration

    def rows(self, cues):
        """cue 사전 목록을 비교하기 쉬운 (start, end, text) 튜플 목록으로 바꾼다."""
        return [(cue['start'], cue['end'], cue['text']) for cue in cues]

    def test_srt_tags_lines_and_empty_cues(self):
        """SRT 태그·HTML 문자를 지우고 여러 줄을 공백으로 이으며, 길이 0 cue 와 글 없는 cue 를 버린다. 단어 시각(words)은 비어 있다."""
        cues, duration = self.parse('a.srt', SRT)
        self.assertEqual(self.rows(cues), [(1.0, 3.5, '안녕하세요 오늘 강의를 시작합니다'), (4.0, 6.0, '첫 번째 & 주제')])
        self.assertEqual(duration, 6.0 + SUBTITLE_TAIL_SECONDS)
        self.assertTrue(all(cue['words'] == [] for cue in cues))

    def test_vtt_header_note_settings_and_short_times(self):
        """VTT 머리말·NOTE 블록·cue 식별자·위치 설정을 무시하고, 시를 뺀 짧은 시각(MM:SS.mmm)을 읽으며 화자 태그(v)는 지운다."""
        cues, _ = self.parse('a.vtt', VTT)
        self.assertEqual(self.rows(cues), [(1.0, 2.5, '첫 줄'), (3.0, 4.0, '둘째 줄')])

    def test_smi_cp949_first_class_nbsp_and_last_cue(self):
        """CP949 SMI 에서 첫 Class(KRCC)만 쓰고, '&nbsp;' 는 앞 cue 의 끝, 마지막 cue 는 SMI_LAST_CUE_SECONDS(3초) 길이다."""
        cues, duration = self.parse('a.smi', SMI, 'cp949')
        self.assertEqual(self.rows(cues), [(1.0, 2.5, '첫 자막 둘째 줄'), (3.0, 4.0, '다음 자막'),
                                           (4.0, 4.0 + SMI_LAST_CUE_SECONDS, '마지막')])
        self.assertEqual(duration, 4.0 + SMI_LAST_CUE_SECONDS + SUBTITLE_TAIL_SECONDS)

    def test_bom_and_utf16(self):
        """UTF-8 BOM 과 UTF-16(BOM 포함) 파일도 같은 cue 2개로 읽는다."""
        for name, data in (('bom.srt', b'\xef\xbb\xbf' + SRT.encode('utf-8')), ('u16.srt', SRT.encode('utf-16'))):
            with self.subTest(name=name):
                cues, _ = self.parse(name, data)
                self.assertEqual(len(cues), 2)

    def test_overlap_is_clipped_and_same_start_is_merged(self):
        """겹친 앞 cue 는 다음 시작에서 자르고(5→3초), 같은 시작 cue 는 끝을 늦은 쪽으로 합치며 같은 글은 한 번만 남긴다."""
        content = ('00:00:01,000 --> 00:00:05,000\n가\n\n'
                   '00:00:03,000 --> 00:00:06,000\n나\n\n'
                   '00:00:07,000 --> 00:00:08,000\n다\n\n'
                   '00:00:07,000 --> 00:00:09,000\n라\n\n'
                   '00:00:07,000 --> 00:00:09,000\n라\n')
        cues, _ = self.parse('o.srt', content)
        self.assertEqual(self.rows(cues), [(1.0, 3.0, '가'), (3.0, 6.0, '나'), (7.0, 9.0, '다 라')])

    def test_rejects_files_without_cues_or_bad_encoding(self):
        """시각 줄이 없거나 '&nbsp;' 뿐이거나 읽을 수 없는 인코딩이면 DomainError 로 거부한다."""
        for name, data in (('empty.srt', 'no timing here'), ('blank.smi', '<SYNC Start=0><P>&nbsp;'),
                           ('bad.vtt', b'\xff\x00\xfe\x81\x82'),
                           # BOM 뒤가 깨진 파일도 UnicodeDecodeError 가 아니라 DomainError 여야 업로드가 그 파일만 거절한다.
                           ('bom8.srt', b'\xef\xbb\xbf\xff\xfe\x81'), ('bom16.srt', b'\xff\xfe\x41')):
            with self.subTest(name=name), self.assertRaises(DomainError):
                self.parse(name, data)

    def test_suffix_check(self):
        """자막 판별은 확장자 대소문자를 가리지 않고(.SMI), 영상 확장자는 자막이 아니다."""
        self.assertTrue(is_subtitle_source('강의.SMI'))
        self.assertFalse(is_subtitle_source('강의.mp4'))


if __name__ == '__main__':
    unittest.main()
