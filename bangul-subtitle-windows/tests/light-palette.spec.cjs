/* Actual computed styles, with separate color and structural contracts. */
function snapshot(){
 const structural=['display','position','width','height','min-width','max-width','min-height','max-height','box-sizing','top','right','bottom','left','padding-top','padding-right','padding-bottom','padding-left','margin-top','margin-right','margin-bottom','margin-left','font-family','font-size','font-weight','font-style','line-height','letter-spacing','word-spacing','white-space','word-break','overflow-wrap','text-align','text-indent','text-transform','font-variant-numeric','border-top-width','border-right-width','border-bottom-width','border-left-width','border-top-style','border-right-style','border-bottom-style','border-left-style','border-radius','outline-width','outline-style','outline-offset','gap','row-gap','column-gap','grid-template-columns','grid-template-rows','grid-auto-flow','flex-direction','flex-wrap','flex-grow','flex-shrink','flex-basis','align-items','align-self','justify-content','order','overflow-x','overflow-y','overscroll-behavior','scrollbar-gutter','box-shadow','text-shadow','opacity','visibility','transform','transform-origin','transition','animation','background-image','background-size','background-position','background-repeat','background-clip','background-origin','object-fit','object-position','stroke-width','content','z-index','cursor','pointer-events'];
 const chromatic=['color','background-color','border-top-color','border-right-color','border-bottom-color','border-left-color','outline-color','text-decoration-color','fill','stroke','accent-color','caret-color','scrollbar-color','-webkit-text-fill-color','-webkit-text-stroke-color'];
 return [...document.querySelectorAll('body *')].filter(e=>e.getClientRects().length&&!['SCRIPT','STYLE','OPTION'].includes(e.tagName)).map(e=>{
  const r=e.getBoundingClientRect(),s=getComputedStyle(e),structure={},colors={};
  for(const k of structural)structure[k]=s.getPropertyValue(k);
  for(const k of chromatic)colors[k]=s.getPropertyValue(k);
  if(e.matches('button,.workflow-stages small,.queue-row .status'))for(const pseudo of ['::before','::after']){const ps=getComputedStyle(e,pseudo);for(const k of structural)structure[pseudo+k]=ps.getPropertyValue(k);for(const k of chromatic)colors[pseudo+k]=ps.getPropertyValue(k);}
  return {id:e.id,tag:e.tagName,cls:typeof e.className==='string'?e.className:'',rect:[r.x,r.y,r.width,r.height],structure,colors};
 });
}
function contrast(){
 const rgb=s=>(s.match(/[\d.]+/g)||[]).map(Number),L=c=>c.slice(0,3).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;}).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],0),bad=[];
 for(const e of document.querySelectorAll('body *')){
  const value=[...e.childNodes].filter(n=>n.nodeType===3).map(n=>n.textContent).join('').trim();
  if(!value||value==='*'||e.closest(':disabled,[aria-disabled=true],.sr-only,script,style,.review-backdrop'))continue;
  const s=getComputedStyle(e),r=e.getBoundingClientRect();if(!e.getClientRects().length||s.visibility!=='visible'||s.opacity==='0'||r.width<2||r.height<2)continue;
  let p=e,bg;while(p){const v=rgb(getComputedStyle(p).backgroundColor);if(v.length===3||v[3]>.99){bg=v;break;}p=p.parentElement;}bg=bg||[255,255,255];const fg=rgb(s.color);if(fg[3]!==undefined&&fg[3]<1)continue;
  const a=L(fg),b=L(bg),ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05),large=parseFloat(s.fontSize)>=24||(parseFloat(s.fontSize)>=18.66&&parseInt(s.fontWeight)>=700);
  if(ratio<(large?3:4.5))bad.push({id:e.id,cls:typeof e.className==='string'?e.className:'',text:value.slice(0,70),color:s.color,bg,ratio:+ratio.toFixed(3)});
 }
 return bad;
}
function difference(a,b,withColors=false){const out=[];if(a.length!==b.length)return [{kind:'node-count',before:a.length,after:b.length}];for(let i=0;i<a.length;i++){for(const k of ['id','tag','cls','rect','structure',...(withColors?['colors']:[])])if(JSON.stringify(a[i][k])!==JSON.stringify(b[i][k])){if(k==='structure'||k==='colors'){for(const prop of Object.keys(a[i][k]))if(a[i][k][prop]!==b[i][k][prop])out.push({node:i,id:a[i].id,tag:a[i].tag,kind:k,property:prop,before:a[i][k][prop],after:b[i][k][prop]});}else out.push({node:i,id:a[i].id,kind:k,before:a[i][k],after:b[i][k]});}}return out;}


