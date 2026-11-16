'use strict';
// integration_real.cjs - 실제 서버 진입점(run_windows.py --serve)과 실제 Whisper·Harrier·Qwen으로 하는 수동 통합 테스트.
//
// 자동 테스트(`playwright test`)가 부르지 않는다. 사람이 직접 실행하며 영상 길이에 따라 수십 분 걸린다.
// 실행(tests 폴더, 영상은 2분 이상 11분 이내를 자르므로 11분 넘는 원본 권장):
//   BANGUL_TEST_PYTHON=../.venv/Scripts/python.exe node integration_real.cjs <원본 영상> <저장소 밖 작업 폴더>
//
// 격리: SUBTITLE_WORKSPACE_ROOT를 작업 폴더로 두고 빈 포트를 쓴다. 사용자 workspace·DB·서버는 건드리지 않는다.
//   원본 영상은 읽기만 하고, 잘라 낸 조각과 결과는 작업 폴더에 남는다(사용자 데이터이므로 저장소 안에 두지 않는다).
// 시나리오:
//   1. 전체 처리: 업로드 → 자막 → 목차 → 요약, 단계 순서, 파형 저장, 보기 칩, 파일 이름·형식, 자막 수정 저장
//   2. 자막만 생성: 2단계, llama-server 미실행, 칩 꺼짐, 409, 요청 행 0개
//   3. 영상 2개 묶음: 일시중지 → 서버 재시작 → 이어서 완료, 일괄 ZIP
//   4. 구간 다시 인식: 실제 Whisper로 후보 생성, 자막은 저장 전까지 그대로
//   5. Small·Medium 모델: 선택한 모델로 실제 인식
//   6. 파형 미리 만들기: 저장본을 지우고 화면 없이 재시작해 서버 혼자 다시 만드는지, 재시작 뒤 표시 시간
//   7. 작업 중단: 처리 중 멈춘 뒤 초기화, 파일 정리
// 결과: 표준 출력 PASS/FAIL 줄과 <작업 폴더>/report.json. 실패가 하나라도 있으면 종료 코드 1.
// 주의: 도는 동안 노트북 덮개를 닫거나 대기 모드에 들어가면 시간 초과로 실패한다. 다른 작업을 처리 중일 때도 돌리지 않는다.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const cp = require('node:child_process');
const net = require('node:net');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const app = path.resolve(__dirname, '..');
const python = process.env.BANGUL_TEST_PYTHON || 'python';
const [source, workArg] = process.argv.slice(2);
if (!source || !workArg) {
  console.error('사용법: node integration_real.cjs <원본 영상> <저장소 밖 작업 폴더>');
  process.exit(2);
}
const work = path.resolve(workArg);
if (work === app || work.startsWith(path.resolve(app, '..') + path.sep)) {
  console.error('작업 폴더는 저장소 밖이어야 합니다(영상·결과가 Git에 들어가지 않게).');
  process.exit(2);
}
const root = path.join(work, 'workspace');
const clips = path.join(work, 'clips');
const LONG_WAIT = 60 * 60 * 1000; // 실제 모델 처리를 기다리는 최대 시간
const results = [];
const timings = {};
const pageErrors = [];
let server = null;

function check(name, ok, detail = '') {
  results.push({ name, ok: Boolean(ok), detail: String(detail).slice(0, 300) });
  console.log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail !== '' ? ` | ${String(detail).slice(0, 160)}` : ''}`);
}
const sleep = ms => new Promise(done => setTimeout(done, ms));

/** 원본에서 재인코딩 없이 조각을 잘라 낸다(PyAV 패킷 복사). 시작 시각을 0으로 옮긴다. */
function cut(output, start, end) {
  const code = `
import sys, av
source, output, start, end = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
with av.open(source) as src, av.open(output, 'w') as out:
    streams = [s for s in (src.streams.video[:1] + src.streams.audio[:1])]
    mapped = {s.index: out.add_stream_from_template(s) for s in streams}
    src.seek(int(start * av.time_base), backward=True)
    first = {}
    for packet in src.demux(streams):
        if packet.dts is None:
            continue
        seconds = float(packet.pts * packet.time_base) if packet.pts is not None else start
        if seconds >= end:
            continue
        offset = first.setdefault(packet.stream.index, packet.dts)
        packet.dts -= offset
        if packet.pts is not None:
            packet.pts -= offset
        packet.stream = mapped[packet.stream.index]
        out.mux(packet)
