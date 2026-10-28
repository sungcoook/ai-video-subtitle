/* Summary lifecycle is independent of chapter readiness and transcript editing. */
'use strict';
window.WholeSummaryUI=(()=>{
 const el=id=>document.getElementById(id);
 let selected=null,revision=null,data=null,version=0,selectionVersion=0,timer=null,loading=false,error='';
 const busy=()=>['queued','running'].includes(data?.status);
 function paint(){
  const job=state.batch?.jobs.find(j=>j.id===selected);
  const ready=Boolean(data?.available&&selected===state.selected&&state.result?.job.id===selected&&data.source_revision===revision&&job?.revision===revision);
  const legacy=!ready&&data?.freshness!=='stale'?window.AnalysisUI?.legacySummary():null;
  const summary=ready?data.result.summary:legacy;
  const stale=data?.freshness==='stale'||Boolean(data?.available&&!ready);
  el('whole-summary').dataset.ready=String(ready&&!stale&&!dirty()&&!error&&!data?.error&&data?.status==='completed'&&!data?.blocked_reason);
  const labels={unavailable:'아직 작성된 전체 요약이 없습니다.',queued:'전체 요약을 작성할 차례를 기다리고 있습니다.',running:'전체 요약을 작성하고 있습니다.',completed:'전체 요약이 준비됐습니다.',failed:'전체 요약을 작성하지 못했습니다. 다시 시도해주세요.',cancelled:'전체 요약 생성을 취소했습니다.',stale:'저장 자막이나 목차가 바뀌었습니다. 전체 요약을 갱신해주세요.'};
  const p=data?.progress||{};
  const chapter=Number.isInteger(p.chapter_index)&&Number.isInteger(p.chapter_count)?`${p.chapter_index}/${p.chapter_count}번째 목차`:'목차';
  const chunk=Number.isInteger(p.chunk_count)&&p.chunk_count>1?` (${p.chunk_index}/${p.chunk_count} 구간)`:'';
  const group=Number.isInteger(p.group_count)?` (${p.group_index}/${p.group_count} 묶음)`:'';
  const phases={waiting_resource:'전체 요약 모델을 준비하면 자동으로 이어서 작성합니다.',loading:'전체 요약 모델을 불러오고 있습니다.',chunking:'목차와 자막을 읽고 있습니다.',chapter_summary:`${chapter}를 요약하고 있습니다.${chunk}`,chapter_reducing:`${chapter}의 구간 요약을 합치고 있습니다.${group}`,reducing:`목차별 요약을 모으고 있습니다.${group}`,summary:'모든 목차의 내용을 종합해 전체 요약을 작성하고 있습니다.',saving:'전체 요약을 저장하고 있습니다.'};
  el('whole-summary-state').textContent=data?.status==='queued'?'대기 중':busy()?'작성 중':stale?'갱신 필요':summary?(dirty()?'저장본 기준 · 미저장 수정 있음':'준비 완료'):data?.status==='failed'?'작성 실패':data?.status==='cancelled'?'취소됨':'준비 전';
  let status=error||data?.error||(busy()?phases[data?.phase]:null)||labels[data?.status]||'전체 요약 상태를 확인하고 있습니다.';
  if(data?.status==='failed'&&data?.request_config_current===false&&!error)status='이전 요약 방식에서 실패했습니다. 새 전체 요약 방식으로 다시 생성해주세요.';
  if(stale)status+=' · 현재 저장본으로 갱신이 필요합니다.';
  if(dirty())status+=' · 저장되지 않은 자막 수정은 반영되지 않습니다.';
  if(data?.blocked_reason==='CONFIG_CHANGED')status='요약 설정이 바뀌었습니다. 진행 중인 요약을 취소한 뒤 다시 요청해주세요.';
  if(data?.blocked_reason==='CHAPTERS_REQUIRED')status='목차와 제목이 준비되면 전체 요약을 작성합니다.';
  if(data?.resource&&!data.resource.available)status+=' · '+data.resource.reason;
  el('whole-summary-status').textContent=status;
  el('whole-summary-status').classList.toggle('error',Boolean(error||data?.error));
  const content=summary||'전체 자막을 바탕으로 요약하며, 작성 중에도 목차와 자막을 확인할 수 있습니다.';
  if(el('whole-summary-content').textContent!==content)el('whole-summary-content').textContent=content;
  const generate=el('summary-generate');
  generate.disabled=loading||busy()||job?.state!=='completed'||state.result?.job.id!==selected||state.busy||Boolean(data?.resource&&!data.resource.available)||(ready&&data?.status==='completed');
  generate.textContent=stale?'전체 요약 갱신':data?.status==='failed'||data?.status==='cancelled'?'전체 요약 다시 시도':ready?'전체 요약 준비됨':'전체 요약 생성';
  el('summary-cancel').hidden=!busy();el('summary-cancel').disabled=loading;
  el('whole-summary-version').textContent=ready?'자동 생성 초안: 원문과 대조해주세요.':legacy?'과거 저장 요약 · 현재 저장 자막 기준':'';
 }
 function schedule(){
  clearTimeout(timer);
  const waiting=state.batch?.jobs.find(j=>j.id===selected)?.state!=='completed';
  if(selected&&(waiting||busy()||(!data?.available&&data?.status==='unavailable')||data?.resource?.available===false||error))timer=setTimeout(refresh,2500);
 }
 async function refresh(){
  if(window.ServerControl?.stoppingRequested())return;
  const id=selected,request=++version;if(!id)return;
  try{const value=await api(`/api/videos/${encodeURIComponent(id)}/summary`);if(request!==version||id!==selected)return;data=value;error='';paint();}
  catch(exc){if(request===version&&id===selected){error=exc.message;paint();}}
  finally{if(request===version&&id===selected)schedule();}
 }
 function sync(){
  const id=state.selected||null,rev=state.result?.job.id===id?state.result.job.revision:null;
  if(id!==selected||rev!==revision){selected=id;revision=rev;data=null;error='';version++;selectionVersion++;loading=false;clearTimeout(timer);if(id)refresh();}
  paint();
 }
 async function action(cancel=false){
  if(!selected||loading)return;
  const id=selected,rev=revision,context=selectionVersion;loading=true;error='';paint();
  try{const value=await api(`/api/videos/${encodeURIComponent(id)}/summary${cancel?'/cancel':''}`,{method:'POST'});if(id!==selected||rev!==revision||context!==selectionVersion)return;data=value;paint();schedule();}
  catch(exc){if(id===selected&&rev===revision&&context===selectionVersion){error=exc.message;paint();}}
  finally{if(id===selected&&rev===revision&&context===selectionVersion){loading=false;paint();}}
 }
 el('summary-generate').onclick=()=>action();el('summary-cancel').onclick=()=>action(true);
 for(const event of ['pagehide','server-shutdown'])window.addEventListener(event,()=>{clearTimeout(timer);version++;});
 return {sync,refresh,progressFor:id=>id===selected?(error?null:data):undefined};
})();
