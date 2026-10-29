/* Presentation only: animate confirmed progress; never predict inference completion. */
(() => {
  const el = id => document.getElementById(id);
  let lastResponse = 0, connected = false;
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
    stage.hidden = true;
    stage.dataset.active = 'false';
    stage.dataset.error = 'false';
    document.querySelector('.setup').dataset.uploadLocked = String(Boolean(batch && batch.state !== 'draft'));
    if(batch?.state==='completed'&&batch.workflow_completed!==jobs.length)el('batch-state').textContent='분석 미완료';
    if(el('workflow-stages')){
      el('workflow-stages').hidden=!current||batch?.state==='draft';
      const phase=current?.workflow_phase||'',done=current?.workflow_state==='completed';
      const index=current?.state!=='completed'?0:phase.startsWith('summary')?3:phase.startsWith('chapter_titles')?2:1;
      el('workflow-stages').querySelectorAll('li').forEach((node,i)=>{
        const paused=['stopped','stop_requested','resetting','reset_failed'].includes(batch?.state);
        const status=done||i<index?'done':i>index||paused?'waiting':['failed','cancelled','blocked','stale','unavailable','queued'].includes(current?.workflow_state)?current.workflow_state:current?.state==='failed'?'failed':current?.state==='stopped'?'waiting':'active';
        node.dataset.state=status;
        node.dataset.pulsing=String(status==='active'&&running&&connected&&Date.now()-lastResponse<5000);
        node.querySelector('small').textContent=status==='done'?'완료':status==='active'?'진행 중':'대기';
        node.title=current?.workflow_error||current?.error||'';

      });
    }
    const workerError=batch?.storage_error||(batch?.worker&&!batch.worker.accepting
      ?batch.worker.error||'작업 스레드가 중단되었습니다. 서버 상태를 확인해주세요.':null);
    const phaseErrors={chapter_titles_failed:'목차별 제목 생성 실패',chapter_failed:'목차 생성 실패',summary_failed:'전체 요약 생성 실패',chapter_titles_cancelled:'목차별 제목 생성 취소',chapter_cancelled:'목차 생성 취소',summary_cancelled:'전체 요약 생성 취소',chapter_blocked:'목차 모델 준비 필요',summary_blocked:'요약 모델 준비 필요',chapter_stale:'목차 갱신 필요',summary_stale:'요약 갱신 필요'};
    const error=workerError||current?.workflow_error||current?.error||phaseErrors[current?.workflow_phase]||(['failed','partial','interrupted','reset_failed'].includes(batch?.state)?'처리 중단 · 오류 확인 후 재시도해주세요.':null);
    if(error){stage.hidden=false;stage.dataset.error='true';el('processing-stage-text').textContent=error;}
    else el('processing-stage-text').textContent='';
    stage.title = error || '';
  }
  window.ProgressStatus = {render, connection};
})();
