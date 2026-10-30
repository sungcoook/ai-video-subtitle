/* Structural drafts, including conservative reflow preview. No automatic save. */
'use strict';
window.SegmentEditor=(()=>{
 let baseline=null,history=[],dialog=null,revision=0,timer,analysisKey=null,analysis=null;
 const clone=value=>JSON.parse(JSON.stringify(value));
 const sources=s=>s.source_ids||[s.id];
 const uid=()=>{const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;return 'draft:'+Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');};
 const text=s=>state.draft.get(s.id)??s.saved_text;
 const rows=()=>state.result?.segments||[];
 const serialize=()=>rows().map(s=>({id:s.id,start:s.start,end:s.end,text:text(s),source_ids:sources(s)}));
 function begin(){baseline=state.config?.capabilities?.structural_editing===1?clone(state.result):null;history=[];revision++;}
 function active(){return Boolean(baseline&&state.editing&&baseline.job.id===state.selected);}
 function structureChanged(){return active()&&JSON.stringify(rows().map(s=>[s.id,s.start,s.end,sources(s)]))!==JSON.stringify(baseline.segments.map(s=>[s.id,s.start,s.end,sources(s)]));}
 function dirty(){return active()&&JSON.stringify(serialize())!==JSON.stringify(baseline.segments.map(s=>({id:s.id,start:s.start,end:s.end,text:s.saved_text,source_ids:sources(s)})));}
 function cancel(){if(baseline&&baseline.job.id===state.selected)state.result=clone(baseline);baseline=null;history=[];revision++;}
 function accepted(result){
  if(!active())return;
  const live=rows(),saved=new Map(result.segments.map(s=>[s.id,s]));baseline=clone(result);history=[];
  state.result={...result,segments:live.map(s=>({...s,...(saved.get(s.id)||{}),start:s.start,end:s.end}))};revision++;
  // A save can finish after compositionstart but before the first input event.
  // Keep the structural baseline until the IME session has finished as well.
  if(!dirty()&&!$('subtitle-body').querySelector('textarea[data-composing]')){state.result=result;baseline=null;history=[];}
 }
 function payload(){return structureChanged()?{changes:[],segments:serialize()}:{changes:draftChanges()};}
 function valid(items){
  const ids=new Set(),duration=state.result.job.duration;
  if(!items.length)throw Error('자막은 최소 1개가 필요합니다.');
  for(const s of items){
   if(ids.has(s.id)||!Number.isFinite(s.start)||!Number.isFinite(s.end)||s.start<0||s.start>=s.end||(duration>0&&s.end>duration+.000001))throw Error('시간 역전·0초 구간 또는 영상 길이 초과를 확인해주세요.');
   const value=s.saved_text;if(!value.trim()||value.includes('\n\n')||value.length>10000||value.includes('\0'))throw Error('문구가 비었거나 빈 줄·최대 길이를 확인해주세요.');
   ids.add(s.id);
  }
  const conflicts=[],pairs=new Set();
  function compare(a,i,b,j){const start=Math.max(a.start,b.start),end=Math.min(a.end,b.end),key=[i,j].sort((a,b)=>a-b).join(':');if(end-start<=.000001||pairs.has(key))return;pairs.add(key);if(conflicts.length<5)conflicts.push(`${String(i+1).padStart(3,'0')}번 자막 (${stamp(a.start)} ~ ${stamp(a.end)})과 ${String(j+1).padStart(3,'0')}번 자막 (${stamp(b.start)} ~ ${stamp(b.end)})이 ${stamp(start)} ~ ${stamp(end)} 구간에서 ${(end-start).toFixed(3)}초 겹칩니다.`);}
  // A manual operation changes at most a few rows. Report both neighbors,
  // including intervals fully contained in an extended candidate.
  for(const [i,s] of items.entries())if(s._changed)for(const [j,other] of items.entries())if(i!==j)compare(s,i,other,j);
  let frontier=null,previous=null;
  for(const [i,s] of items.entries()){if(frontier)compare(s,i,frontier.s,frontier.i);if(!frontier||s.end>frontier.s.end)frontier={s,i};if(previous&&s.start<previous.start&&!conflicts.length)throw Error(`${String(i+1).padStart(3,'0')}번 자막의 시작 시각이 앞선 자막보다 이릅니다. 자막 순서를 확인해주세요.`);previous=s;}
  if(conflicts.length)throw Error('겹치는 자막이 있어 변경은 적용되지 않았습니다.\n'+conflicts.join('\n')+'\n겹치지 않도록 시작·종료 시각을 수정한 뒤 다시 미리보기를 눌러주세요.');
 }
 function draftRows(){return rows().map(s=>({...clone(s),saved_text:text(s),source_ids:sources(s)}));}
 function ensure(){if(!active()||state.busy)throw Error('수정 모드에서 저장이 끝난 후 사용해주세요.');if($('subtitle-body').querySelector('[data-composing]'))throw Error('한글 입력을 완료한 뒤 사용해주세요.');}
 function button(label,kind,handler){const b=node('button','segment-action');b.type='button';b.setAttribute('aria-label',label);const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('aria-hidden','true');const use=document.createElementNS(svg.namespaceURI,'use');use.setAttribute('href','#i-edit-'+kind);svg.append(use);b.append(svg,document.createTextNode(label));b.onclick=()=>{try{Promise.resolve(handler()).catch(e=>toast(e.message,true));}catch(e){toast(e.message,true);}};return b;}
 function show(title){
  ensure();dialog?.remove();dialog=node('dialog','segment-dialog');dialog.setAttribute('aria-label',title);
  dialog.append(node('h3','',title));const close=node('button','','닫기');close.type='button';close.onclick=()=>dialog.close();dialog.append(close);
  dialog.addEventListener('input',()=>dialog.querySelector('.edit-preview')?.remove());
  document.body.append(dialog);dialog.showModal();return dialog;
 }
 function describe(root,items){for(const s of items)root.append(node('p','',`${timecode(s.start).replace(',','.')} ~ ${timecode(s.end).replace(',','.')}\n${s.saved_text}`));}
 function preview(root,items,warning=''){
  root.querySelector('.edit-preview')?.remove();const area=node('section','edit-preview');
  try{valid(items);}catch(e){area.setAttribute('role','alert');area.append(node('p','segment-warning',e.message));root.append(area);return;}
  area.append(node('h4','','적용 후 미리보기'));if(warning)area.append(node('p','segment-warning',warning));describe(area,items.filter(s=>s._changed));
  // Freeze the exact draft generation; stale dialogs must never overwrite input.
  const before=JSON.stringify(serialize()),token=revision;
  area.append(button('확인하고 초안에 적용','check',()=>{
   ensure();if(before!==JSON.stringify(serialize())||token!==revision)throw Error('편집 내용이 바뀌었습니다. 미리보기를 다시 확인해주세요.');
   valid(items);const snapshot=draftRows();const bytes=JSON.stringify(snapshot).length*2;
   if(bytes>8*1024*1024)throw Error('안전한 실행 취소 메모리 한도를 초과합니다. 현재 작업은 적용하지 않았습니다.');
   history.push(snapshot);while(history.length>30||history.reduce((n,r)=>n+JSON.stringify(r).length*2,0)>8*1024*1024)history.shift();
   state.result.segments=items.map(({_changed,...s},i)=>({...s,sequence:i+1}));
   state.draft=new Map(rows().map(s=>[s.id,s.saved_text]));revision++;dialog.close();renderResult();toast('초안에 적용했습니다. 변경 저장 전까지는 저장되지 않습니다.');
   // The opener was re-rendered away; keep keyboard focus on the edited cue instead of <body>.
   const edited=items.find(s=>s._changed);if(edited)[...$('subtitle-rows').querySelectorAll('.segment')].find(r=>r.dataset.segment===edited.id)?.querySelector('textarea')?.focus({preventScroll:true});
  }));root.append(area);
 }
 function merge(id,direction){
  const items=draftRows(),index=items.findIndex(s=>s.id===id),other=index+direction;
  if(index<0||other<0||other>=items.length)throw Error('해당 방향에 인접 자막이 없습니다.');
  const left=Math.min(index,other),a=items[left],b=items[left+1],root=show('인접 자막 병합');
  root.append(node('h4','','변경 전'));describe(root,[a,b]);
  const join=a.saved_text.endsWith(' ')||/\s$/.test(a.saved_text)||/^\s/.test(b.saved_text)?'':' ';
  const combined={...a,id:uid(),start:Math.min(a.start,b.start),end:Math.max(a.end,b.end),saved_text:a.saved_text+join+b.saved_text,source_ids:[...new Set([...sources(a),...sources(b)])],_changed:true};
  items.splice(left,2,combined);
  preview(root,items,`화자 정보가 없어 같은 화자인지 확인이 필요합니다.${b.start-a.end>=1?' 발화 사이 공백을 포함합니다.':''}${combined.end-combined.start>7||combined.saved_text.length>84?' 병합 결과가 길어 가독성 확인이 필요합니다.':''}`);
 }
 function stamp(value){return timecode(value).replace(',','.');}
 function parse(value){const m=/^(\d{2,}):([0-5]\d):([0-5]\d)\.(\d{3})$/.exec(value.trim());if(!m)throw Error('HH:MM:SS.mmm 형식으로 입력해주세요.');return Number(m[1])*3600+Number(m[2])*60+Number(m[3])+Number(m[4])/1000;}
 function timeField(root,label,value){const line=node('label','edit-field',label),input=node('input');input.value=stamp(value);input.setAttribute('aria-label',label);line.append(input,button('현재 영상 시각 사용','time',()=>{const v=$('review-video');if(v.readyState<1||!Number.isFinite(v.currentTime))throw Error('영상을 먼저 불러와주세요.');input.value=stamp(v.currentTime);input.dispatchEvent(new Event('input',{bubbles:true}));}));root.append(line);return input;}
 function split(id){
  const items=draftRows(),i=items.findIndex(s=>s.id===id);if(i<0)return;const s=items[i],root=show('자막 분할');
  root.append(node('p','','텍스트에서 분할할 위치에 커서를 두세요. 시간은 별도로 지정합니다.'));
  const input=node('textarea');input.value=s.saved_text;input.readOnly=true;input.setAttribute('aria-label','텍스트 분할 위치');root.append(input);
  let point=0;for(const event of ['click','keyup','select'])input.addEventListener(event,()=>{if(point!==input.selectionStart)root.querySelector('.edit-preview')?.remove();point=input.selectionStart;});
  const boundary=timeField(root,'분할 시각',s.start);root.append(node('p','','시각 추천은 제공하지 않습니다. 음성과 대조하여 직접 지정해주세요.'));
  root.append(button('분할 미리보기','split',()=>{
   const at=parse(boundary.value);if(point<=0||point>=s.saved_text.length||at<=s.start||at>=s.end)throw Error('문구 내부와 시작·종료 사이의 시각을 선택해주세요.');
   if(/[\uD800-\uDBFF]/.test(s.saved_text[point-1])&&/[\uDC00-\uDFFF]/.test(s.saved_text[point]))throw Error('문자 중간은 선택할 수 없습니다.');
   const a=s.saved_text.slice(0,point),b=s.saved_text.slice(point);if(a+b!==s.saved_text)throw Error('원문 보존 검사에 실패했습니다.');
   const next=clone(items);next.splice(i,1,{...s,id:uid(),end:at,saved_text:a,_changed:true},{...s,id:uid(),start:at,saved_text:b,_changed:true});preview(root,next);
  }));
 }
 function timeEdit(id){
  const items=draftRows(),i=items.findIndex(s=>s.id===id);if(i<0)return;const s=items[i],root=show('자막 시간 수정');describe(root,[s]);
  root.append(node('p','',`${i?`이전 ${String(i).padStart(3,'0')}번 종료: ${stamp(items[i-1].end)}`:'첫 자막 · 시작은 00:00:00.000 이상'} / ${i+1<items.length?`다음 ${String(i+2).padStart(3,'0')}번 시작: ${stamp(items[i+1].start)}`:`마지막 자막 · 영상 종료: ${stamp(state.result.job.duration)}`}`));
  const start=timeField(root,'시작 시각',s.start),end=timeField(root,'종료 시각',s.end);
  root.append(button('시간 수정 미리보기','time',()=>{const next=clone(items);next[i]={...s,start:parse(start.value),end:parse(end.value),_changed:true};preview(root,next);}));
 }
 function add(start,end){
  const items=draftRows(),root=show('자막 직접 추가');root.append(node('p','',`인접 범위 ${stamp(start)} ~ ${stamp(end)} · 무음일 수도 있습니다. 직접 확인한 문구만 입력하세요.`));
  const begin=timeField(root,'시작 시각',start),finish=timeField(root,'종료 시각',end),input=node('textarea');input.setAttribute('aria-label','추가할 자막 문구');root.append(input);
  root.append(button('추가 미리보기','add',()=>{const a=parse(begin.value),b=parse(finish.value);if(a<start||b>end)throw Error('선택한 인접 공백 범위 안으로 입력해주세요.');const next=clone(items);next.push({id:uid(),start:a,end:b,saved_text:input.value,original_text:'',source_ids:[],_changed:true});next.sort((a,b)=>a.start-b.start);preview(root,next);}));
 }
 function undo(){ensure();if(!history.length)return;state.result.segments=history.pop();state.draft=new Map(rows().map(s=>[s.id,s.saved_text]));revision++;renderResult();toast('구간 편집을 실행 취소했습니다. 직전 구조 작업 당시 문구로 복원됩니다.');const list=$('subtitle-rows');(list.querySelector('[aria-label="구간 편집 실행 취소"]:not(:disabled)')||list.querySelector('.segment textarea'))?.focus({preventScroll:true});}
 function attach(content,s,index){
  if(!active())return;
  const actions=node('div','segment-actions'),menu=node('details','segment-menu'),summary=node('summary','','구간 편집');menu.append(summary);
  const list=rows();menu.append(button('이전과 병합','merge',()=>merge(s.id,-1)),button('다음과 병합','merge',()=>merge(s.id,1)),button('자막 분할','split',()=>split(s.id)),button('시간 수정','time',()=>timeEdit(s.id)),button('앞에 추가','add',()=>add(index?list[index-1].end:0,s.start)),button('뒤에 추가','add',()=>add(s.end,list[index+1]?.start??state.result.job.duration)));
  if(state.config?.capabilities?.clip_retry===1)menu.append(button('구간 다시 인식','time',()=>retryClip(s.id)));
  const warning=node('p','segment-warning');warning.hidden=true;const suggested=node('div','segment-suggested');
  actions.dataset.editId=s.id;actions.append(warning,suggested,menu);
  const hints=content.querySelector('.review-hints');if(hints)hints.before(actions);else content.append(actions);
 }
 async function retryClip(segmentId){
  // Saved split/merge segments keep their draft: id permanently, so judge by the saved revision.
  ensure();if(structureChanged()||!state.result?.segments?.some(s=>s.id===segmentId))throw Error('구간 구조 변경을 저장한 뒤 다시 인식해주세요.');
  const root=show('구간 다시 인식'),id=state.selected,before=JSON.stringify(serialize()),token=revision;
  const current=rows().find(s=>s.id===segmentId);if(!current)throw Error('자막 구간을 찾지 못했습니다.');
  root.append(node('p','','앞뒤 음성을 함께 다시 인식합니다. 후보는 틀릴 수 있으므로 음성과 대조한 뒤 적용해주세요.'));
  root.append(node('h4','','현재 자막'));describe(root,[{...current,saved_text:text(current)}]);
  const status=node('p','','다른 작업이 끝나면 다시 인식합니다.');status.setAttribute('role','status');root.append(status);
  let rid=null,finished=false;
  root.addEventListener('close',()=>{if(rid&&!finished)api(`/api/clip-retries/${encodeURIComponent(rid)}/cancel`,{method:'POST'}).catch(()=>{});},{once:true});
  try{
   let result=await api(`/api/videos/${encodeURIComponent(id)}/clip-retry`,{method:'POST',body:JSON.stringify({revision:state.result.job.revision,segment_id:segmentId})});
   rid=result.id;
   if(!root.open){await api(`/api/clip-retries/${encodeURIComponent(rid)}/cancel`,{method:'POST'});return;}
   while(root.open&&['queued','running'].includes(result.status)){
    status.textContent=result.status==='queued'?'다른 작업이 끝나면 다시 인식합니다.':'선택 구간과 앞뒤 음성을 다시 인식하고 있습니다.';
    await new Promise(resolve=>setTimeout(resolve,1200));
    if(!root.open)return;
    result=await api(`/api/clip-retries/${encodeURIComponent(rid)}`);
   }
   finished=true;
   if(!root.open)return;
   if(result.status!=='completed')throw Error(result.error||'구간 다시 인식이 취소되었습니다.');
   if(!active()||id!==state.selected||token!==revision||before!==JSON.stringify(serialize()))throw Error('편집 내용이 바뀌었습니다. 다시 선택해주세요.');
   status.textContent='후보를 확인하거나 수정한 뒤 초안에 적용할 수 있습니다.';
   const label=node('label','edit-field','다시 인식한 후보'),input=node('textarea');input.setAttribute('aria-label','다시 인식한 후보');input.value=result.result.candidate;label.append(input);root.append(label);
   if(!input.value)root.append(node('p','segment-warning','선택한 시간 안에 정렬된 단어가 없습니다. 앞뒤 인식 내용을 참고해 직접 입력해주세요.'));
   root.append(node('h4','','앞뒤 음성의 인식 내용'),node('p','',result.result.context||'인식된 문구가 없습니다.'));
   root.append(button('후보 미리보기','check',()=>{
    ensure();if(id!==state.selected||token!==revision||before!==JSON.stringify(serialize()))throw Error('편집 내용이 바뀌었습니다. 다시 선택해주세요.');
    const items=draftRows(),row=items.find(s=>s.id===segmentId);if(!row)throw Error('자막 구간을 찾지 못했습니다.');
    row.saved_text=input.value;row._changed=true;preview(root,items,'후보가 음성과 일치하는지 확인해주세요.');
   }));
  }catch(error){if(root.open)status.textContent=error.message;}
 }
 async function reflow(){
  const root=show('자막 자동 정리'),before=JSON.stringify(serialize()),token=revision,id=state.selected;
  root.append(node('p','','현재 문구와 시각을 보존하면서 짧게 끊긴 자막과 긴 자막을 정리합니다. 영상은 다시 인식하지 않습니다.'));
  const message=node('p','','자막 구간을 정리하고 있습니다.');message.setAttribute('role','status');root.append(message);
  try{
   const result=await api(`/api/videos/${encodeURIComponent(id)}/reflow`,{method:'POST',body:JSON.stringify({revision:state.result.job.revision,mode:'adaptive',segments:serialize()})});
   if(!active()||id!==state.selected||token!==revision||before!==JSON.stringify(serialize())||!root.isConnected||!root.open)return;
   message.textContent=result.note;
   if(!result.report.applied)return;
   preview(root,result.segments,result.report.needs_review?'일부 구간은 정리가 어려워 원래 시각을 유지했습니다. 적용 전 내용을 확인해주세요.':'적용 후에도 문구·화자 경계를 원문과 대조해주세요.');
  }catch(error){if(root.isConnected&&root.open)message.textContent=error.message;}
 }
 function toolbar(root){
  if(!active())return;
  const b=button('구간 편집 실행 취소','undo',undo);b.disabled=!history.length||state.busy;
  if(state.config?.capabilities?.subtitle_reflow===1){
   const tidy=button('자막 자동 정리','merge',()=>reflow());tidy.disabled=state.busy||!rows().length;root.append(tidy);
  }
  root.append(b);
 }
 function refresh(){
  clearTimeout(timer);if(!active())return;
  const items=draftRows(),key=JSON.stringify([state.selected,items.map(s=>[s.id,s.start,s.end,s.saved_text])]);
  if(key!==analysisKey){analysis=SubtitleQuality.analyze(items,state.result.job.duration);analysisKey=key;}
  const byId=new Map(analysis.candidates.filter(c=>!c.reasons.some(r=>r.type==='gap')).map(c=>[c.segmentId,c]));
  for(const actions of $('subtitle-body').querySelectorAll('.segment-actions')){
   const id=actions.dataset.editId,candidate=byId.get(id),warning=actions.querySelector('.segment-warning'),suggested=actions.querySelector('.segment-suggested');
   warning.hidden=!candidate;warning.textContent=candidate?'검토 필요 · '+candidate.reasons.map(r=>r.detail).join(' · '):'';
   const signature=JSON.stringify(candidate?.reasons.map(r=>r.type)||[]);if(suggested.dataset.signature===signature)continue;suggested.dataset.signature=signature;suggested.replaceChildren();
   if(candidate?.reasons.some(r=>r.type==='short'))suggested.append(button('이전과 병합','merge',()=>merge(id,-1)),button('다음과 병합','merge',()=>merge(id,1)));
   if(candidate?.reasons.some(r=>r.type==='long'||r.type==='cps'))suggested.append(button('자막 분할','split',()=>split(id)));
   if(candidate?.reasons.some(r=>r.type==='time'||r.type==='repeat'))suggested.append(button('시간 수정','time',()=>timeEdit(id)));
  }
  // Gap rows depend only on structural time changes, never reset text inputs.
  const body=$('subtitle-body'),gapKey=JSON.stringify([state.selected,items.map(s=>[s.id,s.start,s.end])]);
  if(body.dataset.gapKey!==gapKey){
   body.dataset.gapKey=gapKey;body.querySelectorAll('.segment-gap').forEach(e=>e.remove());
   const targets=new Map([...body.querySelectorAll('.segment')].map(row=>[row.dataset.segment,row]));
   let previous=0;
   for(const s of items){if(s.start-previous>=SubtitleQuality.LIMITS.gapSeconds)gapRow(previous,s.start,targets.get(s.id));previous=Math.max(previous,s.end);}
   if(state.result.job.duration-previous>=SubtitleQuality.LIMITS.gapSeconds)gapRow(previous,state.result.job.duration,null);
  }
 }
 function gapRow(start,end,target){const row=node('div','segment-gap');row.append(node('p','segment-warning',`${stamp(start)} ~ ${stamp(end)} · ${(end-start).toFixed(1)}초 동안 자막 없음 · 무음일 수 있습니다.`),button('자막 추가','add',()=>add(start,end)));if(target)target.before(row);else $('subtitle-rows').append(row);}
 function changed(){clearTimeout(timer);timer=setTimeout(refresh,350);}
 // Connected provenance groups handle many-to-one merges, one-to-many splits,
 // and their combinations without matching mutable sequence numbers or times.
 function comparisonGroups(original,saved){
  const parent=Array.from({length:original.length+saved.length},(_,i)=>i),byId=new Map(original.map((s,i)=>[s.id,i]));
  function find(i){while(parent[i]!==i){parent[i]=parent[parent[i]];i=parent[i];}return i;}
  saved.forEach((s,i)=>{for(const id of sources(s)){const j=byId.get(id);if(j!==undefined)parent[find(original.length+i)]=find(j);}});
  const groups=new Map();
  for(const [list,side,offset] of [[original,'original',0],[saved,'saved',original.length]])list.forEach((s,i)=>{const key=find(offset+i);if(!groups.has(key))groups.set(key,{original:[],saved:[]});groups.get(key)[side].push(s);});
  // Unlinked additions/deletions stay explicit instead of guessing a match.
  return [...groups.values()].sort((a,b)=>(a.saved[0]?.start??a.original[0].start)-(b.saved[0]?.start??b.original[0].start));
 }
 function comparisonCell(list,side,parts){
  const cell=node('div','diff-cell structural-comparison');let part=0,offset=0;
  function consume(length,target){while(length>0&&part<parts.length){const p=parts[part],size=Math.min(length,p.text.length-offset);if(target)target.append(node(p.changed?(side?'ins':'del'):'span','',p.text.slice(offset,offset+size)));length-=size;offset+=size;if(offset===p.text.length){part++;offset=0;}}}
  for(const [i,s] of list.entries()){
   if(i)consume(1); // The separator belongs to the group diff, not a cue.
   const cue=node('div');cue.dataset.segment=s.id;cue.append(node('div','diff-meta',`${s.sequence} · ${stamp(s.start)} → ${stamp(s.end)}`));
   consume((side?s.saved_text:s.original_text).length,cue);cell.append(cue);
  }
  if(!list.length)cell.append(node('p','diff-meta',side?'저장본 구간 없음':'원본 구간 없음'));
  return cell;
 }
 function compare(root){
  const data=active()?baseline:state.result;if(!data?.structure_edited)return false;
  state.changed=[];state.diffIndex=-1;
  $('diff-basis').textContent='AI 원본 ↔ 마지막 저장본 · 병합·분할은 원본 출처가 연결된 구간끼리 비교';
  const groups=comparisonGroups(data.original_segments||[],data.segments);
  for(const group of groups){
   const signature=(list,side)=>JSON.stringify(list.map(s=>[s.start,s.end,side?s.saved_text:s.original_text]));
   const changed=signature(group.original,0)!==signature(group.saved,1),row=node('div',`diff-row${changed?' changed':''}`);
   row.dataset.originalIds=JSON.stringify(group.original.map(s=>s.id));row.dataset.savedIds=JSON.stringify(group.saved.map(s=>s.id));
   const parts=inlineDiff(group.original.map(s=>s.original_text).join('\n'),group.saved.map(s=>s.saved_text).join('\n'));
   row.append(comparisonCell(group.original,0,parts[0]),comparisonCell(group.saved,1,parts[1]));root.append(row);if(changed)state.changed.push(row);
  }
  if(!groups.length)root.append(node('p','diff-empty','인식된 자막 구간이 없습니다.'));
  $('diff-count').textContent=`원본 ${(data.original_segments||[]).length}개 · 저장본 ${data.segments.length}개 · 비교 ${groups.length}개 묶음 · 변경 ${state.changed.length}개`;
  $('diff-prev').disabled=$('diff-next').disabled=!state.changed.length;$('compare-dialog').showModal();return true;
 }
 return {begin,active,dirty,cancel,accepted,payload,structureChanged,serialize,attach,toolbar,merge,split,add,timeEdit,parse,undo,refresh,changed,compare};
})();
