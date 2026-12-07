"""
store_fixtures.py - Python 테스트가 함께 쓰는 Store 준비 코드.

여러 테스트 파일이 '가짜 영상 등록 + 시작' 을 같은 모양으로 반복해 한 곳에 둔다.
사용처: test_basis_worker_errors, test_behavior_baseline, test_clip_retry, test_completion_contract, test_compute_device,
  test_stage_times, test_stale_server, test_waveforms, test_whitebox_core_checkpoints, test_whitebox_core_worker,
  test_worker_pipeline_contract (함수 이름·키워드 인자를 바꾸면 이 파일들이 모두 깨진다).
의존: backend.app.store.Store (호출자가 만든 인스턴스를 받는다)
"""


def register_videos(store, source, names, *, digest='a' * 64, duration=1, model='turbo'):
    """{job id: 파일 이름} 의 영상들을 한 묶음으로 등록·시작하고 묶음 id 를 돌려준다.

    영상 파일은 모두 source 하나를 가리킨다(내용은 디코딩하지 않는 검사용). relative_path 는 파일 이름과 같다.
    입력: store - Store, source - 영상 경로(Path), names - {job id: 표시 이름},
          digest - SHA256 자리 문자열(기본 'a'×64), duration - 영상 길이(초), model - 시작할 STT 모델 별칭
    출력: 새 묶음 id. 부작용: DB 에 batches·jobs 행을 쓰고 묶음은 running, 영상은 queued 로 둔다(Store.start).
    """
    entries = [dict(id=job_id, name=name, relative_path=name, path=source, digest=digest, duration=duration)
               for job_id, name in names.items()]
    batch_id = store.register(entries)
    store.start(batch_id, model)
    return batch_id
