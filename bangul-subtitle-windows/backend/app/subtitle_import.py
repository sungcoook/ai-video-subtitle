"""
subtitle_import.py - 업로드한 자막 파일(SRT·SMI·VTT)을 읽어 저장할 수 있는 자막 줄로 정리한다.

전체 흐름에서의 위치:
  업로드 등록(upload_routes)      : parse_subtitle 로 형식을 검사하고 길이(초)를 jobs.duration 에 저장한다.
  처리(Worker._import_subtitles)  : 같은 함수로 다시 읽어 Store.complete 에 넘긴다(음성 인식을 건너뜀).
  그 뒤 목차·요약·문제는 영상과 같은 경로다. 실패하면 DomainError 의 한글 문구가 업로드 결과·작업 오류로 보인다.
  자막 파일 작업 판정(is_subtitle_source)은 여러 곳이 쓴다: upload_routes(모델·체크포인트 검사 건너뛰기),
  worker(STT 대신 자막 읽기), store(렌더 거절·화면용 subtitle_source 표시), video_routes(재생·파형 거절),
  batch_download(MP4 일괄 제외). reset_jobs 는 SUBTITLE_SUFFIXES, clip_retry 는 SUBTITLE_MEDIA_MESSAGE 를 쓴다.

원칙:
  1. 자막 작업인지는 등록 이름의 확장자로 가른다(media_probe.is_audio_only 와 같은 방식, DB 칸 없음).
  2. 결과는 subtitle_results.validate_generated_segments 조건(0 ≤ 시작 < 끝, 앞 끝보다 이르지 않음,
     길이 이내, 빈 문구 없음)을 늘 만족한다. 겹치거나 빈 cue 는 여기서 정리한다.
  3. 표준 라이브러리만 쓴다(오프라인 설치 조건).

의존:
    errors       - DomainError (화면용 한글 오류)
    segment_edits - MAX_TEXT_CHARS (저장 자막 한 줄 글자 상한. 저장 검사와 같은 값을 쓰려고 가져온다)
"""
# 표준 라이브러리: html(SMI·VTT 의 &amp; 같은 문자 참조 풀기), re(시각·태그 정규식), pathlib.Path(확장자·파일 읽기)
import html
import re
from pathlib import Path

# 화면에 한글 문구로 전달되는 업무 오류(400)
from .errors import DomainError
# 저장 자막 한 줄의 글자 상한(10000자)
from .segment_edits import MAX_TEXT_CHARS

# 자막 파일로 등록을 받는 확장자(점 포함 소문자). upload_routes.EXTENSIONS 에 더해지고,
# index.html 의 파일 선택 accept 와 같은지는 tests/test_media_probe.py 가 확인한다.
SUBTITLE_SUFFIXES = frozenset({'.srt', '.smi', '.vtt'})
# 업로드 자막 파일 크기 상한. 4시간 강의 SRT 가 약 0.5MB 라 넉넉히 잡은 경험적 값이다.
MAX_SUBTITLE_BYTES = 10 * 1024 * 1024
# 저장 자막 한 줄의 글자 상한(segment_edits 가 같은 값으로 저장을 거부한다).
MAX_CUE_CHARS = MAX_TEXT_CHARS
# 끝 표시가 없는 SMI 마지막 cue 의 길이(초). 경험적 값(test_subtitle_import).
SMI_LAST_CUE_SECONDS = 3.0
# 작업 길이 = 마지막 cue 끝 + 이 여유(초). 마지막 자막 뒤에 자막을 더하거나 끝을 늘릴 수 있게 한다(사용자 결정 2026-12-01).
SUBTITLE_TAIL_SECONDS = 10.0

# 화면에 그대로 보이는 거절 문구. RENDER 는 MP4 렌더(store.create_render)·일괄 MP4 제외 사유(batch_download),
# MEDIA 는 원본 재생·파형(video_routes)과 구간 다시 인식(clip_retry)의 409 문구다.
SUBTITLE_RENDER_MESSAGE = '자막 파일은 영상이 없어 자막 입힌 MP4를 만들 수 없습니다.'
SUBTITLE_MEDIA_MESSAGE = '자막 파일로 만든 작업에는 영상·음성이 없습니다.'

