// test_quality_garbled.cjs - 자막 품질 검사(frontend/quality-analysis.js)의 '깨진 문자' 판정 검사.
//
// 대체 문자(U+FFFD)나 히브리·아랍·키릴 문자 2자 연속은 검토 힌트로 표시하고, 한글·영문·수학 기호는 표시하지 않는지 고정한다.
// 왜: STT 가 다른 언어로 잘못 들은 구간을 찾게 하되, 수업 자막에 흔한 영어·그리스 문자에 오탐을 내지 않게 한다.
// 방식: DOM 없이 Node vm 에서 모듈을 불러 window.SubtitleQuality 의 suspicious·analyze 만 부른다. 실행: tests 폴더에서 npm test.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const test=require('node:test');
const path=require('node:path');
const context={window:{}};
vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../frontend/quality-analysis.js'),'utf8'),context);
const quality=context.window.SubtitleQuality;
// 대체 문자와 아랍 문자 2자 연속은 의심 문구를 내고, analyze 결과에도 'garbled' 이유로 실린다.
test('replacement characters and unexpected scripts are review hints',()=>{
 assert.ok(quality.suspicious('행렬트�zne'));
 assert.ok(quality.suspicious('IJ كل wollen'));
 const result=quality.analyze([{id:'a',start:0,end:3,saved_text:'행렬트�zne'}],10);
 assert.ok(result.candidates.some(c=>c.reasons.some(r=>r.type==='garbled')));
});
// 일반 한글·영문·그리스 문자 수식은 빈 문자열(표시 없음)이어야 한다.
test('ordinary Korean, mathematical symbols and English remain unmarked',()=>{
 for(const text of ['행렬 A의 i번째 행','row vector와 column vector','α + β = 2'])assert.equal(quality.suspicious(text),'');
});
