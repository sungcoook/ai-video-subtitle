import unittest
from datetime import datetime, timedelta, timezone
from backend.app.download_names import download_filename


class DownloadNameTests(unittest.TestCase):
    def setUp(self):
        self.job={'name':'교육 영상.mp4','model':'mobiuslabsgmbh/faster-whisper-large-v3-turbo',
                  'segmentation_mode':'auto','interval_seconds':None,
                  'batch_created':datetime(2026,10,15,14,30,5,tzinfo=timezone(timedelta(hours=9))).timestamp()}

    def test_all_extensions_persisted_time_and_no_download_time(self):
        for extension in ('txt','srt','vtt','smi','mp4','zip'):
            self.assertEqual(download_filename(self.job,extension),f'교육 영상_Turbo_자동_20261015-143005.{extension}')

    def test_split_legacy_and_model_provenance(self):
        self.assertIn('_가독성최적화-실험_',download_filename({**self.job,'segmentation_mode':'adaptive'},'srt'))
        self.assertIn('_문장우선-이전_',download_filename({**self.job,'segmentation_mode':'sentence'},'srt'))
        for seconds in (3,5,7,10,2.5):
            self.assertIn(f'_{seconds:g}초_',download_filename({**self.job,'interval_seconds':seconds},'srt'))
        self.assertIn('_Turbo-Korean_',download_filename({**self.job,'model':'ghost613/faster-whisper-large-v3-turbo-korean'},'srt'))
        for alias,label in [('small','Small'),('medium','Medium'),('large-v3','Large-v3')]:
            self.assertIn('_'+label+'_',download_filename({**self.job,'model':alias},'mp4'))

    def test_safe_names_unknown_metadata_and_dedup_suffix(self):
        result=download_filename({**self.job,'name':'../CON.mp4'},'srt',2)
        self.assertTrue(result.startswith('_CON_2_Turbo_'))
        self.assertNotIn('/',result)
        self.assertTrue(download_filename({'name':'test.mp4'},'txt').endswith('_모델미상_자동_날짜미상.txt'))
        long={**self.job,'name':'가'*180+'.mp4'}
        self.assertLessEqual(len(download_filename(long,'srt').encode('utf-8')),240)
        self.assertNotEqual(download_filename(long,'srt'),download_filename(long,'srt',2))


if __name__=='__main__':unittest.main()
