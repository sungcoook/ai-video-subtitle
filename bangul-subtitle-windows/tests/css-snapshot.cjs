'use strict';
// css-snapshot.cjs - CSS 정리 전후의 계산값(getComputedStyle 전체 속성)과 위치·크기를 떠서 비교하는 수동 도구(Playwright 프로젝트 아님).
//   node css-snapshot.cjs save before | save after | diff before after   (차이가 없으면 `0 differences`, 있으면 종료 코드 1)
//   save 의 셋째 인자(선택)는 시나리오 이름 하나다(예: save try questions). 도구를 고칠 때 그 시나리오만 떠 본다.
// 합성 서버(tests/run_*_browser.py)로 테마 2 × 화면 상태 × 화면 크기 10개를 열고, 모든 요소와 ::before·::after·::backdrop·::placeholder 를 뜬다.
// hover·focus·active 는 CDP CSS.forcePseudoState 로 건다(클릭이 일어나지 않는다). 대상은 보이는 조작 요소를 종류별로 하나씩이다.
// 흔들림 제거: 전환·애니메이션을 끝 값(반복은 0초)으로 보내고, 서버 알림·1초 타이머·알림(toast)을 멈추고, 날짜·경과 시간 글자와 스크롤을 고정하고,
//   파형 요청은 막는다(늦게 그려져 실행마다 달랐다). 저장 파일은 .state/css-snapshot/<이름>.json 이고 요소 기록은 "부모와 다른 속성"만 담는다.
// 보지 못하는 것: 열지 않은 화면 상태, 파형 그림, 스크롤바·::selection 가상 요소, @keyframes 내용, 사용자 정의 속성(--*) 값, 지금 Chrome 이 버리는 선언.
// 왜 따로 있나: design spec 은 정해 둔 몇 값만 본다. CSS 파일을 합치거나 선택자를 정리하는 작업은 화면 어디가 바뀌어도
//   안 되므로, 정리 전후 계산값 전체를 비교하는 이 도구로 "차이 0" 을 확인한다.
// 실행 조건: tests 폴더에서, BANGUL_TEST_PYTHON 에 앱 .venv 의 python 지정, 설치된 Chrome 필요. 시나리오 5개 × 테마 2를
//   동시에 돌리므로 CPU 여유가 있을 때 돌린다(실제 인식·목차·요약이 도는 동안에는 돌리지 않는다).
// 의존: support/server.cjs(합성 서버 시작·종료), 합성 서버 run_review·run_generation·run_history·run_whitebox_chapters_browser.py,
//   화면 전역(app.js 의 state·api·applyBatch·renderProgress·setConnected·toast·toastTimer, QuestionView).
const fs = require('node:fs'); // 저장 파일 쓰기·읽기, generation 시나리오의 폴더 fixture
const path = require('node:path');
const {chromium} = require('playwright'); // 브라우저 실행과 CDP 세션
const {startServer, stopServer} = require('./support/server.cjs');

// 저장 파일 폴더(.state/ 는 Git 에서 제외된다).
const outDir = path.resolve(__dirname, '../.state/css-snapshot');
// 앞의 여섯은 요청된 폭(높이는 max-height 700·760·820px 조건이 걸리게), 뒤의 넷은 다른 분기점(1600·1280·640·360px)용이다.
const VIEWPORTS = [[1440, 900], [1024, 680], [900, 800], [760, 900], [480, 800], [375, 667], [1700, 1000], [1280, 740], [600, 800], [340, 640]];
// 대상마다 차례로 거는 강제 상태 묶음. 마지막 이름(hover·focus-within·active)이 기록의 상태 표시가 된다.
const FORCED_STATES = [['hover'], ['focus', 'focus-visible', 'focus-within'], ['hover', 'active']];
const QUIET_POLLS_AFTER_ACTION = 12; // × 120 ms. 앱의 입력 지연 타이머(350·650 ms)와 그 뒤 응답이 끝나도록 조작 뒤에는 길게 지켜본다
const QUIET_POLLS_AFTER_RESIZE = 3; // × 120 ms. 창 크기만 바꾼 뒤에는 다시 배치만 끝나면 된다

