/* One per-video saved analysis; no inference during navigation or downloads. */
'use strict';
window.AnalysisUI=(()=>{
 const el=id=>document.getElementById(id),video=el('review-video');
 let selected=null,revision=null,data=null,requestVersion=0,timer=null,loading=false,pending=null;
 const returns=new Map();
 const panels=[['summary-toggle','whole-summary'],['chapters-toggle','chapter-navigation']];
 function anchor(){
  const body=el('subtitle-body'),bounds=body.getBoundingClientRect(),top=bounds.top;
  const row=[...el('subtitle-rows').querySelectorAll('.segment')].find(r=>{const rect=r.getBoundingClientRect();return rect.bottom>top&&rect.top<bounds.bottom;});
  const input=document.activeElement;
  return {id:row?.dataset.segment,offset:row?row.getBoundingClientRect().top-top:0,scroll:body.scrollTop,input:body.contains(input)&&input.matches('textarea')?input:null};
 }
 function restore(id){
  const value=returns.get(id);returns.delete(id);if(!value)return;
  const body=el('subtitle-body'),row=[...el('subtitle-rows').querySelectorAll('.segment')].find(r=>r.dataset.segment===value.id);
  body.scrollTop=row?body.scrollTop+row.getBoundingClientRect().top-body.getBoundingClientRect().top-value.offset:value.scroll;
  if(value.input?.isConnected)value.input.focus({preventScroll:true});
 }
 function overviewState(){
  for(const [button,id] of panels){
   const open=!el(id).hidden;el(button).setAttribute('aria-expanded',String(open));el(button).classList.toggle('overview-active',open);
  }
 }
 function closeOverview(id){
  if(el(id).hidden)return;
  const focused=el(id).contains(document.activeElement),retainInput=returns.get(id)?.input?.isConnected;
  el(id).hidden=true;overviewState();restore(id);
  if(focused&&!retainInput)el(panels.find(([,panel])=>panel===id)[0]).focus({preventScroll:true});
 }
 function toggleOverview(id){
  const panel=el(id),body=el('subtitle-body');
  if(!panel.hidden){closeOverview(id);return;}
  const previous=panels.find(([,other])=>!el(other).hidden)?.[1];
  returns.set(id,(previous&&returns.get(previous))||anchor());panel.hidden=false;overviewState();
  body.scrollTop+=panel.getBoundingClientRect().top-body.getBoundingClientRect().top;
 }
 const busy=()=>['queued','running'].includes(data?.status);
 const ready=()=>Boolean(data?.available&&data.result&&selected===state.selected&&state.result?.job.id===selected&&data.source_revision===state.result.job.revision&&data.source_revision===state.batch?.jobs.find(j=>j.id===selected)?.revision);
 function reviewNotes(chapterId){
  const notes=[];
  for(const diagnostic of data?.result?.diagnostics||[]){
   if(diagnostic.code==='semantic_boundaries'&&(diagnostic.refinement?.adjustments||[]).some(a=>a.boundary===Number(chapterId.slice(-3))-1&&a.status==='needs_review'))notes.push('목차 시작 지점을 원문과 확인해주세요.');
   if(diagnostic.code==='title_scope'&&(diagnostic.chapters||[]).some(c=>c.chapter_id===chapterId&&c.needs_review))notes.push('제목이 구간 전체를 대표하는지 확인해주세요.');
  }
  return notes;
 }
 function chapterButton(chapter){
  const button=node('button','chapter-jump');button.type='button';button.dataset.chapter=chapter.id;button.dataset.ms=String(chapter.start_ms);
  button.disabled=Boolean(window.SegmentEditor?.structureChanged());
  const notes=reviewNotes(chapter.id);if(notes.length){button.title=notes.join(' ');button.setAttribute('aria-label',`${chapter.title} · ${notes.join(' ')}`);}
  button.append(node('span','chapter-time',timecode(chapter.start_ms/1000).replace(',','.')),node('span','',chapter.title));return button;
 }
 function rendered(){
  const rows=el('subtitle-rows'),valid=ready()&&!window.SegmentEditor?.structureChanged();
  const chapters=valid?data.result.chapters:[],signature=valid?JSON.stringify([selected,revision,data.result.analysis_id,chapters]):'';
  if(rows.dataset.chaptersKey!==signature){
   rows.dataset.chaptersKey=signature;rows.querySelectorAll('.transcript-chapter').forEach(row=>row.remove());
   const cues=new Map([...rows.querySelectorAll('.segment')].map(row=>[row.dataset.segment,row]));
   for(const chapter of chapters){
    // Use saved ownership, never manufacture a cue ID from timestamps or the title.
    const first=(chapter.owned_segment_ids||chapter.source_segment_ids||[])[0],cue=cues.get(first);
    if(!cue)continue;
    const heading=node('h3','transcript-chapter');heading.dataset.firstCue=first;heading.append(chapterButton(chapter));cue.before(heading);
   }
  }
  highlight();
 }
 const labels={unavailable:'자막 생성 후 목차를 준비할 수 있습니다.',queued:'목차 생성 대기 중 · 다른 영상의 자막 처리를 먼저 마칩니다.',running:'영상 내용을 분석하고 있습니다.',completed:'목차 준비 완료',failed:'목차 생성 실패',cancelled:'목차 생성이 취소됐습니다.',stale:'자막이나 분석 설정이 변경됐습니다. 목차를 갱신해주세요.'};
 function paint(){
  const job=state.batch?.jobs.find(j=>j.id===selected),available=ready(),structureChanged=Boolean(window.SegmentEditor?.structureChanged());
  el('chapter-navigation').dataset.ready=String(available&&data?.status==='completed'&&data?.km101_ready&&!dirty()&&!structureChanged&&!data?.error&&data?.freshness!=='stale');
  el('analysis-panel').hidden=job?.state!=='completed'||state.result?.job.id!==selected;
  for(const [button] of panels)el(button).disabled=el('analysis-panel').hidden;
  const phases={waiting_resource:'목차 제목 모델 준비를 기다리고 있습니다. 요청한 자막은 보존됩니다.',embedding:'의미 임베딩으로 목차 경계를 찾고 있습니다.',loading:'목차 제목 모델을 불러오고 있습니다.',chunking:'자막의 분석 범위를 나누고 있습니다.',chapters:'각 목차의 제목을 작성하고 있습니다.',validating:'분석 결과를 검증하고 있습니다.'};
  el('analysis-status').textContent=(data?.error||phases[data?.phase]||labels[data?.status]||'목차 상태를 확인하고 있습니다.')+(data?.freshness==='stale'?' · 저장 자막이 바뀌어 갱신이 필요합니다.':'')+(structureChanged?' · 구간이나 시간을 수정했습니다. 저장 후 목차를 갱신해주세요.':dirty()?' · 저장되지 않은 자막 수정은 반영되지 않습니다.':'');
  el('analysis-status').classList.toggle('error',Boolean(data?.error));
  el('analysis-progress').hidden=!busy();el('analysis-progress').value=data?.progress||0;
  el('analysis-generate').disabled=loading||busy()||job?.state!=='completed'||!data?.resource?.available||state.busy;
  el('analysis-generate').textContent=data?.status==='stale'?'목차 갱신':data?.available?'목차 준비됨':'목차 생성';
  if(data?.available&&data?.km101_ready)el('analysis-generate').disabled=true;
  if(data?.available&&!data?.km101_ready)el('analysis-generate').textContent='AI 분석 형식으로 갱신';
  if(data?.blocked_reason==='CONFIG_CHANGED'){el('analysis-generate').disabled=loading||job?.state!=='completed'||state.busy;el('analysis-generate').textContent='현재 설정으로 갱신';}
  el('analysis-generate').title=data?.resource?.reason||'';
  el('analysis-cancel').hidden=!busy();
  for(const id of ['download-analysis-txt','download-analysis-zip']){el(id).disabled=!available;el(id).title=available?'현재 저장 자막의 목차를 받습니다.':'현재 저장 자막의 목차가 필요합니다.';}
  el('download-analysis-km101').disabled=!available||!data?.km101_ready;
  el('download-analysis-km101').title=data?.km101_reason==='schema_upgrade_required'?'AI 분석 JSON을 받으려면 목차를 갱신해주세요.':'';
  el('analysis-resource').textContent=data?.resource&&!data.resource.available?data.resource.reason:'';
  const list=el('chapter-list');
  const signature=available?JSON.stringify([data.result.analysis_id,data.result.chapters,structureChanged]):'';
  if(list.dataset.analysis!==signature){
   list.dataset.analysis=signature;list.replaceChildren();
   for(const chapter of available?data.result.chapters:[]){
    const row=node('li','chapter-item');row.append(chapterButton(chapter));list.append(row);
   }
  }
  const reviewCount=available?data.result.chapters.filter(c=>reviewNotes(c.id).length).length:0;
  el('analysis-version').textContent=available?`자동 생성 초안: 원문과 대조해주세요.${reviewCount?` · ${reviewCount}개 목차 시작·제목 검토 필요`:''}`:'';
  el('chapter-count').textContent=available?`${data.result.chapters.length}개 · ${structureChanged?'저장 후 갱신 필요':'준비 완료'}`:busy()?'준비 중':data?.status==='stale'?'갱신 필요':data?.status==='failed'?'생성 실패':'준비 전';
  window.WholeSummaryUI?.sync();rendered();
 }
 function highlight(){
  const valid=ready()&&!window.SegmentEditor?.structureChanged();
  const time=video.currentTime*1000;
  const active=valid&&!video.ended?data.result.chapters.find(c=>time>=c.start_ms&&time<c.end_ms)?.id:null;
  for(const button of el('subtitle-body').querySelectorAll('.chapter-jump')){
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
  if(id!==selected||rev!==revision){selected=id;revision=rev;data=null;pending=null;requestVersion++;clearTimeout(timer);returns.clear();for(const [,panel] of panels)el(panel).hidden=true;overviewState();el('chapter-list').replaceChildren();el('chapter-list').dataset.analysis='';if(id)refresh();}
  paint();
 }
 async function generate(){
  if(!selected||loading)return;const id=selected;loading=true;paint();
  try{const value=await api(`/api/videos/${encodeURIComponent(id)}/analysis`,{method:'POST'});if(id===selected){data=value;paint();schedule();}}
  catch(error){toast(error.message,true);}finally{loading=false;if(id===selected)paint();}
 }
 async function jump(ms,id,chapterId){
  if(id!==selected||id!==state.selected||!ready()||window.SegmentEditor?.structureChanged())return;
  const chapter=data.result.chapters.find(c=>c.id===chapterId);if(!chapter)return;
  const cueId=(chapter.owned_segment_ids||chapter.source_segment_ids||[])[0];
  const row=[...el('subtitle-rows').querySelectorAll('.segment')].find(r=>r.dataset.segment===cueId);
  const scrollToCue=()=>{if(id===selected&&row?.isConnected){const body=el('subtitle-body');body.scrollTop+=row.getBoundingClientRect().top-body.getBoundingClientRect().top;}};
  returns.clear();
  scrollToCue();
  if(video.readyState<1&&!video.error){pending={ms,id,chapterId};el('analysis-status').textContent='영상을 불러온 뒤 선택한 목차로 이동합니다.';return;}
  pending=null;
  await ReviewPlayer.seek(ms/1000,{autoplay:false,expectedJob:id,strict:true});
  scrollToCue();
 }
 for(const [button,id] of panels){
  el(button).onclick=()=>toggleOverview(id);
  el(id).querySelector('.overview-close').onclick=()=>closeOverview(id);
  el(id).addEventListener('keydown',event=>{
   if(event.key==='Escape'){event.preventDefault();closeOverview(id);el(button).focus({preventScroll:true});}
  });
 }
 el('analysis-generate').onclick=generate;
 el('analysis-cancel').onclick=async()=>{if(!selected)return;const id=selected;try{const value=await api(`/api/videos/${encodeURIComponent(id)}/analysis/cancel`,{method:'POST'});if(id===selected){data=value;paint();}}catch(error){toast(error.message,true);}};
 el('subtitle-body').addEventListener('click',event=>{const button=event.target.closest('.chapter-jump');if(button&&!button.disabled)jump(Number(button.dataset.ms),selected,button.dataset.chapter);});
 video.addEventListener('loadedmetadata',()=>{if(pending){const value=pending;pending=null;jump(value.ms,value.id,value.chapterId);}});
 video.addEventListener('error',()=>{pending=null;});
 for(const name of ['timeupdate','seeked','loadedmetadata','ended'])video.addEventListener(name,highlight);
 for(const [id,format] of [['download-analysis-txt','txt'],['download-analysis-zip','zip'],['download-analysis-km101','km101']])el(id).onclick=async()=>{
  if(!selected)return;const jid=selected;
  try{const value=await api(`/api/videos/${encodeURIComponent(jid)}/analysis`);if(jid!==selected)return;data=value;paint();if(!value.available)throw new Error('목차 갱신 후 다시 내려받아주세요.');triggerDownload(`/api/videos/${encodeURIComponent(jid)}/analysis/download?format=${format}`);setDownloadMenu(false);}
  catch(error){toast(error.message,true);}
 };
 window.addEventListener('pagehide',()=>{clearTimeout(timer);requestVersion++;pending=null;});
 window.addEventListener('server-shutdown',()=>{clearTimeout(timer);requestVersion++;pending=null;});
 return {sync,refresh,rendered,legacySummary:()=>ready()&&typeof data.result.summary==='string'?data.result.summary:null};
})();
