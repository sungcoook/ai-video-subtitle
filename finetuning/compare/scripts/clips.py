"""비교 실험 입력 만들기: sources.json 의 영상을 받아 5~10분 구간으로 자른다(README §2.1).

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/clips.py
입력: finetuning/compare/sources.json
      [{"id": "med01", "domain": "의학", "url": "https://...", "clips": [[시작초, 끝초], ...]}, ...]
출력: videos/<id>.<확장자>(원본), clips/<id>_<n>.mp4(구간). 모두 Git 제외. 이미 있으면 다시 받거나 자르지 않는다.
규칙(사용자 지시 2026-11-24): 구간 길이 5~10분, 영상 하나에서 최대 2구간. 어기면 시작하지 않는다.
받기는 `uvx yt-dlp`(앱 .venv 에 설치하지 않는다), 자르기는 앱 FFmpeg(tools/ffmpeg)로 다시 인코딩해 시작점을 맞춘다.
"""
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
APP = HERE.parents[1] / 'bangul-subtitle-windows'
FFMPEG = APP / 'tools/ffmpeg/bin/ffmpeg.exe'
MIN_SECONDS, MAX_SECONDS, MAX_CLIPS = 300, 600, 2


def check(sources):
    """사용자 규칙 검사. 어긴 항목 설명 목록(비면 통과)."""
    problems = []
    for source in sources:
        clips = source['clips']
        if not 1 <= len(clips) <= MAX_CLIPS:
            problems.append(f"{source['id']}: 구간 {len(clips)}개(1~{MAX_CLIPS}개만)")
        for start, end in clips:
            if not MIN_SECONDS <= end - start <= MAX_SECONDS:
                problems.append(f"{source['id']}: {start}~{end}초 길이 {end - start}초(300~600초만)")
        spans = sorted(clips)
        if any(a[1] > b[0] for a, b in zip(spans, spans[1:])):
            problems.append(f"{source['id']}: 구간이 겹친다")
    if len({source['id'] for source in sources}) != len(sources):
        problems.append('id 가 중복된다')
    return problems


def main():
    sources = json.loads((HERE / 'sources.json').read_text(encoding='utf-8'))
    problems = check(sources)
    if problems:
        raise SystemExit('sources.json 규칙 위반:\n' + '\n'.join(problems))
    (HERE / 'videos').mkdir(exist_ok=True)
    (HERE / 'clips').mkdir(exist_ok=True)
    for source in sources:
        video = HERE / 'videos' / f"{source['id']}.mp4"   # 합쳐진 결과만 본다(.part·스트림 조각 제외)
        if not video.exists():
            subprocess.run(['uvx', 'yt-dlp', '-f', 'bv*[height<=480]+ba/b[height<=480]/b', '--merge-output-format', 'mp4',
                            '--ffmpeg-location', str(FFMPEG.parent), '--no-progress',
                            '-o', str(HERE / 'videos' / f"{source['id']}.%(ext)s"), source['url']])
        if not video.exists():   # 삭제·지역 제한 영상 하나 때문에 밤샘 실행 전체를 멈추지 않는다
            print('skip', source['id'], '받기 실패', flush=True)
            continue
        for number, (start, end) in enumerate(source['clips'], 1):
            out = HERE / 'clips' / f"{source['id']}_{number}.mp4"
            if out.exists():
                continue
            subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-ss', str(start), '-i', str(video), '-t', str(end - start),
                            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '28', '-c:a', 'aac', '-b:a', '96k',
                            str(out)], check=True)
            print('clip', out.name, flush=True)


if __name__ == '__main__':
    assert check([dict(id='a', clips=[[0, 299]])]), '짧은 구간은 거부해야 한다'
    assert check([dict(id='a', clips=[[0, 300], [400, 800], [900, 1300]])]), '3구간은 거부해야 한다'
    assert not check([dict(id='a', clips=[[0, 300], [300, 900]])]), '5분·10분 경계는 허용'
    main()
