# run_gpu_check.py 머리 설명(주석). 아래 모듈 docstring 은 argparse 의 --help 설명(description)으로 그대로
# 출력되므로 고치지 않고, 보충 설명은 이 주석 블록에 둔다.
#
# 언제·어떻게 실행하나:
#   NVIDIA GPU 가 있는 PC 에서 사람이 직접, 앱 폴더(bangul-subtitle-windows)에서
#   `.venv/Scripts/python.exe tests/run_gpu_check.py --audio <한국어 영상> [--model cohere|turbo]`
#   로 실행한다(README_DEPLOYMENT 의 GPU 확인 절차). 자동 테스트(scripts/test.ps1)는 이 파일을 부르지 않는다.
#   앱이 실제 영상을 처리하는 동안에는 돌리지 않는다(같은 GPU·CPU 를 두고 경합하고 측정값이 흔들린다).
# 필요한 것:
#   앱 .venv, 내려받아 둔 음성 인식 가중치(--model 에 맞는 것: models/cohere 또는 models/turbo)·Harrier·Qwen GGUF, tools/llama 의 llama-server,
#   prepare_gpu.py 가 준비한 CUDA 런타임. 하나라도 없으면 그 엔진 결과에 error 가 남고 나머지는 계속 돈다.
# 결과:
#   .state/gpu-check.json(또는 --output) 보고서. 엔진별 장치·시간·여유 VRAM 과 GPU/CPU 결과 비교가 들어간다.
#   ENGINEERING 5.5·8.4 의 GPU 실측 기록과 README_DEPLOYMENT 의 확인 절차에 근거로 쓴다.
# 주의:
#   compute_device 의 GPU 판정·끄기 상태는 프로세스 전역이다. GPU 실행 도중 실패한 엔진은 compute_device.disable 로
#   꺼지고, 그 이유가 after_gpu_run 에 남는다. 이어서 reset() 으로 모든 엔진을 CPU 로 바꾼 뒤 비교 실행을 한다.
"""
run_gpu_check.py - NVIDIA GPU PC 에서 음성 인식·임베딩·텍스트 모델이 실제로 GPU 로 도는지 확인하고 CPU 와 속도·결과를 비교한다. 다운로드하지 않는다.

전체 흐름에서의 위치:
  사람이 GPU PC 에서 직접 실행하는 수동 검증 도구다(자동 테스트가 부르지 않는다). ENGINEERING 5.5·8.4 의
  "GPU 실측 미실행" 항목을 채우는 근거가 된다. 방울자막 실행.bat 을 한 번 실행해 모델과 GPU 구성 요소를 받은 뒤 쓴다.

처리 순서:
  1. compute_device.detect() 결과(GPU 이름·VRAM·드라이버, 엔진별 GPU 여부와 CPU 인 이유)를 기록한다.
  2. 엔진마다 앱과 같은 코드(Worker.load_model, HarrierEmbedding, LlamaTextModel)로 한 번 실행한다.
  3. compute_device.reset() 으로 전부 CPU 로 돌린 뒤 같은 입력을 다시 실행해 시간·결과를 비교한다.
  보고서: 엔진별 실제 장치, 로딩·실행 시간(초), 실행 직후 여유 VRAM(MiB), 결과 비교(글 일치·코사인 유사도).
종료 코드: detect 가 GPU 로 정한 엔진이 모두 실제로 GPU 에서 끝났으면 0, 하나라도 CPU 로 넘어갔으면 1.

명령줄:
  --audio PATH    비교에 쓸 한국어 음성·영상 파일(없으면 무음 3초로 로딩·실행만 확인한다. 글 비교는 의미가 없다)
  --model NAME    cohere | turbo (기본 cohere. 음성 인식 결과는 보고서의 cohere 또는 whisper 항목)
  --output PATH   보고서 경로(기본 .state/gpu-check.json)

의존: backend.app.compute_device, worker(Worker), analysis_embedding(HarrierEmbedding), analysis_model(LlamaTextModel)
"""
import argparse
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app import compute_device  # noqa: E402
from backend.app.analysis_embedding import HarrierEmbedding  # noqa: E402
from backend.app.analysis_model import LlamaTextModel  # noqa: E402
from backend.app.config import Settings  # noqa: E402
from backend.app.worker import Worker  # noqa: E402

