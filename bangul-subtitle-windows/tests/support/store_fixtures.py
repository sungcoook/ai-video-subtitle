"""
store_fixtures.py - Python 테스트가 함께 쓰는 Store 준비 코드.

여러 테스트 파일이 '가짜 영상 등록 + 시작' 을 같은 모양으로 반복해 한 곳에 둔다.
의존: backend.app.store.Store (호출자가 만든 인스턴스를 받는다)
"""


def register_videos(store, source, names, *, digest='a' * 64, duration=1, model='turbo'):
    """{job id: 파일 이름} 의 영상들을 한 묶음으로 등록·시작하고 묶음 id 를 돌려준다.

    영상 파일은 모두 source 하나를 가리킨다(내용은 디코딩하지 않는 검사용). relative_path 는 파일 이름과 같다.
    """
    entries = [dict(id=job_id, name=name, relative_path=name, path=source, digest=digest, duration=duration)
               for job_id, name in names.items()]
    batch_id = store.register(entries)
    store.start(batch_id, model)
    return batch_id