/** (페이지 안) 문서 전체를 뜬다. 기록은 [깊이, 이름, 사각형, 부모와 다른 속성 JSON]이고 가상 요소는 깊이 -1 이다. 강제 상태용 함수를 window 에 남긴다. */
function dumpInPage() {
  // 끝이 있는 애니메이션·전환은 끝 값으로 보내고, 무한 반복(맥박 등)은 0초에 세운다. 끝낸 전환이 다른 전환을 띄울 수 있어 다섯 번 돈다.
  const freezeMotion = () => {
    for (let round = 0; round < 5; round++) {
      for (const animation of document.getAnimations()) {
        if (Number.isFinite(animation.effect.getComputedTiming().endTime)) {
          animation.finish();
        } else {
          animation.pause();
          animation.currentTime = 0;
        }
      }
    }
  };
  freezeMotion();
  for (const element of document.querySelectorAll('*')) {
    element.scrollTop = 0;
  }
  for (const holder of document.querySelectorAll('#elapsed, #workflow-stages')) {
    const walker = document.createTreeWalker(holder, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      walker.currentNode.data = walker.currentNode.data.replace(/[\d.]+/g, '0'); // 자릿수도 실행마다 다르다(9초·12초)
    }
  }
  // 속성 순서는 페이지마다 달라 이름순으로 고정한다. 사용자 정의 속성은 테마마다 목록이 달라 뺀다(쓰는 쪽 계산값으로 본다).
  const props = [...getComputedStyle(document.documentElement)].filter(prop => !prop.startsWith('--')).sort();
  const contentIndex = props.indexOf('content');
  const valuesOf = (element, pseudo) => {
    const style = getComputedStyle(element, pseudo);
    return props.map(prop => style.getPropertyValue(prop));
  };
  // 기록 형식: from(부모 값 또는 강제 전 값)과 다른 속성만 [속성 번호, 값, 속성 번호, 값, ...] JSON 문자열로 담는다.
  const changed = (values, from) => JSON.stringify(values.flatMap((value, index) => from && value === from[index] ? [] : [index, value]));
  // 사각형 x,y,width,height 를 소수 셋째 자리까지(부동소수 끝자리 흔들림 제거).
  const rectOf = element => Object.values(element.getBoundingClientRect().toJSON()).slice(0, 4).map(number => Math.round(number * 1000) / 1000).join(',');
  // 뜰 가상 요소: 모든 요소의 ::before·::after, 열린 dialog 의 ::backdrop, 입력 칸의 ::placeholder.
  const pseudosOf = element => ['::before', '::after', ...(element.matches('dialog[open]') ? ['::backdrop'] : []), ...(element.matches('input, textarea') ? ['::placeholder'] : [])];
  const records = [];
  const base = new Map();
  // 깊이 우선으로 모든 요소를 돌며 [깊이, 이름, 사각형, 부모와 다른 속성]을 남긴다. 이름은 태그·id·클래스·형제 순번이다.
  // base 에는 강제 상태 비교용으로 요소별 전체 값을 보관한다.
  const visit = (element, parentKey, index, parentValues, depth) => {
    // 서버가 만든 임의 id 는 실행마다 달라 이름에 넣지 않는다.
    const id = element.id && !/[0-9a-f]{8}|\d{4}/.test(element.id) ? '#' + element.id : '';
    const name = `${element.localName}${id}${[...element.classList].map(item => '.' + item).join('')}[${index}]`;
    const key = parentKey + '>' + name;
    const values = valuesOf(element);
    const rect = rectOf(element);
    records.push([depth, name, rect, changed(values, parentValues)]);
    const pseudoValues = {};
    for (const pseudo of pseudosOf(element)) {
      pseudoValues[pseudo] = valuesOf(element, pseudo);
      // content 가 none 인 ::before·::after 는 그려지지 않으므로 기록하지 않는다.
      if (!/before|after/.test(pseudo) || pseudoValues[pseudo][contentIndex] !== 'none') {
        records.push([-1, pseudo, '', changed(pseudoValues[pseudo], values)]);
      }
    }
    base.set(element, {key, values, rect, pseudoValues});
    [...element.children].forEach((child, childIndex) => visit(child, key, childIndex, values, depth + 1));
  };
  visit(document.documentElement, '', 0, null, 0);
  // 상태를 걸 대상: 보이는 조작 요소·목록 줄을 종류(태그·클래스·상태 속성)별로 하나씩.
  const kinds = new Map();
  for (const element of document.querySelectorAll('button, a[href], input, select, textarea, summary, label, [tabindex], [role], li, tr, .segment')) {
    const kind = [element.localName, element.type, element.className, element.disabled, ...['aria-pressed', 'aria-expanded', 'aria-checked', 'aria-disabled', 'data-state'].map(attribute => element.getAttribute(attribute))].join('|');
    if (element.getClientRects().length && !kinds.has(kind)) {
      kinds.set(kind, element);
    }
  }
  const targets = [...kinds.values()];
  /** 상태를 강제한 대상과 그 자손에서 강제 전과 달라진 것만 [이름, 사각형, 달라진 속성 JSON]으로 돌려준다. */
  const dumpForced = (targetIndex, label) => {
    getComputedStyle(targets[targetIndex]).getPropertyValue('opacity'); // 스타일을 계산시켜 전환을 띄운 뒤 끝 값으로 보낸다
    freezeMotion();
    const forced = [];
    for (const element of [targets[targetIndex], ...targets[targetIndex].querySelectorAll('*')]) {
      const before = base.get(element);
      const name = `${label}@${base.get(targets[targetIndex]).key} => ${before.key}`;
      const now = changed(valuesOf(element), before.values);
      if (now !== '[]' || rectOf(element) !== before.rect) {
        forced.push([name, rectOf(element), now]);
      }
      for (const [pseudo, pseudoBefore] of Object.entries(before.pseudoValues)) {
        const pseudoNow = changed(valuesOf(element, pseudo), pseudoBefore);
        if (pseudoNow !== '[]') {
          forced.push([name + pseudo, '', pseudoNow]);
        }
      }
    }
    return forced;
  };
  window.__cssSnapshot = {targets, dumpForced};
  return {props, records, targetCount: targets.length};
}

