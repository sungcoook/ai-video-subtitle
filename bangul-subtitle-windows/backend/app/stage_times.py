"""
stage_times.py - 처리 현황에 보여 줄 단계별 소요 시간을 job_stage_times 에 쌓는다.

전체 흐름에서의 위치:
  Worker.set_phase·Analyses·Summaries 가 단계에 들어갈 때 enter, 실행이 끝날 때 close 를 부른다.
  workflow_status.snapshot 이 read 로 읽어 jobs[*].stage_times 로 내보내고,
  frontend/progress-status.js 가 seconds(쌓인 초) + 지금 - started(열린 구간 시작) 로 표시한다.

단계 이름: audio(음성 추출), subtitle(자막 생성), chapter(목차 구성), titles·summary(둘을 합쳐 내용 요약).

원칙:
  1. 일시중지·재시작을 거쳐도 이어 쌓는다. 멈춰 있던 시간은 세지 않는다.
  2. 결과를 새로 만들면(새 목차·요약 실행, 체크포인트를 버린 재시작) 그 단계 기록을 지운다.
  3. 표시용 기록이므로 기록 실패가 영상 처리를 실패시키면 안 된다(*_safely).
"""
import logging
import sqlite3
import time

from .diagnostics import describe

# 목차 실행 phase 중 '제목 생성'(화면의 내용 요약)으로 보여 줄 값. 나머지 running phase 는 '경계 계산'이다.
CHAPTER_TITLE_PHASES = ('loading', 'chapters', 'validating')
# Worker 의 화면 단계 → 시간 단계.
STAGE_BY_WORKER_PHASE = {'model_loading': 'audio', 'audio_analysis': 'audio',
                         'transcription': 'subtitle', 'saving': 'subtitle'}


def chapter_stage(phase):
    """목차 실행 phase 가 어느 시간 단계인지 돌려준다."""
    return 'titles' if phase in CHAPTER_TITLE_PHASES else 'chapter'


def close(db, job_id):
    """영상의 열린 구간을 닫아 seconds 에 더한다."""
    db.execute('UPDATE job_stage_times SET seconds=seconds+MAX(0,?-started),started=NULL '
               'WHERE job_id=? AND started IS NOT NULL', (time.time(), job_id))


def enter(db, job_id, stage):
    """stage 구간을 연다. 다른 단계가 열려 있으면 닫고, 이미 열려 있으면 그대로 둔다."""
    if db.execute('SELECT 1 FROM job_stage_times WHERE job_id=? AND stage=? AND started IS NOT NULL',
                  (job_id, stage)).fetchone():
        return
    close(db, job_id)
    db.execute('INSERT INTO job_stage_times(job_id,stage,started) VALUES (?,?,?) '
               'ON CONFLICT(job_id,stage) DO UPDATE SET started=excluded.started', (job_id, stage, time.time()))


def reset(db, job_id, *stages):
    """단계 기록을 지운다. stages 를 주지 않으면 영상의 모든 단계를 지운다."""
    marks = ','.join('?' * len(stages))
    where = f' AND stage IN ({marks})' if stages else ''
    db.execute('DELETE FROM job_stage_times WHERE job_id=?' + where, (job_id, *stages))


def read(db, job_id):
    """{단계: {'seconds': 쌓인 초, 'started': 열린 구간 시작 시각 또는 None}}"""
    return {row['stage']: {'seconds': row['seconds'], 'started': row['started']} for row in db.execute(
        'SELECT stage,seconds,started FROM job_stage_times WHERE job_id=?', (job_id,))}


def enter_safely(store, job_id, stage):
    """자기 연결로 enter 한다. 실패는 로그만 남긴다."""
    try:
        with store.connection() as db:
            enter(db, job_id, stage)
    except sqlite3.Error as exc:
        logging.warning('Stage time write failed (%s)', describe(exc))


def close_safely(store, job_id):
    """자기 연결로 close 한다. 실패는 로그만 남긴다."""
    try:
        with store.connection() as db:
            close(db, job_id)
    except sqlite3.Error as exc:
        logging.warning('Stage time write failed (%s)', describe(exc))
