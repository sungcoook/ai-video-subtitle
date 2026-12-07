"""
run_pipeline_timing.py - 운영 DB 의 완료 영상 하나로 실제 목차 → 전체 요약을 다시 만들며 단계·호출별 시간을 재는 측정 하네스.

전체 흐름에서의 위치:
  사람이 직접 실행하는 수동 측정 도구다(자동 테스트가 부르지 않는다). 처리 시간 단축 실험(docs/SPEED_ROADMAP_20261103)의
  기준선·변형 비교에 쓴다. 실제 Harrier·Qwen 가중치와 llama-server 가 있어야 한다.

원칙:
  - 운영 DB 는 읽기 전용으로 열어 sqlite backup 으로 임시 폴더에 복사한다(WAL 에만 있는 최신 내용도 포함). 모든 쓰기는 사본에 간다.
  - 제품 코드는 바꾸지 않는다. 변형은 이 하네스가 호출 시점에 갈아 끼운다.
    --server-args: llama-server 명령의 스레드 인자(-t/-tb)만 바꾼다(M1).
    --seed: 모델 프로필의 seed 만 바꾼다(자연 변동 측정용).
    --layout: PLAN·LABEL 메시지 구성만 바꾼다(M2, 아래 LAYOUTS). 프롬프트 지시문 문구는 원문을 그대로 쓴다.
    --ecoqos-off: 띄운 llama-server 에만 Windows 전력 제한(EcoQoS)을 끈다(M3). 시스템 전원 설정은 건드리지 않는다.
  - 보고서에는 생성된 목차·요약이 들어가므로 저장소 밖(세션 스크래치 등)에 쓴다. 저장소 안이면 거부한다.

처리 순서:
  1. 대상 작업의 목차·요약 기록을 사본에서 지운다 → 2. Analyses.request/execute(Harrier → Qwen 목차) →
  3. Summaries.request/execute(전체 요약) → 4. 호출마다 llama-server timings, 단계 벽시계 시간, peak RSS, 결과를 보고서에 쓴다.
  종료 코드: 목차·요약이 둘 다 completed 면 0, 아니면 1. 목차 단계에서 예외가 나면 보고서를 쓴 뒤 예외로 끝난다.

실행 방법(앱 폴더 bangul-subtitle-windows 에서, 앱이 영상을 처리하지 않을 때):
  .venv/Scripts/python.exe tests/run_pipeline_timing.py --job <작업 ID> --output <저장소 밖 경로>.json [변형 인자]
  필요한 것: workspace/data/workspace.sqlite3(STT 가 끝난 작업이 있는 운영 DB), Harrier·Qwen 가중치, tools/llama 의
  llama-server. 문제 생성(question_runs)은 돌리지 않는다. 임시 사본 폴더(bangul-timing-*)는 지우지 않고 보고서의 temp 에 남긴다.
  결과는 docs/SPEED_* 실험 기록의 근거로 쓴다.

명령줄:
  --job ID            운영 DB 작업 ID (필수)
  --output PATH       보고서 JSON 경로 (필수, 저장소 밖)
  --variant NAME      보고서에 남길 변형 이름 (기본 base)
  --server-args ARGS  llama-server 의 -t/-tb 자리에 넣을 인자 (예 "-t 8 -C 0xFF -tb 16 -Cb 0xFFFF". 없으면 앱과 같다)
  --seed N            Qwen seed (기본: 모델 프로필 값 42)
  --layout NAME       single(기본, 앱과 같음) | shared-range | shared-edges
  --ecoqos-off        llama-server 프로세스의 EcoQoS 를 끈다(Windows 전용)

의존: backend.app.analysis_service(Analyses), summary_service(Summaries), analysis_model(LlamaTextModel), store(Store),
      analysis_anchor(_Caller·PLAN_PROMPT·LABEL_PROMPT), config(Settings)
"""
import argparse
import dataclasses   # 모델 프로필(frozen dataclass)의 seed 만 바꾼 사본을 만든다
import json
import os
from pathlib import Path
import shlex         # --server-args 문자열을 명령 인자 목록으로 나눈다
import sqlite3       # 운영 DB 를 읽기 전용으로 열어 backup 으로 복사한다
import subprocess
import sys
import tempfile
import threading     # _Worker.stop_event(서비스가 종료 신호로 확인한다)
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))   # 앱 폴더를 넣어 backend 패키지를 찾게 한다

