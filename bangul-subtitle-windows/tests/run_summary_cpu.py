"""
run_summary_cpu.py - 고정된 로컬 가중치로 전체 요약을 CPU 에서 돌려 보는 명시적 스모크·성능 측정. 다운로드하지 않는다.

전체 흐름에서의 위치:
  사람이 직접 실행하는 수동 검증 도구다(자동 테스트가 부르지 않는다). 실제 Qwen 요약 가중치가 있어야 한다.
  합성 한국어 입력은 공개 시험 자료이며, 사람이 채점한 품질 벤치마크가 아니다.
  출력에는 사람이 직접 읽어 볼 수 있도록 생성된 문장(model_outputs)을 함께 남긴다.

사례(--case):
  short - 안전 수칙 5문장
  long  - 점검 대상 24개 × 4단계 문장 + short 의 조건 문장 2개(긴 강의 흉내)
  noisy - 같은 주제 문장 4개를 기록 번호만 바꿔 60번씩 반복 + 마무리 문장(반복이 많은 자막 흉내)
처리 순서: 사례마다 600초 마감으로 generate → 지표 증가분·단계·출력 기록 → 사례가 끝날 때마다 보고서 파일을 다시 쓴다.
  목차를 넘기지 않으므로(chapters=None) summary_generation 이 자막 전체를 "영상 전체" 한 목차로 묶어 요약한다.
  목차별 제목·구간 요약을 넣는 앱 경로(Summaries.execute)와 입력 모양이 다르다.
종료 코드: 모든 사례가 completed 면 0, 아니면 1(실행한 사례가 없어도 1).

실행 방법(앱 폴더 bangul-subtitle-windows 에서, 앱이 영상을 처리하지 않을 때):
  .venv/Scripts/python.exe tests/run_summary_cpu.py [--case all] [--threads N] [--output .state/summary-cpu.json]
  필요한 것: SUMMARY_SPEC 의 Qwen GGUF(SUBTITLE_SUMMARY_MODEL 환경 변수로 다른 파일 지정 가능), tools/llama 의 llama-server.
  운영 DB 는 읽지도 쓰지도 않는다. 결과는 --output 의 JSON 보고서 하나다.

명령줄:
  --output PATH   보고서 경로(기본 .state/summary-cpu.json)
  --threads N     CPU 스레드 수(기본: Settings 의 값)
  --case NAME     short | long | noisy | all (기본 all)

의존: backend.app.analysis_model(LlamaTextModel), analysis_model_spec(SUMMARY_SPEC), config(Settings),
      summary_generation(generate, SAMPLING), tests/test_analysis_topics.source(합성 입력 생성)
"""
import argparse
import json
from pathlib import Path
import platform   # 보고서에 운영체제·CPU 정보를 남긴다
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
# 앱 폴더(backend)와 tests 폴더(test_analysis_topics)를 import 경로에 넣는다.
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))

from backend.app.analysis_model import LlamaTextModel
from backend.app.analysis_model_spec import SUMMARY_SPEC
from backend.app.config import Settings
from backend.app.summary_generation import generate, SAMPLING
from test_analysis_topics import source

CASE_SECONDS = 600  # 사례 하나의 마감 시간
DELTA_METRICS = ('calls', 'load_seconds', 'generation_seconds', 'prompt_tokens', 'completion_tokens')  # 증가분으로 기록

SHORT = [
    '작업 전에는 전원을 끄고 장비가 멈췄는지 확인합니다.',
    '전원 차단 확인 전에는 장비 안에 손을 넣으면 안 됩니다.',
    '보호구를 착용하고 두 사람이 함께 장비 상태를 점검합니다.',
    '이상이 발견되면 작업을 중단하고 담당자에게 알립니다.',
    '작업을 마치면 도구 3개를 정리하고 점검 기록을 남깁니다.',
]

REPEATED_TOPICS = [
    '작업 전 준비 단계에서는 장비의 외관과 전원 연결 상태를 살펴봅니다. 보호구가 손상되지 않았는지 확인하고 담당자와 작업 순서를 공유합니다.',
    '점검 단계에서는 안전 덮개와 비상 정지 장치를 확인합니다. 이상이 발견되면 작업을 중단하고 담당자에게 알리며 임의로 다시 시작하지 않습니다.',
    '작업 중에는 주변 사람과 이동 경로를 확인합니다. 작업 장소의 정리 상태를 살피고 도구는 지정된 위치에 놓아 넘어지는 사고를 예방합니다.',
    '마무리 단계에서는 전원을 끄고 도구를 정리합니다. 담당자는 점검 기록을 작성하고 다음 작업자에게 확인 사항을 인계합니다.',
]

SUBJECTS = ['안전 덮개', '전원 연결부', '비상 정지 장치', '보호구', '작업대', '공구함', '이동 통로', '주변 조명',
            '안내 표지', '보관 장소', '점검표', '인계 기록', '출입 구역', '장비 외관', '고정 장치', '작업 공간',
            '정리 상태', '담당자 연락 방법', '작업 순서', '보조 도구', '주변 사람의 위치', '교육 자료', '신고 절차', '기록 보관함']


