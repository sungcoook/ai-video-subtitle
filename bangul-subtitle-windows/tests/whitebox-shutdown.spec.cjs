'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),net=require('node:net');
const {test,expect}=require('playwright/test'),{chromium}=require('playwright');
const root=process.env.BANGUL_APP_ROOT||path.resolve(__dirname,'..');

for(const theme of ['light','dark']) test(`shutdown confirmation and error handling (${theme})`,async()=>{
 const out=path.join(root,'.state/whitebox-shutdown');fs.mkdirSync(out,{recursive:true});
 const dir=fs.mkdtempSync(path.join(out,'fixture-')),log=fs.openSync(path.join(dir,'server.log'),'w');
 const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});
 const proc=cp.spawn(process.env.BANGUL_TEST_PYTHON||'python',['-B',path.join(root,'tests/run_review_browser.py'),'--serve',dir,String(port)],{cwd:root,windowsHide:true,stdio:['ignore',log,log]});let browser;const errors=[];
 try{
  const url=`http://127.0.0.1:${port}`;for(let i=0;i<300;i++){if(proc.exitCode!==null)throw Error(fs.readFileSync(path.join(dir,'server.log'),'utf8'));try{if((await fetch(url+'/api/config')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1440,height:900}});page.on('pageerror',e=>errors.push(String(e)));let stopped=false,requests=0;
  await page.route('**/api/config',async r=>{if(stopped)return r.abort('failed');const response=await r.fetch(),config=await response.json();config.capabilities.server_shutdown=1;return r.fulfill({response,json:config});});
  await page.route('**/api/server/shutdown',r=>{requests++;if(requests===1)return r.fulfill({status:503,json:{detail:'검사용 종료 오류'}});stopped=true;return r.fulfill({status:202,json:{status:'stopping'}});});
  await page.route('**/api/videos/*/review',r=>{const d=r.request().postDataJSON();return r.fulfill({json:{dictionary_version:'qa',items:d.segments.map(s=>({...s,issues:[]}))}});});
  await page.addInitScript(t=>localStorage.setItem('bangul-ui-theme',t),theme);await page.goto(url);await page.waitForFunction(()=>state.result?.segments?.length===24&&!state.busy);await expect(page.locator('html')).toHaveAttribute('data-theme',theme);
  const shutdown=page.locator('#server-shutdown');await expect(shutdown).toBeEnabled();page.once('dialog',d=>d.dismiss());await shutdown.click();expect(requests).toBe(0);await expect(shutdown).toBeEnabled();
  page.once('dialog',d=>d.accept());await shutdown.click();await expect(page.locator('#toast')).toContainText('검사용 종료 오류');expect(requests).toBe(1);await expect(shutdown).toBeEnabled();
  await page.locator('#edit').click();await page.locator('#subtitle-rows .segment textarea').first().fill('저장하지 않은 초안');page.once('dialog',d=>{expect(d.message()).toContain('저장되지 않은');return d.dismiss();});await shutdown.click();expect(requests).toBe(1);await expect(page.locator('#subtitle-rows .segment textarea').first()).toHaveValue('저장하지 않은 초안');
  page.once('dialog',d=>d.accept());await shutdown.click();await expect(shutdown).toBeDisabled();await expect(page.locator('main')).toHaveAttribute('inert','');await expect(page.locator('#connection-text')).toHaveText('서버 종료됨',{timeout:15000});expect(requests).toBe(2);expect(errors).toEqual([]);
 }finally{if(browser)await browser.close();if(proc.exitCode===null)proc.kill();fs.closeSync(log);}
});