from backend.app import analysis_anchor, analysis_model
from backend.app.analysis_model import LlamaTextModel, TITLE_SYSTEM_PROMPT
from backend.app.analysis_service import Analyses
from backend.app.config import Settings
from backend.app.store import Store
from backend.app.summary_service import Summaries

THREAD_FLAGS = ('-t', '-tb')   # 앱이 llama-server 에 넘기는 스레드 인자(값 하나씩)

# M2 메시지 구성. 청크 압축 전사를 앞 사용자 턴에 두면 llama-server 가 그 턴 끝에 체크포인트를 만들어
# 같은 청크의 다음 요청(PLAN → 그 청크 구간들의 LABEL)이 전사 입력 처리를 다시 하지 않는다(docs/SPEED_LLM_RESEARCH 4.6).
# *_SLOT 은 analysis_anchor.PLAN_PROMPT·LABEL_PROMPT 원문 끝의 칸과 글자까지 같아야 한다. 다르면 str.replace 가
# 아무것도 바꾸지 못해 전사가 두 번 들어간다(오류 없이 조용히 틀린다). 프롬프트를 고치면 여기도 맞춘다.
LAYOUTS = ('single', 'shared-range', 'shared-edges')
TRANSCRIPT_TURN = '[전사 텍스트]\n{text}'
TRANSCRIPT_ACK = '전사 텍스트를 받았습니다.'
PLAN_TEXT_SLOT = '[전사 텍스트]\n{text}'
PLAN_TEXT_MOVED = '[전사 텍스트]\n앞 메시지에 있습니다.'
LABEL_TEXT_SLOT = '[구간 텍스트]\n{text}'
LABEL_TEXT_RANGE = ('[구간 텍스트]\n앞 메시지의 전사 텍스트 가운데 {start} ~ {end} 범위입니다. '
                    '이 범위 밖의 내용은 쓰지 않습니다.')
LABEL_TEXT_EDGES = LABEL_TEXT_RANGE + '\n범위 첫 발화: "{first}"\n범위 끝 발화: "{last}"'
EDGE_CHARS = 60   # shared-edges 가 붙이는 첫·끝 발화 길이(경험적 값)


class _Worker:
    """Analyses·Summaries 가 요구하는 Worker 자리. 큐에 넣지 않고 하네스가 execute 를 직접 부른다.

    서비스가 쓰는 것만 둔다: stop_event(종료 확인), ensure_available(받을 수 있는지), submit_*(큐 넣기, 여기서는 무시).
    """

    def __init__(self):
        self.stop_event = threading.Event()

    def ensure_available(self):
        pass

    def submit_analysis(self, run_id):
        pass

    def submit_summary(self, run_id):
        pass


def replace_thread_args(command, extra):
    """llama-server 명령에서 -t/-tb 와 그 값을 빼고 extra 를 붙인다. extra 가 비면 명령을 그대로 둔다."""
    if not extra:
        return list(command)
    result, skip = [], False
    for token in command:
        if skip:
            skip = False
            continue
        if token in THREAD_FLAGS:
            skip = True
            continue
        result.append(token)
    return result + list(extra)


def _seconds(hhmmss):
    """프롬프트의 'HH:MM:SS' 시각을 초(int)로 바꾼다. install_layout 이 PLAN 청크와 LABEL 구간을 비교할 때 쓴다."""
    hours, minutes, seconds = (int(part) for part in hhmmss.split(':'))
    return hours * 3600 + minutes * 60 + seconds


