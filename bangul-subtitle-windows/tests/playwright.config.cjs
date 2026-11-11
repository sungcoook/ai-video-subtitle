// Playwright 설정 하나로 모든 spec 을 돌린다(2026-11-02 코드 다이어트 6단계에서 설정 12개를 합침).
// 실행(tests 폴더에서, BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정):
//   npx playwright test --project design              디자인·테마 spec 7개 (= npm run design, 생성 범위 손잡이 픽셀 정렬 포함)
//   npx playwright test --project whitebox            화이트박스 분할 spec 6개
//   npx playwright test --project whitebox-frontend   화면 전체 화이트박스(52건)
//   npx playwright test --project whitebox-batch      일괄 ZIP(MP4 검사는 SUBTITLE_FFMPEG 필요)
//   npx playwright test row-layout                    spec 파일 이름으로 하나만
// 모든 spec 은 tests/support/server.cjs 로 합성 서버(run_*_browser.py --serve)를 직접 띄운다.
const path = require('node:path');
module.exports = {
  testDir: __dirname,
  workers: 1,
  reporter: 'line',
  timeout: 180000,
  outputDir: path.resolve(__dirname, '../.state/playwright-results'),
  projects: [
    {name: 'design', testMatch: ['web_design.spec.cjs', 'theme.spec.cjs', 'editor-density.spec.cjs', 'light-sidebar.spec.cjs', 'theme-polish.spec.cjs', 'history.spec.cjs', 'stage-slider-geometry.spec.cjs']},
    {name: 'ui', testMatch: ['compare-structure.spec.cjs', 'generation-state.spec.cjs', 'row-layout.spec.cjs']},
    {name: 'whitebox', testMatch: /whitebox-(chapters|editor|navigation|shutdown|status|upload)\.spec\.cjs$/},
    {name: 'whitebox-frontend', testMatch: 'whitebox-frontend.spec.cjs', timeout: 300000},
    {name: 'whitebox-batch', testMatch: 'whitebox-batch.spec.cjs', timeout: 600000}
  ]
};
