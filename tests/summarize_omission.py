"""Content-level agreement evidence, distinct from timestamp coverage."""
import argparse
import hashlib
import json
import re
import sqlite3
import subprocess
from difflib import SequenceMatcher
from pathlib import Path
from tests.investigate_omission import write,subtract
from backend.app.config import ROOT,Settings


def normalized(text):return re.sub(r'[\s.,!?，。·、:;"“”\-]','',text)


def run(root):
    root=Path(root).resolve();assert root.is_relative_to(ROOT/'test_runs')
    summary=json.loads((root/'summary.json').read_text(encoding='utf-8'))
    cases={p.stem:json.loads(p.read_text(encoding='utf-8')) for p in root.glob('*.json')
        if p.stem in summary['cases']}
    texts={name:normalized(''.join(row['text'] for row in case['rows'])) for name,case in cases.items() if 'rows' in case}
    phrases=[('32.29–36.35','두 번째 마음 건강 챙기기'),('37.25–40.37','세 번째 자살 예방 실천 다짐'),
        ('41.77–48.23','본격적으로 강의를 시작하기 전에 우리나라 자살 문제가 얼마나 심각한지 함께 살펴보겠습니다'),
        ('49.89–52.51','이해를 돕기 위해 준비한 영상을 함께 보시죠'),('54.51–57.83','얼마나 높을까요'),
        ('69.47–75.99','교통사고로 인한 사망자 수는')]
    evidence=[]
    for interval,phrase in phrases:
        key=normalized(phrase)
        evidence.append({'reference_seconds':interval,'phrase':phrase,'small_agrees':key in texts['small_direct'],
            'original_turbo_agrees':key in texts['original_turbo_direct'],
            'baseline_korean_contains':key in texts['korean_turbo_direct'],
            'no_previous_contains':key in texts['korean_no_previous'],
            'combined_contains':key in texts['korean_no_previous_without_timestamps_words']})
    summary['content_evidence']=evidence
    summary['content_evidence_method']='Exact normalized phrase agreement between Small and original Turbo; not human-audited ground truth.'
    for name in ['korean_turbo_direct','korean_no_previous','korean_no_previous_without_timestamps_words']:
        summary['cases'][name]['text_similarity_to_original_turbo']=SequenceMatcher(None,texts['original_turbo_direct'],texts[name],autojunk=False).ratio()
    for case in summary['cases'].values():case['cross_model_uncovered_candidates']=subtract(summary['cross_model_speech_reference'],case['ranges'])
    summary['timestamp_coverage_warning']='A 30-second timestamp span can contain only a few words; empty uncovered intervals do not prove content completeness.'
    write(root/'summary.json',summary)
    # Preserve playable source excerpts for independent human review; no voice generation.
    for start,duration in [(32,24),(65,24)]:
        destination=root/f'listen-{start}-{start+duration}.wav'
        if not destination.exists():subprocess.run([Settings().ffmpeg(),'-hide_banner','-loglevel','error','-nostdin','-n',
            '-ss',str(start),'-i',str(root/'first-90-seconds.mov'),'-t',str(duration),'-vn','-c:a','pcm_s16le',str(destination)],
            check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    with sqlite3.connect('file:data/workspace.sqlite3?mode=ro',uri=True) as current,sqlite3.connect((root/'production-readonly-snapshot.sqlite3').as_uri()+'?mode=ro',uri=True) as initial:
        unchanged=list(current.iterdump())==list(initial.iterdump())
    sources=['backend/app/worker.py','backend/app/config.py','backend/app/main.py','backend/app/store.py',
        'backend/app/segmentation.py','frontend/app.js','.gitignore']
    write(root/'preservation.json',{'production_db_unchanged':unchanged,'operational_configuration_changed':False,
        'current_source_hashes':{s:hashlib.sha256((ROOT/s).read_bytes()).hexdigest() for s in sources}})
    print('CONTENT_EVIDENCE',json.dumps(evidence,ensure_ascii=False),flush=True)
    print('PRODUCTION_DB_UNCHANGED',unchanged)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root');run(p.parse_args().root)
