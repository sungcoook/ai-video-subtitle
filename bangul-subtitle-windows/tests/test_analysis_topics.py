"""
test_analysis_topics.py - Harrier 창 신호 + Qwen anchor 목차 파이프라인(analysis_topics.analyze, analysis_anchor)의 회귀 계약.

무엇을 고정하나:
  1. 경계는 모델이 인용한 anchor 문장을 단어 시각에서 찾아 정하고, 항상 자막 시작으로 옮겨져 소유권이 완전하다.
  2. 구간마다 제목·소제목·구간 요약이 붙는다. 검사에 걸리는 제목(원문에 없는 한자 등)은 실패 대신 원문 첫 문장으로 대체된다.
  3. 체크포인트로 이어 할 때 소유 구간을 다시 검증하고, 임베딩·모델 호출을 건너뛴다.
  4. 숫자·단위·한자 검증(analysis_validation)과 anchor 퍼지 매칭·균등 분할 대체·설정 지문.
  5. 결과에는 전체 요약·키워드가 없다(analysis_kind='anchor_chapters'), 그것은 summary 의 몫이다.

가짜 객체:
  Embedding - Harrier 임베딩 모델을 흉내 낸다. 주어진 벡터(없으면 모두 같은 벡터)를 돌려주고
              호출 횟수(calls)와 처리한 문장 수(metrics['texts'])를 센다.
  Model     - 텍스트 모델(Qwen)을 흉내 낸다. PLAN 요청이면 압축 텍스트 줄에서 anchor 를 인용하고
              (split=True 면 줄마다, 아니면 첫 줄만), LABEL 요청이면 결정적 제목·소제목·요약을 돌려준다.
              invalid 가 참이면 제목에 원문에 없는 한자를 섞는다(검사 실패 → 대체 제목).

다른 테스트가 import 하는 이름이라 바꾸면 안 된다:
  source, Embedding, Model (test_analysis, test_analysis_chapters_only, test_analysis_model, test_analysis_projection,
  test_analysis_requests, test_questions, test_summary, test_whitebox_core_analysis·analysis2·summary,
  run_analysis_browser, run_summary_cpu, run_summary_quality, run_whitebox_chapters_browser)
왜: 목차 경계·소유권·제목 대체 규칙이 바뀌면 사용자가 받는 목차가 조용히 달라지므로, 실제 모델 없이 결정적으로 고정한다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_analysis_topics.py"   또는 전체 검사 scripts/test.ps1
"""
# 표준 라이브러리: deepcopy - 체크포인트 상태 복사, replace - frozen dataclass(AnchorSettings·모델 사양) 값 바꾸기,
# re - 압축 텍스트 줄 파싱, SimpleNamespace - 자막 행 대역, patch - 모델 시작 금지 검사
from copy import deepcopy
from dataclasses import replace
import re
import unittest
from types import SimpleNamespace
from unittest.mock import patch

# 검사 대상: reference 방식 목차 계획(anchor 찾기·적용, 스키마, 자막 snap, 단어 시각)
from backend.app.analysis_anchor import (ANCHOR_CHARS, REFINE_SCHEMA, AnchorSettings, Word, apply_anchors, find_anchor,
                                         plan_schema, snap_to_cues, words_from_cues)
from backend.app.analysis_model_spec import DEFAULT_SPEC   # Qwen 실행 사양 기본값(가짜 모델 지문의 재료)
from backend.app.analysis_schema import validate_source   # 목차 입력(자막·STT 원본) 검증
from backend.app.analysis_topics import ANALYSIS_KIND, analyze, fingerprint   # 검사 대상: 목차 파이프라인과 설정 지문
from backend.app.analysis_validation import numbers, check_evidence   # 검사 대상: 숫자·한자 근거 검증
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

    def encode(self, texts, check):
        # analysis_anchor.window_signal 이 창 문장 목록으로 부른다. 벡터 목록을 돌려준다.
        self.calls += 1
        check()
        self.metrics['texts'] = self.metrics.get('texts', 0) + len(texts)
        if self.vectors is not None:
            return [self.vectors[index % len(self.vectors)] for index in range(len(texts))]
        return [[1., 0.] for _ in texts]

    def close(self):
        pass


