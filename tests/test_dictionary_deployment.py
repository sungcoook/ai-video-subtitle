"""Deployment contract and malformed CSV checks, with no production writes."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from backend.app.config import ROOT
from backend.app.store import DomainError
from backend.app.term_dictionary import DEFAULT_PATH, TermDictionary


class DictionaryDeploymentTests(unittest.TestCase):
    def test_empty_deployment_example_is_valid(self):
        dictionary = TermDictionary(ROOT/'backend/dictionaries/korean_terms.example.csv')
        dictionary.load()
        self.assertEqual(dictionary.entries, [])

    def test_default_path_is_source_absolute_from_another_cwd(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as folder:
            env = {**os.environ, 'PYTHONPATH':str(ROOT), 'PYTHONDONTWRITEBYTECODE':'1'}
            result = subprocess.run([sys.executable, '-B', '-c',
                'import json;from backend.app.term_dictionary import DEFAULT_PATH;'
                'print(json.dumps(str(DEFAULT_PATH)))'], cwd=folder, env=env,
                check=True, capture_output=True, text=True)
            self.assertEqual(Path(json.loads(result.stdout)), DEFAULT_PATH)
            self.assertTrue(DEFAULT_PATH.is_absolute())
            self.assertEqual(DEFAULT_PATH, ROOT/'backend/dictionaries/korean_terms.csv')

    def test_utf8_bom_newlines_and_blank_lines(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as folder:
            path=Path(folder)/'terms.csv'
            for encoding in ('utf-8', 'utf-8-sig'):
                for newline in ('\n', '\r\n', '\r'):
                    with self.subTest(encoding=encoding,newline=repr(newline)):
                        path.write_bytes(newline.join(['incorrect,correct', '', '시험오류,시험정답', '']).encode(encoding))
                        dictionary=TermDictionary(path);dictionary.load()
                        self.assertEqual(len(dictionary.entries),1)
                        self.assertEqual(dictionary.inspect('시험오류')[0][0]['suggestion'],'시험정답')

    def test_invalid_rows_never_modify_csv(self):
        cases = ('incorrect,correct\n중복,정답\n중복,정답\n',
                 'incorrect,correct\n중복,정답\n중복,다른정답\n',
                 'incorrect,correct\n오류,정답\n정답,다른표현\n',
                 'incorrect,correct\n,\n', 'incorrect,correct\n 오류,정답\n',
                 'incorrect,correct\n"오\n류",정답\n')
        with tempfile.TemporaryDirectory(dir=ROOT/'test_runs') as folder:
            path=Path(folder)/'terms.csv'
            for content in cases:
                raw=content.encode('utf-8-sig');path.write_bytes(raw)
                with self.subTest(content=content), self.assertRaises(DomainError):
                    TermDictionary(path).load()
                self.assertEqual(path.read_bytes(),raw)


if __name__ == '__main__':
    unittest.main()
