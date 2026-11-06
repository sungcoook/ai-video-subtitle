"""읽기 좋은 자막 재배치(readable_regroup)와 그 저장·미리보기·API·체크포인트 계약을 고정한다.

승인된 개선 계획의 조건을 검사한다.
- 글자는 원문 그대로(정확한 텍스트), 시각은 측정된 단어 시각만 쓰고 지어내지 않는다.
- 자막 한 개는 길이·시간 상한(48자·8초) 안에 있고, 병합으로 기존 상한 초과를 더 키우지 않는다.
- 화자 변경·긴 쉼·대화 표시·카운트다운·짧은 응답·보조용언/부정/수식어 경계는 함부로 잇거나 자르지 않는다.
- 분석 실패·감사 기록 실패 시 원본을 그대로 두고 검토 필요로 표시한다.
- 재배치 미리보기는 초안일 뿐 저장하지 않으며, 저장 시 인식 원본·원래 자막을 보존하고 revision 을 올린다.
- 이전 창의 타임스탬프·쉼표 토큰을 프롬프트에서 빼는 정책(text-context-v2)과, 정책이 없는 옛 체크포인트의 명시적 재시작.
가짜 객체: Base 가 faster_whisper.WhisperModel(get_prompt·transcribe)을, Tokenizer 가 timestamp_begin 만 가진
토크나이저를 흉내 낸다. 영상은 디코딩하지 않는 합성 바이트이고 Store 는 실제 SQLite 를 쓴다.
"""
from copy import deepcopy
import json
from pathlib import Path
import re
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

from backend.app.adaptive_segmentation import validate_candidate
from backend.app.checkpoints import Checkpoints
from backend.app.config import Settings
from backend.app.errors import DomainError, JobStopped
from backend.app.file_safety import sha256_file as digest_file
from backend.app.main import create_app
from backend.app.recognition_model import create_whisper_model
from backend.app.store import Store
from backend.app.subtitle_exports import export_text
from backend.app.subtitle_reflow import readable_regroup
from backend.app.subtitle_reflow_preview import preview_reflow
from backend.app.worker import Worker


def fragments():
    """한 문장을 0.65초짜리 낱말 12개로 잘게 쪼갠, 화자 정보 없는 인식 결과."""
    words = ['오늘은', '새로운', '교육의', '기본', '내용과', '필요한', '절차를', '차근차근', '설명하고', '함께',
             '확인해', '보겠습니다']
    return [dict(start=index * .65, end=(index + 1) * .65, text=text) for index, text in enumerate(words)]


def timed(text):
    """text 한 줄에 글자 수에 비례한(최소 0.25초) 단어 시각을 붙인 인식 결과 한 행."""
    words = []
    cursor = 0
    for part in re.findall(r'\s*\S+', text):
        end = cursor + max(.25, len(part) / 7)
        words.append(dict(start=cursor, end=end, word=part))
        cursor = end
    return dict(start=0, end=cursor, text=text, words=words)


def joined_text(rows, key='text'):
    return ''.join(row[key] for row in rows)


