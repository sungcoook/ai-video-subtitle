// Playwright 설정 하나로 모든 spec 을 돌린다(2026-11-02 코드 다이어트 6단계에서 설정 12개를 합침).
// 실행(tests 폴더에서, BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정):
//   npx playwright test --project design              디자인·테마 spec 7개 (= npm run design, 생성 범위 손잡이 픽셀 정렬 포함)
//   npx playwright test --project ui                  화면 구조·생성 상태·행 배치 spec 3개
//   npx playwright test --project whitebox            화이트박스 분할 spec 6개
//   npx playwright test --project whitebox-frontend   화면 전체 화이트박스(test 33개를 라이트·다크로 두 번 = 66건)
//   npx playwright test --project whitebox-batch      일괄 ZIP(MP4 검사는 SUBTITLE_FFMPEG 필요)
//   npx playwright test row-layout                    spec 파일 이름으로 하나만
// 모든 spec 은 tests/support/server.cjs 로 합성 서버(run_*_browser.py --serve)를 직접 띄운다.
// 프로젝트마다 testMatch 를 명시하므로 같은 폴더의 node:test 파일(test_*.cjs, npm test 로 실행)과
// 수동 도구(css-snapshot.cjs, integration_real.cjs)는 Playwright 가 모으지 않는다.
// 실행 조건(합성 서버 Python, SUBTITLE_FFMPEG, 실제 인식 중에는 돌리지 않기)은 tests/README.md 에 있다.
const path = require('node:path'); // outputDir 절대 경로 계산
module.exports = {
  testDir: __dirname,
  // spec 마다 Python 합성 서버와 Chrome 을 띄우고 픽셀·시간 값을 재므로, 동시에 돌리면 CPU 경합으로 값이 흔들린다.
  // 그래서 한 번에 spec 하나만 돌린다.
  workers: 1,
  reporter: 'line',
  // test 하나의 제한 시간(ms). 서버 시작(최대 약 30초)과 라이트·다크 두 번 검사를 넉넉히 덮는다.
  // 화면 전체를 훑는 whitebox-frontend(300초)와 MP4 렌더를 기다리는 whitebox-batch(600초)는 프로젝트에서 늘린다.
  timeout: 180000,
  // 실패 시 trace·스크린샷 같은 Playwright 산출물 폴더. .state/ 는 Git 에서 제외된다.
  outputDir: path.resolve(__dirname, '../.state/playwright-results'),
  projects: [
    // design: 위치·크기·색을 고정하는 디자인 계약. 화면 코드를 바꾸면 반드시 돌린다(tests/README.md).
    {name: 'design', testMatch: ['web_design.spec.cjs', 'theme.spec.cjs', 'editor-density.spec.cjs', 'light-sidebar.spec.cjs', 'theme-polish.spec.cjs', 'history.spec.cjs', 'stage-slider-geometry.spec.cjs']},
    // ui: 디자인 값보다 화면 구조·상태 전환(원문 대조 행 구조, 생성 버튼 상태, 자막 행 배치)을 본다.
    {name: 'ui', testMatch: ['compare-structure.spec.cjs', 'generation-state.spec.cjs', 'row-layout.spec.cjs']},
    // whitebox: 화면 동작의 분기·경계·오류 경로를 기능별 spec 으로 나눠 훑는다.
    {name: 'whitebox', testMatch: /whitebox-(chapters|editor|navigation|shutdown|status|upload)\.spec\.cjs$/},
    // whitebox-frontend: 화면 전체 분기를 한 파일에서 훑는다(test 가 많아 제한 시간을 늘림).
    {name: 'whitebox-frontend', testMatch: 'whitebox-frontend.spec.cjs', timeout: 300000},
    // whitebox-batch: 일괄 다운로드 ZIP 을 실제로 만들고 열어 본다(MP4 렌더 때문에 가장 오래 걸림).
    {name: 'whitebox-batch', testMatch: 'whitebox-batch.spec.cjs', timeout: 600000}
  ]
};