/**
 * (페이지 안) 서버의 지금 상태를 한 번 받아 적용한 뒤, 다 뜰 때까지 app.js 의 applyBatch·renderProgress·setConnected 와 알림 타이머를 멈추고
 * 새 fetch 는 미뤄 둔다(상태 확인 응답이 언제 오느냐에 따라 연결 표시·오류 글자가 달라졌다). 풀 때 미룬 요청을 보낸다.
 */
// keepToast: true 면 지금 떠 있는 알림을 숨기지 않는다(알림 모양을 뜨는 상태용).
async function holdInPage(keepToast) {
  if (state.batch && state.source && state.source.readyState !== EventSource.CLOSED) {
    applyBatch(state.batch.id, await api(`/api/batches/${state.batch.id}`));
  }
  clearTimeout(toastTimer);
  document.querySelector('#toast').hidden = !keepToast;
  setConnected(true);
  const held = {applyBatch, renderProgress, setConnected, fetch: window.fetch};
  const waiting = [];
  window.__cssSnapshotRelease = () => {
    Object.assign(window, held);
    waiting.forEach(send => send());
  };
  window.applyBatch = () => {};
  window.renderProgress = () => {};
  window.setConnected = () => {};
  window.fetch = (...request) => new Promise((resolve, reject) => waiting.push(() => held.fetch(...request).then(resolve, reject)));
}