class ReflowTests(unittest.TestCase):
    def test_fragmented_speech_without_speaker_ids_is_repaired_in_both_modes(self):
        for mode in ('auto', 'adaptive'):
            source = fragments()
            before = deepcopy(source)
            report = {}
            output, _, _ = readable_regroup(source, 20, report, mode=mode)
            self.assertLess(len(output), len(source))
            self.assertGreater(report['applied'], 0)
            self.assertEqual(source, before)
            self.assertEqual(report['fragmented_output_count'], 0)
            validate_candidate(source, list(range(len(source))), output, 20)
            self.assertNotIn('speaker_id', output[0])

    def test_ordinary_cues_remain_exact_without_analyzer(self):
        source = [dict(start=0, end=4, text='오늘 교육 내용을 함께 확인하겠습니다.'),
                  dict(start=4, end=7, text='실제 사례를 보면서 설명하겠습니다.')]
        with patch('backend.app.subtitle_reflow._language', side_effect=AssertionError('unnecessary analysis')):
            self.assertEqual(readable_regroup(source, 10, mode='auto')[0], source)

    def test_known_speaker_change_is_a_hard_boundary(self):
        source = fragments()
        for index, row in enumerate(source):
            row['speaker_id'] = 'A' if index < 6 else 'B'
        output, _, _ = readable_regroup(source, 20)
        # 화자가 바뀌는 3.9초를 가로지르는 자막이 없어야 한다.
        self.assertTrue(all(not (row['start'] < 3.9 - 1e-6 and row['end'] > 3.9 + 1e-6) for row in output))

    def test_long_pause_does_not_get_bridged(self):
        source = fragments()
        for row in source[6:]:
            row['start'] += 3
            row['end'] += 3
        output, _, _ = readable_regroup(source, 20)
        self.assertTrue(all(not (row['start'] < 3.9 and row['end'] > 6.9) for row in output))

    def test_countdowns_and_short_responses_stay_independent(self):
        for words in (['하나', '둘', '셋 시작!'], ['3', '2', '1'], ['네.', '아니요.', '그렇군요.', '맞아요.']):
            source = [dict(start=index * .5, end=(index + 1) * .5, text=text) for index, text in enumerate(words)]
            self.assertEqual(readable_regroup(source, 10)[0], source)

    def test_isolated_short_cue_joins_a_neighbor_in_both_modes(self):
        """문장 끝을 넘지 않는 쪽으로 붙이고 audit 에 남긴다. 원문 보존은 readable_regroup 안의 전체 검증이 확인한다."""
        cases = ((['오늘 내용을 설명하겠습니다.', '자', '다음 절차를 함께 보겠습니다.'],
                  ['오늘 내용을 설명하겠습니다.', '자 다음 절차를 함께 보겠습니다.']),
                 (['이 부분이 조금', '어렵죠.', '다음 절차를 함께 보겠습니다.'],
                  ['이 부분이 조금 어렵죠.', '다음 절차를 함께 보겠습니다.']),
                 # 붙일 곳이 문장 끝 너머뿐이어도 휴지 없이 이어 말했으면 붙인다.
                 (['오늘 내용을 설명하겠습니다.', '자'], ['오늘 내용을 설명하겠습니다. 자']))
        for mode in ('auto', 'adaptive'):
            for words, expected in cases:
                with self.subTest(mode=mode, words=words):
                    source = [dict(start=index * 3., end=index * 3 + 2.9, text=text) for index, text in enumerate(words)]
                    report = {}
                    output, timing, _ = readable_regroup(source, 20, report, mode=mode)
                    self.assertEqual([row['text'] for row in output], expected)
                    self.assertEqual(timing, f'{mode}-reflow')
                    self.assertEqual(report['decisions'][-1]['reason'], 'isolated_short_cue')

    def test_short_cue_stays_when_joining_would_be_wrong(self):
        """응답·휴지·글자 한도·화자 전환이면 붙이지 않는다."""
        cases = (('단독 응답', ['앞 문장을 설명하고', '네.', '다음 절차를 함께 보겠습니다'], .1, None),
                 ('휴지', ['앞 문장을 설명하고', '자', '다음 절차를 함께 보겠습니다'], .5, None),
                 ('앞뒤로 쉬는 단독 문장', ['오늘 내용을 설명합니다.', '그러니까.', '다음 절차를 보겠습니다.'], .5, None),
                 ('글자 한도', ['가' * 47, '자', '나' * 47], .1, None),
                 ('화자 전환', ['앞 문장을 설명하고', '자', '다음 절차를 함께 보겠습니다'], .1, ['A', 'B', 'C']))
        for name, words, gap, speakers in cases:
            with self.subTest(case=name):
                source = [dict(start=index * 3., end=index * 3 + 3 - gap, text=text) for index, text in enumerate(words)]
                for row, speaker in zip(source, speakers or []):
                    row['speaker_id'] = speaker
                self.assertEqual([row['text'] for row in readable_regroup(source, 20, mode='auto')[0]], words)

    def test_dialogue_marker_is_not_joined_to_neighbors(self):
        source = fragments()
        source[5]['text'] = '- 질문입니다.'
        output, _, _ = readable_regroup(source, 20)
        marked = [row for row in output if '- 질문입니다.' in row['text']]
        self.assertEqual([(row['start'], row['end']) for row in marked], [(source[5]['start'], source[5]['end'])])

    def test_long_timed_speech_splits_preserving_every_character(self):
        source = [timed('지금 설명하는 내용은 매우 중요한 기본 절차입니다. '
                        '다음 단계에서는 실제 사례를 가지고 필요한 확인 사항을 자세하게 설명하겠습니다.')]
        output, _, _ = readable_regroup(source, 30)
        self.assertGreater(len(output), 1)
        validate_candidate(source, [0], output, 30)
        self.assertEqual(joined_text(output), source[0]['text'])
        self.assertTrue(all(row['end'] - row['start'] <= 8.001 and len(row['text']) <= 48 for row in output))

    def test_point_aligned_word_is_attached_without_losing_text(self):
        source = [timed('앞서 말한 내용을 자세히 살펴보고 실제 사례에 어떻게 적용할지 함께 생각해 보겠습니다. '
                        '다음 단계도 설명하겠습니다.')]
        # 길이 0인 단어(시작=끝)를 하나 만든다.
        source[0]['words'][5]['end'] = source[0]['words'][5]['start']
        output, _, _ = readable_regroup(source, 30)
        self.assertGreater(len(output), 1)
        validate_candidate(source, [0], output, 30)
        self.assertEqual(joined_text(output), source[0]['text'])

    def test_mismatched_word_alignment_is_not_used(self):
        source = [dict(start=0, end=20, text='원문을 보존해야 합니다.', words=[dict(start=1, end=2, word='다른 문구')])]
        self.assertEqual(readable_regroup(source, 25)[0], source)

    def test_auxiliary_negation_and_modifiers_are_not_cut(self):
        source = [timed('바로 이러한 이야기에도 로고스 이성을 중시하지 않은 동양의 전통을 확인할 수 있습니다. '
                        '다음 내용도 아주 중요한 설명입니다.')]
        output, _, _ = readable_regroup(source, 30)
        self.assertFalse(any(row['text'].strip().endswith(('중시하지', '바로', '아주')) for row in output[:-1]))
        validate_candidate(source, [0], output, 30)

    def test_long_limits_cannot_be_worsened_by_merge(self):
        source = [dict(start=0, end=2, text='관형어가 붙은'),
                  dict(start=2, end=9, text='긴 원본 문구를 안전하게 보존하기 위해 원래의 긴 구간을 더 늘리지 않습니다. '
                                            '다음 문구도 함께 확인합니다.')]
        report = {}
        output, _, _ = readable_regroup(source, 12, report)
        self.assertLessEqual(max(len(row['text']) for row in output),
                             max(48, max(len(row['text']) for row in source)))
        self.assertLessEqual(max(row['end'] - row['start'] for row in output), 8.001)

    def test_analysis_failure_keeps_original_with_error_location(self):
        source = fragments()
        report = {}
        with patch('backend.app.subtitle_reflow._language', side_effect=RuntimeError('synthetic')):
            output, _, _ = readable_regroup(source, 20, report)
        self.assertEqual(output, source)
        self.assertTrue(report['needs_review'])
        self.assertEqual(report['decisions'][0]['error']['type'], 'RuntimeError')
        self.assertTrue(report['decisions'][0]['error']['frames'])

    def test_empty_and_invalid_originals(self):
        self.assertEqual(readable_regroup([], 20)[0], [])
        # 시각 역전, 영상 길이(20초) 초과, 서로 겹침
        for source in ([dict(start=1, end=0, text='역전')], [dict(start=0, end=30, text='범위')],
                       [dict(start=0, end=3, text='앞'), dict(start=2, end=4, text='겹침')]):
            with self.assertRaises(ValueError):
                readable_regroup(source, 20)


