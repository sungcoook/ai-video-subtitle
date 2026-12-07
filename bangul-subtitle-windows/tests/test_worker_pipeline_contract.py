"""Worker 가 작업 하나를 처리하는 호출 순서(trace)를 기준선 fixture 와 비교해 고정한다.

Worker 를 단계별로 나누기(추출) 전에 기록한 호출 순서가 리팩토링 뒤에도 같아야 한다.
- success: 체크포인트 확인 → 단계 표시 → 저장 → 정리 순서가 영상마다 지켜진다.
- stop: 중지 요청을 다음 영상 전에 확인(acknowledge)하고 배치를 끝낸다.
- invalid: 체크포인트 오류가 모델 로드보다 먼저 나고 오류 문구를 그대로 남긴다.
- iterator: 예전 방식으로 주입한 transcribe 반복자(generator)는 저장 뒤 close 된다.
실제 추론·렌더링은 하지 않는다. 가짜 객체: Checkpoint 가 체크포인트 관리자를, Iterator 가
faster-whisper 의 세그먼트 generator 를, model 이 Whisper 모델을 흉내 내고, Store 의 완료·중지·실패·배치 종료
메서드는 원래 동작을 부르면서 호출을 trace 에 기록하도록 감싼다.
fixture: tests/fixtures/worker_pipeline_baseline.json
  정책별 {trace, state, jobs, originals}. 각 작업은 오디오 트랙 확인(require_audio)부터 시작한다.
  Worker 처리 순서를 의도적으로 바꿨다면 trace_case 결과로 이 fixture 를 함께 갱신한다(tests/README.md 의 *_contract 규칙).
실행(bangul-subtitle-windows 에서): .venv/Scripts/python.exe -B -m unittest discover -s tests -p "test_worker_pipeline_contract.py"
  support 패키지를 쓰므로 discover 형식으로 돌린다. 전체 검사는 scripts/test.ps1.
"""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.config import Settings
from backend.app.errors import DomainError, JobStopped
from backend.app.store import Store
from backend.app.worker import Worker
from support.store_fixtures import register_videos