# SRT·VTT 시각 'HH:MM:SS,mmm' 또는 'MM:SS.mmm'(시간 자리는 생략 가능). 묶음: 시·분·초·소수부(1~3자리).
_TIME = r'(?:(\d+):)?(\d{1,2}):(\d{1,2})[,.](\d{1,3})'
# '시작 --> 끝' 줄. 묶음 8개 = 시작의 4개 + 끝의 4개. 뒤에 붙는 VTT 설정(align: 등)은 search 라 무시된다.
_ARROW = re.compile(_TIME + r'\s*-->\s*' + _TIME)
# SMI '<SYNC Start=1234>'(값에 따옴표가 있어도 없어도). 묶음 1 = 밀리초.
_SYNC = re.compile(r'<sync\b[^>]*?\bstart\s*=\s*["\']?(\d+)[^>]*>', re.IGNORECASE)
# SMI '<P Class=KRCC>'. 묶음 1 = 태그 안의 속성 문자열.
_PARAGRAPH = re.compile(r'<p\b([^>]*)>', re.IGNORECASE)
# 속성 문자열에서 Class 값. 묶음 1 = 언어 클래스 이름.
_CLASS = re.compile(r'\bclass\s*=\s*["\']?([\w-]+)', re.IGNORECASE)
# 줄바꿈 태그 '<br>'·'<br/>'. 공백으로 바꾼다(저장 자막은 한 줄로 잇는다).
_BREAK = re.compile(r'<br\s*/?>', re.IGNORECASE)
# 그 밖의 모든 태그(<font>·<i>·VTT 의 <c> 등). 지운다.
_TAG = re.compile(r'<[^>]*>')


def is_subtitle_source(name):
    """등록 이름의 확장자로 자막 파일 작업인지 본다.

    입력: name - 원본 파일 이름 또는 jobs.name(경로가 섞여도 마지막 조각의 확장자만 본다)
    출력: bool. 대소문자를 가리지 않는다('.SRT' 도 참).
    왜 DB 칸이 아닌가: 확장자는 등록 뒤 바뀌지 않으므로 표 구조를 늘리지 않고 이름만으로 판정한다.
    """
    return Path(name).suffix.lower() in SUBTITLE_SUFFIXES


def _decode(data):
    """BOM(UTF-8·UTF-16) → UTF-8 → CP949 순서로 글자를 푼다. 국내 SMI 는 CP949 가 많다.

    실패: 어떤 경우든 읽지 못하면 DomainError(400). BOM 이 있는데 그 뒤가 깨진 파일도 같다.
    왜 DomainError 로 바꾸나: 업로드(upload_routes.uploads)는 파일별로 DomainError·OSError 만 잡아 그 파일만 거절한다.
          UnicodeDecodeError 가 올라가면 요청 전체가 500 이 되고 함께 올린 정상 파일까지 지워졌다.
    """
    try:
        if data.startswith(b'\xef\xbb\xbf'):
            return data[3:].decode('utf-8', errors='strict')
        if data.startswith((b'\xff\xfe', b'\xfe\xff')):
            return data.decode('utf-16')
    except UnicodeDecodeError:
        raise DomainError(ENCODING_MESSAGE) from None
    for encoding in ('utf-8', 'cp949'):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DomainError(ENCODING_MESSAGE)


ENCODING_MESSAGE = '자막 파일의 문자 인코딩을 읽을 수 없습니다. UTF-8 또는 CP949로 저장해주세요.'


def _clean(text):
    """태그를 빼고 HTML 문자를 풀어 공백 하나로 잇는다. '&nbsp;'만 있으면 빈 문자열이 된다."""
    text = _BREAK.sub(' ', text)
    text = html.unescape(_TAG.sub('', text))
    return ' '.join(text.split())


def _seconds(hours, minutes, seconds, fraction):
    """_TIME 정규식의 네 묶음(문자열)을 초(float)로. 시가 없으면 0, 소수부 '5' 는 '500' 밀리초로 본다."""
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(fraction.ljust(3, '0')) / 1000


def _parse_timed(text):
    """SRT·VTT: 빈 줄로 나눈 블록마다 '-->' 줄의 시각과 그 아래 줄의 문구를 읽는다.

    번호 줄·VTT cue 이름은 '-->' 줄 앞이라 버려지고, WEBVTT 머리·NOTE·STYLE·REGION 블록은 '-->' 줄이 없어 지나간다.
    """
    cues = []
    # 빈 줄(공백만 있는 줄 포함)로 블록을 나눈다. 블록 안에서 첫 '-->' 줄만 시각으로 쓰고 그 아래 줄들을 문구로 잇는다.
    for block in re.split(r'\n\s*\n', text):
        lines = block.split('\n')
        for index, line in enumerate(lines):
            match = _ARROW.search(line)
            if match:
                groups = match.groups()
                cues.append((_seconds(*groups[:4]), _seconds(*groups[4:]), _clean('\n'.join(lines[index + 1:]))))
                break
    return cues


def _language(paragraph):
    """<P Class=KRCC> 의 Class 값(소문자). 없으면 ''."""
    found = _CLASS.search(paragraph.group(1))
    return found.group(1).lower() if found else ''