/** (페이지 안) 화면이 멈췄는지 볼 지문: 요소의 클래스·숨김·사각형. */
function signatureInPage() {
  return [...document.querySelectorAll('body *')].map(element => `${element.getAttribute('class')}|${element.hidden}|${Object.values(element.getBoundingClientRect().toJSON())}`).join(';') + document.fonts.status;
}

/** 지문이 quietPolls 번 연속 같을 때까지 기다린다. 250번(약 30초) 안에 멈추지 않으면 실패로 던진다. */
async function settle(page, quietPolls) {
  await page.waitForFunction(() => !state.busy);
  let previous = '';
  for (let same = 0, polls = 0; same < quietPolls; polls++) {
    if (polls > 250) {
      throw new Error('화면이 멈추지 않습니다: ' + page.url());
    }
    await page.waitForTimeout(120);
    const current = await page.evaluate(signatureInPage);
    same = current === previous ? same + 1 : 0;
    previous = current;
  }
}

/** run_generation_browser.py 의 검사용 단계 넘기기. */
async function step(page, url, mode) {
  const [batchId, token] = await page.evaluate(() => [state.batch.id, state.config.token]);
  await page.request.post(`${url}/api/qa/generation-step?batch_id=${batchId}&mode=${mode}`, {headers: {'X-Workspace-Token': token, Origin: url}});
}