`;
  fs.mkdirSync(path.dirname(output), { recursive: true });
  cp.execFileSync(python, ['-c', code, source, output, String(start), String(end)], { stdio: ['ignore', 'ignore', 'inherit'] });
}

/** 작업 폴더의 DB를 읽기 전용으로 조회한다. */
function sql(query, ...params) {
  const code = `
import json, sqlite3, sys
db = sqlite3.connect(f'file:{sys.argv[1]}?mode=ro', uri=True)
print(json.dumps(db.execute(sys.argv[2], sys.argv[3:]).fetchall()))
`;
  return JSON.parse(cp.execFileSync(python, ['-c', code, path.join(root, 'data/workspace.sqlite3'), query, ...params], { encoding: 'utf8' }));
}

/** 이 PC에 떠 있는 llama-server 개수. */
function llamaCount() {
  if (process.platform !== 'win32') {
    const found = cp.spawnSync('pgrep', ['-c', 'llama-server'], { encoding: 'utf8' });
    return Number(found.stdout.trim()) || 0;
  }
  const out = cp.execFileSync('tasklist', ['/FI', 'IMAGENAME eq llama-server.exe', '/FO', 'CSV', '/NH'], { encoding: 'utf8' });
  return out.split('\n').filter(line => line.includes('llama-server')).length;
}

function freePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const { port } = probe.address();
      probe.close(() => resolve(port));
    });
  });
}

/** 실제 서버 진입점을 격리 폴더로 띄우고 /api/config 응답을 기다린다. */
async function startServer() {
  const port = await freePort();
  const log = fs.openSync(path.join(work, 'server.log'), 'a');
  const env = {
    ...process.env, SUBTITLE_WORKSPACE_ROOT: root, HF_HUB_OFFLINE: '1', TRANSFORMERS_OFFLINE: '1',
    HF_HUB_DISABLE_TELEMETRY: '1', PYTHONUTF8: '1', PYTHONIOENCODING: 'utf-8'
  };
  const proc = cp.spawn(python, ['-B', 'run_windows.py', '--serve', String(port)], { cwd: app, env, windowsHide: true, stdio: ['ignore', log, log] });
  const url = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 1200 && proc.exitCode === null; i++) {
    try {
      const response = await fetch(`${url}/api/config`);
      if (response.ok) return { proc, url, token: (await response.json()).token };
    } catch {}
    await sleep(100);
  }
  throw new Error('서버가 시작되지 않았습니다. server.log를 확인하세요.');
}

/** 화면의 서버 종료와 같은 API로 정상 종료한다. */
async function stopServer() {
  if (!server) return;
  const { proc, url, token } = server;
  server = null;
  await fetch(`${url}/api/server/shutdown`, { method: 'POST', headers: { 'X-Workspace-Token': token, Origin: url } }).catch(() => {});
  for (let i = 0; i < 300 && proc.exitCode === null; i++) await sleep(100);
  if (proc.exitCode === null) {
    check('서버가 30초 안에 정상 종료', false);
    proc.kill();
  }
}

const post = (url, token, target, body) => fetch(url + target, {
  method: 'POST',
  headers: { 'X-Workspace-Token': token, Origin: url, 'Content-Type': 'application/json' },
  body: body ? JSON.stringify(body) : undefined
});

/** 처리 현황에서 진행 중인 단계 번호를 모아, 단계가 뒤로 가지 않았는지 볼 수 있게 한다. */
function watchStages(page) {
  const seen = [];
  let on = true;
  const loop = (async () => {
    while (on) {
      const index = await page.evaluate(() => [...document.querySelectorAll('#workflow-stages li')].findIndex(li => li.dataset.state === 'active')).catch(() => -1);
      if (index >= 0 && seen[seen.length - 1] !== index) seen.push(index);
      await sleep(250);
    }
  })();
  return async () => {
    on = false;
    await loop;
    return seen;
  };
}

async function openPage(context, url) {
  const page = await context.newPage();
  page.setDefaultTimeout(30000);
  page.on('pageerror', error => pageErrors.push(String(error)));
  page.on('dialog', dialog => dialog.accept());
  await page.goto(url);
  await page.waitForFunction(() => state.config && !state.busy);
  return page;
}

async function freshBatch(page, input, value) {
  await page.locator('#new-batch').click();
  await page.waitForFunction(() => !state.batch && !state.busy);
  await page.locator(input).setInputFiles(value);
  await page.waitForFunction(() => state.batch?.state === 'draft' && !state.busy, null, { timeout: 300000 });
}

async function download(url, id, format, route = 'download') {
  const response = await fetch(`${url}/api/videos/${id}/${route}?format=${format}`);
  const disposition = decodeURIComponent(response.headers.get('content-disposition') || '');
  return { status: response.status, disposition, body: response.ok ? Buffer.from(await response.arrayBuffer()) : null };
}

/** 시나리오 1: 실제 모델 전체 처리. */
async function fullPipeline(context) {
  const page = await openPage(context, server.url);
  const config = await page.evaluate(() => state.config);
  check('음성 인식 모델 Large 준비됨', config.models.find(model => model.id === 'turbo' || model.name === 'turbo')?.available !== false);
  await freshBatch(page, '#files-input', path.join(clips, 'full.mp4'));
  check('등록 직후 기본 생성 범위가 문제 생성까지(처리 현황 5단계)', await page.locator('#workflow-stages li:visible').count() === 5);
  // 이 시나리오는 요약까지의 전체 처리를 잰다(문제 생성은 따로 검증). 기본값 대신 '내용 요약'을 고른다.
  await page.locator('.stage-slider-labels li', { hasText: '내용 요약' }).click();
  check('생성 범위 3단계(내용 요약)로 처리 현황 4단계', await page.locator('#workflow-stages li:visible').count() === 4);
  const stopWatching = watchStages(page);
  const began = Date.now();
  await page.locator('#start').click();
  await page.waitForFunction(() => {
    const job = state.batch?.jobs[0];
    if (job?.state === 'failed') throw new Error(job.error);   // 실패한 영상을 한 시간 기다리지 않는다
    return job?.state === 'completed' && job.workflow_state === 'completed' && state.result?.job.state === 'completed' && !state.busy;
  }, null, { timeout: LONG_WAIT, polling: 2000 });
  timings.full_pipeline_seconds = (Date.now() - began) / 1000;
  const stages = await stopWatching();
  check('진행 단계가 거꾸로 가지 않음', stages.every((value, i) => !i || value > stages[i - 1]), stages.join('>'));
  check('목차·요약 단계를 실제로 지남', stages.includes(1) && (stages.includes(2) || stages.includes(3)), stages.join('>'));
  const job = await page.evaluate(() => state.batch.jobs[0]);
  const segments = await page.evaluate(() => state.result.segments);
  check('한국어 자막 생성', segments.length > 0 && segments.some(item => /[가-힣]/.test(item.saved_text)), `${segments.length}줄`);
  check('자막 시각이 순서대로', segments.every((item, i) => item.end > item.start && (!i || item.start >= segments[i - 1].start)));
  check('단계별 소요 시간 기록', ['audio', 'subtitle', 'chapter', 'titles', 'summary'].every(key => job.stage_times?.[key]), Object.keys(job.stage_times || {}).join(','));
  await page.waitForFunction(() => document.querySelector('#review-waveform')?.dataset.ready === 'true', null, { timeout: 120000 });
  check('파형 표시', true);
  check('파형 저장본 생성', fs.existsSync(path.join(root, 'data/checkpoints', job.id, `waveform-${sql('SELECT digest FROM jobs WHERE id=?', job.id)[0][0]}.npy`)));
  await page.locator('#overview-toggle').click();
  await page.locator('#overview').waitFor({ state: 'visible' });
  const analysis = await (await fetch(`${server.url}/api/videos/${job.id}/analysis`)).json();
  check('목차 생성', analysis.available && analysis.result?.chapters?.length > 0, `${analysis.result?.chapters?.length}개`);
  const summary = await (await fetch(`${server.url}/api/videos/${job.id}/summary`)).json();
  check('전체 요약 생성', summary.available && JSON.stringify(summary.result?.summary || '').length > 2);
  await page.locator('#json-toggle').click();
  await page.waitForFunction(() => document.querySelector('#json-code')?.textContent.length > 2, null, { timeout: 60000 });
  check('JSON 보기가 올바른 JSON', Boolean(JSON.parse(await page.locator('#json-code').textContent())));
  await page.locator('#table-toggle').click();
  await page.locator('#result-table-scroll tbody tr').first().waitFor({ state: 'attached', timeout: 60000 });
  check('CSV 표에 전체 행과 목차 행', await page.locator('#result-table-scroll tbody tr').count() >= 2);
  await page.locator('#table-toggle').click();
  const formats = { txt: body => /[가-힣]/.test(body), srt: body => /\d\d:\d\d:\d\d,\d{3} --> /.test(body), vtt: body => body.replace(/^\ufeff/, '').startsWith('WEBVTT'), smi: body => /<SAMI>/i.test(body) };
  for (const [format, valid] of Object.entries(formats)) {
    const file = await download(server.url, job.id, format);
    check(`${format.toUpperCase()} 다운로드 내용`, file.status === 200 && valid(file.body.toString('utf8')));
    check(`${format.toUpperCase()} 파일 이름 _ko`, file.disposition.includes(`full_ko.${format}`), file.disposition);
  }
  for (const format of ['txt', 'km101', 'csv', 'zip']) {
    const file = await download(server.url, job.id, format, 'analysis/download');
    check(`목차 ${format} 다운로드`, file.status === 200 && file.body.length > 0, file.status);
  }
  // 자막 한 줄을 고쳐 저장하면 다운로드와 새로고침에 남고, 목차는 그대로 쓸 수 있다.
  const marker = '통합시험수정표지';
  const saved = await page.evaluate(({ marker }) => api(`/api/videos/${state.result.job.id}/subtitles`, {
    method: 'PUT',
    body: JSON.stringify({ revision: state.result.job.revision, changes: [{ id: state.result.segments[0].id, text: marker }] })
  }).then(() => true, error => error.message), { marker });
  check('자막 수정 저장', saved === true, saved);
  check('수정이 다운로드에 반영', (await download(server.url, job.id, 'txt')).body.toString('utf8').includes(marker));
  await page.reload();
  await page.waitForFunction(() => state.result?.segments?.length && !state.busy);
  check('수정이 새로고침 뒤에도 유지', await page.evaluate(marker => state.result.segments[0].saved_text === marker, marker));
  await page.close();
}

/** 시나리오 2: 자막만 생성. */
async function subtitlesOnly(context) {
  const page = await openPage(context, server.url);
  const before = llamaCount();
  await freshBatch(page, '#files-input', path.join(clips, 'only.mp4'));
  await page.locator('.stage-slider-labels li', { hasText: '자막 생성' }).click();
  check('생성 범위 1단계(자막 생성)', await page.locator('#output-stage').getAttribute('aria-valuenow') === '1');
  const began = Date.now();
  await page.locator('#start').click();
  let extraLlama = 0;
  while (true) {
    const done = await page.evaluate(() => state.batch?.state === 'failed' || (state.batch?.state === 'completed' && state.result?.job.state === 'completed' && !state.busy));
    extraLlama = Math.max(extraLlama, llamaCount() - before);
    if (done || Date.now() - began > LONG_WAIT) break;
    await sleep(2000);
  }
  timings.subtitles_only_seconds = (Date.now() - began) / 1000;
  const batch = await page.evaluate(() => state.batch);
  const job = batch.jobs[0];
  check('묶음 완료·영상 완료', batch.state === 'completed' && batch.workflow_completed === 1 && job.workflow_state === 'completed', `${batch.state} ${batch.workflow_completed}`);
  check('llama-server를 띄우지 않음', extraLlama <= 0, extraLlama);
  check('처리 현황 2단계', await page.locator('#workflow-stages li:visible').count() === 2);
  for (const chip of ['#overview-toggle', '#table-toggle', '#json-toggle']) check(`${chip} 꺼짐`, await page.locator(chip).isDisabled());
  await page.locator('#download-toggle').click();
  for (const id of ['txt', 'srt', 'vtt', 'smi']) check(`메뉴 ${id} 켜짐`, await page.locator(`#download-${id}`).isEnabled());
  for (const id of ['txt', 'km101', 'csv', 'zip']) check(`메뉴 목차 ${id} 꺼짐`, await page.locator(`#download-analysis-${id}`).isDisabled());
  await page.locator('#download-toggle').click();
  const srt = await download(server.url, job.id, 'srt');
  check('SRT 다운로드', srt.status === 200 && srt.disposition.includes('only_ko.srt'), srt.disposition);
  check('목차 CSV 없음', (await download(server.url, job.id, 'csv', 'analysis/download')).status !== 200);
  for (const route of ['analysis', 'summary']) check(`POST ${route} 409`, (await post(server.url, server.token, `/api/videos/${job.id}/${route}`)).status === 409);
  for (const table of ['analysis_requests', 'summary_runs']) check(`${table} 행 0개`, sql(`SELECT COUNT(*) FROM ${table} WHERE job_id=?`, job.id)[0][0] === 0);
  await page.close();
  return job;
}

