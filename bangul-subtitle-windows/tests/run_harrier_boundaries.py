"""Reproduce instruction selection on synthetic tuning data, not human evaluation."""
import json
import os
from pathlib import Path
import sys
import time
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
 '함수 이름과 매개변수를 정하고 필요한 값을 전달해 계산한 결과를 반환하는 연습을 합니다.',
 '리스트에 저장된 숫자를 반복문으로 더하고 조건문을 사용해 짝수만 골라 출력합니다.',
 '잘못된 들여쓰기와 변수 이름 오류를 찾아 수정한 뒤 예제 프로그램이 정상 실행되는지 확인합니다.',
 '간단한 파일 처리 함수를 작성하고 입력값에 따라 결과가 달라지는 과정을 차례로 살펴봅니다.',
 '김치찌개를 끓이려면 돼지고기와 김치를 볶습니다. 물을 붓고 두부를 넣습니다.',
 '약한 불에서 찌개를 끓이고 국간장으로 간을 맞춥니다. 밥과 함께 그릇에 담습니다.',
 '김치찌개에는 잘 익은 김치와 돼지고기, 양파를 준비하고 재료를 먹기 좋은 크기로 썹니다.',
 '냄비를 달군 뒤 고기와 김치를 볶아 향을 내고, 재료가 눌어붙지 않도록 중간에 저어 줍니다.',
 '물을 붓고 끓기 시작하면 두부와 대파를 넣어 익히며, 불 세기를 낮춰 국물이 졸아들지 않게 합니다.',
 '마지막으로 국간장과 소금으로 간을 맞추고, 기호에 따라 고춧가루를 더해 밥상에 냅니다.',
 '오늘 축구 경기는 전반전에 공격수가 골을 넣었습니다. 후반전에는 수비 전술을 바꿨습니다.',
 '감독이 선수를 교체하고 경기 종료까지 점수 차이를 지켰습니다. 관중들이 응원합니다.',
 '축구 경기의 전술을 이해하려면 양 팀의 포메이션과 선수들이 맡은 위치부터 살펴봐야 합니다.',
 '미드필더가 공을 전방으로 연결하고 공격수는 수비 뒤 공간으로 침투해 득점 기회를 만듭니다.',
 '상대 팀이 압박을 높이면 수비수들은 짧은 패스 대신 측면 공간을 활용해 공격을 전개합니다.',
 '경기 막판에는 교체 선수와 체력 관리가 중요해지고, 종료 휘슬까지 수비 간격을 유지해야 합니다.']


def clear_fixture():
    return validate_source(dict(media=dict(job_id='clear',filename='합성.mp4',sha256='0'*64,duration_ms=len(CLEAR)*30000),
        source_revision=0,source_kind='stt_initial',correction_state='not_saved',
        segments=[dict(id=f's{i}',start_ms=i*30000,end_ms=(i+1)*30000,text=t) for i,t in enumerate(CLEAR)],
        recognition_original=[dict(sequence=i+1,start_ms=i*30000,end_ms=(i+1)*30000,text=t) for i,t in enumerate(CLEAR)]))


def run():
    model=HarrierEmbedding(SimpleNamespace(cpu_threads=4));encode=model.encode
    tuning_settings=BoundarySettings(min_chapter_chars=100,min_chapter_ms=0)
    output=dict(scope='synthetic tuning, not held-out or human-labelled',
        settings=tuning_settings.__dict__,runs=[])
    try:
        for instruction in ('','Instruct: Identify the category of documents\nQuery: ',
                            'Instruct: Retrieve semantically similar text\nQuery: '):
            model.encode=lambda texts,check:encode([instruction+t for t in texts],check)
            for name,source in [('safety',fixture()),('clear',clear_fixture())]:
                before_metrics=dict(model.metrics)
                began=time.perf_counter()
                chapters,diagnostics=detect_boundaries(source,model,lambda:None,tuning_settings)
                elapsed=time.perf_counter()-began
                diagnostics['boundary_wall_seconds']=elapsed
                diagnostics['embedding_metric_delta']={key:value-before_metrics.get(key,0)
                    for key,value in model.metrics.items()}
                output['runs'].append(dict(case=name,instruction=instruction,diagnostics=diagnostics,
                    source_segment_counts=[len(c['owned_segment_ids']) for c in chapters]))
    finally:model.close()
    path=Path(os.getenv('HARRIER_BOUNDARY_REPORT_PATH',str(ROOT/'.state/harrier-boundary-tuning.json')))
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf-8')
    for row in output['runs']:
        print(row['case'],repr(row['instruction']),row['diagnostics']['selected_unit_offsets'],flush=True)


if __name__=='__main__':run()
