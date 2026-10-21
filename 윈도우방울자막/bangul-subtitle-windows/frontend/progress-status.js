/* Presentation only: animate confirmed progress; never predict inference completion. */
(() => {
  const el = id => document.getElementById(id);
  let lastResponse = 0, connected = false;
  let observedJob = null, observedProgress = null, lastProgress = 0;
  const channels = new Map();
  const percentage = value => Math.floor(Math.max(0, Math.min(1, Number(value) || 0)) * 100);
  function clock(seconds) {
    seconds = Math.max(0, Math.floor(seconds));
    const minutes = Math.floor(seconds / 60), remainder = seconds % 60;
    if (minutes >= 60) return `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`;
    return `${String(minutes).padStart(2, '0')}:${String(remainder).padStart(2, '0')}`;
  }
  function animate(name, key, target, paint) {
    let channel = channels.get(name);
    if (!channel || channel.key !== key || target < channel.value) {
      if (channel) clearTimeout(channel.timer);
      channel = {key, value: target, target, timer: null, paint, interval: 30};
      channels.set(name, channel);
      paint(target);
      return;
    }
    channel.paint = paint;
    if (channel.target !== target) channel.interval = Math.max(12, Math.min(80, 900 / Math.max(1, target - channel.value)));
    channel.target = target;
    if (channel.timer || channel.value === target) return;
    const step = () => {
      channel.timer = null;
      if (document.hidden) channel.value = channel.target;
      else channel.value = Math.min(channel.target, channel.value + 1);
      channel.paint(channel.value);
      if (channel.value < channel.target) channel.timer = setTimeout(step, channel.interval);
    };
    channel.timer = setTimeout(step, 30);
  }
  function connection(yes) {
    connected = yes;
    if (yes) lastResponse = Date.now();
  }
  function render(batch) {
    const jobs = batch?.jobs || [], running = batch?.state === 'running';
    const processing = jobs.find(job => job.state === 'processing');
    const finished = [...jobs].reverse().find(job => ['completed', 'failed'].includes(job.state));
    const paused = jobs.find(job => ['stop_requested','stopped'].includes(job.state) && job.started);
    const current = processing || (running ? jobs.find(job => job.state === 'queued') : paused || finished);
    el('batch-state').textContent = statusLabels[batch?.state] || '대기';
    el('overall-count').textContent = `${batch?.completed || 0} / ${jobs.length}개 완료`;
    const overallTarget = percentage(batch?.progress);
    animate('overall', batch?.id || 'empty', overallTarget, value => {el('overall-progress').value = value / 100;});
    el('overall-progress').setAttribute('aria-label', `전체 확인된 진행률 ${overallTarget}%`);
    el('failed-count').textContent = `실패 ${batch?.failed || 0}개`;
    el('current-name').textContent = current?.name || '현재 영상';
    el('current-name').title = current?.relative_path || '';
    const target = current ? (current.state === 'completed' ? 100 : Math.min(99, percentage(current.progress))) : 0;
    if (window.FileWaveforms) FileWaveforms.current(current);
    else animate('current', current ? `${current.id}:${current.started || 0}` : 'empty', target, value => {
      el('current-percent').textContent = current ? `${value}%` : '—';
      el('current-progress').value = value / 100;
    });
    el('current-percent').title = current ? `서버에서 확인된 진행률 ${target}% · 그 범위 안에서 파형·숫자 동시 갱신` : '';
    el('current-progress').setAttribute('aria-label', `현재 영상 확인된 진행률 ${target}%`);
    const elapsed = processing?.started ? clock((Date.now() / 1000) - processing.started) : null;
    el('elapsed').textContent = elapsed ? `경과 ${elapsed}` : batch?.state==='stopped'?'일시중지됨':batch?.state==='stop_requested'?'일시중지 처리 중':running ? '다음 영상 준비 중' : batch && batch.state !== 'draft' ? '처리 종료' : '작업 시작 전';
    const stage = el('processing-stage');
    stage.hidden = !batch || batch.state === 'draft';
    stage.dataset.active = String(running && connected && Date.now() - lastResponse < 5000);
    stage.dataset.error = String(!running && ['failed', 'partial', 'interrupted'].includes(batch?.state));
    document.querySelector('.setup').dataset.uploadLocked = String(Boolean(batch && batch.state !== 'draft'));
    let label = '작업 대기', description = '';
    const phases = {
      model_loading: ['모델 로딩 · 오프라인 CPU/int8', '선택한 로컬 인식 모델을 준비합니다. 준비된 모델은 메모리에서 재사용할 수 있습니다.'],
      audio_analysis: ['음성 분석 · 디코딩 / VAD', '음성을 디코딩하고 무음 구간과 인식용 특징을 분석합니다.'],
      alignment: ['단어 시각 정렬', 'Qwen 공식 정렬 모델로 단어의 실제 음성 시각을 확인합니다.'],
      transcription: ['한국어 자막 인식', '선택한 모델의 확정된 인식 구간에 따라 실제 진행률을 갱신합니다.'],
      saving: ['자막 구간 정리 · 결과 저장', '원본 인식 결과를 보존하고 선택한 단위로 자막을 정리·저장합니다.'],
    };
    if (processing && phases[processing.processing_phase]) {
      [label, description] = phases[processing.processing_phase];
    } else if (processing && processing.progress > 0) {
      label = processing.progress >= .99 ? '자막 인식 · 결과 정리' : '한국어 자막 인식';
      description = '반환된 자막 구간을 기준으로 영상 시간 진행률을 표시합니다. 결과 저장이 완료될 때까지 100%를 표시하지 않습니다.';
    } else if (processing) {
      label = '모델 준비 · 음성 분석 · 첫 구간 처리';
      description = '현재 서버는 모델 로딩·음성 분석·첫 구간 인식을 개별 공개하지 않아 초기 처리를 묶어서 표시합니다.';
    } else if (running) label = '순차 처리 · 다음 영상 준비';
    else if (batch?.state === 'completed') label = '자막 생성 · 결과 저장 완료';
    else if (batch?.state === 'partial') label = batch.completed > 0 ? '일부 실패 · 성공 결과 저장 완료' : '영상 처리 실패 · 오류 확인 필요';
    else if (batch?.state === 'interrupted') label = '작업 중단 · 재시도 필요';
    else if (batch?.state === 'failed') label = '처리 실패 · 오류 확인 필요';
    else if (batch?.state === 'stop_requested') {label='일시중지 처리 중';description=batch.stop_notice||'현재 네이티브 연산과 체크포인트 저장·자원 정리가 끝나기를 기다립니다.';}
    else if (batch?.state === 'stopped') {label='일시중지 완료';description=batch.restart_notice||'확정 체크포인트부터 재개할 수 있습니다.';}
    else if (batch?.state === 'resetting') label='작업 초기화 중 · 새 작업으로 전환하지 않습니다';
    else if (batch?.state === 'reset_failed') label='초기화 미완료 · 디스크·권한 확인 후 재시도';
    el('processing-stage-text').textContent = label;
    const workerError=batch?.storage_error||(batch?.worker&&!batch.worker.accepting
      ?batch.worker.error||'작업 스레드가 중단되었습니다. 서버 상태를 확인해주세요.':null);
    if(workerError){stage.hidden=false;stage.dataset.error='true';stage.dataset.active='false';el('processing-stage-text').textContent='작업 처리 중단 · 상태 확인 필요';}
    stage.title = description;
    if (processing) {
      const key = `${processing.id}:${processing.started || 0}`;
      if (observedJob !== key || observedProgress !== processing.progress) {
        observedJob = key; observedProgress = processing.progress; lastProgress = Date.now();
      }
    } else {observedJob = null; observedProgress = null; lastProgress = 0;}
    const health = el('progress-health');
    health.hidden = !running;
    if (running) {
      const responding = connected && Date.now() - lastResponse < 5000;
      health.classList.toggle('disconnected', !responding);
      const updateTime = processing?.progress_updated ? processing.progress_updated * 1000 : lastProgress;
      const since = updateTime ? clock((Date.now() - updateTime) / 1000) : null;
      const phaseElapsed = processing?.phase_started ? ` · 단계 ${clock(Date.now() / 1000 - processing.phase_started)}` : '';
      const progressDetail = processing && !processing.progress && !processing.progress_updated
        ? ' · 첫 구간 결과 대기' : since ? ` · 진행률 갱신 ${since} 전` : '';
      health.textContent = responding
        ? `서버 응답 유지${phaseElapsed}${progressDetail}`
        : '서버 연결 확인 중 · 추론 상태를 단정할 수 없습니다.';
      health.title = '서버 응답은 추론 스레드의 진행을 보장하지 않습니다. 자막 구간이 반환될 때 실제 진행률이 갱신됩니다.';
    }
    if(workerError){health.hidden=false;health.textContent=workerError;health.classList.add('disconnected');health.title=workerError;}
  }
  window.ProgressStatus = {render, connection};
})();
