'use strict';
window.KoreanReview = (() => {
 let key='', generation=0, cache=new Map(), timer, running=false, controller, message='', dictionaryVersion='', feedback='', feedbackTimer;
 const pending=new Set();
 const appliedPairs=new Set();
 const wrappers=new Map();
 function notice(){
  let el=document.getElementById('korean-review-notice');
  if(!el){el=document.createElement('div');el.id='korean-review-notice';el.setAttribute('role','status');$('subtitle-body').before(el);}
  el.hidden=!state.editing;
  el.textContent='● 주황색 표시는 사용자 사전에 등록된 교정 대상입니다. 클릭하면 수정됩니다.'+(message?' '+message:'')+(feedback?' '+feedback:'');
 }
 function paint(id){
  const entry=wrappers.get(id);if(!entry||!entry.input.isConnected)return;
  const {input,layer,inner,hints}=entry, result=cache.get(id);
  const issues=result?.text===input.value?result.issues.filter(i=>validIssue(input.value,i)):[];
  const signature=JSON.stringify([input.value,issues]);
  if(entry.signature!==signature){entry.signature=signature;
  inner.replaceChildren();hints.replaceChildren();
  const ranges=issues.map(i=>[i.start,i.end]).sort((a,b)=>a[0]-b[0]);const merged=[];
  for(const r of ranges){if(r[0]<0||r[1]>input.value.length||r[0]>=r[1])continue;const last=merged.at(-1);if(last&&r[0]<=last[1])last[1]=Math.max(last[1],r[1]);else merged.push([...r]);}
  let cursor=0;
  for(const [a,b] of merged){inner.append(document.createTextNode(input.value.slice(cursor,a)));const mark=document.createElement('mark');mark.textContent=input.value.slice(a,b);inner.append(mark);cursor=b;}
  inner.append(document.createTextNode(input.value.slice(cursor)+'\u200b'));
  for(const issue of issues){const button=document.createElement('button');button.type='button';button.className='review-hint';button.textContent=JSON.stringify(issue.original)+' → '+JSON.stringify(issue.suggestion);button.title='클릭 또는 Enter로 초안에 적용 · '+'용어 사전'+' 제안: '+JSON.stringify(issue.suggestion)+(issue.detail?' · '+issue.detail:'');button.onclick=()=>apply(id,input,result.text,issue);button.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();if(!e.repeat)apply(id,input,result.text,issue);}};hints.append(button);}
  }
  const style=getComputedStyle(input);
  for(const name of ['fontFamily','fontSize','fontWeight','lineHeight','letterSpacing','paddingTop','paddingBottom','paddingLeft','paddingRight','tabSize'])layer.style[name]=style[name];
  layer.style.width=input.clientWidth+'px';layer.style.height=input.clientHeight+'px';
  inner.style.transform=`translate(${-input.scrollLeft}px,${-input.scrollTop}px)`;
 }
 function comparable(text){return text.normalize('NFC').replace(/[\u200b\u2060\ufeff]/g,'').replace(/\s+/g,' ').trim();}
 function validIssue(text,i){const c=i.change;return i.source==='dictionary'&&Number.isInteger(i.start)&&Number.isInteger(i.end)&&i.start>=0&&i.end>i.start&&i.end<=text.length&&typeof i.suggestion==='string'&&text.slice(i.start,i.end)===i.original&&comparable(i.original)!==comparable(i.suggestion)&&c&&c.start===i.start&&c.end===i.end&&c.replacement===i.suggestion;}
 function appliedMessage(value){feedback=value;notice();clearTimeout(feedbackTimer);feedbackTimer=setTimeout(()=>{feedback='';notice();},2200);}
 function apply(id,input,reviewedText,issue){
  if(!state.editing||!input.isConnected||wrappers.get(id)?.input!==input||input.dataset.composing)return;
  const before=input.value, old=cache.get(id), c=issue.change;
  if(before!==reviewedText||state.draft.get(id)!==before||!validIssue(before,issue)){
   changed(id);appliedMessage('문구가 바뀌어 다시 검토합니다.');return;
  }
  const expected=before.slice(0,c.start)+c.replacement+before.slice(c.end);
  if(expected.length>input.maxLength){appliedMessage('자막 최대 글자 수를 초과하여 적용하지 않았습니다.');return;}
  const top=input.scrollTop,left=input.scrollLeft;
  input.focus();input.setSelectionRange(c.start,c.end);
  // Chrome's native text command preserves the textarea undo stack.
  try{document.execCommand('insertText',false,c.replacement);}catch{}
  if(input.value===before){input.setRangeText(c.replacement,c.start,c.end,'end');}
  if(input.value!==expected){changed(id);appliedMessage('적용 결과를 확인해주세요.');return;}
  appliedPairs.add(JSON.stringify([issue.original,issue.suggestion]));
  if(state.draft.get(id)!==expected)input.dispatchEvent(new Event('input',{bubbles:true}));
  const delta=c.replacement.length-(c.end-c.start), remaining=[];
  for(const candidate of old?.issues||[]){
   if(candidate===issue||candidate.start<c.end&&candidate.end>c.start)continue;
   const shift=candidate.start>=c.end?delta:0;
   const moved={...candidate,start:candidate.start+shift,end:candidate.end+shift,
    change:{...candidate.change,start:candidate.change.start+shift,end:candidate.change.end+shift},
    ...(candidate.spacing_edits?{spacing_edits:candidate.spacing_edits.map(e=>({...e,start:e.start+shift,end:e.end+shift}))}:{})};
   if(validIssue(expected,moved))remaining.push(moved);
  }
  cache.set(id,{id,text:expected,issues:remaining});pending.add(id);paint(id);
  input.scrollTop=top;input.scrollLeft=left;paint(id);
  clearTimeout(timer);timer=setTimeout(run,650);appliedMessage('교정을 초안에 적용했습니다. 변경 저장이 필요합니다.');
 }
 function attach(input,segment){
  const wrapper=document.createElement('div');wrapper.className='review-editor';
  const viewport=document.createElement('div');viewport.className='review-input';
  const layer=document.createElement('div');layer.className='review-backdrop';layer.setAttribute('aria-hidden','true');const inner=document.createElement('div');layer.append(inner);
  const hints=document.createElement('div');hints.className='review-hints';
  viewport.append(layer,input);wrapper.append(viewport,hints);
  const old=wrappers.get(segment.id);old?.observer.disconnect();
  const observer=new ResizeObserver(()=>paint(segment.id));
  wrappers.set(segment.id,{input,layer,inner,hints,observer});observer.observe(input);
  input.addEventListener('scroll',()=>paint(segment.id));
  input.addEventListener('compositionstart',()=>{input.dataset.composing='true';cache.delete(segment.id);paint(segment.id);});
  input.addEventListener('compositionend',()=>{delete input.dataset.composing;changed(segment.id);});
  return wrapper;
 }
 function changed(id){cache.delete(id);pending.add(id);paint(id);clearTimeout(timer);timer=setTimeout(run,650);}
 function sync(){
  const next=state.editing&&state.result?state.selected+':'+state.result.job.revision:'';
  if(next!==key){key=next;generation++;controller?.abort();cache.clear();pending.clear();appliedPairs.clear();message='';feedback='';dictionaryVersion='';}
  for(const [id,entry] of wrappers){if(!entry.input.isConnected){entry.observer.disconnect();wrappers.delete(id);}else paint(id);}
  notice();clearTimeout(timer);if(key)timer=setTimeout(run,50);
 }
 async function run(){
  if(running||!key)return;running=true;const version=generation;let retries=0;
  try{
   while(key&&version===generation){
    let length=0;const segments=[];let skipped=0;
    for(const s of state.result.segments){const text=state.draft.get(s.id)??s.saved_text;
     if(text.length>1000){skipped++;continue;}
     if(wrappers.get(s.id)?.input.dataset.composing||cache.get(s.id)?.text===text&&!pending.has(s.id))continue;
     if(segments.length===8||length+text.length>2000)break;
     segments.push({id:s.id,text});length+=text.length;
    }
    if(!segments.length){const count=[...cache.values()].reduce((n,item)=>n+item.issues.length,0);message='검토 완료 · '+(count?`검토 후보 ${count}개`:'검토할 후보 없음')+(skipped?` · 긴 구간 ${skipped}개는 수동 확인`:'');notice();break;}
    message='검토 중 · 입력과 저장은 계속 가능합니다.';notice();
    controller=new AbortController();
    const response=await fetch(appURL(`/api/videos/${state.selected}/review`),{method:'POST',headers:{'Content-Type':'application/json','X-Workspace-Token':state.config.token},body:JSON.stringify({revision:state.result.job.revision,segments}),signal:controller.signal}).catch(e=>{if(e.name==='AbortError')throw e;throw new Error('검토 불가 · 편집과 저장은 계속 가능합니다.');});
    if(response.status===429&&retries++<2){await new Promise(r=>setTimeout(r,1200));continue;}
    if(!response.ok){const error=await response.json().catch(()=>({}));throw new Error(typeof error.detail==='string'?error.detail:'검토 불가 · 편집과 저장은 계속 가능합니다.');}retries=0;
    const result=await response.json();if(version!==generation||!key)break;
    if(dictionaryVersion&&result.dictionary_version!==dictionaryVersion){cache.clear();for(const id of wrappers.keys())paint(id);}dictionaryVersion=result.dictionary_version;
    for(const item of result.items){if(state.draft.get(item.id)===item.text&&!wrappers.get(item.id)?.input.dataset.composing){item.issues=item.issues.filter(i=>validIssue(item.text,i));cache.set(item.id,item);pending.delete(item.id);paint(item.id);}}
    await new Promise(r=>setTimeout(r,60));
   }
  }catch(error){if(version===generation&&key){cache.clear();for(const id of wrappers.keys())paint(id);message=error.message;notice();}}
  finally{running=false;if(key&&version!==generation)timer=setTimeout(run,50);}
 }
 function learningExclusions(){return [...appliedPairs].slice(0,1000).map(value=>{const [incorrect,correct]=JSON.parse(value);return {incorrect,correct};}).filter(pair=>pair.incorrect.length<=100&&pair.correct.length<=100);}
 window.addEventListener('server-shutdown',()=>{generation++;key='';controller?.abort();clearTimeout(timer);});
 return {attach,changed,sync,learningExclusions};
})();
