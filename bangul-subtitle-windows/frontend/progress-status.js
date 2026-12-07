/*
 * progress-status.js - 처리 현황의 경과 시간·단계 표시·오류 문구와 영상 목록의 완료 개수를 그린다.
 *
 * 화면에서 맡는 부분: #queue-completed(묶음 전체),
 *   #elapsed, #processing-stage(오류 띠), #workflow-stages(음성 추출 → 자막 생성 → 목차 구성 → 내용 요약 → 문제 생성 단계 목록).
 *   보이는 단계 수는 묶음의 생성 범위(subtitles_only·skip_summary·make_questions, 시작 전에는 #output-stage 슬라이더)를 따른다.
 *   자막 파일로 만든 영상(job.subtitle_source)은 음성 추출·자막 생성 줄을 숨기고 목차 구성부터 보인다.
 *   처리 현황(#elapsed·오류 띠·단계)은 영상 목록에서 고른 영상 기준이다(검토 영역과 같은 영상).
 * API 호출 없음. app.js가 SSE/폴링으로 받은 묶음(batch) 상태를 넘겨주면 그대로 그린다.
 *   단계 행의 소요 시간은 서버의 jobs[*].stage_times(backend/app/stage_times.py)로 그린다.
 * 원칙: 서버가 확인한 상태만 보여 준다. 추론이 언제 끝날지 예측해 표시를 앞당기지 않는다.
 * 로드 순서: app.js보다 먼저 로드된다(app.js가 window.ProgressStatus를 바로 쓴다).
 *   그래서 전역 $ 대신 document.getElementById를 쓴다.
 * 다른 파일과의 연결:
 *   window.ProgressStatus.render(batch, selectedId) - queue-view.js renderProgress가 부른다(영상을 고를 때·SSE·1초마다,
 *     generation-controls.js 슬라이더 변경·시작 뒤, upload.js 업로드 뒤).
 *   window.ProgressStatus.connection(bool) - app.js setConnected(설정 수신·SSE 메시지·SSE 끊김), server-control.js 종료 시 부른다.
 *   진행률 숫자와 파형은 검토 영역의 선택 영상 파형(file-waveforms.js review)이 그린다. 사이드바에는 두지 않는다.
 * 전체 흐름에서의 위치: 서버 Worker가 처리하는 단계(STT → 목차 → 요약 → 문제)를 사용자에게 보여 주는 표시 전용 모듈.
 */