def noisy_texts():
    """주제 문장 4개를 기록 번호만 바꿔 60번씩 반복하고 마무리 조건 문장을 붙인다."""
    texts = []
    for topic in REPEATED_TOPICS:
        for _ in range(60):
            texts.append(topic + f' 이 확인 항목의 기록 번호는 {len(texts) + 1}번입니다.')
    texts.append('마지막으로 이상 발견 시에는 반드시 작업을 중단하고 담당자의 확인을 받은 뒤 다시 시작해야 합니다.')
    return texts


def long_texts():
    """점검 대상마다 작업 전·점검 중·작업 중·작업 후 문장 4개를 만들고, SHORT 의 조건 문장 2개를 붙인다."""
    texts = []
    for subject in SUBJECTS:
        texts.extend([
            f'작업 전에는 {subject}의 상태를 살펴보고 점검 내용을 담당자와 공유합니다. 작업 준비에 필요한 내용을 확인하고 이상 여부를 기록합니다.',
            f'점검 중에는 {subject}에 관한 확인 순서를 따릅니다. 관련 자료의 설명을 읽고 실제 상태와 다른 부분이 있는지 비교합니다.',
            f'작업 중에는 {subject}에 관한 변경 사항을 확인합니다. 주변 작업자에게 상황을 알리고 필요한 경우 담당자의 도움을 요청합니다.',
            f'작업 후에는 {subject}의 확인 결과를 기록합니다. 다음 작업자에게 필요한 내용을 전달하고 자료를 지정된 위치에 보관합니다.',
        ])
    texts.extend(SHORT[1:2] + SHORT[3:4])
    return texts


def run():
    """명령줄을 읽어 고른 사례를 차례로 요약하고 보고서를 쓴 뒤 종료 코드(0·1)를 돌려준다.

    부작용: llama-server 를 띄우고(끝나면 finally 에서 닫음), 사례마다 --output 보고서를 다시 쓴다.
    model.generate 를 감싸 모든 응답을 model_outputs 로 모은다. LlamaTextModel.generate_summary 도 안에서
    self.generate 를 부르므로 인스턴스 속성으로 바꾼 감싼 함수를 거친다.
    """
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / '.state/summary-cpu.json')
    parser.add_argument('--threads', type=int)
    parser.add_argument('--case', choices=('short', 'long', 'noisy', 'all'), default='all')
    args = parser.parse_args()
    settings = Settings()
    if args.threads:
        settings.cpu_threads = args.threads
    model = LlamaTextModel(settings, spec=SUMMARY_SPEC, model_env='SUBTITLE_SUMMARY_MODEL')

    # 모델 응답을 모두 모아 사람이 읽어 볼 수 있게 보고서에 남긴다.
    observed = []
    actual_generate = model.generate

    def observe(*values, **options):
        result = actual_generate(*values, **options)
        observed.append(result)
        return result

    model.generate = observe

    cases = {'short': SHORT, 'long': long_texts(), 'noisy': noisy_texts()}
    report = dict(platform=platform.platform(), threads=settings.cpu_threads, sampling=SAMPLING,
                  model=model.identity, human_quality_assessed=False, runs=[])
    try:
        for name, texts in cases.items():
            if args.case not in ('all', name):
                continue
            started = time.monotonic()
            deadline = started + CASE_SECONDS
            before = dict(model.metrics)
            phases = []
            first_output = len(observed)

            def check():
                if time.monotonic() > deadline:
                    raise TimeoutError('CPU smoke deadline exceeded')

            def phase(value):
                phases.append(value)
                print(name + ': ' + value, flush=True)

            # 마감은 두 곳에서 지킨다: model.deadline(모델 요청 자체를 끊음), check()(생성 단계 사이 검사).
            model.deadline = deadline
            row = dict(case=name, source_segments=len(texts), source_characters=sum(map(len, texts)))
            try:
                value = generate(source(texts), model, check, phase=phase)
                row.update(status='completed', result=value)
            except Exception as exc:
                row.update(status='failed', error=str(exc), error_code=getattr(exc, 'code', type(exc).__name__))
            row['wall_seconds'] = time.monotonic() - started
            # 누적 지표(DELTA_METRICS)는 사례 시작 전 값을 빼 증가분으로, 나머지(peak_rss_bytes·threads 등)는 현재 값으로.
            row['metrics'] = {
                key: value - before.get(key, 0) if key in DELTA_METRICS else value
                for key, value in model.metrics.items()
            }
            row['phases'] = phases
            report['runs'].append(row)
            row['model_outputs'] = observed[first_output:]
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
            print(name + ': ' + row['status'] + ' ' + str(round(row['wall_seconds'], 3)) + 's', flush=True)
    finally:
        model.close()
    all_completed = report['runs'] and all(row['status'] == 'completed' for row in report['runs'])
    return 0 if all_completed else 1


if __name__ == '__main__':
    sys.exit(run())
