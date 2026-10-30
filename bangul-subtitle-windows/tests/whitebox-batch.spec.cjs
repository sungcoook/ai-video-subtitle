'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),net=require('node:net');
const {test,expect}=require('playwright/test'),{chromium}=require('playwright');
const root=process.env.BANGUL_APP_ROOT||path.resolve(__dirname,'..');

for(const theme of ['light','dark']) for(const fixture of ['review','analysis']) test(`batch downloads ${fixture} (${theme})`,async()=>{
 const out=path.join(root,'.state/whitebox-batch');fs.mkdirSync(out,{recursive:true});
 const dir=fs.mkdtempSync(path.join(out,'fixture-')),log=fs.openSync(path.join(dir,'server.log'),'w');
 const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});
 const proc=cp.spawn(process.env.BANGUL_TEST_PYTHON||'python',['-B',path.join(root,`tests/run_${fixture}_browser.py`),'--serve',dir,String(port)],{cwd:root,windowsHide:true,stdio:['ignore',log,log]});
 let browser;const errors=[];
 try{
  const url=`http://127.0.0.1:${port}`;
  for(let i=0;i<400;i++){if(proc.exitCode!==null)throw Error(fs.readFileSync(path.join(dir,'server.log'),'utf8'));try{if((await fetch(url+'/api/config')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1440,height:900}});page.setDefaultTimeout(30000);page.on('pageerror',e=>errors.push(String(e)));
  await page.addInitScript(value=>localStorage.setItem('bangul-ui-theme',value),theme);await page.goto(url);
  await page.waitForFunction(()=>state.result?.segments?.length&&!state.busy);await expect(page.locator('html')).toHaveAttribute('data-theme',theme);
  const formats=fixture==='analysis'?['analysis']:['txt','srt','vtt','smi','mp4'];
  for(const fmt of formats){
   await expect(page.locator('#batch-download-start')).toBeEnabled();await page.locator('#batch-download-start').click();
   if(fmt==='smi')await page.locator('#batch-download-encoding').selectOption('cp949');
   await page.locator(`[data-batch-format="${fmt}"]`).click();await expect(page.locator('#batch-download-dialog')).toBeVisible();await expect(page.locator('#batch-confirm-summary')).toContainText('다운로드 가능 2개');
   const pending=page.waitForEvent('download',{timeout:240000});await page.locator('#batch-confirm-submit').click();const file=await pending;
   const verify="import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); f=sys.argv[2]; names=z.namelist(); files=[n for n in names if n.endswith('.'+f)]; assert (len(json.loads(z.read('manifest.json'))['videos'])==2 and len([n for n in names if n.endswith('.km101.json')])==2) if f=='analysis' else len(files)==2; assert f=='analysis' or all((b'ftyp' in z.read(n)[:64] if f=='mp4' else (b'-->' in z.read(n) if f in ('srt','vtt') else len(z.read(n))>0)) for n in files)";
   cp.execFileSync(process.env.BANGUL_TEST_PYTHON||'python',['-c',verify,await file.path(),fmt]);console.log(`${theme} ${fixture} ${fmt}: verified`);
  }
  if(fixture==='review'){
   await expect(page.locator('#batch-download-start')).toBeEnabled();await page.locator('#batch-download-start').click();await page.locator('[data-batch-format="analysis"]').click();
   await expect(page.locator('#batch-confirm-summary')).toContainText('다운로드 가능 0개');await expect(page.locator('#batch-confirm-submit')).toBeDisabled();await page.locator('#batch-confirm-close').click();
   await page.route(/\/api\/batches\/[^/]+\/download-plan\?/,async r=>{const response=await r.fetch(),plan=await response.json();plan.files=plan.files.slice(0,1);plan.available=1;plan.excluded_count=1;plan.excluded=[{relative_path:'제외 영상.mp4',reason:'검사용 미완료'}];await r.fulfill({json:plan});},{times:1});
   let partialSent=false;await page.route(/\/api\/batches\/[^/]+\/downloads$/,r=>{partialSent=r.request().postDataJSON().allow_partial===true;return r.fulfill({status:409,json:{detail:'검사용 저장본 변경'}});},{times:1});
   await page.locator('#batch-download-start').click();await page.locator('[data-batch-format="srt"]').click();await expect(page.locator('#batch-confirm-summary')).toContainText('제외 1개');await expect(page.locator('#batch-confirm-excluded')).toContainText('검사용 미완료');await page.locator('#batch-confirm-submit').click();await expect(page.locator('#toast')).toContainText('검사용 저장본 변경');expect(partialSent).toBe(true);await expect(page.locator('#batch-download-dialog')).toBeVisible();await page.locator('#batch-confirm-close').click();
   await page.route(/\/api\/batches\/[^/]+\/download-plan\?/,r=>r.fulfill({status:503,json:{detail:'검사용 계획 오류'}}),{times:1});
   await page.locator('#batch-download-start').click();await page.locator('[data-batch-format="txt"]').click();await expect(page.locator('#toast')).toContainText('검사용 계획 오류');await expect(page.locator('#batch-download-start')).toBeEnabled();
   const batchId=await page.evaluate(()=>state.batch.id);const queued={id:'fixture-cancel',batch_id:batchId,format:'txt',state:'queued',available:2,completed:0,render_completed:0,render_total:0};
   await page.route(/\/api\/batches\/[^/]+\/downloads$/,r=>r.fulfill({json:queued}),{times:1});
   await page.route(/\/api\/batch-downloads\/fixture-cancel(?:\/cancel)?$/,r=>r.fulfill({json:{...queued,state:r.request().method()==='POST'?'cancelled':'queued'}}));
   await page.locator('#batch-download-start').click();await page.locator('[data-batch-format="txt"]').click();await page.locator('#batch-confirm-submit').click();await expect(page.locator('#batch-download-cancel')).toBeVisible();await page.locator('#batch-download-cancel').click();await expect(page.locator('#batch-download-status')).toContainText('취소됨');
  }
  expect(errors).toEqual([]);
 }finally{if(browser)await browser.close();if(proc.exitCode===null)proc.kill();fs.closeSync(log);}
});