SILENCE_SECONDS = 3      # --audio 가 없을 때 넣는 무음 길이(초). 로딩·실행 경로만 확인한다
SAMPLE_RATE = 16000      # faster-whisper 가 받는 numpy 오디오의 표본 빈도(Hz)
# 임베딩·텍스트 모델에 넣는 고정 입력. GPU 실행과 CPU 실행이 같은 입력을 받아야 결과를 비교할 수 있다.
TEXTS = ['작업 전에는 전원을 끄고 장비가 멈췄는지 확인합니다.',
         '보호구를 착용하고 두 사람이 함께 장비 상태를 점검합니다.',
         '오늘 강의에서는 마케팅의 정의와 시장 세분화를 다룹니다.',
         '이상이 발견되면 작업을 중단하고 담당자에게 알립니다.']
PROMPT = '다음 자막을 한 문장으로 요약한다.\n' + ' '.join(TEXTS)
SCHEMA = {'type': 'object', 'properties': {'summary': {'type': 'string'}},
          'required': ['summary'], 'additionalProperties': False}


def free_vram():
    """지금 첫 번째 NVIDIA GPU 의 여유 VRAM(MiB). GPU 가 없거나 nvidia-smi 를 못 읽으면 None."""
    info = compute_device.gpu_info()
    return info['free_mib'] if info else None


def run_whisper(settings, name, audio):
    """앱과 같은 Worker.load_model 로 음성 인식 모델을 올려 audio 를 한국어로 인식하고 보고서 dict 를 돌려준다.

    입력: name - cohere|turbo, audio - 파일 경로(str) 또는 16kHz float32 numpy 배열
    출력: device('cuda'·'cpu')·load_seconds·run_seconds·free_vram_mib·text
    왜 Worker 를 쓰나: GPU 시험 인식·CPU 폴백 규칙까지 앱과 똑같이 거쳐야 실제 장치를 확인할 수 있다.
    Store 는 쓰지 않으므로 None 을 넘긴다. 끝나면 _drop_speech_model 로 모델을 내려 다음 엔진에 메모리를 비운다.
    """
    if isinstance(audio, str):
        # CohereASR.transcribe 는 16kHz 배열만 받는다. 두 모델이 같은 입력을 쓰게 여기서 한 번 디코딩한다.
        from faster_whisper.audio import decode_audio
        audio = decode_audio(audio)
    worker = Worker(None, settings)
    began = time.perf_counter()
    model = worker.load_model(name)
    loaded = time.perf_counter()
    segments, _ = model.transcribe(audio, language='ko', beam_size=5, vad_filter=True)
    text = ' '.join(segment.text.strip() for segment in segments)
    report = dict(device=worker.model_device, load_seconds=loaded - began, run_seconds=time.perf_counter() - loaded,
                  free_vram_mib=free_vram(), text=text)
    worker._drop_speech_model()
    return report


def run_embedding(settings):
    """Harrier 임베딩을 올려 TEXTS 를 벡터로 만들고 보고서 dict(device·시간·VRAM·vectors)를 돌려준다.

    vectors 는 GPU/CPU 코사인 비교에만 쓰고 main 이 보고서에서 뺀다. check 인자는 취소 검사가 없으므로 빈 함수다.
    """
    embedding = HarrierEmbedding(settings)
    began = time.perf_counter()
    embedding.start(lambda: None)
    loaded = time.perf_counter()
    vectors = embedding.encode(TEXTS, lambda: None)
    report = dict(device=embedding.device, load_seconds=loaded - began, run_seconds=time.perf_counter() - loaded,
                  free_vram_mib=free_vram(), vectors=vectors)
    embedding.close()
    return report


def run_llama(settings):
    """llama-server(Qwen GGUF)를 띄워 PROMPT 를 SCHEMA 형식으로 한 번 생성하고 보고서 dict 를 돌려준다.

    출력: device·load_seconds·run_seconds·free_vram_mib·completion_tokens·text(summary 값)
    부작용: llama-server 자식 프로세스를 띄우고, 성공·실패와 상관없이 finally 에서 닫는다.
    """
    model = LlamaTextModel(settings)
    try:
        began = time.perf_counter()
        model.start(lambda: None)
        loaded = time.perf_counter()
        result = model.generate(PROMPT, SCHEMA, lambda: None)
        return dict(device=model.device, load_seconds=loaded - began, run_seconds=time.perf_counter() - loaded,
                    free_vram_mib=free_vram(), completion_tokens=model.metrics['completion_tokens'],
                    text=result.get('summary'))
    finally:
        model.close()


