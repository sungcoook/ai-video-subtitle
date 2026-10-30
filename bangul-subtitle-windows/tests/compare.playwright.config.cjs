// 원문 대조 구조 검사(compare-structure.spec.cjs) 전용 Playwright 설정.
const path=require('node:path');
module.exports={testDir:__dirname,testMatch:['compare-structure.spec.cjs'],timeout:180000,workers:1,reporter:'line',outputDir:path.resolve(__dirname,'../.state/compare-structure/results')};
