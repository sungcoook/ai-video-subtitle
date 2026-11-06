// 폴더 등록·초기화 화이트박스 검사.
// 하위 폴더를 포함한 폴더 업로드가 영상만 개별 항목으로 등록하고(지원하지 않는 파일 제외) 초기화가 목록을 비우는지,
// 그 과정에서 원본 영상 파일이 바뀌지 않는지(SHA-256) 고정한다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_generation_browser.py.
'use strict';

const fs = require('node:fs'),
  path = require('node:path'),
  crypto = require('node:crypto');
const {
    test,
    expect
  } = require('playwright/test'),
  {
    chromium
  } = require('playwright');
const {
  startServer,
  stopServer
} = require('./support/server.cjs');
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..');
for (const theme of ['light', 'dark']) test(`folder registration and reset (${theme})`, async () => {
  const out = path.join(root, '.state/whitebox-upload');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: 'run_generation_browser.py',
    dir,
    polls: 300
  });
  let browser;
  const errors = [];
  try {
    const url = server.url;
    const source = path.join(dir, 'review.mp4'),
      before = crypto.createHash('sha256').update(fs.readFileSync(source)).digest('hex');
    const folder = path.join(dir, 'folder-fixture');
    fs.mkdirSync(path.join(folder, 'nested'), {
      recursive: true
    });
    fs.copyFileSync(source, path.join(folder, 'one.mp4'));
    fs.copyFileSync(source, path.join(folder, 'nested', 'two.mp4'));
    fs.writeFileSync(path.join(folder, 'ignore.txt'), 'synthetic unsupported file');
    browser = await chromium.launch({
      channel: 'chrome',
      headless: true
    });
    const page = await browser.newPage({
      viewport: {
        width: 1440,
        height: 900
      }
    });
    page.on('pageerror', e => errors.push(String(e)));
    await page.addInitScript(t => localStorage.setItem('bangul-ui-theme', t), theme);
    await page.goto(url);
    await page.waitForFunction(() => state.config && !state.busy && state.batch);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    await page.locator('#new-batch').click();
    await page.waitForFunction(() => !state.batch && !state.busy);
    await page.locator('#drop-zone').click();
    await expect(page.locator('#upload-choice-menu')).toBeVisible();
    const chooser = page.waitForEvent('filechooser');
    await page.locator('#pick-folder').click();
    const directory = await chooser;
    expect(directory.isMultiple()).toBe(true);
    await directory.setFiles(folder);
    await page.waitForFunction(() => state.batch?.jobs?.length === 2 && !state.busy);
    await expect(page.locator('#upload-rejections')).toBeVisible();
    await expect(page.locator('#upload-rejections')).toContainText('ignore.txt');
    const paths = await page.evaluate(() => state.batch.jobs.map(j => j.relative_path));
    expect(paths.some(p => p.endsWith('/one.mp4'))).toBe(true);
    expect(paths.some(p => p.endsWith('/nested/two.mp4'))).toBe(true);
    // 브라우저가 보낸 실제 폴더 경로로 일괄 ZIP 이름이 폴더 이름이 된다
    const plan = await page.evaluate(async () => (await fetch(`/api/batches/${state.batch.id}/download-plan?format=srt&encoding=utf-8`)).json());
    expect(plan.archive_filename).toBe('folder-fixture.zip');
    await page.locator('#queue .queue-name').nth(1).click();
    await expect(page.locator('#file-position')).toContainText('2 / 2');
    await page.locator('#queue .queue-name').first().click();
    await expect(page.locator('#file-position')).toContainText('1 / 2');
    for (const model of ['small', 'medium', 'turbo']) {
      await page.locator(`#models [data-model="${model}"]`).click();
      await expect(page.locator(`#models [data-model="${model}"]`)).toHaveAttribute('aria-checked', 'true');
    }
    for (const mode of ['adaptive', '5', '10', 'auto']) {
      await page.locator('#interval-select').selectOption(mode);
      await expect(page.locator('#interval-select')).toHaveValue(mode);
    }
    await page.locator('#interval-select').selectOption('5');
    await page.locator('#start').click();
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
    await page.locator('#drop-zone').focus();
    await page.keyboard.press('Enter');
    await expect(page.locator('#upload-choice-menu')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(page.locator('#upload-choice-menu')).toBeHidden();
    await expect(page.locator('#drop-zone')).toBeFocused();
    await page.evaluate(() => {
      state.config.max_files = 1;
    });
    await page.locator('#drop-zone').click();
    const tooMany = page.waitForEvent('filechooser');
    await page.locator('#pick-folder').click();
    await (await tooMany).setFiles(folder);
    await expect(page.locator('#toast')).toContainText('최대 1개');
    expect(await page.evaluate(() => state.batch)).toBeFalsy();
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
    await page.locator('#drop-zone').click();
    const fileChooser = page.waitForEvent('filechooser');
    await page.locator('#pick-video').click();
    await (await fileChooser).setFiles(source);
    await page.waitForFunction(() => state.batch?.jobs?.length === 1 && !state.busy);
    await expect(page.locator('#queue-count')).toHaveText('1');
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    stopServer(server);
  }
});
