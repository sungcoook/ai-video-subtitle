"""Sentence-first regression: no real Whisper inference or production DB writes."""
import io
import re
import tempfile
import time
import unittest
import zipfile
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from backend.app.sentence_segmentation import sentence_regroup
from backend.app.segmentation import segment_subtitles
from backend.app.store import Store, export_text
from backend.app.main import StartBody
from backend.app.config import ROOT, Settings
from backend.app.main import create_app
from fastapi.testclient import TestClient
from tests.test_app import video_bytes


def timed(text, start=0, step=.45):
    pieces = text.split(' ')
    words = [dict(start=start+i*step, end=start+(i+1)*step,
                  word=(' ' if i else '')+word) for i, word in enumerate(pieces)]
    return dict(start=start, end=start+len(pieces)*step, text=text, words=words)


EXAMPLES = {
    'continued': [timed('객실 카드 반납함에'), timed('생활관 카드를 반납해 주시고 이동해 주세요.', 1.8)],
    'countdown': [timed('하나 둘 셋 시작!')],
    'no_punctuation': [timed('오늘은 안전 교육을 진행합니다 다음 안내를 확인하세요')],
    'connective': [timed('안내를 확인하고 준비하면서 다음 장소로 이동해 주세요')],
    'enumeration': [timed('첫 번째, 두 번째, 세 번째 순서로 이동합니다')],
    'time_expression': [timed('교육은 18시 30분부터 시작합니다')],
    'long_sentence': [timed('교육을 시작하기 전에 안내 사항을 확인하고 준비물을 점검하면서 주변 사람들과 거리를 유지하고 지정된 장소로 천천히 이동한 다음 담당자의 설명을 끝까지 들으면서 안전 수칙에 따라 준비 운동을 진행해 주시기 바랍니다', step=.4)],
}


