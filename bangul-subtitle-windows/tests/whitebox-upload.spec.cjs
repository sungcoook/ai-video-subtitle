// 폴더 등록·초기화 화이트박스 검사.
// 하위 폴더를 포함한 폴더 업로드가 영상만 개별 항목으로 등록하고(지원하지 않는 파일 제외) 초기화가 목록을 비우는지,
// 그 과정에서 원본 영상 파일이 바뀌지 않는지(SHA-256) 고정한다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 모델·분할 방식 선택, 시작 → 일시중지 → 재시작 → 초기화(확인 창 취소·수락), 업로드 메뉴 키보드 조작,
// 최대 개수 초과·지원하지 않는 파일 드롭 거절도 같은 흐름에서 지난다. 두 번째 test 는 작업 대기열(앞 작업 뒤 줄 서기)을 본다.
// 왜: 폴더 업로드는 여러 영상을 영상 하나씩 등록하는 수단이다(결과 단위는 영상 한 개). 초기화는 작업 기록만 지우고
//   사용자 원본은 건드리면 안 된다.
// 서버: run_generation_browser.py(검수용 합성 서버 + 작업 상태를 넘기는 /api/qa/generation-step).
// fixture: support/server.cjs, support/browser.cjs. 폴더 fixture 는 서버 작업 폴더 안에 만들어 stopServer 가 함께 지운다.
// Playwright 프로젝트: whitebox(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project whitebox whitebox-upload
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, tests/README.md 의 브라우저 검사 조건 참고).
'use strict';

