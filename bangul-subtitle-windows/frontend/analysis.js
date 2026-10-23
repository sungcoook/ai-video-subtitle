/* One per-video saved analysis; no inference during navigation or downloads. */
'use strict';
window.AnalysisUI=(()=>{
 const el=id=>document.getElementById(id),video=el('review-video');
 let selected=null,revision=null,data=null,requestVersion=0,timer=null,loading=false,pending=null;
 let view='review';
 function setView(next,focus=false){
  view=next;const analysis=view==='analysis';
  el('analysis-panel').hidden=!analysis;el('subtitle-body').hidden=analysis;
  el('analysis-panel').closest('.results').dataset.view=view;
  el('analysis-panel').closest('.results').querySelector('.result-top h2').textContent=analysis?'AI 분석':'자막 검수';
  for(const name of ['review','analysis']){const button=el('view-'+name),active=name===view;button.setAttribute('aria-selected',String(active));button.tabIndex=active?0:-1;if(active&&focus)button.focus();}
  el('chapters-toggle').setAttribute('aria-expanded',String(analysis));
  if(analysis&&selected)refresh();
 }
 const busy=()=>['queued','running'].includes(data?.status);
 const labels={unavailable:'자막 생성 후 요약·목차를 준비할 수 있습니다.',queued:'요약·목차 생성 대기 중 · 다른 영상의 자막 처리를 먼저 마칩니다.',running:'영상 내용을 분석하고 있습니다.',completed:'요약·목차 준비 완료',failed:'요약·목차 생성 실패',cancelled:'요약·목차 생성이 취소됐습니다.',stale:'자막이나 분석 설정이 변경됐습니다. 요약·목차를 갱신해주세요.'};
 function paint(){
  const job=state.batch?.jobs.find(j=>j.id===selected),ready=Boolean(data?.available&&data.source_revision===job?.revision);
  const phases={waiting_resource:'요약 모델 준비를 기다리고 있습니다. 요청한 자막은 보존됩니다.',loading:'요약 모델을 불러오고 있습니다.',chunking:'자막의 분석 범위를 나누고 있습니다.',chapters:'영상의 주제와 근거를 분석하고 있습니다.',reducing:'긴 영상의 핵심 사실을 종합하고 있습니다.',summary:'전체 요약과 키워드를 작성하고 있습니다.',validating:'분석 결과를 검증하고 있습니다.'};
  el('analysis-status').textContent=(data?.error||phases[data?.phase]||labels[data?.status]||'요약·목차 상태를 확인하고 있습니다.')+(data?.freshness==='stale'?' · 저장 자막이 바뀌어 갱신이 필요합니다.':'')+(dirty()?' · 저장되지 않은 자막 수정은 반영되지 않습니다.':'');
  el('analysis-status').classList.toggle('error',Boolean(data?.error));
  el('analysis-progress').hidden=!busy();el('analysis-progress').value=data?.progress||0;
  el('analysis-generate').disabled=loading||busy()||job?.state!=='completed'||!data?.resource?.available||state.busy;
  el('analysis-generate').textContent=data?.status==='stale'?'요약·목차 갱신':data?.available?'요약·목차 준비됨':'요약·목차 생성';
  if(data?.available&&data?.km101_ready)el('analysis-generate').disabled=true;
  if(data?.available&&!data?.km101_ready)el('analysis-generate').textContent='AI 분석 형식으로 갱신';
  if(data?.blocked_reason==='CONFIG_CHANGED'){el('analysis-generate').disabled=loading||job?.state!=='completed'||state.busy;el('analysis-generate').textContent='현재 설정으로 갱신';}
  el('analysis-generate').title=data?.resource?.reason||'';
  el('analysis-cancel').hidden=!busy();
  for(const id of ['download-analysis-txt','download-analysis-zip']){el(id).disabled=!ready;el(id).title=ready?'현재 저장 자막의 요약·목차를 받습니다.':'현재 저장 자막의 요약·목차가 필요합니다.';}
  el('download-analysis-km101').disabled=!ready||!data?.km101_ready;
  el('download-analysis-km101').title=data?.km101_reason==='schema_upgrade_required'?'AI 분석 JSON을 받으려면 요약·목차를 갱신해주세요.':'';
  el('analysis-resource').textContent=data?.resource&&!data.resource.available?data.resource.reason:'';
  const summary=el('analysis-summary'),list=el('chapter-list');
  summary.textContent=ready?data.result.summary:'';
  el('analysis-keywords').replaceChildren(...(ready?(data.result.keywords||[]).map(k=>node('span','analysis-keyword',k.text)):[]));
  const signature=ready?data.result.analysis_id:'';
  if(list.dataset.analysis!==signature){
   list.dataset.analysis=signature;list.replaceChildren();
   for(const chapter of ready?data.result.chapters:[]){
    const row=node('li','chapter-item'),button=node('button','chapter-jump');button.type='button';button.dataset.chapter=chapter.id;button.dataset.ms=String(chapter.start_ms);
    button.append(node('span','chapter-time',timecode(chapter.start_ms/1000).replace(',','.')),node('span','',chapter.title));
    row.append(button);
    if(chapter.subtopics?.length){const topics=node('ul','chapter-subtopics');for(const item of chapter.subtopics)topics.append(node('li','',item.text));row.append(topics);}
    row.append(node('p','chapter-summary',chapter.summary));list.append(row);
   }
  }
  el('analysis-version').textContent=ready?`자막 r${data.result.source_revision} · 분석 r${data.result.analysis_revision} · 자동 생성 초안: 원문과 대조해주세요.`:'';
  highlight();
 }
 function highlight(){
  const valid=data?.available&&selected===state.selected&&data.source_revision===state.result?.job.revision;
  const time=video.currentTime*1000;
  const active=valid&&!video.ended?data.result.chapters.find(c=>time>=c.start_ms&&time<c.end_ms)?.id:null;
  for(const button of el('chapter-list').querySelectorAll('button')){
   button.classList.toggle('active',button.dataset.chapter===active);
   if(button.dataset.chapter===active)button.setAttribute('aria-current','true');else button.removeAttribute('aria-current');
  }
 }
 function schedule(){clearTimeout(timer);const waiting=state.batch?.jobs.find(j=>j.id===selected)?.state!=='completed';if(selected&&(waiting||busy()||(!data?.available&&data?.status==='unavailable')))timer=setTimeout(refresh,2500);}
 async function refresh(){
  if(window.ServerControl?.stoppingRequested())return;
  const id=selected,version=++requestVersion;if(!id)return;
  try{const value=await api(`/api/videos/${encodeURIComponent(id)}/analysis`);if(version!==requestVersion||id!==selected)return;data=value;paint();}
  catch(error){if(id===selected&&version===requestVersion)el('analysis-status').textContent=error.message;}
  finally{if(id===selected&&version===requestVersion)schedule();}
 }
 function sync(){
  const id=state.selected||null,rev=state.result?.job.id===id?state.result.job.revision:null;
  if(id!==selected||rev!==revision){selected=id;revision=rev;data=null;pending=null;requestVersion++;clearTimeout(timer);el('chapter-list').replaceChildren();el('chapter-list').dataset.analysis='';el('analysis-summary').textContent='';if(id)refresh();}
  paint();
 }
 async function generate(){
  if(!selected||loading)return;const id=selected;loading=true;paint();
  try{const value=await api(`/api/videos/${encodeURIComponent(id)}/analysis`,{method:'POST'});if(id===selected){data=value;paint();schedule();}}
  catch(error){toast(error.message,true);}finally{loading=false;if(id===selected)paint();}
 }
 async function jump(ms,id){
  if(id!==selected||id!==state.selected)return;
  if(video.readyState<1&&!video.error){pending={ms,id};el('analysis-status').textContent='영상을 불러온 뒤 선택한 목차로 이동합니다.';return;}
  pending=null;
  await ReviewPlayer.seek(ms/1000,{autoplay:false,expectedJob:id,strict:true});
 }
 el('chapters-toggle').onclick=()=>setView(view==='analysis'?'review':'analysis');
 for(const name of ['review','analysis'])el('view-'+name).onclick=()=>setView(name);
 el('view-review').parentElement.onkeydown=event=>{if(['ArrowLeft','ArrowRight','Home','End'].includes(event.key)){event.preventDefault();setView(event.key==='Home'?'review':event.key==='End'?'analysis':view==='analysis'?'review':'analysis',true);}};
 el('analysis-generate').onclick=generate;
 el('analysis-cancel').onclick=async()=>{if(!selected)return;const id=selected;try{const value=await api(`/api/videos/${encodeURIComponent(id)}/analysis/cancel`,{method:'POST'});if(id===selected){data=value;paint();}}catch(error){toast(error.message,true);}};
 el('chapter-list').onclick=event=>{const button=event.target.closest('[data-chapter]');if(button&&data?.available)jump(Number(button.dataset.ms),selected);};
 video.addEventListener('loadedmetadata',()=>{if(pending){const value=pending;pending=null;jump(value.ms,value.id);}});
 video.addEventListener('error',()=>{pending=null;});
 for(const name of ['timeupdate','seeked','loadedmetadata','ended'])video.addEventListener(name,highlight);
 for(const [id,format] of [['download-analysis-txt','txt'],['download-analysis-zip','zip'],['download-analysis-km101','km101']])el(id).onclick=async()=>{
  if(!selected)return;const jid=selected;
  try{const value=await api(`/api/videos/${encodeURIComponent(jid)}/analysis`);if(jid!==selected)return;data=value;paint();if(!value.available)throw new Error('요약·목차 갱신 후 다시 내려받아주세요.');triggerDownload(`/api/videos/${encodeURIComponent(jid)}/analysis/download?format=${format}`);setDownloadMenu(false);}
  catch(error){toast(error.message,true);}
 };
 window.addEventListener('pagehide',()=>{clearTimeout(timer);requestVersion++;pending=null;});
 window.addEventListener('server-shutdown',()=>{clearTimeout(timer);requestVersion++;pending=null;});
 return {sync,refresh,setView};
})();
