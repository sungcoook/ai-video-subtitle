// Values captured from the unchanged UI before state calculation extraction.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const test=require('node:test');
const root=path.resolve(__dirname,'..');
const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/frontend_values_baseline.json'),'utf8'));
const source=fs.readFileSync(path.join(root,'frontend/app.js'),'utf8');
function declaration(name){
  const begin=source.indexOf('function '+name+'(');
  assert(begin>=0,'Missing UI function: '+name);
  const opening=source.indexOf('{',begin);let depth=1,end=opening+1;
  while(depth&&end<source.length){depth+=(source[end]==='{')-(source[end]==='}');end++;}
  assert.equal(depth,0,'Unclosed UI function: '+name);
  return source.slice(begin,end);
}
const begin=source.indexOf('function updateControls(){')+'function updateControls(){'.length;
const end=source.indexOf(';for(const id',begin);
assert(end>begin,'Missing control-state calculation');
// Execute the existing values without constructing DOM nodes or changing product code.
const code=[declaration('processingTimeLabel'),declaration('intervalLabel'),
  'function controlState(state){'+source.slice(begin,end)+';return {resetting,active,draft,available,ready,blocked};}'].join('\n');
const values=vm.runInNewContext(code+';({processingTimeLabel,intervalLabel,controlState})');
const normalize=value=>JSON.parse(JSON.stringify(value,(_key,item)=>item===undefined?{undefined:true}:item));
test('elapsed labels preserve finite checks and minute formatting',()=>assert.deepEqual(normalize(fixture.jobs.map(values.processingTimeLabel)),fixture.expected.times));
test('segmentation labels preserve legacy and numeric modes',()=>assert.deepEqual(normalize(fixture.intervals.map(args=>values.intervalLabel(...args))),fixture.expected.labels));
test('control flags preserve loading reset availability and undefined values',()=>assert.deepEqual(normalize(fixture.states.map(values.controlState)),fixture.expected.controls));
test('availability follows the selected Small Medium or Large model',()=>{
 for(const model of ['small','medium','turbo']){
  const state={...fixture.states[1],model,config:{models:['small','medium','turbo'].map(id=>({id,available:id!==model}))}};
  assert.equal(values.controlState(state).available,false);
  state.config.models.find(m=>m.id===model).available=true;
  assert.equal(values.controlState(state).available,true);
 }
});
