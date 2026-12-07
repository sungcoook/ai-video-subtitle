"""비교 실험 입력 만들기: sources.json 의 영상을 받아 5~10분 구간으로 자른다(README §2.1).

사용: bangul-subtitle-windows/.venv/Scripts/python.exe -I -X utf8 finetuning/compare/scripts/clips.py
입력: finetuning/compare/sources.json
      [{"id": "med01", "domain": "의학", "url": "https://...", "clips": [[시작초, 끝초], ...]}, ...]
출력: videos/<id>.<확장자>(원본), clips/<id>_<n>.mp4(구간). 모두 Git 제외. 이미 있으면 다시 받거나 자르지 않는다.
규칙(사용자 지시 2026-11-24): 구간 길이 5~10분, 영상 하나에서 최대 2구간. 어기면 시작하지 않는다.
받기는 `uvx yt-dlp`(앱 .venv 에 설치하지 않는다), 자르기는 앱 FFmpeg(tools/ffmpeg)로 다시 인코딩해 시작점을 맞춘다.

전체 흐름에서의 위치(compare/README §4): clips.py(이 파일) → transcribe.py(구간마다 자막 스냅숏) → run.py(문제 생성·판정)
  → report.py·causes.py(보고서·원인 분석). blindgate.py 는 run.py 결과 위에 덧붙이는 추가 기법이다.
실행 환경: 이 PC(Windows). 영상 받기에 인터넷과 uv(uvx)가 필요하다. 앱 코드는 import 하지 않는다.
의존: 표준 라이브러리만 쓴다(subprocess 로 uvx yt-dlp·FFmpeg 실행).
"""
import json
import subprocess   # uvx yt-dlp(영상 받기)와 FFmpeg(자르기) 실행
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]           # finetuning/compare/
APP = HERE.parents[1] / 'bangul-subtitle-windows'    # 앱 폴더(앱이 설치한 FFmpeg 를 빌려 쓴다)
FFMPEG = APP / 'tools/ffmpeg/bin/ffmpeg.exe'         # Windows 전용 경로
# 구간 규칙(사용자 지시 2026-11-24): 길이 300~600초(5~10분, 양 끝 포함), 영상 하나에서 최대 2구간
MIN_SECONDS, MAX_SECONDS, MAX_CLIPS = 300, 600, 2


def check(sources):
    """사용자 규칙 검사. 어긴 항목 설명 목록(비면 통과).

    검사: 영상마다 구간 1~MAX_CLIPS 개, 구간 길이 MIN~MAX_SECONDS 초, 같은 영상 안 구간끼리 겹치지 않음(끝 = 다음 시작은 허용),
          영상 id 중복 없음. 영상 길이 안에 드는지는 보지 않는다(받기 전이라 모른다).
    """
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
    """sources.json 을 검사한 뒤 영상을 받고 구간을 자른다. 이미 있는 파일은 건너뛰어 다시 실행하면 이어서 한다."""
    sources = json.loads((HERE / 'sources.json').read_text(encoding='utf-8'))
    problems = check(sources)
    if problems:
        raise SystemExit('sources.json 규칙 위반:\n' + '\n'.join(problems))
    (HERE / 'videos').mkdir(exist_ok=True)
    (HERE / 'clips').mkdir(exist_ok=True)
    for source in sources:
        video = HERE / 'videos' / f"{source['id']}.mp4"   # 합쳐진 결과만 본다(.part·스트림 조각 제외)
        if not video.exists():
            # 480p 이하 영상+음성을 받아 mp4 로 합친다(음성 인식만 하므로 화질은 낮아도 된다). 합치기는 앱 FFmpeg 로 한다.
            # check 를 주지 않는다: 실패는 아래 '파일이 있는가'로 판단한다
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
            # -ss 를 -i 앞에 둬 빠르게 찾아간 뒤 다시 인코딩한다(-c copy 는 키프레임에서만 잘려 시작점이 어긋난다).
            # -t 는 구간 길이(초). x264 veryfast·crf 28, AAC 96k 로 작게 만든다. 실패하면 예외로 멈춘다(check=True)
            subprocess.run([str(FFMPEG), '-v', 'error', '-y', '-ss', str(start), '-i', str(video), '-t', str(end - start),
                            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '28', '-c:a', 'aac', '-b:a', '96k',
                            str(out)], check=True)
            print('clip', out.name, flush=True)


if __name__ == '__main__':
    # 자체 검사: 300초 미만·3구간은 거부하고, 정확히 5분·10분이고 끝과 시작이 맞닿은 두 구간은 허용한다
    assert check([dict(id='a', clips=[[0, 299]])]), '짧은 구간은 거부해야 한다'
    assert check([dict(id='a', clips=[[0, 300], [400, 800], [900, 1300]])]), '3구간은 거부해야 한다'
    assert not check([dict(id='a', clips=[[0, 300], [300, 900]])]), '5분·10분 경계는 허용'
    main()
