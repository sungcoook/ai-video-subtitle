"""Reproduce instruction selection on synthetic tuning data, not human evaluation."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from run_harrier_benchmark import fixture
from backend.app.analysis_embedding import HarrierEmbedding
from backend.app.analysis_boundaries import BoundarySettings, detect_boundaries
from backend.app.analysis_schema import validate_source

CLEAR=[
 '이번에는 파이썬 함수와 변수의 관계를 배웁니다. 함수의 인수와 반환값을 확인합니다.',
 '리스트 반복문으로 자료를 처리합니다. 파이썬 함수의 오류를 고치고 프로그램을 실행합니다.',
 '김치찌개를 끓이려면 돼지고기와 김치를 볶습니다. 물을 붓고 두부를 넣습니다.',
 '약한 불에서 찌개를 끓이고 국간장으로 간을 맞춥니다. 밥과 함께 그릇에 담습니다.',
 '오늘 축구 경기는 전반전에 공격수가 골을 넣었습니다. 후반전에는 수비 전술을 바꿨습니다.',
 '감독이 선수를 교체하고 경기 종료까지 점수 차이를 지켰습니다. 관중들이 응원합니다.']


def clear_fixture():
    return validate_source(dict(media=dict(job_id='clear',filename='합성.mp4',sha256='0'*64,duration_ms=180000),
        source_revision=0,source_kind='stt_initial',correction_state='not_saved',
        segments=[dict(id=f's{i}',start_ms=i*30000,end_ms=(i+1)*30000,text=t) for i,t in enumerate(CLEAR)],
        recognition_original=[dict(sequence=i+1,start_ms=i*30000,end_ms=(i+1)*30000,text=t) for i,t in enumerate(CLEAR)]))


def run():
    model=HarrierEmbedding(SimpleNamespace(cpu_threads=4));encode=model.encode
    output=dict(scope='synthetic tuning, not held-out or human-labelled',runs=[])
    try:
        for instruction in ('','Instruct: Identify the category of documents\nQuery: ',
                            'Instruct: Retrieve semantically similar text\nQuery: '):
            model.encode=lambda texts,check:encode([instruction+t for t in texts],check)
            for name,source in [('safety',fixture()),('clear',clear_fixture())]:
                chapters,diagnostics=detect_boundaries(source,model,lambda:None,BoundarySettings())
                output['runs'].append(dict(case=name,instruction=instruction,diagnostics=diagnostics,
                    source_segment_counts=[len(c['owned_segment_ids']) for c in chapters]))
    finally:model.close()
    path=ROOT/'.state/harrier-boundary-tuning.json';path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    for row in output['runs']:
        print(row['case'],repr(row['instruction']),row['diagnostics']['selected_unit_offsets'],flush=True)


if __name__=='__main__':run()