def trace_case(policy):
    """policy 시나리오로 배치 하나를 처리하고 호출 순서와 최종 상태를 돌려준다."""
    trace = []
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        source = root / 'synthetic.mp4'
        source.write_bytes(b'never decoded')
        store = Store(root / 'data/workspace.sqlite3')
        settings = Settings(root=root)
        count = 2 if policy in ('success', 'stop') else 1   # 순서·중지를 보려면 영상이 둘 있어야 한다
        batch_id = register_videos(store, source, {f'job-{index}': f'영상{index}.mp4' for index in range(count)})
        worker = Worker(store, settings)
        original_set_phase = worker.set_phase

        def set_phase(job_id, name, progress=False, heard=None):
            """Worker.set_phase 대역. 단계 표시 호출을 trace 에 남기고 원래 set_phase 를 부른다(DB 의 단계 기록은 그대로 진행)."""
            trace.append(['phase', job_id, name, progress])
            return original_set_phase(job_id, name, progress, heard)

        def load(name, repo=None):
            """Worker.load_model 대역. 모델 이름·저장소를 trace 에 남기고 가짜 model 을 돌려준다(가중치를 읽지 않음)."""
            trace.append(['load', name, repo])
            worker.model_name = name
            return model

        class Checkpoint:
            """checkpoints.checkpoint_manager 가 돌려주는 관리자 대역. open·transcribe·cleanup_completed 호출을 trace 에 남긴다.

            policy 'invalid' 면 open 이 DomainError(409)를, 'stop' 이면 transcribe 가 중지를 요청하고 JobStopped 를 낸다.
            """

            def open(self, job, options, create=False):
                trace.append(['open', job['id'], options, create])
                if policy == 'invalid':
                    raise DomainError('합성 체크포인트 오류', 409)
                return dict(opened=job['id'])

            def transcribe(self, model, job, options, check, phase, payload=None):
                trace.append(['transcribe', job['id']])
                # 연 payload 를 그대로 받는다(다시 열면 원본 영상 전체를 또 해시한다). 어긋나면 실패 trace 가 된다.
                assert payload == dict(opened=job['id'])
                phase('transcription')
                if policy == 'stop':
                    store.request_stop(batch_id)
                    raise JobStopped()
                return [dict(start=.1, end=.8, text='합성 자막')]

            def cleanup_completed(self, job_id):
                trace.append(['cleanup', job_id])

        class Iterator:
            """세그먼트 하나를 내고 끝나는 generator 흉내. close 호출을 기록한다."""
            def __init__(self):
                self.done = False

            def __iter__(self):
                return self

            def __next__(self):
                if self.done:
                    raise StopIteration
                self.done = True
                return SimpleNamespace(start=.1, end=.8, text=' 합성 자막 ', words=None)

            def close(self):
                trace.append(['generator_close'])

        def transcribe(path, **options):
            """policy 'iterator' 의 가짜 Whisper transcribe. faster-whisper 처럼 (세그먼트 반복자, 정보) 쌍을 돌려준다."""
            trace.append(['iterator_options', options])
            return Iterator(), SimpleNamespace(duration=1)

        # iterator 정책은 transcribe 만 가진 예전 방식 모델, 나머지는 Checkpoint.transcribe 가 쓰는 모델 흉내다
        # (feature_extractor 를 가진 모델은 체크포인트 경로로 인식한다).
        if policy == 'iterator':
            model = SimpleNamespace(transcribe=transcribe)
        else:
            model = SimpleNamespace(feature_extractor=object())

        def manager(store_arg, settings_arg, job):
            """checkpoints.checkpoint_manager 대역. 어느 작업의 관리자를 만들었는지 trace 에 남기고 Checkpoint 를 돌려준다."""
            trace.append(['manager', job['id']])
            return Checkpoint()

        complete = store.complete
        acknowledge = store.acknowledge_stop
        fail = store.fail_job
        finish = store.finish_batch

        def completed(job_id, segments):
            """Store.complete 를 감싼다. 저장할 세그먼트를 trace 에 남긴 뒤 원래 메서드를 부른다."""
            trace.append(['complete', job_id, [dict(segment) for segment in segments]])
            return complete(job_id, segments)

        def stopped(job_id):
            """Store.acknowledge_stop 을 감싼다. 호출을 trace 에 남긴 뒤 원래 메서드를 부른다."""
            trace.append(['acknowledge_stop', job_id])
            return acknowledge(job_id)

        def failed(job_id, message):
            """Store.fail_job 을 감싼다. 작업 id 와 오류 문구를 trace 에 남긴 뒤 원래 메서드를 부른다."""
            trace.append(['failed', job_id, message])
            return fail(job_id, message)

        def finished(batch, **options):
            """Store.finish_batch 를 감싼다. 호출을 trace 에 남긴 뒤 원래 메서드를 부른다."""
            trace.append(['finish_batch'])
            return finish(batch, **options)

        with patch.object(worker, 'set_phase', side_effect=set_phase), \
             patch.object(worker, 'load_model', side_effect=load), \
             patch('backend.app.worker.require_audio_track',
                   side_effect=lambda path: trace.append(['require_audio'])), \
             patch('backend.app.checkpoints.checkpoint_manager', side_effect=manager), \
             patch.object(store, 'complete', side_effect=completed), \
             patch.object(store, 'acknowledge_stop', side_effect=stopped), \
             patch.object(store, 'fail_job', side_effect=failed), \
             patch.object(store, 'finish_batch', side_effect=finished):
            worker.batch(batch_id)
        batch = store.batch(batch_id)
        jobs = [dict(id=job['id'], state=job['state'], error=job['error'], processed=job['processed'],
                     progress=job['progress']) for job in batch['jobs']]
        originals = {job['id']: store.result(job['id'])['recognition_original']
                     for job in batch['jobs'] if job['state'] == 'completed'}
        return dict(trace=trace, state=batch['state'], jobs=jobs, originals=originals)


class WorkerPipelineTests(unittest.TestCase):
    """정책(success·stop·invalid·iterator)마다 trace_case 결과를 기준 fixture 의 같은 이름 항목과 통째로 비교한다."""

    def compare(self, policy):
        """fixtures/worker_pipeline_baseline.json 의 policy 항목과 trace_case(policy) 결과가 같은지 본다(한 글자라도 다르면 실패)."""
        fixture_path = Path(__file__).parent / 'fixtures/worker_pipeline_baseline.json'
        fixture = json.loads(fixture_path.read_text(encoding='utf-8'))
        self.assertEqual(trace_case(policy), fixture[policy])

    def test_confirmed_checkpoint_jobs_keep_phase_save_cleanup_order(self):
        """영상 2개가 각각 체크포인트 열기 → 단계 표시 → 저장 → 체크포인트 정리 순서로 처리된다."""
        self.compare('success')

    def test_stop_acknowledges_before_next_job_and_finishes_batch(self):
        """첫 영상 인식 중 중지를 요청하면 그 영상의 중지를 확인하고 다음 영상은 시작하지 않은 채 묶음을 끝낸다."""
        self.compare('stop')

    def test_checkpoint_error_precedes_model_load_and_keeps_message(self):
        """체크포인트 오류는 모델을 올리기 전에 나고, 그 오류 문구가 작업 실패 사유로 그대로 남는다."""
        self.compare('invalid')

    def test_legacy_injected_iterator_is_closed_after_save(self):
        """transcribe 만 가진 예전 방식 모델의 세그먼트 반복자는 결과 저장 뒤 close 된다(디코딩 자원을 놓게)."""
        self.compare('iterator')


if __name__ == '__main__':
    unittest.main()