def install_layout(model, layout):
    """_Caller.ask 를 감싸 PLAN·LABEL 메시지를 [시스템][청크 전사][확인][지시] 로 바꾼다. 바뀐 호출 수를 센다.

    PLAN: 그 청크의 압축 전사를 앞 턴으로 옮기고, 지시문의 전사 칸만 '앞 메시지에 있습니다.' 로 바꾼다.
    LABEL: 구간이 PLAN 청크 하나 안에 있으면(시각 1초 오차 허용) 그 청크 전사 턴을 그대로 쓰고, 구간 텍스트 칸을
           범위 안내(shared-range) 또는 범위 + 첫·끝 발화(shared-edges)로 바꾼다. 청크를 넘는 구간·병합·REFINE 은 원래대로 보낸다.
    방식: ask 가 원래 프롬프트 문자열을 키로 overrides 에 바꿀 메시지 목록을 넣고, model.messages 가 같은 프롬프트를
          받으면 그 목록을 돌려준다(_Caller.ask → model.generate → model.messages 순으로 불린다).
    부작용: analysis_anchor._Caller.ask(클래스 속성)와 model.messages 를 이 프로세스가 끝날 때까지 바꾼다.
    출력: counts dict(shared_plan·shared_label·single). 생성이 끝난 뒤 보고서 layout_counts 로 남는다.
    """
    overrides, chunks, counts = {}, [], dict(shared_plan=0, shared_label=0, single=0)
    original_ask = analysis_anchor._Caller.ask
    original_messages = model.messages

    def messages(prompt, *, system_prompt=None):
        return overrides.get(prompt) or original_messages(prompt, system_prompt=system_prompt)

    def turns(chunk_text, instruction):
        return [{'role': 'system', 'content': TITLE_SYSTEM_PROMPT},
                {'role': 'user', 'content': TRANSCRIPT_TURN.format(text=chunk_text)},
                {'role': 'assistant', 'content': TRANSCRIPT_ACK},
                {'role': 'user', 'content': instruction}]

    def ask(caller, template, fields, variable, schema):
        prompt = template.format(**fields)
        if template is analysis_anchor.PLAN_PROMPT:
            chunks.append((_seconds(fields['start']), _seconds(fields['end']), fields['text']))
            instruction = template.replace(PLAN_TEXT_SLOT, PLAN_TEXT_MOVED).format(**dict(fields, text=''))
            overrides[prompt] = turns(fields['text'], instruction)
            counts['shared_plan'] += 1
        elif template is analysis_anchor.LABEL_PROMPT:
            start, end = _seconds(fields['start']), _seconds(fields['end'])
            # 이 구간을 통째로 담는 PLAN 청크(시작·끝 1초 오차 허용). 없으면 원래 메시지 그대로 보낸다.
            home = next((c for c in chunks if c[0] - 1 <= start and end <= c[1] + 1), None)
            if home:
                text = fields['text']
                slot = LABEL_TEXT_EDGES if layout == 'shared-edges' else LABEL_TEXT_RANGE
                body = slot.format(start=fields['start'], end=fields['end'],
                                   first=text[:EDGE_CHARS], last=text[-EDGE_CHARS:])
                overrides[prompt] = turns(home[2], template.replace(LABEL_TEXT_SLOT, body).format(**dict(fields, text='')))
                counts['shared_label'] += 1
            else:
                counts['single'] += 1
        else:
            counts['single'] += 1
        return original_ask(caller, template, fields, variable, schema)

    model.messages = messages
    analysis_anchor._Caller.ask = ask
    return counts