class SentenceTests(unittest.TestCase):
    def check_conservation(self, source, result):
        compact = lambda s: re.sub(r'\s+', '', s)
        self.assertEqual(compact(''.join(s['text'] for s in source)), compact(''.join(s['text'] for s in result)))
        self.assertTrue(all(s['text'].strip() and s['end'] > s['start'] >= 0 for s in result))
        self.assertTrue(all(a['end'] <= b['start'] for a, b in zip(result, result[1:])))

    def test_real_kiwi_examples_and_source_immutability(self):
        for name, source in EXAMPLES.items():
            with self.subTest(name=name):
                before = deepcopy(source)
                result, timing, note = sentence_regroup(source)
                self.assertNotEqual(timing, 'original-fallback')
                self.check_conservation(source, result)
                self.assertEqual(source, before)
                if name in ('countdown', 'connective', 'enumeration', 'time_expression', 'continued'):
                    self.assertEqual(len(result), 1)
                if name in ('long_sentence', 'no_punctuation'):
                    self.assertGreater(len(result), 1)
                if name == 'long_sentence':
                    self.assertFalse(result[-1]['text'].startswith('주시기'))

    def test_silence_splits_continuous_countdown(self):
        source = [timed('하나 둘'), timed('셋 시작!', 4)]
        result, _, _ = sentence_regroup(source)
        self.assertEqual(len(result), 2)
        self.check_conservation(source, result)

    def test_segment_times_without_word_times_are_not_invented(self):
        source = [dict(start=0, end=2, text='자료를 확인하고'), dict(start=2, end=4, text='이동해 주세요')]
        result, timing, _ = sentence_regroup(source)
        self.assertEqual(timing, 'sentence-segment')
        self.assertEqual([(s['start'], s['end']) for s in result], [(0, 4)])
        long = [dict(start=0, end=30, text='한 문장을 임의의 시간으로 자르지 않습니다')]
        result, _, note = sentence_regroup(long)
        self.assertEqual([(s['start'], s['end']) for s in result], [(0, 30)])
        self.assertIsNotNone(note)

    def test_mismatched_words_retain_source_text_and_original_bounds(self):
        source = [dict(start=1, end=3, text='보존할 실제 원문', words=[dict(start=1, end=3, word='다른 문구')])]
        result, mode, _ = sentence_regroup(source)
        self.assertEqual(result[0]['text'], source[0]['text'])
        self.assertEqual(mode, 'sentence-segment')

    def test_failure_and_invalid_timing_fall_back_without_rewriting(self):
        class Broken:
            def split_into_sents(self, *args, **kwargs): raise RuntimeError('analysis failed')
        source = [timed('변경하지 않을 원문입니다.')]
        result, mode, note = sentence_regroup(source, Broken())
        self.assertEqual(result, source)
        self.assertEqual(mode, 'original-fallback')
        self.assertIsNotNone(note)
        invalid = [dict(start=2, end=1, text='잘못된 시간')]
        self.assertEqual(sentence_regroup(invalid)[0], invalid)
        with patch('backend.app.sentence_segmentation._analyzer', side_effect=ImportError):
            self.assertEqual(sentence_regroup(source)[1], 'original-fallback')

    def test_existing_modes_and_api_schema(self):
        source = [timed('하나 둘 셋 시작!')]
        self.assertEqual(segment_subtitles(source, None, 'auto')[0], source)
        for value in (3, 5, 7, 10, 2.5):
            result, mode, note = segment_subtitles(source, value, 'time')
            self.check_conservation(source, result)
            self.assertEqual(mode, 'word')
        self.assertIsNone(StartBody(model='small').segmentation_mode)
        self.assertEqual(StartBody(model='small', segmentation_mode='sentence').segmentation_mode, 'sentence')
        with self.assertRaises(ValueError): segment_subtitles(source, 5, 'sentence')

    def test_store_save_exports_and_legacy_are_isolated(self):
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder)/'workspace.sqlite3')
            bid = store.register([dict(id='new', name='new.mp4', relative_path='new.mp4',
                                       path=Path(folder)/'new.mp4', digest='test', duration=8)])
            store.start(bid, 'small', segmentation_mode='sentence')
            raw = EXAMPLES['no_punctuation']
            store.complete('new', raw)
            store.finish_batch(bid)
            before = store.result('new')
            self.assertEqual(before['recognition_original'], raw)
            self.assertEqual(before['job']['segmentation_mode'], 'sentence')
            row = before['segments'][0]
            store.save('new', 0, [dict(id=row['id'], text='사용자가 저장한 문구')])
            saved = store.result('new')
            for fmt in ('txt', 'srt', 'vtt', 'smi'):
                self.assertIn('사용자가 저장한 문구', export_text(saved['segments'], fmt).decode('utf-8-sig'))
            again = Store(Path(folder)/'workspace.sqlite3').result('new')
            self.assertEqual(again, saved)
            self.assertEqual(again['recognition_original'], raw)
            self.assertEqual([(s['start'], s['end']) for s in before['segments']],
                             [(s['start'], s['end']) for s in saved['segments']])

    def test_api_new_default_auto_presets_and_legacy_intervals(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(root=Path(folder))
            options = []
            class Model:
                def transcribe(self, path, **kwargs):
                    options.append(kwargs)
                    source = EXAMPLES['no_punctuation'][0]
                    row = SimpleNamespace(start=source['start'], end=source['end'], text=source['text'],
                        words=[SimpleNamespace(**w) for w in source['words']])
                    return iter([row]), SimpleNamespace(duration=8)
            with TestClient(create_app(settings, model_factory=lambda name: Model())) as client:
                headers = {'X-Workspace-Token': client.get('/api/config').json()['token']}
                cases = [({}, 'auto', None), ({'segmentation_mode':'sentence'}, 'sentence', None),
                         ({'segmentation_mode':'adaptive'}, 'adaptive', None), ({'interval_seconds': None}, 'auto', None),
                         ({'segmentation_mode': 'auto'}, 'auto', None)]
                cases += [({'interval_seconds': n}, 'time', n) for n in (3, 5, 7, 10, 2.5)]
                for body, mode, seconds in cases:
                    uploaded = client.post('/api/uploads', headers=headers,
                        files=[('files', ('sample.mp4', video_bytes(8), 'video/mp4'))])
                    self.assertEqual(uploaded.status_code, 200, uploaded.text)
                    batch = uploaded.json()['batch']
                    response = client.post('/api/batches/'+batch['id']+'/start', headers=headers,
                                           json={'model': 'small', **body})
                    self.assertEqual(response.status_code, 200, response.text)
                    client.app.state.worker.queue.join()
                    result = client.get('/api/videos/'+batch['jobs'][0]['id']+'/subtitles').json()
                    self.assertEqual(result['job']['state'], 'completed')
                    self.assertEqual(result['job']['segmentation_mode'], mode)
                    self.assertEqual(result['job']['interval_seconds'], seconds)
                    self.assertEqual(bool(options[-1].get('word_timestamps')), mode != 'auto')
                    self.assertEqual(result['recognition_original'][0]['text'], EXAMPLES['no_punctuation'][0]['text'])

    def test_additive_schema_does_not_resegment_existing_saved_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'legacy.sqlite3'
            store = Store(path)
            bid = store.register([dict(id='old', name='old.mp4', relative_path='old.mp4',
                path=Path(folder)/'old.mp4', digest='old', duration=8)])
            store.start(bid, 'small', 7)
            store.complete('old', EXAMPLES['no_punctuation'])
            before = store.result('old')
            store.save('old', 0, [{'id': before['segments'][0]['id'], 'text':'기존 사용자 수정본'}])
            saved = store.result('old')
            with store.connection() as db:
                for table, columns in [('batches', ['segmentation_mode']),
                                       ('jobs', ['segmentation_mode', 'segmentation_note'])]:
                    for column in columns: db.execute(f'ALTER TABLE {table} DROP COLUMN {column}')
            restored = Store(path).result('old')
            self.assertEqual(restored['segments'], saved['segments'])
            self.assertEqual(restored['recognition_original'], saved['recognition_original'])
            self.assertEqual(restored['job']['revision'], saved['job']['revision'])
            self.assertEqual(restored['job']['interval_seconds'], 7)
            self.assertEqual(restored['job']['segmentation_mode'], 'time')

    def test_sentence_saved_version_real_short_mp4_and_five_zip_formats(self):
        if not Settings().ffmpeg(): self.skipTest('FFmpeg not prepared')
        source = ROOT/'test_runs/four-formats-20261013-142715/test-only.mp4'
        if not source.is_file(): self.skipTest('Existing short fixture not prepared')
        with tempfile.TemporaryDirectory() as folder:
            settings = Settings(root=Path(folder))
            with TestClient(create_app(settings, model_factory=lambda name: None)) as client:
                headers = {'X-Workspace-Token': client.get('/api/config').json()['token']}
                store = client.app.state.store
                bid = store.register([dict(id='render-sentence', name='시험영상.mp4', relative_path='시험영상.mp4',
                    path=source, digest='fixture', duration=2)])
                store.start(bid, 'small', segmentation_mode='sentence')
                # This media fixture is only two seconds long. Keep synthetic
                # ASR timings within it, rather than persisting out-of-bounds cues.
                store.complete('render-sentence', [timed(EXAMPLES['no_punctuation'][0]['text'], step=.2)])
                store.finish_batch(bid)
                initial = store.result('render-sentence')
                store.save('render-sentence', 0, [{'id':initial['segments'][0]['id'], 'text':'문장 분할 후 저장한 자막'}])
                render = client.post('/api/videos/render-sentence/render', headers=headers, json={'revision':1})
                self.assertEqual(render.status_code, 200, render.text)
                rid = render.json()['id']
                client.app.state.worker.queue.join()
                status = client.get('/api/renders/'+rid).json()
                self.assertEqual(status['state'], 'completed', status)
                mp4 = client.get('/api/renders/'+rid+'/download').content
                self.assertGreater(len(mp4), 100)
                srt = (Path(store.render(rid)['path']).parent/'captions.srt').read_bytes()
                self.assertEqual(srt, export_text(store.result('render-sentence')['segments'], 'srt'))
                for fmt in ('txt', 'srt', 'vtt', 'smi', 'mp4'):
                    plan = client.get(f'/api/batches/{bid}/download-plan?format={fmt}').json()
                    task = client.post(f'/api/batches/{bid}/downloads', headers=headers,
                        json={'format':fmt, 'plan_key':plan['plan_key'], 'allow_partial':False})
                    self.assertEqual(task.status_code, 200, task.text)
                    did = task.json()['id']
                    deadline = time.monotonic()+20
                    while time.monotonic()<deadline:
                        state = client.get('/api/batch-downloads/'+did).json()
                        if state['state'] in ('ready', 'failed'): break
                        time.sleep(.02)
                    self.assertEqual(state['state'], 'ready', state)
                    response = client.get('/api/batch-downloads/'+did+'/file')
                    self.assertEqual(response.status_code, 200)
                    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                        self.assertIsNone(archive.testzip())
                        self.assertEqual(len(archive.namelist()), 1)
                        content = archive.read(archive.namelist()[0])
                        self.assertEqual(content, mp4 if fmt=='mp4' else export_text(store.result('render-sentence')['segments'], fmt))


if __name__ == '__main__': unittest.main(verbosity=2)