/** 시나리오 3: 영상 2개, 일시중지 → 서버 재시작 → 이어서 완료 → 일괄 ZIP. */
async function pauseRestart(context) {
  let page = await openPage(context, server.url);
  await freshBatch(page, '#folder-input', path.join(clips, 'folder'));
  check('폴더에서 영상 2개 등록', await page.evaluate(() => state.batch.jobs.length) === 2);
  await page.locator('.stage-slider-labels li', { hasText: '자막 생성' }).click();
  await page.locator('#start').click();
  await page.waitForFunction(() => state.batch?.jobs.some(job => job.state === 'processing' && job.progress > 0), null, { timeout: LONG_WAIT, polling: 500 });
  await page.getByRole('button', { name: '일시중지' }).click();
  await page.waitForFunction(() => state.batch?.state === 'stopped', null, { timeout: 300000, polling: 500 });
  check('일시중지 완료', true);
  await page.close();
  await stopServer();
  server = await startServer();
  check('서버 재시작', true);
  page = await openPage(context, server.url);
  const batches = await (await fetch(`${server.url}/api/batches`)).json();
  const stopped = batches.find(item => item.state === 'stopped');
  check('재시작 뒤 멈춘 묶음이 남음', Boolean(stopped));
  await page.evaluate(id => openBatch(id), stopped.id);
  await page.waitForFunction(() => state.batch?.state === 'stopped' && !state.busy);
  check('생성 범위가 저장값으로 복원', await page.locator('#output-stage').getAttribute('aria-valuenow') === '1');
  await page.locator('#start').click();
  await page.waitForFunction(() => ['completed', 'failed'].includes(state.batch?.state) && !state.busy, null, { timeout: LONG_WAIT, polling: 2000 });
  const batch = await page.evaluate(() => state.batch);
  check('이어서 2개 모두 완료', batch.workflow_completed === 2, batch.workflow_completed);
  for (const job of batch.jobs) {
    const data = await (await fetch(`${server.url}/api/videos/${job.id}/subtitles`)).json();
    const items = data.segments || [];
    check(`${job.name} 자막이 겹치지 않음`, items.length > 0 && items.every((item, i) => !i || item.start >= items[i - 1].start), `${items.length}줄`);
  }
  await page.locator('#batch-download-start').click();
  await page.locator('[data-batch-format=srt]').click();
  await page.locator('#batch-confirm-submit').click();
  const [zip] = await Promise.all([
    page.waitForEvent('download', { timeout: 300000 }),
    page.locator('#batch-download-file').click({ timeout: 300000 })
  ]);
  const zipPath = path.join(work, 'batch.zip');
  await zip.saveAs(zipPath);
  check('일괄 ZIP 다운로드', fs.statSync(zipPath).size > 0, zip.suggestedFilename());
  await page.close();
  return batch;
}

