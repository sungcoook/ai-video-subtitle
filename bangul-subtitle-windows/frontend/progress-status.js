/*
 * progress-status.js - 처리 현황 상단의 "현재 영상" 진행률·경과 시간·단계 표시·오류 문구를 그린다.
 *
 * 화면에서 맡는 부분: #queue-completed, #current-name 제목, #current-percent, #current-progress,
 *   #elapsed, #processing-stage(오류 띠), #workflow-stages(자막 → 목차 → 제목 → 요약 단계 목록).
 * API 호출 없음. app.js가 SSE/폴링으로 받은 묶음(batch) 상태를 넘겨주면 그대로 그린다.
 * 원칙: 서버가 확인한 진행률만 보여 준다. 추론이 언제 끝날지 예측해 숫자를 앞당기지 않는다.
 *   애니메이션은 확인된 값까지 1%씩 따라가는 표현일 뿐이다.
 * 로드 순서: app.js보다 먼저 로드된다(app.js가 window.ProgressStatus를 바로 쓴다).
 *   그래서 전역 $ 대신 document.getElementById를 쓴다.
 * 다른 파일과의 연결:
 *   window.ProgressStatus.render(batch) - app.js renderProgress가 부른다.
 *   window.ProgressStatus.connection(bool) - app.js SSE 연결/끊김, server-control.js 종료 시 부른다.
 *   window.FileWaveforms.current(job) - 파형이 있으면 현재 영상 진행률은 파형 쪽이 그린다.
 */