(() => {
  const el = id => document.getElementById(id);

  const PULSE_FRESH_MS = 5000; // 마지막 서버 응답이 이보다 오래되면 '진행 중' 맥박 표시를 끈다
  // app.js의 PAUSED_STATES와 같은 목록. 이 파일은 app.js보다 먼저 로드되어 자체 상수를 둔다.
  const PAUSED_STATES = ['stopped', 'stop_requested', 'resetting', 'reset_failed'];

  // 화면 단계(음성 추출·자막 생성·목차 구성·내용 요약·문제 생성)별 서버 시간 단계. 내용 요약은 목차별 제목과 전체 요약을 합친다.
  // 키는 backend/app/stage_times.py의 stage 값(audio·subtitle·chapter·titles·summary·questions)과 같아야 한다.
  const STAGE_TIME_KEYS = [['audio'], ['subtitle'], ['chapter'], ['titles', 'summary'], ['questions']];

  // 후속 분석 단계(workflow_phase)별 오류 띠 문구. 키는 backend/app/workflow_status.py가 만드는 workflow_phase 값이다.
  // 서버 오류 문구(workflow_error·error)가 있으면 그것이 먼저 보이고, 없을 때만 이 문구를 쓴다.
  const PHASE_ERRORS = {
    chapter_titles_failed: '목차별 제목 생성 실패',
    chapter_failed: '목차 구성 실패',
    summary_failed: '전체 요약 생성 실패',
    chapter_titles_cancelled: '목차별 제목 생성 취소',
    chapter_cancelled: '목차 구성 취소',
    summary_cancelled: '전체 요약 생성 취소',
    chapter_blocked: '목차 모델 준비 필요',
    summary_blocked: '요약 모델 준비 필요',
    chapter_stale: '목차 갱신 필요',
    summary_stale: '요약 갱신 필요',
    question_failed: '문제 생성 실패',
    question_cancelled: '문제 생성 취소',
    question_blocked: '문제 모델 준비 필요',
    question_stale: '문제 갱신 필요'
  };

  let lastResponse = 0; // 마지막으로 서버 연결이 확인된 시각(ms)
  let connected = false; // 마지막으로 알려 받은 연결 상태(connection). 끊겼으면 맥박을 끈다

  /** 초 → 'MM:SS' 또는 'HH:MM:SS' */
  function clock(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    const minutes = Math.floor(seconds / 60);
    const remainder = seconds % 60;
    if (minutes >= 60) return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`;
    return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`;
  }

  /** 초 → '1시간 2분 3초'·'2분 3초'·'3초' (앞쪽 0 단위는 뺀다) */
  function duration(seconds) {
    const total = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor(total / 60) % 60;
    if (hours) return `${hours}시간 ${minutes}분 ${total % 60}초`;
    return minutes ? `${minutes}분 ${total % 60}초` : `${total}초`;
  }

  /**
   * 영상의 화면 단계 소요 시간 문구. 기록이 없으면 빈 문자열이다.
   * 입력: job - 영상(stage_times: 키 → {seconds, started}), keys - 합칠 서버 시간 단계 목록
   * 계산: 각 단계의 쌓인 초 + (열린 구간이면 지금 - started). started는 epoch 초라 Date.now()/1000과 뺀다.
   */
  function stageTime(job, keys) {
    const records = keys.map(key => job?.stage_times?.[key]).filter(Boolean);
    if (!records.length) return '';
    return duration(records.reduce((sum, item) => sum + item.seconds + (item.started ? Date.now() / 1000 - item.started : 0), 0));
  }

  /** 서버 연결 상태를 기록한다. 연결됨이면 마지막 응답 시각도 갱신한다. */
  function connection(yes) {
    connected = yes;
    if (yes) lastResponse = Date.now();
  }

  /** #elapsed 문구. 고른 영상이 처리 중이면 경과 시간(elapsed), 아니면 묶음 상태에서 먼저 맞는 것. */
  function elapsedText(batch, elapsed, otherProcessing, running) {
    if (elapsed) return `경과 ${elapsed}`;
    if (batch?.state === 'stopped') return '일시중지됨';
    if (batch?.state === 'stop_requested') return '일시중지 처리 중';
    if (batch?.waiting_turn) return '앞 작업이 끝나면 시작';
    if (otherProcessing) return '다른 영상 처리 중';
    if (running) return '다음 영상 준비 중';
    return batch && batch.state !== 'draft' ? '처리 종료' : '작업 시작 전';
  }

  /**
   * 단계 줄(i번째)의 data-state. index는 현재 영상이 와 있는 단계, done은 그 영상의 후속 분석까지 끝났는지.
   * 출력: 'done' | 'waiting' | 'active' | workflow_state 값(failed·cancelled·blocked·stale·unavailable·queued) | 'failed'.
   *       CSS가 이 값으로 단계 아이콘·색을 고른다. 일시중지된 묶음(pausedBatch)의 현재 단계는 'waiting'이다.
   */
  function stageStatus(i, index, current, done, pausedBatch) {
    if (done || i < index) return 'done';
    if (i > index || pausedBatch) return 'waiting';
    if (['failed', 'cancelled', 'blocked', 'stale', 'unavailable', 'queued'].includes(current?.workflow_state)) return current.workflow_state;
    if (current?.state === 'failed') return 'failed';
    return current?.state === 'stopped' ? 'waiting' : 'active';
  }

  /**
   * 지금 보여 줄 '현재 영상'. 영상 목록에서 고른 영상 → 처리 중 → (실행 중이면) 후속 분석 대기 중인 완료 영상·대기 영상
   * → (멈췄으면) 일시중지된 영상 → 후속 분석이 남은 완료 영상 → 마지막 완료/실패 영상. 없으면 undefined.
   */
  function pickCurrent(jobs, selectedId, processing, running) {
    const chosen = jobs.find(job => job.id === selectedId) || processing;
    if (chosen) return chosen;
    if (running) return jobs.find(job => job.state === 'completed' && ['queued', 'blocked'].includes(job.workflow_state)) || jobs.find(job => job.state === 'queued');
    const paused = jobs.find(job => ['stop_requested', 'stopped'].includes(job.state) && job.started);
    return paused || jobs.find(job => job.state === 'completed' && job.workflow_state !== 'completed') || [...jobs].reverse().find(job => ['completed', 'failed'].includes(job.state));
  }

  /** 단계 목록에서 이 번호부터 숨긴다. 자막만 생성하면 목차 구성부터, 목차까지만 만들면 내용 요약부터, 문제를 만들지 않으면 문제 생성이 없다. */
  function hiddenFromIndex(batch) {
    // 시작 전(새 작업·draft)에는 아직 저장된 범위가 없으므로 생성 범위 슬라이더 값만큼 보인다(4단계면 문제 생성까지).
    if (!batch || batch.state === 'draft') return (Number(el('output-stage')?.dataset.value) || 4) + 1;
    if (batch.subtitles_only) return 2;
    if (batch.skip_summary) return 3;
    return batch.make_questions ? Infinity : 4;
  }

  /**
   * 묶음 상태로 현재 영상 진행 영역 전체를 다시 그린다.
   * 호출: queue-view.js renderProgress (SSE 메시지·폴링 응답·영상 선택·app.js 1초 주기마다)
   * 입력: batch - GET /api/batches/{id} 응답(jobs 배열, state, workflow_completed, worker 등). 없으면 빈 상태.
   *       selectedId - 영상 목록에서 고른 영상 id(app.js state.selected). 검토 영역과 같은 영상을 보인다.
   * 출력: 고른 영상(없으면 자동으로 고른 "현재 영상")의 경과 시간·단계별 상태·오류 문구.
   */
  function render(batch, selectedId) {
    // ── 1. 지금 보여 줄 '현재 영상' 고르기 ──
    const jobs = batch?.jobs || [];
    const isProcessing = job => job?.state === 'processing' || job?.workflow_state === 'processing';
    const processing = jobs.find(isProcessing);
    const running = batch?.state === 'running' || Boolean(processing);
    const current = pickCurrent(jobs, selectedId, processing, running);

    // ── 2. 완료 개수 ──
    el('queue-completed').textContent = `${batch?.workflow_completed || 0}개 완료`;

    // ── 3. 경과 시간 문구 (고른 영상이 처리 중일 때만 경과 시간) ──
    const elapsed = isProcessing(current) && current.started ? clock((Date.now() / 1000) - current.started) : null;
    el('elapsed').textContent = elapsedText(batch, elapsed, processing && !isProcessing(current), running);
    // 작업을 한 번 시작한 묶음에는 업로드 영역을 잠근다(CSS가 data-upload-locked로 표시).
    document.querySelector('.setup').dataset.uploadLocked = String(Boolean(batch && batch.state !== 'draft'));
    if (!elapsed && batch?.state === 'completed' && batch.workflow_completed !== jobs.length) el('elapsed').textContent = '분석 미완료';

    // ── 4. 단계 목록: 음성 추출(0) → 자막 생성(1) → 목차 구성(2) → 내용 요약(3) → 문제 생성(4) ──
    // 영상이 없거나 등록만 한 작업도 단계 목록을 늘 보인다(모두 '대기').
    const idle = !current || batch?.state === 'draft';
    const phase = current?.workflow_phase || '';
    const done = current?.workflow_state === 'completed';
    // 음성 추출: 모델 준비·오디오 디코딩·음성 구간 검출(model_loading·audio_analysis). 모델 준비를 여기에 두어야
    // 단계가 거꾸로 움직이지 않는다. 자막 생성: 인식 창이 진행되기 시작한 뒤. 멈추거나 실패한 영상은
    // processing_phase 가 상태 이름이 되므로 progress>0(인식이 한 번이라도 진행됨)으로 가린다.
    const transcribing = ['transcription', 'saving'].includes(current?.processing_phase) || current?.progress > 0;
    // 자막 파일 작업(subtitle_source)은 음성 추출·자막 생성이 없다. 완료 전 상태(대기·처리 중·실패·일시중지)도
    // 목차 구성에 두어야 숨긴 줄에 진행·오류가 붙지 않는다.
    const subtitleSource = Boolean(current?.subtitle_source);
    const hiddenBefore = subtitleSource ? 2 : 0;
    let index = subtitleSource ? 2 : transcribing ? 1 : 0;
    // 목차 구성: 경계 계산. 내용 요약: 목차별 제목과 영상 전체 요약(제목 실패·취소도 여기).
    // 목차까지만 만드는 묶음(skip_summary)은 내용 요약 단계가 없으므로 목차별 제목도 목차 구성에 넣는다.
    const skipSummary = Boolean(batch?.skip_summary);
    const summaryPhase = phase.startsWith('summary') || (!skipSummary && phase.startsWith('chapter_titles'));
    if (current?.state === 'completed') index = phase.startsWith('question') ? 4 : summaryPhase ? 3 : 2;
    // 마지막으로 보이는 줄(다음 줄이 숨겨짐)의 연결선을 CSS가 지운다(:has() 없이 고르도록 표시).
    const hiddenFrom = hiddenFromIndex(batch);
    const timeKeys = skipSummary ? [...STAGE_TIME_KEYS.slice(0, 2), ['chapter', 'titles']] : STAGE_TIME_KEYS;
    el('workflow-stages').querySelectorAll('li').forEach((stageItem, i) => {
      stageItem.hidden = i < hiddenBefore || i >= hiddenFrom;
      stageItem.toggleAttribute('data-last-visible', i === hiddenFrom - 1);
      const pausedBatch = PAUSED_STATES.includes(batch?.state);
      const status = idle ? 'waiting' : stageStatus(i, index, current, done, pausedBatch);
      stageItem.dataset.state = status;
      // 서버 응답이 최근에 있었을 때만 맥박 애니메이션을 켠다(연결이 끊겼는데 진행 중처럼 보이지 않게).
      stageItem.dataset.pulsing = String(status === 'active' && running && connected && Date.now() - lastResponse < PULSE_FRESH_MS);
      stageItem.querySelector('small').textContent = status === 'done' ? '완료' : status === 'active' ? '진행 중' : '대기';
      // 아직 도달하지 않은 단계에는 지난 실행의 시간을 보이지 않는다.
      stageItem.querySelector('.stage-time').textContent = !idle && (done || i <= index) ? stageTime(current, timeKeys[i]) : '';
      stageItem.title = current?.workflow_error || current?.error || '';
    });

    // ── 5. 오류 띠 ──
    // 우선순위: 저장소·작업 스레드 오류 → 영상의 후속 분석 오류 → 영상 오류 → 단계별 기본 문구 → 묶음이 실패 계열 상태.
    const workerError = batch?.storage_error || (batch?.worker && !batch.worker.accepting ? batch.worker.error || '작업 스레드가 중단되었습니다. 서버 상태를 확인해주세요.' : null);
    const error = workerError || current?.workflow_error || current?.error || PHASE_ERRORS[current?.workflow_phase] || (['failed', 'partial', 'interrupted', 'reset_failed'].includes(batch?.state) ? '처리 중단 · 오류 확인 후 재시도해주세요.' : null);
    const stage = el('processing-stage');
    stage.hidden = !error;
    stage.dataset.error = String(Boolean(error));
    el('processing-stage-text').textContent = error || '';
    stage.title = error || '';
  }

  window.ProgressStatus = { render, connection };
})();
