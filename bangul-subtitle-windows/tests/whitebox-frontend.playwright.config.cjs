// 화이트박스 검사 whitebox-frontend.spec.cjs 전용 Playwright 설정.
module.exports={testDir:__dirname,testMatch:['whitebox-frontend.spec.cjs'],timeout:300000,workers:1,reporter:'line',outputDir:'../.state/whitebox-frontend/results'};
