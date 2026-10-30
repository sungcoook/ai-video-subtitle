// 디자인·테마 spec 6개(web_design·theme·editor-density·light-sidebar·theme-polish·history)를 한 번에 돌리는 Playwright 설정.
module.exports={testDir:'.',testMatch:['web_design.spec.cjs','theme.spec.cjs','editor-density.spec.cjs','light-sidebar.spec.cjs','theme-polish.spec.cjs','history.spec.cjs'],timeout:180000,workers:1,reporter:'line',outputDir:'../.state/web-redesign/playwright-results'};