/** 시나리오 4: 완료된 영상의 한 구간을 실제 Whisper로 다시 인식한다. 후보만 만들고 자막은 바꾸지 않는다. */
async function clipRetry(name = 'only.mp4') {
  const [[jobId]] = sql('SELECT id FROM jobs WHERE name=?', name);
  const before = await (await fetch(`${server.url}/api/videos/${jobId}/subtitles`)).json();
  const target = before.segments[Math.floor(before.segments.length / 2)];
  const began = Date.now();
  let item = await (await post(server.url, server.token, `/api/videos/${jobId}/clip-retry`, { revision: before.job.revision, segment_id: target.id })).json();
  while (['queued', 'running'].includes(item.status) && Date.now() - began < LONG_WAIT) {
    await sleep(1000);
    item = await (await fetch(`${server.url}/api/clip-retries/${item.id}`)).json();
  }
  timings[`clip_retry_${name}_seconds`] = (Date.now() - began) / 1000;
  check(`${name} 구간 다시 인식 완료`, item.status === 'completed', item.error || item.status);
  check(`${name} 한국어 후보 생성`, /[가-힣]/.test(item.result?.candidate || ''), item.result?.candidate);
  const after = await (await fetch(`${server.url}/api/videos/${jobId}/subtitles`)).json();
  check(`${name} 저장 전에는 자막이 그대로`, JSON.stringify(after.segments) === JSON.stringify(before.segments) && after.job.revision === before.job.revision);
}

