"""Explicit CPU smoke/performance run using pinned local weights, no downloads.

Synthetic Korean inputs are public test material. This is not a human-rated
quality benchmark. The output contains generated text for manual inspection.
"""
import argparse
import json
from pathlib import Path
import platform
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT/'tests'))

from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import SUMMARY_SPEC
from backend.app.config import Settings
from backend.app.summary_generation import generate, SAMPLING
from test_analysis_topics import source


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT/'.state/summary-cpu.json')
    parser.add_argument('--threads', type=int)
    parser.add_argument('--case', choices=('short','long','noisy','all'), default='all')
    args = parser.parse_args()
    settings = Settings()
    if args.threads: settings.cpu_threads = args.threads
    model = LlamaTextModel(settings,spec=SUMMARY_SPEC,model_env='SUBTITLE_SUMMARY_MODEL')
    observed = []
    actual_generate = model.generate
    def observe(*values, **options):
        result = actual_generate(*values, **options); observed.append(result); return result
    model.generate = observe
    short = [
        '작업 전에는 전원을 끄고 장비가 멈췄는지 확인합니다.',
        '전원 차단 확인 전에는 장비 안에 손을 넣으면 안 됩니다.',
        '보호구를 착용하고 두 사람이 함께 장비 상태를 점검합니다.',
        '이상이 발견되면 작업을 중단하고 담당자에게 알립니다.',
        '작업을 마치면 도구 3개를 정리하고 점검 기록을 남깁니다.',
    ]
    long = []
    for topic in [
        '작업 전 준비 단계에서는 장비의 외관과 전원 연결 상태를 살펴봅니다. 보호구가 손상되지 않았는지 확인하고 담당자와 작업 순서를 공유합니다.',
        '점검 단계에서는 안전 덮개와 비상 정지 장치를 확인합니다. 이상이 발견되면 작업을 중단하고 담당자에게 알리며 임의로 다시 시작하지 않습니다.',
        '작업 중에는 주변 사람과 이동 경로를 확인합니다. 작업 장소의 정리 상태를 살피고 도구는 지정된 위치에 놓아 넘어지는 사고를 예방합니다.',
        '마무리 단계에서는 전원을 끄고 도구를 정리합니다. 담당자는 점검 기록을 작성하고 다음 작업자에게 확인 사항을 인계합니다.',
    ]:
        for _ in range(60):
            long.append(topic+f' 이 확인 항목의 기록 번호는 {len(long)+1}번입니다.')
    long.append('마지막으로 이상 발견 시에는 반드시 작업을 중단하고 담당자의 확인을 받은 뒤 다시 시작해야 합니다.')
    noisy = long
    subjects = ['안전 덮개','전원 연결부','비상 정지 장치','보호구','작업대','공구함','이동 통로','주변 조명',
                '안내 표지','보관 장소','점검표','인계 기록','출입 구역','장비 외관','고정 장치','작업 공간',
                '정리 상태','담당자 연락 방법','작업 순서','보조 도구','주변 사람의 위치','교육 자료','신고 절차','기록 보관함']
    long = []
    for subject in subjects:
        long.extend([
            f'작업 전에는 {subject}의 상태를 살펴보고 점검 내용을 담당자와 공유합니다. 작업 준비에 필요한 내용을 확인하고 이상 여부를 기록합니다.',
            f'점검 중에는 {subject}에 관한 확인 순서를 따릅니다. 관련 자료의 설명을 읽고 실제 상태와 다른 부분이 있는지 비교합니다.',
            f'작업 중에는 {subject}에 관한 변경 사항을 확인합니다. 주변 작업자에게 상황을 알리고 필요한 경우 담당자의 도움을 요청합니다.',
            f'작업 후에는 {subject}의 확인 결과를 기록합니다. 다음 작업자에게 필요한 내용을 전달하고 자료를 지정된 위치에 보관합니다.',
        ])
    long.extend(short[1:2]+short[3:4])
    cases = {'short':short, 'long':long, 'noisy':noisy}
    report = dict(platform=platform.platform(), threads=settings.cpu_threads, sampling=SAMPLING,
                  model=model.identity, human_quality_assessed=False, runs=[])
    try:
        for name, texts in cases.items():
            if args.case not in ('all',name): continue
            started=time.monotonic(); deadline=started+600
            before=dict(model.metrics); phases=[]
            first_output=len(observed)
            def check():
                if time.monotonic()>deadline: raise TimeoutError('CPU smoke deadline exceeded')
            def phase(value):
                phases.append(value); print(name+': '+value, flush=True)
            model.deadline=deadline
            row=dict(case=name,source_segments=len(texts),source_characters=sum(map(len,texts)))
            try:
                value=generate(source(texts),model,check,phase=phase)
                row.update(status='completed',result=value)
            except Exception as exc:
                row.update(status='failed',error=str(exc),error_code=getattr(exc,'code',type(exc).__name__))
            row['wall_seconds']=time.monotonic()-started
            row['metrics']={key:value-before.get(key,0) if key in ('calls','load_seconds','generation_seconds','prompt_tokens','completion_tokens') else value
                            for key,value in model.metrics.items()}
            row['phases']=phases; report['runs'].append(row)
            row['model_outputs']=observed[first_output:]
            args.output.parent.mkdir(parents=True,exist_ok=True)
            args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            print(name+': '+row['status']+' '+str(round(row['wall_seconds'],3))+'s',flush=True)
    finally: model.close()
    return 0 if report['runs'] and all(r['status']=='completed' for r in report['runs']) else 1


if __name__=='__main__': sys.exit(run())
