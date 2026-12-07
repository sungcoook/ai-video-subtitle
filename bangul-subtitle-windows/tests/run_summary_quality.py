"""
run_summary_quality.py - 공개 합성 강의로 로컬 CPU 전체 요약을 평가하는 명시적 도구. 운영 DB 에는 쓰지 않는다.

전체 흐름에서의 위치:
  사람이 직접 실행하는 수동 검증 도구다. 실제 Qwen 요약 가중치가 있어야 한다.
  dataset·cases 는 test_summary_titles·run_summary_integration 이 import 하므로 이름과 사례 내용을 바꾸면 안 된다.
  (2026-12 코드 기준 바로잡음: 두 파일은 이미 삭제되어 지금 이 파일을 import 하는 곳은 없다. 사례 내용은
   과거 보고서와 비교할 수 있게 그대로 둔다.)

실행 방법(앱 폴더 bangul-subtitle-windows 에서, 앱이 영상을 처리하지 않을 때):
  .venv/Scripts/python.exe tests/run_summary_quality.py --case all [--output .state/summary-quality.json]
  필요한 것: SUMMARY_SPEC 의 Qwen GGUF(SUBTITLE_SUMMARY_MODEL 로 다른 파일 지정 가능), tools/llama 의 llama-server.
  운영 DB 는 읽기 전용으로 상태만 확인한다. 결과는 --output 의 JSON 보고서 하나이며 품질 판정은 사람이 읽고 한다.

사례(cases):
  few          - 목차 3개 × 문장 3개(자료 준비·표 정리·결과 확인과 공유)
  many         - 목차 12개 × 문장 1개
  unequal      - 아주 긴 목차 하나(few 전체 × 5) + 한 문장 목차
  repeated     - few 의 각 목차 문장을 8번 반복
  noisy        - 문장부호 없이 이어진 받아쓰기 조각
  long         - few 문장에 항목 번호를 붙여 목차마다 60문장
  over_context - 같은 방식으로 목차마다 120문장(문맥 초과)
  unpunctuated - 목차마다 마침표를 뺀 한 줄
처리 순서:
  1. 운영 DB(workspace/data/workspace.sqlite3)를 읽기 전용으로 열어 추론이 돌고 있으면 시작하지 않는다.
  2. 사례마다 600초 마감으로 generate → 결과·지표 증가분·모델 출력 기록 → 보고서 파일을 다시 쓴다.
  3. noisy 사례가 문장·메타 검증으로 거부되면 '예상된 거부(rejected)'로 남기되 품질 합격으로 세지 않는다.
     (지금 코드 기준: summary_generation 에는 그 거부 코드(SUMMARY_SENTENCE_INVALID·SUMMARY_META_INVALID)가 없다.
      내용 검사로 거부하지 않으므로 noisy 도 completed 이거나 다른 이유의 failed 가 된다.)
종료 코드: 모든 사례가 completed 이거나 예상된 거부면 0, 아니면 1.

명령줄:
  --case NAME    all 또는 위 사례 이름(기본 few)
  --output PATH  보고서 경로(기본 .state/summary-quality.json)

의존: backend.app.analysis_model(LlamaTextModel), analysis_model_spec(SUMMARY_SPEC), config(Settings),
      summary_generation(generate), tests/test_analysis_topics.source(합성 입력 생성)
"""
import argparse
import json
from pathlib import Path
import platform   # 보고서에 운영체제·CPU 정보를 남긴다
import sqlite3    # 운영 DB 를 읽기 전용으로 열어 처리 중인 작업이 있는지 본다
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
# 앱 폴더(backend)와 tests 폴더(test_analysis_topics)를 import 경로에 넣는다.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import SUMMARY_SPEC
from backend.app.config import Settings
from backend.app.summary_generation import generate
from test_analysis_topics import source

