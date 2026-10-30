'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),net=require('node:net');
const {test,expect}=require('playwright/test'),{chromium}=require('playwright');
const root=process.env.BANGUL_APP_ROOT||path.resolve(__dirname,'..');

for(const theme of ['light','dark']) test(`video navigation and saved comparison (${theme})`,async()=>{
 const out=path.join(root,'.state/whitebox-navigation');fs.mkdirSync(out,{recursive:true});
 const dir=fs.mkdtempSync(path.join(out,'fixture-')),log=fs.openSync(path.join(dir,'server.log'),'w');
 const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});
 const proc=cp.spawn(process.env.BANGUL_TEST_PYTHON||'python',['-B',path.join(root,'tests/run_review_browser.py'),'--serve',dir,String(port)],{cwd:root,windowsHide:true,stdio:['ignore',log,log]});
 let browser;const errors=[];
 try{
  const url=`http://127.0.0.1:${port}`;
  for(let i=0;i<300;i++){if(proc.exitCode!==null)throw Error(fs.readFileSync(path.join(dir,'server.log'),'utf8'));try{if((await fetch(url+'/api/config')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({viewport:{width:1440,height:900}});page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/api/videos/*/review',r=>{const data=r.request().postDataJSON();return r.fulfill({json:{dictionary_version:'qa',items:data.segments.map(s=>({...s,issues:[]}))}});});
  await page.addInitScript(t=>localStorage.setItem('bangul-ui-theme',t),theme);await page.goto(url);await page.waitForFunction(()=>state.result?.segments?.length===24&&!state.busy);
  await expect(page.locator('html')).toHaveAttribute('data-theme',theme);await expect(page.locator('#previous')).toBeDisabled();await expect(page.locator('#next')).toBeEnabled();
  await page.locator('#subtitle-rows .cue-jump').nth(1).click();await expect(page.locator('#player-content')).toBeVisible();await page.waitForFunction(()=>Math.abs(document.querySelector('#review-video').currentTime-2.5)<.5);
  await page.locator('#edit').click();await page.locator('#subtitle-rows .segment textarea').first().fill('저장하지 않은 초안');
  page.once('dialog',d=>d.dismiss());await page.locator('#next').click();await expect(page.locator('#file-position')).toContainText('1 / 2');await expect(page.locator('#subtitle-rows .segment textarea').first()).toHaveValue('저장하지 않은 초안');
  page.once('dialog',d=>d.accept());await page.locator('#next').click();await page.waitForFunction(()=>state.selected==='review-b'&&!state.busy);await expect(page.locator('#next')).toBeDisabled();await expect(page.locator('#previous')).toBeEnabled();
  await page.locator('#previous').click();await page.waitForFunction(()=>state.selected==='review-a'&&!state.busy);await page.locator('#edit').click();await expect(page.locator('#subtitle-rows .segment textarea').first()).not.toHaveValue('저장하지 않은 초안');
  await page.locator('#subtitle-rows .segment textarea').nth(0).fill('첫 번째 저장 수정');await page.locator('#subtitle-rows .segment textarea').nth(2).fill('세 번째 저장 수정');await page.locator('#save').click();await page.waitForFunction(()=>!state.busy&&!state.editing);
  await page.locator('#compare').click();await expect(page.locator('#diff-next')).toBeEnabled();await expect(page.locator('#diff-prev')).toBeEnabled();await page.locator('#diff-next').click();const first=await page.locator('.diff-row.target').getAttribute('data-segment');await page.locator('#diff-next').click();const second=await page.locator('.diff-row.target').getAttribute('data-segment');expect(second).not.toBe(first);await page.locator('#diff-prev').click();await expect(page.locator('.diff-row.target')).toHaveAttribute('data-segment',first);await page.locator('#close-compare').click();
  await page.locator('#edit').click();await page.locator('#subtitle-rows .segment textarea').first().fill('다운로드되지 않아야 할 초안');await page.locator('#download-toggle').click();page.once('dialog',d=>d.accept());const pending=page.waitForEvent('download');await page.locator('#download-txt').click();const file=await pending;const text=await fs.promises.readFile(await file.path(),'utf8');expect(text).toContain('첫 번째 저장 수정');expect(text).not.toContain('다운로드되지 않아야 할 초안');
  page.once('dialog',d=>d.accept());await page.locator('#cancel').click();expect(errors).toEqual([]);
 }finally{if(browser)await browser.close();if(proc.exitCode===null)proc.kill();fs.closeSync(log);}
});
