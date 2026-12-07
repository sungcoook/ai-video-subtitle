"""
subtitle_exports.py - 자막 행을 TXT·SRT·VTT·SMI 파일 바이트로 만들고, 화면 미리보기의 시각 표시를 만든다.

전체 흐름에서의 위치:
  자막 다운로드: video_routes 의 GET /api/videos/{id}/download 가 Store.result 의 저장본 줄로 export_text 를 불러
    브라우저가 받는 파일을 만든다. 일괄 다운로드 ZIP 은 batch_download 가 같은 export_text 를 쓴다.
  저장 전 미리보기: video_routes 의 POST /api/videos/{id}/preview 가 Store.preview 의 초안 줄로 export_text·preview_labels 를
    부른다. 지금 화면(video-review.js)은 그 응답의 VTT 문자열만 영상 자막 트랙으로 쓴다.
  MP4 렌더: Store.create_render 가 export_text(rows, 'srt') 로 FFmpeg 에 넘길 SRT 바이트를 만든다.
  KM101 JSON: analysis_schema 의 _render_scripts 가 export_text(rows, 'srt') 로 km101 다운로드에 넣을 SRT 문자열을 만든다(지연 import).
  segment_edits 는 겹침 오류 문구에 timestamp() 를, download_names 는 EXPORT_FORMATS 를 쓴다.

형식별 규칙 (출력 바이트는 tests/fixtures/behavior_baseline.json 에 고정되어 있다):
  TXT  저장 문구를 줄마다 하나씩, 끝에 줄바꿈. UTF-8 BOM(utf-8-sig) — Windows 메모장 호환.
  SRT  "번호\\nHH:MM:SS,mmm --> HH:MM:SS,mmm\\n문구\\n\\n". 저장된 초 시각을 그대로 반올림해 쓴다. UTF-8.
  VTT  "WEBVTT" 머리 + SRT 와 같은 모양(소수점은 '.'). 문구는 VTT 태그가 아닌 일반 글자로 보이도록
       HTML 이스케이프하고, 빈 줄은 NBSP 로 바꿔 자막이 중간에 끝나지 않게 한다. UTF-8.
  SMI  SAMI. 시각마다 '그 순간 보이는 자막 전부'를 SYNC 하나로 쓴다(겹침·맞닿음 유지, 빈틈은 &nbsp; 로 지움).
       UTF-8 또는 CP949(옛 플레이어 호환). CP949 로 표현할 수 없는 문자가 있으면 거부한다.
  VTT·SMI 는 같은 밀리초 경계(timed_cues)를 쓰며, 끝이 시작과 같으면 1ms 늘린다.

의존: errors.DomainError(형식·인코딩·시각 오류를 화면 문구로 알린다). 그 밖에는 표준 라이브러리 html·math 만 쓰는 순수 함수다.
  이 모듈을 쓰는 곳: video_routes, batch_download, store, analysis_schema, segment_edits, download_names
"""
# html - VTT·SMI 문구의 태그 글자(<, >, &) 이스케이프, math - 시각이 유한한 수인지 검사(isfinite)
import html
import math

# 화면에 한글 문구로 전달되는 업무 오류(400)
from .errors import DomainError

# 내보낼 수 있는 자막 파일 형식(확장자와 같다). download_names·batch_download 가 이 튜플로 형식 목록을 만든다.
# 여기에 형식을 더하면 export_text·preview_labels 의 분기와 다운로드 이름 규칙도 함께 늘려야 한다.
EXPORT_FORMATS = ('txt', 'srt', 'vtt', 'smi')

# SMI 파일의 머리·꼬리. {charset} 자리에 'UTF-8' 또는 'CP949' 를 넣는다(_export_smi).
# P 스타일은 옛 플레이어가 자막을 그릴 글꼴·크기·색이고, KRCC 클래스가 한국어 자막 줄을 뜻한다.
# 글자 하나라도 바뀌면 tests/fixtures/behavior_baseline.json 의 고정 바이트와 달라진다.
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
    """초를 SRT 시각 'HH:MM:SS,mmm' 으로 바꾼다(음수는 0, 밀리초 반올림).

    호출: _export_srt, _vtt_time, preview_labels, segment_edits(겹침 오류 문구의 시각 표시)
    입력: seconds - 초(float). 출력: 'HH:MM:SS,mmm' 문자열(시간 자리는 99를 넘으면 자릿수가 늘어난다).
    """
    total_ms = round(max(0, seconds) * 1000)
    hours, rest = divmod(total_ms, 3600000)
    minutes, rest = divmod(rest, 60000)
    secs, millis = divmod(rest, 1000)
    return f'{hours:02}:{minutes:02}:{secs:02},{millis:03}'


