"""인식 결과 저장(Store.complete)의 검사 순서·감사 기록 대체·원자적 되돌리기 계약을 고정한다.

- 시간·텍스트 정합성이 틀린 결과는 아무것도 쓰지 않고 거부한다.
- 정합성 검사가 중지 확인보다 먼저지만, 중지된 작업은 올바른 결과라도 완료할 수 없다.
- 분석 등록 등 뒤 단계가 실패하면 원본·자막·상태·체크포인트를 모두 되돌린다.
- 한 번 저장한 원본 자막은 덮어쓰지 않는다(409).
- 자막 나누기 실패는 내부 세부를 숨긴 안전한 문구로 바꾸고, adaptive 감사 파일 쓰기 실패 시 원본 자막으로 대체한다.
가짜 객체: segment_subtitles·Path.write_text·analysis_registration 을 patch/Mock 으로 실패시킨다.
대상: backend/app/store.py 의 Store.complete (호출: Worker 의 STT 완료와 자막 파일 가져오기 경로). 실제 임시 SQLite 를 쓴다.
왜: 완료 저장은 원본·자막·상태·목차 요청을 한 트랜잭션으로 쓰므로, 중간 실패가 반쯤 쓴 결과를 남기면 안 된다.
실행(bangul-subtitle-windows 에서 .venv 의 Python 으로):
  python -B -m unittest discover -s tests -p "test_completion_contract.py"   또는 전체 검사 scripts/test.ps1
  (tests/support 를 import 하므로 discover -s tests 형식을 쓴다.)
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from backend.app.errors import DomainError, JobStopped   # JobStopped - 중지 요청된 작업을 완료하려 할 때의 예외
from backend.app.store import Store   # 검사 대상: SQLite 저장소
from support.store_fixtures import register_videos   # 가짜 영상 등록 + 묶음 시작 공용 도우미

# Store.complete 가 내는 사용자 문구(바이트 단위로 고정)
INVALID_OUTPUT = '생성 자막의 텍스트·시간 정합성이 올바르지 않아 저장하지 않았습니다.'
SEGMENTATION_FAILURE = ('Whisper 원본의 시간·영상 길이 정합성을 확인할 수 없어 새 결과를 저장하지 않았습니다. '
                        '원본 파일은 보존됩니다.')


class CompletionTests(unittest.TestCase):
    """Store.complete 의 거부·되돌리기·덮어쓰기 금지·안전한 대체 동작을 본다."""

    def setUp(self):
        # 길이 2초 영상 하나를 등록·시작하고 claim_job 으로 processing 상태로 둔다. 원본 인식 결과는 한 줄.
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        source = self.root / 'synthetic.mp4'
        source.write_bytes(b'never decoded')
        self.store = Store(self.root / 'data/workspace.sqlite3')
        register_videos(self.store, source, {'job': source.name}, digest='f' * 64, duration=2)
        self.store.claim_job('job')
        self.raw = [dict(start=.1, end=.9, text='원본 문구')]

    def snapshot(self):
        """(자막 행 수, 원본 행 수, 작업 상태) — 쓰기가 일어났는지 확인용."""
        with self.store.connection() as db:
            return (db.execute('SELECT count(*) FROM segments').fetchone()[0],
                    db.execute('SELECT count(*) FROM recognition_originals').fetchone()[0],
                    db.execute('SELECT state FROM jobs WHERE id="job"').fetchone()[0])

    def test_invalid_output_does_not_write(self):
        """시각·텍스트가 잘못된 결과는 400 으로 거부하고 DB 에 아무것도 쓰지 않는다."""
        # bool 시각, NaN, 영상 길이(2초) 초과, 빈 텍스트, 시작=끝
        for change in (dict(start=True), dict(start=float('nan')), dict(end=3), dict(text=' '), dict(end=.1)):
            with self.subTest(change=change):
                with self.assertRaises(DomainError) as caught:
                    self.store.complete('job', [{**self.raw[0], **change}])
                self.assertEqual((str(caught.exception), caught.exception.status), (INVALID_OUTPUT, 400))
                self.assertEqual(self.snapshot(), (0, 0, 'processing'))

    def test_validation_precedes_stop_but_valid_stopped_job_cannot_complete(self):
        """중지 요청 상태에서도 잘못된 결과는 정합성 오류가 먼저이고, 올바른 결과는 JobStopped 로 완료되지 않는다."""
        with self.store.connection() as db:
            db.execute('UPDATE jobs SET state="stop_requested" WHERE id="job"')
        with self.assertRaises(DomainError):
            self.store.complete('job', [dict(start=1, end=0, text='잘못된 시각')])
        with self.assertRaises(JobStopped):
            self.store.complete('job', self.raw)
        self.assertEqual(self.snapshot(), (0, 0, 'stop_requested'))

    def test_registration_failure_rolls_back_original_segments_state_and_checkpoint(self):
        """목차 요청 등록(analysis_registration)이 실패하면 원본·자막·상태·체크포인트가 모두 그대로다."""
        with self.store.connection() as db:
            db.execute('INSERT INTO inference_checkpoints VALUES (?,?,?)', ('job', '{}', 'unchanged'))
        self.store.analysis_registration = Mock(side_effect=RuntimeError('synthetic failure'))
        with self.assertRaisesRegex(RuntimeError, 'synthetic failure'):
            self.store.complete('job', self.raw)
        self.assertEqual(self.snapshot(), (0, 0, 'processing'))
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT digest FROM inference_checkpoints').fetchone()[0], 'unchanged')

    def test_duplicate_completion_preserves_first_original(self):
        """이미 완료된 영상을 다시 완료하면 409 이고 첫 원본이 그대로 남는다."""
        self.store.complete('job', self.raw)
        with self.assertRaises(DomainError) as caught:
            self.store.complete('job', [dict(start=.2, end=.8, text='다른 원문')])
        self.assertEqual((str(caught.exception), caught.exception.status), ('기존 원본 자막을 덮어쓸 수 없습니다.', 409))
        self.assertEqual(self.store.result('job')['recognition_original'], self.raw)

    def test_segmentation_error_is_safe_and_does_not_write(self):
        """자막 나누기 예외의 내부 문구는 숨기고 안전한 문구로 바꾸며 아무것도 쓰지 않는다."""
        with patch('backend.app.store.segment_subtitles', side_effect=ValueError('synthetic detail')):
            with self.assertRaises(DomainError) as caught:
                self.store.complete('job', self.raw)
        self.assertEqual(str(caught.exception), SEGMENTATION_FAILURE)
        self.assertEqual(self.snapshot(), (0, 0, 'processing'))

    def test_segmentation_shape_error_uses_the_same_safe_error(self):
        """나누기 결과가 (자막, timing, 안내) 세 값이 아니면 같은 안전한 문구로 거부한다."""
        with patch('backend.app.store.segment_subtitles', return_value=([], 'incomplete')):
            with self.assertRaises(DomainError) as caught:
                self.store.complete('job', self.raw)
        self.assertEqual(str(caught.exception), SEGMENTATION_FAILURE)
        self.assertEqual(self.snapshot(), (0, 0, 'processing'))

    def test_adaptive_audit_failure_keeps_original_cues(self):
        """adaptive 감사 파일을 못 쓰면 변환 후보 대신 원본 자막으로 저장하고 timing 을 adaptive-original 로 남긴다."""
        with self.store.connection() as db:
            db.execute('UPDATE jobs SET segmentation_mode="adaptive" WHERE id="job"')
        candidate = [dict(start=.2, end=.8, text='변환 후보')]
        with patch('backend.app.store.segment_subtitles', return_value=(candidate, 'adaptive', 'candidate')):
            with patch.object(Path, 'write_text', side_effect=OSError('synthetic disk failure')):
                self.store.complete('job', self.raw)
        result = self.store.result('job')
        self.assertEqual(result['segments'][0]['saved_text'], '원본 문구')
        self.assertEqual(result['recognition_original'], self.raw)
        self.assertEqual(result['job']['segmentation_timing'], 'adaptive-original')

    def test_empty_recognition_completes_without_inventing_segments(self):
        """인식 결과가 비면 자막을 지어내지 않고 빈 결과로 완료한다(원본 기록 행은 하나 생긴다)."""
        self.store.complete('job', [])
        result = self.store.result('job')
        self.assertEqual((result['segments'], result['recognition_original']), ([], []))
        self.assertEqual(self.snapshot(), (0, 1, 'completed'))


if __name__ == '__main__':
    unittest.main()