/* Color-only changes must preserve all computed structure and every dark state. */
'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),net=require('node:net');
const {test}=require('playwright/test'),{chromium}=require('playwright');
const root=process.env.BANGUL_APP_ROOT||path.resolve(__dirname,'..');
const python=process.env.BANGUL_TEST_PYTHON||'python';
const baseOut=process.env.BANGUL_DESIGN_ARTIFACTS||path.join(root,'.state/light-palette');
const baseline=process.env.BANGUL_PALETTE_BASELINE;
const wait=ms=>new Promise(r=>setTimeout(r,ms));
for(const theme of ['light','dark'])for(const [width,height] of [[1440,900],[1366,768],[1024,600],[390,844]]){
test(`palette preserves ${theme} structure and state at ${width}x${height}`,async()=>{
 const out=path.join(baseOut,theme+'-'+width);
 if(!baseline)throw Error('Set BANGUL_PALETTE_BASELINE to the pre-change frontend snapshot');
 fs.mkdirSync(out,{recursive:true});const checks=[],failures=[],errors=[],assets=[],conditions=[],servers=[];let browser;
 const check=(name,ok,detail)=>(ok?checks:failures).push(detail?{name,detail}:name);
 async function serve(name){const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});const dir=path.join(out,name+'-'+Date.now());fs.mkdirSync(dir,{recursive:true});const log=fs.openSync(path.join(dir,'server.log'),'w'),proc=cp.spawn(python,['-B',path.join(root,'tests',name+'.py'),'--serve',dir,String(port)],{cwd:root,windowsHide:true,stdio:['ignore',log,log]});const url='http://127.0.0.1:'+port;for(let i=0;i<200;i++){if(proc.exitCode!==null)throw Error(fs.readFileSync(path.join(dir,'server.log'),'utf8'));try{if((await fetch(url+'/api/config')).ok)return {url,proc,log};}catch{}await wait(100);}throw Error('fixture timeout');}
 try{
  for(const name of ['run_review_browser','run_analysis_browser','run_waveform_browser'])servers.push(await serve(name));
  browser=await chromium.launch({channel:'chrome',headless:true,args:['--autoplay-policy=no-user-gesture-required']});
  {
   let before=true;
   const c=await browser.newContext({viewport:{width,height},deviceScaleFactor:1,reducedMotion:'reduce'});
   await c.addInitScript(theme=>{localStorage.setItem('bangul-ui-theme',theme);Date.now=()=>1793232000000;},theme);
   for(const name of ['tokens.css','header.css','workspace-controls.css'])await c.route('**/assets/'+name+'*',async route=>{
    const response=await route.fetch();await route.fulfill({response,body:before?fs.readFileSync(path.join(baseline,name),'utf8'):await response.text()});
   });
   if(process.env.BANGUL_PALETTE_PROTOTYPE)await c.route('**/assets/workspace-shell.css*',async route=>{const response=await route.fetch();let body=await response.text();if(!before)body+='\n'+require(process.env.BANGUL_PALETTE_PROTOTYPE).css('A');await route.fulfill({response,body});});
   await c.route('**/api/videos/*/review',async route=>{const d=route.request().postDataJSON();await route.fulfill({json:{items:d.segments.map(s=>({...s,issues:[]})),dictionary_version:'palette-fixture'}});});
   const p=await c.newPage();p.setDefaultTimeout(15000);p.on('pageerror',e=>errors.push(String(e)));p.on('console',m=>{if(m.type()==='error'&&!m.text().startsWith('Failed to load resource:'))errors.push(m.text());});p.on('response',r=>{if(r.url().includes('/assets/')&&r.status()>=400)assets.push({url:r.url(),status:r.status()});});
   async function seed(mode){
    await p.goto(mode==='overview'?servers[1].url:servers[0].url);await p.waitForFunction(()=>typeof state!=='undefined'&&state.result?.job.state==='completed');await p.evaluate(()=>document.fonts.ready);await p.evaluate(()=>state.source?.close());await wait(100);
    await p.evaluate(mode=>{for(const m of state.config.models)m.available=true;state.batch.worker={accepting:true};state.batch.state='completed';state.batch.completed=state.batch.workflow_completed=2;state.batch.failed=state.batch.workflow_failed=0;state.batch.jobs.forEach((j,i)=>{j.name=j.relative_path=i?'작업 검토 안내.mp4':'현장 안전교육.mp4';j.state='completed';j.workflow_state='completed';j.workflow_phase='completed';j.progress=1;j.started=1000;j.finished=j.workflow_finished=1060;});
     if(mode==='draft'){state.batch.state='draft';state.batch.completed=state.batch.workflow_completed=0;for(const j of state.batch.jobs){j.state='waiting';j.workflow_state='queued';j.progress=0;j.started=null;}state.result=null;}
     if(['processing','stopped','failed'].includes(mode)){const j=state.batch.jobs[0];state.batch.state=mode==='processing'?'running':mode==='failed'?'partial':'stopped';state.batch.completed=state.batch.workflow_completed=1;j.state=mode;j.workflow_state=mode==='processing'?'processing':mode==='failed'?'failed':'paused';j.workflow_phase='transcription';j.progress=.43;j.started=Date.now()/1000-12;j.finished=null;if(mode==='failed'){j.error='합성 오류 · 재시도 표시 확인';state.batch.failed=state.batch.workflow_failed=1;}state.result=null;}
     renderQueue();renderProgress();renderResult();updateControls();},mode);
    if(mode==='edit')await p.locator('#edit').click();
    if(mode==='menu')await p.locator('#download-toggle').click();
    if(mode==='compare'){await p.evaluate(()=>{state.result.segments[0].saved_text='작업 전 안전 장비를 확인합니다.';});await p.locator('#compare').click();}
    if(mode==='overview'){await p.locator('#summary-toggle').click();await p.locator('#chapters-toggle').click();await p.waitForFunction(()=>document.querySelector('#whole-summary-state').textContent.includes('완료'));await p.locator('#subtitle-body').evaluate(e=>e.scrollTop=0);}
    if(mode==='history'&&await p.locator('#manage-history').count()){await p.locator('#manage-history').click();await p.waitForFunction(()=>!!document.querySelector('#history-dialog[open]'));}
    if(mode==='empty')await p.locator('#new-batch').click();
    const wave=p.locator('#current-waveform');if(await wave.count()&&await wave.evaluate(e=>e.getClientRects().length>0)){const scroll=await p.evaluate(()=>({y:scrollY,side:document.querySelector('.setup-scroll').scrollTop}));await wave.scrollIntoViewIfNeeded();await p.waitForFunction(()=>{const h=document.querySelector('#current-waveform');return h.dataset.ready==='true'||h.querySelector('.wave-hint')?.textContent==='기본 진행률 표시';});await p.evaluate(v=>{document.querySelector('.setup-scroll').scrollTop=v.side;window.scrollTo(0,v.y);},scroll);}
    if(width<=760&&['read','overview','edit','menu','compare'].includes(mode))await p.locator('.results').scrollIntoViewIfNeeded();
    await p.mouse.move(0,0);await wait(mode==='edit'?900:250);
   }
   for(const mode of ['read','draft','processing','stopped','failed','edit','overview','menu','compare','history','empty']){
    before=true;await seed(mode);const old=await p.evaluate(snapshot);
    before=false;await seed(mode);const current=await p.evaluate(snapshot),diff=difference(old,current,theme==='dark');
    conditions.push({theme,width,height,mode,nodes:current.length,differences:diff});
    check(`${theme} ${width}x${height} ${mode}: ${theme==='dark'?'all styles':'non-color styles'} and geometry unchanged`,diff.length===0,diff.length?diff.slice(0,8):undefined);
    const bad=await p.evaluate(contrast);check(`${theme} ${width}x${height} ${mode}: enabled text contrast`,bad.length===0,bad.length?bad:undefined);
    check(`${theme} ${width}x${height} ${mode}: no horizontal overflow`,await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
    if(width===1440)await p.screenshot({path:path.join(out,theme+'-'+mode+'.png')});
   }
   // Same real state, with actual pointer/focus interaction instead of simulated classes.
   for(const [mode,id] of [['draft','start'],['processing','generation-control'],['read','download-toggle'],['read','next'],['read','summary-toggle'],['draft','interval-select']]){
    const values=[];
    for(const version of [true,false]){before=version;await seed(mode);const e=p.locator('#'+id);await e.scrollIntoViewIfNeeded();await e.hover();await wait(150);const hover=await p.evaluate(snapshot);await e.focus();const focus=await p.evaluate(snapshot);const r=await e.boundingBox();await p.mouse.move(r.x+r.width/2,r.y+r.height/2);await p.mouse.down();const pressed=await p.evaluate(snapshot);await p.mouse.move(0,0);await p.mouse.up();values.push({hover,focus,pressed});}
    for(const state of ['hover','focus','pressed']){const diff=difference(values[0][state],values[1][state],theme==='dark');conditions.push({theme,width,height,mode:mode+'-'+id+'-'+state,nodes:values[1][state].length,differences:diff});check(`${theme} ${width} ${id} ${state}: protected styles`,diff.length===0,diff.length?diff.slice(0,8):undefined);}
   }
   await c.close();
  }
  if(theme==='light'&&width===1440){
  const c=await browser.newContext({viewport:{width:1440,height:900},reducedMotion:'reduce'}),p=await c.newPage();await p.goto(servers[2].url);await p.waitForFunction(()=>typeof state!=='undefined'&&state.batch?.jobs.length===4&&!state.busy);
  await p.evaluate(()=>{state.source?.close();state.batch.jobs=state.batch.jobs.filter(j=>['wave-a','wave-b'].includes(j.id)).map((j,i)=>({...j,position:i,state:i?'queued':'processing',workflow_state:i?'queued':'processing',workflow_phase:'transcription',progress:i?0:.5,started:Date.now()/1000-12}));state.batch.state='running';state.selected='wave-a';renderQueue();renderProgress();updateControls();});await p.waitForFunction(()=>document.querySelector('#current-waveform').dataset.ready==='true');
  await p.evaluate(()=>{window.__waveHost=document.querySelector('#current-waveform');window.__waveHtml=window.__waveHost.innerHTML;window.__waveProgress=state.batch.jobs[0].progress;});const waves=[];p.on('request',r=>{if(r.url().includes('/waveform'))waves.push(r.url());});
  for(let i=0;i<4;i++)await p.locator('#theme-toggle').click();
  check('real waveform is not recreated or requested on theme changes',await p.evaluate(()=>document.querySelector('#current-waveform')===window.__waveHost&&window.__waveHost.innerHTML===window.__waveHtml&&state.batch.jobs[0].progress===window.__waveProgress)&&waves.length===0);await c.close();}
  check('no JavaScript/CSP console errors',errors.length===0,errors.length?errors:undefined);check('no failed application assets',assets.length===0,assets.length?assets:undefined);
 }finally{fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({checks,failures,conditions,errors,assets,browser:browser?.version()},null,2));if(browser)await browser.close();for(const s of servers){s.proc.kill();fs.closeSync(s.log);}}
 console.log(JSON.stringify({checks:checks.length,failures:failures.length,conditions:conditions.length,details:failures.slice(0,5)}));if(failures.length)throw Error('Palette contracts failed; see '+path.join(out,'report.json'));
});

}