class ReflowFixture(unittest.TestCase):
    """auto 재배치 모드로 시작해 처리 중인 작업 하나를 가진 실제 Store."""
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        self.store = Store(root / 'data/workspace.sqlite3')
        source = root / 'source.mp4'
        source.write_bytes(b'synthetic input, not decoded')
        batch = self.store.register([dict(id='job', name='source.mp4', relative_path='source.mp4', path=source,
                                          digest='f' * 64, duration=20)])
        self.store.start(batch, 'turbo', segmentation_mode='auto')
        self.store.claim_job('job')
        self.raw = fragments()

    def finish_legacy(self):
        """재배치 없이 원본 조각 그대로 저장된 예전 결과를 만든다."""
        with patch('backend.app.store.segment_subtitles', return_value=(deepcopy(self.raw), 'original', None)):
            self.store.complete('job', self.raw)
        return self.store.result('job')

    @staticmethod
    def items(result):
        return [dict(id=row['id'], start=row['start'], end=row['end'], text=row['saved_text'],
                     source_ids=row.get('source_ids', [row['id']])) for row in result['segments']]


class ReflowStorageTests(ReflowFixture):
    def test_completion_saves_v2_audit_and_original(self):
        self.store.complete('job', self.raw)
        result = self.store.result('job')
        self.assertEqual(result['recognition_original'], self.raw)
        self.assertLess(len(result['segments']), len(self.raw))
        self.assertEqual(result['segmentation_report']['version'], 2)
        self.assertEqual(result['segmentation_report']['scope'], 'initial_generation')

    def test_numpy_restored_times_have_serializable_audit(self):
        raw = [{**row, 'start': np.float64(row['start']), 'end': np.float64(row['end'])} for row in self.raw]
        self.store.complete('job', raw)
        result = self.store.result('job')
        self.assertEqual(result['segmentation_report']['version'], 2)
        json.dumps(result['segmentation_report'], allow_nan=False)

    def test_audit_failure_does_not_accept_untraceable_changes(self):
        with patch.object(Path, 'write_text', side_effect=OSError('synthetic full disk')):
            self.store.complete('job', self.raw)
        result = self.store.result('job')
        self.assertEqual(len(result['segments']), len(self.raw))
        self.assertEqual(result['job']['segmentation_timing'], 'auto-original')
        self.assertTrue(result['segmentation_quality']['needs_review'])

    def test_preview_is_draft_only_and_save_preserves_originals(self):
        before = self.finish_legacy()
        preview = preview_reflow(self.store, 'job', 0, self.items(before))
        self.assertEqual(self.store.result('job'), before)
        self.assertLess(len(preview['segments']), len(before['segments']))
        items = [dict(id=row['id'], start=row['start'], end=row['end'], text=row['saved_text'],
                      source_ids=row['source_ids']) for row in preview['segments']]
        saved = self.store.save('job', 0, [], segments=items)
        self.assertEqual(saved['job']['revision'], 1)
        self.assertEqual(saved['recognition_original'], self.raw)
        self.assertEqual(saved['original_segments'], before['original_segments'])
        for subtitle_format in ('txt', 'srt', 'vtt', 'smi'):
            self.assertTrue(export_text(saved['segments'], subtitle_format))
        # 이미 revision 이 1 로 올라갔으므로 revision 0 미리보기는 거부된다.
        with self.assertRaises(DomainError):
            preview_reflow(self.store, 'job', 0, items)

    def test_current_edits_survive_reconstruction(self):
        before = self.finish_legacy()
        items = self.items(before)
        items[0]['text'] = '사용자가 수정한 원문'
        preview = preview_reflow(self.store, 'job', 0, items)
        joined = ''.join(''.join(row['saved_text'].split()) for row in preview['segments'])
        self.assertEqual(joined, ''.join(''.join(item['text'].split()) for item in items))
        self.assertIn('사용자가수정한원문', joined)
        self.assertEqual(self.store.result('job'), before)


