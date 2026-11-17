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
const {stillTransitions} = require('./support/still-transitions.cjs');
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
  deviceScaleFactor = 1,
  storage
} = {}) {
  const s = await server(kind, theme),
    context = await browser.newContext({
      viewport,
      deviceScaleFactor,
      reducedMotion: 'reduce',
      acceptDownloads: true
    }),
    page = await context.newPage(),
    errors = [];
  await stillTransitions(context);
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
      await page.evaluate(() => setIntervalChoice(7, 'time'));
      await expect(page.locator('#interval-help')).toContainText('약 7초');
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
  test(`output stage slider: click, drag, keyboard, two or three stages, closed panels and subtitle downloads (${theme})`, async () => {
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
      const slider = page.locator('#output-stage'),
        track = page.locator('#output-stage .stage-slider-track'),
        thumb = page.locator('#output-stage .stage-slider-thumb'),
        stages = page.locator('#workflow-stages li:visible'),
        bodies = [];
      const level = async value => {
        await expect(slider).toHaveAttribute('aria-valuenow', String(value));
        await expect(slider).toHaveAttribute('aria-valuetext', ['자막 생성', '목차 구성', '내용 요약', '문제 생성'][value - 1] + '까지');
      };
      // 손잡이 중심이 그 단계 점 위에 놓였는지(클릭·끌기 뒤 단계에 맞춰졌는지) 본다. 점은 data-stage 1~4이다.
      const thumbOnDot = async value => {
        const [a, b] = await Promise.all([thumb.boundingBox(), page.locator(`#output-stage .stage-slider-dot[data-stage="${value}"]`).boundingBox()]);
        expect(Math.abs((a.x + a.width / 2) - (b.x + b.width / 2))).toBeLessThan(1.5);
      };
      await page.route('**/api/batches/*/start', r => {
        bodies.push(r.request().postDataJSON());
        return r.continue();
      });
      await freshUpload(page, dir);
      await expect(slider).toHaveAttribute('role', 'slider');
      await expect(slider).toHaveAttribute('aria-disabled', 'false');
      // 새 작업의 기본 생성 범위는 4단계(문제 생성까지)이고, 시작 전 처리 현황도 문제 생성까지 5줄이다.
      await level(4);
      await expect(stages).toHaveCount(5);
      // 트랙 왼쪽 끝을 누르면 1단계로 간다. 채움은 TDS blue-500, 손잡이는 흰 원이다.
      const box = await track.boundingBox();
      await page.mouse.click(box.x + 4, box.y + box.height / 2);
      await level(1);
      await thumbOnDot(1);
      // 채움은 오른쪽으로 진해지는 파란 그라데이션(blue-400 → blue-500 → 주요 버튼 blue-600)이고, 손잡이는 흰 원(반지름 = 트랙 높이 절반 - 3px)이다.
      const blues = theme === 'dark' ? ['rgb(100, 168, 255)', 'rgb(52, 133, 250)', 'rgb(25, 101, 211)'] : ['rgb(100, 168, 255)', 'rgb(49, 130, 246)', 'rgb(16, 101, 204)'];
      expect(await page.evaluate(() => {
        const stops = [...document.querySelectorAll('#stage-slider-gradient stop')].map(stop => [stop.getAttribute('offset'), getComputedStyle(stop).stopColor]);
        const fill = getComputedStyle(document.querySelector('.stage-slider-fill')).fill;
        const knob = getComputedStyle(document.querySelector('.stage-slider-thumb'));
        return [stops, fill.includes('#stage-slider-gradient'), knob.fill, knob.r];
      })).toEqual([[['0', blues[0]], ['.333', blues[1]], ['.667', blues[1]], ['1', blues[2]]], true, 'rgb(255, 255, 255)', '10px']);
      // '생성 범위' 이름은 자막 분할 방식처럼 왼쪽 이름 열에 같은 글자로 있고, 트랙은 그 오른쪽 같은 줄에 있다.
      const row = await page.evaluate(() => {
        const name = document.querySelector('#output-stage-label'), other = document.querySelector('.interval-field legend');
        const font = element => ['fontFamily', 'fontSize', 'fontWeight', 'color'].map(key => getComputedStyle(element)[key]);
        const a = name.getBoundingClientRect(), b = document.querySelector('.stage-slider-track').getBoundingClientRect();
        const select = document.querySelector('#interval-select').getBoundingClientRect();
        return {sameFont: JSON.stringify(font(name)) === JSON.stringify(font(other)), right: a.right <= b.left, centered: Math.abs((a.top + a.bottom) / 2 - (b.top + b.bottom) / 2) <= 2, column: Math.abs(b.left - select.left) <= 1};
      });
      expect(row).toEqual({sameFont: true, right: true, centered: true, column: true});
      // 키보드: End·Home·화살표. 범위 밖으로는 나가지 않는다.
      await expect(slider).toBeFocused();
      await page.keyboard.press('End');
      await level(4);
      await page.keyboard.press('ArrowRight');
      await level(4);
      // 시작 전 처리 현황은 슬라이더 값만큼 보인다: 4단계면 문제 생성까지 5줄, 1단계면 2줄.
      await expect(stages).toHaveText([/^음성 추출/, /^자막 생성/, /^목차 구성/, /^내용 요약/, /^문제 생성/]);
      await page.keyboard.press('ArrowLeft');
      await level(3);
      await page.keyboard.press('ArrowLeft');
      await level(2);
      await page.keyboard.press('Home');
      await level(1);
      await expect(stages).toHaveCount(2);
      await page.keyboard.press('ArrowUp');
      await level(2);
      // 손잡이를 끌면 따라오고(끄는 중 표시), 놓으면 가장 가까운 단계로 맞춰진다.
      const knob = await thumb.boundingBox();
      await page.mouse.move(knob.x + knob.width / 2, knob.y + knob.height / 2);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * 0.6, box.y + box.height / 2, {steps: 5});
      await expect(slider).toHaveAttribute('data-dragging', 'true');
      await level(3);
      await page.mouse.move(box.x + box.width * 0.4, box.y + box.height / 2, {steps: 5});
      await page.mouse.up();
      await expect(slider).not.toHaveAttribute('data-dragging', 'true');
      await level(2);
      await thumbOnDot(2);
      // 2단계면 손잡이 오른쪽은 회색 트랙만 보인다(채움이 잘려 그 자리를 덮지 않는다).
      expect(await page.evaluate(({x, y, w}) => [0.25, 0.8].map(ratio => document.elementFromPoint(x + w * ratio, y).getAttribute('class')), {x: box.x, y: box.y + box.height / 2, w: box.width})).toEqual(['stage-slider-fill', 'stage-slider-rail stage-slider-shape']);
      // 단계 이름을 눌러도 그 단계로 간다. 고른 단계 이름만 굵게(파랗게) 강조한다.
      await page.locator('.stage-slider-labels li', {hasText: '자막 생성'}).click();
      await level(1);
      expect(await page.evaluate(() => [...document.querySelectorAll('.stage-slider-labels li')].map(li => getComputedStyle(li).fontWeight))).toEqual(['600', '400', '400', '400']);
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      expect(bodies[0].output_stage).toBe('subtitles');
      expect(bodies[0]).not.toHaveProperty('subtitles_only');
      // 시작 뒤에는 잠겨 클릭·키보드를 받지 않는다.
      await expect(slider).toHaveAttribute('aria-disabled', 'true');
      await expect(slider).toHaveAttribute('tabindex', '-1');
      await page.mouse.click(box.x + box.width - 4, box.y + box.height / 2);
      await level(1);
      await expect(stages).toHaveText([/^음성 추출/, /^자막 생성/]);
      expect(await stages.nth(1).evaluate(li => getComputedStyle(li, '::after').display)).toBe('none');
      await step(page, url, 'complete');
      await page.waitForFunction(() => state.batch?.state === 'completed' && state.batch.workflow_completed === 1 && state.result?.job.state === 'completed' && !state.busy);
      await expect(page.locator('#workflow-stages li:visible[data-state=done]')).toHaveCount(2);
      await expect(page.locator('#elapsed')).toHaveText('처리 종료');
      // 목차/요약·CSV·JSON 칩은 꺼지고 패널은 뜨지 않는다.
      for (const chip of ['#overview-toggle', '#table-toggle', '#json-toggle']) await expect(page.locator(chip)).toBeDisabled();
      for (const panel of ['#analysis-panel', '#result-table', '#json-view']) await expect(page.locator(panel)).toBeHidden();
      // 다운로드: 자막 파일은 켜지고 목차 파일은 꺼진다. MP4는 FFmpeg 유무만 따른다.
      await page.locator('#download-toggle').click();
      for (const id of ['txt', 'srt', 'vtt', 'smi']) await expect(page.locator(`#download-${id}`)).toBeEnabled();
      for (const id of ['txt', 'km101', 'csv', 'zip']) await expect(page.locator(`#download-analysis-${id}`)).toBeDisabled();
      await page.locator('#download-toggle').click();
      // 일괄 다운로드: 목차 항목만 꺼진다(메뉴는 영상 2개 이상부터 보인다).
      await page.evaluate(() => {
        state.batch.jobs.push({...state.batch.jobs[0], id: 'second'});
        BatchDownloadUI.update();
      });
      await expect(page.locator('[data-batch-format=analysis]')).toBeDisabled();
      for (const format of ['txt', 'srt', 'vtt', 'smi']) await expect(page.locator(`[data-batch-format=${format}]`)).toBeEnabled();
      // 다시 열어도 저장값으로 복원되고, 새 작업은 기본값 4단계(문제 생성까지)로 돌아간다.
      await page.reload();
      await page.waitForFunction(() => state.batch?.state === 'completed' && !state.busy);
      await level(1);
      await expect(slider).toHaveAttribute('aria-disabled', 'true');
      await freshUpload(page, dir);
      await level(4);
      await expect(slider).toHaveAttribute('aria-disabled', 'false');
      // 2단계(목차 구성까지): 내용 요약 단계와 전체 요약 칸이 없다.
      await page.locator('.stage-slider-labels li', {hasText: '목차 구성'}).click();
      await level(2);
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      expect(bodies[1].output_stage).toBe('chapters');
      await expect(stages).toHaveText([/^음성 추출/, /^자막 생성/, /^목차 구성/]);
      expect(await stages.nth(2).evaluate(li => getComputedStyle(li, '::after').display)).toBe('none');
      await page.evaluate(() => WholeSummaryUI.sync());
      await expect(page.locator('#whole-summary')).toBeHidden();
      await page.reload();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await level(2);
      await expect(stages).toHaveCount(3);
      for (const chip of ['#table-toggle', '#json-toggle']) await expect(page.locator(chip)).toBeEnabled();
      // 열려 있던 JSON 패널도 자막만 생성하는 작업으로 바뀌면 닫힌다.
      await page.locator('#json-toggle').click();
      await expect(page.locator('#json-view')).toBeVisible();
      await page.evaluate(() => {
        state.batch.subtitles_only = 1;
        JsonView.sync();
      });
      await expect(page.locator('#json-view')).toBeHidden();
      await step(page, url, 'complete');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`output stage slider: a mouse press never draws the focus ring, even as the first click after loading; the keyboard does (${theme})`, async () => {
    const {
      page,
      errors,
      context,
      dir,
      url
    } = await open('generation', theme, {
      ready: () => true,
      // 화면 배율·폭과 무관한지 본다: 라이트는 125%·넓은 화면, 다크는 150%·좁은 화면(한 열 배치).
      viewport: theme === 'light' ? {width: 1440, height: 900} : {width: 700, height: 900},
      deviceScaleFactor: theme === 'light' ? 1.25 : 1.5
    });
    try {
      const slider = page.locator('#output-stage'),
        bodies = [];
      // 슬라이더 자신과 트랙의 테두리(outline) 모양·색, 그리고 이 테마의 --color-focus 색(다크는 흰색 #f1f1f1)을 읽는다.
      const ring = () => page.evaluate(() => {
        const element = document.querySelector('#output-stage'),
          track = getComputedStyle(element.querySelector('.stage-slider-track')),
          probe = document.createElement('i');
        probe.style.color = 'var(--color-focus)';
        element.append(probe);
        const focus = getComputedStyle(probe).color;
        probe.remove();
        return {own: getComputedStyle(element).outlineStyle, track: track.outlineStyle, color: track.outlineStyle !== 'none' && track.outlineColor === focus};
      });
      const none = {own: 'none', track: 'none', color: false};
      await page.route('**/api/batches/*/start', r => {
        bodies.push(r.request().postDataJSON());
        return r.continue();
      });
      await freshUpload(page, dir);
      // 다시 열어 아직 아무것도 누르지 않은 새 문서에서 첫 클릭이 슬라이더인 경우가 흰 테두리의 재현 조건이었다
      // (preventDefault 뒤 script focus()라 Chrome이 :focus-visible을 켠다). 시작 전 작업도 기본값 4단계로 열린다.
      await page.reload();
      await page.waitForFunction(() => state.batch?.state === 'draft' && !state.busy);
      await expect(slider).toHaveAttribute('aria-valuenow', '4');
      await page.locator('.stage-slider-labels li', {hasText: '목차 구성'}).click();
      await expect(slider).toHaveAttribute('aria-valuenow', '2');
      await expect(slider).toBeFocused();
      await expect(slider).toHaveAttribute('data-pointer-focus', 'true');
      // 재현 조건이 성립했는지(브라우저는 이 마우스 포커스를 :focus-visible로 본다) 확인한 뒤, 그래도 링이 없어야 한다.
      expect(await slider.evaluate(element => element.matches(':focus-visible'))).toBe(true);
      expect(await ring()).toEqual(none);
      // 키를 누르면 키보드 사용자에게 포커스 링이 보인다(트랙 바깥 2px, 테마의 포커스 색).
      await page.keyboard.press('ArrowRight');
      await expect(slider).toHaveAttribute('aria-valuenow', '3');
      await expect(slider).not.toHaveAttribute('data-pointer-focus', 'true');
      expect(await ring()).toEqual({own: 'none', track: 'solid', color: true});
      // 다시 마우스로 누르면 링이 사라지고, 끌어도 생기지 않는다.
      await page.locator('.stage-slider-labels li', {hasText: '자막 생성'}).click();
      expect(await ring()).toEqual(none);
      await slider.scrollIntoViewIfNeeded();
      const box = await page.locator('#output-stage .stage-slider-track').boundingBox();
      await page.mouse.move(box.x + 4, box.y + box.height / 2);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * 0.9, box.y + box.height / 2, {steps: 5});
      expect(await ring()).toEqual(none);
      await page.mouse.up();
      await expect(slider).toHaveAttribute('aria-valuenow', '4');
      expect(await ring()).toEqual(none);
      // 직전 입력이 키보드였어도(포커스를 잃은 뒤 키 입력) 마우스로 누르면 링이 없다. 포커스를 잃으면 표시도 지운다.
      await page.evaluate(() => document.activeElement.blur());
      await expect(slider).not.toHaveAttribute('data-pointer-focus', 'true');
      await page.keyboard.press('Escape');
      await page.locator('.stage-slider-labels li', {hasText: '내용 요약'}).click();
      expect(await ring()).toEqual(none);
      // 키보드로 들어오면(Tab 등 마우스 없이 받은 포커스) 링이 보인다.
      await page.evaluate(() => document.activeElement.blur());
      await page.keyboard.press('Escape');
      await slider.focus();
      expect(await ring()).toEqual({own: 'none', track: 'solid', color: true});
      // 4단계(문제 생성까지)로 시작하면 output_stage questions가 서버로 간다.
      await page.keyboard.press('End');
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      expect(bodies.map(body => body.output_stage)).toEqual(['questions']);
      // 공용 데이터 서버를 실행 중인 묶음 없이 남겨 둔다.
      await step(page, url, 'fail');
      await page.waitForFunction(() => state.batch?.state === 'failed');
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`output stage change after pause: locked while running, raise and lower every way, refusal, reload, restart (${theme})`, async () => {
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
      const slider = page.locator('#output-stage'),
        track = page.locator('#output-stage .stage-slider-track'),
        stages = page.locator('#workflow-stages li:visible'),
        bodies = [];
      const names = ['자막 생성', '목차 구성', '내용 요약', '문제 생성'];
      const level = async value => {
        await expect(slider).toHaveAttribute('aria-valuenow', String(value));
        await expect(slider).toHaveAttribute('aria-valuetext', names[value - 1] + '까지');
      };
      // 처리 현황에 보이는 단계 이름이 범위와 같은지 본다(1단계 → 2개, 2단계 → 3개, 3단계 → 4개, 4단계 → 5개).
      const shown = value => expect(stages).toHaveText([/^음성 추출/, /^자막 생성/, /^목차 구성/, /^내용 요약/, /^문제 생성/].slice(0, value + 1));
      // 서버 응답으로 받은 묶음의 세 열이 그 단계 값이 될 때까지 기다린다.
      const saved = value => page.waitForFunction(v => !state.busy && state.batch.subtitles_only === Number(v === 1) && state.batch.skip_summary === Number(v === 2) && state.batch.make_questions === Number(v === 4), value);
      await page.route('**/api/batches/*/output-stage', r => {
        bodies.push(r.request().postDataJSON().output_stage);
        return r.continue();
      });
      await freshUpload(page, dir);
      await page.locator('.stage-slider-labels li', {hasText: '목차 구성'}).click();
      await level(2);
      // 시작 전(draft) 조작은 시작 요청에 실려 가며 범위 변경 API를 부르지 않는다.
      expect(bodies).toEqual([]);
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await shown(2);
      // 처리 중: 잠기고, 왜 잠겼는지 알려 준다. 눌러도·키를 눌러도 바뀌지 않는다.
      await step(page, url, 'claim');
      await page.waitForFunction(() => state.batch.jobs[0].state === 'processing');
      await expect(slider).toHaveAttribute('aria-disabled', 'true');
      await expect(slider).toHaveAttribute('title', '일시중지하면 생성 범위를 바꿀 수 있습니다.');
      const box = await track.boundingBox();
      await page.mouse.click(box.x + box.width - 4, box.y + box.height / 2);
      await page.keyboard.press('End');
      await level(2);
      // 일시중지 요청 중(처리 중 영상이 아직 멈추지 않음)에도 잠겨 있다.
      await page.locator('#generation-control').click();
      await page.waitForFunction(() => state.batch?.state === 'stop_requested' && !state.busy);
      await expect(slider).toHaveAttribute('aria-disabled', 'true');
      await expect(slider).toHaveAttribute('title', '일시중지하면 생성 범위를 바꿀 수 있습니다.');
      await page.mouse.click(box.x + 4, box.y + box.height / 2);
      await level(2);
      expect(bodies).toEqual([]);
      // 일시중지가 확정되면 풀린다.
      await step(page, url, 'ack');
      await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
      await expect(slider).toHaveAttribute('aria-disabled', 'false');
      await expect(slider).toHaveAttribute('tabindex', '0');
      await expect(slider).toHaveAttribute('title', '');
      // 늘리기 2 → 4(트랙 오른쪽 끝 클릭): 저장되고 내용 요약·문제 생성 단계가 생긴다.
      await page.mouse.click(box.x + box.width - 4, box.y + box.height / 2);
      await saved(4);
      await level(4);
      await shown(4);
      await toast(page, '생성 범위를 문제 생성까지로 바꿨습니다. 재시작하면');
      // 줄이기 4 → 1(키보드 Home): 자막 생성만 남는다.
      await expect(slider).toBeFocused();
      await page.keyboard.press('Home');
      await saved(1);
      await level(1);
      await shown(1);
      // 늘리기 1 → 2(화살표), 줄이기 2 → 1·늘리기 1 → 3(단계 이름 클릭), 줄이기 3 → 2(끌기).
      await page.keyboard.press('ArrowRight');
      await saved(2);
      await shown(2);
      await page.locator('.stage-slider-labels li', {hasText: '자막 생성'}).click();
      await saved(1);
      await page.locator('.stage-slider-labels li', {hasText: '내용 요약'}).click();
      await saved(3);
      await shown(3);
      const knob = await page.locator('#output-stage .stage-slider-thumb').boundingBox();
      await page.mouse.move(knob.x + knob.width / 2, knob.y + knob.height / 2);
      await page.mouse.down();
      await page.mouse.move(box.x + box.width * 0.45, box.y + box.height / 2, {steps: 5});
      await page.mouse.up();
      await saved(2);
      await level(2);
      await shown(2);
      expect(bodies).toEqual(['questions', 'subtitles', 'chapters', 'subtitles', 'summary', 'chapters']);
      // 값이 그대로인 조작(같은 단계 클릭, 끝에서 더 미는 키)은 요청하지 않는다.
      await page.locator('.stage-slider-labels li', {hasText: '목차 구성'}).click();
      await page.locator('.stage-slider-labels li', {hasText: '내용 요약'}).click();
      await saved(3);
      await page.keyboard.press('End');
      await saved(4);
      await page.keyboard.press('ArrowUp');
      await page.keyboard.press('ArrowLeft');
      await saved(3);
      await page.keyboard.press('ArrowLeft');
      await saved(2);
      expect(bodies.slice(6)).toEqual(['summary', 'questions', 'summary', 'chapters']);
      // 서버가 거절하면(이미 시작한 단계를 빼는 경우 409) 알림을 띄우고 묶음 값으로 되돌린다.
      await page.route('**/api/batches/*/output-stage', r => r.fulfill({
        status: 409,
        json: {
          detail: '이미 목차 구성 단계를 시작했거나 마친 영상이 있어 범위를 줄일 수 없습니다. 범위를 늘리는 것은 가능합니다.'
        }
      }));
      await page.keyboard.press('Home');
      await toast(page, '범위를 줄일 수 없습니다');
      await page.waitForFunction(() => !state.busy);
      await level(2);
      await shown(2);
      await expect(slider).toHaveAttribute('aria-disabled', 'false');
      // 줄인 결과 남은 일이 없어 서버가 묶음을 마치면 그 사실을 알리고 잠근다(응답만 흉내 내며 저장하지 않는다).
      // 실제 서버 SSE 는 1초마다 저장된 'stopped' 를 보내 흉내 낸 완료를 덮으므로(검사가 1초 안에 끝나야 통과하던 경합)
      // SSE 를 닫고, 그 사이 다른 GET 도 같은 완료 상태를 받게 한다. 아래 reload 가 새로 연결한다.
      await page.evaluate(() => state.source.close());
      let finished = null;
      const batchUrl = `**/api/batches/${await page.evaluate(() => state.batch.id)}`;
      await page.route(batchUrl, r => finished ? r.fulfill({json: finished}) : r.continue());
      await page.route('**/api/batches/*/output-stage', async r => {
        const batch = await page.evaluate(() => state.batch);
        finished = {...batch, state: 'completed', subtitles_only: 1, skip_summary: 0, make_questions: 0};
        return r.fulfill({json: finished});
      });
      await page.keyboard.press('Home');
      await toast(page, '남은 단계가 없어 작업을 마쳤습니다');
      await page.waitForFunction(() => state.batch.state === 'completed' && !state.busy);
      await level(1);
      await expect(slider).toHaveAttribute('aria-disabled', 'true');
      await page.unroute('**/api/batches/*/output-stage');
      await page.unroute(batchUrl);
      // 다시 열면 서버에 저장된 값(2단계)으로 돌아온다.
      await page.reload();
      await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
      await level(2);
      await shown(2);
      await expect(slider).toHaveAttribute('aria-disabled', 'false');
      // 늘린 뒤 재시작하면 바뀐 범위로 처리한다. 처리 중에는 다시 잠긴다.
      await page.route('**/api/batches/*/output-stage', r => {
        bodies.push(r.request().postDataJSON().output_stage);
        return r.continue();
      });
      await page.locator('.stage-slider-labels li', {hasText: '내용 요약'}).click();
      await saved(3);
      // 합성 영상은 체크포인트가 없어 재시작이 '처음부터'를 묻는다. 수락한다.
      page.__dialog = d => d.accept();
      await page.locator('#start').click();
      await page.waitForFunction(() => state.batch?.state === 'running' && !state.busy);
      await expect(slider).toHaveAttribute('aria-disabled', 'true');
      await level(3);
      await shown(3);
      // 처리 중에 commitOutputStage가 불려도 요청하지 않는다(일시중지 중에만 저장).
      const count = bodies.length;
      await page.evaluate(async () => {
        setOutputStage(1);
        await commitOutputStage();
        setOutputStage(batchOutputLevel(state.batch));
      });
      expect(bodies.length).toBe(count);
      await level(3);
      // 같은 서버를 쓰는 다음 검사가 '앞 작업 대기'에 걸리지 않도록 묶음을 끝낸다.
      await step(page, url, 'complete');
      await page.waitForFunction(() => state.batch?.state === 'completed' && !state.busy);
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
            detail: '체크포인트가 없어 처음부터 처리해야 합니다.',
            code: 'CHECKPOINT_RESTART_REQUIRED'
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
            detail: '처음부터 다시 추론해야 합니다.',
            code: 'CHECKPOINT_RESTART_REQUIRED'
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
        s.segmentation_mode = 'adaptive';
        showCompare();
        const a = document.querySelector('#diff-basis').textContent;
        document.querySelector('#compare-dialog').close();
        s.segmentation_mode = 'auto';
        s.segmentation_timing = 'reflow';
        showCompare();
        const b = document.querySelector('#diff-basis').textContent;
        document.querySelector('#compare-dialog').close();
        return [a, b];
      })).toEqual(['가독성 최적화로 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존', '자동로 재구성한 AI 원본 ↔ 마지막 저장본 · AI 인식 원본은 별도 보존']);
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
        // 화면의 주기적 갱신이 넣어 둔 상태를 덮어쓸 수 있어, 표시를 확인할 때까지 다시 넣는다.
        await expect(async () => {
          await page.evaluate(j => {
            Object.assign(state.batch.jobs[1], j);
            state.batch.stop_notice = state.batch.restart_notice = undefined;
            renderResult();
          }, job);
          await expect(page.locator('.empty-state h3')).toHaveText(title, { timeout: 1000 });
        }).toPass();
      }
      await expect(page.locator('.empty-state p')).toContainText('이어서 처리합니다');
      // 일시중지 계열은 배경을 없앤 쉬는 방울이 그림을 보인다.
      await expect(page.locator('.processing-mascot')).toHaveAttribute('src', /bangwooli_resting\.png/);
      // src가 바뀐 직후에는 그림이 아직 내려받는 중일 수 있어 다 불러올 때까지 기다린다.
      await expect.poll(() => page.locator('.processing-mascot').evaluate(image => image.complete && image.naturalWidth > 0)).toBe(true);
      await page.evaluate(() => {
        state.batch.jobs[1].state = 'processing';
        renderResult();
      });
      await expect(page.locator('.processing-mascot')).toBeVisible();
      // 이 컨텍스트는 동작 줄이기다. 그래도 처리 중 방울이는 움직이는 WebP를 쓴다(사용자 결정, 2026-11-11).
      await expect.poll(() => page.locator('.processing-mascot img').evaluate(image => image.currentSrc)).toMatch(/bangwooli-typing\.webp/);
      await page.evaluate(() => {
        state.batch.jobs[1].state = 'failed';
        state.batch.jobs[1].error = '';
        renderQueue();
      });
      await expect(page.locator('#queue .queue-row').nth(1).locator('.retry')).toBeVisible();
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
      // 음성 파일(audio_only)은 MP4 버튼을 끄고 이유를 보이며, 플레이어 칸에 '음성 파일' 표시를 붙인다.
      const markAudio = value => page.evaluate(flag => {
        state.batch.jobs.find(job => job.id === state.selected).audio_only = flag;
        updateControls();
        ReviewPlayer.sync();
      }, value);
      await markAudio(true);
      await expect(page.locator('#download-mp4')).toBeDisabled();
      await expect(page.locator('#ffmpeg-help')).toHaveText('음성 파일은 화면이 없어 자막 입힌 MP4를 만들 수 없습니다.');
      await expect(page.locator('.review-media')).toHaveClass(/audio-only/);
      expect(await page.locator('.review-media').evaluate(node => getComputedStyle(node, '::before').content)).toContain('음성 파일');
      await markAudio(false);
      await expect(page.locator('#download-mp4')).toBeEnabled();
      await expect(page.locator('#ffmpeg-help')).toHaveText('마지막 저장본을 영상에 삽입합니다.');
      await expect(page.locator('.review-media')).not.toHaveClass(/audio-only/);
      // 영상 칸은 실제 영상 비율에 딱 맞고(검은 여백 없음), 영상이 보이는 크기는 예전 칸(폭 clamp(300px,36%,520px)·
      // 높이 clamp(150px,24vh,220px)에 contain)과 같다: 폭 = min(예전 칸 폭, 높이 × 비율). 비율을 모르면 16:9.
      const fit = size => page.evaluate(([w, h]) => {
        const video = document.querySelector('#review-video');
        Object.defineProperty(video, 'videoWidth', { configurable: true, get: () => w });
        Object.defineProperty(video, 'videoHeight', { configurable: true, get: () => h });
        video.dispatchEvent(new Event('resize'));
        const rect = video.getBoundingClientRect(), media = document.querySelector('.review-media').getBoundingClientRect();
        const gridW = document.querySelector('#player-content').clientWidth;
        const oldCol = Math.min(520, Math.max(300, gridW * .36)), oldH = Math.min(220, Math.max(150, innerHeight * .24));
        return { ratio: rect.width / rect.height, width: rect.width, expected: Math.min(oldCol, oldH * (w && h ? w / h : 16 / 9)),
          media: [media.width - rect.width, media.height - rect.height] };
      }, size);
      const wide = await fit([1920, 1080]), old = await fit([640, 480]), tall = await fit([1080, 1920]), unknown = await fit([0, 0]);
      expect(wide.ratio).toBeCloseTo(16 / 9, 2);
      expect(old.ratio).toBeCloseTo(4 / 3, 2);
      expect(tall.ratio).toBeCloseTo(9 / 16, 2);
      expect(unknown.ratio).toBeCloseTo(16 / 9, 2);
      for (const item of [wide, old, tall, unknown]) {
        expect(Math.abs(item.width - item.expected)).toBeLessThan(1);
        expect(item.media.map(Math.abs).every(gap => gap < .5)).toBe(true);
      }
      await page.evaluate(() => { const video = document.querySelector('#review-video'); delete video.videoWidth; delete video.videoHeight; });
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
  test(`live preview types recognized text beside the mascot and follows the bottom (${theme})`, async () => {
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
      const batch = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
      const index = await page.evaluate(() => state.batch.jobs.findIndex(job => job.id === state.selected));
      const heard = [];
      // SSE 가 조용하면 화면이 GET 으로 상태를 받는다(SSE_QUIET_MS). 실제 서버처럼 GET 도 마지막 SSE 와 같은 상태를 준다.
      let current = batch;
      await page.route(`**/api/batches/${batch.id}`, r => r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(current)}));
      // 서버 SSE 처럼 최근 60줄과 전체 줄 수를 싣는다.
      const send = async (extra = {}) => {
        const copy = JSON.parse(JSON.stringify(batch));
        Object.assign(copy.jobs[index], {
          state: 'processing',
          heard: heard.slice(-60),
          heard_count: heard.length,
          heard_epoch: 1
        }, extra);
        current = copy;
        body = 'retry: 600000\n\n' + `data: ${JSON.stringify(copy)}\n\n`;
        await page.evaluate(() => connectEvents());
      };
      const lines = () => page.locator('.live-line').evaluateAll(items => items.map(item => item.textContent));
      await send();
      // 처리 중: 왼쪽 미리보기, 오른쪽 움직이는 방울이.
      await expect(page.locator('.processing-live .live-transcript')).toBeVisible();
      await expect.poll(() => page.locator('.processing-live .processing-mascot img').evaluate(image => image.currentSrc)).toMatch(/bangwooli-typing\.webp/);
      const boxes = await page.evaluate(() => [document.querySelector('.live-transcript'), document.querySelector('.processing-live > .empty-state')].map(item => item.getBoundingClientRect().left));
      expect(boxes[0]).toBeLessThan(boxes[1]);
      // 첫 글이 오기 전(모델 준비·말소리 없는 앞부분)에는 커서만 남지 않고 안내 문구가 보인다.
      await expect(page.locator('.live-waiting')).toBeVisible();
      // 묶음 하나가 오면 한 번에 붙지 않고 한 글자씩 적히다가 보낸 글과 같아진다.
      heard.push('방울이가 첫 번째 문장을 듣고 적는 중입니다', '두 번째 문장도 이어서 적어요');
      await send();
      await expect.poll(async () => (await lines()).join('').length).toBeGreaterThan(0);
      const partial = (await lines()).join('');
      expect(partial.length).toBeLessThan(heard.join('').length);
      await expect(page.locator('.live-waiting')).toBeHidden();
      await expect.poll(lines, {
        timeout: 15000
      }).toEqual(heard);
      // 상태가 다시 와서 화면을 새로 그려도 같은 칸과 이미 적힌 글이 그대로다.
      await page.evaluate(() => {
        document.querySelector('.live-transcript').dataset.mark = 'same';
        renderResult();
      });
      await expect(page.locator('.live-transcript')).toHaveAttribute('data-mark', 'same');
      expect(await lines()).toEqual(heard);
      // 글이 넘치면 칸이 맨 아래를 따라간다.
      // 빠른 GPU처럼 묶음이 0.3초 간격으로 이어 오면 타이핑도 그 속도를 따라 빨라진다.
      for (let burst = 0; burst < 4; burst++) {
        for (let line = 0; line < 10; line++) heard.push(`${burst * 10 + line + 3}번째 줄은 화면을 아래로 밀어낼 만큼 충분히 긴 자막 문장입니다`);
        await send();
        await page.waitForTimeout(300);
      }
      await expect.poll(lines, {
        timeout: 20000
      }).toEqual(heard);
      const gap = () => page.locator('.live-transcript').evaluate(panel => panel.scrollHeight - panel.scrollTop - panel.clientHeight);
      expect(await page.locator('.live-transcript').evaluate(panel => panel.scrollHeight > panel.clientHeight)).toBe(true);
      expect(await gap()).toBeLessThan(2);
      // 느린 CPU: 자동 스크롤의 scroll 이벤트가 글이 더 늘어난 뒤에 와도(바닥에서 멀어 보여도) 따라가기를 끄지 않는다.
      await page.locator('.live-transcript').evaluate(panel => {
        const pad = document.createElement('div');
        pad.style.height = '400px';
        panel.append(pad);
        panel.dispatchEvent(new Event('scroll'));
        pad.remove();
      });
      heard.push('글이 밀린 뒤 도착한 문장');
      await send();
      await expect.poll(lines, {
        timeout: 15000
      }).toEqual(heard);
      expect(await gap()).toBeLessThan(2);
      // 위로 올려 읽는 중이면 새 글이 와도 끌어내리지 않는다.
      await page.locator('.live-transcript').evaluate(panel => {
        panel.scrollTop = 0;
        panel.dispatchEvent(new Event('scroll'));
      });
      heard.push('위로 올린 동안 도착한 문장');
      await send();
      // 앞 묶음과 간격이 길어 타이핑이 느려진 상태다(묶음 간격을 따라감).
      await expect.poll(lines, {
        timeout: 15000
      }).toEqual(heard);
      expect(await page.locator('.live-transcript').evaluate(panel => panel.scrollTop)).toBe(0);
      // 글자는 배경과 다른 색으로 보인다(라이트·다크).
      const colors = await page.locator('.live-lines').evaluate(item => [getComputedStyle(item).color, getComputedStyle(item.closest('.live-transcript')).backgroundColor]);
      expect(colors[0]).not.toBe(colors[1]);
      // 좁은 화면: 방울이를 위에, 미리보기를 아래에 쌓는다.
      await page.setViewportSize({
        width: 375,
        height: 812
      });
      await expect.poll(() => page.locator('.processing-live').evaluate(item => getComputedStyle(item).gridTemplateColumns.split(' ').length)).toBe(1);
      const stacked = await page.evaluate(() => [document.querySelector('.processing-live > .empty-state'), document.querySelector('.live-transcript')].map(item => item.getBoundingClientRect().top));
      expect(stacked[0]).toBeLessThan(stacked[1]);
      await page.setViewportSize({
        width: 1440,
        height: 900
      });
      // 완료되면 미리보기 대신 최종 자막 행을 보인다.
      await send({
        state: 'completed',
        revision: batch.jobs[index].revision
      });
      await expect(page.locator('#subtitle-rows .segment').first()).toBeVisible();
      await expect(page.locator('.live-transcript')).toHaveCount(0);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`a held SSE stream (tunnel) falls back to GET so the active stage keeps pulsing (${theme})`, async () => {
    // Cloudflare 터널은 SSE 첫머리를 약 1분 붙잡았다(ENGINEERING 6장). 그동안 GET 응답으로 진행 중 빛과 미리보기가 이어져야 한다.
    const {
      page,
      errors,
      context
    } = await open('review', theme);
    try {
      const batch = await page.evaluate(() => JSON.parse(JSON.stringify(state.batch)));
      const index = await page.evaluate(() => state.batch.jobs.findIndex(job => job.id === state.selected));
      const running = count => {
        const copy = JSON.parse(JSON.stringify(batch));
        copy.state = 'running';
        Object.assign(copy.jobs[index], {state: 'processing', workflow_state: 'processing', processing_phase: 'audio_analysis',
          progress: 0, heard: Array.from({length: count}, (_, i) => `줄 ${i + 1}`), heard_count: count, heard_epoch: 1});
        return copy;
      };
      let gets = 0;
      await page.route('**/api/batches/*/events', () => {});   // 응답하지 않는다(헤더도 데이터도 오지 않음)
      await page.route(`**/api/batches/${batch.id}`, r => {
        gets += 1;
        return r.fulfill({status: 200, contentType: 'application/json', body: JSON.stringify(running(2))});
      });
      await page.evaluate(() => {
        ProgressStatus.connection(false);
        connectEvents();
      });
      await expect(page.locator('#workflow-stages li').first()).toHaveAttribute('data-pulsing', 'true', {timeout: 8000});
      expect(gets).toBeGreaterThan(0);
      // 붙잡혔던 옛 SSE(줄 수가 더 적음)가 GET 뒤에 와도 이미 적은 줄을 다시 적지 않는다.
      await expect.poll(() => page.locator('.live-transcript').textContent(), {timeout: 8000}).toContain('줄 2');
      await page.evaluate(([id, older, newer]) => {
        applyBatch(id, older);
        applyBatch(id, newer);
      }, [batch.id, running(1), running(3)]);
      await expect.poll(() => page.locator('.live-transcript').textContent(), {timeout: 8000}).toContain('줄 3');
      const text = await page.locator('.live-transcript').textContent();
      expect(text.split('줄 2').length - 1).toBe(1);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`server older than the screen files: no live panel and a restart notice (${theme})`, async () => {
    // 서버를 켠 채 업데이트하면 화면 파일만 새것이 된다. 미리보기 글을 보내지 않는 서버에서 빈 칸(커서만 깜빡임)을
    // 열지 않고, 다시 실행하라고 알린다(2026-11-13).
    const {
      page,
      errors,
      context
    } = await open('review', theme);
    try {
      await page.route('**/api/config', async r => {
        const res = await r.fetch(),
          c = await res.json();
        delete c.code_version;
        delete c.capabilities.live_preview;
        return r.fulfill({
          response: res,
          json: c
        });
      });
      await page.reload();
      await page.waitForFunction(() => state.batch?.jobs?.length && !state.busy);
      await expect(page.locator('#toast')).toContainText('서버가 이전 버전으로 실행 중입니다');
      await page.evaluate(() => {
        state.source?.close();
        Object.assign(selectedJob(), {
          state: 'processing'
        });
        renderResult();
      });
      await expect(page.locator('#subtitle-rows .processing-mascot')).toBeVisible();
      await expect(page.locator('.processing-live')).toHaveCount(0);
      expect(errors).toEqual([]);
    } finally {
      await context.close();
    }
  });
  test(`questions panel shows the evidence subtitle under each question's choices, also on a narrow screen (${theme})`, async () => {
    // 모델 해설 대신 근거 자막 원문(question_script)을 보기 아래에 그대로 보인다(2026-11-16 사용자 지시).
    // 옛 결과의 explanation 이 섞여 와도 화면에 보이지 않는다. 긴 근거는 3줄만 보이고 '전체 보기'로 펼친다(2026-11-17).
    const item = (level, script) => ({question_script: script, image_description: '', audio_start_time: '00:00:05.000',
      audio_end_time: '00:01:09.000', question: `${level} 질문입니다`, answer_1: '가', answer_2: '나', answer_3: '다', answer_4: '라',
      answer_5: '마', answer: [2], fib_info: 'false', answer_level: 4, question_level: level});
    const long = '작업을 시작하기 전에는 반드시 장비의 전원과 안전장치를 점검하고 이상이 있으면 관리자에게 알립니다. '.repeat(6).trim();
    const km101 = {local: [{timeline_text: [{timeline_start: '00:00:00', timeline_end: '00:01:00', timeline_title: '장비 점검',
      question_answer: [item('상', long), {...item('중', '장비를 점검합니다.'), explanation: '옛 해설이다.'},
        // 자동 검증에 걸린 문항(2026-11-16): 지우지 않고 배지와 사유를 보여 준다. 모르는 코드는 코드 그대로 보인다.
        {...item('하', '장비를 점검합니다.'), verification: 'review', verification_reasons: ['multiple_answers', 'evidence_mismatch', 'new_code']},
        {...item('하', '장비를 점검합니다.'), verification: 'passed', verification_reasons: []}]}]}]};
    const {page, errors, context} = await open('review', theme, {setup: page => page.route('**/analysis/download?format=km101', r => r.fulfill({json: km101}))});
    try {
      // 문제 생성 범위는 화면 상태에만 켠다. 실제 서버 SSE 가 1초마다 저장된 묶음(문제 없음)으로 덮어 버튼이 다시 꺼지므로 닫는다.
      await page.evaluate(() => {
        state.source.close();
        state.batch.make_questions = 1;
        QuestionView.sync();
      });
      await page.locator('#question-toggle').click();
      const cards = page.locator('.question-card');
      await expect(cards).toHaveCount(4);
      await expect(page.locator('#question-status')).toContainText('문제 4개 · 확인 필요 1개');
      await expect(page.locator('.question-review')).toHaveCount(1);
      await expect(cards.nth(2).locator('.question-review')).toHaveText('확인 필요');
      await expect(cards.nth(2).locator('.question-review-note')).toHaveText(
        '확인 필요 · 정답이 될 수 있는 보기가 여러 개예요 · 정답 내용이 근거 자막에 보이지 않아요 · new_code');
      await expect(page.locator('.question-review-note')).toHaveCount(1);
      // 순서: 보기 → 근거 자막 → (확인 필요면) 사유 줄
      expect(await cards.nth(2).evaluate(card => [...card.children].map(child => child.className))).toEqual(
        ['question-meta', 'question-text', 'question-choices', 'question-evidence', 'question-review-note']);
      expect(await cards.nth(0).evaluate(card => [...card.children].map(child => child.className))).toEqual(
        ['question-meta', 'question-text', 'question-choices', 'question-evidence']);
      const first = cards.nth(0).locator('.question-evidence');
      await expect(first.locator('.question-evidence-label')).toHaveText('근거 자막 · 00:05 ~ 01:09');
      await expect(first.locator('.question-evidence-text')).toHaveText(long);
      await expect(cards.nth(1).locator('.question-evidence-text')).toHaveText('장비를 점검합니다.');
      await expect(page.getByText('옛 해설이다.')).toHaveCount(0);
      // 긴 근거: 3줄로 접혀 있고 버튼으로 펼치고 접는다. 짧은 근거는 펼칠 것이 없어 버튼이 없다.
      const more = first.locator('.question-evidence-more');
      const clipped = () => first.locator('.question-evidence-text').evaluate(text => text.scrollHeight > text.clientHeight + 1);
      await expect(more).toHaveText('전체 보기');
      await expect(more).toHaveAttribute('aria-expanded', 'false');
      expect(await clipped()).toBe(true);
      await more.click();
      await expect(more).toHaveText('접기');
      await expect(more).toHaveAttribute('aria-expanded', 'true');
      expect(await clipped()).toBe(false);
      await more.press('Enter');
      await expect(more).toHaveText('전체 보기');
      expect(await clipped()).toBe(true);
      await expect(cards.nth(1).locator('.question-evidence-more')).toBeHidden();
      for (const width of [1440, 375]) {
        await page.setViewportSize({width, height: 900});
        await expect(first).toBeVisible();
        const overflow = await cards.nth(0).evaluate(card => card.scrollWidth - card.clientWidth);
        expect(overflow, `width ${width}`).toBeLessThanOrEqual(0);
      }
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
      // 파형은 자식 프로세스 디코딩이라 몇 초 뒤에 온다. 비교 도중에 오면 '오디오 추출 중' 줄이 파형으로 바뀌어 테마와 무관한 차이가 난다.
      await expect(page.locator('#review-waveform')).toHaveAttribute('data-ready', 'true', {
        timeout: 30000
      });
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
      await page.locator('#overview-toggle').click();
      await compare('overview open');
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
        summary: '첫 목차에서 다룬 내용 요약',
        start_ms: 0,
        end_ms: 20000,
        owned_segment_ids: [ids[0]]
      }, {
        id: 'chapter-002',
        title: '둘째 목차',
        summary: '둘째 목차에서 다룬 내용 요약',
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
      // 목차/요약 패널 하나에 위 전체 요약, 아래 목차가 있다. 목차마다 시각·제목 이동 버튼 아래에 목차별 요약 글이 붙는다(요약 없는 목차는 글 없음).
      await expect(page.locator('#chapter-list .chapter-summary')).toHaveText(['첫 목차에서 다룬 내용 요약', '둘째 목차에서 다룬 내용 요약']);
      expect(await page.evaluate(() => [...document.querySelectorAll('#chapter-list .chapter-item')].map(item => [item.children.length, item.querySelector('button').textContent.includes('요약')]))).toEqual([[2, false], [2, false], [1, false]]);
      // 토글·Escape·닫기 버튼은 초점을 되돌린다. 편집 중인 textarea 는 초점을 지킨다.
      await page.locator('#overview-toggle').click();
      await expect(page.locator('#overview')).toBeVisible();
      await expect(page.locator('#overview-toggle')).toHaveAttribute('aria-expanded', 'true');
      await expect(page.locator('#whole-summary')).toBeVisible();
      await expect(page.locator('#chapter-navigation')).toBeVisible();
      expect(await page.evaluate(() => Boolean(document.querySelector('#whole-summary').compareDocumentPosition(document.querySelector('#chapter-navigation')) & Node.DOCUMENT_POSITION_FOLLOWING))).toBe(true);
      await page.locator('#overview .overview-close').focus();
      await page.keyboard.press('Escape');
      await expect(page.locator('#overview')).toBeHidden();
      expect(await page.evaluate(() => document.activeElement.id)).toBe('overview-toggle');
      await page.locator('#overview-toggle').click();
      await page.locator('#overview .overview-close').click();
      await expect(page.locator('#overview')).toBeHidden();
      await page.locator('#overview-toggle').click();
      await page.locator('#overview-toggle').click();
      await expect(page.locator('#overview')).toBeHidden();
      // 수정을 누르면 목차/요약 패널이 함께 열리고 '목차/요약' 버튼이 눌린 상태다. 목차마다 입력칸이 생긴다.
      await page.locator('#edit').click();
      await expect(page.locator('#overview')).toBeVisible();
      await expect(page.locator('#overview-toggle')).toHaveAttribute('aria-expanded', 'true');
      await expect(page.locator('#chapter-list .chapter-edit')).toHaveCount(3);
      // 코드로 토글하면 textarea 초점이 남고, 포인터 클릭은 토글 버튼에 초점을 준다.
      await page.locator('.segment textarea').nth(3).focus();
      await page.evaluate(() => document.querySelector('#overview-toggle').click());
      await expect(page.locator('#overview')).toBeHidden();
      await page.evaluate(() => document.querySelector('#overview-toggle').click());
      await page.locator('#overview .overview-close').click();
      expect(await page.evaluate(() => document.activeElement.matches('.segment textarea'))).toBe(true);
      page.__dialog = d => d.accept();
      await page.locator('#cancel').click();
      // 1100px 이하에서는 곁 패널이 자막 자리를 모두 쓴다. 수정을 눌러도 열린 곁 패널을 닫아 자막 입력칸이 보이고, 목차 입력칸은 버튼으로 연다.
      await page.setViewportSize({
        width: 1024,
        height: 768
      });
      await page.locator('#overview-toggle').click();
      await expect(page.locator('#subtitle-body')).toBeHidden();
      await page.locator('#edit').click();
      await expect(page.locator('.segment textarea').first()).toBeVisible();
      await expect(page.locator('#overview')).toBeHidden();
      await expect(page.locator('#overview-toggle')).toHaveAttribute('aria-expanded', 'false');
      await page.locator('#overview-toggle').click();
      await expect(page.locator('#chapter-list .chapter-edit')).toHaveCount(3);
      await page.locator('#overview .overview-close').click();
      await expect(page.locator('.segment textarea').first()).toBeVisible();
      await page.locator('#cancel').click();
      await page.setViewportSize({
        width: 1440,
        height: 900
      });
      // 영상이 불러오기 전의 이동은 metadata 를 기다렸다가 찾아가고, 범위 밖 목차는 오류를 알린다.
      expect(await page.evaluate(() => document.querySelector('#review-video').readyState)).toBe(0);
      await page.locator('#overview-toggle').click();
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
      // 재생 중인 목차는 제목과 그 요약을 함께 감싼 줄 전체가 선택 면이다.
      expect(await page.evaluate(() => {
        const item = document.querySelector('#chapter-list button.active').closest('.chapter-item');
        return [getComputedStyle(item).backgroundColor !== 'rgba(0, 0, 0, 0)', getComputedStyle(item.nextElementSibling).backgroundColor];
      })).toEqual([true, 'rgba(0, 0, 0, 0)']);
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
      await page.locator('#overview-toggle').click();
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
      await page.locator('#edit').click();
      await page.locator('.segment textarea').first().fill('요약 화면의 미저장 수정');
      // 문구만 고친 자막 초안은 요약을 낡게 하지 않으므로 '준비 완료' 그대로다.
      await expect(badge).toHaveText('준비 완료');
      await expect(status).not.toContainText('저장되지 않은 자막 수정은 반영되지 않습니다');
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
      // 저장된 분석에 과거 요약(schema v1~v3)이 있어도 더는 보이지 않는다(legacy 경로 2026-11-02 삭제).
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
      await expect(page.locator('#whole-summary-content')).not.toHaveText('과거 분석 요약');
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
      // 앞 작업이 끝나기를 기다리는 작업(waiting_turn)은 준비 중이 아니라 기다린다고 보인다.
      await render({ ...base, state: 'running', waiting_turn: true, jobs: base.jobs.map(item => ({ ...item, state: 'queued', workflow_state: 'queued' })) });
      await expect(page.locator('#elapsed')).toHaveText('앞 작업이 끝나면 시작');
      await expect(page.locator('#workflow-stages li[data-state="active"]')).toHaveCount(0);
      // 4단계 판정(2026-11-01): 음성 추출 → 자막 생성 → 목차 구성 → 내용 요약.
      await expect(page.locator('#workflow-stages li')).toHaveText([/^음성 추출/, /^자막 생성/, /^목차 구성/, /^내용 요약/, /^문제 생성/]);
      // 단계별 소요 시간: 시간·분·초 표기, 내용 요약은 제목+요약 합, 도달하지 않은 단계는 비움.
      await render({ ...base, state: 'running', jobs: [job({ state: 'completed', workflow_state: 'processing', workflow_phase: 'chapter_titles', stage_times: {
        audio: { seconds: 5.9, started: null }, subtitle: { seconds: 3723, started: null }, chapter: { seconds: 125, started: null },
        titles: { seconds: 60, started: null }, summary: { seconds: 30, started: null } } })] });
      await expect(page.locator('#workflow-stages .stage-time')).toHaveText(['5초', '1시간 2분 3초', '2분 5초', '1분 30초', '']);
      await render({ ...base, state: 'running', jobs: [job({ state: 'processing', workflow_state: 'processing', processing_phase: 'audio_analysis', progress: 0, stage_times: {
        audio: { seconds: 2, started: Date.now() / 1000 - 10 }, summary: { seconds: 30, started: null } } })] });
      await expect(page.locator('#workflow-stages .stage-time').first()).toHaveText(/^1[23]초$/);
      await expect(page.locator('#workflow-stages .stage-time').nth(3)).toHaveText('');
      // 보이는 단계만 센다(문제 생성 줄은 생성 범위가 '문제 생성'인 묶음에서만 보인다).
      const stageStates = () => page.locator('#workflow-stages li:not([hidden])').evaluateAll(items => items.map(item => item.dataset.state));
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
      // 생성 범위가 '문제 생성'이면 다섯 번째 줄이 보이고, 문제 생성 중에는 그 줄이 진행 중이다.
      await render({...base, state: 'running', make_questions: 1, jobs: [job({state: 'completed', workflow_state: 'processing', workflow_phase: 'question_generation', progress: 1}), {...base.jobs[1], state: 'queued'}]});
      expect(await stageStates()).toEqual(['done', 'done', 'done', 'done', 'active']);
      // 처리 현황은 영상 목록에서 고른 영상 기준이다(2026-11-02). 다른 영상을 처리 중이어도 고른 완료 영상은 완료로 보인다.
      const pick = (b, id) => page.evaluate(([b, id]) => {
        state.batch = b;
        state.selected = id;
        ProgressStatus.connection(true);
        renderProgress();
      }, [b, id]);
      const mixed = {...base, state: 'running', jobs: [
        job({state: 'processing', workflow_state: 'processing', processing_phase: 'transcription', progress: .2, started: t0}),
        {...base.jobs[1], state: 'completed', workflow_state: 'completed', workflow_phase: 'completed', progress: 1}]};
      await pick(mixed, base.jobs[1].id);
      expect(await stageStates()).toEqual(['done', 'done', 'done', 'done']);
      await expect(page.locator('#elapsed')).toHaveText('다른 영상 처리 중');
      await expect(page.locator('#workflow-stages [data-pulsing=true]')).toHaveCount(0);
      await pick(mixed, mixed.jobs[0].id);
      expect(await stageStates()).toEqual(['done', 'active', 'waiting', 'waiting']);
      await expect(page.locator('#elapsed')).toHaveText(/^경과 /);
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
      // 고른 영상 기준(2026-11-02): 인식이 진행된(progress 1) 멈춘 영상은 음성 추출 완료, 나머지는 대기이고 진행 중은 없다.
      expect(await stageStates()).toEqual(['done', 'waiting', 'waiting', 'waiting']);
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
      await expect(page.locator('#review-wave-status')).toHaveText('자막 생성 20% · 파형을 표시할 수 없습니다');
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
          const item = list.firstElementChild.cloneNode(true);   // 마지막 줄(문제 생성)은 숨겨져 있을 수 있다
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
      await page.locator('#overview-toggle').click();
      await page.locator('#analysis-generate').click();
      await page.evaluate(() => {
        AnalysisUI.sync();
      });
      expect(await page.evaluate(() => document.querySelector('#analysis-generate').disabled)).toBe(true);
      await page.locator('#next').click();
      await page.waitForFunction(() => state.selected === 'review-b' && !state.loading);
      holds.analysis();
      await page.waitForTimeout(200);
      // 요약 동작: 같은 보호(영상을 바꾸면 패널이 닫히므로 다시 연다).
      await page.locator('#overview-toggle').click();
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
      await expect(page.locator('#review-wave-status')).toHaveText('자막 생성 90%');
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