CASE_SECONDS = 600  # 사례 하나의 마감 시간
DELTA_METRICS = ('calls', 'load_seconds', 'generation_seconds', 'prompt_tokens', 'completion_tokens')  # 증가분으로 기록
# 운영 추론이 돌고 있는지 확인할 (테이블, 실행 중 상태). 값은 SQL IN (...) 에 그대로 들어가는 따옴표 문자열이다.
# question_runs(문제 생성)는 목록에 없어 문제 생성 중에는 막지 못한다.
ACTIVE_STATES = (('jobs', "'processing'"), ('analysis_runs', "'running'"), ('summary_runs', "'running'"))


# ---------------------------------------------------------------------------
# 합성 사례
# ---------------------------------------------------------------------------

def dataset(groups):
    """[(목차 제목, [문장, ...]), ...] 를 (검증된 입력, 목차 목록) 으로 만든다. 목차는 문장들을 순서대로 소유한다.

    목차 dict 는 저장된 목차 결과와 같은 키(id·title·subtitle·summary·owned_segment_ids·start_ms·end_ms)를 갖고,
    구간 요약(summary)은 그 목차의 첫 문장으로 대신한다. 호출: cases
    """
    texts = [text for _, rows in groups for text in rows]
    snapshot = source(texts)
    chapters = []
    offset = 0
    for index, (title, rows) in enumerate(groups, 1):
        owned = snapshot.segments[offset:offset + len(rows)]
        offset += len(rows)
        chapters.append(dict(id=f'chapter-{index:03}', title=title, subtitle=[], summary=rows[0],
                             owned_segment_ids=[row.id for row in owned],
                             start_ms=owned[0].start_ms, end_ms=owned[-1].end_ms))
    return snapshot, chapters


def numbered(rows, count):
    """문장마다 '자료 항목 i번' 꼬리를 붙여 count 번 반복한다(i 바깥, 문장 안쪽 순서)."""
    return [row + f' 이 내용은 자료 항목 {i}번에도 적용합니다.' for i in range(count) for row in rows]


def cases():
    """이름 → (입력, 목차) 사례 표."""
    few = [
        ('자료 준비', ['자료는 출처에 따라 분류합니다.', '원본 파일은 별도로 보관합니다.', '파일 이름에 자료의 주제를 기록합니다.']),
        ('표 정리', ['열 이름이 뜻하는 항목을 확인합니다.', '빈 값이 있는 항목을 찾습니다.', '같은 내용이 반복된 행을 확인합니다.']),
        ('결과 확인과 공유', ['비교 대상의 단위가 같은지 확인합니다.', '수정한 부분은 기록으로 남깁니다.', '공유 대상에 맞게 접근 권한을 설정합니다.']),
    ]
    subjects = [
        ('자료 출처', '자료가 어디에서 왔는지 확인하고 출처를 기록합니다.'),
        ('파일 이름', '파일 이름으로 자료의 주제를 구분합니다.'),
        ('원본 보관', '수정하기 전 원본 파일을 따로 보관합니다.'),
        ('열 이름', '각 열이 어떤 항목을 뜻하는지 확인합니다.'),
        ('빈 값', '내용이 빠진 항목이 있는지 확인합니다.'),
        ('중복 행', '같은 내용이 반복되는 행을 찾아 구분합니다.'),
        ('단위 통일', '비교할 값의 단위를 맞춥니다.'),
        ('그래프 축', '가로축과 세로축이 뜻하는 항목을 읽습니다.'),
        ('범례', '범례로 그래프의 표시 대상을 구분합니다.'),
        ('결과 비교', '같은 기준을 적용한 결과를 비교합니다.'),
        ('수정 이력', '무엇을 바꾸었는지 기록합니다.'),
        ('공유 권한', '파일을 볼 사람에게 맞게 접근 권한을 설정합니다.'),
    ]
    all_few_rows = sum([rows for _, rows in few], [])
    return dict(
        few=dataset(few),
        many=dataset([(title, [text]) for title, text in subjects]),
        unequal=dataset([('자료 검수', all_few_rows * 5), ('원본 보관', ['원본 파일은 수정본과 분리해서 보관합니다.'])]),
        repeated=dataset([(title, rows * 8) for title, rows in few]),
        noisy=dataset([
            ('자료 검수', ['강의 주제 자료 검수 자료 항목 누락 있는지 확인 표의 열 이름 서로 맞춰 비교']),
            ('결과 보관', ['원본 파일 따로 보관 수정한 부분 기록 결과 공유 전에 접근 권한 확인']),
        ]),
        long=dataset([(title, numbered(rows, 20)) for title, rows in few]),
        over_context=dataset([(title, numbered(rows, 40)) for title, rows in few]),
        unpunctuated=dataset([(title, [' '.join(row.rstrip('.') for row in rows)]) for title, rows in few]),
    )


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

