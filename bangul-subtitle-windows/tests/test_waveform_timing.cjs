'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const test=require('node:test');

test('a RAF timestamp before the latest update cannot move confirmed progress backwards',()=>{
  const source=fs.readFileSync(path.join(__dirname,'../frontend/file-waveforms.js'),'utf8');
  const begin=source.indexOf('function tick(now)'),end=source.indexOf('function update(job)',begin);
  assert(begin>=0&&end>begin);
  const item={moving:true,since:101,from:25,target:50,value:25};
  const painted=[];
  const context={entries:new Map([['video',item]]),document:{hidden:false},reduced:{matches:false},frame:0,
    paint:value=>painted.push(value.value),requestAnimationFrame:()=>1};
  const tick=vm.runInNewContext(source.slice(begin,end)+';tick',context);
  tick(100); // Observed Chrome failure: queued frame precedes update by 0.6 ms.
  assert.equal(item.value,25);
  tick(426);
  assert(item.value>25&&item.value<50);
  tick(751);
  assert.equal(item.value,50);
  assert.equal(item.moving,false);
  assert(painted.every((value,index)=>index===0||value>=painted[index-1]));
});