// (페이지 안) 검수 합성 서버의 완료 작업(자막 24개)이 그려졌는지.
const reviewReady = () => state.result?.segments?.length === 24;
// 시나리오마다 합성 서버 하나. shot(이름)을 부를 때마다 모든 화면 크기에서 그 상태를 뜬다. 여는 방법은 기존 spec 을 따랐다.
// 각 항목: script(서버 스크립트), ready(페이지 안에서 준비 판정), prepare(선택, 페이지를 열기 전 context 준비), run(상태를 차례로 만들며 shot).
// 시나리오는 시작한 순서대로 상태를 쌓으므로 shot 순서를 바꾸면 그 뒤 상태가 달라진다.
const SCENARIOS = {
  review: {script: 'run_review_browser.py', ready: reviewReady, async run({page, shot}) {
    const click = selector => page.locator(selector).first().click();
    await page.waitForFunction(() => document.querySelector('#review-video').readyState >= 1);
    await shot('result');
    // [상태 이름, 여는 선택자, 닫는 선택자(없으면 연 채로 다음 상태로)]. 대조 창은 원래 인식 결과 창까지 연 뒤 닫는다.
    for (const [name, open, close] of [['player-collapsed', '#player-toggle', '#player-toggle'], ['download-menu', '#download-toggle', '#download-toggle'], ['batch-menu', '#batch-download-start'],
      ['batch-dialog', '[data-batch-format="srt"]', '#batch-confirm-close'], ['compare-dialog', '#compare'], ['recognition-dialog', '#view-recognition', '#close-recognition']]) {
      await click(open);
      await shot(name);
      if (close) {
        await click(close);
      }
    }
    await click('#close-compare');
    await page.locator('#model-hint').focus();
    await shot('model-help');
    await page.locator('#model-hint').blur();
    await click('#edit');
    await shot('edit');
    const boxes = page.locator('#subtitle-rows .segment textarea');
    await boxes.nth(1).fill('용수땜에 물을 채웁니다.');
    await boxes.nth(3).fill('땜처럼 막고 땜 위로 걷습니다.');
    await boxes.nth(0).focus();
    await shot('edit-dirty-focus');
    await click('#subtitle-rows .segment-menu summary');
    await shot('edit-segment-menu');
    await click('#subtitle-rows .segment-menu summary');
    await boxes.nth(1).press('Control+h');
    await page.locator('#find-text').fill('땜');
    await page.locator('#replace-text').fill('댐');
    await shot('find-replace');
  }},
  generation: {script: 'run_generation_browser.py', ready: () => true, async run({page, shot, dir, url}) {
    // 폴더 업로드용 fixture: 영상 2개와 거절될 메모.txt.
    const folder = path.join(dir, '강의 폴더');
    fs.mkdirSync(folder);
    fs.copyFileSync(path.join(dir, 'review.mp4'), path.join(folder, '첫 영상.mp4'));
    fs.copyFileSync(path.join(dir, 'review.mp4'), path.join(folder, '둘째 영상.mp4'));
    fs.writeFileSync(path.join(folder, '메모.txt'), 'not video');
    // 묶음 상태가 states 중 하나가 되고 요청이 끝날 때까지 기다린다(작업이 없으면 'undefined').
    const batchState = (...states) => page.waitForFunction(wanted => wanted.includes(String(state.batch?.state)) && !state.busy, states);
    await page.locator('#new-batch').click();
    await batchState('undefined');
    await shot('empty');
    await page.evaluate(() => toast('스냅샷 확인용 알림입니다.'));
    await shot('toast', true);
    await page.evaluate(() => toast('스냅샷 확인용 오류 알림입니다.', true));
    await shot('toast-error', true);
    await page.locator('#drop-zone').click();
    await shot('upload-menu');
    await page.keyboard.press('Escape');
    await page.locator('#folder-input').setInputFiles(folder);
    await batchState('draft');
    await page.locator('#upload-rejections summary').click();
    await shot('draft-rejections');
    await page.locator('#start').click();
    await batchState('running');
    await shot('queued');
    await step(page, url, 'claim');
    await shot('processing');
    await page.locator('#generation-control').click();
    await batchState('stop_requested');
    await shot('stop-requested');
    await step(page, url, 'ack');
    await shot('stopped');
    await page.locator('#new-batch').click();
    await batchState('undefined');
    await page.locator('#files-input').setInputFiles(path.join(dir, 'review.mp4'));
    await batchState('draft');
    await page.locator('#start').click();
    await batchState('running');
    await step(page, url, 'claim');
    await step(page, url, 'fail');
    await shot('failed');
  }},
  history: {script: 'run_history_browser.py', ready: reviewReady, async prepare({url, context}) {
    const config = await (await fetch(url + '/api/config')).json();
    const ids = await (await fetch(url + '/api/qa/history-seed', {method: 'POST', headers: {'X-Workspace-Token': config.token}})).json();
    await context.addInitScript(id => localStorage.setItem('subtitle-batch', id), ids.current);
  }, async run({page, shot}) {
    await page.locator('#batch-select').selectOption('__manage_history__');
    await page.waitForFunction(() => document.querySelectorAll('#history-list .history-row').length === 4);
    await shot('history');
    await page.locator('#history-select-all').click();
    await shot('history-selected');
    await page.locator('[data-history-view=trash]').click();
    await shot('history-trash');
  }},
  // 합성 서버에는 문제가 없어 내려받기 응답을 가짜로 주고, 문제 생성 범위를 화면 상태에만 켠다(whitebox-frontend 의 문제 패널 검사와 같은 방식).
  questions: {script: 'run_review_browser.py', ready: reviewReady, async prepare({context}) {
    const item = (level, extra) => ({question_script: '작업을 시작하기 전에는 반드시 장비의 전원과 안전장치를 점검합니다. '.repeat(level === '상' ? 8 : 1), audio_start_time: '00:00:05.000', audio_end_time: '00:01:09.000',
      question: `${level} 질문입니다`, answer_1: '가', answer_2: '나', answer_3: '다', answer: [2], fib_info: String(level === '중'), question_level: level, ...extra});
    const questions = [item('상'), item('중'), item('하', {verification: 'review', verification_reasons: ['multiple_answers']})];
    await context.route('**/analysis/download?format=km101', route => route.fulfill({json: {local: [{timeline_text: [{timeline_start: '00:00:00', timeline_end: '00:01:00', timeline_title: '장비 점검', question_answer: questions}]}]}}));
  }, async run({page, shot}) {
    await page.evaluate(() => {
      state.source.close();
      state.batch.make_questions = 1;
      QuestionView.sync();
      renderProgress(); // 1초 타이머를 기다리지 않고 문제 생성 단계 줄을 바로 그린다(언제 그려졌느냐에 따라 높이가 달랐다)
    });
    await page.locator('#question-toggle').click();
    await shot('questions');
    await page.locator('.question-evidence-more').first().click();
    await shot('questions-expanded');
  }},
  chapters: {script: 'run_whitebox_chapters_browser.py', ready: () => document.querySelectorAll('#chapter-list button').length === 2, async run({page, shot}) {
    if (await page.locator('#overview-toggle').getAttribute('aria-expanded') !== 'true') {
      await page.locator('#overview-toggle').click();
    }
    // 전체 요약 상태는 2.5초 간격으로 확인해 늦게 바뀐다.
    await page.waitForFunction(() => document.querySelector('#whole-summary-status').textContent.includes('준비됐습니다'));
    await shot('overview');
    await page.locator('#table-toggle').click();
    await shot('table');
    await page.locator('#json-toggle').click();
    await shot('json');
    await page.locator('#json-toggle').click();
    await page.locator('#overview-toggle').click();
    await page.locator('#edit').click();
    await shot('overview-edit');
  }}
};

