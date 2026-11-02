'use strict';

// 프런트엔드(frontend/*.js) 화이트박스 분기 검사.
// V8 블록 커버리지로 측정해 실행되지 않던 분기를 하나씩 지나가게 한다: 오류 응답, 연결 끊김, 저장소 거부,
// 키보드 경로, 구조 편집, 폴링, 늦게 도착한 응답 무시 등.
// 결함 회귀(F1~F11, docs/WHITE_BOX_TEST_PLAN.md): 연결 끊김·JSON 아닌 오류 본문의 한국어 문구(api·download·용어 검토·파형),
//   구조 편집 적용·실행 취소 후 초점, 늦은 일괄 ZIP 조회가 취소를 덮어쓰지 않음, 겹침 거부 문구, 요약 오류 문구,
//   MP4 상태 확인 실패 알림 1회.
// 서버: run_review_browser.py 등 합성 데이터 서버만 쓴다(격리된 임시 DB). 만들기 어려운 서버 상태는 page.route 로 흉내 낸다.
// 라이트·다크 두 테마에서 같은 검사를 돌린다.
const fs = require('node:fs'),
  path = require('node:path');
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
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '..'),
  out = path.join(root, '.state/whitebox-frontend');
const servers = {};
let browser;
// 데이터 종류·테마마다 서버를 따로 띄운다 — 한 테마에서 저장한 편집이 다른 테마 검사로 새지 않게.
async function server(kind, theme) {
  const key = kind + ':' + theme;
  if (servers[key]) return servers[key];
  fs.mkdirSync(out, {
    recursive: true
  });
  servers[key] = await startServer({
    script: `run_${kind}_browser.py`,
    dir: fs.mkdtempSync(path.join(out, kind + '-'))
  });
  return servers[key];
}
test.beforeAll(async () => {
  browser = await chromium.launch({
    channel: 'chrome',
    headless: true
  });
});
test.afterAll(async () => {
  if (browser) await browser.close();
  for (const s of Object.values(servers)) stopServer(s);
});
const fakeReview = r => {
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
};
// 검사마다 격리된 브라우저 문맥을 연다. `ready` 는 첫 묶음·결과를 기다리는 조건, `setup` 은 페이지 이동 전에 route 를 더할 수 있다.
async function open(kind, theme, {
  setup,
  ready = () => state.result?.segments?.length === 24,
  viewport = {
    width: 1440,
    height: 900
  },
  storage
} = {}) {
  const s = await server(kind, theme),
    context = await browser.newContext({
      viewport,
      reducedMotion: 'reduce',
      acceptDownloads: true
    }),
    page = await context.newPage(),
    errors = [];
  page.setDefaultTimeout(15000);
  page.on('pageerror', e => errors.push(String(e)));
  page.on('dialog', d => page.__dialog ? page.__dialog(d) : d.dismiss());
  await page.route('**/api/videos/*/review', fakeReview);
  await context.addInitScript(({
    theme,
    storage
  }) => {
    try {
      if (sessionStorage.getItem('qa-init')) return;
      sessionStorage.setItem('qa-init', '1');
      localStorage.setItem('bangul-ui-theme', theme);
      for (const [k, v] of Object.entries(storage || {})) v === null ? localStorage.removeItem(k) : localStorage.setItem(k, v);
    } catch {}
  }, {
    theme,
    storage
  });
  if (setup) await setup(page, s);
  await page.goto(s.url);
  await page.waitForFunction(() => state.config && !state.busy);
  await page.waitForFunction(ready);
  await page.waitForFunction(() => !state.busy);
  return {
    page,
    errors,
    context,
    url: s.url,
    dir: s.dir,
    dialog: fn => {
      page.__dialog = fn;
    }
  };
}
const toast = (page, text) => page.waitForFunction(t => document.querySelector('#toast').textContent.includes(t), text);
const token = page => page.evaluate(() => state.config.token);
async function step(page, url, mode) {
  const bid = await page.evaluate(() => state.batch.id),
    t = await token(page);
  const r = await page.request.post(`${url}/api/qa/generation-step?batch_id=${bid}&mode=${mode}`, {
    headers: {
      'X-Workspace-Token': t,
      Origin: url
    }
  });
  expect(r.ok()).toBe(true);
}
async function freshUpload(page, dir) {
  await page.locator('#new-batch').click();
  await page.waitForFunction(() => !state.batch && !state.busy);
  await page.locator('#files-input').setInputFiles(path.join(dir, 'review.mp4'));
  await page.waitForFunction(() => state.batch?.state === 'draft' && state.batch.jobs.length === 1 && !state.busy);
}
for (const theme of ['light', 'dark']) {
  test(`api errors, network failure and same-origin guard (${theme})`, async () => {
    const {
      page,
      errors,
      context
    } = await open('review', theme);
    try {
      // api(): JSON 아닌 500, 목록 detail(422), 연결 실패, 다른 origin 거부.
      await page.route('**/api/qa/html', r => r.fulfill({
        status: 500,
        contentType: 'text/html',
        body: '<h1>boom</h1>'
      }));
      await page.route('**/api/qa/list', r => r.fulfill({
        status: 422,
        json: {
          detail: [{
            loc: ['body'],
            msg: 'bad'
          }]
        }
      }));
      await page.route('**/api/qa/down', r => r.abort('connectionrefused'));
      const messages = await page.evaluate(async () => {
        const m = [];
        for (const p of ['/api/qa/html', '/api/qa/list', '/api/qa/down']) try {
          await api(p);
        } catch (e) {
          m.push(e.message);
        }
        try {
          appURL('https://example.invalid/x');
        } catch (e) {
          m.push(e.message);
        }
        return m;
      });
      expect(messages[0]).toBe('요청에 실패했습니다.');
      expect(messages[1]).toBe('요청 형식을 확인해주세요.');
      expect(messages[2]).toMatch(/서버에 연결하지 못했습니다/);
      expect(messages[3]).toContain('same-origin');
      // 취소된 요청은 AbortError 이름을 그대로 유지한다(취소를 무시하는 호출부가 이름으로 가린다).
      expect(await page.evaluate(async () => {
        const c = new AbortController();
        c.abort();
        try {
          await api('/api/config', {
            signal: c.signal
          });
        } catch (e) {
          return e.name;
        }
      })).toBe('AbortError');
      // download(): JSON 아닌 오류 본문도 읽을 수 있는 문구가 되어야 한다(회귀 F2: SyntaxError 문구가 새어 나왔다).
      await page.route('**/api/videos/*/download?*', r => r.fulfill({
        status: 502,
        contentType: 'text/html',
        body: '<html>bad gateway</html>'
      }), {
        times: 1
      });
      await page.locator('#download-toggle').click();
      await page.locator('#download-srt').click();
      await toast(page, '다운로드에 실패했습니다.');
      // 다운로드 중 연결 실패는 'Failed to fetch' 가 아니라 연결 문제로 읽힌다.
      await page.route('**/api/videos/*/download?*', r => r.abort('connectionrefused'), {
        times: 1
      });
      await page.locator('#download-toggle').click();
      await page.locator('#download-txt').click();
      await toast(page, '서버에 연결하지 못했습니다');
      // 모르는 형식·선택 없음은 요청 없이 거부한다.
      expect(await page.evaluate(async () => {
        let n = 0;
        const f = window.fetch;
        window.fetch = (...a) => {
          n++;
          return f(...a);
        };
        await download('exe');
        const s = state.selected;
        state.selected = null;
        await download('srt');
        state.selected = s;
        window.fetch = f;
        return n;
      })).toBe(0);
      // 저장 안 한 초안 + 확인 취소: 아무것도 내려받지 않는다.
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('미저장 초안');
      let asked = '';
      const dl = [];
      page.on('download', d => dl.push(d));
      page.__dialog = d => {
        asked = d.message();
        return d.dismiss();
      };
      await page.locator('#download-toggle').click();
      await page.locator('#download-vtt').click();
      expect(asked).toContain('저장되지 않은');
      expect(dl).toHaveLength(0);
      // SMI 는 고른 인코딩을 쓰고, 헤더가 없으면 기본 파일 이름을 쓴다.
      page.__dialog = d => d.accept();
      await page.route('**/api/videos/*/download?*', r => r.fulfill({
        status: 200,
        contentType: 'text/plain',
        body: 'x'
      }), {
        times: 1
      });
      await page.locator('#smi-encoding').selectOption('cp949');
      const req = page.waitForRequest('**/download?*');
      const file = page.waitForEvent('download');
      if (await page.locator('#download-menu').isHidden()) await page.locator('#download-toggle').click();
      await page.locator('#download-smi').click();
      expect((await req).url()).toContain('encoding=cp949');
      expect((await file).suggestedFilename()).toBe('subtitles.smi');
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`chapters panel asks again after a failed status request (${theme})`, async () => {
    // 목차 상태 요청이 실패해도 다시 묻는다(예전: '목차 상태를 확인하고 있습니다'에 멈추고 버튼도 꺼진 채).
    // 화면이 자막을 다 불러올 때까지 모든 요청을 실패시키고, 그 뒤에 새 요청이 오는지 본다.
    let failing = true,
      asked = 0;
    const setup = async page => {
      await page.route('**/api/videos/*/analysis', r => {
        if (r.request().method() !== 'GET') return r.continue();
        asked++;
        return failing ? r.abort('connectionrefused') : r.continue();
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      const before = asked;
      failing = false;
      await expect.poll(() => asked, {
        timeout: 10000
      }).toBeGreaterThan(before);
      await expect(page.locator('#analysis-status')).not.toContainText('서버에 연결하지 못했습니다');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`api refreshes a stale token once after a server restart (${theme})`, async () => {
    const {
      page,
      errors,
      context
    } = await open('review', theme);
    try {
      // 서버를 다시 켜면 토큰이 바뀐다: 옛 토큰 요청은 403, /api/config 는 새 토큰을 준다.
      // 예전에는 '새로고침' 안내로 끝나 저장하지 않은 편집이 사라졌다.
      const sent = [];
      await page.route('**/api/qa/save', r => {
        const t = r.request().headers()['x-workspace-token'];
        sent.push(t);
        return t === 'new-token' ? r.fulfill({
          json: {
            saved: true
          }
        }) : r.fulfill({
          status: 403,
          json: {
            detail: '앱 화면을 새로고침한 후 다시 시도해주세요.'
          }
        });
      });
      await page.route('**/api/config', async r => {
        const res = await r.fetch(),
          c = await res.json();
        c.token = 'new-token';
        return r.fulfill({
          response: res,
          json: c
        });
      });
      expect(await page.evaluate(() => api('/api/qa/save', {
        method: 'POST',
        body: '{}'
      }))).toEqual({
        saved: true
      });
      expect(sent).toHaveLength(2);
      expect(sent[1]).toBe('new-token');
      expect(await token(page)).toBe('new-token');
      // 토큰이 그대로인 403(다른 이유)은 다시 보내지 않고 서버 문구를 그대로 보인다.
      let count = 0;
      await page.unroute('**/api/qa/save');
      await page.route('**/api/qa/save', r => {
        count++;
        return r.fulfill({
          status: 403,
          json: {
            detail: '다른 사이트에서 요청할 수 없습니다.'
          }
        });
      });
      expect(await page.evaluate(() => api('/api/qa/save', {
        method: 'POST',
        body: '{}'
      }).catch(e => e.message))).toBe('다른 사이트에서 요청할 수 없습니다.');
      expect(count).toBe(1);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`model radios, upload chooser, interval help and tooltip by keyboard (${theme})`, async () => {
    const {
      page,
      errors,
      context,
      dir
    } = await open('generation', theme, {
      ready: () => true
    });
    try {
      // 완료된 묶음은 등록을 잠근다: 선택 메뉴가 열리지 않고 선택 입력은 비활성으로 남는다.
      await expect(page.locator('#drop-zone')).toHaveAttribute('aria-disabled', 'true');
      await page.locator('#drop-zone').dispatchEvent('click');
      await expect(page.locator('#upload-choice-menu')).toBeHidden();
      await page.evaluate(() => chooseUpload('video'));
      await expect(page.locator('#upload-choice-menu')).toBeHidden();
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => !state.batch && !state.busy);
      // 모델: 이동 tabindex 가 방향키·Home·End 를 따라가며 끝에서 돌아간다. 다른 키와 초점 없는 대상은 무시한다.
      const checked = () => page.evaluate(() => document.querySelector('#models [aria-checked=true]').dataset.model);
      await page.locator('#models [data-model=turbo]').focus();
      await page.keyboard.press('ArrowRight');
      expect(await checked()).toBe('small');
      await page.keyboard.press('ArrowLeft');
      expect(await checked()).toBe('turbo');
      await page.keyboard.press('ArrowUp');
      expect(await checked()).toBe('medium');
      await page.keyboard.press('Home');
      expect(await checked()).toBe('small');
      await page.keyboard.press('End');
      expect(await checked()).toBe('turbo');
      await page.keyboard.press('ArrowDown');
      expect(await checked()).toBe('small');
      await page.keyboard.press('a');
      expect(await checked()).toBe('small');
      expect(await page.evaluate(() => document.activeElement.dataset.model)).toBe('small');
      await page.evaluate(() => document.activeElement.blur());
      await page.locator('#models').dispatchEvent('keydown', {
        key: 'ArrowRight'
      });
      expect(await checked()).toBe('small');
      // 설정에 없는 모델은 비활성, 첫 활성 라디오가 탭 정지점이 된다.
      await page.evaluate(() => {
        state.config.models = state.config.models.filter(m => m.id !== 'small');
        setModelChoice('small');
        updateControls();
      });
      expect(await page.evaluate(() => [...document.querySelectorAll('#models [data-model]')].map(b => [b.disabled, b.tabIndex, b.title.includes('다시 시작')]))).toEqual([[true, -1, true], [false, 0, false], [false, -1, false]]);
      await expect(page.locator('#start-reason')).toHaveText('모델을 선택해주세요.');
      await page.evaluate(() => {
        state.config.models.find(m => m.id === 'medium').available = false;
        setModelChoice('medium');
        updateControls();
      });
      await expect(page.locator('#start-reason')).toContainText('로컬 파일이 없습니다');
      expect(await page.locator('#models [data-model=medium]').getAttribute('title')).toContain('로컬 모델 파일');
      await page.evaluate(async () => {
        state.config = await api('/api/config');
        setModelChoice(null);
        updateControls();
      });
      expect(await checked()).toBe('turbo');
      // 업로드 선택 메뉴: Enter·Space·아래 방향키로 열고, 방향키·Home·End 로 이동, Tab·Escape·바깥 클릭으로 닫는다.
      const menu = page.locator('#upload-choice-menu'),
        focused = () => page.evaluate(() => document.activeElement.id);
      await page.locator('#drop-zone').focus();
      await page.keyboard.press('Enter');
      await expect(menu).toBeVisible();
      expect(await focused()).toBe('pick-video');
      await page.keyboard.press('ArrowDown');
      expect(await focused()).toBe('pick-folder');
      await page.keyboard.press('ArrowRight');
      expect(await focused()).toBe('pick-video');
      await page.keyboard.press('ArrowUp');
      expect(await focused()).toBe('pick-folder');
      await page.keyboard.press('Home');
      expect(await focused()).toBe('pick-video');
      await page.keyboard.press('End');
      expect(await focused()).toBe('pick-folder');
      await page.keyboard.press('x');
      expect(await focused()).toBe('pick-folder');
      await page.keyboard.press('Escape');
      await expect(menu).toBeHidden();
      expect(await focused()).toBe('drop-zone');
      await page.keyboard.press(' ');
      await expect(menu).toBeVisible();
      await page.keyboard.press('Shift+Tab');
      await expect(menu).toBeHidden();
      await page.locator('#drop-zone').focus();
      await page.keyboard.press('ArrowDown');
      await expect(menu).toBeVisible();
      await page.locator('#drop-zone').focus();
      await page.keyboard.press('ArrowDown');
      await expect(menu).toBeVisible();
      await page.locator('#drop-zone').press('Enter');
      await expect(menu).toBeHidden();
      await page.locator('#drop-zone').press('q');
      await expect(menu).toBeHidden();
      await page.locator('#drop-zone').click();
      await expect(menu).toBeVisible();
      // 메뉴 바탕(두 버튼 사이 8px 틈)을 눌러도 닫히지 않는다.
      const menuBox = await menu.boundingBox();
      await menu.click({
        position: {
          x: menuBox.width / 2,
          y: menuBox.height / 2
        }
      });
      await expect(menu).toBeVisible();
      await page.locator('.brand-copy h1').click();
      await expect(menu).toBeHidden();
      await page.keyboard.press('Escape');
      // 폴더 항목을 고르면 폴더 입력이 열린다.
      await page.locator('#drop-zone').click();
      const chooser = page.waitForEvent('filechooser');
      await page.locator('#pick-folder').click();
      expect((await chooser).isMultiple()).toBe(true);
      // 구간 간격: 고정·적응·자동 도움말과 표시. 범위를 벗어난 과거 값이면 시작이 막힌다.
      await page.locator('#files-input').setInputFiles(path.join(dir, 'review.mp4'));
      await page.waitForFunction(() => state.batch?.jobs.length === 1 && !state.busy);
      await page.locator('#interval-select').selectOption('adaptive');
      await expect(page.locator('#interval-help')).toContainText('문장·구절');
      await expect(page.locator('#start-reason')).toContainText('가독성 최적화');
      await page.locator('#interval-select').selectOption('5');
      await expect(page.locator('#interval-help')).toContainText('약 5초');
      await expect(page.locator('#start-reason')).toContainText('5초 목표');
      await page.evaluate(() => {
        setIntervalChoice(99, 'time');
      });
      await expect(page.locator('#interval-help')).toHaveText('분할 방식을 선택해주세요.');
      await expect(page.locator('#start')).toBeDisabled();
      await expect(page.locator('#start-reason')).toContainText('1~60초');
      await page.evaluate(() => start());
      await toast(page, '1~60초');
      await page.evaluate(() => setIntervalChoice(null, 'sentence'));
      await expect(page.locator('#interval-help')).toContainText('이전 문장 우선');
      expect(await page.locator('#interval-select option[data-legacy]').count()).toBe(1);
      await page.evaluate(() => setIntervalChoice(null, 'auto'));
      expect(await page.locator('#interval-select option[data-legacy]').count()).toBe(0);
      await expect(page.locator('#interval-help')).toContainText('원문과 시각');
      // 모델 툴팁: 초점·마우스 올림에 보이고, 올린 동안은 늦은 떠남에도 유지, Escape·스크롤·크기 변경·초점 잃음에 닫힌다.
      const tip = page.locator('#model-help');
      await page.locator('#model-hint').focus();
      await expect(tip).toHaveClass(/is-visible/);
      await page.keyboard.press('Escape');
      await expect(tip).not.toHaveClass(/is-visible/);
      await page.locator('#model-hint').blur();
      await page.locator('#model-hint').hover();
      await expect(tip).toHaveClass(/is-visible/);
      await tip.hover();
      await page.waitForTimeout(150);
      await expect(tip).toHaveClass(/is-visible/);
      await page.mouse.move(5, 5);
      await expect(tip).not.toHaveClass(/is-visible/);
      await page.locator('#model-hint').hover();
      await page.evaluate(() => document.querySelector('.setup-scroll').dispatchEvent(new Event('scroll')));
      await expect(tip).not.toHaveClass(/is-visible/);
      await page.locator('#model-hint').hover();
      await page.evaluate(() => window.dispatchEvent(new Event('resize')));
      await expect(tip).not.toHaveClass(/is-visible/);
      await page.locator('#model-hint').hover();
      await page.evaluate(() => window.dispatchEvent(new Event('blur')));
      await expect(tip).not.toHaveClass(/is-visible/);
      // 화면 아래 가장자리 근처에서는 카드가 위로 뒤집혀 화면 안에 머문다.
      await page.setViewportSize({
        width: 1440,
        height: 420
      });
      await page.locator('#model-hint').scrollIntoViewIfNeeded();
      await page.locator('#model-hint').hover();
      expect(await page.evaluate(() => {
        const r = document.querySelector('#model-help').getBoundingClientRect();
        return r.top >= 0 && r.bottom <= innerHeight;
      })).toBe(true);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`uploads: folder paths, rejections, limits, transport failures and drop (${theme})`, async () => {
    const {
      page,
      errors,
      context,
      dir,
      url
    } = await open('generation', theme, {
      ready: () => true
    });
    try {
      const folder = fs.mkdtempSync(path.join(out, 'upload-')),
        inner = path.join(folder, '강의 폴더');
      fs.mkdirSync(inner);
      fs.copyFileSync(path.join(dir, 'review.mp4'), path.join(inner, '첫 영상.mp4'));
      fs.copyFileSync(path.join(dir, 'review.mp4'), path.join(inner, '둘째 영상.mp4'));
      fs.writeFileSync(path.join(inner, '메모.txt'), 'not video');
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => !state.batch && !state.busy);
      // 개수 제한 검사는 요청 전에 한다.
      await page.evaluate(() => {
        state.config.max_files = 1;
      });
      let uploads = 0;
      page.on('request', r => {
        if (r.url().endsWith('/api/uploads')) uploads++;
      });
      await page.locator('#folder-input').setInputFiles(inner);
      await toast(page, '최대 1개');
      expect(uploads).toBe(0);
      await page.evaluate(() => {
        state.config.max_files = 200;
      });
      await page.evaluate(() => uploadFiles([]));
      await toast(page, '파일이 없습니다');
      // 전송 실패: HTML 본문, JSON 오류 detail, 문자열 아닌 detail, 끊긴 연결.
      for (const [route, message] of [[r => r.fulfill({
        status: 500,
        contentType: 'text/html',
        body: '<b>x</b>'
      }), '서버 응답을 확인할 수 없습니다'], [r => r.fulfill({
        status: 413,
        json: {
          detail: '합성 용량 초과'
        }
      }), '합성 용량 초과'], [r => r.fulfill({
        status: 422,
        json: {
          detail: [1]
        }
      }), '등록에 실패했습니다'], [r => r.abort('connectionreset'), '전송 연결이 끊겼습니다']]) {
        await page.route('**/api/uploads', route, {
          times: 1
        });
        await page.locator('#files-input').setInputFiles(path.join(dir, 'review.mp4'));
        await toast(page, message);
        await page.waitForFunction(() => !state.busy);
        await expect(page.locator('#upload-status')).toBeHidden();
        expect(await page.evaluate(() => state.batch)).toBeNull();
      }
      // 실제 폴더 업로드: 상대 경로가 보이고 지원하지 않는 파일은 거부 목록에 오른다.
      await page.locator('#folder-input').setInputFiles(inner);
      await page.waitForFunction(() => state.batch?.jobs.length === 2 && !state.busy);
      await toast(page, '2개 영상 등록 · 1개 제외');
      await expect(page.locator('#upload-rejections')).toBeVisible();
      await expect(page.locator('#upload-rejections summary')).toHaveText('등록 제외 1개');
      await expect(page.locator('#upload-rejections li')).toContainText('메모.txt');
      await expect(page.locator('#queue .queue-name small').first()).toContainText('강의 폴더/');
      await expect(page.locator('#queue .queue-name small').first()).toBeVisible();
      // 같은 초안에 두 번째로 등록하면 이어 붙는다. 거부가 없으면 패널은 숨겨진 채로.
      await page.locator('#files-input').setInputFiles(path.join(dir, 'review.mp4'));
      await page.waitForFunction(() => state.batch?.jobs.length === 3 && !state.busy);
      await expect(page.locator('#upload-rejections')).toBeHidden();
      await expect(page.locator('#queue .queue-row', {
        hasText: 'review.mp4'
      }).locator('small')).toBeHidden();
      // 끌어 놓기: 들어오면 강조, 나가면 해제. 놓은 File 객체는 항목 정보 없이도 등록된다.
      const zone = page.locator('#drop-zone');
      await zone.dispatchEvent('dragenter');
      await expect(zone).toHaveClass(/over/);
      await zone.dispatchEvent('dragleave');
      await expect(zone).not.toHaveClass(/over/);
      const bytes = fs.readFileSync(path.join(dir, 'review.mp4')).toString('base64');
      const drop = async () => {
        await page.evaluate(b => {
          const data = Uint8Array.from(atob(b), c => c.charCodeAt(0)),
            t = new DataTransfer();
          t.items.add(new File([data], '끌어놓기.mp4', {
            type: 'video/mp4'
          }));
          const z = document.querySelector('#drop-zone');
          z.dispatchEvent(new DragEvent('dragover', {
            dataTransfer: t,
            bubbles: true,
            cancelable: true
          }));
          z.dispatchEvent(new DragEvent('drop', {
            dataTransfer: t,
            bubbles: true,
            cancelable: true
          }));
        }, bytes);
      };
      await drop();
      await page.waitForFunction(() => state.batch?.jobs.length === 4 && !state.busy);
      await expect(zone).not.toHaveClass(/over/);
      // droppedFiles(): 폴더 항목은 재귀로 돌고, 파일 개수 제한에서 멈춘다.
      const walked = await page.evaluate(async () => {
        const file = n => ({
          isFile: true,
          name: n,
          file: ok => ok(new File(['x'], n))
        });
        const dirEntry = (n, kids) => ({
          isDirectory: true,
          name: n,
          createReader: () => {
            let done = false;
            return {
              readEntries: ok => {
                ok(done ? [] : kids);
                done = true;
              }
            };
          }
        });
        const tree = dirEntry('상위', [file('a.mp4'), dirEntry('하위', [file('b.mp4')])]);
        const fake = {
          items: [{
            webkitGetAsEntry: () => tree
          }],
          files: []
        };
        const list = await droppedFiles(fake);
        state.config.max_files = 1;
        let error = '';
        try {
          await droppedFiles(fake);
        } catch (e) {
          error = e.message;
        }
        state.config.max_files = 200;
        return {
          paths: list.map(i => i.path),
          error
        };
      });
      expect(walked.paths).toEqual(['상위/a.mp4', '상위/하위/b.mp4']);
      expect(walked.error).toContain('최대 1개');
      // 놓기 오류를 알리고, 시작된 묶음은 놓기를 무시한다.
      await page.evaluate(() => {
        window.__dropped = droppedFiles;
        droppedFiles = async () => {
          throw new Error('합성 드롭 오류');
        };
      });
      await drop();
      await toast(page, '합성 드롭 오류');
      await page.evaluate(() => {
        droppedFiles = window.__dropped;
      });
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await drop();
      await page.waitForTimeout(300);
      expect(await page.evaluate(() => state.batch.jobs.length)).toBe(4);
      await page.evaluate(() => uploadFiles([{
        file: new File(['x'], 'x.mp4'),
        path: 'x.mp4'
      }]));
      expect(await page.evaluate(() => state.busy)).toBe(false);
      // 공용 데이터 서버를 실행 중인 묶음 없이 남겨 둔다.
      await step(page, url, 'fail');
      await page.waitForFunction(() => state.batch?.state === 'failed');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`generation controls: retry and restart from beginning, reset plan, reset failure (${theme})`, async () => {
    const {
      page,
      errors,
      context,
      dir,
      url
    } = await open('generation', theme, {
      ready: () => true
    });
    try {
      const confirmations = [];
      page.__dialog = d => {
        confirmations.push(d.message());
        return page.__answer === false ? d.dismiss() : d.accept();
      };
      await freshUpload(page, dir);
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await step(page, url, 'fail');
      await page.waitForFunction(() => state.batch?.state === 'failed');
      // 다시 시도: '처음부터' 충돌이면 묻는다. 취소하면 원래 오류를, 수락하면 allow_from_beginning 으로 다시 보낸다.
      const bodies = [];
      await page.route('**/api/videos/*/retry', r => {
        bodies.push(r.request().postData());
        return bodies.length < 3 ? r.fulfill({
          status: 409,
          json: {
            detail: '체크포인트가 없어 처음부터 처리해야 합니다.'
          }
        }) : r.fulfill({
          json: {
            ok: true
          }
        });
      });
      page.__answer = false;
      await page.locator('#queue .retry').click();
      await toast(page, '처음부터 처리해야');
      expect(bodies).toEqual([null]);
      page.__answer = true;
      await page.locator('#queue .retry').click();
      await toast(page, '실패한 영상을 다시 처리합니다');
      expect(JSON.parse(bodies[2])).toEqual({
        allow_from_beginning: true
      });
      await page.route('**/api/videos/*/retry', r => r.fulfill({
        status: 500,
        json: {
          detail: '합성 서버 오류'
        }
      }));
      await page.locator('#queue .retry').click();
      await toast(page, '합성 서버 오류');
      await page.unroute('**/api/videos/*/retry');
      expect(await page.evaluate(async () => {
        state.busy = true;
        await retryJob('x');
        await restartGeneration();
        await controlGeneration();
        await start();
        state.busy = false;
        return true;
      })).toBe(true);
      // 일시중지된 묶음의 재시작도 같은 '처음부터' 절차를 따른다.
      await freshUpload(page, dir);
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await page.locator('#generation-control').click();
      await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
      const restarts = [];
      await page.route('**/api/batches/*/restart', r => {
        restarts.push(r.request().postData());
        return restarts.length === 1 ? r.fulfill({
          status: 409,
          json: {
            detail: '처음부터 다시 추론해야 합니다.'
          }
        }) : r.continue();
      });
      page.__answer = false;
      await page.locator('#start').click();
      await toast(page, '처음부터 다시');
      expect(await page.evaluate(() => state.batch.state)).toBe('stopped');
      restarts.length = 0;
      page.__answer = true;
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      expect(JSON.parse(restarts[1])).toEqual({
        allow_from_beginning: true
      });
      await toast(page, '멈춘 곳부터 다시 시작했습니다');
      await page.unroute('**/api/batches/*/restart');
      await page.locator('#generation-control').click();
      await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
      // 초기화: 계획 실패, 계획 취소, 불완전 초기화, 그다음 화면을 비우는 완료된 초기화.
      await page.route('**/api/batches/*/reset-plan', r => r.fulfill({
        status: 500,
        json: {
          detail: '합성 계획 실패'
        }
      }), {
        times: 1
      });
      await page.locator('#generation-control').click();
      await toast(page, '합성 계획 실패');
      await page.route('**/api/batches/*/reset-plan', r => r.fulfill({
        json: {
          warning: '합성 초기화 경고',
          names: ['a.mp4', 'b.mp4'],
          plan_key: 'k1'
        }
      }));
      let resets = 0;
      await page.route('**/api/batches/*/reset', r => {
        resets++;
        return r.fulfill({
          json: resets === 1 ? {
            reset_complete: false
          } : {
            reset_complete: true
          }
        });
      });
      page.__answer = false;
      confirmations.length = 0;
      await page.locator('#generation-control').click();
      await page.waitForFunction(() => !state.busy);
      expect(confirmations[0]).toContain('합성 초기화 경고\n\n대상 영상:\na.mp4\nb.mp4');
      expect(resets).toBe(0);
      page.__answer = true;
      await page.locator('#generation-control').click();
      await page.waitForFunction(() => !state.busy);
      expect(resets).toBe(1);
      expect(await page.evaluate(() => state.batch?.state)).toBe('stopped');
      await page.locator('#generation-control').click();
      await toast(page, '작업을 중단했습니다');
      expect(await page.evaluate(() => state.batch)).toBeNull();
      // reset_failed·resetting 표시와 초기화 기능이 없는 경우.
      await page.evaluate(() => {
        state.batch = {
          id: 'x',
          state: 'reset_failed',
          jobs: []
        };
        updateControls();
      });
      await expect(page.locator('#start-reason')).toContainText('초기화가 완료되지 않았습니다');
      await expect(page.locator('#generation-control-label')).toHaveText('작업 중단');
      await expect(page.locator('#start')).toBeDisabled();
      await page.evaluate(() => {
        state.config.capabilities.batch_reset = 0;
        updateControls();
      });
      await expect(page.locator('#generation-control')).toBeDisabled();
      await page.evaluate(() => {
        state.batch.state = 'resetting';
        updateControls();
      });
      await expect(page.locator('#start-label')).toHaveText('시작');
      await expect(page.locator('#generation-control-label')).toHaveText('중단 중');
      // 작업 스레드 오류·저장소 오류는 각자의 이유로 시작을 막는다.
      await page.evaluate(() => {
        state.batch = {
          id: 'x',
          state: 'stopped',
          jobs: [{
            id: 'j'
          }],
          storage_error: '합성 저장소 오류'
        };
        updateControls();
      });
      await expect(page.locator('#start-reason')).toHaveText('합성 저장소 오류');
      await expect(page.locator('#start')).toBeDisabled();
      await page.evaluate(() => {
        state.batch = {
          id: 'x',
          state: 'draft',
          jobs: [{
            id: 'j'
          }],
          worker: {
            accepting: false
          }
        };
        updateControls();
      });
      await expect(page.locator('#start-reason')).toContainText('작업 스레드가 중단');
      await page.evaluate(() => {
        state.batch.worker = {
          accepting: false,
          error: '합성 워커 오류'
        };
        updateControls();
      });
      await expect(page.locator('#start-reason')).toHaveText('합성 워커 오류');
      await page.evaluate(() => {
        state.batch = {
          id: 'x',
          state: 'stop_requested',
          jobs: [],
          stop_notice: '합성 정지 안내'
        };
        updateControls();
      });
      await expect(page.locator('#start-reason')).toHaveText('합성 정지 안내');
      await page.evaluate(() => {
        state.batch = {
          id: 'x',
          state: 'completed',
          jobs: [{
            id: 'j'
          }]
        };
        updateControls();
      });
      // 이미 시작한 작업에는 시작 안내 문구를 두지 않는다.
      await expect(page.locator('#start-reason')).toHaveText('');
      // 재시작·정지 응답을 기다리는 동안 묶음이 바뀌면 새 선택을 덮어쓰지 않는다.
      await page.evaluate(async () => {
        state.batch = {
          id: 'old',
          state: 'stopped',
          jobs: []
        };
        const f = window.fetch;
        window.fetch = async () => {
          state.batch = {
            id: 'new',
            state: 'draft',
            jobs: []
          };
          return new Response(JSON.stringify({
            id: 'old',
            state: 'running',
            jobs: []
          }), {
            status: 200
          });
        };
        await restartGeneration();
        window.fetch = f;
      });
      expect(await page.evaluate(() => state.batch.id)).toBe('new');
      await page.evaluate(async () => {
        state.batch = {
          id: 'old',
          state: 'running',
          jobs: []
        };
        const f = window.fetch;
        window.fetch = async () => {
          state.batch = {
            id: 'new',
            state: 'draft',
            jobs: []
          };
          return new Response(JSON.stringify({
            id: 'old',
            state: 'stopped',
            jobs: []
          }), {
            status: 200
          });
        };
        await controlGeneration();
        window.fetch = f;
      });
      expect(await page.evaluate(() => state.batch.id)).toBe('new');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`review rendering: empty states, warnings, leading spaces, recognition and large comparisons (${theme})`, async () => {
    const {
      page,
      errors,
      context
    } = await open('review', theme);
    try {
      const big = (c, n) => c.repeat(n);
      await page.route('**/api/videos/review-b/subtitles', async r => {
        if (r.request().method() !== 'GET') return r.continue();
        const res = await r.fetch(),
          data = await res.json();
        data.segments = data.segments.slice(0, 4);
        data.segments[0].saved_text = '  들여쓴 첫 줄\n   들여쓴 둘째 줄';
        data.segments[1].saved_text = '깨진 문자 � 포함';
        data.segments[2].saved_text = 'Привет 혼합';
        data.segments[3].original_text = big('가', 600);
        data.segments[3].saved_text = big('나', 600);
        data.recognition_original = [{
          start: 2.5,
          end: 5,
          text: '원본 �'
        }, {
          start: 100,
          end: 101,
          text: 'Привет'
        }];
        data.segmentation_quality = {
          needs_review: true,
          fragmented_cues: 3,
          short_under_1s: 1,
          long_over_8s: 2,
          long_over_48chars: 4,
          high_reading_speed: 5
        };
        data.job.interval_seconds = 5;
        data.job.segmentation_mode = 'time';
        return r.fulfill({
          json: data
        });
      });
      await page.locator('#next').click();
      await page.waitForFunction(() => state.selected === 'review-b' && state.result?.segments.length === 4 && !state.loading);
      await expect(page.locator('#segment-count')).toHaveText('4개 구간 · 분할 검토 필요');
      expect(await page.locator('#segment-count').getAttribute('title')).toContain('긴 구간 4개');
      // 앞 공백은 읽기 보기에서만 숨기고 DOM 글자에는 남긴다.
      expect(await page.locator('.segment-text').first().evaluate(e => [e.textContent, e.querySelectorAll('.review-leading-space[hidden]').length])).toEqual(['  들여쓴 첫 줄\n   들여쓴 둘째 줄', 2]);
      const warnings = page.locator('.segment-warning');
      await expect(warnings).toHaveCount(2);
      expect(await warnings.nth(0).getAttribute('title')).toContain('겹치는 인식 원본에도 같은 종류');
      expect(await warnings.nth(1).getAttribute('title')).toContain('비교해주세요');
      // 구간 간격 모드의 비교 기준, 큰 수정은 전체 구간 표시로 대체, moveDiff 는 양쪽으로 돌아간다.
      await page.locator('#compare').click();
      await expect(page.locator('#diff-basis')).toContainText('5초 목표로 재구성한 AI 원본');
      expect(await page.locator('.diff-row.changed').count()).toBeGreaterThan(0);
      expect(await page.locator('.diff-row').nth(3).locator('del').first().textContent()).toBe(big('가', 600));
      await page.locator('#diff-prev').click();
      const last = await page.locator('.diff-row.target').getAttribute('data-segment');
      await page.locator('#diff-next').click();
      expect(await page.locator('.diff-row.target').getAttribute('data-segment')).not.toBe(last);
      await page.locator('#view-recognition').click();
      await expect(page.locator('#recognition-body .segment')).toHaveCount(2);
      await page.locator('#close-recognition').click();
      await page.locator('#close-compare').click();
      expect(await page.evaluate(() => {
        const s = state.result.job;
        s.interval_seconds = null;
        s.segmentation_mode = 'sentence';
        showCompare();
        const a = document.querySelector('#diff-basis').textContent;
        document.querySelector('#compare-dialog').close();
        s.segmentation_mode = 'auto';
        s.segmentation_timing = 'reflow';
        showCompare();
        const b = document.querySelector('#diff-basis').textContent;
        document.querySelector('#compare-dialog').close();
        return [a, b];
      })).toEqual(['문장 우선 (이전)로 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존', '자동로 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존']);
      expect(await page.evaluate(() => moveDiff(1))).toBeUndefined();
      // inlineDiff 동일 입력과 부분 수정은 바뀌지 않은 앞뒤를 유지한다.
      expect(await page.evaluate(() => [inlineDiff('같음', '같음'), inlineDiff('앞abc뒤', '앞axc뒤'), inlineDiff('', '추가')])).toEqual([[[{
        text: '같음',
        changed: false
      }], [{
        text: '같음',
        changed: false
      }]], [[{
        text: '앞a',
        changed: false
      }, {
        text: 'b',
        changed: true
      }, {
        text: 'c뒤',
        changed: false
      }], [{
        text: '앞a',
        changed: false
      }, {
        text: 'x',
        changed: true
      }, {
        text: 'c뒤',
        changed: false
      }]], [[], [{
        text: '추가',
        changed: true
      }]]]);
      // 빈 결과: 구간 0개로 완료, 그다음 빈 인식 결과와 빈 비교.
      await page.evaluate(() => {
        state.result.segments = [];
        state.result.recognition_original = [];
        renderResult();
      });
      await expect(page.locator('.empty-state h3')).toHaveText('인식된 자막이 없습니다');
      // 결과를 아직 받지 못한 완료 영상은 '자막 없음'이 아니라 불러오는 중으로 보인다.
      await page.evaluate(() => {
        window.__kept = state.result;
        state.result = null;
        renderResult();
      });
      await expect(page.locator('.empty-state h3')).toHaveText('자막을 불러오고 있습니다');
      await page.evaluate(() => {
        state.result = window.__kept;
        renderResult();
      });
      await expect(page.locator('.empty-state h3')).toHaveText('인식된 자막이 없습니다');
      await page.locator('#compare').click();
      await expect(page.locator('.diff-empty')).toHaveText('인식된 자막 구간이 없습니다.');
      await expect(page.locator('#diff-next')).toBeDisabled();
      await page.locator('#view-recognition').click();
      await expect(page.locator('#recognition-body .diff-empty')).toBeVisible();
      await page.locator('#close-recognition').click();
      await page.locator('#close-compare').click();
      // 작업 상태에 따라 빈 화면 문구가 바뀌고, 처리 중이면 마스코트를 보인다.
      for (const [job, title] of [[{
        state: 'failed',
        error: '합성 실패 사유'
      }, '영상 처리에 실패했습니다'], [{
        state: 'processing'
      }, '방울이가 영상을 보면서 열심히 작업하고 있어요'], [{
        state: 'queued'
      }, '처리 순서를 기다리고 있습니다'], [{
        state: 'stop_requested'
      }, '방울이가 하던 일을 정리하고 있어요'], [{
        state: 'stopped'
      }, '일시중지되어 방울이가 쉬고 있어요']]) {
        await page.evaluate(j => {
          Object.assign(state.batch.jobs[1], j);
          state.batch.stop_notice = state.batch.restart_notice = undefined;
          renderResult();
        }, job);
        await expect(page.locator('.empty-state h3')).toHaveText(title);
      }
      await expect(page.locator('.empty-state p')).toContainText('이어서 처리합니다');
      // 일시중지 계열은 배경을 없앤 쉬는 방울이 그림을 보인다.
      await expect(page.locator('.processing-mascot')).toHaveAttribute('src', /bangwooli_resting\.png/);
      expect(await page.locator('.processing-mascot').evaluate(image => image.complete && image.naturalWidth > 0)).toBe(true);
      await page.evaluate(() => {
        state.batch.jobs[1].state = 'processing';
        renderResult();
      });
      await expect(page.locator('.processing-mascot')).toBeVisible();
      await page.evaluate(() => {
        state.batch.jobs[1].state = 'failed';
        state.batch.jobs[1].error = '';
        renderQueue();
      });
      await expect(page.locator('#queue .queue-row').nth(1).locator('.retry')).toBeVisible();
      // processingTimeLabel 경계값(tests/test_frontend_values.cjs 용으로 남은 함수. 지금 화면은 그리지 않는다).
      expect(await page.evaluate(() => [processingTimeLabel({
        state: 'failed'
      }), processingTimeLabel({
        state: 'completed',
        started: 10,
        finished: 5
      }), processingTimeLabel({
        state: 'completed',
        started: 0,
        finished: 125.9
      })])).toEqual(['—', '—', '02분 05초']);
      // 선택 없음: 자리표시 제목과 개수.
      await page.evaluate(() => {
        state.selected = null;
        state.result = null;
        renderResult();
      });
      await expect(page.locator('#file-name')).toHaveText('선택된 영상 없음');
      await expect(page.locator('#file-position')).toHaveText('0 / 0');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`MP4 render polling, stored render recovery and render labels (${theme})`, async () => {
    let renderState = ['queued', 'rendering', 'completed'],
      polls = 0;
    const setup = async page => {
      await page.route('**/api/config', async r => {
        const res = await r.fetch(),
          c = await res.json();
        c.ffmpeg = {
          available: true,
          reason: ''
        };
        return r.fulfill({
          response: res,
          json: c
        });
      });
      await page.route('**/api/videos/*/render', r => r.fulfill({
        json: {
          id: 'render-1',
          state: 'queued',
          revision: 1
        }
      }));
      await page.route('**/api/renders/render-1', r => {
        const s = renderState[Math.min(polls++, renderState.length - 1)];
        return s === 'gone' ? r.fulfill({
          status: 404,
          json: {
            detail: '렌더 작업을 찾을 수 없습니다.'
          }
        }) : r.fulfill({
          json: {
            id: 'render-1',
            state: s,
            revision: 1,
            error: s === 'failed' ? '합성 렌더 실패' : null
          }
        });
      });
      await page.route('**/api/renders/render-1/download', r => r.fulfill({
        status: 200,
        contentType: 'video/mp4',
        headers: {
          'Content-Disposition': 'attachment; filename="x.mp4"'
        },
        body: 'mp4'
      }));
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup,
      storage: {
        'subtitle-render': '{not json'
      }
    });
    try {
      // 깨진 렌더 저장 기록은 시작 시 버린다.
      expect(await page.evaluate(() => [state.render, BangulStorage.getItem('subtitle-render')])).toEqual([null, null]);
      await expect(page.locator('#ffmpeg-help')).toHaveText('마지막 저장본을 영상에 삽입합니다.');
      // 편집 중에는 렌더를 막는다.
      await page.locator('#edit').click();
      await page.evaluate(() => renderMp4());
      await toast(page, '편집을 저장하거나 취소한 후');
      await page.locator('#cancel').click();
      const download = page.waitForEvent('download');
      await page.locator('#download-toggle').click();
      await page.locator('#download-mp4').click();
      await expect(page.locator('#render-state')).toHaveText(/MP4 (생성 대기|렌더링 중|상태 확인 중)/);
      await download;
      await toast(page, 'MP4를 다운로드합니다');
      await expect(page.locator('#render-state')).toHaveText('MP4 준비 완료 · 마지막 저장본');
      expect(await page.evaluate(() => BangulStorage.getItem('subtitle-render'))).toBeNull();
      // 실패와 사라진 렌더.
      renderState = ['failed'];
      polls = 0;
      await page.evaluate(() => renderMp4());
      await toast(page, '합성 렌더 실패');
      await expect(page.locator('#render-state')).toHaveText('MP4 생성 실패');
      renderState = ['gone'];
      polls = 0;
      await page.evaluate(() => renderMp4());
      await toast(page, '찾을 수 없습니다');
      expect(await page.evaluate(() => state.render)).toBeNull();
      await expect(page.locator('#render-state')).toHaveText('');
      // 요청 실패면 대기 중 렌더가 남지 않는다.
      await page.route('**/api/videos/*/render', r => r.fulfill({
        status: 503,
        json: {
          detail: '합성 FFmpeg 없음'
        }
      }), {
        times: 1
      });
      await page.evaluate(() => renderMp4());
      await toast(page, '합성 FFmpeg 없음');
      // 다른 영상의 렌더 표시와 알 수 없는 대기 상태 표시.
      expect(await page.evaluate(() => {
        const out = [];
        state.render = {
          job: 'other',
          pending: true
        };
        updateRenderLabel();
        out.push($('render-state').textContent);
        state.render.pending = false;
        updateRenderLabel();
        out.push($('render-state').textContent);
        state.render = {
          job: state.selected,
          pending: true
        };
        updateRenderLabel();
        out.push($('render-state').textContent);
        state.render = {
          job: state.selected,
          pending: false,
          state: 'x'
        };
        updateRenderLabel();
        out.push($('render-state').textContent);
        state.render = null;
        updateRenderLabel();
        return out;
      })).toEqual(['다른 영상 MP4 처리 중', '', 'MP4 상태 확인 중', '']);
      // 이전 페이지에서 기억한 대기 중 렌더는 시작 시 상태 확인을 이어 간다.
      renderState = ['completed'];
      polls = 0;
      const resumed = page.waitForEvent('download');
      await page.evaluate(() => BangulStorage.setItem('subtitle-render', JSON.stringify({
        id: 'render-1',
        job: state.selected,
        pending: true
      })));
      await page.reload();
      await resumed;
      // 회귀 F11: 계속되는 상태 확인 실패는 1초마다가 아니라 한 번만 알리고, 회복하면 다시 알릴 수 있다.
      renderState = ['down'];
      await page.route('**/api/renders/render-1', r => r.fulfill({
        status: 500,
        json: {
          detail: '합성 상태 조회 실패'
        }
      }));
      expect(await page.evaluate(async () => {
        let n = 0;
        const t = window.toast;
        window.toast = (...a) => {
          n++;
          return t(...a);
        };
        state.render = {
          id: 'render-1',
          job: state.selected,
          pending: true
        };
        for (let i = 0; i < 3; i++) await pollRender();
        window.toast = t;
        return n;
      })).toBe(1);
      await page.unroute('**/api/renders/render-1');
      await page.route('**/api/renders/render-1', r => r.fulfill({
        json: {
          id: 'render-1',
          state: 'rendering',
          revision: 1
        }
      }));
      expect(await page.evaluate(async () => {
        await pollRender();
        return renderPollError;
      })).toBe('');
      // 동시에 부른 pollRender 는 진행 중인 한 번으로 합쳐진다.
      expect(await page.evaluate(async () => {
        state.render = {
          id: 'render-1',
          job: state.selected,
          pending: true
        };
        const a = pollRender(),
          b = pollRender();
        await Promise.all([a, b]);
        return true;
      })).toBe(true);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`event stream: remote saves, state changes, deleted history and shutdown (${theme})`, async () => {
    const {
      page,
      errors,
      context
    } = await open('review', theme);
    try {
      let body = 'retry: 600000\n\n';
      await page.route('**/api/batches/*/events', r => r.fulfill({
        status: 200,
        headers: {
          'content-type': 'text/event-stream',
          'cache-control': 'no-cache'
        },
        body
      }));
      const send = async (text, wait) => {
        body = 'retry: 600000\n\n' + text;
        await page.evaluate(() => connectEvents());
        if (wait) await page.waitForFunction(wait);
      };
      const batch = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
      const msg = b => `data: ${JSON.stringify(b)}\n\n`;
      // 읽기 중 revision 증가: 저장된 결과를 다시 불러온다.
      const bumped = JSON.parse(JSON.stringify(batch));
      bumped.jobs[0].revision += 1;
      let loads = 0;
      page.on('request', r => {
        if (r.url().endsWith('/api/videos/review-a/subtitles') && r.method() === 'GET') loads++;
      });
      await send(msg(bumped), () => state.batch.jobs[0].revision !== state.result.job.revision);
      await expect.poll(() => loads).toBeGreaterThan(0);
      await page.waitForFunction(() => !state.loading);
      // 편집 중에는 원격 revision 마다 경고를 한 번만 보이고 초안을 지킨다.
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('원격 저장 중 초안');
      await send(msg(bumped), null);
      await toast(page, '다른 화면에서 자막이 저장되었습니다');
      await page.evaluate(() => {
        $('toast').textContent = '';
      });
      await send(msg(bumped), null);
      await page.waitForTimeout(400);
      expect(await page.locator('#toast').textContent()).toBe('');
      await expect(page.locator('.segment textarea').first()).toHaveValue('원격 저장 중 초안');
      // 묶음 상태가 바뀌면 기록 선택기를 새로 고치고, 옛 묶음 메시지는 무시한다.
      let histories = 0;
      page.on('request', r => {
        if (r.url().endsWith('/api/batches') && r.method() === 'GET') histories++;
      });
      const running = JSON.parse(JSON.stringify(bumped));
      running.state = 'running';
      await send(msg(running), () => state.batch.state === 'running');
      await expect.poll(() => histories).toBeGreaterThan(0);
      // 다른 곳에서 삭제 + 저장 안 한 초안: 경고하고 초안을 지킨다.
      await send('event: history-deleted\ndata: {}\n\n', null);
      await toast(page, '다른 화면에서 이 기록을 휴지통으로');
      expect(await page.evaluate(() => state.editing && dirty())).toBe(true);
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 다른 곳에서 삭제 + 초안 없음: 화면이 새 묶음으로 초기화된다.
      await send('event: history-deleted\ndata: {}\n\n', () => state.batch === null && !state.busy);
      // 다시 열고 종료 알림을 받으면 작업 공간이 잠기고 폴링이 멈춘다.
      await page.locator('#batch-select').selectOption({
        index: 2
      });
      await page.waitForFunction(() => state.result?.segments?.length && !state.busy);
      await page.route('**/api/config', r => r.abort('connectionrefused'));
      await send('event: server-shutdown\ndata: {}\n\n', () => ServerControl.stoppingRequested());
      await expect(page.locator('main')).toHaveAttribute('inert', '');
      await expect(page.locator('#connection-text')).toHaveText('서버 종료됨', {
        timeout: 15000
      });
      // 종료 뒤의 메시지·연결 변화는 무시한다.
      expect(await page.evaluate(() => {
        setConnected(true);
        return $('connection-text').textContent;
      })).toBe('서버 종료됨');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`storage denied keeps theme and workspace usable (${theme})`, async () => {
    const setup = async page => {
      await page.addInitScript(() => {
        Object.defineProperty(window, 'localStorage', {
          configurable: true,
          get() {
            throw new DOMException('denied', 'SecurityError');
          }
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      // 초기화 스크립트가 테마를 저장하지 못했으므로 기본 라이트 테마를 쓴다.
      await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
      await page.locator('#theme-toggle').click();
      await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark');
      await expect(page.locator('#theme-toggle')).toHaveAttribute('aria-checked', 'true');
      expect(await page.evaluate(() => {
        BangulStorage.setItem('k', 'v');
        const a = BangulStorage.getItem('k');
        BangulStorage.removeItem('k');
        return [a, BangulStorage.getItem('k'), BangulStorage.getItem('bangul-ui-theme'), BangulStorage.getItem('never-set')];
      })).toEqual(['v', null, 'dark', null]);
      await page.locator('#theme-toggle').click();
      await expect(page.locator('html')).toHaveAttribute('data-theme', 'light');
      await page.locator('#next').click();
      await page.waitForFunction(() => state.selected === 'review-b' && !state.loading);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`theme switch mid-action changes colors only (${theme})`, async () => {
    const {
      page,
      errors,
      context
    } = await open('review', theme, {});
    try {
      await page.evaluate(() => document.fonts.ready);
      // 그려진 모든 요소의 위치·크기·글꼴은 테마와 무관해야 한다.
      const snapshot = () => page.evaluate(() => {
        const out = [];
        const keys = ['fontSize', 'fontWeight', 'fontFamily', 'fontStyle', 'lineHeight', 'letterSpacing', 'borderTopWidth', 'borderRightWidth', 'borderBottomWidth', 'borderLeftWidth', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'marginTop', 'marginBottom', 'outlineOffset'];
        const all = [document.documentElement, ...document.querySelectorAll('body *')].filter(e => !e.closest('#theme-toggle'));
        for (const [i, e] of all.entries()) {
          const r = e.getBoundingClientRect();
          if (!r.width && !r.height) continue;
          const c = getComputedStyle(e);
          out.push([i, e.id || e.className?.baseVal || e.className || e.tagName, Math.round(r.x * 2) / 2, Math.round(r.y * 2) / 2, Math.round(r.width * 2) / 2, Math.round(r.height * 2) / 2, ...keys.map(k => c[k])]);
        }
        return out;
      });
      // 모달은 포인터를 막으므로 대화상자 경우는 코드로 전환한다.
      const flip = async () => {
        await page.evaluate(() => document.querySelector('#theme-toggle').click());
        await page.waitForFunction(() => !document.documentElement.classList.contains('theme-changing'));
        await page.waitForTimeout(250);
      };
      const settled = async () => {
        let a = await snapshot();
        for (let i = 0; i < 20; i++) {
          await page.waitForTimeout(250);
          const b = await snapshot();
          if (JSON.stringify(a) === JSON.stringify(b)) return a;
          a = b;
        }
        return a;
      };
      const compare = async label => {
        const a = await settled();
        await flip();
        const b = await settled();
        await flip();
        const c = await settled();
        const diff = [];
        for (let i = 0; i < Math.max(a.length, b.length); i++) if (JSON.stringify(a[i]) !== JSON.stringify(b[i])) diff.push(`${a[i]?.[1]}: ` + (a[i] || []).map((v, k) => v !== b[i]?.[k] ? `${k}:${v}→${b[i]?.[k]}` : '').filter(Boolean).join(' '));
        expect(diff.slice(0, 25), label).toEqual([]);
        expect(JSON.stringify(c), label + ' round trip').toBe(JSON.stringify(a));
      };
      await compare('review');
      await page.locator('#download-toggle').click();
      await compare('download menu open');
      await expect(page.locator('#download-menu')).toBeVisible();
      await page.keyboard.press('Escape');
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('테마 전환 중 초안');
      await page.locator('.segment').first().locator('.segment-menu summary').click();
      await compare('editing');
      await expect(page.locator('.segment textarea').first()).toHaveValue('테마 전환 중 초안');
      await expect(page.locator('#player-content')).toBeVisible();   // 영상은 기본으로 펼쳐져 있다
      await compare('player open');
      await page.locator('#chapters-toggle').click();
      await compare('chapters open');
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      await page.locator('#compare').click();
      await compare('compare dialog');
      await page.locator('#close-compare').click();
      await page.locator('#new-batch').click();
      await page.waitForFunction(() => !state.batch && !state.busy);
      await page.locator('#drop-zone').click();
      await compare('draft sidebar with chooser');
      await page.setViewportSize({
        width: 390,
        height: 844
      });
      await compare('phone width');
      // Chrome 94 대비: Chrome 122 전에는 ::backdrop 이 사용자 정의 속성을 물려받지 않으므로 두 테마 모두 ::backdrop 에 직접 선언한다.
      expect(await page.evaluate(() => [...document.styleSheets].flatMap(s => [...s.cssRules]).filter(r => r.selectorText?.includes('::backdrop') && r.style.getPropertyValue('--backdrop-dialog') && r.style.getPropertyValue('--backdrop-segment')).map(r => r.selectorText))).toEqual(['::backdrop', ':root[data-theme="dark"] ::backdrop']);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`many videos with long names, queue selection and brand easter egg (${theme})`, async () => {
    const long = '아주 긴 강의 영상 파일 이름은 목록과 제목을 넘치지 않아야 합니다 '.repeat(6);
    const setup = async page => {
      await page.route(/\/api\/batches\/[^/]+$/, async r => {
        const res = await r.fetch(),
          b = await res.json();
        const base = b.jobs[0];
        b.jobs = Array.from({
          length: 80
        }, (_, i) => i < 2 ? {
          ...b.jobs[i],
          name: i ? b.jobs[i].name : long + '.mp4',
          relative_path: i ? b.jobs[i].relative_path : '폴더/'.repeat(20) + long + '.mp4'
        } : {
          ...base,
          id: 'many-' + i,
          position: i,
          state: i % 3 ? 'queued' : 'failed',
          workflow_state: 'queued',
          name: `${i} ${long}.mp4`,
          relative_path: `${i} ${long}.mp4`,
          error: i % 3 ? null : '합성 실패'
        });
        return r.fulfill({
          json: b
        });
      });
      await page.route('**/api/batches/*/events', r => r.fulfill({
        status: 204
      }));
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      await expect(page.locator('#queue .queue-row')).toHaveCount(80);
      await expect(page.locator('#queue-count')).toHaveText('80');
      for (const width of [1440, 1024, 390]) {
        await page.setViewportSize({
          width,
          height: 900
        });
        const g = await page.evaluate(() => ({
          page: document.documentElement.scrollWidth <= innerWidth,
          queue: [...document.querySelectorAll('#queue .queue-row')].every(r => r.scrollWidth <= r.clientWidth + 1),
          title: document.querySelector('#file-name').getBoundingClientRect().right <= document.querySelector('.results').getBoundingClientRect().right + 1
        }));
        expect(g, String(width)).toEqual({
          page: true,
          queue: true,
          title: true
        });
      }
      await page.setViewportSize({
        width: 1440,
        height: 900
      });
      // 불러올 수 없는 합성 작업을 고르면 오류를 알리고 이동은 계속 쓸 수 있다.
      await page.locator('#queue .queue-row').nth(5).locator('.queue-name').click();
      await page.waitForFunction(() => state.selected === 'many-5' && !state.loading);
      await expect(page.locator('#file-position')).toHaveText('6 / 80');
      await page.locator('#queue .queue-row').nth(5).locator('.queue-name').click();
      await page.locator('#previous').click();
      await page.waitForFunction(() => state.selected === 'many-4' && !state.loading);
      // 작업을 지우면 그 행도 사라진다.
      await page.evaluate(() => {
        state.batch.jobs = state.batch.jobs.slice(0, 3);
        renderQueue();
      });
      await expect(page.locator('#queue .queue-row')).toHaveCount(3);
      await page.evaluate(() => {
        state.batch.jobs = [];
        renderQueue();
      });
      await expect(page.locator('#queue .queue-empty')).toHaveCount(1);
      await page.evaluate(() => renderQueue());
      await expect(page.locator('#queue .queue-empty')).toHaveCount(1);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`chapters panel: statuses, review notes, overview focus, jumps and analysis downloads (${theme})`, async () => {
    let analysis = {
        status: 'unavailable',
        available: false
      },
      release;
    const posts = [];
    let holdSource = new Promise(r => release = r);
    const setup = async page => {
      await page.route('**/api/videos/*/analysis', r => {
        if (r.request().method() === 'POST') {
          posts.push('generate');
          if (analysis.postError) return r.fulfill({
            status: 503,
            json: {
              detail: analysis.postError
            }
          });
          analysis = {
            ...analysis,
            status: 'queued',
            phase: null,
            error: null
          };
        }
        return analysis.getError ? r.fulfill({
          status: 500,
          json: {
            detail: analysis.getError
          }
        }) : r.fulfill({
          json: analysis
        });
      });
      await page.route('**/api/videos/*/analysis/cancel', r => {
        posts.push('cancel');
        if (analysis.cancelError) return r.fulfill({
          status: 409,
          json: {
            detail: analysis.cancelError
          }
        });
        analysis = {
          ...analysis,
          status: 'cancelled',
          phase: 'cancelled'
        };
        return r.fulfill({
          json: analysis
        });
      });
      await page.route('**/api/videos/*/analysis/download?*', r => r.fulfill({
        status: 200,
        contentType: 'text/plain',
        headers: {
          'Content-Disposition': 'attachment; filename="chapters.txt"'
        },
        body: '목차'
      }));
      await page.route('**/api/videos/review-a/source', async r => {
        if (holdSource) await holdSource;
        return r.continue();
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup,
      ready: () => true
    });
    try {
      await page.waitForFunction(() => state.result?.segments?.length === 24);
      const ids = await page.evaluate(() => state.result.segments.map(s => s.id)),
        rev = await page.evaluate(() => state.result.job.revision);
      const chapters = [{
        id: 'chapter-001',
        title: '첫 목차',
        start_ms: 0,
        end_ms: 20000,
        owned_segment_ids: [ids[0]]
      }, {
        id: 'chapter-002',
        title: '둘째 목차',
        start_ms: 20000,
        end_ms: 40000,
        source_segment_ids: [ids[8]]
      }, {
        id: 'chapter-003',
        title: '범위 밖 목차',
        start_ms: 70000,
        end_ms: 80000,
        owned_segment_ids: ['missing']
      }];
      const done = {
        status: 'completed',
        available: true,
        km101_ready: true,
        source_revision: rev,
        resource: {
          available: true
        },
        result: {
          analysis_id: 'a1',
          chapters,
          summary: '과거 목차 요약 문단',
          diagnostics: [{
            code: 'semantic_boundaries',
            refinement: {
              adjustments: [{
                boundary: 1,
                status: 'needs_review'
              }]
            }
          }, {
            code: 'title_scope',
            chapters: [{
              chapter_id: 'chapter-001',
              needs_review: true
            }]
          }, {
            code: 'other'
          }]
        }
      };
      const refresh = async (value, check) => {
        analysis = value;
        await page.evaluate(() => AnalysisUI.refresh());
        if (check) await page.waitForFunction(check);
      };
      await refresh(done, () => document.querySelectorAll('#chapter-list button').length === 3);
      await expect(page.locator('.transcript-chapter')).toHaveCount(2);
      await expect(page.locator('#analysis-version')).toContainText('2개 목차 시작·제목 검토 필요');
      expect(await page.locator('#chapter-list button').nth(0).getAttribute('aria-label')).toContain('제목이 구간 전체를 대표하는지');
      expect(await page.locator('#chapter-list button').nth(1).getAttribute('title')).toContain('목차 시작 지점을');
      await expect(page.locator('#analysis-generate')).toBeDisabled();
      await expect(page.locator('#analysis-generate')).toHaveText('목차 준비됨');
      await expect(page.locator('#chapter-count')).toHaveText('3개 · 준비 완료');
      // 개요 패널: 토글·전환·Escape·닫기 버튼은 초점을 되돌린다. 편집 중인 textarea 는 초점을 지킨다.
      await page.locator('#chapters-toggle').click();
      await expect(page.locator('#chapter-navigation')).toBeVisible();
      await expect(page.locator('#chapters-toggle')).toHaveAttribute('aria-expanded', 'true');
      // 곁 패널에는 하나만: 요약을 열면 목차가 닫힌다.
      await page.locator('#summary-toggle').click();
      await expect(page.locator('#whole-summary')).toBeVisible();
      await expect(page.locator('#chapter-navigation')).toBeHidden();
      await page.locator('#whole-summary .overview-close').focus();
      await page.keyboard.press('Escape');
      await expect(page.locator('#whole-summary')).toBeHidden();
      expect(await page.evaluate(() => document.activeElement.id)).toBe('summary-toggle');
      await page.locator('#chapters-toggle').click();
      await page.locator('#chapter-navigation .overview-close').click();
      await expect(page.locator('#chapter-navigation')).toBeHidden();
      await page.locator('#chapters-toggle').click();
      await page.locator('#chapters-toggle').click();
      await expect(page.locator('#chapter-navigation')).toBeHidden();
      await page.locator('#edit').click(); // 코드로 토글하면 textarea 초점이 남고, 포인터 클릭은 토글 버튼에 초점을 준다.
      await page.locator('.segment textarea').nth(3).focus();
      await page.evaluate(() => document.querySelector('#chapters-toggle').click());
      await page.locator('#chapter-navigation .overview-close').click();
      expect(await page.evaluate(() => document.activeElement.matches('.segment textarea'))).toBe(true);
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 영상이 불러오기 전의 이동은 metadata 를 기다렸다가 찾아가고, 범위 밖 목차는 오류를 알린다.
      expect(await page.evaluate(() => document.querySelector('#review-video').readyState)).toBe(0);
      await page.locator('#chapters-toggle').click();
      await page.locator('#chapter-list button').nth(1).click();
      await expect(page.locator('#analysis-status')).toHaveText('영상을 불러온 뒤 선택한 목차로 이동합니다.');
      release();
      holdSource = null;
      await page.waitForFunction(() => Math.abs(document.querySelector('#review-video').currentTime - 20) < .6, null, {
        timeout: 20000
      });
      await page.locator('#chapter-list button').nth(2).click();
      await expect(page.locator('#player-status')).toContainText('목차 시간이 영상 범위와 맞지 않습니다');
      await page.locator('#chapter-list button').nth(0).click();
      await page.waitForFunction(() => document.querySelector('#review-video').currentTime < .6);
      await page.waitForFunction(() => document.querySelector('#chapter-list button.active')?.dataset.chapter === 'chapter-001');
      expect(await page.evaluate(async () => [await ReviewPlayer.seek(NaN), await ReviewPlayer.seek(1, {
        expectedJob: 'other'
      })])).toEqual([false, false]);
      // 자막 제목 버튼으로도 이동한다.
      await page.locator('.transcript-chapter button').nth(1).click();
      await page.waitForFunction(() => Math.abs(document.querySelector('#review-video').currentTime - 20) < .6);
      // 다운로드: 있는 자료는 내려받고, 없는 자료와 요청 오류는 알린다.
      await page.locator('#download-toggle').click();
      const dl = page.waitForEvent('download');
      await page.locator('#download-analysis-txt').click();
      await dl;
      analysis = {
        ...done,
        available: false
      };
      await page.locator('#download-toggle').click();
      await page.evaluate(() => document.querySelector('#download-analysis-zip').click());
      await toast(page, '목차 갱신 후 다시');
      analysis = {
        ...done,
        getError: '합성 목차 조회 오류'
      };
      await page.evaluate(() => document.querySelector('#download-analysis-km101').onclick());
      await toast(page, '합성 목차 조회 오류');
      await page.evaluate(() => AnalysisUI.refresh());
      await expect(page.locator('#analysis-status')).toHaveText('합성 목차 조회 오류');
      // 열린 다운로드 메뉴는 오른쪽 곁 패널 아래쪽을 덮으므로 닫고 이어 간다(사용자도 바깥을 누르면 닫힘).
      await page.keyboard.press('Escape');
      await expect(page.locator('#download-menu')).toBeHidden();
      // 상태 표.
      const cases = [[{
        ...done,
        status: 'queued',
        available: false,
        phase: 'embedding',
        progress: .25
      }, '의미 임베딩으로 목차 경계를 찾고 있습니다.', '준비 중'], [{
        ...done,
        status: 'running',
        available: false,
        phase: 'waiting_resource'
      }, '목차 제목 모델 준비를 기다리고 있습니다. 요청한 자막은 보존됩니다.', '준비 중'], [{
        ...done,
        status: 'failed',
        available: false,
        error: '합성 생성 실패'
      }, '합성 생성 실패', '생성 실패'], [{
        ...done,
        status: 'stale',
        available: false,
        freshness: 'stale'
      }, '자막이나 분석 설정이 변경됐습니다. 목차를 갱신해주세요. · 저장 자막이 바뀌어 갱신이 필요합니다.', '갱신 필요'], [{
        status: 'unavailable',
        available: false,
        resource: {
          available: false,
          reason: '합성 모델 없음'
        }
      }, '자막 생성 후 목차를 준비할 수 있습니다.', '준비 전'], [{
        ...done,
        status: 'weird',
        available: false
      }, '목차 상태를 확인하고 있습니다.', '준비 전']];
      for (const [value, text, count] of cases) {
        await refresh(value);
        await expect(page.locator('#analysis-status')).toHaveText(text);
        await expect(page.locator('#chapter-count')).toHaveText(count);
      }
      await expect(page.locator('#analysis-resource')).toHaveText('');
      await refresh(cases[4][0]);
      await expect(page.locator('#analysis-resource')).toHaveText('합성 모델 없음');
      await expect(page.locator('#analysis-generate')).toBeDisabled();
      await refresh(cases[0][0]);
      await expect(page.locator('#analysis-progress')).toBeVisible();
      await expect(page.locator('#analysis-cancel')).toBeVisible();
      await page.locator('#analysis-cancel').click();
      await expect(page.locator('#analysis-status')).toHaveText('목차 생성이 취소됐습니다.');
      await refresh({
        ...cases[0][0],
        cancelError: '합성 취소 실패'
      });
      await page.locator('#analysis-cancel').click();
      await toast(page, '합성 취소 실패');
      await refresh({
        ...done,
        km101_ready: false,
        km101_reason: 'schema_upgrade_required'
      });
      await expect(page.locator('#analysis-generate')).toHaveText('AI 분석 형식으로 갱신');
      await expect(page.locator('#download-analysis-km101')).toBeDisabled();
      expect(await page.locator('#download-analysis-km101').getAttribute('title')).toContain('갱신해주세요');
      await refresh({
        ...done,
        status: 'queued',
        available: false,
        blocked_reason: 'CONFIG_CHANGED'
      });
      await expect(page.locator('#analysis-generate')).toHaveText('현재 설정으로 갱신');
      await expect(page.locator('#analysis-generate')).toBeEnabled();
      // 생성: 실패 알림, 그다음 대기 중이면 폴링을 이어 가는 성공.
      await refresh({
        ...done,
        status: 'failed',
        available: false,
        error: null,
        postError: '합성 요청 거부'
      });
      await page.locator('#analysis-generate').click();
      await toast(page, '합성 요청 거부');
      analysis.postError = null;
      await page.locator('#analysis-generate').click();
      await expect(page.locator('#chapter-count')).toHaveText('준비 중');
      expect(await page.evaluate(async () => {
        const s = state.selected;
        state.selected = null;
        AnalysisUI.sync();
        await AnalysisUI.refresh();
        state.selected = s;
        AnalysisUI.sync();
        return true;
      })).toBe(true);
      expect(posts.filter(p => p === 'generate').length).toBe(2);
      // 서버 종료는 폴링을 멈추고, 이후 새로 고침은 무시한다.
      await page.evaluate(() => {
        window.dispatchEvent(new Event('server-shutdown'));
      });
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`whole summary: phases, blocked states, legacy text, errors and cancel (${theme})`, async () => {
    let summary = {
        status: 'unavailable',
        available: false
      },
      analysis = {
        status: 'unavailable',
        available: false
      };
    const calls = [];
    const setup = async page => {
      await page.route('**/api/videos/*/analysis', r => r.fulfill({
        json: analysis
      }));
      await page.route(/\/api\/videos\/[^/]+\/summary(\/cancel)?$/, r => {
        const cancel = r.request().url().endsWith('/cancel'),
          post = r.request().method() === 'POST';
        if (post) calls.push(cancel ? 'cancel' : 'generate');
        if (post && summary.postError) return r.fulfill({
          status: 409,
          json: {
            detail: summary.postError
          }
        });
        if (!post && summary.getError) return r.fulfill({
          status: 500,
          json: {
            detail: summary.getError
          }
        });
        if (post) summary = {
          ...summary,
          status: cancel ? 'cancelled' : 'queued'
        };
        return r.fulfill({
          json: summary
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      const rev = await page.evaluate(() => state.result.job.revision),
        ids = await page.evaluate(() => state.result.segments.map(s => s.id));
      const set = async value => {
        summary = value;
        await page.evaluate(() => WholeSummaryUI.refresh());
      };
      const status = page.locator('#whole-summary-status'),
        badge = page.locator('#whole-summary-state'),
        button = page.locator('#summary-generate');
      await page.locator('#summary-toggle').click();
      await expect(status).toHaveText('아직 작성된 전체 요약이 없습니다.');
      await expect(badge).toHaveText('준비 전');
      await expect(button).toHaveText('전체 요약 생성');
      const progress = [[{
        phase: 'chapter_summary',
        progress: {
          chapter_index: 2,
          chapter_count: 5,
          chunk_index: 1,
          chunk_count: 3
        }
      }, '2/5번째 목차를 요약하고 있습니다. (1/3 구간)'], [{
        phase: 'chapter_summary',
        progress: {
          chunk_count: 1
        }
      }, '목차를 요약하고 있습니다.'], [{
        phase: 'chapter_reducing',
        progress: {
          chapter_index: 1,
          chapter_count: 2,
          group_index: 1,
          group_count: 2
        }
      }, '1/2번째 목차의 구간 요약을 합치고 있습니다. (1/2 묶음)'], [{
        phase: 'reducing',
        progress: {}
      }, '목차별 요약을 모으고 있습니다.'], [{
        phase: 'summary'
      }, '모든 목차의 내용을 종합해 전체 요약을 작성하고 있습니다.'], [{
        phase: 'saving'
      }, '전체 요약을 저장하고 있습니다.'], [{
        phase: 'waiting_resource'
      }, '전체 요약 모델을 준비하면 자동으로 이어서 작성합니다.'], [{
        phase: 'unknown'
      }, '전체 요약 작성하고 있습니다.']];
      for (const [extra, text] of progress) {
        await set({
          status: 'running',
          available: false,
          ...extra
        });
        await expect(status).toHaveText(text === '전체 요약 작성하고 있습니다.' ? '전체 요약을 작성하고 있습니다.' : text);
        await expect(badge).toHaveText('작성 중');
        await expect(page.locator('#summary-cancel')).toBeVisible();
      }
      await set({
        status: 'queued',
        available: false
      });
      await expect(badge).toHaveText('대기 중');
      await expect(status).toHaveText('전체 요약을 작성할 차례를 기다리고 있습니다.');
      // 취소 성공, 그다음 거부된 취소는 상태 줄에 오류를 보인다.
      await page.locator('#summary-cancel').click();
      await expect(badge).toHaveText('취소됨');
      await expect(button).toHaveText('전체 요약 다시 시도');
      await set({
        status: 'running',
        available: false,
        postError: '합성 취소 거부'
      });
      await page.locator('#summary-cancel').click();
      await expect(status).toHaveText('합성 취소 거부');
      await expect(status).toHaveClass(/error/);
      // 옛 설정에서의 실패, 막힌 이유, 자원 정보 없음, GET 실패.
      await set({
        status: 'failed',
        available: false,
        request_config_current: false
      });
      await expect(status).toHaveText('이전 요약 방식에서 실패했습니다. 새 전체 요약 방식으로 다시 생성해주세요.');
      await expect(badge).toHaveText('작성 실패');
      await set({
        status: 'queued',
        available: false,
        blocked_reason: 'CONFIG_CHANGED'
      });
      await expect(status).toHaveText('요약 설정이 바뀌었습니다. 진행 중인 요약을 취소한 뒤 다시 요청해주세요.');
      await set({
        status: 'queued',
        available: false,
        blocked_reason: 'CHAPTERS_REQUIRED'
      });
      await expect(status).toHaveText('목차와 제목이 준비되면 전체 요약을 작성합니다.');
      await set({
        status: 'unavailable',
        available: false,
        resource: {
          available: false,
          reason: '합성 요약 모델 없음'
        }
      });
      await expect(status).toContainText(' · 합성 요약 모델 없음');
      await expect(button).toBeDisabled();
      await set({
        getError: '합성 요약 조회 오류'
      });
      await expect(status).toContainText('합성 요약 조회 오류');
      await expect(status).toHaveClass(/error/);
      // 회귀 F10: 요청 오류는 혼자 보이며, 이전 응답의 자원 사유가 뒤에 붙지 않는다.
      await expect(status).not.toContainText('합성 요약 모델 없음');
      // 준비된 요약, 낡은 요약, 저장 안 한 초안 안내.
      await set({
        status: 'completed',
        available: true,
        source_revision: rev,
        result: {
          summary: '합성 전체 요약'
        }
      });
      await expect(page.locator('#whole-summary-content')).toHaveText('합성 전체 요약');
      await expect(badge).toHaveText('준비 완료');
      await expect(button).toBeDisabled();
      await expect(page.locator('#whole-summary-version')).toHaveText('');
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('요약 화면의 미저장 수정');
      await expect(badge).toHaveText('저장본 기준 · 미저장 수정 있음');
      await expect(status).toContainText('저장되지 않은 자막 수정은 반영되지 않습니다');
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      await set({
        status: 'completed',
        available: true,
        source_revision: rev + 5,
        freshness: 'stale',
        result: {
          summary: '오래된 요약'
        }
      });
      await expect(badge).toHaveText('갱신 필요');
      await expect(status).toContainText('현재 저장본으로 갱신이 필요합니다');
      await expect(button).toHaveText('전체 요약 갱신');
      // 현재 요약이 없으면 저장된 분석의 과거 요약을 보인다.
      analysis = {
        status: 'completed',
        available: true,
        km101_ready: true,
        source_revision: rev,
        resource: {
          available: true
        },
        result: {
          analysis_id: 'old',
          summary: '과거 분석 요약',
          chapters: [{
            id: 'chapter-001',
            title: '목차',
            start_ms: 0,
            end_ms: 1000,
            owned_segment_ids: [ids[0]]
          }]
        }
      };
      await page.evaluate(() => AnalysisUI.refresh());
      await set({
        status: 'unavailable',
        available: false
      });
      await expect(page.locator('#whole-summary-content')).toHaveText('과거 분석 요약');
      await expect(page.locator('#whole-summary-version')).toHaveText('과거 저장 요약 · 현재 저장 자막 기준');
      // 생성: 거부 후 대기. 요청 중 선택이 바뀌면 늦은 응답은 버린다.
      await set({
        status: 'failed',
        available: false,
        postError: '합성 생성 거부'
      });
      await button.click();
      await expect(status).toHaveText('합성 생성 거부');
      summary.postError = null;
      await button.click();
      await expect(badge).toHaveText('대기 중');
      expect(await page.evaluate(async () => {
        const s = state.selected;
        let release;
        const f = window.fetch;
        window.fetch = (...a) => new Promise(r => {
          release = () => r(f(...a));
        });
        WholeSummaryUI.sync();
        const p = document.querySelector('#summary-generate');
        document.querySelector('#summary-generate').disabled = false;
        p.click();
        state.selected = 'review-b';
        WholeSummaryUI.sync();
        release?.();
        window.fetch = f;
        await new Promise(r => setTimeout(r, 200));
        state.selected = s;
        WholeSummaryUI.sync();
        return true;
      })).toBe(true);
      expect(calls.length).toBeGreaterThanOrEqual(4);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`structural editor: reflow, validation, stale previews, quality suggestions, gaps and history cap (${theme})`, async () => {
    let reflow = null,
      holdSource = null,
      release;
    const setup = async page => {
      holdSource = new Promise(r => release = r);
      await page.route('**/api/videos/review-a/source', async r => {
        if (holdSource) await holdSource;
        return r.continue();
      });
      await page.route('**/api/videos/*/reflow', async r => {
        const body = r.request().postDataJSON();
        const value = typeof reflow === 'function' ? await reflow(body) : reflow;
        return value.status ? r.fulfill({
          status: value.status,
          json: {
            detail: value.detail
          }
        }) : r.fulfill({
          json: value
        });
      });
      // review-b: 짧은·긴·빠른·반복·겹치는 자막과 앞뒤 공백 구간.
      await page.route('**/api/videos/review-b/subtitles', async r => {
        if (r.request().method() !== 'GET') return r.continue();
        const res = await r.fetch(),
          d = await res.json();
        const base = d.segments[0];
        const cue = (i, start, end, text) => ({
          ...base,
          id: d.segments[i].id,
          sequence: i + 1,
          start,
          end,
          saved_text: text,
          original_text: text,
          source_ids: undefined
        });
        d.segments = [cue(0, 12, 12.5, '짧음'), cue(1, 13, 22, '아주 긴 표시 시간을 가진 자막입니다'), cue(2, 22, 23, '일이삼사오육칠팔구십일이삼사오육칠팔구십일이삼'), cue(3, 23, 25, '같은 문구 반복 확인'), cue(4, 25.5, 27, '같은 문구 반복 확인'), cue(5, 28, 30, '겹치지 않는 자막'), cue(6, 40, 42, '공백 뒤 자막')];
        return r.fulfill({
          json: d
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      const dialogButton = name => page.locator('.segment-dialog[open]').getByRole('button', {
        name,
        exact: true
      });
      const apply = () => dialogButton('확인하고 초안에 적용').click();
      await page.locator('#edit').click();
      await expect(page.getByRole('button', {
        name: '구간 편집 실행 취소',
        exact: true
      })).toBeDisabled();
      expect(await page.evaluate(() => {
        SegmentEditor.undo();
        return state.result.segments.length;
      })).toBe(24);
      // 자동 정리: 검토 경고와 함께 적용, 미적용, 요청 오류, 잘못된 결과, 요청 중 수정.
      const ids = await page.evaluate(() => state.result.segments.map(s => s.id));
      reflow = body => ({
        note: '합성 정리 결과',
        report: {
          applied: true,
          needs_review: true
        },
        segments: [{
          ...body.segments[0],
          end: body.segments[1].end,
          text: body.segments[0].text + ' ' + body.segments[1].text,
          saved_text: body.segments[0].text + ' ' + body.segments[1].text,
          source_ids: [ids[0], ids[1]],
          _changed: true
        }, ...body.segments.slice(2).map(s => ({
          ...s,
          saved_text: s.text
        }))]
      });
      const tidy = page.getByRole('button', {
        name: '자막 자동 정리',
        exact: true
      });
      await tidy.click();
      await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('합성 정리 결과');
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toContainText('정리가 어려워');
      await apply();
      await expect(page.locator('#subtitle-rows .segment')).toHaveCount(23);
      // 회귀 F5: 적용하면 행이 다시 그려진다. 키보드 초점은 <body> 가 아니라 수정한 자막에 남는다.
      expect(await page.evaluate(() => document.activeElement.closest('.segment')?.dataset.segment)).toBe(ids[0]);
      await expect(page.getByRole('button', {
        name: '구간 편집 실행 취소',
        exact: true
      })).toBeEnabled();
      await page.getByRole('button', {
        name: '구간 편집 실행 취소',
        exact: true
      }).click();
      await expect(page.locator('#subtitle-rows .segment')).toHaveCount(24);
      await toast(page, '실행 취소했습니다');
      reflow = {
        note: '정리할 구간이 없습니다.',
        report: {
          applied: false
        },
        segments: []
      };
      await tidy.click();
      await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('정리할 구간이 없습니다.');
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(0);
      await dialogButton('닫기').click();
      reflow = {
        status: 503,
        detail: '합성 정리 실패'
      };
      await tidy.click();
      await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('합성 정리 실패');
      await dialogButton('닫기').click();
      const invalid = async (segments, message) => {
        reflow = {
          note: '검사',
          report: {
            applied: true
          },
          segments
        };
        await tidy.click();
        await expect(page.locator('.segment-dialog[open] [role=alert]')).toContainText(message);
        await dialogButton('닫기').click();
      };
      const s = (id, start, end, text = '문구') => ({
        id,
        start,
        end,
        saved_text: text,
        original_text: text,
        source_ids: [id]
      });
      await invalid([], '최소 1개');
      await invalid([s('a', 1, 1)], '시간 역전');
      await invalid([s('a', 0, 1), s('a', 2, 3)], '시간 역전');
      await invalid([s('a', 0, 99)], '영상 길이 초과');
      await invalid([s('a', 0, 1, '  ')], '문구가 비었거나');
      await invalid([s('a', 0, 1, '두\n\n줄')], '빈 줄');
      await invalid([s('a', 0, 1), s('b', 5, 6), s('c', 2, 3)], '003번 자막의 시작 시각이 앞선 자막보다 이릅니다');
      // 회귀 F9: 겹침 거부 문구는 시간 수정만이 아니라 자동 정리·병합·분할에도 맞는 공용 문구다.
      await invalid(Array.from({
        length: 8
      }, (_, i) => ({
        ...s('o' + i, 0, 10),
        _changed: i === 0
      })), '겹치는 자막이 있어 변경은 적용되지 않았습니다');
      let releaseReflow;
      reflow = async body => {
        await new Promise(r => releaseReflow = r);
        return {
          note: '늦은 결과',
          report: {
            applied: true
          },
          segments: body.segments.map(x => ({
            ...x,
            saved_text: x.text
          }))
        };
      };
      await tidy.click();
      await page.waitForFunction(() => document.querySelector('.segment-dialog[open] [role=status]'));
      await page.evaluate(() => {
        const t = document.querySelector('.segment textarea');
        t.value = '정리 중 바뀐 초안';
        t.dispatchEvent(new Event('input', {
          bubbles: true
        }));
      });
      releaseReflow();
      await page.waitForTimeout(300);
      await expect(page.locator('.segment-dialog[open] [role=status]')).toHaveText('자막 구간을 정리하고 있습니다.');
      await dialogButton('닫기').click();
      // 키보드만으로 병합: 메뉴 항목에서 Enter, 확인에서 Enter, 초점은 합친 자막으로.
      await page.locator('#subtitle-rows .segment').nth(3).locator('.segment-menu summary').focus();
      await page.keyboard.press('Enter');
      await page.locator('#subtitle-rows .segment').nth(3).locator('.segment-menu').getByRole('button', {
        name: '다음과 병합',
        exact: true
      }).focus();
      await page.keyboard.press('Enter');
      await dialogButton('확인하고 초안에 적용').focus();
      await page.keyboard.press('Enter');
      await expect(page.locator('#subtitle-rows .segment')).toHaveCount(23);
      expect(await page.evaluate(() => {
        const row = document.activeElement.closest('.segment');
        return row && [...document.querySelectorAll('#subtitle-rows .segment')].indexOf(row);
      })).toBe(3);
      await page.getByRole('button', {
        name: '구간 편집 실행 취소',
        exact: true
      }).focus();
      await page.keyboard.press('Enter');
      await expect(page.locator('#subtitle-rows .segment')).toHaveCount(24);
      // 회귀 F6: 실행 취소는 자기 버튼을 다시 그린다. 더 취소할 것이 없으면 초점은 첫 자막으로.
      expect(await page.evaluate(() => document.activeElement.matches('#subtitle-rows .segment textarea'))).toBe(true);
      // 초안이 바뀌기 전에 만든 미리보기는 적용을 거부한다.
      const first = page.locator('#subtitle-rows .segment').first();
      await first.locator('.segment-menu summary').click();
      await first.locator('.segment-menu').getByRole('button', {
        name: '다음과 병합',
        exact: true
      }).click();
      await page.evaluate(() => {
        const t = document.querySelectorAll('.segment textarea')[1];
        t.value = '미리보기 후 바뀐 문구';
        t.dispatchEvent(new Event('input', {
          bubbles: true
        }));
      });
      await apply();
      await toast(page, '편집 내용이 바뀌었습니다');
      await dialogButton('닫기').click();
      // 저장 중·한글 조합 중에는 구조 편집을 막는다.
      await page.evaluate(() => {
        state.busy = true;
      });
      await first.locator('.segment-menu').getByRole('button', {
        name: '시간 수정',
        exact: true
      }).click();
      await toast(page, '수정 모드에서 저장이 끝난 후');
      await page.evaluate(() => {
        state.busy = false;
      });
      await page.evaluate(() => {
        document.querySelector('.segment textarea').dataset.composing = 'true';
      });
      await first.locator('.segment-menu').getByRole('button', {
        name: '시간 수정',
        exact: true
      }).click();
      await toast(page, '한글 입력을 완료한 뒤');
      await page.evaluate(() => {
        delete document.querySelector('.segment textarea').dataset.composing;
      });
      // '현재 영상 시각 사용' 은 영상이 불러와져야 한다. 그 뒤 칸을 채우고 낡은 미리보기를 지운다.
      await first.locator('.segment-menu').getByRole('button', {
        name: '시간 수정',
        exact: true
      }).click();
      await dialogButton('시간 수정 미리보기').click();
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(1);
      await page.locator('.segment-dialog[open] .edit-field').first().getByRole('button', {
        name: '현재 영상 시각 사용'
      }).click();
      await toast(page, '영상을 먼저 불러와주세요');
      release();
      holdSource = null;
      await page.waitForFunction(() => document.querySelector('#review-video').readyState >= 1);
      await page.evaluate(() => {
        document.querySelector('#review-video').currentTime = 1.25;
      });
      await page.locator('.segment-dialog[open] .edit-field').first().getByRole('button', {
        name: '현재 영상 시각 사용'
      }).click();
      await expect(page.getByRole('textbox', {
        name: '시작 시각',
        exact: true
      })).toHaveValue('00:00:01.250');
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(0);
      await dialogButton('시간 수정 미리보기').click();
      await apply();
      // 인접 공백 범위 밖 추가는 거부하고, 커서가 움직이면 분할 미리보기를 지운다.
      const second = page.locator('#subtitle-rows .segment').nth(1);
      await second.locator('.segment-menu summary').click();
      await second.locator('.segment-menu').getByRole('button', {
        name: '앞에 추가',
        exact: true
      }).click();
      await page.getByRole('textbox', {
        name: '추가할 자막 문구'
      }).fill('범위 밖');
      await page.getByRole('textbox', {
        name: '시작 시각',
        exact: true
      }).fill('00:00:00.000');
      await dialogButton('추가 미리보기').click();
      await toast(page, '인접 공백 범위 안으로');
      await dialogButton('닫기').click();
      await second.locator('.segment-menu').getByRole('button', {
        name: '자막 분할',
        exact: true
      }).click();
      const box = page.getByRole('textbox', {
        name: '텍스트 분할 위치'
      });
      await box.evaluate(e => {
        e.setSelectionRange(4, 4);
        e.dispatchEvent(new Event('click'));
      });
      await page.getByRole('textbox', {
        name: '분할 시각',
        exact: true
      }).fill('00:00:03.500');
      await dialogButton('분할 미리보기').click();
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(1);
      await box.evaluate(e => {
        e.setSelectionRange(6, 6);
        e.dispatchEvent(new Event('keyup'));
      });
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toHaveCount(0);
      await box.evaluate(e => e.dispatchEvent(new Event('select')));
      await dialogButton('닫기').click();
      // 실행 취소 기록은 구조 스냅숏 30개까지만 남긴다.
      const depth = await page.evaluate(async () => {
        for (let i = 0; i < 32; i++) {
          SegmentEditor.timeEdit(state.result.segments[2].id);
          document.querySelector('.segment-dialog[open] .segment-action[aria-label="시간 수정 미리보기"]').click();
          document.querySelector('.segment-dialog[open] .edit-preview .segment-action').click();
        }
        let n = 0;
        while (document.querySelector('[aria-label="구간 편집 실행 취소"]') && !document.querySelector('[aria-label="구간 편집 실행 취소"]').disabled) {
          document.querySelector('[aria-label="구간 편집 실행 취소"]').click();
          n++;
          if (n > 40) break;
        }
        return n;
      });
      expect(depth).toBe(30);
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // review-b 의 품질 제안·공백 행과 그 버튼들.
      await page.locator('#next').click();
      await page.waitForFunction(() => state.selected === 'review-b' && state.result?.segments.length === 7 && !state.loading);
      await page.locator('#edit').click();
      await expect(page.locator('.segment-gap')).toHaveCount(3);
      await expect(page.locator('#subtitle-rows > .segment-gap').last()).toContainText('자막 없음');
      const suggested = i => page.locator('#subtitle-rows .segment').nth(i).locator('.segment-suggested');
      await expect(suggested(0).getByRole('button')).toHaveText(['이전과 병합', '다음과 병합']);
      await expect(suggested(1).getByRole('button')).toHaveText(['자막 분할']);
      await expect(suggested(2).getByRole('button')).toHaveText(['자막 분할']);
      await expect(suggested(4).getByRole('button')).toHaveText(['시간 수정']);
      await expect(suggested(5).getByRole('button')).toHaveCount(0);
      await suggested(0).getByRole('button', {
        name: '다음과 병합'
      }).click();
      await expect(page.locator('.segment-dialog[open] h3')).toHaveText('인접 자막 병합');
      await dialogButton('닫기').click();
      await suggested(0).getByRole('button', {
        name: '이전과 병합'
      }).click();
      await toast(page, '인접 자막이 없습니다');
      await suggested(1).getByRole('button', {
        name: '자막 분할'
      }).click();
      await expect(page.locator('.segment-dialog[open] h3')).toHaveText('자막 분할');
      await dialogButton('닫기').click();
      await suggested(4).getByRole('button', {
        name: '시간 수정'
      }).click();
      await expect(page.locator('.segment-dialog[open] h3')).toHaveText('자막 시간 수정');
      await dialogButton('닫기').click();
      await page.locator('.segment-gap').first().getByRole('button', {
        name: '자막 추가'
      }).click();
      await expect(page.locator('.segment-dialog[open] h3')).toHaveText('자막 직접 추가');
      await dialogButton('닫기').click();
      // 긴 이웃끼리 병합하면 읽기 어려움과 사이 쉼을 경고한다.
      await page.locator('#subtitle-rows .segment').nth(5).locator('.segment-menu summary').click();
      await page.locator('#subtitle-rows .segment').nth(5).locator('.segment-menu').getByRole('button', {
        name: '다음과 병합',
        exact: true
      }).click();
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toContainText('발화 사이 공백');
      await expect(page.locator('.segment-dialog[open] .edit-preview')).toContainText('가독성 확인');
      await dialogButton('닫기').click();
      // 입력하면 품질 갱신을 예약하고, 고친 자막의 제안은 사라진다.
      await page.locator('#subtitle-rows .segment').nth(2).locator('textarea').fill('짧게');
      await expect(suggested(2).getByRole('button')).toHaveCount(0);
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 기능 정보로 구조 편집이 꺼짐: 편집기 버튼 없이 일반 글자 초안만.
      await page.evaluate(() => {
        state.config.capabilities.structural_editing = 0;
        state.config.capabilities.clip_retry = 0;
        state.config.capabilities.subtitle_reflow = 0;
      });
      await page.locator('#edit').click();
      await expect(page.locator('.segment-actions')).toHaveCount(0);
      await expect(page.locator('[aria-label="구간 편집 실행 취소"]')).toHaveCount(0);
      expect(await page.evaluate(() => SegmentEditor.payload())).toEqual({
        changes: []
      });
      await page.locator('#cancel').click();
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`clip retry polling, stale results, empty candidates and structural comparison groups (${theme})`, async () => {
    let script = [],
      cancels = 0,
      created = 0;
    const setup = async page => {
      await page.route('**/api/videos/*/clip-retry', r => {
        created++;
        const first = script.shift();
        return first.status_code ? r.fulfill({
          status: first.status_code,
          json: {
            detail: first.detail
          }
        }) : r.fulfill({
          json: {
            id: 'retry-' + created,
            ...first
          }
        });
      });
      await page.route(/\/api\/clip-retries\/[^/]+$/, r => r.fulfill({
        json: script.length > 1 ? script.shift() : script[0]
      }));
      await page.route('**/api/clip-retries/*/cancel', r => {
        cancels++;
        return r.fulfill({
          status: cancels === 1 ? 500 : 200,
          json: {
            status: 'cancelled'
          }
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      const open1 = async i => {
        const row = page.locator('#subtitle-rows .segment').nth(i),
          menu = row.locator('.segment-menu');
        if (!(await menu.evaluate(e => e.open))) await menu.locator('summary').click();
        await menu.getByRole('button', {
          name: '구간 다시 인식',
          exact: true
        }).click();
      };
      const status = page.locator('.segment-dialog[open] [role=status]'),
        close = () => page.locator('.segment-dialog[open]').getByRole('button', {
          name: '닫기',
          exact: true
        }).click();
      await page.locator('#edit').click();
      // queued -> running -> completed, 빈 후보와 문맥 없음.
      script = [{
        status: 'queued'
      }, {
        status: 'running'
      }, {
        status: 'completed',
        result: {
          candidate: '',
          context: ''
        }
      }];
      await open1(3);
      await expect(status).toHaveText('선택 구간과 앞뒤 음성을 다시 인식하고 있습니다.', {
        timeout: 5000
      });
      await expect(status).toHaveText('후보를 확인하거나 수정한 뒤 초안에 적용할 수 있습니다.', {
        timeout: 8000
      });
      await expect(page.locator('.segment-dialog[open]')).toContainText('정렬된 단어가 없습니다');
      await expect(page.locator('.segment-dialog[open]')).toContainText('인식된 문구가 없습니다.');
      // 초안이 바뀐 뒤의 미리보기는 거부한다.
      await page.evaluate(() => {
        const t = document.querySelectorAll('.segment textarea')[5];
        t.value = '재인식 중 바뀐 초안';
        t.dispatchEvent(new Event('input', {
          bubbles: true
        }));
      });
      await page.getByRole('button', {
        name: '후보 미리보기',
        exact: true
      }).click();
      await toast(page, '편집 내용이 바뀌었습니다');
      await close();
      // 메시지 없는 실패는 취소로 읽히고, 폴링 중 수정은 완료 결과를 무효로 만든다.
      script = [{
        status: 'queued'
      }, {
        status: 'failed'
      }];
      await open1(3);
      await expect(status).toHaveText('구간 다시 인식이 취소되었습니다.', {
        timeout: 8000
      });
      await close();
      script = [{
        status: 'queued'
      }, {
        status: 'completed',
        result: {
          candidate: '후보',
          context: '문맥'
        }
      }];
      await open1(3);
      await page.evaluate(() => {
        const t = document.querySelectorAll('.segment textarea')[6];
        t.value = '폴링 중 바뀐 초안';
        t.dispatchEvent(new Event('input', {
          bubbles: true
        }));
      });
      await expect(status).toHaveText('편집 내용이 바뀌었습니다. 다시 선택해주세요.', {
        timeout: 8000
      });
      await close();
      // 폴링 중 닫으면 한 번만 취소하고(실패하는 취소는 무시), 첫 응답 전에 닫아도 취소한다.
      script = [{
        status: 'queued'
      }];
      await open1(3);
      await page.waitForTimeout(300);
      await close();
      await expect.poll(() => cancels).toBe(1);
      let hold;
      await page.route('**/api/videos/*/clip-retry', async r => {
        await new Promise(x => hold = x);
        created++;
        return r.fulfill({
          json: {
            id: 'retry-late',
            status: 'queued'
          }
        });
      });
      await open1(3);
      await page.waitForTimeout(200);
      await close();
      hold();
      await expect.poll(() => cancels).toBe(2);
      await page.unroute('**/api/videos/*/clip-retry');
      await page.route('**/api/videos/*/clip-retry', r => r.fulfill({
        status: 409,
        json: {
          detail: '합성 재인식 거부'
        }
      }));
      await open1(3);
      await expect(status).toHaveText('합성 재인식 거부');
      await close();
      // 다시 시도 전에 구조 변경을 저장해야 하고, 모르는 구간은 알린다.
      const row = page.locator('#subtitle-rows .segment').first();
      await row.locator('.segment-menu summary').click();
      await row.locator('.segment-menu').getByRole('button', {
        name: '다음과 병합',
        exact: true
      }).click();
      await page.locator('.segment-dialog[open]').getByRole('button', {
        name: '확인하고 초안에 적용',
        exact: true
      }).click();
      await open1(2);
      await toast(page, '구간 구조 변경을 저장한 뒤');
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 구조 비교: 병합·분할·삭제·추가 묶음과 빈 저장 목록.
      const groups = await page.evaluate(() => {
        const o = (id, start, end, t) => ({
          id,
          start,
          end,
          sequence: 0,
          original_text: t,
          saved_text: t
        });
        const keep = state.result;
        state.result = {
          ...keep,
          structure_edited: true,
          original_segments: [o('a', 0, 1, '가'), o('b', 1, 2, '나'), o('c', 2, 3, '다'), o('d', 3, 4, '라')],
          segments: [{
            ...o('m', 0, 2, ''),
            saved_text: '가 나',
            source_ids: ['a', 'b']
          }, {
            ...o('s1', 2, 2.5, ''),
            saved_text: '다',
            source_ids: ['c']
          }, {
            ...o('s2', 2.5, 3, ''),
            saved_text: '추가',
            source_ids: ['c']
          }, {
            ...o('n', 5, 6, ''),
            saved_text: '새 자막',
            source_ids: []
          }]
        };
        showCompare();
        const rows = [...document.querySelectorAll('#diff-body .diff-row')].map(r => [JSON.parse(r.dataset.originalIds), JSON.parse(r.dataset.savedIds), r.classList.contains('changed')]);
        const count = $('diff-count').textContent;
        $('compare-dialog').close();
        state.result = {
          ...keep,
          structure_edited: true,
          original_segments: undefined,
          segments: []
        };
        showCompare();
        const empty = document.querySelector('#diff-body .diff-empty')?.textContent;
        $('compare-dialog').close();
        state.result = keep;
        return {
          rows,
          count,
          empty
        };
      });
      expect(groups.rows).toEqual([[['a', 'b'], ['m'], true], [['c'], ['s1', 's2'], true], [['d'], [], true], [[], ['n'], true]]);
      expect(groups.count).toBe('원본 4개 · 저장본 4개 · 비교 4개 묶음 · 변경 4개');
      expect(groups.empty).toBe('인식된 자막 구간이 없습니다.');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`dictionary review hints: keyboard apply, stale text, length limit, fallbacks, retries and errors (${theme})`, async () => {
    let mode = 'issues',
      version = 'v1',
      calls = 0;
    const issue = (text, original, suggestion, extra = {}) => {
      const start = text.indexOf(original),
        end = start + original.length;
      return {
        source: 'dictionary',
        start,
        end,
        original,
        suggestion,
        change: {
          start,
          end,
          replacement: suggestion
        },
        ...extra
      };
    };
    const setup = async page => {
      await page.unroute('**/api/videos/*/review');
      await page.route('**/api/videos/*/review', async r => {
        calls++;
        const d = r.request().postDataJSON();
        if (mode === '429') {
          mode = 'issues';
          return r.fulfill({
            status: 429,
            json: {
              detail: 'busy'
            }
          });
        }
        if (mode === 'html') return r.fulfill({
          status: 500,
          contentType: 'text/html',
          body: '<b>x</b>'
        });
        if (mode === 'abort') return r.abort('connectionrefused');
        if (mode === 'detail') return r.fulfill({
          status: 409,
          json: {
            detail: '합성 검토 충돌'
          }
        });
        return r.fulfill({
          json: {
            dictionary_version: version,
            items: d.segments.map(s => ({
              ...s,
              issues: [['작업', '업무'], ['장비', '기기']].filter(([o]) => s.text.includes(o)).map(([o, n]) => issue(s.text, o, n, o === '장비' ? {
                spacing_edits: [{
                  start: s.text.indexOf(o),
                  end: s.text.indexOf(o) + 2
                }]
              } : {}))
            }))
          }
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      await page.locator('#edit').click();
      const notice = page.locator('#korean-review-notice');
      await expect(notice).toBeVisible();
      const row = i => page.locator('#subtitle-rows .segment').nth(i),
        hints = i => row(i).locator('.review-hint');
      await expect(hints(0)).toHaveCount(2, {
        timeout: 20000
      });
      await expect(row(0).locator('mark')).toHaveCount(2);
      // 키보드 적용(Enter)은 남은 제안 위치를 옮기고, 반복 keydown 은 무시한다.
      await hints(0).first().focus();
      await page.keyboard.press('Enter');
      await expect(row(0).locator('textarea')).toHaveValue('업무 전에는 장비 상태를 먼저 확인합니다.');
      await expect(notice).toContainText('교정을 초안에 적용했습니다');
      await expect(hints(0)).toHaveCount(1);
      await hints(0).first().dispatchEvent('keydown', {
        key: ' ',
        repeat: true
      });
      await expect(row(0).locator('textarea')).toHaveValue('업무 전에는 장비 상태를 먼저 확인합니다.');
      await hints(0).first().focus();
      await page.keyboard.press(' ');
      await expect(row(0).locator('textarea')).toHaveValue('업무 전에는 기기 상태를 먼저 확인합니다.');
      // 검토 뒤 글자가 바뀌었으면 제안은 적용하지 않고 다시 검토한다.
      await expect(hints(1)).toHaveCount(2, {
        timeout: 20000
      });
      await row(1).locator('textarea').evaluate(e => {
        e.value = e.value + ' ';
      });
      await hints(1).first().click();
      await expect(notice).toContainText('문구가 바뀌어 다시 검토합니다');
      // execCommand 를 못 쓰면 setRangeText 로 대신하고, 잘못 들어가면 확인 문구를 보인다.
      await expect(hints(2)).toHaveCount(2, {
        timeout: 20000
      });
      await page.evaluate(() => {
        window.__exec = document.execCommand;
        document.execCommand = () => {
          throw new Error('blocked');
        };
      });
      await hints(2).first().click();
      await expect(row(2).locator('textarea')).toHaveValue(/^업무 전에는/);
      await expect(hints(3)).toHaveCount(2, {
        timeout: 20000
      });
      await page.evaluate(() => {
        document.execCommand = () => {
          const t = document.activeElement;
          t.value = '엉뚱한 결과';
          return true;
        };
      });
      await hints(3).first().click();
      await expect(notice).toContainText('적용 결과를 확인해주세요');
      await page.evaluate(() => {
        document.execCommand = window.__exec;
      });
      // maxLength 를 넘게 될 교체는 거부한다.
      await expect(hints(4)).toHaveCount(2, {
        timeout: 20000
      });
      await row(4).locator('textarea').evaluate(e => {
        e.maxLength = e.value.length - 1;
      });
      await hints(4).first().evaluate(b => b.click());
      await expect(notice).toContainText('최대 글자 수를 초과');
      // 아주 긴 자막은 건너뛰고 세며, 한글 조합 중에는 그 자막의 검토를 쉰다.
      await row(5).locator('textarea').fill('가'.repeat(1001));
      await expect(notice).toContainText('긴 구간 1개는 수동 확인', {
        timeout: 20000
      });
      await row(6).locator('textarea').dispatchEvent('compositionstart');
      await row(6).locator('textarea').fill('작업 입력 중');
      await row(6).locator('textarea').dispatchEvent('compositionend');
      await expect(hints(6)).toHaveCount(1, {
        timeout: 20000
      });
      // 요청 한도(429)는 다시 시도하고, 사전 버전이 바뀌면 저장된 제안을 비우며, 오류는 안내줄에 보인다.
      mode = '429';
      version = 'v2';
      await row(7).locator('textarea').fill('작업 재시도');
      await expect(hints(7)).toHaveCount(1, {
        timeout: 20000
      });
      mode = 'html';
      await row(8).locator('textarea').fill('작업 실패');
      await expect(notice).toContainText('검토 불가 · 편집과 저장은 계속 가능합니다.', {
        timeout: 20000
      });
      mode = 'detail';
      await row(8).locator('textarea').fill('작업 충돌');
      await expect(notice).toContainText('합성 검토 충돌', {
        timeout: 20000
      });
      mode = 'abort';
      await row(8).locator('textarea').fill('작업 연결 끊김');
      await expect(notice).toContainText('검토 불가 · 편집과 저장은 계속 가능합니다.', {
        timeout: 20000
      });
      await expect(notice).not.toContainText('Failed');
      mode = 'issues';
      // 저장하면 적용한 쌍을 사전 학습 제외 목록으로 보낸다.
      let excluded = null;
      await page.route('**/api/videos/*/dictionary-candidates', r => {
        excluded = r.request().postDataJSON().excluded_pairs;
        return r.fulfill({
          json: {
            dictionary_version: 'v2',
            candidates: []
          }
        });
      });
      await page.locator('#save').click();
      await page.waitForFunction(() => !state.busy && !state.editing);
      await expect.poll(() => excluded).toEqual(expect.arrayContaining([{
        incorrect: '작업',
        correct: '업무'
      }, {
        incorrect: '장비',
        correct: '기기'
      }]));
      await expect(page.locator('#dictionary-learning')).toBeHidden();
      await expect(notice).toBeHidden();
      // 서버 종료 뒤에는 검토를 더 돌리지 않는다.
      await page.evaluate(() => window.dispatchEvent(new Event('server-shutdown')));
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`dictionary learning: omitted list, load error and retry, duplicate registration and stale panels (${theme})`, async () => {
    let candidates = [],
      omitted = 0,
      loadFail = 0,
      added = 1;
    const setup = async page => {
      await page.route('**/api/videos/*/dictionary-candidates', r => loadFail-- > 0 ? r.fulfill({
        status: 503,
        json: {
          detail: '합성 후보 오류'
        }
      }) : r.fulfill({
        json: {
          dictionary_version: 'qa',
          omitted,
          candidates
        }
      }));
      await page.route('**/api/videos/*/dictionary-register', r => r.fulfill({
        json: {
          added
        }
      }));
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      const panel = page.locator('#dictionary-learning');
      const saveEdit = async text => {
        await page.locator('#edit').click();
        await page.locator('.segment textarea').first().fill(text);
        await page.locator('#save').click();
        await page.waitForFunction(() => !state.busy && !state.editing);
      };
      candidates = [{
        incorrect: '작업',
        correct: '업무',
        before: 'a',
        after: 'b'
      }, {
        incorrect: '장비',
        correct: '기기',
        before: 'c',
        after: 'd'
      }];
      omitted = 1;
      loadFail = 1;
      await saveEdit('학습 첫 저장');
      await expect(panel).toContainText('자막 저장은 완료됐습니다. 합성 후보 오류');
      await panel.getByRole('button', {
        name: '다시 확인'
      }).click();
      await expect(panel).toContainText('후보가 많아 우선 50개를 표시합니다.');
      const add = panel.getByRole('button', {
        name: '선택 항목 추가'
      });
      await expect(add).toBeDisabled();
      await panel.locator('input').nth(1).check();
      await expect(add).toBeEnabled();
      await panel.locator('input').nth(1).uncheck();
      await expect(add).toBeDisabled();
      await panel.locator('input').nth(1).check();
      added = 0;
      await add.click();
      await expect(panel.locator('strong')).toHaveText('이미 사전에 등록된 표현입니다.');
      await panel.getByRole('button', {
        name: '닫기'
      }).click();
      await expect(panel).toBeHidden();
      // 후보가 없으면 패널을 바로 닫고, 새 편집을 시작하면 열린 패널을 숨긴다.
      candidates = [];
      await saveEdit('학습 둘째 저장');
      await expect(panel).toBeHidden();
      candidates = [{
        incorrect: '가',
        correct: '나',
        before: 'a',
        after: 'b'
      }];
      omitted = 0;
      await saveEdit('학습 셋째 저장');
      await expect(panel).toContainText('추가할 표현만 선택해주세요.');
      await page.locator('#edit').click();
      await expect(panel).toBeHidden();
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 후보를 불러오는 중에 다른 영상을 고르면 낡은 응답은 버린다.
      let hold;
      await page.route('**/api/videos/*/dictionary-candidates', async r => {
        await new Promise(x => hold = x);
        return r.fulfill({
          json: {
            dictionary_version: 'qa',
            omitted: 0,
            candidates
          }
        });
      });
      await saveEdit('학습 넷째 저장');
      await page.locator('#next').click();
      await page.waitForFunction(() => state.selected === 'review-b' && !state.loading);
      hold();
      await page.waitForTimeout(300);
      await expect(panel).toBeHidden();
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`batch ZIP: plan, partial exclusion, polling failure, expiry, cancel and stale task (${theme})`, async () => {
    let task = {
        id: 'remembered-task',
        state: 'queued'
      },
      polls = ['error'],
      planFail = false,
      cancelFail = false,
      gate = null;
    const setup = async page => {
      await page.route('**/api/batches/*/download-plan?*', r => {
        const u = new URL(r.request().url());
        if (planFail) return r.fulfill({
          status: 409,
          json: {
            detail: '합성 계획 오류'
          }
        });
        return r.fulfill({
          json: {
            batch_id: 'B',
            format: u.searchParams.get('format'),
            encoding: u.searchParams.get('encoding'),
            plan_key: 'k',
            total: 3,
            available: 2,
            excluded_count: 1,
            files: [{
              filename: 'a.srt',
              relative_path: 'a.mp4'
            }, {
              filename: 'b.srt',
              relative_path: 'b.mp4'
            }],
            excluded: [{
              relative_path: 'c.mp4',
              reason: '추론 미완료'
            }]
          }
        });
      });
      await page.route('**/api/batches/*/downloads', r => {
        task = {
          id: 'T1',
          batch_id: r.request().url().split('/')[5],
          format: 'mp4',
          state: 'queued',
          available: 2,
          completed: 0,
          render_total: 2,
          render_completed: 0
        };
        return r.fulfill({
          json: task
        });
      });
      await page.route(/\/api\/batch-downloads\/[^/]+$/, async r => {
        if (gate) await gate;
        const next = polls.length ? polls.shift() : null;
        if (next === 'error') return r.fulfill({
          status: 404,
          json: {
            detail: '합성 작업 없음'
          }
        });
        if (next === 'blip') return r.abort('connectionrefused');
        if (next) task = {
          ...task,
          ...next
        };
        return r.fulfill({
          json: task
        });
      });
      await page.route('**/api/batch-downloads/*/cancel', r => cancelFail ? r.fulfill({
        status: 409,
        json: {
          detail: '합성 취소 실패'
        }
      }) : r.fulfill({
        json: {
          ...task,
          state: 'cancelled'
        }
      }));
      await page.route('**/api/batch-downloads/*/file', r => r.fulfill({
        status: 200,
        contentType: 'application/zip',
        headers: {
          'Content-Disposition': 'attachment; filename="x.zip"'
        },
        body: 'PK'
      }));
      await page.route('**/api/config', async r => {
        const res = await r.fetch(),
          c = await res.json();
        c.ffmpeg = {
          available: true,
          reason: ''
        };
        return r.fulfill({
          response: res,
          json: c
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup,
      storage: {
        'subtitle-batch-download': 'remembered-task'
      }
    });
    try {
      // 기억한 작업은 시작 시 상태를 확인하고, 404 면 실패로 표시하고 잊는다.
      await expect(page.locator('#batch-download-status')).toContainText('합성 작업 없음');
      expect(await page.evaluate(() => BangulStorage.getItem('subtitle-batch-download'))).toBeNull();
      // 계획 오류, 그다음 MP4 제외가 있는 일부 계획.
      const start = page.locator('#batch-download-start');
      planFail = true;
      await start.click();
      await page.locator('[data-batch-format=srt]').click();
      await toast(page, '합성 계획 오류');
      planFail = false;
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('ZIP 전 미저장');
      await start.click();
      await page.locator('[data-batch-format=mp4]').click();
      await expect(page.locator('#batch-download-dialog')).toBeVisible();
      await expect(page.locator('#batch-confirm-dirty')).toBeVisible();
      await expect(page.locator('#batch-confirm-mp4')).toBeVisible();
      await expect(page.locator('#batch-confirm-excluded li')).toHaveText('c.mp4: 추론 미완료');
      await expect(page.locator('#batch-confirm-submit')).toHaveText('가능한 2개만 ZIP 준비');
      await page.locator('#batch-confirm-close').click();
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      await start.click();
      await page.locator('#batch-download-encoding').selectOption('cp949');
      const plan = page.waitForRequest('**/download-plan?*');
      await page.locator('[data-batch-format=smi]').click();
      expect((await plan).url()).toContain('encoding=cp949');
      // 제출 후 렌더링·압축을 거쳐 준비 완료까지, ZIP 은 자동으로 한 번만 내려받는다.
      // 중간에 상태 확인이 한 번 끊겨도(blip) 실패로 끝내지 않고 다음 주기에 이어 묻는다.
      polls = [{
        state: 'rendering',
        render_completed: 1,
        current_name: 'a.mp4'
      }, 'blip', {
        state: 'zipping',
        render_completed: 2,
        completed: 1
      }, {
        state: 'ready',
        completed: 2
      }, {
        state: 'ready',
        completed: 2
      }];
      const dl = page.waitForEvent('download');
      await page.locator('#batch-confirm-submit').click();
      await dl;
      await expect(page.locator('#batch-download-status')).toContainText('ZIP 준비 완료');
      await expect(page.locator('#batch-download-file')).toBeVisible();
      // 직접 받기: 아직 내려받는 중이면 새 다운로드 없음, 만료면 오류.
      const file = page.locator('#batch-download-file'),
        status = page.locator('#batch-download-status');
      polls = [{
        state: 'ready',
        downloading: true
      }];
      await file.evaluate(b => {
        b.hidden = false;
        b.disabled = false;
        b.click();
      });
      await expect(status).toContainText('ZIP 전송 중');
      polls = [{
        state: 'expired',
        downloading: false
      }];
      await file.evaluate(b => {
        b.hidden = false;
        b.disabled = false;
        b.click();
      });
      await expect(status).toContainText('ZIP 보관 시간 만료');
      // 취소: 실패 후 성공.
      task = {
        ...task,
        state: 'queued',
        downloading: false
      };
      polls = [];
      cancelFail = true;
      await page.locator('#batch-download-cancel').evaluate(b => {
        b.hidden = false;
        b.click();
      });
      await toast(page, '합성 취소 실패');
      cancelFail = false;
      await page.locator('#batch-download-cancel').evaluate(b => b.click());
      await expect(page.locator('#batch-download-status')).toContainText('취소됨');
      // 회귀 F8: 취소가 응답할 때 진행 중이던 조회가 대기 상태를 되살리면 안 된다.
      let open;
      gate = new Promise(r => open = r);
      await start.click();
      await page.locator('[data-batch-format=txt]').click();
      const polled = page.waitForRequest(/\/api\/batch-downloads\/T1$/);
      await page.locator('#batch-confirm-submit').click();
      await polled;
      await page.locator('#batch-download-cancel').click();
      await expect(page.locator('#batch-download-status')).toContainText('취소됨');
      open();
      gate = null;
      await page.waitForTimeout(500);
      await expect(page.locator('#batch-download-status')).toContainText('취소됨');
      // 제출 실패는 대화상자를 열어 두고, 그사이 바뀐 묶음의 계획은 버린다.
      await start.click();
      await page.locator('[data-batch-format=txt]').click();
      await page.route('**/api/batches/*/downloads', r => r.fulfill({
        status: 409,
        json: {
          detail: '합성 준비 거부'
        }
      }), {
        times: 1
      });
      await page.locator('#batch-confirm-submit').click();
      await toast(page, '합성 준비 거부');
      await page.locator('#batch-confirm-close').click();
      expect(await page.evaluate(async () => {
        const f = window.fetch,
          b = state.batch;
        window.fetch = async (...a) => {
          const r = await f(...a);
          state.batch = {
            ...b,
            id: 'switched'
          };
          return r;
        };
        document.querySelector('[data-batch-format=txt]').disabled = false;
        document.querySelector('[data-batch-format=txt]').click();
        await new Promise(r => setTimeout(r, 500));
        window.fetch = f;
        const open = document.querySelector('#batch-download-dialog').open;
        state.batch = b;
        return open;
      })).toBe(false);
      // 다른 묶음 작업의 상태 줄과 영상 이름이 있는 실패 작업의 상태 줄.
      await page.evaluate(() => {
        BatchDownloadUI.update();
      });
      expect(await page.evaluate(() => {
        state.batch = {
          ...state.batch
        };
        return document.querySelector('#batch-download-wrap').hidden;
      })).toBe(false);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`history dialog: load failure, select all, restore, failed change and pending close (${theme})`, async () => {
    const {
      page,
      errors,
      context
    } = await open('history', theme);
    try {
      const t = await token(page),
        url = page.url().replace(/\/$/, '');
      await page.request.post(url + '/api/qa/history-seed', {
        headers: {
          'X-Workspace-Token': t,
          Origin: url
        }
      });
      await page.route('**/api/history?*', r => r.fulfill({
        status: 500,
        json: {
          detail: '합성 기록 오류'
        }
      }), {
        times: 1
      });
      await page.locator('#batch-select').selectOption('__manage_history__');
      await expect(page.locator('#history-message')).toHaveText('합성 기록 오류');
      await expect(page.locator('#history-apply')).toBeDisabled();
      await page.locator('#history-refresh').click();
      await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length >= 3 && !document.querySelector('#history-refresh').disabled);
      await expect(page.locator('.history-blocked').first()).toBeVisible();
      // 전체 선택 후 하나 해제: 전체 체크박스가 중간 상태가 된다.
      await page.locator('#history-select-all').check();
      const count = await page.evaluate(() => Number(document.querySelector('#history-selected').textContent.match(/\d+/)[0]));
      expect(count).toBeGreaterThan(1);
      await page.locator('#history-list input:not([disabled])').first().uncheck();
      expect(await page.evaluate(() => document.querySelector('#history-select-all').indeterminate)).toBe(true);
      await page.locator('#history-list input:not([disabled])').first().check();
      await page.locator('#history-select-all').uncheck();
      await expect(page.locator('#history-selected')).toHaveText('0개 선택');
      // 실패한 변경은 목록을 다시 불러와도 문구를 지키고, 대기 중에는 Escape 가 막힌다.
      let release;
      await page.route('**/api/history', async r => {
        if (r.request().method() !== 'POST') return r.continue();
        await new Promise(x => release = x);
        return r.fulfill({
          status: 409,
          json: {
            detail: '합성 삭제 거부'
          }
        });
      });
      page.__dialog = d => d.accept();
      await page.locator('#history-list .history-row button:not([disabled])').first().click();
      await expect(page.locator('#history-close')).toBeDisabled();
      await page.keyboard.press('Escape');
      await expect(page.locator('#history-dialog')).toBeVisible();
      release();
      await expect(page.locator('#history-message')).toHaveText('합성 삭제 거부');
      await toast(page, '합성 삭제 거부');
      await page.unroute('**/api/history');
      // 휴지통 보기에서만 '선택 영구 삭제'가 보이고, 되돌릴 수 없다는 확인을 받은 뒤 purge 를 보낸다.
      await expect(page.locator('#history-purge')).toBeHidden();
      await page.locator('[data-history-view=trash]').click();
      await page.waitForFunction(() => !document.querySelector('#history-refresh').disabled);
      await expect(page.locator('#history-purge')).toBeVisible();
      await expect(page.locator('#history-purge')).toBeDisabled();
      await page.locator('#history-list input:not([disabled])').first().check();
      let purgeBody = null,
        asked = '';
      await page.route('**/api/history', r => {
        if (r.request().method() !== 'POST') return r.continue();
        purgeBody = r.request().postDataJSON();
        return r.fulfill({
          json: {
            action: 'purge',
            batch_ids: purgeBody.batch_ids,
            changed: 1
          }
        });
      });
      page.__dialog = d => {
        asked = d.message();
        return d.accept();
      };
      await page.locator('#history-purge').click();
      await toast(page, '1개 작업 기록을 영구 삭제했습니다.');
      expect(purgeBody.action).toBe('purge');
      expect(asked).toContain('되돌릴 수 없습니다');
      await page.unroute('**/api/history');
      page.__dialog = d => d.accept();
      // 휴지통 보기: 모두 복원한 뒤 빈 화면 문구, 그다음 활성 보기.
      await page.locator('[data-history-view=trash]').click();
      await page.waitForFunction(() => !document.querySelector('#history-refresh').disabled);
      await expect(page.locator('#history-select-label')).toHaveText('휴지통 기록 전체 선택');
      await page.locator('#history-select-all').check();
      await page.locator('#history-apply').click();
      await page.waitForFunction(() => !document.querySelector('#history-refresh').disabled && document.querySelector('.history-empty'));
      await expect(page.locator('.history-empty')).toHaveText('휴지통이 비어 있습니다.');
      // 첫 영상이 없고 상태를 모르는 기록은 기본값으로 그린다.
      await page.route('**/api/history?*', r => r.fulfill({
        json: {
          items: [{
            id: 'x',
            created: 0,
            first_name: null,
            video_count: 0,
            state: 'mystery',
            can_delete: false,
            blocked_reason: '합성 차단'
          }],
          active_count: 1,
          trash_count: 0
        }
      }));
      await page.locator('[data-history-view=active]').click();
      await expect(page.locator('#history-list strong')).toHaveText('영상 없는 작업');
      await expect(page.locator('#history-list')).toContainText('mystery');
      await expect(page.locator('#history-delete-all')).toBeDisabled();
      expect(await page.evaluate(async () => {
        let n = 0;
        const f = window.fetch;
        window.fetch = (...a) => {
          n++;
          return f(...a);
        };
        document.querySelector('#history-delete-all').disabled = false;
        document.querySelector('#history-delete-all').click();
        window.fetch = f;
        return n;
      })).toBe(0);
      // 닫힌 대화상자에 대한 늦은 응답은 무시한다.
      let late;
      await page.route('**/api/history?*', async r => {
        await new Promise(x => late = x);
        return r.fulfill({
          json: {
            items: [],
            active_count: 0,
            trash_count: 0
          }
        });
      });
      await page.locator('#history-refresh').click();
      await page.locator('#history-close').click();
      late();
      await page.waitForTimeout(200);
      expect(await page.evaluate(() => document.activeElement.id)).toBe('batch-select');
      await page.evaluate(() => {
        state.config.capabilities.batch_history = 0;
        HistoryUI.update();
      });
      expect(await page.locator('#manage-history').evaluate(option => option.disabled)).toBe(true);
      expect(await page.locator('#manage-history').getAttribute('title')).toContain('다시 시작');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`player: caption track failures, media errors, seek fallbacks and follow toggle (${theme})`, async () => {
    let preview = 'ok',
      source = 'ok',
      head = 'ok';
    const setup = async page => {
      await page.route('**/api/videos/*/preview?*', async r => {
        if (preview === 'error') return r.fulfill({
          status: 409,
          json: {
            detail: '합성 미리보기 오류'
          }
        });
        if (preview === 'bad') return r.fulfill({
          json: {
            text: '잘못된 VTT'
          }
        });
        return r.continue();
      });
      await page.route('**/api/videos/review-b/source', r => {
        if (r.request().method() === 'HEAD') return head === 'abort' ? r.abort('connectionrefused') : r.fulfill({
          status: head === '404' ? 404 : 500,
          body: ''
        });
        return r.fulfill({
          status: 404,
          body: ''
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      const cc = page.locator('#cc-toggle'),
        version = page.locator('#cc-version'),
        status = page.locator('#player-status');
      await expect(page.locator('#player-content')).toBeVisible();   // 영상은 기본으로 펼쳐져 있다
      await expect(cc).toBeEnabled();
      // 자막 표시를 토글한 뒤 자막 따라가기 체크박스는 강제 따라가기를 일으킨다.
      await cc.click();
      await expect(cc).toHaveText('자막 켜기');
      await cc.click();
      await expect(cc).toHaveText('자막 끄기');
      await page.locator('#follow-caption').uncheck();
      await page.locator('#follow-caption').check();
      // 기본 text track mode 변화는 따라 반영하고, 트랙을 바꾸는 중에는 무시한다.
      await page.evaluate(() => {
        const t = document.querySelector('#review-video').textTracks[0];
        t.mode = 'hidden';
      });
      await expect(cc).toHaveText('자막 켜기');
      await cc.click();
      await page.evaluate(() => document.dispatchEvent(new Event('fullscreenchange')));
      // 미리보기 오류와 해석 안 되는 트랙은 알리고 CC 를 끈다.
      await page.locator('#edit').click();
      preview = 'error';
      await page.locator('.segment textarea').first().fill('미리보기 오류 유발');
      await expect(version).toContainText('CC 미리보기 실패: 합성 미리보기 오류', {
        timeout: 10000
      });
      await expect(cc).toBeDisabled();
      preview = 'bad';
      await page.locator('.segment textarea').first().fill('잘못된 트랙 유발');
      await expect(version).toContainText('CC 트랙을 읽지 못했습니다', {
        timeout: 10000
      });
      preview = 'ok';
      await page.locator('.segment textarea').first().fill('정상 트랙 복구');
      await expect(cc).toBeEnabled({
        timeout: 10000
      });
      // 빠른 연속 수정은 대기 중인 트랙을 대체한다.
      for (const t of ['연속 1', '연속 2', '연속 3']) await page.locator('.segment textarea').first().fill(t);
      await expect(cc).toBeEnabled({
        timeout: 10000
      });
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // play() 거부는 직접 재생 안내를 남기고, 모르는 자막으로의 이동은 아무 일 없다.
      await page.evaluate(() => {
        window.__play = HTMLMediaElement.prototype.play;
        HTMLMediaElement.prototype.play = () => Promise.reject(new DOMException('blocked', 'NotAllowedError'));
      });
      await page.locator('#subtitle-rows .cue-jump').nth(2).click();
      await expect(status).toHaveText('해당 시점으로 이동했습니다. 영상의 재생 버튼을 눌러주세요.');
      await page.evaluate(() => {
        HTMLMediaElement.prototype.play = window.__play;
      });
      await page.evaluate(() => {
        const b = document.querySelector('#subtitle-rows .cue-jump');
        b.dataset.cue = 'missing';
        b.click();
      });
      // 엄격한 이동: 이미 목표면 바로 끝나고, 끝을 넘는 이동은 잘라 맞춘다.
      expect(await page.evaluate(async () => {
        const v = document.querySelector('#review-video');
        v.currentTime = 5;
        await new Promise(r => v.addEventListener('seeked', r, {
          once: true
        }));
        return [await ReviewPlayer.seek(5, {
          strict: true,
          autoplay: false
        }), await ReviewPlayer.seek(-1, {
          strict: true
        }), await ReviewPlayer.seek(1e9, {
          autoplay: false
        })];
      })).toEqual([true, false, true]);
      // 다른 영상의 미디어 오류: HEAD 404·HEAD 500·연결 실패가 각자의 문구를 갖는다.
      for (const [mode, text] of [['404', '원본 영상 파일을 찾을 수 없습니다'], ['500', '영상을 불러오지 못했습니다'], ['abort', '영상 연결에 실패했습니다']]) {
        head = mode;
        await page.evaluate(() => {
          state.selected = 'review-a';
          ReviewPlayer.sync();
          state.selected = 'review-b';
          ReviewPlayer.sync();
        });
        await expect(status).toContainText(text, {
          timeout: 10000
        });
      }
      await expect(page.locator('#subtitle-rows .cue-jump').first()).toBeDisabled();
      expect(await page.evaluate(async () => ReviewPlayer.seek(1))).toBe(false);
      // 페이지를 떠나면 자막을 비운다.
      await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`progress: waveform animation, fallback progress, clock, worker errors and stages (${theme})`, async () => {
    const s = await server('review', theme),
      context = await browser.newContext({
        viewport: {
          width: 1440,
          height: 900
        }
      }),
      page = await context.newPage(),
      errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    try {
      await page.route('**/api/videos/*/review', fakeReview);
      await context.addInitScript(t => localStorage.setItem('bangul-ui-theme', t), theme);
      let waveform = 'ok';
      await page.route('**/api/videos/*/waveform', r => waveform === 'abort' ? r.abort('connectionrefused') : waveform === '429' ? r.fulfill({
        status: 429,
        body: ''
      }) : waveform === 'bad' ? r.fulfill({
        json: {
          duration: 10,
          peaks: [2, 3]
        }
      }) : waveform === '500' ? r.fulfill({
        status: 500,
        body: ''
      }) : r.continue());
      await page.route('**/api/batches/*/events', r => r.fulfill({
        status: 204
      }));
      await page.goto(s.url);
      await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
      const t0 = Date.now() / 1000 - 3700,
        render = batch => page.evaluate(b => {
          state.batch = b;
          // 파형은 검토 영역의 선택 영상에 그린다(2026-11-01). 첫 영상을 선택해 파형 칸에 연결한다.
          if (b?.jobs?.length) state.selected = b.jobs[0].id;
          renderQueue();
          renderProgress();
          ReviewPlayer.sync();
        }, batch);
      const base = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
      const job = over => ({
        ...base.jobs[0],
        ...over
      });
      // 확정된 진행률의 애니메이션 증가(이 문맥에서는 움직임 허용).
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          state: 'processing',
          workflow_state: 'processing',
          progress: .1,
          started: t0
        }), {
          ...base.jobs[1],
          state: 'queued',
          progress: 0
        }]
      });
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          state: 'processing',
          workflow_state: 'processing',
          progress: .6,
          started: t0
        }), {
          ...base.jobs[1],
          state: 'queued',
          progress: 0
        }]
      });
      await page.waitForFunction(() => document.querySelector('#review-waveform').dataset.value === '60');
      await expect(page.locator('#elapsed')).toHaveText(/^경과 01:01:\d\d$/);
      await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
      // 일시중지 상태는 진행 중인 파형 요청을 중단하고 일시중지 표시를 보인다.
      await render({
        ...base,
        state: 'stopped',
        jobs: [job({
          state: 'stopped',
          started: 1,
          progress: .6
        }), {
          ...base.jobs[1],
          state: 'queued'
        }]
      });
      await expect(page.locator('#elapsed')).toHaveText('일시중지됨');
      await render({
        ...base,
        state: 'stop_requested',
        jobs: [job({
          state: 'stop_requested',
          started: 1,
          progress: .6
        }), {
          ...base.jobs[1],
          state: 'queued'
        }]
      });
      await expect(page.locator('#elapsed')).toHaveText('일시중지 처리 중');
      // 목차가 대기 중인 완료 영상은 실행 중 현재 항목이다.
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          state: 'completed',
          workflow_state: 'queued',
          workflow_phase: 'chapter_queued'
        }), {
          ...base.jobs[1],
          state: 'queued'
        }]
      });
      await expect(page.locator('#elapsed')).toHaveText('다음 영상 준비 중');
      await expect(page.locator('#workflow-stages li').nth(2)).toHaveAttribute('data-state', 'queued');   // 목차 구성
      // 4단계 판정(2026-11-01): 음성 추출 → 자막 생성 → 목차 구성 → 내용 요약.
      await expect(page.locator('#workflow-stages li')).toHaveText([/^음성 추출/, /^자막 생성/, /^목차 구성/, /^내용 요약/]);
      const stageStates = () => page.locator('#workflow-stages li').evaluateAll(items => items.map(item => item.dataset.state));
      for (const [batchState, over, expected] of [
        ['running', {state: 'processing', workflow_state: 'processing', processing_phase: 'model_loading', progress: 0}, ['active', 'waiting', 'waiting', 'waiting']],
        ['running', {state: 'processing', workflow_state: 'processing', processing_phase: 'audio_analysis', progress: 0}, ['active', 'waiting', 'waiting', 'waiting']],
        ['running', {state: 'processing', workflow_state: 'processing', processing_phase: 'transcription', progress: .2}, ['done', 'active', 'waiting', 'waiting']],
        ['running', {state: 'completed', workflow_state: 'processing', workflow_phase: 'chapter_boundaries', progress: 1}, ['done', 'done', 'active', 'waiting']],
        ['running', {state: 'completed', workflow_state: 'processing', workflow_phase: 'chapter_titles', progress: 1}, ['done', 'done', 'done', 'active']],
        ['running', {state: 'completed', workflow_state: 'processing', workflow_phase: 'summary_generation', progress: 1}, ['done', 'done', 'done', 'active']],
        ['completed', {state: 'completed', workflow_state: 'failed', workflow_phase: 'chapter_titles_failed', progress: 1}, ['done', 'done', 'done', 'failed']],
        // 인식이 진행된 뒤 멈춘 영상은 자막 생성 단계에서 멈춘 것으로 보인다.
        ['stopped', {state: 'stopped', started: 1, processing_phase: 'stopped', progress: .3}, ['done', 'waiting', 'waiting', 'waiting']]
      ]) {
        await render({...base, state: batchState, jobs: [job(over), {...base.jobs[1], state: 'queued'}]});
        expect(await stageStates(), JSON.stringify(over)).toEqual(expected);
      }
      // 작업 스레드·저장소 오류, 단계 오류, 묶음 종료 오류는 단계 줄에 보인다.
      for (const [b, text] of [[{
        ...base,
        state: 'completed',
        worker: {
          accepting: false
        }
      }, '작업 스레드가 중단'], [{
        ...base,
        state: 'completed',
        storage_error: '합성 저장소 오류'
      }, '합성 저장소 오류'], [{
        ...base,
        state: 'partial',
        workflow_completed: 1,
        jobs: [job({
          workflow_phase: 'summary_blocked',
          workflow_state: 'blocked'
        }), base.jobs[1]]
      }, '요약 모델 준비 필요'], [{
        ...base,
        state: 'interrupted',
        jobs: [job({
          state: 'failed',
          workflow_state: 'failed'
        })]
      }, '처리 중단 · 오류 확인 후 재시도해주세요.']]) {
        await render(b);
        await expect(page.locator('#processing-stage-text')).toContainText(text);
        await expect(page.locator('#processing-stage')).toBeVisible();
      }
      await render({
        ...base,
        state: 'completed',
        workflow_completed: 1
      });
      await expect(page.locator('#elapsed')).toHaveText('분석 미완료');
      await render({
        ...base,
        state: 'reset_failed',
        jobs: [job({
          state: 'stopped',
          workflow_state: 'queued'
        })]
      });
      await expect(page.locator('#workflow-stages li').first()).toHaveAttribute('data-state', 'waiting');
      // 파형 요청 실패: 요청 한도는 다시 시도, 잘못된 데이터·서버 오류는 막대로 대체.
      for (const mode of ['429', 'bad', '500']) {
        waveform = mode;
        await render({
          ...base,
          state: 'running',
          jobs: [job({
            id: 'wave-' + mode,
            state: 'processing',
            progress: .2,
            started: Date.now() / 1000
          })]
        });
        await page.waitForTimeout(mode === '429' ? 1800 : 400);
      }
      // 회귀 F4: 끊긴 연결은 'Failed to fetch' 대신 한국어로 설명한다.
      waveform = 'abort';
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          id: 'wave-abort',
          state: 'processing',
          progress: .2,
          started: Date.now() / 1000
        })]
      });
      await expect(page.locator('#review-waveform')).toHaveAttribute('title', '이 파일의 파형을 표시할 수 없습니다.');
      await expect(page.locator('#review-wave-status')).toHaveText('자막 추출 20% · 파형을 표시할 수 없습니다');
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          id: 'wave-500',
          state: 'failed',
          progress: .2
        })]
      });
      // 파형 모듈이 없어도 화면 갱신은 깨지지 않는다. 사이드바에는 진행률 숫자·막대를 두지 않는다(2026-11-01).
      await page.evaluate(() => {
        window.__fw = window.FileWaveforms;
        delete window.FileWaveforms;
      });
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          id: 'plain',
          state: 'processing',
          progress: .1,
          started: 1
        })]
      });
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          id: 'plain',
          state: 'processing',
          progress: .5,
          started: 1
        })]
      });
      expect(await page.locator('#current-percent, #current-progress, #current-waveform').count()).toBe(0);
      await render({
        ...base,
        state: 'running',
        jobs: [job({
          id: 'plain',
          state: 'processing',
          progress: .2,
          started: 1
        })]
      });
      await render(null);
      await expect(page.locator('#elapsed')).toHaveText('작업 시작 전');
      await page.evaluate(() => {
        window.FileWaveforms = window.__fw;
      });
      // 완료 영상: 검토 영역 파형이 재생 위치 막대가 된다. 누르면 그 시각, 방향키는 5초씩 이동한다.
      waveform = 'ok';
      // 실제 원본 영상이 있는 첫 영상 ID를 써야 <video>가 불러와진다.
      const done = job({
        state: 'completed',
        progress: 1
      });
      await render({
        ...base,
        state: 'completed',
        jobs: [done]
      });
      await page.waitForFunction(() => {
        const host = document.querySelector('#review-waveform');
        return host.dataset.mode === 'playback' && host.getAttribute('role') === 'slider' && document.querySelector('#review-video').readyState >= 1;
      });
      await page.evaluate(() => {
        const video = document.querySelector('#review-video');
        video.muted = true;
        video.currentTime = video.duration / 4;
      });
      await page.waitForFunction(() => Math.abs(+document.querySelector('#review-waveform').dataset.value - 25) < 1.5 && /^재생 위치 /.test(document.querySelector('#review-wave-status').textContent));
      const waveBox = await page.locator('#review-waveform').boundingBox();
      await page.mouse.click(waveBox.x + waveBox.width / 2, waveBox.y + waveBox.height / 2);
      expect(await page.evaluate(() => {
        const video = document.querySelector('#review-video');
        return Math.abs(video.currentTime / video.duration - .5) < .02;
      })).toBe(true);
      const beforeKey = await page.evaluate(() => document.querySelector('#review-video').currentTime);
      await page.locator('#review-waveform').focus();
      await page.keyboard.press('ArrowRight');
      expect(await page.evaluate(start => Math.abs(document.querySelector('#review-video').currentTime - start - 5) < .3, beforeKey)).toBe(true);
      await page.keyboard.press('Home');
      expect(await page.evaluate(() => document.querySelector('#review-video').currentTime)).toBe(0);
      // 사이드바 처리 현황: 진행 막대·%·파형 없이 단계 목록만, 행 간격 10px. 단계가 많아지면 칸 안에서만 스크롤한다.
      expect(await page.evaluate(() => {
        const section = document.querySelector('.progress-section');
        const list = document.querySelector('#workflow-stages');
        const gap = getComputedStyle(list).rowGap;
        const noProgress = !section.querySelector('progress, .file-waveform, #current-percent');
        const extra = [];
        for (let i = 0; i < 14; i++) {
          const item = list.lastElementChild.cloneNode(true);
          list.append(item);
          extra.push(item);
        }
        const scrolls = section.scrollHeight > section.clientHeight && section.getBoundingClientRect().height <= innerHeight * .4 + 1;
        for (const item of extra) item.remove();
        return [gap, noProgress, scrolls];
      })).toEqual(['10px', true, true]);
      await render(base);
      await page.evaluate(() => window.dispatchEvent(new Event('pagehide')));
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`waveform: a busy server (429) is asked again at a steady pace until the waveform arrives (${theme})`, async () => {
    const s = await server('review', theme),
      context = await browser.newContext({
        viewport: {
          width: 1440,
          height: 900
        }
      }),
      page = await context.newPage(),
      errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    try {
      await page.route('**/api/videos/*/review', fakeReview);
      await context.addInitScript(t => localStorage.setItem('bangul-ui-theme', t), theme);
      // 처리 중 새로고침하면 서버는 버려진 추출을 끝낼 때까지 429 를 준다. 그동안 진행 상황(sync)이 자주 와도
      // 간격을 지켜 다시 묻고 포기하지 않아야 한다(예전: 2초 안에 3번을 쓰고 '파형을 표시할 수 없습니다'로 굳음).
      const asked = [];
      await page.route('**/api/videos/*/waveform', r => {
        asked.push(Date.now());
        return asked.length <= 5 ? r.fulfill({
          status: 429,
          body: ''
        }) : r.continue();
      });
      await page.route('**/api/batches/*/events', r => r.fulfill({
        status: 204
      }));
      await page.goto(s.url);
      await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
      await page.evaluate(() => {
        window.__syncTimer = setInterval(() => FileWaveforms.sync(state.batch.jobs), 200);
      });
      await expect(page.locator('#review-waveform')).toHaveAttribute('data-ready', 'true', {
        timeout: 20000
      });
      await page.evaluate(() => clearInterval(window.__syncTimer));
      expect(asked).toHaveLength(6);
      for (let i = 1; i < asked.length; i++) expect(asked[i] - asked[i - 1]).toBeGreaterThanOrEqual(1400);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`quality heuristics, input sizing, unload guard and shutdown polling (${theme})`, async () => {
    const {
      page,
      errors,
      context
    } = await open('review', theme);
    try {
      // 저장 자막 검사: 잘못된 시각, 영상 길이 초과, 순서, 겹침, 공백, 띄어쓰기 없는 반복, 빈 글자.
      const result = await page.evaluate(() => {
        const c = (id, start, end, saved_text) => ({
          id,
          start,
          end,
          saved_text
        });
        return SubtitleQuality.analyze([c('a', NaN, 1, null), c('b', 0, 2, '첫 문장'), c('c', 1.5, 3, '겹침 자막'), c('d', 1, 1.5, '순서'), c('e', 20, 22, '반복되는긴문구반복되는긴문구반복'), c('f', 22.5, 24, '반복되는긴문구반복되는긴문구반복'), c('g', 30, 61, '끝')], 60);
      });
      const reasons = Object.fromEntries(result.candidates.map(c => [c.segmentId + ':' + c.id.split(':')[0], c.reasons.map(r => r.type)]));
      expect(reasons['a:cue']).toEqual(['time']);
      expect(reasons['c:cue']).toEqual(['time']);
      expect(reasons['d:cue']).toEqual(['time', 'short']);
      expect(reasons['f:cue']).toEqual(['repeat']);
      expect(reasons['g:cue']).toEqual(['time', 'long']);
      expect(result.candidates.filter(c => c.id.startsWith('gap:')).length).toBe(1);
      expect(result.candidates.find(c => c.segmentId === 'a').targetTime).toBe(0);
      // 숨겨진 입력은 크기 맞춤에서 건너뛴다.
      await page.locator('#edit').click();
      expect(await page.evaluate(() => {
        const t = document.querySelector('.segment textarea');
        t.style.display = 'none';
        t.style.height = '5px';
        SubtitleInputSize.fitAll();
        const h = t.style.height;
        t.style.display = '';
        return h;
      })).toBe('5px');
      // 한글 조합 중에는 저장을 막고, 저장 안 한 초안은 페이지 떠남 경고를 켠다.
      await page.locator('.segment textarea').first().fill('조합 중 저장');
      await page.evaluate(() => {
        document.querySelector('.segment textarea').dataset.composing = 'true';
      });
      await page.locator('#save').click();
      await toast(page, '한글 입력을 완료한 후');
      expect(await page.evaluate(() => {
        const e = new Event('beforeunload', {
          cancelable: true
        });
        window.dispatchEvent(e);
        return e.defaultPrevented;
      })).toBe(true);
      // 저장 요청 중 입력하면 더 새 초안으로 편집을 이어 간다.
      await page.evaluate(() => {
        delete document.querySelector('.segment textarea').dataset.composing;
      });
      let release;
      await page.route('**/api/videos/*/subtitles', async r => {
        if (r.request().method() !== 'PUT') return r.continue();
        await new Promise(x => release = x);
        return r.continue();
      });
      await page.locator('#save').click();
      await page.waitForFunction(() => state.busy);
      await page.evaluate(() => {
        const t = document.querySelector('.segment textarea');
        t.value = '저장 중 추가 입력';
        t.dispatchEvent(new Event('input', {
          bubbles: true
        }));
      });
      release();
      await toast(page, '이후 입력은 초안으로 유지됩니다');
      expect(await page.evaluate(() => state.editing && dirty())).toBe(true);
      await page.unroute('**/api/videos/*/subtitles');
      // 취소를 거절하면 초안을 지킨다.
      page.__dialog = d => d.dismiss();
      await page.locator('#cancel').click();
      expect(await page.evaluate(() => state.editing)).toBe(true);
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 일반(구조 편집 아닌) 저장 경로.
      await page.evaluate(() => {
        state.config.capabilities.structural_editing = 0;
      });
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('구조 편집 없는 저장');
      await page.locator('#save').click();
      await toast(page, '변경사항을 저장했습니다');
      await page.evaluate(() => {
        state.config.capabilities.structural_editing = 1;
        state.changed = [];
        moveDiff(1);
      });
      // 종료: 느린 /api/config 확인은 중단하고 서버가 사라질 때까지 다시 묻는다. 반복 알림은 무시한다.
      let probes = 0;
      await page.route('**/api/config', async r => {
        probes++;
        if (probes === 1) return;
        return r.abort('connectionrefused');
      });
      // 회귀(Chrome 94 는 inert 없음): inert 를 지원하지 않으면 작업 공간 조작 요소를 비활성·초점 불가로 만든다.
      await page.locator('#next').focus();
      await page.evaluate(() => {
        delete HTMLElement.prototype.inert;
        ServerControl.accepted();
        ServerControl.accepted();
      });
      expect(await page.evaluate(() => [document.activeElement === document.body, [...document.querySelectorAll('main button')].every(b => b.disabled && b.tabIndex === -1)])).toEqual([true, true]);
      await expect(page.locator('#connection-text')).toHaveText('서버 종료됨', {
        timeout: 15000
      });
      expect(probes).toBeGreaterThanOrEqual(2);
      expect(await page.evaluate(() => {
        document.querySelector('#server-shutdown').disabled = false;
        document.querySelector('#server-shutdown').click();
        return ServerControl.connection(true);
      })).toBe(true);
      expect(await page.evaluate(() => document.querySelector('main').hasAttribute('inert'))).toBe(true);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`stale responses and guards: late answers after selection changes are discarded (${theme})`, async () => {
    const holds = {};
    const hold = name => new Promise(r => {
      holds[name] = r;
    });
    const setup = async page => {
      await page.route('**/api/videos/*/analysis', async r => {
        if (r.request().method() === 'POST') await hold('analysis');
        return r.fulfill({
          json: {
            status: 'unavailable',
            available: false,
            resource: {
              available: true
            }
          }
        });
      });
      await page.route(/\/api\/videos\/[^/]+\/summary$/, async r => {
        if (r.request().method() === 'POST') await hold('summary');
        return r.fulfill({
          json: {
            status: 'unavailable',
            available: false
          }
        });
      });
    };
    const {
      page,
      errors,
      context
    } = await open('review', theme, {
      setup
    });
    try {
      // 분석 생성: 불러오는 중 두 번째 클릭은 무시하고, 이전 영상에 대한 늦은 응답은 버린다.
      await page.locator('#chapters-toggle').click();
      await page.locator('#analysis-generate').click();
      await page.evaluate(() => {
        AnalysisUI.sync();
      });
      expect(await page.evaluate(() => document.querySelector('#analysis-generate').disabled)).toBe(true);
      await page.locator('#next').click();
      await page.waitForFunction(() => state.selected === 'review-b' && !state.loading);
      holds.analysis();
      await page.waitForTimeout(200);
      // 요약 동작: 같은 보호.
      await page.locator('#summary-toggle').click();
      await page.locator('#summary-generate').click();
      await page.locator('#previous').click();
      await page.waitForFunction(() => state.selected === 'review-a' && !state.loading);
      holds.summary();
      await page.waitForTimeout(200);
      // 요청 중 영상이 바뀐 분석 다운로드.
      let release;
      await page.route('**/api/videos/review-a/analysis', async r => {
        await new Promise(x => release = x);
        return r.fulfill({
          json: {
            status: 'unavailable',
            available: false
          }
        });
      });
      await page.evaluate(() => {
        document.querySelector('#download-analysis-txt').onclick();
      });
      await page.locator('#next').click();
      await page.waitForFunction(() => state.selected === 'review-b' && !state.loading);
      release();
      await page.waitForTimeout(200);
      // 이동 보호: 잘못된 id, 없는 목차.
      expect(await page.evaluate(async () => {
        await document.querySelector('#analysis-cancel').onclick();
        return true;
      })).toBe(true);
      // 저장 안 한 초안이 있을 때 이동: 취소하면 현재 묶음과 선택기 값을 지킨다.
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('이동 전 초안');
      page.__dialog = d => d.dismiss();
      const before = await page.evaluate(() => state.batch.id);
      await page.locator('#batch-select').selectOption('');
      expect(await page.locator('#batch-select').inputValue()).toBe(before);
      await page.locator('#previous').click();
      expect(await page.evaluate(() => state.selected)).toBe('review-b');
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 선택기의 모르는 묶음 상태 표시, 묶음 없는 connectEvents, 더 새 선택 뒤에 도착한 loadResult 응답.
      expect(await page.evaluate(async () => {
        const f = window.fetch;
        window.fetch = async (u, o) => String(u).endsWith('/api/batches') ? new Response(JSON.stringify([{
          id: 'x',
          created: 0,
          state: 'mystery'
        }]), {
          status: 200
        }) : f(u, o);
        await refreshHistory();
        window.fetch = f;
        const label = document.querySelector('#batch-select').options[2].textContent;
        const b = state.batch;
        state.batch = null;
        connectEvents();
        state.batch = b;
        await refreshHistory();
        return label;
      })).toContain('mystery');
      // 결과를 불러오지 않은 완료 영상에 대한 이벤트 메시지는 그 결과를 불러온다.
      await page.route('**/api/batches/*/events', r => r.fulfill({
        status: 200,
        headers: {
          'content-type': 'text/event-stream'
        },
        body: 'retry: 600000\n\n'
      }));
      expect(await page.evaluate(async () => {
        state.result = null;
        state.loading = false;
        connectEvents();
        state.source.onmessage({
          data: JSON.stringify(state.batch)
        });
        await new Promise(r => setTimeout(r, 500));
        return Boolean(state.result);
      })).toBe(true);
      // 상태 변화 안의 기록 새로 고침 실패는 삼킨다.
      expect(await page.evaluate(async () => {
        const f = window.fetch;
        window.fetch = async (u, o) => String(u).endsWith('/api/batches') ? new Response('x', {
          status: 500
        }) : f(u, o);
        const b = {
          ...state.batch,
          state: 'running'
        };
        state.source.onmessage({
          data: JSON.stringify(b)
        });
        await new Promise(r => setTimeout(r, 200));
        window.fetch = f;
        return state.batch.state;
      })).toBe('running');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`startup failure, empty batch, hidden-tab motion and waveform teardown (${theme})`, async () => {
    const s = await server('review', theme),
      context = await browser.newContext({
        viewport: {
          width: 1440,
          height: 900
        }
      }),
      page = await context.newPage(),
      errors = [];
    page.on('pageerror', e => errors.push(String(e)));
    try {
      await context.addInitScript(t => localStorage.setItem('bangul-ui-theme', t), theme);
      // 시작 시 설정 실패: 연결 끊김 상태와 오류 알림.
      await page.route('**/api/config', r => r.fulfill({
        status: 503,
        json: {
          detail: '합성 시작 실패'
        }
      }), {
        times: 1
      });
      await page.goto(s.url);
      await toast(page, '합성 시작 실패');
      await expect(page.locator('#connection-text')).toHaveText('연결 재시도 중');
      await page.route('**/api/videos/*/review', fakeReview);
      await page.reload();
      await page.waitForFunction(() => state.result?.segments?.length === 24 && !state.busy);
      // 숨겨진 문서: 진행 애니메이션은 목표로 바로 건너뛴다.
      await page.evaluate(() => {
        Object.defineProperty(document, 'hidden', {
          configurable: true,
          get: () => true
        });
        document.dispatchEvent(new Event('visibilitychange'));
      });
      const base = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
      await page.evaluate(b => {
        const j = {
          ...b.jobs[0],
          id: 'h',
          state: 'processing',
          progress: .1,
          started: 5
        };
        state.batch = {
          ...b,
          state: 'running',
          jobs: [j]
        };
        FileWaveforms.sync(state.batch.jobs);
        FileWaveforms.review(j, document.querySelector('#review-video'));
        state.batch.jobs[0] = {
          ...j,
          progress: .9
        };
        FileWaveforms.sync(state.batch.jobs);
      }, base);
      await expect(page.locator('#review-wave-status')).toHaveText('자막 추출 90%');
      await page.evaluate(() => {
        Object.defineProperty(document, 'hidden', {
          configurable: true,
          get: () => false
        });
      });
      // 파형: pagehide 때 대기 중인 애니메이션 프레임은 취소하고, WaveSurfer 오류는 보기를 놓아준다.
      await page.evaluate(b => {
        const j = {
          ...b.jobs[0],
          id: 'anim',
          state: 'processing',
          progress: .1,
          started: 7
        };
        FileWaveforms.sync([j]);
        FileWaveforms.sync([{
          ...j,
          progress: .8
        }]);
        window.dispatchEvent(new Event('pagehide'));
      }, base);
      // 품질 검사: 깨진 글자와 올바른 자막 뒤의 잘못된 자막.
      expect(await page.evaluate(() => SubtitleQuality.analyze([{
        id: 'a',
        start: 0,
        end: 2,
        saved_text: '정상'
      }, {
        id: 'b',
        start: -1,
        end: 1,
        saved_text: '깨짐 �'
      }], 10).candidates.map(c => [c.segmentId, c.targetTime, c.reasons.map(r => r.type)]))).toEqual([['b', 2, ['garbled', 'time']]]);
      // 서버의 빈 묶음: 선택 없음과 빈 대기열 문구.
      await page.route(/\/api\/batches\/[^/]+$/, async r => {
        const res = await r.fetch(),
          b = await res.json();
        b.jobs = [];
        return r.fulfill({
          json: b
        });
      });
      await page.route('**/api/batches/*/events', r => r.fulfill({
        status: 204
      }));
      await page.reload();
      await page.waitForFunction(() => state.config && state.batch && !state.busy);
      await expect(page.locator('#queue .queue-empty')).toBeVisible();
      expect(await page.evaluate(() => state.selected)).toBeNull();
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
}
//# sourceMappingURL=data:application/json;charset=utf-8;base64,eyJ2ZXJzaW9uIjozLCJuYW1lcyI6WyJmcyIsInJlcXVpcmUiLCJwYXRoIiwidGVzdCIsImV4cGVjdCIsImNocm9taXVtIiwic3RhcnRTZXJ2ZXIiLCJzdG9wU2VydmVyIiwicm9vdCIsInByb2Nlc3MiLCJlbnYiLCJCQU5HVUxfQVBQX1JPT1QiLCJyZXNvbHZlIiwiX19kaXJuYW1lIiwib3V0Iiwiam9pbiIsInNlcnZlcnMiLCJicm93c2VyIiwic2VydmVyIiwia2luZCIsInRoZW1lIiwia2V5IiwibWtkaXJTeW5jIiwicmVjdXJzaXZlIiwic2NyaXB0IiwiZGlyIiwibWtkdGVtcFN5bmMiLCJiZWZvcmVBbGwiLCJsYXVuY2giLCJjaGFubmVsIiwiaGVhZGxlc3MiLCJhZnRlckFsbCIsImNsb3NlIiwicyIsIk9iamVjdCIsInZhbHVlcyIsImZha2VSZXZpZXciLCJyIiwiZCIsInJlcXVlc3QiLCJwb3N0RGF0YUpTT04iLCJmdWxmaWxsIiwianNvbiIsImRpY3Rpb25hcnlfdmVyc2lvbiIsIml0ZW1zIiwic2VnbWVudHMiLCJtYXAiLCJpc3N1ZXMiLCJvcGVuIiwic2V0dXAiLCJyZWFkeSIsInN0YXRlIiwicmVzdWx0IiwibGVuZ3RoIiwidmlld3BvcnQiLCJ3aWR0aCIsImhlaWdodCIsInN0b3JhZ2UiLCJjb250ZXh0IiwibmV3Q29udGV4dCIsInJlZHVjZWRNb3Rpb24iLCJhY2NlcHREb3dubG9hZHMiLCJwYWdlIiwibmV3UGFnZSIsImVycm9ycyIsInNldERlZmF1bHRUaW1lb3V0Iiwib24iLCJlIiwicHVzaCIsIlN0cmluZyIsIl9fZGlhbG9nIiwiZGlzbWlzcyIsInJvdXRlIiwiYWRkSW5pdFNjcmlwdCIsInNlc3Npb25TdG9yYWdlIiwiZ2V0SXRlbSIsInNldEl0ZW0iLCJsb2NhbFN0b3JhZ2UiLCJrIiwidiIsImVudHJpZXMiLCJyZW1vdmVJdGVtIiwiZ290byIsInVybCIsIndhaXRGb3JGdW5jdGlvbiIsImNvbmZpZyIsImJ1c3kiLCJkaWFsb2ciLCJmbiIsInRvYXN0IiwidGV4dCIsInQiLCJkb2N1bWVudCIsInF1ZXJ5U2VsZWN0b3IiLCJ0ZXh0Q29udGVudCIsImluY2x1ZGVzIiwidG9rZW4iLCJldmFsdWF0ZSIsInN0ZXAiLCJtb2RlIiwiYmlkIiwiYmF0Y2giLCJpZCIsInBvc3QiLCJoZWFkZXJzIiwiT3JpZ2luIiwib2siLCJ0b0JlIiwiZnJlc2hVcGxvYWQiLCJsb2NhdG9yIiwiY2xpY2siLCJzZXRJbnB1dEZpbGVzIiwiam9icyIsInN0YXR1cyIsImNvbnRlbnRUeXBlIiwiYm9keSIsImRldGFpbCIsImxvYyIsIm1zZyIsImFib3J0IiwibWVzc2FnZXMiLCJtIiwicCIsImFwaSIsIm1lc3NhZ2UiLCJhcHBVUkwiLCJ0b01hdGNoIiwidG9Db250YWluIiwiYyIsIkFib3J0Q29udHJvbGxlciIsInNpZ25hbCIsIm5hbWUiLCJ0aW1lcyIsIm4iLCJmIiwid2luZG93IiwiZmV0Y2giLCJhIiwiZG93bmxvYWQiLCJzZWxlY3RlZCIsImZpcnN0IiwiZmlsbCIsImFza2VkIiwiZGwiLCJ0b0hhdmVMZW5ndGgiLCJhY2NlcHQiLCJzZWxlY3RPcHRpb24iLCJyZXEiLCJ3YWl0Rm9yUmVxdWVzdCIsImZpbGUiLCJ3YWl0Rm9yRXZlbnQiLCJpc0hpZGRlbiIsInN1Z2dlc3RlZEZpbGVuYW1lIiwidG9FcXVhbCIsInRvSGF2ZUF0dHJpYnV0ZSIsImRpc3BhdGNoRXZlbnQiLCJ0b0JlSGlkZGVuIiwiY2hvb3NlVXBsb2FkIiwiY2hlY2tlZCIsImRhdGFzZXQiLCJtb2RlbCIsImZvY3VzIiwia2V5Ym9hcmQiLCJwcmVzcyIsImFjdGl2ZUVsZW1lbnQiLCJibHVyIiwibW9kZWxzIiwiZmlsdGVyIiwic2V0TW9kZWxDaG9pY2UiLCJ1cGRhdGVDb250cm9scyIsInF1ZXJ5U2VsZWN0b3JBbGwiLCJiIiwiZGlzYWJsZWQiLCJ0YWJJbmRleCIsInRpdGxlIiwidG9IYXZlVGV4dCIsImZpbmQiLCJhdmFpbGFibGUiLCJ0b0NvbnRhaW5UZXh0IiwiZ2V0QXR0cmlidXRlIiwibWVudSIsImZvY3VzZWQiLCJ0b0JlVmlzaWJsZSIsInBvc2l0aW9uIiwieCIsInkiLCJjaG9vc2VyIiwiaXNNdWx0aXBsZSIsInNldEludGVydmFsQ2hvaWNlIiwidG9CZURpc2FibGVkIiwic3RhcnQiLCJjb3VudCIsInRpcCIsInRvSGF2ZUNsYXNzIiwibm90IiwiaG92ZXIiLCJ3YWl0Rm9yVGltZW91dCIsIm1vdXNlIiwibW92ZSIsIkV2ZW50Iiwic2V0Vmlld3BvcnRTaXplIiwic2Nyb2xsSW50b1ZpZXdJZk5lZWRlZCIsImdldEJvdW5kaW5nQ2xpZW50UmVjdCIsInRvcCIsImJvdHRvbSIsImlubmVySGVpZ2h0IiwiZm9sZGVyIiwiaW5uZXIiLCJjb3B5RmlsZVN5bmMiLCJ3cml0ZUZpbGVTeW5jIiwibWF4X2ZpbGVzIiwidXBsb2FkcyIsImVuZHNXaXRoIiwidXBsb2FkRmlsZXMiLCJ0b0JlTnVsbCIsImhhc1RleHQiLCJ6b25lIiwiYnl0ZXMiLCJyZWFkRmlsZVN5bmMiLCJ0b1N0cmluZyIsImRyb3AiLCJkYXRhIiwiVWludDhBcnJheSIsImZyb20iLCJhdG9iIiwiY2hhckNvZGVBdCIsIkRhdGFUcmFuc2ZlciIsImFkZCIsIkZpbGUiLCJ0eXBlIiwieiIsIkRyYWdFdmVudCIsImRhdGFUcmFuc2ZlciIsImJ1YmJsZXMiLCJjYW5jZWxhYmxlIiwid2Fsa2VkIiwiaXNGaWxlIiwiZGlyRW50cnkiLCJraWRzIiwiaXNEaXJlY3RvcnkiLCJjcmVhdGVSZWFkZXIiLCJkb25lIiwicmVhZEVudHJpZXMiLCJ0cmVlIiwiZmFrZSIsIndlYmtpdEdldEFzRW50cnkiLCJmaWxlcyIsImxpc3QiLCJkcm9wcGVkRmlsZXMiLCJlcnJvciIsInBhdGhzIiwiaSIsIl9fZHJvcHBlZCIsIkVycm9yIiwiY29uZmlybWF0aW9ucyIsIl9fYW5zd2VyIiwiYm9kaWVzIiwicG9zdERhdGEiLCJKU09OIiwicGFyc2UiLCJhbGxvd19mcm9tX2JlZ2lubmluZyIsInVucm91dGUiLCJyZXRyeUpvYiIsInJlc3RhcnRHZW5lcmF0aW9uIiwiY29udHJvbEdlbmVyYXRpb24iLCJyZXN0YXJ0cyIsImNvbnRpbnVlIiwid2FybmluZyIsIm5hbWVzIiwicGxhbl9rZXkiLCJyZXNldHMiLCJyZXNldF9jb21wbGV0ZSIsImNhcGFiaWxpdGllcyIsImJhdGNoX3Jlc2V0Iiwic3RvcmFnZV9lcnJvciIsIndvcmtlciIsImFjY2VwdGluZyIsInN0b3Bfbm90aWNlIiwiUmVzcG9uc2UiLCJzdHJpbmdpZnkiLCJiaWciLCJyZXBlYXQiLCJtZXRob2QiLCJyZXMiLCJzbGljZSIsInNhdmVkX3RleHQiLCJvcmlnaW5hbF90ZXh0IiwicmVjb2duaXRpb25fb3JpZ2luYWwiLCJlbmQiLCJzZWdtZW50YXRpb25fcXVhbGl0eSIsIm5lZWRzX3JldmlldyIsImZyYWdtZW50ZWRfY3VlcyIsInNob3J0X3VuZGVyXzFzIiwibG9uZ19vdmVyXzhzIiwibG9uZ19vdmVyXzQ4Y2hhcnMiLCJoaWdoX3JlYWRpbmdfc3BlZWQiLCJqb2IiLCJpbnRlcnZhbF9zZWNvbmRzIiwic2VnbWVudGF0aW9uX21vZGUiLCJsb2FkaW5nIiwid2FybmluZ3MiLCJ0b0hhdmVDb3VudCIsIm50aCIsInRvQmVHcmVhdGVyVGhhbiIsImxhc3QiLCJzaG93Q29tcGFyZSIsInNlZ21lbnRhdGlvbl90aW1pbmciLCJtb3ZlRGlmZiIsInRvQmVVbmRlZmluZWQiLCJpbmxpbmVEaWZmIiwiY2hhbmdlZCIsInJlbmRlclJlc3VsdCIsImoiLCJhc3NpZ24iLCJyZXN0YXJ0X25vdGljZSIsInVuZGVmaW5lZCIsInJlbmRlclF1ZXVlIiwicHJvY2Vzc2luZ1RpbWVMYWJlbCIsInN0YXJ0ZWQiLCJmaW5pc2hlZCIsInJlbmRlclN0YXRlIiwicG9sbHMiLCJmZm1wZWciLCJyZWFzb24iLCJyZXNwb25zZSIsInJldmlzaW9uIiwiTWF0aCIsIm1pbiIsInJlbmRlciIsIkJhbmd1bFN0b3JhZ2UiLCJyZW5kZXJNcDQiLCJwZW5kaW5nIiwidXBkYXRlUmVuZGVyTGFiZWwiLCIkIiwicmVzdW1lZCIsInJlbG9hZCIsInBvbGxSZW5kZXIiLCJyZW5kZXJQb2xsRXJyb3IiLCJQcm9taXNlIiwiYWxsIiwic2VuZCIsIndhaXQiLCJjb25uZWN0RXZlbnRzIiwiYnVtcGVkIiwibG9hZHMiLCJwb2xsIiwidG9IYXZlVmFsdWUiLCJoaXN0b3JpZXMiLCJydW5uaW5nIiwiZWRpdGluZyIsImRpcnR5IiwiaW5kZXgiLCJTZXJ2ZXJDb250cm9sIiwic3RvcHBpbmdSZXF1ZXN0ZWQiLCJ0aW1lb3V0Iiwic2V0Q29ubmVjdGVkIiwiZGVmaW5lUHJvcGVydHkiLCJjb25maWd1cmFibGUiLCJnZXQiLCJET01FeGNlcHRpb24iLCJmb250cyIsInNuYXBzaG90Iiwia2V5cyIsImRvY3VtZW50RWxlbWVudCIsImNsb3Nlc3QiLCJnZXRDb21wdXRlZFN0eWxlIiwiY2xhc3NOYW1lIiwiYmFzZVZhbCIsInRhZ05hbWUiLCJyb3VuZCIsImZsaXAiLCJjbGFzc0xpc3QiLCJjb250YWlucyIsInNldHRsZWQiLCJjb21wYXJlIiwibGFiZWwiLCJkaWZmIiwibWF4IiwiQm9vbGVhbiIsInN0eWxlU2hlZXRzIiwiZmxhdE1hcCIsImNzc1J1bGVzIiwic2VsZWN0b3JUZXh0Iiwic3R5bGUiLCJnZXRQcm9wZXJ0eVZhbHVlIiwibG9uZyIsImJhc2UiLCJBcnJheSIsIl8iLCJyZWxhdGl2ZV9wYXRoIiwid29ya2Zsb3dfc3RhdGUiLCJnIiwic2Nyb2xsV2lkdGgiLCJpbm5lcldpZHRoIiwicXVldWUiLCJldmVyeSIsImNsaWVudFdpZHRoIiwicmlnaHQiLCJsb2dvIiwicmVhbCIsInBlcmZvcm1hbmNlIiwibm93IiwiYmluZCIsInNoaWZ0IiwiX19zaGlmdCIsImJ1dHRvbiIsImFuYWx5c2lzIiwicmVsZWFzZSIsInBvc3RzIiwiaG9sZFNvdXJjZSIsInBvc3RFcnJvciIsInBoYXNlIiwiZ2V0RXJyb3IiLCJjYW5jZWxFcnJvciIsImlkcyIsInJldiIsImNoYXB0ZXJzIiwic3RhcnRfbXMiLCJlbmRfbXMiLCJvd25lZF9zZWdtZW50X2lkcyIsInNvdXJjZV9zZWdtZW50X2lkcyIsImttMTAxX3JlYWR5Iiwic291cmNlX3JldmlzaW9uIiwicmVzb3VyY2UiLCJhbmFseXNpc19pZCIsInN1bW1hcnkiLCJkaWFnbm9zdGljcyIsImNvZGUiLCJyZWZpbmVtZW50IiwiYWRqdXN0bWVudHMiLCJib3VuZGFyeSIsImNoYXB0ZXJfaWQiLCJyZWZyZXNoIiwidmFsdWUiLCJjaGVjayIsIkFuYWx5c2lzVUkiLCJtYXRjaGVzIiwicmVhZHlTdGF0ZSIsImFicyIsImN1cnJlbnRUaW1lIiwiY2hhcHRlciIsIlJldmlld1BsYXllciIsInNlZWsiLCJOYU4iLCJleHBlY3RlZEpvYiIsIm9uY2xpY2siLCJjYXNlcyIsInByb2dyZXNzIiwiZnJlc2huZXNzIiwia20xMDFfcmVhc29uIiwiYmxvY2tlZF9yZWFzb24iLCJ0b0JlRW5hYmxlZCIsInN5bmMiLCJjYWxscyIsImNhbmNlbCIsInNldCIsIldob2xlU3VtbWFyeVVJIiwiYmFkZ2UiLCJjaGFwdGVyX2luZGV4IiwiY2hhcHRlcl9jb3VudCIsImNodW5rX2luZGV4IiwiY2h1bmtfY291bnQiLCJncm91cF9pbmRleCIsImdyb3VwX2NvdW50IiwiZXh0cmEiLCJyZXF1ZXN0X2NvbmZpZ19jdXJyZW50Iiwic2V0VGltZW91dCIsInRvQmVHcmVhdGVyVGhhbk9yRXF1YWwiLCJyZWZsb3ciLCJjdWUiLCJzZXF1ZW5jZSIsInNvdXJjZV9pZHMiLCJkaWFsb2dCdXR0b24iLCJnZXRCeVJvbGUiLCJleGFjdCIsImFwcGx5IiwiU2VnbWVudEVkaXRvciIsInVuZG8iLCJub3RlIiwicmVwb3J0IiwiYXBwbGllZCIsIl9jaGFuZ2VkIiwidGlkeSIsInNlZ21lbnQiLCJpbnZhbGlkIiwicmVsZWFzZVJlZmxvdyIsInJvdyIsImluZGV4T2YiLCJjb21wb3NpbmciLCJzZWNvbmQiLCJib3giLCJzZXRTZWxlY3Rpb25SYW5nZSIsImRlcHRoIiwidGltZUVkaXQiLCJzdWdnZXN0ZWQiLCJzdHJ1Y3R1cmFsX2VkaXRpbmciLCJjbGlwX3JldHJ5Iiwic3VidGl0bGVfcmVmbG93IiwicGF5bG9hZCIsImNoYW5nZXMiLCJjYW5jZWxzIiwiY3JlYXRlZCIsInN0YXR1c19jb2RlIiwib3BlbjEiLCJjYW5kaWRhdGUiLCJob2xkIiwiZ3JvdXBzIiwibyIsImtlZXAiLCJzdHJ1Y3R1cmVfZWRpdGVkIiwib3JpZ2luYWxfc2VnbWVudHMiLCJyb3dzIiwib3JpZ2luYWxJZHMiLCJzYXZlZElkcyIsImVtcHR5IiwidmVyc2lvbiIsImlzc3VlIiwib3JpZ2luYWwiLCJzdWdnZXN0aW9uIiwic291cmNlIiwiY2hhbmdlIiwicmVwbGFjZW1lbnQiLCJzcGFjaW5nX2VkaXRzIiwibm90aWNlIiwiaGludHMiLCJfX2V4ZWMiLCJleGVjQ29tbWFuZCIsIm1heExlbmd0aCIsImV4Y2x1ZGVkIiwiZXhjbHVkZWRfcGFpcnMiLCJjYW5kaWRhdGVzIiwiYXJyYXlDb250YWluaW5nIiwiaW5jb3JyZWN0IiwiY29ycmVjdCIsIm9taXR0ZWQiLCJsb2FkRmFpbCIsImFkZGVkIiwicGFuZWwiLCJzYXZlRWRpdCIsImJlZm9yZSIsImFmdGVyIiwidW5jaGVjayIsInRhc2siLCJwbGFuRmFpbCIsImNhbmNlbEZhaWwiLCJnYXRlIiwidSIsIlVSTCIsImJhdGNoX2lkIiwiZm9ybWF0Iiwic2VhcmNoUGFyYW1zIiwiZW5jb2RpbmciLCJ0b3RhbCIsImV4Y2x1ZGVkX2NvdW50IiwiZmlsZW5hbWUiLCJzcGxpdCIsImNvbXBsZXRlZCIsInJlbmRlcl90b3RhbCIsInJlbmRlcl9jb21wbGV0ZWQiLCJuZXh0IiwicGxhbiIsImN1cnJlbnRfbmFtZSIsImRvd25sb2FkaW5nIiwiaGlkZGVuIiwicG9sbGVkIiwiQmF0Y2hEb3dubG9hZFVJIiwidXBkYXRlIiwicmVwbGFjZSIsIk51bWJlciIsIm1hdGNoIiwiaW5kZXRlcm1pbmF0ZSIsImZpcnN0X25hbWUiLCJ2aWRlb19jb3VudCIsImNhbl9kZWxldGUiLCJhY3RpdmVfY291bnQiLCJ0cmFzaF9jb3VudCIsImxhdGUiLCJiYXRjaF9oaXN0b3J5IiwiSGlzdG9yeVVJIiwicHJldmlldyIsImhlYWQiLCJjYyIsInRleHRUcmFja3MiLCJfX3BsYXkiLCJIVE1MTWVkaWFFbGVtZW50IiwicHJvdG90eXBlIiwicGxheSIsInJlamVjdCIsImFkZEV2ZW50TGlzdGVuZXIiLCJvbmNlIiwic3RyaWN0IiwiYXV0b3BsYXkiLCJ3YXZlZm9ybSIsImR1cmF0aW9uIiwicGVha3MiLCJ0MCIsIkRhdGUiLCJyZW5kZXJQcm9ncmVzcyIsIm92ZXIiLCJ3b3JrZmxvd19waGFzZSIsIndvcmtmbG93X2NvbXBsZXRlZCIsIl9fZnciLCJGaWxlV2F2ZWZvcm1zIiwiU3VidGl0bGVRdWFsaXR5IiwiYW5hbHl6ZSIsInJlYXNvbnMiLCJmcm9tRW50cmllcyIsInNlZ21lbnRJZCIsInN0YXJ0c1dpdGgiLCJ0YXJnZXRUaW1lIiwiZGlzcGxheSIsIlN1YnRpdGxlSW5wdXRTaXplIiwiZml0QWxsIiwiaCIsImRlZmF1bHRQcmV2ZW50ZWQiLCJwcm9iZXMiLCJIVE1MRWxlbWVudCIsImluZXJ0IiwiYWNjZXB0ZWQiLCJjb25uZWN0aW9uIiwiaGFzQXR0cmlidXRlIiwiaG9sZHMiLCJpbnB1dFZhbHVlIiwicmVmcmVzaEhpc3RvcnkiLCJvcHRpb25zIiwib25tZXNzYWdlIl0sInNvdXJjZXMiOlsid2hpdGVib3gtZnJvbnRlbmQuc3BlYy5janMiXSwic291cmNlc0NvbnRlbnQiOlsiJ3VzZSBzdHJpY3QnO1xuLy8g7ZSE65+w7Yq47JeU65OcKGZyb250ZW5kLyouanMpIO2ZlOydtO2KuOuwleyKpCDrtoTquLAg6rKA7IKsLlxuLy8gVjgg67iU66GdIOy7pOuyhOumrOyngOuhnCDsuKHsoJXtlbQg7Iuk7ZaJ65CY7KeAIOyViuuNmCDrtoTquLDrpbwg7ZWY64KY7JSpIOyngOuCmOqwgOqyjCDtlZzri6Q6IOyYpOulmCDsnZHri7UsIOyXsOqysCDrgYrquYAsIOyggOyepeyGjCDqsbDrtoAsXG4vLyDtgqTrs7Trk5wg6rK966GcLCDqtazsobAg7Y647KeRLCDtj7Trp4EsIOuKpuqyjCDrj4TssKntlZwg7J2R64u1IOustOyLnCDrk7EuXG4vLyDqsrDtlagg7ZqM6reAKEYxfkYxMSwgZG9jcy9XSElURV9CT1hfVEVTVF9QTEFOLm1kKTog7Jew6rKwIOuBiuq5gMK3SlNPTiDslYTri4wg7Jik66WYIOuzuOusuOydmCDtlZzqta3slrQg66y46rWsKGFwacK3ZG93bmxvYWTCt+yaqeyWtCDqsoDthqDCt+2MjO2YlSksXG4vLyAgIOq1rOyhsCDtjrjsp5Eg7KCB7Jqpwrfsi6Ttlokg7Leo7IaMIO2bhCDstIjsoJAsIOuKpuydgCDsnbzqtIQgWklQIOyhsO2ajOqwgCDst6jshozrpbwg642u7Ja07JOw7KeAIOyViuydjCwg6rK57LmoIOqxsOu2gCDrrLjqtawsIOyalOyVvSDsmKTrpZgg66y46rWsLFxuLy8gICBNUDQg7IOB7YOcIO2ZleyduCDsi6TtjKgg7JWM66a8IDHtmowuXG4vLyDshJzrsoQ6IHJ1bl9yZXZpZXdfYnJvd3Nlci5weSDrk7Eg7ZWp7ISxIOuNsOydtO2EsCDshJzrsoTrp4wg7JO064ukKOqyqeumrOuQnCDsnoTsi5wgREIpLiDrp4zrk6TquLAg7Ja066Ck7Jq0IOyEnOuyhCDsg4Htg5zripQgcGFnZS5yb3V0ZSDroZwg7Z2J64K0IOuCuOuLpC5cbi8vIOudvOydtO2KuMK364uk7YGsIOuRkCDthYzrp4jsl5DshJwg6rCZ7J2AIOqygOyCrOulvCDrj4zrprDri6QuXG5jb25zdCBmcz1yZXF1aXJlKCdub2RlOmZzJykscGF0aD1yZXF1aXJlKCdub2RlOnBhdGgnKTtcbmNvbnN0IHt0ZXN0LGV4cGVjdH09cmVxdWlyZSgncGxheXdyaWdodC90ZXN0Jykse2Nocm9taXVtfT1yZXF1aXJlKCdwbGF5d3JpZ2h0Jyk7XG5jb25zdCB7c3RhcnRTZXJ2ZXIsc3RvcFNlcnZlcn09cmVxdWlyZSgnLi9zdXBwb3J0L3NlcnZlci5janMnKTtcbmNvbnN0IHJvb3Q9cHJvY2Vzcy5lbnYuQkFOR1VMX0FQUF9ST09UfHxwYXRoLnJlc29sdmUoX19kaXJuYW1lLCcuLicpLG91dD1wYXRoLmpvaW4ocm9vdCwnLnN0YXRlL3doaXRlYm94LWZyb250ZW5kJyk7XG5jb25zdCBzZXJ2ZXJzPXt9O2xldCBicm93c2VyO1xuLy8g642w7J207YSwIOyiheulmMK37YWM66eI66eI64ukIOyEnOuyhOulvCDrlLDroZwg652E7Jq064ukIOKAlCDtlZwg7YWM66eI7JeQ7IScIOyggOyepe2VnCDtjrjsp5HsnbQg64uk66W4IO2FjOuniCDqsoDsgqzroZwg7IOI7KeAIOyViuqyjC5cbmFzeW5jIGZ1bmN0aW9uIHNlcnZlcihraW5kLHRoZW1lKXtcbiBjb25zdCBrZXk9a2luZCsnOicrdGhlbWU7aWYoc2VydmVyc1trZXldKXJldHVybiBzZXJ2ZXJzW2tleV07XG4gZnMubWtkaXJTeW5jKG91dCx7cmVjdXJzaXZlOnRydWV9KTtcbiBzZXJ2ZXJzW2tleV09YXdhaXQgc3RhcnRTZXJ2ZXIoe3NjcmlwdDpgcnVuXyR7a2luZH1fYnJvd3Nlci5weWAsZGlyOmZzLm1rZHRlbXBTeW5jKHBhdGguam9pbihvdXQsa2luZCsnLScpKX0pO1xuIHJldHVybiBzZXJ2ZXJzW2tleV07XG59XG50ZXN0LmJlZm9yZUFsbChhc3luYygpPT57YnJvd3Nlcj1hd2FpdCBjaHJvbWl1bS5sYXVuY2goe2NoYW5uZWw6J2Nocm9tZScsaGVhZGxlc3M6dHJ1ZX0pO30pO1xudGVzdC5hZnRlckFsbChhc3luYygpPT57aWYoYnJvd3Nlcilhd2FpdCBicm93c2VyLmNsb3NlKCk7Zm9yKGNvbnN0IHMgb2YgT2JqZWN0LnZhbHVlcyhzZXJ2ZXJzKSlzdG9wU2VydmVyKHMpO30pO1xuY29uc3QgZmFrZVJldmlldz1yPT57Y29uc3QgZD1yLnJlcXVlc3QoKS5wb3N0RGF0YUpTT04oKTtyZXR1cm4gci5mdWxmaWxsKHtqc29uOntkaWN0aW9uYXJ5X3ZlcnNpb246J3FhJyxpdGVtczpkLnNlZ21lbnRzLm1hcChzPT4oey4uLnMsaXNzdWVzOltdfSkpfX0pO307XG4vLyDqsoDsgqzrp4jri6Qg6rKp66as65CcIOu4jOudvOyasOyggCDrrLjrp6XsnYQg7Jew64ukLiBgcmVhZHlgIOuKlCDssqsg66y27J2MwrfqsrDqs7zrpbwg6riw64uk66as64qUIOyhsOqxtCwgYHNldHVwYCDsnYAg7Y6Y7J207KeAIOydtOuPmSDsoITsl5Agcm91dGUg66W8IOuNlO2VoCDsiJgg7J6I64ukLlxuYXN5bmMgZnVuY3Rpb24gb3BlbihraW5kLHRoZW1lLHtzZXR1cCxyZWFkeT0oKT0+c3RhdGUucmVzdWx0Py5zZWdtZW50cz8ubGVuZ3RoPT09MjQsdmlld3BvcnQ9e3dpZHRoOjE0NDAsaGVpZ2h0OjkwMH0sc3RvcmFnZX09e30pe1xuIGNvbnN0IHM9YXdhaXQgc2VydmVyKGtpbmQsdGhlbWUpLGNvbnRleHQ9YXdhaXQgYnJvd3Nlci5uZXdDb250ZXh0KHt2aWV3cG9ydCxyZWR1Y2VkTW90aW9uOidyZWR1Y2UnLGFjY2VwdERvd25sb2Fkczp0cnVlfSkscGFnZT1hd2FpdCBjb250ZXh0Lm5ld1BhZ2UoKSxlcnJvcnM9W107XG4gcGFnZS5zZXREZWZhdWx0VGltZW91dCgxNTAwMCk7cGFnZS5vbigncGFnZWVycm9yJyxlPT5lcnJvcnMucHVzaChTdHJpbmcoZSkpKTtwYWdlLm9uKCdkaWFsb2cnLGQ9PnBhZ2UuX19kaWFsb2c/cGFnZS5fX2RpYWxvZyhkKTpkLmRpc21pc3MoKSk7XG4gYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL3JldmlldycsZmFrZVJldmlldyk7XG4gYXdhaXQgY29udGV4dC5hZGRJbml0U2NyaXB0KCh7dGhlbWUsc3RvcmFnZX0pPT57dHJ5e2lmKHNlc3Npb25TdG9yYWdlLmdldEl0ZW0oJ3FhLWluaXQnKSlyZXR1cm47c2Vzc2lvblN0b3JhZ2Uuc2V0SXRlbSgncWEtaW5pdCcsJzEnKTtsb2NhbFN0b3JhZ2Uuc2V0SXRlbSgnYmFuZ3VsLXVpLXRoZW1lJyx0aGVtZSk7Zm9yKGNvbnN0IFtrLHZdIG9mIE9iamVjdC5lbnRyaWVzKHN0b3JhZ2V8fHt9KSl2PT09bnVsbD9sb2NhbFN0b3JhZ2UucmVtb3ZlSXRlbShrKTpsb2NhbFN0b3JhZ2Uuc2V0SXRlbShrLHYpO31jYXRjaHt9fSx7dGhlbWUsc3RvcmFnZX0pO1xuIGlmKHNldHVwKWF3YWl0IHNldHVwKHBhZ2Uscyk7XG4gYXdhaXQgcGFnZS5nb3RvKHMudXJsKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuY29uZmlnJiYhc3RhdGUuYnVzeSk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24ocmVhZHkpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT4hc3RhdGUuYnVzeSk7XG4gcmV0dXJuIHtwYWdlLGVycm9ycyxjb250ZXh0LHVybDpzLnVybCxkaXI6cy5kaXIsZGlhbG9nOmZuPT57cGFnZS5fX2RpYWxvZz1mbjt9fTtcbn1cbmNvbnN0IHRvYXN0PShwYWdlLHRleHQpPT5wYWdlLndhaXRGb3JGdW5jdGlvbih0PT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjdG9hc3QnKS50ZXh0Q29udGVudC5pbmNsdWRlcyh0KSx0ZXh0KTtcbmNvbnN0IHRva2VuPXBhZ2U9PnBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLmNvbmZpZy50b2tlbik7XG5hc3luYyBmdW5jdGlvbiBzdGVwKHBhZ2UsdXJsLG1vZGUpe2NvbnN0IGJpZD1hd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zdGF0ZS5iYXRjaC5pZCksdD1hd2FpdCB0b2tlbihwYWdlKTtjb25zdCByPWF3YWl0IHBhZ2UucmVxdWVzdC5wb3N0KGAke3VybH0vYXBpL3FhL2dlbmVyYXRpb24tc3RlcD9iYXRjaF9pZD0ke2JpZH0mbW9kZT0ke21vZGV9YCx7aGVhZGVyczp7J1gtV29ya3NwYWNlLVRva2VuJzp0LE9yaWdpbjp1cmx9fSk7ZXhwZWN0KHIub2soKSkudG9CZSh0cnVlKTt9XG5hc3luYyBmdW5jdGlvbiBmcmVzaFVwbG9hZChwYWdlLGRpcil7YXdhaXQgcGFnZS5sb2NhdG9yKCcjbmV3LWJhdGNoJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+IXN0YXRlLmJhdGNoJiYhc3RhdGUuYnVzeSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZmlsZXMtaW5wdXQnKS5zZXRJbnB1dEZpbGVzKHBhdGguam9pbihkaXIsJ3Jldmlldy5tcDQnKSk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJhdGNoPy5zdGF0ZT09PSdkcmFmdCcmJnN0YXRlLmJhdGNoLmpvYnMubGVuZ3RoPT09MSYmIXN0YXRlLmJ1c3kpO31cblxuZm9yKGNvbnN0IHRoZW1lIG9mIFsnbGlnaHQnLCdkYXJrJ10pe1xuXG50ZXN0KGBhcGkgZXJyb3JzLCBuZXR3b3JrIGZhaWx1cmUgYW5kIHNhbWUtb3JpZ2luIGd1YXJkICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBjb25zdCB7cGFnZSxlcnJvcnMsY29udGV4dH09YXdhaXQgb3BlbigncmV2aWV3Jyx0aGVtZSk7XG4gdHJ5e1xuICAvLyBhcGkoKTogSlNPTiDslYTri4wgNTAwLCDrqqnroZ0gZGV0YWlsKDQyMiksIOyXsOqysCDsi6TtjKgsIOuLpOuluCBvcmlnaW4g6rGw67aALlxuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvcWEvaHRtbCcscj0+ci5mdWxmaWxsKHtzdGF0dXM6NTAwLGNvbnRlbnRUeXBlOid0ZXh0L2h0bWwnLGJvZHk6JzxoMT5ib29tPC9oMT4nfSkpO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvcWEvbGlzdCcscj0+ci5mdWxmaWxsKHtzdGF0dXM6NDIyLGpzb246e2RldGFpbDpbe2xvYzpbJ2JvZHknXSxtc2c6J2JhZCd9XX19KSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9xYS9kb3duJyxyPT5yLmFib3J0KCdjb25uZWN0aW9ucmVmdXNlZCcpKTtcbiAgY29uc3QgbWVzc2FnZXM9YXdhaXQgcGFnZS5ldmFsdWF0ZShhc3luYygpPT57Y29uc3QgbT1bXTtmb3IoY29uc3QgcCBvZiBbJy9hcGkvcWEvaHRtbCcsJy9hcGkvcWEvbGlzdCcsJy9hcGkvcWEvZG93biddKXRyeXthd2FpdCBhcGkocCk7fWNhdGNoKGUpe20ucHVzaChlLm1lc3NhZ2UpO310cnl7YXBwVVJMKCdodHRwczovL2V4YW1wbGUuaW52YWxpZC94Jyk7fWNhdGNoKGUpe20ucHVzaChlLm1lc3NhZ2UpO31yZXR1cm4gbTt9KTtcbiAgZXhwZWN0KG1lc3NhZ2VzWzBdKS50b0JlKCfsmpTssq3sl5Ag7Iuk7Yyo7ZaI7Iq164uI64ukLicpO2V4cGVjdChtZXNzYWdlc1sxXSkudG9CZSgn7JqU7LKtIO2YleyLneydhCDtmZXsnbjtlbTso7zshLjsmpQuJyk7XG4gIGV4cGVjdChtZXNzYWdlc1syXSkudG9NYXRjaCgv7ISc67KE7JeQIOyXsOqysO2VmOyngCDrqrvtlojsirXri4jri6QvKTtleHBlY3QobWVzc2FnZXNbM10pLnRvQ29udGFpbignc2FtZS1vcmlnaW4nKTtcbiAgLy8g7Leo7IaM65CcIOyalOyyreydgCBBYm9ydEVycm9yIOydtOumhOydhCDqt7jrjIDroZwg7Jyg7KeA7ZWc64ukKOy3qOyGjOulvCDrrLTsi5ztlZjripQg7Zi47Lac67aA6rCAIOydtOumhOycvOuhnCDqsIDrprDri6QpLlxuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZShhc3luYygpPT57Y29uc3QgYz1uZXcgQWJvcnRDb250cm9sbGVyKCk7Yy5hYm9ydCgpO3RyeXthd2FpdCBhcGkoJy9hcGkvY29uZmlnJyx7c2lnbmFsOmMuc2lnbmFsfSk7fWNhdGNoKGUpe3JldHVybiBlLm5hbWU7fX0pKS50b0JlKCdBYm9ydEVycm9yJyk7XG4gIC8vIGRvd25sb2FkKCk6IEpTT04g7JWE64uMIOyYpOulmCDrs7jrrLjrj4Qg7J297J2EIOyImCDsnojripQg66y46rWs6rCAIOuQmOyWtOyVvCDtlZzri6Qo7ZqM6reAIEYyOiBTeW50YXhFcnJvciDrrLjqtazqsIAg7IOI7Ja0IOuCmOyZlOuLpCkuXG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9kb3dubG9hZD8qJyxyPT5yLmZ1bGZpbGwoe3N0YXR1czo1MDIsY29udGVudFR5cGU6J3RleHQvaHRtbCcsYm9keTonPGh0bWw+YmFkIGdhdGV3YXk8L2h0bWw+J30pLHt0aW1lczoxfSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2Rvd25sb2FkLXRvZ2dsZScpLmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZG93bmxvYWQtc3J0JykuY2xpY2soKTthd2FpdCB0b2FzdChwYWdlLCfri6TsmrTroZzrk5zsl5Ag7Iuk7Yyo7ZaI7Iq164uI64ukLicpO1xuICAvLyDri6TsmrTroZzrk5wg7KSRIOyXsOqysCDsi6TtjKjripQgJ0ZhaWxlZCB0byBmZXRjaCcg6rCAIOyVhOuLiOudvCDsl7DqsrAg66y47KCc66GcIOydve2ejOuLpC5cbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL2Rvd25sb2FkPyonLHI9PnIuYWJvcnQoJ2Nvbm5lY3Rpb25yZWZ1c2VkJykse3RpbWVzOjF9KTthd2FpdCBwYWdlLmxvY2F0b3IoJyNkb3dubG9hZC10b2dnbGUnKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignI2Rvd25sb2FkLXR4dCcpLmNsaWNrKCk7YXdhaXQgdG9hc3QocGFnZSwn7ISc67KE7JeQIOyXsOqysO2VmOyngCDrqrvtlojsirXri4jri6QnKTtcbiAgLy8g66qo66W064qUIO2YleyLncK37ISg7YOdIOyXhuydjOydgCDsmpTssq0g7JeG7J20IOqxsOu2gO2VnOuLpC5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoYXN5bmMoKT0+e2xldCBuPTA7Y29uc3QgZj13aW5kb3cuZmV0Y2g7d2luZG93LmZldGNoPSguLi5hKT0+e24rKztyZXR1cm4gZiguLi5hKTt9O2F3YWl0IGRvd25sb2FkKCdleGUnKTtjb25zdCBzPXN0YXRlLnNlbGVjdGVkO3N0YXRlLnNlbGVjdGVkPW51bGw7YXdhaXQgZG93bmxvYWQoJ3NydCcpO3N0YXRlLnNlbGVjdGVkPXM7d2luZG93LmZldGNoPWY7cmV0dXJuIG47fSkpLnRvQmUoMCk7XG4gIC8vIOyggOyepSDslYgg7ZWcIOy0iOyViCArIO2ZleyduCDst6jshow6IOyVhOustOqyg+uPhCDrgrTroKTrsJvsp4Ag7JWK64qU64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJy5zZWdtZW50IHRleHRhcmVhJykuZmlyc3QoKS5maWxsKCfrr7jsoIDsnqUg7LSI7JWIJyk7XG4gIGxldCBhc2tlZD0nJztjb25zdCBkbD1bXTtwYWdlLm9uKCdkb3dubG9hZCcsZD0+ZGwucHVzaChkKSk7XG4gIHBhZ2UuX19kaWFsb2c9ZD0+e2Fza2VkPWQubWVzc2FnZSgpO3JldHVybiBkLmRpc21pc3MoKTt9O2F3YWl0IHBhZ2UubG9jYXRvcignI2Rvd25sb2FkLXRvZ2dsZScpLmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZG93bmxvYWQtdnR0JykuY2xpY2soKTtleHBlY3QoYXNrZWQpLnRvQ29udGFpbign7KCA7J6l65CY7KeAIOyViuydgCcpO2V4cGVjdChkbCkudG9IYXZlTGVuZ3RoKDApO1xuICAvLyBTTUkg64qUIOqzoOuluCDsnbjsvZTrlKnsnYQg7JOw6rOgLCDtl6TrjZTqsIAg7JeG7Jy866m0IOq4sOuzuCDtjIzsnbwg7J2066aE7J2EIOyTtOuLpC5cbiAgcGFnZS5fX2RpYWxvZz1kPT5kLmFjY2VwdCgpO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovZG93bmxvYWQ/Kicscj0+ci5mdWxmaWxsKHtzdGF0dXM6MjAwLGNvbnRlbnRUeXBlOid0ZXh0L3BsYWluJyxib2R5Oid4J30pLHt0aW1lczoxfSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI3NtaS1lbmNvZGluZycpLnNlbGVjdE9wdGlvbignY3A5NDknKTtjb25zdCByZXE9cGFnZS53YWl0Rm9yUmVxdWVzdCgnKiovZG93bmxvYWQ/KicpO2NvbnN0IGZpbGU9cGFnZS53YWl0Rm9yRXZlbnQoJ2Rvd25sb2FkJyk7XG4gIGlmKGF3YWl0IHBhZ2UubG9jYXRvcignI2Rvd25sb2FkLW1lbnUnKS5pc0hpZGRlbigpKWF3YWl0IHBhZ2UubG9jYXRvcignI2Rvd25sb2FkLXRvZ2dsZScpLmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZG93bmxvYWQtc21pJykuY2xpY2soKTtleHBlY3QoKGF3YWl0IHJlcSkudXJsKCkpLnRvQ29udGFpbignZW5jb2Rpbmc9Y3A5NDknKTtleHBlY3QoKGF3YWl0IGZpbGUpLnN1Z2dlc3RlZEZpbGVuYW1lKCkpLnRvQmUoJ3N1YnRpdGxlcy5zbWknKTtcbiAgcGFnZS5fX2RpYWxvZz1kPT5kLmFjY2VwdCgpO2F3YWl0IHBhZ2UubG9jYXRvcignI2NhbmNlbCcpLmNsaWNrKCk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgbW9kZWwgcmFkaW9zLCB1cGxvYWQgY2hvb3NlciwgaW50ZXJ2YWwgaGVscCBhbmQgdG9vbHRpcCBieSBrZXlib2FyZCAoJHt0aGVtZX0pYCxhc3luYygpPT57XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHQsZGlyfT1hd2FpdCBvcGVuKCdnZW5lcmF0aW9uJyx0aGVtZSx7cmVhZHk6KCk9PnRydWV9KTtcbiB0cnl7XG4gIC8vIOyZhOujjOuQnCDrrLbsnYzsnYAg65Ox66Gd7J2EIOyeoOq3vOuLpDog7ISg7YOdIOuplOuJtOqwgCDsl7Trpqzsp4Ag7JWK6rOgIOyEoO2DnSDsnoXroKXsnYAg67mE7Zmc7ISx7Jy866GcIOuCqOuKlOuLpC5cbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2Ryb3Atem9uZScpKS50b0hhdmVBdHRyaWJ1dGUoJ2FyaWEtZGlzYWJsZWQnLCd0cnVlJyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZHJvcC16b25lJykuZGlzcGF0Y2hFdmVudCgnY2xpY2snKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjdXBsb2FkLWNob2ljZS1tZW51JykpLnRvQmVIaWRkZW4oKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+Y2hvb3NlVXBsb2FkKCd2aWRlbycpKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjdXBsb2FkLWNob2ljZS1tZW51JykpLnRvQmVIaWRkZW4oKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjbmV3LWJhdGNoJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+IXN0YXRlLmJhdGNoJiYhc3RhdGUuYnVzeSk7XG4gIC8vIOuqqOuNuDog7J2064+ZIHRhYmluZGV4IOqwgCDrsKntlqXtgqTCt0hvbWXCt0VuZCDrpbwg65Sw65286rCA66mwIOuBneyXkOyEnCDrj4zslYTqsITri6QuIOuLpOuluCDtgqTsmYAg7LSI7KCQIOyXhuuKlCDrjIDsg4HsnYAg66y07Iuc7ZWc64ukLlxuICBjb25zdCBjaGVja2VkPSgpPT5wYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjbW9kZWxzIFthcmlhLWNoZWNrZWQ9dHJ1ZV0nKS5kYXRhc2V0Lm1vZGVsKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjbW9kZWxzIFtkYXRhLW1vZGVsPXR1cmJvXScpLmZvY3VzKCk7YXdhaXQgcGFnZS5rZXlib2FyZC5wcmVzcygnQXJyb3dSaWdodCcpO2V4cGVjdChhd2FpdCBjaGVja2VkKCkpLnRvQmUoJ3NtYWxsJyk7XG4gIGF3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ0Fycm93TGVmdCcpO2V4cGVjdChhd2FpdCBjaGVja2VkKCkpLnRvQmUoJ3R1cmJvJyk7YXdhaXQgcGFnZS5rZXlib2FyZC5wcmVzcygnQXJyb3dVcCcpO2V4cGVjdChhd2FpdCBjaGVja2VkKCkpLnRvQmUoJ21lZGl1bScpO1xuICBhd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdIb21lJyk7ZXhwZWN0KGF3YWl0IGNoZWNrZWQoKSkudG9CZSgnc21hbGwnKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFbmQnKTtleHBlY3QoYXdhaXQgY2hlY2tlZCgpKS50b0JlKCd0dXJibycpO2F3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ0Fycm93RG93bicpO2V4cGVjdChhd2FpdCBjaGVja2VkKCkpLnRvQmUoJ3NtYWxsJyk7XG4gIGF3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ2EnKTtleHBlY3QoYXdhaXQgY2hlY2tlZCgpKS50b0JlKCdzbWFsbCcpO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5hY3RpdmVFbGVtZW50LmRhdGFzZXQubW9kZWwpKS50b0JlKCdzbWFsbCcpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5hY3RpdmVFbGVtZW50LmJsdXIoKSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjbW9kZWxzJykuZGlzcGF0Y2hFdmVudCgna2V5ZG93bicse2tleTonQXJyb3dSaWdodCd9KTtleHBlY3QoYXdhaXQgY2hlY2tlZCgpKS50b0JlKCdzbWFsbCcpO1xuICAvLyDshKTsoJXsl5Ag7JeG64qUIOuqqOuNuOydgCDruYTtmZzshLEsIOyyqyDtmZzshLEg652865SU7Jik6rCAIO2DrSDsoJXsp4DsoJDsnbQg65Cc64ukLlxuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57c3RhdGUuY29uZmlnLm1vZGVscz1zdGF0ZS5jb25maWcubW9kZWxzLmZpbHRlcihtPT5tLmlkIT09J3NtYWxsJyk7c2V0TW9kZWxDaG9pY2UoJ3NtYWxsJyk7dXBkYXRlQ29udHJvbHMoKTt9KTtcbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PlsuLi5kb2N1bWVudC5xdWVyeVNlbGVjdG9yQWxsKCcjbW9kZWxzIFtkYXRhLW1vZGVsXScpXS5tYXAoYj0+W2IuZGlzYWJsZWQsYi50YWJJbmRleCxiLnRpdGxlLmluY2x1ZGVzKCfri6Tsi5wg7Iuc7J6RJyldKSkpLnRvRXF1YWwoW1t0cnVlLC0xLHRydWVdLFtmYWxzZSwwLGZhbHNlXSxbZmFsc2UsLTEsZmFsc2VdXSk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNzdGFydC1yZWFzb24nKSkudG9IYXZlVGV4dCgn66qo64247J2EIOyEoO2Dne2VtOyjvOyEuOyalC4nKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmNvbmZpZy5tb2RlbHMuZmluZChtPT5tLmlkPT09J21lZGl1bScpLmF2YWlsYWJsZT1mYWxzZTtzZXRNb2RlbENob2ljZSgnbWVkaXVtJyk7dXBkYXRlQ29udHJvbHMoKTt9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3RhcnQtcmVhc29uJykpLnRvQ29udGFpblRleHQoJ+uhnOy7rCDtjIzsnbzsnbQg7JeG7Iq164uI64ukJyk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNtb2RlbHMgW2RhdGEtbW9kZWw9bWVkaXVtXScpLmdldEF0dHJpYnV0ZSgndGl0bGUnKSkudG9Db250YWluKCfroZzsu6wg66qo6424IO2MjOydvCcpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9PntzdGF0ZS5jb25maWc9YXdhaXQgYXBpKCcvYXBpL2NvbmZpZycpO3NldE1vZGVsQ2hvaWNlKG51bGwpO3VwZGF0ZUNvbnRyb2xzKCk7fSk7ZXhwZWN0KGF3YWl0IGNoZWNrZWQoKSkudG9CZSgndHVyYm8nKTtcbiAgLy8g7JeF66Gc65OcIOyEoO2DnSDrqZTribQ6IEVudGVywrdTcGFjZcK37JWE656YIOuwqe2Wpe2CpOuhnCDsl7Tqs6AsIOuwqe2Wpe2CpMK3SG9tZcK3RW5kIOuhnCDsnbTrj5ksIFRhYsK3RXNjYXBlwrfrsJTquaUg7YG066at7Jy866GcIOuLq+uKlOuLpC5cbiAgY29uc3QgbWVudT1wYWdlLmxvY2F0b3IoJyN1cGxvYWQtY2hvaWNlLW1lbnUnKSxmb2N1c2VkPSgpPT5wYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5hY3RpdmVFbGVtZW50LmlkKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZHJvcC16b25lJykuZm9jdXMoKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFbnRlcicpO2F3YWl0IGV4cGVjdChtZW51KS50b0JlVmlzaWJsZSgpO2V4cGVjdChhd2FpdCBmb2N1c2VkKCkpLnRvQmUoJ3BpY2stdmlkZW8nKTtcbiAgYXdhaXQgcGFnZS5rZXlib2FyZC5wcmVzcygnQXJyb3dEb3duJyk7ZXhwZWN0KGF3YWl0IGZvY3VzZWQoKSkudG9CZSgncGljay1mb2xkZXInKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdBcnJvd1JpZ2h0Jyk7ZXhwZWN0KGF3YWl0IGZvY3VzZWQoKSkudG9CZSgncGljay12aWRlbycpO1xuICBhd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdBcnJvd1VwJyk7ZXhwZWN0KGF3YWl0IGZvY3VzZWQoKSkudG9CZSgncGljay1mb2xkZXInKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdIb21lJyk7ZXhwZWN0KGF3YWl0IGZvY3VzZWQoKSkudG9CZSgncGljay12aWRlbycpO2F3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ0VuZCcpO2V4cGVjdChhd2FpdCBmb2N1c2VkKCkpLnRvQmUoJ3BpY2stZm9sZGVyJyk7XG4gIGF3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ3gnKTtleHBlY3QoYXdhaXQgZm9jdXNlZCgpKS50b0JlKCdwaWNrLWZvbGRlcicpO1xuICBhd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFc2NhcGUnKTthd2FpdCBleHBlY3QobWVudSkudG9CZUhpZGRlbigpO2V4cGVjdChhd2FpdCBmb2N1c2VkKCkpLnRvQmUoJ2Ryb3Atem9uZScpO1xuICBhd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCcgJyk7YXdhaXQgZXhwZWN0KG1lbnUpLnRvQmVWaXNpYmxlKCk7YXdhaXQgcGFnZS5rZXlib2FyZC5wcmVzcygnU2hpZnQrVGFiJyk7YXdhaXQgZXhwZWN0KG1lbnUpLnRvQmVIaWRkZW4oKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZHJvcC16b25lJykuZm9jdXMoKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdBcnJvd0Rvd24nKTthd2FpdCBleHBlY3QobWVudSkudG9CZVZpc2libGUoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNkcm9wLXpvbmUnKS5mb2N1cygpO2F3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ0Fycm93RG93bicpO2F3YWl0IGV4cGVjdChtZW51KS50b0JlVmlzaWJsZSgpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNkcm9wLXpvbmUnKS5wcmVzcygnRW50ZXInKTthd2FpdCBleHBlY3QobWVudSkudG9CZUhpZGRlbigpO2F3YWl0IHBhZ2UubG9jYXRvcignI2Ryb3Atem9uZScpLnByZXNzKCdxJyk7YXdhaXQgZXhwZWN0KG1lbnUpLnRvQmVIaWRkZW4oKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZHJvcC16b25lJykuY2xpY2soKTthd2FpdCBleHBlY3QobWVudSkudG9CZVZpc2libGUoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyN1cGxvYWQtY2hvaWNlLW1lbnUnKS5jbGljayh7cG9zaXRpb246e3g6Mix5OjJ9fSk7YXdhaXQgZXhwZWN0KG1lbnUpLnRvQmVWaXNpYmxlKCk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignLmJyYW5kLWNvcHkgaDEnKS5jbGljaygpO2F3YWl0IGV4cGVjdChtZW51KS50b0JlSGlkZGVuKCk7YXdhaXQgcGFnZS5rZXlib2FyZC5wcmVzcygnRXNjYXBlJyk7XG4gIC8vIO2PtOuNlCDtla3rqqnsnYQg6rOg66W066m0IO2PtOuNlCDsnoXroKXsnbQg7Je066aw64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNkcm9wLXpvbmUnKS5jbGljaygpO2NvbnN0IGNob29zZXI9cGFnZS53YWl0Rm9yRXZlbnQoJ2ZpbGVjaG9vc2VyJyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjcGljay1mb2xkZXInKS5jbGljaygpO2V4cGVjdCgoYXdhaXQgY2hvb3NlcikuaXNNdWx0aXBsZSgpKS50b0JlKHRydWUpO1xuICAvLyDqtazqsIQg6rCE6rKpOiDqs6DsoJXCt+yggeydkcK37J6Q64+ZIOuPhOybgOunkOqzvCDtkZzsi5wuIOuylOychOulvCDrspfslrTrgpwg6rO86rGwIOqwkuydtOuptCDsi5zsnpHsnbQg66eJ7Z6M64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNmaWxlcy1pbnB1dCcpLnNldElucHV0RmlsZXMocGF0aC5qb2luKGRpciwncmV2aWV3Lm1wNCcpKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuYmF0Y2g/LmpvYnMubGVuZ3RoPT09MSYmIXN0YXRlLmJ1c3kpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNpbnRlcnZhbC1zZWxlY3QnKS5zZWxlY3RPcHRpb24oJ2FkYXB0aXZlJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2ludGVydmFsLWhlbHAnKSkudG9Db250YWluVGV4dCgn66y47J6lwrfqtazsoIgnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3RhcnQtcmVhc29uJykpLnRvQ29udGFpblRleHQoJ+qwgOuPheyEsSDstZzsoIHtmZQnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjaW50ZXJ2YWwtc2VsZWN0Jykuc2VsZWN0T3B0aW9uKCc1Jyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2ludGVydmFsLWhlbHAnKSkudG9Db250YWluVGV4dCgn7JW9IDXstIgnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3RhcnQtcmVhc29uJykpLnRvQ29udGFpblRleHQoJzXstIgg66qp7ZGcJyk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzZXRJbnRlcnZhbENob2ljZSg5OSwndGltZScpO30pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNpbnRlcnZhbC1oZWxwJykpLnRvSGF2ZVRleHQoJ+u2hO2VoCDrsKnsi53snYQg7ISg7YOd7ZW07KO87IS47JqULicpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNzdGFydCcpKS50b0JlRGlzYWJsZWQoKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3RhcnQtcmVhc29uJykpLnRvQ29udGFpblRleHQoJzF+NjDstIgnKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhcnQoKSk7YXdhaXQgdG9hc3QocGFnZSwnMX42MOy0iCcpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zZXRJbnRlcnZhbENob2ljZShudWxsLCdzZW50ZW5jZScpKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjaW50ZXJ2YWwtaGVscCcpKS50b0NvbnRhaW5UZXh0KCfsnbTsoIQg66y47J6lIOyasOyEoCcpO2V4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNpbnRlcnZhbC1zZWxlY3Qgb3B0aW9uW2RhdGEtbGVnYWN5XScpLmNvdW50KCkpLnRvQmUoMSk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnNldEludGVydmFsQ2hvaWNlKG51bGwsJ2F1dG8nKSk7ZXhwZWN0KGF3YWl0IHBhZ2UubG9jYXRvcignI2ludGVydmFsLXNlbGVjdCBvcHRpb25bZGF0YS1sZWdhY3ldJykuY291bnQoKSkudG9CZSgwKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjaW50ZXJ2YWwtaGVscCcpKS50b0NvbnRhaW5UZXh0KCfsm5DrrLjqs7wg7Iuc6rCBJyk7XG4gIC8vIOuqqOuNuCDtiLTtjIE6IOy0iOygkMK366eI7Jqw7IqkIOyYrOumvOyXkCDrs7TsnbTqs6AsIOyYrOumsCDrj5nslYjsnYAg64qm7J2AIOuWoOuCqOyXkOuPhCDsnKDsp4AsIEVzY2FwZcK37Iqk7YGs66GkwrftgazquLAg67OA6rK9wrfstIjsoJAg7J6D7J2M7JeQIOuLq+2ejOuLpC5cbiAgY29uc3QgdGlwPXBhZ2UubG9jYXRvcignI21vZGVsLWhlbHAnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjbW9kZWwtaGludCcpLmZvY3VzKCk7YXdhaXQgZXhwZWN0KHRpcCkudG9IYXZlQ2xhc3MoL2lzLXZpc2libGUvKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFc2NhcGUnKTthd2FpdCBleHBlY3QodGlwKS5ub3QudG9IYXZlQ2xhc3MoL2lzLXZpc2libGUvKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNtb2RlbC1oaW50JykuYmx1cigpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNtb2RlbC1oaW50JykuaG92ZXIoKTthd2FpdCBleHBlY3QodGlwKS50b0hhdmVDbGFzcygvaXMtdmlzaWJsZS8pO2F3YWl0IHRpcC5ob3ZlcigpO2F3YWl0IHBhZ2Uud2FpdEZvclRpbWVvdXQoMTUwKTthd2FpdCBleHBlY3QodGlwKS50b0hhdmVDbGFzcygvaXMtdmlzaWJsZS8pO1xuICBhd2FpdCBwYWdlLm1vdXNlLm1vdmUoNSw1KTthd2FpdCBleHBlY3QodGlwKS5ub3QudG9IYXZlQ2xhc3MoL2lzLXZpc2libGUvKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjbW9kZWwtaGludCcpLmhvdmVyKCk7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignLnNldHVwLXNjcm9sbCcpLmRpc3BhdGNoRXZlbnQobmV3IEV2ZW50KCdzY3JvbGwnKSkpO2F3YWl0IGV4cGVjdCh0aXApLm5vdC50b0hhdmVDbGFzcygvaXMtdmlzaWJsZS8pO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNtb2RlbC1oaW50JykuaG92ZXIoKTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT53aW5kb3cuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ3Jlc2l6ZScpKSk7YXdhaXQgZXhwZWN0KHRpcCkubm90LnRvSGF2ZUNsYXNzKC9pcy12aXNpYmxlLyk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI21vZGVsLWhpbnQnKS5ob3ZlcigpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PndpbmRvdy5kaXNwYXRjaEV2ZW50KG5ldyBFdmVudCgnYmx1cicpKSk7YXdhaXQgZXhwZWN0KHRpcCkubm90LnRvSGF2ZUNsYXNzKC9pcy12aXNpYmxlLyk7XG4gIC8vIO2ZlOuptCDslYTrnpgg6rCA7J6l7J6Q66asIOq3vOyymOyXkOyEnOuKlCDsubTrk5zqsIAg7JyE66GcIOuSpOynke2YgCDtmZTrqbQg7JWI7JeQIOuouOusuOuLpC5cbiAgYXdhaXQgcGFnZS5zZXRWaWV3cG9ydFNpemUoe3dpZHRoOjE0NDAsaGVpZ2h0OjQyMH0pO2F3YWl0IHBhZ2UubG9jYXRvcignI21vZGVsLWhpbnQnKS5zY3JvbGxJbnRvVmlld0lmTmVlZGVkKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjbW9kZWwtaGludCcpLmhvdmVyKCk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57Y29uc3Qgcj1kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjbW9kZWwtaGVscCcpLmdldEJvdW5kaW5nQ2xpZW50UmVjdCgpO3JldHVybiByLnRvcD49MCYmci5ib3R0b208PWlubmVySGVpZ2h0O30pKS50b0JlKHRydWUpO1xuICBleHBlY3QoZXJyb3JzKS50b0VxdWFsKFtdKTtcbiB9ZmluYWxseXthd2FpdCBjb250ZXh0LmNsb3NlKCk7fVxufSk7XG5cbnRlc3QoYHVwbG9hZHM6IGZvbGRlciBwYXRocywgcmVqZWN0aW9ucywgbGltaXRzLCB0cmFuc3BvcnQgZmFpbHVyZXMgYW5kIGRyb3AgKCR7dGhlbWV9KWAsYXN5bmMoKT0+e1xuIGNvbnN0IHtwYWdlLGVycm9ycyxjb250ZXh0LGRpcix1cmx9PWF3YWl0IG9wZW4oJ2dlbmVyYXRpb24nLHRoZW1lLHtyZWFkeTooKT0+dHJ1ZX0pO1xuIHRyeXtcbiAgY29uc3QgZm9sZGVyPWZzLm1rZHRlbXBTeW5jKHBhdGguam9pbihvdXQsJ3VwbG9hZC0nKSksaW5uZXI9cGF0aC5qb2luKGZvbGRlciwn6rCV7J2YIO2PtOuNlCcpO2ZzLm1rZGlyU3luYyhpbm5lcik7XG4gIGZzLmNvcHlGaWxlU3luYyhwYXRoLmpvaW4oZGlyLCdyZXZpZXcubXA0JykscGF0aC5qb2luKGlubmVyLCfssqsg7JiB7IOBLm1wNCcpKTtmcy5jb3B5RmlsZVN5bmMocGF0aC5qb2luKGRpciwncmV2aWV3Lm1wNCcpLHBhdGguam9pbihpbm5lciwn65GY7Ke4IOyYgeyDgS5tcDQnKSk7ZnMud3JpdGVGaWxlU3luYyhwYXRoLmpvaW4oaW5uZXIsJ+uplOuqqC50eHQnKSwnbm90IHZpZGVvJyk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI25ldy1iYXRjaCcpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PiFzdGF0ZS5iYXRjaCYmIXN0YXRlLmJ1c3kpO1xuICAvLyDqsJzsiJgg7KCc7ZWcIOqygOyCrOuKlCDsmpTssq0g7KCE7JeQIO2VnOuLpC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmNvbmZpZy5tYXhfZmlsZXM9MTt9KTtsZXQgdXBsb2Fkcz0wO3BhZ2Uub24oJ3JlcXVlc3QnLHI9PntpZihyLnVybCgpLmVuZHNXaXRoKCcvYXBpL3VwbG9hZHMnKSl1cGxvYWRzKys7fSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2ZvbGRlci1pbnB1dCcpLnNldElucHV0RmlsZXMoaW5uZXIpO2F3YWl0IHRvYXN0KHBhZ2UsJ+y1nOuMgCAx6rCcJyk7ZXhwZWN0KHVwbG9hZHMpLnRvQmUoMCk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzdGF0ZS5jb25maWcubWF4X2ZpbGVzPTIwMDt9KTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT51cGxvYWRGaWxlcyhbXSkpO2F3YWl0IHRvYXN0KHBhZ2UsJ+2MjOydvOydtCDsl4bsirXri4jri6QnKTtcbiAgLy8g7KCE7IahIOyLpO2MqDogSFRNTCDrs7jrrLgsIEpTT04g7Jik66WYIGRldGFpbCwg66y47J6Q7Je0IOyVhOuLjCBkZXRhaWwsIOuBiuq4tCDsl7DqsrAuXG4gIGZvcihjb25zdCBbcm91dGUsbWVzc2FnZV0gb2YgW1tyPT5yLmZ1bGZpbGwoe3N0YXR1czo1MDAsY29udGVudFR5cGU6J3RleHQvaHRtbCcsYm9keTonPGI+eDwvYj4nfSksJ+yEnOuyhCDsnZHri7XsnYQg7ZmV7J247ZWgIOyImCDsl4bsirXri4jri6QnXSxbcj0+ci5mdWxmaWxsKHtzdGF0dXM6NDEzLGpzb246e2RldGFpbDon7ZWp7ISxIOyaqeufiSDstIjqs7wnfX0pLCftlanshLEg7Jqp65+JIOy0iOqzvCddLFtyPT5yLmZ1bGZpbGwoe3N0YXR1czo0MjIsanNvbjp7ZGV0YWlsOlsxXX19KSwn65Ox66Gd7JeQIOyLpO2MqO2WiOyKteuLiOuLpCddLFtyPT5yLmFib3J0KCdjb25uZWN0aW9ucmVzZXQnKSwn7KCE7IahIOyXsOqysOydtCDrgYrqsrzsirXri4jri6QnXV0pe1xuICAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3VwbG9hZHMnLHJvdXRlLHt0aW1lczoxfSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZmlsZXMtaW5wdXQnKS5zZXRJbnB1dEZpbGVzKHBhdGguam9pbihkaXIsJ3Jldmlldy5tcDQnKSk7YXdhaXQgdG9hc3QocGFnZSxtZXNzYWdlKTtcbiAgIGF3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT4hc3RhdGUuYnVzeSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3VwbG9hZC1zdGF0dXMnKSkudG9CZUhpZGRlbigpO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zdGF0ZS5iYXRjaCkpLnRvQmVOdWxsKCk7XG4gIH1cbiAgLy8g7Iuk7KCcIO2PtOuNlCDsl4XroZzrk5w6IOyDgeuMgCDqsr3roZzqsIAg67O07J206rOgIOyngOybkO2VmOyngCDslYrripQg7YyM7J287J2AIOqxsOu2gCDrqqnroZ3sl5Ag7Jik66W464ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNmb2xkZXItaW5wdXQnKS5zZXRJbnB1dEZpbGVzKGlubmVyKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuYmF0Y2g/LmpvYnMubGVuZ3RoPT09MiYmIXN0YXRlLmJ1c3kpO1xuICBhd2FpdCB0b2FzdChwYWdlLCcy6rCcIOyYgeyDgSDrk7HroZ0gwrcgMeqwnCDsoJzsmbgnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjdXBsb2FkLXJlamVjdGlvbnMnKSkudG9CZVZpc2libGUoKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjdXBsb2FkLXJlamVjdGlvbnMgc3VtbWFyeScpKS50b0hhdmVUZXh0KCfrk7HroZ0g7KCc7Jm4IDHqsJwnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjdXBsb2FkLXJlamVjdGlvbnMgbGknKSkudG9Db250YWluVGV4dCgn66mU66qoLnR4dCcpO1xuICBhd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLW5hbWUgc21hbGwnKS5maXJzdCgpKS50b0NvbnRhaW5UZXh0KCfqsJXsnZgg7Y+0642ULycpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNxdWV1ZSAucXVldWUtbmFtZSBzbWFsbCcpLmZpcnN0KCkpLnRvQmVWaXNpYmxlKCk7XG4gIC8vIOqwmeydgCDstIjslYjsl5Ag65GQIOuyiOynuOuhnCDrk7HroZ3tlZjrqbQg7J207Ja0IOu2meuKlOuLpC4g6rGw67aA6rCAIOyXhuycvOuptCDtjKjrhJDsnYAg7Iio6rKo7KeEIOyxhOuhnC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZmlsZXMtaW5wdXQnKS5zZXRJbnB1dEZpbGVzKHBhdGguam9pbihkaXIsJ3Jldmlldy5tcDQnKSk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJhdGNoPy5qb2JzLmxlbmd0aD09PTMmJiFzdGF0ZS5idXN5KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjdXBsb2FkLXJlamVjdGlvbnMnKSkudG9CZUhpZGRlbigpO1xuICBhd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLXJvdycse2hhc1RleHQ6J3Jldmlldy5tcDQnfSkubG9jYXRvcignc21hbGwnKSkudG9CZUhpZGRlbigpO1xuICAvLyDrgYzslrQg64aT6riwOiDrk6TslrTsmKTrqbQg6rCV7KGwLCDrgpjqsIDrqbQg7ZW07KCcLiDrhpPsnYAgRmlsZSDqsJ3ssrTripQg7ZWt66qpIOygleuztCDsl4bsnbTrj4Qg65Ox66Gd65Cc64ukLlxuICBjb25zdCB6b25lPXBhZ2UubG9jYXRvcignI2Ryb3Atem9uZScpO2F3YWl0IHpvbmUuZGlzcGF0Y2hFdmVudCgnZHJhZ2VudGVyJyk7YXdhaXQgZXhwZWN0KHpvbmUpLnRvSGF2ZUNsYXNzKC9vdmVyLyk7YXdhaXQgem9uZS5kaXNwYXRjaEV2ZW50KCdkcmFnbGVhdmUnKTthd2FpdCBleHBlY3Qoem9uZSkubm90LnRvSGF2ZUNsYXNzKC9vdmVyLyk7XG4gIGNvbnN0IGJ5dGVzPWZzLnJlYWRGaWxlU3luYyhwYXRoLmpvaW4oZGlyLCdyZXZpZXcubXA0JykpLnRvU3RyaW5nKCdiYXNlNjQnKTtcbiAgY29uc3QgZHJvcD1hc3luYygpPT57YXdhaXQgcGFnZS5ldmFsdWF0ZShiPT57Y29uc3QgZGF0YT1VaW50OEFycmF5LmZyb20oYXRvYihiKSxjPT5jLmNoYXJDb2RlQXQoMCkpLHQ9bmV3IERhdGFUcmFuc2ZlcigpO3QuaXRlbXMuYWRkKG5ldyBGaWxlKFtkYXRhXSwn64GM7Ja064aT6riwLm1wNCcse3R5cGU6J3ZpZGVvL21wNCd9KSk7Y29uc3Qgej1kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjZHJvcC16b25lJyk7ei5kaXNwYXRjaEV2ZW50KG5ldyBEcmFnRXZlbnQoJ2RyYWdvdmVyJyx7ZGF0YVRyYW5zZmVyOnQsYnViYmxlczp0cnVlLGNhbmNlbGFibGU6dHJ1ZX0pKTt6LmRpc3BhdGNoRXZlbnQobmV3IERyYWdFdmVudCgnZHJvcCcse2RhdGFUcmFuc2Zlcjp0LGJ1YmJsZXM6dHJ1ZSxjYW5jZWxhYmxlOnRydWV9KSk7fSxieXRlcyk7fTtcbiAgYXdhaXQgZHJvcCgpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5zdGF0ZS5iYXRjaD8uam9icy5sZW5ndGg9PT00JiYhc3RhdGUuYnVzeSk7YXdhaXQgZXhwZWN0KHpvbmUpLm5vdC50b0hhdmVDbGFzcygvb3Zlci8pO1xuICAvLyBkcm9wcGVkRmlsZXMoKTog7Y+0642UIO2VreuqqeydgCDsnqzqt4DroZwg64+M6rOgLCDtjIzsnbwg6rCc7IiYIOygnO2VnOyXkOyEnCDrqYjstpjri6QuXG4gIGNvbnN0IHdhbGtlZD1hd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9Pntjb25zdCBmaWxlPW49Pih7aXNGaWxlOnRydWUsbmFtZTpuLGZpbGU6KG9rKT0+b2sobmV3IEZpbGUoWyd4J10sbikpfSk7Y29uc3QgZGlyRW50cnk9KG4sa2lkcyk9Pih7aXNEaXJlY3Rvcnk6dHJ1ZSxuYW1lOm4sY3JlYXRlUmVhZGVyOigpPT57bGV0IGRvbmU9ZmFsc2U7cmV0dXJuIHtyZWFkRW50cmllczpvaz0+e29rKGRvbmU/W106a2lkcyk7ZG9uZT10cnVlO319O319KTtcbiAgIGNvbnN0IHRyZWU9ZGlyRW50cnkoJ+yDgeychCcsW2ZpbGUoJ2EubXA0JyksZGlyRW50cnkoJ+2VmOychCcsW2ZpbGUoJ2IubXA0JyldKV0pO2NvbnN0IGZha2U9e2l0ZW1zOlt7d2Via2l0R2V0QXNFbnRyeTooKT0+dHJlZX1dLGZpbGVzOltdfTtjb25zdCBsaXN0PWF3YWl0IGRyb3BwZWRGaWxlcyhmYWtlKTtcbiAgIHN0YXRlLmNvbmZpZy5tYXhfZmlsZXM9MTtsZXQgZXJyb3I9Jyc7dHJ5e2F3YWl0IGRyb3BwZWRGaWxlcyhmYWtlKTt9Y2F0Y2goZSl7ZXJyb3I9ZS5tZXNzYWdlO31zdGF0ZS5jb25maWcubWF4X2ZpbGVzPTIwMDtyZXR1cm4ge3BhdGhzOmxpc3QubWFwKGk9PmkucGF0aCksZXJyb3J9O30pO1xuICBleHBlY3Qod2Fsa2VkLnBhdGhzKS50b0VxdWFsKFsn7IOB7JyEL2EubXA0Jywn7IOB7JyEL+2VmOychC9iLm1wNCddKTtleHBlY3Qod2Fsa2VkLmVycm9yKS50b0NvbnRhaW4oJ+y1nOuMgCAx6rCcJyk7XG4gIC8vIOuGk+q4sCDsmKTrpZjrpbwg7JWM66as6rOgLCDsi5zsnpHrkJwg66y27J2M7J2AIOuGk+q4sOulvCDrrLTsi5ztlZzri6QuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pnt3aW5kb3cuX19kcm9wcGVkPWRyb3BwZWRGaWxlcztkcm9wcGVkRmlsZXM9YXN5bmMoKT0+e3Rocm93IG5ldyBFcnJvcign7ZWp7ISxIOuTnOuhrSDsmKTrpZgnKTt9O30pO2F3YWl0IGRyb3AoKTthd2FpdCB0b2FzdChwYWdlLCftlanshLEg65Oc66GtIOyYpOulmCcpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntkcm9wcGVkRmlsZXM9d2luZG93Ll9fZHJvcHBlZDt9KTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc3RhcnQnKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5zdGF0ZS5iYXRjaD8uc3RhdGU9PT0ncnVubmluZycmJiFzdGF0ZS5idXN5KTthd2FpdCBkcm9wKCk7YXdhaXQgcGFnZS53YWl0Rm9yVGltZW91dCgzMDApO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zdGF0ZS5iYXRjaC5qb2JzLmxlbmd0aCkpLnRvQmUoNCk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnVwbG9hZEZpbGVzKFt7ZmlsZTpuZXcgRmlsZShbJ3gnXSwneC5tcDQnKSxwYXRoOid4Lm1wNCd9XSkpO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zdGF0ZS5idXN5KSkudG9CZShmYWxzZSk7XG4gIC8vIOqzteyaqSDrjbDsnbTthLAg7ISc67KE66W8IOyLpO2WiSDspJHsnbgg66y27J2MIOyXhuydtCDrgqjqsqgg65GU64ukLlxuICBhd2FpdCBzdGVwKHBhZ2UsdXJsLCdmYWlsJyk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJhdGNoPy5zdGF0ZT09PSdmYWlsZWQnKTtcbiAgZXhwZWN0KGVycm9ycykudG9FcXVhbChbXSk7XG4gfWZpbmFsbHl7YXdhaXQgY29udGV4dC5jbG9zZSgpO31cbn0pO1xuXG50ZXN0KGBnZW5lcmF0aW9uIGNvbnRyb2xzOiByZXRyeSBhbmQgcmVzdGFydCBmcm9tIGJlZ2lubmluZywgcmVzZXQgcGxhbiwgcmVzZXQgZmFpbHVyZSAoJHt0aGVtZX0pYCxhc3luYygpPT57XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHQsZGlyLHVybH09YXdhaXQgb3BlbignZ2VuZXJhdGlvbicsdGhlbWUse3JlYWR5OigpPT50cnVlfSk7XG4gdHJ5e1xuICBjb25zdCBjb25maXJtYXRpb25zPVtdO3BhZ2UuX19kaWFsb2c9ZD0+e2NvbmZpcm1hdGlvbnMucHVzaChkLm1lc3NhZ2UoKSk7cmV0dXJuIHBhZ2UuX19hbnN3ZXI9PT1mYWxzZT9kLmRpc21pc3MoKTpkLmFjY2VwdCgpO307XG4gIGF3YWl0IGZyZXNoVXBsb2FkKHBhZ2UsZGlyKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNzdGFydCcpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJhdGNoPy5zdGF0ZT09PSdydW5uaW5nJyYmIXN0YXRlLmJ1c3kpO1xuICBhd2FpdCBzdGVwKHBhZ2UsdXJsLCdmYWlsJyk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJhdGNoPy5zdGF0ZT09PSdmYWlsZWQnKTtcbiAgLy8g64uk7IucIOyLnOuPhDogJ+yymOydjOu2gO2EsCcg7Lap64+M7J2066m0IOusu+uKlOuLpC4g7Leo7IaM7ZWY66m0IOybkOuemCDsmKTrpZjrpbwsIOyImOudve2VmOuptCBhbGxvd19mcm9tX2JlZ2lubmluZyDsnLzroZwg64uk7IucIOuztOuCuOuLpC5cbiAgY29uc3QgYm9kaWVzPVtdO2F3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9yZXRyeScscj0+e2JvZGllcy5wdXNoKHIucmVxdWVzdCgpLnBvc3REYXRhKCkpO3JldHVybiBib2RpZXMubGVuZ3RoPDM/ci5mdWxmaWxsKHtzdGF0dXM6NDA5LGpzb246e2RldGFpbDon7LK07YGs7Y+s7J247Yq46rCAIOyXhuyWtCDsspjsnYzrtoDthLAg7LKY66as7ZW07JW8IO2VqeuLiOuLpC4nfX0pOnIuZnVsZmlsbCh7anNvbjp7b2s6dHJ1ZX19KTt9KTtcbiAgcGFnZS5fX2Fuc3dlcj1mYWxzZTthd2FpdCBwYWdlLmxvY2F0b3IoJyNxdWV1ZSAucmV0cnknKS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+yymOydjOu2gO2EsCDsspjrpqztlbTslbwnKTtleHBlY3QoYm9kaWVzKS50b0VxdWFsKFtudWxsXSk7XG4gIHBhZ2UuX19hbnN3ZXI9dHJ1ZTthd2FpdCBwYWdlLmxvY2F0b3IoJyNxdWV1ZSAucmV0cnknKS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+yLpO2MqO2VnCDsmIHsg4HsnYQg64uk7IucIOyymOumrO2VqeuLiOuLpCcpO2V4cGVjdChKU09OLnBhcnNlKGJvZGllc1syXSkpLnRvRXF1YWwoe2FsbG93X2Zyb21fYmVnaW5uaW5nOnRydWV9KTtcbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL3JldHJ5JyxyPT5yLmZ1bGZpbGwoe3N0YXR1czo1MDAsanNvbjp7ZGV0YWlsOiftlanshLEg7ISc67KEIOyYpOulmCd9fSkpO2F3YWl0IHBhZ2UubG9jYXRvcignI3F1ZXVlIC5yZXRyeScpLmNsaWNrKCk7YXdhaXQgdG9hc3QocGFnZSwn7ZWp7ISxIOyEnOuyhCDsmKTrpZgnKTthd2FpdCBwYWdlLnVucm91dGUoJyoqL2FwaS92aWRlb3MvKi9yZXRyeScpO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZShhc3luYygpPT57c3RhdGUuYnVzeT10cnVlO2F3YWl0IHJldHJ5Sm9iKCd4Jyk7YXdhaXQgcmVzdGFydEdlbmVyYXRpb24oKTthd2FpdCBjb250cm9sR2VuZXJhdGlvbigpO2F3YWl0IHN0YXJ0KCk7c3RhdGUuYnVzeT1mYWxzZTtyZXR1cm4gdHJ1ZTt9KSkudG9CZSh0cnVlKTtcbiAgLy8g7J287Iuc7KSR7KeA65CcIOustuydjOydmCDsnqzsi5zsnpHrj4Qg6rCZ7J2AICfsspjsnYzrtoDthLAnIOygiOywqOulvCDrlLDrpbjri6QuXG4gIGF3YWl0IGZyZXNoVXBsb2FkKHBhZ2UsZGlyKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNzdGFydCcpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJhdGNoPy5zdGF0ZT09PSdydW5uaW5nJyYmIXN0YXRlLmJ1c3kpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNnZW5lcmF0aW9uLWNvbnRyb2wnKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5zdGF0ZS5iYXRjaD8uc3RhdGU9PT0nc3RvcHBlZCcmJiFzdGF0ZS5idXN5KTtcbiAgY29uc3QgcmVzdGFydHM9W107YXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL2JhdGNoZXMvKi9yZXN0YXJ0JyxyPT57cmVzdGFydHMucHVzaChyLnJlcXVlc3QoKS5wb3N0RGF0YSgpKTtyZXR1cm4gcmVzdGFydHMubGVuZ3RoPT09MT9yLmZ1bGZpbGwoe3N0YXR1czo0MDksanNvbjp7ZGV0YWlsOifsspjsnYzrtoDthLAg64uk7IucIOy2lOuhoO2VtOyVvCDtlanri4jri6QuJ319KTpyLmNvbnRpbnVlKCk7fSk7XG4gIHBhZ2UuX19hbnN3ZXI9ZmFsc2U7YXdhaXQgcGFnZS5sb2NhdG9yKCcjc3RhcnQnKS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+yymOydjOu2gO2EsCDri6Tsi5wnKTtleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhdGUuYmF0Y2guc3RhdGUpKS50b0JlKCdzdG9wcGVkJyk7XG4gIHJlc3RhcnRzLmxlbmd0aD0wO3BhZ2UuX19hbnN3ZXI9dHJ1ZTthd2FpdCBwYWdlLmxvY2F0b3IoJyNzdGFydCcpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJhdGNoPy5zdGF0ZT09PSdydW5uaW5nJyYmIXN0YXRlLmJ1c3kpO2V4cGVjdChKU09OLnBhcnNlKHJlc3RhcnRzWzFdKSkudG9FcXVhbCh7YWxsb3dfZnJvbV9iZWdpbm5pbmc6dHJ1ZX0pO2F3YWl0IHRvYXN0KHBhZ2UsJ+yekOuniSDsg53shLHsnYQg7J6s6rCc7ZaI7Iq164uI64ukJyk7XG4gIGF3YWl0IHBhZ2UudW5yb3V0ZSgnKiovYXBpL2JhdGNoZXMvKi9yZXN0YXJ0Jyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZ2VuZXJhdGlvbi1jb250cm9sJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuYmF0Y2g/LnN0YXRlPT09J3N0b3BwZWQnJiYhc3RhdGUuYnVzeSk7XG4gIC8vIOy0iOq4sO2ZlDog6rOE7ZqNIOyLpO2MqCwg6rOE7ZqNIOy3qOyGjCwg67aI7JmE7KCEIOy0iOq4sO2ZlCwg6re464uk7J2MIO2ZlOuptOydhCDruYTsmrDripQg7JmE66OM65CcIOy0iOq4sO2ZlC5cbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL2JhdGNoZXMvKi9yZXNldC1wbGFuJyxyPT5yLmZ1bGZpbGwoe3N0YXR1czo1MDAsanNvbjp7ZGV0YWlsOiftlanshLEg6rOE7ZqNIOyLpO2MqCd9fSkse3RpbWVzOjF9KTthd2FpdCBwYWdlLmxvY2F0b3IoJyNnZW5lcmF0aW9uLWNvbnRyb2wnKS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+2VqeyEsSDqs4Ttmo0g7Iuk7YyoJyk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9iYXRjaGVzLyovcmVzZXQtcGxhbicscj0+ci5mdWxmaWxsKHtqc29uOnt3YXJuaW5nOiftlanshLEg7LSI6riw7ZmUIOqyveqzoCcsbmFtZXM6WydhLm1wNCcsJ2IubXA0J10scGxhbl9rZXk6J2sxJ319KSk7XG4gIGxldCByZXNldHM9MDthd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvYmF0Y2hlcy8qL3Jlc2V0JyxyPT57cmVzZXRzKys7cmV0dXJuIHIuZnVsZmlsbCh7anNvbjpyZXNldHM9PT0xP3tyZXNldF9jb21wbGV0ZTpmYWxzZX06e3Jlc2V0X2NvbXBsZXRlOnRydWV9fSk7fSk7XG4gIHBhZ2UuX19hbnN3ZXI9ZmFsc2U7Y29uZmlybWF0aW9ucy5sZW5ndGg9MDthd2FpdCBwYWdlLmxvY2F0b3IoJyNnZW5lcmF0aW9uLWNvbnRyb2wnKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT4hc3RhdGUuYnVzeSk7ZXhwZWN0KGNvbmZpcm1hdGlvbnNbMF0pLnRvQ29udGFpbign7ZWp7ISxIOy0iOq4sO2ZlCDqsr3qs6BcXG5cXG7rjIDsg4Eg7JiB7IOBOlxcbmEubXA0XFxuYi5tcDQnKTtleHBlY3QocmVzZXRzKS50b0JlKDApO1xuICBwYWdlLl9fYW5zd2VyPXRydWU7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZ2VuZXJhdGlvbi1jb250cm9sJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+IXN0YXRlLmJ1c3kpO2V4cGVjdChyZXNldHMpLnRvQmUoMSk7ZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLmJhdGNoPy5zdGF0ZSkpLnRvQmUoJ3N0b3BwZWQnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZ2VuZXJhdGlvbi1jb250cm9sJykuY2xpY2soKTthd2FpdCB0b2FzdChwYWdlLCfstIjquLDtmZTqsIAg7JmE66OM65CQ7Iq164uI64ukJyk7ZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLmJhdGNoKSkudG9CZU51bGwoKTtcbiAgLy8gcmVzZXRfZmFpbGVkwrdyZXNldHRpbmcg7ZGc7Iuc7JmAIOy0iOq4sO2ZlCDquLDriqXsnbQg7JeG64qUIOqyveyasC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJhdGNoPXtpZDoneCcsc3RhdGU6J3Jlc2V0X2ZhaWxlZCcsam9iczpbXX07dXBkYXRlQ29udHJvbHMoKTt9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3RhcnQtcmVhc29uJykpLnRvQ29udGFpblRleHQoJ+y0iOq4sO2ZlOqwgCDsmYTro4zrkJjsp4Ag7JWK7JWY7Iq164uI64ukJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2dlbmVyYXRpb24tY29udHJvbC1sYWJlbCcpKS50b0hhdmVUZXh0KCfsnpHsl4Ug7LSI6riw7ZmUJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3N0YXJ0JykpLnRvQmVEaXNhYmxlZCgpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57c3RhdGUuY29uZmlnLmNhcGFiaWxpdGllcy5iYXRjaF9yZXNldD0wO3VwZGF0ZUNvbnRyb2xzKCk7fSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2dlbmVyYXRpb24tY29udHJvbCcpKS50b0JlRGlzYWJsZWQoKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJhdGNoLnN0YXRlPSdyZXNldHRpbmcnO3VwZGF0ZUNvbnRyb2xzKCk7fSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3N0YXJ0LWxhYmVsJykpLnRvSGF2ZVRleHQoJ+yekeyXhSDstIjquLDtmZQg7KSRJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2dlbmVyYXRpb24tY29udHJvbC1sYWJlbCcpKS50b0hhdmVUZXh0KCfstIjquLDtmZQg7KSRJyk7XG4gIC8vIOyekeyXhSDsiqTroIjrk5wg7Jik66WYwrfsoIDsnqXshowg7Jik66WY64qUIOqwgeyekOydmCDsnbTsnKDroZwg7Iuc7J6R7J2EIOunieuKlOuLpC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJhdGNoPXtpZDoneCcsc3RhdGU6J3N0b3BwZWQnLGpvYnM6W3tpZDonaid9XSxzdG9yYWdlX2Vycm9yOiftlanshLEg7KCA7J6l7IaMIOyYpOulmCd9O3VwZGF0ZUNvbnRyb2xzKCk7fSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3N0YXJ0LXJlYXNvbicpKS50b0hhdmVUZXh0KCftlanshLEg7KCA7J6l7IaMIOyYpOulmCcpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNzdGFydCcpKS50b0JlRGlzYWJsZWQoKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJhdGNoPXtpZDoneCcsc3RhdGU6J2RyYWZ0Jyxqb2JzOlt7aWQ6J2onfV0sd29ya2VyOnthY2NlcHRpbmc6ZmFsc2V9fTt1cGRhdGVDb250cm9scygpO30pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNzdGFydC1yZWFzb24nKSkudG9Db250YWluVGV4dCgn7J6R7JeFIOyKpOugiOuTnOqwgCDspJHri6gnKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJhdGNoLndvcmtlcj17YWNjZXB0aW5nOmZhbHNlLGVycm9yOiftlanshLEg7JuM7LukIOyYpOulmCd9O3VwZGF0ZUNvbnRyb2xzKCk7fSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3N0YXJ0LXJlYXNvbicpKS50b0hhdmVUZXh0KCftlanshLEg7JuM7LukIOyYpOulmCcpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57c3RhdGUuYmF0Y2g9e2lkOid4JyxzdGF0ZTonc3RvcF9yZXF1ZXN0ZWQnLGpvYnM6W10sc3RvcF9ub3RpY2U6J+2VqeyEsSDsoJXsp4Ag7JWI64K0J307dXBkYXRlQ29udHJvbHMoKTt9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3RhcnQtcmVhc29uJykpLnRvSGF2ZVRleHQoJ+2VqeyEsSDsoJXsp4Ag7JWI64K0Jyk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzdGF0ZS5iYXRjaD17aWQ6J3gnLHN0YXRlOidjb21wbGV0ZWQnLGpvYnM6W3tpZDonaid9XX07dXBkYXRlQ29udHJvbHMoKTt9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3RhcnQtcmVhc29uJykpLnRvQ29udGFpblRleHQoJ+yDiCDsnpHsl4XsnYQg66eM65Ok7Ja0Jyk7XG4gIC8vIOyerOyLnOyekcK37KCV7KeAIOydkeuLteydhCDquLDri6TrpqzripQg64+Z7JWIIOustuydjOydtCDrsJTrgIzrqbQg7IOIIOyEoO2DneydhCDrja7slrTsk7Dsp4Ag7JWK64qU64ukLlxuICBhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9PntzdGF0ZS5iYXRjaD17aWQ6J29sZCcsc3RhdGU6J3N0b3BwZWQnLGpvYnM6W119O2NvbnN0IGY9d2luZG93LmZldGNoO3dpbmRvdy5mZXRjaD1hc3luYygpPT57c3RhdGUuYmF0Y2g9e2lkOiduZXcnLHN0YXRlOidkcmFmdCcsam9iczpbXX07cmV0dXJuIG5ldyBSZXNwb25zZShKU09OLnN0cmluZ2lmeSh7aWQ6J29sZCcsc3RhdGU6J3J1bm5pbmcnLGpvYnM6W119KSx7c3RhdHVzOjIwMH0pO307YXdhaXQgcmVzdGFydEdlbmVyYXRpb24oKTt3aW5kb3cuZmV0Y2g9Zjt9KTtcbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLmJhdGNoLmlkKSkudG9CZSgnbmV3Jyk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoYXN5bmMoKT0+e3N0YXRlLmJhdGNoPXtpZDonb2xkJyxzdGF0ZToncnVubmluZycsam9iczpbXX07Y29uc3QgZj13aW5kb3cuZmV0Y2g7d2luZG93LmZldGNoPWFzeW5jKCk9PntzdGF0ZS5iYXRjaD17aWQ6J25ldycsc3RhdGU6J2RyYWZ0Jyxqb2JzOltdfTtyZXR1cm4gbmV3IFJlc3BvbnNlKEpTT04uc3RyaW5naWZ5KHtpZDonb2xkJyxzdGF0ZTonc3RvcHBlZCcsam9iczpbXX0pLHtzdGF0dXM6MjAwfSk7fTthd2FpdCBjb250cm9sR2VuZXJhdGlvbigpO3dpbmRvdy5mZXRjaD1mO30pO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhdGUuYmF0Y2guaWQpKS50b0JlKCduZXcnKTtcbiAgZXhwZWN0KGVycm9ycykudG9FcXVhbChbXSk7XG4gfWZpbmFsbHl7YXdhaXQgY29udGV4dC5jbG9zZSgpO31cbn0pO1xuXG50ZXN0KGByZXZpZXcgcmVuZGVyaW5nOiBlbXB0eSBzdGF0ZXMsIHdhcm5pbmdzLCBsZWFkaW5nIHNwYWNlcywgcmVjb2duaXRpb24gYW5kIGxhcmdlIGNvbXBhcmlzb25zICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBjb25zdCB7cGFnZSxlcnJvcnMsY29udGV4dH09YXdhaXQgb3BlbigncmV2aWV3Jyx0aGVtZSk7XG4gdHJ5e1xuICBjb25zdCBiaWc9KGMsbik9PmMucmVwZWF0KG4pO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zL3Jldmlldy1iL3N1YnRpdGxlcycsYXN5bmMgcj0+e2lmKHIucmVxdWVzdCgpLm1ldGhvZCgpIT09J0dFVCcpcmV0dXJuIHIuY29udGludWUoKTtjb25zdCByZXM9YXdhaXQgci5mZXRjaCgpLGRhdGE9YXdhaXQgcmVzLmpzb24oKTtcbiAgIGRhdGEuc2VnbWVudHM9ZGF0YS5zZWdtZW50cy5zbGljZSgwLDQpO2RhdGEuc2VnbWVudHNbMF0uc2F2ZWRfdGV4dD0nICDrk6Tsl6zsk7Qg7LKrIOykhFxcbiAgIOuTpOyXrOyTtCDrkZjsp7gg7KSEJztkYXRhLnNlZ21lbnRzWzFdLnNhdmVkX3RleHQ9J+q5qOynhCDrrLjsnpAg77+9IO2PrO2VqCc7ZGF0YS5zZWdtZW50c1syXS5zYXZlZF90ZXh0PSfQn9GA0LjQstC10YIg7Zi87ZWpJztcbiAgIGRhdGEuc2VnbWVudHNbM10ub3JpZ2luYWxfdGV4dD1iaWcoJ+qwgCcsNjAwKTtkYXRhLnNlZ21lbnRzWzNdLnNhdmVkX3RleHQ9YmlnKCfrgpgnLDYwMCk7XG4gICBkYXRhLnJlY29nbml0aW9uX29yaWdpbmFsPVt7c3RhcnQ6Mi41LGVuZDo1LHRleHQ6J+ybkOuzuCDvv70nfSx7c3RhcnQ6MTAwLGVuZDoxMDEsdGV4dDon0J/RgNC40LLQtdGCJ31dO1xuICAgZGF0YS5zZWdtZW50YXRpb25fcXVhbGl0eT17bmVlZHNfcmV2aWV3OnRydWUsZnJhZ21lbnRlZF9jdWVzOjMsc2hvcnRfdW5kZXJfMXM6MSxsb25nX292ZXJfOHM6Mixsb25nX292ZXJfNDhjaGFyczo0LGhpZ2hfcmVhZGluZ19zcGVlZDo1fTtcbiAgIGRhdGEuam9iLmludGVydmFsX3NlY29uZHM9NTtkYXRhLmpvYi5zZWdtZW50YXRpb25fbW9kZT0ndGltZSc7cmV0dXJuIHIuZnVsZmlsbCh7anNvbjpkYXRhfSk7fSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI25leHQnKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5zdGF0ZS5zZWxlY3RlZD09PSdyZXZpZXctYicmJnN0YXRlLnJlc3VsdD8uc2VnbWVudHMubGVuZ3RoPT09NCYmIXN0YXRlLmxvYWRpbmcpO1xuICBhd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc2VnbWVudC1jb3VudCcpKS50b0hhdmVUZXh0KCc06rCcIOq1rOqwhCDCtyDrtoTtlaAg6rKA7YagIO2VhOyalCcpO2V4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNzZWdtZW50LWNvdW50JykuZ2V0QXR0cmlidXRlKCd0aXRsZScpKS50b0NvbnRhaW4oJ+q4tCDqtazqsIQgNOqwnCcpO1xuICAvLyDslZ4g6rO167Cx7J2AIOydveq4sCDrs7TquLDsl5DshJzrp4wg7Iio6riw6rOgIERPTSDquIDsnpDsl5DripQg64Ko6ri064ukLlxuICBleHBlY3QoYXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudC10ZXh0JykuZmlyc3QoKS5ldmFsdWF0ZShlPT5bZS50ZXh0Q29udGVudCxlLnF1ZXJ5U2VsZWN0b3JBbGwoJy5yZXZpZXctbGVhZGluZy1zcGFjZVtoaWRkZW5dJykubGVuZ3RoXSkpLnRvRXF1YWwoWycgIOuTpOyXrOyTtCDssqsg7KSEXFxuICAg65Ok7Jes7JO0IOuRmOynuCDspIQnLDJdKTtcbiAgY29uc3Qgd2FybmluZ3M9cGFnZS5sb2NhdG9yKCcuc2VnbWVudC13YXJuaW5nJyk7YXdhaXQgZXhwZWN0KHdhcm5pbmdzKS50b0hhdmVDb3VudCgyKTtcbiAgZXhwZWN0KGF3YWl0IHdhcm5pbmdzLm50aCgwKS5nZXRBdHRyaWJ1dGUoJ3RpdGxlJykpLnRvQ29udGFpbign6rK57LmY64qUIOyduOyLnSDsm5Drs7jsl5Drj4Qg6rCZ7J2AIOyiheulmCcpO2V4cGVjdChhd2FpdCB3YXJuaW5ncy5udGgoMSkuZ2V0QXR0cmlidXRlKCd0aXRsZScpKS50b0NvbnRhaW4oJ+u5hOq1kO2VtOyjvOyEuOyalCcpO1xuICAvLyDqtazqsIQg6rCE6rKpIOuqqOuTnOydmCDruYTqtZAg6riw7KSALCDtgbAg7IiY7KCV7J2AIOyghOyytCDqtazqsIQg7ZGc7Iuc66GcIOuMgOyytCwgbW92ZURpZmYg64qUIOyWkeyqveycvOuhnCDrj4zslYTqsITri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2NvbXBhcmUnKS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNkaWZmLWJhc2lzJykpLnRvQ29udGFpblRleHQoJzXstIgg66qp7ZGc66GcIOyerOq1rOyEse2VnCBBSSDsm5Drs7gnKTtcbiAgZXhwZWN0KGF3YWl0IHBhZ2UubG9jYXRvcignLmRpZmYtcm93LmNoYW5nZWQnKS5jb3VudCgpKS50b0JlR3JlYXRlclRoYW4oMCk7ZXhwZWN0KGF3YWl0IHBhZ2UubG9jYXRvcignLmRpZmYtcm93JykubnRoKDMpLmxvY2F0b3IoJ2RlbCcpLmZpcnN0KCkudGV4dENvbnRlbnQoKSkudG9CZShiaWcoJ+qwgCcsNjAwKSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2RpZmYtcHJldicpLmNsaWNrKCk7Y29uc3QgbGFzdD1hd2FpdCBwYWdlLmxvY2F0b3IoJy5kaWZmLXJvdy50YXJnZXQnKS5nZXRBdHRyaWJ1dGUoJ2RhdGEtc2VnbWVudCcpO2F3YWl0IHBhZ2UubG9jYXRvcignI2RpZmYtbmV4dCcpLmNsaWNrKCk7ZXhwZWN0KGF3YWl0IHBhZ2UubG9jYXRvcignLmRpZmYtcm93LnRhcmdldCcpLmdldEF0dHJpYnV0ZSgnZGF0YS1zZWdtZW50JykpLm5vdC50b0JlKGxhc3QpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyN2aWV3LXJlY29nbml0aW9uJykuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcmVjb2duaXRpb24tYm9keSAuc2VnbWVudCcpKS50b0hhdmVDb3VudCgyKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjbG9zZS1yZWNvZ25pdGlvbicpLmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjY2xvc2UtY29tcGFyZScpLmNsaWNrKCk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57Y29uc3Qgcz1zdGF0ZS5yZXN1bHQuam9iO3MuaW50ZXJ2YWxfc2Vjb25kcz1udWxsO3Muc2VnbWVudGF0aW9uX21vZGU9J3NlbnRlbmNlJztzaG93Q29tcGFyZSgpO2NvbnN0IGE9ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI2RpZmYtYmFzaXMnKS50ZXh0Q29udGVudDtkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjY29tcGFyZS1kaWFsb2cnKS5jbG9zZSgpO3Muc2VnbWVudGF0aW9uX21vZGU9J2F1dG8nO3Muc2VnbWVudGF0aW9uX3RpbWluZz0ncmVmbG93JztzaG93Q29tcGFyZSgpO2NvbnN0IGI9ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI2RpZmYtYmFzaXMnKS50ZXh0Q29udGVudDtkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjY29tcGFyZS1kaWFsb2cnKS5jbG9zZSgpO3JldHVybiBbYSxiXTt9KSkudG9FcXVhbChbJ+usuOyepSDsmrDshKAgKOydtOyghCnroZwg7J6s6rWs7ISx7ZWcIEFJIOybkOuzuCDihpQg66eI7KeA66eJIOyggOyepeuzuCDCtyBBSSDsnbjsi50g7JuQ67O47J2AIOuzhOuPhCDrs7TsobQnLCfsnpDrj5nroZwg7J6s6rWs7ISx7ZWcIEFJIOybkOuzuCDihpQg66eI7KeA66eJIOyggOyepeuzuCDCtyBBSSDsnbjsi50g7JuQ67O47J2AIOuzhOuPhCDrs7TsobQnXSk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5tb3ZlRGlmZigxKSkpLnRvQmVVbmRlZmluZWQoKTtcbiAgLy8gaW5saW5lRGlmZiDrj5nsnbwg7J6F66Cl6rO8IOu2gOu2hCDsiJjsoJXsnYAg67CU64CM7KeAIOyViuydgCDslZ7rkqTrpbwg7Jyg7KeA7ZWc64ukLlxuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+W2lubGluZURpZmYoJ+qwmeydjCcsJ+qwmeydjCcpLGlubGluZURpZmYoJ+yVnmFiY+uSpCcsJ+yVnmF4Y+uSpCcpLGlubGluZURpZmYoJycsJ+y2lOqwgCcpXSkpLnRvRXF1YWwoW1tbe3RleHQ6J+qwmeydjCcsY2hhbmdlZDpmYWxzZX1dLFt7dGV4dDon6rCZ7J2MJyxjaGFuZ2VkOmZhbHNlfV1dLFtbe3RleHQ6J+yVnmEnLGNoYW5nZWQ6ZmFsc2V9LHt0ZXh0OidiJyxjaGFuZ2VkOnRydWV9LHt0ZXh0Oidj65KkJyxjaGFuZ2VkOmZhbHNlfV0sW3t0ZXh0OifslZ5hJyxjaGFuZ2VkOmZhbHNlfSx7dGV4dDoneCcsY2hhbmdlZDp0cnVlfSx7dGV4dDonY+uSpCcsY2hhbmdlZDpmYWxzZX1dXSxbW10sW3t0ZXh0OifstpTqsIAnLGNoYW5nZWQ6dHJ1ZX1dXV0pO1xuICAvLyDruYgg6rKw6rO8OiDqtazqsIQgMOqwnOuhnCDsmYTro4wsIOq3uOuLpOydjCDruYgg7J247IudIOqysOqzvOyZgCDruYgg67mE6rWQLlxuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57c3RhdGUucmVzdWx0LnNlZ21lbnRzPVtdO3N0YXRlLnJlc3VsdC5yZWNvZ25pdGlvbl9vcmlnaW5hbD1bXTtyZW5kZXJSZXN1bHQoKTt9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcuZW1wdHktc3RhdGUgaDMnKSkudG9IYXZlVGV4dCgn7J247Iud65CcIOyekOunieydtCDsl4bsirXri4jri6QnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjY29tcGFyZScpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLmRpZmYtZW1wdHknKSkudG9IYXZlVGV4dCgn7J247Iud65CcIOyekOuniSDqtazqsITsnbQg7JeG7Iq164uI64ukLicpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNkaWZmLW5leHQnKSkudG9CZURpc2FibGVkKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjdmlldy1yZWNvZ25pdGlvbicpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3JlY29nbml0aW9uLWJvZHkgLmRpZmYtZW1wdHknKSkudG9CZVZpc2libGUoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjbG9zZS1yZWNvZ25pdGlvbicpLmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjY2xvc2UtY29tcGFyZScpLmNsaWNrKCk7XG4gIC8vIOyekeyXhSDsg4Htg5zsl5Ag65Sw6528IOu5iCDtmZTrqbQg66y46rWs6rCAIOuwlOuAjOqzoCwg7LKY66asIOykkeydtOuptCDrp4jsiqTsvZTtirjrpbwg67O07J2464ukLlxuICBmb3IoY29uc3QgW2pvYix0aXRsZV0gb2YgW1t7c3RhdGU6J2ZhaWxlZCcsZXJyb3I6J+2VqeyEsSDsi6TtjKgg7IKs7JygJ30sJ+yYgeyDgSDsspjrpqzsl5Ag7Iuk7Yyo7ZaI7Iq164uI64ukJ10sW3tzdGF0ZToncHJvY2Vzc2luZyd9LCfrsKnsmrjsnbTqsIAg7JiB7IOB7J2EIOuztOuptOyEnCDsnpDrp4nsnYQg66eM65Oc64qUIOykkeydtOyXkOyalCddLFt7c3RhdGU6J3F1ZXVlZCd9LCfsnpDrp4kg7IOd7ISxIOuMgOq4sCDspJEnXSxbe3N0YXRlOidzdG9wX3JlcXVlc3RlZCd9LCfsnbzsi5zspJHsp4Ag7LKY66asIOykkeyeheuLiOuLpCddLFt7c3RhdGU6J3N0b3BwZWQnfSwn7J6Q66eJIOyDneyEseydhCDsnbzsi5zspJHsp4DtlojsirXri4jri6QnXV0pe1xuICAgYXdhaXQgcGFnZS5ldmFsdWF0ZShqPT57T2JqZWN0LmFzc2lnbihzdGF0ZS5iYXRjaC5qb2JzWzFdLGopO3N0YXRlLmJhdGNoLnN0b3Bfbm90aWNlPXN0YXRlLmJhdGNoLnJlc3RhcnRfbm90aWNlPXVuZGVmaW5lZDtyZW5kZXJSZXN1bHQoKTt9LGpvYik7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLmVtcHR5LXN0YXRlIGgzJykpLnRvSGF2ZVRleHQodGl0bGUpO1xuICB9XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5lbXB0eS1zdGF0ZSBwJykpLnRvQ29udGFpblRleHQoJ+uniOyngOuniSDtmZXsoJUg7LK07YGs7Y+s7J247Yq4Jyk7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJhdGNoLmpvYnNbMV0uc3RhdGU9J3Byb2Nlc3NpbmcnO3JlbmRlclJlc3VsdCgpO30pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5wcm9jZXNzaW5nLW1hc2NvdCcpKS50b0JlVmlzaWJsZSgpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57c3RhdGUuYmF0Y2guam9ic1sxXS5zdGF0ZT0nZmFpbGVkJztzdGF0ZS5iYXRjaC5qb2JzWzFdLmVycm9yPScnO3JlbmRlclF1ZXVlKCk7fSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3F1ZXVlIC5xdWV1ZS1yb3cnKS5udGgoMSkubG9jYXRvcignLnJldHJ5JykpLnRvQmVWaXNpYmxlKCk7XG4gIC8vIHByb2Nlc3NpbmdUaW1lTGFiZWwg6rK96rOE6rCSKHRlc3RzL3Rlc3RfZnJvbnRlbmRfdmFsdWVzLmNqcyDsmqnsnLzroZwg64Ko7J2AIO2VqOyImC4g7KeA6riIIO2ZlOuptOydgCDqt7jrpqzsp4Ag7JWK64qU64ukKS5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pltwcm9jZXNzaW5nVGltZUxhYmVsKHtzdGF0ZTonZmFpbGVkJ30pLHByb2Nlc3NpbmdUaW1lTGFiZWwoe3N0YXRlOidjb21wbGV0ZWQnLHN0YXJ0ZWQ6MTAsZmluaXNoZWQ6NX0pLHByb2Nlc3NpbmdUaW1lTGFiZWwoe3N0YXRlOidjb21wbGV0ZWQnLHN0YXJ0ZWQ6MCxmaW5pc2hlZDoxMjUuOX0pXSkpLnRvRXF1YWwoWyfigJQnLCfigJQnLCcwMuu2hCAwNey0iCddKTtcbiAgLy8g7ISg7YOdIOyXhuydjDog7J6Q66as7ZGc7IucIOygnOuqqeqzvCDqsJzsiJguXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzdGF0ZS5zZWxlY3RlZD1udWxsO3N0YXRlLnJlc3VsdD1udWxsO3JlbmRlclJlc3VsdCgpO30pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNmaWxlLW5hbWUnKSkudG9IYXZlVGV4dCgn7ISg7YOd65CcIOyYgeyDgSDsl4bsnYwnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjZmlsZS1wb3NpdGlvbicpKS50b0hhdmVUZXh0KCcwIC8gMCcpO1xuICBleHBlY3QoZXJyb3JzKS50b0VxdWFsKFtdKTtcbiB9ZmluYWxseXthd2FpdCBjb250ZXh0LmNsb3NlKCk7fVxufSk7XG5cbnRlc3QoYE1QNCByZW5kZXIgcG9sbGluZywgc3RvcmVkIHJlbmRlciByZWNvdmVyeSBhbmQgcmVuZGVyIGxhYmVscyAoJHt0aGVtZX0pYCxhc3luYygpPT57XG4gbGV0IHJlbmRlclN0YXRlPVsncXVldWVkJywncmVuZGVyaW5nJywnY29tcGxldGVkJ10scG9sbHM9MDtcbiBjb25zdCBzZXR1cD1hc3luYyBwYWdlPT57XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9jb25maWcnLGFzeW5jIHI9Pntjb25zdCByZXM9YXdhaXQgci5mZXRjaCgpLGM9YXdhaXQgcmVzLmpzb24oKTtjLmZmbXBlZz17YXZhaWxhYmxlOnRydWUscmVhc29uOicnfTtyZXR1cm4gci5mdWxmaWxsKHtyZXNwb25zZTpyZXMsanNvbjpjfSk7fSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9yZW5kZXInLHI9PnIuZnVsZmlsbCh7anNvbjp7aWQ6J3JlbmRlci0xJyxzdGF0ZToncXVldWVkJyxyZXZpc2lvbjoxfX0pKTtcbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3JlbmRlcnMvcmVuZGVyLTEnLHI9Pntjb25zdCBzPXJlbmRlclN0YXRlW01hdGgubWluKHBvbGxzKysscmVuZGVyU3RhdGUubGVuZ3RoLTEpXTtyZXR1cm4gcz09PSdnb25lJz9yLmZ1bGZpbGwoe3N0YXR1czo0MDQsanNvbjp7ZGV0YWlsOifroIzrjZQg7J6R7JeF7J2EIOywvuydhCDsiJgg7JeG7Iq164uI64ukLid9fSk6ci5mdWxmaWxsKHtqc29uOntpZDoncmVuZGVyLTEnLHN0YXRlOnMscmV2aXNpb246MSxlcnJvcjpzPT09J2ZhaWxlZCc/J+2VqeyEsSDroIzrjZQg7Iuk7YyoJzpudWxsfX0pO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvcmVuZGVycy9yZW5kZXItMS9kb3dubG9hZCcscj0+ci5mdWxmaWxsKHtzdGF0dXM6MjAwLGNvbnRlbnRUeXBlOid2aWRlby9tcDQnLGhlYWRlcnM6eydDb250ZW50LURpc3Bvc2l0aW9uJzonYXR0YWNobWVudDsgZmlsZW5hbWU9XCJ4Lm1wNFwiJ30sYm9keTonbXA0J30pKTtcbiB9O1xuIGNvbnN0IHtwYWdlLGVycm9ycyxjb250ZXh0fT1hd2FpdCBvcGVuKCdyZXZpZXcnLHRoZW1lLHtzZXR1cCxzdG9yYWdlOnsnc3VidGl0bGUtcmVuZGVyJzone25vdCBqc29uJ319KTtcbiB0cnl7XG4gIC8vIOq5qOynhCDroIzrjZQg7KCA7J6lIOq4sOuhneydgCDsi5zsnpEg7IucIOuyhOumsOuLpC5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PltzdGF0ZS5yZW5kZXIsQmFuZ3VsU3RvcmFnZS5nZXRJdGVtKCdzdWJ0aXRsZS1yZW5kZXInKV0pKS50b0VxdWFsKFtudWxsLG51bGxdKTtcbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2ZmbXBlZy1oZWxwJykpLnRvSGF2ZVRleHQoJ+uniOyngOuniSDsoIDsnqXrs7jsnYQg7JiB7IOB7JeQIOyCveyehe2VqeuLiOuLpC4nKTtcbiAgLy8g7Y647KeRIOykkeyXkOuKlCDroIzrjZTrpbwg66eJ64qU64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5yZW5kZXJNcDQoKSk7YXdhaXQgdG9hc3QocGFnZSwn7Y647KeR7J2EIOyggOyepe2VmOqxsOuCmCDst6jshoztlZwg7ZuEJyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjY2FuY2VsJykuY2xpY2soKTtcbiAgY29uc3QgZG93bmxvYWQ9cGFnZS53YWl0Rm9yRXZlbnQoJ2Rvd25sb2FkJyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZG93bmxvYWQtdG9nZ2xlJykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNkb3dubG9hZC1tcDQnKS5jbGljaygpO1xuICBhd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcmVuZGVyLXN0YXRlJykpLnRvSGF2ZVRleHQoL01QNCAo7IOd7ISxIOuMgOq4sHzroIzrjZTrp4Eg7KSRfOyDge2DnCDtmZXsnbgg7KSRKS8pO2F3YWl0IGRvd25sb2FkO2F3YWl0IHRvYXN0KHBhZ2UsJ01QNOulvCDri6TsmrTroZzrk5ztlanri4jri6QnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcmVuZGVyLXN0YXRlJykpLnRvSGF2ZVRleHQoJ01QNCDspIDruYQg7JmE66OMIMK3IOuniOyngOuniSDsoIDsnqXrs7gnKTtcbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PkJhbmd1bFN0b3JhZ2UuZ2V0SXRlbSgnc3VidGl0bGUtcmVuZGVyJykpKS50b0JlTnVsbCgpO1xuICAvLyDsi6TtjKjsmYAg7IKs65287KeEIOugjOuNlC5cbiAgcmVuZGVyU3RhdGU9WydmYWlsZWQnXTtwb2xscz0wO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnJlbmRlck1wNCgpKTthd2FpdCB0b2FzdChwYWdlLCftlanshLEg66CM642UIOyLpO2MqCcpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNyZW5kZXItc3RhdGUnKSkudG9IYXZlVGV4dCgnTVA0IOyDneyEsSDsi6TtjKgnKTtcbiAgcmVuZGVyU3RhdGU9Wydnb25lJ107cG9sbHM9MDthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5yZW5kZXJNcDQoKSk7YXdhaXQgdG9hc3QocGFnZSwn7LC+7J2EIOyImCDsl4bsirXri4jri6QnKTtleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhdGUucmVuZGVyKSkudG9CZU51bGwoKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcmVuZGVyLXN0YXRlJykpLnRvSGF2ZVRleHQoJycpO1xuICAvLyDsmpTssq0g7Iuk7Yyo66m0IOuMgOq4sCDspJEg66CM642U6rCAIOuCqOyngCDslYrripTri6QuXG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9yZW5kZXInLHI9PnIuZnVsZmlsbCh7c3RhdHVzOjUwMyxqc29uOntkZXRhaWw6J+2VqeyEsSBGRm1wZWcg7JeG7J2MJ319KSx7dGltZXM6MX0pO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnJlbmRlck1wNCgpKTthd2FpdCB0b2FzdChwYWdlLCftlanshLEgRkZtcGVnIOyXhuydjCcpO1xuICAvLyDri6Trpbgg7JiB7IOB7J2YIOugjOuNlCDtkZzsi5zsmYAg7JWMIOyImCDsl4bripQg64yA6riwIOyDge2DnCDtkZzsi5wuXG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57Y29uc3Qgb3V0PVtdO3N0YXRlLnJlbmRlcj17am9iOidvdGhlcicscGVuZGluZzp0cnVlfTt1cGRhdGVSZW5kZXJMYWJlbCgpO291dC5wdXNoKCQoJ3JlbmRlci1zdGF0ZScpLnRleHRDb250ZW50KTtzdGF0ZS5yZW5kZXIucGVuZGluZz1mYWxzZTt1cGRhdGVSZW5kZXJMYWJlbCgpO291dC5wdXNoKCQoJ3JlbmRlci1zdGF0ZScpLnRleHRDb250ZW50KTtzdGF0ZS5yZW5kZXI9e2pvYjpzdGF0ZS5zZWxlY3RlZCxwZW5kaW5nOnRydWV9O3VwZGF0ZVJlbmRlckxhYmVsKCk7b3V0LnB1c2goJCgncmVuZGVyLXN0YXRlJykudGV4dENvbnRlbnQpO3N0YXRlLnJlbmRlcj17am9iOnN0YXRlLnNlbGVjdGVkLHBlbmRpbmc6ZmFsc2Usc3RhdGU6J3gnfTt1cGRhdGVSZW5kZXJMYWJlbCgpO291dC5wdXNoKCQoJ3JlbmRlci1zdGF0ZScpLnRleHRDb250ZW50KTtzdGF0ZS5yZW5kZXI9bnVsbDt1cGRhdGVSZW5kZXJMYWJlbCgpO3JldHVybiBvdXQ7fSkpLnRvRXF1YWwoWyfri6Trpbgg7JiB7IOBIE1QNCDsspjrpqwg7KSRJywnJywnTVA0IOyDge2DnCDtmZXsnbgg7KSRJywnJ10pO1xuICAvLyDsnbTsoIQg7Y6Y7J207KeA7JeQ7IScIOq4sOyWte2VnCDrjIDquLAg7KSRIOugjOuNlOuKlCDsi5zsnpEg7IucIOyDge2DnCDtmZXsnbjsnYQg7J207Ja0IOqwhOuLpC5cbiAgcmVuZGVyU3RhdGU9Wydjb21wbGV0ZWQnXTtwb2xscz0wO2NvbnN0IHJlc3VtZWQ9cGFnZS53YWl0Rm9yRXZlbnQoJ2Rvd25sb2FkJyk7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+QmFuZ3VsU3RvcmFnZS5zZXRJdGVtKCdzdWJ0aXRsZS1yZW5kZXInLEpTT04uc3RyaW5naWZ5KHtpZDoncmVuZGVyLTEnLGpvYjpzdGF0ZS5zZWxlY3RlZCxwZW5kaW5nOnRydWV9KSkpO2F3YWl0IHBhZ2UucmVsb2FkKCk7YXdhaXQgcmVzdW1lZDtcbiAgLy8g7ZqM6reAIEYxMTog6rOE7IaN65CY64qUIOyDge2DnCDtmZXsnbgg7Iuk7Yyo64qUIDHstIjrp4jri6TqsIAg7JWE64uI6528IO2VnCDrsojrp4wg7JWM66as6rOgLCDtmozrs7XtlZjrqbQg64uk7IucIOyVjOumtCDsiJgg7J6I64ukLlxuICByZW5kZXJTdGF0ZT1bJ2Rvd24nXTthd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvcmVuZGVycy9yZW5kZXItMScscj0+ci5mdWxmaWxsKHtzdGF0dXM6NTAwLGpzb246e2RldGFpbDon7ZWp7ISxIOyDge2DnCDsobDtmowg7Iuk7YyoJ319KSk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9PntsZXQgbj0wO2NvbnN0IHQ9d2luZG93LnRvYXN0O3dpbmRvdy50b2FzdD0oLi4uYSk9PntuKys7cmV0dXJuIHQoLi4uYSk7fTtzdGF0ZS5yZW5kZXI9e2lkOidyZW5kZXItMScsam9iOnN0YXRlLnNlbGVjdGVkLHBlbmRpbmc6dHJ1ZX07Zm9yKGxldCBpPTA7aTwzO2krKylhd2FpdCBwb2xsUmVuZGVyKCk7d2luZG93LnRvYXN0PXQ7cmV0dXJuIG47fSkpLnRvQmUoMSk7XG4gIGF3YWl0IHBhZ2UudW5yb3V0ZSgnKiovYXBpL3JlbmRlcnMvcmVuZGVyLTEnKTthd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvcmVuZGVycy9yZW5kZXItMScscj0+ci5mdWxmaWxsKHtqc29uOntpZDoncmVuZGVyLTEnLHN0YXRlOidyZW5kZXJpbmcnLHJldmlzaW9uOjF9fSkpO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZShhc3luYygpPT57YXdhaXQgcG9sbFJlbmRlcigpO3JldHVybiByZW5kZXJQb2xsRXJyb3I7fSkpLnRvQmUoJycpO1xuICAvLyDrj5nsi5zsl5Ag67aA66W4IHBvbGxSZW5kZXIg64qUIOynhO2WiSDspJHsnbgg7ZWcIOuyiOycvOuhnCDtlanss5Dsp4Tri6QuXG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9PntzdGF0ZS5yZW5kZXI9e2lkOidyZW5kZXItMScsam9iOnN0YXRlLnNlbGVjdGVkLHBlbmRpbmc6dHJ1ZX07Y29uc3QgYT1wb2xsUmVuZGVyKCksYj1wb2xsUmVuZGVyKCk7YXdhaXQgUHJvbWlzZS5hbGwoW2EsYl0pO3JldHVybiB0cnVlO30pKS50b0JlKHRydWUpO1xuICBleHBlY3QoZXJyb3JzKS50b0VxdWFsKFtdKTtcbiB9ZmluYWxseXthd2FpdCBjb250ZXh0LmNsb3NlKCk7fVxufSk7XG5cbnRlc3QoYGV2ZW50IHN0cmVhbTogcmVtb3RlIHNhdmVzLCBzdGF0ZSBjaGFuZ2VzLCBkZWxldGVkIGhpc3RvcnkgYW5kIHNodXRkb3duICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBjb25zdCB7cGFnZSxlcnJvcnMsY29udGV4dH09YXdhaXQgb3BlbigncmV2aWV3Jyx0aGVtZSk7XG4gdHJ5e1xuICBsZXQgYm9keT0ncmV0cnk6IDYwMDAwMFxcblxcbic7YXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL2JhdGNoZXMvKi9ldmVudHMnLHI9PnIuZnVsZmlsbCh7c3RhdHVzOjIwMCxoZWFkZXJzOnsnY29udGVudC10eXBlJzondGV4dC9ldmVudC1zdHJlYW0nLCdjYWNoZS1jb250cm9sJzonbm8tY2FjaGUnfSxib2R5fSkpO1xuICBjb25zdCBzZW5kPWFzeW5jKHRleHQsd2FpdCk9Pntib2R5PSdyZXRyeTogNjAwMDAwXFxuXFxuJyt0ZXh0O2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PmNvbm5lY3RFdmVudHMoKSk7aWYod2FpdClhd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbih3YWl0KTt9O1xuICBjb25zdCBiYXRjaD1hd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5KU09OLnBhcnNlKEpTT04uc3RyaW5naWZ5KHN0YXRlLmJhdGNoKSkpO2NvbnN0IG1zZz1iPT5gZGF0YTogJHtKU09OLnN0cmluZ2lmeShiKX1cXG5cXG5gO1xuICAvLyDsnb3quLAg7KSRIHJldmlzaW9uIOymneqwgDog7KCA7J6l65CcIOqysOqzvOulvCDri6Tsi5wg67aI65+s7Jio64ukLlxuICBjb25zdCBidW1wZWQ9SlNPTi5wYXJzZShKU09OLnN0cmluZ2lmeShiYXRjaCkpO2J1bXBlZC5qb2JzWzBdLnJldmlzaW9uKz0xO2xldCBsb2Fkcz0wO3BhZ2Uub24oJ3JlcXVlc3QnLHI9PntpZihyLnVybCgpLmVuZHNXaXRoKCcvYXBpL3ZpZGVvcy9yZXZpZXctYS9zdWJ0aXRsZXMnKSYmci5tZXRob2QoKT09PSdHRVQnKWxvYWRzKys7fSk7XG4gIGF3YWl0IHNlbmQobXNnKGJ1bXBlZCksKCk9PnN0YXRlLmJhdGNoLmpvYnNbMF0ucmV2aXNpb24hPT1zdGF0ZS5yZXN1bHQuam9iLnJldmlzaW9uKTthd2FpdCBleHBlY3QucG9sbCgoKT0+bG9hZHMpLnRvQmVHcmVhdGVyVGhhbigwKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+IXN0YXRlLmxvYWRpbmcpO1xuICAvLyDtjrjsp5Eg7KSR7JeQ64qUIOybkOqyqSByZXZpc2lvbiDrp4jri6Qg6rK96rOg66W8IO2VnCDrsojrp4wg67O07J206rOgIOy0iOyViOydhCDsp4Dtgqjri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2VkaXQnKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5maXJzdCgpLmZpbGwoJ+ybkOqyqSDsoIDsnqUg7KSRIOy0iOyViCcpO1xuICBhd2FpdCBzZW5kKG1zZyhidW1wZWQpLG51bGwpO2F3YWl0IHRvYXN0KHBhZ2UsJ+uLpOuluCDtmZTrqbTsl5DshJwg7J6Q66eJ7J20IOyggOyepeuQmOyXiOyKteuLiOuLpCcpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnskKCd0b2FzdCcpLnRleHRDb250ZW50PScnO30pO1xuICBhd2FpdCBzZW5kKG1zZyhidW1wZWQpLG51bGwpO2F3YWl0IHBhZ2Uud2FpdEZvclRpbWVvdXQoNDAwKTtleHBlY3QoYXdhaXQgcGFnZS5sb2NhdG9yKCcjdG9hc3QnKS50ZXh0Q29udGVudCgpKS50b0JlKCcnKTtcbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5maXJzdCgpKS50b0hhdmVWYWx1ZSgn7JuQ6rKpIOyggOyepSDspJEg7LSI7JWIJyk7XG4gIC8vIOustuydjCDsg4Htg5zqsIAg67CU64CM66m0IOq4sOuhnSDshKDtg53quLDrpbwg7IOI66GcIOqzoOy5mOqzoCwg7JibIOustuydjCDrqZTsi5zsp4DripQg66y07Iuc7ZWc64ukLlxuICBsZXQgaGlzdG9yaWVzPTA7cGFnZS5vbigncmVxdWVzdCcscj0+e2lmKHIudXJsKCkuZW5kc1dpdGgoJy9hcGkvYmF0Y2hlcycpJiZyLm1ldGhvZCgpPT09J0dFVCcpaGlzdG9yaWVzKys7fSk7XG4gIGNvbnN0IHJ1bm5pbmc9SlNPTi5wYXJzZShKU09OLnN0cmluZ2lmeShidW1wZWQpKTtydW5uaW5nLnN0YXRlPSdydW5uaW5nJzthd2FpdCBzZW5kKG1zZyhydW5uaW5nKSwoKT0+c3RhdGUuYmF0Y2guc3RhdGU9PT0ncnVubmluZycpO2F3YWl0IGV4cGVjdC5wb2xsKCgpPT5oaXN0b3JpZXMpLnRvQmVHcmVhdGVyVGhhbigwKTtcbiAgLy8g64uk66W4IOqzs+yXkOyEnCDsgq3soJwgKyDsoIDsnqUg7JWIIO2VnCDstIjslYg6IOqyveqzoO2VmOqzoCDstIjslYjsnYQg7KeA7YKo64ukLlxuICBhd2FpdCBzZW5kKCdldmVudDogaGlzdG9yeS1kZWxldGVkXFxuZGF0YToge31cXG5cXG4nLG51bGwpO2F3YWl0IHRvYXN0KHBhZ2UsJ+uLpOuluCDtmZTrqbTsl5DshJwg7J20IOq4sOuhneydhCDtnLTsp4DthrXsnLzroZwnKTtleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhdGUuZWRpdGluZyYmZGlydHkoKSkpLnRvQmUodHJ1ZSk7XG4gIHBhZ2UuX19kaWFsb2c9ZD0+ZC5hY2NlcHQoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjYW5jZWwnKS5jbGljaygpO1xuICAvLyDri6Trpbgg6rOz7JeQ7IScIOyCreygnCArIOy0iOyViCDsl4bsnYw6IO2ZlOuptOydtCDsg4gg66y27J2M7Jy866GcIOy0iOq4sO2ZlOuQnOuLpC5cbiAgYXdhaXQgc2VuZCgnZXZlbnQ6IGhpc3RvcnktZGVsZXRlZFxcbmRhdGE6IHt9XFxuXFxuJywoKT0+c3RhdGUuYmF0Y2g9PT1udWxsJiYhc3RhdGUuYnVzeSk7XG4gIC8vIOuLpOyLnCDsl7Tqs6Ag7KKF66OMIOyVjOumvOydhCDrsJvsnLzrqbQg7J6R7JeFIOqzteqwhOydtCDsnqDquLDqs6Ag7Y+066eB7J20IOupiOy2mOuLpC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjYmF0Y2gtc2VsZWN0Jykuc2VsZWN0T3B0aW9uKHtpbmRleDoxfSk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLnJlc3VsdD8uc2VnbWVudHM/Lmxlbmd0aCYmIXN0YXRlLmJ1c3kpO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvY29uZmlnJyxyPT5yLmFib3J0KCdjb25uZWN0aW9ucmVmdXNlZCcpKTtcbiAgYXdhaXQgc2VuZCgnZXZlbnQ6IHNlcnZlci1zaHV0ZG93blxcbmRhdGE6IHt9XFxuXFxuJywoKT0+U2VydmVyQ29udHJvbC5zdG9wcGluZ1JlcXVlc3RlZCgpKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCdtYWluJykpLnRvSGF2ZUF0dHJpYnV0ZSgnaW5lcnQnLCcnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY29ubmVjdGlvbi10ZXh0JykpLnRvSGF2ZVRleHQoJ+yEnOuyhCDsooXro4zrkKgnLHt0aW1lb3V0OjE1MDAwfSk7XG4gIC8vIOyiheujjCDrkqTsnZgg66mU7Iuc7KeAwrfsl7DqsrAg67OA7ZmU64qUIOustOyLnO2VnOuLpC5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzZXRDb25uZWN0ZWQodHJ1ZSk7cmV0dXJuICQoJ2Nvbm5lY3Rpb24tdGV4dCcpLnRleHRDb250ZW50O30pKS50b0JlKCfshJzrsoQg7KKF66OM65CoJyk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgc3RvcmFnZSBkZW5pZWQga2VlcHMgdGhlbWUgYW5kIHdvcmtzcGFjZSB1c2FibGUgKCR7dGhlbWV9KWAsYXN5bmMoKT0+e1xuIGNvbnN0IHNldHVwPWFzeW5jIHBhZ2U9Pnthd2FpdCBwYWdlLmFkZEluaXRTY3JpcHQoKCk9PntPYmplY3QuZGVmaW5lUHJvcGVydHkod2luZG93LCdsb2NhbFN0b3JhZ2UnLHtjb25maWd1cmFibGU6dHJ1ZSxnZXQoKXt0aHJvdyBuZXcgRE9NRXhjZXB0aW9uKCdkZW5pZWQnLCdTZWN1cml0eUVycm9yJyk7fX0pO30pO307XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHR9PWF3YWl0IG9wZW4oJ3JldmlldycsdGhlbWUse3NldHVwfSk7XG4gdHJ5e1xuICAvLyDstIjquLDtmZQg7Iqk7YGs66a97Yq46rCAIO2FjOuniOulvCDsoIDsnqXtlZjsp4Ag66q77ZaI7Jy866+A66GcIOq4sOuzuCDrnbzsnbTtirgg7YWM66eI66W8IOyTtOuLpC5cbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignaHRtbCcpKS50b0hhdmVBdHRyaWJ1dGUoJ2RhdGEtdGhlbWUnLCdsaWdodCcpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyN0aGVtZS10b2dnbGUnKS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJ2h0bWwnKSkudG9IYXZlQXR0cmlidXRlKCdkYXRhLXRoZW1lJywnZGFyaycpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyN0aGVtZS10b2dnbGUnKSkudG9IYXZlQXR0cmlidXRlKCdhcmlhLWNoZWNrZWQnLCd0cnVlJyk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57QmFuZ3VsU3RvcmFnZS5zZXRJdGVtKCdrJywndicpO2NvbnN0IGE9QmFuZ3VsU3RvcmFnZS5nZXRJdGVtKCdrJyk7QmFuZ3VsU3RvcmFnZS5yZW1vdmVJdGVtKCdrJyk7cmV0dXJuIFthLEJhbmd1bFN0b3JhZ2UuZ2V0SXRlbSgnaycpLEJhbmd1bFN0b3JhZ2UuZ2V0SXRlbSgnYmFuZ3VsLXVpLXRoZW1lJyksQmFuZ3VsU3RvcmFnZS5nZXRJdGVtKCduZXZlci1zZXQnKV07fSkpLnRvRXF1YWwoWyd2JyxudWxsLCdkYXJrJyxudWxsXSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI3RoZW1lLXRvZ2dsZScpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignaHRtbCcpKS50b0hhdmVBdHRyaWJ1dGUoJ2RhdGEtdGhlbWUnLCdsaWdodCcpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNuZXh0JykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuc2VsZWN0ZWQ9PT0ncmV2aWV3LWInJiYhc3RhdGUubG9hZGluZyk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgdGhlbWUgc3dpdGNoIG1pZC1hY3Rpb24gY2hhbmdlcyBjb2xvcnMgb25seSAoJHt0aGVtZX0pYCxhc3luYygpPT57XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHR9PWF3YWl0IG9wZW4oJ3JldmlldycsdGhlbWUse30pO1xuIHRyeXtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+ZG9jdW1lbnQuZm9udHMucmVhZHkpO1xuICAvLyDqt7jroKTsp4Qg66qo65OgIOyalOyGjOydmCDsnITsuZjCt+2BrOq4sMK36riA6ry07J2AIO2FjOuniOyZgCDrrLTqtIDtlbTslbwg7ZWc64ukLlxuICBjb25zdCBzbmFwc2hvdD0oKT0+cGFnZS5ldmFsdWF0ZSgoKT0+e2NvbnN0IG91dD1bXTtjb25zdCBrZXlzPVsnZm9udFNpemUnLCdmb250V2VpZ2h0JywnZm9udEZhbWlseScsJ2ZvbnRTdHlsZScsJ2xpbmVIZWlnaHQnLCdsZXR0ZXJTcGFjaW5nJywnYm9yZGVyVG9wV2lkdGgnLCdib3JkZXJSaWdodFdpZHRoJywnYm9yZGVyQm90dG9tV2lkdGgnLCdib3JkZXJMZWZ0V2lkdGgnLCdwYWRkaW5nVG9wJywncGFkZGluZ1JpZ2h0JywncGFkZGluZ0JvdHRvbScsJ3BhZGRpbmdMZWZ0JywnbWFyZ2luVG9wJywnbWFyZ2luQm90dG9tJywnb3V0bGluZU9mZnNldCddO1xuICAgY29uc3QgYWxsPVtkb2N1bWVudC5kb2N1bWVudEVsZW1lbnQsLi4uZG9jdW1lbnQucXVlcnlTZWxlY3RvckFsbCgnYm9keSAqJyldLmZpbHRlcihlPT4hZS5jbG9zZXN0KCcjdGhlbWUtdG9nZ2xlJykpO2Zvcihjb25zdCBbaSxlXSBvZiBhbGwuZW50cmllcygpKXtjb25zdCByPWUuZ2V0Qm91bmRpbmdDbGllbnRSZWN0KCk7aWYoIXIud2lkdGgmJiFyLmhlaWdodCljb250aW51ZTtjb25zdCBjPWdldENvbXB1dGVkU3R5bGUoZSk7XG4gICAgb3V0LnB1c2goW2ksZS5pZHx8ZS5jbGFzc05hbWU/LmJhc2VWYWx8fGUuY2xhc3NOYW1lfHxlLnRhZ05hbWUsTWF0aC5yb3VuZChyLngqMikvMixNYXRoLnJvdW5kKHIueSoyKS8yLE1hdGgucm91bmQoci53aWR0aCoyKS8yLE1hdGgucm91bmQoci5oZWlnaHQqMikvMiwuLi5rZXlzLm1hcChrPT5jW2tdKV0pO31cbiAgIHJldHVybiBvdXQ7fSk7XG4gIC8vIOuqqOuLrOydgCDtj6zsnbjthLDrpbwg66eJ7Jy866+A66GcIOuMgO2ZlOyDgeyekCDqsr3smrDripQg7L2U65Oc66GcIOyghO2ZmO2VnOuLpC5cbiAgY29uc3QgZmxpcD1hc3luYygpPT57YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI3RoZW1lLXRvZ2dsZScpLmNsaWNrKCkpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT4hZG9jdW1lbnQuZG9jdW1lbnRFbGVtZW50LmNsYXNzTGlzdC5jb250YWlucygndGhlbWUtY2hhbmdpbmcnKSk7YXdhaXQgcGFnZS53YWl0Rm9yVGltZW91dCgyNTApO307XG4gIGNvbnN0IHNldHRsZWQ9YXN5bmMoKT0+e2xldCBhPWF3YWl0IHNuYXBzaG90KCk7Zm9yKGxldCBpPTA7aTwyMDtpKyspe2F3YWl0IHBhZ2Uud2FpdEZvclRpbWVvdXQoMjUwKTtjb25zdCBiPWF3YWl0IHNuYXBzaG90KCk7aWYoSlNPTi5zdHJpbmdpZnkoYSk9PT1KU09OLnN0cmluZ2lmeShiKSlyZXR1cm4gYTthPWI7fXJldHVybiBhO307XG4gIGNvbnN0IGNvbXBhcmU9YXN5bmMgbGFiZWw9Pntjb25zdCBhPWF3YWl0IHNldHRsZWQoKTthd2FpdCBmbGlwKCk7Y29uc3QgYj1hd2FpdCBzZXR0bGVkKCk7YXdhaXQgZmxpcCgpO2NvbnN0IGM9YXdhaXQgc2V0dGxlZCgpO1xuICAgY29uc3QgZGlmZj1bXTtmb3IobGV0IGk9MDtpPE1hdGgubWF4KGEubGVuZ3RoLGIubGVuZ3RoKTtpKyspaWYoSlNPTi5zdHJpbmdpZnkoYVtpXSkhPT1KU09OLnN0cmluZ2lmeShiW2ldKSlkaWZmLnB1c2goYCR7YVtpXT8uWzFdfTogYCsoYVtpXXx8W10pLm1hcCgodixrKT0+diE9PWJbaV0/LltrXT9gJHtrfToke3Z94oaSJHtiW2ldPy5ba119YDonJykuZmlsdGVyKEJvb2xlYW4pLmpvaW4oJyAnKSk7ZXhwZWN0KGRpZmYuc2xpY2UoMCwyNSksbGFiZWwpLnRvRXF1YWwoW10pO2V4cGVjdChKU09OLnN0cmluZ2lmeShjKSxsYWJlbCsnIHJvdW5kIHRyaXAnKS50b0JlKEpTT04uc3RyaW5naWZ5KGEpKTt9O1xuICBhd2FpdCBjb21wYXJlKCdyZXZpZXcnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZG93bmxvYWQtdG9nZ2xlJykuY2xpY2soKTthd2FpdCBjb21wYXJlKCdkb3dubG9hZCBtZW51IG9wZW4nKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjZG93bmxvYWQtbWVudScpKS50b0JlVmlzaWJsZSgpO2F3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ0VzY2FwZScpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJy5zZWdtZW50IHRleHRhcmVhJykuZmlyc3QoKS5maWxsKCfthYzrp4gg7KCE7ZmYIOykkSDstIjslYgnKTthd2FpdCBwYWdlLmxvY2F0b3IoJy5zZWdtZW50JykuZmlyc3QoKS5sb2NhdG9yKCcuc2VnbWVudC1tZW51IHN1bW1hcnknKS5jbGljaygpO2F3YWl0IGNvbXBhcmUoJ2VkaXRpbmcnKTtcbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5maXJzdCgpKS50b0hhdmVWYWx1ZSgn7YWM66eIIOyghO2ZmCDspJEg7LSI7JWIJyk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI3BsYXllci10b2dnbGUnKS5jbGljaygpO2F3YWl0IGNvbXBhcmUoJ3BsYXllciBvcGVuJyk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2NoYXB0ZXJzLXRvZ2dsZScpLmNsaWNrKCk7YXdhaXQgY29tcGFyZSgnY2hhcHRlcnMgb3BlbicpO1xuICBwYWdlLl9fZGlhbG9nPWQ9PmQuYWNjZXB0KCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjY2FuY2VsJykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjb21wYXJlJykuY2xpY2soKTthd2FpdCBjb21wYXJlKCdjb21wYXJlIGRpYWxvZycpO2F3YWl0IHBhZ2UubG9jYXRvcignI2Nsb3NlLWNvbXBhcmUnKS5jbGljaygpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNuZXctYmF0Y2gnKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT4hc3RhdGUuYmF0Y2gmJiFzdGF0ZS5idXN5KTthd2FpdCBwYWdlLmxvY2F0b3IoJyNkcm9wLXpvbmUnKS5jbGljaygpO2F3YWl0IGNvbXBhcmUoJ2RyYWZ0IHNpZGViYXIgd2l0aCBjaG9vc2VyJyk7XG4gIGF3YWl0IHBhZ2Uuc2V0Vmlld3BvcnRTaXplKHt3aWR0aDozOTAsaGVpZ2h0Ojg0NH0pO2F3YWl0IGNvbXBhcmUoJ3Bob25lIHdpZHRoJyk7XG4gIC8vIENocm9tZSA5NCDrjIDruYQ6IENocm9tZSAxMjIg7KCE7JeQ64qUIDo6YmFja2Ryb3Ag7J20IOyCrOyaqeyekCDsoJXsnZgg7IaN7ISx7J2EIOusvOugpOuwm+yngCDslYrsnLzrr4DroZwg65GQIO2FjOuniCDrqqjrkZAgOjpiYWNrZHJvcCDsl5Ag7KeB7KCRIOyEoOyWuO2VnOuLpC5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PlsuLi5kb2N1bWVudC5zdHlsZVNoZWV0c10uZmxhdE1hcChzPT5bLi4ucy5jc3NSdWxlc10pLmZpbHRlcihyPT5yLnNlbGVjdG9yVGV4dD8uaW5jbHVkZXMoJzo6YmFja2Ryb3AnKSYmci5zdHlsZS5nZXRQcm9wZXJ0eVZhbHVlKCctLWJhY2tkcm9wLWRpYWxvZycpJiZyLnN0eWxlLmdldFByb3BlcnR5VmFsdWUoJy0tYmFja2Ryb3Atc2VnbWVudCcpKS5tYXAocj0+ci5zZWxlY3RvclRleHQpKSkudG9FcXVhbChbJzo6YmFja2Ryb3AnLCc6cm9vdFtkYXRhLXRoZW1lPVwiZGFya1wiXSA6OmJhY2tkcm9wJ10pO1xuICBleHBlY3QoZXJyb3JzKS50b0VxdWFsKFtdKTtcbiB9ZmluYWxseXthd2FpdCBjb250ZXh0LmNsb3NlKCk7fVxufSk7XG5cbnRlc3QoYG1hbnkgdmlkZW9zIHdpdGggbG9uZyBuYW1lcywgcXVldWUgc2VsZWN0aW9uIGFuZCBicmFuZCBlYXN0ZXIgZWdnICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBjb25zdCBsb25nPSfslYTso7wg6ri0IOqwleydmCDsmIHsg4Eg7YyM7J28IOydtOumhOydgCDrqqnroZ3qs7wg7KCc66qp7J2EIOuEmOy5mOyngCDslYrslYTslbwg7ZWp64uI64ukICcucmVwZWF0KDYpO1xuIGNvbnN0IHNldHVwPWFzeW5jIHBhZ2U9PntcbiAgYXdhaXQgcGFnZS5yb3V0ZSgvXFwvYXBpXFwvYmF0Y2hlc1xcL1teL10rJC8sYXN5bmMgcj0+e2NvbnN0IHJlcz1hd2FpdCByLmZldGNoKCksYj1hd2FpdCByZXMuanNvbigpO2NvbnN0IGJhc2U9Yi5qb2JzWzBdO1xuICAgYi5qb2JzPUFycmF5LmZyb20oe2xlbmd0aDo4MH0sKF8saSk9Pmk8Mj97Li4uYi5qb2JzW2ldLG5hbWU6aT9iLmpvYnNbaV0ubmFtZTpsb25nKycubXA0JyxyZWxhdGl2ZV9wYXRoOmk/Yi5qb2JzW2ldLnJlbGF0aXZlX3BhdGg6J+2PtOuNlC8nLnJlcGVhdCgyMCkrbG9uZysnLm1wNCd9OnsuLi5iYXNlLGlkOidtYW55LScraSxwb3NpdGlvbjppLHN0YXRlOmklMz8ncXVldWVkJzonZmFpbGVkJyx3b3JrZmxvd19zdGF0ZToncXVldWVkJyxuYW1lOmAke2l9ICR7bG9uZ30ubXA0YCxyZWxhdGl2ZV9wYXRoOmAke2l9ICR7bG9uZ30ubXA0YCxlcnJvcjppJTM/bnVsbDon7ZWp7ISxIOyLpO2MqCd9KTtcbiAgIHJldHVybiByLmZ1bGZpbGwoe2pzb246Yn0pO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvYmF0Y2hlcy8qL2V2ZW50cycscj0+ci5mdWxmaWxsKHtzdGF0dXM6MjA0fSkpO1xuIH07XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHR9PWF3YWl0IG9wZW4oJ3JldmlldycsdGhlbWUse3NldHVwfSk7XG4gdHJ5e1xuICBhd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLXJvdycpKS50b0hhdmVDb3VudCg4MCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3F1ZXVlLWNvdW50JykpLnRvSGF2ZVRleHQoJzgwJyk7XG4gIGZvcihjb25zdCB3aWR0aCBvZiBbMTQ0MCwxMDI0LDM5MF0pe2F3YWl0IHBhZ2Uuc2V0Vmlld3BvcnRTaXplKHt3aWR0aCxoZWlnaHQ6OTAwfSk7XG4gICBjb25zdCBnPWF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pih7cGFnZTpkb2N1bWVudC5kb2N1bWVudEVsZW1lbnQuc2Nyb2xsV2lkdGg8PWlubmVyV2lkdGgscXVldWU6Wy4uLmRvY3VtZW50LnF1ZXJ5U2VsZWN0b3JBbGwoJyNxdWV1ZSAucXVldWUtcm93JyldLmV2ZXJ5KHI9PnIuc2Nyb2xsV2lkdGg8PXIuY2xpZW50V2lkdGgrMSksdGl0bGU6ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI2ZpbGUtbmFtZScpLmdldEJvdW5kaW5nQ2xpZW50UmVjdCgpLnJpZ2h0PD1kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcucmVzdWx0cycpLmdldEJvdW5kaW5nQ2xpZW50UmVjdCgpLnJpZ2h0KzF9KSk7XG4gICBleHBlY3QoZyxTdHJpbmcod2lkdGgpKS50b0VxdWFsKHtwYWdlOnRydWUscXVldWU6dHJ1ZSx0aXRsZTp0cnVlfSk7fVxuICBhd2FpdCBwYWdlLnNldFZpZXdwb3J0U2l6ZSh7d2lkdGg6MTQ0MCxoZWlnaHQ6OTAwfSk7XG4gIC8vIOu2iOufrOyYrCDsiJgg7JeG64qUIO2VqeyEsSDsnpHsl4XsnYQg6rOg66W066m0IOyYpOulmOulvCDslYzrpqzqs6Ag7J2064+Z7J2AIOqzhOyGjSDsk7gg7IiYIOyeiOuLpC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLXJvdycpLm50aCg1KS5sb2NhdG9yKCcucXVldWUtbmFtZScpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLnNlbGVjdGVkPT09J21hbnktNScmJiFzdGF0ZS5sb2FkaW5nKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjZmlsZS1wb3NpdGlvbicpKS50b0hhdmVUZXh0KCc2IC8gODAnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLXJvdycpLm50aCg1KS5sb2NhdG9yKCcucXVldWUtbmFtZScpLmNsaWNrKCk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI3ByZXZpb3VzJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuc2VsZWN0ZWQ9PT0nbWFueS00JyYmIXN0YXRlLmxvYWRpbmcpO1xuICAvLyDsnpHsl4XsnYQg7KeA7Jqw66m0IOq3uCDtlonrj4Qg7IKs65287KeE64ukLlxuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57c3RhdGUuYmF0Y2guam9icz1zdGF0ZS5iYXRjaC5qb2JzLnNsaWNlKDAsMyk7cmVuZGVyUXVldWUoKTt9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLXJvdycpKS50b0hhdmVDb3VudCgzKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJhdGNoLmpvYnM9W107cmVuZGVyUXVldWUoKTt9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLWVtcHR5JykpLnRvSGF2ZUNvdW50KDEpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnJlbmRlclF1ZXVlKCkpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNxdWV1ZSAucXVldWUtZW1wdHknKSkudG9IYXZlQ291bnQoMSk7XG4gIC8vIOu4jOuenOuTnCDsnbTsiqTthLDsl5Dqt7g6IO2CpOuztOuTnOyLnSDtgbTrpq0oZGV0YWlsIDAp6rO8IOyXtCDrsogg66+466eMIO2BtOumreydgCDslYTrrLQg7J28IOyXhuqzoCwg7Iuk7KCcIO2BtOumrSDsl7Qg67KI7J2066m0IO2VnCDrsogg7Lak7LaY64ukLlxuICBjb25zdCBsb2dvPXBhZ2UubG9jYXRvcignLmJyYW5kLWNoYXJhY3RlcicpO2F3YWl0IGxvZ28uZXZhbHVhdGUoZT0+ZS5jbGljaygpKTtmb3IobGV0IGk9MDtpPDk7aSsrKWF3YWl0IGxvZ28uY2xpY2soKTthd2FpdCBleHBlY3QobG9nbykubm90LnRvSGF2ZUNsYXNzKC9kYW5jaW5nLyk7XG4gIGF3YWl0IGxvZ28uY2xpY2soKTthd2FpdCBleHBlY3QobG9nbykudG9IYXZlQ2xhc3MoL2JyYW5kLWNoYXJhY3Rlci1kYW5jaW5nLyk7YXdhaXQgbG9nby5jbGljaygpO2F3YWl0IGV4cGVjdChsb2dvKS5ub3QudG9IYXZlQ2xhc3MoL2JyYW5kLWNoYXJhY3Rlci1kYW5jaW5nLyx7dGltZW91dDo1MDAwfSk7XG4gIC8vIDEw7LSI67O064ukIOq4tCDsibzsnYAg7Zqf7IiY66W8IOyymOydjOu2gO2EsCDshLzri6QuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntjb25zdCByZWFsPXBlcmZvcm1hbmNlLm5vdy5iaW5kKHBlcmZvcm1hbmNlKTtsZXQgc2hpZnQ9MDtwZXJmb3JtYW5jZS5ub3c9KCk9PnJlYWwoKStzaGlmdDt3aW5kb3cuX19zaGlmdD12PT57c2hpZnQ9djt9O30pO1xuICBmb3IobGV0IGk9MDtpPDU7aSsrKWF3YWl0IGxvZ28uY2xpY2soKTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5fX3NoaWZ0KDExMDAwKSk7Zm9yKGxldCBpPTA7aTw1O2krKylhd2FpdCBsb2dvLmNsaWNrKCk7YXdhaXQgZXhwZWN0KGxvZ28pLm5vdC50b0hhdmVDbGFzcygvZGFuY2luZy8pO1xuICBhd2FpdCBsb2dvLmRpc3BhdGNoRXZlbnQoJ2RyYWdzdGFydCcpO2F3YWl0IGxvZ28uY2xpY2soe2J1dHRvbjoncmlnaHQnfSk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgY2hhcHRlcnMgcGFuZWw6IHN0YXR1c2VzLCByZXZpZXcgbm90ZXMsIG92ZXJ2aWV3IGZvY3VzLCBqdW1wcyBhbmQgYW5hbHlzaXMgZG93bmxvYWRzICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBsZXQgYW5hbHlzaXM9e3N0YXR1czondW5hdmFpbGFibGUnLGF2YWlsYWJsZTpmYWxzZX0scmVsZWFzZTtjb25zdCBwb3N0cz1bXTtsZXQgaG9sZFNvdXJjZT1uZXcgUHJvbWlzZShyPT5yZWxlYXNlPXIpO1xuIGNvbnN0IHNldHVwPWFzeW5jIHBhZ2U9PntcbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL2FuYWx5c2lzJyxyPT57aWYoci5yZXF1ZXN0KCkubWV0aG9kKCk9PT0nUE9TVCcpe3Bvc3RzLnB1c2goJ2dlbmVyYXRlJyk7aWYoYW5hbHlzaXMucG9zdEVycm9yKXJldHVybiByLmZ1bGZpbGwoe3N0YXR1czo1MDMsanNvbjp7ZGV0YWlsOmFuYWx5c2lzLnBvc3RFcnJvcn19KTthbmFseXNpcz17Li4uYW5hbHlzaXMsc3RhdHVzOidxdWV1ZWQnLHBoYXNlOm51bGwsZXJyb3I6bnVsbH07fXJldHVybiBhbmFseXNpcy5nZXRFcnJvcj9yLmZ1bGZpbGwoe3N0YXR1czo1MDAsanNvbjp7ZGV0YWlsOmFuYWx5c2lzLmdldEVycm9yfX0pOnIuZnVsZmlsbCh7anNvbjphbmFseXNpc30pO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovYW5hbHlzaXMvY2FuY2VsJyxyPT57cG9zdHMucHVzaCgnY2FuY2VsJyk7aWYoYW5hbHlzaXMuY2FuY2VsRXJyb3IpcmV0dXJuIHIuZnVsZmlsbCh7c3RhdHVzOjQwOSxqc29uOntkZXRhaWw6YW5hbHlzaXMuY2FuY2VsRXJyb3J9fSk7YW5hbHlzaXM9ey4uLmFuYWx5c2lzLHN0YXR1czonY2FuY2VsbGVkJyxwaGFzZTonY2FuY2VsbGVkJ307cmV0dXJuIHIuZnVsZmlsbCh7anNvbjphbmFseXNpc30pO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovYW5hbHlzaXMvZG93bmxvYWQ/Kicscj0+ci5mdWxmaWxsKHtzdGF0dXM6MjAwLGNvbnRlbnRUeXBlOid0ZXh0L3BsYWluJyxoZWFkZXJzOnsnQ29udGVudC1EaXNwb3NpdGlvbic6J2F0dGFjaG1lbnQ7IGZpbGVuYW1lPVwiY2hhcHRlcnMudHh0XCInfSxib2R5OifrqqnssKgnfSkpO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zL3Jldmlldy1hL3NvdXJjZScsYXN5bmMgcj0+e2lmKGhvbGRTb3VyY2UpYXdhaXQgaG9sZFNvdXJjZTtyZXR1cm4gci5jb250aW51ZSgpO30pO1xuIH07XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHR9PWF3YWl0IG9wZW4oJ3JldmlldycsdGhlbWUse3NldHVwLHJlYWR5OigpPT50cnVlfSk7XG4gdHJ5e1xuICBhd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUucmVzdWx0Py5zZWdtZW50cz8ubGVuZ3RoPT09MjQpO1xuICBjb25zdCBpZHM9YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhdGUucmVzdWx0LnNlZ21lbnRzLm1hcChzPT5zLmlkKSkscmV2PWF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLnJlc3VsdC5qb2IucmV2aXNpb24pO1xuICBjb25zdCBjaGFwdGVycz1be2lkOidjaGFwdGVyLTAwMScsdGl0bGU6J+yyqyDrqqnssKgnLHN0YXJ0X21zOjAsZW5kX21zOjIwMDAwLG93bmVkX3NlZ21lbnRfaWRzOltpZHNbMF1dfSx7aWQ6J2NoYXB0ZXItMDAyJyx0aXRsZTon65GY7Ke4IOuqqeywqCcsc3RhcnRfbXM6MjAwMDAsZW5kX21zOjQwMDAwLHNvdXJjZV9zZWdtZW50X2lkczpbaWRzWzhdXX0se2lkOidjaGFwdGVyLTAwMycsdGl0bGU6J+uylOychCDrsJYg66qp7LCoJyxzdGFydF9tczo3MDAwMCxlbmRfbXM6ODAwMDAsb3duZWRfc2VnbWVudF9pZHM6WydtaXNzaW5nJ119XTtcbiAgY29uc3QgZG9uZT17c3RhdHVzOidjb21wbGV0ZWQnLGF2YWlsYWJsZTp0cnVlLGttMTAxX3JlYWR5OnRydWUsc291cmNlX3JldmlzaW9uOnJldixyZXNvdXJjZTp7YXZhaWxhYmxlOnRydWV9LHJlc3VsdDp7YW5hbHlzaXNfaWQ6J2ExJyxjaGFwdGVycyxzdW1tYXJ5Oifqs7zqsbAg66qp7LCoIOyalOyVvSDrrLjri6gnLGRpYWdub3N0aWNzOlt7Y29kZTonc2VtYW50aWNfYm91bmRhcmllcycscmVmaW5lbWVudDp7YWRqdXN0bWVudHM6W3tib3VuZGFyeToxLHN0YXR1czonbmVlZHNfcmV2aWV3J31dfX0se2NvZGU6J3RpdGxlX3Njb3BlJyxjaGFwdGVyczpbe2NoYXB0ZXJfaWQ6J2NoYXB0ZXItMDAxJyxuZWVkc19yZXZpZXc6dHJ1ZX1dfSx7Y29kZTonb3RoZXInfV19fTtcbiAgY29uc3QgcmVmcmVzaD1hc3luYyh2YWx1ZSxjaGVjayk9PnthbmFseXNpcz12YWx1ZTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5BbmFseXNpc1VJLnJlZnJlc2goKSk7aWYoY2hlY2spYXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oY2hlY2spO307XG4gIGF3YWl0IHJlZnJlc2goZG9uZSwoKT0+ZG9jdW1lbnQucXVlcnlTZWxlY3RvckFsbCgnI2NoYXB0ZXItbGlzdCBidXR0b24nKS5sZW5ndGg9PT0zKTtcbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnRyYW5zY3JpcHQtY2hhcHRlcicpKS50b0hhdmVDb3VudCgyKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtdmVyc2lvbicpKS50b0NvbnRhaW5UZXh0KCcy6rCcIOuqqeywqCDsi5zsnpHCt+ygnOuqqSDqsoDthqAg7ZWE7JqUJyk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVyLWxpc3QgYnV0dG9uJykubnRoKDApLmdldEF0dHJpYnV0ZSgnYXJpYS1sYWJlbCcpKS50b0NvbnRhaW4oJ+ygnOuqqeydtCDqtazqsIQg7KCE7LK066W8IOuMgO2RnO2VmOuKlOyngCcpO2V4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVyLWxpc3QgYnV0dG9uJykubnRoKDEpLmdldEF0dHJpYnV0ZSgndGl0bGUnKSkudG9Db250YWluKCfrqqnssKgg7Iuc7J6RIOyngOygkOydhCcpO1xuICBhd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtZ2VuZXJhdGUnKSkudG9CZURpc2FibGVkKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2FuYWx5c2lzLWdlbmVyYXRlJykpLnRvSGF2ZVRleHQoJ+uqqeywqCDspIDruYTrkKgnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY2hhcHRlci1jb3VudCcpKS50b0hhdmVUZXh0KCcz6rCcIMK3IOykgOu5hCDsmYTro4wnKTtcbiAgLy8g6rCc7JqUIO2MqOuEkDog7Yag6riAwrfsoITtmZjCt0VzY2FwZcK364ur6riwIOuyhO2KvOydgCDstIjsoJDsnYQg65CY64+M66aw64ukLiDtjrjsp5Eg7KSR7J24IHRleHRhcmVhIOuKlCDstIjsoJDsnYQg7KeA7YKo64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVycy10b2dnbGUnKS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNjaGFwdGVyLW5hdmlnYXRpb24nKSkudG9CZVZpc2libGUoKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY2hhcHRlcnMtdG9nZ2xlJykpLnRvSGF2ZUF0dHJpYnV0ZSgnYXJpYS1leHBhbmRlZCcsJ3RydWUnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VtbWFyeS10b2dnbGUnKS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyN3aG9sZS1zdW1tYXJ5JykpLnRvQmVWaXNpYmxlKCk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI3dob2xlLXN1bW1hcnkgLm92ZXJ2aWV3LWNsb3NlJykuZm9jdXMoKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFc2NhcGUnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjd2hvbGUtc3VtbWFyeScpKS50b0JlSGlkZGVuKCk7ZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PmRvY3VtZW50LmFjdGl2ZUVsZW1lbnQuaWQpKS50b0JlKCdzdW1tYXJ5LXRvZ2dsZScpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVyLW5hdmlnYXRpb24gLm92ZXJ2aWV3LWNsb3NlJykuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY2hhcHRlci1uYXZpZ2F0aW9uJykpLnRvQmVIaWRkZW4oKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjY2hhcHRlcnMtdG9nZ2xlJykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVycy10b2dnbGUnKS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNjaGFwdGVyLW5hdmlnYXRpb24nKSkudG9CZUhpZGRlbigpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTsvLyDsvZTrk5zroZwg7Yag6riA7ZWY66m0IHRleHRhcmVhIOy0iOygkOydtCDrgqjqs6AsIO2PrOyduO2EsCDtgbTrpq3snYAg7Yag6riAIOuyhO2KvOyXkCDstIjsoJDsnYQg7KSA64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJy5zZWdtZW50IHRleHRhcmVhJykubnRoKDMpLmZvY3VzKCk7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI2NoYXB0ZXJzLXRvZ2dsZScpLmNsaWNrKCkpO2F3YWl0IHBhZ2UubG9jYXRvcignI2NoYXB0ZXItbmF2aWdhdGlvbiAub3ZlcnZpZXctY2xvc2UnKS5jbGljaygpO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+ZG9jdW1lbnQuYWN0aXZlRWxlbWVudC5tYXRjaGVzKCcuc2VnbWVudCB0ZXh0YXJlYScpKSkudG9CZSh0cnVlKTtcbiAgcGFnZS5fX2RpYWxvZz1kPT5kLmFjY2VwdCgpO2F3YWl0IHBhZ2UubG9jYXRvcignI2NhbmNlbCcpLmNsaWNrKCk7XG4gIC8vIOyYgeyDgeydtCDrtojrn6zsmKTquLAg7KCE7J2YIOydtOuPmeydgCBtZXRhZGF0YSDrpbwg6riw64uk66C464uk6rCAIOywvuyVhOqwgOqzoCwg67KU7JyEIOuwliDrqqnssKjripQg7Jik66WY66W8IOyVjOumsOuLpC5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PmRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNyZXZpZXctdmlkZW8nKS5yZWFkeVN0YXRlKSkudG9CZSgwKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjY2hhcHRlcnMtdG9nZ2xlJykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVyLWxpc3QgYnV0dG9uJykubnRoKDEpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2FuYWx5c2lzLXN0YXR1cycpKS50b0hhdmVUZXh0KCfsmIHsg4HsnYQg67aI65+s7JioIOuSpCDshKDtg53tlZwg66qp7LCo66GcIOydtOuPme2VqeuLiOuLpC4nKTtcbiAgcmVsZWFzZSgpO2hvbGRTb3VyY2U9bnVsbDthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+TWF0aC5hYnMoZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI3Jldmlldy12aWRlbycpLmN1cnJlbnRUaW1lLTIwKTwuNixudWxsLHt0aW1lb3V0OjIwMDAwfSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2NoYXB0ZXItbGlzdCBidXR0b24nKS5udGgoMikuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcGxheWVyLXN0YXR1cycpKS50b0NvbnRhaW5UZXh0KCfrqqnssKgg7Iuc6rCE7J20IOyYgeyDgSDrspTsnITsmYAg66ee7KeAIOyViuyKteuLiOuLpCcpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVyLWxpc3QgYnV0dG9uJykubnRoKDApLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PmRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNyZXZpZXctdmlkZW8nKS5jdXJyZW50VGltZTwuNik7XG4gIGF3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjY2hhcHRlci1saXN0IGJ1dHRvbi5hY3RpdmUnKT8uZGF0YXNldC5jaGFwdGVyPT09J2NoYXB0ZXItMDAxJyk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9Plthd2FpdCBSZXZpZXdQbGF5ZXIuc2VlayhOYU4pLGF3YWl0IFJldmlld1BsYXllci5zZWVrKDEse2V4cGVjdGVkSm9iOidvdGhlcid9KV0pKS50b0VxdWFsKFtmYWxzZSxmYWxzZV0pO1xuICAvLyDsnpDrp4kg7KCc66qpIOuyhO2KvOycvOuhnOuPhCDsnbTrj5ntlZzri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignLnRyYW5zY3JpcHQtY2hhcHRlciBidXR0b24nKS5udGgoMSkuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+TWF0aC5hYnMoZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI3Jldmlldy12aWRlbycpLmN1cnJlbnRUaW1lLTIwKTwuNik7XG4gIC8vIOuLpOyatOuhnOuTnDog7J6I64qUIOyekOujjOuKlCDrgrTroKTrsJvqs6AsIOyXhuuKlCDsnpDro4zsmYAg7JqU7LKtIOyYpOulmOuKlCDslYzrprDri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2Rvd25sb2FkLXRvZ2dsZScpLmNsaWNrKCk7Y29uc3QgZGw9cGFnZS53YWl0Rm9yRXZlbnQoJ2Rvd25sb2FkJyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZG93bmxvYWQtYW5hbHlzaXMtdHh0JykuY2xpY2soKTthd2FpdCBkbDtcbiAgYW5hbHlzaXM9ey4uLmRvbmUsYXZhaWxhYmxlOmZhbHNlfTthd2FpdCBwYWdlLmxvY2F0b3IoJyNkb3dubG9hZC10b2dnbGUnKS5jbGljaygpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PmRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNkb3dubG9hZC1hbmFseXNpcy16aXAnKS5jbGljaygpKTthd2FpdCB0b2FzdChwYWdlLCfrqqnssKgg6rCx7IugIO2bhCDri6Tsi5wnKTtcbiAgYW5hbHlzaXM9ey4uLmRvbmUsZ2V0RXJyb3I6J+2VqeyEsSDrqqnssKgg7KGw7ZqMIOyYpOulmCd9O2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PmRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNkb3dubG9hZC1hbmFseXNpcy1rbTEwMScpLm9uY2xpY2soKSk7YXdhaXQgdG9hc3QocGFnZSwn7ZWp7ISxIOuqqeywqCDsobDtmowg7Jik66WYJyk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PkFuYWx5c2lzVUkucmVmcmVzaCgpKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtc3RhdHVzJykpLnRvSGF2ZVRleHQoJ+2VqeyEsSDrqqnssKgg7KGw7ZqMIOyYpOulmCcpO1xuICAvLyDsg4Htg5wg7ZGcLlxuICBjb25zdCBjYXNlcz1bXG4gICBbey4uLmRvbmUsc3RhdHVzOidxdWV1ZWQnLGF2YWlsYWJsZTpmYWxzZSxwaGFzZTonZW1iZWRkaW5nJyxwcm9ncmVzczouMjV9LCfsnZjrr7gg7J6E67Kg65Sp7Jy866GcIOuqqeywqCDqsr3qs4Trpbwg7LC+6rOgIOyeiOyKteuLiOuLpC4nLCfspIDruYQg7KSRJ10sXG4gICBbey4uLmRvbmUsc3RhdHVzOidydW5uaW5nJyxhdmFpbGFibGU6ZmFsc2UscGhhc2U6J3dhaXRpbmdfcmVzb3VyY2UnfSwn66qp7LCoIOygnOuqqSDrqqjrjbgg7KSA67mE66W8IOq4sOuLpOumrOqzoCDsnojsirXri4jri6QuIOyalOyyre2VnCDsnpDrp4nsnYAg67O07KG065Cp64uI64ukLicsJ+ykgOu5hCDspJEnXSxcbiAgIFt7Li4uZG9uZSxzdGF0dXM6J2ZhaWxlZCcsYXZhaWxhYmxlOmZhbHNlLGVycm9yOiftlanshLEg7IOd7ISxIOyLpO2MqCd9LCftlanshLEg7IOd7ISxIOyLpO2MqCcsJ+yDneyEsSDsi6TtjKgnXSxcbiAgIFt7Li4uZG9uZSxzdGF0dXM6J3N0YWxlJyxhdmFpbGFibGU6ZmFsc2UsZnJlc2huZXNzOidzdGFsZSd9LCfsnpDrp4nsnbTrgpgg67aE7ISdIOyEpOygleydtCDrs4Dqsr3rkJDsirXri4jri6QuIOuqqeywqOulvCDqsLHsi6DtlbTso7zshLjsmpQuIMK3IOyggOyepSDsnpDrp4nsnbQg67CU64CM7Ja0IOqwseyLoOydtCDtlYTsmpTtlanri4jri6QuJywn6rCx7IugIO2VhOyalCddLFxuICAgW3tzdGF0dXM6J3VuYXZhaWxhYmxlJyxhdmFpbGFibGU6ZmFsc2UscmVzb3VyY2U6e2F2YWlsYWJsZTpmYWxzZSxyZWFzb246J+2VqeyEsSDrqqjrjbgg7JeG7J2MJ319LCfsnpDrp4kg7IOd7ISxIO2bhCDrqqnssKjrpbwg7KSA67mE7ZWgIOyImCDsnojsirXri4jri6QuJywn7KSA67mEIOyghCddLFxuICAgW3suLi5kb25lLHN0YXR1czond2VpcmQnLGF2YWlsYWJsZTpmYWxzZX0sJ+uqqeywqCDsg4Htg5zrpbwg7ZmV7J247ZWY6rOgIOyeiOyKteuLiOuLpC4nLCfspIDruYQg7KCEJ10sXG4gIF07XG4gIGZvcihjb25zdCBbdmFsdWUsdGV4dCxjb3VudF0gb2YgY2FzZXMpe2F3YWl0IHJlZnJlc2godmFsdWUpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNhbmFseXNpcy1zdGF0dXMnKSkudG9IYXZlVGV4dCh0ZXh0KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY2hhcHRlci1jb3VudCcpKS50b0hhdmVUZXh0KGNvdW50KTt9XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNhbmFseXNpcy1yZXNvdXJjZScpKS50b0hhdmVUZXh0KCcnKTthd2FpdCByZWZyZXNoKGNhc2VzWzRdWzBdKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtcmVzb3VyY2UnKSkudG9IYXZlVGV4dCgn7ZWp7ISxIOuqqOuNuCDsl4bsnYwnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtZ2VuZXJhdGUnKSkudG9CZURpc2FibGVkKCk7XG4gIGF3YWl0IHJlZnJlc2goY2FzZXNbMF1bMF0pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNhbmFseXNpcy1wcm9ncmVzcycpKS50b0JlVmlzaWJsZSgpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNhbmFseXNpcy1jYW5jZWwnKSkudG9CZVZpc2libGUoKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtY2FuY2VsJykuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtc3RhdHVzJykpLnRvSGF2ZVRleHQoJ+uqqeywqCDsg53shLHsnbQg7Leo7IaM65CQ7Iq164uI64ukLicpO1xuICBhd2FpdCByZWZyZXNoKHsuLi5jYXNlc1swXVswXSxjYW5jZWxFcnJvcjon7ZWp7ISxIOy3qOyGjCDsi6TtjKgnfSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtY2FuY2VsJykuY2xpY2soKTthd2FpdCB0b2FzdChwYWdlLCftlanshLEg7Leo7IaMIOyLpO2MqCcpO1xuICBhd2FpdCByZWZyZXNoKHsuLi5kb25lLGttMTAxX3JlYWR5OmZhbHNlLGttMTAxX3JlYXNvbjonc2NoZW1hX3VwZ3JhZGVfcmVxdWlyZWQnfSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2FuYWx5c2lzLWdlbmVyYXRlJykpLnRvSGF2ZVRleHQoJ0FJIOu2hOyEnSDtmJXsi53snLzroZwg6rCx7IugJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2Rvd25sb2FkLWFuYWx5c2lzLWttMTAxJykpLnRvQmVEaXNhYmxlZCgpO2V4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNkb3dubG9hZC1hbmFseXNpcy1rbTEwMScpLmdldEF0dHJpYnV0ZSgndGl0bGUnKSkudG9Db250YWluKCfqsLHsi6DtlbTso7zshLjsmpQnKTtcbiAgYXdhaXQgcmVmcmVzaCh7Li4uZG9uZSxzdGF0dXM6J3F1ZXVlZCcsYXZhaWxhYmxlOmZhbHNlLGJsb2NrZWRfcmVhc29uOidDT05GSUdfQ0hBTkdFRCd9KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtZ2VuZXJhdGUnKSkudG9IYXZlVGV4dCgn7ZiE7J6sIOyEpOygleycvOuhnCDqsLHsi6AnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtZ2VuZXJhdGUnKSkudG9CZUVuYWJsZWQoKTtcbiAgLy8g7IOd7ISxOiDsi6TtjKgg7JWM66a8LCDqt7jri6TsnYwg64yA6riwIOykkeydtOuptCDtj7Trp4HsnYQg7J207Ja0IOqwgOuKlCDshLHqs7UuXG4gIGF3YWl0IHJlZnJlc2goey4uLmRvbmUsc3RhdHVzOidmYWlsZWQnLGF2YWlsYWJsZTpmYWxzZSxlcnJvcjpudWxsLHBvc3RFcnJvcjon7ZWp7ISxIOyalOyyrSDqsbDrtoAnfSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjYW5hbHlzaXMtZ2VuZXJhdGUnKS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+2VqeyEsSDsmpTssq0g6rGw67aAJyk7XG4gIGFuYWx5c2lzLnBvc3RFcnJvcj1udWxsO2F3YWl0IHBhZ2UubG9jYXRvcignI2FuYWx5c2lzLWdlbmVyYXRlJykuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY2hhcHRlci1jb3VudCcpKS50b0hhdmVUZXh0KCfspIDruYQg7KSRJyk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9Pntjb25zdCBzPXN0YXRlLnNlbGVjdGVkO3N0YXRlLnNlbGVjdGVkPW51bGw7QW5hbHlzaXNVSS5zeW5jKCk7YXdhaXQgQW5hbHlzaXNVSS5yZWZyZXNoKCk7c3RhdGUuc2VsZWN0ZWQ9cztBbmFseXNpc1VJLnN5bmMoKTtyZXR1cm4gdHJ1ZTt9KSkudG9CZSh0cnVlKTtcbiAgZXhwZWN0KHBvc3RzLmZpbHRlcihwPT5wPT09J2dlbmVyYXRlJykubGVuZ3RoKS50b0JlKDIpO1xuICAvLyDshJzrsoQg7KKF66OM64qUIO2PtOungeydhCDrqYjstpTqs6AsIOydtO2bhCDsg4jroZwg6rOg7Lmo7J2AIOustOyLnO2VnOuLpC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3dpbmRvdy5kaXNwYXRjaEV2ZW50KG5ldyBFdmVudCgnc2VydmVyLXNodXRkb3duJykpO30pO1xuICBleHBlY3QoZXJyb3JzKS50b0VxdWFsKFtdKTtcbiB9ZmluYWxseXthd2FpdCBjb250ZXh0LmNsb3NlKCk7fVxufSk7XG5cbnRlc3QoYHdob2xlIHN1bW1hcnk6IHBoYXNlcywgYmxvY2tlZCBzdGF0ZXMsIGxlZ2FjeSB0ZXh0LCBlcnJvcnMgYW5kIGNhbmNlbCAoJHt0aGVtZX0pYCxhc3luYygpPT57XG4gbGV0IHN1bW1hcnk9e3N0YXR1czondW5hdmFpbGFibGUnLGF2YWlsYWJsZTpmYWxzZX0sYW5hbHlzaXM9e3N0YXR1czondW5hdmFpbGFibGUnLGF2YWlsYWJsZTpmYWxzZX07Y29uc3QgY2FsbHM9W107XG4gY29uc3Qgc2V0dXA9YXN5bmMgcGFnZT0+e1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovYW5hbHlzaXMnLHI9PnIuZnVsZmlsbCh7anNvbjphbmFseXNpc30pKTtcbiAgYXdhaXQgcGFnZS5yb3V0ZSgvXFwvYXBpXFwvdmlkZW9zXFwvW14vXStcXC9zdW1tYXJ5KFxcL2NhbmNlbCk/JC8scj0+e2NvbnN0IGNhbmNlbD1yLnJlcXVlc3QoKS51cmwoKS5lbmRzV2l0aCgnL2NhbmNlbCcpLHBvc3Q9ci5yZXF1ZXN0KCkubWV0aG9kKCk9PT0nUE9TVCc7aWYocG9zdCljYWxscy5wdXNoKGNhbmNlbD8nY2FuY2VsJzonZ2VuZXJhdGUnKTtcbiAgIGlmKHBvc3QmJnN1bW1hcnkucG9zdEVycm9yKXJldHVybiByLmZ1bGZpbGwoe3N0YXR1czo0MDksanNvbjp7ZGV0YWlsOnN1bW1hcnkucG9zdEVycm9yfX0pO2lmKCFwb3N0JiZzdW1tYXJ5LmdldEVycm9yKXJldHVybiByLmZ1bGZpbGwoe3N0YXR1czo1MDAsanNvbjp7ZGV0YWlsOnN1bW1hcnkuZ2V0RXJyb3J9fSk7XG4gICBpZihwb3N0KXN1bW1hcnk9ey4uLnN1bW1hcnksc3RhdHVzOmNhbmNlbD8nY2FuY2VsbGVkJzoncXVldWVkJ307cmV0dXJuIHIuZnVsZmlsbCh7anNvbjpzdW1tYXJ5fSk7fSk7XG4gfTtcbiBjb25zdCB7cGFnZSxlcnJvcnMsY29udGV4dH09YXdhaXQgb3BlbigncmV2aWV3Jyx0aGVtZSx7c2V0dXB9KTtcbiB0cnl7XG4gIGNvbnN0IHJldj1hd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zdGF0ZS5yZXN1bHQuam9iLnJldmlzaW9uKSxpZHM9YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhdGUucmVzdWx0LnNlZ21lbnRzLm1hcChzPT5zLmlkKSk7XG4gIGNvbnN0IHNldD1hc3luYyB2YWx1ZT0+e3N1bW1hcnk9dmFsdWU7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+V2hvbGVTdW1tYXJ5VUkucmVmcmVzaCgpKTt9O1xuICBjb25zdCBzdGF0dXM9cGFnZS5sb2NhdG9yKCcjd2hvbGUtc3VtbWFyeS1zdGF0dXMnKSxiYWRnZT1wYWdlLmxvY2F0b3IoJyN3aG9sZS1zdW1tYXJ5LXN0YXRlJyksYnV0dG9uPXBhZ2UubG9jYXRvcignI3N1bW1hcnktZ2VuZXJhdGUnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VtbWFyeS10b2dnbGUnKS5jbGljaygpO1xuICBhd2FpdCBleHBlY3Qoc3RhdHVzKS50b0hhdmVUZXh0KCfslYTsp4Eg7J6R7ISx65CcIOyghOyytCDsmpTslb3snbQg7JeG7Iq164uI64ukLicpO2F3YWl0IGV4cGVjdChiYWRnZSkudG9IYXZlVGV4dCgn7KSA67mEIOyghCcpO2F3YWl0IGV4cGVjdChidXR0b24pLnRvSGF2ZVRleHQoJ+yghOyytCDsmpTslb0g7IOd7ISxJyk7XG4gIGNvbnN0IHByb2dyZXNzPVtcbiAgIFt7cGhhc2U6J2NoYXB0ZXJfc3VtbWFyeScscHJvZ3Jlc3M6e2NoYXB0ZXJfaW5kZXg6MixjaGFwdGVyX2NvdW50OjUsY2h1bmtfaW5kZXg6MSxjaHVua19jb3VudDozfX0sJzIvNeuyiOynuCDrqqnssKjrpbwg7JqU7JW97ZWY6rOgIOyeiOyKteuLiOuLpC4gKDEvMyDqtazqsIQpJ10sXG4gICBbe3BoYXNlOidjaGFwdGVyX3N1bW1hcnknLHByb2dyZXNzOntjaHVua19jb3VudDoxfX0sJ+uqqeywqOulvCDsmpTslb3tlZjqs6Ag7J6I7Iq164uI64ukLiddLFxuICAgW3twaGFzZTonY2hhcHRlcl9yZWR1Y2luZycscHJvZ3Jlc3M6e2NoYXB0ZXJfaW5kZXg6MSxjaGFwdGVyX2NvdW50OjIsZ3JvdXBfaW5kZXg6MSxncm91cF9jb3VudDoyfX0sJzEvMuuyiOynuCDrqqnssKjsnZgg6rWs6rCEIOyalOyVveydhCDtlansuZjqs6Ag7J6I7Iq164uI64ukLiAoMS8yIOustuydjCknXSxcbiAgIFt7cGhhc2U6J3JlZHVjaW5nJyxwcm9ncmVzczp7fX0sJ+uqqeywqOuzhCDsmpTslb3snYQg66qo7Jy86rOgIOyeiOyKteuLiOuLpC4nXSxcbiAgIFt7cGhhc2U6J3N1bW1hcnknfSwn66qo65OgIOuqqeywqOydmCDrgrTsmqnsnYQg7KKF7ZWp7ZW0IOyghOyytCDsmpTslb3snYQg7J6R7ISx7ZWY6rOgIOyeiOyKteuLiOuLpC4nXSxcbiAgIFt7cGhhc2U6J3NhdmluZyd9LCfsoITssrQg7JqU7JW97J2EIOyggOyepe2VmOqzoCDsnojsirXri4jri6QuJ10sXG4gICBbe3BoYXNlOid3YWl0aW5nX3Jlc291cmNlJ30sJ+yghOyytCDsmpTslb0g66qo64247J2EIOykgOu5hO2VmOuptCDsnpDrj5nsnLzroZwg7J207Ja07IScIOyekeyEse2VqeuLiOuLpC4nXSxcbiAgIFt7cGhhc2U6J3Vua25vd24nfSwn7KCE7LK0IOyalOyVvSDsnpHshLHtlZjqs6Ag7J6I7Iq164uI64ukLiddLFxuICBdO1xuICBmb3IoY29uc3QgW2V4dHJhLHRleHRdIG9mIHByb2dyZXNzKXthd2FpdCBzZXQoe3N0YXR1czoncnVubmluZycsYXZhaWxhYmxlOmZhbHNlLC4uLmV4dHJhfSk7YXdhaXQgZXhwZWN0KHN0YXR1cykudG9IYXZlVGV4dCh0ZXh0PT09J+yghOyytCDsmpTslb0g7J6R7ISx7ZWY6rOgIOyeiOyKteuLiOuLpC4nPyfsoITssrQg7JqU7JW97J2EIOyekeyEse2VmOqzoCDsnojsirXri4jri6QuJzp0ZXh0KTthd2FpdCBleHBlY3QoYmFkZ2UpLnRvSGF2ZVRleHQoJ+yekeyEsSDspJEnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3VtbWFyeS1jYW5jZWwnKSkudG9CZVZpc2libGUoKTt9XG4gIGF3YWl0IHNldCh7c3RhdHVzOidxdWV1ZWQnLGF2YWlsYWJsZTpmYWxzZX0pO2F3YWl0IGV4cGVjdChiYWRnZSkudG9IYXZlVGV4dCgn64yA6riwIOykkScpO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZVRleHQoJ+yghOyytCDsmpTslb3snYQg7J6R7ISx7ZWgIOywqOuhgOulvCDquLDri6Trpqzqs6Ag7J6I7Iq164uI64ukLicpO1xuICAvLyDst6jshowg7ISx6rO1LCDqt7jri6TsnYwg6rGw67aA65CcIOy3qOyGjOuKlCDsg4Htg5wg7KSE7JeQIOyYpOulmOulvCDrs7Tsnbjri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI3N1bW1hcnktY2FuY2VsJykuY2xpY2soKTthd2FpdCBleHBlY3QoYmFkZ2UpLnRvSGF2ZVRleHQoJ+y3qOyGjOuQqCcpO2F3YWl0IGV4cGVjdChidXR0b24pLnRvSGF2ZVRleHQoJ+yghOyytCDsmpTslb0g64uk7IucIOyLnOuPhCcpO1xuICBhd2FpdCBzZXQoe3N0YXR1czoncnVubmluZycsYXZhaWxhYmxlOmZhbHNlLHBvc3RFcnJvcjon7ZWp7ISxIOy3qOyGjCDqsbDrtoAnfSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VtbWFyeS1jYW5jZWwnKS5jbGljaygpO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZVRleHQoJ+2VqeyEsSDst6jshowg6rGw67aAJyk7YXdhaXQgZXhwZWN0KHN0YXR1cykudG9IYXZlQ2xhc3MoL2Vycm9yLyk7XG4gIC8vIOyYmyDshKTsoJXsl5DshJzsnZgg7Iuk7YyoLCDrp4ntnowg7J207JygLCDsnpDsm5Ag7KCV67O0IOyXhuydjCwgR0VUIOyLpO2MqC5cbiAgYXdhaXQgc2V0KHtzdGF0dXM6J2ZhaWxlZCcsYXZhaWxhYmxlOmZhbHNlLHJlcXVlc3RfY29uZmlnX2N1cnJlbnQ6ZmFsc2V9KTthd2FpdCBleHBlY3Qoc3RhdHVzKS50b0hhdmVUZXh0KCfsnbTsoIQg7JqU7JW9IOuwqeyLneyXkOyEnCDsi6TtjKjtlojsirXri4jri6QuIOyDiCDsoITssrQg7JqU7JW9IOuwqeyLneycvOuhnCDri6Tsi5wg7IOd7ISx7ZW07KO87IS47JqULicpO2F3YWl0IGV4cGVjdChiYWRnZSkudG9IYXZlVGV4dCgn7J6R7ISxIOyLpO2MqCcpO1xuICBhd2FpdCBzZXQoe3N0YXR1czoncXVldWVkJyxhdmFpbGFibGU6ZmFsc2UsYmxvY2tlZF9yZWFzb246J0NPTkZJR19DSEFOR0VEJ30pO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZVRleHQoJ+yalOyVvSDshKTsoJXsnbQg67CU64CM7JeI7Iq164uI64ukLiDsp4Ttlokg7KSR7J24IOyalOyVveydhCDst6jshoztlZwg65KkIOuLpOyLnCDsmpTssq3tlbTso7zshLjsmpQuJyk7XG4gIGF3YWl0IHNldCh7c3RhdHVzOidxdWV1ZWQnLGF2YWlsYWJsZTpmYWxzZSxibG9ja2VkX3JlYXNvbjonQ0hBUFRFUlNfUkVRVUlSRUQnfSk7YXdhaXQgZXhwZWN0KHN0YXR1cykudG9IYXZlVGV4dCgn66qp7LCo7JmAIOygnOuqqeydtCDspIDruYTrkJjrqbQg7KCE7LK0IOyalOyVveydhCDsnpHshLHtlanri4jri6QuJyk7XG4gIGF3YWl0IHNldCh7c3RhdHVzOid1bmF2YWlsYWJsZScsYXZhaWxhYmxlOmZhbHNlLHJlc291cmNlOnthdmFpbGFibGU6ZmFsc2UscmVhc29uOiftlanshLEg7JqU7JW9IOuqqOuNuCDsl4bsnYwnfX0pO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvQ29udGFpblRleHQoJyDCtyDtlanshLEg7JqU7JW9IOuqqOuNuCDsl4bsnYwnKTthd2FpdCBleHBlY3QoYnV0dG9uKS50b0JlRGlzYWJsZWQoKTtcbiAgYXdhaXQgc2V0KHtnZXRFcnJvcjon7ZWp7ISxIOyalOyVvSDsobDtmowg7Jik66WYJ30pO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvQ29udGFpblRleHQoJ+2VqeyEsSDsmpTslb0g7KGw7ZqMIOyYpOulmCcpO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZUNsYXNzKC9lcnJvci8pO1xuICAvLyDtmozqt4AgRjEwOiDsmpTssq0g7Jik66WY64qUIO2YvOyekCDrs7TsnbTrqbAsIOydtOyghCDsnZHri7XsnZgg7J6Q7JuQIOyCrOycoOqwgCDrkqTsl5Ag67aZ7KeAIOyViuuKlOuLpC5cbiAgYXdhaXQgZXhwZWN0KHN0YXR1cykubm90LnRvQ29udGFpblRleHQoJ+2VqeyEsSDsmpTslb0g66qo6424IOyXhuydjCcpO1xuICAvLyDspIDruYTrkJwg7JqU7JW9LCDrgqHsnYAg7JqU7JW9LCDsoIDsnqUg7JWIIO2VnCDstIjslYgg7JWI64K0LlxuICBhd2FpdCBzZXQoe3N0YXR1czonY29tcGxldGVkJyxhdmFpbGFibGU6dHJ1ZSxzb3VyY2VfcmV2aXNpb246cmV2LHJlc3VsdDp7c3VtbWFyeTon7ZWp7ISxIOyghOyytCDsmpTslb0nfX0pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyN3aG9sZS1zdW1tYXJ5LWNvbnRlbnQnKSkudG9IYXZlVGV4dCgn7ZWp7ISxIOyghOyytCDsmpTslb0nKTthd2FpdCBleHBlY3QoYmFkZ2UpLnRvSGF2ZVRleHQoJ+ykgOu5hCDsmYTro4wnKTthd2FpdCBleHBlY3QoYnV0dG9uKS50b0JlRGlzYWJsZWQoKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjd2hvbGUtc3VtbWFyeS12ZXJzaW9uJykpLnRvSGF2ZVRleHQoJ+yekOuPmSDsg53shLEg7LSI7JWIOiDsm5DrrLjqs7wg64yA7KGw7ZW07KO87IS47JqULicpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJy5zZWdtZW50IHRleHRhcmVhJykuZmlyc3QoKS5maWxsKCfsmpTslb0g7ZmU66m07J2YIOuvuOyggOyepSDsiJjsoJUnKTthd2FpdCBleHBlY3QoYmFkZ2UpLnRvSGF2ZVRleHQoJ+yggOyepeuzuCDquLDspIAgwrcg66+47KCA7J6lIOyImOyglSDsnojsnYwnKTthd2FpdCBleHBlY3Qoc3RhdHVzKS50b0NvbnRhaW5UZXh0KCfsoIDsnqXrkJjsp4Ag7JWK7J2AIOyekOuniSDsiJjsoJXsnYAg67CY7JiB65CY7KeAIOyViuyKteuLiOuLpCcpO1xuICBwYWdlLl9fZGlhbG9nPWQ9PmQuYWNjZXB0KCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjY2FuY2VsJykuY2xpY2soKTtcbiAgYXdhaXQgc2V0KHtzdGF0dXM6J2NvbXBsZXRlZCcsYXZhaWxhYmxlOnRydWUsc291cmNlX3JldmlzaW9uOnJldis1LGZyZXNobmVzczonc3RhbGUnLHJlc3VsdDp7c3VtbWFyeTon7Jik656Y65CcIOyalOyVvSd9fSk7YXdhaXQgZXhwZWN0KGJhZGdlKS50b0hhdmVUZXh0KCfqsLHsi6Ag7ZWE7JqUJyk7YXdhaXQgZXhwZWN0KHN0YXR1cykudG9Db250YWluVGV4dCgn7ZiE7J6sIOyggOyepeuzuOycvOuhnCDqsLHsi6DsnbQg7ZWE7JqU7ZWp64uI64ukJyk7YXdhaXQgZXhwZWN0KGJ1dHRvbikudG9IYXZlVGV4dCgn7KCE7LK0IOyalOyVvSDqsLHsi6AnKTtcbiAgLy8g7ZiE7J6sIOyalOyVveydtCDsl4bsnLzrqbQg7KCA7J6l65CcIOu2hOyEneydmCDqs7zqsbAg7JqU7JW97J2EIOuztOyduOuLpC5cbiAgYW5hbHlzaXM9e3N0YXR1czonY29tcGxldGVkJyxhdmFpbGFibGU6dHJ1ZSxrbTEwMV9yZWFkeTp0cnVlLHNvdXJjZV9yZXZpc2lvbjpyZXYscmVzb3VyY2U6e2F2YWlsYWJsZTp0cnVlfSxyZXN1bHQ6e2FuYWx5c2lzX2lkOidvbGQnLHN1bW1hcnk6J+qzvOqxsCDrtoTshJ0g7JqU7JW9JyxjaGFwdGVyczpbe2lkOidjaGFwdGVyLTAwMScsdGl0bGU6J+uqqeywqCcsc3RhcnRfbXM6MCxlbmRfbXM6MTAwMCxvd25lZF9zZWdtZW50X2lkczpbaWRzWzBdXX1dfX07XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PkFuYWx5c2lzVUkucmVmcmVzaCgpKTthd2FpdCBzZXQoe3N0YXR1czondW5hdmFpbGFibGUnLGF2YWlsYWJsZTpmYWxzZX0pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyN3aG9sZS1zdW1tYXJ5LWNvbnRlbnQnKSkudG9IYXZlVGV4dCgn6rO86rGwIOu2hOyEnSDsmpTslb0nKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjd2hvbGUtc3VtbWFyeS12ZXJzaW9uJykpLnRvSGF2ZVRleHQoJ+qzvOqxsCDsoIDsnqUg7JqU7JW9IMK3IO2YhOyerCDsoIDsnqUg7J6Q66eJIOq4sOykgCcpO1xuICAvLyDsg53shLE6IOqxsOu2gCDtm4Qg64yA6riwLiDsmpTssq0g7KSRIOyEoO2DneydtCDrsJTrgIzrqbQg64qm7J2AIOydkeuLteydgCDrsoTrprDri6QuXG4gIGF3YWl0IHNldCh7c3RhdHVzOidmYWlsZWQnLGF2YWlsYWJsZTpmYWxzZSxwb3N0RXJyb3I6J+2VqeyEsSDsg53shLEg6rGw67aAJ30pO2F3YWl0IGJ1dHRvbi5jbGljaygpO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZVRleHQoJ+2VqeyEsSDsg53shLEg6rGw67aAJyk7XG4gIHN1bW1hcnkucG9zdEVycm9yPW51bGw7YXdhaXQgYnV0dG9uLmNsaWNrKCk7YXdhaXQgZXhwZWN0KGJhZGdlKS50b0hhdmVUZXh0KCfrjIDquLAg7KSRJyk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9Pntjb25zdCBzPXN0YXRlLnNlbGVjdGVkO2xldCByZWxlYXNlO2NvbnN0IGY9d2luZG93LmZldGNoO3dpbmRvdy5mZXRjaD0oLi4uYSk9Pm5ldyBQcm9taXNlKHI9PntyZWxlYXNlPSgpPT5yKGYoLi4uYSkpO30pO1dob2xlU3VtbWFyeVVJLnN5bmMoKTtjb25zdCBwPWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNzdW1tYXJ5LWdlbmVyYXRlJyk7XG4gICBkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjc3VtbWFyeS1nZW5lcmF0ZScpLmRpc2FibGVkPWZhbHNlO3AuY2xpY2soKTtzdGF0ZS5zZWxlY3RlZD0ncmV2aWV3LWInO1dob2xlU3VtbWFyeVVJLnN5bmMoKTtyZWxlYXNlPy4oKTt3aW5kb3cuZmV0Y2g9Zjthd2FpdCBuZXcgUHJvbWlzZShyPT5zZXRUaW1lb3V0KHIsMjAwKSk7c3RhdGUuc2VsZWN0ZWQ9cztXaG9sZVN1bW1hcnlVSS5zeW5jKCk7cmV0dXJuIHRydWU7fSkpLnRvQmUodHJ1ZSk7XG4gIGV4cGVjdChjYWxscy5sZW5ndGgpLnRvQmVHcmVhdGVyVGhhbk9yRXF1YWwoNCk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgc3RydWN0dXJhbCBlZGl0b3I6IHJlZmxvdywgdmFsaWRhdGlvbiwgc3RhbGUgcHJldmlld3MsIHF1YWxpdHkgc3VnZ2VzdGlvbnMsIGdhcHMgYW5kIGhpc3RvcnkgY2FwICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBsZXQgcmVmbG93PW51bGwsaG9sZFNvdXJjZT1udWxsLHJlbGVhc2U7XG4gY29uc3Qgc2V0dXA9YXN5bmMgcGFnZT0+e1xuICBob2xkU291cmNlPW5ldyBQcm9taXNlKHI9PnJlbGVhc2U9cik7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvcmV2aWV3LWEvc291cmNlJyxhc3luYyByPT57aWYoaG9sZFNvdXJjZSlhd2FpdCBob2xkU291cmNlO3JldHVybiByLmNvbnRpbnVlKCk7fSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9yZWZsb3cnLGFzeW5jIHI9Pntjb25zdCBib2R5PXIucmVxdWVzdCgpLnBvc3REYXRhSlNPTigpO2NvbnN0IHZhbHVlPXR5cGVvZiByZWZsb3c9PT0nZnVuY3Rpb24nP2F3YWl0IHJlZmxvdyhib2R5KTpyZWZsb3c7cmV0dXJuIHZhbHVlLnN0YXR1cz9yLmZ1bGZpbGwoe3N0YXR1czp2YWx1ZS5zdGF0dXMsanNvbjp7ZGV0YWlsOnZhbHVlLmRldGFpbH19KTpyLmZ1bGZpbGwoe2pzb246dmFsdWV9KTt9KTtcbiAgLy8gcmV2aWV3LWI6IOynp+ydgMK36ri0wrfruaDrpbjCt+uwmOuztcK36rK57LmY64qUIOyekOunieqzvCDslZ7rkqQg6rO167CxIOq1rOqwhC5cbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy9yZXZpZXctYi9zdWJ0aXRsZXMnLGFzeW5jIHI9PntpZihyLnJlcXVlc3QoKS5tZXRob2QoKSE9PSdHRVQnKXJldHVybiByLmNvbnRpbnVlKCk7Y29uc3QgcmVzPWF3YWl0IHIuZmV0Y2goKSxkPWF3YWl0IHJlcy5qc29uKCk7Y29uc3QgYmFzZT1kLnNlZ21lbnRzWzBdO1xuICAgY29uc3QgY3VlPShpLHN0YXJ0LGVuZCx0ZXh0KT0+KHsuLi5iYXNlLGlkOmQuc2VnbWVudHNbaV0uaWQsc2VxdWVuY2U6aSsxLHN0YXJ0LGVuZCxzYXZlZF90ZXh0OnRleHQsb3JpZ2luYWxfdGV4dDp0ZXh0LHNvdXJjZV9pZHM6dW5kZWZpbmVkfSk7XG4gICBkLnNlZ21lbnRzPVtjdWUoMCwxMiwxMi41LCfsp6fsnYwnKSxjdWUoMSwxMywyMiwn7JWE7KO8IOq4tCDtkZzsi5wg7Iuc6rCE7J2EIOqwgOynhCDsnpDrp4nsnoXri4jri6QnKSxjdWUoMiwyMiwyMywn7J287J207IK87IKs7Jik7Jyh7Lmg7YyU6rWs7Iut7J287J207IK87IKs7Jik7Jyh7Lmg7YyU6rWs7Iut7J287J207IK8JyksY3VlKDMsMjMsMjUsJ+qwmeydgCDrrLjqtawg67CY67O1IO2ZleyduCcpLGN1ZSg0LDI1LjUsMjcsJ+qwmeydgCDrrLjqtawg67CY67O1IO2ZleyduCcpLGN1ZSg1LDI4LDMwLCfqsrnsuZjsp4Ag7JWK64qUIOyekOuniScpLGN1ZSg2LDQwLDQyLCfqs7XrsLEg65KkIOyekOuniScpXTtcbiAgIHJldHVybiByLmZ1bGZpbGwoe2pzb246ZH0pO30pO1xuIH07XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHR9PWF3YWl0IG9wZW4oJ3JldmlldycsdGhlbWUse3NldHVwfSk7XG4gdHJ5e1xuICBjb25zdCBkaWFsb2dCdXR0b249bmFtZT0+cGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0nKS5nZXRCeVJvbGUoJ2J1dHRvbicse25hbWUsZXhhY3Q6dHJ1ZX0pO1xuICBjb25zdCBhcHBseT0oKT0+ZGlhbG9nQnV0dG9uKCftmZXsnbjtlZjqs6Ag7LSI7JWI7JeQIOyggeyaqScpLmNsaWNrKCk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2VkaXQnKS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon6rWs6rCEIO2OuOynkSDsi6Ttlokg7Leo7IaMJyxleGFjdDp0cnVlfSkpLnRvQmVEaXNhYmxlZCgpO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e1NlZ21lbnRFZGl0b3IudW5kbygpO3JldHVybiBzdGF0ZS5yZXN1bHQuc2VnbWVudHMubGVuZ3RoO30pKS50b0JlKDI0KTtcbiAgLy8g7J6Q64+ZIOygleumrDog6rKA7YagIOqyveqzoOyZgCDtlajqu5gg7KCB7JqpLCDrr7jsoIHsmqksIOyalOyyrSDsmKTrpZgsIOyemOuqu+uQnCDqsrDqs7wsIOyalOyyrSDspJEg7IiY7KCVLlxuICBjb25zdCBpZHM9YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+c3RhdGUucmVzdWx0LnNlZ21lbnRzLm1hcChzPT5zLmlkKSk7XG4gIHJlZmxvdz1ib2R5PT4oe25vdGU6J+2VqeyEsSDsoJXrpqwg6rKw6rO8JyxyZXBvcnQ6e2FwcGxpZWQ6dHJ1ZSxuZWVkc19yZXZpZXc6dHJ1ZX0sc2VnbWVudHM6W3suLi5ib2R5LnNlZ21lbnRzWzBdLGVuZDpib2R5LnNlZ21lbnRzWzFdLmVuZCx0ZXh0OmJvZHkuc2VnbWVudHNbMF0udGV4dCsnICcrYm9keS5zZWdtZW50c1sxXS50ZXh0LHNhdmVkX3RleHQ6Ym9keS5zZWdtZW50c1swXS50ZXh0KycgJytib2R5LnNlZ21lbnRzWzFdLnRleHQsc291cmNlX2lkczpbaWRzWzBdLGlkc1sxXV0sX2NoYW5nZWQ6dHJ1ZX0sLi4uYm9keS5zZWdtZW50cy5zbGljZSgyKS5tYXAocz0+KHsuLi5zLHNhdmVkX3RleHQ6cy50ZXh0fSkpXX0pO1xuICBjb25zdCB0aWR5PXBhZ2UuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifsnpDrp4kg7J6Q64+ZIOygleumrCcsZXhhY3Q6dHJ1ZX0pO1xuICBhd2FpdCB0aWR5LmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQtZGlhbG9nW29wZW5dIFtyb2xlPXN0YXR1c10nKSkudG9IYXZlVGV4dCgn7ZWp7ISxIOygleumrCDqsrDqs7wnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gLmVkaXQtcHJldmlldycpKS50b0NvbnRhaW5UZXh0KCfsoJXrpqzqsIAg7Ja066Ck7JuMJyk7YXdhaXQgYXBwbHkoKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjc3VidGl0bGUtcm93cyAuc2VnbWVudCcpKS50b0hhdmVDb3VudCgyMyk7XG4gIC8vIO2ajOq3gCBGNTog7KCB7Jqp7ZWY66m0IO2WieydtCDri6Tsi5wg6re466Ck7KeE64ukLiDtgqTrs7Trk5wg7LSI7KCQ7J2AIDxib2R5PiDqsIAg7JWE64uI6528IOyImOygle2VnCDsnpDrp4nsl5Ag64Ko64qU64ukLlxuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+ZG9jdW1lbnQuYWN0aXZlRWxlbWVudC5jbG9zZXN0KCcuc2VnbWVudCcpPy5kYXRhc2V0LnNlZ21lbnQpKS50b0JlKGlkc1swXSk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon6rWs6rCEIO2OuOynkSDsi6Ttlokg7Leo7IaMJyxleGFjdDp0cnVlfSkpLnRvQmVFbmFibGVkKCk7YXdhaXQgcGFnZS5nZXRCeVJvbGUoJ2J1dHRvbicse25hbWU6J+q1rOqwhCDtjrjsp5Eg7Iuk7ZaJIOy3qOyGjCcsZXhhY3Q6dHJ1ZX0pLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLnNlZ21lbnQnKSkudG9IYXZlQ291bnQoMjQpO2F3YWl0IHRvYXN0KHBhZ2UsJ+yLpO2WiSDst6jshoztlojsirXri4jri6QnKTtcbiAgcmVmbG93PXtub3RlOifsoJXrpqztlaAg6rWs6rCE7J20IOyXhuyKteuLiOuLpC4nLHJlcG9ydDp7YXBwbGllZDpmYWxzZX0sc2VnbWVudHM6W119O2F3YWl0IHRpZHkuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gW3JvbGU9c3RhdHVzXScpKS50b0hhdmVUZXh0KCfsoJXrpqztlaAg6rWs6rCE7J20IOyXhuyKteuLiOuLpC4nKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gLmVkaXQtcHJldmlldycpKS50b0hhdmVDb3VudCgwKTthd2FpdCBkaWFsb2dCdXR0b24oJ+uLq+q4sCcpLmNsaWNrKCk7XG4gIHJlZmxvdz17c3RhdHVzOjUwMyxkZXRhaWw6J+2VqeyEsSDsoJXrpqwg7Iuk7YyoJ307YXdhaXQgdGlkeS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSBbcm9sZT1zdGF0dXNdJykpLnRvSGF2ZVRleHQoJ+2VqeyEsSDsoJXrpqwg7Iuk7YyoJyk7YXdhaXQgZGlhbG9nQnV0dG9uKCfri6vquLAnKS5jbGljaygpO1xuICBjb25zdCBpbnZhbGlkPWFzeW5jKHNlZ21lbnRzLG1lc3NhZ2UpPT57cmVmbG93PXtub3RlOifqsoDsgqwnLHJlcG9ydDp7YXBwbGllZDp0cnVlfSxzZWdtZW50c307YXdhaXQgdGlkeS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSBbcm9sZT1hbGVydF0nKSkudG9Db250YWluVGV4dChtZXNzYWdlKTthd2FpdCBkaWFsb2dCdXR0b24oJ+uLq+q4sCcpLmNsaWNrKCk7fTtcbiAgY29uc3Qgcz0oaWQsc3RhcnQsZW5kLHRleHQ9J+usuOq1rCcpPT4oe2lkLHN0YXJ0LGVuZCxzYXZlZF90ZXh0OnRleHQsb3JpZ2luYWxfdGV4dDp0ZXh0LHNvdXJjZV9pZHM6W2lkXX0pO1xuICBhd2FpdCBpbnZhbGlkKFtdLCfstZzshowgMeqwnCcpO2F3YWl0IGludmFsaWQoW3MoJ2EnLDEsMSldLCfsi5zqsIQg7Jet7KCEJyk7YXdhaXQgaW52YWxpZChbcygnYScsMCwxKSxzKCdhJywyLDMpXSwn7Iuc6rCEIOyXreyghCcpO2F3YWl0IGludmFsaWQoW3MoJ2EnLDAsOTkpXSwn7JiB7IOBIOq4uOydtCDstIjqs7wnKTtcbiAgYXdhaXQgaW52YWxpZChbcygnYScsMCwxLCcgICcpXSwn66y46rWs6rCAIOu5hOyXiOqxsOuCmCcpO2F3YWl0IGludmFsaWQoW3MoJ2EnLDAsMSwn65GQXFxuXFxu7KSEJyldLCfruYgg7KSEJyk7YXdhaXQgaW52YWxpZChbcygnYScsMCwxKSxzKCdiJyw1LDYpLHMoJ2MnLDIsMyldLCcwMDPrsogg7J6Q66eJ7J2YIOyLnOyekSDsi5zqsIHsnbQg7JWe7ISgIOyekOunieuztOuLpCDsnbTrpoXri4jri6QnKTtcbiAgLy8g7ZqM6reAIEY5OiDqsrnsuagg6rGw67aAIOusuOq1rOuKlCDsi5zqsIQg7IiY7KCV66eM7J20IOyVhOuLiOudvCDsnpDrj5kg7KCV66aswrfrs5HtlanCt+u2hO2VoOyXkOuPhCDrp57ripQg6rO17JqpIOusuOq1rOuLpC5cbiAgYXdhaXQgaW52YWxpZChBcnJheS5mcm9tKHtsZW5ndGg6OH0sKF8saSk9Pih7Li4ucygnbycraSwwLDEwKSxfY2hhbmdlZDppPT09MH0pKSwn6rK57LmY64qUIOyekOunieydtCDsnojslrQg67OA6rK97J2AIOyggeyaqeuQmOyngCDslYrslZjsirXri4jri6QnKTtcbiAgbGV0IHJlbGVhc2VSZWZsb3c7cmVmbG93PWFzeW5jIGJvZHk9Pnthd2FpdCBuZXcgUHJvbWlzZShyPT5yZWxlYXNlUmVmbG93PXIpO3JldHVybiB7bm90ZTon64qm7J2AIOqysOqzvCcscmVwb3J0OnthcHBsaWVkOnRydWV9LHNlZ21lbnRzOmJvZHkuc2VnbWVudHMubWFwKHg9Pih7Li4ueCxzYXZlZF90ZXh0OngudGV4dH0pKX07fTtcbiAgYXdhaXQgdGlkeS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gW3JvbGU9c3RhdHVzXScpKTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57Y29uc3QgdD1kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcuc2VnbWVudCB0ZXh0YXJlYScpO3QudmFsdWU9J+ygleumrCDspJEg67CU64CQIOy0iOyViCc7dC5kaXNwYXRjaEV2ZW50KG5ldyBFdmVudCgnaW5wdXQnLHtidWJibGVzOnRydWV9KSk7fSk7cmVsZWFzZVJlZmxvdygpO1xuICBhd2FpdCBwYWdlLndhaXRGb3JUaW1lb3V0KDMwMCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQtZGlhbG9nW29wZW5dIFtyb2xlPXN0YXR1c10nKSkudG9IYXZlVGV4dCgn7J6Q66eJIOq1rOqwhOydhCDsoJXrpqztlZjqs6Ag7J6I7Iq164uI64ukLicpO2F3YWl0IGRpYWxvZ0J1dHRvbign64ur6riwJykuY2xpY2soKTtcbiAgLy8g7YKk67O065Oc66eM7Jy866GcIOuzke2VqTog66mU64m0IO2VreuqqeyXkOyEnCBFbnRlciwg7ZmV7J247JeQ7IScIEVudGVyLCDstIjsoJDsnYAg7ZWp7LmcIOyekOunieycvOuhnC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VidGl0bGUtcm93cyAuc2VnbWVudCcpLm50aCgzKS5sb2NhdG9yKCcuc2VnbWVudC1tZW51IHN1bW1hcnknKS5mb2N1cygpO2F3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ0VudGVyJyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VidGl0bGUtcm93cyAuc2VnbWVudCcpLm50aCgzKS5sb2NhdG9yKCcuc2VnbWVudC1tZW51JykuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifri6TsnYzqs7wg67OR7ZWpJyxleGFjdDp0cnVlfSkuZm9jdXMoKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFbnRlcicpO1xuICBhd2FpdCBkaWFsb2dCdXR0b24oJ+2ZleyduO2VmOqzoCDstIjslYjsl5Ag7KCB7JqpJykuZm9jdXMoKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFbnRlcicpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNzdWJ0aXRsZS1yb3dzIC5zZWdtZW50JykpLnRvSGF2ZUNvdW50KDIzKTtcbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntjb25zdCByb3c9ZG9jdW1lbnQuYWN0aXZlRWxlbWVudC5jbG9zZXN0KCcuc2VnbWVudCcpO3JldHVybiByb3cmJlsuLi5kb2N1bWVudC5xdWVyeVNlbGVjdG9yQWxsKCcjc3VidGl0bGUtcm93cyAuc2VnbWVudCcpXS5pbmRleE9mKHJvdyk7fSkpLnRvQmUoMyk7XG4gIGF3YWl0IHBhZ2UuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifqtazqsIQg7Y647KeRIOyLpO2WiSDst6jshownLGV4YWN0OnRydWV9KS5mb2N1cygpO2F3YWl0IHBhZ2Uua2V5Ym9hcmQucHJlc3MoJ0VudGVyJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLnNlZ21lbnQnKSkudG9IYXZlQ291bnQoMjQpO1xuICAvLyDtmozqt4AgRjY6IOyLpO2WiSDst6jshozripQg7J6Q6riwIOuyhO2KvOydhCDri6Tsi5wg6re466aw64ukLiDrjZQg7Leo7IaM7ZWgIOqyg+ydtCDsl4bsnLzrqbQg7LSI7KCQ7J2AIOyyqyDsnpDrp4nsnLzroZwuXG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5hY3RpdmVFbGVtZW50Lm1hdGNoZXMoJyNzdWJ0aXRsZS1yb3dzIC5zZWdtZW50IHRleHRhcmVhJykpKS50b0JlKHRydWUpO1xuICAvLyDstIjslYjsnbQg67CU64CM6riwIOyghOyXkCDrp4zrk6Ag66+466as67O06riw64qUIOyggeyaqeydhCDqsbDrtoDtlZzri6QuXG4gIGNvbnN0IGZpcnN0PXBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLnNlZ21lbnQnKS5maXJzdCgpO2F3YWl0IGZpcnN0LmxvY2F0b3IoJy5zZWdtZW50LW1lbnUgc3VtbWFyeScpLmNsaWNrKCk7YXdhaXQgZmlyc3QubG9jYXRvcignLnNlZ21lbnQtbWVudScpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon64uk7J2M6rO8IOuzke2VqScsZXhhY3Q6dHJ1ZX0pLmNsaWNrKCk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntjb25zdCB0PWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3JBbGwoJy5zZWdtZW50IHRleHRhcmVhJylbMV07dC52YWx1ZT0n66+466as67O06riwIO2bhCDrsJTrgJAg66y46rWsJzt0LmRpc3BhdGNoRXZlbnQobmV3IEV2ZW50KCdpbnB1dCcse2J1YmJsZXM6dHJ1ZX0pKTt9KTthd2FpdCBhcHBseSgpO2F3YWl0IHRvYXN0KHBhZ2UsJ+2OuOynkSDrgrTsmqnsnbQg67CU64CM7JeI7Iq164uI64ukJyk7YXdhaXQgZGlhbG9nQnV0dG9uKCfri6vquLAnKS5jbGljaygpO1xuICAvLyDsoIDsnqUg7KSRwrftlZzquIAg7KGw7ZWpIOykkeyXkOuKlCDqtazsobAg7Y647KeR7J2EIOunieuKlOuLpC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJ1c3k9dHJ1ZTt9KTthd2FpdCBmaXJzdC5sb2NhdG9yKCcuc2VnbWVudC1tZW51JykuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifsi5zqsIQg7IiY7KCVJyxleGFjdDp0cnVlfSkuY2xpY2soKTthd2FpdCB0b2FzdChwYWdlLCfsiJjsoJUg66qo65Oc7JeQ7IScIOyggOyepeydtCDrgZ3rgpwg7ZuEJyk7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmJ1c3k9ZmFsc2U7fSk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcuc2VnbWVudCB0ZXh0YXJlYScpLmRhdGFzZXQuY29tcG9zaW5nPSd0cnVlJzt9KTthd2FpdCBmaXJzdC5sb2NhdG9yKCcuc2VnbWVudC1tZW51JykuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifsi5zqsIQg7IiY7KCVJyxleGFjdDp0cnVlfSkuY2xpY2soKTthd2FpdCB0b2FzdChwYWdlLCftlZzquIAg7J6F66Cl7J2EIOyZhOujjO2VnCDrkqQnKTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57ZGVsZXRlIGRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJy5zZWdtZW50IHRleHRhcmVhJykuZGF0YXNldC5jb21wb3Npbmc7fSk7XG4gIC8vICftmITsnqwg7JiB7IOBIOyLnOqwgSDsgqzsmqknIOydgCDsmIHsg4HsnbQg67aI65+s7JmA7KC47JW8IO2VnOuLpC4g6re4IOuSpCDsubjsnYQg7LGE7Jqw6rOgIOuCoeydgCDrr7jrpqzrs7TquLDrpbwg7KeA7Jq064ukLlxuICBhd2FpdCBmaXJzdC5sb2NhdG9yKCcuc2VnbWVudC1tZW51JykuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifsi5zqsIQg7IiY7KCVJyxleGFjdDp0cnVlfSkuY2xpY2soKTthd2FpdCBkaWFsb2dCdXR0b24oJ+yLnOqwhCDsiJjsoJUg66+466as67O06riwJykuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gLmVkaXQtcHJldmlldycpKS50b0hhdmVDb3VudCgxKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gLmVkaXQtZmllbGQnKS5maXJzdCgpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7ZiE7J6sIOyYgeyDgSDsi5zqsIEg7IKs7JqpJ30pLmNsaWNrKCk7YXdhaXQgdG9hc3QocGFnZSwn7JiB7IOB7J2EIOuovOyggCDrtojrn6zsmYDso7zshLjsmpQnKTtcbiAgcmVsZWFzZSgpO2hvbGRTb3VyY2U9bnVsbDthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI3Jldmlldy12aWRlbycpLnJlYWR5U3RhdGU+PTEpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjcmV2aWV3LXZpZGVvJykuY3VycmVudFRpbWU9MS4yNTt9KTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gLmVkaXQtZmllbGQnKS5maXJzdCgpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7ZiE7J6sIOyYgeyDgSDsi5zqsIEg7IKs7JqpJ30pLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UuZ2V0QnlSb2xlKCd0ZXh0Ym94Jyx7bmFtZTon7Iuc7J6RIOyLnOqwgScsZXhhY3Q6dHJ1ZX0pKS50b0hhdmVWYWx1ZSgnMDA6MDA6MDEuMjUwJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQtZGlhbG9nW29wZW5dIC5lZGl0LXByZXZpZXcnKSkudG9IYXZlQ291bnQoMCk7XG4gIGF3YWl0IGRpYWxvZ0J1dHRvbign7Iuc6rCEIOyImOyglSDrr7jrpqzrs7TquLAnKS5jbGljaygpO2F3YWl0IGFwcGx5KCk7XG4gIC8vIOyduOygkSDqs7XrsLEg67KU7JyEIOuwliDstpTqsIDripQg6rGw67aA7ZWY6rOgLCDsu6TshJzqsIAg7JuA7KeB7J2066m0IOu2hO2VoCDrr7jrpqzrs7TquLDrpbwg7KeA7Jq064ukLlxuICBjb25zdCBzZWNvbmQ9cGFnZS5sb2NhdG9yKCcjc3VidGl0bGUtcm93cyAuc2VnbWVudCcpLm50aCgxKTthd2FpdCBzZWNvbmQubG9jYXRvcignLnNlZ21lbnQtbWVudSBzdW1tYXJ5JykuY2xpY2soKTthd2FpdCBzZWNvbmQubG9jYXRvcignLnNlZ21lbnQtbWVudScpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7JWe7JeQIOy2lOqwgCcsZXhhY3Q6dHJ1ZX0pLmNsaWNrKCk7XG4gIGF3YWl0IHBhZ2UuZ2V0QnlSb2xlKCd0ZXh0Ym94Jyx7bmFtZTon7LaU6rCA7ZWgIOyekOuniSDrrLjqtawnfSkuZmlsbCgn67KU7JyEIOuwlicpO2F3YWl0IHBhZ2UuZ2V0QnlSb2xlKCd0ZXh0Ym94Jyx7bmFtZTon7Iuc7J6RIOyLnOqwgScsZXhhY3Q6dHJ1ZX0pLmZpbGwoJzAwOjAwOjAwLjAwMCcpO2F3YWl0IGRpYWxvZ0J1dHRvbign7LaU6rCAIOuvuOumrOuztOq4sCcpLmNsaWNrKCk7YXdhaXQgdG9hc3QocGFnZSwn7J247KCRIOqzteuwsSDrspTsnIQg7JWI7Jy866GcJyk7YXdhaXQgZGlhbG9nQnV0dG9uKCfri6vquLAnKS5jbGljaygpO1xuICBhd2FpdCBzZWNvbmQubG9jYXRvcignLnNlZ21lbnQtbWVudScpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7J6Q66eJIOu2hO2VoCcsZXhhY3Q6dHJ1ZX0pLmNsaWNrKCk7Y29uc3QgYm94PXBhZ2UuZ2V0QnlSb2xlKCd0ZXh0Ym94Jyx7bmFtZTon7YWN7Iqk7Yq4IOu2hO2VoCDsnITsuZgnfSk7XG4gIGF3YWl0IGJveC5ldmFsdWF0ZShlPT57ZS5zZXRTZWxlY3Rpb25SYW5nZSg0LDQpO2UuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ2NsaWNrJykpO30pO2F3YWl0IHBhZ2UuZ2V0QnlSb2xlKCd0ZXh0Ym94Jyx7bmFtZTon67aE7ZWgIOyLnOqwgScsZXhhY3Q6dHJ1ZX0pLmZpbGwoJzAwOjAwOjAzLjUwMCcpO2F3YWl0IGRpYWxvZ0J1dHRvbign67aE7ZWgIOuvuOumrOuztOq4sCcpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQtZGlhbG9nW29wZW5dIC5lZGl0LXByZXZpZXcnKSkudG9IYXZlQ291bnQoMSk7XG4gIGF3YWl0IGJveC5ldmFsdWF0ZShlPT57ZS5zZXRTZWxlY3Rpb25SYW5nZSg2LDYpO2UuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ2tleXVwJykpO30pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSAuZWRpdC1wcmV2aWV3JykpLnRvSGF2ZUNvdW50KDApO2F3YWl0IGJveC5ldmFsdWF0ZShlPT5lLmRpc3BhdGNoRXZlbnQobmV3IEV2ZW50KCdzZWxlY3QnKSkpO2F3YWl0IGRpYWxvZ0J1dHRvbign64ur6riwJykuY2xpY2soKTtcbiAgLy8g7Iuk7ZaJIOy3qOyGjCDquLDroZ3snYAg6rWs7KGwIOyKpOuDheyIjyAzMOqwnOq5jOyngOunjCDrgqjquLTri6QuXG4gIGNvbnN0IGRlcHRoPWF3YWl0IHBhZ2UuZXZhbHVhdGUoYXN5bmMoKT0+e2ZvcihsZXQgaT0wO2k8MzI7aSsrKXtTZWdtZW50RWRpdG9yLnRpbWVFZGl0KHN0YXRlLnJlc3VsdC5zZWdtZW50c1syXS5pZCk7ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignLnNlZ21lbnQtZGlhbG9nW29wZW5dIC5zZWdtZW50LWFjdGlvblthcmlhLWxhYmVsPVwi7Iuc6rCEIOyImOyglSDrr7jrpqzrs7TquLBcIl0nKS5jbGljaygpO2RvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSAuZWRpdC1wcmV2aWV3IC5zZWdtZW50LWFjdGlvbicpLmNsaWNrKCk7fWxldCBuPTA7d2hpbGUoZG9jdW1lbnQucXVlcnlTZWxlY3RvcignW2FyaWEtbGFiZWw9XCLqtazqsIQg7Y647KeRIOyLpO2WiSDst6jshoxcIl0nKSYmIWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJ1thcmlhLWxhYmVsPVwi6rWs6rCEIO2OuOynkSDsi6Ttlokg7Leo7IaMXCJdJykuZGlzYWJsZWQpe2RvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJ1thcmlhLWxhYmVsPVwi6rWs6rCEIO2OuOynkSDsi6Ttlokg7Leo7IaMXCJdJykuY2xpY2soKTtuKys7aWYobj40MClicmVhazt9cmV0dXJuIG47fSk7XG4gIGV4cGVjdChkZXB0aCkudG9CZSgzMCk7XG4gIHBhZ2UuX19kaWFsb2c9ZD0+ZC5hY2NlcHQoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjYW5jZWwnKS5jbGljaygpO1xuICAvLyByZXZpZXctYiDsnZgg7ZKI7KeIIOygnOyViMK36rO167CxIO2WieqzvCDqt7gg67KE7Yq865OkLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNuZXh0JykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuc2VsZWN0ZWQ9PT0ncmV2aWV3LWInJiZzdGF0ZS5yZXN1bHQ/LnNlZ21lbnRzLmxlbmd0aD09PTcmJiFzdGF0ZS5sb2FkaW5nKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTtcbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQtZ2FwJykpLnRvSGF2ZUNvdW50KDMpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNzdWJ0aXRsZS1yb3dzID4gLnNlZ21lbnQtZ2FwJykubGFzdCgpKS50b0NvbnRhaW5UZXh0KCfsnpDrp4kg7JeG7J2MJyk7XG4gIGNvbnN0IHN1Z2dlc3RlZD1pPT5wYWdlLmxvY2F0b3IoJyNzdWJ0aXRsZS1yb3dzIC5zZWdtZW50JykubnRoKGkpLmxvY2F0b3IoJy5zZWdtZW50LXN1Z2dlc3RlZCcpO1xuICBhd2FpdCBleHBlY3Qoc3VnZ2VzdGVkKDApLmdldEJ5Um9sZSgnYnV0dG9uJykpLnRvSGF2ZVRleHQoWyfsnbTsoITqs7wg67OR7ZWpJywn64uk7J2M6rO8IOuzke2VqSddKTthd2FpdCBleHBlY3Qoc3VnZ2VzdGVkKDEpLmdldEJ5Um9sZSgnYnV0dG9uJykpLnRvSGF2ZVRleHQoWyfsnpDrp4kg67aE7ZWgJ10pO2F3YWl0IGV4cGVjdChzdWdnZXN0ZWQoMikuZ2V0QnlSb2xlKCdidXR0b24nKSkudG9IYXZlVGV4dChbJ+yekOuniSDrtoTtlaAnXSk7XG4gIGF3YWl0IGV4cGVjdChzdWdnZXN0ZWQoNCkuZ2V0QnlSb2xlKCdidXR0b24nKSkudG9IYXZlVGV4dChbJ+yLnOqwhCDsiJjsoJUnXSk7YXdhaXQgZXhwZWN0KHN1Z2dlc3RlZCg1KS5nZXRCeVJvbGUoJ2J1dHRvbicpKS50b0hhdmVDb3VudCgwKTtcbiAgYXdhaXQgc3VnZ2VzdGVkKDApLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon64uk7J2M6rO8IOuzke2VqSd9KS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSBoMycpKS50b0hhdmVUZXh0KCfsnbjsoJEg7J6Q66eJIOuzke2VqScpO2F3YWl0IGRpYWxvZ0J1dHRvbign64ur6riwJykuY2xpY2soKTtcbiAgYXdhaXQgc3VnZ2VzdGVkKDApLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7J207KCE6rO8IOuzke2VqSd9KS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+yduOygkSDsnpDrp4nsnbQg7JeG7Iq164uI64ukJyk7XG4gIGF3YWl0IHN1Z2dlc3RlZCgxKS5nZXRCeVJvbGUoJ2J1dHRvbicse25hbWU6J+yekOuniSDrtoTtlaAnfSkuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcuc2VnbWVudC1kaWFsb2dbb3Blbl0gaDMnKSkudG9IYXZlVGV4dCgn7J6Q66eJIOu2hO2VoCcpO2F3YWl0IGRpYWxvZ0J1dHRvbign64ur6riwJykuY2xpY2soKTtcbiAgYXdhaXQgc3VnZ2VzdGVkKDQpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7Iuc6rCEIOyImOyglSd9KS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSBoMycpKS50b0hhdmVUZXh0KCfsnpDrp4kg7Iuc6rCEIOyImOyglScpO2F3YWl0IGRpYWxvZ0J1dHRvbign64ur6riwJykuY2xpY2soKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudC1nYXAnKS5maXJzdCgpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7J6Q66eJIOy2lOqwgCd9KS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSBoMycpKS50b0hhdmVUZXh0KCfsnpDrp4kg7KeB7KCRIOy2lOqwgCcpO2F3YWl0IGRpYWxvZ0J1dHRvbign64ur6riwJykuY2xpY2soKTtcbiAgLy8g6ri0IOydtOybg+uBvOumrCDrs5HtlantlZjrqbQg7J296riwIOyWtOugpOybgOqzvCDsgqzsnbQg7Im87J2EIOqyveqzoO2VnOuLpC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VidGl0bGUtcm93cyAuc2VnbWVudCcpLm50aCg1KS5sb2NhdG9yKCcuc2VnbWVudC1tZW51IHN1bW1hcnknKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLnNlZ21lbnQnKS5udGgoNSkubG9jYXRvcignLnNlZ21lbnQtbWVudScpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon64uk7J2M6rO8IOuzke2VqScsZXhhY3Q6dHJ1ZX0pLmNsaWNrKCk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSAuZWRpdC1wcmV2aWV3JykpLnRvQ29udGFpblRleHQoJ+uwnO2ZlCDsgqzsnbQg6rO167CxJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignLnNlZ21lbnQtZGlhbG9nW29wZW5dIC5lZGl0LXByZXZpZXcnKSkudG9Db250YWluVGV4dCgn6rCA64+F7ISxIO2ZleyduCcpO2F3YWl0IGRpYWxvZ0J1dHRvbign64ur6riwJykuY2xpY2soKTtcbiAgLy8g7J6F66Cl7ZWY66m0IO2SiOyniCDqsLHsi6DsnYQg7JiI7JW97ZWY6rOgLCDqs6DsuZwg7J6Q66eJ7J2YIOygnOyViOydgCDsgqzrnbzsp4Tri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLnNlZ21lbnQnKS5udGgoMikubG9jYXRvcigndGV4dGFyZWEnKS5maWxsKCfsp6fqsownKTthd2FpdCBleHBlY3Qoc3VnZ2VzdGVkKDIpLmdldEJ5Um9sZSgnYnV0dG9uJykpLnRvSGF2ZUNvdW50KDApO1xuICBwYWdlLl9fZGlhbG9nPWQ9PmQuYWNjZXB0KCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjY2FuY2VsJykuY2xpY2soKTtcbiAgLy8g6riw64qlIOygleuztOuhnCDqtazsobAg7Y647KeR7J20IOq6vOynkDog7Y647KeR6riwIOuyhO2KvCDsl4bsnbQg7J2867CYIOq4gOyekCDstIjslYjrp4wuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzdGF0ZS5jb25maWcuY2FwYWJpbGl0aWVzLnN0cnVjdHVyYWxfZWRpdGluZz0wO3N0YXRlLmNvbmZpZy5jYXBhYmlsaXRpZXMuY2xpcF9yZXRyeT0wO3N0YXRlLmNvbmZpZy5jYXBhYmlsaXRpZXMuc3VidGl0bGVfcmVmbG93PTA7fSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZWRpdCcpLmNsaWNrKCk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWFjdGlvbnMnKSkudG9IYXZlQ291bnQoMCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignW2FyaWEtbGFiZWw9XCLqtazqsIQg7Y647KeRIOyLpO2WiSDst6jshoxcIl0nKSkudG9IYXZlQ291bnQoMCk7ZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PlNlZ21lbnRFZGl0b3IucGF5bG9hZCgpKSkudG9FcXVhbCh7Y2hhbmdlczpbXX0pO2F3YWl0IHBhZ2UubG9jYXRvcignI2NhbmNlbCcpLmNsaWNrKCk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgY2xpcCByZXRyeSBwb2xsaW5nLCBzdGFsZSByZXN1bHRzLCBlbXB0eSBjYW5kaWRhdGVzIGFuZCBzdHJ1Y3R1cmFsIGNvbXBhcmlzb24gZ3JvdXBzICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBsZXQgc2NyaXB0PVtdLGNhbmNlbHM9MCxjcmVhdGVkPTA7XG4gY29uc3Qgc2V0dXA9YXN5bmMgcGFnZT0+e1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovY2xpcC1yZXRyeScscj0+e2NyZWF0ZWQrKztjb25zdCBmaXJzdD1zY3JpcHQuc2hpZnQoKTtyZXR1cm4gZmlyc3Quc3RhdHVzX2NvZGU/ci5mdWxmaWxsKHtzdGF0dXM6Zmlyc3Quc3RhdHVzX2NvZGUsanNvbjp7ZGV0YWlsOmZpcnN0LmRldGFpbH19KTpyLmZ1bGZpbGwoe2pzb246e2lkOidyZXRyeS0nK2NyZWF0ZWQsLi4uZmlyc3R9fSk7fSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoL1xcL2FwaVxcL2NsaXAtcmV0cmllc1xcL1teL10rJC8scj0+ci5mdWxmaWxsKHtqc29uOnNjcmlwdC5sZW5ndGg+MT9zY3JpcHQuc2hpZnQoKTpzY3JpcHRbMF19KSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9jbGlwLXJldHJpZXMvKi9jYW5jZWwnLHI9PntjYW5jZWxzKys7cmV0dXJuIHIuZnVsZmlsbCh7c3RhdHVzOmNhbmNlbHM9PT0xPzUwMDoyMDAsanNvbjp7c3RhdHVzOidjYW5jZWxsZWQnfX0pO30pO1xuIH07XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHR9PWF3YWl0IG9wZW4oJ3JldmlldycsdGhlbWUse3NldHVwfSk7XG4gdHJ5e1xuICBjb25zdCBvcGVuMT1hc3luYyBpPT57Y29uc3Qgcm93PXBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLnNlZ21lbnQnKS5udGgoaSksbWVudT1yb3cubG9jYXRvcignLnNlZ21lbnQtbWVudScpO2lmKCFhd2FpdCBtZW51LmV2YWx1YXRlKGU9PmUub3BlbikpYXdhaXQgbWVudS5sb2NhdG9yKCdzdW1tYXJ5JykuY2xpY2soKTthd2FpdCBtZW51LmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon6rWs6rCEIOuLpOyLnCDsnbjsi50nLGV4YWN0OnRydWV9KS5jbGljaygpO307XG4gIGNvbnN0IHN0YXR1cz1wYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXSBbcm9sZT1zdGF0dXNdJyksY2xvc2U9KCk9PnBhZ2UubG9jYXRvcignLnNlZ21lbnQtZGlhbG9nW29wZW5dJykuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifri6vquLAnLGV4YWN0OnRydWV9KS5jbGljaygpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTtcbiAgLy8gcXVldWVkIC0+IHJ1bm5pbmcgLT4gY29tcGxldGVkLCDruYgg7ZuE67O07JmAIOusuOunpSDsl4bsnYwuXG4gIHNjcmlwdD1be3N0YXR1czoncXVldWVkJ30se3N0YXR1czoncnVubmluZyd9LHtzdGF0dXM6J2NvbXBsZXRlZCcscmVzdWx0OntjYW5kaWRhdGU6JycsY29udGV4dDonJ319XTthd2FpdCBvcGVuMSgzKTtcbiAgYXdhaXQgZXhwZWN0KHN0YXR1cykudG9IYXZlVGV4dCgn7ISg7YOdIOq1rOqwhOqzvCDslZ7rkqQg7J2M7ISx7J2EIOuLpOyLnCDsnbjsi53tlZjqs6Ag7J6I7Iq164uI64ukLicse3RpbWVvdXQ6NTAwMH0pO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZVRleHQoJ+2bhOuztOulvCDtmZXsnbjtlZjqsbDrgpgg7IiY7KCV7ZWcIOuSpCDstIjslYjsl5Ag7KCB7Jqp7ZWgIOyImCDsnojsirXri4jri6QuJyx7dGltZW91dDo4MDAwfSk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXScpKS50b0NvbnRhaW5UZXh0KCfsoJXroKzrkJwg64uo7Ja06rCAIOyXhuyKteuLiOuLpCcpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXScpKS50b0NvbnRhaW5UZXh0KCfsnbjsi53rkJwg66y46rWs6rCAIOyXhuyKteuLiOuLpC4nKTtcbiAgLy8g7LSI7JWI7J20IOuwlOuAkCDrkqTsnZgg66+466as67O06riw64qUIOqxsOu2gO2VnOuLpC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2NvbnN0IHQ9ZG9jdW1lbnQucXVlcnlTZWxlY3RvckFsbCgnLnNlZ21lbnQgdGV4dGFyZWEnKVs1XTt0LnZhbHVlPSfsnqzsnbjsi50g7KSRIOuwlOuAkCDstIjslYgnO3QuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ2lucHV0Jyx7YnViYmxlczp0cnVlfSkpO30pO1xuICBhd2FpdCBwYWdlLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7ZuE67O0IOuvuOumrOuztOq4sCcsZXhhY3Q6dHJ1ZX0pLmNsaWNrKCk7YXdhaXQgdG9hc3QocGFnZSwn7Y647KeRIOuCtOyaqeydtCDrsJTrgIzsl4jsirXri4jri6QnKTthd2FpdCBjbG9zZSgpO1xuICAvLyDrqZTsi5zsp4Ag7JeG64qUIOyLpO2MqOuKlCDst6jshozroZwg7J297Z6I6rOgLCDtj7Trp4Eg7KSRIOyImOygleydgCDsmYTro4wg6rKw6rO866W8IOustO2aqOuhnCDrp4zrk6Dri6QuXG4gIHNjcmlwdD1be3N0YXR1czoncXVldWVkJ30se3N0YXR1czonZmFpbGVkJ31dO2F3YWl0IG9wZW4xKDMpO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZVRleHQoJ+q1rOqwhCDri6Tsi5wg7J247Iud7J20IOy3qOyGjOuQmOyXiOyKteuLiOuLpC4nLHt0aW1lb3V0OjgwMDB9KTthd2FpdCBjbG9zZSgpO1xuICBzY3JpcHQ9W3tzdGF0dXM6J3F1ZXVlZCd9LHtzdGF0dXM6J2NvbXBsZXRlZCcscmVzdWx0OntjYW5kaWRhdGU6J+2bhOuztCcsY29udGV4dDon66y466elJ319XTthd2FpdCBvcGVuMSgzKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2NvbnN0IHQ9ZG9jdW1lbnQucXVlcnlTZWxlY3RvckFsbCgnLnNlZ21lbnQgdGV4dGFyZWEnKVs2XTt0LnZhbHVlPSftj7Trp4Eg7KSRIOuwlOuAkCDstIjslYgnO3QuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ2lucHV0Jyx7YnViYmxlczp0cnVlfSkpO30pO1xuICBhd2FpdCBleHBlY3Qoc3RhdHVzKS50b0hhdmVUZXh0KCftjrjsp5Eg64K07Jqp7J20IOuwlOuAjOyXiOyKteuLiOuLpC4g64uk7IucIOyEoO2Dne2VtOyjvOyEuOyalC4nLHt0aW1lb3V0OjgwMDB9KTthd2FpdCBjbG9zZSgpO1xuICAvLyDtj7Trp4Eg7KSRIOuLq+ycvOuptCDtlZwg67KI66eMIOy3qOyGjO2VmOqzoCjsi6TtjKjtlZjripQg7Leo7IaM64qUIOustOyLnCksIOyyqyDsnZHri7Ug7KCE7JeQIOuLq+yVhOuPhCDst6jshoztlZzri6QuXG4gIHNjcmlwdD1be3N0YXR1czoncXVldWVkJ31dO2F3YWl0IG9wZW4xKDMpO2F3YWl0IHBhZ2Uud2FpdEZvclRpbWVvdXQoMzAwKTthd2FpdCBjbG9zZSgpO2F3YWl0IGV4cGVjdC5wb2xsKCgpPT5jYW5jZWxzKS50b0JlKDEpO1xuICBsZXQgaG9sZDthd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovY2xpcC1yZXRyeScsYXN5bmMgcj0+e2F3YWl0IG5ldyBQcm9taXNlKHg9PmhvbGQ9eCk7Y3JlYXRlZCsrO3JldHVybiByLmZ1bGZpbGwoe2pzb246e2lkOidyZXRyeS1sYXRlJyxzdGF0dXM6J3F1ZXVlZCd9fSk7fSk7XG4gIGF3YWl0IG9wZW4xKDMpO2F3YWl0IHBhZ2Uud2FpdEZvclRpbWVvdXQoMjAwKTthd2FpdCBjbG9zZSgpO2hvbGQoKTthd2FpdCBleHBlY3QucG9sbCgoKT0+Y2FuY2VscykudG9CZSgyKTtcbiAgYXdhaXQgcGFnZS51bnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovY2xpcC1yZXRyeScpO2F3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9jbGlwLXJldHJ5JyxyPT5yLmZ1bGZpbGwoe3N0YXR1czo0MDksanNvbjp7ZGV0YWlsOiftlanshLEg7J6s7J247IudIOqxsOu2gCd9fSkpO2F3YWl0IG9wZW4xKDMpO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvSGF2ZVRleHQoJ+2VqeyEsSDsnqzsnbjsi50g6rGw67aAJyk7YXdhaXQgY2xvc2UoKTtcbiAgLy8g64uk7IucIOyLnOuPhCDsoITsl5Ag6rWs7KGwIOuzgOqyveydhCDsoIDsnqXtlbTslbwg7ZWY6rOgLCDrqqjrpbTripQg6rWs6rCE7J2AIOyVjOumsOuLpC5cbiAgY29uc3Qgcm93PXBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLnNlZ21lbnQnKS5maXJzdCgpO2F3YWl0IHJvdy5sb2NhdG9yKCcuc2VnbWVudC1tZW51IHN1bW1hcnknKS5jbGljaygpO2F3YWl0IHJvdy5sb2NhdG9yKCcuc2VnbWVudC1tZW51JykuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifri6TsnYzqs7wg67OR7ZWpJyxleGFjdDp0cnVlfSkuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJy5zZWdtZW50LWRpYWxvZ1tvcGVuXScpLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon7ZmV7J247ZWY6rOgIOy0iOyViOyXkCDsoIHsmqknLGV4YWN0OnRydWV9KS5jbGljaygpO1xuICBhd2FpdCBvcGVuMSgyKTthd2FpdCB0b2FzdChwYWdlLCfqtazqsIQg6rWs7KGwIOuzgOqyveydhCDsoIDsnqXtlZwg65KkJyk7XG4gIHBhZ2UuX19kaWFsb2c9ZD0+ZC5hY2NlcHQoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjYW5jZWwnKS5jbGljaygpO1xuICAvLyDqtazsobAg67mE6rWQOiDrs5HtlanCt+u2hO2VoMK37IKt7KCcwrfstpTqsIAg66y27J2M6rO8IOu5iCDsoIDsnqUg66qp66GdLlxuICBjb25zdCBncm91cHM9YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2NvbnN0IG89KGlkLHN0YXJ0LGVuZCx0KT0+KHtpZCxzdGFydCxlbmQsc2VxdWVuY2U6MCxvcmlnaW5hbF90ZXh0OnQsc2F2ZWRfdGV4dDp0fSk7Y29uc3Qga2VlcD1zdGF0ZS5yZXN1bHQ7XG4gICBzdGF0ZS5yZXN1bHQ9ey4uLmtlZXAsc3RydWN0dXJlX2VkaXRlZDp0cnVlLG9yaWdpbmFsX3NlZ21lbnRzOltvKCdhJywwLDEsJ+qwgCcpLG8oJ2InLDEsMiwn64KYJyksbygnYycsMiwzLCfri6QnKSxvKCdkJywzLDQsJ+udvCcpXSxzZWdtZW50czpbey4uLm8oJ20nLDAsMiwnJyksc2F2ZWRfdGV4dDon6rCAIOuCmCcsc291cmNlX2lkczpbJ2EnLCdiJ119LHsuLi5vKCdzMScsMiwyLjUsJycpLHNhdmVkX3RleHQ6J+uLpCcsc291cmNlX2lkczpbJ2MnXX0sey4uLm8oJ3MyJywyLjUsMywnJyksc2F2ZWRfdGV4dDon7LaU6rCAJyxzb3VyY2VfaWRzOlsnYyddfSx7Li4ubygnbicsNSw2LCcnKSxzYXZlZF90ZXh0Oifsg4gg7J6Q66eJJyxzb3VyY2VfaWRzOltdfV19O1xuICAgc2hvd0NvbXBhcmUoKTtjb25zdCByb3dzPVsuLi5kb2N1bWVudC5xdWVyeVNlbGVjdG9yQWxsKCcjZGlmZi1ib2R5IC5kaWZmLXJvdycpXS5tYXAocj0+W0pTT04ucGFyc2Uoci5kYXRhc2V0Lm9yaWdpbmFsSWRzKSxKU09OLnBhcnNlKHIuZGF0YXNldC5zYXZlZElkcyksci5jbGFzc0xpc3QuY29udGFpbnMoJ2NoYW5nZWQnKV0pO2NvbnN0IGNvdW50PSQoJ2RpZmYtY291bnQnKS50ZXh0Q29udGVudDskKCdjb21wYXJlLWRpYWxvZycpLmNsb3NlKCk7XG4gICBzdGF0ZS5yZXN1bHQ9ey4uLmtlZXAsc3RydWN0dXJlX2VkaXRlZDp0cnVlLG9yaWdpbmFsX3NlZ21lbnRzOnVuZGVmaW5lZCxzZWdtZW50czpbXX07c2hvd0NvbXBhcmUoKTtjb25zdCBlbXB0eT1kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjZGlmZi1ib2R5IC5kaWZmLWVtcHR5Jyk/LnRleHRDb250ZW50OyQoJ2NvbXBhcmUtZGlhbG9nJykuY2xvc2UoKTtzdGF0ZS5yZXN1bHQ9a2VlcDtyZXR1cm4ge3Jvd3MsY291bnQsZW1wdHl9O30pO1xuICBleHBlY3QoZ3JvdXBzLnJvd3MpLnRvRXF1YWwoW1tbJ2EnLCdiJ10sWydtJ10sdHJ1ZV0sW1snYyddLFsnczEnLCdzMiddLHRydWVdLFtbJ2QnXSxbXSx0cnVlXSxbW10sWyduJ10sdHJ1ZV1dKTtleHBlY3QoZ3JvdXBzLmNvdW50KS50b0JlKCfsm5Drs7ggNOqwnCDCtyDsoIDsnqXrs7ggNOqwnCDCtyDruYTqtZAgNOqwnCDrrLbsnYwgwrcg67OA6rK9IDTqsJwnKTtleHBlY3QoZ3JvdXBzLmVtcHR5KS50b0JlKCfsnbjsi53rkJwg7J6Q66eJIOq1rOqwhOydtCDsl4bsirXri4jri6QuJyk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgZGljdGlvbmFyeSByZXZpZXcgaGludHM6IGtleWJvYXJkIGFwcGx5LCBzdGFsZSB0ZXh0LCBsZW5ndGggbGltaXQsIGZhbGxiYWNrcywgcmV0cmllcyBhbmQgZXJyb3JzICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBsZXQgbW9kZT0naXNzdWVzJyx2ZXJzaW9uPSd2MScsY2FsbHM9MDtcbiBjb25zdCBpc3N1ZT0odGV4dCxvcmlnaW5hbCxzdWdnZXN0aW9uLGV4dHJhPXt9KT0+e2NvbnN0IHN0YXJ0PXRleHQuaW5kZXhPZihvcmlnaW5hbCksZW5kPXN0YXJ0K29yaWdpbmFsLmxlbmd0aDtyZXR1cm4ge3NvdXJjZTonZGljdGlvbmFyeScsc3RhcnQsZW5kLG9yaWdpbmFsLHN1Z2dlc3Rpb24sY2hhbmdlOntzdGFydCxlbmQscmVwbGFjZW1lbnQ6c3VnZ2VzdGlvbn0sLi4uZXh0cmF9O307XG4gY29uc3Qgc2V0dXA9YXN5bmMgcGFnZT0+e1xuICBhd2FpdCBwYWdlLnVucm91dGUoJyoqL2FwaS92aWRlb3MvKi9yZXZpZXcnKTtcbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL3JldmlldycsYXN5bmMgcj0+e2NhbGxzKys7Y29uc3QgZD1yLnJlcXVlc3QoKS5wb3N0RGF0YUpTT04oKTtcbiAgIGlmKG1vZGU9PT0nNDI5Jyl7bW9kZT0naXNzdWVzJztyZXR1cm4gci5mdWxmaWxsKHtzdGF0dXM6NDI5LGpzb246e2RldGFpbDonYnVzeSd9fSk7fVxuICAgaWYobW9kZT09PSdodG1sJylyZXR1cm4gci5mdWxmaWxsKHtzdGF0dXM6NTAwLGNvbnRlbnRUeXBlOid0ZXh0L2h0bWwnLGJvZHk6JzxiPng8L2I+J30pO1xuICAgaWYobW9kZT09PSdhYm9ydCcpcmV0dXJuIHIuYWJvcnQoJ2Nvbm5lY3Rpb25yZWZ1c2VkJyk7XG4gICBpZihtb2RlPT09J2RldGFpbCcpcmV0dXJuIHIuZnVsZmlsbCh7c3RhdHVzOjQwOSxqc29uOntkZXRhaWw6J+2VqeyEsSDqsoDthqAg7Lap64+MJ319KTtcbiAgIHJldHVybiByLmZ1bGZpbGwoe2pzb246e2RpY3Rpb25hcnlfdmVyc2lvbjp2ZXJzaW9uLGl0ZW1zOmQuc2VnbWVudHMubWFwKHM9Pih7Li4ucyxpc3N1ZXM6W1sn7J6R7JeFJywn7JeF66y0J10sWyfsnqXruYQnLCfquLDquLAnXV0uZmlsdGVyKChbb10pPT5zLnRleHQuaW5jbHVkZXMobykpLm1hcCgoW28sbl0pPT5pc3N1ZShzLnRleHQsbyxuLG89PT0n7J6l67mEJz97c3BhY2luZ19lZGl0czpbe3N0YXJ0OnMudGV4dC5pbmRleE9mKG8pLGVuZDpzLnRleHQuaW5kZXhPZihvKSsyfV19Ont9KSl9KSl9fSk7fSk7XG4gfTtcbiBjb25zdCB7cGFnZSxlcnJvcnMsY29udGV4dH09YXdhaXQgb3BlbigncmV2aWV3Jyx0aGVtZSx7c2V0dXB9KTtcbiB0cnl7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2VkaXQnKS5jbGljaygpO2NvbnN0IG5vdGljZT1wYWdlLmxvY2F0b3IoJyNrb3JlYW4tcmV2aWV3LW5vdGljZScpO2F3YWl0IGV4cGVjdChub3RpY2UpLnRvQmVWaXNpYmxlKCk7XG4gIGNvbnN0IHJvdz1pPT5wYWdlLmxvY2F0b3IoJyNzdWJ0aXRsZS1yb3dzIC5zZWdtZW50JykubnRoKGkpLGhpbnRzPWk9PnJvdyhpKS5sb2NhdG9yKCcucmV2aWV3LWhpbnQnKTtcbiAgYXdhaXQgZXhwZWN0KGhpbnRzKDApKS50b0hhdmVDb3VudCgyLHt0aW1lb3V0OjIwMDAwfSk7YXdhaXQgZXhwZWN0KHJvdygwKS5sb2NhdG9yKCdtYXJrJykpLnRvSGF2ZUNvdW50KDIpO1xuICAvLyDtgqTrs7Trk5wg7KCB7JqpKEVudGVyKeydgCDrgqjsnYAg7KCc7JWIIOychOy5mOulvCDsmK7quLDqs6AsIOuwmOuztSBrZXlkb3duIOydgCDrrLTsi5ztlZzri6QuXG4gIGF3YWl0IGhpbnRzKDApLmZpcnN0KCkuZm9jdXMoKTthd2FpdCBwYWdlLmtleWJvYXJkLnByZXNzKCdFbnRlcicpO2F3YWl0IGV4cGVjdChyb3coMCkubG9jYXRvcigndGV4dGFyZWEnKSkudG9IYXZlVmFsdWUoJ+yXheustCDsoITsl5DripQg7J6l67mEIOyDge2DnOulvCDrqLzsoIAg7ZmV7J247ZWp64uI64ukLicpO2F3YWl0IGV4cGVjdChub3RpY2UpLnRvQ29udGFpblRleHQoJ+q1kOygleydhCDstIjslYjsl5Ag7KCB7Jqp7ZaI7Iq164uI64ukJyk7XG4gIGF3YWl0IGV4cGVjdChoaW50cygwKSkudG9IYXZlQ291bnQoMSk7YXdhaXQgaGludHMoMCkuZmlyc3QoKS5kaXNwYXRjaEV2ZW50KCdrZXlkb3duJyx7a2V5OicgJyxyZXBlYXQ6dHJ1ZX0pO2F3YWl0IGV4cGVjdChyb3coMCkubG9jYXRvcigndGV4dGFyZWEnKSkudG9IYXZlVmFsdWUoJ+yXheustCDsoITsl5DripQg7J6l67mEIOyDge2DnOulvCDrqLzsoIAg7ZmV7J247ZWp64uI64ukLicpO1xuICBhd2FpdCBoaW50cygwKS5maXJzdCgpLmZvY3VzKCk7YXdhaXQgcGFnZS5rZXlib2FyZC5wcmVzcygnICcpO2F3YWl0IGV4cGVjdChyb3coMCkubG9jYXRvcigndGV4dGFyZWEnKSkudG9IYXZlVmFsdWUoJ+yXheustCDsoITsl5DripQg6riw6riwIOyDge2DnOulvCDrqLzsoIAg7ZmV7J247ZWp64uI64ukLicpO1xuICAvLyDqsoDthqAg65KkIOq4gOyekOqwgCDrsJTrgIzsl4jsnLzrqbQg7KCc7JWI7J2AIOyggeyaqe2VmOyngCDslYrqs6Ag64uk7IucIOqygO2GoO2VnOuLpC5cbiAgYXdhaXQgZXhwZWN0KGhpbnRzKDEpKS50b0hhdmVDb3VudCgyLHt0aW1lb3V0OjIwMDAwfSk7YXdhaXQgcm93KDEpLmxvY2F0b3IoJ3RleHRhcmVhJykuZXZhbHVhdGUoZT0+e2UudmFsdWU9ZS52YWx1ZSsnICc7fSk7YXdhaXQgaGludHMoMSkuZmlyc3QoKS5jbGljaygpO2F3YWl0IGV4cGVjdChub3RpY2UpLnRvQ29udGFpblRleHQoJ+usuOq1rOqwgCDrsJTrgIzslrQg64uk7IucIOqygO2GoO2VqeuLiOuLpCcpO1xuICAvLyBleGVjQ29tbWFuZCDrpbwg66q7IOyTsOuptCBzZXRSYW5nZVRleHQg66GcIOuMgOyLoO2VmOqzoCwg7J6Y66q7IOuTpOyWtOqwgOuptCDtmZXsnbgg66y46rWs66W8IOuztOyduOuLpC5cbiAgYXdhaXQgZXhwZWN0KGhpbnRzKDIpKS50b0hhdmVDb3VudCgyLHt0aW1lb3V0OjIwMDAwfSk7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3dpbmRvdy5fX2V4ZWM9ZG9jdW1lbnQuZXhlY0NvbW1hbmQ7ZG9jdW1lbnQuZXhlY0NvbW1hbmQ9KCk9Pnt0aHJvdyBuZXcgRXJyb3IoJ2Jsb2NrZWQnKTt9O30pO2F3YWl0IGhpbnRzKDIpLmZpcnN0KCkuY2xpY2soKTthd2FpdCBleHBlY3Qocm93KDIpLmxvY2F0b3IoJ3RleHRhcmVhJykpLnRvSGF2ZVZhbHVlKC9e7JeF66y0IOyghOyXkOuKlC8pO1xuICBhd2FpdCBleHBlY3QoaGludHMoMykpLnRvSGF2ZUNvdW50KDIse3RpbWVvdXQ6MjAwMDB9KTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57ZG9jdW1lbnQuZXhlY0NvbW1hbmQ9KCk9Pntjb25zdCB0PWRvY3VtZW50LmFjdGl2ZUVsZW1lbnQ7dC52YWx1ZT0n7JeJ65qx7ZWcIOqysOqzvCc7cmV0dXJuIHRydWU7fTt9KTthd2FpdCBoaW50cygzKS5maXJzdCgpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KG5vdGljZSkudG9Db250YWluVGV4dCgn7KCB7JqpIOqysOqzvOulvCDtmZXsnbjtlbTso7zshLjsmpQnKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2RvY3VtZW50LmV4ZWNDb21tYW5kPXdpbmRvdy5fX2V4ZWM7fSk7XG4gIC8vIG1heExlbmd0aCDrpbwg64SY6rKMIOuQoCDqtZDssrTripQg6rGw67aA7ZWc64ukLlxuICBhd2FpdCBleHBlY3QoaGludHMoNCkpLnRvSGF2ZUNvdW50KDIse3RpbWVvdXQ6MjAwMDB9KTthd2FpdCByb3coNCkubG9jYXRvcigndGV4dGFyZWEnKS5ldmFsdWF0ZShlPT57ZS5tYXhMZW5ndGg9ZS52YWx1ZS5sZW5ndGgtMTt9KTthd2FpdCBoaW50cyg0KS5maXJzdCgpLmV2YWx1YXRlKGI9PmIuY2xpY2soKSk7YXdhaXQgZXhwZWN0KG5vdGljZSkudG9Db250YWluVGV4dCgn7LWc64yAIOq4gOyekCDsiJjrpbwg7LSI6rO8Jyk7XG4gIC8vIOyVhOyjvCDquLQg7J6Q66eJ7J2AIOqxtOuEiOubsOqzoCDshLjrqbAsIO2VnOq4gCDsobDtlakg7KSR7JeQ64qUIOq3uCDsnpDrp4nsnZgg6rKA7Yag66W8IOyJsOuLpC5cbiAgYXdhaXQgcm93KDUpLmxvY2F0b3IoJ3RleHRhcmVhJykuZmlsbCgn6rCAJy5yZXBlYXQoMTAwMSkpO2F3YWl0IGV4cGVjdChub3RpY2UpLnRvQ29udGFpblRleHQoJ+q4tCDqtazqsIQgMeqwnOuKlCDsiJjrj5kg7ZmV7J24Jyx7dGltZW91dDoyMDAwMH0pO1xuICBhd2FpdCByb3coNikubG9jYXRvcigndGV4dGFyZWEnKS5kaXNwYXRjaEV2ZW50KCdjb21wb3NpdGlvbnN0YXJ0Jyk7YXdhaXQgcm93KDYpLmxvY2F0b3IoJ3RleHRhcmVhJykuZmlsbCgn7J6R7JeFIOyeheugpSDspJEnKTthd2FpdCByb3coNikubG9jYXRvcigndGV4dGFyZWEnKS5kaXNwYXRjaEV2ZW50KCdjb21wb3NpdGlvbmVuZCcpO2F3YWl0IGV4cGVjdChoaW50cyg2KSkudG9IYXZlQ291bnQoMSx7dGltZW91dDoyMDAwMH0pO1xuICAvLyDsmpTssq0g7ZWc64+EKDQyOSnripQg64uk7IucIOyLnOuPhO2VmOqzoCwg7IKs7KCEIOuyhOyghOydtCDrsJTrgIzrqbQg7KCA7J6l65CcIOygnOyViOydhCDruYTsmrDrqbAsIOyYpOulmOuKlCDslYjrgrTspITsl5Ag67O07J2464ukLlxuICBtb2RlPSc0MjknO3ZlcnNpb249J3YyJzthd2FpdCByb3coNykubG9jYXRvcigndGV4dGFyZWEnKS5maWxsKCfsnpHsl4Ug7J6s7Iuc64+EJyk7YXdhaXQgZXhwZWN0KGhpbnRzKDcpKS50b0hhdmVDb3VudCgxLHt0aW1lb3V0OjIwMDAwfSk7XG4gIG1vZGU9J2h0bWwnO2F3YWl0IHJvdyg4KS5sb2NhdG9yKCd0ZXh0YXJlYScpLmZpbGwoJ+yekeyXhSDsi6TtjKgnKTthd2FpdCBleHBlY3Qobm90aWNlKS50b0NvbnRhaW5UZXh0KCfqsoDthqAg67aI6rCAIMK3IO2OuOynkeqzvCDsoIDsnqXsnYAg6rOE7IaNIOqwgOuKpe2VqeuLiOuLpC4nLHt0aW1lb3V0OjIwMDAwfSk7XG4gIG1vZGU9J2RldGFpbCc7YXdhaXQgcm93KDgpLmxvY2F0b3IoJ3RleHRhcmVhJykuZmlsbCgn7J6R7JeFIOy2qeuPjCcpO2F3YWl0IGV4cGVjdChub3RpY2UpLnRvQ29udGFpblRleHQoJ+2VqeyEsSDqsoDthqAg7Lap64+MJyx7dGltZW91dDoyMDAwMH0pO1xuICBtb2RlPSdhYm9ydCc7YXdhaXQgcm93KDgpLmxvY2F0b3IoJ3RleHRhcmVhJykuZmlsbCgn7J6R7JeFIOyXsOqysCDrgYrquYAnKTthd2FpdCBleHBlY3Qobm90aWNlKS50b0NvbnRhaW5UZXh0KCfqsoDthqAg67aI6rCAIMK3IO2OuOynkeqzvCDsoIDsnqXsnYAg6rOE7IaNIOqwgOuKpe2VqeuLiOuLpC4nLHt0aW1lb3V0OjIwMDAwfSk7YXdhaXQgZXhwZWN0KG5vdGljZSkubm90LnRvQ29udGFpblRleHQoJ0ZhaWxlZCcpO1xuICBtb2RlPSdpc3N1ZXMnO1xuICAvLyDsoIDsnqXtlZjrqbQg7KCB7Jqp7ZWcIOyMjeydhCDsgqzsoIQg7ZWZ7Iq1IOygnOyZuCDrqqnroZ3snLzroZwg67O064K464ukLlxuICBsZXQgZXhjbHVkZWQ9bnVsbDthd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovZGljdGlvbmFyeS1jYW5kaWRhdGVzJyxyPT57ZXhjbHVkZWQ9ci5yZXF1ZXN0KCkucG9zdERhdGFKU09OKCkuZXhjbHVkZWRfcGFpcnM7cmV0dXJuIHIuZnVsZmlsbCh7anNvbjp7ZGljdGlvbmFyeV92ZXJzaW9uOid2MicsY2FuZGlkYXRlczpbXX19KTt9KTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc2F2ZScpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PiFzdGF0ZS5idXN5JiYhc3RhdGUuZWRpdGluZyk7YXdhaXQgZXhwZWN0LnBvbGwoKCk9PmV4Y2x1ZGVkKS50b0VxdWFsKGV4cGVjdC5hcnJheUNvbnRhaW5pbmcoW3tpbmNvcnJlY3Q6J+yekeyXhScsY29ycmVjdDon7JeF66y0J30se2luY29ycmVjdDon7J6l67mEJyxjb3JyZWN0OifquLDquLAnfV0pKTtcbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2RpY3Rpb25hcnktbGVhcm5pbmcnKSkudG9CZUhpZGRlbigpO2F3YWl0IGV4cGVjdChub3RpY2UpLnRvQmVIaWRkZW4oKTtcbiAgLy8g7ISc67KEIOyiheujjCDrkqTsl5DripQg6rKA7Yag66W8IOuNlCDrj4zrpqzsp4Ag7JWK64qU64ukLlxuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT53aW5kb3cuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ3NlcnZlci1zaHV0ZG93bicpKSk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgZGljdGlvbmFyeSBsZWFybmluZzogb21pdHRlZCBsaXN0LCBsb2FkIGVycm9yIGFuZCByZXRyeSwgZHVwbGljYXRlIHJlZ2lzdHJhdGlvbiBhbmQgc3RhbGUgcGFuZWxzICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBsZXQgY2FuZGlkYXRlcz1bXSxvbWl0dGVkPTAsbG9hZEZhaWw9MCxhZGRlZD0xO1xuIGNvbnN0IHNldHVwPWFzeW5jIHBhZ2U9PntcbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL2RpY3Rpb25hcnktY2FuZGlkYXRlcycscj0+bG9hZEZhaWwtLT4wP3IuZnVsZmlsbCh7c3RhdHVzOjUwMyxqc29uOntkZXRhaWw6J+2VqeyEsSDtm4Trs7Qg7Jik66WYJ319KTpyLmZ1bGZpbGwoe2pzb246e2RpY3Rpb25hcnlfdmVyc2lvbjoncWEnLG9taXR0ZWQsY2FuZGlkYXRlc319KSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9kaWN0aW9uYXJ5LXJlZ2lzdGVyJyxyPT5yLmZ1bGZpbGwoe2pzb246e2FkZGVkfX0pKTtcbiB9O1xuIGNvbnN0IHtwYWdlLGVycm9ycyxjb250ZXh0fT1hd2FpdCBvcGVuKCdyZXZpZXcnLHRoZW1lLHtzZXR1cH0pO1xuIHRyeXtcbiAgY29uc3QgcGFuZWw9cGFnZS5sb2NhdG9yKCcjZGljdGlvbmFyeS1sZWFybmluZycpO1xuICBjb25zdCBzYXZlRWRpdD1hc3luYyB0ZXh0PT57YXdhaXQgcGFnZS5sb2NhdG9yKCcjZWRpdCcpLmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudCB0ZXh0YXJlYScpLmZpcnN0KCkuZmlsbCh0ZXh0KTthd2FpdCBwYWdlLmxvY2F0b3IoJyNzYXZlJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+IXN0YXRlLmJ1c3kmJiFzdGF0ZS5lZGl0aW5nKTt9O1xuICBjYW5kaWRhdGVzPVt7aW5jb3JyZWN0OifsnpHsl4UnLGNvcnJlY3Q6J+yXheustCcsYmVmb3JlOidhJyxhZnRlcjonYid9LHtpbmNvcnJlY3Q6J+yepeu5hCcsY29ycmVjdDon6riw6riwJyxiZWZvcmU6J2MnLGFmdGVyOidkJ31dO29taXR0ZWQ9MTtsb2FkRmFpbD0xO1xuICBhd2FpdCBzYXZlRWRpdCgn7ZWZ7Iq1IOyyqyDsoIDsnqUnKTthd2FpdCBleHBlY3QocGFuZWwpLnRvQ29udGFpblRleHQoJ+yekOuniSDsoIDsnqXsnYAg7JmE66OM65CQ7Iq164uI64ukLiDtlanshLEg7ZuE67O0IOyYpOulmCcpO2F3YWl0IHBhbmVsLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon64uk7IucIO2ZleyduCd9KS5jbGljaygpO1xuICBhd2FpdCBleHBlY3QocGFuZWwpLnRvQ29udGFpblRleHQoJ+2bhOuztOqwgCDrp47slYQg7Jqw7ISgIDUw6rCc66W8IO2RnOyLnO2VqeuLiOuLpC4nKTtjb25zdCBhZGQ9cGFuZWwuZ2V0QnlSb2xlKCdidXR0b24nLHtuYW1lOifshKDtg50g7ZWt66qpIOy2lOqwgCd9KTthd2FpdCBleHBlY3QoYWRkKS50b0JlRGlzYWJsZWQoKTtcbiAgYXdhaXQgcGFuZWwubG9jYXRvcignaW5wdXQnKS5udGgoMSkuY2hlY2soKTthd2FpdCBleHBlY3QoYWRkKS50b0JlRW5hYmxlZCgpO2F3YWl0IHBhbmVsLmxvY2F0b3IoJ2lucHV0JykubnRoKDEpLnVuY2hlY2soKTthd2FpdCBleHBlY3QoYWRkKS50b0JlRGlzYWJsZWQoKTtcbiAgYXdhaXQgcGFuZWwubG9jYXRvcignaW5wdXQnKS5udGgoMSkuY2hlY2soKTthZGRlZD0wO2F3YWl0IGFkZC5jbGljaygpO2F3YWl0IGV4cGVjdChwYW5lbC5sb2NhdG9yKCdzdHJvbmcnKSkudG9IYXZlVGV4dCgn7J2066+4IOyCrOyghOyXkCDrk7HroZ3rkJwg7ZGc7ZiE7J6F64uI64ukLicpO2F3YWl0IHBhbmVsLmdldEJ5Um9sZSgnYnV0dG9uJyx7bmFtZTon64ur6riwJ30pLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhbmVsKS50b0JlSGlkZGVuKCk7XG4gIC8vIO2bhOuztOqwgCDsl4bsnLzrqbQg7Yyo64SQ7J2EIOuwlOuhnCDri6vqs6AsIOyDiCDtjrjsp5HsnYQg7Iuc7J6R7ZWY66m0IOyXtOumsCDtjKjrhJDsnYQg7Iio6ri064ukLlxuICBjYW5kaWRhdGVzPVtdO2F3YWl0IHNhdmVFZGl0KCftlZnsirUg65GY7Ke4IOyggOyepScpO2F3YWl0IGV4cGVjdChwYW5lbCkudG9CZUhpZGRlbigpO1xuICBjYW5kaWRhdGVzPVt7aW5jb3JyZWN0OifqsIAnLGNvcnJlY3Q6J+uCmCcsYmVmb3JlOidhJyxhZnRlcjonYid9XTtvbWl0dGVkPTA7YXdhaXQgc2F2ZUVkaXQoJ+2VmeyKtSDshYvsp7gg7KCA7J6lJyk7YXdhaXQgZXhwZWN0KHBhbmVsKS50b0NvbnRhaW5UZXh0KCfstpTqsIDtlaAg7ZGc7ZiE66eMIOyEoO2Dne2VtOyjvOyEuOyalC4nKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZWRpdCcpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhbmVsKS50b0JlSGlkZGVuKCk7cGFnZS5fX2RpYWxvZz1kPT5kLmFjY2VwdCgpO2F3YWl0IHBhZ2UubG9jYXRvcignI2NhbmNlbCcpLmNsaWNrKCk7XG4gIC8vIO2bhOuztOulvCDrtojrn6zsmKTripQg7KSR7JeQIOuLpOuluCDsmIHsg4HsnYQg6rOg66W066m0IOuCoeydgCDsnZHri7XsnYAg67KE66aw64ukLlxuICBsZXQgaG9sZDthd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovZGljdGlvbmFyeS1jYW5kaWRhdGVzJyxhc3luYyByPT57YXdhaXQgbmV3IFByb21pc2UoeD0+aG9sZD14KTtyZXR1cm4gci5mdWxmaWxsKHtqc29uOntkaWN0aW9uYXJ5X3ZlcnNpb246J3FhJyxvbWl0dGVkOjAsY2FuZGlkYXRlc319KTt9KTtcbiAgYXdhaXQgc2F2ZUVkaXQoJ+2VmeyKtSDrhLfsp7gg7KCA7J6lJyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjbmV4dCcpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLnNlbGVjdGVkPT09J3Jldmlldy1iJyYmIXN0YXRlLmxvYWRpbmcpO2hvbGQoKTthd2FpdCBwYWdlLndhaXRGb3JUaW1lb3V0KDMwMCk7YXdhaXQgZXhwZWN0KHBhbmVsKS50b0JlSGlkZGVuKCk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgYmF0Y2ggWklQOiBwbGFuLCBwYXJ0aWFsIGV4Y2x1c2lvbiwgcG9sbGluZyBmYWlsdXJlLCBleHBpcnksIGNhbmNlbCBhbmQgc3RhbGUgdGFzayAoJHt0aGVtZX0pYCxhc3luYygpPT57XG4gbGV0IHRhc2s9e2lkOidyZW1lbWJlcmVkLXRhc2snLHN0YXRlOidxdWV1ZWQnfSxwb2xscz1bJ2Vycm9yJ10scGxhbkZhaWw9ZmFsc2UsY2FuY2VsRmFpbD1mYWxzZSxnYXRlPW51bGw7XG4gY29uc3Qgc2V0dXA9YXN5bmMgcGFnZT0+e1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvYmF0Y2hlcy8qL2Rvd25sb2FkLXBsYW4/Kicscj0+e2NvbnN0IHU9bmV3IFVSTChyLnJlcXVlc3QoKS51cmwoKSk7aWYocGxhbkZhaWwpcmV0dXJuIHIuZnVsZmlsbCh7c3RhdHVzOjQwOSxqc29uOntkZXRhaWw6J+2VqeyEsSDqs4Ttmo0g7Jik66WYJ319KTtcbiAgIHJldHVybiByLmZ1bGZpbGwoe2pzb246e2JhdGNoX2lkOidCJyxmb3JtYXQ6dS5zZWFyY2hQYXJhbXMuZ2V0KCdmb3JtYXQnKSxlbmNvZGluZzp1LnNlYXJjaFBhcmFtcy5nZXQoJ2VuY29kaW5nJykscGxhbl9rZXk6J2snLHRvdGFsOjMsYXZhaWxhYmxlOjIsZXhjbHVkZWRfY291bnQ6MSxmaWxlczpbe2ZpbGVuYW1lOidhLnNydCcscmVsYXRpdmVfcGF0aDonYS5tcDQnfSx7ZmlsZW5hbWU6J2Iuc3J0JyxyZWxhdGl2ZV9wYXRoOidiLm1wNCd9XSxleGNsdWRlZDpbe3JlbGF0aXZlX3BhdGg6J2MubXA0JyxyZWFzb246J+y2lOuhoCDrr7jsmYTro4wnfV19fSk7fSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9iYXRjaGVzLyovZG93bmxvYWRzJyxyPT57dGFzaz17aWQ6J1QxJyxiYXRjaF9pZDpyLnJlcXVlc3QoKS51cmwoKS5zcGxpdCgnLycpWzVdLGZvcm1hdDonbXA0JyxzdGF0ZToncXVldWVkJyxhdmFpbGFibGU6Mixjb21wbGV0ZWQ6MCxyZW5kZXJfdG90YWw6MixyZW5kZXJfY29tcGxldGVkOjB9O3JldHVybiByLmZ1bGZpbGwoe2pzb246dGFza30pO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKC9cXC9hcGlcXC9iYXRjaC1kb3dubG9hZHNcXC9bXi9dKyQvLGFzeW5jIHI9PntpZihnYXRlKWF3YWl0IGdhdGU7Y29uc3QgbmV4dD1wb2xscy5sZW5ndGg/cG9sbHMuc2hpZnQoKTpudWxsO2lmKG5leHQ9PT0nZXJyb3InKXJldHVybiByLmZ1bGZpbGwoe3N0YXR1czo0MDQsanNvbjp7ZGV0YWlsOiftlanshLEg7J6R7JeFIOyXhuydjCd9fSk7aWYobmV4dCl0YXNrPXsuLi50YXNrLC4uLm5leHR9O3JldHVybiByLmZ1bGZpbGwoe2pzb246dGFza30pO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvYmF0Y2gtZG93bmxvYWRzLyovY2FuY2VsJyxyPT5jYW5jZWxGYWlsP3IuZnVsZmlsbCh7c3RhdHVzOjQwOSxqc29uOntkZXRhaWw6J+2VqeyEsSDst6jshowg7Iuk7YyoJ319KTpyLmZ1bGZpbGwoe2pzb246ey4uLnRhc2ssc3RhdGU6J2NhbmNlbGxlZCd9fSkpO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvYmF0Y2gtZG93bmxvYWRzLyovZmlsZScscj0+ci5mdWxmaWxsKHtzdGF0dXM6MjAwLGNvbnRlbnRUeXBlOidhcHBsaWNhdGlvbi96aXAnLGhlYWRlcnM6eydDb250ZW50LURpc3Bvc2l0aW9uJzonYXR0YWNobWVudDsgZmlsZW5hbWU9XCJ4LnppcFwiJ30sYm9keTonUEsnfSkpO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvY29uZmlnJyxhc3luYyByPT57Y29uc3QgcmVzPWF3YWl0IHIuZmV0Y2goKSxjPWF3YWl0IHJlcy5qc29uKCk7Yy5mZm1wZWc9e2F2YWlsYWJsZTp0cnVlLHJlYXNvbjonJ307cmV0dXJuIHIuZnVsZmlsbCh7cmVzcG9uc2U6cmVzLGpzb246Y30pO30pO1xuIH07XG4gY29uc3Qge3BhZ2UsZXJyb3JzLGNvbnRleHR9PWF3YWl0IG9wZW4oJ3JldmlldycsdGhlbWUse3NldHVwLHN0b3JhZ2U6eydzdWJ0aXRsZS1iYXRjaC1kb3dubG9hZCc6J3JlbWVtYmVyZWQtdGFzayd9fSk7XG4gdHJ5e1xuICAvLyDquLDslrXtlZwg7J6R7JeF7J2AIOyLnOyekSDsi5wg7IOB7YOc66W8IO2ZleyduO2VmOqzoCwgNDA0IOuptCDsi6TtjKjroZwg7ZGc7Iuc7ZWY6rOgIOyeiuuKlOuLpC5cbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2JhdGNoLWRvd25sb2FkLXN0YXR1cycpKS50b0NvbnRhaW5UZXh0KCftlanshLEg7J6R7JeFIOyXhuydjCcpO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5CYW5ndWxTdG9yYWdlLmdldEl0ZW0oJ3N1YnRpdGxlLWJhdGNoLWRvd25sb2FkJykpKS50b0JlTnVsbCgpO1xuICAvLyDqs4Ttmo0g7Jik66WYLCDqt7jri6TsnYwgTVA0IOygnOyZuOqwgCDsnojripQg7J2867aAIOqzhO2ajS5cbiAgY29uc3Qgc3RhcnQ9cGFnZS5sb2NhdG9yKCcjYmF0Y2gtZG93bmxvYWQtc3RhcnQnKTtwbGFuRmFpbD10cnVlO2F3YWl0IHN0YXJ0LmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCdbZGF0YS1iYXRjaC1mb3JtYXQ9c3J0XScpLmNsaWNrKCk7YXdhaXQgdG9hc3QocGFnZSwn7ZWp7ISxIOqzhO2ajSDsmKTrpZgnKTtwbGFuRmFpbD1mYWxzZTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZWRpdCcpLmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudCB0ZXh0YXJlYScpLmZpcnN0KCkuZmlsbCgnWklQIOyghCDrr7jsoIDsnqUnKTtcbiAgYXdhaXQgc3RhcnQuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJ1tkYXRhLWJhdGNoLWZvcm1hdD1tcDRdJykuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYmF0Y2gtZG93bmxvYWQtZGlhbG9nJykpLnRvQmVWaXNpYmxlKCk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNiYXRjaC1jb25maXJtLWRpcnR5JykpLnRvQmVWaXNpYmxlKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2JhdGNoLWNvbmZpcm0tbXA0JykpLnRvQmVWaXNpYmxlKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2JhdGNoLWNvbmZpcm0tZXhjbHVkZWQgbGknKSkudG9IYXZlVGV4dCgnYy5tcDQ6IOy2lOuhoCDrr7jsmYTro4wnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYmF0Y2gtY29uZmlybS1zdWJtaXQnKSkudG9IYXZlVGV4dCgn6rCA64ql7ZWcIDLqsJzrp4wgWklQIOykgOu5hCcpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNiYXRjaC1jb25maXJtLWNsb3NlJykuY2xpY2soKTtwYWdlLl9fZGlhbG9nPWQ9PmQuYWNjZXB0KCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjY2FuY2VsJykuY2xpY2soKTtcbiAgYXdhaXQgc3RhcnQuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNiYXRjaC1kb3dubG9hZC1lbmNvZGluZycpLnNlbGVjdE9wdGlvbignY3A5NDknKTtjb25zdCBwbGFuPXBhZ2Uud2FpdEZvclJlcXVlc3QoJyoqL2Rvd25sb2FkLXBsYW4/KicpO2F3YWl0IHBhZ2UubG9jYXRvcignW2RhdGEtYmF0Y2gtZm9ybWF0PXNtaV0nKS5jbGljaygpO2V4cGVjdCgoYXdhaXQgcGxhbikudXJsKCkpLnRvQ29udGFpbignZW5jb2Rpbmc9Y3A5NDknKTtcbiAgLy8g7KCc7LacIO2bhCDroIzrjZTrp4HCt+yVley2leydhCDqsbDss5Ag7KSA67mEIOyZhOujjOq5jOyngCwgWklQIOydgCDsnpDrj5nsnLzroZwg7ZWcIOuyiOunjCDrgrTroKTrsJvripTri6QuXG4gIHBvbGxzPVt7c3RhdGU6J3JlbmRlcmluZycscmVuZGVyX2NvbXBsZXRlZDoxLGN1cnJlbnRfbmFtZTonYS5tcDQnfSx7c3RhdGU6J3ppcHBpbmcnLHJlbmRlcl9jb21wbGV0ZWQ6Mixjb21wbGV0ZWQ6MX0se3N0YXRlOidyZWFkeScsY29tcGxldGVkOjJ9LHtzdGF0ZToncmVhZHknLGNvbXBsZXRlZDoyfV07XG4gIGNvbnN0IGRsPXBhZ2Uud2FpdEZvckV2ZW50KCdkb3dubG9hZCcpO2F3YWl0IHBhZ2UubG9jYXRvcignI2JhdGNoLWNvbmZpcm0tc3VibWl0JykuY2xpY2soKTthd2FpdCBkbDthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYmF0Y2gtZG93bmxvYWQtc3RhdHVzJykpLnRvQ29udGFpblRleHQoJ1pJUCDspIDruYQg7JmE66OMJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2JhdGNoLWRvd25sb2FkLWZpbGUnKSkudG9CZVZpc2libGUoKTtcbiAgLy8g7KeB7KCRIOuwm+q4sDog7JWE7KeBIOuCtOugpOuwm+uKlCDspJHsnbTrqbQg7IOIIOuLpOyatOuhnOuTnCDsl4bsnYwsIOunjOujjOuptCDsmKTrpZguXG4gIGNvbnN0IGZpbGU9cGFnZS5sb2NhdG9yKCcjYmF0Y2gtZG93bmxvYWQtZmlsZScpLHN0YXR1cz1wYWdlLmxvY2F0b3IoJyNiYXRjaC1kb3dubG9hZC1zdGF0dXMnKTtcbiAgcG9sbHM9W3tzdGF0ZToncmVhZHknLGRvd25sb2FkaW5nOnRydWV9XTthd2FpdCBmaWxlLmV2YWx1YXRlKGI9PntiLmhpZGRlbj1mYWxzZTtiLmRpc2FibGVkPWZhbHNlO2IuY2xpY2soKTt9KTthd2FpdCBleHBlY3Qoc3RhdHVzKS50b0NvbnRhaW5UZXh0KCdaSVAg7KCE7IahIOykkScpO1xuICBwb2xscz1be3N0YXRlOidleHBpcmVkJyxkb3dubG9hZGluZzpmYWxzZX1dO2F3YWl0IGZpbGUuZXZhbHVhdGUoYj0+e2IuaGlkZGVuPWZhbHNlO2IuZGlzYWJsZWQ9ZmFsc2U7Yi5jbGljaygpO30pO2F3YWl0IGV4cGVjdChzdGF0dXMpLnRvQ29udGFpblRleHQoJ1pJUCDrs7TqtIAg7Iuc6rCEIOunjOujjCcpO1xuICAvLyDst6jshow6IOyLpO2MqCDtm4Qg7ISx6rO1LlxuICB0YXNrPXsuLi50YXNrLHN0YXRlOidxdWV1ZWQnLGRvd25sb2FkaW5nOmZhbHNlfTtwb2xscz1bXTtjYW5jZWxGYWlsPXRydWU7YXdhaXQgcGFnZS5sb2NhdG9yKCcjYmF0Y2gtZG93bmxvYWQtY2FuY2VsJykuZXZhbHVhdGUoYj0+e2IuaGlkZGVuPWZhbHNlO2IuY2xpY2soKTt9KTthd2FpdCB0b2FzdChwYWdlLCftlanshLEg7Leo7IaMIOyLpO2MqCcpO1xuICBjYW5jZWxGYWlsPWZhbHNlO2F3YWl0IHBhZ2UubG9jYXRvcignI2JhdGNoLWRvd25sb2FkLWNhbmNlbCcpLmV2YWx1YXRlKGI9PmIuY2xpY2soKSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2JhdGNoLWRvd25sb2FkLXN0YXR1cycpKS50b0NvbnRhaW5UZXh0KCfst6jshozrkKgnKTtcbiAgLy8g7ZqM6reAIEY4OiDst6jshozqsIAg7J2R64u17ZWgIOuVjCDsp4Ttlokg7KSR7J20642YIOyhsO2ajOqwgCDrjIDquLAg7IOB7YOc66W8IOuQmOyCtOumrOuptCDslYgg65Cc64ukLlxuICBsZXQgb3BlbjtnYXRlPW5ldyBQcm9taXNlKHI9Pm9wZW49cik7YXdhaXQgc3RhcnQuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJ1tkYXRhLWJhdGNoLWZvcm1hdD10eHRdJykuY2xpY2soKTtjb25zdCBwb2xsZWQ9cGFnZS53YWl0Rm9yUmVxdWVzdCgvXFwvYXBpXFwvYmF0Y2gtZG93bmxvYWRzXFwvVDEkLyk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjYmF0Y2gtY29uZmlybS1zdWJtaXQnKS5jbGljaygpO2F3YWl0IHBvbGxlZDtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjYmF0Y2gtZG93bmxvYWQtY2FuY2VsJykuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjYmF0Y2gtZG93bmxvYWQtc3RhdHVzJykpLnRvQ29udGFpblRleHQoJ+y3qOyGjOuQqCcpO29wZW4oKTtnYXRlPW51bGw7YXdhaXQgcGFnZS53YWl0Rm9yVGltZW91dCg1MDApO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNiYXRjaC1kb3dubG9hZC1zdGF0dXMnKSkudG9Db250YWluVGV4dCgn7Leo7IaM65CoJyk7XG4gIC8vIOygnOy2nCDsi6TtjKjripQg64yA7ZmU7IOB7J6Q66W8IOyXtOyWtCDrkZDqs6AsIOq3uOyCrOydtCDrsJTrgJAg66y27J2M7J2YIOqzhO2ajeydgCDrsoTrprDri6QuXG4gIGF3YWl0IHN0YXJ0LmNsaWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCdbZGF0YS1iYXRjaC1mb3JtYXQ9dHh0XScpLmNsaWNrKCk7YXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL2JhdGNoZXMvKi9kb3dubG9hZHMnLHI9PnIuZnVsZmlsbCh7c3RhdHVzOjQwOSxqc29uOntkZXRhaWw6J+2VqeyEsSDspIDruYQg6rGw67aAJ319KSx7dGltZXM6MX0pO2F3YWl0IHBhZ2UubG9jYXRvcignI2JhdGNoLWNvbmZpcm0tc3VibWl0JykuY2xpY2soKTthd2FpdCB0b2FzdChwYWdlLCftlanshLEg7KSA67mEIOqxsOu2gCcpO2F3YWl0IHBhZ2UubG9jYXRvcignI2JhdGNoLWNvbmZpcm0tY2xvc2UnKS5jbGljaygpO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZShhc3luYygpPT57Y29uc3QgZj13aW5kb3cuZmV0Y2gsYj1zdGF0ZS5iYXRjaDt3aW5kb3cuZmV0Y2g9YXN5bmMoLi4uYSk9Pntjb25zdCByPWF3YWl0IGYoLi4uYSk7c3RhdGUuYmF0Y2g9ey4uLmIsaWQ6J3N3aXRjaGVkJ307cmV0dXJuIHI7fTtkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCdbZGF0YS1iYXRjaC1mb3JtYXQ9dHh0XScpLmRpc2FibGVkPWZhbHNlO2RvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJ1tkYXRhLWJhdGNoLWZvcm1hdD10eHRdJykuY2xpY2soKTthd2FpdCBuZXcgUHJvbWlzZShyPT5zZXRUaW1lb3V0KHIsNTAwKSk7d2luZG93LmZldGNoPWY7Y29uc3Qgb3Blbj1kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjYmF0Y2gtZG93bmxvYWQtZGlhbG9nJykub3BlbjtzdGF0ZS5iYXRjaD1iO3JldHVybiBvcGVuO30pKS50b0JlKGZhbHNlKTtcbiAgLy8g64uk66W4IOustuydjCDsnpHsl4XsnZgg7IOB7YOcIOykhOqzvCDsmIHsg4Eg7J2066aE7J20IOyeiOuKlCDsi6TtjKgg7J6R7JeF7J2YIOyDge2DnCDspIQuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntCYXRjaERvd25sb2FkVUkudXBkYXRlKCk7fSk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57c3RhdGUuYmF0Y2g9ey4uLnN0YXRlLmJhdGNofTtyZXR1cm4gZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI2JhdGNoLWRvd25sb2FkLXdyYXAnKS5oaWRkZW47fSkpLnRvQmUoZmFsc2UpO1xuICBleHBlY3QoZXJyb3JzKS50b0VxdWFsKFtdKTtcbiB9ZmluYWxseXthd2FpdCBjb250ZXh0LmNsb3NlKCk7fVxufSk7XG5cbnRlc3QoYGhpc3RvcnkgZGlhbG9nOiBsb2FkIGZhaWx1cmUsIHNlbGVjdCBhbGwsIHJlc3RvcmUsIGZhaWxlZCBjaGFuZ2UgYW5kIHBlbmRpbmcgY2xvc2UgKCR7dGhlbWV9KWAsYXN5bmMoKT0+e1xuIGNvbnN0IHtwYWdlLGVycm9ycyxjb250ZXh0fT1hd2FpdCBvcGVuKCdoaXN0b3J5Jyx0aGVtZSk7XG4gdHJ5e1xuICBjb25zdCB0PWF3YWl0IHRva2VuKHBhZ2UpLHVybD1wYWdlLnVybCgpLnJlcGxhY2UoL1xcLyQvLCcnKTthd2FpdCBwYWdlLnJlcXVlc3QucG9zdCh1cmwrJy9hcGkvcWEvaGlzdG9yeS1zZWVkJyx7aGVhZGVyczp7J1gtV29ya3NwYWNlLVRva2VuJzp0LE9yaWdpbjp1cmx9fSk7XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9oaXN0b3J5PyonLHI9PnIuZnVsZmlsbCh7c3RhdHVzOjUwMCxqc29uOntkZXRhaWw6J+2VqeyEsSDquLDroZ0g7Jik66WYJ319KSx7dGltZXM6MX0pO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNtYW5hZ2UtaGlzdG9yeScpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2hpc3RvcnktbWVzc2FnZScpKS50b0hhdmVUZXh0KCftlanshLEg6riw66GdIOyYpOulmCcpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LWFwcGx5JykpLnRvQmVEaXNhYmxlZCgpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LXJlZnJlc2gnKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yQWxsKCcjaGlzdG9yeS1saXN0IC5oaXN0b3J5LXJvdycpLmxlbmd0aD49MyYmIWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNoaXN0b3J5LXJlZnJlc2gnKS5kaXNhYmxlZCk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJy5oaXN0b3J5LWJsb2NrZWQnKS5maXJzdCgpKS50b0JlVmlzaWJsZSgpO1xuICAvLyDsoITssrQg7ISg7YOdIO2bhCDtlZjrgpgg7ZW07KCcOiDsoITssrQg7LK07YGs67CV7Iqk6rCAIOykkeqwhCDsg4Htg5zqsIAg65Cc64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LXNlbGVjdC1hbGwnKS5jaGVjaygpO2NvbnN0IGNvdW50PWF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pk51bWJlcihkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjaGlzdG9yeS1zZWxlY3RlZCcpLnRleHRDb250ZW50Lm1hdGNoKC9cXGQrLylbMF0pKTtleHBlY3QoY291bnQpLnRvQmVHcmVhdGVyVGhhbigxKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjaGlzdG9yeS1saXN0IGlucHV0Om5vdChbZGlzYWJsZWRdKScpLmZpcnN0KCkudW5jaGVjaygpO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjaGlzdG9yeS1zZWxlY3QtYWxsJykuaW5kZXRlcm1pbmF0ZSkpLnRvQmUodHJ1ZSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2hpc3RvcnktbGlzdCBpbnB1dDpub3QoW2Rpc2FibGVkXSknKS5maXJzdCgpLmNoZWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjaGlzdG9yeS1zZWxlY3QtYWxsJykudW5jaGVjaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LXNlbGVjdGVkJykpLnRvSGF2ZVRleHQoJzDqsJwg7ISg7YOdJyk7XG4gIC8vIOyLpO2MqO2VnCDrs4Dqsr3snYAg66qp66Gd7J2EIOuLpOyLnCDrtojrn6zsmYDrj4Qg66y46rWs66W8IOyngO2CpOqzoCwg64yA6riwIOykkeyXkOuKlCBFc2NhcGUg6rCAIOunie2ejOuLpC5cbiAgbGV0IHJlbGVhc2U7YXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL2hpc3RvcnknLGFzeW5jIHI9PntpZihyLnJlcXVlc3QoKS5tZXRob2QoKSE9PSdQT1NUJylyZXR1cm4gci5jb250aW51ZSgpO2F3YWl0IG5ldyBQcm9taXNlKHg9PnJlbGVhc2U9eCk7cmV0dXJuIHIuZnVsZmlsbCh7c3RhdHVzOjQwOSxqc29uOntkZXRhaWw6J+2VqeyEsSDsgq3soJwg6rGw67aAJ319KTt9KTtcbiAgcGFnZS5fX2RpYWxvZz1kPT5kLmFjY2VwdCgpO2F3YWl0IHBhZ2UubG9jYXRvcignI2hpc3RvcnktbGlzdCAuaGlzdG9yeS1yb3cgYnV0dG9uOm5vdChbZGlzYWJsZWRdKScpLmZpcnN0KCkuY2xpY2soKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjaGlzdG9yeS1jbG9zZScpKS50b0JlRGlzYWJsZWQoKTtcbiAgYXdhaXQgcGFnZS5rZXlib2FyZC5wcmVzcygnRXNjYXBlJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2hpc3RvcnktZGlhbG9nJykpLnRvQmVWaXNpYmxlKCk7cmVsZWFzZSgpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LW1lc3NhZ2UnKSkudG9IYXZlVGV4dCgn7ZWp7ISxIOyCreygnCDqsbDrtoAnKTthd2FpdCB0b2FzdChwYWdlLCftlanshLEg7IKt7KCcIOqxsOu2gCcpO1xuICBhd2FpdCBwYWdlLnVucm91dGUoJyoqL2FwaS9oaXN0b3J5Jyk7XG4gIC8vIO2ctOyngO2GtSDrs7TquLA6IOuqqOuRkCDrs7Xsm5DtlZwg65KkIOu5iCDtmZTrqbQg66y46rWsLCDqt7jri6TsnYwg7Zmc7ISxIOuztOq4sC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCdbZGF0YS1oaXN0b3J5LXZpZXc9dHJhc2hdJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+IWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNoaXN0b3J5LXJlZnJlc2gnKS5kaXNhYmxlZCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2hpc3Rvcnktc2VsZWN0LWxhYmVsJykpLnRvSGF2ZVRleHQoJ+2ctOyngO2GtSDquLDroZ0g7KCE7LK0IOyEoO2DnScpO1xuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LXNlbGVjdC1hbGwnKS5jaGVjaygpO2F3YWl0IHBhZ2UubG9jYXRvcignI2hpc3RvcnktYXBwbHknKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT4hZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI2hpc3RvcnktcmVmcmVzaCcpLmRpc2FibGVkJiZkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcuaGlzdG9yeS1lbXB0eScpKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcuaGlzdG9yeS1lbXB0eScpKS50b0hhdmVUZXh0KCftnLTsp4DthrXsnbQg67mE7Ja0IOyeiOyKteuLiOuLpC4nKTtcbiAgLy8g7LKrIOyYgeyDgeydtCDsl4bqs6Ag7IOB7YOc66W8IOuqqOultOuKlCDquLDroZ3snYAg6riw67O46rCS7Jy866GcIOq3uOumsOuLpC5cbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL2hpc3Rvcnk/Kicscj0+ci5mdWxmaWxsKHtqc29uOntpdGVtczpbe2lkOid4JyxjcmVhdGVkOjAsZmlyc3RfbmFtZTpudWxsLHZpZGVvX2NvdW50OjAsc3RhdGU6J215c3RlcnknLGNhbl9kZWxldGU6ZmFsc2UsYmxvY2tlZF9yZWFzb246J+2VqeyEsSDssKjri6gnfV0sYWN0aXZlX2NvdW50OjEsdHJhc2hfY291bnQ6MH19KSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignW2RhdGEtaGlzdG9yeS12aWV3PWFjdGl2ZV0nKS5jbGljaygpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LWxpc3Qgc3Ryb25nJykpLnRvSGF2ZVRleHQoJ+yYgeyDgSDsl4bripQg7J6R7JeFJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2hpc3RvcnktbGlzdCcpKS50b0NvbnRhaW5UZXh0KCdteXN0ZXJ5Jyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2hpc3RvcnktZGVsZXRlLWFsbCcpKS50b0JlRGlzYWJsZWQoKTtcbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoYXN5bmMoKT0+e2xldCBuPTA7Y29uc3QgZj13aW5kb3cuZmV0Y2g7d2luZG93LmZldGNoPSguLi5hKT0+e24rKztyZXR1cm4gZiguLi5hKTt9O2RvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNoaXN0b3J5LWRlbGV0ZS1hbGwnKS5kaXNhYmxlZD1mYWxzZTtkb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjaGlzdG9yeS1kZWxldGUtYWxsJykuY2xpY2soKTt3aW5kb3cuZmV0Y2g9ZjtyZXR1cm4gbjt9KSkudG9CZSgwKTtcbiAgLy8g64ur7Z6MIOuMgO2ZlOyDgeyekOyXkCDrjIDtlZwg64qm7J2AIOydkeuLteydgCDrrLTsi5ztlZzri6QuXG4gIGxldCBsYXRlO2F3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9oaXN0b3J5PyonLGFzeW5jIHI9Pnthd2FpdCBuZXcgUHJvbWlzZSh4PT5sYXRlPXgpO3JldHVybiByLmZ1bGZpbGwoe2pzb246e2l0ZW1zOltdLGFjdGl2ZV9jb3VudDowLHRyYXNoX2NvdW50OjB9fSk7fSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjaGlzdG9yeS1yZWZyZXNoJykuY2xpY2soKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNoaXN0b3J5LWNsb3NlJykuY2xpY2soKTtsYXRlKCk7YXdhaXQgcGFnZS53YWl0Rm9yVGltZW91dCgyMDApO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+ZG9jdW1lbnQuYWN0aXZlRWxlbWVudC5pZCkpLnRvQmUoJ21hbmFnZS1oaXN0b3J5Jyk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzdGF0ZS5jb25maWcuY2FwYWJpbGl0aWVzLmJhdGNoX2hpc3Rvcnk9MDtIaXN0b3J5VUkudXBkYXRlKCk7fSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI21hbmFnZS1oaXN0b3J5JykpLnRvQmVEaXNhYmxlZCgpO2V4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNtYW5hZ2UtaGlzdG9yeScpLmdldEF0dHJpYnV0ZSgndGl0bGUnKSkudG9Db250YWluKCfri6Tsi5wg7Iuc7J6RJyk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgcGxheWVyOiBjYXB0aW9uIHRyYWNrIGZhaWx1cmVzLCBtZWRpYSBlcnJvcnMsIHNlZWsgZmFsbGJhY2tzIGFuZCBmb2xsb3cgdG9nZ2xlICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBsZXQgcHJldmlldz0nb2snLHNvdXJjZT0nb2snLGhlYWQ9J29rJztcbiBjb25zdCBzZXR1cD1hc3luYyBwYWdlPT57XG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvKi9wcmV2aWV3PyonLGFzeW5jIHI9PntpZihwcmV2aWV3PT09J2Vycm9yJylyZXR1cm4gci5mdWxmaWxsKHtzdGF0dXM6NDA5LGpzb246e2RldGFpbDon7ZWp7ISxIOuvuOumrOuztOq4sCDsmKTrpZgnfX0pO2lmKHByZXZpZXc9PT0nYmFkJylyZXR1cm4gci5mdWxmaWxsKHtqc29uOnt0ZXh0OifsnpjrqrvrkJwgVlRUJ319KTtyZXR1cm4gci5jb250aW51ZSgpO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zL3Jldmlldy1iL3NvdXJjZScscj0+e2lmKHIucmVxdWVzdCgpLm1ldGhvZCgpPT09J0hFQUQnKXJldHVybiBoZWFkPT09J2Fib3J0Jz9yLmFib3J0KCdjb25uZWN0aW9ucmVmdXNlZCcpOnIuZnVsZmlsbCh7c3RhdHVzOmhlYWQ9PT0nNDA0Jz80MDQ6NTAwLGJvZHk6Jyd9KTtyZXR1cm4gci5mdWxmaWxsKHtzdGF0dXM6NDA0LGJvZHk6Jyd9KTt9KTtcbiB9O1xuIGNvbnN0IHtwYWdlLGVycm9ycyxjb250ZXh0fT1hd2FpdCBvcGVuKCdyZXZpZXcnLHRoZW1lLHtzZXR1cH0pO1xuIHRyeXtcbiAgY29uc3QgY2M9cGFnZS5sb2NhdG9yKCcjY2MtdG9nZ2xlJyksdmVyc2lvbj1wYWdlLmxvY2F0b3IoJyNjYy12ZXJzaW9uJyksc3RhdHVzPXBhZ2UubG9jYXRvcignI3BsYXllci1zdGF0dXMnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjcGxheWVyLXRvZ2dsZScpLmNsaWNrKCk7YXdhaXQgZXhwZWN0KGNjKS50b0JlRW5hYmxlZCgpO1xuICAvLyDsnpDrp4kg7ZGc7Iuc66W8IO2GoOq4gO2VnCDrkqQg7J6Q66eJIOuUsOudvOqwgOq4sCDssrTtgazrsJXsiqTripQg6rCV7KCcIOuUsOudvOqwgOq4sOulvCDsnbzsnLztgqjri6QuXG4gIGF3YWl0IGNjLmNsaWNrKCk7YXdhaXQgZXhwZWN0KGNjKS50b0hhdmVUZXh0KCfsnpDrp4kg7Lyc6riwJyk7YXdhaXQgY2MuY2xpY2soKTthd2FpdCBleHBlY3QoY2MpLnRvSGF2ZVRleHQoJ+yekOuniSDrgYTquLAnKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZm9sbG93LWNhcHRpb24nKS51bmNoZWNrKCk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjZm9sbG93LWNhcHRpb24nKS5jaGVjaygpO1xuICAvLyDquLDrs7ggdGV4dCB0cmFjayBtb2RlIOuzgO2ZlOuKlCDrlLDrnbwg67CY7JiB7ZWY6rOgLCDtirjrnpnsnYQg67CU6r6464qUIOykkeyXkOuKlCDrrLTsi5ztlZzri6QuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntjb25zdCB0PWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNyZXZpZXctdmlkZW8nKS50ZXh0VHJhY2tzWzBdO3QubW9kZT0naGlkZGVuJzt9KTthd2FpdCBleHBlY3QoY2MpLnRvSGF2ZVRleHQoJ+yekOuniSDsvJzquLAnKTthd2FpdCBjYy5jbGljaygpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5kaXNwYXRjaEV2ZW50KG5ldyBFdmVudCgnZnVsbHNjcmVlbmNoYW5nZScpKSk7XG4gIC8vIOuvuOumrOuztOq4sCDsmKTrpZjsmYAg7ZW07ISdIOyViCDrkJjripQg7Yq4656Z7J2AIOyVjOumrOqzoCBDQyDrpbwg64GI64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNlZGl0JykuY2xpY2soKTtwcmV2aWV3PSdlcnJvcic7YXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudCB0ZXh0YXJlYScpLmZpcnN0KCkuZmlsbCgn66+466as67O06riwIOyYpOulmCDsnKDrsJwnKTthd2FpdCBleHBlY3QodmVyc2lvbikudG9Db250YWluVGV4dCgnQ0Mg66+466as67O06riwIOyLpO2MqDog7ZWp7ISxIOuvuOumrOuztOq4sCDsmKTrpZgnLHt0aW1lb3V0OjEwMDAwfSk7YXdhaXQgZXhwZWN0KGNjKS50b0JlRGlzYWJsZWQoKTtcbiAgcHJldmlldz0nYmFkJzthd2FpdCBwYWdlLmxvY2F0b3IoJy5zZWdtZW50IHRleHRhcmVhJykuZmlyc3QoKS5maWxsKCfsnpjrqrvrkJwg7Yq4656ZIOycoOuwnCcpO2F3YWl0IGV4cGVjdCh2ZXJzaW9uKS50b0NvbnRhaW5UZXh0KCdDQyDtirjrnpnsnYQg7J297KeAIOuqu+2WiOyKteuLiOuLpCcse3RpbWVvdXQ6MTAwMDB9KTtcbiAgcHJldmlldz0nb2snO2F3YWl0IHBhZ2UubG9jYXRvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5maXJzdCgpLmZpbGwoJ+ygleyDgSDtirjrnpkg67O16rWsJyk7YXdhaXQgZXhwZWN0KGNjKS50b0JlRW5hYmxlZCh7dGltZW91dDoxMDAwMH0pO1xuICAvLyDruaDrpbgg7Jew7IaNIOyImOygleydgCDrjIDquLAg7KSR7J24IO2KuOuemeydhCDrjIDssrTtlZzri6QuXG4gIGZvcihjb25zdCB0IG9mIFsn7Jew7IaNIDEnLCfsl7Dsho0gMicsJ+yXsOyGjSAzJ10pYXdhaXQgcGFnZS5sb2NhdG9yKCcuc2VnbWVudCB0ZXh0YXJlYScpLmZpcnN0KCkuZmlsbCh0KTthd2FpdCBleHBlY3QoY2MpLnRvQmVFbmFibGVkKHt0aW1lb3V0OjEwMDAwfSk7XG4gIHBhZ2UuX19kaWFsb2c9ZD0+ZC5hY2NlcHQoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjYW5jZWwnKS5jbGljaygpO1xuICAvLyBwbGF5KCkg6rGw67aA64qUIOyngeygkSDsnqzsg50g7JWI64K066W8IOuCqOq4sOqzoCwg66qo66W064qUIOyekOunieycvOuhnOydmCDsnbTrj5nsnYAg7JWE66y0IOydvCDsl4bri6QuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pnt3aW5kb3cuX19wbGF5PUhUTUxNZWRpYUVsZW1lbnQucHJvdG90eXBlLnBsYXk7SFRNTE1lZGlhRWxlbWVudC5wcm90b3R5cGUucGxheT0oKT0+UHJvbWlzZS5yZWplY3QobmV3IERPTUV4Y2VwdGlvbignYmxvY2tlZCcsJ05vdEFsbG93ZWRFcnJvcicpKTt9KTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VidGl0bGUtcm93cyAuY3VlLWp1bXAnKS5udGgoMikuY2xpY2soKTthd2FpdCBleHBlY3Qoc3RhdHVzKS50b0hhdmVUZXh0KCftlbTri7kg7Iuc7KCQ7Jy866GcIOydtOuPme2WiOyKteuLiOuLpC4g7JiB7IOB7J2YIOyerOyDnSDrsoTtirzsnYQg64iM65+s7KO87IS47JqULicpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57SFRNTE1lZGlhRWxlbWVudC5wcm90b3R5cGUucGxheT13aW5kb3cuX19wbGF5O30pO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57Y29uc3QgYj1kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjc3VidGl0bGUtcm93cyAuY3VlLWp1bXAnKTtiLmRhdGFzZXQuY3VlPSdtaXNzaW5nJztiLmNsaWNrKCk7fSk7XG4gIC8vIOyXhOqyqe2VnCDsnbTrj5k6IOydtOuvuCDrqqntkZzrqbQg67CU66GcIOuBneuCmOqzoCwg64Gd7J2EIOuEmOuKlCDsnbTrj5nsnYAg7J6Y6528IOunnuy2mOuLpC5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoYXN5bmMoKT0+e2NvbnN0IHY9ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI3Jldmlldy12aWRlbycpO3YuY3VycmVudFRpbWU9NTthd2FpdCBuZXcgUHJvbWlzZShyPT52LmFkZEV2ZW50TGlzdGVuZXIoJ3NlZWtlZCcscix7b25jZTp0cnVlfSkpO3JldHVybiBbYXdhaXQgUmV2aWV3UGxheWVyLnNlZWsoNSx7c3RyaWN0OnRydWUsYXV0b3BsYXk6ZmFsc2V9KSxhd2FpdCBSZXZpZXdQbGF5ZXIuc2VlaygtMSx7c3RyaWN0OnRydWV9KSxhd2FpdCBSZXZpZXdQbGF5ZXIuc2VlaygxZTkse2F1dG9wbGF5OmZhbHNlfSldO30pKS50b0VxdWFsKFt0cnVlLGZhbHNlLHRydWVdKTtcbiAgLy8g64uk66W4IOyYgeyDgeydmCDrr7jrlJTslrQg7Jik66WYOiBIRUFEIDQwNMK3SEVBRCA1MDDCt+yXsOqysCDsi6TtjKjqsIAg6rCB7J6Q7J2YIOusuOq1rOulvCDqsJbripTri6QuXG4gIGZvcihjb25zdCBbbW9kZSx0ZXh0XSBvZiBbWyc0MDQnLCfsm5Drs7gg7JiB7IOBIO2MjOydvOydhCDssL7snYQg7IiYIOyXhuyKteuLiOuLpCddLFsnNTAwJywn7JiB7IOB7J2EIOu2iOufrOyYpOyngCDrqrvtlojsirXri4jri6QnXSxbJ2Fib3J0Jywn7JiB7IOBIOyXsOqysOyXkCDsi6TtjKjtlojsirXri4jri6QnXV0pe1xuICAgaGVhZD1tb2RlO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzdGF0ZS5zZWxlY3RlZD0ncmV2aWV3LWEnO1Jldmlld1BsYXllci5zeW5jKCk7c3RhdGUuc2VsZWN0ZWQ9J3Jldmlldy1iJztSZXZpZXdQbGF5ZXIuc3luYygpO30pO1xuICAgYXdhaXQgZXhwZWN0KHN0YXR1cykudG9Db250YWluVGV4dCh0ZXh0LHt0aW1lb3V0OjEwMDAwfSk7XG4gIH1cbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI3N1YnRpdGxlLXJvd3MgLmN1ZS1qdW1wJykuZmlyc3QoKSkudG9CZURpc2FibGVkKCk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9PlJldmlld1BsYXllci5zZWVrKDEpKSkudG9CZShmYWxzZSk7XG4gIC8vIO2OmOydtOyngOulvCDrlqDrgpjrqbQg7J6Q66eJ7J2EIOu5hOyatOuLpC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+d2luZG93LmRpc3BhdGNoRXZlbnQobmV3IEV2ZW50KCdwYWdlaGlkZScpKSk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgcHJvZ3Jlc3M6IHdhdmVmb3JtIGFuaW1hdGlvbiwgZmFsbGJhY2sgcHJvZ3Jlc3MsIGNsb2NrLCB3b3JrZXIgZXJyb3JzIGFuZCBzdGFnZXMgKCR7dGhlbWV9KWAsYXN5bmMoKT0+e1xuIGNvbnN0IHM9YXdhaXQgc2VydmVyKCdyZXZpZXcnLHRoZW1lKSxjb250ZXh0PWF3YWl0IGJyb3dzZXIubmV3Q29udGV4dCh7dmlld3BvcnQ6e3dpZHRoOjE0NDAsaGVpZ2h0OjkwMH19KSxwYWdlPWF3YWl0IGNvbnRleHQubmV3UGFnZSgpLGVycm9ycz1bXTtwYWdlLm9uKCdwYWdlZXJyb3InLGU9PmVycm9ycy5wdXNoKFN0cmluZyhlKSkpO1xuIHRyeXtcbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL3JldmlldycsZmFrZVJldmlldyk7YXdhaXQgY29udGV4dC5hZGRJbml0U2NyaXB0KHQ9PmxvY2FsU3RvcmFnZS5zZXRJdGVtKCdiYW5ndWwtdWktdGhlbWUnLHQpLHRoZW1lKTtcbiAgbGV0IHdhdmVmb3JtPSdvayc7YXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL3dhdmVmb3JtJyxyPT53YXZlZm9ybT09PSdhYm9ydCc/ci5hYm9ydCgnY29ubmVjdGlvbnJlZnVzZWQnKTp3YXZlZm9ybT09PSc0MjknP3IuZnVsZmlsbCh7c3RhdHVzOjQyOSxib2R5OicnfSk6d2F2ZWZvcm09PT0nYmFkJz9yLmZ1bGZpbGwoe2pzb246e2R1cmF0aW9uOjEwLHBlYWtzOlsyLDNdfX0pOndhdmVmb3JtPT09JzUwMCc/ci5mdWxmaWxsKHtzdGF0dXM6NTAwLGJvZHk6Jyd9KTpyLmNvbnRpbnVlKCkpO1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvYmF0Y2hlcy8qL2V2ZW50cycscj0+ci5mdWxmaWxsKHtzdGF0dXM6MjA0fSkpO1xuICBhd2FpdCBwYWdlLmdvdG8ocy51cmwpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5zdGF0ZS5yZXN1bHQ/LnNlZ21lbnRzPy5sZW5ndGg9PT0yNCYmIXN0YXRlLmJ1c3kpO1xuICBjb25zdCB0MD1EYXRlLm5vdygpLzEwMDAtMzcwMCxyZW5kZXI9YmF0Y2g9PnBhZ2UuZXZhbHVhdGUoYj0+e3N0YXRlLmJhdGNoPWI7cmVuZGVyUXVldWUoKTtyZW5kZXJQcm9ncmVzcygpO30sYmF0Y2gpO1xuICBjb25zdCBiYXNlPWF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PkpTT04ucGFyc2UoSlNPTi5zdHJpbmdpZnkoc3RhdGUuYmF0Y2gpKSk7Y29uc3Qgam9iPShvdmVyKT0+KHsuLi5iYXNlLmpvYnNbMF0sLi4ub3Zlcn0pO1xuICAvLyDtmZXsoJXrkJwg7KeE7ZaJ66Wg7J2YIOyVoOuLiOuplOydtOyFmCDspp3qsIAo7J20IOusuOunpeyXkOyEnOuKlCDsm4Dsp4HsnoQg7ZeI7JqpKS5cbiAgYXdhaXQgcmVuZGVyKHsuLi5iYXNlLHN0YXRlOidydW5uaW5nJyxqb2JzOltqb2Ioe3N0YXRlOidwcm9jZXNzaW5nJyx3b3JrZmxvd19zdGF0ZToncHJvY2Vzc2luZycscHJvZ3Jlc3M6LjEsc3RhcnRlZDp0MH0pLHsuLi5iYXNlLmpvYnNbMV0sc3RhdGU6J3F1ZXVlZCcscHJvZ3Jlc3M6MH1dfSk7XG4gIGF3YWl0IHJlbmRlcih7Li4uYmFzZSxzdGF0ZToncnVubmluZycsam9iczpbam9iKHtzdGF0ZToncHJvY2Vzc2luZycsd29ya2Zsb3dfc3RhdGU6J3Byb2Nlc3NpbmcnLHByb2dyZXNzOi42LHN0YXJ0ZWQ6dDB9KSx7Li4uYmFzZS5qb2JzWzFdLHN0YXRlOidxdWV1ZWQnLHByb2dyZXNzOjB9XX0pO1xuICBhd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI2N1cnJlbnQtd2F2ZWZvcm0nKS5kYXRhc2V0LnZhbHVlPT09JzYwJyk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2VsYXBzZWQnKSkudG9IYXZlVGV4dCgvXuqyveqzvCAwMTowMTpcXGRcXGQkLyk7XG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PmRvY3VtZW50LmRpc3BhdGNoRXZlbnQobmV3IEV2ZW50KCd2aXNpYmlsaXR5Y2hhbmdlJykpKTtcbiAgLy8g7J287Iuc7KSR7KeAIOyDge2DnOuKlCDsp4Ttlokg7KSR7J24IO2MjO2YlSDsmpTssq3snYQg7KSR64uo7ZWY6rOgIOydvOyLnOykkeyngCDtkZzsi5zrpbwg67O07J2464ukLlxuICBhd2FpdCByZW5kZXIoey4uLmJhc2Usc3RhdGU6J3N0b3BwZWQnLGpvYnM6W2pvYih7c3RhdGU6J3N0b3BwZWQnLHN0YXJ0ZWQ6MSxwcm9ncmVzczouNn0pLHsuLi5iYXNlLmpvYnNbMV0sc3RhdGU6J3F1ZXVlZCd9XX0pO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNlbGFwc2VkJykpLnRvSGF2ZVRleHQoJ+ydvOyLnOykkeyngOuQqCcpO1xuICBhd2FpdCByZW5kZXIoey4uLmJhc2Usc3RhdGU6J3N0b3BfcmVxdWVzdGVkJyxqb2JzOltqb2Ioe3N0YXRlOidzdG9wX3JlcXVlc3RlZCcsc3RhcnRlZDoxLHByb2dyZXNzOi42fSksey4uLmJhc2Uuam9ic1sxXSxzdGF0ZToncXVldWVkJ31dfSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2VsYXBzZWQnKSkudG9IYXZlVGV4dCgn7J287Iuc7KSR7KeAIOyymOumrCDspJEnKTtcbiAgLy8g66qp7LCo6rCAIOuMgOq4sCDspJHsnbgg7JmE66OMIOyYgeyDgeydgCDsi6Ttlokg7KSRIO2YhOyerCDtla3rqqnsnbTri6QuXG4gIGF3YWl0IHJlbmRlcih7Li4uYmFzZSxzdGF0ZToncnVubmluZycsam9iczpbam9iKHtzdGF0ZTonY29tcGxldGVkJyx3b3JrZmxvd19zdGF0ZToncXVldWVkJyx3b3JrZmxvd19waGFzZTonY2hhcHRlcl9xdWV1ZWQnfSksey4uLmJhc2Uuam9ic1sxXSxzdGF0ZToncXVldWVkJ31dfSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2VsYXBzZWQnKSkudG9IYXZlVGV4dCgn64uk7J2MIOyYgeyDgSDspIDruYQg7KSRJyk7XG4gIGF3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyN3b3JrZmxvdy1zdGFnZXMgbGknKS5udGgoMSkpLnRvSGF2ZUF0dHJpYnV0ZSgnZGF0YS1zdGF0ZScsJ3F1ZXVlZCcpO1xuICAvLyDsnpHsl4Ug7Iqk66CI65OcwrfsoIDsnqXshowg7Jik66WYLCDri6jqs4Qg7Jik66WYLCDrrLbsnYwg7KKF66OMIOyYpOulmOuKlCDri6jqs4Qg7KSE7JeQIOuztOyduOuLpC5cbiAgZm9yKGNvbnN0IFtiLHRleHRdIG9mIFtbey4uLmJhc2Usc3RhdGU6J2NvbXBsZXRlZCcsd29ya2VyOnthY2NlcHRpbmc6ZmFsc2V9fSwn7J6R7JeFIOyKpOugiOuTnOqwgCDspJHri6gnXSxbey4uLmJhc2Usc3RhdGU6J2NvbXBsZXRlZCcsc3RvcmFnZV9lcnJvcjon7ZWp7ISxIOyggOyepeyGjCDsmKTrpZgnfSwn7ZWp7ISxIOyggOyepeyGjCDsmKTrpZgnXSxbey4uLmJhc2Usc3RhdGU6J3BhcnRpYWwnLHdvcmtmbG93X2NvbXBsZXRlZDoxLGpvYnM6W2pvYih7d29ya2Zsb3dfcGhhc2U6J3N1bW1hcnlfYmxvY2tlZCcsd29ya2Zsb3dfc3RhdGU6J2Jsb2NrZWQnfSksYmFzZS5qb2JzWzFdXX0sJ+yalOyVvSDrqqjrjbgg7KSA67mEIO2VhOyalCddLFt7Li4uYmFzZSxzdGF0ZTonaW50ZXJydXB0ZWQnLGpvYnM6W2pvYih7c3RhdGU6J2ZhaWxlZCcsd29ya2Zsb3dfc3RhdGU6J2ZhaWxlZCd9KV19LCfsspjrpqwg7KSR64uoIMK3IOyYpOulmCDtmZXsnbgg7ZuEIOyerOyLnOuPhO2VtOyjvOyEuOyalC4nXV0pe1xuICAgYXdhaXQgcmVuZGVyKGIpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNwcm9jZXNzaW5nLXN0YWdlLXRleHQnKSkudG9Db250YWluVGV4dCh0ZXh0KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcHJvY2Vzc2luZy1zdGFnZScpKS50b0JlVmlzaWJsZSgpO31cbiAgYXdhaXQgcmVuZGVyKHsuLi5iYXNlLHN0YXRlOidjb21wbGV0ZWQnLHdvcmtmbG93X2NvbXBsZXRlZDoxfSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2VsYXBzZWQnKSkudG9IYXZlVGV4dCgn67aE7ISdIOuvuOyZhOujjCcpO1xuICBhd2FpdCByZW5kZXIoey4uLmJhc2Usc3RhdGU6J3Jlc2V0X2ZhaWxlZCcsam9iczpbam9iKHtzdGF0ZTonc3RvcHBlZCcsd29ya2Zsb3dfc3RhdGU6J3F1ZXVlZCd9KV19KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjd29ya2Zsb3ctc3RhZ2VzIGxpJykuZmlyc3QoKSkudG9IYXZlQXR0cmlidXRlKCdkYXRhLXN0YXRlJywnd2FpdGluZycpO1xuICAvLyDtjIztmJUg7JqU7LKtIOyLpO2MqDog7JqU7LKtIO2VnOuPhOuKlCDri6Tsi5wg7Iuc64+ELCDsnpjrqrvrkJwg642w7J207YSwwrfshJzrsoQg7Jik66WY64qUIOunieuMgOuhnCDrjIDssrQuXG4gIGZvcihjb25zdCBtb2RlIG9mIFsnNDI5JywnYmFkJywnNTAwJ10pe3dhdmVmb3JtPW1vZGU7YXdhaXQgcmVuZGVyKHsuLi5iYXNlLHN0YXRlOidydW5uaW5nJyxqb2JzOltqb2Ioe2lkOid3YXZlLScrbW9kZSxzdGF0ZToncHJvY2Vzc2luZycscHJvZ3Jlc3M6LjIsc3RhcnRlZDpEYXRlLm5vdygpLzEwMDB9KV19KTthd2FpdCBwYWdlLndhaXRGb3JUaW1lb3V0KG1vZGU9PT0nNDI5Jz8xODAwOjQwMCk7fVxuICAvLyDtmozqt4AgRjQ6IOuBiuq4tCDsl7DqsrDsnYAgJ0ZhaWxlZCB0byBmZXRjaCcg64yA7IugIO2VnOq1reyWtOuhnCDshKTrqoXtlZzri6QuXG4gIHdhdmVmb3JtPSdhYm9ydCc7YXdhaXQgcmVuZGVyKHsuLi5iYXNlLHN0YXRlOidydW5uaW5nJyxqb2JzOltqb2Ioe2lkOid3YXZlLWFib3J0JyxzdGF0ZToncHJvY2Vzc2luZycscHJvZ3Jlc3M6LjIsc3RhcnRlZDpEYXRlLm5vdygpLzEwMDB9KV19KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY3VycmVudC13YXZlZm9ybScpKS50b0hhdmVBdHRyaWJ1dGUoJ3RpdGxlJywn7J20IO2MjOydvOydmCDtjIztmJUg64yA7IugIOq4sOuzuCDsp4TtlonrpaDsnYQg7ZGc7Iuc7ZWp64uI64ukLicpO1xuICBhd2FpdCByZW5kZXIoey4uLmJhc2Usc3RhdGU6J3J1bm5pbmcnLGpvYnM6W2pvYih7aWQ6J3dhdmUtNTAwJyxzdGF0ZTonZmFpbGVkJyxwcm9ncmVzczouMn0pXX0pO1xuICAvLyDtjIztmJUg66qo65OI7J20IOyXhuycvOuptCDsiKvsnpAg64yA7LK0IO2RnOyLnOqwgCDsp4TtlonrpaDsnYQg7JuA7KeB7J2464ukLlxuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57d2luZG93Ll9fZnc9d2luZG93LkZpbGVXYXZlZm9ybXM7ZGVsZXRlIHdpbmRvdy5GaWxlV2F2ZWZvcm1zO30pO1xuICBhd2FpdCByZW5kZXIoey4uLmJhc2Usc3RhdGU6J3J1bm5pbmcnLGpvYnM6W2pvYih7aWQ6J3BsYWluJyxzdGF0ZToncHJvY2Vzc2luZycscHJvZ3Jlc3M6LjEsc3RhcnRlZDoxfSldfSk7YXdhaXQgcmVuZGVyKHsuLi5iYXNlLHN0YXRlOidydW5uaW5nJyxqb2JzOltqb2Ioe2lkOidwbGFpbicsc3RhdGU6J3Byb2Nlc3NpbmcnLHByb2dyZXNzOi41LHN0YXJ0ZWQ6MX0pXX0pO1xuICBhd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY3VycmVudC1wZXJjZW50JykpLnRvSGF2ZVRleHQoJzUwJScpO2F3YWl0IHJlbmRlcih7Li4uYmFzZSxzdGF0ZToncnVubmluZycsam9iczpbam9iKHtpZDoncGxhaW4nLHN0YXRlOidwcm9jZXNzaW5nJyxwcm9ncmVzczouMixzdGFydGVkOjF9KV19KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjY3VycmVudC1wZXJjZW50JykpLnRvSGF2ZVRleHQoJzIwJScpO1xuICBhd2FpdCByZW5kZXIobnVsbCk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2N1cnJlbnQtcGVyY2VudCcpKS50b0hhdmVUZXh0KCfigJQnKTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjZWxhcHNlZCcpKS50b0hhdmVUZXh0KCfsnpHsl4Ug7Iuc7J6RIOyghCcpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57d2luZG93LkZpbGVXYXZlZm9ybXM9d2luZG93Ll9fZnc7fSk7YXdhaXQgcmVuZGVyKGJhc2UpO1xuICBhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT53aW5kb3cuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ3BhZ2VoaWRlJykpKTtcbiAgZXhwZWN0KGVycm9ycykudG9FcXVhbChbXSk7XG4gfWZpbmFsbHl7YXdhaXQgY29udGV4dC5jbG9zZSgpO31cbn0pO1xuXG50ZXN0KGBxdWFsaXR5IGhldXJpc3RpY3MsIGlucHV0IHNpemluZywgdW5sb2FkIGd1YXJkIGFuZCBzaHV0ZG93biBwb2xsaW5nICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBjb25zdCB7cGFnZSxlcnJvcnMsY29udGV4dH09YXdhaXQgb3BlbigncmV2aWV3Jyx0aGVtZSk7XG4gdHJ5e1xuICAvLyDsoIDsnqUg7J6Q66eJIOqygOyCrDog7J6Y66q765CcIOyLnOqwgSwg7JiB7IOBIOq4uOydtCDstIjqs7wsIOyInOyEnCwg6rK57LmoLCDqs7XrsLEsIOudhOyWtOyTsOq4sCDsl4bripQg67CY67O1LCDruYgg6riA7J6QLlxuICBjb25zdCByZXN1bHQ9YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2NvbnN0IGM9KGlkLHN0YXJ0LGVuZCxzYXZlZF90ZXh0KT0+KHtpZCxzdGFydCxlbmQsc2F2ZWRfdGV4dH0pO3JldHVybiBTdWJ0aXRsZVF1YWxpdHkuYW5hbHl6ZShbYygnYScsTmFOLDEsbnVsbCksYygnYicsMCwyLCfssqsg66y47J6lJyksYygnYycsMS41LDMsJ+qyuey5qCDsnpDrp4knKSxjKCdkJywxLDEuNSwn7Iic7IScJyksYygnZScsMjAsMjIsJ+uwmOuzteuQmOuKlOq4tOusuOq1rOuwmOuzteuQmOuKlOq4tOusuOq1rOuwmOuztScpLGMoJ2YnLDIyLjUsMjQsJ+uwmOuzteuQmOuKlOq4tOusuOq1rOuwmOuzteuQmOuKlOq4tOusuOq1rOuwmOuztScpLGMoJ2cnLDMwLDYxLCfrgZ0nKV0sNjApO30pO1xuICBjb25zdCByZWFzb25zPU9iamVjdC5mcm9tRW50cmllcyhyZXN1bHQuY2FuZGlkYXRlcy5tYXAoYz0+W2Muc2VnbWVudElkKyc6JytjLmlkLnNwbGl0KCc6JylbMF0sYy5yZWFzb25zLm1hcChyPT5yLnR5cGUpXSkpO1xuICBleHBlY3QocmVhc29uc1snYTpjdWUnXSkudG9FcXVhbChbJ3RpbWUnXSk7ZXhwZWN0KHJlYXNvbnNbJ2M6Y3VlJ10pLnRvRXF1YWwoWyd0aW1lJ10pO2V4cGVjdChyZWFzb25zWydkOmN1ZSddKS50b0VxdWFsKFsndGltZScsJ3Nob3J0J10pO2V4cGVjdChyZWFzb25zWydmOmN1ZSddKS50b0VxdWFsKFsncmVwZWF0J10pO2V4cGVjdChyZWFzb25zWydnOmN1ZSddKS50b0VxdWFsKFsndGltZScsJ2xvbmcnXSk7XG4gIGV4cGVjdChyZXN1bHQuY2FuZGlkYXRlcy5maWx0ZXIoYz0+Yy5pZC5zdGFydHNXaXRoKCdnYXA6JykpLmxlbmd0aCkudG9CZSgxKTtleHBlY3QocmVzdWx0LmNhbmRpZGF0ZXMuZmluZChjPT5jLnNlZ21lbnRJZD09PSdhJykudGFyZ2V0VGltZSkudG9CZSgwKTtcbiAgLy8g7Iio6rKo7KeEIOyeheugpeydgCDtgazquLAg66ee7Lak7JeQ7IScIOqxtOuEiOubtOuLpC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjZWRpdCcpLmNsaWNrKCk7ZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntjb25zdCB0PWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJy5zZWdtZW50IHRleHRhcmVhJyk7dC5zdHlsZS5kaXNwbGF5PSdub25lJzt0LnN0eWxlLmhlaWdodD0nNXB4JztTdWJ0aXRsZUlucHV0U2l6ZS5maXRBbGwoKTtjb25zdCBoPXQuc3R5bGUuaGVpZ2h0O3Quc3R5bGUuZGlzcGxheT0nJztyZXR1cm4gaDt9KSkudG9CZSgnNXB4Jyk7XG4gIC8vIO2VnOq4gCDsobDtlakg7KSR7JeQ64qUIOyggOyepeydhCDrp4nqs6AsIOyggOyepSDslYgg7ZWcIOy0iOyViOydgCDtjpjsnbTsp4Ag65ag64KoIOqyveqzoOulvCDsvKDri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5maXJzdCgpLmZpbGwoJ+yhsO2VqSDspJEg7KCA7J6lJyk7YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2RvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJy5zZWdtZW50IHRleHRhcmVhJykuZGF0YXNldC5jb21wb3Npbmc9J3RydWUnO30pO2F3YWl0IHBhZ2UubG9jYXRvcignI3NhdmUnKS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+2VnOq4gCDsnoXroKXsnYQg7JmE66OM7ZWcIO2bhCcpO1xuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2NvbnN0IGU9bmV3IEV2ZW50KCdiZWZvcmV1bmxvYWQnLHtjYW5jZWxhYmxlOnRydWV9KTt3aW5kb3cuZGlzcGF0Y2hFdmVudChlKTtyZXR1cm4gZS5kZWZhdWx0UHJldmVudGVkO30pKS50b0JlKHRydWUpO1xuICAvLyDsoIDsnqUg7JqU7LKtIOykkSDsnoXroKXtlZjrqbQg642UIOyDiCDstIjslYjsnLzroZwg7Y647KeR7J2EIOydtOyWtCDqsITri6QuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntkZWxldGUgZG9jdW1lbnQucXVlcnlTZWxlY3RvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5kYXRhc2V0LmNvbXBvc2luZzt9KTtsZXQgcmVsZWFzZTthd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovc3VidGl0bGVzJyxhc3luYyByPT57aWYoci5yZXF1ZXN0KCkubWV0aG9kKCkhPT0nUFVUJylyZXR1cm4gci5jb250aW51ZSgpO2F3YWl0IG5ldyBQcm9taXNlKHg9PnJlbGVhc2U9eCk7cmV0dXJuIHIuY29udGludWUoKTt9KTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc2F2ZScpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmJ1c3kpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9Pntjb25zdCB0PWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJy5zZWdtZW50IHRleHRhcmVhJyk7dC52YWx1ZT0n7KCA7J6lIOykkSDstpTqsIAg7J6F66ClJzt0LmRpc3BhdGNoRXZlbnQobmV3IEV2ZW50KCdpbnB1dCcse2J1YmJsZXM6dHJ1ZX0pKTt9KTtyZWxlYXNlKCk7XG4gIGF3YWl0IHRvYXN0KHBhZ2UsJ+ydtO2bhCDsnoXroKXsnYAg7LSI7JWI7Jy866GcIOycoOyngOuQqeuLiOuLpCcpO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zdGF0ZS5lZGl0aW5nJiZkaXJ0eSgpKSkudG9CZSh0cnVlKTthd2FpdCBwYWdlLnVucm91dGUoJyoqL2FwaS92aWRlb3MvKi9zdWJ0aXRsZXMnKTtcbiAgLy8g7Leo7IaM66W8IOqxsOygiO2VmOuptCDstIjslYjsnYQg7KeA7YKo64ukLlxuICBwYWdlLl9fZGlhbG9nPWQ9PmQuZGlzbWlzcygpO2F3YWl0IHBhZ2UubG9jYXRvcignI2NhbmNlbCcpLmNsaWNrKCk7ZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLmVkaXRpbmcpKS50b0JlKHRydWUpO3BhZ2UuX19kaWFsb2c9ZD0+ZC5hY2NlcHQoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjYW5jZWwnKS5jbGljaygpO1xuICAvLyDsnbzrsJgo6rWs7KGwIO2OuOynkSDslYTri4wpIOyggOyepSDqsr3roZwuXG4gIGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntzdGF0ZS5jb25maWcuY2FwYWJpbGl0aWVzLnN0cnVjdHVyYWxfZWRpdGluZz0wO30pO2F3YWl0IHBhZ2UubG9jYXRvcignI2VkaXQnKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5maXJzdCgpLmZpbGwoJ+q1rOyhsCDtjrjsp5Eg7JeG64qUIOyggOyepScpO2F3YWl0IHBhZ2UubG9jYXRvcignI3NhdmUnKS5jbGljaygpO2F3YWl0IHRvYXN0KHBhZ2UsJ+uzgOqyveyCrO2VreydhCDsoIDsnqXtlojsirXri4jri6QnKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3N0YXRlLmNvbmZpZy5jYXBhYmlsaXRpZXMuc3RydWN0dXJhbF9lZGl0aW5nPTE7c3RhdGUuY2hhbmdlZD1bXTttb3ZlRGlmZigxKTt9KTtcbiAgLy8g7KKF66OMOiDripDrprAgL2FwaS9jb25maWcg7ZmV7J247J2AIOykkeuLqO2VmOqzoCDshJzrsoTqsIAg7IKs65287KeIIOuVjOq5jOyngCDri6Tsi5wg66y764qU64ukLiDrsJjrs7Ug7JWM66a87J2AIOustOyLnO2VnOuLpC5cbiAgbGV0IHByb2Jlcz0wO2F3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9jb25maWcnLGFzeW5jIHI9Pntwcm9iZXMrKztpZihwcm9iZXM9PT0xKXJldHVybjtyZXR1cm4gci5hYm9ydCgnY29ubmVjdGlvbnJlZnVzZWQnKTt9KTtcbiAgLy8g7ZqM6reAKENocm9tZSA5NCDripQgaW5lcnQg7JeG7J2MKTogaW5lcnQg66W8IOyngOybkO2VmOyngCDslYrsnLzrqbQg7J6R7JeFIOqzteqwhCDsobDsnpEg7JqU7IaM66W8IOu5hO2ZnOyEscK37LSI7KCQIOu2iOqwgOuhnCDrp4zrk6Dri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI25leHQnKS5mb2N1cygpO2F3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PntkZWxldGUgSFRNTEVsZW1lbnQucHJvdG90eXBlLmluZXJ0O1NlcnZlckNvbnRyb2wuYWNjZXB0ZWQoKTtTZXJ2ZXJDb250cm9sLmFjY2VwdGVkKCk7fSk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5bZG9jdW1lbnQuYWN0aXZlRWxlbWVudD09PWRvY3VtZW50LmJvZHksWy4uLmRvY3VtZW50LnF1ZXJ5U2VsZWN0b3JBbGwoJ21haW4gYnV0dG9uJyldLmV2ZXJ5KGI9PmIuZGlzYWJsZWQmJmIudGFiSW5kZXg9PT0tMSldKSkudG9FcXVhbChbdHJ1ZSx0cnVlXSk7YXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2Nvbm5lY3Rpb24tdGV4dCcpKS50b0hhdmVUZXh0KCfshJzrsoQg7KKF66OM65CoJyx7dGltZW91dDoxNTAwMH0pO2V4cGVjdChwcm9iZXMpLnRvQmVHcmVhdGVyVGhhbk9yRXF1YWwoMik7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57ZG9jdW1lbnQucXVlcnlTZWxlY3RvcignI3NlcnZlci1zaHV0ZG93bicpLmRpc2FibGVkPWZhbHNlO2RvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNzZXJ2ZXItc2h1dGRvd24nKS5jbGljaygpO3JldHVybiBTZXJ2ZXJDb250cm9sLmNvbm5lY3Rpb24odHJ1ZSk7fSkpLnRvQmUodHJ1ZSk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCdtYWluJykuaGFzQXR0cmlidXRlKCdpbmVydCcpKSkudG9CZSh0cnVlKTtcbiAgZXhwZWN0KGVycm9ycykudG9FcXVhbChbXSk7XG4gfWZpbmFsbHl7YXdhaXQgY29udGV4dC5jbG9zZSgpO31cbn0pO1xuXG50ZXN0KGBzdGFsZSByZXNwb25zZXMgYW5kIGd1YXJkczogbGF0ZSBhbnN3ZXJzIGFmdGVyIHNlbGVjdGlvbiBjaGFuZ2VzIGFyZSBkaXNjYXJkZWQgKCR7dGhlbWV9KWAsYXN5bmMoKT0+e1xuIGNvbnN0IGhvbGRzPXt9O2NvbnN0IGhvbGQ9bmFtZT0+bmV3IFByb21pc2Uocj0+e2hvbGRzW25hbWVdPXI7fSk7XG4gY29uc3Qgc2V0dXA9YXN5bmMgcGFnZT0+e1xuICBhd2FpdCBwYWdlLnJvdXRlKCcqKi9hcGkvdmlkZW9zLyovYW5hbHlzaXMnLGFzeW5jIHI9PntpZihyLnJlcXVlc3QoKS5tZXRob2QoKT09PSdQT1NUJylhd2FpdCBob2xkKCdhbmFseXNpcycpO3JldHVybiByLmZ1bGZpbGwoe2pzb246e3N0YXR1czondW5hdmFpbGFibGUnLGF2YWlsYWJsZTpmYWxzZSxyZXNvdXJjZTp7YXZhaWxhYmxlOnRydWV9fX0pO30pO1xuICBhd2FpdCBwYWdlLnJvdXRlKC9cXC9hcGlcXC92aWRlb3NcXC9bXi9dK1xcL3N1bW1hcnkkLyxhc3luYyByPT57aWYoci5yZXF1ZXN0KCkubWV0aG9kKCk9PT0nUE9TVCcpYXdhaXQgaG9sZCgnc3VtbWFyeScpO3JldHVybiByLmZ1bGZpbGwoe2pzb246e3N0YXR1czondW5hdmFpbGFibGUnLGF2YWlsYWJsZTpmYWxzZX19KTt9KTtcbiB9O1xuIGNvbnN0IHtwYWdlLGVycm9ycyxjb250ZXh0fT1hd2FpdCBvcGVuKCdyZXZpZXcnLHRoZW1lLHtzZXR1cH0pO1xuIHRyeXtcbiAgLy8g67aE7ISdIOyDneyEsTog67aI65+s7Jik64qUIOykkSDrkZAg67KI7Ke4IO2BtOumreydgCDrrLTsi5ztlZjqs6AsIOydtOyghCDsmIHsg4Hsl5Ag64yA7ZWcIOuKpuydgCDsnZHri7XsnYAg67KE66aw64ukLlxuICBhd2FpdCBwYWdlLmxvY2F0b3IoJyNjaGFwdGVycy10b2dnbGUnKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignI2FuYWx5c2lzLWdlbmVyYXRlJykuY2xpY2soKTthd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT57QW5hbHlzaXNVSS5zeW5jKCk7fSk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5kb2N1bWVudC5xdWVyeVNlbGVjdG9yKCcjYW5hbHlzaXMtZ2VuZXJhdGUnKS5kaXNhYmxlZCkpLnRvQmUodHJ1ZSk7XG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI25leHQnKS5jbGljaygpO2F3YWl0IHBhZ2Uud2FpdEZvckZ1bmN0aW9uKCgpPT5zdGF0ZS5zZWxlY3RlZD09PSdyZXZpZXctYicmJiFzdGF0ZS5sb2FkaW5nKTtob2xkcy5hbmFseXNpcygpO2F3YWl0IHBhZ2Uud2FpdEZvclRpbWVvdXQoMjAwKTtcbiAgLy8g7JqU7JW9IOuPmeyekTog6rCZ7J2AIOuztO2YuC5cbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjc3VtbWFyeS10b2dnbGUnKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignI3N1bW1hcnktZ2VuZXJhdGUnKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignI3ByZXZpb3VzJykuY2xpY2soKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUuc2VsZWN0ZWQ9PT0ncmV2aWV3LWEnJiYhc3RhdGUubG9hZGluZyk7aG9sZHMuc3VtbWFyeSgpO2F3YWl0IHBhZ2Uud2FpdEZvclRpbWVvdXQoMjAwKTtcbiAgLy8g7JqU7LKtIOykkSDsmIHsg4HsnbQg67CU64CQIOu2hOyEnSDri6TsmrTroZzrk5wuXG4gIGxldCByZWxlYXNlO2F3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS92aWRlb3MvcmV2aWV3LWEvYW5hbHlzaXMnLGFzeW5jIHI9Pnthd2FpdCBuZXcgUHJvbWlzZSh4PT5yZWxlYXNlPXgpO3JldHVybiByLmZ1bGZpbGwoe2pzb246e3N0YXR1czondW5hdmFpbGFibGUnLGF2YWlsYWJsZTpmYWxzZX19KTt9KTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e2RvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNkb3dubG9hZC1hbmFseXNpcy10eHQnKS5vbmNsaWNrKCk7fSk7YXdhaXQgcGFnZS5sb2NhdG9yKCcjbmV4dCcpLmNsaWNrKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLnNlbGVjdGVkPT09J3Jldmlldy1iJyYmIXN0YXRlLmxvYWRpbmcpO3JlbGVhc2UoKTthd2FpdCBwYWdlLndhaXRGb3JUaW1lb3V0KDIwMCk7XG4gIC8vIOydtOuPmSDrs7TtmLg6IOyemOuqu+uQnCBpZCwg7JeG64qUIOuqqeywqC5cbiAgZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoYXN5bmMoKT0+e2F3YWl0IGRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNhbmFseXNpcy1jYW5jZWwnKS5vbmNsaWNrKCk7cmV0dXJuIHRydWU7fSkpLnRvQmUodHJ1ZSk7XG4gIC8vIOyggOyepSDslYgg7ZWcIOy0iOyViOydtCDsnojsnYQg65WMIOydtOuPmTog7Leo7IaM7ZWY66m0IO2YhOyerCDrrLbsnYzqs7wg7ISg7YOd6riwIOqwkuydhCDsp4Dtgqjri6QuXG4gIGF3YWl0IHBhZ2UubG9jYXRvcignI2VkaXQnKS5jbGljaygpO2F3YWl0IHBhZ2UubG9jYXRvcignLnNlZ21lbnQgdGV4dGFyZWEnKS5maXJzdCgpLmZpbGwoJ+ydtOuPmSDsoIQg7LSI7JWIJyk7cGFnZS5fX2RpYWxvZz1kPT5kLmRpc21pc3MoKTtcbiAgY29uc3QgYmVmb3JlPWF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLmJhdGNoLmlkKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNiYXRjaC1zZWxlY3QnKS5zZWxlY3RPcHRpb24oJycpO2V4cGVjdChhd2FpdCBwYWdlLmxvY2F0b3IoJyNiYXRjaC1zZWxlY3QnKS5pbnB1dFZhbHVlKCkpLnRvQmUoYmVmb3JlKTtcbiAgYXdhaXQgcGFnZS5sb2NhdG9yKCcjcHJldmlvdXMnKS5jbGljaygpO2V4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5zdGF0ZS5zZWxlY3RlZCkpLnRvQmUoJ3Jldmlldy1iJyk7XG4gIHBhZ2UuX19kaWFsb2c9ZD0+ZC5hY2NlcHQoKTthd2FpdCBwYWdlLmxvY2F0b3IoJyNjYW5jZWwnKS5jbGljaygpO1xuICAvLyDshKDtg53quLDsnZgg66qo66W064qUIOustuydjCDsg4Htg5wg7ZGc7IucLCDrrLbsnYwg7JeG64qUIGNvbm5lY3RFdmVudHMsIOuNlCDsg4gg7ISg7YOdIOuSpOyXkCDrj4TssKntlZwgbG9hZFJlc3VsdCDsnZHri7UuXG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9Pntjb25zdCBmPXdpbmRvdy5mZXRjaDt3aW5kb3cuZmV0Y2g9YXN5bmModSxvKT0+U3RyaW5nKHUpLmVuZHNXaXRoKCcvYXBpL2JhdGNoZXMnKT9uZXcgUmVzcG9uc2UoSlNPTi5zdHJpbmdpZnkoW3tpZDoneCcsY3JlYXRlZDowLHN0YXRlOidteXN0ZXJ5J31dKSx7c3RhdHVzOjIwMH0pOmYodSxvKTthd2FpdCByZWZyZXNoSGlzdG9yeSgpO3dpbmRvdy5mZXRjaD1mO2NvbnN0IGxhYmVsPWRvY3VtZW50LnF1ZXJ5U2VsZWN0b3IoJyNiYXRjaC1zZWxlY3QnKS5vcHRpb25zWzFdLnRleHRDb250ZW50O2NvbnN0IGI9c3RhdGUuYmF0Y2g7c3RhdGUuYmF0Y2g9bnVsbDtjb25uZWN0RXZlbnRzKCk7c3RhdGUuYmF0Y2g9Yjthd2FpdCByZWZyZXNoSGlzdG9yeSgpO3JldHVybiBsYWJlbDt9KSkudG9Db250YWluKCdteXN0ZXJ5Jyk7XG4gIC8vIOqysOqzvOulvCDrtojrn6zsmKTsp4Ag7JWK7J2AIOyZhOujjCDsmIHsg4Hsl5Ag64yA7ZWcIOydtOuypO2KuCDrqZTsi5zsp4DripQg6re4IOqysOqzvOulvCDrtojrn6zsmKjri6QuXG4gIGF3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9iYXRjaGVzLyovZXZlbnRzJyxyPT5yLmZ1bGZpbGwoe3N0YXR1czoyMDAsaGVhZGVyczp7J2NvbnRlbnQtdHlwZSc6J3RleHQvZXZlbnQtc3RyZWFtJ30sYm9keToncmV0cnk6IDYwMDAwMFxcblxcbid9KSk7XG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKGFzeW5jKCk9PntzdGF0ZS5yZXN1bHQ9bnVsbDtzdGF0ZS5sb2FkaW5nPWZhbHNlO2Nvbm5lY3RFdmVudHMoKTtzdGF0ZS5zb3VyY2Uub25tZXNzYWdlKHtkYXRhOkpTT04uc3RyaW5naWZ5KHN0YXRlLmJhdGNoKX0pO2F3YWl0IG5ldyBQcm9taXNlKHI9PnNldFRpbWVvdXQociw1MDApKTtyZXR1cm4gQm9vbGVhbihzdGF0ZS5yZXN1bHQpO30pKS50b0JlKHRydWUpO1xuICAvLyDsg4Htg5wg67OA7ZmUIOyViOydmCDquLDroZ0g7IOI66GcIOqzoOy5qCDsi6TtjKjripQg7IK87YKo64ukLlxuICBleHBlY3QoYXdhaXQgcGFnZS5ldmFsdWF0ZShhc3luYygpPT57Y29uc3QgZj13aW5kb3cuZmV0Y2g7d2luZG93LmZldGNoPWFzeW5jKHUsbyk9PlN0cmluZyh1KS5lbmRzV2l0aCgnL2FwaS9iYXRjaGVzJyk/bmV3IFJlc3BvbnNlKCd4Jyx7c3RhdHVzOjUwMH0pOmYodSxvKTtjb25zdCBiPXsuLi5zdGF0ZS5iYXRjaCxzdGF0ZToncnVubmluZyd9O3N0YXRlLnNvdXJjZS5vbm1lc3NhZ2Uoe2RhdGE6SlNPTi5zdHJpbmdpZnkoYil9KTthd2FpdCBuZXcgUHJvbWlzZShyPT5zZXRUaW1lb3V0KHIsMjAwKSk7d2luZG93LmZldGNoPWY7cmV0dXJuIHN0YXRlLmJhdGNoLnN0YXRlO30pKS50b0JlKCdydW5uaW5nJyk7XG4gIGV4cGVjdChlcnJvcnMpLnRvRXF1YWwoW10pO1xuIH1maW5hbGx5e2F3YWl0IGNvbnRleHQuY2xvc2UoKTt9XG59KTtcblxudGVzdChgc3RhcnR1cCBmYWlsdXJlLCBlbXB0eSBiYXRjaCwgaGlkZGVuLXRhYiBtb3Rpb24gYW5kIHdhdmVmb3JtIHRlYXJkb3duICgke3RoZW1lfSlgLGFzeW5jKCk9PntcbiBjb25zdCBzPWF3YWl0IHNlcnZlcigncmV2aWV3Jyx0aGVtZSksY29udGV4dD1hd2FpdCBicm93c2VyLm5ld0NvbnRleHQoe3ZpZXdwb3J0Ont3aWR0aDoxNDQwLGhlaWdodDo5MDB9fSkscGFnZT1hd2FpdCBjb250ZXh0Lm5ld1BhZ2UoKSxlcnJvcnM9W107cGFnZS5vbigncGFnZWVycm9yJyxlPT5lcnJvcnMucHVzaChTdHJpbmcoZSkpKTtcbiB0cnl7XG4gIGF3YWl0IGNvbnRleHQuYWRkSW5pdFNjcmlwdCh0PT5sb2NhbFN0b3JhZ2Uuc2V0SXRlbSgnYmFuZ3VsLXVpLXRoZW1lJyx0KSx0aGVtZSk7XG4gIC8vIOyLnOyekSDsi5wg7ISk7KCVIOyLpO2MqDog7Jew6rKwIOuBiuq5gCDsg4Htg5zsmYAg7Jik66WYIOyVjOumvC5cbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL2NvbmZpZycscj0+ci5mdWxmaWxsKHtzdGF0dXM6NTAzLGpzb246e2RldGFpbDon7ZWp7ISxIOyLnOyekSDsi6TtjKgnfX0pLHt0aW1lczoxfSk7YXdhaXQgcGFnZS5nb3RvKHMudXJsKTthd2FpdCB0b2FzdChwYWdlLCftlanshLEg7Iuc7J6RIOyLpO2MqCcpO2F3YWl0IGV4cGVjdChwYWdlLmxvY2F0b3IoJyNjb25uZWN0aW9uLXRleHQnKSkudG9IYXZlVGV4dCgn7Jew6rKwIOyerOyLnOuPhCDspJEnKTtcbiAgYXdhaXQgcGFnZS5yb3V0ZSgnKiovYXBpL3ZpZGVvcy8qL3JldmlldycsZmFrZVJldmlldyk7YXdhaXQgcGFnZS5yZWxvYWQoKTthd2FpdCBwYWdlLndhaXRGb3JGdW5jdGlvbigoKT0+c3RhdGUucmVzdWx0Py5zZWdtZW50cz8ubGVuZ3RoPT09MjQmJiFzdGF0ZS5idXN5KTtcbiAgLy8g7Iio6rKo7KeEIOusuOyEnDog7KeE7ZaJIOyVoOuLiOuplOydtOyFmOydgCDrqqntkZzroZwg67CU66GcIOqxtOuEiOubtOuLpC5cbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e09iamVjdC5kZWZpbmVQcm9wZXJ0eShkb2N1bWVudCwnaGlkZGVuJyx7Y29uZmlndXJhYmxlOnRydWUsZ2V0OigpPT50cnVlfSk7ZG9jdW1lbnQuZGlzcGF0Y2hFdmVudChuZXcgRXZlbnQoJ3Zpc2liaWxpdHljaGFuZ2UnKSk7fSk7XG4gIGNvbnN0IGJhc2U9YXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+SlNPTi5wYXJzZShKU09OLnN0cmluZ2lmeShzdGF0ZS5iYXRjaCkpKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZShiPT57d2luZG93Ll9fZnc9d2luZG93LkZpbGVXYXZlZm9ybXM7ZGVsZXRlIHdpbmRvdy5GaWxlV2F2ZWZvcm1zO2NvbnN0IGo9ey4uLmIuam9ic1swXSxpZDonaCcsc3RhdGU6J3Byb2Nlc3NpbmcnLHByb2dyZXNzOi4xLHN0YXJ0ZWQ6NX07c3RhdGUuYmF0Y2g9ey4uLmIsc3RhdGU6J3J1bm5pbmcnLGpvYnM6W2pdfTtyZW5kZXJQcm9ncmVzcygpO3N0YXRlLmJhdGNoLmpvYnNbMF09ey4uLmoscHJvZ3Jlc3M6Ljl9O3JlbmRlclByb2dyZXNzKCk7fSxiYXNlKTtcbiAgYXdhaXQgZXhwZWN0KHBhZ2UubG9jYXRvcignI2N1cnJlbnQtcGVyY2VudCcpKS50b0hhdmVUZXh0KCc5MCUnKTtcbiAgYXdhaXQgcGFnZS5ldmFsdWF0ZSgoKT0+e3dpbmRvdy5GaWxlV2F2ZWZvcm1zPXdpbmRvdy5fX2Z3O09iamVjdC5kZWZpbmVQcm9wZXJ0eShkb2N1bWVudCwnaGlkZGVuJyx7Y29uZmlndXJhYmxlOnRydWUsZ2V0OigpPT5mYWxzZX0pO30pO1xuICAvLyDtjIztmJU6IHBhZ2VoaWRlIOuVjCDrjIDquLAg7KSR7J24IOyVoOuLiOuplOydtOyFmCDtlITroIjsnoTsnYAg7Leo7IaM7ZWY6rOgLCBXYXZlU3VyZmVyIOyYpOulmOuKlCDrs7TquLDrpbwg64aT7JWE7KSA64ukLlxuICBhd2FpdCBwYWdlLmV2YWx1YXRlKGI9Pntjb25zdCBqPXsuLi5iLmpvYnNbMF0saWQ6J2FuaW0nLHN0YXRlOidwcm9jZXNzaW5nJyxwcm9ncmVzczouMSxzdGFydGVkOjd9O0ZpbGVXYXZlZm9ybXMuc3luYyhbal0pO0ZpbGVXYXZlZm9ybXMuc3luYyhbey4uLmoscHJvZ3Jlc3M6Ljh9XSk7d2luZG93LmRpc3BhdGNoRXZlbnQobmV3IEV2ZW50KCdwYWdlaGlkZScpKTt9LGJhc2UpO1xuICAvLyDtkojsp4gg6rKA7IKsOiDquajsp4Qg6riA7J6Q7JmAIOyYrOuwlOuluCDsnpDrp4kg65Kk7J2YIOyemOuqu+uQnCDsnpDrp4kuXG4gIGV4cGVjdChhd2FpdCBwYWdlLmV2YWx1YXRlKCgpPT5TdWJ0aXRsZVF1YWxpdHkuYW5hbHl6ZShbe2lkOidhJyxzdGFydDowLGVuZDoyLHNhdmVkX3RleHQ6J+ygleyDgSd9LHtpZDonYicsc3RhcnQ6LTEsZW5kOjEsc2F2ZWRfdGV4dDon6rmo7KeQIO+/vSd9XSwxMCkuY2FuZGlkYXRlcy5tYXAoYz0+W2Muc2VnbWVudElkLGMudGFyZ2V0VGltZSxjLnJlYXNvbnMubWFwKHI9PnIudHlwZSldKSkpLnRvRXF1YWwoW1snYicsMixbJ2dhcmJsZWQnLCd0aW1lJ11dXSk7XG4gIC8vIOyEnOuyhOydmCDruYgg66y27J2MOiDshKDtg50g7JeG7J2M6rO8IOu5iCDrjIDquLDsl7Qg66y46rWsLlxuICBhd2FpdCBwYWdlLnJvdXRlKC9cXC9hcGlcXC9iYXRjaGVzXFwvW14vXSskLyxhc3luYyByPT57Y29uc3QgcmVzPWF3YWl0IHIuZmV0Y2goKSxiPWF3YWl0IHJlcy5qc29uKCk7Yi5qb2JzPVtdO3JldHVybiByLmZ1bGZpbGwoe2pzb246Yn0pO30pO2F3YWl0IHBhZ2Uucm91dGUoJyoqL2FwaS9iYXRjaGVzLyovZXZlbnRzJyxyPT5yLmZ1bGZpbGwoe3N0YXR1czoyMDR9KSk7XG4gIGF3YWl0IHBhZ2UucmVsb2FkKCk7YXdhaXQgcGFnZS53YWl0Rm9yRnVuY3Rpb24oKCk9PnN0YXRlLmNvbmZpZyYmc3RhdGUuYmF0Y2gmJiFzdGF0ZS5idXN5KTthd2FpdCBleHBlY3QocGFnZS5sb2NhdG9yKCcjcXVldWUgLnF1ZXVlLWVtcHR5JykpLnRvQmVWaXNpYmxlKCk7ZXhwZWN0KGF3YWl0IHBhZ2UuZXZhbHVhdGUoKCk9PnN0YXRlLnNlbGVjdGVkKSkudG9CZU51bGwoKTtcbiAgZXhwZWN0KGVycm9ycykudG9FcXVhbChbXSk7XG4gfWZpbmFsbHl7YXdhaXQgY29udGV4dC5jbG9zZSgpO31cbn0pO1xuXG59XG4iXSwibWFwcGluZ3MiOiJBQUFBLFlBQVk7O0FBQ1o7QUFDQTtBQUNBO0FBQ0E7QUFDQTtBQUNBO0FBQ0E7QUFDQTtBQUNBLE1BQU1BLEVBQUUsR0FBQ0MsT0FBTyxDQUFDLFNBQVMsQ0FBQztFQUFDQyxJQUFJLEdBQUNELE9BQU8sQ0FBQyxXQUFXLENBQUM7QUFDckQsTUFBTTtJQUFDRSxJQUFJO0lBQUNDO0VBQU0sQ0FBQyxHQUFDSCxPQUFPLENBQUMsaUJBQWlCLENBQUM7RUFBQztJQUFDSTtFQUFRLENBQUMsR0FBQ0osT0FBTyxDQUFDLFlBQVksQ0FBQztBQUMvRSxNQUFNO0VBQUNLLFdBQVc7RUFBQ0M7QUFBVSxDQUFDLEdBQUNOLE9BQU8sQ0FBQyxzQkFBc0IsQ0FBQztBQUM5RCxNQUFNTyxJQUFJLEdBQUNDLE9BQU8sQ0FBQ0MsR0FBRyxDQUFDQyxlQUFlLElBQUVULElBQUksQ0FBQ1UsT0FBTyxDQUFDQyxTQUFTLEVBQUMsSUFBSSxDQUFDO0VBQUNDLEdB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QUM7TUFDNUQ7TUFDQWhULE1BQU0sQ0FBQyxNQUFNMEQsSUFBSSxDQUFDbUMsUUFBUSxDQUFDLE1BQUksQ0FBQ29OLFVBQVUsQ0FBQyxJQUFJLEVBQUMsSUFBSSxDQUFDLEVBQUNBLFVBQVUsQ0FBQyxPQUFPLEVBQUMsT0FBTyxDQUFDLEVBQUNBLFVBQVUsQ0FBQyxFQUFFLEVBQUMsSUFBSSxDQUFDLENBQUMsQ0FBQyxDQUFDLENBQUM1SixPQUFPLENBQUMsQ0FBQyxDQUFDLENBQUM7UUFBQy9ELElBQUksRUFBQyxJQUFJO1FBQUM0TixPQUFPLEVBQUM7TUFBSyxDQUFDLENBQUMsRUFBQyxDQUFDO1FBQUM1TixJQUFJLEVBQUMsSUFBSTtRQUFDNE4sT0FBTyxFQUFDO01BQUssQ0FBQyxDQUFDLENBQUMsRUFBQyxDQUFDLENBQUM7UUFBQzVOLElBQUksRUFBQyxJQUFJO1FBQUM0TixPQUFPLEVBQUM7TUFBSyxDQUFDLEVBQUM7UUFBQzVOLElBQUksRUFBQyxHQUFHO1FBQUM0TixPQUFPLEVBQUM7TUFBSSxDQUFDLEVBQUM7UUFBQzVOLElBQUksRUFBQyxJQUFJO1FBQUM0TixPQUFPLEVBQUM7TUFBSyxDQUFDLENBQUMsRUFBQyxDQUFDO1FBQUM1TixJQUFJLEVBQUMsSUFBSTtRQUFDNE4sT0FBTyxFQUFDO01BQUssQ0FBQyxFQUFDO1FBQUM1TixJQUFJLEVBQUMsR0FBRztRQUFDNE4sT0FBTyxFQUFDO01BQUksQ0FBQyxFQUFDO1FBQUM1TixJQUFJLEVBQUMsSUFBSTtRQUFDNE4sT0FBTyxFQUFDO01BQUssQ0FBQyxDQUFDLENBQUMsRUFBQyxDQUFDLEVBQUUsRUFBQyxDQUFDO1FBQUM1TixJQUFJLEVBQUMsSUFBSTtRQUFDNE4sT0FBTyxFQUFDO01BQUksQ0FBQyxDQUFDLENBQUMsQ0FBQyxDQUFDO01BQzNXO01BQ0EsTUFBTXhQLElBQUksQ0FBQ21DLFFBQVEsQ0FBQyxNQUFJO1FBQUM5QyxLQUFLLENBQUNDLE1BQU0sQ0FBQ1AsUUFBUSxHQUFDLEVBQUU7UUFBQ00sS0FBSyxDQUFDQyxNQUFNLENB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
