"""Safety/format contracts for the opt-in benchmark, not model quality tests."""
from copy import deepcopy
from contextlib import closing
import sqlite3
import tempfile
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch

from backend.app.errors import DomainError
from run_summary_model_comparison import packet,assess,operational_active,Monitor,synthesis_prompt
from run_summary_quality import cases
from test_analysis_topics import source


class ModelComparisonTests(unittest.TestCase):
    def test_sentence_array_must_have_three_to_ten_complete_sentences(self):
        snapshot=source(['장비를 점검합니다.','도구를 정리합니다.','결과를 기록합니다.'])
        texts=[s.text for s in snapshot.segments]
        self.assertTrue(assess(dict(sentences=texts),snapshot)['format_pass'])
        self.assertFalse(assess(dict(sentences=texts[:2]),snapshot)['format_pass'])
        self.assertFalse(assess(dict(sentences=texts[:2]+['단어 나열']),snapshot)['format_pass'])

    def test_refined_prompt_uses_density_and_retains_all_raw_chapters(self):
        snapshot,chapters=cases()['many']
        prompt=synthesis_prompt(snapshot,chapters,'v2')
        self.assertIn('권장7~10문장',prompt)
        for row in packet(snapshot,chapters):self.assertIn(row['text'],prompt)
        snapshot,chapters=cases()['noisy']
        self.assertIn('권장3~4문장',synthesis_prompt(snapshot,chapters,'v2'))

    def test_packet_keeps_every_owned_text_in_order_including_short_tail(self):
        snapshot,chapters=cases()['unequal'];before=snapshot.model_dump_json()
        rows=packet(snapshot,chapters)
        for value,chapter in zip(rows,chapters):
            owned=set(chapter['owned_segment_ids'])
            self.assertEqual(value['text'],' '.join(s.text for s in snapshot.segments if s.id in owned))
        self.assertIn('수정본과 분리해서 보관',rows[-1]['text'])
        self.assertEqual(snapshot.model_dump_json(),before)

    def test_invalid_chapter_ownership_is_not_repaired_by_the_benchmark(self):
        snapshot,chapters=cases()['many'];chapters=deepcopy(chapters)
        chapters[1]['owned_segment_ids']=chapters[0]['owned_segment_ids']
        with self.assertRaises(DomainError):packet(snapshot,chapters)

    def test_format_is_not_claimed_as_semantic_quality_and_new_number_is_visible(self):
        snapshot=source(['장비를 점검합니다.','도구를 정리합니다.'])
        value=assess(dict(summary='장비를 점검합니다. 도구를 정리합니다. 성능이 99배 향상됩니다.'),snapshot)
        self.assertTrue(value['format_pass'])
        self.assertEqual(value['semantic_review'],'not_assessed')
        self.assertTrue(value['outside_source_numbers'])

    def test_short_repeated_english_or_bad_envelope_is_invalid(self):
        snapshot=source(['장비를 점검합니다.','도구를 정리합니다.'])
        for summary in ('장비를 점검합니다. 도구를 정리합니다.',
                        '장비를 점검합니다. 장비를 점검합니다. 장비를 점검합니다.',
                        'Check equipment. Clean tools. Verify results.'):
            self.assertFalse(assess(dict(summary=summary),snapshot)['format_pass'])
        self.assertFalse(assess(dict(claims=[]),snapshot)['format_pass'])

    def test_read_only_guard_detects_all_three_inference_stages(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);data=root/'workspace/data';data.mkdir(parents=True)
            database=data/'workspace.sqlite3'
            with closing(sqlite3.connect(database)) as db:
                for table in ('jobs','analysis_runs','summary_runs'):
                    db.execute(f'CREATE TABLE {table}(state TEXT)')
                    db.execute(f'INSERT INTO {table} VALUES (?)',('completed',))
                db.commit()
            self.assertFalse(operational_active(root))
            for table,state in (('jobs','processing'),('analysis_runs','running'),('summary_runs','running')):
                with closing(sqlite3.connect(database)) as db:
                    db.execute(f'UPDATE {table} SET state=?',(state,));db.commit()
                self.assertTrue(operational_active(root))
                with closing(sqlite3.connect(database)) as db:
                    db.execute(f"UPDATE {table} SET state='completed'");db.commit()
            self.assertFalse(operational_active(root))

    def test_operational_activity_stops_only_the_owned_evaluation_model(self):
        model=SimpleNamespace(process=None,close=Mock())
        monitor=Monitor(model,Path('unused'))
        with patch.object(monitor.stop,'wait',return_value=False),patch('run_summary_model_comparison.operational_active',return_value=True):
            monitor.run()
        self.assertTrue(monitor.busy.is_set());model.close.assert_called_once()


if __name__=='__main__':unittest.main()