def refuse_if_operational_inference(database):
    """운영 DB 에 처리 중인 작업이 있으면 SystemExit 로 멈춘다(CPU·모델 경합 방지). DB 가 없으면 통과."""
    if not database.exists():
        return
    with sqlite3.connect(database.as_uri() + '?mode=ro', uri=True) as db:
        for table, states in ACTIVE_STATES:
            if db.execute(f'SELECT count(*) FROM {table} WHERE state IN ({states})').fetchone()[0]:
                raise SystemExit('운영 추론 실행 중: 평가를 시작하지 않았습니다.')


def run():
    """명령줄을 읽어 고른 사례를 목차와 함께 요약하고 보고서를 쓴 뒤 종료 코드(0·1)를 돌려준다.

    부작용: 운영 추론 중이면 SystemExit 로 멈춘다. llama-server 를 띄우고 finally 에서 닫는다.
    사례마다 --output 보고서를 다시 써서 중간에 멈춰도 끝난 사례 결과는 남는다.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument('--case', default='few', choices=['all', *cases()])
    parser.add_argument('--output', type=Path, default=ROOT / '.state/summary-quality.json')
    args = parser.parse_args()
    model = LlamaTextModel(Settings(root=ROOT), spec=SUMMARY_SPEC, model_env='SUBTITLE_SUMMARY_MODEL')
    refuse_if_operational_inference(ROOT / 'workspace/data/workspace.sqlite3')

    # 모델 응답을 모두 모아 사람이 읽어 볼 수 있게 보고서에 남긴다.
    outputs = []
    original = model.generate

    def observe(*values, **options):
        result = original(*values, **options)
        outputs.append(result)
        return result

    model.generate = observe
    report = dict(platform=platform.platform(), model=model.identity, human_quality_assessed=False, runs=[])
    try:
        for name, (snapshot, chapters) in cases().items():
            if args.case not in ('all', name):
                continue
            before = dict(model.metrics)
            started = time.monotonic()
            model.deadline = started + CASE_SECONDS
            output_start = len(outputs)
            row = dict(case=name, chapters=len(chapters), source_segments=len(snapshot.segments))

            def check():
                if time.monotonic() > model.deadline:
                    raise TimeoutError('evaluation deadline')

            try:
                row.update(status='completed', result=generate(snapshot, model, check, chapters=chapters))
            except Exception as exc:
                code = getattr(exc, 'code', type(exc).__name__)
                # 조각난 입력의 실패는 보이게 남기되, 거부를 요약 품질 합격으로 세지 않는다.
                # 메타 문구 누출은 4B 제한 재시도 뒤에 잡혀 강의 내용으로 게시되지 않는다.
                # (지금 summary_generation 은 두 코드를 내지 않아 rejected 는 실제로 나오지 않는다. 머리 설명 3번 참고.)
                rejected = name == 'noisy' and code in ('SUMMARY_SENTENCE_INVALID', 'SUMMARY_META_INVALID')
                row.update(status='rejected' if rejected else 'failed', error=str(exc), code=code,
                           summary_quality_pass=False, expected_rejection=rejected)
            row.update(seconds=time.monotonic() - started, metrics={
                key: value - before.get(key, 0) if key in DELTA_METRICS else value
                for key, value in model.metrics.items()
            })
            row['model_outputs'] = outputs[output_start:]
            report['runs'].append(row)
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(name + ': ' + row['status'] + ' ' + str(round(row['seconds'], 3)) + 's', flush=True)
    finally:
        model.close()
    passed = all(row['status'] == 'completed' or row.get('expected_rejection') for row in report['runs'])
    return 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(run())
