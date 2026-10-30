'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),net=require('node:net');
const {test,expect}=require('playwright/test'),{chromium}=require('playwright');
const root=process.env.BANGUL_APP_ROOT||path.resolve(__dirname,'..'),measure=process.env.BANGUL_MEASURE_ONLY==='1';
test('header copy and full-width caption selection preserve shared row geometry',async()=>{
 const out=path.join(root,'.state/row-layout',measure?'before':'after');fs.mkdirSync(out,{recursive:true});const dir=fs.mkdtempSync(path.join(out,'fixture-')),log=fs.openSync(path.join(dir,'server.log'),'w');
 const port=await new Promise(r=>{const s=net.createServer().listen(0,'127.0.0.1',()=>{const p=s.address().port;s.close(()=>r(p));});});
 const proc=cp.spawn(process.env.BANGUL_TEST_PYTHON||'python',['-B',path.join(root,'tests/run_review_browser.py'),'--serve',dir,String(port)],{cwd:root,windowsHide:true,stdio:['ignore',log,log]});let browser;const samples=[],errors=[];
 try{
  const url=`http://127.0.0.1:${port}`;for(let i=0;i<200;i++){try{if((await fetch(url+'/api/config')).ok)break;}catch{}await new Promise(r=>setTimeout(r,100));}
  browser=await chromium.launch({channel:'chrome',headless:true});const page=await browser.newPage({reducedMotion:'reduce'});page.on('pageerror',e=>errors.push(String(e)));
  await page.route('**/api/videos/*/review',async r=>{const d=r.request().postDataJSON();await r.fulfill({json:{dictionary_version:'qa',items:d.segments.map(s=>({...s,issues:[]}))}});});
  for(const theme of ['light','dark'])for(const [width,height] of [[1440,900],[1024,768],[390,844],[320,844]]){
   await page.setViewportSize({width,height});await page.goto(url);await page.waitForFunction(()=>state.result?.segments.length===24&&!state.busy);await page.evaluate(t=>{state.source?.close();document.documentElement.dataset.theme=t;return document.fonts.ready;},theme);
   for(const editing of [false,true]){
    if(editing)await page.locator('#edit').click();
    for(const index of [0,16,17]){
     await page.evaluate(i=>{document.querySelectorAll('.active-caption').forEach(e=>e.classList.remove('active-caption'));const row=document.querySelectorAll('#subtitle-rows .segment')[i];row.classList.add('active-caption');row.scrollIntoView({block:'center'});},index);
     const sample=await page.evaluate(()=>{const row=document.querySelector('.active-caption'),next=row.nextElementSibling,body=document.querySelector('#subtitle-body'),num=row.querySelector('.segment-number'),content=row.lastElementChild,brand=document.querySelector('.brand .subtitle'),header=document.querySelector('.app-header'),controls=document.querySelector('.connection');const rect=e=>{const r=e.getBoundingClientRect();return {left:r.left,right:r.right,top:r.top,bottom:r.bottom,width:r.width,height:r.height};},style=e=>{const s=getComputedStyle(e);return {grid:s.gridTemplateColumns,padding:s.padding,background:s.backgroundColor,shadow:s.boxShadow,right:s.paddingRight};};return {row:rect(row),next:rect(next),body:rect(body),number:rect(num),content:rect(content),brand:rect(brand),header:rect(header),controls:rect(controls),rowStyle:style(row),nextStyle:style(next),contentStyle:style(content),nextContentStyle:style(next.lastElementChild),clientWidth:body.clientWidth,bodyOverflow:body.scrollWidth-body.clientWidth,pageOverflow:document.documentElement.scrollWidth-innerWidth,text:brand.textContent,credit:!!document.querySelector('.brand-credit'),copySize:getComputedStyle(brand).fontSize};});
     samples.push({theme,width,height,editing,index,...sample});
     if(!measure){
      expect(sample.text).toBe('AI 기반 영상 분석 프로그램 | 디지털러닝센터 제작');expect(sample.credit).toBe(false);
      expect(sample.brand.bottom).toBeLessThanOrEqual(sample.header.bottom+.5);expect(sample.brand.top).toBeGreaterThanOrEqual(sample.header.top);expect(sample.brand.right).toBeLessThan(sample.controls.left);
      expect(sample.number.left-sample.row.left).toBeGreaterThanOrEqual(12);expect(Math.abs(sample.row.width-sample.clientWidth)).toBeLessThanOrEqual(1);expect(Math.abs(sample.row.left-sample.body.left)).toBeLessThanOrEqual(1);
      expect(sample.row.width).toBe(sample.next.width);expect(sample.rowStyle.grid).toBe(sample.nextStyle.grid);expect(sample.rowStyle.padding).toBe(sample.nextStyle.padding);expect(sample.contentStyle.right).toBe(sample.nextContentStyle.right);
      expect(sample.content.right).toBeLessThanOrEqual(sample.row.right-11);expect(sample.bodyOverflow).toBeLessThanOrEqual(1);expect(sample.pageOverflow).toBeLessThanOrEqual(1);
      expect(sample.rowStyle.background).toBe(theme==='light'?'rgb(225, 237, 255)':'rgb(27, 47, 71)');expect(sample.rowStyle.shadow).toBe(`${theme==='light'?'rgb(27, 100, 218)':'rgb(63, 128, 229)'} 1px 0px 0px 0px inset`);
     }
    }
    if(!editing)await page.screenshot({path:path.join(out,`${theme}-${width}.png`),fullPage:true});
   }
  }
  expect(errors).toEqual([]);
 }finally{fs.writeFileSync(path.join(out,'report.json'),JSON.stringify({samples,errors},null,2));if(browser)await browser.close();if(proc.exitCode===null)proc.kill();fs.closeSync(log);}
});