def disable_ecoqos(process):
    """Windows: 띄운 프로세스 하나에 대해 EcoQoS(실행 속도 전력 제한)를 끈다. 실패하면 False."""
    import ctypes
    from ctypes import wintypes

    class State(ctypes.Structure):   # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [('Version', wintypes.ULONG), ('ControlMask', wintypes.ULONG), ('StateMask', wintypes.ULONG)]

    kernel = ctypes.windll.kernel32
    kernel.SetProcessInformation.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    # ProcessPowerThrottling = 4, PROCESS_POWER_THROTTLING_EXECUTION_SPEED = 1, StateMask 0 = 끔
    state = State(1, 1, 0)
    return bool(kernel.SetProcessInformation(int(process._handle), 4, ctypes.byref(state), ctypes.sizeof(state)))


def copy_database(source, target):
    """운영 DB 를 읽기 전용으로 열어 backup API 로 복사한다(WAL 내용 포함, 원본에 쓰지 않는다).

    주의: sqlite3 연결의 with 는 트랜잭션만 끝내고 연결을 닫지 않는다(프로세스가 끝날 때 닫힌다).
    """
    with sqlite3.connect(f'file:{source}?mode=ro', uri=True) as src, sqlite3.connect(target) as dst:
        src.backup(dst)


def main():
    """명령줄을 읽어 DB 사본에서 목차 → 전체 요약을 다시 만들고 보고서를 쓴 뒤 종료 코드(0·1)를 돌려준다."""
    parser = argparse.ArgumentParser(description='Real-video chapter + summary timing harness (no downloads).')
    parser.add_argument('--job', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--variant', default='base')
    parser.add_argument('--server-args', default='')
    parser.add_argument('--seed', type=int)
    parser.add_argument('--layout', choices=LAYOUTS, default='single')
    parser.add_argument('--ecoqos-off', action='store_true')
    args = parser.parse_args()
    output = args.output.resolve()
    # ROOT.parent = 저장소 루트. 그 아래 어디든(.state 포함) 거부한다.
    if ROOT.parent in output.parents:
        parser.error('보고서에 생성 결과가 들어가므로 저장소 밖에 써야 합니다.')
    extra = shlex.split(args.server_args, posix=True)

    # ── 1. 임시 작업 폴더와 DB 사본 ──
    temp = Path(tempfile.mkdtemp(prefix='bangul-timing-'))
    (temp / 'data').mkdir()
    copy_database(ROOT / 'workspace/data/workspace.sqlite3', temp / 'data/workspace.sqlite3')
    settings = Settings(root=temp)
    store = Store(settings.data / 'workspace.sqlite3')
    # 작업 정보(길이·revision·자막 수)를 보고서용으로 읽고, 그 작업의 목차·요약 기록을 사본에서 지워 처음부터 만들게 한다.
    with store.connection() as db:
        row = db.execute('SELECT id, duration, revision, (SELECT count(*) FROM segments s WHERE s.job_id=j.id) AS cues '
                         'FROM jobs j WHERE id=?', (args.job,)).fetchone()
        if row is None:
            raise SystemExit(f'작업 ID 를 DB 에서 찾지 못했습니다: {args.job}')
        job = dict(row)
        for table in ('analysis_runs', 'analysis_requests', 'summary_runs'):
            db.execute(f'DELETE FROM {table} WHERE job_id=?', (args.job,))
        # 사본에서만: 휴지통에 있는 묶음도 돌릴 수 있게 삭제 표시를 지운다
        db.execute('UPDATE batches SET history_deleted_at=NULL WHERE id=(SELECT batch_id FROM jobs WHERE id=?)', (args.job,))

    # ── 2. 모델과 계측: 서버 명령의 스레드 인자, seed, 생성 응답의 timings ──
    model = LlamaTextModel(settings)
    if args.seed is not None:
        model.spec = dataclasses.replace(model.spec, seed=args.seed)
    commands, calls = [], []
    real_popen = subprocess.Popen

    ecoqos = []

    # analysis_model 이 llama-server 를 띄울 때 대신 불린다. 명령을 기록하고, 스레드 인자를 바꾸고, EcoQoS 를 끈다.
    def popen(command, *rest, **options):
        server = Path(command[0]).stem == 'llama-server'
        command = replace_thread_args(command, extra) if server else command
        commands.append(command[1:])
        process = real_popen(command, *rest, **options)
        if server and args.ecoqos_off:
            ecoqos.append(disable_ecoqos(process))
        return process

    class _Subprocess:
        """analysis_model 안에서만 Popen 을 바꾼다. 전역 subprocess.Popen 을 바꾸면 그것을 상속하는
        라이브러리(torch·transformers import 시)가 깨진다."""
        Popen = staticmethod(popen)

        def __getattr__(self, name):
            return getattr(subprocess, name)

    analysis_model.subprocess = _Subprocess()
    real_request = model.request

    # LlamaTextModel.request 를 감싸 생성 요청(/v1/chat/completions)마다 종류·벽시계 시간·서버 timings·usage 를 모은다.
    def request(path, payload=None, timeout=30):
        began = time.perf_counter()
        response = real_request(path, payload, timeout)
        if path == '/v1/chat/completions':
            schema = payload['response_format']['json_schema']['schema']
            calls.append(dict(kind=next(iter(schema['properties'])), wall=round(time.perf_counter() - began, 2),
                              timings=response.get('timings'), usage=response.get('usage')))
        return response

    model.request = request
    layout_counts = install_layout(model, args.layout) if args.layout != 'single' else None
    worker = _Worker()
    analyses = Analyses(store, settings, worker, lambda _settings: model, auto_enabled=False)
    summaries = Summaries(store, worker, model, auto_enabled=False)
    report = dict(job=job, variant=args.variant, server_args=extra, seed=model.spec.seed, layout=args.layout,
                  ecoqos_off=args.ecoqos_off, temp=str(temp),
                  started=time.strftime('%Y-%m-%d %H:%M:%S'), commit=_commit(), cpu_count=os.cpu_count())

    # ── 3. 목차 → 전체 요약 ──
    began = time.perf_counter()
    try:
        analyses.execute(analyses.request(args.job)['run_id'])
        status = analyses.status(args.job)
        result = status['result'] or {}
        report['analysis'] = dict(status=status['status'], error=status['error'],
                                  seconds=round(time.perf_counter() - began, 1))
        report['chapters'] = [dict(start=c['start_ms'] / 1000, end=c['end_ms'] / 1000, title=c['title'],
                                   subtitle=c['subtitle'], summary=c['summary']) for c in result.get('chapters', [])]
        report['diagnostics'] = [{k: v for k, v in d.items() if k != 'embedding_metrics'}
                                 for d in result.get('diagnostics', [])]
        report['execution'] = result.get('execution')
        middle = time.perf_counter()
        summaries.execute(summaries.request(args.job)['run_id'])
        summary = summaries.status(args.job)
        report['summary'] = dict(status=summary['status'], error=summary['error'],
                                 seconds=round(time.perf_counter() - middle, 1),
                                 summary=(summary['result'] or {}).get('summary'), tags=(summary['result'] or {}).get('tags'))
    finally:
        model.close()
        analysis_model.subprocess = subprocess
        report.update(commands=commands, calls=calls, layout_counts=layout_counts, ecoqos_applied=ecoqos,
                      total_seconds=round(time.perf_counter() - began, 1),
                      peak_rss_bytes=model.metrics['peak_rss_bytes'], finished=time.strftime('%Y-%m-%d %H:%M:%S'))
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
    print('REPORT', output, report['analysis']['status'], report.get('summary', {}).get('status'),
          'total', report['total_seconds'], flush=True)
    return 0 if report['analysis']['status'] == 'completed' and report.get('summary', {}).get('status') == 'completed' else 1


def _commit():
    """지금 저장소의 HEAD 커밋 해시(보고서 재현 정보). git 을 실행하지 못하면 None."""
    try:
        return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except OSError:
        return None


if __name__ == '__main__':
    sys.exit(main())
