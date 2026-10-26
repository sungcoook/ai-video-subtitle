"""Historical condition guard, excluded from the current summary pipeline."""
from types import SimpleNamespace
import unittest

from backend.app.analysis_generation import summary_instruction_conditions
from backend.app.errors import DomainError
from backend.app.summary_generation import generate
from run_summary_quality import dataset
from test_summary import PipelineModel


class SummaryConditionTests(unittest.TestCase):
    def check_condition(self, source, summary):
        summary_instruction_conditions(summary, [SimpleNamespace(text=t) for t in source])

    def rejected(self, source, summary):
        with self.assertRaises(DomainError) as caught:
            self.check_condition(source, summary)
        self.assertEqual(caught.exception.code, 'UNSUPPORTED_CONDITION')

    def test_ordinary_negation_is_not_a_prohibition(self):
        for text in ('잘 열리지가 않습니다.', '구조화되지 않은 데이터에 구조를 추가합니다.',
                     '머지않은 미래에는 기술 활용이 늘어납니다.', '맞춤형으로 제공하는 시대가 오지 않을까 싶습니다.',
                     '기자가 쓴 것과 전혀 구분이 안 되고 자연스럽습니다.', '이건 너무 멋지지 않아요?',
                     '계산이 불가능한 문제의 특성을 설명합니다.', '학습을 중단하지 않고 결과를 비교합니다.', '화면이 멈추는 현상을 설명합니다.',
                     '학습을 중단해도 됩니다.', '열차가 정지하면 소리가 줄어듭니다.'):
            with self.subTest(source=text):
                self.check_condition([text], '인공지능 기술의 특성과 활용 사례를 설명합니다.')

    def test_each_explicit_prohibition_still_requires_preservation(self):
        for text in ('장비 안에 손을 넣으면 안 됩니다.', '안전 덮개를 열지 마세요.',
                     '안전 덮개를 열지 말아야 합니다.', '장비 사용을 금지합니다.',
                     '안전 덮개를 열지 않아야 합니다.'):
            with self.subTest(source=text):
                self.rejected([text], '장비와 안전 덮개를 자유롭게 사용합니다.')
                self.check_condition([text], text)

    def test_stop_instruction_cannot_be_replaced_with_continuing_work(self):
        for text in ('이상이 발견되면 작업을 중단하고 담당자에게 알립니다.',
                     '문제가 있으면 장비를 정지해야 합니다.', '위험할 때 작업을 멈춰야 합니다.'):
            with self.subTest(source=text):
                self.rejected([text], '문제가 있으면 작업을 계속 진행합니다.')
                self.check_condition([text], text)
                self.rejected([text], '문제가 있으면 작업을 중단하지 않습니다.')

    def test_unrelated_negation_does_not_satisfy_an_instruction(self):
        self.rejected(['장비 안에 손을 넣으면 안 됩니다.'],
                      '장비 안에 손을 넣습니다. 소음은 크지 않습니다.')
        self.rejected(['장비 안에 손을 넣으면 안 됩니다.'],
                      '장비 안에 손을 넣습니다. 파일 삭제를 금지합니다.')

        self.rejected(['장비 사용을 금지합니다.'], '장비를 사용합니다. 파일 삭제를 금지합니다.')

    def test_prerequisite_must_remain_attached_to_the_action(self):
        text='전원이 차단되었는지 확인하기 전에는 장비 안에 손을 넣으면 안 됩니다.'
        self.rejected([text], '장비 안에 손을 넣으면 안 됩니다.')
        self.check_condition([text], text)
        self.check_condition([text], '전원 차단을 확인한 후에만 장비 안에 손을 넣습니다.')

    def test_split_cues_restore_the_instruction_before_checking(self):
        self.rejected(['전원 차단 확인 전에는', '장비 안에 손을 넣으면', '안 됩니다.'],
                      '장비 안에 손을 넣고 작업합니다.')
        self.check_condition(['장비 안에 손을 넣으면', '안 됩니다.'],
                             '장비 안에 손을 넣으면 안 됩니다.')

    def test_whole_summary_accepts_normal_negation_without_a_repair(self):
        source,chapters=dataset([('데이터 처리', ['구조화되지 않은 데이터에 구조를 추가하는 방법을 설명합니다.']),
                                 ('기술 전망', ['머지않은 미래에는 인공지능을 맞춤형으로 활용할 수 있습니다.'])])
        before=source.model_dump_json(); model=PipelineModel(); calls=[]
        def output(prompt,schema,check):
            calls.append(prompt)
            return {next(iter(schema['properties'])):'데이터에 구조를 추가하는 방법을 설명합니다. 인공지능 기술의 활용 사례를 소개합니다. 맞춤형 서비스의 발전 방향을 다룹니다.'}
        model.generate=output
        result=generate(source,model,lambda:None,chapters=chapters)
        self.assertEqual(len(calls),3)
        self.assertEqual(result['diagnostics']['sentence_count'],3)
        self.assertEqual(source.model_dump_json(),before)


    def test_condition_repair_names_the_actual_missing_instruction(self):
        text='전원 차단 확인 전에는 장비 안에 손을 넣으면 안 됩니다.'
        try:
            self.check_condition([text], '장비 안에 손을 넣고 작업합니다.')
        except DomainError as exc:
            self.assertIn('손을 넣으면 안',str(exc))
        else:
            self.fail('Missing instruction was accepted')


if __name__=='__main__':unittest.main()