/** 시나리오 5: Small·Medium을 골라 실제로 그 모델로 인식한다. */
async function otherModels(context) {
  for (const model of ['small', 'medium']) {
    const page = await openPage(context, server.url);
    await freshBatch(page, '#files-input', path.join(clips, `${model}.mp4`));
    await page.locator(`[data-model=${model}]`).click();
    await page.locator('.stage-slider-labels li', { hasText: '자막 생성' }).click();
    const began = Date.now();
    await page.locator('#start').click();
    await page.waitForFunction(() => {
      const batch = state.batch?.state;
      return batch === 'failed' || (batch === 'completed' && state.result?.job.state === 'completed' && !state.busy);
    }, null, { timeout: LONG_WAIT, polling: 2000 });
    timings[`${model}_seconds`] = (Date.now() - began) / 1000;
    const job = await page.evaluate(() => state.batch.jobs[0]);
    check(`${model} 모델로 처리`, job.state === 'completed' && job.model.includes(model), `${job.state} ${job.model} ${job.error || ''}`);
    await page.close();
    if (job.state !== 'completed') continue;
    const { segments } = await (await fetch(`${server.url}/api/videos/${job.id}/subtitles`)).json();
    check(`${model} 한국어 자막`, segments.some(item => /[가-힣]/.test(item.saved_text)), `${segments.length}줄`);
    await clipRetry(`${model}.mp4`);
  }
}