/** 대상마다 hover → focus → active 를 강제하고 달라진 값을 모은다. 한 CDP 세션의 명령은 보낸 순서대로 처리되므로 기다리지 않고 한꺼번에 보낸다. */
// 입력: cdp - 이 페이지의 CDP 세션, targetCount - dumpInPage 가 고른 대상 수. 출력: dumpForced 기록을 모두 이은 배열.
async function forcedRecords(cdp, targetCount) {
  await cdp.send('DOM.getDocument', {depth: 0});
  const results = [];
  const sent = [];
  for (let index = 0; index < targetCount; index++) {
    const {result} = await cdp.send('Runtime.evaluate', {expression: `window.__cssSnapshot.targets[${index}]`});
    const {nodeId} = await cdp.send('DOM.requestNode', {objectId: result.objectId});
    FORCED_STATES.forEach((forcedPseudoClasses, stateIndex) => {
      sent.push(cdp.send('CSS.forcePseudoState', {nodeId, forcedPseudoClasses}));
      sent.push(cdp.send('Runtime.evaluate', {expression: `window.__cssSnapshot.dumpForced(${index}, '${forcedPseudoClasses.at(-1)}')`, returnByValue: true}).then(response => {
        if (response.exceptionDetails) {
          throw new Error('뜨는 도중 화면이 다시 그려졌습니다: ' + response.exceptionDetails.exception.description);
        }
        results[index * FORCED_STATES.length + stateIndex] = response.result.value;
      }));
    });
    sent.push(cdp.send('CSS.forcePseudoState', {nodeId, forcedPseudoClasses: []}));
  }
  await Promise.all(sent);
  return results.flat();
}

