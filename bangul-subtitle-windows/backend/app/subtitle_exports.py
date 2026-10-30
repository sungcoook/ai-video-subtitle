"""
subtitle_exports.py - 자막 행을 TXT·SRT·VTT·SMI 파일 바이트로 만들고, 화면 미리보기의 시각 표시를 만든다.

전체 흐름에서의 위치:
  다운로드(video_routes·batch_download → store → export_text) → 브라우저가 받는 자막 파일
  내보내기 미리보기(video_routes → preview_labels) → 형식별로 각 자막 옆에 표시하는 시각 문구
  segment_edits 는 겹침 오류 문구에 timestamp() 를 쓴다.

형식별 규칙 (출력 바이트는 tests/fixtures/behavior_baseline.json 에 고정되어 있다):
  TXT  저장 문구를 줄마다 하나씩, 끝에 줄바꿈. UTF-8 BOM(utf-8-sig) — Windows 메모장 호환.
  SRT  "번호\\nHH:MM:SS,mmm --> HH:MM:SS,mmm\\n문구\\n\\n". 저장된 초 시각을 그대로 반올림해 쓴다. UTF-8.
  VTT  "WEBVTT" 머리 + SRT 와 같은 모양(소수점은 '.'). 문구는 VTT 태그가 아닌 일반 글자로 보이도록
       HTML 이스케이프하고, 빈 줄은 NBSP 로 바꿔 자막이 중간에 끝나지 않게 한다. UTF-8.
  SMI  SAMI. 시각마다 '그 순간 보이는 자막 전부'를 SYNC 하나로 쓴다(겹침·맞닿음 유지, 빈틈은 &nbsp; 로 지움).
       UTF-8 또는 CP949(옛 플레이어 호환). CP949 로 표현할 수 없는 문자가 있으면 거부한다.
  VTT·SMI 는 같은 밀리초 경계(timed_cues)를 쓰며, 끝이 시작과 같으면 1ms 늘린다.

의존: 없음(순수 함수, html·math 만)
"""
import html
import math

from .errors import DomainError

EXPORT_FORMATS = ('txt', 'srt', 'vtt', 'smi')

SMI_HEADER = ('<SAMI>\n<HEAD>\n<TITLE>한국어 자막</TITLE>\n'
              '<META HTTP-EQUIV="Content-Type" CONTENT="text/sami; charset={charset}">\n'
              '<STYLE TYPE="text/css">\n<!--\n'
              'P { font-family: Malgun Gothic, sans-serif; font-size: 20pt; color: white; text-align: center; }\n'
              '.KRCC { Name: Korean; lang: ko-KR; SAMIType: CC; }\n'
              '-->\n</STYLE>\n</HEAD>\n<BODY>\n')
SMI_FOOTER = '</BODY>\n</SAMI>\n'


# ---------------------------------------------------------------------------
# 시각 계산
# ---------------------------------------------------------------------------

