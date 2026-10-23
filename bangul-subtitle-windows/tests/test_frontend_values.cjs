// Values captured from the unchanged UI before state calculation extraction.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const test=require('node:test');
const root=path.resolve(__dirname,'..');
const fixture=JSON.parse(fs.readFileSync(path.join(__dirname,'fixtures/frontend_values_baseline.json'),'utf8'));
const window={};vm.runInNewContext(fs.readFileSync(path.join(root,'frontend/state-values.js'),'utf8'),{window});
const values=window.SubtitleValues;
const normalize=value=>JSON.parse(JSON.stringify(value,(_key,item)=>item===undefined?{undefined:true}:item));
test('elapsed labels preserve finite checks and minute formatting',()=>assert.deepEqual(normalize(fixture.jobs.map(values.processingTimeLabel)),fixture.expected.times));
test('segmentation labels preserve legacy and numeric modes',()=>assert.deepEqual(normalize(fixture.intervals.map(args=>values.intervalLabel(...args))),fixture.expected.labels));
test('control flags preserve loading reset availability and undefined values',()=>assert.deepEqual(normalize(fixture.states.map(values.controlState)),fixture.expected.controls));
