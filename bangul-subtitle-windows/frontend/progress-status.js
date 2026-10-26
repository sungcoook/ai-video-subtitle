/* Presentation only: animate confirmed progress; never predict inference completion. */
(() => {
  const el = id => document.getElementById(id);
  let lastResponse = 0, connected = false;
  let observedJob = null, observedProgress = null, lastProgress = 0;
  let summaryKey = null, summaryData = null, summaryNext = 0, summaryPending = false, summaryGeneration = 0;
  const channels = new Map();
  const percentage = value => Math.floor(Math.max(0, Math.min(1, Number(value) || 0)) * 100);
  function summaryDetail(job, active) {
    const key = active ? `${job.id}:${job.revision}` : null;
    if (key !== summaryKey) {
      summaryKey = key; summaryData = null; summaryNext = 0; summaryPending = false; summaryGeneration++;
    }
    if (!key) return '';
    // Reuse the review panel's polling for its selected video, even when folded.
    const shared = window.WholeSummaryUI?.progressFor?.(job.id);
    if (shared === undefined && !summaryPending && Date.now() >= summaryNext && !window.ServerControl?.stoppingRequested()) {
      const generation = summaryGeneration;
      summaryPending = true; summaryNext = Date.now() + 2500;
      api(`/api/videos/${encodeURIComponent(job.id)}/summary`).then(value => {
        if (generation === summaryGeneration) summaryData = {
          status: value.status, phase: value.phase, progress: value.progress,
          requested_source_revision: value.requested_source_revision,
        };
      }).catch(() => { if (generation === summaryGeneration) summaryData = null; })
        .finally(() => { if (generation === summaryGeneration) summaryPending = false; });
    }
    const value = shared === undefined ? summaryData : shared;
    if (value?.status !== 'running' || value.requested_source_revision !== job.revision) return '';
    if (['reducing', 'summary', 'saving'].includes(value.phase)) return '(목차별 요약 종합 중)';
    const p = value.progress || {};
    if (['chunking', 'chapter_summary', 'chapter_reducing'].includes(value.phase) &&
        Number.isInteger(p.chapter_index) && Number.isInteger(p.chapter_count) &&
        p.chapter_index > 0 && p.chapter_index <= p.chapter_count) {
      return `(${p.chapter_index}/${p.chapter_count}번째 목차 요약중)`;
    }
    return '';
  }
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
    const jobs = batch?.jobs || [], processing = jobs.find(job => job.state === 'processing'||job.workflow_state==='processing');
    const running = batch?.state === 'running'||Boolean(processing);
    const finished = [...jobs].reverse().find(job => ['completed', 'failed'].includes(job.state));
    const paused = jobs.find(job => ['stop_requested','stopped'].includes(job.state) && job.started);
    const current = processing || (running ? jobs.find(job => job.state==='completed'&&['queued','blocked'].includes(job.workflow_state))||jobs.find(job => job.state === 'queued') : paused || jobs.find(job=>job.state==='completed'&&job.workflow_state!=='completed')||finished);
    el('batch-state').textContent = statusLabels[batch?.state] || '대기';
    el('queue-completed').textContent = `${batch?.workflow_completed || 0}개 완료`;
    el('failed-count').textContent = `실패 ${batch?.workflow_failed ?? batch?.failed ?? 0}개`;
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
      transcription: ['자막 추론 중', '선택한 모델의 확정된 인식 구간에 따라 실제 진행률을 갱신합니다.'],
      saving: ['자막 구간 정리 · 결과 저장', '원본 인식 결과를 보존하고 선택한 단위로 자막을 정리·저장합니다.'],
    };
    const workflowPhases={chapter_boundaries:'목차 생성 중',chapter_titles:'목차별 제목 생성 중',summary_generation:'전체 요약 생성 중',chapter_waiting:'목차 생성 대기',summary_waiting:'전체 요약 생성 대기',chapter_blocked:'목차 모델 준비를 기다리는 중',summary_blocked:'요약 모델 준비를 기다리는 중',chapter_titles_failed:'목차별 제목 생성 실패',chapter_titles_cancelled:'목차별 제목 생성 취소',chapter_failed:'목차 생성 실패 · 재시도 필요',summary_failed:'전체 요약 생성 실패 · 재시도 필요',chapter_cancelled:'목차 생성 취소됨',summary_cancelled:'전체 요약 생성 취소됨',chapter_stale:'목차 갱신 필요',summary_stale:'전체 요약 갱신 필요'};
    if (current?.state==='completed' && current.workflow_state!=='completed' && workflowPhases[current.workflow_phase]) {
      label=workflowPhases[current.workflow_phase];
      description=current.workflow_error||'자막은 검토할 수 있습니다. 목차·제목·전체 요약이 모두 저장되면 처리완료로 표시합니다.';
    } else if (processing && phases[processing.processing_phase]) {
      [label, description] = phases[processing.processing_phase];
    } else if (processing && processing.progress > 0) {
      label = processing.progress >= .99 ? '자막 추론 · 결과 정리' : '자막 추론 중';
      description = '반환된 자막 구간을 기준으로 영상 시간 진행률을 표시합니다. 결과 저장이 완료될 때까지 100%를 표시하지 않습니다.';
    } else if (processing) {
      label = '모델 준비 · 음성 분석 · 첫 구간 처리';
      description = '현재 서버는 모델 로딩·음성 분석·첫 구간 인식을 개별 공개하지 않아 초기 처리를 묶어서 표시합니다.';
    } else if (running) label = '순차 처리 · 다음 영상 준비';
    else if (batch?.state === 'completed') label = batch.workflow_completed===jobs.length?'자막·목차·전체 요약 생성 완료':'목차·전체 요약 확인 필요';
    else if (batch?.state === 'partial') label = batch.completed > 0 ? '일부 실패 · 성공 결과 저장 완료' : '영상 처리 실패 · 오류 확인 필요';
    else if (batch?.state === 'interrupted') label = '작업 중단 · 재시도 필요';
    else if (batch?.state === 'failed') label = '처리 실패 · 오류 확인 필요';
    else if (batch?.state === 'stop_requested') {label='일시중지 처리 중';description=batch.stop_notice||'일시중지되었습니다.';}
    else if (batch?.state === 'stopped') {label='일시중지 완료';description=batch.restart_notice||'확정 체크포인트부터 재개할 수 있습니다.';}
    else if (batch?.state === 'resetting') label='작업 초기화 중 · 새 작업으로 전환하지 않습니다';
    else if (batch?.state === 'reset_failed') label='초기화 미완료 · 디스크·권한 확인 후 재시도';
    el('processing-stage-text').textContent = label;
    if(batch?.state==='completed'&&batch.workflow_completed!==jobs.length)el('batch-state').textContent='분석 미완료';
    if(el('workflow-stages')){
      el('workflow-stages').hidden=!current||batch?.state==='draft';
      const phase=current?.workflow_phase||'',done=current?.workflow_state==='completed';
      const index=current?.state!=='completed'?0:phase.startsWith('summary')?3:phase.startsWith('chapter_titles')?2:1;
      const detail=summaryDetail(current,Boolean(current&&phase==='summary_generation'&&current.workflow_state==='processing'&&batch?.state!=='stopped'));
      el('workflow-stages').querySelectorAll('li').forEach((node,i)=>{
        const status=done||i<index?'done':i>index?'waiting':['failed','cancelled','blocked','stale','unavailable','queued'].includes(current?.workflow_state)?current.workflow_state:current?.state==='failed'?'failed':current?.state==='stopped'?'waiting':'active';
        node.dataset.state=status;node.querySelector('small').textContent=i===3&&status==='active'&&detail?detail:{done:'완료',waiting:'대기',active:'진행 중',failed:'실패',cancelled:'취소',blocked:'모델 준비 필요',stale:'갱신 필요',unavailable:'대기',queued:'대기'}[status];
      });
    }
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
      const phaseElapsed = processing?.state==='processing'&&processing?.phase_started ? ` · 단계 ${clock(Date.now() / 1000 - processing.phase_started)}` : '';
      const progressDetail = processing?.state==='completed'?' · 자막 추론 완료':processing && !processing.progress && !processing.progress_updated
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
