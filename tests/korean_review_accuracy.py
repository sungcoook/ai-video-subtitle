"""Bounded read-only dictionary audit; no automatic spelling or Kiwi analysis."""
import hashlib
import json
import sqlite3
from datetime import datetime
from types import SimpleNamespace
from backend.app.config import ROOT
from backend.app.korean_review import KoreanReview


def run():
    root=ROOT/'test_runs'/('korean-review-accuracy-'+datetime.now().strftime('%Y%m%d-%H%M%S'));root.mkdir()
    service=KoreanReview()
    normal=['오늘 교육 내용을 확인합니다.','시설이 개선되었습니다.','한국수자원공사 K-water AI 2026년 교육',
        '업무를 할 수 있습니다.','파자마를 입었습니다.','HRD 본관에서 교육합니다.','교육을 시작합니다.','안녕하세요.',
        '감사합니다.','타자마켓','해주십시오.','도와줍니다.']
    errors=[('타자마를 입었습니다.','용어 확인 필요'),('HR 디본관에서 교육합니다.','용어 확인 필요')]
    false_positive_sentences=0; false_positive_candidates=0
    for text in normal:
        issues=service.review([SimpleNamespace(id='normal',text=text)])['items'][0]['issues']
        false_positive_sentences+=bool(issues);false_positive_candidates+=len(issues)
    detections=sum(any(i['reason']==reason for i in service.review([SimpleNamespace(id='error',text=text)])['items'][0]['issues']) for text,reason in errors)
    database=ROOT/'data/workspace.sqlite3'
    before=hashlib.sha256(database.read_bytes()).hexdigest()
    with sqlite3.connect(database.resolve().as_uri()+'?mode=ro',uri=True) as connection:
        rows=connection.execute("SELECT s.saved_text FROM segments s JOIN jobs j ON j.id=s.job_id WHERE j.state='completed' AND length(s.saved_text) BETWEEN 1 AND 300 ORDER BY j.finished DESC,s.sequence LIMIT 60").fetchall()
    same_source_candidates=0; reviewed_candidates=0; non_dictionary_candidates=0
    for (text,) in rows:
        result=service.review([SimpleNamespace(id='saved',text=text)])['items'][0]
        reviewed_candidates+=len(result['issues'])
        same_source_candidates+=sum(i['original']==i['suggestion'] for i in result['issues'])
        non_dictionary_candidates+=sum(i['source']!='dictionary' for i in result['issues'])
    after=hashlib.sha256(database.read_bytes()).hexdigest()
    report={'engine':'term_dictionary','automatic_spellcheck_enabled':False,'labelled_normal_sentences':len(normal),'false_positive_sentences':false_positive_sentences,
        'false_positive_candidates':false_positive_candidates,'labelled_error_sentences':len(errors),'detected_error_sentences':detections,
        'saved_segments_read_only':len(rows),'saved_candidates_unadjudicated':reviewed_candidates,
        'non_dictionary_candidates':non_dictionary_candidates,'identical_local_candidates':same_source_candidates,
        'database_main_file_hash_unchanged':before==after,
        'limitation':'Saved subtitles have no gold labels; their candidate count is not an accuracy measurement. No subtitle contents are copied into this report.'}
    (root/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({**report,'report':str(root/'report.json')},ensure_ascii=False),flush=True)


if __name__=='__main__':run()
