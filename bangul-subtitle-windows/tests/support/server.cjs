'use strict';
// support/server.cjs - Playwright spec 이 함께 쓰는 검사용 서버 시작·종료 도우미.
// 각 spec 은 tests/run_*_browser.py --serve <폴더> <포트> 로 가짜 데이터 서버를 띄운다.
// 서버는 실제 앱(FastAPI)과 같은 화면·API 를 내되 모델 추론 없이 합성 영상·자막만 쓴다.
// /api/config 가 응답하면 준비된 것으로 보고, 그 전에 프로세스가 끝나면 server.log 내용을 오류로 던진다.
// 부르는 쪽: tests/*.spec.cjs 전부와 수동 도구 css-snapshot.cjs. root 는 test_frontend_values.cjs·integration_real.cjs 등도
//   앱 폴더 경로로 쓴다. 브라우저 쪽 준비는 support/browser.cjs 에 있다.
// 환경 변수: BANGUL_TEST_PYTHON(합성 서버를 띄울 Python, 앱 .venv 의 python.exe), BANGUL_APP_ROOT(앱 폴더를 바꿀 때만).
const fs = require('node:fs'); // 작업 폴더·로그 파일 만들기와 지우기
const path = require('node:path'); // 경로 조립
const cp = require('node:child_process'); // Python 합성 서버 프로세스 실행
const net = require('node:net'); // 빈 포트 찾기

// 앱 폴더(bangul-subtitle-windows/). 서버 스크립트 경로와 작업 디렉터리의 기준이다.
const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '../..');

/**
 * 운영체제에서 비어 있는 127.0.0.1 포트 하나를 받아 온다.
 * 포트 0 으로 열어 운영체제가 고른 번호를 읽고 바로 닫는다. 닫은 뒤 서버가 열기 전 사이에 다른 프로세스가
 * 같은 포트를 잡을 가능성은 남지만, 고정 포트를 쓸 때의 충돌(실제 앱이 8000~8020 중 하나를 쓰는 중 등)보다 훨씬 드물다.
 */
function freePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const port = probe.address().port;
      probe.close(() => resolve(port));
    });
  });
}

/**
 * 검사용 서버를 띄우고 /api/config 가 응답할 때까지 100 ms 간격으로 기다린다.
 * script: tests/ 아래 서버 스크립트 이름(예: 'run_review_browser.py').
 * 작업 폴더(합성 영상·DB·server.log)는 .state/test-fixtures 아래 새로 만들고 stopServer 가 지운다.
 * polls: 최대 확인 횟수(기본 300 = 약 30초).
 * 돌려주는 값 { proc, url, log, dir } 는 끝날 때 stopServer 에 넘긴다.
 */
async function startServer({ script, polls = 300 }) {
  const python = process.env.BANGUL_TEST_PYTHON || 'python';
  const fixtures = path.join(root, '.state/test-fixtures');
  fs.mkdirSync(fixtures, { recursive: true });
  const dir = fs.mkdtempSync(path.join(fixtures, path.basename(script, '.py') + '-'));
  const serverPort = await freePort();
  const logPath = path.join(dir, 'server.log');
  const log = fs.openSync(logPath, 'w');
  const proc = cp.spawn(python, ['-B', path.join(root, 'tests', script), '--serve', dir, String(serverPort)], {
    cwd: root,
    windowsHide: true,
    stdio: ['ignore', log, log]
  });
  // python 을 못 찾으면 'exit' 없이 'error' 만 온다.
  const exited = new Promise(resolve => {
    proc.once('exit', resolve);
    proc.once('error', resolve);
  });
  const server = { proc, exited, url: `http://127.0.0.1:${serverPort}`, log, dir };
  try {
    for (let i = 0; i < polls; i++) {
      if (proc.exitCode !== null) {
        throw new Error(fs.readFileSync(logPath, 'utf8'));
      }
      // 서버가 아직 듣지 않으면 fetch 가 연결 오류를 던지므로 삼키고 다음 확인으로 넘어간다.
      try {
        if ((await fetch(server.url + '/api/config')).ok) {
          return server;
        }
      } catch {}
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw new Error('fixture timeout\n' + fs.readFileSync(logPath, 'utf8'));
  } catch (error) {
    // 시작에 실패하면 호출자의 finally 에 닿기 전이므로 여기서 정리한다. 로그 내용은 이미 오류 문구에 담겼다.
    await stopServer(server);
    throw error;
  }
}

/**
 * 서버 프로세스를 끝내고 로그 파일을 닫은 뒤 작업 폴더를 지운다. 두 번 불러도 안전하다.
 * 입력: server - startServer 가 돌려준 값(없으면 아무것도 하지 않아 finally 에서 그대로 부를 수 있다).
 * 부수효과: 프로세스 종료, server.log 닫기, server.dir 폴더 삭제(파일 잠금이 늦게 풀리면 100 ms 간격으로 10번 재시도).
 */
async function stopServer(server) {
  if (!server) {
    return;
  }
  if (server.proc.exitCode === null && server.proc.signalCode === null) {
    server.proc.kill();
  }
  // 프로세스가 끝나야 Windows 가 DB·로그 파일을 놓아 폴더를 지울 수 있다.
  await server.exited;
  if (server.log !== undefined) {
    fs.closeSync(server.log);
    server.log = undefined;
  }
  fs.rmSync(server.dir, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
}

module.exports = { root, startServer, stopServer };
