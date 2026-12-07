// 일괄 다운로드 화이트박스 검사.
// 실제 버튼으로 txt·srt·vtt·smi·mp4(자막) 와 분석 결과를 일괄 다운로드하고, 받은 파일 내용을 Python 으로 검증한다.
// MP4 형식은 SUBTITLE_FFMPEG 로 검사용 FFmpeg 를 지정해야 버튼이 활성화된다.
//   (backend/app/config.py 는 SUBTITLE_FFMPEG → tools/ffmpeg → PATH 순으로 찾는다. 자막을 입히려면 libass 가 있는 빌드여야 한다.)
// review 서버로 자막 형식 5개와 오류 경로(분석 없음 0개, 일부 제외 + 409, 계획 503, 진행 중 취소)를, analysis 서버로
// 분석 결과 ZIP 을 본다. 오류 경로는 route 로 서버 응답을 바꿔 만든다.
// 왜: ZIP 은 백엔드(batch_download*)가 만들지만 형식·인코딩 선택, 제외 안내, 부분 다운로드 동의(allow_partial),
//   취소는 화면(frontend/batch-download.js)이 맡으므로 실제 버튼으로 끝까지 받아 봐야 둘의 연결이 확인된다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_review_browser.py(완료 자막 영상 2개), run_analysis_browser.py(목차·요약까지 있는 영상 2개).
// fixture: support/server.cjs, support/browser.cjs.
// Playwright 프로젝트: whitebox-batch(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project whitebox-batch
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, tests/README.md 의 브라우저 검사 조건 참고).
// 제한 시간이 600초로 가장 길다(MP4 렌더). 테마 2 × 서버 2 = 4건.
'use strict';

const cp = require('node:child_process'); // 받은 ZIP 을 Python 으로 검사
const {test, expect} = require('playwright/test');
const {startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, useTheme} = require('./support/browser.cjs');
for (const theme of ['light', 'dark']) for (const fixture of ['review', 'analysis']) test(`batch downloads ${fixture} (${theme})`, async () => {
  // 분석 서버는 준비가 더 오래 걸릴 수 있어 확인 횟수를 400(약 40초)으로 둔다.
  const server = await startServer({script: `run_${fixture}_browser.py`, polls: 400});
  let browser;
  const errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.setDefaultTimeout(30000);
    page.on('pageerror', e => errors.push(String(e)));
    await useTheme(page, theme);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    const formats = fixture === 'analysis' ? ['analysis'] : ['txt', 'srt', 'vtt', 'smi', 'mp4'];
    // 형식마다: 일괄 다운로드 열기 → 형식 고르기(SMI 는 cp949 인코딩도 고름) → 확인 창의 '다운로드 가능 2개' →
    // 받기 → ZIP 검사. MP4 렌더가 오래 걸릴 수 있어 다운로드 대기만 240초로 늘린다.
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
      // ZIP 검사(Python 한 줄). analysis: manifest.json 의 videos 가 2개이고 영상별 결과 .json(.analysis.json 제외)이 2개.
      // 그 밖의 형식: 해당 확장자 파일이 2개이고, mp4 는 앞 64바이트에 'ftyp' 상자, srt·vtt 는 '-->' 시각 줄이 있고, 나머지는 비지 않았다.
      const verify = "import sys,zipfile,json; z=zipfile.ZipFile(sys.argv[1]); f=sys.argv[2]; names=z.namelist(); files=[n for n in names if n.endswith('.'+f)]; assert (len(json.loads(z.read('manifest.json'))['videos'])==2 and len([n for n in names if '/' in n and n.endswith('.json') and not n.endswith('.analysis.json')])==2) if f=='analysis' else len(files)==2; assert f=='analysis' or all((b'ftyp' in z.read(n)[:64] if f=='mp4' else (b'-->' in z.read(n) if f in ('srt','vtt') else len(z.read(n))>0)) for n in files)";
      cp.execFileSync(process.env.BANGUL_TEST_PYTHON || 'python', ['-c', verify, await file.path(), fmt]);
      console.log(`${theme} ${fixture} ${fmt}: verified`);
    }
    if (fixture === 'review') {
      // 목차·요약이 없는 작업에서 분석 결과를 고르면 받을 파일이 0개라 확인 버튼이 꺼진다.
      await expect(page.locator('#batch-download-start')).toBeEnabled();
      await page.locator('#batch-download-start').click();
      await page.locator('[data-batch-format="analysis"]').click();
      await expect(page.locator('#batch-confirm-summary')).toContainText('다운로드 가능 0개');
      await expect(page.locator('#batch-confirm-submit')).toBeDisabled();
      await page.locator('#batch-confirm-close').click();
      // 일부 제외: 계획 응답을 한 번만 '1개 가능 + 1개 제외'로 바꾸고, 만들기 요청은 409 로 거절한다.
      // 확인 창에 제외 사유가 보이고, 요청에 allow_partial: true 가 실려야 하며, 409 뒤에도 창은 열려 있어야 한다.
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
      // 계획 조회 실패(503): 알림을 보이고 시작 버튼이 다시 켜져야 한다.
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
      // 취소: 만들기 요청은 대기(queued) 작업을 돌려주고, 상태 조회(GET)는 계속 queued, 취소(POST)는 cancelled 로 답한다.
      // 취소 버튼을 누르면 상태 문구가 '취소됨'이 되어야 한다.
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
    await stopServer(server);
  }
});