class PromptPolicyTests(unittest.TestCase):

    def test_adapter_preserves_current_timestamps_prefix_and_hotwords(self):
        class Base:
            hf_tokenizer = SimpleNamespace(get_vocab=lambda: {',': 4, 'Ġ,': 5})

            def __init__(self, path, **kwargs):
                pass

            def get_prompt(self, tokenizer, previous_tokens, **kwargs):
                return previous_tokens, kwargs

        class Tokenizer:
            timestamp_begin = 1000

        with patch('faster_whisper.WhisperModel', Base):
            model = create_whisper_model('local-only', device='cpu')
        tokens, options = model.get_prompt(Tokenizer(), [1000, 2, 4, 3, 5, 1040], prefix='지금', hotwords='고유명사')
        self.assertEqual(tokens, [2, 3])   # 이전 창의 timestamp(1000 이상)와 쉼표(4·5)만 빠진다
        self.assertFalse(options['without_timestamps'])
        self.assertEqual(options['prefix'], '지금')
        self.assertEqual(options['hotwords'], '고유명사')


class ReflowRouteTests(ReflowFixture):
    def test_route_auth_revision_and_draft_no_write(self):
        before = self.finish_legacy()
        with TestClient(create_app(Settings(root=Path(self.temp.name)), model_factory=lambda _: None)) as client:
            config = client.get('/api/config').json()
            self.assertEqual(config['capabilities']['subtitle_reflow'], 1)
            headers = {'X-Workspace-Token': config['token']}
            body = dict(revision=0, segments=self.items(before), mode='adaptive')
            url = '/api/videos/job/reflow'
            self.assertEqual(client.post(url, json=body).status_code, 403)
            other_origin = {**headers, 'Origin': 'https://invalid.example'}
            self.assertEqual(client.post(url, json=body, headers=other_origin).status_code, 403)
            response = client.post(url, json=body, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertGreater(response.json()['report']['applied'], 0)
            self.assertEqual(self.store.result('job'), before)
            self.assertEqual(client.post(url, json={**body, 'revision': 99}, headers=headers).status_code, 409)
            self.assertEqual(client.post(url, json={**body, 'mode': 'invented'}, headers=headers).status_code, 422)
            self.assertEqual(client.post('/api/videos/missing/reflow', json=body, headers=headers).status_code, 404)


class PromptCheckpointTests(ReflowFixture):
    def test_policy_identity_requires_explicit_restart_for_legacy_checkpoint(self):
        manager = Checkpoints(self.store, Settings(root=Path(self.temp.name)))
        job = self.store.job('job')
        options = Worker.inference_options(job)
        self.assertTrue(options['word_timestamps'])
        payload = manager.open(job, options, create=True)
        self.assertEqual(payload['identity']['prompt_policy'], 'text-context-v2')
        self.assertEqual(payload, manager.open(job, options))
        # 정책 표시가 없는 옛 체크포인트로 바꾼다.
        del payload['identity']['prompt_policy']
        manager.write('job', payload)
        with self.assertRaises(DomainError) as caught:
            manager.open(job, options)
        self.assertEqual(caught.exception.status, 409)
        self.assertIn('명시적으로', str(caught.exception))

    def test_resume_reuses_confirmed_window_and_adapter_filters_restored_prompt(self):
        manager = Checkpoints(self.store, Settings(root=Path(self.temp.name)))
        with self.store.connection() as db:
            db.execute('UPDATE jobs SET duration=60 WHERE id="job"')
        job = self.store.job('job')
        options = Worker.inference_options(job)
        payload = manager.open(job, options, create=True)
        folder = manager.root / 'job'
        folder.mkdir(parents=True)
        audio = folder / 'audio.npy'
        # 16kHz 60초 무음
        np.save(audio, np.zeros(960000, dtype=np.float32), allow_pickle=False)
        payload.update(status='prepared', samples=960000, chunks=[], audio_sha256=digest_file(audio))
        manager.write('job', payload)
        calls = []

        class Base:
            max_length = 448
            feature_extractor = SimpleNamespace(time_per_frame=.01)
            hf_tokenizer = SimpleNamespace(token_to_id=lambda _: 999, get_vocab=lambda: {',': 7, 'a': 12})   # 999 = <|notimestamps|>, 시각 토큰은 1000부터

            def __init__(self, *args, **kwargs):
                pass

            def get_prompt(self, tokenizer, previous_tokens, **kwargs):
                return previous_tokens

            def transcribe(self, audio, **kwargs):
                previous = kwargs.get('initial_prompt', [])
                calls.append((len(audio), self.get_prompt(SimpleNamespace(timestamp_begin=1000), previous)))
                # 처음에는 창 두 개(0초·30초), 재개 때는 남은 창 하나를 낸다.
                if not previous:
                    windows = [(0, .12, 9.34, '첫 창'), (3000, 30.12, 39.34, '다음 창')]
                else:
                    windows = [(0, .12, 9.34, '다음 창')]

                def generate():
                    for seek, start, end, label in windows:
                        yield SimpleNamespace(seek=seek, start=start, end=end, text=label, words=None,
                                              tokens=[1000, 12, 7, 1040], temperature=0)   # 7 = 쉼표
                return generate(), None

        with patch('faster_whisper.WhisperModel', Base):
            model = create_whisper_model('synthetic')
        count = [0]

        def stop():
            count[0] += 1
            if count[0] == 3:
                raise JobStopped()

        with self.assertRaises(JobStopped):
            manager.transcribe(model, job, options, stop, lambda *args, **kwargs: None)
        confirmed = manager.read('job')
        self.assertEqual(confirmed['cursor'], 480000)
        self.assertEqual(len(confirmed['raw']), 1)
        self.assertEqual(confirmed['prompt'], [12])
        raw = manager.transcribe(model, job, options, lambda: None, lambda *args, **kwargs: None)
        self.assertEqual([(row['start'], row['end']) for row in raw], [(.12, 9.34), (30.12, 39.34)])
        self.assertEqual(calls, [(960000, []), (480000, [12])])
        self.assertEqual(manager.read('job')['status'], 'eof')


if __name__ == '__main__':
    unittest.main()
