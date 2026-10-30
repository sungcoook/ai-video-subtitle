"""Accepted repair plan: exact text, measured times, bounded cues and revision drafts."""
from copy import deepcopy
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from backend.app.adaptive_segmentation import validate_candidate
from backend.app.recognition_model import create_whisper_model, text_context_tokens
from backend.app.segmentation import segment_subtitles
from backend.app.store import Store, DomainError, export_text
from backend.app.subtitle_reflow import readable_regroup
from backend.app.subtitle_reflow_preview import preview_reflow


def fragments():
    words=['오늘은','새로운','교육의','기본','내용과','필요한','절차를','차근차근','설명하고','함께','확인해','보겠습니다']
    return [dict(start=i*.65,end=(i+1)*.65,text=t) for i,t in enumerate(words)]


def timed(text):
    words=[];cursor=0
    for part in re.findall(r'\s*\S+',text):
        end=cursor+max(.25,len(part)/7)
        words.append(dict(start=cursor,end=end,word=part));cursor=end
    return dict(start=0,end=cursor,text=text,words=words)


class ReflowTests(unittest.TestCase):
    def test_fragmented_speech_without_speaker_ids_is_repaired_in_both_modes(self):
        for mode in ('auto','adaptive'):
            source=fragments();before=deepcopy(source);report={}
            out,_,_=readable_regroup(source,20,report,mode=mode)
            self.assertLess(len(out),len(source));self.assertGreater(report['applied'],0)
            self.assertEqual(source,before);self.assertEqual(report['fragmented_output_count'],0)
            validate_candidate(source,list(range(len(source))),out,20)
            self.assertNotIn('speaker_id',out[0])

    def test_ordinary_cues_remain_exact_without_analyzer(self):
        source=[dict(start=0,end=4,text='오늘 교육 내용을 함께 확인하겠습니다.'),dict(start=4,end=7,text='실제 사례를 보면서 설명하겠습니다.')]
        with patch('backend.app.subtitle_reflow._language',side_effect=AssertionError('unnecessary analysis')):
            self.assertEqual(readable_regroup(source,10,mode='auto')[0],source)

    def test_known_speaker_change_is_a_hard_boundary(self):
        source=fragments()
        for i,s in enumerate(source):s['speaker_id']='A' if i<6 else 'B'
        out,_,_=readable_regroup(source,20)
        self.assertTrue(all(not(s['start']<3.9-1e-6 and s['end']>3.9+1e-6) for s in out))

    def test_long_pause_does_not_get_bridged(self):
        source=fragments()
        for s in source[6:]:s['start']+=3;s['end']+=3
        out,_,_=readable_regroup(source,20)
        self.assertTrue(all(not(s['start']<3.9 and s['end']>6.9) for s in out))

    def test_countdowns_and_short_responses_stay_independent(self):
        for words in (['하나','둘','셋 시작!'],['3','2','1'],['네.','아니요.','그렇군요.','맞아요.']):
            source=[dict(start=i*.5,end=(i+1)*.5,text=t) for i,t in enumerate(words)]
            self.assertEqual(readable_regroup(source,10)[0],source)

    def test_dialogue_marker_is_not_joined_to_neighbors(self):
        source=fragments();source[5]['text']='- 질문입니다.'
        out,_,_=readable_regroup(source,20)
        marked=[s for s in out if '- 질문입니다.' in s['text']]
        self.assertEqual([(s['start'],s['end']) for s in marked],[(source[5]['start'],source[5]['end'])])

    def test_long_timed_speech_splits_preserving_every_character(self):
        source=[timed('지금 설명하는 내용은 매우 중요한 기본 절차입니다. 다음 단계에서는 실제 사례를 가지고 필요한 확인 사항을 자세하게 설명하겠습니다.')]
        out,_,_=readable_regroup(source,30)
        self.assertGreater(len(out),1);validate_candidate(source,[0],out,30)
        self.assertEqual(''.join(s['text'] for s in out),source[0]['text'])
        self.assertTrue(all(s['end']-s['start']<=8.001 and len(s['text'])<=48 for s in out))

    def test_untimed_long_source_is_not_given_invented_word_times(self):
        source=[dict(start=0,end=20,text='시간 정보가 없는 긴 원본 문구를 그대로 보존합니다.')];report={}
        out,_,note=readable_regroup(source,25,report)
        self.assertEqual(out,source);self.assertTrue(report['needs_review']);self.assertIn('확인',note)
        self.assertIn('unavailable',report['decisions'][0]['reason'])

    def test_point_aligned_word_is_attached_without_losing_text(self):
        source=[timed('앞서 말한 내용을 자세히 살펴보고 실제 사례에 어떻게 적용할지 함께 생각해 보겠습니다. 다음 단계도 설명하겠습니다.')]
        source[0]['words'][5]['end']=source[0]['words'][5]['start']
        out,_,_=readable_regroup(source,30)
        self.assertGreater(len(out),1);validate_candidate(source,[0],out,30)
        self.assertEqual(''.join(s['text'] for s in out),source[0]['text'])

    def test_mismatched_word_alignment_is_not_used(self):
        source=[dict(start=0,end=20,text='원문을 보존해야 합니다.',words=[dict(start=1,end=2,word='다른 문구')])]
        self.assertEqual(readable_regroup(source,25)[0],source)

    def test_auxiliary_negation_and_modifiers_are_not_cut(self):
        source=[timed('바로 이러한 이야기에도 로고스 이성을 중시하지 않은 동양의 전통을 확인할 수 있습니다. 다음 내용도 아주 중요한 설명입니다.')]
        out,_,_=readable_regroup(source,30)
        self.assertFalse(any(s['text'].strip().endswith(('중시하지','바로','아주')) for s in out[:-1]))
        validate_candidate(source,[0],out,30)

    def test_long_limits_cannot_be_worsened_by_merge(self):
        source=[dict(start=0,end=2,text='관형어가 붙은'),dict(start=2,end=9,text='긴 원본 문구를 안전하게 보존하기 위해 원래의 긴 구간을 더 늘리지 않습니다. 다음 문구도 함께 확인합니다.')]
        report={};out,_,_=readable_regroup(source,12,report)
        self.assertLessEqual(max(len(s['text']) for s in out),max(48,max(len(s['text']) for s in source)))
        self.assertLessEqual(max(s['end']-s['start'] for s in out),8.001)

    def test_analysis_failure_keeps_original_with_error_location(self):
        source=fragments();report={}
        with patch('backend.app.subtitle_reflow._language',side_effect=RuntimeError('synthetic')):
            out,_,_=readable_regroup(source,20,report)
        self.assertEqual(out,source);self.assertTrue(report['needs_review'])
        self.assertEqual(report['decisions'][0]['error']['type'],'RuntimeError')
        self.assertTrue(report['decisions'][0]['error']['frames'])

    def test_empty_and_invalid_originals(self):
        self.assertEqual(readable_regroup([],20)[0],[])
        for source in ([dict(start=1,end=0,text='역전')],[dict(start=0,end=30,text='범위')],
                       [dict(start=0,end=3,text='앞'),dict(start=2,end=4,text='겹침')]):
            with self.assertRaises(ValueError):readable_regroup(source,20)

    def test_fixed_time_mode_keeps_its_contract(self):
        source=fragments();out,_,note=segment_subtitles(source,5,'time',20)
        self.assertEqual(''.join(''.join(s['text'].split()) for s in out),''.join(s['text'] for s in source))
        self.assertIsNone(note)


