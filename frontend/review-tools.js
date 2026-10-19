/* Single top-layer auxiliary panel. Opening tools never rebuilds captions. */
'use strict';
window.ReviewTools=(()=>{
 const panel=document.getElementById('review-tool-popover'),title=document.getElementById('review-tool-title');
 const buttons=[...document.querySelectorAll('[data-review-tool]')];
 const nativePopover=typeof panel.showPopover==='function'&&typeof panel.hidePopover==='function';
 if(!nativePopover){panel.removeAttribute('popover');panel.classList.add('popover-fallback');panel.hidden=true;}
 const isOpen=()=>nativePopover?panel.matches(':popover-open'):!panel.hidden;
 let active=null,job=null,trigger=null,textKey=null,textRequest=0,timer;
 const labels={quality:'자막 품질 점검',text:'실제 TXT 파일 내용 · 읽기 전용',split:'분할 판단 내역 · 시청 가독성 개선 검증 전'};
 function paint(){for(const button of buttons)button.setAttribute('aria-expanded',String(button.dataset.reviewTool===active));}
 function close(restore=false){
  const back=trigger;active=null;paint();
  if(isOpen()){if(nativePopover)panel.hidePopover();else panel.hidden=true;}
  if(restore&&back?.isConnected&&!back.disabled)back.focus({preventScroll:true});
 }
 function position(){
  if(!active||!trigger)return;
  const rect=trigger.getBoundingClientRect(),width=Math.min(560,innerWidth-24);
  const top=Math.max(12,Math.min(rect.bottom+6,innerHeight-160));
  panel.style.width=width+'px';panel.style.left=Math.max(12,Math.min(rect.right-width,innerWidth-width-12))+'px';
  panel.style.top=top+'px';panel.style.maxHeight=Math.max(80,Math.min(440,innerHeight-top-12))+'px';
 }
 async function loadText(){
  if(active!=='text'||!state.result||state.result.job.state!=='completed')return;
  const id=state.selected,revision=state.result.job.revision,changes=draftChanges();
  const key=JSON.stringify([id,revision,editPayload()]);
  document.getElementById('file-preview-status').textContent=dirty()
   ?'미저장 편집본 TXT 미리보기 · 다운로드는 마지막 저장본 기준':`마지막 저장본 r${revision} TXT 미리보기 · 다운로드와 동일`;
  if(key===textKey)return;
  textKey=key;const request=++textRequest;
  const pre=document.getElementById('file-preview-content');pre.textContent='미리보기 불러오는 중…';
  try{
   const result=await api(`/api/videos/${id}/preview?format=txt`,{method:'POST',body:JSON.stringify({revision,...editPayload()})});
   if(request===textRequest&&id===state.selected)pre.textContent=result.text;
  }catch(error){if(request===textRequest){textKey=null;pre.textContent=error.message;}}
 }
 function draftChanged(){clearTimeout(timer);if(active==='text')timer=setTimeout(loadText,200);}
 function open(kind,button){
  if(active===kind){close(true);return;}
  active=kind;trigger=button;title.textContent=labels[kind];
  for(const pane of panel.querySelectorAll('.review-tool-pane'))pane.hidden=pane.dataset.toolPane!==kind;
  paint();position();
  if(!isOpen()){if(nativePopover)panel.showPopover();else panel.hidden=false;}
  document.getElementById('review-tool-content').scrollTop=0;
  document.getElementById('review-tool-close').focus({preventScroll:true});
  if(kind==='text')loadText();
 }
 function sync(){
  const ready=state.result?.job.id===state.selected&&state.result.job.state==='completed';
  for(const button of buttons)button.disabled=!ready;
  if(job!==state.selected||!ready){
   close();textKey=null;textRequest++;clearTimeout(timer);
   document.getElementById('file-preview-content').textContent='';
   document.getElementById('file-preview-status').textContent='';
  }
  job=state.selected;
  if(active==='text')loadText();
 }
 for(const button of buttons)button.onclick=()=>open(button.dataset.reviewTool,button);
 document.getElementById('review-tool-close').onclick=()=>close(true);
 panel.addEventListener('toggle',()=>{if(!isOpen()){active=null;paint();}});
 document.addEventListener('keydown',event=>{if(event.key==='Escape'&&isOpen()){event.preventDefault();close(true);}});
 document.addEventListener('click',event=>{if(active&&!panel.contains(event.target)&&!event.target.closest('[data-review-tool]'))close();});
 addEventListener('resize',position);
 addEventListener('scroll',event=>{if(!panel.contains(event.target))position();},true);
 return {sync,close,draftChanged};
})();
