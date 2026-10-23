"""Pure subtitle serialization and matching preview labels."""
import html
import math

from .errors import DomainError


def timestamp(seconds):
    ms = round(max(0, seconds) * 1000)
    h, rest = divmod(ms, 3600000)
    m, rest = divmod(rest, 60000)
    s, ms = divmod(rest, 1000)
    return f'{h:02}:{m:02}:{s:02},{ms:03}'


def timed_cues(segments):
    """Shared millisecond bounds for VTT/SMI and their exact preview labels."""
    previous_start, result = -1, []
    for i, segment in enumerate(segments, 1):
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
        result.append((i, start_ms, end_ms, text))
    return result


def sami_events(segments):
    """Sweep active cues so gaps/end clear and adjacent/overlapping cues survive."""
    points, texts = {0: {'start': [], 'end': []}}, {}
    for i, start, end, text in timed_cues(segments):
        texts[i] = html.escape(text, quote=False).replace('\n', '<br>')
        points.setdefault(start, {'start': [], 'end': []})['start'].append(i)
        points.setdefault(end, {'start': [], 'end': []})['end'].append(i)
    active, events = set(), []
    for moment, point in sorted(points.items()):
        active.difference_update(point['end'])
        active.update(point['start'])
        payload = '<br>'.join(texts[i] for i in sorted(active)) if active else '&nbsp;'
        events.append((moment, payload))
    return events


def export_text(segments, fmt, encoding='utf-8'):
    if encoding not in ('utf-8', 'cp949') or (fmt != 'smi' and encoding != 'utf-8'):
        raise DomainError('CP949 인코딩은 SMI에서만 선택할 수 있습니다.')
    if fmt == 'txt':
        return ('\n'.join(s['saved_text'] for s in segments) + ('\n' if segments else '')).encode('utf-8-sig')
    if fmt == 'vtt':
        cues = []
        for i, start_ms, end_ms, text in timed_cues(segments):
            # Captions are plain text, not user-authored VTT markup. Escape cue
            # tags/entities and keep blank text lines from terminating a cue.
            payload = '\n'.join(html.escape(line, quote=False) if line.strip() else '\u00a0'
                                for line in text.split('\n'))
            begin = timestamp(start_ms / 1000).replace(',', '.')
            finish = timestamp(end_ms / 1000).replace(',', '.')
            cues.append(f'{i}\n{begin} --> {finish}\n{payload}\n\n')
        return ('WEBVTT\n\n' + ''.join(cues)).encode('utf-8')
    if fmt == 'smi':
        charset = 'UTF-8' if encoding == 'utf-8' else 'CP949'
        header = ('<SAMI>\n<HEAD>\n<TITLE>한국어 자막</TITLE>\n'
                  f'<META HTTP-EQUIV="Content-Type" CONTENT="text/sami; charset={charset}">\n'
                  '<STYLE TYPE="text/css">\n<!--\n'
                  'P { font-family: Malgun Gothic, sans-serif; font-size: 20pt; color: white; text-align: center; }\n'
                  '.KRCC { Name: Korean; lang: ko-KR; SAMIType: CC; }\n'
                  '-->\n</STYLE>\n</HEAD>\n<BODY>\n')
        body = ''.join(f'<SYNC Start="{moment}"><P Class="KRCC">{payload}</P></SYNC>\n'
                       for moment, payload in sami_events(segments))
        try:
            return (header + body + '</BODY>\n</SAMI>\n').encode(encoding, errors='strict')
        except UnicodeEncodeError:
            raise DomainError('CP949로 표현할 수 없는 문자가 있습니다. UTF-8 인코딩을 선택해주세요.') from None
    if fmt != 'srt':
        raise DomainError('지원하지 않는 형식입니다.')
    return ''.join(f"{i}\n{timestamp(s['start'])} --> {timestamp(s['end'])}\n{s['saved_text']}\n\n"
                   for i, s in enumerate(segments, 1)).encode('utf-8')


def preview_labels(segments, fmt):
    if fmt not in ('txt', 'srt', 'vtt', 'smi'):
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
            label = f"{timestamp(start / 1000).replace(',', '.')} --> {timestamp(end / 1000).replace(',', '.')}"
        else:
            _, start, end, _ = bounds[index]
            label = f'SYNC Start="{start}" → SYNC Start="{end}" · 종료/다음 구간 전환'
        labels.append({'id': row['id'], 'label': label})
    return labels


# Keep old function references and pickle payloads valid.
for _function in (timestamp, timed_cues, sami_events, export_text, preview_labels):
    _function.__module__ = __package__ + '.store'
del _function