def run_all(settings, name, audio):
    """음성 인식(--model 하나)·임베딩·텍스트 모델을 차례로 실행한다. 한 엔진이 실패해도 나머지는 실행하고 오류를 보고서에 남긴다."""
    report = {}
    for engine, run in ((speech_engine(name), lambda: run_whisper(settings, name, audio)),
                        ('embedding', lambda: run_embedding(settings)), ('llama', lambda: run_llama(settings))):
        try:
            report[engine] = run()
        except Exception as exc:
            report[engine] = dict(error=f'{type(exc).__name__}: {exc}')
        print(f'  {engine}: ' + json.dumps({key: value for key, value in report[engine].items() if key != 'vectors'},
                                           ensure_ascii=False), flush=True)
    return report


def speech_engine(name):
    """모델 id 의 compute_device 엔진 이름(cohere → 'cohere', turbo → 'whisper'). 보고서 항목 이름으로도 쓴다."""
    return 'cohere' if name == 'cohere' else 'whisper'


def cosine_minimum(first, second):
    """같은 문장끼리의 코사인 유사도 중 최솟값(벡터는 이미 L2 정규화되어 있어 내적이 곧 유사도다)."""
    return min(sum(a * b for a, b in zip(left, right)) for left, right in zip(first, second))


def main(argv=None):
    """탐지 → GPU 실행 → CPU 로 되돌려 같은 입력 재실행 → 비교·판정 → 보고서 저장. 종료 코드를 돌려준다.

    입력: argv - 명령줄 인자 목록(None 이면 sys.argv). 출력: 0(GPU 예정 엔진이 모두 cuda 로 끝남) 또는 1.
    부작용: --output 경로(기본 .state/gpu-check.json)에 보고서를 쓰고, compute_device 전역 상태를 CPU 로 바꾼다.
    """
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--audio')
    parser.add_argument('--model', default='cohere', choices=('cohere', 'turbo'))
    parser.add_argument('--output', default=str(ROOT / '.state/gpu-check.json'))
    args = parser.parse_args(argv)
    settings = Settings()
    audio = args.audio
    if audio is None:
        import numpy
        audio = numpy.zeros(SILENCE_SECONDS * SAMPLE_RATE, dtype=numpy.float32)

    planned = compute_device.detect()
    print('탐지 결과: ' + json.dumps(planned, ensure_ascii=False), flush=True)
    print('GPU 실행:', flush=True)
    gpu = run_all(settings, args.model, audio)
    after = compute_device.state()
    compute_device.reset('비교용 CPU 실행')
    print('CPU 실행:', flush=True)
    cpu = run_all(settings, args.model, audio)

    comparison = {}
    speech = speech_engine(args.model)
    if 'text' in gpu[speech] and 'text' in cpu[speech]:
        comparison[speech + '_text_equal'] = gpu[speech]['text'] == cpu[speech]['text']
    if 'vectors' in gpu['embedding'] and 'vectors' in cpu['embedding']:
        comparison['embedding_cosine_min'] = cosine_minimum(gpu['embedding'].pop('vectors'), cpu['embedding'].pop('vectors'))
    if 'text' in gpu['llama'] and 'text' in cpu['llama']:
        comparison['llama_text_equal'] = gpu['llama']['text'] == cpu['llama']['text']
    for report in (gpu, cpu):
        report['embedding'].pop('vectors', None)
    # detect 가 GPU 로 정한 엔진이 실제로도 GPU 에서 끝났는가(도중에 CPU 로 넘어가면 after 에 이유가 남는다).
    # 음성 인식은 --model 로 고른 엔진 하나만 돌리므로 돌리지 않은 엔진(cohere 또는 whisper)은 판정에서 뺀다.
    passed = all(gpu[engine].get('device') == 'cuda' for engine, item in planned['engines'].items()
                 if item['device'] == 'cuda' and engine in gpu)
    report = dict(planned=planned, after_gpu_run=after, gpu=gpu, cpu=cpu, comparison=comparison,
                  model=args.model, audio=args.audio, passed=passed)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    print('비교: ' + json.dumps(comparison, ensure_ascii=False), flush=True)
    print(f'보고서: {output}  판정: {"통과" if passed else "GPU 로 끝나지 않은 엔진이 있음"}', flush=True)
    return 0 if passed else 1


if __name__ == '__main__':
    sys.exit(main())
