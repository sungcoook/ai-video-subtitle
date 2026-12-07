// 자막 편집기 화이트박스 검사.
// 실제 편집 버튼으로 분할·병합·취소, 시간 수정(겹침 거부), 연결 없는 추가, 구간 다시 인식, 사전 제안·저장 후 학습을 거치며
// 원문 대응(source mapping)이 유지되는지 고정한다.
// 과거 결함: 분할·병합으로 만든 자막(draft: 접두사)은 저장 후에도 구간 다시 인식이 막혔다.
// 라이트·다크 두 테마에서 같은 검사를 돌려 테마와 무관하게 같은 동작인지 확인한다.
// 이 파일의 test 3개(테마마다): 구조 편집을 모두 실행 취소해도 문구 수정은 저장되는지(회귀),
// 편집 버튼 전체 흐름(분할·병합·저장 실패·대조·다운로드·시간 수정·추가·다시 인식·사전 학습), 찾아 바꾸기.
// 서버: run_review_browser.py(재인식·사전 API 는 route 로 대체). 완료 작업 2개(review-a·b), 각 2.5초짜리 자막 24개.
// fixture: support/server.cjs(서버·root), support/browser.cjs(Chrome·용어 검토 가짜 응답·테마).
// 산출물: 찾아 바꾸기 스크린샷을 .state/whitebox-editor/ 에 남긴다(눈으로 확인용, 비교하지 않음).
// Playwright 프로젝트: whitebox(playwright.config.cjs). 실행: tests 폴더에서 npx playwright test --project whitebox whitebox-editor
//   (BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, tests/README.md 의 브라우저 검사 조건 참고).
'use strict';