def _vtt_time(milliseconds):
    """정수 밀리초를 VTT 시각 'HH:MM:SS.mmm' 으로 바꾼다(SRT 시각의 ',' 를 '.' 로)."""
    return timestamp(milliseconds / 1000).replace(',', '.')


def timed_cues(segments):
    """VTT·SMI 와 그 미리보기가 함께 쓰는 밀리초 경계 [(번호, 시작ms, 끝ms, 문구)].

    검사: 시각이 유한하고 0 ≤ 시작 ≤ 끝, 시작 ms 가 앞 자막보다 이르지 않음, NUL 문자 없음.
    끝 ms 는 최소 시작+1 (0초 자막이 플레이어에서 사라지지 않게). 줄바꿈은 \\n 으로 통일한다.
    호출: _export_vtt, sami_events, preview_labels(VTT·SMI)
    입력: segments - start·end(초)·saved_text 를 가진 사전 목록(저장본 또는 초안 줄)
    출력: 번호는 1부터. 실패하면 DomainError(400) — 파일을 반쯤 만든 채 내보내지 않는다.
    SRT 는 이 함수를 쓰지 않는다: _export_srt 는 timestamp 로 초를 바로 반올림하고 시각 검사를 하지 않으며,
    그 출력 바이트는 tests/fixtures/behavior_baseline.json 에 고정되어 있다.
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
    """자막 행(saved_text·start·end)을 fmt 형식 파일 바이트로 만든다. CP949 는 SMI 에서만 받는다.

    호출: video_routes(download·preview), batch_download(ZIP 안의 자막 파일), store.create_render(렌더용 SRT),
          analysis_schema._render_scripts(km101 JSON 의 SRT 문자열)
    입력: segments - start·end(초)·saved_text 사전 목록, fmt - EXPORT_FORMATS 중 하나,
          encoding - 'utf-8' 또는 'cp949'(SMI 만)
    출력: bytes. TXT 는 BOM 이 붙은 UTF-8, 나머지는 encoding 그대로.
    실패: 인코딩 조합 오류·모르는 형식·잘못된 시각·CP949 로 못 쓰는 문자 → DomainError(400).
    주의: 인코딩 검사를 형식 검사보다 먼저 한다. 그래서 모르는 형식에 cp949 를 주면 '지원하지 않는 형식' 대신
          CP949 문구가 나온다(tests/test_behavior_baseline.py 가 검증 순서를 고정한다).
    """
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
    """줄마다 저장 문구 하나. 줄이 있으면 끝에 줄바꿈을 붙인다. BOM 은 메모장이 UTF-8 로 알아보게 하려고 붙인다."""
    body = '\n'.join(segment['saved_text'] for segment in segments) + ('\n' if segments else '')
    return body.encode('utf-8-sig')


def _export_srt(segments):
    """'번호 / 시작 --> 끝 / 문구 / 빈 줄' 블록을 이어 붙인 UTF-8 바이트. 시각 검사는 하지 않는다."""
    return ''.join(f"{number}\n{timestamp(segment['start'])} --> {timestamp(segment['end'])}\n"
                   f"{segment['saved_text']}\n\n"
                   for number, segment in enumerate(segments, 1)).encode('utf-8')


def _export_vtt(segments):
    """'WEBVTT' 머리 뒤에 SRT 와 같은 모양의 블록을 쓴다(시각은 timed_cues 의 ms 경계, 소수점 '.')."""
    cues = []
    for number, start_ms, end_ms, text in timed_cues(segments):
        # 자막은 사용자가 쓴 VTT 마크업이 아니라 일반 글자다. 태그·엔티티를 이스케이프하고,
        # 빈 줄이 자막을 끝내지 않도록 NBSP 로 채운다.
        payload = '\n'.join(html.escape(line, quote=False) if line.strip() else ' '
                            for line in text.split('\n'))
        cues.append(f'{number}\n{_vtt_time(start_ms)} --> {_vtt_time(end_ms)}\n{payload}\n\n')
    return ('WEBVTT\n\n' + ''.join(cues)).encode('utf-8')


def _export_smi(segments, encoding):
    """SMI_HEADER + SYNC 줄들(sami_events) + SMI_FOOTER 를 encoding 으로 바꾼다. CP949 로 못 쓰는 글자는 400."""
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
    호출: video_routes 의 POST /api/videos/{id}/preview(응답의 'cues'). 지금 화면 JS 는 'cues' 를 읽지 않는다
          (video-review.js 는 'text' 만 쓴다). tests/test_behavior_baseline.py·test_whitebox_text.py 가 결과를 검사한다.
    입력: segments - id·start·end·saved_text 사전 목록, fmt - EXPORT_FORMATS 중 하나
    출력: 줄마다 {'id': 줄 ID, 'label': 시각 문구}. TXT 는 시각이 없어 빈 문자열이다.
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
