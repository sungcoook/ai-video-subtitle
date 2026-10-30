"""
test_analysis_topics.py - Harrier 경계 + Qwen 제목 파이프라인(analysis_topics.analyze)의 회귀 계약.

무엇을 고정하나:
  1. 목차 경계는 임베딩(Harrier) 점수와 DP 최적화만으로 정해지고, 제목 모델(Qwen)은 경계를 바꿀 수 없다.
  2. 제목 응답은 chapter_id 로만 짝지어진다(순서가 뒤집혀도, 모르는·중복·누락 id 가 와도 분할은 그대로).
  3. 체크포인트로 이어 할 때 소유 구간을 다시 검증하고, 임베딩·제목 호출을 건너뛴다.
  4. 숫자·단위·한자 검증(analysis_validation): 원문에 없는 한자를 섞은 문장은 거부한다.
  5. 결과에는 요약 필드가 없다(목차 전용, analysis_kind='chapters_only').

가짜 객체:
  Embedding - Harrier 임베딩 모델을 흉내 낸다. 주어진 벡터(없으면 모두 같은 벡터)를 돌려주고
              호출 횟수(calls)와 처리한 문장 수(metrics['texts'])를 센다.
  Model     - 목차 파이프라인의 텍스트 모델(Qwen)을 흉내 낸다. 프롬프트의 '자료:' JSON 을 읽어
              제목 응답(titles)이나 근거 문장 응답(claims)을 결정적으로 만든다.

다른 테스트가 import 하는 이름이라 바꾸면 안 된다:
  source, Embedding, Model (test_analysis, test_analysis_chapters_only, test_analysis_projection,
  test_analysis_refinement, test_analysis_requests, test_summary, run_summary_cpu, run_summary_quality,
  run_whitebox_chapters_browser)
"""
from copy import deepcopy
from dataclasses import replace
import json
import unittest
from types import SimpleNamespace

from backend.app.analysis_model_spec import DEFAULT_SPEC
from backend.app.analysis_schema import validate_source
from backend.app.analysis_topics import analyze, fingerprint
from backend.app.analysis_boundaries import BoundarySettings, detect_boundaries
from backend.app.analysis_validation import numbers, check_evidence
from backend.app.errors import DomainError


# ---------------------------------------------------------------------------
# 공용 도우미 (다른 테스트 파일도 쓴다)
# ---------------------------------------------------------------------------

def source(texts):
    """문장 목록을 10초 간격 자막(각 9초 길이)의 검증된 목차 입력으로 만든다.

    빈 문장은 segments 에는 남기고 recognition_original 에서는 뺀다(실제 STT 원본처럼).
    """
    non_blank = [(index, text) for index, text in enumerate(texts) if text.strip()]
    return validate_source(dict(
        media=dict(job_id='test', filename='합성.mp4', sha256='0' * 64, duration_ms=len(texts) * 10000),
        source_revision=0,
        source_kind='stt_initial',
        correction_state='not_saved',
        segments=[
            dict(id=f's{index}', start_ms=index * 10000, end_ms=index * 10000 + 9000, text=text)
            for index, text in enumerate(texts)
        ],
        recognition_original=[
            dict(sequence=sequence + 1, start_ms=index * 10000, end_ms=index * 10000 + 9000, text=text)
            for sequence, (index, text) in enumerate(non_blank)
        ],
    ))


class Embedding:
    """Harrier 임베딩 모델 대역. vectors 가 없으면 모든 문장에 같은 벡터를 준다(주제 변화 없음)."""

    fingerprint = 'synthetic-vectors'

    def __init__(self, vectors=None):
        self.vectors = vectors
        self.calls = 0
        self.metrics = {}
        self.closed = False

    def encode(self, texts, check):
        self.calls += 1
        check()
        self.metrics['texts'] = self.metrics.get('texts', 0) + len(texts)
        if self.vectors is not None:
            return self.vectors
        return [[1., 0.] for _ in texts]

    def close(self):
        self.closed = True