/** 시나리오 6: 저장본을 지우고 화면 없이 재시작해도 서버가 스스로 만드는지, 그 뒤 재시작 때 바로 표시되는지 본다. */
async function waveformBackfill(context) {
  await stopServer();
  const jobs = sql('SELECT id, digest, batch_id FROM jobs');
  const file = job => path.join(root, 'data/checkpoints', job[0], `waveform-${job[1]}.npy`);
  for (const job of jobs) fs.rmSync(file(job), { force: true });
  server = await startServer();   // 이 사이 열린 화면이 없으므로 저장본은 미리 만들기만 만들 수 있다
  const began = Date.now();
  const saved = job => fs.existsSync(file(job));
  while (jobs.some(job => !saved(job)) && Date.now() - began < 10 * 60 * 1000) await sleep(1000);
  timings.backfill_seconds = (Date.now() - began) / 1000;
  check('화면 없이 저장본을 모두 다시 만듦', jobs.every(saved), `${jobs.filter(saved).length}/${jobs.length}`);
  await stopServer();
  server = await startServer();
  const page = await context.newPage();
  page.on('pageerror', error => pageErrors.push(String(error)));
  await page.addInitScript(() => {
    window.__wave = {};
    new MutationObserver(() => {
      const host = document.querySelector('#review-waveform');
      if (host?.querySelector('.wave-hint')?.textContent === '오디오 추출 중' && !window.__wave.hint) window.__wave.hint = performance.now();
      if (host?.dataset.ready === 'true' && !window.__wave.ready) window.__wave.ready = performance.now();
    }).observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
  });
  await page.goto(server.url);
  await page.waitForFunction(() => window.__wave.ready, null, { timeout: 60000 });
  const wave = await page.evaluate(() => window.__wave);
  timings.waveform_hint_after_restart_ms = Math.round(wave.ready - wave.hint);
  check('재시작 뒤 파형이 1초 안에 표시', wave.ready - wave.hint < 1000, `${timings.waveform_hint_after_restart_ms}ms`);
  await page.close();
}

