/* One cached saved revision, independent of draft editing and format tabs. */
'use strict';
window.QualityReview=(()=>{
 const root=document.getElementById('quality-check'),summary=document.getElementById('quality-summary');
 const filter=document.getElementById('quality-filter'),list=document.getElementById('quality-list');
 const more=document.getElementById('quality-more'),basis=document.getElementById('quality-basis');
 const PAGE_SIZE=40;
 let key=null,result=null,shown=PAGE_SIZE,selectedId=null,visible=[];
 function stamp(value){return Number.isFinite(value)&&value>=0?timecode(value).replace(',','.'):'시각 확인 필요';}
 function highlight(scroll=false){
  for(const row of document.querySelectorAll('#subtitle-body .quality-target'))row.classList.remove('quality-target');
  const candidate=result?.candidates.find(item=>item.id===selectedId);
  if(!candidate)return;
  const row=[...document.querySelectorAll('#subtitle-body .segment')].find(row=>row.dataset.segment===candidate.segmentId);
  if(row){row.classList.add('quality-target');if(scroll)row.scrollIntoView({block:'nearest'});}
 }
 async function select(id){
  const candidate=result?.candidates.find(item=>item.id===id);if(!candidate)return;
  selectedId=id;
  window.ReviewTools?.close();
  document.getElementById('follow-caption').checked=false;
  highlight(true);
  await ReviewPlayer.seek(candidate.targetTime);
  if(selectedId===id)highlight(true);
 }
 function paintList(){
  list.replaceChildren();
  visible=result.candidates.filter(item=>filter.value==='all'||item.reasons.some(reason=>reason.type===filter.value));
  if(!visible.length){const message=document.createElement('p');message.className='help';message.textContent=result.candidates.length?'선택한 유형의 검토 후보가 없습니다.':'검토가 필요한 구간이 발견되지 않았습니다.';list.append(message);}
  for(const item of visible.slice(0,shown)){
   const button=document.createElement('button');button.type='button';button.className='quality-item';
   const timing=document.createElement('span');timing.className='quality-time';timing.textContent=`${stamp(item.start)} ~ ${stamp(item.end)}`;
   const reason=document.createElement('span');reason.textContent=item.reasons.map(r=>r.label).join(' · ');
   button.append(timing,reason);button.title=item.reasons.map(r=>r.detail).join('\n');
   button.setAttribute('aria-label',`${timing.textContent} · ${button.title}`);
   button.dataset.quality=item.id;button.onclick=()=>select(item.id);list.append(button);
  }
  more.hidden=shown>=visible.length;more.textContent=`더 보기 · ${Math.min(shown,visible.length)} / ${visible.length}개`;
 }
 function sync(){
  const data=state.result;
  if(!data||data.job.id!==state.selected||data.job.state!=='completed'){
   root.hidden=true;key=null;result=null;selectedId=null;list.replaceChildren();return;
  }
  root.hidden=false;
  const next=JSON.stringify([data.job.id,data.job.revision]);
  if(key===next)return;
  key=next;selectedId=null;shown=PAGE_SIZE;filter.value='all';
  highlight();
  try{
   result=SubtitleQuality.analyze(data.segments,data.job.duration);
  }catch{
   result=null;filter.replaceChildren(new Option('점검 불가','all'));filter.disabled=true;more.hidden=true;
   summary.textContent='점검을 완료하지 못했습니다';
   basis.textContent='자막 편집·저장은 계속 사용할 수 있습니다. 화면을 새로고침하여 다시 확인해주세요.';
   list.replaceChildren();return;
  }
  filter.disabled=false;
  summary.textContent=`전체 자막 ${result.total}개 · 검토 필요 ${result.candidates.length}개`;
  basis.textContent=`마지막 저장본 r${data.job.revision} 기준 · 편집 중인 초안은 저장 후 점검합니다. 공백은 인식 누락을 의미하지 않습니다.`;
  filter.replaceChildren(new Option(`전체 (${result.candidates.length})`,'all'));
  for(const [type,label] of Object.entries(SubtitleQuality.TYPES))filter.add(new Option(`${label} (${result.counts[type]})`,type));
  paintList();
 }
 filter.onchange=()=>{shown=PAGE_SIZE;paintList();};
 more.onclick=()=>{shown+=PAGE_SIZE;paintList();};
 return {sync,highlight};
})();
