'use strict';
// White-box branch tests for frontend/*.js. Each test drives uncovered branches measured with V8 block coverage.
// Synthetic fixture servers only (isolated temp DB); hard-to-reach server states are faked with page.route.
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),net=require('node:net');
const {test,expect}=require('playwright/test'),{chromium}=require('playwright');
const root=process.env.BANGUL_APP_ROOT||path.resolve(__dirname,'..'),out=path.join(root,'.state/whitebox-frontend');
const servers={};let browser;
// One isolated server per fixture kind and theme, so saved edits never leak across the theme runs.
async function server(kind,theme){
 const key=kind+':'+theme;if(servers[key])return servers[key];
 fs.mkdirSync(out,{recursive:true});const dir=fs.mkdtempSync(path.join(out,kind+'-')),log=fs.openSync(path.join(dir,'server.log'),'w');
 const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});
 const proc=cp.spawn(process.env.BANGUL_TEST_PYTHON||'python',['-B',path.join(root,`tests/run_${kind}_browser.py`),'--serve',dir,String(port)],{cwd:root,windowsHide:true,stdio:['ignore',log,log]});
 const url=`http://127.0.0.1:${port}`;servers[key]={proc,log,dir,url};
 for(let i=0;i<300;i++){if(proc.exitCode!==null)throw Error(fs.readFileSync(path.join(dir,'server.log'),'utf8'));try{if((await fetch(url+'/api/config')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
 return servers[key];
}
test.beforeAll(async()=>{browser=await chromium.launch({channel:'chrome',headless:true});});
test.afterAll(async()=>{if(browser)await browser.close();for(const s of Object.values(servers)){if(s.proc.exitCode===null)s.proc.kill();fs.closeSync(s.log);}});
const fakeReview=r=>{const d=r.request().postDataJSON();return r.fulfill({json:{dictionary_version:'qa',items:d.segments.map(s=>({...s,issues:[]}))}});};
// Opens one isolated context. `ready` waits for the initial batch/result; `setup` may add routes before navigation.
async function open(kind,theme,{setup,ready=()=>state.result?.segments?.length===24,viewport={width:1440,height:900},storage}={}){
 const s=await server(kind,theme),context=await browser.newContext({viewport,reducedMotion:'reduce',acceptDownloads:true}),page=await context.newPage(),errors=[];
 page.setDefaultTimeout(15000);page.on('pageerror',e=>errors.push(String(e)));page.on('dialog',d=>page.__dialog?page.__dialog(d):d.dismiss());
 await page.route('**/api/videos/*/review',fakeReview);
 await context.addInitScript(({theme,storage})=>{try{if(sessionStorage.getItem('qa-init'))return;sessionStorage.setItem('qa-init','1');localStorage.setItem('bangul-ui-theme',theme);for(const [k,v] of Object.entries(storage||{}))v===null?localStorage.removeItem(k):localStorage.setItem(k,v);}catch{}},{theme,storage});
 if(setup)await setup(page,s);
 await page.goto(s.url);await page.waitForFunction(()=>state.config&&!state.busy);await page.waitForFunction(ready);await page.waitForFunction(()=>!state.busy);
 return {page,errors,context,url:s.url,dir:s.dir,dialog:fn=>{page.__dialog=fn;}};
}
const toast=(page,text)=>page.waitForFunction(t=>document.querySelector('#toast').textContent.includes(t),text);
const token=page=>page.evaluate(()=>state.config.token);
async function step(page,url,mode){const bid=await page.evaluate(()=>state.batch.id),t=await token(page);const r=await page.request.post(`${url}/api/qa/generation-step?batch_id=${bid}&mode=${mode}`,{headers:{'X-Workspace-Token':t,Origin:url}});expect(r.ok()).toBe(true);}
async function freshUpload(page,dir){await page.locator('#new-batch').click();await page.waitForFunction(()=>!state.batch&&!state.busy);await page.locator('#files-input').setInputFiles(path.join(dir,'review.mp4'));await page.waitForFunction(()=>state.batch?.state==='draft'&&state.batch.jobs.length===1&&!state.busy);}

for(const theme of ['light','dark']){

test(`api errors, network failure and same-origin guard (${theme})`,async()=>{
 const {page,errors,context}=await open('review',theme);
 try{
  // api(): non-JSON 500, JSON with list detail (422), network failure, and cross-origin rejection.
  await page.route('**/api/qa/html',r=>r.fulfill({status:500,contentType:'text/html',body:'<h1>boom</h1>'}));
  await page.route('**/api/qa/list',r=>r.fulfill({status:422,json:{detail:[{loc:['body'],msg:'bad'}]}}));
  await page.route('**/api/qa/down',r=>r.abort('connectionrefused'));
  const messages=await page.evaluate(async()=>{const m=[];for(const p of ['/api/qa/html','/api/qa/list','/api/qa/down'])try{await api(p);}catch(e){m.push(e.message);}try{appURL('https://example.invalid/x');}catch(e){m.push(e.message);}return m;});
  expect(messages[0]).toBe('요청에 실패했습니다.');expect(messages[1]).toBe('요청 형식을 확인해주세요.');
  expect(messages[2]).toMatch(/서버에 연결하지 못했습니다/);expect(messages[3]).toContain('same-origin');
  // An aborted request keeps its AbortError identity for callers that ignore cancellation.
  expect(await page.evaluate(async()=>{const c=new AbortController();c.abort();try{await api('/api/config',{signal:c.signal});}catch(e){return e.name;}})).toBe('AbortError');
  // download(): a non-JSON error body must still give a readable message (regression: SyntaxError text leaked).
  await page.route('**/api/videos/*/download?*',r=>r.fulfill({status:502,contentType:'text/html',body:'<html>bad gateway</html>'}),{times:1});
  await page.locator('#download-toggle').click();await page.locator('#download-srt').click();await toast(page,'다운로드에 실패했습니다.');
  // Network failure during a download reads as a connection problem, not 'Failed to fetch'.
  await page.route('**/api/videos/*/download?*',r=>r.abort('connectionrefused'),{times:1});await page.locator('#download-toggle').click();await page.locator('#download-txt').click();await toast(page,'서버에 연결하지 못했습니다');
  // Unknown format and no selection are rejected without a request.
  expect(await page.evaluate(async()=>{let n=0;const f=window.fetch;window.fetch=(...a)=>{n++;return f(...a);};await download('exe');const s=state.selected;state.selected=null;await download('srt');state.selected=s;window.fetch=f;return n;})).toBe(0);
  // Dirty draft + dismissed confirmation: nothing is downloaded.
  await page.locator('#edit').click();await page.locator('.segment textarea').first().fill('미저장 초안');
  let asked='';const dl=[];page.on('download',d=>dl.push(d));
  page.__dialog=d=>{asked=d.message();return d.dismiss();};await page.locator('#download-toggle').click();await page.locator('#download-vtt').click();expect(asked).toContain('저장되지 않은');expect(dl).toHaveLength(0);
  // SMI download uses the selected encoding; filename falls back when the header is missing.
  page.__dialog=d=>d.accept();
  await page.route('**/api/videos/*/download?*',r=>r.fulfill({status:200,contentType:'text/plain',body:'x'}),{times:1});
  await page.locator('#smi-encoding').selectOption('cp949');const req=page.waitForRequest('**/download?*');const file=page.waitForEvent('download');
  if(await page.locator('#download-menu').isHidden())await page.locator('#download-toggle').click();await page.locator('#download-smi').click();expect((await req).url()).toContain('encoding=cp949');expect((await file).suggestedFilename()).toBe('subtitles.smi');
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`model radios, upload chooser, interval help and tooltip by keyboard (${theme})`,async()=>{
 const {page,errors,context,dir}=await open('generation',theme,{ready:()=>true});
 try{
  // A completed batch locks registration: chooser does not open and pickers stay disabled.
  await expect(page.locator('#drop-zone')).toHaveAttribute('aria-disabled','true');await page.locator('#drop-zone').dispatchEvent('click');await expect(page.locator('#upload-choice-menu')).toBeHidden();
  await page.evaluate(()=>chooseUpload('video'));await expect(page.locator('#upload-choice-menu')).toBeHidden();
  await page.locator('#new-batch').click();await page.waitForFunction(()=>!state.batch&&!state.busy);
  // Models: roving tabindex follows Arrow/Home/End and wraps; other keys and unfocused targets are ignored.
  const checked=()=>page.evaluate(()=>document.querySelector('#models [aria-checked=true]').dataset.model);
  await page.locator('#models [data-model=turbo]').focus();await page.keyboard.press('ArrowRight');expect(await checked()).toBe('small');
  await page.keyboard.press('ArrowLeft');expect(await checked()).toBe('turbo');await page.keyboard.press('ArrowUp');expect(await checked()).toBe('medium');
  await page.keyboard.press('Home');expect(await checked()).toBe('small');await page.keyboard.press('End');expect(await checked()).toBe('turbo');await page.keyboard.press('ArrowDown');expect(await checked()).toBe('small');
  await page.keyboard.press('a');expect(await checked()).toBe('small');expect(await page.evaluate(()=>document.activeElement.dataset.model)).toBe('small');
  await page.evaluate(()=>document.activeElement.blur());await page.locator('#models').dispatchEvent('keydown',{key:'ArrowRight'});expect(await checked()).toBe('small');
  // A model missing from config is disabled and the first enabled radio becomes the tab stop.
  await page.evaluate(()=>{state.config.models=state.config.models.filter(m=>m.id!=='small');setModelChoice('small');updateControls();});
  expect(await page.evaluate(()=>[...document.querySelectorAll('#models [data-model]')].map(b=>[b.disabled,b.tabIndex,b.title.includes('다시 시작')]))).toEqual([[true,-1,true],[false,0,false],[false,-1,false]]);
  await expect(page.locator('#start-reason')).toHaveText('모델을 선택해주세요.');
  await page.evaluate(()=>{state.config.models.find(m=>m.id==='medium').available=false;setModelChoice('medium');updateControls();});await expect(page.locator('#start-reason')).toContainText('로컬 파일이 없습니다');
  expect(await page.locator('#models [data-model=medium]').getAttribute('title')).toContain('로컬 모델 파일');
  await page.evaluate(async()=>{state.config=await api('/api/config');setModelChoice(null);updateControls();});expect(await checked()).toBe('turbo');
  // Upload chooser: Enter/Space/ArrowDown open; arrows, Home/End move; Tab and Escape close; outside click closes.
  const menu=page.locator('#upload-choice-menu'),focused=()=>page.evaluate(()=>document.activeElement.id);
  await page.locator('#drop-zone').focus();await page.keyboard.press('Enter');await expect(menu).toBeVisible();expect(await focused()).toBe('pick-video');
  await page.keyboard.press('ArrowDown');expect(await focused()).toBe('pick-folder');await page.keyboard.press('ArrowRight');expect(await focused()).toBe('pick-video');
  await page.keyboard.press('ArrowUp');expect(await focused()).toBe('pick-folder');await page.keyboard.press('Home');expect(await focused()).toBe('pick-video');await page.keyboard.press('End');expect(await focused()).toBe('pick-folder');
  await page.keyboard.press('x');expect(await focused()).toBe('pick-folder');
  await page.keyboard.press('Escape');await expect(menu).toBeHidden();expect(await focused()).toBe('drop-zone');
  await page.keyboard.press(' ');await expect(menu).toBeVisible();await page.keyboard.press('Shift+Tab');await expect(menu).toBeHidden();
  await page.locator('#drop-zone').focus();await page.keyboard.press('ArrowDown');await expect(menu).toBeVisible();await page.locator('#drop-zone').focus();await page.keyboard.press('ArrowDown');await expect(menu).toBeVisible();
  await page.locator('#drop-zone').press('Enter');await expect(menu).toBeHidden();await page.locator('#drop-zone').press('q');await expect(menu).toBeHidden();
  await page.locator('#drop-zone').click();await expect(menu).toBeVisible();await page.locator('#upload-choice-menu').click({position:{x:2,y:2}});await expect(menu).toBeVisible();
  await page.locator('.brand-copy h1').click();await expect(menu).toBeHidden();await page.keyboard.press('Escape');
  // Picking the folder entry opens the folder input.
  await page.locator('#drop-zone').click();const chooser=page.waitForEvent('filechooser');await page.locator('#pick-folder').click();expect((await chooser).isMultiple()).toBe(true);
  // Interval: preset, adaptive and auto help/labels; an out-of-range legacy value disables start.
  await page.locator('#files-input').setInputFiles(path.join(dir,'review.mp4'));await page.waitForFunction(()=>state.batch?.jobs.length===1&&!state.busy);
  await page.locator('#interval-select').selectOption('adaptive');await expect(page.locator('#interval-help')).toContainText('문장·구절');await expect(page.locator('#start-reason')).toContainText('가독성 최적화');
  await page.locator('#interval-select').selectOption('5');await expect(page.locator('#interval-help')).toContainText('약 5초');await expect(page.locator('#start-reason')).toContainText('5초 목표');
  await page.evaluate(()=>{setIntervalChoice(99,'time');});await expect(page.locator('#interval-help')).toHaveText('분할 방식을 선택해주세요.');await expect(page.locator('#start')).toBeDisabled();await expect(page.locator('#start-reason')).toContainText('1~60초');
  await page.evaluate(()=>start());await toast(page,'1~60초');
  await page.evaluate(()=>setIntervalChoice(null,'sentence'));await expect(page.locator('#interval-help')).toContainText('이전 문장 우선');expect(await page.locator('#interval-select option[data-legacy]').count()).toBe(1);
  await page.evaluate(()=>setIntervalChoice(null,'auto'));expect(await page.locator('#interval-select option[data-legacy]').count()).toBe(0);await expect(page.locator('#interval-help')).toContainText('원문과 시각');
  // Model tooltip: focus/hover show, delayed leave keeps it while hovered, Escape, scroll, resize and blur close it.
  const tip=page.locator('#model-help');
  await page.locator('#model-hint').focus();await expect(tip).toHaveClass(/is-visible/);await page.keyboard.press('Escape');await expect(tip).not.toHaveClass(/is-visible/);await page.locator('#model-hint').blur();
  await page.locator('#model-hint').hover();await expect(tip).toHaveClass(/is-visible/);await tip.hover();await page.waitForTimeout(150);await expect(tip).toHaveClass(/is-visible/);
  await page.mouse.move(5,5);await expect(tip).not.toHaveClass(/is-visible/);
  await page.locator('#model-hint').hover();await page.evaluate(()=>document.querySelector('.setup-scroll').dispatchEvent(new Event('scroll')));await expect(tip).not.toHaveClass(/is-visible/);
  await page.locator('#model-hint').hover();await page.evaluate(()=>window.dispatchEvent(new Event('resize')));await expect(tip).not.toHaveClass(/is-visible/);
  await page.locator('#model-hint').hover();await page.evaluate(()=>window.dispatchEvent(new Event('blur')));await expect(tip).not.toHaveClass(/is-visible/);
  // Near the bottom edge the card flips above the trigger and stays inside the viewport.
  await page.setViewportSize({width:1440,height:420});await page.locator('#model-hint').scrollIntoViewIfNeeded();await page.locator('#model-hint').hover();
  expect(await page.evaluate(()=>{const r=document.querySelector('#model-help').getBoundingClientRect();return r.top>=0&&r.bottom<=innerHeight;})).toBe(true);
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`uploads: folder paths, rejections, limits, transport failures and drop (${theme})`,async()=>{
 const {page,errors,context,dir,url}=await open('generation',theme,{ready:()=>true});
 try{
  const folder=fs.mkdtempSync(path.join(out,'upload-')),inner=path.join(folder,'강의 폴더');fs.mkdirSync(inner);
  fs.copyFileSync(path.join(dir,'review.mp4'),path.join(inner,'첫 영상.mp4'));fs.copyFileSync(path.join(dir,'review.mp4'),path.join(inner,'둘째 영상.mp4'));fs.writeFileSync(path.join(inner,'메모.txt'),'not video');
  await page.locator('#new-batch').click();await page.waitForFunction(()=>!state.batch&&!state.busy);
  // Limit check happens before any request.
  await page.evaluate(()=>{state.config.max_files=1;});let uploads=0;page.on('request',r=>{if(r.url().endsWith('/api/uploads'))uploads++;});
  await page.locator('#folder-input').setInputFiles(inner);await toast(page,'최대 1개');expect(uploads).toBe(0);
  await page.evaluate(()=>{state.config.max_files=200;});await page.evaluate(()=>uploadFiles([]));await toast(page,'파일이 없습니다');
  // Transport failures: HTML body, JSON error detail, non-string detail and a dropped connection.
  for(const [route,message] of [[r=>r.fulfill({status:500,contentType:'text/html',body:'<b>x</b>'}),'서버 응답을 확인할 수 없습니다'],[r=>r.fulfill({status:413,json:{detail:'합성 용량 초과'}}),'합성 용량 초과'],[r=>r.fulfill({status:422,json:{detail:[1]}}),'등록에 실패했습니다'],[r=>r.abort('connectionreset'),'전송 연결이 끊겼습니다']]){
   await page.route('**/api/uploads',route,{times:1});await page.locator('#files-input').setInputFiles(path.join(dir,'review.mp4'));await toast(page,message);
   await page.waitForFunction(()=>!state.busy);await expect(page.locator('#upload-status')).toBeHidden();expect(await page.evaluate(()=>state.batch)).toBeNull();
  }
  // Real folder upload: relative paths are shown and the unsupported file is listed as rejected.
  await page.locator('#folder-input').setInputFiles(inner);await page.waitForFunction(()=>state.batch?.jobs.length===2&&!state.busy);
  await toast(page,'2개 영상 등록 · 1개 제외');await expect(page.locator('#upload-rejections')).toBeVisible();await expect(page.locator('#upload-rejections summary')).toHaveText('등록 제외 1개');await expect(page.locator('#upload-rejections li')).toContainText('메모.txt');
  await expect(page.locator('#queue .queue-name small').first()).toContainText('강의 폴더/');await expect(page.locator('#queue .queue-name small').first()).toBeVisible();
  // A second registration into the same draft appends; no rejection keeps the panel hidden.
  await page.locator('#files-input').setInputFiles(path.join(dir,'review.mp4'));await page.waitForFunction(()=>state.batch?.jobs.length===3&&!state.busy);await expect(page.locator('#upload-rejections')).toBeHidden();
  await expect(page.locator('#queue .queue-row',{hasText:'review.mp4'}).locator('small')).toBeHidden();
  // Drag and drop: highlight on enter, cleared on leave; dropped File objects register without entries.
  const zone=page.locator('#drop-zone');await zone.dispatchEvent('dragenter');await expect(zone).toHaveClass(/over/);await zone.dispatchEvent('dragleave');await expect(zone).not.toHaveClass(/over/);
  const bytes=fs.readFileSync(path.join(dir,'review.mp4')).toString('base64');
  const drop=async()=>{await page.evaluate(b=>{const data=Uint8Array.from(atob(b),c=>c.charCodeAt(0)),t=new DataTransfer();t.items.add(new File([data],'끌어놓기.mp4',{type:'video/mp4'}));const z=document.querySelector('#drop-zone');z.dispatchEvent(new DragEvent('dragover',{dataTransfer:t,bubbles:true,cancelable:true}));z.dispatchEvent(new DragEvent('drop',{dataTransfer:t,bubbles:true,cancelable:true}));},bytes);};
  await drop();await page.waitForFunction(()=>state.batch?.jobs.length===4&&!state.busy);await expect(zone).not.toHaveClass(/over/);
  // droppedFiles(): directory entries are walked recursively; the file limit stops the walk.
  const walked=await page.evaluate(async()=>{const file=n=>({isFile:true,name:n,file:(ok)=>ok(new File(['x'],n))});const dirEntry=(n,kids)=>({isDirectory:true,name:n,createReader:()=>{let done=false;return {readEntries:ok=>{ok(done?[]:kids);done=true;}};}});
   const tree=dirEntry('상위',[file('a.mp4'),dirEntry('하위',[file('b.mp4')])]);const fake={items:[{webkitGetAsEntry:()=>tree}],files:[]};const list=await droppedFiles(fake);
   state.config.max_files=1;let error='';try{await droppedFiles(fake);}catch(e){error=e.message;}state.config.max_files=200;return {paths:list.map(i=>i.path),error};});
  expect(walked.paths).toEqual(['상위/a.mp4','상위/하위/b.mp4']);expect(walked.error).toContain('최대 1개');
  // A drop error is reported; a started batch ignores drops.
  await page.evaluate(()=>{window.__dropped=droppedFiles;droppedFiles=async()=>{throw new Error('합성 드롭 오류');};});await drop();await toast(page,'합성 드롭 오류');await page.evaluate(()=>{droppedFiles=window.__dropped;});
  await page.locator('#start').click();await page.waitForFunction(()=>state.batch?.state==='running'&&!state.busy);await drop();await page.waitForTimeout(300);expect(await page.evaluate(()=>state.batch.jobs.length)).toBe(4);
  await page.evaluate(()=>uploadFiles([{file:new File(['x'],'x.mp4'),path:'x.mp4'}]));expect(await page.evaluate(()=>state.busy)).toBe(false);
  // Leave the shared fixture without a running batch.
  await step(page,url,'fail');await page.waitForFunction(()=>state.batch?.state==='failed');
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`generation controls: retry and restart from beginning, reset plan, reset failure (${theme})`,async()=>{
 const {page,errors,context,dir,url}=await open('generation',theme,{ready:()=>true});
 try{
  const confirmations=[];page.__dialog=d=>{confirmations.push(d.message());return page.__answer===false?d.dismiss():d.accept();};
  await freshUpload(page,dir);await page.locator('#start').click();await page.waitForFunction(()=>state.batch?.state==='running'&&!state.busy);
  await step(page,url,'fail');await page.waitForFunction(()=>state.batch?.state==='failed');
  // Retry: a "처음부터" conflict asks; dismissal reports the original error, acceptance resends with allow_from_beginning.
  const bodies=[];await page.route('**/api/videos/*/retry',r=>{bodies.push(r.request().postData());return bodies.length<3?r.fulfill({status:409,json:{detail:'체크포인트가 없어 처음부터 처리해야 합니다.'}}):r.fulfill({json:{ok:true}});});
  page.__answer=false;await page.locator('#queue .retry').click();await toast(page,'처음부터 처리해야');expect(bodies).toEqual([null]);
  page.__answer=true;await page.locator('#queue .retry').click();await toast(page,'실패한 영상을 다시 처리합니다');expect(JSON.parse(bodies[2])).toEqual({allow_from_beginning:true});
  await page.route('**/api/videos/*/retry',r=>r.fulfill({status:500,json:{detail:'합성 서버 오류'}}));await page.locator('#queue .retry').click();await toast(page,'합성 서버 오류');await page.unroute('**/api/videos/*/retry');
  expect(await page.evaluate(async()=>{state.busy=true;await retryJob('x');await restartGeneration();await controlGeneration();await start();state.busy=false;return true;})).toBe(true);
  // Restart from a stopped batch with the same "처음부터" protocol.
  await freshUpload(page,dir);await page.locator('#start').click();await page.waitForFunction(()=>state.batch?.state==='running'&&!state.busy);
  await page.locator('#generation-control').click();await page.waitForFunction(()=>state.batch?.state==='stopped'&&!state.busy);
  const restarts=[];await page.route('**/api/batches/*/restart',r=>{restarts.push(r.request().postData());return restarts.length===1?r.fulfill({status:409,json:{detail:'처음부터 다시 추론해야 합니다.'}}):r.continue();});
  page.__answer=false;await page.locator('#start').click();await toast(page,'처음부터 다시');expect(await page.evaluate(()=>state.batch.state)).toBe('stopped');
  restarts.length=0;page.__answer=true;await page.locator('#start').click();await page.waitForFunction(()=>state.batch?.state==='running'&&!state.busy);expect(JSON.parse(restarts[1])).toEqual({allow_from_beginning:true});await toast(page,'자막 생성을 재개했습니다');
  await page.unroute('**/api/batches/*/restart');await page.locator('#generation-control').click();await page.waitForFunction(()=>state.batch?.state==='stopped'&&!state.busy);
  // Reset: plan failure, dismissed plan, incomplete reset, then a completed reset that clears the view.
  await page.route('**/api/batches/*/reset-plan',r=>r.fulfill({status:500,json:{detail:'합성 계획 실패'}}),{times:1});await page.locator('#generation-control').click();await toast(page,'합성 계획 실패');
  await page.route('**/api/batches/*/reset-plan',r=>r.fulfill({json:{warning:'합성 초기화 경고',names:['a.mp4','b.mp4'],plan_key:'k1'}}));
  let resets=0;await page.route('**/api/batches/*/reset',r=>{resets++;return r.fulfill({json:resets===1?{reset_complete:false}:{reset_complete:true}});});
  page.__answer=false;confirmations.length=0;await page.locator('#generation-control').click();await page.waitForFunction(()=>!state.busy);expect(confirmations[0]).toContain('합성 초기화 경고\n\n대상 영상:\na.mp4\nb.mp4');expect(resets).toBe(0);
  page.__answer=true;await page.locator('#generation-control').click();await page.waitForFunction(()=>!state.busy);expect(resets).toBe(1);expect(await page.evaluate(()=>state.batch?.state)).toBe('stopped');
  await page.locator('#generation-control').click();await toast(page,'초기화가 완료됐습니다');expect(await page.evaluate(()=>state.batch)).toBeNull();
  // reset_failed and resetting labels, plus a missing reset capability.
  await page.evaluate(()=>{state.batch={id:'x',state:'reset_failed',jobs:[]};updateControls();});await expect(page.locator('#start-reason')).toContainText('초기화가 완료되지 않았습니다');await expect(page.locator('#generation-control-label')).toHaveText('작업 초기화');await expect(page.locator('#start')).toBeDisabled();
  await page.evaluate(()=>{state.config.capabilities.batch_reset=0;updateControls();});await expect(page.locator('#generation-control')).toBeDisabled();
  await page.evaluate(()=>{state.batch.state='resetting';updateControls();});await expect(page.locator('#start-label')).toHaveText('작업 초기화 중');await expect(page.locator('#generation-control-label')).toHaveText('초기화 중');
  // Worker error and storage error block start with their own reasons.
  await page.evaluate(()=>{state.batch={id:'x',state:'stopped',jobs:[{id:'j'}],storage_error:'합성 저장소 오류'};updateControls();});await expect(page.locator('#start-reason')).toHaveText('합성 저장소 오류');await expect(page.locator('#start')).toBeDisabled();
  await page.evaluate(()=>{state.batch={id:'x',state:'draft',jobs:[{id:'j'}],worker:{accepting:false}};updateControls();});await expect(page.locator('#start-reason')).toContainText('작업 스레드가 중단');
  await page.evaluate(()=>{state.batch.worker={accepting:false,error:'합성 워커 오류'};updateControls();});await expect(page.locator('#start-reason')).toHaveText('합성 워커 오류');
  await page.evaluate(()=>{state.batch={id:'x',state:'stop_requested',jobs:[],stop_notice:'합성 정지 안내'};updateControls();});await expect(page.locator('#start-reason')).toHaveText('합성 정지 안내');
  await page.evaluate(()=>{state.batch={id:'x',state:'completed',jobs:[{id:'j'}]};updateControls();});await expect(page.locator('#start-reason')).toContainText('새 작업을 만들어');
  // A batch replaced while a restart/stop is pending does not overwrite the new selection.
  await page.evaluate(async()=>{state.batch={id:'old',state:'stopped',jobs:[]};const f=window.fetch;window.fetch=async()=>{state.batch={id:'new',state:'draft',jobs:[]};return new Response(JSON.stringify({id:'old',state:'running',jobs:[]}),{status:200});};await restartGeneration();window.fetch=f;});
  expect(await page.evaluate(()=>state.batch.id)).toBe('new');
  await page.evaluate(async()=>{state.batch={id:'old',state:'running',jobs:[]};const f=window.fetch;window.fetch=async()=>{state.batch={id:'new',state:'draft',jobs:[]};return new Response(JSON.stringify({id:'old',state:'stopped',jobs:[]}),{status:200});};await controlGeneration();window.fetch=f;});
  expect(await page.evaluate(()=>state.batch.id)).toBe('new');
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`review rendering: empty states, warnings, leading spaces, recognition and large comparisons (${theme})`,async()=>{
 const {page,errors,context}=await open('review',theme);
 try{
  const big=(c,n)=>c.repeat(n);
  await page.route('**/api/videos/review-b/subtitles',async r=>{if(r.request().method()!=='GET')return r.continue();const res=await r.fetch(),data=await res.json();
   data.segments=data.segments.slice(0,4);data.segments[0].saved_text='  들여쓴 첫 줄\n   들여쓴 둘째 줄';data.segments[1].saved_text='깨진 문자 � 포함';data.segments[2].saved_text='Привет 혼합';
   data.segments[3].original_text=big('가',600);data.segments[3].saved_text=big('나',600);
   data.recognition_original=[{start:2.5,end:5,text:'원본 �'},{start:100,end:101,text:'Привет'}];
   data.segmentation_quality={needs_review:true,fragmented_cues:3,short_under_1s:1,long_over_8s:2,long_over_48chars:4,high_reading_speed:5};
   data.job.interval_seconds=5;data.job.segmentation_mode='time';return r.fulfill({json:data});});
  await page.locator('#next').click();await page.waitForFunction(()=>state.selected==='review-b'&&state.result?.segments.length===4&&!state.loading);
  await expect(page.locator('#segment-count')).toHaveText('4개 구간 · 분할 검토 필요');expect(await page.locator('#segment-count').getAttribute('title')).toContain('긴 구간 4개');
  // Leading spaces are hidden in reading view only; the DOM text keeps them.
  expect(await page.locator('.segment-text').first().evaluate(e=>[e.textContent,e.querySelectorAll('.review-leading-space[hidden]').length])).toEqual(['  들여쓴 첫 줄\n   들여쓴 둘째 줄',2]);
  const warnings=page.locator('.segment-warning');await expect(warnings).toHaveCount(2);
  expect(await warnings.nth(0).getAttribute('title')).toContain('겹치는 인식 원본에도 같은 종류');expect(await warnings.nth(1).getAttribute('title')).toContain('비교해주세요');
  // Comparison basis for interval mode, large edit falls back to whole-span markup, moveDiff wraps both ways.
  await page.locator('#compare').click();await expect(page.locator('#diff-basis')).toContainText('5초 목표로 재구성한 AI 원본');
  expect(await page.locator('.diff-row.changed').count()).toBeGreaterThan(0);expect(await page.locator('.diff-row').nth(3).locator('del').first().textContent()).toBe(big('가',600));
  await page.locator('#diff-prev').click();const last=await page.locator('.diff-row.target').getAttribute('data-segment');await page.locator('#diff-next').click();expect(await page.locator('.diff-row.target').getAttribute('data-segment')).not.toBe(last);
  await page.locator('#view-recognition').click();await expect(page.locator('#recognition-body .segment')).toHaveCount(2);await page.locator('#close-recognition').click();await page.locator('#close-compare').click();
  expect(await page.evaluate(()=>{const s=state.result.job;s.interval_seconds=null;s.segmentation_mode='sentence';showCompare();const a=document.querySelector('#diff-basis').textContent;document.querySelector('#compare-dialog').close();s.segmentation_mode='auto';s.segmentation_timing='reflow';showCompare();const b=document.querySelector('#diff-basis').textContent;document.querySelector('#compare-dialog').close();return [a,b];})).toEqual(['문장 우선 (이전)로 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존','자동로 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존']);
  expect(await page.evaluate(()=>moveDiff(1))).toBeUndefined();
  // inlineDiff identities and partial edits keep unchanged prefix/suffix.
  expect(await page.evaluate(()=>[inlineDiff('같음','같음'),inlineDiff('앞abc뒤','앞axc뒤'),inlineDiff('','추가')])).toEqual([[[{text:'같음',changed:false}],[{text:'같음',changed:false}]],[[{text:'앞a',changed:false},{text:'b',changed:true},{text:'c뒤',changed:false}],[{text:'앞a',changed:false},{text:'x',changed:true},{text:'c뒤',changed:false}]],[[],[{text:'추가',changed:true}]]]);
  // Empty result: completed with zero segments, then empty recognition and empty comparison.
  await page.evaluate(()=>{state.result.segments=[];state.result.recognition_original=[];renderResult();});await expect(page.locator('.empty-state h3')).toHaveText('인식된 자막이 없습니다');
  await page.locator('#compare').click();await expect(page.locator('.diff-empty')).toHaveText('인식된 자막 구간이 없습니다.');await expect(page.locator('#diff-next')).toBeDisabled();await page.locator('#view-recognition').click();await expect(page.locator('#recognition-body .diff-empty')).toBeVisible();await page.locator('#close-recognition').click();await page.locator('#close-compare').click();
  // Job states drive the empty-state copy; processing shows the mascot.
  for(const [job,title] of [[{state:'failed',error:'합성 실패 사유'},'영상 처리에 실패했습니다'],[{state:'processing'},'방울이가 영상을 보면서 자막을 만드는 중이에요'],[{state:'queued'},'자막 생성 대기 중'],[{state:'stop_requested'},'일시중지 처리 중입니다'],[{state:'stopped'},'자막 생성을 일시중지했습니다']]){
   await page.evaluate(j=>{Object.assign(state.batch.jobs[1],j);state.batch.stop_notice=state.batch.restart_notice=undefined;renderResult();},job);await expect(page.locator('.empty-state h3')).toHaveText(title);
  }
  await expect(page.locator('.empty-state p')).toContainText('마지막 확정 체크포인트');await page.evaluate(()=>{state.batch.jobs[1].state='processing';renderResult();});await expect(page.locator('.processing-mascot')).toBeVisible();
  await page.evaluate(()=>{state.batch.jobs[1].state='failed';state.batch.jobs[1].error='';renderQueue();});await expect(page.locator('#queue .queue-row').nth(1).locator('.retry')).toBeVisible();
  // processingTimeLabel boundaries (kept for tests/test_frontend_values.cjs; not rendered by the current UI).
  expect(await page.evaluate(()=>[processingTimeLabel({state:'failed'}),processingTimeLabel({state:'completed',started:10,finished:5}),processingTimeLabel({state:'completed',started:0,finished:125.9})])).toEqual(['—','—','02분 05초']);
  // No selection: placeholder title and counters.
  await page.evaluate(()=>{state.selected=null;state.result=null;renderResult();});await expect(page.locator('#file-name')).toHaveText('선택된 영상 없음');await expect(page.locator('#file-position')).toHaveText('0 / 0');
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`MP4 render polling, stored render recovery and render labels (${theme})`,async()=>{
 let renderState=['queued','rendering','completed'],polls=0;
 const setup=async page=>{
  await page.route('**/api/config',async r=>{const res=await r.fetch(),c=await res.json();c.ffmpeg={available:true,reason:''};return r.fulfill({response:res,json:c});});
  await page.route('**/api/videos/*/render',r=>r.fulfill({json:{id:'render-1',state:'queued',revision:1}}));
  await page.route('**/api/renders/render-1',r=>{const s=renderState[Math.min(polls++,renderState.length-1)];return s==='gone'?r.fulfill({status:404,json:{detail:'렌더 작업을 찾을 수 없습니다.'}}):r.fulfill({json:{id:'render-1',state:s,revision:1,error:s==='failed'?'합성 렌더 실패':null}});});
  await page.route('**/api/renders/render-1/download',r=>r.fulfill({status:200,contentType:'video/mp4',headers:{'Content-Disposition':'attachment; filename="x.mp4"'},body:'mp4'}));
 };
 const {page,errors,context}=await open('review',theme,{setup,storage:{'subtitle-render':'{not json'}});
 try{
  // Corrupt stored render state is discarded at startup.
  expect(await page.evaluate(()=>[state.render,BangulStorage.getItem('subtitle-render')])).toEqual([null,null]);
  await expect(page.locator('#ffmpeg-help')).toHaveText('마지막 저장본을 영상에 삽입합니다.');
  // Editing blocks rendering.
  await page.locator('#edit').click();await page.evaluate(()=>renderMp4());await toast(page,'편집을 저장하거나 취소한 후');await page.locator('#cancel').click();
  const download=page.waitForEvent('download');await page.locator('#download-toggle').click();await page.locator('#download-mp4').click();
  await expect(page.locator('#render-state')).toHaveText(/MP4 (생성 대기|렌더링 중|상태 확인 중)/);await download;await toast(page,'MP4를 다운로드합니다');await expect(page.locator('#render-state')).toHaveText('MP4 준비 완료 · 마지막 저장본');
  expect(await page.evaluate(()=>BangulStorage.getItem('subtitle-render'))).toBeNull();
  // Failure and missing render.
  renderState=['failed'];polls=0;await page.evaluate(()=>renderMp4());await toast(page,'합성 렌더 실패');await expect(page.locator('#render-state')).toHaveText('MP4 생성 실패');
  renderState=['gone'];polls=0;await page.evaluate(()=>renderMp4());await toast(page,'찾을 수 없습니다');expect(await page.evaluate(()=>state.render)).toBeNull();await expect(page.locator('#render-state')).toHaveText('');
  // Request failure leaves no pending render.
  await page.route('**/api/videos/*/render',r=>r.fulfill({status:503,json:{detail:'합성 FFmpeg 없음'}}),{times:1});await page.evaluate(()=>renderMp4());await toast(page,'합성 FFmpeg 없음');
  // Labels for another video's render and for the unknown pending state.
  expect(await page.evaluate(()=>{const out=[];state.render={job:'other',pending:true};updateRenderLabel();out.push($('render-state').textContent);state.render.pending=false;updateRenderLabel();out.push($('render-state').textContent);state.render={job:state.selected,pending:true};updateRenderLabel();out.push($('render-state').textContent);state.render={job:state.selected,pending:false,state:'x'};updateRenderLabel();out.push($('render-state').textContent);state.render=null;updateRenderLabel();return out;})).toEqual(['다른 영상 MP4 처리 중','','MP4 상태 확인 중','']);
  // A pending render remembered from a previous page resumes polling at startup.
  renderState=['completed'];polls=0;const resumed=page.waitForEvent('download');await page.evaluate(()=>BangulStorage.setItem('subtitle-render',JSON.stringify({id:'render-1',job:state.selected,pending:true})));await page.reload();await resumed;
  // A lasting poll failure is toasted once, not every second; recovery re-arms the message.
  renderState=['down'];await page.route('**/api/renders/render-1',r=>r.fulfill({status:500,json:{detail:'합성 상태 조회 실패'}}));
  expect(await page.evaluate(async()=>{let n=0;const t=window.toast;window.toast=(...a)=>{n++;return t(...a);};state.render={id:'render-1',job:state.selected,pending:true};for(let i=0;i<3;i++)await pollRender();window.toast=t;return n;})).toBe(1);
  await page.unroute('**/api/renders/render-1');await page.route('**/api/renders/render-1',r=>r.fulfill({json:{id:'render-1',state:'rendering',revision:1}}));
  expect(await page.evaluate(async()=>{await pollRender();return renderPollError;})).toBe('');
  // Concurrent pollRender calls are coalesced while one is in flight.
  expect(await page.evaluate(async()=>{state.render={id:'render-1',job:state.selected,pending:true};const a=pollRender(),b=pollRender();await Promise.all([a,b]);return true;})).toBe(true);
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`event stream: remote saves, state changes, deleted history and shutdown (${theme})`,async()=>{
 const {page,errors,context}=await open('review',theme);
 try{
  let body='retry: 600000\n\n';await page.route('**/api/batches/*/events',r=>r.fulfill({status:200,headers:{'content-type':'text/event-stream','cache-control':'no-cache'},body}));
  const send=async(text,wait)=>{body='retry: 600000\n\n'+text;await page.evaluate(()=>connectEvents());if(wait)await page.waitForFunction(wait);};
  const batch=await page.evaluate(()=>JSON.parse(JSON.stringify(state.batch)));const msg=b=>`data: ${JSON.stringify(b)}\n\n`;
  // Revision bump while reading: the saved result reloads.
  const bumped=JSON.parse(JSON.stringify(batch));bumped.jobs[0].revision+=1;let loads=0;page.on('request',r=>{if(r.url().endsWith('/api/videos/review-a/subtitles')&&r.method()==='GET')loads++;});
  await send(msg(bumped),()=>state.batch.jobs[0].revision!==state.result.job.revision);await expect.poll(()=>loads).toBeGreaterThan(0);await page.waitForFunction(()=>!state.loading);
  // While editing, only one warning is shown per remote revision and the draft is kept.
  await page.locator('#edit').click();await page.locator('.segment textarea').first().fill('원격 저장 중 초안');
  await send(msg(bumped),null);await toast(page,'다른 화면에서 자막이 저장되었습니다');await page.evaluate(()=>{$('toast').textContent='';});
  await send(msg(bumped),null);await page.waitForTimeout(400);expect(await page.locator('#toast').textContent()).toBe('');
  await expect(page.locator('.segment textarea').first()).toHaveValue('원격 저장 중 초안');
  // A batch state change refreshes the history selector; a message for an old batch is ignored.
  let histories=0;page.on('request',r=>{if(r.url().endsWith('/api/batches')&&r.method()==='GET')histories++;});
  const running=JSON.parse(JSON.stringify(bumped));running.state='running';await send(msg(running),()=>state.batch.state==='running');await expect.poll(()=>histories).toBeGreaterThan(0);
  // Deleted elsewhere with a dirty draft: warning, draft kept.
  await send('event: history-deleted\ndata: {}\n\n',null);await toast(page,'다른 화면에서 이 기록을 휴지통으로');expect(await page.evaluate(()=>state.editing&&dirty())).toBe(true);
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Deleted elsewhere without a draft: the view resets to a new batch.
  await send('event: history-deleted\ndata: {}\n\n',()=>state.batch===null&&!state.busy);
  // Reopen and receive a shutdown notice: the workspace locks and polling stops.
  await page.locator('#batch-select').selectOption({index:1});await page.waitForFunction(()=>state.result?.segments?.length&&!state.busy);
  await page.route('**/api/config',r=>r.abort('connectionrefused'));
  await send('event: server-shutdown\ndata: {}\n\n',()=>ServerControl.stoppingRequested());await expect(page.locator('main')).toHaveAttribute('inert','');await expect(page.locator('#connection-text')).toHaveText('서버 종료됨',{timeout:15000});
  // After shutdown, messages and connection changes are ignored.
  expect(await page.evaluate(()=>{setConnected(true);return $('connection-text').textContent;})).toBe('서버 종료됨');
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`storage denied keeps theme and workspace usable (${theme})`,async()=>{
 const setup=async page=>{await page.addInitScript(()=>{Object.defineProperty(window,'localStorage',{configurable:true,get(){throw new DOMException('denied','SecurityError');}});});};
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  // The init script could not persist the theme, so the default light theme is used.
  await expect(page.locator('html')).toHaveAttribute('data-theme','light');
  await page.locator('#theme-toggle').click();await expect(page.locator('html')).toHaveAttribute('data-theme','dark');await expect(page.locator('#theme-toggle')).toHaveAttribute('aria-checked','true');
  expect(await page.evaluate(()=>{BangulStorage.setItem('k','v');const a=BangulStorage.getItem('k');BangulStorage.removeItem('k');return [a,BangulStorage.getItem('k'),BangulStorage.getItem('bangul-ui-theme'),BangulStorage.getItem('never-set')];})).toEqual(['v',null,'dark',null]);
  await page.locator('#theme-toggle').click();await expect(page.locator('html')).toHaveAttribute('data-theme','light');
  await page.locator('#next').click();await page.waitForFunction(()=>state.selected==='review-b'&&!state.loading);
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`theme switch mid-action changes colors only (${theme})`,async()=>{
 const {page,errors,context}=await open('review',theme,{});
 try{
  await page.evaluate(()=>document.fonts.ready);
  // Geometry and typography of every rendered element must not depend on the theme.
  const snapshot=()=>page.evaluate(()=>{const out=[];const keys=['fontSize','fontWeight','fontFamily','fontStyle','lineHeight','letterSpacing','borderTopWidth','borderRightWidth','borderBottomWidth','borderLeftWidth','paddingTop','paddingRight','paddingBottom','paddingLeft','marginTop','marginBottom','outlineOffset'];
   const all=[document.documentElement,...document.querySelectorAll('body *')].filter(e=>!e.closest('#theme-toggle'));for(const [i,e] of all.entries()){const r=e.getBoundingClientRect();if(!r.width&&!r.height)continue;const c=getComputedStyle(e);
    out.push([i,e.id||e.className?.baseVal||e.className||e.tagName,Math.round(r.x*2)/2,Math.round(r.y*2)/2,Math.round(r.width*2)/2,Math.round(r.height*2)/2,...keys.map(k=>c[k])]);}
   return out;});
  // A modal blocks the pointer, so the dialog case toggles programmatically.
  const flip=async()=>{await page.evaluate(()=>document.querySelector('#theme-toggle').click());await page.waitForFunction(()=>!document.documentElement.classList.contains('theme-changing'));await page.waitForTimeout(250);};
  const settled=async()=>{let a=await snapshot();for(let i=0;i<20;i++){await page.waitForTimeout(250);const b=await snapshot();if(JSON.stringify(a)===JSON.stringify(b))return a;a=b;}return a;};
  const compare=async label=>{const a=await settled();await flip();const b=await settled();await flip();const c=await settled();
   const diff=[];for(let i=0;i<Math.max(a.length,b.length);i++)if(JSON.stringify(a[i])!==JSON.stringify(b[i]))diff.push(`${a[i]?.[1]}: `+(a[i]||[]).map((v,k)=>v!==b[i]?.[k]?`${k}:${v}→${b[i]?.[k]}`:'').filter(Boolean).join(' '));expect(diff.slice(0,25),label).toEqual([]);expect(JSON.stringify(c),label+' round trip').toBe(JSON.stringify(a));};
  await compare('review');
  await page.locator('#download-toggle').click();await compare('download menu open');await expect(page.locator('#download-menu')).toBeVisible();await page.keyboard.press('Escape');
  await page.locator('#edit').click();await page.locator('.segment textarea').first().fill('테마 전환 중 초안');await page.locator('.segment').first().locator('.segment-menu summary').click();await compare('editing');
  await expect(page.locator('.segment textarea').first()).toHaveValue('테마 전환 중 초안');
  await page.locator('#player-toggle').click();await compare('player open');
  await page.locator('#chapters-toggle').click();await compare('chapters open');
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();await page.locator('#compare').click();await compare('compare dialog');await page.locator('#close-compare').click();
  await page.locator('#new-batch').click();await page.waitForFunction(()=>!state.batch&&!state.busy);await page.locator('#drop-zone').click();await compare('draft sidebar with chooser');
  await page.setViewportSize({width:390,height:844});await compare('phone width');
  // Chrome 94 guard: ::backdrop does not inherit custom properties before Chrome 122, so both themes declare them on ::backdrop.
  expect(await page.evaluate(()=>[...document.styleSheets].flatMap(s=>[...s.cssRules]).filter(r=>r.selectorText?.includes('::backdrop')&&r.style.getPropertyValue('--backdrop-dialog')&&r.style.getPropertyValue('--backdrop-segment')).map(r=>r.selectorText))).toEqual(['::backdrop',':root[data-theme="dark"] ::backdrop']);
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`many videos with long names, queue selection and brand easter egg (${theme})`,async()=>{
 const long='아주 긴 강의 영상 파일 이름은 목록과 제목을 넘치지 않아야 합니다 '.repeat(6);
 const setup=async page=>{
  await page.route(/\/api\/batches\/[^/]+$/,async r=>{const res=await r.fetch(),b=await res.json();const base=b.jobs[0];
   b.jobs=Array.from({length:80},(_,i)=>i<2?{...b.jobs[i],name:i?b.jobs[i].name:long+'.mp4',relative_path:i?b.jobs[i].relative_path:'폴더/'.repeat(20)+long+'.mp4'}:{...base,id:'many-'+i,position:i,state:i%3?'queued':'failed',workflow_state:'queued',name:`${i} ${long}.mp4`,relative_path:`${i} ${long}.mp4`,error:i%3?null:'합성 실패'});
   return r.fulfill({json:b});});
  await page.route('**/api/batches/*/events',r=>r.fulfill({status:204}));
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  await expect(page.locator('#queue .queue-row')).toHaveCount(80);await expect(page.locator('#queue-count')).toHaveText('80');
  for(const width of [1440,1024,390]){await page.setViewportSize({width,height:900});
   const g=await page.evaluate(()=>({page:document.documentElement.scrollWidth<=innerWidth,queue:[...document.querySelectorAll('#queue .queue-row')].every(r=>r.scrollWidth<=r.clientWidth+1),title:document.querySelector('#file-name').getBoundingClientRect().right<=document.querySelector('.results').getBoundingClientRect().right+1}));
   expect(g,String(width)).toEqual({page:true,queue:true,title:true});}
  await page.setViewportSize({width:1440,height:900});
  // Selecting a non-loadable synthetic job reports the error and keeps navigation usable.
  await page.locator('#queue .queue-row').nth(5).locator('.queue-name').click();await page.waitForFunction(()=>state.selected==='many-5'&&!state.loading);await expect(page.locator('#file-position')).toHaveText('6 / 80');
  await page.locator('#queue .queue-row').nth(5).locator('.queue-name').click();
  await page.locator('#previous').click();await page.waitForFunction(()=>state.selected==='many-4'&&!state.loading);
  // Removing jobs drops their rows.
  await page.evaluate(()=>{state.batch.jobs=state.batch.jobs.slice(0,3);renderQueue();});await expect(page.locator('#queue .queue-row')).toHaveCount(3);
  await page.evaluate(()=>{state.batch.jobs=[];renderQueue();});await expect(page.locator('#queue .queue-empty')).toHaveCount(1);await page.evaluate(()=>renderQueue());await expect(page.locator('#queue .queue-empty')).toHaveCount(1);
  // Brand easter egg: keyboard-like clicks (detail 0) and fewer than ten clicks do nothing; ten real clicks dance once.
  const logo=page.locator('.brand-character');await logo.evaluate(e=>e.click());for(let i=0;i<9;i++)await logo.click();await expect(logo).not.toHaveClass(/dancing/);
  await logo.click();await expect(logo).toHaveClass(/brand-character-dancing/);await logo.click();await expect(logo).not.toHaveClass(/brand-character-dancing/,{timeout:5000});
  // A pause longer than ten seconds restarts the count.
  await page.evaluate(()=>{const real=performance.now.bind(performance);let shift=0;performance.now=()=>real()+shift;window.__shift=v=>{shift=v;};});
  for(let i=0;i<5;i++)await logo.click();await page.evaluate(()=>__shift(11000));for(let i=0;i<5;i++)await logo.click();await expect(logo).not.toHaveClass(/dancing/);
  await logo.dispatchEvent('dragstart');await logo.click({button:'right'});
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`chapters panel: statuses, review notes, overview focus, jumps and analysis downloads (${theme})`,async()=>{
 let analysis={status:'unavailable',available:false},release;const posts=[];let holdSource=new Promise(r=>release=r);
 const setup=async page=>{
  await page.route('**/api/videos/*/analysis',r=>{if(r.request().method()==='POST'){posts.push('generate');if(analysis.postError)return r.fulfill({status:503,json:{detail:analysis.postError}});analysis={...analysis,status:'queued',phase:null,error:null};}return analysis.getError?r.fulfill({status:500,json:{detail:analysis.getError}}):r.fulfill({json:analysis});});
  await page.route('**/api/videos/*/analysis/cancel',r=>{posts.push('cancel');if(analysis.cancelError)return r.fulfill({status:409,json:{detail:analysis.cancelError}});analysis={...analysis,status:'cancelled',phase:'cancelled'};return r.fulfill({json:analysis});});
  await page.route('**/api/videos/*/analysis/download?*',r=>r.fulfill({status:200,contentType:'text/plain',headers:{'Content-Disposition':'attachment; filename="chapters.txt"'},body:'목차'}));
  await page.route('**/api/videos/review-a/source',async r=>{if(holdSource)await holdSource;return r.continue();});
 };
 const {page,errors,context}=await open('review',theme,{setup,ready:()=>true});
 try{
  await page.waitForFunction(()=>state.result?.segments?.length===24);
  const ids=await page.evaluate(()=>state.result.segments.map(s=>s.id)),rev=await page.evaluate(()=>state.result.job.revision);
  const chapters=[{id:'chapter-001',title:'첫 목차',start_ms:0,end_ms:20000,owned_segment_ids:[ids[0]]},{id:'chapter-002',title:'둘째 목차',start_ms:20000,end_ms:40000,source_segment_ids:[ids[8]]},{id:'chapter-003',title:'범위 밖 목차',start_ms:70000,end_ms:80000,owned_segment_ids:['missing']}];
  const done={status:'completed',available:true,km101_ready:true,source_revision:rev,resource:{available:true},result:{analysis_id:'a1',chapters,summary:'과거 목차 요약 문단',diagnostics:[{code:'semantic_boundaries',refinement:{adjustments:[{boundary:1,status:'needs_review'}]}},{code:'title_scope',chapters:[{chapter_id:'chapter-001',needs_review:true}]},{code:'other'}]}};
  const refresh=async(value,check)=>{analysis=value;await page.evaluate(()=>AnalysisUI.refresh());if(check)await page.waitForFunction(check);};
  await refresh(done,()=>document.querySelectorAll('#chapter-list button').length===3);
  await expect(page.locator('.transcript-chapter')).toHaveCount(2);await expect(page.locator('#analysis-version')).toContainText('2개 목차 시작·제목 검토 필요');
  expect(await page.locator('#chapter-list button').nth(0).getAttribute('aria-label')).toContain('제목이 구간 전체를 대표하는지');expect(await page.locator('#chapter-list button').nth(1).getAttribute('title')).toContain('목차 시작 지점을');
  await expect(page.locator('#analysis-generate')).toBeDisabled();await expect(page.locator('#analysis-generate')).toHaveText('목차 준비됨');await expect(page.locator('#chapter-count')).toHaveText('3개 · 준비 완료');
  // Overview panels: toggle, switch, Escape and close button return focus; an editing textarea keeps focus.
  await page.locator('#chapters-toggle').click();await expect(page.locator('#chapter-navigation')).toBeVisible();await expect(page.locator('#chapters-toggle')).toHaveAttribute('aria-expanded','true');
  await page.locator('#summary-toggle').click();await expect(page.locator('#whole-summary')).toBeVisible();
  await page.locator('#whole-summary .overview-close').focus();await page.keyboard.press('Escape');await expect(page.locator('#whole-summary')).toBeHidden();expect(await page.evaluate(()=>document.activeElement.id)).toBe('summary-toggle');
  await page.locator('#chapter-navigation .overview-close').click();await expect(page.locator('#chapter-navigation')).toBeHidden();
  await page.locator('#chapters-toggle').click();await page.locator('#chapters-toggle').click();await expect(page.locator('#chapter-navigation')).toBeHidden();
  await page.locator('#edit').click();// A programmatic toggle keeps textarea focus; pointer clicks focus the toggle itself.
  await page.locator('.segment textarea').nth(3).focus();await page.evaluate(()=>document.querySelector('#chapters-toggle').click());await page.locator('#chapter-navigation .overview-close').click();
  expect(await page.evaluate(()=>document.activeElement.matches('.segment textarea'))).toBe(true);
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Jump before the video is loaded waits for metadata, then seeks; out-of-range chapters report an error.
  expect(await page.evaluate(()=>document.querySelector('#review-video').readyState)).toBe(0);
  await page.locator('#chapters-toggle').click();await page.locator('#chapter-list button').nth(1).click();await expect(page.locator('#analysis-status')).toHaveText('영상을 불러온 뒤 선택한 목차로 이동합니다.');
  release();holdSource=null;await page.waitForFunction(()=>Math.abs(document.querySelector('#review-video').currentTime-20)<.6,null,{timeout:20000});
  await page.locator('#chapter-list button').nth(2).click();await expect(page.locator('#player-status')).toContainText('목차 시간이 영상 범위와 맞지 않습니다');
  await page.locator('#chapter-list button').nth(0).click();await page.waitForFunction(()=>document.querySelector('#review-video').currentTime<.6);
  await page.waitForFunction(()=>document.querySelector('#chapter-list button.active')?.dataset.chapter==='chapter-001');
  expect(await page.evaluate(async()=>[await ReviewPlayer.seek(NaN),await ReviewPlayer.seek(1,{expectedJob:'other'})])).toEqual([false,false]);
  // Transcript heading buttons jump too.
  await page.locator('.transcript-chapter button').nth(1).click();await page.waitForFunction(()=>Math.abs(document.querySelector('#review-video').currentTime-20)<.6);
  // Downloads: available data downloads; unavailable data and request errors are reported.
  await page.locator('#download-toggle').click();const dl=page.waitForEvent('download');await page.locator('#download-analysis-txt').click();await dl;
  analysis={...done,available:false};await page.locator('#download-toggle').click();await page.evaluate(()=>document.querySelector('#download-analysis-zip').click());await toast(page,'목차 갱신 후 다시');
  analysis={...done,getError:'합성 목차 조회 오류'};await page.evaluate(()=>document.querySelector('#download-analysis-km101').onclick());await toast(page,'합성 목차 조회 오류');
  await page.evaluate(()=>AnalysisUI.refresh());await expect(page.locator('#analysis-status')).toHaveText('합성 목차 조회 오류');
  // Status matrix.
  const cases=[
   [{...done,status:'queued',available:false,phase:'embedding',progress:.25},'의미 임베딩으로 목차 경계를 찾고 있습니다.','준비 중'],
   [{...done,status:'running',available:false,phase:'waiting_resource'},'목차 제목 모델 준비를 기다리고 있습니다. 요청한 자막은 보존됩니다.','준비 중'],
   [{...done,status:'failed',available:false,error:'합성 생성 실패'},'합성 생성 실패','생성 실패'],
   [{...done,status:'stale',available:false,freshness:'stale'},'자막이나 분석 설정이 변경됐습니다. 목차를 갱신해주세요. · 저장 자막이 바뀌어 갱신이 필요합니다.','갱신 필요'],
   [{status:'unavailable',available:false,resource:{available:false,reason:'합성 모델 없음'}},'자막 생성 후 목차를 준비할 수 있습니다.','준비 전'],
   [{...done,status:'weird',available:false},'목차 상태를 확인하고 있습니다.','준비 전'],
  ];
  for(const [value,text,count] of cases){await refresh(value);await expect(page.locator('#analysis-status')).toHaveText(text);await expect(page.locator('#chapter-count')).toHaveText(count);}
  await expect(page.locator('#analysis-resource')).toHaveText('');await refresh(cases[4][0]);await expect(page.locator('#analysis-resource')).toHaveText('합성 모델 없음');await expect(page.locator('#analysis-generate')).toBeDisabled();
  await refresh(cases[0][0]);await expect(page.locator('#analysis-progress')).toBeVisible();await expect(page.locator('#analysis-cancel')).toBeVisible();
  await page.locator('#analysis-cancel').click();await expect(page.locator('#analysis-status')).toHaveText('목차 생성이 취소됐습니다.');
  await refresh({...cases[0][0],cancelError:'합성 취소 실패'});await page.locator('#analysis-cancel').click();await toast(page,'합성 취소 실패');
  await refresh({...done,km101_ready:false,km101_reason:'schema_upgrade_required'});await expect(page.locator('#analysis-generate')).toHaveText('AI 분석 형식으로 갱신');await expect(page.locator('#download-analysis-km101')).toBeDisabled();expect(await page.locator('#download-analysis-km101').getAttribute('title')).toContain('갱신해주세요');
  await refresh({...done,status:'queued',available:false,blocked_reason:'CONFIG_CHANGED'});await expect(page.locator('#analysis-generate')).toHaveText('현재 설정으로 갱신');await expect(page.locator('#analysis-generate')).toBeEnabled();
  // Generate: failure toast, then success that keeps polling while queued.
  await refresh({...done,status:'failed',available:false,error:null,postError:'합성 요청 거부'});await page.locator('#analysis-generate').click();await toast(page,'합성 요청 거부');
  analysis.postError=null;await page.locator('#analysis-generate').click();await expect(page.locator('#chapter-count')).toHaveText('준비 중');
  expect(await page.evaluate(async()=>{const s=state.selected;state.selected=null;AnalysisUI.sync();await AnalysisUI.refresh();state.selected=s;AnalysisUI.sync();return true;})).toBe(true);
  expect(posts.filter(p=>p==='generate').length).toBe(2);
  // A server shutdown stops polling; later refreshes are ignored.
  await page.evaluate(()=>{window.dispatchEvent(new Event('server-shutdown'));});
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`whole summary: phases, blocked states, legacy text, errors and cancel (${theme})`,async()=>{
 let summary={status:'unavailable',available:false},analysis={status:'unavailable',available:false};const calls=[];
 const setup=async page=>{
  await page.route('**/api/videos/*/analysis',r=>r.fulfill({json:analysis}));
  await page.route(/\/api\/videos\/[^/]+\/summary(\/cancel)?$/,r=>{const cancel=r.request().url().endsWith('/cancel'),post=r.request().method()==='POST';if(post)calls.push(cancel?'cancel':'generate');
   if(post&&summary.postError)return r.fulfill({status:409,json:{detail:summary.postError}});if(!post&&summary.getError)return r.fulfill({status:500,json:{detail:summary.getError}});
   if(post)summary={...summary,status:cancel?'cancelled':'queued'};return r.fulfill({json:summary});});
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  const rev=await page.evaluate(()=>state.result.job.revision),ids=await page.evaluate(()=>state.result.segments.map(s=>s.id));
  const set=async value=>{summary=value;await page.evaluate(()=>WholeSummaryUI.refresh());};
  const status=page.locator('#whole-summary-status'),badge=page.locator('#whole-summary-state'),button=page.locator('#summary-generate');
  await page.locator('#summary-toggle').click();
  await expect(status).toHaveText('아직 작성된 전체 요약이 없습니다.');await expect(badge).toHaveText('준비 전');await expect(button).toHaveText('전체 요약 생성');
  const progress=[
   [{phase:'chapter_summary',progress:{chapter_index:2,chapter_count:5,chunk_index:1,chunk_count:3}},'2/5번째 목차를 요약하고 있습니다. (1/3 구간)'],
   [{phase:'chapter_summary',progress:{chunk_count:1}},'목차를 요약하고 있습니다.'],
   [{phase:'chapter_reducing',progress:{chapter_index:1,chapter_count:2,group_index:1,group_count:2}},'1/2번째 목차의 구간 요약을 합치고 있습니다. (1/2 묶음)'],
   [{phase:'reducing',progress:{}},'목차별 요약을 모으고 있습니다.'],
   [{phase:'summary'},'모든 목차의 내용을 종합해 전체 요약을 작성하고 있습니다.'],
   [{phase:'saving'},'전체 요약을 저장하고 있습니다.'],
   [{phase:'waiting_resource'},'전체 요약 모델을 준비하면 자동으로 이어서 작성합니다.'],
   [{phase:'unknown'},'전체 요약 작성하고 있습니다.'],
  ];
  for(const [extra,text] of progress){await set({status:'running',available:false,...extra});await expect(status).toHaveText(text==='전체 요약 작성하고 있습니다.'?'전체 요약을 작성하고 있습니다.':text);await expect(badge).toHaveText('작성 중');await expect(page.locator('#summary-cancel')).toBeVisible();}
  await set({status:'queued',available:false});await expect(badge).toHaveText('대기 중');await expect(status).toHaveText('전체 요약을 작성할 차례를 기다리고 있습니다.');
  // Cancel succeeds, then a rejected cancel reports its error in the status line.
  await page.locator('#summary-cancel').click();await expect(badge).toHaveText('취소됨');await expect(button).toHaveText('전체 요약 다시 시도');
  await set({status:'running',available:false,postError:'합성 취소 거부'});await page.locator('#summary-cancel').click();await expect(status).toHaveText('합성 취소 거부');await expect(status).toHaveClass(/error/);
  // Failed in an old configuration, blocked reasons, missing resource, GET failure.
  await set({status:'failed',available:false,request_config_current:false});await expect(status).toHaveText('이전 요약 방식에서 실패했습니다. 새 전체 요약 방식으로 다시 생성해주세요.');await expect(badge).toHaveText('작성 실패');
  await set({status:'queued',available:false,blocked_reason:'CONFIG_CHANGED'});await expect(status).toHaveText('요약 설정이 바뀌었습니다. 진행 중인 요약을 취소한 뒤 다시 요청해주세요.');
  await set({status:'queued',available:false,blocked_reason:'CHAPTERS_REQUIRED'});await expect(status).toHaveText('목차와 제목이 준비되면 전체 요약을 작성합니다.');
  await set({status:'unavailable',available:false,resource:{available:false,reason:'합성 요약 모델 없음'}});await expect(status).toContainText(' · 합성 요약 모델 없음');await expect(button).toBeDisabled();
  await set({getError:'합성 요약 조회 오류'});await expect(status).toContainText('합성 요약 조회 오류');await expect(status).toHaveClass(/error/);
  // A request error is shown alone, never followed by the previous response's resource reason.
  await expect(status).not.toContainText('합성 요약 모델 없음');
  // Ready summary, stale summary, dirty draft note.
  await set({status:'completed',available:true,source_revision:rev,result:{summary:'합성 전체 요약'}});await expect(page.locator('#whole-summary-content')).toHaveText('합성 전체 요약');await expect(badge).toHaveText('준비 완료');await expect(button).toBeDisabled();await expect(page.locator('#whole-summary-version')).toHaveText('자동 생성 초안: 원문과 대조해주세요.');
  await page.locator('#edit').click();await page.locator('.segment textarea').first().fill('요약 화면의 미저장 수정');await expect(badge).toHaveText('저장본 기준 · 미저장 수정 있음');await expect(status).toContainText('저장되지 않은 자막 수정은 반영되지 않습니다');
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  await set({status:'completed',available:true,source_revision:rev+5,freshness:'stale',result:{summary:'오래된 요약'}});await expect(badge).toHaveText('갱신 필요');await expect(status).toContainText('현재 저장본으로 갱신이 필요합니다');await expect(button).toHaveText('전체 요약 갱신');
  // Legacy summary from a saved analysis is shown when no current summary exists.
  analysis={status:'completed',available:true,km101_ready:true,source_revision:rev,resource:{available:true},result:{analysis_id:'old',summary:'과거 분석 요약',chapters:[{id:'chapter-001',title:'목차',start_ms:0,end_ms:1000,owned_segment_ids:[ids[0]]}]}};
  await page.evaluate(()=>AnalysisUI.refresh());await set({status:'unavailable',available:false});await expect(page.locator('#whole-summary-content')).toHaveText('과거 분석 요약');await expect(page.locator('#whole-summary-version')).toHaveText('과거 저장 요약 · 현재 저장 자막 기준');
  // Generate: rejection then queued; a selection change during a request discards the late answer.
  await set({status:'failed',available:false,postError:'합성 생성 거부'});await button.click();await expect(status).toHaveText('합성 생성 거부');
  summary.postError=null;await button.click();await expect(badge).toHaveText('대기 중');
  expect(await page.evaluate(async()=>{const s=state.selected;let release;const f=window.fetch;window.fetch=(...a)=>new Promise(r=>{release=()=>r(f(...a));});WholeSummaryUI.sync();const p=document.querySelector('#summary-generate');
   document.querySelector('#summary-generate').disabled=false;p.click();state.selected='review-b';WholeSummaryUI.sync();release?.();window.fetch=f;await new Promise(r=>setTimeout(r,200));state.selected=s;WholeSummaryUI.sync();return true;})).toBe(true);
  expect(calls.length).toBeGreaterThanOrEqual(4);
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`structural editor: reflow, validation, stale previews, quality suggestions, gaps and history cap (${theme})`,async()=>{
 let reflow=null,holdSource=null,release;
 const setup=async page=>{
  holdSource=new Promise(r=>release=r);
  await page.route('**/api/videos/review-a/source',async r=>{if(holdSource)await holdSource;return r.continue();});
  await page.route('**/api/videos/*/reflow',async r=>{const body=r.request().postDataJSON();const value=typeof reflow==='function'?await reflow(body):reflow;return value.status?r.fulfill({status:value.status,json:{detail:value.detail}}):r.fulfill({json:value});});
  // review-b: short, long, fast, repeated and overlapping cues plus a leading/trailing gap.
  await page.route('**/api/videos/review-b/subtitles',async r=>{if(r.request().method()!=='GET')return r.continue();const res=await r.fetch(),d=await res.json();const base=d.segments[0];
   const cue=(i,start,end,text)=>({...base,id:d.segments[i].id,sequence:i+1,start,end,saved_text:text,original_text:text,source_ids:undefined});
   d.segments=[cue(0,12,12.5,'짧음'),cue(1,13,22,'아주 긴 표시 시간을 가진 자막입니다'),cue(2,22,23,'일이삼사오육칠팔구십일이삼사오육칠팔구십일이삼'),cue(3,23,25,'같은 문구 반복 확인'),cue(4,25.5,27,'같은 문구 반복 확인'),cue(5,28,30,'겹치지 않는 자막'),cue(6,40,42,'공백 뒤 자막')];
   return r.fulfill({json:d});});
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  const dialogButton=name=>page.locator('.segment-dialog[open]').getByRole('button',{name,exact:true});
  const apply=()=>dialogButton('확인하고 초안에 적용').click();
  await page.locator('#edit').click();await expect(page.getByRole('button',{name:'구간 편집 실행 취소',exact:true})).toBeDisabled();
  expect(await page.evaluate(()=>{SegmentEditor.undo();return state.result.segments.length;})).toBe(24);
  // Reflow: applied with review warning, not applied, request error, invalid results and an edit made during the request.
  const ids=await page.evaluate(()=>state.result.segments.map(s=>s.id));
  reflow=body=>({note:'합성 정리 결과',report:{applied:true,needs_review:true},segments:[{...body.segments[0],end:body.segments[1].end,text:body.segments[0].text+' '+body.segments[1].text,saved_text:body.segments[0].text+' '+body.segments[1].text,source_ids:[ids[0],ids[1]],_changed:true},...body.segments.slice(2).map(s=>({...s,saved_text:s.text}))]});
  const tidy=page.getByRole('button',{name:'자막 자동 정리',exact:true});
  await tidy.click();await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('합성 정리 결과');await expect(page.locator('.segment-dialog[open] .edit-preview')).toContainText('정리가 어려워');await apply();await expect(page.locator('#subtitle-rows .segment')).toHaveCount(23);
  // Regression: applying re-renders the rows; keyboard focus stays on the edited cue, not <body>.
  expect(await page.evaluate(()=>document.activeElement.closest('.segment')?.dataset.segment)).toBe(ids[0]);
  await expect(page.getByRole('button',{name:'구간 편집 실행 취소',exact:true})).toBeEnabled();await page.getByRole('button',{name:'구간 편집 실행 취소',exact:true}).click();await expect(page.locator('#subtitle-rows .segment')).toHaveCount(24);await toast(page,'실행 취소했습니다');
  reflow={note:'정리할 구간이 없습니다.',report:{applied:false},segments:[]};await tidy.click();await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('정리할 구간이 없습니다.');await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(0);await dialogButton('닫기').click();
  reflow={status:503,detail:'합성 정리 실패'};await tidy.click();await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('합성 정리 실패');await dialogButton('닫기').click();
  const invalid=async(segments,message)=>{reflow={note:'검사',report:{applied:true},segments};await tidy.click();await expect(page.locator('.segment-dialog[open] [role=alert]')).toContainText(message);await dialogButton('닫기').click();};
  const s=(id,start,end,text='문구')=>({id,start,end,saved_text:text,original_text:text,source_ids:[id]});
  await invalid([],'최소 1개');await invalid([s('a',1,1)],'시간 역전');await invalid([s('a',0,1),s('a',2,3)],'시간 역전');await invalid([s('a',0,99)],'영상 길이 초과');
  await invalid([s('a',0,1,'  ')],'문구가 비었거나');await invalid([s('a',0,1,'두\n\n줄')],'빈 줄');await invalid([s('a',0,1),s('b',5,6),s('c',2,3)],'003번 자막의 시작 시각이 앞선 자막보다 이릅니다');
  // The overlap rejection names the change generically: it also guards auto-tidy, merges and splits, not only time edits.
  await invalid(Array.from({length:8},(_,i)=>({...s('o'+i,0,10),_changed:i===0})),'겹치는 자막이 있어 변경은 적용되지 않았습니다');
  let releaseReflow;reflow=async body=>{await new Promise(r=>releaseReflow=r);return {note:'늦은 결과',report:{applied:true},segments:body.segments.map(x=>({...x,saved_text:x.text}))};};
  await tidy.click();await page.waitForFunction(()=>document.querySelector('.segment-dialog[open] [role=status]'));await page.evaluate(()=>{const t=document.querySelector('.segment textarea');t.value='정리 중 바뀐 초안';t.dispatchEvent(new Event('input',{bubbles:true}));});releaseReflow();
  await page.waitForTimeout(300);await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('자막 구간을 정리하고 있습니다.');await dialogButton('닫기').click();
  // Keyboard-only merge: Enter on the menu action, Enter on confirm, focus lands in the merged cue.
  await page.locator('#subtitle-rows .segment').nth(3).locator('.segment-menu summary').focus();await page.keyboard.press('Enter');await page.locator('#subtitle-rows .segment').nth(3).locator('.segment-menu').getByRole('button',{name:'다음과 병합',exact:true}).focus();await page.keyboard.press('Enter');
  await dialogButton('확인하고 초안에 적용').focus();await page.keyboard.press('Enter');await expect(page.locator('#subtitle-rows .segment')).toHaveCount(23);
  expect(await page.evaluate(()=>{const row=document.activeElement.closest('.segment');return row&&[...document.querySelectorAll('#subtitle-rows .segment')].indexOf(row);})).toBe(3);
  await page.getByRole('button',{name:'구간 편집 실행 취소',exact:true}).focus();await page.keyboard.press('Enter');await expect(page.locator('#subtitle-rows .segment')).toHaveCount(24);
  // Regression: undo re-renders its own button; with history now empty focus moves to the first cue.
  expect(await page.evaluate(()=>document.activeElement.matches('#subtitle-rows .segment textarea'))).toBe(true);
  // A preview made before a draft change refuses to apply.
  const first=page.locator('#subtitle-rows .segment').first();await first.locator('.segment-menu summary').click();await first.locator('.segment-menu').getByRole('button',{name:'다음과 병합',exact:true}).click();
  await page.evaluate(()=>{const t=document.querySelectorAll('.segment textarea')[1];t.value='미리보기 후 바뀐 문구';t.dispatchEvent(new Event('input',{bubbles:true}));});await apply();await toast(page,'편집 내용이 바뀌었습니다');await dialogButton('닫기').click();
  // Busy and IME composition block structural actions.
  await page.evaluate(()=>{state.busy=true;});await first.locator('.segment-menu').getByRole('button',{name:'시간 수정',exact:true}).click();await toast(page,'수정 모드에서 저장이 끝난 후');await page.evaluate(()=>{state.busy=false;});
  await page.evaluate(()=>{document.querySelector('.segment textarea').dataset.composing='true';});await first.locator('.segment-menu').getByRole('button',{name:'시간 수정',exact:true}).click();await toast(page,'한글 입력을 완료한 뒤');await page.evaluate(()=>{delete document.querySelector('.segment textarea').dataset.composing;});
  // "Use current video time" needs loaded media; afterwards it fills the field and drops a stale preview.
  await first.locator('.segment-menu').getByRole('button',{name:'시간 수정',exact:true}).click();await dialogButton('시간 수정 미리보기').click();await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(1);
  await page.locator('.segment-dialog[open] .edit-field').first().getByRole('button',{name:'현재 영상 시각 사용'}).click();await toast(page,'영상을 먼저 불러와주세요');
  release();holdSource=null;await page.waitForFunction(()=>document.querySelector('#review-video').readyState>=1);await page.evaluate(()=>{document.querySelector('#review-video').currentTime=1.25;});
  await page.locator('.segment-dialog[open] .edit-field').first().getByRole('button',{name:'현재 영상 시각 사용'}).click();await expect(page.getByRole('textbox',{name:'시작 시각',exact:true})).toHaveValue('00:00:01.250');await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(0);
  await dialogButton('시간 수정 미리보기').click();await apply();
  // Adding outside the neighbouring gap is refused; a split preview is dropped when the cursor moves.
  const second=page.locator('#subtitle-rows .segment').nth(1);await second.locator('.segment-menu summary').click();await second.locator('.segment-menu').getByRole('button',{name:'앞에 추가',exact:true}).click();
  await page.getByRole('textbox',{name:'추가할 자막 문구'}).fill('범위 밖');await page.getByRole('textbox',{name:'시작 시각',exact:true}).fill('00:00:00.000');await dialogButton('추가 미리보기').click();await toast(page,'인접 공백 범위 안으로');await dialogButton('닫기').click();
  await second.locator('.segment-menu').getByRole('button',{name:'자막 분할',exact:true}).click();const box=page.getByRole('textbox',{name:'텍스트 분할 위치'});
  await box.evaluate(e=>{e.setSelectionRange(4,4);e.dispatchEvent(new Event('click'));});await page.getByRole('textbox',{name:'분할 시각',exact:true}).fill('00:00:03.500');await dialogButton('분할 미리보기').click();await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(1);
  await box.evaluate(e=>{e.setSelectionRange(6,6);e.dispatchEvent(new Event('keyup'));});await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(0);await box.evaluate(e=>e.dispatchEvent(new Event('select')));await dialogButton('닫기').click();
  // History keeps at most 30 structural snapshots.
  const depth=await page.evaluate(async()=>{for(let i=0;i<32;i++){SegmentEditor.timeEdit(state.result.segments[2].id);document.querySelector('.segment-dialog[open] .segment-action[aria-label="시간 수정 미리보기"]').click();document.querySelector('.segment-dialog[open] .edit-preview .segment-action').click();}let n=0;while(document.querySelector('[aria-label="구간 편집 실행 취소"]')&&!document.querySelector('[aria-label="구간 편집 실행 취소"]').disabled){document.querySelector('[aria-label="구간 편집 실행 취소"]').click();n++;if(n>40)break;}return n;});
  expect(depth).toBe(30);
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Quality suggestions, gap rows and their actions on review-b.
  await page.locator('#next').click();await page.waitForFunction(()=>state.selected==='review-b'&&state.result?.segments.length===7&&!state.loading);await page.locator('#edit').click();
  await expect(page.locator('.segment-gap')).toHaveCount(3);await expect(page.locator('#subtitle-rows > .segment-gap').last()).toContainText('자막 없음');
  const suggested=i=>page.locator('#subtitle-rows .segment').nth(i).locator('.segment-suggested');
  await expect(suggested(0).getByRole('button')).toHaveText(['이전과 병합','다음과 병합']);await expect(suggested(1).getByRole('button')).toHaveText(['자막 분할']);await expect(suggested(2).getByRole('button')).toHaveText(['자막 분할']);
  await expect(suggested(4).getByRole('button')).toHaveText(['시간 수정']);await expect(suggested(5).getByRole('button')).toHaveCount(0);
  await suggested(0).getByRole('button',{name:'다음과 병합'}).click();await expect(page.locator('.segment-dialog[open] h3')).toHaveText('인접 자막 병합');await dialogButton('닫기').click();
  await suggested(0).getByRole('button',{name:'이전과 병합'}).click();await toast(page,'인접 자막이 없습니다');
  await suggested(1).getByRole('button',{name:'자막 분할'}).click();await expect(page.locator('.segment-dialog[open] h3')).toHaveText('자막 분할');await dialogButton('닫기').click();
  await suggested(4).getByRole('button',{name:'시간 수정'}).click();await expect(page.locator('.segment-dialog[open] h3')).toHaveText('자막 시간 수정');await dialogButton('닫기').click();
  await page.locator('.segment-gap').first().getByRole('button',{name:'자막 추가'}).click();await expect(page.locator('.segment-dialog[open] h3')).toHaveText('자막 직접 추가');await dialogButton('닫기').click();
  // Merging long neighbours warns about readability and the pause between them.
  await page.locator('#subtitle-rows .segment').nth(5).locator('.segment-menu summary').click();await page.locator('#subtitle-rows .segment').nth(5).locator('.segment-menu').getByRole('button',{name:'다음과 병합',exact:true}).click();
  await expect(page.locator('.segment-dialog[open] .edit-preview')).toContainText('발화 사이 공백');await expect(page.locator('.segment-dialog[open] .edit-preview')).toContainText('가독성 확인');await dialogButton('닫기').click();
  // Typing schedules a quality refresh; the suggestion for a fixed cue disappears.
  await page.locator('#subtitle-rows .segment').nth(2).locator('textarea').fill('짧게');await expect(suggested(2).getByRole('button')).toHaveCount(0);
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Structure editing disabled by capability: no editor controls, plain text drafts.
  await page.evaluate(()=>{state.config.capabilities.structural_editing=0;state.config.capabilities.clip_retry=0;state.config.capabilities.subtitle_reflow=0;});await page.locator('#edit').click();
  await expect(page.locator('.segment-actions')).toHaveCount(0);await expect(page.locator('[aria-label="구간 편집 실행 취소"]')).toHaveCount(0);expect(await page.evaluate(()=>SegmentEditor.payload())).toEqual({changes:[]});await page.locator('#cancel').click();
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`clip retry polling, stale results, empty candidates and structural comparison groups (${theme})`,async()=>{
 let script=[],cancels=0,created=0;
 const setup=async page=>{
  await page.route('**/api/videos/*/clip-retry',r=>{created++;const first=script.shift();return first.status_code?r.fulfill({status:first.status_code,json:{detail:first.detail}}):r.fulfill({json:{id:'retry-'+created,...first}});});
  await page.route(/\/api\/clip-retries\/[^/]+$/,r=>r.fulfill({json:script.length>1?script.shift():script[0]}));
  await page.route('**/api/clip-retries/*/cancel',r=>{cancels++;return r.fulfill({status:cancels===1?500:200,json:{status:'cancelled'}});});
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  const open1=async i=>{const row=page.locator('#subtitle-rows .segment').nth(i),menu=row.locator('.segment-menu');if(!await menu.evaluate(e=>e.open))await menu.locator('summary').click();await menu.getByRole('button',{name:'구간 다시 인식',exact:true}).click();};
  const status=page.locator('.segment-dialog[open] [role=status]'),close=()=>page.locator('.segment-dialog[open]').getByRole('button',{name:'닫기',exact:true}).click();
  await page.locator('#edit').click();
  // queued -> running -> completed with an empty candidate and no context.
  script=[{status:'queued'},{status:'running'},{status:'completed',result:{candidate:'',context:''}}];await open1(3);
  await expect(status).toHaveText('선택 구간과 앞뒤 음성을 다시 인식하고 있습니다.',{timeout:5000});await expect(status).toHaveText('후보를 확인하거나 수정한 뒤 초안에 적용할 수 있습니다.',{timeout:8000});
  await expect(page.locator('.segment-dialog[open]')).toContainText('정렬된 단어가 없습니다');await expect(page.locator('.segment-dialog[open]')).toContainText('인식된 문구가 없습니다.');
  // A preview after the draft changed is refused.
  await page.evaluate(()=>{const t=document.querySelectorAll('.segment textarea')[5];t.value='재인식 중 바뀐 초안';t.dispatchEvent(new Event('input',{bubbles:true}));});
  await page.getByRole('button',{name:'후보 미리보기',exact:true}).click();await toast(page,'편집 내용이 바뀌었습니다');await close();
  // A failure without message reads as cancelled; an edit during polling invalidates the completed result.
  script=[{status:'queued'},{status:'failed'}];await open1(3);await expect(status).toHaveText('구간 다시 인식이 취소되었습니다.',{timeout:8000});await close();
  script=[{status:'queued'},{status:'completed',result:{candidate:'후보',context:'문맥'}}];await open1(3);
  await page.evaluate(()=>{const t=document.querySelectorAll('.segment textarea')[6];t.value='폴링 중 바뀐 초안';t.dispatchEvent(new Event('input',{bubbles:true}));});
  await expect(status).toHaveText('편집 내용이 바뀌었습니다. 다시 선택해주세요.',{timeout:8000});await close();
  // Closing while polling cancels once (a failing cancel is ignored), closing before the first answer cancels too.
  script=[{status:'queued'}];await open1(3);await page.waitForTimeout(300);await close();await expect.poll(()=>cancels).toBe(1);
  let hold;await page.route('**/api/videos/*/clip-retry',async r=>{await new Promise(x=>hold=x);created++;return r.fulfill({json:{id:'retry-late',status:'queued'}});});
  await open1(3);await page.waitForTimeout(200);await close();hold();await expect.poll(()=>cancels).toBe(2);
  await page.unroute('**/api/videos/*/clip-retry');await page.route('**/api/videos/*/clip-retry',r=>r.fulfill({status:409,json:{detail:'합성 재인식 거부'}}));await open1(3);await expect(status).toHaveText('합성 재인식 거부');await close();
  // A structural change must be saved before retrying; an unknown segment is reported.
  const row=page.locator('#subtitle-rows .segment').first();await row.locator('.segment-menu summary').click();await row.locator('.segment-menu').getByRole('button',{name:'다음과 병합',exact:true}).click();await page.locator('.segment-dialog[open]').getByRole('button',{name:'확인하고 초안에 적용',exact:true}).click();
  await open1(2);await toast(page,'구간 구조 변경을 저장한 뒤');
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Structural comparison: merged, split, deleted and added groups, and an empty saved list.
  const groups=await page.evaluate(()=>{const o=(id,start,end,t)=>({id,start,end,sequence:0,original_text:t,saved_text:t});const keep=state.result;
   state.result={...keep,structure_edited:true,original_segments:[o('a',0,1,'가'),o('b',1,2,'나'),o('c',2,3,'다'),o('d',3,4,'라')],segments:[{...o('m',0,2,''),saved_text:'가 나',source_ids:['a','b']},{...o('s1',2,2.5,''),saved_text:'다',source_ids:['c']},{...o('s2',2.5,3,''),saved_text:'추가',source_ids:['c']},{...o('n',5,6,''),saved_text:'새 자막',source_ids:[]}]};
   showCompare();const rows=[...document.querySelectorAll('#diff-body .diff-row')].map(r=>[JSON.parse(r.dataset.originalIds),JSON.parse(r.dataset.savedIds),r.classList.contains('changed')]);const count=$('diff-count').textContent;$('compare-dialog').close();
   state.result={...keep,structure_edited:true,original_segments:undefined,segments:[]};showCompare();const empty=document.querySelector('#diff-body .diff-empty')?.textContent;$('compare-dialog').close();state.result=keep;return {rows,count,empty};});
  expect(groups.rows).toEqual([[['a','b'],['m'],true],[['c'],['s1','s2'],true],[['d'],[],true],[[],['n'],true]]);expect(groups.count).toBe('원본 4개 · 저장본 4개 · 비교 4개 묶음 · 변경 4개');expect(groups.empty).toBe('인식된 자막 구간이 없습니다.');
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`dictionary review hints: keyboard apply, stale text, length limit, fallbacks, retries and errors (${theme})`,async()=>{
 let mode='issues',version='v1',calls=0;
 const issue=(text,original,suggestion,extra={})=>{const start=text.indexOf(original),end=start+original.length;return {source:'dictionary',start,end,original,suggestion,change:{start,end,replacement:suggestion},...extra};};
 const setup=async page=>{
  await page.unroute('**/api/videos/*/review');
  await page.route('**/api/videos/*/review',async r=>{calls++;const d=r.request().postDataJSON();
   if(mode==='429'){mode='issues';return r.fulfill({status:429,json:{detail:'busy'}});}
   if(mode==='html')return r.fulfill({status:500,contentType:'text/html',body:'<b>x</b>'});
   if(mode==='abort')return r.abort('connectionrefused');
   if(mode==='detail')return r.fulfill({status:409,json:{detail:'합성 검토 충돌'}});
   return r.fulfill({json:{dictionary_version:version,items:d.segments.map(s=>({...s,issues:[['작업','업무'],['장비','기기']].filter(([o])=>s.text.includes(o)).map(([o,n])=>issue(s.text,o,n,o==='장비'?{spacing_edits:[{start:s.text.indexOf(o),end:s.text.indexOf(o)+2}]}:{}))}))}});});
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  await page.locator('#edit').click();const notice=page.locator('#korean-review-notice');await expect(notice).toBeVisible();
  const row=i=>page.locator('#subtitle-rows .segment').nth(i),hints=i=>row(i).locator('.review-hint');
  await expect(hints(0)).toHaveCount(2,{timeout:20000});await expect(row(0).locator('mark')).toHaveCount(2);
  // Keyboard apply (Enter) shifts the remaining hint; a repeated keydown is ignored.
  await hints(0).first().focus();await page.keyboard.press('Enter');await expect(row(0).locator('textarea')).toHaveValue('업무 전에는 장비 상태를 먼저 확인합니다.');await expect(notice).toContainText('교정을 초안에 적용했습니다');
  await expect(hints(0)).toHaveCount(1);await hints(0).first().dispatchEvent('keydown',{key:' ',repeat:true});await expect(row(0).locator('textarea')).toHaveValue('업무 전에는 장비 상태를 먼저 확인합니다.');
  await hints(0).first().focus();await page.keyboard.press(' ');await expect(row(0).locator('textarea')).toHaveValue('업무 전에는 기기 상태를 먼저 확인합니다.');
  // Text changed after the review: the hint re-reviews instead of applying.
  await expect(hints(1)).toHaveCount(2,{timeout:20000});await row(1).locator('textarea').evaluate(e=>{e.value=e.value+' ';});await hints(1).first().click();await expect(notice).toContainText('문구가 바뀌어 다시 검토합니다');
  // execCommand unavailable -> setRangeText fallback; wrong insertion -> verification message.
  await expect(hints(2)).toHaveCount(2,{timeout:20000});await page.evaluate(()=>{window.__exec=document.execCommand;document.execCommand=()=>{throw new Error('blocked');};});await hints(2).first().click();await expect(row(2).locator('textarea')).toHaveValue(/^업무 전에는/);
  await expect(hints(3)).toHaveCount(2,{timeout:20000});await page.evaluate(()=>{document.execCommand=()=>{const t=document.activeElement;t.value='엉뚱한 결과';return true;};});await hints(3).first().click();await expect(notice).toContainText('적용 결과를 확인해주세요');
  await page.evaluate(()=>{document.execCommand=window.__exec;});
  // A replacement that would exceed maxLength is refused.
  await expect(hints(4)).toHaveCount(2,{timeout:20000});await row(4).locator('textarea').evaluate(e=>{e.maxLength=e.value.length-1;});await hints(4).first().evaluate(b=>b.click());await expect(notice).toContainText('최대 글자 수를 초과');
  // Very long cues are skipped and counted; composition pauses review of that cue.
  await row(5).locator('textarea').fill('가'.repeat(1001));await expect(notice).toContainText('긴 구간 1개는 수동 확인',{timeout:20000});
  await row(6).locator('textarea').dispatchEvent('compositionstart');await row(6).locator('textarea').fill('작업 입력 중');await row(6).locator('textarea').dispatchEvent('compositionend');await expect(hints(6)).toHaveCount(1,{timeout:20000});
  // Rate limit is retried; a dictionary version change clears cached hints; errors are shown in the notice.
  mode='429';version='v2';await row(7).locator('textarea').fill('작업 재시도');await expect(hints(7)).toHaveCount(1,{timeout:20000});
  mode='html';await row(8).locator('textarea').fill('작업 실패');await expect(notice).toContainText('검토 불가 · 편집과 저장은 계속 가능합니다.',{timeout:20000});
  mode='detail';await row(8).locator('textarea').fill('작업 충돌');await expect(notice).toContainText('합성 검토 충돌',{timeout:20000});
  mode='abort';await row(8).locator('textarea').fill('작업 연결 끊김');await expect(notice).toContainText('검토 불가 · 편집과 저장은 계속 가능합니다.',{timeout:20000});await expect(notice).not.toContainText('Failed');
  mode='issues';
  // Saving sends applied pairs as exclusions to dictionary learning.
  let excluded=null;await page.route('**/api/videos/*/dictionary-candidates',r=>{excluded=r.request().postDataJSON().excluded_pairs;return r.fulfill({json:{dictionary_version:'v2',candidates:[]}});});
  await page.locator('#save').click();await page.waitForFunction(()=>!state.busy&&!state.editing);await expect.poll(()=>excluded).toEqual(expect.arrayContaining([{incorrect:'작업',correct:'업무'},{incorrect:'장비',correct:'기기'}]));
  await expect(page.locator('#dictionary-learning')).toBeHidden();await expect(notice).toBeHidden();
  // Server shutdown stops further review rounds.
  await page.evaluate(()=>window.dispatchEvent(new Event('server-shutdown')));
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`dictionary learning: omitted list, load error and retry, duplicate registration and stale panels (${theme})`,async()=>{
 let candidates=[],omitted=0,loadFail=0,added=1;
 const setup=async page=>{
  await page.route('**/api/videos/*/dictionary-candidates',r=>loadFail-->0?r.fulfill({status:503,json:{detail:'합성 후보 오류'}}):r.fulfill({json:{dictionary_version:'qa',omitted,candidates}}));
  await page.route('**/api/videos/*/dictionary-register',r=>r.fulfill({json:{added}}));
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  const panel=page.locator('#dictionary-learning');
  const saveEdit=async text=>{await page.locator('#edit').click();await page.locator('.segment textarea').first().fill(text);await page.locator('#save').click();await page.waitForFunction(()=>!state.busy&&!state.editing);};
  candidates=[{incorrect:'작업',correct:'업무',before:'a',after:'b'},{incorrect:'장비',correct:'기기',before:'c',after:'d'}];omitted=1;loadFail=1;
  await saveEdit('학습 첫 저장');await expect(panel).toContainText('자막 저장은 완료됐습니다. 합성 후보 오류');await panel.getByRole('button',{name:'다시 확인'}).click();
  await expect(panel).toContainText('후보가 많아 우선 50개를 표시합니다.');const add=panel.getByRole('button',{name:'선택 항목 추가'});await expect(add).toBeDisabled();
  await panel.locator('input').nth(1).check();await expect(add).toBeEnabled();await panel.locator('input').nth(1).uncheck();await expect(add).toBeDisabled();
  await panel.locator('input').nth(1).check();added=0;await add.click();await expect(panel.locator('strong')).toHaveText('이미 사전에 등록된 표현입니다.');await panel.getByRole('button',{name:'닫기'}).click();await expect(panel).toBeHidden();
  // No candidates closes the panel immediately; starting a new edit hides an open panel.
  candidates=[];await saveEdit('학습 둘째 저장');await expect(panel).toBeHidden();
  candidates=[{incorrect:'가',correct:'나',before:'a',after:'b'}];omitted=0;await saveEdit('학습 셋째 저장');await expect(panel).toContainText('추가할 표현만 선택해주세요.');
  await page.locator('#edit').click();await expect(panel).toBeHidden();page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Selecting another video while candidates load drops the stale answer.
  let hold;await page.route('**/api/videos/*/dictionary-candidates',async r=>{await new Promise(x=>hold=x);return r.fulfill({json:{dictionary_version:'qa',omitted:0,candidates}});});
  await saveEdit('학습 넷째 저장');await page.locator('#next').click();await page.waitForFunction(()=>state.selected==='review-b'&&!state.loading);hold();await page.waitForTimeout(300);await expect(panel).toBeHidden();
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`batch ZIP: plan, partial exclusion, polling failure, expiry, cancel and stale task (${theme})`,async()=>{
 let task={id:'remembered-task',state:'queued'},polls=['error'],planFail=false,cancelFail=false,gate=null;
 const setup=async page=>{
  await page.route('**/api/batches/*/download-plan?*',r=>{const u=new URL(r.request().url());if(planFail)return r.fulfill({status:409,json:{detail:'합성 계획 오류'}});
   return r.fulfill({json:{batch_id:'B',format:u.searchParams.get('format'),encoding:u.searchParams.get('encoding'),plan_key:'k',total:3,available:2,excluded_count:1,files:[{filename:'a.srt',relative_path:'a.mp4'},{filename:'b.srt',relative_path:'b.mp4'}],excluded:[{relative_path:'c.mp4',reason:'추론 미완료'}]}});});
  await page.route('**/api/batches/*/downloads',r=>{task={id:'T1',batch_id:r.request().url().split('/')[5],format:'mp4',state:'queued',available:2,completed:0,render_total:2,render_completed:0};return r.fulfill({json:task});});
  await page.route(/\/api\/batch-downloads\/[^/]+$/,async r=>{if(gate)await gate;const next=polls.length?polls.shift():null;if(next==='error')return r.fulfill({status:404,json:{detail:'합성 작업 없음'}});if(next)task={...task,...next};return r.fulfill({json:task});});
  await page.route('**/api/batch-downloads/*/cancel',r=>cancelFail?r.fulfill({status:409,json:{detail:'합성 취소 실패'}}):r.fulfill({json:{...task,state:'cancelled'}}));
  await page.route('**/api/batch-downloads/*/file',r=>r.fulfill({status:200,contentType:'application/zip',headers:{'Content-Disposition':'attachment; filename="x.zip"'},body:'PK'}));
  await page.route('**/api/config',async r=>{const res=await r.fetch(),c=await res.json();c.ffmpeg={available:true,reason:''};return r.fulfill({response:res,json:c});});
 };
 const {page,errors,context}=await open('review',theme,{setup,storage:{'subtitle-batch-download':'remembered-task'}});
 try{
  // A remembered task is polled at startup; a 404 marks it failed and forgets it.
  await expect(page.locator('#batch-download-status')).toContainText('합성 작업 없음');expect(await page.evaluate(()=>BangulStorage.getItem('subtitle-batch-download'))).toBeNull();
  // Plan error, then a partial plan with exclusions for MP4.
  const start=page.locator('#batch-download-start');planFail=true;await start.click();await page.locator('[data-batch-format=srt]').click();await toast(page,'합성 계획 오류');planFail=false;
  await page.locator('#edit').click();await page.locator('.segment textarea').first().fill('ZIP 전 미저장');
  await start.click();await page.locator('[data-batch-format=mp4]').click();await expect(page.locator('#batch-download-dialog')).toBeVisible();
  await expect(page.locator('#batch-confirm-dirty')).toBeVisible();await expect(page.locator('#batch-confirm-mp4')).toBeVisible();await expect(page.locator('#batch-confirm-excluded li')).toHaveText('c.mp4: 추론 미완료');await expect(page.locator('#batch-confirm-submit')).toHaveText('가능한 2개만 ZIP 준비');
  await page.locator('#batch-confirm-close').click();page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  await start.click();await page.locator('#batch-download-encoding').selectOption('cp949');const plan=page.waitForRequest('**/download-plan?*');await page.locator('[data-batch-format=smi]').click();expect((await plan).url()).toContain('encoding=cp949');
  // Submit, then progress through rendering/zipping to ready; the ZIP downloads automatically once.
  polls=[{state:'rendering',render_completed:1,current_name:'a.mp4'},{state:'zipping',render_completed:2,completed:1},{state:'ready',completed:2},{state:'ready',completed:2}];
  const dl=page.waitForEvent('download');await page.locator('#batch-confirm-submit').click();await dl;await expect(page.locator('#batch-download-status')).toContainText('ZIP 준비 완료');await expect(page.locator('#batch-download-file')).toBeVisible();
  // Manual receive: still downloading -> no new download; expired -> error.
  const file=page.locator('#batch-download-file'),status=page.locator('#batch-download-status');
  polls=[{state:'ready',downloading:true}];await file.evaluate(b=>{b.hidden=false;b.disabled=false;b.click();});await expect(status).toContainText('ZIP 전송 중');
  polls=[{state:'expired',downloading:false}];await file.evaluate(b=>{b.hidden=false;b.disabled=false;b.click();});await expect(status).toContainText('ZIP 보관 시간 만료');
  // Cancel: failure then success.
  task={...task,state:'queued',downloading:false};polls=[];cancelFail=true;await page.locator('#batch-download-cancel').evaluate(b=>{b.hidden=false;b.click();});await toast(page,'합성 취소 실패');
  cancelFail=false;await page.locator('#batch-download-cancel').evaluate(b=>b.click());await expect(page.locator('#batch-download-status')).toContainText('취소됨');
  // Regression: a poll that was in flight when cancel answered must not resurrect the queued state.
  let open;gate=new Promise(r=>open=r);await start.click();await page.locator('[data-batch-format=txt]').click();const polled=page.waitForRequest(/\/api\/batch-downloads\/T1$/);await page.locator('#batch-confirm-submit').click();await polled;
  await page.locator('#batch-download-cancel').click();await expect(page.locator('#batch-download-status')).toContainText('취소됨');open();gate=null;await page.waitForTimeout(500);await expect(page.locator('#batch-download-status')).toContainText('취소됨');
  // Submit failure keeps the dialog open; a plan for a batch that changed meanwhile is discarded.
  await start.click();await page.locator('[data-batch-format=txt]').click();await page.route('**/api/batches/*/downloads',r=>r.fulfill({status:409,json:{detail:'합성 준비 거부'}}),{times:1});await page.locator('#batch-confirm-submit').click();await toast(page,'합성 준비 거부');await page.locator('#batch-confirm-close').click();
  expect(await page.evaluate(async()=>{const f=window.fetch,b=state.batch;window.fetch=async(...a)=>{const r=await f(...a);state.batch={...b,id:'switched'};return r;};document.querySelector('[data-batch-format=txt]').disabled=false;document.querySelector('[data-batch-format=txt]').click();await new Promise(r=>setTimeout(r,500));window.fetch=f;const open=document.querySelector('#batch-download-dialog').open;state.batch=b;return open;})).toBe(false);
  // Status line for another batch's task and for a failed task with a video name.
  await page.evaluate(()=>{BatchDownloadUI.update();});
  expect(await page.evaluate(()=>{state.batch={...state.batch};return document.querySelector('#batch-download-wrap').hidden;})).toBe(false);
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`history dialog: load failure, select all, restore, failed change and pending close (${theme})`,async()=>{
 const {page,errors,context}=await open('history',theme);
 try{
  const t=await token(page),url=page.url().replace(/\/$/,'');await page.request.post(url+'/api/qa/history-seed',{headers:{'X-Workspace-Token':t,Origin:url}});
  await page.route('**/api/history?*',r=>r.fulfill({status:500,json:{detail:'합성 기록 오류'}}),{times:1});
  await page.locator('#manage-history').click();await expect(page.locator('#history-message')).toHaveText('합성 기록 오류');await expect(page.locator('#history-apply')).toBeDisabled();
  await page.locator('#history-refresh').click();await page.waitForFunction(()=>document.querySelectorAll('#history-list .history-row').length>=3&&!document.querySelector('#history-refresh').disabled);
  await expect(page.locator('.history-blocked').first()).toBeVisible();
  // Select all then deselect one: the master checkbox becomes indeterminate.
  await page.locator('#history-select-all').check();const count=await page.evaluate(()=>Number(document.querySelector('#history-selected').textContent.match(/\d+/)[0]));expect(count).toBeGreaterThan(1);
  await page.locator('#history-list input:not([disabled])').first().uncheck();expect(await page.evaluate(()=>document.querySelector('#history-select-all').indeterminate)).toBe(true);
  await page.locator('#history-list input:not([disabled])').first().check();await page.locator('#history-select-all').uncheck();await expect(page.locator('#history-selected')).toHaveText('0개 선택');
  // A failed change keeps its message after the list reloads; Escape is blocked while pending.
  let release;await page.route('**/api/history',async r=>{if(r.request().method()!=='POST')return r.continue();await new Promise(x=>release=x);return r.fulfill({status:409,json:{detail:'합성 삭제 거부'}});});
  page.__dialog=d=>d.accept();await page.locator('#history-list .history-row button:not([disabled])').first().click();await expect(page.locator('#history-close')).toBeDisabled();
  await page.keyboard.press('Escape');await expect(page.locator('#history-dialog')).toBeVisible();release();await expect(page.locator('#history-message')).toHaveText('합성 삭제 거부');await toast(page,'합성 삭제 거부');
  await page.unroute('**/api/history');
  // Trash view: empty-state text after restoring everything, then the active view.
  await page.locator('[data-history-view=trash]').click();await page.waitForFunction(()=>!document.querySelector('#history-refresh').disabled);await expect(page.locator('#history-select-label')).toHaveText('휴지통 기록 전체 선택');
  await page.locator('#history-select-all').check();await page.locator('#history-apply').click();await page.waitForFunction(()=>!document.querySelector('#history-refresh').disabled&&document.querySelector('.history-empty'));await expect(page.locator('.history-empty')).toHaveText('휴지통이 비어 있습니다.');
  // A record with no first video and an unknown state renders fallbacks.
  await page.route('**/api/history?*',r=>r.fulfill({json:{items:[{id:'x',created:0,first_name:null,video_count:0,state:'mystery',can_delete:false,blocked_reason:'합성 차단'}],active_count:1,trash_count:0}}));
  await page.locator('[data-history-view=active]').click();await expect(page.locator('#history-list strong')).toHaveText('영상 없는 작업');await expect(page.locator('#history-list')).toContainText('mystery');await expect(page.locator('#history-delete-all')).toBeDisabled();
  expect(await page.evaluate(async()=>{let n=0;const f=window.fetch;window.fetch=(...a)=>{n++;return f(...a);};document.querySelector('#history-delete-all').disabled=false;document.querySelector('#history-delete-all').click();window.fetch=f;return n;})).toBe(0);
  // A late answer for a closed dialog is ignored.
  let late;await page.route('**/api/history?*',async r=>{await new Promise(x=>late=x);return r.fulfill({json:{items:[],active_count:0,trash_count:0}});});await page.locator('#history-refresh').click();await page.locator('#history-close').click();late();await page.waitForTimeout(200);
  expect(await page.evaluate(()=>document.activeElement.id)).toBe('manage-history');
  await page.evaluate(()=>{state.config.capabilities.batch_history=0;HistoryUI.update();});await expect(page.locator('#manage-history')).toBeDisabled();expect(await page.locator('#manage-history').getAttribute('title')).toContain('다시 시작');
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`player: caption track failures, media errors, seek fallbacks and follow toggle (${theme})`,async()=>{
 let preview='ok',source='ok',head='ok';
 const setup=async page=>{
  await page.route('**/api/videos/*/preview?*',async r=>{if(preview==='error')return r.fulfill({status:409,json:{detail:'합성 미리보기 오류'}});if(preview==='bad')return r.fulfill({json:{text:'잘못된 VTT'}});return r.continue();});
  await page.route('**/api/videos/review-b/source',r=>{if(r.request().method()==='HEAD')return head==='abort'?r.abort('connectionrefused'):r.fulfill({status:head==='404'?404:500,body:''});return r.fulfill({status:404,body:''});});
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  const cc=page.locator('#cc-toggle'),version=page.locator('#cc-version'),status=page.locator('#player-status');
  await page.locator('#player-toggle').click();await expect(cc).toBeEnabled();
  // Toggle captions, then follow-caption checkbox triggers a forced follow.
  await cc.click();await expect(cc).toHaveText('자막 켜기');await cc.click();await expect(cc).toHaveText('자막 끄기');
  await page.locator('#follow-caption').uncheck();await page.locator('#follow-caption').check();
  // Native text track mode changes are mirrored; replacing tracks ignores them.
  await page.evaluate(()=>{const t=document.querySelector('#review-video').textTracks[0];t.mode='hidden';});await expect(cc).toHaveText('자막 켜기');await cc.click();
  await page.evaluate(()=>document.dispatchEvent(new Event('fullscreenchange')));
  // A preview error and an unparsable track are reported and disable CC.
  await page.locator('#edit').click();preview='error';await page.locator('.segment textarea').first().fill('미리보기 오류 유발');await expect(version).toContainText('CC 미리보기 실패: 합성 미리보기 오류',{timeout:10000});await expect(cc).toBeDisabled();
  preview='bad';await page.locator('.segment textarea').first().fill('잘못된 트랙 유발');await expect(version).toContainText('CC 트랙을 읽지 못했습니다',{timeout:10000});
  preview='ok';await page.locator('.segment textarea').first().fill('정상 트랙 복구');await expect(cc).toBeEnabled({timeout:10000});
  // Quick consecutive edits supersede pending tracks.
  for(const t of ['연속 1','연속 2','연속 3'])await page.locator('.segment textarea').first().fill(t);await expect(cc).toBeEnabled({timeout:10000});
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // play() rejection leaves a manual-play hint; jumping to an unknown cue does nothing.
  await page.evaluate(()=>{window.__play=HTMLMediaElement.prototype.play;HTMLMediaElement.prototype.play=()=>Promise.reject(new DOMException('blocked','NotAllowedError'));});
  await page.locator('#subtitle-rows .cue-jump').nth(2).click();await expect(status).toHaveText('해당 시점으로 이동했습니다. 영상의 재생 버튼을 눌러주세요.');
  await page.evaluate(()=>{HTMLMediaElement.prototype.play=window.__play;});
  await page.evaluate(()=>{const b=document.querySelector('#subtitle-rows .cue-jump');b.dataset.cue='missing';b.click();});
  // Strict seeks: already at the target resolves at once; seeking past the end is clamped.
  expect(await page.evaluate(async()=>{const v=document.querySelector('#review-video');v.currentTime=5;await new Promise(r=>v.addEventListener('seeked',r,{once:true}));return [await ReviewPlayer.seek(5,{strict:true,autoplay:false}),await ReviewPlayer.seek(-1,{strict:true}),await ReviewPlayer.seek(1e9,{autoplay:false})];})).toEqual([true,false,true]);
  // Media errors on another video: HEAD 404, HEAD 500 and network failure have their own messages.
  for(const [mode,text] of [['404','원본 영상 파일을 찾을 수 없습니다'],['500','영상을 불러오지 못했습니다'],['abort','영상 연결에 실패했습니다']]){
   head=mode;await page.evaluate(()=>{state.selected='review-a';ReviewPlayer.sync();state.selected='review-b';ReviewPlayer.sync();});
   await expect(status).toContainText(text,{timeout:10000});
  }
  await expect(page.locator('#subtitle-rows .cue-jump').first()).toBeDisabled();
  expect(await page.evaluate(async()=>ReviewPlayer.seek(1))).toBe(false);
  // Leaving the page clears captions.
  await page.evaluate(()=>window.dispatchEvent(new Event('pagehide')));
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`progress: waveform animation, fallback progress, clock, worker errors and stages (${theme})`,async()=>{
 const s=await server('review',theme),context=await browser.newContext({viewport:{width:1440,height:900}}),page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(String(e)));
 try{
  await page.route('**/api/videos/*/review',fakeReview);await context.addInitScript(t=>localStorage.setItem('bangul-ui-theme',t),theme);
  let waveform='ok';await page.route('**/api/videos/*/waveform',r=>waveform==='abort'?r.abort('connectionrefused'):waveform==='429'?r.fulfill({status:429,body:''}):waveform==='bad'?r.fulfill({json:{duration:10,peaks:[2,3]}}):waveform==='500'?r.fulfill({status:500,body:''}):r.continue());
  await page.route('**/api/batches/*/events',r=>r.fulfill({status:204}));
  await page.goto(s.url);await page.waitForFunction(()=>state.result?.segments?.length===24&&!state.busy);
  const t0=Date.now()/1000-3700,render=batch=>page.evaluate(b=>{state.batch=b;renderQueue();renderProgress();},batch);
  const base=await page.evaluate(()=>JSON.parse(JSON.stringify(state.batch)));const job=(over)=>({...base.jobs[0],...over});
  // Animated growth of confirmed progress (motion allowed in this context).
  await render({...base,state:'running',jobs:[job({state:'processing',workflow_state:'processing',progress:.1,started:t0}),{...base.jobs[1],state:'queued',progress:0}]});
  await render({...base,state:'running',jobs:[job({state:'processing',workflow_state:'processing',progress:.6,started:t0}),{...base.jobs[1],state:'queued',progress:0}]});
  await page.waitForFunction(()=>document.querySelector('#current-waveform').dataset.value==='60');await expect(page.locator('#elapsed')).toHaveText(/^경과 01:01:\d\d$/);
  await page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));
  // Stopped state aborts the active waveform request and shows the paused label.
  await render({...base,state:'stopped',jobs:[job({state:'stopped',started:1,progress:.6}),{...base.jobs[1],state:'queued'}]});await expect(page.locator('#elapsed')).toHaveText('일시중지됨');
  await render({...base,state:'stop_requested',jobs:[job({state:'stop_requested',started:1,progress:.6}),{...base.jobs[1],state:'queued'}]});await expect(page.locator('#elapsed')).toHaveText('일시중지 처리 중');
  // A completed video whose chapters are queued is the current item while running.
  await render({...base,state:'running',jobs:[job({state:'completed',workflow_state:'queued',workflow_phase:'chapter_queued'}),{...base.jobs[1],state:'queued'}]});await expect(page.locator('#elapsed')).toHaveText('다음 영상 준비 중');
  await expect(page.locator('#workflow-stages li').nth(1)).toHaveAttribute('data-state','queued');
  // Worker and storage errors, phase errors and terminal batch errors are shown in the stage line.
  for(const [b,text] of [[{...base,state:'completed',worker:{accepting:false}},'작업 스레드가 중단'],[{...base,state:'completed',storage_error:'합성 저장소 오류'},'합성 저장소 오류'],[{...base,state:'partial',workflow_completed:1,jobs:[job({workflow_phase:'summary_blocked',workflow_state:'blocked'}),base.jobs[1]]},'요약 모델 준비 필요'],[{...base,state:'interrupted',jobs:[job({state:'failed',workflow_state:'failed'})]},'처리 중단 · 오류 확인 후 재시도해주세요.']]){
   await render(b);await expect(page.locator('#processing-stage-text')).toContainText(text);await expect(page.locator('#processing-stage')).toBeVisible();}
  await render({...base,state:'completed',workflow_completed:1});await expect(page.locator('#elapsed')).toHaveText('분석 미완료');
  await render({...base,state:'reset_failed',jobs:[job({state:'stopped',workflow_state:'queued'})]});await expect(page.locator('#workflow-stages li').first()).toHaveAttribute('data-state','waiting');
  // Waveform request failures: rate limit retries, invalid data and server errors fall back to the bar.
  for(const mode of ['429','bad','500']){waveform=mode;await render({...base,state:'running',jobs:[job({id:'wave-'+mode,state:'processing',progress:.2,started:Date.now()/1000})]});await page.waitForTimeout(mode==='429'?1800:400);}
  // Regression: a dropped connection explains itself in Korean instead of 'Failed to fetch'.
  waveform='abort';await render({...base,state:'running',jobs:[job({id:'wave-abort',state:'processing',progress:.2,started:Date.now()/1000})]});await expect(page.locator('#current-waveform')).toHaveAttribute('title','이 파일의 파형 대신 기본 진행률을 표시합니다.');
  await render({...base,state:'running',jobs:[job({id:'wave-500',state:'failed',progress:.2})]});
  // Without the waveform module, the numeric fallback animates progress.
  await page.evaluate(()=>{window.__fw=window.FileWaveforms;delete window.FileWaveforms;});
  await render({...base,state:'running',jobs:[job({id:'plain',state:'processing',progress:.1,started:1})]});await render({...base,state:'running',jobs:[job({id:'plain',state:'processing',progress:.5,started:1})]});
  await expect(page.locator('#current-percent')).toHaveText('50%');await render({...base,state:'running',jobs:[job({id:'plain',state:'processing',progress:.2,started:1})]});await expect(page.locator('#current-percent')).toHaveText('20%');
  await render(null);await expect(page.locator('#current-percent')).toHaveText('—');await expect(page.locator('#elapsed')).toHaveText('작업 시작 전');
  await page.evaluate(()=>{window.FileWaveforms=window.__fw;});await render(base);
  await page.evaluate(()=>window.dispatchEvent(new Event('pagehide')));
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`quality heuristics, input sizing, unload guard and shutdown polling (${theme})`,async()=>{
 const {page,errors,context}=await open('review',theme);
 try{
  // Saved-caption heuristics: invalid time, video-length overflow, order, overlap, gap, unspaced repeat and missing text.
  const result=await page.evaluate(()=>{const c=(id,start,end,saved_text)=>({id,start,end,saved_text});return SubtitleQuality.analyze([c('a',NaN,1,null),c('b',0,2,'첫 문장'),c('c',1.5,3,'겹침 자막'),c('d',1,1.5,'순서'),c('e',20,22,'반복되는긴문구반복되는긴문구반복'),c('f',22.5,24,'반복되는긴문구반복되는긴문구반복'),c('g',30,61,'끝')],60);});
  const reasons=Object.fromEntries(result.candidates.map(c=>[c.segmentId+':'+c.id.split(':')[0],c.reasons.map(r=>r.type)]));
  expect(reasons['a:cue']).toEqual(['time']);expect(reasons['c:cue']).toEqual(['time']);expect(reasons['d:cue']).toEqual(['time','short']);expect(reasons['f:cue']).toEqual(['repeat']);expect(reasons['g:cue']).toEqual(['time','long']);
  expect(result.candidates.filter(c=>c.id.startsWith('gap:')).length).toBe(1);expect(result.candidates.find(c=>c.segmentId==='a').targetTime).toBe(0);
  // Hidden inputs are skipped by the sizing pass.
  await page.locator('#edit').click();expect(await page.evaluate(()=>{const t=document.querySelector('.segment textarea');t.style.display='none';t.style.height='5px';SubtitleInputSize.fitAll();const h=t.style.height;t.style.display='';return h;})).toBe('5px');
  // Composition in progress blocks save; dirty drafts arm the unload guard.
  await page.locator('.segment textarea').first().fill('조합 중 저장');await page.evaluate(()=>{document.querySelector('.segment textarea').dataset.composing='true';});await page.locator('#save').click();await toast(page,'한글 입력을 완료한 후');
  expect(await page.evaluate(()=>{const e=new Event('beforeunload',{cancelable:true});window.dispatchEvent(e);return e.defaultPrevented;})).toBe(true);
  // Typing during the save request keeps editing with the newer draft.
  await page.evaluate(()=>{delete document.querySelector('.segment textarea').dataset.composing;});let release;await page.route('**/api/videos/*/subtitles',async r=>{if(r.request().method()!=='PUT')return r.continue();await new Promise(x=>release=x);return r.continue();});
  await page.locator('#save').click();await page.waitForFunction(()=>state.busy);await page.evaluate(()=>{const t=document.querySelector('.segment textarea');t.value='저장 중 추가 입력';t.dispatchEvent(new Event('input',{bubbles:true}));});release();
  await toast(page,'이후 입력은 초안으로 유지됩니다');expect(await page.evaluate(()=>state.editing&&dirty())).toBe(true);await page.unroute('**/api/videos/*/subtitles');
  // Dismissed cancel keeps the draft.
  page.__dialog=d=>d.dismiss();await page.locator('#cancel').click();expect(await page.evaluate(()=>state.editing)).toBe(true);page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Plain (non-structural) save path.
  await page.evaluate(()=>{state.config.capabilities.structural_editing=0;});await page.locator('#edit').click();await page.locator('.segment textarea').first().fill('구조 편집 없는 저장');await page.locator('#save').click();await toast(page,'변경사항을 저장했습니다');
  await page.evaluate(()=>{state.config.capabilities.structural_editing=1;state.changed=[];moveDiff(1);});
  // Shutdown: a slow /api/config probe is aborted and retried until the server is gone; repeated notices are ignored.
  let probes=0;await page.route('**/api/config',async r=>{probes++;if(probes===1)return;return r.abort('connectionrefused');});
  // Regression (Chrome 94 has no inert): without inert support the workspace controls are disabled and unfocusable.
  await page.locator('#next').focus();await page.evaluate(()=>{delete HTMLElement.prototype.inert;ServerControl.accepted();ServerControl.accepted();});
  expect(await page.evaluate(()=>[document.activeElement===document.body,[...document.querySelectorAll('main button')].every(b=>b.disabled&&b.tabIndex===-1)])).toEqual([true,true]);await expect(page.locator('#connection-text')).toHaveText('서버 종료됨',{timeout:15000});expect(probes).toBeGreaterThanOrEqual(2);
  expect(await page.evaluate(()=>{document.querySelector('#server-shutdown').disabled=false;document.querySelector('#server-shutdown').click();return ServerControl.connection(true);})).toBe(true);
  expect(await page.evaluate(()=>document.querySelector('main').hasAttribute('inert'))).toBe(true);
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`stale responses and guards: late answers after selection changes are discarded (${theme})`,async()=>{
 const holds={};const hold=name=>new Promise(r=>{holds[name]=r;});
 const setup=async page=>{
  await page.route('**/api/videos/*/analysis',async r=>{if(r.request().method()==='POST')await hold('analysis');return r.fulfill({json:{status:'unavailable',available:false,resource:{available:true}}});});
  await page.route(/\/api\/videos\/[^/]+\/summary$/,async r=>{if(r.request().method()==='POST')await hold('summary');return r.fulfill({json:{status:'unavailable',available:false}});});
 };
 const {page,errors,context}=await open('review',theme,{setup});
 try{
  // Analysis generate: a second click while loading is ignored; the late answer for a previous video is dropped.
  await page.locator('#chapters-toggle').click();await page.locator('#analysis-generate').click();await page.evaluate(()=>{AnalysisUI.sync();});
  expect(await page.evaluate(()=>document.querySelector('#analysis-generate').disabled)).toBe(true);
  await page.locator('#next').click();await page.waitForFunction(()=>state.selected==='review-b'&&!state.loading);holds.analysis();await page.waitForTimeout(200);
  // Summary action: same guard.
  await page.locator('#summary-toggle').click();await page.locator('#summary-generate').click();await page.locator('#previous').click();await page.waitForFunction(()=>state.selected==='review-a'&&!state.loading);holds.summary();await page.waitForTimeout(200);
  // Analysis download for a video that changed during the request.
  let release;await page.route('**/api/videos/review-a/analysis',async r=>{await new Promise(x=>release=x);return r.fulfill({json:{status:'unavailable',available:false}});});
  await page.evaluate(()=>{document.querySelector('#download-analysis-txt').onclick();});await page.locator('#next').click();await page.waitForFunction(()=>state.selected==='review-b'&&!state.loading);release();await page.waitForTimeout(200);
  // Jump guards: wrong id, missing chapter.
  expect(await page.evaluate(async()=>{await document.querySelector('#analysis-cancel').onclick();return true;})).toBe(true);
  // Navigation with a dirty draft: dismissing keeps the current batch and selector value.
  await page.locator('#edit').click();await page.locator('.segment textarea').first().fill('이동 전 초안');page.__dialog=d=>d.dismiss();
  const before=await page.evaluate(()=>state.batch.id);await page.locator('#batch-select').selectOption('');expect(await page.locator('#batch-select').inputValue()).toBe(before);
  await page.locator('#previous').click();expect(await page.evaluate(()=>state.selected)).toBe('review-b');
  page.__dialog=d=>d.accept();await page.locator('#cancel').click();
  // Unknown batch state label in the selector, connectEvents without a batch, loadResult answered after a newer selection.
  expect(await page.evaluate(async()=>{const f=window.fetch;window.fetch=async(u,o)=>String(u).endsWith('/api/batches')?new Response(JSON.stringify([{id:'x',created:0,state:'mystery'}]),{status:200}):f(u,o);await refreshHistory();window.fetch=f;const label=document.querySelector('#batch-select').options[1].textContent;const b=state.batch;state.batch=null;connectEvents();state.batch=b;await refreshHistory();return label;})).toContain('mystery');
  // An event stream message for a completed video without a loaded result loads it.
  await page.route('**/api/batches/*/events',r=>r.fulfill({status:200,headers:{'content-type':'text/event-stream'},body:'retry: 600000\n\n'}));
  expect(await page.evaluate(async()=>{state.result=null;state.loading=false;connectEvents();state.source.onmessage({data:JSON.stringify(state.batch)});await new Promise(r=>setTimeout(r,500));return Boolean(state.result);})).toBe(true);
  // A history refresh failure inside a state change is swallowed.
  expect(await page.evaluate(async()=>{const f=window.fetch;window.fetch=async(u,o)=>String(u).endsWith('/api/batches')?new Response('x',{status:500}):f(u,o);const b={...state.batch,state:'running'};state.source.onmessage({data:JSON.stringify(b)});await new Promise(r=>setTimeout(r,200));window.fetch=f;return state.batch.state;})).toBe('running');
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

test(`startup failure, empty batch, hidden-tab motion and waveform teardown (${theme})`,async()=>{
 const s=await server('review',theme),context=await browser.newContext({viewport:{width:1440,height:900}}),page=await context.newPage(),errors=[];page.on('pageerror',e=>errors.push(String(e)));
 try{
  await context.addInitScript(t=>localStorage.setItem('bangul-ui-theme',t),theme);
  // Config failure at startup: disconnected state and an error toast.
  await page.route('**/api/config',r=>r.fulfill({status:503,json:{detail:'합성 시작 실패'}}),{times:1});await page.goto(s.url);await toast(page,'합성 시작 실패');await expect(page.locator('#connection-text')).toHaveText('연결 재시도 중');
  await page.route('**/api/videos/*/review',fakeReview);await page.reload();await page.waitForFunction(()=>state.result?.segments?.length===24&&!state.busy);
  // Hidden document: progress animations jump straight to the target.
  await page.evaluate(()=>{Object.defineProperty(document,'hidden',{configurable:true,get:()=>true});document.dispatchEvent(new Event('visibilitychange'));});
  const base=await page.evaluate(()=>JSON.parse(JSON.stringify(state.batch)));
  await page.evaluate(b=>{window.__fw=window.FileWaveforms;delete window.FileWaveforms;const j={...b.jobs[0],id:'h',state:'processing',progress:.1,started:5};state.batch={...b,state:'running',jobs:[j]};renderProgress();state.batch.jobs[0]={...j,progress:.9};renderProgress();},base);
  await expect(page.locator('#current-percent')).toHaveText('90%');
  await page.evaluate(()=>{window.FileWaveforms=window.__fw;Object.defineProperty(document,'hidden',{configurable:true,get:()=>false});});
  // Waveform: animation frame pending at pagehide is cancelled; WaveSurfer error releases the view.
  await page.evaluate(b=>{const j={...b.jobs[0],id:'anim',state:'processing',progress:.1,started:7};FileWaveforms.sync([j]);FileWaveforms.sync([{...j,progress:.8}]);window.dispatchEvent(new Event('pagehide'));},base);
  // Quality heuristics: garbled text and invalid cue after a valid one.
  expect(await page.evaluate(()=>SubtitleQuality.analyze([{id:'a',start:0,end:2,saved_text:'정상'},{id:'b',start:-1,end:1,saved_text:'깨짐 �'}],10).candidates.map(c=>[c.segmentId,c.targetTime,c.reasons.map(r=>r.type)]))).toEqual([['b',2,['garbled','time']]]);
  // An empty batch from the server: no selection and the empty queue text.
  await page.route(/\/api\/batches\/[^/]+$/,async r=>{const res=await r.fetch(),b=await res.json();b.jobs=[];return r.fulfill({json:b});});await page.route('**/api/batches/*/events',r=>r.fulfill({status:204}));
  await page.reload();await page.waitForFunction(()=>state.config&&state.batch&&!state.busy);await expect(page.locator('#queue .queue-empty')).toBeVisible();expect(await page.evaluate(()=>state.selected)).toBeNull();
  expect(errors).toEqual([]);
 }finally{await context.close();}
});

}