/** 시나리오 7: 처리 중 일시중지 후 작업 중단(초기화). */
async function resetBatch(context) {
  const page = await openPage(context, server.url);
  await freshBatch(page, '#files-input', path.join(clips, 'reset.mp4'));
  await page.locator('.stage-slider-labels li', { hasText: '자막 생성' }).click();
  await page.locator('#start').click();
  await page.waitForFunction(() => state.batch?.jobs[0].state === 'processing', null, { timeout: LONG_WAIT, polling: 500 });
  await page.getByRole('button', { name: '일시중지' }).click();
  await page.waitForFunction(() => state.batch?.state === 'stopped', null, { timeout: 300000, polling: 500 });
  const { id, jobId } = await page.evaluate(() => ({ id: state.batch.id, jobId: state.batch.jobs[0].id }));
  const plan = await (await fetch(`${server.url}/api/batches/${id}/reset-plan`)).json();
  const response = await post(server.url, server.token, `/api/batches/${id}/reset`, { plan_key: plan.plan_key, confirm: true });
  const body = await response.json();
  check('작업 중단 첫 시도에 성공', response.status === 200 && body.reset_complete === true, JSON.stringify(body));
  check('업로드 폴더 정리', !fs.existsSync(path.join(root, 'uploads', id, jobId)));
  check('체크포인트 정리', !fs.existsSync(path.join(root, 'data/checkpoints', jobId)));
  check('작업 행 삭제', sql('SELECT COUNT(*) FROM jobs WHERE id=?', jobId)[0][0] === 0);
  await page.close();
}

(async () => {
  fs.mkdirSync(root, { recursive: true });
  fs.mkdirSync(path.join(clips, 'folder'), { recursive: true });
  cut(path.join(clips, 'full.mp4'), 0, 180);
  cut(path.join(clips, 'only.mp4'), 180, 300);
  cut(path.join(clips, 'folder', 'first.mp4'), 300, 420);
  cut(path.join(clips, 'folder', 'second.mp4'), 420, 540);
  cut(path.join(clips, 'reset.mp4'), 540, 660);
  cut(path.join(clips, 'small.mp4'), 660, 720);
  cut(path.join(clips, 'medium.mp4'), 720, 780);
  server = await startServer();
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, acceptDownloads: true });
  const scenarios = [['전체 처리', fullPipeline], ['자막만 생성', subtitlesOnly], ['일시중지·재시작', pauseRestart], ['구간 다시 인식', () => clipRetry()], ['Small·Medium 모델', otherModels], ['파형 미리 만들기', waveformBackfill], ['작업 중단', resetBatch]];
  for (const [name, run] of scenarios) {
    console.log(`=== ${name} ${new Date().toLocaleTimeString()}`);
    try {
      await run(context);
    } catch (error) {
      check(`${name} 시나리오가 끝까지 진행`, false, error.message);
    }
  }
  check('화면 스크립트 오류 없음', pageErrors.length === 0, pageErrors.join(' / '));
  await browser.close();
  await stopServer();
  const log = fs.readFileSync(path.join(work, 'server.log'), 'utf8');
  // 앱 코드가 아닌 것은 뺀다: 브라우저가 끊은 연결, 서버가 닫히는 순간 들어온 연결(asyncio 의 _attach 단언).
  const tracebacks = log.split('Traceback (most recent call last):').slice(1)
    .filter(block => !block.includes('ConnectionResetError') && !block.includes('self._server._attach()'));
  check('서버 기록에 예외 없음', tracebacks.length === 0, tracebacks[0]?.slice(-280) || '');
  const failed = results.filter(item => !item.ok);
  fs.writeFileSync(path.join(work, 'report.json'), JSON.stringify({ cpus: os.cpus().length, timings, results }, null, 2));
  console.log(`\n통합 테스트: ${results.length - failed.length}/${results.length} 통과 ${JSON.stringify(timings)}`);
  process.exit(failed.length ? 1 : 0);
})().catch(async error => {
  console.error(error);
  await stopServer();
  process.exit(1);
});