class ReflowFixture(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        root=Path(self.temp.name);self.store=Store(root/'data/workspace.sqlite3')
        source=root/'source.mp4';source.write_bytes(b'synthetic input, not decoded')
        batch=self.store.register([dict(id='job',name='source.mp4',relative_path='source.mp4',path=source,digest='f'*64,duration=20)])
        self.store.start(batch,'turbo',segmentation_mode='auto');self.store.claim_job('job');self.raw=fragments()

    def finish_legacy(self):
        with patch('backend.app.store.segment_subtitles',return_value=(deepcopy(self.raw),'original',None)):
            self.store.complete('job',self.raw)
        return self.store.result('job')

    @staticmethod
    def items(result):
        return [dict(id=s['id'],start=s['start'],end=s['end'],text=s['saved_text'],source_ids=s.get('source_ids',[s['id']])) for s in result['segments']]


class ReflowStorageTests(ReflowFixture):
    def test_completion_saves_v2_audit_and_original(self):
        self.store.complete('job',self.raw);result=self.store.result('job')
        self.assertEqual(result['recognition_original'],self.raw);self.assertLess(len(result['segments']),len(self.raw))
        self.assertEqual(result['segmentation_report']['version'],2)
        self.assertEqual(result['segmentation_report']['scope'],'initial_generation')

    def test_numpy_restored_times_have_serializable_audit(self):
        import json
        import numpy as np
        raw=[{**s,'start':np.float64(s['start']),'end':np.float64(s['end'])} for s in self.raw]
        self.store.complete('job',raw);result=self.store.result('job')
        self.assertEqual(result['segmentation_report']['version'],2)
        json.dumps(result['segmentation_report'],allow_nan=False)

    def test_audit_failure_does_not_accept_untraceable_changes(self):
        with patch.object(Path,'write_text',side_effect=OSError('synthetic full disk')):
            self.store.complete('job',self.raw)
        result=self.store.result('job')
        self.assertEqual(len(result['segments']),len(self.raw))
        self.assertEqual(result['job']['segmentation_timing'],'auto-original')
        self.assertTrue(result['segmentation_quality']['needs_review'])

    def test_preview_is_draft_only_and_save_preserves_originals(self):
        before=self.finish_legacy();preview=preview_reflow(self.store,'job',0,self.items(before))
        self.assertEqual(self.store.result('job'),before)
        self.assertLess(len(preview['segments']),len(before['segments']))
        items=[dict(id=s['id'],start=s['start'],end=s['end'],text=s['saved_text'],source_ids=s['source_ids']) for s in preview['segments']]
        saved=self.store.save('job',0,[],segments=items)
        self.assertEqual(saved['job']['revision'],1);self.assertEqual(saved['recognition_original'],self.raw)
        self.assertEqual(saved['original_segments'],before['original_segments'])
        for fmt in ('txt','srt','vtt','smi'):self.assertTrue(export_text(saved['segments'],fmt))
        with self.assertRaises(DomainError):preview_reflow(self.store,'job',0,items)

    def test_current_edits_survive_reconstruction(self):
        before=self.finish_legacy();items=self.items(before);items[0]['text']='사용자가 수정한 원문'
        preview=preview_reflow(self.store,'job',0,items)
        joined=''.join(''.join(s['saved_text'].split()) for s in preview['segments'])
        self.assertEqual(joined,''.join(''.join(s['text'].split()) for s in items))
        self.assertIn('사용자가수정한원문',joined);self.assertEqual(self.store.result('job'),before)


class PromptPolicyTests(unittest.TestCase):
    def test_only_previous_timestamp_tokens_are_removed(self):
        self.assertEqual(text_context_tokens([1000,4,6,1040,8,1060],1000),[4,6,8])

    def test_adapter_preserves_current_timestamps_prefix_and_hotwords(self):
        class Base:
            def __init__(self,path,**kwargs):pass
            def get_prompt(self,tokenizer,previous_tokens,**kwargs):return previous_tokens,kwargs
        class Tokenizer:timestamp_begin=1000
        with patch('faster_whisper.WhisperModel',Base):model=create_whisper_model('local-only',device='cpu')
        tokens,options=model.get_prompt(Tokenizer(),[1000,2,3,1040],prefix='지금',hotwords='고유명사')
        self.assertEqual(tokens,[2,3]);self.assertFalse(options['without_timestamps'])
        self.assertEqual(options['prefix'],'지금');self.assertEqual(options['hotwords'],'고유명사')


class ReflowRouteTests(ReflowFixture):
    def test_route_auth_revision_and_draft_no_write(self):
        from fastapi.testclient import TestClient
        from backend.app.config import Settings
        from backend.app.main import create_app
        before=self.finish_legacy()
        with TestClient(create_app(Settings(root=Path(self.temp.name)),model_factory=lambda _:None)) as client:
            config=client.get('/api/config').json()
            self.assertEqual(config['capabilities']['subtitle_reflow'],1)
            headers={'X-Workspace-Token':config['token']}
            body=dict(revision=0,segments=self.items(before),mode='adaptive')
            url='/api/videos/job/reflow'
            self.assertEqual(client.post(url,json=body).status_code,403)
            self.assertEqual(client.post(url,json=body,headers={**headers,'Origin':'https://invalid.example'}).status_code,403)
            response=client.post(url,json=body,headers=headers)
            self.assertEqual(response.status_code,200);self.assertGreater(response.json()['report']['applied'],0)
            self.assertEqual(self.store.result('job'),before)
            self.assertEqual(client.post(url,json={**body,'revision':99},headers=headers).status_code,409)
            self.assertEqual(client.post(url,json={**body,'mode':'invented'},headers=headers).status_code,422)
            self.assertEqual(client.post('/api/videos/missing/reflow',json=body,headers=headers).status_code,404)


class PromptCheckpointTests(ReflowFixture):
    def test_policy_identity_requires_explicit_restart_for_legacy_checkpoint(self):
        from backend.app.checkpoints import Checkpoints
        from backend.app.config import Settings
        from backend.app.worker import Worker
        manager=Checkpoints(self.store,Settings(root=Path(self.temp.name)))
        job=self.store.job('job');options=Worker.inference_options(job)
        self.assertTrue(options['word_timestamps'])
        payload=manager.open(job,options,create=True)
        self.assertEqual(payload['identity']['prompt_policy'],'text-context-v1')
        self.assertEqual(payload,manager.open(job,options))
        del payload['identity']['prompt_policy'];manager.write('job',payload)
        with self.assertRaises(DomainError) as caught:manager.open(job,options)
        self.assertEqual(caught.exception.status,409);self.assertIn('명시적으로',str(caught.exception))

    def test_resume_reuses_confirmed_window_and_adapter_filters_restored_prompt(self):
        import numpy as np
        from types import SimpleNamespace
        from backend.app.checkpoints import Checkpoints
        from backend.app.file_safety import sha256_file as digest_file
        from backend.app.config import Settings
        from backend.app.errors import JobStopped
        from backend.app.worker import Worker
        manager=Checkpoints(self.store,Settings(root=Path(self.temp.name)))
        with self.store.connection() as db:db.execute('UPDATE jobs SET duration=60 WHERE id="job"')
        job=self.store.job('job');options=Worker.inference_options(job)
        payload=manager.open(job,options,create=True)
        folder=manager.root/'job';folder.mkdir(parents=True);audio=folder/'audio.npy'
        np.save(audio,np.zeros(960000,dtype=np.float32),allow_pickle=False)
        payload.update(status='prepared',samples=960000,chunks=[],audio_sha256=digest_file(audio))
        manager.write('job',payload)
        calls=[]
        class Base:
            max_length=448;feature_extractor=SimpleNamespace(time_per_frame=.01)
            hf_tokenizer=SimpleNamespace(token_to_id=lambda _:1000)
            def __init__(self,*args,**kwargs):pass
            def get_prompt(self,tokenizer,previous_tokens,**kwargs):return previous_tokens
            def transcribe(self,audio,**kwargs):
                previous=kwargs.get('initial_prompt',[])
                calls.append((len(audio),self.get_prompt(SimpleNamespace(timestamp_begin=1000),previous)))
                def generate():
                    for seek,start,end,label in ([(0,.12,9.34,'첫 창'),(3000,30.12,39.34,'다음 창')] if not previous else [(0,.12,9.34,'다음 창')]):
                        yield SimpleNamespace(seek=seek,start=start,end=end,text=label,words=None,tokens=[1000,12,1040],temperature=0)
                return generate(),None
        with patch('faster_whisper.WhisperModel',Base):model=create_whisper_model('synthetic')
        count=[0]
        def stop():
            count[0]+=1
            if count[0]==3:raise JobStopped()
        with self.assertRaises(JobStopped):manager.transcribe(model,job,options,stop,lambda *a,**k:None)
        confirmed=manager.read('job')
        self.assertEqual(confirmed['cursor'],480000);self.assertEqual(len(confirmed['raw']),1)
        self.assertEqual(confirmed['prompt'],[12])
        raw=manager.transcribe(model,job,options,lambda:None,lambda *a,**k:None)
        self.assertEqual([(s['start'],s['end']) for s in raw],[(.12,9.34),(30.12,39.34)])
        self.assertEqual(calls,[(960000,[]),(480000,[12])])
        self.assertEqual(manager.read('job')['status'],'eof')


if __name__=='__main__':unittest.main()
