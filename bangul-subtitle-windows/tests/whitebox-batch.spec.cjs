// 일괄 다운로드 화이트박스 검사.
// 실제 버튼으로 txt·srt·vtt·smi·mp4(자막) 와 분석 결과를 일괄 다운로드하고, 받은 파일 내용을 Python 으로 검증한다.
// MP4 형식은 SUBTITLE_FFMPEG 로 검사용 FFmpeg 를 지정해야 버튼이 활성화된다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_review_browser.py, run_analysis_browser.py.
'use strict';

const fs = require('node:fs'),
  path = require('node:path'),
  cp = require('node:child_process');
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
for (const theme of ['light', 'dark']) for (const fixture of ['review', 'analysis']) test(`batch downloads ${fixture} (${theme})`, async () => {
  const out = path.join(root, '.state/whitebox-batch');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: `run_${fixture}_browser.py`,
    dir,
    polls: 400
  });
  let browser;
  const errors = [];
  try {
    const url = server.url;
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
    page.setDefaultTimeout(30000);
    page.on('pageerror', e => errors.push(String(e)));
    await page.addInitScript(value => localStorage.setItem('bangul-ui-theme', value), theme);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    const formats = fixture === 'analysis' ? ['analysis'] : ['txt', 'srt', 'vtt', 'smi', 'mp4'];
    for (const fmt of formats) {
      await expect(page.locator('#batch-download-start')).toBeEnabled();
      await page.locator('#batch-download-start').click();
      if (fmt === 'smi') await page.locator('#batch-download-encoding').selectOption('cp949');
      await page.locator(`[data-batch-format="${fmt}"]`).click();
      await expect(page.locator('#batch-download-dialog')).toBeVisible();
      await expect(page.locator('#batch-confirm-summary')).toContainText('다운로드 가능 2개');
      const pending = page.waitForEvent('download', {
        timeout: 240000
      });
      await page.locator('#batch-confirm-submit').click();
      const file = await pending;
      const verify = "import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); f=sys.argv[2]; names=z.namelist(); files=[n for n in names if n.endswith('.'+f)]; assert (len(json.loads(z.read('manifest.json'))['videos'])==2 and len([n for n in names if '/' in n and n.endswith('.json') and not n.endswith('.analysis.json')])==2) if f=='analysis' else len(files)==2; assert f=='analysis' or all((b'ftyp' in z.read(n)[:64] if f=='mp4' else (b'-->' in z.read(n) if f in ('srt','vtt') else len(z.read(n))>0)) for n in files)";
      cp.execFileSync(process.env.BANGUL_TEST_PYTHON || 'python', ['-c', verify, await file.path(), fmt]);
      console.log(`${theme} ${fixture} ${fmt}: verified`);
    }
    if (fixture === 'review') {
      await expect(page.locator('#batch-download-start')).toBeEnabled();
      await page.locator('#batch-download-start').click();
      await page.locator('[data-batch-format="analysis"]').click();
      await expect(page.locator('#batch-confirm-summary')).toContainText('다운로드 가능 0개');
      await expect(page.locator('#batch-confirm-submit')).toBeDisabled();
      await page.locator('#batch-confirm-close').click();
      await page.route(/\/api\/batches\/[^/]+\/download-plan\?/, async r => {
        const response = await r.fetch(),
          plan = await response.json();
        plan.files = plan.files.slice(0, 1);
        plan.available = 1;
        plan.excluded_count = 1;
        plan.excluded = [{
          relative_path: '제외 영상.mp4',
          reason: '검사용 미완료'
        }];
        await r.fulfill({
          json: plan
        });
      }, {
        times: 1
      });
      let partialSent = false;
      await page.route(/\/api\/batches\/[^/]+\/downloads$/, r => {
        partialSent = r.request().postDataJSON().allow_partial === true;
        return r.fulfill({
          status: 409,
          json: {
            detail: '검사용 저장본 변경'
          }
        });
      }, {
        times: 1
      });
      await page.locator('#batch-download-start').click();
      await page.locator('[data-batch-format="srt"]').click();
      await expect(page.locator('#batch-confirm-summary')).toContainText('제외 1개');
      await expect(page.locator('#batch-confirm-excluded')).toContainText('검사용 미완료');
      await page.locator('#batch-confirm-submit').click();
      await expect(page.locator('#toast')).toContainText('검사용 저장본 변경');
      expect(partialSent).toBe(true);
      await expect(page.locator('#batch-download-dialog')).toBeVisible();
      await page.locator('#batch-confirm-close').click();
      await page.route(/\/api\/batches\/[^/]+\/download-plan\?/, r => r.fulfill({
        status: 503,
        json: {
          detail: '검사용 계획 오류'
        }
      }), {
        times: 1
      });
      await page.locator('#batch-download-start').click();
      await page.locator('[data-batch-format="txt"]').click();
      await expect(page.locator('#toast')).toContainText('검사용 계획 오류');
      await expect(page.locator('#batch-download-start')).toBeEnabled();
      const batchId = await page.evaluate(() => state.batch.id);
      const queued = {
        id: 'fixture-cancel',
        batch_id: batchId,
        format: 'txt',
        state: 'queued',
        available: 2,
        completed: 0,
        render_completed: 0,
        render_total: 0
      };
      await page.route(/\/api\/batches\/[^/]+\/downloads$/, r => r.fulfill({
        json: queued
      }), {
        times: 1
      });
      await page.route(/\/api\/batch-downloads\/fixture-cancel(?:\/cancel)?$/, r => r.fulfill({
        json: {
          ...queued,
          state: r.request().method() === 'POST' ? 'cancelled' : 'queued'
        }
      }));
      await page.locator('#batch-download-start').click();
      await page.locator('[data-batch-format="txt"]').click();
      await page.locator('#batch-confirm-submit').click();
      await expect(page.locator('#batch-download-cancel')).toBeVisible();
      await page.locator('#batch-download-cancel').click();
      await expect(page.locator('#batch-download-status')).toContainText('취소됨');
    }
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    stopServer(server);
  }
});