/** 테마 2 × 시나리오를 동시에 돌려(서버·브라우저 문맥은 따로) 상태마다 뜨고 .state/css-snapshot/<name>.json 에 쓴다. 서버 작업 폴더는 끝날 때 지운다. */
async function save(name, only) {
  fs.mkdirSync(outDir, {recursive: true});
  // 같은 '달라진 속성 JSON' 이 아주 많이 되풀이되므로 문자열 표(styles)에 한 번만 넣고 기록에는 번호만 남긴다.
  const styles = new Map();
  const intern = records => records.map(record => [...record.slice(0, -1), styles.get(record.at(-1)) ?? styles.set(record.at(-1), styles.size).size - 1]);
  const dumps = {};
  let props;
  const browser = await chromium.launch({channel: 'chrome', headless: true});
  // 테마 하나 × 시나리오 하나: 서버를 띄우고 새 context 에서 시나리오를 돌린다. 서버 시작 확인을 길게(900번 ≈ 90초) 잡는 것은
  // 열 개를 동시에 띄워 시작이 느려지기 때문이다.
  const runScenario = async (theme, scenarioName, scenario) => {
    let server;
    try {
      server = await startServer({script: scenario.script, polls: 900});
      const context = await browser.newContext({viewport: {width: 1440, height: 900}, reducedMotion: 'reduce'});
      await context.addInitScript(themeName => {
        localStorage.setItem('bangul-ui-theme', themeName);
        Date.prototype.toLocaleString = () => '11. 1. 12:00'; // 작업 기록의 등록 시각 글자를 고정한다
      }, theme);
      // 용어 검토는 빈 결과로 고정하고(기존 spec 과 같다), 파형 요청은 막는다.
      await context.route('**/api/videos/*/review', route => route.fulfill({json: {dictionary_version: 'qa', items: route.request().postDataJSON().segments.map(segment => ({...segment, issues: []}))}}));
      await context.route('**/api/videos/*/waveform', route => route.abort());
      await scenario.prepare?.({url: server.url, context});
      const page = await context.newPage();
      page.setDefaultTimeout(60000);
      page.on('dialog', dialog => dialog.accept()); // 확인 창은 모두 수락해 시나리오가 멈추지 않게 한다
      await page.goto(server.url);
      await page.waitForFunction(() => state.config && !state.busy);
      await page.waitForFunction(scenario.ready);
      const cdp = await context.newCDPSession(page);
      await cdp.send('DOM.enable');
      await cdp.send('CSS.enable');
      const shot = async (label, keepToast = false) => {
        // 조작이 부른 늦은 요청(입력 뒤 용어 검토 등)이 끝난 뒤에 멈춘다. 먼저 멈추면 그 요청이 미뤄졌는지가 실행마다 달라진다.
        await settle(page, QUIET_POLLS_AFTER_ACTION);
        await page.evaluate(holdInPage, keepToast);
        for (const [width, height] of VIEWPORTS) {
          await page.setViewportSize({width, height});
          await settle(page, QUIET_POLLS_AFTER_RESIZE);
          const dump = await page.evaluate(dumpInPage);
          props = dump.props;
          dumps[`${theme}/${scenarioName}/${label}/${width}x${height}`] = [intern(dump.records), intern(await forcedRecords(cdp, dump.targetCount))];
        }
        await page.setViewportSize({width: 1440, height: 900});
        await page.evaluate(() => window.__cssSnapshotRelease());
        process.stdout.write(`\r${Object.keys(dumps).length} states`);
      };
      await scenario.run({page, shot, dir: server.dir, url: server.url});
    } catch (error) {
      error.message = `${theme}/${scenarioName}: ${error.message}`;
      throw error;
    } finally {
      await stopServer(server);
    }
  };
  // only 가 있으면 그 시나리오만. 하나가 실패해도 나머지가 끝날 때까지 기다린 뒤 첫 실패를 던진다(서버 정리를 위해).
  const jobs = ['light', 'dark'].flatMap(theme => Object.entries(SCENARIOS).filter(([scenarioName]) => !only || only === scenarioName).map(([scenarioName, scenario]) => runScenario(theme, scenarioName, scenario)));
  const failed = (await Promise.allSettled(jobs)).find(result => result.status === 'rejected');
  await browser.close();
  if (failed) {
    throw failed.reason;
  }
  // 문자열 하나로 만들면 너무 커서 조각으로 쓴다. 시나리오가 끝나는 순서는 실행마다 달라 이름순으로 쓴다.
  const out = fs.openSync(path.join(outDir, name + '.json'), 'w');
  fs.writeSync(out, JSON.stringify({props, styles: [...styles.keys()]}).slice(0, -1) + ',"dumps":{');
  Object.keys(dumps).sort().forEach((key, index) => fs.writeSync(out, `${index ? ',' : ''}\n${JSON.stringify(key)}:${JSON.stringify(dumps[key])}`));
  fs.writeSync(out, '}}\n');
  fs.closeSync(out);
  const count = pick => Object.values(dumps).reduce((sum, dump) => sum + dump[pick].length, 0);
  console.log(`\nsaved ${name}: ${Object.keys(dumps).length} states, ${count(0)} element records, ${count(1)} forced-state records, ${props.length} properties`);
}

