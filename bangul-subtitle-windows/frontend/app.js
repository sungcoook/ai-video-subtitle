'use strict';
const $ = id => document.getElementById(id);
const state = {config:null,model:'turbo',batches:[],batch:null,selected:null,result:null,reviewedJob:null,draft:new Map(),editing:false,source:null,busy:false,loading:false,version:0,render:null,changed:[],diffIndex:-1,remoteRevision:null};
const statusLabels = {waiting:'대기',queued:'대기',processing:'처리 중',completed:'완료',failed:'실패',draft:'등록됨',running:'처리 중',partial:'일부 실패',interrupted:'중단됨',rendering:'렌더링 중',stop_requested:'일시중지 처리 중',stopped:'일시중지됨',resetting:'작업 초기화 중',reset_failed:'초기화 재시도 필요'};
let toastTimer;
const OFFLINE_MESSAGE='서버에 연결하지 못했습니다. 서버 실행 상태를 확인해주세요.';
function setDownloadMenu(open){$('download-menu').hidden=!open;$('download-toggle').setAttribute('aria-expanded',String(open));}
function toast(message,error=false){$('toast').textContent=message;$('toast').classList.toggle('error',error);$('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>{$('toast').hidden=true;},error?10000:5000);}
function appURL(path){const url=new URL(path.replace(/^\/+/,''),document.baseURI);if(url.origin!==location.origin)throw new Error('Only same-origin application URLs are allowed');return url.href;}
async function api(path,options={}){const headers={'X-Workspace-Token':state.config?.token||'',...options.headers};if(options.body && !(options.body instanceof FormData)) headers['Content-Type']='application/json';let response;try{response=await fetch(appURL(path),{...options,headers});}catch(e){if(e.name==='AbortError')throw e;throw new Error(OFFLINE_MESSAGE);}if(!response.ok){let message='요청에 실패했습니다.';try{const data=await response.json();message=typeof data.detail==='string'?data.detail:'요청 형식을 확인해주세요.';}catch{}throw new Error(message);}return response.json();}
function node(tag,className,text){const el=document.createElement(tag);if(className)el.className=className;if(text!==undefined)el.textContent=text;return el;}
function dirty(){return window.SegmentEditor?.active()?SegmentEditor.dirty():state.result && state.result.segments.some(s=>state.draft.get(s.id)!==s.saved_text);}
function editPayload(){return window.SegmentEditor?.active()?SegmentEditor.payload():{changes:draftChanges()};}
function discard(){if(dirty() && !confirm('저장되지 않은 변경사항을 취소하고 이동할까요?'))return false;window.SegmentEditor?.cancel();state.editing=false;state.draft.clear();return true;}
function timecode(seconds){let ms=Math.round(Math.max(0,seconds)*1000);const h=Math.floor(ms/3600000);ms%=3600000;const m=Math.floor(ms/60000);ms%=60000;const s=Math.floor(ms/1000);ms%=1000;return `${String(h).padStart(2,'0')}:${String(m).padStart(2,'0')}:${String(s).padStart(2,'0')},${String(ms).padStart(3,'0')}`;}
function setConnected(yes){if(window.ServerControl?.connection(yes))return;ProgressStatus.connection(yes);$('connection-dot').classList.toggle('connected',yes);$('connection-text').textContent=yes?'서버 연결됨':'연결 재시도 중';}
async function refreshHistory(){state.batches=await api('/api/batches');const select=$('batch-select');select.replaceChildren(new Option('새 작업',''));for(const b of state.batches){const date=new Date(b.created*1000).toLocaleString('ko-KR',{month:'numeric',day:'numeric',hour:'2-digit',minute:'2-digit'});select.add(new Option(`${date} · ${statusLabels[b.state]||b.state}`,b.id));}select.value=state.batch?.id||'';}
function connectEvents(){
 state.source?.close();if(!state.batch)return;const bid=state.batch.id;
 const source=new EventSource(appURL(`/api/batches/${bid}/events`));state.source=source;
 source.addEventListener('history-deleted',()=>{source.close();refreshHistory().catch(()=>{});if(dirty())toast('다른 화면에서 이 기록을 휴지통으로 이동했습니다. 초안은 유지됩니다. 기록 관리에서 복원한 뒤 저장해주세요.',true);else openBatch('').catch(e=>toast(e.message,true));});
 source.addEventListener('server-shutdown',()=>window.ServerControl?.accepted());
 source.onmessage=event=>{
  if(window.ServerControl?.stoppingRequested())return;
  if(state.batch?.id!==bid)return;
  const oldState=state.batch.state;state.batch=JSON.parse(event.data);
  setConnected(true);renderQueue();renderProgress();updateControls();
  const selected=state.batch.jobs.find(j=>j.id===state.selected);
  const reviewStale=selected&&(state.reviewedJob?.id!==selected.id||state.reviewedJob?.state!==selected.state);
  const resultStale=selected&&state.result&&(state.result.job.state!==selected.state||state.result.job.revision!==selected.revision);
  const needsCompletedResult=selected?.state==='completed'&&(!state.result||resultStale);
  if(reviewStale&&!state.editing&&!needsCompletedResult)renderResult();
  if(resultStale&&!state.loading){
   if(state.editing){if(state.remoteRevision!==selected.revision){state.remoteRevision=selected.revision;toast('다른 화면에서 자막이 저장되었습니다. 현재 초안은 유지되며 저장하면 충돌을 확인합니다.',true);}}
   else loadResult(selected.id);
  }else if(needsCompletedResult&&!state.loading){loadResult(selected.id);}
  if(oldState!==state.batch.state)refreshHistory().catch(()=>{});
 };
 source.onerror=()=>setConnected(false);
}
async function openBatch(id){
 if(state.busy)return;
 if(!discard()){$('batch-select').value=state.batch?.id||'';return;}
 state.source?.close();state.batch=null;state.result=null;state.selected=null;state.remoteRevision=null;
 state.version++;state.loading=false;state.busy=true;
 renderQueue();renderProgress();renderResult();updateControls();
 try{
  if(id){
   state.batch=await api(`/api/batches/${id}`);
   setModelChoice(state.batch.model);
   state.selected=state.batch.jobs[0]?.id||null;
   window.BangulStorage.setItem('subtitle-batch',id);
   setIntervalChoice(state.batch.interval_seconds,state.batch.segmentation_mode);
   connectEvents();
  }else {window.BangulStorage.removeItem('subtitle-batch');setModelChoice(null);setIntervalChoice(null,'auto');}
  renderQueue();renderProgress();renderResult();
  if(state.selected)await loadResult(state.selected);
 }finally{state.busy=false;updateControls();}
}
function setModelChoice(model){
 const match=state.config?.models.find(item=>item.id===model||item.repo_id===model);
 state.model=match?.id||(model?null:state.config?.default_model||'turbo');
}
function updateModelControls(draft){
 const buttons=[...$('models').querySelectorAll('[data-model]')];
 for(const button of buttons){
  const model=state.config?.models.find(item=>item.id===button.dataset.model),checked=button.dataset.model===state.model;
  button.disabled=!draft||state.busy||!model;
  button.setAttribute('aria-checked',String(checked));
  button.tabIndex=checked?0:-1;
  button.title=model?model.description+(model.available?'':' · 로컬 모델 파일을 준비해주세요.'):'모델 선택을 적용하려면 서버를 다시 시작해주세요.';
 }
 if(!buttons.some(button=>button.tabIndex===0&&!button.disabled)){
  const first=buttons.find(button=>!button.disabled);if(first)first.tabIndex=0;
 }
}
function intervalValue(){
 if(['auto','adaptive','sentence'].includes($('interval-select').value))return null;
 const value=Number($('interval-select').value);
 return Number.isFinite(value)&&value>=1&&value<=60?value:NaN;
}
function intervalMode(){return ['sentence','adaptive'].includes($('interval-select').value)?$('interval-select').value:intervalValue()===null?'auto':'time';}
function intervalLabel(value,mode){return mode==='adaptive'?'가독성 최적화':mode==='sentence'?'문장 우선 (이전)':value==null?'자동':`${value}초 목표`;}
function setIntervalChoice(value,mode){
 for(const option of [...$('interval-select').options])if(option.dataset.legacy)option.remove();
 const preset=['sentence','adaptive'].includes(mode)?mode:value==null?'auto':String(value);
 const exists=[...$('interval-select').options].some(o=>o.value===preset);
 if(!exists){const option=new Option(mode==='sentence'?'문장 우선 · 과거 작업 설정':`${value}초 · 과거 작업 설정`,preset);option.dataset.legacy='true';$('interval-select').add(option);}
 $('interval-select').value=preset;
 updateIntervalHelp();
}
function updateIntervalHelp(){
 const value=intervalValue();
 $('interval-help').textContent=intervalMode()==='adaptive'?'연속된 짧은 자막과 긴 자막을 문장·구절 단위로 정리합니다. 대화·긴 공백을 구분하며 확인이 필요한 구간은 표시합니다.':intervalMode()==='sentence'?'이전 문장 우선 작업의 설정입니다. 적응형 모드로 변환하지 않습니다.':Number.isNaN(value)?'분할 방식을 선택해주세요.':value===null?'모델의 인식 구간을 바탕으로 과도하게 짧거나 긴 자막을 원문과 시각을 유지하며 정리합니다.':`약 ${value}초로 단어를 묶습니다. 단어·무음 경계에 따라 길이가 달라질 수 있습니다.`;
}
function updateControls(){const resetting=['resetting','reset_failed'].includes(state.batch?.state);const active=['running','stop_requested','resetting'].includes(state.batch?.state);const draft=!state.batch||state.batch.state==='draft';const selectedModel=state.config?.models.find(m=>m.id===state.model),available=selectedModel?.available;const ready=state.result?.job.state==='completed'&&!state.loading&&!resetting;const blocked=state.busy||state.loading||resetting;for(const id of ['pick-video','pick-folder'])$(id).disabled=!draft||state.busy;$('drop-zone').setAttribute('aria-disabled',String(!draft||state.busy));if(!draft||state.busy)setUploadChooser(false);$('batch-select').disabled=state.busy;$('new-batch').disabled=state.busy;
 window.HistoryUI?.update();
 updateQueueControls();
 updateModelControls(draft);
 $('interval-select').disabled=!draft||state.busy;
 const interval=intervalValue();updateIntervalHelp();
 const worker=state.batch?.worker||state.config?.worker, workerError=state.batch?.storage_error||(worker&&!worker.accepting?(worker.error||'작업 스레드가 중단되었습니다. 서버 상태를 확인해주세요.'):null);
 $('start').disabled=Boolean(workerError)||state.busy||!draft||!state.batch?.jobs.length||!available||Number.isNaN(interval);$('start-reason').textContent=workerError||(active?'현재 작업이 끝난 후 새 작업을 시작할 수 있습니다.':!draft?'새 영상을 처리하려면 새 작업을 만들어주세요.':!selectedModel?'모델을 선택해주세요.':!available?`${selectedModel.label} 모델의 로컬 파일이 없습니다. download_models.bat으로 준비해주세요.`:Number.isNaN(interval)?'자막 구간 단위를 1~60초로 입력해주세요.':!state.batch?.jobs.length?'동영상을 먼저 등록해주세요.':`${state.batch.jobs.length}개 · ${selectedModel.label} · ${intervalLabel(interval,intervalMode())} · 이름순으로 한 번에 하나씩 처리합니다.`);
 updateGenerationControls(workerError);
 const index=state.batch?.jobs.findIndex(j=>j.id===state.selected)??-1;$('previous').disabled=blocked||index<=0;$('next').disabled=blocked||index<0||index>=state.batch.jobs.length-1;
 $('edit').hidden=state.editing;$('compare').hidden=state.editing;$('save').hidden=!state.editing;$('cancel').hidden=!state.editing;$('edit').disabled=!ready||blocked;$('compare').disabled=!ready||blocked;$('save').disabled=!dirty()||state.busy;$('cancel').disabled=state.busy;$('download-toggle').disabled=!ready||blocked;$('download-mp4').disabled=!state.config?.ffmpeg.available||state.render?.pending||state.editing;
 $('download-version').textContent=dirty()?'미저장 변경은 제외 · 마지막 저장본 다운로드':'모든 형식은 마지막 저장본 기준';
 for(const fmt of ['txt','srt','vtt','smi'])$('download-'+fmt).disabled=!ready||blocked;
 $('smi-encoding').disabled=!ready||blocked;if(!ready||blocked)setDownloadMenu(false);updateRenderLabel();window.BatchDownloadUI?.update();window.AnalysisUI?.sync();}
function updateRenderLabel(){const render=state.render;if(!render){$('render-state').textContent='';return;}if(render.job!==state.selected){$('render-state').textContent=render.pending?'다른 영상 MP4 처리 중':'';return;}$('render-state').textContent=render.state==='queued'?'MP4 생성 대기':render.state==='rendering'?'MP4 렌더링 중':render.state==='completed'?'MP4 준비 완료 · 마지막 저장본':render.state==='failed'?'MP4 생성 실패':render.pending?'MP4 상태 확인 중':'';}
function processingTimeLabel(job){
 if(job.state!=='completed'||!Number.isFinite(job.started)||!Number.isFinite(job.finished)||job.finished<job.started)return '—';
 const seconds=Math.floor(job.finished-job.started);
 return `${String(Math.floor(seconds/60)).padStart(2,'0')}분 ${String(seconds%60).padStart(2,'0')}초`;
}
const queueRows = new Map();
function updateQueueControls(){
 for(const row of queueRows.values()){
  row.querySelector('.queue-name').disabled=state.busy;
  row.querySelector('.retry').disabled=state.batch?.state==='running'||state.busy;
 }
}
function renderQueue(){
 const root=$('queue'), jobs=state.batch?.jobs||[], ids=new Set(jobs.map(job=>job.id));
 $('queue-count').textContent=jobs.length;
 for(const [id,row] of queueRows)if(!ids.has(id)){row.remove();queueRows.delete(id);}
 window.FileWaveforms?.sync(jobs);
 if(!jobs.length){if(!root.querySelector('.queue-empty'))root.append(node('p','queue-empty','등록한 영상이 이곳에 표시됩니다.'));return;}
 root.querySelector('.queue-empty')?.remove();
 for(const [index,job] of jobs.entries()){
  let row=queueRows.get(job.id);
  if(!row){
   row=node('div','queue-row');row.dataset.job=job.id;
   row.append(node('span','queue-number'));
   const button=node('button','queue-name');button.append(node('span'),node('small'));button.onclick=()=>selectJob(job.id);row.append(button);
   row.append(node('span','status'));
   const retry=node('button','retry','재시도');retry.onclick=()=>retryJob(job.id);row.append(retry);
   queueRows.set(job.id,row);
  }
  if(root.children[index]!==row)root.insertBefore(row,root.children[index]||null);
  row.classList.toggle('selected',job.id===state.selected);
  row.querySelector('.queue-number').textContent=String(job.position+1);
  const button=row.querySelector('.queue-name');button.title=job.relative_path;
  if(job.id===state.selected)button.setAttribute('aria-current','true');else button.removeAttribute('aria-current');
  button.querySelector('span').textContent=job.name;
  button.querySelector('small').textContent=job.relative_path!==job.name?job.relative_path:'';
  button.querySelector('small').hidden=job.relative_path===job.name;
  const complete=job.workflow_state==='completed',label=row.querySelector('.status');
  const active=!['stopped','stop_requested','resetting','reset_failed'].includes(state.batch.state)&&(job.state==='processing'||job.workflow_state==='processing');
  label.className=`status ${complete?'completed':active?'processing':'waiting'}`;
  label.textContent=complete?'완료':active?'진행 중':'대기';
  label.title=job.workflow_error||job.error||'';
  const retry=row.querySelector('.retry');retry.hidden=job.state!=='failed';
 }
 updateQueueControls();
}
function renderProgress(){ProgressStatus.render(state.batch);}
async function selectJob(id){if(state.busy||id===state.selected)return;if(!discard())return;state.selected=id;state.result=null;state.remoteRevision=null;renderQueue();renderResult();await loadResult(id);}
async function loadResult(id){const version=++state.version;state.loading=true;updateControls();try{const result=await api(`/api/videos/${id}/subtitles`);if(version!==state.version||id!==state.selected)return;state.result=result;state.remoteRevision=null;state.draft=new Map(result.segments.map(s=>[s.id,s.saved_text]));state.editing=false;renderResult();}catch(error){if(version===state.version)toast(error.message,true);}finally{if(version===state.version){state.loading=false;updateControls();}}}
const DOWNLOAD_FORMATS=['txt','srt','vtt','smi'];
function draftChanges(){return (state.result?.segments||[]).filter(s=>state.draft.get(s.id)!==s.saved_text).map(s=>({id:s.id,text:state.draft.get(s.id)}));}
function formatEncoding(fmt){return fmt==='smi'?$('smi-encoding').value:'utf-8';}
function reviewCaptionText(value){
 const content=node('div','segment-text');let cursor=0;
 // Hide line-leading spacing only in the reading view; retain exact DOM/source text.
 for(const match of value.matchAll(/^[^\S\r\n\u2028\u2029]+/gm)){
  content.append(document.createTextNode(value.slice(cursor,match.index)));
  const space=node('span','review-leading-space',match[0]);space.hidden=true;space.setAttribute('aria-hidden','true');content.append(space);
  cursor=match.index+match[0].length;
 }
 content.append(document.createTextNode(value.slice(cursor)));return content;
}
function renderResult(){
 ReviewPlayer.sync();
 const job=state.batch?.jobs.find(j=>j.id===state.selected);
 state.reviewedJob=job?{id:job.id,state:job.state}:null;
 $('file-name').textContent=job?.name||'선택된 영상 없음';$('file-name').title=job?.relative_path||'';
 $('file-position').textContent=job?`${job.position+1} / ${state.batch.jobs.length}`:'0 / 0';
 const body=$('subtitle-body'),rows=$('subtitle-rows'),scroll=body.scrollTop;rows.replaceChildren();rows.dataset.chaptersKey='';body.dataset.gapKey='';
 const segments=state.result?.segments||[],quality=state.result?.segmentation_quality;
 $('segment-count').textContent=`${segments.length}개 구간${quality?.needs_review?' · 분할 검토 필요':''}`;
 $('segment-count').title=quality?`현재 저장본 · ${quality.fragmented_cues}개 구간의 과분할 징후 · 1초 미만 ${quality.short_under_1s}개 · 긴 구간 ${Math.max(quality.long_over_8s,quality.long_over_48chars)}개 · 읽기 부담 ${quality.high_reading_speed}개`:job?.segmentation_note||'';
 // Segmentation diagnostics remain in the response; no auxiliary split UI.
 const emptyResult=!job||!state.result||job.state!=='completed'||!segments.length;body.classList.toggle('has-empty-state',emptyResult);
 if(emptyResult){
  const empty=node('div','empty-state');let title='검토할 자막을 기다리고 있습니다',text='왼쪽에서 동영상을 등록하고 자막 생성을 시작해주세요. 완료된 영상은 처리 중에도 검토할 수 있습니다.';
  if(job){title=job.state==='completed'?'인식된 자막이 없습니다':job.state==='failed'?'영상 처리에 실패했습니다':job.state==='processing'?'방울이가 영상을 보면서 자막을 만드는 중이에요':'자막 생성 대기 중';text=job.error||(job.state==='completed'?'무음이거나 인식 가능한 음성이 없는 영상일 수 있습니다.':job.state==='processing'?'왼쪽 처리 현황에서 실제 진행 상태를 확인할 수 있습니다.':'작업을 시작하면 이름순으로 처리됩니다.');}
  if(job?.state==='stop_requested'){title='일시중지 처리 중입니다';text=state.batch.stop_notice||'일시중지되었습니다.';}
  if(job?.state==='stopped'){title='자막 생성을 일시중지했습니다';text=state.batch.restart_notice||'재시작하면 마지막 확정 체크포인트부터 이어서 생성합니다.';}
  if(job?.state==='processing'){
   const image=node('img','processing-mascot');image.src=appURL('/assets/images/bangwooli_working.png?v=c17a20eb');image.alt='노트북으로 자막을 만드는 방울이';image.width=180;image.height=180;empty.append(image);
  }
  empty.append(node('h3','',title),node('p','',text));rows.append(empty);
 }else{
  const fragment=document.createDocumentFragment();
  if(state.editing)window.SegmentEditor?.toolbar(fragment);
  for(const [index,s] of segments.entries()){
   const row=node('div','segment');row.dataset.segment=s.id;row.append(node('span','segment-number',String(s.sequence).padStart(3,'0')));
   row.append(ReviewPlayer.jumpButton(s));
   const content=node('div','segment-content');
   if(state.editing){
    const input=node('textarea');input.rows=1;input.value=state.draft.get(s.id)??s.saved_text;input.maxLength=10000;input.setAttribute('aria-label',`${s.sequence}번 자막 문구`);
    input.oninput=()=>{state.draft.set(s.id,input.value);window.KoreanReview?.changed(s.id);window.SegmentEditor?.changed();updateControls();ReviewPlayer.draftChanged();};content.append(window.KoreanReview?KoreanReview.attach(input,s):input);
    content.append(node('div','edit-segment-time',`${timecode(s.start).replace(',','.')} ~ ${timecode(s.end).replace(',','.')}`));
    window.SegmentEditor?.attach(content,s,index);
   }else{
    content.append(reviewCaptionText(s.saved_text));
    const issue=window.SubtitleQuality?.suspicious(s.saved_text);
    if(issue){
     const replacement=s.saved_text.includes('\uFFFD');
     const matches=(state.result.recognition_original||[]).some(original=>original.start<s.end&&original.end>s.start&&
      (replacement?original.text.includes('\uFFFD'):/[\u0590-\u05ff\u0600-\u06ff\u0400-\u04ff]{2}/u.test(original.text)));
     const note=node('p','segment-warning','문자 확인 필요');
     note.title=issue+' '+(matches?'겹치는 인식 원본에도 같은 종류의 문자가 있습니다.':'겹치는 인식 원본과 저장 자막을 비교해주세요.');content.append(note);
    }
   }
   row.append(content);fragment.append(row);
  }
  rows.append(fragment);
 }
 updateControls();window.AnalysisUI?.rendered();body.scrollTop=scroll;ReviewPlayer.rendered();window.KoreanReview?.sync();window.DictionaryLearning?.sync();window.SegmentEditor?.refresh();window.SubtitleInputSize?.fitAll();
}
async function retryJob(id){if(state.busy)return;state.busy=true;updateControls();try{try{await api(`/api/videos/${id}/retry`,{method:'POST'});}catch(e){if(!e.message.includes('처음부터')||!confirm(`${e.message}\n확정 구간을 재사용하지 않고 이 영상만 처음부터 처리할까요?`))throw e;await api(`/api/videos/${id}/retry`,{method:'POST',body:JSON.stringify({allow_from_beginning:true})});}toast('실패한 영상을 다시 처리합니다.');}catch(e){toast(e.message,true);}finally{state.busy=false;updateControls();}}
async function uploadFiles(items){if(state.busy||state.batch&&state.batch.state!=='draft')return;const max=state.config.max_files;if(items.length>max){toast(`한 번에 최대 ${max}개까지 등록할 수 있습니다.`,true);return;}if(!items.length){toast('선택한 폴더에 파일이 없습니다.');return;}const form=new FormData();for(const item of items)form.append('files',item.file,item.file.name);form.append('relative_paths',JSON.stringify(items.map(i=>i.path)));if(state.batch)form.append('batch_id',state.batch.id);state.busy=true;updateControls();$('upload-status').hidden=false;$('upload-status').querySelector('span').textContent='서버로 파일 전송 중';const progress=$('upload-status').querySelector('progress');progress.value=0;
 try{const result=await new Promise((resolve,reject)=>{const xhr=new XMLHttpRequest();xhr.open('POST',appURL('/api/uploads'));xhr.setRequestHeader('X-Workspace-Token',state.config.token);xhr.upload.onprogress=e=>{if(e.lengthComputable){progress.value=e.loaded/e.total*100;if(e.loaded===e.total)$('upload-status').querySelector('span').textContent='영상 형식 검증 및 대기열 등록 중';}};xhr.onload=()=>{let data;try{data=JSON.parse(xhr.responseText);}catch{return reject(new Error('서버 응답을 확인할 수 없습니다.'));}xhr.status>=200&&xhr.status<300?resolve(data):reject(new Error(typeof data.detail==='string'?data.detail:'등록에 실패했습니다.'));};xhr.onerror=()=>reject(new Error('전송 연결이 끊겼습니다. 작업 기록을 확인한 뒤 다시 등록해주세요.'));xhr.send(form);});const rejected=$('upload-rejections');rejected.hidden=!result.rejected.length;rejected.querySelector('summary').textContent=`등록 제외 ${result.rejected.length}개`;rejected.querySelector('ul').replaceChildren(...result.rejected.map(r=>node('li','',`${r.name}: ${r.reason}`)));if(result.batch){state.batch=result.batch;window.BangulStorage.setItem('subtitle-batch',result.batch.id);connectEvents();if(!state.selected){state.selected=result.batch.jobs[0]?.id;await loadResult(state.selected);}await refreshHistory();}renderQueue();renderProgress();toast(`${result.accepted}개 영상 등록${result.rejected.length?` · ${result.rejected.length}개 제외`:''}`);}catch(e){toast(e.message,true);}finally{state.busy=false;$('upload-status').hidden=true;updateControls();$('files-input').value='';$('folder-input').value='';}}
async function droppedFiles(dataTransfer){const result=[];async function walk(entry,parent=''){if(entry.isFile){const file=await new Promise((resolve,reject)=>entry.file(resolve,reject));result.push({file,path:parent+entry.name});if(result.length>state.config.max_files)throw new Error(`최대 ${state.config.max_files}개까지 등록할 수 있습니다.`);}else if(entry.isDirectory){const reader=entry.createReader();let batch;while((batch=await new Promise((resolve,reject)=>reader.readEntries(resolve,reject))).length)for(const child of batch)await walk(child,parent+entry.name+'/');}}const entries=[...dataTransfer.items].map(i=>i.webkitGetAsEntry?.()).filter(Boolean);if(entries.length){for(const entry of entries)await walk(entry);}else for(const file of dataTransfer.files)result.push({file,path:file.name});return result;}
async function start(){if(state.busy)return;if(state.batch?.state==='stopped')return restartGeneration();const interval=intervalValue();if(Number.isNaN(interval)){toast('자막 구간 단위를 1~60초로 입력해주세요.',true);return;}state.busy=true;updateControls();try{state.batch=await api(`/api/batches/${state.batch.id}/start`,{method:'POST',body:JSON.stringify({model:state.model,interval_seconds:interval,segmentation_mode:intervalMode()})});renderQueue();renderProgress();renderResult();toast('자막 생성을 시작했습니다.');}catch(e){toast(e.message,true);}finally{state.busy=false;updateControls();}}

function updateGenerationControls(workerError){
 const status=state.batch?.state, supported=state.config?.capabilities?.checkpoint_control===1;
 $('start-label').textContent=status==='running'?'자막 생성 중':status==='stop_requested'?'일시중지 처리 중':status==='stopped'?'재시작':status==='resetting'?'작업 초기화 중':'자막 생성 시작';
 const reset=status==='stopped'||status==='reset_failed';
 $('generation-control-label').textContent=status==='stop_requested'?'일시중지 중':status==='resetting'?'초기화 중':reset?'작업 초기화':'일시중지';
 $('generation-control-icon').setAttribute('href',reset?'#i-edit-undo':'#i-pause-circle');
 $('generation-control').disabled=state.busy||!supported||!(status==='running'||reset)||Boolean(reset&&state.config?.capabilities?.batch_reset!==1);
 if(status==='stopped')$('start').disabled=state.busy||!supported||Boolean(workerError);
 if(status==='stop_requested'||status==='resetting'||status==='reset_failed')$('start').disabled=true;
 if(status==='stop_requested')$('start-reason').textContent=state.batch.stop_notice||'현재 처리 단계를 정리한 뒤 일시중지합니다.';
 if(status==='stopped')$('start-reason').textContent=workerError||state.batch.restart_notice||'확정된 체크포인트부터 재개합니다.';
 if(status==='reset_failed')$('start-reason').textContent='초기화가 완료되지 않았습니다. 디스크·권한을 확인한 뒤 작업 초기화를 재시도해주세요.';
 // Emphasis follows the existing availability decision; reset stays secondary.
 $('generation-control').classList.toggle('primary',status==='running'&&!$('generation-control').disabled);
}
async function restartGeneration(){
 const id=state.batch?.id;if(!id||state.busy)return;
 state.busy=true;updateControls();
 try{
  let result;
  try{result=await api(`/api/batches/${id}/restart`,{method:'POST',body:'{}'});}
  catch(e){if(!e.message.includes('처음부터')||!confirm(e.message+'\n완료 영상은 보존합니다. 해당 영상만 처음부터 다시 추론할까요?'))throw e;
   result=await api(`/api/batches/${id}/restart`,{method:'POST',body:JSON.stringify({allow_from_beginning:true})});}
  if(state.batch?.id===id){state.batch=result;renderQueue();renderProgress();toast('체크포인트를 확인하고 자막 생성을 재개했습니다.');}
 }catch(e){toast(e.message,true);}finally{state.busy=false;updateControls();}
}
async function controlGeneration(){
 const id=state.batch?.id,status=state.batch?.state;if(!id||state.busy)return;
 state.busy=true;updateControls();
 try{
  if(status==='running'){
   const result=await api(`/api/batches/${id}/stop`,{method:'POST'});
   if(state.batch?.id===id){state.batch=result;renderQueue();renderProgress();toast(result.state==='stop_requested'?'일시중지를 요청했습니다. 현재 처리 단계가 정리되면 중지됩니다.':result.state==='stopped'?'일시중지되었습니다.':'현재 작업은 이미 종료되었습니다.');}
  }else if(status==='stopped'||status==='reset_failed'){
   const plan=await api(`/api/batches/${id}/reset-plan`);
   if(!confirm(plan.warning+'\n\n대상 영상:\n'+plan.names.join('\n')))return;
   const result=await api(`/api/batches/${id}/reset`,{method:'POST',body:JSON.stringify({plan_key:plan.plan_key,confirm:true})});
   if(result.reset_complete){state.source?.close();state.busy=false;await openBatch('');await refreshHistory();toast('현재 작업의 초기화가 완료됐습니다.');}
  }
 }catch(e){toast(e.message,true);}finally{state.busy=false;updateControls();}
}
$('generation-control').onclick=controlGeneration;
async function save(){
 if(state.busy||!state.editing||!dirty())return;
 // Do not interrupt an IME composition or replace its textarea on response.
 if($('subtitle-body').querySelector('textarea[data-composing]')){toast('한글 입력을 완료한 후 변경 저장을 눌러주세요.');return;}
 const changes=draftChanges(),excluded=window.KoreanReview?.learningExclusions()||[],job=state.selected;
 state.busy=true;updateControls();
 try{
  const result=await api(`/api/videos/${job}/subtitles`,{method:'PUT',body:JSON.stringify({revision:state.result.job.revision,...editPayload()})});
  // Keep the live draft: input and dictionary corrections may have continued
  // after the request snapshot. Only the saved baseline advances.
  if(window.SegmentEditor?.active())SegmentEditor.accepted(result);else state.result=result;
  const composing=Boolean($('subtitle-body').querySelector('textarea[data-composing]'));
  if(dirty()||composing){
   state.editing=true;ReviewPlayer.draftChanged();window.KoreanReview?.sync();
   toast('요청한 내용은 저장했습니다. 이후 입력은 초안으로 유지됩니다. 입력 완료 후 다시 저장해주세요.');
  }else{
   state.draft=new Map(result.segments.map(s=>[s.id,s.saved_text]));state.editing=false;renderResult();
   toast('변경사항을 저장했습니다.');
  }
  if(changes.length)window.DictionaryLearning?.afterSave(job,result.job.revision,excluded);
 }catch(e){toast(e.message,true);}finally{state.busy=false;updateControls();}
}
async function download(fmt){
 if(!DOWNLOAD_FORMATS.includes(fmt)||!state.selected)return;
 if(dirty()&&!confirm('저장되지 않은 변경사항은 포함되지 않습니다. 마지막 저장본을 다운로드할까요?'))return;
 const encoding=formatEncoding(fmt);setDownloadMenu(false);
 try{
  const response=await fetch(appURL(`/api/videos/${state.selected}/download?format=${fmt}&encoding=${encoding}`)).catch(()=>{throw new Error(OFFLINE_MESSAGE);});
  if(!response.ok){const data=await response.json().catch(()=>({}));throw new Error(typeof data.detail==='string'?data.detail:'다운로드에 실패했습니다.');}
  const blob=await response.blob(),url=URL.createObjectURL(blob);
  const name=response.headers.get('Content-Disposition')?.match(/filename\*=UTF-8''(.+)$/i)?.[1];
  const anchor=node('a');anchor.href=url;anchor.download=name?decodeURIComponent(name):`subtitles.${fmt}`;document.body.append(anchor);anchor.click();anchor.remove();
  setTimeout(()=>URL.revokeObjectURL(url),60000);
 }catch(error){toast(error.message,true);}
}
function triggerDownload(url){const a=node('a');a.href=appURL(url);a.download='';document.body.append(a);a.click();a.remove();}
async function renderMp4(){if(state.editing){toast('편집을 저장하거나 취소한 후 MP4를 생성해주세요.',true);return;}const job=state.selected;try{const render=await api(`/api/videos/${job}/render`,{method:'POST',body:JSON.stringify({revision:state.result.job.revision})});state.render={id:render.id,job,pending:true};window.BangulStorage.setItem('subtitle-render',JSON.stringify(state.render));setDownloadMenu(false);toast('마지막 저장본으로 MP4를 생성합니다. 추론 중이면 완료 후 렌더링합니다.');updateControls();pollRender();}catch(e){toast(e.message,true);}}
let renderPolling=false,renderPollError='';
async function pollRender(){if(renderPolling||!state.render?.pending)return;renderPolling=true;try{const result=await api(`/api/renders/${state.render.id}`);renderPollError='';state.render.state=result.state;state.render.revision=result.revision;updateRenderLabel();if(['completed','failed'].includes(result.state)){state.render.pending=false;window.BangulStorage.removeItem('subtitle-render');if(result.state==='completed'){triggerDownload(`/api/renders/${result.id}/download`);toast('자막이 삽입된 MP4를 다운로드합니다.');}else toast(result.error,true);updateControls();}}catch(e){if(e.message.includes('찾을 수')){state.render=null;window.BangulStorage.removeItem('subtitle-render');}
// Polling repeats every second; show a lasting failure once, not as a toast storm.
if(e.message!==renderPollError)toast(e.message,true);renderPollError=e.message;}finally{renderPolling=false;}}
function inlineDiff(before,after){if(before===after)return [[{text:before,changed:false}],[{text:after,changed:false}]];const a=Array.from(before),b=Array.from(after);let prefix=0,suffix=0;while(prefix<a.length&&prefix<b.length&&a[prefix]===b[prefix])prefix++;while(suffix<a.length-prefix&&suffix<b.length-prefix&&a[a.length-1-suffix]===b[b.length-1-suffix])suffix++;const x=a.slice(prefix,a.length-suffix),y=b.slice(prefix,b.length-suffix);const left=[],right=[];function append(arr,text,changed){if(!text)return;if(arr.length&&arr[arr.length-1].changed===changed)arr[arr.length-1].text+=text;else arr.push({text,changed});}append(left,a.slice(0,prefix).join(''),false);append(right,b.slice(0,prefix).join(''),false);
 if(x.length*y.length>250000){append(left,x.join(''),true);append(right,y.join(''),true);}else{const dp=Array.from({length:x.length+1},()=>new Uint32Array(y.length+1));for(let i=x.length-1;i>=0;i--)for(let j=y.length-1;j>=0;j--)dp[i][j]=x[i]===y[j]?dp[i+1][j+1]+1:Math.max(dp[i+1][j],dp[i][j+1]);let i=0,j=0;while(i<x.length||j<y.length){if(i<x.length&&j<y.length&&x[i]===y[j]){append(left,x[i],false);append(right,y[j],false);i++;j++;}else if(i<x.length&&(j===y.length||dp[i+1][j]>=dp[i][j+1]))append(left,x[i++],true);else append(right,y[j++],true);}}
 append(left,suffix?a.slice(-suffix).join(''):'',false);append(right,suffix?b.slice(-suffix).join(''):'',false);return [left,right];}
function showCompare(){const root=$('diff-body');root.replaceChildren();if(window.SegmentEditor?.compare(root))return;state.changed=[];state.diffIndex=-1;$('diff-basis').textContent=state.result.job.interval_seconds==null&&!['sentence','adaptive'].includes(state.result.job.segmentation_mode)&&!state.result.job.segmentation_timing?.includes('reflow')?'AI 생성 원본과 마지막 저장본 · 변경 없는 구간도 모두 표시':`${intervalLabel(state.result.job.interval_seconds,state.result.job.segmentation_mode)}로 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존`;
for(const s of state.result.segments){const changed=s.original_text!==s.saved_text;const row=node('div',`diff-row${changed?' changed':''}`);row.dataset.segment=s.id;if(changed)state.changed.push(row);const parts=inlineDiff(s.original_text,s.saved_text);for(let side=0;side<2;side++){const cell=node('div','diff-cell');cell.append(node('div','diff-meta',`${s.sequence} · ${timecode(s.start)} → ${timecode(s.end)}${changed?(side?' · ＋ 수정':' · − 원본'):''}`));for(const part of parts[side])cell.append(node(part.changed?(side?'ins':'del'):'span','',part.text));row.append(cell);}root.append(row);}if(!state.result.segments.length)root.append(node('p','diff-empty','인식된 자막 구간이 없습니다.'));$('diff-count').textContent=`전체 ${state.result.segments.length}개 구간 · 변경 ${state.changed.length}개`;$('diff-prev').disabled=$('diff-next').disabled=!state.changed.length;$('compare-dialog').showModal();}
function showRecognition(){const body=$('recognition-body');body.replaceChildren();const original=state.result?.recognition_original||[];for(const [index,s] of original.entries()){const row=node('div','segment');row.append(node('span','segment-number',String(index+1)));const content=node('div');content.append(node('div','segment-time',`${timecode(s.start)} --> ${timecode(s.end)}`),node('div','segment-text',s.text));row.append(content);body.append(row);}if(!original.length)body.append(node('p','diff-empty','원본 인식 구간이 없습니다.'));$('recognition-dialog').showModal();}
function moveDiff(step){if(!state.changed.length)return;state.changed[state.diffIndex]?.classList.remove('target');state.diffIndex=(state.diffIndex+step+state.changed.length)%state.changed.length;const row=state.changed[state.diffIndex];row.classList.add('target');row.scrollIntoView({block:'center'});}
async function init(){try{state.config=await api('/api/config');setConnected(true);$('limits').textContent=`MP4 · MOV · MKV · AVI · WEBM / 파일당 ${state.config.max_file_bytes/1024/1024}MiB · 1회 합계 ${state.config.upload_max_bytes/1024/1024}MiB · 작업당 ${state.config.max_files}개`;$('ffmpeg-help').textContent=state.config.ffmpeg.available?'마지막 저장본을 영상에 삽입합니다.':state.config.ffmpeg.reason;await refreshHistory();let bid=window.BangulStorage.getItem('subtitle-batch');if(!state.batches.some(b=>b.id===bid))bid=state.batches[0]?.id;await openBatch(bid||'');try{state.render=JSON.parse(window.BangulStorage.getItem('subtitle-render'));}catch{window.BangulStorage.removeItem('subtitle-render');}if(state.render?.pending)pollRender();}catch(e){setConnected(false);toast(e.message,true);}}
$('interval-select').onchange=()=>{updateIntervalHelp();updateControls();};$('view-recognition').onclick=showRecognition;$('close-recognition').onclick=()=>$('recognition-dialog').close();
for(const button of $('models').querySelectorAll('[data-model]'))button.onclick=()=>{setModelChoice(button.dataset.model);updateControls();};
$('models').onkeydown=event=>{
 if(!['ArrowLeft','ArrowRight','ArrowUp','ArrowDown','Home','End'].includes(event.key))return;
 const buttons=[...$('models').querySelectorAll('[data-model]')].filter(button=>!button.disabled),index=buttons.indexOf(document.activeElement);
 if(index<0||!buttons.length)return;
 event.preventDefault();
 const next=buttons[event.key==='Home'?0:event.key==='End'?buttons.length-1:(index+(['ArrowLeft','ArrowUp'].includes(event.key)?-1:1)+buttons.length)%buttons.length];
 next.click();next.focus();
};
// Keep the hover card outside the settings scroller and inside the viewport.
(()=>{
 const trigger=$('model-hint'),tooltip=$('model-help'),positionStyle=node('style');
 positionStyle.nonce=document.querySelector('meta[name=wave-style-nonce]')?.content||'';
 positionStyle.textContent='#model-help { left: 12px; top: 12px; }';
 document.head.append(positionStyle);
 const position=positionStyle.sheet?.cssRules[0]?.style;
 if(!position)return;
 let hideTimer;
 function close(){clearTimeout(hideTimer);tooltip.classList.remove('is-visible');}
 function show(){
  clearTimeout(hideTimer);
  const rect=trigger.getBoundingClientRect(),width=tooltip.offsetWidth,height=tooltip.offsetHeight;
  const viewport=document.documentElement,margin=12,gap=8;
  const left=Math.max(margin,Math.min(rect.left-8,viewport.clientWidth-width-margin));
  const below=rect.bottom+gap,top=below+height<=viewport.clientHeight-margin?below:rect.top-height-gap;
  position.left=`${Math.round(left)}px`;
  position.top=`${Math.round(Math.max(margin,Math.min(top,viewport.clientHeight-height-margin)))}px`;
  tooltip.classList.add('is-visible');
 }
 function leave(){clearTimeout(hideTimer);hideTimer=setTimeout(()=>{if(!trigger.matches(':hover, :focus')&&!tooltip.matches(':hover'))close();},80);}
 trigger.addEventListener('mouseenter',show);trigger.addEventListener('focus',show);
 trigger.addEventListener('mouseleave',leave);trigger.addEventListener('blur',leave);
 tooltip.addEventListener('mouseenter',()=>clearTimeout(hideTimer));tooltip.addEventListener('mouseleave',leave);
 document.addEventListener('keydown',event=>{if(event.key==='Escape')close();});
 document.addEventListener('scroll',close,true);window.addEventListener('resize',close);window.addEventListener('blur',close);
})();
function setUploadChooser(open,focus=false){
 const allowed=$('drop-zone').getAttribute('aria-disabled')!=='true';
 $('upload-choice-menu').hidden=!(open&&allowed);$('drop-zone').setAttribute('aria-expanded',String(open&&allowed));
 if(open&&allowed){$('upload-choice-menu').scrollIntoView({block:'nearest'});if(focus)$('pick-video').focus({preventScroll:true});}
}
function chooseUpload(kind){
 if($('drop-zone').getAttribute('aria-disabled')==='true')return;
 setUploadChooser(false);$('drop-zone').focus();$(kind==='folder'?'folder-input':'files-input').click();
}
$('pick-video').onclick=()=>chooseUpload('video');$('pick-folder').onclick=()=>chooseUpload('folder');
for(const id of ['files-input','folder-input'])$(id).onchange=e=>uploadFiles([...e.target.files].map(file=>({file,path:file.webkitRelativePath||file.name})));
$('drop-zone').onclick=()=>setUploadChooser($('upload-choice-menu').hidden,true);
$('drop-zone').onkeydown=e=>{if(['Enter',' ','ArrowDown'].includes(e.key)){e.preventDefault();setUploadChooser(e.key==='ArrowDown'||$('upload-choice-menu').hidden,true);}};
$('upload-choice-menu').onkeydown=e=>{
 const items=[$('pick-video'),$('pick-folder')],index=items.indexOf(document.activeElement);
 if(['ArrowDown','ArrowUp','ArrowLeft','ArrowRight','Home','End'].includes(e.key)){e.preventDefault();items[e.key==='Home'?0:e.key==='End'?1:(index+(['ArrowUp','ArrowLeft'].includes(e.key)?-1:1)+2)%2].focus();}
 if(e.key==='Tab')setUploadChooser(false);
};
document.addEventListener('click',e=>{if(!e.target.closest('.upload-picker'))setUploadChooser(false);});
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('upload-choice-menu').hidden){setUploadChooser(false);$('drop-zone').focus();}});
for(const event of ['dragenter','dragover'])$('drop-zone').addEventListener(event,e=>{e.preventDefault();$('drop-zone').classList.add('over');});
$('drop-zone').ondragleave=()=>$('drop-zone').classList.remove('over');
$('drop-zone').ondrop=async e=>{e.preventDefault();$('drop-zone').classList.remove('over');setUploadChooser(false);if(state.busy||state.batch&&state.batch.state!=='draft')return;try{await uploadFiles(await droppedFiles(e.dataTransfer));}catch(error){toast(error.message,true);}};
$('start').onclick=start;$('batch-select').onchange=e=>openBatch(e.target.value).catch(e=>toast(e.message,true));$('new-batch').onclick=()=>openBatch('').then(()=>refreshHistory()).catch(e=>toast(e.message,true));$('previous').onclick=()=>{const i=state.batch.jobs.findIndex(j=>j.id===state.selected);if(i>0)selectJob(state.batch.jobs[i-1].id);};$('next').onclick=()=>{const i=state.batch.jobs.findIndex(j=>j.id===state.selected);if(i<state.batch.jobs.length-1)selectJob(state.batch.jobs[i+1].id);};
$('download-smi').onclick=()=>download('smi');
$('edit').onclick=()=>{state.editing=true;window.SegmentEditor?.begin();renderResult();$('subtitle-body').querySelector('textarea')?.focus();};$('save').onclick=save;$('cancel').onclick=()=>{if(dirty()&&!confirm('저장되지 않은 변경사항을 취소할까요?'))return;window.SegmentEditor?.cancel();state.draft=new Map(state.result.segments.map(s=>[s.id,s.saved_text]));state.editing=false;renderResult();};$('compare').onclick=showCompare;$('close-compare').onclick=()=>$('compare-dialog').close();$('diff-prev').onclick=()=>moveDiff(-1);$('diff-next').onclick=()=>moveDiff(1);$('download-toggle').onclick=()=>{setDownloadMenu($('download-menu').hidden);};document.addEventListener('click',e=>{if(!e.target.closest('.download-wrap')){setDownloadMenu(false);}});document.addEventListener('keydown',e=>{if(e.key==='Escape'){setDownloadMenu(false);}});$('download-txt').onclick=()=>download('txt');$('download-srt').onclick=()=>download('srt');$('download-vtt').onclick=()=>download('vtt');$('download-mp4').onclick=renderMp4;window.addEventListener('beforeunload',e=>{if(dirty()){e.preventDefault();e.returnValue='';}});setInterval(()=>{if(window.ServerControl?.stoppingRequested())return;renderProgress();if(state.render?.pending)pollRender();},1000);init();