(() => {
  const el = id => document.getElementById(id);

  const STEP_MS = 30; // 1% 애니메이션 기본 간격
  const MIN_STEP_MS = 12;
  const MAX_STEP_MS = 80;
  const CATCH_UP_MS = 900; // 남은 차이를 대략 이 시간 안에 따라잡도록 간격을 정한다
  const PULSE_FRESH_MS = 5000; // 마지막 서버 응답이 이보다 오래되면 '진행 중' 맥박 표시를 끈다
  // app.js의 PAUSED_STATES와 같은 목록. 이 파일은 app.js보다 먼저 로드되어 자체 상수를 둔다.
  const PAUSED_STATES = ['stopped', 'stop_requested', 'resetting', 'reset_failed'];

  let lastResponse = 0; // 마지막으로 서버 연결이 확인된 시각(ms)
  let connected = false;
  const channels = new Map(); // 이름 → 숫자 애니메이션 상태 {key, value, target, timer, paint, interval}
  const percentage = value => Math.floor(Math.max(0, Math.min(1, Number(value) || 0)) * 100);

  /** 초 → 'MM:SS' 또는 'HH:MM:SS' */
  function clock(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    const minutes = Math.floor(seconds / 60);
    const remainder = seconds % 60;
    if (minutes >= 60) return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`;
    return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`;
  }

  /**
   * 확인된 진행률(target)까지 1%씩 올라가며 paint(value)를 부른다.
   * 입력: name - 애니메이션 채널 이름, key - 영상·시도 구분값(바뀌면 새로 시작),
   *       target - 0~100 정수, paint - 화면에 숫자를 그리는 함수
   * 주의: 영상이 바뀌었거나(key) 값이 줄면 애니메이션 없이 바로 그 값으로 그린다(거꾸로 움직이는 표시 금지).
   *       탭이 숨겨져 있으면 남은 단계를 건너뛰고 목표값으로 바로 간다.
   */
  function animate(name, key, target, paint) {
    let channel = channels.get(name);
    if (!channel || channel.key !== key || target < channel.value) {
      if (channel) clearTimeout(channel.timer);
      channel = { key, value: target, target, timer: null, paint, interval: STEP_MS };
      channels.set(name, channel);
      paint(target);
      return;
    }
    channel.paint = paint;
    if (channel.target !== target) channel.interval = Math.max(MIN_STEP_MS, Math.min(MAX_STEP_MS, CATCH_UP_MS / Math.max(1, target - channel.value)));
    channel.target = target;
    if (channel.timer || channel.value === target) return;
    const step = () => {
      channel.timer = null;
      if (document.hidden) channel.value = channel.target;
      else channel.value = Math.min(channel.target, channel.value + 1);
      channel.paint(channel.value);
      if (channel.value < channel.target) channel.timer = setTimeout(step, channel.interval);
    };
    channel.timer = setTimeout(step, STEP_MS);
  }

  /** 서버 연결 상태를 기록한다. 연결됨이면 마지막 응답 시각도 갱신한다. */
  function connection(yes) {
    connected = yes;
    if (yes) lastResponse = Date.now();
  }

  /**
   * 묶음 상태로 현재 영상 진행 영역 전체를 다시 그린다.
   * 호출: app.js renderProgress (SSE 메시지·폴링 응답마다)
   * 입력: batch - GET /api/batches/{id} 응답(jobs 배열, state, workflow_completed, worker 등). 없으면 빈 상태.
   * 출력: "현재 영상"으로 고른 작업의 진행률·경과 시간·단계별 상태·오류 문구.
   */
  function render(batch) {
    // ── 1. 지금 보여 줄 '현재 영상' 고르기 ──
    // 처리 중 → (실행 중이면) 후속 분석 대기 중인 완료 영상·대기 영상 → (멈췄으면) 일시중지된 영상 → 마지막 완료/실패 영상
    const jobs = batch?.jobs || [];
    const processing = jobs.find(job => job.state === 'processing' || job.workflow_state === 'processing');
    const running = batch?.state === 'running' || Boolean(processing);
    const finished = [...jobs].reverse().find(job => ['completed', 'failed'].includes(job.state));
    const paused = jobs.find(job => ['stop_requested', 'stopped'].includes(job.state) && job.started);
    const current = processing || (running ? jobs.find(job => job.state === 'completed' && ['queued', 'blocked'].includes(job.workflow_state)) || jobs.find(job => job.state === 'queued') : paused || jobs.find(job => job.state === 'completed' && job.workflow_state !== 'completed') || finished);

    // ── 2. 진행률 숫자와 막대 ──
    el('queue-completed').textContent = `${batch?.workflow_completed || 0}개 완료`;
    el('current-name').title = current?.relative_path || '';
    // 완료 전에는 99%를 넘기지 않는다(100%는 서버가 완료를 확인했을 때만).
    const target = current ? (current.state === 'completed' ? 100 : Math.min(99, percentage(current.progress))) : 0;
    if (window.FileWaveforms) FileWaveforms.current(current);
    else animate('current', current ? `${current.id}:${current.started || 0}` : 'empty', target, value => {
      el('current-percent').textContent = current ? `${value}%` : '—';
      el('current-progress').value = value / 100;
    });
    el('current-percent').title = current ? `서버에서 확인된 진행률 ${target}% · 그 범위 안에서 파형·숫자 동시 갱신` : '';
    el('current-progress').setAttribute('aria-label', `현재 영상 확인된 진행률 ${target}%`);

    // ── 3. 경과 시간 문구 ──
    const elapsed = processing?.started ? clock((Date.now() / 1000) - processing.started) : null;
    el('elapsed').textContent = elapsed ? `경과 ${elapsed}` : batch?.state === 'stopped' ? '일시중지됨' : batch?.state === 'stop_requested' ? '일시중지 처리 중' : running ? '다음 영상 준비 중' : batch && batch.state !== 'draft' ? '처리 종료' : '작업 시작 전';
    const stage = el('processing-stage');
    stage.hidden = true;
    stage.dataset.active = 'false';
    stage.dataset.error = 'false';
    // 작업을 한 번 시작한 묶음에는 업로드 영역을 잠근다(CSS가 data-upload-locked로 표시).
    document.querySelector('.setup').dataset.uploadLocked = String(Boolean(batch && batch.state !== 'draft'));
    if (!elapsed && batch?.state === 'completed' && batch.workflow_completed !== jobs.length) el('elapsed').textContent = '분석 미완료';

    // ── 4. 단계 목록: 자막(0) → 목차(1) → 제목(2) → 요약(3) ──
    if (el('workflow-stages')) {
      // 영상이 없거나 등록만 한 작업도 단계 목록을 늘 보인다(모두 '대기').
      const idle = !current || batch?.state === 'draft';
      const phase = current?.workflow_phase || '';
      const done = current?.workflow_state === 'completed';
      const index = current?.state !== 'completed' ? 0 : phase.startsWith('summary') ? 3 : phase.startsWith('chapter_titles') ? 2 : 1;
      el('workflow-stages').querySelectorAll('li').forEach((stageItem, i) => {
        const pausedBatch = PAUSED_STATES.includes(batch?.state);
        const status = idle ? 'waiting' : done || i < index ? 'done' : i > index || pausedBatch ? 'waiting' : ['failed', 'cancelled', 'blocked', 'stale', 'unavailable', 'queued'].includes(current?.workflow_state) ? current.workflow_state : current?.state === 'failed' ? 'failed' : current?.state === 'stopped' ? 'waiting' : 'active';
        stageItem.dataset.state = status;
        // 서버 응답이 최근에 있었을 때만 맥박 애니메이션을 켠다(연결이 끊겼는데 진행 중처럼 보이지 않게).
        stageItem.dataset.pulsing = String(status === 'active' && running && connected && Date.now() - lastResponse < PULSE_FRESH_MS);
        stageItem.querySelector('small').textContent = status === 'done' ? '완료' : status === 'active' ? '진행 중' : '대기';
        stageItem.title = current?.workflow_error || current?.error || '';
      });
    }

    // ── 5. 오류 띠 ──
    const workerError = batch?.storage_error || (batch?.worker && !batch.worker.accepting ? batch.worker.error || '작업 스레드가 중단되었습니다. 서버 상태를 확인해주세요.' : null);
    const phaseErrors = {
      chapter_titles_failed: '목차별 제목 생성 실패',
      chapter_failed: '목차 생성 실패',
      summary_failed: '전체 요약 생성 실패',
      chapter_titles_cancelled: '목차별 제목 생성 취소',
      chapter_cancelled: '목차 생성 취소',
      summary_cancelled: '전체 요약 생성 취소',
      chapter_blocked: '목차 모델 준비 필요',
      summary_blocked: '요약 모델 준비 필요',
      chapter_stale: '목차 갱신 필요',
      summary_stale: '요약 갱신 필요'
    };
    const error = workerError || current?.workflow_error || current?.error || phaseErrors[current?.workflow_phase] || (['failed', 'partial', 'interrupted', 'reset_failed'].includes(batch?.state) ? '처리 중단 · 오류 확인 후 재시도해주세요.' : null);
    if (error) {
      stage.hidden = false;
      stage.dataset.error = 'true';
      el('processing-stage-text').textContent = error;
    } else el('processing-stage-text').textContent = '';
    stage.title = error || '';
  }

  window.ProgressStatus = { render, connection };
})();