# 합성 자막은 몇 십 초뿐이라 reference 의 분 단위 간격·길이 제한을 끈다.
TEST_SETTINGS = AnchorSettings(min_boundary_gap_sec=1, min_chunk_gap_sec=1, rebalance_min_ratio=0,
                               rebalance_max_ratio=1e9, rebalance_min_abs_sec=1e9)
LINE = re.compile(r'^\[\d\d:\d\d:\d\d\] (.+)$', re.M)   # 압축 텍스트 한 줄 '[HH:MM:SS] 텍스트' 의 텍스트 부분
LINE_WORDS = re.compile(r'\S+')   # 공백으로 나눈 단어
LABEL_MARK = '[구간 텍스트]\n'   # LABEL 프롬프트에서 구간 원문이 시작하는 표지
LABEL_TEMPLATE = LABEL_MARK + '{text}'   # _Caller 직접 검사용 최소 프롬프트


class Model:
    """목차 텍스트 모델(Qwen) 대역.

    split=True 면 압축 텍스트 줄마다 anchor 를 인용해 자막마다 목차가 생긴다. 아니면 첫 줄만(목차 하나).
    invalid 가 참이면 제목에 원문에 없는 한자를 섞는다.
    """

    spec = DEFAULT_SPEC

    def __init__(self, budget=2800, split=False):
        # budget: source_token_budget(기본값 2800 과 같다. 지금은 지문에만 남는 값). 지문은 스레드 2개 기준으로 계산한다.
        self.spec = replace(DEFAULT_SPEC, source_token_budget=budget)
        self.fingerprint = self.spec.fingerprint(2)
        self.calls = []
        self.invalid = 0
        self.split = split
        # split 이면 창마다 번갈아 직교 벡터를 줘 주제 변화 신호를 만든다.
        self.embedding = Embedding([[1., 0.], [0., 1.]] if split else None)
        self.anchor_settings = TEST_SETTINGS

    def start(self, check):
        # 실제 모델은 llama-server 를 띄운다. 가짜는 취소 확인만 한다.
        check()

    def close(self):
        pass

    def token_count(self, text):
        # 문맥 길이 판단용 토큰 수 추정. 한국어 대략 2자당 1토큰으로 센다.
        return max(1, len(text) // 2)

    def generate(self, prompt, schema, check):
        """스키마의 속성 이름으로 요청 종류를 가려 응답한다: segments=PLAN, title=LABEL, merge=REFINE."""
        check()
        self.calls.append(prompt)
        properties = schema['properties']
        if 'segments' in properties:
            lines = LINE.findall(prompt.split('[전사 텍스트]\n', 1)[1])
            picks = lines if self.split else lines[:1]
            return dict(segments=[dict(anchor_text=' '.join(line.split()[:8])) for line in picks])
        if 'title' in properties:
            text = prompt.split('[구간 텍스트]\n', 1)[1]
            return dict(title='安全 점검' if self.invalid else '안전 점검', subtitle=['점검 절차', '정리 절차'],
                        summary=text[:60])
        if 'merge' in properties:
            return dict(merge=False, new_anchor_text='')
        raise AssertionError('Unexpected schema for the chapter model double')


# ---------------------------------------------------------------------------
# 테스트
# ---------------------------------------------------------------------------

class TopicTests(unittest.TestCase):
    """analyze() 전체 흐름(PLAN → LABEL → snap)과 근거 검증·체크포인트·설정 지문을 본다."""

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

    def test_anchors_split_chapters_at_cue_starts_with_labels(self):
        """anchor 가 자막마다 하나씩이면 자막마다 목차가 되고, 경계·소유·제목·소제목·요약이 모두 채워진다."""
        sample = source(['작업 전 점검한다.', '작업 후 정리한다.'])
        model = Model(split=True)
        result = analyze(sample, model, lambda: None)
        self.assertEqual(result['analysis_kind'], ANALYSIS_KIND)
        self.assertEqual([chapter['owned_segment_ids'] for chapter in result['chapters']], [['s0'], ['s1']])
        self.assertEqual([chapter['start_ms'] for chapter in result['chapters']], [0, 10000])
        self.assertEqual([chapter['end_ms'] for chapter in result['chapters']], [9000, 19000])
        self.assertEqual([chapter['title'] for chapter in result['chapters']], ['안전 점검', '안전 점검'])
        self.assertEqual(result['chapters'][0]['subtitle'], ['점검 절차', '정리 절차'])
        self.assertIn('점검', result['chapters'][0]['summary'])
        self.assertIn('정리', result['chapters'][1]['summary'])
        self.assertTrue({'summary', 'tags', 'keywords'}.isdisjoint(result))
        self.assertEqual(len(model.calls), 3)   # PLAN 1 + LABEL 2
        self.assertIn('[임베딩 경계 후보', model.calls[0])

    def test_chapter_summary_is_restyled_to_plain_form_without_lead_in(self):
        """구간 요약의 '~합니다'는 '~한다'로, '본 구간은' 시작은 떼어 저장한다(2026-11-13 사용자 지시). 모델을 다시 부르지 않는다."""
        model = Model()
        result = analyze(source(['본 구간은 작업 전 장비를 점검합니다.']), model, lambda: None)
        self.assertEqual(result['chapters'][0]['summary'], '작업 전 장비를 점검한다.')
        self.assertEqual(len(model.calls), 2)   # PLAN 1 + LABEL 1

    def test_single_anchor_keeps_one_chapter_and_blank_cues_are_not_owned(self):
        """anchor 가 하나면 목차 하나이며, 빈 자막은 어느 목차도 소유하지 않는다."""
        sample = source(['점검한다.', '', '정리한다.'])
        result = analyze(sample, Model(), lambda: None)
        self.assertEqual(len(result['chapters']), 1)
        self.assertEqual(result['chapters'][0]['owned_segment_ids'], ['s0', 's2'])
        self.assertEqual(result['chapters'][0]['end_ms'], 29000)

    def test_invalid_title_falls_back_to_first_sentence_instead_of_failing(self):
        """원문에 없는 한자가 든 제목은 실패가 아니라 원문 첫 문장(20자)으로 대체된다."""
        sample = source(['전원 차단 확인 전에는 손을 넣으면 안 됩니다.', '작업 뒤 도구를 정리합니다.'])
        model = Model(split=True)
        model.invalid = 1
        result = analyze(sample, model, lambda: None)
        self.assertEqual(result['chapters'][0]['title'], '전원 차단 확인 전에는 손을 넣으면...')
        self.assertEqual(result['chapters'][1]['title'], '작업 뒤 도구를 정리합니다')

    def test_title_whose_evidence_moves_to_the_previous_chapter_falls_back(self):
        """경계를 자막 시작으로 옮기면 제목 근거('3단계')가 앞 목차로 넘어간다. 분석은 실패하지 않고 제목만 대체된다."""
        sample = source(['안녕하세요 오늘 강의를 시작합니다', '먼저 개요를 말씀 드리고 이제 3단계로 넘어갑니다',
                         '다음은 장비 정리 방법 순서 안내 입니다', '마지막 정리 방법 확인 하고 끝냅니다'])

        class Moved(Model):
            def generate(self, prompt, schema, check):
                props = schema['properties']
                if 'segments' in props:   # 두 번째 anchor 는 s1 뒤쪽(3단계)에서 맞아 경계가 s2 로 옮겨진다
                    return dict(segments=[dict(anchor_text='안녕하세요 오늘 강의를 시작합니다 먼저 3단계'),
                                          dict(anchor_text='3단계로 넘어갑니다 다음은 장비 정리 방법')])
                if 'title' in props:
                    text = prompt.split(LABEL_MARK, 1)[1]
                    return dict(title='3단계 장비 정리' if text.startswith('3단계') else '강의 시작',
                                subtitle=['가', '나'], summary='요약')
                return dict(merge=False, new_anchor_text='')

        chapters = analyze(sample, Moved(), lambda: None)['chapters']
        self.assertEqual(len(chapters), 2)
        self.assertEqual(chapters[1]['title'], '다음은 장비 정리 방법 순서 안내 입...')   # 소유 자막 첫 문장 20자
        self.assertNotIn('3', chapters[1]['title'])

    def test_checkpoint_revalidates_ownership_and_skips_embedding_and_model(self):
        """완료 체크포인트에서는 임베딩·모델 호출 없이 결과를 내고, 손상된 체크포인트는 거부한다."""
        sample = source(['작업 전 점검한다.', '작업 후 정리한다.'])
        states = []
        analyze(sample, Model(split=True), lambda: None,
                save=lambda state, progress: states.append((deepcopy(state), progress)))
        # analysis_topics.SIGNAL_PROGRESS(.25, 창 신호 저장)·CHAPTER_PROGRESS(.9, 목차 저장)
        self.assertEqual([progress for _, progress in states], [.25, .9])
        resumed = Model(split=True)
        with patch.object(resumed, 'start', side_effect=AssertionError('unnecessary model start')):
            result = analyze(sample, resumed, lambda: None, checkpoint=states[-1][0])
        self.assertEqual(resumed.calls, [])
        self.assertEqual(resumed.embedding.calls, 0)
        self.assertEqual(len(result['chapters']), 2)
        # 신호만 있는 체크포인트: 임베딩은 건너뛰고 모델만 부른다
        partial = Model(split=True)
        analyze(sample, partial, lambda: None, checkpoint=states[0][0])
        self.assertEqual(partial.embedding.calls, 0)
        self.assertEqual(len(partial.calls), 3)
        broken = dict(states[-1][0], chapters=[dict(states[-1][0]['chapters'][0], id='chapter-009')])
        with self.assertRaises(DomainError) as error:
            analyze(sample, Model(), lambda: None, checkpoint=broken)
        self.assertEqual(error.exception.code, 'PARTITION_INVALID')
        with self.assertRaises(DomainError) as error:
            analyze(source(['다른 자막입니다.']), Model(), lambda: None, checkpoint=states[-1][0])
        self.assertEqual(error.exception.code, 'CHECKPOINT_INCOMPATIBLE')

    def test_embedding_failure_and_cancellation_do_not_start_qwen(self):
        """임베딩 오류·취소는 Qwen 을 띄우기 전에 그대로 올라온다."""
        # 12줄 × 10초 = 120초, 단어 36개. window_signal 은 단어 10개 이하·60초 미만이면 임베딩을 건너뛰므로 넉넉히 넘긴다.
        texts = [f'항목 {index}를 설명합니다.' for index in range(12)]
        sample = source(texts)
        model = Model()
        model.embedding.encode = lambda texts, check: (_ for _ in ()).throw(DomainError('임베딩 실패', 503))
        with patch.object(model, 'start', side_effect=AssertionError('qwen started')):
            with self.assertRaises(DomainError):
                analyze(sample, model, lambda: None)

        def cancel():
            raise InterruptedError()

        with self.assertRaises(InterruptedError):
            analyze(sample, Model(), cancel)

    def test_config_fingerprint_changes_with_settings_and_models(self):
        """anchor 설정·임베딩 지문·모델 지문 중 하나라도 다르면 설정 지문이 다르다."""
        model = Model()
        base = fingerprint(model)
        model.anchor_settings = replace(TEST_SETTINGS, fuzzy_threshold=.9)
        self.assertNotEqual(fingerprint(model), base)
        model.anchor_settings = TEST_SETTINGS
        model.embedding.fingerprint = 'other'
        self.assertNotEqual(fingerprint(model), base)


class AnchorMatchingTests(unittest.TestCase):
    """analysis_anchor 의 단어 시각·anchor 퍼지 매칭·청크·REFINE·LABEL 조각·자막 snap 을 함수 단위로 본다."""

    def setUp(self):
        # 두 자막(0~10초·10~20초), 각 7단어. 단어 시각이 없어 자막 안에서 균등하게 나눠진다.
        self.words = words_from_cues([
            dict(start=0, end=10, text='오늘은 물 분자의 구조를 먼저 살펴보고 넘어가겠습니다'),
            dict(start=10, end=20, text='다음으로 수돗물 정수 과정의 단계를 하나씩 설명하겠습니다'),
        ])

    def test_words_are_spread_evenly_when_timestamps_are_missing(self):
        """단어 시각이 없으면 자막 길이를 단어 수로 균등 분배하고(10초/7), 있으면 그 시각을 그대로 쓴다."""
        self.assertEqual(len(self.words), 14)
        self.assertEqual(self.words[0].word, '오늘은')
        self.assertAlmostEqual(self.words[0].end, 10 / 7)
        self.assertAlmostEqual(self.words[7].start, 10.0)
        with_times = words_from_cues([dict(start=0, end=1, text='가 나', words=[dict(word='가', start=0, end=.4),
                                                                              dict(word='나', start=.5, end=1)])])
        self.assertEqual([w.start for w in with_times], [0, .5])

    def test_exact_fuzzy_and_missing_anchors(self):
        """정확한 인용·오타 섞인 인용은 같은 단어 위치(7)를 찾고, 없는 문장·너무 짧은 인용은 None 이다."""
        settings = AnchorSettings()
        index, score = find_anchor('다음으로 수돗물 정수 과정의 단계를 하나씩', self.words, 0, settings)
        self.assertEqual(index, 7)
        self.assertGreaterEqual(score, .99)
        index, score = find_anchor('다음으로 수돗물 정수과정의 단계을 하나씩', self.words, 0, settings)   # 오타·띄어쓰기
        self.assertEqual(index, 7)
        index, _ = find_anchor('전혀 다른 문장이 여기에 있습니다 정말로', self.words, 0, settings)
        self.assertIsNone(index)
        self.assertEqual(find_anchor('짧음', self.words, 0, settings), (None, 0.0))

    def test_long_anchor_is_matched_by_its_first_words_and_capped_in_the_schema(self):
        """창보다 긴 인용(실측: 모델이 문장을 통째로 베낌)도 앞 단어로 찾는다. PLAN·REFINE 스키마는 인용 길이를 막는다(2026-11-17)."""
        settings = AnchorSettings()
        long = '다음으로 수돗물 정수 과정의 단계를 하나씩 설명하겠습니다 그리고 이어서 소독 단계와 배수 과정까지 자세히 봅니다'
        index, score = find_anchor(long, self.words, 0, settings)
        self.assertEqual(index, 7)
        self.assertGreaterEqual(score, settings.fuzzy_threshold)
        item = plan_schema(4)['properties']['segments']['items']['properties']['anchor_text']
        self.assertEqual(item['maxLength'], ANCHOR_CHARS)
        self.assertEqual(REFINE_SCHEMA['properties']['new_anchor_text']['maxLength'], ANCHOR_CHARS)

    def test_failed_anchor_is_filled_evenly_and_snapped_to_next_word(self):
        """찾지 못한 anchor 는 앞뒤 경계 사이를 균등 분할한 시각으로 채우고, 그 뒤 첫 단어 시작으로 옮긴다."""
        settings = AnchorSettings()
        stats = {'searched': 0, 'found': 0}
        bounds = apply_anchors(['첫 발화', '전혀 다른 문장이 여기에 있습니다 정말로', '다음으로 수돗물 정수 과정의'],
                               self.words, 0.0, 20.0, settings, stats)
        # 매칭률 진단: 찾아야 하는 anchor 는 첫 anchor(청크 시작 고정)를 뺀 2개, 그중 실제로 찾은 것은 1개다.
        self.assertEqual(stats, {'searched': 2, 'found': 1})
        self.assertEqual(bounds[0], 0.0)
        self.assertAlmostEqual(bounds[2], 10.0)
        self.assertAlmostEqual(bounds[1], 40 / 7)   # 0 과 10 사이 균등 분할(5.0) → 다음 단어 시작(5.71)

    def test_anchor_is_searched_only_inside_its_chunk(self):
        """뒤 청크에 같은 말이 더 정확히 있어도 청크 안의 비슷한 문장을 경계로 쓴다(청크 끝으로 몰리지 않음)."""
        words = words_from_cues([
            dict(start=0, end=10, text='오늘은 수업을 시작합니다 첫째로 안전 장비 점검'),
            dict(start=10, end=20, text='다음으로 수돗물 정수과정의 단계을 하나씩'),
            dict(start=20, end=30, text='다음으로 수돗물 정수 과정의 단계를 하나씩 설명하겠습니다'),
        ])
        bounds = apply_anchors(['첫 발화', '다음으로 수돗물 정수 과정의 단계를 하나씩'], words, 0.0, 20.0, AnchorSettings())
        self.assertEqual(bounds, [0.0, 10.0])

    def test_refine_merge_stops_at_the_long_chapter_limit(self):
        """모델이 모든 이음매에 merge 라 답해도 합친 길이가 REBALANCE 긴 구간 기준을 넘으면 경계를 둔다."""
        from backend.app.analysis_anchor import _refine
        plans = [dict(start=i * 300., end=(i + 1) * 300., title=f't{i}', subtitle=[], summary='') for i in range(6)]
        chunks = [dict(start=0.), dict(start=600.), dict(start=1200.), dict(start=1500.)]
        asked = []

        class Caller:
            def ask(self, template, fields, variable, schema):
                asked.append(fields['prev_title'])
                return dict(merge=True, new_anchor_text='')

        settings = replace(TEST_SETTINGS, rebalance_max_ratio=1.8, rebalance_min_abs_sec=700.)   # 한도 max(540, 700)
        out = _refine(plans, chunks, [], Caller(), settings)
        self.assertEqual(asked, ['t4', 't3', 't1'])                 # 이음매(600·1200·1500초 ±60초) 셋만, 뒤에서부터 묻는다
        # t4+t5(600초)와 t1+t2(600초)는 합치고, t3 까지 더하면 900초라 한도를 넘어 경계를 둔다
        self.assertEqual([(p['start'], p['end']) for p in out],
                         [(0., 300.), (300., 900.), (900., 1200.), (1200., 1800.)])

    def test_overflowing_chunks_are_split_beyond_max_chunks_without_losing_text(self):
        """청크 상한(max_chunks)에 닿아도 PLAN 프롬프트가 문맥에 안 드는 청크는 더 나눈다. 뒤를 잘라 넣지 않는다.
        문맥에 드는 입력은 예전과 같은 청크다(fits 없이 나눈 것과 같다)."""
        from backend.app.analysis_anchor import compress_text, split_chunks
        words = [Word(f'{i}번째단어입니다', i * 2.5, i * 2.5 + 2) for i in range(240)]   # 600초, 10초 줄 60개
        duration = 600.0
        settings = replace(TEST_SETTINGS, chunk_chars=100, max_chunks=2)
        compressed = compress_text(words, 0.0, duration, settings.compress_step_sec)
        before = split_chunks(words, duration, compressed, None, settings)
        self.assertEqual(len(before), 2)
        self.assertEqual(split_chunks(words, duration, compressed, None, settings, fits=lambda chunk: True), before)
        chunks = split_chunks(words, duration, compressed, None, settings,
                              fits=lambda chunk: len(chunk['text']) <= 400)
        self.assertGreater(len(chunks), 2)
        self.assertTrue(all(len(chunk['text']) <= 400 for chunk in chunks))
        self.assertEqual([chunk['start'] for chunk in chunks[1:]], [chunk['end'] for chunk in chunks[:-1]])
        seen = set(LINE_WORDS.findall(' '.join(LINE.sub(r'\1', chunk['text']) for chunk in chunks)))
        self.assertEqual(seen, {w.word for w in words})   # 모든 단어가 어느 청크엔가 그대로 들어간다(잘림 없음)

    def test_long_section_is_labelled_in_parts_and_merged_without_cutting(self):
        """구간 원문이 문맥보다 길면 원문을 빠짐없이 조각으로 나눠 LABEL 을 받고 합치기 호출로 구간 하나의 결과를 만든다."""
        from backend.app.analysis_anchor import join_words, plan_chapters
        words = [Word(f'{i}번째단어', i * 1.0, i * 1.0 + .8) for i in range(60)]
        parts = []

        class LongModel(Model):
            def token_count(self, text):
                if LABEL_MARK in text and len(text.split(LABEL_MARK, 1)[1]) > 200:
                    return 10 ** 6   # 구간 원문이 200자를 넘으면 문맥 초과
                return super().token_count(text)

            def generate(self, prompt, schema, check):
                if '[조각별 분석 결과]' in prompt:
                    self.calls.append(prompt)
                    return dict(title='합친 제목', subtitle=['앞부분', '뒷부분'], summary='조각을 합친 요약')
                if LABEL_MARK in prompt:
                    parts.append(prompt.split(LABEL_MARK, 1)[1])
                return super().generate(prompt, schema, check)

        report = {}
        plans = plan_chapters(words, 60.0, LongModel(), lambda: None, signal=None, settings=TEST_SETTINGS,
                              report=report)
        self.assertEqual([(p['title'], p['subtitle']) for p in plans], [('합친 제목', ['앞부분', '뒷부분'])])
        self.assertGreaterEqual(len(parts), 2)
        self.assertTrue(all(len(part) <= 200 for part in parts))
        self.assertEqual(' '.join(parts), join_words(words))   # 조각을 이으면 구간 원문 전체
        self.assertEqual(report['truncated_calls'], 0)

    def test_truncation_is_only_a_counted_last_resort(self):
        """문맥에 드는 프롬프트는 자르지 않고, 넘칠 때만 잘라 넣으며 그 횟수를 truncated 로 센다."""
        from backend.app.analysis_anchor import _Caller
        model = Model()
        model.token_count = lambda text: len(text) * 10   # 프롬프트 640자 정도까지만 문맥에 든다
        caller = _Caller(model, lambda: None)
        caller.ask(LABEL_TEMPLATE, dict(text='짧은 원문'), 'text', dict(properties=dict(title={})))
        self.assertEqual(caller.truncated, 0)
        caller.ask(LABEL_TEMPLATE, dict(text='긴 원문 ' * 500), 'text', dict(properties=dict(title={})))
        self.assertEqual(caller.truncated, 1)

    def test_snap_to_cues_merges_boundaries_landing_on_the_same_cue(self):
        """초 단위 계획을 자막 시작에 맞추고, 남는 자막이 없는 계획은 버린다. 자막이 없으면 오류다."""
        rows = [SimpleNamespace(id=f's{i}', start_ms=i * 10000, end_ms=i * 10000 + 9000, text=f'문장 {i}입니다.')
                for i in range(3)]
        plans = [dict(start=0, end=11, title='가', subtitle=['a'], summary='x'),
                 dict(start=11, end=21, title='나', subtitle=[], summary=''),
                 dict(start=21, end=25, title='다', subtitle=['b'], summary='y'),
                 dict(start=25, end=30, title='라', subtitle=[], summary='')]   # 남은 자막이 없어 버려진다
        chapters = snap_to_cues(plans, rows)
        self.assertEqual([c['owned_segment_ids'] for c in chapters], [['s0'], ['s1'], ['s2']])
        self.assertEqual([c['title'] for c in chapters], ['가', '나', '다'])
        self.assertEqual([c['start_ms'] for c in chapters], [0, 10000, 20000])
        self.assertEqual(chapters[2]['id'], 'chapter-003')
        with self.assertRaises(DomainError):
            snap_to_cues(plans, [])


if __name__ == '__main__':
    unittest.main()
