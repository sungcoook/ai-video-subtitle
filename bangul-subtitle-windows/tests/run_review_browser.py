"""Playwright spec 이 쓰는 자막 검수 화면용 합성 서버.

사용법: `python run_review_browser.py --serve <폴더> <포트>` — tests/support/server.cjs 가 이렇게 띄운다.
60초 무음 합성 영상과 완료된 자막 작업 2개(review-a·review-b)를 가진 실제 앱(FastAPI)을 모델 추론 없이 띄운다.
운영 DB·실제 영상·모델 호출은 쓰지 않는다. (격리 Chrome CDP 검사 모드는 2026-11-02 코드 다이어트 2단계에서 삭제,
그 검사는 tests/*.spec.cjs 가 맡는다.)
"""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from support.synthetic_server import black_video, run, serve_app  # noqa: E402


def serve(folder, port):
    """60초 합성 영상과 완료된 자막 작업 2개(review-a·review-b)를 가진 서버를 띄운다."""
    from backend.app.config import Settings
    from backend.app.main import create_app
    folder = Path(folder)
    source = folder / 'review.mp4'
    black_video(source, 60, silent_audio=True)

    # 합성 작업을 등록·완료해 둔다.
    async def seed(application):
        store = application.state.store
        batch_id = store.register([dict(id='review-' + suffix, name='검수 영상.mp4', relative_path='검수 영상.mp4',
                                        path=source, digest=suffix * 64, duration=60) for suffix in ('a', 'b')])
        store.start(batch_id, 'turbo')
        for suffix in ('a', 'b'):
            cues = [dict(start=index * 2.5, end=(index + 1) * 2.5, text='작업 전에는 장비 상태를 먼저 확인합니다.')
                    for index in range(24)]
            cues[16]['text'] = '긴 자막에서도 시간 버튼과 문구가 겹치지 않고 원문 전체를 읽을 수 있어야 합니다. ' * 4
            cues[17]['text'] = '첫 번째 줄입니다.\n두 번째 줄입니다.'
            store.complete('review-' + suffix, cues)
        store.finish_batch(batch_id)
    serve_app(create_app(Settings(root=folder), model_factory=lambda _: None), port, seed)


if __name__ == '__main__':
    run(serve)