/** 기록을 Map(경로 → {rect, values})으로 푼다. 요소 기록(깊이가 숫자)은 부모 값 위에 덮어 전체 값을 되살린다. */
function expand(records, styles) {
  const full = new Map();
  const stack = [];
  for (const record of records) {
    // 요소 기록은 4칸(깊이 있음), 강제 상태 기록은 3칸(깊이 없음, 이름이 이미 전체 경로이고 값은 강제 전 값과의 차이만).
    const [depth, name, rect] = record.length === 4 ? record : [null, ...record];
    if (depth !== null && depth >= 0) {
      stack.length = depth;
    }
    const parent = depth === null ? null : stack.at(-1);
    const entry = {key: depth === null ? name : (parent?.key ?? '') + (depth < 0 ? '' : '>') + name, rect, values: parent ? parent.values.slice() : []};
    const changed = JSON.parse(styles[record.at(-1)]);
    for (let index = 0; index < changed.length; index += 2) {
      entry.values[changed[index]] = changed[index + 1];
    }
    if (depth !== null && depth >= 0) {
      stack.push(entry);
    }
    full.set(entry.key, entry);
  }
  return full;
}

/** 두 저장 파일을 비교해 차이(화면·요소·속성·값)를 출력하고 차이 수를 돌려준다. */
function diff(leftName, rightName) {
  const [left, right] = [leftName, rightName].map(name => JSON.parse(fs.readFileSync(path.join(outDir, name + '.json'), 'utf8')));
  const props = [...new Set([...left.props, ...right.props])];
  const [leftAt, rightAt] = [left, right].map(data => new Map(data.props.map((prop, index) => [prop, index])));
  let count = 0;
  const report = line => {
    if (++count <= 300) {
      console.log(line);
    }
  };
  for (const state of new Set([...Object.keys(left.dumps), ...Object.keys(right.dumps)])) {
    for (const part of [0, 1]) {
      const [before, after] = [left, right].map(data => expand(data.dumps[state]?.[part] ?? [], data.styles));
      // 한쪽에만 있는 요소는 '없음'으로, 둘 다 있으면 사각형(index -1)과 속성마다 값을 비교한다. 출력은 앞 300건만.
      // 속성은 이름으로 맞춘다(Chrome 판이 달라 한쪽에만 있는 속성도 차이로 보고한다).
      for (const key of new Set([...before.keys(), ...after.keys()])) {
        const [a, b] = [before.get(key), after.get(key)];
        if (!a || !b) {
          report(`${state}\n  ${key}\n    ${a ? rightName : leftName} 에 없음`);
          continue;
        }
        for (const prop of ['rect', ...props]) {
          const [from, to] = prop === 'rect' ? [a.rect, b.rect] : [a.values[leftAt.get(prop)], b.values[rightAt.get(prop)]];
          if (from !== to) {
            report(`${state}\n  ${key}\n    ${prop}: ${from} -> ${to}`);
          }
        }
      }
    }
  }
  console.log(`${count} differences`);
  return count;
}

// 명령 줄: save <이름> [시나리오] | diff <이름1> <이름2>. 종료 코드: 0 차이 없음, 1 차이 있음·저장 실패, 2 사용법 오류.
const [command, first, second] = process.argv.slice(2);
if (command === 'save' && first) {
  save(first, second).catch(error => {
    console.error(error);
    process.exit(1);
  });
} else if (command === 'diff' && second) {
  process.exit(diff(first, second) ? 1 : 0);
} else {
  console.error('사용법: node css-snapshot.cjs save <이름> | diff <이름1> <이름2>');
  process.exit(2);
}
