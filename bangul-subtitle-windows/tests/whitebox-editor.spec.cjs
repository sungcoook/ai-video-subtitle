// 자막 편집기 화이트박스 검사.
// 실제 편집 버튼으로 분할·병합·취소, 시간 수정(겹침 거부), 연결 없는 추가, 구간 다시 인식, 사전 제안·저장 후 학습을 거치며
// 원문 대응(source mapping)이 유지되는지 고정한다.
// 과거 결함: 분할·병합으로 만든 자막(draft: 접두사)은 저장 후에도 구간 다시 인식이 막혔다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 서버: run_review_browser.py(재인식·사전 API 는 route 로 대체).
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
for (const theme of ['light', 'dark']) test(`undoing every structure edit still saves the text edits (${theme})`, async () => {
  // 회귀: 문구를 고치고 병합한 뒤 실행 취소로 구조를 처음과 같게 되돌리면 저장 본문이 빈 수정({changes: []})이
  // 되어 고친 문구가 저장되지 않았다(구조 편집이 행의 saved_text 를 그때의 초안으로 바꿔 두기 때문).
  const out = path.join(root, '.state/whitebox-editor');
  fs.mkdirSync(out, {
    recursive: true
  });
  const server = await startServer({
    script: 'run_review_browser.py',
    dir: fs.mkdtempSync(path.join(out, 'undo-')),
    polls: 300
  });
  let browser;
  const errors = [];
  try {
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
    await page.route('**/api/videos/*/review', r => r.fulfill({
      json: {
        dictionary_version: 'qa',
        items: r.request().postDataJSON().segments.map(s => ({
          ...s,
          issues: []
        }))
      }
    }));
    await page.addInitScript(value => localStorage.setItem('bangul-ui-theme', value), theme);
    await page.goto(server.url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    await page.locator('#edit').click();
    await page.locator('#subtitle-rows textarea').nth(5).fill('여섯 번째 자막을 사용자가 고침');
    await page.evaluate(() => SegmentEditor.merge(state.result.segments[0].id, 1));
    await page.getByRole('button', {
      name: '확인하고 초안에 적용',
      exact: true
    }).click();
    await expect(page.locator('.segment')).toHaveCount(23);
    await page.getByRole('button', {
      name: '구간 편집 실행 취소',
      exact: true
    }).click();
    await expect(page.locator('.segment')).toHaveCount(24);
    const bodies = [];
    page.on('request', request => {
      if (request.method() === 'PUT') bodies.push(request.postDataJSON());
    });
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing);
    expect(bodies).toHaveLength(1);
    expect(bodies[0].changes.map(change => change.text)).toEqual(['여섯 번째 자막을 사용자가 고침']);
    expect(await page.evaluate(() => state.result.segments[5].saved_text)).toBe('여섯 번째 자막을 사용자가 고침');
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    stopServer(server);
  }
});
for (const theme of ['light', 'dark']) test(`actual edit controls preserve source mapping through merge and split (${theme})`, async () => {
  const out = path.join(root, '.state/whitebox-editor');
  fs.mkdirSync(out, {
    recursive: true
  });
  const dir = fs.mkdtempSync(path.join(out, 'fixture-'));
  const server = await startServer({
    script: 'run_review_browser.py',
    dir,
    polls: 300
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
    page.on('pageerror', e => errors.push(String(e)));
    await page.route('**/api/videos/*/review', r => {
      const d = r.request().postDataJSON();
      return r.fulfill({
        json: {
          dictionary_version: 'qa',
          items: d.segments.map(s => ({
            ...s,
            issues: []
          }))
        }
      });
    });
    await page.addInitScript(value => localStorage.setItem('bangul-ui-theme', value), theme);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    const original = await page.evaluate(() => JSON.stringify(state.result.original_segments));
    await page.locator('#compare').click();
    await expect(page.locator('#diff-prev')).toBeDisabled();
    await expect(page.locator('#diff-next')).toBeDisabled();
    await page.locator('#close-compare').click();
    // 두 번 분할하고 두 번 병합한다. 취소하면 저장된 행으로 돌아가야 한다.
    await page.locator('#edit').click();
    for (const [stamp, point] of [['00:00:01.000', 8], ['00:00:00.500', 3]]) {
      const row = page.locator('.segment').first();
      await row.locator('.segment-menu summary').click();
      await row.locator('.segment-menu').getByRole('button', {
        name: '자막 분할',
        exact: true
      }).click();
      await page.getByRole('textbox', {
        name: '텍스트 분할 위치'
      }).evaluate((e, p) => {
        e.setSelectionRange(p, p);
        e.dispatchEvent(new Event('select'));
      }, point);
      await page.getByRole('textbox', {
        name: '분할 시각',
        exact: true
      }).fill(stamp);
      await page.getByRole('button', {
        name: '분할 미리보기',
        exact: true
      }).click();
      await page.getByRole('button', {
        name: '확인하고 초안에 적용',
        exact: true
      }).click();
    }
    await expect(page.locator('.segment')).toHaveCount(26);
    for (let i = 0; i < 2; i++) {
      const row = page.locator('.segment').first();
      await row.locator('.segment-menu summary').click();
      await row.locator('.segment-menu').getByRole('button', {
        name: '다음과 병합',
        exact: true
      }).click();
      await page.getByRole('button', {
        name: '확인하고 초안에 적용',
        exact: true
      }).click();
    }
    await expect(page.locator('.segment')).toHaveCount(24);
    const last = page.locator('.segment').last();
    await last.locator('.segment-menu summary').click();
    await last.locator('.segment-menu').getByRole('button', {
      name: '다음과 병합',
      exact: true
    }).click();
    await expect(page.locator('#toast')).toContainText('인접 자막이 없습니다');
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    await expect(page.locator('#edit')).toBeVisible();
    await page.locator('#edit').click();
    await expect(page.locator('#save')).toBeDisabled();
    const first = page.locator('.segment').first();
    await first.locator('.segment-menu summary').click();
    await first.locator('.segment-menu').getByRole('button', {
      name: '이전과 병합',
      exact: true
    }).click();
    await expect(page.locator('#toast')).toContainText('인접 자막이 없습니다');
    await first.getByRole('button', {
      name: '다음과 병합',
      exact: true
    }).click();
    await page.getByRole('button', {
      name: '확인하고 초안에 적용',
      exact: true
    }).click();
    await expect(page.locator('.segment')).toHaveCount(23);
    await page.locator('.segment').first().locator('.segment-menu summary').click();
    await page.locator('.segment').first().locator('.segment-menu').getByRole('button', {
      name: '다음과 병합',
      exact: true
    }).click();
    await page.getByRole('button', {
      name: '확인하고 초안에 적용',
      exact: true
    }).click();
    await expect(page.locator('.segment')).toHaveCount(22);
    await page.getByRole('button', {
      name: '구간 편집 실행 취소',
      exact: true
    }).click();
    await expect(page.locator('.segment')).toHaveCount(23);
    const merged = page.locator('.segment').first();
    await merged.locator('.segment-menu summary').click();
    await merged.locator('.segment-menu').getByRole('button', {
      name: '자막 분할',
      exact: true
    }).click();
    await page.getByRole('button', {
      name: '분할 미리보기',
      exact: true
    }).click();
    await expect(page.locator('#toast')).toContainText('문구 내부');
    const box = page.getByRole('textbox', {
      name: '텍스트 분할 위치'
    });
    await box.evaluate(e => {
      e.setSelectionRange(5, 5);
      e.dispatchEvent(new Event('select'));
    });
    await page.getByRole('textbox', {
      name: '분할 시각',
      exact: true
    }).fill('00:00:02.500');
    await page.getByRole('button', {
      name: '분할 미리보기',
      exact: true
    }).click();
    await page.getByRole('button', {
      name: '확인하고 초안에 적용',
      exact: true
    }).click();
    await expect(page.locator('.segment')).toHaveCount(24);
    const failSave = route => route.fulfill({
      status: 500,
      json: {
        detail: '검사용 저장 실패'
      }
    });
    await page.route('**/api/videos/*/subtitles', failSave);
    await page.locator('#save').click();
    await expect(page.locator('#toast')).toContainText('검사용 저장 실패');
    await expect(page.locator('#save')).toBeVisible();
    await expect(page.locator('.segment')).toHaveCount(24);
    await page.unroute('**/api/videos/*/subtitles', failSave);
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing);
    await page.reload();
    await page.waitForFunction(() => state.result?.structure_edited && !state.busy);
    await page.locator('#compare').click();
    await expect(page.locator('#compare-dialog')).toBeVisible();
    const row = page.locator('#diff-body .diff-row').first();
    expect(await row.evaluate(e => [JSON.parse(e.dataset.originalIds).length, JSON.parse(e.dataset.savedIds).length])).toEqual([2, 2]);
    expect(await page.evaluate(() => JSON.stringify(state.result.original_segments))).toBe(original);
    await expect(page.locator('#diff-next')).toBeEnabled();
    await page.locator('#diff-next').click();
    await expect(page.locator('.diff-row.target')).toHaveCount(1);
    await page.locator('#view-recognition').click();
    await expect(page.locator('#recognition-dialog')).toBeVisible();
    await page.locator('#close-recognition').click();
    await page.locator('#close-compare').click();
    await expect(page.locator('#player-content')).toBeVisible();   // 영상은 기본으로 펼쳐져 있다
    await expect(page.locator('#cc-toggle')).toBeEnabled();
    await page.locator('#cc-toggle').click();
    await expect(page.locator('#cc-toggle')).toHaveAttribute('aria-pressed', 'false');
    await page.locator('#edit').click();
    const before = await page.locator('.segment textarea').first().inputValue();
    await page.locator('.segment textarea').first().fill('취소할 수정');
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    await page.locator('#edit').click();
    await expect(page.locator('.segment textarea').first()).toHaveValue(before);
    await page.locator('#cancel').click();
    for (const [id, marker] of [['txt', '작업'], ['srt', '-->'], ['vtt', 'WEBVTT'], ['smi', '<SAMI>']]) {
      await page.locator('#download-toggle').click();
      const download = page.waitForEvent('download');
      await page.locator('#download-' + id).click();
      const file = await download;
      expect(await fs.promises.readFile(await file.path(), 'utf8')).toContain(marker);
    }
    await page.locator('#download-toggle').click();
    await page.locator('#smi-encoding').selectOption('cp949');
    const legacy = page.waitForEvent('download');
    await page.locator('#download-smi').click();
    expect(new TextDecoder('euc-kr').decode(await fs.promises.readFile(await (await legacy).path()))).toContain('작업');
    await page.locator('#batch-download-start').click();
    await page.locator('[data-batch-format="srt"]').click();
    await expect(page.locator('#batch-download-dialog')).toBeVisible();
    const zip = page.waitForEvent('download', {
      timeout: 60000
    });
    await page.locator('#batch-confirm-submit').click();
    const zipFile = await zip;
    expect((await fs.promises.readFile(await zipFile.path())).subarray(0, 2).toString()).toBe('PK');
    cp.execFileSync(process.env.BANGUL_TEST_PYTHON || 'python', ['-c', "import sys,zipfile; z=zipfile.ZipFile(sys.argv[1]); files=[n for n in z.namelist() if n.endswith('.srt')]; assert len(files)==2; assert all(b'-->' in z.read(n) for n in files)", await zipFile.path()]);
    // 겹치는 시간은 거부된다. 올바른 시간 수정으로 틈을 만들어 연결 없는 추가 자막을 넣는다.
    await page.locator('#edit').click();
    let editRow = page.locator('.segment').first();
    await editRow.locator('.segment-menu summary').click();
    await editRow.locator('.segment-menu').getByRole('button', {
      name: '시간 수정',
      exact: true
    }).click();
    await page.getByRole('textbox', {
      name: '종료 시각',
      exact: true
    }).fill('00:00:03.000');
    await page.getByRole('button', {
      name: '시간 수정 미리보기',
      exact: true
    }).click();
    await expect(page.locator('.segment-dialog [role="alert"]')).toContainText('겹');
    await page.getByRole('textbox', {
      name: '종료 시각',
      exact: true
    }).fill('00:00:01.500');
    await page.getByRole('button', {
      name: '시간 수정 미리보기',
      exact: true
    }).click();
    await page.getByRole('button', {
      name: '확인하고 초안에 적용',
      exact: true
    }).click();
    editRow = page.locator('.segment').first();
    await editRow.locator('.segment-menu summary').click();
    await editRow.locator('.segment-menu').getByRole('button', {
      name: '뒤에 추가',
      exact: true
    }).click();
    await page.getByRole('textbox', {
      name: '추가할 자막 문구'
    }).fill('새로 추가한 자막');
    await page.getByRole('textbox', {
      name: '시작 시각',
      exact: true
    }).fill('00:00:01.600');
    await page.getByRole('textbox', {
      name: '종료 시각',
      exact: true
    }).fill('00:00:02.000');
    await page.getByRole('button', {
      name: '추가 미리보기',
      exact: true
    }).click();
    await page.getByRole('button', {
      name: '확인하고 초안에 적용',
      exact: true
    }).click();
    await expect(page.locator('#subtitle-rows .segment')).toHaveCount(25);
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing);
    await page.locator('#compare').click();
    const unlinked = page.locator('#diff-body .diff-row[data-original-ids="[]"]');
    await expect(unlinked).toContainText('새로 추가한 자막');
    await page.locator('#close-compare').click();
    await page.reload();
    await page.waitForFunction(() => state.result?.segments?.length === 25 && !state.busy);
    // 통제된 성공·실패 응답으로 동적으로 생기는 다시 인식 버튼을 돌린다.
    let retryMode = 'failure',
      retryCancels = 0;
    await page.route('**/api/videos/*/clip-retry', r => r.fulfill({
      json: retryMode === 'failure' ? {
        id: 'fixture',
        status: 'failed',
        error: '검사용 재인식 오류'
      } : {
        id: 'fixture',
        status: 'queued'
      }
    }));
    await page.route('**/api/clip-retries/*', r => r.fulfill({
      json: {
        id: 'fixture',
        status: 'completed',
        result: {
          candidate: '재인식 후보 문구',
          context: '합성 문맥'
        }
      }
    }));
    await page.route('**/api/clip-retries/*/cancel', r => {
      retryCancels++;
      return r.fulfill({
        json: {
          id: 'fixture',
          status: 'cancelled'
        }
      });
    });
    await page.locator('#edit').click();
    // 저장된 분할·병합 자막은 draft: id 를 유지한다. 새로고침 뒤에도 다른 저장 자막처럼 다시 인식할 수 있어야 한다.
    const savedStructural = page.locator('#subtitle-rows .segment').first(),
      savedId = await savedStructural.getAttribute('data-segment');
    expect(savedId).toMatch(/^draft:/);
    const structuralRequest = page.waitForRequest(r => r.url().endsWith('/clip-retry') && r.method() === 'POST');
    await savedStructural.locator('.segment-menu summary').click();
    await savedStructural.locator('.segment-menu').getByRole('button', {
      name: '구간 다시 인식',
      exact: true
    }).click();
    expect((await structuralRequest).postDataJSON().segment_id).toBe(savedId);
    await expect(page.locator('.segment-dialog [role="status"]')).toContainText('검사용 재인식 오류');
    await page.locator('.segment-dialog').getByRole('button', {
      name: '닫기',
      exact: true
    }).click();
    async function openRetry() {
      const current = page.locator('#subtitle-rows .segment').last(),
        menu = current.locator('.segment-menu');
      if (!(await menu.evaluate(e => e.open))) await menu.locator('summary').click();
      await menu.getByRole('button', {
        name: '구간 다시 인식',
        exact: true
      }).click();
    }
    await openRetry();
    await expect(page.locator('.segment-dialog [role="status"]')).toContainText('검사용 재인식 오류');
    await page.locator('.segment-dialog').getByRole('button', {
      name: '닫기',
      exact: true
    }).click();
    retryMode = 'pending';
    const queued = page.waitForResponse(r => r.url().endsWith('/clip-retry') && r.request().method() === 'POST');
    await openRetry();
    await queued;
    await page.locator('.segment-dialog').getByRole('button', {
      name: '닫기',
      exact: true
    }).click();
    await expect.poll(() => retryCancels).toBe(1);
    retryMode = 'success';
    await openRetry();
    const candidate = page.getByRole('textbox', {
      name: '다시 인식한 후보'
    });
    await expect(candidate).toHaveValue('재인식 후보 문구');
    await candidate.fill('수정한 재인식 후보');
    await page.getByRole('button', {
      name: '후보 미리보기',
      exact: true
    }).click();
    await page.getByRole('button', {
      name: '확인하고 초안에 적용',
      exact: true
    }).click();
    await expect(page.locator('#subtitle-rows .segment textarea').last()).toHaveValue('수정한 재인식 후보');
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    await page.locator('#edit').click();
    const emojiRow = page.locator('#subtitle-rows .segment').last();
    await emojiRow.locator('textarea').fill('A😀BC');
    await emojiRow.locator('.segment-menu summary').click();
    await emojiRow.locator('.segment-menu').getByRole('button', {
      name: '자막 분할',
      exact: true
    }).click();
    await page.getByRole('textbox', {
      name: '텍스트 분할 위치'
    }).evaluate(e => {
      e.setSelectionRange(2, 2);
      e.dispatchEvent(new Event('select'));
    });
    await page.getByRole('textbox', {
      name: '분할 시각',
      exact: true
    }).fill('00:00:58.000');
    await page.getByRole('button', {
      name: '분할 미리보기',
      exact: true
    }).click();
    await expect(page.locator('#toast')).toContainText('문자 중간');
    await page.getByRole('textbox', {
      name: '분할 시각',
      exact: true
    }).fill('00:00:99.000');
    await page.getByRole('button', {
      name: '분할 미리보기',
      exact: true
    }).click();
    await expect(page.locator('#toast')).toContainText('HH:MM:SS.mmm');
    await page.locator('.segment-dialog').getByRole('button', {
      name: '닫기',
      exact: true
    }).click();
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    // 동적 사전 제안과 저장 후 학습 동작은 대체(stub) API 를 쓴다.
    await page.route('**/api/videos/*/review', r => {
      const d = r.request().postDataJSON();
      return r.fulfill({
        json: {
          dictionary_version: 'qa',
          items: d.segments.map(s => ({
            ...s,
            issues: s.text === '작업 전 테스트' ? [{
              source: 'dictionary',
              start: 0,
              end: 2,
              original: '작업',
              suggestion: '업무',
              change: {
                start: 0,
                end: 2,
                replacement: '업무'
              }
            }] : []
          }))
        }
      });
    });
    await page.route('**/api/videos/*/dictionary-candidates', r => r.fulfill({
      json: {
        dictionary_version: 'qa',
        omitted: 0,
        candidates: [{
          incorrect: '작업',
          correct: '업무',
          before: '작업 전 테스트',
          after: '업무 전 테스트'
        }]
      }
    }));
    let registrations = 0;
    await page.route('**/api/videos/*/dictionary-register', r => {
      registrations++;
      return r.fulfill(registrations === 1 ? {
        status: 503,
        json: {
          detail: '검사용 사전 오류'
        }
      } : {
        json: {
          added: 1
        }
      });
    });
    await page.locator('#edit').click();
    const input = page.locator('#subtitle-rows .segment textarea').last();
    await input.fill('작업 전 테스트');
    const hint = page.locator('#subtitle-rows .segment').last().locator('.review-hint');
    await expect(hint).toBeVisible({
      timeout: 30000
    });
    await hint.click();
    await expect(input).toHaveValue('업무 전 테스트');
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing);
    const learning = page.locator('#dictionary-learning');
    await expect(learning).toBeVisible();
    await expect(learning.getByRole('button', {
      name: '선택 항목 추가'
    })).toBeDisabled();
    await learning.locator('input[type="checkbox"]').check();
    await learning.getByRole('button', {
      name: '선택 항목 추가'
    }).click();
    await expect(learning).toContainText('검사용 사전 오류');
    await learning.getByRole('button', {
      name: '다시 확인'
    }).click();
    await learning.locator('input[type="checkbox"]').check();
    await learning.getByRole('button', {
      name: '선택 항목 추가'
    }).click();
    await expect(learning).toContainText('사전에 1개 추가했습니다');
    await learning.getByRole('button', {
      name: '닫기'
    }).click();
    await expect(learning).toBeHidden();
    await page.locator('#edit').click();
    await page.locator('#subtitle-rows .segment textarea').last().fill('다른 수정 문구');
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing);
    await expect(learning).toBeVisible();
    await learning.getByRole('button', {
      name: '넘어가기'
    }).click();
    await expect(learning).toBeHidden();
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    stopServer(server);
  }
});
for (const theme of ['light', 'dark']) test(`find and replace changes only the chosen places in the draft (${theme})`, async () => {
  // 찾아 바꾸기(find-replace.js): 수정 모드에서만 열리고, 한 곳 바꾸기·체크한 곳만 모두 바꾸기·실행 취소가
  // 초안(state.draft)에만 들어가며, '변경 저장'의 PUT 본문 changes 로 그대로 저장되는지 고정한다.
  const out = path.join(root, '.state/whitebox-editor');
  fs.mkdirSync(out, {
    recursive: true
  });
  const server = await startServer({
    script: 'run_review_browser.py',
    dir: fs.mkdtempSync(path.join(out, 'find-')),
    polls: 300
  });
  let browser;
  const errors = [];
  try {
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
    await page.route('**/api/videos/*/review', r => r.fulfill({
      json: {
        dictionary_version: 'qa',
        items: r.request().postDataJSON().segments.map(s => ({
          ...s,
          issues: []
        }))
      }
    }));
    await page.route('**/api/videos/*/dictionary-candidates', r => r.fulfill({
      json: {
        dictionary_version: 'qa',
        omitted: 0,
        candidates: []
      }
    }));
    await page.addInitScript(value => localStorage.setItem('bangul-ui-theme', value), theme);
    await page.goto(server.url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    const bar = page.locator('#find-replace'),
      open = page.locator('#find-replace-open'),
      count = page.locator('#find-count'),
      boxes = page.locator('#subtitle-rows .segment textarea');
    await expect(open).toBeHidden();
    await page.locator('#edit').click();
    await expect(open).toBeVisible();
    await boxes.nth(1).fill('용수땜에 물을 채웁니다.');
    await boxes.nth(3).fill('땜처럼 막고 땜 위로 걷습니다.');
    await boxes.nth(6).fill('배관 땜질을 합니다.');
    await boxes.nth(6).press('Control+h');
    await expect(bar).toBeVisible();
    await expect(page.locator('#find-text')).toBeFocused();
    await page.locator('#find-text').fill('땜');
    await page.locator('#replace-text').fill('댐');
    await expect(count).toHaveText('1/4');
    await expect(page.locator('.segment.find-match')).toHaveCount(3);
    const second = await page.evaluate(() => state.result.segments[1].id);
    await expect(page.locator('.segment.find-current')).toHaveAttribute('data-segment', second);
    await page.locator('#find-text').press('Enter');
    await expect(count).toHaveText('2/4');
    await page.locator('#replace-one').click();
    await expect(boxes.nth(3)).toHaveValue('댐처럼 막고 땜 위로 걷습니다.');
    await expect(count).toHaveText('2/3');
    await page.screenshot({
      path: path.join(out, theme + '-find-bar.png')
    });
    // 모두 바꾸기: 세 곳 중 '땜질'은 체크를 풀고 두 곳만 바꾼다.
    await page.locator('#replace-all').click();
    const dialog = page.locator('.find-replace-dialog');
    await expect(dialog.locator('.find-item')).toHaveCount(3);
    await expect(dialog.getByRole('button', {
      name: '선택한 3곳 바꾸기'
    })).toBeVisible();
    await page.screenshot({
      path: path.join(out, theme + '-find-dialog.png')
    });
    await dialog.locator('.find-item').filter({
      hasText: '땜질'
    }).locator('input').uncheck();
    await dialog.getByRole('button', {
      name: '선택한 2곳 바꾸기'
    }).click();
    await expect(dialog).toHaveCount(0);
    await expect(boxes.nth(1)).toHaveValue('용수댐에 물을 채웁니다.');
    await expect(boxes.nth(3)).toHaveValue('댐처럼 막고 댐 위로 걷습니다.');
    await expect(boxes.nth(6)).toHaveValue('배관 땜질을 합니다.');
    await expect(count).toHaveText('1/1');
    await expect(page.locator('#toast')).toContainText('2곳을 바꿨습니다');
    // 실행 취소는 마지막 모두 바꾸기만 되돌린다(한 곳 바꾸기는 남는다).
    await page.locator('#replace-undo').click();
    await expect(boxes.nth(1)).toHaveValue('용수땜에 물을 채웁니다.');
    await expect(boxes.nth(3)).toHaveValue('댐처럼 막고 땜 위로 걷습니다.');
    await expect(page.locator('#replace-undo')).toBeDisabled();
    await page.locator('#replace-all').click();
    await dialog.locator('.find-item').filter({
      hasText: '땜질'
    }).locator('input').uncheck();
    await dialog.getByRole('button', {
      name: '선택한 2곳 바꾸기'
    }).click();
    await expect(dialog).toHaveCount(0);
    await page.locator('#find-text').press('Escape');
    await expect(bar).toBeHidden();
    await expect(page.locator('.segment.find-match')).toHaveCount(0);
    await expect(open).toBeFocused();
    // 좁은 화면에서도 막대가 가로로 넘치지 않는다.
    await open.click();
    await page.setViewportSize({
      width: 390,
      height: 844
    });
    expect(await bar.evaluate(e => e.scrollWidth <= e.clientWidth + 1 && e.getBoundingClientRect().right <= innerWidth + 1)).toBe(true);
    await page.screenshot({
      path: path.join(out, theme + '-find-narrow.png')
    });
    await page.setViewportSize({
      width: 1440,
      height: 900
    });
    const bodies = [];
    page.on('request', request => {
      if (request.method() === 'PUT') bodies.push(request.postDataJSON());
    });
    await page.locator('#save').click();
    await page.waitForFunction(() => !state.busy && !state.editing);
    expect(bodies).toHaveLength(1);
    expect(bodies[0].changes.map(change => change.text)).toEqual(['용수댐에 물을 채웁니다.', '댐처럼 막고 댐 위로 걷습니다.', '배관 땜질을 합니다.']);
    await expect(bar).toBeHidden();
    await expect(open).toBeHidden();
    // 수정 모드가 아니면 Ctrl+F 를 가로채지 않는다.
    await page.locator('#subtitle-body').press('Control+f');
    await expect(bar).toBeHidden();
    expect(errors).toEqual([]);
  } finally {
    if (browser) await browser.close();
    stopServer(server);
  }
});