const fs = require('node:fs'); // 폴더 fixture 만들기, 원본 읽기
const path = require('node:path');
const crypto = require('node:crypto'); // 원본 영상 SHA-256
const {test, expect} = require('playwright/test');
const {startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, useTheme} = require('./support/browser.cjs');
for (const theme of ['light', 'dark']) test(`folder registration and reset (${theme})`, async () => {
  const server = await startServer({script: 'run_generation_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    const url = server.url;
    // 합성 서버가 만든 영상의 처음 해시. 끝에서 다시 재어 업로드·초기화가 원본을 바꾸지 않았는지 본다.
    const source = path.join(server.dir, 'review.mp4'),
      before = crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex');
    // 폴더 fixture: one.mp4, nested/two.mp4(하위 폴더), ignore.txt(지원하지 않는 형식).
    const folder = path.join(server.dir, 'folder-fixture');
    fs.mkdirSync(path.join(folder, 'nested'), {
      recursive: true
    });
    fs.copyFileSync(source, path.join(folder, 'one.mp4'));
    fs.copyFileSync(source, path.join(folder, 'nested', 'two.mp4'));
    fs.writeFileSync(path.join(folder, 'ignore.txt'), 'synthetic unsupported file');
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    await useTheme(page, theme);
    await page.goto(url);
    await page.waitForFunction(() => state.config && !state.busy && state.batch);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    // 새 작업 → 업로드 칸을 누르면 '영상/폴더' 선택 메뉴가 열린다. 폴더 선택 창은 여러 파일(디렉터리) 선택이어야 한다.
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => !state.batch && !state.busy);
    await page.locator('#drop-zone').click();
    await expect(page.locator('#upload-choice-menu')).toBeVisible();
    const chooser = page.waitForEvent('filechooser');
    await page.locator('#pick-folder').click();
    const directory = await chooser;
    expect(directory.isMultiple()).toBe(true);
    await directory.setFiles(folder);
    // 영상 2개만 등록되고 ignore.txt 는 거절 목록에 보인다. 상대 경로에 하위 폴더 구조가 남는다.
    await page.waitForFunction(() => state.batch?.jobs?.length === 2 && !state.busy);
    await expect(page.locator('#upload-rejections')).toBeVisible();
    await expect(page.locator('#upload-rejections')).toContainText('ignore.txt');
    const paths = await page.evaluate(() => state.batch.jobs.map(j => j.relative_path));
    expect(paths.some(p => p.endsWith('/one.mp4'))).toBe(true);
    expect(paths.some(p => p.endsWith('/nested/two.mp4'))).toBe(true);
    // 브라우저가 보낸 실제 폴더 경로로 일괄 ZIP 이름이 폴더 이름이 된다
    const plan = await page.evaluate(async () => (await fetch(`/api/batches/${state.batch.id}/download-plan?format=srt&encoding=utf-8`)).json());
    expect(plan.archive_filename).toBe('folder-fixture.zip');
    // 대기열 이름을 누르면 그 영상을 연다(위치 표시 n / 2).
    await page.locator('#queue .queue-name').nth(1).click();
    await expect(page.locator('#file-position')).toContainText('2 / 2');
    await page.locator('#queue .queue-name').first().click();
    await expect(page.locator('#file-position')).toContainText('1 / 2');
    // 시작 전에는 모델(Cohere Transcribe=cohere·OpenAI Whisper=turbo)과 분할 방식을 모두 고를 수 있다.
    for (const model of ['cohere', 'turbo']) {
      await page.locator(`#models [data-model="${model}"]`).click();
      await expect(page.locator(`#models [data-model="${model}"]`)).toHaveAttribute('aria-checked', 'true');
    }
    for (const mode of ['adaptive', '5', '10', 'auto']) {
      await page.locator('#interval-select').selectOption(mode);
      await expect(page.locator('#interval-select')).toHaveValue(mode);
    }
    // 시작하면 설정이 잠긴다. #generation-control 은 처리 중에는 '일시중지', 일시중지 뒤에는 '작업 중단'(작업 초기화)이다.
    // 일시중지 → 다시 시작 → 일시중지 → 초기화 확인 창 취소(그대로 stopped) → 수락(작업이 사라짐).
    await page.locator('#interval-select').selectOption('5');
    // 시작 요청 본문의 model 이 마지막으로 고른 버튼(turbo)이어야 한다(다른 모델로 바꿔 보내지 않는다).
    const startRequest = page.waitForRequest(request => /\/api\/batches\/[^/]+\/start$/.test(request.url()) && request.method() === 'POST');
    await page.locator('#start').click();
    expect((await startRequest).postDataJSON().model).toBe('turbo');
    await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
    await expect(page.locator('#interval-select')).toBeDisabled();
    await expect(page.locator('#models [data-model="turbo"]')).toBeDisabled();
    await page.locator('#generation-control').click();
    await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
    await page.locator('#start').click();
    await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
    await page.locator('#generation-control').click();
    await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
    page.once('dialog', d => d.dismiss());
    await page.locator('#generation-control').click();
    await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
    page.once('dialog', d => d.accept());
    await page.locator('#generation-control').click();
    await page.waitForFunction(() => !state.batch && !state.busy);
    expect(crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex')).toBe(before);
    // 키보드: 업로드 칸에서 Enter 로 메뉴를 열고 Escape 로 닫으면 초점이 업로드 칸으로 돌아와야 한다.
    await page.locator('#drop-zone').focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('#upload-choice-menu')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator('#upload-choice-menu')).toBeHidden();
    await expect(page.locator('#drop-zone')).toBeFocused();
    // 서버 한도(config.max_files)를 화면 쪽에서만 1로 낮춰, 2개짜리 폴더가 보내기 전에 거절되는지 본다(upload.js).
    await page.evaluate(() => {
      state.config.max_files = 1;
    });
    await page.locator('#drop-zone').click();
    const tooMany = page.waitForEvent('filechooser');
    await page.locator('#pick-folder').click();
    await (await tooMany).setFiles(folder);
    await expect(page.locator('#toast')).toContainText('최대 1개');
    expect(await page.evaluate(() => state.batch)).toBeFalsy();
    // 파일 끌어 놓기: 진짜 드래그 대신 DataTransfer 를 담은 drop 이벤트를 직접 보낸다. .txt 는 거절 목록에만 남는다.
    await page.locator('#drop-zone').evaluate(e => {
      const data = new DataTransfer();
      data.items.add(new File(['fixture'], 'bad.txt', {
        type: 'text/plain'
      }));
      e.dispatchEvent(new DragEvent('drop', {
        bubbles: true,
        cancelable: true,
        dataTransfer: data
      }));
    });
    await expect(page.locator('#upload-rejections')).toContainText('bad.txt');
    expect(await page.evaluate(() => state.batch)).toBeFalsy();
    // 마지막으로 영상 하나를 정상 등록해, 앞의 거절들이 업로드 상태를 막아 두지 않았는지 확인한다.
    await page.locator('#drop-zone').click();
    const fileChooser = page.waitForEvent('filechooser');
    await page.locator('#pick-video').click();
    await (await fileChooser).setFiles(source);
    await page.waitForFunction(() => state.batch?.jobs?.length === 1 && !state.busy);
    await expect(page.locator('#queue-count')).toHaveText('1');
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    await stopServer(server);
  }
});