class Model:
    """목차 텍스트 모델(Qwen) 대역.

    split=True 면 두 문장을 서로 다른 벡터로 주어 목차가 둘로 나뉜다.
    invalid 가 참이면 제목 응답의 chapter_id 를 지어낸 값으로 바꾼다.
    merge·compact 는 예전 호출자와의 호환을 위해 받기만 한다.
    """

    spec = DEFAULT_SPEC

    def __init__(self, budget=2800, split=False, merge=True, compact=False):
        self.spec = replace(DEFAULT_SPEC, source_token_budget=budget)
        self.fingerprint = self.spec.fingerprint(2)
        self.calls = []
        self.invalid = 0
        self.embedding = Embedding([[1., 0.], [0., 1.]] if split else None)
        self.boundary_settings = BoundarySettings(
            unit_chars=1, unit_max_chars=420,
            min_chapter_ms=0, min_chapter_chars=1, context_windows=(1,), depth_radius=1,
        )

    def start(self, check):
        check()

    def close(self):
        pass

    def token_count(self, text):
        return max(1, len(text) // 2)

    def generate(self, prompt, schema, check):
        check()
        self.calls.append(prompt)
        # 일본어 '資料:' 표지가 있으면 그것을, 아니면 한국어 '자료:' 표지 뒤의 JSON 을 읽는다.
        if '資料:\n' in prompt:
            payload = prompt.split('資料:\n')[-1]
        else:
            payload = prompt.split('자료:\n')[1]
        data = json.JSONDecoder().raw_decode(payload)[0]
        if 'titles' in schema['properties']:
            return dict(titles=[
                dict(chapter_id=('invented' if self.invalid else item['chapter_id']), title='안전 점검')
                for item in data
            ])
        text = ' '.join(item['text'].split('.')[0] + '.' for item in data)
        if len(text) > 1000:
            text = data[0]['text'].split('.')[0] + '.'
        return dict(claims=[dict(text=text, evidence_ids=[item['id'] for item in data])])


def boundary_settings(**overrides):
    """경계 검출 테스트용 최소 설정(모든 길이 제한을 끄고 창 하나만 쓴다)."""
    values = dict(unit_chars=1, context_units=1, context_windows=(1,), depth_radius=1,
                  min_chapter_ms=0, min_chapter_chars=1)
    values.update(overrides)
    return BoundarySettings(**values)


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------

class TopicTests(unittest.TestCase):
    def test_numbers_keep_units(self):
        """숫자 검증은 단위까지 묶어 비교한다('312초'와 '312'는 다르다)."""
        self.assertEqual(numbers('312초 12개'), {'312초', '12개'})

    def test_unseen_han_characters_are_rejected_without_removing_original_han(self):
        """원문에 없는 한자를 섞은 문장은 거부하고, 원문에 있던 한자는 허용한다."""
        row = SimpleNamespace(text='손을 넣으면 안 된다.')
        with self.assertRaises(DomainError) as error:
            check_evidence('손放入 금지', ['s1'], {'s1': row})
        self.assertEqual(error.exception.code, 'UNSUPPORTED_SCRIPT')
        check_evidence('放入 금지', ['s1'], {'s1': SimpleNamespace(text='放入 금지라고 한다.')})

    def test_qwen_cannot_set_boundaries_and_reversed_titles_map_by_id(self):
        """제목 순서가 뒤집혀 와도 chapter_id 로 짝지으며, 경계는 임베딩이 정한 그대로다."""
        sample = source(['작업 전 점검한다.', '작업 후 정리한다.'])
        model = Model(split=True)
        generate = model.generate

        def reverse(prompt, schema, check):
            value = generate(prompt, schema, check)
            if 'titles' in value:
                value['titles'].reverse()
            return value

        model.generate = reverse
        result = analyze(sample, model, lambda: None)
        self.assertEqual([chapter['owned_segment_ids'] for chapter in result['chapters']], [['s0'], ['s1']])
        self.assertEqual([chapter['start_ms'] for chapter in result['chapters']], [0, 10000])
        self.assertTrue(all('summary' not in chapter and 'key_facts' not in chapter
                            for chapter in result['chapters']))
        self.assertTrue(all('end_segment_id' not in prompt for prompt in model.calls))
        self.assertNotIn('summary', result)
        self.assertEqual(len(model.calls), 1)
        self.assertTrue(model.embedding.closed)

    def test_single_topic_no_punctuation_short_and_blank_ownership(self):
        """주제가 하나뿐이거나 문장부호·내용이 없는 자막도 목차 하나가 비지 않은 자막 전부를 소유한다."""
        cases = (
            ['짧은 안내'],
            ['점검을 합니다', '전원을 끕니다', '도구를 정리합니다'],
            ['점검한다.', ' ', '정리한다.'],
        )
        for texts in cases:
            with self.subTest(texts=texts):
                sample = source(texts)
                result = analyze(sample, Model(), lambda: None)
                self.assertEqual(len(result['chapters']), 1)
                self.assertEqual(result['chapters'][0]['owned_segment_ids'],
                                 [row.id for row in sample.segments if row.text.strip()])

    def test_local_depth_detects_changes_and_merges_short_spans(self):
        """벡터가 바뀌는 지점에서 나누고, 최소 길이보다 짧은 목차는 합친다."""
        sample = source(['주제 설명입니다.'] * 9)
        settings = boundary_settings()
        vectors = [[1., 0., 0.]] * 3 + [[0., 1., 0.]] * 3 + [[0., 0., 1.]] * 3
        chapters, diagnostics = detect_boundaries(sample, Embedding(vectors), lambda: None, settings)
        self.assertEqual(diagnostics['selected_unit_offsets'], [3, 6])
        self.assertEqual([len(chapter['owned_segment_ids']) for chapter in chapters], [3, 3, 3])
        merged, _ = detect_boundaries(sample, Embedding(vectors), lambda: None,
                                      replace(settings, min_chapter_ms=40000))
        self.assertEqual(len(merged), 1)

    def test_global_optimizer_keeps_non_peak_boundaries_as_candidates(self):
        """DP 최적화는 극대점이 아닌 경계도 후보로 남긴다."""
        sample = source(['설명합니다.'] * 4)
        vectors = [[1., 0.], [1., 0.], [0., 1.], [0., 1.]]
        _, diagnostics = detect_boundaries(sample, Embedding(vectors), lambda: None, boundary_settings())
        self.assertEqual(diagnostics['eligible_unit_offsets'], [1, 2, 3])

    def test_similar_subtopics_do_not_force_a_chapter_count(self):
        """주제가 같으면 목차 개수를 억지로 늘리지 않는다."""
        sample = source(['장비 점검 설명입니다.'] * 6)
        settings = BoundarySettings(unit_chars=1, min_chapter_ms=0, min_chapter_chars=1, context_windows=(1,))
        result, _ = detect_boundaries(sample, Embedding([[1., 0.]] * 6), lambda: None, settings)
        self.assertEqual(len(result), 1)

    def test_checkpoint_revalidates_ownership_and_skips_embedding_and_titles(self):
        """체크포인트로 이어 하면 임베딩·제목 호출이 없고, 위조된 소유 구간·다른 모델 지문은 거부한다."""
        sample = source(['작업 점검한다.'])
        states = []
        model = Model()
        first = analyze(sample, model, lambda: None,
                        save=lambda value, progress: states.append(deepcopy(value)))
        resumed = Model()
        second = analyze(sample, resumed, lambda: None, checkpoint=states[-1])
        self.assertEqual(resumed.embedding.calls, 0)
        self.assertEqual(len(resumed.calls), 0)
        self.assertEqual(first['chapters'], second['chapters'])

        state = deepcopy(states[-1])
        state['chapters'][0]['owned_segment_ids'] = ['invented']
        with self.assertRaises(DomainError):
            analyze(sample, Model(), lambda: None, checkpoint=state)

        other = Model()
        other.fingerprint = 'changed'
        with self.assertRaises(DomainError):
            analyze(sample, other, lambda: None, checkpoint=states[-1])

    def test_unknown_duplicate_missing_title_ids_never_change_partition(self):
        """제목 응답의 id 가 모르는 값·누락·경계 지정이면 실패하고, 중복은 단건 재시도로 복구한다."""
        sample = source(['점검한다.', '정리한다.'])
        for kind in ('unknown', 'duplicate', 'missing', 'boundary'):
            model = Model(split=True)
            original = model.generate

            def broken(prompt, schema, check):
                value = original(prompt, schema, check)
                if 'titles' not in value:
                    return value
                titles = value['titles']
                if kind == 'unknown':
                    titles[0]['chapter_id'] = 'invented'
                if kind == 'duplicate' and len(titles) > 1:
                    titles[1]['chapter_id'] = titles[0]['chapter_id']
                if kind == 'missing':
                    value['titles'] = []
                if kind == 'boundary':
                    titles[0]['end_segment_id'] = 's1'
                return value

            model.generate = broken
            if kind == 'duplicate':
                result = analyze(sample, model, lambda: None)
                self.assertEqual(len(result['chapters']), 2)  # 안전한 단건 제목 재시도로 복구된다.
            else:
                with self.subTest(kind=kind), self.assertRaises(DomainError):
                    analyze(sample, model, lambda: None)

    def test_embedding_failure_and_cancellation_do_not_start_qwen(self):
        """임베딩 단계에서 취소되거나 NaN 벡터가 나오면 제목 모델을 부르지 않는다."""
        sample = source(['점검한다.', '정리한다.'])
        model = Model()

        def cancel():
            raise InterruptedError()

        with self.assertRaises(InterruptedError):
            analyze(sample, model, cancel)
        self.assertEqual(model.calls, [])

        model.embedding = Embedding([[float('nan'), 0.], [0., 1.]])
        with self.assertRaises(DomainError):
            analyze(sample, model, lambda: None)
        self.assertEqual(model.calls, [])

    def test_config_fingerprint_changes_with_thresholds(self):
        """경계 임계값이 바뀌면 설정 지문이 달라지고, 진단의 임베딩 수치는 실행마다 따로 센다."""
        first_model = Model()
        second_model = Model()
        second_model.boundary_settings = replace(second_model.boundary_settings, min_depth=.2)
        self.assertNotEqual(fingerprint(first_model), fingerprint(second_model))

        sample = source(['장비를 점검한다.', '도구를 정리한다.'])
        first = analyze(sample, first_model, lambda: None)
        second = analyze(sample, first_model, lambda: None)
        self.assertEqual(first['diagnostics'][0]['embedding_metrics']['texts'], 2)
        self.assertEqual(second['diagnostics'][0]['embedding_metrics']['texts'], 2)
        self.assertEqual(first_model.embedding.metrics['texts'], 4)

    def test_very_long_cue_has_only_title_and_original_times(self):
        """토큰 예산을 넘는 긴 자막 한 줄도 원래 시간 그대로 목차 하나가 되고 요약 근거는 없다."""
        sample = source(['장비 점검한다. ' * 500])
        result = analyze(sample, Model(budget=400), lambda: None)
        chapter = result['chapters'][0]
        self.assertEqual(chapter['owned_segment_ids'], ['s0'])
        self.assertEqual((chapter['start_ms'], chapter['end_ms']), (0, 9000))
        self.assertEqual(result['analysis_kind'], 'chapters_only')
        self.assertEqual(len(result['chapters']), 1)
        self.assertNotIn('summary_evidence', result)


if __name__ == '__main__':
    unittest.main()