def _parse_smi(text):
    """SMI(SAMI): <SYNC Start=ms> 마다 문구를 읽고, 끝은 다음 SYNC 의 시작이다.

    여러 언어 Class 가 섞여 있으면 처음 나온 Class 만 쓴다. '&nbsp;'만 있는 SYNC 는 앞 cue 의 끝 표시다.
    """
    syncs = list(_SYNC.finditer(text))
    # language - 처음 나온 <P> 의 Class(이 파일의 자막 언어로 고정), entries - [(시작 초, 문구)] SYNC 순서
    language = None
    entries = []
    for index, sync in enumerate(syncs):
        # 이 SYNC 의 몫: 다음 SYNC 앞까지(마지막이면 파일 끝까지), 그중 </BODY> 앞부분만.
        body = text[sync.end():syncs[index + 1].start() if index + 1 < len(syncs) else len(text)]
        body = re.split(r'</body>', body, flags=re.IGNORECASE)[0]
        paragraphs = list(_PARAGRAPH.finditer(body))
        if not paragraphs:
            entries.append((int(sync.group(1)) / 1000, _clean(body)))
            continue
        if language is None:
            language = _language(paragraphs[0])
        chosen = ''
        for number, paragraph in enumerate(paragraphs):
            if _language(paragraph) == language:
                end = paragraphs[number + 1].start() if number + 1 < len(paragraphs) else len(body)
                chosen = _clean(body[paragraph.end():end])
                break
        entries.append((int(sync.group(1)) / 1000, chosen))
    # 끝 시각은 다음 SYNC 의 시작이다. 빈 문구(&nbsp;) SYNC 는 cue 를 만들지 않고 앞 cue 의 끝 역할만 한다.
    cues = []
    for index, (start, words) in enumerate(entries):
        if not words:
            continue
        end = entries[index + 1][0] if index + 1 < len(entries) else start + SMI_LAST_CUE_SECONDS
        cues.append((start, end, words))
    return cues


def _normalize(cues):
    """빈 문구·길이 0 이하·중복 cue 를 빼고 시작순으로 세운 뒤 겹침을 없앤다.

    겹치면 앞 cue 의 끝을 뒤 cue 의 시작으로 자른다. 그래서 길이가 0 이 되면(같은 시각 시작) 앞 문구를 뒤 cue 앞에 붙인다.
    """
    # 1) 밀리초로 반올림한 뒤 빈 문구·길이 0 이하·완전히 같은 cue 를 버린다.
    seen = set()
    ordered = []
    for start, end, text in sorted(cues, key=lambda cue: (cue[0], cue[1])):
        start, end = round(start, 3), round(end, 3)
        if not text or end <= start or (start, end, text) in seen:
            continue
        seen.add((start, end, text))
        ordered.append([start, end, text])
    # 2) 겹침 없애기. 앞 cue 끝을 뒤 cue 시작으로 당기고, 그래서 길이가 없어지면 두 cue 를 하나로 합친다.
    result = []
    for cue in ordered:
        if result and cue[0] < result[-1][1]:
            previous = result[-1]
            previous[1] = cue[0]
            if previous[1] <= previous[0]:
                result.pop()
                cue[0] = previous[0]
                cue[2] = previous[2] + ' ' + cue[2]
        result.append(cue)
    return result


def parse_subtitle(path):
    """자막 파일을 읽어 (cues, duration) 을 돌려준다.

    호출: upload_routes 업로드(검사·길이), Worker._import_subtitles(저장할 자막)
    입력: path - 저장된 자막 파일 경로(str 또는 Path)
    출력: cues - [{'start': 초, 'end': 초, 'text': str, 'words': []}] 시작순·겹침 없음.
                 words 가 비어 있으면 목차 분석이 어절을 시간에 고르게 나눠 쓴다(analysis_anchor.words_from_cues).
          duration - 마지막 cue 끝 + SUBTITLE_TAIL_SECONDS (초)
    실패: 확장자·크기·인코딩·자막 없음·너무 긴 줄 → DomainError
    """
    path = Path(path)
    suffix = path.suffix.lower()
    if suffix not in SUBTITLE_SUFFIXES:
        raise DomainError('지원하지 않는 자막 확장자입니다.')
    if path.stat().st_size > MAX_SUBTITLE_BYTES:
        raise DomainError('자막 파일이 너무 큽니다(10MB 이하).')
    text = _decode(path.read_bytes()).replace('\r\n', '\n').replace('\r', '\n')
    raw = _parse_smi(text) if suffix == '.smi' else _parse_timed(text)
    cues = _normalize(raw)
    if not cues:
        raise DomainError('자막 파일에서 시각이 있는 자막을 찾지 못했습니다. 파일 형식을 확인해주세요.')
    if any(len(cue[2]) > MAX_CUE_CHARS for cue in cues):
        raise DomainError('한 자막이 1만 자를 넘어 등록할 수 없습니다.')
    duration = cues[-1][1] + SUBTITLE_TAIL_SECONDS
    return [{'start': start, 'end': end, 'text': text, 'words': []} for start, end, text in cues], duration
