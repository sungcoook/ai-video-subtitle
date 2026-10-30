'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),net=require('node:net');
const {test,expect}=require('playwright/test'),{chromium}=require('playwright');
const root=process.env.BANGUL_APP_ROOT||path.resolve(__dirname,'..');

for(const theme of ['light','dark']) test(`chapter and summary refresh after structural edit (${theme})`,async()=>{
 const out=path.join(root,'.state/whitebox-chapters');fs.mkdirSync(out,{recursive:true});
 const dir=fs.mkdtempSync(path.join(out,'fixture-')),log=fs.openSync(path.join(dir,'server.log'),'w');
 const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});
 const proc=cp.spawn(process.env.BANGUL_TEST_PYTHON||'python',['-B',path.join(root,'tests/run_whitebox_chapters_browser.py'),'--serve',dir,String(port)],{cwd:root,windowsHide:true,stdio:['ignore',log,log]});let browser;const errors=[];
 try{
  const url=`http://127.0.0.1:${port}`;for(let i=0;i<300;i++){if(proc.exitCode!==null)throw Error(fs.readFileSync(path.join(dir,'server.log'),'utf8'));try{if((await fetch(url+'/api/config')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1440,height:900}});page.setDefaultTimeout(15000);page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/api/videos/*/review',r=>{const d=r.request().postDataJSON();return r.fulfill({json:{dictionary_version:'qa',items:d.segments.map(s=>({...s,issues:[]}))}});});
  await page.addInitScript(t=>localStorage.setItem('bangul-ui-theme',t),theme);await page.goto(url);await page.waitForFunction(()=>state.result?.segments?.length===2&&!state.busy&&document.querySelectorAll('#chapter-list button').length===2);
  await expect(page.locator('html')).toHaveAttribute('data-theme',theme);await page.locator('#chapters-toggle').click();await expect(page.locator('#chapter-list button')).toHaveCount(2);
  async function split(){const row=page.locator('#subtitle-rows .segment').first();await row.locator('.segment-menu summary').click();await row.locator('.segment-menu').getByRole('button',{name:'자막 분할',exact:true}).click();await page.getByRole('textbox',{name:'텍스트 분할 위치'}).evaluate(e=>{e.setSelectionRange(5,5);e.dispatchEvent(new Event('select'));});await page.getByRole('textbox',{name:'분할 시각',exact:true}).fill('00:00:10.000');await page.getByRole('button',{name:'분할 미리보기',exact:true}).click();await page.getByRole('button',{name:'확인하고 초안에 적용',exact:true}).click();}
  await page.locator('#edit').click();await split();await expect(page.locator('#chapter-list button').first()).toBeDisabled();await expect(page.locator('.transcript-chapter')).toHaveCount(0);
  page.once('dialog',d=>d.accept());await page.locator('#cancel').click();await expect(page.locator('#chapter-list button').first()).toBeEnabled();await expect(page.locator('.transcript-chapter')).toHaveCount(2);
  await page.locator('#edit').click();await split();await page.locator('#save').click();await page.waitForFunction(()=>!state.busy&&!state.editing&&state.result.job.revision===1);await expect(page.locator('#chapter-count')).toContainText('갱신 필요');await page.locator('#chapters-toggle').click();
  const failedAnalysis=r=>r.request().method()==='POST'?r.fulfill({status:503,json:{detail:'목차 요청 테스트 오류'}}):r.continue();await page.route('**/api/videos/*/analysis',failedAnalysis);
  await page.locator('#analysis-generate').click();await expect(page.locator('#toast')).toContainText('목차 요청 테스트 오류');await page.unroute('**/api/videos/*/analysis',failedAnalysis);await page.locator('#analysis-generate').click();await expect(page.locator('#chapter-count')).toContainText('준비 완료',{timeout:30000});
  await page.locator('#summary-toggle').click();await expect(page.locator('#whole-summary-state')).toContainText('갱신 필요');
  const failedSummary=r=>r.request().method()==='POST'?r.fulfill({status:503,json:{detail:'요약 요청 테스트 오류'}}):r.continue();await page.route('**/api/videos/*/summary',failedSummary);
  await page.locator('#summary-generate').click();await expect(page.locator('#whole-summary-status')).toContainText('요약 요청 테스트 오류');await page.unroute('**/api/videos/*/summary',failedSummary);await page.locator('#summary-generate').click();await expect(page.locator('#whole-summary-state')).toContainText('준비 완료',{timeout:30000});
  await expect(page.locator('.transcript-chapter').first()).toBeVisible();expect(errors).toEqual([]);
 }finally{if(browser)await browser.close();if(proc.exitCode===null)proc.kill();fs.closeSync(log);}
});
