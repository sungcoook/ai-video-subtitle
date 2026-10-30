"""Whole-summary contracts; isolated SQLite/model doubles, no operational data."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.app.config import Settings
from backend.app.errors import DomainError
from backend.app.main import create_app
from backend.app.summary_generation import generate, units, fingerprint
from test_analysis import Model as OriginalModel
from test_analysis_topics import Model as OriginalPipelineModel, source


from summary_fixtures import answer
from backend.app.summary_generation import sentence_count
from backend.app.summary_context import prepare_chapters


class Model(OriginalModel):
    def generate(self,prompt,schema,check):
        if 'selected' in schema['properties'] or 'summary' in schema['properties'] or 'note' in schema['properties']:
            check();self.calls.append(prompt);return answer(prompt,schema)
        return super().generate(prompt,schema,check)


class PipelineModel(OriginalPipelineModel):
    def generate(self,prompt,schema,check):
        check();self.calls.append(prompt);return answer(prompt,schema)


class SummaryGenerationTests(unittest.TestCase):
    def test_short_summary_uses_actual_whole_text_and_original_evidence(self):
        s=source(['장비를 점검합니다.','작업 후 도구 3개를 정리합니다.']);m=PipelineModel();phases=[]
        value=generate(s,m,lambda:None,phase=phases.append)
        self.assertIn('3개',value['summary']);self.assertEqual(sentence_count(value['summary']),3)
        self.assertEqual({sid for c in value['summary_evidence'] for sid in c['evidence_ids']},{'s0','s1'})
        self.assertEqual(value['diagnostics']['generation_calls'],2)
        self.assertNotIn('chapters',value);self.assertEqual(phases,['loading','chunking','chunking','chapter_summary','summary'])

    def test_oversized_punctuationless_cue_has_no_text_loss(self):
        s=source(['문장부호없는한국어음성인식문구입니다'*70]);m=PipelineModel(budget=200)
        rows=units(s,m,lambda:None)
        self.assertGreater(len(rows),1);self.assertEqual(''.join(r['text'] for r in rows),s.segments[0].text)
        self.assertTrue(all(r['source_ids']==['s0'] for r in rows))

    def test_checkpoint_reuses_validated_generation_and_rejects_changed_input(self):
        s=source(['장비를 점검합니다.','도구를 정리합니다.']);saved=[];m=PipelineModel()
        value=generate(s,m,lambda:None,save=lambda v:saved.append(deepcopy(v)))
        with patch.object(m,'generate',side_effect=AssertionError('inference repeated')):
            resumed=generate(s,m,lambda:None,checkpoint=saved[-1])
        self.assertEqual(resumed['summary'],value['summary'])
        with self.assertRaises(DomainError):generate(source(['바뀐 자막입니다.']),m,lambda:None,checkpoint=saved[-1])

    def test_content_checks_never_reject_a_nonempty_response_or_retry_it(self):
        s=source(['장비를 점검합니다.','전원 차단 확인 전에는 작업을 시작하면 안 됩니다.','원본 파일을 보관합니다.'])
        for wrong in ('장비 99개를 점검합니다. 전원을 켜면 안 됩니다. 원본 파일을 보관합니다.',
                      'Check equipment. Keep the original file. Do not start work.',
                      '장비를 점검합니다. 원본 파일을 보관합니다.'):
            m=PipelineModel();original=m.generate
            def invalid(prompt,schema,check):
                m.calls.append(prompt)
                return {next(iter(schema['properties'])):wrong}
            m.generate=invalid
            result=generate(s,m,lambda:None)
            self.assertEqual(result['summary'],wrong)
            self.assertEqual(len(m.calls),2)

    def test_cancel_check_during_chunking(self):
        with self.assertRaises(InterruptedError):generate(source(['자막 원문입니다.']),PipelineModel(),lambda:(_ for _ in ()).throw(InterruptedError()))

    def test_conditions_are_prompt_guidance_not_a_blocking_repair_loop(self):
        s=source(['장비를 점검합니다.','확인 전에는 전원을 켜면 안 됩니다.','도구를 정리합니다.']);m=PipelineModel()
        attempts=[]
        def omit(prompt,schema,check):
            attempts.append(prompt)
            if 'note' in schema['properties']:return dict(note='장비를 점검하고 도구를 정리합니다.')
            return answer(prompt,schema)
        m.generate=omit
        value=generate(s,m,lambda:None)
        self.assertIn('s1',{sid for c in value['summary_evidence'] for sid in c['evidence_ids']})
        self.assertFalse(any('검증 보완:' in p for p in attempts))
        self.assertEqual(len(attempts),2)


class SummaryServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.settings = Settings(root=Path(self.temp.name))
        self.client = TestClient(create_app(self.settings, model_factory=lambda _: None,
                                           analysis_factory=Model, summary_factory=Model, summary_auto_enabled=True))
        self.client.__enter__(); self.addCleanup(lambda: self.client.__exit__(None,None,None))
        self.store, self.worker = self.client.app.state.store, self.client.app.state.worker
        self.summaries = self.client.app.state.summaries
        self.headers = {'X-Workspace-Token':self.client.get('/api/config').json()['token']}
        path = self.settings.root/'synthetic.mp4'; path.write_bytes(b'fixture')
        self.bid = self.store.register([dict(id='summary-a',name='합성.mp4',relative_path='합성.mp4',path=path,digest='a'*64,duration=60)])
        self.store.start(self.bid, 'turbo')
        self.store.complete('summary-a', [dict(start=0,end=20,text='작업 전에 장비를 점검합니다.'),
                                          dict(start=25,end=50,text='작업 후에는 도구 3개를 정리합니다.')])
        self.store.finish_batch(self.bid)
        analyses=self.client.app.state.analyses
        for rid in analyses.recover('summary-a',enqueue=False):analyses.execute(rid)
        self.assertTrue(analyses.status('summary-a')['available'])
        self.summaries.model.calls.clear();self.summaries.model.embedding.calls=0

    def finish(self):
        self.summaries.recover(); self.worker.queue.join()
        value = self.summaries.status('summary-a')
        self.assertTrue(value['available'], value)
        return value

    def test_stt_registers_atomically_and_uses_distinct_summary_model(self):
        with self.store.connection() as db:
            rows = db.execute('SELECT * FROM summary_runs').fetchall()
        self.assertEqual(len(rows),1); self.assertEqual(rows[0]['source_revision'],0)
        self.assertIsNot(self.summaries.model, self.client.app.state.analyses.model)
        result = self.finish()['result']
        self.assertIn('정리', result['summary'])
        self.assertEqual(result['source_revision'],0)
        self.assertNotIn('chapter_summary',json.dumps(result))

    def test_auth_missing_video_and_idempotent_request(self):
        self.assertEqual(self.client.post('/api/videos/summary-a/summary').status_code,403)
        self.assertEqual(self.client.get('/api/videos/missing/summary').status_code,404)
        first = self.finish()['result']; calls = list(self.summaries.model.calls)
        response = self.client.post('/api/videos/summary-a/summary', headers=self.headers)
        self.assertEqual(response.status_code,200)
        self.worker.queue.join()
        self.assertEqual(response.json()['result']['summary_id'],first['summary_id'])
        self.assertEqual(self.summaries.model.calls,calls)

    def test_save_invalidates_summary_and_refresh_uses_saved_whole_text(self):
        old = self.finish()['result']; row = self.store.result('summary-a')['segments'][-1]
        self.store.save('summary-a',0,[dict(id=row['id'],text='마지막에는 보호구 2개를 정리합니다.')])
        value = self.summaries.status('summary-a')
        self.assertEqual(value['status'],'stale'); self.assertIsNone(value['result'])
        self.summaries.request('summary-a'); value = self.finish()['result']
        self.assertEqual(value['source_revision'],1)
        self.assertGreater(value['summary_revision'],old['summary_revision'])
        self.assertIn('2개',value['summary'])

    def test_failure_does_not_invalidate_chapters_subtitles_or_json(self):
        self.client.app.state.analyses.request('summary-a'); self.worker.queue.join()
        before = self.client.get('/api/videos/summary-a/analysis/download?format=json').content
        with patch.object(self.summaries.model,'generate',side_effect=DomainError('격리 요약 실패',503)):
            self.summaries.recover(); self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'],'failed')
        self.assertEqual(self.client.get('/api/videos/summary-a/analysis/download?format=json').content,before)
        self.assertEqual(self.store.job('summary-a')['state'],'completed')
        self.assertEqual(self.client.get('/api/videos/summary-a/download?format=txt').status_code,200)
        self.summaries.request('summary-a'); self.finish()

    def test_cancel_running_summary_cannot_publish_or_cancel_chapters(self):
        entered, release = threading.Event(), threading.Event()
        original = self.summaries.model.generate
        def held(*args):
            entered.set(); release.wait(3); return original(*args)
        with patch.object(self.summaries.model,'generate',side_effect=held):
            self.summaries.recover(); self.assertTrue(entered.wait(3))
            self.client.post('/api/videos/summary-a/summary/cancel',headers=self.headers)
            release.set(); self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'],'cancelled')
        self.assertFalse(self.summaries.status('summary-a')['available'])
        self.assertEqual(self.store.job('summary-a')['state'],'completed')

    def test_changed_revision_during_generation_stays_stale(self):
        original = self.summaries.model.generate
        def changed(*args):
            value=original(*args)
            row=self.store.result('summary-a')['segments'][0]
            self.store.save('summary-a',0,[dict(id=row['id'],text='저장된 새로운 원문입니다.')])
            return value
        with patch.object(self.summaries.model,'generate',side_effect=changed):
            self.summaries.recover(); self.worker.queue.join()
        value=self.summaries.status('summary-a')
        self.assertFalse(value['available']); self.assertEqual(value['freshness'],'stale')
        self.assertEqual(self.store.result('summary-a')['segments'][0]['saved_text'],'저장된 새로운 원문입니다.')

    def test_cancelled_request_reuses_completed_chapter_notes_on_retry(self):
        entered,release=threading.Event(),threading.Event()
        original=self.summaries.model.generate
        def held(prompt,schema,check):
            if 'summary' in schema['properties']:
                entered.set();release.wait(3)
            return original(prompt,schema,check)
        with patch.object(self.summaries.model,'generate',side_effect=held):
            self.summaries.recover();self.assertTrue(entered.wait(3))
            self.summaries.cancel('summary-a');release.set();self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'],'cancelled')
        self.summaries.model.calls.clear()
        self.summaries.request('summary-a');value=self.finish()['result']
        self.assertGreater(value['diagnostics']['cache_hits'],0)
        self.assertEqual(value['diagnostics']['generation_calls'],1)
        self.assertEqual(len(self.summaries.model.calls),1)

    def test_missing_resources_keep_request_pending_without_touching_stt(self):
        with patch.object(self.summaries.model,'readiness',return_value=dict(available=False,reason='모델 없음')):
            self.summaries.recover()
            self.assertEqual(self.summaries.status('summary-a')['blocked_reason'],'MODEL_MISSING')
        self.assertEqual(self.store.job('summary-a')['state'],'completed')
        self.finish()

    def test_pending_request_for_old_revision_reports_stale_and_is_superseded(self):
        with patch.object(self.summaries.model,'readiness',return_value=dict(available=False,reason='모델 없음')):
            self.summaries.recover()
            row=self.store.result('summary-a')['segments'][0]
            self.store.save('summary-a',0,[dict(id=row['id'],text='저장된 새로운 원문입니다.')])
            value=self.summaries.status('summary-a')
            self.assertEqual(value['status'],'stale'); self.assertEqual(value['requested_source_revision'],0)
            self.assertIsNone(value['blocked_reason']); self.assertIsNone(value['phase'])
            self.summaries.request('summary-a')
        with self.store.connection() as db:
            states=[(r['state'],r['source_revision']) for r in db.execute("SELECT state,source_revision FROM summary_runs WHERE job_id='summary-a' ORDER BY summary_revision")]
        self.assertEqual(states,[('cancelled',0),('pending',1)])
        value=self.finish()
        self.assertTrue(value['available']); self.assertEqual(value['source_revision'],1)

    def test_pending_summary_blocks_destructive_reset(self):
        with self.store.connection() as db: db.execute("UPDATE batches SET state='stopped' WHERE id=?",(self.bid,))
        with self.assertRaises(DomainError) as error: self.client.app.state.resetter.manifest(self.bid)
        self.assertIn('전체 요약',str(error.exception))

    def test_status_and_navigation_never_generate(self):
        before=list(self.summaries.model.calls)
        for _ in range(3): self.client.get('/api/videos/summary-a/summary')
        self.assertEqual(self.summaries.model.calls,before)

    def test_shutdown_recovery_resumes_running_snapshot(self):
        from backend.app.summary_service import Summaries
        with self.store.connection() as db: db.execute("UPDATE summary_runs SET state='running'")
        resumed=Summaries(self.store,self.worker,self.summaries.model,auto_enabled=False)
        self.summaries=self.worker.summaries=self.client.app.state.summaries=resumed
        self.finish()

    def test_native_io_error_during_shutdown_is_queued_and_resumable(self):
        def interrupted(check):
            self.summaries.stopping.set();raise OSError('owned model stopped')
        with patch.object(self.summaries.model,'start',side_effect=interrupted):
            self.summaries.recover();self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'],'queued')
        from backend.app.summary_service import Summaries
        resumed=Summaries(self.store,self.worker,self.summaries.model,auto_enabled=False)
        self.summaries=self.worker.summaries=self.client.app.state.summaries=resumed
        self.finish()

    def test_failed_publication_reuses_validated_checkpoint_on_retry(self):
        original=self.summaries.update
        def fail_publish(rid,**values):
            if values.get('state')=='completed': raise DomainError('격리된 저장 실패',503)
            return original(rid,**values)
        with patch.object(self.summaries,'update',side_effect=fail_publish):
            self.summaries.recover();self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'],'failed')
        self.assertEqual(self.summaries.status('summary-a')['error_code'],'STORAGE_FAILED')
        with patch.object(self.summaries.model,'generate',side_effect=AssertionError('inference repeated')):
            self.summaries.request('summary-a');self.finish()

    def test_other_stt_work_precedes_summary_and_embedding_is_not_required(self):
        with self.store.connection() as db: db.execute("UPDATE jobs SET state='queued' WHERE id='summary-a'")
        self.summaries.recover();self.worker.queue.join()
        self.assertEqual(self.summaries.model.calls,[])
        with self.store.connection() as db: db.execute("UPDATE jobs SET state='completed' WHERE id='summary-a'")
        with patch.object(self.summaries.model,'readiness',return_value=dict(available=True,embedding=dict(available=False))):
            self.finish()
        self.assertEqual(self.summaries.model.embedding.calls,0)

    def test_running_source_conflict_can_be_cancelled_and_refreshed(self):
        # Only a request that is already generating blocks a refresh; unstarted ones are superseded.
        entered,release=threading.Event(),threading.Event()
        original=self.summaries.model.generate
        def held(*args):
            entered.set();release.wait(3);return original(*args)
        with patch.object(self.summaries.model,'generate',side_effect=held):
            self.summaries.recover();self.assertTrue(entered.wait(3))
            row=self.store.result('summary-a')['segments'][0]
            self.store.save('summary-a',0,[dict(id=row['id'],text='갱신한 원문입니다.')])
            with self.assertRaises(DomainError):self.summaries.request('summary-a')
            self.summaries.cancel('summary-a');release.set();self.worker.queue.join()
        self.summaries.request('summary-a')
        self.assertEqual(self.finish()['result']['source_revision'],1)

    def test_model_loading_failure_and_storage_recovery_preserve_stt(self):
        with patch.object(self.summaries.model,'start',side_effect=DomainError('모델 로딩 실패',503)):
            self.summaries.recover();self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['status'],'failed')
        self.assertEqual(self.store.job('summary-a')['state'],'completed')
        with self.store.connection() as db:
            db.execute("UPDATE summary_runs SET state='queued'")
            rid=db.execute('SELECT id FROM summary_runs').fetchone()['id']
        self.summaries.storage_failed(rid)
        self.assertEqual(self.summaries.status('summary-a')['error_code'],'STORAGE_FAILED')

    def test_concurrent_requests_share_one_active_run(self):
        entered,release=threading.Event(),threading.Event();original=self.summaries.model.generate
        def held(*args):
            entered.set();release.wait(5);return original(*args)
        responses=[]
        with patch.object(self.summaries.model,'generate',side_effect=held):
            self.summaries.recover();self.assertTrue(entered.wait(3))
            threads=[threading.Thread(target=lambda:responses.append(self.client.post('/api/videos/summary-a/summary',headers=self.headers))) for _ in range(2)]
            for thread in threads:thread.start()
            for thread in threads:thread.join(3)
            release.set();self.worker.queue.join()
        self.assertEqual(len(responses),2)
        self.assertTrue(all(response.status_code==200 for response in responses))
        self.assertEqual(len({response.json()['run_id'] for response in responses}),1)
        self.assertEqual(len(self.summaries.model.calls),2)

    def test_title_only_change_marks_summary_and_workflow_stale(self):
        old = self.finish()['result']
        with self.store.connection() as db:
            row = db.execute("SELECT id,result FROM analysis_runs WHERE job_id='summary-a' AND state='completed' ORDER BY analysis_revision DESC LIMIT 1").fetchone()
            value = json.loads(row['result']); value['chapters'][0]['title'] = '장비 점검과 도구 정리'
            db.execute('UPDATE analysis_runs SET result=? WHERE id=?', (json.dumps(value,ensure_ascii=False),row['id']))
        self.assertEqual(self.summaries.status('summary-a')['status'], 'stale')
        batch = self.client.get('/api/batches/'+self.bid).json()
        self.assertEqual(batch['workflow_completed'], 0)
        self.summaries.request('summary-a'); fresh = self.finish()['result']
        self.assertNotEqual(old['diagnostics']['chapter_hash'], fresh['diagnostics']['chapter_hash'])

    def test_request_freezes_titles_before_execution_and_detects_later_changes(self):
        self.summaries.cancel('summary-a')
        with patch.object(self.worker,'submit_summary'):
            requested=self.summaries.request('summary-a')
        with self.store.connection() as db:
            row=db.execute("SELECT id,result FROM analysis_runs WHERE job_id='summary-a' AND state='completed'").fetchone()
            value=json.loads(row['result']);old_title=value['chapters'][0]['title']
            value['chapters'][0]['title']='새로 바뀐 목차 제목'
            db.execute('UPDATE analysis_runs SET result=? WHERE id=?',(json.dumps(value,ensure_ascii=False),row['id']))
        self.summaries.execute(requested['run_id'])
        self.assertIn(old_title,self.summaries.model.calls[0])
        self.assertNotIn('새로 바뀐 목차 제목',self.summaries.model.calls[0])
        self.assertFalse(self.summaries.status('summary-a')['available'])

    def test_changed_chapter_ownership_marks_completed_summary_stale(self):
        old=self.finish()['result']
        with self.store.connection() as db:
            row=db.execute("SELECT id,result FROM analysis_runs WHERE job_id='summary-a' AND state='completed' ORDER BY analysis_revision DESC LIMIT 1").fetchone()
            value=json.loads(row['result']);original=value['chapters'][0]
            ids=original['owned_segment_ids']
            self.assertEqual(len(ids),2)
            value['chapters']=[dict(original,owned_segment_ids=ids[:1],source_segment_ids=ids[:1],end_ms=20000),
                dict(original,id='chapter-002',owned_segment_ids=ids[1:],source_segment_ids=ids[1:],start_ms=25000)]
            db.execute('UPDATE analysis_runs SET result=? WHERE id=?',(json.dumps(value,ensure_ascii=False),row['id']))
        self.assertEqual(self.summaries.status('summary-a')['status'],'stale')
        self.assertEqual(self.client.get('/api/batches/'+self.bid).json()['workflow_completed'],0)
        self.summaries.request('summary-a');fresh=self.finish()['result']
        self.assertNotEqual(old['diagnostics']['chapter_hash'],fresh['diagnostics']['chapter_hash'])
        self.assertEqual(fresh['source_revision'],old['source_revision'])

    def test_status_exposes_chapter_progress_without_internal_notes(self):
        original=self.summaries.model.generate;seen=[]
        def observe(*args):
            seen.append(self.summaries.status('summary-a'))
            return original(*args)
        with patch.object(self.summaries.model,'generate',side_effect=observe):self.finish()
        first=seen[0]
        self.assertEqual(first['phase'],'chapter_summary')
        self.assertEqual(first['progress']['chapter_index'],1)
        self.assertGreater(first['progress']['chapter_count'],0)
        self.assertNotIn('chapter_notes',json.dumps(first))

    def test_missing_chapters_fails_summary_without_removing_subtitles(self):
        before = self.store.result('summary-a')
        with self.store.connection() as db: db.execute("DELETE FROM analysis_runs WHERE job_id='summary-a'")
        self.summaries.recover(); self.worker.queue.join()
        self.assertEqual(self.summaries.status('summary-a')['error_code'], 'SUMMARY_CHAPTERS_REQUIRED')
        self.assertEqual(self.store.result('summary-a'), before)

    def test_failed_chapters_release_summary_wait_reason(self):
        with self.store.connection() as db: db.execute("UPDATE analysis_runs SET state='queued' WHERE job_id='summary-a'")
        self.summaries.recover(enqueue=False)
        self.assertEqual(self.summaries.status('summary-a')['blocked_reason'], 'CHAPTERS_REQUIRED')
        with self.store.connection() as db: db.execute("UPDATE analysis_runs SET state='failed' WHERE job_id='summary-a'")
        self.summaries.recover(enqueue=False)
        result = self.summaries.status('summary-a')
        self.assertEqual(result['status'], 'failed')
        self.assertIsNone(result['blocked_reason'])


if __name__ == '__main__': unittest.main()
