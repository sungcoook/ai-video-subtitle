"""
analysis_exports.py - 영상 하나의 목차 결과를 내려받을 파일(TXT·JSON·VTT·km101 JSON·ZIP) 바이트로 만든다.

전체 흐름에서의 위치:
  검토 화면 "목차 다운로드" → GET /api/videos/{id}/analysis/download (analysis_routes)
  일괄 다운로드 ZIP의 analysis 형식 → batch_download._build
  둘 다 export_files() 의 결과를 그대로 쓴다. DB·파일을 바꾸지 않는 순수 함수만 있다.
"""
import hashlib
import io
import json
import re
import zipfile


def clock(ms):
    """정수 ms → WebVTT 시각 'HH:MM:SS.mmm'."""
    seconds, milli = divmod(ms, 1000)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f'{hours:02}:{minute:02}:{second:02}.{milli:03}'


def safe_stem(name):
    """영상 파일명에서 확장자를 떼고 Windows 에서 쓸 수 없는 문자를 바꾼 다운로드 파일명 줄기."""
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name.rsplit('.', 1)[0]).strip(' .')[:70]
    if not stem or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])', stem):
        stem = '영상'
    return stem


def export_files(result, compat=None):
    """목차 결과 → {파일명: 바이트}.

    입력: result - analysis_runs.result (schema v5), compat - km101 JSON(없으면 생략)
    출력 파일:
      <이름>.목차.txt      : 사람이 읽는 목차 (UTF-8 BOM, CRLF — 메모장에서 바로 열리도록)
      <이름>.analysis.json : 결과 원본 JSON
      <이름>.chapters.vtt  : 플레이어에서 쓰는 목차 트랙(WebVTT)
      <이름>.json          : km101 JSON. compat 이 있을 때만 (UTF-8 BOM, 들여쓰기 4 — reference 결과 파일 rs101.json 과 같은 이름·형식)
    """
    stem = safe_stem(result['media']['filename'])
    lines = [result['media']['filename'],
             f"자막 저장본 r{result['source_revision']} · 분석 r{result['analysis_revision']}",
             '자동 생성 초안 · 원문과 대조하여 확인해주세요.', '', '[목차]']
    cues = ['WEBVTT', '']
    for number, chapter in enumerate(result['chapters'], 1):
        lines.append(f"{number}. {clock(chapter['start_ms'])}  {chapter['title']}")
        lines.extend(['   - ' + item for item in chapter.get('subtitle', [])])
        if chapter.get('summary'):
            lines.append('   ' + chapter['summary'])
        lines.append('')
        # VTT 큐 문구에는 '-->'·줄바꿈·HTML 특수문자가 들어가면 안 된다.
        title = chapter['title'].replace('-->', '→').replace('\n', ' ').replace('\r', ' ')
        title = title.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        cues.extend([chapter['id'], f"{clock(chapter['start_ms'])} --> {clock(chapter['end_ms'])}", title, ''])
    files = {
        stem + '.목차.txt': ('\r\n'.join(lines) + '\r\n').encode('utf-8-sig'),
        stem + '.analysis.json': (json.dumps(result, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
        stem + '.chapters.vtt': ('\n'.join(cues) + '\n').encode('utf-8'),
    }
    if compat is not None:
        # reference 결과 파일(km101.json)과 같은 저장 형식: UTF-8 BOM, 들여쓰기 4
        files[stem + '.json'] = json.dumps(compat, ensure_ascii=False, indent=4).encode('utf-8-sig')
    return files


def single_zip(result, compat=None):
    """export_files() 의 파일을 ZIP 하나로 묶은 바이트."""
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in export_files(result, compat).items():
            archive.writestr(name, content)
    return output.getvalue()


def file_manifest(result, paths):
    """일괄 ZIP의 manifest.json 에 넣을 영상별 기록(결과 ID와 파일별 SHA256)."""
    return {'analysis_id': result['analysis_id'], 'analysis_revision': result['analysis_revision'],
            'source_revision': result['source_revision'], 'media': result['media'],
            'snapshot_hash': result['snapshot_hash'], 'pipeline_fingerprint': result['pipeline_fingerprint'],
            'files': [{'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                      for name, data in paths.items()]}
