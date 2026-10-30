// 화이트박스 검사 whitebox-editor.spec.cjs 전용 Playwright 설정.
module.exports={testDir:__dirname,testMatch:['whitebox-editor.spec.cjs'],timeout:180000,workers:1,reporter:'line',outputDir:'../.state/whitebox-editor/results'};
