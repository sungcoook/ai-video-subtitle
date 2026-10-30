/* A separate UI controller; original editing/download state remains in app.js. */
(() => {
  const el = id => document.getElementById(id);
  const active = task => task && !['ready','failed','cancelled','downloaded','expired'].includes(task.state);
  let task = null, plan = null, planning = false, polling = false, attempted = null, selectedFormat = 'srt';
  const format = () => selectedFormat;
  const encoding = () => format() === 'smi' ? el('batch-download-encoding').value : 'utf-8';
  function menu(open) {
    el('batch-download-menu').hidden = !open;
    el('batch-download-start').setAttribute('aria-expanded',String(open));
  }
  function update() {
    const jobs = state.batch?.jobs || [];
    const started = ['running','completed','partial','failed','interrupted','stopped','stop_requested'].includes(state.batch?.state);
    const eligible = jobs.length >= 2 && started;
    const completed = jobs.filter(j => j.state === 'completed').length;
    el('batch-download-wrap').hidden = !eligible;
    el('batch-download-summary').textContent = `전체 ${jobs.length}개 · 추론 완료 ${completed}개 · 미완료 ${jobs.length-completed}개 · 저장본 ZIP`;
    const blocked = !eligible || !completed || !state.config || state.busy || state.loading || planning || active(task);
    el('batch-download-start').disabled = blocked;
    el('batch-download-start').title = !completed ? '다운로드할 완료 결과가 아직 없습니다.' : '현재 작업의 완료 결과를 ZIP으로 받습니다. 미완료 영상은 확인 후 제외합니다.';
    for(const button of el('batch-download-menu').querySelectorAll('[data-batch-format]')) {
      button.disabled = blocked || (button.dataset.batchFormat==='mp4' && !state.config?.ffmpeg.available);
    }
    if(blocked)menu(false);
    el('batch-download-job').hidden = !task || (!active(task) && task.state !== 'ready' && task.batch_id !== state.batch?.id);
    if (!task) return;
    const labels = {queued:'ZIP 준비 대기', preparing:'저장본 고정 중', rendering:'MP4 순차 렌더링', zipping:'ZIP 파일 생성', ready:'ZIP 준비 완료', failed:'준비 실패', cancelled:'취소됨', downloaded:'ZIP 전송 완료', expired:'ZIP 보관 시간 만료'};
    const count = task.format === 'mp4' ? ` · 렌더 ${task.render_completed}/${task.render_total} · ZIP ${task.completed}/${task.available}` : ` · ${task.completed}/${task.available}개`;
    el('batch-download-status').textContent = `${task.batch_id!==state.batch?.id?'다른 작업 · ':''}${task.downloading?'ZIP 전송 중':labels[task.state] || task.state}${count}${task.current_name?' · '+task.current_name:''}${task.error?' · '+(task.failed_video?task.failed_video+': ':'')+task.error:''}`;
    el('batch-download-status').classList.toggle('error',task.state==='failed');
    el('batch-download-progress').value = task.state==='ready'||task.state==='downloaded'?1:task.format==='mp4'?(task.render_completed+task.completed)/Math.max(1,task.available*2):task.completed/Math.max(1,task.available);
    el('batch-download-cancel').hidden = !active(task) && task.state !== 'ready';
    el('batch-download-file').hidden = task.state !== 'ready';
    el('batch-download-file').disabled = Boolean(task.downloading);
  }
  async function confirmPlan() {
    if (!state.batch || planning) return;
    menu(false);
    planning = true; update();
    try {
      const bid = state.batch.id;
      const result = await api(`/api/batches/${bid}/download-plan?format=${format()}&encoding=${encoding()}`);
      if (bid !== state.batch?.id) return;
      plan = result;
      el('batch-confirm-summary').textContent = `${result.format.toUpperCase()} · 전체 ${result.total}개 / 다운로드 가능 ${result.available}개 / 제외 ${result.excluded_count}개`;
      el('batch-confirm-dirty').hidden = !dirty();
      el('batch-confirm-mp4').hidden = result.format !== 'mp4';
      el('batch-confirm-version').textContent = result.available ? '아래 저장 버전으로 고정합니다. 준비 중 저장한 새로운 변경은 다음 요청에 반영됩니다.' : '완료된 자막 결과가 없습니다. 추론 상태와 인식 결과를 확인해주세요.';
      const files = el('batch-confirm-files'); files.replaceChildren();
      for (const file of result.files) {
        const row = node('div','batch-confirm-file');
        const name = node('span','',file.filename); name.title=file.relative_path;
        row.append(name); files.append(row);
      }
      el('batch-confirm-excluded').hidden = !result.excluded_count;
      el('batch-confirm-excluded').querySelector('ul').replaceChildren(...result.excluded.map(file=>node('li','',`${file.relative_path}: ${file.reason}`)));
      el('batch-confirm-submit').disabled = !result.available;
      el('batch-confirm-submit').textContent = result.excluded_count ? `가능한 ${result.available}개만 ZIP 준비` : '저장본으로 ZIP 준비';
      el('batch-download-dialog').showModal();
    } catch (error) { toast(error.message,true); }
    finally { planning=false;update(); }
  }
  async function begin() {
    if (!plan || planning) return;
    planning=true;el('batch-confirm-submit').disabled=true;update();
    try {
      task=await api(`/api/batches/${plan.batch_id}/downloads`,{method:'POST',body:JSON.stringify({format:plan.format,encoding:plan.encoding,plan_key:plan.plan_key,allow_partial:plan.excluded_count>0})});
      window.BangulStorage.setItem('subtitle-batch-download',task.id);attempted=null;
      el('batch-download-dialog').close();
      toast('마지막 저장본으로 ZIP을 준비합니다.');
      poll();
    } catch(error){toast(error.message,true);}
    finally{planning=false;update();}
  }
  async function receive() {
    if (task?.state !== 'ready') return;
    const id=task.id;attempted=id;
    try {
      const latest=await api(`/api/batch-downloads/${id}`);
      if(task?.id!==id)return;
      task=latest;update();
      if(task.state!=='ready')throw new Error('ZIP이 만료되거나 취소되었습니다. 다시 준비해주세요.');
      if(task.downloading)return;
      triggerDownload(`/api/batch-downloads/${id}/file`);
      toast('ZIP 다운로드를 시작합니다. 브라우저 다운로드 목록에서 완료 여부를 확인하세요.');
    } catch(error){toast(error.message,true);}
  }
  async function poll() {
    if (polling || !task) return;
    polling=true;
    const id=task.id,current=task;
    try {
      const result=await api(`/api/batch-downloads/${id}`);
      // A cancel or receive answered meanwhile is newer than this poll.
      if (task!==current)return;
      task=result;update();
      if(task.state==='ready'&&attempted!==task.id)receive();
      if(['failed','cancelled','downloaded','expired'].includes(task.state))window.BangulStorage.removeItem('subtitle-batch-download');
    } catch(error){if(task===current){task={...task,state:'failed',error:error.message};window.BangulStorage.removeItem('subtitle-batch-download');update();}}
    finally{polling=false;}
  }
  el('batch-download-start').onclick=()=>{setDownloadMenu(false);menu(el('batch-download-menu').hidden);};
  for(const button of el('batch-download-menu').querySelectorAll('[data-batch-format]')) {
    button.onclick=()=>{selectedFormat=button.dataset.batchFormat;confirmPlan();};
  }
  document.addEventListener('click',event=>{if(!event.target.closest('.batch-download-wrap'))menu(false);});
  document.addEventListener('keydown',event=>{if(event.key==='Escape')menu(false);});
  el('batch-download-encoding').onchange=update;
  el('batch-confirm-close').onclick=()=>el('batch-download-dialog').close();
  el('batch-confirm-submit').onclick=begin;
  el('batch-download-file').onclick=receive;
  el('batch-download-cancel').onclick=async()=>{if(!task)return;try{task=await api(`/api/batch-downloads/${task.id}/cancel`,{method:'POST'});window.BangulStorage.removeItem('subtitle-batch-download');update();}catch(error){toast(error.message,true);}};
  const remembered=window.BangulStorage.getItem('subtitle-batch-download');
  if(remembered)task={id:remembered,state:'queued',format:'',available:0,completed:0};
  setInterval(()=>{if(window.ServerControl?.stoppingRequested())return;update();if(task&&(active(task)||task.state==='ready'))poll();},1000);
  window.BatchDownloadUI={update};
  update();
})();
