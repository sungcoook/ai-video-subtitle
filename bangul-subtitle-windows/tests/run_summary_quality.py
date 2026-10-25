"""Explicit local CPU evaluation; public synthetic lectures, no operational writes."""
import argparse
import json
from pathlib import Path
import platform
import sqlite3
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import SUMMARY_SPEC
from backend.app.config import Settings
from backend.app.summary_generation import generate
from test_analysis_topics import source


def dataset(groups):
    texts=[text for _,rows in groups for text in rows]
    snapshot=source(texts);chapters=[];offset=0
    for i,(title,rows) in enumerate(groups,1):
        owned=snapshot.segments[offset:offset+len(rows)];offset+=len(rows)
        chapters.append(dict(id=f'chapter-{i:03}',title=title,owned_segment_ids=[r.id for r in owned],
                             start_ms=owned[0].start_ms,end_ms=owned[-1].end_ms))
    return snapshot,chapters


def cases():
    few=[('자료 준비',['자료는 출처에 따라 분류합니다.','원본 파일은 별도로 보관합니다.','파일 이름에 자료의 주제를 기록합니다.']),
         ('표 정리',['열 이름이 뜻하는 항목을 확인합니다.','빈 값이 있는 항목을 찾습니다.','같은 내용이 반복된 행을 확인합니다.']),
         ('결과 확인과 공유',['비교 대상의 단위가 같은지 확인합니다.','수정한 부분은 기록으로 남깁니다.','공유 대상에 맞게 접근 권한을 설정합니다.'])]
    subjects=[('자료 출처','자료가 어디에서 왔는지 확인하고 출처를 기록합니다.'),
              ('파일 이름','파일 이름으로 자료의 주제를 구분합니다.'),('원본 보관','수정하기 전 원본 파일을 따로 보관합니다.'),
              ('열 이름','각 열이 어떤 항목을 뜻하는지 확인합니다.'),('빈 값','내용이 빠진 항목이 있는지 확인합니다.'),
              ('중복 행','같은 내용이 반복되는 행을 찾아 구분합니다.'),('단위 통일','비교할 값의 단위를 맞춥니다.'),
              ('그래프 축','가로축과 세로축이 뜻하는 항목을 읽습니다.'),('범례','범례로 그래프의 표시 대상을 구분합니다.'),
              ('결과 비교','같은 기준을 적용한 결과를 비교합니다.'),('수정 이력','무엇을 바꾸었는지 기록합니다.'),
              ('공유 권한','파일을 볼 사람에게 맞게 접근 권한을 설정합니다.')]
    return dict(few=dataset(few),many=dataset([(t,[v]) for t,v in subjects]),
        unequal=dataset([('자료 검수',sum([rows for _,rows in few],[])*5),('원본 보관',['원본 파일은 수정본과 분리해서 보관합니다.'])]),
        repeated=dataset([(t,rows*8) for t,rows in few]),
        noisy=dataset([('자료 검수',['강의 주제 자료 검수 자료 항목 누락 있는지 확인 표의 열 이름 서로 맞춰 비교']),
                       ('결과 보관',['원본 파일 따로 보관 수정한 부분 기록 결과 공유 전에 접근 권한 확인'])]),
        long=dataset([(t,[r+f' 이 내용은 자료 항목 {i}번에도 적용합니다.' for i in range(20) for r in rows]) for t,rows in few]),
        over_context=dataset([(t,[r+f' 이 내용은 자료 항목 {i}번에도 적용합니다.' for i in range(40) for r in rows]) for t,rows in few]),
        unpunctuated=dataset([(t,[' '.join(r.rstrip('.') for r in rows)]) for t,rows in few]))


def run():
    parser=argparse.ArgumentParser()
    parser.add_argument('--case',default='few',choices=['all',*cases()])
    parser.add_argument('--output',type=Path,default=ROOT/'.state/summary-quality.json')
    args=parser.parse_args();model=LlamaTextModel(Settings(root=ROOT),spec=SUMMARY_SPEC,model_env='SUBTITLE_SUMMARY_MODEL')
    database=ROOT/'workspace/data/workspace.sqlite3'
    if database.exists():
        with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True) as db:
            for table,states in (('jobs',"'processing'"),('analysis_runs',"'running'"),('summary_runs',"'running'")):
                if db.execute(f'SELECT count(*) FROM {table} WHERE state IN ({states})').fetchone()[0]:
                    raise SystemExit('운영 추론 실행 중: 평가를 시작하지 않았습니다.')
    outputs=[];original=model.generate
    def observe(*values,**options):
        result=original(*values,**options);outputs.append(result);return result
    model.generate=observe
    report=dict(platform=platform.platform(),model=model.identity,human_quality_assessed=False,runs=[])
    try:
        for name,(snapshot,chapters) in cases().items():
            if args.case not in ('all',name):continue
            before=dict(model.metrics);started=time.monotonic();model.deadline=started+600;output_start=len(outputs)
            row=dict(case=name,chapters=len(chapters),source_segments=len(snapshot.segments))
            def check():
                if time.monotonic()>model.deadline:raise TimeoutError('evaluation deadline')
            try:row.update(status='completed',result=generate(snapshot,model,check,chapters=chapters))
            except Exception as exc:
                code=getattr(exc,'code',type(exc).__name__)
                # Keep fragmentary input failures visible, never count rejection
                # as successful summary quality. Meta leakage is now caught after
                # the bounded 4B retry rather than published as lecture content.
                rejected=name=='noisy' and code in ('SUMMARY_SENTENCE_INVALID','SUMMARY_META_INVALID')
                row.update(status='rejected' if rejected else 'failed',error=str(exc),code=code,
                           summary_quality_pass=False,expected_rejection=rejected)
            row.update(seconds=time.monotonic()-started,metrics={k:v-before.get(k,0) if k in
                ('calls','load_seconds','generation_seconds','prompt_tokens','completion_tokens') else v for k,v in model.metrics.items()})
            row['model_outputs']=outputs[output_start:]
            report['runs'].append(row);args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(name+': '+row['status']+' '+str(round(row['seconds'],3))+'s',flush=True)
    finally:model.close()
    return 0 if all(r['status']=='completed' or r.get('expected_rejection') for r in report['runs']) else 1


if __name__=='__main__':raise SystemExit(run())
