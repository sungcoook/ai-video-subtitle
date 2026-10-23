"""Pure exports of one immutable per-video analysis snapshot."""
import hashlib
import io
import json
import re
import zipfile


def clock(ms):
    seconds, milli = divmod(ms, 1000)
    minutes, second = divmod(seconds, 60)
    hours, minute = divmod(minutes, 60)
    return f'{hours:02}:{minute:02}:{second:02}.{milli:03}'


def safe_stem(name):
    stem = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name.rsplit('.', 1)[0]).strip(' .')[:70]
    if not stem or re.fullmatch(r'(?i)(con|prn|aux|nul|com[1-9]|lpt[1-9])', stem):
        stem = '영상'
    return stem


def export_files(result, compat=None):
    from .analysis_compat import native_v1
    stem = safe_stem(result['media']['filename'])
    lines = [result['media']['filename'], f"자막 저장본 r{result['source_revision']} · 분석 r{result['analysis_revision']}",
             '자동 생성 초안 · 원문과 대조하여 확인해주세요.', '']
    if 'summary' in result:
        lines.extend(['[전체 요약]', result['summary'], ''])
    cues = ['WEBVTT', '']
    if result.get('keywords'):
        lines.extend(['[키워드]', ' · '.join(k['text'] for k in result['keywords']), ''])
    lines.append('[목차]')
    for i, chapter in enumerate(result['chapters'], 1):
        lines.extend([f"{i}. {clock(chapter['start_ms'])}  {chapter['title']}", ''])
        if chapter.get('subtopics'):lines.extend('  - '+s['text'] for s in chapter['subtopics'])
        title = chapter['title'].replace('-->', '→').replace('\n', ' ').replace('\r', ' ')
        title = title.replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')
        cues.extend([chapter['id'], f"{clock(chapter['start_ms'])} --> {clock(chapter['end_ms'])}", title, ''])
    txt_suffix='.목차.txt' if result.get('schema_version')==4 else '.요약목차.txt'
    files={stem + txt_suffix: ('\r\n'.join(lines) + '\r\n').encode('utf-8-sig'),
            stem + '.analysis.json': (json.dumps(native_v1(result), ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
            stem + '.chapters.vtt': ('\n'.join(cues) + '\n').encode('utf-8')}
    if compat is not None:
        files[stem+'.km101.json']=(json.dumps(compat,ensure_ascii=False,indent=2)+'\n').encode('utf-8')
    return files


def single_zip(result, compat=None):
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
        for name, content in export_files(result, compat).items():
            archive.writestr(name, content)
    return output.getvalue()


def file_manifest(result, paths):
    return {'analysis_id': result['analysis_id'], 'analysis_revision': result['analysis_revision'],
            'source_revision': result['source_revision'], 'media': result['media'],
            **({k:result[k] for k in ('snapshot_hash','pipeline_fingerprint')} if result.get('schema_version') in (2,3,4) else {}),
            'files': [{'path': name, 'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)}
                      for name, data in paths.items()]}
