// 화이트박스 검사 whitebox-batch.spec.cjs 전용 Playwright 설정.
module.exports={testDir:__dirname,testMatch:['whitebox-batch.spec.cjs'],timeout:600000,workers:1,reporter:'line',outputDir:'../.state/whitebox-batch/results'};
