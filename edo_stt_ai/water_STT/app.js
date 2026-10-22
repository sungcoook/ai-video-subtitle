var API_BASE=(location.protocol==='file:')?'http://127.0.0.1:8080':(location.protocol+'//'+location.hostname+':'+location.port);
function api(path,opts){opts=opts||{};var h=Object.assign({'Content-Type':'application/json'},opts.headers||{});return fetch(API_BASE+path,Object.assign({},opts,{headers:h})).then(function(r){var ct=r.headers.get('content-type')||'';return ct.includes('application/json')?r.json():r.text();});}
function setText(id,t){var e=document.getElementById(id);if(e)e.textContent=t;}
function _esc(s){return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function setVal(id,v){var e=document.getElementById(id);if(e)e.value=v;}

var sbPanel=(function(){
  var _t=document.querySelectorAll('.sb-tab'),_p=document.querySelectorAll('.sb-panel');
  function show(i){_t.forEach(function(t,j){t.classList.toggle('active',i===j);});_p.forEach(function(p,j){p.classList.toggle('active',i===j);});}
  return {show:show};
})();

var settingsModal=(function(){
  var _F={'vllm_server_url':'m-vllm-url','vllm_model':'m-vllm-model','vllm_temperature':'m-vllm-temp','vllm_max_tokens':'m-vllm-tokens','vllm_timeout':'m-vllm-timeout','vllm_max_concurrent':'m-vllm-concur','stt_device':'m-stt-device','stt_compute_type':'m-stt-compute','stt_model_path':'m-stt-model-path','run_mode':'m-run-mode','run_device':'m-run-device','segment_tier':'m-segment-tier','embed_device':'m-embed-device'};
  function _load(){
    api('/api/settings').then(function(d){
      Object.keys(_F).forEach(function(k){var e=document.getElementById(_F[k]);if(e&&d[k]!=null)e.value=d[k];});
      var st=document.getElementById('m-api-key-status');
      if(st){st.textContent=d.has_openai_key?'설정됨':'미설정';st.style.color=d.has_openai_key?'var(--ok)':'var(--warn)';}
    }).catch(function(){});
  }
  function open(){_load();document.getElementById('modal-overlay').classList.add('open');}
  function close(){document.getElementById('modal-overlay').classList.remove('open');}
  function _sync(d){
    var map={'vllm_server_url':'vllm-url','vllm_model':'vllm-model','vllm_temperature':'vllm-temp','vllm_max_tokens':'vllm-tokens','vllm_timeout':'vllm-timeout','vllm_max_concurrent':'vllm-concur','plan_max_tokens':'vllm-plan-tokens','label_max_tokens':'vllm-label-tokens','refine_max_tokens':'vllm-refine-tokens','stt_device':'stt-device','stt_compute_type':'stt-compute','stt_model_path':'stt-model-path','run_mode':'run-mode','run_device':'run-device'};
    Object.keys(map).forEach(function(k){if(d[k]!=null)setVal(map[k],d[k]);});
  }
  function save(){
    var body={};
    Object.keys(_F).forEach(function(k){var e=document.getElementById(_F[k]);if(e)body[k]=e.value;});
    api('/api/settings',{method:'POST',body:JSON.stringify(body)}).then(function(){
      var msg=document.getElementById('modal-save-msg');msg.style.opacity='1';setTimeout(function(){msg.style.opacity='0';},2000);
      _sync(body);
    });
  }
  function init(){api('/api/settings').then(function(d){_sync(d);}).catch(function(){});}
  return {open:open,close:close,save:save,init:init};
})();

var promptModal=(function(){
  var _key='';
  var _VARS={
    'SEGMENT_PLAN_USER_TEMPLATE':'{duration_hhmmss}, {duration_sec}, {chunk_start_hhmmss}, {chunk_end_hhmmss}, {prev_context}, {boundary_candidates}, {compressed_text}',
    'SUMMARY_WITH_TEXT_USER_TEMPLATE':'{toc}, {full_text}',
    'SUMMARY_CASCADE_USER_TEMPLATE':'{cascade}, {duration_hhmmss}',
    'CORRECTION_USER_TEMPLATE':'{srt_text}',
  };
  function open(key,label,value){
    _key=key;setText('pm-title',label);setText('pm-key',key);
    var v=_VARS[key];
    document.getElementById('pm-vars').innerHTML='변수: <span>'+(v||'없음')+'</span>';
    document.getElementById('pm-textarea').value=value||'';
    document.getElementById('pm-save-msg').style.opacity='0';
    document.getElementById('pm-overlay').classList.add('open');
  }
  function close(){document.getElementById('pm-overlay').classList.remove('open');}
  function save(){
    var value=document.getElementById('pm-textarea').value;
    api('/api/prompts',{method:'POST',body:JSON.stringify({key:_key,value:value})}).then(function(d){
      if(d.status==='ok'){window._promptValues[_key]=value;var msg=document.getElementById('pm-save-msg');msg.style.opacity='1';setTimeout(function(){msg.style.opacity='0';},2000);}
      else{alert('저장 실패: '+(d.message||JSON.stringify(d)));}
    }).catch(function(e){alert('저장 실패: '+e.message);});
  }
  return {open:open,close:close,save:save};
})();

window._promptValues={};

var vllmPanel=(function(){
  function save(){
    var body={vllm_server_url:document.getElementById('vllm-url').value,vllm_model:document.getElementById('vllm-model').value,vllm_temperature:parseFloat(document.getElementById('vllm-temp').value)||0.3,vllm_max_tokens:parseInt(document.getElementById('vllm-tokens').value)||2048,vllm_timeout:parseInt(document.getElementById('vllm-timeout').value)||120,vllm_max_concurrent:parseInt(document.getElementById('vllm-concur').value)||8,plan_max_tokens:parseInt(document.getElementById('vllm-plan-tokens').value)||8000,label_max_tokens:parseInt(document.getElementById('vllm-label-tokens').value)||8000,refine_max_tokens:parseInt(document.getElementById('vllm-refine-tokens').value)||2000};
    api('/api/settings',{method:'POST',body:JSON.stringify(body)}).then(function(){_msg('저장됨 ✓',true);}).catch(function(e){_msg('저장 실패: '+e.message,false);});
  }
  function testConn(){
    _msg('연결 중...',null);
    var url=document.getElementById('vllm-url').value||'http://localhost:8000/v1';
    fetch(url.replace(/\/v1\/?$/,'')+'/v1/models').then(function(r){return r.json();}).then(function(d){_msg('연결 성공 - 모델: '+((d.data||[]).map(function(m){return m.id;}).join(', ')||'없음'),true);}).catch(function(e){_msg('연결 실패: '+e.message,false);});
  }
  function _msg(t,ok){var e=document.getElementById('vllm-msg');e.textContent=t;e.style.display='';e.style.color=ok===true?'var(--ok)':ok===false?'var(--err)':'var(--tx2)';}
  function loadPrompts(){
    api('/api/prompts').then(function(d){
      if(!d.keys)return;
      window._promptValues=d.values||{};
      var list=document.getElementById('prompt-list');list.innerHTML='';
      d.keys.forEach(function(item){
        var row=document.createElement('div');row.className='pm-row';
        var key=item.key,label=item.label;
        row.innerHTML='<div><div class="pm-row-label">'+_esc(label)+'</div><div class="pm-row-key">'+_esc(key)+'</div></div><button class="btn btn-g btn-sm">수정</button>';
        row.querySelector('button').addEventListener('click',function(){promptModal.open(key,label,window._promptValues[key]||'');});
        list.appendChild(row);
      });
    }).catch(function(){});
  }
  return {save:save,testConn:testConn,loadPrompts:loadPrompts};
})();

var sttPanel=(function(){
  var _t=null;
  var _IDS=['stt-port','stt-model-path','stt-device','stt-compute','stt-language','stt-max-workers'];
  function _badge(l,c){['stt-badge','stt-badge-top'].forEach(function(id){var e=document.getElementById(id);if(e){e.textContent=l;e.className='badge '+c;}});}
  function _btns(r){var s=document.getElementById('stt-btn-start'),t=document.getElementById('stt-btn-stop');if(s)s.disabled=r;if(t)t.disabled=!r;}
  function _inputs(d){_IDS.forEach(function(id){var e=document.getElementById(id);if(e)e.disabled=d;});}
  function _err(msg){var e=document.getElementById('stt-error');if(!e)return;if(msg){e.textContent=msg;e.style.display='';}else e.style.display='none';}
  function _apply(d){
    var alive=d.proc_alive,loaded=d.stt_health&&d.stt_health.loaded;
    setText('stt-pid',alive?('PID '+d.pid+'  :'+d.port):'');
    if(!alive){_badge('대기','badge-idle');_btns(false);_inputs(false);}
    else if(!loaded){_badge('로딩 중','badge-warn');_btns(true);_inputs(true);}
    else{_badge('실행 중','badge-ok');_btns(true);_inputs(true);}
  }
  function _poll(){if(_t)return;_t=setInterval(function(){api('/api/stt/status').then(function(d){_apply(d);if(!d.proc_alive)_stop();}).catch(function(){});},3000);}
  function _stop(){if(_t){clearInterval(_t);_t=null;}}
  function start(){
    _err(null);_badge('시작 중...','badge-warn');_btns(true);_inputs(true);
    var mw=document.getElementById('stt-max-workers').value;
    var body={port:parseInt(document.getElementById('stt-port').value)||9002,model_path:document.getElementById('stt-model-path').value.trim(),device:document.getElementById('stt-device').value,compute_type:document.getElementById('stt-compute').value,language:document.getElementById('stt-language').value,beam_size:5,max_workers:mw?parseInt(mw):2};
    api('/api/stt/start',{method:'POST',body:JSON.stringify(body)}).then(function(r){if(r.status==='started'||r.status==='already_running')_poll();else throw new Error(r.message||JSON.stringify(r));}).catch(function(e){_badge('오류','badge-err');_btns(false);_inputs(false);_err('시작 실패: '+e.message);});
  }
  function stop(){_stop();_badge('중지 중...','badge-warn');api('/api/stt/stop',{method:'POST'}).catch(function(){}).finally(function(){_badge('대기','badge-idle');_btns(false);_inputs(false);setText('stt-pid','');_err(null);});}
  function init(){api('/api/stt/status').then(function(d){_apply(d);if(d.proc_alive)_poll();}).catch(function(){});}
  return {start:start,stop:stop,init:init};
})();

var runPanel=(function(){
  var _t=null,_file=null,_offset=0;
  function onFileSelect(f){if(!f)return;_file=f;var n=document.getElementById('drop-file-name');if(n){n.textContent=f.name;n.style.display='';}}
  function _initDrop(){
    var z=document.getElementById('drop-zone');if(!z)return;
    z.addEventListener('dragover',function(e){e.preventDefault();z.classList.add('drag-over');});
    z.addEventListener('dragleave',function(){z.classList.remove('drag-over');});
    z.addEventListener('drop',function(e){e.preventDefault();z.classList.remove('drag-over');var f=e.dataTransfer.files[0];if(f)onFileSelect(f);});
  }
  function _badge(l,c){var e=document.getElementById('run-badge');if(e){e.textContent=l;e.className='badge '+c;}}
  function _btns(r){var s=document.getElementById('run-btn-start'),c=document.getElementById('run-btn-cancel');if(s)s.disabled=r;if(c)c.disabled=!r;}
  function _err(msg){var e=document.getElementById('run-error');if(!e)return;if(msg){e.textContent=msg;e.style.display='';}else e.style.display='none';}
  function _stop(){if(_t){clearInterval(_t);_t=null;}}
  function _poll(){
    if(_t)return;
    resultPanel.switchTab('log');
    _t=setInterval(function(){
      api('/api/run/status?offset='+_offset).then(function(d){
        setText('run-elapsed',d.elapsed_sec!=null?(d.elapsed_sec+'s'):'');
        if(d.new_lines&&d.new_lines.length){resultPanel.appendLog(d.new_lines);_offset=d.total_lines;}
        if(d.running){_badge('실행 중','badge-warn');}
        else{_stop();if(d.returncode===0){_badge('완료','badge-ok');_btns(false);document.dispatchEvent(new CustomEvent('pipeline-done',{detail:d}));}else if(d.returncode!=null){_badge('오류','badge-err');_btns(false);_err('종료 코드: '+d.returncode);}}
      }).catch(function(){});
    },1000);
  }
  function start(){
    if(!_file){alert('파일을 먼저 선택하세요.');return;}
    _err(null);_badge('전송 중...','badge-warn');_btns(true);_offset=0;resultPanel.clearLog();
    var mw=document.getElementById('run-max-workers').value;
    var fd=new FormData();
    fd.append('file',_file);
    fd.append('mode',document.getElementById('run-mode').value);
    fd.append('device',document.getElementById('run-device').value);
    fd.append('compute_type',document.getElementById('run-compute').value);
    fd.append('max_workers',mw?mw:'');
    fd.append('skip_llm',document.getElementById('run-skip-llm').checked?'true':'false');
    fd.append('force',document.getElementById('run-force').checked?'true':'false');
    fd.append('target_segments',document.getElementById('run-segments').value.trim());
    var k=document.getElementById('run-input-key'),n=document.getElementById('run-input-name');
    fd.append('input_key',k?k.value.trim():'');fd.append('input_name',n?n.value.trim():'');
    fetch(API_BASE+'/api/run',{method:'POST',body:fd}).then(function(r){return r.json();}).then(function(d){if(d.status==='started'){_badge('실행 중','badge-warn');_poll();}else throw new Error(d.message||JSON.stringify(d));}).catch(function(e){_badge('오류','badge-err');_btns(false);_err('실행 실패: '+e.message);});
  }
  function cancel(){_stop();api('/api/run/cancel',{method:'POST'}).catch(function(){});_badge('취소됨','badge-idle');_btns(false);}
  function resumePoll(fromOffset){_offset=fromOffset||0;_badge('실행 중','badge-warn');_btns(true);_poll();}
  function init(){_initDrop();}
  return {start:start,cancel:cancel,resumePoll:resumePoll,onFileSelect:onFileSelect,init:init};
})();

var resultPanel=(function(){
  var TABS=['log','toc','summary','srt','tags','en','guide'];
  function switchTab(tab){
    document.querySelectorAll('.tab-btn').forEach(function(b,i){b.classList.toggle('active',TABS[i]===tab);});
    document.querySelectorAll('.tab-pane').forEach(function(p){p.classList.toggle('active',p.id==='tab-'+tab);});
  }
  function clearLog(){var e=document.getElementById('log-output');if(e)e.innerHTML='';}
  function appendLog(lines){
    var e=document.getElementById('log-output');if(!e||!lines||!lines.length)return;
    var atBottom=e.scrollHeight-e.scrollTop<=e.clientHeight+40;
    lines.forEach(function(line){
      var span=document.createElement('span');
      var esc=line.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
      if(/\[ERROR\]/.test(line))                         {span.style.color='#f87171';}
      else if(/\[WARNING\]/.test(line))                  {span.style.color='#fbbf24';}
      else if(/={3,}/.test(line))                        {span.style.color='#3a4060';}
      else if(/\[INFO\] __main__ - \[/.test(line))       {span.style.color='#4f8ef7';span.style.fontWeight='600';}
      else if(/전사 완료|완료|성공|로드 완료/.test(line)) {span.style.color='#3ecf8e';}
      else if(/\[INFO\] __main__/.test(line))            {span.style.color='#e8eaf0';}
      else if(/\[INFO\]/.test(line))                     {span.style.color='#8b92b0';}
      else                                               {span.style.color='#545b78';}
      span.innerHTML=esc;
      if(e.hasChildNodes())e.appendChild(document.createTextNode('\n'));
      e.appendChild(span);
    });
    if(atBottom)e.scrollTop=e.scrollHeight;
  }
  function renderResult(data){
    if(data._filename)setText('result-filename',data._filename.replace('.json',''));
    var local=(data.local&&data.local[0])||{},tl=local.timeline_text||[];
    var tocList=document.getElementById('toc-list');
    if(tocList){if(tl.length){tocList.innerHTML=tl.map(function(t,i){var subs=(t.timeline_subtitle||[]).map(function(s){return '<span class="sub-badge">'+_esc(s)+'</span>';}).join('');var sum=t.timeline_summary?'<div class="si-sum">'+_esc(t.timeline_summary)+'</div>':'';return '<div class="section-item"><div class="si-head"><div class="si-num">'+(i+1)+'</div><div class="si-time">'+_esc(t.timeline_start||'')+' ~ '+_esc(t.timeline_end||'')+'</div><div class="si-title">'+_esc(t.timeline_title||('구간 '+(i+1)))+'</div></div>'+(subs?'<div class="si-subs">'+subs+'</div>':'')+sum+'</div>';}).join('');}else tocList.innerHTML='<div class="empty-st"><div class="ei">📋</div><div class="el">목차 없음</div></div>';}
    var sumEl=document.getElementById('summary-text');if(sumEl){var s=local.summary||data.summary_all_text||'';if(s)sumEl.textContent=s;else sumEl.innerHTML='<div class="empty-st"><div class="ei">📝</div><div class="el">요약 없음</div></div>';}
    var srtEl=document.getElementById('srt-code');if(srtEl)srtEl.textContent=local.timestamp_script_correction||local.timestamp_script||'(SRT 없음)';
    var tagsEl=document.getElementById('tags-content');
    if(tagsEl){var ko=(local.tag_text||data.tag_all_text||'').split(',').map(function(t){return t.trim();}).filter(Boolean);var en=(local.ko2en_tag_text||'').split(',').map(function(t){return t.trim();}).filter(Boolean);if(ko.length||en.length){var h='';if(ko.length)h+='<div class="tag-sec-title">한국어 태그</div><div class="tag-cloud">'+ko.map(function(t){return '<span class="tag-badge">'+_esc(t)+'</span>';}).join('')+'</div>';if(en.length)h+='<div class="tag-sec-title">English Tags</div><div class="tag-cloud">'+en.map(function(t){return '<span class="tag-badge">'+_esc(t)+'</span>';}).join('')+'</div>';tagsEl.innerHTML=h;}else tagsEl.innerHTML='<div class="empty-st"><div class="ei">🏷️</div><div class="el">태그 없음</div></div>';}
    var enEl=document.getElementById('en-content');
    if(enEl){var es=local.ko2en_summary||'',etl=tl.filter(function(t){return t.ko2en_timeline_title;});if(es||etl.length){var h2=es?'<div id="en-summary">'+_esc(es)+'</div>':'';h2+=etl.map(function(t,i){var sb=(t.ko2en_timeline_subtitle||[]).map(function(s){return '<span class="en-sub">'+_esc(s)+'</span>';}).join('');return '<div class="en-si"><div class="en-si-title">'+(i+1)+'. '+_esc(t.ko2en_timeline_title||('Section '+(i+1)))+'</div>'+(sb?'<div class="en-si-subs">'+sb+'</div>':'')+' </div>';}).join('');enEl.innerHTML=h2;}else enEl.innerHTML='<div class="empty-st"><div class="ei">🌐</div><div class="el">영문 결과 없음</div></div>';}
    switchTab('toc');
  }
  function copySrt(){var e=document.getElementById('srt-code');if(!e)return;navigator.clipboard.writeText(e.textContent).then(function(){var btn=e.closest('.tab-pane')&&e.closest('.tab-pane').querySelector('button');if(btn){btn.textContent='복사됨!';setTimeout(function(){btn.textContent='복사';},1500);}});}
  function _onDone(){api('/api/result/last').then(function(d){if(d&&!d.error)renderResult(d);}).catch(function(){});}
  function init(){document.addEventListener('pipeline-done',_onDone);}
  return {switchTab:switchTab,clearLog:clearLog,appendLog:appendLog,renderResult:renderResult,copySrt:copySrt,init:init};
})();

window.addEventListener('load',function(){
  sttPanel.init();runPanel.init();resultPanel.init();settingsModal.init();
  vllmPanel.loadPrompts();
  api('/api/run/status?offset=0').then(function(d){
    if(d.running){
      // 진행 중인 작업이 있으면 로그 폴링 재개 (결과 복원 안 함)
      if(d.log_tail&&d.log_tail.length)resultPanel.appendLog(d.log_tail);
      runPanel.resumePoll(d.total_lines);
      return;
    }
    // 진행 중인 작업 없으면 마지막 성공 결과 복원
    api('/api/result/last').then(function(rd){
      if(rd&&!rd.error)resultPanel.renderResult(rd);
    }).catch(function(){});
  }).catch(function(){});
});
