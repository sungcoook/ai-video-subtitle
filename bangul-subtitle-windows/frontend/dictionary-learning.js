'use strict';
window.DictionaryLearning=(()=>{
 let context=null,version=0,panel;
 function ensure(){
  if(!panel){panel=document.createElement('section');panel.id='dictionary-learning';panel.hidden=true;panel.setAttribute('aria-label','수정한 표현 사전 등록');$('subtitle-body').before(panel);}
  return panel;
 }
 function sync(){if(context&&(state.selected!==context.job||state.editing||state.result?.job.revision!==context.revision)){version++;context=null;if(panel)panel.hidden=true;}}
 function status(message,error=false){const el=panel.querySelector('.learning-status');if(el){el.textContent=message;el.classList.toggle('error',error);}}
 function dismiss(){version++;context=null;panel.hidden=true;}
 function actions(){const row=document.createElement('div');row.className='learning-actions';return row;}
 function button(label,handler,primary=false){const el=document.createElement('button');el.type='button';el.textContent=label;if(primary)el.className='primary';el.onclick=handler;return el;}
 function shell(){
  ensure().hidden=false;panel.replaceChildren();
  const head=document.createElement('div');head.className='learning-heading';
  const title=document.createElement('strong');title.textContent='수정한 표현을 사전에 추가할까요?';
  head.append(title,button('넘어가기',dismiss));panel.append(head);
  const help=document.createElement('p');help.textContent='선택한 표현은 다른 영상에도 교정 제안으로 표시됩니다. 자막은 이미 저장되었습니다.';panel.append(help);
  const message=document.createElement('p');message.className='learning-status';message.setAttribute('role','status');panel.append(message);
 }
 async function load(){
  const current=context,request=++version;shell();status('등록할 표현을 확인하고 있습니다.');
  try{
   const result=await api(`/api/videos/${current.job}/dictionary-candidates`,{method:'POST',body:JSON.stringify({revision:current.revision,excluded_pairs:current.excluded})});
   if(request!==version||context!==current)return;
   if(!result.candidates.length){dismiss();return;}
   current.result=result;status(result.omitted?'후보가 많아 우선 50개를 표시합니다.':'추가할 표현만 선택해주세요.');
   const list=document.createElement('div');list.className='learning-list';
   const register=button('선택 항목 추가',()=>add(register),true);register.disabled=true;
   for(const item of result.candidates){
    const label=document.createElement('label');label.className='learning-item';
    const check=document.createElement('input');check.type='checkbox';
    check.onchange=()=>{register.disabled=!list.querySelector('input:checked');};
    const text=document.createElement('span');text.textContent=`${item.incorrect} → ${item.correct}`;
    label.title=`저장 전: ${item.before}\n저장 후: ${item.after}`;label.append(check,text);list.append(label);
   }
   current.list=list;panel.append(list);const row=actions();row.append(register);panel.append(row);
  }catch(error){if(request===version&&context===current){status('자막 저장은 완료됐습니다. '+error.message,true);const row=actions();row.append(button('다시 확인',load));panel.append(row);}}
 }
 async function add(register){
  const current=context;if(!current?.result)return;
  const request=++version;
  const pairs=current.result.candidates.filter((_,index)=>current.list.querySelectorAll('input')[index].checked).map(({incorrect,correct})=>({incorrect,correct}));
  if(!pairs.length)return;
  register.disabled=true;for(const input of current.list.querySelectorAll('input'))input.disabled=true;
  panel.querySelector('.learning-heading button').disabled=true;
  status('선택한 표현을 사전에 추가하고 있습니다.');
  try{
   const result=await api(`/api/videos/${current.job}/dictionary-register`,{method:'POST',body:JSON.stringify({revision:current.revision,dictionary_version:current.result.dictionary_version,pairs,excluded_pairs:current.excluded})});
   if(request!==version||context!==current)return;
   shell();panel.querySelector('strong').textContent=result.added?`사전에 ${result.added}개 추가했습니다.`:'이미 사전에 등록된 표현입니다.';
   panel.querySelector('.learning-heading button').textContent='닫기';status('다음 자막 검수부터 적용됩니다.');
  }catch(error){if(request===version&&context===current){panel.querySelector('.learning-heading button').disabled=false;status('사전에는 추가하지 못했습니다. 자막 저장은 유지됩니다. '+error.message,true);const row=actions();row.append(button('다시 확인',load));panel.append(row);}}
 }
 function afterSave(job,revision,excluded){context={job,revision,excluded};load();}
 return {afterSave,sync};
})();
