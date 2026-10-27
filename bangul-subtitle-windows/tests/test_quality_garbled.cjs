const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const test=require('node:test');
const path=require('node:path');
const context={window:{}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frontend/quality-analysis.js'),'utf8'),context);
const quality=context.window.SubtitleQuality;
test('replacement characters and unexpected scripts are review hints',()=>{
 assert.ok(quality.suspicious('행렬트�zne'));
 assert.ok(quality.suspicious('IJ كل wollen'));
 const result=quality.analyze([{id:'a',start:0,end:3,saved_text:'행렬트�zne'}],10);
 assert.ok(result.candidates.some(c=>c.reasons.some(r=>r.type==='garbled')));
});
test('ordinary Korean, mathematical symbols and English remain unmarked',()=>{
 for(const text of ['행렬 A의 i번째 행','row vector와 column vector','α + β = 2'])assert.equal(quality.suspicious(text),'');
});