// 작업 대기열(사용자 지시 2026-11-09): 처리 중인 작업이 있어도 + 새 작업에서 업로드·시작하면 거절하지 않고
// 앞 작업 뒤에 줄을 세운다. 그동안 영상은 '대기', 작업은 '대기 중'으로 보이고 앞 작업이 끝나면 대기가 풀린다.
// 테마와 무관한 서버·상태 흐름이라 테마 반복 없이 한 번만 돈다.
test('second batch queues behind the running one', async () => {
  const server = await startServer({script: 'run_generation_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    const source = path.join(server.dir, 'review.mp4');
    const folder = path.join(server.dir, '신규 전입자 온보딩');
    fs.mkdirSync(folder, { recursive: true });
    fs.copyFileSync(source, path.join(folder, 'one.mp4'));
    fs.copyFileSync(source, path.join(folder, 'two.mp4'));
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    // QA API 로 작업 상태를 넘긴다. 화면의 api()(app.js) 를 통해 보내 토큰·Origin 헤더를 앱과 똑같이 붙인다.
    const step = (id, mode) => page.evaluate(([batch, value]) => api(`/api/qa/generation-step?batch_id=${batch}&mode=${value}`, { method: 'POST' }), [id, mode]);
    // 업로드 칸 → 메뉴의 영상/폴더 버튼 → 파일 선택 창에 files 를 넣는다.
    const pick = async (button, files) => {
      await page.locator('#drop-zone').click();
      const chooser = page.waitForEvent('filechooser');
      await page.locator(button).click();
      await (await chooser).setFiles(files);
    };
    await page.goto(server.url);
    await page.waitForFunction(() => state.config && !state.busy);
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => !state.batch && !state.busy);
    // ── 1. 첫 작업: 폴더 업로드 → 시작 → 첫 영상 처리 중 ──
    await pick('#pick-folder', folder);
    await page.waitForFunction(() => state.batch?.jobs?.length === 2 && !state.busy);
    await page.locator('#start').click();
    await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
    const first = await page.evaluate(() => state.batch.id);
    await step(first, 'claim');
    await expect(page.locator('#start-reason')).toContainText('이 작업 뒤에 이어서 처리합니다');
    // ── 2. + 새 작업: 업로드 → 시작해도 거절되지 않고 대기한다 ──
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => !state.batch && !state.busy);
    await pick('#pick-video', source);
    await page.waitForFunction(() => state.batch?.jobs?.length === 1 && !state.busy);
    await page.locator('#start').click();
    await expect(page.locator('#toast')).toContainText('앞 작업이 끝나면 바로 시작합니다');
    await page.waitForFunction(() => state.batch?.state === 'running' && state.batch.waiting_turn && !state.busy);
    const second = await page.evaluate(() => state.batch.id);
    expect(second).not.toBe(first);
    await expect(page.locator('#queue .status')).toHaveText(['대기']);
    await expect(page.locator('#elapsed')).toHaveText('앞 작업이 끝나면 시작');
    await expect(page.locator('#start-reason')).toHaveText('앞 작업이 끝나면 자동으로 시작합니다.');
    await expect.poll(() => page.locator('#batch-select option').allTextContents()).toContainEqual(expect.stringContaining('대기 중'));
    // ── 3. 앞 작업이 끝나면 대기가 풀린다(실제 처리는 Worker 가 시작 순서대로 한다: test_video_workflow) ──
    const done = await step(first, 'complete');
    expect([done.state, done.jobs.map(job => job.state)]).toEqual(['completed', ['completed', 'completed']]);
    const after = await page.evaluate(id => fetch(`/api/batches/${id}`).then(r => r.json()), second);
    expect([after.state, after.waiting_turn]).toEqual(['running', false]);
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    await stopServer(server);
  }
});