def timestamp(seconds):
    """초를 SRT 시각 'HH:MM:SS,mmm' 으로 바꾼다(음수는 0, 밀리초 반올림)."""
    total_ms = round(max(0, seconds) * 1000)
    hours, rest = divmod(total_ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, millis = divmod(rest, 1000)
    return f'{hours:02}:{minutes:02}:{secs:02},{millis:03}'


def _vtt_time(milliseconds):
    return timestamp(milliseconds / 1000).replace(',', '.')


def timed_cues(segments):
    """VTT·SMI 와 그 미리보기가 함께 쓰는 밀리초 경계 [(번호, 시작ms, 끝ms, 문구)].

    검사: 시각이 유한하고 0 ≤ 시작 ≤ 끝, 시작 ms 가 앞 자막보다 이르지 않음, NUL 문자 없음.
    끝 ms 는 최소 시작+1 (0초 자막이 플레이어에서 사라지지 않게). 줄바꿈은 \\n 으로 통일한다.
    """
    previous_start, result = -1, []
    for number, segment in enumerate(segments, 1):
        start, end = segment['start'], segment['end']
        if not (math.isfinite(start) and math.isfinite(end) and 0 <= start <= end):
            raise DomainError('유효하지 않은 자막 시각으로 파일을 생성할 수 없습니다.')
        start_ms = round(start * 1000)
        if start_ms < previous_start:
            raise DomainError('자막 시각 순서가 올바르지 않습니다.')
        previous_start = start_ms
        end_ms = max(start_ms + 1, round(end * 1000))
        text = segment['saved_text'].replace('\r\n', '\n').replace('\r', '\n')
        if '\x00' in text:
            raise DomainError('자막에 사용할 수 없는 문자가 있습니다.')
        result.append((number, start_ms, end_ms, text))
    return result


def sami_events(segments):
    """SMI SYNC 목록 [(ms, 그 순간 보이는 자막 HTML)].

    시작·끝 시각을 모두 이벤트로 놓고 시간순으로 훑으며 '지금 보이는 자막 집합'을 갱신한다.
    빈틈이나 마지막 끝에서는 &nbsp; 로 화면을 지우고, 맞닿거나 겹친 자막은 함께 보이게 한다.
    0ms 에는 항상 이벤트를 둔다(처음에 빈 화면).
    """
    points, texts = {0: {'start': [], 'end': []}}, {}
    for number, start, end, text in timed_cues(segments):
        texts[number] = html.escape(text, quote=False).replace('\n', '<br>')
        points.setdefault(start, {'start': [], 'end': []})['start'].append(number)
        points.setdefault(end, {'start': [], 'end': []})['end'].append(number)
    active, events = set(), []
    for moment, point in sorted(points.items()):
        active.difference_update(point['end'])
        active.update(point['start'])
        payload = '<br>'.join(texts[number] for number in sorted(active)) if active else '&nbsp;'
        events.append((moment, payload))
    return events


# ---------------------------------------------------------------------------
# 파일 바이트
# ---------------------------------------------------------------------------

def export_text(segments, fmt, encoding='utf-8'):
    """자막 행(saved_text·start·end)을 fmt 형식 파일 바이트로 만든다. CP949 는 SMI 에서만 받는다."""
    if encoding not in ('utf-8', 'cp949') or (fmt != 'smi' and encoding != 'utf-8'):
        raise DomainError('CP949 인코딩은 SMI에서만 선택할 수 있습니다.')
    if fmt == 'txt':
        return _export_txt(segments)
    if fmt == 'vtt':
        return _export_vtt(segments)
    if fmt == 'smi':
        return _export_smi(segments, encoding)
    if fmt != 'srt':
        raise DomainError('지원하지 않는 형식입니다.')
    return _export_srt(segments)


def _export_txt(segments):
    body = '\n'.join(segment['saved_text'] for segment in segments) + ('\n' if segments else '')
    return body.encode('utf-8-sig')


def _export_srt(segments):
    return ''.join(f"{number}\n{timestamp(segment['start'])} --> {timestamp(segment['end'])}\n"
                   f"{segment['saved_text']}\n\n"
                   for number, segment in enumerate(segments, 1)).encode('utf-8')


def _export_vtt(segments):
    cues = []
    for number, start_ms, end_ms, text in timed_cues(segments):
        # 자막은 사용자가 쓴 VTT 마크업이 아니라 일반 글자다. 태그·엔티티를 이스케이프하고,
        # 빈 줄이 자막을 끝내지 않도록 NBSP 로 채운다.
        payload = '\n'.join(html.escape(line, quote=False) if line.strip() else ' '
                            for line in text.split('\n'))
        cues.append(f'{number}\n{_vtt_time(start_ms)} --> {_vtt_time(end_ms)}\n{payload}\n\n')
    return ('WEBVTT\n\n' + ''.join(cues)).encode('utf-8')


def _export_smi(segments, encoding):
    charset = 'UTF-8' if encoding == 'utf-8' else 'CP949'
    body = ''.join(f'<SYNC Start="{moment}"><P Class="KRCC">{payload}</P></SYNC>\n'
                   for moment, payload in sami_events(segments))
    try:
        # CSS 의 중괄호 때문에 str.format 대신 replace 로 charset 을 넣는다.
        return (SMI_HEADER.replace('{charset}', charset) + body + SMI_FOOTER).encode(encoding, errors='strict')
    except UnicodeEncodeError:
        raise DomainError('CP949로 표현할 수 없는 문자가 있습니다. UTF-8 인코딩을 선택해주세요.') from None


# ---------------------------------------------------------------------------
# 화면 미리보기
# ---------------------------------------------------------------------------

def preview_labels(segments, fmt):
    """내보내기 미리보기 화면에서 각 자막 옆에 보여 줄 시각 문구 [{'id', 'label'}].

    파일에 실제로 쓰일 시각과 똑같이 만든다(VTT·SMI 는 timed_cues 의 ms 경계, SRT 는 timestamp).
    """
    if fmt not in EXPORT_FORMATS:
        raise DomainError('지원하지 않는 형식입니다.')
    labels = []
    bounds = timed_cues(segments) if fmt in ('vtt', 'smi') else None
    for index, row in enumerate(segments):
        if fmt == 'txt':
            label = ''
        elif fmt == 'srt':
            label = f"{timestamp(row['start'])} --> {timestamp(row['end'])}"
        elif fmt == 'vtt':
            _, start, end, _ = bounds[index]
            label = f'{_vtt_time(start)} --> {_vtt_time(end)}'
        else:
            _, start, end, _ = bounds[index]
            label = f'SYNC Start="{start}" → SYNC Start="{end}" · 종료/다음 구간 전환'
        labels.append({'id': row['id'], 'label': label})
    return labels