const fs = require('node:fs'); // 내려받은 파일 읽기, 스크린샷 폴더
const path = require('node:path');
const cp = require('node:child_process'); // 받은 ZIP 을 Python zipfile 로 검사
const {test, expect} = require('playwright/test');
const {root, startServer, stopServer} = require('./support/server.cjs');
const {DESKTOP, launchChrome, stubReview, useTheme} = require('./support/browser.cjs');
const out = path.join(root, '.state/whitebox-editor');
fs.mkdirSync(out, {recursive: true});
for (const theme of ['light', 'dark']) test(`undoing every structure edit still saves the text edits (${theme})`, async () => {
  // 회귀: 문구를 고치고 병합한 뒤 실행 취소로 구조를 처음과 같게 되돌리면 저장 본문이 빈 수정({changes: []})이
  // 되어 고친 문구가 저장되지 않았다(구조 편집이 행의 saved_text 를 그때의 초안으로 바꿔 두기 때문).
  const server = await startServer({script: 'run_review_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    await stubReview(page);
    await useTheme(page, theme);
    await page.goto(server.url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    await page.locator('#edit').click();
    await page.locator('#subtitle-rows textarea').nth(5).fill('여섯 번째 자막을 사용자가 고침');
    // 메뉴를 거치지 않고 segment-editor.js 의 전역 SegmentEditor.merge 로 1·2번째 자막 병합 창을 바로 연다.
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
    // 저장 요청(PUT .../subtitles) 본문을 모아, 고친 문구 하나만 changes 에 실렸는지 본다.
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
    await stopServer(server);
  }
});
// 편집기 전체 흐름. 구조 편집(분할·병합)을 거쳐 저장해도 원문 자막(original_segments)은 그대로이고,
// 저장 자막과 원문의 대응(diff 행의 originalIds·savedIds)이 유지되는지가 중심이다. 그 밖의 편집 동작도 이어서 지난다.
for (const theme of ['light', 'dark']) test(`actual edit controls preserve source mapping through merge and split (${theme})`, async () => {
  const server = await startServer({script: 'run_review_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    const url = server.url;
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    await stubReview(page);
    await useTheme(page, theme);
    await page.goto(url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme);
    // 원문 자막을 문자열로 떠 두고 끝에서 비교한다. 아직 수정이 없으니 대조 창의 차이 이동 버튼은 둘 다 꺼진다.
    const original = await page.evaluate(() => JSON.stringify(state.result.original_segments));
    await page.locator('#compare').click();
    await expect(page.locator('#diff-prev')).toBeDisabled();
    await expect(page.locator('#diff-next')).toBeDisabled();
    await page.locator('#close-compare').click();
    // 두 번 분할하고 두 번 병합한다. 취소하면 저장된 행으로 돌아가야 한다.
    await page.locator('#edit').click();
    // 첫 자막(0~2.5초)을 1초·8번째 글자에서, 다시 그 앞부분을 0.5초·3번째 글자에서 나눈다 → 24 + 2 = 26행.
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
        // 커서를 p 번째 글자 뒤에 두고 select 이벤트로 화면에 분할 위치를 알린다.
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
    // 첫 행을 '다음과 병합'으로 두 번 합쳐 26 → 24행으로 되돌린다.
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
    // 마지막 행의 '다음과 병합'은 대상이 없어 알림만 띄운다. 취소(확인 창 수락)하면 저장된 24행으로 돌아간다.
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
    // 바뀐 것이 없으면 저장 버튼은 꺼져 있다. 첫 행의 '이전과 병합'도 대상이 없다.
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
    // 병합 두 번(24 → 22) 뒤 실행 취소는 마지막 한 번만 되돌린다(23).
    await expect(page.locator('.segment')).toHaveCount(22);
    await page.getByRole('button', {
      name: '구간 편집 실행 취소',
      exact: true
    }).click();
    await expect(page.locator('.segment')).toHaveCount(23);
    // 합친 첫 행(0~5초)을 다시 나눈다. 커서를 고르지 않고 미리보기하면 '문구 내부'를 고르라는 알림이 뜬다.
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
    // 첫 저장은 500 으로 실패시킨다. 알림이 보이고 편집 모드와 초안(24행)이 그대로 남아야 한다. route 를 풀고 다시 저장한다.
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
    // 새로 고침 뒤에도 구조 편집 표시가 남고, 대조 첫 행은 원문 2개 ↔ 저장 2개로 대응한다
    // (병합 후 다시 분할했으므로 원문 0·1번 두 자막이 저장 두 자막과 묶인다). 원문 자막은 처음과 같아야 한다.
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
    // 대조 창에서 원래 인식 결과 보기 창을 열고 닫는다.
    await page.locator('#view-recognition').click();
    await expect(page.locator('#recognition-dialog')).toBeVisible();
    await page.locator('#close-recognition').click();
    await page.locator('#close-compare').click();
    await expect(page.locator('#player-content')).toBeVisible();   // 영상은 기본으로 펼쳐져 있다
    await expect(page.locator('#cc-toggle')).toBeEnabled();
    // 자막 표시(CC) 버튼을 누르면 꺼짐(aria-pressed false)으로 바뀐다.
    await page.locator('#cc-toggle').click();
    await expect(page.locator('#cc-toggle')).toHaveAttribute('aria-pressed', 'false');
    // 편집 취소는 고친 문구를 버린다. 다시 편집을 열면 원래 값이다.
    await page.locator('#edit').click();
    const before = await page.locator('.segment textarea').first().inputValue();
    await page.locator('.segment textarea').first().fill('취소할 수정');
    page.once('dialog', d => d.accept());
    await page.locator('#cancel').click();
    await page.locator('#edit').click();
    await expect(page.locator('.segment textarea').first()).toHaveValue(before);
    await page.locator('#cancel').click();
    // 단일 영상 다운로드 4형식: 형식마다 그 형식임을 알 수 있는 표식(TXT 는 자막 본문 '작업')이 들어 있어야 한다.
    for (const [id, marker] of [['txt', '작업'], ['srt', '-->'], ['vtt', 'WEBVTT'], ['smi', '<SAMI>']]) {
      await page.locator('#download-toggle').click();
      const download = page.waitForEvent('download');
      await page.locator('#download-' + id).click();
      const file = await download;
      expect(await fs.promises.readFile(await file.path(), 'utf8')).toContain(marker);
    }
    await page.locator('#download-toggle').click();
    // SMI 를 cp949 로 받으면 EUC-KR 로 풀어야 한글이 읽힌다(옛 재생기 호환용 인코딩).
    await page.locator('#smi-encoding').selectOption('cp949');
    const legacy = page.waitForEvent('download');
    await page.locator('#download-smi').click();
    expect(new TextDecoder('euc-kr').decode(await fs.promises.readFile(await (await legacy).path()))).toContain('작업');
    // 일괄 SRT ZIP: 파일 앞 2바이트가 ZIP 표식 'PK' 이고, 안에 시각 줄('-->')이 있는 .srt 가 영상 수(2개)만큼 있다.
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
    }).fill('00:00:03.000'); // 다음 자막(2.5초 시작)과 겹치는 종료 시각 → 오류 문구('겹')
    await page.getByRole('button', {
      name: '시간 수정 미리보기',
      exact: true
    }).click();
    await expect(page.locator('.segment-dialog [role="alert"]')).toContainText('겹');
    await page.getByRole('textbox', {
      name: '종료 시각',
      exact: true
    }).fill('00:00:01.500'); // 겹치지 않게 줄여 1.5~(다음 시작) 사이에 틈을 만든다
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
    // 틈(1.6~2.0초)에 새 자막을 넣으면 25행. 저장 뒤 대조에서 원문과 연결 없는 행(data-original-ids="[]")으로 보인다.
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
    // retryMode: 다시 인식 요청에 줄 응답(failure → 바로 실패, pending → 대기, success → 대기 후 조회 시 완료).
    // retryCancels: 창을 닫을 때 보낸 취소 요청 수. 조회(GET clip-retries/*)는 언제나 완료 후보를 돌려준다.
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
    // 마지막 행(새로 추가한 자막)의 메뉴를 열어(이미 열려 있으면 그대로) '구간 다시 인식'을 누른다.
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
    // 대기 중에 창을 닫으면 서버에 취소를 한 번 보내야 한다(백그라운드 재인식이 남지 않게).
    retryMode = 'pending';
    const queued = page.waitForResponse(r => r.url().endsWith('/clip-retry') && r.request().method() === 'POST');
    await openRetry();
    await queued;
    await page.locator('.segment-dialog').getByRole('button', {
      name: '닫기',
      exact: true
    }).click();
    await expect.poll(() => retryCancels).toBe(1);
    // 성공: 후보 문구를 고쳐 미리보기 → 초안에 적용하면 그 행 값이 바뀐다.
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
    // 분할 입력 검사: 'A😀BC' 의 2번째 UTF-16 위치는 이모지(서로게이트 쌍) 가운데라 '문자 중간' 오류,
    // 99초처럼 형식에 맞지 않는 시각은 'HH:MM:SS.mmm' 형식 안내가 나와야 한다.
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
    // 검토: '작업 전 테스트' 문구에만 '작업 → 업무' 사전 제안을 단다. 학습 후보: 같은 교정 한 건.
    // 등록: 첫 요청은 503, 두 번째는 1개 추가 성공.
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
    // 문구를 입력하면 검토 힌트가 뜨고(검토 요청은 입력 뒤 지연이 있어 30초까지 기다림), 누르면 제안대로 바뀐다.
    // 저장하면 사전 학습 패널이 뜬다: 고르기 전에는 추가 버튼이 꺼지고, 첫 등록 실패 → 다시 확인 → 재등록 성공.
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
    // 다음 저장에서도 학습 후보(가짜 응답은 항상 한 건)가 있으면 패널이 다시 뜨고, '넘어가기'로 닫힌다.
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
    await stopServer(server);
  }
});
for (const theme of ['light', 'dark']) test(`find and replace changes only the chosen places in the draft (${theme})`, async () => {
  // 찾아 바꾸기(find-replace.js): 수정 모드에서만 열리고, 한 곳 바꾸기·체크한 곳만 모두 바꾸기·실행 취소가
  // 초안(state.draft)에만 들어가며, '변경 저장'의 PUT 본문 changes 로 그대로 저장되는지 고정한다.
  const server = await startServer({script: 'run_review_browser.py', polls: 300});
  let browser;
  const errors = [];
  try {
    browser = await launchChrome();
    const page = await browser.newPage({viewport: DESKTOP});
    page.on('pageerror', e => errors.push(String(e)));
    await stubReview(page);
    // 학습 후보를 비워, 저장 뒤 사전 학습 패널이 뜨지 않게 한다(저장 본문만 본다).
    await page.route('**/api/videos/*/dictionary-candidates', r => r.fulfill({
      json: {
        dictionary_version: 'qa',
        omitted: 0,
        candidates: []
      }
    }));
    await useTheme(page, theme);
    await page.goto(server.url);
    await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
    const bar = page.locator('#find-replace'),
      open = page.locator('#find-replace-open'),
      count = page.locator('#find-count'),
      boxes = page.locator('#subtitle-rows .segment textarea');
    await expect(open).toBeHidden();
    await page.locator('#edit').click();
    await expect(open).toBeVisible();
    // 2·4·7번째 행에 '땜'을 넣는다: 1곳 + 2곳 + '땜질' 1곳 = 4곳, 3행. Ctrl+H 로 찾아 바꾸기 막대를 연다.
    await boxes.nth(1).fill('용수땜에 물을 채웁니다.');
    await boxes.nth(3).fill('땜처럼 막고 땜 위로 걷습니다.');
    await boxes.nth(6).fill('배관 땜질을 합니다.');
    await boxes.nth(6).press('Control+h');
    await expect(bar).toBeVisible();
    await expect(page.locator('#find-text')).toBeFocused();
    await page.locator('#find-text').fill('땜');
    await page.locator('#replace-text').fill('댐');
    // 현재/전체 = 1/4, 맞는 행 3개 강조, 현재 위치는 2번째 행. Enter 는 다음 위치(2/4 = 4번째 행 첫 '땜')로 간다.
    await expect(count).toHaveText('1/4');
    await expect(page.locator('.segment.find-match')).toHaveCount(3);
    const second = await page.evaluate(() => state.result.segments[1].id);
    await expect(page.locator('.segment.find-current')).toHaveAttribute('data-segment', second);
    await page.locator('#find-text').press('Enter');
    await expect(count).toHaveText('2/4');
    // 한 곳 바꾸기는 현재 위치만 바꾼다(남은 곳 3개, 현재 2번째).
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
    // 같은 모두 바꾸기를 다시 해 두고 Escape 로 막대를 닫는다. 강조가 사라지고 초점은 여는 버튼으로 돌아온다.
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
    // 390px(휴대폰 폭)에서 막대 안쪽 가로 스크롤이 없고 화면 오른쪽 밖으로 나가지 않는다(반올림 1px 허용).
    expect(await bar.evaluate(e => e.scrollWidth <= e.clientWidth + 1 && e.getBoundingClientRect().right <= innerWidth + 1)).toBe(true);
    await page.screenshot({
      path: path.join(out, theme + '-find-narrow.png')
    });
    // 데스크톱 크기로 돌린 뒤 저장한다. PUT 본문 changes 는 초안에서 바뀐 세 행의 지금 문구 그대로여야 한다
    // ('땜질' 행은 위에서 사용자가 직접 입력한 수정이라 바꾸지 않았어도 저장 대상이다). 저장하면 막대와 여는 버튼이 숨는다.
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
    await stopServer(server);
  }
});
